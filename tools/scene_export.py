#!/usr/bin/env python3
"""
scene_export.py - GTA VI (RAGE 9) MLO Interior Inspector, Extended World Linker & Multi-Entity glTF 2.0 Scene Exporter

Standalone Python 3 (stdlib-only) CLI operating strictly on unencrypted RPF9 and TTDB assets
in the game dir (--game-dir; default: env GTA6_DIR, else D:\\Games\\GTA6; zero executables or
DLLs touched):

  - mlo-scan    : Scan RPF9 archives (full, window, or sampled) for CMloArchetypeDef (.ytyp)
                  and CMloInstanceDef (.ymap) interior definitions.
  - mlo-inspect : Dump complete RAGE 9 MLO interior specs (rooms, portals + corner planarity,
                  entity sets, timecycle modifiers, embedded entities, or MLO instance placement).
  - link-stats  : Measure extended .ymap -> .ytyp -> .ydr/.ydd/.yft geometry linkage and
                  .ttpf + textures.rpf .ytd fallback texture linkage.
  - export-ymap : Assemble a .ymap (CMapData) block's placed entities (instanced glTF meshes,
                  world position, verified conjugated quaternion, scaleXY/scaleZ) into a
                  validated glTF 2.0 .glb scene.
  - export-mlo  : Export a CMloArchetypeDef interior's resolved .ydr/.ydd/.yft entities,
                  portal quads (TRIANGLES), and room AABB wireframes (LINES) into a
                  validated glTF 2.0 .glb scene.
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import struct
import sys
import zlib
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

TOOL = "scene_export"
LEVELS_REL = "levels.rpf"
MINIGAME_REL = os.path.join("pack", "shared_minigame000", "shared_minigame000.rpf")
# Default archive per subcommand (the documented examples' archives).
DEFAULT_RPF_REL = {
    "mlo-scan": LEVELS_REL,
    "mlo-inspect": LEVELS_REL,
    "link-stats": MINIGAME_REL,
    "export-ymap": MINIGAME_REL,
    "export-mlo": LEVELS_REL,
}

# ---------------------------------------------------------------------------
# Constants & RAGE 9 Hash Functions
# ---------------------------------------------------------------------------

_M32 = 0xFFFFFFFF
_M64 = 0xFFFFFFFFFFFFFFFF

HASH_CMAPTYPES = 0xD98BB561           # joaat_lit("CMapTypes")
HASH_CMAPDATA = 0xD3593FA6            # joaat_lit("CMapData")
HASH_CBASEARCHETYPEDEF = 0x82D6FC83   # joaat_lit("CBaseArchetypeDef")
HASH_CTIMEARCHETYPEDEF = 0x76B0C56C   # joaat_lit("CTimeArchetypeDef")
HASH_CMLOARCHETYPEDEF = 0x10506455    # joaat_lit("CMloArchetypeDef")
HASH_CMLOROOMDEF = 0x0B1811F1         # joaat_lit("CMloRoomDef")
HASH_CMLOPORTALDEF = 0x995072CA       # joaat_lit("CMloPortalDef")
HASH_CMLOENTITYSET = 0xD6A799F9       # joaat_lit("CMloEntitySet")
HASH_CMLOTIMECYCLEMOD = 0x301D99A8    # joaat_lit("CMloTimeCycleModifier")
HASH_CENTITYDEF = 0xCE501483          # joaat_lit("CEntityDef")
HASH_CMLOINSTANCEDEF = 0x09CC28BE     # joaat_lit("CMloInstanceDef")
HASH_LIMBO = 0xE69E4C84               # joaat_lower("limbo")

ASSET_TYPE_NAMES: Dict[int, str] = {
    0: "UNINITIALIZED",
    1: "FRAGMENT",
    2: "DRAWABLE",
    3: "DRAWABLE_DICTIONARY",
    4: "ASSETLESS",
}

KNOWN_SAMPLER_NAMES: Dict[int, str] = {
    0xC8E8C282: "DiffuseTex",
    0x2C8D7182: "TintPaletteTex",
    0xC6F46E79: "SpecularTex",
    0x1E77BF4C: "BumpTex",
    0x739E3D0D: "SpecularTex2",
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


def joaat_lit(s: str) -> int:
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
    return joaat_lit(s.lower())


def _rotl64(x: int, r: int) -> int:
    return ((x << r) | (x >> (64 - r))) & _M64


def murmur3_x64_128(data: bytes, seed: int = 0) -> Tuple[int, int]:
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
    return murmur3_x64_128(s.lower().encode("utf-8"), 0)[0]


def align4(n: int) -> int:
    return (n + 3) & ~3


def align16(n: int) -> int:
    return (n + 15) & ~15


def is_vptr(p: int) -> bool:
    return (p >> 28) == 5 and (p >> 32) == 0


def is_pptr(p: int) -> bool:
    return (p >> 28) == 6 and (p >> 32) == 0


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


def parse_int(s: str) -> int:
    return int(s, 0)


# ---------------------------------------------------------------------------
# RPF9 / RSC9 Decompression Helpers
# ---------------------------------------------------------------------------

def _decompress_one_stream(f, offset: int, init_read: int = 1024 * 1024, max_read: int = 32 * 1024 * 1024):
    f.seek(offset)
    hdr = f.read(2)
    if hdr not in (b"\x78\xda", b"\x78\x9c", b"\x78\x01"):
        return None, 0
    read_sz = init_read
    while read_sz <= max_read:
        f.seek(offset)
        raw = f.read(read_sz)
        if not raw:
            return None, 0
        d = zlib.decompressobj()
        try:
            part = d.decompress(raw)
        except Exception:
            return None, 0
        if d.eof:
            comp_len = len(raw) - len(d.unused_data)
            return part, comp_len
        if len(raw) < read_sz:
            return None, 0
        read_sz *= 4
    return None, 0


def read_rsc(f, base: int, max_virt_chunks: int = 32, max_phys_chunks: int = 128, read_phys: bool = True):
    """Decompress multi-chunk virtual and physical segments of an RPF9 RSC resource."""
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None, None
    cur = base + 16
    virt = bytearray()
    for _ in range(max_virt_chunks):
        part, comp_len = _decompress_one_stream(f, cur, init_read=512 * 1024, max_read=16 * 1024 * 1024)
        if part is None:
            break
        virt.extend(part)
        cur = align16(cur + comp_len)
        if len(part) % 0x10000 != 0:
            break
    if not virt:
        return None, None

    phys = bytearray()
    if read_phys:
        for _ in range(max_phys_chunks):
            part, comp_len = _decompress_one_stream(f, cur, init_read=2 * 1024 * 1024, max_read=32 * 1024 * 1024)
            if part is None:
                break
            phys.extend(part)
            cur = align16(cur + comp_len)
    return bytes(virt), bytes(phys)


def read_0drp_virtual(f, base: int, max_chunks: int = 64) -> Optional[bytes]:
    """Read full virtual segment of a paged-zlib 0DRP (PRD0) resource."""
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None
    cur = base + 16
    out = bytearray()
    for _ in range(max_chunks):
        part, comp_len = _decompress_one_stream(f, cur, init_read=1024 * 1024, max_read=16 * 1024 * 1024)
        if part is None:
            break
        out.extend(part)
        cur = align16(cur + comp_len)
        if len(part) < 65536:
            break
    if len(out) < 0x50 or out[0x10:0x14] != b"0DRP":
        return None
    return bytes(out)


def iter_rpf_windows(
    rpf_path: str,
    start_offset: int = 0,
    max_mb: int = 0,
    sample_regions: int = 0,
    region_kb: int = 512,
):
    """Yield (base_offset, chunk_bytes) for full scan, byte window, or sampled regions."""
    sz = os.path.getsize(rpf_path)
    with open(rpf_path, "rb") as f:
        if sample_regions > 0:
            step = region_kb * 1024
            for r in range(sample_regions):
                base = int(sz * (r / max(1, sample_regions))) & ~0xFFF
                f.seek(base)
                buf = f.read(min(step, sz - base))
                if buf:
                    yield base, buf
        else:
            off = max(0, start_offset & ~0xFFF)
            end = sz if max_mb <= 0 else min(sz, off + max_mb * 1024 * 1024)
            chunk_sz = 16 * 1024 * 1024
            while off < end:
                f.seek(off)
                buf = f.read(min(chunk_sz, end - off))
                if not buf:
                    break
                yield off, buf
                off += len(buf)


# ---------------------------------------------------------------------------
# 0DRP Header & Safe psoStructId Resolver (Fixes 0x51xxxxxx Collision)
# ---------------------------------------------------------------------------

def parse_0drp_header(virt: bytes) -> Optional[Dict[str, Any]]:
    if len(virt) < 0x50 or virt[0x10:0x14] != b"0DRP":
        return None
    ver = struct.unpack_from("<I", virt, 0x14)[0]
    root_id = struct.unpack_from("<Q", virt, 0x20)[0]
    tp, _ep, ip, _rp = struct.unpack_from("<4Q", virt, 0x28)
    nt, _ne, ni, _nx = struct.unpack_from("<4H", virt, 0x48)

    struct_sizes: Dict[int, int] = {}
    struct_members: Dict[int, List[Tuple[int, int, int, int, int]]] = {}
    if is_vptr(tp):
        toff = voff(tp)
        for i in range(nt):
            if toff + (i + 1) * 32 > len(virt):
                break
            sh, _sig, _flg, mptr, ssz, _unk, nmem = struct.unpack_from("<IIQQIHH", virt, toff + i * 32)
            struct_sizes[sh] = ssz
            mems = []
            if is_vptr(mptr):
                moff = voff(mptr)
                for j in range(nmem):
                    if moff + (j + 1) * 16 > len(virt):
                        break
                    mh, off_f, tid, _sub, mflg, ref = struct.unpack_from("<IIBBHI", virt, moff + j * 16)
                    mems.append((mh, off_f, tid, mflg, ref))
            struct_members[sh] = mems

    bmap: Dict[int, Tuple[int, int, int]] = {}
    if is_vptr(ip):
        ioff = voff(ip)
        for i in range(ni):
            if ioff + (i + 1) * 16 > len(virt):
                break
            sh, bsz, dptr = struct.unpack_from("<IIQ", virt, ioff + i * 16)
            boff = voff(dptr) if is_vptr(dptr) else -1
            bmap[i + 1] = (sh, bsz, boff)

    rbid = root_id & 0xFFFFF
    if rbid not in bmap or bmap[rbid][2] < 0:
        return None
    return {
        "version": ver,
        "root_id": root_id,
        "root_hash": bmap[rbid][0],
        "root_off": bmap[rbid][2],
        "bmap": bmap,
        "struct_sizes": struct_sizes,
        "struct_members": struct_members,
    }


def resolve_sid(ref: int, bmap: Dict[int, Tuple[int, int, int]], virt_len: int) -> Tuple[int, int]:
    """
    Resolve a 64-bit psoStructId (bid = ref & 0xFFFFF, boff = ref >> 20) first!
    Checking psoStructId before virtual pointers prevents false positives when boff >= 0x500
    (e.g. ref = 0x51000023 -> bid=0x23, boff=0x510, whose top nibble happens to be 5).
    """
    if ref == 0:
        return -1, 0
    bid = ref & 0xFFFFF
    boff = ref >> 20
    if bid in bmap and bmap[bid][2] >= 0 and boff <= bmap[bid][1]:
        off = bmap[bid][2] + boff
        if off <= virt_len:
            return off, bmap[bid][0]
    if is_vptr(ref):
        off = voff(ref)
        if off < virt_len:
            return off, 0
    return -1, 0


# ---------------------------------------------------------------------------
# CEntityDef, CMloInstanceDef, CMapData (.ymap) & CMloArchetypeDef (.ytyp) Parsers
# ---------------------------------------------------------------------------

def _parse_entity_base(virt: bytes, eoff: int, esh: int) -> Optional[Dict[str, Any]]:
    if eoff < 0 or eoff + 0x80 > len(virt):
        return None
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
    return {
        "struct_hash": esh,
        "guid": guid,
        "arch_h64": arch_h64,
        "arch_name32": arch_name32,
        "pos": pos,
        "rot": rot,
        "scale_xy": scale_xy if math.isfinite(scale_xy) and abs(scale_xy) > 1e-6 else 1.0,
        "scale_z": scale_z if math.isfinite(scale_z) and abs(scale_z) > 1e-6 else 1.0,
        "parent_index": parent_idx,
        "lod_dist": lod_dist,
        "child_lod_dist": child_lod_dist,
        "num_children": num_children,
        "flags": flags,
        "tint_value": tint_val,
        "priority_level": pri_lvl,
        "lod_level": lod_lvl,
    }


def _parse_mlo_instance_ext(virt: bytes, eoff: int, bmap: Dict[int, Tuple[int, int, int]]) -> Dict[str, Any]:
    """Parse CMloInstanceDef (0x09CC28BE, 592 B) fields beyond CEntityDef (+0x090..)."""
    if eoff + 0xBC > len(virt):
        return {}
    group_id, floor_id = struct.unpack_from("<II", virt, eoff + 0x90)
    inst_h64 = struct.unpack_from("<Q", virt, eoff + 0x98)[0]
    des_ref, des_cnt, _ = struct.unpack_from("<QHH", virt, eoff + 0xA0)
    num_exit_portals, unk_b4, unk_b8 = struct.unpack_from("<IIf", virt, eoff + 0xB0)
    default_entity_sets: List[int] = []
    if des_cnt > 0 and des_ref != 0:
        doff, _ = resolve_sid(des_ref, bmap, len(virt))
        if doff >= 0 and doff + des_cnt * 4 <= len(virt):
            default_entity_sets = list(struct.unpack_from(f"<{des_cnt}I", virt, doff))
    return {
        "group_id": group_id,
        "floor_id": floor_id,
        "instance_h64": inst_h64,
        "default_entity_sets": default_entity_sets,
        "num_exit_portals": num_exit_portals,
        "unk_b4": unk_b4,
        "unk_b8": unk_b8,
    }


def parse_ymap_0drp(virt: bytes) -> Optional[Dict[str, Any]]:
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

    e_ref, e_cnt, _ = struct.unpack_from("<QHH", virt, roff + 0xD0)
    entities: List[Dict[str, Any]] = []
    mlo_instances: List[Dict[str, Any]] = []

    if e_cnt > 0 and e_ref != 0:
        arr_off, arr_sh = resolve_sid(e_ref, bmap, len(virt))
        if arr_off >= 0:
            is_ptr = (arr_sh == 0x00000007)
            esz = 8 if is_ptr else hdr["struct_sizes"].get(arr_sh, 0)
            elem_sh = arr_sh
            if esz == 0:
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
                        eoff, entsh = resolve_sid(eref, bmap, len(virt))
                        if eoff < 0:
                            continue
                        if entsh == 0:
                            entsh = HASH_CENTITYDEF
                    else:
                        eoff = arr_off + i * esz
                        entsh = elem_sh

                    ent = _parse_entity_base(virt, eoff, entsh)
                    if not ent:
                        continue
                    ent["index"] = i
                    if entsh == HASH_CMLOINSTANCEDEF:
                        ent["mlo_instance"] = _parse_mlo_instance_ext(virt, eoff, bmap)
                        mlo_instances.append(ent)
                    entities.append(ent)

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
        "mlo_instances": mlo_instances,
    }


def _compute_quad_metrics(corners: List[Tuple[float, float, float]]) -> Dict[str, float]:
    """Compute portal quad width, height, area, and out-of-plane planarity error (meters)."""
    if len(corners) < 3:
        return {"width": 0.0, "height": 0.0, "area": 0.0, "planarity_err": 0.0}
    p0, p1, p2 = corners[0], corners[1], corners[2]
    e01 = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
    e12 = (p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2])
    e02 = (p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2])
    l01 = math.sqrt(e01[0] ** 2 + e01[1] ** 2 + e01[2] ** 2)
    l12 = math.sqrt(e12[0] ** 2 + e12[1] ** 2 + e12[2] ** 2)
    nx = e01[1] * e02[2] - e01[2] * e02[1]
    ny = e01[2] * e02[0] - e01[0] * e02[2]
    nz = e01[0] * e02[1] - e01[1] * e02[0]
    nl = math.sqrt(nx * nx + ny * ny + nz * nz)
    planarity = 0.0
    area = 0.5 * nl
    if len(corners) >= 4 and nl > 1e-8:
        p3 = corners[3]
        e03 = (p3[0] - p0[0], p3[1] - p0[1], p3[2] - p0[2])
        planarity = abs(e03[0] * nx + e03[1] * ny + e03[2] * nz) / nl
        n2x = e02[1] * e03[2] - e02[2] * e03[1]
        n2y = e02[2] * e03[0] - e02[0] * e03[2]
        n2z = e02[0] * e03[1] - e02[1] * e03[0]
        area += 0.5 * math.sqrt(n2x * n2x + n2y * n2y + n2z * n2z)
    return {
        "width": max(l01, l12),
        "height": min(l01, l12),
        "area": area,
        "planarity_err": planarity,
    }


def parse_mlo_archetype(virt: bytes, eoff: int, bmap: Dict[int, Tuple[int, int, int]], hdr: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Parse a full CMloArchetypeDef (0x10506455, 544 B) including rooms, portals, entity sets, and embedded entities."""
    if eoff < 0 or eoff + 0x110 > len(virt):
        return None
    asset_h64, txd_h64, dd_h64, phys_h64, extra_h64 = struct.unpack_from("<5Q", virt, eoff + 0x08)
    lod_dist, special_attr = struct.unpack_from("<fI", virt, eoff + 0x38)
    bb_min = struct.unpack_from("<3f", virt, eoff + 0x40)
    bb_max = struct.unpack_from("<3f", virt, eoff + 0x4C)
    bs_centre = struct.unpack_from("<3f", virt, eoff + 0x58)
    bs_radius, flags = struct.unpack_from("<fI", virt, eoff + 0x64)
    name32, clip32, phys32, asset_type, asset_name32 = struct.unpack_from("<5I", virt, eoff + 0x78)
    guid = struct.unpack_from("<Q", virt, eoff + 0xA0)[0]
    mlo_flags = struct.unpack_from("<I", virt, eoff + 0xB8)[0]

    ent_ref, n_ent, _ = struct.unpack_from("<QHH", virt, eoff + 0xC0)
    rm_ref, n_rm, _ = struct.unpack_from("<QHH", virt, eoff + 0xD0)
    pt_ref, n_pt, _ = struct.unpack_from("<QHH", virt, eoff + 0xE0)
    es_ref, n_es, _ = struct.unpack_from("<QHH", virt, eoff + 0xF0)
    tc_ref, n_tc, _ = struct.unpack_from("<QHH", virt, eoff + 0x100)

    # 1. Embedded entities (ARRAY_ATARRAY of POINTER64 -> CEntityDef)
    entities: List[Dict[str, Any]] = []
    if n_ent > 0 and ent_ref != 0:
        eo_arr, _ = resolve_sid(ent_ref, bmap, len(virt))
        if eo_arr >= 0:
            for j in range(n_ent):
                if eo_arr + (j + 1) * 8 > len(virt):
                    break
                ep = struct.unpack_from("<Q", virt, eo_arr + j * 8)[0]
                eo, esh = resolve_sid(ep, bmap, len(virt))
                ent = _parse_entity_base(virt, eo, esh or HASH_CENTITYDEF)
                if ent:
                    ent["index"] = j
                    entities.append(ent)

    # 2. Rooms (CMloRoomDef, 112 B stride)
    room_stride = hdr["struct_sizes"].get(HASH_CMLOROOMDEF, 112)
    rooms: List[Dict[str, Any]] = []
    if n_rm > 0 and rm_ref != 0:
        rm_off, _ = resolve_sid(rm_ref, bmap, len(virt))
        if rm_off >= 0:
            for ri in range(n_rm):
                ro = rm_off + ri * room_stride
                if ro + 0x70 > len(virt):
                    break
                rname = struct.unpack_from("<I", virt, ro + 0x00)[0]
                r_bbmin = struct.unpack_from("<3f", virt, ro + 0x10)
                r_bbmax = struct.unpack_from("<3f", virt, ro + 0x20)
                blend, tc1, tc2, rflags, pcnt, flrid, extd = struct.unpack_from("<fIIIIii", virt, ro + 0x30)
                ao_ref, ao_cnt, _ = struct.unpack_from("<QHH", virt, ro + 0x50)
                sub_ref, sub_cnt, _ = struct.unpack_from("<QHH", virt, ro + 0x60)
                attached: List[int] = []
                if ao_cnt > 0 and ao_ref != 0:
                    ao_off, _ = resolve_sid(ao_ref, bmap, len(virt))
                    if ao_off >= 0 and ao_off + ao_cnt * 4 <= len(virt):
                        attached = list(struct.unpack_from(f"<{ao_cnt}I", virt, ao_off))
                rooms.append({
                    "index": ri,
                    "name32": rname,
                    "is_limbo": (rname == HASH_LIMBO or ri == 0),
                    "bb_min": r_bbmin,
                    "bb_max": r_bbmax,
                    "blend": blend,
                    "timecycle_name32": tc1,
                    "secondary_timecycle_name32": tc2,
                    "flags": rflags,
                    "portal_count": pcnt,
                    "floor_id": flrid,
                    "exterior_visibility_depth": extd,
                    "attached_objects": attached,
                    "sub_volume_count": sub_cnt,
                })

    # 3. Portals (CMloPortalDef, 88 B stride)
    portal_stride = hdr["struct_sizes"].get(HASH_CMLOPORTALDEF, 88)
    portals: List[Dict[str, Any]] = []
    if n_pt > 0 and pt_ref != 0:
        pt_off, _ = resolve_sid(pt_ref, bmap, len(virt))
        if pt_off >= 0:
            for pi in range(n_pt):
                po = pt_off + pi * portal_stride
                if po + 0x58 > len(virt):
                    break
                pid = struct.unpack_from("<Q", virt, po + 0x00)[0]
                rfrom, rto, pflg, mpri, opac = struct.unpack_from("<5I", virt, po + 0x08)
                f5 = struct.unpack_from("<5f", virt, po + 0x1C)
                aud = struct.unpack_from("<I", virt, po + 0x30)[0]
                c_ref, c_cnt, _ = struct.unpack_from("<QHH", virt, po + 0x38)
                pa_ref, pa_cnt, _ = struct.unpack_from("<QHH", virt, po + 0x48)
                corners: List[Tuple[float, float, float]] = []
                if c_cnt > 0 and c_ref != 0:
                    c_off, _ = resolve_sid(c_ref, bmap, len(virt))
                    if c_off >= 0 and c_off + c_cnt * 16 <= len(virt):
                        for ci in range(c_cnt):
                            corners.append(struct.unpack_from("<3f", virt, c_off + ci * 16))
                attached = []
                if pa_cnt > 0 and pa_ref != 0:
                    pa_off, _ = resolve_sid(pa_ref, bmap, len(virt))
                    if pa_off >= 0 and pa_off + pa_cnt * 4 <= len(virt):
                        attached = list(struct.unpack_from(f"<{pa_cnt}I", virt, pa_off))
                qmet = _compute_quad_metrics(corners)
                portals.append({
                    "index": pi,
                    "id": pid,
                    "room_from": rfrom,
                    "room_to": rto,
                    "is_exit": (rfrom == 0 or rto == 0),
                    "flags": pflg,
                    "mirror_priority": mpri,
                    "opacity": opac,
                    "rage9_floats": f5,
                    "audio_occlusion": aud,
                    "corners": corners,
                    "attached_objects": attached,
                    "metrics": qmet,
                })

    # 4. Entity Sets (CMloEntitySet, 40 B stride)
    eset_stride = hdr["struct_sizes"].get(HASH_CMLOENTITYSET, 40)
    entity_sets: List[Dict[str, Any]] = []
    if n_es > 0 and es_ref != 0:
        es_off, _ = resolve_sid(es_ref, bmap, len(virt))
        if es_off >= 0:
            for ei in range(n_es):
                eso = es_off + ei * eset_stride
                if eso + 0x28 > len(virt):
                    break
                es_name = struct.unpack_from("<I", virt, eso + 0x00)[0]
                loc_ref, loc_cnt, _ = struct.unpack_from("<QHH", virt, eso + 0x08)
                ese_ref, ese_cnt, _ = struct.unpack_from("<QHH", virt, eso + 0x18)
                locs: List[int] = []
                if loc_cnt > 0 and loc_ref != 0:
                    lo, _ = resolve_sid(loc_ref, bmap, len(virt))
                    if lo >= 0 and lo + loc_cnt * 4 <= len(virt):
                        locs = list(struct.unpack_from(f"<{loc_cnt}I", virt, lo))
                es_ents: List[Dict[str, Any]] = []
                if ese_cnt > 0 and ese_ref != 0:
                    eeo_arr, _ = resolve_sid(ese_ref, bmap, len(virt))
                    if eeo_arr >= 0:
                        for j in range(ese_cnt):
                            if eeo_arr + (j + 1) * 8 > len(virt):
                                break
                            ep = struct.unpack_from("<Q", virt, eeo_arr + j * 8)[0]
                            eo, esh = resolve_sid(ep, bmap, len(virt))
                            ent = _parse_entity_base(virt, eo, esh or HASH_CENTITYDEF)
                            if ent:
                                ent["index"] = j
                                ent["room_location"] = locs[j] if j < len(locs) else -1
                                es_ents.append(ent)
                entity_sets.append({
                    "index": ei,
                    "name32": es_name,
                    "locations": locs,
                    "entities": es_ents,
                })

    # 5. TimeCycleModifiers (CMloTimeCycleModifier)
    tc_mods: List[Dict[str, Any]] = []
    if n_tc > 0 and tc_ref != 0:
        tc_stride = hdr["struct_sizes"].get(HASH_CMLOTIMECYCLEMOD, 0)
        tc_off, _ = resolve_sid(tc_ref, bmap, len(virt))
        if tc_off >= 0 and tc_stride >= 32:
            for ti in range(n_tc):
                to = tc_off + ti * tc_stride
                if to + tc_stride > len(virt):
                    break
                tc_mods.append({"index": ti, "raw_size": tc_stride})

    return {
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
        "lod_dist": lod_dist,
        "special_attr": special_attr,
        "flags": flags,
        "mlo_flags": mlo_flags,
        "bb_min": bb_min,
        "bb_max": bb_max,
        "bs_centre": bs_centre,
        "bs_radius": bs_radius,
        "guid": guid,
        "entities": entities,
        "rooms": rooms,
        "portals": portals,
        "entity_sets": entity_sets,
        "timecycle_modifiers": tc_mods,
    }


