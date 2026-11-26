"""Offline tests for tools/yft_inspect.py (no game files needed).

Builds a minimal synthetic gtaFragType virtual segment whose fragTypeChild[] and
phBoundComposite child arrays are NOT index-aligned (as on supervolito) and checks
that children pick their composite matrix by bound pointer.
"""
import math
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import yft_inspect as y  # noqa: E402


def vp(off: int) -> int:
    return 0x50000000 | off


def pack_tapered_cylinder(buf: bytearray, bo: int, r0_in: float, r1_in: float, h: float, margin: float = 0.0) -> None:
    """Pack a valid 0x90-byte phBound Type 0x0E (TaperedCylinder) at offset bo."""
    h_in = h - 2.0 * margin
    t = (r0_in - r1_in) / h_in
    f7c = math.sqrt(1.0 + t * t) + t
    f80 = math.sqrt(1.0 + t * t) - t
    r_top = r0_in + margin * f7c
    r_bot = r1_in + margin * f80
    r_max = max(r_top, r_bot)
    rad = math.hypot(r_max, h)
    denom = r_top * r_top + r_top * r_bot + r_bot * r_bot
    vol = (math.pi * h / 3.0) * denom
    cg_y = (h / 4.0) * (r_top * r_top - r_bot * r_bot) / denom
    buf[bo + 0x10] = 0x0E
    buf[bo + 0x11] = 0x01
    struct.pack_into("<f", buf, bo + 0x14, rad)
    struct.pack_into("<4f", buf, bo + 0x20, r_max, h * 0.5, r_max, margin)
    struct.pack_into("<3fI", buf, bo + 0x30, -r_max, -h * 0.5, -r_max, 1)
    struct.pack_into("<3f", buf, bo + 0x50, 0.0, cg_y, 0.0)
    struct.pack_into("<4f", buf, bo + 0x60, 0.0, 0.0, 0.0, vol)
    struct.pack_into("<4f", buf, bo + 0x70, r0_in, r1_in, h, f7c)
    struct.pack_into("<4f", buf, bo + 0x80, f80, 0.0, 0.0, 0.0)


def build_frag() -> bytes:
    buf = bytearray(0x1400)
    # gtaFragType header
    struct.pack_into("<4Q", buf, 0x00, 0, vp(0x180), vp(0x400), vp(0x200))
    struct.pack_into("<QQ", buf, 0x20, vp(0xD00), vp(0xB00))  # 1 group @ 0xD00, 3 children @ 0xB00
    struct.pack_into("<4H", buf, 0x30, 2, 1, 1, 3)            # 1 group, 3 children (2 undamaged + 1 damaged swap)
    struct.pack_into("<Q", buf, 0x38, vp(0xE00))              # secondary bounds descriptor @ 0xE00
    struct.pack_into("<Q", buf, 0xA8, vp(0x300))
    struct.pack_into("<HH", buf, 0xD8, 0xFFFF, 0)
    buf[0x300:0x309] = b"testfrag\x00"

    # Minimal commonDrawable @ 0x200 pointing to crSkeletonData @ 0xF00
    struct.pack_into("<Q", buf, 0x218, vp(0xF00))
    # Minimal crSkeletonData @ 0xF00 (1 bone: "chassis")
    struct.pack_into("<QQQ", buf, 0xF00, 0, 0, 1)
    struct.pack_into("<II", buf, 0xF18, 1, 1)
    struct.pack_into("<6Q", buf, 0xF20, vp(0xF80), vp(0xFA0), vp(0x1000), vp(0x1040), vp(0x1080), 0)
    struct.pack_into("<HH", buf, 0xF6C, 1, 1)
    struct.pack_into("<Q", buf, 0xFA0 + 0x30, vp(0x320))
    struct.pack_into("<HHhhHHHH", buf, 0xFA0 + 0x40, 0, 0, -1, -1, 0, 0, 0, 1)
    struct.pack_into("<h", buf, 0x1080, -1)
    buf[0x320:0x328] = b"chassis\x00"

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

    # fragTypeGroup[0] @ 0xD00: undamaged [0..2), damaged swap [2..3), end_all=3
    struct.pack_into("<4I", buf, 0xD00, 0, 0, y.joaat("chassis"), 0)
    struct.pack_into("<HHHhHHHHH", buf, 0xD10, 0, 0, 0xFFFF, -1, 0, 0, 2, 3, 3)

    # fragTypeChild[3]: A (comp_idx=1), B (comp_idx=0), C (comp_idx=0xFFFF damaged swap)
    for ci, (bo, comp_idx) in enumerate(((0x900, 1), (0xA00, 0), (0xC00, 0xFFFF))):
        o = 0xB00 + ci * 0x50
        struct.pack_into("<Q", buf, o + 0x30, vp(bo))
        struct.pack_into("<HH", buf, o + 0x48, 0, comp_idx)

    # Secondary bounds (+0x38) @ 0xE00: 2 entries of 0x40 B @ 0x1100
    struct.pack_into("<QQI", buf, 0xE00, vp(0x1100), 0x1000000000, 2)
    # Sec bound 0: Sphere @ 0x1200; Sec bound 1: TaperedCylinder @ 0x1280
    buf[0x1200 + 0x10] = 0x00
    struct.pack_into("<f", buf, 0x1200 + 0x14, 0.25)
    pack_tapered_cylinder(buf, 0x1280, r0_in=0.10, r1_in=0.15, h=0.80, margin=0.02)
    h_chassis = y.joaat("chassis")
    for si, bo in enumerate((0x1200, 0x1280)):
        eo = 0x1100 + si * 0x40
        struct.pack_into("<4f", buf, eo, 0.0, 0.0, 0.0, 1.0)
        struct.pack_into("<3f", buf, eo + 0x10, 0.1 * si, 0.2, 0.3)
        struct.pack_into("<QQ", buf, eo + 0x20, vp(bo), 0x1000000000)
        struct.pack_into("<4I", buf, eo + 0x30, 0x03E00000, 0, h_chassis, 0)
    return bytes(buf)


