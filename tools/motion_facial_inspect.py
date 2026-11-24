#!/usr/bin/env python3
"""
motion_facial_inspect.py - RAGE 9 Next-Gen Animation, Motion Matching, Rig & Facial Systems Inspector

Standalone zero-dependency Python 3 CLI (stdlib only) for scanning and decoding GTA VI
(Xbox Series X|S / RAGE 9) next-gen animation and facial streaming store resources:
  - motion-matcher : Scan/inspect MotionMatcherStore (#mmd / .motionmatcher) and Motion (.motion)
                     databases in anim.rpf (0x1018BD000..0x105AF4FFF).
  - pose-matcher   : Inspect PoseMatcherStore (#pmd / .pmdb) databases in anim.rpf (0x105AF5000),
                     including bone weights, inverse weights, embedded crSkeletonData, and pose samples.
  - rig            : Inspect RigStore (#rd / RIG\\x02 + RIG0) compiled deformation/facial/vehicle
                     rig dictionaries and rage__crRigSetManager (RBF0) in anim.rpf.
  - frame-filter   : Inspect FrameFilterStore (#fd / .iff) bone/track weight filters in anim.rpf.
  - joint-limits   : Inspect JointLimitDictStore (#jd) 144-byte crJointRotationLimit twist +
                     8-point swing-cone records in anim.rpf.
  - facial-compute : Scan/inspect packs.rpf facial DOF setup tables (FacialTranslation 0x364D3BDB),
                     ComputeGraphStore, GPU float16 LUT/constant buffers, virtual index tables,
                     and SecMotion hair bound modifier databases, with optional live cross-link
                     verification against audio.rpf 0x5C RSC8 facial clips.
"""

import argparse
import math
import os
import re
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
    "motion-matcher": "anim.rpf",
    "pose-matcher": "anim.rpf",
    "rig": "anim.rpf",
    "frame-filter": "anim.rpf",
    "joint-limits": "anim.rpf",
    "facial-compute": "packs.rpf",
}
# Archive used by a bare `facial-compute --cross-link-awc` (no value).
CROSS_LINK_AWC_REL = "audio.rpf"
_BARE = "\0bare"  # argparse const for a bare optional-path flag


# ---------------------------------------------------------------------------
# Common RAGE 9 helpers
# ---------------------------------------------------------------------------

def align16(n: int) -> int:
    return (n + 15) & ~15


def is_vptr(p: int) -> bool:
    return (p >> 28) == 5 and (p >> 32) == 0


def voff(p: int) -> int:
    return p & 0x0FFFFFFF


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


def read_atstring(buf: bytes, off: int) -> str:
    """Decode RAGE 9 atString (either heap pointer + u16 len/cap, or 16-byte SSO inline string)."""
    if off < 0 or off + 16 > len(buf):
        return ""
    p = struct.unpack_from("<Q", buf, off)[0]
    if is_vptr(p):
        slen, scap = struct.unpack_from("<HH", buf, off + 8)
        vo = voff(p)
        if 0 < slen <= 512 and vo + slen <= len(buf):
            raw = buf[vo : vo + slen]
            if all(32 <= b < 127 for b in raw):
                return raw.decode("ascii")
        return read_cstr(buf, vo)
    # Check Small String Optimization (SSO): byte +15 has bit 7 set (0x80 | len)
    tag = buf[off + 15]
    if 0x80 <= tag <= 0x8F:
        slen = tag & 0x0F
        raw = buf[off : off + slen]
        if slen > 0 and all(32 <= b < 127 for b in raw):
            return raw.decode("ascii")
    # Fallback: null-terminated inline ASCII inside the 16-byte slot (e.g. "dog", "horse", "dead")
    end = buf.find(b"\x00", off, off + 15)
    if end > off:
        raw = buf[off:end]
        if all(32 <= b < 127 for b in raw):
            return raw.decode("ascii")
    return ""


def float16_to_float(h: int) -> float:
    """Decode IEEE 754 binary16 (uint16) to Python float without numpy."""
    s = (h >> 15) & 1
    e = (h >> 10) & 0x1F
    m = h & 0x3FF
    if e == 0:
        if m == 0:
            return -0.0 if s else 0.0
        val = (m / 1024.0) * (2.0 ** -14)
    elif e == 31:
        val = float("inf") if m == 0 else float("nan")
    else:
        val = (1.0 + m / 1024.0) * (2.0 ** (e - 15))
    return -val if s else val


def decompress_zlib_stream(f, offset: int, step: int = 256 * 1024):
    """Decompress one complete zlib stream starting at `offset`; returns (data, compressed_len)."""
    f.seek(offset)
    hdr = f.read(2)
    if hdr not in (b"\x78\xda", b"\x78\x9c", b"\x78\x01"):
        return None, 0
    f.seek(offset)
    d = zlib.decompressobj()
    out = bytearray()
    total_read = 0
    while not d.eof:
        chunk = f.read(step)
        if not chunk:
            break
        total_read += len(chunk)
        try:
            out.extend(d.decompress(chunk))
        except Exception:
            return None, 0
    if not out:
        return None, 0
    comp_len = total_read - len(d.unused_data)
    return bytes(out), comp_len


def read_rsc_virtual(f, base: int, max_chunks: int = 256):
    """Decompress all virtual-segment zlib chunks of an RPF9 RSC resource at `base`."""
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None
    cur = base + 16
    out = bytearray()
    for _ in range(max_chunks):
        part, comp = decompress_zlib_stream(f, cur)
        if part is None:
            break
        out.extend(part)
        cur = align16(cur + comp)
        if len(part) % 0x10000 != 0:
            break
    return bytes(out) if out else None


def read_rsc_segments(f, base: int, max_chunks: int = 32):
    """Return (virtual_bytes, physical_bytes) for an RPF9 RSC resource at `base`."""
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None, None
    cur = base + 16
    virt = bytearray()
    phys = bytearray()
    in_phys = False
    for _ in range(max_chunks):
        part, comp = decompress_zlib_stream(f, cur)
        if part is None:
            break
        if not in_phys:
            virt.extend(part)
            if len(part) % 0x10000 != 0:
                in_phys = True
        else:
            phys.extend(part)
            if len(part) % 0x10000 != 0:
                break
        cur = align16(cur + comp)
    return (bytes(virt) if virt else None), bytes(phys)


