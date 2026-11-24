#!/usr/bin/env python3
"""
anim_export.py - RAGE 9 crBlockStream Full Keyframe Decoder, Verifier & Exporter

Standalone Python 3 CLI (stdlib only) for decoding, verifying, and exporting RAGE 9
compressed animations from GTA VI RPF9 archives (anim.rpf .ycd body clips and
audio.rpf AWC 0x5C RSC8 60 fps FacialTranslation clips), including full bit-exact
decoding of crBlockStream bucket[10] (64-frame superblock 2nd-order zigzag DPCM
bit-packed curves).

Subcommands:
  verify   : Verify byte-exact framing, superblock anchor continuity, quaternion norms,
             and multi-block stitching across anim.rpf or audio.rpf.
  inspect  : Inspect a single animation's tracks, bucket[10] headers, and decoded curves.
  export   : Export decoded multi-frame animation tracks (+ optional crSkeletonData
             hierarchy) to .glb (glTF 2.0 binary), .bvh, or .json.
"""

import argparse
import json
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

TOOL = "anim_export"


# ---------------------------------------------------------------------------
# Common RAGE 9 / RPF9 RSC & AWC helpers
# ---------------------------------------------------------------------------

def align4(n: int) -> int:
    return (n + 3) & ~3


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


def iter_awc_facial_chunks(f, awc_off: int, limit_per_awc: int = 0):
    """Yield 0x5C RSC8 facial animation chunks from an AWC (ADAT v1) container at `awc_off`."""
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
                        "stream_index": s,
                        "stream_id": sid,
                        "chunk_size": sz,
                        "rsc8_ver_flags": rvf,
                        "virt": pay[0x10:],
                    }
                    yielded += 1
                    if limit_per_awc > 0 and yielded >= limit_per_awc:
                        return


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

KNOWN_BONE_NAMES = {
    joaat(n): n
    for n in [
        "SKEL_ROOT",
        "SKEL_Pelvis",
        "SKEL_Spine_Root",
        "SKEL_Spine0",
        "SKEL_Spine1",
        "SKEL_Spine2",
        "SKEL_Spine3",
        "SKEL_Spine4",
        "SKEL_Spine5",
        "SKEL_Neck0",
        "SKEL_Neck1",
        "SKEL_Neck_1",
        "SKEL_Head",
        "SKEL_L_Clavicle",
        "SKEL_L_UpperArm",
        "SKEL_L_Forearm",
        "SKEL_L_Hand",
        "SKEL_R_Clavicle",
        "SKEL_R_UpperArm",
        "SKEL_R_Forearm",
        "SKEL_R_Hand",
        "SKEL_L_Thigh",
        "SKEL_L_Calf",
        "SKEL_L_Foot",
        "SKEL_L_Toe0",
        "SKEL_R_Thigh",
        "SKEL_R_Calf",
        "SKEL_R_Foot",
        "SKEL_R_Toe0",
    ]
}

TRACK_FORMAT_NAMES = {0: "Quat", 2: "Vec3", 3: "Vec2", 4: "Float"}
TRACK_FORMAT_COMPS = {0: 4, 2: 3, 3: 2, 4: 1}


# ---------------------------------------------------------------------------
# Skeleton loader (crSkeletonData from .ydr / .ydd / .yft)
# ---------------------------------------------------------------------------

def parse_skeleton_data(virt: bytes, skel_off: int):
    if skel_off < 0 or skel_off + 0x78 > len(virt):
        return None
    vt, z8, ref_cnt = struct.unpack_from("<QQQ", virt, skel_off)
    if vt != 0 or z8 != 0 or not (1 <= ref_cnt <= 64):
        return None
    p_hash, p_bones, p_inv, p_loc, p_par, p_names = struct.unpack_from("<6Q", virt, skel_off + 0x20)
    if not all(is_vptr(p) for p in (p_hash, p_bones, p_inv, p_loc, p_par)):
        return None
    num_bones, num_bones_2 = struct.unpack_from("<HH", virt, skel_off + 0x6C)
    if not (1 <= num_bones <= 2048) or num_bones != num_bones_2:
        return None
    bo = voff(p_bones)
    if bo + num_bones * 0x50 > len(virt):
        return None
    bones = []
    for i in range(num_bones):
        o = bo + i * 0x50
        rot = struct.unpack_from("<4f", virt, o + 0x00)
        trn = struct.unpack_from("<3f", virt, o + 0x10)
        scl = struct.unpack_from("<3f", virt, o + 0x20)
        nptr = struct.unpack_from("<Q", virt, o + 0x30)[0]
        dof, ext_flags, next_sib, parent_idx, idx, bone_id, mirror_idx, subtree_end = struct.unpack_from(
            "<HHhhHHHH", virt, o + 0x40
        )
        name = read_cstr(virt, voff(nptr)) if is_vptr(nptr) else f"bone_{i}"
        bones.append(
            {
                "index": i,
                "name": name,
                "name_hash": joaat(name) if name else 0,
                "bone_id": bone_id,
                "parent": parent_idx,
                "rot": rot,
                "trn": trn,
                "scl": scl,
            }
        )
    return {"num_bones": num_bones, "bones": bones}


def load_skeleton_from_rpf(rpf_path: str, offset: int):
    with open(rpf_path, "rb") as f:
        virt = read_rsc_virtual(f, offset, max_chunks=16)
    if not virt or len(virt) < 0xB0:
        return None
    vt, pmap, p10, p18 = struct.unpack_from("<4Q", virt, 0)
    if vt != 0 or not is_vptr(pmap):
        return None
    if is_vptr(p10) and is_vptr(p18):
        sk = parse_skeleton_data(virt, voff(p18))
        if sk:
            return sk
        do = voff(p18)
        if do + 0xB0 <= len(virt):
            dvt, _, dsg, dskel = struct.unpack_from("<4Q", virt, do)
            if dvt == 0 and is_vptr(dsg) and is_vptr(dskel):
                sk = parse_skeleton_data(virt, voff(dskel))
                if sk:
                    return sk
    if p10 == 0:
        dp, dc, _ = struct.unpack_from("<QHH", virt, 0x30)
        if is_vptr(dp) and 0 < dc <= 512 and voff(dp) + dc * 8 <= len(virt):
            for i in range(dc):
                ep = struct.unpack_from("<Q", virt, voff(dp) + i * 8)[0]
                if not is_vptr(ep):
                    continue
                eo = voff(ep)
                if eo + 0xB0 > len(virt):
                    continue
                ev, _, esg, eskel = struct.unpack_from("<4Q", virt, eo)
                if ev == 0 and is_vptr(esg) and is_vptr(eskel):
                    sk = parse_skeleton_data(virt, voff(eskel))
                    if sk:
                        return sk
    return None


# ---------------------------------------------------------------------------
# bucket[10] Bit-Exact Decoder (64-frame superblock 2nd-order zigzag DPCM)
# ---------------------------------------------------------------------------

def _read_bits_lsb(data: bytes, bit_pos: int, width: int) -> int:
    if width == 0:
        return 0
    val = 0
    for i in range(width):
        b = (bit_pos + i) >> 3
        if b < len(data) and ((data[b] >> ((bit_pos + i) & 7)) & 1):
            val |= 1 << i
    return val


