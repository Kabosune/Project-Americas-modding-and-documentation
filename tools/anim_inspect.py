#!/usr/bin/env python3
"""
anim_inspect.py - RAGE 9 Skeleton, Animation Compression & Audio-Embedded Facial Animation Inspector

Standalone Python 3 CLI (stdlib only) for inspecting unencrypted RAGE 9 animation assets in GTA VI RPF9 archives:
  - skeleton   : Find & dump crSkeletonData / crBoneData hierarchies, rest poses, bone ID hash tables,
                 and inverse-bind matrix verification from skinned .ydr / .ydd / .yft resources.
  - clip       : Dump crClipDictionary (.ycd), crClip (crTags & crProperties), crAnimation track tables,
                 and decoded crBlockStream keyframe curves from anim.rpf.
  - awc-facial : Extract & decode embedded 0x5C RSC8 facial/gesture crClipDictionary payloads from
                 audio.rpf AWC (ADAT v1) speech containers (60 fps FacialTranslation curves).
"""

import argparse
import math
import os
import struct
import sys
import zlib
from collections import Counter

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

# Default archive per subcommand when the positional is omitted (<game-dir>\<rel>).
DEFAULT_ARCHIVES = {
    "skeleton": "packs.rpf",
    "clip": "anim.rpf",
    "awc-facial": "audio.rpf",
}


# ---------------------------------------------------------------------------
# Common RAGE 9 helpers
# ---------------------------------------------------------------------------

def align16(n: int) -> int:
    return (n + 15) & ~15


def is_vptr(p: int) -> bool:
    return (p >> 28) == 5 and (p >> 32) == 0


def voff(p: int) -> int:
    return p & 0x0FFFFFFF


def read_cstr(buf: bytes, off: int, maxlen: int = 160) -> str:
    if off < 0 or off >= len(buf):
        return ""
    end = buf.find(b"\x00", off, min(len(buf), off + maxlen))
    if end <= off:
        return ""
    raw = buf[off:end]
    if not all(32 <= b < 127 for b in raw):
        return ""
    return raw.decode("ascii")


def joaat(s: str) -> int:
    h = 0
    for c in s.lower().encode("ascii"):
        h = (h + c) & 0xFFFFFFFF
        h = (h + ((h << 10) & 0xFFFFFFFF)) & 0xFFFFFFFF
        h ^= (h >> 6)
    h = (h + ((h << 3) & 0xFFFFFFFF)) & 0xFFFFFFFF
    h ^= (h >> 11)
    h = (h + ((h << 15) & 0xFFFFFFFF)) & 0xFFFFFFFF
    return h


def read_rsc_virtual(f, base: int, max_chunks: int = 16, chunk_read: int = 1024 * 1024):
    """Decompress all virtual-segment zlib chunks of an RPF9 RSC resource at `base`."""
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None
    cur = base + 16
    out = bytearray()
    for _ in range(max_chunks):
        f.seek(cur)
        hdr2 = f.read(2)
        if hdr2 not in (b"\x78\xda", b"\x78\x9c", b"\x78\x01"):
            break
        f.seek(cur)
        raw = f.read(chunk_read)
        d = zlib.decompressobj()
        try:
            part = d.decompress(raw)
        except Exception:
            break
        if not d.eof:
            f.seek(cur)
            raw = f.read(4 * 1024 * 1024)
            d = zlib.decompressobj()
            try:
                part = d.decompress(raw)
            except Exception:
                break
            if not d.eof:
                out.extend(part)
                break
        out.extend(part)
        comp = len(raw) - len(d.unused_data)
        cur = align16(cur + comp)
        # Multi-chunk virtual segments use 64 KB (0x10000) multiples until the final tail chunk
        if len(part) % 0x10000 != 0:
            break
    return bytes(out) if out else None