def parse_ytyp_0drp(virt: bytes, parse_mlos: bool = True) -> Optional[Dict[str, Any]]:
    hdr = parse_0drp_header(virt)
    if not hdr or hdr["root_hash"] != HASH_CMAPTYPES:
        return None
    roff = hdr["root_off"]
    bmap = hdr["bmap"]
    if roff + 0x50 > len(virt):
        return None

    ytyp_name32 = struct.unpack_from("<I", virt, roff + 0x28)[0]
    a_ref, a_cnt, _ = struct.unpack_from("<QHH", virt, roff + 0x18)
    archetypes: List[Dict[str, Any]] = []
    mlos: List[Dict[str, Any]] = []

    if a_cnt > 0 and a_ref != 0:
        arr_off, _ = resolve_sid(a_ref, bmap, len(virt))
        if arr_off >= 0:
            for i in range(a_cnt):
                if arr_off + (i + 1) * 8 > len(virt):
                    break
                eref = struct.unpack_from("<Q", virt, arr_off + i * 8)[0]
                eoff, esh = resolve_sid(eref, bmap, len(virt))
                if eoff < 0 or eoff + 0xA8 > len(virt):
                    continue
                if esh == 0:
                    esh = HASH_CBASEARCHETYPEDEF
                asset_h64, txd_h64, dd_h64, phys_h64, _ = struct.unpack_from("<5Q", virt, eoff + 0x08)
                bb_min = struct.unpack_from("<3f", virt, eoff + 0x40)
                bb_max = struct.unpack_from("<3f", virt, eoff + 0x4C)
                name32, _c32, _p32, asset_type, asset_name32 = struct.unpack_from("<5I", virt, eoff + 0x78)
                archetypes.append({
                    "struct_hash": esh,
                    "name32": name32,
                    "asset_name32": asset_name32,
                    "asset_h64": asset_h64,
                    "txd_h64": txd_h64,
                    "dd_h64": dd_h64,
                    "phys_h64": phys_h64,
                    "asset_type": asset_type,
                    "bb_min": bb_min,
                    "bb_max": bb_max,
                })
                if parse_mlos and esh == HASH_CMLOARCHETYPEDEF:
                    mlo = parse_mlo_archetype(virt, eoff, bmap, hdr)
                    if mlo:
                        mlo["archetype_index"] = i
                        mlos.append(mlo)

    return {
        "name32": ytyp_name32,
        "virt_size": len(virt),
        "archetypes": archetypes,
        "mlos": mlos,
    }


