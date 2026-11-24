#!/usr/bin/env python3
"""
heightmesh_export.py - RAGE 9 CNavMeshHeightMesh (.yhm) & CNavMesh +0xB8 / Poly-Flag Tool

Standalone Python 3 (stdlib only) inspector, analyzer, and Wavefront .obj exporter
for GTA VI / RAGE 9 navmeshes.rpf archives.

Subcommands:
  inspect-yhm  Inspect a CNavMeshHeightMesh (.yhm) SVO resource (by --offset or --grid),
               including SwissTable stats, depth/leaf classification, and optional Z-residual
               verification against the paired CNavMesh tile.
  inspect-aux  Inspect CNavMesh +0xB8 96-byte paired dynamic-obstacle records (by --offset
               or --grid), verifying GUID sorting, 8-gon/4-gon pairing, Q8.8 scale, and Z bounds.
  poly-flags   Analyze TNavMeshPoly +0x24 and +0x28 bitfields on a single tile (--offset / --grid)
               or across a multi-tile archive sample (--sample N).
  stats        Full-archive streaming scan of navmeshes.rpf reporting 1:1 CNavMesh/.yhm pairing,
               SVO dims/group distributions, total nodes/load factor, and +0xB8 record totals.
  export-obj   Export .yhm heightmesh surface quads (or 3D voxels) and/or paired CNavMesh +0xB8
               obstacle prisms to world-space Wavefront .obj, optionally overlaid with the
               paired CNavMesh polygons.
"""

import argparse
import math
import os
import struct
import sys
import time
import zlib
from collections import Counter

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

TOOL = "heightmesh_export"
DEFAULT_REL = "navmeshes.rpf"


NAVMESH_VERSION_RAGE9 = 0x00010015
TILE_SIZE_M = 128.0
GRID_ORIGIN = 256
POLY_SPLIT_CHUNK_CAP = 372  # floor(16384 / 44)
Q88_INV = 1.0 / 256.0       # Q8.8 fixed-point meters for +0xB8 records

FLAG_IS_DYNAMIC = 0x04
FLAG_HAS_WATER = 0x08
FLAG_IS_HIERARCHICAL = 0x40


def align16(n: int) -> int:
    return (n + 15) & ~15


def is_virt_ptr(p: int) -> bool:
    return (p >> 28) == 5 and (p >> 32) == 0


def decode_nav_idx(nav_idx: int):
    return nav_idx & 0x1FF, (nav_idx >> 9) & 0x1FF


def grid_to_world_min(gx: int, gy: int):
    return (gx - GRID_ORIGIN) * TILE_SIZE_M, (gy - GRID_ORIGIN) * TILE_SIZE_M


def read_rsc_virtual(f, base: int, max_chunks: int = 64) -> bytes:
    """Decompress the full virtual segment of a RAGE 9 RSC resource at `base`."""
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return b""
    cur = base + 16
    out = bytearray()
    for _ in range(max_chunks):
        f.seek(cur)
        hdr2 = f.read(2)
        if hdr2 not in (b"\x78\xda", b"\x78\x9c", b"\x78\x01"):
            break
        f.seek(cur)
        raw = f.read(2 * 1024 * 1024)
        d = zlib.decompressobj()
        try:
            part = d.decompress(raw)
        except Exception:
            break
        if not d.eof:
            f.seek(cur)
            raw = f.read(16 * 1024 * 1024)
            d = zlib.decompressobj()
            try:
                part = d.decompress(raw)
            except Exception:
                break
        out.extend(part)
        comp = len(raw) - len(d.unused_data)
        cur = align16(cur + comp)
        if len(out) >= 16:
            pmap = struct.unpack_from("<Q", out, 8)[0]
            if is_virt_ptr(pmap) and (pmap & 0x0FFFFFFF) < len(out):
                break
    return bytes(out)


# ---------------------------------------------------------------------------
# CNavMesh minimal & geometry parsers
# ---------------------------------------------------------------------------

def parse_navmesh_header(hdr: bytes):
    if len(hdr) < 0xF0:
        return None
    vtable, pmap = struct.unpack_from("<QQ", hdr, 0x00)
    if vtable != 0 or not is_virt_ptr(pmap):
        return None
    flags, version = struct.unpack_from("<II", hdr, 0x10)
    if version != NAVMESH_VERSION_RAGE9:
        return None
    extents = struct.unpack_from("<3f", hdr, 0x60)
    p_cverts, p_uverts, p_vidx, p_adj = struct.unpack_from("<4Q", hdr, 0x70)
    adj_cnt, p_polys, p_tree, p_slinks = struct.unpack_from("<4Q", hdr, 0x90)
    p_slink_idx, p_b8 = struct.unpack_from("<2Q", hdr, 0xB0)
    num_verts, num_polys, nav_idx, mem_size = struct.unpack_from("<4I", hdr, 0xC0)
    _, num_slinks, num_slink_idx, num_b8 = struct.unpack_from("<4I", hdr, 0xD0)
    build_id = struct.unpack_from("<I", hdr, 0xE8)[0]
    gx, gy = decode_nav_idx(nav_idx)
    is_dynamic = bool(flags & FLAG_IS_DYNAMIC)
    is_global = bool(flags & FLAG_IS_HIERARCHICAL)
    is_world_tile = (not is_dynamic) and round(extents[0], 1) == TILE_SIZE_M and round(extents[1], 1) == TILE_SIZE_M
    return {
        "page_map_ptr": pmap,
        "flags": flags,
        "version": version,
        "extents": extents,
        "p_compressed_verts": p_cverts,
        "p_vertex_indices": p_vidx,
        "p_adj_polys": p_adj,
        "adj_poly_count": adj_cnt,
        "p_polys": p_polys,
        "p_sector_tree": p_tree,
        "p_special_links": p_slinks,
        "p_special_link_indices": p_slink_idx,
        "p_aux_b8": p_b8,
        "num_verts": num_verts,
        "num_polys": num_polys,
        "nav_idx": nav_idx,
        "grid_x": gx,
        "grid_y": gy,
        "mem_size": mem_size,
        "num_special_links": num_slinks,
        "num_special_link_indices": num_slink_idx,
        "num_aux_b8": num_b8,
        "build_id": build_id,
        "is_dynamic": is_dynamic,
        "is_global": is_global,
        "is_world_tile": is_world_tile,
    }


