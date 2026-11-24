#!/usr/bin/env python3
"""
GTA VI (Xbox Series X|S / Scarlett) executable address map.

Builds a lookup table of static virtual addresses for `game_scarlett_master.exe`:

  functions  .pdata RUNTIME_FUNCTION start/end RVAs + size histogram
  strings    RVA of every ASCII / UTF-16LE string run in .rdata (with --grep)
  rtti       MSVC RTTI TypeDescriptor -> CompleteObjectLocator -> vtable RVAs,
             plus a count of COL-less (RTTI-stripped) vtable candidates
  xref       which .pdata functions reference a given .rdata string or RVA
             (RIP-relative disp32 operand scan, addresses only)
  globals    most-referenced .data/.bss RVAs, labelled with a co-referenced string

Output is addresses, names and counts only: no instruction mnemonics, no
disassembly, no byte dumps longer than 16 bytes. Full tables go to --out
(default D:\\GTA6-work\\exe_addrmap) as CSV/JSON, never into the repo.

Stdlib only. PE parsing is reused from tools/exe_inspect.py (Pe64Image).
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import os
import re
import struct
import sys
import time
from array import array
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from exe_inspect import Pe64Image, PeSection  # noqa: E402

DEFAULT_GAME_DIR = os.environ.get("GTA6_DIR", r"D:\Games\GTA6")
DEFAULT_OUT_DIR = r"D:\GTA6-work\exe_addrmap"
EXE_NAME = "game_scarlett_master.exe"

UNW_FLAG_CHAININFO = 0x4

# Size-histogram buckets (bytes, upper bound exclusive).
SIZE_BUCKETS = [16, 32, 64, 128, 256, 512, 1024, 4096, 16384, 65536, 1 << 62]


# ---------------------------------------------------------------------------
# Image wrapper
# ---------------------------------------------------------------------------

class AddrImage:
    """Pe64Image plus address-map helpers (pdata, strings, RIP-relative index)."""

    def __init__(self, exe_path: str) -> None:
        self.pe = Pe64Image(exe_path)
        self.data = self.pe.data
        self.base = self.pe.image_base
        self._funcs: Optional[Tuple[array, array, array]] = None
        self._strings: Optional[List[Tuple[int, str, str]]] = None
        self._riprel: Optional[Tuple[array, array]] = None

    # -- sections ----------------------------------------------------------
    def section(self, name: str) -> PeSection:
        sec = self.pe.get_section(name)
        if sec is None:
            raise SystemExit(f"error: section {name} not found")
        return sec

    def section_of(self, rva: int) -> str:
        for sec in self.pe.sections:
            if sec.vaddr <= rva < sec.vaddr + max(sec.vsize, sec.raw_size):
                if sec.name == ".data" and rva >= sec.vaddr + sec.raw_size:
                    return ".data(bss)"
                return sec.name
        return "?"

    # -- .pdata ------------------------------------------------------------
    def functions(self) -> Tuple[array, array, array]:
        """Return (begin, end, chained_flag) arrays sorted by begin."""
        if self._funcs is not None:
            return self._funcs
        rva, size = self.pe.data_dirs.get("Exception", (0, 0))
        off = self.pe.rva_to_off(rva)
        begin, end, chained = array("I"), array("I"), array("B")
        if off is not None:
            n = size // 12
            raw = struct.unpack_from(f"<{n * 3}I", self.data, off)
            for i in range(n):
                b, e, u = raw[3 * i], raw[3 * i + 1], raw[3 * i + 2]
                begin.append(b)
                end.append(e)
                flag = 0
                uoff = self.pe.rva_to_off(u & ~1)
                if uoff is not None and not (u & 1):
                    flag = 1 if (self.data[uoff] >> 3) & UNW_FLAG_CHAININFO else 0
                chained.append(flag)
        self._funcs = (begin, end, chained)
        return self._funcs

    def containing_function(self, rva: int) -> Optional[Tuple[int, int]]:
        begin, end, _ = self.functions()
        i = bisect.bisect_right(begin, rva) - 1
        if i >= 0 and begin[i] <= rva < end[i]:
            return begin[i], end[i]
        return None

    # -- .rdata strings ----------------------------------------------------
    def strings(self, min_len: int = 4) -> List[Tuple[int, str, str]]:
        """All (rva, encoding, text) string runs in .rdata, sorted by RVA."""
        if self._strings is not None:
            return self._strings
        sec = self.section(".rdata")
        raw = self.data[sec.raw_ptr : sec.raw_ptr + min(sec.raw_size, sec.vsize)]
        out: List[Tuple[int, str, str]] = []
        asc = re.compile(rb"[\x20-\x7e\t\r\n]{%d,}" % min_len)
        for m in asc.finditer(raw):
            out.append((sec.vaddr + m.start(), "ascii", m.group().decode("ascii")))
        u16 = re.compile(rb"(?:[\x20-\x7e]\x00){%d,}" % min_len)
        for m in u16.finditer(raw):
            if m.start() & 1:
                continue
            out.append((sec.vaddr + m.start(), "utf16le", m.group().decode("utf-16-le")))
        out.sort()
        self._strings = out
        return out

    # -- RIP-relative disp32 index -----------------------------------------
    def riprel_index(self) -> Tuple[array, array]:
        """
        Heuristic RIP-relative operand index over .text.

        For every byte that is a ModRM with mod=00 rm=101 ([rip+disp32]) and is
        preceded by a recognised opcode shape (legacy 1-byte, 0F xx, 0F 38/3A xx,
        VEX2, VEX3), compute target = next_ip + disp32, where next_ip accounts
        for any trailing immediate. Returns (disp_field_rva[], target_rva[]).
        Only targets inside the image are kept.
        """
        if self._riprel is not None:
            return self._riprel
        sec = self.section(".text")
        t = self.data[sec.raw_ptr : sec.raw_ptr + min(sec.raw_size, sec.vsize)]
        n = len(t)
        size_img = self.pe.size_of_image
        va = sec.vaddr

        legacy_imm = _LEGACY_IMM
        of_imm = _0F_IMM
        hits = array("I")
        targets = array("I")
        modrm_re = re.compile(rb"[\x05\x0d\x15\x1d\x25\x2d\x35\x3d]")
        unpack = struct.unpack_from
        for m in modrm_re.finditer(t):
            p = m.start()
            if p < 1 or p + 5 > n:
                continue
            op = t[p - 1]
            imm = -1
            if p >= 4 and t[p - 4] == 0xC4 and 1 <= (t[p - 3] & 0x1F) <= 3:
                mp = t[p - 3] & 0x1F
                imm = 1 if mp == 3 else (of_imm.get(op, 0) if mp == 1 else 0)
            elif p >= 3 and t[p - 3] == 0xC5:
                imm = of_imm.get(op, 0)
            elif p >= 3 and t[p - 3] == 0x0F and t[p - 2] in (0x38, 0x3A):
                imm = 1 if t[p - 2] == 0x3A else 0
            elif p >= 2 and t[p - 2] == 0x0F:
                imm = of_imm.get(op, 0)
            elif op in legacy_imm:
                imm = legacy_imm[op]
                # 0x66 operand-size prefix shrinks imm32 to imm16 for C7/81/F7.
                if imm == 4 and p >= 2 and (t[p - 2] == 0x66 or (p >= 3 and t[p - 3] == 0x66 and 0x40 <= t[p - 2] <= 0x4F)):
                    imm = 2
                if op in (0xF6, 0xF7) and ((t[p] >> 3) & 7) not in (0, 1):
                    imm = 0  # only TEST (/0,/1) carries an immediate
            if imm < 0:
                continue
            disp = unpack("<i", t, p + 1)[0]
            tgt = va + p + 5 + imm + disp
            if 0 < tgt < size_img:
                hits.append(va + p + 1)
                targets.append(tgt)
        self._riprel = (hits, targets)
        return self._riprel


# Legacy one-byte opcodes that take a ModRM, mapped to trailing immediate size.
_LEGACY_IMM: Dict[int, int] = {
    **{op: 0 for op in (
        0x00, 0x01, 0x02, 0x03, 0x08, 0x09, 0x0A, 0x0B, 0x10, 0x11, 0x12, 0x13,
        0x18, 0x19, 0x1A, 0x1B, 0x20, 0x21, 0x22, 0x23, 0x28, 0x29, 0x2A, 0x2B,
        0x30, 0x31, 0x32, 0x33, 0x38, 0x39, 0x3A, 0x3B, 0x63, 0x84, 0x85, 0x86,
        0x87, 0x88, 0x89, 0x8A, 0x8B, 0x8D, 0xD0, 0xD1, 0xD2, 0xD3, 0xD8, 0xD9,
        0xDA, 0xDB, 0xDC, 0xDD, 0xDE, 0xDF, 0xFE, 0xFF,
    )},
    0x80: 1, 0x82: 1, 0x83: 1, 0xC0: 1, 0xC1: 1, 0xC6: 1, 0x6B: 1,
    0x81: 4, 0xC7: 4, 0x69: 4,
    0xF6: 1, 0xF7: 4,
}

# 0F xx opcodes with an imm8 after the ModRM.
_0F_IMM: Dict[int, int] = {op: 1 for op in (0x70, 0x71, 0x72, 0x73, 0xA4, 0xAC, 0xBA, 0xC2, 0xC4, 0xC5, 0xC6)}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def resolve_exe(args: argparse.Namespace) -> str:
    path = args.exe or os.path.join(args.game_dir, EXE_NAME)
    if not os.path.isfile(path):
        raise SystemExit(f"error: executable not found: {path} (use --game-dir or --exe)")
    return path


def ensure_out(args: argparse.Namespace) -> str:
    out = os.path.abspath(args.out)
    repo = os.path.abspath(os.path.join(_THIS_DIR, os.pardir))
    try:
        inside = os.path.commonpath([out, repo]) == repo
    except ValueError:  # different drives
        inside = False
    if inside:
        raise SystemExit(f"error: --out must be outside the repo ({repo})")
    os.makedirs(out, exist_ok=True)
    return out


def write_csv(path: str, header: List[str], rows: Iterable[Iterable[object]]) -> int:
    n = 0
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            w.writerow(r)
            n += 1
    return n


def hx(v: int) -> str:
    return f"0x{v:08X}"


def parse_rva(s: str, base: int) -> Optional[int]:
    if not re.fullmatch(r"0[xX][0-9a-fA-F]+", s):
        return None
    v = int(s, 16)
    return v - base if v >= base else v


def load(args: argparse.Namespace) -> AddrImage:
    t0 = time.time()
    img = AddrImage(resolve_exe(args))
    if args.verbose:
        print(f"[load {time.time() - t0:.1f}s]", file=sys.stderr)
    return img


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_functions(args: argparse.Namespace) -> int:
    img = load(args)
    begin, end, chained = img.functions()
    n = len(begin)
    n_chain = sum(chained)
    hist = Counter()
    total = 0
    for b, e in zip(begin, end):
        sz = e - b
        total += sz
        hist[next(k for k in SIZE_BUCKETS if sz < k)] += 1
    text = img.section(".text")
    print(f".pdata RUNTIME_FUNCTION entries : {n:,}")
    print(f"  chained (UNW_FLAG_CHAININFO)  : {n_chain:,}")
    print(f"  primary (non-chained)         : {n - n_chain:,}")
    print(f"  covered bytes                 : {total:,} of .text {text.vsize:,} "
          f"({100.0 * total / text.vsize:.1f}%)")
    print(f"  first / last begin RVA        : {hx(begin[0])} / {hx(begin[-1])}")
    print("Size histogram (entry end-begin):")
    lo = 0
    for k in SIZE_BUCKETS:
        label = f"[{lo}, {k})" if k < (1 << 62) else f">= {lo}"
        print(f"  {label:>16s} : {hist[k]:,}")
        lo = k
    out = ensure_out(args)
    path = os.path.join(out, "functions.csv")
    write_csv(path, ["begin_rva", "end_rva", "size", "chained", "begin_va"],
              ((hx(b), hx(e), e - b, c, f"0x{img.base + b:X}") for b, e, c in zip(begin, end, chained)))
    print(f"Wrote {path}")
    return 0


def cmd_strings(args: argparse.Namespace) -> int:
    img = load(args)
    strs = img.strings(args.min_len)
    n_ascii = sum(1 for s in strs if s[1] == "ascii")
    n_u16 = len(strs) - n_ascii
    uniq_ascii = len({s[2] for s in strs if s[1] == "ascii"})
    uniq_u16 = len({s[2] for s in strs if s[1] != "ascii"})
    print(f".rdata string runs (min_len={args.min_len}): {len(strs):,}")
    print(f"  ascii   : {n_ascii:,} runs, {uniq_ascii:,} unique")
    print(f"  utf16le : {n_u16:,} runs, {uniq_u16:,} unique")
    sel = strs
    if args.grep:
        pat = re.compile(args.grep, 0 if args.case else re.IGNORECASE)
        sel = [s for s in strs if pat.search(s[2])]
        print(f"Matches for /{args.grep}/: {len(sel):,}")
        for rva, enc, txt in sel[: args.limit]:
            print(f"  {hx(rva)}  {enc:7s}  {txt[:120]!r}")
        if len(sel) > args.limit:
            print(f"  ... {len(sel) - args.limit:,} more (raise --limit)")
    out = ensure_out(args)
    name = "strings.csv" if not args.grep else "strings_grep.csv"
    path = os.path.join(out, name)
    write_csv(path, ["rva", "va", "encoding", "length", "text"],
              ((hx(r), f"0x{img.base + r:X}", e, len(t), t) for r, e, t in sel))
    print(f"Wrote {path}")
    return 0


def scan_rtti(img: AddrImage) -> Dict[str, object]:
    data = img.data
    base = img.base
    pe = img.pe
    # TypeDescriptor: { void* pVFTable; void* spare; char name[]; } -> name at +0x10.
    tds: Dict[int, str] = {}
    for m in re.finditer(rb"\.\?A[VUW][^\x00]{2,200}@@\x00", data):
        name_off = m.start()
        # map file offset back to rva
        for sec in pe.sections:
            if sec.raw_ptr <= name_off < sec.raw_ptr + sec.raw_size:
                td_rva = sec.vaddr + (name_off - sec.raw_ptr) - 0x10
                tds[td_rva] = m.group()[:-1].decode("ascii", "replace")
                break
    # CompleteObjectLocator (x64): u32 sig=1, offset, cdOffset, TD rva, CHD rva, self rva.
    rdata = img.section(".rdata")
    r0, rlen = rdata.raw_ptr, min(rdata.raw_size, rdata.vsize)
    cols: Dict[int, Tuple[int, int, int]] = {}  # col_rva -> (td_rva, offset, cdOffset)
    for pos in range(r0, r0 + rlen - 24, 4):
        if data[pos] != 1 or data[pos + 1 : pos + 4] != b"\x00\x00\x00":
            continue
        sig, off, cdoff, td, chd, self_rva = struct.unpack_from("<6I", data, pos)
        col_rva = rdata.vaddr + (pos - r0)
        if self_rva == col_rva and td in tds:
            cols[col_rva] = (td, off, cdoff)
    text = img.section(".text")
    t_lo, t_hi = base + text.vaddr, base + text.vaddr + text.vsize
    rbytes = data[r0 : r0 + rlen]
    vtables: List[Dict[str, object]] = []
    for col_rva, (td, off, cdoff) in sorted(cols.items()):
        needle = struct.pack("<Q", base + col_rva)
        start = 0
        while True:
            i = rbytes.find(needle, start)
            if i < 0:
                break
            start = i + 1
            if i & 7:
                continue
            vt_rva = rdata.vaddr + i + 8
            slots = 0
            j = i + 8
            while j + 8 <= len(rbytes):
                q = struct.unpack_from("<Q", rbytes, j)[0]
                if not (t_lo <= q < t_hi):
                    break
                slots += 1
                j += 8
            vtables.append({"class": tds[td], "td_rva": hx(td), "col_rva": hx(col_rva),
                            "vtable_rva": hx(vt_rva), "this_offset": off, "slots": slots})
    td_with_col = {int(v["td_rva"], 16) for v in vtables}
    return {"typedescriptors": tds, "cols": cols, "vtables": vtables, "td_with_col": td_with_col}


def count_anonymous_vtables(img: AddrImage, col_vtables: set) -> Tuple[int, int, List[Tuple[int, int]]]:
    """
    Count .rdata COL-less vtable candidates: an 8-aligned qword that points
    into .text, whose predecessor qword does not, and which is itself the
    target of at least one RIP-relative reference.
    Returns (candidates, with_col, [(rva, slot_count) for COL-less candidates]).
    """
    hits, targets = img.riprel_index()
    rdata = img.section(".rdata")
    text = img.section(".text")
    base = img.base
    r0 = rdata.raw_ptr
    t_lo, t_hi = base + text.vaddr, base + text.vaddr + text.vsize
    lo, hi = rdata.vaddr, rdata.vaddr + min(rdata.raw_size, rdata.vsize)
    referenced = {t for t in targets if lo <= t < hi and not (t & 7)}
    cand = 0
    with_col = 0
    anon: List[Tuple[int, int]] = []
    for rva in sorted(referenced):
        off = r0 + (rva - lo)
        if off + 8 > len(img.data):
            continue
        q = struct.unpack_from("<Q", img.data, off)[0]
        if not (t_lo <= q < t_hi):
            continue
        prev = struct.unpack_from("<Q", img.data, off - 8)[0]
        if t_lo <= prev < t_hi:
            continue
        cand += 1
        if rva in col_vtables:
            with_col += 1
            continue
        slots = 0
        j = off
        while j + 8 <= len(img.data):
            if not (t_lo <= struct.unpack_from("<Q", img.data, j)[0] < t_hi):
                break
            slots += 1
            j += 8
        anon.append((rva, slots))
    return cand, with_col, anon


def cmd_rtti(args: argparse.Namespace) -> int:
    img = load(args)
    info = scan_rtti(img)
    tds: Dict[int, str] = info["typedescriptors"]  # type: ignore[assignment]
    vtables: List[Dict[str, object]] = info["vtables"]  # type: ignore[assignment]
    with_col: set = info["td_with_col"]  # type: ignore[assignment]
    no_col = sorted((r, n) for r, n in tds.items() if r not in with_col)
    print(f"RTTI TypeDescriptors           : {len(tds):,}")
    print(f"CompleteObjectLocators (valid) : {len(info['cols']):,}")
    print(f"vtables with COL               : {len(vtables):,}")
    print(f"TypeDescriptors without a COL  : {len(no_col):,} (typeid/exception-only types)")
    col_vt = {int(v["vtable_rva"], 16) for v in vtables}
    cand, cand_col, anon = count_anonymous_vtables(img, col_vt)
    print(f"RIP-referenced vtable candidates in .rdata : {cand:,}")
    print(f"  with RTTI COL                            : {cand_col:,}")
    print(f"  without COL (RTTI stripped, Hypothesis)  : {cand - cand_col:,}")
    if args.grep:
        pat = re.compile(args.grep, re.IGNORECASE)
        for v in vtables:
            if pat.search(str(v["class"])):
                print(f"  {v['vtable_rva']}  slots={v['slots']:<4} col={v['col_rva']}  {v['class']}")
    out = ensure_out(args)
    path = os.path.join(out, "rtti_vtables.csv")
    write_csv(path, ["class", "td_rva", "col_rva", "vtable_rva", "this_offset", "slots"],
              ([v["class"], v["td_rva"], v["col_rva"], v["vtable_rva"], v["this_offset"], v["slots"]] for v in vtables))
    path2 = os.path.join(out, "rtti_no_col.csv")
    write_csv(path2, ["td_rva", "class"], ((hx(r), n) for r, n in no_col))
    path3 = os.path.join(out, "vtables_no_rtti.csv")
    write_csv(path3, ["vtable_rva", "slots"], ((hx(r), n) for r, n in anon))
    print(f"Wrote {path}\nWrote {path2}\nWrote {path3}")
    return 0


def cmd_xref(args: argparse.Namespace) -> int:
    img = load(args)
    targets_wanted: Dict[int, str] = {}
    rva = parse_rva(args.target, img.base)
    if rva is not None:
        targets_wanted[rva] = args.target
    else:
        rx = re.compile(args.target) if args.regex else None
        for r, enc, txt in img.strings():
            if rx is not None:
                ok = rx.search(txt) is not None
            else:
                ok = (txt == args.target) if args.exact else (args.target in txt)
            if ok:
                targets_wanted[r] = txt
        if not targets_wanted:
            print(f"No .rdata string matches {args.target!r}")
            return 1
    t0 = time.time()
    hits, targets = img.riprel_index()
    if args.verbose:
        print(f"[riprel index: {len(hits):,} operands, {time.time() - t0:.1f}s]", file=sys.stderr)
    rows = []
    for h, tg in zip(hits, targets):
        if tg in targets_wanted:
            fn = img.containing_function(h)
            rows.append((tg, h, fn))
    rows.sort()
    print(f"Targets: {len(targets_wanted):,}   RIP-relative hits: {len(rows):,}   "
          f"distinct functions: {len({r[2] for r in rows if r[2]}):,}")
    print(f"{'target_rva':>10s}  {'hit_rva':>10s}  {'func_begin':>10s}  {'func_end':>10s}  label")
    for tg, h, fn in rows[: args.limit]:
        fb, fe = (hx(fn[0]), hx(fn[1])) if fn else ("-", "-")
        print(f"{hx(tg)}  {hx(h)}  {fb:>10s}  {fe:>10s}  {targets_wanted[tg][:60]!r}")
    if len(rows) > args.limit:
        print(f"... {len(rows) - args.limit:,} more (raise --limit)")
    unref = [t for t in targets_wanted if t not in {r[0] for r in rows}]
    if unref:
        print(f"Targets with no RIP-relative hit: {len(unref):,} (may be referenced via pointer tables)")
    out = ensure_out(args)
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", args.target)[:48] or "target"
    path = os.path.join(out, f"xref_{safe}.csv")
    write_csv(path, ["target_rva", "hit_rva", "func_begin_rva", "func_end_rva", "label"],
              ((hx(tg), hx(h), hx(fn[0]) if fn else "", hx(fn[1]) if fn else "", targets_wanted[tg])
               for tg, h, fn in rows))
    print(f"Wrote {path}")
    return 0


def cmd_globals(args: argparse.Namespace) -> int:
    img = load(args)
    t0 = time.time()
    hits, targets = img.riprel_index()
    data_sec = img.section(".data")
    lo, hi = data_sec.vaddr, data_sec.vaddr + data_sec.vsize
    print(f"RIP-relative operands indexed : {len(hits):,} ({time.time() - t0:.1f}s)")
    by_sec = Counter(img.section_of(t) for t in targets)
    for name, c in by_sec.most_common():
        print(f"  -> {name:12s} : {c:,}")

    refcount = Counter(t for t in targets if lo <= t < hi)
    funcs_of: Dict[int, set] = defaultdict(set)
    top = refcount.most_common(args.top)
    top_set = {t for t, _ in top}
    # String starts for labelling.
    # Identifier-like strings only (>= 6 chars with a 4+ letter word); this drops
    # float/int constants that happen to be printable (e.g. 0x3F333333 = "333?").
    ident = re.compile(r"[A-Za-z_]{4,}")
    str_at = {r: txt for r, enc, txt in img.strings()
              if enc == "ascii" and len(txt) >= 6 and ident.search(txt)}
    # Drop ubiquitous strings (referenced from > --max-label-funcs functions).
    str_funcs: Dict[int, set] = defaultdict(set)
    for h, tg in zip(hits, targets):
        if tg in str_at:
            fn = img.containing_function(h)
            if fn:
                str_funcs[tg].add(fn[0])
    str_at = {r: s for r, s in str_at.items() if len(str_funcs[r]) <= args.max_label_funcs}
    func_strings: Dict[int, Counter] = defaultdict(Counter)
    need_funcs: set = set()
    for h, tg in zip(hits, targets):
        if tg in top_set:
            fn = img.containing_function(h)
            if fn:
                funcs_of[tg].add(fn[0])
                need_funcs.add(fn[0])
    for h, tg in zip(hits, targets):
        if tg in str_at:
            fn = img.containing_function(h)
            if fn and fn[0] in need_funcs:
                func_strings[fn[0]][tg] += 1
    rows = []
    for tg, c in top:
        label_ctr: Counter = Counter()
        for f in funcs_of[tg]:
            for s in func_strings[f]:
                label_ctr[s] += 1
        label = ""
        if label_ctr:
            srva, sc = label_ctr.most_common(1)[0]
            label = f"{str_at[srva][:60]} ({sc}/{len(funcs_of[tg])} funcs)"
        rows.append((tg, img.section_of(tg), c, len(funcs_of[tg]), label))
    print(f"Distinct .data/.bss targets   : {len(refcount):,}")
    print(f"{'rva':>10s}  {'section':10s}  {'refs':>6s}  {'funcs':>5s}  co-referenced string")
    for tg, s, c, nf, label in rows[: args.limit]:
        print(f"{hx(tg)}  {s:10s}  {c:6d}  {nf:5d}  {label!r}")
    out = ensure_out(args)
    path = os.path.join(out, "globals_top.csv")
    write_csv(path, ["rva", "va", "section", "refs", "funcs", "co_referenced_string"],
              ((hx(tg), f"0x{img.base + tg:X}", s, c, nf, label) for tg, s, c, nf, label in rows))
    print(f"Wrote {path}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Precision checks for the RIP-relative heuristic (re-runnable numbers for the doc)."""
    img = load(args)
    hits, targets = img.riprel_index()
    text = img.section(".text")
    t = img.data[text.raw_ptr : text.raw_ptr + min(text.raw_size, text.vsize)]
    cand = len(re.findall(rb"[\x05\x0d\x15\x1d\x25\x2d\x35\x3d]", t))
    print(f"ModRM [rip+disp32] byte candidates in .text : {cand:,}")
    print(f"Accepted RIP-relative operands              : {len(hits):,}")
    in_fn = sum(1 for h in hits if img.containing_function(h))
    print(f"  hit inside a .pdata function              : {in_fn:,}")
    by_sec = Counter(img.section_of(x) for x in targets)
    for name, c in by_sec.most_common():
        print(f"  target section {name:12s}               : {c:,}")
    data_t = [x for x in targets if img.section_of(x).startswith(".data")]
    a4 = sum(1 for x in data_t if x % 4 == 0)
    a8 = sum(1 for x in data_t if x % 8 == 0)
    print(f".data/.bss targets 4-aligned : {a4:,}/{len(data_t):,} ({100.0 * a4 / len(data_t):.1f}%; random = 25%)")
    print(f".data/.bss targets 8-aligned : {a8:,}/{len(data_t):,} ({100.0 * a8 / len(data_t):.1f}%; random = 12.5%)")
    # Upper bound on noise: misaligned fraction / 0.75 (random targets are 75% misaligned).
    mis = 1.0 - a4 / len(data_t)
    print(f"  noise upper bound (misaligned/0.75) : {100.0 * mis / 0.75:.1f}%")
    starts = {r for r, _, _ in img.strings()}
    on_str = sum(1 for x in targets if x in starts)
    shifted = sum(1 for x in targets if x + 5 in starts)
    print(f"Targets exactly on an .rdata string start : {on_str:,} (control, target+5: {shifted:,})")
    fb = set(img.functions()[0])
    on_fn = sum(1 for x in targets if x in fb)
    on_fn_ctl = sum(1 for x in targets if x + 5 in fb)
    print(f"Targets exactly on a .pdata function begin: {on_fn:,} (control, target+5: {on_fn_ctl:,})")
    return 0


