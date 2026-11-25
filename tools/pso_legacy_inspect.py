#!/usr/bin/env python3
"""Header-level inspector for legacy-layout PSOs (PSIN / PMAP / PSCH / PSIG / STNS / CHKS).

A few PSOs in GTA VI archives (54 in data.rpf) do not use the RAGE 9 layout that
`pso_decode.py` parses (PSIN / LSCH / LENM / LSNS / LGID / LRSC / CHKS). Instead they carry
a `PMAP` block map, a big-endian `PSCH` schema (structs + enums), a `PSIG` signature list,
an `STNS` namespace table and optionally an `STDN` or `STFN` section.
`pso_decode scan` reports them as `Missing required section LSCH`.

This tool reads only section headers and the schema/map tables (counts, sizes, offsets,
hashes) and checks that every byte of PMAP / PSCH / PSIG / STNS / CHKS is accounted for.
It does not decode instance data. Layout: docs/pso_legacy_psch.md.

Subcommands:
  scan     list every legacy PSO in an archive with its section sizes and table counts
  inspect  describe one PSO (by --offset inside an archive, or a standalone file)
  verify   run the layout checks over every legacy PSO and print per-check pass counts
  crosscheck  tally how pso_decode's RAGE 9 parser handles legacy vs RAGE 9 PSOs
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys
from collections import Counter
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

import gta6_paths
import pso_decode
import stream_scan

TOOL = "pso_legacy_inspect"
DEFAULT_REL = "data.rpf"

PAD = 0x70  # 'p' filler byte, as in RAGE 9 PSOs
REQUIRED = ("PSIN", "PMAP", "PSCH", "PSIG", "STNS", "CHKS")
OPTIONAL_STRING_SECTIONS = ("STDN", "STFN")

PMAP_HDR = 0x18      # 8 section header + root u32 + u32 + count u16 + 6 pad
PMAP_ENTRY = 16
PSCH_HDR = 0x0C      # 8 section header + count u32
PSCH_INDEX = 8
STRUCT_HDR = 12
STRUCT_MEMBER = 12
ENUM_HDR = 4
ENUM_VALUE = 16


def h32(v: int) -> str:
    return f"0x{v:08X}"


def is_legacy_sections(magics: Iterable[str]) -> bool:
    """True if a top-level section list looks like the legacy layout (PSCH present, no LSCH)."""
    s = set(magics)
    return "PSCH" in s and "LSCH" not in s


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def _sections(raw: bytes) -> List[Tuple[str, int, int]]:
    """(magic, offset, size) for every top-level section (via pso_decode.pso_section_walk)."""
    out = []
    p = 0
    for m, s in pso_decode.pso_section_walk(raw):
        out.append((m, p, s))
        p += s
    return out


def parse_pmap(sec: bytes) -> Dict[str, Any]:
    root_id, unk_0c, count = struct.unpack_from(">IIH", sec, 8)
    pad = sec[0x12:PMAP_HDR]
    entries = []
    for i in range(count):
        o = PMAP_HDR + i * PMAP_ENTRY
        if o + PMAP_ENTRY > len(sec):
            break
        name, off, unk, size = struct.unpack_from(">IIII", sec, o)
        entries.append({"index": i + 1, "name_hash": name, "offset": off, "unk_08": unk, "size": size})
    return {
        "root_id": root_id,
        "unk_0c": unk_0c,
        "count": count,
        "pad_ok": pad == bytes([PAD]) * len(pad),
        "exact": PMAP_HDR + count * PMAP_ENTRY == len(sec),
        "entries": entries,
    }


def parse_psch(sec: bytes) -> Dict[str, Any]:
    """Index table + struct/enum records. All big-endian; offsets are from the section start."""
    count = struct.unpack_from(">I", sec, 8)[0]
    index = []
    for i in range(count):
        o = PSCH_HDR + i * PSCH_INDEX
        if o + PSCH_INDEX > len(sec):
            break
        index.append(struct.unpack_from(">II", sec, o))
    structs: List[Dict[str, Any]] = []
    enums: List[Dict[str, Any]] = []
    other: List[Dict[str, Any]] = []
    spans: List[Tuple[int, int]] = []
    for name, off in index:
        if off + 4 > len(sec):
            other.append({"name_hash": name, "offset": off, "kind": None})
            continue
        kind, unk1, n = struct.unpack_from(">BBH", sec, off)
        if kind == 0:
            if off + STRUCT_HDR > len(sec):
                other.append({"name_hash": name, "offset": off, "kind": kind})
                continue
            size, unk_08 = struct.unpack_from(">II", sec, off + 4)
            mem = []
            mo = off + STRUCT_HDR
            for j in range(n):
                if mo + STRUCT_MEMBER > len(sec):
                    break
                mh, mt, ms, moff, mref = struct.unpack_from(">IBBHI", sec, mo)
                mem.append({"index": j, "name_hash": mh, "type": mt, "sub_type": ms, "offset": moff, "ref": mref})
                mo += STRUCT_MEMBER
            structs.append({"name_hash": name, "offset": off, "unk_01": unk1, "size": size,
                            "unk_08": unk_08, "members": mem})
            spans.append((off, off + STRUCT_HDR + n * STRUCT_MEMBER))
        elif kind == 1:
            vals = []
            vo = off + ENUM_HDR
            for _ in range(n):
                if vo + ENUM_VALUE > len(sec):
                    break
                vh, vpad, vv = struct.unpack_from(">IIq", sec, vo)
                vals.append({"name_hash": vh, "pad": vpad, "value": vv})
                vo += ENUM_VALUE
            enums.append({"name_hash": name, "offset": off, "unk_01": unk1, "values": vals})
            spans.append((off, off + ENUM_HDR + n * ENUM_VALUE))
        else:
            other.append({"name_hash": name, "offset": off, "kind": kind})
    # exact byte accounting: records contiguous from end of index to end of section
    spans.sort()
    pos = PSCH_HDR + count * PSCH_INDEX
    contiguous = not other
    for a, b in spans:
        if a != pos:
            contiguous = False
        pos = b
    exact = contiguous and pos == len(sec)
    return {"count": count, "index": index, "structs": structs, "enums": enums, "other": other, "exact": exact}


def parse_psig(sec: bytes) -> Dict[str, Any]:
    n = (len(sec) - 8) // 4
    return {"count": n, "exact": 8 + 4 * n == len(sec),
            "signatures": list(struct.unpack_from(f">{n}I", sec, 8)) if n else []}


def parse_stns(sec: bytes) -> Dict[str, Any]:
    """STNS is little-endian: u32 count, count x (u32 ns_id, u32 size), blobs, zero pad to 16."""
    pay = sec[8:]
    if len(pay) < 4:
        return {"count": 0, "namespaces": [], "consumed": len(pay), "trailing": 0, "trailing_zero": True, "ok": False}
    count = struct.unpack_from("<I", pay, 0)[0]
    descs = []
    p = 4
    ok = True
    for _ in range(count):
        if p + 8 > len(pay):
            ok = False
            break
        descs.append(struct.unpack_from("<II", pay, p))
        p += 8
    blobs = []
    for ns_id, size in descs:
        if p + size > len(pay):
            ok = False
            break
        blobs.append({"ns_id": ns_id, "size": size, "data": pay[p : p + size]})
        p += size
    tail = pay[p:]
    return {"count": count, "namespaces": blobs, "consumed": p, "trailing": len(tail),
            "trailing_zero": tail == bytes(len(tail)), "ok": ok}


def _common_prefix(a: bytes, b: bytes) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def parse_legacy_pso(raw: bytes) -> Dict[str, Any]:
    """Parse the header-level tables of one legacy PSO buffer (raises ValueError if not legacy)."""
    secs = _sections(raw)
    magics = [m for m, _, _ in secs]
    walked = sum(s for _, _, s in secs)
    if not magics or magics[0] != "PSIN":
        raise ValueError("Not a PSO buffer (missing PSIN magic)")
    if not is_legacy_sections(magics):
        raise ValueError(f"Not a legacy PSCH-layout PSO (sections={','.join(magics)})")
    missing = [m for m in REQUIRED if m not in magics]
    if missing:
        raise ValueError(f"Missing legacy section(s) {','.join(missing)}")
    by = {m: raw[o : o + s] for m, o, s in secs}
    info: Dict[str, Any] = {
        "total_size": len(raw),
        "walk_exact": walked == len(raw),
        "sections": [{"magic": m, "offset": o, "size": s} for m, o, s in secs],
        "pmap": parse_pmap(by["PMAP"]),
        "psch": parse_psch(by["PSCH"]),
        "psig": parse_psig(by["PSIG"]),
        "stns": parse_stns(by["STNS"]),
    }
    psin = by["PSIN"]
    info["psin"] = {"size": len(psin), "lead_pad_ok": psin[8:16] == bytes([PAD]) * 8,
                    "gaps_pad_ok": _psin_gaps_ok(psin, info["pmap"]["entries"])}
    chks = by["CHKS"]
    if len(chks) == 20:
        total, csum, tag = struct.unpack_from(">II4s", chks, 8)
        info["chks"] = {"total_size": total, "checksum": csum, "tag": tag.decode("ascii", "replace")}
    else:
        info["chks"] = {"total_size": None, "checksum": None, "tag": None, "size": len(chks)}
    extra = {}
    for m in OPTIONAL_STRING_SECTIONS:
        if m in by:
            pay = by[m][8:]
            best_ns, best = None, 0  # STNS blob sharing the longest common prefix with this payload
            for b in info["stns"]["namespaces"]:
                k = _common_prefix(pay, b["data"])
                if k > best:
                    best_ns, best = b["ns_id"], k
            extra[m] = {"size": len(by[m]), "payload": len(pay), "stns_ns": best_ns, "common_prefix": best,
                        "payload_mult16": len(pay) % 16 == 0}
    info["string_sections"] = extra
    info["checks"] = run_checks(info)
    return info


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def _psin_gaps_ok(psin: bytes, entries: List[Dict[str, Any]]) -> bool:
    """Every PSIN byte from +0x10 that no PMAP block covers is the 0x70 pad byte."""
    covered = bytearray(len(psin))
    for e in entries:
        a, b = e["offset"], min(len(psin), e["offset"] + e["size"])
        covered[a:b] = bytes([1]) * max(0, b - a)
    return all(psin[i] == PAD for i in range(16, len(psin)) if not covered[i])


def _psin_checks(info: Dict[str, Any]) -> Tuple[bool, bool]:
    """(all PMAP blocks lie inside PSIN, blocks start 16-aligned and in ascending order)."""
    size = info["psin"]["size"]
    ents = info["pmap"]["entries"]
    inside = all(16 <= e["offset"] and e["offset"] + e["size"] <= size for e in ents)
    ordered = True
    prev_end = 16
    for e in ents:
        if e["offset"] % 16 or e["offset"] < prev_end:
            ordered = False
        prev_end = e["offset"] + e["size"]
    return inside, ordered


# Member type ids whose `ref` field was checked against the PSCH tables (see docs/pso_legacy_psch.md).
T_STRUCT, T_ARRAY, T_ENUM, T_FLAGS, T_MAP = 0x0C, 0x0D, 0x0E, 0x0F, 0x10
ANON_HASH = 0x00000100


def struct_ref_stats(structs) -> Counter:
    """Count 0x0C (struct) members by (sub_type, ref kind): ref 0, ref = a struct in this PSCH, or other."""
    hashes = {s["name_hash"] for s in structs}
    c: Counter = Counter()
    for s in structs:
        for m in s["members"]:
            if m["type"] == T_STRUCT:
                kind = "ref=0" if m["ref"] == 0 else ("ref in PSCH" if m["ref"] in hashes else "ref not in PSCH")
                c[(m["sub_type"], kind)] += 1
    return c


def _ref_checks(structs, enum_hashes) -> Dict[str, bool]:
    """enum: 0x0E/0x0F ref is a PSCH enum of this PSO;
    array: 0x0D ref low 16 bits index an anonymous (0x100) member of the same struct;
    map: 0x10 ref high and low 16 bits both index anonymous members of the same struct."""
    ok = {"enum": True, "array": True, "map": True}
    for s in structs:
        mem = s["members"]

        def anon(i: int) -> bool:
            return 0 <= i < len(mem) and mem[i]["name_hash"] == ANON_HASH

        for m in mem:
            t, r = m["type"], m["ref"]
            if t in (T_ENUM, T_FLAGS) and r not in enum_hashes:
                ok["enum"] = False
            elif t == T_ARRAY and not anon(r & 0xFFFF):
                ok["array"] = False
            elif t == T_MAP and not (anon(r & 0xFFFF) and anon(r >> 16)):
                ok["map"] = False
    return ok


def run_checks(info: Dict[str, Any]) -> Dict[str, bool]:
    pm, ps, sg, st = info["pmap"], info["psch"], info["psig"], info["stns"]
    struct_by_hash = {s["name_hash"]: s for s in ps["structs"]}
    enum_hashes = {e["name_hash"] for e in ps["enums"]}
    inside, ordered = _psin_checks(info)
    root_ok = 1 <= pm["root_id"] <= len(pm["entries"]) and pm["entries"][pm["root_id"] - 1]["name_hash"] in struct_by_hash
    # A PMAP block whose name is a PSCH struct holds a whole number of that struct.
    struct_blocks = [e for e in pm["entries"] if e["name_hash"] in struct_by_hash]
    blocks_mult = all(struct_by_hash[e["name_hash"]]["size"] and
                      e["size"] % struct_by_hash[e["name_hash"]]["size"] == 0 for e in struct_blocks)
    refs = _ref_checks(ps["structs"], enum_hashes)
    members_in = all(m["offset"] < s["size"] for s in ps["structs"] for m in s["members"])
    chks = info["chks"]
    return {
        "walk_exact": info["walk_exact"],
        "psin_lead_pad": info["psin"]["lead_pad_ok"],
        "pmap_exact": pm["exact"],
        "pmap_pad": pm["pad_ok"],
        "pmap_unk0c_zero": pm["unk_0c"] == 0,
        "pmap_entry_unk08_zero": all(e["unk_08"] == 0 for e in pm["entries"]),
        "pmap_root_is_struct": root_ok,
        "pmap_blocks_inside_psin": inside,
        "pmap_blocks_aligned_ordered": ordered,
        "psin_gaps_pad": info["psin"]["gaps_pad_ok"],
        "pmap_struct_blocks_whole": blocks_mult,
        "psch_exact": ps["exact"],
        "psch_kinds_0_or_1": not ps["other"],
        "psch_struct_unk08_zero": all(s["unk_08"] == 0 for s in ps["structs"]),
        "psch_struct_unk01_nonzero_only_anon": all(s["unk_01"] == 0 or s["name_hash"] == ANON_HASH
                                                   for s in ps["structs"]),
        "psch_enum_hdr_unk_zero": all(e["unk_01"] == 0 for e in ps["enums"]),
        "psch_enum_value_unk04_uniform": all(len({v["pad"] for v in e["values"]}) <= 1 for e in ps["enums"]),
        "psch_member_offset_lt_size": members_in,
        "psch_enum_refs_resolve": refs["enum"],
        "psch_array_refs_anon_member": refs["array"],
        "psch_map_refs_anon_members": refs["map"],
        "psig_exact": sg["exact"],
        "psig_count_eq_psch_count": sg["count"] == ps["count"],
        "stns_ok": st["ok"],
        "stns_pad16_zero": st["ok"] and st["trailing_zero"] and (st["consumed"] + st["trailing"]) % 16 == 0
                           and st["trailing"] < 16,
        "stns_blobs_mult16": all(b["size"] % 16 == 0 for b in st["namespaces"]),
        "string_sections_prefix_in_stns": all(v["common_prefix"] >= 16 for v in info["string_sections"].values()),
        "chks_total_eq_size": chks["total_size"] == info["total_size"],
        "chks_tag_zppp": chks["tag"] == "zppp",
    }


# ---------------------------------------------------------------------------
# Archive iteration
# ---------------------------------------------------------------------------

class _Window:
    """Bytes-like view of [base, view.end) of a FileView with offsets relative to `base`."""

    def __init__(self, view: stream_scan.FileView, base: int):
        self.v = view
        self.base = base

    def __len__(self) -> int:
        return max(0, self.v.end - self.base)

    def __getitem__(self, key):
        if isinstance(key, slice):
            a, b, _ = key.indices(len(self))
            return self.v[self.base + a : self.base + b]
        return self.v[self.base + key.__index__()]

    def find(self, sub, start=0, end=None):
        e = None if end is None else self.base + end
        r = self.v.find(sub, self.base + start, e)
        return -1 if r == -1 else r - self.base


def iter_archive_psos(rpf: str, start: int = 0, end: int = 0) -> Iterator[Tuple[int, bytes]]:
    """(absolute offset, raw) for every PSO found by pso_decode's scanner in [start, end)."""
    if start <= 0 and end <= 0:
        yield from pso_decode.iter_rpf_psos(rpf, 0, 0)
    else:
        yield from _iter_range(rpf, max(0, start), end)


