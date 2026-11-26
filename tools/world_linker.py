#!/usr/bin/env python3
"""
RAGE 9 (GTA VI) World Asset Cross-Linker & TTDB (`RDS5`/`ETPF`) Directory Tool.

Cross-links the full GTA VI world rendering pipeline purely from unencrypted
RPF9 and TTDB (.ttpf) assets (zero executables or DLLs touched):

    .ymap (CMapData / CEntityDef)
      -> .ytyp (CMapTypes / CBaseArchetypeDef / derived archetypes)
        -> .ydr (rmcDrawable / grmShaderGroup / grcTextureReference)
          -> .ttpf (RDS5 / ETPF tiled texture database across data/ttdb + pack/*/data/ttdb)

Subcommands:
  ttdb-index   Index and verify all .ttpf (RDS5/ETPF) files in a GTA VI install.
  ttdb-lookup  Look up textures by atHash64, plaintext name, or atStringHash (via cache).
  ytyp-scan    Scan RPF9 archives (or a single offset) for CMapTypes (.ytyp) archetypes.
  ymap-scan    Scan RPF9 archives (or a single offset) for CMapData (.ymap) placements.
  trace        End-to-end cross-link .ymap -> .ytyp -> .ydr -> .ttpf with hit rates & chains.
  verify       Run all world_asset_pipeline.md invariant checks against a GTA VI install.
"""

from __future__ import annotations

import argparse
import bisect
import glob
import json
import os
import re
import struct
import sys
import zlib
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

TOOL = "world_linker"
LEVELS_REL = "levels.rpf"
MINIGAME_REL = os.path.join("pack", "shared_minigame000", "shared_minigame000.rpf")
# Default archive per subcommand (the documented examples' archives).
DEFAULT_RPF_REL = {
    "ytyp-scan": LEVELS_REL,
    "ymap-scan": LEVELS_REL,
    "trace": MINIGAME_REL,
}


# ---------------------------------------------------------------------------
# RAGE 9 Constants & Hash Functions
# ---------------------------------------------------------------------------

_M32 = 0xFFFFFFFF
_M64 = 0xFFFFFFFFFFFFFFFF

HASH_CMAPTYPES = 0xD98BB561           # joaat_lit("CMapTypes")
HASH_CMAPDATA = 0xD3593FA6            # joaat_lit("CMapData")
HASH_CBASEARCHETYPEDEF = 0x82D6FC83   # joaat_lit("CBaseArchetypeDef")
HASH_CTIMEARCHETYPEDEF = 0x76B0C56C   # joaat_lit("CTimeArchetypeDef")
HASH_CMLOARCHETYPEDEF = 0x10506455    # joaat_lit("CMloArchetypeDef")
HASH_CENTITYDEF = 0xCE501483          # joaat_lit("CEntityDef")
HASH_CMLOINSTANCEDEF = 0x09CC28BE     # joaat_lit("CMloInstanceDef")

KNOWN_STRUCT_NAMES: Dict[int, str] = {
    HASH_CMAPTYPES: "CMapTypes",
    HASH_CMAPDATA: "CMapData",
    HASH_CBASEARCHETYPEDEF: "CBaseArchetypeDef",
    HASH_CTIMEARCHETYPEDEF: "CTimeArchetypeDef",
    HASH_CMLOARCHETYPEDEF: "CMloArchetypeDef",
    HASH_CENTITYDEF: "CEntityDef",
    HASH_CMLOINSTANCEDEF: "CMloInstanceDef",
    0xBA049770: "CEntityDef_Ext368",
    0x7C475B5D: "CEntityDef_Ext416",
}

ASSET_TYPE_NAMES: Dict[int, str] = {
    0: "UNINITIALIZED",
    1: "FRAGMENT",
    2: "DRAWABLE",
    3: "DRAWABLE_DICTIONARY",
    4: "ASSETLESS",
}

DXGI_FORMATS: Dict[int, str] = {
    2: "R32G32B32A32_FLOAT",
    10: "R16G16B16A16_FLOAT",
    11: "R16G16B16A16_UNORM",
    24: "R10G10B10A2_UNORM",
    26: "R11G11B10_FLOAT",
    28: "R8G8B8A8_UNORM",
    29: "R8G8B8A8_UNORM_SRGB",
    34: "R16G16_FLOAT",
    35: "R16G16_UNORM",
    41: "R32_FLOAT",
    49: "R8G8_UNORM",
    54: "R16_FLOAT",
    56: "R16_UNORM",
    61: "R8_UNORM",
    65: "A8_UNORM",
    71: "BC1_UNORM",
    72: "BC1_UNORM_SRGB",
    74: "BC2_UNORM",
    75: "BC2_UNORM_SRGB",
    77: "BC3_UNORM",
    78: "BC3_UNORM_SRGB",
    80: "BC4_UNORM",
    81: "BC4_SNORM",
    83: "BC5_UNORM",
    84: "BC5_SNORM",
    87: "B8G8R8A8_UNORM",
    91: "B8G8R8A8_UNORM_SRGB",
    95: "BC6H_UF16",
    96: "BC6H_SF16",
    98: "BC7_UNORM",
    99: "BC7_UNORM_SRGB",
}

DIM_NAMES: Dict[int, str] = {
    1: "2D",
    2: "CUBE",
    3: "3D",
    5: "2D_ARRAY",
}

CODEC_NAMES: Dict[int, str] = {
    0x04: "BCPACK",
    0x14: "BCPACK_14",
    0x18: "ZLIB_18",
    0x1C: "ZLIB_1C",
    0x20: "ZLIB",
}


def joaat_lit(s: str) -> int:
    """32-bit atLiteralStringHash (case-sensitive JOAAT)."""
    h = 0
    for b in s.encode("utf-8"):
        h = (h + b) & _M32
        h = (h + (h << 10)) & _M32
        h ^= (h >> 6)
    h = (h + (h << 3)) & _M32
    h ^= (h >> 11)
    h = (h + (h << 15)) & _M32
    return h


def joaat_lower(s: str) -> int:
    """32-bit atStringHash (case-insensitive lowercase JOAAT)."""
    return joaat_lit(s.lower())


def _rotl64(x: int, r: int) -> int:
    return ((x << r) | (x >> (64 - r))) & _M64


def murmur3_x64_128(data: bytes, seed: int = 0) -> Tuple[int, int]:
    """Standard MurmurHash3_x64_128 returning (h1, h2)."""
    c1 = 0x87C37B91114253D5
    c2 = 0x4CF5AD432745937F

    def fmix64(k: int) -> int:
        k ^= k >> 33
        k = (k * 0xFF51AFD7ED558CCD) & _M64
        k ^= k >> 33
        k = (k * 0xC4CEB9FE1A85EC53) & _M64
        k ^= k >> 33
        return k

    h1 = h2 = seed & _M64
    n = len(data)
    nblocks = n // 16
    for i in range(nblocks):
        k1, k2 = struct.unpack_from("<QQ", data, i * 16)
        k1 = (k1 * c1) & _M64
        k1 = _rotl64(k1, 31)
        k1 = (k1 * c2) & _M64
        h1 ^= k1
        h1 = _rotl64(h1, 27)
        h1 = (h1 + h2) & _M64
        h1 = (h1 * 5 + 0x52DCE729) & _M64

        k2 = (k2 * c2) & _M64
        k2 = _rotl64(k2, 33)
        k2 = (k2 * c1) & _M64
        h2 ^= k2
        h2 = _rotl64(h2, 31)
        h2 = (h2 + h1) & _M64
        h2 = (h2 * 5 + 0x38495AB5) & _M64

    tail = data[nblocks * 16 :]
    k1 = k2 = 0
    for i in range(len(tail) - 1, -1, -1):
        if i >= 8:
            k2 = (k2 << 8) | tail[i]
        else:
            k1 = (k1 << 8) | tail[i]
    if len(tail) > 8:
        k2 = (k2 * c2) & _M64
        k2 = _rotl64(k2, 33)
        k2 = (k2 * c1) & _M64
        h2 ^= k2
    if len(tail) > 0:
        k1 = (k1 * c1) & _M64
        k1 = _rotl64(k1, 31)
        k1 = (k1 * c2) & _M64
        h1 ^= k1

    h1 ^= n
    h2 ^= n
    h1 = (h1 + h2) & _M64
    h2 = (h2 + h1) & _M64
    h1 = fmix64(h1)
    h2 = fmix64(h2)
    h1 = (h1 + h2) & _M64
    h2 = (h2 + h1) & _M64
    return h1, h2


def at_hash64(s: str) -> int:
    """RAGE 9 64-bit atHash64: MurmurHash3_x64_128(s.lower().encode('utf-8'), 0).h1."""
    return murmur3_x64_128(s.lower().encode("utf-8"), 0)[0]


# ---------------------------------------------------------------------------
# RDS5 + ETPF (.ttpf) Reader & Sharded Index
# ---------------------------------------------------------------------------

_RE_SHARD = re.compile(r"_(\d+)_(\d+)\.ttpf$", re.IGNORECASE)


def find_ttpf_files(game_dir: str) -> List[str]:
    p1 = glob.glob(os.path.join(game_dir, "data", "ttdb", "**", "*.ttpf"), recursive=True)
    p2 = glob.glob(os.path.join(game_dir, "pack", "*", "data", "ttdb", "**", "*.ttpf"), recursive=True)
    return sorted(set(p1 + p2))


def parse_shard_info(path: str) -> Optional[Tuple[int, int]]:
    """Return (shard_index, shard_mask) for sharded files like ttdb_maps_3_7.ttpf."""
    m = _RE_SHARD.search(os.path.basename(path))
    if not m:
        return None
    k, mask = int(m.group(1)), int(m.group(2))
    if mask > 0 and (mask & (mask + 1)) == 0 and 0 <= k <= mask:
        return k, mask
    return None


def read_rds5_header(f) -> Dict[str, Any]:
    f.seek(0)
    magic, chunk_cnt, uncomp_lo, flags_hi, blk_cnt, reserved = struct.unpack("<4sIIIII", f.read(24))
    if magic != b"RDS5":
        raise ValueError(f"Not an RDS5 file (magic={magic!r})")
    uncomp_size = uncomp_lo | ((flags_hi & 0x00FFFFFF) << 32)
    return {
        "chunk_count": chunk_cnt,
        "uncomp_size": uncomp_size,
        "uncomp_pages": uncomp_size // 0x1000,
        "version": (flags_hi >> 24) & 0xFF,
        "index_blocks": blk_cnt,
        "etpf_offset": blk_cnt * 0x100,
        "reserved": reserved,
    }


def read_rds5_chunks(f, chunk_cnt: int) -> List[Tuple[int, int, int, int]]:
    """Return list of (file_offset, codec, uncomp_page, trailing_pad) including trailing sentinel."""
    f.seek(0x18)
    raw = f.read(chunk_cnt * 8)
    out: List[Tuple[int, int, int, int]] = []
    for i in range(chunk_cnt):
        q = struct.unpack_from("<Q", raw, i * 8)[0]
        if q == 0:
            break
        out.append((
            (q & 0xFFFFFF) << 8,
            (q >> 24) & 0x3F,
            (q >> 30) & 0x3FFFFF,
            (q >> 52) & 0xFFF,
        ))
    return out


