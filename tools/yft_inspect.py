#!/usr/bin/env python3
"""
yft_inspect.py - RAGE 9 Fragment Type (.yft / gtaFragType) Inspector & Exporter

Standalone Python 3 (stdlib-only) CLI for scanning, inspecting, and exporting RAGE 9
fragment resources (.yft / gtaFragType) from unencrypted RPF9 archives in the game dir
(--game-dir; default env GTA6_DIR, else D:\\Games\\GTA6):
  - scan    : Scan an RPF9 archive window or sampled slices for .yft (gtaFragType) resources.
  - inspect : Dump full gtaFragType hierarchy: header, phArchetypeDamp, rmcDrawable,
              crSkeletonData, fragTypeGroup tree, fragTypeChild / phBoundComposite bounds,
              bgPaneModelInfoBase glass panes, HWGV/CWGV vehicle windows, and vehicle part links.
  - verify  : Print the raw header/group/child/HWGV facts that docs/fragments_yft.md cites.
  - export  : Export structured JSON hierarchy summary + combined drawable (.obj) +
              transformed phBoundComposite collision mesh (.obj) to an output directory.
"""

import argparse
import json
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

TOOL = "yft_inspect"
DEFAULT_REL = "levels.rpf"


# ---------------------------------------------------------------------------
# RSC9 / RPF9 Decompression & Pointer Helpers
# ---------------------------------------------------------------------------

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


def safe_filename(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return clean or "unnamed"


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


def read_rsc_full(f, base: int, read_phys: bool = True, max_chunks: int = 64):
    """Decompress virtual and (optionally) physical segments of an RPF9 RSC resource.
    Uses 64KB-multiple paging + pgBlockMap verification to split virtual vs physical chunks.
    Returns (virt_bytes, phys_bytes, chunk_meta_dict) or (None, None, None).
    """
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None, None, None

    cur = base + 16
    chunks = []
    virt_chunks = []

    for _ in range(max_chunks):
        part, clen = _decompress_one_stream(f, cur, init_read=1024 * 1024, max_read=32 * 1024 * 1024)
        if part is None:
            break
        chunks.append(part)
        cur = align16(cur + clen)
        if not virt_chunks:
            virt_chunks.append(part)
            if len(part) % 0x10000 != 0 and not read_phys:
                break
        else:
            if len(virt_chunks[-1]) % 0x10000 == 0 and len(chunks) == len(virt_chunks) + 1:
                # Check if blockMap already lies within current virt and specifies exact virt chunk count
                vtmp = b"".join(virt_chunks)
                pmap = struct.unpack_from("<Q", vtmp, 8)[0] if len(vtmp) >= 16 else 0
                po = voff(pmap) if is_vptr(pmap) else -1
                bm_nv = vtmp[po + 8] if 0 <= po and po + 10 <= len(vtmp) else 0
                if bm_nv > 0 and len(virt_chunks) >= bm_nv:
                    if not read_phys:
                        chunks.pop()
                        break
                else:
                    virt_chunks.append(part)
                    if len(part) % 0x10000 != 0 and not read_phys:
                        break
            elif not read_phys:
                chunks.pop()
                break

    if not virt_chunks:
        return None, None, None

    virt = b"".join(virt_chunks)
    phys_chunks = chunks[len(virt_chunks):] if read_phys else []
    phys = b"".join(phys_chunks)

    pmap = struct.unpack_from("<Q", virt, 8)[0] if len(virt) >= 16 else 0
    bm_nv, bm_np = 0, 0
    if is_vptr(pmap):
        po = voff(pmap)
        if po + 10 <= len(virt):
            bm_nv, bm_np = virt[po + 8], virt[po + 9]

    meta = {
        "virt_chunks": len(virt_chunks),
        "phys_chunks": len(phys_chunks),
        "blockmap_virt_chunks": bm_nv,
        "blockmap_phys_chunks": bm_np,
    }
    return virt, phys, meta


def iter_windows(file_size: int, offset_mb: int, max_mb: int, sample_fracs=None, sample_window_mb: int = 8):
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
# crSkeletonData Parser (RAGE 9)
# ---------------------------------------------------------------------------

def _read_mat34_rows(buf: bytes, off: int):
    return [list(struct.unpack_from("<3f", buf, off + r * 16)) for r in range(4)]


def _mat34_mul_rows(A, B):
    out = [[0.0] * 3 for _ in range(4)]
    for r in range(3):
        for c in range(3):
            out[r][c] = A[r][0] * B[0][c] + A[r][1] * B[1][c] + A[r][2] * B[2][c]
    for c in range(3):
        out[3][c] = A[3][0] * B[0][c] + A[3][1] * B[1][c] + A[3][2] * B[2][c] + B[3][c]
    return out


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
    sigs = struct.unpack_from("<III", virt, skel_off + 0x60)
    num_bones, num_bones_2 = struct.unpack_from("<HH", virt, skel_off + 0x6C)
    if not (1 <= num_bones <= 2048) or num_bones != num_bones_2:
        return None

    bo = voff(p_bones)
    po = voff(p_par)
    if bo + num_bones * 0x50 > len(virt) or po + num_bones * 2 > len(virt):
        return None

    parent_array = struct.unpack_from(f"<{num_bones}h", virt, po)
    bones = []
    for i in range(num_bones):
        o = bo + i * 0x50
        rot = struct.unpack_from("<4f", virt, o + 0x00)
        trn = struct.unpack_from("<3f", virt, o + 0x10)
        trn_w_hash = struct.unpack_from("<I", virt, o + 0x1C)[0]
        nptr = struct.unpack_from("<Q", virt, o + 0x30)[0]
        dof, ext_flags, next_sib, parent_idx, idx, bone_id, mirror_idx, subtree_end = struct.unpack_from(
            "<HHhhHHHH", virt, o + 0x40
        )
        name = read_cstr(virt, voff(nptr)) if is_vptr(nptr) else ""
        bones.append({
            "index": i,
            "name": name,
            "bone_id": bone_id,
            "name_hash": trn_w_hash,
            "parent": parent_idx,
            "next_sibling": next_sib,
            "subtree_end": subtree_end,
            "dof_flags": dof,
            "trn": trn,
            "rot": rot,
        })

    max_mat_err = None
    if verify_matrices:
        mo_inv = voff(p_inv)
        mo_loc = voff(p_loc)
        if mo_inv + num_bones * 64 <= len(virt) and mo_loc + num_bones * 64 <= len(virt):
            globals_m = []
            max_err = 0.0
            ident = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [0.0, 0.0, 0.0]]
            for i in range(num_bones):
                loc = _read_mat34_rows(virt, mo_loc + i * 64)
                p = parent_array[i]
                g = loc if p < 0 or p >= len(globals_m) else _mat34_mul_rows(loc, globals_m[p])
                globals_m.append(g)
                inv = _read_mat34_rows(virt, mo_inv + i * 64)
                prod = _mat34_mul_rows(g, inv)
                err = max(abs(prod[r][c] - ident[r][c]) for r in range(4) for c in range(3))
                if err > max_err:
                    max_err = err
            max_mat_err = max_err

    return {
        "skel_off": skel_off,
        "num_bones": num_bones,
        "hash_slots": hash_slots,
        "hash_entries": hash_entries,
        "sigs": sigs,
        "max_inv_bind_err": max_mat_err,
        "bones": bones,
    }


# ---------------------------------------------------------------------------
# rmcDrawable Geometry Decoder (with RAGE 9 Skinned/Fragment Meshlet Fix)
# ---------------------------------------------------------------------------

def decode_ydr_geometry(virt: bytes, phys: bytes, geom_off: int):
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
    slots = {si: (d >> 7, d & 0x7F) for si, d in enumerate(descs) if d != 0}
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
    # RAGE 9 skinned/vehicle meshlets set bit 30 (0x40000000) and sub-flags in bits 16..23;
    # meshlet count is always the low 16 bits, and bit 31 (0x80000000) selects uint16 indices.
    ml_cnt = ml_hdr0 & 0xFFFF
    ml_flag = ml_hdr0 >> 24
    is_u16 = bool(ml_hdr0 & 0x80000000)
    vidx_stride = 2 if is_u16 else 4

    ml_desc_off = ib_off + 0x0C
    prim_arr_off = ml_desc_off + ml_cnt * 16
    vidx_arr_off = prim_arr_off + total_prims * 4
    if ml_cnt == 0 or vidx_arr_off + total_vidxs * vidx_stride > len(phys):
        return None

    meshlets = [struct.unpack_from("<HH", phys, ml_desc_off + m * 16 + 4) for m in range(ml_cnt)]
    fc = "H" if is_u16 else "I"
    vidxs = struct.unpack_from(f"<{total_vidxs}{fc}", phys, vidx_arr_off)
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

    positions = []
    axis_mode = None
    if pos_fmt == 0x42:
        if vb_off + pos_rel_off + vert_count * 8 > len(phys):
            return None
        ox, oy, oz, axis = struct.unpack_from("<3fI", phys, vb_off + 0x60)
        sx, sy, sz, _ = struct.unpack_from("<4f", phys, vb_off + 0x70)
        axis_mode = axis
        for i in range(vert_count):
            q = struct.unpack_from("<Q", phys, vb_off + pos_rel_off + i * 8)[0]
            u = ox + (q & 0xFFFFFF) * sx
            v = oy + ((q >> 24) & 0xFFFFFF) * sy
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

    uvs = None
    if 3 in slots:
        uv_rel_off, uv_fmt = slots[3]
        if uv_fmt == 0x42 and vb_off + uv_rel_off + vert_count * 8 <= len(phys):
            uvs = [struct.unpack_from("<2f", phys, vb_off + uv_rel_off + i * 8) for i in range(vert_count)]
        elif uv_fmt == 0x28 and vb_off + uv_rel_off + vert_count * 4 <= len(phys):
            uvs = [struct.unpack_from("<2e", phys, vb_off + uv_rel_off + i * 4) for i in range(vert_count)]

    return {
        "positions": positions,
        "uvs": uvs,
        "triangles": triangles,
        "meshlet_count": ml_cnt,
        "ml_hdr0": ml_hdr0,
        "meshlet_flag": ml_flag,
        "pos_fmt": pos_fmt,
        "axis_mode": axis_mode,
        "oob_indices": oob_indices,
    }


