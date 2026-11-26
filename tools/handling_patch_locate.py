#!/usr/bin/env python3
"""
GTA VI (RAGE 9) handling PSO patch locator (read-only).

Answers "where exactly would a data patch of one handling field land?" for the
handling catalog PSO in data.rpf (default offset 0x1C35B000; see
docs/vehicle_handling_rage9.md). It never writes anything: not into the game
directory and not anywhere else. `patch-plan` works on an in-memory copy only.

How the entry is stored (verified by `chunks`): the decompressed PSO is cut into
64 KiB (0x10000) pieces; each piece is an independent zlib stream (`78 DA`, own
Adler-32 trailer), and the next stream starts at the next 16-byte boundary
(zero padding). The last stream holds the remainder. There is no plaintext chunk
table; the RPF9 TOC entry that describes the file is encrypted (docs/rpf9.md).

Subcommands
-----------
  storage      record / component storage facts: fixed-size records, pointer-referenced
               components, how many component instances are shared between records
  chunks       stream table of the entry: archive offset, compressed size, padding,
               inflated range, Adler-32 check; zero slack up to the next payload;
               --recompress-check: does Python zlib reproduce the original bytes?
  locate       one field of one vehicle: record index, component pointer chain,
               offset inside the decompressed PSO, the current bytes and value, and
               the zlib stream that holds them (--model NAME | --hash 0x.. | --index N,
               --field COMPONENT.FIELD as in handling_inspect.py)
  patch-plan   like locate, plus --value: re-encode the field in memory, recompress
               the affected stream with Python zlib and report whether it still fits
               the original stream slot / entry slot (nothing is written)
  integrity    CHKS trailer fields, size check, per-stream Adler-32, and a bounded
               test of common 32-bit checksums against the CHKS checksum
  find-copies  bounded scan of archives for other PSIN PSOs whose block directory
               names the handling record struct 0x90779A14 or root 0xC182020B

Reuses handling_inspect.py (Catalog, Namer, field specs), pso_decode.py and
stream_scan.py. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import zlib
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402
import handling_inspect as hi  # noqa: E402
import hash_resolver as hr  # noqa: E402
import pso_decode as pd  # noqa: E402
import stream_scan  # noqa: E402

TOOL = "handling_patch_locate"
PIECE = 0x10000                       # inflated size of every stream except the last
ROOT_STRUCT = 0xC182020B
ZLIB_HDR = b"\x78\xda"
MAX_ENTRY_IN = 8 * 1024 * 1024        # max compressed bytes read for one entry
SLACK_PROBE = 0x10000                 # bytes probed after the last stream for slack

# Archives scanned by find-copies when none are given: the metadata-bearing archives
# under 2 GiB (see docs/vehicle_handling_rage9.md, "Other copies").
DEFAULT_COPY_SCAN = [
    "data.rpf", "common.rpf", "script.rpf", "appdata0.rpf",
    "pack/core_licenses/core_licenses_data.rpf",
    "pack/core_restofworld/core_restofworld.rpf",
    "pack/core_restofworld001/core_restofworld001.rpf",
    "pack/shared_minigame000/shared_minigame000.rpf",
    "pack/story000/story000_script.rpf",
    "pack/story000_bvh4/story000_bvh4.rpf",
    "pack/story000_restofworld/story000_restofworld.rpf",
]


# ---------------------------------------------------------------------------
# Stream layout (pure functions, work on bytes or stream_scan.FileView)
# ---------------------------------------------------------------------------

@dataclass
class Stream:
    index: int
    comp_off: int        # offset of `78 DA` relative to the entry start
    comp_size: int       # bytes consumed by zlib (header .. Adler-32 trailer)
    slot: int            # comp_off of the next stream (align16) minus comp_off
    out_off: int         # offset of the inflated piece inside the decompressed PSO
    out_size: int
    adler_ok: bool
    pad_zero: bool       # padding between comp end and the next 16-byte boundary is all zero


def align16(n: int) -> int:
    return (n + 15) & ~15


def walk_streams(data, start: int = 0, piece: int = PIECE, max_streams: int = 4096) -> Tuple[List[Stream], bytes]:
    """Inflate consecutive align16-padded zlib streams starting at data[start].

    Stops after the first stream whose output is shorter than `piece`. Returns the
    stream table (offsets relative to `start`) and the concatenated output.
    """
    streams: List[Stream] = []
    parts: List[bytes] = []
    cur = start
    out_off = 0
    for i in range(max_streams):
        if data[cur:cur + 2] != ZLIB_HDR:
            raise ValueError(f"no zlib stream at +0x{cur - start:X} (stream {i})")
        out, eof, consumed = stream_scan.inflate(data, cur, MAX_ENTRY_IN)
        if not eof:
            raise ValueError(f"zlib stream {i} at +0x{cur - start:X} does not end")
        # stream_scan.inflate raises zlib.error on a bad Adler-32, so eof implies a good trailer;
        # recompute it explicitly so the table states what was checked.
        trailer = struct.unpack(">I", data[cur + consumed - 4:cur + consumed])[0]
        nxt = align16(cur + consumed - start) + start
        pad = data[cur + consumed:nxt]
        streams.append(Stream(i, cur - start, consumed, nxt - cur, out_off, len(out),
                              zlib.adler32(out) == trailer, pad == b"\0" * len(pad)))
        parts.append(out)
        out_off += len(out)
        cur = nxt
        if len(out) < piece:
            break
    return streams, b"".join(parts)


def stream_for(streams: Sequence[Stream], pso_off: int) -> Stream:
    for s in streams:
        if s.out_off <= pso_off < s.out_off + s.out_size:
            return s
    raise ValueError(f"PSO offset 0x{pso_off:X} outside the inflated data")


def zero_slack(data, end: int, probe: int = SLACK_PROBE) -> Tuple[int, Optional[int]]:
    """Zero bytes from `end` up to the next non-zero byte (within `probe`); (count, next_nonzero_off)."""
    tail = data[end:end + probe]
    for i, b in enumerate(tail):
        if b:
            return i, end + i
    return len(tail), None


# ---------------------------------------------------------------------------
# PSO byte offsets
# ---------------------------------------------------------------------------

def block_offsets(pso: pd.PsoFile) -> Dict[int, int]:
    """block_id -> offset of the block's data inside the decompressed PSO (mirrors parse_pso_bytes)."""
    psin = next(off for magic, off, _sz in pso.sections if magic == "PSIN")
    pos = psin + 8 + pso.num_blocks * 16 + 8
    out: Dict[int, int] = {}
    for bid in range(1, pso.num_blocks + 1):
        out[bid] = pos
        pos += align16(pso.blocks[bid].size)
    return out