def decode_etpf_desc(d0: int, d1: int, d2: int, d3: int, next_page: int) -> Dict[str, Any]:
    w = (d0 & 0x3FFF) + 1
    h = ((d0 >> 14) & 0x3FFF) + 1
    mips = ((d0 >> 28) & 0xF) + 1
    stream_mips = d1 & 7
    dxgi = (d1 >> 3) & 0x7F
    non_2d = (d1 >> 10) & 1
    slices_m1 = (d1 >> 11) & 0x3FF
    dim_type = (d1 >> 21) & 7
    tile_mode = (d1 >> 24) & 0xFF
    page_off = d2 & 0x1FFFFF
    d2_mip_pack = (d2 >> 21) & 0x7FF
    depth = 6 if dim_type == 2 else (slices_m1 + 1)
    page_span = max(0, next_page - page_off)
    return {
        "width": w,
        "height": h,
        "depth": depth,
        "mips": mips,
        "stream_mips": stream_mips,
        "dxgi": dxgi,
        "dxgi_name": DXGI_FORMATS.get(dxgi, f"DXGI_{dxgi}"),
        "non_2d": non_2d,
        "dim_type": dim_type,
        "dim_name": DIM_NAMES.get(dim_type, f"DIM_{dim_type}"),
        "tile_mode": tile_mode,
        "swizzle": "64KB_S" if tile_mode == 0 else "4KB_S",
        "page_offset": page_off,
        "byte_offset": page_off * 0x1000,
        "page_span": page_span,
        "d2_mip_pack": d2_mip_pack,
        "d2_c0_pages": d2_mip_pack & 0x1F,
        "d2_c1_code": (d2_mip_pack >> 5) & 0x1F,
        "d2_large_flag": (d2_mip_pack >> 10) & 1,
        "d3": d3,
        "d3_align_pad_pages": (d3 >> 21) & 0x7FF,
    }


def lookup_chunks_for_range(
    chunks: List[Tuple[int, int, int, int]],
    page_start: int,
    page_span: int,
) -> List[Dict[str, Any]]:
    """Binary-search RDS5 chunk table for all chunks overlapping [page_start, page_start + page_span)."""
    if len(chunks) < 2 or page_span <= 0:
        return []
    pages = [c[2] for c in chunks[:-1]]
    idx = bisect.bisect_left(pages, page_start)
    if idx >= len(pages) or pages[idx] != page_start:
        if idx > 0:
            idx -= 1
        else:
            return []
    page_end = page_start + page_span
    res: List[Dict[str, Any]] = []
    k = idx
    while k < len(chunks) - 1 and chunks[k][2] < page_end:
        fo, cod, up, pad = chunks[k]
        nfo, _, nup, _ = chunks[k + 1]
        res.append({
            "chunk_index": k,
            "file_offset": fo,
            "comp_size": (nfo - fo) - pad,
            "trailing_pad": pad,
            "uncomp_page": up,
            "uncomp_pages": nup - up,
            "uncomp_bytes": (nup - up) * 0x1000,
            "codec": cod,
            "codec_name": CODEC_NAMES.get(cod, f"0x{cod:02X}"),
        })
        k += 1
    return res


def lookup_hash_in_ttpf(path: str, target_h64: int, game_dir: str = "") -> Optional[Dict[str, Any]]:
    """Fast binary-search lookup of a single atHash64 inside one .ttpf file (with shard skip)."""
    shard = parse_shard_info(path)
    if shard is not None and (target_h64 & shard[1]) != shard[0]:
        return None
    with open(path, "rb") as f:
        rds = read_rds5_header(f)
        f.seek(rds["etpf_offset"])
        em, ev, cnt, extra = struct.unpack("<4sIII", f.read(16))
        if em != b"ETPF" or cnt == 0:
            return None
        hs1_off = rds["etpf_offset"] + 16 + cnt * 16
        # Binary search directly on disk without reading the whole file
        lo, hi = 0, cnt - 1
        found_idx = -1
        while lo <= hi:
            mid = (lo + hi) // 2
            f.seek(hs1_off + mid * 8)
            val = struct.unpack("<Q", f.read(8))[0]
            if val == target_h64:
                found_idx = mid
                break
            if val < target_h64:
                lo = mid + 1
            else:
                hi = mid - 1
        if found_idx == -1:
            return None

        # Read descriptor + next descriptor (for page_span) + secondary hash + RDS5 chunks
        f.seek(rds["etpf_offset"] + 16 + found_idx * 16)
        d0, d1, d2, d3 = struct.unpack("<IIII", f.read(16))
        if found_idx + 1 < cnt:
            _, _, nd2, _ = struct.unpack("<IIII", f.read(16))
            next_page = nd2 & 0x1FFFFF
        else:
            next_page = rds["uncomp_pages"]
        f.seek(hs1_off + cnt * 8 + found_idx * 8)
        h2 = struct.unpack("<Q", f.read(8))[0]
        chunks = read_rds5_chunks(f, rds["chunk_count"])

    desc = decode_etpf_desc(d0, d1, d2, d3, next_page)
    desc["file"] = os.path.relpath(path, game_dir) if game_dir else path
    desc["index"] = found_idx
    desc["hash64"] = target_h64
    desc["secondary_hash64"] = h2
    desc["chunks"] = lookup_chunks_for_range(chunks, desc["page_offset"], desc["page_span"])
    return desc


def build_ttdb_memory_index(game_dir: str) -> Tuple[Dict[int, Tuple[str, int, int, int, int, int, int, int]], List[Dict[str, Any]]]:
    """
    Load all .ttpf ETPF directories across data/ttdb and pack/*/data/ttdb into memory.
    Returns:
      - h64_map: atHash64 -> (rel_path, idx, w, h, mips, dxgi, page_off, page_span)
      - file_summaries: per-file verification & stats list
    """
    paths = find_ttpf_files(game_dir)
    h64_map: Dict[int, Tuple[str, int, int, int, int, int, int, int]] = {}
    summaries: List[Dict[str, Any]] = []

    for p in paths:
        rel = os.path.relpath(p, game_dir)
        disk_sz = os.path.getsize(p)
        shard = parse_shard_info(p)
        with open(p, "rb") as f:
            rds = read_rds5_header(f)
            f.seek(rds["etpf_offset"])
            em, ev, cnt, extra = struct.unpack("<4sIII", f.read(16))
            if em != b"ETPF":
                continue
            descs_raw = f.read(cnt * 16)
            hs1 = struct.unpack(f"<{cnt}Q", f.read(cnt * 8))

        is_sorted = all(hs1[i] < hs1[i + 1] for i in range(cnt - 1))
        shard_bad = 0
        if shard is not None:
            k, mask = shard
            shard_bad = sum(1 for v in hs1 if (v & mask) != k)

        pages = [struct.unpack_from("<I", descs_raw, i * 16 + 8)[0] & 0x1FFFFF for i in range(cnt)]
        for i, h64 in enumerate(hs1):
            d0, d1 = struct.unpack_from("<II", descs_raw, i * 16)
            w = (d0 & 0x3FFF) + 1
            h = ((d0 >> 14) & 0x3FFF) + 1
            mips = ((d0 >> 28) & 0xF) + 1
            dxgi = (d1 >> 3) & 0x7F
            p0 = pages[i]
            p1 = pages[i + 1] if i + 1 < cnt else rds["uncomp_pages"]
            h64_map[h64] = (rel, i, w, h, mips, dxgi, p0, max(0, p1 - p0))

        summaries.append({
            "file": rel,
            "disk_bytes": disk_sz,
            "uncomp_bytes": rds["uncomp_size"],
            "chunks": rds["chunk_count"] - 1,
            "etpf_version": ev,
            "textures": cnt,
            "extra_bytes": extra,
            "extra_per_tex": round(extra / cnt, 2) if cnt else 0.0,
            "hashes_sorted": is_sorted,
            "shard": list(shard) if shard else None,
            "shard_mismatches": shard_bad,
        })

    return h64_map, summaries


def verify_ttpf_file(path: str, game_dir: str = "") -> Optional[Dict[str, Any]]:
    """Verify RDS5/ETPF structural, sorting, sharding, alignment, and 2D mip-chunk invariants for one .ttpf file."""
    rel = os.path.relpath(path, game_dir) if game_dir else path
    disk_sz = os.path.getsize(path)
    shard = parse_shard_info(path)
    with open(path, "rb") as f:
        rds = read_rds5_header(f)
        chunks = read_rds5_chunks(f, rds["chunk_count"])
        f.seek(rds["etpf_offset"])
        em, ev, cnt, extra = struct.unpack("<4sIII", f.read(16))
        if em != b"ETPF":
            return None
        descs_raw = f.read(cnt * 16)
        hs1 = struct.unpack(f"<{cnt}Q", f.read(cnt * 8))
        end_extra = rds["etpf_offset"] + 16 + cnt * 32 + extra
        first_chunk_off = chunks[0][0] if chunks else 0
        pad_len = first_chunk_off - end_extra
        f.seek(end_extra)
        pad_bytes = f.read(max(0, pad_len)) if pad_len >= 0 else b"\x01"

    is_sorted = all(hs1[i] < hs1[i + 1] for i in range(cnt - 1))
    shard_bad = 0
    if shard is not None:
        k, mask = shard
        shard_bad = sum(1 for v in hs1 if (v & mask) != k)

    pages = [struct.unpack_from("<I", descs_raw, i * 16 + 8)[0] & 0x1FFFFF for i in range(cnt)]
    pages_strict = all(pages[i] < pages[i + 1] for i in range(cnt - 1))

    chunk_pages = [c[2] for c in chunks[:-1]]
    chunk_page_set = set(chunk_pages)
    unaligned_starts = sum(1 for pg in pages if pg not in chunk_page_set)

    dim2d_gt1_total = 0
    dim2d_gt1_exact = 0
    dim2d_m1_total = 0
    dim2d_m1_single = 0
    for i in range(cnt):
        d0, d1 = struct.unpack_from("<II", descs_raw, i * 16)
        dim_type = (d1 >> 21) & 7
        if dim_type != 1:
            continue
        mips = ((d0 >> 28) & 0xF) + 1
        stream_mips = d1 & 7
        p0 = pages[i]
        p1 = pages[i + 1] if i + 1 < cnt else rds["uncomp_pages"]
        idx0 = bisect.bisect_left(chunk_pages, p0)
        idx1 = bisect.bisect_left(chunk_pages, p1)
        n_chunks = max(0, idx1 - idx0)
        if mips > 1:
            dim2d_gt1_total += 1
            if n_chunks - 1 == stream_mips:
                dim2d_gt1_exact += 1
        else:
            dim2d_m1_total += 1
            if n_chunks == 1:
                dim2d_m1_single += 1

    return {
        "file": rel,
        "disk_bytes": disk_sz,
        "uncomp_bytes": rds["uncomp_size"],
        "chunks": rds["chunk_count"] - 1,
        "textures": cnt,
        "extra_bytes": extra,
        "extra_per_tex": round(extra / cnt, 2) if cnt else 0.0,
        "extra_align16": (extra % 16) == 0,
        "zero_padded_to_chunk0": pad_len >= 0 and all(b == 0 for b in pad_bytes),
        "chunk0_align256": (first_chunk_off % 0x100) == 0,
        "chunk0_rel_align4k": ((first_chunk_off - rds["etpf_offset"]) % 0x1000) == 0,
        "hashes_sorted": is_sorted,
        "pages_strict": pages_strict,
        "shard": list(shard) if shard else None,
        "shard_mismatches": shard_bad,
        "unaligned_starts": unaligned_starts,
        "dim2d_gt1_total": dim2d_gt1_total,
        "dim2d_gt1_exact": dim2d_gt1_exact,
        "dim2d_m1_total": dim2d_m1_total,
        "dim2d_m1_single": dim2d_m1_single,
    }


