#!/usr/bin/env python3
"""
shader_link.py - GTA VI (Xbox Series X|S / RAGE 9) Shader & Material Pipeline Linker.

Standalone, zero-dependency Python 3 CLI (`python -B`) that cross-links:
  1. `shaders.rpf` (`SGD5` / DXBC-wrapped SM 6.6 DXIL `NOBC` + `PSV0` + `SFI0` + `ISG1`/`OSG1` + `PRIV`),
  2. `game_scarlett_master.exe` `.rdata` shader technique families (`ped_*`, `standard_*`, `water_*`,
     `weapon_*`, `deepsurface_*`, `vfx_*`, `deferred_*`, `tiled_*`, `bvh_*`, `postfx_*`, etc.),
  3. `grmShader` material blocks in `.ydr`/`.ydd`/`.yft` drawables (`levels.rpf`, `packs.rpf`)
     with JOAAT hash resolution and multi-layer PBR parameter-block profiling.

Read-only asset/metadata analysis only. No DRM/encryption key extraction or disassembly.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import struct
import sys
import zlib
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

# ---------------------------------------------------------------------------
# Constants & DirectX / RAGE 9 Enums
# ---------------------------------------------------------------------------

SHADERS_REL = "shaders.rpf"
EXE_REL = "game_scarlett_master.exe"
SHADER_MARKER = b"\xe7\xdc\x0d\x00"
_M32 = 0xFFFFFFFF

DXIL_STAGE_NAMES: Dict[int, str] = {
    0: "ps_6_6",
    1: "vs_6_6",
    2: "gs_6_6",
    3: "hs_6_6",
    4: "ds_6_6",
    5: "cs_6_6",
    6: "lib_6_6",
    13: "ms_6_6",
    14: "as_6_6",
}

PSV_RES_TYPE_NAMES: Dict[int, str] = {
    0: "Invalid",
    1: "Sampler",
    2: "CBV",
    3: "SRVTyped",
    4: "SRVRaw",
    5: "SRVStructured",
    6: "UAVTyped",
    7: "UAVRaw",
    8: "UAVStructured",
    9: "UAVStructuredWithCounter",
    10: "SRVRawWithCounter",
}

PSV_RES_KIND_NAMES: Dict[int, str] = {
    0: "Invalid",
    1: "Texture1D",
    2: "Texture2D",
    3: "Texture2DMS",
    4: "Texture3D",
    5: "TextureCube",
    6: "Texture1DArray",
    7: "Texture2DArray",
    8: "Texture2DMSArray",
    9: "TextureCubeArray",
    10: "TypedBuffer",
    11: "RawBuffer",
    12: "StructuredBuffer",
    13: "CBuffer",
    14: "Sampler",
    15: "TBuffer",
    16: "RTAccelerationStructure",
    17: "FeedbackTexture2D",
    18: "FeedbackTexture2DArray",
}

SFI0_FEATURE_BITS: Dict[int, str] = {
    0: "DOUBLES",
    1: "CS_4X_RAW_STRUCTURED",
    2: "UAVS_AT_EVERY_STAGE",
    3: "64_UAVS",
    4: "MINIMUM_PRECISION",
    5: "11_1_DOUBLE_EXTENSIONS",
    6: "11_1_SHADER_EXTENSIONS",
    7: "LEVEL_9_COMPARISON_FILTERING",
    8: "TILED_RESOURCES",
    9: "STENCIL_REF",
    10: "INNER_COVERAGE",
    11: "TYPED_UAV_LOAD_ADDITIONAL_FORMATS",
    12: "ROVS",
    13: "VIEWPORT_AND_RT_ARRAY_INDEX",
    14: "WAVE_OPS",
    15: "INT64_OPS",
    16: "VIEW_ID",
    17: "BARYCENTRICS",
    18: "NATIVE_16BIT_OPS",
    19: "SHADING_RATE",
    20: "RAYTRACING_TIER_1_1",
    21: "SAMPLER_FEEDBACK",
    22: "ATOMIC_INT64_TYPED",
    23: "ATOMIC_INT64_GROUPSHARED",
    24: "DERIVATIVES_IN_MESH_AND_AMP",
    25: "RESOURCE_DESCRIPTOR_HEAP_INDEXING",
    26: "SAMPLER_DESCRIPTOR_HEAP_INDEXING",
}

SHADER_FAMILY_PREFIXES: Tuple[str, ...] = (
    "ped_",
    "standard_",
    "water_",
    "weapon_",
    "deepsurface_",
    "vfx_",
    "deferred_",
    "tiled_",
    "bvh_",
    "postfx_",
    "cascadeshadows_",
    "terrain_",
    "road_",
    "river_",
    "sky_",
    "scaleform_",
    "minimap_",
)

KNOWN_SHADER_NAMES: Set[str] = {
    "standard",
    "standard_2lyr",
    "standard_2lyr_ground",
    "standard_2lyr_pxm",
    "standard_alpha",
    "standard_decal",
    "standard_decal_blend",
    "standard_ground",
    "standard_pxm_decal",
    "standard_secmo",
    "standard_vehicle_2lyr_cutout",
    "standard_vehicle_2lyr_decal",
    "standard_vehicle_2lyr_lod",
    "standard_vehicle_alpha",
    "standard_vehicle_emissive_layer",
    "standard_vehicle_glass",
}

KNOWN_SAMPLER_NAMES: Set[str] = {
    "DiffuseTex",
    "DiffuseTex2",
    "BumpTex",
    "SpecularTex",
    "SpecularTex2",
    "TintPaletteTex",
    "DirtDiffuseTex",
    "EmissiveTex",
    "DustTexture",
    "ScratchTexture",
}

KNOWN_CONST_NAMES: Set[str] = {
    "blendOffset",
    "dirtDiffuseIntensity",
    "dirtFactor",
    "dirtBlend",
    "transmission_roughness",
    "dustIntensity",
    "emissiveMultiplier",
    "dirtRoughness",
    "emissiveColorMultiplier",
    "dirtIntensity",
    "translucency",
    "dirtUVBias",
    "specularColor",
    "fresnel",
    "blendIntensity",
    "shadowAlpha",
    "blendSoftness",
    "wrinkleMultiplier",
    "puddleHeightBias",
    "dirtUVScale",
    "eyeWetness",
    "dirtTileScale",
    "tintOverride",
    "bumpiness",
    "puddleMaskScale",
    "specMapIntMask",
}

DEFAULT_MATERIAL_WINDOWS: List[Tuple[str, str, int, int]] = [
    ("levels_static", "levels.rpf", 0x01C5000000, 32 * 1024 * 1024),
    ("levels_cloth", "levels.rpf", 0x046E000000, 32 * 1024 * 1024),
    ("levels_veh", "levels.rpf", 0x10D8000000, 32 * 1024 * 1024),
    ("packs_peds", "packs.rpf", 0x0047000000, 32 * 1024 * 1024),
]

# ---------------------------------------------------------------------------
# Basic Helpers
# ---------------------------------------------------------------------------


def joaat(s: str) -> int:
    """Case-insensitive lowercase 32-bit RAGE atStringHash (JOAAT)."""
    h = 0
    for c in s.lower().encode("utf-8"):
        h = (h + c) & _M32
        h = (h + ((h << 10) & _M32)) & _M32
        h ^= h >> 6
    h = (h + ((h << 3) & _M32)) & _M32
    h ^= h >> 11
    h = (h + ((h << 15) & _M32)) & _M32
    return h


def align16(n: int) -> int:
    return (n + 15) & ~15


def is_virt_ptr(p: int) -> bool:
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


# ---------------------------------------------------------------------------
# PE32+ .rdata String Extractor (Standalone)
# ---------------------------------------------------------------------------


def extract_exe_rdata_strings(exe_path: str, min_len: int = 3) -> Tuple[List[str], Set[str]]:
    """Return (sorted_strings, identifier_tokens) from `.rdata` of a PE32+ executable."""
    with open(exe_path, "rb") as f:
        data = f.read()
    if len(data) < 0x100 or data[:2] != b"MZ":
        raise ValueError(f"Not a valid PE image: {exe_path}")
    lfanew = struct.unpack_from("<I", data, 0x3C)[0]
    if data[lfanew : lfanew + 4] != b"PE\x00\x00":
        raise ValueError(f"Missing PE signature: {exe_path}")
    num_sec = struct.unpack_from("<H", data, lfanew + 6)[0]
    opt_sz = struct.unpack_from("<H", data, lfanew + 20)[0]
    sec_off = lfanew + 24 + opt_sz

    rdata = b""
    for i in range(num_sec):
        sh = data[sec_off + i * 40 : sec_off + (i + 1) * 40]
        sname = sh[:8].rstrip(b"\x00").decode("ascii", "replace")
        if sname == ".rdata":
            _, _, rsize, rptr = struct.unpack_from("<IIII", sh, 8)
            rdata = data[rptr : rptr + rsize]
            break

    pat = re.compile(rb"[\x20-\x7e]{" + str(min_len).encode() + rb",}")
    strs = sorted(set(m.decode("ascii") for m in pat.findall(rdata)))

    tok_re = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,80}")
    tokens: Set[str] = set()
    for s in strs:
        if len(s) <= 96 and " " not in s:
            tokens.add(s)
        for tok in tok_re.findall(s):
            tokens.add(tok)
    return strs, tokens


def extract_exe_shader_families(rdata_strs: Iterable[str]) -> Dict[str, List[str]]:
    families: Dict[str, List[str]] = {}
    str_list = list(rdata_strs)
    for pfx in SHADER_FAMILY_PREFIXES:
        hits = sorted(s for s in str_list if s.startswith(pfx) and re.match(r"^[a-z0-9_]+$", s))
        if hits:
            families[pfx] = hits
    return families


# ---------------------------------------------------------------------------
# SGD5 / DXBC / DXIL / PSV0 / ISG1 / OSG1 / SFI0 Parser
# ---------------------------------------------------------------------------


def iter_sgd5_dxbc(rpf_path: str):
    """Yield dicts for every verified intact SGD5 DXBC shader in `shaders.rpf`."""
    with open(rpf_path, "rb") as f:
        data = f.read()

    n = len(data)
    pos = 0
    while True:
        idx = data.find(SHADER_MARKER, pos)
        if idx == -1:
            break
        pos = idx + 4
        if idx < 8 or idx + 12 > n:
            continue
        csz1 = struct.unpack_from("<I", data, idx - 4)[0]
        csz2, usz = struct.unpack_from("<II", data, idx + 4)
        if csz1 != csz2 or not (16 <= csz1 <= 16 * 1024 * 1024) or usz < csz1:
            continue
        coff = idx + 12
        if coff + csz1 > n:
            continue
        flag = data[idx - 5]
        name_end = idx - 6
        if data[name_end] != 0:
            continue

        name = None
        for back in range(1, 255):
            lp = name_end - back - 1
            if lp >= 0 and data[lp] == back + 1:
                cand = data[name_end - back : name_end]
                if all(32 <= b < 127 for b in cand):
                    name = cand.decode("ascii")
                    break
        if name is None:
            continue

        try:
            dxbc = zlib.decompress(data[coff : coff + csz1], -15)
        except Exception:
            continue
        if len(dxbc) != usz or dxbc[:4] != b"DXBC":
            continue

        yield {
            "offset": idx,
            "flag": flag,
            "name": name,
            "effect": name.split(":", 1)[0] if ":" in name else None,
            "comp_size": csz1,
            "uncomp_size": usz,
            "dxbc": dxbc,
        }


def parse_dxbc_chunks(dxbc: bytes) -> Dict[str, bytes]:
    num_chunks = struct.unpack_from("<I", dxbc, 28)[0]
    chunks: Dict[str, bytes] = {}
    for ci in range(num_chunks):
        ch_off = struct.unpack_from("<I", dxbc, 32 + ci * 4)[0]
        if ch_off + 8 > len(dxbc):
            continue
        fourcc = dxbc[ch_off : ch_off + 4].decode("ascii", "replace")
        ch_sz = struct.unpack_from("<I", dxbc, ch_off + 4)[0]
        chunks[fourcc] = dxbc[ch_off + 8 : ch_off + 8 + ch_sz]
    return chunks


def parse_dxil_header(ch: bytes) -> Dict[str, Any]:
    if len(ch) < 24:
        return {"stage_id": -1, "stage": "unknown", "major": 0, "minor": 0, "nobc": False}
    pv = struct.unpack_from("<I", ch, 0)[0]
    minor = pv & 0xF
    major = (pv >> 4) & 0xF
    ptype = (pv >> 16) & 0xFFFF
    bc_off = struct.unpack_from("<I", ch, 16)[0]
    bc_magic = ch[8 + bc_off : 8 + bc_off + 4] if 8 + bc_off + 4 <= len(ch) else b""
    return {
        "stage_id": ptype,
        "stage": DXIL_STAGE_NAMES.get(ptype, f"stage_{ptype}"),
        "major": major,
        "minor": minor,
        "nobc": b"NOBC" in ch,
        "has_llvm_bc": bc_magic == b"BC\xc0\xde",
    }


def parse_sfi0(ch: bytes) -> Tuple[int, List[str]]:
    if len(ch) < 8:
        return 0, []
    mask = struct.unpack_from("<Q", ch, 0)[0]
    names = [SFI0_FEATURE_BITS.get(b, f"BIT_{b}") for b in range(64) if mask & (1 << b)]
    return mask, names


def parse_sig1(ch: bytes) -> List[Dict[str, Any]]:
    if len(ch) < 8:
        return []
    cnt, _ = struct.unpack_from("<II", ch, 0)
    out: List[Dict[str, Any]] = []
    for i in range(cnt):
        eoff = 8 + i * 32
        if eoff + 32 > len(ch):
            break
        stream, name_off, sem_idx, sys_val, comp_type, reg, mask_rw, min_prec = struct.unpack_from(
            "<8I", ch, eoff
        )
        end = ch.find(b"\x00", name_off)
        sem_name = ch[name_off:end].decode("ascii", "replace") if end > name_off else ""
        out.append(
            {
                "semantic": sem_name,
                "index": sem_idx,
                "register": reg,
                "sys_val": sys_val,
                "stream": stream,
            }
        )
    return out


def parse_psv0(ch: bytes) -> Dict[str, Any]:
    if len(ch) < 8:
        return {"info_size": 0, "stage": -1, "threads": (0, 0, 0), "bindings": []}
    info_sz = struct.unpack_from("<I", ch, 0)[0]
    info = ch[4 : 4 + info_sz]
    stage = info[24] if len(info) > 24 else -1
    threads = struct.unpack_from("<III", info, 36) if len(info) >= 48 else (0, 0, 0)
    off = 4 + info_sz
    bindings: List[Dict[str, Any]] = []
    if off + 4 <= len(ch):
        rcnt = struct.unpack_from("<I", ch, off)[0]
        off += 4
        if rcnt > 0 and off + 4 <= len(ch):
            bsz = struct.unpack_from("<I", ch, off)[0]
            off += 4
            for i in range(rcnt):
                boff = off + i * bsz
                if boff + 16 > len(ch):
                    break
                if bsz >= 24 and boff + 24 <= len(ch):
                    rt, sp, lb, ub, rk, rf = struct.unpack_from("<6I", ch, boff)
                else:
                    rt, sp, lb, ub = struct.unpack_from("<4I", ch, boff)
                    rk, rf = 0, 0
                bindings.append(
                    {
                        "res_type_id": rt,
                        "res_type": PSV_RES_TYPE_NAMES.get(rt, f"Type_{rt}"),
                        "space": sp,
                        "lower": lb,
                        "upper": ub,
                        "res_kind_id": rk,
                        "res_kind": PSV_RES_KIND_NAMES.get(rk, f"Kind_{rk}"),
                        "flags": rf,
                    }
                )
    return {"info_size": info_sz, "stage": stage, "threads": threads, "bindings": bindings}


# ---------------------------------------------------------------------------
# RSC9 & grmShaderGroup Parser (Standalone)
# ---------------------------------------------------------------------------


def _decompress_one_stream(f, offset: int, init_read: int = 512 * 1024, max_read: int = 16 * 1024 * 1024):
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
            return part, len(raw) - len(d.unused_data)
        if len(raw) < read_sz:
            return None, 0
        read_sz *= 4
    return None, 0


def read_rsc_virt(f, base: int, max_virt_chunks: int = 32) -> Optional[bytes]:
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None
    cur = base + 16
    virt = bytearray()
    for _ in range(max_virt_chunks):
        part, comp_len = _decompress_one_stream(f, cur)
        if part is None:
            break
        virt.extend(part)
        cur = align16(cur + comp_len)
        if len(part) % 0x10000 != 0:
            break
    return bytes(virt) if virt else None


def parse_ydd_entries(virt: bytes) -> Optional[List[Tuple[int, int]]]:
    if len(virt) < 0x40:
        return None
    vtable, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vtable != 0 or not is_virt_ptr(pmap) or struct.unpack_from("<Q", virt, 0x10)[0] != 0:
        return None
    h_ptr, h_cnt, _ = struct.unpack_from("<QHH", virt, 0x20)
    d_ptr, d_cnt, _ = struct.unpack_from("<QHH", virt, 0x30)
    if not (is_virt_ptr(h_ptr) and is_virt_ptr(d_ptr)) or d_cnt == 0 or d_cnt != h_cnt or d_cnt > 1024:
        return None
    ho, do = voff(h_ptr), voff(d_ptr)
    if ho + d_cnt * 4 > len(virt) or do + d_cnt * 8 > len(virt):
        return None
    entries: List[Tuple[int, int]] = []
    for i in range(d_cnt):
        h = struct.unpack_from("<I", virt, ho + i * 4)[0]
        ep = struct.unpack_from("<Q", virt, do + i * 8)[0]
        if not is_virt_ptr(ep):
            return None
        entries.append((h, voff(ep)))
    return entries


def parse_shader_group(virt: bytes, sg_off: int) -> Optional[List[Dict[str, Any]]]:
    if sg_off < 0 or sg_off + 0x20 > len(virt):
        return None
    sh_ptr, sh_cnt, _ = struct.unpack_from("<QHH", virt, sg_off + 0x10)
    if not is_virt_ptr(sh_ptr) or sh_cnt == 0 or sh_cnt > 1024:
        return None
    sho = voff(sh_ptr)
    shaders: List[Dict[str, Any]] = []
    for si in range(sh_cnt):
        if sho + si * 8 + 8 > len(virt):
            break
        sp_ptr = struct.unpack_from("<Q", virt, sho + si * 8)[0]
        if not is_virt_ptr(sp_ptr):
            continue
        sp = voff(sp_ptr)
        if sp + 0x40 > len(virt):
            continue
        sh_hash, _ = struct.unpack_from("<II", virt, sp)
        p_cbuf, p_texrefs, _, p_pdesc = struct.unpack_from("<4Q", virt, sp + 0x08)
        p38 = struct.unpack_from("<Q", virt, sp + 0x38)[0]
        param_block_size = (p38 >> 16) & 0xFFFF
        draw_bucket = (p38 >> 32) & 0xFF

        textures: List[Dict[str, Any]] = []
        constants: List[Dict[str, Any]] = []
        if is_virt_ptr(p_pdesc) and voff(p_pdesc) + 8 <= len(virt):
            pdo = voff(p_pdesc)
            tex_cnt = virt[pdo + 1]
            total_params = struct.unpack_from("<H", virt, pdo + 4)[0]
            cbuf_base = (voff(p_cbuf) + 8) if is_virt_ptr(p_cbuf) else None
            for pi in range(total_params):
                eo = pdo + 8 + pi * 8
                if eo + 8 > len(virt):
                    break
                phash, pmeta = struct.unpack_from("<II", virt, eo)
                ptype = pmeta & 0xFF
                if pi < tex_cnt:
                    textures.append({"slot": pi, "hash": phash})
                elif ptype == 0x03:
                    cb_off = (pmeta >> 8) & 0xFFF
                    cb_sz = (pmeta >> 20) & 0xFFF
                    vals = None
                    if cbuf_base is not None and cb_sz in (4, 8, 12, 16) and cbuf_base + cb_off + cb_sz <= len(virt):
                        raw = virt[cbuf_base + cb_off : cbuf_base + cb_off + cb_sz]
                        fs = struct.unpack(f"<{cb_sz // 4}f", raw)
                        if all(math.isfinite(x) and abs(x) < 1e9 for x in fs):
                            vals = [round(x, 4) for x in fs]
                    constants.append({"hash": phash, "offset": cb_off, "size": cb_sz, "values": vals})

        shaders.append(
            {
                "index": si,
                "shader_hash": sh_hash,
                "param_block_size": param_block_size,
                "draw_bucket": draw_bucket,
                "textures": textures,
                "constants": constants,
            }
        )
    return shaders


def extract_drawable_shaders(virt: bytes) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    ydd = parse_ydd_entries(virt)
    if ydd:
        all_sh: List[Dict[str, Any]] = []
        for _, doff in ydd:
            if doff + 0x18 <= len(virt):
                sgp = struct.unpack_from("<Q", virt, doff + 0x10)[0]
                if is_virt_ptr(sgp):
                    shs = parse_shader_group(virt, voff(sgp))
                    if shs:
                        all_sh.extend(shs)
        return ("ydd", all_sh) if all_sh else (None, [])

    if len(virt) >= 0x30:
        sgp = struct.unpack_from("<Q", virt, 0x10)[0]
        if is_virt_ptr(sgp):
            shs = parse_shader_group(virt, voff(sgp))
            if shs:
                return "ydr", shs

    if len(virt) >= 0x30:
        dp = struct.unpack_from("<Q", virt, 0x18)[0]
        if is_virt_ptr(dp) and voff(dp) + 0x18 <= len(virt):
            sgp = struct.unpack_from("<Q", virt, voff(dp) + 0x10)[0]
            if is_virt_ptr(sgp):
                shs = parse_shader_group(virt, voff(sgp))
                if shs:
                    return "yft", shs

    return None, []


def build_joaat_dictionary(shaders_rpf: str, exe_path: Optional[str]) -> Dict[int, Tuple[str, str]]:
    hmap: Dict[int, Tuple[str, str]] = {}

    def add_set(items: Iterable[str], source: str) -> None:
        for s in items:
            h = joaat(s)
            if h not in hmap:
                hmap[h] = (s, source)

    add_set(KNOWN_SHADER_NAMES, "grammar/known")
    add_set(KNOWN_SAMPLER_NAMES, "known_sampler")
    add_set(KNOWN_CONST_NAMES, "known_const")

    if os.path.isfile(shaders_rpf):
        sgd5_effs: Set[str] = set()
        for entry in iter_sgd5_dxbc(shaders_rpf):
            if entry["effect"]:
                sgd5_effs.add(entry["effect"])
        add_set(sgd5_effs, "sgd5_effect")

    if exe_path and os.path.isfile(exe_path):
        _, tokens = extract_exe_rdata_strings(exe_path, min_len=3)
        add_set(tokens, "exe_rdata")

    return hmap


# ---------------------------------------------------------------------------
# Subcommand 1: scan-sgd5
# ---------------------------------------------------------------------------


def cmd_scan_sgd5(args: argparse.Namespace) -> int:
    rpf_path = args.shaders_rpf
    if not os.path.isfile(rpf_path):
        sys.exit(f"Error: shaders.rpf not found at {rpf_path}")

    fsize = os.path.getsize(rpf_path)
    filt = args.filter.lower() if args.filter else ""

    total = 0
    matched = 0
    nobc_cnt = 0
    chunk_counts: Counter = Counter()
    stage_counts: Counter = Counter()
    flag_stage: Counter = Counter()
    sfi0_counts: Counter = Counter()
    effect_counts: Counter = Counter()

    for entry in iter_sgd5_dxbc(rpf_path):
        total += 1
        if filt and filt not in entry["name"].lower():
            continue
        matched += 1
        chunks = parse_dxbc_chunks(entry["dxbc"])
        for cc in chunks:
            chunk_counts[cc] += 1
        dxil = parse_dxil_header(chunks.get("DXIL", b""))
        if dxil["nobc"]:
            nobc_cnt += 1
        stage_counts[dxil["stage"]] += 1
        flag_stage[(f"0x{entry['flag']:02X}", dxil["stage"])] += 1
        _, feats = parse_sfi0(chunks.get("SFI0", b""))
        for ft in feats:
            sfi0_counts[ft] += 1
        effect_counts[entry["effect"] or "<global>"] += 1

    result = {
        "shaders_rpf": rpf_path,
        "file_size_bytes": fsize,
        "total_verified_dxbc": total,
        "matched": matched,
        "nobc_stripped_bitcode": nobc_cnt,
        "chunks": dict(chunk_counts.most_common()),
        "stages": dict(stage_counts.most_common()),
        "flag_x_stage": {f"{fl}:{st}": c for (fl, st), c in flag_stage.most_common()},
        "sfi0_features": dict(sfi0_counts.most_common()),
        "unique_effects": len([k for k in effect_counts if k != "<global>"]),
        "top_effects": effect_counts.most_common(args.top),
    }

    if args.json:
        print(json.dumps(result, indent=2))
        return 0

    print(f"File                 : {rpf_path} ({fsize:,} bytes / {fsize / (1024 * 1024):.2f} MB)")
    print(f"Verified DXBC Shaders: {total:,} (matched: {matched:,}, NOBC stripped: {nobc_cnt:,})")
    print(f"DXBC Chunks          : " + ", ".join(f"{k}={v:,}" for k, v in chunk_counts.most_common()))
    print(f"DXIL Stages (SM 6.6) : " + ", ".join(f"{k}={v:,}" for k, v in stage_counts.most_common()))
    print("\nSGD5 Flag x DXIL Stage:")
    for (fl, st), c in flag_stage.most_common():
        print(f"  flag={fl}  stage={st:<8s}  count={c:5,d}")
    print("\nSFI0 Shader Feature Flags:")
    for ft, c in sfi0_counts.most_common():
        print(f"  {ft:<38s} {c:5,d} ({100.0 * c / max(matched, 1):5.1f}%)")
    print(f"\nTop {args.top} Effect Namespaces ({result['unique_effects']} unique colon-prefixed effects):")
    for eff, c in effect_counts.most_common(args.top):
        print(f"  {eff:<40s} {c:5,d}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 2: dxil-bindings
# ---------------------------------------------------------------------------


def cmd_dxil_bindings(args: argparse.Namespace) -> int:
    rpf_path = args.shaders_rpf
    if not os.path.isfile(rpf_path):
        sys.exit(f"Error: shaders.rpf not found at {rpf_path}")

    eff_filt = args.effect.lower() if args.effect else ""
    stage_filt = args.stage.lower() if args.stage else ""

    shaders_scanned = 0
    shaders_with_bindings = 0
    total_bindings = 0
    res_types: Counter = Counter()
    res_kinds: Counter = Counter()
    space_counts: Counter = Counter()
    space_type_slots: Dict[Tuple[int, str], Counter] = defaultdict(Counter)
    isg_sems: Counter = Counter()
    osg_sems: Counter = Counter()
    samples: List[Dict[str, Any]] = []

    for entry in iter_sgd5_dxbc(rpf_path):
        if eff_filt and eff_filt not in entry["name"].lower():
            continue
        chunks = parse_dxbc_chunks(entry["dxbc"])
        dxil = parse_dxil_header(chunks.get("DXIL", b""))
        if stage_filt and dxil["stage"] != stage_filt:
            continue

        shaders_scanned += 1
        psv = parse_psv0(chunks.get("PSV0", b""))
        isg = parse_sig1(chunks.get("ISG1", b""))
        osg = parse_sig1(chunks.get("OSG1", b""))
        _, feats = parse_sfi0(chunks.get("SFI0", b""))

        if psv["bindings"]:
            shaders_with_bindings += 1
            total_bindings += len(psv["bindings"])
            for b in psv["bindings"]:
                res_types[b["res_type"]] += 1
                res_kinds[b["res_kind"]] += 1
                space_counts[b["space"]] += 1
                slot_lbl = f"{b['lower']}" if b["lower"] == b["upper"] else f"{b['lower']}..{b['upper']}"
                space_type_slots[(b["space"], b["res_type"])][slot_lbl] += 1

        for s in isg:
            isg_sems[f"{s['semantic']}{s['index']}"] += 1
        for s in osg:
            osg_sems[f"{s['semantic']}{s['index']}"] += 1

        if len(samples) < args.limit:
            samples.append(
                {
                    "name": entry["name"],
                    "stage": dxil["stage"],
                    "threads": psv["threads"],
                    "sfi0": feats,
                    "isg1": [f"{s['semantic']}{s['index']}" for s in isg],
                    "osg1": [f"{s['semantic']}{s['index']}" for s in osg],
                    "binding_count": len(psv["bindings"]),
                    "bindings": psv["bindings"][:12],
                }
            )

    summary = {
        "shaders_scanned": shaders_scanned,
        "shaders_with_psv0_bindings": shaders_with_bindings,
        "total_bindings": total_bindings,
        "resource_types": dict(res_types.most_common()),
        "resource_kinds": dict(res_kinds.most_common()),
        "register_spaces": {f"space{k}": v for k, v in sorted(space_counts.items())},
        "top_isg1": isg_sems.most_common(12),
        "top_osg1": osg_sems.most_common(12),
        "samples": samples,
    }

    if args.json:
        print(json.dumps(summary, indent=2))
        return 0

    print(f"Shaders Scanned      : {shaders_scanned:,} (with PSV0 bindings: {shaders_with_bindings:,})")
    print(f"Total PSV0 Bindings  : {total_bindings:,}")
    print("Resource Types       : " + ", ".join(f"{k}={v:,}" for k, v in res_types.most_common()))
    print("Resource Kinds       : " + ", ".join(f"{k}={v:,}" for k, v in res_kinds.most_common()))
    print("\nD3D12 Register Space Architecture (PSV0):")
    for (sp, rt), cnts in sorted(space_type_slots.items()):
        top = ", ".join(f"{slot}({c})" for slot, c in cnts.most_common(5))
        print(f"  space{sp}  {rt:<14s} ({sum(cnts.values()):6,d}): {top}")
    if samples:
        print(f"\nSample Shaders (showing {len(samples)}):")
        for sm in samples:
            print(f"  {sm['name']} [{sm['stage']}] threads={sm['threads']} bindings={sm['binding_count']} sfi0={sm['sfi0']}")
            if sm["bindings"]:
                bstr = ", ".join(
                    f"s{b['space']}:{b['res_type']}({b['lower']})" for b in sm["bindings"][:8]
                )
                print(f"    PSV0: {bstr}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 3: cross-link
# ---------------------------------------------------------------------------


def cmd_cross_link(args: argparse.Namespace) -> int:
    rpf_path = args.shaders_rpf
    exe_path = args.exe
    if not os.path.isfile(rpf_path):
        sys.exit(f"Error: shaders.rpf not found at {rpf_path}")
    if not os.path.isfile(exe_path):
        sys.exit(f"Error: executable not found at {exe_path}")

    rdata_strs, _ = extract_exe_rdata_strings(exe_path, min_len=3)
    rdata_set = set(rdata_strs)
    exe_families = extract_exe_shader_families(rdata_strs)

    effect_stages: Dict[str, Counter] = defaultdict(Counter)
    global_count = 0
    for entry in iter_sgd5_dxbc(rpf_path):
        chunks = parse_dxbc_chunks(entry["dxbc"])
        dxil = parse_dxil_header(chunks.get("DXIL", b""))
        if entry["effect"]:
            effect_stages[entry["effect"]][dxil["stage"]] += 1
        else:
            global_count += 1

    sorted_effs = sorted(effect_stages.keys())
    exact_overlap = sorted(e for e in effect_stages if e in rdata_set)

    rows = []
    for pfx in SHADER_FAMILY_PREFIXES:
        exe_set = set(exe_families.get(pfx, []))
        sgd_effs = {e for e in effect_stages if e.lower().startswith(pfx)}
        ovl = sorted(exe_set & sgd_effs)
        shd_total = sum(sum(effect_stages[e].values()) for e in sgd_effs)
        st_agg: Counter = Counter()
        for e in sgd_effs:
            st_agg += effect_stages[e]
        rows.append(
            {
                "family": pfx,
                "exe_rdata_names": len(exe_set),
                "sgd5_effects": len(sgd_effs),
                "exact_overlap": len(ovl),
                "sgd5_shaders": shd_total,
                "stages": dict(st_agg),
            }
        )

    out = {
        "sgd5_unique_effects": len(effect_stages),
        "sgd5_effect_shaders": sum(sum(c.values()) for c in effect_stages.values()),
        "sgd5_global_shaders": global_count,
        "sgd5_last_alphabetical_effect": sorted_effs[-1] if sorted_effs else None,
        "exact_effect_matches_in_exe_rdata": len(exact_overlap),
        "families": rows,
    }

    if args.json:
        print(json.dumps(out, indent=2))
        return 0

    print(f"SGD5 Colon-Prefixed Effects : {out['sgd5_unique_effects']:,} ({out['sgd5_effect_shaders']:,} shaders; {global_count:,} global)")
    print(f"Last Alphabetical Effect    : {out['sgd5_last_alphabetical_effect']} (post-s* families fall in zero-filled tail)")
    print(f"Exact Matches in .rdata     : {len(exact_overlap):,} / {len(effect_stages):,} ({100.0 * len(exact_overlap) / max(len(effect_stages), 1):.1f}%)")
    print("\nFamily               exe_.rdata  sgd5_effs  exact_ovl  sgd5_shds  stages")
    print("-" * 82)
    for r in rows:
        st_s = " ".join(f"{k}:{v}" for k, v in sorted(r["stages"].items())) or "-"
        print(
            f"{r['family']:<20s} {r['exe_rdata_names']:10d} {r['sgd5_effects']:10d} "
            f"{r['exact_overlap']:10d} {r['sgd5_shaders']:10d}  {st_s}"
        )
    return 0


# ---------------------------------------------------------------------------
# Subcommand 4: material-layers
# ---------------------------------------------------------------------------


def cmd_material_layers(args: argparse.Namespace) -> int:
    hmap = build_joaat_dictionary(args.shaders_rpf, args.exe)

    targets: List[Tuple[str, str, int, int]] = []
    if args.rpf and args.offset is not None:
        targets.append((os.path.basename(args.rpf), args.rpf, int(args.offset, 0), 0))
    else:
        for label, rpf_name, start_off, span in DEFAULT_MATERIAL_WINDOWS:
            full = os.path.join(args.game_dir, rpf_name)
            if os.path.isfile(full):
                targets.append((label, full, start_off, span))

    if not targets:
        sys.exit("Error: no RPF targets found. Pass --rpf/--offset or valid --game-dir.")

    total_sh: Counter = Counter()
    total_sa: Counter = Counter()
    total_cb: Counter = Counter()
    shader_profiles: Dict[int, Dict[str, Any]] = {}
    window_reports = []

    for label, rpf_path, start_off, span in targets:
        sh_occ: Counter = Counter()
        sa_occ: Counter = Counter()
        cb_occ: Counter = Counter()
        kinds: Counter = Counter()
        assets = 0

        with open(rpf_path, "rb") as f:
            if span == 0:
                offsets = [start_off]
            else:
                f.seek(start_off)
                buf = f.read(span)
                offsets = [
                    start_off + rel
                    for rel in range(0, len(buf) - 18, 0x1000)
                    if buf[rel : rel + 16] == b"\x00" * 16
                    and buf[rel + 16] == 0x78
                    and buf[rel + 17] in (0xDA, 0x9C, 0x01)
                ]

            for abs_off in offsets:
                virt = read_rsc_virt(f, abs_off)
                if not virt:
                    continue
                kind, shs = extract_drawable_shaders(virt)
                if not kind or not shs:
                    continue
                assets += 1
                kinds[kind] += 1
                for sh in shs:
                    sh_h = sh["shader_hash"]
                    sh_occ[sh_h] += 1
                    for t in sh["textures"]:
                        sa_occ[t["hash"]] += 1
                    for c in sh["constants"]:
                        cb_occ[c["hash"]] += 1
                    if sh_h not in shader_profiles:
                        shader_profiles[sh_h] = {
                            "name": hmap[sh_h][0] if sh_h in hmap else f"0x{sh_h:08X}",
                            "source": hmap[sh_h][1] if sh_h in hmap else "unresolved",
                            "draw_bucket": sh["draw_bucket"],
                            "param_block_size": sh["param_block_size"],
                            "tex_count": len(sh["textures"]),
                            "const_count": len(sh["constants"]),
                            "resolved_samplers": [hmap[t["hash"]][0] for t in sh["textures"] if t["hash"] in hmap],
                            "resolved_consts": [hmap[c["hash"]][0] for c in sh["constants"] if c["hash"] in hmap],
                        }

        total_sh += sh_occ
        total_sa += sa_occ
        total_cb += cb_occ

        def _rate(cnt: Counter) -> Dict[str, Any]:
            tot = sum(cnt.values())
            res = sum(v for k, v in cnt.items() if k in hmap)
            u_res = sum(1 for k in cnt if k in hmap)
            return {
                "resolved_occ": res,
                "total_occ": tot,
                "occ_pct": round(100.0 * res / max(tot, 1), 1),
                "resolved_unique": u_res,
                "total_unique": len(cnt),
            }

        window_reports.append(
            {
                "label": label,
                "assets": assets,
                "kinds": dict(kinds),
                "shaders": _rate(sh_occ),
                "samplers": _rate(sa_occ),
                "constants": _rate(cb_occ),
            }
        )

    def _agg(cnt: Counter) -> Dict[str, Any]:
        tot = sum(cnt.values())
        res = sum(v for k, v in cnt.items() if k in hmap)
        u_res = sum(1 for k in cnt if k in hmap)
        return {
            "resolved_occ": res,
            "total_occ": tot,
            "occ_pct": round(100.0 * res / max(tot, 1), 1),
            "resolved_unique": u_res,
            "total_unique": len(cnt),
        }

    top_shaders = []
    for sh_h, cnt in total_sh.most_common(args.top):
        prof = shader_profiles[sh_h]
        top_shaders.append({"hash": f"0x{sh_h:08X}", "count": cnt, **prof})

    report = {
        "dictionary_size": len(hmap),
        "windows": window_reports,
        "combined": {
            "shaders": _agg(total_sh),
            "samplers": _agg(total_sa),
            "constants": _agg(total_cb),
        },
        "top_shaders": top_shaders,
    }

    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print(f"JOAAT Dictionary Size: {len(hmap):,} entries")
    for w in window_reports:
        sh = w["shaders"]
        sa = w["samplers"]
        cb = w["constants"]
        print(
            f"  {w['label']:<15s} ({w['assets']:3d} assets {w['kinds']}): "
            f"shaders={sh['occ_pct']:5.1f}% ({sh['resolved_unique']}/{sh['total_unique']}u)  "
            f"samplers={sa['occ_pct']:5.1f}% ({sa['resolved_unique']}/{sa['total_unique']}u)  "
            f"consts={cb['occ_pct']:5.1f}% ({cb['resolved_unique']}/{cb['total_unique']}u)"
        )
    c = report["combined"]
    print(
        f"  {'COMBINED':<15s}              : "
        f"shaders={c['shaders']['occ_pct']:5.1f}% ({c['shaders']['resolved_occ']}/{c['shaders']['total_occ']}, "
        f"{c['shaders']['resolved_unique']}/{c['shaders']['total_unique']}u)  "
        f"samplers={c['samplers']['occ_pct']:5.1f}%  consts={c['constants']['occ_pct']:5.1f}%"
    )

    print(f"\nTop {len(top_shaders)} Material Presets & Parameter-Block Profiles:")
    print("Preset Name                            Count  Bkt  PBlkB  Tex  Cst  Source")
    print("-" * 86)
    for p in top_shaders:
        print(
            f"{p['name']:<38s} {p['count']:5d}  {p['draw_bucket']:3d}  {p['param_block_size']:5d}  "
            f"{p['tex_count']:3d}  {p['const_count']:3d}  {p['source']}"
        )
    return 0


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def resolve_paths(args: argparse.Namespace) -> None:
    """Fill path defaults after parsing: shaders.rpf / exe / --rpf under --game-dir (the tool writes no files)."""
    gd = args.game_dir
    args.shaders_rpf = gta6_paths.resolve_archive(args.shaders_rpf, gd, SHADERS_REL)
    args.exe = gta6_paths.resolve_archive(args.exe, gd, EXE_REL)
    if getattr(args, "rpf", ""):
        args.rpf = gta6_paths.resolve_archive(args.rpf, gd, "")


def _add_input_args(p: argparse.ArgumentParser, suppress: bool) -> None:
    """--game-dir / --shaders-rpf / --exe; on subparsers (suppress=True) they also work after the subcommand."""
    gta6_paths.add_game_dir_arg(p, suppress=suppress)
    dflt = argparse.SUPPRESS if suppress else None
    p.add_argument("--shaders-rpf", default=dflt, help=gta6_paths.archive_help(SHADERS_REL, "shaders.rpf (override)"))
    p.add_argument("--exe", default=dflt, help=gta6_paths.archive_help(EXE_REL, "the game exe (override)"))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="GTA VI (Scarlett / RAGE 9) Shader & Material Pipeline Cross-Linker."
    )
    _add_input_args(ap, suppress=False)

    sub = ap.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan-sgd5", help="Scan SGD5 DXBC/DXIL shaders, stages, SFI0 features, and effects.")
    p_scan.add_argument("--filter", default="", help="Case-insensitive substring filter on shader name")
    p_scan.add_argument("--top", type=int, default=20, help="Number of top effect namespaces to display")
    p_scan.add_argument("--json", action="store_true", help="Output JSON")
    _add_input_args(p_scan, suppress=True)
    p_scan.set_defaults(func=cmd_scan_sgd5)

    p_bind = sub.add_parser("dxil-bindings", help="Inspect PSV0 resource bindings, register spaces, and ISG1/OSG1 signatures.")
    p_bind.add_argument("--effect", default="", help="Substring filter on shader/effect name")
    p_bind.add_argument("--stage", default="", help="Filter by stage (ms_6_6, cs_6_6, ps_6_6, vs_6_6)")
    p_bind.add_argument("--limit", type=int, default=5, help="Sample shaders to print in detail")
    p_bind.add_argument("--json", action="store_true", help="Output JSON")
    _add_input_args(p_bind, suppress=True)
    p_bind.set_defaults(func=cmd_dxil_bindings)

    p_xl = sub.add_parser("cross-link", help="Cross-link shaders.rpf effects with game_scarlett_master.exe .rdata families.")
    p_xl.add_argument("--json", action="store_true", help="Output JSON")
    _add_input_args(p_xl, suppress=True)
    p_xl.set_defaults(func=cmd_cross_link)

    p_mat = sub.add_parser("material-layers", help="Scan grmShader materials in levels.rpf/packs.rpf and report hash resolution & layer profiles.")
    p_mat.add_argument("--rpf", default="", help="Optional single RPF file to inspect with --offset")
    p_mat.add_argument("--offset", default=None, help="Optional hex/dec offset inside --rpf")
    p_mat.add_argument("--top", type=int, default=20, help="Top material presets to display")
    p_mat.add_argument("--json", action="store_true", help="Output JSON")
    _add_input_args(p_mat, suppress=True)
    p_mat.set_defaults(func=cmd_material_layers)

    args = ap.parse_args(argv)
    resolve_paths(args)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