# ---------------------------------------------------------------------------
# Extended Geometry (.ydr / .ydd / .yft) & Texture (.ttpf / .ytd) Parsers
# ---------------------------------------------------------------------------

def decode_slot2_oct_normal(v: int) -> Tuple[float, float, float]:
    x = (v & 0x3FF) * (2.0 / 1023.0) - 1.0
    y = ((v >> 10) & 0x3FF) * (2.0 / 1023.0) - 1.0
    z = 1.0 - abs(x) - abs(y)
    if z < 0.0:
        ox = (1.0 - abs(y)) * (1.0 if x >= 0.0 else -1.0)
        oy = (1.0 - abs(x)) * (1.0 if y >= 0.0 else -1.0)
        x, y = ox, oy
    l = math.sqrt(x * x + y * y + z * z)
    if l > 1e-12:
        return (x / l, y / l, z / l)
    return (0.0, 0.0, 1.0)


def parse_shader_group_refs(virt: bytes, sg_ptr: int) -> Tuple[int, List[Dict[str, Any]], List[Tuple[int, int]]]:
    """Parse grmShaderGroup -> (shader_count, shader_summaries, unique_(h64,h32)_tex_refs)."""
    if not is_vptr(sg_ptr):
        return 0, [], []
    sg = voff(sg_ptr)
    if sg + 0x20 > len(virt):
        return 0, [], []
    sh_arr_ptr, sh_cnt, _ = struct.unpack_from("<QHH", virt, sg + 0x10)
    if not is_vptr(sh_arr_ptr) or not (0 < sh_cnt <= 256):
        return 0, [], []
    sh_arr = voff(sh_arr_ptr)
    shaders = []
    tex_refs = []
    seen = set()

    for si in range(sh_cnt):
        if sh_arr + (si + 1) * 8 > len(virt):
            break
        sp = struct.unpack_from("<Q", virt, sh_arr + si * 8)[0]
        if not is_vptr(sp):
            continue
        so = voff(sp)
        if so + 0x40 > len(virt):
            continue
        sh_hash = struct.unpack_from("<I", virt, so)[0]
        tref_arr_ptr = struct.unpack_from("<Q", virt, so + 0x10)[0]
        sh_tex = []
        if is_vptr(tref_arr_ptr):
            ta = voff(tref_arr_ptr)
            for slot in range(24):
                if ta + (slot + 1) * 8 > len(virt):
                    break
                tp = struct.unpack_from("<Q", virt, ta + slot * 8)[0]
                if tp == 0:
                    continue
                if not is_vptr(tp):
                    break
                to = voff(tp)
                if to + 0x40 > len(virt):
                    break
                np_ptr = struct.unpack_from("<Q", virt, to + 0x30)[0]
                if not is_vptr(np_ptr):
                    break
                npo = voff(np_ptr)
                if npo + 0x20 > len(virt):
                    break
                t_h64, t_ns, t_h32 = struct.unpack_from("<QQI", virt, npo + 0x08)
                if t_h64 > 0x100000000 and t_ns <= 0x20:
                    sh_tex.append({"slot": slot, "ttdb_hash64": f"0x{t_h64:016X}", "ytd_hash32": f"0x{t_h32:08X}"})
                    key = (t_h64, t_h32)
                    if key not in seen:
                        seen.add(key)
                        tex_refs.append(key)
        shaders.append({
            "index": si,
            "shader_hash": f"0x{sh_hash:08X}",
            "textures": sh_tex,
        })
    return sh_cnt, shaders, tex_refs


def decode_geometry(virt: bytes, phys: bytes, geom_off: int) -> Optional[Dict[str, Any]]:
    """Decode one RAGE 9 grmGeometry (static, skinned, or fragment meshlet)."""
    if geom_off + 0x90 > len(virt) or not phys:
        return None
    ml_info_ptr = struct.unpack_from("<Q", virt, geom_off + 0x40)[0]
    vb_phys_ptr = struct.unpack_from("<Q", virt, geom_off + 0x68)[0]
    if not is_vptr(ml_info_ptr) or not is_pptr(vb_phys_ptr):
        return None

    vb_off = voff(vb_phys_ptr)
    if vb_off + 0x80 > len(phys):
        return None

    descs = struct.unpack_from("<22I", phys, vb_off)
    slots = {si: ((d >> 8) << 1, d & 0xFF) for si, d in enumerate(descs) if d != 0}
    if 0 not in slots:
        return None
    pos_rel_off, pos_fmt = slots[0]

    mio = voff(ml_info_ptr)
    if mio + 0x10 > len(virt):
        return None
    ib_buf_ptr = struct.unpack_from("<Q", virt, mio)[0]
    if not is_vptr(ib_buf_ptr):
        return None
    ibo = voff(ib_buf_ptr)
    if ibo + 0x20 > len(virt):
        return None
    ib_phys_ptr = struct.unpack_from("<Q", virt, ibo + 0x18)[0]
    if not is_pptr(ib_phys_ptr):
        return None
    ib_off = voff(ib_phys_ptr)
    if ib_off + 0x0C > len(phys):
        return None

    ml_hdr0, total_prims, total_vidxs = struct.unpack_from("<III", phys, ib_off)
    # Low 16 bits = meshlet count (bit 30 & bits 16..23 carry skinned/fragment flags); bit 31 = uint16 indices
    ml_cnt = ml_hdr0 & 0xFFFF
    is_u16 = bool(ml_hdr0 & 0x80000000)
    vidx_stride = 2 if is_u16 else 4

    ml_desc_off = ib_off + 0x0C
    prim_arr_off = ml_desc_off + ml_cnt * 16
    vidx_arr_off = prim_arr_off + total_prims * 4
    if ml_cnt == 0 or total_prims == 0 or total_vidxs == 0 or vidx_arr_off + total_vidxs * vidx_stride > len(phys):
        return None

    meshlets = [struct.unpack_from("<HH", phys, ml_desc_off + m * 16 + 4) for m in range(ml_cnt)]
    vidxs = struct.unpack_from(f"<{total_vidxs}{'H' if is_u16 else 'I'}", phys, vidx_arr_off)
    if not vidxs:
        return None
    vert_count = max(vidxs) + 1

    triangles: List[Tuple[int, int, int]] = []
    for m in range(ml_cnt):
        v_off, p_start = meshlets[m]
        p_end = meshlets[m + 1][1] if (m + 1 < ml_cnt) else total_prims
        for ti in range(p_start, p_end):
            packed = struct.unpack_from("<I", phys, prim_arr_off + ti * 4)[0]
            l0 = packed & 0x7F
            l1 = (packed >> 7) & 0x7F
            l2 = (packed >> 14) & 0x7F
            if v_off + l0 >= total_vidxs or v_off + l1 >= total_vidxs or v_off + l2 >= total_vidxs:
                continue
            triangles.append((vidxs[v_off + l0], vidxs[v_off + l1], vidxs[v_off + l2]))
    if not triangles:
        return None

    # Slot 0: Positions (verified RAGE 9 64-bit quantized layout or float32x3)
    positions: List[Tuple[float, float, float]] = []
    if pos_fmt == 0x42:
        if vb_off + pos_rel_off + vert_count * 8 > len(phys):
            return None
        ox, oy, oz, axis = struct.unpack_from("<3fI", phys, vb_off + 0x60)
        sx, sy, sz, _ = struct.unpack_from("<4f", phys, vb_off + 0x70)
        qs = struct.unpack_from(f"<{vert_count}Q", phys, vb_off + pos_rel_off)
        for q in qs:
            u = ox + ((q >> 8) & 0xFFFFFF) * sx
            v = oy + ((((q >> 32) & 0xFFFF) << 8) | (q & 0xFF)) * sy
            w = oz + ((q >> 48) & 0xFFFF) * sz
            if axis == 0:
                positions.append((w, v, u))
            elif axis == 1:
                positions.append((v, w, u))
            else:
                positions.append((u, v, w))
    elif pos_fmt == 0x63:
        if vb_off + pos_rel_off + vert_count * 12 > len(phys):
            return None
        for i in range(vert_count):
            positions.append(struct.unpack_from("<3f", phys, vb_off + pos_rel_off + i * 12))
    else:
        return None

    # Slot 2: Normals
    normals = None
    if 2 in slots:
        n_off, n_fmt = slots[2]
        if n_fmt == 0x21 and vb_off + n_off + vert_count * 4 <= len(phys):
            raw_n = struct.unpack_from(f"<{vert_count}I", phys, vb_off + n_off)
            normals = [decode_slot2_oct_normal(v) for v in raw_n]
        elif n_fmt == 0x63 and vb_off + n_off + vert_count * 12 <= len(phys):
            normals = []
            for i in range(vert_count):
                nx, ny, nz = struct.unpack_from("<3f", phys, vb_off + n_off + i * 12)
                l = math.sqrt(nx * nx + ny * ny + nz * nz)
                normals.append((nx / l, ny / l, nz / l) if l > 1e-12 else (0.0, 0.0, 1.0))

    # Slot 3: UV0
    uv0 = None
    if 3 in slots:
        u_off, u_fmt = slots[3]
        if u_fmt == 0x42 and vb_off + u_off + vert_count * 8 <= len(phys):
            uv0 = [struct.unpack_from("<2f", phys, vb_off + u_off + i * 8) for i in range(vert_count)]
        elif u_fmt == 0x28 and vb_off + u_off + vert_count * 4 <= len(phys):
            uv0 = []
            for i in range(vert_count):
                u, v = struct.unpack_from("<2e", phys, vb_off + u_off + i * 4)
                uv0.append((u if math.isfinite(u) else 0.0, v if math.isfinite(v) else 0.0))

    return {
        "positions": positions,
        "normals": normals,
        "uv0": uv0,
        "triangles": triangles,
    }


def parse_rmc_drawable_geom(virt: bytes, phys: bytes, base_off: int = 0, lod_index: int = 0) -> Optional[Dict[str, Any]]:
    if base_off + 0xB0 > len(virt):
        return None
    vt, _, sg_ptr = struct.unpack_from("<QQQ", virt, base_off)
    if vt != 0 or not is_vptr(sg_ptr):
        return None
    bmin = struct.unpack_from("<3f", virt, base_off + 0x30)
    bmax = struct.unpack_from("<3f", virt, base_off + 0x40)
    lods = struct.unpack_from("<4Q", virt, base_off + 0x50)
    name_ptr = struct.unpack_from("<Q", virt, base_off + 0xA8)[0]
    name = read_cstr(virt, voff(name_ptr)) if is_vptr(name_ptr) else "<unnamed>"

    avail = [i for i, p in enumerate(lods) if is_vptr(p)]
    if not avail:
        return None
    if lod_index not in avail:
        lod_index = avail[0]

    _, shaders, _ = parse_shader_group_refs(virt, sg_ptr)
    lo = voff(lods[lod_index])
    if lo + 12 > len(virt):
        return None
    m_ptr, m_cnt, _ = struct.unpack_from("<QHH", virt, lo)
    if not is_vptr(m_ptr) or m_cnt > 256:
        return None

    geoms = []
    mo_arr = voff(m_ptr)
    for mi in range(m_cnt):
        if mo_arr + (mi + 1) * 8 > len(virt):
            break
        mp = struct.unpack_from("<Q", virt, mo_arr + mi * 8)[0]
        if not is_vptr(mp):
            continue
        mo = voff(mp)
        if mo + 0x28 > len(virt):
            continue
        g_ptr, g_cnt, _ = struct.unpack_from("<QHH", virt, mo + 0x08)
        shd_idx_ptr = struct.unpack_from("<Q", virt, mo + 0x20)[0]
        shd_indices = []
        if is_vptr(shd_idx_ptr) and voff(shd_idx_ptr) + g_cnt * 2 <= len(virt):
            shd_indices = list(struct.unpack_from(f"<{g_cnt}H", virt, voff(shd_idx_ptr)))
        if not is_vptr(g_ptr) or g_cnt > 512:
            continue
        go_arr = voff(g_ptr)
        for gi in range(g_cnt):
            if go_arr + (gi + 1) * 8 > len(virt):
                break
            gp = struct.unpack_from("<Q", virt, go_arr + gi * 8)[0]
            if not is_vptr(gp):
                continue
            g = decode_geometry(virt, phys, voff(gp))
            if g:
                g["shader_index"] = shd_indices[gi] if gi < len(shd_indices) else 0
                geoms.append(g)

    if not geoms:
        return None
    return {
        "name": name,
        "aabb_min": bmin,
        "aabb_max": bmax,
        "shaders": shaders,
        "geoms": geoms,
    }


