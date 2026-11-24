import argparse
import os
import struct
import sys

import gta6_paths
import stream_scan

TOOL = "ytd_scan"
DEFAULT_REL = "textures.rpf"
SUBCOMMANDS = ("scan", "extract-dds")

# Standard DXGI_FORMAT values -> (name, bytes_per_element, is_block_compressed)
DXGI_INFO = {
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

# Backwards-compatible mapping
DXGI_FORMATS = {k: v[0] for k, v in DXGI_INFO.items()}

DIM_TYPE_NAMES = {
    0x41: "2D",
    0x61: "2D_ARRAY",
    0x92: "CUBE_ARRAY",
    0xA3: "3D",
}


def read_cstr(buf: bytes, off: int) -> str:
    if off < 0 or off >= len(buf):
        return ""
    end = buf.find(b"\x00", off)
    if end == -1 or end - off > 128:
        return ""
    raw = buf[off:end]
    if not raw or not all(32 <= b < 127 for b in raw):
        return ""
    return raw.decode("ascii")


def _decompress_zlib_at(data, pos: int, limit: int):
    """Inflate the zlib stream at data[pos:limit] (bytes or stream_scan.FileView).

    The input is fed in small pieces, so only the stream itself is read, not all of
    data[pos:limit]; results are identical to one decompress() call on that slice.
    """
    if pos + 2 > limit or data[pos : pos + 2] != b"\x78\xda":
        return None, pos
    avail = max(0, min(limit, len(data)) - pos)
    try:
        dec, eof, consumed = stream_scan.inflate(data, pos, limit - pos)
    except Exception:
        return None, pos
    unused = (avail - consumed) if eof else 0
    comp_len = (limit - pos) - unused
    next_pos = (pos + comp_len + 15) & ~15
    return dec, next_pos


def parse_ytd_virt(virt: bytes):
    if len(virt) < 0x40:
        return None
    vtable, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vtable != 0 or (pmap >> 28) != 5:
        return None
    hashes_ptr, h_cnt, h_cap = struct.unpack_from("<QHH", virt, 0x20)
    tex_ptr, t_cnt, t_cap = struct.unpack_from("<QHH", virt, 0x30)
    if (hashes_ptr >> 28) != 5 or (tex_ptr >> 28) != 5:
        return None
    if t_cnt == 0 or t_cnt != h_cnt or t_cnt > 4096:
        return None
    t_off = tex_ptr & 0x0FFFFFFF
    if t_off + t_cnt * 8 > len(virt):
        return None

    textures = []
    for i in range(t_cnt):
        ent_ptr = struct.unpack_from("<Q", virt, t_off + i * 8)[0]
        if (ent_ptr >> 28) != 5:
            return None
        e_off = ent_ptr & 0x0FFFFFFF
        if e_off + 0x70 > len(virt):
            return None
        elem_cnt, bpe = struct.unpack_from("<IH", virt, e_off + 0x08)
        phys_ptr = struct.unpack_from("<Q", virt, e_off + 0x18)[0]
        name_ptr = struct.unpack_from("<Q", virt, e_off + 0x30)[0]
        if (name_ptr >> 28) != 5:
            return None
        name_off = name_ptr & 0x0FFFFFFF
        # RAGE 9 texture name object has an 8-byte header before the null-terminated ASCII string
        name = read_cstr(virt, name_off + 8) or read_cstr(virt, name_off)
        if not name:
            return None
        w, h, depth, u3e, dxgi = struct.unpack_from("<HHHBB", virt, e_off + 0x38)
        if not (1 <= w <= 16384 and 1 <= h <= 16384):
            return None
        swizzle_mode = virt[e_off + 0x40]
        mips = virt[e_off + 0x42] or 1
        dim_flags = virt[e_off + 0x60]
        textures.append({
            "name": name,
            "width": w,
            "height": h,
            "depth": depth,
            "mips": mips,
            "dxgi": dxgi,
            "dxgi_name": DXGI_FORMATS.get(dxgi, f"DXGI_{dxgi}"),
            "phys_ptr": phys_ptr,
            "phys_offset": phys_ptr & 0x0FFFFFFF if (phys_ptr >> 28) == 6 else -1,
            "elem_count": elem_cnt,
            "bpe": bpe,
            "phys_size": elem_cnt * bpe,
            "swizzle_mode": swizzle_mode,
            "dim_flags": dim_flags,
            "dim_name": DIM_TYPE_NAMES.get(dim_flags, f"0x{dim_flags:02X}"),
        })
    return textures


def load_ytd_at(data, off: int, bound: int):
    """Decompress a YTD's virtual segment (1+ chunks) and physical segment (1+ chunks).

    `data` is `bytes` or a `stream_scan.FileView`; only data[off:bound] is read.
    """
    virt_chunk, pos = _decompress_zlib_at(data, off + 16, min(bound, off + 16 + 512 * 1024))
    if virt_chunk is None:
        return None, None, None
    virt = bytearray(virt_chunk)

    # Handle mega-YTDs whose virtual segment spans >1 zlib chunk (e.g. 0x20000 + 0xEEF0)
    textures = parse_ytd_virt(bytes(virt))
    while textures is None and len(virt) < 4 * 1024 * 1024:
        # Check if header looks like pgDictionary but entries overflow first chunk
        if len(virt) < 0x40:
            return None, None, None
        vtable, pmap = struct.unpack_from("<QQ", virt, 0x00)
        h_ptr, h_cnt, _ = struct.unpack_from("<QHH", virt, 0x20)
        t_ptr, t_cnt, _ = struct.unpack_from("<QHH", virt, 0x30)
        if vtable != 0 or (pmap >> 28) != 5 or (h_ptr >> 28) != 5 or (t_ptr >> 28) != 5:
            return None, None, None
        if t_cnt == 0 or t_cnt != h_cnt or t_cnt > 4096:
            return None, None, None
        nxt_chunk, nxt_pos = _decompress_zlib_at(data, pos, min(bound, pos + 512 * 1024))
        if nxt_chunk is None:
            return None, None, None
        virt.extend(nxt_chunk)
        pos = nxt_pos
        textures = parse_ytd_virt(bytes(virt))

    if not textures:
        return None, None, None

    max_phys_end = max(
        (t["phys_offset"] + t["phys_size"] for t in textures if t["phys_offset"] >= 0),
        default=0,
    )

    phys = bytearray()
    while pos < bound and data[pos : pos + 2] == b"\x78\xda":
        chunk, nxt_pos = _decompress_zlib_at(data, pos, bound)
        if chunk is None:
            break
        phys.extend(chunk)
        pos = nxt_pos
        if max_phys_end > 0 and len(phys) >= max_phys_end:
            if pos >= bound or data[pos : pos + 2] != b"\x78\xda":
                break

    return bytes(virt), bytes(phys), textures


def deswizzle_4kb_s(src: bytes, elem_w: int, elem_h: int, bpe: int) -> bytes:
    """Deswizzle a 2D surface from AMD RDNA2 / Xbox Scarlett ADDR_SW_4KB_S (mode 5) to linear."""
    if bpe == 1:
        tw, th = 64, 64
    elif bpe == 2:
        tw, th = 64, 32
    elif bpe == 4:
        tw, th = 32, 32
    elif bpe == 8:
        tw, th = 32, 16
    elif bpe == 16:
        tw, th = 16, 16
    else:
        return src[: elem_w * elem_h * bpe]

    tiles_x = (elem_w + tw - 1) // tw
    dst = bytearray(elem_w * elem_h * bpe)
    row_bytes = elem_w * bpe
    src_len = len(src)

    for y in range(elem_h):
        ty = y // th
        ly = y % th
        dst_row = y * row_bytes
        if bpe == 1:
            y_bits = ((ly & 15) << 4) | (((ly >> 4) & 1) << 9) | (((ly >> 5) & 1) << 11)
            for x in range(elem_w):
                tx = x // 64
                lx = x & 63
                off = (ty * tiles_x + tx) * 4096 + y_bits + (lx & 15) + (((lx >> 4) & 1) << 8) + (((lx >> 5) & 1) << 10)
                if off < src_len:
                    dst[dst_row + x] = src[off]
        elif bpe == 2:
            y_bits = ((ly & 7) << 4) | (((ly >> 3) & 1) << 8) | (((ly >> 4) & 1) << 10)
            for x in range(elem_w):
                tx = x // 64
                lx = x & 63
                off = (ty * tiles_x + tx) * 4096 + y_bits + ((lx & 7) << 1) + (((lx >> 3) & 1) << 7) + (((lx >> 4) & 1) << 9) + (((lx >> 5) & 1) << 11)
                if off + 2 <= src_len:
                    dst[dst_row + x * 2 : dst_row + x * 2 + 2] = src[off : off + 2]
        elif bpe == 4:
            y_bits = ((ly & 7) << 4) | (((ly >> 3) & 1) << 8) | (((ly >> 4) & 1) << 10)
            for x in range(elem_w):
                tx = x // 32
                lx = x & 31
                off = (ty * tiles_x + tx) * 4096 + y_bits + ((lx & 3) << 2) + (((lx >> 2) & 1) << 7) + (((lx >> 3) & 1) << 9) + (((lx >> 4) & 1) << 11)
                if off + 4 <= src_len:
                    dst[dst_row + x * 4 : dst_row + x * 4 + 4] = src[off : off + 4]
        elif bpe == 8:
            y_bits = ((ly & 3) << 4) | (((ly >> 2) & 1) << 8) | (((ly >> 3) & 1) << 10)
            for x in range(elem_w):
                tx = x // 32
                lx = x & 31
                off = (ty * tiles_x + tx) * 4096 + y_bits + ((lx & 1) << 3) + (((lx >> 1) & 3) << 6) + (((lx >> 3) & 1) << 9) + (((lx >> 4) & 1) << 11)
                if off + 8 <= src_len:
                    dst[dst_row + x * 8 : dst_row + x * 8 + 8] = src[off : off + 8]
        elif bpe == 16:
            y_bits = ((ly & 3) << 4) | (((ly >> 2) & 1) << 8) | (((ly >> 3) & 1) << 10)
            for x in range(elem_w):
                tx = x // 16
                lx = x & 15
                off = (ty * tiles_x + tx) * 4096 + y_bits + ((lx & 3) << 6) + (((lx >> 2) & 1) << 9) + (((lx >> 3) & 1) << 11)
                if off + 16 <= src_len:
                    dst[dst_row + x * 16 : dst_row + x * 16 + 16] = src[off : off + 16]
    return bytes(dst)


def build_dds_dx10_header(width: int, height: int, dxgi: int, mips: int = 1, array_size: int = 1, is_cube: bool = False) -> bytes:
    """Build a 148-byte standard DDS + DX10 header."""
    _, bpe, is_bc = DXGI_INFO.get(dxgi, ("UNKNOWN", 4, False))
    flags = 0x1 | 0x2 | 0x4 | 0x1000  # CAPS | HEIGHT | WIDTH | PIXELFORMAT
    if mips > 1:
        flags |= 0x20000  # MIPMAPCOUNT
    if is_bc:
        flags |= 0x80000  # LINEARSIZE
        pitch_or_linear = max(1, (width + 3) // 4) * max(1, (height + 3) // 4) * bpe
    else:
        flags |= 0x8  # PITCH
        pitch_or_linear = width * bpe

    caps = 0x1000  # TEXTURE
    if mips > 1 or array_size > 1 or is_cube:
        caps |= 0x400008  # COMPLEX | MIPMAP
    caps2 = 0xFE00 if is_cube else 0

    # DDS_HEADER (124 bytes)
    hdr = struct.pack(
        "<4sIIIIIII44s",
        b"DDS ",
        124,
        flags,
        height,
        width,
        pitch_or_linear,
        1,
        mips,
        b"\x00" * 44,
    )
    # DDS_PIXELFORMAT (32 bytes)
    pf = struct.pack("<II4sIIIII", 32, 0x4, b"DX10", 0, 0, 0, 0, 0)
    caps_part = struct.pack("<IIIII", caps, caps2, 0, 0, 0)
    # DDS_HEADER_DXT10 (20 bytes)
    dx10 = struct.pack("<IIIII", dxgi, 3, 0x4 if is_cube else 0, array_size, 0)
    return hdr + pf + caps_part + dx10


_YTD_SIG = b"\x00" * 16 + b"\x78\xda"


def iter_ytd_offsets(data):
    """Yield 4 KiB-aligned YTD candidate offsets in `data` (bytes or stream_scan.FileView)."""
    for off in range(0x1000, len(data) - 0x20, 0x1000):
        if data[off : off + 18] == _YTD_SIG:
            yield off


def find_ytd_offsets(data):
    return list(iter_ytd_offsets(data))


def iter_ytd_candidates(rpf_path: str, max_bytes: int):
    """Yield (data, off, bound) for each YTD candidate in the first max_bytes of rpf_path (0 = all).

    `data` is a bounded-memory FileView; `bound` is the next candidate offset (or the scan
    end), exactly as when the whole range was read into memory. Candidate discovery uses its
    own view so it does not evict the window that load_ytd_at() is reading from.
    """
    with stream_scan.FileView.open_path(rpf_path, max_bytes) as data, \
            stream_scan.FileView.open_path(rpf_path, max_bytes) as cand_view:
        it = iter_ytd_offsets(cand_view)
        off = next(it, None)
        while off is not None:
            nxt = next(it, None)
            yield data, off, (nxt if nxt is not None else len(data))
            off = nxt


def _scan_len(rpf_path: str, max_bytes: int) -> int:
    size = os.path.getsize(rpf_path)
    return min(size, max_bytes) if max_bytes > 0 else size


def cmd_scan(args):
    max_bytes = args.max_mb * 1024 * 1024 if args.max_mb > 0 else 0
    scan_len = _scan_len(args.rpf, max_bytes)

    found_ytds = 0
    total_tex = 0
    for data, off, bound in iter_ytd_candidates(args.rpf, max_bytes):
        virt, phys, textures = load_ytd_at(data, off, bound)
        if not textures:
            continue
        found_ytds += 1
        total_tex += len(textures)
        if found_ytds <= args.limit:
            print(
                f"[YTD #{found_ytds:3d}] @ 0x{off:08X}  virt={len(virt):6,d}B  "
                f"phys={len(phys):9,d}B  textures={len(textures)}"
            )
            for t in textures[:8]:
                print(
                    f"    {t['name']:<40s} {t['width']:4d}x{t['height']:<4d}x{t['depth']:<3d} "
                    f"m={t['mips']:<2d} {t['dxgi_name']:<18s} {t['dim_name']:<8s} "
                    f"phys=0x{t['phys_ptr']:08X} sz=0x{t['phys_size']:X}"
                )
            if len(textures) > 8:
                print(f"    ... (+{len(textures)-8} more)")

    print(f"\nScanned {scan_len/1024/1024:.1f} MB of {args.rpf}: found {found_ytds:,} YTD dictionaries ({total_tex:,} textures).")


def cmd_extract_dds(args):
    os.makedirs(args.out, exist_ok=True)
    max_bytes = args.max_mb * 1024 * 1024 if args.max_mb > 0 else 0
    target_off = int(args.offset, 0) if args.offset else None

    ytds_done = 0
    tex_written = 0
    for data, off, bound in iter_ytd_candidates(args.rpf, max_bytes):
        if target_off is not None and off != target_off:
            if off > target_off:
                break  # candidates ascend: the target is not a candidate
            continue
        virt, phys, textures = load_ytd_at(data, off, bound)
        if not textures:
            if target_off is not None:
                break
            continue
        ytds_done += 1
        for t in textures:
            if args.filter and args.filter.lower() not in t["name"].lower():
                continue
            poff = t["phys_offset"]
            psz = t["phys_size"]
            if poff < 0 or poff + psz > len(phys):
                continue
            _, info_bpe, is_bc = DXGI_INFO.get(t["dxgi"], ("UNKNOWN", t["bpe"], False))
            bpe = t["bpe"] or info_bpe
            w, h = t["width"], t["height"]
            elem_w = max(1, (w + 3) // 4) if is_bc else w
            elem_h = max(1, (h + 3) // 4) if is_bc else h
            raw_buf = phys[poff : poff + psz]

            # Extract mip 0 (slice 0 for arrays/3D)
            if args.raw:
                payload = raw_buf[: elem_w * elem_h * bpe]
            elif t["swizzle_mode"] == 5 and t["dim_flags"] in (0x41, 0x61):
                payload = deswizzle_4kb_s(raw_buf, elem_w, elem_h, bpe)
            else:
                payload = raw_buf[: elem_w * elem_h * bpe]

            hdr = build_dds_dx10_header(w, h, t["dxgi"], mips=1, array_size=1, is_cube=False)
            safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in t["name"])
            out_file = os.path.join(args.out, f"0x{off:08X}_{safe_name}.dds")
            with open(out_file, "wb") as wf:
                wf.write(hdr)
                wf.write(payload)
            tex_written += 1

        if target_off is not None or (args.limit > 0 and ytds_done >= args.limit):
            break

    print(f"Extracted {tex_written:,} DX10 .dds textures from {ytds_done:,} YTDs -> {args.out}")


def _normalize_argv(argv):
    """Backwards compatibility: `ytd_scan.py <rpf> [--limit ...]` means `ytd_scan.py scan <rpf> ...`.

    Inserts `scan` after any leading top-level --game-dir option when the first
    positional token is not a subcommand. Empty argv and -h/--help are left alone.
    """
    argv = list(argv)
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in ("-h", "--help"):
            return argv
        if tok == "--game-dir":
            i += 2
            continue
        if tok.startswith("--game-dir="):
            i += 1
            continue
        break
    if i >= len(argv) or argv[i] in SUBCOMMANDS:
        return argv
    return argv[:i] + ["scan"] + argv[i:]


def main():
    argv = _normalize_argv(sys.argv[1:])

    ap = argparse.ArgumentParser(description="Scan and extract unencrypted RAGE 9 pgDictionary<grcTexture> (.ytd) resources from RPF9")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rpf_help = gta6_paths.archive_help(DEFAULT_REL, "RPF9 file")

    p_scan = sub.add_parser("scan", help="List YTD dictionaries and textures")
    p_scan.add_argument("rpf", nargs="?", help=rpf_help)
    p_scan.add_argument("--limit", type=int, default=20, help="Max YTD dictionaries to display")
    p_scan.add_argument("--max-mb", type=int, default=64, help="Max MB to scan (0 = full file)")
    gta6_paths.add_game_dir_arg(p_scan, suppress=True)

    p_ext = sub.add_parser("extract-dds", help="Extract textures as deswizzled DX10-header .dds files")
    p_ext.add_argument("rpf", nargs="?", help=rpf_help)
    gta6_paths.add_out_arg(p_ext, TOOL, default=None,
                           help_text="Output directory for .dds files "
                                     f"(default: {gta6_paths.default_out_dir(TOOL)}" + chr(92) + "<rpf name>)")
    p_ext.add_argument("--offset", default=None, help="Specific YTD offset (e.g. 0x2000)")
    p_ext.add_argument("--limit", type=int, default=5, help="Max YTD dictionaries to extract (0 = all)")
    p_ext.add_argument("--max-mb", type=int, default=0, help="Max MB to scan (0 = full file, streamed)")
    p_ext.add_argument("--filter", default=None, help="Only extract textures whose name contains this substring")
    p_ext.add_argument("--raw", action="store_true", help="Skip ADDR_SW_4KB_S deswizzling (write raw tiled bytes)")
    gta6_paths.add_game_dir_arg(p_ext, suppress=True)

    args = ap.parse_args(argv)
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, DEFAULT_REL)
    if args.cmd == "scan":
        cmd_scan(args)
    elif args.cmd == "extract-dds":
        if not args.out:
            stem = os.path.splitext(os.path.basename(args.rpf))[0]
            args.out = gta6_paths.default_out_dir(TOOL, stem)
        gta6_paths.check_out_path(args.out, args.game_dir)
        cmd_extract_dds(args)


if __name__ == "__main__":
    main()