def read_multichunk_zlib(f, base: int, max_chunks: int = 128):
    """Read a standalone multi-chunk (64 KB paged) zlib asset (e.g. RBF0 or PSO)."""
    cur = base
    out = bytearray()
    for _ in range(max_chunks):
        part, comp = decompress_zlib_stream(f, cur)
        if part is None:
            break
        out.extend(part)
        cur = align16(cur + comp)
        if len(part) % 0x10000 != 0:
            break
    return bytes(out) if out else None


# Known RAGE 9 bone & track hashes for readable annotations
KNOWN_BONES = {
    joaat(n): n
    for n in [
        "SKEL_ROOT", "SKEL_Pelvis", "SKEL_Spine_Root", "SKEL_Spine0", "SKEL_Spine1",
        "SKEL_Spine2", "SKEL_Spine3", "SKEL_Spine4", "SKEL_Spine5", "SKEL_Neck_1",
        "SKEL_Neck_2", "SKEL_Head",
        "SKEL_L_Clavicle", "SKEL_L_UpperArm", "SKEL_L_Forearm", "SKEL_L_Hand",
        "SKEL_R_Clavicle", "SKEL_R_UpperArm", "SKEL_R_Forearm", "SKEL_R_Hand",
        "SKEL_L_Thigh", "SKEL_L_Calf", "SKEL_L_Foot", "SKEL_L_Toe0",
        "SKEL_R_Thigh", "SKEL_R_Calf", "SKEL_R_Foot", "SKEL_R_Toe0",
        "IK_Root", "IK_Head", "IK_L_Hand", "IK_R_Hand", "IK_L_Foot", "IK_R_Foot",
        "PH_L_Hand", "PH_R_Hand", "PH_Head",
        "FACIAL_C_FacialRoot",
    ]
}

KNOWN_TRACK_TYPES = {
    joaat(n): n
    for n in [
        "BoneRotation", "BoneTranslation", "BoneScale",
        "GenericControl", "GenericTranslation", "GenericRotation",
        "CameraTranslation", "CameraRotation", "FirstPersonCameraWeight",
        "FacialTranslation", "FacialRotation", "FacialControl",
        "AnchorLocation", "AnchorDistance",
    ]
}


def fmt_bone(h: int) -> str:
    return KNOWN_BONES.get(h, f"0x{h:08X}")


def fmt_track(h: int) -> str:
    return KNOWN_TRACK_TYPES.get(h, f"0x{h:08X}")


def fmt_guid(raw: bytes) -> str:
    if len(raw) != 16:
        return raw.hex()
    return raw.hex()


def walk_atmap(virt: bytes, map_off: int):
    """Walk a RAGE 9 atMap<uint32, T*> at `map_off` (+0x00 bptr, +0x08 u16 bcnt, +0x10 u16 ecnt)."""
    if map_off + 0x18 > len(virt):
        return 0, 0, []
    bptr = struct.unpack_from("<Q", virt, map_off)[0]
    bcnt = struct.unpack_from("<H", virt, map_off + 0x08)[0]
    ecnt = struct.unpack_from("<H", virt, map_off + 0x10)[0]
    if not is_vptr(bptr) or bcnt == 0 or bcnt > 16384:
        return bcnt, ecnt, []
    bo = voff(bptr)
    if bo + bcnt * 8 > len(virt):
        return bcnt, ecnt, []
    entries = []
    for bi in range(bcnt):
        ep = struct.unpack_from("<Q", virt, bo + bi * 8)[0]
        guard = 0
        while is_vptr(ep) and guard < 64:
            eo = voff(ep)
            if eo + 24 > len(virt):
                break
            h, val_ptr, nxt = struct.unpack_from("<QQQ", virt, eo)
            entries.append((h & 0xFFFFFFFF, val_ptr))
            ep = nxt
            guard += 1
    return bcnt, ecnt, entries


def parse_embedded_skel_summary(virt: bytes, skel_off: int):
    """Verify and summarize an embedded crSkeletonData at `skel_off`."""
    if skel_off < 0 or skel_off + 0x78 > len(virt):
        return None
    vt, z8, rc = struct.unpack_from("<QQQ", virt, skel_off)
    if vt != 0 or z8 != 0 or not (1 <= rc <= 64):
        return None
    hs, he = struct.unpack_from("<II", virt, skel_off + 0x18)
    p_hash, p_bones, p_inv, p_loc, p_par = struct.unpack_from("<5Q", virt, skel_off + 0x20)
    if not all(is_vptr(p) for p in (p_hash, p_bones, p_inv, p_loc, p_par)):
        return None
    nb1, nb2 = struct.unpack_from("<HH", virt, skel_off + 0x6C)
    if not (1 <= nb1 <= 2048) or nb1 != nb2:
        return None
    bones = []
    bo = voff(p_bones)
    for i in range(nb1):
        if bo + (i + 1) * 0x50 > len(virt):
            break
        nptr = struct.unpack_from("<Q", virt, bo + i * 0x50 + 0x30)[0]
        bones.append(read_cstr(virt, voff(nptr)) if is_vptr(nptr) else f"bone_{i}")
    return {"num_bones": nb1, "hash_slots": hs, "hash_entries": he, "bones": bones}


# ---------------------------------------------------------------------------
# 1. MotionMatcherStore (#mmd / .motionmatcher) & Motion (.motion)
# ---------------------------------------------------------------------------