def _extract_8_lanes(u32s, bit_off: int, width: int):
    """Extract 8 lane values of `width` bits from continuous 32-bit x 8-lane SIMD chunks."""
    if width == 0:
        return (0, 0, 0, 0, 0, 0, 0, 0)
    chunk = bit_off >> 5
    rem = bit_off & 31
    mask = (1 << width) - 1
    base = chunk * 8
    if rem + width <= 32:
        return tuple((u32s[base + lane] >> rem) & mask for lane in range(8))
    lo_bits = 32 - rem
    hi_mask = (1 << (width - lo_bits)) - 1
    base2 = base + 8
    return tuple(
        (u32s[base + lane] >> rem) | ((u32s[base2 + lane] & hi_mask) << lo_bits)
        for lane in range(8)
    )


def decode_bucket10_channel(raw: bytes, num_frames: int):
    """
    Decode a single crBlockStream bucket[10] self-framed variable-length curve channel.

    Binary layout (exact size = word_count * 4 bytes):
      +0x00 uint32  word_count     : Total channel size in 32-bit words
      +0x04 uint8   offset_bits    : Bit width of each superblock p2 bit-offset (a_tbl)
      +0x05 uint8   anchor_bits    : Bit width of each superblock initial sample (b_tbl)
      +0x06 uint16  num_chunks     : Number of 8-lane x 32-bit (32-byte) payload chunks in p2
      +0x08 float32 quantum        : Dequantization step size
      +0x0C float32 offset         : Dequantization base offset
      +0x10 uint32[rem_words] p1   : Header bitstream (rem_words = word_count - 4 - 8 * num_chunks):
                                       1. num_sb * offset_bits  : a_tbl[s] = sum(widths[:8*s])
                                       2. num_sb * anchor_bits  : b_tbl[s] = quantized sample at frame 64*s
                                       3. num_blk8 unary widths : for each 8-delta block, w '0'-bits + '1'
                                       4. zero-padding to 32-bit word boundary
      +...  uint32[8*num_chunks] p2: 8-lane SIMD bit-packed 2nd-order zigzag-encoded deltas.

    Reconstruction per 64-frame superblock s (frames 64*s .. min(64*s+64, num_frames-1)):
      y = b_tbl[s], v = 0
      for each delta raw_d:
          d = (raw_d >> 1) ^ -(raw_d & 1)   # zigzag decode: 0->0, 1->-1, 2->+1, 3->-2, 4->+2, ...
          v += d
          y += v
      value[f] = offset + quantum * y

    Returns (floats_list, diag_dict) or (None, error_dict).
    """
    if len(raw) < 16:
        return None, {"error": "truncated_header"}
    wc, offset_bits, anchor_bits, num_chunks, quantum, offset = struct.unpack_from("<IBBHff", raw, 0)
    if len(raw) != wc * 4:
        return None, {"error": "size_mismatch"}
    rem_words = wc - 4 - 8 * num_chunks
    if rem_words < 0:
        return None, {"error": "negative_rem_words"}

    p1 = raw[16 : 16 + rem_words * 4]
    p2 = raw[16 + rem_words * 4 :]
    u32s = struct.unpack(f"<{num_chunks * 8}I", p2) if num_chunks > 0 else ()

    num_sb = (num_frames + 63) // 64 if num_frames > 0 else 0
    num_blk8 = (num_frames - 1 + 7) // 8 if num_frames > 1 else 0

    a_tbl = [_read_bits_lsb(p1, s * offset_bits, offset_bits) for s in range(num_sb)]
    b_tbl = [_read_bits_lsb(p1, num_sb * offset_bits + s * anchor_bits, anchor_bits) for s in range(num_sb)]

    cur = num_sb * (offset_bits + anchor_bits)
    max_bits = len(p1) * 8
    widths = []
    for _ in range(num_blk8):
        z = 0
        while cur < max_bits and not ((p1[cur >> 3] >> (cur & 7)) & 1):
            z += 1
            cur += 1
        if cur >= max_bits:
            return None, {"error": "unary_eof", "num_frames": num_frames}
        cur += 1
        widths.append(z)

    trailing_ones = any((p1[bi >> 3] >> (bi & 7)) & 1 for bi in range(cur, max_bits))
    exact_rem_words = ((cur + 31) // 32) == rem_words
    sum_w = sum(widths)
    exact_num_chunks = ((sum_w + 31) // 32 if sum_w > 0 else 0) == num_chunks
    a_tbl_exact = True
    if offset_bits > 0:
        exp_a = [sum(widths[: 8 * s]) for s in range(num_sb)]
        a_tbl_exact = (a_tbl == exp_a)

    ints = [0] * num_frames
    sb_checks = 0
    sb_matches = 0
    bit_off = 0
    blk_idx = 0

    for s in range(num_sb):
        y = b_tbl[s]
        v = 0
        base_f = s * 64
        if base_f < num_frames:
            ints[base_f] = y
        deltas_in_sb = min(64, max(0, num_frames - 1 - base_f))
        n_b8 = (deltas_in_sb + 7) // 8
        d_done = 0
        for _ in range(n_b8):
            w = widths[blk_idx]
            vals = _extract_8_lanes(u32s, bit_off, w)
            bit_off += w
            blk_idx += 1
            for lane in range(8):
                if d_done >= deltas_in_sb:
                    break
                raw_d = vals[lane]
                d = (raw_d >> 1) ^ -(raw_d & 1)
                v += d
                y += v
                d_done += 1
                if base_f + d_done < num_frames:
                    ints[base_f + d_done] = y
        if s + 1 < num_sb:
            sb_checks += 1
            if y == b_tbl[s + 1]:
                sb_matches += 1

    floats = [offset + quantum * iv for iv in ints]
    diag = {
        "word_count": wc,
        "offset_bits": offset_bits,
        "anchor_bits": anchor_bits,
        "num_chunks": num_chunks,
        "rem_words": rem_words,
        "quantum": quantum,
        "offset": offset,
        "num_sb": num_sb,
        "num_blk8": num_blk8,
        "a_tbl": a_tbl,
        "b_tbl": b_tbl,
        "widths": widths,
        "trailing_ones": trailing_ones,
        "exact_rem_words": exact_rem_words,
        "exact_num_chunks": exact_num_chunks,
        "a_tbl_exact": a_tbl_exact,
        "sb_checks": sb_checks,
        "sb_matches": sb_matches,
        "min_int": min(ints) if ints else 0,
        "max_int": max(ints) if ints else 0,
    }
    return floats, diag


# ---------------------------------------------------------------------------
# Full crBlockStream & crAnimation Decoder
# ---------------------------------------------------------------------------

def decode_block_stream_full(virt: bytes, blk_off: int):
    """Decode all channels (buckets 0, 1, 2, 4, 5, 7, 8, 10) of a crBlockStream block."""
    if blk_off < 0 or blk_off + 0x20 > len(virt):
        return None
    sig, data_size, start_frame, frames_rel, total_size = struct.unpack_from("<5I", virt, blk_off)
    h14, nf, frame_stride, h1A, direct_bits, h1E = struct.unpack_from("<6H", virt, blk_off + 0x14)
    frames_off = 0x20 + frames_rel
    tail_off = frames_off + nf * frame_stride
    if blk_off + tail_off + 22 > len(virt) or total_size < tail_off + 22:
        return None
    counts = struct.unpack_from("<11H", virt, blk_off + tail_off)

    tpos = tail_off + 22
    b_idx = {}
    for ci, cv in enumerate(counts):
        if cv > 0:
            aligned = (cv + 3) & ~3
            if blk_off + tpos + aligned * 2 > len(virt):
                return None
            b_idx[ci] = struct.unpack_from(f"<{aligned}H", virt, blk_off + tpos)[:cv]
            tpos += aligned * 2
        else:
            b_idx[ci] = ()

    pos = 0x20
    b0 = [struct.unpack_from("<3f", virt, blk_off + pos + i * 12) for i in range(counts[0])]
    pos += counts[0] * 12
    b1 = [struct.unpack_from("<3f", virt, blk_off + pos + i * 12) for i in range(counts[1])]
    pos += counts[1] * 12
    b2 = [struct.unpack_from("<f", virt, blk_off + pos + i * 4)[0] for i in range(counts[2])]
    pos += counts[2] * 4

    b4_desc = []
    b4_bits = 0
    for i in range(counts[4]):
        bits, q, off = struct.unpack_from("<Iff", virt, blk_off + pos + i * 12)
        b4_desc.append((bits, q, off))
        b4_bits += bits
    pos += counts[4] * 12

    b5_desc = []
    for _ in range(counts[5]):
        ib, vb, wc, q, off = struct.unpack_from("<IIIff", virt, blk_off + pos)
        pal_int = int.from_bytes(virt[blk_off + pos + 20 : blk_off + pos + 20 + wc * 4], "little")
        b5_desc.append((ib, vb, q, off, pal_int))
        pos += 20 + wc * 4

    b10_vals = []
    b10_diags = []
    for _ in range(counts[10]):
        wc = struct.unpack_from("<I", virt, blk_off + pos)[0]
        raw = virt[blk_off + pos : blk_off + pos + wc * 4]
        vals, diag = decode_bucket10_channel(raw, nf)
        b10_vals.append(vals)
        b10_diags.append(diag)
        pos += wc * 4

    exact_layout = (pos == frames_off) and (b4_bits == direct_bits) and (tpos == total_size)

    comps = {}
    for i, (x, y, z) in enumerate(b0):
        ti = b_idx[0][i] // 4
        w = math.sqrt(max(0.0, 1.0 - (x * x + y * y + z * z)))
        comps[(ti, 0)] = [x] * nf
        comps[(ti, 1)] = [y] * nf
        comps[(ti, 2)] = [z] * nf
        comps[(ti, 3)] = [w] * nf

    for i, (x, y, z) in enumerate(b1):
        ti = b_idx[1][i] // 4
        comps[(ti, 0)] = [x] * nf
        comps[(ti, 1)] = [y] * nf
        comps[(ti, 2)] = [z] * nf

    for i, val in enumerate(b2):
        comps[divmod(b_idx[2][i], 4)] = [val] * nf

    if (counts[4] > 0 or counts[5] > 0) and frame_stride > 0 and blk_off + frames_off + nf * frame_stride <= len(virt):
        b4_arrs = [[0.0] * nf for _ in range(counts[4])]
        b5_arrs = [[0.0] * nf for _ in range(counts[5])]
        for fr in range(nf):
            fraw = virt[blk_off + frames_off + fr * frame_stride : blk_off + frames_off + (fr + 1) * frame_stride]
            fint = int.from_bytes(fraw, "little")
            bp = 0
            for ci, (bits, q, off) in enumerate(b4_desc):
                b4_arrs[ci][fr] = off + q * ((fint >> bp) & ((1 << bits) - 1))
                bp += bits
            for ci, (ib, vb, q, off, pal_int) in enumerate(b5_desc):
                idx = (fint >> bp) & ((1 << ib) - 1)
                bp += ib
                pv = (pal_int >> (idx * vb)) & ((1 << vb) - 1)
                b5_arrs[ci][fr] = off + q * pv
        for ci, arr in enumerate(b4_arrs):
            comps[divmod(b_idx[4][ci], 4)] = arr
        for ci, arr in enumerate(b5_arrs):
            comps[divmod(b_idx[5][ci], 4)] = arr

    for ci, arr in enumerate(b10_vals):
        if arr is not None:
            comps[divmod(b_idx[10][ci], 4)] = arr

    # bucket[7]: smallest-three quaternion reconstruction with insert at c = idx % 4.
    # The 3 stored components live in slots (ti, 0..2); v = +sqrt(max(0, 1 - s0^2 - s1^2 - s2^2))
    # is inserted at index c, shifting slots c..2 to c+1..3.
    b7_max_overshoot = 0.0
    for idx in b_idx[7]:
        ti, c = divmod(idx, 4)
        if not all((ti, j) in comps for j in range(3)):
            continue
        s0, s1, s2 = comps[(ti, 0)], comps[(ti, 1)], comps[(ti, 2)]
        q0, q1, q2, q3 = [0.0] * nf, [0.0] * nf, [0.0] * nf, [0.0] * nf
        for fr in range(nf):
            a, b, d = s0[fr], s1[fr], s2[fr]
            ss = a * a + b * b + d * d
            if ss > 1.0:
                b7_max_overshoot = max(b7_max_overshoot, ss - 1.0)
                inv = 1.0 / math.sqrt(ss)
                a, b, d = a * inv, b * inv, d * inv
                v = 0.0
            else:
                v = math.sqrt(1.0 - ss)
            if c == 0:
                q0[fr], q1[fr], q2[fr], q3[fr] = v, a, b, d
            elif c == 1:
                q0[fr], q1[fr], q2[fr], q3[fr] = a, v, b, d
            elif c == 2:
                q0[fr], q1[fr], q2[fr], q3[fr] = a, b, v, d
            else:
                q0[fr], q1[fr], q2[fr], q3[fr] = a, b, d, v
        comps[(ti, 0)], comps[(ti, 1)], comps[(ti, 2)], comps[(ti, 3)] = q0, q1, q2, q3

    # bucket[8]: 4-component quaternion normalization (all 4 slots already populated)
    b8_min_norm = None
    b8_max_norm = None
    for idx in b_idx[8]:
        ti = idx // 4
        if not all((ti, j) in comps for j in range(4)):
            continue
        q0, q1, q2, q3 = comps[(ti, 0)], comps[(ti, 1)], comps[(ti, 2)], comps[(ti, 3)]
        for fr in range(nf):
            nrm = math.sqrt(q0[fr] ** 2 + q1[fr] ** 2 + q2[fr] ** 2 + q3[fr] ** 2)
            if b8_min_norm is None or nrm < b8_min_norm:
                b8_min_norm = nrm
            if b8_max_norm is None or nrm > b8_max_norm:
                b8_max_norm = nrm
            if nrm > 1e-12:
                inv = 1.0 / nrm
                q0[fr] *= inv
                q1[fr] *= inv
                q2[fr] *= inv
                q3[fr] *= inv

    return {
        "num_frames": nf,
        "frame_stride": frame_stride,
        "direct_bits": direct_bits,
        "total_size": total_size,
        "counts": counts,
        "exact_layout": exact_layout,
        "b_idx": b_idx,
        "b10_diags": b10_diags,
        "comps": comps,
        "b7_max_overshoot": b7_max_overshoot,
        "b8_min_norm": b8_min_norm,
        "b8_max_norm": b8_max_norm,
    }


def iter_decoded_anims_in_ycd(virt: bytes):
    """Yield fully decoded crAnimation records (stitched across all blocks) from a crClipDictionary."""
    if len(virt) < 0x80:
        return
    vt, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vt != 0 or not is_vptr(pmap) or virt[0x10:0x38] != b"\x00" * 40:
        return
    anims_arr_ptr, ad_cnt, _ = struct.unpack_from("<QHH", virt, 0x70)
    if not is_vptr(anims_arr_ptr) or ad_cnt > 64 or voff(anims_arr_ptr) + ad_cnt * 8 > len(virt):
        return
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
                blks_ptr, bcnt, _ = struct.unpack_from("<QHH", virt, ano + 0x50)
                trks_ptr, tcnt, _ = struct.unpack_from("<QHH", virt, ano + 0x60)

                tracks = []
                if is_vptr(trks_ptr) and voff(trks_ptr) + tcnt * 12 <= len(virt):
                    to = voff(trks_ptr)
                    for ti in range(tcnt):
                        bhash, thash, tfmt = struct.unpack_from("<III", virt, to + ti * 12)
                        tracks.append(
                            {
                                "index": ti,
                                "bone_hash": bhash,
                                "bone_name": KNOWN_BONE_NAMES.get(bhash, f"bone_0x{bhash:08X}"),
                                "track_type_hash": thash,
                                "track_type": KNOWN_TRACK_NAMES.get(thash, f"0x{thash:08X}"),
                                "format": tfmt,
                                "format_name": TRACK_FORMAT_NAMES.get(tfmt, f"fmt{tfmt}"),
                                "num_comps": TRACK_FORMAT_COMPS.get(tfmt, 0),
                            }
                        )

                blocks = []
                if is_vptr(blks_ptr) and voff(blks_ptr) + bcnt * 8 <= len(virt):
                    blo = voff(blks_ptr)
                    for bi in range(bcnt):
                        bp = struct.unpack_from("<Q", virt, blo + bi * 8)[0]
                        if is_vptr(bp):
                            db = decode_block_stream_full(virt, voff(bp))
                            if db:
                                blocks.append(db)

                if not blocks:
                    continue

                # Stitch multi-block tracks (blocks overlap by 1 frame at block boundaries)
                stitched = {}
                stitch_max_scalar_diff = 0.0
                stitch_max_quat_err = 0.0
                stitch_checks = 0
                for ti, tr in enumerate(tracks):
                    ncomp = tr["num_comps"]
                    if ncomp == 0:
                        continue
                    series = [[] for _ in range(ncomp)]
                    ok_all = True
                    for bi, blk in enumerate(blocks):
                        if not all((ti, c) in blk["comps"] for c in range(ncomp)):
                            ok_all = False
                            break
                        start = 1 if bi > 0 else 0
                        if bi > 0 and series[0]:
                            stitch_checks += 1
                            if tr["format"] == 0:
                                q1 = [series[c][-1] for c in range(4)]
                                q2 = [blk["comps"][(ti, c)][0] for c in range(4)]
                                dot = abs(sum(a * b for a, b in zip(q1, q2)))
                                stitch_max_quat_err = max(stitch_max_quat_err, max(0.0, 1.0 - dot))
                            else:
                                for c in range(ncomp):
                                    diff = abs(series[c][-1] - blk["comps"][(ti, c)][0])
                                    stitch_max_scalar_diff = max(stitch_max_scalar_diff, diff)
                        for c in range(ncomp):
                            series[c].extend(blk["comps"][(ti, c)][start:])
                    if ok_all:
                        stitched[ti] = series

                total_frames = len(next(iter(stitched.values()))[0]) if stitched else sum(b["num_frames"] for b in blocks)
                fps = (total_frames - 1) / dur if dur > 1e-6 and total_frames > 1 else 30.0
                yield {
                    "name": aname,
                    "duration": dur,
                    "fps": fps,
                    "nf_hdr": nf_hdr,
                    "fpc": fpc,
                    "total_frames": total_frames,
                    "tracks": tracks,
                    "blocks": blocks,
                    "stitched": stitched,
                    "stitch_checks": stitch_checks,
                    "stitch_max_scalar_diff": stitch_max_scalar_diff,
                    "stitch_max_quat_err": stitch_max_quat_err,
                }


# ---------------------------------------------------------------------------
# Exporters: JSON, BVH, GLB (glTF 2.0 binary)
# ---------------------------------------------------------------------------

def quat_to_euler_zxy_deg(x: float, y: float, z: float, w: float):
    """Convert unit quaternion (x, y, z, w) to intrinsic ZXY Euler angles in degrees (for BVH)."""
    # Rotation matrix from quaternion
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    r00 = 1.0 - 2.0 * (yy + zz)
    r01 = 2.0 * (xy - wz)
    r10 = 2.0 * (xy + wz)
    r11 = 1.0 - 2.0 * (xx + zz)
    r20 = 2.0 * (xz - wy)
    r21 = 2.0 * (yz + wx)
    r22 = 1.0 - 2.0 * (xx + yy)

    sx = max(-1.0, min(1.0, r21))
    rx = math.asin(sx)
    if abs(sx) < 0.99999:
        rz = math.atan2(-r01, r11)
        ry = math.atan2(-r20, r22)
    else:
        rz = math.atan2(r10, r00)
        ry = 0.0
    return (math.degrees(rz), math.degrees(rx), math.degrees(ry))


def export_json(anim: dict, out_path: str, skel=None):
    bone_map = {}
    if skel:
        for b in skel["bones"]:
            bone_map[b["name_hash"]] = b["name"]

    tracks_out = []
    for tr in anim["tracks"]:
        ti = tr["index"]
        if ti not in anim["stitched"]:
            continue
        series = anim["stitched"][ti]
        bname = bone_map.get(tr["bone_hash"], tr["bone_name"])
        ncomp = tr["num_comps"]
        nf = anim["total_frames"]
        if ncomp == 1:
            frames = [round(series[0][f], 6) for f in range(nf)]
        else:
            frames = [[round(series[c][f], 6) for c in range(ncomp)] for f in range(nf)]
        tracks_out.append(
            {
                "index": ti,
                "bone_hash": f"0x{tr['bone_hash']:08X}",
                "bone_name": bname,
                "track_type": tr["track_type"],
                "format": tr["format_name"],
                "frames": frames,
            }
        )

    payload = {
        "name": anim["name"],
        "duration": round(anim["duration"], 6),
        "fps": round(anim["fps"], 3),
        "num_frames": anim["total_frames"],
        "num_blocks": len(anim["blocks"]),
        "num_tracks": len(tracks_out),
        "tracks": tracks_out,
    }
    if skel:
        payload["skeleton"] = {
            "num_bones": skel["num_bones"],
            "bones": [
                {"index": b["index"], "name": b["name"], "parent": b["parent"], "trn": list(b["trn"]), "rot": list(b["rot"])}
                for b in skel["bones"]
            ],
        }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return len(tracks_out)


def _build_bone_list(anim: dict, skel=None):
    """Build ordered joint list (with parent indices and rest TRS) + lookup by bone_hash."""
    if skel:
        bones = [
            {
                "index": b["index"],
                "name": b["name"] or f"bone_{b['index']}",
                "hash": b["name_hash"],
                "parent": b["parent"],
                "trn": list(b["trn"]),
                "rot": list(b["rot"]),
                "scl": list(b["scl"]),
            }
            for b in skel["bones"]
        ]
        by_hash = {b["hash"]: b["index"] for b in bones if b["hash"]}
        # Add any animated bones not present in skeleton under root (parent=-1)
        for tr in anim["tracks"]:
            if tr["track_type"] in ("BoneRotation", "BoneTranslation", "BoneScale") and tr["bone_hash"] not in by_hash:
                idx = len(bones)
                bones.append(
                    {
                        "index": idx,
                        "name": tr["bone_name"],
                        "hash": tr["bone_hash"],
                        "parent": 0 if bones else -1,
                        "trn": [0.0, 0.0, 0.0],
                        "rot": [0.0, 0.0, 0.0, 1.0],
                        "scl": [1.0, 1.0, 1.0],
                    }
                )
                by_hash[tr["bone_hash"]] = idx
        return bones, by_hash

    # No skeleton provided: create a flat hierarchy under a synthetic Root node
    bones = [
        {
            "index": 0,
            "name": "Root",
            "hash": 0,
            "parent": -1,
            "trn": [0.0, 0.0, 0.0],
            "rot": [0.0, 0.0, 0.0, 1.0],
            "scl": [1.0, 1.0, 1.0],
        }
    ]
    by_hash = {0: 0}
    for tr in anim["tracks"]:
        if tr["bone_hash"] not in by_hash:
            idx = len(bones)
            bones.append(
                {
                    "index": idx,
                    "name": tr["bone_name"],
                    "hash": tr["bone_hash"],
                    "parent": 0,
                    "trn": [0.0, 0.0, 0.0],
                    "rot": [0.0, 0.0, 0.0, 1.0],
                    "scl": [1.0, 1.0, 1.0],
                }
            )
            by_hash[tr["bone_hash"]] = idx
    return bones, by_hash


def export_bvh(anim: dict, out_path: str, skel=None):
    """Export skeletal rotation/translation tracks to Biovision Hierarchy (.bvh)."""
    bones, by_hash = _build_bone_list(anim, skel)
    rot_tracks = {}
    trn_tracks = {}
    for tr in anim["tracks"]:
        ti = tr["index"]
        if ti not in anim["stitched"]:
            continue
        bi = by_hash.get(tr["bone_hash"])
        if bi is None:
            continue
        if tr["track_type"] == "BoneRotation" and tr["format"] == 0:
            rot_tracks[bi] = anim["stitched"][ti]
        elif tr["track_type"] == "BoneTranslation" and tr["format"] == 2:
            trn_tracks[bi] = anim["stitched"][ti]

    children = [[] for _ in range(len(bones))]
    roots = []
    for b in bones:
        p = b["parent"]
        if 0 <= p < len(bones) and p != b["index"]:
            children[p].append(b["index"])
        else:
            roots.append(b["index"])
    if not roots:
        roots = [0]

    lines = ["HIERARCHY"]
    channel_order = []

    def emit_joint(bi: int, depth: int, is_root: bool):
        b = bones[bi]
        ind = "  " * depth
        kind = "ROOT" if is_root else "JOINT"
        safe_name = b["name"].replace(" ", "_")
        lines.append(f"{ind}{kind} {safe_name}")
        lines.append(f"{ind}{{")
        tx, ty, tz = b["trn"]
        lines.append(f"{ind}  OFFSET {tx:.6f} {ty:.6f} {tz:.6f}")
        has_trn = is_root or (bi in trn_tracks)
        if has_trn:
            lines.append(f"{ind}  CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation")
            channel_order.append((bi, True))
        else:
            lines.append(f"{ind}  CHANNELS 3 Zrotation Xrotation Yrotation")
            channel_order.append((bi, False))
        if children[bi]:
            for ch in children[bi]:
                emit_joint(ch, depth + 1, False)
        else:
            lines.append(f"{ind}  End Site")
            lines.append(f"{ind}  {{")
            lines.append(f"{ind}    OFFSET 0.000000 0.050000 0.000000")
            lines.append(f"{ind}  }}")
        lines.append(f"{ind}}}")

    # BVH expects a single ROOT; if multiple roots exist, attach extras under root[0]
    if len(roots) > 1:
        for r in roots[1:]:
            children[roots[0]].append(r)
    emit_joint(roots[0], 0, True)

    nf = anim["total_frames"]
    dt = 1.0 / anim["fps"] if anim["fps"] > 0 else (1.0 / 30.0)
    lines.append("MOTION")
    lines.append(f"Frames: {nf}")
    lines.append(f"Frame Time: {dt:.6f}")

    for fr in range(nf):
        row = []
        for bi, has_trn in channel_order:
            if has_trn:
                if bi in trn_tracks:
                    t = trn_tracks[bi]
                    row.extend([f"{t[0][fr]:.5f}", f"{t[1][fr]:.5f}", f"{t[2][fr]:.5f}"])
                else:
                    tx, ty, tz = bones[bi]["trn"]
                    row.extend([f"{tx:.5f}", f"{ty:.5f}", f"{tz:.5f}"])
            if bi in rot_tracks:
                r = rot_tracks[bi]
                rz, rx, ry = quat_to_euler_zxy_deg(r[0][fr], r[1][fr], r[2][fr], r[3][fr])
            else:
                rx0, ry0, rz0, rw0 = bones[bi]["rot"]
                rz, rx, ry = quat_to_euler_zxy_deg(rx0, ry0, rz0, rw0)
            row.extend([f"{rz:.4f}", f"{rx:.4f}", f"{ry:.4f}"])
        lines.append(" ".join(row))

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return len(channel_order)


def export_glb(anim: dict, out_path: str, skel=None):
    """Export decoded animation (+ optional crSkeletonData nodes) to a valid glTF 2.0 binary (.glb)."""
    bones, by_hash = _build_bone_list(anim, skel)
    children = [[] for _ in range(len(bones))]
    roots = []
    for b in bones:
        p = b["parent"]
        if 0 <= p < len(bones) and p != b["index"]:
            children[p].append(b["index"])
        else:
            roots.append(b["index"])

    nodes = []
    for b in bones:
        n = {
            "name": b["name"],
            "translation": [float(x) for x in b["trn"]],
            "rotation": [float(x) for x in b["rot"]],
            "scale": [float(x) for x in b["scl"]],
        }
        if children[b["index"]]:
            n["children"] = children[b["index"]]
        nodes.append(n)

    bin_buf = bytearray()
    buffer_views = []
    accessors = []

    def add_accessor(raw_bytes: bytes, comp_type: int, acc_type: str, count: int, min_v=None, max_v=None):
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        off = len(bin_buf)
        bin_buf.extend(raw_bytes)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw_bytes)})
        acc = {
            "bufferView": bv_idx,
            "componentType": comp_type,
            "count": count,
            "type": acc_type,
        }
        if min_v is not None:
            acc["min"] = min_v
        if max_v is not None:
            acc["max"] = max_v
        acc_idx = len(accessors)
        accessors.append(acc)
        return acc_idx

    nf = anim["total_frames"]
    dt = 1.0 / anim["fps"] if anim["fps"] > 0 else (1.0 / 30.0)
    times = [fr * dt for fr in range(nf)]
    time_acc = add_accessor(
        struct.pack(f"<{nf}f", *times),
        5126,
        "SCALAR",
        nf,
        [times[0]],
        [times[-1]],
    )

    samplers = []
    channels = []
    scalar_extras = {}

    for tr in anim["tracks"]:
        ti = tr["index"]
        if ti not in anim["stitched"]:
            continue
        series = anim["stitched"][ti]
        bi = by_hash.get(tr["bone_hash"])
        if bi is None:
            continue

        if tr["track_type"] in ("BoneRotation", "MoverRotation", "CameraRotation", "GenericRotation") and tr["format"] == 0:
            flat = []
            for fr in range(nf):
                flat.extend((series[0][fr], series[1][fr], series[2][fr], series[3][fr]))
            out_acc = add_accessor(struct.pack(f"<{nf * 4}f", *flat), 5126, "VEC4", nf)
            s_idx = len(samplers)
            samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": out_acc})
            channels.append({"sampler": s_idx, "target": {"node": bi, "path": "rotation"}})
        elif tr["track_type"] in ("BoneTranslation", "MoverTranslation", "CameraTranslation", "GenericTranslation") and tr["format"] == 2:
            flat = []
            for fr in range(nf):
                flat.extend((series[0][fr], series[1][fr], series[2][fr]))
            out_acc = add_accessor(struct.pack(f"<{nf * 3}f", *flat), 5126, "VEC3", nf)
            s_idx = len(samplers)
            samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": out_acc})
            channels.append({"sampler": s_idx, "target": {"node": bi, "path": "translation"}})
        elif tr["track_type"] == "BoneScale" and tr["format"] == 2:
            flat = []
            for fr in range(nf):
                flat.extend((series[0][fr], series[1][fr], series[2][fr]))
            out_acc = add_accessor(struct.pack(f"<{nf * 3}f", *flat), 5126, "VEC3", nf)
            s_idx = len(samplers)
            samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": out_acc})
            channels.append({"sampler": s_idx, "target": {"node": bi, "path": "scale"}})
        elif tr["track_type"] == "FacialTranslation" and tr["format"] in (3, 4):
            # Map FacialTranslation (Float or Vec2) onto node X (and Y) translation so glTF viewers can inspect directly
            flat = []
            for fr in range(nf):
                x = series[0][fr]
                y = series[1][fr] if tr["format"] == 3 else 0.0
                flat.extend((x, y, 0.0))
            out_acc = add_accessor(struct.pack(f"<{nf * 3}f", *flat), 5126, "VEC3", nf)
            s_idx = len(samplers)
            samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": out_acc})
            channels.append({"sampler": s_idx, "target": {"node": bi, "path": "translation"}})
        else:
            key = f"{tr['track_type']}_{tr['bone_name']}"
            scalar_extras[key] = [round(series[0][fr], 6) for fr in range(nf)]

    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)

    gltf = {
        "asset": {"version": "2.0", "generator": "gta6-modding anim_export.py"},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": roots}],
        "nodes": nodes,
        "buffers": [{"byteLength": len(bin_buf)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
        "animations": [
            {
                "name": anim["name"],
                "channels": channels,
                "samplers": samplers,
            }
        ],
    }
    if scalar_extras:
        gltf["animations"][0]["extras"] = {"scalar_tracks": scalar_extras}

    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_buf)
    with open(out_path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total_len))
        f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        f.write(json_bytes)
        f.write(struct.pack("<II", len(bin_buf), 0x004E4942))
        f.write(bin_buf)
    return len(channels)


