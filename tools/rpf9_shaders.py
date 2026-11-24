import argparse
import os
import struct
import zlib
from collections import Counter

import gta6_paths
import stream_scan

TOOL = "rpf9_shaders"
DEFAULT_REL = "shaders.rpf"
SHADER_MARKER = b"\xe7\xdc\x0d\x00"


def iter_shaders(data):
    """Yield (offset, flag, name, comp_size, uncomp_size, comp_offset) for all intact SGD5 shaders.

    `data` is `bytes` or a `stream_scan.FileView` (bounded memory, same results).
    """
    pos = 0
    n = len(data)
    while True:
        idx = data.find(SHADER_MARKER, pos)
        if idx == -1:
            break
        pos = idx + 4
        if idx < 8 or idx + 12 > n:
            continue
        comp_sz1 = struct.unpack("<I", data[idx - 4 : idx])[0]
        comp_sz2, uncomp_sz = struct.unpack("<II", data[idx + 4 : idx + 12])
        if comp_sz1 != comp_sz2 or not (16 <= comp_sz1 <= 16 * 1024 * 1024) or uncomp_sz < comp_sz1:
            continue
        comp_off = idx + 12
        if comp_off + comp_sz1 > n:
            continue

        flag = data[idx - 5]
        name_end = idx - 6
        if data[name_end] != 0:
            continue

        name = None
        for back in range(1, 255):
            len_pos = name_end - back - 1
            if len_pos >= 0 and data[len_pos] == back + 1:
                cand = data[name_end - back : name_end]
                if all(32 <= b < 127 for b in cand):
                    name = cand.decode("ascii")
                    break
        if name is None:
            continue

        yield (idx, flag, name, comp_sz1, uncomp_sz, comp_off)


def count_zero_blocks(f, size: int, blk: int = 65536) -> int:
    """Bytes in all-zero `blk`-sized blocks of f[0:size] (stream read, one block at a time)."""
    zero_bytes = 0
    f.seek(0)
    for off in range(0, size, blk):
        b = f.read(min(blk, size - off))
        if b.count(0) == min(blk, size - off):
            zero_bytes += blk
    return zero_bytes


def cmd_summary(rpf_path: str):
    with stream_scan.FileView.open_path(rpf_path) as data:
        _summary(rpf_path, data)


def _summary(rpf_path: str, data):
    magic = data[:4]
    hdr_end, toc_end, hdr_meta = struct.unpack("<III", data[4:16])
    print(f"File: {rpf_path} ({len(data):,} bytes / {len(data)/1024/1024:.2f} MB)")
    print(f"Header: magic={magic!r} (RPF9), toc_end=0x{toc_end:X}, hdr_block_end=0x{hdr_end:X}, meta=0x{hdr_meta:X}")

    # Count zeroed vs intact data
    with open(rpf_path, "rb") as zf:
        zero_bytes = count_zero_blocks(zf, len(data))
    print(f"Data integrity: {(len(data)-zero_bytes)/1024/1024:.2f} MB intact, {zero_bytes/1024/1024:.2f} MB zero-filled")

    # Shaders
    shaders = list(iter_shaders(data))
    ok = 0
    bad = 0
    flags = Counter()
    prefixes = Counter()
    for idx, flag, name, csz, usz, coff in shaders:
        flags[flag] += 1
        pref = name.split("_")[0] if "_" in name else name
        prefixes[pref] += 1
        try:
            out = zlib.decompress(data[coff : coff + csz], -15)
            if len(out) == usz and out[:4] == b"DXBC":
                ok += 1
            else:
                bad += 1
        except Exception:
            bad += 1

    print(f"Intact SGD5 shaders found: {len(shaders):,} (verified DXBC: {ok:,}, failed/truncated: {bad:,})")
    print("Flags:", {hex(k): v for k, v in flags.most_common()})
    print("Top shader groups/prefixes:")
    for k, v in prefixes.most_common(15):
        print(f"  {k:<24s} {v:5d}")


def cmd_list(rpf_path: str, pattern: str, limit: int):
    with stream_scan.FileView.open_path(rpf_path) as data:
        _list(data, pattern, limit)


def _list(data, pattern: str, limit: int):
    pat = pattern.lower() if pattern else ""
    shown = 0
    total = 0
    for idx, flag, name, csz, usz, coff in iter_shaders(data):
        if not pat or pat in name.lower():
            total += 1
            if shown < limit:
                print(f"0x{idx:08X}  flag=0x{flag:02X}  {usz:7d}B  {name}")
                shown += 1
    print(f"Matched {total:,} shaders (shown {shown:,}).")


def cmd_extract(rpf_path: str, out_dir: str, pattern: str, limit: int):
    os.makedirs(out_dir, exist_ok=True)
    with stream_scan.FileView.open_path(rpf_path) as data:
        _extract(data, out_dir, pattern, limit)


def _extract(data, out_dir: str, pattern: str, limit: int):
    pat = pattern.lower() if pattern else ""
    extracted = 0
    failed = 0
    for idx, flag, name, csz, usz, coff in iter_shaders(data):
        if pat and pat not in name.lower():
            continue
        if limit and extracted >= limit:
            break
        try:
            out = zlib.decompress(data[coff : coff + csz], -15)
            safe_name = name.replace(":", "__").replace("/", "_").replace("\\", "_")
            out_path = os.path.join(out_dir, f"{safe_name}_{idx:08X}.dxbc")
            with open(out_path, "wb") as wf:
                wf.write(out)
            extracted += 1
        except Exception:
            failed += 1
    print(f"Extracted {extracted:,} DXBC shaders to {out_dir} (failed/truncated: {failed:,}).")


def main():
    ap = argparse.ArgumentParser(description="Inspect and extract shaders from GTA6 Xbox shaders.rpf (RPF9/SGD5)")
    ap.add_argument("--rpf", default=None, help=gta6_paths.archive_help(DEFAULT_REL, "shaders.rpf"))
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def _common(p):
        # Positional form (`rpf9_shaders.py summary <rpf>`) in addition to the top-level --rpf.
        p.add_argument("rpf_pos", nargs="?", metavar="rpf", help=gta6_paths.archive_help(DEFAULT_REL, "shaders.rpf"))
        gta6_paths.add_game_dir_arg(p, suppress=True)

    p_sum = sub.add_parser("summary")
    _common(p_sum)

    p_list = sub.add_parser("list")
    p_list.add_argument("--filter", default="", help="Case-insensitive substring filter")
    p_list.add_argument("--limit", type=int, default=50)
    _common(p_list)

    p_ext = sub.add_parser("extract")
    gta6_paths.add_out_arg(p_ext, TOOL, help_text="Output directory for .dxbc files")
    p_ext.add_argument("--filter", default="", help="Case-insensitive substring filter")
    p_ext.add_argument("--limit", type=int, default=0, help="Max shaders to extract (0 = all)")
    _common(p_ext)

    args = ap.parse_args()
    rpf = gta6_paths.resolve_archive(args.rpf_pos or args.rpf, args.game_dir, DEFAULT_REL)
    if args.cmd == "summary":
        cmd_summary(rpf)
    elif args.cmd == "list":
        cmd_list(rpf, args.filter, args.limit)
    elif args.cmd == "extract":
        gta6_paths.check_out_path(args.out, args.game_dir)
        cmd_extract(rpf, args.out, args.filter, args.limit)


if __name__ == "__main__":
    main()