def read_split_array_bytes(virt: bytes, ptr: int, elem_size: int):
    if not is_virt_ptr(ptr):
        return b"", 0
    off = ptr & 0x0FFFFFFF
    if off + 0x30 > len(virt):
        return b"", 0
    _, total_cnt, _ = struct.unpack_from("<QII", virt, off)
    chunks_ptr, _ = struct.unpack_from("<QQ", virt, off + 0x10)
    chunk_cnt = struct.unpack_from("<I", virt, off + 0x20)[0]
    if not is_virt_ptr(chunks_ptr):
        return b"", 0
    co = chunks_ptr & 0x0FFFFFFF
    out = bytearray()
    for i in range(chunk_cnt):
        cptr, ccnt, _ = struct.unpack_from("<QII", virt, co + i * 16)
        c_off = cptr & 0x0FFFFFFF
        out.extend(virt[c_off : c_off + ccnt * elem_size])
    return bytes(out), total_cnt


def parse_navmesh_geom(virt: bytes):
    hdr = parse_navmesh_header(virt)
    if not hdr:
        return None
    tree_min = (0.0, 0.0, 0.0)
    tree_max = hdr["extents"]
    if is_virt_ptr(hdr["p_sector_tree"]):
        to = hdr["p_sector_tree"] & 0x0FFFFFFF
        if to + 0x20 <= len(virt):
            tree_min = struct.unpack_from("<3f", virt, to)
            tree_max = struct.unpack_from("<3f", virt, to + 0x10)
    ox, oy, oz = tree_min
    ex, ey, ez = hdr["extents"]
    inv = 1.0 / 65535.0
    sx, sy, sz = ex * inv, ey * inv, ez * inv

    verts_raw, _ = read_split_array_bytes(virt, hdr["p_compressed_verts"], 6)
    verts = [(ox + qx * sx, oy + qy * sy, oz + qz * sz) for qx, qy, qz in struct.iter_unpack("<3H", verts_raw)]

    vidx_raw, _ = read_split_array_bytes(virt, hdr["p_vertex_indices"], 2)
    vindices = [x[0] for x in struct.iter_unpack("<H", vidx_raw)]

    polys_raw, _ = read_split_array_bytes(virt, hdr["p_polys"], 44)
    polys = []
    for i in range(hdr["num_polys"]):
        po = i * 44
        nidx, f1, f2 = struct.unpack_from("<3I", polys_raw, po)
        mm = struct.unpack_from("<6h", polys_raw, po + 0x0C)
        u18, u1a, u1c, _ = struct.unpack_from("<4H", polys_raw, po + 0x18)
        u20, u24, u28 = struct.unpack_from("<3I", polys_raw, po + 0x20)
        polys.append({
            "nav_idx": nidx,
            "num_verts": f1 & 0xF,
            "first_vidx": (f1 >> 4) & 0x0FFFFFFF,
            "flags0": f2,
            "is_water": bool(f2 & 0x80),
            "short_minmax": mm,
            "flags1": u18,
            "flags2": u1a,
            "num_special_links": u20 & 0x3F,
            "first_special_link_idx": (u20 >> 6) & 0xFFFF,
            "u24": u24,
            "u28": u28,
        })

    adj_raw, _ = read_split_array_bytes(virt, hdr["p_adj_polys"], 12)
    adj_polys = list(struct.iter_unpack("<IHBBI", adj_raw))

    return {
        "header": hdr,
        "tree_min": tree_min,
        "tree_max": tree_max,
        "verts": verts,
        "vindices": vindices,
        "polys": polys,
        "adj_polys": adj_polys,
    }


def parse_aux_b8_records(virt: bytes, hdr: dict):
    """Parse CNavMesh +0xB8 96-byte paired dynamic-obstacle records."""
    p_b8 = hdr["p_aux_b8"]
    n_b8 = hdr["num_aux_b8"]
    if not is_virt_ptr(p_b8) or n_b8 == 0:
        return []
    base = p_b8 & 0x0FFFFFFF
    recs = []
    for i in range(n_b8):
        ro = base + i * 96
        if ro + 96 > len(virt):
            break
        guid = struct.unpack_from("<Q", virt, ro)[0]
        px, py, pz = struct.unpack_from("<3f", virt, ro + 0x08)
        flags_b14, num_verts = struct.unpack_from("<2B", virt, ro + 0x14)
        local_xy = [struct.unpack_from("<2h", virt, ro + 0x16 + k * 4) for k in range(min(num_verts, 16))]
        z_above_q, z_below_q = struct.unpack_from("<2h", virt, ro + 0x56)
        world_xy = [(px + dx * Q88_INV, py + dy * Q88_INV) for dx, dy in local_xy]
        z_max = pz + z_above_q * Q88_INV
        z_min = pz - z_below_q * Q88_INV
        recs.append({
            "index": i,
            "parity": i & 1,
            "guid": guid,
            "pos": (px, py, pz),
            "flags": flags_b14,
            "num_verts": num_verts,
            "local_xy_q88": local_xy,
            "world_xy": world_xy,
            "z_above_q88": z_above_q,
            "z_below_q88": z_below_q,
            "z_min": z_min,
            "z_max": z_max,
            "height": z_max - z_min,
            "tail_nonzero": any(virt[ro + 0x5A : ro + 0x60]),
        })
    return recs


# ---------------------------------------------------------------------------
# CNavMeshHeightMesh (.yhm) SVO parser
# ---------------------------------------------------------------------------