def section_offset(pso: pd.PsoFile, magic: str) -> Tuple[int, int]:
    for m, off, sz in pso.sections:
        if m == magic:
            return off, sz
    raise KeyError(magic)


@dataclass
class Located:
    record: hi.Record
    comp: hi.Component
    owner: hi.Record
    elem_index: int          # index of the component pointer inside the record's HandlingData array
    ptr_pso_off: int         # PSO offset of that psoStructId
    leaf: hi.Leaf
    label: str
    block_id: int
    pso_off: int
    size: int
    lane: Optional[str]


class Locator:
    def __init__(self, pso: pd.PsoFile, raw: bytes, namer: hi.Namer) -> None:
        self.pso = pso
        self.raw = raw
        self.cat = hi.Catalog(pso)
        self.namer = namer
        self.boff = block_offsets(pso)
        self._buf_block = {id(b.data): bid for bid, b in pso.blocks.items()}
        for bid, off in self.boff.items():  # parse_pso_bytes slices the PSIN payload
            if raw[off:off + pso.blocks[bid].size] != pso.blocks[bid].data:
                raise ValueError(f"block {bid} offset mismatch at PSO 0x{off:X}")

    def record_pso_off(self, rec: hi.Record) -> int:
        size = self.cat.record_sd.size
        base = 0
        for bid in self.cat.record_blocks:
            n = self.pso.blocks[bid].size // size
            if rec.index < base + n:
                return self.boff[bid] + (rec.index - base) * size
            base += n
        raise ValueError("record index out of range")

    def comp_array(self, rec: hi.Record) -> Tuple[int, int, int]:
        """(count, psoStructId, PSO offset of element 0) of the record's HandlingData atVector."""
        roff = self.record_pso_off(rec) + self.cat.m_comp.offset
        count, _cap, sid = struct.unpack_from("<IIQ", self.raw, roff)
        if not count or not sid:
            return 0, 0, 0
        bid, off = pd.decode_struct_id(sid)
        return count, sid, self.boff[bid] + off

    def component_users(self, comp: hi.Component) -> Tuple[List[int], List[int]]:
        """(records whose own array points at this instance, records that get it via --inherit only)."""
        own, via = [], []
        for r in self.cat.records:
            if any(c.block_id == comp.block_id and c.offset == comp.offset for c in r.components):
                own.append(r.index)
            elif any(c.block_id == comp.block_id and c.offset == comp.offset
                     for c, _o in self.cat.effective_components(r)):
                via.append(r.index)
        return own, via

    def locate(self, rec: hi.Record, spec: str, inherit: bool) -> List[Located]:
        fs = hi.parse_field_spec(self.namer, spec)
        out: List[Located] = []
        count, _sid, arr_off = self.comp_array(rec)
        for comp, owner in self.cat.components_of(rec, inherit):
            # position of this component's pointer in its owner's array
            ocount, _osid, oarr = self.comp_array(owner)
            eidx, poff = -1, -1
            for j in range(ocount):
                psid = struct.unpack_from("<Q", self.raw, oarr + j * 8)[0]
                if psid and pd.decode_struct_id(psid) == (comp.block_id, comp.offset):
                    eidx, poff = j, oarr + j * 8
                    break
            for lf in hi.flatten_component(self.cat, comp):
                if not hi.leaf_matches(self.namer, self.pso, lf, fs):
                    continue
                bid = self._buf_block.get(id(lf.buf))
                if bid is None:
                    continue
                sd = self.pso.structs[lf.container_hash]
                size = self.cat.decoder.member_size(sd, lf.member)
                off = self.boff[bid] + lf.pos
                if fs.lane is not None and lf.member.type_id in hi._VEC_TYPES:
                    off += 4 * hi._LANES.index(fs.lane)
                    size = 4
                out.append(Located(rec, comp, owner, eidx, poff, lf, hi.leaf_label(self.namer, lf, self.pso),
                                   bid, off, size, fs.lane))
        return out


