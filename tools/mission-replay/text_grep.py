"""Regex-search the American English PRD0 text tables (data.rpf) and print
table offset, label hash and text. Reuses tools/packs_inspect.py parsers.
Read-only. Used by docs/mission-replay/mechanism.md (UI strings for
replay / retry / checkpoint / skip flows)."""
import argparse, os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import packs_inspect as pi  # noqa: E402
from gta6_paths import add_path_args  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    add_path_args(ap, 'mission-replay')
    ap.add_argument('pattern', help='Python regex (case-insensitive)')
    ap.add_argument('--lang-index', type=int, default=0,
                    help='nested localization RPF9 index (default 0 = american in data.rpf)')
    ap.add_argument('--all-nested', action='store_true',
                    help='scan every nested 0x5A5B4C6F RPF9 (e.g. pack/story000/story000.rpf)')
    ap.add_argument('--rpf', help='default <game-dir>\\data.rpf')
    ap.add_argument('--max-len', type=int, default=300)
    ap.add_argument('--limit', type=int, default=200)
    a = ap.parse_args()
    rx = re.compile(a.pattern, re.I)
    path = a.rpf or os.path.join(a.game_dir, 'data.rpf')
    langs = pi.find_nested_rpf9s(path, key_filter=0x5A5B4C6F)
    n = total = tables = 0
    for info in (langs if a.all_nested else [langs[a.lang_index]]):
        with open(path, 'rb') as f:
            f.seek(info['offset'])
            chunk = f.read(min(info['approx_span'], 64 * 1024 * 1024))
        t, c, m = scan_chunk(chunk, info, rx, a, n)
        tables += t; total += c; n += m
    print(f'nested archives {len(langs) if a.all_nested else 1}, tables {tables}, strings {total}, matches {n}')


def scan_chunk(chunk, info, rx, a, n0):
    pos = 0
    n = total = tables = 0
    while True:
        zi = chunk.find(b'\x78\xda', pos)
        if zi < 0:
            break
        pos = zi + 2
        try:
            full, end_pos = pi.reassemble_paged_zlib(chunk, zi, max_read=16 * 1024 * 1024)
            meta = pi.parse_prd0_text_table(full) if full else None
        except Exception:
            continue
        if meta is None:
            continue
        pos = max(pos, end_pos)
        tables += 1
        for kh, _h2, text in pi.iter_text_table_entries(full, meta):
            total += 1
            if len(text) <= a.max_len and rx.search(text):
                n += 1
                if n0 + n <= a.limit:
                    print(f'0x{info["offset"] + zi:08X} 0x{kh:08X} {text!r}')
    return tables, total, n


if __name__ == '__main__':
    main()