def parse_motion_or_mmd(virt: bytes):
    """Parse a MotionMatcher (.motionmatcher) or Motion (.motion) dictionary RSC."""
    if not virt or len(virt) < 0xC0:
        return None
    vt, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vt != 0 or not is_vptr(pmap) or virt[0x10:0x38] != b"\x00" * 40:
        return None
    if (struct.unpack_from("<I", virt, 0x70)[0]) == 0x02474952:  # RIG\x02
        return None
    if struct.unpack_from("<Q", virt, 0x70)[0] == 0x1C:  # PoseMatcher
        return None

    dict_name = read_atstring(virt, 0x38)
    bcnt, ecnt, entries = walk_atmap(virt, 0x48)
    dict_hash = struct.unpack_from("<I", virt, 0x68)[0]
    if not entries:
        return None

    # Inspect first entry to classify .motionmatcher vs .motion
    parsed_entries = []
    kind = None
    for h, vp in entries:
        if not is_vptr(vp):
            continue
        vo = voff(vp)
        if vo + 0x80 > len(virt):
            continue
        # Check .motionmatcher: name at +0x38, GUID at +0x28..+0x37, data_ptr at +0x20
        nm_mmd = read_atstring(virt, vo + 0x38)
        nm_mot = read_atstring(virt, vo + 0x30)
        if nm_mmd.endswith(".motionmatcher"):
            kind = "motionmatcher"
            guid = fmt_guid(virt[vo + 0x28 : vo + 0x38])
            data_ptr = struct.unpack_from("<Q", virt, vo + 0x20)[0]
            skel_info = None
            ch_count = 0
            grp_count = 0
            if is_vptr(data_ptr):
                do = voff(data_ptr)
                if do + 0x60 <= len(virt):
                    skel_ptr = struct.unpack_from("<Q", virt, do + 0x28)[0]
                    if is_vptr(skel_ptr):
                        skel_info = parse_embedded_skel_summary(virt, voff(skel_ptr))
                    ch_count = struct.unpack_from("<I", virt, do + 0x38)[0] & 0xFFFF
                    grp_count = struct.unpack_from("<I", virt, do + 0x48)[0] & 0xFFFF
            parsed_entries.append({
                "hash": h,
                "name": nm_mmd,
                "guid": guid,
                "skel": skel_info,
                "channels": ch_count,
                "groups": grp_count,
            })
        elif nm_mot.endswith(".motion"):
            kind = "motion"
            clip_refs_ptr, clip_refs_cnt, _ = struct.unpack_from("<QHH", virt, vo + 0x60)
            clip_meta_ptr, clip_meta_cnt, _ = struct.unpack_from("<QHH", virt, vo + 0x70)
            clips = []
            if is_vptr(clip_refs_ptr) and clip_refs_cnt <= 256:
                ro = voff(clip_refs_ptr)
                mo = voff(clip_meta_ptr) if is_vptr(clip_meta_ptr) else -1
                for ci in range(clip_refs_cnt):
                    if ro + (ci + 1) * 16 > len(virt):
                        break
                    _, c_hash, d_hash = struct.unpack_from("<QII", virt, ro + ci * 16)
                    dur = 0.0
                    if mo >= 0 and mo + (ci + 1) * 40 <= len(virt):
                        dur = struct.unpack_from("<f", virt, mo + ci * 40)[0]
                    clips.append({"dict_hash": d_hash, "clip_hash": c_hash, "duration": dur})
            parsed_entries.append({
                "hash": h,
                "name": nm_mot,
                "clip_count": clip_refs_cnt,
                "clips": clips,
            })

    if not kind:
        return None
    return {
        "kind": kind,
        "dict_name": dict_name,
        "dict_hash": dict_hash,
        "buckets": bcnt,
        "entry_count": ecnt,
        "virt_size": len(virt),
        "entries": parsed_entries,
    }


def cmd_motion_matcher(args):
    with open(args.rpf, "rb") as f:
        if args.offset:
            off = int(args.offset, 0)
            virt = read_rsc_virtual(f, off)
            res = parse_motion_or_mmd(virt)
            if not res:
                print(f"No MotionMatcher / Motion RSC at 0x{off:X}")
                return
            _print_mmd(1, off, res, args.details)
            return

        r_start = int(args.start, 0)
        r_end = int(args.end, 0) if args.end else os.path.getsize(args.rpf)
        counts = Counter()
        shown = 0
        pos = r_start
        while pos < r_end:
            f.seek(pos)
            buf = f.read(min(16 * 1024 * 1024, r_end - pos))
            if not buf:
                break
            for rel in range(0, len(buf) - 0x20, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] not in (b"\x78\xda", b"\x78\x9c"):
                    continue
                off = pos + rel
                virt = read_rsc_virtual(f, off, max_chunks=4)
                res = parse_motion_or_mmd(virt)
                if not res:
                    continue
                if args.kind != "all" and res["kind"] != args.kind:
                    continue
                counts[res["kind"]] += 1
                if shown < args.limit:
                    shown += 1
                    _print_mmd(shown, off, res, args.details)
            pos += len(buf)
        print(
            f"\nScanned 0x{r_start:09X}..0x{r_end:09X}: "
            f"motionmatcher={counts['motionmatcher']:,}, motion={counts['motion']:,}"
        )


def _print_mmd(idx: int, off: int, res: dict, details: bool):
    tag = "MMD" if res["kind"] == "motionmatcher" else "MOT"
    print(
        f"[{tag} #{idx:3d}] @ 0x{off:09X}  dict={res['dict_name']!r:<48s}  "
        f"hash=0x{res['dict_hash']:08X}  entries={res['entry_count']}  virt={res['virt_size']:,}B"
    )
    for e in res["entries"][:4]:
        if res["kind"] == "motionmatcher":
            sk = e["skel"]
            sk_s = f"skel={sk['num_bones']} bones" if sk else "skel=none"
            print(
                f"    entry: {e['name']:<32s}  hash=0x{e['hash']:08X}  {sk_s}  "
                f"ch={e['channels']}  groups={e['groups']}  guid={e['guid']}"
            )
            if details and sk:
                print(f"      bones[:8]: {', '.join(sk['bones'][:8])}")
        else:
            print(f"    entry: {e['name']:<32s}  hash=0x{e['hash']:08X}  clips={e['clip_count']}")
            if details:
                for ci, cl in enumerate(e["clips"][:6]):
                    print(
                        f"      clip[{ci}]: dict=0x{cl['dict_hash']:08X}  "
                        f"clip=0x{cl['clip_hash']:08X}  dur={cl['duration']:.3f}s"
                    )


# ---------------------------------------------------------------------------
# 2. PoseMatcherStore (#pmd / .pmdb)
# ---------------------------------------------------------------------------

