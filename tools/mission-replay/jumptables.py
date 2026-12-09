"""Find switch jump tables (int32 entries relative to the table base, clang x64 style)
in game_scarlett_master.exe and rank them by case count.

Read-only. Prints addresses and counts only (no disassembly). Used by
docs/mission-replay/mechanism.md to locate the script VM interpreter loop.
"""
import argparse, bisect, os, struct, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from gta6_paths import add_path_args  # noqa: E402


def sections(pe):
    e = struct.unpack_from('<I', pe, 0x3C)[0]
    n = struct.unpack_from('<H', pe, e + 6)[0]
    opt = struct.unpack_from('<H', pe, e + 20)[0]
    out = []
    for i in range(n):
        o = e + 24 + opt + 40 * i
        name = pe[o:o + 8].rstrip(b'\0').decode()
        vsz, va, rsz, raw = struct.unpack_from('<4I', pe, o + 8)
        out.append((name, va, vsz, raw, rsz))
    return out


def pdata_funcs(pe, secs):
    s = next(x for x in secs if x[0] == '.pdata')
    begins, ends = [], []
    for o in range(s[3], s[3] + s[4] - 11, 12):
        b, en, _ = struct.unpack_from('<3I', pe, o)
        if b == 0:
            break
        begins.append(b); ends.append(en)
    return begins, ends


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    add_path_args(ap, 'mission-replay')
    ap.add_argument('--exe', help='explicit exe path')
    ap.add_argument('--min', type=int, default=100, help='minimum case count (default 100)')
    ap.add_argument('--limit', type=int, default=20)
    a = ap.parse_args()
    exe = a.exe or os.path.join(a.game_dir, 'game_scarlett_master.exe')
    pe = open(exe, 'rb').read()
    secs = sections(pe)
    text = next(x for x in secs if x[0] == '.text')
    rdata = next(x for x in secs if x[0] == '.rdata')
    begins, ends = pdata_funcs(pe, secs)

    def rva2off(rva):
        for _, va, vsz, raw, rsz in secs:
            if va <= rva < va + max(vsz, rsz):
                return raw + rva - va
        return None

    def func_of(rva):
        i = bisect.bisect_right(begins, rva) - 1
        if i >= 0 and begins[i] <= rva < ends[i]:
            return begins[i], ends[i]
        return None

    t_raw, t_va, t_sz = text[3], text[1], text[4]
    code = pe[t_raw:t_raw + t_sz]
    seen = {}
    # lea r64, [rip+disp32]: REX.W(48/4C) 8D modrm(00 rrr 101)
    i = 0
    while True:
        i = code.find(b'\x8d', i + 1)
        if i < 0:
            break
        if code[i - 1] not in (0x48, 0x4C):
            continue
        m = code[i + 1]
        if (m & 0xC7) != 0x05:
            continue
        disp = struct.unpack_from('<i', code, i + 2)[0]
        ins_rva = t_va + i - 1
        tgt = ins_rva + 7 + disp
        if not (rdata[1] <= tgt < rdata[1] + rdata[2]) and not (t_va <= tgt < t_va + t_sz):
            continue
        if tgt in seen:
            continue
        f = func_of(ins_rva)
        if not f:
            continue
        off = rva2off(tgt)
        if off is None:
            continue
        n = 0
        while off + 4 * n + 4 <= len(pe):
            v = struct.unpack_from('<i', pe, off + 4 * n)[0]
            dest = tgt + v
            if not (f[0] <= dest < f[1]):
                break
            n += 1
        if n >= a.min:
            dests = set()
            for k in range(n):
                dests.add(tgt + struct.unpack_from('<i', pe, off + 4 * k)[0])
            seen[tgt] = (n, len(dests), ins_rva, f)
    rows = sorted(seen.items(), key=lambda kv: -kv[1][0])
    print(f'jump tables with >= {a.min} in-function int32 entries: {len(rows)}')
    print('  table_rva  cases distinct  lea_rva    func_begin  func_end   func_size')
    for tgt, (n, d, ins, f) in rows[:a.limit]:
        print(f'0x{tgt:08X} {n:6d} {d:8d}  0x{ins:08X} 0x{f[0]:08X}  0x{f[1]:08X} {f[1]-f[0]:9,d}')


if __name__ == '__main__':
    main()