def iter_windows(file_size: int, offset_mb: int, max_mb: int, sample_fracs=None, sample_window_mb: int = 4):
    if sample_fracs:
        for frac in sample_fracs:
            base = (int(file_size * frac) // 0x1000) * 0x1000
            length = min(sample_window_mb * 1024 * 1024, max(0, file_size - base))
            if length >= 0x2000:
                yield base, length
    else:
        start = max(0x1000, (offset_mb * 1024 * 1024) & ~0xFFF)
        length = max(0, file_size - start) if max_mb <= 0 else min(max_mb * 1024 * 1024, max(0, file_size - start))
        step = 16 * 1024 * 1024
        pos = start
        end = start + length
        while pos < end:
            yield pos, min(step, end - pos)
            pos += step


# ---------------------------------------------------------------------------
# 1. crSkeletonData / crBoneData
# ---------------------------------------------------------------------------

def _read_mat34(buf: bytes, off: int):
    return [list(struct.unpack_from("<3f", buf, off + r * 16)) for r in range(4)]


def _mat34_mul(A, B):
    out = [[0.0] * 3 for _ in range(4)]
    for r in range(3):
        for c in range(3):
            out[r][c] = A[r][0] * B[0][c] + A[r][1] * B[1][c] + A[r][2] * B[2][c]
    for c in range(3):
        out[3][c] = A[3][0] * B[0][c] + A[3][1] * B[1][c] + A[3][2] * B[2][c] + B[3][c]
    return out


def decode_dof_flags(dof: int) -> str:
    parts = []
    r = dof & 0x7
    if r == 7:
        parts.append("R")
    elif r:
        parts.append("R" + "".join("XYZ"[i] for i in range(3) if r & (1 << i)))
    if dof & 0x8:
        parts.append("RLim")
    t = (dof >> 4) & 0x7
    if t == 7:
        parts.append("T")
    elif t:
        parts.append("T" + "".join("XYZ"[i] for i in range(3) if t & (1 << i)))
    s = (dof >> 8) & 0x7
    if s == 7:
        parts.append("S")
    elif s:
        parts.append("S" + "".join("XYZ"[i] for i in range(3) if s & (1 << i)))
    if dof & 0x1000:
        parts.append("Child")
    return "|".join(parts) if parts else "None"


def parse_skeleton_data(virt: bytes, skel_off: int, verify_matrices: bool = True):
    if skel_off < 0 or skel_off + 0x78 > len(virt):
        return None
    vt, z8, ref_cnt = struct.unpack_from("<QQQ", virt, skel_off)
    if vt != 0 or z8 != 0 or not (1 <= ref_cnt <= 64):
        return None
    hash_slots, hash_entries = struct.unpack_from("<II", virt, skel_off + 0x18)
    p_hash, p_bones, p_inv, p_loc, p_par, p_names = struct.unpack_from("<6Q", virt, skel_off + 0x20)
    if not all(is_vptr(p) for p in (p_hash, p_bones, p_inv, p_loc, p_par)):
        return None
    sig_a, sig_b, sig_c = struct.unpack_from("<III", virt, skel_off + 0x60)
    num_bones, num_bones_2, u70, u72, u74, u76 = struct.unpack_from("<6H", virt, skel_off + 0x6C)
    if not (1 <= num_bones <= 2048) or num_bones != num_bones_2:
        return None

    bo = voff(p_bones)
    po = voff(p_par)
    if bo + num_bones * 0x50 > len(virt) or po + num_bones * 2 > len(virt):
        return None

    parent_array = struct.unpack_from(f"<{num_bones}h", virt, po)
    bones = []
    parent_mismatches = 0
    for i in range(num_bones):
        o = bo + i * 0x50
        rot = struct.unpack_from("<4f", virt, o + 0x00)
        trn = struct.unpack_from("<3f", virt, o + 0x10)
        scl = struct.unpack_from("<3f", virt, o + 0x20)
        nptr = struct.unpack_from("<Q", virt, o + 0x30)[0]
        dof, ext_flags, next_sib, parent_idx, idx, bone_id, mirror_idx, subtree_end = struct.unpack_from(
            "<HHhhHHHH", virt, o + 0x40
        )
        name = read_cstr(virt, voff(nptr)) if is_vptr(nptr) else ""
        if parent_idx != parent_array[i] or idx != i:
            parent_mismatches += 1
        bones.append(
            {
                "index": i,
                "name": name,
                "bone_id": bone_id,
                "parent": parent_idx,
                "next_sibling": next_sib,
                "subtree_end": subtree_end,
                "mirror_index": mirror_idx,
                "dof_flags": dof,
                "ext_flags": ext_flags,
                "rot": rot,
                "trn": trn,
                "scl": scl,
            }
        )

    max_mat_err = None
    if verify_matrices:
        mo_inv = voff(p_inv)
        mo_loc = voff(p_loc)
        if mo_inv + num_bones * 64 <= len(virt) and mo_loc + num_bones * 64 <= len(virt):
            globals_m = []
            max_err = 0.0
            ident = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [0.0, 0.0, 0.0]]
            for i in range(num_bones):
                loc = _read_mat34(virt, mo_loc + i * 64)
                p = parent_array[i]
                g = loc if p < 0 or p >= len(globals_m) else _mat34_mul(loc, globals_m[p])
                globals_m.append(g)
                inv = _read_mat34(virt, mo_inv + i * 64)
                prod = _mat34_mul(g, inv)
                err = max(abs(prod[r][c] - ident[r][c]) for r in range(4) for c in range(3))
                if err > max_err:
                    max_err = err
            max_mat_err = max_err

    return {
        "skel_off": skel_off,
        "num_bones": num_bones,
        "hash_slots": hash_slots,
        "hash_entries": hash_entries,
        "sigs": (sig_a, sig_b, sig_c),
        "has_name_trie": is_vptr(p_names),
        "parent_mismatches": parent_mismatches,
        "max_inv_bind_err": max_mat_err,
        "bones": bones,
    }


def find_skeletons_in_rsc(virt: bytes, verify_matrices: bool = True):
    """Locate crSkeletonData inside a .ydr (rmcDrawable), .ydd (pgDictionary<rmcDrawable>), or .yft (fragType)."""
    results = []
    if len(virt) < 0xB0:
        return results
    vt, pmap, p10, p18 = struct.unpack_from("<4Q", virt, 0)
    if vt != 0 or not is_vptr(pmap):
        return results

    # Case 1: rmcDrawable (.ydr) at 0x00, or fragType (.yft) whose +0x18 points to a fragDrawable
    if is_vptr(p10) and is_vptr(p18):
        sk = parse_skeleton_data(virt, voff(p18), verify_matrices)
        if sk:
            np = struct.unpack_from("<Q", virt, 0xA8)[0]
            nm = read_cstr(virt, voff(np)) if is_vptr(np) else "<unnamed>"
            results.append(("YDR", nm, sk))
            return results
        # Check if +0x18 is an embedded fragDrawable (rmcDrawable) inside a .yft
        do = voff(p18)
        if do + 0xB0 <= len(virt):
            dvt, _, dsg, dskel = struct.unpack_from("<4Q", virt, do)
            if dvt == 0 and is_vptr(dsg) and is_vptr(dskel):
                sk = parse_skeleton_data(virt, voff(dskel), verify_matrices)
                if sk:
                    np = struct.unpack_from("<Q", virt, 0xA8)[0]
                    nm = read_cstr(virt, voff(np)) if is_vptr(np) else ""
                    if not nm:
                        np2 = struct.unpack_from("<Q", virt, do + 0xA8)[0]
                        nm = read_cstr(virt, voff(np2)) if is_vptr(np2) else "<frag>"
                    results.append(("YFT", nm, sk))
                    return results

    # Case 2: pgDictionary<rmcDrawable> (.ydd)
    if p10 == 0:
        hp, hc, _ = struct.unpack_from("<QHH", virt, 0x20)
        dp, dc, _ = struct.unpack_from("<QHH", virt, 0x30)
        if is_vptr(hp) and is_vptr(dp) and 0 < dc == hc <= 512:
            do = voff(dp)
            if do + dc * 8 <= len(virt):
                for i in range(dc):
                    ep = struct.unpack_from("<Q", virt, do + i * 8)[0]
                    if not is_vptr(ep):
                        continue
                    eo = voff(ep)
                    if eo + 0xB0 > len(virt):
                        continue
                    ev, _, esg, eskel = struct.unpack_from("<4Q", virt, eo)
                    if ev == 0 and is_vptr(esg) and is_vptr(eskel):
                        sk = parse_skeleton_data(virt, voff(eskel), verify_matrices)
                        if sk:
                            np = struct.unpack_from("<Q", virt, eo + 0xA8)[0]
                            nm = read_cstr(virt, voff(np)) if is_vptr(np) else f"entry_{i}"
                            results.append(("YDD", f"{nm} [{i}/{dc}]", sk))
    return results