def parse_yhm_header(hdr: bytes):
    """Parse the 0x60-byte CNavMeshHeightMesh (.yhm) header."""
    if len(hdr) < 0x60:
        return None
    vt, pmap = struct.unpack_from("<QQ", hdr, 0x00)
    if vt != 0 or not is_virt_ptr(pmap) or hdr[0x10:0x14] == b"0DRP":
        return None
    # Distinguish from CNavMesh (version 0x00010015 at +0x14)
    if struct.unpack_from("<I", hdr, 0x14)[0] == NAVMESH_VERSION_RAGE9:
        return None
    num_groups, num_entries, p_groups, p_values = struct.unpack_from("<IIQQ", hdr, 0x10)
    if not is_virt_ptr(p_groups) or not is_virt_ptr(p_values):
        return None
    dx, dy, dz, nav_idx = struct.unpack_from("<4I", hdr, 0x28)
    ox, oy, oz, ow = struct.unpack_from("<4f", hdr, 0x40)
    u50, u54, u58, u5c = struct.unpack_from("<4I", hdr, 0x50)
    gx, gy = decode_nav_idx(nav_idx)
    return {
        "page_map_ptr": pmap,
        "num_groups": num_groups,
        "num_entries": num_entries,
        "p_groups": p_groups,
        "p_values": p_values,
        "dims": (dx, dy, dz),
        "nav_idx": nav_idx,
        "grid_x": gx,
        "grid_y": gy,
        "origin": (ox, oy, oz),
        "origin_w": ow,
        "num_entries_dup": u50,
        "pad_54_5c": (u54, u58, u5c),
    }


def decode_svo_voxel(code: int, dims, origin):
    """Decode hashed-octree locational code (leading 1 sentinel, 3 bits/level) to world AABB.

    Octant bit layout (verified against paired CNavMesh terrain):
      bit 0 = !Y  (0 -> +Y high half, 1 -> -Y low half)
      bit 1 = !X  (0 -> +X high half, 1 -> -X low half)
      bit 2 = !Z  (0 -> +Z high half, 1 -> -Z low half)
    """
    depth = (code.bit_length() - 1) // 3
    ix = iy = iz = 0
    for d in range(depth):
        octant = (code >> ((depth - 1 - d) * 3)) & 7
        ix = (ix << 1) | (1 - ((octant >> 1) & 1))
        iy = (iy << 1) | (1 - (octant & 1))
        iz = (iz << 1) | (1 - ((octant >> 2) & 1))
    n = 1 << depth
    sx, sy, sz = dims[0] / n, dims[1] / n, dims[2] / n
    x0 = origin[0] + ix * sx
    y0 = origin[1] + iy * sy
    z0 = origin[2] + iz * sz
    return depth, (x0, y0, z0, x0 + sx, y0 + sy, z0 + sz)


def parse_yhm_full(virt: bytes):
    """Parse a full CNavMeshHeightMesh (.yhm) SwissTable-backed Sparse Voxel Octree."""
    hdr = parse_yhm_header(virt)
    if not hdr:
        return None
    off_g = hdr["p_groups"] & 0x0FFFFFFF
    off_v = hdr["p_values"] & 0x0FFFFFFF
    ng = hdr["num_groups"]
    nodes = {}
    for gi in range(ng):
        go = off_g + gi * 272
        if go + 272 > len(virt):
            break
        ctrl = virt[go : go + 16]
        for si in range(16):
            if (ctrl[si] & 0x80) == 0:
                code, val_idx = struct.unpack_from("<QQ", virt, go + 16 + si * 16)
                vo = off_v + val_idx * 4
                if vo + 4 <= len(virt):
                    vb = struct.unpack_from("<4B", virt, vo)
                else:
                    vb = (0, 0, 0, 0)
                nodes[code] = (val_idx, vb)

    dims = hdr["dims"]
    origin = hdr["origin"]
    leaves = []
    internal_count = 0
    for code, (val_idx, vb) in nodes.items():
        has_child = any(((code << 3) | c) in nodes for c in range(8))
        if has_child:
            internal_count += 1
        else:
            depth, box = decode_svo_voxel(code, dims, origin)
            b0, b1, b2, b3 = vb
            z_surf = None
            if b0 == 3:
                # 4-bit sub-voxel Z height in bits 3..6 of b1 (0.25m steps for 4m leaf)
                z_surf = box[2] + ((b1 >> 3) / 16.0) * (box[5] - box[2])
            leaves.append({
                "code": code,
                "depth": depth,
                "box": box,
                "vb": vb,
                "kind": b0,
                "sub_z": z_surf,
                "underwater": bool(b1 & 1) if b0 == 3 else bool(b1 & 7),
                "clearance_band": b2 >> 1,
            })

    return {
        "header": hdr,
        "nodes": nodes,
        "internal_count": internal_count,
        "leaves": leaves,
    }


# ---------------------------------------------------------------------------
# Archive streaming scanner
# ---------------------------------------------------------------------------

def scan_archive_headers(rpf_path: str):
    """Streaming scan of navmeshes.rpf yielding ('NAVMESH'|'YHM'|'0DRP', offset, header_dict)."""
    fsize = os.path.getsize(rpf_path)
    pat = b"\x00" * 16 + b"\x78"
    chunk_sz = 64 * 1024 * 1024
    overlap = 0x2000
    with open(rpf_path, "rb") as f:
        pos = 0
        while pos < fsize:
            f.seek(pos)
            buf = f.read(chunk_sz + overlap)
            if not buf:
                break
            scan_end = min(len(buf), chunk_sz)
            idx = buf.find(pat, 0, scan_end)
            while idx != -1:
                if (idx & 0xFFF) == 0 and idx + 18 <= len(buf) and buf[idx + 17] in (0xDA, 0x9C, 0x01):
                    abs_off = pos + idx
                    try:
                        hdr = zlib.decompressobj().decompress(buf[idx + 16 : idx + 16 + 1024], 0xF0)
                    except Exception:
                        hdr = b""
                    if len(hdr) >= 0x50 and hdr[0x10:0x14] == b"0DRP":
                        yield ("0DRP", abs_off, None)
                    elif len(hdr) >= 0xF0:
                        nav = parse_navmesh_header(hdr)
                        if nav is not None:
                            yield ("NAVMESH", abs_off, nav)
                        else:
                            yhm = parse_yhm_header(hdr)
                            if yhm is not None:
                                yield ("YHM", abs_off, yhm)
                idx = buf.find(pat, idx + 0x1000 - (idx & 0xFFF), scan_end)
            pos += chunk_sz