def _quick_check_ydr(virt: bytes) -> Optional[Tuple[str, int, int, int]]:
    """Return (name, h32, h64, sg_ptr) if virt is an rmcDrawable (.ydr)."""
    if len(virt) < 0xB0:
        return None
    vt, pmap, sg_ptr = struct.unpack_from("<QQQ", virt, 0x00)
    name_ptr = struct.unpack_from("<Q", virt, 0xA8)[0]
    if vt != 0 or not is_vptr(pmap) or not is_vptr(sg_ptr) or not is_vptr(name_ptr):
        return None
    nm = read_cstr(virt, voff(name_ptr))
    if not nm.endswith(".#dr"):
        return None
    stem = nm[:-4]
    return nm, joaat_lower(stem), at_hash64(stem), sg_ptr


def _quick_check_ydd(virt: bytes) -> Optional[List[Tuple[int, int]]]:
    """Return [(hash32, drawable_off), ...] if virt is a pgDictionary<rmcDrawable> (.ydd)."""
    if len(virt) < 0x40:
        return None
    vt, pmap, z10 = struct.unpack_from("<QQQ", virt, 0x00)
    if vt != 0 or not is_vptr(pmap) or z10 != 0:
        return None
    h_ptr, h_cnt, _ = struct.unpack_from("<QHH", virt, 0x20)
    d_ptr, d_cnt, _ = struct.unpack_from("<QHH", virt, 0x30)
    if not (is_vptr(h_ptr) and is_vptr(d_ptr)) or d_cnt == 0 or d_cnt != h_cnt or d_cnt > 1024:
        return None
    ho, do = voff(h_ptr), voff(d_ptr)
    if ho + d_cnt * 4 > len(virt) or do + d_cnt * 8 > len(virt):
        return None
    entries = []
    for i in range(d_cnt):
        h = struct.unpack_from("<I", virt, ho + i * 4)[0]
        ep = struct.unpack_from("<Q", virt, do + i * 8)[0]
        if not is_vptr(ep):
            return None
        entries.append((h, voff(ep)))
    # Distinguish .ydd (rmcDrawable entries) from .ytd (grcTexture entries):
    # rmcDrawable has vtable==0 at +0x00 and grmShaderGroup* (vptr) at +0x10
    e0 = entries[0][1]
    if e0 + 0xB0 > len(virt):
        return None
    vt0, _, sg0 = struct.unpack_from("<QQQ", virt, e0)
    if vt0 != 0 or not is_vptr(sg0):
        return None
    return entries


def _quick_check_yft(virt: bytes) -> Optional[Tuple[str, int, int, int]]:
    """Return (name, h32, h64, drawable_off) if virt is a gtaFragType (.yft)."""
    if len(virt) < 0x110:
        return None
    vt, pmap, _p10, p18 = struct.unpack_from("<4Q", virt, 0x00)
    if vt != 0 or not is_vptr(pmap) or not is_vptr(p18):
        return None
    p_name = struct.unpack_from("<Q", virt, 0xA8)[0]
    if not is_vptr(p_name):
        return None
    nm = read_cstr(virt, voff(p_name))
    if not nm or nm.endswith(".#dr"):
        return None
    doff = voff(p18)
    if doff + 0xB0 > len(virt) or struct.unpack_from("<Q", virt, doff)[0] != 0:
        return None
    _c0, _c1, ng, nc = struct.unpack_from("<4H", virt, 0x30)
    if ng > 2048 or nc > 4096:
        return None
    stem = nm[:-4] if nm.endswith(".#ft") else nm
    return nm, joaat_lower(stem), at_hash64(stem), doff


