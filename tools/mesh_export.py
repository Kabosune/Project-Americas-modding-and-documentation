#!/usr/bin/env python3
"""
mesh_export.py - RAGE 9 3D Geometry, Physics Bounds & RT BVH4 Inspector / OBJ Exporter

Standalone Python 3 (stdlib-only) CLI for inspecting and exporting RAGE 9 geometry from
unencrypted RPF9-embedded RSC resources in the game dir (--game-dir; default env GTA6_DIR, else D:\\Games\\GTA6):
  - ydr  : Inspect / export rmcDrawable (.ydr) or pgDictionary<rmcDrawable> (.ydd) from levels.rpf
  - ybn  : Inspect / export phBoundComposite / phBoundBVH (.ybn) collision meshes from levels.rpf
  - bvh4 : Inspect / validate rage::rtBvh4Resource (0x81020006) BLAS topology & export AABB/OBB box
  - scan : Scan an RPF9 archive window for exportable YDR, YDD, YBN, or BVH4 resource offsets
  - verify: Dump raw fields / check layout claims of docs/geometry_and_bounds.md (one offset or a sweep)
"""

import argparse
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

TOOL = "mesh_export"
DEFAULT_REL = "levels.rpf"
BVH4_DEFAULT_REL = os.path.join("pack", "core_bvh4", "core_bvh4.rpf")


# ---------------------------------------------------------------------------
# RSC9 / RPF9 Decompression & Pointer Helpers
# ---------------------------------------------------------------------------

def align16(n: int) -> int:
    return (n + 15) & ~15


def is_virt_ptr(p: int) -> bool:
    return (p >> 28) == 5 and (p >> 32) == 0


def is_phys_ptr(p: int) -> bool:
    return (p >> 28) == 6 and (p >> 32) == 0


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


def _decompress_one_stream(f, offset: int, init_read: int = 1024 * 1024, max_read: int = 32 * 1024 * 1024):
    """Decompress a single zlib stream starting at `offset`.
    Returns (decompressed_bytes, compressed_byte_len) or (None, 0).
    """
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


def read_rsc(f, base: int, max_virt_chunks: int = 16, max_phys_chunks: int = 32, read_phys: bool = True):
    """Decompress virtual and (optionally) physical segments of an RSC resource at `base`.
    Returns (virt_bytes, phys_bytes, phys_file_offset) or (None, None, base).
    """
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None, None, base

    cur = base + 16
    virt = bytearray()
    n_streams = 0
    for _ in range(max_virt_chunks):
        part, comp_len = _decompress_one_stream(f, cur, init_read=512 * 1024, max_read=16 * 1024 * 1024)
        if part is None:
            break
        virt.extend(part)
        n_streams += 1
        cur = align16(cur + comp_len)
        if len(virt) >= 16:
            pmap = struct.unpack_from("<Q", virt, 8)[0]
            pm = pmap & 0x0FFFFFFF
            if is_virt_ptr(pmap) and pm < len(virt):
                # Page map +0x08: u8 virtual-page count (one zlib stream per page), +0x09: u8 physical-page
                # count. A virtual segment can span several streams (e.g. 0x10000 + tail) with the page map
                # inside the first one, so keep reading until all virtual pages are in.
                n_virt = virt[pm + 8] if pm + 9 < len(virt) else 0
                if n_streams >= n_virt:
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


def parse_int(s: str) -> int:
    return int(s, 0)


# ---------------------------------------------------------------------------
# 1. rmcDrawable (.ydr) & pgDictionary<rmcDrawable> (.ydd)
# ---------------------------------------------------------------------------

def vb_buffer_offset(virt: bytes, geom_off: int):
    """Virtual offset of a grmGeometry's vertex grcBuffer (+0x08 pointer; fallback inline +0x50)."""
    p = struct.unpack_from("<Q", virt, geom_off + 0x08)[0]
    vbo = (p & 0x0FFFFFFF) if is_virt_ptr(p) else geom_off + 0x50
    return vbo if vbo + 0x20 <= len(virt) else None


def decode_ydr_geometry(virt: bytes, phys: bytes, geom_off: int):
    """Decode one RAGE 9 grmGeometry (0xA0 B) from virtual + physical segments.
    Returns a dict with positions, uvs, normals, triangles, meshlet stats, and stream formats.
    """
    if geom_off + 0x90 > len(virt):
        return None

    ml_info_ptr = struct.unpack_from("<Q", virt, geom_off + 0x40)[0]
    # +0x08 points to the vertex grcBuffer: normally inline at this+0x50, but moved to the start of
    # the next virtual page when it would straddle a page boundary (e.g. geom @0x5FF80 -> 0x60000).
    vbo = vb_buffer_offset(virt, geom_off)
    if vbo is None:
        return None
    vb_elem_cnt, vb_bpe, vb_align = struct.unpack_from("<IHH", virt, vbo + 0x08)
    vb_flags = struct.unpack_from("<I", virt, vbo + 0x10)[0]
    vb_phys_ptr = struct.unpack_from("<Q", virt, vbo + 0x18)[0]

    if not is_virt_ptr(ml_info_ptr) or not is_phys_ptr(vb_phys_ptr):
        return None

    vb_off = vb_phys_ptr & 0x0FFFFFFF
    vb_size = vb_elem_cnt * vb_bpe
    if vb_off + 0x80 > len(phys):
        return None

    # 22-slot SoA vertex stream descriptor table at vb_off + 0x00..0x57
    descs = struct.unpack_from("<22I", phys, vb_off)
    slots = {}
    for si, dval in enumerate(descs):
        if dval != 0:
            slots[si] = (dval >> 7, dval & 0x7F)

    if 0 not in slots:
        return None
    pos_rel_off, pos_fmt = slots[0]

    # Meshlet / Index buffer descriptor at ml_info_ptr
    mio = ml_info_ptr & 0x0FFFFFFF
    if mio + 0x10 > len(virt):
        return None
    ib_buf_ptr = struct.unpack_from("<Q", virt, mio)[0]
    if not is_virt_ptr(ib_buf_ptr):
        return None
    ibo = ib_buf_ptr & 0x0FFFFFFF
    if ibo + 0x20 > len(virt):
        return None
    ib_elem_cnt, ib_bpe = struct.unpack_from("<IH", virt, ibo + 0x08)
    ib_phys_ptr = struct.unpack_from("<Q", virt, ibo + 0x18)[0]
    if not is_phys_ptr(ib_phys_ptr):
        return None
    ib_off = ib_phys_ptr & 0x0FFFFFFF
    if ib_off + 0x0C > len(phys):
        return None

    ml_hdr0, total_prims, total_vidxs = struct.unpack_from("<III", phys, ib_off)
    ml_cnt = ml_hdr0 & 0xFFFFFF
    ml_flag = ml_hdr0 >> 24
    is_u16 = (ml_flag == 0x80)
    vidx_stride = 2 if is_u16 else 4

    ml_desc_off = ib_off + 0x0C
    prim_arr_off = ml_desc_off + ml_cnt * 16
    vidx_arr_off = prim_arr_off + total_prims * 4
    if vidx_arr_off + total_vidxs * vidx_stride > len(phys):
        return None

    # Parse 16-byte meshlet descriptors (+0x04: u16 vert_offset, u16 prim_offset)
    meshlets = []
    for m in range(ml_cnt):
        v_off, p_off = struct.unpack_from("<HH", phys, ml_desc_off + m * 16 + 4)
        meshlets.append((v_off, p_off))

    vidxs = struct.unpack_from(f"<{total_vidxs}{'H' if is_u16 else 'I'}", phys, vidx_arr_off)
    if not vidxs:
        return None
    vert_count = max(vidxs) + 1

    # Unpack triangles across all meshlets
    triangles = []
    oob_indices = 0
    degenerate = 0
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
            g0 = vidxs[v_off + l0]
            g1 = vidxs[v_off + l1]
            g2 = vidxs[v_off + l2]
            if g0 == g1 or g1 == g2 or g0 == g2:
                degenerate += 1
            triangles.append((g0, g1, g2))

    # Decode Slot 0: Positions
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
            # Byte layout: [v bits 0-7][u bits 0-23][v bits 8-23][w bits 0-15]
            u = ox + ((q >> 8) & 0xFFFFFF) * sx
            v = oy + ((q & 0xFF) | (((q >> 32) & 0xFFFF) << 8)) * sy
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

    # Decode Slot 3: UV0 (optional)
    uvs = None
    if 3 in slots:
        uv_rel_off, uv_fmt = slots[3]
        if uv_fmt == 0x42 and vb_off + uv_rel_off + vert_count * 8 <= len(phys):
            uvs = [struct.unpack_from("<2f", phys, vb_off + uv_rel_off + i * 8) for i in range(vert_count)]
        elif uv_fmt == 0x28 and vb_off + uv_rel_off + vert_count * 4 <= len(phys):
            uvs = [struct.unpack_from("<2e", phys, vb_off + uv_rel_off + i * 4) for i in range(vert_count)]

    # Decode Slot 2: Normals (uncompressed float32x3 when fmt == 0x63)
    normals = None
    if 2 in slots:
        n_rel_off, n_fmt = slots[2]
        if n_fmt == 0x63 and vb_off + n_rel_off + vert_count * 12 <= len(phys):
            normals = [struct.unpack_from("<3f", phys, vb_off + n_rel_off + i * 12) for i in range(vert_count)]

    return {
        "positions": positions,
        "uvs": uvs,
        "normals": normals,
        "triangles": triangles,
        "meshlet_count": ml_cnt,
        "meshlet_flag": ml_flag,
        "pos_fmt": pos_fmt,
        "axis_mode": axis_mode,
        "slots": {k: hex(v[1]) for k, v in slots.items()},
        "vb_size": vb_size,
        "ib_size": ib_elem_cnt * ib_bpe,
        "oob_indices": oob_indices,
        "degenerate_tris": degenerate,
    }


