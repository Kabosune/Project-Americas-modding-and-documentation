import argparse
import struct

import gta6_paths
import stream_scan

PSO_WINDOW = 262144  # max compressed bytes inflated per PSIN candidate


def parse_pso(buf: bytes):
    pos = 0
    sections = []
    while pos + 8 <= len(buf):
        magic = buf[pos : pos + 4]
        sz = struct.unpack_from(">I", buf, pos + 4)[0]
        if not all(32 <= b < 127 for b in magic) or sz < 8 or pos + sz > len(buf):
            break
        sections.append((magic.decode("ascii"), pos, sz))
        pos += sz
    return sections


def main():
    ap = argparse.ArgumentParser(description="Scan an RPF9 archive for unencrypted RAGE 9 PSO (PSIN/LSCH/LENM) binary metadata")
    ap.add_argument("rpf", nargs="?", help="Path to RPF9 file, e.g. data.rpf or levels.rpf (default: <game-dir>\\data.rpf)")
    gta6_paths.add_game_dir_arg(ap)
    ap.add_argument("--limit", type=int, default=15, help="Max PSO files to display")
    ap.add_argument("--max-mb", type=int, default=32, help="Max MB to scan (0 = whole file, streamed)")
    args = ap.parse_args()
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, "data.rpf")

    max_bytes = args.max_mb * 1024 * 1024 if args.max_mb > 0 else 0
    with stream_scan.FileView.open_path(args.rpf, max_bytes) as data:
        scan(data, args)


def scan(data, args):
    """Scan `data` (bytes or stream_scan.FileView) for zlib-compressed PSIN files and print them."""
    pos = 0
    found = 0
    while True:
        idx = data.find(b"\x78\xda", pos)
        if idx == -1:
            break
        pos = idx + 2
        try:
            out, _, _ = stream_scan.inflate(data, idx, PSO_WINDOW)
        except Exception:
            continue
        if out[:4] != b"PSIN":
            continue
        secs = parse_pso(out)
        if not secs:
            continue
        found += 1
        if found <= args.limit:
            sec_str = ", ".join(f"{m}({s}B)" for m, _, s in secs)
            print(f"[PSO #{found:3d}] @ 0x{idx:08X}  total={len(out):6,d}B  sections: {sec_str}")

    print(f"\nScanned {len(data)/1024/1024:.1f} MB of {args.rpf}: found {found:,} RAGE 9 PSO files.")


if __name__ == "__main__":
    main()