def index_geometry_rpf(
    rpf_path: str,
    start_offset: int = 0,
    max_mb: int = 0,
    sample_regions: int = 0,
    region_kb: int = 512,
    needed_h32: Optional[set] = None,
    needed_h64: Optional[set] = None,
) -> Tuple[Dict[int, Tuple[str, int, int, str]], Dict[int, Tuple[str, int, int, str]], Dict[str, int]]:
    """
    Scan an RPF9 archive (or window) for .ydr, .ydd, and .yft geometry resources.
    Returns (by_h32, by_h64, counts) where values are (kind, rpf_offset, sub_index_or_doff, name).
    """
    by_h32: Dict[int, Tuple[str, int, int, str]] = {}
    by_h64: Dict[int, Tuple[str, int, int, str]] = {}
    counts = {"ydr": 0, "ydd": 0, "ydd_entries": 0, "yft": 0}
    seen_offs: set = set()

    with open(rpf_path, "rb") as fh:
        for base, buf in iter_rpf_windows(rpf_path, start_offset=start_offset, max_mb=max_mb,
                                          sample_regions=sample_regions, region_kb=region_kb):
            blen = len(buf)
            for rel in range(0, blen - 32, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                off = base + rel
                if off in seen_offs:
                    continue
                try:
                    v0 = zlib.decompressobj().decompress(buf[rel + 16 : min(blen, rel + 16 + 131072)])
                except Exception:
                    continue
                if len(v0) < 0x40:
                    continue
                if len(v0) >= 0x50 and v0[0x10:0x14] == b"0DRP":
                    continue

                ydr = _quick_check_ydr(v0)
                if ydr:
                    nm, h32, h64, _ = ydr
                    counts["ydr"] += 1
                    seen_offs.add(off)
                    if needed_h32 is None or h32 in needed_h32 or (needed_h64 and h64 in needed_h64):
                        by_h32.setdefault(h32, ("ydr", off, 0, nm))
                        by_h64.setdefault(h64, ("ydr", off, 0, nm))
                    continue

                ydd = _quick_check_ydd(v0)
                if ydd:
                    counts["ydd"] += 1
                    seen_offs.add(off)
                    vfull = v0
                    if len(v0) % 0x10000 == 0:
                        vf, _ = read_rsc(fh, off, read_phys=False)
                        if vf:
                            vfull = vf
                            ydd = _quick_check_ydd(vfull) or ydd
                    for di, (dh, doff) in enumerate(ydd):
                        counts["ydd_entries"] += 1
                        nm = ""
                        if doff + 0xB0 <= len(vfull):
                            np = struct.unpack_from("<Q", vfull, doff + 0xA8)[0]
                            if is_vptr(np):
                                nm = read_cstr(vfull, voff(np))
                        stem = nm[:-4] if nm.endswith(".#dr") else nm
                        h64 = at_hash64(stem) if stem else 0
                        if needed_h32 is None or dh in needed_h32 or (needed_h64 and h64 in needed_h64):
                            by_h32.setdefault(dh, ("ydd", off, di, nm or f"ydd_{di}"))
                            if h64:
                                by_h64.setdefault(h64, ("ydd", off, di, nm or f"ydd_{di}"))
                    continue

                yft = _quick_check_yft(v0)
                if yft:
                    nm, h32, h64, _doff = yft
                    counts["yft"] += 1
                    seen_offs.add(off)
                    if needed_h32 is None or h32 in needed_h32 or (needed_h64 and h64 in needed_h64):
                        by_h32.setdefault(h32, ("yft", off, 0, nm))
                        by_h64.setdefault(h64, ("yft", off, 0, nm))

    return by_h32, by_h64, counts


def load_resolved_drawable(fh, kind: str, off: int, sub_idx: int, lod_index: int = 0) -> Optional[Dict[str, Any]]:
    virt, phys = read_rsc(fh, off, read_phys=True)
    if not virt or not phys:
        return None
    if kind == "ydr":
        return parse_rmc_drawable_geom(virt, phys, 0, lod_index=lod_index)
    if kind == "ydd":
        ents = _quick_check_ydd(virt)
        if not ents or sub_idx < 0 or sub_idx >= len(ents):
            return None
        return parse_rmc_drawable_geom(virt, phys, ents[sub_idx][1], lod_index=lod_index)
    if kind == "yft":
        if len(virt) < 0x30:
            return None
        dptr = struct.unpack_from("<Q", virt, 0x18)[0]
        if not is_vptr(dptr):
            return None
        return parse_rmc_drawable_geom(virt, phys, voff(dptr), lod_index=lod_index)
    return None


# ---------------------------------------------------------------------------
# TTDB (.ttpf) & textures.rpf (.ytd) Indexers (for link-stats)
# ---------------------------------------------------------------------------

def index_ttdb_hashes(game_dir: str) -> Tuple[set, int]:
    p1 = glob.glob(os.path.join(game_dir, "data", "ttdb", "**", "*.ttpf"), recursive=True)
    p2 = glob.glob(os.path.join(game_dir, "pack", "*", "data", "ttdb", "**", "*.ttpf"), recursive=True)
    paths = sorted(set(p1 + p2))
    h64_set: set = set()
    for p in paths:
        with open(p, "rb") as f:
            magic, _cc, _ul, _fh, blk_cnt, _res = struct.unpack("<4sIIIII", f.read(24))
            if magic != b"RDS5":
                continue
            f.seek(blk_cnt * 0x100)
            em, _ev, cnt, _ex = struct.unpack("<4sIII", f.read(16))
            if em != b"ETPF" or cnt == 0:
                continue
            f.seek(blk_cnt * 0x100 + 16 + cnt * 16)
            hs1 = struct.unpack(f"<{cnt}Q", f.read(cnt * 8))
            h64_set.update(hs1)
    return h64_set, len(paths)


def index_textures_rpf_ytd(rpf_path: str) -> Tuple[set, set, int, int]:
    """Scan textures.rpf for all pgDictionary<grcTexture> (.ytd) names -> (h32_set, h64_set, ytd_cnt, tex_cnt)."""
    if not os.path.isfile(rpf_path):
        return set(), set(), 0, 0
    with open(rpf_path, "rb") as f:
        data = f.read()
    h32_set: set = set()
    h64_set: set = set()
    ytds = 0
    tot = 0
    n = len(data)
    for off in range(0x1000, n - 0x20, 0x1000):
        if data[off : off + 16] != b"\x00" * 16 or data[off + 16 : off + 18] != b"\x78\xda":
            continue
        dobj = zlib.decompressobj()
        try:
            virt = dobj.decompress(data[off + 16 : min(n, off + 16 + 262144)])
        except Exception:
            continue
        if len(virt) < 0x40:
            continue
        vt, pmap = struct.unpack_from("<QQ", virt, 0x00)
        if vt != 0 or not is_vptr(pmap):
            continue
        h_ptr, h_cnt, _ = struct.unpack_from("<QHH", virt, 0x20)
        t_ptr, t_cnt, _ = struct.unpack_from("<QHH", virt, 0x30)
        if not (is_vptr(h_ptr) and is_vptr(t_ptr)) or t_cnt == 0 or t_cnt != h_cnt or t_cnt > 4096:
            continue
        t_off = voff(t_ptr)
        if t_off + t_cnt * 8 > len(virt):
            continue
        names = []
        valid = True
        for i in range(t_cnt):
            ep = struct.unpack_from("<Q", virt, t_off + i * 8)[0]
            if not is_vptr(ep):
                valid = False
                break
            eo = voff(ep)
            if eo + 0x70 > len(virt):
                valid = False
                break
            np = struct.unpack_from("<Q", virt, eo + 0x30)[0]
            if not is_vptr(np):
                valid = False
                break
            no = voff(np)
            nm = read_cstr(virt, no + 8) or read_cstr(virt, no)
            if not nm:
                valid = False
                break
            names.append(nm)
        if valid and names:
            ytds += 1
            for nm in names:
                tot += 1
                h32_set.add(joaat_lower(nm))
                h64_set.add(at_hash64(nm))
    return h32_set, h64_set, ytds, tot


# ---------------------------------------------------------------------------
# Multi-Entity glTF 2.0 / GLB Scene Builder & Validator
# ---------------------------------------------------------------------------

def rage_quat_to_gltf(rot: Tuple[float, float, float, float]) -> List[float]:
    """
    Convert RAGE 9 CEntityDef.rotation (inverse/conjugate quaternion) to glTF 2.0 unit quaternion.
    Empirically verified on rotated single-entity .ymap blocks (0.25m conj vs 12.63m forward error).
    """
    qx, qy, qz, qw = rot
    if not all(math.isfinite(c) for c in (qx, qy, qz, qw)):
        return [0.0, 0.0, 0.0, 1.0]
    ql = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if ql < 1e-8:
        return [0.0, 0.0, 0.0, 1.0]
    return [-qx / ql, -qy / ql, -qz / ql, qw / ql]


class GltfSceneBuilder:
    """Builds a multi-node, instanced-mesh glTF 2.0 scene with optional portal quads & AABB wireframes."""

    def __init__(self, scene_name: str):
        self.scene_name = scene_name
        self.bin_buf = bytearray()
        self.buffer_views: List[Dict[str, Any]] = []
        self.accessors: List[Dict[str, Any]] = []
        self.materials: List[Dict[str, Any]] = []
        self.meshes: List[Dict[str, Any]] = []
        self.nodes: List[Dict[str, Any]] = []
        self.scene_nodes: List[int] = []
        self._mat_cache: Dict[str, int] = {}

    def _append_bytes(self, raw: bytes, target: Optional[int] = None) -> int:
        pad = align4(len(self.bin_buf)) - len(self.bin_buf)
        if pad:
            self.bin_buf.extend(b"\x00" * pad)
        off = len(self.bin_buf)
        self.bin_buf.extend(raw)
        bv: Dict[str, Any] = {"buffer": 0, "byteOffset": off, "byteLength": len(raw)}
        if target is not None:
            bv["target"] = target
        idx = len(self.buffer_views)
        self.buffer_views.append(bv)
        return idx

    def _add_accessor(self, bv_idx: int, comp_type: int, count: int, acc_type: str,
                      min_v=None, max_v=None) -> int:
        acc: Dict[str, Any] = {
            "bufferView": bv_idx,
            "byteOffset": 0,
            "componentType": comp_type,
            "count": count,
            "type": acc_type,
        }
        if min_v is not None:
            acc["min"] = min_v
        if max_v is not None:
            acc["max"] = max_v
        idx = len(self.accessors)
        self.accessors.append(acc)
        return idx

    def add_material(self, name: str, base_color: List[float], double_sided: bool = False,
                     alpha_mode: Optional[str] = None, extras: Optional[Dict[str, Any]] = None) -> int:
        if name in self._mat_cache and extras is None:
            return self._mat_cache[name]
        mat: Dict[str, Any] = {
            "name": name,
            "pbrMetallicRoughness": {
                "baseColorFactor": base_color,
                "metallicFactor": 0.0,
                "roughnessFactor": 0.8,
            },
        }
        if double_sided:
            mat["doubleSided"] = True
        if alpha_mode:
            mat["alphaMode"] = alpha_mode
        if extras:
            mat["extras"] = extras
        idx = len(self.materials)
        self.materials.append(mat)
        if extras is None:
            self._mat_cache[name] = idx
        return idx

    def add_drawable_mesh(self, drw: Dict[str, Any]) -> Optional[int]:
        """Add an rmcDrawable as a reusable glTF mesh (instanced across entity nodes)."""
        sh_mat_map: Dict[int, int] = {}
        shaders = drw.get("shaders") or []
        if shaders:
            for sh in shaders:
                mi = self.add_material(
                    f"{drw['name']}_shd{sh['index']}_{sh['shader_hash']}",
                    [0.78, 0.78, 0.78, 1.0],
                    extras={"rageShaderHash": sh["shader_hash"], "rageTextures": sh["textures"]},
                )
                sh_mat_map[sh["index"]] = mi
        default_mat = self.add_material("default_world_mat", [0.78, 0.78, 0.78, 1.0])

        primitives = []
        for g in drw["geoms"]:
            positions = g["positions"]
            triangles = g["triangles"]
            if not positions or not triangles:
                continue
            nv = len(positions)
            flat_idx = [i for tri in triangles for i in tri]
            if nv <= 65535:
                ib_raw = struct.pack(f"<{len(flat_idx)}H", *flat_idx)
                ib_comp = 5123
            else:
                ib_raw = struct.pack(f"<{len(flat_idx)}I", *flat_idx)
                ib_comp = 5125
            ib_bv = self._append_bytes(ib_raw, target=34963)
            ib_acc = self._add_accessor(ib_bv, ib_comp, len(flat_idx), "SCALAR",
                                        min_v=[min(flat_idx)], max_v=[max(flat_idx)])

            pos_raw = bytearray(nv * 12)
            pmin = [1e30, 1e30, 1e30]
            pmax = [-1e30, -1e30, -1e30]
            for i, (x, y, z) in enumerate(positions):
                struct.pack_into("<3f", pos_raw, i * 12, x, y, z)
                if x < pmin[0]: pmin[0] = x
                if y < pmin[1]: pmin[1] = y
                if z < pmin[2]: pmin[2] = z
                if x > pmax[0]: pmax[0] = x
                if y > pmax[1]: pmax[1] = y
                if z > pmax[2]: pmax[2] = z
            pos_bv = self._append_bytes(bytes(pos_raw), target=34962)
            pos_acc = self._add_accessor(pos_bv, 5126, nv, "VEC3", min_v=pmin, max_v=pmax)
            attrs = {"POSITION": pos_acc}

            if g.get("normals"):
                nrm_raw = bytearray(nv * 12)
                for i, (nx, ny, nz) in enumerate(g["normals"]):
                    struct.pack_into("<3f", nrm_raw, i * 12, nx, ny, nz)
                nrm_bv = self._append_bytes(bytes(nrm_raw), target=34962)
                attrs["NORMAL"] = self._add_accessor(nrm_bv, 5126, nv, "VEC3")

            if g.get("uv0"):
                uv_raw = bytearray(nv * 8)
                for i, (u, v) in enumerate(g["uv0"]):
                    struct.pack_into("<2f", uv_raw, i * 8, u, v)
                uv_bv = self._append_bytes(bytes(uv_raw), target=34962)
                attrs["TEXCOORD_0"] = self._add_accessor(uv_bv, 5126, nv, "VEC2")

            mat_idx = sh_mat_map.get(g.get("shader_index", 0), default_mat)
            primitives.append({"attributes": attrs, "indices": ib_acc, "material": mat_idx, "mode": 4})

        if not primitives:
            return None
        mesh_idx = len(self.meshes)
        self.meshes.append({"name": drw["name"], "primitives": primitives})
        return mesh_idx

    def add_quad_mesh(self, name: str, corners: List[Tuple[float, float, float]], mat_idx: int) -> Optional[int]:
        """Add a portal quad (3+ corners, triangulated as fan) as a glTF TRIANGLES mesh."""
        if len(corners) < 3:
            return None
        nv = len(corners)
        tris = []
        for i in range(1, nv - 1):
            tris.extend([0, i, i + 1])
        pos_raw = bytearray(nv * 12)
        pmin = [1e30, 1e30, 1e30]
        pmax = [-1e30, -1e30, -1e30]
        for i, (x, y, z) in enumerate(corners):
            struct.pack_into("<3f", pos_raw, i * 12, x, y, z)
            pmin[0] = min(pmin[0], x); pmin[1] = min(pmin[1], y); pmin[2] = min(pmin[2], z)
            pmax[0] = max(pmax[0], x); pmax[1] = max(pmax[1], y); pmax[2] = max(pmax[2], z)
        pos_bv = self._append_bytes(bytes(pos_raw), target=34962)
        pos_acc = self._add_accessor(pos_bv, 5126, nv, "VEC3", min_v=pmin, max_v=pmax)
        ib_raw = struct.pack(f"<{len(tris)}H", *tris)
        ib_bv = self._append_bytes(ib_raw, target=34963)
        ib_acc = self._add_accessor(ib_bv, 5123, len(tris), "SCALAR", min_v=[min(tris)], max_v=[max(tris)])
        mesh_idx = len(self.meshes)
        self.meshes.append({
            "name": name,
            "primitives": [{"attributes": {"POSITION": pos_acc}, "indices": ib_acc, "material": mat_idx, "mode": 4}],
        })
        return mesh_idx

    def add_aabb_wireframe_mesh(self, name: str, bmin: Tuple[float, float, float],
                                bmax: Tuple[float, float, float], mat_idx: int) -> int:
        """Add a 12-edge AABB wireframe as a glTF LINES (mode=1) mesh."""
        x0, y0, z0 = bmin
        x1, y1, z1 = bmax
        verts = [
            (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
        ]
        edges = [
            0, 1, 1, 2, 2, 3, 3, 0,
            4, 5, 5, 6, 6, 7, 7, 4,
            0, 4, 1, 5, 2, 6, 3, 7,
        ]
        pos_raw = bytearray(8 * 12)
        for i, (x, y, z) in enumerate(verts):
            struct.pack_into("<3f", pos_raw, i * 12, x, y, z)
        pos_bv = self._append_bytes(bytes(pos_raw), target=34962)
        pos_acc = self._add_accessor(pos_bv, 5126, 8, "VEC3", min_v=[min(x0, x1), min(y0, y1), min(z0, z1)],
                                     max_v=[max(x0, x1), max(y0, y1), max(z0, z1)])
        ib_raw = struct.pack(f"<{len(edges)}H", *edges)
        ib_bv = self._append_bytes(ib_raw, target=34963)
        ib_acc = self._add_accessor(ib_bv, 5123, len(edges), "SCALAR", min_v=[0], max_v=[7])
        mesh_idx = len(self.meshes)
        self.meshes.append({
            "name": name,
            "primitives": [{"attributes": {"POSITION": pos_acc}, "indices": ib_acc, "material": mat_idx, "mode": 1}],
        })
        return mesh_idx

    def add_node(self, name: str, mesh: Optional[int] = None, translation=None, rotation=None,
                 scale=None, children: Optional[List[int]] = None, extras: Optional[Dict[str, Any]] = None,
                 is_root: bool = False) -> int:
        node: Dict[str, Any] = {"name": name}
        if mesh is not None:
            node["mesh"] = mesh
        if translation is not None:
            node["translation"] = [float(x) for x in translation]
        if rotation is not None:
            node["rotation"] = [float(x) for x in rotation]
        if scale is not None:
            node["scale"] = [float(x) for x in scale]
        if children:
            node["children"] = children
        if extras:
            node["extras"] = extras
        idx = len(self.nodes)
        self.nodes.append(node)
        if is_root:
            self.scene_nodes.append(idx)
        return idx

    def finalize(self, scene_extras: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], bytes]:
        pad = align4(len(self.bin_buf)) - len(self.bin_buf)
        if pad:
            self.bin_buf.extend(b"\x00" * pad)
        scene_obj: Dict[str, Any] = {"name": self.scene_name, "nodes": self.scene_nodes}
        if scene_extras:
            scene_obj["extras"] = scene_extras
        gltf: Dict[str, Any] = {
            "asset": {
                "version": "2.0",
                "generator": "gta6-modding scene_export.py (RAGE 9 native Z-up)",
            },
            "scene": 0,
            "scenes": [scene_obj],
            "nodes": self.nodes,
            "meshes": self.meshes,
            "materials": self.materials,
            "accessors": self.accessors,
            "bufferViews": self.buffer_views,
            "buffers": [{"byteLength": len(self.bin_buf)}],
        }
        return gltf, bytes(self.bin_buf)


def write_glb(gltf: Dict[str, Any], bin_bytes: bytes, out_path: str) -> None:
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    j_pad = align4(len(json_bytes)) - len(json_bytes)
    if j_pad:
        json_bytes += b" " * j_pad
    b_pad = align4(len(bin_bytes)) - len(bin_bytes)
    if b_pad:
        bin_bytes += b"\x00" * b_pad
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    with open(out_path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total_len))
        f.write(struct.pack("<I4s", len(json_bytes), b"JSON"))
        f.write(json_bytes)
        f.write(struct.pack("<I4s", len(bin_bytes), b"BIN\x00"))
        f.write(bin_bytes)