def parse_rmc_drawable(virt: bytes, phys: bytes, base_off: int, decode_mesh: bool = True, lod_index: int = 0):
    if base_off + 0xB0 > len(virt):
        return None
    vt, _, sg_ptr, skel_ptr = struct.unpack_from("<4Q", virt, base_off)
    if vt != 0:
        return None
    sphere = struct.unpack_from("<4f", virt, base_off + 0x20)
    bmin = struct.unpack_from("<3f", virt, base_off + 0x30)
    bmax = struct.unpack_from("<3f", virt, base_off + 0x40)
    lods = struct.unpack_from("<4Q", virt, base_off + 0x50)
    lod_dists = struct.unpack_from("<4f", virt, base_off + 0x70)
    name_ptr = struct.unpack_from("<Q", virt, base_off + 0xA8)[0]
    name = read_cstr(virt, voff(name_ptr)) if is_vptr(name_ptr) else ""

    avail_lods = [i for i, p in enumerate(lods) if is_vptr(p)]
    lod_geom_counts = {}
    geoms = []
    for li in avail_lods:
        lo = voff(lods[li])
        if lo + 12 > len(virt):
            continue
        m_ptr, m_cnt, _ = struct.unpack_from("<QHH", virt, lo)
        if not is_vptr(m_ptr) or m_cnt > 256:
            continue
        mo_arr = voff(m_ptr)
        g_total = 0
        for mi in range(m_cnt):
            if mo_arr + mi * 8 + 8 > len(virt):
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
            g_total += g_cnt
            if decode_mesh and phys and li == lod_index:
                go_arr = voff(g_ptr)
                for gi in range(g_cnt):
                    if go_arr + gi * 8 + 8 > len(virt):
                        break
                    gp = struct.unpack_from("<Q", virt, go_arr + gi * 8)[0]
                    if not is_vptr(gp):
                        continue
                    g = decode_ydr_geometry(virt, phys, voff(gp))
                    if g:
                        g["model_index"] = mi
                        g["geom_index"] = gi
                        g["shader_index"] = shd_indices[gi] if gi < len(shd_indices) else 0
                        geoms.append(g)
        lod_geom_counts[li] = (m_cnt, g_total)

    aabb_err = None
    if geoms:
        mn = [1e30, 1e30, 1e30]
        mx = [-1e30, -1e30, -1e30]
        for g in geoms:
            for x, y, z in g["positions"]:
                if x < mn[0]: mn[0] = x
                if y < mn[1]: mn[1] = y
                if z < mn[2]: mn[2] = z
                if x > mx[0]: mx[0] = x
                if y > mx[1]: mx[1] = y
                if z > mx[2]: mx[2] = z
        aabb_err = max(
            max(abs(mn[i] - bmin[i]) for i in range(3)),
            max(abs(mx[i] - bmax[i]) for i in range(3)),
        )

    return {
        "off": base_off,
        "name": name,
        "has_shader_group": is_vptr(sg_ptr),
        "skel_ptr": skel_ptr if is_vptr(skel_ptr) else 0,
        "sphere": sphere,
        "aabb_min": bmin,
        "aabb_max": bmax,
        "avail_lods": avail_lods,
        "lod_dists": lod_dists,
        "lod_geom_counts": lod_geom_counts,
        "geoms": geoms,
        "aabb_err": aabb_err,
    }


# ---------------------------------------------------------------------------
# phBound / phBoundComposite Parsers & Primitive Mesh Generators
# ---------------------------------------------------------------------------

BOUND_TYPE_NAMES = {
    0: "Sphere",
    1: "Capsule",
    2: "TaperedCapsule",
    3: "Box",
    4: "Geometry",
    5: "BVH",
    6: "Composite",
    8: "Disc",
    9: "Cylinder",
    13: "ConvexHull",
    14: "TaperedCylinder",
}


def mat34_transform(m, p):
    x, y, z = p
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


def parse_ph_bound_generic(virt: bytes, bo: int, decode_geom: bool = False):
    if bo < 0 or bo + 0x60 > len(virt):
        return None
    btype = virt[bo + 0x10]
    rad = struct.unpack_from("<f", virt, bo + 0x14)[0]
    bmax = struct.unpack_from("<4f", virt, bo + 0x20)
    bmin = struct.unpack_from("<4f", virt, bo + 0x30)
    cen = struct.unpack_from("<3f", virt, bo + 0x40)

    info = {
        "off": bo,
        "type": btype,
        "type_name": BOUND_TYPE_NAMES.get(btype, f"Type{btype}"),
        "radius": rad,
        "aabb_min": bmin[:3],
        "aabb_max": bmax[:3],
        "margin": bmax[3],
        "centroid": cen,
        "vert_count": 0,
        "poly_count": 0,
        "positions": [],
        "triangles": [],
        "oob": 0,
    }

    if btype in (4, 5) and bo + 0xD8 <= len(virt):  # phBoundGeometry / phBoundBVH
        polys_ptr = struct.unpack_from("<Q", virt, bo + 0x88)[0]
        quantum = struct.unpack_from("<3f", virt, bo + 0x90)
        qoff = struct.unpack_from("<3f", virt, bo + 0xA0)
        cverts_ptr = struct.unpack_from("<Q", virt, bo + 0xB0)[0]
        vc, pc = struct.unpack_from("<II", virt, bo + 0xD0)
        info["vert_count"] = vc
        info["poly_count"] = pc
        if decode_geom and is_vptr(cverts_ptr) and is_vptr(polys_ptr):
            vo = voff(cverts_ptr)
            po = voff(polys_ptr)
            if vo + vc * 6 <= len(virt) and po + pc * 16 <= len(virt):
                positions = []
                for i in range(vc):
                    ix, iy, iz = struct.unpack_from("<3h", virt, vo + i * 6)
                    positions.append((
                        ix * quantum[0] + qoff[0],
                        iy * quantum[1] + qoff[1],
                        iz * quantum[2] + qoff[2],
                    ))
                tris = []
                oob = 0
                for i in range(pc):
                    _, v0, v1, v2, _, _, _ = struct.unpack_from("<I6H", virt, po + i * 16)
                    if v0 >= vc or v1 >= vc or v2 >= vc:
                        oob += 1
                        continue
                    tris.append((v0, v1, v2))
                info["positions"] = positions
                info["triangles"] = tris
                info["oob"] = oob
    elif btype == 2 and bo + 0x80 <= len(virt):  # phBoundTaperedCapsule
        ra, rb, hh = struct.unpack_from("<3f", virt, bo + 0x70)
        info["tapered_params"] = (ra, rb, hh)
    elif btype == 14 and bo + 0x90 <= len(virt):  # phBoundTaperedCylinder (0x0E)
        r_top_in, r_bot_in, height, taper_top = struct.unpack_from("<4f", virt, bo + 0x70)
        taper_bot = struct.unpack_from("<f", virt, bo + 0x80)[0]
        margin = bmax[3]
        info["tapered_cylinder"] = {
            "r_top_inner": r_top_in,
            "r_bot_inner": r_bot_in,
            "r_top": r_top_in + margin * taper_top,
            "r_bot": r_bot_in + margin * taper_bot,
            "height": height,
            "taper_top": taper_top,
            "taper_bot": taper_bot,
        }
    return info