def inspect_ydr_bridge(virt: bytes) -> Optional[Dict[str, Any]]:
    """Inspect the rmcDrawable -> grmShaderGroup -> grmShader -> grcTextureReference -> grcTextureName pointer chain."""
    yr = parse_ydr_virt(virt)
    if not yr:
        return None
    sg_ptr = struct.unpack_from("<Q", virt, 0x10)[0]
    sg = sg_ptr & 0x0FFFFFFF
    if sg + 0x20 > len(virt):
        return None
    sh_arr_ptr, sh_cnt, sh_cap = struct.unpack_from("<QHH", virt, sg + 0x10)
    sh_arr = sh_arr_ptr & 0x0FFFFFFF
    if sh_cnt == 0 or sh_arr + 8 > len(virt):
        return None
    sh0_ptr = struct.unpack_from("<Q", virt, sh_arr)[0]
    so0 = sh0_ptr & 0x0FFFFFFF
    if so0 + 0x18 > len(virt):
        return None
    sh0_hash, sh0_marker = struct.unpack_from("<II", virt, so0)
    ta_ptr = struct.unpack_from("<Q", virt, so0 + 0x10)[0]
    ta = ta_ptr & 0x0FFFFFFF
    first_ref = None
    for slot in range(24):
        if ta + (slot + 1) * 8 > len(virt):
            break
        tp = struct.unpack_from("<Q", virt, ta + slot * 8)[0]
        if tp == 0:
            continue
        if (tp >> 28) != 5:
            break
        to = tp & 0x0FFFFFFF
        if to + 0x38 > len(virt):
            break
        flags = struct.unpack_from("<I", virt, to + 0x10)[0]
        np_ptr = struct.unpack_from("<Q", virt, to + 0x30)[0]
        if (np_ptr >> 28) != 5:
            break
        npo = np_ptr & 0x0FFFFFFF
        if npo + 0x20 > len(virt):
            break
        str_ptr, h64, ns, h32 = struct.unpack_from("<QQQI", virt, npo)
        first_ref = {
            "slot": slot,
            "tref_ptr": tp,
            "flags": flags,
            "tname_ptr": np_ptr,
            "str_ptr": str_ptr,
            "hash64": h64,
            "namespace": ns,
            "hash32": h32,
            "tname_bytes_hex": virt[npo : npo + 32].hex(),
        }
        break
    return {
        "name": yr["name"],
        "sg_ptr": sg_ptr,
        "sh_arr_ptr": sh_arr_ptr,
        "shader_count": sh_cnt,
        "shader_capacity": sh_cap,
        "sh0_ptr": sh0_ptr,
        "sh0_hash": sh0_hash,
        "sh0_marker": sh0_marker,
        "tref_arr_ptr": ta_ptr,
        "first_ref": first_ref,
    }


def count_0drp_in_rpf(rpf_path: str) -> Dict[str, int]:
    """Count total 0DRP resources, CMapTypes, and CMapData in an RPF9 archive."""
    total_0drp = 0
    cmaptypes = 0
    cmapdata = 0
    for _base, buf in iter_rpf_regions(rpf_path):
        blen = len(buf)
        for rel in range(0, blen - 32, 0x1000):
            if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                continue
            try:
                virt = zlib.decompressobj().decompress(buf[rel + 16 : min(blen, rel + 16 + 131072)])
            except Exception:
                continue
            if len(virt) >= 0x50 and virt[0x10:0x14] == b"0DRP":
                total_0drp += 1
                hdr = parse_0drp_header(virt)
                if hdr:
                    if hdr["root_hash"] == HASH_CMAPTYPES:
                        cmaptypes += 1
                    elif hdr["root_hash"] == HASH_CMAPDATA:
                        cmapdata += 1
    return {"total_0drp": total_0drp, "cmaptypes": cmaptypes, "cmapdata": cmapdata}


# ---------------------------------------------------------------------------
# 0DRP (.ytyp CMapTypes & .ymap CMapData) Parsers
# ---------------------------------------------------------------------------

def read_0drp_virtual(f, base: int, max_chunks: int = 64) -> Optional[bytes]:
    """Read full virtual segment of a paged-zlib 0DRP (PRD0) resource at `base`."""
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None
    cur = base + 16
    out = bytearray()
    for _ in range(max_chunks):
        f.seek(cur)
        if f.read(2) != b"\x78\xda":
            break
        f.seek(cur)
        raw = f.read(2 * 1024 * 1024)
        d = zlib.decompressobj()
        try:
            part = d.decompress(raw)
        except Exception:
            break
        if not d.eof:
            break
        out.extend(part)
        comp = len(raw) - len(d.unused_data)
        cur = (cur + comp + 15) & ~15
        if len(part) < 65536:
            break
    if len(out) < 0x50 or out[0x10:0x14] != b"0DRP":
        return None
    return bytes(out)


def parse_0drp_header(virt: bytes) -> Optional[Dict[str, Any]]:
    """Parse 0DRP struct table & instance block directory."""
    if len(virt) < 0x50 or virt[0x10:0x14] != b"0DRP":
        return None
    ver = struct.unpack_from("<I", virt, 0x14)[0]
    root_id = struct.unpack_from("<Q", virt, 0x20)[0]
    tp, _ep, ip, _rp = struct.unpack_from("<4Q", virt, 0x28)
    nt, _ne, ni, _nx = struct.unpack_from("<4H", virt, 0x48)

    struct_sizes: Dict[int, int] = {}
    struct_members: Dict[int, List[Tuple[int, int, int, int, int]]] = {}
    if (tp >> 28) == 5:
        toff = tp & 0x0FFFFFFF
        for i in range(nt):
            if toff + (i + 1) * 32 > len(virt):
                break
            sh, _sig, _flg, mptr, ssz, _unk, nmem = struct.unpack_from("<IIQQIHH", virt, toff + i * 32)
            struct_sizes[sh] = ssz
            mems = []
            if (mptr >> 28) == 5:
                moff = mptr & 0x0FFFFFFF
                for j in range(nmem):
                    if moff + (j + 1) * 16 > len(virt):
                        break
                    mh, off_f, tid, sub, mflg, ref = struct.unpack_from("<IIBBHI", virt, moff + j * 16)
                    mems.append((mh, off_f, tid, mflg, ref))
            struct_members[sh] = mems

    bmap: Dict[int, Tuple[int, int, int]] = {}
    if (ip >> 28) == 5:
        ioff = ip & 0x0FFFFFFF
        for i in range(ni):
            if ioff + (i + 1) * 16 > len(virt):
                break
            sh, bsz, dptr = struct.unpack_from("<IIQ", virt, ioff + i * 16)
            boff = dptr & 0x0FFFFFFF if (dptr >> 28) == 5 else -1
            bmap[i + 1] = (sh, bsz, boff)

    rbid = root_id & 0xFFFFF
    if rbid not in bmap or bmap[rbid][2] < 0:
        return None
    root_hash = bmap[rbid][0]
    return {
        "version": ver,
        "root_id": root_id,
        "root_hash": root_hash,
        "root_off": bmap[rbid][2],
        "bmap": bmap,
        "struct_sizes": struct_sizes,
        "struct_members": struct_members,
    }


def _resolve_ref(ref: int, bmap: Dict[int, Tuple[int, int, int]]) -> Tuple[int, int]:
    """Resolve either a 0x50xxxxxx virtual pointer or a psoStructId into (byte_offset, struct_hash)."""
    if ref == 0:
        return -1, 0
    if (ref >> 28) == 5:
        return ref & 0x0FFFFFFF, 0
    bid = ref & 0xFFFFF
    boff = ref >> 20
    if bid not in bmap or bmap[bid][2] < 0:
        return -1, 0
    sh, _bsz, base = bmap[bid]
    return base + boff, sh


def parse_ytyp_0drp(virt: bytes) -> Optional[Dict[str, Any]]:
    """Parse CMapTypes (0xD98BB561) archetypes from a 0DRP virtual segment."""
    hdr = parse_0drp_header(virt)
    if not hdr or hdr["root_hash"] != HASH_CMAPTYPES:
        return None
    roff = hdr["root_off"]
    bmap = hdr["bmap"]
    if roff + 0x50 > len(virt):
        return None

    ytyp_name32 = struct.unpack_from("<I", virt, roff + 0x28)[0]
    a_ref, a_cnt, _a_cap = struct.unpack_from("<QHH", virt, roff + 0x18)
    archetypes: List[Dict[str, Any]] = []

    if a_cnt > 0 and a_ref != 0:
        arr_off, _ = _resolve_ref(a_ref, bmap)
        if arr_off >= 0:
            for i in range(a_cnt):
                if arr_off + (i + 1) * 8 > len(virt):
                    break
                eref = struct.unpack_from("<Q", virt, arr_off + i * 8)[0]
                eoff, esh = _resolve_ref(eref, bmap)
                if eoff < 0 or eoff + 0xA8 > len(virt):
                    continue
                if esh == 0:
                    esh = HASH_CBASEARCHETYPEDEF
                asset_h64, txd_h64, dd_h64, phys_h64, extra_h64 = struct.unpack_from("<5Q", virt, eoff + 0x08)
                lod_dist, special_attr = struct.unpack_from("<fI", virt, eoff + 0x38)
                bb_min = struct.unpack_from("<3f", virt, eoff + 0x40)
                bb_max = struct.unpack_from("<3f", virt, eoff + 0x4C)
                bs_centre = struct.unpack_from("<3f", virt, eoff + 0x58)
                bs_radius, flags = struct.unpack_from("<fI", virt, eoff + 0x64)
                hd_tex_dist = struct.unpack_from("<f", virt, eoff + 0x70)[0]
                name32, clip32, phys32, asset_type, asset_name32 = struct.unpack_from("<5I", virt, eoff + 0x78)
                guid = struct.unpack_from("<Q", virt, eoff + 0xA0)[0]
                archetypes.append({
                    "struct_hash": esh,
                    "struct_name": KNOWN_STRUCT_NAMES.get(esh, f"0x{esh:08X}"),
                    "name32": name32,
                    "asset_name32": asset_name32,
                    "asset_h64": asset_h64,
                    "txd_h64": txd_h64,
                    "dd_h64": dd_h64,
                    "phys_h64": phys_h64,
                    "extra_h64": extra_h64,
                    "clip32": clip32,
                    "phys32": phys32,
                    "asset_type": asset_type,
                    "asset_type_name": ASSET_TYPE_NAMES.get(asset_type, f"TYPE_{asset_type}"),
                    "lod_dist": lod_dist,
                    "hd_tex_dist": hd_tex_dist,
                    "special_attr": special_attr,
                    "flags": flags,
                    "bb_min": bb_min,
                    "bb_max": bb_max,
                    "bs_centre": bs_centre,
                    "bs_radius": bs_radius,
                    "guid": guid,
                })

    return {
        "name32": ytyp_name32,
        "virt_size": len(virt),
        "archetypes": archetypes,
    }