def cmd_index(args: argparse.Namespace) -> int:
    """Dump the full RIP-relative operand index (hit, target, function)."""
    img = load(args)
    hits, targets = img.riprel_index()
    out = ensure_out(args)
    path = os.path.join(out, "riprel_index.csv")
    n = write_csv(path, ["hit_rva", "target_rva", "target_section", "func_begin_rva"],
                  ((hx(h), hx(t), img.section_of(t), hx(fn[0]) if (fn := img.containing_function(h)) else "")
                   for h, t in zip(hits, targets)))
    in_fn = sum(1 for h in hits if img.containing_function(h))
    print(f"RIP-relative operands: {n:,}  inside a .pdata function: {in_fn:,}")
    print(f"Wrote {path}")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Static address map (functions, strings, RTTI, xrefs, globals) for game_scarlett_master.exe. "
                    "Addresses and names only - no disassembly output."
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--game-dir", default=DEFAULT_GAME_DIR,
                        help="GTA VI install dir (default: env GTA6_DIR else D:\\Games\\GTA6)")
    common.add_argument("--exe", help=f"Explicit exe path (default: <game-dir>\\{EXE_NAME})")
    common.add_argument("--out", default=DEFAULT_OUT_DIR,
                        help="Output dir for CSV/JSON (default: D:\\GTA6-work\\exe_addrmap)")
    common.add_argument("-v", "--verbose", action="store_true", help="Timing info on stderr")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("functions", parents=[common], help=".pdata function RVAs + size histogram")
    p.set_defaults(func=cmd_functions)

    p = sub.add_parser("strings", parents=[common], help="RVA of every ASCII/UTF-16LE string run in .rdata")
    p.add_argument("--grep", help="Regex filter (case-insensitive unless --case)")
    p.add_argument("--case", action="store_true", help="Case-sensitive --grep")
    p.add_argument("--min-len", type=int, default=4, help="Minimum run length (default 4)")
    p.add_argument("--limit", type=int, default=50, help="Max matches printed (CSV has all)")
    p.set_defaults(func=cmd_strings)

    p = sub.add_parser("rtti", parents=[common], help="RTTI TypeDescriptor -> COL -> vtable RVAs")
    p.add_argument("--grep", help="Print vtables whose class matches this regex")
    p.set_defaults(func=cmd_rtti)

    p = sub.add_parser("xref", parents=[common], help="Functions referencing an .rdata string or RVA/VA")
    p.add_argument("target", help="String (substring match) or hex RVA/VA, e.g. focusPed or 0x0600ABCD")
    p.add_argument("--exact", action="store_true", help="Whole-string match instead of substring")
    p.add_argument("--regex", action="store_true", help="Treat target as a case-sensitive regex over .rdata strings")
    p.add_argument("--limit", type=int, default=40, help="Max hits printed (CSV has all)")
    p.set_defaults(func=cmd_xref)

    p = sub.add_parser("globals", parents=[common], help="Most-referenced .data/.bss RVAs")
    p.add_argument("--top", type=int, default=500, help="How many globals to rank and write (default 500)")
    p.add_argument("--limit", type=int, default=30, help="Rows printed (default 30)")
    p.add_argument("--max-label-funcs", type=int, default=50,
                   help="Ignore label strings referenced from more functions than this (default 50)")
    p.set_defaults(func=cmd_globals)

    p = sub.add_parser("verify", parents=[common], help="Precision checks for the RIP-relative heuristic")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("index", parents=[common], help="Write the full RIP-relative operand index CSV")
    p.set_defaults(func=cmd_index)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