def verify_tapered_cylinder(virt: bytes, bo: int):
    """Verify exact geometric invariants of a phBound Type 0x0E (TaperedCylinder, 0x90 B)."""
    if bo < 0 or bo + 0x90 > len(virt) or virt[bo + 0x10] != 0x0E:
        return None
    rad = struct.unpack_from("<f", virt, bo + 0x14)[0]
    bmax = struct.unpack_from("<4f", virt, bo + 0x20)
    bmin = struct.unpack_from("<4f", virt, bo + 0x30)
    cg = struct.unpack_from("<3f", virt, bo + 0x50)
    vd = struct.unpack_from("<4f", virt, bo + 0x60)
    r0, r1, h, f7c = struct.unpack_from("<4f", virt, bo + 0x70)
    f80 = struct.unpack_from("<4f", virt, bo + 0x80)
    m = bmax[3]
    h_in = h - 2.0 * m
    t = (r0 - r1) / h_in if h_in > 1e-7 else 0.0
    s_plus = math.sqrt(1.0 + t * t) + t
    s_minus = math.sqrt(1.0 + t * t) - t
    r_top = r0 + m * f7c
    r_bot = r1 + m * f80[0]
    r_max = max(r_top, r_bot)
    vol = (math.pi * h / 3.0) * (r_top * r_top + r_top * r_bot + r_bot * r_bot)
    denom = r_top * r_top + r_top * r_bot + r_bot * r_bot
    cg_y = (h / 4.0) * (r_top * r_top - r_bot * r_bot) / denom if denom > 0 else 0.0
    return {
        "h_err": abs(h - (bmax[1] - bmin[1])),
        "rmax_err": max(abs(r_max - bmax[0]), abs(r_max - bmax[2])),
        "f7c_err": abs(f7c - s_plus),
        "f80_err": abs(f80[0] - s_minus),
        "recip_err": abs(f7c * f80[0] - 1.0),
        "vol_rel": abs(vd[3] - vol) / vol if vol > 0 else 0.0,
        "cg_y_err": abs(cg[1] - cg_y),
        "rad_err": abs(rad - math.hypot(r_max, h)),
        "tail_zero": all(x == 0.0 for x in f80[1:]),
        "margin": m,
        "tapered": abs(r0 - r1) > 1e-6,
    }


def _make_box_mesh(bmin, bmax):
    x0, y0, z0 = bmin
    x1, y1, z1 = bmax
    verts = [
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6),
        (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5),
    ]
    return verts, tris


def _make_cylinder_mesh(rx, ry, half_h, axis="y", segs=16):
    verts = []
    for sign in (-1.0, 1.0):
        for s in range(segs):
            a = 2.0 * math.pi * s / segs
            ca, sa = math.cos(a), math.sin(a)
            if axis == "x":
                verts.append((sign * half_h, rx * ca, ry * sa))
            else:
                verts.append((rx * ca, sign * half_h, ry * sa))
    c_bot = len(verts)
    verts.append((-half_h, 0.0, 0.0) if axis == "x" else (0.0, -half_h, 0.0))
    c_top = len(verts)
    verts.append((half_h, 0.0, 0.0) if axis == "x" else (0.0, half_h, 0.0))
    tris = []
    for s in range(segs):
        sn = (s + 1) % segs
        b0, b1 = s, sn
        t0, t1 = segs + s, segs + sn
        tris.append((b0, b1, t1))
        tris.append((b0, t1, t0))
        tris.append((c_bot, b1, b0))
        tris.append((c_top, t0, t1))
    return verts, tris


def _make_frustum_mesh(r_top, r_bot, half_h, segs=16):
    verts = []
    for sign, r in ((-1.0, r_bot), (1.0, r_top)):
        for s in range(segs):
            a = 2.0 * math.pi * s / segs
            verts.append((r * math.cos(a), sign * half_h, r * math.sin(a)))
    c_bot = len(verts)
    verts.append((0.0, -half_h, 0.0))
    c_top = len(verts)
    verts.append((0.0, half_h, 0.0))
    tris = []
    for s in range(segs):
        sn = (s + 1) % segs
        b0, b1 = s, sn
        t0, t1 = segs + s, segs + sn
        tris.append((b0, b1, t1))
        tris.append((b0, t1, t0))
        tris.append((c_bot, b1, b0))
        tris.append((c_top, t0, t1))
    return verts, tris


def bound_to_local_mesh(binfo: dict):
    """Return (positions, triangles) in local bound space for any phBound type."""
    if binfo["positions"] and binfo["triangles"]:
        return binfo["positions"], binfo["triangles"]
    bt = binfo["type"]
    bmin, bmax = binfo["aabb_min"], binfo["aabb_max"]
    if bt == 8:  # phBoundDisc (X-axis disc)
        hx = max(abs(bmax[0] - bmin[0]) * 0.5, 0.005)
        r = max(abs(bmax[1] - bmin[1]) * 0.5, abs(bmax[2] - bmin[2]) * 0.5, 0.01)
        return _make_cylinder_mesh(r, r, hx, axis="x", segs=20)
    if bt == 14 and binfo.get("tapered_cylinder"):  # phBoundTaperedCylinder (Y-axis frustum)
        tc = binfo["tapered_cylinder"]
        return _make_frustum_mesh(
            max(tc["r_top"], 0.001),
            max(tc["r_bot"], 0.001),
            max(tc["height"] * 0.5, 0.001),
            segs=16,
        )
    if bt in (1, 2, 9):  # Capsule / TaperedCapsule / Cylinder (Y-axis)
        r = max(abs(bmax[0] - bmin[0]) * 0.5, abs(bmax[2] - bmin[2]) * 0.5, 0.01)
        hy = max(abs(bmax[1] - bmin[1]) * 0.5, 0.01)
        return _make_cylinder_mesh(r, r, hy, axis="y", segs=14)
    return _make_box_mesh(bmin, bmax)


# ---------------------------------------------------------------------------
# gtaFragType (.yft) Full Parser
# ---------------------------------------------------------------------------

def is_frag_type(virt: bytes):
    """Fast heuristic check whether `virt` is a RAGE 9 gtaFragType (.yft).
    Returns (True, name) or (False, '').
    """
    if not virt or len(virt) < 0x110:
        return False, ""
    vt, pmap, p10, p18 = struct.unpack_from("<4Q", virt, 0x00)
    if vt != 0 or not is_vptr(pmap) or not is_vptr(p18):
        return False, ""
    p_name = struct.unpack_from("<Q", virt, 0xA8)[0]
    if not is_vptr(p_name):
        return False, ""
    name = read_cstr(virt, voff(p_name))
    if not name or name.endswith(".#dr"):
        return False, ""
    # Embedded commonDrawable at +0x18 must have vtable == 0
    do = voff(p18)
    if do + 0xB0 > len(virt) or struct.unpack_from("<Q", virt, do)[0] != 0:
        return False, ""
    # Confirm counts at +0x30 are sane (u16[4])
    c0, c1, ng, nc = struct.unpack_from("<4H", virt, 0x30)
    if ng > 2048 or nc > 4096:
        return False, ""
    return True, name