def parse_ymap_0drp(virt: bytes) -> Optional[Dict[str, Any]]:
    """Parse CMapData (0xD3593FA6) entity placements from a 0DRP virtual segment."""
    hdr = parse_0drp_header(virt)
    if not hdr or hdr["root_hash"] != HASH_CMAPDATA:
        return None
    roff = hdr["root_off"]
    bmap = hdr["bmap"]
    if roff + 0xE0 > len(virt):
        return None

    ymap_name32 = struct.unpack_from("<I", virt, roff + 0x08)[0]
    ymap_h64 = struct.unpack_from("<Q", virt, roff + 0x10)[0]
    parent32 = struct.unpack_from("<I", virt, roff + 0x68)[0]
    map_flags, content_flags = struct.unpack_from("<II", virt, roff + 0x80)
    stream_min = struct.unpack_from("<3f", virt, roff + 0x90)
    stream_max = struct.unpack_from("<3f", virt, roff + 0xA0)
    ent_min = struct.unpack_from("<3f", virt, roff + 0xB0)
    ent_max = struct.unpack_from("<3f", virt, roff + 0xC0)

    e_ref, e_cnt, _e_cap = struct.unpack_from("<QHH", virt, roff + 0xD0)
    entities: List[Dict[str, Any]] = []

    if e_cnt > 0 and e_ref != 0:
        arr_off, arr_sh = _resolve_ref(e_ref, bmap)
        if arr_off >= 0:
            is_ptr = False
            esz = 0
            elem_sh = arr_sh
            if arr_sh == 0x00000007:
                is_ptr = True
                esz = 8
            elif arr_sh != 0 and arr_sh in hdr["struct_sizes"]:
                is_ptr = False
                esz = hdr["struct_sizes"][arr_sh]
            else:
                # Inspect root schema member at +0xD0
                rmems = hdr["struct_members"].get(HASH_CMAPDATA, [])
                emem = next((m for m in rmems if m[1] == 0xD0), None)
                if emem is not None and emem[3] < len(rmems):
                    elem = rmems[emem[3]]
                    if elem[2] == 0x07:
                        is_ptr = True
                        esz = 8
                    else:
                        elem_sh = elem[4]
                        esz = hdr["struct_sizes"].get(elem_sh, 0)

            if esz > 0:
                for i in range(e_cnt):
                    if is_ptr:
                        if arr_off + (i + 1) * 8 > len(virt):
                            break
                        eref = struct.unpack_from("<Q", virt, arr_off + i * 8)[0]
                        eoff, entsh = _resolve_ref(eref, bmap)
                        if eoff < 0:
                            continue
                        if entsh == 0:
                            entsh = HASH_CENTITYDEF
                    else:
                        eoff = arr_off + i * esz
                        entsh = elem_sh

                    if eoff + 0x80 > len(virt):
                        continue
                    guid = struct.unpack_from("<Q", virt, eoff + 0x08)[0]
                    rot = struct.unpack_from("<4f", virt, eoff + 0x10)
                    arch_h64 = struct.unpack_from("<Q", virt, eoff + 0x20)[0]
                    pos = struct.unpack_from("<3f", virt, eoff + 0x38)
                    arch_name32, flags = struct.unpack_from("<II", virt, eoff + 0x44)
                    scale_xy, scale_z = struct.unpack_from("<ff", virt, eoff + 0x54)
                    parent_idx = struct.unpack_from("<h", virt, eoff + 0x5C)[0]
                    lod_dist, child_lod_dist, num_children = struct.unpack_from("<ffI", virt, eoff + 0x60)
                    tint_val = struct.unpack_from("<I", virt, eoff + 0x70)[0]
                    pri_lvl = virt[eoff + 0x7C]
                    lod_lvl = virt[eoff + 0x7E]
                    entities.append({
                        "struct_hash": entsh,
                        "struct_name": KNOWN_STRUCT_NAMES.get(entsh, f"0x{entsh:08X}"),
                        "guid": guid,
                        "arch_h64": arch_h64,
                        "arch_name32": arch_name32,
                        "pos": pos,
                        "rot": rot,
                        "scale_xy": scale_xy,
                        "scale_z": scale_z,
                        "parent_index": parent_idx,
                        "lod_dist": lod_dist,
                        "child_lod_dist": child_lod_dist,
                        "num_children": num_children,
                        "flags": flags,
                        "tint_value": tint_val,
                        "priority_level": pri_lvl,
                        "lod_level": lod_lvl,
                    })

    return {
        "name32": ymap_name32,
        "h64": ymap_h64,
        "parent32": parent32,
        "flags": map_flags,
        "content_flags": content_flags,
        "streaming_extents": (stream_min, stream_max),
        "entities_extents": (ent_min, ent_max),
        "virt_size": len(virt),
        "entities": entities,
    }


# ---------------------------------------------------------------------------
# rmcDrawable (.ydr) Shader & Texture Reference Parser
# ---------------------------------------------------------------------------

def parse_ydr_virt(virt: bytes) -> Optional[Dict[str, Any]]:
    """
    Parse an rmcDrawable (.ydr) virtual segment:
      - name (*.#dr), stem, AABB (bb_min, bb_max), bounding sphere
      - grmShaderGroup (+0x10) -> grmShader[count] -> grcTextureReference -> grcTextureName (+0x08 atHash64, +0x18 atStringHash)
    """
    if len(virt) < 0xB0:
        return None
    vt, pmap, sg_ptr = struct.unpack_from("<QQQ", virt, 0x00)
    name_ptr = struct.unpack_from("<Q", virt, 0xA8)[0]
    if vt != 0 or (pmap >> 28) != 5 or (sg_ptr >> 28) != 5 or (name_ptr >> 28) != 5:
        return None
    no = name_ptr & 0x0FFFFFFF
    if no >= len(virt) - 4:
        return None
    end = virt.find(b"\x00", no, min(len(virt), no + 128))
    if end <= no:
        return None
    nm = virt[no:end]
    if not nm.endswith(b".#dr") or not all(32 <= b < 127 for b in nm):
        return None
    name = nm.decode("ascii")
    stem = name[:-4]
    bs = struct.unpack_from("<4f", virt, 0x20)
    bb_min = struct.unpack_from("<3f", virt, 0x30)
    bb_max = struct.unpack_from("<3f", virt, 0x40)

    sg = sg_ptr & 0x0FFFFFFF
    shader_count = 0
    tex_refs: List[Dict[str, Any]] = []
    seen: set = set()
    if sg + 0x20 <= len(virt):
        sh_arr_ptr, sh_cnt, _sh_cap = struct.unpack_from("<QHH", virt, sg + 0x10)
        if (sh_arr_ptr >> 28) == 5 and 0 < sh_cnt <= 256:
            shader_count = sh_cnt
            sh_arr = sh_arr_ptr & 0x0FFFFFFF
            for si in range(sh_cnt):
                if sh_arr + (si + 1) * 8 > len(virt):
                    break
                sp = struct.unpack_from("<Q", virt, sh_arr + si * 8)[0]
                if (sp >> 28) != 5:
                    continue
                so = sp & 0x0FFFFFFF
                if so + 0x40 > len(virt):
                    continue
                sh_hash = struct.unpack_from("<I", virt, so)[0]
                tref_arr_ptr = struct.unpack_from("<Q", virt, so + 0x10)[0]
                if (tref_arr_ptr >> 28) != 5:
                    continue
                ta = tref_arr_ptr & 0x0FFFFFFF
                for slot in range(24):
                    if ta + (slot + 1) * 8 > len(virt):
                        break
                    tp = struct.unpack_from("<Q", virt, ta + slot * 8)[0]
                    if tp == 0:
                        continue
                    if (tp >> 28) != 5:
                        break
                    to = tp & 0x0FFFFFFF
                    if to + 0x40 > len(virt):
                        break
                    np_ptr = struct.unpack_from("<Q", virt, to + 0x30)[0]
                    if (np_ptr >> 28) != 5:
                        break
                    npo = np_ptr & 0x0FFFFFFF
                    if npo + 0x20 > len(virt):
                        break
                    t_h64, t_ns, t_h32 = struct.unpack_from("<QQI", virt, npo + 0x08)
                    if t_h64 > 0x100000000 and t_ns <= 0x20:
                        key = (t_h64, t_h32)
                        if key not in seen:
                            seen.add(key)
                            tex_refs.append({
                                "hash64": t_h64,
                                "hash32": t_h32,
                                "namespace": t_ns,
                                "shader_index": si,
                                "shader_hash": sh_hash,
                            })

    return {
        "name": name,
        "stem": stem,
        "hash32": joaat_lower(stem),
        "hash64": at_hash64(stem),
        "bs_centre": bs[:3],
        "bs_radius": bs[3],
        "bb_min": bb_min,
        "bb_max": bb_max,
        "shader_count": shader_count,
        "tex_refs": tex_refs,
    }


# ---------------------------------------------------------------------------
# RPF9 Resource Scanner (Full or Sampled Regions)
# ---------------------------------------------------------------------------

def iter_rpf_regions(rpf_path: str, sample_regions: int = 0, region_kb: int = 512):
    """Yield (base_offset, bytes_chunk) covering either the whole RPF or N evenly spaced regions."""
    sz = os.path.getsize(rpf_path)
    with open(rpf_path, "rb") as f:
        if sample_regions <= 0:
            chunk_sz = 32 * 1024 * 1024
            off = 0
            while off < sz:
                f.seek(off)
                buf = f.read(min(chunk_sz, sz - off))
                if not buf:
                    break
                yield off, buf
                off += len(buf)
        else:
            step_kb = region_kb * 1024
            for r in range(sample_regions):
                base = int(sz * (r / max(1, sample_regions))) & ~0xFFF
                f.seek(base)
                buf = f.read(min(step_kb, sz - base))
                if buf:
                    yield base, buf