def find_pair_by_grid(rpf_path: str, gx: int, gy: int, build_id=None):
    """Locate matching (nav_matches, yhm_matches) for world grid (gx, gy)."""
    target_idx = (gy << 9) | gx
    navs, yhms = [], []
    for kind, off, hdr in scan_archive_headers(rpf_path):
        if kind == "NAVMESH" and hdr["is_world_tile"] and hdr["nav_idx"] == target_idx:
            if build_id is None or hdr["build_id"] == build_id:
                navs.append((off, hdr))
        elif kind == "YHM" and hdr["nav_idx"] == target_idx:
            yhms.append((off, hdr))
    return navs, yhms


def find_matching_nav(rpf_path: str, nav_idx: int, build_id=0x09090516):
    first = None
    for kind, off, hdr in scan_archive_headers(rpf_path):
        if kind == "NAVMESH" and hdr["is_world_tile"] and hdr["nav_idx"] == nav_idx:
            if first is None:
                first = (off, hdr)
            if hdr["build_id"] == build_id:
                return (off, hdr)
    return first


def find_matching_yhm(rpf_path: str, nav_idx: int):
    for kind, off, hdr in scan_archive_headers(rpf_path):
        if kind == "YHM" and hdr["nav_idx"] == nav_idx:
            return (off, hdr)
    return None


# ---------------------------------------------------------------------------
# Subcommand: inspect-yhm
# ---------------------------------------------------------------------------

