"""Find dispatch tables of absolute code pointers (.reloc DIR64 runs) whose slots all
land inside ONE .pdata function: the shape of a computed-goto / threaded interpreter
(e.g. a script VM). Read-only; prints addresses and counts only.
"""
import argparse, bisect, os, struct, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from gta6_paths import add_path_args  # noqa: E402
from jumptables import sections, pdata_funcs  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    add_path_args(ap, 'mission-replay')
    ap.add_argument('--exe')
    ap.add_argument('--min', type=int, default=60)
    ap.add_argument('--limit', type=int, default=20)
    a = ap.parse_args()
    exe = a.exe or os.path.join(a.game_dir, 'game_scarlett_master.exe')
    pe = open(exe, 'rb').read()
    secs = sections(pe)
    begins, ends = pdata_funcs(pe, secs)
    base = 0x140000000
    rel = next(x for x in secs if x[0] == '.reloc')

    def rva2off(rva):
        for _, va, vsz, raw, rsz in secs:
            if va <= rva < va + min(vsz, rsz):
                return raw + rva - va
        return None
    slots = []
    o, end = rel[3], rel[3] + rel[2]
    while o < end:
        page, size = struct.unpack_from('<II', pe, o)
        if size < 8:
            break
        for k in range((size - 8) // 2):
            e = struct.unpack_from('<H', pe, o + 8 + 2 * k)[0]
            if e >> 12 == 10:
                slots.append(page + (e & 0xFFF))
        o += size
    slots.sort()

    def func_of(rva):
        i = bisect.bisect_right(begins, rva) - 1
        if i >= 0 and begins[i] <= rva < ends[i]:
            return i
        return None
    rows = []
    i = 0
    while i < len(slots):
        j = i
        f0 = None
        dests = []
        while j < len(slots) and (j == i or slots[j] == slots[j - 1] + 8):
            off = rva2off(slots[j])
            if off is None:
                break
            tgt = struct.unpack_from('<Q', pe, off)[0] - base
            f = func_of(tgt)
            if f is None or (f0 is not None and f != f0):
                break
            f0 = f
            dests.append(tgt)
            j += 1
        if len(dests) >= a.min:
            rows.append((len(dests), len(set(dests)), slots[i], begins[f0], ends[f0]))
        i = max(j, i + 1)
    rows.sort(key=lambda r: -r[0])
    print(f'DIR64 runs with >= {a.min} slots all inside one .pdata function: {len(rows)}')
    print('  table_rva  slots distinct  func_begin  func_end   func_size')
    for n, d, t, b, e in rows[:a.limit]:
        print(f'0x{t:08X} {n:6d} {d:8d}  0x{b:08X}  0x{e:08X} {e-b:9,d}')


if __name__ == '__main__':
    main()