def parse_gta_frag_type(virt: bytes, phys: bytes = b"", decode_mesh: bool = False, decode_bounds: bool = False, verify_skel: bool = True):
    ok, name = is_frag_type(virt)
    if not ok:
        return None

    p10, p18, p20, p28 = struct.unpack_from("<4Q", virt, 0x10)
    c0, num_root_groups, num_groups, num_children = struct.unpack_from("<4H", virt, 0x30)
    p38 = struct.unpack_from("<Q", virt, 0x38)[0]
    cg_orig = struct.unpack_from("<3f", virt, 0x60)
    cg_unbroken = struct.unpack_from("<3f", virt, 0x70)
    sphere = struct.unpack_from("<4f", virt, 0x80)
    p90, p98 = struct.unpack_from("<QQ", virt, 0x90)
    d8_cnt, d8_cap = struct.unpack_from("<HH", virt, 0xD8)
    pF0 = struct.unpack_from("<Q", virt, 0xF0)[0]

    # 1. commonDrawable (+0x18) & crSkeletonData
    drw = parse_rmc_drawable(virt, phys, voff(p18), decode_mesh=decode_mesh, lod_index=0)
    skel = None
    if drw and drw["skel_ptr"]:
        skel = parse_skeleton_data(virt, voff(drw["skel_ptr"]), verify_matrices=verify_skel)
    bone_by_idx = {b["index"]: b for b in skel["bones"]} if skel else {}

    # 2. phArchetypeDamp (+0x10) & phBoundComposite
    archetype = None
    comp_matrices = []
    comp_bound_ptrs = []
    if is_vptr(p10):
        ao = voff(p10)
        if ao + 0x60 <= len(virt):
            atype = struct.unpack_from("<I", virt, ao + 0x10)[0]
            aname_p = struct.unpack_from("<Q", virt, ao + 0x18)[0]
            bptr = struct.unpack_from("<Q", virt, ao + 0x20)[0]
            iner_mass = struct.unpack_from("<4f", virt, ao + 0x40)
            inv_iner_mass = struct.unpack_from("<4f", virt, ao + 0x50)
            comp_info = None
            if is_vptr(bptr):
                bo = voff(bptr)
                if bo + 0xA0 <= len(virt) and virt[bo + 0x10] == 0x06:
                    cb_ptr, cur_mat_ptr = struct.unpack_from("<QQ", virt, bo + 0x70)
                    n_bch = struct.unpack_from("<H", virt, bo + 0x98)[0]
                    comp_info = {
                        "off": bo,
                        "radius": struct.unpack_from("<f", virt, bo + 0x14)[0],
                        "aabb_max": struct.unpack_from("<3f", virt, bo + 0x20),
                        "aabb_min": struct.unpack_from("<3f", virt, bo + 0x30),
                        "num_children": n_bch,
                    }
                    if is_vptr(cb_ptr) and voff(cb_ptr) + n_bch * 8 <= len(virt):
                        comp_bound_ptrs = list(struct.unpack_from(f"<{n_bch}Q", virt, voff(cb_ptr)))
                    if is_vptr(cur_mat_ptr) and voff(cur_mat_ptr) + n_bch * 64 <= len(virt):
                        mo = voff(cur_mat_ptr)
                        comp_matrices = [struct.unpack_from("<16f", virt, mo + i * 64) for i in range(n_bch)]
            archetype = {
                "off": ao,
                "type": atype,
                "name": read_cstr(virt, voff(aname_p)) if is_vptr(aname_p) else "",
                "ang_inertia": iner_mass[:3],
                "mass": iner_mass[3],
                "inv_mass": inv_iner_mass[3],
                "bound_composite": comp_info,
            }

    # 3. fragTypeGroup[] (+0x20, 0x70 B stride)
    groups = []
    joaat_matches = 0
    if is_vptr(p20) and num_groups > 0:
        go = voff(p20)
        if go + num_groups * 0x70 <= len(virt):
            for gi in range(num_groups):
                o = go + gi * 0x70
                fl0, fl1, bhash, u0c = struct.unpack_from("<4I", virt, o)
                bidx, u12, first_cg, par_g, num_cg, first_ch, end_ch, end_dam_ch, end_all_ch = struct.unpack_from(
                    "<HHHhHHHHH", virt, o + 0x10
                )
                f16 = struct.unpack_from("<6e", virt, o + 0x28)
                bname = bone_by_idx[bidx]["name"] if bidx in bone_by_idx else f"bone_{bidx}"
                if bidx in bone_by_idx and joaat(bname) == bhash:
                    joaat_matches += 1
                groups.append({
                    "index": gi,
                    "parent": par_g,
                    "bone_index": bidx,
                    "bone_name": bname,
                    "bone_hash": bhash,
                    "flags0": fl0,
                    "flags1": fl1,
                    "first_child_group": first_cg,
                    "num_child_groups": num_cg,
                    "first_child": first_ch,
                    "end_child": end_ch,
                    "end_damaged_child": end_dam_ch,
                    "end_all_child": end_all_ch,
                    "num_damaged_children": max(0, end_dam_ch - end_ch),
                    "strength": float(f16[0]),
                    "force_trans_up": float(f16[1]),
                    "force_trans_down": float(f16[2]),
                    "min_damage_force": float(f16[3]),
                    "damage_health": float(f16[4]),
                    "weapon_health": float(f16[5]),
                })

    # 4. fragTypeChild[] (+0x28, 0x50 B stride)
    children = []
    bound_ptr_matches = 0
    bound_ptr_found = 0
    comp_idx_matches = 0
    damaged_swap_children = 0
    comp_slot_by_ptr = {}
    for si, cp in enumerate(comp_bound_ptrs):
        comp_slot_by_ptr.setdefault(cp, si)
    bound_type_hist = Counter()
    if is_vptr(p28) and num_children > 0:
        co = voff(p28)
        if co + num_children * 0x50 <= len(virt):
            for ci in range(num_children):
                o = co + ci * 0x50
                rot = struct.unpack_from("<4f", virt, o)
                pos = struct.unpack_from("<3f", virt, o + 0x10)
                u1c = struct.unpack_from("<I", virt, o + 0x1C)[0]
                iner_mass = struct.unpack_from("<4f", virt, o + 0x20)
                bptr, u38 = struct.unpack_from("<QQ", virt, o + 0x30)
                type_flags, inc_flags = struct.unpack_from("<II", virt, o + 0x40)
                owner_group, comp_idx = struct.unpack_from("<HH", virt, o + 0x48)
                is_dam_swap = comp_idx == 0xFFFF
                if is_dam_swap:
                    damaged_swap_children += 1
                elif comp_idx < len(comp_bound_ptrs) and comp_bound_ptrs[comp_idx] == bptr:
                    comp_idx_matches += 1
                if ci < len(comp_bound_ptrs) and comp_bound_ptrs[ci] == bptr:
                    bound_ptr_matches += 1
                # Map child -> composite slot by bound pointer (not by index): damaged-swap
                # children have composite_bound_index == 0xFFFF and are absent from the
                # undamaged phBoundComposite, shifting later children's slot indices.
                slot = comp_slot_by_ptr.get(bptr) if is_vptr(bptr) else None
                if slot is not None:
                    bound_ptr_found += 1
                binfo = parse_ph_bound_generic(virt, voff(bptr), decode_geom=decode_bounds) if is_vptr(bptr) else None
                if binfo:
                    bound_type_hist[binfo["type_name"]] += 1
                mat = comp_matrices[slot] if slot is not None and slot < len(comp_matrices) else None
                trn = (mat[12], mat[13], mat[14]) if mat else (0.0, 0.0, 0.0)
                children.append({
                    "index": ci,
                    "owner_group": owner_group,
                    "child_id": comp_idx,
                    "composite_bound_index": comp_idx,
                    "is_damaged_swap": is_dam_swap,
                    "mass": iner_mass[3],
                    "ang_inertia": iner_mass[:3],
                    "local_pos": pos,
                    "local_rot": rot,
                    "type_flags": type_flags,
                    "include_flags": inc_flags,
                    "child_flags": u1c,
                    "bound_ptr": bptr,
                    "composite_slot": slot,
                    "bound": binfo,
                    "composite_matrix": mat,
                    "composite_trn": trn,
                })

    # 5. Secondary convex proxy bound array (+0x38, 0x40 B stride)
    secondary_bounds = None
    if is_vptr(p38):
        o38 = voff(p38)
        if o38 + 0x18 <= len(virt):
            arr_p, u08, cnt = struct.unpack_from("<QQI", virt, o38)
            bone_by_hash = {joaat(b["name"]): b["name"] for b in skel["bones"]} if skel else {}
            sec_items = []
            sec_valid_ptrs = 0
            sec_bone_matches = 0
            sec_btypes = Counter()
            sec_tflags = Counter()
            sec_lmeta = Counter()
            ao = voff(arr_p) if is_vptr(arr_p) else 0
            if is_vptr(arr_p):
                for i in range(cnt):
                    eo = ao + i * 0x40
                    if eo + 0x40 > len(virt):
                        break
                    srot = struct.unpack_from("<4f", virt, eo)
                    spos = struct.unpack_from("<3f", virt, eo + 0x10)
                    sbptr, lmeta = struct.unpack_from("<QQ", virt, eo + 0x20)
                    stf, sif, sbhash, _ = struct.unpack_from("<4I", virt, eo + 0x30)
                    sbinfo = None
                    if is_vptr(sbptr) and voff(sbptr) + 0x60 <= len(virt):
                        sec_valid_ptrs += 1
                        sbinfo = parse_ph_bound_generic(virt, voff(sbptr), decode_geom=False)
                        if sbinfo:
                            sec_btypes[sbinfo["type_name"]] += 1
                    sbname = bone_by_hash.get(sbhash, "")
                    if sbname:
                        sec_bone_matches += 1
                    sec_tflags[stf] += 1
                    sec_lmeta[lmeta] += 1
                    sec_items.append({
                        "index": i,
                        "rot": srot,
                        "pos": spos,
                        "bound_ptr": sbptr,
                        "layer_meta": lmeta,
                        "type_flags": stf,
                        "include_flags": sif,
                        "bone_hash": sbhash,
                        "bone_name": sbname,
                        "bound": sbinfo,
                    })
            secondary_bounds = {
                "off": o38,
                "items_off": ao,
                "flags": u08,
                "count": cnt,
                "valid_ptrs": sec_valid_ptrs,
                "bone_hash_matches": sec_bone_matches,
                "bound_types": dict(sec_btypes),
                "type_flags_hist": dict(sec_tflags),
                "layer_meta_hist": dict(sec_lmeta),
                "items": sec_items,
            }

    # 6. Undamaged bone matrix set (+0x90)
    undamaged_matrices_count = 0
    if is_vptr(p90):
        o90 = voff(p90)
        if o90 + 0x14 <= len(virt):
            undamaged_matrices_count = struct.unpack_from("<H", virt, o90 + 0x10)[0]

    # 7. Glass Pane Model Info (+0x98, count at +0xD8)
    glass_panes = []
    if is_vptr(p98) and 0 < d8_cnt <= 64 and d8_cnt != 0xFFFF:
        po98 = voff(p98)
        if po98 + d8_cnt * 8 <= len(virt):
            for gi in range(d8_cnt):
                gp = struct.unpack_from("<Q", virt, po98 + gi * 8)[0]
                if is_vptr(gp) and voff(gp) + 0x48 <= len(virt):
                    go = voff(gp)
                    p_base = struct.unpack_from("<3f", virt, go + 0x00)
                    p_w = struct.unpack_from("<3f", virt, go + 0x10)
                    p_h = struct.unpack_from("<3f", virt, go + 0x20)
                    uv = struct.unpack_from("<4f", virt, go + 0x30)
                    fl_a, fl_b = struct.unpack_from("<II", virt, go + 0x40)
                    w_m = math.sqrt(sum(x * x for x in p_w))
                    h_m = math.sqrt(sum(x * x for x in p_h))
                    glass_panes.append({
                        "index": gi,
                        "off": go,
                        "pos_base": p_base,
                        "vec_width": p_w,
                        "vec_height": p_h,
                        "width_m": w_m,
                        "height_m": h_m,
                        "uv_bounds": uv,
                        "flags": (fl_a, fl_b),
                    })

    # 8. Vehicle Glass Windows HWGV / CWGV (+0xF0)
    vehicle_windows = []
    vgw_hdr = None
    if is_vptr(pF0):
        vo = voff(pF0)
        if vo + 12 <= len(virt) and virt[vo : vo + 4] == b"HWGV":
            hdr_sz, num_win, total_sz = struct.unpack_from("<HHI", virt, vo + 4)
            vgw_hdr = {"off": vo, "win_hdr_size": hdr_sz, "num_windows": num_win, "total_size": total_sz}
            for wi in range(min(num_win, 64)):
                if vo + 0x0C + (wi + 1) * 8 > len(virt):
                    break
                comp_id, rel_off = struct.unpack_from("<II", virt, vo + 0x0C + wi * 8)
                wo = vo + rel_off
                win_rec = {
                    "index": wi,
                    "comp_id": comp_id,
                    "rel_off": rel_off,
                    "group_index": None,
                    "bone_name": "",
                }
                if comp_id < len(children):
                    gi = children[comp_id]["owner_group"]
                    win_rec["group_index"] = gi
                    if gi < len(groups):
                        win_rec["bone_name"] = groups[gi]["bone_name"]
                if wo + 0x68 <= len(virt) and virt[wo + 0x40 : wo + 0x44] == b"CWGV":
                    cid2, geom_idx, rows, cols, data_sz = struct.unpack_from("<HHHHI", virt, wo + 0x44)
                    z_min, z_max = struct.unpack_from("<ff", virt, wo + 0x58)
                    wfl0, wfl1, scale = struct.unpack_from("<HHf", virt, wo + 0x60)
                    win_rec.update({
                        "geom_index": geom_idx,
                        "rows": rows,
                        "cols": cols,
                        "data_size": data_sz,
                        "z_range": (z_min, z_max),
                        "scale": scale,
                    })
                vehicle_windows.append(win_rec)

    # Classify asset kind
    if vgw_hdr:
        kind = "vehicle"
    elif glass_panes:
        kind = "glass_prop"
    elif name.startswith("char_bipedbounds"):
        kind = "biped_bounds"
    elif num_groups == 0 and num_children == 0:
        kind = "simple_part"
    else:
        kind = "prop"

    return {
        "name": name,
        "kind": kind,
        "c0": c0,
        "num_root_groups": num_root_groups,
        "num_groups": num_groups,
        "num_children": num_children,
        "cg_orig": cg_orig,
        "cg_unbroken": cg_unbroken,
        "sphere": sphere,
        "drawable": drw,
        "skeleton": skel,
        "archetype": archetype,
        "groups": groups,
        "joaat_matches": joaat_matches,
        "children": children,
        "bound_ptr_matches": bound_ptr_matches,
        "bound_ptr_found": bound_ptr_found,
        "comp_idx_matches": comp_idx_matches,
        "damaged_swap_children": damaged_swap_children,
        "bound_type_hist": dict(bound_type_hist),
        "secondary_bounds": secondary_bounds,
        "undamaged_matrices_count": undamaged_matrices_count,
        "glass_panes": glass_panes,
        "vgw_hdr": vgw_hdr,
        "vehicle_windows": vehicle_windows,
    }