def validate_glb(path: str) -> Tuple[bool, Dict[str, Any]]:
    """Validate an exported multi-node glTF 2.0 .glb file (TRIANGLES + LINES + node transforms)."""
    errors: List[str] = []
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) < 28:
        return False, {"errors": ["GLB too small"]}
    magic, ver, total_len = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF" or ver != 2 or total_len != len(raw):
        errors.append(f"Invalid GLB header: magic={magic!r}, ver={ver}, len={total_len} vs {len(raw)}")
    jlen, jtype = struct.unpack_from("<I4s", raw, 12)
    if jtype != b"JSON" or jlen % 4 != 0:
        errors.append("Invalid JSON chunk")
    gltf = json.loads(raw[20 : 20 + jlen].decode("utf-8"))
    boff = 20 + jlen
    blen, btype = struct.unpack_from("<I4s", raw, boff)
    if btype != b"BIN\x00" or blen % 4 != 0:
        errors.append("Invalid BIN chunk")
    bin_bytes = raw[boff + 8 : boff + 8 + blen]

    bvs = gltf.get("bufferViews", [])
    accs = gltf.get("accessors", [])

    def read_acc(idx: int):
        acc = accs[idx]
        bv = bvs[acc["bufferView"]]
        off = bv["byteOffset"] + acc.get("byteOffset", 0)
        cnt = acc["count"]
        comp = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}[acc["componentType"]]
        ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
        stride = struct.calcsize(f"<{ncomp}{comp}")
        return [struct.unpack_from(f"<{ncomp}{comp}", bin_bytes, off + i * stride) for i in range(cnt)]

    total_verts = 0
    total_tris = 0
    total_lines = 0
    max_norm_err = 0.0
    max_quat_err = 0.0
    oob_idx = 0
    mesh_bounds: List[Tuple[List[float], List[float]]] = []

    for mesh in gltf.get("meshes", []):
        mmin = [1e30, 1e30, 1e30]
        mmax = [-1e30, -1e30, -1e30]
        for prim in mesh.get("primitives", []):
            mode = prim.get("mode", 4)
            attrs = prim["attributes"]
            pos = read_acc(attrs["POSITION"])
            nv = len(pos)
            total_verts += nv
            pacc = accs[attrs["POSITION"]]
            for k in range(3):
                if not (math.isfinite(pacc["min"][k]) and math.isfinite(pacc["max"][k])):
                    errors.append("Non-finite POSITION min/max")
                mmin[k] = min(mmin[k], pacc["min"][k])
                mmax[k] = max(mmax[k], pacc["max"][k])
            idxs = [x[0] for x in read_acc(prim["indices"])]
            if mode == 4:
                total_tris += len(idxs) // 3
            elif mode == 1:
                total_lines += len(idxs) // 2
            for ix in idxs:
                if ix >= nv:
                    oob_idx += 1
            if "NORMAL" in attrs:
                for nx, ny, nz in read_acc(attrs["NORMAL"]):
                    l = math.sqrt(nx * nx + ny * ny + nz * nz)
                    max_norm_err = max(max_norm_err, abs(l - 1.0))
        mesh_bounds.append((mmin, mmax))

    # Validate node transforms & compute approximate world-space bounding box of placed nodes
    scene_min = [1e30, 1e30, 1e30]
    scene_max = [-1e30, -1e30, -1e30]
    placed_mesh_nodes = 0
    for nd in gltf.get("nodes", []):
        if "rotation" in nd:
            qx, qy, qz, qw = nd["rotation"]
            ql = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
            max_quat_err = max(max_quat_err, abs(ql - 1.0))
        if "mesh" in nd:
            mi = nd["mesh"]
            if mi < 0 or mi >= len(mesh_bounds):
                errors.append(f"Invalid mesh ref {mi}")
                continue
            placed_mesh_nodes += 1
            t = nd.get("translation", [0.0, 0.0, 0.0])
            s = nd.get("scale", [1.0, 1.0, 1.0])
            q = nd.get("rotation", [0.0, 0.0, 0.0, 1.0])
            bmin, bmax = mesh_bounds[mi]
            for cx in (bmin[0] * s[0], bmax[0] * s[0]):
                for cy in (bmin[1] * s[1], bmax[1] * s[1]):
                    for cz in (bmin[2] * s[2], bmax[2] * s[2]):
                        qx, qy, qz, qw = q
                        tx = 2.0 * (qy * cz - qz * cy)
                        ty = 2.0 * (qz * cx - qx * cz)
                        tz = 2.0 * (qx * cy - qy * cx)
                        wx = cx + qw * tx + (qy * tz - qz * ty) + t[0]
                        wy = cy + qw * ty + (qz * tx - qx * tz) + t[1]
                        wz = cz + qw * tz + (qx * ty - qy * tx) + t[2]
                        scene_min[0] = min(scene_min[0], wx); scene_max[0] = max(scene_max[0], wx)
                        scene_min[1] = min(scene_min[1], wy); scene_max[1] = max(scene_max[1], wy)
                        scene_min[2] = min(scene_min[2], wz); scene_max[2] = max(scene_max[2], wz)

    if oob_idx:
        errors.append(f"OOB indices: {oob_idx}")
    if max_norm_err > 1e-3:
        errors.append(f"Normal error too high: {max_norm_err}")
    if max_quat_err > 1e-3:
        errors.append(f"Quaternion error too high: {max_quat_err}")

    return (len(errors) == 0), {
        "errors": errors,
        "file_bytes": len(raw),
        "nodes": len(gltf.get("nodes", [])),
        "placed_mesh_nodes": placed_mesh_nodes,
        "unique_meshes": len(gltf.get("meshes", [])),
        "materials": len(gltf.get("materials", [])),
        "verts": total_verts,
        "tris": total_tris,
        "lines": total_lines,
        "max_norm_err": max_norm_err,
        "max_quat_err": max_quat_err,
        "scene_min": [round(x, 3) for x in scene_min] if placed_mesh_nodes else [0, 0, 0],
        "scene_max": [round(x, 3) for x in scene_max] if placed_mesh_nodes else [0, 0, 0],
    }


# ---------------------------------------------------------------------------
# CLI Subcommands
# ---------------------------------------------------------------------------

