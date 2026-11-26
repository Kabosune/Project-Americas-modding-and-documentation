#!/usr/bin/env python3
"""
RAGE 9 (GTA VI) PSO Binary Metadata Inspector & Decoder.

Parses and decodes RAGE 9 PSO containers (PSIN / LSCH / LENM / LSNS / LGID / LRSC / CHKS)
either from standalone decompressed PSO files or directly from unencrypted zlib streams
inside RPF9 archives (e.g., data.rpf, levels.rpf, anim.rpf).

No game executables are touched; all schemas are read purely from the self-describing
LSCH/LENM sections inside each PSO asset.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import uuid
import zlib
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import gta6_paths
import stream_scan

TOOL = "pso_decode"
DEFAULT_REL = "data.rpf"


# ---------------------------------------------------------------------------
# RAGE 9 psoType enum (empirically verified across data.rpf, levels.rpf, anim.rpf)
# ---------------------------------------------------------------------------

PSO_TYPES: Dict[int, str] = {
    0x00: "INVALID",
    0x01: "BOOL",
    0x05: "STRUCT",
    0x07: "POINTER64",
    0x08: "GUID_REF",
    0x0C: "HASH64_REF",
    0x0D: "GUID128",
    0x10: "S8",
    0x11: "U8",
    0x12: "S16",
    0x13: "U16",
    0x14: "S32",
    0x15: "U32",
    0x16: "S64",
    0x17: "U64",
    0x20: "FLOAT16",
    0x21: "FLOAT",
    0x22: "DOUBLE",
    0x30: "VEC2V",
    0x31: "VEC3V",
    0x32: "VECTOR3",
    0x33: "VEC3V_ALT",
    0x34: "VEC4V",
    0x36: "MAT34V",
    0x40: "STRING_MEMBER",
    0x42: "STRING_POINTER64",
    0x44: "STRING_ATSTRING",
    0x4A: "ATFINALHASHSTRING",
    0x4B: "ATNONFINALHASHSTRING",
    0x4D: "ATHASHSTRING32",
    0x4F: "ATHASHSTRING64",
    0x50: "ARRAY_MEMBER",
    0x52: "ARRAY_ATARRAY",
    0x53: "ARRAY_ATFIXEDARRAY",
    0x54: "ARRAY_ATFIXEDVECTOR",
    0x5C: "ARRAY_ATVECTOR",
    0x60: "ENUM8",
    0x61: "ENUM16",
    0x62: "ENUM32",
    0x63: "BITSET8",
    0x64: "BITSET16",
    0x65: "BITSET32",
    0x68: "BITSET64",
    0x71: "MAP_ATBINARYMAP",
    0x73: "MAP_ATHASHMAP",
    0x75: "MAP_ATFLATHASHMAP",
    0x76: "SET_ATHASHSET",
    0x77: "SET_ATFLATHASHSET",
}

PRIMITIVE_SIZES: Dict[int, int] = {
    0x01: 1,   # BOOL
    0x07: 8,   # POINTER64 (psoStructId u64)
    0x08: 8,   # GUID_REF (u64)
    0x0C: 8,   # HASH64_REF (u64)
    0x0D: 16,  # GUID128 (16B little-endian GUID / 128-bit ID)
    0x10: 1,   # S8
    0x11: 1,   # U8
    0x12: 2,   # S16
    0x13: 2,   # U16
    0x14: 4,   # S32
    0x15: 4,   # U32
    0x16: 8,   # S64
    0x17: 8,   # U64
    0x20: 2,   # FLOAT16
    0x21: 4,   # FLOAT
    0x22: 8,   # DOUBLE
    0x30: 8,   # VEC2V (2 x float32)
    0x31: 16,  # VEC3V (16-byte SIMD vector, 4 x float32)
    0x32: 12,  # VECTOR3 (3 x float32, non-SIMD)
    0x33: 16,  # VEC3V_ALT (16-byte SIMD vector, 4 x float32)
    0x34: 16,  # VEC4V (16-byte SIMD vector, 4 x float32)
    0x36: 64,  # MAT34V (4 x Vec3V = 16 x float32)
    0x42: 8,   # STRING_POINTER64
    0x44: 16,  # STRING_ATSTRING (16-byte SSO atString)
    0x4A: 4,   # ATFINALHASHSTRING
    0x4B: 4,   # ATNONFINALHASHSTRING
    0x4D: 4,   # ATHASHSTRING32 (namespace in sub_type)
    0x4F: 8,   # ATHASHSTRING64 (namespace in sub_type)
    0x52: 16,  # ARRAY_ATARRAY
    0x5C: 16,  # ARRAY_ATVECTOR / ATARRAY32
    0x60: 1,   # ENUM8
    0x61: 2,   # ENUM16
    0x62: 4,   # ENUM32
    0x71: 24,  # MAP_ATBINARYMAP
    0x73: 16,  # MAP_ATHASHMAP (open-addressed)
    0x75: 16,  # MAP_ATFLATHASHMAP (Swiss-table)
    0x76: 16,  # SET_ATHASHSET (open-addressed)
    0x77: 16,  # SET_ATFLATHASHSET (Swiss-table)
}

_BITSET_WORD_BITS: Dict[int, int] = {
    0x63: 8,
    0x64: 16,
    0x65: 32,
    0x68: 64,
}

ANON_MEMBER_HASH = 0x00000100


def h32(v: int) -> str:
    return f"0x{v:08X}"


def h64(v: int) -> str:
    return f"0x{v:016X}"


def align16(n: int) -> int:
    return (n + 15) & ~15


def decode_struct_id(sid: int) -> Tuple[int, int]:
    """Decode a 64-bit RAGE 9 psoStructId into (block_id_1based, byte_offset)."""
    return sid & 0xFFFFF, sid >> 20


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class PsoMemberDef:
    index: int
    name_hash: int
    offset: int
    type_id: int
    sub_type: int
    flags: int
    referent_hash: int

    @property
    def type_name(self) -> str:
        return PSO_TYPES.get(self.type_id, f"UNKNOWN_0x{self.type_id:02X}")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "name_hash": h32(self.name_hash),
            "offset": self.offset,
            "type": self.type_name,
            "type_id": f"0x{self.type_id:02X}",
            "sub_type": f"0x{self.sub_type:02X}",
            "flags": f"0x{self.flags:04X}",
            "referent_hash": h32(self.referent_hash),
        }


@dataclass
class PsoStructDef:
    name_hash: int
    signature: int
    flags: int
    size: int
    unknown_u16: int
    members: List[PsoMemberDef] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name_hash": h32(self.name_hash),
            "signature": h32(self.signature),
            "flags": f"0x{self.flags:X}",
            "size": self.size,
            "member_count": len(self.members),
            "members": [m.to_dict() for m in self.members],
        }


@dataclass
class PsoEnumDef:
    name_hash: int
    signature: int
    values: List[Tuple[int, int]] = field(default_factory=list)  # (int64_val, name_hash)
    value_to_hash: Dict[int, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name_hash": h32(self.name_hash),
            "signature": h32(self.signature),
            "value_count": len(self.values),
            "values": [{"value": v, "name_hash": h32(nh)} for v, nh in self.values],
        }


@dataclass
class PsoBlock:
    block_id: int  # 1-based
    struct_hash: int
    size: int
    data: bytes


@dataclass
class PsoNamespaceBlob:
    namespace_id: int
    size: int
    data: bytes


@dataclass
class PsoFile:
    total_size: int
    sections: List[Tuple[str, int, int]]  # (magic, offset, size)
    # LRSC
    lrsc_magic: str
    lrsc_version: int
    root_id: int
    num_structs: int
    num_enums: int
    num_blocks: int
    lrsc_reserved_u16: int
    # CHKS
    chks_total_size: int
    chks_checksum: int
    chks_tag: str
    # Parsed tables
    structs: Dict[int, PsoStructDef]
    struct_list: List[PsoStructDef]
    enums: Dict[int, PsoEnumDef]
    enum_list: List[PsoEnumDef]
    blocks: Dict[int, PsoBlock]
    namespaces: List[PsoNamespaceBlob]
    guids: List[str]
    warnings: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def parse_pso_bytes(buf: bytes) -> PsoFile:
    if len(buf) < 8 or buf[:4] != b"PSIN":
        raise ValueError("Not a RAGE 9 PSO buffer (missing PSIN magic)")

    pos = 0
    sections: List[Tuple[str, int, int]] = []
    sec_payloads: Dict[str, bytes] = {}
    while pos + 8 <= len(buf):
        magic_b = buf[pos : pos + 4]
        sz = struct.unpack_from(">I", buf, pos + 4)[0]
        if not all(32 <= b < 127 for b in magic_b) or sz < 8 or pos + sz > len(buf):
            raise ValueError(f"Invalid section header at 0x{pos:X}: magic={magic_b!r} size={sz}")
        magic = magic_b.decode("ascii")
        sections.append((magic, pos, sz))
        sec_payloads[magic] = buf[pos + 8 : pos + sz]
        pos += sz

    if pos != len(buf):
        raise ValueError(f"Trailing bytes after sections: parsed {pos} of {len(buf)}")

    for req in ("PSIN", "LSCH", "LENM", "LSNS", "LGID", "LRSC", "CHKS"):
        if req not in sec_payloads:
            raise ValueError(f"Missing required section {req}")

    warnings: List[str] = []

    # --- CHKS (12-byte payload) ---
    chks = sec_payloads["CHKS"]
    if len(chks) != 12:
        raise ValueError(f"Unexpected CHKS payload length: {len(chks)} (expected 12)")
    chks_total_size, chks_checksum, chks_tag_b = struct.unpack(">II4s", chks)
    chks_tag = chks_tag_b.decode("ascii", errors="replace")
    if chks_total_size != len(buf):
        warnings.append(f"CHKS total_size ({chks_total_size}) != buffer size ({len(buf)})")

    # --- LRSC (80-byte payload) ---
    lrsc = sec_payloads["LRSC"]
    if len(lrsc) != 80:
        raise ValueError(f"Unexpected LRSC payload length: {len(lrsc)} (expected 80)")
    lrsc_magic = lrsc[0:4][::-1].decode("ascii", errors="replace")  # "0DRP" -> "PRD0"
    lrsc_version = struct.unpack_from("<I", lrsc, 0x04)[0]
    root_id = struct.unpack_from("<I", lrsc, 0x10)[0]
    num_structs, num_enums, num_blocks, lrsc_reserved_u16 = struct.unpack_from("<HHHH", lrsc, 0x38)

    # --- LSCH ---
    lsch = sec_payloads["LSCH"]
    if len(lsch) < num_structs * 32:
        raise ValueError(f"LSCH too small for {num_structs} struct headers")
    struct_list: List[PsoStructDef] = []
    structs: Dict[int, PsoStructDef] = {}
    mem_counts: List[int] = []
    for i in range(num_structs):
        sh, ssig, sflg, _ptr, ssz, sunk, n_mem = struct.unpack_from("<IIQQIHH", lsch, i * 32)
        sd = PsoStructDef(sh, ssig, sflg, ssz, sunk)
        struct_list.append(sd)
        structs[sh] = sd
        mem_counts.append(n_mem)

    mem_off = num_structs * 32
    expected_lsch = mem_off + sum(mem_counts) * 16
    if expected_lsch != len(lsch):
        raise ValueError(f"LSCH size mismatch: expected {expected_lsch}, got {len(lsch)}")
    for sd, n_mem in zip(struct_list, mem_counts):
        for j in range(n_mem):
            mh, moff, mtype, msub, mflg, mref = struct.unpack_from("<IIBBHI", lsch, mem_off)
            mem_off += 16
            sd.members.append(PsoMemberDef(j, mh, moff, mtype, msub, mflg, mref))

    # --- LENM ---
    lenm = sec_payloads["LENM"]
    if len(lenm) < num_enums * 24:
        raise ValueError(f"LENM too small for {num_enums} enum headers")
    enum_list: List[PsoEnumDef] = []
    enums: Dict[int, PsoEnumDef] = {}
    val_counts: List[int] = []
    for i in range(num_enums):
        eh, esig, _ptr, n_val, _pad = struct.unpack_from("<IIQII", lenm, i * 24)
        ed = PsoEnumDef(eh, esig)
        enum_list.append(ed)
        enums[eh] = ed
        val_counts.append(n_val)

    val_off = num_enums * 24
    expected_lenm = val_off + sum(val_counts) * 16
    if expected_lenm != len(lenm):
        raise ValueError(f"LENM size mismatch: expected {expected_lenm}, got {len(lenm)}")
    for ed, n_val in zip(enum_list, val_counts):
        for _ in range(n_val):
            v_i64, vh, _vpad = struct.unpack_from("<qII", lenm, val_off)
            val_off += 16
            ed.values.append((v_i64, vh))
            ed.value_to_hash.setdefault(v_i64, vh)

    # --- PSIN ---
    psin = sec_payloads["PSIN"]
    hdr_end = num_blocks * 16
    if len(psin) < hdr_end + 8:
        raise ValueError(f"PSIN too small for {num_blocks} entries + 8-byte alignment pad")
    # 8-byte 'pppppppp' (0x70) alignment pad aligns file offset (8 + 16*N) -> (16 + 16*N)
    data_off = hdr_end + 8
    blocks: Dict[int, PsoBlock] = {}
    for i in range(num_blocks):
        bh, bsz, _bptr = struct.unpack_from("<IIQ", psin, i * 16)
        if data_off + bsz > len(psin):
            raise ValueError(f"PSIN block {i + 1} out of bounds (off={data_off}, sz={bsz}, len={len(psin)})")
        blocks[i + 1] = PsoBlock(i + 1, bh, bsz, psin[data_off : data_off + bsz])
        data_off += align16(bsz)
    if data_off != len(psin):
        raise ValueError(f"PSIN size mismatch: consumed {data_off}, payload len {len(psin)}")

    # --- LSNS ---
    lsns = sec_payloads["LSNS"]
    namespaces: List[PsoNamespaceBlob] = []
    if len(lsns) >= 4:
        ns_cnt = struct.unpack_from("<I", lsns, 0)[0]
        desc_end = 4 + ns_cnt * 8
        if desc_end > len(lsns):
            raise ValueError(f"LSNS descriptor table out of bounds (cnt={ns_cnt}, len={len(lsns)})")
        blob_off = desc_end
        for i in range(ns_cnt):
            ns_id, ns_sz = struct.unpack_from("<II", lsns, 4 + i * 8)
            if blob_off + ns_sz > len(lsns):
                raise ValueError(f"LSNS blob {i} out of bounds")
            namespaces.append(PsoNamespaceBlob(ns_id, ns_sz, lsns[blob_off : blob_off + ns_sz]))
            blob_off += ns_sz
        if blob_off != len(lsns):
            warnings.append(f"LSNS trailing bytes: consumed {blob_off} of {len(lsns)}")
    elif len(lsns) != 0:
        warnings.append(f"Unexpected LSNS payload length: {len(lsns)}")

    # --- LGID ---
    lgid = sec_payloads["LGID"]
    guids: List[str] = []
    if len(lgid) >= 4:
        g_cnt = struct.unpack_from("<I", lgid, 0)[0]
        if 4 + g_cnt * 16 != len(lgid):
            raise ValueError(f"LGID size mismatch: cnt={g_cnt}, len={len(lgid)}")
        for i in range(g_cnt):
            raw_g = lgid[4 + i * 16 : 4 + (i + 1) * 16]
            guids.append(str(uuid.UUID(bytes=raw_g)))
    elif len(lgid) != 0:
        raise ValueError(f"Unexpected LGID payload length: {len(lgid)}")

    return PsoFile(
        total_size=len(buf),
        sections=sections,
        lrsc_magic=lrsc_magic,
        lrsc_version=lrsc_version,
        root_id=root_id,
        num_structs=num_structs,
        num_enums=num_enums,
        num_blocks=num_blocks,
        lrsc_reserved_u16=lrsc_reserved_u16,
        chks_total_size=chks_total_size,
        chks_checksum=chks_checksum,
        chks_tag=chks_tag,
        structs=structs,
        struct_list=struct_list,
        enums=enums,
        enum_list=enum_list,
        blocks=blocks,
        namespaces=namespaces,
        guids=guids,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Recursive Instance Decoder
# ---------------------------------------------------------------------------

class PsoDecoder:
    def __init__(self, pso: PsoFile, max_depth: int = 24):
        self.pso = pso
        self.max_depth = max_depth
        self.decoded_structs = 0
        self.decoded_members = 0
        self.unknown_types: Counter = Counter()

    def member_size(self, sd: PsoStructDef, mem: PsoMemberDef) -> int:
        t = mem.type_id
        if t in PRIMITIVE_SIZES:
            return PRIMITIVE_SIZES[t]
        if t == 0x05:  # STRUCT
            sub = self.pso.structs.get(mem.referent_hash)
            return sub.size if sub else 0
        if t == 0x40:  # STRING_MEMBER (inline char[N])
            return mem.referent_hash
        if t in _BITSET_WORD_BITS:  # BITSET8 / BITSET16 / BITSET32 / BITSET64
            wb = _BITSET_WORD_BITS[t]
            num_bits = mem.flags if mem.flags > 0 else wb
            return ((num_bits + wb - 1) // wb) * (wb // 8)
        if t == 0x50:  # ARRAY_MEMBER (T[N])
            elem = sd.members[mem.flags]
            return self.member_size(sd, elem) * mem.referent_hash
        if t == 0x53:  # ARRAY_ATFIXEDARRAY (T[N] + uint32 count + 4B pad)
            elem = sd.members[mem.flags]
            return self.member_size(sd, elem) * mem.referent_hash + 8
        if t == 0x54:  # ARRAY_ATFIXEDVECTOR (uint32 cap + uint32 count + T[N])
            elem = sd.members[mem.flags]
            return 8 + self.member_size(sd, elem) * mem.referent_hash
        return 0

    def _referenced_helper_indices(self, sd: PsoStructDef) -> set:
        refs = set()
        for m in sd.members:
            if m.type_id in (0x50, 0x52, 0x53, 0x54, 0x5C):
                refs.add(m.flags)
            elif m.type_id in (0x71, 0x73, 0x75):
                refs.add(m.referent_hash & 0xFFFF)
                refs.add((m.referent_hash >> 16) & 0xFFFF)
            elif m.type_id in (0x76, 0x77):
                refs.add(m.referent_hash & 0xFFFF)
        return refs

    def decode_root(self) -> Any:
        bid, boff = decode_struct_id(self.pso.root_id)
        if bid not in self.pso.blocks:
            raise ValueError(f"Root block id {bid} not found in PSIN (blocks 1..{self.pso.num_blocks})")
        blk = self.pso.blocks[bid]
        sd = self.pso.structs.get(blk.struct_hash)
        if sd is None:
            raise ValueError(f"Root struct schema {h32(blk.struct_hash)} not found in LSCH")
        return self.decode_struct(sd, blk.data, boff, depth=0)

    def decode_struct(self, sd: PsoStructDef, buf: bytes, base: int, depth: int) -> Dict[str, Any]:
        if depth > self.max_depth:
            return {"__truncated__": f"max_depth={self.max_depth}", "__type__": h32(sd.name_hash)}
        if base < 0 or base + sd.size > len(buf):
            raise ValueError(
                f"Struct {h32(sd.name_hash)} out of bounds: base={base} size={sd.size} buf_len={len(buf)}"
            )
        self.decoded_structs += 1
        helper_indices = self._referenced_helper_indices(sd)
        out: Dict[str, Any] = {"__type__": h32(sd.name_hash)}
        for m in sd.members:
            if m.index in helper_indices and m.name_hash == ANON_MEMBER_HASH:
                continue
            key = "__base__" if m.name_hash == ANON_MEMBER_HASH else h32(m.name_hash)
            if key in out:
                key = f"{key}@{m.offset}"
            out[key] = self.decode_member(sd, m, buf, base + m.offset, depth)
            self.decoded_members += 1
        return out

    def decode_member(self, sd: PsoStructDef, mem: PsoMemberDef, buf: bytes, off: int, depth: int) -> Any:
        t = mem.type_id

        if t == 0x01:  # BOOL
            return bool(buf[off])
        if t == 0x10:  # S8
            return struct.unpack_from("<b", buf, off)[0]
        if t == 0x11:  # U8
            return buf[off]
        if t == 0x12:  # S16
            return struct.unpack_from("<h", buf, off)[0]
        if t == 0x13:  # U16
            return struct.unpack_from("<H", buf, off)[0]
        if t == 0x14:  # S32
            return struct.unpack_from("<i", buf, off)[0]
        if t == 0x15:  # U32
            return struct.unpack_from("<I", buf, off)[0]
        if t == 0x16:  # S64
            return struct.unpack_from("<q", buf, off)[0]
        if t == 0x17:  # U64
            return struct.unpack_from("<Q", buf, off)[0]
        if t == 0x20:  # FLOAT16
            return struct.unpack_from("<e", buf, off)[0]
        if t == 0x21:  # FLOAT
            return round(struct.unpack_from("<f", buf, off)[0], 6)
        if t == 0x22:  # DOUBLE
            return struct.unpack_from("<d", buf, off)[0]
        if t == 0x30:  # VEC2V
            return [round(v, 6) for v in struct.unpack_from("<2f", buf, off)]
        if t == 0x32:  # VECTOR3 (12-byte non-SIMD)
            return [round(v, 6) for v in struct.unpack_from("<3f", buf, off)]
        if t in (0x31, 0x33, 0x34):  # VEC3V / VEC3V_ALT / VEC4V (16-byte SIMD)
            return [round(v, 6) for v in struct.unpack_from("<4f", buf, off)]
        if t == 0x36:  # MAT34V (64-byte: 4 x Vec3V)
            vals = [round(v, 6) for v in struct.unpack_from("<16f", buf, off)]
            return [vals[i : i + 4] for i in range(0, 16, 4)]

        if t == 0x05:  # STRUCT
            sub = self.pso.structs.get(mem.referent_hash)
            if sub is None:
                return {"__missing_struct__": h32(mem.referent_hash)}
            return self.decode_struct(sub, buf, off, depth + 1)

        if t == 0x07:  # POINTER64 (psoStructId)
            sid = struct.unpack_from("<Q", buf, off)[0]
            if sid == 0:
                return None
            bid, boff = decode_struct_id(sid)
            blk = self.pso.blocks.get(bid)
            if blk is None:
                raise ValueError(f"POINTER64 invalid block id {bid} (sid={h64(sid)})")
            target_sd = self.pso.structs.get(blk.struct_hash)
            if target_sd is None:
                return {"__ptr_block__": bid, "__ptr_offset__": boff, "__type__": h32(blk.struct_hash)}
            return self.decode_struct(target_sd, blk.data, boff, depth + 1)

        if t == 0x08:  # GUID_REF
            val = struct.unpack_from("<Q", buf, off)[0]
            return {"guid_ref": h64(val)}

        if t == 0x0C:  # HASH64_REF (8-byte hash/type reference)
            return h64(struct.unpack_from("<Q", buf, off)[0])

        if t == 0x0D:  # GUID128 (16-byte little-endian GUID / 128-bit ID)
            return str(uuid.UUID(bytes_le=buf[off : off + 16]))

        if t == 0x40:  # STRING_MEMBER (inline fixed char[N])
            n = mem.referent_hash
            raw_s = buf[off : off + n]
            nul = raw_s.find(b"\x00")
            if nul != -1:
                raw_s = raw_s[:nul]
            return raw_s.decode("utf-8", errors="replace")

        if t == 0x42:  # STRING_POINTER64
            sid = struct.unpack_from("<Q", buf, off)[0]
            if sid == 0:
                return None
            bid, boff = decode_struct_id(sid)
            blk = self.pso.blocks.get(bid)
            if blk is None or boff >= len(blk.data):
                raise ValueError(f"STRING_POINTER64 out of bounds: bid={bid} off={boff}")
            end = blk.data.find(b"\x00", boff)
            raw_s = blk.data[boff:] if end == -1 else blk.data[boff:end]
            return raw_s.decode("utf-8", errors="replace")

        if t == 0x44:  # STRING_ATSTRING (16-byte SSO atString)
            b15 = buf[off + 15]
            if b15 & 0x80:
                slen = b15 & 0x7F
                if slen > 15:
                    raise ValueError(f"STRING_ATSTRING inline length {slen} > 15")
                return buf[off : off + slen].decode("utf-8", errors="replace")
            sid, slen, _scap, _sflg = struct.unpack_from("<QHHI", buf, off)
            if sid == 0 or slen == 0:
                return ""
            bid, boff = decode_struct_id(sid)
            blk = self.pso.blocks.get(bid)
            if blk is None or boff + slen > len(blk.data):
                raise ValueError(f"STRING_ATSTRING out of bounds: bid={bid} off={boff} len={slen}")
            return blk.data[boff : boff + slen].decode("utf-8", errors="replace")

        if t in (0x4A, 0x4B):  # ATFINALHASHSTRING / ATNONFINALHASHSTRING
            return h32(struct.unpack_from("<I", buf, off)[0])

        if t == 0x4D:  # ATHASHSTRING32 (namespaced)
            return {"hash32": h32(struct.unpack_from("<I", buf, off)[0]), "ns": mem.sub_type}

        if t == 0x4F:  # ATHASHSTRING64 (namespaced)
            return {"hash64": h64(struct.unpack_from("<Q", buf, off)[0]), "ns": mem.sub_type}

        if t == 0x50:  # ARRAY_MEMBER (fixed C array T[N])
            elem = sd.members[mem.flags]
            esz = self.member_size(sd, elem)
            count = mem.referent_hash
            return [self.decode_member(sd, elem, buf, off + i * esz, depth + 1) for i in range(count)]

        if t == 0x53:  # ARRAY_ATFIXEDARRAY (T[N] + uint32 count)
            elem = sd.members[mem.flags]
            esz = self.member_size(sd, elem)
            max_count = mem.referent_hash
            count = struct.unpack_from("<I", buf, off + max_count * esz)[0]
            if count > max_count:
                raise ValueError(f"ATFIXEDARRAY count {count} > max {max_count}")
            return [self.decode_member(sd, elem, buf, off + i * esz, depth + 1) for i in range(count)]

        if t == 0x54:  # ARRAY_ATFIXEDVECTOR (uint32 cap + uint32 count + T[N])
            elem = sd.members[mem.flags]
            esz = self.member_size(sd, elem)
            max_count = mem.referent_hash
            _cap, count = struct.unpack_from("<II", buf, off)
            if count > max_count:
                raise ValueError(f"ATFIXEDVECTOR count {count} > max {max_count}")
            return [self.decode_member(sd, elem, buf, off + 8 + i * esz, depth + 1) for i in range(count)]

        if t == 0x52:  # ARRAY_ATARRAY: u64 sid, u16 count, u16 cap, u32 pad
            sid, count, _cap = struct.unpack_from("<QHH", buf, off)
            if count == 0 or sid == 0:
                return []
            bid, boff = decode_struct_id(sid)
            blk = self.pso.blocks.get(bid)
            if blk is None:
                raise ValueError(f"ATARRAY invalid block id {bid}")
            elem = sd.members[mem.flags]
            esz = self.member_size(sd, elem)
            if esz == 0:
                raise ValueError(f"ATARRAY zero element size for type 0x{elem.type_id:02X}")
            return [self.decode_member(sd, elem, blk.data, boff + i * esz, depth + 1) for i in range(count)]

        if t == 0x5C:  # ARRAY_ATVECTOR / ATARRAY32: u32 count, u32 cap, u64 sid
            count, _cap, sid = struct.unpack_from("<IIQ", buf, off)
            if count == 0 or sid == 0:
                return []
            bid, boff = decode_struct_id(sid)
            blk = self.pso.blocks.get(bid)
            if blk is None:
                raise ValueError(f"ATVECTOR invalid block id {bid}")
            elem = sd.members[mem.flags]
            esz = self.member_size(sd, elem)
            if esz == 0:
                raise ValueError(f"ATVECTOR zero element size for type 0x{elem.type_id:02X}")
            return [self.decode_member(sd, elem, blk.data, boff + i * esz, depth + 1) for i in range(count)]

        if t in (0x60, 0x61, 0x62):  # ENUM8 / ENUM16 / ENUM32
            fmt = {0x60: "<b", 0x61: "<h", 0x62: "<i"}[t]
            val = struct.unpack_from(fmt, buf, off)[0]
            ed = self.pso.enums.get(mem.referent_hash)
            if ed and val in ed.value_to_hash:
                return {"value": val, "hash": h32(ed.value_to_hash[val])}
            return val

        if t in _BITSET_WORD_BITS:  # BITSET8 / BITSET16 / BITSET32 / BITSET64
            wb = _BITSET_WORD_BITS[t]
            wfmt = {8: "B", 16: "H", 32: "I", 64: "Q"}[wb]
            num_bits = mem.flags if mem.flags > 0 else wb
            n_words = (num_bits + wb - 1) // wb
            words = struct.unpack_from(f"<{n_words}{wfmt}", buf, off)
            ed = self.pso.enums.get(mem.referent_hash)
            bits = []
            for bit_idx in range(num_bits):
                if (words[bit_idx // wb] >> (bit_idx % wb)) & 1:
                    if ed and bit_idx in ed.value_to_hash:
                        bits.append(f"{bit_idx}:{h32(ed.value_to_hash[bit_idx])}")
                    else:
                        bits.append(bit_idx)
            return bits

        if t == 0x71:  # MAP_ATBINARYMAP: u64 sorted, u64 sid, u16 count, u16 cap, u32 pad
            _sorted, sid, count, _cap = struct.unpack_from("<QQHH", buf, off)
            if count == 0 or sid == 0:
                return []
            bid, boff = decode_struct_id(sid)
            blk = self.pso.blocks.get(bid)
            if blk is None:
                raise ValueError(f"ATBINARYMAP invalid block id {bid}")
            entry_sd = self.pso.structs.get(blk.struct_hash)
            if entry_sd is not None:
                return [
                    self.decode_struct(entry_sd, blk.data, boff + i * entry_sd.size, depth + 1)
                    for i in range(count)
                ]
            # Fallback using key/value member indices
            km = sd.members[mem.referent_hash & 0xFFFF]
            vm = sd.members[(mem.referent_hash >> 16) & 0xFFFF]
            ksz = self.member_size(sd, km)
            vsz = self.member_size(sd, vm)
            esz = ksz + vsz
            return [
                {
                    "key": self.decode_member(sd, km, blk.data, boff + i * esz, depth + 1),
                    "value": self.decode_member(sd, vm, blk.data, boff + i * esz + ksz, depth + 1),
                }
                for i in range(count)
            ]

        if t == 0x73:  # MAP_ATHASHMAP (open-addressed): u32 cap, u32 count, u64 sid
            cap, count, sid = struct.unpack_from("<IIQ", buf, off)
            if count == 0 or sid == 0 or cap == 0:
                return []
            bid, boff = decode_struct_id(sid)
            blk = self.pso.blocks.get(bid)
            if blk is None:
                raise ValueError(f"ATHASHMAP invalid block id {bid}")
            entry_sd = self.pso.structs.get(blk.struct_hash)
            if entry_sd is not None:
                km = entry_sd.members[0]
                ksz = self.member_size(entry_sd, km)
                items = []
                for slot in range(cap):
                    ebase = boff + slot * entry_sd.size
                    if any(blk.data[ebase + km.offset : ebase + km.offset + ksz]):
                        items.append(self.decode_struct(entry_sd, blk.data, ebase, depth + 1))
                return items
            km = sd.members[mem.referent_hash & 0xFFFF]
            vm = sd.members[(mem.referent_hash >> 16) & 0xFFFF]
            ksz = self.member_size(sd, km)
            vsz = self.member_size(sd, vm)
            esz = ksz + vsz
            items = []
            for slot in range(cap):
                ebase = boff + slot * esz
                if any(blk.data[ebase : ebase + ksz]):
                    items.append(
                        {
                            "key": self.decode_member(sd, km, blk.data, ebase, depth + 1),
                            "value": self.decode_member(sd, vm, blk.data, ebase + ksz, depth + 1),
                        }
                    )
            return items

        if t == 0x76:  # SET_ATHASHSET (open-addressed): u32 cap, u32 count, u64 sid
            cap, count, sid = struct.unpack_from("<IIQ", buf, off)
            if count == 0 or sid == 0 or cap == 0:
                return []
            bid, boff = decode_struct_id(sid)
            blk = self.pso.blocks.get(bid)
            if blk is None:
                raise ValueError(f"ATHASHSET invalid block id {bid}")
            km = sd.members[mem.referent_hash & 0xFFFF]
            ksz = self.member_size(sd, km)
            if ksz == 0:
                raise ValueError(f"ATHASHSET zero element size for type 0x{km.type_id:02X}")
            items = []
            for slot in range(cap):
                ebase = boff + slot * ksz
                if any(blk.data[ebase : ebase + ksz]):
                    items.append(self.decode_member(sd, km, blk.data, ebase, depth + 1))
            return items

        if t in (0x75, 0x77):  # MAP_ATFLATHASHMAP / SET_ATFLATHASHSET (Swiss-table): u32 num_groups, u32 count, u64 sid
            num_groups, count, sid = struct.unpack_from("<IIQ", buf, off)
            if count == 0 or sid == 0 or num_groups == 0:
                return []
            bid, boff = decode_struct_id(sid)
            blk = self.pso.blocks.get(bid)
            if blk is None:
                raise ValueError(f"ATFLATHASH invalid block id {bid}")
            grp_sd = self.pso.structs.get(blk.struct_hash)
            if grp_sd is None:
                raise ValueError(f"ATFLATHASH missing group struct {h32(blk.struct_hash)}")
            # Group layout: 16 control bytes (0x80 = empty, <0x80 = occupied) + 16 entries
            entries_mem = grp_sd.members[3]
            elem_mem = grp_sd.members[entries_mem.flags]
            entry_sd = self.pso.structs.get(elem_mem.referent_hash) if elem_mem.type_id == 0x05 else None
            items = []
            for g in range(num_groups):
                gbase = boff + g * grp_sd.size
                ctrl = blk.data[gbase : gbase + 16]
                ebase = gbase + entries_mem.offset
                esz = entry_sd.size if entry_sd else self.member_size(grp_sd, elem_mem)
                for slot in range(16):
                    if ctrl[slot] < 0x80:
                        if entry_sd is not None:
                            items.append(self.decode_struct(entry_sd, blk.data, ebase + slot * esz, depth + 1))
                        else:
                            items.append(self.decode_member(grp_sd, elem_mem, blk.data, ebase + slot * esz, depth + 1))
            return items

        self.unknown_types[t] += 1
        return {"__unknown_type__": f"0x{t:02X}", "sub_type": f"0x{mem.sub_type:02X}", "raw8": buf[off : off + 8].hex()}


# ---------------------------------------------------------------------------
# RPF9 Scanner / Loader Helpers
# ---------------------------------------------------------------------------

PSO_ZLIB_WINDOW = 4 * 1024 * 1024  # max compressed bytes inflated per PSO candidate


def iter_rpf_psos(rpf_path: str, max_mb: int = 0, limit: int = 0):
    """Yield (offset, raw_decompressed_bytes) for every complete RAGE 9 PSO in an RPF9.

    Scans the first `max_mb` MiB (0 = whole archive) through a bounded-memory window
    (`stream_scan.FileView`), so memory does not grow with the archive size.
    """
    with stream_scan.FileView.open_path(rpf_path, max_mb * 1024 * 1024 if max_mb > 0 else 0) as data:
        yield from iter_psos_in(data, limit)


def iter_psos_in(data, limit: int = 0):
    """Yield (offset, raw_decompressed_bytes) for every complete PSO in `data` (bytes or FileView)."""
    pos = 0
    found = 0
    while True:
        idx = data.find(b"\x78\xda", pos)
        if idx == -1:
            break
        pos = idx + 2
        try:
            out, eof, _ = stream_scan.inflate(data, idx, PSO_ZLIB_WINDOW)
            if not eof:
                continue
        except Exception:
            continue
        if len(out) < 28 or out[:4] != b"PSIN":
            continue
        # Quick section walk check
        p = 0
        ok = True
        while p + 8 <= len(out):
            m = out[p : p + 4]
            sz = struct.unpack_from(">I", out, p + 4)[0]
            if not all(32 <= b < 127 for b in m) or sz < 8 or p + sz > len(out):
                ok = False
                break
            p += sz
        if not ok or p != len(out):
            continue
        found += 1
        yield idx, out
        if limit > 0 and found >= limit:
            break


def load_pso_input(path: str, offset: Optional[int]) -> bytes:
    if offset is None:
        with open(path, "rb") as f:
            if f.read(4) == b"9FPR":
                raise ValueError(f"{path} is an RPF9 archive; give --offset of the PSO inside it")
            f.seek(0)
            raw = f.read()
        if raw[:2] == b"\x78\xda":
            return zlib.decompressobj().decompress(raw)
        return raw
    with open(path, "rb") as f:
        f.seek(offset)
        chunk = f.read(4 * 1024 * 1024)
    if chunk[:4] == b"PSIN":
        return chunk
    return zlib.decompressobj().decompress(chunk)


# ---------------------------------------------------------------------------
# CLI Subcommands
# ---------------------------------------------------------------------------

_ERR_NUM_RE = re.compile(r"0x[0-9A-Fa-f]+|\d+")


def pso_error_kind(exc: BaseException) -> str:
    """Stable, count-friendly label for a PSO parse error (numbers collapsed to 'N').

    'Missing required section LSCH' -> 'ValueError: Missing required section LSCH'
    'LSCH size mismatch: expected 96, got 80' -> 'ValueError: LSCH size mismatch: expected N, got N'
    """
    return f"{type(exc).__name__}: {_ERR_NUM_RE.sub('N', str(exc))}"


def pso_section_walk(raw: bytes) -> List[Tuple[str, int]]:
    """Top-level (magic, size) list of a PSO buffer (header facts only; stops at the first bad header)."""
    out: List[Tuple[str, int]] = []
    p = 0
    while p + 8 <= len(raw):
        m = raw[p : p + 4]
        sz = struct.unpack_from(">I", raw, p + 4)[0]
        if not all(32 <= b < 127 for b in m) or sz < 8 or p + sz > len(raw):
            break
        out.append((m.decode("ascii"), sz))
        p += sz
    return out


def scan_rows(items, emit=None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse each (offset, raw) PSO; return (ok_rows, error_rows) in scan order.

    `emit`, if given, is called with one text line per PSO as soon as it is parsed.

    A PSO that fails `parse_pso_bytes` becomes an error row instead of aborting the scan.
    Indexes count every yielded PSO (ok or not), so they match `--limit`.
    """
    rows: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    emit = emit or (lambda _line: None)
    for i, (off, raw) in enumerate(items, 1):
        try:
            pso = parse_pso_bytes(raw)
        except Exception as e:  # any per-PSO parse failure: record it, keep scanning
            kind = pso_error_kind(e)
            secs = pso_section_walk(raw)
            errors.append(
                {
                    "index": i,
                    "offset": f"0x{off:08X}",
                    "size": len(raw),
                    "kind": kind,
                    "error": str(e),
                    "sections": [{"magic": m, "size": s} for m, s in secs],
                }
            )
            emit(
                f"[#{i:4d}] @ 0x{off:08X}  {len(raw):7,d}B  PARSE ERROR: {e}  "
                f"sections={','.join(m for m, _ in secs)}"
            )
            continue
        root_bid, _ = decode_struct_id(pso.root_id)
        root_hash = pso.blocks[root_bid].struct_hash if root_bid in pso.blocks else 0
        rows.append(
            {
                "index": i,
                "offset": f"0x{off:08X}",
                "size": pso.total_size,
                "root_id": pso.root_id,
                "root_struct": h32(root_hash),
                "structs": pso.num_structs,
                "enums": pso.num_enums,
                "blocks": pso.num_blocks,
                "guids": len(pso.guids),
                "namespaces": len(pso.namespaces),
            }
        )
        emit(
            f"[#{i:4d}] @ 0x{off:08X}  {pso.total_size:7,d}B  root={h32(root_hash)} (id={pso.root_id})  "
            f"structs={pso.num_structs:3d}  enums={pso.num_enums:2d}  blocks={pso.num_blocks:3d}  "
            f"ns={len(pso.namespaces)}  guids={len(pso.guids)}"
        )
    return rows, errors