# ---------------------------------------------------------------------------
# OBJ Exporters
# ---------------------------------------------------------------------------

def write_drawable_obj(drw: dict, out_path: str):
    v_base = 1
    vt_base = 1
    total_v = 0
    total_f = 0
    with open(out_path, "w", encoding="ascii", newline="\n") as out:
        out.write(f"# RAGE 9 gtaFragType commonDrawable: {drw['name']}\n")
        for g in drw["geoms"]:
            out.write(f"g m{g['model_index']}_g{g['geom_index']}_shd{g['shader_index']}\n")
            for x, y, z in g["positions"]:
                out.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
            uvs = g["uvs"]
            if uvs:
                for u, v in uvs:
                    out.write(f"vt {u:.6f} {1.0 - v:.6f}\n")
            for i0, i1, i2 in g["triangles"]:
                a, b, c = v_base + i0, v_base + i1, v_base + i2
                if uvs:
                    ta, tb, tc = vt_base + i0, vt_base + i1, vt_base + i2
                    out.write(f"f {a}/{ta} {b}/{tb} {c}/{tc}\n")
                else:
                    out.write(f"f {a} {b} {c}\n")
            v_base += len(g["positions"])
            if uvs:
                vt_base += len(uvs)
            total_v += len(g["positions"])
            total_f += len(g["triangles"])
    return total_v, total_f


def write_bounds_obj(frag: dict, out_path: str):
    v_base = 1
    total_v = 0
    total_f = 0
    groups_by_idx = {g["index"]: g for g in frag["groups"]}
    with open(out_path, "w", encoding="ascii", newline="\n") as out:
        out.write(f"# RAGE 9 gtaFragType phBoundComposite: {frag['name']} ({len(frag['children'])} children)\n")
        for ch in frag["children"]:
            binfo = ch["bound"]
            if not binfo:
                continue
            pts, tris = bound_to_local_mesh(binfo)
            mat = ch["composite_matrix"]
            if mat:
                pts = [mat34_transform(mat, p) for p in pts]
            ginfo = groups_by_idx.get(ch["owner_group"])
            bname = safe_filename(ginfo["bone_name"]) if ginfo else f"grp{ch['owner_group']}"
            out.write(f"g child_{ch['index']:02d}_{bname}_{binfo['type_name']}\n")
            for x, y, z in pts:
                out.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
            for i0, i1, i2 in tris:
                out.write(f"f {v_base + i0} {v_base + i1} {v_base + i2}\n")
            v_base += len(pts)
            total_v += len(pts)
            total_f += len(tris)
    return total_v, total_f


# ---------------------------------------------------------------------------
# CLI Commands
# ---------------------------------------------------------------------------

