#!/usr/bin/env python3
"""
pbr_glb_builder.py - RAGE 9 (GTA VI) Tangent-Frame Verifier, Shader Cbuf Inspector & Textured PBR GLB Exporter

Standalone Python 3 (stdlib-only) CLI for RAGE 9 (.ydr / .ydd / .yft) drawables in the game dir
(--game-dir; default: env GTA6_DIR, else D:\\Games\\GTA6):
  - verify-tangents : Quantitatively verify Slot 2 (0x21) Duff-ONB tangents vs UV0 geometric tangents
                      and Slot 11/19 (0x27) R10G10B10A2_UNORM tangents vs UV1/UV3.
  - inspect-shader  : Dump grmShaderGroup samplers, TTDB/YTD linkage, and resolved cbuf parameter blocks.
  - export          : Export fully textured PBR glTF 2.0 (.glb) with POSITION, NORMAL, TANGENT (vec4),
                      Q3.13/f32 UVs, optional skinning, and embedded PNG textures decoded from
                      .ttpf (RDS5/ETPF) and textures.rpf (.ytd) across BC1/BC3/BC4/BC5/BC7/RGBA8.

Zero executables or DLLs are ever touched. Assets & metadata only.
"""

from __future__ import annotations

import argparse
import bisect
import glob
import json
import math
import os
import re
import struct
import sys
import zlib
from typing import Any, Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

TOOL = "pbr_glb_builder"
DEFAULT_REL = "levels.rpf"

# ---------------------------------------------------------------------------
# Alignment, Pointer, String & Hash Helpers
# ---------------------------------------------------------------------------

_M32 = 0xFFFFFFFF
_M64 = 0xFFFFFFFFFFFFFFFF


def align4(n: int) -> int:
    return (n + 3) & ~3


def align16(n: int) -> int:
    return (n + 15) & ~15


def is_virt_ptr(p: int) -> bool:
    return (p >> 28) == 5 and (p >> 32) == 0


def is_phys_ptr(p: int) -> bool:
    return (p >> 28) == 6 and (p >> 32) == 0


def voff(p: int) -> int:
    return p & 0x0FFFFFFF


def poff(p: int) -> int:
    return p & 0x0FFFFFFF


def parse_int(s: str) -> int:
    return int(s, 0)


def safe_filename(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return clean or "unnamed"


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
    """Case-insensitive lowercase 32-bit RAGE atStringHash (JOAAT)."""
    h = 0
    for c in s.lower().encode("utf-8"):
        h = (h + c) & _M32
        h = (h + ((h << 10) & _M32)) & _M32
        h ^= (h >> 6)
    h = (h + ((h << 3) & _M32)) & _M32
    h ^= (h >> 11)
    h = (h + ((h << 15) & _M32)) & _M32
    return h


# ---------------------------------------------------------------------------
# Known RAGE 9 Shader, Sampler & Constant Buffer JOAAT Dictionaries
# ---------------------------------------------------------------------------

KNOWN_SHADER_NAMES: Dict[int, str] = {
    0xBCF03FC1: "standard",
}

KNOWN_SAMPLER_NAMES: Dict[int, str] = {
    0xC8E8C282: "DiffuseTex",
    0x0DF47048: "DiffuseTex2",
    0x1E77BF4C: "BumpTex",
    0xC6F46E79: "SpecularTex",
    0x739E3D0D: "SpecularTex2",
    0x2C8D7182: "TintPaletteTex",
    0x7485DAFB: "DirtDiffuseTex",
    0x8E0D63EE: "EmissiveTex",
}

KNOWN_CONST_NAMES: Dict[int, str] = {
    0x29265D05: "blendOffset",
    0x3BB5EB4C: "dirtDiffuseIntensity",
    0x3EECFE54: "dirtFactor",
    0x458013DC: "dirtBlend",
    0x4F0F4EA6: "transmission_roughness",
    0x52894254: "dustIntensity",
    0x5EEBED48: "emissiveMultiplier",
    0x67B37BF1: "dirtRoughness",
    0x7AB0FD74: "emissiveColorMultiplier",
    0x7E2AD953: "dirtIntensity",
    0x8B8582AC: "translucency",
    0x90F20D1D: "dirtUVBias",
    0xA98E2243: "specularColor",
    0xB5FE3ACB: "fresnel",
    0xBA3B95DB: "blendIntensity",
    0xC48F7509: "shadowAlpha",
    0xCBC6C5B3: "blendSoftness",
    0xCFF102ED: "wrinkleMultiplier",
    0xD87B4F49: "puddleHeightBias",
    0xDC50E20B: "dirtUVScale",
    0xE1691203: "eyeWetness",
    0xE9D92747: "dirtTileScale",
    0xF08653A5: "tintOverride",
    0xF6712B81: "bumpiness",
    0xFB382D27: "puddleMaskScale",
    0xFF11711D: "specMapIntMask",
}

# DXGI_FORMAT -> (name, bytes_per_element_or_block, is_block_compressed)
DXGI_INFO: Dict[int, Tuple[str, int, bool]] = {
    2: ("R32G32B32A32_FLOAT", 16, False),
    10: ("R16G16B16A16_FLOAT", 8, False),
    11: ("R16G16B16A16_UNORM", 8, False),
    24: ("R10G10B10A2_UNORM", 4, False),
    26: ("R11G11B10_FLOAT", 4, False),
    28: ("R8G8B8A8_UNORM", 4, False),
    29: ("R8G8B8A8_UNORM_SRGB", 4, False),
    34: ("R16G16_FLOAT", 4, False),
    35: ("R16G16_UNORM", 4, False),
    41: ("R32_FLOAT", 4, False),
    49: ("R8G8_UNORM", 2, False),
    54: ("R16_FLOAT", 2, False),
    56: ("R16_UNORM", 2, False),
    61: ("R8_UNORM", 1, False),
    65: ("A8_UNORM", 1, False),
    71: ("BC1_UNORM", 8, True),
    72: ("BC1_UNORM_SRGB", 8, True),
    74: ("BC2_UNORM", 16, True),
    75: ("BC2_UNORM_SRGB", 16, True),
    77: ("BC3_UNORM", 16, True),
    78: ("BC3_UNORM_SRGB", 16, True),
    80: ("BC4_UNORM", 8, True),
    81: ("BC4_SNORM", 8, True),
    83: ("BC5_UNORM", 16, True),
    84: ("BC5_SNORM", 16, True),
    87: ("B8G8R8A8_UNORM", 4, False),
    91: ("B8G8R8A8_UNORM_SRGB", 4, False),
    95: ("BC6H_UF16", 16, True),
    96: ("BC6H_SF16", 16, True),
    98: ("BC7_UNORM", 16, True),
    99: ("BC7_UNORM_SRGB", 16, True),
}

CODEC_NAMES: Dict[int, str] = {
    0x04: "BCPACK",
    0x14: "BCPACK_14",
    0x18: "ZLIB_18",
    0x1C: "ZLIB_1C",
    0x20: "ZLIB",
}


# ---------------------------------------------------------------------------
# RSC9 / RPF9 Decompression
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
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None, None, base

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
        return None, None, base

    phys_file_off = cur
    phys = bytearray()
    if read_phys:
        for _ in range(max_phys_chunks):
            part, comp_len = _decompress_one_stream(f, cur, init_read=2 * 1024 * 1024, max_read=32 * 1024 * 1024)
            if part is None:
                break
            phys.extend(part)
            cur = align16(cur + comp_len)

    return bytes(virt), bytes(phys), phys_file_off


# ---------------------------------------------------------------------------
# Exact RAGE 9 Tangent-Frame Decoders (Slot 2 0x21 + Slot 11/19 0x27)
# ---------------------------------------------------------------------------

def onb_duff_z(nx: float, ny: float, nz: float):
    """Duff et al. (2017) branchless Z-axis orthonormal basis around unit normal N."""
    s = 1.0 if nz >= 0.0 else -1.0
    a = -1.0 / (s + nz)
    b = nx * ny * a
    b1 = (1.0 + s * nx * nx * a, s * b, -s * nx)
    b2 = (b, s + ny * ny * a, -ny)
    return b1, b2


def decode_slot2_tbn(v: int):
    """Decode Slot 2 (0x21) 32-bit packed octahedral TBN frame.

    Bit layout (verified on static, ped, and vehicle assets):
      [9:0]   = oct_x (10-bit UNORM -> [-1, +1])
      [19:10] = oct_y (10-bit UNORM -> [-1, +1])
      [29:20] = tangent angle (10-bit UNORM, clockwise in Duff-Z ONB: theta = -bits * 2*pi / 1023)
      [30]    = bitangent handedness (0 -> -1.0, 1 -> +1.0)
      [31]    = valid tangent flag (1 = authored tangent present, 0 = fallback/unauthored)

    Returns: (normal_xyz, tangent_xyzw, valid_flag)
    """
    x = (v & 0x3FF) * (2.0 / 1023.0) - 1.0
    y = ((v >> 10) & 0x3FF) * (2.0 / 1023.0) - 1.0
    z = 1.0 - abs(x) - abs(y)
    if z < 0.0:
        ox = (1.0 - abs(y)) * (1.0 if x >= 0.0 else -1.0)
        oy = (1.0 - abs(x)) * (1.0 if y >= 0.0 else -1.0)
        x, y = ox, oy
    inv_len = math.sqrt(x * x + y * y + z * z)
    if inv_len > 1e-12:
        nx, ny, nz = x / inv_len, y / inv_len, z / inv_len
    else:
        nx, ny, nz = 0.0, 0.0, 1.0

    b1, b2 = onb_duff_z(nx, ny, nz)
    ang = -((v >> 20) & 0x3FF) * (2.0 * math.pi / 1023.0)
    c = math.cos(ang)
    sn = math.sin(ang)
    tx = c * b1[0] + sn * b2[0]
    ty = c * b1[1] + sn * b2[1]
    tz = c * b1[2] + sn * b2[2]
    tl = math.sqrt(tx * tx + ty * ty + tz * tz)
    if tl > 1e-12:
        tx, ty, tz = tx / tl, ty / tl, tz / tl
    w = 1.0 if ((v >> 30) & 1) else -1.0
    valid = (v >> 31) & 1
    return (nx, ny, nz), (tx, ty, tz, w), valid


def decode_slot_0x27_tangent(v: int):
    """Decode Slot 11 / Slot 19 (0x27) R10G10B10A2_UNORM packed auxiliary tangent.

    Returns: (tx, ty, tz, w) where w in {-1.0, +1.0}.
    """
    x = (v & 0x3FF) * (2.0 / 1023.0) - 1.0
    y = ((v >> 10) & 0x3FF) * (2.0 / 1023.0) - 1.0
    z = ((v >> 20) & 0x3FF) * (2.0 / 1023.0) - 1.0
    a = (v >> 30) & 3
    w = 1.0 if a >= 2 else -1.0
    l = math.sqrt(x * x + y * y + z * z)
    if l > 1e-8:
        return (x / l, y / l, z / l, w)
    return (1.0, 0.0, 0.0, w)


# ---------------------------------------------------------------------------
# Skeleton, ShaderGroup & Geometry Parsers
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


def parse_skeleton_data(virt: bytes, skel_off: int):
    if skel_off < 0 or skel_off + 0x78 > len(virt):
        return None
    vt, z8, ref_cnt = struct.unpack_from("<QQQ", virt, skel_off)
    if vt != 0 or z8 != 0 or not (1 <= ref_cnt <= 64):
        return None
    p_hash, p_bones, p_inv, p_loc, p_par, _ = struct.unpack_from("<6Q", virt, skel_off + 0x20)
    if not all(is_virt_ptr(p) for p in (p_hash, p_bones, p_inv, p_loc, p_par)):
        return None
    num_bones, num_bones_2 = struct.unpack_from("<HH", virt, skel_off + 0x6C)
    if not (1 <= num_bones <= 2048) or num_bones != num_bones_2:
        return None

    bo, po, mo_inv, mo_loc = voff(p_bones), voff(p_par), voff(p_inv), voff(p_loc)
    if bo + num_bones * 0x50 > len(virt) or po + num_bones * 2 > len(virt):
        return None

    bones = []
    joaat_to_idx = {}
    for i in range(num_bones):
        o = bo + i * 0x50
        rot = struct.unpack_from("<4f", virt, o + 0x00)
        trn = struct.unpack_from("<3f", virt, o + 0x10)
        scl = struct.unpack_from("<3f", virt, o + 0x20)
        nptr = struct.unpack_from("<Q", virt, o + 0x30)[0]
        _, _, _, parent_idx, _, bone_id, _, _ = struct.unpack_from("<HHhhHHHH", virt, o + 0x40)
        name = read_cstr(virt, voff(nptr)) if is_virt_ptr(nptr) else f"bone_{i}"
        if name:
            joaat_to_idx[joaat(name)] = i
        bones.append({
            "index": i, "name": name, "bone_id": bone_id,
            "parent": parent_idx, "rot": rot, "trn": trn, "scl": scl,
        })

    inv_bind_gltf = []
    max_mat_err = None
    if mo_inv + num_bones * 64 <= len(virt) and mo_loc + num_bones * 64 <= len(virt):
        globals_m = []
        max_err = 0.0
        ident = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [0.0, 0.0, 0.0]]
        for i in range(num_bones):
            loc = _read_mat34(virt, mo_loc + i * 64)
            inv = _read_mat34(virt, mo_inv + i * 64)
            pidx = bones[i]["parent"]
            gmat = loc if pidx < 0 else _mat34_mul(loc, globals_m[pidx])
            globals_m.append(gmat)
            prod = _mat34_mul(gmat, inv)
            for r in range(4):
                for c in range(3):
                    e = abs(prod[r][c] - ident[r][c])
                    if e > max_err:
                        max_err = e
            inv_bind_gltf.append([
                inv[0][0], inv[0][1], inv[0][2], 0.0,
                inv[1][0], inv[1][1], inv[1][2], 0.0,
                inv[2][0], inv[2][1], inv[2][2], 0.0,
                inv[3][0], inv[3][1], inv[3][2], 1.0,
            ])
        max_mat_err = max_err

    return {
        "num_bones": num_bones,
        "bones": bones,
        "joaat_to_idx": joaat_to_idx,
        "inv_bind_gltf": inv_bind_gltf,
        "inv_bind_err": max_mat_err,
    }


