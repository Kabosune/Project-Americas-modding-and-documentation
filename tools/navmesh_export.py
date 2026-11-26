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
  verify      Re-runnable checks behind docs/navmesh_rage9.md: archive-wide header
              invariants plus per-tile deep checks (split arrays, short_minmax,
              adjacency agreement, special-link slices, quadtree, aux pairs).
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
import stream_scan  # noqa: E402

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


def read_rsc_virtual(src, base: int, max_chunks: int = 64) -> bytes:
    """Decompress the full virtual segment of a RAGE 9 RSC resource at `base`.

    `src` may be a `stream_scan.FileView`, `bytes`/`bytearray`/`memoryview`, or a binary file object.
    """
    view = src if isinstance(src, (stream_scan.FileView, bytes, bytearray, memoryview)) else stream_scan.FileView(src)
    if view[base : base + 16] != b"\x00" * 16:
        return b""
    cur = base + 16
    out = bytearray()
    for _ in range(max_chunks):
        hdr2 = view[cur : cur + 2]
        if hdr2 not in (b"\x78\xda", b"\x78\x9c", b"\x78\x01"):
            break
        try:
            part, _eof, comp = stream_scan.inflate(view, cur, 16 * 1024 * 1024)
        except Exception:
            break
        out.extend(part)
        cur = align16(cur + comp)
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

    transform = struct.unpack_from("<16f", hdr, 0x20)

    return {
        "page_map_ptr": pmap,
        "transform": transform,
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
            # Each endpoint's XY is quantized in its own navmesh's tile space: a link whose
            # from_navmesh or to_navmesh is a neighbour tile uses that neighbour's origin.
            def _endpoint(nav, qx, qy, qz):
                if nav == hdr["nav_idx"] or hdr["is_dynamic"]:
                    return (ox + qx * sx, oy + qy * sy, oz + qz * sz)
                nox, noy = grid_to_world_min(*decode_nav_idx(nav))
                return (nox + qx * sx, noy + qy * sy, oz + qz * sz)

            p1 = _endpoint(fn, x1, y1, z1)
            p2 = _endpoint(tn, x2, y2, z2)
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


def scan_view_headers(view):
    """Streaming scan of a FileView or bytes yielding (kind, offset, header_dict_or_None).

    Only decompresses the first 240 bytes of each 0x1000-aligned RSC resource.
    """
    pat = b"\x00" * 16 + b"\x78"
    n = len(view)
    pos = 0
    while True:
        idx = view.find(pat, pos)
        if idx == -1:
            break
        if (idx & 0xFFF) == 0 and idx + 18 <= n and view[idx + 17] in (0xDA, 0x9C, 0x01):
            try:
                hdr = zlib.decompressobj().decompress(view[idx + 16 : idx + 16 + 1024], 0xF0)
            except Exception:
                hdr = b""
            if len(hdr) >= 0x50 and hdr[0x10:0x14] == b"0DRP":
                yield ("0DRP", idx, None)
            elif len(hdr) >= 0xF0:
                nav = parse_navmesh_header(hdr)
                if nav is not None:
                    yield ("NAVMESH", idx, nav)
                else:
                    # Check for paired CNavMeshHeightMesh (version == 8 at +0x10, 128 at +0x28..0x30)
                    vt, pmap = struct.unpack_from("<QQ", hdr, 0)
                    if vt == 0 and is_virt_ptr(pmap):
                        yield ("HEIGHTMESH_OR_OTHER", idx, None)
        pos = idx + 0x1000 - (idx & 0xFFF)


def scan_archive_headers(rpf_path: str):
    """Fast streaming scan of navmeshes.rpf yielding (kind, offset, header_dict_or_None).

    Streams through stream_scan.FileView in bounded memory, scanning the full 6.71 GB
    archive in ~7-10 seconds.
    """
    with stream_scan.FileView.open_path(rpf_path) as view:
        yield from scan_view_headers(view)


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

    with stream_scan.FileView.open_path(args.rpf) as view:
        virt = read_rsc_virtual(view, offset)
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

    with stream_scan.FileView.open_path(args.rpf) as view, open(args.out, "w", encoding="utf-8") as wf:
        wf.write("# RAGE 9 CNavMesh world-space export (navmesh_export.py)\n")
        for off in offsets:
            virt = read_rsc_virtual(view, off)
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


# ---------------------------------------------------------------------------
# Subcommand: verify (re-runnable checks backing docs/navmesh_rage9.md)
# ---------------------------------------------------------------------------

# Tiles named in docs/navmesh_rage9.md (land, coastal, water, global).
DOC_SAMPLE_OFFSETS = ("0x03BFA6000", "0x03C097000", "0x03C08F000", "0x174AF2000")
IDENTITY_34 = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
PRIMARY_BUILD_ID = 0x09090516
STITCH_FLAGS1 = 0x8800


def short_minmax_rule(pts, eps: float = 0.005):
    """Predicted TShortMinMax for a polygon's dequantized points: XY floor/ceil with a
    half-quantization-step tolerance (128 m / 65535 ~= 0.002 m), Z plain floor/ceil."""
    mn = [min(p[i] for p in pts) for i in range(3)]
    mx = [max(p[i] for p in pts) for i in range(3)]
    return (math.floor(mn[0] + eps), math.ceil(mx[0] - eps),
            math.floor(mn[1] + eps), math.ceil(mx[1] - eps),
            math.floor(mn[2]), math.ceil(mx[2]))


def quadtree_leaf_polys(virt: bytes, root_ptr: int):
    """Return (set of poly indices referenced by leaves, count of non-zero leaf reserved fields)."""
    refs, reserved_nz = set(), 0
    if not is_virt_ptr(root_ptr):
        return refs, reserved_nz
    stack = [root_ptr]
    while stack:
        o = stack.pop() & 0x0FFFFFFF
        if o + 0x60 > len(virt):
            continue
        ld = struct.unpack_from("<Q", virt, o + 0x2C)[0]
        if is_virt_ptr(ld):
            lo = ld & 0x0FFFFFFF
            r00, p_idx, r10, n = struct.unpack_from("<QQQH", virt, lo)
            reserved_nz += (r00 != 0) + (r10 != 0)
            if is_virt_ptr(p_idx) and n:
                refs.update(struct.unpack_from(f"<{n}H", virt, p_idx & 0x0FFFFFFF))
        else:
            for ci in range(4):
                cp = struct.unpack_from("<Q", virt, o + 0x34 + ci * 8)[0]
                if is_virt_ptr(cp):
                    stack.append(cp)
    return refs, reserved_nz


def tile_checks(virt: bytes, mesh: dict) -> dict:
    """Compute every per-tile figure the doc quotes. Pure function of the decompressed segment."""
    h = mesh["header"]
    V, VI, P, A, L = mesh["verts"], mesh["vindices"], mesh["polys"], mesh["adj_polys"], mesh["special_links"]
    tmin, tmax = mesh["tree_min"], mesh["tree_max"]
    r = {}
    r["page_map_ptr"] = h["page_map_ptr"]
    r["p_uncompressed_verts"] = h["p_uncompressed_verts"]
    r["transform_identity"] = tuple(h["transform"]) == IDENTITY_34

    arrays = {}
    for label, ptr, esz in (("compressed_verts", h["p_compressed_verts"], 6),
                            ("vertex_indices", h["p_vertex_indices"], 2),
                            ("adj_polys", h["p_adj_polys"], 12),
                            ("polys", h["p_polys"], 44)):
        info = read_split_array_info(virt, ptr)
        if not info:
            continue
        cnts = [c for _, c, _ in info["chunks"]]
        starts = [s for _, _, s in info["chunks"]]
        cum = [sum(cnts[:i]) for i in range(len(cnts))]
        arrays[label] = {
            "type_tag": info["type_tag"], "total": info["total_count"], "chunks": info["chunk_count"],
            "max_chunk": max(cnts) if cnts else 0, "cap": 16384 // esz,
            "full_chunks_at_cap": all(c == 16384 // esz for c in cnts[:-1]),
            "starts_cumulative": starts == cum, "sum_ok": sum(cnts) == info["total_count"],
        }
    r["arrays"] = arrays

    # Vertex dequantization vs. quadtree root AABB (per vertex, 1 mm tolerance)
    eps = 1e-3
    r["verts_inside"] = sum(1 for v in V if all(tmin[i] - eps <= v[i] <= tmax[i] + eps for i in range(3)))
    r["verts_total"] = len(V)

    # Polygon vertex slices
    r["sum_nverts"] = sum(p["num_verts"] for p in P)
    expect, gaps = 0, 0
    for p in P:
        gaps += p["first_vidx"] != expect
        expect = p["first_vidx"] + p["num_verts"]
    r["slice_gaps"] = gaps
    r["adj_poly_count"] = h["adj_poly_count"]
    r["vidx_total"] = len(VI)

    # TShortMinMax rule
    mm_ok = mm_bad_stitch = 0
    for p in P:
        pts = [V[VI[p["first_vidx"] + k]] for k in range(p["num_verts"])]
        if short_minmax_rule(pts) == p["short_minmax"]:
            mm_ok += 1
        elif p["flags1"] == STITCH_FLAGS1:
            mm_bad_stitch += 1
    r["minmax_ok"], r["minmax_bad_stitch"], r["polys_total"] = mm_ok, mm_bad_stitch, len(P)

    # Poly flags
    polys_raw, _ = read_split_array_bytes(virt, h["p_polys"], 44)
    r["poly0_hex"] = polys_raw[:44].hex(" ").upper()
    r["pad1e_nonzero"] = sum(1 for i in range(len(P)) if polys_raw[i * 44 + 0x1E: i * 44 + 0x20] != b"\x00\x00")
    water = [p for p in P if p["is_water"]]
    land = [p for p in P if not p["is_water"]]
    r["water_polys"] = len(water)
    r["f0_bit_counts"] = {b: sum(1 for p in P if p["flags0"] & (1 << b)) for b in range(8)}
    r["u28_zero_on_water"] = sum(1 for p in water if p["u28"] == 0)
    r["u28_nonzero_on_land"] = sum(1 for p in land if p["u28"] != 0)
    r["land_polys"] = len(land)
    r["f2_bits123_on_water"] = sum(1 for p in water if p["flags2"] & 0x0E)
    r["f2_bit9_on_land"] = sum(1 for p in land if p["flags2"] & 0x200)
    r["f2_bit9_on_water"] = sum(1 for p in water if p["flags2"] & 0x200)

    stitch = [i for i, p in enumerate(P) if p["flags1"] == STITCH_FLAGS1]
    leaf_refs, leaf_res_nz = quadtree_leaf_polys(virt, h["p_sector_tree"])
    r["stitch_polys"] = len(stitch)
    r["stitch_nverts"] = dict(sorted(Counter(P[i]["num_verts"] for i in stitch).items()))
    r["stitch_trailing"] = (not stitch) or stitch == list(range(len(P) - len(stitch), len(P)))
    r["stitch_in_leaves"] = sum(1 for i in stitch if i in leaf_refs)
    r["nonstitch_in_leaves"] = sum(1 for i in range(len(P)) if i in leaf_refs and P[i]["flags1"] != STITCH_FLAGS1)
    r["leaf_reserved_nonzero"] = leaf_res_nz
    r["quadtree"] = mesh["quadtree"]

    # Adjacency: shared-edge agreement for same-tile neighbours (positions, 1 mm)
    def key(v):
        return (round(v[0], 3), round(v[1], 3), round(v[2], 3))

    edge_sets = []
    for p in P:
        ids = [VI[p["first_vidx"] + k] for k in range(p["num_verts"])]
        edge_sets.append({frozenset((key(V[ids[k]]), key(V[ids[(k + 1) % len(ids)]]))) for k in range(len(ids))})
    same = agree = 0
    flag_cnt = Counter()
    flag_noadj = Counter()
    bnd = bnd_on_border = 0
    upper = Counter()
    for pi, p in enumerate(P):
        ids = [VI[p["first_vidx"] + k] for k in range(p["num_verts"])]
        for k in range(p["num_verts"]):
            an, ap, _, _, ef = A[p["first_vidx"] + k]
            noadj = an == 0xFFFFFFFF or ap == 0xFFFF
            for bit in (0x02, 0x08, 0x10, 0x20):
                if ef & bit:
                    flag_cnt[bit] += 1
                    flag_noadj[bit] += noadj
            if an == h["nav_idx"] and ap != 0xFFFF and ap < len(P):
                same += 1
                e = frozenset((key(V[ids[k]]), key(V[ids[(k + 1) % len(ids)]])))
                agree += e in edge_sets[ap]
            if ef & 0x20:
                bnd += 1
                upper[ef >> 16] += 1
                a, b = V[ids[k]], V[ids[(k + 1) % len(ids)]]
                on = any(abs(a[i] - c) < eps and abs(b[i] - c) < eps
                         for i in (0, 1) for c in (tmin[i], tmax[i]))
                bnd_on_border += on
    r["adj_same_tile"], r["adj_agree"] = same, agree
    r["edge_flag_counts"] = {hex(b): flag_cnt[b] for b in (0x02, 0x08, 0x10, 0x20)}
    r["edge_flag_noadj"] = {hex(b): flag_noadj[b] for b in (0x02, 0x08, 0x10, 0x20)}
    r["bnd_edges"], r["bnd_on_tile_border"] = bnd, bnd_on_border
    r["bnd_upper16"] = {hex(k): v for k, v in sorted(upper.items())}

    # Special-link slices: each sliced link must reference this poly as from_poly or to_poly
    sl_idx = []
    if is_virt_ptr(h["p_special_link_indices"]) and h["num_special_link_indices"]:
        so = h["p_special_link_indices"] & 0x0FFFFFFF
        sl_idx = list(struct.unpack_from(f"<{h['num_special_link_indices']}H", virt, so))
    refs = mism = 0
    for pi, p in enumerate(P):
        for j in range(p["num_special_links"]):
            refs += 1
            li = sl_idx[p["first_special_link_idx"] + j] if p["first_special_link_idx"] + j < len(sl_idx) else None
            if li is None or li >= len(L) or pi not in (L[li]["from_poly"], L[li]["to_poly"]):
                mism += 1
    r["slink_slice_refs"], r["slink_slice_mismatch"] = refs, mism

    # Special-link geometry per type
    lt = {}
    for s in L:
        dz = s["p2"][2] - s["p1"][2]
        dxy = math.hypot(s["p2"][0] - s["p1"][0], s["p2"][1] - s["p1"][1])
        lt.setdefault(s["link_type"], []).append((dz, dxy))
    r["link_types"] = lt

    # Aux 0xB8 records: even count, consecutive pairs share world_pos
    n_aux = h["num_aux_b8"]
    pairs_same = 0
    if is_virt_ptr(h["p_aux_b8"]) and n_aux:
        ao = h["p_aux_b8"] & 0x0FFFFFFF
        for k in range(n_aux // 2):
            a = virt[ao + (2 * k) * 96 + 8: ao + (2 * k) * 96 + 20]
            b = virt[ao + (2 * k + 1) * 96 + 8: ao + (2 * k + 1) * 96 + 20]
            pairs_same += a == b
    r["aux_records"], r["aux_pairs_same_pos"] = n_aux, pairs_same
    return r


def archive_checks(rpf_path: str) -> dict:
    """Full-archive header pass (same scanner as grid-stats) for the archive-wide doc claims."""
    r = {"file_size": os.path.getsize(rpf_path), "n_0drp": 0, "drp_first": None, "drp_last": None,
         "n_nav": 0, "transform_identity": 0, "uverts_zero": 0, "aux_odd": 0,
         "dynamic": Counter(), "global": [], "other": 0}
    cells = {}  # build_id -> set of (gx, gy)
    tiles = Counter()
    for kind, off, nav in scan_archive_headers(rpf_path):
        if kind == "0DRP":
            r["n_0drp"] += 1
            r["drp_first"] = off if r["drp_first"] is None else r["drp_first"]
            r["drp_last"] = off
            continue
        if kind != "NAVMESH":
            r["other"] += 1
            continue
        r["n_nav"] += 1
        r["transform_identity"] += tuple(nav["transform"]) == IDENTITY_34
        r["uverts_zero"] += nav["p_uncompressed_verts"] == 0
        r["aux_odd"] += nav["num_aux_b8"] & 1
        if nav["is_global"]:
            r["global"].append((off, nav["flags"], nav["num_verts"], nav["num_polys"], nav["extents"]))
        elif nav["is_dynamic"]:
            r["dynamic"][(nav["flags"], nav["nav_idx"], nav["build_id"])] += 1
        elif nav["is_world_tile"]:
            cells.setdefault(nav["build_id"], set()).add((nav["grid_x"], nav["grid_y"]))
            tiles[nav["build_id"]] += 1
    prim = cells.get(PRIMARY_BUILD_ID, set())
    r["builds"] = {bid: (tiles[bid], len(c), len(c & prim) if bid != PRIMARY_BUILD_ID else len(c))
                   for bid, c in sorted(cells.items(), key=lambda kv: -tiles[kv[0]])}
    r["unique_cells"] = len(set().union(*cells.values())) if cells else 0
    return r


def _rng(vals):
    return f"min={min(vals):+.2f} avg={sum(vals) / len(vals):+.2f} max={max(vals):+.2f}"


def _link_stat_new():
    return {
        "n": 0,
        "dz_min": float("inf"),
        "dz_max": float("-inf"),
        "dz_sum": 0.0,
        "dz_neg": 0,
        "dxy_min": float("inf"),
        "dxy_max": float("-inf"),
        "dxy_sum": 0.0,
    }


def _link_stat_add(st: dict, dz: float, dxy: float):
    st["n"] += 1
    if dz < st["dz_min"]:
        st["dz_min"] = dz
    if dz > st["dz_max"]:
        st["dz_max"] = dz
    st["dz_sum"] += dz
    if dz < 0.0:
        st["dz_neg"] += 1
    if dxy < st["dxy_min"]:
        st["dxy_min"] = dxy
    if dxy > st["dxy_max"]:
        st["dxy_max"] = dxy
    st["dxy_sum"] += dxy


def _link_stat_fmt(st: dict) -> str:
    n = st["n"]
    if n == 0:
        return "n=0"
    return (
        f"n={n:,}  dz min={st['dz_min']:+.2f} avg={st['dz_sum'] / n:+.2f} max={st['dz_max']:+.2f}"
        f"  dxy min={st['dxy_min']:+.2f} avg={st['dxy_sum'] / n:+.2f} max={st['dxy_max']:+.2f}"
        f"  dz<0: {st['dz_neg']:,}"
    )


DZ_BUCKET_EDGES = (-10.0, -5.0, -2.0, 0.0, 2.0, 5.0, 10.0)
DZ_BUCKET_LABELS = ("<-10m", "[-10,-5)", "[-5,-2)", "[-2,0)", "[0,+2)", "[+2,+5)", "[+5,+10)", ">=+10m")


def _dz_bucket_idx(dz: float) -> int:
    for i, edge in enumerate(DZ_BUCKET_EDGES):
        if dz < edge:
            return i
    return len(DZ_BUCKET_EDGES)


def verify_view_all(view) -> dict:
    """Single-pass streaming verification of every CNavMesh in `view` (FileView or bytes).

    Holds only one decompressed tile in memory at a time. Computes archive-wide header
    invariants plus per-tile structural, water/+0x28, special-link type & neighbour-tile
    dz, split-array, quadtree, and aux-pair checks across all tiles.
    """
    t0 = time.time()
    arch = {
        "file_size": len(view), "n_0drp": 0, "drp_first": None, "drp_last": None,
        "n_nav": 0, "transform_identity": 0, "uverts_zero": 0, "aux_odd": 0,
        "dynamic": Counter(), "global": [], "other": 0,
    }
    cells = {}
    tiles_by_bid = Counter()

    decompress_fail = 0
    tiles_checked = 0
    world_tiles_checked = 0
    tree_ext_ok = 0
    world_origin_ok = 0
    split_stats = {
        label: {"checked": 0, "full_ok": 0, "starts_ok": 0, "sum_ok": 0, "count_ok": 0, "type_tags": Counter()}
        for label in ("compressed_verts", "vertex_indices", "adj_polys", "polys")
    }
    sum_nverts_ok = 0
    slice_gaps_total = 0
    poly_nav_idx_mismatch = 0
    pad1e_nonzero = 0
    per_flags = {}

    slink_slice_refs = 0
    slink_slice_mismatch = 0
    link_by_type = {}
    link_same_tile = _link_stat_new()
    link_cross_tile = _link_stat_new()
    link_cross_by_type = {}
    link_cross_kind = Counter()  # "from_only", "to_only", "both"
    link_cross_dz_hist = [0] * len(DZ_BUCKET_LABELS)
    link_cross_min_ex = None  # (dz, off, own_nav, fn, tn, lt, dxy)
    link_cross_max_ex = None

    aux_records_total = 0
    aux_pairs_total = 0
    aux_pairs_same_pos = 0

    qt_leaf_reserved_nz = 0
    qt_world_shapes = Counter()

    inv65535 = 1.0 / 65535.0
    poly_unpack = struct.Struct("<III12xHH2xHI4xI").iter_unpack
    slink_unpack = struct.Struct("<6HHHIIII").iter_unpack

    for kind, off, nav in scan_view_headers(view):
        if kind == "0DRP":
            arch["n_0drp"] += 1
            if arch["drp_first"] is None:
                arch["drp_first"] = off
            arch["drp_last"] = off
            continue
        if kind != "NAVMESH":
            arch["other"] += 1
            continue

        # Archive-level header accounting
        arch["n_nav"] += 1
        arch["transform_identity"] += tuple(nav["transform"]) == IDENTITY_34
        arch["uverts_zero"] += nav["p_uncompressed_verts"] == 0
        arch["aux_odd"] += nav["num_aux_b8"] & 1
        if nav["is_global"]:
            arch["global"].append((off, nav["flags"], nav["num_verts"], nav["num_polys"], nav["extents"]))
        elif nav["is_dynamic"]:
            arch["dynamic"][(nav["flags"], nav["nav_idx"], nav["build_id"])] += 1
        elif nav["is_world_tile"]:
            cells.setdefault(nav["build_id"], set()).add((nav["grid_x"], nav["grid_y"]))
            tiles_by_bid[nav["build_id"]] += 1

        # Full tile decompression (one tile in memory at a time)
        virt = read_rsc_virtual(view, off)
        if not virt or len(virt) < 0xF0:
            decompress_fail += 1
            continue
        h = nav
        tiles_checked += 1
        own_nav = h["nav_idx"]
        ext = h["extents"]
        sx, sy, sz = ext[0] * inv65535, ext[1] * inv65535, ext[2] * inv65535

        # Quadtree root AABB & tree walk
        tree_min = (0.0, 0.0, 0.0)
        tree_max = ext
        if is_virt_ptr(h["p_sector_tree"]):
            to = h["p_sector_tree"] & 0x0FFFFFFF
            if to + 0x30 <= len(virt):
                tree_min = struct.unpack_from("<3f", virt, to)
                tree_max = struct.unpack_from("<3f", virt, to + 0x10)
            qt_nodes = 0
            qt_leaves = 0
            qt_max_depth = 0
            stack = [(h["p_sector_tree"], 0)]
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
                        r00, _, r10 = struct.unpack_from("<QQQ", virt, lo)
                        if r00 != 0:
                            qt_leaf_reserved_nz += 1
                        if r10 != 0:
                            qt_leaf_reserved_nz += 1
                else:
                    for ci in range(4):
                        cp = struct.unpack_from("<Q", virt, o + 0x34 + ci * 8)[0]
                        if is_virt_ptr(cp):
                            stack.append((cp, depth + 1))
            if h["is_world_tile"]:
                qt_world_shapes[(qt_nodes, qt_leaves, qt_max_depth)] += 1

        eps = 1e-3
        if all(abs((tree_min[i] + ext[i]) - tree_max[i]) <= eps for i in range(3)):
            tree_ext_ok += 1
        if h["is_world_tile"]:
            world_tiles_checked += 1
            wx, wy = grid_to_world_min(h["grid_x"], h["grid_y"])
            if abs(tree_min[0] - wx) <= eps and abs(tree_min[1] - wy) <= eps:
                world_origin_ok += 1

        # CSplitArray invariants
        vidx_total = 0
        adj_total = 0
        polys_raw = b""
        for label, ptr, esz, expect_cnt in (
            ("compressed_verts", h["p_compressed_verts"], 6, h["num_verts"]),
            ("vertex_indices", h["p_vertex_indices"], 2, h["adj_poly_count"]),
            ("adj_polys", h["p_adj_polys"], 12, h["adj_poly_count"]),
            ("polys", h["p_polys"], 44, h["num_polys"]),
        ):
            info = read_split_array_info(virt, ptr)
            if not info:
                continue
            ss = split_stats[label]
            ss["checked"] += 1
            ss["type_tags"][info["type_tag"]] += 1
            cap = 16384 // esz
            chunks = info["chunks"]
            cnts = [c for _, c, _ in chunks]
            starts = [s for _, _, s in chunks]
            cum = []
            acc = 0
            for c in cnts:
                cum.append(acc)
                acc += c
            if all(c == cap for c in cnts[:-1]):
                ss["full_ok"] += 1
            if starts == cum:
                ss["starts_ok"] += 1
            if acc == info["total_count"]:
                ss["sum_ok"] += 1
            if info["total_count"] == expect_cnt:
                ss["count_ok"] += 1
            if label == "vertex_indices":
                vidx_total = info["total_count"]
            elif label == "adj_polys":
                adj_total = info["total_count"]
            elif label == "polys":
                out_p = bytearray()
                for c_off, ccnt, _ in chunks:
                    out_p.extend(virt[c_off : c_off + ccnt * 44])
                polys_raw = bytes(out_p)

        # Special links (unpack once; collect from_poly/to_poly for poly slice check)
        n_sl = h["num_special_links"]
        sl_fp = []
        sl_tp = []
        if is_virt_ptr(h["p_special_links"]) and n_sl > 0:
            ao = h["p_special_links"] & 0x0FFFFFFF
            end_ao = min(len(virt), ao + n_sl * 32)
            ox, oy = tree_min[0], tree_min[1]
            is_dyn = h["is_dynamic"]
            need_polys = h["num_special_link_indices"] > 0
            for x1, y1, z1, x2, y2, z2, fp, tp, fn, tn, flg, _extra in slink_unpack(memoryview(virt)[ao:end_ao]):
                if need_polys:
                    sl_fp.append(fp)
                    sl_tp.append(tp)
                lt = (flg >> 20) & 0xF
                dz = (z2 - z1) * sz
                if fn == own_nav or is_dyn:
                    p1x = ox + x1 * sx
                    p1y = oy + y1 * sy
                else:
                    nox = ((fn & 0x1FF) - GRID_ORIGIN) * TILE_SIZE_M
                    noy = (((fn >> 9) & 0x1FF) - GRID_ORIGIN) * TILE_SIZE_M
                    p1x = nox + x1 * sx
                    p1y = noy + y1 * sy
                if tn == own_nav or is_dyn:
                    p2x = ox + x2 * sx
                    p2y = oy + y2 * sy
                else:
                    nox = ((tn & 0x1FF) - GRID_ORIGIN) * TILE_SIZE_M
                    noy = (((tn >> 9) & 0x1FF) - GRID_ORIGIN) * TILE_SIZE_M
                    p2x = nox + x2 * sx
                    p2y = noy + y2 * sy
                dxy = math.hypot(p2x - p1x, p2y - p1y)

                st = link_by_type.get(lt)
                if st is None:
                    st = _link_stat_new()
                    link_by_type[lt] = st
                _link_stat_add(st, dz, dxy)

                if fn == own_nav and tn == own_nav:
                    _link_stat_add(link_same_tile, dz, dxy)
                else:
                    _link_stat_add(link_cross_tile, dz, dxy)
                    cst = link_cross_by_type.get(lt)
                    if cst is None:
                        cst = _link_stat_new()
                        link_cross_by_type[lt] = cst
                    _link_stat_add(cst, dz, dxy)
                    if fn != own_nav and tn != own_nav:
                        link_cross_kind["both"] += 1
                    elif fn != own_nav:
                        link_cross_kind["from_only"] += 1
                    else:
                        link_cross_kind["to_only"] += 1
                    link_cross_dz_hist[_dz_bucket_idx(dz)] += 1
                    if link_cross_min_ex is None or dz < link_cross_min_ex[0]:
                        link_cross_min_ex = (dz, off, own_nav, fn, tn, lt, dxy)
                    if link_cross_max_ex is None or dz > link_cross_max_ex[0]:
                        link_cross_max_ex = (dz, off, own_nav, fn, tn, lt, dxy)

        sl_idx = ()
        if is_virt_ptr(h["p_special_link_indices"]) and h["num_special_link_indices"]:
            so = h["p_special_link_indices"] & 0x0FFFFFFF
            sl_idx = struct.unpack_from(f"<{h['num_special_link_indices']}H", virt, so)
        n_sl_idx = len(sl_idx)
        n_sl_actual = len(sl_fp)

        # Polygon scan (water bit, +0x28, flags2, pad1e, vert_slice contiguity, slink slices)
        fl = h["flags"]
        wf = per_flags.get(fl)
        if wf is None:
            wf = {
                "tiles": 0, "tiles_with_water": 0, "polys": 0,
                "water_polys": 0, "land_polys": 0,
                "u28_zero_on_water": 0, "u28_nonzero_on_water": 0,
                "u28_zero_on_land": 0, "u28_nonzero_on_land": 0,
                "f2_bits123_on_water": 0, "f2_bit9_on_water": 0, "f2_bit9_on_land": 0,
            }
            per_flags[fl] = wf
        wf["tiles"] += 1

        expect_vi = 0
        sum_nv = 0
        tile_water = 0
        tile_land = 0
        tile_u28_zw = 0
        tile_u28_nzw = 0
        tile_u28_zl = 0
        tile_u28_nzl = 0
        tile_f2_123w = 0
        tile_f2_b9w = 0
        tile_f2_b9l = 0
        tile_pad_nz = 0
        tile_gaps = 0
        tile_nav_mism = 0
        tile_sl_refs = 0
        tile_sl_mism = 0

        for pi, (p_nav, f1, f2, _flags1, flags2, pad1e, u20, u28) in enumerate(poly_unpack(polys_raw)):
            if p_nav != own_nav:
                tile_nav_mism += 1
            nv = f1 & 0xF
            fvi = (f1 >> 4) & 0x0FFFFFFF
            if fvi != expect_vi:
                tile_gaps += 1
            expect_vi = fvi + nv
            sum_nv += nv
            if pad1e:
                tile_pad_nz += 1
            if f2 & 0x80:
                tile_water += 1
                if u28 == 0:
                    tile_u28_zw += 1
                else:
                    tile_u28_nzw += 1
                if flags2 & 0x0E:
                    tile_f2_123w += 1
                if flags2 & 0x200:
                    tile_f2_b9w += 1
            else:
                tile_land += 1
                if u28 == 0:
                    tile_u28_zl += 1
                else:
                    tile_u28_nzl += 1
                if flags2 & 0x200:
                    tile_f2_b9l += 1
            nsl = u20 & 0x3F
            if nsl:
                fsl = (u20 >> 6) & 0xFFFF
                tile_sl_refs += nsl
                for j in range(nsl):
                    idx_pos = fsl + j
                    if idx_pos >= n_sl_idx:
                        tile_sl_mism += 1
                    else:
                        li = sl_idx[idx_pos]
                        if li >= n_sl_actual or (pi != sl_fp[li] and pi != sl_tp[li]):
                            tile_sl_mism += 1

        if tile_water > 0:
            wf["tiles_with_water"] += 1
        wf["polys"] += tile_water + tile_land
        wf["water_polys"] += tile_water
        wf["land_polys"] += tile_land
        wf["u28_zero_on_water"] += tile_u28_zw
        wf["u28_nonzero_on_water"] += tile_u28_nzw
        wf["u28_zero_on_land"] += tile_u28_zl
        wf["u28_nonzero_on_land"] += tile_u28_nzl
        wf["f2_bits123_on_water"] += tile_f2_123w
        wf["f2_bit9_on_water"] += tile_f2_b9w
        wf["f2_bit9_on_land"] += tile_f2_b9l

        pad1e_nonzero += tile_pad_nz
        slice_gaps_total += tile_gaps
        poly_nav_idx_mismatch += tile_nav_mism
        slink_slice_refs += tile_sl_refs
        slink_slice_mismatch += tile_sl_mism
        if sum_nv == h["adj_poly_count"] == vidx_total == adj_total:
            sum_nverts_ok += 1

        # Aux 0xB8 pairs
        n_aux = h["num_aux_b8"]
        if n_aux:
            aux_records_total += n_aux
            pairs = n_aux // 2
            aux_pairs_total += pairs
            if is_virt_ptr(h["p_aux_b8"]):
                ao = h["p_aux_b8"] & 0x0FFFFFFF
                for k in range(pairs):
                    base_k = ao + (2 * k) * 96
                    if virt[base_k + 8 : base_k + 20] == virt[base_k + 104 : base_k + 116]:
                        aux_pairs_same_pos += 1

    prim = cells.get(PRIMARY_BUILD_ID, set())
    arch["builds"] = {
        bid: (tiles_by_bid[bid], len(c), len(c & prim) if bid != PRIMARY_BUILD_ID else len(c))
        for bid, c in sorted(cells.items(), key=lambda kv: -tiles_by_bid[kv[0]])
    }
    arch["unique_cells"] = len(set().union(*cells.values())) if cells else 0

    return {
        "elapsed_s": time.time() - t0,
        "archive": arch,
        "tiles_checked": tiles_checked,
        "world_tiles_checked": world_tiles_checked,
        "decompress_fail": decompress_fail,
        "tree_ext_ok": tree_ext_ok,
        "world_origin_ok": world_origin_ok,
        "split_stats": split_stats,
        "sum_nverts_ok": sum_nverts_ok,
        "slice_gaps_total": slice_gaps_total,
        "poly_nav_idx_mismatch": poly_nav_idx_mismatch,
        "pad1e_nonzero": pad1e_nonzero,
        "per_flags": per_flags,
        "slink_slice_refs": slink_slice_refs,
        "slink_slice_mismatch": slink_slice_mismatch,
        "link_by_type": link_by_type,
        "link_same_tile": link_same_tile,
        "link_cross_tile": link_cross_tile,
        "link_cross_by_type": link_cross_by_type,
        "link_cross_kind": link_cross_kind,
        "link_cross_dz_hist": link_cross_dz_hist,
        "link_cross_min_ex": link_cross_min_ex,
        "link_cross_max_ex": link_cross_max_ex,
        "aux_records_total": aux_records_total,
        "aux_pairs_total": aux_pairs_total,
        "aux_pairs_same_pos": aux_pairs_same_pos,
        "qt_leaf_reserved_nz": qt_leaf_reserved_nz,
        "qt_world_shapes": qt_world_shapes,
    }


def verify_all_tiles(rpf_path: str) -> dict:
    with stream_scan.FileView.open_path(rpf_path) as view:
        return verify_view_all(view)


def _print_archive_summary(rpf_path: str, a: dict):
    fs = a["file_size"]
    print(f"=== Archive {rpf_path} ===")
    print(f"  file_size              : {fs:,} B ({fs / 1e9:.2f} GB, {fs / 2**30:.2f} GiB)")
    print(f"  0DRP                   : {a['n_0drp']:,}  first=0x{a['drp_first'] or 0:09X}  last=0x{a['drp_last'] or 0:09X}"
          f"  ({100.0 * (a['drp_last'] or 0) / fs if fs else 0.0:.1f}% of file)")
    print(f"  CNavMesh               : {a['n_nav']:,}   other RSC (heightmesh etc.): {a['other']:,}")
    print(f"  transform == identity  : {a['transform_identity']:,} / {a['n_nav']:,}")
    print(f"  uncompressed_verts == 0: {a['uverts_zero']:,} / {a['n_nav']:,}")
    print(f"  num_aux_records odd    : {a['aux_odd']:,}")
    for (fl, ni, bid), n in sorted(a["dynamic"].items()):
        print(f"  dynamic flags=0x{fl:02X} navmesh_index=0x{ni:X} build_id=0x{bid:08X}: {n:,}")
    for off, fl, nv, np_, ext in a["global"]:
        print(f"  global @ 0x{off:09X} flags=0x{fl:02X} verts={nv:,} polys={np_:,} extents=({ext[0]:.3f}, {ext[1]:.3f}, {ext[2]:.4f})")
    print(f"  world unique cells     : {a['unique_cells']:,}")
    for bid, (nt, nc, ov) in a["builds"].items():
        print(f"  build_id 0x{bid:08X}    : tiles={nt:,} unique_cells={nc:,} cells_also_in_primary={ov:,}")


def _print_verify_all_summary(res: dict):
    n = res["tiles_checked"]
    nw = res["world_tiles_checked"]
    print(f"\n=== Full-Archive Per-Tile Checks ({n:,} tiles in {res['elapsed_s']:.1f}s) ===")
    print(f"  decompress failures    : {res['decompress_fail']:,}")
    print(f"  tree_min+ext==tree_max : {res['tree_ext_ok']:,} / {n:,}")
    print(f"  world origin == grid   : {res['world_origin_ok']:,} / {nw:,}")
    print(f"  vert_slice sum==adj==vi: {res['sum_nverts_ok']:,} / {n:,}   slice_gaps={res['slice_gaps_total']:,}")
    print(f"  poly nav_idx mismatch  : {res['poly_nav_idx_mismatch']:,}")
    print(f"  pad +0x1E non-zero     : {res['pad1e_nonzero']:,}")
    print(f"  special-link slice refs: {res['slink_slice_refs']:,}  mismatches: {res['slink_slice_mismatch']:,}")
    print(f"  aux 0xB8 pairs same pos: {res['aux_pairs_same_pos']:,} / {res['aux_pairs_total']:,}  (records={res['aux_records_total']:,})")
    print(f"  quadtree leaf rsv nz   : {res['qt_leaf_reserved_nz']:,}")
    top_qt = ", ".join(f"(n={k[0]},l={k[1]},d={k[2]}):{v:,}" for k, v in res["qt_world_shapes"].most_common(5))
    print(f"  world quadtree shapes  : {top_qt}")

    print("\n--- CSplitArray Invariants (all tiles) ---")
    for label, ss in res["split_stats"].items():
        tags = {hex(k): v for k, v in sorted(ss["type_tags"].items())}
        print(f"  {label:<17s}: checked={ss['checked']:,} full_at_cap={ss['full_ok']:,} "
              f"starts_cum={ss['starts_ok']:,} sum_ok={ss['sum_ok']:,} count_ok={ss['count_ok']:,} tags={tags}")

    print("\n--- Water Bit (flags0&0x80) & +0x28 by Tile Flags ---")
    tot_w = tot_u28zw = tot_u28nzw = tot_f2_123w = tot_f2_b9w = 0
    for fl in sorted(res["per_flags"]):
        wf = res["per_flags"][fl]
        tot_w += wf["water_polys"]
        tot_u28zw += wf["u28_zero_on_water"]
        tot_u28nzw += wf["u28_nonzero_on_water"]
        tot_f2_123w += wf["f2_bits123_on_water"]
        tot_f2_b9w += wf["f2_bit9_on_water"]
        print(
            f"  flags=0x{fl:02X}: tiles={wf['tiles']:,} (with_water={wf['tiles_with_water']:,})  "
            f"water={wf['water_polys']:,}/{wf['polys']:,}  "
            f"u28==0_on_water={wf['u28_zero_on_water']:,}/{wf['water_polys']:,}  "
            f"u28!=0_on_land={wf['u28_nonzero_on_land']:,}/{wf['land_polys']:,}  "
            f"f2_b123_w={wf['f2_bits123_on_water']:,} f2_b9_w={wf['f2_bit9_on_water']:,} f2_b9_l={wf['f2_bit9_on_land']:,}"
        )
    print(f"  ALL water polys        : {tot_w:,}  u28==0: {tot_u28zw:,}  u28!=0: {tot_u28nzw:,}  "
          f"f2_bits1..3: {tot_f2_123w:,}  f2_bit9: {tot_f2_b9w:,}")

    print("\n--- Special Links by Type (all tiles) ---")
    for lt in sorted(res["link_by_type"]):
        print(f"  type {lt:2d} ({SPECIAL_LINK_TYPES.get(lt, 'UNKNOWN'):<18s}): {_link_stat_fmt(res['link_by_type'][lt])}")

    print("\n--- Special Links: Same-Tile vs Neighbour-Tile (Cross-Tile) ---")
    print(f"  same-tile              : {_link_stat_fmt(res['link_same_tile'])}")
    print(f"  neighbour-tile         : {_link_stat_fmt(res['link_cross_tile'])}  kinds={dict(sorted(res['link_cross_kind'].items()))}")
    for lt in sorted(res["link_cross_by_type"]):
        print(f"    cross type {lt:2d} ({SPECIAL_LINK_TYPES.get(lt, 'UNKNOWN'):<18s}): {_link_stat_fmt(res['link_cross_by_type'][lt])}")
    hist_s = "  ".join(f"{lbl}:{cnt:,}" for lbl, cnt in zip(DZ_BUCKET_LABELS, res["link_cross_dz_hist"]))
    print(f"  neighbour-tile dz dist : {hist_s}")
    if res["link_cross_min_ex"] is not None:
        dz, off, own, fn, tn, lt, dxy = res["link_cross_min_ex"]
        print(f"  neighbour-tile dz min  : {dz:+.2f}m @ 0x{off:09X} own=0x{own:05X} from=0x{fn:05X} to=0x{tn:05X} type={lt} dxy={dxy:.2f}m")
    if res["link_cross_max_ex"] is not None:
        dz, off, own, fn, tn, lt, dxy = res["link_cross_max_ex"]
        print(f"  neighbour-tile dz max  : {dz:+.2f}m @ 0x{off:09X} own=0x{own:05X} from=0x{fn:05X} to=0x{tn:05X} type={lt} dxy={dxy:.2f}m")


def cmd_verify(args):
    if args.all:
        res = verify_all_tiles(args.rpf)
        if not args.skip_archive:
            _print_archive_summary(args.rpf, res["archive"])
        _print_verify_all_summary(res)
        return

    if not args.skip_archive:
        a = archive_checks(args.rpf)
        _print_archive_summary(args.rpf, a)

    offsets = args.offset or list(DOC_SAMPLE_OFFSETS)
    link_acc = {}
    with stream_scan.FileView.open_path(args.rpf) as view:
        for o in offsets:
            off = int(o, 0)
            virt = read_rsc_virtual(view, off)
            mesh = parse_navmesh_full(virt) if virt else None
            if not mesh:
                print(f"\n=== 0x{off:09X}: not a CNavMesh ===")
                continue
            r = tile_checks(virt, mesh)
            h = mesh["header"]
            print(f"\n=== Tile @ 0x{off:09X} flags=0x{h['flags']:02X} grid=({h['grid_x']}, {h['grid_y']}) ===")
            print(f"  page_map_ptr=0x{r['page_map_ptr']:X}  uncompressed_verts_ptr=0x{r['p_uncompressed_verts']:X}  transform_identity={r['transform_identity']}")
            for label, ai in r["arrays"].items():
                print(f"  {label:<17s}: type_tag=0x{ai['type_tag']:X} total={ai['total']:,} chunks={ai['chunks']} "
                      f"max_chunk={ai['max_chunk']} cap={ai['cap']} full_chunks_at_cap={ai['full_chunks_at_cap']} "
                      f"starts_cumulative={ai['starts_cumulative']} sum_ok={ai['sum_ok']}")
            print(f"  verts inside tree AABB : {r['verts_inside']:,} / {r['verts_total']:,}")
            print(f"  sum(num_verts)={r['sum_nverts']:,} adj_poly_count={r['adj_poly_count']:,} vertex_indices={r['vidx_total']:,} slice_gaps={r['slice_gaps']}")
            print(f"  short_minmax rule match: {r['minmax_ok']:,} / {r['polys_total']:,}  (mismatches that are 0x8800 stitch polys: {r['minmax_bad_stitch']:,})")
            print(f"  poly[0] bytes          : {r['poly0_hex']}")
            print(f"  pad +0x1E non-zero     : {r['pad1e_nonzero']}")
            print(f"  water polys (f0&0x80)  : {r['water_polys']:,} / {r['polys_total']:,}   f0 bit counts: {r['f0_bit_counts']}")
            print(f"  +0x28 zero on water    : {r['u28_zero_on_water']:,} / {r['water_polys']:,}   non-zero on land: {r['u28_nonzero_on_land']:,} / {r['land_polys']:,}")
            print(f"  flags2 bits1..3 on water: {r['f2_bits123_on_water']:,}   bit9 on land: {r['f2_bit9_on_land']:,}   bit9 on water: {r['f2_bit9_on_water']:,}")
            print(f"  0x8800 stitch polys    : {r['stitch_polys']:,} nverts={r['stitch_nverts']} trailing={r['stitch_trailing']} in_leaves={r['stitch_in_leaves']}"
                  f"   other polys in leaves: {r['nonstitch_in_leaves']:,}")
            q = r["quadtree"]
            print(f"  quadtree               : nodes={q['nodes']} leaves={q['leaves']} max_depth={q['max_depth']} leaf_reserved_nonzero={r['leaf_reserved_nonzero']}")
            print(f"  same-tile adj edges    : {r['adj_same_tile']:,}  shared-edge agreement: {r['adj_agree']:,}")
            print(f"  edge flag counts       : {r['edge_flag_counts']}  of which no_adj: {r['edge_flag_noadj']}")
            print(f"  0x20 edges on tile border: {r['bnd_on_tile_border']:,} / {r['bnd_edges']:,}  upper16: {r['bnd_upper16']}")
            print(f"  special-link slice refs: {r['slink_slice_refs']:,}  mismatches: {r['slink_slice_mismatch']}")
            print(f"  aux 0xB8 records       : {r['aux_records']:,}  pairs with identical world_pos: {r['aux_pairs_same_pos']:,} / {r['aux_records'] // 2:,}")
            for t, vals in r["link_types"].items():
                link_acc.setdefault(t, []).extend(vals)
    if link_acc:
        print(f"\n=== Special-link geometry by type (all tiles above) ===")
        for t in sorted(link_acc):
            vals = link_acc[t]
            dz = [v[0] for v in vals]
            dxy = [v[1] for v in vals]
            print(f"  type {t} ({SPECIAL_LINK_TYPES.get(t, '?')}): n={len(vals):,}  dz {_rng(dz)}  dxy {_rng(dxy)}"
                  f"  dz<0: {sum(1 for d in dz if d < 0):,}")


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

    p_ver = sub.add_parser("verify", help="Re-run the checks behind docs/navmesh_rage9.md (archive pass + sample tiles or --all)")
    p_ver.add_argument("rpf", nargs="?", help=rpf_help)
    p_ver.add_argument("--offset", nargs="+", help="Tile offsets to deep-check (default: the doc's 4 sample tiles)")
    p_ver.add_argument("--skip-archive", action="store_true", help="Skip the full-archive header pass")
    p_ver.add_argument("--all", action="store_true", help="Run streaming per-tile checks across every CNavMesh in the archive")
    gta6_paths.add_game_dir_arg(p_ver, suppress=True)
    p_ver.set_defaults(func=cmd_verify)

    args = ap.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