def parse_rmc_drawable_full(virt: bytes, phys: bytes, base_off: int = 0, lod_index: int = 0):
    """Parse an rmcDrawable at `base_off` in `virt` and decode all geometries for `lod_index`."""
    if base_off + 0xB0 > len(virt):
        return None
    vtable = struct.unpack_from("<Q", virt, base_off)[0]
    sg_ptr = struct.unpack_from("<Q", virt, base_off + 0x10)[0]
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
    lod_dists = struct.unpack_from("<4f", virt, base_off + 0x70)
    name_ptr = struct.unpack_from("<Q", virt, base_off + 0xA8)[0]
    name = read_cstr(virt, name_ptr & 0x0FFFFFFF) if is_virt_ptr(name_ptr) else "<unnamed>"

    avail_lods = [i for i, p in enumerate(lods) if is_virt_ptr(p)]
    if not avail_lods:
        return None
    if lod_index not in avail_lods:
        lod_index = avail_lods[0]

    lo = lods[lod_index] & 0x0FFFFFFF
    if lo + 12 > len(virt):
        return None
    m_ptr, m_cnt, _ = struct.unpack_from("<QHH", virt, lo)
    if not is_virt_ptr(m_ptr) or m_cnt > 256:
        return None

    geoms = []
    mo_arr = m_ptr & 0x0FFFFFFF
    for mi in range(m_cnt):
        if mo_arr + mi * 8 + 8 > len(virt):
            break
        mp = struct.unpack_from("<Q", virt, mo_arr + mi * 8)[0]
        if not is_virt_ptr(mp):
            continue
        mo = mp & 0x0FFFFFFF
        if mo + 0x28 > len(virt):
            continue
        g_ptr, g_cnt, _ = struct.unpack_from("<QHH", virt, mo + 0x08)
        shd_idx_ptr = struct.unpack_from("<Q", virt, mo + 0x20)[0]
        shd_indices = []
        if is_virt_ptr(shd_idx_ptr):
            so = shd_idx_ptr & 0x0FFFFFFF
            if so + g_cnt * 2 <= len(virt):
                shd_indices = list(struct.unpack_from(f"<{g_cnt}H", virt, so))
        if not is_virt_ptr(g_ptr) or g_cnt > 512:
            continue
        go_arr = g_ptr & 0x0FFFFFFF
        for gi in range(g_cnt):
            if go_arr + gi * 8 + 8 > len(virt):
                break
            gp = struct.unpack_from("<Q", virt, go_arr + gi * 8)[0]
            if not is_virt_ptr(gp):
                continue
            g = decode_ydr_geometry(virt, phys, gp & 0x0FFFFFFF)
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
        "lod_dists": lod_dists,
        "geoms": geoms,
    }


def parse_ydd_entries(virt: bytes):
    """If `virt` is a pgDictionary<rmcDrawable> (.ydd), return list of (hash, drawable_virt_off)."""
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
    ho = h_ptr & 0x0FFFFFFF
    do = d_ptr & 0x0FFFFFFF
    if ho + d_cnt * 4 > len(virt) or do + d_cnt * 8 > len(virt):
        return None
    entries = []
    for i in range(d_cnt):
        h = struct.unpack_from("<I", virt, ho + i * 4)[0]
        ep = struct.unpack_from("<Q", virt, do + i * 8)[0]
        if not is_virt_ptr(ep):
            return None
        entries.append((h, ep & 0x0FFFFFFF))
    return entries


def compute_aabb_error(positions_iter, hdr_min, hdr_max):
    mn = [1e30, 1e30, 1e30]
    mx = [-1e30, -1e30, -1e30]
    count = 0
    for x, y, z in positions_iter:
        if x < mn[0]: mn[0] = x
        if y < mn[1]: mn[1] = y
        if z < mn[2]: mn[2] = z
        if x > mx[0]: mx[0] = x
        if y > mx[1]: mx[1] = y
        if z > mx[2]: mx[2] = z
        count += 1
    if count == 0:
        return None, None, -1.0
    err = max(
        max(abs(mn[i] - hdr_min[i]) for i in range(3)),
        max(abs(mx[i] - hdr_max[i]) for i in range(3)),
    )
    return tuple(mn), tuple(mx), err


def write_drawable_obj(drw: dict, out_path: str):
    """Export a parsed rmcDrawable to a Wavefront .obj file."""
    v_base = 1
    vt_base = 1
    vn_base = 1
    total_v = 0
    total_f = 0

    with open(out_path, "w", encoding="ascii", newline="\n") as out:
        out.write(f"# RAGE 9 rmcDrawable: {drw['name']} (LOD{drw['lod_index']})\n")
        mn, mx = drw["aabb_min"], drw["aabb_max"]
        out.write(f"# Header AABB: ({mn[0]:.6f}, {mn[1]:.6f}, {mn[2]:.6f}) .. ({mx[0]:.6f}, {mx[1]:.6f}, {mx[2]:.6f})\n")
        for g in drw["geoms"]:
            out.write(f"g m{g['model_index']}_g{g['geom_index']}_shd{g['shader_index']}\n")
            positions = g["positions"]
            uvs = g["uvs"]
            normals = g["normals"]
            for x, y, z in positions:
                out.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
            if uvs:
                for u, v in uvs:
                    out.write(f"vt {u:.6f} {1.0 - v:.6f}\n")
            if normals:
                for nx, ny, nz in normals:
                    out.write(f"vn {nx:.6f} {ny:.6f} {nz:.6f}\n")
            for i0, i1, i2 in g["triangles"]:
                a = v_base + i0
                b = v_base + i1
                c = v_base + i2
                if uvs and normals:
                    ta, tb, tc = vt_base + i0, vt_base + i1, vt_base + i2
                    na, nb, nc = vn_base + i0, vn_base + i1, vn_base + i2
                    out.write(f"f {a}/{ta}/{na} {b}/{tb}/{nb} {c}/{tc}/{nc}\n")
                elif uvs:
                    ta, tb, tc = vt_base + i0, vt_base + i1, vt_base + i2
                    out.write(f"f {a}/{ta} {b}/{tb} {c}/{tc}\n")
                elif normals:
                    na, nb, nc = vn_base + i0, vn_base + i1, vn_base + i2
                    out.write(f"f {a}//{na} {b}//{nb} {c}//{nc}\n")
                else:
                    out.write(f"f {a} {b} {c}\n")
            v_base += len(positions)
            if uvs:
                vt_base += len(uvs)
            if normals:
                vn_base += len(normals)
            total_v += len(positions)
            total_f += len(g["triangles"])
    return total_v, total_f


def cmd_ydr(args):
    off = parse_int(args.offset)
    with open(args.rpf, "rb") as f:
        virt, phys, _ = read_rsc(f, off, read_phys=True)
    if not virt:
        sys.exit(f"Error: no valid RSC resource at offset 0x{off:X}")

    ydd_entries = parse_ydd_entries(virt)
    drawables = []
    if ydd_entries:
        print(f"Detected pgDictionary<rmcDrawable> (.ydd) @ 0x{off:X} ({len(ydd_entries)} drawables, virt={len(virt):,}B, phys={len(phys):,}B)")
        indices = range(len(ydd_entries)) if args.all else [args.index]
        for idx in indices:
            if idx < 0 or idx >= len(ydd_entries):
                sys.exit(f"Error: --index {idx} out of range (0..{len(ydd_entries)-1})")
            h, doff = ydd_entries[idx]
            drw = parse_rmc_drawable_full(virt, phys, doff, lod_index=args.lod)
            if drw:
                drw["dict_index"] = idx
                drw["dict_hash"] = h
                drawables.append(drw)
    else:
        drw = parse_rmc_drawable_full(virt, phys, 0, lod_index=args.lod)
        if not drw:
            sys.exit(f"Error: resource at 0x{off:X} is neither .ydr nor .ydd")
        print(f"Detected rmcDrawable (.ydr) @ 0x{off:X} (virt={len(virt):,}B, phys={len(phys):,}B)")
        drawables.append(drw)

    for drw in drawables:
        all_pos = [p for g in drw["geoms"] for p in g["positions"]]
        total_tris = sum(len(g["triangles"]) for g in drw["geoms"])
        total_ml = sum(g["meshlet_count"] for g in drw["geoms"])
        total_oob = sum(g["oob_indices"] for g in drw["geoms"])
        mn, mx, err = compute_aabb_error(all_pos, drw["aabb_min"], drw["aabb_max"])
        print(
            f"  Drawable: {drw['name']}  LOD{drw['lod_index']} (avail={drw['avail_lods']})  "
            f"geoms={len(drw['geoms'])}  meshlets={total_ml}  verts={len(all_pos):,}  tris={total_tris:,}  "
            f"oob={total_oob}  aabb_err={err:.5f}m"
        )
        for g in drw["geoms"]:
            print(
                f"    geom[{g['geom_index']:2d}] shd={g['shader_index']:2d}  pos=0x{g['pos_fmt']:02X}({g['axis_mode']})  "
                f"ml={g['meshlet_count']:4d}(0x{g['meshlet_flag']:02X})  v={len(g['positions']):5d}  t={len(g['triangles']):5d}  "
                f"uv={'yes' if g['uvs'] else 'no '}  vn={'yes' if g['normals'] else 'no '}  slots={g['slots']}"
            )
        if args.out:
            if len(drawables) > 1 or os.path.isdir(args.out):
                os.makedirs(args.out, exist_ok=True)
                out_path = os.path.join(args.out, f"{safe_filename(drw['name'])}.obj")
            else:
                parent = os.path.dirname(os.path.abspath(args.out))
                if parent:
                    os.makedirs(parent, exist_ok=True)
                out_path = args.out
            tv, tf = write_drawable_obj(drw, out_path)
            print(f"    -> Exported {out_path} ({tv:,} verts, {tf:,} faces)")


# ---------------------------------------------------------------------------
# 2. phBoundComposite / phBoundBVH (.ybn)
# ---------------------------------------------------------------------------

def mat34_transform(m, p):
    """Apply RAGE Mat34V (4 column vec4s: col0, col1, col2, col3=translation) to point p."""
    x, y, z = p
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


