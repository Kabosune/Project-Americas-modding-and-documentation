"""List (32-bit hash, handler RVA) pairs passed to a registration routine in
game_scarlett_master.exe, and test candidate names against them with joaat.

Pattern (clang x64, static initializers): `lea rcx,[rip+handler]` and
`mov edx,imm32` shortly before `call <routine>`. Read-only; prints hashes and
RVAs only. See docs/mission-replay/mechanism.md.
"""
import argparse, os, struct, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from gta6_paths import add_path_args  # noqa: E402
from jumptables import sections  # noqa: E402


def joaat(s: str) -> int:
    h = 0
    for c in s.lower().encode():
        h = (h + c) & 0xFFFFFFFF
        h = (h + (h << 10)) & 0xFFFFFFFF
        h ^= h >> 6
    h = (h + (h << 3)) & 0xFFFFFFFF
    h ^= h >> 11
    return (h + (h << 15)) & 0xFFFFFFFF


def scan(pe, text, routines):
    t_va, t_raw, t_sz = text[1], text[3], text[4]
    code = pe[t_raw:t_raw + t_sz]
    out = []
    i = 0
    while True:
        i = code.find(b'\xe8', i + 1)
        if i < 0 or i + 5 > len(code):
            break
        tgt = t_va + i + 5 + struct.unpack_from('<i', code, i + 1)[0]
        if tgt not in routines:
            continue
        win = code[max(0, i - 24):i]
        h = hnd = None
        for k in range(len(win) - 5, -1, -1):
            if h is None and win[k] == 0xBA:
                h = struct.unpack_from('<I', win, k + 1)[0]
            if hnd is None and k + 7 <= len(win) and win[k] == 0x48 and win[k + 1] == 0x8D and win[k + 2] == 0x0D:
                site = t_va + i - len(win) + k
                hnd = site + 7 + struct.unpack_from('<i', win, k + 3)[0]
        if h is not None:
            out.append((tgt, t_va + i, h, hnd))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    add_path_args(ap, 'mission-replay')
    ap.add_argument('--exe')
    ap.add_argument('--routine', action='append', default=None,
                    help='registration routine RVA (repeatable; default 0x01BB1C30 and 0x01BB1CF0)')
    ap.add_argument('--names', help='text file, one candidate name per line')
    ap.add_argument('--name', action='append', default=[], help='candidate name (repeatable)')
    ap.add_argument('--list', type=int, default=0, help='print the first N pairs')
    a = ap.parse_args()
    exe = a.exe or os.path.join(a.game_dir, 'game_scarlett_master.exe')
    pe = open(exe, 'rb').read()
    text = next(x for x in sections(pe) if x[0] == '.text')
    routines = {int(r, 16) for r in (a.routine or ['0x01BB1C30', '0x01BB1CF0'])}
    pairs = scan(pe, text, routines)
    by_hash = {}
    for r, site, h, hnd in pairs:
        by_hash.setdefault(h, []).append((r, site, hnd))
    print(f'registration calls: {len(pairs)}  distinct hashes: {len(by_hash)}  '
          f'with handler lea: {sum(1 for p in pairs if p[3] is not None)}')
    for r in sorted(routines):
        print(f'  routine 0x{r:08X}: {sum(1 for p in pairs if p[0] == r)} calls')
    for r, site, h, hnd in pairs[:a.list]:
        print(f'  call 0x{site:08X} -> 0x{r:08X}  hash 0x{h:08X}  handler ' + (f'0x{hnd:08X}' if hnd else '-'))
    names = list(a.name)
    if a.names:
        names += [l.strip() for l in open(a.names, encoding='utf-8') if l.strip() and not l.startswith('#')]
    hits = 0
    for n in names:
        h = joaat(n)
        if h in by_hash:
            hits += 1
            for r, site, hnd in by_hash[h]:
                print(f'  HIT {n:40s} 0x{h:08X} handler ' + (f'0x{hnd:08X}' if hnd else '-') + f' (call 0x{site:08X})')
    if names:
        print(f'names tested: {len(names)}  hits: {hits}')


if __name__ == '__main__':
    main()