# ---------------------------------------------------------------------------
# Value encoding (patch-plan, in memory only)
# ---------------------------------------------------------------------------

_SCALAR_FMT = {0x01: "<B", 0x10: "<b", 0x11: "<B", 0x12: "<h", 0x13: "<H", 0x14: "<i", 0x15: "<I",
               0x16: "<q", 0x17: "<Q", 0x21: "<f", 0x4A: "<I", 0x4B: "<I", 0x4D: "<I", 0x60: "<b", 0x62: "<i"}


def encode_value(type_id: int, size: int, text: str) -> bytes:
    """Encode `text` for a scalar member (or one 4-byte float lane of a vector)."""
    if type_id in hi._VEC_TYPES and size == 4:
        return struct.pack("<f", float(text))
    fmt = _SCALAR_FMT.get(type_id)
    if fmt is None or struct.calcsize(fmt) != size:
        raise SystemExit(f"error: patch-plan supports scalar members only (type 0x{type_id:02X}, size {size}); "
                         "use a .x/.y/.z/.w lane for vectors")
    if fmt == "<f":
        return struct.pack(fmt, float(text))
    return struct.pack(fmt, int(text, 0))


def recompress(data: bytes, level: int = 9) -> bytes:
    co = zlib.compressobj(level, zlib.DEFLATED, zlib.MAX_WBITS)
    return co.compress(data) + co.flush()


# ---------------------------------------------------------------------------
# Checksum candidates (integrity)
# ---------------------------------------------------------------------------

def _crc_table(poly: int, reflected: bool) -> List[int]:
    t = []
    for i in range(256):
        if reflected:
            c = i
            for _ in range(8):
                c = (c >> 1) ^ poly if c & 1 else c >> 1
        else:
            c = i << 24
            for _ in range(8):
                c = ((c << 1) ^ poly) & 0xFFFFFFFF if c & 0x80000000 else (c << 1) & 0xFFFFFFFF
        t.append(c)
    return t


_CRC32C = _crc_table(0x82F63B78, True)
_CRC32_MSB = _crc_table(0x04C11DB7, False)


def crc32c(b: bytes) -> int:
    c = 0xFFFFFFFF
    t = _CRC32C
    for x in b:
        c = t[(c ^ x) & 0xFF] ^ (c >> 8)
    return c ^ 0xFFFFFFFF


def crc32_bzip2(b: bytes) -> int:
    c = 0xFFFFFFFF
    t = _CRC32_MSB
    for x in b:
        c = ((c << 8) & 0xFFFFFFFF) ^ t[((c >> 24) ^ x) & 0xFF]
    return c ^ 0xFFFFFFFF


def joaat_bytes(b: bytes) -> int:
    h = 0
    for x in b:
        h = (h + x) & 0xFFFFFFFF
        h = (h + (h << 10)) & 0xFFFFFFFF
        h ^= h >> 6
    h = (h + (h << 3)) & 0xFFFFFFFF
    h ^= h >> 11
    return (h + (h << 15)) & 0xFFFFFFFF


def fnv1a32(b: bytes) -> int:
    h = 0x811C9DC5
    for x in b:
        h = ((h ^ x) * 0x01000193) & 0xFFFFFFFF
    return h


FAST_ALGOS = {"crc32": zlib.crc32, "adler32": zlib.adler32}
SLOW_ALGOS = {"crc32c": crc32c, "crc32_bzip2": crc32_bzip2, "joaat": joaat_bytes, "fnv1a32": fnv1a32}


def checksum_ranges(raw: bytes) -> Dict[str, bytes]:
    """Byte ranges a whole-file checksum could plausibly cover (CHKS = last 20 bytes)."""
    n = len(raw)
    zeroed = raw[:n - 8] + b"\0\0\0\0" + raw[n - 4:]
    return {
        "pso[:-20] (before CHKS)": raw[:n - 20],
        "pso with CHKS.checksum zeroed": zeroed,
        "pso[:-12] (through CHKS.total_size)": raw[:n - 12],
        "pso[:-8]": raw[:n - 8],
        "pso[8:-20] (after PSIN header)": raw[8:n - 20],
    }


def checksum_test(raw: bytes, target: int, slow: bool) -> Tuple[int, List[str]]:
    algos = dict(FAST_ALGOS)
    if slow:
        algos.update(SLOW_ALGOS)
    tried, hits = 0, []
    for rname, data in checksum_ranges(raw).items():
        for aname, fn in algos.items():
            v = fn(data) & 0xFFFFFFFF
            for vname, val in ((aname, v), (aname + "^~0", v ^ 0xFFFFFFFF),
                               (aname + " byteswapped", int.from_bytes(v.to_bytes(4, "little"), "big"))):
                tried += 1
                if val == target:
                    hits.append(f"{vname} over {rname}")
    return tried, hits


# ---------------------------------------------------------------------------
# find-copies (bounded PSIN directory scan)
# ---------------------------------------------------------------------------