class TestCompositeMapping(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = build_frag()
        self.frag = y.parse_gta_frag_type(self.raw, b"", verify_skel=False)
        self.assertIsNotNone(self.frag)

    def test_counts(self) -> None:
        self.assertEqual(self.frag["num_children"], 3)
        self.assertEqual(self.frag["bound_ptr_matches"], 0)   # index-aligned matches
        self.assertEqual(self.frag["bound_ptr_found"], 2)     # found anywhere in composite
        self.assertEqual(self.frag["comp_idx_matches"], 2)    # +0x4A matches composite slot
        self.assertEqual(self.frag["damaged_swap_children"], 1)

    def test_damaged_swap_ranges(self) -> None:
        g = self.frag["groups"][0]
        self.assertEqual((g["first_child"], g["end_child"], g["end_damaged_child"], g["end_all_child"]), (0, 2, 3, 3))
        self.assertEqual(g["num_damaged_children"], 1)
        ch = self.frag["children"]
        self.assertFalse(ch[0]["is_damaged_swap"])
        self.assertFalse(ch[1]["is_damaged_swap"])
        self.assertTrue(ch[2]["is_damaged_swap"])
        self.assertEqual(ch[2]["composite_bound_index"], 0xFFFF)

    def test_matrix_by_pointer(self) -> None:
        ch = self.frag["children"]
        self.assertEqual(ch[0]["composite_slot"], 1)
        self.assertEqual(tuple(ch[0]["composite_trn"]), (4.0, 5.0, 6.0))
        self.assertEqual(ch[1]["composite_slot"], 0)
        self.assertEqual(tuple(ch[1]["composite_trn"]), (1.0, 2.0, 3.0))
        self.assertIsNone(ch[2]["composite_slot"])
        self.assertIsNone(ch[2]["composite_matrix"])
        self.assertEqual(tuple(ch[2]["composite_trn"]), (0.0, 0.0, 0.0))

    def test_secondary_bounds_0x40_stride(self) -> None:
        sb = self.frag["secondary_bounds"]
        self.assertIsNotNone(sb)
        self.assertEqual(sb["count"], 2)
        self.assertEqual(sb["valid_ptrs"], 2)
        self.assertEqual(sb["bone_hash_matches"], 2)
        self.assertEqual(sb["flags"], 0x1000000000)
        self.assertEqual(sb["bound_types"], {"Sphere": 1, "TaperedCylinder": 1})
        self.assertEqual(sb["type_flags_hist"], {0x03E00000: 2})
        self.assertEqual(sb["layer_meta_hist"], {0x1000000000: 2})
        self.assertEqual(sb["items"][1]["bone_name"], "chassis")

    def test_tapered_cylinder_0x0e(self) -> None:
        b = self.frag["secondary_bounds"]["items"][1]["bound"]
        self.assertEqual(b["type"], 0x0E)
        self.assertEqual(b["type_name"], "TaperedCylinder")
        tc = b["tapered_cylinder"]
        self.assertAlmostEqual(tc["r_top_inner"], 0.10, places=5)
        self.assertAlmostEqual(tc["r_bot_inner"], 0.15, places=5)
        self.assertAlmostEqual(tc["height"], 0.80, places=5)
        self.assertAlmostEqual(tc["taper_top"] * tc["taper_bot"], 1.0, places=5)
        res = y.verify_tapered_cylinder(self.raw, 0x1280)
        self.assertIsNotNone(res)
        self.assertTrue(res["tapered"])
        self.assertTrue(res["tail_zero"])
        for k in ("h_err", "rmax_err", "f7c_err", "f80_err", "recip_err", "vol_rel", "cg_y_err", "rad_err"):
            self.assertLess(res[k], 1e-6, msg=f"{k}={res[k]}")
        pts, tris = y.bound_to_local_mesh(b)
        self.assertEqual(len(pts), 34)
        self.assertEqual(len(tris), 64)


class TestHelpers(unittest.TestCase):
    def test_hist_sorted_by_count(self) -> None:
        self.assertEqual(y._hist(["a", "b", "b"]), "{b: 2, a: 1}")

    def test_joaat_chassis(self) -> None:
        self.assertEqual(y.joaat("chassis"), 0xD418625E)


if __name__ == "__main__":
    unittest.main()