def print_skeleton(idx_num: int, abs_off: int, kind: str, name: str, sk: dict, bones_limit: int):
    err_s = f"  inv_bind_err={sk['max_inv_bind_err']:.2e}" if sk["max_inv_bind_err"] is not None else ""
    s0, s1, s2 = sk["sigs"]
    print(
        f"[SKEL #{idx_num:3d}] {kind} @ 0x{abs_off:010X}  name={name}  bones={sk['num_bones']}  "
        f"hash_map={sk['hash_entries']}/{sk['hash_slots']}  par_err={sk['parent_mismatches']}{err_s}"
    )
    print(f"    sigs=(0x{s0:08X}, 0x{s1:08X}, 0x{s2:08X})  name_trie={'yes' if sk['has_name_trie'] else 'no'}")
    for b in sk["bones"][:bones_limit]:
        r = b["rot"]
        t = b["trn"]
        print(
            f"    [{b['index']:3d}] par={b['parent']:3d} nsib={b['next_sibling']:3d} subend={b['subtree_end']:3d} "
            f"id=0x{b['bone_id']:04X} dof=0x{b['dof_flags']:04X}({decode_dof_flags(b['dof_flags']):<14s}) "
            f"trn=({t[0]:+.3f},{t[1]:+.3f},{t[2]:+.3f}) rot=({r[0]:+.2f},{r[1]:+.2f},{r[2]:+.2f},{r[3]:+.2f}) "
            f"{b['name']}"
        )
    if len(sk["bones"]) > bones_limit:
        print(f"    ... (+{len(sk['bones']) - bones_limit} more bones)")