def cmd_inspect_yhm(args):
    yhm_off = None
    nav_off = None
    if args.offset:
        yhm_off = int(args.offset, 0)
    elif args.grid:
        gx, gy = args.grid
        navs, yhms = find_pair_by_grid(args.rpf, gx, gy)
        if not yhms:
            print(f"No .yhm tile found at grid ({gx}, {gy})", file=sys.stderr)
            sys.exit(1)
        yhm_off = yhms[0][0]
        if navs:
            nav_off = navs[0][0]
    else:
        print("Specify --offset 0x... or --grid GX GY", file=sys.stderr)
        sys.exit(1)

    with open(args.rpf, "rb") as f:
        virt = read_rsc_virtual(f, yhm_off)
        yhm = parse_yhm_full(virt)
        if not yhm:
            print(f"Resource @ 0x{yhm_off:X} is not a valid CNavMeshHeightMesh (.yhm)", file=sys.stderr)
            sys.exit(1)

        h = yhm["header"]
        slots = h["num_groups"] * 16
        load = 100.0 * len(yhm["nodes"]) / max(1, slots)
        wx, wy = grid_to_world_min(h["grid_x"], h["grid_y"])
        print(f"=== CNavMeshHeightMesh (.yhm) @ 0x{yhm_off:09X} (virt={len(virt):,} B) ===")
        print(f"  navmesh_index  : 0x{h['nav_idx']:05X} -> grid=({h['grid_x']}, {h['grid_y']}) -> tile_xy=[{wx:.0f}..{wx+128:.0f}, {wy:.0f}..{wy+128:.0f}]")
        print(f"  octree dims    : {h['dims']} m")
        print(f"  octree origin  : ({h['origin'][0]:.1f}, {h['origin'][1]:.1f}, {h['origin'][2]:.1f})")
        print(f"  SwissTable     : groups={h['num_groups']} (slots={slots:,}), entries={h['num_entries']:,} (parsed={len(yhm['nodes']):,}, load={load:.1f}%)")
        print(f"  SVO topology   : internal={yhm['internal_count']:,}, leaves={len(yhm['leaves']):,}")

        depth_cnt = Counter(l["depth"] for l in yhm["leaves"])
        kind_cnt = Counter(l["kind"] for l in yhm["leaves"])
        print(f"  leaf depths    : {dict(sorted(depth_cnt.items()))}")
        print(f"  leaf kinds (b0): {dict(sorted(kind_cnt.items()))}  (0=water/empty, 1=air_clearance, 3=surface)")

        surf_leaves = [l for l in yhm["leaves"] if l["kind"] == 3]
        if surf_leaves:
            zs = [l["sub_z"] for l in surf_leaves]
            uw = sum(1 for l in surf_leaves if l["underwater"])
            print(f"  surface leaves : n={len(surf_leaves):,}, z=[{min(zs):.2f}..{max(zs):.2f}] m, underwater={uw:,}")
        air_leaves = [l for l in yhm["leaves"] if l["kind"] == 1]
        if air_leaves:
            bands = Counter(l["clearance_band"] for l in air_leaves)
            print(f"  air clearance  : n={len(air_leaves):,}, bands(b2>>1)={dict(sorted(bands.items()))}")

        if args.verify_navmesh:
            if nav_off is None:
                m = find_matching_nav(args.rpf, h["nav_idx"])
                if m:
                    nav_off = m[0]
            if nav_off is not None:
                nm = parse_navmesh_geom(read_rsc_virtual(f, nav_off))
                if nm and surf_leaves:
                    ox, oy, _ = h["origin"]
                    col = {}
                    for l in surf_leaves:
                        x0, y0, _, x1, y1, _ = l["box"]
                        gx0 = max(0, int((x0 - ox) // 4))
                        gy0 = max(0, int((y0 - oy) // 4))
                        col.setdefault((gx0, gy0), []).append(l["sub_z"])
                    res = []
                    for vx, vy, vz in nm["verts"]:
                        cx = min(31, max(0, int((vx - ox) // 4)))
                        cy = min(31, max(0, int((vy - oy) // 4)))
                        cands = col.get((cx, cy))
                        if cands:
                            res.append(min((vz - zs for zs in cands), key=abs))
                    if res:
                        abs_r = sorted(abs(r) for r in res)
                        s_r = sorted(res)
                        print(f"\n--- Alignment vs Paired CNavMesh @ 0x{nav_off:09X} ---")
                        print(f"  matched verts  : {len(res):,} / {len(nm['verts']):,}")
                        print(f"  signed (vz-zy) : median={s_r[len(s_r)//2]:+.3f} m, mean={sum(res)/len(res):+.3f} m")
                        print(f"  abs residual   : median={abs_r[len(abs_r)//2]:.3f} m, p90={abs_r[int(0.9*len(abs_r))]:.3f} m")


# ---------------------------------------------------------------------------
# Subcommand: inspect-aux
# ---------------------------------------------------------------------------

def cmd_inspect_aux(args):
    nav_off = None
    if args.offset:
        nav_off = int(args.offset, 0)
    elif args.grid:
        gx, gy = args.grid
        bid = int(args.build_id, 0) if args.build_id else None
        navs, _ = find_pair_by_grid(args.rpf, gx, gy, build_id=bid)
        if not navs:
            print(f"No CNavMesh tile found at grid ({gx}, {gy})", file=sys.stderr)
            sys.exit(1)
        nav_off = navs[0][0]
    else:
        print("Specify --offset 0x... or --grid GX GY", file=sys.stderr)
        sys.exit(1)

    with open(args.rpf, "rb") as f:
        virt = read_rsc_virtual(f, nav_off)
    hdr = parse_navmesh_header(virt)
    if not hdr:
        print(f"Resource @ 0x{nav_off:X} is not a CNavMesh", file=sys.stderr)
        sys.exit(1)

    recs = parse_aux_b8_records(virt, hdr)
    print(f"=== CNavMesh +0xB8 Dynamic Obstacles @ 0x{nav_off:09X} (grid=({hdr['grid_x']},{hdr['grid_y']}), build=0x{hdr['build_id']:08X}) ===")
    print(f"  num_aux_records : {len(recs):,} ({len(recs)//2:,} pairs)")
    if not recs:
        return

    guids = [r["guid"] for r in recs]
    is_sorted = (guids == sorted(guids))
    guid_zero = sum(1 for g in guids if g == 0)
    same_pos = sum(1 for i in range(0, len(recs) - 1, 2) if recs[i]["pos"] == recs[i + 1]["pos"])
    same_guid = sum(1 for i in range(0, len(recs) - 1, 2) if recs[i]["guid"] == recs[i + 1]["guid"])
    f_dist = Counter((r["parity"], r["flags"]) for r in recs)
    nv_dist = Counter((r["parity"], r["num_verts"]) for r in recs)
    tail_nz = sum(1 for r in recs if r["tail_nonzero"])
    heights = [r["height"] for r in recs]

    print(f"  GUID sorted asc : {'PASS' if is_sorted else 'FAIL'}  (guid==0: {guid_zero:,})")
    print(f"  pair match      : same_pos={same_pos}/{len(recs)//2}, same_guid={same_guid}/{len(recs)//2}")
    print(f"  (parity, flags) : {dict(sorted(f_dist.items()))}")
    print(f"  (parity, nverts): {dict(sorted(nv_dist.items()))}")
    print(f"  height range    : [{min(heights):.2f} .. {max(heights):.2f}] m  (tail_5A_5F_nz={tail_nz})")

    print(f"\n--- Sample Pairs (limit={args.limit}) ---")
    for pi in range(min(args.limit, len(recs) // 2)):
        r0, r1 = recs[2 * pi], recs[2 * pi + 1]
        px, py, pz = r0["pos"]
        w4 = h4 = 0.0
        if len(r1["world_xy"]) >= 3:
            p0, p1, p2 = r1["world_xy"][0], r1["world_xy"][1], r1["world_xy"][2]
            w4 = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            h4 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        print(
            f"  pair[{pi:3d}]: guid=0x{r0['guid']:016X}  pos=({px:8.2f},{py:8.2f},{pz:6.2f})  "
            f"obb={w4:.2f}x{h4:.2f}m  z=[{r0['z_min']:.2f}..{r0['z_max']:.2f}] (h={r0['height']:.2f}m)  "
            f"flags=({r0['flags']},{r1['flags']})"
        )


# ---------------------------------------------------------------------------
# Subcommand: poly-flags
# ---------------------------------------------------------------------------

def cmd_poly_flags(args):
    offsets = []
    if args.offset:
        offsets = [int(args.offset, 0)]
    elif args.grid:
        gx, gy = args.grid
        navs, _ = find_pair_by_grid(args.rpf, gx, gy)
        if not navs:
            print(f"No CNavMesh tile found at grid ({gx}, {gy})", file=sys.stderr)
            sys.exit(1)
        offsets = [navs[0][0]]
    else:
        buckets = Counter()
        per_bucket = max(1, args.sample // 4)
        for kind, off, nav in scan_archive_headers(args.rpf):
            if kind != "NAVMESH" or not nav["is_world_tile"]:
                continue
            k = (nav["flags"], nav["build_id"] == 0x160E3132)
            if buckets[k] < per_bucket:
                buckets[k] += 1
                offsets.append(off)
            if len(offsets) >= args.sample:
                break

    poly_total = 0
    chunk_mismatches = 0
    u24_bits = [0] * 32
    u28_bits = [0] * 32
    u24_water = [0] * 32
    u28_water = [0] * 32
    u28_sl = [0] * 32
    u28_area = [0.0] * 32
    u28_z = [0.0] * 32
    u28_noadj = [0.0] * 32

    with open(args.rpf, "rb") as f:
        for off in offsets:
            nm = parse_navmesh_geom(read_rsc_virtual(f, off))
            if not nm:
                continue
            adj = nm["adj_polys"]
            for idx, p in enumerate(nm["polys"]):
                poly_total += 1
                u24, u28 = p["u24"], p["u28"]
                if (u24 & 0xFF) != (idx // POLY_SPLIT_CHUNK_CAP):
                    chunk_mismatches += 1
                is_w = p["is_water"]
                has_sl = p["num_special_links"] > 0
                mm = p["short_minmax"]
                area = max(0.01, (mm[1] - mm[0]) * (mm[3] - mm[2]))
                z_avg = 0.5 * (mm[4] + mm[5])
                nv, fv = p["num_verts"], p["first_vidx"]
                noadj_r = sum(1 for k in range(nv) if adj[fv + k][0] == 0xFFFFFFFF or adj[fv + k][1] == 0xFFFF) / max(1, nv)

                m = u24
                while m:
                    lsb = m & -m
                    b = lsb.bit_length() - 1
                    u24_bits[b] += 1
                    if is_w:
                        u24_water[b] += 1
                    m ^= lsb
                m = u28
                while m:
                    lsb = m & -m
                    b = lsb.bit_length() - 1
                    u28_bits[b] += 1
                    if is_w:
                        u28_water[b] += 1
                    if has_sl:
                        u28_sl[b] += 1
                    u28_area[b] += area
                    u28_z[b] += z_avg
                    u28_noadj[b] += noadj_r
                    m ^= lsb

    print(f"=== TNavMeshPoly +0x24 / +0x28 Analysis ({len(offsets)} tile(s), {poly_total:,} polys) ===")
    print(f"  u24.byte0 == poly_idx // 372 : {'PASS' if chunk_mismatches == 0 else f'FAIL ({chunk_mismatches})'}")

    u24_labels = {
        21: "WATER_SHALLOW",
        22: "WATER_DEEP",
    }
    print("\n--- +0x24 Active Bits (bits 0..7 = split_chunk_idx, bits 8..15 = local_attr_byte) ---")
    for b in range(32):
        c = u24_bits[b]
        if not c:
            continue
        lbl = "split_chunk_idx" if b < 8 else ("local_attr_byte" if b < 16 else u24_labels.get(b, ""))
        print(f"  bit {b:2d} (0x{1<<b:08X}): {c:9,d} ({100*c/poly_total:5.1f}%)  water={100*u24_water[b]/c:5.1f}%  {lbl}")

    u28_labels = {
        0: "b0_active",
        17: "ROAD_OR_PAVEMENT_A",
        18: "ROAD_OR_PAVEMENT_B",
        19: "CLIMB_DROP_LEDGE",
        20: "SHELTER_OR_VAULT_ZONE",
        22: "HIGH_ROOFTOP_LEDGE",
        23: "SHORELINE_WATER_EDGE",
    }
    print("\n--- +0x28 Active Bits ---")
    print(f"  {'Bit':>3s} {'Mask':>10s} {'Count':>9s} {'Pct':>6s} {'Water%':>7s} {'HasSL%':>7s} {'AvgArea':>8s} {'AvgZ':>6s} {'NoAdj%':>7s}  Semantics")
    for b in range(32):
        c = u28_bits[b]
        if not c:
            continue
        print(
            f"  {b:3d} 0x{1<<b:08X} {c:9,d} {100*c/poly_total:5.1f}% "
            f"{100*u28_water[b]/c:6.1f}% {100*u28_sl[b]/c:6.1f}% "
            f"{u28_area[b]/c:8.1f} {u28_z[b]/c:6.1f} {100*u28_noadj[b]/c:6.1f}%  {u28_labels.get(b, '')}"
        )


# ---------------------------------------------------------------------------
# Subcommand: stats
# ---------------------------------------------------------------------------

def cmd_stats(args):
    t0 = time.time()
    nav_world = Counter()
    yhm_idx = Counter()
    dims_cnt = Counter()
    ng_cnt = Counter()
    tot_nodes = 0
    tot_groups = 0
    tot_aux_b8 = 0
    tiles_with_b8 = 0

    for kind, off, hdr in scan_archive_headers(args.rpf):
        if kind == "NAVMESH":
            if hdr["is_world_tile"]:
                nav_world[hdr["nav_idx"]] += 1
            if hdr["num_aux_b8"] > 0:
                tiles_with_b8 += 1
                tot_aux_b8 += hdr["num_aux_b8"]
        elif kind == "YHM":
            yhm_idx[hdr["nav_idx"]] += 1
            dims_cnt[hdr["dims"]] += 1
            ng_cnt[hdr["num_groups"]] += 1
            tot_nodes += hdr["num_entries"]
            tot_groups += hdr["num_groups"]

    dt = time.time() - t0
    n_world = sum(nav_world.values())
    n_yhm = sum(yhm_idx.values())
    slots = tot_groups * 16
    print(f"Scanned {args.rpf} in {dt:.2f}s")
    print(f"  World CNavMesh tiles : {n_world:,} ({len(nav_world):,} unique nav_idx)")
    print(f"  CNavMeshHeightMesh   : {n_yhm:,} ({len(yhm_idx):,} unique nav_idx)")
    print(f"  1:1 nav_idx pairing  : {'EXACT MATCH' if nav_world == yhm_idx else 'MISMATCH'}")
    print(f"  SVO total nodes      : {tot_nodes:,} across {tot_groups:,} SwissTable groups ({slots:,} slots, {100*tot_nodes/max(1,slots):.1f}% load)")
    print(f"  SVO dims dist        : {dict(sorted(dims_cnt.items()))}")
    print(f"  SwissTable groups    : {dict(sorted(ng_cnt.items()))}")
    print(f"  CNavMesh +0xB8 aux   : {tot_aux_b8:,} records ({tot_aux_b8//2:,} pairs) across {tiles_with_b8:,} tiles")


# ---------------------------------------------------------------------------
# Subcommand: export-obj
# ---------------------------------------------------------------------------

def write_box_obj(wf, v_base, box):
    x0, y0, z0, x1, y1, z1 = box
    pts = [
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    ]
    for x, y, z in pts:
        wf.write(f"v {x:.4f} {y:.4f} {z:.4f}\n")
    b = v_base
    faces = [
        (b, b+3, b+2, b+1), (b+4, b+5, b+6, b+7),
        (b, b+1, b+5, b+4), (b+2, b+3, b+7, b+6),
        (b, b+4, b+7, b+3), (b+1, b+2, b+6, b+5),
    ]
    for fa, fb, fc, fd in faces:
        wf.write(f"f {fa} {fb} {fc} {fd}\n")
    return v_base + 8, 6


def write_prism_obj(wf, v_base, xy_pts, z_min, z_max):
    n = len(xy_pts)
    if n < 3:
        return v_base, 0
    for x, y in xy_pts:
        wf.write(f"v {x:.4f} {y:.4f} {z_min:.4f}\n")
    for x, y in xy_pts:
        wf.write(f"v {x:.4f} {y:.4f} {z_max:.4f}\n")
    # Bottom, top, and side quads
    wf.write("f " + " ".join(str(v_base + k) for k in reversed(range(n))) + "\n")
    wf.write("f " + " ".join(str(v_base + n + k) for k in range(n)) + "\n")
    for k in range(n):
        kn = (k + 1) % n
        wf.write(f"f {v_base+k} {v_base+kn} {v_base+n+kn} {v_base+n+k}\n")
    return v_base + 2 * n, n + 2


def cmd_export_obj(args):
    yhm_off = int(args.yhm_offset, 0) if args.yhm_offset else None
    nav_off = int(args.nav_offset, 0) if args.nav_offset else None

    if args.grid:
        gx, gy = args.grid
        bid = int(args.build_id, 0) if args.build_id else None
        navs, yhms = find_pair_by_grid(args.rpf, gx, gy, build_id=bid)
        if yhms and yhm_off is None:
            yhm_off = yhms[0][0]
        if navs and nav_off is None:
            nav_off = navs[0][0]
    elif yhm_off is not None and nav_off is None and (args.include_aux or args.overlay_navmesh):
        with open(args.rpf, "rb") as f:
            yh = parse_yhm_header(read_rsc_virtual(f, yhm_off))
        if yh:
            m = find_matching_nav(args.rpf, yh["nav_idx"])
            if m:
                nav_off = m[0]
    elif nav_off is not None and yhm_off is None and not args.aux_only:
        with open(args.rpf, "rb") as f:
            nh = parse_navmesh_header(read_rsc_virtual(f, nav_off))
        if nh:
            m = find_matching_yhm(args.rpf, nh["nav_idx"])
            if m:
                yhm_off = m[0]

    if yhm_off is None and nav_off is None:
        print("Specify --grid GX GY, --yhm-offset 0x..., or --nav-offset 0x...", file=sys.stderr)
        sys.exit(1)

    v_base = 1
    tot_v = 0
    tot_f = 0

    with open(args.rpf, "rb") as rf, open(args.out, "w", encoding="utf-8") as wf:
        wf.write("# RAGE 9 CNavMeshHeightMesh (.yhm) & +0xB8 Obstacle Export (heightmesh_export.py)\n")

        # 1) Export .yhm heightmesh
        if yhm_off is not None and not args.aux_only:
            yhm = parse_yhm_full(read_rsc_virtual(rf, yhm_off))
            if yhm:
                h = yhm["header"]
                wf.write(f"g yhm_surface_0x{h['nav_idx']:05X}_g{h['grid_x']}_{h['grid_y']}\n")
                yhm_f = 0
                yhm_v0 = v_base
                for l in yhm["leaves"]:
                    if l["kind"] == 3:
                        if args.voxels:
                            v_base, df = write_box_obj(wf, v_base, l["box"])
                            yhm_f += df
                        else:
                            x0, y0, _, x1, y1, _ = l["box"]
                            zs = l["sub_z"]
                            wf.write(f"v {x0:.4f} {y0:.4f} {zs:.4f}\n")
                            wf.write(f"v {x1:.4f} {y0:.4f} {zs:.4f}\n")
                            wf.write(f"v {x1:.4f} {y1:.4f} {zs:.4f}\n")
                            wf.write(f"v {x0:.4f} {y1:.4f} {zs:.4f}\n")
                            wf.write(f"f {v_base} {v_base+1} {v_base+2} {v_base+3}\n")
                            v_base += 4
                            yhm_f += 1
                    elif l["kind"] == 0 and h["num_entries"] == 85:
                        # Water-only tile: flat quad at origin_z
                        x0, y0, z0, x1, y1, _ = l["box"]
                        wf.write(f"v {x0:.4f} {y0:.4f} {z0:.4f}\n")
                        wf.write(f"v {x1:.4f} {y0:.4f} {z0:.4f}\n")
                        wf.write(f"v {x1:.4f} {y1:.4f} {z0:.4f}\n")
                        wf.write(f"v {x0:.4f} {y1:.4f} {z0:.4f}\n")
                        wf.write(f"f {v_base} {v_base+1} {v_base+2} {v_base+3}\n")
                        v_base += 4
                        yhm_f += 1
                if args.include_air:
                    wf.write(f"g yhm_air_0x{h['nav_idx']:05X}\n")
                    for l in yhm["leaves"]:
                        if l["kind"] == 1:
                            v_base, df = write_box_obj(wf, v_base, l["box"])
                            yhm_f += df
                tot_v += (v_base - yhm_v0)
                tot_f += yhm_f
                print(f"Exported YHM @ 0x{yhm_off:09X} (g=({h['grid_x']},{h['grid_y']})): verts={v_base-yhm_v0:,}  faces={yhm_f:,}")

        # 2) Export +0xB8 obstacle prisms and/or CNavMesh overlay
        if nav_off is not None and (args.include_aux or args.aux_only or args.overlay_navmesh):
            nvirt = read_rsc_virtual(rf, nav_off)
            nm = parse_navmesh_geom(nvirt)
            if nm:
                h = nm["header"]
                if args.include_aux or args.aux_only:
                    recs = parse_aux_b8_records(nvirt, h)
                    aux_v0 = v_base
                    aux_f = 0
                    wf.write(f"g aux_b8_outer_0x{h['nav_idx']:05X}\n")
                    for r in recs:
                        if r["parity"] == 0:
                            v_base, df = write_prism_obj(wf, v_base, r["world_xy"], r["z_min"], r["z_max"])
                            aux_f += df
                    if args.include_inner_aux:
                        wf.write(f"g aux_b8_inner_0x{h['nav_idx']:05X}\n")
                        for r in recs:
                            if r["parity"] == 1:
                                v_base, df = write_prism_obj(wf, v_base, r["world_xy"], r["z_min"], r["z_max"])
                                aux_f += df
                    tot_v += (v_base - aux_v0)
                    tot_f += aux_f
                    print(f"Exported +0xB8 aux @ 0x{nav_off:09X}: pairs={len(recs)//2:,}  verts={v_base-aux_v0:,}  faces={aux_f:,}")

                if args.overlay_navmesh:
                    wf.write(f"g navmesh_0x{h['nav_idx']:05X}_g{h['grid_x']}_{h['grid_y']}\n")
                    nv_base = v_base
                    for x, y, z in nm["verts"]:
                        wf.write(f"v {x:.4f} {y:.4f} {z:.4f}\n")
                    v_base += len(nm["verts"])
                    nf = 0
                    for p in nm["polys"]:
                        if args.no_water and p["is_water"]:
                            continue
                        nv = p["num_verts"]
                        if nv < 3:
                            continue
                        fv = p["first_vidx"]
                        idxs = [nv_base + nm["vindices"][fv + k] for k in range(nv)]
                        wf.write("f " + " ".join(str(i) for i in idxs) + "\n")
                        nf += 1
                    tot_v += len(nm["verts"])
                    tot_f += nf
                    print(f"Exported CNavMesh overlay @ 0x{nav_off:09X}: verts={len(nm['verts']):,}  faces={nf:,}")

    print(f"\nWrote {args.out}: total_verts={tot_v:,}, total_faces={tot_f:,}")


def default_export_path(args) -> str:
    """D:\\GTA6-work\\heightmesh_export\\<archive>_{grid_GX_GY | yhm_<OFF> | nav_<OFF>}[_aux].obj"""
    parts = [os.path.splitext(os.path.basename(args.rpf))[0]]
    if args.grid:
        parts.append(f"grid_{args.grid[0]}_{args.grid[1]}")
    if args.yhm_offset:
        parts.append(f"yhm_{int(args.yhm_offset, 0):X}")
    if args.nav_offset:
        parts.append(f"nav_{int(args.nav_offset, 0):X}")
    if args.aux_only:
        parts.append("aux")
    return os.path.join(gta6_paths.default_out_dir(TOOL), "_".join(parts) + ".obj")


def resolve_paths(args) -> None:
    """Fill path defaults after parsing: archive under --game-dir, export-obj --out, read-only guard."""
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, DEFAULT_REL)
    if args.cmd == "export-obj":
        if not (args.grid or args.yhm_offset or args.nav_offset):
            return  # cmd_export_obj reports the missing selector
        if not args.out:
            args.out = default_export_path(args)
        gta6_paths.ensure_parent_dir(args.out, args.game_dir)


def main():
    ap = argparse.ArgumentParser(description="RAGE 9 CNavMeshHeightMesh (.yhm) & CNavMesh +0xB8 / Poly-Flag Tool")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rpf_help = gta6_paths.archive_help(DEFAULT_REL, "navmeshes.rpf")

    p_y = sub.add_parser("inspect-yhm", help="Inspect a CNavMeshHeightMesh (.yhm) tile")
    p_y.add_argument("rpf", nargs="?", help=rpf_help)
    p_y.add_argument("--offset", help="File offset of .yhm resource (hex or dec)")
    p_y.add_argument("--grid", nargs=2, type=int, metavar=("GX", "GY"), help="World grid coordinates")
    p_y.add_argument("--verify-navmesh", action="store_true", help="Compute Z residuals vs paired CNavMesh")
    gta6_paths.add_game_dir_arg(p_y, suppress=True)
    p_y.set_defaults(func=cmd_inspect_yhm)

    p_a = sub.add_parser("inspect-aux", help="Inspect CNavMesh +0xB8 96-byte dynamic obstacle records")
    p_a.add_argument("rpf", nargs="?", help=rpf_help)
    p_a.add_argument("--offset", help="File offset of CNavMesh resource")
    p_a.add_argument("--grid", nargs=2, type=int, metavar=("GX", "GY"), help="World grid coordinates")
    p_a.add_argument("--build-id", help="Optional build_id filter")
    p_a.add_argument("--limit", type=int, default=10, help="Max sample pairs to print")
    gta6_paths.add_game_dir_arg(p_a, suppress=True)
    p_a.set_defaults(func=cmd_inspect_aux)

    p_f = sub.add_parser("poly-flags", help="Analyze TNavMeshPoly +0x24 and +0x28 bitfields")
    p_f.add_argument("rpf", nargs="?", help=rpf_help)
    p_f.add_argument("--offset", help="Single CNavMesh file offset")
    p_f.add_argument("--grid", nargs=2, type=int, metavar=("GX", "GY"), help="Single world grid tile")
    p_f.add_argument("--sample", type=int, default=40, help="Number of diverse tiles to sample if no tile given")
    gta6_paths.add_game_dir_arg(p_f, suppress=True)
    p_f.set_defaults(func=cmd_poly_flags)

    p_s = sub.add_parser("stats", help="Full-archive scan of .yhm SVOs and +0xB8 obstacle totals")
    p_s.add_argument("rpf", nargs="?", help=rpf_help)
    gta6_paths.add_game_dir_arg(p_s, suppress=True)
    p_s.set_defaults(func=cmd_stats)

    p_e = sub.add_parser("export-obj", help="Export .yhm heightmesh and/or +0xB8 obstacles to Wavefront .obj")
    p_e.add_argument("rpf", nargs="?", help=rpf_help)
    p_e.add_argument("-o", "--out", default=None, metavar="PATH",
                     help="Output .obj path (default: "
                          + gta6_paths.default_out_dir(TOOL, "<archive>_<grid_GX_GY|yhm_OFF|nav_OFF>.obj") + ")")
    p_e.add_argument("--grid", nargs=2, type=int, metavar=("GX", "GY"), help="World grid coordinates")
    p_e.add_argument("--yhm-offset", help="Direct .yhm file offset")
    p_e.add_argument("--nav-offset", help="Direct CNavMesh file offset")
    p_e.add_argument("--build-id", help="Optional CNavMesh build_id filter")
    p_e.add_argument("--voxels", action="store_true", help="Export 3D 4m voxel cubes instead of surface quads")
    p_e.add_argument("--include-air", action="store_true", help="Also export b0==1 air-clearance voxels")
    p_e.add_argument("--include-aux", action="store_true", help="Include +0xB8 outer 8-gon obstacle prisms")
    p_e.add_argument("--include-inner-aux", action="store_true", help="Also include +0xB8 inner 4-gon OBB prisms")
    p_e.add_argument("--aux-only", action="store_true", help="Export only +0xB8 obstacles (skip .yhm)")
    p_e.add_argument("--overlay-navmesh", action="store_true", help="Overlay paired CNavMesh polygons")
    p_e.add_argument("--no-water", action="store_true", help="Exclude water polygons from navmesh overlay")
    gta6_paths.add_game_dir_arg(p_e, suppress=True)
    p_e.set_defaults(func=cmd_export_obj)

    args = ap.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
