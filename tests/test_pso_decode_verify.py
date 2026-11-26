"""Offline unit tests for RAGE 9 PSO decoding fixes (T041 & T042).

Covers T041 decoder fixes:
  1. Vector/matrix type sizes: 0x32 (VECTOR3, 12B), 0x33 (16B), 0x34 (16B), 0x36 (MAT34V, 64B).
  2. BITSET32 (0x65) uses uint32_le words (ceil(bits/32)*4), not uint64_le words.
  3. MAP_ATFLATHASHMAP (0x75) header is <IIQ (num_groups, count, sid), not <IIII.
  4. Map/set types 0x73/0x76/0x77 skip anonymous (0x00000100) helper members.

And T042 rare psoType decoders:
  5. 0x0C (HASH64_REF), 0x0D (GUID128), 0x40 (STRING_MEMBER), 0x44 (STRING_ATSTRING SSO + heap),
     0x4B (ATNONFINALHASHSTRING), 0x54 (ARRAY_ATFIXEDVECTOR), 0x63 (BITSET8), 0x64 (BITSET16),
     0x68 (BITSET64), 0x73 (MAP_ATHASHMAP), 0x76 (SET_ATHASHSET), 0x77 (SET_ATFLATHASHSET).
"""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import pso_decode  # noqa: E402


def _section(magic: bytes, payload: bytes) -> bytes:
    return magic + struct.pack(">I", 8 + len(payload)) + payload


def _build_pso(
    structs: list,
    blocks: list,
    root_id: int = 1,
    enums: list | None = None,
) -> bytes:
    """Build a valid synthetic RAGE 9 PSO buffer from struct/enum/block specs.

    structs: list of (name_hash, size, members) where each member is
             (name_hash, offset, type_id, sub_type, flags, referent_hash).
    blocks:  list of (struct_hash, raw_bytes) (1-based block IDs assigned in order).
    enums:   optional list of (name_hash, [(int_val, val_hash), ...]).
    """
    enums = enums or []

    # LSCH
    lsch = bytearray()
    for name_hash, size, members in structs:
        lsch += struct.pack("<IIQQIHH", name_hash, 0x11111111, 0, 0xAAAAAAAAAAAAAAAA, size, 0, len(members))
    for _, _, members in structs:
        for mh, moff, mtype, msub, mflg, mref in members:
            lsch += struct.pack("<IIBBHI", mh, moff, mtype, msub, mflg, mref)

    # LENM
    lenm = bytearray()
    for eh, vals in enums:
        lenm += struct.pack("<IIQII", eh, 0x22222222, 0xEEEEEEEEEEEEEEEE, len(vals), 0)
    for _, vals in enums:
        for v_i64, vh in vals:
            lenm += struct.pack("<qII", v_i64, vh, 0)

    # PSIN
    psin = bytearray()
    for sh, data in blocks:
        psin += struct.pack("<IIQ", sh, len(data), 0xAAAAAAAAAAAAAAAA)
    psin += b"p" * 8
    for _, data in blocks:
        psin += data
        pad = (-len(data)) % 16
        if pad:
            psin += b"\x00" * pad

    # LRSC (80 bytes)
    lrsc = bytearray(80)
    lrsc[0:4] = b"0DRP"
    struct.pack_into("<I", lrsc, 0x04, 122)
    struct.pack_into("<I", lrsc, 0x10, root_id)
    struct.pack_into("<HHHH", lrsc, 0x38, len(structs), len(enums), len(blocks), 0)

    body = (
        _section(b"PSIN", bytes(psin))
        + _section(b"LSCH", bytes(lsch))
        + _section(b"LENM", bytes(lenm))
        + _section(b"LSNS", b"")
        + _section(b"LGID", b"")
        + _section(b"LRSC", bytes(lrsc))
    )
    total = len(body) + 20
    return body + _section(b"CHKS", struct.pack(">II4s", total, 0xDEADBEEF, b"zppp"))