def parse_shader_group(virt: bytes, sg_off: int):
    if sg_off < 0 or sg_off + 0x20 > len(virt):
        return None
    td_ptr = struct.unpack_from("<Q", virt, sg_off + 0x08)[0]
    sh_ptr, sh_cnt, _ = struct.unpack_from("<QHH", virt, sg_off + 0x10)
    if not is_virt_ptr(sh_ptr) or sh_cnt > 1024:
        return None

    shaders = []
    sho = voff(sh_ptr)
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

        textures = []
        constants = []
        if is_virt_ptr(p_pdesc) and voff(p_pdesc) + 8 <= len(virt):
            pdo = voff(p_pdesc)
            tex_cnt = virt[pdo + 1]
            total_params = struct.unpack_from("<H", virt, pdo + 4)[0]
            cbuf_base = (voff(p_cbuf) + 8) if is_virt_ptr(p_cbuf) else None
            tref_base = voff(p_texrefs) if is_virt_ptr(p_texrefs) else None

            for pi in range(total_params):
                eo = pdo + 8 + pi * 8
                if eo + 8 > len(virt):
                    break
                phash, pmeta = struct.unpack_from("<II", virt, eo)
                ptype = pmeta & 0xFF
                if pi < tex_cnt:
                    pname = KNOWN_SAMPLER_NAMES.get(phash, f"0x{phash:08X}")
                    tinfo = {
                        "slot": pi,
                        "param_hash_int": phash,
                        "param_hash": f"0x{phash:08X}",
                        "param_name": pname,
                        "ttdb_hash64_int": None,
                        "ttdb_hash64": None,
                        "ytd_hash32_int": None,
                        "ytd_hash32": None,
                        "name": "",
                    }
                    if tref_base is not None and tref_base + pi * 8 + 8 <= len(virt):
                        tr_ptr = struct.unpack_from("<Q", virt, tref_base + pi * 8)[0]
                        if is_virt_ptr(tr_ptr) and voff(tr_ptr) + 0x38 <= len(virt):
                            tro = voff(tr_ptr)
                            meta_ptr = struct.unpack_from("<Q", virt, tro + 0x30)[0]
                            if is_virt_ptr(meta_ptr) and voff(meta_ptr) + 0x10 <= len(virt):
                                mo = voff(meta_ptr)
                                name_ptr, ttdb_h64 = struct.unpack_from("<QQ", virt, mo)
                                tinfo["ttdb_hash64_int"] = ttdb_h64
                                tinfo["ttdb_hash64"] = f"0x{ttdb_h64:016X}"
                                if is_virt_ptr(name_ptr):
                                    tinfo["name"] = read_cstr(virt, voff(name_ptr))
                                if mo >= 8:
                                    ytd_h32 = struct.unpack_from("<I", virt, mo - 8)[0]
                                    tinfo["ytd_hash32_int"] = ytd_h32
                                    tinfo["ytd_hash32"] = f"0x{ytd_h32:08X}"
                    textures.append(tinfo)
                elif ptype == 0x03:
                    cb_off = (pmeta >> 8) & 0xFFF
                    cb_sz = (pmeta >> 20) & 0xFFF
                    vals = None
                    raw_hex = None
                    if cbuf_base is not None and cb_sz > 0 and cbuf_base + cb_off + cb_sz <= len(virt):
                        raw_bytes = virt[cbuf_base + cb_off : cbuf_base + cb_off + cb_sz]
                        raw_hex = raw_bytes.hex()
                        if cb_sz in (4, 8, 12, 16):
                            n_f = cb_sz // 4
                            fs = struct.unpack(f"<{n_f}f", raw_bytes)
                            if all(math.isfinite(x) and abs(x) < 1e9 for x in fs):
                                vals = [round(x, 5) for x in fs]
                    constants.append({
                        "param_hash_int": phash,
                        "param_hash": f"0x{phash:08X}",
                        "param_name": KNOWN_CONST_NAMES.get(phash, f"0x{phash:08X}"),
                        "offset": cb_off,
                        "size": cb_sz,
                        "values": vals,
                        "raw_hex": raw_hex,
                    })

        shaders.append({
            "index": si,
            "shader_hash_int": sh_hash,
            "shader_hash": f"0x{sh_hash:08X}",
            "shader_name": KNOWN_SHADER_NAMES.get(sh_hash, f"0x{sh_hash:08X}"),
            "tag": virt[sp + 4 : sp + 8].decode("ascii", errors="replace"),
            "param_block_size": param_block_size,
            "draw_bucket": draw_bucket,
            "textures": textures,
            "constants": constants,
        })

    return {"shaders": shaders, "tex_dict_ptr": td_ptr}


def decode_ydr_geometry(virt: bytes, phys: bytes, geom_off: int, bone_palette=None, skel=None):
    if geom_off + 0x90 > len(virt):
        return None
    ml_info_ptr = struct.unpack_from("<Q", virt, geom_off + 0x40)[0]
    vb_elem_cnt, vb_bpe, _ = struct.unpack_from("<IHH", virt, geom_off + 0x58)
    vb_phys_ptr = struct.unpack_from("<Q", virt, geom_off + 0x68)[0]
    if not is_virt_ptr(ml_info_ptr) or not is_phys_ptr(vb_phys_ptr):
        return None

    vb_off = poff(vb_phys_ptr)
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
    if not is_virt_ptr(ib_buf_ptr):
        return None
    ibo = voff(ib_buf_ptr)
    if ibo + 0x20 > len(virt):
        return None
    ib_phys_ptr = struct.unpack_from("<Q", virt, ibo + 0x18)[0]
    if not is_phys_ptr(ib_phys_ptr):
        return None
    ib_off = poff(ib_phys_ptr)
    if ib_off + 0x0C > len(phys):
        return None

    ml_hdr0, total_prims, total_vidxs = struct.unpack_from("<III", phys, ib_off)
    ml_cnt = ml_hdr0 & 0xFFFFFF
    ml_flag = ml_hdr0 >> 24
    is_u16 = bool(ml_flag & 0x80)
    vidx_stride = 2 if is_u16 else 4

    ml_desc_off = ib_off + 0x0C
    prim_arr_off = ml_desc_off + ml_cnt * 16
    vidx_arr_off = prim_arr_off + total_prims * 4
    if vidx_arr_off + total_vidxs * vidx_stride > len(phys):
        return None

    meshlets = [struct.unpack_from("<HH", phys, ml_desc_off + m * 16 + 4) for m in range(ml_cnt)]
    vidxs = struct.unpack_from(f"<{total_vidxs}{'H' if is_u16 else 'I'}", phys, vidx_arr_off)
    if not vidxs:
        return None
    vert_count = max(vidxs) + 1

    triangles = []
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

    # Slot 0: Positions
    positions = []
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
            if axis == 2:
                positions.append((u, v, w))
            elif axis == 0:
                positions.append((w, v, u))
            elif axis == 1:
                positions.append((v, w, u))
            else:
                positions.append((u, v, w))
    elif pos_fmt == 0x63:
        if vb_off + pos_rel_off + vert_count * 12 > len(phys):
            return None
        positions = [struct.unpack_from("<3f", phys, vb_off + pos_rel_off + i * 12) for i in range(vert_count)]
    else:
        return None

    # Slot 2: Normals & Primary Tangents (0x21 Duff-ONB TBN or 0x63 f32 normal)
    normals = None
    tangents = None
    tangent_valid = None
    if 2 in slots:
        n_off, n_fmt = slots[2]
        if n_fmt == 0x21 and vb_off + n_off + vert_count * 4 <= len(phys):
            raw_n = struct.unpack_from(f"<{vert_count}I", phys, vb_off + n_off)
            normals = []
            tangents = []
            tangent_valid = []
            for v in raw_n:
                n, t4, vld = decode_slot2_tbn(v)
                normals.append(n)
                tangents.append(t4)
                tangent_valid.append(vld)
        elif n_fmt == 0x63 and vb_off + n_off + vert_count * 12 <= len(phys):
            normals = []
            for i in range(vert_count):
                nx, ny, nz = struct.unpack_from("<3f", phys, vb_off + n_off + i * 12)
                l = math.sqrt(nx * nx + ny * ny + nz * nz)
                normals.append((nx / l, ny / l, nz / l) if l > 1e-12 else (0.0, 0.0, 1.0))

    # Slot 11 & Slot 19: Auxiliary R10G10B10A2_UNORM tangents (0x27)
    def _decode_aux_tan(sid: int):
        if sid not in slots:
            return None
        off_s, fmt_s = slots[sid]
        if fmt_s == 0x27 and vb_off + off_s + vert_count * 4 <= len(phys):
            raw_t = struct.unpack_from(f"<{vert_count}I", phys, vb_off + off_s)
            return [decode_slot_0x27_tangent(v) for v in raw_t]
        return None

    tangent1 = _decode_aux_tan(11)
    tangent2 = _decode_aux_tan(19)

    # UVs: 0x42 = float32[2], 0x28 = signed Q3.13 fixed-point int16 / 8192.0
    def _decode_uv(sid: int):
        if sid not in slots:
            return None
        off_s, fmt_s = slots[sid]
        if fmt_s == 0x42 and vb_off + off_s + vert_count * 8 <= len(phys):
            return [struct.unpack_from("<2f", phys, vb_off + off_s + i * 8) for i in range(vert_count)]
        if fmt_s == 0x28 and vb_off + off_s + vert_count * 4 <= len(phys):
            inv_scale = 1.0 / 8192.0
            return [
                (u * inv_scale, v * inv_scale)
                for u, v in (struct.unpack_from("<2h", phys, vb_off + off_s + i * 4) for i in range(vert_count))
            ]
        return None

    uv0 = _decode_uv(3)
    uv1 = _decode_uv(4)
    uv2 = _decode_uv(14)
    uv3 = _decode_uv(15)

    # Slot 1: COLOR0
    color0 = None
    if 1 in slots:
        c_off, c_fmt = slots[1]
        if c_fmt == 0x26 and vb_off + c_off + vert_count * 4 <= len(phys):
            color0 = [struct.unpack_from("<4B", phys, vb_off + c_off + i * 4) for i in range(vert_count)]

    # Skinning
    joints0 = weights0 = joints1 = weights1 = None
    if 8 in slots and skel is not None:
        i0_off, i0_fmt = slots[8]
        num_bones = skel["num_bones"]

        def _map_bone(bi: int) -> int:
            if bone_palette is not None and bi < len(bone_palette):
                m = bone_palette[bi]
                return m if 0 <= m < num_bones else 0
            return bi if 0 <= bi < num_bones else 0

        if 6 in slots:
            w0_off, w0_fmt = slots[6]
            if w0_fmt == 0x26 and i0_fmt in (0x25, 0x4A):
                i0_stride = 4 if i0_fmt == 0x25 else 8
                i0_pack = "<4B" if i0_fmt == 0x25 else "<4H"
                has_8 = (
                    7 in slots and 9 in slots
                    and slots[7][1] == 0x26
                    and slots[9][1] in (0x25, 0x4A)
                )
                if has_8:
                    w1_off = slots[7][0]
                    i1_off, i1_fmt = slots[9]
                    i1_stride = 4 if i1_fmt == 0x25 else 8
                    i1_pack = "<4B" if i1_fmt == 0x25 else "<4H"
                if (vb_off + w0_off + vert_count * 4 <= len(phys)
                        and vb_off + i0_off + vert_count * i0_stride <= len(phys)):
                    j0_list, w0_list = [], []
                    j1_list, w1_list = ([], []) if has_8 else (None, None)
                    any_w1 = False
                    for vi in range(vert_count):
                        wb0 = struct.unpack_from("<4B", phys, vb_off + w0_off + vi * 4)
                        ib0 = struct.unpack_from(i0_pack, phys, vb_off + i0_off + vi * i0_stride)
                        if has_8:
                            wb1 = struct.unpack_from("<4B", phys, vb_off + w1_off + vi * 4)
                            ib1 = struct.unpack_from(i1_pack, phys, vb_off + i1_off + vi * i1_stride)
                            if any(wb1):
                                any_w1 = True
                            tot = float(sum(wb0) + sum(wb1))
                            if tot > 0.0:
                                wf0 = tuple(w / tot for w in wb0)
                                wf1 = tuple(w / tot for w in wb1)
                            else:
                                wf0 = (1.0, 0.0, 0.0, 0.0)
                                wf1 = (0.0, 0.0, 0.0, 0.0)
                            j0_list.append(tuple(_map_bone(b) if w > 0 else 0 for b, w in zip(ib0, wb0)))
                            w0_list.append(wf0)
                            j1_list.append(tuple(_map_bone(b) if w > 0 else 0 for b, w in zip(ib1, wb1)))
                            w1_list.append(wf1)
                        else:
                            tot = float(sum(wb0))
                            wf0 = tuple(w / tot for w in wb0) if tot > 0.0 else (1.0, 0.0, 0.0, 0.0)
                            j0_list.append(tuple(_map_bone(b) if w > 0 else 0 for b, w in zip(ib0, wb0)))
                            w0_list.append(wf0)
                    joints0, weights0 = j0_list, w0_list
                    if has_8 and any_w1:
                        joints1, weights1 = j1_list, w1_list
        elif i0_fmt == 0x00 and vb_off + i0_off + vert_count <= len(phys):
            joints0 = [(_map_bone(phys[vb_off + i0_off + vi]), 0, 0, 0) for vi in range(vert_count)]
            weights0 = [(1.0, 0.0, 0.0, 0.0)] * vert_count

    return {
        "positions": positions,
        "normals": normals,
        "tangents": tangents,
        "tangent_valid": tangent_valid,
        "tangent1": tangent1,
        "tangent2": tangent2,
        "uv0": uv0,
        "uv1": uv1,
        "uv2": uv2,
        "uv3": uv3,
        "color0": color0,
        "joints0": joints0,
        "weights0": weights0,
        "joints1": joints1,
        "weights1": weights1,
        "triangles": triangles,
        "slots": {k: (hex(v[1]), v[0]) for k, v in slots.items()},
    }