# ---------------------------------------------------------------------------
# CLI Commands: verify, inspect, export
# ---------------------------------------------------------------------------

def _load_ycd_virts(args):
    """Yield (label, virt_bytes) for either anim.rpf (.ycd) or audio.rpf (AWC 0x5C RSC8)."""
    mode = args.mode
    if mode == "auto":
        bn = os.path.basename(args.rpf).lower()
        mode = "audio" if "audio" in bn else "anim"

    with open(args.rpf, "rb") as f:
        if args.offset:
            off = int(args.offset, 0)
            if mode == "audio":
                for item in iter_awc_facial_chunks(f, off, limit_per_awc=args.per_awc):
                    if args.stream >= 0 and item["stream_index"] != args.stream:
                        continue
                    yield f"AWC@0x{off:09X} s[{item['stream_index']}]", item["virt"]
            else:
                virt = read_rsc_virtual(f, off, max_chunks=16)
                if virt:
                    yield f"YCD@0x{off:09X}", virt
            return

        fsize = os.path.getsize(args.rpf)
        if mode == "audio":
            fracs = [0.05, 0.15, 0.25, 0.40, 0.55, 0.70, 0.85, 0.92] if args.sample else None
            seen_awcs = set()
            yielded = 0
            for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb, fracs, args.sample_mb):
                f.seek(win_base)
                buf = f.read(win_len)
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
                        yield f"AWC@0x{abs_awc:09X} s[{item['stream_index']}]", item["virt"]
                        yielded += 1
                        if args.limit > 0 and yielded >= args.limit:
                            return
        else:
            fracs = [0.10, 0.25, 0.45, 0.65, 0.85] if args.sample else None
            yielded = 0
            for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb, fracs, args.sample_mb):
                f.seek(win_base)
                buf = f.read(win_len)
                for rel in range(0, len(buf) - 0x20, 0x1000):
                    if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                        continue
                    abs_off = win_base + rel
                    virt = read_rsc_virtual(f, abs_off, max_chunks=4, chunk_read=262144)
                    if not virt or len(virt) < 0x80:
                        continue
                    vt, pmap = struct.unpack_from("<QQ", virt, 0x00)
                    if vt == 0 and is_vptr(pmap) and virt[0x10:0x38] == b"\x00" * 40:
                        yield f"YCD@0x{abs_off:09X}", virt
                        yielded += 1
                        if args.limit > 0 and yielded >= args.limit:
                            return


