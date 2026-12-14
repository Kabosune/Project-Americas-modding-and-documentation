#!/usr/bin/env python3
"""Vehicle handling at runtime: static evidence in the exe + offline snapshot/dump search.

Subcommands:
    static       Handling struct descriptors in game_scarlett_master.exe (the PSO struct
                 hashes of the handling record and its components), their accessor leaves,
                 the 4-slot vtables those leaves sit in, the Clone slot's allocation size,
                 the two handling lookup leaves (by entity id / by archetype index) with a
                 histogram of where their argument is loaded from, and which functions that
                 touch a handling component use which lookup. Addresses, offsets and counts
                 only - no instruction text.
    descriptors  Decode the static RAGE 9 parser struct descriptors (head + head+0x08
                 member tables + enum tables) in .data for handling structs, and cross-check
                 hashes, offsets, types, bitset bit counts and enum values against the
                 shipped handling PSO schema (tools/handling_inspect.py). RVAs, hashes,
                 types and default values only.
    ids          Offline, on Fireball-Core `state_scan` snapshots (fb_state_scan/1, see
                 tools/state_scan_diff.py): u32 slots that hold a typed entity id (id type in
                 bits 17..21, default type 2 = the vehicle id type used by the handling
                 lookup) and follow the labelled player state - absent on foot, the same
                 while in the same vehicle, different for another vehicle. --ptr does the
                 same for 8-aligned qword pointers.
    find         Offline, on any raw memory dump (.bin plus the VA of its first byte): every
                 f32 / u32 / u64 / byte-pattern / vtable-pointer hit, and (--refs) every
                 qword in the dump that points at or just before a hit (struct bases).

All addresses are RVAs (exe) or VAs (dumps). Everything this tool reports about game
structures is a hypothesis until a live session confirms it; see
docs/vehicle_runtime_handling.md. Stdlib only. `static`/`descriptors` reuse
exe_addrmap.AddrImage and handling_inspect; `ids` reuses state_scan_diff's snapshot reader.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import math
import os
import random
import struct
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gta6_paths  # noqa: E402

TOOL = "vehicle_runtime_scan"
EXE_NAME = "game_scarlett_master.exe"

# Handling PSO struct name hashes (data.rpf handling PSO, docs/vehicle_shatter_and_tuning.md §4)
# with the struct size the PSO schema gives, where a doc states it.
HANDLING_STRUCTS: List[Tuple[str, int, Optional[int]]] = [
    ("HandlingRecord", 0x90779A14, 72),
    ("BasePhysics", 0xB4E0F8B0, 208),
    ("DrivetrainTraction", 0xEDF48412, 528),
    ("EngineFluids", 0x88D3A1A3, 352),
    ("TopSpeed", 0x0DA11ED9, 40),
    ("Suspension", 0xBDAF2DC0, None),
    ("Damage", 0x7475B8EA, None),
    ("FlyingHandling", 0x6D59C63D, None),
    ("BikeHandling", 0x53C1E998, None),
]

# Lookup leaves found by T057 (Hypothesis names): typed entity id -> per-id handling set,
# archetype s16 handling index -> global handling record array.
DEFAULT_ID_LOOKUP = 0x04FE37F0
DEFAULT_INDEX_LOOKUP = 0x05289D30

ID_TYPE_SHIFT = 17
ID_TYPE_MASK = 0x1F << ID_TYPE_SHIFT  # 0x003E0000
ID_INDEX_MASK = (1 << ID_TYPE_SHIFT) - 1  # 0x0001FFFF

# ---------------------------------------------------------------------------
# RAGE 9 static parser descriptor constants (parStructureStaticData / parMember*)
# ---------------------------------------------------------------------------

PAR_STRUCT_ALIGN_MASK = 0x0380
PAR_STRUCT_ALIGN_SHIFT = 7
PAR_STRUCT_FLAG_VIRTUAL = 0x0400

PAR_ENUM_FLAG_CONSECUTIVE_ZERO = 0x0008
PAR_ENUM_ENTRY_SIZE = 12  # packed {u32 name_hash, i64 value}

# parMemberType::Enum (byte at record +0x1C) -> (name, fixed record byte size)
PAR_MEMBER_TYPES: Dict[int, Tuple[str, int]] = {
    0x00: ("BOOL", 44),
    0x05: ("S32", 44),
    0x07: ("FLOAT", 44),
    0x0B: ("STRING", 40),
    0x0C: ("STRUCT", 92),
    0x0D: ("ARRAY", 64),
    0x0E: ("ENUM", 55),
    0x0F: ("BITSET", 55),
    0x10: ("MAP", 68),
    0x13: ("VEC3V", 52),
    0x14: ("VEC3V_ALT", 52),
    0x22: ("GUID_REF", 36),
    0x24: ("VEC4V", 52),
}

# (par_type, par_subtype) -> (pso_type_id, pso_type_name)
PAR_TYPE_TO_PSO: Dict[Tuple[int, int], Tuple[int, str]] = {
    (0x00, 0x00): (0x01, "BOOL"),
    (0x05, 0x00): (0x14, "S32"),
    (0x07, 0x00): (0x21, "FLOAT"),
    (0x0B, 0x07): (0x4A, "ATFINALHASHSTRING"),
    (0x0B, 0x0B): (0x4D, "ATHASHSTRING32"),
    (0x0B, 0x0E): (0x4F, "ATHASHSTRING64"),
    (0x0C, 0x00): (0x05, "STRUCT"),
    (0x0C, 0x03): (0x07, "POINTER64"),
    (0x0D, 0x00): (0x52, "ARRAY_ATARRAY"),
    (0x0D, 0x01): (0x53, "ARRAY_ATFIXEDARRAY"),
    (0x0D, 0x0A): (0x5C, "ARRAY_ATVECTOR"),
    (0x0E, 0x01): (0x62, "ENUM32"),
    (0x0F, 0x00): (0x65, "BITSET32"),
    (0x10, 0x03): (0x75, "MAP_ATFLATHASHMAP"),
    (0x13, 0x00): (0x31, "VEC3V"),
    (0x14, 0x00): (0x33, "VEC3V_ALT"),
    (0x22, 0x00): (0x08, "GUID_REF"),
    (0x24, 0x00): (0x34, "VEC4V"),
}

_SCALAR_F64_TYPES = (0x00, 0x05, 0x07)
_VECTOR_F32_TYPES = (0x13, 0x14, 0x24)
_HASH_NS_SUBTYPES = ((0x0B, 0x0B), (0x0B, 0x0E))
_MAX_MEMBER_DEPTH = 4


# ---------------------------------------------------------------------------
# Byte-level helpers (pure; unit-tested)
# ---------------------------------------------------------------------------


def is_rip_qword_return(code: bytes, pos: int) -> bool:
    """True if `code[pos:pos+8]` is the 8-byte accessor shape: REX.W 8B /r rax,[rip+disp32] ; ret."""
    return len(code) >= pos + 8 and code[pos : pos + 3] == b"\x48\x8b\x05" and code[pos + 7] == 0xC3


def alloc_size_before_call(code: bytes, code_rva: int, max_scan: int = 0x40) -> Optional[Tuple[int, int]]:
    """First `mov ecx, imm32 ; call rel32` (B9 imm32 E8 rel32) in the first `max_scan` bytes.

    Returns (imm32, call_target_rva) or None. This is the shape of `operator new(size)`
    at the start of a Clone/factory method.
    """
    end = min(len(code) - 10, max_scan)
    for p in range(0, max(end, 0) + 1):
        if code[p] == 0xB9 and code[p + 5] == 0xE8:
            imm = struct.unpack_from("<I", code, p + 1)[0]
            rel = struct.unpack_from("<i", code, p + 6)[0]
            return imm, code_rva + p + 10 + rel
    return None


def ecx_load_before(code: bytes, site: int) -> Optional[Tuple[str, int]]:
    """Memory load into ecx/rcx that ends exactly at `site` (the call's E8 byte).

    Recognised shapes (optional REX 0x40-0x4F with REX.R = 0; ModRM reg = 1, mod = 01/10):
      8B /r            mov ecx|rcx, [base+disp]       -> kind "mov32" / "mov64"
      0F BF / 0F B7 /r movsx / movzx ecx, word [...]  -> kind "movsx16" / "movzx16"
      0F BE / 0F B6 /r movsx / movzx ecx, byte [...]  -> kind "movsx8" / "movzx8"
    Returns (kind, signed displacement) or None. Heuristic: byte shapes only.
    """
    best = None
    for disp_len in (1, 4):
        for sib in (0, 1):
            for opc in (b"\x8b", b"\x0f\xbf", b"\x0f\xb7", b"\x0f\xbe", b"\x0f\xb6"):
                n_modrm = site - disp_len - sib - 1
                start = n_modrm - len(opc)
                if start < 0:
                    continue
                if code[start:n_modrm] != opc:
                    continue
                modrm = code[n_modrm]
                mod, reg, rm = modrm >> 6, (modrm >> 3) & 7, modrm & 7
                if reg != 1 or mod != (1 if disp_len == 1 else 2):
                    continue
                if (rm == 4) != bool(sib):
                    continue
                rex = code[start - 1] if start >= 1 and 0x40 <= code[start - 1] <= 0x4F else None
                if rex is not None and rex & 0x4:
                    continue  # REX.R: reg would be r9, not rcx
                dpos = site - disp_len
                disp = code[dpos] - 256 * (code[dpos] >> 7) if disp_len == 1 else struct.unpack_from("<i", code, dpos)[0]
                if opc == b"\x8b":
                    kind = "mov64" if rex is not None and rex & 0x8 else "mov32"
                else:
                    kind = {b"\x0f\xbf": "movsx16", b"\x0f\xb7": "movzx16", b"\x0f\xbe": "movsx8", b"\x0f\xb6": "movzx8"}[opc]
                cand = (kind, disp)
                if best is None:
                    best = cand
    return best


def lookup_constants(code: bytes) -> Dict[str, List[int]]:
    """Immediates/displacements of the shapes the typed-id lookup leaf is built from.

      25 imm32            and eax, imm32        -> "and_eax"   (id type mask)
      3D imm32            cmp eax, imm32        -> "cmp_eax"   (expected type << 17)
      81 E1 imm32         and ecx, imm32        -> "and_ecx"   (id index mask)
      83 C1 imm8          add ecx, imm8         -> "add_ecx"   (component column)
      48 0F AF /r mod=10  imul r64, [r+disp32]  -> "imul_disp" (pool stride field)
      48 03 /r mod=10     add r64, [r+disp32]   -> "add_disp"  (pool base field)
    Byte shapes only; every match is listed in code order.
    """
    out: Dict[str, List[int]] = {k: [] for k in ("and_eax", "cmp_eax", "and_ecx", "add_ecx", "imul_disp", "add_disp")}
    n = len(code)
    for p in range(n):
        b = code[p]
        if b == 0x25 and p + 5 <= n:
            out["and_eax"].append(struct.unpack_from("<I", code, p + 1)[0])
        elif b == 0x3D and p + 5 <= n:
            out["cmp_eax"].append(struct.unpack_from("<I", code, p + 1)[0])
        elif b == 0x81 and p + 6 <= n and code[p + 1] == 0xE1:
            out["and_ecx"].append(struct.unpack_from("<I", code, p + 2)[0])
        elif b == 0x83 and p + 3 <= n and code[p + 1] == 0xC1:
            out["add_ecx"].append(code[p + 2])
        elif b == 0x48 and p + 8 <= n and code[p + 1 : p + 3] == b"\x0f\xaf" and code[p + 3] >> 6 == 2 and code[p + 3] & 7 != 4:
            out["imul_disp"].append(struct.unpack_from("<i", code, p + 4)[0])
        elif b == 0x48 and p + 7 <= n and code[p + 1] == 0x03 and code[p + 2] >> 6 == 2 and code[p + 2] & 7 != 4:
            out["add_disp"].append(struct.unpack_from("<i", code, p + 3)[0])
    return out


def is_typed_id(v: int, id_type: int) -> bool:
    return v != 0 and v != 0xFFFFFFFF and (v & ID_TYPE_MASK) == (id_type << ID_TYPE_SHIFT) and (v >> 22) == 0


# ---------------------------------------------------------------------------
# Parser descriptor decoders (pure; unit-tested on synthetic bytes)
# ---------------------------------------------------------------------------


@dataclass
class ParEnumDesc:
    rva: int
    values_rva: Optional[int]
    name_hash: int
    count: int
    flags: int
    consecutive_zero: bool
    values: List[Tuple[int, int]]  # [(value, name_hash)] matching pso_decode.PsoEnumDef order
    sentinel_ok: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rva": f"0x{self.rva:08X}",
            "values_rva": f"0x{self.values_rva:08X}" if self.values_rva is not None else None,
            "name_hash": f"0x{self.name_hash:08X}",
            "count": self.count,
            "flags": f"0x{self.flags:04X}",
            "consecutive_zero": self.consecutive_zero,
            "sentinel_ok": self.sentinel_ok,
            "values": [{"value": v, "name_hash": f"0x{h:08X}"} for v, h in self.values],
        }


@dataclass
class ParMemberDesc:
    rva: int
    index: Optional[int]
    offset: Optional[int]
    name_hash: int
    type_id: int
    subtype_id: int
    type_name: str
    pso_type_id: Optional[int]
    pso_type_name: Optional[str]
    flags1: int
    flags2: int
    extra: int
    record_size: Optional[int]
    prefix_nonzero: bool = False
    default: Any = None
    enum_desc: Optional[ParEnumDesc] = None
    bitset_num_bits: Optional[int] = None
    array_elem_size: Optional[int] = None
    array_fixed_count: Optional[int] = None
    array_elem: Optional["ParMemberDesc"] = None
    array_cb_rva: Optional[int] = None
    map_key: Optional["ParMemberDesc"] = None
    map_val: Optional["ParMemberDesc"] = None
    map_cb1_rva: Optional[int] = None
    map_cb2_rva: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "rva": f"0x{self.rva:08X}",
            "index": self.index,
            "offset": f"+0x{self.offset:X}" if self.offset is not None else None,
            "offset_int": self.offset,
            "name_hash": f"0x{self.name_hash:08X}",
            "type_id": f"0x{self.type_id:02X}",
            "subtype_id": f"0x{self.subtype_id:02X}",
            "type_name": self.type_name,
            "pso_type": self.pso_type_name,
            "flags1": f"0x{self.flags1:04X}",
            "flags2": f"0x{self.flags2:04X}",
            "extra": self.extra,
            "record_size": self.record_size,
            "default": self.default,
        }
        if self.enum_desc is not None:
            d["enum_hash"] = f"0x{self.enum_desc.name_hash:08X}"
            d["enum_rva"] = f"0x{self.enum_desc.rva:08X}"
            d["enum_count"] = self.enum_desc.count
        if self.bitset_num_bits is not None:
            d["bitset_num_bits"] = self.bitset_num_bits
        if self.array_elem_size is not None:
            d["array_elem_size"] = self.array_elem_size
        if self.array_fixed_count is not None:
            d["array_fixed_count"] = self.array_fixed_count
        if self.array_elem is not None:
            d["array_elem"] = self.array_elem.to_dict()
        if self.array_cb_rva is not None:
            d["array_cb_rva"] = f"0x{self.array_cb_rva:08X}"
        if self.map_key is not None:
            d["map_key"] = self.map_key.to_dict()
        if self.map_val is not None:
            d["map_val"] = self.map_val.to_dict()
        if self.map_cb1_rva is not None:
            d["map_cb1_rva"] = f"0x{self.map_cb1_rva:08X}"
        if self.map_cb2_rva is not None:
            d["map_cb2_rva"] = f"0x{self.map_cb2_rva:08X}"
        return d


@dataclass
class ParStructDesc:
    head_rva: int
    mt_rva: int
    struct_hash: int
    size: int
    flags: int
    has_virtuals: bool
    align: int
    mt_header_byte: int
    member_count: int
    members: List[ParMemberDesc] = field(default_factory=list)
    mt_bytes_exact: bool = False
    mt_byte_size: int = 0
    mt_gaps: List[Tuple[int, int]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "head_rva": f"0x{self.head_rva:08X}",
            "mt_rva": f"0x{self.mt_rva:08X}",
            "struct_hash": f"0x{self.struct_hash:08X}",
            "size": self.size,
            "flags": f"0x{self.flags:04X}",
            "has_virtuals": self.has_virtuals,
            "align": self.align,
            "mt_header_byte": self.mt_header_byte,
            "member_count": self.member_count,
            "mt_bytes_exact": self.mt_bytes_exact,
            "mt_byte_size": self.mt_byte_size,
            "members": [m.to_dict() for m in self.members],
        }


def decode_enum_desc(read_fn: Callable[[int, int], bytes], dir64: Dict[int, int], rva: int) -> ParEnumDesc:
    """Decode a 32-byte parEnumData descriptor in .data and its 12-byte value entries."""
    b = read_fn(rva, 0x20)
    if len(b) < 0x20:
        raise ValueError(f"truncated parEnumData at 0x{rva:08X}")
    values_rva = dir64.get(rva)
    name_hash, count, flags = struct.unpack_from("<IHH", b, 0x18)
    values: List[Tuple[int, int]] = []
    sentinel_ok = False
    if values_rva is not None:
        vb = read_fn(values_rva, (count + 1) * PAR_ENUM_ENTRY_SIZE)
        if len(vb) >= count * PAR_ENUM_ENTRY_SIZE:
            for k in range(count):
                vh, val = struct.unpack_from("<Iq", vb, k * PAR_ENUM_ENTRY_SIZE)
                values.append((val, vh))
        if len(vb) >= (count + 1) * PAR_ENUM_ENTRY_SIZE:
            sh, sv = struct.unpack_from("<Iq", vb, count * PAR_ENUM_ENTRY_SIZE)
            sentinel_ok = (sh == 0 and sv == -1)
    return ParEnumDesc(
        rva=rva,
        values_rva=values_rva,
        name_hash=name_hash,
        count=count,
        flags=flags,
        consecutive_zero=bool(flags & PAR_ENUM_FLAG_CONSECUTIVE_ZERO),
        values=values,
        sentinel_ok=sentinel_ok,
    )


def decode_member_record(
    read_fn: Callable[[int, int], bytes],
    dir64: Dict[int, int],
    rva: int,
    *,
    index: Optional[int] = None,
    struct_offset: Optional[int] = None,
    depth: int = 0,
    enum_cache: Optional[Dict[int, ParEnumDesc]] = None,
) -> ParMemberDesc:
    """Decode one parMember* static record inside a member-table blob."""
    hdr = read_fn(rva, 0x24)
    if len(hdr) < 0x24:
        raise ValueError(f"truncated member record at 0x{rva:08X}")
    name_hash = struct.unpack_from("<I", hdr, 0x18)[0]
    type_id = hdr[0x1C]
    subtype_id = hdr[0x1D]
    flags1, flags2, extra = struct.unpack_from("<HHH", hdr, 0x1E)
    tinfo = PAR_MEMBER_TYPES.get(type_id)
    type_name = tinfo[0] if tinfo else f"TYPE_0x{type_id:02X}"
    rec_size = tinfo[1] if tinfo else None
    pso_info = PAR_TYPE_TO_PSO.get((type_id, subtype_id))
    b = read_fn(rva, rec_size) if rec_size is not None else hdr
    mem = ParMemberDesc(
        rva=rva,
        index=index,
        offset=struct_offset,
        name_hash=name_hash,
        type_id=type_id,
        subtype_id=subtype_id,
        type_name=type_name,
        pso_type_id=pso_info[0] if pso_info else None,
        pso_type_name=pso_info[1] if pso_info else None,
        flags1=flags1,
        flags2=flags2,
        extra=extra,
        record_size=rec_size,
        prefix_nonzero=any(hdr[:0x18]),
    )
    if rec_size is None or len(b) < rec_size:
        return mem
    if type_id in _SCALAR_F64_TYPES:
        raw_d = struct.unpack_from("<d", b, 0x24)[0]
        if type_id == 0x00:
            mem.default = bool(raw_d) if raw_d in (0.0, 1.0) else raw_d
        elif type_id == 0x05:
            mem.default = int(raw_d) if math.isfinite(raw_d) and raw_d.is_integer() else raw_d
        else:
            mem.default = raw_d
    elif type_id in _VECTOR_F32_TYPES:
        vals = list(struct.unpack_from("<4f", b, 0x24))
        mem.default = vals if type_id == 0x24 else vals[:3]
    elif type_id in (0x0E, 0x0F):
        mem.default = struct.unpack_from("<q", b, 0x24)[0]
        ep = dir64.get(rva + 0x2C)
        if ep is not None:
            if enum_cache is not None and ep in enum_cache:
                mem.enum_desc = enum_cache[ep]
            else:
                ed = decode_enum_desc(read_fn, dir64, ep)
                if enum_cache is not None:
                    enum_cache[ep] = ed
                mem.enum_desc = ed
        if type_id == 0x0F:
            mem.bitset_num_bits = struct.unpack_from("<H", b, 0x34)[0]
    elif type_id == 0x0D:
        esz, aux_lo, aux_hi = struct.unpack_from("<III", b, 0x24)
        mem.array_elem_size = esz
        if subtype_id == 0x01:  # fixed-size array
            mem.array_fixed_count = aux_hi
        mem.array_cb_rva = dir64.get(rva + 0x38)
        ep = dir64.get(rva + 0x30)
        if ep is not None and depth < _MAX_MEMBER_DEPTH:
            mem.array_elem = decode_member_record(read_fn, dir64, ep, depth=depth + 1, enum_cache=enum_cache)
    elif type_id == 0x10:
        mem.map_cb1_rva = dir64.get(rva + 0x24)
        mem.map_cb2_rva = dir64.get(rva + 0x2C)
        kp = dir64.get(rva + 0x34)
        vp = dir64.get(rva + 0x3C)
        if kp is not None and depth < _MAX_MEMBER_DEPTH:
            mem.map_key = decode_member_record(read_fn, dir64, kp, depth=depth + 1, enum_cache=enum_cache)
        if vp is not None and depth < _MAX_MEMBER_DEPTH:
            mem.map_val = decode_member_record(read_fn, dir64, vp, depth=depth + 1, enum_cache=enum_cache)
    return mem


def _collect_mt_intervals(mem: ParMemberDesc, mt_rva: int, out: List[Tuple[int, int]], seen: set) -> None:
    if mem.rva in seen or mem.record_size is None:
        return
    seen.add(mem.rva)
    rel = mem.rva - mt_rva
    out.append((rel, rel + mem.record_size))
    if mem.array_elem is not None:
        _collect_mt_intervals(mem.array_elem, mt_rva, out, seen)
    if mem.map_key is not None:
        _collect_mt_intervals(mem.map_key, mt_rva, out, seen)
    if mem.map_val is not None:
        _collect_mt_intervals(mem.map_val, mt_rva, out, seen)


def decode_struct_desc(
    read_fn: Callable[[int, int], bytes],
    dir64: Dict[int, int],
    head_rva: int,
    *,
    enum_cache: Optional[Dict[int, ParEnumDesc]] = None,
) -> ParStructDesc:
    """Decode a parStructureStaticData header at `head_rva` and its `head+0x08` member table."""
    hdr = read_fn(head_rva, 0x1A)
    if len(hdr) < 0x1A:
        raise ValueError(f"truncated descriptor head at 0x{head_rva:08X}")
    mt_rva = dir64.get(head_rva + 0x08)
    if mt_rva is None:
        raise ValueError(f"descriptor head 0x{head_rva:08X}+0x08 has no DIR64 relocation")
    struct_hash, size, flags = struct.unpack_from("<IIH", hdr, 0x10)
    mhdr = read_fn(mt_rva, 3)
    if len(mhdr) < 3:
        raise ValueError(f"truncated member table at 0x{mt_rva:08X}")
    mt_b0 = mhdr[0]
    cnt = struct.unpack_from("<H", mhdr, 1)[0]
    offs_raw = read_fn(mt_rva + 3, cnt * 2)
    hoffs_raw = read_fn(head_rva + 0x1A, cnt * 4)
    if len(offs_raw) < cnt * 2 or len(hoffs_raw) < cnt * 4:
        raise ValueError(f"truncated offset tables for struct 0x{struct_hash:08X}")
    rec_offs = struct.unpack(f"<{cnt}H", offs_raw)
    mem_offs = struct.unpack(f"<{cnt}I", hoffs_raw)

    members: List[ParMemberDesc] = []
    intervals: List[Tuple[int, int]] = [(0, 3 + cnt * 2)]
    seen: set = set()
    for i in range(cnt):
        m = decode_member_record(
            read_fn, dir64, mt_rva + rec_offs[i], index=i, struct_offset=mem_offs[i], enum_cache=enum_cache
        )
        members.append(m)
        _collect_mt_intervals(m, mt_rva, intervals, seen)

    intervals.sort()
    gaps: List[Tuple[int, int]] = []
    for (_, b0), (a1, _) in zip(intervals, intervals[1:]):
        if b0 != a1:
            gaps.append((b0, a1))
    mt_end = intervals[-1][1] if intervals else 3
    align_log2 = (flags & PAR_STRUCT_ALIGN_MASK) >> PAR_STRUCT_ALIGN_SHIFT
    return ParStructDesc(
        head_rva=head_rva,
        mt_rva=mt_rva,
        struct_hash=struct_hash,
        size=size,
        flags=flags,
        has_virtuals=bool(flags & PAR_STRUCT_FLAG_VIRTUAL),
        align=1 << align_log2,
        mt_header_byte=mt_b0,
        member_count=cnt,
        members=members,
        mt_bytes_exact=(len(gaps) == 0 and all(m.record_size is not None for m in members)),
        mt_byte_size=mt_end,
        mt_gaps=gaps,
    )


def crosscheck_struct_with_pso(desc: ParStructDesc, pso_struct: Any, pso_enums: Dict[int, Any]) -> Dict[str, Any]:
    """Compare one decoded exe ParStructDesc against a pso_decode.PsoStructDef & pso.enums."""
    anon_hash = 0x00000100
    pso_named = {m.name_hash: m for m in pso_struct.members if m.name_hash != anon_hash}
    exe_by_hash = {m.name_hash: m for m in desc.members}

    size_ok = desc.size == pso_struct.size
    align_ok = ((desc.flags & PAR_STRUCT_ALIGN_MASK) << 1) == pso_struct.flags
    first_off = desc.members[0].offset if desc.members else 0
    virt_ok = desc.has_virtuals == (first_off >= 8) if desc.members else True

    matched = 0
    offset_ok = 0
    type_ok = 0
    ns_checked = 0
    ns_ok = 0
    bitset_checked = 0
    bitset_ok = 0
    child_checked = 0
    child_type_ok = 0
    enum_checked = 0
    enum_ok = 0
    issues: List[str] = []

    def _check_enum(m: ParMemberDesc, pm: Any) -> None:
        nonlocal enum_checked, enum_ok
        if m.enum_desc is None or pm is None:
            return
        enum_checked += 1
        pe = pso_enums.get(m.enum_desc.name_hash)
        if m.enum_desc.name_hash == pm.referent_hash and pe is not None and m.enum_desc.values == list(pe.values):
            enum_ok += 1
        else:
            issues.append(f"enum mismatch on 0x{m.name_hash:08X}")

    for m in desc.members:
        pm = pso_named.get(m.name_hash)
        if pm is None:
            issues.append(f"exe-only member 0x{m.name_hash:08X} @ +0x{m.offset:X}")
            continue
        matched += 1
        if m.offset == pm.offset:
            offset_ok += 1
        else:
            issues.append(f"offset mismatch 0x{m.name_hash:08X}: exe +0x{m.offset:X} != pso +0x{pm.offset:X}")
        if m.pso_type_id == pm.type_id:
            type_ok += 1
        else:
            issues.append(f"type mismatch 0x{m.name_hash:08X}: exe ({m.type_id:#x},{m.subtype_id:#x}) != pso {pm.type_id:#x}")
        if (m.type_id, m.subtype_id) in _HASH_NS_SUBTYPES:
            ns_checked += 1
            if m.extra == pm.sub_type:
                ns_ok += 1
            else:
                issues.append(f"namespace mismatch 0x{m.name_hash:08X}: exe {m.extra} != pso {pm.sub_type}")
        if m.type_id == 0x0F:
            bitset_checked += 1
            if m.bitset_num_bits == pm.flags:
                bitset_ok += 1
            else:
                issues.append(f"bitset bits mismatch 0x{m.name_hash:08X}: exe {m.bitset_num_bits} != pso {pm.flags}")
        if m.type_id in (0x0E, 0x0F):
            _check_enum(m, pm)
        if m.type_id == 0x0D and m.array_elem is not None and pm.flags < len(pso_struct.members):
            em = pso_struct.members[pm.flags]
            child_checked += 1
            if m.array_elem.pso_type_id == em.type_id:
                child_type_ok += 1
            else:
                issues.append(f"array elem type mismatch 0x{m.name_hash:08X}")
            _check_enum(m.array_elem, em)
        if m.type_id == 0x10 and m.map_key is not None and m.map_val is not None:
            km = pso_struct.members[pm.referent_hash & 0xFFFF]
            vm = pso_struct.members[(pm.referent_hash >> 16) & 0xFFFF]
            child_checked += 2
            if m.map_key.pso_type_id == km.type_id:
                child_type_ok += 1
            else:
                issues.append(f"map key type mismatch 0x{m.name_hash:08X}")
            if m.map_val.pso_type_id == vm.type_id:
                child_type_ok += 1
            else:
                issues.append(f"map val type mismatch 0x{m.name_hash:08X}")
            _check_enum(m.map_key, km)
            _check_enum(m.map_val, vm)

    pso_only = [(mh, pm.offset) for mh, pm in pso_named.items() if mh not in exe_by_hash]
    return {
        "struct_hash": desc.struct_hash,
        "size_ok": size_ok,
        "align_ok": align_ok,
        "virt_ok": virt_ok,
        "mt_bytes_exact": desc.mt_bytes_exact,
        "exe_members": len(desc.members),
        "pso_named": len(pso_named),
        "matched": matched,
        "offset_ok": offset_ok,
        "type_ok": type_ok,
        "ns_checked": ns_checked,
        "ns_ok": ns_ok,
        "bitset_checked": bitset_checked,
        "bitset_ok": bitset_ok,
        "child_checked": child_checked,
        "child_type_ok": child_type_ok,
        "enum_checked": enum_checked,
        "enum_ok": enum_ok,
        "pso_only": pso_only,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# static
# ---------------------------------------------------------------------------


def _load_image(args):
    import exe_addrmap  # noqa: WPS433 (lazy: --help must not need the exe)

    path = args.exe or os.path.join(args.game_dir, EXE_NAME)
    if not os.path.isfile(path):
        raise SystemExit(f"error: executable not found: {path} (use --game-dir or --exe)")
    return exe_addrmap, exe_addrmap.AddrImage(path)


def _raw_hits(img, needle: bytes) -> List[Tuple[str, int]]:
    out = []
    for sec in img.pe.sections:
        raw = img.data[sec.raw_ptr : sec.raw_ptr + sec.raw_size]
        p = raw.find(needle)
        while p >= 0:
            out.append((sec.name, sec.vaddr + p))
            p = raw.find(needle, p + 1)
    return out


def _bytes_at(img, rva: int, n: int) -> bytes:
    off = img.pe.rva_to_off(rva)
    return b"" if off is None else img.data[off : off + n]


def _u32(img, rva: int) -> Optional[int]:
    b = _bytes_at(img, rva, 4)
    return struct.unpack("<I", b)[0] if len(b) == 4 else None


class _RipIndex:
    """target -> [(hit_rva)] over exe_addrmap's RIP-relative operand index."""

    def __init__(self, img) -> None:
        hits, targets = img.riprel_index()
        order = sorted(range(len(targets)), key=targets.__getitem__)
        self.t = [targets[i] for i in order]
        self.h = [hits[i] for i in order]

    def to(self, lo: int, hi: Optional[int] = None) -> List[Tuple[int, int]]:
        hi = lo + 1 if hi is None else hi
        a, b = bisect.bisect_left(self.t, lo), bisect.bisect_left(self.t, hi)
        return [(self.t[k], self.h[k]) for k in range(a, b)]


def _owner(img, rva: int) -> Optional[Tuple[int, int]]:
    return img.owner(rva, with_leaves=True)


def _calls_to(img, target: int) -> List[int]:
    sites, callees = img.call_index(True)
    return [s for s, c in zip(sites, callees) if c == target]


def cmd_static(args) -> int:
    xam, img = _load_image(args)
    hx = xam.hx
    rip = _RipIndex(img)
    slots, slot_targets = img.reloc_index()
    dir64 = dict(zip(slots, slot_targets))
    by_target: Dict[int, List[int]] = {}
    for s, t in zip(slots, slot_targets):
        by_target.setdefault(t, []).append(s)
    text = img.section(".text")
    rows_out = []

    print("== 1. Handling struct descriptors (PSO struct hash as a u32 in the image)")
    print(f"{'struct':20s} {'hash':>10s} {'hits':>4s} {'hash_rva':>10s} {'section':8s} {'head':>10s} {'size':>5s} {'pso':>5s} {'members->':>10s} {'head_refs':>9s} {'fns':>4s}")
    heads: Dict[str, int] = {}
    for name, h, pso_size in HANDLING_STRUCTS:
        hits = _raw_hits(img, struct.pack("<I", h))
        if len(hits) != 1:
            print(f"{name:20s} {hx(h)} {len(hits):4d}  (expected exactly 1 hit; skipped)")
            continue
        sec, rva = hits[0]
        head = rva - 0x10
        size = _u32(img, rva + 4)
        mem = dir64.get(rva - 8)
        refs = rip.to(head)
        fns = {(_owner(img, hr) or (hr, hr))[0] for _, hr in refs}
        heads[name] = head
        print(f"{name:20s} {hx(h)} {len(hits):4d} {hx(rva)} {sec:8s} {hx(head)} {size:5d} {pso_size if pso_size else '-':>5} "
              f"{hx(mem) if mem is not None else '-':>10s} {len(refs):9d} {len(fns):4d}")
        rows_out.append(("descriptor", name, hx(h), hx(rva), hx(head), size, len(refs), len(fns)))

    print("\n== 2. Accessor leaves (8-byte `return [head]`), the vtable slot holding them, Clone allocation")
    print(f"{'struct':20s} {'accessor':>10s} {'slots':>5s} {'vtable':>10s} {'vt_refs':>7s} {'slot3':>10s} {'alloc':>6s} {'alloc_fn':>10s} {'=size':>5s}")
    vtables: Dict[str, int] = {}
    alloc_fns: Counter = Counter()
    for name, h, _ in HANDLING_STRUCTS:
        head = heads.get(name)
        if head is None:
            continue
        acc = None
        for _, hr in rip.to(head):
            if is_rip_qword_return(_bytes_at(img, hr - 3, 8), 0):
                acc = hr - 3
                break
        if acc is None:
            print(f"{name:20s} {'-':>10s}")
            continue
        holders = by_target.get(acc, [])
        vt = holders[0] - 8 if len(holders) == 1 and (holders[0] - 8) in dir64 else None
        vt_refs = len(rip.to(vt)) if vt is not None else 0
        slot3 = dir64.get(vt + 0x18) if vt is not None else None
        alloc = None
        if slot3 is not None and img.section_of(slot3) == ".text":
            alloc = alloc_size_before_call(_bytes_at(img, slot3, 0x50), slot3)
        size = _u32(img, head + 0x14)
        if alloc:
            alloc_fns[alloc[1]] += 1
        if vt is not None:
            vtables[name] = vt
        print(f"{name:20s} {hx(acc)} {len(holders):5d} {hx(vt) if vt is not None else '-':>10s} {vt_refs:7d} "
              f"{hx(slot3) if slot3 is not None else '-':>10s} {hex(alloc[0]) if alloc else '-':>6s} "
              f"{hx(alloc[1]) if alloc else '-':>10s} {('yes' if alloc and alloc[0] == size else 'no') if alloc else '-':>5s}")
        rows_out.append(("accessor", name, hx(acc), len(holders), hx(vt) if vt is not None else "", vt_refs,
                         hx(slot3) if slot3 is not None else "", hex(alloc[0]) if alloc else "", hx(alloc[1]) if alloc else ""))
    if alloc_fns:
        print("alloc call targets: " + ", ".join(f"{hx(a)} x{c}" for a, c in alloc_fns.most_common()))

    rec_vt = vtables.get("HandlingRecord")
    if rec_vt is not None:
        print(f"\nHandlingRecord vtable {hx(rec_vt)} is RIP-referenced by:")
        for _, hr in rip.to(rec_vt):
            fn = _owner(img, hr)
            ncall = len(_calls_to(img, fn[0])) if fn else 0
            ptrs = len(by_target.get(fn[0], [])) if fn else 0
            print(f"  {hx(hr)}  fn {hx(fn[0]) + '-' + hx(fn[1]) if fn else '(no .pdata/leaf)'}  E8 callers {ncall}  DIR64 slots {ptrs}")

    print("\n== 3. Lookup leaves: globals read, E8 call sites, where the ecx argument is loaded from")
    lookups = [("id-lookup", args.id_lookup), ("index-lookup", args.index_lookup)]
    tcode = img.data[text.raw_ptr : text.raw_ptr + min(text.raw_size, text.vsize)]
    sites_all, callees_all = img.call_index(True)
    rnd = random.Random(args.seed)
    lookup_callers: Dict[str, set] = {}
    for label, fn_rva in lookups:
        fn = _owner(img, fn_rva)
        if fn is None:
            print(f"{label}: {hx(fn_rva)} is not a .pdata function or E8 leaf")
            continue
        hits, targets = img.riprel_index()
        lo, hi = bisect.bisect_left(hits, fn[0]), bisect.bisect_left(hits, fn[1])
        globs = sorted({targets[i] for i in range(lo, hi)})
        sites = _calls_to(img, fn[0])
        lookup_callers[label] = {(_owner(img, s) or (s, s))[0] for s in sites}
        hist: Counter = Counter()
        for s in sites:
            hist[ecx_load_before(tcode, s - text.vaddr)] += 1
        print(f"{label} {hx(fn[0])}-{hx(fn[1])}: globals {', '.join(hx(g) + ' ' + img.section_of(g) for g in globs)}")
        consts = {k: v for k, v in lookup_constants(_bytes_at(img, fn[0], fn[1] - fn[0])).items() if v}
        if consts:
            print("  constants: " + "; ".join(f"{k} " + ",".join(hex(x) for x in v) for k, v in consts.items()))
        print(f"  E8 call sites {len(sites)} from {len(lookup_callers[label])} functions; argument load right before the call:")
        for key, c in hist.most_common(args.limit):
            print(f"    {c:5d}  {'(no recognised load)' if key is None else f'{key[0]:8s} [reg{key[1]:+#x}]'}")
        top = next((k for k, _ in hist.most_common() if k is not None), None)
        if top is not None:
            ctrl_n = min(args.control, len(sites_all))
            pick = rnd.sample(range(len(sites_all)), ctrl_n)
            ctrl = sum(1 for i in pick if callees_all[i] != fn[0] and ecx_load_before(tcode, sites_all[i] - text.vaddr) == top)
            share = 100.0 * hist[top] / max(len(sites), 1)
            print(f"  {top[0]} [reg{top[1]:+#x}] before {hist[top]} of {len(sites)} sites ({share:.1f}%); "
                  f"control: {ctrl} of {ctrl_n} random E8 sites to other callees ({100.0 * ctrl / max(ctrl_n, 1):.1f}%, seed {args.seed})")
        rows_out.append(("lookup", label, hx(fn[0]), len(sites), len(lookup_callers[label]),
                         " ".join(hx(g) for g in globs), ";".join(f"{k}:{c}" for k, c in hist.most_common())))

    print("\n== 4. Functions that RIP-reference a handling descriptor head, by lookup used")
    cons = set()
    for name, head in heads.items():
        for _, hr in rip.to(head):
            fn = _owner(img, hr)
            if fn is not None:
                cons.add(fn[0])
    idc = lookup_callers.get("id-lookup", set())
    ixc = lookup_callers.get("index-lookup", set())
    print(f"  functions {len(cons)}; call id-lookup {len(cons & idc)}; call index-lookup {len(cons & ixc)}; "
          f"both {len(cons & idc & ixc)}; neither {len(cons - idc - ixc)}")
    for f in sorted(cons & idc & ixc):
        print(f"  both: {hx(f)}; DIR64 slots holding it: " + (", ".join(hx(s) for s in by_target.get(f, [])) or "-"))
    print(f"  any function calling both lookups: {len(idc & ixc)} -> " + ", ".join(hx(f) for f in sorted(idc & ixc)))
    rows_out.append(("consumers", len(cons), len(cons & idc), len(cons & ixc), len(cons & idc & ixc), len(cons - idc - ixc)))

    print("\n== 5. Non-zero imm32 stores (C7 05) into the index-lookup globals' neighbourhood (+-0x200)")
    fn = _owner(img, args.index_lookup)
    if fn is not None:
        hits, targets = img.riprel_index()
        lo, hi = bisect.bisect_left(hits, fn[0]), bisect.bisect_left(hits, fn[1])
        for g in sorted({targets[i] for i in range(lo, hi)}):
            for t, hr in rip.to(g - 0x200, g + 0x200):
                b = _bytes_at(img, hr - 2, 10)
                if b[:2] == b"\xc7\x05":
                    imm = struct.unpack_from("<I", b, 6)[0]
                    if imm == 0:
                        continue
                    owner = _owner(img, hr)
                    print(f"  [{hx(t)}] (= {hx(g)}{t - g:+#x}) := {imm:#010x}  in {hx(owner[0]) if owner else '-'}")
            break  # the neighbourhood is shared; one pass is enough

    if args.out:
        out = gta6_paths.ensure_out_dir(args.out, args.game_dir)
        path = os.path.join(out, "vehicle_runtime_static.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for r in rows_out:
                w.writerow(r)
        print(f"\nWrote {path}")
    return 0


# ---------------------------------------------------------------------------
# descriptors (RAGE 9 static parStructureStaticData / parMember* tables)
# ---------------------------------------------------------------------------


def find_struct_descriptors(img, dir64: Dict[int, int], struct_sizes: Dict[int, int]) -> Dict[int, int]:
    """Locate unique `.data` parStructureStaticData heads for `{struct_hash: expected_size}`."""
    data_sec = img.section(".data")
    raw = img.data[data_sec.raw_ptr : data_sec.raw_ptr + data_sec.raw_size]
    out: Dict[int, int] = {}
    for sh, expected_sz in struct_sizes.items():
        needle = struct.pack("<I", sh)
        p = raw.find(needle)
        hits: List[int] = []
        while p >= 0:
            rva = data_sec.vaddr + p
            if (rva - 8) in dir64 and p + 8 <= len(raw) and struct.unpack_from("<I", raw, p + 4)[0] == expected_sz:
                hits.append(rva - 0x10)
            p = raw.find(needle, p + 1)
        if len(hits) == 1:
            out[sh] = hits[0]
    return out


def _format_default(m: ParMemberDesc) -> str:
    if m.type_id == 0x00:
        return "true" if m.default is True else ("false" if m.default is False else f"{m.default:g}")
    if m.type_id == 0x05:
        return str(m.default)
    if m.type_id == 0x07:
        return f"{m.default:g}"
    if m.type_id in _VECTOR_F32_TYPES and isinstance(m.default, list):
        return "(" + ", ".join(f"{x:g}" for x in m.default) + ")"
    if m.type_id == 0x0E:
        eh = f"0x{m.enum_desc.name_hash:08X}" if m.enum_desc else "-"
        return f"{m.default} (enum {eh})"
    if m.type_id == 0x0F:
        eh = f"0x{m.enum_desc.name_hash:08X}" if m.enum_desc else "-"
        return f"{m.default} (bits={m.bitset_num_bits}, enum {eh})"
    if m.type_id == 0x0B:
        return f"ns={m.extra}" if (m.type_id, m.subtype_id) in _HASH_NS_SUBTYPES else "-"
    if m.type_id == 0x0D:
        et = m.array_elem.pso_type_name or m.array_elem.type_name if m.array_elem else "?"
        fc = f" x{m.array_fixed_count}" if m.array_fixed_count is not None else ""
        return f"elem={et} ({m.array_elem_size}B{fc})"
    if m.type_id == 0x10:
        kt = m.map_key.pso_type_name or m.map_key.type_name if m.map_key else "?"
        vt = m.map_val.pso_type_name or m.map_val.type_name if m.map_val else "?"
        return f"map<{kt}, {vt}>"
    return "-"


def _collect_pso_ranges(cat) -> Dict[Tuple[int, int], Tuple[float, float, int]]:
    import handling_inspect as hi  # noqa: WPS433

    buckets: Dict[Tuple[int, int], List[float]] = defaultdict(list)
    for rec in cat.records:
        for comp in rec.components:
            for lf in hi.flatten_component(cat, comp):
                lanes = hi.numeric_lanes(lf)
                if "" in lanes:
                    buckets[(lf.container_hash, lf.member.name_hash)].append(lanes[""])
    return {k: (min(vs), max(vs), len(vs)) for k, vs in buckets.items()}


def _resolve_struct_spec(spec: str, namer, pso) -> int:
    s = spec.strip()
    for name, sh, _ in HANDLING_STRUCTS:
        if name.lower() == s.lower():
            return sh
    if namer is not None and s.lower() in namer.label_to_hash:
        return namer.label_to_hash[s.lower()]
    try:
        sh = int(s, 16)
    except ValueError:
        raise SystemExit(f"error: unknown struct {spec!r} (use a name like BasePhysics or 0xHASH)")
    if pso is not None and sh not in pso.structs:
        # Allow any .data struct hash if user explicitly passes hex
        return sh
    return sh


def cmd_descriptors(args) -> int:
    import handling_inspect as hi  # noqa: WPS433
    import hash_resolver as hr  # noqa: WPS433
    import pso_decode as pd  # noqa: WPS433

    xam, img = _load_image(args)
    slots, slot_targets = img.reloc_index()
    dir64 = dict(zip(slots, slot_targets))
    read_fn = lambda rva, n: _bytes_at(img, rva, n)

    data_rpf = gta6_paths.resolve_archive(args.data_rpf, args.game_dir, hi.DEFAULT_REL)
    pso = hi.load_pso(data_rpf, args.pso_offset)
    cat = hi.Catalog(pso)
    db = None
    if not args.no_resolver:
        db = hr.HashDatabase()
        db.load_standard_vocab()
        cpath = hr.default_cache_path()
        if os.path.isfile(cpath):
            db.load_cache(cpath, index_64=False)
    namer = hi.Namer(hi.load_layouts(), db)
    static_labels = {sh: name for name, sh, _ in HANDLING_STRUCTS}

    def label_of(sh: int) -> str:
        if sh in static_labels:
            return static_labels[sh]
        return namer.component_label(sh)

    # Locate all real handling PSO structs in .data (skip synthetic 0x100..0x11E Swiss-table helpers)
    synthetic = sorted(sh for sh in pso.structs if sh < 0x1000)
    real_sizes = {sh: sd.size for sh, sd in pso.structs.items() if sh >= 0x1000}
    heads = find_struct_descriptors(img, dir64, real_sizes)
    enum_cache: Dict[int, ParEnumDesc] = {}

    if args.verify:
        top_structs = set()
        nested_structs = set()
        for r in cat.records:
            for c in r.components:
                top_structs.add(c.struct_hash)
                for lf in hi.flatten_component(cat, c):
                    # skip synthetic map helpers exposed by handling_inspect map flattening (T052)
                    if lf.container_hash != c.struct_hash and lf.container_hash in real_sizes:
                        nested_structs.add(lf.container_hash)

        descs: Dict[int, ParStructDesc] = {}
        xchecks: List[Dict[str, Any]] = []
        type_pairs: Counter = Counter()
        bad_floats = 0
        bad_vecs = 0
        nonzero_prefix = 0
        struct_rec_rvas: List[int] = []

        def _audit_member(m: ParMemberDesc) -> None:
            nonlocal bad_floats, bad_vecs, nonzero_prefix
            if m.prefix_nonzero:
                nonzero_prefix += 1
            type_pairs[(m.type_id, m.subtype_id)] += 1
            if m.type_id == 0x07 and (not isinstance(m.default, float) or not math.isfinite(m.default)):
                bad_floats += 1
            if m.type_id in _VECTOR_F32_TYPES and (not isinstance(m.default, list) or any(not math.isfinite(x) for x in m.default)):
                bad_vecs += 1
            if m.type_id == 0x0C:
                struct_rec_rvas.append(m.rva)
            if m.array_elem is not None:
                _audit_member(m.array_elem)
            if m.map_key is not None:
                _audit_member(m.map_key)
            if m.map_val is not None:
                _audit_member(m.map_val)

        for sh in sorted(heads):
            d = decode_struct_desc(read_fn, dir64, heads[sh], enum_cache=enum_cache)
            descs[sh] = d
            for m in d.members:
                _audit_member(m)
            xchecks.append(crosscheck_struct_with_pso(d, pso.structs[sh], pso.enums))

        # Check RIP refs to +0x24 of all STRUCT (0x0C) member records
        rip = _RipIndex(img)
        struct_rip_24 = sum(1 for rva in struct_rec_rvas if rip.to(rva + 0x24))

        # Check enum sentinel & consecutive-zero flag rule
        enums_all = list(enum_cache.values())
        enum_sentinel_ok = sum(1 for e in enums_all if e.sentinel_ok)
        enum_consec_ok = sum(
            1 for e in enums_all if e.consecutive_zero == ([v for v, _ in e.values] == list(range(e.count)))
        )
        enum_pso_exact = sum(
            1 for e in enums_all if e.name_hash in pso.enums and e.values == list(pso.enums[e.name_hash].values)
        )

        # Check known inherited base struct (0xCA59C20B for 0xCDAFF092)
        base_inherited_resolved = 0
        pso_only_total = sum(len(x["pso_only"]) for x in xchecks)
        pso_only_structs = [x for x in xchecks if x["pso_only"]]
        if len(pso_only_structs) == 1 and pso_only_structs[0]["struct_hash"] == 0xCDAFF092:
            base_heads = find_struct_descriptors(img, dir64, {0xCA59C20B: 24})
            if 0xCA59C20B in base_heads:
                bdesc = decode_struct_desc(read_fn, dir64, base_heads[0xCA59C20B], enum_cache=enum_cache)
                bset = {(m.name_hash, m.offset) for m in bdesc.members}
                base_inherited_resolved = sum(1 for pair in pso_only_structs[0]["pso_only"] if pair in bset)

        n_real = len(real_sizes)
        n_found = len(heads)
        tot_exe_m = sum(x["exe_members"] for x in xchecks)
        tot_pso_m = sum(x["pso_named"] for x in xchecks)
        tot_match = sum(x["matched"] for x in xchecks)
        tot_off_ok = sum(x["offset_ok"] for x in xchecks)
        tot_type_ok = sum(x["type_ok"] for x in xchecks)
        tot_ns = sum(x["ns_checked"] for x in xchecks)
        tot_ns_ok = sum(x["ns_ok"] for x in xchecks)
        tot_bs = sum(x["bitset_checked"] for x in xchecks)
        tot_bs_ok = sum(x["bitset_ok"] for x in xchecks)
        tot_ch = sum(x["child_checked"] for x in xchecks)
        tot_ch_ok = sum(x["child_type_ok"] for x in xchecks)

        report = {
            "pso_structs_total": len(pso.structs),
            "synthetic_helper_structs": len(synthetic),
            "real_structs": n_real,
            "descriptors_found": n_found,
            "top_matched": sum(1 for s in top_structs if s in heads),
            "top_total": len(top_structs),
            "nested_matched": sum(1 for s in nested_structs if s in heads),
            "nested_total": len(nested_structs),
            "size_ok": sum(1 for x in xchecks if x["size_ok"]),
            "align_ok": sum(1 for x in xchecks if x["align_ok"]),
            "virt_ok": sum(1 for x in xchecks if x["virt_ok"]),
            "mt_bytes_exact": sum(1 for x in xchecks if x["mt_bytes_exact"]),
            "mt_header_byte_zero": sum(1 for d in descs.values() if d.mt_header_byte == 0),
            "exe_members": tot_exe_m,
            "pso_named_members": tot_pso_m,
            "member_hash_matched": tot_match,
            "member_offset_matched": tot_off_ok,
            "member_type_matched": tot_type_ok,
            "hash_namespace_matched": [tot_ns_ok, tot_ns],
            "bitset_num_bits_matched": [tot_bs_ok, tot_bs],
            "child_type_matched": [tot_ch_ok, tot_ch],
            "pso_only_members": pso_only_total,
            "base_inherited_resolved": base_inherited_resolved,
            "enums_decoded": len(enums_all),
            "enums_pso_total": len(pso.enums),
            "enums_exact_match": enum_pso_exact,
            "enums_sentinel_ok": enum_sentinel_ok,
            "enums_consec_flag_ok": enum_consec_ok,
            "struct_0x0c_total": len(struct_rec_rvas),
            "struct_0x0c_rip_at_0x24": struct_rip_24,
            "nonzero_24b_prefix": nonzero_prefix,
            "bad_floats": bad_floats,
            "bad_vecs": bad_vecs,
            "distinct_type_subtype_pairs": len(type_pairs),
        }
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"Handling PSO structs: {len(pso.structs)} total ({n_real} real + {len(synthetic)} synthetic 0x100..0x{synthetic[-1]:X})")
            print(f"  .data descriptors found:   {n_found}/{n_real}  (top {report['top_matched']}/{report['top_total']}, nested {report['nested_matched']}/{report['nested_total']})")
            print(f"  size == PSO size:          {report['size_ok']}/{n_found}")
            print(f"  align ((u18&0x380)<<1):    {report['align_ok']}/{n_found}")
            print(f"  virtual (u18&0x400):       {report['virt_ok']}/{n_found}")
            print(f"  mem_table byte-exact:      {report['mt_bytes_exact']}/{n_found}  (mt[0]==0: {report['mt_header_byte_zero']}/{n_found})")
            print(f"  members (hash/off/type):   {tot_match}/{tot_exe_m} exe, offset {tot_off_ok}/{tot_match}, type {tot_type_ok}/{tot_match}  (PSO non-anon {tot_pso_m}; +{base_inherited_resolved}/{pso_only_total} inherited from 0xCA59C20B)")
            print(f"  hash namespaces (+0x22):   {tot_ns_ok}/{tot_ns}")
            print(f"  bitset num_bits (+0x34):   {tot_bs_ok}/{tot_bs}")
            print(f"  array/map child types:     {tot_ch_ok}/{tot_ch}")
            print(f"  enum/bitset tables:        {enum_pso_exact}/{len(enums_all)} exact vs LENM ({len(pso.enums)} in PSO); sentinel {enum_sentinel_ok}/{len(enums_all)}; flag 0x08==0..N-1 {enum_consec_ok}/{len(enums_all)}")
            print(f"  STRUCT (0x0C) +0x24 RIP:   {struct_rip_24}/{len(struct_rec_rvas)}")
            print(f"  24-B prefix non-zero:      {nonzero_prefix}; bad floats: {bad_floats}; bad vecs: {bad_vecs}; (type,sub) pairs: {len(type_pairs)}")
        if args.out:
            out = gta6_paths.ensure_out_dir(args.out, args.game_dir)
            path = os.path.join(out, "handling_descriptors_verify.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2)
            print(f"Wrote {path}", file=sys.stderr if args.json else sys.stdout)
        return 0

    pso_ranges = _collect_pso_ranges(cat) if args.with_pso_ranges else {}

    if args.all_handling:
        targets_sh = sorted(heads.keys())
    elif args.struct:
        targets_sh = [_resolve_struct_spec(s, namer, pso) for s in args.struct]
        extra_missing = {sh: pso.structs[sh].size for sh in targets_sh if sh not in heads and sh in pso.structs}
        if extra_missing:
            heads.update(find_struct_descriptors(img, dir64, extra_missing))
    else:
        targets_sh = [sh for _, sh, _ in HANDLING_STRUCTS]

    decoded_out = []
    for sh in targets_sh:
        head_rva = heads.get(sh)
        if head_rva is None:
            print(f"warning: no unique .data descriptor found for 0x{sh:08X}", file=sys.stderr)
            continue
        d = decode_struct_desc(read_fn, dir64, head_rva, enum_cache=enum_cache)
        sd = pso.structs.get(sh)
        xc = crosscheck_struct_with_pso(d, sd, pso.enums) if sd is not None else None
        pso_by_hash = {m.name_hash: m for m in sd.members if m.name_hash != pd.ANON_MEMBER_HASH} if sd is not None else {}
        d_dict = d.to_dict()
        d_dict["label"] = label_of(sh)
        if xc is not None:
            d_dict["pso_match"] = {
                "matched": xc["matched"],
                "exe_members": xc["exe_members"],
                "pso_named": xc["pso_named"],
                "offset_ok": xc["offset_ok"],
                "type_ok": xc["type_ok"],
            }
        for m, md in zip(d.members, d_dict["members"]):
            pm = pso_by_hash.get(m.name_hash)
            mname, mstat, _ = namer.member_name(sh, pm) if pm is not None else (None, "unknown", "")
            md["name"] = mname
            md["name_status"] = mstat
            if (sh, m.name_hash) in pso_ranges:
                lo, hi_v, n = pso_ranges[(sh, m.name_hash)]
                md["pso_range"] = {"min": lo, "max": hi_v, "count": n}
        decoded_out.append((d, d_dict, xc))

    if args.json:
        payload = [dd for _, dd, _ in decoded_out]
        print(json.dumps(payload, indent=2))
    elif args.all_handling:
        print(f"{'struct':10s} {'label':22s} {'head':10s} {'mt':10s} {'size':>4s} {'u18':6s} {'v':1s} {'al':>2s} {'mem':>3s} {'nz':>3s} {'pso':>7s} {'exact':5s}")
        for d, dd, xc in decoded_out:
            nz = sum(
                1 for m in d.members
                if (m.type_id in _SCALAR_F64_TYPES and bool(m.default))
                or (m.type_id in _VECTOR_F32_TYPES and isinstance(m.default, list) and any(x != 0.0 for x in m.default))
                or (m.type_id in (0x0E, 0x0F) and bool(m.default))
            )
            pm_s = f"{xc['matched']}/{xc['pso_named']}" if xc else "-"
            print(f"0x{d.struct_hash:08X} {dd['label'][:22]:22s} 0x{d.head_rva:08X} 0x{d.mt_rva:08X} {d.size:4d} "
                  f"0x{d.flags:04X} {'Y' if d.has_virtuals else 'N'} {d.align:2d} {d.member_count:3d} {nz:3d} {pm_s:>7s} "
                  f"{'ok' if d.mt_bytes_exact else 'GAP'}")
    else:
        for d, dd, xc in decoded_out:
            pm_s = f"  pso={xc['matched']}/{xc['pso_named']} (off {xc['offset_ok']}, type {xc['type_ok']})" if xc else ""
            print(f"\n== {dd['label']} (0x{d.struct_hash:08X})  head=0x{d.head_rva:08X}  mt=0x{d.mt_rva:08X}  "
                  f"size={d.size}  u18=0x{d.flags:04X} (virt={d.has_virtuals}, align={d.align})  "
                  f"members={d.member_count}  mt_bytes={d.mt_byte_size} ({'exact' if d.mt_bytes_exact else 'GAP'}){pm_s}")
            hdr_rng = f"  {'pso_range':24s}" if args.with_pso_ranges else ""
            print(f"  {'off':>6s}  {'hash':10s}  {'type':18s}  {'name':34s}  {'default':24s}{hdr_rng}")
            for m, md in zip(d.members, dd["members"]):
                t_s = m.pso_type_name or f"{m.type_name}(0x{m.type_id:02X}/{m.subtype_id:02X})"
                nm = md["name"] or "-"
                st = {"confirmed": "C", "hypothesis": "H", "unknown": " "}[md["name_status"]]
                rng_s = ""
                if args.with_pso_ranges:
                    r = md.get("pso_range")
                    rng_s = f"  [{r['min']:g} .. {r['max']:g}] (n={r['count']})" if r else "  -"
                print(f"  +0x{m.offset:03X}  0x{m.name_hash:08X}  {t_s:18s}  {st} {nm[:32]:32s}  {_format_default(m):24s}{rng_s}")

    if args.out:
        out = gta6_paths.ensure_out_dir(args.out, args.game_dir)
        path = os.path.join(out, "handling_descriptors.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump([dd for _, dd, _ in decoded_out], f, indent=2)
        print(f"Wrote {path}", file=sys.stderr if args.json else sys.stdout)
    return 0


# ---------------------------------------------------------------------------
# ids
# ---------------------------------------------------------------------------


def parse_states(items: Sequence[str]) -> Dict[int, str]:
    out: Dict[int, str] = {}
    for it in items or ():
        idx, _, st = it.partition("=")
        if not st:
            raise SystemExit(f"--state {it!r}: expected IDX=foot or IDX=car:<name>")
        st = st.strip()
        if st != "foot" and not st.startswith("car:"):
            raise SystemExit(f"--state {it!r}: state must be 'foot' or 'car:<name>'")
        out[int(idx, 0)] = st
    return out


def scan_ids(
    snaps, states: Dict[int, str], *, id_type: int = 2, ptr: bool = False, ptr_min: int = 0x10000, ptr_max: int = 1 << 47
) -> List[Tuple[int, Dict[str, int], Dict[str, int]]]:
    """Slots whose value follows the player state.

    Rules: every snapshot labelled car:<X> holds a valid value (typed id, or a 16-aligned
    pointer with --ptr) that is the same for every snapshot of X and differs between
    different X; no `foot` snapshot holds any of the car values. Needs >= 1 car label.
    Returns [(rva, {car: value}, {foot_index: value})].
    """
    import state_scan_diff as ssd  # noqa: WPS433

    labelled = [s for s in snaps if s.index in states]
    if not any(states[s.index].startswith("car:") for s in labelled):
        raise SystemExit("ids: label at least one snapshot as car:<name> (see --state)")
    step = 8 if ptr else 4
    fmt = "<Q" if ptr else "<I"
    out = []
    for pos, blocks in ssd.iter_blocks(labelled):
        n = len(blocks[0])
        for off in range(0, n - step + 1, step):
            cars: Dict[str, int] = {}
            ok = True
            for s, b in zip(labelled, blocks):
                st = states[s.index]
                if not st.startswith("car:"):
                    continue
                v = struct.unpack_from(fmt, b, off)[0]
                valid = (ptr_min <= v < ptr_max and v % 16 == 0) if ptr else is_typed_id(v, id_type)
                if not valid or cars.setdefault(st, v) != v:
                    ok = False
                    break
            if not ok or len(set(cars.values())) != len(cars):
                continue
            foot: Dict[str, int] = {}
            for s, b in zip(labelled, blocks):
                if states[s.index] == "foot":
                    v = struct.unpack_from(fmt, b, off)[0]
                    if v in cars.values():
                        ok = False
                        break
                    foot[str(s.index)] = v
            if ok:
                out.append((labelled[0].pos_to_rva(pos + off), cars, foot))
    return out


def cmd_ids(args) -> int:
    import state_scan_diff as ssd  # noqa: WPS433

    snaps = ssd.load_snapshots(args.snapshots)
    err = ssd.check_same_layout(snaps)
    if err:
        raise SystemExit(f"ERROR: {err}")
    states = parse_states(args.state)
    for s in snaps:
        if s.index not in states and (s.label == "foot" or s.label.startswith("car:")):
            states[s.index] = s.label
    rows = scan_ids(snaps, states, id_type=args.id_type, ptr=args.ptr)
    cars = sorted({v for v in states.values() if v.startswith("car:")})
    kind = "qword pointer" if args.ptr else f"typed id (type {args.id_type})"
    print(f"{len(snaps)} snapshots, {len(states)} labelled ({', '.join(f'{k}={v}' for k, v in sorted(states.items()))})")
    print(f"{len(rows)} slots hold a {kind} that follows the player state")
    for rva, cv, fv in rows[: args.limit]:
        cells = "  ".join(f"{c}={cv[c]:#x}" + (f" (idx {cv[c] & ID_INDEX_MASK})" if not args.ptr else "") for c in cars if c in cv)
        foot = "  foot " + ",".join(f"{v:#x}" for v in fv.values()) if fv else ""
        print(f"  {rva:#010x}  {cells}{foot}")
    if len(rows) > args.limit:
        print(f"  ... {len(rows) - args.limit} more (raise --limit)")
    return 0


# ---------------------------------------------------------------------------
# find
# ---------------------------------------------------------------------------


def find_values(
    data_iter: Iterable[Tuple[int, bytes]],
    *,
    f32: Sequence[float] = (),
    eps: float = 0.0,
    u32: Sequence[int] = (),
    u64: Sequence[int] = (),
    patterns: Sequence[bytes] = (),
    align: int = 4,
) -> List[Tuple[int, str]]:
    """Hits as (file_offset, label). data_iter yields (file_offset, chunk) with chunks
    overlapping by at least max(pattern length, 8) - 1 bytes; duplicates are removed."""
    seen = set()
    out = []
    pats = list(patterns) + [struct.pack("<I", v) for v in u32] + [struct.pack("<Q", v) for v in u64]
    labels = [f"bytes:{p.hex()}" for p in patterns] + [f"u32:{v:#x}" for v in u32] + [f"u64:{v:#x}" for v in u64]
    for base, chunk in data_iter:
        for p, lab in zip(pats, labels):
            k = chunk.find(p)
            while k >= 0:
                pos = base + k
                if (pos % align == 0 or lab.startswith("bytes:")) and (pos, lab) not in seen:
                    seen.add((pos, lab))
                    out.append((pos, lab))
                k = chunk.find(p, k + 1)
        if f32:
            start = (-base) % 4
            for k in range(start, len(chunk) - 3, 4):
                v = struct.unpack_from("<f", chunk, k)[0]
                if math.isnan(v):
                    continue
                for want in f32:
                    if abs(v - want) <= eps * max(1.0, abs(want)) and (base + k, f"f32:{want:g}") not in seen:
                        seen.add((base + k, f"f32:{want:g}"))
                        out.append((base + k, f"f32:{want:g}"))
    out.sort()
    return out


def find_refs(data_iter: Iterable[Tuple[int, bytes]], base_va: int, hit_vas: Sequence[int], back: int) -> List[Tuple[int, int, int]]:
    """Qwords (8-aligned file offsets) whose value is in [hit - back, hit] for some hit VA.
    Returns (file_offset, value, hit_va)."""
    hv = sorted(set(hit_vas))
    seen = set()
    out = []
    for base, chunk in data_iter:
        start = (-base) % 8
        for k in range(start, len(chunk) - 7, 8):
            v = struct.unpack_from("<Q", chunk, k)[0]
            i = bisect.bisect_left(hv, v)
            if i < len(hv) and hv[i] - v <= back and (base + k) not in seen:
                seen.add(base + k)
                out.append((base + k, v, hv[i]))
    out.sort()
    return out


def iter_file(path: str, chunk: int = 1 << 20, overlap: int = 64) -> Iterable[Tuple[int, bytes]]:
    with open(path, "rb") as f:
        pos = 0
        prev = b""
        while True:
            b = f.read(chunk)
            if not b:
                break
            yield pos - len(prev), prev + b
            prev = b[-overlap:] if len(b) >= overlap else b
            pos += len(b)


def _int(s: str) -> int:
    return int(s, 0)


def cmd_find(args) -> int:
    base = args.base
    u64 = list(args.u64 or [])
    for rva in args.vtable or []:
        if args.image_base is None:
            raise SystemExit("--vtable needs --image-base (the title image base VA of the run that made the dump)")
        u64.append(args.image_base + rva)
    pats = [bytes.fromhex(h) for h in args.hex or []]
    hits = find_values(iter_file(args.dump), f32=args.f32 or [], eps=args.eps, u32=args.u32 or [], u64=u64, patterns=pats)
    print(f"{len(hits)} hits in {args.dump} (base VA {base:#x})")
    for off, lab in hits[: args.limit]:
        print(f"  {base + off:#018x}  (+{off:#x})  {lab}")
    if len(hits) > args.limit:
        print(f"  ... {len(hits) - args.limit} more (raise --limit)")
    if args.refs and hits:
        refs = find_refs(iter_file(args.dump), base, [base + o for o, _ in hits], args.back)
        print(f"{len(refs)} qwords point at a hit or up to {args.back:#x} bytes before one")
        for off, v, h in refs[: args.limit]:
            print(f"  {base + off:#018x} -> {v:#018x} (hit {h:#x} {v - h:+#x})")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("static", help="Handling descriptors, accessors, vtables and lookups in the exe")
    gta6_paths.add_game_dir_arg(p)
    gta6_paths.add_out_arg(p, TOOL, default=None, optional_value=True, help_text="Also write vehicle_runtime_static.csv here")
    p.add_argument("--exe", help=f"Explicit exe path (default: <game-dir>\\{EXE_NAME})")
    p.add_argument("--id-lookup", type=_int, default=DEFAULT_ID_LOOKUP, help="Entity-id lookup leaf RVA (default: %(default)#x)")
    p.add_argument("--index-lookup", type=_int, default=DEFAULT_INDEX_LOOKUP, help="Handling-index lookup leaf RVA (default: %(default)#x)")
    p.add_argument("--control", type=int, default=5000, help="Random E8 sites in the argument-load control (default: %(default)s)")
    p.add_argument("--seed", type=int, default=17, help="Control RNG seed (default: %(default)s)")
    p.add_argument("--limit", type=int, default=6, help="Histogram rows per lookup (default: %(default)s)")
    p.set_defaults(func=cmd_static)

    p = sub.add_parser("descriptors", help="Decode .data parser struct descriptors & member tables, cross-checked vs handling PSO")
    gta6_paths.add_game_dir_arg(p)
    gta6_paths.add_out_arg(p, TOOL, default=None, optional_value=True, help_text="Also write JSON report here")
    p.add_argument("--exe", help=f"Explicit exe path (default: <game-dir>\\{EXE_NAME})")
    p.add_argument("--data-rpf", help="Explicit data.rpf path (default: <game-dir>\\data.rpf)")
    p.add_argument("--pso-offset", type=_int, default=0x1C35B000, help="Handling PSO offset in data.rpf (default: %(default)#x)")
    p.add_argument("--struct", action="append", metavar="NAME_OR_HASH",
                   help="Struct to decode (e.g. BasePhysics, Suspension, 0x0DA11ED9; repeatable)")
    p.add_argument("--all-handling", action="store_true", help="Decode & summarize all 168 real structs from the handling PSO")
    p.add_argument("--verify", action="store_true", help="Run full verification & PSO cross-check over all handling structs")
    p.add_argument("--with-pso-ranges", action="store_true", help="Also show shipped PSO [min .. max] next to exe defaults")
    p.add_argument("--no-resolver", action="store_true", help="Skip hash_resolver cache (layout names only)")
    p.add_argument("--json", action="store_true", help="Emit JSON on stdout")
    p.set_defaults(func=cmd_descriptors)

    p = sub.add_parser("ids", help="Snapshot slots holding the player's vehicle id / pointer (offline)")
    p.add_argument("snapshots", help="Folder with snap_<n>.bin/.json from Fireball-Core state_scan")
    p.add_argument("--state", action="append", metavar="IDX=STATE",
                   help="Player state at snapshot IDX: foot | car:<name> (repeatable; same name = same vehicle). "
                        "A sidecar label 'foot' or 'car:<name>' counts too")
    p.add_argument("--id-type", type=int, default=2, help="Id type in bits 17..21 (default: %(default)s)")
    p.add_argument("--ptr", action="store_true", help="Look for 16-aligned qword pointers instead of typed ids")
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_ids)

    p = sub.add_parser("find", help="Values / patterns / vtable pointers in a raw memory dump (offline)")
    p.add_argument("dump", help="Raw dump file (.bin)")
    p.add_argument("--base", type=_int, default=0, help="VA of the dump's first byte (default: 0)")
    p.add_argument("--f32", type=float, action="append", help="Float value, e.g. a model's fMass (repeatable)")
    p.add_argument("--eps", type=float, default=1e-6, help="Relative float tolerance (default: %(default)s)")
    p.add_argument("--u32", type=_int, action="append", help="u32 value, e.g. joaat(model) (repeatable)")
    p.add_argument("--u64", type=_int, action="append", help="u64 value (repeatable)")
    p.add_argument("--hex", action="append", help="Byte pattern in hex, e.g. a component's first 16 PSO bytes (repeatable)")
    p.add_argument("--vtable", type=_int, action="append", help="Vtable RVA; searched as image_base + RVA (repeatable)")
    p.add_argument("--image-base", type=_int, help="Title image base VA for --vtable")
    p.add_argument("--refs", action="store_true", help="Also list qwords pointing at (or <= --back bytes before) a hit")
    p.add_argument("--back", type=_int, default=0x10, help="Struct-base window for --refs (default: 0x10)")
    p.add_argument("--limit", type=int, default=60)
    p.set_defaults(func=cmd_find)
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