def cmd_mlo_scan(args: argparse.Namespace) -> int:
    start_off = parse_int(args.start_offset) if args.start_offset else 0
    mlo_archs: List[Dict[str, Any]] = []
    mlo_insts: List[Dict[str, Any]] = []
    seen_offs: set = set()

    with open(args.rpf, "rb") as fh:
        for base, buf in iter_rpf_windows(args.rpf, start_offset=start_off, max_mb=args.max_mb,
                                          sample_regions=args.sample_regions, region_kb=args.region_kb):
            blen = len(buf)
            for rel in range(0, blen - 32, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                off = base + rel
                if off in seen_offs:
                    continue
                try:
                    v0 = zlib.decompressobj().decompress(buf[rel + 16 : min(blen, rel + 16 + 65536)])
                except Exception:
                    continue
                if len(v0) < 0x50 or v0[0x10:0x14] != b"0DRP":
                    continue
                full = read_0drp_virtual(fh, off)
                if not full:
                    continue
                hdr = parse_0drp_header(full)
                if not hdr:
                    continue
                seen_offs.add(off)

                if hdr["root_hash"] == HASH_CMAPTYPES and HASH_CMLOARCHETYPEDEF in hdr["struct_sizes"]:
                    yt = parse_ytyp_0drp(full, parse_mlos=True)
                    if yt:
                        for mi, m in enumerate(yt["mlos"]):
                            mlo_archs.append({
                                "ytyp_offset": off,
                                "mlo_index": mi,
                                "name32": m["name32"],
                                "asset_h64": m["asset_h64"],
                                "entities": len(m["entities"]),
                                "rooms": len(m["rooms"]),
                                "portals": len(m["portals"]),
                                "entity_sets": len(m["entity_sets"]),
                                "timecycle_mods": len(m["timecycle_modifiers"]),
                            })
                elif hdr["root_hash"] == HASH_CMAPDATA and HASH_CMLOINSTANCEDEF in hdr["struct_sizes"]:
                    ym = parse_ymap_0drp(full)
                    if ym:
                        for inst in ym["mlo_instances"]:
                            ext = inst.get("mlo_instance", {})
                            mlo_insts.append({
                                "ymap_offset": off,
                                "arch_name32": inst["arch_name32"],
                                "arch_h64": inst["arch_h64"],
                                "pos": inst["pos"],
                                "num_exit_portals": ext.get("num_exit_portals", 0),
                                "default_entity_sets": len(ext.get("default_entity_sets", [])),
                            })

    print(f"=== RAGE 9 MLO Scan: {args.rpf} ===")
    print(f"  CMloArchetypeDef found : {len(mlo_archs):,}")
    if mlo_archs:
        print(
            f"    Totals: {sum(m['entities'] for m in mlo_archs):,} embedded entities, "
            f"{sum(m['rooms'] for m in mlo_archs):,} rooms, "
            f"{sum(m['portals'] for m in mlo_archs):,} portals, "
            f"{sum(m['entity_sets'] for m in mlo_archs):,} entity sets, "
            f"{sum(m['timecycle_mods'] for m in mlo_archs):,} timeCycleModifiers"
        )
        for m in mlo_archs[: args.limit]:
            print(
                f"    YTYP 0x{m['ytyp_offset']:09X} [mlo={m['mlo_index']:2d}] "
                f"name32=0x{m['name32']:08X} h64=0x{m['asset_h64']:016X} "
                f"ent={m['entities']:4d} rooms={m['rooms']:2d} portals={m['portals']:3d} "
                f"esets={m['entity_sets']:2d} tcm={m['timecycle_mods']}"
            )
    print(f"  CMloInstanceDef found  : {len(mlo_insts):,}")
    for inst in mlo_insts[: args.limit]:
        p = inst["pos"]
        print(
            f"    YMAP 0x{inst['ymap_offset']:09X} arch32=0x{inst['arch_name32']:08X} "
            f"arch64=0x{inst['arch_h64']:016X} pos=({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}) "
            f"exits={inst['num_exit_portals']} defSets={inst['default_entity_sets']}"
        )
    return 0


def cmd_mlo_inspect(args: argparse.Namespace) -> int:
    off = parse_int(args.offset)
    with open(args.rpf, "rb") as f:
        virt = read_0drp_virtual(f, off)
    if not virt:
        sys.exit(f"Error: no valid 0DRP resource at 0x{off:X}")
    hdr = parse_0drp_header(virt)
    if not hdr:
        sys.exit(f"Error: failed to parse 0DRP header at 0x{off:X}")

    if hdr["root_hash"] == HASH_CMAPTYPES:
        yt = parse_ytyp_0drp(virt, parse_mlos=True)
        if not yt or not yt["mlos"]:
            sys.exit(f"Error: YTYP at 0x{off:X} contains no CMloArchetypeDef")
        idx = args.mlo_index
        if idx < 0 or idx >= len(yt["mlos"]):
            sys.exit(f"Error: --mlo-index {idx} out of range (0..{len(yt['mlos'])-1})")
        m = yt["mlos"][idx]
        print(f"=== CMloArchetypeDef (YTYP @ 0x{off:X}, mlo_index={idx}/{len(yt['mlos'])}) ===")
        print(f"  name32=0x{m['name32']:08X}  asset_h64=0x{m['asset_h64']:016X}  mloFlags=0x{m['mlo_flags']:08X}")
        print(f"  bbMin={tuple(round(x,3) for x in m['bb_min'])}  bbMax={tuple(round(x,3) for x in m['bb_max'])}")
        print(
            f"  Counts: entities={len(m['entities'])}, rooms={len(m['rooms'])}, "
            f"portals={len(m['portals'])}, entitySets={len(m['entity_sets'])}, "
            f"timeCycleModifiers={len(m['timecycle_modifiers'])}"
        )
        print(f"\n  Rooms ({len(m['rooms'])}):")
        for r in m["rooms"]:
            tag = " [LIMBO]" if r["is_limbo"] else ""
            print(
                f"    Room[{r['index']:2d}] name32=0x{r['name32']:08X}{tag}  "
                f"bb=({r['bb_min'][0]:.2f},{r['bb_min'][1]:.2f},{r['bb_min'][2]:.2f}).."
                f"({r['bb_max'][0]:.2f},{r['bb_max'][1]:.2f},{r['bb_max'][2]:.2f})  "
                f"blend={r['blend']:.2f} tc1=0x{r['timecycle_name32']:08X} "
                f"flags=0x{r['flags']:X} portals={r['portal_count']} floor={r['floor_id']} "
                f"extDepth={r['exterior_visibility_depth']} att={len(r['attached_objects'])} subVols={r['sub_volume_count']}"
            )
        print(f"\n  Portals ({len(m['portals'])}):")
        for p in m["portals"]:
            qm = p["metrics"]
            ex = " [EXIT]" if p["is_exit"] else ""
            print(
                f"    Portal[{p['index']:2d}] {p['room_from']:2d}->{p['room_to']:2d}{ex}  "
                f"flags=0x{p['flags']:04X} mpri={p['mirror_priority']} opac={p['opacity']} "
                f"aud=0x{p['audio_occlusion']:X} corners={len(p['corners'])} "
                f"dim={qm['width']:.2f}x{qm['height']:.2f}m planarity={qm['planarity_err']:.5f}m "
                f"att={len(p['attached_objects'])}"
            )
        if m["entity_sets"]:
            print(f"\n  Entity Sets ({len(m['entity_sets'])}):")
            for es in m["entity_sets"]:
                print(
                    f"    EntitySet[{es['index']:2d}] name32=0x{es['name32']:08X}  "
                    f"locations={len(es['locations'])}  entities={len(es['entities'])}"
                )
        if args.json:
            with open(args.json, "w", encoding="utf-8") as wf:
                json.dump(m, wf, indent=2)
            print(f"\n  Wrote JSON -> {args.json}")
        return 0

    if hdr["root_hash"] == HASH_CMAPDATA:
        ym = parse_ymap_0drp(virt)
        if not ym or not ym["mlo_instances"]:
            sys.exit(f"Error: YMAP at 0x{off:X} contains no CMloInstanceDef")
        print(f"=== CMloInstanceDef(s) in YMAP @ 0x{off:X} ({len(ym['mlo_instances'])} found) ===")
        for inst in ym["mlo_instances"]:
            ext = inst.get("mlo_instance", {})
            print(f"  Instance[ent={inst['index']}]: arch32=0x{inst['arch_name32']:08X} arch64=0x{inst['arch_h64']:016X}")
            print(f"    pos={tuple(round(x,3) for x in inst['pos'])}  rot={tuple(round(x,4) for x in inst['rot'])}")
            print(
                f"    groupId={ext.get('group_id')} floorId={ext.get('floor_id')} "
                f"numExitPortals={ext.get('num_exit_portals')} "
                f"defaultEntitySets={[hex(x) for x in ext.get('default_entity_sets', [])]}"
            )
        return 0

    sys.exit(f"Error: 0DRP at 0x{off:X} has root 0x{hdr['root_hash']:08X} (expected CMapTypes or CMapData)")


def cmd_link_stats(args: argparse.Namespace) -> int:
    print(f"Indexing TTDB (.ttpf) in {args.game_dir}...")
    ttdb_h64, n_ttpf = index_ttdb_hashes(args.game_dir)
    print(f"  TTDB: {len(ttdb_h64):,} unique atHash64 across {n_ttpf} .ttpf files")

    tex_rpf = os.path.join(args.game_dir, "textures.rpf")
    print(f"Indexing textures.rpf (.ytd fallback)...")
    ytd_h32, ytd_h64, n_ytd, n_ytd_tex = index_textures_rpf_ytd(tex_rpf)
    print(f"  textures.rpf: {n_ytd:,} YTDs, {n_ytd_tex:,} textures ({len(ytd_h32):,} unique)")

    start_off = parse_int(args.start_offset) if args.start_offset else 0
    ytyps, ymaps = [], []
    ydr_32, ydr_64 = set(), set()
    ydd_32, ydd_64 = set(), set()
    yft_32, yft_64 = set(), set()
    all_trefs: List[Tuple[int, int]] = []
    n_ydr = n_ydd = n_ydd_e = n_yft = 0
    seen: set = set()

    print(f"Scanning {args.rpf}...")
    with open(args.rpf, "rb") as fh:
        for base, buf in iter_rpf_windows(args.rpf, start_offset=start_off, max_mb=args.max_mb,
                                          sample_regions=args.sample_regions, region_kb=args.region_kb):
            blen = len(buf)
            for rel in range(0, blen - 32, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                off = base + rel
                if off in seen:
                    continue
                try:
                    v0 = zlib.decompressobj().decompress(buf[rel + 16 : min(blen, rel + 16 + 131072)])
                except Exception:
                    continue
                if len(v0) < 0x40:
                    continue

                if len(v0) >= 0x50 and v0[0x10:0x14] == b"0DRP":
                    full = read_0drp_virtual(fh, off)
                    if not full:
                        continue
                    hdr = parse_0drp_header(full)
                    if not hdr:
                        continue
                    seen.add(off)
                    if hdr["root_hash"] == HASH_CMAPTYPES:
                        yt = parse_ytyp_0drp(full, parse_mlos=False)
                        if yt:
                            ytyps.append(yt)
                    elif hdr["root_hash"] == HASH_CMAPDATA:
                        ym = parse_ymap_0drp(full)
                        if ym:
                            ymaps.append(ym)
                    continue

                ydr = _quick_check_ydr(v0)
                if ydr:
                    _nm, h32, h64, sg_ptr = ydr
                    n_ydr += 1
                    seen.add(off)
                    ydr_32.add(h32); ydr_64.add(h64)
                    _, _, trefs = parse_shader_group_refs(v0, sg_ptr)
                    all_trefs.extend(trefs)
                    continue

                ydd = _quick_check_ydd(v0)
                if ydd:
                    n_ydd += 1
                    seen.add(off)
                    vfull = v0
                    if len(v0) % 0x10000 == 0:
                        vf, _ = read_rsc(fh, off, read_phys=False)
                        if vf:
                            vfull = vf
                            ydd = _quick_check_ydd(vfull) or ydd
                    for dh, doff in ydd:
                        n_ydd_e += 1
                        ydd_32.add(dh)
                        if doff + 0xB0 <= len(vfull):
                            np = struct.unpack_from("<Q", vfull, doff + 0xA8)[0]
                            nm = read_cstr(vfull, voff(np)) if is_vptr(np) else ""
                            stem = nm[:-4] if nm.endswith(".#dr") else nm
                            if stem:
                                ydd_64.add(at_hash64(stem))
                            sg_p = struct.unpack_from("<Q", vfull, doff + 0x10)[0]
                            _, _, trefs = parse_shader_group_refs(vfull, sg_p)
                            all_trefs.extend(trefs)
                    continue

                yft = _quick_check_yft(v0)
                if yft:
                    _nm, h32, h64, doff = yft
                    n_yft += 1
                    seen.add(off)
                    yft_32.add(h32); yft_64.add(h64)
                    vfull = v0
                    if len(v0) % 0x10000 == 0:
                        vf, _ = read_rsc(fh, off, read_phys=False)
                        if vf:
                            vfull = vf
                    if doff + 0x20 <= len(vfull):
                        sg_p = struct.unpack_from("<Q", vfull, doff + 0x10)[0]
                        _, _, trefs = parse_shader_group_refs(vfull, sg_p)
                        all_trefs.extend(trefs)

    all_32 = ydr_32 | ydd_32 | yft_32
    all_64 = ydr_64 | ydd_64 | yft_64
    tot_arch = sum(len(y["archetypes"]) for y in ytyps)
    tot_ent = sum(len(y["entities"]) for y in ymaps)

    arch_ydr = sum(1 for y in ytyps for a in y["archetypes"] if a["name32"] in ydr_32 or a["asset_h64"] in ydr_64)
    arch_ydd = sum(1 for y in ytyps for a in y["archetypes"] if a["name32"] in ydd_32 or a["asset_h64"] in ydd_64)
    arch_yft = sum(1 for y in ytyps for a in y["archetypes"] if a["name32"] in yft_32 or a["asset_h64"] in yft_64)
    arch_any = sum(1 for y in ytyps for a in y["archetypes"] if a["name32"] in all_32 or a["asset_h64"] in all_64)

    ent_ydr = sum(1 for y in ymaps for e in y["entities"] if e["arch_name32"] in ydr_32 or e["arch_h64"] in ydr_64)
    ent_any = sum(1 for y in ymaps for e in y["entities"] if e["arch_name32"] in all_32 or e["arch_h64"] in all_64)

    hit_ttdb = sum(1 for h64, _ in all_trefs if h64 in ttdb_h64)
    hit_ytd_only = sum(1 for h64, h32 in all_trefs if h64 not in ttdb_h64 and (h64 in ytd_h64 or h32 in ytd_h32))
    hit_comb = hit_ttdb + hit_ytd_only

    print(f"\n=== Extended World Linkage Stats ({os.path.basename(args.rpf)}) ===")
    print(f"  Resources  : YTYP={len(ytyps):,} ({tot_arch:,} arch), YMAP={len(ymaps):,} ({tot_ent:,} ent), YDR={n_ydr:,}, YDD={n_ydd:,} ({n_ydd_e:,} entries), YFT={n_yft:,}")
    if tot_arch:
        print(f"  YTYP->Geom : YDR={arch_ydr:,} ({100*arch_ydr/tot_arch:.1f}%), YDD={arch_ydd:,} ({100*arch_ydd/tot_arch:.1f}%), YFT={arch_yft:,} ({100*arch_yft/tot_arch:.1f}%), COMBINED={arch_any:,}/{tot_arch:,} ({100*arch_any/tot_arch:.1f}%)")
    if tot_ent:
        print(f"  YMAP->Geom : YDR={ent_ydr:,} ({100*ent_ydr/tot_ent:.1f}%), COMBINED={ent_any:,}/{tot_ent:,} ({100*ent_any/tot_ent:.1f}%)")
    if all_trefs:
        print(f"  TexRefs    : total={len(all_trefs):,}, TTDB={hit_ttdb:,} ({100*hit_ttdb/len(all_trefs):.1f}%), YTD_fallback={hit_ytd_only:,} ({100*hit_ytd_only/len(all_trefs):.1f}%), COMBINED={hit_comb:,}/{len(all_trefs):,} ({100*hit_comb/len(all_trefs):.1f}%)")
    return 0


def cmd_export_ymap(args: argparse.Namespace) -> int:
    ymap_off = parse_int(args.ymap_offset)
    geom_rpf = args.geom_rpf or args.rpf
    geom_start = parse_int(args.geom_start) if args.geom_start else 0

    with open(args.rpf, "rb") as f:
        virt = read_0drp_virtual(f, ymap_off)
    if not virt:
        sys.exit(f"Error: no valid 0DRP at 0x{ymap_off:X}")
    ym = parse_ymap_0drp(virt)
    if not ym:
        sys.exit(f"Error: 0DRP at 0x{ymap_off:X} is not CMapData")

    entities = ym["entities"][: args.max_entities] if args.max_entities > 0 else ym["entities"]
    needed_32 = {e["arch_name32"] for e in entities}
    needed_64 = {e["arch_h64"] for e in entities if e["arch_h64"]}

    print(f"YMAP @ 0x{ymap_off:X} (name32=0x{ym['name32']:08X}): {len(entities)} entities ({len(needed_32)} unique archetypes)")
    print(f"Indexing geometry (.ydr/.ydd/.yft) in {geom_rpf}...")
    by_h32, by_h64, gcnt = index_geometry_rpf(
        geom_rpf, start_offset=geom_start, max_mb=args.geom_mb,
        needed_h32=needed_32, needed_h64=needed_64,
    )
    print(f"  Scanned {gcnt['ydr']} YDRs, {gcnt['ydd']} YDDs ({gcnt['ydd_entries']} entries), {gcnt['yft']} YFTs -> matched {len(by_h32)} archetypes")

    # Resolve entities
    resolved_ents = []
    for e in entities:
        ref = by_h32.get(e["arch_name32"]) or by_h64.get(e["arch_h64"])
        if ref:
            resolved_ents.append((e, ref))
    if not resolved_ents:
        sys.exit("Error: 0 entities resolved to geometry in the scanned RPF/window.")

    # Compute centering origin
    if args.world_coords:
        origin = (0.0, 0.0, 0.0)
    else:
        cx = sum(e["pos"][0] for e, _ in resolved_ents) / len(resolved_ents)
        cy = sum(e["pos"][1] for e, _ in resolved_ents) / len(resolved_ents)
        cz = sum(e["pos"][2] for e, _ in resolved_ents) / len(resolved_ents)
        origin = (cx, cy, cz)

    builder = GltfSceneBuilder(f"ymap_0x{ym['name32']:08X}")
    mesh_cache: Dict[Tuple[str, int, int], Optional[int]] = {}
    kind_counts = Counter()
    placed_children: List[int] = []

    with open(geom_rpf, "rb") as fh_g:
        for e, ref in resolved_ents:
            kind, goff, sub_idx, nm = ref
            key = (kind, goff, sub_idx)
            if key not in mesh_cache:
                drw = load_resolved_drawable(fh_g, kind, goff, sub_idx, lod_index=args.lod)
                mesh_cache[key] = builder.add_drawable_mesh(drw) if drw else None
            midx = mesh_cache[key]
            if midx is None:
                continue
            kind_counts[kind] += 1
            px, py, pz = e["pos"]
            trn = [px - origin[0], py - origin[1], pz - origin[2]]
            rot = rage_quat_to_gltf(e["rot"])
            scl = [e["scale_xy"], e["scale_xy"], e["scale_z"]]
            nidx = builder.add_node(
                f"ent_{e['index']}_{nm}",
                mesh=midx,
                translation=trn,
                rotation=rot,
                scale=scl,
                extras={
                    "entityIndex": e["index"],
                    "archName32": f"0x{e['arch_name32']:08X}",
                    "geomKind": kind,
                    "lodDist": round(e["lod_dist"], 2),
                },
            )
            placed_children.append(nidx)

    builder.add_node(
        f"ymap_root_0x{ym['name32']:08X}",
        children=placed_children,
        is_root=True,
        extras={
            "ymapOffset": f"0x{ymap_off:X}",
            "ymapName32": f"0x{ym['name32']:08X}",
            "worldOriginOffset": [round(x, 4) for x in origin],
            "totalEntities": len(entities),
            "placedEntities": len(placed_children),
        },
    )

    gltf, bin_bytes = builder.finalize()
    write_glb(gltf, bin_bytes, args.out)
    ok, rep = validate_glb(args.out)
    status = "VALID" if ok else f"FAILED ({rep['errors']})"
    print(
        f"Exported YMAP -> {args.out} [{status}]\n"
        f"  Placed: {len(placed_children)}/{len(entities)} entities ({dict(kind_counts)}), "
        f"{rep['unique_meshes']} unique instanced meshes, origin={[round(x,2) for x in origin]}\n"
        f"  GLB   : {rep['file_bytes']:,} B, verts={rep['verts']:,}, tris={rep['tris']:,}, "
        f"mats={rep['materials']}, norm_err={rep['max_norm_err']:.2e}, quat_err={rep['max_quat_err']:.2e}\n"
        f"  Bounds: {rep['scene_min']} .. {rep['scene_max']}"
    )
    return 0 if ok else 1


def cmd_export_mlo(args: argparse.Namespace) -> int:
    ytyp_off = parse_int(args.ytyp_offset)
    geom_rpf = args.geom_rpf or args.rpf
    geom_start = parse_int(args.geom_start) if args.geom_start else 0

    with open(args.rpf, "rb") as f:
        virt = read_0drp_virtual(f, ytyp_off)
    if not virt:
        sys.exit(f"Error: no valid 0DRP at 0x{ytyp_off:X}")
    yt = parse_ytyp_0drp(virt, parse_mlos=True)
    if not yt or not yt["mlos"]:
        sys.exit(f"Error: YTYP at 0x{ytyp_off:X} has no CMloArchetypeDef")
    if args.mlo_index < 0 or args.mlo_index >= len(yt["mlos"]):
        sys.exit(f"Error: --mlo-index {args.mlo_index} out of range (0..{len(yt['mlos'])-1})")

    mlo = yt["mlos"][args.mlo_index]
    entities = list(mlo["entities"])
    if args.include_entity_sets:
        for es in mlo["entity_sets"]:
            for e in es["entities"]:
                e_copy = dict(e)
                e_copy["entity_set"] = es["name32"]
                entities.append(e_copy)

    needed_32 = {e["arch_name32"] for e in entities}
    needed_64 = {e["arch_h64"] for e in entities if e["arch_h64"]}

    print(
        f"MLO @ YTYP 0x{ytyp_off:X}[{args.mlo_index}] (name32=0x{mlo['name32']:08X}): "
        f"{len(entities)} entities ({len(needed_32)} unique), {len(mlo['rooms'])} rooms, {len(mlo['portals'])} portals"
    )

    by_h32: Dict[int, Tuple[str, int, int, str]] = {}
    by_h64: Dict[int, Tuple[str, int, int, str]] = {}
    if not args.no_geometry:
        print(f"Indexing geometry (.ydr/.ydd/.yft) in {geom_rpf} (start=0x{geom_start:X}, max_mb={args.geom_mb})...")
        by_h32, by_h64, gcnt = index_geometry_rpf(
            geom_rpf, start_offset=geom_start, max_mb=args.geom_mb,
            needed_h32=needed_32, needed_h64=needed_64,
        )
        print(f"  Scanned {gcnt['ydr']} YDRs, {gcnt['ydd']} YDDs, {gcnt['yft']} YFTs -> matched {len(by_h32)} archetypes")

    builder = GltfSceneBuilder(f"mlo_0x{mlo['name32']:08X}")
    root_children: List[int] = []

    # 1. Resolved interior entities
    ent_nodes: List[int] = []
    mesh_cache: Dict[Tuple[str, int, int], Optional[int]] = {}
    kind_counts = Counter()
    if by_h32 or by_h64:
        with open(geom_rpf, "rb") as fh_g:
            for idx, e in enumerate(entities):
                ref = by_h32.get(e["arch_name32"]) or by_h64.get(e["arch_h64"])
                if not ref:
                    continue
                kind, goff, sub_idx, nm = ref
                key = (kind, goff, sub_idx)
                if key not in mesh_cache:
                    drw = load_resolved_drawable(fh_g, kind, goff, sub_idx, lod_index=args.lod)
                    mesh_cache[key] = builder.add_drawable_mesh(drw) if drw else None
                midx = mesh_cache[key]
                if midx is None:
                    continue
                kind_counts[kind] += 1
                ent_nodes.append(builder.add_node(
                    f"mlo_ent_{idx}_{nm}",
                    mesh=midx,
                    translation=list(e["pos"]),
                    rotation=rage_quat_to_gltf(e["rot"]),
                    scale=[e["scale_xy"], e["scale_xy"], e["scale_z"]],
                    extras={"archName32": f"0x{e['arch_name32']:08X}", "geomKind": kind},
                ))
    if ent_nodes:
        root_children.append(builder.add_node("MLO_Entities", children=ent_nodes))

    # 2. Portal quads (TRIANGLES, double-sided translucent)
    portal_nodes: List[int] = []
    if not args.no_portals and mlo["portals"]:
        mat_int = builder.add_material("mlo_portal_interior", [0.1, 0.85, 1.0, 0.35], double_sided=True, alpha_mode="BLEND")
        mat_ext = builder.add_material("mlo_portal_exit", [1.0, 0.5, 0.1, 0.40], double_sided=True, alpha_mode="BLEND")
        for p in mlo["portals"]:
            if len(p["corners"]) < 3:
                continue
            mat_i = mat_ext if p["is_exit"] else mat_int
            midx = builder.add_quad_mesh(f"portal_{p['index']}_{p['room_from']}to{p['room_to']}", p["corners"], mat_i)
            if midx is not None:
                portal_nodes.append(builder.add_node(
                    f"portal_{p['index']}_r{p['room_from']}_to_r{p['room_to']}",
                    mesh=midx,
                    extras={
                        "portalIndex": p["index"],
                        "roomFrom": p["room_from"],
                        "roomTo": p["room_to"],
                        "isExit": p["is_exit"],
                        "flags": f"0x{p['flags']:X}",
                        "planarityErrM": round(p["metrics"]["planarity_err"], 6),
                    },
                ))
    if portal_nodes:
        root_children.append(builder.add_node("MLO_Portals", children=portal_nodes))

    # 3. Room AABB wireframes (LINES)
    room_nodes: List[int] = []
    if not args.no_rooms and mlo["rooms"]:
        mat_limbo = builder.add_material("mlo_room_limbo_aabb", [1.0, 0.2, 0.2, 1.0])
        mat_room = builder.add_material("mlo_room_aabb", [0.2, 1.0, 0.3, 1.0])
        for r in mlo["rooms"]:
            mat_i = mat_limbo if r["is_limbo"] else mat_room
            midx = builder.add_aabb_wireframe_mesh(f"room_{r['index']}_aabb", r["bb_min"], r["bb_max"], mat_i)
            room_nodes.append(builder.add_node(
                f"room_{r['index']}_0x{r['name32']:08X}",
                mesh=midx,
                extras={
                    "roomIndex": r["index"],
                    "roomName32": f"0x{r['name32']:08X}",
                    "isLimbo": r["is_limbo"],
                    "portalCount": r["portal_count"],
                    "floorId": r["floor_id"],
                    "attachedEntities": len(r["attached_objects"]),
                },
            ))
    if room_nodes:
        root_children.append(builder.add_node("MLO_RoomAABBs", children=room_nodes))

    if not root_children:
        sys.exit("Error: nothing to export (0 entities, 0 portals, 0 rooms).")

    builder.add_node(
        f"MLO_Root_0x{mlo['name32']:08X}",
        children=root_children,
        is_root=True,
        extras={
            "ytypOffset": f"0x{ytyp_off:X}",
            "mloIndex": args.mlo_index,
            "mloName32": f"0x{mlo['name32']:08X}",
            "resolvedEntities": len(ent_nodes),
            "totalEntities": len(entities),
            "portalQuads": len(portal_nodes),
            "roomAABBs": len(room_nodes),
        },
    )

    gltf, bin_bytes = builder.finalize()
    write_glb(gltf, bin_bytes, args.out)
    ok, rep = validate_glb(args.out)
    status = "VALID" if ok else f"FAILED ({rep['errors']})"
    print(
        f"Exported MLO -> {args.out} [{status}]\n"
        f"  Entities: {len(ent_nodes)}/{len(entities)} ({dict(kind_counts)}), "
        f"Portals: {len(portal_nodes)} quads, Rooms: {len(room_nodes)} AABBs\n"
        f"  GLB     : {rep['file_bytes']:,} B, meshes={rep['unique_meshes']}, verts={rep['verts']:,}, "
        f"tris={rep['tris']:,}, lines={rep['lines']:,}, norm_err={rep['max_norm_err']:.2e}, quat_err={rep['max_quat_err']:.2e}\n"
        f"  Bounds  : {rep['scene_min']} .. {rep['scene_max']}"
    )
    return 0 if ok else 1


def _stem_off(rpf: str, offset: str) -> str:
    return f"{os.path.splitext(os.path.basename(rpf))[0]}_{parse_int(offset):X}"


def default_export_path(args: argparse.Namespace) -> str:
    """Default --out for export-ymap / export-mlo and bare --json for mlo-inspect.

    export-ymap : D:\\GTA6-work\\scene_export\\<archive>_<YMAP OFFSET>.glb
    export-mlo  : D:\\GTA6-work\\scene_export\\<archive>_<YTYP OFFSET>[_m<mlo-index>].glb
    mlo-inspect : D:\\GTA6-work\\scene_export\\<archive>_<OFFSET>[_m<mlo-index>].json
    """
    if args.cmd == "export-ymap":
        name, ext = _stem_off(args.rpf, args.ymap_offset), "glb"
    elif args.cmd == "export-mlo":
        name, ext = _stem_off(args.rpf, args.ytyp_offset), "glb"
    else:
        name, ext = _stem_off(args.rpf, args.offset), "json"
    if getattr(args, "mlo_index", 0):
        name += f"_m{args.mlo_index}"
    return gta6_paths.default_out_dir(TOOL, f"{name}.{ext}")


def resolve_paths(args: argparse.Namespace) -> None:
    """Fill path defaults after parsing: archives under --game-dir, --out / bare --json, read-only guard."""
    gd = args.game_dir
    args.rpf = gta6_paths.resolve_archive(args.rpf, gd, DEFAULT_RPF_REL[args.cmd])
    if getattr(args, "geom_rpf", None):
        args.geom_rpf = gta6_paths.resolve_archive(args.geom_rpf, gd, "")
    if args.cmd in ("export-ymap", "export-mlo"):
        if not args.out:
            args.out = default_export_path(args)
        gta6_paths.check_out_path(args.out, gd)
    elif args.cmd == "mlo-inspect" and args.json is not None:
        if args.json == "":  # bare --json
            args.json = default_export_path(args)
        gta6_paths.ensure_parent_dir(args.json, gd)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="GTA VI (RAGE 9) MLO Interior Inspector, Extended World Linker & Multi-Entity glTF 2.0 Scene Exporter"
    )
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def rpf_arg(p: argparse.ArgumentParser, cmd: str, what: str = "RPF9 archive") -> None:
        p.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_RPF_REL[cmd], what))

    def glb_out_help(suffix: str) -> str:
        return "Output .glb path (default: " + gta6_paths.default_out_dir(TOOL, f"<archive>_<OFFSET>{suffix}.glb") + ")"

    p_ms = sub.add_parser("mlo-scan", help="Scan RPF9 for CMloArchetypeDef (.ytyp) and CMloInstanceDef (.ymap)")
    rpf_arg(p_ms, "mlo-scan")
    p_ms.add_argument("--start-offset", default=None, help="Start byte offset (hex/dec)")
    p_ms.add_argument("--max-mb", type=int, default=0, help="Max MB to scan from start-offset (0 = full)")
    p_ms.add_argument("--sample-regions", type=int, default=0, help="Sample N evenly spaced regions instead of linear scan")
    p_ms.add_argument("--region-kb", type=int, default=512, help="Region size in KB when sampling")
    p_ms.add_argument("--limit", type=int, default=20, help="Max items to display")
    gta6_paths.add_game_dir_arg(p_ms, suppress=True)
    p_ms.set_defaults(func=cmd_mlo_scan)

    p_mi = sub.add_parser("mlo-inspect", help="Inspect a CMloArchetypeDef (.ytyp) or CMloInstanceDef (.ymap)")
    rpf_arg(p_mi, "mlo-inspect")
    p_mi.add_argument("--offset", required=True, help="0DRP offset in archive (hex/dec)")
    p_mi.add_argument("--mlo-index", type=int, default=0, help="0-based index of CMloArchetypeDef in .ytyp")
    p_mi.add_argument("--json", nargs="?", const="", default=None, metavar="PATH",
                      help="Optional JSON output path (bare flag: "
                           + gta6_paths.default_out_dir(TOOL, "<archive>_<OFFSET>[_m<mlo-index>].json") + ")")
    gta6_paths.add_game_dir_arg(p_mi, suppress=True)
    p_mi.set_defaults(func=cmd_mlo_inspect)

    p_ls = sub.add_parser("link-stats", help="Measure extended .ydr/.ydd/.yft geometry + .ttpf/.ytd texture linkage")
    rpf_arg(p_ls, "link-stats")
    gta6_paths.add_game_dir_arg(p_ls, suppress=True)  # also the .ttpf / textures.rpf root
    p_ls.add_argument("--start-offset", default=None, help="Start byte offset (hex/dec)")
    p_ls.add_argument("--max-mb", type=int, default=0, help="Max MB to scan (0 = full)")
    p_ls.add_argument("--sample-regions", type=int, default=0, help="Sample N regions (0 = linear)")
    p_ls.add_argument("--region-kb", type=int, default=512, help="Region size in KB when sampling")
    p_ls.set_defaults(func=cmd_link_stats)

    p_ey = sub.add_parser("export-ymap", help="Export a .ymap (CMapData) block to a validated multi-entity .glb scene")
    rpf_arg(p_ey, "export-ymap", "RPF9 containing the .ymap")
    p_ey.add_argument("--ymap-offset", required=True, help="0DRP offset of the .ymap (hex/dec)")
    p_ey.add_argument("--out", default=None, metavar="PATH", help=glb_out_help(""))
    p_ey.add_argument("--geom-rpf", default=None, help="Optional separate RPF9 for geometry lookup (defaults to rpf)")
    p_ey.add_argument("--geom-start", default=None, help="Optional geometry scan start offset (hex/dec)")
    p_ey.add_argument("--geom-mb", type=int, default=0, help="Optional geometry scan window in MB (0 = full)")
    p_ey.add_argument("--lod", type=int, default=0, help="LOD level (default 0)")
    p_ey.add_argument("--max-entities", type=int, default=0, help="Limit placed entities (0 = all)")
    p_ey.add_argument("--world-coords", action="store_true", help="Preserve raw world coordinates instead of centering around block centroid")
    gta6_paths.add_game_dir_arg(p_ey, suppress=True)
    p_ey.set_defaults(func=cmd_export_ymap)

    p_em = sub.add_parser("export-mlo", help="Export a CMloArchetypeDef interior (entities + portal quads + room AABBs) to .glb")
    rpf_arg(p_em, "export-mlo", "RPF9 containing the .ytyp")
    p_em.add_argument("--ytyp-offset", required=True, help="0DRP offset of the .ytyp (hex/dec)")
    p_em.add_argument("--out", default=None, metavar="PATH", help=glb_out_help("[_m<mlo-index>]"))
    p_em.add_argument("--mlo-index", type=int, default=0, help="0-based index of CMloArchetypeDef in .ytyp")
    p_em.add_argument("--geom-rpf", default=None, help="Optional separate RPF9 for geometry lookup (defaults to rpf)")
    p_em.add_argument("--geom-start", default=None, help="Optional geometry scan start offset (hex/dec)")
    p_em.add_argument("--geom-mb", type=int, default=0, help="Optional geometry scan window in MB (0 = full)")
    p_em.add_argument("--lod", type=int, default=0, help="LOD level (default 0)")
    p_em.add_argument("--include-entity-sets", action="store_true", help="Also include entities from CMloEntitySets")
    p_em.add_argument("--no-geometry", action="store_true", help="Export only portal quads and room AABBs")
    p_em.add_argument("--no-portals", action="store_true", help="Omit portal quad meshes")
    p_em.add_argument("--no-rooms", action="store_true", help="Omit room AABB wireframe meshes")
    gta6_paths.add_game_dir_arg(p_em, suppress=True)
    p_em.set_defaults(func=cmd_export_mlo)

    args = ap.parse_args()
    resolve_paths(args)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