def psin_directory(buf: bytes) -> List[Tuple[int, int]]:
    """(struct_hash, size) per PSIN block-directory entry found at the start of `buf`."""
    if buf[:4] != b"PSIN":
        return []
    out = []
    p = 8
    while p + 16 <= len(buf) and buf[p + 8:p + 16] == b"\xAA" * 8:
        out.append(struct.unpack_from("<II", buf, p))
        p += 16
    return out


def scan_copies(view, hashes: Iterable[int], start: int = 0, end: Optional[int] = None,
                in_bytes: int = 0x8000, out_bytes: int = 0x8000) -> Tuple[List[Dict[str, Any]], int, int]:
    """Scan view for zlib-wrapped and raw PSIN PSOs whose block directory names any of `hashes`.

    Returns (hits, zlib PSIN count, raw PSIN count).
    """
    want = set(hashes)
    hits: List[Dict[str, Any]] = []
    n_z = n_raw = 0
    stop = len(view) if end is None else min(end, len(view))
    pos = start
    while True:
        i = view.find(ZLIB_HDR, pos, stop)
        if i == -1:
            break
        pos = i + 2
        try:
            d = zlib.decompressobj()
            out = d.decompress(view[i:i + in_bytes], out_bytes)
        except zlib.error:
            continue
        if out[:4] != b"PSIN":
            continue
        n_z += 1
        dirs = psin_directory(out)
        found = want & {h for h, _ in dirs}
        if found:
            hits.append({"offset": i, "kind": "zlib", "blocks": len(dirs),
                         "psin_size": struct.unpack_from(">I", out, 4)[0], "hashes": sorted(found)})
    pos = start
    while True:
        i = view.find(b"PSIN", pos, stop)
        if i == -1:
            break
        pos = i + 4
        head = view[i:i + out_bytes]
        dirs = psin_directory(head)
        if not dirs:
            continue
        n_raw += 1
        found = want & {h for h, _ in dirs}
        if found:
            hits.append({"offset": i, "kind": "raw", "blocks": len(dirs),
                         "psin_size": struct.unpack_from(">I", head, 4)[0], "hashes": sorted(found)})
    return hits, n_z, n_raw


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

@dataclass
class Entry:
    path: str
    base: int
    streams: List[Stream]
    raw: bytes
    pso: pd.PsoFile
    slack: int
    next_nonzero: Optional[int]

    @property
    def comp_end(self) -> int:
        s = self.streams[-1]
        return self.base + s.comp_off + s.comp_size


def load_entry(path: str, base: int) -> Entry:
    with stream_scan.FileView.open_path(path) as view:
        streams, raw = walk_streams(view, base)
        last = streams[-1]
        slack, nxt = zero_slack(view, base + last.comp_off + last.comp_size)
    return Entry(path, base, streams, raw, pd.parse_pso_bytes(raw), slack, nxt)


def _entry(args: argparse.Namespace) -> Entry:
    path = gta6_paths.resolve_archive(args.data_rpf, args.game_dir, hi.DEFAULT_REL)
    return load_entry(path, int(str(args.offset), 0))


def _namer(args: argparse.Namespace) -> hi.Namer:
    return hi.Namer(hi.load_layouts(args.layouts), hi._load_db(args))


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def _stream_line(e: Entry, s: Stream) -> str:
    a = e.base + s.comp_off
    return (f"stream #{s.index:<3} archive 0x{a:09X}..0x{a + s.comp_size:09X}  comp {s.comp_size:>6} B  "
            f"slot {s.slot:>6} B  inflated PSO 0x{s.out_off:06X}..0x{s.out_off + s.out_size:06X} ({s.out_size} B)  "
            f"adler32 {'ok' if s.adler_ok else 'BAD'}")