def parse_rmc_drawable_full(virt: bytes, phys: bytes, base_off: int = 0, lod_index: int = 0):
    if base_off + 0xB0 > len(virt):
        return None
    vtable = struct.unpack_from("<Q", virt, base_off)[0]
    sg_ptr = struct.unpack_from("<Q", virt, base_off + 0x10)[0]
    skel_ptr = struct.unpack_from("<Q", virt, base_off + 0x18)[0]
    if vtable != 0 or not is_virt_ptr(sg_ptr):
        return None
    sphere = struct.unpack_from("<4f", virt, base_off + 0x20)
    bmin = struct.unpack_from("<3f", virt, base_off + 0x30)
    bmax = struct.unpack_from("<3f", virt, base_off + 0x40)
    if not all(math.isfinite(x) and abs(x) < 1e5 for x in (*sphere, *bmin, *bmax)):
        return None
    if sphere[3] <= 0.0 or bmin[0] > bmax[0] + 1e-3:
        return None

    lods = struct.unpack_from("<4Q", virt, base_off + 0x50)
    name_ptr = struct.unpack_from("<Q", virt, base_off + 0xA8)[0]
    name = read_cstr(virt, voff(name_ptr)) if is_virt_ptr(name_ptr) else "<unnamed>"

    avail_lods = [i for i, p in enumerate(lods) if is_virt_ptr(p)]
    if not avail_lods:
        return None
    if lod_index not in avail_lods:
        lod_index = avail_lods[0]

    skel = parse_skeleton_data(virt, voff(skel_ptr)) if is_virt_ptr(skel_ptr) else None
    shader_group = parse_shader_group(virt, voff(sg_ptr))

    lo = voff(lods[lod_index])
    if lo + 12 > len(virt):
        return None
    m_ptr, m_cnt, _ = struct.unpack_from("<QHH", virt, lo)
    if not is_virt_ptr(m_ptr) or m_cnt > 256:
        return None

    geoms = []
    mo_arr = voff(m_ptr)
    for mi in range(m_cnt):
        if mo_arr + mi * 8 + 8 > len(virt):
            break
        mp = struct.unpack_from("<Q", virt, mo_arr + mi * 8)[0]
        if not is_virt_ptr(mp):
            continue
        mo = voff(mp)
        if mo + 0x30 > len(virt):
            continue
        g_ptr, g_cnt, _ = struct.unpack_from("<QHH", virt, mo + 0x08)
        mat_cnt = struct.unpack_from("<H", virt, mo + 0x14)[0]
        shd_idx_ptr = struct.unpack_from("<Q", virt, mo + 0x20)[0]
        pal_ptr = struct.unpack_from("<Q", virt, mo + 0x28)[0]

        bone_palette = None
        if skel is not None and mat_cnt > 0 and is_virt_ptr(pal_ptr):
            po = voff(pal_ptr)
            if po + mat_cnt * 4 <= len(virt):
                u32s = struct.unpack_from(f"<{mat_cnt}I", virt, po)
                mapped = [skel["joaat_to_idx"].get(h, -1) for h in u32s]
                if all(x >= 0 for x in mapped):
                    bone_palette = mapped

        shd_indices = []
        if is_virt_ptr(shd_idx_ptr):
            so = voff(shd_idx_ptr)
            if so + g_cnt * 2 <= len(virt):
                shd_indices = list(struct.unpack_from(f"<{g_cnt}H", virt, so))
        if not is_virt_ptr(g_ptr) or g_cnt > 512:
            continue
        go_arr = voff(g_ptr)
        for gi in range(g_cnt):
            if go_arr + gi * 8 + 8 > len(virt):
                break
            gp = struct.unpack_from("<Q", virt, go_arr + gi * 8)[0]
            if not is_virt_ptr(gp):
                continue
            g = decode_ydr_geometry(virt, phys, voff(gp), bone_palette=bone_palette, skel=skel)
            if g:
                g["model_index"] = mi
                g["geom_index"] = gi
                g["shader_index"] = shd_indices[gi] if gi < len(shd_indices) else 0
                geoms.append(g)

    return {
        "name": name,
        "avail_lods": avail_lods,
        "lod_index": lod_index,
        "skeleton": skel,
        "shader_group": shader_group,
        "geoms": geoms,
    }


def parse_ydd_entries(virt: bytes):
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
    entries = []
    for i in range(d_cnt):
        h = struct.unpack_from("<I", virt, ho + i * 4)[0]
        ep = struct.unpack_from("<Q", virt, do + i * 8)[0]
        if not is_virt_ptr(ep):
            return None
        entries.append((h, voff(ep)))
    return entries


def load_drawables(rpf_path: str, offset: int, lod_index: int = 0, index: int = 0, export_all: bool = False):
    with open(rpf_path, "rb") as f:
        virt, phys, _ = read_rsc(f, offset, read_phys=True)
    if not virt:
        sys.exit(f"Error: no valid RSC resource at offset 0x{offset:X}")

    ydd = parse_ydd_entries(virt)
    if ydd:
        kind = f"pgDictionary<rmcDrawable> (.ydd, {len(ydd)} entries)"
        indices = range(len(ydd)) if export_all else [index]
        out = []
        for idx in indices:
            if idx < 0 or idx >= len(ydd):
                sys.exit(f"Error: --index {idx} out of range (0..{len(ydd)-1})")
            h, doff = ydd[idx]
            drw = parse_rmc_drawable_full(virt, phys, doff, lod_index=lod_index)
            if drw:
                drw["dict_index"] = idx
                drw["dict_hash"] = h
                out.append(drw)
        return kind, virt, phys, out

    drw = parse_rmc_drawable_full(virt, phys, 0, lod_index=lod_index)
    if drw:
        return "rmcDrawable (.ydr)", virt, phys, [drw]

    if len(virt) >= 0x30:
        dptr = struct.unpack_from("<Q", virt, 0x18)[0]
        if is_virt_ptr(dptr):
            drw = parse_rmc_drawable_full(virt, phys, voff(dptr), lod_index=lod_index)
            if drw:
                return "fragType (.yft)", virt, phys, [drw]

    sys.exit(f"Error: resource at 0x{offset:X} is not a recognized .ydr, .ydd, or .yft drawable")


# ---------------------------------------------------------------------------
# AMD RDNA2 / Xbox Scarlett 4KB_S & 64KB_S Deswizzler + DDS Header Builder
# ---------------------------------------------------------------------------

def deswizzle_2d(src: bytes, elem_w: int, elem_h: int, bpe: int, use_64kb: bool) -> bytes:
    if not use_64kb:
        dims = {1: (64, 64), 2: (64, 32), 4: (32, 32), 8: (32, 16), 16: (16, 16)}
        tile_bytes = 4096
    else:
        dims = {1: (256, 256), 2: (256, 128), 4: (128, 128), 8: (128, 64), 16: (64, 64)}
        tile_bytes = 65536
    if bpe not in dims:
        return src[: elem_w * elem_h * bpe]

    tw, th = dims[bpe]
    tiles_x = (elem_w + tw - 1) // tw
    dst = bytearray(elem_w * elem_h * bpe)
    row_bytes = elem_w * bpe
    src_len = len(src)

    for y in range(elem_h):
        ty, ly = y // th, y % th
        dst_row = y * row_bytes
        if bpe == 1:
            yb = ((ly & 15) << 4) | (((ly >> 4) & 1) << 9) | (((ly >> 5) & 1) << 11)
            if use_64kb:
                yb |= (((ly >> 6) & 1) << 13) | (((ly >> 7) & 1) << 15)
            for x in range(elem_w):
                tx, lx = x // tw, x % tw
                xb = (lx & 15) | (((lx >> 4) & 1) << 8) | (((lx >> 5) & 1) << 10)
                if use_64kb:
                    xb |= (((lx >> 6) & 1) << 12) | (((lx >> 7) & 1) << 14)
                off = (ty * tiles_x + tx) * tile_bytes + yb + xb
                if off < src_len:
                    dst[dst_row + x] = src[off]
        elif bpe == 2:
            yb = ((ly & 7) << 4) | (((ly >> 3) & 1) << 8) | (((ly >> 4) & 1) << 10)
            if use_64kb:
                yb |= (((ly >> 5) & 1) << 12) | (((ly >> 6) & 1) << 14)
            for x in range(elem_w):
                tx, lx = x // tw, x % tw
                xb = ((lx & 7) << 1) | (((lx >> 3) & 1) << 7) | (((lx >> 4) & 1) << 9) | (((lx >> 5) & 1) << 11)
                if use_64kb:
                    xb |= (((lx >> 6) & 1) << 13) | (((lx >> 7) & 1) << 15)
                off = (ty * tiles_x + tx) * tile_bytes + yb + xb
                if off + 2 <= src_len:
                    dst[dst_row + x * 2 : dst_row + x * 2 + 2] = src[off : off + 2]
        elif bpe == 4:
            yb = ((ly & 7) << 4) | (((ly >> 3) & 1) << 8) | (((ly >> 4) & 1) << 10)
            if use_64kb:
                yb |= (((ly >> 5) & 1) << 12) | (((ly >> 6) & 1) << 14)
            for x in range(elem_w):
                tx, lx = x // tw, x % tw
                xb = ((lx & 3) << 2) | (((lx >> 2) & 1) << 7) | (((lx >> 3) & 1) << 9) | (((lx >> 4) & 1) << 11)
                if use_64kb:
                    xb |= (((lx >> 5) & 1) << 13) | (((lx >> 6) & 1) << 15)
                off = (ty * tiles_x + tx) * tile_bytes + yb + xb
                if off + 4 <= src_len:
                    dst[dst_row + x * 4 : dst_row + x * 4 + 4] = src[off : off + 4]
        elif bpe == 8:
            yb = ((ly & 3) << 4) | (((ly >> 2) & 1) << 8) | (((ly >> 3) & 1) << 10)
            if use_64kb:
                yb |= (((ly >> 4) & 1) << 12) | (((ly >> 5) & 1) << 14)
            for x in range(elem_w):
                tx, lx = x // tw, x % tw
                xb = ((lx & 1) << 3) | (((lx >> 1) & 3) << 6) | (((lx >> 3) & 1) << 9) | (((lx >> 4) & 1) << 11)
                if use_64kb:
                    xb |= (((lx >> 5) & 1) << 13) | (((lx >> 6) & 1) << 15)
                off = (ty * tiles_x + tx) * tile_bytes + yb + xb
                if off + 8 <= src_len:
                    dst[dst_row + x * 8 : dst_row + x * 8 + 8] = src[off : off + 8]
        elif bpe == 16:
            yb = ((ly & 3) << 4) | (((ly >> 2) & 1) << 8) | (((ly >> 3) & 1) << 10)
            if use_64kb:
                yb |= (((ly >> 4) & 1) << 12) | (((ly >> 5) & 1) << 14)
            for x in range(elem_w):
                tx, lx = x // tw, x % tw
                xb = ((lx & 3) << 6) | (((lx >> 2) & 1) << 9) | (((lx >> 3) & 1) << 11)
                if use_64kb:
                    xb |= (((lx >> 4) & 1) << 13) | (((lx >> 5) & 1) << 15)
                off = (ty * tiles_x + tx) * tile_bytes + yb + xb
                if off + 16 <= src_len:
                    dst[dst_row + x * 16 : dst_row + x * 16 + 16] = src[off : off + 16]
    return bytes(dst)