def _iter_range(rpf: str, start: int, end: int) -> Iterator[Tuple[int, bytes]]:
    with stream_scan.FileView.open_path(rpf, end if end > 0 else 0) as view:
        for off, raw in pso_decode.iter_psos_in(_Window(view, start)):
            yield start + off, raw


def iter_legacy(items: Iterable[Tuple[int, bytes]]) -> Iterator[Tuple[int, bytes]]:
    for off, raw in items:
        if is_legacy_sections(m for m, _ in pso_decode.pso_section_walk(raw)):
            yield off, raw


# ---------------------------------------------------------------------------
# Hash names (optional)
# ---------------------------------------------------------------------------

def load_names(cache: Optional[str]):
    """HashDatabase with the standard vocab plus the hash_resolver cache (if present). No harvesting."""
    import hash_resolver
    db = hash_resolver.HashDatabase()
    db.load_standard_vocab()
    path = cache or hash_resolver.default_cache_path()
    if os.path.isfile(path):
        db.load_cache(path, index_64=False)
    return db


def _name(db, h: int) -> str:
    if db is None:
        return h32(h)
    r = db.resolve_any32(h)
    return f"{h32(h)}({r[0]})" if r else h32(h)


# ---------------------------------------------------------------------------
# Summaries
# ---------------------------------------------------------------------------