def parse_pose_matcher(virt: bytes):
    if not virt or len(virt) < 0x90:
        return None
    vt, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vt != 0 or not is_vptr(pmap) or virt[0x10:0x38] != b"\x00" * 40:
        return None
    if struct.unpack_from("<Q", virt, 0x70)[0] != 0x1C:
        return None
    dict_name = read_atstring(virt, 0x38)
    bcnt, ecnt, entries = walk_atmap(virt, 0x48)
    dict_hash = struct.unpack_from("<I", virt, 0x68)[0]
    pms = []
    for h, vp in entries:
        if not is_vptr(vp):
            continue
        vo = voff(vp)
        if vo + 0x78 > len(virt):
            continue
        samples_ptr, samples_cnt, _ = struct.unpack_from("<QHH", virt, vo + 0x20)
        bones_ptr, bones_cnt, _ = struct.unpack_from("<QHH", virt, vo + 0x30)
        entry_name = read_atstring(virt, vo + 0x40)
        skel_ptr = struct.unpack_from("<Q", virt, vo + 0x50)[0]
        dt = struct.unpack_from("<f", virt, vo + 0x68)[0]

        bone_weights = []
        if is_vptr(bones_ptr) and voff(bones_ptr) + bones_cnt * 16 <= len(virt):
            bo = voff(bones_ptr)
            for i in range(bones_cnt):
                bh, w, inv_w, _ = struct.unpack_from("<Ifff", virt, bo + i * 16)
                bone_weights.append({"bone_hash": bh, "weight": w, "inv_weight": inv_w})

        samples = []
        if is_vptr(samples_ptr) and voff(samples_ptr) + samples_cnt * 8 <= len(virt):
            so = voff(samples_ptr)
            for i in range(samples_cnt):
                sp = struct.unpack_from("<Q", virt, so + i * 8)[0]
                if not is_vptr(sp):
                    continue
                spo = voff(sp)
                if spo + 0x30 > len(virt):
                    continue
                d_hash, c_hash = struct.unpack_from("<II", virt, spo + 0x00)
                w, flags = struct.unpack_from("<fI", virt, spo + 0x08)
                pose_ptr = struct.unpack_from("<Q", virt, spo + 0x20)[0]
                rot_cnt = trn_cnt = 0
                if is_vptr(pose_ptr) and voff(pose_ptr) + 0x20 <= len(virt):
                    po = voff(pose_ptr)
                    rot_cnt = struct.unpack_from("<H", virt, po + 0x08)[0]
                    trn_cnt = struct.unpack_from("<H", virt, po + 0x18)[0]
                samples.append({
                    "dict_hash": d_hash,
                    "clip_hash": c_hash,
                    "weight": w,
                    "flags": flags,
                    "rot_count": rot_cnt,
                    "trn_count": trn_cnt,
                })

        skel = parse_embedded_skel_summary(virt, voff(skel_ptr)) if is_vptr(skel_ptr) else None
        pms.append({
            "hash": h,
            "name": entry_name,
            "sample_interval": dt,
            "fps": (1.0 / dt) if dt > 1e-5 else 0.0,
            "skel": skel,
            "bone_weights": bone_weights,
            "samples": samples,
        })
    return {
        "dict_name": dict_name,
        "dict_hash": dict_hash,
        "virt_size": len(virt),
        "pms": pms,
    }


def cmd_pose_matcher(args):
    off = int(args.offset, 0)
    with open(args.rpf, "rb") as f:
        virt = read_rsc_virtual(f, off)
    res = parse_pose_matcher(virt)
    if not res:
        print(f"No PoseMatcher (#pmd) found at 0x{off:X}")
        return
    print(
        f"[PMD] @ 0x{off:09X}  dict={res['dict_name']!r}  hash=0x{res['dict_hash']:08X}  "
        f"virt={res['virt_size']:,}B"
    )
    for pm in res["pms"]:
        sk = pm["skel"]
        sk_s = f"{sk['num_bones']} bones" if sk else "none"
        print(
            f"  entry: {pm['name']}  hash=0x{pm['hash']:08X}  dt={pm['sample_interval']:.6f}s "
            f"({pm['fps']:.1f} fps)  skel={sk_s}  weighted_bones={len(pm['bone_weights'])}  "
            f"pose_samples={len(pm['samples'])}"
        )
        print("  Matched bone weights (w * inv_w verification):")
        for i, bw in enumerate(pm["bone_weights"]):
            prod = bw["weight"] * bw["inv_weight"]
            print(
                f"    [{i:2d}] {fmt_bone(bw['bone_hash']):<18s} (0x{bw['bone_hash']:08X})  "
                f"w={bw['weight']:8.4f}  inv_w={bw['inv_weight']:8.4f}  w*inv_w={prod:.6f}"
            )
        print(f"  Pose samples (showing up to {args.samples}):")
        for i, s in enumerate(pm["samples"][: args.samples]):
            print(
                f"    [{i:2d}] dict=0x{s['dict_hash']:08X}  clip=0x{s['clip_hash']:08X}  "
                f"w={s['weight']:.2f}  flags={s['flags']}  pose_arrays=({s['rot_count']}, {s['trn_count']})"
            )


# ---------------------------------------------------------------------------
# 3. RigStore (#rd / RIG\x02 + RIG0) & rage__crRigSetManager (RBF0)
# ---------------------------------------------------------------------------

KNOWN_RIG2_OFFSETS = [0x105AF8000, 0x105B03000, 0x105B45000, 0x10608B000]


def parse_rig_dictionary(virt: bytes):
    if not virt or len(virt) < 0x80:
        return None
    vt, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vt != 0 or not is_vptr(pmap):
        return None
    if struct.unpack_from("<I", virt, 0x70)[0] != 0x02474952:  # "RIG\x02"
        return None
    dict_name = read_atstring(virt, 0x38)
    bcnt, ecnt, entries = walk_atmap(virt, 0x48)
    dict_hash = struct.unpack_from("<I", virt, 0x68)[0]
    rigs = []
    valid_rig0 = 0
    total_payload = 0
    for h, rp in entries:
        if not is_vptr(rp):
            continue
        ro = voff(rp)
        if ro + 0x28 > len(virt):
            continue
        blob_ptr = struct.unpack_from("<Q", virt, ro + 0x20)[0]
        if not is_vptr(blob_ptr):
            continue
        bo = voff(blob_ptr)
        if bo + 0x120 > len(virt):
            continue
        m2 = virt[bo : bo + 4]
        psz = struct.unpack_from("<I", virt, bo + 4)[0]
        r0_off = bo + 0x100
        m0 = virt[r0_off : r0_off + 4]
        if m2 == b"RIG\x02" and m0 == b"RIG0":
            valid_rig0 += 1
            total_payload += psz
            r0_flags, r0_sz = struct.unpack_from("<II", virt, r0_off + 4)
            nsec = struct.unpack_from("<I", virt, r0_off + 0x10)[0]
            sec_offs = struct.unpack_from(f"<{min(nsec, 8)}I", virt, r0_off + 0x14) if nsec <= 16 else ()
            rigs.append({
                "hash": h,
                "payload_size": psz,
                "rig0_flags": r0_flags,
                "num_sections": nsec,
                "section_offsets": sec_offs,
            })
    return {
        "dict_name": dict_name,
        "dict_hash": dict_hash,
        "virt_size": len(virt),
        "buckets": bcnt,
        "entry_count": ecnt,
        "valid_rig0": valid_rig0,
        "total_payload_bytes": total_payload,
        "rigs": rigs,
    }