def parse_ph_bound_bvh(virt: bytes, co: int):
    if co + 0x140 > len(virt) or virt[co + 0x10] != 0x05:
        return None
    rad = struct.unpack_from("<f", virt, co + 0x14)[0]
    bmax = struct.unpack_from("<4f", virt, co + 0x20)
    bmin = struct.unpack_from("<4f", virt, co + 0x30)
    polys_ptr = struct.unpack_from("<Q", virt, co + 0x88)[0]
    quantum = struct.unpack_from("<3f", virt, co + 0x90)
    qoff = struct.unpack_from("<3f", virt, co + 0xA0)
    cverts_ptr = struct.unpack_from("<Q", virt, co + 0xB0)[0]
    vc, pc = struct.unpack_from("<II", virt, co + 0xD0)
    mats_ptr = struct.unpack_from("<Q", virt, co + 0xF0)[0]
    poly_mat_ptr = struct.unpack_from("<Q", virt, co + 0x118)[0]
    num_mats = virt[co + 0x120]
    bvh_ptr = struct.unpack_from("<Q", virt, co + 0x130)[0]

    if not (is_virt_ptr(cverts_ptr) and is_virt_ptr(polys_ptr)):
        return None
    vo = cverts_ptr & 0x0FFFFFFF
    po = polys_ptr & 0x0FFFFFFF
    if vo + vc * 6 > len(virt) or po + pc * 16 > len(virt):
        return None

    positions = []
    for i in range(vc):
        ix, iy, iz = struct.unpack_from("<3h", virt, vo + i * 6)
        positions.append((
            ix * quantum[0] + qoff[0],
            iy * quantum[1] + qoff[1],
            iz * quantum[2] + qoff[2],
        ))

    poly_mats = None
    if is_virt_ptr(poly_mat_ptr):
        pmo = poly_mat_ptr & 0x0FFFFFFF
        if pmo + pc <= len(virt):
            poly_mats = virt[pmo : pmo + pc]

    materials = []
    if is_virt_ptr(mats_ptr) and num_mats > 0:
        mo = mats_ptr & 0x0FFFFFFF
        if mo + num_mats * 8 <= len(virt):
            materials = list(struct.unpack_from(f"<{num_mats}Q", virt, mo))

    triangles = []
    oob = 0
    for i in range(pc):
        w0, v0, v1, v2, a0, a1, a2 = struct.unpack_from("<I6H", virt, po + i * 16)
        if v0 >= vc or v1 >= vc or v2 >= vc:
            oob += 1
            continue
        mat_idx = poly_mats[i] if poly_mats else 0
        triangles.append((v0, v1, v2, mat_idx))

    bvh_nodes = 0
    if is_virt_ptr(bvh_ptr):
        bo = bvh_ptr & 0x0FFFFFFF
        if bo + 0x60 <= len(virt):
            bvh_nodes = struct.unpack_from("<I", virt, bo + 0x58)[0]

    return {
        "radius": rad,
        "aabb_min": bmin[:3],
        "aabb_max": bmax[:3],
        "margin": bmax[3],
        "quantum": quantum,
        "quantum_offset": qoff,
        "positions": positions,
        "triangles": triangles,
        "materials": materials,
        "bvh_node_count": bvh_nodes,
        "oob": oob,
    }


def parse_ybn_composite(virt: bytes):
    if len(virt) < 0xA0:
        return None
    vtable, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vtable != 0 or not is_virt_ptr(pmap) or virt[0x10] != 0x06:
        return None
    rad = struct.unpack_from("<f", virt, 0x14)[0]
    bmax = struct.unpack_from("<4f", virt, 0x20)
    bmin = struct.unpack_from("<4f", virt, 0x30)
    cb_ptr, cur_mat_ptr = struct.unpack_from("<QQ", virt, 0x70)
    n_child = struct.unpack_from("<H", virt, 0x98)[0]
    if not is_virt_ptr(cb_ptr) or n_child > 4096:
        return None

    cbo = cb_ptr & 0x0FFFFFFF
    mo = (cur_mat_ptr & 0x0FFFFFFF) if is_virt_ptr(cur_mat_ptr) else None
    children = []
    for i in range(n_child):
        if cbo + i * 8 + 8 > len(virt):
            break
        cp = struct.unpack_from("<Q", virt, cbo + i * 8)[0]
        if not is_virt_ptr(cp):
            continue
        co = cp & 0x0FFFFFFF
        bvh = parse_ph_bound_bvh(virt, co)
        if not bvh:
            continue
        # Apply child Mat34V if present and non-identity
        if mo is not None and mo + (i + 1) * 64 <= len(virt):
            m = struct.unpack_from("<16f", virt, mo + i * 64)
            is_id = (
                abs(m[0] - 1) < 1e-5 and abs(m[5] - 1) < 1e-5 and abs(m[10] - 1) < 1e-5
                and abs(m[12]) < 1e-5 and abs(m[13]) < 1e-5 and abs(m[14]) < 1e-5
            )
            if not is_id:
                bvh["positions"] = [mat34_transform(m, p) for p in bvh["positions"]]
                bvh["transformed"] = True
            else:
                bvh["transformed"] = False
        bvh["child_index"] = i
        children.append(bvh)

    return {
        "radius": rad,
        "aabb_min": bmin[:3],
        "aabb_max": bmax[:3],
        "num_children": n_child,
        "children": children,
    }


def write_ybn_obj(ybn: dict, out_path: str):
    v_base = 1
    total_v = 0
    total_f = 0
    with open(out_path, "w", encoding="ascii", newline="\n") as out:
        mn, mx = ybn["aabb_min"], ybn["aabb_max"]
        out.write(f"# RAGE 9 phBoundComposite (.ybn) children={len(ybn['children'])}\n")
        out.write(f"# Header AABB: ({mn[0]:.6f}, {mn[1]:.6f}, {mn[2]:.6f}) .. ({mx[0]:.6f}, {mx[1]:.6f}, {mx[2]:.6f})\n")
        for ch in ybn["children"]:
            ci = ch["child_index"]
            for x, y, z in ch["positions"]:
                out.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
            # Group faces by material index
            by_mat = {}
            for v0, v1, v2, mi in ch["triangles"]:
                by_mat.setdefault(mi, []).append((v0, v1, v2))
            for mi, tris in sorted(by_mat.items()):
                mat_id = ch["materials"][mi] if mi < len(ch["materials"]) else 0
                out.write(f"g child_{ci}_mat_{mi}_id_{mat_id & 0xFF:02X}\n")
                for v0, v1, v2 in tris:
                    out.write(f"f {v_base + v0} {v_base + v1} {v_base + v2}\n")
                total_f += len(tris)
            v_base += len(ch["positions"])
            total_v += len(ch["positions"])
    return total_v, total_f


