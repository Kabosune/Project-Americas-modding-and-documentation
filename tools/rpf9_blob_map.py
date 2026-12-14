#!/usr/bin/env python3
"""
rpf9_blob_map.py: payload census ("blob map") of RPF9 (`9FPR`) archives, without the TOC.

Walks the payload space of an archive, [u1, size - u3), at 16-byte granularity (and reports
4 KiB page-start statistics), splits it into *parts*, classifies every part, groups parts into
*items* (candidate TOC entries), and reconciles the item count with the header's entry_count.

Part classes
  zlib        zlib stream (CMF 0x78, FLG 01/5E/9C/DA) that inflates to its end
  deflate     raw deflate (wbits -15) that inflates to the end of its non-zero segment
  nested      nested `9FPR` header (v4..v8); its contents are walked recursively
  sgd5        `SGD5` shader container; extent = end of its last framed shader record
  bink        `KB2?` / `BIK?` (extent from the size field at +4)
  magic:<M>   other known magic (RSC7/RSC8/PSIN/ADAT/RBF0/...) up to the next zero 16-byte block
  zlib-bad    zlib header (78 01/5E/9C/DA) but the stream fails (bad data, bad Adler-32, truncated)
  rawchunk    non-zlib segment right after a zlib piece of 0x10000 output bytes, at most 0x10000
              bytes long (RPF9 stores incompressible 64 KiB pieces raw)
  opaque      high-entropy segment (no all-zero 16-byte block, byte statistics of random data)
  text        mostly printable segment
  plain       anything else (low-entropy binary)

A part ends at the first all-zero 16-byte block, at the end of a zlib/deflate stream, or where a
zlib stream / nested header starts at a 16-aligned offset inside it.

Item grouping (candidate files)
  G1 parts     every part is its own item (upper bound)
  G2 files     a part joins the previous item when it starts at align16(previous end) (gap < 16)
               and either the previous piece is a 64 KiB chunk (zlib output 0x10000, raw chunk
               0x10000, or a zlib-bad piece), or it is a raw chunk, or the item began with a
               16-zero-byte prefix (resource: virtual + physical + further segments)
  G3 runs      every part with gap < 16 joins the previous item (lower bound)
  A nested archive (header .. its trailer) counts as one item of its parent.

Nested archive end: walking inside the nested archive, a *trailer candidate* is an opaque /
rawchunk part of length >= the nested u3. The nested archive ends at the latest candidate whose
length equals u3 exactly; else (trailer fused behind a payload, --fused auto) at the earliest candidate
with fewer than u3 bytes in front of the trailer, else the latest candidate; found before the next sibling `9FPR`
header or the parent's end. A `9FPR` header met before any candidate is treated as a child.

Read-only: archives are opened "rb" and read in bounded windows. Nothing is decrypted; opaque
parts are described only by size, offset, alignment, entropy and a 4-byte first-block tag.
Outputs (summary .txt, parts .tsv, items .tsv) are written only under --out (default
D:\\GTA6-work\\rpf9_blob_map), never inside the game directory or the repo.

Subcommands
  map    walk archives and write the census (blob_map.txt, blob_parts.tsv, blob_items.tsv)
  zbad   for zlib-headed offsets that do not inflate: how far raw deflate gets, the error, and
         the printable ratio of the decoded prefix (statistics only, no content printed)

Python 3.13 standard library only. Examples (docs/rpf9.md, Verification V9-V12):
  python -B tools/rpf9_blob_map.py map appdata0.rpf script.rpf common.rpf textures.rpf shaders.rpf data.rpf
  python -B tools/rpf9_blob_map.py map data.rpf --fused latest --tag data_latest
  python -B tools/rpf9_blob_map.py map packs.rpf --windows 32 --window-mb 8 --tag packs_sample
  python -B tools/rpf9_blob_map.py zbad common.rpf 0x212190 0x21BA50

Ported from research scratch (research-2026-12-14, note 09) for T068 (T067a follow-up).
"""

from __future__ import annotations

import argparse
import math
import os
import re
import struct
import sys
import zlib
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gta6_paths  # noqa: E402

TOOL = "rpf9_blob_map"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

Z16 = bytes(16)
PIECE = 0x10000
WIN = 64 << 20
ZLIB_FLG = (0x01, 0x5E, 0x9C, 0xDA)
NZ_RE = re.compile(rb"[^\x00]")
SPLIT_RE = re.compile(rb"\x78[\x01\x5e\x9c\xda]|9FPR")
SGD5_MARKER = b"\xe7\xdc\x0d\x00"
MAGICS = [(b"RSC7", "RSC7"), (b"RSC8", "RSC8"), (b"PSIN", "PSIN"), (b"PSCH", "PSCH"), (b"ADAT", "ADAT"),
          (b"RBF0", "RBF0"), (b"0DRP", "PRD0"), (b"PRD0", "PRD0"), (b"DDS ", "DDS"), (b"TTDB", "TTDB"),
          (b"RDS5", "RDS5"), (b"ETPF", "ETPF"), (b"TTPF", "TTPF"), (b"DXBC", "DXBC"), (b"\xef\xbb\xbf", "BOM"),
          (b"<?xml", "XML")]


