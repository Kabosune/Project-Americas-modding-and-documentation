import argparse
import os
import re
import struct
import sys
import zlib
from collections import Counter

import gta6_paths

TOOL = "ttpf_inspect"
DEFAULT_REL = os.path.join("data", "ttdb", "ui", "platform.ttpf")
# Resolved ETPF texture names (names and atHash64 keys only; see docs/ttpf_rds5_etpf.md "Texture names").
NAMES_TSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ttdb_texture_names.tsv")
NAMES_HEADER = ("hash64", "name", "ttpf_file", "index", "folder")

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

DXGI_FORMATS = {k: v[0] for k, v in DXGI_INFO.items()}

DIM_NAMES = {
    1: "2D",
    2: "CUBE",
    3: "3D",
    5: "2D_ARRAY",
}

# RDS5 chunk codec field (entry bits 24..29). Bit 29 (0x20) = zlib; otherwise bits 26..28 give the
# BCn kind of a BCPack chunk (1, 3, 4, 5, 6, 7) and 0 = stored. Mapping from the formats of the
# textures that own each chunk (`ttpf_inspect.py survey`, docs/ttpf_rds5_etpf.md).
CODEC_NAMES = {
    0x00: "STORED",
    0x04: "BCPACK_BC1",
    0x08: "BCPACK_BC2",  # not seen in this dump
    0x0C: "BCPACK_BC3",
    0x10: "BCPACK_BC4",
    0x14: "BCPACK_BC5",
    0x18: "BCPACK_BC6H",
    0x1C: "BCPACK_BC7",
    0x20: "ZLIB",
}


def read_header(f):
    hdr = f.read(0x18)
    magic, chunk_cnt, uncomp_lo, flags_hi, blk_cnt, reserved = struct.unpack("<4sIIIII", hdr)
    if magic != b"RDS5":
        raise ValueError(f"Not an RDS5 file (magic={magic!r})")
    uncomp_size = uncomp_lo | ((flags_hi & 0x00FFFFFF) << 32)
    version = (flags_hi >> 24) & 0xFF
    etpf_off = blk_cnt * 0x100
    return {
        "chunk_count": chunk_cnt,
        "uncomp_size": uncomp_size,
        "uncomp_pages": uncomp_size // 0x1000,
        "version": version,
        "index_blocks": blk_cnt,
        "etpf_offset": etpf_off,
    }


def read_chunk_entries(f, chunk_cnt: int):
    f.seek(0x18)
    raw = f.read(chunk_cnt * 8)
    entries = []
    for i in range(chunk_cnt):
        q = struct.unpack_from("<Q", raw, i * 8)[0]
        if q == 0:
            break
        entries.append({
            "file_offset": (q & 0xFFFFFF) << 8,
            "codec": (q >> 24) & 0x3F,
            "uncomp_page": (q >> 30) & 0x3FFFFF,
            "trailing_pad": (q >> 52) & 0xFFF,
        })
    return entries


def read_etpf(f, etpf_off: int, uncomp_pages: int = 0):
    f.seek(etpf_off)
    magic, ver, count, extra = struct.unpack("<4sIII", f.read(16))
    if magic != b"ETPF":
        raise ValueError(f"Expected ETPF at 0x{etpf_off:X}, got {magic!r}")
    raw = f.read(count * 16)
    hashes_sorted = struct.unpack(f"<{count}Q", f.read(count * 8))
    hashes_secondary = struct.unpack(f"<{count}Q", f.read(count * 8))

    textures = []
    for i in range(count):
        d0, d1, d2, d3 = struct.unpack_from("<IIII", raw, i * 16)
        w = (d0 & 0x3FFF) + 1
        h = ((d0 >> 14) & 0x3FFF) + 1
        mip_cnt = ((d0 >> 28) & 0xF) + 1
        stream_mips = d1 & 7
        dxgi = (d1 >> 3) & 0x7F
        non_2d = (d1 >> 10) & 1
        slices_m1 = (d1 >> 11) & 0x3FF
        dim_type = (d1 >> 21) & 7
        tile_mode = (d1 >> 24) & 0xFF
        page_off = d2 & 0x1FFFFF
        d2_mip_pack = (d2 >> 21) & 0x7FF
        depth = 6 if dim_type == 2 else (slices_m1 + 1)
        textures.append({
            "index": i,
            "width": w,
            "height": h,
            "depth": depth,
            "mips": mip_cnt,
            "stream_mips": stream_mips,
            "dxgi": dxgi,
            "non_2d": non_2d,
            "dim_type": dim_type,
            "dim_name": DIM_NAMES.get(dim_type, f"DIM_{dim_type}"),
            "tile_mode": tile_mode,
            "swizzle": "64KB_S" if tile_mode == 0 else "4KB_S",
            "dxgi_name": DXGI_FORMATS.get(dxgi, f"DXGI_{dxgi}"),
            "page_offset": page_off,
            "byte_offset": page_off * 0x1000,
            "d2_mip_pack": d2_mip_pack,
            "d3": d3,
            "hash": hashes_sorted[i],
            "hash2": hashes_secondary[i],
            "raw": (d0, d1, d2, d3),
        })

    for i in range(count):
        nxt = textures[i + 1]["page_offset"] if i + 1 < count else uncomp_pages
        textures[i]["page_span"] = max(0, nxt - textures[i]["page_offset"])

    return {
        "version": ver,
        "count": count,
        "extra_size": extra,
        "hashes_sorted": all(hashes_sorted[i] < hashes_sorted[i + 1] for i in range(count - 1)),
        "textures": textures,
    }


