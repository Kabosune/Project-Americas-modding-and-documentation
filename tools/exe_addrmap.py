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
import random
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

from exe_inspect import Pe64Image, PeSection, store_name_rvas  # noqa: E402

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
        # Which gap-target kinds define leaf starts (see gap_targets); set from --leaf-sources.
        self.leaf_sources: Tuple[str, ...] = ("e8",)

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

    # -- .reloc DIR64 absolute pointers --------------------------------------
    def reloc_index(self) -> Tuple[array, array]:
        """
        Absolute pointers from the base-relocation table: every
        IMAGE_REL_BASED_DIR64 (type 10) slot whose stored VA lands inside the
        image. Returns (slot_rva[], target_rva[]) sorted by slot RVA.
        """
        if getattr(self, "_reloc", None) is not None:
            return self._reloc  # type: ignore[return-value]
        rva, size = self.pe.data_dirs.get("BaseReloc", (0, 0))
        off = self.pe.rva_to_off(rva)
        slots, targets = array("I"), array("I")
        if off is not None:
            pos, end = off, off + size
            base, size_img = self.base, self.pe.size_of_image
            data = self.data
            while pos + 8 <= end:
                page, bsize = struct.unpack_from("<II", data, pos)
                if bsize < 8:
                    break
                n = (bsize - 8) // 2
                entries = struct.unpack_from(f"<{n}H", data, pos + 8)
                for e in entries:
                    if (e >> 12) != 10:
                        continue
                    srva = page + (e & 0xFFF)
                    soff = self.pe.rva_to_off(srva)
                    if soff is None or soff + 8 > len(data):
                        continue
                    t = struct.unpack_from("<Q", data, soff)[0] - base
                    if 0 < t < size_img:
                        slots.append(srva)
                        targets.append(t)
                pos += bsize
        self._reloc = (slots, targets)
        return self._reloc

    def slot_kind(self, target: int) -> str:
        """Coarse kind of a DIR64 target: code / str (C-string in .rdata) / rdata / .data / .data(bss) / ..."""
        sec = self.section_of(target)
        if sec == ".text":
            return "code"
        if sec == ".rdata":
            return "str" if self.cstr_at(target) is not None else "rdata"
        return sec

    def slot_kinds(self) -> Dict[int, str]:
        if getattr(self, "_slot_kinds", None) is None:
            slots, targets = self.reloc_index()
            self._slot_kinds = {s: self.slot_kind(t) for s, t in zip(slots, targets)}
        return self._slot_kinds  # type: ignore[return-value]

    def pointer_run_start(self, slot_rva: int, split: int = 0) -> int:
        """
        Walk back over contiguous 8-byte DIR64 slots to the start of the pointer table.
        split=N (N >= 1) also stops where the slot kind (target section, or C-string
        vs other .rdata) changes, but only when the same-kind sub-run holding the
        slot is at least N slots long; shorter sub-runs are treated as fields of a
        mixed record array and keep the contiguous start.
        """
        slots, _ = self.reloc_index()
        if getattr(self, "_slot_set", None) is None:
            self._slot_set = set(slots)
        cur = slot_rva
        if split > 0:
            kinds = self.slot_kinds()
            k = kinds.get(slot_rva)
            while kinds.get(cur - 8) == k:
                cur -= 8
            end = slot_rva
            while kinds.get(end + 8) == k:
                end += 8
            if (end - cur) // 8 + 1 >= split:
                return cur
            cur = slot_rva
        while (cur - 8) in self._slot_set:  # type: ignore[operator]
            cur -= 8
        return cur

    # -- leaf functions (no .pdata entry) --------------------------------------
    def leaf_ranges(self) -> Tuple[array, array, Counter]:
        """
        Leaf functions from `leaf_targets`: every 16-aligned E8 target in a .pdata
        gap. Returns (start[], end[], gap_counter) sorted by start, where
        end = min(next leaf start, end of the gap) - an upper bound (Hypothesis:
        padding and jump-only leaves after the start are included).
        """
        srcs = self.leaf_sources
        cache = self.__dict__.setdefault("_leaves", {})
        if srcs in cache:
            return cache[srcs]
        b, _, _ = self.functions()
        gap, _ = leaf_targets(self)
        sec = self.section(".text")
        text_end = sec.vaddr + min(sec.raw_size, sec.vsize)
        # Leaf starts: 16-aligned gap targets of every selected source (default: E8 only).
        start_set = set()
        for s in srcs:
            start_set.update(k for k in gap_targets(self, s) if k % 16 == 0)
        starts = sorted(start_set)
        ls, le = array("I"), array("I")
        for j, k in enumerate(starts):
            i = bisect.bisect_right(b, k)
            gap_end = b[i] if i < len(b) else text_end
            nxt = starts[j + 1] if j + 1 < len(starts) else gap_end
            ls.append(k)
            le.append(min(nxt, gap_end))
        cache[srcs] = (ls, le, gap)
        return cache[srcs]

    def containing_leaf(self, rva: int) -> Optional[Tuple[int, int]]:
        ls, le, _ = self.leaf_ranges()
        i = bisect.bisect_right(ls, rva) - 1
        if i >= 0 and ls[i] <= rva < le[i]:
            return ls[i], le[i]
        return None

    def owner(self, rva: int, with_leaves: bool = False) -> Optional[Tuple[int, int]]:
        """Containing .pdata function, else (with_leaves) containing leaf range."""
        fn = self.containing_function(rva)
        if fn is None and with_leaves:
            fn = self.containing_leaf(rva)
        return fn

    # -- E8 rel32 call graph -------------------------------------------------
    def call_index(self, with_leaves: bool = False) -> Tuple[array, array]:
        """
        Heuristic direct-call index: every E8 byte in .text whose rel32 target
        is exactly a .pdata function begin (with_leaves: or a leaf start from
        `leaf_ranges`). Returns (site_rva[], callee_rva[]), where site_rva is
        the RVA of the E8 byte.
        """
        key = ("_calls_leaves_" + "_".join(self.leaf_sources)) if with_leaves else "_calls"
        if getattr(self, key, None) is not None:
            return getattr(self, key)
        sec = self.section(".text")
        t = self.data[sec.raw_ptr : sec.raw_ptr + min(sec.raw_size, sec.vsize)]
        fb = set(self.functions()[0])
        if with_leaves:
            fb |= set(self.leaf_ranges()[0])
        va = sec.vaddr
        n = len(t)
        sites, callees = array("I"), array("I")
        unpack = struct.unpack_from
        p = t.find(b"\xE8")
        while 0 <= p <= n - 5:
            tgt = va + p + 5 + unpack("<i", t, p + 1)[0]
            if tgt in fb:
                sites.append(va + p)
                callees.append(tgt)
            p = t.find(b"\xE8", p + 1)
        setattr(self, key, (sites, callees))
        return sites, callees

    def cstr_at(self, rva: int, min_len: int = 2) -> Optional[str]:
        """Printable NUL-terminated ASCII text starting exactly at an .rdata RVA (catches tail-merged suffixes)."""
        sec = self.section(".rdata")
        if not (sec.vaddr <= rva < sec.vaddr + min(sec.raw_size, sec.vsize)):
            return None
        off = sec.raw_ptr + (rva - sec.vaddr)
        end = self.data.find(b"\x00", off, off + 512)
        if end < 0 or end - off < min_len:
            return None
        raw = self.data[off:end]
        if not all(0x20 <= b < 0x7F or b in (9, 10, 13) for b in raw):
            return None
        return raw.decode("ascii")

    def resolve_function(self, rva: int) -> Optional[Tuple[int, int]]:
        fn = self.containing_function(rva)
        if fn is None:
            return None
        # Chained fragments: report the fragment itself; callers can follow parents.
        return fn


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
    if getattr(args, "leaf_sources", None):
        img.leaf_sources = args.leaf_sources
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


def split_vtables(img: AddrImage) -> Tuple[List[Tuple[int, int]], Dict[str, int]]:
    """
    Vtables split at every RIP-referenced slot: a vtable starts at an 8-aligned
    .rdata qword that points into .text and is itself a RIP-relative target
    (constructors load the vtable start). It ends at the next such start or at
    the first qword that does not point into .text. Unlike
    count_anonymous_vtables, a start whose previous qword also points into
    .text is kept, which separates back-to-back COL-less vtables.
    Returns ([(vtable_rva, slots)], stats).
    """
    cache = img.__dict__.get("_split_vt")
    if cache is not None:
        return cache
    _, targets = img.riprel_index()
    rdata = img.section(".rdata")
    text = img.section(".text")
    base, data = img.base, img.data
    t_lo, t_hi = base + text.vaddr, base + text.vaddr + text.vsize
    lo, hi = rdata.vaddr, rdata.vaddr + min(rdata.raw_size, rdata.vsize)
    r0 = rdata.raw_ptr

    def code_q(rva: int) -> bool:
        off = r0 + (rva - lo)
        return lo <= rva and rva + 8 <= hi and t_lo <= struct.unpack_from("<Q", data, off)[0] < t_hi
    starts = sorted({t for t in targets if lo <= t < hi and not (t & 7) and code_q(t)})
    start_set = set(starts)
    out: List[Tuple[int, int]] = []
    mid = 0
    for s in starts:
        if code_q(s - 8):
            mid += 1
        n, cur = 1, s + 8
        while cur not in start_set and code_q(cur):
            n += 1
            cur += 8
        out.append((s, n))
    stats = {"starts": len(starts), "mid": mid, "run_starts": len(starts) - mid}
    img.__dict__["_split_vt"] = (out, stats)
    return out, stats


def name_accessors(img: AddrImage, max_size: int = 16, min_len: int = 3) -> Dict[int, Tuple[int, str]]:
    """
    Name-accessor leaves: leaf ranges (img.leaf_sources) of at most max_size
    bytes with exactly one RIP-relative operand, whose target is a C-string of
    >= min_len identifier characters. Returns {leaf_start: (string_rva, text)}.
    """
    ls, le, _ = img.leaf_ranges()
    hits, targets = img.riprel_index()
    ident = re.compile(r"[A-Za-z_][A-Za-z0-9_:]*")
    out: Dict[int, Tuple[int, str]] = {}
    for a, b_ in zip(ls, le):
        if b_ - a > max_size:
            continue
        i = bisect.bisect_left(hits, a)
        j = bisect.bisect_left(hits, b_)
        if j - i != 1:
            continue
        x = targets[i]
        cs = img.cstr_at(x, min_len)
        if cs is not None and ident.fullmatch(cs):
            out[a] = (x, cs)
    return out


def lea_code_index(img: AddrImage) -> Dict[Tuple[int, int], set]:
    """Per owner (.pdata function or leaf range): the distinct code starts it RIP-references (lea of a handler)."""
    cache = img.__dict__.setdefault("_lea_code", {})
    if img.leaf_sources in cache:
        return cache[img.leaf_sources]
    code_starts = set(img.functions()[0]) | set(img.leaf_ranges()[0])
    hits, rtg = img.riprel_index()
    lea_code: Dict[Tuple[int, int], set] = defaultdict(set)
    for h, x in zip(hits, rtg):
        if x in code_starts:
            fn = img.owner(h, True)
            if fn:
                lea_code[fn].add(x)
    cache[img.leaf_sources] = lea_code
    return lea_code


def dense_blocks(sorted_targets: List[int], max_gap: int = 0x10) -> List[Tuple[int, int, int]]:
    """Split sorted RVAs into blocks whose neighbours are <= max_gap apart: (first, last, count)."""
    out: List[Tuple[int, int, int]] = []
    if not sorted_targets:
        return out
    first = prev = sorted_targets[0]
    n = 1
    for x in sorted_targets[1:]:
        if x - prev <= max_gap:
            n += 1
        else:
            out.append((first, prev, n))
            first, n = x, 1
        prev = x
    out.append((first, prev, n))
    return out


def cmd_registrars(args: argparse.Namespace) -> int:
    """
    Runtime registration tables: functions that call one callee many times and
    load many code addresses (lea of a function/leaf start) - the shape of
    RegisterNative(hash, handler) / AddCommand(name, fn) / factory lists.
    Addresses and counts only; immediates (hashes) are not decoded.
    """
    img = load(args)
    sites, callees = img.call_index(True)
    lf = set(img.leaf_ranges()[0])
    per_caller: Dict[Tuple[int, int], Counter] = defaultdict(Counter)
    for s, c in zip(sites, callees):
        fn = img.owner(s, True)
        if fn:
            per_caller[fn][c] += 1
    hits, rtg = img.riprel_index()
    lea_code = lea_code_index(img)
    rows = []
    for fn, cnt in per_caller.items():
        top, c1 = cnt.most_common(1)[0]
        L = len(lea_code.get(fn, ()))
        rows.append((min(c1, L), fn, top, c1, L, sum(cnt.values())))
    rows.sort(reverse=True)
    sc = sorted((r[0] for r in rows), reverse=True)
    print(f"Functions with E8 calls: {len(rows):,}; score = min(calls to top callee, distinct code addresses loaded)")
    print("  score >= 50: {:,}; >= 200: {:,}; >= 1000: {:,}; max {}".format(
        sum(1 for x in sc if x >= 50), sum(1 for x in sc if x >= 200), sum(1 for x in sc if x >= 1000), sc[0] if sc else 0))
    print(f"{'function':>10s} {'end':>10s} {'size':>7s} {'score':>6s} {'top_callee':>10s} {'calls':>6s} {'lea_code':>8s} {'all_calls':>9s}")
    for s_, fn, top, c1, L, tot in rows[: args.limit]:
        print(f"{hx(fn[0])} {hx(fn[1])} {fn[1] - fn[0]:7d} {s_:6d} {hx(top)} {c1:6d} {L:8d} {tot:9d}")
    # Ranking by code addresses loaded alone (catches registration through indirect calls).
    by_l = sorted(((len(s_), fn) for fn, s_ in lea_code.items()), reverse=True)
    lsc = [n for n, _ in by_l]
    print(f"\nFunctions loading >= 100 distinct code addresses: {sum(1 for n in lsc if n >= 100):,}; >= 500: "
          f"{sum(1 for n in lsc if n >= 500):,}; >= 1000: {sum(1 for n in lsc if n >= 1000):,}; "
          f"sum over all functions {sum(lsc):,}")
    data_sec = img.section(".data")
    d_lo, d_hi = data_sec.vaddr, data_sec.vaddr + data_sec.vsize
    loaders = Counter(x for s_ in lea_code.values() for x in s_)
    e8_targets = set(callees)
    ptr_targets = set(img.reloc_index()[1])
    for n, fn in by_l[:10]:
        c = per_caller.get(fn, Counter())
        top = c.most_common(1)[0] if c else (0, 0)
        lo_i = bisect.bisect_left(hits, fn[0])
        hi_i = bisect.bisect_left(hits, fn[1])
        dt = sorted({rtg[i] for i in range(lo_i, hi_i) if d_lo <= rtg[i] < d_hi})
        # Largest block of targets with gaps <= 0x10 (the table being filled).
        blocks = dense_blocks(dt)
        best = max(blocks, key=lambda b: b[2]) if blocks else (0, 0, 0)
        print(f"  {hx(fn[0])}-{hx(fn[1])} ({fn[1] - fn[0]:,} B): {n:,} code addresses, {sum(c.values()):,} E8 calls, "
              f"top callee {hx(top[0]) if top[0] else '-'} x{top[1]}; .data/.bss targets {len(dt):,}, "
              f"largest dense block {hx(best[0])}-{hx(best[1] + 8)} ({best[2]:,} targets, "
              f"{img.section_of(best[0]) if best[2] else '-'})")
        mine = lea_code[fn]
        excl = sum(1 for x in mine if loaders[x] == 1 and x not in e8_targets and x not in ptr_targets)
        lv = sum(1 for x in mine if x in lf)
        print(f"      loaded addresses: {lv:,} leaves / {len(mine) - lv:,} .pdata; exclusive "
              f"(no other loader, no E8 caller, no DIR64 pointer) {excl:,} ({100 * excl / max(1, len(mine)):.0f}%)")
    big = [(n, fn) for n, fn in by_l if n >= 100]
    tot_ex = sum(1 for n, fn in big for x in lea_code[fn]
                 if loaders[x] == 1 and x not in e8_targets and x not in ptr_targets)
    tot_ld = sum(n for n, _ in big)
    zero_call = sum(1 for n, fn in big if not per_caller.get(fn))
    print(f"  across the {len(big)} functions loading >= 100 code addresses: {tot_ld:,} loaded, {tot_ex:,} exclusive "
          f"({100 * tot_ex / max(1, tot_ld):.0f}%); {zero_call} of them make no E8 call")
    small = [fn for n, fn in by_l if n < 100]
    s_ld = sum(len(lea_code[fn]) for fn in small)
    s_ex = sum(1 for fn in small for x in lea_code[fn]
               if loaders[x] == 1 and x not in e8_targets and x not in ptr_targets)
    print(f"  control, functions loading < 100: {s_ld:,} loaded, {s_ex:,} exclusive ({100 * s_ex / max(1, s_ld):.0f}%)")
    in_init = 0
    sl_, st_ = img.reloc_index()
    init_targets = {t for s_, t in zip(sl_, st_) if 0x0678F688 <= s_ < 0x06791958} if args.init_table else set()
    if init_targets:
        in_init = sum(1 for _, fn in big if fn[0] in init_targets)
        print(f"  of the {len(big)}, entries of the C++ initializer table {hx(0x0678F688)}: {in_init}")
    # Group strong registrars by their top callee (the registration routine).
    reg: Dict[int, List[Tuple[int, int]]] = defaultdict(list)
    for s_, fn, top, c1, L, tot in rows:
        if s_ >= args.min_score:
            reg[top].append(fn)
    total_sites = Counter(callees)
    print(f"\nRegistration routines (top callee of functions with score >= {args.min_score}): {len(reg):,}")
    print(f"{'routine':>10s} {'size':>6s} {'registrars':>10s} {'sites_from_registrars':>21s} {'all_sites':>9s} {'handlers':>8s}")
    out_rows = []
    for top, fns in sorted(reg.items(), key=lambda kv: -sum(per_caller[f][kv[0]] for f in kv[1])):
        rf = img.owner(top, True)
        n_from = sum(per_caller[f][top] for f in fns)
        handlers = set().union(*(lea_code.get(f, set()) for f in fns))
        print(f"{hx(top)} {(rf[1] - rf[0]) if rf else 0:6d} {len(fns):10d} {n_from:21,} {total_sites[top]:9,} {len(handlers):8,}")
        for f in fns:
            out_rows.append((hx(top), hx(f[0]), hx(f[1]), per_caller[f][top], len(lea_code.get(f, ()))))
    out = ensure_out(args)
    path = os.path.join(out, "registrars.csv")
    write_csv(path, ["routine_rva", "registrar_rva", "registrar_end_rva", "calls_to_routine", "code_addresses_loaded"], out_rows)
    print(f"Wrote {path}")
    return 0


INIT_LIST_RVA = 0x0678F688  # C++ dynamic initializer list (.CRT$XCU) of this build, see `ptrrun`


def rip_access_kind(img: AddrImage, hit: int) -> str:
    """
    Coarse access kind of one RIP-relative operand (hit = RVA of its disp32), from
    the opcode byte(s) before the ModRM: lea / store / icall (FF /2../5) / load.
    Used only to count reads vs writes; nothing but the kind name is reported.
    """
    sec = img.section(".text")
    m = sec.raw_ptr + (hit - 1 - sec.vaddr)  # ModRM
    d = img.data
    op = d[m - 1]
    vex = (m >= 3 and d[m - 3] == 0xC5) or (m >= 4 and d[m - 4] == 0xC4 and 1 <= (d[m - 3] & 0x1F) <= 3)
    if m >= 3 and d[m - 3] == 0x0F and d[m - 2] in (0x38, 0x3A):
        return "load"  # 0F 38 / 0F 3A maps: no plain store forms counted
    if vex or d[m - 2] == 0x0F:
        return "store" if op in (0x11, 0x13, 0x17, 0x29, 0x2B, 0x7F, 0xD6, 0xE7) else "load"
    if op == 0x8D:
        return "lea"
    if op in (0x88, 0x89, 0xC6, 0xC7):
        return "store"
    if op == 0xFF and ((d[m] >> 3) & 7) in (2, 3, 4, 5):
        return "icall"
    return "load"