# ---------------------------------------------------------------------------
# bounded random-access reader
# ---------------------------------------------------------------------------

class Src:
    """Read-only file view with one cached window (reads are always bounded)."""

    def __init__(self, path: str, win: int = WIN) -> None:
        self.path = path
        self.f = open(path, "rb")
        self.size = os.path.getsize(path)
        self.win = win
        self.base = 0
        self.buf = b""
        self.bytes_read = 0

    def ensure(self, off: int) -> None:
        if not (self.base <= off < self.base + len(self.buf)):
            self.base = off & ~0xFFFF
            self.f.seek(self.base)
            self.buf = self.f.read(self.win)
            self.bytes_read += len(self.buf)

    def read(self, off: int, n: int) -> bytes:
        if off >= self.size or n <= 0:
            return b""
        n = min(n, self.size - off)
        if self.base <= off and off + n <= self.base + len(self.buf):
            return self.buf[off - self.base: off - self.base + n]
        if n > self.win // 2:
            self.f.seek(off)
            self.bytes_read += n
            return self.f.read(n)
        self.base = off & ~0xFFFF
        self.f.seek(self.base)
        self.buf = self.f.read(self.win)
        self.bytes_read += len(self.buf)
        return self.buf[off - self.base: off - self.base + n]

    def find_nonzero16(self, pos: int, end: int) -> int:
        """First 16-aligned offset >= pos (pos 16-aligned) whose 16-byte block is not all zero."""
        while pos < end:
            self.ensure(pos)
            lo, hi = pos - self.base, min(end - self.base, len(self.buf))
            if hi <= lo:
                return end
            m = NZ_RE.search(self.buf, lo, hi)
            if m:
                return max(pos, (self.base + m.start()) & ~15)
            pos = self.base + hi
        return end

    def find_zero16(self, pos: int, end: int) -> int:
        """First 16-aligned all-zero 16-byte block at or after pos (pos 16-aligned), else end."""
        while pos < end:
            self.ensure(pos)
            lo, hi = pos - self.base, min(end - self.base, len(self.buf))
            i = lo
            while True:
                j = self.buf.find(Z16, i, hi)
                if j < 0:
                    break
                a = (j + 15) & ~15
                if a + 16 <= hi and self.buf[a:a + 16] == Z16:
                    return self.base + a
                i = j + 1
            if self.base + hi >= end:
                return end
            nxt = (self.base + hi - 16) & ~15
            pos = nxt if nxt > pos else pos + 16
        return end

    def find(self, needle: bytes, pos: int, end: int) -> int:
        while pos < end:
            self.ensure(pos)
            lo, hi = pos - self.base, min(end - self.base, len(self.buf))
            j = self.buf.find(needle, lo, hi)
            if j >= 0:
                return self.base + j
            if self.base + hi >= end:
                return -1
            pos = max(pos + 1, self.base + hi - len(needle) + 1)
        return -1


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def align(v: int, a: int) -> int:
    return (v + a - 1) // a * a


def parse_header(b: bytes) -> Dict[str, int]:
    u = struct.unpack_from("<12I", b, 0)
    return {"u1": u[1], "u2": u[2], "u3": u[3], "const_a": u[6], "const_b": u[7], "sub_flags": u[8],
            "entry_count": u[9], "key_id": u[10], "version_flags": u[11]}


def is_rpf9(b: bytes) -> Optional[Dict[str, int]]:
    if len(b) < 0x40 or b[:4] != b"9FPR":
        return None
    h = parse_header(b)
    if (h["const_a"] & 0xFFF0FFFF) != 0x7A00 or h["entry_count"] == 0 or not (0x40 < h["u2"] < h["u1"]):
        return None
    if h["u1"] % 16 or h["u2"] % 16 or h["u3"] % 16:
        return None
    return h


def entropy(b: bytes) -> float:
    if not b:
        return 0.0
    c = Counter(b)
    n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def looks_random(b: bytes) -> bool:
    """Byte statistics consistent with ciphertext/compressed data (distinct-value and entropy test)."""
    n = len(b)
    if n == 0:
        return False
    sample = b[:65536]
    n = len(sample)
    distinct = len(set(sample))
    expect = 256 * (1 - (255 / 256) ** n)
    if distinct < 0.85 * expect:
        return False
    return n < 512 or entropy(sample) >= 7.0


def printable_ratio(b: bytes) -> float:
    s = b[:4096]
    if not s:
        return 0.0
    return sum(1 for c in s if 32 <= c < 127 or c in (9, 10, 13)) / len(s)


def try_zlib(src: Src, pos: int, limit: int, wbits: int = 15) -> Optional[Tuple[int, int, bytes]]:
    """Inflate at pos; return (in_len, out_len, first 256 output bytes) if the stream reaches EOF."""
    d = zlib.decompressobj(wbits)
    p = pos
    out_len = 0
    head = b""
    step = 0x4000
    while p < limit:
        chunk = src.read(p, min(step, limit - p))
        if not chunk:
            break
        try:
            o = d.decompress(chunk)
        except zlib.error:
            return None
        if len(head) < 256:
            head += o[:256 - len(head)]
        out_len += len(o)
        if d.eof:
            return (p + len(chunk) - len(d.unused_data) - pos, out_len, head)
        p += len(chunk)
        step = min(step * 2, 4 << 20)
    return None