def error_summary(errors: List[Dict[str, Any]]) -> Dict[str, int]:
    """{kind: count}, most frequent first (ties by kind)."""
    c = Counter(e["kind"] for e in errors)
    return dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))


def error_report(errors: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The --errors-json document: {count, by_kind, errors}."""
    return {"count": len(errors), "by_kind": error_summary(errors), "errors": errors}


def _print_error_summary(errors: List[Dict[str, Any]], file=None) -> None:
    print(f"Parse errors: {len(errors)} PSO(s) failed to parse (scan continued):", file=file)
    for kind, n in error_summary(errors).items():
        print(f"  {n:6,d}  {kind}", file=file)


def cmd_scan(args: argparse.Namespace) -> int:
    rows, errors = scan_rows(iter_rpf_psos(args.rpf, args.max_mb, args.limit),
                             emit=None if args.json else print)
    errors_json = getattr(args, "errors_json", None)
    if errors_json:
        with open(errors_json, "w", encoding="utf-8") as f:
            json.dump(error_report(errors), f, indent=2)
            f.write("\n")
    if args.json:
        # stdout is always the same top-level list of parsed-PSO rows; parse
        # errors never change its shape (summary -> stderr, details -> --errors-json).
        print(json.dumps(rows, indent=2))
        if errors:
            _print_error_summary(errors, file=sys.stderr)
    else:
        print(f"\nFound {len(rows)} complete RAGE 9 PSO files in {args.rpf}.")
        if errors:
            _print_error_summary(errors)
    if errors_json:
        print(f"Wrote parse-error report ({len(errors)} error(s)) to {errors_json}", file=sys.stderr)
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    off = int(args.offset, 0) if args.offset is not None else None
    raw = load_pso_input(args.input, off)
    pso = parse_pso_bytes(raw)
    root_bid, root_boff = decode_struct_id(pso.root_id)
    root_hash = pso.blocks[root_bid].struct_hash if root_bid in pso.blocks else 0

    summary = {
        "total_size": pso.total_size,
        "sections": [{"magic": m, "offset": f"0x{o:X}", "size": s} for m, o, s in pso.sections],
        "lrsc": {
            "magic": pso.lrsc_magic,
            "version": pso.lrsc_version,
            "root_id": pso.root_id,
            "root_block": root_bid,
            "root_offset": root_boff,
            "root_struct": h32(root_hash),
            "num_structs": pso.num_structs,
            "num_enums": pso.num_enums,
            "num_blocks": pso.num_blocks,
        },
        "chks": {
            "total_size": pso.chks_total_size,
            "checksum": h32(pso.chks_checksum),
            "tag": pso.chks_tag,
        },
        "namespaces": [{"id": f"0x{ns.namespace_id:04X}", "size": ns.size} for ns in pso.namespaces],
        "guids": pso.guids,
        "blocks": [
            {"id": b.block_id, "struct_hash": h32(b.struct_hash), "size": b.size}
            for b in pso.blocks.values()
        ],
        "structs": [s.to_dict() for s in pso.struct_list],
        "enums": [e.to_dict() for e in pso.enum_list],
        "warnings": pso.warnings,
    }

    if args.json:
        print(json.dumps(summary, indent=2))
        return 0

    print(f"RAGE 9 PSO  total={pso.total_size:,d}B  LRSC={pso.lrsc_magic} v{pso.lrsc_version}  CHKS={h32(pso.chks_checksum)} ({pso.chks_tag})")
    print("Sections: " + ", ".join(f"{m}({s}B @0x{o:X})" for m, o, s in pso.sections))
    print(f"Root: block #{root_bid} +0x{root_boff:X} -> struct {h32(root_hash)}")
    print(f"Counts: {pso.num_structs} structs, {pso.num_enums} enums, {pso.num_blocks} PSIN blocks, {len(pso.namespaces)} LSNS blobs, {len(pso.guids)} LGID UUIDs")
    if pso.guids:
        print("LGID UUIDs: " + ", ".join(pso.guids))
    if pso.namespaces:
        print("LSNS Blobs: " + ", ".join(f"ns=0x{ns.namespace_id:04X} ({ns.size}B)" for ns in pso.namespaces))
    print("\n--- Structs (LSCH) ---")
    for s in pso.struct_list:
        print(f"  struct {h32(s.name_hash)}  size={s.size:4d}  flags=0x{s.flags:X}  sig={h32(s.signature)}  ({len(s.members)} members)")
        for m in s.members:
            print(f"    [{m.index:2d}] +0x{m.offset:03X}  {h32(m.name_hash)}  {m.type_name:<18s} (0x{m.type_id:02X}/0x{m.sub_type:02X})  flg=0x{m.flags:04X}  ref={h32(m.referent_hash)}")
    if pso.enum_list:
        print("\n--- Enums (LENM) ---")
        for e in pso.enum_list:
            vals_str = ", ".join(f"{v}={h32(nh)}" for v, nh in e.values[:6])
            if len(e.values) > 6:
                vals_str += f", ... (+{len(e.values) - 6})"
            print(f"  enum {h32(e.name_hash)}  sig={h32(e.signature)}  ({len(e.values)} values): {vals_str}")
    return 0


def cmd_decode(args: argparse.Namespace) -> int:
    off = int(args.offset, 0) if args.offset is not None else None
    raw = load_pso_input(args.input, off)
    pso = parse_pso_bytes(raw)
    dec = PsoDecoder(pso, max_depth=args.max_depth)
    root_obj = dec.decode_root()

    result: Dict[str, Any] = {
        "meta": {
            "total_size": pso.total_size,
            "lrsc_magic": pso.lrsc_magic,
            "lrsc_version": pso.lrsc_version,
            "root_id": pso.root_id,
            "chks_checksum": h32(pso.chks_checksum),
            "chks_tag": pso.chks_tag,
            "guids": pso.guids,
            "namespaces": [{"id": f"0x{ns.namespace_id:04X}", "size": ns.size} for ns in pso.namespaces],
            "decoded_structs": dec.decoded_structs,
            "decoded_members": dec.decoded_members,
        },
        "root": root_obj,
    }
    if args.include_schema:
        result["schema"] = {
            "structs": [s.to_dict() for s in pso.struct_list],
            "enums": [e.to_dict() for e in pso.enum_list],
        }

    text = json.dumps(result, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"Decoded PSO written to {args.out} ({dec.decoded_structs} structs, {dec.decoded_members} members).")
    else:
        print(text)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    total = 0
    passed = 0
    total_schema_structs = 0
    total_schema_members = 0
    total_schema_enums = 0
    total_decoded_structs = 0
    total_decoded_members = 0
    type_hist: Counter = Counter()
    unknown_types: Counter = Counter()
    failures: List[str] = []

    for rpf in args.rpfs:
        rpf_total = 0
        rpf_pass = 0
        for off, raw in iter_rpf_psos(rpf, args.max_mb, args.limit):
            total += 1
            rpf_total += 1
            try:
                pso = parse_pso_bytes(raw)
                assert pso.chks_total_size == pso.total_size, "CHKS size mismatch"
                assert pso.chks_tag == "zppp", f"Unexpected CHKS tag {pso.chks_tag}"
                assert pso.lrsc_magic == "PRD0", f"Unexpected LRSC magic {pso.lrsc_magic}"
                total_schema_structs += len(pso.struct_list)
                total_schema_enums += len(pso.enum_list)
                for s in pso.struct_list:
                    total_schema_members += len(s.members)
                    for m in s.members:
                        type_hist[m.type_id] += 1
                dec = PsoDecoder(pso, max_depth=32)
                root_obj = dec.decode_root()
                # Verify JSON serializability
                json.dumps(root_obj)
                total_decoded_structs += dec.decoded_structs
                total_decoded_members += dec.decoded_members
                unknown_types.update(dec.unknown_types)
                passed += 1
                rpf_pass += 1
            except Exception as e:
                failures.append(f"{rpf} @ 0x{off:08X}: {e}")
        print(f"  {rpf}: {rpf_pass}/{rpf_total} passed")

    rate = (100.0 * passed / total) if total else 0.0
    print(f"\n=== VERIFICATION SUMMARY ===")
    print(f"Pass rate:         {passed}/{total} ({rate:.2f}%)")
    print(f"Schema structs:    {total_schema_structs:,d}")
    print(f"Schema members:    {total_schema_members:,d}")
    print(f"Schema enums:      {total_schema_enums:,d}")
    print(f"Decoded instances: {total_decoded_structs:,d} structs, {total_decoded_members:,d} fields")
    print(f"Unknown types hit: {dict(unknown_types) if unknown_types else 'None'}")
    print("Field type histogram:")
    for tid, cnt in sorted(type_hist.items()):
        print(f"  0x{tid:02X} ({PSO_TYPES.get(tid, 'UNKNOWN'):<18s}): {cnt:6,d}")
    if failures:
        print(f"\nFailures ({len(failures)}):")
        for msg in failures[:20]:
            print(f"  - {msg}")
    return 0 if not failures and total > 0 else 1


def _resolve_cli_paths(args: argparse.Namespace) -> None:
    """Fill in omitted archive paths from --game-dir and guard output paths (CLI only)."""
    gd = args.game_dir
    if args.cmd == "scan":
        args.rpf = gta6_paths.resolve_archive(args.rpf, gd, DEFAULT_REL)
        if args.errors_json is not None:
            if args.errors_json == "":  # bare --errors-json
                stem = os.path.splitext(os.path.basename(args.rpf))[0]
                args.errors_json = os.path.join(gta6_paths.default_out_dir(TOOL), f"{stem}_scan_errors.json")
            gta6_paths.ensure_parent_dir(args.errors_json, gd)
    elif args.cmd in ("inspect", "decode"):
        if not args.input and args.offset is None:
            sys.exit(f"error: {args.cmd}: give an input file, or --offset into <game-dir>\\{DEFAULT_REL}")
        args.input = gta6_paths.resolve_archive(args.input, gd, DEFAULT_REL)
        if args.cmd == "decode" and args.out is not None:
            if args.out == "":  # bare --out
                stem = os.path.splitext(os.path.basename(args.input))[0]
                suffix = f"_{int(args.offset, 0):X}" if args.offset is not None else ""
                args.out = os.path.join(gta6_paths.default_out_dir(TOOL), f"{stem}{suffix}.json")
            gta6_paths.ensure_parent_dir(args.out, gd)
    elif args.cmd == "verify":
        rpfs = args.rpfs or [DEFAULT_REL]
        args.rpfs = [gta6_paths.resolve_archive(r, gd, DEFAULT_REL) for r in rpfs]


def main() -> int:
    ap = argparse.ArgumentParser(description="RAGE 9 PSO binary metadata inspector & JSON decoder")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    arch_help = gta6_paths.archive_help(DEFAULT_REL, "RPF9 archive")

    p_scan = sub.add_parser("scan", help="Scan an RPF9 archive for unencrypted RAGE 9 PSO files")
    p_scan.add_argument("rpf", nargs="?", help=arch_help)
    p_scan.add_argument("--max-mb", type=int, default=32, help="Max MB to scan (0 = entire file)")
    p_scan.add_argument("--limit", type=int, default=25, help="Max PSO files to list (0 = unlimited)")
    p_scan.add_argument("--json", action="store_true", help="Output JSON: a list of parsed-PSO rows (shape never changes; "
                        "a parse-error summary goes to stderr)")
    p_scan.add_argument("--errors-json", nargs="?", const="", default=None, metavar="PATH",
                        help="Also write the parse-error report {count, by_kind, errors} as JSON "
                        f"(bare flag: {gta6_paths.default_out_dir(TOOL)}\\<archive>_scan_errors.json)")
    gta6_paths.add_game_dir_arg(p_scan, suppress=True)
    p_scan.set_defaults(func=cmd_scan)

    in_help = f"Path to standalone PSO file or RPF9 archive (default with --offset: <game-dir>\\{DEFAULT_REL})"
    p_insp = sub.add_parser("inspect", help="Inspect sections, structs, enums, and metadata of a PSO")
    p_insp.add_argument("input", nargs="?", help=in_help)
    p_insp.add_argument("--offset", help="Hex/dec byte offset inside RPF9 archive (e.g. 0x12330)")
    p_insp.add_argument("--json", action="store_true", help="Output JSON")
    gta6_paths.add_game_dir_arg(p_insp, suppress=True)
    p_insp.set_defaults(func=cmd_inspect)

    p_dec = sub.add_parser("decode", help="Decode a PSO's instance tree into readable JSON")
    p_dec.add_argument("input", nargs="?", help=in_help)
    p_dec.add_argument("--offset", help="Hex/dec byte offset inside RPF9 archive")
    p_dec.add_argument("--out", nargs="?", const="", default=None, metavar="PATH",
                       help="Write JSON output to PATH instead of stdout (bare flag: "
                            f"{gta6_paths.default_out_dir(TOOL)}" + chr(92) + "<input>_<offset>.json)")
    p_dec.add_argument("--max-depth", type=int, default=24, help="Max recursion depth")
    p_dec.add_argument("--include-schema", action="store_true", help="Include full LSCH/LENM schema in JSON")
    gta6_paths.add_game_dir_arg(p_dec, suppress=True)
    p_dec.set_defaults(func=cmd_decode)

    p_ver = sub.add_parser("verify", help="Batch-verify PSO parsing and full JSON decoding across RPF9 archives")
    p_ver.add_argument("rpfs", nargs="*", help=f"One or more RPF9 archive paths (default: <game-dir>\\{DEFAULT_REL})")
    p_ver.add_argument("--max-mb", type=int, default=64, help="Max MB to scan per RPF (0 = full)")
    p_ver.add_argument("--limit", type=int, default=100, help="Max PSOs per RPF (0 = unlimited)")
    gta6_paths.add_game_dir_arg(p_ver, suppress=True)
    p_ver.set_defaults(func=cmd_verify)

    args = ap.parse_args()
    _resolve_cli_paths(args)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