def summary_row(off: int, info: Dict[str, Any]) -> Dict[str, Any]:
    ps = info["psch"]
    return {
        "offset": f"0x{off:08X}",
        "size": info["total_size"],
        "sections": {s["magic"]: s["size"] for s in info["sections"]},
        "pmap_blocks": info["pmap"]["count"],
        "root_id": info["pmap"]["root_id"],
        "psch_entries": ps["count"],
        "structs": len(ps["structs"]),
        "enums": len(ps["enums"]),
        "members": sum(len(s["members"]) for s in ps["structs"]),
        "enum_values": sum(len(e["values"]) for e in ps["enums"]),
        "psig": info["psig"]["count"],
        "stns_namespaces": [f"0x{b['ns_id']:04X}:{b['size']}" for b in info["stns"]["namespaces"]],
        "checks_failed": [k for k, v in info["checks"].items() if not v],
    }


def cmd_scan(args: argparse.Namespace) -> int:
    rows = []
    errors = []
    for off, raw in iter_legacy(iter_archive_psos(args.rpf, args.start, args.end)):
        try:
            info = parse_legacy_pso(raw)
        except Exception as e:  # report, keep scanning
            errors.append({"offset": f"0x{off:08X}", "error": str(e)})
            if not args.json:
                print(f"@ 0x{off:08X}  ERROR {e}")
            continue
        r = summary_row(off, info)
        rows.append(r)
        if not args.json:
            secs = " ".join(f"{m}={s}" for m, s in r["sections"].items())
            print(f"[{len(rows):3d}] @ {r['offset']}  {r['size']:6d}B  {secs}  | pmap={r['pmap_blocks']} root={r['root_id']} "
                  f"psch={r['psch_entries']} (structs={r['structs']} members={r['members']} enums={r['enums']} "
                  f"values={r['enum_values']}) psig={r['psig']} stns=[{','.join(r['stns_namespaces'])}]"
                  + (f"  FAILED: {','.join(r['checks_failed'])}" if r["checks_failed"] else ""))
    if args.json:
        print(json.dumps({"count": len(rows), "errors": errors, "psos": rows}, indent=2))
    else:
        layouts = Counter(",".join(r["sections"]) for r in rows)
        print(f"\nFound {len(rows)} legacy PSCH-layout PSO(s) in {args.rpf}"
              + (f" ({len(errors)} parse error(s))" if errors else "") + ".")
        for lay, n in layouts.most_common():
            print(f"  {n:4d}  {lay}")
        ranges: Dict[str, List[int]] = {}
        for r in rows:
            for m, sz in list(r["sections"].items()) + [("total", r["size"])]:
                ranges.setdefault(m, []).append(sz)
        print("Size ranges in bytes (section sizes include the 8-byte header): "
              + ", ".join(f"{m} {min(v)}..{max(v)} (n={len(v)})" for m, v in ranges.items()))
        print("PMAP block counts: " + ", ".join(f"{k}={v}" for k, v in sorted(Counter(r["pmap_blocks"] for r in rows).items())))
        print("PSCH entry counts: " + ", ".join(f"{k}={v}" for k, v in sorted(Counter(r["psch_entries"] for r in rows).items())))
        if rows:
            print(f"Offsets: {rows[0]['offset']}..{rows[-1]['offset']}")
    return 0