def zlib_diag(src: Src, pos: int, limit: int) -> str:
    """Why a zlib-headed stream does not inflate: error text, input/output reached (no content printed)."""
    d = zlib.decompressobj(15)
    p, out = pos, 0
    while p < limit:
        chunk = src.read(p, min(0x100, limit - p))
        if not chunk:
            return f"truncated@in{p - pos}/out{out}"
        try:
            out += len(d.decompress(chunk))
        except zlib.error as e:
            msg = str(e).split(": ")[-1].replace(" ", "_")
            return f"{msg}@in~{p - pos}/out{out}"
        if d.eof:
            return ""
        p += len(chunk)
    return f"truncated@in{p - pos}/out{out}"


def xml_root(head: bytes) -> Optional[str]:
    s = head
    if s.startswith(b"\xef\xbb\xbf"):
        s = s[3:]
    s = s.lstrip()
    if not s.startswith(b"<"):
        return None
    t = s.decode("utf-8", "replace")
    t = re.sub(r"^<\?xml[^>]*\?>\s*", "", t)
    t = re.sub(r"<!--.*?-->\s*", "", t, flags=re.S)
    m = re.match(r"<([A-Za-z_][A-Za-z0-9_:.-]*)", t)
    return m.group(1) if m else "xml?"


def content_tag(head: bytes) -> str:
    """Short, non-sensitive description of plaintext content (inflated head)."""
    r = xml_root(head)
    if r:
        return "xml:" + r
    if head[:16] == Z16:
        return "bin:zero16"
    m = head[:4]
    if all(48 <= c < 123 for c in m):
        return "bin:" + m.decode("ascii")
    return "bin"


# ---------------------------------------------------------------------------
# walker
# ---------------------------------------------------------------------------

class Part:
    __slots__ = ("off", "length", "kind", "out", "gap", "z16", "tag", "ent", "trim_mod16", "depth", "arch", "extra")

    def __init__(self, off: int, length: int, kind: str, gap: int, depth: int, arch: int) -> None:
        self.off, self.length, self.kind, self.gap, self.depth, self.arch = off, length, kind, gap, depth, arch
        self.out = -1
        self.z16 = False
        self.tag = ""
        self.ent = -1.0
        self.trim_mod16 = -1
        self.extra = ""

    @property
    def end(self) -> int:
        return self.off + self.length


class Archive:
    """One (root or nested) archive: header, parts at its level, child archives, end."""

    def __init__(self, aid: int, off: int, h: Dict[str, int], depth: int, parent: int) -> None:
        self.aid, self.off, self.h, self.depth, self.parent = aid, off, h, depth, parent
        self.parts: List[Part] = []
        self.children: List[int] = []
        self.end = -1
        self.end_how = ""
        self.trailer_start = -1