def init_list_owners(img: AddrImage, start: int = INIT_LIST_RVA) -> set:
    """Owner ranges (function or leaf) of every target in the initializer list's DIR64 run."""
    img.reloc_index()
    img.pointer_run_start(start)
    if start not in img._slot_set:  # type: ignore[attr-defined]
        return set()
    s0, e0 = run_bounds(img, start)
    tg = dict(zip(*img.reloc_index()))
    return {f for s in range(s0, e0, 8) if (f := img.owner(tg[s], True))}


def cmd_blockreaders(args: argparse.Namespace) -> int:
    """
    Readers of the dense .data/.bss blocks that bulk handler loaders (`registrars`)
    fill: RIP references landing in each block from code that is neither a writer
    (loader) nor a C++ initializer-list entry. Also reports each writer's record
    shape (stores / leas by offset mod 16) and the shared "head" globals that many
    initializers store to (intrusive-list heads), with their non-initializer users.
    Addresses and counts only.
    """
    img = load(args)
    hits, rtg = img.riprel_index()
    lea_code = lea_code_index(img)
    data_sec = img.section(".data")
    d_lo, d_hi = data_sec.vaddr, data_sec.vaddr + data_sec.vsize
    loaders = sorted(((len(v), fn) for fn, v in lea_code.items() if len(v) >= args.min_loads), reverse=True)
    loader_fns = {fn for _, fn in loaders}
    init_fns = init_list_owners(img, args.init_list)
    startup = init_fns | loader_fns
    sites, callees = img.call_index(True)
    n_callers = Counter(callees)
    callers_of: Dict[int, set] = defaultdict(set)
    for s_, c in zip(sites, callees):
        callers_of[c].add(img.owner(s_, True))

    def init_called(f: Tuple[int, int]) -> bool:
        cs = callers_of.get(f[0])
        return bool(cs) and all(c in startup for c in cs)

    callee_cache: Dict[Tuple[int, int], set] = {}

    def callees_of(f: Tuple[int, int]) -> set:
        if f not in callee_cache:
            lo_i, hi_i = bisect.bisect_left(sites, f[0]), bisect.bisect_left(sites, f[1])
            callee_cache[f] = set(callees[lo_i:hi_i])
        return callee_cache[f]

    def handler_profile(handlers: Iterable[int]) -> Tuple[int, int, int, Counter]:
        """(handlers with an owner, median owner size, handlers making >= 1 E8 call, callee -> handlers calling it)."""
        own = [f for x in handlers if (f := img.owner(x, True))]
        cc: Counter = Counter()
        for f in own:
            cc.update(callees_of(f))
        sz = sorted(f[1] - f[0] for f in own)
        return len(own), (sz[len(sz) // 2] if sz else 0), sum(1 for f in own if callees_of(f)), cc

    def refs_of(fn: Tuple[int, int]) -> List[Tuple[int, int]]:
        lo_i, hi_i = bisect.bisect_left(hits, fn[0]), bisect.bisect_left(hits, fn[1])
        return [(hits[i], rtg[i]) for i in range(lo_i, hi_i)]

    # Blocks: dense runs (gap <= 0x10) of each loader's .data/.bss targets, >= --min-block targets.
    raw_blocks = []
    for n, fn in loaders:
        dt = sorted({x for _, x in refs_of(fn) if d_lo <= x < d_hi})
        for a, b_, c in dense_blocks(dt):
            if c >= args.min_block:
                raw_blocks.append([a, b_ + 8, {fn}])
    raw_blocks.sort()
    blocks: List[list] = []
    for b in raw_blocks:  # merge overlapping / touching blocks of different loaders
        if blocks and b[0] <= blocks[-1][1]:
            blocks[-1][1] = max(blocks[-1][1], b[1])
            blocks[-1][2] |= b[2]
        else:
            blocks.append(b)
    block_starts = [b[0] for b in blocks]

    def in_block(x: int) -> bool:
        i = bisect.bisect_right(block_starts, x) - 1
        return i >= 0 and x < blocks[i][1]

    # Every RIP operand by target, for range queries.
    order = sorted(range(len(rtg)), key=rtg.__getitem__)
    st = [rtg[i] for i in order]

    def refs_to(a: int, e: int) -> List[Tuple[int, int]]:
        k0, k1 = bisect.bisect_left(st, a), bisect.bisect_left(st, e)
        return [(hits[order[k]], rtg[order[k]]) for k in range(k0, k1)]

    # DIR64 slots pointing into a block (a static pointer path that bypasses RIP references).
    rel_s, rel_tt = img.reloc_index()
    rel_t = sorted(rel_tt)
    dir64_secs = Counter(img.section_of(sl) for sl, tg_ in zip(rel_s, rel_tt) if in_block(tg_))

    def dir64_to(a: int, e: int) -> int:
        return bisect.bisect_left(rel_t, e) - bisect.bisect_left(rel_t, a)

    # Shared heads: .data/.bss globals outside every block, stored to by >= --min-linkers startup functions.
    linkers: Dict[int, set] = defaultdict(set)
    for fn in startup:
        for h, x in refs_of(fn):
            if d_lo <= x < d_hi and not in_block(x) and rip_access_kind(img, h) == "store":
                linkers[x].add(fn)
    heads = sorted((x for x, fs in linkers.items() if len(fs) >= args.min_linkers), key=lambda x: -len(linkers[x]))

    print(f"Loaders (>= {args.min_loads} distinct code addresses): {len(loaders)}; initializer-list owners: "
          f"{len(init_fns):,}; startup set (union) {len(startup):,}")
    print(f"Dense .data/.bss blocks (gap <= 0x10, >= {args.min_block} loader targets): {len(blocks)} "
          f"from {len(raw_blocks)} per-loader blocks; {sum(e - a for a, e, _ in blocks):,} bytes")
    summary = []
    for a, e, writers in blocks:
        refs = refs_to(a, e)
        wr = ini = unowned = 0
        wslots = set()
        shape = Counter()
        readers: Dict[Tuple[int, int], list] = defaultdict(list)
        for h, x in refs:
            f = img.owner(h, True)
            if f is None:
                unowned += 1
            elif f in writers:
                wr += 1
                k = rip_access_kind(img, h)
                shape[(k, (x - a) % 16)] += 1
                if k == "store":
                    wslots.add(x)
            elif f in init_fns:
                ini += 1
            else:
                readers[f].append((h, x))
        summary.append(dict(a=a, e=e, writers=writers, nref=len(refs), wr=wr, ini=ini, un=unowned, readers=readers,
                            n_rd=sum(len(v) for v in readers.values()), wslots=wslots, shape=shape, dir64=dir64_to(a, e),
                            rslots={x for v in readers.values() for _, x in v},
                            to_start=sorted(f for f, v in readers.items() if any(x == a for _, x in v)),
                            heads=[x for x in heads if writers & linkers[x]]))
    summary.sort(key=lambda r: -(r["e"] - r["a"]))
    with_rd = [r for r in summary if r["readers"]]
    print(f"Blocks with >= 1 reader: {len(with_rd)} of {len(summary)}; with a reader of the block start: "
          f"{sum(1 for r in summary if r['to_start'])}; reader functions (distinct, all blocks): "
          f"{len({f for r in summary for f in r['readers']}):,}; blocks with a DIR64 pointer into them: "
          f"{sum(1 for r in summary if r['dir64'])} ("
          + " / ".join(f"{k} {c:,}" for k, c in dir64_secs.most_common())
          + f" slots); blocks whose writer links a shared head: {sum(1 for r in summary if r['heads'])}")
    st16 = sum(1 for r in summary if r["shape"] and r["shape"].most_common(1)[0][0][0] == "store"
               and {o for (k, o), c in r["shape"].items() if k == "store" and c * 10 >= r["wr"]} == {0, 8})
    print(f"Blocks whose writer stores are split ~evenly between offsets +0 and +8 (mod 16, each >= 10% of writer "
          f"refs): {st16} of {len(summary)}")
    print(f"{'block':>10s} {'end':>10s} {'bytes':>7s} {'refs':>5s} {'w_refs':>6s} {'st+0':>5s} {'st+8':>5s} "
          f"{'lea+0':>5s} {'init':>4s} {'readers':>7s} {'r_refs':>6s} {'r_slots':>7s} {'start_rd':>8s}  writer(s)")
    for r in summary[: args.limit]:
        sh = r["shape"]
        print(f"{hx(r['a'])} {hx(r['e'])} {r['e'] - r['a']:7,} {r['nref']:5,} {r['wr']:6,} {sh[('store', 0)]:5,} "
              f"{sh[('store', 8)]:5,} {sh[('lea', 0)]:5,} {r['ini']:4,} {len(r['readers']):7,} {r['n_rd']:6,} "
              f"{len(r['rslots']):7,} {len(r['to_start']):8,}  " + " ".join(hx(w[0]) for w in sorted(r["writers"])))
    if args.control:
        # Control: same-size, same-alignment windows at random .data/.bss offsets that overlap no block.
        # Readers counted as for the blocks: owner not an initializer-list entry (a window has no writer, so
        # loaders that touch it count as readers, which can only raise the control).
        rng = random.Random(args.seed)
        ends = [b[1] for b in blocks]

        def overlaps(a: int, e: int) -> bool:
            i = bisect.bisect_left(ends, a + 1)
            return i < len(blocks) and blocks[i][0] < e

        def window(size: int, align: int) -> Tuple[int, int]:
            while True:
                a = d_lo + rng.randrange(0, d_hi - d_lo - size) // 8 * 8 + align
                if not overlaps(a, a + size):
                    return a, a + size

        def n_readers(a: int, e: int) -> int:
            return len({f for h, _ in refs_to(a, e) if (f := img.owner(h, True)) and f not in init_fns})

        real_rd = sorted(len(r["readers"]) for r in summary)
        rounds = []
        for _ in range(args.control):
            rounds.append(sorted(n_readers(*window(r["e"] - r["a"], r["a"] % 8)) for r in summary))
        hit = [sum(1 for v in rd if v) for rd in rounds]
        med = sorted(rd[len(rd) // 2] for rd in rounds)
        print(f"Control ({args.control} rounds, seed {args.seed}; one random same-size window per block, outside all "
              f"blocks): windows with >= 1 reader {min(hit)}-{max(hit)} of {len(summary)} (mean {sum(hit) / len(hit):.1f}) "
              f"vs blocks {len(with_rd)}; median readers per window {med[0]}-{med[-1]} vs blocks {real_rd[len(real_rd) // 2]}")
        big = summary[0]
        sz = big["e"] - big["a"]
        zero = [n_readers(*window(sz, big["a"] % 8)) for _ in range(args.control * 50)]
        zs = sorted(zero)
        print(f"Control for the largest block ({hx(big['a'])}, {sz:,} B, {len(big['readers'])} readers): "
              f"{sum(1 for v in zero if v == 0):,} of {len(zero):,} random {sz:,}-byte windows have 0 readers; "
              f"median {zs[len(zs) // 2]}, min {zs[0]}")
    most = sorted(with_rd, key=lambda r: (-len(r["readers"]), r["a"]))[:6]
    print("Most-read blocks (reader functions / reader refs / slots read / start readers): "
          + "; ".join(f"{hx(r['a'])} ({r['e'] - r['a']:,} B) {len(r['readers']):,}/{r['n_rd']:,}/{len(r['rslots']):,}/"
                      f"{len(r['to_start'])}" for r in most))
    for r in summary[: args.detail]:
        a = r["a"]
        print(f"\nBlock {hx(a)}-{hx(r['e'])} ({r['e'] - a:,} B, {(r['e'] - a) // 8:,} qwords); writers "
              + ", ".join(f"{hx(w[0])}-{hx(w[1])}" for w in sorted(r["writers"])))
        print(f"  RIP refs {r['nref']:,}: writer {r['wr']:,} ({len(r['wslots']):,} slots stored), other initializer "
              f"{r['ini']}, unowned {r['un']}, readers {r['n_rd']:,} from {len(r['readers']):,} functions on "
              f"{len(r['rslots']):,} slots; DIR64 slots pointing in {r['dir64']:,}")
        print("  writer refs by (kind, offset mod 16): "
              + ", ".join(f"{k}+{o:X} {c:,}" for (k, o), c in r["shape"].most_common(4)))
        hk = {x: Counter(rip_access_kind(img, h) for w in r["writers"] for h, y in refs_of(w) if y == x)
              for x in r["heads"][:4]}
        print("  shared heads the writer stores to: "
              + (", ".join(f"{hx(x)} ({len(linkers[x])} startup fns; this writer "
                           + "/".join(f"{k} {c}" for k, c in hk[x].most_common()) + ")"
                           for x in r["heads"][:4]) or "none"))
        for w in sorted(r["writers"]):
            n_h, med, n_e8, cc = handler_profile(lea_code[w])
            print(f"  writer {hx(w[0])} handlers {n_h:,}, median size {med} B, {n_e8:,} make an E8 call; most shared "
                  "callees: " + ", ".join(f"{hx(c)} x{k:,} (all callers {len(callers_of[c]):,})"
                                          for c, k in cc.most_common(3)))
        kinds = Counter(rip_access_kind(img, h) for v in r["readers"].values() for h, _ in v)
        print("  reader access kinds: " + (", ".join(f"{k} {c:,}" for k, c in kinds.most_common()) or "-"))
        print("  readers of the block start: " + (", ".join(hx(f[0]) for f in r["to_start"][:8]) or "none"))
        if r["readers"]:
            print(f"  {'reader':>10s} {'end':>10s} {'size':>7s} {'refs':>5s} {'slots':>5s} {'first_off':>9s} "
                  f"{'E8_in':>6s} {'init_called':>11s} kinds")
        for f, v in sorted(r["readers"].items(), key=lambda kv: (-len(kv[1]), kv[0]))[: args.top]:
            xs = sorted({x for _, x in v})
            kc = Counter(rip_access_kind(img, h) for h, _ in v)
            print(f"  {hx(f[0])} {hx(f[1])} {f[1] - f[0]:7,} {len(v):5,} {len(xs):5,} {'+0x%X' % (xs[0] - a):>9s} "
                  f"{n_callers.get(f[0], 0):6,} {('yes' if init_called(f) else 'no'):>11s} "
                  + " ".join(f"{k}{c}" for k, c in kc.most_common()))
    # Handler family across all loaders: the callee shared by most loaded code addresses.
    all_h = {x for _, fn in loaders for x in lea_code[fn]}
    n_h, med, n_e8, cc = handler_profile(all_h)
    if cc:
        c0, k0 = cc.most_common(1)[0]
        c_sites = n_callers.get(c0, 0)
        print(f"\nHandlers loaded by the {len(loaders)} loaders: {len(all_h):,} distinct ({n_h:,} with an owner, median "
              f"{med} B, {n_e8:,} make an E8 call); most shared callee {hx(c0)}: called by {k0:,} of them; "
              f"image-wide {c_sites:,} E8 sites from {len(callers_of[c0]):,} functions")
        print("  next most shared: " + ", ".join(f"{hx(c)} x{k:,} (all callers {len(callers_of[c]):,})"
                                                for c, k in cc.most_common(4)[1:]))
    # Heads: who links into them, who else uses them.
    print(f"\nShared heads (.data/.bss outside blocks, stored to by >= {args.min_linkers} startup functions): {len(heads)}")
    print(f"{'head':>10s} {'linkers':>7s} {'loaders':>7s} {'blk_wr':>6s} {'refs':>5s} {'stores':>6s} {'loads':>5s} "
          f"{'other_fns':>9s}  other functions (not init-list / loader): begin(size, kinds, E8 callers, init_called)")
    head_rows = []
    for x in heads[: args.limit]:
        rr = refs_to(x, x + 1)
        per: Dict[Optional[Tuple[int, int]], Counter] = defaultdict(Counter)
        for h, _ in rr:
            per[img.owner(h, True)][rip_access_kind(img, h)] += 1
        tot = Counter()
        for k in per.values():
            tot.update(k)
        others = sorted(f for f in per if f is not None and f not in startup)
        n_blk = sum(1 for r in summary if x in r["heads"])
        print(f"{hx(x)} {len(linkers[x]):7,} {len(linkers[x] & loader_fns):7,} {n_blk:6,} {len(rr):5,} "
              f"{tot['store']:6,} {tot['load']:5,} {len(others):9,}  "
              + ", ".join(f"{hx(f[0])}({f[1] - f[0]}B, {'/'.join(f'{k}{c}' for k, c in per[f].most_common())}, "
                          f"{n_callers.get(f[0], 0)}, {'yes' if init_called(f) else 'no'})" for f in others[:4])
              + (f" +{len(others) - 4}" if len(others) > 4 else ""))
        head_rows.append((hx(x), len(linkers[x]), len(linkers[x] & loader_fns), n_blk, len(rr), tot["store"],
                          tot["load"], " ".join(hx(f[0]) for f in others)))
    out = ensure_out(args)
    path = os.path.join(out, "blockreaders.csv")
    write_csv(path, ["block_rva", "end_rva", "bytes", "writers", "refs", "writer_refs", "writer_store0",
                     "writer_store8", "writer_lea0", "init_refs", "unowned_refs", "reader_funcs", "reader_refs",
                     "reader_slots", "start_readers", "dir64_in", "heads"],
              ((hx(r["a"]), hx(r["e"]), r["e"] - r["a"], " ".join(hx(w[0]) for w in sorted(r["writers"])), r["nref"],
                r["wr"], r["shape"][("store", 0)], r["shape"][("store", 8)], r["shape"][("lea", 0)], r["ini"], r["un"],
                len(r["readers"]), r["n_rd"], len(r["rslots"]), " ".join(hx(f[0]) for f in r["to_start"]),
                r["dir64"], " ".join(hx(x) for x in r["heads"])) for r in summary))
    path2 = os.path.join(out, "blockreaders_readers.csv")
    write_csv(path2, ["block_rva", "reader_rva", "reader_end_rva", "refs", "slots", "first_slot", "e8_callers",
                      "init_called", "kinds"],
              ((hx(r["a"]), hx(f[0]), hx(f[1]), len(v), len({x for _, x in v}), hx(min(x for _, x in v)),
                n_callers.get(f[0], 0), int(init_called(f)),
                " ".join(f"{k}:{c}" for k, c in Counter(rip_access_kind(img, h) for h, _ in v).most_common()))
               for r in summary for f, v in sorted(r["readers"].items(), key=lambda kv: (-len(kv[1]), kv[0]))))
    path3 = os.path.join(out, "blockreaders_heads.csv")
    write_csv(path3, ["head_rva", "linkers", "loader_linkers", "blocks", "refs", "stores", "loads", "other_funcs"],
              head_rows)
    print(f"Wrote {path}\nWrote {path2}\nWrote {path3}")
    return 0


def cmd_bounded(args: argparse.Namespace) -> int:
    """
    Sentinel-bounded pointer tables: DIR64 runs whose start-8 and end are both
    RIP-referenced from the same function (begin/end iteration, _initterm-style
    CRT lists, linker-section registration arrays).
    """
    img = load(args)
    slots, ptargets = img.reloc_index()
    s_set = set(slots)
    img.pointer_run_start(slots[0])  # builds _slot_set
    starts = [s for s in slots if (s - 8) not in s_set]
    runs = []
    for s in starts:
        e = s
        while e in s_set:
            e += 8
        runs.append((s, e))
    want = {s - 8 for s, _ in runs} | {e for _, e in runs}
    hits, rtg = img.riprel_index()
    owners: Dict[int, set] = defaultdict(set)
    for h, x in zip(hits, rtg):
        if x in want:
            f = img.owner(h, True)
            if f:
                owners[x].add(f)
    found = []
    for s, e in runs:
        common = owners.get(s - 8, set()) & owners.get(e, set())
        if common:
            found.append((s, e, sorted(common)))
    found.sort(key=lambda r: -(r[1] - r[0]))
    print(f"DIR64 runs: {len(runs):,}; bounded by references to start-8 and end from one function: {len(found):,}")
    print(f"{'run':>10s} {'end':>10s} {'slots':>6s} {'section':8s} {'kinds':28s} iterator function(s)")
    for s, e, fns in found[: args.limit]:
        kc = Counter(run_kinds(img, s, e))
        print(f"{hx(s)} {hx(e)} {(e - s) // 8:6,} {img.section_of(s):8s} "
              f"{', '.join(f'{k} {c}' for k, c in kc.most_common(3)):28s} "
              + ", ".join(f"{hx(a)}({b_ - a}B)" for a, b_ in fns[:3]))
    out = ensure_out(args)
    path = os.path.join(out, "bounded_tables.csv")
    write_csv(path, ["run_rva", "end_rva", "slots", "section", "iterators"],
              ((hx(s), hx(e), (e - s) // 8, img.section_of(s), " ".join(hx(a) for a, _ in fns)) for s, e, fns in found))
    print(f"Wrote {path}")
    return 0


def cmd_codechains(args: argparse.Namespace) -> int:
    """
    Struct arrays holding one code pointer per record: lone DIR64 slots (1-slot
    runs) targeting code, at a constant stride 16..--max-stride, >= --min-len records.
    A {u64 hash, handler} table (hash not relocated) shows up as stride 0x10.
    """
    img = load(args)
    slots, ptargets = img.reloc_index()
    s_set = set(slots)
    tg = dict(zip(slots, ptargets))
    fb = set(img.functions()[0])
    lf = set(img.leaf_ranges()[0])
    text = img.section(".text")
    t_lo, t_hi = text.vaddr, text.vaddr + text.vsize
    lone = sorted(s for s in slots if (s - 8) not in s_set and (s + 8) not in s_set and t_lo <= tg[s] < t_hi)
    chains: List[List[int]] = []
    i = 0
    while i < len(lone) - 1:
        d = lone[i + 1] - lone[i]
        j = i + 1
        if 8 < d <= args.max_stride:
            while j + 1 < len(lone) and lone[j + 1] - lone[j] == d:
                j += 1
        if j - i + 1 >= args.min_len and 8 < d <= args.max_stride:
            chains.append(lone[i:j + 1])
            i = j + 1
        else:
            i += 1
    chains.sort(key=len, reverse=True)
    strides = Counter(c[1] - c[0] for c in chains)
    hits, rtg = img.riprel_index()
    rip_sorted = sorted(set(rtg))
    ptr_sorted = sorted(set(ptargets))
    print(f"Lone code-pointer slots: {len(lone):,}; chains (>= {args.min_len} records, stride 16..0x{args.max_stride:X}): "
          f"{len(chains):,} holding {sum(len(c) for c in chains):,} slots")
    print("  strides: " + ", ".join(f"0x{s_:X} x{c}" for s_, c in strides.most_common(8)))
    print(f"{'head':>10s} {'stride':>6s} {'records':>7s} {'section':8s} {'func':>5s} {'leaf':>5s} {'distinct':>8s} "
          f"{'ascending':>9s} {'rip_near_head':>13s} {'ptr_near_head':>13s}")
    out_rows = []
    for c in chains[: args.limit]:
        d = c[1] - c[0]
        t = [tg[s] for s in c]
        nf = sum(1 for x in t if x in fb)
        nl = sum(1 for x in t if x in lf)
        asc = sum(1 for a, b_ in zip(t, t[1:]) if b_ > a)
        lo_ = c[0] - d + 1
        kr = bisect.bisect_left(rip_sorted, lo_)
        rr = [x for x in rip_sorted[kr:kr + 4] if x <= c[0]]
        kp = bisect.bisect_left(ptr_sorted, lo_)
        pp = [x for x in ptr_sorted[kp:kp + 4] if x <= c[0]]
        print(f"{hx(c[0])} {'0x%X' % d:>6s} {len(c):7,} {img.section_of(c[0]):8s} {nf:5,} {nl:5,} {len(set(t)):8,} "
              f"{asc:9,} {(hx(rr[0]) if rr else '-'):>13s} {(hx(pp[0]) if pp else '-'):>13s}")
    for c in chains:
        d = c[1] - c[0]
        out_rows.append((hx(c[0]), d, len(c), img.section_of(c[0])))
    out = ensure_out(args)
    path = os.path.join(out, "codechains.csv")
    write_csv(path, ["head_rva", "stride", "records", "section"], out_rows)
    print(f"Wrote {path}")
    return 0


def run_bounds(img: AddrImage, slot: int) -> Tuple[int, int]:
    """(start, end_exclusive) of the contiguous DIR64 run holding slot."""
    start = img.pointer_run_start(slot)
    end = slot
    s_set = img._slot_set  # type: ignore[attr-defined]
    while end in s_set:
        end += 8
    return start, end


def kind_period(kinds: List[str], max_p: int = 16, min_match: float = 0.95) -> int:
    """Smallest period p (1..max_p) with kinds[i] == kinds[i+p] for >= min_match of positions; 0 if none."""
    n = len(kinds)
    for p in range(1, max_p + 1):
        if n < 2 * p:
            break
        ok = sum(1 for i in range(n - p) if kinds[i] == kinds[i + p])
        if ok >= min_match * (n - p):
            return p
    return 0


def run_kinds(img: AddrImage, start: int, end: int) -> List[str]:
    """Per-slot kind with code split into func (.pdata begin) / leaf (leaf start) / code (other)."""
    cache = img.__dict__.get("_run_kinds_ctx")
    if cache is None or cache[3] != img.leaf_sources:
        cache = (dict(zip(*img.reloc_index())), set(img.functions()[0]), set(img.leaf_ranges()[0]), img.leaf_sources)
        img.__dict__["_run_kinds_ctx"] = cache
    tg, fb, lf, _ = cache
    out = []
    for s in range(start, end, 8):
        x = tg[s]
        k = img.slot_kind(x)
        if k == "code":
            k = "func" if x in fb else ("leaf" if x in lf else "code")
        out.append(k)
    return out


def cmd_ptrrun(args: argparse.Namespace) -> int:
    """Describe one contiguous DIR64 pointer run: target kinds, duplicates, ordering, period, users."""
    img = load(args)
    rva = parse_rva(args.rva, img.base)
    if rva is None:
        raise SystemExit(f"error: expected hex RVA/VA, got {args.rva!r}")
    img.reloc_index()
    img.pointer_run_start(rva)  # builds the slot set
    if rva not in img._slot_set:  # type: ignore[attr-defined]
        raise SystemExit(f"error: {hx(rva)} is not a DIR64 slot")
    start, end = run_bounds(img, rva)
    n = (end - start) // 8
    tg = dict(zip(*img.reloc_index()))
    targets = [tg[s] for s in range(start, end, 8)]
    kinds = run_kinds(img, start, end)
    kc = Counter(kinds)
    dup = Counter(targets)
    shared = [(t, c) for t, c in dup.most_common(3) if c > 1]
    code_t = [t for t, k in zip(targets, kinds) if k in ("func", "leaf", "code")]
    inc = sum(1 for a, b_ in zip(code_t, code_t[1:]) if b_ > a)
    per = kind_period(kinds)
    print(f"Run {hx(start)}-{hx(end)} ({img.section_of(start)}): {n:,} slots; query {hx(rva)} = index {(rva - start) // 8}")
    print("  target kinds: " + ", ".join(f"{k} {c:,}" for k, c in kc.most_common()))
    print(f"  distinct targets {len(dup):,}; most repeated: "
          + (", ".join(f"{hx(t)} x{c}" for t, c in shared) or "none"))
    print(f"  code targets ascending: {inc:,} of {max(0, len(code_t) - 1):,} consecutive pairs; kind period: {per or '-'}")
    hits, rtg = img.riprel_index()
    to_start = [h for h, x in zip(hits, rtg) if x == start]
    in_run = [(h, x) for h, x in zip(hits, rtg) if start < x < end]
    owners = sorted({f for h in to_start if (f := img.owner(h, True))})
    in_owners = {f[0] for h, _ in in_run if (f := img.owner(h, True))}
    abs_in = sum(1 for t in img.reloc_index()[1] if start <= t < end)
    print(f"  RIP refs to start: {len(to_start):,} from {len(owners):,} functions "
          + ", ".join(f"{hx(a)}({b_ - a}B)" for a, b_ in owners[:6]))
    print(f"  RIP refs inside the run: {len(in_run):,} from {len(in_owners):,} functions; DIR64 pointers into the run: {abs_in:,}")
    vts, _ = split_vtables(img)
    inside = [v for v, _ in vts if start <= v < end]
    print(f"  split-vtable starts inside the run (RIP-referenced code-pointer slots): {len(inside):,}")
    # Sentinel bounds (initterm style): references to the qword before the run and to its end.
    pre = sorted({f for h, x in zip(hits, rtg) if x == start - 8 and (f := img.owner(h, True))})
    post = sorted({f for h, x in zip(hits, rtg) if x == end and (f := img.owner(h, True))})
    both = sorted(set(pre) & set(post))
    print(f"  RIP refs to start-8: {len(pre)} fn, to end: {len(post)} fn, both: "
          + (", ".join(f"{hx(a)}-{hx(b_)}" for a, b_ in both) or "-"))
    if args.calls_to:
        tgt_fn = parse_rva(args.calls_to, img.base)
        cs, cc = img.call_index(True)
        callers_of = {f[0] for s, c in zip(cs, cc) if c == tgt_fn and (f := img.owner(s, True))}
        jsec = img.section(".text")
        tt = img.data[jsec.raw_ptr: jsec.raw_ptr + min(jsec.raw_size, jsec.vsize)]
        p = tt.find(b"\xE9")
        while 0 <= p <= len(tt) - 5:
            if jsec.vaddr + p + 5 + struct.unpack_from("<i", tt, p + 1)[0] == tgt_fn:
                f = img.owner(jsec.vaddr + p, True)
                if f:
                    callers_of.add(f[0])
            p = tt.find(b"\xE9", p + 1)
        n_call = sum(1 for t in set(targets) if t in callers_of)
        print(f"  run targets that call or tail-jump to {hx(tgt_fn)}: {n_call:,} of {len(set(targets)):,} "
              f"(all callers of it: {len(callers_of):,})")
    out = ensure_out(args)
    path = os.path.join(out, f"ptrrun_{start:08X}.csv")
    write_csv(path, ["index", "slot_rva", "target_rva", "kind"],
              ((i, hx(start + 8 * i), hx(t), k) for i, (t, k) in enumerate(zip(targets, kinds))))
    print(f"Wrote {path}")
    return 0


def vt_hierarchy(args, img, vts, rows, groups, data, rd, base) -> None:
    """
    Base-class candidates inside shared-slot families. Edge A -> B ("A looks like a
    base of B") when A is strictly shorter than B and at least --base-min of A's
    slots hold the same target at the same index in B (inherited, not overridden).
    A family is rooted when one vtable has an edge to >= 80% of the other members.
    """
    def slots_of(vi: int) -> List[int]:
        v, n = vts[vi]
        return [struct.unpack_from("<Q", data, rd.raw_ptr + (v + 8 * k - rd.vaddr))[0] - base for k in range(n)]
    fams = [g for g in groups.values() if len(g) >= 3]
    rooted = 0
    depth_c: Counter = Counter()
    n_edges = 0
    roots: Dict[int, Tuple[int, int]] = {}  # family key (min member) -> (root vi, out-degree)
    for g in fams:
        sl = {vi: slots_of(vi) for vi in g}
        out: Dict[int, List[int]] = defaultdict(list)
        for a in g:
            la = len(sl[a])
            for b_ in g:
                lb = len(sl[b_])
                if la < lb:
                    eq = sum(1 for k in range(la) if sl[a][k] == sl[b_][k])
                    if eq >= args.base_min * la:
                        out[a].append(b_)
        n_edges += sum(len(x) for x in out.values())
        if out:
            r = max(out, key=lambda a: (len(out[a]), -len(sl[a])))
            roots[min(g)] = (r, len(out[r]))
            if len(out[r]) >= 0.8 * (len(g) - 1):
                rooted += 1
        # Longest base->derived chain (edges go strictly shorter -> longer, so this is a DAG).
        order = sorted(g, key=lambda vi: len(sl[vi]))
        best = {vi: 1 for vi in g}
        for a in order:
            for b_ in out.get(a, ()):
                best[b_] = max(best[b_], best[a] + 1)
        depth_c[min(max(best.values()), 6)] += 1
    print(f"Hierarchy (--base-min {args.base_min:.0%}): {len(fams):,} families with >= 3 vtables; "
          f"{n_edges:,} base->derived edges; rooted (one vtable is a base of >= 80% of the others): {rooted:,}")
    print("  longest base->derived chain (vtables): " + ", ".join(
        f"{'>=6' if k == 6 else k}: {c:,}" for k, c in sorted(depth_c.items())))
    # Check against names: when the named members of a family share one accessor leaf at one index,
    # the root should hold that same leaf there (an inherited name getter).
    chk = agree = 0
    for g in fams:
        named = [vi for vi in g if rows[vi][2]]
        if len(named) < 2 or min(g) not in roots:
            continue
        common = set.intersection(*({(k, q) for k, q, _ in rows[vi][2]} for vi in named))
        if not common:
            continue
        chk += 1
        r = roots[min(g)][0]
        rs = slots_of(r)
        agree += any(k < len(rs) and rs[k] == q for k, q in common)
    print(f"  families whose named members share one accessor leaf: {chk:,}; root holds that leaf: {agree:,}")
    # Consensus view (works for equal-length siblings): per index, the most common target among members.
    # The member matching the consensus best is the base candidate ("medoid"); indices where members
    # disagree are the overridden virtuals.
    full_match = 0
    over_share: List[float] = []
    medoid: Dict[int, Tuple[int, float]] = {}
    for g in fams:
        sl = {vi: slots_of(vi) for vi in g}
        maxn = max(len(x) for x in sl.values())
        cons, uniform, varied = [], 0, 0
        for k in range(maxn):
            col = Counter(sl[vi][k] for vi in g if k < len(sl[vi]))
            cons.append(col.most_common(1)[0][0])
            if sum(col.values()) >= 2:
                if len(col) == 1:
                    uniform += 1
                else:
                    varied += 1
        score = {vi: sum(1 for k, q in enumerate(sl[vi]) if q == cons[k]) / len(sl[vi]) for vi in g}
        m = max(g, key=lambda vi: (score[vi], -len(sl[vi])))
        medoid[min(g)] = (m, score[m])
        full_match += score[m] == 1.0
        if uniform + varied:
            over_share.append(varied / (uniform + varied))
    over_share.sort()
    q = lambda f: over_share[int(f * (len(over_share) - 1))] if over_share else 0.0
    print(f"  consensus: families with a member equal to the per-index consensus at every slot: {full_match:,} of {len(fams):,}; "
          f"overridden share of shared indices: median {q(0.5):.0%}, quartiles {q(0.25):.0%} / {q(0.75):.0%}")
    for probe in args.hier_probe or []:
        pv = parse_rva(probe, img.base)
        vi = next((i for i, (v, _) in enumerate(vts) if v == pv), None)
        if vi is None:
            continue
        g = next(g for g in groups.values() if vi in g)
        if min(g) in medoid:
            mv, sc = medoid[min(g)]
            print(f"  probe {hx(pv)}: consensus medoid {hx(vts[mv][0])} ({vts[mv][1]} slots, {sc:.0%} of slots = consensus)"
                  + (f", label {rows[mv][2][0][2]}" if rows[mv][2] else ""))
    for probe in args.hier_probe or []:
        pv = parse_rva(probe, img.base)
        vi = next((i for i, (v, _) in enumerate(vts) if v == pv), None)
        if vi is None:
            print(f"  probe {probe}: not a split vtable start")
            continue
        g = next(g for g in groups.values() if vi in g)
        r, deg = roots.get(min(g), (None, 0))
        lens = Counter(vts[x][1] for x in g)
        print(f"  probe {hx(pv)}: family of {len(g)} (slots " + ", ".join(f"{k}x{c}" for k, c in sorted(lens.items()))
              + f"); root {hx(vts[r][0]) + ' (%d slots, base of %d)' % (vts[r][1], deg) if r is not None else '-'}"
              + (f"; root label {rows[r][2][0][2]}" if r is not None and rows[r][2] else ""))


def merge_ctor_pairs(args, vts, rows, groups, fam_of, fvts, first_hit, lab_fam) -> None:
    """
    Co-installed vtable pairs -> family merges. Each pair gets features:
      inst   = co-installed by 1 or >= 2 distinct installers
      order  = install order vs length (first-installed shorter / longer / equal)
      dist   = .rdata distance between the two vtables (near <= 0x400, mid <= 0x4000, far)
    Ground truth = already in the same shared-slot family, scored only on pairs
    whose vtables are both in multi-vtable families. Buckets (inst, order, dist)
    with precision >= --merge-min-prec on >= 20 scored pairs are merged.
    """
    feats: Dict[Tuple[int, int], Dict[str, object]] = {}
    for f, s in fvts.items():
        if not 2 <= len(s) <= args.ctor_max:
            continue
        lst = sorted(s, key=lambda vi: first_hit[(f, vi)])
        for i, a in enumerate(lst):
            for b_ in lst[i + 1:]:
                key = (min(a, b_), max(a, b_))
                d = feats.setdefault(key, {"n": 0, "ord": None})
                d["n"] = int(d["n"]) + 1
                if d["ord"] is None:
                    la, lb = vts[a][1], vts[b_][1]  # a installed first
                    d["ord"] = "short_first" if la < lb else ("long_first" if la > lb else "equal")

    def bucket(p: Tuple[int, int], d: Dict[str, object]) -> Tuple[str, str, str]:
        dist = abs(vts[p[0]][0] - vts[p[1]][0])
        db = "near" if dist <= 0x400 else ("mid" if dist <= 0x4000 else "far")
        return ("inst>=2" if int(d["n"]) >= 2 else "inst=1", str(d["ord"]), db)

    def scored(p: Tuple[int, int]) -> bool:
        return len(groups[fam_of[p[0]]]) >= 2 and len(groups[fam_of[p[1]]]) >= 2

    stats: Dict[Tuple[str, str, str], List[int]] = defaultdict(lambda: [0, 0, 0])  # pairs, scored, same
    for p, d in feats.items():
        st = stats[bucket(p, d)]
        st[0] += 1
        if scored(p):
            st[1] += 1
            st[2] += fam_of[p[0]] == fam_of[p[1]]
    n_sc = sum(s[1] for s in stats.values())
    n_same = sum(s[2] for s in stats.values())
    print(f"Pair features ({len(feats):,} distinct co-installed pairs; scored {n_sc:,}, same family {n_same:,} "
          f"= {100 * n_same / max(1, n_sc):.1f}%):")
    for fi, name in enumerate(("installers", "order", "distance")):
        marg: Dict[str, List[int]] = defaultdict(lambda: [0, 0, 0])
        for b_, s in stats.items():
            m = marg[b_[fi]]
            for j in range(3):
                m[j] += s[j]
        print(f"  {name:10s}: " + "; ".join(f"{k} {m[0]:,} pairs, {m[2]:,}/{m[1]:,} same ({100 * m[2] / max(1, m[1]):.0f}%)"
                                          for k, m in sorted(marg.items())))
    chosen = {b_ for b_, s in stats.items() if s[1] >= 20 and s[2] / s[1] >= args.merge_min_prec}
    print(f"Buckets with >= 20 scored pairs and precision >= {args.merge_min_prec:.0%}: {len(chosen)}")
    for b_ in sorted(chosen, key=lambda x: -stats[x][1]):
        s = stats[b_]
        print(f"  {'/'.join(b_):28s} pairs {s[0]:,}  scored {s[1]:,}  same {s[2]:,} ({100 * s[2] / s[1]:.0f}%)")
    # Merge chosen pairs on top of the shared-slot families.
    parent = {g: g for g in groups}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    merged_pairs = new_links = 0
    for p, d in feats.items():
        if bucket(p, d) in chosen:
            merged_pairs += 1
            ra, rb = find(fam_of[p[0]]), find(fam_of[p[1]])
            if ra != rb:
                parent[rb] = ra
                new_links += 1
    big: Dict[int, List[int]] = defaultdict(list)
    for g, members in groups.items():
        big[find(g)].extend(members)
    multi = [m for m in big.values() if len(m) >= 2]
    sz = sorted((len(m) for m in multi), reverse=True)
    print(f"Merged {merged_pairs:,} pairs ({new_links:,} joined two different families): "
          f"{len(multi):,} families with >= 2 vtables covering {sum(sz):,} of {len(vts):,}; largest "
          + ", ".join(str(x) for x in sz[:6]))
    # Purity after merging + how many shared-slot families each name family now spans.
    root = {vi: find(fam_of[vi]) for vi in range(len(vts))}
    idx_sets: Dict[int, List[set]] = defaultdict(list)
    for vi in lab_fam:
        idx_sets[root[vi]].append({k for k, _, _ in rows[vi][2]})
    conflicts = sum(1 for lst in idx_sets.values() if not set.intersection(*lst))
    print(f"Accessor-index conflicts after merging: {conflicts:,} of {len(idx_sets):,} families with a named member")
    nf: Dict[Tuple[int, int], set] = defaultdict(set)
    nf0: Dict[Tuple[int, int], set] = defaultdict(set)
    for vi, f in lab_fam.items():
        nf[f].add(root[vi])
        nf0[f].add(fam_of[vi])
    for f in sorted(nf, key=lambda k: -len(nf0[k])):
        if len(nf0[f]) > 1 or len(nf[f]) > 1:
            print(f"  name family slots {f[0]} idx {f[1]}: families {len(nf0[f])} -> {len(nf[f])}")
    reach = sum(len(big[r]) for r in {root[vi] for vi in lab_fam})
    print(f"Vtables in a family with a named member: {reach:,}")


def cmd_vtables(args: argparse.Namespace) -> int:
    """Split COL-less vtables at RIP-referenced slots and label them by name-accessor leaves."""
    img = load(args)
    vts, st = split_vtables(img)
    _, _, anon = count_anonymous_vtables(img, set())
    sizes = sorted(n for _, n in vts)
    print(f"Merged candidates (rtti, prev qword not code): {len(anon):,}")
    print(f"Split vtables (every RIP-referenced code-pointer qword in .rdata): {st['starts']:,} "
          f"({st['mid']:,} start right after another code pointer, i.e. were merged)")
    print(f"  slots: median {sizes[len(sizes) // 2]}, >= 10 slots {sum(1 for n in sizes if n >= 10):,}, max {sizes[-1]}; "
          f"1-slot {sum(1 for n in sizes if n == 1):,}, 2-slot {sum(1 for n in sizes if n == 2):,}")
    # A split piece of 1-2 slots right before another start would suggest a mid-vtable RIP reference.
    nxt = {v: v + 8 * n for v, n in vts}
    start_set_ = {v for v, _ in vts}
    tiny_before = sum(1 for v, n in vts if n <= 2 and nxt[v] in start_set_)
    print(f"  1-2 slot pieces directly followed by another start (possible mid-vtable reference): {tiny_before:,}")
    acc = name_accessors(img, args.max_size)
    data, base = img.data, img.base
    rd = img.section(".rdata")
    tx = img.section(".text")

    def merged(v: int) -> int:
        q = struct.unpack_from("<Q", data, rd.raw_ptr + (v - 8 - rd.vaddr))[0] - base
        return int(tx.vaddr <= q < tx.vaddr + tx.vsize)
    rows = []
    for v, n in vts:
        labels = []
        for k in range(n):
            q = struct.unpack_from("<Q", data, rd.raw_ptr + (v + 8 * k - rd.vaddr))[0] - base
            if q in acc:
                labels.append((k, q, acc[q][1]))
        rows.append((v, n, labels))
    labeled = [r for r in rows if r[2]]
    idx = Counter(k for _, _, lab in labeled for k, _, _ in lab)
    n_multi = sum(1 for r in labeled if len(r[2]) > 1)
    used_acc = {q for _, _, lab in labeled for _, q, _ in lab}
    print(f"Name-accessor leaves (<= {args.max_size} bytes, 1 RIP ref -> identifier C-string, sources "
          f"{','.join(img.leaf_sources)}): {len(acc):,}; in a split vtable slot: {len(used_acc):,}")
    print(f"Labeled vtables: {len(labeled):,} of {len(vts):,} ({n_multi:,} with > 1 accessor); "
          f"accessor slot index top: " + ", ".join(f"{k}x{c}" for k, c in idx.most_common(8)))
    # Families: labeled vtables grouped by (vtable length, first accessor index).
    fam: Dict[Tuple[int, int], List[str]] = defaultdict(list)
    for v, n, lab in labeled:
        fam[(n, lab[0][0])].append(lab[0][2])
    print(f"Families (slots, accessor index) with >= 2 vtables: {sum(1 for x in fam.values() if len(x) >= 2):,}; "
          f"vtables in them: {sum(len(x) for x in fam.values() if len(x) >= 2):,}")
    for (n, k), names in sorted(fam.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(names) < 2:
            break
        print(f"  slots {n:4d} idx {k:4d}: {len(names):3d}  {', '.join(sorted(names)[:6])}"
              + (" ..." if len(names) > 6 else ""))
    # Inheritance families without strings: vtables that share a slot target at the same index.
    # Identical-code folding makes tiny stubs shared by unrelated classes, so a target counts only
    # if it occurs at a single index across all vtables and in at most --cap vtables.
    slot_rows: Dict[int, List[Tuple[int, int]]] = defaultdict(list)  # target -> [(vtable#, index)]
    for vi, (v, n) in enumerate(vts):
        for k in range(n):
            q = struct.unpack_from("<Q", data, rd.raw_ptr + (v + 8 * k - rd.vaddr))[0] - base
            slot_rows[q].append((vi, k))
    parent = list(range(len(vts)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    n_cons = n_used = 0
    for q, lst in slot_rows.items():
        idxs = {k for _, k in lst}
        vset = {vi for vi, _ in lst}
        if len(idxs) == 1:
            n_cons += 1
        if len(idxs) == 1 and 2 <= len(vset) <= args.cap:
            n_used += 1
            it = iter(vset)
            r0_ = find(next(it))
            for vi in it:
                parent[find(vi)] = r0_
    groups: Dict[int, List[int]] = defaultdict(list)
    for vi in range(len(vts)):
        groups[find(vi)].append(vi)
    multi = [g for g in groups.values() if len(g) >= 2]
    gsz = sorted((len(g) for g in multi), reverse=True)
    print(f"Slot targets: {len(slot_rows):,} distinct; at a single index {n_cons:,}; "
          f"used to link (single index, 2..{args.cap} vtables) {n_used:,}")
    print(f"Shared-slot families: {len(multi):,} with >= 2 vtables, covering {sum(gsz):,} of {len(vts):,} vtables; "
          f"largest " + ", ".join(str(x) for x in gsz[:8]))
    # Purity check against the name-labeled vtables: the (slots, index) name families as ground truth.
    lab_fam = {vi: (vts[vi][1], rows[vi][2][0][0]) for vi in range(len(vts)) if rows[vi][2]}
    by_group: Dict[int, set] = defaultdict(set)
    for vi, f in lab_fam.items():
        by_group[find(vi)].add(f)
    name_fams: Dict[Tuple[int, int], set] = defaultdict(set)
    for vi, f in lab_fam.items():
        name_fams[f].add(find(vi))
    mixed = sum(1 for s in by_group.values() if len(s) > 1)
    # Real conflict: the named vtables of one family share no accessor index at all.
    idx_sets: Dict[int, List[set]] = defaultdict(list)
    for vi in lab_fam:
        idx_sets[find(vi)].append({k for k, _, _ in rows[vi][2]})
    conflicts = sum(1 for lst in idx_sets.values() if not set.intersection(*lst))
    print(f"Accessor-index conflicts (named members of one family share no accessor index): "
          f"{conflicts:,} of {len(idx_sets):,} families with a named member")
    big = {f: g for f, g in name_fams.items() if len(fam[f]) >= 2}
    whole = sum(1 for g in big.values() if len(g) == 1)
    print(f"Purity vs name families: labeled vtables fall in {len(by_group):,} shared-slot families, "
          f"{mixed:,} of them mix name families; {whole:,} of {len(big):,} name families (>= 2 vtables) "
          f"sit in a single shared-slot family")
    for g, s in sorted(by_group.items(), key=lambda kv: -len(groups[kv[0]])):
        if len(s) > 1:
            ex = sorted({rows[vi][2][0][2] for vi in groups[g] if rows[vi][2]})
            print(f"  mixed family {hx(vts[min(groups[g])][0])} ({len(groups[g])} vtables): (slots, idx) "
                  + ", ".join(f"{a}/{b}" for a, b in sorted(s)) + f"; names {', '.join(ex[:6])}")
    named_groups = {find(vi) for vi in lab_fam}
    reach = sum(len(groups[g]) for g in named_groups)
    print(f"Vtables in a shared-slot family that contains a name-labeled vtable: {reach:,}")
    for f, g in sorted(big.items(), key=lambda kv: -len(fam[kv[0]])):
        sizes_ = sorted((len(groups[x]) for x in g), reverse=True)
        print(f"  name family slots {f[0]} idx {f[1]} ({len(fam[f])} named, e.g. {sorted(fam[f])[0]}): "
              f"shared-slot families {len(g)}, sizes {sizes_[:4]}")
    fam_of = {vi: find(vi) for vi in range(len(vts))}
    if args.hierarchy:
        vt_hierarchy(args, img, vts, rows, groups, data, rd, base)
    # Spread names: every vtable in a shared-slot family that has a named member gets the family's names.
    fam_names: Dict[int, List[str]] = defaultdict(list)
    for vi in lab_fam:
        fam_names[fam_of[vi]].append(rows[vi][2][0][2])
    spread = [vi for vi in range(len(vts)) if not rows[vi][2] and fam_of[vi] in fam_names]
    print(f"Family-spread labels: {len(spread):,} unnamed vtables share a family with a named one "
          f"(total labeled {len(lab_fam) + len(spread):,})")
    hint_of: Dict[int, Tuple[str, int]] = {}
    if args.hints:
        # String hints: identifier strings RIP-referenced by the vtable's slot methods (.pdata or leaf),
        # ignoring strings used by more than --hint-max-funcs functions (logging/format noise).
        hits, rtg = img.riprel_index()
        ident = re.compile(r"[A-Za-z_][A-Za-z0-9_:]{5,}")
        sid = {r: t for r, e, t in img.strings() if e == "ascii" and ident.fullmatch(t)}
        fstr: Dict[int, set] = defaultdict(set)
        for h, x in zip(hits, rtg):
            if x in sid:
                fn = img.owner(h, True)
                if fn:
                    fstr[fn[0]].add(x)
        users = Counter(x for s in fstr.values() for x in s)
        for vi, (v, n) in enumerate(vts):
            c: Counter = Counter()
            acc_slots = {q for _, q, _ in rows[vi][2]}
            for k in range(n):
                q = struct.unpack_from("<Q", data, rd.raw_ptr + (v + 8 * k - rd.vaddr))[0] - base
                if q in acc_slots:
                    continue  # exclude name accessors so hints are independent evidence
                for x in fstr.get(q, ()):
                    if users[x] <= args.hint_max_funcs:
                        c[x] += 1
            if c:
                x, cnt = c.most_common(1)[0]
                hint_of[vi] = (sid[x], cnt)
        n_named_hint = sum(1 for vi in lab_fam if vi in hint_of)
        ok = sum(1 for vi in lab_fam if vi in hint_of
                 and any(tok.lower() in hint_of[vi][0].lower()
                         for tok in re.findall(r"[A-Z][a-z]{3,}|[a-z]{4,}", rows[vi][2][0][2].replace("ptxu_", "").replace("ptxd_", ""))))
        print(f"String hints (--hint-max-funcs {args.hint_max_funcs}): {len(hint_of):,} of {len(vts):,} vtables; "
              f"named vtables with a hint {n_named_hint:,}, hint shares a word with the name {ok:,}")
        multi_hint = sum(1 for h in hint_of.values() if h[1] >= 2)
        print(f"  hints backed by >= 2 slot methods: {multi_hint:,}")
    ctor_hint: Dict[int, str] = {}
    if args.ctors:
        # Installers: functions (.pdata or leaf) that RIP-reference a vtable start (constructors/destructors).
        hits, rtg = img.riprel_index()
        vt_index = {v: vi for vi, (v, _) in enumerate(vts)}
        inst: Dict[int, set] = defaultdict(set)      # vtable# -> installer starts
        fvts: Dict[int, set] = defaultdict(set)      # installer -> vtable#s
        first_hit: Dict[Tuple[int, int], int] = {}   # (installer, vtable#) -> first hit RVA
        for h, x in zip(hits, rtg):
            vi = vt_index.get(x)
            if vi is not None:
                fn = img.owner(h, True)
                if fn:
                    inst[vi].add(fn[0])
                    fvts[fn[0]].add(vi)
                    first_hit.setdefault((fn[0], vi), h)
        ni = Counter(len(s) for s in inst.values())
        nv = Counter(min(len(s), 6) for s in fvts.values())
        print(f"Installers: {len(inst):,} of {len(vts):,} vtables have >= 1 installing function "
              f"({len(fvts):,} functions); installers per vtable 1:{ni[1]:,} 2:{ni[2]:,} >=3:{sum(c for k, c in ni.items() if k >= 3):,}")
        print("  vtables per installer: " + ", ".join(f"{'>=6' if k == 6 else k}:{c:,}" for k, c in sorted(nv.items())))
        # Co-installed pairs (functions installing 2..--ctor-max vtables) vs shared-slot families.
        pairs = set()
        for f, s in fvts.items():
            if 2 <= len(s) <= args.ctor_max:
                lst = sorted(s)
                pairs.update((a, b_) for i_, a in enumerate(lst) for b_ in lst[i_ + 1:])
        same = sum(1 for a, b_ in pairs if fam_of[a] == fam_of[b_])
        both_fam = sum(1 for a, b_ in pairs if len(groups[fam_of[a]]) >= 2 and len(groups[fam_of[b_]]) >= 2)
        rng = random.Random(0)
        ids = list(range(len(vts)))
        ctl = sum(1 for _ in range(len(pairs) or 1) if fam_of[rng.choice(ids)] == fam_of[rng.choice(ids)])
        print(f"Co-installed vtable pairs (installer with 2..{args.ctor_max} vtables): {len(pairs):,}; "
              f"same shared-slot family {same:,} ({100 * same / max(1, len(pairs)):.1f}%); both in a multi-vtable family "
              f"{both_fam:,}; random-pair control {ctl:,} of {len(pairs) or 1:,} ({100 * ctl / max(1, len(pairs)):.1f}%)")
        # Name agreement on co-installed pairs where both are named.
        nn = [(a, b_) for a, b_ in pairs if rows[a][2] and rows[b_][2]]
        nn_idx = sum(1 for a, b_ in nn if {k for k, _, _ in rows[a][2]} & {k for k, _, _ in rows[b_][2]})
        print(f"  pairs with both vtables named: {len(nn):,}; sharing an accessor index {nn_idx:,}")
        if args.merge_ctors:
            merge_ctor_pairs(args, vts, rows, groups, fam_of, fvts, first_hit, lab_fam)
        # Constructor string hints.
        ident = re.compile(r"[A-Za-z_][A-Za-z0-9_:]{5,}")
        sid = {r: t for r, e, t in img.strings() if e == "ascii" and ident.fullmatch(t)}
        fs: Dict[int, set] = defaultdict(set)
        for h, x in zip(hits, rtg):
            if x in sid:
                fn = img.owner(h, True)
                if fn:
                    fs[fn[0]].add(x)
        users = Counter(x for s in fs.values() for x in s)
        for vi, fl in inst.items():
            c = Counter(x for f in fl if len(fvts[f]) <= args.ctor_max for x in fs.get(f, ())
                        if users[x] <= args.hint_max_funcs)
            if c:
                ctor_hint[vi] = sid[c.most_common(1)[0][0]]
        named_h = [vi for vi in ctor_hint if rows[vi][2]]
        agree = sum(1 for vi in named_h if any(tok.lower() in ctor_hint[vi].lower() for tok in
                    re.findall(r"[A-Z][a-z]{3,}|[a-z]{4,}", rows[vi][2][0][2].replace("ptxu_", "").replace("ptxd_", ""))))
        print(f"Constructor string hints: {len(ctor_hint):,} vtables; named with a hint {len(named_h):,}, "
              f"hint shares a word with the name {agree:,}")
        top = Counter(ctor_hint.values()).most_common(10)
        print("  most common constructor hints: " + ", ".join(f"{s}x{c}" for s, c in top))
    pat = re.compile(args.grep) if args.grep else None
    sel = [r for r in labeled if pat is None or any(pat.search(s) for _, _, s in r[2])]
    if pat is not None:
        ic = Counter(k for _, _, lab in sel for k, _, s in lab if pat.search(s))
        nc = Counter(n for _, n, _ in sel)
        print(f"/{args.grep}/: {len(sel):,} vtables; accessor index " + ", ".join(f"{k}x{c}" for k, c in ic.most_common())
              + "; vtable slots " + ", ".join(f"{k}x{c}" for k, c in nc.most_common(5)))
    print(f"{'vtable':>10s} {'slots':>5s}  accessors (index:leaf:string)")
    for v, n, lab in sel[: args.limit]:
        print(f"{hx(v)} {n:5d}  " + "  ".join(f"{k}:{hx(q)}:{s[:40]}" for k, q, s in lab))
    out = ensure_out(args)
    path = os.path.join(out, "vtables_split.csv")
    write_csv(path, ["vtable_rva", "slots", "merged", "family_rva", "family_size",
                     "accessor_index", "accessor_rva", "label", "family_labels", "hint", "hint_methods", "ctor_hint"],
              ((hx(v), n, merged(v), hx(vts[min(groups[fam_of[vi]])][0]), len(groups[fam_of[vi]]),
                " ".join(str(k) for k, _, _ in lab), " ".join(hx(q) for _, q, _ in lab),
                " ".join(s for _, _, s in lab), " ".join(sorted(set(fam_names.get(fam_of[vi], []))))[:200],
                hint_of[vi][0] if vi in hint_of else "", hint_of[vi][1] if vi in hint_of else "",
                ctor_hint.get(vi, ""))
               for vi, (v, n, lab) in enumerate(rows)))
    print(f"Wrote {path}")
    return 0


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


def xref_abs(img: AddrImage, wanted: Dict[int, str], split: int = 0) -> List[Tuple[int, int, int, List[Optional[int]]]]:
    """
    Absolute-pointer xrefs: DIR64 slots that hold a wanted target. Each slot is
    mapped to the start of its contiguous pointer table, and the table start is
    looked up in the RIP-relative index to find the functions that use it.
    Returns [(target, slot, table_start, [func_begin|None, ...])].
    """
    slots, targets = img.reloc_index()
    hits, rtargets = img.riprel_index()
    found = [(tg, s) for s, tg in zip(slots, targets) if tg in wanted]
    tables = {s: img.pointer_run_start(s, split) for _, s in found}
    want_tbl = set(tables.values())
    tbl_refs: Dict[int, List[Optional[int]]] = defaultdict(list)
    for h, tg in zip(hits, rtargets):
        if tg in want_tbl:
            fn = img.containing_function(h)
            tbl_refs[tg].append(fn[0] if fn else None)
    return sorted((tg, s, tables[s], tbl_refs.get(tables[s], [])) for tg, s in found)


def parse_func_arg(img: AddrImage, s: str, args: Optional[argparse.Namespace] = None) -> Tuple[int, int]:
    """
    Resolve an RVA/VA to its .pdata function, else to its leaf range (`leaves`).
    A leaf RVA turns on args.with_leaves, since a leaf has no E8 caller otherwise.
    """
    rva = parse_rva(s, img.base)
    if rva is None:
        raise SystemExit(f"error: expected hex RVA/VA, got {s!r}")
    fn = img.resolve_function(rva)
    if fn is None:
        lf = img.containing_leaf(rva)
        if lf is None:
            raise SystemExit(f"error: {hx(rva)} is not inside any .pdata function or E8-called leaf (see `leaves --at`)")
        print(f"note: {hx(rva)} is in leaf {hx(lf[0])}-{hx(lf[1])} (no .pdata; "
              f"end = min(next leaf, gap end), Hypothesis)")
        if args is not None and not getattr(args, "with_leaves", False):
            args.with_leaves = True
            print("note: --with-leaves enabled for a leaf function")
        return lf
    if fn[0] != rva:
        print(f"note: {hx(rva)} is inside function {hx(fn[0])}-{hx(fn[1])}")
    return fn


def _leaf_note(img: AddrImage, args: argparse.Namespace) -> None:
    if args.with_leaves:
        base_n = len(img.call_index(False)[0])
        n = len(img.call_index(True)[0])
        print(f"[--with-leaves: {n:,} E8 sites ({n - base_n:,} to leaf starts); "
              f"leaf ends are Hypothesis]")


def cmd_callers(args: argparse.Namespace) -> int:
    img = load(args)
    fb, fe = parse_func_arg(img, args.function, args)
    wl = args.with_leaves
    _leaf_note(img, args)
    sites, callees = img.call_index(wl)
    rows = []
    for s, c in zip(sites, callees):
        if c == fb:
            fn = img.owner(s, wl)
            rows.append((s, fn))
    # E9 jmp rel32 onto the function start (tail calls / thunks).
    sec = img.section(".text")
    t = img.data[sec.raw_ptr : sec.raw_ptr + min(sec.raw_size, sec.vsize)]
    jmps = []
    p = t.find(b"\xE9")
    while 0 <= p <= len(t) - 5:
        if sec.vaddr + p + 5 + struct.unpack_from("<i", t, p + 1)[0] == fb:
            jmps.append((sec.vaddr + p, img.owner(sec.vaddr + p, wl)))
        p = t.find(b"\xE9", p + 1)
    # Absolute pointers to the function (vtables / callback tables).
    slots, ptargets = img.reloc_index()
    ptr_slots = [s for s, t in zip(slots, ptargets) if t == fb]
    # RIP-relative address-taken references (lea of the function).
    hits, rtargets = img.riprel_index()
    lea = [h for h, t in zip(hits, rtargets) if t == fb]
    caller_fns = {r[1][0] for r in rows if r[1]}
    print(f"Function {hx(fb)}-{hx(fe)} ({fe - fb} bytes)")
    print(f"  direct E8 call sites : {len(rows):,} from {len(caller_fns):,} functions")
    print(f"  E9 jump sites        : {len(jmps):,} (tail calls; Hypothesis per site)")
    print(f"  RIP-relative refs    : {len(lea):,} (address taken)")
    print(f"  absolute pointers    : {len(ptr_slots):,} (.reloc DIR64 slots, e.g. vtables)")
    print(f"{'call_site':>10s}  {'caller_begin':>12s}  {'caller_end':>10s}")
    for s, fn in sorted(rows)[: args.limit]:
        print(f"{hx(s)}  {hx(fn[0]) if fn else '-':>12s}  {hx(fn[1]) if fn else '-':>10s}")
    if len(rows) > args.limit:
        print(f"... {len(rows) - args.limit:,} more (raise --limit)")
    for s, fn in jmps[: args.limit]:
        print(f"{hx(s)}  {hx(fn[0]) if fn else '-':>12s}  {hx(fn[1]) if fn else '-':>10s}  jmp")
    for s in ptr_slots[: args.limit]:
        tbl = img.pointer_run_start(s)
        print(f"  ptr slot {hx(s)}  in table {hx(tbl)} index {(s - tbl) // 8}  ({img.section_of(s)})")
    out = ensure_out(args)
    path = os.path.join(out, f"callers_{fb:08X}.csv")
    write_csv(path, ["kind", "site_rva", "func_begin_rva", "func_end_rva"],
              [("call", hx(s), hx(fn[0]) if fn else "", hx(fn[1]) if fn else "") for s, fn in sorted(rows)]
              + [("jmp", hx(s), hx(fn[0]) if fn else "", hx(fn[1]) if fn else "") for s, fn in jmps]
              + [("rip", hx(h), *((hx(f[0]), hx(f[1])) if (f := img.owner(h, wl)) else ("", ""))) for h in lea]
              + [("ptr", hx(s), "", "") for s in ptr_slots])
    print(f"Wrote {path}")
    return 0


def cmd_callees(args: argparse.Namespace) -> int:
    img = load(args)
    fb, fe = parse_func_arg(img, args.function, args)
    _leaf_note(img, args)
    sites, callees = img.call_index(args.with_leaves)
    leaf_set = set(img.leaf_ranges()[0]) if args.with_leaves else set()
    lo = bisect.bisect_left(sites, fb)
    hi = bisect.bisect_left(sites, fe)
    rows = [(sites[i], callees[i]) for i in range(lo, hi)]
    distinct = Counter(c for _, c in rows)
    n_leaf = sum(1 for _, c in rows if c in leaf_set)
    print(f"Function {hx(fb)}-{hx(fe)}: {len(rows):,} direct calls to {len(distinct):,} distinct functions"
          + (f" ({n_leaf:,} calls to leaves)" if args.with_leaves else ""))
    print(f"{'call_site':>10s}  {'callee':>10s}")
    for s, c in rows[: args.limit]:
        print(f"{hx(s)}  {hx(c)}" + ("  leaf" if c in leaf_set else ""))
    if len(rows) > args.limit:
        print(f"... {len(rows) - args.limit:,} more (raise --limit)")
    return 0


def leaf_targets(img: AddrImage) -> Tuple[Counter, Counter]:
    """
    E8 rel32 targets inside .text that are NOT a .pdata begin, split by where
    they land: (gap_targets, inside_targets) as Counter(target_rva -> call count).
    'gap' = between .pdata ranges (no unwind entry: leaf functions, which the
    x64 ABI lets omit .pdata). 'inside' = mid-function, i.e. mostly noise.
    """
    return rel32_targets(img, 0xE8)


def rel32_targets(img: "AddrImage", opcode: int) -> Tuple[Counter, Counter]:
    """(gap, inside) Counters of rel32 targets for a one-byte opcode (E8 call / E9 jmp); see leaf_targets."""
    cache: Dict[int, Tuple[Counter, Counter]] = img.__dict__.setdefault("_rel32_targets", {})
    if opcode in cache:
        return cache[opcode]
    b, e, _ = img.functions()
    fb = set(b)
    sec = img.section(".text")
    t = img.data[sec.raw_ptr : sec.raw_ptr + min(sec.raw_size, sec.vsize)]
    va, end = sec.vaddr, sec.vaddr + len(t)
    unpack = struct.unpack_from
    gap, inside = Counter(), Counter()
    needle = bytes([opcode])
    p = t.find(needle)
    while 0 <= p <= len(t) - 5:
        tgt = va + p + 5 + unpack("<i", t, p + 1)[0]
        if va <= tgt < end and tgt not in fb:
            i = bisect.bisect_right(b, tgt) - 1
            (inside if i >= 0 and tgt < e[i] else gap)[tgt] += 1
        p = t.find(needle, p + 1)
    cache[opcode] = (gap, inside)
    return gap, inside


LEAF_SOURCES = ("e8", "e9", "ptr", "rip")


def gap_targets(img: "AddrImage", source: str) -> Counter:
    """
    Counter(target_rva -> references) of `source` targets that land in a .pdata
    gap of .text (any alignment): e8 = call rel32, e9 = jmp rel32 (tail calls),
    ptr = .reloc DIR64 slots, rip = RIP-relative operands (lea of a code address).
    """
    cache: Dict[str, Counter] = img.__dict__.setdefault("_gap_targets", {})
    if source in cache:
        return cache[source]
    if source == "e8":
        out = rel32_targets(img, 0xE8)[0]
    elif source == "e9":
        out = rel32_targets(img, 0xE9)[0]
    else:
        b, e, _ = img.functions()
        sec = img.section(".text")
        lo, hi = sec.vaddr, sec.vaddr + min(sec.raw_size, sec.vsize)
        src = img.reloc_index()[1] if source == "ptr" else img.riprel_index()[1]
        out = Counter()
        for x in src:
            if lo <= x < hi:
                i = bisect.bisect_right(b, x) - 1
                if not (i >= 0 and x < e[i]):
                    out[x] += 1
    cache[source] = out
    return out


def parse_leaf_sources(s: str) -> Tuple[str, ...]:
    parts = LEAF_SOURCES if s == "all" else tuple(p.strip() for p in s.split(",") if p.strip())
    bad = [p for p in parts if p not in LEAF_SOURCES]
    if bad or not parts:
        raise argparse.ArgumentTypeError(f"leaf sources must be 'all' or a comma list of {','.join(LEAF_SOURCES)}")
    return tuple(p for p in LEAF_SOURCES if p in parts)


def cmd_leaves(args: argparse.Namespace) -> int:
    img = load(args)
    b, e, _ = img.functions()
    gap, inside = leaf_targets(img)
    sec = img.section(".text")
    tlen = min(sec.raw_size, sec.vsize)
    gap_bytes = sum(max(0, b[i + 1] - e[i]) for i in range(len(b) - 1))
    print(f".text {tlen:,} bytes; .pdata gaps {gap_bytes:,} bytes ({100 * gap_bytes / tlen:.1f}%)")
    print(f"E8 targets in .text, not a .pdata begin: {len(gap) + len(inside):,}")
    print(f"{'where':8s} {'min_calls':>9s} {'targets':>8s} {'16-aligned':>10s} {'share':>6s}")
    for name, d in (("gap", gap), ("inside", inside)):
        for m in (1, 2, 5):
            s = [k for k, v in d.items() if v >= m]
            a = sum(1 for k in s if k % 16 == 0)
            print(f"{name:8s} {m:>9d} {len(s):>8,} {a:>10,} {100 * a / max(1, len(s)):>5.1f}%")
    # Control: uniform random .text positions (seeded) - expected 1/16 aligned, gap share = gap byte share.
    rng = random.Random(0)
    n = 100_000
    pos = [sec.vaddr + rng.randrange(tlen) for _ in range(n)]
    in_gap = sum(1 for x in pos if not ((i := bisect.bisect_right(b, x) - 1) >= 0 and x < e[i]))
    print(f"control: {n:,} uniform .text positions -> {100 * in_gap / n:.1f}% in gaps, "
          f"{100 * sum(1 for x in pos if x % 16 == 0) / n:.1f}% 16-aligned")
    unal = sum(1 for k in gap if k % 16)
    print(f"noise bound (gap): {unal:,} unaligned targets -> est. uniform noise <= "
          f"{unal * 16 / 15:,.0f} ({100 * unal * 16 / 15 / max(1, len(gap)):.1f}%)")
    # Per-source gap targets (leaves reached by jmp / pointer / lea, not only by call).
    aligned = {s: {k for k in gap_targets(img, s) if k % 16 == 0} for s in LEAF_SOURCES}
    e8_al = aligned["e8"]
    print("Leaf sources (targets in .pdata gaps; noise bound = unaligned * 16/15):")
    print(f"  {'source':6s} {'targets':>8s} {'16-aligned':>10s} {'share':>6s} {'noise<=':>8s} "
          f"{'not_e8':>7s} {'only_src':>8s} {'refs_to_aligned':>15s}")
    for s in LEAF_SOURCES:
        d = gap_targets(img, s)
        al = aligned[s]
        others = set().union(*(aligned[o] for o in LEAF_SOURCES if o != s))
        nb = (len(d) - len(al)) * 16 / 15
        print(f"  {s:6s} {len(d):>8,} {len(al):>10,} {100 * len(al) / max(1, len(d)):>5.1f}% {nb:>8,.0f} "
              f"{len(al - e8_al):>7,} {len(al - others):>8,} {sum(d[k] for k in al):>15,}")
    union = set().union(*aligned.values())
    print(f"  union of 16-aligned targets: {len(union):,} ({len(union - e8_al):,} not E8-called)")
    # E9 jmp rel32 onto .pdata begins (tail calls) vs control (target+5).
    t9 = img.data[sec.raw_ptr : sec.raw_ptr + tlen]
    fbs = set(b)
    on9 = ctl9 = n9 = tail9 = 0
    p = t9.find(b"\xE9")
    while 0 <= p <= tlen - 5:
        n9 += 1
        x = sec.vaddr + p + 5 + struct.unpack_from("<i", t9, p + 1)[0]
        if x in fbs:
            on9 += 1
            # Tail call shape: the 5-byte jmp is the last thing in its .pdata range.
            fn9 = img.containing_function(sec.vaddr + p)
            tail9 += fn9 is not None and fn9[1] == sec.vaddr + p + 5
        ctl9 += (x + 5) in fbs
        p = t9.find(b"\xE9", p + 1)
    g9, i9 = rel32_targets(img, 0xE9)
    print(f"E9 bytes {n9:,}: {on9:,} land on a .pdata begin (control target+5: {ctl9:,}), "
          f"{tail9:,} of those end exactly at their function's end; "
          f"non-begin targets in gaps {len(g9):,}, inside functions {len(i9):,}")
    # Where pointer-reached leaves are stored: vtable-like runs or not.
    sl, st = img.reloc_index()
    fbs_ptr = [(s_, t_) for s_, t_ in zip(sl, st) if t_ in aligned["ptr"]]
    run_of = {s_: img.pointer_run_start(s_) for s_, _ in fbs_ptr}
    runs = set(run_of.values())
    slot_set = set(sl)
    tgt_of = dict(zip(sl, st))
    run_has_fn = {}
    for r0 in runs:
        cur, hit = r0, False
        while cur in slot_set:
            if tgt_of[cur] in fbs:
                hit = True
                break
            cur += 8
        run_has_fn[r0] = hit
    rip_t = set(img.riprel_index()[1])
    _, _, anon = count_anonymous_vtables(img, set())
    vt_starts = sorted(r for r, _ in anon)
    vt_len = dict(anon)

    def in_vt(x: int) -> bool:
        k = bisect.bisect_right(vt_starts, x) - 1
        return k >= 0 and x < vt_starts[k] + 8 * vt_len[vt_starts[k]]
    n_fn = sum(1 for s_, _ in fbs_ptr if run_has_fn[run_of[s_]])
    n_rr = sum(1 for s_, _ in fbs_ptr if run_of[s_] in rip_t)
    n_vt = sum(1 for s_, _ in fbs_ptr if in_vt(s_))
    n_rd = sum(1 for s_, _ in fbs_ptr if img.section_of(s_) == ".rdata")
    print(f"Pointer-reached leaf slots: {len(fbs_ptr):,} in {len(runs):,} runs; .rdata {n_rd:,}; "
          f"run also points at a .pdata begin {n_fn:,}; run start RIP-referenced {n_rr:,}; "
          f"inside a RIP-referenced vtable candidate (rtti) {n_vt:,}")
    print(f"Active --leaf-sources: {','.join(img.leaf_sources)}")
    ls, le, _ = img.leaf_ranges()
    leaves = list(ls)
    # Leaf ranges: end = min(next leaf start, gap end) (Hypothesis: an upper bound).
    sizes = sorted(y - x for x, y in zip(ls, le))
    cut = sum(1 for j in range(len(ls)) if j + 1 < len(ls) and le[j] == ls[j + 1])
    print(f"leaf ranges: {len(ls):,}; size median {sizes[len(sizes) // 2] if sizes else 0} bytes, "
          f"max {sizes[-1] if sizes else 0}; {cut:,} end at the next leaf, {len(ls) - cut:,} at the gap end")
    n_base = len(img.call_index(False)[0])
    n_wl = len(img.call_index(True)[0])
    print(f"E8 sites: {n_base:,} to .pdata begins; --with-leaves adds {n_wl - n_base:,} "
          f"(sum of leaf call counts {sum(gap[k] for k in leaves):,}) -> {n_wl:,}")
    leaf_set = set(leaves)
    ws, wc = img.call_index(True)
    lsites = [s for s, c in zip(ws, wc) if c in leaf_set]
    in_pd = sum(1 for s in lsites if img.containing_function(s))
    in_lf = sum(1 for s in lsites if not img.containing_function(s) and img.containing_leaf(s))
    # Control: E8 rel32 + 5 landing on a leaf start (cf. §2.6 control for .pdata begins).
    t = img.data[sec.raw_ptr : sec.raw_ptr + tlen]
    ctl = 0
    p = t.find(b"\xE8")
    while 0 <= p <= tlen - 5:
        if sec.vaddr + p + 10 + struct.unpack_from("<i", t, p + 1)[0] in leaf_set:
            ctl += 1
        p = t.find(b"\xE8", p + 1)
    print(f"  leaf call sites: {in_pd:,} inside a .pdata function, {in_lf:,} inside a leaf range, "
          f"{len(lsites) - in_pd - in_lf:,} elsewhere; control (target+5 on a leaf start): {ctl:,}")
    # Pointer-reached code in gaps (not merged into leaf ranges; follow-up evidence only).
    sec_lo, sec_hi = sec.vaddr, sec.vaddr + tlen

    def in_gap(x: int) -> bool:
        i = bisect.bisect_right(b, x) - 1
        return sec_lo <= x < sec_hi and not (i >= 0 and x < e[i])
    g_abs = {x for x in img.reloc_index()[1] if in_gap(x)}
    a16 = {x for x in g_abs if x % 16 == 0}
    print(f"DIR64 targets in .pdata gaps: {len(g_abs):,} distinct ({len(a16):,} 16-aligned, "
          f"{len(a16 - leaf_set):,} of those not a leaf start of the active sources)")
    extra = sorted(a16 - leaf_set)
    over = sum(1 for x, y in zip(ls, le)
               if (k := bisect.bisect_right(extra, x)) < len(extra) and extra[k] < y)
    print(f"  leaf ranges with such a pointer target inside (end overestimated): {over:,} of {len(ls):,}")
    for q in args.at or []:
        r = parse_rva(q, img.base)
        if r is None:
            print(f"--at {q}: bad RVA")
            continue
        fn = img.containing_function(r)
        j = bisect.bisect_right(leaves, r) - 1
        nb = leaves[j] if j >= 0 else None
        # Leaf must sit in the same .pdata gap as r (no .pdata begin between them).
        same = nb is not None and fn is None and bisect.bisect_right(b, nb) == bisect.bisect_right(b, r)
        lf = img.containing_leaf(r) if fn is None else None
        gi = bisect.bisect_right(b, r) - 1
        gap_s = f"{hx(e[gi])}-{hx(b[gi + 1])}" if fn is None and 0 <= gi < len(b) - 1 else "-"
        nxt = bisect.bisect_right(leaves, r)
        after = leaves[nxt] if nxt < len(leaves) and gi + 1 < len(b) and leaves[nxt] < b[gi + 1] else None
        print(f"--at {hx(r)}: pdata={'%s-%s' % (hx(fn[0]), hx(fn[1])) if fn else '-'}  "
              f"nearest_leaf_at_or_below={hx(nb) + (' (+0x%X, %d calls)' % (r - nb, gap[nb])) if same else '-'}  "
              f"leaf_range={'%s-%s' % (hx(lf[0]), hx(lf[1])) if lf else '-'}  gap={gap_s}  "
              f"next_leaf_in_gap={hx(after) if after is not None and fn is None else '-'}")
        if fn is None and 0 <= gi < len(b) - 1:
            g0, g1 = e[gi], b[gi + 1]
            rip_t = sorted({x for x in img.riprel_index()[1] if g0 <= x < g1})
            abs_t = sorted({x for x in img.reloc_index()[1] if g0 <= x < g1})
            e8_t = sorted(k for k in gap if g0 <= k < g1)
            print(f"    targets in gap {hx(g0)}-{hx(g1)}: RIP {len(rip_t)} {' '.join(hx(x) for x in rip_t[:4])}  "
                  f"DIR64 {len(abs_t)} {' '.join(hx(x) for x in abs_t[:4])}  "
                  f"E8(any alignment) {len(e8_t)} {' '.join(hx(x) for x in e8_t[:4])}")
            if abs_t:
                sl, tg = img.reloc_index()
                held = sorted((t_, s_) for s_, t_ in zip(sl, tg) if t_ in set(abs_t))
                print("    DIR64 slots: " + "  ".join(
                    f"{hx(t_)}<-{hx(s_)} (run {hx(img.pointer_run_start(s_))} idx {(s_ - img.pointer_run_start(s_)) // 8})"
                    for t_, s_ in held[:6]))
    out = ensure_out(args)
    name = "leaves.csv" if img.leaf_sources == ("e8",) else f"leaves_{'_'.join(img.leaf_sources)}.csv"
    path = os.path.join(out, name)
    g9, gp, gr = gap_targets(img, "e9"), gap_targets(img, "ptr"), gap_targets(img, "rip")
    nrow = write_csv(path, ["leaf_rva", "leaf_end_rva", "e8_calls", "e9_jumps", "ptr_slots", "rip_refs",
                            "gap_begin_rva", "gap_end_rva"],
                     ((hx(k), hx(le[j]), gap[k], g9[k], gp[k], gr[k],
                       hx(e[i]) if (i := bisect.bisect_right(b, k) - 1) >= 0 else "",
                       hx(b[i + 1]) if i + 1 < len(b) else "") for j, k in enumerate(leaves)))
    print(f"Wrote {path} ({nrow:,} 16-aligned gap targets, sources {','.join(img.leaf_sources)})")
    return 0


def cmd_refs(args: argparse.Namespace) -> int:
    """Everything one function references: strings, globals, functions, direct calls."""
    img = load(args)
    fb, fe = parse_func_arg(img, args.function, args)
    _leaf_note(img, args)
    hits, targets = img.riprel_index()
    lo = bisect.bisect_left(hits, fb)
    hi = bisect.bisect_left(hits, fe)
    str_at = {r: (e, t) for r, e, t in img.strings()}
    fbegins = set(img.functions()[0])
    lbegins = set(img.leaf_ranges()[0]) if args.with_leaves else set()
    rows = []
    for i in range(lo, hi):
        tg = targets[i]
        sec = img.section_of(tg)
        cs = img.cstr_at(tg)
        if tg in str_at:
            kind, label = "string", str_at[tg][1][:80]
        elif cs is not None:
            kind, label = "string+", cs[:80]  # inside a run (tail-merged) or < 4 chars
        elif tg in fbegins:
            kind, label = "func-addr", ""
        elif tg in lbegins:
            kind, label = "leaf-addr", ""
        else:
            kind, label = sec, ""
        rows.append((hits[i], tg, kind, label))
    sites, callees = img.call_index(args.with_leaves)
    clo = bisect.bisect_left(sites, fb)
    chi = bisect.bisect_left(sites, fe)
    kinds = Counter(r[2] for r in rows)
    print(f"Function {hx(fb)}-{hx(fe)} ({fe - fb} bytes): {len(rows):,} RIP-relative refs, {chi - clo:,} direct calls")
    for k, c in kinds.most_common():
        print(f"  {k:12s}: {c:,}")
    print(f"{'hit_rva':>10s}  {'target':>10s}  {'kind':10s}  label")
    for h, tg, k, label in rows[: args.limit]:
        print(f"{hx(h)}  {hx(tg)}  {k:10s}  {label!r}" if label else f"{hx(h)}  {hx(tg)}  {k:10s}")
    for i in range(clo, min(chi, clo + args.limit)):
        print(f"{hx(sites[i])}  {hx(callees[i])}  " + ("call-leaf" if callees[i] in lbegins else "call"))
    return 0


def cmd_strtables(args: argparse.Namespace) -> int:
    """
    String pointer tables: contiguous runs of .reloc DIR64 slots, at least one
    of which points at a C-string, grouped by table start (enum-name tables,
    extension lists, shader-name lists, ...). Lists who references each table.
    """
    img = load(args)
    slots, ptargets = img.reloc_index()
    hits, rtargets = img.riprel_index()
    tables: Dict[int, List[Tuple[int, str]]] = defaultdict(list)
    for s, x in zip(slots, ptargets):
        cs = img.cstr_at(x, args.min_len)
        if cs is not None:
            tables[img.pointer_run_start(s, args.split)].append((s, cs))
    refs: Dict[int, set] = defaultdict(set)
    rip_set = set(rtargets)
    for h, x in zip(hits, rtargets):
        if x in tables:
            fn = img.containing_function(h)
            refs[x].add(fn[0] if fn else 0)
    # Mid-table bases: a RIP reference to a string slot other than the run start.
    mid = sum(1 for tb, lst in tables.items() if tb not in refs and any(s in rip_set for s, _ in lst))
    # Tables with no RIP-referenced start: is the start the target of another DIR64
    # pointer, or does a RIP reference land on any slot of the contiguous run?
    slot_set = set(slots)
    ptr_set = set(ptargets)
    unowned = [tb for tb in tables if tb not in refs]
    via_ptr = sum(1 for tb in unowned if tb in ptr_set)
    in_run = 0
    for tb in unowned:
        cur = tb
        while cur in slot_set:
            if cur in rip_set:
                in_run += 1
                break
            cur += 8
    split_msg = ""
    if args.split:
        # Compare with the unsplit run start of the same table: which view finds an owner?
        merged = {tb: img.pointer_run_start(lst[0][0]) for tb, lst in tables.items()}
        by_split = {tb for tb in tables if tb in refs}
        by_merged = {tb for tb, m in merged.items() if m in rip_set}
        changed = sum(1 for tb, m in merged.items() if m != tb)
        split_msg = (f"Split vs contiguous run start: {changed:,} of {len(tables):,} tables start later after splitting; "
                     f"owner via split start {len(by_split):,}, via contiguous start {len(by_merged):,}, "
                     f"either {len(by_split | by_merged):,} (split-only {len(by_split - by_merged):,}, "
                     f"contiguous-only {len(by_merged - by_split):,})")
    pat = re.compile(args.grep) if args.grep else None
    sel = [(tb, lst) for tb, lst in tables.items()
           if len(lst) >= args.min_entries and (pat is None or any(pat.search(c) for _, c in lst))]
    sel.sort(key=lambda kv: (-len(kv[1]), kv[0]))
    n_str = sum(len(lst) for lst in tables.values())
    print(f"Runs: {'split where slot kind changes, same-kind sub-run >= %d slots' % args.split if args.split else 'contiguous DIR64 slots'}")
    print(f"String pointer tables: {len(tables):,} ({n_str:,} string slots); "
          f"table start RIP-referenced: {len(refs):,} ({100 * len(refs) / max(1, len(tables)):.1f}%); "
          f"else a string slot RIP-referenced: {mid:,}")
    print(f"Tables without a RIP-referenced start: {len(unowned):,}; start is a DIR64 target: {via_ptr:,}; "
          f"RIP ref on a later slot of the run: {in_run:,}")
    if args.periods:
        # Record arrays: the contiguous run's kind sequence repeats with period p >= 2 and holds a string per period.
        per_c: Dict[str, Counter] = {"owned": Counter(), "unowned": Counter()}
        rec_runs: Dict[Tuple[int, int], Tuple[int, str]] = {}
        for tb, lst in tables.items():
            rs, re_ = run_bounds(img, lst[0][0])
            if (rs, re_) not in rec_runs:
                ks = run_kinds(img, rs, re_)
                p = kind_period(ks)
                rec_runs[(rs, re_)] = (p, "".join(k[0] for k in ks[:p]) if p else "")
            p, shape = rec_runs[(rs, re_)]
            nslots = (re_ - rs) // 8
            key = ("single" if nslots == 1 else
                   "p=1" if p == 1 else
                   f"record p={p}" if p >= 2 and "s" in shape else "no period")
            per_c["owned" if tb in refs else "unowned"][key] += 1
        for k in ("owned", "unowned"):
            print(f"  run shape ({k}): " + ", ".join(f"{a} {c:,}" for a, c in per_c[k].most_common()))
        # Struct arrays with non-pointer fields: lone string slots (1-slot runs) at a constant stride.
        lone = sorted(lst[0][0] for tb, lst in tables.items()
                      if run_bounds(img, lst[0][0]) == (lst[0][0], lst[0][0] + 8))
        chains: List[List[int]] = []
        i = 0
        while i < len(lone) - 2:
            d = lone[i + 1] - lone[i]
            j = i + 1
            if 8 < d <= args.max_stride:
                while j + 1 < len(lone) and lone[j + 1] - lone[j] == d:
                    j += 1
            if j - i + 1 >= 3 and 8 < d <= args.max_stride:
                chains.append(lone[i:j + 1])
                i = j + 1
            else:
                i += 1
        in_chain = sum(len(c) for c in chains)
        strides = Counter(c[1] - c[0] for c in chains)
        # Owner of a chain: a RIP reference anywhere in [head - stride, head] (struct base before the name field).
        owned_c = 0
        rip_sorted = sorted(rip_set)
        for c in chains:
            d = c[1] - c[0]
            k = bisect.bisect_left(rip_sorted, c[0] - d + 1)
            if k < len(rip_sorted) and rip_sorted[k] <= c[0]:
                owned_c += 1
        ptr_sorted = sorted(set(ptargets))
        via_ptr_c = 0
        for c in chains:
            d = c[1] - c[0]
            k = bisect.bisect_left(ptr_sorted, c[0] - d + 1)
            if k < len(ptr_sorted) and ptr_sorted[k] <= c[0]:
                via_ptr_c += 1
        print(f"  lone string slots: {len(lone):,}; in constant-stride chains (>= 3, stride 16..{args.max_stride}): "
              f"{in_chain:,} in {len(chains):,} chains; chain head (or the bytes before it) RIP-referenced: {owned_c:,}, "
              f"DIR64-referenced: {via_ptr_c:,}")
        tgt_of = dict(zip(slots, ptargets))
        longest = sorted(chains, key=len, reverse=True)[:3]
        for st_, _ in strides.most_common(2):
            for c in longest + [c for c in chains if c[1] - c[0] == st_ and c not in longest][:2]:
                if c[1] - c[0] != st_:
                    continue
                print(f"    stride 0x{st_:X} chain {hx(c[0])} x{len(c)} ({img.section_of(c[0])}): "
                      + ", ".join(str(img.cstr_at(tgt_of[s_], 1))[:24] for s_ in c[:5]))
        print("  chain strides: " + ", ".join(f"0x{s_:X} x{c}" for s_, c in strides.most_common(8))
              + "; longest " + ", ".join(f"{hx(c[0])}+0x{c[1] - c[0]:X}x{len(c)}" for c in sorted(chains, key=len, reverse=True)[:5]))
        shapes = Counter((p, sh) for (p, sh) in rec_runs.values() if p >= 2 and "s" in sh)
        print("  record shapes (period, kinds s=str f=func l=leaf c=code r=rdata .=data): "
              + ", ".join(f"{p}:{sh} x{c}" for (p, sh), c in shapes.most_common(8)))
    if split_msg:
        print(split_msg)
    print(f"Selected (>= {args.min_entries} strings{', /' + args.grep + '/' if args.grep else ''}): {len(sel):,}")
    print("table_rva = start of the contiguous DIR64 run (may include non-string slots before the strings)"
          + ("; with --split, of the same-kind sub-run when it is long enough;" if args.split else ";"))
    print("str_span  = first..last string slot index within that run")
    print(f"{'table_rva':>10s}  {'section':8s}  {'strs':>4s}  {'str_span':>9s}  {'ref_funcs':24s}  first entries")
    for tb, lst in sel[: args.limit]:
        fns = sorted(f for f in refs.get(tb, ()) if f)
        fs = ",".join(hx(f) for f in fns[:2]) + (f"+{len(fns) - 2}" if len(fns) > 2 else "")
        span = f"{(lst[0][0] - tb) // 8}..{(lst[-1][0] - tb) // 8}"
        print(f"{hx(tb)}  {img.section_of(tb):8s}  {len(lst):4d}  {span:>9s}  {fs or '-':24s}  "
              f"{', '.join(c[:24] for _, c in lst[:4])}")
    out = ensure_out(args)
    path = os.path.join(out, "strtables_split.csv" if args.split else "strtables.csv")
    write_csv(path, ["table_rva", "slot_rva", "index", "string", "table_ref_funcs"],
              ((hx(tb), hx(s), (s - tb) // 8, c, " ".join(hx(f) for f in sorted(refs.get(tb, ())) if f))
               for tb, lst in sel for s, c in lst))
    print(f"Wrote {path}")
    return 0


# Resource-extension registries found by `strtables --min-len 3` (doc §4.5 / §4.8).
EXT_REGISTRIES = (0x0618D9A0, 0x062FCD30)

# Store -> extension suffix (without platform prefix) and the repo doc covering that format.
# Every link here is NAME-BASED (evidence "name" => Hypothesis); `stores` checks that no
# address relationship exists (store name function referencing the extension string).
STORE_EXT_HYPOTHESES: Dict[str, Tuple[str, str]] = {
    "AnimSceneDictionaryStore": ("ascd", "motion_matching_and_facial.md"),
    "AnimSceneStore": ("as", "motion_matching_and_facial.md"),
    "AnimScriptDataStore": ("asd", ""),
    "AnimStore": ("ad", ""),
    "BvhDrawableStore": ("bdr", "geometry_and_bounds.md"),
    "BvhDwdStore": ("bdd", "geometry_and_bounds.md"),
    "BvhFragmentStore": ("bft", "geometry_and_bounds.md"),
    "ClipStore": ("cd", "anim_skeletons_clips.md"),
    "ComputeGraphConstantsStore": ("cgc", "motion_matching_and_facial.md"),
    "ComputeGraphStore": ("cg", "motion_matching_and_facial.md"),
    "ComputeSchemeStore": ("cs", ""),
    "CoverMetaDataStore": ("cov", ""),
    "DrawableStore": ("dr", "geometry_and_bounds.md"),
    "DwdStore": ("dd", "geometry_and_bounds.md"),
    "FragmentStore": ("ft", "fragments_yft.md"),
    "ExternalAllocationsStore": ("", ""),
    "FacialIdentityStore": ("fid", "motion_matching_and_facial.md"),
    "FacialTangentSpaceLutStore": ("tsl", ""),
    "FrameFilterStore": ("fd", "modding_vfs_architecture.md"),
    "HeightMapStore": ("hdat", "heightmesh_and_nav_aux.md"),
    "ImageMaskStore": ("msk", ""),
    "JointLimitDictStore": ("jd", "modding_vfs_architecture.md"),
    "KitMetaDataStore": ("kit", ""),
    "LegacyFaceEngineSetupStore": ("lfc", ""),
    "MapDataStore": ("map", "mlo_and_world_scenes.md"),
    "MapTypesStore": ("typ", "mlo_and_world_scenes.md"),
    "MotionMatcherStore": ("mmd", "motion_matching_and_facial.md"),
    "NetworkDefStore": ("nd", ""),
    "PoseMatcherStore": ("pmd", "motion_matching_and_facial.md"),
    "PtFxAssetStore": ("pt", "dialogue_and_ptfx_deep.md"),
    "RigStore": ("rd", "modding_vfs_architecture.md"),
    "ScaleformStore": ("gfx*", "ui_script_audio_meta.md"),
    "ScriptStore": ("sc", "scripts_rage9.md"),
    "SecMotionAssetMapStore": ("smam", ""),
    "SecMotionStore": ("sm", ""),
    "TextMetaDataStore": ("", ""),
    "TxdStore": ("td", "materials_and_skinning.md"),
    "fwDummyStore": ("", ""),
}


def registry_slots(img: AddrImage) -> Dict[str, List[Tuple[int, int, int]]]:
    """Extension string -> [(registry_rva, slot_rva, index)] for the known registries."""
    slots, ptargets = img.reloc_index()
    out: Dict[str, List[Tuple[int, int, int]]] = defaultdict(list)
    for s, x in zip(slots, ptargets):
        tb = img.pointer_run_start(s)
        if tb in EXT_REGISTRIES:
            cs = img.cstr_at(x, 3)
            if cs is not None:
                out[cs].append((tb, s, (s - tb) // 8))
    return out


StoreMapRow = Tuple[str, int, Optional[Tuple[int, int]], List[int], str, List[Tuple[int, int, int]], str, str]


def store_map(img: AddrImage) -> Tuple[List[StoreMapRow], Dict[str, List[Tuple[int, int, int]]]]:
    """Store rows (sorted by name, case-insensitive) and the extension registry map.

    Row: (store, name_rva, name_fn, callers, ext, registry_slots, evidence, doc). Store names
    come from `exe_inspect.store_name_rvas` (36 run starts + 7 tail-merged here).
    """
    hits, rtargets = img.riprel_index()
    sites, callees = img.call_index()
    names = {rva: name for rva, (name, _tail) in store_name_rvas(img).items()}
    name_fns: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
    for h, x in zip(hits, rtargets):
        if x in names:
            fn = img.containing_function(h)
            if fn and fn not in name_fns[names[x]]:
                name_fns[names[x]].append(fn)
    callers_of: Dict[int, set] = defaultdict(set)
    want = {f[0] for fl in name_fns.values() for f in fl}
    for s, c in zip(sites, callees):
        if c in want:
            fn = img.containing_function(s)
            if fn:
                callers_of[c].add(fn[0])
    reg = registry_slots(img)
    # Address-evidence check: does the name function or its caller reference the extension string?
    ext_str_rvas: Dict[str, set] = defaultdict(set)
    slot_map = dict(zip(*img.reloc_index()))
    for e, lst in reg.items():
        for _, s, _ in lst:
            ext_str_rvas[e].add(slot_map[s])
    rows: List[StoreMapRow] = []
    for rva, store in sorted(names.items(), key=lambda kv: kv[1].lower()):
        fns = name_fns.get(store, [])
        fn = fns[0] if fns else None
        cl = sorted(callers_of.get(fn[0], ())) if fn else []
        suf, doc = STORE_EXT_HYPOTHESES.get(store, ("", ""))
        neutral = suf.endswith("*")
        suf = suf.rstrip("*")
        ext = suf if neutral else (f"z{suf}" if suf else "")
        z_slot = reg.get(ext, [])
        evidence = "-"
        if ext:
            evidence = "name"
            check_fns = ([fn] if fn else []) + [img.containing_function(c) for c in cl]
            for f in check_fns:
                if not f:
                    continue
                lo = bisect.bisect_left(hits, f[0])
                hi = bisect.bisect_left(hits, f[1])
                if any(rtargets[i] in ext_str_rvas.get(ext, ()) for i in range(lo, hi)):
                    evidence = "addr"
        rows.append((store, rva, fn, cl, ext, z_slot, evidence, doc))
    return rows, reg


def store_summary_lines(rows: List[StoreMapRow]) -> List[str]:
    """The two `Stores:` / `Extension links:` summary lines printed by `cmd_stores`."""
    n_addr = sum(1 for r in rows if r[6] == "addr")
    n_name = sum(1 for r in rows if r[6] == "name")
    n_slot = sum(1 for r in rows if r[5])
    return [f"Stores: {len(rows)}  with name function: {sum(1 for r in rows if r[2])}  "
            f"with direct caller: {sum(1 for r in rows if r[3])}",
            f"Extension links: {n_name + n_addr} (addr {n_addr}, name/Hypothesis {n_name}); "
            f"extension present in a registry: {n_slot}"]


def cmd_stores(args: argparse.Namespace) -> int:
    """Store map: name string, name function, caller, registry slot of the (hypothesised) extension."""
    img = load(args)
    rows, reg = store_map(img)
    for ln in store_summary_lines(rows):
        print(ln)
    print(f"{'store':28s} {'name_str':>10s} {'name_fn':>10s} {'caller':>10s} {'ext':6s} {'reg_slot':>10s} {'idx':>4s} ev    doc")
    for store, rva, fn, cl, ext, zs, ev, doc in rows:
        slot = zs[0] if zs else None
        print(f"{store:28s} {hx(rva)} {hx(fn[0]) if fn else '-':>10s} "
              f"{(hx(cl[0]) + ('+' if len(cl) > 1 else '')) if cl else '-':>10s} {ext or '-':6s} "
              f"{hx(slot[1]) if slot else '-':>10s} {slot[2] if slot else '':>4} {ev:5s} {doc or '-'}")
    # Registry structure summary.
    # A string is platform-specific only if its z/i/# variants all exist in the same registry.
    print("\nRegistry blocks:")
    for tb in EXT_REGISTRIES:
        texts = {e for e, lst in reg.items() if any(t == tb for t, _, _ in lst)}
        entries = sorted((i, e) for e, lst in reg.items() for t, _, i in lst if t == tb)
        def plat(e: str) -> bool:
            return e[0] in "zi#" and all(p + e[1:] in texts for p in "zi#")
        per = Counter(e[0] if plat(e) else "neutral" for _, e in entries)
        z_idx = [i for i, e in entries if e[0] == "z" and plat(e)]
        stride = min(i for i, e in entries if e[0] == "i" and plat(e)) - min(z_idx)
        at = {i: e for i, e in entries}
        ok = sum(1 for i in z_idx if at.get(i + stride) == "i" + at[i][1:] and at.get(i + 2 * stride) == "#" + at[i][1:])
        print(f"  {hx(tb)}: {len(entries)} string slots ("
              + ", ".join(f"{k}={v}" for k, v in sorted(per.items()))
              + f"); block stride {stride} slots; z->i->#: {ok}/{len(z_idx)} at +stride/+2*stride")
    out = ensure_out(args)
    path = os.path.join(out, "stores.csv")
    write_csv(path, ["store", "name_string_rva", "name_func", "caller", "extension",
                     "registry_rva", "registry_slot_rva", "registry_index", "evidence", "doc"],
              ((st, hx(rva), hx(fn[0]) if fn else "", " ".join(hx(c) for c in cl), ext,
                hx(zs[0][0]) if zs else "", hx(zs[0][1]) if zs else "", zs[0][2] if zs else "", ev, doc)
               for st, rva, fn, cl, ext, zs, ev, doc in rows))
    print(f"Wrote {path}")
    return 0


def cmd_vslots(args: argparse.Namespace) -> int:
    """
    Virtual-slot map for the functions that reference matching strings: each
    owner (.pdata function or leaf) -> DIR64 slots holding its start -> index
    inside the enclosing RIP-referenced vtable candidate (`rtti`, COL or not).
    Candidates can be several vtables back to back, so the tool also reports
    the most common stride between indices in one candidate.
    """
    img = load(args)
    args.with_leaves = True
    rx = re.compile(args.regex)
    hits, rtargets = img.riprel_index()
    wanted = {r: t for r, e, t in img.strings() if rx.search(t)}
    owners: Dict[Tuple[int, int], set] = defaultdict(set)
    for h, x in zip(hits, rtargets):
        if x in wanted:
            fn = img.owner(h, True)
            if fn:
                owners[fn].add(wanted[x])
    # Merged candidates (default) or vtables split at RIP-referenced slots (--split-vtables).
    anon = split_vtables(img)[0] if args.split_vtables else count_anonymous_vtables(img, set())[2]
    vs = sorted(r for r, _ in anon)
    vl = dict(anon)
    by_target: Dict[int, List[int]] = defaultdict(list)
    starts = {f[0] for f in owners}
    for s, t in zip(*img.reloc_index()):
        if t in starts:
            by_target[t].append(s)
    rows = []
    for fn, names in sorted(owners.items()):
        kind = "pdata" if img.containing_function(fn[0]) else "leaf"
        for s in sorted(by_target.get(fn[0], [])) or [None]:
            vt, idx = None, None
            if s is not None:
                k = bisect.bisect_right(vs, s) - 1
                if k >= 0 and s < vs[k] + 8 * vl[vs[k]]:
                    vt, idx = vs[k], (s - vs[k]) // 8
            rows.append((fn, kind, sorted(names)[0], len(names), s, vt, idx))
    n_own = len(owners)
    n_leaf = sum(1 for f in owners if img.containing_function(f[0]) is None)
    in_vt = {r[0] for r in rows if r[5] is not None}
    idx_c = Counter(r[6] for r in rows if r[6] is not None)
    per_vt: Dict[int, List[int]] = defaultdict(list)
    for r in rows:
        if r[5] is not None:
            per_vt[r[5]].append(r[6])
    diffs = Counter(b_ - a_ for lst in per_vt.values() for a_, b_ in zip(sorted(lst), sorted(lst)[1:]) if b_ > a_)
    stride = diffs.most_common(1)[0][0] if diffs else 0
    print(f"Strings /{args.regex}/: {len(wanted):,}; owner functions: {n_own:,} ({n_leaf:,} leaves, "
          f"sources {','.join(img.leaf_sources)}); owners in a vtable candidate: {len(in_vt):,}")
    print(f"Vtable candidates: {len(per_vt):,}; slot index top: "
          + ", ".join(f"{i}x{c}" for i, c in idx_c.most_common(6))
          + f"; most common index stride {stride} ({diffs[stride] if stride else 0} pairs)")
    if stride:
        mod = Counter(i % stride for i in idx_c.elements())
        print(f"index mod {stride}: " + ", ".join(f"{k}x{v}" for k, v in mod.most_common()))
    leaf_rows = [r for r in rows if r[1] == "leaf"]
    lsz = Counter(r[0][1] - r[0][0] for r in leaf_rows)
    lvt = {r[0] for r in leaf_rows if r[5] is not None}
    one16 = {r[0] for r in leaf_rows if r[5] is not None and r[0][1] - r[0][0] == 16 and r[3] == 1}
    print(f"Leaf rows {len(leaf_rows):,} (owners {n_leaf:,}, in a vtable candidate {len(lvt):,}); range sizes top: "
          + ", ".join(f"{k}x{v}" for k, v in lsz.most_common(4))
          + f"; 16-byte, one string, in a vtable: {len(one16):,}")
    if args.leaf_only:
        rows = leaf_rows
    print(f"{'owner':>10s} {'end':>10s} {'kind':5s} {'slot':>10s} {'vtable':>10s} {'idx':>4s}  string")
    for fn, kind, name, nn, s, vt, idx in rows[: args.limit]:
        print(f"{hx(fn[0])} {hx(fn[1])} {kind:5s} {hx(s) if s else '-':>10s} {hx(vt) if vt else '-':>10s} "
              f"{idx if idx is not None else '-':>4}  {name[:48]}" + (f" (+{nn - 1})" if nn > 1 else ""))
    out = ensure_out(args)
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", args.regex)[:48] or "re"
    path = os.path.join(out, f"vslots_{safe}.csv")
    write_csv(path, ["owner_rva", "owner_end_rva", "kind", "string", "strings", "slot_rva", "vtable_rva", "index"],
              ((hx(fn[0]), hx(fn[1]), kind, name, nn, hx(s) if s else "", hx(vt) if vt else "",
                "" if idx is None else idx) for fn, kind, name, nn, s, vt, idx in rows))
    print(f"Wrote {path}")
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
        if not args.starts_only:
            # Referenced addresses that point *into* a run (linker tail-merging) or at
            # strings shorter than 4 chars: match on the C-string read at the target.
            hits0, tg0 = img.riprel_index()
            cand = set(tg0) | set(img.reloc_index()[1])
            for r in cand:
                if r in targets_wanted:
                    continue
                cs = img.cstr_at(r)
                if cs is None:
                    continue
                if rx is not None:
                    ok = rx.search(cs) is not None
                else:
                    ok = (cs == args.target) if args.exact else (args.target in cs)
                if ok:
                    targets_wanted[r] = cs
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
            fn = img.owner(h, args.with_leaves)
            rows.append((tg, h, fn))
    rows.sort()
    n_leaf = sum(1 for _, h, fn in rows if fn and img.containing_function(h) is None)
    print(f"Targets: {len(targets_wanted):,}   RIP-relative hits: {len(rows):,}   "
          f"distinct functions: {len({r[2] for r in rows if r[2]}):,}"
          + (f"   hits in a leaf: {n_leaf:,} (sources {','.join(img.leaf_sources)})" if args.with_leaves else ""))
    print(f"{'target_rva':>10s}  {'hit_rva':>10s}  {'func_begin':>10s}  {'func_end':>10s}  label")
    for tg, h, fn in rows[: args.limit]:
        fb, fe = (hx(fn[0]), hx(fn[1])) if fn else ("-", "-")
        print(f"{hx(tg)}  {hx(h)}  {fb:>10s}  {fe:>10s}  {targets_wanted[tg][:60]!r}")
    if len(rows) > args.limit:
        print(f"... {len(rows) - args.limit:,} more (raise --limit)")
    unref = [t for t in targets_wanted if t not in {r[0] for r in rows}]
    if unref:
        print(f"Targets with no RIP-relative hit: {len(unref):,} "
              f"({'see --abs below' if args.abs else 'try --abs for pointer tables'})")
    out = ensure_out(args)
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", args.target)[:48] or "target"
    if args.abs:
        abs_rows = xref_abs(img, targets_wanted, args.split)
        n_tbl = len({r[2] for r in abs_rows})
        print(f"\nAbsolute-pointer (.reloc DIR64) hits: {len(abs_rows):,} in {n_tbl:,} pointer tables")
        print(f"{'target_rva':>10s}  {'slot_rva':>10s}  {'table_rva':>10s}  {'idx':>5s}  table referenced from (func_begin)")
        for tg, slot, tbl, refs in abs_rows[: args.limit]:
            fns = sorted({f for f in refs if f is not None})
            shown = ", ".join(hx(f) for f in fns[:4]) + (f" +{len(fns) - 4}" if len(fns) > 4 else "")
            print(f"{hx(tg)}  {hx(slot)}  {hx(tbl)}  {(slot - tbl) // 8:5d}  {shown or '-'}  {targets_wanted[tg][:40]!r}")
        if len(abs_rows) > args.limit:
            print(f"... {len(abs_rows) - args.limit:,} more (raise --limit)")
        still = [t for t in unref if t not in {r[0] for r in abs_rows}]
        print(f"Targets with neither RIP nor absolute-pointer hit: {len(still):,}")
        path_a = os.path.join(out, f"xref_abs_{safe}.csv")
        write_csv(path_a, ["target_rva", "slot_rva", "table_rva", "index", "table_ref_funcs", "label"],
                  ((hx(tg), hx(s), hx(tb), (s - tb) // 8, " ".join(hx(f) for f in sorted({f for f in r if f})),
                    targets_wanted[tg]) for tg, s, tb, r in abs_rows))
        print(f"Wrote {path_a}")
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

    slots, ptargets = img.reloc_index()
    print(f"\n.reloc DIR64 slots (target inside image)  : {len(slots):,}")
    for name, c in Counter(img.section_of(x) for x in slots).most_common():
        print(f"  slot section {name:12s}                 : {c:,}")
    for name, c in Counter(img.section_of(x) for x in ptargets).most_common():
        print(f"  target section {name:12s}               : {c:,}")
    p_fn = sum(1 for x in ptargets if x in fb)
    p_str = sum(1 for x in ptargets if x in starts)
    print(f"  targets on .pdata function begin          : {p_fn:,}")
    print(f"  targets on .rdata string start            : {p_str:,}")
    rip_str = {x for x in targets if x in starts}
    abs_str = {x for x in ptargets if x in starts}
    rd = img.section(".rdata")
    rd_lo, rd_hi = rd.vaddr, rd.vaddr + rd.vsize
    rd_t = {x for x in set(targets) | set(ptargets) if rd_lo <= x < rd_hi}
    cs_t = {x for x in rd_t if img.cstr_at(x) is not None}
    print(f"Distinct .rdata targets (RIP+abs): {len(rd_t):,}; with C-string at target: {len(cs_t):,} "
          f"(on a run start: {len(cs_t & starts):,}, inside a run or <4 chars: {len(cs_t - starts):,})")
    print(f"Distinct string starts referenced: RIP {len(rip_str):,}, abs {len(abs_str):,}, "
          f"abs-only {len(abs_str - rip_str):,}, union {len(rip_str | abs_str):,}")

    sites, callees = img.call_index()
    t_e8 = t.count(b"\xE8")
    print(f"\nE8 bytes in .text                         : {t_e8:,}")
    print(f"E8 rel32 landing on a .pdata function begin: {len(sites):,}")
    # Control: E8 rel32 + 5 landing on a function begin (random-baseline).
    import struct as _st
    va = text.vaddr
    ctl = 0
    p = t.find(b"\xE8")
    while 0 <= p <= len(t) - 5:
        if va + p + 10 + _st.unpack_from("<i", t, p + 1)[0] in fb:
            ctl += 1
        p = t.find(b"\xE8", p + 1)
    print(f"  control (target+5)                        : {ctl:,}")
    print(f"  distinct callees                          : {len(set(callees)):,}")
    in_fn = sum(1 for x in sites if img.containing_function(x))
    print(f"  call sites inside a .pdata function       : {in_fn:,}")
    return 0


def build_global_call_maps(
    img: AddrImage,
    with_leaves: bool = True,
) -> Tuple[Dict[int, set], Dict[int, set], Dict[int, set], Dict[int, set], List[int], List[int]]:
    """
    Index per-function .data/.bss RIP-relative targets and direct E8 call edges.

    Returns (fn_data_refs, global_funcs, callers_of, callees_of, pdata_starts, leaf_starts),
    all keyed by function/leaf begin RVA. Addresses only; no instruction decoding.
    """
    hits, rtg = img.riprel_index()
    data_sec = img.section(".data")
    d_lo, d_hi = data_sec.vaddr, data_sec.vaddr + data_sec.vsize

    pb, _, _ = img.functions()
    pdata_starts = list(pb)
    leaf_starts = list(img.leaf_ranges()[0]) if with_leaves else []

    fn_data_refs: Dict[int, set] = defaultdict(set)
    global_funcs: Dict[int, set] = defaultdict(set)
    for h, t in zip(hits, rtg):
        if d_lo <= t < d_hi:
            fn = img.owner(h, with_leaves)
            if fn is not None:
                fn_data_refs[fn[0]].add(t)
                global_funcs[t].add(fn[0])

    sites, callees = img.call_index(with_leaves)
    callers_of: Dict[int, set] = defaultdict(set)
    callees_of: Dict[int, set] = defaultdict(set)
    for s, c in zip(sites, callees):
        fn = img.owner(s, with_leaves)
        if fn is not None:
            callers_of[c].add(fn[0])
            callees_of[fn[0]].add(c)

    return fn_data_refs, global_funcs, callers_of, callees_of, pdata_starts, leaf_starts


def _control_stats(samples: List[int], observed: int) -> Dict[str, object]:
    s = sorted(samples)
    n = len(s)
    ge = sum(1 for v in s if v >= observed)
    lt = sum(1 for v in s if v < observed)
    return {
        "mean": sum(s) / n if n else 0.0,
        "median": s[n // 2] if n else 0,
        "p95": s[int(0.95 * (n - 1))] if n else 0,
        "max": s[-1] if n else 0,
        "ge_obs": ge,
        "pct_ge_obs": 100.0 * ge / n if n else 0.0,
        "percentile": 100.0 * lt / n if n else 0.0,
    }


def collect_shared_globals(
    img: AddrImage,
    seed_fns: List[Tuple[int, int]],
    *,
    with_leaves: bool = True,
    one_hop: bool = True,
    min_seeds: int = 2,
    trials: int = 1000,
    rng_seed: int = 17,
) -> Dict[str, object]:
    """
    Collect .data/.bss RVAs referenced by a list of seed functions (directly and,
    optionally, across each seed's one-hop E8 caller/callee neighbourhood), list
    RVAs shared by >= min_seeds seeds, and run a random equal-size function-set
    control matching the seeds' (.pdata, leaf) composition.
    """
    fn_data_refs, global_funcs, callers_of, callees_of, pdata_starts, leaf_starts = build_global_call_maps(
        img, with_leaves=with_leaves
    )
    pdata_set = set(pdata_starts)

    seed_rows = []
    direct_owners: Dict[int, List[int]] = defaultdict(list)
    hop1_owners: Dict[int, List[int]] = defaultdict(list)
    hop1_via: Dict[int, Dict[int, set]] = defaultdict(lambda: defaultdict(set))

    for fb, fe in seed_fns:
        is_leaf = fb not in pdata_set
        drefs = set(fn_data_refs.get(fb, ()))
        for g in drefs:
            direct_owners[g].append(fb)

        c_in = set(callers_of.get(fb, ()))
        c_out = set(callees_of.get(fb, ()))
        hrefs: set = set()
        if one_hop:
            nbrs = {fb} | c_in | c_out
            for nf in nbrs:
                for g in fn_data_refs.get(nf, ()):
                    hrefs.add(g)
                    hop1_via[g][fb].add(nf)
            for g in hrefs:
                hop1_owners[g].append(fb)

        seed_rows.append({
            "begin": fb,
            "end": fe,
            "kind": "leaf" if is_leaf else "pdata",
            "direct_globals": sorted(drefs),
            "callers": sorted(c_in),
            "callees": sorted(c_out),
            "hop1_globals": sorted(hrefs),
        })

    direct_shared = [
        {
            "rva": g,
            "section": img.section_of(g),
            "seeds": ss,
            "img_funcs": len(global_funcs.get(g, ())),
        }
        for g, ss in direct_owners.items()
        if len(ss) >= min_seeds
    ]
    direct_shared.sort(key=lambda r: (-len(r["seeds"]), r["img_funcs"], r["rva"]))

    hop1_shared = [
        {
            "rva": g,
            "section": img.section_of(g),
            "seeds": ss,
            "via_funcs": sorted({nf for s in ss for nf in hop1_via[g][s]}),
            "via_by_seed": {s: sorted(hop1_via[g][s]) for s in ss},
            "img_funcs": len(global_funcs.get(g, ())),
        }
        for g, ss in hop1_owners.items()
        if len(ss) >= min_seeds
    ]
    hop1_shared.sort(key=lambda r: (-len(r["seeds"]), r["img_funcs"], r["rva"]))

    control = None
    if trials > 0 and seed_rows:
        n_pdata = sum(1 for r in seed_rows if r["kind"] == "pdata")
        n_leaf = sum(1 for r in seed_rows if r["kind"] == "leaf")
        if n_pdata <= len(pdata_starts) and n_leaf <= len(leaf_starts):
            rng = random.Random(rng_seed)
            d_counts: List[int] = []
            h_counts: List[int] = []
            h_max_seeds: List[int] = []
            for _ in range(trials):
                sample = (rng.sample(pdata_starts, n_pdata) if n_pdata else []) + (
                    rng.sample(leaf_starts, n_leaf) if n_leaf else []
                )
                dc: Counter = Counter()
                for f in sample:
                    for g in fn_data_refs.get(f, ()):
                        dc[g] += 1
                d_counts.append(sum(1 for v in dc.values() if v >= min_seeds))

                if one_hop:
                    hc: Counter = Counter()
                    for f in sample:
                        nbrs = {f} | callers_of.get(f, set()) | callees_of.get(f, set())
                        gs: set = set()
                        for nf in nbrs:
                            gs.update(fn_data_refs.get(nf, ()))
                        for g in gs:
                            hc[g] += 1
                    h_counts.append(sum(1 for v in hc.values() if v >= min_seeds))
                    h_max_seeds.append(max(hc.values()) if hc else 0)

            obs_d = len(direct_shared)
            obs_h = len(hop1_shared)
            obs_h_max = max((len(r["seeds"]) for r in hop1_shared), default=0)
            control = {
                "trials": trials,
                "seed": rng_seed,
                "n_pdata": n_pdata,
                "n_leaf": n_leaf,
                "direct": _control_stats(d_counts, obs_d),
                "hop1": _control_stats(h_counts, obs_h) if one_hop else None,
                "hop1_max_seeds": _control_stats(h_max_seeds, obs_h_max) if one_hop else None,
            }

    return {
        "with_leaves": with_leaves,
        "one_hop": one_hop,
        "min_seeds": min_seeds,
        "seeds": seed_rows,
        "direct_shared": direct_shared,
        "hop1_shared": hop1_shared,
        "hop1_union_count": len(hop1_owners),
        "direct_union_count": len(direct_owners),
        "control": control,
    }


def cmd_shared_globals(args: argparse.Namespace) -> int:
    """
    Collect .data/.bss RVAs referenced by seed functions (directly and via one-hop
    E8 callers/callees), list RVAs shared by >= --min-seeds seeds, and compare
    against a random equal-size function-set control. Prints only; addresses only.
    """
    img = load(args)
    seed_fns: List[Tuple[int, int]] = []
    seen: set = set()
    for s in args.functions:
        fn = parse_func_arg(img, s, args)
        if fn[0] in seen:
            print(f"note: duplicate seed {hx(fn[0])} skipped")
            continue
        seen.add(fn[0])
        seed_fns.append(fn)

    wl = args.with_leaves
    one_hop = not args.no_one_hop
    res = collect_shared_globals(
        img,
        seed_fns,
        with_leaves=wl,
        one_hop=one_hop,
        min_seeds=args.min_seeds,
        trials=args.trials,
        rng_seed=args.seed,
    )

    print(f"Seeds: {len(res['seeds'])} (with_leaves={wl}, leaf_sources={','.join(img.leaf_sources)}, one_hop={one_hop})")
    print(f"{'seed':>10s} {'end':>10s} {'kind':5s} {'direct':>6s} {'callers':>7s} {'callees':>7s} {'hop1_g':>6s}  direct_globals")
    for r in res["seeds"]:
        dg_s = ", ".join(hx(g) for g in r["direct_globals"][:6])
        if len(r["direct_globals"]) > 6:
            dg_s += f" +{len(r['direct_globals']) - 6}"
        print(
            f"{hx(r['begin'])} {hx(r['end'])} {r['kind']:5s} {len(r['direct_globals']):6d} "
            f"{len(r['callers']):7d} {len(r['callees']):7d} {len(r['hop1_globals']):6d}  {dg_s or '-'}"
        )

    lim = args.limit if args.limit > 0 else None
    d_sh = res["direct_shared"]
    print(f"\nDirect .data/.bss RVAs: {res['direct_union_count']:,} distinct across seeds; "
          f"shared by >= {args.min_seeds} seeds: {len(d_sh):,}")
    if d_sh:
        print(f"{'rva':>10s} {'section':10s} {'seeds':>5s} {'img_fns':>7s}  sharing_seeds")
        for r in d_sh[:lim]:
            print(f"{hx(r['rva'])} {r['section']:10s} {len(r['seeds']):5d} {r['img_funcs']:7,}  "
                  + ", ".join(hx(s) for s in r["seeds"]))
        if lim is not None and len(d_sh) > lim:
            print(f"... {len(d_sh) - lim:,} more (raise --limit)")

    if one_hop:
        h_sh = res["hop1_shared"]
        print(f"\nOne-hop (seed + E8 callers/callees) .data/.bss RVAs: {res['hop1_union_count']:,} distinct; "
              f"shared by >= {args.min_seeds} seeds: {len(h_sh):,} (all candidates Hypothesis)")
        if h_sh:
            print(f"{'rva':>10s} {'section':10s} {'seeds':>5s} {'img_fns':>7s} {'via':>4s}  via_funcs | sharing_seeds")
            for r in h_sh[:lim]:
                via_s = ", ".join(hx(f) for f in r["via_funcs"][:4])
                if len(r["via_funcs"]) > 4:
                    via_s += f" +{len(r['via_funcs']) - 4}"
                print(
                    f"{hx(r['rva'])} {r['section']:10s} {len(r['seeds']):5d} {r['img_funcs']:7,} "
                    f"{len(r['via_funcs']):4d}  {via_s} | " + ", ".join(hx(s) for s in r["seeds"])
                )
            if lim is not None and len(h_sh) > lim:
                print(f"... {len(h_sh) - lim:,} more (raise --limit)")

    ctl = res["control"]
    if ctl is not None:
        dc = ctl["direct"]
        print(
            f"\nControl ({ctl['trials']:,} random sets of {ctl['n_pdata']} .pdata + {ctl['n_leaf']} leaf, "
            f"seed {ctl['seed']}):"
        )
        print(
            f"  direct >= {args.min_seeds} seeds : obs {len(d_sh)} | random mean {dc['mean']:.2f}, "
            f"median {dc['median']}, p95 {dc['p95']}, max {dc['max']} "
            f"(>= obs: {dc['ge_obs']}/{ctl['trials']} = {dc['pct_ge_obs']:.1f}%, pctile {dc['percentile']:.1f}%)"
        )
        if one_hop and ctl["hop1"] is not None:
            hc = ctl["hop1"]
            hm = ctl["hop1_max_seeds"]
            obs_hm = max((len(r["seeds"]) for r in res["hop1_shared"]), default=0)
            print(
                f"  1-hop  >= {args.min_seeds} seeds : obs {len(res['hop1_shared'])} | random mean {hc['mean']:.2f}, "
                f"median {hc['median']}, p95 {hc['p95']}, max {hc['max']} "
                f"(>= obs: {hc['ge_obs']}/{ctl['trials']} = {hc['pct_ge_obs']:.1f}%, pctile {hc['percentile']:.1f}%)"
            )
            print(
                f"  1-hop max seeds/RVA : obs {obs_hm} | random mean {hm['mean']:.2f}, "
                f"median {hm['median']}, p95 {hm['p95']}, max {hm['max']} "
                f"(>= obs: {hm['ge_obs']}/{ctl['trials']} = {hm['pct_ge_obs']:.1f}%, pctile {hm['percentile']:.1f}%)"
            )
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
    p.add_argument("--starts-only", action="store_true",
                   help="Match only string-run starts (skip tail-merged suffix / short-string targets)")
    p.add_argument("--abs", action="store_true",
                   help="Also search .reloc DIR64 absolute pointers (pointer tables) and who uses each table")
    p.add_argument("--split", type=int, nargs="?", const=4, default=0, metavar="N",
                   help="With --abs: split pointer runs where the slot kind changes, if the same-kind "
                        "sub-run is >= N slots (bare --split = 4; 0 = off)")
    p.add_argument("--with-leaves", action="store_true",
                   help="Map hits outside .pdata to their leaf range (see --leaf-sources)")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8",), metavar="SRC",
                   help="Gap targets that define leaf starts: comma list of e8,e9,ptr,rip or 'all' (default e8)")
    p.add_argument("--limit", type=int, default=40, help="Max hits printed (CSV has all)")
    p.set_defaults(func=cmd_xref)

    p = sub.add_parser("globals", parents=[common], help="Most-referenced .data/.bss RVAs")
    p.add_argument("--top", type=int, default=500, help="How many globals to rank and write (default 500)")
    p.add_argument("--limit", type=int, default=30, help="Rows printed (default 30)")
    p.add_argument("--max-label-funcs", type=int, default=50,
                   help="Ignore label strings referenced from more functions than this (default 50)")
    p.set_defaults(func=cmd_globals)

    p = sub.add_parser("strtables", parents=[common], help="Pointer tables of strings (via .reloc DIR64) and who uses them")
    p.add_argument("--grep", help="Keep tables with at least one string matching this regex")
    p.add_argument("--min-entries", type=int, default=4, help="Minimum string entries per table (default 4)")
    p.add_argument("--min-len", type=int, default=4,
                   help="Minimum C-string length for a slot to count as a string (default 4; use 3 for extensions)")
    p.add_argument("--split", type=int, nargs="?", const=4, default=0, metavar="N",
                   help="Split DIR64 runs where the slot kind changes (code / str / rdata / .data / .data(bss)), "
                        "if the same-kind sub-run is >= N slots (bare --split = 4; 1 = every change; 0 = off)")
    p.add_argument("--periods", action="store_true",
                   help="Classify each table's contiguous run by its slot-kind period (record arrays)")
    p.add_argument("--max-stride", type=int, default=0x100,
                   help="With --periods: max struct stride for lone-string-slot chains (default 0x100)")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8", "ptr"), metavar="SRC",
                   help="Leaf sources for the func/leaf kinds in --periods (default e8,ptr)")
    p.add_argument("--limit", type=int, default=30, help="Tables printed")
    p.set_defaults(func=cmd_strtables)

    p = sub.add_parser("stores", parents=[common],
                       help="Store map: name string/function/caller + registry slot of the hypothesised extension")
    p.set_defaults(func=cmd_stores)

    for name, fn_, hlp in (("callers", cmd_callers, "Call sites / address-taken refs / pointer slots for a function"),
                           ("callees", cmd_callees, "Direct E8 calls made by a function"),
                           ("refs", cmd_refs, "Strings, globals and calls referenced by a function")):
        p = sub.add_parser(name, parents=[common], help=hlp)
        p.add_argument("function", metavar="func",
                       help="Hex RVA or VA of (or inside) a .pdata function or an E8-called leaf (`leaves`)")
        p.add_argument("--with-leaves", action="store_true",
                       help="Add E8 calls to leaf starts (no .pdata) to the call graph; leaf ends are Hypothesis")
        p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8",), metavar="SRC",
                       help="Gap targets that define leaf starts: comma list of e8,e9,ptr,rip or 'all' (default e8)")
        p.add_argument("--limit", type=int, default=40, help="Max rows printed")
        p.set_defaults(func=fn_)

    p = sub.add_parser("leaves", parents=[common],
                       help="E8 call targets in .pdata gaps (functions with no unwind entry) + precision checks")
    p.add_argument("--at", nargs="*", help="Hex RVAs/VAs to locate (nearest leaf start in the same .pdata gap)")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8",), metavar="SRC",
                   help="Gap targets that define leaf starts: comma list of e8,e9,ptr,rip or 'all' (default e8)")
    p.set_defaults(func=cmd_leaves)

    p = sub.add_parser("vslots", parents=[common],
                       help="Vtable slot index of the functions/leaves that reference matching strings")
    p.add_argument("regex", help="Case-sensitive regex over .rdata string runs, e.g. ^ptxu_")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8", "ptr"), metavar="SRC",
                   help="Gap targets that define leaf starts (default e8,ptr)")
    p.add_argument("--leaf-only", action="store_true", help="Print/write only rows whose owner is a leaf")
    p.add_argument("--split-vtables", action="store_true",
                   help="Index slots within vtables split at RIP-referenced slots (`vtables`) instead of merged candidates")
    p.add_argument("--limit", type=int, default=40, help="Rows printed")
    p.set_defaults(func=cmd_vslots)

    p = sub.add_parser("codechains", parents=[common],
                       help="Struct arrays with one code pointer per record (lone DIR64 code slots at a constant stride)")
    p.add_argument("--min-len", type=int, default=8, help="Minimum records per chain (default 8)")
    p.add_argument("--max-stride", type=int, default=0x100, help="Maximum record stride (default 0x100)")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8", "ptr"), metavar="SRC",
                   help="Gap targets that define leaf starts (default e8,ptr)")
    p.add_argument("--limit", type=int, default=25, help="Rows printed")
    p.set_defaults(func=cmd_codechains)

    p = sub.add_parser("bounded", parents=[common],
                       help="Pointer tables iterated by begin/end sentinels (start-8 and end referenced by one function)")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8", "ptr"), metavar="SRC",
                   help="Gap targets that define leaf starts (default e8,ptr)")
    p.add_argument("--limit", type=int, default=30, help="Rows printed")
    p.set_defaults(func=cmd_bounded)

    p = sub.add_parser("registrars", parents=[common],
                       help="Functions that call one routine many times while loading many code addresses (registration)")
    p.add_argument("--min-score", type=int, default=50, help="Score threshold for grouping by routine (default 50)")
    p.add_argument("--init-table", action="store_true",
                   help="Also count how many big loaders are entries of the C++ initializer table 0x0678F688 (this build)")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8", "ptr"), metavar="SRC",
                   help="Gap targets that define leaf starts (default e8,ptr)")
    p.add_argument("--limit", type=int, default=25, help="Rows printed")
    p.set_defaults(func=cmd_registrars)

    p = sub.add_parser("blockreaders", parents=[common],
                       help="Who reads the dense .data/.bss blocks filled by bulk handler loaders (`registrars`)")
    p.add_argument("--min-loads", type=int, default=100,
                   help="Loader threshold: distinct code addresses loaded (default 100, as in `registrars`)")
    p.add_argument("--min-block", type=int, default=64,
                   help="Minimum loader targets in a dense block (gap <= 0x10) to report it (default 64)")
    p.add_argument("--init-list", type=lambda v: int(v, 16), default=INIT_LIST_RVA, metavar="RVA",
                   help=f"First slot of the C++ initializer list whose entries are excluded (default {hx(INIT_LIST_RVA)})")
    p.add_argument("--min-linkers", type=int, default=10,
                   help="Shared head: global outside blocks stored to by >= this many startup functions (default 10)")
    p.add_argument("--control", type=int, default=20, metavar="N",
                   help="Random-window control rounds (same-size windows outside all blocks; 0 = off; default 20)")
    p.add_argument("--seed", type=int, default=17, help="Control RNG seed (default 17)")
    p.add_argument("--detail", type=int, default=6, help="Blocks (largest first) to describe reader by reader")
    p.add_argument("--top", type=int, default=10, help="Readers printed per detailed block")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8", "ptr"), metavar="SRC",
                   help="Gap targets that define leaf starts (default e8,ptr)")
    p.add_argument("--limit", type=int, default=40, help="Block rows printed")
    p.set_defaults(func=cmd_blockreaders)

    p = sub.add_parser("ptrrun", parents=[common],
                       help="Describe one DIR64 pointer run (kinds, duplicates, ordering, period, users)")
    p.add_argument("rva", help="Hex RVA/VA of any slot in the run")
    p.add_argument("--calls-to", metavar="RVA", help="Count run targets that call (E8) or tail-jump (E9) to this function")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8", "ptr"), metavar="SRC",
                   help="Gap targets that define leaf starts (default e8,ptr)")
    p.set_defaults(func=cmd_ptrrun)

    p = sub.add_parser("vtables", parents=[common],
                       help="COL-less vtables split at RIP-referenced slots, labeled by name-accessor leaves")
    p.add_argument("--grep", help="Show vtables whose accessor string matches this regex (+ index/slot summary)")
    p.add_argument("--max-size", type=int, default=16, help="Max leaf range size for a name accessor (default 16)")
    p.add_argument("--cap", type=int, default=32,
                   help="Max vtables sharing a slot target for it to link a family (default 32)")
    p.add_argument("--hints", action="store_true",
                   help="Per-vtable string hint from identifier strings its slot methods reference (Hypothesis)")
    p.add_argument("--ctors", action="store_true",
                   help="Installer functions (RIP refs to vtable starts): co-install pairs vs families, constructor hints")
    p.add_argument("--hierarchy", action="store_true",
                   help="Base-class candidates in shared-slot families (shorter vtable sharing >= --base-min of its slots)")
    p.add_argument("--base-min", type=float, default=0.5,
                   help="Share of a base's slots that must be identical in the derived vtable (default 0.5)")
    p.add_argument("--hier-probe", nargs="*", help="Split-vtable RVAs whose family/root to print")
    p.add_argument("--merge-ctors", action="store_true",
                   help="With --ctors: score co-installed pairs by features and merge high-precision buckets into families")
    p.add_argument("--merge-min-prec", type=float, default=0.8,
                   help="Minimum bucket precision (same shared-slot family) for --merge-ctors (default 0.8)")
    p.add_argument("--ctor-max", type=int, default=4,
                   help="Ignore installers that reference more vtables than this (tables/registries; default 4)")
    p.add_argument("--hint-max-funcs", type=int, default=20,
                   help="Ignore hint strings referenced by more functions than this (default 20)")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8", "ptr"), metavar="SRC",
                   help="Gap targets that define leaf starts (default e8,ptr)")
    p.add_argument("--limit", type=int, default=30, help="Rows printed")
    p.set_defaults(func=cmd_vtables)

    p = sub.add_parser("verify", parents=[common], help="Precision checks for the RIP-relative heuristic")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("shared-globals", parents=[common],
                       help="Static shortlist of .data/.bss RVAs shared by seed functions (+ 1-hop E8 callers/callees and random control)")
    p.add_argument("functions", nargs="+", metavar="rva",
                   help="Hex RVAs or VAs of seed functions (.pdata or leaf)")
    p.add_argument("--min-seeds", type=int, default=2,
                   help="Minimum number of seeds sharing a .data/.bss RVA to list it (default 2)")
    p.add_argument("--trials", type=int, default=1000,
                   help="Random equal-size function-set control trials (0 = off; default 1000)")
    p.add_argument("--seed", type=int, default=17, help="Control RNG seed (default 17)")
    p.add_argument("--with-leaves", action="store_true",
                   help="Include leaf starts in the E8 call graph (auto-enabled if any seed is a leaf)")
    p.add_argument("--leaf-sources", type=parse_leaf_sources, default=("e8",), metavar="SRC",
                   help="Gap targets that define leaf starts (default e8)")
    p.add_argument("--no-one-hop", action="store_true",
                   help="Only inspect direct .data/.bss references of the seeds (skip 1-hop callers/callees)")
    p.add_argument("--limit", type=int, default=50, help="Max shared RVAs printed per section (0 = all; default 50)")
    p.set_defaults(func=cmd_shared_globals)

    p = sub.add_parser("index", parents=[common], help="Write the full RIP-relative operand index CSV")
    p.set_defaults(func=cmd_index)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