def _load_one(args: argparse.Namespace) -> bytes:
    off = int(args.offset, 0) if args.offset is not None else None
    raw = pso_decode.load_pso_input(args.input, off)
    secs = pso_decode.pso_section_walk(raw)
    return raw[: sum(s for _, s in secs)]  # drop bytes past the last section (e.g. next stream)


def cmd_inspect(args: argparse.Namespace) -> int:
    raw = _load_one(args)
    info = parse_legacy_pso(raw)
    db = load_names(args.cache) if args.names else None
    if args.json:
        out = dict(info)
        out["stns"] = {k: v for k, v in info["stns"].items() if k != "namespaces"}
        out["stns"]["namespaces"] = [{"ns_id": f"0x{b['ns_id']:04X}", "size": b["size"]} for b in info["stns"]["namespaces"]]
        print(json.dumps(out, indent=2, default=str))
        return 0
    pm, ps, sg, st = info["pmap"], info["psch"], info["psig"], info["stns"]
    print(f"Legacy PSO  total={info['total_size']}B")
    print("Sections: " + ", ".join(f"{s['magic']}({s['size']}B @0x{s['offset']:X})" for s in info["sections"]))
    print(f"PMAP: {pm['count']} block(s), root_id={pm['root_id']}")
    for e in pm["entries"]:
        print(f"  [{e['index']:2d}] {_name(db, e['name_hash'])}  PSIN+0x{e['offset']:X}  {e['size']}B")
    print(f"PSCH: {ps['count']} entries = {len(ps['structs'])} structs "
          f"({sum(len(s['members']) for s in ps['structs'])} members), "
          f"{len(ps['enums'])} enums ({sum(len(e['values']) for e in ps['enums'])} values)")
    for s in ps["structs"]:
        print(f"  struct {_name(db, s['name_hash'])}  size={s['size']}  members={len(s['members'])}")
        if args.members:
            for m in s["members"]:
                print(f"    [{m['index']:2d}] +0x{m['offset']:03X}  {_name(db, m['name_hash'])}  "
                      f"type=0x{m['type']:02X}/0x{m['sub_type']:02X}  ref=0x{m['ref']:X}")
    for e in ps["enums"]:
        print(f"  enum   {_name(db, e['name_hash'])}  values={len(e['values'])}")
        if args.members:
            for v in e["values"]:
                print(f"    {v['value']:6d} = {_name(db, v['name_hash'])}")
    print(f"PSIG: {sg['count']} signature(s)")
    print(f"STNS: {st['count']} namespace(s): "
          + (", ".join(f"ns=0x{b['ns_id']:04X} {b['size']}B" for b in st["namespaces"]) or "-")
          + f"; {st['trailing']} pad byte(s)")
    for m, v in info["string_sections"].items():
        mt = (f"first {v['common_prefix']}B equal STNS ns 0x{v['stns_ns']:04X}" if v["stns_ns"] is not None
              else "no common prefix with any STNS blob")
        print(f"{m}: {v['size']}B (payload {v['payload']}B, {mt})")
    c = info["chks"]
    print(f"CHKS: total_size={c['total_size']} checksum={h32(c['checksum']) if c['checksum'] is not None else '-'} tag={c['tag']}")
    failed = [k for k, v in info["checks"].items() if not v]
    print(f"Checks: {len(info['checks']) - len(failed)}/{len(info['checks'])} passed" + (f"; FAILED: {','.join(failed)}" if failed else ""))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    n = 0
    errors = 0
    passed: Counter = Counter()
    names = None
    mtypes: Counter = Counter()
    psin_structs = Counter()
    root_hashes = Counter()
    ns_ids = Counter()
    sref = Counter()
    enum_unk = Counter()
    enum_unk_psos: set = set()
    anon_unk01 = Counter()
    uniq: Dict[str, set] = {"struct": set(), "enum": set(), "member": set(), "enum_value": set()}
    tot: Counter = Counter()
    text_blocks = [0, 0]  # PMAP blocks named 0x01: total, printable ASCII/NUL and NUL-terminated
    for off, raw in iter_legacy(iter_archive_psos(args.rpf, args.start, args.end)):
        n += 1
        try:
            info = parse_legacy_pso(raw)
        except Exception as e:
            errors += 1
            print(f"  @ 0x{off:08X}: ERROR {e}")
            continue
        if names is None:
            names = list(info["checks"])
        for k, v in info["checks"].items():
            if v:
                passed[k] += 1
            else:
                print(f"  @ 0x{off:08X}: check {k} failed")
        for s in info["psch"]["structs"]:
            for m in s["members"]:
                mtypes[(m["type"], m["sub_type"])] += 1
        pm = info["pmap"]
        if 1 <= pm["root_id"] <= len(pm["entries"]):
            root_hashes[pm["entries"][pm["root_id"] - 1]["name_hash"]] += 1
        sh = {s["name_hash"] for s in info["psch"]["structs"]}
        for e in pm["entries"]:
            psin_structs["struct" if e["name_hash"] in sh else ("small(<0x100)" if e["name_hash"] < 0x100 else "other")] += 1
        for b in info["stns"]["namespaces"]:
            ns_ids[b["ns_id"]] += 1
        sref.update(struct_ref_stats(info["psch"]["structs"]))
        tot["pmap_blocks"] += pm["count"]
        tot["psch_entries"] += info["psch"]["count"]
        tot["structs"] += len(info["psch"]["structs"])
        tot["members"] += sum(len(x["members"]) for x in info["psch"]["structs"])
        tot["enums"] += len(info["psch"]["enums"])
        tot["enum_values"] += sum(len(x["values"]) for x in info["psch"]["enums"])
        tot["psig"] += info["psig"]["count"]
        for st in info["psch"]["structs"]:
            uniq["struct"].add(st["name_hash"])
            uniq["member"].update(m["name_hash"] for m in st["members"] if m["name_hash"] != ANON_HASH)
        for en in info["psch"]["enums"]:
            uniq["enum"].add(en["name_hash"])
            uniq["enum_value"].update(v["name_hash"] for v in en["values"])
        psin_off = next(x["offset"] for x in info["sections"] if x["magic"] == "PSIN")
        for e in pm["entries"]:
            if e["name_hash"] == 0x01:
                blk = raw[psin_off + e["offset"] : psin_off + e["offset"] + e["size"]]
                text_blocks[0] += 1
                text_blocks[1] += bool(blk) and blk.endswith(bytes(1)) and all(c == 0 or 32 <= c < 127 for c in blk)
        for e in info["psch"]["enums"]:
            for v in e["values"]:
                enum_unk[f"0x{v['pad']:08X}"] += 1
                if v["pad"]:
                    enum_unk_psos.add(off)
        for st in info["psch"]["structs"]:
            anon_unk01[("anon" if st["name_hash"] == ANON_HASH else "named", st["unk_01"])] += 1
    ok_all = n - errors
    print(f"Legacy PSOs: {n} ({errors} parse error(s))")
    for k in names or []:
        print(f"  {passed[k]:4d}/{ok_all}  {k}")
    print("Totals: " + ", ".join(f"{k}={v}" for k, v in tot.items()))
    print("PMAP block names: " + ", ".join(f"{k}={v}" for k, v in sorted(psin_structs.items())))
    print(f"PMAP blocks named 0x01: {text_blocks[0]}, printable-ASCII and NUL-terminated: {text_blocks[1]}")
    print(f"Distinct root struct hashes: {len(root_hashes)} ("
          + ", ".join(f"{h32(h)}={c}" for h, c in sorted(root_hashes.items(), key=lambda kv: (-kv[1], kv[0]))) + ")")
    print("STNS namespace ids: " + ", ".join(f"0x{k:04X}={v}" for k, v in sorted(ns_ids.items())))
    print("Struct records by (name, unk_01): " + ", ".join(f"{k[0]}/{k[1]}={v}" for k, v in sorted(anon_unk01.items())))
    print("Enum value +0x04 field: " + ", ".join(f"{k}={v}" for k, v in sorted(enum_unk.items()))
          + "; non-zero in PSO(s): " + (", ".join(f"0x{o:08X}" for o in sorted(enum_unk_psos)) or "-"))
    print("0x0C member refs by (sub_type, kind): " + ", ".join(f"0x{k[0]:02X} {k[1]}={v}" for k, v in sorted(sref.items())))
    print("PSCH member (type/sub_type) histogram:")
    for (t, s), c in sorted(mtypes.items()):
        print(f"  0x{t:02X}/0x{s:02X}: {c}")
    if args.names:
        db = load_names(args.cache)
        print("Distinct hashes resolved via hash_resolver cache (atLiteralStringHash or atStringHash):")
        for k, hs in uniq.items():
            hit = sum(1 for h in hs if db.resolve_any32(h))
            print(f"  {k:10s} {hit}/{len(hs)}")
    bad = errors or any(passed[k] != ok_all for k in names or [])
    return 1 if bad or n == 0 else 0