def cmd_scan(args):
    fsize = os.path.getsize(args.rpf)
    sample_fracs = (
        [0.05, 0.15, 0.24, 0.35, 0.50, 0.65, 0.80, 0.91, 0.92, 0.93, 0.94, 0.95, 0.96, 0.97, 0.98, 0.99]
        if args.sample
        else None
    )
    found = 0
    scanned = 0
    flt = args.filter.lower() if args.filter else None

    with open(args.rpf, "rb") as f:
        for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb, sample_fracs, args.sample_mb):
            f.seek(win_base)
            buf = f.read(win_len)
            scanned += len(buf)
            for rel in range(0, len(buf) - 0x20, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                abs_off = win_base + rel
                virt, _, _ = read_rsc_full(f, abs_off, read_phys=False, max_chunks=8)
                ok, name = is_frag_type(virt)
                if not ok:
                    continue
                if flt and flt not in name.lower():
                    continue
                frag = parse_gta_frag_type(virt, decode_mesh=False, decode_bounds=False, verify_skel=False)
                if not frag:
                    continue
                if args.vehicles_only and frag["kind"] != "vehicle":
                    continue
                if args.glass_only and not (frag["glass_panes"] or frag["vehicle_windows"]):
                    continue
                found += 1
                nb = frag["skeleton"]["num_bones"] if frag["skeleton"] else 0
                print(
                    f"[{found:3d}] 0x{abs_off:010X}  {frag['kind']:<12s}  virt={len(virt):7,}B  "
                    f"bones={nb:3d}  grps={frag['num_groups']:2d}  ch={frag['num_children']:2d}  "
                    f"glass={len(frag['glass_panes'])}  vgw={len(frag['vehicle_windows'])}  {frag['name']}"
                )
                if found >= args.limit:
                    break
            if found >= args.limit:
                break

    print(f"\nScanned {scanned / 1024 / 1024:.2f} MiB of {args.rpf}: found {found} .yft resources.")


def cmd_inspect(args):
    off = int(args.offset, 0)
    with open(args.rpf, "rb") as f:
        virt, phys, cmeta = read_rsc_full(f, off, read_phys=not args.no_mesh)
    if not virt:
        sys.exit(f"Error: no valid RSC resource at 0x{off:X}")
    frag = parse_gta_frag_type(
        virt,
        phys if not args.no_mesh else b"",
        decode_mesh=not args.no_mesh,
        decode_bounds=True,
        verify_skel=True,
    )
    if not frag:
        sys.exit(f"Error: resource at 0x{off:X} is not a RAGE 9 gtaFragType (.yft)")

    print(f"=== gtaFragType (.yft) @ 0x{off:010X}: {frag['name']} [{frag['kind']}] ===")
    print(
        f"  RSC Segments : virt={len(virt):,}B (chunks={cmeta['virt_chunks']}/bm={cmeta['blockmap_virt_chunks']})  "
        f"phys={len(phys):,}B (chunks={cmeta['phys_chunks']}/bm={cmeta['blockmap_phys_chunks']})"
    )
    sph = frag["sphere"]
    cg0 = frag["cg_orig"]
    print(
        f"  Bounds/CG    : sphere=({sph[0]:+.3f},{sph[1]:+.3f},{sph[2]:+.3f}, r={sph[3]:.3f}m)  "
        f"origCG=({cg0[0]:+.3f},{cg0[1]:+.3f},{cg0[2]:+.3f})"
    )
    print(
        f"  Counts       : root_groups={frag['num_root_groups']}  groups={frag['num_groups']}  "
        f"children={frag['num_children']}  undamaged_mats={frag['undamaged_matrices_count']}  "
        f"sec_bounds={frag['secondary_bounds']['count'] if frag['secondary_bounds'] else 0}"
    )

    if frag["archetype"]:
        a = frag["archetype"]
        bc = a["bound_composite"]
        bc_s = f"phBoundComposite(children={bc['num_children']}, r={bc['radius']:.3f}m)" if bc else "None"
        print(
            f"  Archetype    : type={a['type']}  mass={a['mass']:.2f}kg  "
            f"inertia=({a['ang_inertia'][0]:.2f},{a['ang_inertia'][1]:.2f},{a['ang_inertia'][2]:.2f})  {bc_s}"
        )
        dam_s = (
            f"  damaged_swaps={frag['damaged_swap_children']}  "
            f"comp_idx_ok={frag['comp_idx_matches']}/{frag['num_children'] - frag['damaged_swap_children']}"
            if frag["damaged_swap_children"]
            else ""
        )
        print(
            f"  Bound Links  : composite==child ptrs {frag['bound_ptr_matches']}/{frag['num_children']}  "
            f"types={frag['bound_type_hist']}"
            + (f"  (in composite by ptr {frag['bound_ptr_found']}/{frag['num_children']})"
               if frag["bound_ptr_found"] != frag["bound_ptr_matches"] else "")
            + dam_s
        )
    if frag["secondary_bounds"]:
        sb = frag["secondary_bounds"]
        print(
            f"  Sec Bounds   : count={sb['count']} (stride=0x40B)  "
            f"valid_ptrs={sb['valid_ptrs']}/{sb['count']}  "
            f"bone_hash_match={sb['bone_hash_matches']}/{sb['count']}  types={sb['bound_types']}"
        )

    if frag["drawable"]:
        d = frag["drawable"]
        lod_s = ", ".join(f"LOD{li}({m}m/{g}g)" for li, (m, g) in sorted(d["lod_geom_counts"].items()))
        if d["geoms"]:
            tv = sum(len(g["positions"]) for g in d["geoms"])
            tt = sum(len(g["triangles"]) for g in d["geoms"])
            toob = sum(g["oob_indices"] for g in d["geoms"])
            print(
                f"  Drawable     : {d['name'] or '<unnamed>'}  [{lod_s}]  "
                f"LOD0 decoded={len(d['geoms'])} geoms, {tv:,} verts, {tt:,} tris, oob={toob}, aabb_err={d['aabb_err']:.5f}m"
            )
        else:
            print(f"  Drawable     : {d['name'] or '<unnamed>'}  shader_group={d['has_shader_group']}  [{lod_s or 'no LOD meshes'}]")

    if frag["skeleton"]:
        sk = frag["skeleton"]
        err_s = f"{sk['max_inv_bind_err']:.2e}" if sk["max_inv_bind_err"] is not None else "n/a"
        print(
            f"  Skeleton     : bones={sk['num_bones']}  hash_map={sk['hash_entries']}/{sk['hash_slots']}  "
            f"inv_bind_err={err_s}  group_joaat_match={frag['joaat_matches']}/{frag['num_groups']}"
        )

    if frag["glass_panes"]:
        print(f"\n  Glass Panes (bgPaneModelInfoBase, count={len(frag['glass_panes'])}):")
        for gp in frag["glass_panes"]:
            pb = gp["pos_base"]
            uv = gp["uv_bounds"]
            print(
                f"    pane[{gp['index']}] @ 0x{gp['off']:X}  size={gp['width_m']:.2f}m x {gp['height_m']:.2f}m  "
                f"origin=({pb[0]:+.3f},{pb[1]:+.3f},{pb[2]:+.3f})  uv=({uv[0]:.3f},{uv[1]:.3f}..{uv[2]:.3f},{uv[3]:.3f})  flags={gp['flags']}"
            )

    if frag["vehicle_windows"]:
        vh = frag["vgw_hdr"]
        print(f"\n  Vehicle Glass Windows (HWGV/CWGV @ 0x{vh['off']:X}, count={vh['num_windows']}, total=0x{vh['total_size']:X}B):")
        for w in frag["vehicle_windows"]:
            zr = w.get("z_range", (0.0, 0.0))
            print(
                f"    win[{w['index']}] comp={w['comp_id']:2d} -> grp[{str(w['group_index']):>2s}]  "
                f"bone={w['bone_name']:<18s}  grid={w.get('rows',0):2d}x{w.get('cols',0):<2d}  "
                f"geom={w.get('geom_index',0):2d}  data={w.get('data_size',0):4d}B  z=[{zr[0]:+.3f},{zr[1]:+.3f}]"
            )

    # Vehicle wheel / door / window quick summary
    if frag["kind"] == "vehicle" and frag["groups"]:
        wheels = [g["bone_name"] for g in frag["groups"] if "wheel_" in g["bone_name"] or "brakedisc_" in g["bone_name"]]
        doors = [g["bone_name"] for g in frag["groups"] if any(k in g["bone_name"] for k in ("door_", "bonnet", "boot", "bumper_"))]
        if wheels or doors:
            print(f"\n  Vehicle Part Links:")
            if wheels:
                print(f"    Wheels/Brakes ({len(wheels)}): {', '.join(wheels)}")
            if doors:
                print(f"    Doors/Panels  ({len(doors)}): {', '.join(doors)}")

    if frag["groups"]:
        lim = len(frag["groups"]) if args.all_groups else args.groups_limit
        print(f"\n  fragTypeGroup Hierarchy (showing {min(lim, len(frag['groups']))}/{len(frag['groups'])}):")
        for g in frag["groups"][:lim]:
            ch_parts = []
            for ci in range(g["first_child"], min(g["end_child"], len(frag["children"]))):
                ch = frag["children"][ci]
                bi = ch["bound"]
                bt = bi["type_name"] if bi else "None"
                extra = f"{bi['poly_count']}p" if (bi and bi["poly_count"]) else f"r={bi['radius']:.2f}" if bi else ""
                tx, ty, tz = ch["composite_trn"]
                ch_parts.append(f"c{ci}:{bt}({extra},{ch['mass']:.1f}kg@{tx:+.2f},{ty:+.2f},{tz:+.2f})")
            for ci in range(g["end_child"], min(g["end_damaged_child"], len(frag["children"]))):
                ch = frag["children"][ci]
                bi = ch["bound"]
                bt = bi["type_name"] if bi else "None"
                extra = f"{bi['poly_count']}p" if (bi and bi["poly_count"]) else f"r={bi['radius']:.2f}" if bi else ""
                ch_parts.append(f"dam:c{ci}:{bt}({extra},{ch['mass']:.1f}kg)")
            ch_s = ", ".join(ch_parts[:3]) + (f", +{len(ch_parts)-3} more" if len(ch_parts) > 3 else "")
            print(
                f"    G[{g['index']:2d}] par={g['parent']:2d} bone[{g['bone_index']:3d}]={g['bone_name']:<24s} "
                f"str={g['strength']:6.1f} hp={g['damage_health']:5.0f}/{g['weapon_health']:5.0f} "
                f"fl=0x{g['flags0']:08X}  {ch_s}"
            )
        if len(frag["groups"]) > lim:
            print(f"    ... (+{len(frag['groups']) - lim} more groups; pass --all-groups to print all)")


def cmd_export(args):
    off = int(args.offset, 0)
    with open(args.rpf, "rb") as f:
        virt, phys, cmeta = read_rsc_full(f, off, read_phys=True)
    if not virt:
        sys.exit(f"Error: no valid RSC resource at 0x{off:X}")
    frag = parse_gta_frag_type(virt, phys, decode_mesh=True, decode_bounds=True, verify_skel=True)
    if not frag:
        sys.exit(f"Error: resource at 0x{off:X} is not a RAGE 9 gtaFragType (.yft)")

    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    stem = safe_filename(frag["name"])

    # 1. JSON summary
    summary = {
        "rpf": args.rpf,
        "offset": f"0x{off:X}",
        "name": frag["name"],
        "kind": frag["kind"],
        "virt_bytes": len(virt),
        "phys_bytes": len(phys),
        "chunks": cmeta,
        "sphere": list(frag["sphere"]),
        "cg_orig": list(frag["cg_orig"]),
        "num_root_groups": frag["num_root_groups"],
        "num_groups": frag["num_groups"],
        "num_children": frag["num_children"],
        "joaat_matches": frag["joaat_matches"],
        "bound_ptr_matches": frag["bound_ptr_matches"],
        "bound_type_hist": frag["bound_type_hist"],
        "skeleton_bones": frag["skeleton"]["num_bones"] if frag["skeleton"] else 0,
        "skeleton_inv_bind_err": frag["skeleton"]["max_inv_bind_err"] if frag["skeleton"] else None,
        "glass_panes": frag["glass_panes"],
        "vehicle_windows": frag["vehicle_windows"],
        "groups": frag["groups"],
        "children": [
            {
                "index": c["index"],
                "owner_group": c["owner_group"],
                "mass": c["mass"],
                "composite_trn": list(c["composite_trn"]),
                "bound_type": c["bound"]["type_name"] if c["bound"] else None,
                "bound_verts": c["bound"]["vert_count"] if c["bound"] else 0,
                "bound_polys": c["bound"]["poly_count"] if c["bound"] else 0,
                "bound_oob": c["bound"]["oob"] if c["bound"] else 0,
            }
            for c in frag["children"]
        ],
    }
    json_path = os.path.join(out_dir, f"{stem}_summary.json")
    with open(json_path, "w", encoding="utf-8") as jf:
        json.dump(summary, jf, indent=2)
    print(f"Exported summary : {json_path}")

    # 2. Drawable OBJ
    if frag["drawable"] and frag["drawable"]["geoms"]:
        drw_path = os.path.join(out_dir, f"{stem}_drawable.obj")
        dv, df = write_drawable_obj(frag["drawable"], drw_path)
        toob = sum(g["oob_indices"] for g in frag["drawable"]["geoms"])
        print(
            f"Exported drawable: {drw_path} ({len(frag['drawable']['geoms'])} geoms, "
            f"{dv:,} verts, {df:,} faces, oob={toob}, aabb_err={frag['drawable']['aabb_err']:.5f}m)"
        )
    else:
        print("Exported drawable: (skipped — no LOD0 renderable mesh in this .yft)")

    # 3. Combined Bounds OBJ
    if frag["children"]:
        bnd_path = os.path.join(out_dir, f"{stem}_bounds.obj")
        bv, bf = write_bounds_obj(frag, bnd_path)
        boob = sum(c["bound"]["oob"] for c in frag["children"] if c["bound"])
        print(f"Exported bounds  : {bnd_path} ({len(frag['children'])} children, {bv:,} verts, {bf:,} faces, oob={boob})")


def _hist(values) -> str:
    """Render a Counter as '{value: count, ...}' sorted by descending count."""
    c = Counter(values)
    items = sorted(c.items(), key=lambda kv: (-kv[1], str(kv[0])))
    return "{" + ", ".join(f"{k}: {v}" for k, v in items) + "}"


def _hx(v: int, width: int = 8) -> str:
    return "0x" + format(v, f"0{width}X")


def cmd_verify(args):
    """Print the raw facts docs/fragments_yft.md claims for one .yft (header, groups, children, ...)."""
    off = int(args.offset, 0)
    with open(args.rpf, "rb") as f:
        virt, phys, cmeta = read_rsc_full(f, off, read_phys=True)
    if not virt:
        sys.exit(f"Error: no valid RSC resource at 0x{off:X}")
    frag = parse_gta_frag_type(virt, phys, decode_mesh=True, decode_bounds=False, verify_skel=True)
    if not frag:
        sys.exit(f"Error: resource at 0x{off:X} is not a RAGE 9 gtaFragType (.yft)")

    def u64(o):
        return struct.unpack_from("<Q", virt, o)[0]

    bones = frag["skeleton"]["bones"] if frag["skeleton"] else []
    nb = len(bones)
    gs = frag["groups"]
    chs = frag["children"]
    a = frag["archetype"]

    print(f"=== verify .yft @ 0x{off:010X}: {frag['name']} [{frag['kind']}] ===")
    # -- header -------------------------------------------------------------
    same = (cmeta["virt_chunks"] == cmeta["blockmap_virt_chunks"]
            and cmeta["phys_chunks"] == cmeta["blockmap_phys_chunks"])
    print(f"[hdr] virt=0x{len(virt):X} ({len(virt):,}B)  phys=0x{len(phys):X} ({len(phys):,}B)  "
          f"chunks virt={cmeta['virt_chunks']} phys={cmeta['phys_chunks']}  "
          f"blockMap@0x{voff(u64(0x08)):X} +0x08=(v={cmeta['blockmap_virt_chunks']}, p={cmeta['blockmap_phys_chunks']})  "
          f"chunks==blockMap: {same}")
    print("[hdr] ptrs " + " ".join(f"+0x{o:02X}=0x{u64(o):X}"
                                   for o in (0x08, 0x10, 0x18, 0x20, 0x28, 0x38, 0x90, 0x98, 0xA8, 0xF0)))
    print(f"[hdr] +0x30 u16[4]={struct.unpack_from('<4H', virt, 0x30)}")
    cg_w = struct.unpack_from("<I", virt, 0x6C)[0]
    root_bone = bones[0]["name"] if bones else ""
    print(f"[hdr] +0x6C origCG.w={_hx(cg_w)}  joaat(bone[0]={root_bone!r})={_hx(joaat(root_bone))}  "
          f"match={bool(root_bone) and joaat(root_bone) == cg_w}")
    ub = frag["cg_unbroken"]
    print(f"[hdr] +0x70 unbrokenCG=({ub[0]:+.3f},{ub[1]:+.3f},{ub[2]:+.3f})  nonzero={any(x != 0 for x in ub)}")
    b8 = struct.unpack_from("<II", virt, 0xB8)
    grav = struct.unpack_from("<f", virt, 0xD0)[0]
    grav_raw = struct.unpack_from("<I", virt, 0xD0)[0]
    d8 = struct.unpack_from("<HH", virt, 0xD8)
    u100 = struct.unpack_from("<I", virt, 0x100)[0]
    print(f"[hdr] +0xB8 u32[2]=({_hx(b8[0])}, {_hx(b8[1])})  +0xD0 gravity={grav:.4f} ({_hx(grav_raw)})  "
          f"+0xD8 u16[2]=({_hx(d8[0], 4)}, {_hx(d8[1], 4)})  +0x100 u32={u100}  bones={nb}")
    print(f"[hdr] +0x90 undamaged_mats={frag['undamaged_matrices_count']}  "
          f"equals bones: {frag['undamaged_matrices_count'] == nb}")

    # -- archetype ----------------------------------------------------------
    if a:
        ao = a["off"]
        inv = struct.unpack_from("<4f", virt, ao + 0x50)
        bp = u64(ao + 0x20)
        btype = virt[voff(bp) + 0x10] if is_vptr(bp) and voff(bp) + 0x11 <= len(virt) else -1
        iner = a["ang_inertia"]
        inv_m = 1.0 / a["mass"] if a["mass"] else 0.0
        print(f"[arch] @0x{ao:X} type={a['type']} name={a['name']!r} bounds@0x{voff(bp):X} bound_type={btype}  "
              f"inertia=({iner[0]:.3f},{iner[1]:.3f},{iner[2]:.3f}) mass={a['mass']:.3f}  "
              f"inv=({inv[0]:.3f},{inv[1]:.3f},{inv[2]:.3f}) inv_mass={inv[3]:.4f} (1/mass={inv_m:.4f})")

    # -- groups -------------------------------------------------------------
    if gs:
        go = voff(u64(0x20))
        flags1 = [struct.unpack_from("<I", virt, go + g["index"] * 0x70 + 4)[0] for g in gs]
        print(f"[grp] n={len(gs)}  joaat(bone_name)==+0x08: {frag['joaat_matches']}/{len(gs)}  "
              f"roots(parent=-1)={sum(1 for g in gs if g['parent'] == -1)}")
        print(f"[grp] flags0 hist={_hist(_hx(g['flags0']) for g in gs)}")
        print(f"[grp] flags1 hist={_hist(_hx(v) for v in flags1)}")
        for key in ("strength", "force_trans_up", "force_trans_down", "min_damage_force",
                    "damage_health", "weapon_health"):
            print(f"[grp] {key} hist={_hist(g[key] for g in gs)}")
        direct = Counter(g["parent"] for g in gs)
        ncg_ok = sum(1 for g in gs if g["num_child_groups"] == direct.get(g["index"], 0))
        fcg_ok = sum(1 for g in gs if (g["first_child_group"] == 0xFFFF) == (direct.get(g["index"], 0) == 0))
        span = sum(max(0, g["end_child"] - g["first_child"]) for g in gs)
        dam_span = sum(g["num_damaged_children"] for g in gs)
        end_all_ok = sum(1 for g in gs if g["end_all_child"] == g["end_damaged_child"])
        print(f"[grp] num_child_groups == #groups naming it parent: {ncg_ok}/{len(gs)}  "
              f"first_child_group==0xFFFF iff leaf: {fcg_ok}/{len(gs)}  "
              f"G[0].num_child_groups={gs[0]['num_child_groups']}  "
              f"sum(end-first)={span}  sum(end_dam-end_undam)={dam_span}  "
              f"end_all==end_dam: {end_all_ok}/{len(gs)} (children={frag['num_children']})")

    # -- children -----------------------------------------------------------
    if chs:
        owner_ok = sum(1 for ch in chs if ch["owner_group"] < len(gs)
                       and gs[ch["owner_group"]]["first_child"] <= ch["index"] < gs[ch["owner_group"]]["end_child"])
        owner_all_ok = sum(1 for ch in chs if ch["owner_group"] < len(gs)
                           and gs[ch["owner_group"]]["first_child"] <= ch["index"] < gs[ch["owner_group"]]["end_damaged_child"])
        n_dam = frag["damaged_swap_children"]
        n_att = len(chs) - n_dam
        dam_in_range = sum(
            1 for ch in chs
            if ch["is_damaged_swap"] and ch["owner_group"] < len(gs)
            and gs[ch["owner_group"]]["end_child"] <= ch["index"] < gs[ch["owner_group"]]["end_damaged_child"]
        )
        dam_out_comp = sum(1 for ch in chs if ch["is_damaged_swap"] and ch["composite_slot"] is None)
        slots = a["bound_composite"]["num_children"] if a and a["bound_composite"] else 0
        print(f"[ch] n={len(chs)}  child_id==index: {sum(1 for ch in chs if ch['child_id'] == ch['index'])}/{len(chs)}  "
              f"owner_group range contains child: {owner_ok}/{len(chs)} (incl. damaged: {owner_all_ok}/{len(chs)})")
        print(f"[ch] comp_idx(+0x4A)==composite slot: {frag['comp_idx_matches']}/{n_att}  "
              f"damaged_swaps(0xFFFF)={n_dam} (in [end_undam..end_dam): {dam_in_range}/{n_dam}, "
              f"not_in_composite: {dam_out_comp}/{n_dam})")
        print(f"[ch] composite ptr by index: {frag['bound_ptr_matches']}/{len(chs)}  "
              f"by ptr: {frag['bound_ptr_found']}/{len(chs)}  composite slots={slots}")
        print(f"[ch] bound types={_hist(ch['bound']['type_name'] for ch in chs if ch['bound'])}")
        print(f"[ch] +0x1C flags hist={_hist(ch['child_flags'] for ch in chs)}")
        print(f"[ch] +0x40 type_flags hist={_hist(_hx(ch['type_flags']) for ch in chs)}")
        print(f"[ch] +0x44 include_flags hist={_hist(_hx(ch['include_flags']) for ch in chs)}")

    # -- secondary bounds (+0x38, 0x40 B stride) ----------------------------
    sb = frag["secondary_bounds"]
    if sb:
        tf_s = _hist(_hx(it["type_flags"]) for it in sb["items"])
        lm_s = _hist(_hx(it["layer_meta"], 16) for it in sb["items"])
        bt_s = _hist(it["bound"]["type_name"] for it in sb["items"] if it["bound"])
        print(f"[sec] count={sb['count']}  stride=0x40B  valid_ptrs={sb['valid_ptrs']}/{sb['count']}  "
              f"bone_hash_matches={sb['bone_hash_matches']}/{sb['count']}  desc_flags={_hx(sb['flags'], 16)}")
        print(f"[sec] type_flags={tf_s}  layer_meta={lm_s}  types={bt_s}")

    # -- phBound Type 0x0E (TaperedCylinder, 0x90 B) ------------------------
    t14_bos = set()
    for ch in chs:
        if ch["bound"] and ch["bound"]["type"] == 0x0E:
            t14_bos.add(ch["bound"]["off"])
    if sb:
        for it in sb["items"]:
            if it["bound"] and it["bound"]["type"] == 0x0E:
                t14_bos.add(it["bound"]["off"])
    if t14_bos:
        t14_res = [verify_tapered_cylinder(virt, bo) for bo in sorted(t14_bos)]
        t14_res = [r for r in t14_res if r is not None]
        if t14_res:
            nt = sum(1 for r in t14_res if r["tapered"])
            nm = sum(1 for r in t14_res if r["margin"] > 0)
            tz = sum(1 for r in t14_res if r["tail_zero"])
            print(
                f"[t14] unique={len(t14_res)} (tapered={nt}, margin>0={nm}, tail_zero={tz}/{len(t14_res)})  "
                f"max_err: h={max(r['h_err'] for r in t14_res):.2e} "
                f"rmax={max(r['rmax_err'] for r in t14_res):.2e} "
                f"f7c={max(r['f7c_err'] for r in t14_res):.2e} "
                f"f80={max(r['f80_err'] for r in t14_res):.2e} "
                f"vol_rel={max(r['vol_rel'] for r in t14_res):.2e} "
                f"cg_y={max(r['cg_y_err'] for r in t14_res):.2e} "
                f"rad={max(r['rad_err'] for r in t14_res):.2e}"
            )

    # -- vehicle glass ------------------------------------------------------
    vh = frag["vgw_hdr"]
    if vh:
        ws = frag["vehicle_windows"]
        print(f"[hwgv] @0x{vh['off']:X} win_hdr_size=0x{vh['win_hdr_size']:X} num={vh['num_windows']} "
              f"total=0x{vh['total_size']:X}  CWGV magic ok: {sum(1 for w in ws if 'rows' in w)}/{len(ws)}")
        spans = sorted((w["rel_off"], w.get("data_size", 0)) for w in ws)
        fits = 0
        for i, (ro, ds) in enumerate(spans):
            nxt = spans[i + 1][0] if i + 1 < len(spans) else vh["total_size"]
            if ro + 0x70 + ds <= nxt:
                fits += 1
        cid_ok = 0
        for w in ws:
            wo = vh["off"] + w["rel_off"]
            if "rows" in w and struct.unpack_from("<H", virt, wo + 0x44)[0] == w["comp_id"]:
                cid_ok += 1
        print(f"[hwgv] rel_off+0x70+data_size <= next window/total_size: {fits}/{len(ws)}  "
              f"comp_id < num_children: {sum(1 for w in ws if w['comp_id'] < len(chs))}/{len(ws)}  "
              f"CWGV+0x44 == dir comp_id: {cid_ok}/{len(ws)}")

    # -- drawable meshlets --------------------------------------------------
    d = frag["drawable"]
    if d and d["geoms"]:
        geoms = d["geoms"]
        print(f"[mesh] LOD0 geoms={len(geoms)}  ml_hdr0 hist={_hist(_hx(g['ml_hdr0']) for g in geoms)}  "
              f"bit30: {sum(1 for g in geoms if g['ml_hdr0'] & 0x40000000)}/{len(geoms)}  "
              f"bit31(u16 idx): {sum(1 for g in geoms if g['ml_hdr0'] & 0x80000000)}/{len(geoms)}  "
              f"oob={sum(g['oob_indices'] for g in geoms)}")


def resolve_paths(args) -> None:
    """Fill path defaults after parsing: archive under --game-dir, export --out, read-only guard."""
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, DEFAULT_REL)
    if args.cmd == "export":
        if not args.out:
            stem = os.path.splitext(os.path.basename(args.rpf))[0]
            args.out = gta6_paths.default_out_dir(TOOL, f"{stem}_{int(args.offset, 0):X}")
        gta6_paths.check_out_path(args.out, args.game_dir)