def cmd_ybn(args):
    off = parse_int(args.offset)
    with open(args.rpf, "rb") as f:
        virt, _, _ = read_rsc(f, off, max_virt_chunks=16, read_phys=False)
    if not virt:
        sys.exit(f"Error: no valid RSC resource at offset 0x{off:X}")
    ybn = parse_ybn_composite(virt)
    if not ybn:
        sys.exit(f"Error: resource at 0x{off:X} is not a phBoundComposite (.ybn)")

    print(
        f"Detected phBoundComposite (.ybn) @ 0x{off:X}  virt={len(virt):,}B  "
        f"children={len(ybn['children'])}/{ybn['num_children']}  r={ybn['radius']:.2f}m"
    )
    for ch in ybn["children"]:
        mn, mx, err = compute_aabb_error(ch["positions"], ch["aabb_min"], ch["aabb_max"])
        z_min_diff = abs(mn[2] - ch["aabb_min"][2]) if mn else 0.0
        xy_zmax_err = max(
            abs(mn[0] - ch["aabb_min"][0]), abs(mn[1] - ch["aabb_min"][1]),
            abs(mx[0] - ch["aabb_max"][0]), abs(mx[1] - ch["aabb_max"][1]),
            abs(mx[2] - ch["aabb_max"][2]),
        ) if mn else -1.0
        note = " (includes -1.0m terrain thickness)" if (abs(z_min_diff - 1.01) < 0.05 and xy_zmax_err < 0.02) else ""
        print(
            f"  child[{ch['child_index']:2d}] phBoundBVH  verts={len(ch['positions']):5,}  polys={len(ch['triangles']):5,}  "
            f"mats={len(ch['materials']):2d}  bvh_nodes={ch['bvh_node_count']:5,}  oob={ch['oob']}  "
            f"aabb_err={xy_zmax_err:.5f}m{note}"
        )

    if args.out:
        parent = os.path.dirname(os.path.abspath(args.out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        tv, tf = write_ybn_obj(ybn, args.out)
        print(f"  -> Exported {args.out} ({tv:,} verts, {tf:,} faces)")


# ---------------------------------------------------------------------------
# 3. Raytracing BVH4 BLAS (core_bvh4.rpf — 0x81020006)
# ---------------------------------------------------------------------------

def predict_qexp(bmin, bmax) -> list:
    """Predicted BLAS quant_exponents[0..2] (docs/geometry_and_bounds.md section 3.3):
    143 - e where r = m * 2^e, 0.5 <= m < 1 (math.frexp; i.e. 142 - floor(log2(r))), with
    r = max(|min|, |max|) when the axis range contains 0, else the half-extent; 0x7F when r == 0."""
    out = []
    for k in range(3):
        if bmin[k] <= 0.0 <= bmax[k]:
            r = max(abs(bmin[k]), abs(bmax[k]))
        else:
            r = (bmax[k] - bmin[k]) * 0.5
        out.append(0x7F if r <= 0.0 else 143 - math.frexp(r)[1])
    return out


def parse_bvh4_resource(virt: bytes, phys: bytes):
    if len(virt) < 0xD0:
        return None
    vtable, pmap, blas_count, desc_ptr, phys_ptr, _, _, obb_ptr, asset_hash = struct.unpack_from("<9Q", virt, 0x00)
    if vtable != 0 or not is_virt_ptr(pmap) or not is_virt_ptr(desc_ptr) or not is_phys_ptr(phys_ptr):
        return None
    if not (1 <= blas_count <= 64) or not is_virt_ptr(obb_ptr):
        return None
    desc_off = desc_ptr & 0x0FFFFFFF
    obb_off = obb_ptr & 0x0FFFFFFF
    if desc_off + blas_count * 8 > len(virt) or obb_off + blas_count * 48 > len(virt):
        return None

    blases = []
    phys_cur = 0
    for bi in range(blas_count):
        psz, bflags = struct.unpack_from("<II", virt, desc_off + bi * 8)
        obb_rows = [struct.unpack_from("<3f", virt, obb_off + bi * 48 + r * 16) for r in range(3)]
        if phys_cur + 0x140 > len(phys):
            break
        data_end, payload_sz = struct.unpack_from("<QQ", phys, phys_cur + 0x20)
        magic, slot_cnt, ghash, tri_nodes = struct.unpack_from("<4I", phys, phys_cur + 0x100)
        bmin = struct.unpack_from("<3f", phys, phys_cur + 0x110)
        bmax = struct.unpack_from("<3f", phys, phys_cur + 0x11C)
        leaf_off, _, prim_span, node_off, rel_off = struct.unpack_from("<IIIIi", phys, phys_cur + 0x128)
        qexp = list(phys[phys_cur + 0x13C : phys_cur + 0x140])

        # Parse 2048-node (0x20000 B) triangle-pair metadata stripes
        stripe_base = phys_cur + 0x100 + node_off
        rem = tri_nodes
        stripe_idx = 0
        active_tris = 0
        geom_ids = set()
        vertex_slot_nonzero = 0
        while rem > 0:
            cnt = min(rem, 2048)
            off = stripe_base + stripe_idx * 0x20000
            p_geom = off
            p_flags = p_geom + cnt * 3
            p_prim0 = p_flags + cnt
            p_prim1 = p_prim0 + cnt * 3
            p_tid = p_prim1 + cnt * 3
            if p_tid + cnt > len(phys):
                break
            for i in range(cnt):
                g = phys[p_geom + i * 3] | (phys[p_geom + i * 3 + 1] << 8) | (phys[p_geom + i * 3 + 2] << 16)
                geom_ids.add(g)
                pr0 = phys[p_prim0 + i * 3] | (phys[p_prim0 + i * 3 + 1] << 8) | (phys[p_prim0 + i * 3 + 2] << 16)
                pr1 = phys[p_prim1 + i * 3] | (phys[p_prim1 + i * 3 + 1] << 8) | (phys[p_prim1 + i * 3 + 2] << 16)
                if pr0 != 0xFFFFFF:
                    active_tris += 1
                if pr1 != 0xFFFFFF:
                    active_tris += 1
            # Verify vertex payload tail of stripe is zeroed on disk
            stripe_end = min(phys_cur + 0x100 + leaf_off, off + 0x20000)
            if p_tid + cnt + 16 < stripe_end:
                tail = phys[p_tid + cnt + 16 : stripe_end]
                vertex_slot_nonzero += len(tail) - tail.count(0)
            rem -= cnt
            stripe_idx += 1

        qexp_pred = predict_qexp(bmin, bmax)

        num_levels = struct.unpack_from("<I", phys, phys_cur + data_end - 4)[0] if (phys_cur + data_end <= len(phys)) else 0

        blases.append({
            "index": bi,
            "phys_size": psz,
            "flags": bflags,
            "obb_rows": obb_rows,
            "magic": magic,
            "slot_count": slot_cnt,
            "geom_hash": ghash,
            "tri_nodes": tri_nodes,
            "active_tris": active_tris,
            "geom_count": len(geom_ids),
            "aabb_min": bmin,
            "aabb_max": bmax,
            "leaf_off": leaf_off,
            "prim_span": prim_span,
            "node_off": node_off,
            "rel_off": rel_off,
            "qexp": qexp,
            "qexp_pred": qexp_pred,
            "num_levels": num_levels,
            "stripes": stripe_idx,
            "vertex_slot_nonzero": vertex_slot_nonzero,
        })
        phys_cur += psz

    return {"asset_hash": asset_hash, "blas_count": blas_count, "blases": blases}


def write_bvh4_bounds_obj(res: dict, out_path: str):
    """Export the BLAS AABB / OBB bounding volume(s) as a verified triangulated box .obj."""
    box_tris = [
        (0, 2, 1), (1, 2, 3),  # -Z
        (4, 5, 6), (5, 7, 6),  # +Z
        (0, 1, 4), (1, 5, 4),  # -Y
        (2, 6, 3), (3, 6, 7),  # +Y
        (0, 4, 2), (2, 4, 6),  # -X
        (1, 3, 5), (3, 7, 5),  # +X
    ]
    v_base = 1
    total_v = 0
    total_f = 0
    with open(out_path, "w", encoding="ascii", newline="\n") as out:
        out.write(f"# RAGE 9 rtBvh4Resource asset_hash=0x{res['asset_hash']:016X} (pre-baked topology; AABB bounding volume)\n")
        for b in res["blases"]:
            mn, mx = b["aabb_min"], b["aabb_max"]
            out.write(f"g blas_{b['index']}_tris_{b['active_tris']}_nodes_{b['tri_nodes']}\n")
            corners = [
                (mn[0], mn[1], mn[2]), (mx[0], mn[1], mn[2]),
                (mn[0], mx[1], mn[2]), (mx[0], mx[1], mn[2]),
                (mn[0], mn[1], mx[2]), (mx[0], mn[1], mx[2]),
                (mn[0], mx[1], mx[2]), (mx[0], mx[1], mx[2]),
            ]
            for x, y, z in corners:
                out.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
            for a, c, d in box_tris:
                out.write(f"f {v_base + a} {v_base + c} {v_base + d}\n")
            v_base += 8
            total_v += 8
            total_f += len(box_tris)
    return total_v, total_f


def cmd_bvh4(args):
    off = parse_int(args.offset)
    with open(args.rpf, "rb") as f:
        virt, phys, _ = read_rsc(f, off, max_virt_chunks=4, max_phys_chunks=32, read_phys=True)
    if not virt or not phys:
        sys.exit(f"Error: no valid BVH4 RSC resource at offset 0x{off:X}")
    res = parse_bvh4_resource(virt, phys)
    if not res:
        sys.exit(f"Error: resource at 0x{off:X} is not a rage::rtBvh4Resource")

    print(
        f"Detected rage::rtBvh4Resource @ 0x{off:X}  hash=0x{res['asset_hash']:016X}  "
        f"blases={res['blas_count']}  virt={len(virt)}B  phys={len(phys):,}B"
    )
    for b in res["blases"]:
        mn, mx = b["aabb_min"], b["aabb_max"]
        print(
            f"  BLAS[{b['index']}]: magic=0x{b['magic']:08X}  tri_nodes={b['tri_nodes']:,}  "
            f"active_tris={b['active_tris']:,}  geoms={b['geom_count']}  stripes={b['stripes']}  "
            f"levels={b['num_levels']}  prim_span=0x{b['prim_span']:X}"
        )
        print(
            f"    AABB=({mn[0]:.4f}, {mn[1]:.4f}, {mn[2]:.4f}) .. ({mx[0]:.4f}, {mx[1]:.4f}, {mx[2]:.4f})"
        )
        print(
            f"    qexp={b['qexp']} (pred={b['qexp_pred']})  "
            f"vertex_slot_nonzero={b['vertex_slot_nonzero']}B (0 = pre-baked topology, GPU-populated from .ydr)"
        )
    if args.out:
        parent = os.path.dirname(os.path.abspath(args.out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        tv, tf = write_bvh4_bounds_obj(res, args.out)
        print(f"  -> Exported BLAS AABB bounds to {args.out} ({tv} verts, {tf} faces)")


# ---------------------------------------------------------------------------
# 4. VERIFY: raw field dumps + layout checks behind docs/geometry_and_bounds.md
# ---------------------------------------------------------------------------

def fmt_stride(fmt: int) -> int:
    """Stream stride from a 7-bit SoA format code: (fmt >> 5) * 4 (0x2x=4, 0x42=8, 0x63=12 B)."""
    return (fmt >> 5) * 4


def _u24(buf, off: int) -> int:
    return buf[off] | (buf[off + 1] << 8) | (buf[off + 2] << 16)


def _nonzero(buf, a: int, b: int) -> int:
    if b <= a:
        return 0
    seg = buf[a:b]
    return len(seg) - seg.count(0)


def _ok(cond) -> str:
    return "OK" if cond else "MISMATCH"


def ydr_geometry_fields(virt: bytes, phys: bytes, geom_off: int, n_verts: int):
    """Raw grmGeometry / vertex-buffer / meshlet-buffer fields plus derived layout checks."""
    r = {"geom_off": geom_off}
    r["vb_self_ptr"] = struct.unpack_from("<Q", virt, geom_off + 0x08)[0]
    r["ml_info_ptr"] = struct.unpack_from("<Q", virt, geom_off + 0x40)[0]
    vbo = vb_buffer_offset(virt, geom_off)
    r["vb_off"] = vbo
    r["vb_elem"], r["vb_bpe"], r["vb_align"] = struct.unpack_from("<IHH", virt, vbo + 0x08)
    r["vb_flags"] = struct.unpack_from("<I", virt, vbo + 0x10)[0]
    r["vb_phys_ptr"] = struct.unpack_from("<Q", virt, vbo + 0x18)[0]
    vb = r["vb_phys_ptr"] & 0x0FFFFFFF
    descs = struct.unpack_from("<22I", phys, vb)
    streams = sorted((d >> 7, d & 0x7F, si) for si, d in enumerate(descs) if d)
    r["streams"] = [(si, off, f) for off, f, si in streams]
    # Contiguity: each stream starts where the previous one ends (verts * stride), no padding.
    gaps = []
    for (o0, f0, _), (o1, _, _) in zip(streams, streams[1:]):
        gaps.append(o1 - (o0 + n_verts * fmt_stride(f0)))
    r["stream_gaps"] = gaps
    r["first_stream_off"] = streams[0][0] if streams else -1
    last_off, last_fmt, _ = streams[-1]
    r["vb_end_calc"] = last_off + n_verts * fmt_stride(last_fmt)
    r["vb_bytes"] = r["vb_elem"] * r["vb_bpe"]
    pos_fmt = descs[0] & 0x7F
    r["pos_fmt"] = pos_fmt
    if pos_fmt == 0x42:
        r["q_origin"] = struct.unpack_from("<3f", phys, vb + 0x60)
        r["q_axis"] = struct.unpack_from("<I", phys, vb + 0x6C)[0]
        r["q_scale"] = struct.unpack_from("<3f", phys, vb + 0x70)
        r["q_const"] = struct.unpack_from("<f", phys, vb + 0x7C)[0]
    # Meshlet-info struct and index grcBuffer
    mio = r["ml_info_ptr"] & 0x0FFFFFFF
    ib_buf_ptr, r["mi_meshlets"], r["mi_prims"] = struct.unpack_from("<QHH", virt, mio)
    ibo = ib_buf_ptr & 0x0FFFFFFF
    r["ib_elem"], r["ib_bpe"] = struct.unpack_from("<IH", virt, ibo + 0x08)
    r["ib_phys_ptr"] = struct.unpack_from("<Q", virt, ibo + 0x18)[0]
    ib = r["ib_phys_ptr"] & 0x0FFFFFFF
    r["ib_off"] = ib
    r["ib_hdr0"], r["ib_prims"], r["ib_vidx"] = struct.unpack_from("<III", phys, ib)
    m_cnt = r["ib_hdr0"] & 0xFFFFFF
    stride = 2 if (r["ib_hdr0"] >> 24) == 0x80 else 4
    r["ib_bytes"] = r["ib_elem"] * r["ib_bpe"]
    r["ib_bytes_calc"] = 0x0C + 16 * m_cnt + 4 * r["ib_prims"] + stride * r["ib_vidx"]
    # Per-meshlet local vertex/prim counts and max local index (7-bit => <= 128 verts per meshlet)
    descs_m = [struct.unpack_from("<HH", phys, ib + 0x0C + m * 16 + 4) for m in range(m_cnt)]
    vo = [d[0] for d in descs_m] + [r["ib_vidx"]]
    po = [d[1] for d in descs_m] + [r["ib_prims"]]
    r["ml_max_verts"] = max((vo[m + 1] - vo[m] for m in range(m_cnt)), default=0)
    r["ml_max_prims"] = max((po[m + 1] - po[m] for m in range(m_cnt)), default=0)
    prim_off = ib + 0x0C + 16 * m_cnt
    max_l = 0
    bad_local = 0
    top_bits = 0
    for m in range(m_cnt):
        nv = vo[m + 1] - vo[m]
        for ti in range(po[m], po[m + 1]):
            p = struct.unpack_from("<I", phys, prim_off + ti * 4)[0]
            ls = (p & 0x7F, (p >> 7) & 0x7F, (p >> 14) & 0x7F)
            max_l = max(max_l, *ls)
            if max(ls) >= nv:
                bad_local += 1
            if p >> 21:
                top_bits += 1
    r["ml_max_local"] = max_l
    r["ml_local_ge_count"] = bad_local
    r["prims_high_bits_set"] = top_bits
    return r


def _geom_aabb(virt: bytes, model_off: int, g_cnt: int, gi: int):
    aabbs_ptr = struct.unpack_from("<Q", virt, model_off + 0x18)[0]
    if not is_virt_ptr(aabbs_ptr):
        return None
    ao = (aabbs_ptr & 0x0FFFFFFF) + (0 if g_cnt == 1 else (1 + gi)) * 32
    if ao + 32 > len(virt):
        return None
    return struct.unpack_from("<3f", virt, ao), struct.unpack_from("<3f", virt, ao + 16)


def verify_drawable(virt: bytes, phys: bytes, base_off: int, verbose: bool = True):
    """Re-walk an rmcDrawable at `base_off` and return (summary dict, list of text lines)."""
    lines = []
    drw = parse_rmc_drawable_full(virt, phys, base_off, lod_index=0)
    if not drw:
        return None, lines
    bucket = struct.unpack_from("<I", virt, base_off + 0x80)[0]
    skel = struct.unpack_from("<Q", virt, base_off + 0x18)[0]
    lines.append(
        f"  rmcDrawable @virt+0x{base_off:X} '{drw['name']}'  sphere=({', '.join(f'{x:.3f}' for x in drw['sphere'])})  "
        f"lod_dists={[round(x, 3) for x in drw['lod_dists']]}  lod_bucket_mask=0x{bucket:08X}  avail_lods={drw['avail_lods']}"
    )
    lo = struct.unpack_from("<Q", virt, base_off + 0x50 + 8 * drw["lod_index"])[0] & 0x0FFFFFFF
    d_err = compute_aabb_error((p for g in drw["geoms"] for p in g["positions"]), drw["aabb_min"], drw["aabb_max"])[2]
    m_ptr, m_cnt, _ = struct.unpack_from("<QHH", virt, lo)
    s = {"geoms": 0, "self_ptr_ok": 0, "vb_bytes_ok": 0, "first_stream_ok": 0, "gaps_zero": 0,
         "ib_bytes_ok": 0, "mi_ok": 0, "q_const_4": 0, "q42": 0, "ml_le_128": 0, "local_ok": 0,
         "geom_aabb_err": 0.0, "geom_aabb_n": 0, "pos_fmts": {}, "stream_fmts": {}, "ml_flags": {},
         "axes": {}, "geom_stride_a0": 0, "geom_pairs": 0, "own_frame_n": 0, "own_frame_ok": 0,
         "own_frame_err": 0.0, "shared_frame_n": 0, "shared_frame_ok": 0, "shared_frame_err": 0.0,
         "drawable_aabb_err": d_err, "vb_moved_page_start": 0, "geoms_undecodable": 0,
         "own_frame_scale_ok": 0, "drawable_aabb_ok": int(d_err < 0.001), "skeleton_ptr_zero": int(skel == 0),
         "lod_dists_all_9998": int(all(x == 9998.0 for x in drw["lod_dists"])), "lod_bucket_masks": {bucket: 1},
         "vb_bpe_align_flags": {}, "ib_bpe": {}, "model_aabb0_ok": 0, "models": 0}
    decoded = {(g["model_index"], g["geom_index"]): g for g in drw["geoms"]}
    for mi in range(m_cnt):
        mo = struct.unpack_from("<Q", virt, (m_ptr & 0x0FFFFFFF) + mi * 8)[0] & 0x0FFFFFFF
        g_ptr, g_cnt, _ = struct.unpack_from("<QHH", virt, mo + 0x08)
        gptrs = [struct.unpack_from("<Q", virt, (g_ptr & 0x0FFFFFFF) + gi * 8)[0] & 0x0FFFFFFF for gi in range(g_cnt)]
        for a, b in zip(gptrs, gptrs[1:]):
            s["geom_pairs"] += 1
            s["geom_stride_a0"] += (b - a) == 0xA0
        lines.append(f"   grmModel[{mi}] @virt+0x{mo:X}  geoms={g_cnt}  geom_ptr_deltas={[hex(b - a) for a, b in zip(gptrs, gptrs[1:])]}")
        s["models"] += 1
        mg = [p for (m_, _), g in decoded.items() if m_ == mi for p in g["positions"]]
        a0 = _geom_aabb(virt, mo, 1, 0)
        if a0 and mg:
            s["model_aabb0_ok"] += compute_aabb_error(mg, a0[0], a0[1])[2] < 0.001
        for gi, go in enumerate(gptrs):
            g = decoded.get((mi, gi))
            if g is None:
                s["geoms_undecodable"] += 1
                lines.append(f"    geom[{gi}] @virt+0x{go:X}: not decodable")
                continue
            nv = len(g["positions"])
            r = ydr_geometry_fields(virt, phys, go, nv)
            s["geoms"] += 1
            s["pos_fmts"][r["pos_fmt"]] = s["pos_fmts"].get(r["pos_fmt"], 0) + 1
            for si, _, f in r["streams"]:
                s["stream_fmts"][(si, f)] = s["stream_fmts"].get((si, f), 0) + 1
            k_vb = f"{r['vb_bpe']}/{r['vb_align']}/0x{r['vb_flags']:X}"
            s["vb_bpe_align_flags"][k_vb] = s["vb_bpe_align_flags"].get(k_vb, 0) + 1
            s["ib_bpe"][r["ib_bpe"]] = s["ib_bpe"].get(r["ib_bpe"], 0) + 1
            flag = r["ib_hdr0"] >> 24
            s["ml_flags"][flag] = s["ml_flags"].get(flag, 0) + 1
            self_ok = (r["vb_self_ptr"] & 0x0FFFFFFF) == go + 0x50 and is_virt_ptr(r["vb_self_ptr"])
            if not self_ok:  # out-of-line buffer: must start a virtual page (multiple of 0x10000)
                s["vb_moved_page_start"] += r["vb_off"] % 0x10000 == 0
            first_exp = 0x80 if r["pos_fmt"] == 0x42 else 0x60
            vb_ok = r["vb_bytes"] == r["vb_end_calc"]
            ib_ok = r["ib_bytes"] == align16(r["ib_bytes_calc"])
            mi_ok = r["mi_meshlets"] == (r["ib_hdr0"] & 0xFFFFFF) and r["mi_prims"] == r["ib_prims"]
            s["self_ptr_ok"] += self_ok
            s["vb_bytes_ok"] += vb_ok
            s["first_stream_ok"] += r["first_stream_off"] == first_exp
            s["gaps_zero"] += all(x == 0 for x in r["stream_gaps"])
            s["ib_bytes_ok"] += ib_ok
            s["mi_ok"] += mi_ok
            s["ml_le_128"] += r["ml_max_verts"] <= 128
            s["local_ok"] += r["ml_local_ge_count"] == 0
            qtxt = ""
            if r["pos_fmt"] == 0x42:
                s["q42"] += 1
                s["q_const_4"] += r["q_const"] == 4.0
                s["axes"][r["q_axis"]] = s["axes"].get(r["q_axis"], 0) + 1
                qtxt = (f"  q_origin=({', '.join(f'{x:.4f}' for x in r['q_origin'])}) axis={r['q_axis']} "
                        f"q_scale=({', '.join(f'{x:.3e}' for x in r['q_scale'])}) +0x7C={r['q_const']}")
            gerr_txt = ""
            ab = _geom_aabb(virt, mo, g_cnt, gi)
            if ab:
                _, _, gerr = compute_aabb_error(g["positions"], ab[0], ab[1])
                s["geom_aabb_err"] = max(s["geom_aabb_err"], gerr)
                s["geom_aabb_n"] += 1
                gerr_txt = f"  geom_aabb_err={gerr:.5f}m"
                if r["pos_fmt"] == 0x42:
                    # Quantization frame: origin (u, v, w) mapped to (x, y, z) like the positions
                    u, v, w = r["q_origin"]
                    o = {0: (w, v, u), 1: (v, w, u)}.get(r["q_axis"], (u, v, w))
                    own = all(abs(o[k] - ab[0][k]) < 1e-3 for k in range(3))
                    if own:  # frame max = origin + scale * (2^24 - 1) (24-bit axes) / * 65535 (16-bit axis)
                        su, sv, sw = r["q_scale"]
                        top = (u + su * 0xFFFFFF, v + sv * 0xFFFFFF, w + sw * 0xFFFF)
                        t = {0: (top[2], top[1], top[0]), 1: (top[1], top[2], top[0])}.get(r["q_axis"], top)
                        s["own_frame_scale_ok"] += all(abs(t[k] - ab[1][k]) < 1e-3 for k in range(3))
                    key = "own_frame" if own else "shared_frame"
                    s[key + "_n"] += 1
                    s[key + "_ok"] += gerr < 0.001
                    s[key + "_err"] = max(s[key + "_err"], gerr)
                    gerr_txt += f" frame={'own' if own else 'shared'}"
            if verbose:
                lines.append(
                    f"    geom[{gi}] @virt+0x{go:X}: +0x08 vb_self_ptr=0x{r['vb_self_ptr']:08X} ({'inline this+0x50' if self_ok else 'out-of-line'})  "
                    f"+0x40 meshlet_info_ptr=0x{r['ml_info_ptr']:08X} {{meshlets={r['mi_meshlets']}, prims={r['mi_prims']}}} ({_ok(mi_ok)})"
                )
                lines.append(
                    f"      VB grcBuffer @virt+0x{r['vb_off']:X}: +0x08 elem=0x{r['vb_elem']:X} ({r['vb_elem']:,}) +0x0C bpe={r['vb_bpe']} "
                    f"+0x0E align={r['vb_align']} +0x10 flags=0x{r['vb_flags']:08X} +0x18 phys=0x{r['vb_phys_ptr']:08X}  vb_bytes={r['vb_bytes']:,} "
                    f"calc_end={r['vb_end_calc']:,} ({_ok(vb_ok)})  verts={nv}"
                )
                lines.append(
                    "      streams(slot@rel_off:fmt)=" + " ".join(f"{si}@0x{o:X}:0x{f:02X}" for si, o, f in r["streams"])
                    + f"  gaps={r['stream_gaps']}{qtxt}{gerr_txt}"
                )
                lines.append(
                    f"      IB: phys+0x{r['ib_off']:X} elem={r['ib_elem']} bpe={r['ib_bpe']} ib_bytes=0x{r['ib_bytes']:X} "
                    f"calc=0x{r['ib_bytes_calc']:X} ({_ok(ib_ok)} align16)  header0=0x{r['ib_hdr0']:08X} "
                    f"total_prims={r['ib_prims']} total_vert_indices={r['ib_vidx']}  max_meshlet_verts={r['ml_max_verts']} "
                    f"max_meshlet_prims={r['ml_max_prims']} max_local_idx={r['ml_max_local']} local_oob={r['ml_local_ge_count']} "
                    f"prims_bits21_31_set={r['prims_high_bits_set']}"
                )
    return s, lines


def verify_ybn(virt: bytes, verbose: bool = True):
    """Raw phBoundComposite / phBoundBVH fields plus polygon / BVH consistency checks."""
    lines = []
    ybn = parse_ybn_composite(virt)
    if not ybn:
        return None, lines
    bmax = struct.unpack_from("<4f", virt, 0x20)
    bmin = struct.unpack_from("<4f", virt, 0x30)
    n_child, max_child = struct.unpack_from("<HH", virt, 0x98)
    lines.append(
        f"  phBoundComposite: +0x10 type=0x{virt[0x10]:02X} +0x14 radius={ybn['radius']:.4f} "
        f"+0x20 box_max=({', '.join(f'{x:.4f}' for x in bmax)}) +0x30 box_min=({', '.join(f'{x:.4f}' for x in bmin)}) "
        f"+0x98 num_children={n_child} max_children={max_child}"
    )
    s = {"children": 0, "verts": 0, "polys": 0, "oob": 0, "vc_dup_ok": 0, "adj_oob": 0, "boundary_edges": 0,
         "mat_idx_oob": 0, "leaf_sum_ok": 0, "zext_1": 0, "transformed": 0, "w0_high": {}, "node_cap_eq": 0,
         "children_declared": n_child, "leaves_half_nodes": 0, "leaf_ranges_tile": 0}
    for i in range(n_child):
        cp = struct.unpack_from("<Q", virt, (struct.unpack_from("<Q", virt, 0x70)[0] & 0x0FFFFFFF) + i * 8)[0]
        co = cp & 0x0FFFFFFF
        if not is_virt_ptr(cp) or co + 0x140 > len(virt) or virt[co + 0x10] != 0x05:
            lines.append(f"   child[{i}]: not a phBoundBVH")
            continue
        ch = parse_ph_bound_bvh(virt, co)
        if not ch:
            continue
        s["children"] += 1
        vc84 = struct.unpack_from("<I", virt, co + 0x84)[0]
        vc, pc = struct.unpack_from("<II", virt, co + 0xD0)
        polys_ptr = struct.unpack_from("<Q", virt, co + 0x88)[0]
        cverts_ptr = struct.unpack_from("<Q", virt, co + 0xB0)[0]
        mats_ptr = struct.unpack_from("<Q", virt, co + 0xF0)[0]
        pmat_ptr = struct.unpack_from("<Q", virt, co + 0x118)[0]
        num_mats = virt[co + 0x120]
        bvh_ptr = struct.unpack_from("<Q", virt, co + 0x130)[0]
        cmax = struct.unpack_from("<4f", virt, co + 0x20)
        cmin = struct.unpack_from("<4f", virt, co + 0x30)
        s["verts"] += vc
        s["polys"] += pc
        s["oob"] += ch["oob"]
        s["vc_dup_ok"] += vc84 == vc
        # Adjacency / material indices over all polygons
        po = polys_ptr & 0x0FFFFFFF
        adj_oob = boundary = 0
        for k in range(pc):
            w0, _, _, _, a0, a1, a2 = struct.unpack_from("<I6H", virt, po + k * 16)
            hb = w0 >> 24
            s["w0_high"][hb] = s["w0_high"].get(hb, 0) + 1
            for a in (a0, a1, a2):
                if a == 0xFFFF:
                    boundary += 1
                elif a >= pc:
                    adj_oob += 1
        s["adj_oob"] += adj_oob
        s["boundary_edges"] += boundary
        mat_oob = 0
        if is_virt_ptr(pmat_ptr):
            pmo = pmat_ptr & 0x0FFFFFFF
            mat_oob = sum(1 for b in virt[pmo:pmo + pc] if b >= num_mats)
        s["mat_idx_oob"] += mat_oob
        # phOptimizedBvh nodes: sum of leaf poly counts vs poly_count
        node_cnt = node_cap = leaves = leaf_polys = nodes_ptr = 0
        if is_virt_ptr(bvh_ptr):
            bo = bvh_ptr & 0x0FFFFFFF
            nodes_ptr = struct.unpack_from("<Q", virt, bo + 0x50)[0]
            node_cnt, node_cap = struct.unpack_from("<II", virt, bo + 0x58)
            if is_virt_ptr(nodes_ptr):
                no = nodes_ptr & 0x0FFFFFFF
                ranges = []
                for n in range(min(node_cnt, (len(virt) - no) // 16)):
                    pcnt = virt[no + n * 16 + 0x0E]
                    if pcnt:
                        leaves += 1
                        leaf_polys += pcnt
                        ranges.append((struct.unpack_from("<H", virt, no + n * 16 + 0x0C)[0], pcnt))
                ranges.sort()
                pos = 0
                for st, c in ranges:
                    if st != pos:
                        break
                    pos += c
                s["leaf_ranges_tile"] += pos == pc
        s["leaf_sum_ok"] += leaf_polys == pc
        s["leaves_half_nodes"] += leaves == (node_cnt + 1) // 2
        s["node_cap_eq"] += node_cnt == node_cap
        mn, mx, _ = compute_aabb_error(ch["positions"], ch["aabb_min"], ch["aabb_max"])
        zdiff = (mn[2] - ch["aabb_min"][2]) if mn else 0.0
        s["zext_1"] += abs(zdiff - 1.0) < 0.05
        s["transformed"] += bool(ch.get("transformed"))
        if verbose:
            q = ch["quantum"]
            qo = ch["quantum_offset"]
            lines.append(
                f"   child[{i}] @virt+0x{co:X}: +0x10 type=0x05 +0x14 radius={ch['radius']:.4f} "
                f"+0x20 box_max=({', '.join(f'{x:.4f}' for x in cmax)}) +0x30 box_min=({', '.join(f'{x:.4f}' for x in cmin)})"
            )
            lines.append(
                f"      +0x84 vertex_count={vc84} ({_ok(vc84 == vc)} +0xD0)  +0x88 polys_ptr=0x{polys_ptr:08X}  "
                f"+0x90 quantum=({q[0]:.7f}, {q[1]:.7f}, {q[2]:.7f})  +0xA0 quantum_offset=({qo[0]:.4f}, {qo[1]:.4f}, {qo[2]:.4f})"
            )
            lines.append(
                f"      +0xB0 cverts_ptr=0x{cverts_ptr:08X}  +0xD0 vertex_count={vc} poly_count={pc}  "
                f"+0xF0 materials_ptr=0x{mats_ptr:08X}  +0x118 poly_mat_ptr=0x{pmat_ptr:08X}  +0x120 num_materials={num_mats}  "
                f"+0x130 bvh_ptr=0x{bvh_ptr:08X}"
            )
            lines.append(
                f"      bvh: node_count={node_cnt} node_cap={node_cap} leaves={leaves} leaf_poly_sum={leaf_polys} "
                f"({_ok(leaf_polys == pc)} poly_count)  polys: oob_vert={ch['oob']} adj_boundary(0xFFFF)={boundary} "
                f"adj_oob={adj_oob} mat_idx_oob={mat_oob}  decoded_zmin-box_min.z={zdiff:.4f}m  "
                f"transformed={bool(ch.get('transformed'))}"
            )
    if not s["children"]:  # same rule as `scan --kind ybn`: needs >= 1 decodable phBoundBVH child
        return None, lines
    return s, lines


def verify_bvh4(virt: bytes, phys: bytes, verbose: bool = True):
    """Re-check every rtBvh4Resource layout claim on each BLAS of a resource."""
    lines = []
    res = parse_bvh4_resource(virt, phys)
    if not res:
        return None, lines
    s = {"blases": 0, "magic_ok": 0, "payload_ok": 0, "prim_span_ok": 0, "stripe_region_ok": 0,
         "box16_zero": 0, "tail_zero": 0, "tail16_zero": 0, "qexp_axes": 0, "qexp_axes_ok": 0,
         "qexp_blas_ok": 0, "levels_ok": 0, "tri_nodes": 0, "prim0_unused": 0, "prim1_unused": 0,
         "flag80_iff_pair": 0, "prim_span_m12": 0, "prim_span_lvl_rule": 0}
    cur = 0
    for b in res["blases"]:
        s["blases"] += 1
        data_end, payload = struct.unpack_from("<QQ", phys, cur + 0x20)
        f12c = struct.unpack_from("<I", phys, cur + 0x12C)[0]
        payload_ok = payload == data_end - 0x100
        span_ok = b["prim_span"] == 8 * b["slot_count"] - 4
        n_stripes = -(-b["tri_nodes"] // 2048)
        last_cnt = b["tri_nodes"] - (n_stripes - 1) * 2048
        # Full 0x20000-B stripes, then the last stripe trimmed to its node count rounded up to even x 64 B
        region_calc = (n_stripes - 1) * 0x20000 + ((last_cnt + 1) & ~1) * 64
        region_ok = (b["leaf_off"] - b["node_off"]) == region_calc
        box16_nz = _nonzero(phys, cur + 0x140, cur + 0x100 + b["node_off"])
        tail_nz = tail16_nz = 0
        flags = {}
        p0_unused = single = flag_pair_match = 0
        rem = b["tri_nodes"]
        for si in range(n_stripes):
            cnt = min(rem, 2048)
            st = cur + 0x100 + b["node_off"] + si * 0x20000
            meta_end = st + cnt * 11
            end = min(cur + 0x100 + b["leaf_off"], st + 0x20000)
            tail16_nz += _nonzero(phys, meta_end, min(end, meta_end + 16))
            tail_nz += _nonzero(phys, meta_end + 16, end)
            for i in range(cnt):
                fl = phys[st + cnt * 3 + i]
                p0 = _u24(phys, st + cnt * 4 + i * 3)
                p1 = _u24(phys, st + cnt * 7 + i * 3)
                flags[fl] = flags.get(fl, 0) + 1
                p0_unused += p0 == 0xFFFFFF
                single += p1 == 0xFFFFFF
                flag_pair_match += bool(fl & 0x80) == (p1 != 0xFFFFFF)
            rem -= cnt
        # Level table at +0x100+leaf_off .. data_end: last u32 = num_levels
        lt = cur + 0x100 + b["leaf_off"]
        lt_end = cur + data_end
        n_lv = struct.unpack_from("<I", phys, lt_end - 4)[0] if lt_end <= len(phys) else -1
        levels_ok = n_lv == b["num_levels"]
        axes_ok = sum(b["qexp"][k] == b["qexp_pred"][k] for k in range(3))
        s["magic_ok"] += b["magic"] == 0x81020006
        s["payload_ok"] += payload_ok
        s["prim_span_ok"] += span_ok
        s["stripe_region_ok"] += region_ok
        s["box16_zero"] += box16_nz == 0
        s["tail_zero"] += tail_nz == 0
        s["tail16_zero"] += tail16_nz == 0
        s["qexp_axes"] += 3
        s["qexp_axes_ok"] += axes_ok
        s["qexp_blas_ok"] += axes_ok == 3
        s["levels_ok"] += levels_ok
        s["tri_nodes"] += b["tri_nodes"]
        s["prim0_unused"] += p0_unused
        s["prim1_unused"] += single
        s["flag80_iff_pair"] += flag_pair_match
        s["prim_span_m12"] += b["prim_span"] == 8 * b["slot_count"] - 12
        s["prim_span_lvl_rule"] += b["prim_span"] == 8 * b["slot_count"] - 4 - 8 * (b["num_levels"] // 8)
        _merge(s, {"node_flags": flags})
        if verbose:
            lines.append(
                f"  BLAS[{b['index']}] @phys+0x{cur:X}: +0x20 data_end=0x{data_end:X} +0x28 payload_size=0x{payload:X} "
                f"({_ok(payload_ok)} data_end-0x100)  +0x100 magic=0x{b['magic']:08X} +0x104 slot_count={b['slot_count']} "
                f"+0x108 geom_hash=0x{b['geom_hash']:08X} +0x10C tri_node_count={b['tri_nodes']}"
            )
            lines.append(
                f"      +0x128 leaf_off=0x{b['leaf_off']:X} +0x12C=0x{f12c:X} +0x130 prim_span=0x{b['prim_span']:X} "
                f"({_ok(span_ok)} 8*slot_count-4) +0x134 node_off=0x{b['node_off']:X} +0x138 rel_off={b['rel_off']}  "
                f"stripes={n_stripes} leaf_off-node_off=0x{b['leaf_off'] - b['node_off']:X} "
                f"({_ok(region_ok)} (stripes-1)*0x20000+even(last_cnt)*64)"
            )
            lines.append(
                f"      box16_region_nonzero={box16_nz}B  stripe_meta+0..16_nonzero={tail16_nz}B  "
                f"stripe_tail_nonzero={tail_nz}B  level_table={lt_end - lt}B num_levels={n_lv} ({_ok(levels_ok)})  "
                f"qexp={b['qexp']} pred={b['qexp_pred']} axes_ok={axes_ok}/3"
            )
            lines.append(
                f"      node flags={{{', '.join(f'0x{k:02X}:{v}' for k, v in sorted(flags.items()))}}}  "
                f"prim0=0xFFFFFF:{p0_unused}  prim1=0xFFFFFF:{single}  (flag&0x80)<=>(prim1 used): "
                f"{flag_pair_match}/{b['tri_nodes']}  active_tris={b['active_tris']} geoms={b['geom_count']}"
            )
        cur += b["phys_size"]
    return s, lines


def _rsc_comp_len(f, start: int) -> int:
    """Total compressed bytes of the consecutive zlib streams beginning at `start`."""
    cur = start
    while True:
        part, comp_len = _decompress_one_stream(f, cur, init_read=2 * 1024 * 1024, max_read=32 * 1024 * 1024)
        if part is None:
            return cur - start
        cur = align16(cur + comp_len)


def _pagemap_check(f, off: int, virt: bytes) -> dict:
    """pagemap_ok = 1 if page-map counts (+0x08 virt pages, +0x09 phys pages) match the zlib streams at `off`
    (virt pages decompress to exactly len(virt) bytes, phys pages are the remaining streams), else 0."""
    pm = struct.unpack_from("<Q", virt, 8)[0] & 0x0FFFFFFF
    if pm + 10 > len(virt):
        return {"pagemap_ok": 0}
    n_virt, n_phys = virt[pm + 8], virt[pm + 9]
    sizes, cur = [], off + 16
    while len(sizes) < 64:
        part, comp_len = _decompress_one_stream(f, cur, init_read=2 * 1024 * 1024, max_read=32 * 1024 * 1024)
        if part is None:
            break
        sizes.append(len(part))
        cur = align16(cur + comp_len)
    return {"pagemap_ok": int(len(sizes) == n_virt + n_phys and sum(sizes[:n_virt]) == len(virt)),
            "virt_pages": n_virt, "phys_pages": n_phys}


def _iter_rsc_offsets(f, start: int, length: int):
    """Yield 0x1000-aligned offsets in [start, start+length) where an RSC (16 zero bytes + 78 DA) begins.
    Same candidate rule as `scan`, but streamed through stream_scan.FileView (bounded memory)."""
    import stream_scan
    end = min(start + length, os.fstat(f.fileno()).st_size)
    view = stream_scan.FileView(f, end)
    for off in range(start, end - 0x20, 0x1000):
        if view[off:off + 18] == b"\x00" * 16 + b"\x78\xda":
            yield off


def _merge(total: dict, s: dict) -> None:
    for k, v in s.items():
        if isinstance(v, dict):
            d = total.setdefault(k, {})
            for kk, vv in v.items():
                d[kk] = d.get(kk, 0) + vv
        elif k.endswith("_err"):
            total[k] = max(total.get(k, 0.0), v)
        else:
            total[k] = total.get(k, 0) + v


def _print_summary(kind: str, n_res: int, t: dict) -> None:
    print(f"SUMMARY kind={kind} resources={n_res}")
    for k in sorted(t):
        v = t[k]
        if isinstance(v, dict):
            items = ", ".join(
                f"{('slot%d:0x%02X' % kk) if isinstance(kk, tuple) else (hex(kk) if isinstance(kk, int) else kk)}={vv}"
                for kk, vv in sorted(v.items()))
            print(f"  {k}: {{{items}}}")
        elif isinstance(v, float):
            print(f"  {k}: {v:.5f}")
        else:
            print(f"  {k}: {v}")


def _verify_one(f, kind: str, off: int, verbose: bool):
    """Return (summary_dict or None, lines) for the resource at `off`."""
    if kind == "ydr":
        virt, phys, _ = read_rsc(f, off, read_phys=True)
        if not virt:
            return None, []
        entries = parse_ydd_entries(virt)
        bases = [d for _, d in entries] if entries else [0]
        total, lines = {}, []
        lines.append(f"{'YDD' if entries else 'YDR'} @ 0x{off:X}  virt={len(virt):,}B  phys={len(phys):,}B  drawables={len(bases)}")
        n_ok = 0
        for b in bases:
            s, ls = verify_drawable(virt, phys, b, verbose)
            lines += ls
            if s:
                n_ok += 1
                _merge(total, s)
        if not n_ok:
            return None, []
        total["drawables"] = n_ok
        total.update(_pagemap_check(f, off, virt))
        return total, lines
    if kind == "ybn":
        virt, _, _ = read_rsc(f, off, max_virt_chunks=16, read_phys=False)
        if not virt:
            return None, []
        s, ls = verify_ybn(virt, verbose)
        if not s:
            return None, []
        s.update(_pagemap_check(f, off, virt))
        return s, [f"YBN @ 0x{off:X}  virt={len(virt):,}B"] + ls
    virt, phys, pfo = read_rsc(f, off, max_virt_chunks=4, max_phys_chunks=32, read_phys=True)
    if not virt or not phys:
        return None, []
    s, ls = verify_bvh4(virt, phys, verbose)
    if not s:
        return None, []
    comp = _rsc_comp_len(f, pfo)
    s.update(_pagemap_check(f, off, virt))
    s["phys_bytes"] = len(phys)
    s["phys_comp_bytes"] = comp
    return s, [f"BVH4 @ 0x{off:X}  virt={len(virt)}B  phys={len(phys):,}B  phys_compressed={comp:,}B "
               f"(ratio {len(phys) / max(comp, 1):.1f}:1)"] + ls


def cmd_verify(args):
    with open(args.rpf, "rb") as f:
        if args.offset is not None:
            s, lines = _verify_one(f, args.kind, parse_int(args.offset), True)
            if s is None:
                sys.exit(f"Error: no {args.kind} resource at offset {args.offset}")
            print("\n".join(lines))
            _print_summary(args.kind, 1, s)
            return
        start = max(0x1000, (args.offset_mb * 1024 * 1024) & ~0xFFF)
        total, n = {}, 0
        for off in _iter_rsc_offsets(f, start, args.max_mb * 1024 * 1024):
            try:
                s, lines = _verify_one(f, args.kind, off, args.verbose)
            except (struct.error, IndexError, ValueError, ZeroDivisionError):
                continue
            if s is None:
                continue
            n += 1
            _merge(total, s)
            print(lines[0] if not args.verbose else "\n".join(lines))
            if n >= args.limit:
                break
        _print_summary(args.kind, n, total)


# ---------------------------------------------------------------------------
# 5. SCAN Helper
# ---------------------------------------------------------------------------

def cmd_scan(args):
    fsize = os.path.getsize(args.rpf)
    start = max(0x1000, (args.offset_mb * 1024 * 1024) & ~0xFFF)
    length = min(args.max_mb * 1024 * 1024, max(0, fsize - start))
    found = 0
    with open(args.rpf, "rb") as f:
        f.seek(start)
        buf = f.read(length)
        for rel in range(0, len(buf) - 0x20, 0x1000):
            if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                continue
            abs_off = start + rel
            virt, _, _ = read_rsc(f, abs_off, max_virt_chunks=4, read_phys=False)
            if not virt:
                continue
            # Classify
            if args.kind in ("all", "bvh4") and len(virt) >= 0xD0:
                vt, pm, bc, dp, pp, _, _, op, ah = struct.unpack_from("<9Q", virt, 0)
                if vt == 0 and is_virt_ptr(pm) and is_virt_ptr(dp) and is_phys_ptr(pp) and is_virt_ptr(op) and 1 <= bc <= 64:
                    found += 1
                    print(f"[BVH4] @ 0x{abs_off:010X}  blases={bc}  hash=0x{ah:016X}")
                    if found >= args.limit:
                        break
                    continue
            if args.kind in ("all", "ybn") and len(virt) >= 0xA0 and virt[0x10] == 0x06:
                ybn = parse_ybn_composite(virt)
                if ybn and ybn["children"]:
                    tv = sum(len(c["positions"]) for c in ybn["children"])
                    tp = sum(len(c["triangles"]) for c in ybn["children"])
                    found += 1
                    print(f"[YBN ] @ 0x{abs_off:010X}  children={len(ybn['children']):2d}  verts={tv:6,}  polys={tp:6,}")
                    if found >= args.limit:
                        break
                    continue
            if args.kind in ("all", "ydd"):
                ydd = parse_ydd_entries(virt)
                if ydd:
                    np = struct.unpack_from("<Q", virt, ydd[0][1] + 0xA8)[0] if ydd[0][1] + 0xB0 <= len(virt) else 0
                    nm = read_cstr(virt, np & 0x0FFFFFFF) if is_virt_ptr(np) else "<unnamed>"
                    found += 1
                    print(f"[YDD ] @ 0x{abs_off:010X}  drawables={len(ydd):3d}  first={nm}")
                    if found >= args.limit:
                        break
                    continue
            if args.kind in ("all", "ydr") and len(virt) >= 0xB0:
                vt = struct.unpack_from("<Q", virt, 0)[0]
                sg = struct.unpack_from("<Q", virt, 0x10)[0]
                lods = struct.unpack_from("<4Q", virt, 0x50)
                if vt == 0 and is_virt_ptr(sg) and any(is_virt_ptr(p) for p in lods):
                    np = struct.unpack_from("<Q", virt, 0xA8)[0]
                    nm = read_cstr(virt, np & 0x0FFFFFFF) if is_virt_ptr(np) else "<unnamed>"
                    found += 1
                    print(f"[YDR ] @ 0x{abs_off:010X}  name={nm}")
                    if found >= args.limit:
                        break


def default_export_path(args) -> str:
    """Bare --out target: D:\\GTA6-work\\mesh_export\\<archive>_<OFFSET>[_i<n>|_bounds].obj
    (ydr --all: the directory <archive>_<OFFSET>)."""
    name = f"{os.path.splitext(os.path.basename(args.rpf))[0]}_{parse_int(args.offset):X}"
    if args.cmd == "ydr":
        if args.all:
            return os.path.join(gta6_paths.default_out_dir(TOOL), name)
        if args.index:
            name += f"_i{args.index}"
    elif args.cmd == "bvh4":
        name += "_bounds"
    return os.path.join(gta6_paths.default_out_dir(TOOL), f"{name}.obj")


def resolve_paths(args) -> None:
    """Fill path defaults after parsing: archive under --game-dir, bare --out, read-only guard.

    Without --out, ydr/ybn/bvh4 only inspect (unchanged); a bare --out writes to default_export_path().
    """
    gd = args.game_dir
    is_bvh4 = args.cmd == "bvh4" or (args.cmd == "verify" and args.kind == "bvh4")
    args.rpf = gta6_paths.resolve_archive(args.rpf, gd, BVH4_DEFAULT_REL if is_bvh4 else DEFAULT_REL)
    out = getattr(args, "out", None)
    if out is None:
        return
    if out == "":  # bare --out
        args.out = default_export_path(args)
        if args.cmd == "ydr" and args.all:  # keep directory semantics for a single-drawable .ydd
            gta6_paths.ensure_out_dir(args.out, gd)
    gta6_paths.check_out_path(args.out, gd)


def _add_out(p, what: str) -> None:
    p.add_argument("--out", nargs="?", const="", default=None, metavar="PATH",
                   help=f"{what}; omit to only inspect (bare flag: "
                        + gta6_paths.default_out_dir(TOOL, "<archive>_<OFFSET>.obj") + ")")


def main():
    ap = argparse.ArgumentParser(description="RAGE 9 3D Geometry, Physics Bounds & RT BVH4 Inspector / OBJ Exporter")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    levels_help = gta6_paths.archive_help(DEFAULT_REL, "levels.rpf")

    p_ydr = sub.add_parser("ydr", help="Inspect/export rmcDrawable (.ydr) or pgDictionary<rmcDrawable> (.ydd)")
    p_ydr.add_argument("rpf", nargs="?", help=levels_help)
    p_ydr.add_argument("--offset", required=True, help="Resource byte offset in RPF (hex 0x... or decimal)")
    p_ydr.add_argument("--lod", type=int, default=0, help="LOD level to decode (default: 0)")
    p_ydr.add_argument("--index", type=int, default=0, help="Drawable index inside .ydd (default: 0)")
    p_ydr.add_argument("--all", action="store_true", help="Export all drawables in a .ydd to --out directory")
    _add_out(p_ydr, "Output .obj file path (or directory for .ydd --all)")
    gta6_paths.add_game_dir_arg(p_ydr, suppress=True)
    p_ydr.set_defaults(func=cmd_ydr)

    p_ybn = sub.add_parser("ybn", help="Inspect/export phBoundComposite / phBoundBVH (.ybn)")
    p_ybn.add_argument("rpf", nargs="?", help=levels_help)
    p_ybn.add_argument("--offset", required=True, help="Resource byte offset in RPF (hex 0x... or decimal)")
    _add_out(p_ybn, "Output .obj file path")
    gta6_paths.add_game_dir_arg(p_ybn, suppress=True)
    p_ybn.set_defaults(func=cmd_ybn)

    p_bvh = sub.add_parser("bvh4", help="Inspect/validate rage::rtBvh4Resource (0x81020006) & export AABB box")
    p_bvh.add_argument("rpf", nargs="?",
                       help="Path to core_bvh4.rpf or shared_minigame000_bvh4.rpf (default: <game-dir>\\"
                            + BVH4_DEFAULT_REL + ")")
    p_bvh.add_argument("--offset", required=True, help="Resource byte offset in RPF (hex 0x... or decimal)")
    _add_out(p_bvh, "Optional output .obj file path for BLAS AABB bounding volume")
    gta6_paths.add_game_dir_arg(p_bvh, suppress=True)
    p_bvh.set_defaults(func=cmd_bvh4)

    p_scan = sub.add_parser("scan", help="Scan an RPF9 window for exportable YDR/YDD/YBN/BVH4 offsets")
    p_scan.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_REL, "RPF9 archive"))
    p_scan.add_argument("--kind", choices=["all", "ydr", "ydd", "ybn", "bvh4"], default="all")
    p_scan.add_argument("--offset-mb", type=int, default=0, help="Start offset in MB")
    p_scan.add_argument("--max-mb", type=int, default=16, help="Window length in MB")
    p_scan.add_argument("--limit", type=int, default=15, help="Max results to print")
    gta6_paths.add_game_dir_arg(p_scan, suppress=True)
    p_scan.set_defaults(func=cmd_scan)

    p_ver = sub.add_parser(
        "verify",
        help="Dump raw fields and check the layout claims of docs/geometry_and_bounds.md "
             "(one resource with --offset, or a sweep of an archive window)")
    p_ver.add_argument("rpf", nargs="?",
                       help="RPF9 archive (default: <game-dir>\\" + DEFAULT_REL + "; --kind bvh4: <game-dir>\\"
                            + BVH4_DEFAULT_REL + ")")
    p_ver.add_argument("--kind", choices=["ydr", "ybn", "bvh4"], required=True,
                       help="ydr = .ydr/.ydd drawables, ybn = phBoundComposite, bvh4 = rtBvh4Resource")
    p_ver.add_argument("--offset", help="Verify one resource at this byte offset (hex 0x... or decimal)")
    p_ver.add_argument("--offset-mb", type=int, default=0, help="Sweep: start offset in MB (ignored with --offset)")
    p_ver.add_argument("--max-mb", type=int, default=16, help="Sweep: window length in MB (streamed)")
    p_ver.add_argument("--limit", type=int, default=50, help="Sweep: stop after this many resources of --kind")
    p_ver.add_argument("--verbose", action="store_true", help="Sweep: print the full per-resource field dump")
    gta6_paths.add_game_dir_arg(p_ver, suppress=True)
    p_ver.set_defaults(func=cmd_verify)

    args = ap.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