def cmd_verify(args):
    n_ycds = 0
    n_anims = 0
    n_blocks = 0
    n_exact_blocks = 0
    n_b10 = 0
    n_b10_ok = 0
    n_b10_no_t1 = 0
    n_b10_rem = 0
    n_b10_chunks = 0
    n_b10_atbl = 0
    n_b10_neg = 0
    sb_checks = 0
    sb_matches = 0
    n_cov_ok = 0
    n_cov_tot = 0
    max_quat_norm_err = 0.0
    max_b7_overshoot = 0.0
    b8_min_n = None
    b8_max_n = None
    stitch_checks = 0
    stitch_max_scalar = 0.0
    stitch_max_quat = 0.0
    bucket_counts = Counter()
    val_bounds = {}

    for label, virt in _load_ycd_virts(args):
        anims = list(iter_decoded_anims_in_ycd(virt))
        if not anims:
            continue
        n_ycds += 1
        for an in anims:
            n_anims += 1
            stitch_checks += an["stitch_checks"]
            stitch_max_scalar = max(stitch_max_scalar, an["stitch_max_scalar_diff"])
            stitch_max_quat = max(stitch_max_quat, an["stitch_max_quat_err"])
            for blk in an["blocks"]:
                n_blocks += 1
                if blk["exact_layout"]:
                    n_exact_blocks += 1
                for ci, cv in enumerate(blk["counts"]):
                    if cv > 0:
                        bucket_counts[ci] += cv
                max_b7_overshoot = max(max_b7_overshoot, blk["b7_max_overshoot"])
                if blk["b8_min_norm"] is not None:
                    b8_min_n = blk["b8_min_norm"] if b8_min_n is None else min(b8_min_n, blk["b8_min_norm"])
                    b8_max_n = blk["b8_max_norm"] if b8_max_n is None else max(b8_max_n, blk["b8_max_norm"])
                for d in blk["b10_diags"]:
                    n_b10 += 1
                    if "error" not in d:
                        n_b10_ok += 1
                        if not d["trailing_ones"]:
                            n_b10_no_t1 += 1
                        if d["exact_rem_words"]:
                            n_b10_rem += 1
                        if d["exact_num_chunks"]:
                            n_b10_chunks += 1
                        if d["a_tbl_exact"]:
                            n_b10_atbl += 1
                        if d["min_int"] < 0:
                            n_b10_neg += 1
                        sb_checks += d["sb_checks"]
                        sb_matches += d["sb_matches"]
            # Track coverage & value bounds
            n_cov_tot += 1
            if len(an["stitched"]) == sum(1 for t in an["tracks"] if t["num_comps"] > 0):
                n_cov_ok += 1
            for tr in an["tracks"]:
                ti = tr["index"]
                if ti not in an["stitched"]:
                    continue
                series = an["stitched"][ti]
                tname = tr["track_type"]
                if tr["format"] == 0:
                    nf = an["total_frames"]
                    for fr in range(0, nf, max(1, nf // 16)):
                        nrm = math.sqrt(sum(series[c][fr] ** 2 for c in range(4)))
                        max_quat_norm_err = max(max_quat_norm_err, abs(nrm - 1.0))
                lo = min(min(c_arr) for c_arr in series)
                hi = max(max(c_arr) for c_arr in series)
                if tname not in val_bounds:
                    val_bounds[tname] = [lo, hi]
                else:
                    val_bounds[tname][0] = min(val_bounds[tname][0], lo)
                    val_bounds[tname][1] = max(val_bounds[tname][1], hi)

    print(f"=== crBlockStream & bucket[10] Verification: {args.rpf} ===")
    print(f"  YCDs / Anims / Blocks   : {n_ycds:,} / {n_anims:,} / {n_blocks:,} ({n_exact_blocks:,}/{n_blocks:,} exact block layout)")
    print(f"  Track-DOF full coverage : {n_cov_ok:,}/{n_cov_tot:,} animations")
    print(f"  Channel counts by bucket: {dict(sorted(bucket_counts.items()))}")
    print(f"  bucket[10] channels     : {n_b10:,} ({n_b10_ok:,}/{n_b10:,} decoded OK)")
    if n_b10_ok > 0:
        print(f"    no trailing 1-bits    : {n_b10_no_t1:,}/{n_b10_ok:,}")
        print(f"    exact rem_words       : {n_b10_rem:,}/{n_b10_ok:,}")
        print(f"    exact num_chunks      : {n_b10_chunks:,}/{n_b10_ok:,}")
        print(f"    exact a_tbl offsets   : {n_b10_atbl:,}/{n_b10_ok:,}")
        print(f"    superblock anchors    : {sb_matches:,}/{sb_checks:,} (exact integer match at frame 64*s)")
        print(f"    negative quant ints   : {n_b10_neg:,}/{n_b10_ok:,}")
    print(f"  Quat unit-norm |n-1| max: {max_quat_norm_err:.3e}  (b7 pre-clamp overshoot max={max_b7_overshoot:.3e})")
    if b8_min_n is not None:
        print(f"  bucket[8] pre-norm ||q||: [{b8_min_n:.6f}, {b8_max_n:.6f}]")
    if stitch_checks > 0:
        print(f"  Multi-block stitch ({stitch_checks:,} joins): max_quat(1-|dot|)={stitch_max_quat:.3e}, max_scalar_diff={stitch_max_scalar:.3e}")
    print("  Decoded value bounds by track type:")
    for tname, (lo, hi) in sorted(val_bounds.items()):
        print(f"    {tname:<26s}: [{lo:+.5f}, {hi:+.5f}]")


def cmd_inspect(args):
    args.limit = 1
    args.sample = False
    args.offset_mb = 0
    args.max_mb = 16
    args.sample_mb = 4
    args.per_awc = 64
    for label, virt in _load_ycd_virts(args):
        anims = list(iter_decoded_anims_in_ycd(virt))
        if not anims:
            print(f"No animations found at {label}")
            return
        an = anims[min(args.anim_index, len(anims) - 1)]
        print(
            f"[{label}] anim={an['name']}  dur={an['duration']:.3f}s  fps={an['fps']:.2f}  "
            f"frames={an['total_frames']}  blocks={len(an['blocks'])}  tracks={len(an['tracks'])}"
        )
        for bi, blk in enumerate(an["blocks"]):
            c = blk["counts"]
            print(
                f"  blk[{bi}]: nf={blk['num_frames']} stride={blk['frame_stride']}B exact={blk['exact_layout']} "
                f"counts={c}"
            )
            b10_idxs = blk["b_idx"][10]
            for ci, d in enumerate(blk["b10_diags"][: args.channels]):
                idx = b10_idxs[ci]
                ti, comp = divmod(idx, 4)
                tr = an["tracks"][ti]
                print(
                    f"    b10[{ci:2d}] track[{ti:3d}].{comp} ({tr['track_type']} {tr['bone_name']}) "
                    f"wc={d['word_count']}({d['word_count']*4}B) ob={d['offset_bits']} ab={d['anchor_bits']} "
                    f"chunks={d['num_chunks']} q={d['quantum']:.6g} off={d['offset']:.6g} "
                    f"sb={d['sb_matches']}/{d['sb_checks']} widths={d['widths'][:12]}"
                )
                if args.frames > 0:
                    vals = blk["comps"][(ti, comp)][: args.frames]
                    print("            samples: " + " ".join(f"{v:+.5f}" for v in vals))
        return
    print("No matching resource found.")


def cmd_export(args):
    args.limit = 1
    args.sample = False
    args.offset_mb = 0
    args.max_mb = 16
    args.sample_mb = 4
    args.per_awc = 64

    skel = None
    if args.skeleton_rpf and args.skeleton_offset:
        skel = load_skeleton_from_rpf(args.skeleton_rpf, int(args.skeleton_offset, 0))
        if not skel:
            print(f"Warning: failed to load skeleton from {args.skeleton_rpf} @ {args.skeleton_offset}")

    fmt = args.format
    if fmt == "auto":
        ext = os.path.splitext(args.out)[1].lower().lstrip(".")
        fmt = ext if ext in ("glb", "bvh", "json") else "json"

    for label, virt in _load_ycd_virts(args):
        anims = list(iter_decoded_anims_in_ycd(virt))
        if not anims:
            print(f"No animations found at {label}")
            return
        an = None
        if args.anim_name:
            for cand in anims:
                if args.anim_name.lower() in cand["name"].lower():
                    an = cand
                    break
        if an is None:
            an = anims[min(args.anim_index, len(anims) - 1)]

        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        if fmt == "json":
            n_ch = export_json(an, args.out, skel=skel)
        elif fmt == "bvh":
            n_ch = export_bvh(an, args.out, skel=skel)
        elif fmt == "glb":
            n_ch = export_glb(an, args.out, skel=skel)
        else:
            raise ValueError(f"Unsupported format: {fmt}")

        sz = os.path.getsize(args.out)
        print(
            f"Exported {an['name']} ({an['total_frames']} frames @ {an['fps']:.2f} fps, "
            f"{len(an['tracks'])} tracks, {n_ch} exported channels/joints) -> {args.out} ({sz:,} bytes, {fmt.upper()})"
        )
        return
    print("No matching resource found.")


def _default_rel(args) -> str:
    """Default archive for an omitted positional: audio.rpf in --mode audio, else anim.rpf."""
    return "audio.rpf" if getattr(args, "mode", "auto") == "audio" else "anim.rpf"


def default_export_path(args) -> str:
    """D:\\GTA6-work\\anim_export\\<archive>_<OFFSET>[_s<stream>|_a<index>].<fmt>"""
    stem = os.path.splitext(os.path.basename(args.rpf))[0]
    name = f"{stem}_{int(args.offset, 0):X}"
    if "audio" in stem.lower() or args.mode == "audio":
        name += f"_s{args.stream}"
    elif args.anim_name:
        name += "_" + "".join(c if c.isalnum() or c in "-_." else "_" for c in args.anim_name)
    else:
        name += f"_a{args.anim_index}"
    ext = args.format if args.format != "auto" else "glb"
    return os.path.join(gta6_paths.default_out_dir(TOOL), f"{name}.{ext}")


def resolve_paths(args) -> None:
    """Fill path defaults after parsing: archive under --game-dir, export --out, read-only guard."""
    gd = args.game_dir
    args.rpf = gta6_paths.resolve_archive(args.rpf, gd, _default_rel(args))
    if args.cmd == "export":
        if args.skeleton_rpf:
            args.skeleton_rpf = gta6_paths.resolve_archive(args.skeleton_rpf, gd, "packs.rpf")
        if not args.out:
            args.out = default_export_path(args)
        gta6_paths.check_out_path(args.out, gd)


def main():
    ap = argparse.ArgumentParser(
        description="Decode, verify, and export RAGE 9 crBlockStream animations (including bucket[10] DPCM curves)"
    )
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rpf_help = "Path to anim.rpf or audio.rpf (default: <game-dir>\\anim.rpf, or audio.rpf with --mode audio)"

    p_ver = sub.add_parser("verify", help="Verify bucket[10] framing, continuity, and bounds across anim.rpf / audio.rpf")
    p_ver.add_argument("rpf", nargs="?", help=rpf_help)
    p_ver.add_argument("--mode", choices=["auto", "anim", "audio"], default="auto")
    p_ver.add_argument("--offset", default="", help="Verify exact RSC or AWC offset (hex/dec)")
    p_ver.add_argument("--stream", type=int, default=-1, help="Filter AWC stream index (-1 = all)")
    p_ver.add_argument("--offset-mb", type=int, default=0)
    p_ver.add_argument("--max-mb", type=int, default=16)
    p_ver.add_argument("--sample", action="store_true", help="Sample windows across the archive")
    p_ver.add_argument("--sample-mb", type=int, default=2)
    p_ver.add_argument("--limit", type=int, default=50, help="Max YCD / AWC-0x5C payloads to verify")
    p_ver.add_argument("--per-awc", type=int, default=16, help="Max 0x5C streams per AWC container")
    gta6_paths.add_game_dir_arg(p_ver, suppress=True)
    p_ver.set_defaults(func=cmd_verify)

    p_ins = sub.add_parser("inspect", help="Inspect a single animation's bucket[10] channels and decoded samples")
    p_ins.add_argument("rpf", nargs="?", help=rpf_help)
    p_ins.add_argument("--mode", choices=["auto", "anim", "audio"], default="auto")
    p_ins.add_argument("--offset", required=True, help="Exact RSC or AWC offset (hex/dec)")
    p_ins.add_argument("--stream", type=int, default=0, help="AWC stream index (audio mode)")
    p_ins.add_argument("--anim-index", type=int, default=0, help="Animation index within YCD")
    p_ins.add_argument("--channels", type=int, default=8, help="Max bucket[10] channels to print")
    p_ins.add_argument("--frames", type=int, default=8, help="Decoded sample frames to print per channel")
    gta6_paths.add_game_dir_arg(p_ins, suppress=True)
    p_ins.set_defaults(func=cmd_inspect)

    p_exp = sub.add_parser("export", help="Export decoded multi-frame animation to .glb, .bvh, or .json")
    p_exp.add_argument("rpf", nargs="?", help=rpf_help)
    p_exp.add_argument("--mode", choices=["auto", "anim", "audio"], default="auto")
    p_exp.add_argument("--offset", required=True, help="Exact RSC or AWC offset (hex/dec)")
    p_exp.add_argument("--stream", type=int, default=0, help="AWC stream index (audio mode)")
    p_exp.add_argument("--anim-index", type=int, default=0, help="Animation index within YCD")
    p_exp.add_argument("--anim-name", default="", help="Substring match for animation name")
    p_exp.add_argument("--skeleton-rpf", default="", help="Optional RPF containing crSkeletonData")
    p_exp.add_argument("--skeleton-offset", default="", help="Optional RSC offset of crSkeletonData")
    p_exp.add_argument("--format", choices=["auto", "glb", "bvh", "json"], default="auto")
    p_exp.add_argument(
        "-o", "--out", default=None, metavar="PATH",
        help="Output file path (.glb, .bvh, or .json) (default: "
             + gta6_paths.default_out_dir(TOOL, "<archive>_<OFFSET>_<s|a><n>.<fmt>") + ")")
    gta6_paths.add_game_dir_arg(p_exp, suppress=True)
    p_exp.set_defaults(func=cmd_export)

    args = ap.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
