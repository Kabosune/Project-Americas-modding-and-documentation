#!/usr/bin/env python3
"""Map mission IDs to their per-mission text tables via prefixed objective labels.

Mission text tables (data.rpf american_final.rpf) key their strings with
labels of the form <MISSION_ID>_<SOMETHING> (verified example:
BIL_PRECI_DEPUTY -> table 713 "Deputy"). For every mission ID and every word
from a candidate list, hash "<ID>_<word>" (joaat lowercase) and record hits.
A table that collects several hits for one ID is that mission's text block.

Each single hit is a 32-bit match (random-collision odds ~ keys/2^32 per try),
so the tool reports per-(ID, table) hit counts; treat 1-hit pairs as weak.

  python tools/mission-replay/table_map.py --text D:/GTA6-work/mission-replay/text_data_lang0.tsv \
      --ids ids.txt --words D:/GTA6-work/mission-replay/label_candidates.txt --out D:/GTA6-work/mission-replay
"""
from __future__ import annotations

import argparse
import collections
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import gta6_paths  # noqa: E402
from id_bruteforce import feed, fin  # noqa: E402

WORD = re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+){0,2}$")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    gta6_paths.add_path_args(p, "mission-replay")
    p.add_argument("--text", required=True)
    p.add_argument("--ids", required=True, help="file with one mission ID per line (first column)")
    p.add_argument("--words", required=True, help="candidate list (label_candidates.txt)")
    p.add_argument("--exclude-table", action="append", default=["898"],
                   help="tables to ignore (default: the global table 898)")
    p.add_argument("--max-word", type=int, default=24)
    p.add_argument("--text-words", action="store_true",
                   help="also derive words from each table's own strings (single words and "
                        "adjacent word pairs, upper-cased) and only test them against that table")
    a = p.parse_args()
    out = gta6_paths.ensure_out_dir(a.out, a.game_dir)

    keys: dict[int, list[tuple[str, str]]] = collections.defaultdict(list)
    with open(a.text, encoding="utf-8") as f:
        next(f)
        for line in f:
            t, _o, kh, txt = line.rstrip("\n").split("\t", 3)
            if t in a.exclude_table:
                continue
            keys[int(kh, 16)].append((t, txt))
    ids = sorted({ln.split()[0].strip().upper() for ln in open(a.ids, encoding="utf-8") if ln.strip()})
    words = sorted({w.strip() for w in open(a.words, encoding="utf-8")
                    if WORD.match(w.strip()) and len(w.strip()) <= a.max_word})
    print(f"{len(ids)} ids x {len(words)} words", file=sys.stderr)

    hits = []
    for mid in ids:
        h0 = feed(0, mid + "_")
        for w in words:
            h = fin(feed(h0, w))
            if h in keys:
                for t, txt in keys[h]:
                    hits.append((mid, f"{mid}_{w}", t, f"0x{h:08X}", txt))
    with open(os.path.join(out, "objective_labels.tsv"), "w", encoding="utf-8", newline="\n") as o:
        o.write("mission_id\tlabel\ttable_index\tkey_hash\ttext\n")
        for r in hits:
            o.write("\t".join(r) + "\n")
    if a.text_words:
        per_table: dict[str, dict[int, str]] = collections.defaultdict(dict)
        for h, lst in keys.items():
            for t, txt in lst:
                per_table[t][h] = txt
        base = ["PASS", "FAIL", "TITLE", "NAME", "GOD", "OBJ", "HELP", "LEAVE", "RETURN", "LOSE", "DEAD",
                "DIED", "DESTROYED", "ABANDON", "SPOOKED", "STUCK", "COPS", "LOSE_COPS", "WANTED"]
        for t, kmap in per_table.items():
            ws = set(base)
            for txt in kmap.values():
                clean = re.sub(r"~[^~]*~", " ", txt)
                toks = [w.upper() for w in re.findall(r"[A-Za-z0-9]+", clean)]
                ws.update(toks)
                ws.update(f"{x}_{y}" for x, y in zip(toks, toks[1:]))
            ws = {w for w in ws if len(w) <= a.max_word}
            for mid in ids:
                h0 = feed(0, mid + "_")
                for w in ws:
                    h = fin(feed(h0, w))
                    if h in kmap:
                        hits.append((mid, f"{mid}_{w}", t, f"0x{h:08X}", kmap[h]))
        hits = sorted(set(hits))
        with open(os.path.join(out, "objective_labels.tsv"), "w", encoding="utf-8", newline="\n") as o:
            o.write("mission_id\tlabel\ttable_index\tkey_hash\ttext\n")
            for r in hits:
                o.write("\t".join(r) + "\n")
    votes = collections.Counter((m, t) for m, _l, t, _h, _x in hits)
    with open(os.path.join(out, "id_table_votes.tsv"), "w", encoding="utf-8", newline="\n") as o:
        o.write("mission_id\ttable_index\thits\n")
        for (m, t), n in sorted(votes.items(), key=lambda x: (x[0][0], -x[1])):
            o.write(f"{m}\t{t}\t{n}\n")
    print(f"{len(hits)} label hits, {len(votes)} (id, table) pairs -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
