#!/usr/bin/env python3
"""
gltf_export.py - RAGE 9 (.ydr / .ydd / .yft) Inspector, Normal Verifier & glTF 2.0 / GLB Exporter

Standalone Python 3 (stdlib-only) CLI for inspecting and exporting RAGE 9 drawables from
unencrypted RPF9-embedded RSC resources in the game dir (--game-dir; default env GTA6_DIR, else D:\\Games\\GTA6):
  - inspect        : Dump drawable, vertex buffer slots, skeleton/bone-palette, and grmShaderGroup materials
  - verify-normals : Quantitatively verify decoded Slot 2 (0x21 octahedral / 0x63 f32) normals vs face normals
  - export         : Export verified glTF 2.0 (.glb or .gltf + .bin) with positions, normals, UVs,
                     optional vertex colors, material metadata, and skeleton/skinning (JOINTS/WEIGHTS/IBM)
"""

import argparse
import json
import math
import os
import re
import struct
import sys
import zlib

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

TOOL = "gltf_export"
DEFAULT_REL = "levels.rpf"


# ---------------------------------------------------------------------------
# RSC9 / RPF9 Decompression & Pointer Helpers
# ---------------------------------------------------------------------------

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


def safe_filename(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return clean or "unnamed"


def parse_int(s: str) -> int:
    return int(s, 0)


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
    """Decompress multi-chunk virtual and physical segments of an RPF9 RSC resource at `base`."""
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
        # Multi-chunk virtual segments use 64 KB (0x10000) multiples until the final tail chunk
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
# Known RAGE 9 Sampler Parameter Hashes & Vertex Slot Metadata
# ---------------------------------------------------------------------------

KNOWN_SAMPLER_NAMES = {
    0xC8E8C282: "DiffuseTex",
    0x2C8D7182: "TintPaletteTex",
    0xC6F46E79: "SpecularTex",
    0x1E77BF4C: "BumpTex",
    0x739E3D0D: "SpecularTex2",
}

SLOT_SEMANTICS = {
    0: "POSITION",
    1: "COLOR0",
    2: "NORMAL_TBN",
    3: "TEXCOORD0",
    4: "TEXCOORD1",
    6: "BLENDWEIGHT0",
    7: "BLENDWEIGHT1",
    8: "BLENDINDICES0",
    9: "BLENDINDICES1",
    11: "TANGENT0",
    12: "COLOR1",
    13: "COLOR2",
    14: "TEXCOORD2",
    15: "TEXCOORD3",
    17: "EXTRA_17",
    19: "TANGENT1",
}

FMT_DESCRIPTIONS = {
    0x00: ("R8_UINT", 1),
    0x21: ("PACKED_TBN_10_10_10_2", 4),
    0x25: ("R8G8B8A8_UINT", 4),
    0x26: ("R8G8B8A8_UNORM", 4),
    0x27: ("PACKED_TANGENT_32", 4),
    0x28: ("R16G16_FLOAT", 4),
    0x42: ("POS_Q64 / R32G32_FLOAT", 8),
    0x4A: ("R16G16B16A16_UINT", 8),
    0x63: ("R32G32B32_FLOAT", 12),
    0x84: ("R32G32B32A32_16B", 16),
    0x8C: ("R32G32B32A32_16B", 16),
}


# ---------------------------------------------------------------------------
# Slot 2 (0x21) Packed 32-bit Octahedral TBN Decoding
# ---------------------------------------------------------------------------

def decode_slot2_oct_normal(v: int):
    """Decode Slot 2 (0x21) 32-bit packed TBN normal.

    Bit layout:
      [9:0]   = oct_x (10-bit UNORM -> [-1, +1])
      [19:10] = oct_y (10-bit UNORM -> [-1, +1])
      [29:20] = tangent angle (10-bit UNORM -> [0, 2*pi))
      [30]    = bitangent handedness sign (0 = -1, 1 = +1)
      [31]    = TBN mode/flag bit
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
        return (x / inv_len, y / inv_len, z / inv_len)
    return (0.0, 0.0, 1.0)


def decode_slot2_handedness(v: int) -> float:
    return 1.0 if ((v >> 30) & 1) else -1.0


# ---------------------------------------------------------------------------
# Skeleton Parser (crSkeletonData / crBoneData)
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

    bo = voff(p_bones)
    po = voff(p_par)
    mo_inv = voff(p_inv)
    mo_loc = voff(p_loc)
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
        dof, ext_flags, next_sib, parent_idx, idx, bone_id, mirror_idx, subtree_end = struct.unpack_from(
            "<HHhhHHHH", virt, o + 0x40
        )
        name = read_cstr(virt, voff(nptr)) if is_virt_ptr(nptr) else f"bone_{i}"
        if name:
            joaat_to_idx[joaat(name)] = i
        bones.append({
            "index": i,
            "name": name,
            "bone_id": bone_id,
            "parent": parent_idx,
            "rot": rot,
            "trn": trn,
            "scl": scl,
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
            # RAGE row-vector Mat34V (4 rows of 4 floats, row 3 = translation) has the exact
            # same 16-float memory layout as a glTF column-major MAT4 (col 3 = translation).
            m16 = [
                inv[0][0], inv[0][1], inv[0][2], 0.0,
                inv[1][0], inv[1][1], inv[1][2], 0.0,
                inv[2][0], inv[2][1], inv[2][2], 0.0,
                inv[3][0], inv[3][1], inv[3][2], 1.0,
            ]
            inv_bind_gltf.append(m16)
        max_mat_err = max_err

    return {
        "num_bones": num_bones,
        "bones": bones,
        "joaat_to_idx": joaat_to_idx,
        "inv_bind_gltf": inv_bind_gltf,
        "inv_bind_err": max_mat_err,
    }


# ---------------------------------------------------------------------------
# grmShaderGroup / grmShader / grcTextureReference Parser
# ---------------------------------------------------------------------------

def parse_shader_group(virt: bytes, sg_off: int):
    if sg_off < 0 or sg_off + 0x20 > len(virt):
        return None
    td_ptr = struct.unpack_from("<Q", virt, sg_off + 0x08)[0]
    sh_ptr, sh_cnt, _ = struct.unpack_from("<QHH", virt, sg_off + 0x10)
    if not is_virt_ptr(sh_ptr) or sh_cnt > 1024:
        return None

    embedded_textures = []
    if is_virt_ptr(td_ptr):
        tdo = voff(td_ptr)
        if tdo + 0x40 <= len(virt):
            th_ptr, th_cnt, _ = struct.unpack_from("<QHH", virt, tdo + 0x20)
            ti_ptr, ti_cnt, _ = struct.unpack_from("<QHH", virt, tdo + 0x30)
            if is_virt_ptr(ti_ptr) and 0 < ti_cnt <= 1024:
                for i in range(ti_cnt):
                    tp = struct.unpack_from("<Q", virt, voff(ti_ptr) + i * 8)[0]
                    th = struct.unpack_from("<I", virt, voff(th_ptr) + i * 4)[0] if is_virt_ptr(th_ptr) else 0
                    tname = ""
                    if is_virt_ptr(tp) and voff(tp) + 0x30 <= len(virt):
                        np = struct.unpack_from("<Q", virt, voff(tp) + 0x28)[0]
                        if is_virt_ptr(np):
                            tname = read_cstr(virt, voff(np))
                    embedded_textures.append({"hash32": th, "name": tname})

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
        sh_hash, tag = struct.unpack_from("<II", virt, sp)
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
                        "param_hash": f"0x{phash:08X}",
                        "param_name": pname,
                        "ttdb_hash64": None,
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
                                tinfo["ttdb_hash64"] = f"0x{ttdb_h64:016X}"
                                if is_virt_ptr(name_ptr):
                                    tinfo["name"] = read_cstr(virt, voff(name_ptr))
                                if mo >= 8:
                                    ytd_h32 = struct.unpack_from("<I", virt, mo - 8)[0]
                                    tinfo["ytd_hash32"] = f"0x{ytd_h32:08X}"
                    textures.append(tinfo)
                elif ptype == 0x03:
                    cb_off = (pmeta >> 8) & 0xFFF
                    cb_sz = (pmeta >> 20) & 0xFFF
                    vals = None
                    if cbuf_base is not None and cb_sz in (4, 8, 12, 16) and cbuf_base + cb_off + cb_sz <= len(virt):
                        n_f = cb_sz // 4
                        fs = struct.unpack_from(f"<{n_f}f", virt, cbuf_base + cb_off)
                        if all(math.isfinite(x) for x in fs):
                            vals = [round(x, 5) for x in fs]
                    constants.append({
                        "param_hash": f"0x{phash:08X}",
                        "offset": cb_off,
                        "size": cb_sz,
                        "values": vals,
                    })

        shaders.append({
            "index": si,
            "shader_hash": f"0x{sh_hash:08X}",
            "tag": virt[sp + 4 : sp + 8].decode("ascii", errors="replace"),
            "param_block_size": param_block_size,
            "draw_bucket": draw_bucket,
            "textures": textures,
            "constants": constants,
        })

    return {
        "embedded_textures": embedded_textures,
        "shaders": shaders,
    }


# ---------------------------------------------------------------------------
# Geometry & Drawable Parser (.ydr / .ydd / .yft)
# ---------------------------------------------------------------------------

def decode_ydr_geometry(virt: bytes, phys: bytes, geom_off: int, bone_palette=None, skel=None):
    if geom_off + 0x90 > len(virt):
        return None

    geom_mat_cnt = struct.unpack_from("<I", virt, geom_off + 0x2C)[0]
    ml_info_ptr = struct.unpack_from("<Q", virt, geom_off + 0x40)[0]
    vb_elem_cnt, vb_bpe, _ = struct.unpack_from("<IHH", virt, geom_off + 0x58)
    vb_phys_ptr = struct.unpack_from("<Q", virt, geom_off + 0x68)[0]

    if not is_virt_ptr(ml_info_ptr) or not is_phys_ptr(vb_phys_ptr):
        return None

    vb_off = poff(vb_phys_ptr)
    vb_size = vb_elem_cnt * vb_bpe
    if vb_off + 0x80 > len(phys):
        return None

    # 22-slot SoA vertex stream descriptor table:
    #   stream_rel_offset = (desc >> 8) << 1   (2-byte aligned offset from vb_off)
    #   stream_format     = desc & 0xFF        (8-bit format code)
    descs = struct.unpack_from("<22I", phys, vb_off)
    slots = {}
    for si, dval in enumerate(descs):
        if dval != 0:
            slots[si] = ((dval >> 8) << 1, dval & 0xFF)

    if 0 not in slots:
        return None
    pos_rel_off, pos_fmt = slots[0]

    # Meshlet / Index buffer descriptor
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
    oob_indices = 0
    for m in range(ml_cnt):
        v_off, p_start = meshlets[m]
        p_end = meshlets[m + 1][1] if (m + 1 < ml_cnt) else total_prims
        for ti in range(p_start, p_end):
            packed = struct.unpack_from("<I", phys, prim_arr_off + ti * 4)[0]
            l0 = packed & 0x7F
            l1 = (packed >> 7) & 0x7F
            l2 = (packed >> 14) & 0x7F
            if v_off + l0 >= total_vidxs or v_off + l1 >= total_vidxs or v_off + l2 >= total_vidxs:
                oob_indices += 1
                continue
            triangles.append((vidxs[v_off + l0], vidxs[v_off + l1], vidxs[v_off + l2]))

    # Slot 0: Positions
    positions = []
    axis_mode = None
    if pos_fmt == 0x42:
        if vb_off + pos_rel_off + vert_count * 8 > len(phys):
            return None
        ox, oy, oz, axis = struct.unpack_from("<3fI", phys, vb_off + 0x60)
        sx, sy, sz, _ = struct.unpack_from("<4f", phys, vb_off + 0x70)
        axis_mode = axis
        qs = struct.unpack_from(f"<{vert_count}Q", phys, vb_off + pos_rel_off)
        for q in qs:
            # Verified RAGE 9 64-bit quantized position bit layout:
            #   u (24-bit) = bits 8..31
            #   v (24-bit) = (bits 32..47 << 8) | bits 0..7
            #   w (16-bit) = bits 48..63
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
        axis_mode = "f32"
        for i in range(vert_count):
            positions.append(struct.unpack_from("<3f", phys, vb_off + pos_rel_off + i * 12))
    else:
        return None

    # Slot 2: Normals (0x21 packed octahedral TBN or 0x63 uncompressed float32x3)
    normals = None
    handedness = None
    normal_fmt = None
    if 2 in slots:
        n_rel_off, n_fmt = slots[2]
        normal_fmt = n_fmt
        if n_fmt == 0x21 and vb_off + n_rel_off + vert_count * 4 <= len(phys):
            raw_n = struct.unpack_from(f"<{vert_count}I", phys, vb_off + n_rel_off)
            normals = [decode_slot2_oct_normal(v) for v in raw_n]
            handedness = [decode_slot2_handedness(v) for v in raw_n]
        elif n_fmt == 0x63 and vb_off + n_rel_off + vert_count * 12 <= len(phys):
            normals = []
            for i in range(vert_count):
                nx, ny, nz = struct.unpack_from("<3f", phys, vb_off + n_rel_off + i * 12)
                l = math.sqrt(nx * nx + ny * ny + nz * nz)
                normals.append((nx / l, ny / l, nz / l) if l > 1e-12 else (0.0, 0.0, 1.0))

    # Slot 3 (UV0) & Slot 4 (UV1)
    def _decode_uv(slot_id):
        if slot_id not in slots:
            return None
        off_s, fmt_s = slots[slot_id]
        if fmt_s == 0x42 and vb_off + off_s + vert_count * 8 <= len(phys):
            return [struct.unpack_from("<2f", phys, vb_off + off_s + i * 8) for i in range(vert_count)]
        if fmt_s == 0x28 and vb_off + off_s + vert_count * 4 <= len(phys):
            out = []
            for i in range(vert_count):
                u, v = struct.unpack_from("<2e", phys, vb_off + off_s + i * 4)
                out.append((u if math.isfinite(u) else 0.0, v if math.isfinite(v) else 0.0))
            return out
        return None

    uv0 = _decode_uv(3)
    uv1 = _decode_uv(4)

    # Slot 1: COLOR0 (0x26 = R8G8B8A8_UNORM)
    color0 = None
    if 1 in slots:
        c_off, c_fmt = slots[1]
        if c_fmt == 0x26 and vb_off + c_off + vert_count * 4 <= len(phys):
            color0 = [struct.unpack_from("<4B", phys, vb_off + c_off + i * 4) for i in range(vert_count)]

    # Skinning: Slots 6/7 (BLENDWEIGHT0/1) & Slots 8/9 (BLENDINDICES0/1)
    joints0 = None
    weights0 = None
    joints1 = None
    weights1 = None
    if 8 in slots and skel is not None:
        i0_off, i0_fmt = slots[8]
        num_bones = skel["num_bones"]

        def _map_bone(bi: int) -> int:
            if bone_palette is not None and bi < len(bone_palette):
                mapped = bone_palette[bi]
                return mapped if 0 <= mapped < num_bones else 0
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
            # Rigid single-bone attachment (1 byte per vertex, weight = 1.0)
            joints0 = [(_map_bone(phys[vb_off + i0_off + vi]), 0, 0, 0) for vi in range(vert_count)]
            weights0 = [(1.0, 0.0, 0.0, 0.0)] * vert_count

    return {
        "positions": positions,
        "normals": normals,
        "handedness": handedness,
        "normal_fmt": normal_fmt,
        "uv0": uv0,
        "uv1": uv1,
        "color0": color0,
        "joints0": joints0,
        "weights0": weights0,
        "joints1": joints1,
        "weights1": weights1,
        "triangles": triangles,
        "meshlet_count": ml_cnt,
        "meshlet_flag": ml_flag,
        "pos_fmt": pos_fmt,
        "axis_mode": axis_mode,
        "slots": {k: (hex(v[1]), v[0]) for k, v in slots.items()},
        "vb_size": vb_size,
        "oob_indices": oob_indices,
        "geom_mat_cnt": geom_mat_cnt,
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
    model_palettes = []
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

        # Resolve per-model bone palette (grmModel + 0x28: uint32[mat_cnt] sorted joaat(bone_name))
        bone_palette = None
        pal_mode = "none"
        if skel is not None and mat_cnt > 0 and is_virt_ptr(pal_ptr):
            po = voff(pal_ptr)
            if po + mat_cnt * 4 <= len(virt):
                u32s = struct.unpack_from(f"<{mat_cnt}I", virt, po)
                mapped = [skel["joaat_to_idx"].get(h, -1) for h in u32s]
                hits = sum(1 for x in mapped if x >= 0)
                if hits > 0 and hits == mat_cnt:
                    bone_palette = mapped
                    pal_mode = f"joaat32({hits}/{mat_cnt})"
                elif mat_cnt == skel["num_bones"]:
                    pal_mode = f"direct({mat_cnt})"
        model_palettes.append((mi, mat_cnt, pal_mode))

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
        "sphere": sphere,
        "aabb_min": bmin,
        "aabb_max": bmax,
        "avail_lods": avail_lods,
        "lod_index": lod_index,
        "skeleton": skel,
        "shader_group": shader_group,
        "model_palettes": model_palettes,
        "geoms": geoms,
    }


def parse_ydd_entries(virt: bytes):
    if len(virt) < 0x40:
        return None
    vtable, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vtable != 0 or not is_virt_ptr(pmap):
        return None
    if struct.unpack_from("<Q", virt, 0x10)[0] != 0:
        return None
    h_ptr, h_cnt, _ = struct.unpack_from("<QHH", virt, 0x20)
    d_ptr, d_cnt, _ = struct.unpack_from("<QHH", virt, 0x30)
    if not (is_virt_ptr(h_ptr) and is_virt_ptr(d_ptr)) or d_cnt == 0 or d_cnt != h_cnt or d_cnt > 1024:
        return None
    ho = voff(h_ptr)
    do = voff(d_ptr)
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

    # 1. Try pgDictionary<rmcDrawable> (.ydd)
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

    # 2. Try standalone rmcDrawable (.ydr)
    drw = parse_rmc_drawable_full(virt, phys, 0, lod_index=lod_index)
    if drw:
        return "rmcDrawable (.ydr)", virt, phys, [drw]

    # 3. Try fragType (.yft) with embedded rmcDrawable at +0x18
    if len(virt) >= 0x30:
        dptr = struct.unpack_from("<Q", virt, 0x18)[0]
        if is_virt_ptr(dptr):
            drw = parse_rmc_drawable_full(virt, phys, voff(dptr), lod_index=lod_index)
            if drw:
                return "fragType (.yft)", virt, phys, [drw]

    sys.exit(f"Error: resource at 0x{offset:X} is not a recognized .ydr, .ydd, or .yft drawable")


# ---------------------------------------------------------------------------
# Normal Verification Helper
# ---------------------------------------------------------------------------

def verify_geom_normals(g: dict):
    pos = g["positions"]
    tris = g["triangles"]
    norms = g["normals"]
    if not norms:
        return None

    min_len = 1e30
    max_len = 0.0
    non_finite = 0
    for nx, ny, nz in norms:
        if not (math.isfinite(nx) and math.isfinite(ny) and math.isfinite(nz)):
            non_finite += 1
            continue
        l = math.sqrt(nx * nx + ny * ny + nz * nz)
        if l < min_len:
            min_len = l
        if l > max_len:
            max_len = l

    dots = []
    adots = []
    for i0, i1, i2 in tris:
        p0, p1, p2 = pos[i0], pos[i1], pos[i2]
        e1 = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
        e2 = (p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2])
        fnx = e1[1] * e2[2] - e1[2] * e2[1]
        fny = e1[2] * e2[0] - e1[0] * e2[2]
        fnz = e1[0] * e2[1] - e1[1] * e2[0]
        fl = math.sqrt(fnx * fnx + fny * fny + fnz * fnz)
        if fl < 1e-10:
            continue
        n0, n1, n2 = norms[i0], norms[i1], norms[i2]
        anx, any_, anz = n0[0] + n1[0] + n2[0], n0[1] + n1[1] + n2[1], n0[2] + n1[2] + n2[2]
        al = math.sqrt(anx * anx + any_ * any_ + anz * anz)
        if al < 1e-8:
            continue
        d = (anx * fnx + any_ * fny + anz * fnz) / (al * fl)
        dots.append(d)
        adots.append(abs(d))

    if not dots:
        return None
    n = len(dots)
    return {
        "tri_count": n,
        "min_len": min_len,
        "max_len": max_len,
        "non_finite": non_finite,
        "mean_dot": sum(dots) / n,
        "mean_abs_dot": sum(adots) / n,
        "pct_gt_09": sum(1 for d in dots if d > 0.9) * 100.0 / n,
        "pct_lt_neg09": sum(1 for d in dots if d < -0.9) * 100.0 / n,
        "pct_abs_gt_09": sum(1 for d in adots if d > 0.9) * 100.0 / n,
    }


# ---------------------------------------------------------------------------
# glTF 2.0 / GLB Builder & Validator
# ---------------------------------------------------------------------------

def build_gltf_payload(drw: dict, include_skin: bool = True, include_colors: bool = True):
    bin_buf = bytearray()
    buffer_views = []
    accessors = []

    def append_bytes(raw: bytes, target=None) -> int:
        pad = align4(len(bin_buf)) - len(bin_buf)
        if pad:
            bin_buf.extend(b"\x00" * pad)
        offset = len(bin_buf)
        bin_buf.extend(raw)
        bv = {"buffer": 0, "byteOffset": offset, "byteLength": len(raw)}
        if target is not None:
            bv["target"] = target
        bv_idx = len(buffer_views)
        buffer_views.append(bv)
        return bv_idx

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

    # Materials from grmShaderGroup
    materials = []
    sg = drw.get("shader_group")
    if sg and sg["shaders"]:
        for sh in sg["shaders"]:
            materials.append({
                "name": f"shd_{sh['index']}_{sh['shader_hash']}",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.8, 0.8, 0.8, 1.0],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.8,
                },
                "extras": {
                    "rageShaderHash": sh["shader_hash"],
                    "rageDrawBucket": sh["draw_bucket"],
                    "rageParamBlockSize": sh["param_block_size"],
                    "rageTextures": sh["textures"],
                    "rageConstants": sh["constants"][:32],
                },
            })
    else:
        materials.append({
            "name": "default_material",
            "pbrMetallicRoughness": {
                "baseColorFactor": [0.8, 0.8, 0.8, 1.0],
                "metallicFactor": 0.0,
                "roughnessFactor": 0.8,
            },
        })

    # Determine if any geometry actually has skinning data
    skel = drw.get("skeleton") if include_skin else None
    has_skin = skel is not None and any(g["joints0"] is not None for g in drw["geoms"])

    # Mesh primitives
    primitives = []
    for g in drw["geoms"]:
        positions = g["positions"]
        triangles = g["triangles"]
        if not positions or not triangles:
            continue
        nv = len(positions)
        nt = len(triangles)

        # Indices (ARRAY_BUFFER=34962, ELEMENT_ARRAY_BUFFER=34963)
        flat_idx = [i for tri in triangles for i in tri]
        if nv <= 65535:
            ib_raw = struct.pack(f"<{len(flat_idx)}H", *flat_idx)
            ib_comp = 5123  # UNSIGNED_SHORT
        else:
            ib_raw = struct.pack(f"<{len(flat_idx)}I", *flat_idx)
            ib_comp = 5125  # UNSIGNED_INT
        ib_bv = append_bytes(ib_raw, target=34963)
        ib_acc = add_accessor(ib_bv, ib_comp, len(flat_idx), "SCALAR",
                              min_v=[min(flat_idx)], max_v=[max(flat_idx)])

        # POSITION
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

        # NORMAL
        if g["normals"]:
            nrm_raw = bytearray(nv * 12)
            for i, (nx, ny, nz) in enumerate(g["normals"]):
                struct.pack_into("<3f", nrm_raw, i * 12, nx, ny, nz)
            nrm_bv = append_bytes(bytes(nrm_raw), target=34962)
            attrs["NORMAL"] = add_accessor(nrm_bv, 5126, nv, "VEC3")

        # TEXCOORD_0 & TEXCOORD_1
        if g["uv0"]:
            uv_raw = bytearray(nv * 8)
            for i, (u, v) in enumerate(g["uv0"]):
                struct.pack_into("<2f", uv_raw, i * 8, u, v)
            uv_bv = append_bytes(bytes(uv_raw), target=34962)
            attrs["TEXCOORD_0"] = add_accessor(uv_bv, 5126, nv, "VEC2")

        if g["uv1"]:
            uv1_raw = bytearray(nv * 8)
            for i, (u, v) in enumerate(g["uv1"]):
                struct.pack_into("<2f", uv1_raw, i * 8, u, v)
            uv1_bv = append_bytes(bytes(uv1_raw), target=34962)
            attrs["TEXCOORD_1"] = add_accessor(uv1_bv, 5126, nv, "VEC2")

        # COLOR_0
        if include_colors and g["color0"]:
            col_raw = bytearray(nv * 4)
            for i, (r, gr, b, a) in enumerate(g["color0"]):
                struct.pack_into("<4B", col_raw, i * 4, r, gr, b, a)
            col_bv = append_bytes(bytes(col_raw), target=34962)
            attrs["COLOR_0"] = add_accessor(col_bv, 5121, nv, "VEC4", normalized=True)

        # Skinning attributes (JOINTS_0, WEIGHTS_0, and optional JOINTS_1, WEIGHTS_1)
        if has_skin and g["joints0"] is not None:
            j0_raw = bytearray(nv * 8)
            w0_raw = bytearray(nv * 16)
            for i in range(nv):
                struct.pack_into("<4H", j0_raw, i * 8, *g["joints0"][i])
                struct.pack_into("<4f", w0_raw, i * 16, *g["weights0"][i])
            j0_bv = append_bytes(bytes(j0_raw), target=34962)
            w0_bv = append_bytes(bytes(w0_raw), target=34962)
            attrs["JOINTS_0"] = add_accessor(j0_bv, 5123, nv, "VEC4")
            attrs["WEIGHTS_0"] = add_accessor(w0_bv, 5126, nv, "VEC4")

            if g["joints1"] is not None:
                j1_raw = bytearray(nv * 8)
                w1_raw = bytearray(nv * 16)
                for i in range(nv):
                    struct.pack_into("<4H", j1_raw, i * 8, *g["joints1"][i])
                    struct.pack_into("<4f", w1_raw, i * 16, *g["weights1"][i])
                j1_bv = append_bytes(bytes(j1_raw), target=34962)
                w1_bv = append_bytes(bytes(w1_raw), target=34962)
                attrs["JOINTS_1"] = add_accessor(j1_bv, 5123, nv, "VEC4")
                attrs["WEIGHTS_1"] = add_accessor(w1_bv, 5126, nv, "VEC4")

        mat_idx = g["shader_index"] if 0 <= g["shader_index"] < len(materials) else 0
        primitives.append({
            "attributes": attrs,
            "indices": ib_acc,
            "material": mat_idx,
            "mode": 4,
        })

    # Scene graph: node 0 = mesh node, nodes 1..N = skeleton joints (if skinned)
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
            # Normalize rest rotation quaternion for glTF compliance
            qx, qy, qz, qw = b["rot"]
            ql = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
            if ql > 1e-8:
                rot = [qx / ql, qy / ql, qz / ql, qw / ql]
            else:
                rot = [0.0, 0.0, 0.0, 1.0]
            jnode = {
                "name": b["name"],
                "translation": list(b["trn"]),
                "rotation": rot,
                "scale": list(b["scl"]),
            }
            nodes.append(jnode)
            p = b["parent"]
            if p >= 0:
                children_map.setdefault(joint_node_base + p, []).append(n_idx)
            else:
                scene_nodes.append(n_idx)

        for parent_node_idx, child_list in children_map.items():
            nodes[parent_node_idx]["children"] = child_list

        # Inverse bind matrices (MAT4 column-major)
        ibm_raw = bytearray(skel["num_bones"] * 64)
        for bi, m16 in enumerate(skel["inv_bind_gltf"]):
            struct.pack_into("<16f", ibm_raw, bi * 64, *m16)
        ibm_bv = append_bytes(bytes(ibm_raw), target=None)
        ibm_acc = add_accessor(ibm_bv, 5126, skel["num_bones"], "MAT4")

        skins.append({
            "name": f"{drw['name']}_skeleton",
            "inverseBindMatrices": ibm_acc,
            "joints": joint_indices,
        })

    # Pad final binary buffer to 4 bytes
    pad = align4(len(bin_buf)) - len(bin_buf)
    if pad:
        bin_buf.extend(b"\x00" * pad)

    gltf = {
        "asset": {
            "version": "2.0",
            "generator": "gta6-modding gltf_export.py (RAGE 9 native Z-up)",
        },
        "scene": 0,
        "scenes": [{"name": drw["name"], "nodes": scene_nodes}],
        "nodes": nodes,
        "meshes": [{"name": drw["name"], "primitives": primitives}],
        "materials": materials,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_buf)}],
    }
    if skins:
        gltf["skins"] = skins

    return gltf, bytes(bin_buf)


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


def write_gltf_separate(gltf: dict, bin_bytes: bytes, out_path: str):
    bin_path = os.path.splitext(out_path)[0] + ".bin"
    gltf = dict(gltf)
    gltf["buffers"] = [{"uri": os.path.basename(bin_path), "byteLength": len(bin_bytes)}]
    with open(bin_path, "wb") as bf:
        bf.write(bin_bytes)
    with open(out_path, "w", encoding="utf-8", newline="\n") as jf:
        json.dump(gltf, jf, indent=2)
    return bin_path


def validate_gltf_file(path: str):
    """Validate an exported .glb or .gltf (+ .bin) file on disk. Returns (ok, summary_dict)."""
    errors = []
    if path.lower().endswith(".glb"):
        with open(path, "rb") as f:
            raw = f.read()
        if len(raw) < 28:
            return False, {"errors": ["GLB file too small"]}
        magic, ver, total_len = struct.unpack_from("<4sII", raw, 0)
        if magic != b"glTF" or ver != 2 or total_len != len(raw):
            errors.append(f"Invalid GLB header: magic={magic!r}, ver={ver}, len={total_len} vs {len(raw)}")
        jlen, jtype = struct.unpack_from("<I4s", raw, 12)
        if jtype != b"JSON" or jlen % 4 != 0:
            errors.append("Invalid JSON chunk header/alignment")
        gltf = json.loads(raw[20 : 20 + jlen].decode("utf-8"))
        boff = 20 + jlen
        blen, btype = struct.unpack_from("<I4s", raw, boff)
        if btype != b"BIN\x00" or blen % 4 != 0:
            errors.append("Invalid BIN chunk header/alignment")
        bin_bytes = raw[boff + 8 : boff + 8 + blen]
    else:
        with open(path, "r", encoding="utf-8") as f:
            gltf = json.load(f)
        bin_uri = gltf["buffers"][0]["uri"]
        bin_path = os.path.join(os.path.dirname(os.path.abspath(path)), bin_uri)
        with open(bin_path, "rb") as bf:
            bin_bytes = bf.read()

    if gltf.get("asset", {}).get("version") != "2.0":
        errors.append("asset.version != 2.0")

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

    total_verts = 0
    total_tris = 0
    max_norm_err = 0.0
    max_w_err = 0.0
    max_pos_bound_err = 0.0
    oob_idx = 0
    oob_joint = 0

    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim["attributes"]
            pos_acc_idx = attrs["POSITION"]
            pos = read_acc(pos_acc_idx)
            nv = len(pos)
            total_verts += nv

            # Verify POSITION min/max
            pacc = accs[pos_acc_idx]
            mn = [min(p[k] for p in pos) for k in range(3)]
            mx = [max(p[k] for p in pos) for k in range(3)]
            for k in range(3):
                if not (math.isfinite(mn[k]) and math.isfinite(mx[k])):
                    errors.append("Non-finite POSITION")
                max_pos_bound_err = max(max_pos_bound_err, abs(mn[k] - pacc["min"][k]), abs(mx[k] - pacc["max"][k]))

            # Verify indices
            idxs = [x[0] for x in read_acc(prim["indices"])]
            total_tris += len(idxs) // 3
            for ix in idxs:
                if ix >= nv:
                    oob_idx += 1

            # Verify NORMAL unit length
            if "NORMAL" in attrs:
                nrms = read_acc(attrs["NORMAL"])
                for nx, ny, nz in nrms:
                    if not (math.isfinite(nx) and math.isfinite(ny) and math.isfinite(nz)):
                        errors.append("Non-finite NORMAL")
                        break
                    l = math.sqrt(nx * nx + ny * ny + nz * nz)
                    max_norm_err = max(max_norm_err, abs(l - 1.0))

            # Verify JOINTS & WEIGHTS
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

    if oob_idx:
        errors.append(f"OOB triangle indices: {oob_idx}")
    if oob_joint:
        errors.append(f"OOB joint indices: {oob_joint}")
    if max_norm_err > 1e-3:
        errors.append(f"Normal unit-length error too high: {max_norm_err}")
    if max_w_err > 1e-3:
        errors.append(f"Weight sum error too high: {max_w_err}")
    if max_pos_bound_err > 1e-5:
        errors.append(f"POSITION min/max mismatch: {max_pos_bound_err}")

    return (len(errors) == 0), {
        "errors": errors,
        "verts": total_verts,
        "tris": total_tris,
        "materials": len(gltf.get("materials", [])),
        "joints": num_joints,
        "max_norm_err": max_norm_err,
        "max_weight_err": max_w_err,
        "max_pos_bound_err": max_pos_bound_err,
        "file_bytes": os.path.getsize(path),
    }


# ---------------------------------------------------------------------------
# CLI Commands
# ---------------------------------------------------------------------------

def cmd_inspect(args):
    off = parse_int(args.offset)
    kind, virt, phys, drawables = load_drawables(
        args.rpf, off, lod_index=args.lod, index=args.index, export_all=args.all
    )
    print(f"Resource: {kind} @ 0x{off:X} (virt={len(virt):,} B, phys={len(phys):,} B)")
    for drw in drawables:
        skel = drw["skeleton"]
        sg = drw["shader_group"]
        total_v = sum(len(g["positions"]) for g in drw["geoms"])
        total_t = sum(len(g["triangles"]) for g in drw["geoms"])
        print(f"\nDrawable: {drw['name']}  LOD{drw['lod_index']} (avail={drw['avail_lods']})  "
              f"geoms={len(drw['geoms'])}  verts={total_v:,}  tris={total_t:,}")
        if skel:
            err_s = f"{skel['inv_bind_err']:.2e}" if skel["inv_bind_err"] is not None else "n/a"
            print(f"  Skeleton: {skel['num_bones']} bones (inv_bind_err={err_s})  palettes={drw['model_palettes']}")
        for g in drw["geoms"]:
            skin_s = "8-bone" if g["joints1"] else ("4-bone" if g["joints0"] else "static")
            slot_str = ", ".join(f"{k}:{v[0]}" for k, v in sorted(g["slots"].items()))
            print(f"  geom[m{g['model_index']}_g{g['geom_index']}] shd={g['shader_index']:2d}  "
                  f"v={len(g['positions']):5d}  t={len(g['triangles']):5d}  skin={skin_s:6s}  "
                  f"pos=0x{g['pos_fmt']:02X}({g['axis_mode']})  slots=[{slot_str}]")
        if sg:
            print(f"  grmShaderGroup: {len(sg['shaders'])} shader(s), {len(sg['embedded_textures'])} embedded tex")
            for sh in sg["shaders"][:args.max_shaders]:
                print(f"    shader[{sh['index']:2d}] hash={sh['shader_hash']} tag={sh['tag']!r} "
                      f"cbuf={sh['param_block_size']}B bucket={sh['draw_bucket']} "
                      f"tex={len(sh['textures'])} consts={len(sh['constants'])}")
                for t in sh["textures"]:
                    if t["ttdb_hash64"]:
                        print(f"      tex[{t['slot']}] {t['param_name']:16s}  ttdb={t['ttdb_hash64']}  ytd={t['ytd_hash32']}")
                    else:
                        print(f"      tex[{t['slot']}] {t['param_name']:16s}  <NULL>")


def cmd_verify_normals(args):
    off = parse_int(args.offset)
    kind, _, _, drawables = load_drawables(
        args.rpf, off, lod_index=args.lod, index=args.index, export_all=args.all
    )
    print(f"Normal Verification: {kind} @ 0x{off:X}")
    for drw in drawables:
        print(f"\nDrawable: {drw['name']} (LOD{drw['lod_index']}, {len(drw['geoms'])} geoms)")
        tot_t = 0
        sum_dot = 0.0
        sum_adot = 0.0
        sum_gt9 = 0.0
        sum_lt9 = 0.0
        for g in drw["geoms"]:
            st = verify_geom_normals(g)
            if not st:
                print(f"  geom[m{g['model_index']}_g{g['geom_index']}]: no normals")
                continue
            fmt_s = f"0x{g['normal_fmt']:02X}" if g["normal_fmt"] is not None else "n/a"
            print(
                f"  geom[m{g['model_index']}_g{g['geom_index']}] fmt={fmt_s} axis={g['axis_mode']} "
                f"tris={st['tri_count']:5d}  |n|=[{st['min_len']:.5f},{st['max_len']:.5f}]  "
                f"mean_dot={st['mean_dot']:+.4f}  mean_|dot|={st['mean_abs_dot']:.4f}  "
                f">0.9={st['pct_gt_09']:5.1f}%  <-0.9={st['pct_lt_neg09']:4.1f}%"
            )
            tot_t += st["tri_count"]
            sum_dot += st["mean_dot"] * st["tri_count"]
            sum_adot += st["mean_abs_dot"] * st["tri_count"]
            sum_gt9 += st["pct_gt_09"] * st["tri_count"]
            sum_lt9 += st["pct_lt_neg09"] * st["tri_count"]
        if tot_t:
            print(
                f"  AGGREGATE ({tot_t:,} tris): mean_dot={sum_dot/tot_t:+.4f}  "
                f"mean_|dot|={sum_adot/tot_t:.4f}  >0.9={sum_gt9/tot_t:5.1f}%  <-0.9={sum_lt9/tot_t:4.1f}%"
            )


def cmd_export(args):
    off = parse_int(args.offset)
    kind, _, _, drawables = load_drawables(
        args.rpf, off, lod_index=args.lod, index=args.index, export_all=args.all
    )
    print(f"Exporting {kind} @ 0x{off:X} ({len(drawables)} drawable(s))")

    for drw in drawables:
        gltf, bin_bytes = build_gltf_payload(
            drw, include_skin=not args.no_skin, include_colors=not args.no_colors
        )
        fmt = args.format
        if fmt is None:
            fmt = "gltf" if args.out.lower().endswith(".gltf") else "glb"

        if len(drawables) > 1 or os.path.isdir(args.out):
            os.makedirs(args.out, exist_ok=True)
            out_path = os.path.join(args.out, f"{safe_filename(drw['name'])}.{fmt}")
        else:
            parent = os.path.dirname(os.path.abspath(args.out))
            if parent:
                os.makedirs(parent, exist_ok=True)
            out_path = args.out

        if fmt == "glb":
            write_glb(gltf, bin_bytes, out_path)
        else:
            write_gltf_separate(gltf, bin_bytes, out_path)

        ok, rep = validate_gltf_file(out_path)
        status = "VALID" if ok else f"FAILED ({rep['errors']})"
        print(
            f"  -> {out_path} [{status}]  size={rep['file_bytes']:,}B  verts={rep['verts']:,}  "
            f"tris={rep['tris']:,}  mats={rep['materials']}  joints={rep['joints']}  "
            f"norm_err={rep['max_norm_err']:.2e}  weight_err={rep['max_weight_err']:.2e}"
        )
        if not ok:
            sys.exit(1)


def default_export_path(args) -> str:
    """D:\\GTA6-work\\gltf_export\\<archive>_<OFFSET>[_i<index>].<fmt>, or the directory <archive>_<OFFSET> for --all."""
    stem = os.path.splitext(os.path.basename(args.rpf))[0]
    name = f"{stem}_{parse_int(args.offset):X}"
    if args.all:
        return os.path.join(gta6_paths.default_out_dir(TOOL), name)
    if args.index:
        name += f"_i{args.index}"
    return os.path.join(gta6_paths.default_out_dir(TOOL), f"{name}.{args.format or 'glb'}")


def resolve_paths(args) -> None:
    """Fill path defaults after parsing: archive under --game-dir, export --out, read-only guard."""
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, DEFAULT_REL)
    if args.cmd == "export":
        if not args.out:
            args.out = default_export_path(args)
            if args.all:  # keep directory semantics even when the .ydd holds one drawable
                gta6_paths.ensure_out_dir(args.out, args.game_dir)
        gta6_paths.check_out_path(args.out, args.game_dir)


def main():
    p = argparse.ArgumentParser(description="RAGE 9 (.ydr/.ydd/.yft) Inspector, Normal Verifier & glTF 2.0 Exporter")
    gta6_paths.add_game_dir_arg(p)
    sub = p.add_subparsers(dest="cmd", required=True)
    rpf_help = gta6_paths.archive_help(DEFAULT_REL, "RPF9 archive")

    pi = sub.add_parser("inspect", help="Inspect drawable slots, skeleton, bone palette, and grmShaderGroup")
    pi.add_argument("rpf", nargs="?", help=rpf_help)
    pi.add_argument("--offset", required=True, help="RSC offset in archive (hex or dec)")
    pi.add_argument("--index", type=int, default=0, help="Drawable index for .ydd")
    pi.add_argument("--all", action="store_true", help="Inspect all drawables in .ydd")
    pi.add_argument("--lod", type=int, default=0, help="LOD level (default 0)")
    pi.add_argument("--max-shaders", type=int, default=12, help="Max shaders to print per drawable")
    gta6_paths.add_game_dir_arg(pi, suppress=True)
    pi.set_defaults(func=cmd_inspect)

    pv = sub.add_parser("verify-normals", help="Quantitatively verify decoded Slot 2 normals vs face normals")
    pv.add_argument("rpf", nargs="?", help=rpf_help)
    pv.add_argument("--offset", required=True, help="RSC offset in archive (hex or dec)")
    pv.add_argument("--index", type=int, default=0, help="Drawable index for .ydd")
    pv.add_argument("--all", action="store_true", help="Verify all drawables in .ydd")
    pv.add_argument("--lod", type=int, default=0, help="LOD level (default 0)")
    gta6_paths.add_game_dir_arg(pv, suppress=True)
    pv.set_defaults(func=cmd_verify_normals)

    pe = sub.add_parser("export", help="Export drawable(s) to validated glTF 2.0 (.glb or .gltf)")
    pe.add_argument("rpf", nargs="?", help=rpf_help)
    pe.add_argument("--offset", required=True, help="RSC offset in archive (hex or dec)")
    pe.add_argument("--out", default=None, metavar="PATH",
                    help="Output .glb/.gltf file or directory (default: "
                         + gta6_paths.default_out_dir(TOOL, "<archive>_<OFFSET>[_i<index>].glb")
                         + "; the directory <archive>_<OFFSET> with --all)")
    pe.add_argument("--format", choices=["glb", "gltf"], default=None, help="Output format (auto from --out)")
    pe.add_argument("--index", type=int, default=0, help="Drawable index for .ydd")
    pe.add_argument("--all", action="store_true", help="Export all drawables in .ydd")
    pe.add_argument("--lod", type=int, default=0, help="LOD level (default 0)")
    pe.add_argument("--no-skin", action="store_true", help="Omit skeleton & skinning attributes")
    pe.add_argument("--no-colors", action="store_true", help="Omit COLOR_0 vertex colors")
    gta6_paths.add_game_dir_arg(pe, suppress=True)
    pe.set_defaults(func=cmd_export)

    args = p.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