class Walker:
    def __init__(self, src: Src, flat: bool = False, max_depth: int = 8, fused: str = "auto") -> None:
        self.src = src
        self.fused = fused
        self.flat = flat
        self.max_depth = max_depth
        self.archives: List[Archive] = []

    # -- classification of one non-zero segment starting at p ---------------------------------
    def classify_at(self, p: int, limit: int, gap: int, depth: int, arch: int,
                    prev: Optional[Part]) -> Part:
        src = self.src
        b = src.read(p, 0x40)
        # zlib
        if b[0] == 0x78 and b[1] in ZLIB_FLG:
            r = try_zlib(src, p, limit)
            if r:
                part = Part(p, r[0], "zlib", gap, depth, arch)
                part.out = r[1]
                part.tag = content_tag(r[2])
                return part
            zbad = zlib_diag(src, p, limit)
        else:
            zbad = ""
        if b[:4] == b"9FPR" and is_rpf9(b):
            part = Part(p, is_rpf9(b)["u1"], "nested", gap, depth, arch)
            return part
        if b[:4] == b"SGD5":
            end = self.sgd5_end(p, limit)
            return Part(p, end - p, "sgd5", gap, depth, arch)
        if b[:3] in (b"KB2", b"BIK") and len(b) >= 8:
            sz = struct.unpack_from("<I", b, 4)[0] + 8
            if 8 < sz <= limit - p:
                return Part(p, sz, "bink", gap, depth, arch)
        # non-zero segment, split at internal zlib / 9FPR starts
        seg_end = src.find_zero16(p, limit)
        seg_end = self.split_point(p + 16, seg_end, limit)
        seg = src.read(p, min(seg_end - p, 1 << 20))
        last = src.read(seg_end - 16, 16)
        trimmed_len = (seg_end - p) - (16 - len(last.rstrip(b"\0")))
        kind = "zlib-bad" if zbad else None
        for m, name in (MAGICS if kind is None else []):
            if seg.startswith(m):
                kind = "magic:" + name
                break
        if kind is None:
            r = try_zlib(src, p, seg_end, -15)
            if r and r[0] >= (seg_end - p) - 16 and r[1] >= 32:
                part = Part(p, r[0], "deflate", gap, depth, arch)
                part.out = r[1]
                part.tag = content_tag(r[2])
                return part
        if kind is None:
            if (prev is not None and gap < 16 and prev.kind in ("zlib", "rawchunk", "zlib-bad") and
                    (prev.out == PIECE or (prev.kind == "rawchunk" and prev.length == PIECE)) and
                    seg_end - p <= PIECE):
                kind = "rawchunk"
            elif printable_ratio(seg) >= 0.95:
                kind = "text"
            elif looks_random(seg):
                kind = "opaque"
            else:
                kind = "plain"
        part = Part(p, seg_end - p, kind, gap, depth, arch)
        part.ent = round(entropy(seg[:65536]), 3)
        part.trim_mod16 = trimmed_len % 16
        part.tag = seg[:4].hex() if kind in ("opaque", "rawchunk") else ""
        if zbad:
            part.extra = zbad
        return part

    def split_point(self, start: int, seg_end: int, limit: int) -> int:
        """Earliest 16-aligned zlib stream / nested header strictly inside [start-16, seg_end)."""
        pos = start
        while pos < seg_end:
            self.src.ensure(pos)
            lo, hi = pos - self.src.base, min(seg_end - self.src.base, len(self.src.buf))
            for m in SPLIT_RE.finditer(self.src.buf, lo, hi):
                o = self.src.base + m.start()
                if o % 16:
                    continue
                if m.group(0) == b"9FPR":
                    if is_rpf9(self.src.read(o, 0x40)):
                        return o
                    continue
                r = try_zlib(self.src, o, limit)
                if r and r[1] >= 16:
                    return o
            if self.src.base + hi >= seg_end:
                break
            pos = self.src.base + hi - 4
        return seg_end

    def sgd5_end(self, p: int, limit: int) -> int:
        """End of the last framed SGD5 record before the next SGD5 magic (or limit)."""
        nxt = self.src.find(b"SGD5", p + 4, limit)
        stop = nxt if nxt >= 0 else limit
        end = p + 16
        pos = p
        while True:
            i = self.src.find(SGD5_MARKER, pos, stop)
            if i < 0:
                break
            hdr = self.src.read(i - 4, 16)
            c1 = struct.unpack_from("<I", hdr, 0)[0]
            c2 = struct.unpack_from("<I", hdr, 8)[0]
            if c1 == c2 and 0 < c1 < (64 << 20) and i + 12 + c1 <= stop:
                end = i + 12 + c1
                pos = end
            else:
                pos = i + 1
        return min(align(end, 16), stop)

    # -- walking -------------------------------------------------------------------------------
    def walk_archive(self, off: int, h: Dict[str, int], limit: int, depth: int, parent: int,
                     start: Optional[int] = None, stop: Optional[int] = None) -> Archive:
        """Walk an archive whose header is at `off`; returns it with .end set.

        For the root, limit = size - u3 and the end is the limit. For nested archives the walk
        runs to `limit` (parent's limit) and stops at a sibling header (see module doc)."""
        a = Archive(len(self.archives), off, h, depth, parent)
        self.archives.append(a)
        src = self.src
        p = off + h["u1"] if start is None else start
        prev: Optional[Part] = None
        prev_end = p
        cands: List[Tuple[int, int]] = []  # (index in parts, exact?)
        nested_root = depth > 0
        stop = limit if stop is None else stop
        while p < stop:
            q = src.find_nonzero16(p, stop)
            if q >= stop:
                break
            gap = q - prev_end
            part = self.classify_at(q, limit, gap, depth, a.aid, prev)
            part.z16 = gap >= 16 and q % 0x1000 != 0 and src.read(q - 16, 16) == Z16
            if part.kind == "nested":
                ch = is_rpf9(src.read(q, 0x40))
                if nested_root and cands:
                    # sibling header: this archive ended at its trailer candidate
                    return self._close(a, cands, q)
                if self.flat or depth + 1 > self.max_depth:
                    a.parts.append(part)
                    prev, prev_end = part, part.end
                    p = align(part.end, 16)
                    continue
                child = self.walk_archive(q, ch, limit, depth + 1, a.aid)
                a.children.append(child.aid)
                part.length = child.end - q
                part.extra = f"child={child.aid}"
                a.parts.append(part)
                prev, prev_end = part, part.end
                p = align(part.end, 16)
                continue
            a.parts.append(part)
            if nested_root and part.kind in ("opaque", "rawchunk", "plain") and part.length >= h["u3"] \
                    and part.end - h["u3"] >= off + h["u1"]:
                cands.append((len(a.parts) - 1, part.length == h["u3"]))
            prev, prev_end = part, part.end
            p = align(part.end, 16)
        if nested_root:
            return self._close(a, cands, limit)
        a.end = limit
        a.end_how = "root"
        return a

    def _close(self, a: Archive, cands: List[Tuple[int, int]], bound: int) -> Archive:
        if not cands:
            a.end = a.parts[-1].end if a.parts else a.off + a.h["u1"]
            a.end_how = "no-trailer"
            return a
        exact = [i for i, e in cands if e]
        if exact:
            idx = exact[-1]
        elif self.fused == "earliest":
            idx = cands[0][0]
        elif self.fused == "latest":
            idx = cands[-1][0]
        else:  # auto: earliest candidate whose bytes before the trailer are fewer than u3, else latest
            small = [i for i, _ in cands if a.parts[i].length - a.h["u3"] < a.h["u3"]]
            idx = small[0] if small else cands[-1][0]
        a.end_how = "exact" if exact else "fused"
        tr = a.parts[idx]
        a.end = tr.end
        a.trailer_start = tr.end - a.h["u3"]
        # parts after the trailer belong to the parent: hand them back
        rest = a.parts[idx + 1:]
        a.parts = a.parts[:idx + 1]
        if a.end_how == "exact":
            tr.kind = "trailer"
        else:
            tr.extra = (tr.extra + " " if tr.extra else "") + f"fused_trailer={a.h['u3']:#x}"
            tr.length -= a.h["u3"]
            tr.kind = tr.kind if tr.length > 0 else "trailer"
        # parts after the trailer belong to the parent, which re-walks from a.end
        del rest
        return a


