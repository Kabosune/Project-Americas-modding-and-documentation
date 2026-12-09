#!/usr/bin/env python3
"""Search for byte strings inside every zlib (78 DA / 78 9C / 78 01) stream of an archive.

RPF9 payload TOCs are encrypted, but most payloads are plain 64 KB-paged zlib
streams. This streams the archive in 64 MB windows, inflates every stream it
finds and reports which needles occur in which stream (absolute offset).
Matches spanning two 64 KB pages are missed (Hypothesis-grade negative results).

  python tools/mission-replay/zlib_grep.py data.rpf "Gone Fishing" "Lab Fees"
  python tools/mission-replay/zlib_grep.py pack/story000/story000_script.rpf --utf16 "Gone Fishing"
"""
from __future__ import annotations

import argparse
import os
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import gta6_paths  # noqa: E402

WIN = 64 << 20
HEADS = (b"\x78\xda", b"\x78\x9c", b"\x78\x01")


def scan(path: str, needles: list[bytes], start: int = 0, end: int = 0, context: int = 0):
    size = os.path.getsize(path)
    end = end or size
    with open(path, "rb") as f:
        off = start
        while off < end:
            f.seek(off)
            buf = f.read(min(WIN + (1 << 20), end - off))
            lim = min(WIN, len(buf))
            pos = 0
            while pos < lim:
                cands = [buf.find(h, pos, lim) for h in HEADS]
                cands = [c for c in cands if c >= 0]
                if not cands:
                    break
                zi = min(cands)
                pos = zi + 2
                d = zlib.decompressobj()
                try:
                    data = d.decompress(buf[zi : zi + (1 << 20)], 1 << 22)
                except zlib.error:
                    continue
                if not d.eof or len(data) < 16:
                    continue
                for n in needles:
                    i = data.find(n)
                    while i >= 0:
                        ctx = data[max(0, i - context) : i + len(n) + context] if context else b""
                        yield off + zi, len(data), n, i, ctx
                        i = data.find(n, i + 1)
                pos = zi + 2 + max(0, len(buf[zi : zi + (1 << 20)]) - len(d.unused_data) - 2)
            off += WIN


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    gta6_paths.add_game_dir_arg(p)
    p.add_argument("archive", help="archive (relative to --game-dir or absolute)")
    p.add_argument("needles", nargs="+")
    p.add_argument("--utf16", action="store_true", help="also search UTF-16LE forms")
    p.add_argument("--start", default="0")
    p.add_argument("--end", default="0")
    p.add_argument("--context", type=int, default=0, help="print N bytes of context around hits")
    a = p.parse_args()
    path = gta6_paths.resolve_archive(a.archive, a.game_dir, "data.rpf")
    nd = [n.encode() for n in a.needles]
    if a.utf16:
        nd += [n.encode("utf-16le") for n in a.needles]
    hits = 0
    for zoff, dlen, n, i, ctx in scan(path, nd, int(a.start, 0), int(a.end, 0), a.context):
        hits += 1
        print(f"stream@0x{zoff:X} len={dlen} +0x{i:X} {n!r}" + (f" ctx={ctx!r}" if a.context else ""))
    print(f"{hits} hits", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
