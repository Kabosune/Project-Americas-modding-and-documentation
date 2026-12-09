#!/usr/bin/env python3
"""Resolve hashed PRD0 text labels (joaat lowercase) to label names.

1. `harvest`: inflate every zlib stream of the given archives, keep the ones
   that look like text (XML / meta), and collect identifier tokens
   ([A-Za-z0-9_]{3,}). Every contiguous underscore-segment run of a token is a
   candidate too (LO_BIL_BOSS_HITMAN -> BIL_BOSS, BOSS_HITMAN, ...). Also adds
   the repo's hash_resolver cache strings if present. Writes a candidate list.
2. `resolve`: hash candidates (+ optional suffixes such as _DESC_PM) and match
   them against the key_hash column of a text_dump TSV.

  python tools/mission-replay/label_resolve.py harvest --out D:/GTA6-work/mission-replay common.rpf data.rpf
  python tools/mission-replay/label_resolve.py resolve --out D:/GTA6-work/mission-replay \
      --text D:/GTA6-work/mission-replay/text_data_lang0.tsv
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import gta6_paths  # noqa: E402
from hash_resolver import joaat_lower  # noqa: E402

TOKEN = re.compile(rb"[A-Za-z][A-Za-z0-9_]{2,80}")
WIN = 64 << 20


def text_streams(path: str):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        off = 0
        while off < size:
            f.seek(off)
            buf = f.read(min(WIN + (1 << 20), size - off))
            lim = min(WIN, len(buf))
            pos = 0
            while True:
                zi = buf.find(b"\x78\xda", pos, lim)
                if zi < 0:
                    break
                pos = zi + 2
                d = zlib.decompressobj()
                try:
                    data = d.decompress(buf[zi : zi + (2 << 20)], 8 << 20)
                except zlib.error:
                    continue
                if len(data) < 64:
                    continue
                sample = data[:4096]
                printable = sum(1 for c in sample if 32 <= c < 127 or c in (9, 10, 13))
                if printable / len(sample) > 0.9:
                    yield data
            off += WIN


def segments(tok: str):
    parts = [p for p in tok.split("_") if p]
    out = {tok}
    for i in range(len(parts)):
        for j in range(i + 1, min(len(parts), i + 8) + 1):
            out.add("_".join(parts[i:j]))
    return out


def cmd_harvest(a) -> int:
    out = gta6_paths.ensure_out_dir(a.out, a.game_dir)
    toks: set[str] = set()
    for arc in a.archives:
        path = gta6_paths.resolve_archive(arc, a.game_dir, "common.rpf")
        n = 0
        for data in text_streams(path):
            n += 1
            for m in TOKEN.finditer(data):
                toks.add(m.group().decode())
        print(f"{path}: {n} text streams, {len(toks)} tokens so far", file=sys.stderr)
    cands: set[str] = set()
    for t in toks:
        cands |= segments(t)
    cache = a.cache or os.path.join(gta6_paths.WORK_ROOT, "hash_resolver", "gta6_hash_cache.json")
    if os.path.exists(cache):
        cands |= set(json.load(open(cache, encoding="utf-8")).get("strings", []))
    fn = os.path.join(out, "label_candidates.txt")
    with open(fn, "w", encoding="utf-8") as o:
        for c in sorted(cands):
            o.write(c + "\n")
    print(f"{len(cands)} candidates -> {fn}")
    return 0


def cmd_resolve(a) -> int:
    out = gta6_paths.ensure_out_dir(a.out, a.game_dir)
    keys: dict[int, list[str]] = {}
    with open(a.text, encoding="utf-8") as f:
        next(f)
        for line in f:
            t, off, kh, txt = line.rstrip("\n").split("\t", 3)
            keys.setdefault(int(kh, 16), []).append(f"{t}\t{txt}")
    cand_file = a.candidates or os.path.join(out, "label_candidates.txt")
    cands = [c.strip() for c in open(cand_file, encoding="utf-8") if c.strip()]
    suffixes = [""] + [s for s in a.suffix]
    res: dict[int, str] = {}
    for c in cands:
        for s in suffixes:
            name = c + s
            h = joaat_lower(name)
            if h in keys:
                prev = res.get(h)
                # prefer UPPER_CASE spellings
                if prev is None or (name.isupper() and not prev.isupper()):
                    res[h] = name
    fn = a.result or os.path.join(out, "labels_resolved.tsv")
    with open(fn, "w", encoding="utf-8", newline="\n") as o:
        o.write("key_hash\tlabel\ttable_index\ttext\n")
        for h, name in sorted(res.items(), key=lambda x: x[1].upper()):
            for row in keys[h]:
                o.write(f"0x{h:08X}\t{name.upper()}\t{row}\n")
    print(f"{len(res)} of {len(keys)} label hashes resolved -> {fn}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("harvest", help="collect identifier candidates from plaintext payloads")
    gta6_paths.add_path_args(h, "mission-replay")
    h.add_argument("archives", nargs="+")
    h.add_argument("--cache", default="", help="hash_resolver cache JSON (default D:/GTA6-work/hash_resolver/...)")
    h.set_defaults(fn=cmd_harvest)
    r = sub.add_parser("resolve", help="match candidates against text_dump TSV key hashes")
    gta6_paths.add_path_args(r, "mission-replay")
    r.add_argument("--text", required=True, help="text_dump TSV")
    r.add_argument("--candidates", default="")
    r.add_argument("--result", default="")
    r.add_argument("--suffix", action="append", default=[], help="extra suffix to try (repeatable)")
    r.set_defaults(fn=cmd_resolve)
    a = p.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