def build_dds_dx10_header(width: int, height: int, dxgi: int) -> bytes:
    _, bpe, is_bc = DXGI_INFO.get(dxgi, ("UNKNOWN", 4, False))
    flags = 0x1 | 0x2 | 0x4 | 0x1000
    if is_bc:
        flags |= 0x80000
        pitch_or_linear = max(1, (width + 3) // 4) * max(1, (height + 3) // 4) * bpe
    else:
        flags |= 0x8
        pitch_or_linear = width * bpe
    hdr = struct.pack("<4sIIIIIII44s", b"DDS ", 124, flags, height, width, pitch_or_linear, 1, 1, b"\x00" * 44)
    pf = struct.pack("<II4sIIIII", 32, 0x4, b"DX10", 0, 0, 0, 0, 0)
    caps = struct.pack("<IIIII", 0x1000, 0, 0, 0, 0)
    dx10 = struct.pack("<IIIII", dxgi, 3, 0, 1, 0)
    return hdr + pf + caps + dx10


# ---------------------------------------------------------------------------
# Pure-Python BC1 / BC3 / BC4 / BC5 / BC7 / RGBA8 Decoders & PNG Encoder
# ---------------------------------------------------------------------------

def _rgb565(c: int) -> Tuple[int, int, int]:
    r = (c >> 11) & 31
    g = (c >> 5) & 63
    b = c & 31
    return ((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2))


def _decode_bc4_block(buf: bytes, off: int) -> List[int]:
    a0 = buf[off]
    a1 = buf[off + 1]
    if a0 > a1:
        lut = (
            a0, a1,
            (6 * a0 + a1) // 7, (5 * a0 + 2 * a1) // 7,
            (4 * a0 + 3 * a1) // 7, (3 * a0 + 4 * a1) // 7,
            (2 * a0 + 5 * a1) // 7, (a0 + 6 * a1) // 7,
        )
    else:
        lut = (
            a0, a1,
            (4 * a0 + a1) // 5, (3 * a0 + 2 * a1) // 5,
            (2 * a0 + 3 * a1) // 5, (a0 + 4 * a1) // 5,
            0, 255,
        )
    bits = int.from_bytes(buf[off + 2 : off + 8], "little")
    return [lut[(bits >> (3 * i)) & 7] for i in range(16)]


def decode_bc1(data: bytes, w: int, h: int) -> bytearray:
    out = bytearray(w * h * 4)
    bw = max(1, (w + 3) // 4)
    bh = max(1, (h + 3) // 4)
    pos = 0
    for by in range(bh):
        py0 = by * 4
        for bx in range(bw):
            if pos + 8 > len(data):
                break
            c0, c1, idxs = struct.unpack_from("<HHI", data, pos)
            pos += 8
            r0, g0, b0 = _rgb565(c0)
            r1, g1, b1 = _rgb565(c1)
            if c0 > c1:
                pal = (
                    (r0, g0, b0, 255),
                    (r1, g1, b1, 255),
                    ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3, 255),
                    ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3, 255),
                )
            else:
                pal = (
                    (r0, g0, b0, 255),
                    (r1, g1, b1, 255),
                    ((r0 + r1) >> 1, (g0 + g1) >> 1, (b0 + b1) >> 1, 255),
                    (0, 0, 0, 0),
                )
            px0 = bx * 4
            for ly in range(4):
                yy = py0 + ly
                if yy >= h:
                    break
                row_off = (yy * w + px0) * 4
                for lx in range(4):
                    if px0 + lx < w:
                        r, g, b, a = pal[(idxs >> (2 * (ly * 4 + lx))) & 3]
                        o = row_off + lx * 4
                        out[o] = r; out[o + 1] = g; out[o + 2] = b; out[o + 3] = a
    return out


def decode_bc3(data: bytes, w: int, h: int) -> bytearray:
    out = bytearray(w * h * 4)
    bw = max(1, (w + 3) // 4)
    bh = max(1, (h + 3) // 4)
    pos = 0
    for by in range(bh):
        py0 = by * 4
        for bx in range(bw):
            if pos + 16 > len(data):
                break
            alphas = _decode_bc4_block(data, pos)
            c0, c1, idxs = struct.unpack_from("<HHI", data, pos + 8)
            pos += 16
            r0, g0, b0 = _rgb565(c0)
            r1, g1, b1 = _rgb565(c1)
            pal = (
                (r0, g0, b0),
                (r1, g1, b1),
                ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3),
                ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3),
            )
            px0 = bx * 4
            for ly in range(4):
                yy = py0 + ly
                if yy >= h:
                    break
                row_off = (yy * w + px0) * 4
                for lx in range(4):
                    if px0 + lx < w:
                        pi = ly * 4 + lx
                        r, g, b = pal[(idxs >> (2 * pi)) & 3]
                        o = row_off + lx * 4
                        out[o] = r; out[o + 1] = g; out[o + 2] = b; out[o + 3] = alphas[pi]
    return out


def decode_bc4(data: bytes, w: int, h: int) -> bytearray:
    out = bytearray(w * h * 4)
    bw = max(1, (w + 3) // 4)
    bh = max(1, (h + 3) // 4)
    pos = 0
    for by in range(bh):
        py0 = by * 4
        for bx in range(bw):
            if pos + 8 > len(data):
                break
            vals = _decode_bc4_block(data, pos)
            pos += 8
            px0 = bx * 4
            for ly in range(4):
                yy = py0 + ly
                if yy >= h:
                    break
                row_off = (yy * w + px0) * 4
                for lx in range(4):
                    if px0 + lx < w:
                        v = vals[ly * 4 + lx]
                        o = row_off + lx * 4
                        out[o] = v; out[o + 1] = v; out[o + 2] = v; out[o + 3] = 255
    return out


def decode_bc5(data: bytes, w: int, h: int, reconstruct_normal_z: bool = True) -> bytearray:
    out = bytearray(w * h * 4)
    bw = max(1, (w + 3) // 4)
    bh = max(1, (h + 3) // 4)
    pos = 0
    for by in range(bh):
        py0 = by * 4
        for bx in range(bw):
            if pos + 16 > len(data):
                break
            rs = _decode_bc4_block(data, pos)
            gs = _decode_bc4_block(data, pos + 8)
            pos += 16
            px0 = bx * 4
            for ly in range(4):
                yy = py0 + ly
                if yy >= h:
                    break
                row_off = (yy * w + px0) * 4
                for lx in range(4):
                    if px0 + lx < w:
                        pi = ly * 4 + lx
                        r, g = rs[pi], gs[pi]
                        if reconstruct_normal_z:
                            nx = r * (2.0 / 255.0) - 1.0
                            ny = g * (2.0 / 255.0) - 1.0
                            nz = math.sqrt(max(0.0, 1.0 - nx * nx - ny * ny))
                            b = int(round((nz * 0.5 + 0.5) * 255.0))
                        else:
                            b = 255
                        o = row_off + lx * 4
                        out[o] = r; out[o + 1] = g; out[o + 2] = b; out[o + 3] = 255
    return out


# --- Full BC7 Decoder (All 8 Modes 0..7, Khronos/D3D11 Spec) ---

_BC7_W2 = (0, 21, 43, 64)
_BC7_W3 = (0, 9, 18, 27, 37, 46, 55, 64)
_BC7_W4 = (0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64)
_BC7_WEIGHTS = {2: _BC7_W2, 3: _BC7_W3, 4: _BC7_W4}

# Mode descriptor: (ns, pb, rb, isb, cb, ab, epb, spb, ib, ib2)
_BC7_MODES = (
    (3, 4, 0, 0, 4, 0, 1, 0, 3, 0),  # Mode 0
    (2, 6, 0, 0, 6, 0, 0, 1, 3, 0),  # Mode 1
    (3, 6, 0, 0, 5, 0, 0, 0, 2, 0),  # Mode 2
    (2, 6, 0, 0, 7, 0, 1, 0, 2, 0),  # Mode 3
    (1, 0, 2, 1, 5, 6, 0, 0, 2, 3),  # Mode 4
    (1, 0, 2, 0, 7, 8, 0, 0, 2, 2),  # Mode 5
    (1, 0, 0, 0, 7, 7, 1, 0, 4, 0),  # Mode 6
    (2, 6, 0, 0, 5, 5, 1, 0, 2, 0),  # Mode 7
)

# Standard D3D11/Khronos 64 2-subset partition masks (bit i = subset for pixel i)
_BC7_P2_MASKS = (
    0xCCCC, 0x8888, 0xEEEE, 0xECC8, 0xC880, 0xFEEC, 0xFEC8, 0xEC80,
    0xC800, 0xFFEC, 0xFE80, 0xE800, 0xFFE8, 0xFF00, 0xFFF0, 0xF000,
    0xF710, 0x008E, 0x7100, 0x08CE, 0x008C, 0x7310, 0x3100, 0x8CCE,
    0x088C, 0x3110, 0x6666, 0x366C, 0x17E8, 0x0FF0, 0x718E, 0x399C,
    0xAAAA, 0xF0F0, 0x5A5A, 0x33CC, 0x3C3C, 0x55AA, 0x9696, 0xA55A,
    0x73CE, 0x13C8, 0x324C, 0x3BDC, 0x6996, 0xC33C, 0x9966, 0x0660,
    0x0272, 0x04E4, 0x4E40, 0x2720, 0xC936, 0x936C, 0x39C6, 0x639C,
    0x9336, 0x9CC6, 0x817E, 0xE718, 0xCCF0, 0x0FCC, 0x7744, 0xEE22,
)

# Standard D3D11/Khronos 64 3-subset partition patterns (base-4 packed, 2 bits per pixel)
_BC7_P3_HEX = (
    "AA685050", "6A5A5040", "5A5A4200", "5450A0A8", "A5A50000", "A0A05050", "5555A0A0", "5A5A5050",
    "AA550000", "AA555500", "AAAA5500", "90909090", "94949494", "A4A4A4A4", "A9A59450", "2A0A4250",
    "A5945040", "0A425054", "A5A5A500", "55A0A0A0", "A8A85454", "6A6A4040", "A4A45000", "1A1A0500",
    "0050A4A4", "AAA59090", "14696914", "69691400", "A08585A0", "AA821414", "50A4A450", "6A5A0200",
    "A9A58000", "5090A0A8", "A8A09050", "24242424", "00AA5500", "24924924", "24499224", "50A50A50",
    "500AA550", "AAAA4444", "66660000", "A5A0A5A0", "50A050A0", "69286928", "44AAAA44", "66666600",
    "AA444444", "54A854A8", "95809580", "96969600", "A85454A8", "80959580", "AA141414", "96960000",
    "AAAA1414", "A05050A0", "A0A5A5A0", "96000000", "40804080", "A9A8A9A8", "AAAAAA44", "2A4A5254",
)
_BC7_P3_TABLE = tuple(
    tuple((int(h, 16) >> (2 * i)) & 3 for i in range(16)) for h in _BC7_P3_HEX
)

_BC7_A2 = (
    15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15,
    15, 2, 8, 2, 2, 8, 8, 15, 2, 8, 2, 2, 8, 8, 2, 2,
    15, 15, 6, 8, 2, 8, 15, 15, 2, 8, 2, 2, 2, 15, 15, 6,
    6, 2, 6, 8, 15, 15, 2, 2, 15, 15, 15, 15, 15, 2, 2, 15,
)
_BC7_A3_1 = (
    3, 3, 15, 15, 8, 3, 15, 15, 8, 8, 6, 6, 6, 5, 3, 3,
    3, 3, 8, 15, 3, 3, 6, 10, 5, 8, 8, 6, 8, 5, 15, 15,
    8, 15, 3, 5, 6, 10, 8, 15, 15, 3, 15, 5, 15, 15, 15, 15,
    3, 15, 5, 5, 5, 8, 5, 10, 5, 10, 8, 13, 15, 12, 3, 3,
)
_BC7_A3_2 = (
    15, 8, 8, 3, 15, 15, 3, 8, 15, 15, 15, 15, 15, 15, 15, 8,
    15, 8, 15, 3, 15, 8, 15, 8, 3, 15, 6, 10, 15, 15, 10, 8,
    15, 3, 15, 10, 10, 8, 9, 10, 6, 15, 8, 15, 3, 6, 6, 8,
    15, 3, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 3, 15, 15, 8,
)


def _bc7_unquant(val: int, bits: int) -> int:
    v = val << (8 - bits)
    return v | (v >> bits)


def decode_bc7(data: bytes, w: int, h: int) -> bytearray:
    out = bytearray(w * h * 4)
    bw = max(1, (w + 3) // 4)
    bh = max(1, (h + 3) // 4)
    pos = 0
    for by in range(bh):
        py0 = by * 4
        for bx in range(bw):
            if pos + 16 > len(data):
                break
            bits = int.from_bytes(data[pos : pos + 16], "little")
            pos += 16

            # Find mode from lowest set bit
            if bits == 0:
                continue
            lsb = bits & -bits
            mode = lsb.bit_length() - 1
            if mode > 7:
                continue

            ns, pb, rb, isb, cb, ab, epb, spb, ib, ib2 = _BC7_MODES[mode]
            bp = mode + 1

            part = 0
            if pb:
                part = (bits >> bp) & ((1 << pb) - 1)
                bp += pb
            rot = 0
            if rb:
                rot = (bits >> bp) & 3
                bp += 2
            idx_sel = 0
            if isb:
                idx_sel = (bits >> bp) & 1
                bp += 1

            n_ep = ns * 2
            cmask = (1 << cb) - 1
            ep_r = [0] * n_ep
            ep_g = [0] * n_ep
            ep_b = [0] * n_ep
            ep_a = [255] * n_ep

            for i in range(n_ep):
                ep_r[i] = (bits >> bp) & cmask; bp += cb
            for i in range(n_ep):
                ep_g[i] = (bits >> bp) & cmask; bp += cb
            for i in range(n_ep):
                ep_b[i] = (bits >> bp) & cmask; bp += cb
            if ab:
                amask = (1 << ab) - 1
                for i in range(n_ep):
                    ep_a[i] = (bits >> bp) & amask; bp += ab

            c_bits = cb
            a_bits = ab
            if epb:
                for i in range(n_ep):
                    p = (bits >> bp) & 1; bp += 1
                    ep_r[i] = (ep_r[i] << 1) | p
                    ep_g[i] = (ep_g[i] << 1) | p
                    ep_b[i] = (ep_b[i] << 1) | p
                    if ab:
                        ep_a[i] = (ep_a[i] << 1) | p
                c_bits += 1
                if ab:
                    a_bits += 1
            elif spb:
                for s in range(ns):
                    p = (bits >> bp) & 1; bp += 1
                    for j in (s * 2, s * 2 + 1):
                        ep_r[j] = (ep_r[j] << 1) | p
                        ep_g[j] = (ep_g[j] << 1) | p
                        ep_b[j] = (ep_b[j] << 1) | p
                c_bits += 1

            for i in range(n_ep):
                ep_r[i] = _bc7_unquant(ep_r[i], c_bits)
                ep_g[i] = _bc7_unquant(ep_g[i], c_bits)
                ep_b[i] = _bc7_unquant(ep_b[i], c_bits)
                if ab:
                    ep_a[i] = _bc7_unquant(ep_a[i], a_bits)

            # Anchor indices & subset map
            if ns == 1:
                anchors = (0,)
                subs = (0,) * 16
            elif ns == 2:
                anchors = (0, _BC7_A2[part])
                pm = _BC7_P2_MASKS[part]
                subs = tuple((pm >> i) & 1 for i in range(16))
            else:
                anchors = (0, _BC7_A3_1[part], _BC7_A3_2[part])
                subs = _BC7_P3_TABLE[part]

            idx1 = [0] * 16
            im1 = (1 << ib) - 1
            im1a = (1 << (ib - 1)) - 1
            for i in range(16):
                if i in anchors:
                    idx1[i] = (bits >> bp) & im1a; bp += ib - 1
                else:
                    idx1[i] = (bits >> bp) & im1; bp += ib

            if ib2:
                idx2 = [0] * 16
                im2 = (1 << ib2) - 1
                im2a = (1 << (ib2 - 1)) - 1
                for i in range(16):
                    if i == 0:
                        idx2[i] = (bits >> bp) & im2a; bp += ib2 - 1
                    else:
                        idx2[i] = (bits >> bp) & im2; bp += ib2
                w_c_lut = _BC7_WEIGHTS[ib2 if idx_sel else ib]
                w_a_lut = _BC7_WEIGHTS[ib if idx_sel else ib2]
                c_idx = idx2 if idx_sel else idx1
                a_idx = idx1 if idx_sel else idx2
            else:
                w_c_lut = _BC7_WEIGHTS[ib]
                w_a_lut = w_c_lut
                c_idx = idx1
                a_idx = idx1

            px0 = bx * 4
            for ly in range(4):
                yy = py0 + ly
                if yy >= h:
                    break
                row_off = (yy * w + px0) * 4
                for lx in range(4):
                    if px0 + lx < w:
                        pi = ly * 4 + lx
                        s = subs[pi]
                        e0, e1 = s * 2, s * 2 + 1
                        wc = w_c_lut[c_idx[pi]]
                        wa = w_a_lut[a_idx[pi]]
                        r = ((64 - wc) * ep_r[e0] + wc * ep_r[e1] + 32) >> 6
                        g = ((64 - wc) * ep_g[e0] + wc * ep_g[e1] + 32) >> 6
                        b = ((64 - wc) * ep_b[e0] + wc * ep_b[e1] + 32) >> 6
                        a = ((64 - wa) * ep_a[e0] + wa * ep_a[e1] + 32) >> 6
                        if rot == 1:
                            r, a = a, r
                        elif rot == 2:
                            g, a = a, g
                        elif rot == 3:
                            b, a = a, b
                        o = row_off + lx * 4
                        out[o] = r; out[o + 1] = g; out[o + 2] = b; out[o + 3] = a
    return out


def decode_surface_to_rgba(raw: bytes, w: int, h: int, dxgi: int, is_normal: bool = False) -> Optional[bytearray]:
    if dxgi in (71, 72):
        return decode_bc1(raw, w, h)
    if dxgi in (77, 78):
        return decode_bc3(raw, w, h)
    if dxgi in (80, 81):
        return decode_bc4(raw, w, h)
    if dxgi in (83, 84):
        return decode_bc5(raw, w, h, reconstruct_normal_z=is_normal)
    if dxgi in (98, 99):
        return decode_bc7(raw, w, h)
    if dxgi in (28, 29):
        need = w * h * 4
        buf = bytearray(raw[:need])
        if len(buf) < need:
            buf.extend(b"\x00" * (need - len(buf)))
        return buf
    if dxgi in (87, 91):
        need = w * h * 4
        buf = bytearray(need)
        for i in range(0, min(len(raw), need), 4):
            buf[i] = raw[i + 2]; buf[i + 1] = raw[i + 1]; buf[i + 2] = raw[i]; buf[i + 3] = raw[i + 3]
        return buf
    if dxgi in (61, 65):
        buf = bytearray(w * h * 4)
        for i in range(min(len(raw), w * h)):
            v = raw[i]
            o = i * 4
            buf[o] = v; buf[o + 1] = v; buf[o + 2] = v; buf[o + 3] = 255
        return buf
    return None


def encode_png_rgba(rgba: bytes | bytearray, w: int, h: int) -> bytes:
    """Minimal pure-Python RGBA8 PNG encoder (standard filter 0 + zlib)."""
    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    stride = w * 4
    raw_rows = bytearray((stride + 1) * h)
    for y in range(h):
        dst = y * (stride + 1)
        raw_rows[dst] = 0
        raw_rows[dst + 1 : dst + 1 + stride] = rgba[y * stride : (y + 1) * stride]

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


# ---------------------------------------------------------------------------
# TTDB (.ttpf) & textures.rpf (.ytd) Texture Resolver
# ---------------------------------------------------------------------------

_RE_SHARD = re.compile(r"_(\d+)_(\d+)\.ttpf$", re.IGNORECASE)


def find_ttpf_files(game_dir: str) -> List[str]:
    p1 = glob.glob(os.path.join(game_dir, "data", "ttdb", "**", "*.ttpf"), recursive=True)
    p2 = glob.glob(os.path.join(game_dir, "pack", "*", "data", "ttdb", "**", "*.ttpf"), recursive=True)
    return sorted(set(p1 + p2))


def _parse_shard_info(path: str) -> Optional[Tuple[int, int]]:
    m = _RE_SHARD.search(os.path.basename(path))
    if not m:
        return None
    k, mask = int(m.group(1)), int(m.group(2))
    if mask > 0 and (mask & (mask + 1)) == 0 and 0 <= k <= mask:
        return k, mask
    return None


class TextureResolver:
    """Resolves RAGE 9 texture references across all .ttpf files + textures.rpf (.ytd)."""

    def __init__(self, game_dir: str):
        self.game_dir = game_dir
        self.ttpf_files = find_ttpf_files(game_dir) if game_dir else []
        self._ttdb_cache: Dict[int, Optional[dict]] = {}
        self._ytd_index: Optional[Dict[int, Tuple[int, str]]] = None  # ytd_hash32 -> (rpf_off, tex_name)

    def lookup_ttdb(self, target_h64: int) -> Optional[dict]:
        if target_h64 in self._ttdb_cache:
            return self._ttdb_cache[target_h64]
        for path in self.ttpf_files:
            shard = _parse_shard_info(path)
            if shard is not None and (target_h64 & shard[1]) != shard[0]:
                continue
            with open(path, "rb") as f:
                hdr = f.read(24)
                if len(hdr) < 24:
                    continue
                magic, chunk_cnt, uncomp_lo, flags_hi, blk_cnt, _ = struct.unpack("<4sIIIII", hdr)
                if magic != b"RDS5":
                    continue
                etpf_off = blk_cnt * 0x100
                uncomp_pages = (uncomp_lo | ((flags_hi & 0x00FFFFFF) << 32)) // 0x1000
                f.seek(etpf_off)
                em, _, cnt, _ = struct.unpack("<4sIII", f.read(16))
                if em != b"ETPF" or cnt == 0:
                    continue
                hs1_off = etpf_off + 16 + cnt * 16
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
                    continue

                f.seek(etpf_off + 16 + found_idx * 16)
                d0, d1, d2, d3 = struct.unpack("<IIII", f.read(16))
                if found_idx + 1 < cnt:
                    _, _, nd2, _ = struct.unpack("<IIII", f.read(16))
                    next_page = nd2 & 0x1FFFFF
                else:
                    next_page = uncomp_pages

                # Read RDS5 chunk entries
                f.seek(0x18)
                raw_c = f.read(chunk_cnt * 8)
                chunks = []
                for i in range(chunk_cnt):
                    q = struct.unpack_from("<Q", raw_c, i * 8)[0]
                    if q == 0:
                        break
                    chunks.append((
                        (q & 0xFFFFFF) << 8,
                        (q >> 24) & 0x3F,
                        (q >> 30) & 0x3FFFFF,
                        (q >> 52) & 0xFFF,
                    ))

            w = (d0 & 0x3FFF) + 1
            h = ((d0 >> 14) & 0x3FFF) + 1
            mips = ((d0 >> 28) & 0xF) + 1
            dxgi = (d1 >> 3) & 0x7F
            dim_type = (d1 >> 21) & 7
            tile_mode = (d1 >> 24) & 0xFF
            page_off = d2 & 0x1FFFFF
            page_span = max(0, next_page - page_off)

            # Binary-search overlapping chunks
            pages = [c[2] for c in chunks[:-1]]
            ci = bisect.bisect_left(pages, page_off)
            if ci >= len(pages) or pages[ci] != page_off:
                ci = max(0, ci - 1)
            tex_chunks = []
            k = ci
            while k < len(chunks) - 1 and chunks[k][2] < page_off + page_span:
                fo, cod, up, pad = chunks[k]
                nfo, _, nup, _ = chunks[k + 1]
                tex_chunks.append({
                    "file_offset": fo,
                    "comp_size": (nfo - fo) - pad,
                    "uncomp_pages": nup - up,
                    "codec": cod,
                    "codec_name": CODEC_NAMES.get(cod, f"0x{cod:02X}"),
                })
                k += 1

            info = {
                "source": "ttdb",
                "file": path,
                "rel_file": os.path.relpath(path, self.game_dir),
                "index": found_idx,
                "hash64": target_h64,
                "width": w,
                "height": h,
                "mips": mips,
                "dxgi": dxgi,
                "dxgi_name": DXGI_INFO.get(dxgi, (f"DXGI_{dxgi}", 4, False))[0],
                "dim_type": dim_type,
                "tile_mode": tile_mode,
                "swizzle": "64KB_S" if tile_mode == 0 else "4KB_S",
                "chunks": tex_chunks,
            }
            self._ttdb_cache[target_h64] = info
            return info

        self._ttdb_cache[target_h64] = None
        return None

    def _ensure_ytd_index(self):
        if self._ytd_index is not None:
            return
        self._ytd_index = {}
        if not self.game_dir:
            return
        tex_rpf = os.path.join(self.game_dir, "textures.rpf")
        if not os.path.isfile(tex_rpf):
            return
        with open(tex_rpf, "rb") as f:
            data = f.read()
        for off in range(0x1000, len(data) - 0x20, 0x1000):
            if data[off : off + 16] != b"\x00" * 16 or data[off + 16 : off + 18] != b"\x78\xda":
                continue
            dobj = zlib.decompressobj()
            try:
                virt = dobj.decompress(data[off + 16 : min(len(data), off + 16 + 256 * 1024)])
            except Exception:
                continue
            if len(virt) < 0x40:
                continue
            vt, pmap = struct.unpack_from("<QQ", virt, 0x00)
            if vt != 0 or (pmap >> 28) != 5:
                continue
            h_ptr, h_cnt, _ = struct.unpack_from("<QHH", virt, 0x20)
            t_ptr, t_cnt, _ = struct.unpack_from("<QHH", virt, 0x30)
            if (h_ptr >> 28) != 5 or (t_ptr >> 28) != 5 or t_cnt == 0 or t_cnt != h_cnt or t_cnt > 4096:
                continue
            h_off = h_ptr & 0x0FFFFFFF
            t_off = t_ptr & 0x0FFFFFFF
            if h_off + t_cnt * 4 > len(virt) or t_off + t_cnt * 8 > len(virt):
                continue
            for i in range(t_cnt):
                h32 = struct.unpack_from("<I", virt, h_off + i * 4)[0]
                if h32 not in self._ytd_index:
                    self._ytd_index[h32] = (off, i)

    def extract_texture_rgba(
        self,
        ttdb_h64: Optional[int],
        ytd_h32: Optional[int],
        max_tex_size: int = 256,
        is_normal: bool = False,
        dump_dds_dir: Optional[str] = None,
    ) -> Optional[dict]:
        """Extract, deswizzle, and decode a texture to RGBA8 + PNG bytes."""
        # 1. Try TTDB (.ttpf) first
        if ttdb_h64:
            info = self.lookup_ttdb(ttdb_h64)
            if info and info["chunks"] and info["dim_type"] in (1, 5):
                dxgi = info["dxgi"]
                _, bpe, is_bc = DXGI_INFO.get(dxgi, ("UNKNOWN", 4, False))
                chunks = info["chunks"]
                n_ch = len(chunks)

                # Choose highest-res ZLIB streaming mip <= max_tex_size (or mip 0 if max_tex_size == 0);
                # if all mips <= max_tex_size are BCPack, fall back to smallest ZLIB mip above max_tex_size.
                chosen = None
                fallback_zlib = None
                for m in range(n_ch):
                    ch = chunks[n_ch - 1 - m]
                    mw = max(1, info["width"] >> m)
                    mh = max(1, info["height"] >> m)
                    with open(info["file"], "rb") as f:
                        f.seek(ch["file_offset"])
                        blob = f.read(ch["comp_size"])
                    if blob[:2] != b"\x78\xda":
                        continue
                    if max_tex_size > 0 and max(mw, mh) > max_tex_size and m < n_ch - 1:
                        fallback_zlib = (m, mw, mh, blob)
                        continue
                    chosen = (m, mw, mh, blob)
                    break
                if chosen is None:
                    chosen = fallback_zlib

                if chosen is not None:
                    m, mw, mh, blob = chosen
                    raw_tiled = zlib.decompress(blob)
                    ew = max(1, (mw + 3) // 4) if is_bc else mw
                    eh = max(1, (mh + 3) // 4) if is_bc else mh
                    linear = deswizzle_2d(raw_tiled, ew, eh, bpe, use_64kb=(info["tile_mode"] == 0))
                    if dump_dds_dir:
                        os.makedirs(dump_dds_dir, exist_ok=True)
                        dds_path = os.path.join(dump_dds_dir, f"ttdb_{ttdb_h64:016X}_{mw}x{mh}_{info['dxgi_name']}.dds")
                        with open(dds_path, "wb") as wf:
                            wf.write(build_dds_dx10_header(mw, mh, dxgi))
                            wf.write(linear)
                    rgba = decode_surface_to_rgba(linear, mw, mh, dxgi, is_normal=is_normal)
                    if rgba is not None:
                        png = encode_png_rgba(rgba, mw, mh)
                        return {
                            "source": f"{info['rel_file']}[{info['index']}]",
                            "width": mw,
                            "height": mh,
                            "mip_used": m,
                            "dxgi_name": info["dxgi_name"],
                            "png_bytes": png,
                        }

        # 2. Fallback to textures.rpf (.ytd) by ytd_hash32
        if ytd_h32 and self.game_dir:
            self._ensure_ytd_index()
            if self._ytd_index and ytd_h32 in self._ytd_index:
                rpf_off, entry_idx = self._ytd_index[ytd_h32]
                tex_rpf = os.path.join(self.game_dir, "textures.rpf")
                with open(tex_rpf, "rb") as f:
                    virt, phys, _ = read_rsc(f, rpf_off, read_phys=True)
                if virt and phys:
                    t_ptr, t_cnt, _ = struct.unpack_from("<QHH", virt, 0x30)
                    t_off = t_ptr & 0x0FFFFFFF
                    if entry_idx < t_cnt and t_off + entry_idx * 8 + 8 <= len(virt):
                        ep = struct.unpack_from("<Q", virt, t_off + entry_idx * 8)[0]
                        eo = ep & 0x0FFFFFFF
                        if eo + 0x70 <= len(virt):
                            elem_cnt, bpe = struct.unpack_from("<IH", virt, eo + 0x08)
                            phys_p = struct.unpack_from("<Q", virt, eo + 0x18)[0]
                            name_p = struct.unpack_from("<Q", virt, eo + 0x30)[0]
                            w, h, _, _, dxgi = struct.unpack_from("<HHHBB", virt, eo + 0x38)
                            swiz = virt[eo + 0x40]
                            dim_f = virt[eo + 0x60]
                            tname = read_cstr(virt, (name_p & 0x0FFFFFFF) + 8) or read_cstr(virt, name_p & 0x0FFFFFFF)
                            po = phys_p & 0x0FFFFFFF
                            psz = elem_cnt * bpe
                            if (phys_p >> 28) == 6 and po + psz <= len(phys):
                                _, info_bpe, is_bc = DXGI_INFO.get(dxgi, ("UNKNOWN", bpe, False))
                                use_bpe = bpe or info_bpe
                                ew = max(1, (w + 3) // 4) if is_bc else w
                                eh = max(1, (h + 3) // 4) if is_bc else h
                                raw_buf = phys[po : po + psz]
                                if swiz == 5 and dim_f in (0x41, 0x61):
                                    linear = deswizzle_2d(raw_buf, ew, eh, use_bpe, use_64kb=False)
                                else:
                                    linear = raw_buf[: ew * eh * use_bpe]
                                if dump_dds_dir:
                                    os.makedirs(dump_dds_dir, exist_ok=True)
                                    dds_path = os.path.join(dump_dds_dir, f"ytd_{ytd_h32:08X}_{safe_filename(tname)}.dds")
                                    with open(dds_path, "wb") as wf:
                                        wf.write(build_dds_dx10_header(w, h, dxgi))
                                        wf.write(linear)
                                rgba = decode_surface_to_rgba(linear, w, h, dxgi, is_normal=is_normal)
                                if rgba is not None:
                                    png = encode_png_rgba(rgba, w, h)
                                    return {
                                        "source": f"textures.rpf@0x{rpf_off:X}:{tname}",
                                        "width": w,
                                        "height": h,
                                        "mip_used": 0,
                                        "dxgi_name": DXGI_INFO.get(dxgi, (f"DXGI_{dxgi}", 4, False))[0],
                                        "png_bytes": png,
                                    }
        return None


# ---------------------------------------------------------------------------
# Geometric UV-Gradient Tangent Computation (for Verification)
# ---------------------------------------------------------------------------

def compute_uv_tangents(pos, uv, norms, tris):
    if not uv or not norms:
        return None
    nv = len(pos)
    tx = [0.0] * nv; ty = [0.0] * nv; tz = [0.0] * nv
    bx = [0.0] * nv; by = [0.0] * nv; bz = [0.0] * nv
    for i0, i1, i2 in tris:
        p0, p1, p2 = pos[i0], pos[i1], pos[i2]
        u0, u1, u2 = uv[i0], uv[i1], uv[i2]
        e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        du1, dv1 = u1[0] - u0[0], u1[1] - u0[1]
        du2, dv2 = u2[0] - u0[0], u2[1] - u0[1]
        det = du1 * dv2 - du2 * dv1
        if abs(det) < 1e-12:
            continue
        inv = 1.0 / det
        t_x = (dv2 * e1x - dv1 * e2x) * inv
        t_y = (dv2 * e1y - dv1 * e2y) * inv
        t_z = (dv2 * e1z - dv1 * e2z) * inv
        b_x = (-du2 * e1x + du1 * e2x) * inv
        b_y = (-du2 * e1y + du1 * e2y) * inv
        b_z = (-du2 * e1z + du1 * e2z) * inv
        for idx in (i0, i1, i2):
            tx[idx] += t_x; ty[idx] += t_y; tz[idx] += t_z
            bx[idx] += b_x; by[idx] += b_y; bz[idx] += b_z

    out = []
    for i in range(nv):
        nx, ny, nz = norms[i]
        d = tx[i] * nx + ty[i] * ny + tz[i] * nz
        ox, oy, oz = tx[i] - nx * d, ty[i] - ny * d, tz[i] - nz * d
        l = math.sqrt(ox * ox + oy * oy + oz * oz)
        if l > 1e-8:
            t = (ox / l, oy / l, oz / l)
            cx = ny * t[2] - nz * t[1]
            cy = nz * t[0] - nx * t[2]
            cz = nx * t[1] - ny * t[0]
            h = 1.0 if (cx * bx[i] + cy * by[i] + cz * bz[i]) >= 0.0 else -1.0
            out.append((t, h))
        else:
            out.append(None)
    return out


# ---------------------------------------------------------------------------
# Textured PBR glTF 2.0 (.glb) Builder & Validator
# ---------------------------------------------------------------------------

def _pick_shader_tex(sh: dict, preferred_names: Tuple[str, ...]):
    for pname in preferred_names:
        for t in sh["textures"]:
            if t["param_name"] == pname and (t["ttdb_hash64_int"] or t["ytd_hash32_int"]):
                return t
    return None


def _get_const_val(sh: dict, name: str):
    for c in sh["constants"]:
        if c["param_name"] == name and c["values"] is not None:
            return c["values"]
    return None


def build_pbr_glb(
    drw: dict,
    resolver: Optional[TextureResolver] = None,
    include_skin: bool = True,
    include_colors: bool = True,
    include_textures: bool = True,
    max_tex_size: int = 256,
    dump_dds_dir: Optional[str] = None,
):
    bin_buf = bytearray()
    buffer_views = []
    accessors = []
    images = []
    textures_gltf = []
    samplers_gltf = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
    tex_cache: Dict[Tuple[Any, Any, bool], int] = {}

    def append_bytes(raw: bytes, target=None) -> int:
        pad = align4(len(bin_buf)) - len(bin_buf)
        if pad:
            bin_buf.extend(b"\x00" * pad)
        offset = len(bin_buf)
        bin_buf.extend(raw)
        bv = {"buffer": 0, "byteOffset": offset, "byteLength": len(raw)}
        if target is not None:
            bv["target"] = target
        idx = len(buffer_views)
        buffer_views.append(bv)
        return idx

    def add_accessor(bv_idx: int, comp_type: int, count: int, acc_type: str,
                     min_v=None, max_v=None, normalized: bool = False) -> int:
        acc = {
            "bufferView": bv_idx,
            "byteOffset": 0,
            "componentType": comp_type,
            "count": count,
            "type": acc_type,
        }
        if normalized:
            acc["normalized"] = True
        if min_v is not None:
            acc["min"] = min_v
        if max_v is not None:
            acc["max"] = max_v
        idx = len(accessors)
        accessors.append(acc)
        return idx

    def add_embedded_texture(tref: dict, is_normal: bool = False) -> Optional[int]:
        if not include_textures or resolver is None or tref is None:
            return None
        key = (tref["ttdb_hash64_int"], tref["ytd_hash32_int"], is_normal)
        if key in tex_cache:
            return tex_cache[key]
        dec = resolver.extract_texture_rgba(
            tref["ttdb_hash64_int"], tref["ytd_hash32_int"],
            max_tex_size=max_tex_size, is_normal=is_normal, dump_dds_dir=dump_dds_dir,
        )
        if dec is None:
            tex_cache[key] = -1
            return None
        bv_idx = append_bytes(dec["png_bytes"], target=None)
        img_idx = len(images)
        images.append({
            "name": f"{tref['param_name']}_{dec['width']}x{dec['height']}",
            "mimeType": "image/png",
            "bufferView": bv_idx,
            "extras": {
                "rageSource": dec["source"],
                "rageDxgiFormat": dec["dxgi_name"],
                "rageMipUsed": dec["mip_used"],
            },
        })
        tex_idx = len(textures_gltf)
        textures_gltf.append({"sampler": 0, "source": img_idx})
        tex_cache[key] = tex_idx
        return tex_idx

    # Determine which shader indices are actually referenced by geometries
    used_shaders = {g["shader_index"] for g in drw["geoms"]}

    materials = []
    tex_stats = {"resolved": 0, "embedded_unique": 0}
    sg = drw.get("shader_group")
    if sg and sg["shaders"]:
        for sh in sg["shaders"]:
            tint = _get_const_val(sh, "tintOverride")
            base_color = [tint[0], tint[1], tint[2], 1.0] if tint and len(tint) >= 3 else [1.0, 1.0, 1.0, 1.0]
            bumpiness = _get_const_val(sh, "bumpiness")
            norm_scale = float(bumpiness[0]) if bumpiness else 1.0
            trans_rough = _get_const_val(sh, "transmission_roughness")
            rough_factor = float(trans_rough[0]) if trans_rough else 0.8

            pbr: Dict[str, Any] = {
                "baseColorFactor": [max(0.0, min(1.0, c)) for c in base_color],
                "metallicFactor": 0.0,
                "roughnessFactor": max(0.0, min(1.0, rough_factor)),
            }
            mat: Dict[str, Any] = {
                "name": f"shd_{sh['index']}_{sh['shader_name']}",
                "pbrMetallicRoughness": pbr,
            }

            if include_textures and resolver is not None and sh["index"] in used_shaders:
                diff_ref = _pick_shader_tex(sh, ("DiffuseTex", "DiffuseTex2", "DirtDiffuseTex"))
                if diff_ref is None:
                    # Fallback: first non-null bound texture that isn't bump/spec
                    for t in sh["textures"]:
                        if t["param_name"] not in ("BumpTex", "SpecularTex", "SpecularTex2", "TintPaletteTex") and (t["ttdb_hash64_int"] or t["ytd_hash32_int"]):
                            diff_ref = t
                            break
                bump_ref = _pick_shader_tex(sh, ("BumpTex",))
                spec_ref = _pick_shader_tex(sh, ("SpecularTex", "SpecularTex2"))
                emis_ref = _pick_shader_tex(sh, ("EmissiveTex",))

                ti_diff = add_embedded_texture(diff_ref, is_normal=False)
                if ti_diff is not None and ti_diff >= 0:
                    pbr["baseColorTexture"] = {"index": ti_diff}
                    tex_stats["resolved"] += 1

                ti_bump = add_embedded_texture(bump_ref, is_normal=True)
                if ti_bump is not None and ti_bump >= 0:
                    mat["normalTexture"] = {"index": ti_bump, "scale": norm_scale}
                    tex_stats["resolved"] += 1

                ti_spec = add_embedded_texture(spec_ref, is_normal=False)
                if ti_spec is not None and ti_spec >= 0:
                    pbr["metallicRoughnessTexture"] = {"index": ti_spec}
                    tex_stats["resolved"] += 1

                ti_emis = add_embedded_texture(emis_ref, is_normal=False)
                if ti_emis is not None and ti_emis >= 0:
                    em_col = _get_const_val(sh, "emissiveColorMultiplier") or [1.0, 1.0, 1.0]
                    mat["emissiveTexture"] = {"index": ti_emis}
                    mat["emissiveFactor"] = [max(0.0, min(1.0, c)) for c in em_col[:3]]
                    tex_stats["resolved"] += 1

            mat["extras"] = {
                "rageShaderHash": sh["shader_hash"],
                "rageShaderName": sh["shader_name"],
                "rageDrawBucket": sh["draw_bucket"],
                "rageParamBlockSize": sh["param_block_size"],
                "rageResolvedConstants": {
                    c["param_name"]: c["values"]
                    for c in sh["constants"]
                    if not c["param_name"].startswith("0x") and c["values"] is not None
                },
            }
            materials.append(mat)
    else:
        materials.append({
            "name": "default_material",
            "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.8, 0.8, 1.0], "metallicFactor": 0.0, "roughnessFactor": 0.8},
        })

    tex_stats["embedded_unique"] = len(images)

    skel = drw.get("skeleton") if include_skin else None
    has_skin = skel is not None and any(g["joints0"] is not None for g in drw["geoms"])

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
        ib_bv = append_bytes(ib_raw, target=34963)
        ib_acc = add_accessor(ib_bv, ib_comp, len(flat_idx), "SCALAR",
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
        pos_bv = append_bytes(bytes(pos_raw), target=34962)
        pos_acc = add_accessor(pos_bv, 5126, nv, "VEC3", min_v=pmin, max_v=pmax)

        attrs = {"POSITION": pos_acc}

        if g["normals"]:
            nrm_raw = bytearray(nv * 12)
            for i, (nx, ny, nz) in enumerate(g["normals"]):
                struct.pack_into("<3f", nrm_raw, i * 12, nx, ny, nz)
            attrs["NORMAL"] = add_accessor(append_bytes(bytes(nrm_raw), target=34962), 5126, nv, "VEC3")

        if g["tangents"]:
            tan_raw = bytearray(nv * 16)
            for i, (tx, ty, tz, tw) in enumerate(g["tangents"]):
                struct.pack_into("<4f", tan_raw, i * 16, tx, ty, tz, tw)
            attrs["TANGENT"] = add_accessor(append_bytes(bytes(tan_raw), target=34962), 5126, nv, "VEC4")

        if g["uv0"]:
            uv_raw = bytearray(nv * 8)
            for i, (u, v) in enumerate(g["uv0"]):
                struct.pack_into("<2f", uv_raw, i * 8, u, v)
            attrs["TEXCOORD_0"] = add_accessor(append_bytes(bytes(uv_raw), target=34962), 5126, nv, "VEC2")

        if g["uv1"]:
            uv1_raw = bytearray(nv * 8)
            for i, (u, v) in enumerate(g["uv1"]):
                struct.pack_into("<2f", uv1_raw, i * 8, u, v)
            attrs["TEXCOORD_1"] = add_accessor(append_bytes(bytes(uv1_raw), target=34962), 5126, nv, "VEC2")

        if include_colors and g["color0"]:
            col_raw = bytearray(nv * 4)
            for i, (r, gr, b, a) in enumerate(g["color0"]):
                struct.pack_into("<4B", col_raw, i * 4, r, gr, b, a)
            attrs["COLOR_0"] = add_accessor(append_bytes(bytes(col_raw), target=34962), 5121, nv, "VEC4", normalized=True)

        if has_skin and g["joints0"] is not None:
            j0_raw = bytearray(nv * 8)
            w0_raw = bytearray(nv * 16)
            for i in range(nv):
                struct.pack_into("<4H", j0_raw, i * 8, *g["joints0"][i])
                struct.pack_into("<4f", w0_raw, i * 16, *g["weights0"][i])
            attrs["JOINTS_0"] = add_accessor(append_bytes(bytes(j0_raw), target=34962), 5123, nv, "VEC4")
            attrs["WEIGHTS_0"] = add_accessor(append_bytes(bytes(w0_raw), target=34962), 5126, nv, "VEC4")

            if g["joints1"] is not None:
                j1_raw = bytearray(nv * 8)
                w1_raw = bytearray(nv * 16)
                for i in range(nv):
                    struct.pack_into("<4H", j1_raw, i * 8, *g["joints1"][i])
                    struct.pack_into("<4f", w1_raw, i * 16, *g["weights1"][i])
                attrs["JOINTS_1"] = add_accessor(append_bytes(bytes(j1_raw), target=34962), 5123, nv, "VEC4")
                attrs["WEIGHTS_1"] = add_accessor(append_bytes(bytes(w1_raw), target=34962), 5126, nv, "VEC4")

        mat_idx = g["shader_index"] if 0 <= g["shader_index"] < len(materials) else 0
        primitives.append({"attributes": attrs, "indices": ib_acc, "material": mat_idx, "mode": 4})

    mesh_node = {"name": drw["name"], "mesh": 0}
    nodes = [mesh_node]
    scene_nodes = [0]
    skins = []

    if has_skin:
        mesh_node["skin"] = 0
        joint_node_base = 1
        joint_indices = []
        children_map = {}
        for b in skel["bones"]:
            bi = b["index"]
            n_idx = joint_node_base + bi
            joint_indices.append(n_idx)
            qx, qy, qz, qw = b["rot"]
            ql = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
            rot = [qx / ql, qy / ql, qz / ql, qw / ql] if ql > 1e-8 else [0.0, 0.0, 0.0, 1.0]
            nodes.append({"name": b["name"], "translation": list(b["trn"]), "rotation": rot, "scale": list(b["scl"])})
            p = b["parent"]
            if p >= 0:
                children_map.setdefault(joint_node_base + p, []).append(n_idx)
            else:
                scene_nodes.append(n_idx)
        for parent_node_idx, child_list in children_map.items():
            nodes[parent_node_idx]["children"] = child_list

        ibm_raw = bytearray(skel["num_bones"] * 64)
        for bi, m16 in enumerate(skel["inv_bind_gltf"]):
            struct.pack_into("<16f", ibm_raw, bi * 64, *m16)
        ibm_acc = add_accessor(append_bytes(bytes(ibm_raw), target=None), 5126, skel["num_bones"], "MAT4")
        skins.append({"name": f"{drw['name']}_skeleton", "inverseBindMatrices": ibm_acc, "joints": joint_indices})

    pad = align4(len(bin_buf)) - len(bin_buf)
    if pad:
        bin_buf.extend(b"\x00" * pad)

    gltf: Dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "gta6-modding pbr_glb_builder.py (RAGE 9 PBR + Duff-ONB Tangents)"},
        "scene": 0,
        "scenes": [{"name": drw["name"], "nodes": scene_nodes}],
        "nodes": nodes,
        "meshes": [{"name": drw["name"], "primitives": primitives}],
        "materials": materials,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_buf)}],
    }
    if images:
        gltf["images"] = images
        gltf["textures"] = textures_gltf
        gltf["samplers"] = samplers_gltf
    if skins:
        gltf["skins"] = skins

    return gltf, bytes(bin_buf), tex_stats


def write_glb(gltf: dict, bin_bytes: bytes, out_path: str):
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


def validate_pbr_glb(path: str):
    """Validate GLB chunks, geometry, normals, tangent orthogonality, skinning, and embedded PNGs."""
    errors = []
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) < 28:
        return False, {"errors": ["GLB too small"]}
    magic, ver, total_len = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF" or ver != 2 or total_len != len(raw):
        errors.append("Invalid GLB header")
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
    skins = gltf.get("skins", [])
    num_joints = len(skins[0]["joints"]) if skins else 0

    def read_acc(acc_idx):
        acc = accs[acc_idx]
        bv = bvs[acc["bufferView"]]
        off = bv["byteOffset"] + acc.get("byteOffset", 0)
        cnt = acc["count"]
        comp = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}[acc["componentType"]]
        ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[acc["type"]]
        stride = struct.calcsize(f"<{ncomp}{comp}")
        return [struct.unpack_from(f"<{ncomp}{comp}", bin_bytes, off + i * stride) for i in range(cnt)]

    total_verts = total_tris = 0
    max_norm_err = max_tan_err = max_orth_err = max_w_err = 0.0
    oob_idx = oob_joint = 0

    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim["attributes"]
            pos = read_acc(attrs["POSITION"])
            nv = len(pos)
            total_verts += nv
            idxs = [x[0] for x in read_acc(prim["indices"])]
            total_tris += len(idxs) // 3
            for ix in idxs:
                if ix >= nv:
                    oob_idx += 1

            nrms = read_acc(attrs["NORMAL"]) if "NORMAL" in attrs else None
            if nrms:
                for nx, ny, nz in nrms:
                    l = math.sqrt(nx * nx + ny * ny + nz * nz)
                    max_norm_err = max(max_norm_err, abs(l - 1.0))

            if "TANGENT" in attrs:
                tans = read_acc(attrs["TANGENT"])
                for i, (tx, ty, tz, tw) in enumerate(tans):
                    l = math.sqrt(tx * tx + ty * ty + tz * tz)
                    max_tan_err = max(max_tan_err, abs(l - 1.0))
                    if tw not in (-1.0, 1.0):
                        errors.append(f"Invalid tangent handedness: {tw}")
                        break
                    if nrms:
                        nx, ny, nz = nrms[i]
                        max_orth_err = max(max_orth_err, abs(tx * nx + ty * ny + tz * nz))

            if "WEIGHTS_0" in attrs:
                w0 = read_acc(attrs["WEIGHTS_0"])
                j0 = read_acc(attrs["JOINTS_0"])
                w1 = read_acc(attrs["WEIGHTS_1"]) if "WEIGHTS_1" in attrs else None
                j1 = read_acc(attrs["JOINTS_1"]) if "JOINTS_1" in attrs else None
                for i in range(nv):
                    s = sum(w0[i]) + (sum(w1[i]) if w1 else 0.0)
                    max_w_err = max(max_w_err, abs(s - 1.0))
                    for j in j0[i]:
                        if j >= num_joints:
                            oob_joint += 1
                    if j1:
                        for j in j1[i]:
                            if j >= num_joints:
                                oob_joint += 1

    # Validate embedded PNG images
    valid_pngs = 0
    for img in gltf.get("images", []):
        bv = bvs[img["bufferView"]]
        png = bin_bytes[bv["byteOffset"] : bv["byteOffset"] + bv["byteLength"]]
        if len(png) < 33 or png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
            errors.append(f"Invalid PNG image {img.get('name')}")
            continue
        valid_pngs += 1

    if oob_idx:
        errors.append(f"OOB indices: {oob_idx}")
    if oob_joint:
        errors.append(f"OOB joints: {oob_joint}")
    if max_norm_err > 1e-3:
        errors.append(f"Normal err {max_norm_err}")
    if max_tan_err > 1e-3:
        errors.append(f"Tangent len err {max_tan_err}")
    if max_orth_err > 1e-3:
        errors.append(f"Tangent orthogonality err {max_orth_err}")
    if max_w_err > 1e-3:
        errors.append(f"Weight err {max_w_err}")

    return (len(errors) == 0), {
        "errors": errors,
        "file_bytes": len(raw),
        "verts": total_verts,
        "tris": total_tris,
        "materials": len(gltf.get("materials", [])),
        "images": valid_pngs,
        "joints": num_joints,
        "max_norm_err": max_norm_err,
        "max_tan_err": max_tan_err,
        "max_orth_err": max_orth_err,
        "max_weight_err": max_w_err,
    }


# ---------------------------------------------------------------------------
# CLI Subcommands
# ---------------------------------------------------------------------------

def cmd_verify_tangents(args):
    off = parse_int(args.offset)
    kind, _, _, drawables = load_drawables(args.rpf, off, lod_index=args.lod, index=args.index, export_all=args.all)
    print(f"Tangent Verification: {kind} @ 0x{off:X}")
    for drw in drawables:
        print(f"\nDrawable: {drw['name']} (LOD{drw['lod_index']}, {len(drw['geoms'])} geoms)")
        tot_n = tot_v1 = tot_gt9 = tot_hand_ok = 0
        sum_dot = sum_adot = sum_dot_v1 = 0.0
        max_orth = 0.0
        s11_n = 0; s11_sum = 0.0
        s19_n = 0; s19_sum = 0.0

        for g in drw["geoms"]:
            if not g["tangents"] or not g["normals"]:
                continue
            gt0 = compute_uv_tangents(g["positions"], g["uv0"], g["normals"], g["triangles"])
            if not gt0:
                continue
            gn = gv1 = ggt9 = ghand = 0
            gdot = gadot = gdot1 = 0.0
            gorth = 0.0
            for i, (t4, n, vld) in enumerate(zip(g["tangents"], g["normals"], g["tangent_valid"])):
                gorth = max(gorth, abs(t4[0] * n[0] + t4[1] * n[1] + t4[2] * n[2]))
                if gt0[i] is None:
                    continue
                gt, gh = gt0[i]
                d = t4[0] * gt[0] + t4[1] * gt[1] + t4[2] * gt[2]
                gn += 1; gdot += d; gadot += abs(d)
                if d > 0.9:
                    ggt9 += 1
                if t4[3] == gh:
                    ghand += 1
                if vld:
                    gv1 += 1; gdot1 += d
            if gn:
                print(
                    f"  geom[m{g['model_index']}_g{g['geom_index']}] n={gn:5d}  "
                    f"mean_dot={gdot/gn:+.5f} (b31=1:{gdot1/max(1,gv1):+.5f})  "
                    f"mean_|dot|={gadot/gn:.5f}  >0.9={100*ggt9/gn:5.1f}%  "
                    f"hand={100*ghand/gn:5.1f}%  max|T.N|={gorth:.2e}"
                )
                tot_n += gn; tot_v1 += gv1; tot_gt9 += ggt9; tot_hand_ok += ghand
                sum_dot += gdot; sum_adot += gadot; sum_dot_v1 += gdot1
                max_orth = max(max_orth, gorth)

            if g["tangent1"] and g["uv1"]:
                gt1 = compute_uv_tangents(g["positions"], g["uv1"], g["normals"], g["triangles"])
                if gt1:
                    for t4, ref in zip(g["tangent1"], gt1):
                        if ref is not None:
                            s11_sum += t4[0] * ref[0][0] + t4[1] * ref[0][1] + t4[2] * ref[0][2]
                            s11_n += 1
            if g["tangent2"] and g["uv3"]:
                gt3 = compute_uv_tangents(g["positions"], g["uv3"], g["normals"], g["triangles"])
                if gt3:
                    for t4, ref in zip(g["tangent2"], gt3):
                        if ref is not None:
                            s19_sum += t4[0] * ref[0][0] + t4[1] * ref[0][1] + t4[2] * ref[0][2]
                            s19_n += 1

        if tot_n:
            print(
                f"  AGGREGATE Slot 2 ({tot_n:,} verts): mean_dot={sum_dot/tot_n:+.5f} "
                f"(b31=1: {sum_dot_v1/max(1,tot_v1):+.5f}, {tot_v1:,}v)  "
                f"mean_|dot|={sum_adot/tot_n:.5f}  >0.9={100*tot_gt9/tot_n:5.1f}%  "
                f"hand={100*tot_hand_ok/tot_n:5.1f}%  max|T.N|={max_orth:.2e}"
            )
        if s11_n:
            print(f"  AGGREGATE Slot 11 (0x27) vs UV1 ({s11_n:,} verts): mean_dot={s11_sum/s11_n:+.5f}")
        if s19_n:
            print(f"  AGGREGATE Slot 19 (0x27) vs UV3 ({s19_n:,} verts): mean_dot={s19_sum/s19_n:+.5f}")


def cmd_inspect_shader(args):
    off = parse_int(args.offset)
    kind, _, _, drawables = load_drawables(args.rpf, off, lod_index=args.lod, index=args.index, export_all=False)
    use_ttdb = bool(args.game_dir) and not args.no_ttdb and os.path.isdir(args.game_dir)
    resolver = TextureResolver(args.game_dir) if use_ttdb else None
    drw = drawables[0]
    sg = drw.get("shader_group")
    if not sg:
        sys.exit("Drawable has no grmShaderGroup")

    print(f"Shader Inspection: {drw['name']} ({kind} @ 0x{off:X}, {len(sg['shaders'])} shaders)")
    for sh in sg["shaders"][: args.max_shaders]:
        print(
            f"\n[Shader {sh['index']}] hash={sh['shader_hash']} ({sh['shader_name']}) "
            f"tag={sh['tag']!r} cbuf={sh['param_block_size']}B bucket={sh['draw_bucket']} "
            f"samplers={len(sh['textures'])} consts={len(sh['constants'])}"
        )
        for t in sh["textures"]:
            if not t["ttdb_hash64_int"]:
                print(f"  TEX[{t['slot']:2d}] {t['param_name']:18s}  <NULL>")
                continue
            extra = ""
            if resolver:
                hit = resolver.lookup_ttdb(t["ttdb_hash64_int"])
                if hit:
                    codecs = ",".join(c["codec_name"] for c in hit["chunks"])
                    extra = f" -> {hit['rel_file']}[{hit['index']}] {hit['width']}x{hit['height']} {hit['dxgi_name']} {hit['swizzle']} [{codecs}]"
                else:
                    extra = " -> <TTDB miss; check textures.rpf>"
            print(f"  TEX[{t['slot']:2d}] {t['param_name']:18s}  ttdb={t['ttdb_hash64']} ytd={t['ytd_hash32']}{extra}")

        consts = sorted(sh["constants"], key=lambda x: x["offset"])
        shown = 0
        for c in consts:
            if args.resolved_only and c["param_name"].startswith("0x"):
                continue
            val_s = str(c["values"]) if c["values"] is not None else f"raw=0x{c['raw_hex']}"
            print(f"  CBUF +0x{c['offset']:03X} ({c['size']:2d}B) {c['param_name']:26s} = {val_s}")
            shown += 1
            if args.max_consts > 0 and shown >= args.max_consts:
                break


def cmd_export(args):
    off = parse_int(args.offset)
    kind, _, _, drawables = load_drawables(args.rpf, off, lod_index=args.lod, index=args.index, export_all=args.all)
    resolver = TextureResolver(args.game_dir) if (args.game_dir and not args.no_textures) else None
    print(f"Exporting PBR GLB: {kind} @ 0x{off:X} ({len(drawables)} drawable(s))")

    for drw in drawables:
        gltf, bin_bytes, tstats = build_pbr_glb(
            drw,
            resolver=resolver,
            include_skin=not args.no_skin,
            include_colors=not args.no_colors,
            include_textures=not args.no_textures,
            max_tex_size=args.max_tex_size,
            dump_dds_dir=args.dump_dds,
        )
        if len(drawables) > 1 or os.path.isdir(args.out):
            os.makedirs(args.out, exist_ok=True)
            out_path = os.path.join(args.out, f"{safe_filename(drw['name'])}.glb")
        else:
            parent = os.path.dirname(os.path.abspath(args.out))
            if parent:
                os.makedirs(parent, exist_ok=True)
            out_path = args.out

        write_glb(gltf, bin_bytes, out_path)
        ok, rep = validate_pbr_glb(out_path)
        status = "VALID" if ok else f"FAILED ({rep['errors']})"
        print(
            f"  -> {out_path} [{status}]  size={rep['file_bytes']:,}B  verts={rep['verts']:,}  "
            f"tris={rep['tris']:,}  mats={rep['materials']}  pngs={rep['images']} "
            f"(slots_bound={tstats['resolved']})  joints={rep['joints']}  "
            f"norm_err={rep['max_norm_err']:.2e}  tan_err={rep['max_tan_err']:.2e}  "
            f"orth_err={rep['max_orth_err']:.2e}  w_err={rep['max_weight_err']:.2e}"
        )
        if not ok:
            sys.exit(1)


def default_export_path(args) -> str:
    """D:\\GTA6-work\\pbr_glb_builder\\<archive>_<OFFSET>[_i<index>].glb, or the directory <archive>_<OFFSET> for --all."""
    stem = os.path.splitext(os.path.basename(args.rpf))[0]
    name = f"{stem}_{parse_int(args.offset):X}"
    if args.all:
        return gta6_paths.default_out_dir(TOOL, name)
    if args.index:
        name += f"_i{args.index}"
    return gta6_paths.default_out_dir(TOOL, f"{name}.glb")


def default_dds_dir(args) -> str:
    """D:\\GTA6-work\\pbr_glb_builder\\<archive>_<OFFSET>_dds (bare --dump-dds)."""
    stem = os.path.splitext(os.path.basename(args.rpf))[0]
    return gta6_paths.default_out_dir(TOOL, f"{stem}_{parse_int(args.offset):X}_dds")


def resolve_paths(args) -> None:
    """Fill path defaults after parsing: archive under --game-dir, export --out/--dump-dds, read-only guard."""
    gd = args.game_dir
    args.rpf = gta6_paths.resolve_archive(args.rpf, gd, DEFAULT_REL)
    if args.cmd != "export":
        return
    if not args.out:
        args.out = default_export_path(args)
        if args.all:  # keep directory semantics even when the .ydd holds one drawable
            gta6_paths.ensure_out_dir(args.out, gd)
    gta6_paths.check_out_path(args.out, gd)
    if args.dump_dds == "":  # bare --dump-dds
        args.dump_dds = default_dds_dir(args)
    if args.dump_dds:
        gta6_paths.check_out_path(args.dump_dds, gd)


def main():
    p = argparse.ArgumentParser(
        description="RAGE 9 (GTA VI) Tangent-Frame Verifier, Shader Inspector & Textured PBR GLB Exporter"
    )
    gta6_paths.add_game_dir_arg(p)
    sub = p.add_subparsers(dest="cmd", required=True)
    rpf_help = gta6_paths.archive_help(DEFAULT_REL, "RPF9 archive")

    pv = sub.add_parser("verify-tangents", help="Verify Slot 2 (0x21) Duff-ONB & Slot 11/19 (0x27) tangents")
    pv.add_argument("rpf", nargs="?", help=rpf_help)
    pv.add_argument("--offset", required=True, help="RSC offset (hex or dec)")
    pv.add_argument("--index", type=int, default=0, help="Drawable index for .ydd")
    pv.add_argument("--all", action="store_true", help="Verify all drawables in .ydd")
    pv.add_argument("--lod", type=int, default=0, help="LOD level (default 0)")
    gta6_paths.add_game_dir_arg(pv, suppress=True)
    pv.set_defaults(func=cmd_verify_tangents)

    ps = sub.add_parser("inspect-shader", help="Inspect grmShaderGroup textures, TTDB hits & cbuf parameters")
    ps.add_argument("rpf", nargs="?", help=rpf_help)
    ps.add_argument("--offset", required=True, help="RSC offset (hex or dec)")
    ps.add_argument("--index", type=int, default=0, help="Drawable index for .ydd")
    ps.add_argument("--lod", type=int, default=0, help="LOD level (default 0)")
    gta6_paths.add_game_dir_arg(ps, suppress=True)  # also the TTDB lookup root
    ps.add_argument("--no-ttdb", action="store_true", help="Skip the TTDB (.ttpf) lookup under --game-dir")
    ps.add_argument("--max-shaders", type=int, default=8, help="Max shaders to display")
    ps.add_argument("--max-consts", type=int, default=24, help="Max cbuf constants per shader (0 = all)")
    ps.add_argument("--resolved-only", action="store_true", help="Only print constants with resolved names")
    ps.set_defaults(func=cmd_inspect_shader)

    pe = sub.add_parser("export", help="Export textured PBR glTF 2.0 (.glb) with tangents & embedded PNGs")
    pe.add_argument("rpf", nargs="?", help=rpf_help)
    pe.add_argument("--offset", required=True, help="RSC offset (hex or dec)")
    pe.add_argument("--out", default=None, metavar="PATH",
                    help="Output .glb file or directory (default: "
                         + gta6_paths.default_out_dir(TOOL, "<archive>_<OFFSET>[_i<index>].glb")
                         + "; the directory <archive>_<OFFSET> with --all)")
    gta6_paths.add_game_dir_arg(pe, suppress=True)  # also the TTDB/YTD texture root
    pe.add_argument("--max-tex-size", type=int, default=256, help="Max texture dimension via streaming mip (0 = mip 0)")
    pe.add_argument("--dump-dds", nargs="?", const="", default=None, metavar="DIR",
                    help="Optional directory to also dump deswizzled DX10 .dds sidecars (bare flag: "
                         + gta6_paths.default_out_dir(TOOL, "<archive>_<OFFSET>_dds") + ")")
    pe.add_argument("--index", type=int, default=0, help="Drawable index for .ydd")
    pe.add_argument("--all", action="store_true", help="Export all drawables in .ydd")
    pe.add_argument("--lod", type=int, default=0, help="LOD level (default 0)")
    pe.add_argument("--no-textures", action="store_true", help="Skip texture extraction/embedding")
    pe.add_argument("--no-skin", action="store_true", help="Omit skeleton & skinning")
    pe.add_argument("--no-colors", action="store_true", help="Omit COLOR_0 vertex colors")
    pe.set_defaults(func=cmd_export)

    args = p.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