# ---------------------------------------------------------------------------
# grouping, statistics, output
# ---------------------------------------------------------------------------

CONTENT = ("zlib", "deflate", "nested", "sgd5", "bink", "opaque", "text", "plain")


def group_items(parts: List[Part]) -> Dict[str, List[List[Part]]]:
    g1: List[List[Part]] = []
    g2: List[List[Part]] = []
    g3: List[List[Part]] = []
    for pt in parts:
        if pt.kind == "trailer":
            continue
        g1.append([pt])
        contiguous = pt.gap < 16 and bool(g2)
        if contiguous and g3:
            g3[-1].append(pt)
        else:
            g3.append([pt])
        join = False
        if contiguous and pt.kind != "nested" and g2[-1][-1].kind != "nested":
            last = g2[-1][-1]
            chunk = ((last.kind == "zlib" and last.out == PIECE) or (last.kind == "rawchunk" and last.length == PIECE)
                     or last.kind == "zlib-bad")
            if pt.kind == "rawchunk" or (chunk and pt.kind in ("zlib", "rawchunk", "zlib-bad")):
                join = True
            elif g2[-1][0].z16 and pt.kind in ("zlib", "zlib-bad", "rawchunk"):
                join = True  # resource: virtual + physical (+ further) segments
        if not join and g2 and g2[-1][0].kind == "sgd5" and pt.kind == "plain":
            join = True  # uncompressed table behind the last framed SGD5 record
        if join:
            g2[-1].append(pt)
        else:
            g2.append([pt])
    return {"G1 parts": g1, "G2 files": g2, "G3 runs": g3}


def item_class(it: List[Part]) -> str:
    k = it[0].kind
    if k in ("zlib", "deflate"):
        n_z = sum(1 for p in it if p.kind == "zlib")
        raw = any(p.kind == "rawchunk" for p in it)
        base = ("rsc-zlib" if it[0].z16 else "zlib")
        return base + ("+raw" if raw else "")
    if k == "opaque":
        return "rsc-opaque" if it[0].z16 else "opaque"
    return k


def start_align(p: Part) -> str:
    if p.off % 0x1000 == 0:
        return "4K"
    if p.z16 and p.off % 0x1000 == 0x10:
        return "4K+16(z16)"
    if p.z16:
        return "16(z16)"
    return "16"


def quantiles(v: List[int]) -> str:
    if not v:
        return "-"
    s = sorted(v)

    def q(f: float) -> int:
        return s[min(len(s) - 1, int(f * (len(s) - 1) + 0.5))]
    return f"min {s[0]:,} / p25 {q(.25):,} / median {q(.5):,} / p75 {q(.75):,} / max {s[-1]:,}"


def pow2_hist(v: List[int]) -> str:
    c = Counter(1 << max(4, (x - 1).bit_length()) for x in v if x > 0)
    return ", ".join(f"<={k:#x}:{n}" for k, n in sorted(c.items()))


def describe_neighbour(it: Optional[List[Part]]) -> str:
    if it is None:
        return "-"
    p = it[0]
    c = item_class(it)
    if c.endswith("zlib") or c.startswith("zlib") or c.startswith("rsc-zlib"):
        return c + ":" + (p.tag or "?")
    return c


