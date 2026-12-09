#!/usr/bin/env python3
"""Brute-force mission-ID text labels of the form <PREFIX><SUFFIX>.

A candidate ID is accepted only when BOTH joaat_lower(ID) and
joaat_lower(ID + confirm_suffix) (default "_DESC") are keys of the same text
table, i.e. a 64-bit match, so random collisions are negligible
(~N^2 / 2^64). SUFFIX is 1..--max-len characters from --alphabet.

  python tools/mission-replay/id_bruteforce.py --text D:/GTA6-work/mission-replay/text_data_lang0.tsv \
      --table 898 --prefix COM_KBOS_ --prefix AIR_ --max-len 5
"""
from __future__ import annotations

import argparse
import sys

M = 0xFFFFFFFF


def step(h: int, c: int) -> int:
    h = (h + c) & M
    h = (h + (h << 10)) & M
    return h ^ (h >> 6)


def fin(h: int) -> int:
    h = (h + (h << 3)) & M
    h ^= h >> 11
    return (h + (h << 15)) & M


def feed(h: int, s: str) -> int:
    for ch in s.lower().encode():
        h = step(h, ch)
    return h


def search(prefix: str, keys: set[int], alphabet: str, max_len: int, confirm: str):
    al = [ord(c) for c in alphabet.lower()]
    conf = confirm
    out = []
    h0 = feed(0, prefix)

    def rec(h: int, s: str, depth: int):
        for c in al:
            h2 = step(h, c)
            s2 = s + chr(c)
            if fin(h2) in keys and fin(feed(h2, conf)) in keys:
                out.append((prefix + s2).upper())
            if depth + 1 < max_len:
                rec(h2, s2, depth + 1)

    rec(h0, "", 0)
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--text", required=True, help="text_dump TSV")
    p.add_argument("--table", action="append", default=[], help="restrict keys to these table indices")
    p.add_argument("--prefix", action="append", required=True)
    p.add_argument("--alphabet", default="abcdefghijklmnopqrstuvwxyz")
    p.add_argument("--max-len", type=int, default=5)
    p.add_argument("--confirm", default="_DESC", help="second label suffix that must also exist")
    a = p.parse_args()
    keys: set[int] = set()
    text: dict[int, str] = {}
    with open(a.text, encoding="utf-8") as f:
        next(f)
        for line in f:
            t, _off, kh, txt = line.rstrip("\n").split("\t", 3)
            if a.table and t not in a.table:
                continue
            keys.add(int(kh, 16))
            text[int(kh, 16)] = txt
    for pre in a.prefix:
        for name in search(pre, keys, a.alphabet, a.max_len, a.confirm):
            h = fin(feed(0, name))
            print(f"{name}\t0x{h:08X}\t{text[h]}", flush=True)
        print(f"# done {pre}", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