def cmd_rig(args):
    with open(args.rpf, "rb") as f:
        if args.rigset_manager:
            off = int(args.rigset_manager, 0)
            data = read_multichunk_zlib(f, off)
            if not data or data[:4] != b"RBF0":
                print(f"No RBF0 rage__crRigSetManager at 0x{off:X}")
                return
            rigsets = re.findall(rb"anim/rigset/[A-Za-z0-9_/@.-]+", data)
            rigpaths = re.findall(rb"anim/rig/[A-Za-z0-9_/@.-]+", data)
            dicts = Counter(re.findall(rb"(canonical@legacy|canonical@source|generated@source|pipelined@source)", data))
            print(f"[RBF0 rage__crRigSetManager] @ 0x{off:09X}  uncomp={len(data):,}B")
            print(f"  unique rigsets={len(set(rigsets)):,}  unique rig paths={len(set(rigpaths)):,}")
            print("  dictionary refs:", {k.decode(): v for k, v in dicts.items()})
            for s in sorted(set(rigpaths))[: args.limit]:
                print(f"    {s.decode()}")
            return

        offsets = [int(args.offset, 0)] if args.offset else KNOWN_RIG2_OFFSETS
        tot_rigs = 0
        tot_valid = 0
        for off in offsets:
            virt = read_rsc_virtual(f, off, max_chunks=256)
            res = parse_rig_dictionary(virt)
            if not res:
                print(f"No RIG2 dictionary at 0x{off:09X}")
                continue
            tot_rigs += res["entry_count"]
            tot_valid += res["valid_rig0"]
            print(
                f"[RIG2] @ 0x{off:09X}  name={res['dict_name']!r:<18s}  hash=0x{res['dict_hash']:08X}  "
                f"virt={res['virt_size']:10,d}B  rigs={res['entry_count']:4d}  "
                f"RIG0_ok={res['valid_rig0']:4d}  payload={res['total_payload_bytes']:,}B"
            )
            for r in res["rigs"][: args.limit]:
                so_s = ",".join(f"0x{x:X}" for x in r["section_offsets"])
                print(
                    f"    rig hash=0x{r['hash']:08X}  size={r['payload_size']:6,d}B  "
                    f"flags=0x{r['rig0_flags']:08X}  secs({r['num_sections']})=[{so_s}]"
                )
        if len(offsets) > 1:
            print(f"\nTotal across {len(offsets)} RIG2 dictionaries: {tot_rigs:,} rigs ({tot_valid:,} valid RIG0 blobs).")


# ---------------------------------------------------------------------------
# 4. FrameFilterStore (#fd / .iff)
# ---------------------------------------------------------------------------

KNOWN_FD_OFFSETS = [0x01AD59000, 0x01AD5A000, 0x01AD5B000, 0x01AD5C000, 0x01AD5D000, 0x01AD67000, 0x01AD68000]


def parse_frame_filter_dict(virt: bytes):
    if not virt or len(virt) < 0x40:
        return None
    vt, pmap, z10, rc = struct.unpack_from("<4Q", virt, 0x00)
    if vt != 0 or not is_vptr(pmap) or z10 != 0 or rc != 1:
        return None
    hp, hc, _ = struct.unpack_from("<QHH", virt, 0x20)
    dp, dc, _ = struct.unpack_from("<QHH", virt, 0x30)
    if not is_vptr(hp) or not is_vptr(dp) or dc == 0 or dc != hc or dc > 2048:
        return None
    filters = []
    ho, do = voff(hp), voff(dp)
    for i in range(dc):
        h = struct.unpack_from("<I", virt, ho + i * 4)[0]
        ep = struct.unpack_from("<Q", virt, do + i * 8)[0]
        if not is_vptr(ep):
            continue
        eo = voff(ep)
        if eo + 0x38 > len(virt):
            continue
        ref_c, sig = struct.unpack_from("<II", virt, eo + 0x08)
        ftype = struct.unpack_from("<I", virt, eo + 0x10)[0]
        fname = read_atstring(virt, eo + 0x18)
        arr_p, arr_c, arr_cap = struct.unpack_from("<QHH", virt, eo + 0x28)
        rules = []
        if is_vptr(arr_p) and arr_c > 0 and voff(arr_p) + arr_c * 0x30 <= len(virt):
            ao = voff(arr_p)
            for ri in range(arr_c):
                ro = ao + ri * 0x30
                bh, w = struct.unpack_from("<If", virt, ro)
                th = struct.unpack_from("<I", virt, ro + 0x28)[0]
                rules.append({"bone_hash": bh, "weight": w, "track_type": th})
        filters.append({
            "hash": h,
            "name": fname,
            "sig": sig,
            "type": ftype,
            "rule_count": arr_c,
            "rules": rules,
        })
    return {"virt_size": len(virt), "count": dc, "filters": filters}


def cmd_frame_filter(args):
    offsets = [int(args.offset, 0)] if args.offset else KNOWN_FD_OFFSETS
    tot = 0
    with open(args.rpf, "rb") as f:
        for off in offsets:
            virt = read_rsc_virtual(f, off, max_chunks=32)
            res = parse_frame_filter_dict(virt)
            if not res:
                print(f"No FrameFilter dictionary at 0x{off:09X}")
                continue
            tot += res["count"]
            print(f"[#fd FrameFilterDict] @ 0x{off:09X}  filters={res['count']:3d}  virt={res['virt_size']:,}B")
            for fl in res["filters"][: args.limit]:
                print(
                    f"    {fl['name']:<48s}  hash=0x{fl['hash']:08X}  type=0x{fl['type']:X}  rules={fl['rule_count']}"
                )
                if args.entries:
                    for r in fl["rules"][: args.entries]:
                        print(
                            f"      bone={fmt_bone(r['bone_hash']):<18s} (0x{r['bone_hash']:08X})  "
                            f"w={r['weight']:.3f}  track={fmt_track(r['track_type'])}"
                        )
    if len(offsets) > 1:
        print(f"\nTotal across {len(offsets)} FrameFilter dictionaries: {tot:,} filters.")


