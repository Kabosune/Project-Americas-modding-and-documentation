"""Offline tests for tools/yft_inspect.py (no game files needed).

Builds a minimal synthetic gtaFragType virtual segment whose fragTypeChild[] and
phBoundComposite child arrays are NOT index-aligned (as on supervolito) and checks
that children pick their composite matrix by bound pointer.
"""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import yft_inspect as y  # noqa: E402


def vp(off: int) -> int:
    return 0x50000000 | off


def build_frag() -> bytes:
    buf = bytearray(0xD00)
    # gtaFragType header
    struct.pack_into("<4Q", buf, 0x00, 0, vp(0x180), vp(0x400), vp(0x200))
    struct.pack_into("<QQ", buf, 0x20, 0, vp(0xB00))
    struct.pack_into("<4H", buf, 0x30, 1, 1, 0, 3)          # 0 groups, 3 children
    struct.pack_into("<Q", buf, 0xA8, vp(0x300))
    struct.pack_into("<HH", buf, 0xD8, 0xFFFF, 0)
    buf[0x300:0x309] = b"testfrag\x00"
    # phArchetypeDamp -> phBoundComposite
    struct.pack_into("<I", buf, 0x410, 2)
    struct.pack_into("<Q", buf, 0x420, vp(0x500))
    struct.pack_into("<4f", buf, 0x440, 1.0, 1.0, 1.0, 10.0)
    buf[0x510] = 0x06
    struct.pack_into("<QQ", buf, 0x570, vp(0x700), vp(0x800))
    struct.pack_into("<H", buf, 0x598, 2)
    # composite slots are [B, A] (swapped relative to the children)
    struct.pack_into("<QQ", buf, 0x700, vp(0xA00), vp(0x900))
    m0 = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 1.0, 2.0, 3.0, 1.0]
    m1 = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 4.0, 5.0, 6.0, 1.0]
    struct.pack_into("<16f", buf, 0x800, *m0)
    struct.pack_into("<16f", buf, 0x840, *m1)
    for bo in (0x900, 0xA00, 0xC00):                         # three phBoundBox
        buf[bo + 0x10] = 0x03
    # fragTypeChild[3]: A, B, C (C not in composite)
    for ci, bo in enumerate((0x900, 0xA00, 0xC00)):
        o = 0xB00 + ci * 0x50
        struct.pack_into("<Q", buf, o + 0x30, vp(bo))
        struct.pack_into("<HH", buf, o + 0x48, 0, ci)
    return bytes(buf)


class TestCompositeMapping(unittest.TestCase):
    def setUp(self) -> None:
        self.frag = y.parse_gta_frag_type(build_frag(), b"", verify_skel=False)
        self.assertIsNotNone(self.frag)

    def test_counts(self) -> None:
        self.assertEqual(self.frag["num_children"], 3)
        self.assertEqual(self.frag["bound_ptr_matches"], 0)   # index-aligned matches
        self.assertEqual(self.frag["bound_ptr_found"], 2)     # found anywhere in composite

    def test_matrix_by_pointer(self) -> None:
        ch = self.frag["children"]
        self.assertEqual(ch[0]["composite_slot"], 1)
        self.assertEqual(tuple(ch[0]["composite_trn"]), (4.0, 5.0, 6.0))
        self.assertEqual(ch[1]["composite_slot"], 0)
        self.assertEqual(tuple(ch[1]["composite_trn"]), (1.0, 2.0, 3.0))
        self.assertIsNone(ch[2]["composite_slot"])
        self.assertIsNone(ch[2]["composite_matrix"])
        self.assertEqual(tuple(ch[2]["composite_trn"]), (0.0, 0.0, 0.0))


class TestHelpers(unittest.TestCase):
    def test_hist_sorted_by_count(self) -> None:
        self.assertEqual(y._hist(["a", "b", "b"]), "{b: 2, a: 1}")

    def test_joaat_chassis(self) -> None:
        self.assertEqual(y.joaat("chassis"), 0xD418625E)


if __name__ == "__main__":
    unittest.main()
