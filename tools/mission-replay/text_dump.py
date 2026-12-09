#!/usr/bin/env python3
"""Dump every PRD0 localization text table of one language to a TSV.

Each PRD0 table is one "text block" (in GTA V terms, one mission/feature text
block). Rows: table_index, table_offset, key_hash, text. Label names are hashed
(atStringHash of the label) and are not stored.

Reuses tools/packs_inspect.py (find_nested_rpf9s, reassemble_paged_zlib,
parse_prd0_text_table, iter_text_table_entries).

  python tools/mission-replay/text_dump.py dump --lang-index 0 --out D:/GTA6-work/mission-replay
  python tools/mission-replay/text_dump.py dump --archive pack/shared_minigame000/shared_minigame000.rpf
  python tools/mission-replay/text_dump.py dump --archive pack/story000/story000.rpf --nested-offset 0x3578A8000
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import gta6_paths  # noqa: E402
import packs_inspect as pi  # noqa: E402


def iter_tables(path: str, lang_index: int, nested_offset: int | None = None):
    langs = pi.find_nested_rpf9s(path, key_filter=0x5A5B4C6F)
    if nested_offset is not None:
        langs = [x for x in langs if x["offset"] == nested_offset]
        lang_index = 0
    if not langs:
        return
    info = langs[lang_index]
    start = info["offset"]
    with open(path, "rb") as f:
        f.seek(start)
        chunk = f.read(min(info["approx_span"], 64 * 1024 * 1024))
    pos = 0
    t = 0
    while True:
        zi = chunk.find(b"\x78\xda", pos)
        if zi == -1:
            break
        pos = zi + 2
        try:
            full, end_pos = pi.reassemble_paged_zlib(chunk, zi, max_read=16 << 20)
        except Exception:
            continue
        if not full:
            continue
        meta = pi.parse_prd0_text_table(full)
        if meta is None:
            continue
        pos = max(pos, end_pos)
        entries = list(pi.iter_text_table_entries(full, meta))
        yield t, start + zi, meta["count"], entries
        t += 1


def cmd_dump(a) -> int:
    path = gta6_paths.resolve_archive(a.archive, a.game_dir, "data.rpf")
    out = gta6_paths.ensure_out_dir(a.out, a.game_dir)
    tag = os.path.splitext(os.path.basename(path))[0]
    fn = os.path.join(out, f"text_{tag}_lang{a.lang_index}.tsv")
    n_t = n_s = 0
    with open(fn, "w", encoding="utf-8", newline="\n") as o:
        o.write("table_index\ttable_offset\tkey_hash\ttext\n")
        for t, off, cnt, entries in iter_tables(path, a.lang_index, int(a.nested_offset, 0) if a.nested_offset else None):
            n_t += 1
            for kh, _h2, text in entries:
                n_s += 1
                text = text.replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "\\r").replace("\n", "\\n")
                o.write(f"{t}\t0x{off:08X}\t0x{kh:08X}\t{text}\n")
    print(f"{path}: lang {a.lang_index}: {n_t} tables, {n_s} strings -> {fn}")
    return 0


def cmd_gaps(a) -> int:
    """List non-zlib, non-zero regions (> --min bytes) inside each language RPF9.

    These are payloads the text parser cannot read (high-entropy, so
    Hypothesis: encrypted-at-rest entries like the .ysc scripts)."""
    import math
    import zlib
    from collections import Counter

    path = gta6_paths.resolve_archive(a.archive, a.game_dir, "data.rpf")
    langs = pi.find_nested_rpf9s(path, key_filter=0x5A5B4C6F)
    if a.nested_offset:
        langs = [x for x in langs if x["offset"] == int(a.nested_offset, 0)]
    with open(path, "rb") as f:
        for info in langs:
            if info["entry_count"] < 1000:
                continue
            start = info["offset"]
            f.seek(start)
            b = f.read(min(info["approx_span"], 64 << 20))
            covered = []
            i = 0
            while True:
                zi = b.find(b"\x78\xda", i)
                if zi < 0:
                    break
                i = zi + 2
                d = zlib.decompressobj()
                try:
                    d.decompress(b[zi : zi + (16 << 20)])
                except zlib.error:
                    continue
                if not d.eof:
                    continue
                end = zi + len(b[zi : zi + (16 << 20)]) - len(d.unused_data)
                covered.append((zi, end))
                i = end
            prev = 0x1000
            for s_, e_ in covered + [(len(b), len(b))]:
                g = b[prev:s_]
                nz = len(g) - g.count(0)
                if nz > a.min:
                    c = Counter(g)
                    ent = -sum(v / len(g) * math.log2(v / len(g)) for v in c.values())
                    print(f"lang@0x{start:X} entries={info['entry_count']} gap 0x{start + prev:X}..0x{start + s_:X} "
                          f"nonzero={nz} entropy={ent:.2f}")
                prev = max(prev, e_)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dump", help="dump all text tables of one language to TSV")
    gta6_paths.add_path_args(d, "mission-replay")
    d.add_argument("--archive", default="data.rpf", help="archive relative to --game-dir (default data.rpf)")
    d.add_argument("--lang-index", type=int, default=0, help="0 = american")
    d.add_argument("--nested-offset", default="", help="absolute offset of the language RPF9 to dump "
                   "(story000.rpf american = 0x3578A8000); overrides --lang-index")
    d.set_defaults(fn=cmd_dump)
    g = sub.add_parser("gaps", help="list unreadable (non-zlib) regions inside language RPF9s")
    gta6_paths.add_game_dir_arg(g)
    g.add_argument("--archive", default="data.rpf")
    g.add_argument("--nested-offset", default="")
    g.add_argument("--min", type=int, default=4096, help="minimum non-zero bytes to report")
    g.set_defaults(fn=cmd_gaps)
    a = p.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
