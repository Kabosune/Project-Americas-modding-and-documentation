"""Offline unit tests for RAGE 9 parser descriptor decoding in tools/vehicle_runtime_scan.py (no game needed)."""

from __future__ import annotations

import os
import struct
import sys
import unittest
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import vehicle_runtime_scan as vrs  # noqa: E402


@dataclass
class _FakePsoMember:
    index: int
    name_hash: int
    offset: int
    type_id: int
    sub_type: int = 0
    flags: int = 0
    referent_hash: int = 0


@dataclass
class _FakePsoStruct:
    name_hash: int
    size: int
    flags: int
    members: List[_FakePsoMember] = field(default_factory=list)


@dataclass
class _FakePsoEnum:
    name_hash: int
    values: List[Tuple[int, int]]


class _SynthMem:
    """Tiny RVA-mapped byte buffer + DIR64 relocation table for synthetic descriptor tests."""

    def __init__(self, base_rva: int = 0x06000000) -> None:
        self.base = base_rva
        self.buf = bytearray()
        self.dir64: Dict[int, int] = {}

    def alloc(self, data: bytes, align: int = 1) -> int:
        while (self.base + len(self.buf)) % align != 0:
            self.buf.append(0)
        rva = self.base + len(self.buf)
        self.buf.extend(data)
        return rva

    def patch_ptr(self, slot_rva: int, target_rva: int) -> None:
        off = slot_rva - self.base
        struct.pack_into("<Q", self.buf, off, 0x140000000 + target_rva)
        self.dir64[slot_rva] = target_rva

    def read(self, rva: int, n: int) -> bytes:
        off = rva - self.base
        if off < 0 or off >= len(self.buf):
            return b""
        return bytes(self.buf[off : off + n])


def _hdr36(name_hash: int, type_id: int, subtype_id: int = 0, flags1: int = 1, flags2: int = 0xFFFF, extra: int = 0) -> bytes:
    return b"\x00" * 24 + struct.pack("<IBBHHH", name_hash, type_id, subtype_id, flags1, flags2, extra)