def cmd_skeleton(args):
    found = 0
    total_bones = 0
    with open(args.rpf, "rb") as f:
        if args.offset:
            off = int(args.offset, 0)
            virt = read_rsc_virtual(f, off, max_chunks=16)
            if not virt:
                print(f"No valid RSC virtual segment at 0x{off:X}")
                return
            skels = find_skeletons_in_rsc(virt, verify_matrices=not args.no_verify)
            if not skels:
                print(f"No crSkeletonData found inside RSC at 0x{off:X} (virt={len(virt)}B)")
                return
            for kind, name, sk in skels:
                found += 1
                print_skeleton(found, off, kind, name, sk, args.bones_limit)
            return

        fsize = os.path.getsize(args.rpf)
        sample_fracs = [0.05, 0.15, 0.25, 0.40, 0.55, 0.70, 0.85, 0.95] if args.sample else None
        scanned = 0
        for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb, sample_fracs, args.sample_mb):
            f.seek(win_base)
            buf = f.read(win_len)
            scanned += len(buf)
            for rel in range(0, len(buf) - 0x20, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                abs_off = win_base + rel
                virt = read_rsc_virtual(f, abs_off, max_chunks=8, chunk_read=512 * 1024)
                if not virt:
                    continue
                skels = find_skeletons_in_rsc(virt, verify_matrices=not args.no_verify)
                for kind, name, sk in skels:
                    found += 1
                    total_bones += sk["num_bones"]
                    if found <= args.limit:
                        print_skeleton(found, abs_off, kind, name, sk, args.bones_limit)
            if found >= args.limit and args.stop_at_limit:
                break

    print(
        f"\nScanned {scanned / 1024 / 1024:.2f} MiB of {args.rpf}: "
        f"found {found:,} skeletons ({total_bones:,} total bones)."
    )


# ---------------------------------------------------------------------------
# 2. crClipDictionary / crClip (crTags & crProperties) / crAnimation / crBlockStream
# ---------------------------------------------------------------------------

KNOWN_TRACK_NAMES = {
    joaat(n): n
    for n in [
        "BoneRotation",
        "BoneTranslation",
        "BoneScale",
        "GenericControl",
        "GenericTranslation",
        "GenericRotation",
        "CameraTranslation",
        "CameraRotation",
        "CameraFOV",
        "FirstPersonCameraWeight",
        "FacialTranslation",
        "FacialRotation",
        "FacialControl",
        "MoverTranslation",
        "MoverRotation",
    ]
}

TRACK_FORMAT_NAMES = {
    0: "Quat",
    2: "Vec3",
    3: "Vec2",
    4: "Float",
}

ATTR_TYPE_NAMES = {
    1: "Float",
    2: "Int",
    3: "Bool",
    4: "String",
    5: "BitSet",
    6: "Vec3",
    7: "Vec4",
    8: "Quat",
    9: "Mat34",
    10: "Situation",
    11: "Data",
    12: "HashString",
    14: "Data16",
}


def parse_property_attrs(virt: bytes, attr_base: int, count: int):
    """Parse crPropertyAttribute records inside a crProperty's attribute block."""
    attrs = []
    pos = attr_base
    for _ in range(min(count, 32)):
        if pos + 12 > len(virt):
            break
        name_hash, atype, unk = struct.unpack_from("<IHh", virt, pos)
        tname = ATTR_TYPE_NAMES.get(atype, f"T{atype}")
        if atype == 1:  # Float
            val = struct.unpack_from("<f", virt, pos + 8)[0]
            val_s = f"{val:.4f}"
            pos += 12
        elif atype in (2, 3, 12):  # Int / Bool / HashString
            val = struct.unpack_from("<I", virt, pos + 8)[0]
            val_s = f"0x{val:08X}" if atype == 12 else str(val)
            pos += 12
        elif atype in (6, 7, 8):  # Vec3 / Vec4 / Quat
            if pos + 24 > len(virt):
                break
            vs = struct.unpack_from("<4f", virt, pos + 8)
            val_s = f"({vs[0]:.3f},{vs[1]:.3f},{vs[2]:.3f},{vs[3]:.3f})"
            pos += 24
        elif atype == 14:  # 16-byte / 24-byte aligned data
            if pos + 32 > len(virt):
                break
            val_s = virt[pos + 16 : pos + 32].hex()
            pos += 32
        else:
            val = struct.unpack_from("<I", virt, pos + 8)[0]
            val_s = f"0x{val:08X}"
            pos += 12
        attrs.append({"hash": name_hash, "type": tname, "value": val_s})
    return attrs


def parse_prop_container(virt: bytes, ptr: int, is_tags: bool):
    if not is_vptr(ptr):
        return []
    base = voff(ptr)
    if base + 0x28 > len(virt):
        return []
    count, cap, rel_off = struct.unpack_from("<IIQ", virt, base + 0x18)
    if count == 0 or count > 2048 or rel_off == 0:
        return []
    arr_off = base + 0x20 + rel_off
    stride = 0x50 if is_tags else 0x48
    if arr_off + count * stride > len(virt):
        return []
    out = []
    for i in range(count):
        eo = arr_off + i * stride
        acnt, acap, arel = struct.unpack_from("<IIQ", virt, eo + 0x10)
        arel_base = eo + 0x18
        if acnt == 0 and not is_tags and eo + 0x30 <= len(virt):
            acnt2, acap2, arel2 = struct.unpack_from("<IIQ", virt, eo + 0x20)
            if 0 < acnt2 == acap2 <= 256 and arel2 > 0:
                acnt, arel, arel_base = acnt2, arel2, eo + 0x28
        owner_kind, tag_idx, sig, key_hash = struct.unpack_from("<HhII", virt, eo + 0x38)
        attrs = []
        if acnt > 0 and arel > 0:
            a_off = arel_base + arel
            if a_off < len(virt):
                attrs = parse_property_attrs(virt, a_off, acnt)
        rec = {
            "key_hash": key_hash,
            "sig": sig,
            "attr_count": acnt,
            "attrs": attrs,
        }
        if is_tags:
            sp, ep = struct.unpack_from("<ff", virt, eo + 0x48)
            rec["start_phase"] = sp
            rec["end_phase"] = ep
        out.append(rec)
    return out


def parse_block_stream(virt: bytes, blk_off: int, max_decode_frames: int = 8):
    """Parse and decode a RAGE 9 crBlockStream block."""
    if blk_off < 0 or blk_off + 0x20 > len(virt):
        return None
    sig, data_size, start_frame, frames_rel, total_size = struct.unpack_from("<5I", virt, blk_off)
    h14, num_frames, frame_stride, h1A, direct_bits, h1E = struct.unpack_from("<6H", virt, blk_off + 0x14)
    frames_off = 0x20 + frames_rel
    tail_off = frames_off + num_frames * frame_stride
    if blk_off + tail_off + 22 > len(virt) or total_size < tail_off + 22:
        return None
    counts = struct.unpack_from("<11H", virt, blk_off + tail_off)

    # Parse static + quantized channel descriptors in [0x20 .. frames_off)
    pos = 0x20
    static_quats = []
    for _ in range(counts[0]):
        x, y, z = struct.unpack_from("<3f", virt, blk_off + pos)
        w = math.sqrt(max(0.0, 1.0 - (x * x + y * y + z * z)))
        static_quats.append((x, y, z, w))
        pos += 12

    static_vec3s = []
    for _ in range(counts[1]):
        static_vec3s.append(struct.unpack_from("<3f", virt, blk_off + pos))
        pos += 12

    static_floats = []
    for _ in range(counts[2]):
        static_floats.append(struct.unpack_from("<f", virt, blk_off + pos)[0])
        pos += 4

    quant_floats = []
    b4_bits = 0
    for _ in range(counts[4]):
        bits, q, off = struct.unpack_from("<Iff", virt, blk_off + pos)
        quant_floats.append((bits, q, off))
        b4_bits += bits
        pos += 12

    indirect_floats = []
    for _ in range(counts[5]):
        ib, vb, wc, q, off = struct.unpack_from("<IIIff", virt, blk_off + pos)
        pal_raw = virt[blk_off + pos + 20 : blk_off + pos + 20 + wc * 4]
        pal_int = int.from_bytes(pal_raw, "little")
        indirect_floats.append((ib, vb, wc, q, off, pal_int))
        pos += 20 + wc * 4

    var_curves = counts[10]
    for _ in range(counts[10]):
        wc = struct.unpack_from("<I", virt, blk_off + pos)[0]
        pos += wc * 4

    exact_layout = (pos == frames_off) and (b4_bits == direct_bits)

    # Parse SIMD index tables in tail
    tpos = tail_off + 22
    bucket_indices = {}
    for ci, cv in enumerate(counts):
        if cv > 0:
            aligned = (cv + 3) & ~3
            if blk_off + tpos + aligned * 2 <= len(virt):
                arr = struct.unpack_from(f"<{aligned}H", virt, blk_off + tpos)
                bucket_indices[ci] = arr[:cv]
            tpos += aligned * 2

    # Decode first `max_decode_frames` frames of bucket[4] (direct quantized) + bucket[5] (indirect quantized)
    decoded_frames = []
    n_dec = min(num_frames, max_decode_frames)
    if n_dec > 0 and frame_stride > 0 and blk_off + frames_off + n_dec * frame_stride <= len(virt):
        for fr in range(n_dec):
            fraw = virt[blk_off + frames_off + fr * frame_stride : blk_off + frames_off + (fr + 1) * frame_stride]
            fint = int.from_bytes(fraw, "little")
            bp = 0
            q_vals = []
            for bits, q, off in quant_floats:
                v = (fint >> bp) & ((1 << bits) - 1)
                bp += bits
                q_vals.append(off + q * v)
            ind_vals = []
            for ib, vb, wc, q, off, pal_int in indirect_floats:
                idx = (fint >> bp) & ((1 << ib) - 1)
                bp += ib
                pv = (pal_int >> (idx * vb)) & ((1 << vb) - 1)
                ind_vals.append(off + q * pv)
            decoded_frames.append((q_vals, ind_vals))

    return {
        "sig": sig,
        "start_frame": start_frame,
        "num_frames": num_frames,
        "frame_stride": frame_stride,
        "direct_bits": direct_bits,
        "total_size": total_size,
        "counts": counts,
        "exact_layout": exact_layout,
        "static_quats": static_quats,
        "static_vec3s": static_vec3s,
        "static_floats": static_floats,
        "quant_floats": quant_floats,
        "indirect_floats": indirect_floats,
        "var_curves": var_curves,
        "bucket_indices": bucket_indices,
        "decoded_frames": decoded_frames,
    }


def parse_clip_dictionary_full(virt: bytes, max_decode_frames: int = 6):
    if len(virt) < 0x80:
        return None
    vt, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vt != 0 or not is_vptr(pmap):
        return None
    if virt[0x10:0x38] != b"\x00" * 40:
        return None
    name_ptr, nlen, _ = struct.unpack_from("<QHH", virt, 0x38)
    dict_name = ""
    if is_vptr(name_ptr) and 0 < nlen <= 256 and voff(name_ptr) + nlen <= len(virt):
        dict_name = virt[voff(name_ptr) : voff(name_ptr) + nlen].decode("ascii", errors="ignore")

    clips_map_ptr = struct.unpack_from("<Q", virt, 0x48)[0]
    b_cnt = struct.unpack_from("<H", virt, 0x50)[0]
    c_cnt = struct.unpack_from("<H", virt, 0x58)[0]
    anims_arr_ptr, ad_cnt, _ = struct.unpack_from("<QHH", virt, 0x70)

    clips = []
    if is_vptr(clips_map_ptr) and b_cnt <= 2048 and voff(clips_map_ptr) + b_cnt * 8 <= len(virt):
        bo = voff(clips_map_ptr)
        for i in range(b_cnt):
            ep = struct.unpack_from("<Q", virt, bo + i * 8)[0]
            while is_vptr(ep):
                eo = voff(ep)
                if eo + 24 > len(virt):
                    break
                h, cptr, nxt = struct.unpack_from("<QQQ", virt, eo)
                ep = nxt
                if not is_vptr(cptr):
                    continue
                co = voff(cptr)
                if co + 0x80 > len(virt):
                    continue
                cn_ptr, cn_len, _ = struct.unpack_from("<QHH", virt, co + 0x28)
                cname = ""
                if is_vptr(cn_ptr) and 0 < cn_len < 256 and voff(cn_ptr) + cn_len <= len(virt):
                    cname = virt[voff(cn_ptr) : voff(cn_ptr) + cn_len].decode("ascii", errors="ignore")
                tags_ptr, props_ptr = struct.unpack_from("<QQ", virt, co + 0x40)
                dur = struct.unpack_from("<f", virt, co + 0x78)[0]
                clips.append(
                    {
                        "name": cname or f"clip_0x{h:016X}",
                        "duration": dur,
                        "tags": parse_prop_container(virt, tags_ptr, is_tags=True),
                        "props": parse_prop_container(virt, props_ptr, is_tags=False),
                    }
                )

    anims = []
    if is_vptr(anims_arr_ptr) and ad_cnt <= 64 and voff(anims_arr_ptr) + ad_cnt * 8 <= len(virt):
        ao = voff(anims_arr_ptr)
        for i in range(ad_cnt):
            adp = struct.unpack_from("<Q", virt, ao + i * 8)[0]
            if not is_vptr(adp):
                continue
            ado = voff(adp)
            if ado + 0x60 > len(virt):
                continue
            ab_ptr = struct.unpack_from("<Q", virt, ado + 0x48)[0]
            ab_cnt = struct.unpack_from("<H", virt, ado + 0x50)[0]
            if not is_vptr(ab_ptr) or ab_cnt > 2048 or voff(ab_ptr) + ab_cnt * 8 > len(virt):
                continue
            abo = voff(ab_ptr)
            for b in range(ab_cnt):
                ep = struct.unpack_from("<Q", virt, abo + b * 8)[0]
                while is_vptr(ep):
                    eo = voff(ep)
                    if eo + 24 > len(virt):
                        break
                    h, aptr, nxt = struct.unpack_from("<QQQ", virt, eo)
                    ep = nxt
                    if not is_vptr(aptr):
                        continue
                    ano = voff(aptr)
                    if ano + 0x70 > len(virt):
                        continue
                    flags, _, nf_hdr, fpc = struct.unpack_from("<4H", virt, ano + 0x20)
                    dur, sig = struct.unpack_from("<fI", virt, ano + 0x28)
                    an_ptr = struct.unpack_from("<Q", virt, ano + 0x30)[0]
                    aname = read_cstr(virt, voff(an_ptr)) if is_vptr(an_ptr) else f"anim_0x{h:X}"
                    blk_sz = struct.unpack_from("<I", virt, ano + 0x48)[0]
                    blks_ptr, bcnt, _ = struct.unpack_from("<QHH", virt, ano + 0x50)
                    trks_ptr, tcnt, _ = struct.unpack_from("<QHH", virt, ano + 0x60)

                    track_summary = Counter()
                    if is_vptr(trks_ptr) and voff(trks_ptr) + tcnt * 12 <= len(virt):
                        to = voff(trks_ptr)
                        for ti in range(tcnt):
                            _, thash, tfmt = struct.unpack_from("<III", virt, to + ti * 12)
                            tname = KNOWN_TRACK_NAMES.get(thash, f"0x{thash:08X}")
                            fname = TRACK_FORMAT_NAMES.get(tfmt, f"fmt{tfmt}")
                            track_summary[f"{tname}({fname})"] += 1

                    blocks = []
                    if is_vptr(blks_ptr) and voff(blks_ptr) + bcnt * 8 <= len(virt):
                        blo = voff(blks_ptr)
                        for bi in range(bcnt):
                            bp = struct.unpack_from("<Q", virt, blo + bi * 8)[0]
                            if is_vptr(bp):
                                blk = parse_block_stream(virt, voff(bp), max_decode_frames=max_decode_frames)
                                if blk:
                                    blocks.append(blk)

                    anims.append(
                        {
                            "name": aname,
                            "duration": dur,
                            "flags": flags,
                            "sig": sig,
                            "block_data_size": blk_sz,
                            "track_count": tcnt,
                            "track_summary": track_summary,
                            "blocks": blocks,
                        }
                    )

    if not clips and not anims:
        return None
    return {
        "dict_name": dict_name,
        "clip_count": c_cnt,
        "clips": clips,
        "anims": anims,
    }


def print_ycd(idx_num: int, loc_str: str, ycd: dict, show_frames: int, verbose_tags: bool):
    print(
        f"[YCD #{idx_num:3d}] {loc_str}  name={ycd['dict_name']!r}  "
        f"clips={len(ycd['clips'])}  anims={len(ycd['anims'])}"
    )
    for cl in ycd["clips"][:4]:
        print(
            f"    clip: {cl['name']:<42s}  dur={cl['duration']:.3f}s  "
            f"tags={len(cl['tags'])}  props={len(cl['props'])}"
        )
        if verbose_tags:
            for p in cl["props"][:4]:
                a_s = ", ".join(f"{a['type']}={a['value']}" for a in p["attrs"][:3])
                print(f"      prop key=0x{p['key_hash']:08X} attrs({p['attr_count']})=[{a_s}]")
            for t in cl["tags"][:4]:
                print(
                    f"      tag  key=0x{t['key_hash']:08X} phase=[{t['start_phase']:.4f}..{t['end_phase']:.4f}] "
                    f"attrs={t['attr_count']}"
                )
    for an in ycd["anims"][:4]:
        ts_str = ", ".join(f"{k}:{v}" for k, v in an["track_summary"].most_common(5))
        print(
            f"    anim: {an['name']:<44s}  dur={an['duration']:.3f}s  "
            f"tracks={an['track_count']} [{ts_str}]  blocks={len(an['blocks'])}"
        )
        if an["blocks"]:
            b0 = an["blocks"][0]
            fps = (b0["num_frames"] - 1) / an["duration"] if an["duration"] > 0.05 and b0["num_frames"] > 1 else 0.0
            c = b0["counts"]
            print(
                f"      blk[0]: frames={b0['num_frames']} (~{fps:.0f}fps) stride={b0['frame_stride']}B "
                f"bits={b0['direct_bits']} exact={'OK' if b0['exact_layout'] else 'DIFF'} "
                f"ch(sq={c[0]},sv3={c[1]},sf={c[2]},qf={c[4]},iqf={c[5]},+w={c[7]},-w={c[8]},var={c[10]})"
            )
            if show_frames > 0 and b0["decoded_frames"]:
                for fi, (qv, iv) in enumerate(b0["decoded_frames"][:show_frames]):
                    sample = qv[:6] if qv else iv[:6]
                    if sample:
                        vals_s = " ".join(f"{v:+.4f}" for v in sample)
                        print(f"        fr[{fi:2d}]: {vals_s}")


def cmd_clip(args):
    found = 0
    total_blocks = 0
    exact_blocks = 0
    with open(args.rpf, "rb") as f:
        if args.offset:
            off = int(args.offset, 0)
            virt = read_rsc_virtual(f, off, max_chunks=16)
            if not virt:
                print(f"No valid RSC virtual segment at 0x{off:X}")
                return
            ycd = parse_clip_dictionary_full(virt, max_decode_frames=max(args.frames, 1))
            if not ycd:
                print(f"No crClipDictionary at 0x{off:X}")
                return
            print_ycd(1, f"@ 0x{off:09X} ({len(virt):,}B)", ycd, args.frames, args.tags)
            return

        fsize = os.path.getsize(args.rpf)
        sample_fracs = [0.18, 0.35, 0.55, 0.75, 0.90] if args.sample else None
        scanned = 0
        for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb, sample_fracs, args.sample_mb):
            f.seek(win_base)
            buf = f.read(win_len)
            scanned += len(buf)
            for rel in range(0, len(buf) - 0x20, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                abs_off = win_base + rel
                virt = read_rsc_virtual(f, abs_off, max_chunks=4, chunk_read=262144)
                if not virt:
                    continue
                ycd = parse_clip_dictionary_full(virt, max_decode_frames=max(args.frames, 1))
                if not ycd:
                    continue
                found += 1
                for an in ycd["anims"]:
                    for blk in an["blocks"]:
                        total_blocks += 1
                        if blk["exact_layout"]:
                            exact_blocks += 1
                if found <= args.limit:
                    print_ycd(found, f"@ 0x{abs_off:09X} ({len(virt):,}B)", ycd, args.frames, args.tags)

    print(
        f"\nScanned {scanned / 1024 / 1024:.2f} MiB of {args.rpf}: "
        f"found {found:,} crClipDictionary (.ycd), {total_blocks:,} crBlockStream blocks "
        f"({exact_blocks:,}/{total_blocks:,} exact layout)."
    )


# ---------------------------------------------------------------------------
# 3. AWC 0x5C RSC8 Facial / Gesture Animations (audio.rpf)
# ---------------------------------------------------------------------------

def iter_awc_facial_chunks(f, awc_off: int, limit_per_awc: int = 8):
    """Yield decoded 0x5C RSC8 facial animation chunks from an AWC (ADAT v1) container at `awc_off`."""
    f.seek(awc_off)
    hdr = f.read(16)
    if len(hdr) < 16 or hdr[:4] != b"ADAT":
        return
    _, vf, scnt, hsz = struct.unpack("<4sIII", hdr)
    ver = vf & 0xFFFF
    flags = (vf >> 16) & 0xFFFF
    if ver != 1 or scnt == 0 or scnt > 65535 or hsz < 16:
        return
    f.seek(awc_off)
    hbuf = f.read(hsz)
    if len(hbuf) < hsz:
        return
    cur = 16
    if flags & 0x40:
        cur += 4
    if flags & 0x01:
        cur += scnt * 2
    if flags & 0x20:
        cur += 4 + scnt * 4
    if cur + scnt * 4 > hsz:
        return
    sinfo = struct.unpack_from(f"<{scnt}I", hbuf, cur)
    cur += scnt * 4
    tot_c = sum(x >> 29 for x in sinfo)
    if cur + tot_c * 8 != hsz:
        return

    c_idx = 0
    yielded = 0
    for s in range(scnt):
        nc = sinfo[s] >> 29
        sid = sinfo[s] & 0x1FFFFFFF
        for _ in range(nc):
            q = struct.unpack_from("<Q", hbuf, cur + c_idx * 8)[0]
            c_idx += 1
            tag = (q >> 56) & 0xFF
            sz = (q >> 28) & 0x0FFFFFFF
            off = q & 0x0FFFFFFF
            if tag == 0x5C and sz >= 0x90:
                f.seek(awc_off + off)
                pay = f.read(sz)
                if len(pay) >= 0x90 and pay[:4] == b"RSC8":
                    _, rvf, vsz_flags, psz_flags = struct.unpack_from("<4sIII", pay, 0)
                    yield {
                        "awc_off": awc_off,
                        "awc_flags": flags,
                        "stream_index": s,
                        "stream_id": sid,
                        "chunk_off": off,
                        "chunk_size": sz,
                        "rsc8_ver_flags": rvf,
                        "rsc8_virt_flags": vsz_flags,
                        "rsc8_phys_flags": psz_flags,
                        "virt": pay[0x10:],
                    }
                    yielded += 1
                    if limit_per_awc > 0 and yielded >= limit_per_awc:
                        return


def cmd_awc_facial(args):
    found = 0
    exact_blocks = 0
    total_blocks = 0
    with open(args.rpf, "rb") as f:
        if args.offset:
            off = int(args.offset, 0)
            for item in iter_awc_facial_chunks(f, off, limit_per_awc=args.limit):
                ycd = parse_clip_dictionary_full(item["virt"], max_decode_frames=max(args.frames, 1))
                if not ycd:
                    continue
                found += 1
                loc = (
                    f"AWC@0x{item['awc_off']:09X} s[{item['stream_index']}] id=0x{item['stream_id']:08X} "
                    f"RSC8(vf=0x{item['rsc8_ver_flags']:X},vsz=0x{item['rsc8_virt_flags']:X},sz={item['chunk_size']}B)"
                )
                print_ycd(found, loc, ycd, args.frames, args.tags)
            if found == 0:
                print(f"No 0x5C RSC8 facial chunks found in AWC at 0x{off:X}")
            return

        fsize = os.path.getsize(args.rpf)
        sample_fracs = [0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.92] if args.sample else None
        scanned = 0
        seen_awcs = set()
        for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb, sample_fracs, args.sample_mb):
            f.seek(win_base)
            buf = f.read(win_len)
            scanned += len(buf)
            pos = 0
            while True:
                idx = buf.find(b"ADAT", pos)
                if idx == -1:
                    break
                pos = idx + 4
                abs_awc = win_base + idx
                if abs_awc in seen_awcs:
                    continue
                seen_awcs.add(abs_awc)
                for item in iter_awc_facial_chunks(f, abs_awc, limit_per_awc=args.per_awc):
                    ycd = parse_clip_dictionary_full(item["virt"], max_decode_frames=max(args.frames, 1))
                    if not ycd:
                        continue
                    found += 1
                    for an in ycd["anims"]:
                        for blk in an["blocks"]:
                            total_blocks += 1
                            if blk["exact_layout"]:
                                exact_blocks += 1
                    if found <= args.limit:
                        loc = (
                            f"AWC@0x{item['awc_off']:09X} s[{item['stream_index']}] id=0x{item['stream_id']:08X} "
                            f"RSC8(vf=0x{item['rsc8_ver_flags']:X},sz={item['chunk_size']}B)"
                        )
                        print_ycd(found, loc, ycd, args.frames, args.tags)
                if found >= args.limit and args.stop_at_limit:
                    break
            if found >= args.limit and args.stop_at_limit:
                break

    print(
        f"\nScanned {scanned / 1024 / 1024:.2f} MiB of {args.rpf}: "
        f"decoded {found:,} AWC 0x5C RSC8 facial crClipDictionary payloads "
        f"({exact_blocks:,}/{total_blocks:,} exact crBlockStream blocks)."
    )