def cmd_chunks(args: argparse.Namespace) -> int:
    e = _entry(args)
    if not args.summary:
        for s in e.streams:
            print(_stream_line(e, s))
    full = sum(1 for s in e.streams if s.out_size == PIECE)
    comp = e.comp_end - e.base
    print(f"entry {os.path.basename(e.path)} @ 0x{e.base:X}: {len(e.streams)} zlib streams "
          f"({full} x 0x{PIECE:X} B + last {e.streams[-1].out_size} B); inflated {len(e.raw)} B; "
          f"compressed span 0x{e.base:X}..0x{e.comp_end:X} = {comp} B (ratio {len(e.raw) / comp:.2f})")
    print(f"stream starts 16-byte aligned: {sum(1 for s in e.streams if (e.base + s.comp_off) % 16 == 0)}"
          f"/{len(e.streams)}; padding all zero: {sum(1 for s in e.streams if s.pad_zero)}/{len(e.streams)}; "
          f"adler32 ok: {sum(1 for s in e.streams if s.adler_ok)}/{len(e.streams)}; "
          f"padding bytes total {sum(s.slot - s.comp_size for s in e.streams[:-1])}")
    print(f"entry start 0x{e.base:X} is {'' if e.base % 0x1000 == 0 else 'NOT '}4 KiB aligned; "
          f"first stream at entry +0x{e.streams[0].comp_off:X} (no 16-byte zero RSC placeholder)")
    nxt = "none within probe" if e.next_nonzero is None else f"0x{e.next_nonzero:X}"
    print(f"zero slack after last stream: {e.slack} B (next non-zero byte {nxt}"
          + ("" if e.next_nonzero is None else f", entry slot to that 4 KiB page "
             f"0x{e.base:X}..0x{e.next_nonzero & ~0xFFF:X} = {(e.next_nonzero & ~0xFFF) - e.base} B") + ")")
    print(f"PSO: sections {', '.join(f'{m}@0x{o:X}+{z}' for m, o, z in e.pso.sections)}")
    print(f"PSO: root id {e.pso.root_id} (struct {pd.h32(e.pso.blocks[e.pso.root_id].struct_hash)}), "
          f"{e.pso.num_structs} structs, {e.pso.num_blocks} blocks, {len(e.pso.enums)} enums")
    if args.recompress_check:
        with open(e.path, "rb") as f:
            res = []
            for lvl in range(10):
                for ml in (8, 9):
                    for strat in (zlib.Z_DEFAULT_STRATEGY, zlib.Z_FILTERED):
                        ok = 0
                        for s in e.streams:
                            f.seek(e.base + s.comp_off)
                            orig = f.read(s.comp_size)
                            co = zlib.compressobj(lvl, zlib.DEFLATED, zlib.MAX_WBITS, ml, strat)
                            piece = e.raw[s.out_off:s.out_off + s.out_size]
                            if co.compress(piece) + co.flush() == orig:
                                ok += 1
                        res.append((lvl, ml, strat, ok))
        best = max(r[3] for r in res)
        print(f"recompress check: {len(res)} Python zlib settings (level 0-9 x memLevel 8/9 x "
              f"strategy default/filtered); best byte-exact match {best}/{len(e.streams)} streams")
        r9 = sum(len(recompress(e.raw[s.out_off:s.out_off + s.out_size], 9)) for s in e.streams)
        fits = sum(1 for s in e.streams
                   if len(recompress(e.raw[s.out_off:s.out_off + s.out_size], 9)) <= s.slot)
        print(f"Python zlib level 9: total {r9} B vs original {sum(s.comp_size for s in e.streams)} B; "
              f"streams fitting their original slot: {fits}/{len(e.streams)}")
    return 0


def _select_one(loc: Locator, args: argparse.Namespace) -> hi.Record:
    recs = hi._select(loc.cat, loc.namer, args.model, args.hash, args.index)
    if len(recs) > 1:
        print(f"note: {len(recs)} records share this key; using #{recs[0].index}", file=sys.stderr)
    return recs[0]


def _locate_common(args: argparse.Namespace) -> Tuple[Entry, Locator, hi.Record, List[Located]]:
    e = _entry(args)
    loc = Locator(e.pso, e.raw, _namer(args))
    rec = _select_one(loc, args)
    hits = loc.locate(rec, args.field, args.inherit)
    if not hits:
        raise SystemExit(f"error: no leaf matches {args.field!r} on record #{rec.index}"
                         + ("" if args.inherit else " (try --inherit)"))
    return e, loc, rec, hits


def _describe(e: Entry, loc: Locator, rec: hi.Record, h: Located) -> Dict[str, Any]:
    s = stream_for(e.streams, h.pso_off)
    a = e.base + s.comp_off
    cur = e.raw[h.pso_off:h.pso_off + h.size]
    own, via = loc.component_users(h.comp)
    rec_off = loc.record_pso_off(rec)
    count, sid, arr = loc.comp_array(h.owner)
    return {
        "model": loc.namer.model_name(rec.key), "record_index": rec.index, "key": pd.h32(rec.key),
        "parent": pd.h32(rec.parent), "record_block": loc.cat.record_blocks,
        "record_pso_off": rec_off, "record_size": loc.cat.record_sd.size,
        "record_head": e.raw[rec_off:rec_off + 0x20].hex(" ").upper(),
        "component": pd.h32(h.comp.struct_hash), "component_label": loc.namer.component_label(h.comp.struct_hash),
        "component_owner_index": h.owner.index, "handlingdata_count": count, "handlingdata_sid": f"0x{sid:X}",
        "handlingdata_pso_off": arr, "element_index": h.elem_index, "element_pso_off": h.ptr_pso_off,
        "element_sid": f"0x{struct.unpack_from('<Q', e.raw, h.ptr_pso_off)[0]:X}" if h.ptr_pso_off >= 0 else None,
        "component_block": h.comp.block_id, "component_block_off": h.comp.offset,
        "component_pso_off": loc.boff[h.comp.block_id] + h.comp.offset,
        "component_records_direct": len(own), "component_records_inherit_only": len(via),
        "field": h.label, "member_hash": pd.h32(h.leaf.member.name_hash), "type": h.leaf.member.type_name,
        "lane": h.lane, "leaf_block": h.block_id, "block_pso_off": loc.boff[h.block_id],
        "pso_off": h.pso_off, "size": h.size, "bytes": cur.hex(" ").upper(), "value": hi.format_value(h.leaf),
        "stream_index": s.index, "stream_archive_off": a, "stream_comp_size": s.comp_size, "stream_slot": s.slot,
        "stream_pso_range": [s.out_off, s.out_off + s.out_size], "offset_in_stream": h.pso_off - s.out_off,
    }