# ---------------------------------------------------------------------------
# 5. JointLimitDictStore (#jd)
# ---------------------------------------------------------------------------

KNOWN_JD_OFFSETS = [0x0F9D00000, 0x0F9D01000, 0x0F9D02000]


def parse_joint_limit_dict(virt: bytes):
    if not virt or len(virt) < 0x40:
        return None
    vt, pmap, z10, rc = struct.unpack_from("<4Q", virt, 0x00)
    if vt != 0 or not is_vptr(pmap) or z10 != 0 or rc != 1:
        return None
    hp, hc, _ = struct.unpack_from("<QHH", virt, 0x20)
    dp, dc, _ = struct.unpack_from("<QHH", virt, 0x30)
    if not is_vptr(hp) or not is_vptr(dp) or dc == 0 or dc != hc or dc > 512:
        return None
    sets = []
    ho, do = voff(hp), voff(dp)
    for i in range(dc):
        h = struct.unpack_from("<I", virt, ho + i * 4)[0]
        ep = struct.unpack_from("<Q", virt, do + i * 8)[0]
        if not is_vptr(ep):
            continue
        eo = voff(ep)
        if eo + 0x68 > len(virt):
            continue
        jcnt, jcap = struct.unpack_from("<II", virt, eo + 0x18)
        jptr = struct.unpack_from("<Q", virt, eo + 0x20)[0]
        sname = read_atstring(virt, eo + 0x58)
        joints = []
        if is_vptr(jptr) and voff(jptr) + jcnt * 0x90 <= len(virt):
            jo = voff(jptr)
            for ji in range(jcnt):
                jbo = jo + ji * 0x90
                q0 = struct.unpack_from("<4f", virt, jbo + 0x00)
                tmin, tmax = struct.unpack_from("<ff", virt, jbo + 0x10)
                # 8 control points laid out at +0x20, +0x2C, +0x38, +0x44, +0x50, +0x5C, +0x68, +0x74 (stride 12B)
                cp_angles = [struct.unpack_from("<f", virt, jbo + 0x20 + c * 12)[0] for c in range(8)]
                ncp, jflags = struct.unpack_from("<II", virt, jbo + 0x78)
                bhash = struct.unpack_from("<I", virt, jbo + 0x80)[0]
                joints.append({
                    "bone_hash": bhash,
                    "zero_rot": q0,
                    "twist_min": tmin,
                    "twist_max": tmax,
                    "swing_angles": cp_angles[: min(ncp, 8)],
                    "num_cp": ncp,
                    "flags": jflags,
                })
        sets.append({"hash": h, "name": sname, "joint_count": jcnt, "joints": joints})
    return {"virt_size": len(virt), "count": dc, "sets": sets}


def cmd_joint_limits(args):
    offsets = [int(args.offset, 0)] if args.offset else KNOWN_JD_OFFSETS
    tot_sets = 0
    tot_joints = 0
    with open(args.rpf, "rb") as f:
        for off in offsets:
            virt = read_rsc_virtual(f, off)
            res = parse_joint_limit_dict(virt)
            if not res:
                print(f"No JointLimitDict at 0x{off:09X}")
                continue
            tot_sets += res["count"]
            print(f"[#jd JointLimitDict] @ 0x{off:09X}  sets={res['count']:2d}  virt={res['virt_size']:,}B")
            for s in res["sets"]:
                tot_joints += s["joint_count"]
                print(f"    set={s['name']!r:<34s}  hash=0x{s['hash']:08X}  joints={s['joint_count']:2d}")
                if args.joints:
                    for j in s["joints"][: args.joints]:
                        tmin_d = math.degrees(j["twist_min"])
                        tmax_d = math.degrees(j["twist_max"])
                        sw_s = ",".join(f"{a:.2f}" for a in j["swing_angles"])
                        print(
                            f"      {fmt_bone(j['bone_hash']):<18s} (0x{j['bone_hash']:08X})  "
                            f"twist=[{j['twist_min']:+.3f},{j['twist_max']:+.3f}] rad "
                            f"([{tmin_d:+.1f},{tmax_d:+.1f}] deg)  cp={j['num_cp']}  swing=[{sw_s}]"
                        )
    if len(offsets) > 1:
        print(f"\nTotal across {len(offsets)} JointLimit dictionaries: {tot_sets} sets, {tot_joints} joint limits.")


# ---------------------------------------------------------------------------
# 6. packs.rpf Facial DOF Setup, ComputeGraph, Float16 LUTs & SecMotion
# ---------------------------------------------------------------------------

def load_awc_facial_hashes(audio_rpf: str, awc_offset: int = 0x5A629E000):
    """Extract the 90 FacialTranslation (0x364D3BDB) bone_hashes from an audio.rpf 0x5C RSC8 clip."""
    with open(audio_rpf, "rb") as f:
        f.seek(awc_offset)
        buf = f.read(256 * 1024)
    r8 = buf.find(b"RSC8")
    if r8 < 0:
        return set()
    vsize = struct.unpack_from("<I", buf, r8 + 8)[0] & ~0xF
    virt = buf[r8 + 16 : r8 + 16 + vsize]
    ap = struct.unpack_from("<Q", virt, 0x70)[0]
    if not is_vptr(ap):
        return set()
    adp = struct.unpack_from("<Q", virt, voff(ap))[0]
    abp = struct.unpack_from("<Q", virt, voff(adp) + 0x48)[0]
    abc = struct.unpack_from("<H", virt, voff(adp) + 0x50)[0]
    bones = set()
    for b in range(abc):
        ep = struct.unpack_from("<Q", virt, voff(abp) + b * 8)[0]
        while is_vptr(ep):
            _, aptr, nxt = struct.unpack_from("<QQQ", virt, voff(ep))
            ep = nxt
            tp, tc, _ = struct.unpack_from("<QHH", virt, voff(aptr) + 0x60)
            for ti in range(tc):
                bh, th, _ = struct.unpack_from("<III", virt, voff(tp) + ti * 12)
                if th == 0x364D3BDB:
                    bones.add(bh)
    return bones