def main():
    p = argparse.ArgumentParser(description="RAGE 9 Fragment Type (.yft / gtaFragType) Inspector & Exporter")
    gta6_paths.add_game_dir_arg(p)
    sub = p.add_subparsers(dest="cmd", required=True)
    rpf_help = gta6_paths.archive_help(DEFAULT_REL, "RPF9 archive")

    ps = sub.add_parser("scan", help="Scan an RPF9 archive for .yft (gtaFragType) resources")
    ps.add_argument("rpf", nargs="?", help=rpf_help)
    ps.add_argument("--offset-mb", type=int, default=0, help="Start offset in MiB (ignored with --sample)")
    ps.add_argument("--max-mb", type=int, default=16, help="Max MiB to scan (0 = to EOF)")
    ps.add_argument("--sample", action="store_true", help="Sample across archive fractions")
    ps.add_argument("--sample-mb", type=int, default=4, help="Window size per sample slice in MiB")
    ps.add_argument("--limit", type=int, default=20, help="Max .yft resources to list")
    ps.add_argument("--filter", type=str, default=None, help="Case-insensitive substring filter on fragment name")
    ps.add_argument("--vehicles-only", action="store_true", help="Only list vehicle fragments (with HWGV windows)")
    ps.add_argument("--glass-only", action="store_true", help="Only list fragments with glass panes or vehicle windows")
    gta6_paths.add_game_dir_arg(ps, suppress=True)
    ps.set_defaults(func=cmd_scan)

    pi = sub.add_parser("inspect", help="Inspect a .yft (gtaFragType) resource in detail")
    pi.add_argument("rpf", nargs="?", help=rpf_help)
    pi.add_argument("--offset", required=True, help="Hex or decimal byte offset of RSC resource in archive")
    pi.add_argument("--groups-limit", type=int, default=20, help="Max fragTypeGroup rows to print")
    pi.add_argument("--all-groups", action="store_true", help="Print all fragTypeGroup rows")
    pi.add_argument("--no-mesh", action="store_true", help="Skip physical segment / drawable mesh decoding")
    gta6_paths.add_game_dir_arg(pi, suppress=True)
    pi.set_defaults(func=cmd_inspect)

    pv = sub.add_parser("verify", help="Print the raw header/group/child/HWGV facts docs/fragments_yft.md cites")
    pv.add_argument("rpf", nargs="?", help=rpf_help)
    pv.add_argument("--offset", required=True, help="Hex or decimal byte offset of RSC resource in archive")
    gta6_paths.add_game_dir_arg(pv, suppress=True)
    pv.set_defaults(func=cmd_verify)

    pe = sub.add_parser("export", help="Export .yft hierarchy JSON + drawable .obj + bounds .obj")
    pe.add_argument("rpf", nargs="?", help=rpf_help)
    pe.add_argument("--offset", required=True, help="Hex or decimal byte offset of RSC resource in archive")
    pe.add_argument("--out", default=None, metavar="DIR",
                    help="Output directory path (default: "
                         + gta6_paths.default_out_dir(TOOL, "<archive>_<OFFSET>") + ")")
    gta6_paths.add_game_dir_arg(pe, suppress=True)
    pe.set_defaults(func=cmd_export)

    args = p.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