def _print_desc(d: Dict[str, Any], archive: str) -> None:
    print(f"record #{d['record_index']} key {d['key']} = {d['model']}  parent {d['parent']}  "
          f"(block {d['record_block']}, PSO 0x{d['record_pso_off']:X}..0x{d['record_pso_off'] + d['record_size']:X})")
    print(f"  record bytes +0x00..+0x20: {d['record_head']}")
    own = "" if d["component_owner_index"] == d["record_index"] else f" (inherited from record #{d['component_owner_index']})"
    print(f"  HandlingData atVector: count {d['handlingdata_count']}, psoStructId {d['handlingdata_sid']} "
          f"-> PSO 0x{d['handlingdata_pso_off']:X}{own}")
    if d["element_index"] >= 0:
        print(f"  element [{d['element_index']}] at PSO 0x{d['element_pso_off']:X} = psoStructId {d['element_sid']} "
              f"-> block {d['component_block']} +0x{d['component_block_off']:X}")
    print(f"  component {d['component']} {d['component_label']} at PSO 0x{d['component_pso_off']:X}; "
          f"instance referenced by {d['component_records_direct']} record(s) directly, "
          f"{d['component_records_inherit_only']} more via parent inheritance")
    lane = f" lane {d['lane']}" if d["lane"] else ""
    print(f"  field {d['field']} ({d['member_hash']}, {d['type']}{lane}) value {d['value']}")
    print(f"  PSO bytes 0x{d['pso_off']:X}..0x{d['pso_off'] + d['size']:X} ({d['size']} B): {d['bytes']}"
          f"   [block {d['leaf_block']} data starts at PSO 0x{d['block_pso_off']:X}]")
    print(f"  {archive}: zlib stream #{d['stream_index']} at 0x{d['stream_archive_off']:X} "
          f"(comp {d['stream_comp_size']} B, slot {d['stream_slot']} B) inflates to PSO "
          f"0x{d['stream_pso_range'][0]:X}..0x{d['stream_pso_range'][1]:X}; field at +0x{d['offset_in_stream']:X} "
          f"of that stream's output")


def cmd_locate(args: argparse.Namespace) -> int:
    e, loc, rec, hits = _locate_common(args)
    descs = [_describe(e, loc, rec, h) for h in hits]
    if args.json:
        print(json.dumps(descs, indent=2))
        return 0
    for d in descs:
        _print_desc(d, os.path.basename(e.path))
    return 0


def cmd_patch_plan(args: argparse.Namespace) -> int:
    e, loc, rec, hits = _locate_common(args)
    if len(hits) != 1:
        raise SystemExit(f"error: {len(hits)} leaves match; narrow --field to one")
    h = hits[0]
    d = _describe(e, loc, rec, h)
    _print_desc(d, os.path.basename(e.path))
    new = encode_value(h.leaf.member.type_id, h.size, args.value)
    s = stream_for(e.streams, h.pso_off)
    piece = bytearray(e.raw[s.out_off:s.out_off + s.out_size])
    rel = h.pso_off - s.out_off
    piece[rel:rel + h.size] = new
    patched = bytes(piece)
    base_c = recompress(e.raw[s.out_off:s.out_off + s.out_size], args.level)
    new_c = recompress(patched, args.level)
    # check the patched PSO still parses and reads back the new value
    raw2 = e.raw[:h.pso_off] + new + e.raw[h.pso_off + h.size:]
    pso2 = pd.parse_pso_bytes(raw2)
    ok = pso2.total_size == len(e.raw) and raw2[h.pso_off:h.pso_off + h.size] == new
    total_new = sum(align16(len(recompress(raw2[x.out_off:x.out_off + x.out_size], args.level)))
                    for x in e.streams)
    entry_slot = None if e.next_nonzero is None else (e.next_nonzero & ~0xFFF) - e.base
    print(f"patch-plan (in memory, nothing written): {d['bytes']} -> {new.hex(' ').upper()}")
    print(f"  decompressed size unchanged: {len(raw2)} B; offsets/pointers unchanged; re-parse ok: {ok}")
    print(f"  stream #{s.index}: original comp {s.comp_size} B, slot {s.slot} B; Python zlib level {args.level}: "
          f"unpatched {len(base_c)} B, patched {len(new_c)} B -> fits slot: {len(new_c) <= s.slot}")
    if entry_slot is not None:
        print(f"  whole entry recompressed (all streams, align16): {total_new} B vs entry slot {entry_slot} B "
              f"-> fits: {total_new <= entry_slot}")
    print(f"  CHKS checksum 0x{e.pso.chks_checksum:08X} not recomputed (algorithm unknown; see `integrity`)")
    return 0