def report_archive(name: str, w: Walker, out_lines: List[str], tsv_parts, tsv_items, windows: bool) -> Dict:
    root = w.archives[0]
    say = out_lines.append
    h = root.h
    size = w.src.size
    ts = size - h["u3"]
    say(f"== {name}: size {size:,} B; u1 {h['u1']:#x} u2 {h['u2']:#x} u3 {h['u3']:#x}; entry_count {h['entry_count']}; "
        f"key_id {h['key_id']:#010x}; sub {h['sub_flags']:#010x}; ver {h['version_flags']:#010x}; "
        f"payload space [{h['u1']:#x}, {ts:#x}); slack [u1, align4096(u1)) = {align(h['u1'], 0x1000) - h['u1']} B")
    all_parts = [p for a in w.archives for p in a.parts]
    # per-class part stats (all depths)
    say("  Parts (all depths): class, count, bytes, start alignment, min/median/max length")
    by = defaultdict(list)
    for p in all_parts:
        by[p.kind].append(p)
    for k in sorted(by, key=lambda x: -len(by[x])):
        ps = by[k]
        al = Counter(start_align(p) for p in ps)
        L = [p.length for p in ps]
        say(f"    {k:12s} {len(ps):7,d} {sum(L):15,d} B  align {dict(al)}  len {quantiles(L)}")
    # page-start census
    pages = Counter()
    for p in all_parts:
        if p.off % 0x1000 == 0 or (p.z16 and p.off % 0x1000 == 0x10):
            pages[p.kind + (" z16" if p.z16 else "")] += 1
    n_pages = (ts - align(h["u1"], 0x1000)) // 0x1000
    say(f"  4 KiB pages in [align4096(u1), size-u3): {n_pages:,}; parts starting at a page (+0 or +0x10 after 16 zero B): "
        + ", ".join(f"{k} {v:,}" for k, v in pages.most_common()))
    if not windows:
        cov = sum(p.length for p in root.parts)
        say(f"  root-level parts cover {cov:,} of {ts - h['u1']:,} payload-space bytes (nested archives counted whole); "
            f"archives found: {len(w.archives) - 1} nested")

    # opaque analysis
    op = [p for p in all_parts if p.kind == "opaque"]
    if op:
        L = [p.length for p in op]
        say(f"  Opaque parts: {len(op)}; bytes {sum(L):,}; len {quantiles(L)}")
        say(f"    size histogram (<= power of 2): {pow2_hist(L)}")
        say(f"    length % 16 == 0 (block walk): {sum(1 for x in L if x % 16 == 0)}/{len(op)}; "
            f"last byte non-zero (trimmed length also % 16 == 0): {sum(1 for p in op if p.trim_mod16 == 0)}/{len(op)} "
            f"(block cipher expects ~255/256; zero-padded plaintext of random length ~1/16)")
        say(f"    start alignment: {dict(Counter(start_align(p) for p in op))}")
        say(f"    entropy (first 64 KiB): min {min(p.ent for p in op):.2f} median {sorted(p.ent for p in op)[len(op)//2]:.2f}")
        tags = Counter(p.tag for p in op)
        dup = {t: c for t, c in tags.items() if c > 1}
        say(f"    first 4 bytes: {len(tags)} distinct over {len(op)}; shared: "
            + (", ".join(f"{t} x{c}" for t, c in sorted(dup.items(), key=lambda kv: -kv[1])[:10]) or "none"))
        full16 = Counter(w.src.read(p.off, 16) for p in op)
        say(f"    first 16-byte block shared by >1 opaque part: {sum(1 for c in full16.values() if c > 1)} block value(s), "
            f"covering {sum(c for c in full16.values() if c > 1)} parts")
        heads = [w.src.read(p.off, 4) for p in op]
        nexp = 256 * (1 - (255 / 256) ** len(op))
        say("    distinct byte values at positions 0..3 across parts: "
            + " ".join(str(len(set(hh[i] for hh in heads if len(hh) > i))) for i in range(4))
            + f" (random expectation {nexp:.0f})")
        p2 = Counter(hh[:2] for hh in heads)
        say(f"    first 2 bytes shared by >1 part: {sum(1 for c in p2.values() if c > 1)} values covering "
            f"{sum(c for c in p2.values() if c > 1)}/{len(op)} parts (random expectation of covered parts "
            f"~{len(op) - len(op) * ((65535 / 65536) ** (len(op) - 1)):.1f})")
        sizes = Counter(L)
        say(f"    repeated exact sizes: " + (", ".join(f"{s:#x} x{c}" for s, c in sizes.most_common(8) if c > 1) or "none"))
        depth = Counter(p.depth for p in op)
        say(f"    depth (0 = root level, 1 = inside a nested archive, ...): {dict(depth)}")
        in_slack = sum(1 for p in op if p.depth == 0 and p.off < align(h["u1"], 0x1000))
        say(f"    in the root u1 slack: {in_slack}")
    zb = [p for p in all_parts if p.kind == "zlib-bad"]
    if zb:
        say(f"  zlib-headed parts that do not inflate: {len(zb)}: " + "; ".join(f"{p.off:#x} {p.extra}" for p in zb[:12]))
    rc = [p for p in all_parts if p.kind == "rawchunk"]
    if rc:
        say(f"  Raw (stored) 64 KiB pieces after zlib pieces: {len(rc)}; len {quantiles([p.length for p in rc])}; "
            f"exactly 0x10000: {sum(1 for p in rc if p.length == PIECE)}")

    # per-archive reconciliation
    say("  Reconciliation (items at each archive's own level; nested archive = 1 item of its parent):")
    say(f"    {'archive':>10s} {'depth':>5s} {'entries':>7s} {'G1':>6s} {'G2':>6s} {'G3':>6s} {'n-G2':>6s} end   classes(G2)")
    recon = []
    for a in w.archives:
        groups = group_items(a.parts)
        g2 = groups["G2 files"]
        cls = Counter(item_class(it) for it in g2)
        n = a.h["entry_count"]
        g1n, g2n, g3n = (len(groups[k]) for k in ("G1 parts", "G2 files", "G3 runs"))
        recon.append((a, n, g1n, g2n, g3n, cls))
        if a.depth == 0 or len(w.archives) <= 80:
            say(f"    {('+%#x' % a.off):>10s} {a.depth:5d} {n:7d} {g1n:6d} {g2n:6d} {g3n:6d} {n - g2n:6d} {a.end_how:5s} "
                + ", ".join(f"{k} {v}" for k, v in cls.most_common()))
        prev_it = None
        for idx, it in enumerate(g2):
            nxt = g2[idx + 1] if idx + 1 < len(g2) else None
            p0 = it[0]
            ln = it[-1].end - p0.off
            tsv_items.write(f"{name}\t{a.aid}\t{a.off:#x}\t{a.depth}\t{p0.off:#x}\t{ln}\t{item_class(it)}\t{len(it)}\t"
                            f"{start_align(p0)}\t{sum(p.out for p in it if p.out > 0)}\t{p0.tag}\t"
                            f"{describe_neighbour(prev_it)}\t{describe_neighbour(nxt)}\n")
            prev_it = it
        for p in a.parts:
            tsv_parts.write(f"{name}\t{a.aid}\t{a.off:#x}\t{p.depth}\t{p.off:#x}\t{p.length}\t{p.kind}\t{p.gap}\t"
                            f"{int(p.z16)}\t{p.out}\t{p.ent}\t{p.trim_mod16}\t{p.tag}\t{p.extra}\n")
    if len(w.archives) > 1:
        nest = recon[1:]
        tot_n = sum(r[1] for r in nest)
        tot_g2 = sum(r[3] for r in nest)
        ex = sum(1 for r in nest if r[1] == r[3])
        say(f"    nested archives: {len(nest)}; sum entries {tot_n:,}; sum G2 items {tot_g2:,}; "
            f"entries == G2 in {ex}/{len(nest)}; end method {dict(Counter(r[0].end_how for r in nest))}")
        diff = Counter(r[1] - r[3] for r in nest)
        say(f"    nested (entries - G2) distribution: " + ", ".join(f"{k:+d}:{v}" for k, v in sorted(diff.items())))
        say(f"    nested (entries - G1): " + ", ".join(f"{k:+d}:{v}" for k, v in sorted(Counter(r[1] - r[2] for r in nest).items())))
        say(f"    nested (entries - G3): " + ", ".join(f"{k:+d}:{v}" for k, v in sorted(Counter(r[1] - r[4] for r in nest).items())))
    tot_n = sum(r[1] for r in recon)
    tot_items = sum(r[3] for r in recon) if not windows else 0
    if not windows:
        say(f"  Whole archive (root + all nested): entries {tot_n:,}; G2 items {tot_items:,} "
            f"(nested archives themselves {len(recon) - 1:,}); entries - items = {tot_n - tot_items:+,d}")
    # opaque clustering: neighbours of opaque items at their level
    neigh_prev, neigh_next = Counter(), Counter()
    for a in w.archives:
        g2 = group_items(a.parts)["G2 files"]
        for i, it in enumerate(g2):
            if item_class(it) in ("opaque", "rsc-opaque"):
                neigh_prev[describe_neighbour(g2[i - 1]) if i else "-(first)"] += 1
                neigh_next[describe_neighbour(g2[i + 1]) if i + 1 < len(g2) else "-(last)"] += 1
    if neigh_prev:
        say("  Opaque items: previous item (top 12): " + ", ".join(f"{k} {v}" for k, v in neigh_prev.most_common(12)))
        say("  Opaque items: next item (top 12): " + ", ".join(f"{k} {v}" for k, v in neigh_next.most_common(12)))
    return {"recon": recon}