def _deswizzle_2d(src: bytes, elem_w: int, elem_h: int, bpe: int, use_64kb: bool) -> bytes:
    """Deswizzle a 2D surface from AMD RDNA2 / Xbox Scarlett SW_4KB_S or SW_64KB_S to linear."""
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
        ty = y // th
        ly = y % th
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


def build_dds_dx10_header(width: int, height: int, dxgi: int, mips: int = 1) -> bytes:
    _, bpe, is_bc = DXGI_INFO.get(dxgi, ("UNKNOWN", 4, False))
    flags = 0x1 | 0x2 | 0x4 | 0x1000
    if mips > 1:
        flags |= 0x20000
    if is_bc:
        flags |= 0x80000
        pitch_or_linear = max(1, (width + 3) // 4) * max(1, (height + 3) // 4) * bpe
    else:
        flags |= 0x8
        pitch_or_linear = width * bpe
    hdr = struct.pack("<4sIIIIIII44s", b"DDS ", 124, flags, height, width, pitch_or_linear, 1, mips, b"\x00" * 44)
    pf = struct.pack("<II4sIIIII", 32, 0x4, b"DX10", 0, 0, 0, 0, 0)
    caps = struct.pack("<IIIII", 0x1000, 0, 0, 0, 0)
    dx10 = struct.pack("<IIIII", dxgi, 3, 0, 1, 0)
    return hdr + pf + caps + dx10


def cmd_summary(path: str):
    sz = os.path.getsize(path)
    with open(path, "rb") as f:
        rds = read_header(f)
        entries = read_chunk_entries(f, rds["chunk_count"])
        etpf = read_etpf(f, rds["etpf_offset"], rds["uncomp_pages"])

    codecs = Counter(CODEC_NAMES.get(e["codec"], f"0x{e['codec']:02X}") for e in entries[:-1])
    print(f"File: {path} ({sz:,} bytes / {sz/1024/1024:.2f} MB)")
    print(
        f"RDS5: version=0x{rds['version']:02X}, chunks={len(entries)-1:,}, "
        f"index_blocks={rds['index_blocks']}, etpf_off=0x{rds['etpf_offset']:X}, "
        f"uncomp_size={rds['uncomp_size']:,}B ({rds['uncomp_size']/1024/1024:.2f} MB)"
    )
    print("Codecs:", dict(codecs.most_common()))
    print(
        f"ETPF: version=0x{etpf['version']:X}, textures={etpf['count']:,}, "
        f"extra_size=0x{etpf['extra_size']:X}, sorted_hashes={etpf['hashes_sorted']}"
    )

    dim_types = Counter(t["dim_name"] for t in etpf["textures"])
    swizzles = Counter(t["swizzle"] for t in etpf["textures"])
    print("Dimensions:", dict(dim_types.most_common()), " Swizzles:", dict(swizzles.most_common()))

    fmts = Counter(t["dxgi_name"] for t in etpf["textures"])
    dims = Counter((t["width"], t["height"]) for t in etpf["textures"])
    print("Formats:")
    for k, v in fmts.most_common(12):
        print(f"  {k:<22s} {v:6d}")
    print("Top dimensions:")
    for (w, h), v in dims.most_common(10):
        print(f"  {w}x{h:<16d} {v:6d}")


def cmd_list(path: str, limit: int):
    with open(path, "rb") as f:
        rds = read_header(f)
        etpf = read_etpf(f, rds["etpf_offset"], rds["uncomp_pages"])
    for t in etpf["textures"][:limit]:
        print(
            f"[{t['index']:5d}] {t['width']:4d}x{t['height']:<4d}x{t['depth']:<3d} m={t['mips']:<2d} "
            f"{t['dxgi_name']:<18s} {t['dim_name']:<8s} {t['swizzle']:<6s} "
            f"page=0x{t['page_offset']:06X} (+{t['page_span']:4d}p) hash=0x{t['hash']:016X}"
        )
    print(f"Shown {min(limit, len(etpf['textures'])):,} of {len(etpf['textures']):,} textures.")


def cmd_decompress(path: str, out_path: str):
    with open(path, "rb") as f:
        rds = read_header(f)
        entries = read_chunk_entries(f, rds["chunk_count"])
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        written = 0
        bcpack_skipped = 0
        with open(out_path, "wb") as wf:
            # Chunk 0: uncompressed ETPF directory
            f.seek(rds["etpf_offset"])
            etpf_raw = f.read(entries[0]["file_offset"] - rds["etpf_offset"])
            wf.write(etpf_raw)
            written += len(etpf_raw)

            for i in range(len(entries) - 1):
                cur, nxt = entries[i], entries[i + 1]
                comp_sz = (nxt["file_offset"] - cur["file_offset"]) - cur["trailing_pad"]
                exp_uncomp = (nxt["uncomp_page"] - cur["uncomp_page"]) * 0x1000
                f.seek(cur["file_offset"])
                blob = f.read(comp_sz)
                if blob[:2] == b"\x78\xda":
                    dec = zlib.decompress(blob)
                    wf.write(dec)
                    written += len(dec)
                elif cur["codec"] == 0x00 and len(blob) == exp_uncomp:
                    wf.write(blob)  # stored (uncompressed) chunk
                    written += len(blob)
                else:
                    # Xbox BCPack hardware-compressed chunk (requires BCPack decoder)
                    wf.write(b"\x00" * exp_uncomp)
                    written += exp_uncomp
                    bcpack_skipped += 1
    print(f"Decompressed {written:,} bytes (expected {rds['uncomp_size']:,}, bcpack_placeholder_chunks={bcpack_skipped}) -> {out_path}")


def cmd_extract_dds(path: str, out_dir: str, index: int, limit: int, raw: bool):
    os.makedirs(out_dir, exist_ok=True)
    with open(path, "rb") as f:
        rds = read_header(f)
        entries = read_chunk_entries(f, rds["chunk_count"])
        etpf = read_etpf(f, rds["etpf_offset"], rds["uncomp_pages"])
        page_to_ci = {entries[i]["uncomp_page"]: i for i in range(len(entries) - 1)}

        targets = [etpf["textures"][index]] if index is not None else etpf["textures"]
        written = 0
        skipped_bcpack = 0
        for t in targets:
            if index is None and limit > 0 and written >= limit:
                break
            p0 = t["page_offset"]
            p1 = p0 + t["page_span"]
            ci = page_to_ci.get(p0, -1)
            if ci == -1:
                continue
            # Mips are stored smallest-first in .ttpf; mip 0 is the LAST chunk in [p0, p1)
            last_ci = ci
            while last_ci + 1 < len(entries) - 1 and entries[last_ci + 1]["uncomp_page"] < p1:
                last_ci += 1

            cur, nxt = entries[last_ci], entries[last_ci + 1]
            comp_sz = (nxt["file_offset"] - cur["file_offset"]) - cur["trailing_pad"]
            f.seek(cur["file_offset"])
            blob = f.read(comp_sz)
            exp_uncomp = (nxt["uncomp_page"] - cur["uncomp_page"]) * 0x1000
            if blob[:2] == b"\x78\xda":
                mip0_raw = zlib.decompress(blob)
            elif cur["codec"] == 0x00 and len(blob) == exp_uncomp:
                mip0_raw = blob  # stored (uncompressed) chunk
            else:
                skipped_bcpack += 1
                continue

            _, bpe, is_bc = DXGI_INFO.get(t["dxgi"], ("UNKNOWN", 4, False))
            w, h = t["width"], t["height"]
            elem_w = max(1, (w + 3) // 4) if is_bc else w
            elem_h = max(1, (h + 3) // 4) if is_bc else h
            if raw or t["dim_type"] not in (1, 5):
                payload = mip0_raw[: elem_w * elem_h * bpe]
            else:
                payload = _deswizzle_2d(mip0_raw, elem_w, elem_h, bpe, use_64kb=(t["tile_mode"] == 0))

            hdr = build_dds_dx10_header(w, h, t["dxgi"], mips=1)
            out_file = os.path.join(out_dir, f"tex_{t['index']:05d}_{t['hash']:016X}_{w}x{h}_{t['dxgi_name']}.dds")
            with open(out_file, "wb") as wf:
                wf.write(hdr)
                wf.write(payload)
            written += 1

    print(
        f"Extracted {written:,} Zlib DX10 .dds textures -> {out_dir} "
        f"(skipped {skipped_bcpack:,} BCPack hardware-compressed textures)"
    )


def iter_ttpf(root: str):
    for dp, _dn, fn in os.walk(root):
        for n in sorted(fn):
            if n.lower().endswith(".ttpf"):
                yield os.path.join(dp, n)


def cmd_survey(root: str, sample: int):
    """Directory-wide RDS5/ETPF survey: codec x owning-texture format, chunk-table tail, formats, tile modes."""
    import bisect
    files = sorted(iter_ttpf(root))
    tot_n = 0
    first_file = {}
    dup_keys = Counter()
    codec_fmt = {}
    stored_eq = Counter()
    sigs = {}
    tail = Counter()
    sentinel_ok = 0
    fmts = Counter()
    tiles = Counter()
    dims = Counter()
    rds_ver = Counter()
    etpf_ver = Counter()
    sorted_ok = 0
    disk = 0
    for path in files:
        size = os.path.getsize(path)
        disk += size
        rel = os.path.relpath(path, root)
        with open(path, "rb") as f:
            rds = read_header(f)
            f.seek(0x18)
            raw = f.read(rds["chunk_count"] * 8)
            ents = struct.unpack(f"<{rds['chunk_count']}Q", raw)
            etpf = read_etpf(f, rds["etpf_offset"], rds["uncomp_pages"])
            rds_ver[rds["version"]] += 1
            etpf_ver[etpf["version"]] += 1
            sorted_ok += etpf["hashes_sorted"]
            nz = [q for q in ents if q]
            tail[len(ents) - len(nz)] += 1
            sentinel_ok += ((nz[-1] & 0xFFFFFF) << 8) == size
            texs = etpf["textures"]
            tot_n += len(texs)
            for t in texs:
                fmts[t["dxgi"]] += 1
                tiles[t["tile_mode"]] += 1
                dims[t["dim_name"]] += 1
                if t["hash"] in first_file and first_file[t["hash"]] != rel:
                    dup_keys[(first_file[t["hash"]], rel)] += 1
                first_file.setdefault(t["hash"], rel)
            pages = [t["page_offset"] for t in texs]
            seen = Counter()
            for i in range(len(nz) - 1):
                q, qn = nz[i], nz[i + 1]
                c = (q >> 24) & 0x3F
                up = (q >> 30) & 0x3FFFFF
                k = bisect.bisect_right(pages, up) - 1
                fmt = texs[k]["dxgi"] if k >= 0 else -1
                codec_fmt.setdefault(c, Counter())[fmt] += 1
                off = (q & 0xFFFFFF) << 8
                comp = ((qn & 0xFFFFFF) << 8) - off - (q >> 52)
                unc = (((qn >> 30) & 0x3FFFFF) - up) * 0x1000
                if c == 0:
                    stored_eq[comp == unc] += 1
                if seen[c] < sample:
                    seen[c] += 1
                    f.seek(off)
                    sigs.setdefault(c, Counter())[f.read(2).hex(" ")] += 1
    print(f"Directory: {root}")
    print(f"Files: {len(files)}; bytes on disk: {disk:,}; RDS5 version byte: {dict(rds_ver)}; "
          f"ETPF version: {{{', '.join(f'0x{k:X}: {v}' for k, v in etpf_ver.items())}}}; sorted hashes: {sorted_ok}/{len(files)}")
    print(f"Textures: {tot_n:,}; unique atHash64 keys: {len(first_file):,}; keys present in 2 files: "
          f"{sum(dup_keys.values())}")
    for (a, b), v in dup_keys.most_common(6):
        print(f"  {v:3d}  {a} <-> {b}")
    print(f"Chunk table: last non-zero entry offset == file size: {sentinel_ok}/{len(files)}; "
          f"trailing all-zero u64 entries per file: {dict(sorted(tail.items()))}")
    print("Chunks per codec -> owning texture DXGI format (count):")
    for c in sorted(codec_fmt):
        tot = sum(codec_fmt[c].values())
        top = ", ".join(f"{DXGI_FORMATS.get(k, k)} {v:,}" for k, v in codec_fmt[c].most_common(4))
        print(f"  0x{c:02X} {CODEC_NAMES.get(c, '?'):<12s} {tot:9,}  {top}")
    print(f"Stored (0x00) chunks with compressed size == uncompressed size: {dict(stored_eq)}")
    print(f"First 2 payload bytes per codec (up to {sample} chunks per codec per file):")
    for c in sorted(sigs):
        print(f"  0x{c:02X}: " + ", ".join(f"{k} x{v}" for k, v in sigs[c].most_common(5)))
    print("DXGI formats (textures):")
    for k, v in fmts.most_common():
        print(f"  {k:3d} {DXGI_FORMATS.get(k, '?'):<22s} {v:8,}")
    print("tile_mode (d1 bits 24..31):", dict(sorted(tiles.items())))
    print("dimension:", dict(dims.most_common()))


def etpf_dir(path: str) -> dict:
    """Header, chunk table and ETPF directory of one .ttpf (bounded reads; no payload)."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        rds = read_header(f)
        f.seek(0x18)
        ents = struct.unpack(f"<{rds['chunk_count']}Q", f.read(rds["chunk_count"] * 8))
        etpf_off = rds["etpf_offset"]
        f.seek(etpf_off)
        _magic, _ver, n, e = struct.unpack("<4sIII", f.read(16))
        d = f.read(32 * n + e)
        chunk0 = (ents[0] & 0xFFFFFF) << 8
        dir_end = etpf_off + 16 + 32 * n + e
        f.seek(dir_end)
        pad = f.read(max(0, chunk0 - dir_end))
    descs = [struct.unpack_from("<4I", d, 16 * i) for i in range(n)]
    return {"size": size, "uncomp_pages": rds["uncomp_pages"], "etpf_off": etpf_off, "N": n, "E": e,
            "chunk0": chunk0, "pad_len": len(pad), "pad_zero": not any(pad), "descs": descs,
            "h1": struct.unpack_from(f"<{n}Q", d, 16 * n), "h2": struct.unpack_from(f"<{n}Q", d, 24 * n),
            "chunks": [((q & 0xFFFFFF) << 8, (q >> 24) & 0x3F, (q >> 30) & 0x3FFFFF, (q >> 52) & 0xFFF)
                       for q in ents if q]}


def texture_chunk_bytes(path: str, r: dict, i: int) -> bytes:
    """Compressed bytes of every chunk that belongs to texture i (concatenated, as stored)."""
    p = r["descs"][i][2] & 0x1FFFFF
    nx = (r["descs"][i + 1][2] & 0x1FFFFF) if i + 1 < r["N"] else r["uncomp_pages"]
    ch = r["chunks"]
    out = bytearray()
    with open(path, "rb") as f:
        for k in range(len(ch) - 1):
            off, _codec, up, pad = ch[k]
            if p <= up < nx:
                f.seek(off)
                out += f.read(ch[k + 1][0] - off - pad)
    return bytes(out)


def ttpf_folder(rel: str) -> str:
    parts = rel.replace("\\", "/").split("/")
    return "/".join(parts[:2]) if parts[0] == "pack" else (parts[-2] if len(parts) > 1 else parts[0])


NAME_KINDS = (
    ("terrain grid tile (nNN/sNN_wNN/eNN_*)", r"^[ns]\d\d_[we]\d\d"),
    ("prop material map (prop_*)", r"^prop_"),
    ("UI (REGION_/GRID_/CONTACT_/WEAPONSPEC_/...)", r"^(region|grid_|contact_|weaponspec|weapon_|weather_|save_game|shop_|blip|headshot|char_)"),
    ("video / screen / billboard", r"^(sm_v_|ffx_|tj_|tl_|bfyb_|js_|st_|ad_|psa_|info_|show_|brnd_|promo_|news_|mus_|b_|r_|bill_)|bink|_video$"),
    ("map / interior area atlas (AANN_TYPE_*)", r"^[a-z]{2,3}\d{1,2}[a-z]?_"),
    ("map screen / decal (le_/lo_/ma_)", r"^(le_screen|lo_|ma_)"),
)


def name_kind(name: str) -> str:
    low = name.lower()
    for label, rx in NAME_KINDS:
        if re.search(rx, low):
            return label
    return "other"


def cmd_etpf(game_dir: str, roots: list, names_tsv: str, limit: int):
    """ETPF directory checks over many .ttpf: secondary hashes, duplicate keys, extra_blob, padding."""
    files = []
    for root in roots:
        files += sorted(iter_ttpf(root))
    dirs = {}
    for path in files:
        dirs[os.path.relpath(path, game_dir).replace("\\", "/")] = (path, etpf_dir(path))
    tot = sum(r["N"] for _p, r in dirs.values())
    print(f"Files: {len(dirs)}; directory entries: {tot:,}")
    # secondary hashes
    h2_at = {}
    for rel, (_p, r) in dirs.items():
        for i, v in enumerate(r["h2"]):
            h2_at.setdefault(v, []).append((rel, i))
    dup2 = {v: at for v, at in h2_at.items() if len(at) > 1}
    print(f"secondary_hashes: distinct {len(h2_at):,} of {tot:,}; values occurring more than once: {len(dup2)}")
    for v, at in sorted(dup2.items()):
        desc = []
        for rel, i in at:
            r = dirs[rel][1]
            d0 = r["descs"][i][0]
            desc.append(f"{rel}[{i}] h1=0x{r['h1'][i]:016X} {(d0 & 0x3FFF) + 1}x{((d0 >> 14) & 0x3FFF) + 1}")
        print(f"  0x{v:016X}: " + "; ".join(desc))
    # primary keys present in two files
    h1_at = {}
    for rel, (_p, r) in dirs.items():
        for i, v in enumerate(r["h1"]):
            h1_at.setdefault(v, []).append((rel, i))
    dup1 = {v: at for v, at in h1_at.items() if len(at) > 1}
    print(f"atHash64 keys: unique {len(h1_at):,}; keys in more than one file: {len(dup1)} "
          f"(occurrences {sum(len(a) for a in dup1.values())})")
    same_h2 = same_desc = same_bytes = 0
    pairs = Counter()
    for v, at in dup1.items():
        (ra, ia), (rb, ib) = at[0], at[1]
        a, b = dirs[ra][1], dirs[rb][1]
        same_h2 += a["h2"][ia] == b["h2"][ib]
        da, db = a["descs"][ia], b["descs"][ib]
        params = (da[0], da[1] & ~0, da[3]) == (db[0], db[1], db[3])
        same_desc += params
        if params:
            same_bytes += texture_chunk_bytes(dirs[ra][0], a, ia) == texture_chunk_bytes(dirs[rb][0], b, ib)
        pairs[tuple(sorted((ttpf_folder(ra), ttpf_folder(rb))))] += 1
    print(f"  same h2 in both files: {same_h2}/{len(dup1)}; same descriptor (d0, d1, d3): {same_desc}/{len(dup1)}; "
          f"byte-identical compressed chunks (of those): {same_bytes}/{same_desc}")
    print("  folder pairs: " + ", ".join(f"{a}<->{b} x{n}" for (a, b), n in pairs.most_common()))
    # extra_blob and directory padding
    rs = [r for _p, r in dirs.values()]
    e16 = sum(1 for r in rs if r["E"] % 16 == 0)
    start16 = sum(1 for r in rs if (r["etpf_off"] + 16 + 32 * r["N"]) % 16 == 0)
    pad_rule = [rel for rel, (_p, r) in dirs.items()
                if r["chunk0"] - r["etpf_off"] == -(-(16 + 32 * r["N"] + r["E"]) // 0x1000) * 0x1000]
    abs_rule = sum(1 for r in rs if r["chunk0"] % 0x1000 == 0)
    print(f"extra_blob: E % 16 == 0 in {e16}/{len(rs)}; blob start 16-aligned in {start16}/{len(rs)}; "
          f"E >= 16*N in {sum(1 for r in rs if r['E'] >= 16 * r['N'])}/{len(rs)}")
    print(f"Directory padding: chunk0 - etpf_off == align4K(16 + 32*N + E) in {len(pad_rule)}/{len(rs)}; "
          f"chunk0 4 KiB-aligned in the file in {abs_rule}/{len(rs)}; padding all zero in "
          f"{sum(1 for r in rs if r['pad_zero'])}/{len(rs)}; padding bytes {min(r['pad_len'] for r in rs)}.."
          f"{max(r['pad_len'] for r in rs)}")
    odd = [rel for rel in dirs if rel not in pad_rule]
    if odd:
        print("  not matching: " + "; ".join(f"{rel} (chunk0-etpf=0x{dirs[rel][1]['chunk0'] - dirs[rel][1]['etpf_off']:X}, "
                                             f"16+32N+E=0x{16 + 32 * dirs[rel][1]['N'] + dirs[rel][1]['E']:X})" for rel in odd))
    ratio = sorted((r["E"] / r["N"], rel) for rel, (_p, r) in dirs.items() if r["N"])
    print(f"E/N: min {ratio[0][0]:.2f} ({ratio[0][1]}), max {ratio[-1][0]:.2f} ({ratio[-1][1]})")
    by = {}
    for rel, (_p, r) in dirs.items():
        a = by.setdefault(ttpf_folder(rel), [0, 0])
        a[0] += r["N"]
        a[1] += r["E"]
    print("E/N by folder: " + ", ".join(f"{k} {e / n:.1f}" for k, (n, e) in sorted(by.items()) if n))
    if not names_tsv:
        return
    # name list check: every row's name must hash to its key, and the key must sit at the stated file/index
    from hash_resolver import at_hash64
    ok = bad_hash = bad_pos = 0
    keys = set()
    per_folder = Counter()
    per_kind = Counter()
    named = {}
    for k, rel, i, nm in read_name_rows(names_tsv):
        if at_hash64(nm) != k:
            bad_hash += 1
            continue
        r = dirs.get(rel)
        if r is None or i is None or i >= r[1]["N"] or r[1]["h1"][i] != k:
            bad_pos += 1
            continue
        ok += 1
        if k not in keys:
            per_folder[ttpf_folder(rel)] += 1
            per_kind[name_kind(nm)] += 1
        keys.add(k)
        named.setdefault(rel, {})[i] = nm
    print(f"Names: rows confirmed {ok:,} (hash and position); distinct keys {len(keys):,} "
          f"({100.0 * len(keys) / len(h1_at):.1f}% of unique keys); wrong hash {bad_hash}; key not at file/index {bad_pos}")
    print("  distinct keys by folder: " + ", ".join(f"{k} {v:,}" for k, v in per_folder.most_common()))
    print("  distinct keys by naming pattern: " + ", ".join(f"{k} {v:,}" for k, v in per_kind.most_common()))
    print("  extra_blob bounds per file with names (known = named entries, unk = the rest):")
    ok_packed = 0
    for rel, nm in sorted(named.items(), key=lambda kv: -len(kv[1]))[: max(limit, 0) or None]:
        r = dirs[rel][1]
        known = sum(len(x) + 1 for x in nm.values())
        unk = r["N"] - len(nm)
        packed_ok = known + 2 * unk <= r["E"]
        ok_packed += packed_ok
        rec16_ok = 16 * r["N"] + known <= r["E"]
        print(f"    {rel}: N {r['N']}, named {len(nm)}, E {r['E']:,}; sum(len+1) known {known:,}; "
              f"packed names fit (known + 2 B per unknown <= E): {packed_ok}; 16 B/texture + names fit: {rec16_ok}"
              + (f"; avg bytes left per unknown {(r['E'] - known) / unk:.2f} vs known avg {known / len(nm):.2f}" if unk else ""))



def read_name_rows(path: str):
    """Yield (key, ttpf_file, index or None, name) from a name TSV.

    Accepts the repo list (header hash64/name/ttpf_file/index/folder), the T068 research list
    (header atHash64/file/index/name/...) and headerless rows hash<TAB>file<TAB>index<TAB>name."""
    with open(path, encoding="utf-8") as f:
        cols = None
        for line in f:
            c = line.rstrip("\r\n").split("\t")
            if cols is None and c and c[0].lower() in ("hash64", "athash64"):
                cols = {n.lower(): j for j, n in enumerate(c)}
                continue
            if cols is None:
                cols = {"athash64": 0, "file": 1, "index": 2, "name": 3}
            jk = cols.get("hash64", cols.get("athash64"))
            jf = cols.get("ttpf_file", cols.get("file"))
            jn, ji = cols.get("name"), cols.get("index")
            if len(c) <= max(jk, jf, jn) or not re.fullmatch(r"(0x)?[0-9A-Fa-f]{16}", c[jk]):
                continue
            idx = int(c[ji]) if ji is not None and ji < len(c) and c[ji].isdigit() else None
            yield int(c[jk], 16), c[jf], idx, c[jn]


def load_names(path: str = NAMES_TSV) -> dict:
    """{atHash64: name} from a name TSV (default: the repo list). Empty if the file is missing."""
    if not os.path.isfile(path):
        return {}
    return {k: nm for k, _rel, _i, nm in read_name_rows(path)}


def build_name_rows(dirs: dict, names) -> tuple:
    """Place names in ETPF directories. dirs: {ttpf_file: etpf_dir() result}.

    Returns (rows, unplaced, collisions): one row (hash64, name, ttpf_file, index, folder) per directory entry
    whose key equals at_hash64(name), sorted by key, file and index; the number of names whose key is in no
    file; and the number of extra names that reach an already named key (the first name in sort order is kept)."""
    from hash_resolver import at_hash64
    pos = {}
    for rel, r in dirs.items():
        for i, v in enumerate(r["h1"]):
            pos.setdefault(v, []).append((rel, i))
    chosen = {}
    unplaced = collisions = 0
    for nm in sorted(set(names)):
        k = at_hash64(nm)
        if k not in pos:
            unplaced += 1
        elif k in chosen:
            collisions += 1
        else:
            chosen[k] = nm
    rows = sorted((k, nm, rel, i, ttpf_folder(rel)) for k, nm in chosen.items() for rel, i in pos[k])
    return rows, unplaced, collisions


def write_name_rows(rows, out: str) -> None:
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(NAMES_HEADER) + "\n")
        for k, nm, rel, i, folder in rows:
            f.write(f"{k:016X}\t{nm}\t{rel}\t{i}\t{folder}\n")


def cmd_names(game_dir: str, roots: list, sources: list, candidates: list, out: str) -> int:
    """Verify name rows against the ETPF directories, add candidate names, and write the sorted list."""
    from hash_resolver import at_hash64
    dirs = {}
    for root in roots:
        for path in sorted(iter_ttpf(root)):
            dirs[os.path.relpath(path, game_dir).replace("\\", "/")] = etpf_dir(path)
    print(f"Files: {len(dirs)}; directory entries: {sum(r['N'] for r in dirs.values()):,}")
    names = set()
    for src in sources:
        rows = ok = bad_hash = bad_pos = 0
        for k, rel, i, nm in read_name_rows(src):
            rows += 1
            if at_hash64(nm) != k:
                bad_hash += 1
                continue
            r = dirs.get(rel)
            if r is None or i is None or i >= r["N"] or r["h1"][i] != k:
                bad_pos += 1
                continue
            ok += 1
            names.add(nm)
        print(f"{src}: rows {rows:,}; passed {ok:,}; failed {bad_hash + bad_pos} "
              f"(wrong hash {bad_hash}, key not at file/index {bad_pos})")
    for src in candidates:
        with open(src, encoding="utf-8", errors="replace") as f:
            cand = {ln.strip() for ln in f if ln.strip()}
        print(f"{src}: candidate names {len(cand):,}")
        names |= cand
    rows, unplaced, collisions = build_name_rows(dirs, names)
    print(f"Names in: {len(names):,}; placed rows {len(rows):,}; distinct keys {len({r[0] for r in rows}):,}; "
          f"names with no key in any file {unplaced:,}; extra names for an already named key {collisions}")
    if out:
        gta6_paths.ensure_parent_dir(out, game_dir)
        write_name_rows(rows, out)
        print(f"Wrote {out}")
    return 0


SUBCOMMANDS = ("summary", "list", "decompress", "extract-dds", "survey", "etpf", "names")


def _normalize_argv(argv):
    """Support both `ttpf_inspect.py <ttpf> <cmd> ...` (original form) and
    `ttpf_inspect.py <cmd> [<ttpf>] ...` by moving a leading .ttpf path to just
    after the subcommand. Only --game-dir takes a value at top level."""
    argv = list(argv)
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--game-dir":
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        if tok in SUBCOMMANDS:
            return argv
        # First positional is not a subcommand: treat it as the .ttpf path.
        rest = argv[:i] + argv[i + 1:]
        for j in range(i, len(rest)):
            if rest[j] in SUBCOMMANDS:
                return rest[: j + 1] + [tok] + rest[j + 1:]
        return argv  # no subcommand: let argparse report it
    return argv


def main():
    ap = argparse.ArgumentParser(
        description="Inspect, decompress, and extract textures from GTA6 TTDB .ttpf (RDS5/ETPF) files",
        epilog="The .ttpf path may be given before or after the subcommand: "
               "`ttpf_inspect.py <ttpf> summary` or `ttpf_inspect.py summary [<ttpf>]`.",
    )
    ttpf_help = gta6_paths.archive_help(DEFAULT_REL, ".ttpf file")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def _common(p):
        p.add_argument("ttpf", nargs="?", help=ttpf_help + "; may also be given before the subcommand")
        gta6_paths.add_game_dir_arg(p, suppress=True)

    p_sum = sub.add_parser("summary")
    _common(p_sum)

    p_list = sub.add_parser("list")
    p_list.add_argument("--limit", type=int, default=30)
    _common(p_list)

    p_dec = sub.add_parser("decompress")
    gta6_paths.add_out_arg(p_dec, TOOL, default=None,
                           help_text="Output file path for decompressed stream "
                                     f"(default: {gta6_paths.default_out_dir(TOOL)}" + chr(92) + "<ttpf name>.rds5.bin)")
    _common(p_dec)

    p_ext = sub.add_parser("extract-dds", help="Extract Zlib-compressed textures as deswizzled DX10 .dds files")
    gta6_paths.add_out_arg(p_ext, TOOL, default=None,
                           help_text="Output directory for .dds files "
                                     f"(default: {gta6_paths.default_out_dir(TOOL)}" + chr(92) + "<ttpf name>)")
    p_ext.add_argument("--index", type=int, default=None, help="Extract a single texture by ETPF index")
    p_ext.add_argument("--limit", type=int, default=10, help="Max Zlib textures to extract when --index is omitted (0 = all)")
    p_ext.add_argument("--raw", action="store_true", help="Skip 4KB_S/64KB_S deswizzling")
    _common(p_ext)

    p_sv = sub.add_parser("survey", help="Codec x format / chunk-table tail / format / tile-mode survey of a TTDB folder")
    p_sv.add_argument("dir", nargs="?", help="Folder to walk (default: <game-dir>\\data\\ttdb)")
    p_sv.add_argument("--sample", type=int, default=64, help="Chunks per codec per file whose first bytes are read")
    gta6_paths.add_game_dir_arg(p_sv, suppress=True)

    p_et = sub.add_parser("etpf", help="ETPF directory checks over many .ttpf (secondary hashes, duplicate keys, "
                                       "extra_blob, padding, optional name list)")
    p_et.add_argument("dirs", nargs="*", help="Folders to walk (default: <game-dir>\\data\\ttdb and <game-dir>\\pack)")
    p_et.add_argument("--names", metavar="TSV", nargs="?", const=NAMES_TSV,
                      help="Check a name list (no value: tools/data/ttdb_texture_names.tsv). Rows "
                           "hash64/name/ttpf_file/index/folder under that header, or atHash64<TAB>file<TAB>index<TAB>name "
                           "(file relative to --game-dir, forward slashes)")
    p_et.add_argument("--limit", type=int, default=8, help="Files shown in the extra_blob bound table (0 = all)")
    gta6_paths.add_game_dir_arg(p_et, suppress=True)

    p_nm = sub.add_parser("names", help="Verify resolved texture names against the ETPF directories, add candidate "
                                         "names, and write the sorted name list (names and keys only)")
    p_nm.add_argument("dirs", nargs="*", help="Folders to walk (default: <game-dir>\\data\\ttdb and <game-dir>\\pack)")
    p_nm.add_argument("--from", dest="sources", action="append", default=[], metavar="TSV",
                      help="Name rows to re-verify (repeatable; default: tools/data/ttdb_texture_names.tsv). "
                           "Rows that fail the hash or position check are dropped")
    p_nm.add_argument("--candidates", action="append", default=[], metavar="TXT",
                      help="Plain text, one candidate name per line (repeatable); kept when at_hash64(name) is a key")
    p_nm.add_argument("--out", default=None, metavar="TSV",
                      help="Write the sorted list here (default: print counts only). To update the repo list, "
                           "pass tools/data/ttdb_texture_names.tsv")
    gta6_paths.add_game_dir_arg(p_nm, suppress=True)

    args = ap.parse_args(_normalize_argv(sys.argv[1:]))
    if args.cmd == "names":
        roots = args.dirs or [os.path.join(args.game_dir, "data", "ttdb"), os.path.join(args.game_dir, "pack")]
        cmd_names(args.game_dir, roots, args.sources or [NAMES_TSV], args.candidates, args.out)
        return
    if args.cmd == "etpf":
        roots = args.dirs or [os.path.join(args.game_dir, "data", "ttdb"), os.path.join(args.game_dir, "pack")]
        cmd_etpf(args.game_dir, roots, args.names, args.limit)
        return
    if args.cmd == "survey":
        cmd_survey(args.dir or os.path.join(args.game_dir, "data", "ttdb"), args.sample)
        return
    ttpf = gta6_paths.resolve_archive(args.ttpf, args.game_dir, DEFAULT_REL)
    stem = os.path.splitext(os.path.basename(ttpf))[0]
    if args.cmd == "summary":
        cmd_summary(ttpf)
    elif args.cmd == "list":
        cmd_list(ttpf, args.limit)
    elif args.cmd == "decompress":
        out = args.out or os.path.join(gta6_paths.default_out_dir(TOOL), f"{stem}.rds5.bin")
        gta6_paths.ensure_parent_dir(out, args.game_dir)
        cmd_decompress(ttpf, out)
    elif args.cmd == "extract-dds":
        out = args.out or gta6_paths.default_out_dir(TOOL, stem)
        gta6_paths.check_out_path(out, args.game_dir)
        cmd_extract_dds(ttpf, out, args.index, args.limit, args.raw)


if __name__ == "__main__":
    main()