def cmd_integrity(args: argparse.Namespace) -> int:
    e = _entry(args)
    pso, raw = e.pso, e.raw
    off, sz = section_offset(pso, "CHKS")
    print(f"CHKS @ PSO 0x{off:X} ({sz} B): {raw[off:off + sz].hex(' ').upper()}")
    print(f"  total_size {pso.chks_total_size} (== decompressed size {len(raw)}: {pso.chks_total_size == len(raw)}); "
          f"checksum 0x{pso.chks_checksum:08X}; tag {pso.chks_tag!r}")
    loff, lsz = section_offset(pso, "LRSC")
    print(f"LRSC @ PSO 0x{loff:X} ({lsz} B): magic {pso.lrsc_magic} version {pso.lrsc_version} root {pso.root_id}")
    print(f"zlib Adler-32 trailers: {sum(1 for s in e.streams if s.adler_ok)}/{len(e.streams)} match "
          f"(4 B per stream, {4 * len(e.streams)} B total)")
    tried, hits = checksum_test(raw, pso.chks_checksum, args.slow)
    algos = sorted(FAST_ALGOS) + (sorted(SLOW_ALGOS) if args.slow else [])
    print(f"CHKS checksum candidates: {tried} tried ({', '.join(algos)}; plain, inverted, byte-swapped; "
          f"{len(checksum_ranges(raw))} byte ranges): {len(hits)} match")
    for x in hits:
        print(f"  MATCH {x}")
    return 0