def classify_packs_facial_rsc(virt: bytes, phys: bytes):
    if not virt or len(virt) < 0x58:
        return None
    q = struct.unpack_from("<8Q", virt, 0)
    if q[0] != 0 or not is_vptr(q[1]):
        return None
    pat = "".join("P" if is_vptr(x) else ("0" if x == 0 else ("R" if x <= 16 else "D")) for x in q)

    if pat == "0PDP00DD":
        op_cnt, _, op_ptr = struct.unpack_from("<IIQ", virt, 0x10)
        scratch, psz, palign, csz, calign = struct.unpack_from("<5I", virt, 0x34)
        h64 = struct.unpack_from("<Q", virt, 0x48)[0]
        return {
            "cls": "ComputeGraph",
            "h64": h64,
            "op_bytes": op_cnt,
            "scratch": scratch,
            "param_size": (psz, palign),
            "const_size": (csz, calign),
            "virt_size": len(virt),
        }
    if pat == "0PP0DD0D":
        h64, psz = struct.unpack_from("<QQ", virt, 0x20)
        elem_cnt, f1, f2, u40 = struct.unpack_from("<IHHI", virt, 0x38)
        f16_sample = []
        if phys and len(phys) >= 16:
            f16_sample = [float16_to_float(x) for x in struct.unpack_from("<8H", phys, 0)]
        return {
            "cls": "ComputeGraphConstants_F16",
            "h64": h64,
            "phys_size": len(phys),
            "hdr_phys_size": psz,
            "elem_count": elem_cnt,
            "fmt": (f1, f2),
            "f16_sample": f16_sample,
            "virt_size": len(virt),
        }
    if pat == "0P0PDDDD":
        h64, dsz = struct.unpack_from("<QQ", virt, 0x20)
        return {
            "cls": "VirtualLUT_Table",
            "h64": h64,
            "data_size": dsz,
            "virt_size": len(virt),
        }
    if pat == "0PDDPDPD":
        h1, h2 = struct.unpack_from("<II", virt, 0x10)
        c1, _, p1 = struct.unpack_from("<IIQ", virt, 0x18)
        c2, _, p2 = struct.unpack_from("<IIQ", virt, 0x28)
        c3, _, p3 = struct.unpack_from("<IIQ", virt, 0x38)
        u4c, u50 = struct.unpack_from("<II", virt, 0x4C)
        dofs = []
        if is_vptr(p1) and voff(p1) + c1 * 8 <= len(virt):
            o1 = voff(p1)
            for i in range(c1):
                bh, th = struct.unpack_from("<II", virt, o1 + i * 8)
                dofs.append((bh, th))
        return {
            "cls": "FacialDofSetup",
            "hashes": (h1, h2),
            "dof_count": c1,
            "map2_count": c2,
            "flag_count": c3,
            "active_count": u4c,
            "aux_count": u50,
            "dofs": dofs,
            "virt_size": len(virt),
        }
    return None


def cmd_facial_compute(args):
    awc_bones = load_awc_facial_hashes(args.cross_link_awc) if args.cross_link_awc else set()
    if awc_bones:
        print(f"Loaded {len(awc_bones)} FacialTranslation (0x364D3BDB) hashes from {args.cross_link_awc} (0x5C RSC8).")

    with open(args.rpf, "rb") as f:
        if args.secmotion_rbf:
            off = int(args.secmotion_rbf, 0)
            data = read_multichunk_zlib(f, off)
            if not data or data[:4] != b"RBF0":
                print(f"No RBF0 at 0x{off:X}")
                return
            strs = [s.decode("ascii") for s in re.findall(rb"[A-Za-z0-9_]{4,80}", data)]
            print(f"[RBF0 SecMotion] @ 0x{off:09X}  uncomp={len(data):,}B  tokens={strs[:20]}")
            return

        if args.offset:
            off = int(args.offset, 0)
            virt, phys = read_rsc_segments(f, off)
            info = classify_packs_facial_rsc(virt, phys)
            if not info:
                print(f"No recognized Facial/ComputeGraph RSC at 0x{off:X}")
                return
            _print_facial_info(off, info, awc_bones)
            return

        r_start = int(args.start, 0)
        r_end = int(args.end, 0)
        counts = Counter()
        graph_hashes = set()
        const_hashes = set()
        vlut_hashes = set()
        shown_by_cls = Counter()
        f.seek(r_start)
        buf = f.read(r_end - r_start)
        for rel in range(0, len(buf) - 0x20, 0x1000):
            if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] not in (b"\x78\xda", b"\x78\x9c"):
                continue
            off = r_start + rel
            virt, phys = read_rsc_segments(f, off, max_chunks=4)
            info = classify_packs_facial_rsc(virt, phys)
            if not info:
                continue
            c = info["cls"]
            counts[c] += 1
            if c == "ComputeGraph":
                graph_hashes.add(info["h64"])
            elif c == "ComputeGraphConstants_F16":
                const_hashes.add(info["h64"])
            elif c == "VirtualLUT_Table":
                vlut_hashes.add(info["h64"])
            if shown_by_cls[c] < args.limit:
                shown_by_cls[c] += 1
                _print_facial_info(off, info, awc_bones)

        print(f"\nSummary (0x{r_start:08X}..0x{r_end:08X}):")
        for k, v in counts.most_common():
            print(f"  {k:<28s}: {v:4d}")
        print(
            f"  Cross-links via h64: ComputeGraph({len(graph_hashes)}) & Constants_F16({len(const_hashes)}) = "
            f"{len(graph_hashes & const_hashes)}, ComputeGraph & VirtualLUT({len(vlut_hashes)}) = "
            f"{len(graph_hashes & vlut_hashes)}"
        )


