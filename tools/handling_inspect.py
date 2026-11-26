#!/usr/bin/env python3
"""
GTA VI (RAGE 9) modular vehicle handling PSO inspector.

The handling catalog is one PSIN PSO inside data.rpf (default offset 0x1C35B000,
see docs/vehicle_shatter_and_tuning.md section 4). Its root (struct 0xC182020B)
holds an atArray of 72-byte records (struct 0x90779A14). Each record has:

    +0x08  ATFINALHASHSTRING  member 0x93DB5464  key    = joaat_lower(model name)
    +0x0C  ATFINALHASHSTRING  member 0x49A01A86  parent = key of another record (0 = none)
    +0x10  ARRAY_ATVECTOR     member 0x41C8DEC7  HandlingData = psoStructId pointers to
                                                 modular "component" structs

Member offsets are read from the PSO schema (LSCH), not hard-coded. Every
component struct is decoded from its own schema: inline STRUCT members and
arrays of structs (e.g. the Suspension array inside 0xC746F5ED, or the
FlyingHandling struct inline in 0xF162038F) are flattened into "leaves".

Subcommands
-----------
  components   component struct hashes, label, size, member count, carrier counts
               (top-level, plus every nested struct reached inside them)
  dump         every component and leaf of one vehicle (--model NAME | --hash 0x.. | --index N)
  stats        count/min/max/median/distinct of one field over all records
  diff         leaves that differ between two vehicles
  export-csv   per-record table of one component (or nested struct) under --out
  layouts      validate tools/handling_layouts/*.json (offline; checks schema too when
               the PSO can be read)

Field specs (stats / export-csv)
--------------------------------
  --field COMPONENT.FIELD
     COMPONENT = layout label (e.g. BasePhysics, Suspension), or struct hash 0xXXXXXXXX.
                 Nested structs (Suspension, FlyingHandling, ...) are valid components:
                 they are matched wherever they occur.
     FIELD     = member name (layout or hash_resolver), member hash 0xXXXXXXXX, or
                 +0xNN (offset inside COMPONENT; for a top-level component also the
                 absolute offset of a leaf inside an inline sub-struct).
  Vector leaves are reported per lane (x, y, z, w); add .x/.y/.z/.w to pick a lane.

Inheritance
-----------
Records with a non-zero parent key carry only some components. --inherit (dump,
stats, diff, export-csv) merges the parent chain: a component of struct S on the
child replaces the parent's component S, other parent components are added.
**Hypothesis:** this is how the game resolves parents; it is not verified against
runtime memory.

Layout JSON format (tools/handling_layouts/<component>.json)
-------------------------------------------------------------
    {
      "format": 1,
      "component": "BasePhysics",           # label shown by the tool
      "struct_hash": "0xB4E0F8B0",          # PSO struct name hash this file describes
      "size": 208,                          # informational; checked against schema
      "hash_variant": "joaat_lit",          # member hashes are atLiteralStringHash
      "fields": {
        "0x23762435": {                     # key: member name hash, or "+0xNN" for an
          "offset": "0x08",                 #      anonymous member / offset-only guess
          "name": "fMass",
          "type": "FLOAT",                  # PSO type name (pso_decode.PSO_TYPES)
          "status": "confirmed",            # confirmed | hypothesis
          "note": "free text"
        }
      }
    }

"confirmed" is only valid when joaat_lit(name) == key (the schema member hash);
the tool downgrades anything else to hypothesis and `layouts` reports it.
Names not in a layout fall back to hash_resolver (atLiteralStringHash match =
confirmed). Struct names in this PSO do not resolve; component labels come
from the layout files.

Stdlib only. Read-only against the game directory.
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import statistics
import struct
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402
import hash_resolver as hr  # noqa: E402
import pso_decode as pd  # noqa: E402

TOOL = "handling_inspect"
DEFAULT_REL = "data.rpf"
HANDLING_OFFSET = 0x1C35B000
RECORD_STRUCT = 0x90779A14
M_KEY = 0x93DB5464
M_PARENT = 0x49A01A86
M_COMPONENTS = 0x41C8DEC7  # "HandlingData" (joaat_lit)
LAYOUT_DIR = os.path.join(_THIS_DIR, "handling_layouts")
LAYOUT_FORMAT = 1
MAX_DEPTH = 8

_ARRAY_TYPES = (0x50, 0x52, 0x53, 0x54, 0x5C)
_VEC_TYPES = (0x30, 0x31, 0x32, 0x33, 0x34)
_LANES = "xyzw"


# ---------------------------------------------------------------------------
# PSO loading
# ---------------------------------------------------------------------------

def load_pso(data_rpf: str, offset: int = HANDLING_OFFSET) -> pd.PsoFile:
    """Read a bounded window at `offset` and reassemble the PSIN PSO (never reads the whole archive)."""
    with open(data_rpf, "rb") as f:
        f.seek(offset)
        chunk = f.read(pd.PSO_ZLIB_WINDOW)
    pso, _ = hr.reassemble_pso_at(chunk, 0)
    if pso is None:
        raise RuntimeError(f"no PSIN PSO at {data_rpf} @ 0x{offset:X}")
    return pso


# ---------------------------------------------------------------------------
# Catalog (records + component pointers)
# ---------------------------------------------------------------------------

@dataclass
class Component:
    struct_hash: int
    block_id: int
    offset: int


@dataclass
class Record:
    index: int
    key: int
    parent: int
    components: List[Component] = field(default_factory=list)


def _member_by_hash(sd: pd.PsoStructDef, name_hash: int) -> pd.PsoMemberDef:
    for m in sd.members:
        if m.name_hash == name_hash:
            return m
    raise KeyError(f"struct {pd.h32(sd.name_hash)} has no member {pd.h32(name_hash)}")


class Catalog:
    """All handling records of one PSO, with schema-driven member decoding."""

    def __init__(self, pso: pd.PsoFile, record_struct: int = RECORD_STRUCT) -> None:
        self.pso = pso
        self.decoder = pd.PsoDecoder(pso)
        sd = pso.structs.get(record_struct)
        if sd is None:
            raise RuntimeError(f"record struct {pd.h32(record_struct)} not in schema")
        self.record_sd = sd
        self.m_key = _member_by_hash(sd, M_KEY)
        self.m_parent = _member_by_hash(sd, M_PARENT)
        self.m_comp = _member_by_hash(sd, M_COMPONENTS)
        self.record_blocks = sorted(b.block_id for b in pso.blocks.values() if b.struct_hash == record_struct)
        self.records: List[Record] = []
        for bid in self.record_blocks:
            blk = pso.blocks[bid]
            for i in range(blk.size // sd.size):
                self.records.append(self._parse_record(blk.data, i * sd.size, len(self.records)))
        self.by_key: Dict[int, List[Record]] = defaultdict(list)
        for r in self.records:
            self.by_key[r.key].append(r)

    def _parse_record(self, buf: bytes, base: int, index: int) -> Record:
        key = struct.unpack_from("<I", buf, base + self.m_key.offset)[0]
        parent = struct.unpack_from("<I", buf, base + self.m_parent.offset)[0]
        rec = Record(index, key, parent)
        count, _cap, sid = struct.unpack_from("<IIQ", buf, base + self.m_comp.offset)
        if count and sid:
            abid, aoff = pd.decode_struct_id(sid)
            arr = self.pso.blocks[abid].data
            for j in range(count):
                psid = struct.unpack_from("<Q", arr, aoff + j * 8)[0]
                if not psid:
                    continue
                cbid, coff = pd.decode_struct_id(psid)
                rec.components.append(Component(self.pso.blocks[cbid].struct_hash, cbid, coff))
        return rec

    # -- record selection ---------------------------------------------------

    def find(self, key: int) -> List[Record]:
        return list(self.by_key.get(key, []))

    def effective_components(self, rec: Record) -> List[Tuple[Component, Record]]:
        """Own components first, then parent-chain components whose struct hash is not yet present."""
        out: List[Tuple[Component, Record]] = []
        seen_structs = set()
        seen_keys = set()
        cur: Optional[Record] = rec
        while cur is not None and cur.key not in seen_keys:
            seen_keys.add(cur.key)
            for c in cur.components:
                if c.struct_hash not in seen_structs:
                    seen_structs.add(c.struct_hash)
                    out.append((c, cur))
            nxt = self.by_key.get(cur.parent) if cur.parent else None
            cur = nxt[0] if nxt else None
        return out

    def components_of(self, rec: Record, inherit: bool) -> List[Tuple[Component, Record]]:
        if inherit:
            return self.effective_components(rec)
        return [(c, rec) for c in rec.components]

    def component_struct(self, comp: Component) -> pd.PsoStructDef:
        return self.pso.structs[comp.struct_hash]

    def component_buf(self, comp: Component) -> bytes:
        return self.pso.blocks[comp.block_id].data


# ---------------------------------------------------------------------------
# Flattening a component into leaves
# ---------------------------------------------------------------------------

@dataclass
class Leaf:
    top_hash: int                  # top-level component struct hash
    container_hash: int            # struct that directly declares the member
    member: pd.PsoMemberDef
    local_offset: int              # offset inside container struct
    abs_offset: Optional[int]      # offset inside top-level component (None: out-of-line array element)
    path: Tuple[Tuple[int, int, Optional[int]], ...]  # ((container_hash, member_index, elem_index|None), ...)
    buf: bytes = field(repr=False, default=b"")
    pos: int = 0                   # byte position of the member value in buf
    value: Any = None


def _helper_indices(sd: pd.PsoStructDef) -> set:
    refs = set()
    for m in sd.members:
        if m.type_id in _ARRAY_TYPES:
            refs.add(m.flags)
        elif m.type_id in (0x71, 0x73, 0x75):
            refs.add(m.referent_hash & 0xFFFF)
            refs.add((m.referent_hash >> 16) & 0xFFFF)
        elif m.type_id in (0x76, 0x77):
            refs.add(m.referent_hash & 0xFFFF)
    return refs


def _array_elements(dec: pd.PsoDecoder, sd: pd.PsoStructDef, mem: pd.PsoMemberDef,
                    buf: bytes, off: int) -> Tuple[Optional[pd.PsoMemberDef], List[Tuple[bytes, int, bool]]]:
    """Return (element member, [(buf, pos, inline)]) for an array member; elements may live in another block."""
    t = mem.type_id
    elem = sd.members[mem.flags] if mem.flags < len(sd.members) else None
    if elem is None:
        return None, []
    esz = dec.member_size(sd, elem)
    if t == 0x50:
        return elem, [(buf, off + i * esz, True) for i in range(mem.referent_hash)]
    if t == 0x53:
        cnt = struct.unpack_from("<I", buf, off + mem.referent_hash * esz)[0]
        return elem, [(buf, off + i * esz, True) for i in range(min(cnt, mem.referent_hash))]
    if t == 0x54:
        _cap, cnt = struct.unpack_from("<II", buf, off)
        return elem, [(buf, off + 8 + i * esz, True) for i in range(min(cnt, mem.referent_hash))]
    if t == 0x52:
        sid, cnt, _cap = struct.unpack_from("<QHH", buf, off)
    else:  # 0x5C
        cnt, _cap, sid = struct.unpack_from("<IIQ", buf, off)
    if not cnt or not sid or not esz:
        return elem, []
    bid, boff = pd.decode_struct_id(sid)
    blk = dec.pso.blocks.get(bid)
    if blk is None:
        return elem, []
    return elem, [(blk.data, boff + i * esz, False) for i in range(cnt)]


def flatten_struct(dec: pd.PsoDecoder, sd: pd.PsoStructDef, buf: bytes, base: int, top_hash: int,
                   abs_base: Optional[int], path: Tuple = (), depth: int = 0) -> List[Leaf]:
    """Flatten struct `sd` at buf[base:] into leaves (recursing into inline structs and arrays of structs)."""
    out: List[Leaf] = []
    if depth > MAX_DEPTH or base + sd.size > len(buf):
        return out
    helpers = _helper_indices(sd)
    pso = dec.pso
    for m in sd.members:
        if m.index in helpers and m.name_hash == pd.ANON_MEMBER_HASH:
            continue
        pos = base + m.offset
        absoff = None if abs_base is None else abs_base + m.offset
        if m.type_id == 0x05:  # inline STRUCT
            sub = pso.structs.get(m.referent_hash)
            if sub is not None:
                out += flatten_struct(dec, sub, buf, pos, top_hash, absoff, path + ((sd.name_hash, m.index, None),), depth + 1)
                continue
        if m.type_id == 0x07:  # POINTER64 to a struct
            sid = struct.unpack_from("<Q", buf, pos)[0]
            if sid:
                bid, boff = pd.decode_struct_id(sid)
                blk = pso.blocks.get(bid)
                sub = pso.structs.get(blk.struct_hash) if blk else None
                if sub is not None:
                    out += flatten_struct(dec, sub, blk.data, boff, top_hash, None,
                                          path + ((sd.name_hash, m.index, None),), depth + 1)
                    continue
        if m.type_id in _ARRAY_TYPES:
            elem, items = _array_elements(dec, sd, m, buf, pos)
            if elem is not None and elem.type_id in (0x05, 0x07) and items:
                for i, (ebuf, epos, inline) in enumerate(items):
                    if elem.type_id == 0x05:
                        sub = pso.structs.get(elem.referent_hash)
                        sbuf, sbase = ebuf, epos
                    else:
                        sid = struct.unpack_from("<Q", ebuf, epos)[0]
                        if not sid:
                            continue
                        bid, sbase = pd.decode_struct_id(sid)
                        blk = pso.blocks.get(bid)
                        sub = pso.structs.get(blk.struct_hash) if blk else None
                        sbuf = blk.data if blk else b""
                        inline = False
                    if sub is None:
                        continue
                    eabs = (absoff + (epos - pos)) if (inline and absoff is not None) else None
                    out += flatten_struct(dec, sub, sbuf, sbase, top_hash, eabs,
                                          path + ((sd.name_hash, m.index, i),), depth + 1)
                continue
        try:
            val = dec.decode_member(sd, m, buf, pos, depth + 1)
        except Exception as exc:  # malformed member: keep going, report inline
            val = {"__error__": str(exc)}
        out.append(Leaf(top_hash, sd.name_hash, m, m.offset, absoff, path + ((sd.name_hash, m.index, None),),
                        buf, pos, val))
    return out


def flatten_component(cat: Catalog, comp: Component) -> List[Leaf]:
    sd = cat.component_struct(comp)
    return flatten_struct(cat.decoder, sd, cat.component_buf(comp), comp.offset, comp.struct_hash, 0)


# ---------------------------------------------------------------------------
# Names: layouts + hash_resolver
# ---------------------------------------------------------------------------

def _parse_int(s: Any) -> int:
    return int(s, 0) if isinstance(s, str) else int(s)


def validate_layout(doc: Dict[str, Any], fname: str = "<layout>",
                    pso: Optional[pd.PsoFile] = None) -> List[str]:
    """Return a list of problems in one layout document (empty = OK)."""
    errs: List[str] = []
    if doc.get("format") != LAYOUT_FORMAT:
        errs.append(f"{fname}: format must be {LAYOUT_FORMAT}")
    try:
        sh = _parse_int(doc.get("struct_hash"))
    except (TypeError, ValueError):
        errs.append(f"{fname}: bad struct_hash {doc.get('struct_hash')!r}")
        return errs
    if not isinstance(doc.get("component"), str) or not doc.get("component"):
        errs.append(f"{fname}: missing component label")
    fields = doc.get("fields")
    if not isinstance(fields, dict):
        errs.append(f"{fname}: fields must be an object")
        return errs
    sd = pso.structs.get(sh) if pso is not None else None
    if pso is not None and sd is None:
        errs.append(f"{fname}: struct {pd.h32(sh)} not in PSO schema")
    if sd is not None and "size" in doc and doc["size"] != sd.size:
        errs.append(f"{fname}: size {doc['size']} != schema {sd.size}")
    for key, ent in fields.items():
        where = f"{fname}:{key}"
        if not isinstance(ent, dict) or not isinstance(ent.get("name"), str):
            errs.append(f"{where}: entry needs a name")
            continue
        st = ent.get("status")
        if st not in ("confirmed", "hypothesis"):
            errs.append(f"{where}: status must be confirmed|hypothesis")
        is_off = key.startswith("+")
        try:
            kval = int(key[1:], 0) if is_off else int(key, 0)
        except ValueError:
            errs.append(f"{where}: key must be 0xHASH or +0xOFFSET")
            continue
        if st == "confirmed" and (is_off or hr.joaat_lit(ent["name"]) != kval):
            errs.append(f"{where}: 'confirmed' but joaat_lit({ent['name']!r}) = "
                        f"{pd.h32(hr.joaat_lit(ent['name']))} != key")
        if sd is not None:
            if is_off:
                mem = next((m for m in sd.members if m.offset == kval and m.name_hash != pd.ANON_MEMBER_HASH), None)
            else:
                mem = next((m for m in sd.members if m.name_hash == kval), None)
            if mem is None:
                errs.append(f"{where}: no such member in schema {pd.h32(sh)}")
                continue
            if "offset" in ent and _parse_int(ent["offset"]) != mem.offset:
                errs.append(f"{where}: offset {ent['offset']} != schema 0x{mem.offset:X}")
            if "type" in ent and ent["type"] != mem.type_name:
                errs.append(f"{where}: type {ent['type']} != schema {mem.type_name}")
    return errs


def load_layouts(layout_dir: str = LAYOUT_DIR) -> Dict[int, Dict[str, Any]]:
    """struct_hash -> layout document (with parsed 'by_hash' / 'by_offset' indexes)."""
    out: Dict[int, Dict[str, Any]] = {}
    for path in sorted(glob.glob(os.path.join(layout_dir, "*.json"))):
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        doc["_file"] = os.path.basename(path)
        sh = _parse_int(doc["struct_hash"])
        by_hash, by_off = {}, {}
        for key, ent in doc.get("fields", {}).items():
            if key.startswith("+"):
                by_off[int(key[1:], 0)] = ent
            else:
                by_hash[int(key, 0)] = ent
        doc["by_hash"], doc["by_offset"] = by_hash, by_off
        out[sh] = doc
    return out


class Namer:
    """Resolve component labels and member names (layout first, then hash_resolver)."""

    def __init__(self, layouts: Dict[int, Dict[str, Any]], db: Optional[hr.HashDatabase] = None) -> None:
        self.layouts = layouts
        self.db = db
        self.label_to_hash = {d["component"].lower(): sh for sh, d in layouts.items()}

    def component_label(self, sh: int) -> str:
        if sh in self.layouts:
            return self.layouts[sh]["component"]
        if self.db is not None:
            r = self.db.resolve_lit32(sh)
            if r:
                return r
        return pd.h32(sh)

    def parse_component(self, spec: str) -> int:
        s = spec.strip()
        if s.lower() in self.label_to_hash:
            return self.label_to_hash[s.lower()]
        try:
            return int(s, 16)
        except ValueError:
            raise SystemExit(f"error: unknown component {spec!r} (use a layout label or 0xHASH)")

    def member_name(self, container: int, mem: pd.PsoMemberDef) -> Tuple[Optional[str], str, str]:
        """(name, status, source). status: confirmed | hypothesis | unknown."""
        lay = self.layouts.get(container)
        ent = None
        if lay is not None:
            if mem.name_hash != pd.ANON_MEMBER_HASH:
                ent = lay["by_hash"].get(mem.name_hash)
            if ent is None:
                ent = lay["by_offset"].get(mem.offset)
        if ent is not None:
            st = ent.get("status", "hypothesis")
            if st == "confirmed" and hr.joaat_lit(ent["name"]) != mem.name_hash:
                st = "hypothesis"
            return ent["name"], st, "layout"
        if self.db is not None and mem.name_hash != pd.ANON_MEMBER_HASH:
            n = self.db.resolve_lit32(mem.name_hash)
            if n:
                return n, "confirmed", "resolver"
            n = self.db.resolve_low32(mem.name_hash)
            if n:
                return n, "hypothesis", "resolver(atStringHash)"
        return None, "unknown", ""

    def seg_name(self, container: int, mem: pd.PsoMemberDef) -> str:
        n, _, _ = self.member_name(container, mem)
        return n or pd.h32(mem.name_hash)

    def model_name(self, key: int) -> str:
        if self.db is not None:
            n = self.db.resolve_low32(key)
            if n:
                return n
        return pd.h32(key)


def path_label(namer: Namer, pso: pd.PsoFile, path: Iterable[Tuple[int, int, Optional[int]]]) -> str:
    """Dotted label for a leaf path, e.g. fSteeringLock, 0xE43AEF0E.0xABCD1234, 0xF6E2B1C9[1].fAntiRollBarForce."""
    segs = []
    for container, midx, eidx in path:
        mem = pso.structs[container].members[midx]
        name = f"+0x{mem.offset:X}" if mem.name_hash == pd.ANON_MEMBER_HASH else namer.seg_name(container, mem)
        segs.append(name + (f"[{eidx}]" if eidx is not None else ""))
    return ".".join(segs)


def leaf_label(namer: Namer, leaf: Leaf, pso: pd.PsoFile) -> str:
    return path_label(namer, pso, leaf.path)


# ---------------------------------------------------------------------------
# Value formatting
# ---------------------------------------------------------------------------

def raw_bitset_hex(leaf: Leaf) -> Optional[str]:
    t = leaf.member.type_id
    wb = pd._BITSET_WORD_BITS.get(t)
    if wb is None:
        return None
    nbits = leaf.member.flags if leaf.member.flags > 0 else wb
    nwords = (nbits + wb - 1) // wb
    fmt = {8: "B", 16: "H", 32: "I", 64: "Q"}[wb]
    words = struct.unpack_from(f"<{nwords}{fmt}", leaf.buf, leaf.pos)
    return " ".join(f"0x{w:0{wb // 4}X}" for w in words)


def format_value(leaf: Leaf) -> str:
    v = leaf.value
    t = leaf.member.type_id
    if t in pd._BITSET_WORD_BITS:
        return f"{raw_bitset_hex(leaf)} bits={v}"
    if t == 0x21:
        return f"{v:g}"
    if t in _VEC_TYPES:
        return "(" + ", ".join(f"{x:g}" for x in v) + ")"
    if isinstance(v, dict) and "hash32" in v:
        return f"{v['hash32']} ns={v['ns']}"
    if isinstance(v, (list, dict)):
        s = json.dumps(v)
        return s if len(s) <= 120 else s[:117] + "..."
    return str(v)


def numeric_lanes(leaf: Leaf) -> Dict[str, float]:
    """Scalar views of a leaf for statistics: {'': v} or {'x':..,'y':..} or {} if non-numeric."""
    v = leaf.value
    t = leaf.member.type_id
    if t in pd._BITSET_WORD_BITS:
        words = raw_bitset_hex(leaf)
        return {"": float(int(words.split()[0], 16))} if words else {}
    if isinstance(v, bool):
        return {"": float(v)}
    if isinstance(v, (int, float)):
        return {"": float(v)}
    if isinstance(v, dict) and "value" in v and isinstance(v["value"], int):  # enum
        return {"": float(v["value"])}
    if t in _VEC_TYPES and isinstance(v, list):
        return {_LANES[i]: float(x) for i, x in enumerate(v)}
    return {}


def hashable_value(leaf: Leaf) -> str:
    """Canonical string for distinct counting / diffing."""
    if leaf.member.type_id in pd._BITSET_WORD_BITS:
        return raw_bitset_hex(leaf) or ""
    return json.dumps(leaf.value, sort_keys=True)


# ---------------------------------------------------------------------------
# Field matching
# ---------------------------------------------------------------------------

@dataclass
class FieldSpec:
    component: int
    field: str
    lane: Optional[str] = None


def parse_field_spec(namer: Namer, spec: str) -> FieldSpec:
    if "." not in spec:
        raise SystemExit("error: --field must be COMPONENT.FIELD (e.g. BasePhysics.fMass or 0xB4E0F8B0.+0x08)")
    comp, rest = spec.split(".", 1)
    lane = None
    if "." in rest and rest.rsplit(".", 1)[1].lower() in _LANES:
        rest, lane = rest.rsplit(".", 1)
        lane = lane.lower()
    return FieldSpec(namer.parse_component(comp), rest, lane)


def leaf_matches(namer: Namer, pso: pd.PsoFile, leaf: Leaf, fs: FieldSpec) -> bool:
    f = fs.field.strip()
    fl = f.lower()
    is_off = f.startswith("+")
    off = int(f[1:], 16) if is_off else None
    is_hash = fl.startswith("0x") and not is_off
    h = int(f, 16) if is_hash else None
    # (a) direct member of the requested struct (any depth)
    if leaf.container_hash == fs.component:
        if is_off and leaf.local_offset == off:
            return True
        if is_hash and leaf.member.name_hash == h:
            return True
        if not is_off and not is_hash:
            n = namer.seg_name(leaf.container_hash, leaf.member)
            if n.lower() == fl:
                return True
    # (b) top-level component: absolute offset or full dotted label
    if leaf.top_hash == fs.component:
        if is_off and leaf.abs_offset == off and leaf.container_hash != fs.component:
            return True
        if not is_off and not is_hash and leaf_label(namer, leaf, pso).lower() == fl:
            return True
    return False


# ---------------------------------------------------------------------------
# Statistics helpers (pure)
# ---------------------------------------------------------------------------

def summarize(values: List[float]) -> Dict[str, Any]:
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "min": min(values),
        "max": max(values),
        "median": statistics.median(values),
        "distinct": len(set(values)),
    }


def diff_leaves(a: Dict[str, str], b: Dict[str, str]) -> List[Tuple[str, Optional[str], Optional[str]]]:
    """Keys whose values differ (or exist on one side only), sorted."""
    out = []
    for k in sorted(set(a) | set(b)):
        va, vb = a.get(k), b.get(k)
        if va != vb:
            out.append((k, va, vb))
    return out


# ---------------------------------------------------------------------------
# CLI plumbing
# ---------------------------------------------------------------------------

def _load_db(args: argparse.Namespace) -> Optional[hr.HashDatabase]:
    if getattr(args, "no_resolver", False):
        return None
    db = hr.HashDatabase()
    db.load_standard_vocab()
    cpath = args.cache or hr.default_cache_path()
    if os.path.isfile(cpath):
        db.load_cache(cpath, index_64=False)
    else:
        print(f"note: hash cache {cpath} not found; names from layouts + standard vocab only", file=sys.stderr)
    return db


def _setup(args: argparse.Namespace) -> Tuple[Catalog, Namer]:
    data_rpf = gta6_paths.resolve_archive(args.data_rpf, args.game_dir, DEFAULT_REL)
    pso = load_pso(data_rpf, int(str(args.offset), 0))
    cat = Catalog(pso)
    namer = Namer(load_layouts(args.layouts), _load_db(args))
    return cat, namer


def _select(cat: Catalog, namer: Namer, model: Optional[str], hsh: Optional[str],
            index: Optional[int]) -> List[Record]:
    if index is not None:
        if not 0 <= index < len(cat.records):
            raise SystemExit(f"error: --index out of range 0..{len(cat.records) - 1}")
        return [cat.records[index]]
    key = int(hsh, 16) if hsh else hr.joaat_lower(model or "")
    recs = cat.find(key)
    if not recs:
        raise SystemExit(f"error: no handling record for {model or hsh} (key {pd.h32(key)})")
    return recs


def _record_header(namer: Namer, rec: Record) -> str:
    par = f"{namer.model_name(rec.parent)} ({pd.h32(rec.parent)})" if rec.parent else "-"
    return (f"record #{rec.index}  key {pd.h32(rec.key)} = {namer.model_name(rec.key)}  parent {par}  "
            f"components {len(rec.components)}")


def _leaf_row(namer: Namer, pso: pd.PsoFile, lf: Leaf) -> Dict[str, Any]:
    name, status, src = namer.member_name(lf.container_hash, lf.member)
    return {
        "label": leaf_label(namer, lf, pso),
        "offset": None if lf.abs_offset is None else f"+0x{lf.abs_offset:X}",
        "container": pd.h32(lf.container_hash),
        "local_offset": f"+0x{lf.local_offset:X}",
        "type": lf.member.type_name,
        "member_hash": pd.h32(lf.member.name_hash),
        "name": name,
        "status": status,
        "source": src,
        "value": lf.value,
        "raw_bits": raw_bitset_hex(lf),
        "display": format_value(lf),
    }


def cmd_components(args: argparse.Namespace) -> int:
    cat, namer = _setup(args)
    pso = cat.pso
    keys = {r.key for r in cat.records}
    with_parent = sum(1 for r in cat.records if r.parent)
    print(f"records {len(cat.records)} (unique keys {len(keys)}) in block(s) {cat.record_blocks}; "
          f"with parent {with_parent}; parent present as record "
          f"{sum(1 for r in cat.records if r.parent and r.parent in cat.by_key)}")
    top: Counter = Counter()
    nested: Dict[int, set] = defaultdict(set)
    nested_in: Dict[int, set] = defaultdict(set)
    for r in cat.records:
        for sh in {c.struct_hash for c in r.components}:
            top[sh] += 1
        for c in r.components:
            for lf in flatten_component(cat, c):
                if lf.container_hash != c.struct_hash:
                    nested[lf.container_hash].add(r.index)
                    nested_in[lf.container_hash].add(c.struct_hash)
    rows = []
    for sh, n in top.most_common():
        sd = pso.structs[sh]
        rows.append({"struct_hash": pd.h32(sh), "label": namer.component_label(sh), "level": "top",
                     "size": sd.size, "members": len(sd.members), "records": n,
                     "named": sum(1 for m in sd.members if namer.member_name(sh, m)[0])})
    for sh in sorted(nested, key=lambda s: -len(nested[s])):
        sd = pso.structs[sh]
        rows.append({"struct_hash": pd.h32(sh), "label": namer.component_label(sh), "level": "nested",
                     "size": sd.size, "members": len(sd.members), "records": len(nested[sh]),
                     "named": sum(1 for m in sd.members if namer.member_name(sh, m)[0]),
                     "inside": [pd.h32(x) for x in sorted(nested_in[sh])]})
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    print(f"{'struct':<10} {'label':<20} {'level':<6} {'size':>5} {'mem':>4} {'named':>5} {'records':>7}  inside")
    for r in rows:
        print(f"{r['struct_hash']:<10} {r['label']:<20} {r['level']:<6} {r['size']:>5} {r['members']:>4} "
              f"{r['named']:>5} {r['records']:>7}  {','.join(r.get('inside', []))}")
    print(f"top-level component types {len(top)}; nested struct types {len(nested)}; "
          f"records with no components {sum(1 for r in cat.records if not r.components)}")
    src: Counter = Counter()
    total = 0
    for r in rows:
        sh = int(r["struct_hash"], 16)
        for m in pso.structs[sh].members:
            if m.name_hash == pd.ANON_MEMBER_HASH:
                continue
            total += 1
            name, status, source = namer.member_name(sh, m)
            src[f"{source or 'unnamed'}/{status}"] += 1
    print(f"named members (non-anonymous, all {len(rows)} structs): {total} total; "
          + ", ".join(f"{k} {v}" for k, v in sorted(src.items())))
    return 0


def cmd_dump(args: argparse.Namespace) -> int:
    cat, namer = _setup(args)
    out = []
    recs = _select(cat, namer, args.model, args.hash, args.index)
    for rec in recs:
        robj = {"index": rec.index, "key": pd.h32(rec.key), "model": namer.model_name(rec.key),
                "parent": pd.h32(rec.parent), "components": []}
        for comp, owner in cat.components_of(rec, args.inherit):
            sd = cat.component_struct(comp)
            leaves = [_leaf_row(namer, cat.pso, lf) for lf in flatten_component(cat, comp)]
            robj["components"].append({
                "struct_hash": pd.h32(comp.struct_hash), "label": namer.component_label(comp.struct_hash),
                "size": sd.size, "members": len(sd.members), "block": comp.block_id,
                "block_offset": comp.offset, "from_record": owner.index, "leaves": leaves})
        out.append(robj)
    if args.json:
        print(json.dumps(out, indent=2, default=str))
        return 0
    for robj, rec in zip(out, recs):
        print(_record_header(namer, rec))
        for c in robj["components"]:
            inh = "" if c["from_record"] == rec.index else f"  (inherited from #{c['from_record']})"
            print(f"\n  [{c['struct_hash']}] {c['label']}  size {c['size']}  members {c['members']}  "
                  f"block {c['block']} +0x{c['block_offset']:X}{inh}")
            for lf in c["leaves"]:
                off = lf["offset"] or f"{lf['container']}{lf['local_offset']}"
                st = {"confirmed": "C", "hypothesis": "H", "unknown": " "}[lf["status"]]
                print(f"    {off:>8}  {lf['type']:<18} {lf['member_hash']}  {st} {lf['label']:<40} {lf['display']}")
        print()
    return 0


def _collect(cat: Catalog, namer: Namer, fs: FieldSpec, inherit: bool):
    """Yield (record, lane, value, leaf) for every match of fs."""
    for rec in cat.records:
        for comp, _owner in cat.components_of(rec, inherit):
            for lf in flatten_component(cat, comp):
                if not leaf_matches(namer, cat.pso, lf, fs):
                    continue
                lanes = numeric_lanes(lf)
                if not lanes:
                    yield rec, None, None, lf
                for lane, v in lanes.items():
                    if fs.lane is None or lane == fs.lane:
                        yield rec, lane, v, lf


def cmd_stats(args: argparse.Namespace) -> int:
    cat, namer = _setup(args)
    fs = parse_field_spec(namer, args.field)
    by_lane: Dict[str, List[Tuple[float, Record]]] = defaultdict(list)
    nonnum: Counter = Counter()
    recs = set()
    labels = Counter()
    seen_leaves = set()
    for rec, lane, v, lf in _collect(cat, namer, fs, args.inherit):
        recs.add(rec.index)
        if (rec.index, lf.path) not in seen_leaves:
            seen_leaves.add((rec.index, lf.path))
            labels[leaf_label(namer, lf, cat.pso)] += 1
        if lane is None:
            nonnum[hashable_value(lf)] += 1
        else:
            by_lane[lane].append((v, rec))
    result: Dict[str, Any] = {"field": args.field, "component": pd.h32(fs.component),
                              "records": len(recs), "leaf_labels": dict(labels), "lanes": {}}
    for lane, vals in sorted(by_lane.items()):
        s = summarize([v for v, _ in vals])
        if args.top:
            srt = sorted(vals, key=lambda t: t[0])
            s["lowest"] = [(namer.model_name(r.key), v) for v, r in srt[: args.top]]
            s["highest"] = [(namer.model_name(r.key), v) for v, r in srt[::-1][: args.top]]
        result["lanes"][lane or "value"] = s
    if nonnum:
        result["non_numeric"] = {"count": sum(nonnum.values()), "distinct": len(nonnum),
                                 "most_common": nonnum.most_common(args.top or 5)}
    if args.json:
        print(json.dumps(result, indent=2, default=str))
        return 0
    if not recs:
        print(f"no records carry {args.field}")
        return 1
    print(f"field {args.field}  component {namer.component_label(fs.component)} ({pd.h32(fs.component)})  "
          f"records {len(recs)}{'  (inherit)' if args.inherit else ''}")
    for lbl, n in labels.most_common():
        print(f"  leaf {lbl}  x{n}")
    for lane, s in result["lanes"].items():
        print(f"  [{lane}] count {s['count']}  min {s['min']:g}  max {s['max']:g}  median {s['median']:g}  "
              f"distinct {s['distinct']}")
        for k in ("lowest", "highest"):
            if k in s:
                print(f"     {k}: " + ", ".join(f"{n}={v:g}" for n, v in s[k]))
    if nonnum:
        nn = result["non_numeric"]
        print(f"  non-numeric count {nn['count']}  distinct {nn['distinct']}")
        for v, n in nn["most_common"]:
            print(f"     {n:>5}  {v}")
    return 0


def _leaf_map(cat: Catalog, namer: Namer, rec: Record, inherit: bool) -> Dict[str, str]:
    out = {}
    for comp, _ in cat.components_of(rec, inherit):
        lab = namer.component_label(comp.struct_hash)
        for lf in flatten_component(cat, comp):
            out[f"{lab}.{leaf_label(namer, lf, cat.pso)}"] = format_value(lf)
    return out


def cmd_diff(args: argparse.Namespace) -> int:
    cat, namer = _setup(args)
    a, b = args.models
    ra = _select(cat, namer, a, a[2:] if a.lower().startswith("0x") else None, None)[0]
    rb = _select(cat, namer, b, b[2:] if b.lower().startswith("0x") else None, None)[0]
    ma, mb = _leaf_map(cat, namer, ra, args.inherit), _leaf_map(cat, namer, rb, args.inherit)
    diffs = diff_leaves(ma, mb)
    if args.json:
        print(json.dumps([{"field": k, a: va, b: vb} for k, va, vb in diffs], indent=2))
        return 0
    print("A: " + _record_header(namer, ra))
    print("B: " + _record_header(namer, rb))
    both = [d for d in diffs if d[1] is not None and d[2] is not None]
    only_a = [d for d in diffs if d[2] is None]
    only_b = [d for d in diffs if d[1] is None]
    same = len(set(ma) & set(mb)) - len(both)
    print(f"leaves A {len(ma)}  B {len(mb)}  shared-equal {same}  shared-different {len(both)}  "
          f"only-A {len(only_a)}  only-B {len(only_b)}")
    print()
    print(f"-- shared leaves with different values ({len(both)}) --")
    for k, va, vb in both:
        print(f"  {k:<60} {va:>24}  {vb:>24}")
    for title, rows, idx in (("only in A", only_a, 1), ("only in B", only_b, 2)):
        comps = Counter(k.split(".", 1)[0] for k, *_ in rows)
        print()
        print(f"-- {title}: {len(rows)} leaves in components "
              + ", ".join(f"{c} ({n})" for c, n in comps.most_common()))
        if args.verbose:
            for row in rows:
                print(f"  {row[0]:<60} {row[idx]}")
    return 0


def cmd_export_csv(args: argparse.Namespace) -> int:
    cat, namer = _setup(args)
    sh = namer.parse_component(args.component)
    out_dir = gta6_paths.ensure_out_dir(args.out, args.game_dir)
    path = os.path.join(out_dir, f"{namer.component_label(sh)}.csv")
    rows: List[Dict[str, Any]] = []
    cols: List[str] = []
    for rec in cat.records:
        for comp, owner in cat.components_of(rec, args.inherit):
            groups: Dict[Tuple, Dict[str, Any]] = {}
            for lf in flatten_component(cat, comp):
                if comp.struct_hash == sh:
                    gkey: Tuple = ()
                    lab = leaf_label(namer, lf, cat.pso)
                elif lf.container_hash == sh:
                    gkey = lf.path[:-1]
                    lab = namer.seg_name(lf.container_hash, lf.member)
                else:
                    continue
                row = groups.setdefault(gkey, {
                    "record": rec.index, "key": pd.h32(rec.key), "model": namer.model_name(rec.key),
                    "from_record": owner.index, "instance": path_label(namer, cat.pso, gkey)})
                lanes = numeric_lanes(lf)
                if lanes and lf.member.type_id in _VEC_TYPES:
                    for ln, v in lanes.items():
                        row[f"{lab}.{ln}"] = v
                elif lanes and lf.member.type_id not in pd._BITSET_WORD_BITS:
                    row[lab] = lanes[""]
                else:
                    row[lab] = format_value(lf)
            for row in groups.values():
                for k in row:
                    if k not in cols:
                        cols.append(k)
                rows.append(row)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows x {len(cols)} columns -> {path}")
    return 0


def cmd_layouts(args: argparse.Namespace) -> int:
    pso = None
    if not args.offline:
        data_rpf = gta6_paths.resolve_archive(args.data_rpf, args.game_dir, DEFAULT_REL)
        if os.path.isfile(data_rpf):
            pso = load_pso(data_rpf, int(str(args.offset), 0))
        else:
            print(f"note: {data_rpf} not found; offline checks only", file=sys.stderr)
    problems = 0
    for path in sorted(glob.glob(os.path.join(args.layouts, "*.json"))):
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        errs = validate_layout(doc, os.path.basename(path), pso)
        fields = doc.get("fields", {})
        nconf = sum(1 for e in fields.values() if isinstance(e, dict) and e.get("status") == "confirmed")
        print(f"{os.path.basename(path):<26} {doc.get('component', '?'):<20} {doc.get('struct_hash', '?'):<10} "
              f"fields {len(fields):>3}  confirmed {nconf:>3}  {'OK' if not errs else 'PROBLEMS'}")
        for e in errs:
            print(f"   - {e}")
        problems += len(errs)
    print(f"schema check: {'yes' if pso is not None else 'no'}; problems {problems}")
    return 1 if problems else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="GTA VI modular vehicle handling PSO inspector (data.rpf HandlingData records)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Layout JSON format and field-spec syntax: see the module docstring.")
    gta6_paths.add_game_dir_arg(ap)
    common = argparse.ArgumentParser(add_help=False)
    gta6_paths.add_game_dir_arg(common, suppress=True)
    common.add_argument("--data-rpf", default=None, help=gta6_paths.archive_help(DEFAULT_REL, "data.rpf"))
    common.add_argument("--offset", default=hex(HANDLING_OFFSET), help="Handling PSO byte offset in data.rpf")
    common.add_argument("--layouts", default=LAYOUT_DIR, help="Layout JSON directory")
    common.add_argument("--cache", default=None, help="hash_resolver cache (default: its default cache path)")
    common.add_argument("--no-resolver", action="store_true", help="Do not load hash_resolver names")
    common.add_argument("--json", action="store_true", help="JSON output")
    inh = argparse.ArgumentParser(add_help=False)
    inh.add_argument("--inherit", action="store_true",
                     help="Merge parent-record components (Hypothesis: per-component override)")
    sel = argparse.ArgumentParser(add_help=False)
    sel.add_argument("--model", help="Vehicle model name (key = joaat_lower(name))")
    sel.add_argument("--hash", help="Record key hash 0xXXXXXXXX")
    sel.add_argument("--index", type=int, help="Record index")

    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("components", parents=[common], help="Component struct types and carrier counts")
    p.set_defaults(func=cmd_components)
    p = sub.add_parser("dump", parents=[common, inh, sel], help="All components/leaves of one vehicle")
    p.set_defaults(func=cmd_dump)
    p = sub.add_parser("stats", parents=[common, inh], help="Statistics of one field over all records")
    p.add_argument("--field", required=True, help="COMPONENT.FIELD (name, 0xHASH or +0xNN; optional .x/.y/.z/.w)")
    p.add_argument("--top", type=int, default=0, help="Show N lowest/highest vehicles")
    p.set_defaults(func=cmd_stats)
    p = sub.add_parser("diff", parents=[common, inh], help="Leaves that differ between two vehicles")
    p.add_argument("--models", nargs=2, required=True, metavar=("A", "B"), help="Two model names or 0x key hashes")
    p.add_argument("--verbose", action="store_true", help="Also list one-sided leaves")
    p.set_defaults(func=cmd_diff)
    p = sub.add_parser("export-csv", parents=[common, inh], help="Per-record CSV table of one component")
    p.add_argument("--component", required=True, help="Layout label or 0xSTRUCTHASH (top-level or nested)")
    gta6_paths.add_out_arg(p, TOOL)
    p.set_defaults(func=cmd_export_csv)
    p = sub.add_parser("layouts", parents=[common], help="Validate handling_layouts/*.json")
    p.add_argument("--offline", action="store_true", help="Skip schema checks (no game needed)")
    p.set_defaults(func=cmd_layouts)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "dump" and not (args.model or args.hash or args.index is not None):
        raise SystemExit("error: dump needs --model, --hash or --index")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