def storage_summary(cat: hi.Catalog) -> Dict[str, Any]:
    """How records and components are stored: fixed-size records, pointer-referenced components."""
    pso = cat.pso
    sd = cat.record_sd
    elem = sd.members[cat.m_comp.flags] if cat.m_comp.flags < len(sd.members) else None
    refs: Dict[Tuple[int, int], List[int]] = {}
    arrays = set()
    for r in cat.records:
        for c in r.components:
            refs.setdefault((c.block_id, c.offset), []).append(r.index)
    for bid in cat.record_blocks:
        data = pso.blocks[bid].data
        for i in range(len(data) // sd.size):
            count, _cap, sid = struct.unpack_from("<IIQ", data, i * sd.size + cat.m_comp.offset)
            if count and sid:
                arrays.add(pd.decode_struct_id(sid)[0])
    comp_blocks: Dict[int, set] = {}
    for (bid, _off) in refs:
        comp_blocks.setdefault(bid, set()).add(pso.blocks[bid].struct_hash)
    whole = sum(1 for bid in cat.record_blocks if pso.blocks[bid].size % sd.size == 0)
    # bytes of a record not covered by any named schema member (anonymous helpers are templates)
    covered = bytearray(sd.size)
    for m in sd.members:
        if m.name_hash == pd.ANON_MEMBER_HASH:
            continue
        n = cat.decoder.member_size(sd, m)
        covered[m.offset:m.offset + n] = b"\1" * n
    gaps = [i for i in range(sd.size) if not covered[i]]
    gap_zero = 0
    for bid in cat.record_blocks:
        data = pso.blocks[bid].data
        for i in range(len(data) // sd.size):
            if all(data[i * sd.size + g] == 0 for g in gaps):
                gap_zero += 1
    # root object: atArray of POINTER64 to the records?
    root_blk = pso.blocks.get(pso.root_id)
    root_sd = pso.structs.get(root_blk.struct_hash) if root_blk else None
    root_info: Dict[str, Any] = {}
    if root_sd is not None:
        for m in root_sd.members:
            if m.type_id == 0x52:
                rsid, rcount, _rcap = struct.unpack_from("<QHH", root_blk.data, m.offset)
                rbid, roff = pd.decode_struct_id(rsid)
                to_rec = 0
                for j in range(rcount):
                    p = struct.unpack_from("<Q", pso.blocks[rbid].data, roff + j * 8)[0]
                    pb, po = pd.decode_struct_id(p)
                    if pb in cat.record_blocks and po % sd.size == 0:
                        to_rec += 1
                root_info = {"root_member": pd.h32(m.name_hash), "root_type": m.type_name, "root_count": rcount,
                             "root_array_block": rbid, "root_pointers_to_records": f"{to_rec}/{rcount}"}
    return {
        "root_struct": pd.h32(root_blk.struct_hash) if root_blk else None, "root_block": pso.root_id,
        **root_info,
        "record_struct": pd.h32(sd.name_hash), "record_size": sd.size, "record_blocks": cat.record_blocks,
        "records": len(cat.records), "record_blocks_whole_multiple": f"{whole}/{len(cat.record_blocks)}",
        "record_bytes_outside_named_members": len(gaps),
        "records_with_those_bytes_zero": f"{gap_zero}/{len(cat.records)}",
        "handlingdata_type": cat.m_comp.type_name, "handlingdata_elem_type": elem.type_name if elem else None,
        "pointer_array_blocks": sorted(arrays),
        "pointer_array_block_types": sorted({pd.h32(pso.blocks[b].struct_hash) for b in arrays}),
        "component_pointers": sum(len(v) for v in refs.values()), "component_instances": len(refs),
        "instances_shared_by_2plus_records": sum(1 for v in refs.values() if len(v) > 1),
        "component_blocks": len(comp_blocks),
        "component_blocks_single_struct": sum(1 for v in comp_blocks.values() if len(v) == 1),
        "component_blocks_are_struct_blocks": sum(1 for b in comp_blocks if pso.blocks[b].struct_hash in pso.structs),
    }


def cmd_storage(args: argparse.Namespace) -> int:
    e = _entry(args)
    s = storage_summary(hi.Catalog(e.pso))
    if args.json:
        print(json.dumps(s, indent=2))
        return 0
    for k, v in s.items():
        print(f"{k:<38} {v}")
    return 0


def cmd_find_copies(args: argparse.Namespace) -> int:
    gd = args.game_dir
    rels = (args.rpf or DEFAULT_COPY_SCAN) + (args.extra or [])
    want = [hi.RECORD_STRUCT, ROOT_STRUCT]
    total_hits = n_arch = tot_z = tot_r = 0
    tot_bytes = 0
    for rel in rels:
        path = gta6_paths.resolve_archive(rel, gd, rel)
        if not os.path.isfile(path):
            print(f"{rel}: missing, skipped")
            continue
        size = os.path.getsize(path)
        lim = args.max_mb * 1024 * 1024 if args.max_mb > 0 else 0
        with stream_scan.FileView.open_path(path, lim) as view:
            hits, nz, nr = scan_copies(view, want)
            scanned = len(view)
        total_hits += len(hits)
        n_arch += 1
        tot_z += nz
        tot_r += nr
        tot_bytes += scanned
        print(f"{rel}: scanned {scanned / 2**20:,.1f} of {size / 2**20:,.1f} MiB; PSIN PSOs zlib {nz}, raw {nr}; "
              f"directory hits {len(hits)}")
        for h in hits:
            print(f"  0x{h['offset']:X} {h['kind']} blocks {h['blocks']} PSIN {h['psin_size']} B hashes "
                  + ", ".join(pd.h32(x) for x in h["hashes"]))
    print(f"total: {n_arch} archive(s) scanned, {tot_bytes / 2**20:,.1f} MiB ({tot_bytes / 2**30:,.2f} GiB); "
          f"PSIN PSOs zlib {tot_z}, raw {tot_r}; directory hits for "
          f"{', '.join(pd.h32(x) for x in want)}: {total_hits}")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Read-only locator for handling PSO fields in data.rpf (archive stream, PSO offset, bytes)",
        epilog="Never writes files. Field-spec syntax: see tools/handling_inspect.py.")
    gta6_paths.add_game_dir_arg(ap)
    entry = argparse.ArgumentParser(add_help=False)
    entry.add_argument("--data-rpf", default=None, help=gta6_paths.archive_help(hi.DEFAULT_REL, "data.rpf"))
    entry.add_argument("--offset", default=hex(hi.HANDLING_OFFSET), help="Handling PSO entry offset in data.rpf")
    names = argparse.ArgumentParser(add_help=False)
    names.add_argument("--layouts", default=hi.LAYOUT_DIR, help="Layout JSON directory")
    names.add_argument("--cache", default=None, help="hash_resolver cache (default: its default cache path)")
    names.add_argument("--no-resolver", action="store_true", help="Do not load hash_resolver names")
    names.add_argument("--json", action="store_true", help="JSON output")
    names.add_argument("--inherit", action="store_true", help="Also search components inherited from parents")
    sel = names.add_mutually_exclusive_group(required=True)
    sel.add_argument("--model", help="Vehicle model name (key = joaat_lower(name))")
    sel.add_argument("--hash", help="Record key hash 0xXXXXXXXX")
    sel.add_argument("--index", type=int, help="Record index")
    names.add_argument("--field", required=True, help="COMPONENT.FIELD (name, 0xHASH or +0xNN; optional .x/.y/.z/.w)")

    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("chunks", parents=[entry], help="zlib stream table of the handling entry")
    p.add_argument("--summary", action="store_true", help="Only the summary lines")
    p.add_argument("--recompress-check", action="store_true",
                   help="Test whether Python zlib reproduces the original streams byte-exactly")
    p.set_defaults(func=cmd_chunks)
    p = sub.add_parser("storage", parents=[entry], help="Record / component storage facts (fixed size, pointers, sharing)")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.set_defaults(func=cmd_storage)
    p = sub.add_parser("locate", parents=[entry, names], help="Archive/PSO location of one field of one vehicle")
    p.set_defaults(func=cmd_locate)
    p = sub.add_parser("patch-plan", parents=[entry, names],
                       help="In-memory re-encode + recompress of one field (writes nothing)")
    p.add_argument("--value", required=True, help="New value (float, or int for integer members)")
    p.add_argument("--level", type=int, default=9, help="Python zlib level for the size estimate (default 9)")
    p.set_defaults(func=cmd_patch_plan)
    p = sub.add_parser("integrity", parents=[entry], help="CHKS / LRSC / Adler-32 and checksum candidates")
    p.add_argument("--slow", action="store_true", help="Also test pure-Python CRC-32C, CRC-32/BZIP2, JOAAT, FNV-1a")
    p.set_defaults(func=cmd_integrity)
    p = sub.add_parser("find-copies", help="Bounded scan for other PSOs carrying the handling structs")
    p.add_argument("--rpf", action="append", help="Archive (relative to --game-dir; repeatable). "
                   "Default: the metadata archives under 2 GiB")
    p.add_argument("--extra", action="append", help="Archive to scan in addition to the default set (repeatable)")
    p.add_argument("--max-mb", type=int, default=0, help="Scan at most this many MiB per archive (0 = all)")
    p.set_defaults(func=cmd_find_copies)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
