#!/usr/bin/env python3
"""
navmesh_export.py - RAGE 9 CNavMesh (0x00010015) Inspector, World Grid Surveyor & OBJ Exporter

Standalone Python 3 (stdlib only) tool for GTA VI / RAGE 9 navmeshes.rpf archives.

Subcommands:
  inspect     Detailed header, CSplitArray, TNavMeshPoly, TAdjPoly, CSpecialLinkInfo,
              0xB8 obstacle/cover records, and CNavMeshQuadTree dump for a tile.
  export-obj  Export one or more CNavMesh tiles (by file offset, grid (x,y), grid rect,
              or the global flags=0x45 mesh) to a world-space Wavefront .obj file,
              verifying dequantized vertices against CNavMeshQuadTree root AABB.
  grid-stats  Fast streaming scan of navmeshes.rpf (~7-10s for 6.71 GB) reporting
              archive counts, flags/build_id distributions, americas world bounds,
              totals, and an ASCII density/terrain minimap of the 512x512 grid.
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

TOOL = "navmesh_export"
DEFAULT_REL = "navmeshes.rpf"


NAVMESH_VERSION_RAGE9 = 0x00010015
TILE_SIZE_M = 128.0
GRID_DIM = 512
GRID_ORIGIN = 256  # world_min = (grid - 256) * 128.0

# CNavMesh.flags bitmask
FLAG_COMPRESSED_VERTS = 0x01
FLAG_HAS_SPECIAL_LINKS = 0x02
FLAG_IS_DYNAMIC = 0x04
FLAG_HAS_WATER = 0x08
FLAG_IS_HIERARCHICAL = 0x40

# CSpecialLinkInfo link type ((flags >> 20) & 0xF)
SPECIAL_LINK_TYPES = {
    1: "LADDER_OR_CLIMB_1",
    2: "LADDER_OR_CLIMB_2",
    3: "CLIMB_OVER_VAULT",
    4: "CLIMB_UP",
    5: "DROP_DOWN",
    6: "JUMP_GAP",
}


def align16(n: int) -> int:
    return (n + 15) & ~15


def is_virt_ptr(p: int) -> bool:
    return (p >> 28) == 5 and (p >> 32) == 0


def grid_to_world_min(gx: int, gy: int):
    return (gx - GRID_ORIGIN) * TILE_SIZE_M, (gy - GRID_ORIGIN) * TILE_SIZE_M


def decode_nav_idx(nav_idx: int):
    return nav_idx & 0x1FF, (nav_idx >> 9) & 0x1FF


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


def read_split_array_info(virt: bytes, ptr: int):
    """Parse a 0x30-byte CSplitArray descriptor."""
    if not is_virt_ptr(ptr):
        return None
    off = ptr & 0x0FFFFFFF
    if off + 0x30 > len(virt):
        return None
    type_tag, total_cnt, _ = struct.unpack_from("<QII", virt, off)
    chunks_ptr, starts_ptr = struct.unpack_from("<QQ", virt, off + 0x10)
    chunk_cnt = struct.unpack_from("<I", virt, off + 0x20)[0]
    if not is_virt_ptr(chunks_ptr) or not is_virt_ptr(starts_ptr):
        return None
    co = chunks_ptr & 0x0FFFFFFF
    so = starts_ptr & 0x0FFFFFFF
    chunks = []
    for i in range(chunk_cnt):
        cptr, ccnt, _ = struct.unpack_from("<QII", virt, co + i * 16)
        start_idx = struct.unpack_from("<I", virt, so + i * 4)[0]
        chunks.append((cptr & 0x0FFFFFFF, ccnt, start_idx))
    return {
        "offset": off,
        "type_tag": type_tag,
        "total_count": total_cnt,
        "chunk_count": chunk_cnt,
        "chunks": chunks,
    }


def read_split_array_bytes(virt: bytes, ptr: int, elem_size: int):
    info = read_split_array_info(virt, ptr)
    if not info:
        return b"", 0
    out = bytearray()
    for c_off, ccnt, _ in info["chunks"]:
        out.extend(virt[c_off : c_off + ccnt * elem_size])
    return bytes(out), info["total_count"]


def parse_navmesh_header(hdr: bytes):
    """Parse the 240-byte (0xF0) CNavMesh header from decompressed virtual bytes."""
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
    num_d0, num_slinks, num_slink_idx, num_b8 = struct.unpack_from("<4I", hdr, 0xD0)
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
        "p_uncompressed_verts": p_uverts,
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


def parse_navmesh_full(virt: bytes):
    """Fully parse a CNavMesh virtual segment including geometry, adjacency, links, and quadtree."""
    hdr = parse_navmesh_header(virt)
    if not hdr:
        return None

    # Root quadtree AABB (provides exact z_min and origin for both world & dynamic meshes)
    tree_min = (0.0, 0.0, 0.0)
    tree_max = hdr["extents"]
    tree_short_mm = (0, 0, 0, 0, 0, 0)
    if is_virt_ptr(hdr["p_sector_tree"]):
        to = hdr["p_sector_tree"] & 0x0FFFFFFF
        if to + 0x30 <= len(virt):
            tree_min = struct.unpack_from("<3f", virt, to)
            tree_max = struct.unpack_from("<3f", virt, to + 0x10)
            tree_short_mm = struct.unpack_from("<6h", virt, to + 0x20)

    ext = hdr["extents"]
    ox, oy, oz = tree_min

    # Dequantize vertices: world = origin + (u16 / 65535.0) * extents
    verts_raw, _ = read_split_array_bytes(virt, hdr["p_compressed_verts"], 6)
    inv65535 = 1.0 / 65535.0
    sx, sy, sz = ext[0] * inv65535, ext[1] * inv65535, ext[2] * inv65535
    verts = [
        (ox + qx * sx, oy + qy * sy, oz + qz * sz)
        for qx, qy, qz in struct.iter_unpack("<3H", verts_raw)
    ]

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
        nverts = f1 & 0xF
        first_vi = (f1 >> 4) & 0x0FFFFFFF
        polys.append({
            "nav_idx": nidx,
            "num_verts": nverts,
            "first_vidx": first_vi,
            "flags0": f2,
            "is_water": bool(f2 & 0x80),
            "short_minmax": mm,
            "flags1": u18,
            "flags2": u1a,
            "centroid_xy": (u1c & 0xFF, u1c >> 8),
            "num_special_links": u20 & 0x3F,
            "first_special_link_idx": (u20 >> 6) & 0xFFFF,
            "u20_hi": u20 >> 22,
            "u24": u24,
            "u28": u28,
        })

    adj_raw, _ = read_split_array_bytes(virt, hdr["p_adj_polys"], 12)
    adj_polys = list(struct.iter_unpack("<IHBB I", adj_raw))

    # Special links (32 bytes each at p_special_links)
    special_links = []
    if is_virt_ptr(hdr["p_special_links"]) and hdr["num_special_links"] > 0:
        ao = hdr["p_special_links"] & 0x0FFFFFFF
        for i in range(hdr["num_special_links"]):
            eo = ao + i * 32
            if eo + 32 > len(virt):
                break
            x1, y1, z1, x2, y2, z2, fp, tp, fn, tn, flg, extra = struct.unpack_from("<6HHHIIII", virt, eo)
            p1 = (ox + x1 * sx, oy + y1 * sy, oz + z1 * sz)
            # If to_navmesh differs, target XY is in neighbor tile space
            if tn == hdr["nav_idx"] or hdr["is_dynamic"]:
                p2 = (ox + x2 * sx, oy + y2 * sy, oz + z2 * sz)
            else:
                ngx, ngy = decode_nav_idx(tn)
                nox, noy = grid_to_world_min(ngx, ngy)
                p2 = (nox + x2 * sx, noy + y2 * sy, oz + z2 * sz)
            special_links.append({
                "p1": p1,
                "p2": p2,
                "from_poly": fp,
                "to_poly": tp,
                "from_nav": fn,
                "to_nav": tn,
                "flags": flg,
                "link_type": (flg >> 20) & 0xF,
                "extra": extra,
            })

    # Quadtree summary
    qt_nodes = 0
    qt_leaves = 0
    qt_max_depth = 0
    qt_leaf_poly_refs = 0
    if is_virt_ptr(hdr["p_sector_tree"]):
        stack = [(hdr["p_sector_tree"], 0)]
        while stack:
            ptr, depth = stack.pop()
            o = ptr & 0x0FFFFFFF
            if o + 0x60 > len(virt):
                continue
            qt_nodes += 1
            if depth > qt_max_depth:
                qt_max_depth = depth
            ld = struct.unpack_from("<Q", virt, o + 0x2C)[0]
            if is_virt_ptr(ld):
                qt_leaves += 1
                lo = ld & 0x0FFFFFFF
                if lo + 0x20 <= len(virt):
                    qt_leaf_poly_refs += struct.unpack_from("<H", virt, lo + 0x18)[0]
            else:
                for ci in range(4):
                    cp = struct.unpack_from("<Q", virt, o + 0x34 + ci * 8)[0]
                    if is_virt_ptr(cp):
                        stack.append((cp, depth + 1))

    return {
        "header": hdr,
        "tree_min": tree_min,
        "tree_max": tree_max,
        "tree_short_mm": tree_short_mm,
        "verts": verts,
        "vindices": vindices,
        "polys": polys,
        "adj_polys": adj_polys,
        "special_links": special_links,
        "quadtree": {
            "nodes": qt_nodes,
            "leaves": qt_leaves,
            "max_depth": qt_max_depth,
            "leaf_poly_refs": qt_leaf_poly_refs,
        },
    }


def scan_archive_headers(rpf_path: str):
    """Fast streaming scan of navmeshes.rpf yielding (kind, offset, header_dict_or_None).

    Only decompresses the first 240 bytes of each 0x1000-aligned RSC resource,
    scanning the full 6.71 GB archive in ~7-10 seconds.
    """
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
                            # Check for paired CNavMeshHeightMesh (version == 8 at +0x10, 128 at +0x28..0x30)
                            vt, pmap = struct.unpack_from("<QQ", hdr, 0)
                            if vt == 0 and is_virt_ptr(pmap):
                                yield ("HEIGHTMESH_OR_OTHER", abs_off, None)
                idx = buf.find(pat, idx + 0x1000 - (idx & 0xFFF), scan_end)
            pos += chunk_sz


def find_tile_offsets(rpf_path: str, targets=None, grid_rect=None, find_global=False, build_id=None):
    """Locate CNavMesh file offsets matching target (gx, gy) set, rect, or global mesh."""
    matches = []
    target_set = set(targets) if targets else None
    for kind, off, nav in scan_archive_headers(rpf_path):
        if kind != "NAVMESH":
            continue
        if build_id is not None and nav["build_id"] != build_id:
            continue
        if find_global and nav["is_global"]:
            matches.append((off, nav))
            break
        if not nav["is_world_tile"]:
            continue
        gx, gy = nav["grid_x"], nav["grid_y"]
        if target_set is not None and (gx, gy) in target_set:
            matches.append((off, nav))
        elif grid_rect is not None:
            x0, y0, x1, y1 = grid_rect
            if x0 <= gx <= x1 and y0 <= gy <= y1:
                matches.append((off, nav))
    return matches


# ---------------------------------------------------------------------------
# Subcommand: inspect
# ---------------------------------------------------------------------------

def cmd_inspect(args):
    offset = None
    if args.offset is not None:
        offset = int(args.offset, 0)
    elif args.grid is not None:
        gx, gy = args.grid
        bid = int(args.build_id, 0) if args.build_id else None
        matches = find_tile_offsets(args.rpf, targets=[(gx, gy)], build_id=bid)
        if not matches:
            print(f"No CNavMesh tile found at grid ({gx}, {gy})", file=sys.stderr)
            sys.exit(1)
        if len(matches) > 1:
            print(f"Found {len(matches)} tiles at grid ({gx}, {gy}); inspecting first (use --offset or --build-id to select):")
            for m_off, m_nav in matches:
                print(f"  @ 0x{m_off:09X}  build_id=0x{m_nav['build_id']:08X}  flags=0x{m_nav['flags']:02X}  v={m_nav['num_verts']:,}  p={m_nav['num_polys']:,}")
        offset = matches[0][0]
    elif args.global_mesh:
        matches = find_tile_offsets(args.rpf, find_global=True)
        if not matches:
            print("Global flags=0x45 navmesh not found.", file=sys.stderr)
            sys.exit(1)
        offset = matches[0][0]
    else:
        print("Specify --offset 0x..., --grid GX GY, or --global-mesh", file=sys.stderr)
        sys.exit(1)

    with open(args.rpf, "rb") as f:
        virt = read_rsc_virtual(f, offset)
    if not virt:
        print(f"Failed to decompress RSC virtual segment at 0x{offset:X}", file=sys.stderr)
        sys.exit(1)

    mesh = parse_navmesh_full(virt)
    if not mesh:
        print(f"Resource at 0x{offset:X} is not a CNavMesh (0x00010015).", file=sys.stderr)
        sys.exit(1)

    h = mesh["header"]
    tmin, tmax = mesh["tree_min"], mesh["tree_max"]
    print(f"=== CNavMesh @ 0x{offset:09X} (virt={len(virt):,} B) ===")
    print(f"  version          : 0x{h['version']:08X} (1.{h['version'] & 0xFFFF})")
    flag_names = []
    if h["flags"] & FLAG_COMPRESSED_VERTS: flag_names.append("COMPRESSED_VERTS")
    if h["flags"] & FLAG_HAS_SPECIAL_LINKS: flag_names.append("HAS_SPECIAL_LINKS")
    if h["flags"] & FLAG_IS_DYNAMIC: flag_names.append("IS_DYNAMIC")
    if h["flags"] & FLAG_HAS_WATER: flag_names.append("HAS_WATER")
    if h["flags"] & FLAG_IS_HIERARCHICAL: flag_names.append("IS_HIERARCHICAL")
    print(f"  flags            : 0x{h['flags']:02X} ({' | '.join(flag_names)})")
    print(f"  build_id         : 0x{h['build_id']:08X}")
    if h["is_world_tile"]:
        wx, wy = grid_to_world_min(h["grid_x"], h["grid_y"])
        print(f"  navmesh_index    : 0x{h['nav_idx']:05X} -> grid=({h['grid_x']}, {h['grid_y']}) -> world_min=({wx:.1f}, {wy:.1f})")
    else:
        print(f"  navmesh_index    : 0x{h['nav_idx']:05X} ({'GLOBAL' if h['is_global'] else 'DYNAMIC'})")
    print(f"  aabb_extents     : ({h['extents'][0]:.4f}, {h['extents'][1]:.4f}, {h['extents'][2]:.4f})")
    print(f"  quadtree_aabb    : ({tmin[0]:.3f}, {tmin[1]:.3f}, {tmin[2]:.3f}) .. ({tmax[0]:.3f}, {tmax[1]:.3f}, {tmax[2]:.3f})")
    print(f"  tree_short_mm    : {mesh['tree_short_mm']}")
    print(f"  counts           : verts={h['num_verts']:,}  polys={h['num_polys']:,}  adj={h['adj_poly_count']:,}  special_links={h['num_special_links']:,}  link_indices={h['num_special_link_indices']:,}  aux_b8={h['num_aux_b8']:,}")
    print(f"  total_mem_size   : {h['mem_size']:,} B (0x{h['mem_size']:X})")

    # CSplitArray breakdown
    print("\n--- CSplitArray Storage ---")
    for label, ptr, esz in [
        ("compressed_verts", h["p_compressed_verts"], 6),
        ("vertex_indices", h["p_vertex_indices"], 2),
        ("adj_polys", h["p_adj_polys"], 12),
        ("polys", h["p_polys"], 44),
    ]:
        info = read_split_array_info(virt, ptr)
        if info:
            ch_s = ", ".join(f"0x{o:X}[{c}]@{s}" for o, c, s in info["chunks"][:4])
            if len(info["chunks"]) > 4:
                ch_s += f", ... (+{len(info['chunks']) - 4} chunks)"
            print(f"  {label:<18s}: total={info['total_count']:6,d}  elem={esz:2d}B  chunks={info['chunk_count']:2d}  [{ch_s}]")

    # Verify vertices against QuadTree root AABB
    verts = mesh["verts"]
    if verts:
        vx = [v[0] for v in verts]; vy = [v[1] for v in verts]; vz = [v[2] for v in verts]
        eps = 1e-3
        inside = (
            min(vx) >= tmin[0] - eps and max(vx) <= tmax[0] + eps
            and min(vy) >= tmin[1] - eps and max(vy) <= tmax[1] + eps
            and min(vz) >= tmin[2] - eps and max(vz) <= tmax[2] + eps
        )
        print(f"\n--- Vertex AABB Verification ---")
        print(f"  dequantized_aabb : ({min(vx):.3f}, {min(vy):.3f}, {min(vz):.3f}) .. ({max(vx):.3f}, {max(vy):.3f}, {max(vz):.3f})")
        print(f"  inside_tree_aabb : {'PASS' if inside else 'FAIL'}")

    # Polygon summary
    polys = mesh["polys"]
    water_cnt = sum(1 for p in polys if p["is_water"])
    v_hist = Counter(p["num_verts"] for p in polys)
    print(f"\n--- Polygons ({len(polys):,}) ---")
    print(f"  water_polys      : {water_cnt:,} ({100.0 * water_cnt / max(1, len(polys)):.1f}%)")
    print(f"  verts_per_poly   : {dict(sorted(v_hist.items()))}")
    for i, p in enumerate(polys[: args.limit]):
        print(
            f"  poly[{i:4d}]: nverts={p['num_verts']}  first={p['first_vidx']:5d}  "
            f"f0=0x{p['flags0']:02X}({'W' if p['is_water'] else 'L'})  "
            f"f1=0x{p['flags1']:04X}  f2=0x{p['flags2']:04X}  "
            f"sl={p['num_special_links']}@{p['first_special_link_idx']}  mm={p['short_minmax']}"
        )

    # Adjacency summary
    adj = mesh["adj_polys"]
    same_tile = sum(1 for a in adj if a[0] == h["nav_idx"] and a[1] != 0xFFFF)
    no_adj = sum(1 for a in adj if a[0] == 0xFFFFFFFF or a[1] == 0xFFFF)
    bnd_edges = sum(1 for a in adj if a[4] & 0x20)
    u2_dist = Counter(a[4] for a in adj)
    print(f"\n--- Adjacency Edges ({len(adj):,}) ---")
    print(f"  same_tile={same_tile:,}  no_adj={no_adj:,}  tile_boundary={bnd_edges:,}")
    print(f"  edge_flags dist  : { {hex(k): c for k, c in sorted(u2_dist.items())} }")

    # Special links summary
    slinks = mesh["special_links"]
    if slinks:
        lt_dist = Counter(s["link_type"] for s in slinks)
        print(f"\n--- Special Links ({len(slinks):,}) ---")
        for lt, cnt in sorted(lt_dist.items()):
            print(f"  type {lt} ({SPECIAL_LINK_TYPES.get(lt, 'UNKNOWN'):<18s}): {cnt:,}")
        for i, s in enumerate(slinks[: args.limit]):
            p1, p2 = s["p1"], s["p2"]
            print(
                f"  link[{i:4d}]: type={s['link_type']} ({SPECIAL_LINK_TYPES.get(s['link_type'], '?')})  "
                f"poly {s['from_poly']}->{s['to_poly']}  "
                f"({p1[0]:.2f},{p1[1]:.2f},{p1[2]:.2f}) -> ({p2[0]:.2f},{p2[1]:.2f},{p2[2]:.2f})  dz={p2[2]-p1[2]:+.2f}m"
            )

    # QuadTree summary
    qt = mesh["quadtree"]
    print(f"\n--- CNavMeshQuadTree ---")
    print(f"  nodes={qt['nodes']}  leaves={qt['leaves']}  max_depth={qt['max_depth']}  leaf_poly_refs={qt['leaf_poly_refs']:,}")


# ---------------------------------------------------------------------------
# Subcommand: export-obj
# ---------------------------------------------------------------------------

def cmd_export_obj(args):
    offsets = []
    if args.offset:
        offsets = [int(o, 0) for o in args.offset]
    elif args.grid:
        gx, gy = args.grid
        bid = int(args.build_id, 0) if args.build_id else None
        matches = find_tile_offsets(args.rpf, targets=[(gx, gy)], build_id=bid)
        if not matches:
            print(f"No tile found at grid ({gx}, {gy})", file=sys.stderr)
            sys.exit(1)
        offsets = [matches[0][0]]
    elif args.grid_rect:
        bid = int(args.build_id, 0) if args.build_id else 0x09090516
        matches = find_tile_offsets(args.rpf, grid_rect=tuple(args.grid_rect), build_id=bid)
        if not matches:
            print(f"No tiles found in rect {args.grid_rect}", file=sys.stderr)
            sys.exit(1)
        offsets = [m[0] for m in matches]
    elif args.global_mesh:
        matches = find_tile_offsets(args.rpf, find_global=True)
        if not matches:
            print("Global flags=0x45 navmesh not found.", file=sys.stderr)
            sys.exit(1)
        offsets = [matches[0][0]]
    else:
        print("Specify --offset, --grid, --grid-rect, or --global-mesh", file=sys.stderr)
        sys.exit(1)

    total_v = 0
    total_f = 0
    v_base = 1
    all_ok = True

    with open(args.rpf, "rb") as rf, open(args.out, "w", encoding="utf-8") as wf:
        wf.write("# RAGE 9 CNavMesh world-space export (navmesh_export.py)\n")
        for off in offsets:
            virt = read_rsc_virtual(rf, off)
            mesh = parse_navmesh_full(virt)
            if not mesh:
                print(f"Skipping 0x{off:X}: not a valid CNavMesh", file=sys.stderr)
                continue
            h = mesh["header"]
            verts = mesh["verts"]
            vidx = mesh["vindices"]
            polys = mesh["polys"]
            tmin, tmax = mesh["tree_min"], mesh["tree_max"]

            # Verify dequantized AABB against QuadTree root
            if verts:
                eps = 1e-3
                min_x = min(v[0] for v in verts); max_x = max(v[0] for v in verts)
                min_y = min(v[1] for v in verts); max_y = max(v[1] for v in verts)
                min_z = min(v[2] for v in verts); max_z = max(v[2] for v in verts)
                ok = (
                    min_x >= tmin[0] - eps and max_x <= tmax[0] + eps
                    and min_y >= tmin[1] - eps and max_y <= tmax[1] + eps
                    and min_z >= tmin[2] - eps and max_z <= tmax[2] + eps
                )
                if not ok:
                    all_ok = False
                    print(f"WARNING: Tile 0x{off:X} vertices exceed QuadTree AABB!", file=sys.stderr)

            gname = f"nav_0x{h['nav_idx']:05X}_g{h['grid_x']}_{h['grid_y']}" if h["is_world_tile"] else f"nav_0x{off:X}"
            wf.write(f"g {gname}\n")
            for x, y, z in verts:
                wf.write(f"v {x:.4f} {y:.4f} {z:.4f}\n")
            face_cnt = 0
            for p in polys:
                if args.no_water and p["is_water"]:
                    continue
                nv = p["num_verts"]
                if nv < 3:
                    continue
                fv = p["first_vidx"]
                idxs = [v_base + vidx[fv + k] for k in range(nv)]
                wf.write("f " + " ".join(str(i) for i in idxs) + "\n")
                face_cnt += 1
            v_base += len(verts)
            total_v += len(verts)
            total_f += face_cnt
            print(
                f"Exported {gname} @ 0x{off:09X}: verts={len(verts):,}  faces={face_cnt:,}  "
                f"AABB=({tmin[0]:.1f},{tmin[1]:.1f},{tmin[2]:.1f})..({tmax[0]:.1f},{tmax[1]:.1f},{tmax[2]:.1f})"
            )

    print(f"\nWrote {args.out}: {len(offsets)} tile(s), {total_v:,} vertices, {total_f:,} faces, AABB_check={'PASS' if all_ok else 'FAIL'}")


# ---------------------------------------------------------------------------
# Subcommand: grid-stats
# ---------------------------------------------------------------------------

def render_ascii_map(grid_cells, min_gx, max_gx, min_gy, max_gy, cols=72, rows=36):
    """Render an ASCII terrain/density minimap of the populated americas grid (North = top)."""
    span_x = max_gx - min_gx + 1
    span_y = max_gy - min_gy + 1
    lines = []
    for r in range(rows):
        # Top row = max_gy (North), bottom row = min_gy (South)
        y1 = max_gy - int(r * span_y / rows)
        y0 = max_gy - int((r + 1) * span_y / rows)
        row_chars = []
        for c in range(cols):
            x0 = min_gx + int(c * span_x / cols)
            x1 = min_gx + int((c + 1) * span_x / cols)
            cell_count = 0
            land_polys = 0
            has_land = False
            has_water = False
            for gy in range(max(min_gy, y0), min(max_gy, y1) + 1):
                for gx in range(max(min_gx, x0), min(max_gx, x1) + 1):
                    info = grid_cells.get((gx, gy))
                    if info:
                        cell_count += 1
                        _, np, fl = info
                        if fl & FLAG_HAS_SPECIAL_LINKS:
                            has_land = True
                            land_polys += np
                        elif fl & FLAG_HAS_WATER:
                            has_water = True
                        else:
                            has_land = True
                            land_polys += np
            if cell_count == 0:
                ch = " "
            elif not has_land and has_water:
                ch = "~"
            else:
                avg_p = land_polys / cell_count
                if avg_p >= 12000:
                    ch = "@"
                elif avg_p >= 6000:
                    ch = "#"
                elif avg_p >= 2500:
                    ch = "+"
                else:
                    ch = "."
            row_chars.append(ch)
        wy = (y1 - GRID_ORIGIN) * TILE_SIZE_M / 1000.0
        lines.append(f"{wy:+6.1f}km |{''.join(row_chars)}|")
    return lines


def cmd_grid_stats(args):
    t0 = time.time()
    fsize = os.path.getsize(args.rpf)
    n_0drp = 0
    n_nav = 0
    n_world = 0
    n_dynamic = 0
    n_global = 0
    n_other = 0

    versions = Counter()
    flags_cnt = Counter()
    build_ids = Counter()
    grid_cells = {}  # (gx, gy) -> (verts, polys, flags)

    tot_verts = 0
    tot_polys = 0
    tot_adj = 0
    tot_slinks = 0
    tot_slink_idx = 0
    tot_aux_b8 = 0
    tot_mem = 0

    for kind, off, nav in scan_archive_headers(args.rpf):
        if kind == "0DRP":
            n_0drp += 1
        elif kind == "HEIGHTMESH_OR_OTHER":
            n_other += 1
        elif kind == "NAVMESH":
            n_nav += 1
            versions[nav["version"]] += 1
            flags_cnt[nav["flags"]] += 1
            build_ids[nav["build_id"]] += 1
            tot_verts += nav["num_verts"]
            tot_polys += nav["num_polys"]
            tot_adj += nav["adj_poly_count"]
            tot_slinks += nav["num_special_links"]
            tot_slink_idx += nav["num_special_link_indices"]
            tot_aux_b8 += nav["num_aux_b8"]
            tot_mem += nav["mem_size"]
            if nav["is_global"]:
                n_global += 1
            elif nav["is_dynamic"]:
                n_dynamic += 1
            elif nav["is_world_tile"]:
                n_world += 1
                key = (nav["grid_x"], nav["grid_y"])
                # Prefer primary world build (0x09090516) or highest poly count for minimap
                prev = grid_cells.get(key)
                if prev is None or nav["build_id"] == 0x09090516:
                    grid_cells[key] = (nav["num_verts"], nav["num_polys"], nav["flags"])

    dt = time.time() - t0
    print(f"Scanned {args.rpf} ({fsize / 1e9:.2f} GB) in {dt:.2f}s")
    print(f"  0DRP metadata      : {n_0drp:,}")
    print(f"  CNavMesh total     : {n_nav:,}  (world={n_world:,}, unique_cells={len(grid_cells):,}, dynamic={n_dynamic:,}, global={n_global:,})")
    print(f"  Paired heightmesh  : {n_other:,}")
    print(f"  Versions           : { {hex(k): v for k, v in versions.items()} }")
    print(f"  Flags              : { {hex(k): v for k, v in sorted(flags_cnt.items())} }")
    print(f"  Build IDs          : { {hex(k): v for k, v in build_ids.most_common(10)} }")
    print(f"  Total vertices     : {tot_verts:,}")
    print(f"  Total polygons     : {tot_polys:,}")
    print(f"  Total adj edges    : {tot_adj:,}")
    print(f"  Total special links: {tot_slinks:,}  (index refs: {tot_slink_idx:,})")
    print(f"  Total aux 0xB8 rec : {tot_aux_b8:,}")
    print(f"  Uncompressed mem   : {tot_mem / (1024**3):.2f} GiB ({tot_mem:,} B)")

    if grid_cells:
        gxs = [k[0] for k in grid_cells]
        gys = [k[1] for k in grid_cells]
        min_gx, max_gx = min(gxs), max(gxs)
        min_gy, max_gy = min(gys), max(gys)
        wx0, wy0 = grid_to_world_min(min_gx, min_gy)
        wx1, wy1 = grid_to_world_min(max_gx + 1, max_gy + 1)
        area_km2 = len(grid_cells) * (TILE_SIZE_M * TILE_SIZE_M) / 1e6
        print(f"\n=== Americas 512x512 World Grid Bounds ===")
        print(f"  Grid X : [{min_gx}, {max_gx}] ({max_gx - min_gx + 1} tiles) -> [{wx0:+.0f} m, {wx1:+.0f} m] ({(wx1 - wx0)/1000:.3f} km)")
        print(f"  Grid Y : [{min_gy}, {max_gy}] ({max_gy - min_gy + 1} tiles) -> [{wy0:+.0f} m, {wy1:+.0f} m] ({(wy1 - wy0)/1000:.3f} km)")
        print(f"  Populated area : {len(grid_cells):,} tiles = {area_km2:.2f} km^2")

        print(f"\n=== Americas NavMesh Minimap (North=Top, ~ water, . sparse, + medium, # dense, @ urban) ===")
        for line in render_ascii_map(grid_cells, min_gx, max_gx, min_gy, max_gy, cols=args.cols, rows=args.rows):
            print(line)
        print(f"         |{wx0/1000:+.1f}km{' ' * max(1, args.cols - 14)}{wx1/1000:+.1f}km|")


def default_export_path(args) -> str:
    """D:\\GTA6-work\\navmesh_export\\<archive>_{<OFF>[_<OFF>...] | grid_GX_GY | rect_X0_Y0_X1_Y1 | global}.obj"""
    parts = [os.path.splitext(os.path.basename(args.rpf))[0]]
    if args.offset:
        offs = [f"{int(o, 0):X}" for o in args.offset]
        parts += offs if len(offs) <= 4 else [offs[0], f"n{len(offs)}"]
    elif args.grid:
        parts.append(f"grid_{args.grid[0]}_{args.grid[1]}")
    elif args.grid_rect:
        parts.append("rect_" + "_".join(str(v) for v in args.grid_rect))
    elif args.global_mesh:
        parts.append("global")
    if args.no_water:
        parts.append("nowater")
    return os.path.join(gta6_paths.default_out_dir(TOOL), "_".join(parts) + ".obj")


def resolve_paths(args) -> None:
    """Fill path defaults after parsing: archive under --game-dir, export-obj --out, read-only guard."""
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, DEFAULT_REL)
    if args.cmd == "export-obj":
        if not (args.offset or args.grid or args.grid_rect or args.global_mesh):
            return  # cmd_export_obj reports the missing selector
        if not args.out:
            args.out = default_export_path(args)
        gta6_paths.ensure_parent_dir(args.out, args.game_dir)


def main():
    ap = argparse.ArgumentParser(description="RAGE 9 CNavMesh (0x00010015) Inspector, Grid Surveyor & OBJ Exporter")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rpf_help = gta6_paths.archive_help(DEFAULT_REL, "navmeshes.rpf")

    p_ins = sub.add_parser("inspect", help="Inspect a CNavMesh tile in detail")
    p_ins.add_argument("rpf", nargs="?", help=rpf_help)
    p_ins.add_argument("--offset", help="File offset in hex or decimal (e.g. 0x03C097000)")
    p_ins.add_argument("--grid", nargs=2, type=int, metavar=("GX", "GY"), help="World grid coordinates (0..511)")
    p_ins.add_argument("--global-mesh", action="store_true", help="Inspect the global flags=0x45 navmesh")
    p_ins.add_argument("--build-id", help="Optional build_id filter (e.g. 0x09090516)")
    p_ins.add_argument("--limit", type=int, default=8, help="Max sample polys/links to print")
    gta6_paths.add_game_dir_arg(p_ins, suppress=True)
    p_ins.set_defaults(func=cmd_inspect)

    p_exp = sub.add_parser("export-obj", help="Export one or more CNavMesh tiles to world-space Wavefront .obj")
    p_exp.add_argument("rpf", nargs="?", help=rpf_help)
    p_exp.add_argument("-o", "--out", default=None, metavar="PATH",
                       help="Output .obj path (default: "
                            + gta6_paths.default_out_dir(TOOL, "<archive>_<OFFSETS|grid_GX_GY|rect_...|global>.obj") + ")")
    p_exp.add_argument("--offset", nargs="+", help="One or more file offsets (e.g. 0x03C097000)")
    p_exp.add_argument("--grid", nargs=2, type=int, metavar=("GX", "GY"), help="Single world grid tile")
    p_exp.add_argument("--grid-rect", nargs=4, type=int, metavar=("X0", "Y0", "X1", "Y1"), help="Grid rectangle inclusive")
    p_exp.add_argument("--global-mesh", action="store_true", help="Export the global flags=0x45 navmesh")
    p_exp.add_argument("--build-id", help="Optional build_id filter (default 0x09090516 for rect)")
    p_exp.add_argument("--no-water", action="store_true", help="Exclude water polygons (flags0 & 0x80)")
    gta6_paths.add_game_dir_arg(p_exp, suppress=True)
    p_exp.set_defaults(func=cmd_export_obj)

    p_gs = sub.add_parser("grid-stats", help="Scan full navmeshes.rpf and print grid statistics + ASCII minimap")
    p_gs.add_argument("rpf", nargs="?", help=rpf_help)
    p_gs.add_argument("--cols", type=int, default=68, help="ASCII map width in columns")
    p_gs.add_argument("--rows", type=int, default=36, help="ASCII map height in rows")
    gta6_paths.add_game_dir_arg(p_gs, suppress=True)
    p_gs.set_defaults(func=cmd_grid_stats)

    args = ap.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