def cmd_crosscheck(args: argparse.Namespace) -> int:
    """How pso_decode's RAGE 9 parser (used first by `pso_decode verify`) handles the legacy PSOs."""
    total = legacy = 0
    by: Counter = Counter()
    for _off, raw in iter_archive_psos(args.rpf, args.start, args.end):
        total += 1
        is_leg = is_legacy_sections(m for m, _ in pso_decode.pso_section_walk(raw))
        legacy += is_leg
        try:
            pso_decode.parse_pso_bytes(raw)
            kind = "parse OK"
        except Exception as e:
            kind = pso_decode.pso_error_kind(e)
        by[("legacy" if is_leg else "rage9", kind)] += 1
    print(f"PSOs found by pso_decode.iter_rpf_psos: {total} (legacy PSCH layout: {legacy})")
    for (grp, kind), n in sorted(by.items(), key=lambda kv: (kv[0][0], -kv[1], kv[0][1])):
        print(f"  {grp:6s} {n:5d}  {kind}")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _int0(s: str) -> int:
    return int(s, 0)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Header-level inspector for legacy PSCH-layout PSOs "
                                 "(PSIN/PMAP/PSCH/PSIG/STNS/CHKS) that pso_decode.py does not parse")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    arch_help = gta6_paths.archive_help(DEFAULT_REL, "RPF9 archive")

    def range_args(p):
        p.add_argument("rpf", nargs="?", help=arch_help)
        p.add_argument("--start", type=_int0, default=0, help="First archive byte to scan (hex ok; default 0)")
        p.add_argument("--end", type=_int0, default=0, help="Stop scanning at this byte (0 = end of archive)")
        gta6_paths.add_game_dir_arg(p, suppress=True)

    p = sub.add_parser("scan", help="List legacy PSOs with section sizes and table counts")
    range_args(p)
    p.add_argument("--json", action="store_true", help="JSON output {count, errors, psos}")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("inspect", help="Describe one legacy PSO's sections and schema tables")
    p.add_argument("input", nargs="?", help=f"Standalone PSO file or RPF9 archive (default with --offset: <game-dir>\\{DEFAULT_REL})")
    p.add_argument("--offset", help="Byte offset of the PSO's zlib stream inside the archive (hex ok)")
    p.add_argument("--members", action="store_true", help="Also list struct members and enum values")
    p.add_argument("--names", action="store_true", help="Resolve hashes via hash_resolver's cache (no harvesting)")
    p.add_argument("--cache", help="hash_resolver cache path (default: hash_resolver's default cache)")
    p.add_argument("--json", action="store_true", help="JSON output")
    gta6_paths.add_game_dir_arg(p, suppress=True)
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("verify", help="Run the layout checks over every legacy PSO; exit 1 if any fails")
    range_args(p)
    p.add_argument("--names", action="store_true", help="Also report how many schema hashes hash_resolver's cache resolves")
    p.add_argument("--cache", help="hash_resolver cache path (default: hash_resolver's default cache)")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("crosscheck", help="Tally pso_decode.parse_pso_bytes results for legacy vs RAGE 9 PSOs")
    range_args(p)
    p.set_defaults(func=cmd_crosscheck)

    args = ap.parse_args(argv)
    gd = args.game_dir
    if args.cmd in ("scan", "verify", "crosscheck"):
        args.rpf = gta6_paths.resolve_archive(args.rpf, gd, DEFAULT_REL)
    elif args.cmd == "inspect":
        if not args.input and args.offset is None:
            ap.error("inspect: give an input file, or --offset into <game-dir>\\" + DEFAULT_REL)
        args.input = gta6_paths.resolve_archive(args.input, gd, DEFAULT_REL)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