class PsoDecodeFixTests(unittest.TestCase):
    def test_vector_and_matrix_types(self):
        """0x32=12B, 0x33=16B, 0x34=16B, 0x36=64B decode cleanly without buffer over-read."""
        # Tightly packed struct:
        # +0x00 VEC2V (8B)
        # +0x08 VEC3V (16B)
        # +0x18 VECTOR3 (12B)
        # +0x24 VEC3V_ALT (16B)
        # +0x34 VEC4V (16B)
        # +0x44 MAT34V (64B)
        # +0x84 ARRAY_ATARRAY of 0x34 (16B) -> total size 0x94 (148B)
        members = [
            (0x00000001, 0x00, 0x30, 0, 0, 0),
            (0x00000002, 0x08, 0x31, 0, 0, 0),
            (0x00000003, 0x18, 0x32, 0, 0, 0),
            (0x00000004, 0x24, 0x33, 0, 0, 0),
            (0x00000005, 0x34, 0x34, 0, 0, 0),
            (0x00000006, 0x44, 0x36, 0, 0, 0),
            (0x00000100, 0x00, 0x34, 0, 0, 0),  # [6] helper elem for array
            (0x00000007, 0x84, 0x52, 0, 6, 0),  # [7] ARRAY_ATARRAY of 0x34 -> blk #2
        ]
        mat_vals = [float(i) for i in range(16)]
        root_data = (
            struct.pack("<2f", 1.0, 2.0)
            + struct.pack("<4f", 3.0, 4.0, 5.0, 0.0)
            + struct.pack("<3f", 0.5, -0.5, 0.25)
            + struct.pack("<4f", 0.0, 2.5, -0.2, 0.0)
            + struct.pack("<4f", -0.5, 0.5, 0.0, 0.1)
            + struct.pack("<16f", *mat_vals)
            + struct.pack("<QHHI", 2, 2, 2, 0)  # sid=block#2, count=2, cap=2
        )
        self.assertEqual(len(root_data), 0x94)
        arr_data = struct.pack("<4f", 1.0, 2.0, 3.0, 4.0) + struct.pack("<4f", 5.0, 6.0, 7.0, 8.0)

        raw = _build_pso(
            structs=[(0xAAA00001, len(root_data), members)],
            blocks=[(0xAAA00001, root_data), (0x34, arr_data)],
        )
        pso = pso_decode.parse_pso_bytes(raw)
        dec = pso_decode.PsoDecoder(pso)
        out = dec.decode_root()

        self.assertEqual(out["0x00000001"], [1.0, 2.0])
        self.assertEqual(out["0x00000002"], [3.0, 4.0, 5.0, 0.0])
        self.assertEqual(out["0x00000003"], [0.5, -0.5, 0.25])
        self.assertEqual(out["0x00000004"], [0.0, 2.5, -0.2, 0.0])
        self.assertEqual(out["0x00000005"], [-0.5, 0.5, 0.0, 0.1])
        self.assertEqual(out["0x00000006"], [[0.0, 1.0, 2.0, 3.0], [4.0, 5.0, 6.0, 7.0],
                                             [8.0, 9.0, 10.0, 11.0], [12.0, 13.0, 14.0, 15.0]])
        self.assertEqual(out["0x00000007"], [[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]])
        self.assertEqual(dec.unknown_types, {})

    def test_bitset_u32_words(self):
        """BITSET (0x65) is uint32_le word-aligned: 23 bits -> 4B, 1116 bits -> 140B."""
        # Struct A: size 24, ENUM32 at +0x10, 23-bit BITSET at +0x14 (only 4 bytes left)
        struct_a_members = [
            (0x00000010, 0x10, 0x62, 0, 0, 0xEEE00001),
            (0x00000011, 0x14, 0x65, 0, 23, 0xEEE00001),
        ]
        # Struct B: size 160, 1116-bit BITSET at +0x14 (35 uint32 words = 140 bytes -> ends at 160)
        struct_b_members = [
            (0x00000012, 0x14, 0x65, 0, 0x045C, 0),
        ]
        # Root struct holds Struct A at +0x00 and Struct B at +0x18
        root_members = [
            (0x00000020, 0x00, 0x05, 0, 0, 0xBBB00001),
            (0x00000021, 0x18, 0x05, 0, 0, 0xBBB00002),
        ]

        buf_a = bytearray(24)
        struct.pack_into("<i", buf_a, 0x10, 1)
        struct.pack_into("<I", buf_a, 0x14, (1 << 0) | (1 << 22))  # bits 0 and 22

        buf_b = bytearray(160)
        # Set bit 3 (word 0) and bit 1115 (word 34, bit 27)
        struct.pack_into("<I", buf_b, 0x14 + 0 * 4, 1 << 3)
        struct.pack_into("<I", buf_b, 0x14 + 34 * 4, 1 << 27)

        raw = _build_pso(
            structs=[
                (0xBBB00001, 24, struct_a_members),
                (0xBBB00002, 160, struct_b_members),
                (0xBBB00003, 184, root_members),
            ],
            blocks=[(0xBBB00003, bytes(buf_a + buf_b))],
            enums=[(0xEEE00001, [(0, 0x11110000), (1, 0x11110001)])],
        )
        pso = pso_decode.parse_pso_bytes(raw)
        dec = pso_decode.PsoDecoder(pso)
        out = dec.decode_root()

        self.assertEqual(out["0x00000020"]["0x00000011"], ["0:0x11110000", 22])
        self.assertEqual(out["0x00000021"]["0x00000012"], [3, 1115])

    def test_flat_hash_map_header_order(self):
        """MAP_ATFLATHASHMAP (0x75) unpacks <IIQ (num_groups, count, sid) even when num_groups != bid."""
        # Entry struct 0x00000100: size 8 (u32 key, u32 val)
        entry_members = [
            (0x6098A50E, 0x00, 0x15, 0, 0, 0),
            (0x063FA3F2, 0x04, 0x15, 0, 0, 0),
        ]
        # Group struct 0x00000101: size 144 (16B ctrl + 16 * 8B entries)
        group_members = [
            (0x00000100, 0x00, 0x11, 0, 0, 0),
            (0xB8794C89, 0x00, 0x50, 0, 0, 16),
            (0x00000100, 0x00, 0x05, 0, 0, 0x00000100),
            (0x93C495AF, 0x10, 0x50, 0, 2, 16),
        ]
        # Root struct: two 0x75 maps (one non-empty at blk#3 offset 144, one empty with non-zero sid)
        root_members = [
            (0x00000100, 0x00, 0x15, 0, 0, 0),
            (0x00000100, 0x00, 0x15, 0, 0, 0),
            (0x00000030, 0x00, 0x75, 0, 0, (1 << 16) | 0),
            (0x00000031, 0x10, 0x75, 0, 0, (1 << 16) | 0),
        ]

        # Build 3 groups in blk #3 (so map at offset 144 has 2 groups: grp1 and grp2)
        grp0 = bytearray(b"\x80" * 16 + b"\x00" * 128)
        grp1 = bytearray(b"\x80" * 16 + b"\x00" * 128)
        grp1[2] = 0x1A  # occupied slot 2
        struct.pack_into("<II", grp1, 16 + 2 * 8, 101, 202)
        grp2 = bytearray(b"\x80" * 16 + b"\x00" * 128)
        grp2[15] = 0x00  # occupied slot 15
        struct.pack_into("<II", grp2, 16 + 15 * 8, 303, 404)

        # sid for block #3 at byte offset 144: (144 << 20) | 3
        sid_nonempty = (144 << 20) | 3
        # num_groups=2, count=2, sid=sid_nonempty (num_groups != bid!)
        # empty map: num_groups=1, count=0, sid=3
        root_data = struct.pack("<IIQ", 2, 2, sid_nonempty) + struct.pack("<IIQ", 1, 0, 3)

        raw = _build_pso(
            structs=[
                (0x00000100, 8, entry_members),
                (0x00000101, 144, group_members),
                (0xCCC00001, 32, root_members),
            ],
            blocks=[
                (0xCCC00001, root_data),        # blk #1 (root)
                (0x10, b"unused_dummy\x00"),    # blk #2 (spacer so group block is #3)
                (0x00000101, bytes(grp0 + grp1 + grp2)),  # blk #3
            ],
        )
        pso = pso_decode.parse_pso_bytes(raw)
        dec = pso_decode.PsoDecoder(pso)
        out = dec.decode_root()

        self.assertEqual(len(out["0x00000030"]), 2)
        self.assertEqual(out["0x00000030"][0]["0x6098A50E"], 101)
        self.assertEqual(out["0x00000030"][0]["0x063FA3F2"], 202)
        self.assertEqual(out["0x00000030"][1]["0x6098A50E"], 303)
        self.assertEqual(out["0x00000030"][1]["0x063FA3F2"], 404)
        self.assertEqual(out["0x00000031"], [])

    def test_hash_map_0x73_and_helper_members_skipped(self):
        """MAP_ATHASHMAP (0x73) decodes occupied slots and skips anonymous key/value helper members."""
        # Entry struct 0x00000100: size 16 (u32 key, u32 pad, u64 val)
        entry_members = [
            (0x6098A50E, 0x00, 0x4A, 0, 0, 0),
            (0x063FA3F2, 0x08, 0x17, 0, 0, 0),
        ]
        root_members = [
            (0x00000100, 0x00, 0x4A, 0x00, 0, 0),  # [0] key helper
            (0x00000100, 0x00, 0x07, 0x00, 0, 0),  # [1] val helper (POINTER64; must be skipped!)
            (0x5924A07C, 0x00, 0x73, 0x00, 0, (1 << 16) | 0),  # [2] MAP_ATHASHMAP
        ]
        # 4 slots: slot 0 empty, slot 1 occupied, slot 2 empty, slot 3 occupied
        slots = (
            struct.pack("<IIQ", 0, 0, 0)
            + struct.pack("<IIQ", 0xDEADBEEF, 0, 111)
            + struct.pack("<IIQ", 0, 0, 0)
            + struct.pack("<IIQ", 0xCAFEBABE, 0, 222)
        )
        root_data = struct.pack("<IIQ", 4, 2, 2)  # cap=4, count=2, sid=blk#2

        raw = _build_pso(
            structs=[
                (0x00000100, 16, entry_members),
                (0xDDD00001, 16, root_members),
            ],
            blocks=[
                (0xDDD00001, root_data),
                (0x00000100, slots),
            ],
        )
        pso = pso_decode.parse_pso_bytes(raw)
        dec = pso_decode.PsoDecoder(pso)
        out = dec.decode_root()

        self.assertNotIn("__base__", out)
        self.assertEqual(len(out["0x5924A07C"]), 2)
        self.assertEqual(out["0x5924A07C"][0]["0x6098A50E"], "0xDEADBEEF")
        self.assertEqual(out["0x5924A07C"][0]["0x063FA3F2"], 111)
        self.assertEqual(out["0x5924A07C"][1]["0x6098A50E"], "0xCAFEBABE")
        self.assertEqual(out["0x5924A07C"][1]["0x063FA3F2"], 222)
        self.assertEqual(dec.unknown_types, {})

    def test_rare_scalars_and_strings(self):
        """0x0C (HASH64_REF), 0x0D (GUID128), 0x40 (STRING_MEMBER), 0x44 (STRING_ATSTRING SSO/heap), 0x4B."""
        # Layout:
        # +0x00: 0x0C HASH64_REF (8B)
        # +0x08: 0x0D GUID128 (16B)
        # +0x18: 0x40 STRING_MEMBER (16B, ref=16)
        # +0x28: 0x44 STRING_ATSTRING inline SSO (16B)
        # +0x38: 0x44 STRING_ATSTRING heap (16B)
        # +0x48: 0x44 STRING_ATSTRING empty (16B)
        # +0x58: 0x4B ATNONFINALHASHSTRING (4B) + 4B pad
        # +0x60: 0x5C ARRAY_ATVECTOR of 0x44 (16B) -> total size 0x70 (112B)
        members = [
            (0x00000001, 0x00, 0x0C, 0, 0, 0),
            (0x00000002, 0x08, 0x0D, 0, 0, 0),
            (0x00000003, 0x18, 0x40, 0, 0, 16),
            (0x00000004, 0x28, 0x44, 0, 0, 0),
            (0x00000005, 0x38, 0x44, 0, 0, 0),
            (0x00000006, 0x48, 0x44, 0, 0, 0),
            (0x00000007, 0x58, 0x4B, 0, 0, 0),
            (0x00000100, 0x00, 0x44, 0, 0, 0),  # [7] helper for ATVECTOR
            (0x00000008, 0x60, 0x5C, 0, 7, 0),  # [8] ARRAY_ATVECTOR of 0x44
        ]
        guid_bytes = bytes.fromhex("229f40359a0b72449dbcbecac74b6f8c")
        str_member = b"MKT_ORBIT" + b"\x00" * 7
        sso_str = b"pickups" + b"\x00" * 8 + bytes([0x80 | 7])
        heap_text = b"cam_DisablePullAround\x00"
        heap_hdr = struct.pack("<QHHI", 2, len(heap_text) - 1, len(heap_text), 1)
        empty_hdr = b"\x00" * 16
        vec_hdr = struct.pack("<IIQ", 2, 2, 3)  # count=2, cap=2, sid=blk#3

        root_data = (
            struct.pack("<Q", 0x0000000069CB16DD)
            + guid_bytes
            + str_member
            + sso_str
            + heap_hdr
            + empty_hdr
            + struct.pack("<II", 0xD3B307EA, 0)
            + vec_hdr
        )
        self.assertEqual(len(root_data), 0x70)

        vec_elem0 = b"pedprofiletags\x00" + bytes([0x80 | 14])
        vec_elem1 = heap_hdr

        raw = _build_pso(
            structs=[(0xEEE10001, len(root_data), members)],
            blocks=[
                (0xEEE10001, root_data),
                (0x10, heap_text),
                (0x44, vec_elem0 + vec_elem1),
            ],
        )
        pso = pso_decode.parse_pso_bytes(raw)
        dec = pso_decode.PsoDecoder(pso)
        out = dec.decode_root()

        self.assertEqual(out["0x00000001"], "0x0000000069CB16DD")
        self.assertEqual(out["0x00000002"], "35409f22-0b9a-4472-9dbc-becac74b6f8c")
        self.assertEqual(out["0x00000003"], "MKT_ORBIT")
        self.assertEqual(out["0x00000004"], "pickups")
        self.assertEqual(out["0x00000005"], "cam_DisablePullAround")
        self.assertEqual(out["0x00000006"], "")
        self.assertEqual(out["0x00000007"], "0xD3B307EA")
        self.assertEqual(out["0x00000008"], ["pedprofiletags", "cam_DisablePullAround"])
        self.assertEqual(dec.unknown_types, {})

    def test_bitset_variants_and_fixed_vector(self):
        """0x63 (BITSET8), 0x64 (BITSET16), 0x68 (BITSET64), and 0x54 (ARRAY_ATFIXEDVECTOR)."""
        # Layout:
        # +0x00: 0x63 BITSET8 (10 bits -> 2B)
        # +0x02: 0x64 BITSET16 (16 bits -> 2B) + 4B pad
        # +0x08: 0x68 BITSET64 (137 bits -> 24B)
        # +0x20: 0x54 ARRAY_ATFIXEDVECTOR of 0x4A (cap=4 -> 8 + 16 = 24B) -> total size 0x38 (56B)
        members = [
            (0x00000001, 0x00, 0x63, 0, 10, 0xEEE20001),
            (0x00000002, 0x02, 0x64, 0, 16, 0xEEE20001),
            (0x00000003, 0x08, 0x68, 0, 137, 0),
            (0x00000100, 0x00, 0x4A, 0, 0, 0),  # [3] helper elem
            (0x00000004, 0x20, 0x54, 0, 3, 4),  # [4] ARRAY_ATFIXEDVECTOR cap=4
        ]
        root_data = bytearray(0x38)
        # BITSET8: bits 1 and 9
        root_data[0x00] = 1 << 1
        root_data[0x01] = 1 << 1  # bit 9
        # BITSET16: bits 0 and 12
        struct.pack_into("<H", root_data, 0x02, (1 << 0) | (1 << 12))
        # BITSET64: bits 5 (word 0) and 130 (word 2, bit 2)
        struct.pack_into("<QQQ", root_data, 0x08, 1 << 5, 0, 1 << 2)
        # ARRAY_ATFIXEDVECTOR: cap=4, count=2, elems=[0x11111111, 0x22222222, 0, 0]
        struct.pack_into("<IIIIII", root_data, 0x20, 4, 2, 0x11111111, 0x22222222, 0, 0)

        raw = _build_pso(
            structs=[(0xEEE20002, len(root_data), members)],
            blocks=[(0xEEE20002, bytes(root_data))],
            enums=[(0xEEE20001, [(0, 0xAA000000), (1, 0xAA000001)])],
        )
        pso = pso_decode.parse_pso_bytes(raw)
        dec = pso_decode.PsoDecoder(pso)
        out = dec.decode_root()

        self.assertEqual(out["0x00000001"], ["1:0xAA000001", 9])
        self.assertEqual(out["0x00000002"], ["0:0xAA000000", 12])
        self.assertEqual(out["0x00000003"], [5, 130])
        self.assertEqual(out["0x00000004"], ["0x11111111", "0x22222222"])
        self.assertEqual(dec.unknown_types, {})

    def test_hash_sets_0x76_and_0x77(self):
        """0x76 (SET_ATHASHSET) and 0x77 (SET_ATFLATHASHSET) decode cleanly without skipping member [0]."""
        # Swiss-table group struct 0x00000100 for 0x77: 16B ctrl + 16 * 8B (0x4F) = 144B
        grp_members = [
            (0x00000100, 0x00, 0x11, 0, 0, 0),
            (0xB8794C89, 0x00, 0x50, 0, 0, 16),
            (0x00000100, 0x00, 0x4F, 5, 0, 0),
            (0x93C495AF, 0x10, 0x50, 0, 2, 16),
        ]
        # Root struct: [0] is a real anonymous base-like field (U32) to verify 0x76/0x77 don't add 0 to helper refs!
        root_members = [
            (0x00000100, 0x00, 0x15, 0, 0, 0),  # [0] real field at +0x00 (must NOT be skipped!)
            (0x00000100, 0x00, 0x4A, 0, 0, 0),  # [1] key helper for 0x76
            (0x00000010, 0x08, 0x76, 0, 0, 1),  # [2] SET_ATHASHSET (ref=1, high16=0)
            (0x00000100, 0x00, 0x4F, 5, 0, 0),  # [3] key helper for 0x77
            (0x00000011, 0x18, 0x77, 0, 0, 3),  # [4] SET_ATFLATHASHSET (ref=3, high16=0)
        ]
        root_data = (
            struct.pack("<II", 42, 0)
            + struct.pack("<IIQ", 4, 2, 2)  # 0x76: cap=4, count=2, sid=blk#2
            + struct.pack("<IIQ", 1, 2, 3)  # 0x77: num_groups=1, count=2, sid=blk#3
        )
        # blk#2: 4 slots of 0x4A (2 occupied)
        set76_data = struct.pack("<4I", 0, 0x11CA4541, 0, 0x6FFA9DD3)
        # blk#3: 1 Swiss group of 0x4F (slots 0 and 3 occupied)
        grp_data = bytearray(b"\x80" * 16 + b"\x00" * 128)
        grp_data[0] = 0x32
        grp_data[3] = 0x0A
        struct.pack_into("<Q", grp_data, 16 + 0 * 8, 0xD6E689D51EF2AA32)
        struct.pack_into("<Q", grp_data, 16 + 3 * 8, 0x3D8CC59D3040AA0A)

        raw = _build_pso(
            structs=[
                (0x00000100, 144, grp_members),
                (0xEEE30001, len(root_data), root_members),
            ],
            blocks=[
                (0xEEE30001, root_data),
                (0x4A, set76_data),
                (0x00000100, bytes(grp_data)),
            ],
        )
        pso = pso_decode.parse_pso_bytes(raw)
        dec = pso_decode.PsoDecoder(pso)
        out = dec.decode_root()

        self.assertEqual(out["__base__"], 42)
        self.assertEqual(out["0x00000010"], ["0x11CA4541", "0x6FFA9DD3"])
        self.assertEqual(
            out["0x00000011"],
            [
                {"hash64": "0xD6E689D51EF2AA32", "ns": 5},
                {"hash64": "0x3D8CC59D3040AA0A", "ns": 5},
            ],
        )
        self.assertEqual(dec.unknown_types, {})


if __name__ == "__main__":
    unittest.main()