def _print_facial_info(off: int, info: dict, awc_bones: set):
    c = info["cls"]
    if c == "ComputeGraph":
        print(
            f"[ComputeGraph] @ 0x{off:08X}  h64=0x{info['h64']:016X}  ops={info['op_bytes']:4d}B  "
            f"scratch={info['scratch']:,}B  param={info['param_size']}  const={info['const_size']}"
        )
    elif c == "ComputeGraphConstants_F16":
        f16_s = ", ".join(f"{x:.3f}" for x in info["f16_sample"][:6])
        print(
            f"[ConstF16_LUT] @ 0x{off:08X}  h64=0x{info['h64']:016X}  phys={info['phys_size']:,}B  "
            f"elems={info['elem_count']}  fmt={info['fmt']}  f16[:6]=[{f16_s}]"
        )
    elif c == "VirtualLUT_Table":
        print(
            f"[VirtualLUT  ] @ 0x{off:08X}  h64=0x{info['h64']:016X}  data={info['data_size']:,}B  "
            f"virt={info['virt_size']:,}B"
        )
    elif c == "FacialDofSetup":
        t_types = Counter(fmt_track(th) for _, th in info["dofs"])
        ov_s = ""
        if awc_bones:
            ov = sum(1 for bh, _ in info["dofs"] if bh in awc_bones)
            ov_s = f"  awc_0x5C_overlap={ov}/{len(awc_bones)}"
        print(
            f"[FacialDofSet] @ 0x{off:08X}  id=0x{info['hashes'][0]:08X}  dofs={info['dof_count']:3d}  "
            f"map2={info['map2_count']:3d}  active={info['active_count']:3d}  "
            f"tracks={dict(t_types)}{ov_s}"
        )


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def resolve_paths(args: argparse.Namespace) -> None:
    """Fill an omitted archive positional with <game-dir>\\<default for the subcommand>.

    facial-compute --cross-link-awc: bare flag -> <game-dir>\\audio.rpf; a relative name
    that only exists under the game dir (e.g. `audio.rpf`) resolves there.
    """
    gd = args.game_dir
    args.rpf = gta6_paths.resolve_archive(args.rpf, gd, DEFAULT_ARCHIVES[args.cmd])
    if getattr(args, "cross_link_awc", None):
        val = None if args.cross_link_awc == _BARE else args.cross_link_awc
        args.cross_link_awc = gta6_paths.resolve_archive(val, gd, CROSS_LINK_AWC_REL)


def main():
    p = argparse.ArgumentParser(
        description="RAGE 9 Next-Gen Animation, Motion Matching, Rig & Facial Systems Inspector (GTA VI)"
    )
    gta6_paths.add_game_dir_arg(p)
    sub = p.add_subparsers(dest="cmd", required=True)

    pm = sub.add_parser("motion-matcher", help="Scan/inspect MotionMatcher (#mmd) & Motion (.motion) in anim.rpf")
    pm.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["motion-matcher"], "anim.rpf"))
    pm.add_argument("--offset", help="Inspect single RSC at hex/dec offset (e.g. 0x101FD0000)")
    pm.add_argument("--start", default="0x1018B0000", help="Scan start offset (default: 0x1018B0000)")
    pm.add_argument("--end", default="0x105AF5000", help="Scan end offset (default: 0x105AF5000)")
    pm.add_argument("--kind", choices=["all", "motionmatcher", "motion"], default="all")
    pm.add_argument("--limit", type=int, default=10, help="Max entries to print")
    pm.add_argument("--details", action="store_true", help="Print bone/clip details")
    gta6_paths.add_game_dir_arg(pm, suppress=True)
    pm.set_defaults(func=cmd_motion_matcher)

    pp = sub.add_parser("pose-matcher", help="Inspect PoseMatcher (#pmd / .pmdb) in anim.rpf")
    pp.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["pose-matcher"], "anim.rpf"))
    pp.add_argument("--offset", default="0x105AF5000", help="RSC offset (default: 0x105AF5000)")
    pp.add_argument("--samples", type=int, default=10, help="Max pose samples to print")
    gta6_paths.add_game_dir_arg(pp, suppress=True)
    pp.set_defaults(func=cmd_pose_matcher)

    pr = sub.add_parser("rig", help="Inspect RigStore (RIG\\x02/RIG0) & crRigSetManager (RBF0) in anim.rpf")
    pr.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["rig"], "anim.rpf"))
    pr.add_argument("--offset", help="Inspect single RIG2 dictionary (omit to inspect all 4)")
    pr.add_argument("--rigset-manager", help="Inspect RBF0 rage__crRigSetManager at offset (e.g. 0x106B5F000)")
    pr.add_argument("--limit", type=int, default=5, help="Max rigs/paths to print per dictionary")
    gta6_paths.add_game_dir_arg(pr, suppress=True)
    pr.set_defaults(func=cmd_rig)

    pf = sub.add_parser("frame-filter", help="Inspect FrameFilterStore (#fd / .iff) dictionaries in anim.rpf")
    pf.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["frame-filter"], "anim.rpf"))
    pf.add_argument("--offset", help="Inspect single #fd dictionary (omit to inspect all 7)")
    pf.add_argument("--limit", type=int, default=8, help="Max filters to print per dictionary")
    pf.add_argument("--entries", type=int, default=0, help="Max bone/track rules to print per filter")
    gta6_paths.add_game_dir_arg(pf, suppress=True)
    pf.set_defaults(func=cmd_frame_filter)

    pj = sub.add_parser("joint-limits", help="Inspect JointLimitDictStore (#jd) dictionaries in anim.rpf")
    pj.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["joint-limits"], "anim.rpf"))
    pj.add_argument("--offset", help="Inspect single #jd dictionary (omit to inspect all 3)")
    pj.add_argument("--joints", type=int, default=4, help="Max joint limits to print per set")
    gta6_paths.add_game_dir_arg(pj, suppress=True)
    pj.set_defaults(func=cmd_joint_limits)

    pfc = sub.add_parser("facial-compute", help="Inspect packs.rpf Facial DOF setups, ComputeGraphs, Float16 LUTs & SecMotion")
    pfc.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["facial-compute"], "packs.rpf"))
    pfc.add_argument("--offset", help="Inspect single RSC at offset")
    pfc.add_argument("--start", default="0x00008000", help="Scan start offset (default: 0x00008000)")
    pfc.add_argument("--end", default="0x00310000", help="Scan end offset (default: 0x00310000)")
    pfc.add_argument("--limit", type=int, default=4, help="Max items to print per class")
    pfc.add_argument("--cross-link-awc", nargs="?", const=_BARE, metavar="AUDIO_RPF",
                     help="Optional path to audio.rpf to cross-link FacialTranslation 0x5C hashes "
                          "(bare flag: <game-dir>\\" + CROSS_LINK_AWC_REL + ")")
    pfc.add_argument("--secmotion-rbf", help="Inspect RBF0 SecMotion database at offset (e.g. 0x11DFD8200)")
    gta6_paths.add_game_dir_arg(pfc, suppress=True)
    pfc.set_defaults(func=cmd_facial_compute)

    args = p.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