def scan_rpf_world(
    rpf_path: str,
    want_ytyp: bool = True,
    want_ymap: bool = True,
    want_ydr: bool = True,
    sample_regions: int = 0,
    region_kb: int = 512,
    max_items: int = 0,
) -> Dict[str, List[Dict[str, Any]]]:
    """Scan an RPF9 archive for CMapTypes (.ytyp), CMapData (.ymap), and rmcDrawable (.ydr)."""
    ytyps: List[Dict[str, Any]] = []
    ymaps: List[Dict[str, Any]] = []
    ydrs: List[Dict[str, Any]] = []
    seen_offs: set = set()

    with open(rpf_path, "rb") as fh_full:
        for base, buf in iter_rpf_regions(rpf_path, sample_regions=sample_regions, region_kb=region_kb):
            blen = len(buf)
            for rel in range(0, blen - 32, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                off = base + rel
                if off in seen_offs:
                    continue
                try:
                    virt = zlib.decompressobj().decompress(buf[rel + 16 : min(blen, rel + 16 + 131072)])
                except Exception:
                    continue

                if len(virt) >= 0x50 and virt[0x10:0x14] == b"0DRP" and (want_ytyp or want_ymap):
                    # Fast root check when block dir fits in chunk 0; otherwise reassemble full 0DRP first
                    root_id = struct.unpack_from("<Q", virt, 0x20)[0]
                    ip = struct.unpack_from("<Q", virt, 0x38)[0]
                    ni = struct.unpack_from("<H", virt, 0x4C)[0]
                    rh = 0
                    full: Optional[bytes] = None
                    if (ip >> 28) == 5:
                        ioff = ip & 0x0FFFFFFF
                        rbid = root_id & 0xFFFFF
                        if 1 <= rbid <= ni:
                            if ioff + rbid * 16 <= len(virt):
                                rh = struct.unpack_from("<I", virt, ioff + (rbid - 1) * 16)[0]
                            else:
                                full = read_0drp_virtual(fh_full, off)
                                if full and ioff + rbid * 16 <= len(full):
                                    rh = struct.unpack_from("<I", full, ioff + (rbid - 1) * 16)[0]
                    if rh == HASH_CMAPTYPES and want_ytyp:
                        if full is None:
                            full = read_0drp_virtual(fh_full, off)
                        if full:
                            yt = parse_ytyp_0drp(full)
                            if yt:
                                yt["offset"] = off
                                ytyps.append(yt)
                                seen_offs.add(off)
                    elif rh == HASH_CMAPDATA and want_ymap:
                        if full is None:
                            full = read_0drp_virtual(fh_full, off)
                        if full:
                            ym = parse_ymap_0drp(full)
                            if ym:
                                ym["offset"] = off
                                ymaps.append(ym)
                                seen_offs.add(off)
                elif want_ydr and len(virt) >= 0xB0:
                    yr = parse_ydr_virt(virt)
                    if yr:
                        yr["offset"] = off
                        ydrs.append(yr)
                        seen_offs.add(off)

                if max_items > 0 and (len(ytyps) + len(ymaps) + len(ydrs)) >= max_items:
                    return {"ytyps": ytyps, "ymaps": ymaps, "ydrs": ydrs}

    return {"ytyps": ytyps, "ymaps": ymaps, "ydrs": ydrs}


# ---------------------------------------------------------------------------
# Optional Hash Cache Loader (for resolving 32-bit/64-bit names)
# ---------------------------------------------------------------------------

def default_name_cache_path() -> str:
    """hash_resolver's cache location (single source of truth; imported lazily)."""
    import hash_resolver  # noqa: E402  (sibling tool; heavy imports, so only when needed)
    return hash_resolver.default_cache_path()


def load_name_cache(cache_path: Optional[str]) -> Tuple[Dict[int, str], Dict[int, str]]:
    """Load the hash_resolver name cache if present -> (h32_to_name, h64_to_name).

    cache_path=None uses hash_resolver.default_cache_path() (the file `hash_resolver.py harvest` writes).
    """
    cpath = cache_path or default_name_cache_path()
    h32_map: Dict[int, str] = {}
    h64_map: Dict[int, str] = {}
    if not os.path.isfile(cpath):
        return h32_map, h64_map
    with open(cpath, "r", encoding="utf-8") as f:
        payload = json.load(f)
    for s in payload.get("strings", []):
        h32_map.setdefault(joaat_lower(s), s)
        h64_map.setdefault(at_hash64(s), s)
    return h32_map, h64_map


# ---------------------------------------------------------------------------
# CLI Subcommands
# ---------------------------------------------------------------------------

def cmd_ttdb_index(args: argparse.Namespace) -> int:
    h64_map, summaries = build_ttdb_memory_index(args.game_dir)
    tot_disk = sum(s["disk_bytes"] for s in summaries)
    tot_uncomp = sum(s["uncomp_bytes"] for s in summaries)
    tot_tex = sum(s["textures"] for s in summaries)
    tot_chunks = sum(s["chunks"] for s in summaries)
    sorted_ok = sum(1 for s in summaries if s["hashes_sorted"])
    sharded = [s for s in summaries if s["shard"] is not None]
    sharded_ok = sum(1 for s in sharded if s["shard_mismatches"] == 0)

    print(f"=== GTA VI TTDB (.ttpf / RDS5+ETPF) Index ({args.game_dir}) ===")
    print(f"  .ttpf files      : {len(summaries)}")
    print(f"  Total disk size  : {tot_disk / (1024**3):.2f} GiB ({tot_disk:,} B)")
    print(f"  Total uncomp size: {tot_uncomp / (1024**3):.2f} GiB ({tot_uncomp:,} B)")
    print(f"  Total RDS5 chunks: {tot_chunks:,}")
    print(f"  Total textures   : {tot_tex:,} ({len(h64_map):,} unique atHash64)")
    print(f"  Sorted hash check: {sorted_ok} / {len(summaries)} strictly ascending")
    print(f"  Shard mask check : {sharded_ok} / {len(sharded)} exact (atHash64 & mask == shard_idx)")

    if args.list_files:
        print("\n  File                                                         Textures   Chunks    Disk MB   E/tex")
        for s in summaries:
            print(
                f"  {s['file']:<60s} {s['textures']:8,d} {s['chunks']:8,d} "
                f"{s['disk_bytes']/(1024**2):9.2f} {s['extra_per_tex']:6.1f}"
            )

    if args.out:
        out_payload = {
            "game_dir": args.game_dir,
            "file_count": len(summaries),
            "total_textures": tot_tex,
            "unique_hashes": len(h64_map),
            "sorted_ok": sorted_ok,
            "sharded_ok": sharded_ok,
            "sharded_total": len(sharded),
            "files": summaries,
        }
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as wf:
            json.dump(out_payload, wf, indent=2)
        print(f"\n  Wrote index summary -> {args.out}")
    return 0


def cmd_ttdb_lookup(args: argparse.Namespace) -> int:
    paths = find_ttpf_files(args.game_dir)
    h32_to_name: Dict[int, str] = {}
    if args.cache:
        h32_to_name, _ = load_name_cache(args.cache)

    results = []
    for q in args.queries:
        label = q
        target_h64: Optional[int] = None
        if q.lower().startswith("0x"):
            val = int(q, 16)
            if val <= 0xFFFFFFFF:
                resolved = h32_to_name.get(val)
                if resolved:
                    target_h64 = at_hash64(resolved)
                    label = f"{q} ({resolved} -> 0x{target_h64:016X})"
                else:
                    print(f"[MISS] {q}: 32-bit hash not in --cache; pass a plaintext name or 64-bit atHash64")
                    continue
            else:
                target_h64 = val
        else:
            target_h64 = at_hash64(q)
            label = f"{q!r} (atHash64=0x{target_h64:016X}, atStringHash=0x{joaat_lower(q):08X})"

        hits = []
        for p in paths:
            hit = lookup_hash_in_ttpf(p, target_h64, args.game_dir)
            if hit:
                hits.append(hit)

        if not hits:
            print(f"[MISS] {label}")
            continue

        for hit in hits:
            results.append({"query": q, "match": hit})
            print(f"[HIT]  {label}")
            print(
                f"  File    : {hit['file']}[{hit['index']}]  "
                f"{hit['width']}x{hit['height']}x{hit['depth']}  mips={hit['mips']} (stream={hit['stream_mips']})  "
                f"{hit['dxgi_name']}  {hit['dim_name']}  {hit['swizzle']} (tile_mode={hit['tile_mode']})"
            )
            print(
                f"  Stream  : page=0x{hit['page_offset']:06X} (+{hit['page_span']}p = {hit['page_span']*4096:,} B)  "
                f"d2_pack=0x{hit['d2_mip_pack']:03X}(c0={hit['d2_c0_pages']}p,c1={hit['d2_c1_code']},lg={hit['d2_large_flag']})  "
                f"d3=0x{hit['d3']:08X}(pad={hit['d3_align_pad_pages']}p)  h2=0x{hit['secondary_hash64']:016X}"
            )
            for c in hit["chunks"]:
                print(
                    f"    Chunk[{c['chunk_index']:5d}]: file=0x{c['file_offset']:09X}  comp={c['comp_size']:7,d}B (pad={c['trailing_pad']:3d})  "
                    f"pages=0x{c['uncomp_page']:06X}..+{c['uncomp_pages']:4d}p ({c['uncomp_bytes']:9,d}B)  codec={c['codec_name']}"
                )

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as wf:
            json.dump(results, wf, indent=2)
    return 0


def cmd_ytyp_scan(args: argparse.Namespace) -> int:
    if args.offset is not None:
        off = int(args.offset, 0)
        with open(args.rpf, "rb") as f:
            virt = read_0drp_virtual(f, off)
        if not virt:
            print(f"No valid 0DRP at 0x{off:X}")
            return 1
        yt = parse_ytyp_0drp(virt)
        if not yt:
            print(f"0DRP at 0x{off:X} is not CMapTypes")
            return 1
        yt["offset"] = off
        ytyps = [yt]
    else:
        res = scan_rpf_world(
            args.rpf,
            want_ytyp=True,
            want_ymap=False,
            want_ydr=False,
            sample_regions=args.sample_regions,
            region_kb=args.region_kb,
            max_items=args.max_files,
        )
        ytyps = res["ytyps"]

    tot_arch = sum(len(y["archetypes"]) for y in ytyps)
    stype_cnt = Counter(a["struct_name"] for y in ytyps for a in y["archetypes"])
    atype_cnt = Counter(a["asset_type_name"] for y in ytyps for a in y["archetypes"])

    print(f"=== CMapTypes (.ytyp) Scan: {args.rpf} ===")
    print(f"  YTYPs found     : {len(ytyps):,}")
    print(f"  Total archetypes: {tot_arch:,}")
    print(f"  Struct types    : {dict(stype_cnt.most_common())}")
    print(f"  Asset types     : {dict(atype_cnt.most_common())}")

    shown = 0
    for y in ytyps:
        if shown >= args.limit:
            break
        print(f"\n  YTYP @ 0x{y['offset']:09X}  name32=0x{y['name32']:08X}  virt={y['virt_size']:,}B  archetypes={len(y['archetypes'])}")
        for a in y["archetypes"][: max(1, args.limit - shown)]:
            print(
                f"    [{a['struct_name']}] name32=0x{a['name32']:08X} asset64=0x{a['asset_h64']:016X} "
                f"txd64=0x{a['txd_h64']:016X} {a['asset_type_name']} lod={a['lod_dist']:.1f} "
                f"bb=({a['bb_min'][0]:.2f},{a['bb_min'][1]:.2f},{a['bb_min'][2]:.2f})..({a['bb_max'][0]:.2f},{a['bb_max'][1]:.2f},{a['bb_max'][2]:.2f})"
            )
            shown += 1
            if shown >= args.limit:
                break
    return 0


def cmd_ymap_scan(args: argparse.Namespace) -> int:
    if args.offset is not None:
        off = int(args.offset, 0)
        with open(args.rpf, "rb") as f:
            virt = read_0drp_virtual(f, off)
        if not virt:
            print(f"No valid 0DRP at 0x{off:X}")
            return 1
        ym = parse_ymap_0drp(virt)
        if not ym:
            print(f"0DRP at 0x{off:X} is not CMapData")
            return 1
        ym["offset"] = off
        ymaps = [ym]
    else:
        res = scan_rpf_world(
            args.rpf,
            want_ytyp=False,
            want_ymap=True,
            want_ydr=False,
            sample_regions=args.sample_regions,
            region_kb=args.region_kb,
            max_items=args.max_files,
        )
        ymaps = res["ymaps"]

    tot_ent = sum(len(y["entities"]) for y in ymaps)
    stype_cnt = Counter(e["struct_name"] for y in ymaps for e in y["entities"])

    print(f"=== CMapData (.ymap) Scan: {args.rpf} ===")
    print(f"  YMAPs found   : {len(ymaps):,}")
    print(f"  Total entities: {tot_ent:,}")
    print(f"  Struct types  : {dict(stype_cnt.most_common())}")

    shown = 0
    for y in ymaps:
        if shown >= args.limit:
            break
        if not y["entities"] and len(ymaps) > 1:
            continue
        smin, smax = y["streaming_extents"]
        print(
            f"\n  YMAP @ 0x{y['offset']:09X}  name32=0x{y['name32']:08X}  h64=0x{y['h64']:016X}  "
            f"entities={len(y['entities'])}  stream=({smin[0]:.0f},{smin[1]:.0f})..({smax[0]:.0f},{smax[1]:.0f})"
        )
        for e in y["entities"][: max(1, args.limit - shown)]:
            print(
                f"    [{e['struct_name']}] arch32=0x{e['arch_name32']:08X} arch64=0x{e['arch_h64']:016X} "
                f"pos=({e['pos'][0]:.2f},{e['pos'][1]:.2f},{e['pos'][2]:.2f}) "
                f"scale=({e['scale_xy']:.2f},{e['scale_z']:.2f}) lod={e['lod_dist']:.1f} flags=0x{e['flags']:08X}"
            )
            shown += 1
            if shown >= args.limit:
                break
    return 0


def cmd_trace(args: argparse.Namespace) -> int:
    print(f"Indexing TTDB (.ttpf) files in {args.game_dir}...")
    h64_map, summaries = build_ttdb_memory_index(args.game_dir)
    print(f"  Indexed {len(h64_map):,} unique textures across {len(summaries)} .ttpf files.")

    print(f"Scanning {args.rpf} (sample_regions={args.sample_regions or 'ALL'})...")
    res = scan_rpf_world(
        args.rpf,
        want_ytyp=True,
        want_ymap=True,
        want_ydr=True,
        sample_regions=args.sample_regions,
        region_kb=args.region_kb,
    )
    ytyps, ymaps, ydrs_list = res["ytyps"], res["ymaps"], res["ydrs"]

    arch_by_32: Dict[int, Tuple[int, Dict[str, Any]]] = {}
    arch_by_64: Dict[int, Tuple[int, Dict[str, Any]]] = {}
    for yt in ytyps:
        for a in yt["archetypes"]:
            arch_by_32[a["name32"]] = (yt["offset"], a)
            if a["asset_h64"]:
                arch_by_64[a["asset_h64"]] = (yt["offset"], a)

    ydr_by_32: Dict[int, Dict[str, Any]] = {}
    ydr_by_64: Dict[int, Dict[str, Any]] = {}
    for yr in ydrs_list:
        ydr_by_32[yr["hash32"]] = yr
        ydr_by_64[yr["hash64"]] = yr

    tot_arch = sum(len(y["archetypes"]) for y in ytyps)
    tot_ent = sum(len(y["entities"]) for y in ymaps)

    ent_hit_ytyp32 = 0
    ent_hit_ytyp64 = 0
    ent_hit_ydr = 0
    for ym in ymaps:
        for e in ym["entities"]:
            if e["arch_name32"] in arch_by_32:
                ent_hit_ytyp32 += 1
            if e["arch_h64"] in arch_by_64:
                ent_hit_ytyp64 += 1
            if e["arch_name32"] in ydr_by_32 or e["arch_h64"] in ydr_by_64:
                ent_hit_ydr += 1

    arch_hit_ydr = sum(
        1 for yt in ytyps for a in yt["archetypes"]
        if a["name32"] in ydr_by_32 or a["asset_h64"] in ydr_by_64
    )

    tot_trefs = sum(len(r["tex_refs"]) for r in ydrs_list)
    tref_hit_ttdb = sum(1 for r in ydrs_list for tr in r["tex_refs"] if tr["hash64"] in h64_map)
    ydr_with_tref = sum(1 for r in ydrs_list if r["tex_refs"])
    ydr_with_ttdb = sum(1 for r in ydrs_list if any(tr["hash64"] in h64_map for tr in r["tex_refs"]))

    print(f"\n=== End-to-End Cross-Link Summary ({os.path.basename(args.rpf)}) ===")
    print(f"  YTYPs ({len(ytyps):,})  : {tot_arch:,} archetypes")
    print(f"  YMAPs ({len(ymaps):,})  : {tot_ent:,} entity placements")
    print(f"  YDRs  ({len(ydrs_list):,})  : {ydr_with_tref:,} with shader tex refs ({ydr_with_ttdb:,} with TTDB hits)")
    if tot_ent:
        print(f"  YMAP entity -> YTYP archetype (32-bit) : {ent_hit_ytyp32:,} / {tot_ent:,} ({100*ent_hit_ytyp32/tot_ent:.1f}%)")
        print(f"  YMAP entity -> YTYP archetype (64-bit) : {ent_hit_ytyp64:,} / {tot_ent:,} ({100*ent_hit_ytyp64/tot_ent:.1f}%)")
        print(f"  YMAP entity -> YDR drawable            : {ent_hit_ydr:,} / {tot_ent:,} ({100*ent_hit_ydr/tot_ent:.1f}%)")
    if tot_arch:
        print(f"  YTYP arch   -> YDR drawable            : {arch_hit_ydr:,} / {tot_arch:,} ({100*arch_hit_ydr/tot_arch:.1f}%)")
    if tot_trefs:
        print(f"  YDR tex_ref -> TTDB .ttpf texture      : {tref_hit_ttdb:,} / {tot_trefs:,} ({100*tref_hit_ttdb/tot_trefs:.1f}%)")

    # Trace concrete end-to-end chains
    filter_str = args.name.lower() if args.name else None
    chains: List[Dict[str, Any]] = []
    seen_stems: set = set()
    for ym in ymaps:
        for e in ym["entities"]:
            yr = ydr_by_32.get(e["arch_name32"]) or ydr_by_64.get(e["arch_h64"])
            if not yr:
                continue
            if filter_str and filter_str not in yr["name"].lower():
                continue
            if not filter_str and yr["stem"] in seen_stems:
                continue
            yt_pair = arch_by_32.get(e["arch_name32"]) or arch_by_64.get(e["arch_h64"])
            tt_hits = []
            for tr in yr["tex_refs"]:
                info = h64_map.get(tr["hash64"])
                if info:
                    tt_hits.append({
                        "hash64": f"0x{tr['hash64']:016X}",
                        "hash32": f"0x{tr['hash32']:08X}",
                        "file": info[0],
                        "index": info[1],
                        "width": info[2],
                        "height": info[3],
                        "mips": info[4],
                        "dxgi": DXGI_FORMATS.get(info[5], f"DXGI_{info[5]}"),
                        "page_offset": f"0x{info[6]:X}",
                        "page_span": info[7],
                    })
            if not tt_hits:
                continue
            seen_stems.add(yr["stem"])
            aabb_err = None
            ytyp_info = None
            if yt_pair:
                ytyp_off, a = yt_pair
                aabb_err = max(
                    max(abs(a["bb_min"][k] - yr["bb_min"][k]) for k in range(3)),
                    max(abs(a["bb_max"][k] - yr["bb_max"][k]) for k in range(3)),
                )
                ytyp_info = {
                    "offset": f"0x{ytyp_off:09X}",
                    "struct": a["struct_name"],
                    "name32": f"0x{a['name32']:08X}",
                    "asset64": f"0x{a['asset_h64']:016X}",
                    "txd64": f"0x{a['txd_h64']:016X}",
                    "bb_min": [round(x, 3) for x in a["bb_min"]],
                    "bb_max": [round(x, 3) for x in a["bb_max"]],
                    "aabb_match_err_m": round(aabb_err, 5),
                }
            chain = {
                "drawable": yr["name"],
                "ymap": {
                    "offset": f"0x{ym['offset']:09X}",
                    "name32": f"0x{ym['name32']:08X}",
                    "entity_struct": e["struct_name"],
                    "pos": [round(x, 3) for x in e["pos"]],
                    "lod_dist": round(e["lod_dist"], 2),
                },
                "ytyp": ytyp_info,
                "ydr": {
                    "offset": f"0x{yr['offset']:09X}",
                    "shaders": yr["shader_count"],
                    "tex_refs": len(yr["tex_refs"]),
                    "ttdb_hits": len(tt_hits),
                    "bb_min": [round(x, 3) for x in yr["bb_min"]],
                    "bb_max": [round(x, 3) for x in yr["bb_max"]],
                },
                "textures": tt_hits[: args.max_textures],
            }
            chains.append(chain)
            if len(chains) >= args.limit:
                break
        if len(chains) >= args.limit:
            break

    print(f"\n=== Traced End-to-End Entity Chains ({len(chains)}) ===")
    for idx, ch in enumerate(chains, 1):
        print(f"\n[{idx}] {ch['drawable']}")
        print(
            f"  YMAP @ {ch['ymap']['offset']} (name32={ch['ymap']['name32']}) -> "
            f"[{ch['ymap']['entity_struct']}] pos={tuple(ch['ymap']['pos'])} lod={ch['ymap']['lod_dist']}"
        )
        if ch["ytyp"]:
            yt = ch["ytyp"]
            print(
                f"  YTYP @ {yt['offset']} [{yt['struct']}] name32={yt['name32']} asset64={yt['asset64']} "
                f"txd64={yt['txd64']} aabb_err={yt['aabb_match_err_m']}m"
            )
        yd = ch["ydr"]
        print(
            f"  YDR  @ {yd['offset']} shaders={yd['shaders']} tex_refs={yd['tex_refs']} "
            f"ttdb_hits={yd['ttdb_hits']} bb={tuple(yd['bb_min'])}..{tuple(yd['bb_max'])}"
        )
        for tx in ch["textures"]:
            print(
                f"    TTPF: {tx['file']}[{tx['index']}] {tx['width']}x{tx['height']} m={tx['mips']} "
                f"{tx['dxgi']} page={tx['page_offset']} (+{tx['page_span']}p) h64={tx['hash64']}"
            )

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as wf:
            json.dump({
                "rpf": args.rpf,
                "stats": {
                    "ytyps": len(ytyps),
                    "archetypes": tot_arch,
                    "ymaps": len(ymaps),
                    "entities": tot_ent,
                    "ydrs": len(ydrs_list),
                    "ent_hit_ytyp32": ent_hit_ytyp32,
                    "ent_hit_ytyp64": ent_hit_ytyp64,
                    "ent_hit_ydr": ent_hit_ydr,
                    "arch_hit_ydr": arch_hit_ydr,
                    "tref_total": tot_trefs,
                    "tref_hit_ttdb": tref_hit_ttdb,
                },
                "chains": chains,
            }, wf, indent=2)
        print(f"\n  Wrote trace report -> {args.json}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Verify every quantitative claim in docs/world_asset_pipeline.md against --game-dir."""
    gd = args.game_dir
    paths = find_ttpf_files(gd)
    n_data = sum(1 for p in paths if os.path.relpath(p, gd).lower().startswith("data" + os.sep))
    n_pack = sum(1 for p in paths if os.path.relpath(p, gd).lower().startswith("pack" + os.sep))

    file_checks: List[Dict[str, Any]] = []
    for p in paths:
        res = verify_ttpf_file(p, gd)
        if res:
            file_checks.append(res)

    h64_map, _ = build_ttdb_memory_index(gd)
    tot_disk = sum(s["disk_bytes"] for s in file_checks)
    tot_uncomp = sum(s["uncomp_bytes"] for s in file_checks)
    tot_chunks = sum(s["chunks"] for s in file_checks)
    tot_tex = sum(s["textures"] for s in file_checks)
    sorted_ok = sum(1 for s in file_checks if s["hashes_sorted"])
    pages_ok = sum(1 for s in file_checks if s["pages_strict"])
    sharded = [s for s in file_checks if s["shard"] is not None]
    sharded_ok = sum(1 for s in sharded if s["shard_mismatches"] == 0)
    align16_ok = sum(1 for s in file_checks if s["extra_align16"])
    zpad_ok = sum(1 for s in file_checks if s["zero_padded_to_chunk0"])
    c0_256_ok = sum(1 for s in file_checks if s["chunk0_align256"])
    c0_rel4k_ok = sum(1 for s in file_checks if s["chunk0_rel_align4k"])
    unaligned_starts = sum(s["unaligned_starts"] for s in file_checks)
    dim2d_gt1_tot = sum(s["dim2d_gt1_total"] for s in file_checks)
    dim2d_gt1_ok = sum(s["dim2d_gt1_exact"] for s in file_checks)
    dim2d_m1_tot = sum(s["dim2d_m1_total"] for s in file_checks)
    dim2d_m1_ok = sum(s["dim2d_m1_single"] for s in file_checks)

    print(f"=== World Asset Pipeline Verification ({gd}) ===")
    print(f"  TTDB files          : {len(file_checks)} ({n_data} in data\\ttdb, {n_pack} in pack\\*\\data\\ttdb)")
    print(f"  Disk / Uncomp size  : {tot_disk / (1024**3):.2f} GiB / {tot_uncomp / (1024**3):.2f} GiB")
    print(f"  RDS5 chunks         : {tot_chunks:,}")
    print(f"  Textures (unique)   : {tot_tex:,} ({len(h64_map):,} unique atHash64)")
    print(f"  hashes_sorted asc   : {sorted_ok} / {len(file_checks)}")
    print(f"  page_offset asc     : {pages_ok} / {len(file_checks)}")
    print(f"  Shard mask exact    : {sharded_ok} / {len(sharded)}")
    print(f"  extra_blob % 16==0  : {align16_ok} / {len(file_checks)}")
    print(f"  Zero-pad to chunk 0 : {zpad_ok} / {len(file_checks)} (chunk0 % 0x100==0: {c0_256_ok}/{len(file_checks)}, rel 4KB: {c0_rel4k_ok}/{len(file_checks)})")
    print(f"  Chunk start aligned : {tot_tex - unaligned_starts:,} / {tot_tex:,} (unaligned={unaligned_starts})")
    print(f"  2D mips>1 chunks-1==sm: {dim2d_gt1_ok:,} / {dim2d_gt1_tot:,}")
    print(f"  2D mips==1 1-chunk  : {dim2d_m1_ok:,} / {dim2d_m1_tot:,}")

    # Spot-check E/N on specific files
    spot_files = {
        os.path.join("data", "ttdb", "ui", "platform.ttpf"),
        os.path.join("data", "ttdb", "graphics", "ttdb_graphics.ttpf"),
        os.path.join("data", "ttdb", "maps", "ttdb_maps_0_7.ttpf"),
        os.path.join("data", "ttdb", "peds", "decorations_0_3.ttpf"),
    }
    spot_en = {}
    for s in file_checks:
        if s["file"] in spot_files:
            spot_en[s["file"]] = {"N": s["textures"], "E": s["extra_bytes"], "E_per_tex": s["extra_per_tex"]}
            print(f"  E/N spot-check      : {s['file']} -> N={s['textures']:,}, E={s['extra_bytes']:,}, E/N={s['extra_per_tex']:.2f} B")

    # Spot-check ttdb_graphics.ttpf[78]
    gfx_path = os.path.join(gd, "data", "ttdb", "graphics", "ttdb_graphics.ttpf")
    gfx78_info = None
    if os.path.isfile(gfx_path):
        with open(gfx_path, "rb") as f:
            rds = read_rds5_header(f)
            chunks = read_rds5_chunks(f, rds["chunk_count"])
            f.seek(rds["etpf_offset"] + 16 + 78 * 16)
            d0, d1, d2, d3 = struct.unpack("<IIII", f.read(16))
            _, _, nd2, _ = struct.unpack("<IIII", f.read(16))
        desc78 = decode_etpf_desc(d0, d1, d2, d3, nd2 & 0x1FFFFF)
        ch78 = lookup_chunks_for_range(chunks, desc78["page_offset"], desc78["page_span"])
        gfx78_info = {
            "dims": f"{desc78['width']}x{desc78['height']}x{desc78['depth']}",
            "dxgi": desc78["dxgi_name"],
            "dim_type": desc78["dim_type"],
            "dim_name": desc78["dim_name"],
            "tile_mode": desc78["tile_mode"],
            "page_span": desc78["page_span"],
            "chunk_count": len(ch78),
            "chunk_pages": sorted({c["uncomp_pages"] for c in ch78}),
        }
        print(
            f"  ttdb_graphics[78]   : {gfx78_info['dims']} {gfx78_info['dxgi']} {gfx78_info['dim_name']} "
            f"(dim_type={gfx78_info['dim_type']}, tm={gfx78_info['tile_mode']}) -> "
            f"{gfx78_info['chunk_count']} chunks of {gfx78_info['chunk_pages']}p = {gfx78_info['page_span']}p"
        )

    # Concrete YDR -> TTPF bridge hex check (levels.rpf @ 0x01C5F17000)
    levels_rpf = os.path.join(gd, LEVELS_REL)
    bridge_info = None
    if os.path.isfile(levels_rpf):
        with open(levels_rpf, "rb") as f:
            f.seek(0x01C5F17000)
            if f.read(16) == b"\x00" * 16:
                virt = zlib.decompressobj().decompress(f.read(131072))
                bridge_info = inspect_ydr_bridge(virt)
        if bridge_info and bridge_info["first_ref"]:
            fr = bridge_info["first_ref"]
            tt_hit = h64_map.get(fr["hash64"])
            print(
                f"  YDR bridge check    : {bridge_info['name']} sg=0x{bridge_info['sg_ptr']:X} "
                f"sh_arr=0x{bridge_info['sh_arr_ptr']:X}({bridge_info['shader_count']},{bridge_info['shader_capacity']}) "
                f"sh0=0x{bridge_info['sh0_ptr']:X}(0x{bridge_info['sh0_hash']:08X}) "
                f"tref=0x{fr['tref_ptr']:X}(flags=0x{fr['flags']:08X}) "
                f"tname=0x{fr['tname_ptr']:X}(str=0x{fr['str_ptr']:X}, h64=0x{fr['hash64']:016X}, ns={fr['namespace']}, h32=0x{fr['hash32']:08X})"
            )
            if tt_hit:
                print(f"    -> TTDB hit       : {tt_hit[0]}[{tt_hit[1]}]")

    # data.rpf 0DRP check
    data_rpf = os.path.join(gd, "data.rpf")
    data_0drp = None
    if os.path.isfile(data_rpf):
        data_0drp = count_0drp_in_rpf(data_rpf)
        print(
            f"  data.rpf 0DRP       : {data_0drp['total_0drp']:,} total "
            f"(CMapTypes={data_0drp['cmaptypes']}, CMapData={data_0drp['cmapdata']})"
        )

    # shared_minigame000.rpf full scan: struct sizes, AABB match, fallback misses, hit rates
    mg_rpf = os.path.join(gd, MINIGAME_REL)
    mg_report = None
    if os.path.isfile(mg_rpf):
        mg_res = scan_rpf_world(mg_rpf, want_ytyp=True, want_ymap=True, want_ydr=True)
        struct_sizes: Dict[str, int] = {}
        with open(mg_rpf, "rb") as fh:
            for yt in mg_res["ytyps"][:5]:
                v = read_0drp_virtual(fh, yt["offset"])
                h = parse_0drp_header(v) if v else None
                if h:
                    for k, sz in h["struct_sizes"].items():
                        if k in KNOWN_STRUCT_NAMES:
                            struct_sizes[KNOWN_STRUCT_NAMES[k]] = sz
            for ym in mg_res["ymaps"][:30]:
                v = read_0drp_virtual(fh, ym["offset"])
                h = parse_0drp_header(v) if v else None
                if h:
                    for k, sz in h["struct_sizes"].items():
                        if k in KNOWN_STRUCT_NAMES:
                            struct_sizes[KNOWN_STRUCT_NAMES[k]] = sz

        arch_by_32 = {a["name32"]: a for yt in mg_res["ytyps"] for a in yt["archetypes"]}
        arch_by_64 = {a["asset_h64"]: a for yt in mg_res["ytyps"] for a in yt["archetypes"] if a["asset_h64"]}
        ydr_by_32 = {yr["hash32"]: yr for yr in mg_res["ydrs"]}
        ydr_by_64 = {yr["hash64"]: yr for yr in mg_res["ydrs"]}

        tot_arch = sum(len(y["archetypes"]) for y in mg_res["ytyps"])
        tot_ent = sum(len(y["entities"]) for y in mg_res["ymaps"])
        ent_hit_32 = sum(1 for ym in mg_res["ymaps"] for e in ym["entities"] if e["arch_name32"] in arch_by_32)
        ent_hit_64 = sum(1 for ym in mg_res["ymaps"] for e in ym["entities"] if e["arch_h64"] in arch_by_64)
        arch_hit_ydr = sum(
            1 for yt in mg_res["ytyps"] for a in yt["archetypes"]
            if a["name32"] in ydr_by_32 or a["asset_h64"] in ydr_by_64
        )
        tot_trefs = sum(len(r["tex_refs"]) for r in mg_res["ydrs"])
        tref_hit = sum(1 for r in mg_res["ydrs"] for tr in r["tex_refs"] if tr["hash64"] in h64_map)

        aabb_errs = []
        for yr in mg_res["ydrs"]:
            a = arch_by_32.get(yr["hash32"])
            if a:
                err = max(
                    max(abs(a["bb_min"][k] - yr["bb_min"][k]) for k in range(3)),
                    max(abs(a["bb_max"][k] - yr["bb_max"][k]) for k in range(3)),
                )
                aabb_errs.append(err)
        aabb_errs.sort()
        aabb_sub_05mm = sum(1 for e in aabb_errs if e < 0.0005)
        aabb_median = aabb_errs[len(aabb_errs) // 2] if aabb_errs else 0.0

        miss_cnt: Counter = Counter()
        for yr in mg_res["ydrs"]:
            for tr in yr["tex_refs"]:
                if tr["hash64"] not in h64_map:
                    miss_cnt[tr["hash64"]] += 1
        fallbacks = {
            nm: {"hash64": f"0x{at_hash64(nm):016X}", "misses": miss_cnt[at_hash64(nm)]}
            for nm in ("blank_ma", "blank_white", "blank_terrain_ma")
        }

        mg_report = {
            "ytyps": len(mg_res["ytyps"]),
            "archetypes": tot_arch,
            "ymaps": len(mg_res["ymaps"]),
            "entities": tot_ent,
            "ydrs": len(mg_res["ydrs"]),
            "ent_hit_ytyp32": ent_hit_32,
            "ent_hit_ytyp64": ent_hit_64,
            "arch_hit_ydr": arch_hit_ydr,
            "tref_total": tot_trefs,
            "tref_hit_ttdb": tref_hit,
            "struct_sizes": struct_sizes,
            "aabb_pairs": len(aabb_errs),
            "aabb_lt_0005m": aabb_sub_05mm,
            "aabb_median_m": round(aabb_median, 5),
            "fallbacks": fallbacks,
        }
        print(f"  shared_minigame000  : {len(mg_res['ytyps'])} YTYP ({tot_arch:,} arch), {len(mg_res['ymaps'])} YMAP ({tot_ent:,} ent), {len(mg_res['ydrs'])} YDR")
        print(f"    ymap->ytyp 32b/64b: {ent_hit_32:,}/{tot_ent:,} ({100*ent_hit_32/tot_ent:.1f}%) / {ent_hit_64:,}/{tot_ent:,} ({100*ent_hit_64/tot_ent:.1f}%)")
        print(f"    ytyp->ydr         : {arch_hit_ydr:,}/{tot_arch:,} ({100*arch_hit_ydr/tot_arch:.1f}%)")
        print(f"    ydr->ttpf         : {tref_hit:,}/{tot_trefs:,} ({100*tref_hit/tot_trefs:.1f}%)")
        print(f"    0DRP struct sizes : {struct_sizes}")
        print(f"    AABB <0.0005m     : {aabb_sub_05mm}/{len(aabb_errs)} ({100*aabb_sub_05mm/max(1, len(aabb_errs)):.1f}%, median={aabb_median:.5f}m)")
        print(f"    Fallback misses   : " + ", ".join(f"{k}={v['misses']} ({v['hash64']})" for k, v in fallbacks.items()))

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as wf:
            json.dump({
                "game_dir": gd,
                "ttdb": {
                    "files": len(file_checks),
                    "data_files": n_data,
                    "pack_files": n_pack,
                    "disk_bytes": tot_disk,
                    "uncomp_bytes": tot_uncomp,
                    "chunks": tot_chunks,
                    "textures": tot_tex,
                    "unique_hashes": len(h64_map),
                    "sorted_ok": sorted_ok,
                    "pages_strict_ok": pages_ok,
                    "sharded_ok": sharded_ok,
                    "sharded_total": len(sharded),
                    "extra_align16_ok": align16_ok,
                    "zero_padded_ok": zpad_ok,
                    "chunk0_align256_ok": c0_256_ok,
                    "chunk0_rel_align4k_ok": c0_rel4k_ok,
                    "unaligned_starts": unaligned_starts,
                    "dim2d_gt1_exact": dim2d_gt1_ok,
                    "dim2d_gt1_total": dim2d_gt1_tot,
                    "dim2d_m1_single": dim2d_m1_ok,
                    "dim2d_m1_total": dim2d_m1_tot,
                    "spot_en": spot_en,
                    "ttdb_graphics_78": gfx78_info,
                },
                "ydr_bridge": bridge_info,
                "data_rpf_0drp": data_0drp,
                "shared_minigame000": mg_report,
            }, wf, indent=2)
        print(f"\n  Wrote verification report -> {args.json}")
    return 0


def default_json_path(args: argparse.Namespace) -> str:
    """Bare-flag outputs under D:\\GTA6-work\\world_linker\\:

    ttdb-index --out   -> ttdb_index.json
    ttdb-lookup --json -> ttdb_lookup.json
    trace --json       -> <archive>_trace.json
    verify --json      -> world_verify.json
    """
    if args.cmd == "ttdb-index":
        name = "ttdb_index.json"
    elif args.cmd == "ttdb-lookup":
        name = "ttdb_lookup.json"
    elif args.cmd == "verify":
        name = "world_verify.json"
    else:
        name = f"{os.path.splitext(os.path.basename(args.rpf))[0]}_trace.json"
    return gta6_paths.default_out_dir(TOOL, name)


def resolve_paths(args: argparse.Namespace) -> None:
    """Fill path defaults after parsing: archive under --game-dir, bare --out/--json/--cache, read-only guard."""
    gd = args.game_dir
    if args.cmd in DEFAULT_RPF_REL:
        args.rpf = gta6_paths.resolve_archive(args.rpf, gd, DEFAULT_RPF_REL[args.cmd])
    if args.cmd == "ttdb-lookup" and args.cache == "":  # bare --cache
        args.cache = default_name_cache_path()
    attr = "out" if args.cmd == "ttdb-index" else "json"
    val = getattr(args, attr, None)
    if val is not None:
        if val == "":  # bare flag
            val = default_json_path(args)
            setattr(args, attr, val)
        gta6_paths.check_out_path(val, gd)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="GTA VI (RAGE 9) World Asset Cross-Linker (.ymap -> .ytyp -> .ydr -> .ttpf)"
    )
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def json_arg(p: argparse.ArgumentParser, flag: str, what: str, name: str) -> None:
        p.add_argument(flag, nargs="?", const="", default=None, metavar="PATH",
                       help=f"Optional {what} output path (bare flag: {gta6_paths.default_out_dir(TOOL, name)})")

    def rpf_arg(p: argparse.ArgumentParser, cmd: str) -> None:
        p.add_argument("rpf", nargs="?",
                       help=gta6_paths.archive_help(DEFAULT_RPF_REL[cmd], "RPF9 archive"))

    p_idx = sub.add_parser("ttdb-index", help="Index and verify all RDS5/ETPF .ttpf files")
    gta6_paths.add_game_dir_arg(p_idx, suppress=True)
    p_idx.add_argument("--list-files", action="store_true", help="Print per-file table")
    json_arg(p_idx, "--out", "JSON summary", "ttdb_index.json")

    p_lkp = sub.add_parser("ttdb-lookup", help="Look up textures by atHash64, name, or cached atStringHash")
    p_lkp.add_argument("queries", nargs="+", help="64-bit hex hash (0x...), plaintext name, or 32-bit hex hash")
    gta6_paths.add_game_dir_arg(p_lkp, suppress=True)
    p_lkp.add_argument("--cache", nargs="?", const="", default=None, metavar="PATH",
                       help="Optional hash_resolver cache JSON for 32-bit lookups (bare flag: hash_resolver's default cache)")
    json_arg(p_lkp, "--json", "JSON", "ttdb_lookup.json")

    p_yt = sub.add_parser("ytyp-scan", help="Scan RPF9 for CMapTypes (.ytyp) archetypes")
    rpf_arg(p_yt, "ytyp-scan")
    p_yt.add_argument("--offset", default=None, help="Inspect a single 0DRP offset (hex)")
    p_yt.add_argument("--sample-regions", type=int, default=0, help="Number of sampled regions (0 = full scan)")
    p_yt.add_argument("--region-kb", type=int, default=512, help="Region size in KB when sampling")
    p_yt.add_argument("--max-files", type=int, default=0, help="Stop after N .ytyp resources (0 = unlimited)")
    p_yt.add_argument("--limit", type=int, default=15, help="Max archetypes to print")
    gta6_paths.add_game_dir_arg(p_yt, suppress=True)

    p_ym = sub.add_parser("ymap-scan", help="Scan RPF9 for CMapData (.ymap) entity placements")
    rpf_arg(p_ym, "ymap-scan")
    p_ym.add_argument("--offset", default=None, help="Inspect a single 0DRP offset (hex)")
    p_ym.add_argument("--sample-regions", type=int, default=0, help="Number of sampled regions (0 = full scan)")
    p_ym.add_argument("--region-kb", type=int, default=512, help="Region size in KB when sampling")
    p_ym.add_argument("--max-files", type=int, default=0, help="Stop after N .ymap resources (0 = unlimited)")
    p_ym.add_argument("--limit", type=int, default=15, help="Max entities to print")
    gta6_paths.add_game_dir_arg(p_ym, suppress=True)

    p_tr = sub.add_parser("trace", help="End-to-end trace: .ymap -> .ytyp -> .ydr -> .ttpf")
    rpf_arg(p_tr, "trace")
    gta6_paths.add_game_dir_arg(p_tr, suppress=True)  # also the TTDB root
    p_tr.add_argument("--sample-regions", type=int, default=0, help="Number of sampled regions (0 = full scan)")
    p_tr.add_argument("--region-kb", type=int, default=512, help="Region size in KB when sampling")
    p_tr.add_argument("--name", default=None, help="Filter traced drawables by substring")
    p_tr.add_argument("--limit", type=int, default=5, help="Max traced chains to print")
    p_tr.add_argument("--max-textures", type=int, default=6, help="Max textures per traced chain")
    json_arg(p_tr, "--json", "JSON trace", "<archive>_trace.json")

    p_ver = sub.add_parser("verify", help="Verify all world_asset_pipeline.md invariants against --game-dir")
    gta6_paths.add_game_dir_arg(p_ver, suppress=True)
    json_arg(p_ver, "--json", "JSON verification report", "world_verify.json")

    args = ap.parse_args()
    resolve_paths(args)
    if args.cmd == "ttdb-index":
        return cmd_ttdb_index(args)
    if args.cmd == "ttdb-lookup":
        return cmd_ttdb_lookup(args)
    if args.cmd == "ytyp-scan":
        return cmd_ytyp_scan(args)
    if args.cmd == "ymap-scan":
        return cmd_ymap_scan(args)
    if args.cmd == "trace":
        return cmd_trace(args)
    if args.cmd == "verify":
        return cmd_verify(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