class TestParDescriptorDecode(unittest.TestCase):
    def _build_enum(self, mem: _SynthMem, name_hash: int, vals: List[Tuple[int, int]], flags: int = 0x0009) -> int:
        vbuf = bytearray()
        for val, vh in vals:
            vbuf.extend(struct.pack("<Iq", vh, val))
        vbuf.extend(struct.pack("<Iq", 0, -1))  # terminator sentinel
        vals_rva = mem.alloc(bytes(vbuf), align=8)
        ebuf = bytearray(0x20)
        struct.pack_into("<IHH", ebuf, 0x18, name_hash, len(vals), flags)
        erva = mem.alloc(bytes(ebuf), align=8)
        mem.patch_ptr(erva, vals_rva)
        return erva

    def test_decode_all_member_types_and_crosscheck(self) -> None:
        mem = _SynthMem()
        enum_vals = [(0, 0x11111111), (1, 0x22222222), (2, 0x33333333)]
        enum_rva = self._build_enum(mem, 0xE0000001, enum_vals, flags=0x0009)
        bs_vals = [(0, 0xA0000001), (1, 0xA0000002), (2, 0xA0000003), (3, 0xA0000004)]
        bs_rva = self._build_enum(mem, 0xE0000002, bs_vals, flags=0x0009)
        neg_vals = [(-1, 0xF0000000), (0, 0xF0000001)]
        neg_enum_rva = self._build_enum(mem, 0xE0000003, neg_vals, flags=0x0001)
        cb_arr = mem.alloc(b"\x00" * 16, align=8)
        cb_map1 = mem.alloc(b"\x00" * 16, align=8)
        cb_map2 = mem.alloc(b"\x00" * 16, align=8)

        # Build member table blob: 10 top-level members covering scalars, vecs, strings, enum, bitset, struct, array, map
        cnt = 10
        mt_hdr_len = 3 + 2 * cnt
        body = bytearray()
        rec_offs: List[int] = []
        relocs_rel: List[Tuple[int, int]] = []  # (offset inside body, target_rva)
        relocs_self: List[Tuple[int, int]] = []  # (offset inside body, target offset inside body)

        def add(b: bytes) -> int:
            pos = len(body)
            body.extend(b)
            return pos

        # [0] FLOAT default=49.6
        rec_offs.append(mt_hdr_len + add(_hdr36(0x10000001, 0x07) + struct.pack("<d", 49.6)))
        # [1] BOOL default=true (1.0)
        rec_offs.append(mt_hdr_len + add(_hdr36(0x10000002, 0x00) + struct.pack("<d", 1.0)))
        # [2] S32 default=-1 (-1.0)
        rec_offs.append(mt_hdr_len + add(_hdr36(0x10000003, 0x05) + struct.pack("<d", -1.0)))
        # [3] VEC3V_ALT default=(1.0, 2.0, 3.0)
        rec_offs.append(mt_hdr_len + add(_hdr36(0x10000004, 0x14) + struct.pack("<4f", 1.0, 2.0, 3.0, 0.0)))
        # [4] ATHASHSTRING32 ns=14
        rec_offs.append(mt_hdr_len + add(_hdr36(0x10000005, 0x0B, 0x0B, extra=14) + struct.pack("<I", 0)))
        # [5] ENUM32 init=-1 using negative-start enum (flags=0x0001)
        p_enum = add(_hdr36(0x10000006, 0x0E, 0x01) + struct.pack("<qQ", -1, 0) + b"\x00\x00\x00")
        relocs_rel.append((p_enum + 0x2C, neg_enum_rva))
        rec_offs.append(mt_hdr_len + p_enum)
        # [6] BITSET32 init=0, 4 bits
        p_bs = add(_hdr36(0x10000007, 0x0F, 0x00) + struct.pack("<qQHB", 0, 0, 4, 0))
        relocs_rel.append((p_bs + 0x2C, bs_rva))
        rec_offs.append(mt_hdr_len + p_bs)
        # [7] STRUCT inline (92 B)
        rec_offs.append(mt_hdr_len + add(_hdr36(0x10000008, 0x0C, 0x00, flags1=9) + b"\x00" * 56))
        # [8] ARRAY_ATARRAY of STRUCT (element sits right before parent, as in the real exe)
        p_elem = add(_hdr36(0x063FA3F2, 0x0C, 0x00, flags1=9) + b"\x00" * 56)
        p_arr = add(_hdr36(0x10000009, 0x0D, 0x00, flags1=9) + struct.pack("<IQQQ", 240, 0, 0, 0))
        relocs_self.append((p_arr + 0x30, p_elem))
        relocs_rel.append((p_arr + 0x38, cb_arr))
        rec_offs.append(mt_hdr_len + p_arr)
        # [9] MAP_ATFLATHASHMAP<ENUM32, FLOAT> (key & value right before parent)
        p_k = add(_hdr36(0x6098A50E, 0x0E, 0x01) + struct.pack("<qQ", 0, 0) + b"\x00\x00\x00")
        relocs_rel.append((p_k + 0x2C, enum_rva))
        p_v = add(_hdr36(0xF4E53011, 0x07) + struct.pack("<d", 0.5))
        p_map = add(_hdr36(0x1000000A, 0x10, 0x03, flags1=9) + b"\x00" * 32)
        relocs_rel.append((p_map + 0x24, cb_map1))
        relocs_rel.append((p_map + 0x2C, cb_map2))
        relocs_self.append((p_map + 0x34, p_k))
        relocs_self.append((p_map + 0x3C, p_v))
        rec_offs.append(mt_hdr_len + p_map)

        mt_bytes = struct.pack("<BH", 0, cnt) + struct.pack(f"<{cnt}H", *rec_offs) + bytes(body)
        mt_rva = mem.alloc(mt_bytes, align=1)
        for off_in_body, tgt in relocs_rel:
            mem.patch_ptr(mt_rva + mt_hdr_len + off_in_body, tgt)
        for off_in_body, tgt_in_body in relocs_self:
            mem.patch_ptr(mt_rva + mt_hdr_len + off_in_body, mt_rva + mt_hdr_len + tgt_in_body)

        # Build struct head (virtual=True, align=16 -> u18 = 0x0600, pso_flags = 0x0400)
        mem_offs = [0x08, 0x0C, 0x10, 0x20, 0x30, 0x34, 0x38, 0x40, 0x60, 0x70]
        head_bytes = struct.pack("<QQIIH", 0, 0, 0xDEADBEEF, 0x80, 0x0600) + struct.pack(f"<{cnt}I", *mem_offs)
        head_rva = mem.alloc(head_bytes, align=8)
        mem.patch_ptr(head_rva + 0x08, mt_rva)

        desc = vrs.decode_struct_desc(mem.read, mem.dir64, head_rva)
        self.assertEqual(desc.struct_hash, 0xDEADBEEF)
        self.assertEqual(desc.size, 0x80)
        self.assertTrue(desc.has_virtuals)
        self.assertEqual(desc.align, 16)
        self.assertEqual(desc.member_count, 10)
        self.assertTrue(desc.mt_bytes_exact)
        self.assertEqual(desc.mt_gaps, [])
        self.assertEqual(desc.mt_byte_size, len(mt_bytes))

        # Check decoded defaults & nested children
        self.assertAlmostEqual(desc.members[0].default, 49.6)
        self.assertIs(desc.members[1].default, True)
        self.assertEqual(desc.members[2].default, -1)
        self.assertEqual(desc.members[3].default, [1.0, 2.0, 3.0])
        self.assertEqual(desc.members[4].extra, 14)
        self.assertEqual(desc.members[5].default, -1)
        self.assertFalse(desc.members[5].enum_desc.consecutive_zero)
        self.assertTrue(desc.members[5].enum_desc.sentinel_ok)
        self.assertEqual(desc.members[6].bitset_num_bits, 4)
        self.assertTrue(desc.members[6].enum_desc.consecutive_zero)
        self.assertEqual(desc.members[8].array_elem_size, 240)
        self.assertEqual(desc.members[8].array_elem.name_hash, 0x063FA3F2)
        self.assertEqual(desc.members[9].map_key.pso_type_name, "ENUM32")
        self.assertAlmostEqual(desc.members[9].map_val.default, 0.5)

        # Cross-check against a matching synthetic PSO struct
        pso_struct = _FakePsoStruct(
            name_hash=0xDEADBEEF,
            size=0x80,
            flags=0x0400,
            members=[
                _FakePsoMember(0, 0x10000001, 0x08, 0x21),
                _FakePsoMember(1, 0x10000002, 0x0C, 0x01),
                _FakePsoMember(2, 0x10000003, 0x10, 0x14),
                _FakePsoMember(3, 0x10000004, 0x20, 0x33),
                _FakePsoMember(4, 0x10000005, 0x30, 0x4D, sub_type=14),
                _FakePsoMember(5, 0x10000006, 0x34, 0x62, referent_hash=0xE0000003),
                _FakePsoMember(6, 0x10000007, 0x38, 0x65, flags=4, referent_hash=0xE0000002),
                _FakePsoMember(7, 0x10000008, 0x40, 0x05),
                _FakePsoMember(8, 0x00000100, 0x00, 0x05),  # array elem helper
                _FakePsoMember(9, 0x10000009, 0x60, 0x52, flags=8),
                _FakePsoMember(10, 0x00000100, 0x00, 0x62, referent_hash=0xE0000001),  # map key helper
                _FakePsoMember(11, 0x00000100, 0x00, 0x21),  # map val helper
                _FakePsoMember(12, 0x1000000A, 0x70, 0x75, referent_hash=(11 << 16) | 10),
            ],
        )
        pso_enums = {
            0xE0000001: _FakePsoEnum(0xE0000001, enum_vals),
            0xE0000002: _FakePsoEnum(0xE0000002, bs_vals),
            0xE0000003: _FakePsoEnum(0xE0000003, neg_vals),
        }
        xc = vrs.crosscheck_struct_with_pso(desc, pso_struct, pso_enums)
        self.assertTrue(xc["size_ok"])
        self.assertTrue(xc["align_ok"])
        self.assertTrue(xc["virt_ok"])
        self.assertTrue(xc["mt_bytes_exact"])
        self.assertEqual(xc["matched"], 10)
        self.assertEqual(xc["offset_ok"], 10)
        self.assertEqual(xc["type_ok"], 10)
        self.assertEqual(xc["ns_ok"], 1)
        self.assertEqual(xc["bitset_ok"], 1)
        self.assertEqual(xc["child_type_ok"], 3)
        self.assertEqual(xc["enum_ok"], 3)
        self.assertEqual(xc["issues"], [])
        self.assertEqual(xc["pso_only"], [])

    def test_fixed_array_and_non_virtual_struct(self) -> None:
        mem = _SynthMem()
        mt_hdr_len = 5  # 3 + 2*1
        body = bytearray()
        p_elem = len(body)
        body.extend(_hdr36(0x063FA3F2, 0x0C, 0x00, flags1=9) + b"\x00" * 56)
        p_arr = len(body)
        # Fixed array (sub=0x01): elem_size=96, aux_lo=0, aux_hi=6 (count=6)
        body.extend(_hdr36(0x20000001, 0x0D, 0x01, flags1=9) + struct.pack("<IIIQQ", 96, 0, 6, 0, 0))
        mt_rva = mem.alloc(struct.pack("<BHH", 0, 1, mt_hdr_len + p_arr) + bytes(body), align=1)
        mem.patch_ptr(mt_rva + mt_hdr_len + p_arr + 0x30, mt_rva + mt_hdr_len + p_elem)

        # Non-virtual, align=8 -> u18 = 0x0180, first member at +0x00
        head_rva = mem.alloc(struct.pack("<QQIIHI", 0, 0, 0xCAFEBABE, 580, 0x0180, 0x00), align=8)
        mem.patch_ptr(head_rva + 0x08, mt_rva)

        desc = vrs.decode_struct_desc(mem.read, mem.dir64, head_rva)
        self.assertFalse(desc.has_virtuals)
        self.assertEqual(desc.align, 8)
        self.assertTrue(desc.mt_bytes_exact)
        m0 = desc.members[0]
        self.assertEqual(m0.pso_type_name, "ARRAY_ATFIXEDARRAY")
        self.assertEqual(m0.array_elem_size, 96)
        self.assertEqual(m0.array_fixed_count, 6)
        self.assertIsNone(m0.array_cb_rva)


if __name__ == "__main__":
    unittest.main()
