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
  stats        count/min/max/median/distinct of one field over all records; --by-value lists
               the records per distinct value (--carrying / --lacking filter by component)
  diff         leaves that differ between two vehicles
  export-csv   per-record table of one component (or nested struct) under --out
  layouts      validate tools/handling_layouts/*.json (offline; checks schema too when
               the PSO can be read)
  fields       per-member table of one component (offset, type, hash, name, status,
               count/min/max/median/distinct over all records) + schema member status counts
  bits         per-bit set counts of a BITSET field, with enum value hashes / names
               (--records: every record per bit as name<parent, plus non-zero / out-of-enum counts)
  probe        brute-force member names: joaat_lit(prefix + CamelCase words) against the
               schema member hashes (and, with --enum-values, enum value hashes). Meet-in-
               the-middle (joaat is invertible), reports the expected number of chance
               32-bit hits; --decoys N runs the same search against random hashes
  correlate    Spearman (stdlib) of a field vs common.rpf ratings / performance estimates
               (records joined by joaat_lower(vehicle name) == record key)

Maps: MAP_ATFLATHASHMAP members whose entries are structs are flattened like arrays
(out-of-line leaves, label MAP[i].member).

Layout JSONs may carry an optional "enums" section: {"0xENUMHASH": {"<value index>": "Name"}};
`layouts` checks joaat_lit(Name) == the schema enum value hash.

Field specs (stats / bits / correlate)
--------------------------------------
  --field COMPONENT.FIELD   or   COMPONENT[i].FIELD
     COMPONENT = component label (the hash-confirmed struct name, e.g. ChassisHandlingData,
                 SuspensionInfo), an old label kept as alias (BasePhysics, Suspension, ...),
                 a struct name known to hash_resolver (joaat_lit(name) == struct hash), or
                 struct hash 0xXXXXXXXX. Case-insensitive for labels and aliases.
                 Nested structs (SuspensionInfo, FlyingHandling, ...) are valid components:
                 they are matched wherever they occur.
     [i]       = element index of an array- or map-held struct: only the instance at index i
                 of the nearest enclosing array / map, e.g. SuspensionInfo[1].fSuspensionForce
                 (= SuspensionHandlingData.suspensionInfo[1].fSuspensionForce).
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
      "component": "ChassisHandlingData",   # label shown by the tool
      "aliases": ["BasePhysics"],           # optional: older labels still accepted in specs
      "label_status": "confirmed",          # confirmed only if joaat_lit(component) == struct_hash
      "label_note": "free text",            # optional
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
confirmed). Struct names are joaat_lit too (T054): a layout's component label is
the hash-confirmed struct name where one is known; structs without a layout show
the hash_resolver struct name, else the hash.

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


def _flat_map_entries(dec: pd.PsoDecoder, mem: pd.PsoMemberDef, buf: bytes,
                      off: int) -> Optional[List[Tuple[pd.PsoStructDef, bytes, int]]]:
    """Occupied entries of an atFlatHashMap whose entries are structs: [(entry struct, buf, pos)].

    Layout as in pso_decode: u32 num_groups, u32 count, u64 psoStructId -> groups of
    16 control bytes (< 0x80 = occupied) + 16 entries (group member #3 = entry array).
    Returns None when the entries are not structs (caller then keeps the decoded value).
    """
    num_groups, count, sid = struct.unpack_from("<IIQ", buf, off)
    if not (num_groups and count and sid):
        return []
    bid, boff = pd.decode_struct_id(sid)
    blk = dec.pso.blocks.get(bid)
    grp_sd = dec.pso.structs.get(blk.struct_hash) if blk else None
    if grp_sd is None or len(grp_sd.members) < 4:
        return None
    entries_mem = grp_sd.members[3]
    if entries_mem.flags >= len(grp_sd.members):
        return None
    elem = grp_sd.members[entries_mem.flags]
    esd = dec.pso.structs.get(elem.referent_hash) if elem.type_id == 0x05 else None
    if esd is None:
        return None
    out = []
    for g in range(num_groups):
        gbase = boff + g * grp_sd.size
        ctrl = blk.data[gbase: gbase + 16]
        for slot in range(min(16, len(ctrl))):
            if ctrl[slot] < 0x80:
                out.append((esd, blk.data, gbase + entries_mem.offset + slot * esd.size))
    return out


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
        if m.type_id == 0x75:  # MAP_ATFLATHASHMAP: flatten each occupied entry struct (out of line)
            entries = _flat_map_entries(dec, m, buf, pos)
            if entries is not None:
                for i, (esd, ebuf, epos) in enumerate(entries):
                    out += flatten_struct(dec, esd, ebuf, epos, top_hash, None,
                                          path + ((sd.name_hash, m.index, i),), depth + 1)
                if entries:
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
    """Leaves of one component instance (memoised per catalog: components are shared by many records)."""
    cache = cat.__dict__.setdefault("_leaf_cache", {})
    key = (comp.block_id, comp.offset, comp.struct_hash)
    if key not in cache:
        sd = cat.component_struct(comp)
        cache[key] = flatten_struct(cat.decoder, sd, cat.component_buf(comp), comp.offset, comp.struct_hash, 0)
    return cache[key]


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
    label = doc.get("component")
    if not isinstance(label, str) or not label:
        errs.append(f"{fname}: missing component label")
        label = None
    aliases = doc.get("aliases", [])
    if not isinstance(aliases, list) or not all(isinstance(a, str) and a for a in aliases):
        errs.append(f"{fname}: aliases must be a list of non-empty strings")
    lst = doc.get("label_status")
    if lst is not None:
        if lst not in ("confirmed", "hypothesis"):
            errs.append(f"{fname}: label_status must be confirmed|hypothesis")
        elif label is not None and (lst == "confirmed") != (hr.joaat_lit(label) == sh):
            errs.append(f"{fname}: label_status {lst!r} but joaat_lit({label!r}) = "
                        f"{pd.h32(hr.joaat_lit(label))} {'!=' if lst == 'confirmed' else '=='} struct_hash")
    fields = doc.get("fields")
    if not isinstance(fields, dict):
        errs.append(f"{fname}: fields must be an object")
        return errs
    enums = doc.get("enums", {})
    if not isinstance(enums, dict):
        errs.append(f"{fname}: enums must be an object")
        enums = {}
    for ekey, vals in enums.items():
        try:
            eh = int(ekey, 16)
        except ValueError:
            errs.append(f"{fname}:enums:{ekey}: key must be 0xENUMHASH")
            continue
        if not isinstance(vals, dict):
            errs.append(f"{fname}:enums:{ekey}: must map value index -> name")
            continue
        edef = pso.enums.get(eh) if pso is not None else None
        if pso is not None and edef is None:
            errs.append(f"{fname}:enums:{ekey}: enum not in PSO schema")
        for idx, name in vals.items():
            if not isinstance(name, str) or not idx.isdigit():
                errs.append(f"{fname}:enums:{ekey}:{idx}: needs 'index': 'Name'")
                continue
            if edef is not None and edef.value_to_hash.get(int(idx)) != hr.joaat_lit(name):
                errs.append(f"{fname}:enums:{ekey}:{idx}: joaat_lit({name!r}) != enum value hash")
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
        self.struct_hashes: Optional[set] = None  # schema struct hashes, set by _setup (resolver names must be structs)
        self.label_to_hash = {d["component"].lower(): sh for sh, d in layouts.items()}
        for sh, d in layouts.items():  # old labels: accepted in specs, never shown; labels win on a clash
            for a in d.get("aliases", []):
                self.label_to_hash.setdefault(a.lower(), sh)
        self.enum_names: Dict[int, Dict[int, str]] = {}
        for d in layouts.values():
            for ekey, vals in d.get("enums", {}).items():
                self.enum_names.setdefault(int(ekey, 16), {}).update({int(i): n for i, n in vals.items()})

    def enum_value_name(self, enum_hash: int, index: int, value_hash: Optional[int] = None) -> Optional[str]:
        """Layout enum names first, then hash_resolver (joaat_lit of the value hash)."""
        n = self.enum_names.get(enum_hash, {}).get(index)
        if n is None and value_hash is not None and self.db is not None:
            n = self.db.resolve_lit32(value_hash)
        return n

    def component_label(self, sh: int) -> str:
        if sh in self.layouts:
            return self.layouts[sh]["component"]
        if self.db is not None:
            r = self.db.resolve_lit32(sh)
            if r:
                return r
        return pd.h32(sh)

    def component_label_status(self, sh: int) -> str:
        """confirmed when joaat_lit(label) == struct hash; hypothesis for other labels; unknown for a bare hash."""
        lab = self.component_label(sh)
        if hr.joaat_lit(lab) == sh:
            return "confirmed"
        return "unknown" if lab == pd.h32(sh) else "hypothesis"

    def component_aliases(self, sh: int) -> List[str]:
        return list(self.layouts.get(sh, {}).get("aliases", []))

    def parse_component(self, spec: str) -> int:
        s = spec.strip()
        if s.lower() in self.label_to_hash:
            return self.label_to_hash[s.lower()]
        h = hr.joaat_lit(s)
        if (self.db is not None and self.db.resolve_lit32(h) == s
                and (self.struct_hashes is None or h in self.struct_hashes)):  # hash_resolver struct name
            return h
        try:
            return int(s, 16)
        except ValueError:
            raise SystemExit(f"error: unknown component {spec!r} (use a component label, an alias, "
                             f"a hash_resolver struct name or 0xHASH)")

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
    elem: Optional[int] = None  # COMPONENT[i]: element index of the array / map entry holding the instance


def parse_field_spec(namer: Namer, spec: str) -> FieldSpec:
    if "." not in spec:
        raise SystemExit("error: --field must be COMPONENT.FIELD (e.g. ChassisHandlingData.fMass, "
                         "SuspensionInfo[1].fSuspensionForce or 0xB4E0F8B0.+0x08)")
    comp, rest = spec.split(".", 1)
    lane = None
    if "." in rest and rest.rsplit(".", 1)[1].lower() in _LANES:
        rest, lane = rest.rsplit(".", 1)
        lane = lane.lower()
    elem = None
    c = comp.strip()
    if c.endswith("]") and "[" in c:
        c, idx = c[:-1].split("[", 1)
        if not idx.strip().isdigit():
            raise SystemExit(f"error: element index in {spec!r} must be a non-negative integer")
        elem = int(idx)
    return FieldSpec(namer.parse_component(c), rest, lane, elem)


def leaf_element_index(leaf: Leaf) -> Optional[int]:
    """Index of the nearest enclosing array / map element that holds the leaf's container struct."""
    for _container, _midx, eidx in reversed(leaf.path[:-1]):
        if eidx is not None:
            return eidx
    return None


def leaf_matches(namer: Namer, pso: pd.PsoFile, leaf: Leaf, fs: FieldSpec) -> bool:
    if fs.elem is not None and (leaf.container_hash != fs.component or leaf_element_index(leaf) != fs.elem):
        return False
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


def average_ranks(values: List[float]) -> List[float]:
    """1-based ranks, ties get the mean of their positions."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    return ranks


def pearson(xs: List[float], ys: List[float]) -> Optional[float]:
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sxx * syy) ** 0.5


def spearman(xs: List[float], ys: List[float]) -> Optional[float]:
    """Spearman rank correlation (Pearson of average ranks); None if either side is constant or N < 3."""
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    return pearson(average_ranks(xs), average_ranks(ys))


# ---------------------------------------------------------------------------
# Name probing: joaat_lit brute force with meet-in-the-middle
# ---------------------------------------------------------------------------
# joaat_lit(s) = final(feed(0, s)); feed() and final() are both bijections on
# u32, so a target hash can be walked backwards through the last word(s) of a
# candidate. probe_names() runs a forward DFS over prefix + words and looks the
# running state up in a table of "target walked back through 1 or 2 words".

_INV_1025 = pow(1025, -1, 1 << 32)
_INV_9 = pow(9, -1, 1 << 32)
_INV_32769 = pow(32769, -1, 1 << 32)
_M32 = 0xFFFFFFFF


def joaat_feed(h: int, s: str) -> int:
    for b in s.encode("utf-8"):
        h = (h + b) & _M32
        h = (h + (h << 10)) & _M32
        h ^= h >> 6
    return h


def joaat_final(h: int) -> int:
    h = (h + (h << 3)) & _M32
    h ^= h >> 11
    return (h + (h << 15)) & _M32


def _unxorshr(y: int, k: int) -> int:
    x = y
    for _ in range(32 // k + 1):
        x = y ^ (x >> k)
    return x


def joaat_unfinal(h: int) -> int:
    """Inverse of joaat_final."""
    h = (h * _INV_32769) & _M32
    h = _unxorshr(h, 11)
    return (h * _INV_9) & _M32


def joaat_unfeed(h: int, s: str) -> int:
    """Inverse of joaat_feed: the state before `s` was fed, given the state after."""
    for b in reversed(s.encode("utf-8")):
        h = _unxorshr(h, 6)
        h = (h * _INV_1025) & _M32
        h = (h - b) & _M32
    return h


# Built-in CamelCase word list for `probe` (vehicle handling / physics domain). Extend
# with --words FILE; camel_tokens() of STANDARD_RAGE_VOCAB and of layout names are added too.
PROBE_WORDS: Tuple[str, ...] = tuple("""
Abs ABS Accel Acceleration Ackermann Ackerman Active Additional Adjust Aero Air Airborne Align Aligning All
Allow Amount Angle Angular Anti Apply Arcade Assist Assisted Audio Auto Automatic Axle Axles Back Backward
Balance Bar Base Bias Bike Blend Blip Blowout Body Boost Bottom Bounce Brake Braking Brakes Bump Burnout
Burst Camber Can Cap Car Caster Castor Center Centre Centering Change Clamp Class Clutch Coast Coeff
Coefficient Collision Combined Comp Compression Constant Contact Control Count Counter Curve Curvature Cut
Cutoff Damage Damp Damper Damping Deadzone Decel Default Deflate Deflated Deform Deformation Delay Delta
Depth Desired Diff Differential Dirt Disable Disabled Distance Down Downforce Downshift Drag Drift Drive
Driven Driver Driveline Drivetrain Dry Duration Dynamic Effect Efficiency Electric Enable Enabled End
Engine Exponent Extra Factor Falloff FallOff Fast Final Flat Flywheel Force Forward Friction Front Fuel
Gain Gear Gearbox Gears Gradient Gravel Grip Ground Hand Handbrake HandBrake Handling Has Heat Height
High Hold Idle Impact Impulse In Increase Inertia Initial Input Inv Inverse Is Jump Kick Kickdown Kinetic
Lag Lateral Launch Lean Left Length Lerp Lift Limit Limited Limiter Load Lock Locked Locking Long
Longitudinal Loss Low Lower Manual Mass Match Max Maximum Mid Middle Min Minimum Mod Mode Modifier Motor
Mud Mult Multiplier Neutral Num Off Offroad OffRoad Offset On Open Optimal Out Output Over Overrun
Override Oversteer Pacejka Patch Peak Pedal Per Pitch Player Point Points Power Powered Preload Pressure
Profile Puncture Push Radius Raise Ramp Range Rate Ratio Ratios Reaction Rear Rebound Reduce Reduction
Redline Regen Relax Relaxation Release Resist Resistance Response Return Rev Reverse Revs Right Rim Road
Roll Rolling Rot Rotation Rpm RPM Sand Scale Scaler Self Sensitivity Shape Shift Shifting Shock Side
Sideways Sim Skid Slide Sliding Slip Slope Slow Smooth Smoothing Snow Speed Spin Spring Stability Stall
Start Static Steer Steering Step Steps Stiff Stiffness Stiffnesss Stop Strength Surface Susp Suspension
Switch Tarmac Temp Temperature Threshold Throttle Time Tire Tires Toe Top Torque Track Traction Trans
Transfer Transmission Travel Turbo Turn Tyre Tyres Under Understeer Up Upper Upshift Use Value Vel
Velocity Vehicle Viscous Water Wear Weight Wet Wheel Wheelie Wheels Wheelspin Width Yaw Zero
A B C D E F R X Y Z 1 2 3 4 0
Aerodynamic Aquaplane Aquaplaning Bicycle Bite Bone Bound Bounds Broken Cadence Capsule Compound Corner
Cornering Cruise Data Deceleration Detached Disengage Dust Engage Engagement First Frac Fraction Grade
Gravity Gyro Hard Hash Hover Hub Id Ideal Incline Index Info Kerb Land Landing Last Line Marks Mesh Missing
Model Name Optimum Particle Percent Prop Ptfx Punctured Rain Ray Recovery Rough Rubber Second Set Skidmark
Skidmarks Slipping Smoke Soft Sound Sphere Spray Stabilise Stabiliser Stoppie Straight Tank Target Terrain
Total Tracked Tracks Tread Type Uphill Downhill Vector Visual Wing Spoiler Slipstream Brakedisc Caliper
Link Linked Cool Cooling Handlebar Handlebars Rider Wobble Countersteer Anim Animation Leaning Tilt Bars
Wheelbase Spokes Chain Pedals Crank Brakes Grip Skidding Sliding Slider Gyroscopic Precession Inflation
Deflation Inflate Pop Popped Pump Temperatures Optimal Cold Hot Warm Warmup Heating Overheat Grain Graining
Rumble Shake Vibration Feedback Haptic Pad Trigger Trig Analog Digital Wheels Mph Kph Kmh Ms Wheelspeed Revs
Disc Disk
""".split())

# GTA V handling.meta flag names (strHandlingFlags HF_*, strModelFlags MF_*, strDamageFlags DF_*,
# CCarHandlingData strAdvancedFlags CF_*): exact candidates for `probe --enum-values`.
PROBE_FLAG_NAMES: Tuple[str, ...] = tuple("""
HF_SMOOTHED_COMPRESSION HF_REDUCED_MOD_MASS HF_HAS_KERS HF_HAS_RALLY_TYRES HF_NO_HANDBRAKE HF_STEER_REARWHEELS
HF_HANDBRAKE_REARWHEELSTEER HF_STEER_ALL_WHEELS HF_FREEWHEEL_NO_GAS HF_NO_REVERSE HF_REDUCED_RIGHTING_FORCE
HF_STEER_NO_WHEELS HF_CVT HF_ALT_EXT_WHEEL_BOUNDS HF_DONT_RAISE_BOUNDS_AT_SPEED HF_EXT_WHEEL_BOUNDS_COL
HF_LESS_SNOW_SINK HF_TYRES_CAN_CLIP HF_REDUCED_DRIVE_OVER_DAMAGE HF_ALT_EXT_WHEEL_BOUNDS_SHRINK
HF_OFFROAD_ABILITIES HF_OFFROAD_ABILITIES_X2 HF_TYRES_RAISE_SIDE_IMPACT_THRESHOLD
HF_OFFROAD_INCREASED_GRAVITY_NO_FOLIAGE_DRAG HF_ENABLE_LEAN HF_FORCE_NO_TC_OR_SC HF_HEAVYARMOUR HF_ARMOURED
HF_SELF_RIGHTING_IN_WATER HF_IMPROVED_RIGHTING_FORCE HF_LOW_SPEED_WHEELIES HF_LAST_AVAILABLE_FLAG HF_HAS_TRACKS
MF_IS_VAN MF_IS_BUS MF_IS_LOW MF_IS_BIG MF_ABS_STD MF_ABS_OPTION MF_ABS_ALT_STD MF_ABS_ALT_OPTION
MF_NO_DOORS MF_TANDEM_SEATS MF_SIT_IN_BOAT MF_HAS_TRACKS MF_NO_EXHAUST MF_DOUBLE_EXHAUST MF_NO1FPS_LOOK_BEHIND
MF_CAN_ENTER_IF_NO_DOOR MF_AXLE_F_TORSION MF_AXLE_F_SOLID MF_AXLE_F_MCPHERSON MF_ATTACH_PED_TO_BODYSHELL
MF_AXLE_R_TORSION MF_AXLE_R_SOLID MF_AXLE_R_MCPHERSON MF_DONT_FORCE_GRND_CLEARANCE MF_DONT_RENDER_STEER
MF_NO_WHEEL_BURST MF_INDESTRUCTIBLE MF_DOUBLE_FRONT_WHEELS MF_IS_RC MF_DOUBLE_REAR_WHEELS MF_NO_WHEEL_BREAK
MF_EXTRA_CAMBER MF_HAS_RUNNING_LIGHTS DF_DRIVER_SIDE_FRONT_DOOR DF_DRIVER_SIDE_REAR_DOOR
DF_DRIVER_PASSENGER_SIDE_FRONT_DOOR DF_DRIVER_PASSENGER_SIDE_REAR_DOOR DF_BONNET DF_BOOT
CF_DIFF_FRONT CF_DIFF_REAR CF_DIFF_CENTRE CF_DIFF_LIMITED_FRONT CF_DIFF_LIMITED_REAR CF_DIFF_LIMITED_CENTRE
CF_DIFF_LOCKING_FRONT CF_DIFF_LOCKING_REAR CF_DIFF_LOCKING_CENTRE CF_GEARBOX_FULL_AUTO CF_GEARBOX_MANUAL
CF_GEARBOX_DIRECT_SHIFT CF_GEARBOX_ELECTRIC CF_ASSIST_TRACTION_CONTROL CF_ASSIST_STABILITY_CONTROL
CF_ALLOW_REDUCED_SUSPENSION_FORCE CF_HARD_REV_LIMIT CF_HOLD_GEAR_WITH_WHEELSPIN
CF_INCREASE_SUSPENSION_FORCE_WITH_SPEED CF_BLOCK_INCREASED_ROT_VELOCITY_WITH_DRIVE_FORCE
CF_REDUCED_SELF_RIGHTING_SPEED CF_CLOSE_RATIO_GEARBOX CF_FORCE_SMOOTH_RPM CF_ALLOW_TURN_ON_SPOT CF_CAN_WHEELIE
CF_ENABLE_WHEEL_BLOCKER_SIDE_DAMAGE CF_ENABLE_WHEEL_BLOCKER_SIDE_DAMAGE_ON_MAX CF_USE_DOWNFORCE_BIAS
CF_REDUCE_BODY_ROLL_WITH_SUSPENSION_MODS CF_ALLOWS_EXTENDED_MODS
""".split())

# Smaller core list for deep (--depth 4) searches with --core.
PROBE_CORE_WORDS: Tuple[str, ...] = tuple("""
Abs ABS Accel Acceleration Air Angle Anti Assist Axle Bias Bike Blend Boost Brake Braking Bump Camber Centre Change
Clutch Coast Combined Compression Contact Control Curve Damping Decel Deceleration Delay Delta Diff Differential Down
Downshift Drag Drift Drive Driven Drivetrain Electric Engine Factor Fast Final Force Forward Friction Front Gear Gearbox
Grip Ground Hand Handbrake Heat High Idle Inertia Initial Input Inv Lateral Launch Lean Limit Limiter Load Lock
Locked Locking Longitudinal Loss Low Mass Max Min Minimum Mult Off OffRoad Offset Output Peak Power Preload Pressure
Ramp Rate Ratio Rear Reverse Rev Revs Road Roll Rolling Rpm RPM Scale Shift Side Sliding Slip Slow Speed Spin Spring
Steer Steering Stiffness Strength Surface Throttle Time Toe Torque Traction Transmission Turn Tyre Up Upshift Vel
Velocity Weight Wheel Wheelie Wheelspin Yaw Stability Response Smoothing Sensitivity Threshold Burnout Kick
""".split())


# Default name prefixes per PSO member type (Hungarian-style, as in GTA V handling.meta).
TYPE_PREFIXES: Dict[str, Tuple[str, ...]] = {
    "float": ("f",),
    "bool": ("b", ""),
    "int": ("n", "i", "u", ""),
    "vec": ("vec", "v"),
    "enum": ("e", "n", ""),
    "bitset": ("", "str"),
    "string": ("", "str", "h", "s"),
    "array": ("", "f", "a", "n", "vec"),
    "other": ("",),
}


def type_class(type_id: int) -> str:
    if type_id in (0x20, 0x21, 0x22):
        return "float"
    if type_id == 0x01:
        return "bool"
    if 0x10 <= type_id <= 0x17:
        return "int"
    if type_id in _VEC_TYPES or type_id == 0x36:
        return "vec"
    if type_id in (0x60, 0x61, 0x62):
        return "enum"
    if type_id in pd._BITSET_WORD_BITS:
        return "bitset"
    if 0x40 <= type_id <= 0x4F:
        return "string"
    if type_id in _ARRAY_TYPES:
        return "array"
    return "other"


def _lower_first(w: str) -> str:
    return w[:1].lower() + w[1:]


def probe_names(targets: Dict[int, Iterable[str]], words: List[str], depth: int = 2,
                back: int = 1, exact: Iterable[str] = (),
                lower_first: bool = False) -> Tuple[Dict[int, List[str]], Dict[str, Any]]:
    """Find prefix + word_1 + ... + word_k (1 <= k <= depth) with joaat_lit == a target.

    targets: member hash -> allowed prefixes (with lower_first, prefix "" also tries a
             lower-case first word, e.g. modelName).
    exact:   whole strings tried as-is against every target.
    back:    words walked backwards from the target (0, 1 or 2; clamped to depth - 1).
    Returns ({hash: [names]}, stats) where stats["candidates"] is the number of
    (prefix, word sequence) strings covered and stats["expected_chance_hits"] the
    expected number of purely random 32-bit matches (sum over targets of the
    candidates allowed for that target / 2**32).
    """
    words = list(dict.fromkeys(w for w in words if w))
    tgt = {h: set(p) for h, p in targets.items()}
    hits: Dict[int, set] = defaultdict(set)
    for s in exact:
        h = hr.joaat_lit(s)
        if h in tgt:
            hits[h].add(s)
    depth = max(1, depth)
    back = max(0, min(back, depth - 1, 2))
    fwd = depth - back
    prefixes = sorted({p for ps in tgt.values() for p in ps})
    W = len(words)
    first = {p: (list(dict.fromkeys(words + [_lower_first(w) for w in words])) if p == "" and lower_first else words)
             for p in prefixes}
    n_by_prefix = {p: sum(len(first[p]) * W ** (d - 1) for d in range(1, depth + 1)) for p in prefixes}
    expected = sum(n_by_prefix[p] for ps in tgt.values() for p in ps) / float(1 << 32)
    # backward tables: state -> [(target, suffix)]
    back1: Dict[int, List[Tuple[int, str]]] = defaultdict(list)
    back2: Dict[int, List[Tuple[int, str]]] = defaultdict(list)
    if back >= 1:
        for t in tgt:
            u = joaat_unfinal(t)
            for w in words:
                back1[joaat_unfeed(u, w)].append((t, w))
    if back >= 2:
        for st, lst in list(back1.items()):
            for t, w2 in lst:
                for w in words:
                    back2[joaat_unfeed(st, w)].append((t, w + w2))
    finals = {t for t in tgt}
    nodes = 0

    def visit(p: str, h: int, name: str, k: int) -> None:
        nonlocal nodes
        nodes += 1
        if k >= 1:
            f = joaat_final(h)
            if f in finals and p in tgt[f]:
                hits[f].add(name)
            for table in (back1, back2):
                for t, suf in table.get(h, ()):
                    if p in tgt[t]:
                        hits[t].add(name + suf)
        if k < fwd:
            for w in (first[p] if k == 0 else words):
                visit(p, joaat_feed(h, w), name + w, k + 1)

    for p in prefixes:
        visit(p, joaat_feed(0, p), p, 0)
    # drop accidental duplicates produced by tables at depth > requested
    out = {h: sorted(v) for h, v in hits.items()}
    stats = {"targets": len(tgt), "words": W, "prefixes": prefixes, "depth": depth, "back": back,
             "forward_nodes": nodes, "candidates": sum(n_by_prefix.values()),
             "expected_chance_hits": expected}
    return out, stats


def camel_tokens(name: str) -> List[str]:
    """Split a RAGE field name into CamelCase words, dropping a Hungarian prefix (f, n, b, vec, str, ...)."""
    s = name.split("::")[-1]
    for pre in ("m_", "vec", "str", "f", "n", "b", "u", "i", "e", "h", "v"):
        if s.startswith(pre) and len(s) > len(pre) and s[len(pre)].isupper():
            s = s[len(pre):]
            break
    out, cur = [], ""
    for i, ch in enumerate(s):
        if ch == "_":
            if cur:
                out.append(cur)
            cur = ""
            continue
        prev = s[i - 1] if i else ""
        nxt = s[i + 1] if i + 1 < len(s) else ""
        boundary = cur and (
            (ch.isupper() and (prev.islower() or prev.isdigit() or (prev.isupper() and nxt.islower())))
            or (ch.isdigit() and not prev.isdigit()))
        if boundary:
            out.append(cur)
            cur = ""
        cur += ch
    if cur:
        out.append(cur)
    return [t[:1].upper() + t[1:] for t in out if t]


def phrase_vocab(names: Iterable[str], max_len: int = 3) -> List[str]:
    """Words plus contiguous multi-word phrases (up to max_len words) of the given field names."""
    out: List[str] = []
    for n in names:
        toks = camel_tokens(n)
        for i in range(len(toks)):
            for j in range(i + 1, min(len(toks), i + max_len) + 1):
                out.append("".join(toks[i:j]))
    return list(dict.fromkeys(out))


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
    namer.struct_hashes = set(pso.structs)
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
    if not args.json:  # T062: keep --json output parseable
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
        rows.append({"struct_hash": pd.h32(sh), "label": namer.component_label(sh),
                     "label_status": namer.component_label_status(sh), "level": "top",
                     "size": sd.size, "members": len(sd.members), "records": n,
                     "named": sum(1 for m in sd.members if namer.member_name(sh, m)[0])})
    for sh in sorted(nested, key=lambda s: -len(nested[s])):
        sd = pso.structs[sh]
        rows.append({"struct_hash": pd.h32(sh), "label": namer.component_label(sh),
                     "label_status": namer.component_label_status(sh), "level": "nested",
                     "size": sd.size, "members": len(sd.members), "records": len(nested[sh]),
                     "named": sum(1 for m in sd.members if namer.member_name(sh, m)[0]),
                     "inside": [pd.h32(x) for x in sorted(nested_in[sh])]})
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    print(f"{'struct':<10} {'label':<28} {'level':<6} {'size':>5} {'mem':>4} {'named':>5} {'records':>7}  inside")
    for r in rows:
        print(f"{r['struct_hash']:<10} {r['label']:<28} {r['level']:<6} {r['size']:>5} {r['members']:>4} "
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
                "label_status": namer.component_label_status(comp.struct_hash), "size": sd.size, "members": len(sd.members), "block": comp.block_id,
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


def _collect(cat: Catalog, namer: Namer, fs: FieldSpec, inherit: bool, keep=None):
    """Yield (record, lane, value, leaf) for every match of fs (keep: optional record predicate)."""
    for rec in cat.records:
        if keep is not None and not keep(rec):
            continue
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


def record_filter(cat: Catalog, namer: Namer, carrying: Optional[List[str]], lacking: Optional[List[str]]):
    """Predicate on records by parent-chain-resolved component set (--carrying / --lacking), or None.

    Always uses the parent chain (effective_components), whatever --inherit says, so that a
    direct-only field can be split by e.g. "carries BikeHandlingData (own or inherited)".
    """
    need = [namer.parse_component(c) for c in carrying or []]
    avoid = [namer.parse_component(c) for c in lacking or []]
    if not need and not avoid:
        return None

    def keep(rec: Record) -> bool:
        have = {c.struct_hash for c, _ in cat.effective_components(rec)}
        return all(h in have for h in need) and not any(h in have for h in avoid)
    return keep


def record_tag(namer: Namer, rec: Record) -> str:
    """name<parent (parent '-' when none), as in docs/vehicle_handling_basephysics.md V5."""
    return f"{namer.model_name(rec.key)}<{namer.model_name(rec.parent) if rec.parent else '-'}"


def exact_num_str(v: float, type_id: int) -> str:
    """Shortest text that reads back to the same value (float32 for FLOAT members, else int / repr)."""
    if type_id in (0x20, 0x21, 0x22):
        for prec in range(6, 10):
            t = f"{v:.{prec}g}"
            if struct.unpack("<f", struct.pack("<f", float(t)))[0] == v:
                return t
        return repr(v)
    return str(int(v)) if float(v).is_integer() else repr(v)


def by_value_groups(items: Iterable[Tuple[Any, str, Record]]) -> List[Dict[str, Any]]:
    """[(exact key, display, record)] -> groups by exact key, most values first, then by key.

    Each group: {"value": display, "key": key, "count": number of values,
    "records": [record, ...] (distinct, first-seen order)}.
    """
    groups: Dict[Any, Dict[str, Any]] = {}
    seen: Dict[Any, set] = defaultdict(set)
    for key, disp, rec in items:
        g = groups.setdefault(key, {"value": disp, "key": key, "count": 0, "records": []})
        g["count"] += 1
        if rec.index not in seen[key]:
            seen[key].add(rec.index)
            g["records"].append(rec)
    return sorted(groups.values(), key=lambda g: (-g["count"], g["key"]))


def _by_value_items(cat: Catalog, namer: Namer, fs: FieldSpec, inherit: bool, keep):
    """(exact key, display, record) per matched value: one per lane for scalars and for vectors with a
    lane spec; one per whole leaf otherwise (vector tuple, bitset words, string / hash)."""
    seen = set()
    for rec, lane, v, lf in _collect(cat, namer, fs, inherit, keep):
        t = lf.member.type_id
        whole = lane is None or t in pd._BITSET_WORD_BITS or (t in _VEC_TYPES and fs.lane is None)
        k = (rec.index, lf.path, None if whole else lane)
        if k in seen:
            continue
        seen.add(k)
        if t in pd._BITSET_WORD_BITS:
            disp = raw_bitset_hex(lf) or ""
            yield (1, 0.0, disp), disp, rec
        elif whole:
            disp = format_value(lf)
            yield (2, 0.0, disp), disp, rec
        else:
            yield (0, v, ""), exact_num_str(v, t), rec


def cmd_stats(args: argparse.Namespace) -> int:
    cat, namer = _setup(args)
    fs = parse_field_spec(namer, args.field)
    keep = record_filter(cat, namer, args.carrying, args.lacking)
    by_lane: Dict[str, List[Tuple[float, Record]]] = defaultdict(list)
    nonnum: Counter = Counter()
    recs = set()
    labels = Counter()
    seen_leaves = set()
    for rec, lane, v, lf in _collect(cat, namer, fs, args.inherit, keep):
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
        if args.hist:
            s["most_common"] = Counter(v for v, _ in vals).most_common(args.hist)
        result["lanes"][lane or "value"] = s
    if nonnum:
        result["non_numeric"] = {"count": sum(nonnum.values()), "distinct": len(nonnum),
                                 "most_common": nonnum.most_common(args.top or 5)}
    groups = by_value_groups(_by_value_items(cat, namer, fs, args.inherit, keep)) if args.by_value else []
    if args.by_value:
        result["by_value"] = [{"value": g["value"], "count": g["count"], "records": len(g["records"]),
                               "models": [namer.model_name(r.key) for r in g["records"]],
                               "tags": [record_tag(namer, r) for r in g["records"]]} for g in groups]
    if args.carrying or args.lacking:
        result["filter"] = {"carrying": args.carrying or [], "lacking": args.lacking or []}
    if args.json:
        print(json.dumps(result, indent=2, default=str))
        return 0
    if not recs:
        print(f"no records carry {args.field}")
        return 1
    flt = ""
    if args.carrying or args.lacking:
        flt = "  (filter: " + ", ".join([f"carrying {c}" for c in args.carrying or []]
                                        + [f"lacking {c}" for c in args.lacking or []]) + "; parent chain)"
    print(f"field {args.field}  component {namer.component_label(fs.component)} ({pd.h32(fs.component)})  "
          f"records {len(recs)}{'  (inherit)' if args.inherit else ''}{flt}")
    for lbl, n in labels.most_common():
        print(f"  leaf {lbl}  x{n}")
    for lane, s in result["lanes"].items():
        print(f"  [{lane}] count {s['count']}  min {s['min']:g}  max {s['max']:g}  median {s['median']:g}  "
              f"distinct {s['distinct']}")
        for k in ("lowest", "highest"):
            if k in s:
                print(f"     {k}: " + ", ".join(f"{n}={v:g}" for n, v in s[k]))
        if "most_common" in s:
            print("     most common: " + ", ".join(f"{v:g} x{c}" for v, c in s["most_common"]))
    if nonnum:
        nn = result["non_numeric"]
        print(f"  non-numeric count {nn['count']}  distinct {nn['distinct']}")
        for v, n in nn["most_common"]:
            print(f"     {n:>5}  {v}")
    if args.by_value:
        print(f"  by value: {len(groups)} distinct")
        for g in groups:
            names = [record_tag(namer, r) if args.parents else namer.model_name(r.key) for r in g["records"]]
            more = ""
            if args.max_names and len(names) > args.max_names:
                names, more = names[: args.max_names], f", ... (+{len(names) - args.max_names})"
            rc = "" if len(g["records"]) == g["count"] else f" in {len(g['records'])} records"
            print(f"     {g['value']}  x{g['count']}{rc}  [{', '.join(names)}{more}]")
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
    names_seen: Dict[str, str] = {}  # lower-case label / alias -> file (must be unique across layouts)
    for path in sorted(glob.glob(os.path.join(args.layouts, "*.json"))):
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        errs = validate_layout(doc, os.path.basename(path), pso)
        for nm in [doc.get("component")] + list(doc.get("aliases") or []):
            if not isinstance(nm, str):
                continue
            prev = names_seen.setdefault(nm.lower(), os.path.basename(path))
            if prev != os.path.basename(path):
                errs.append(f"{os.path.basename(path)}: label/alias {nm!r} already used by {prev}")
        fields = doc.get("fields", {})
        nconf = sum(1 for e in fields.values() if isinstance(e, dict) and e.get("status") == "confirmed")
        lab = doc.get("component", "?")
        lst = doc.get("label_status", "?")
        print(f"{os.path.basename(path):<26} {lab:<28} {doc.get('struct_hash', '?'):<10} "
              f"fields {len(fields):>3}  confirmed {nconf:>3}  {'OK' if not errs else 'PROBLEMS'}  "
              f"label {lst}" + (f" (alias {', '.join(doc['aliases'])})" if doc.get("aliases") else ""))
        for e in errs:
            print(f"   - {e}")
        problems += len(errs)
    print(f"schema check: {'yes' if pso is not None else 'no'}; problems {problems}")
    return 1 if problems else 0


def _component_structs(cat: Catalog, sh: int) -> List[int]:
    """sh plus every struct reachable from it in the schema (inline structs, arrays, maps, pointers)."""
    out, todo = [], [sh]
    while todo:
        s = todo.pop()
        if s in out or s not in cat.pso.structs:
            continue
        out.append(s)
        for m in cat.pso.structs[s].members:
            if m.type_id == 0x05 and m.referent_hash in cat.pso.structs:
                todo.append(m.referent_hash)
    # map entry / group structs are only reachable through data: add the ones seen in records
    for r in cat.records:
        for c in r.components:
            if c.struct_hash != sh:
                continue
            for lf in flatten_component(cat, c):
                if lf.container_hash not in out:
                    out.append(lf.container_hash)
                    todo.append(lf.container_hash)
            break
    while todo:  # inline structs of the late additions
        s = todo.pop()
        for m in cat.pso.structs[s].members:
            if m.type_id == 0x05 and m.referent_hash in cat.pso.structs and m.referent_hash not in out:
                out.append(m.referent_hash)
                todo.append(m.referent_hash)
    return out


def _read_lines(paths: Optional[List[str]]) -> List[str]:
    out: List[str] = []
    for p in paths or []:
        with open(p, "r", encoding="utf-8") as f:
            for line in f:
                s = line.split("#", 1)[0].strip()
                if s:
                    out.extend(s.split())
    return out


def cmd_probe(args: argparse.Namespace) -> int:
    pso = None
    if args.component or not args.hash_target:
        cat, namer = _setup(args)
        pso = cat.pso
    else:
        cat, namer = None, Namer(load_layouts(args.layouts), _load_db(args))
    # --- targets ---
    targets: Dict[int, set] = defaultdict(set)
    where: Dict[int, List[str]] = defaultdict(list)
    known: Dict[int, str] = {}
    any_pref = sorted({p for ps in TYPE_PREFIXES.values() for p in ps})
    if args.prefixes is not None:
        any_pref = [p.strip() for p in args.prefixes.split(",")]
    for spec in args.hash_target or []:
        h = int(spec, 16)
        targets[h].update(any_pref)
        where[h].append("(--hash-target)")
    if pso is not None and (args.component or not args.hash_target):
        if args.component:
            structs: List[int] = []
            for c in args.component:
                for s in _component_structs(cat, namer.parse_component(c)):
                    if s not in structs:
                        structs.append(s)
        else:
            structs = sorted(pso.structs)
        for s in structs:
            sd = pso.structs[s]
            for m in sd.members:
                if m.name_hash == pd.ANON_MEMBER_HASH:
                    continue
                name, status, _src = namer.member_name(s, m)
                if status == "confirmed":
                    known[m.name_hash] = name
                    if not args.include_named:
                        continue
                pref = any_pref if (args.any_prefix or args.prefixes is not None) else TYPE_PREFIXES[type_class(m.type_id)]
                targets[m.name_hash].update(pref)
                where[m.name_hash].append(f"{namer.component_label(s)}+0x{m.offset:X}:{m.type_name}")
    if args.enum_values and pso is not None:
        # enum / bitset value names of the target structs' enums (prefix "" only)
        for s in (structs if (args.component or not args.hash_target) else []):
            for m in pso.structs[s].members:
                if type_class(m.type_id) not in ("enum", "bitset"):
                    continue
                e = pso.enums.get(m.referent_hash)
                if e is None:
                    continue
                for idx, vh in e.values:
                    if namer.db is not None and namer.db.resolve_lit32(vh):
                        known[vh] = namer.db.resolve_lit32(vh)
                        if not args.include_named:
                            continue
                    targets[vh].add("")
                    where[vh].append(f"enum {pd.h32(e.name_hash)}[{idx}] ({namer.component_label(s)}+0x{m.offset:X})")
    if not targets:
        print("no targets")
        return 1
    if args.decoys:
        # calibration: same number of targets and the same prefix sets, but random hashes
        import random
        rng = random.Random(args.seed)
        pref_sets = [targets[h] for h in sorted(targets)]
        targets = defaultdict(set)
        where = defaultdict(list)
        known = {}
        for i in range(args.decoys):
            h = rng.getrandbits(32)
            targets[h].update(pref_sets[i % len(pref_sets)])
            where[h].append(f"(decoy {i})")
    # --- vocabulary ---
    words: List[str] = []
    if not args.no_builtin:
        words += list(PROBE_CORE_WORDS if args.core else PROBE_WORDS)
        vocab = list(hr.STANDARD_RAGE_VOCAB) if args.rage_vocab else []
        for doc in namer.layouts.values():  # confirmed layout names only (hypothesis names are guesses)
            vocab += [e["name"] for e in doc.get("fields", {}).values()
                      if isinstance(e, dict) and "name" in e and e.get("status") == "confirmed"]
        words += phrase_vocab(vocab, max_len=args.phrases) if args.phrases else [t for n in vocab for t in camel_tokens(n)]
    words += _read_lines(args.words)
    words = list(dict.fromkeys(words))
    exact = list(hr.STANDARD_RAGE_VOCAB) + list(PROBE_FLAG_NAMES) + _read_lines(args.names)
    hits, st = probe_names(dict(targets), words, depth=args.depth, back=args.back, exact=exact,
                           lower_first=args.lower_first)
    rows = []
    for h in sorted(hits, key=lambda x: where[x]):
        rows.append({"hash": pd.h32(h), "where": where[h], "known": known.get(h), "names": hits[h]})
    st["exact_candidates"] = len(exact)
    if args.json:
        print(json.dumps({"stats": st, "hits": rows}, indent=2))
        return 0
    print(f"targets {st['targets']}  words {st['words']}  depth {st['depth']} (back {st['back']})  "
          f"prefixes {','.join(repr(p) for p in st['prefixes'])}")
    print(f"candidates {st['candidates']:,} combinatorial + {len(exact)} exact; forward nodes {st['forward_nodes']:,}; "
          f"expected chance 32-bit hits {st['expected_chance_hits']:.3f}")
    for r in rows:
        kn = f"  [known: {r['known']}]" if r["known"] else ""
        print(f"  {r['hash']}  {', '.join(r['names'])}  @ {'; '.join(r['where'])}{kn}")
    print(f"hit hashes {len(rows)}")
    return 0


def _field_rows(cat: Catalog, namer: Namer, sh: int, inherit: bool) -> List[Dict[str, Any]]:
    """Per-leaf statistics of one component (top-level: per absolute leaf; nested: per member)."""
    groups: Dict[Tuple, Dict[str, Any]] = {}
    for rec in cat.records:
        for comp, _owner in cat.components_of(rec, inherit):
            for lf in flatten_component(cat, comp):
                if comp.struct_hash == sh:
                    # out-of-line leaves (array / map elements) are pooled over element indices
                    key: Tuple = ("top", lf.abs_offset if lf.abs_offset is not None else -1,
                                  _star(leaf_label(namer, lf, cat.pso)) if lf.abs_offset is None else "")
                elif lf.container_hash == sh:
                    key = ("nested", lf.local_offset, lf.member.index)
                else:
                    continue
                g = groups.get(key)
                if g is None:
                    name, status, src = namer.member_name(lf.container_hash, lf.member)
                    off = lf.abs_offset if comp.struct_hash == sh else lf.local_offset
                    g = groups[key] = {
                        "offset": None if off is None else f"+0x{off:X}", "sort": (off if off is not None else 1 << 30,
                                                                                   key[2] if key[0] == "top" else ""),
                        "label": (key[2] or leaf_label(namer, lf, cat.pso)) if comp.struct_hash == sh
                        else namer.seg_name(lf.container_hash, lf.member),
                        "container": pd.h32(lf.container_hash), "type": lf.member.type_name,
                        "member_hash": pd.h32(lf.member.name_hash), "name": name, "status": status,
                        "records": set(), "lanes": defaultdict(list), "nonnum": Counter()}
                g["records"].add(rec.index)
                lanes = numeric_lanes(lf)
                if lanes and lf.member.type_id not in pd._BITSET_WORD_BITS:
                    for ln, v in lanes.items():
                        g["lanes"][ln].append(v)
                else:
                    g["nonnum"][hashable_value(lf)] += 1
    rows = []
    for g in sorted(groups.values(), key=lambda g: g["sort"]):
        row = {k: v for k, v in g.items() if k not in ("records", "lanes", "nonnum", "sort")}
        row["records"] = len(g["records"])
        row["lanes"] = {(ln or "value"): summarize(vs) for ln, vs in sorted(g["lanes"].items())}
        if g["nonnum"]:
            row["non_numeric"] = {"count": sum(g["nonnum"].values()), "distinct": len(g["nonnum"]),
                                  "most_common": g["nonnum"].most_common(1)[0]}
        rows.append(row)
    # schema members of sh that never appear as a leaf: containers (struct / array / map) and helpers
    sd = cat.pso.structs.get(sh)
    if sd is not None:
        seen = {(int(r["offset"][1:], 16) if r["offset"] else None, r["member_hash"]) for r in rows}
        seen_hashes = {r["member_hash"] for r in rows}
        helpers = _helper_indices(sd)
        for m in sorted(sd.members, key=lambda m: (m.offset, m.index)):
            if (m.offset, pd.h32(m.name_hash)) in seen or (
                    m.name_hash != pd.ANON_MEMBER_HASH and pd.h32(m.name_hash) in seen_hashes):
                continue
            name, status, _src = namer.member_name(sh, m)
            kind = "helper" if (m.index in helpers and m.name_hash == pd.ANON_MEMBER_HASH) else "container"
            rows.append({"offset": f"+0x{m.offset:X}", "label": name or pd.h32(m.name_hash), "container": pd.h32(sh),
                         "type": m.type_name, "member_hash": pd.h32(m.name_hash), "name": name, "status": status,
                         "records": 0, "lanes": {}, "kind": kind, "member_index": m.index,
                         "referent": pd.h32(m.referent_hash) if m.type_id == 0x05 else None})
    return rows


def schema_member_status(namer: Namer, sd: pd.PsoStructDef) -> Counter:
    """Count a struct's schema members: anonymous helpers vs confirmed / hypothesis / unknown names."""
    helpers = _helper_indices(sd)
    out: Counter = Counter()
    for m in sd.members:
        if m.name_hash == pd.ANON_MEMBER_HASH and m.index in helpers:
            out["helper"] += 1
        else:
            out[namer.member_name(sd.name_hash, m)[1]] += 1
    return out


def _star(label: str) -> str:
    """Replace element indices '[3]' by '[*]' (pool array / map elements)."""
    out, i = [], 0
    while i < len(label):
        if label[i] == "[":
            j = label.find("]", i)
            if j > i and label[i + 1:j].isdigit():
                out.append("[*]")
                i = j + 1
                continue
        out.append(label[i])
        i += 1
    return "".join(out)


def cmd_fields(args: argparse.Namespace) -> int:
    cat, namer = _setup(args)
    sh = namer.parse_component(args.component)
    rows = _field_rows(cat, namer, sh, args.inherit)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return 0
    sd = cat.pso.structs.get(sh)
    print(f"component {namer.component_label(sh)} ({pd.h32(sh)})  size {sd.size if sd else '?'}  "
          f"members {len(sd.members) if sd else '?'}  leaf rows {len(rows)}{'  (inherit)' if args.inherit else ''}")
    st = Counter(r["status"] for r in rows)
    print("leaf rows by status: " + ", ".join(f"{k} {v}" for k, v in sorted(st.items())))
    if sd is not None:
        ms = schema_member_status(namer, sd)
        print(f"schema members {len(sd.members)}: " + ", ".join(f"{k} {v}" for k, v in sorted(ms.items())))
    for r in rows:
        stc = {"confirmed": "C", "hypothesis": "H", "unknown": " "}[r["status"]]
        nm = r["name"] or r["label"]
        if r.get("kind"):
            ref = f" -> {r['referent']}" if r.get("referent") else ""
            print(f"  {r['offset'] or '-':>7} {r['type']:<18} {r['member_hash']} {stc} {nm:<44} ({r['kind']}{ref})")
            continue
        if r["lanes"]:
            for ln, s in r["lanes"].items():
                lab = nm if ln == "value" else f"{nm}.{ln}"
                if not s["count"]:
                    continue
                print(f"  {r['offset'] or '-':>7} {r['type']:<18} {r['member_hash']} {stc} {lab:<44} n {s['count']:>4} "
                      f"min {s['min']:<10g} max {s['max']:<10g} med {s['median']:<10g} distinct {s['distinct']}")
        else:
            nn = r.get("non_numeric", {})
            mc = nn.get("most_common", ("", 0))
            print(f"  {r['offset'] or '-':>7} {r['type']:<18} {r['member_hash']} {stc} {nm:<44} n {nn.get('count', 0):>4} "
                  f"distinct {nn.get('distinct', 0)}  most common x{mc[1]}: {str(mc[0])[:60]}")
    return 0


def cmd_bits(args: argparse.Namespace) -> int:
    cat, namer = _setup(args)
    fs = parse_field_spec(namer, args.field)
    per_bit: Counter = Counter()
    words: Counter = Counter()
    n = 0
    nbits = 0
    examples: Dict[int, List[str]] = defaultdict(list)
    tagged: Dict[int, List[str]] = defaultdict(list)  # --records: every record per bit (name<parent)
    nonzero = 0
    set_words: List[List[int]] = []
    seen = set()
    enum_hash: Optional[int] = None
    for rec, _lane, _v, lf in _collect(cat, namer, fs, args.inherit):
        if lf.member.type_id not in pd._BITSET_WORD_BITS or (rec.index, lf.path) in seen:
            continue
        seen.add((rec.index, lf.path))
        enum_hash = lf.member.referent_hash
        n += 1
        raw = raw_bitset_hex(lf) or ""
        words[raw] += 1
        wb = pd._BITSET_WORD_BITS[lf.member.type_id]
        ws = [int(x, 16) for x in raw.split()]
        nbits = max(nbits, len(ws) * wb)
        nonzero += any(ws)
        set_words.append([wi * wb + b for wi, w in enumerate(ws) for b in range(wb) if w >> b & 1])
        for wi, w in enumerate(ws):
            for b in range(wb):
                if w >> b & 1:
                    bit = wi * wb + b
                    per_bit[bit] += 1
                    if len(examples[bit]) < args.examples:
                        examples[bit].append(namer.model_name(rec.key))
                    if args.records:
                        tagged[bit].append(record_tag(namer, rec))
    edef = cat.pso.enums.get(enum_hash) if enum_hash is not None else None
    n_enum = len(edef.values) if edef is not None else None
    outside = sum(1 for bits in set_words if n_enum is not None and any(b >= n_enum for b in bits))

    def bit_name(b: int) -> Optional[str]:
        vh = edef.value_to_hash.get(b) if edef is not None else None
        return namer.enum_value_name(enum_hash, b, vh) if enum_hash is not None else None

    def bit_hash(b: int) -> Optional[str]:
        vh = edef.value_to_hash.get(b) if edef is not None else None
        return pd.h32(vh) if vh is not None else None

    res = {"field": args.field, "values": n, "bits": nbits, "distinct_words": len(words),
           "enum": pd.h32(enum_hash) if enum_hash is not None else None,
           "per_bit": {str(b): {"count": per_bit[b], "value_hash": bit_hash(b), "name": bit_name(b),
                                "examples": examples[b]} for b in sorted(per_bit)},
           "most_common_words": words.most_common(args.top or 10)}
    if args.records:
        res.update({"nonzero": nonzero, "enum_values": n_enum, "values_with_bit_outside_enum": outside})
        for b in sorted(per_bit):
            res["per_bit"][str(b)]["records"] = tagged[b]
    if args.json:
        print(json.dumps(res, indent=2))
        return 0
    if not n:
        print(f"no bitset values for {args.field}")
        return 1
    print(f"field {args.field}  values {n}  bit width {nbits}  distinct words {len(words)}"
          f"{'  (inherit)' if args.inherit else ''}")
    if args.records:
        print(f"  non-zero {nonzero}  enum values {n_enum if n_enum is not None else '?'}  "
              f"values with a bit outside the enum {outside if n_enum is not None else '?'}")
        hi_bit = max([b + 1 for b in per_bit] + [n_enum or 0])
        for b in range(hi_bit):
            print(f"  bit {b:>2}  {bit_hash(b) or '':<10} {bit_name(b) or '?':<32} set in {per_bit[b]:>4}  "
                  f"{', '.join(tagged[b]) or '-'}")
    else:
        for b in sorted(per_bit):
            print(f"  bit {b:>2}  {bit_hash(b) or '':<10} {bit_name(b) or '?':<32} set in {per_bit[b]:>4}  "
                  f"e.g. {', '.join(examples[b])}")
    print("  most common words: " + ", ".join(f"{w} x{c}" for w, c in words.most_common(args.top or 10)))
    return 0


RATING_METRICS = ("fSpeedRating", "fAccelerationRating", "fBrakesRating", "fHandlingRating", "fOverallRating")
PERF_METRICS = ("topSpeed", "accelZeroTwenty", "accelZeroSixty", "brakingSixtyZero", "turnRadius", "maxGforceLateral")


def load_ratings(common_rpf: str) -> Dict[str, Dict[str, float]]:
    """common.rpf CVehiclePerformanceMaps + CVehicleBaseRatingsAndEstimatesMap (via vehicle_frag_analyzer)."""
    import vehicle_frag_analyzer as vfa  # local import: only `correlate` needs it
    return vfa.load_common_vehicle_perf(common_rpf)


def correlate_table(values: Dict[int, float], metrics: Dict[int, Dict[str, float]],
                    names: Iterable[str]) -> List[Dict[str, Any]]:
    """values: record key -> field value; metrics: record key -> {metric: value}. Spearman per metric."""
    out = []
    for mname in names:
        pairs = [(v, metrics[k][mname]) for k, v in values.items() if k in metrics and mname in metrics[k]]
        xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
        out.append({"metric": mname, "n": len(pairs), "spearman": spearman(xs, ys), "pearson": pearson(xs, ys),
                    "distinct_x": len(set(xs))})
    return out


def cmd_correlate(args: argparse.Namespace) -> int:
    cat, namer = _setup(args)
    common = gta6_paths.resolve_archive(args.common_rpf, args.game_dir, "common.rpf")
    perf = load_ratings(common)
    if not perf:
        raise SystemExit(f"error: no ratings/perf entries read from {common}")
    metrics: Dict[int, Dict[str, float]] = {}
    for name, vals in perf.items():
        k = hr.joaat_lower(name)
        if cat.find(k):
            metrics[k] = vals
    against = args.against or list(RATING_METRICS[:4]) + ["topSpeed", "accelZeroSixty", "brakingSixtyZero"]
    specs: List[Tuple[str, FieldSpec]] = []
    if args.field:
        specs = [(f, parse_field_spec(namer, f)) for f in args.field]
    else:
        sh = namer.parse_component(args.component)
        for r in _field_rows(cat, namer, sh, args.inherit):
            for ln, s in r["lanes"].items():
                if s.get("count") and s.get("distinct", 0) > 1 and r["offset"]:
                    spec = f"{pd.h32(sh)}.{r['offset']}" + ("" if ln == "value" else f".{ln}")
                    specs.append((spec, parse_field_spec(namer, spec)))
    results = []
    for spec, fs in specs:
        vals: Dict[int, float] = {}
        multi = 0
        lab = ""
        for rec, _lane, v, lf in _collect(cat, namer, fs, args.inherit):
            if v is None:
                continue
            lab = lab or leaf_label(namer, lf, cat.pso)
            if rec.key in vals:
                multi += 1
                continue
            vals[rec.key] = v
        rows = correlate_table(vals, metrics, against)
        results.append({"field": spec, "label": lab, "records_with_field": len(vals),
                        "joined": sum(1 for k in vals if k in metrics), "extra_leaves_ignored": multi, "metrics": rows})
    summary = {"common_rpf_entries": len(perf), "joined_to_records": len(metrics),
               "inherit": bool(args.inherit), "against": against}
    if args.json:
        print(json.dumps({"summary": summary, "results": results}, indent=2))
        return 0
    print(f"common.rpf entries {len(perf)}; joined to a handling record (joaat_lower(name) == key) {len(metrics)}"
          f"{'; inherit' if args.inherit else '; direct components only'}")
    print(f"{'field':<34} {'label':<30} {'N':>4} " + " ".join(f"{m[:13]:>13}" for m in against))
    for r in results:
        cells = []
        for m in r["metrics"]:
            cells.append(f"{'-' if m['spearman'] is None else format(m['spearman'], '+.3f')}/{m['n']}".rjust(13))
        print(f"{r['field']:<34} {r['label'][:30]:<30} {r['joined']:>4} " + " ".join(cells))
    print("cells: Spearman rho / N (pairs with both values); '-' = constant or N < 3")
    return 0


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
    p.add_argument("--hist", type=int, default=0, help="Show the N most common values with counts")
    p.add_argument("--by-value", action="store_true",
                   help="List every distinct value with its count and records (vectors without a lane, "
                        "bitsets and strings/hashes are grouped by whole value)")
    p.add_argument("--max-names", type=int, default=0, help="--by-value: at most N names per value (0 = all)")
    p.add_argument("--parents", action="store_true", help="--by-value: show records as name<parent")
    p.add_argument("--carrying", action="append", metavar="COMP",
                   help="Only records that carry COMP, own or via the parent chain (repeatable)")
    p.add_argument("--lacking", action="append", metavar="COMP",
                   help="Only records that do not carry COMP, own or via the parent chain (repeatable)")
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
    p = sub.add_parser("fields", parents=[common, inh],
                       help="Per-member table of one component: offset/type/hash/name/status + value range")
    p.add_argument("--component", required=True, help="Layout label or 0xSTRUCTHASH (top-level or nested)")
    p.set_defaults(func=cmd_fields)
    p = sub.add_parser("bits", parents=[common, inh], help="Per-bit set counts of a bitset field")
    p.add_argument("--field", required=True, help="COMPONENT.FIELD of a BITSET member")
    p.add_argument("--examples", type=int, default=4, help="Example models per bit")
    p.add_argument("--top", type=int, default=10, help="Most common raw words to show")
    p.add_argument("--records", action="store_true",
                   help="List every record per bit (name<parent), every enum bit incl. unset ones, and the "
                        "non-zero / bit-outside-enum counts")
    p.set_defaults(func=cmd_bits)
    p = sub.add_parser("probe", parents=[common],
                       help="Brute-force member names: joaat_lit(prefix + words) against schema member hashes")
    p.add_argument("--component", action="append",
                   help="Target members of this component and every struct nested in it (repeatable; "
                        "default: every struct in the schema)")
    p.add_argument("--hash-target", action="append", help="Extra target hash 0xXXXXXXXX (repeatable)")
    p.add_argument("--words", action="append", help="Word list file (whitespace separated, # comments; repeatable)")
    p.add_argument("--names", action="append", help="Whole-name candidate file, tried as-is (repeatable)")
    p.add_argument("--no-builtin", action="store_true", help="Do not use the built-in word list / layout-name tokens")
    p.add_argument("--rage-vocab", action="store_true",
                   help="Also add CamelCase tokens of hash_resolver.STANDARD_RAGE_VOCAB (bigger, noisier)")
    p.add_argument("--lower-first", action="store_true", help="With prefix '', also try a lower-case first word")
    p.add_argument("--core", action="store_true", help="Use the smaller built-in core word list (for --depth 4)")
    p.add_argument("--enum-values", action="store_true",
                   help="Also target the value hashes of enums / bitsets used by the target structs")
    p.add_argument("--decoys", type=int, default=0,
                   help="Calibration: replace the targets by N random hashes (same prefix sets) to see what "
                        "chance hits look like")
    p.add_argument("--seed", type=int, default=52, help="Random seed for --decoys")
    p.add_argument("--phrases", type=int, default=0,
                   help="Use vocab phrases of up to N CamelCase words instead of single tokens (0 = tokens)")
    p.add_argument("--depth", type=int, default=2, help="Max words after the prefix (default 2)")
    p.add_argument("--back", type=int, default=1, help="Words matched backwards from the hash (0-2, default 1)")
    p.add_argument("--prefixes", default=None, help="Comma list of prefixes for every target (default: by type)")
    p.add_argument("--any-prefix", action="store_true", help="Try every known prefix on every member type")
    p.add_argument("--include-named", action="store_true", help="Also probe members that already have a confirmed name")
    p.set_defaults(func=cmd_probe)
    p = sub.add_parser("correlate", parents=[common, inh],
                       help="Spearman correlation of a field vs common.rpf ratings / performance estimates")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--field", action="append", help="COMPONENT.FIELD (repeatable)")
    g.add_argument("--component", help="Every varying numeric leaf of this component")
    p.add_argument("--against", action="append", choices=RATING_METRICS + PERF_METRICS,
                   help="Metric (repeatable; default: 4 ratings + topSpeed, accelZeroSixty, brakingSixtyZero)")
    p.add_argument("--common-rpf", default=None, help=gta6_paths.archive_help("common.rpf", "common.rpf"))
    p.set_defaults(func=cmd_correlate)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "dump" and not (args.model or args.hash or args.index is not None):
        raise SystemExit("error: dump needs --model, --hash or --index")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
