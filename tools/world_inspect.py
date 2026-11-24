#!/usr/bin/env python3
"""
world_inspect.py - RAGE 9 World Geometry, Raytracing BVH4, Animation & NavMesh Inspector
Scans unencrypted RPF9-embedded RAGE 9 RSC resources and PSOs across:
  - bvh4   : core_bvh4.rpf / shared_minigame000_bvh4.rpf / story000_bvh4.rpf
  - anim   : anim.rpf (0DRP Par Resource Dictionaries & crClipDictionary / crAnimation)
  - nav    : navmeshes.rpf (0DRP nav metadata & CNavMesh tiles)
  - levels : levels.rpf (Map PSOs, 0DRP, rmcDrawable .ydr, pgDictionary<rmcDrawable> .ydd, phBoundComposite .ybn)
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

# Default archive per subcommand when the positional is omitted (<game-dir>\<rel>).
DEFAULT_ARCHIVES = {
    "bvh4": os.path.join("pack", "core_bvh4", "core_bvh4.rpf"),
    "anim": "anim.rpf",
    "nav": "navmeshes.rpf",
    "levels": "levels.rpf",
}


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
    if end == -1 or end == off:
        return ""
    raw = buf[off:end]
    if not all(32 <= b < 127 for b in raw):
        return ""
    return raw.decode("ascii")


def read_rsc_virtual(f, base: int, max_chunks: int = 8, chunk_read: int = 512 * 1024):
    """Decompress virtual segment (possibly multi-chunk) of an RSC resource at `base`.
    Returns (virt_bytes, next_aligned_file_offset) or (None, base).
    """
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None, base
    cur = base + 16
    out = bytearray()
    for _ in range(max_chunks):
        f.seek(cur)
        hdr2 = f.read(2)
        if hdr2 not in (b"\x78\xda", b"\x78\x9c", b"\x78\x01"):
            break
        f.seek(cur)
        raw = f.read(chunk_read)
        d = zlib.decompressobj()
        try:
            part = d.decompress(raw)
        except Exception:
            break
        if not d.eof:
            # Try one larger read for big single-stream resources
            f.seek(cur)
            raw = f.read(2 * 1024 * 1024)
            d = zlib.decompressobj()
            try:
                part = d.decompress(raw)
            except Exception:
                break
            if not d.eof:
                out.extend(part)
                break
        out.extend(part)
        comp = len(raw) - len(d.unused_data)
        cur = align16(cur + comp)
        if len(out) >= 16:
            pmap = struct.unpack_from("<Q", out, 8)[0]
            if is_virt_ptr(pmap) and (pmap & 0x0FFFFFFF) < len(out):
                break
    if not out:
        return None, base
    return bytes(out), cur


def read_first_phys_chunk(f, phys_off: int, max_read: int = 512 * 1024):
    f.seek(phys_off)
    if f.read(2) not in (b"\x78\xda", b"\x78\x9c", b"\x78\x01"):
        return None
    f.seek(phys_off)
    raw = f.read(max_read)
    d = zlib.decompressobj()
    try:
        return d.decompress(raw)
    except Exception:
        return None


def iter_windows(file_size: int, offset_mb: int, max_mb: int, sample_fracs=None, sample_window_mb: int = 8):
    """Yield (start_offset, byte_length) scan windows aligned to 0x1000."""
    if sample_fracs:
        for frac in sample_fracs:
            base = (int(file_size * frac) // 0x1000) * 0x1000
            length = min(sample_window_mb * 1024 * 1024, max(0, file_size - base))
            if length >= 0x2000:
                yield base, length
    else:
        start = max(0x1000, (offset_mb * 1024 * 1024) & ~0xFFF)
        if max_mb <= 0:
            length = max(0, file_size - start)
        else:
            length = min(max_mb * 1024 * 1024, max(0, file_size - start))
        # Read in 16 MB chunks to bound memory
        step = 16 * 1024 * 1024
        pos = start
        end = start + length
        while pos < end:
            yield pos, min(step, end - pos)
            pos += step


# ---------------------------------------------------------------------------
# 1. BVH4 (core_bvh4.rpf / shared_minigame000_bvh4.rpf / story000_bvh4.rpf)
# ---------------------------------------------------------------------------

def parse_bvh4_virt(virt: bytes):
    if len(virt) < 0xD0:
        return None
    vtable, pmap, blas_count, desc_ptr, phys_ptr, extra_a, extra_b, obb_ptr, asset_hash = struct.unpack_from(
        "<QQQQQQQQQ", virt, 0x00
    )
    if vtable != 0 or not is_virt_ptr(pmap) or not is_virt_ptr(desc_ptr) or not is_phys_ptr(phys_ptr):
        return None
    if not (1 <= blas_count <= 64) or not is_virt_ptr(obb_ptr):
        return None
    desc_off = desc_ptr & 0x0FFFFFFF
    if desc_off + blas_count * 8 > len(virt):
        return None
    descs = []
    for i in range(blas_count):
        psz, flags = struct.unpack_from("<II", virt, desc_off + i * 8)
        descs.append((psz, flags))
    return {
        "blas_count": blas_count,
        "asset_hash": asset_hash,
        "phys_ptr": phys_ptr,
        "descs": descs,
    }


def parse_bvh4_phys_header(phys: bytes):
    if not phys or len(phys) < 0x140:
        return None
    data_end, payload_size = struct.unpack_from("<QQ", phys, 0x20)
    magic_flags, prim_count, geom_hash, node_count = struct.unpack_from("<IIII", phys, 0x100)
    aabb_min = struct.unpack_from("<3f", phys, 0x110)
    aabb_max = struct.unpack_from("<3f", phys, 0x11C)
    leaf_off, _, prim_span, node_off, rel_off, quant_exp = struct.unpack_from("<IIIIiI", phys, 0x128)
    return {
        "data_end": data_end,
        "payload_size": payload_size,
        "magic_flags": magic_flags,
        "prim_count": prim_count,
        "geom_hash": geom_hash,
        "node_count": node_count,
        "aabb_min": aabb_min,
        "aabb_max": aabb_max,
        "leaf_off": leaf_off,
        "prim_span": prim_span,
        "node_off": node_off,
        "quant_exp": quant_exp,
    }


def cmd_bvh4(args):
    fsize = os.path.getsize(args.rpf)
    found_bvh = 0
    total_blases = 0
    total_prims = 0
    total_nodes = 0
    found_xml = 0
    scanned_bytes = 0

    with open(args.rpf, "rb") as f:
        for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb):
            f.seek(win_base)
            buf = f.read(win_len)
            scanned_bytes += len(buf)
            for rel in range(0, len(buf) - 0x20, 0x1000):
                abs_off = win_base + rel
                if buf[rel : rel + 16] == b"\x00" * 16 and buf[rel + 16 : rel + 18] == b"\x78\xda":
                    virt, phys_off = read_rsc_virtual(f, abs_off, max_chunks=2, chunk_read=65536)
                    if not virt:
                        continue
                    info = parse_bvh4_virt(virt)
                    if not info:
                        continue
                    found_bvh += 1
                    total_blases += info["blas_count"]
                    phdr = None
                    if not args.virt_only:
                        phys = read_first_phys_chunk(f, phys_off, max_read=131072)
                        phdr = parse_bvh4_phys_header(phys)
                        if phdr:
                            total_prims += phdr["prim_count"]
                            total_nodes += phdr["node_count"]
                    if found_bvh <= args.limit:
                        sz_str = ",".join(f"0x{d[0]:X}" for d in info["descs"])
                        line = (
                            f"[BVH4 #{found_bvh:4d}] @ 0x{abs_off:09X}  virt={len(virt):3d}B  "
                            f"blases={info['blas_count']}  hash=0x{info['asset_hash']:016X}  sizes=[{sz_str}]"
                        )
                        if phdr:
                            mn = phdr["aabb_min"]
                            mx = phdr["aabb_max"]
                            line += (
                                f"\n    BLAS0: magic=0x{phdr['magic_flags']:08X}  prims={phdr['prim_count']:,}  "
                                f"nodes={phdr['node_count']:,}  leaf_off=0x{phdr['leaf_off']:X}  "
                                f"AABB=({mn[0]:.2f},{mn[1]:.2f},{mn[2]:.2f})..({mx[0]:.2f},{mx[1]:.2f},{mx[2]:.2f})"
                            )
                        print(line)
                elif buf[rel : rel + 2] == b"\x78\xda":
                    try:
                        out = zlib.decompressobj().decompress(buf[rel : rel + 65536])
                    except Exception:
                        continue
                    if b"<?xml" in out[:16] or b"<CDataFileMgr" in out[:128]:
                        found_xml += 1
                        txt = out.decode("utf-8", errors="replace")
                        m_id = re.search(r"<id>([^<]+)</id>", txt)
                        items = re.findall(r"<filename>([^<]+)</filename>", txt)
                        print(
                            f"[XML  #{found_xml:4d}] @ 0x{abs_off:09X}  len={len(out):,d}B  "
                            f"id={m_id.group(1) if m_id else '?'}  files={len(items)}"
                        )
                        for it in items[:5]:
                            print(f"    {it}")
                        if len(items) > 5:
                            print(f"    ... (+{len(items) - 5} more)")

    print(
        f"\nScanned {scanned_bytes / 1024 / 1024:.2f} MB of {args.rpf}: "
        f"found {found_bvh:,} BVH4 resources ({total_blases:,} BLASes, {total_prims:,} prims, {total_nodes:,} nodes), "
        f"{found_xml:,} XML changesets."
    )


# ---------------------------------------------------------------------------
# Shared: 0DRP (PRD0) RAGE 9 Par Resource Dictionary
# ---------------------------------------------------------------------------

def parse_0drp(virt: bytes):
    if len(virt) < 0x50 or virt[0x10:0x14] != b"0DRP":
        return None
    ver = struct.unpack_from("<I", virt, 0x14)[0]
    root_cnt = struct.unpack_from("<Q", virt, 0x20)[0]
    p_types, p_enums, p_insts, p_reloc = struct.unpack_from("<4Q", virt, 0x28)
    n_types, n_enums, n_insts, n_extra = struct.unpack_from("<4H", virt, 0x48)
    return {
        "version": ver,
        "root_count": root_cnt,
        "types": n_types,
        "enums": n_enums,
        "instances": n_insts,
        "extra": n_extra,
    }


# ---------------------------------------------------------------------------
# 2. ANIM (anim.rpf: 0DRP & crClipDictionary / crAnimation)
# ---------------------------------------------------------------------------

def parse_clip_dictionary(virt: bytes):
    if len(virt) < 0x80:
        return None
    vtable, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vtable != 0 or not is_virt_ptr(pmap):
        return None
    # crClipDictionary has zeroed 0x10..0x37 (40 bytes) and name_ptr at 0x38
    if virt[0x10:0x38] != b"\x00" * 40:
        return None
    name_ptr, nlen, ncap = struct.unpack_from("<QHH", virt, 0x38)
    if not is_virt_ptr(name_ptr) or nlen == 0 or nlen > 256:
        return None
    no = name_ptr & 0x0FFFFFFF
    if no + nlen > len(virt):
        return None
    dict_name = virt[no : no + nlen].decode("ascii", errors="ignore")
    if not dict_name or not all(32 <= ord(c) < 127 for c in dict_name):
        return None

    clips_map_ptr = struct.unpack_from("<Q", virt, 0x48)[0]
    b_cnt = struct.unpack_from("<H", virt, 0x50)[0]
    c_cnt = struct.unpack_from("<H", virt, 0x58)[0]
    anims_arr_ptr, ad_cnt, ad_cap = struct.unpack_from("<QHH", virt, 0x70)

    clips = []
    if is_virt_ptr(clips_map_ptr) and b_cnt <= 2048:
        bo = clips_map_ptr & 0x0FFFFFFF
        if bo + b_cnt * 8 <= len(virt):
            for i in range(b_cnt):
                ep = struct.unpack_from("<Q", virt, bo + i * 8)[0]
                while is_virt_ptr(ep):
                    eo = ep & 0x0FFFFFFF
                    if eo + 24 > len(virt):
                        break
                    h, cptr, nxt = struct.unpack_from("<QQQ", virt, eo)
                    if is_virt_ptr(cptr):
                        co = cptr & 0x0FFFFFFF
                        if co + 0x80 <= len(virt):
                            cn_ptr, cn_len, _ = struct.unpack_from("<QHH", virt, co + 0x28)
                            dur = struct.unpack_from("<f", virt, co + 0x78)[0]
                            cname = ""
                            if is_virt_ptr(cn_ptr) and 0 < cn_len < 256:
                                cno = cn_ptr & 0x0FFFFFFF
                                if cno + cn_len <= len(virt):
                                    cname = virt[cno : cno + cn_len].decode("ascii", errors="ignore")
                            clips.append((cname or f"hash_0x{h:016X}", dur))
                    ep = nxt

    anims = []
    if is_virt_ptr(anims_arr_ptr) and ad_cnt <= 64:
        ao = anims_arr_ptr & 0x0FFFFFFF
        if ao + ad_cnt * 8 <= len(virt):
            for i in range(ad_cnt):
                adp = struct.unpack_from("<Q", virt, ao + i * 8)[0]
                if not is_virt_ptr(adp):
                    continue
                ado = adp & 0x0FFFFFFF
                if ado + 0x60 > len(virt):
                    continue
                ab_ptr = struct.unpack_from("<Q", virt, ado + 0x48)[0]
                ab_cnt = struct.unpack_from("<H", virt, ado + 0x50)[0]
                if not is_virt_ptr(ab_ptr) or ab_cnt > 2048:
                    continue
                abo = ab_ptr & 0x0FFFFFFF
                if abo + ab_cnt * 8 > len(virt):
                    continue
                for b in range(ab_cnt):
                    ep = struct.unpack_from("<Q", virt, abo + b * 8)[0]
                    while is_virt_ptr(ep):
                        eo = ep & 0x0FFFFFFF
                        if eo + 24 > len(virt):
                            break
                        h, aptr, nxt = struct.unpack_from("<QQQ", virt, eo)
                        if is_virt_ptr(aptr):
                            ano = aptr & 0x0FFFFFFF
                            if ano + 0x70 <= len(virt):
                                dur = struct.unpack_from("<f", virt, ano + 0x28)[0]
                                an_ptr = struct.unpack_from("<Q", virt, ano + 0x30)[0]
                                blk_sz = struct.unpack_from("<I", virt, ano + 0x48)[0]
                                blk_cnt = struct.unpack_from("<H", virt, ano + 0x58)[0]
                                trk_cnt = struct.unpack_from("<H", virt, ano + 0x68)[0]
                                aname = read_cstr(virt, an_ptr & 0x0FFFFFFF) if is_virt_ptr(an_ptr) else ""
                                anims.append((aname or f"anim_0x{h:X}", dur, trk_cnt, blk_cnt, blk_sz))
                        ep = nxt

    return {
        "dict_name": dict_name,
        "clip_count": c_cnt,
        "clips": clips,
        "anims": anims,
    }


def cmd_anim(args):
    fsize = os.path.getsize(args.rpf)
    sample_fracs = [0.0, 0.15, 0.35, 0.55, 0.75, 0.90] if args.sample else None
    found_0drp = 0
    found_ycd = 0
    total_clips = 0
    total_anims = 0
    scanned_bytes = 0

    with open(args.rpf, "rb") as f:
        for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb, sample_fracs, args.sample_mb):
            f.seek(win_base)
            buf = f.read(win_len)
            scanned_bytes += len(buf)
            for rel in range(0, len(buf) - 0x20, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                abs_off = win_base + rel
                virt, _ = read_rsc_virtual(f, abs_off, max_chunks=4, chunk_read=262144)
                if not virt:
                    continue
                p0 = parse_0drp(virt)
                if p0:
                    found_0drp += 1
                    if found_0drp <= args.limit:
                        print(
                            f"[0DRP #{found_0drp:4d}] @ 0x{abs_off:09X}  virt={len(virt):6,d}B  "
                            f"ver={p0['version']}  roots={p0['root_count']}  "
                            f"types={p0['types']}  enums={p0['enums']}  insts={p0['instances']}"
                        )
                    continue
                ycd = parse_clip_dictionary(virt)
                if ycd:
                    found_ycd += 1
                    total_clips += len(ycd["clips"])
                    total_anims += len(ycd["anims"])
                    if found_ycd <= args.limit:
                        print(
                            f"[YCD  #{found_ycd:4d}] @ 0x{abs_off:09X}  virt={len(virt):6,d}B  "
                            f"name={ycd['dict_name']}  clips={len(ycd['clips'])}  anims={len(ycd['anims'])}"
                        )
                        for cn, dur in ycd["clips"][:4]:
                            print(f"    clip: {cn:<40s}  dur={dur:.3f}s")
                        for an, dur, trks, blks, bsz in ycd["anims"][:4]:
                            print(f"    anim: {an:<44s}  dur={dur:.3f}s  tracks={trks}  blocks={blks} ({bsz}B)")

    print(
        f"\nScanned {scanned_bytes / 1024 / 1024:.2f} MB of {args.rpf}: "
        f"found {found_0drp:,} 0DRP dictionaries, {found_ycd:,} crClipDictionary (.ycd) "
        f"({total_clips:,} clips, {total_anims:,} crAnimations)."
    )


# ---------------------------------------------------------------------------
# 3. NAV (navmeshes.rpf: 0DRP & CNavMesh)
# ---------------------------------------------------------------------------

def parse_navmesh(virt: bytes):
    if len(virt) < 0xF0:
        return None
    vtable, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vtable != 0 or not is_virt_ptr(pmap):
        return None
    flags, ver = struct.unpack_from("<II", virt, 0x10)
    if (ver >> 16) != 1 or not (1 <= (ver & 0xFFFF) <= 64):
        return None
    ext = struct.unpack_from("<3f", virt, 0x60)
    if not (1.0 <= ext[0] <= 1024.0 and 1.0 <= ext[1] <= 1024.0):
        return None
    p_verts, _, p_vidx, p_adj = struct.unpack_from("<4Q", virt, 0x70)
    adj_cnt, p_polys, p_tree, p_portals = struct.unpack_from("<4Q", virt, 0x90)
    nv, np, nav_idx, mem_sz = struct.unpack_from("<4I", virt, 0xC0)
    num_portals, num_special = struct.unpack_from("<II", virt, 0xD4)
    build_id = struct.unpack_from("<I", virt, 0xE8)[0]

    grid_x = nav_idx & 0x1FF
    grid_y = (nav_idx >> 9) & 0x1FF
    world_x = (grid_x - 256) * 128.0
    world_y = (grid_y - 256) * 128.0

    tree_aabb = None
    if is_virt_ptr(p_tree):
        to = p_tree & 0x0FFFFFFF
        if to + 0x20 <= len(virt):
            tmin = struct.unpack_from("<3f", virt, to)
            tmax = struct.unpack_from("<3f", virt, to + 0x10)
            tree_aabb = (tmin, tmax)

    return {
        "flags": flags,
        "version": ver,
        "extents": ext,
        "nav_idx": nav_idx,
        "grid_x": grid_x,
        "grid_y": grid_y,
        "world_xy": (world_x, world_y),
        "verts": nv,
        "polys": np,
        "adj": adj_cnt,
        "portals": num_portals,
        "special_links": num_special,
        "mem_size": mem_sz,
        "build_id": build_id,
        "tree_aabb": tree_aabb,
    }


def cmd_nav(args):
    fsize = os.path.getsize(args.rpf)
    sample_fracs = [0.0, 0.15, 0.30, 0.50, 0.70, 0.90] if args.sample else None
    found_0drp = 0
    found_nav = 0
    total_verts = 0
    total_polys = 0
    scanned_bytes = 0

    with open(args.rpf, "rb") as f:
        for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb, sample_fracs, args.sample_mb):
            f.seek(win_base)
            buf = f.read(win_len)
            scanned_bytes += len(buf)
            for rel in range(0, len(buf) - 0x20, 0x1000):
                if buf[rel : rel + 16] != b"\x00" * 16 or buf[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                abs_off = win_base + rel
                virt, _ = read_rsc_virtual(f, abs_off, max_chunks=4, chunk_read=262144)
                if not virt:
                    continue
                p0 = parse_0drp(virt)
                if p0:
                    found_0drp += 1
                    if found_0drp <= args.limit:
                        print(
                            f"[0DRP #{found_0drp:4d}] @ 0x{abs_off:09X}  virt={len(virt):6,d}B  "
                            f"ver={p0['version']}  types={p0['types']}  insts={p0['instances']}"
                        )
                    continue
                nav = parse_navmesh(virt)
                if nav:
                    found_nav += 1
                    total_verts += nav["verts"]
                    total_polys += nav["polys"]
                    if found_nav <= args.limit:
                        aabb_s = ""
                        if nav["tree_aabb"]:
                            mn, mx = nav["tree_aabb"]
                            aabb_s = f"  AABB=({mn[0]:.1f},{mn[1]:.1f},{mn[2]:.1f})..({mx[0]:.1f},{mx[1]:.1f},{mx[2]:.1f})"
                        print(
                            f"[NAV  #{found_nav:4d}] @ 0x{abs_off:09X}  idx=0x{nav['nav_idx']:05X} "
                            f"grid=({nav['grid_x']:3d},{nav['grid_y']:3d})  flags=0x{nav['flags']:02X}  "
                            f"v={nav['verts']:,}  p={nav['polys']:,}  adj={nav['adj']:,}  "
                            f"portals={nav['portals']}  links={nav['special_links']}{aabb_s}"
                        )

    print(
        f"\nScanned {scanned_bytes / 1024 / 1024:.2f} MB of {args.rpf}: "
        f"found {found_0drp:,} 0DRP nav metadata, {found_nav:,} CNavMesh tiles "
        f"({total_verts:,} vertices, {total_polys:,} polygons)."
    )


# ---------------------------------------------------------------------------
# 4. LEVELS (levels.rpf: Map PSOs, 0DRP, rmcDrawable .ydr, .ydd, phBound .ybn)
# ---------------------------------------------------------------------------

def parse_pso_sections(buf: bytes):
    if buf[:4] != b"PSIN":
        return None
    pos = 0
    secs = []
    while pos + 8 <= len(buf):
        magic = buf[pos : pos + 4]
        sz = struct.unpack_from(">I", buf, pos + 4)[0]
        if not all(32 <= b < 127 for b in magic) or sz < 8 or pos + sz > len(buf):
            break
        secs.append((magic.decode("ascii"), sz))
        pos += sz
    return secs if secs else None


def parse_rmc_drawable(virt: bytes, base_off: int = 0):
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
    if sphere[3] <= 0.0 or bmin[0] > bmax[0] + 1e-3 or bmin[1] > bmax[1] + 1e-3:
        return None
    lods = struct.unpack_from("<4Q", virt, base_off + 0x50)
    if not any(is_virt_ptr(p) for p in lods):
        return None
    name_ptr = struct.unpack_from("<Q", virt, base_off + 0xA8)[0]
    name = read_cstr(virt, name_ptr & 0x0FFFFFFF) if is_virt_ptr(name_ptr) else ""

    lod_count = sum(1 for p in lods if is_virt_ptr(p))
    models = 0
    geoms = 0
    if is_virt_ptr(lods[0]):
        lo = lods[0] & 0x0FFFFFFF
        if lo + 12 <= len(virt):
            m_ptr, m_cnt, _ = struct.unpack_from("<QHH", virt, lo)
            if is_virt_ptr(m_ptr) and m_cnt <= 256:
                models = m_cnt
                mo_arr = m_ptr & 0x0FFFFFFF
                for i in range(min(m_cnt, 16)):
                    if mo_arr + i * 8 + 8 > len(virt):
                        break
                    mp = struct.unpack_from("<Q", virt, mo_arr + i * 8)[0]
                    if is_virt_ptr(mp):
                        mo = mp & 0x0FFFFFFF
                        if mo + 0x14 <= len(virt):
                            _, g_cnt, _ = struct.unpack_from("<QHH", virt, mo + 0x08)
                            if g_cnt <= 512:
                                geoms += g_cnt
    return {
        "name": name or "<unnamed>",
        "radius": sphere[3],
        "bmin": bmin,
        "bmax": bmax,
        "lods": lod_count,
        "lod0_models": models,
        "lod0_geoms": geoms,
    }


def parse_ydd(virt: bytes):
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
    do = d_ptr & 0x0FFFFFFF
    if do + d_cnt * 8 > len(virt):
        return None
    names = []
    for i in range(min(d_cnt, 8)):
        ep = struct.unpack_from("<Q", virt, do + i * 8)[0]
        if not is_virt_ptr(ep):
            return None
        drw = parse_rmc_drawable(virt, ep & 0x0FFFFFFF)
        if not drw:
            return None
        names.append(drw["name"])
    return {"count": d_cnt, "sample_names": names}


def parse_ph_bound_composite(virt: bytes):
    if len(virt) < 0xA0:
        return None
    vtable, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vtable != 0 or not is_virt_ptr(pmap):
        return None
    btype = virt[0x10]
    if btype != 0x06:  # RAGE 9 phBoundComposite
        return None
    rad = struct.unpack_from("<f", virt, 0x14)[0]
    bmax = struct.unpack_from("<3f", virt, 0x20)
    bmin = struct.unpack_from("<3f", virt, 0x30)
    if not (math.isfinite(rad) and 0.0 < rad < 1e5):
        return None
    cb_ptr = struct.unpack_from("<Q", virt, 0x70)[0]
    n_child = struct.unpack_from("<H", virt, 0x98)[0]
    if not is_virt_ptr(cb_ptr) or n_child > 4096:
        return None

    bvh_verts = 0
    bvh_polys = 0
    cbo = cb_ptr & 0x0FFFFFFF
    if cbo + n_child * 8 <= len(virt):
        for i in range(n_child):
            cp = struct.unpack_from("<Q", virt, cbo + i * 8)[0]
            if is_virt_ptr(cp):
                co = cp & 0x0FFFFFFF
                if co + 0xE0 <= len(virt) and virt[co + 0x10] == 0x05:  # phBoundBVH
                    vc, pc = struct.unpack_from("<II", virt, co + 0xD0)
                    if vc < 1_000_000 and pc < 1_000_000:
                        bvh_verts += vc
                        bvh_polys += pc
    return {
        "radius": rad,
        "bmin": bmin,
        "bmax": bmax,
        "children": n_child,
        "bvh_verts": bvh_verts,
        "bvh_polys": bvh_polys,
    }


def cmd_levels(args):
    fsize = os.path.getsize(args.rpf)
    sample_fracs = [0.0, 0.10, 0.20, 0.30, 0.50, 0.70, 0.80, 0.96] if args.sample else None
    counts = {"PSO": 0, "0DRP": 0, "YDR": 0, "YDD": 0, "YBN": 0, "OTHER_RSC": 0}
    shown = {k: 0 for k in counts}
    scanned_bytes = 0

    with open(args.rpf, "rb") as f:
        for win_base, win_len in iter_windows(fsize, args.offset_mb, args.max_mb, sample_fracs, args.sample_mb):
            f.seek(win_base)
            buf = f.read(win_len)
            scanned_bytes += len(buf)
            for rel in range(0, len(buf) - 0x20, 0x1000):
                abs_off = win_base + rel
                if buf[rel : rel + 16] == b"\x00" * 16 and buf[rel + 16 : rel + 18] == b"\x78\xda":
                    virt, _ = read_rsc_virtual(f, abs_off, max_chunks=4, chunk_read=262144)
                    if not virt:
                        continue
                    p0 = parse_0drp(virt)
                    if p0:
                        counts["0DRP"] += 1
                        if shown["0DRP"] < args.limit:
                            shown["0DRP"] += 1
                            print(
                                f"[0DRP #{counts['0DRP']:4d}] @ 0x{abs_off:010X}  virt={len(virt):7,d}B  "
                                f"ver={p0['version']}  types={p0['types']}  insts={p0['instances']}"
                            )
                        continue
                    ybn = parse_ph_bound_composite(virt)
                    if ybn:
                        counts["YBN"] += 1
                        if shown["YBN"] < args.limit:
                            shown["YBN"] += 1
                            mn, mx = ybn["bmin"], ybn["bmax"]
                            print(
                                f"[YBN  #{counts['YBN']:4d}] @ 0x{abs_off:010X}  children={ybn['children']:3d}  "
                                f"bvh_v={ybn['bvh_verts']:,}  bvh_p={ybn['bvh_polys']:,}  r={ybn['radius']:.1f}m  "
                                f"AABB=({mn[0]:.1f},{mn[1]:.1f},{mn[2]:.1f})..({mx[0]:.1f},{mx[1]:.1f},{mx[2]:.1f})"
                            )
                        continue
                    ydd = parse_ydd(virt)
                    if ydd:
                        counts["YDD"] += 1
                        if shown["YDD"] < args.limit:
                            shown["YDD"] += 1
                            print(
                                f"[YDD  #{counts['YDD']:4d}] @ 0x{abs_off:010X}  drawables={ydd['count']:3d}  "
                                f"sample={ydd['sample_names'][:4]}"
                            )
                        continue
                    ydr = parse_rmc_drawable(virt)
                    if ydr:
                        counts["YDR"] += 1
                        if shown["YDR"] < args.limit:
                            shown["YDR"] += 1
                            print(
                                f"[YDR  #{counts['YDR']:4d}] @ 0x{abs_off:010X}  name={ydr['name']:<34s}  "
                                f"r={ydr['radius']:.2f}m  lods={ydr['lods']}  "
                                f"lod0_models={ydr['lod0_models']}  geoms={ydr['lod0_geoms']}"
                            )
                        continue
                    counts["OTHER_RSC"] += 1
                elif buf[rel : rel + 2] == b"\x78\xda":
                    try:
                        out = zlib.decompressobj().decompress(buf[rel : rel + 65536])
                    except Exception:
                        continue
                    secs = parse_pso_sections(out)
                    if secs:
                        counts["PSO"] += 1
                        if shown["PSO"] < args.limit:
                            shown["PSO"] += 1
                            sec_s = ", ".join(f"{m}({s}B)" for m, s in secs)
                            print(f"[PSO  #{counts['PSO']:4d}] @ 0x{abs_off:010X}  total={len(out):6,d}B  [{sec_s}]")

    print(
        f"\nScanned {scanned_bytes / 1024 / 1024:.2f} MB of {args.rpf}: "
        + ", ".join(f"{k}={v:,}" for k, v in counts.items())
    )


def resolve_paths(args: argparse.Namespace) -> None:
    """Fill an omitted archive positional with <game-dir>\\<default for the subcommand>."""
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, DEFAULT_ARCHIVES[args.cmd])


def main():
    ap = argparse.ArgumentParser(description="Inspect RAGE 9 BVH4, Animation, NavMesh, and Level resources in RPF9 archives")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_bvh = sub.add_parser("bvh4", help="Scan raytracing BVH4 BLAS resources / terrain BVH XML changesets")
    p_bvh.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["bvh4"], "*_bvh4.rpf"))
    p_bvh.add_argument("--offset-mb", type=int, default=0, help="Start offset in MB")
    p_bvh.add_argument("--max-mb", type=int, default=16, help="Max MB to scan (0 = full file)")
    p_bvh.add_argument("--limit", type=int, default=15, help="Max entries to display")
    p_bvh.add_argument("--virt-only", action="store_true", help="Skip physical BLAS header decompression")
    gta6_paths.add_game_dir_arg(p_bvh, suppress=True)
    p_bvh.set_defaults(func=cmd_bvh4)

    p_anim = sub.add_parser("anim", help="Scan anim.rpf for 0DRP and crClipDictionary / crAnimation resources")
    p_anim.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["anim"], "anim.rpf"))
    p_anim.add_argument("--offset-mb", type=int, default=0, help="Start offset in MB")
    p_anim.add_argument("--max-mb", type=int, default=16, help="Max MB to scan (0 = full file)")
    p_anim.add_argument("--sample", action="store_true", help="Sample windows across the full archive")
    p_anim.add_argument("--sample-mb", type=int, default=4, help="MB per sample window")
    p_anim.add_argument("--limit", type=int, default=10, help="Max entries per type to display")
    gta6_paths.add_game_dir_arg(p_anim, suppress=True)
    p_anim.set_defaults(func=cmd_anim)

    p_nav = sub.add_parser("nav", help="Scan navmeshes.rpf for 0DRP and CNavMesh tiles")
    p_nav.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["nav"], "navmeshes.rpf"))
    p_nav.add_argument("--offset-mb", type=int, default=0, help="Start offset in MB")
    p_nav.add_argument("--max-mb", type=int, default=16, help="Max MB to scan (0 = full file)")
    p_nav.add_argument("--sample", action="store_true", help="Sample windows across the full archive")
    p_nav.add_argument("--sample-mb", type=int, default=4, help="MB per sample window")
    p_nav.add_argument("--limit", type=int, default=10, help="Max entries per type to display")
    gta6_paths.add_game_dir_arg(p_nav, suppress=True)
    p_nav.set_defaults(func=cmd_nav)

    p_lvl = sub.add_parser("levels", help="Scan levels.rpf for Map PSOs, 0DRP, rmcDrawable (.ydr/.ydd), and phBound (.ybn)")
    p_lvl.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["levels"], "levels.rpf"))
    p_lvl.add_argument("--offset-mb", type=int, default=0, help="Start offset in MB")
    p_lvl.add_argument("--max-mb", type=int, default=64, help="Max MB to scan (0 = full file)")
    p_lvl.add_argument("--sample", action="store_true", help="Sample windows across the full archive")
    p_lvl.add_argument("--sample-mb", type=int, default=8, help="MB per sample window")
    p_lvl.add_argument("--limit", type=int, default=8, help="Max entries per type to display")
    gta6_paths.add_game_dir_arg(p_lvl, suppress=True)
    p_lvl.set_defaults(func=cmd_levels)

    args = ap.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