def resolve_paths(args: argparse.Namespace) -> None:
    """Fill an omitted archive positional with <game-dir>\\<default for the subcommand>."""
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, DEFAULT_ARCHIVES[args.cmd])


def main():
    ap = argparse.ArgumentParser(
        description="Inspect RAGE 9 crSkeletonData, crClipDictionary/crBlockStream, and AWC 0x5C RSC8 facial animations"
    )
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_sk = sub.add_parser("skeleton", help="Inspect crSkeletonData / crBoneData from .ydr/.ydd/.yft in RPF9")
    p_sk.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["skeleton"], "packs.rpf, levels.rpf, etc."))
    p_sk.add_argument("--offset", default="", help="Inspect exact RSC offset (hex/dec)")
    p_sk.add_argument("--offset-mb", type=int, default=0, help="Start scan offset in MB")
    p_sk.add_argument("--max-mb", type=int, default=16, help="Max MB to scan (0 = full file)")
    p_sk.add_argument("--sample", action="store_true", help="Sample windows across the archive")
    p_sk.add_argument("--sample-mb", type=int, default=4, help="MB per sample window")
    p_sk.add_argument("--limit", type=int, default=8, help="Max skeletons to print")
    p_sk.add_argument("--bones-limit", type=int, default=15, help="Max bones to print per skeleton")
    p_sk.add_argument("--no-verify", action="store_true", help="Skip inverse-bind matrix verification")
    p_sk.add_argument("--stop-at-limit", action="store_true", help="Stop scanning once --limit is reached")
    gta6_paths.add_game_dir_arg(p_sk, suppress=True)
    p_sk.set_defaults(func=cmd_skeleton)

    p_cl = sub.add_parser("clip", help="Inspect crClipDictionary, crTags/crProperties, and crBlockStream curves")
    p_cl.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["clip"], "anim.rpf"))
    p_cl.add_argument("--offset", default="", help="Inspect exact .ycd RSC offset (hex/dec)")
    p_cl.add_argument("--offset-mb", type=int, default=0, help="Start scan offset in MB")
    p_cl.add_argument("--max-mb", type=int, default=16, help="Max MB to scan")
    p_cl.add_argument("--sample", action="store_true", help="Sample windows across anim.rpf")
    p_cl.add_argument("--sample-mb", type=int, default=4, help="MB per sample window")
    p_cl.add_argument("--limit", type=int, default=8, help="Max .ycd dictionaries to print")
    p_cl.add_argument("--frames", type=int, default=5, help="Decoded keyframe samples to print per animation")
    p_cl.add_argument("--tags", action="store_true", help="Print detailed crProperties and crTags entries")
    gta6_paths.add_game_dir_arg(p_cl, suppress=True)
    p_cl.set_defaults(func=cmd_clip)

    p_aw = sub.add_parser("awc-facial", help="Extract & decode AWC 0x5C RSC8 facial/gesture animations in audio.rpf")
    p_aw.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["awc-facial"], "audio.rpf"))
    p_aw.add_argument("--offset", default="", help="Inspect exact AWC container offset (hex/dec)")
    p_aw.add_argument("--offset-mb", type=int, default=0, help="Start scan offset in MB")
    p_aw.add_argument("--max-mb", type=int, default=32, help="Max MB to scan")
    p_aw.add_argument("--sample", action="store_true", help="Sample windows across audio.rpf")
    p_aw.add_argument("--sample-mb", type=int, default=8, help="MB per sample window")
    p_aw.add_argument("--limit", type=int, default=8, help="Max 0x5C facial clips to print")
    p_aw.add_argument("--per-awc", type=int, default=4, help="Max 0x5C streams to decode per AWC container")
    p_aw.add_argument("--frames", type=int, default=5, help="Decoded 60fps keyframe samples to print")
    p_aw.add_argument("--tags", action="store_true", help="Print detailed crProperties and crTags entries")
    p_aw.add_argument("--stop-at-limit", action="store_true", help="Stop scanning once --limit is reached")
    gta6_paths.add_game_dir_arg(p_aw, suppress=True)
    p_aw.set_defaults(func=cmd_awc_facial)

    args = ap.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