def check_out(out: str, game_dir: str) -> str:
    """Refuse the game directory (gta6_paths) and the repo checkout; create the directory."""
    gta6_paths.check_out_path(out, game_dir)
    if gta6_paths._is_within(out, REPO_ROOT):
        raise SystemExit(f"refusing to write inside the repo: {out}")
    os.makedirs(out, exist_ok=True)
    return out


def run_map(args: argparse.Namespace) -> int:
    out = check_out(args.out, args.game_dir)
    sfx = ("_" + args.tag) if args.tag else ""
    lines: List[str] = []
    with open(os.path.join(out, f"blob_parts{sfx}.tsv"), "w", encoding="utf-8", newline="\n") as tp, \
            open(os.path.join(out, f"blob_items{sfx}.tsv"), "w", encoding="utf-8", newline="\n") as ti:
        tp.write("archive\tarch_id\tarch_off\tdepth\toffset\tlength\tkind\tgap\tz16\tout_len\tentropy\ttrim_mod16\ttag\textra\n")
        ti.write("archive\tarch_id\tarch_off\tdepth\toffset\tlength\tclass\tparts\talign\tout_len\ttag\tprev\tnext\n")
        for rel in args.rpf:
            path = gta6_paths.resolve_archive(rel, args.game_dir, rel)
            name = os.path.basename(path)
            src = Src(path)
            h = is_rpf9(src.read(0, 0x40))
            if not h:
                lines.append(f"== {name}: not an RPF9 archive")
                continue
            ts = src.size - h["u3"]
            if args.windows:
                w = Walker(src, flat=True, max_depth=0)
                root = Archive(0, 0, h, 0, -1)
                w.archives.append(root)
                lo = align(h["u1"], 0x1000)
                span = ts - lo
                wsz = args.window_mb << 20
                for k in range(args.windows):
                    a = lo + (span - wsz) * k // max(1, args.windows - 1)
                    a &= ~0xFFF
                    b = min(ts, a + wsz)
                    # synchronise at a 4 KiB page that follows zero padding
                    s = a
                    while s < b and not (src.read(s - 16, 16) == Z16 and src.read(s, 16) != Z16) \
                            and not (src.read(s, 16) == Z16 and src.read(s + 16, 16) != Z16):
                        s += 0x1000
                    sub = Walker(src, flat=True, max_depth=0)
                    tmp = sub.walk_archive(0, h, ts, 0, -1, start=s, stop=b)
                    root.parts.extend(tmp.parts)
                lines.append(f"(sample mode: {args.windows} windows x {args.window_mb} MiB; nested headers are parts of "
                             f"length u1, not recursed; reconciliation is not meaningful)")
                report_archive(name, w, lines, tp, ti, True)
            else:
                w = Walker(src, flat=args.max_depth == 0, max_depth=args.max_depth, fused=args.fused)
                w.walk_archive(0, h, ts, 0, -1)
                report_archive(name, w, lines, tp, ti, False)
            lines.append(f"  (bytes read: {src.bytes_read:,})")
            src.f.close()
    txt = os.path.join(out, f"blob_map{sfx}.txt")
    with open(txt, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nWritten: {txt}, blob_parts{sfx}.tsv, blob_items{sfx}.tsv under {out}")
    return 0


def zbad_probe(data: bytes) -> Dict[str, object]:
    """Raw-deflate a zlib-headed piece in 16-byte steps; report where it stops (no content returned).

    Returns {"status": "error"|"eof"|"truncated", "in": input bytes consumed, "out": output bytes,
    "error": text, "adler_ok": bool|None, "printable": [ratio per 512 B of decoded output]}."""
    d = zlib.decompressobj(-15)
    out = bytearray()
    res: Dict[str, object] = {"status": "truncated", "in": len(data) - 2, "error": "", "adler_ok": None}
    for i in range(2, len(data), 16):
        chunk = data[i:i + 16]
        try:
            out += d.decompress(chunk)
        except zlib.error as e:
            res.update(status="error", error=str(e).split(": ")[-1])
            res["in"] = i - 2
            break
        if d.eof:
            used = i + len(chunk) - len(d.unused_data)
            stored = int.from_bytes(data[used:used + 4], "big")
            res.update(status="eof", adler_ok=(stored == zlib.adler32(bytes(out))))
            res["in"] = used - 2
            break
    res["out"] = len(out)
    res["printable"] = [round(sum(1 for c in out[k:k + 512] if 32 <= c < 127 or c in (9, 10, 13))
                              / len(out[k:k + 512]), 2) for k in range(0, len(out), 512)]
    return res


def run_zbad(args: argparse.Namespace) -> int:
    path = gta6_paths.resolve_archive(args.rpf, args.game_dir, args.rpf)
    with open(path, "rb") as f:
        for a in args.offsets:
            o = int(a, 16)
            f.seek(o)
            r = zbad_probe(f.read(args.max_kb << 10))
            pr = r["printable"]
            pr_s = (f"min {min(pr):.2f} over {len(pr)} x 512 B" if pr else "-")
            extra = f"; adler {'ok' if r['adler_ok'] else 'MISMATCH'}" if r["status"] == "eof" else ""
            err = f" ({r['error']})" if r["error"] else ""
            print(f"{o:#x}: {r['status']}{err} after {r['in']:,} input B, {r['out']:#x} output B{extra}; "
                  f"printable ratio of decoded prefix: {pr_s}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="RPF9 payload census / blob map (read-only, no decryption).",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("map", help="Walk archives; write blob_map.txt / blob_parts.tsv / blob_items.tsv")
    m.add_argument("rpf", nargs="+", help="Archive path(s), absolute or relative to --game-dir")
    gta6_paths.add_game_dir_arg(m, suppress=True)
    gta6_paths.add_out_arg(m, TOOL)
    m.add_argument("--windows", type=int, default=0, help="Sample mode: walk this many evenly spaced windows")
    m.add_argument("--window-mb", type=int, default=8, help="Sample mode: window size in MiB")
    m.add_argument("--max-depth", type=int, default=8, help="Nested recursion depth (0 = treat nested as header only)")
    m.add_argument("--fused", choices=("auto", "earliest", "latest"), default="auto",
                   help="Nested end when no trailer candidate has length == u3 (see module doc)")
    m.add_argument("--tag", default="", help="Suffix for output file names")
    z = sub.add_parser("zbad", help="Probe zlib-headed pieces that do not inflate (statistics only)")
    z.add_argument("rpf", help="Archive path, absolute or relative to --game-dir")
    z.add_argument("offsets", nargs="+", help="Hex offsets of the zlib headers (e.g. 0x212190)")
    z.add_argument("--max-kb", type=int, default=128, help="Bytes to read per offset, in KiB (default 128)")
    gta6_paths.add_game_dir_arg(z, suppress=True)
    args = ap.parse_args(argv)
    return run_map(args) if args.cmd == "map" else run_zbad(args)


if __name__ == "__main__":
    sys.exit(main())
