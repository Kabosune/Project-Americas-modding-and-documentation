#!/usr/bin/env python3
"""Offline tests for tools/mesh_export.py (synthetic data only; no game files needed).

Run: python -B -m unittest tests.test_mesh_export
"""

import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import mesh_export as me  # noqa: E402

V = 0x50000000
P = 0x60000000


def _pack_q(a: int, b: int, c: int) -> int:
    """Inverse of the 0x42 layout: bytes [b lo8][a 24][b hi16][c 16]."""
    return (b & 0xFF) | (a << 8) | ((b >> 8) << 32) | (c << 48)


def _synthetic_geometry(qpos, origin, scale, axis, tris, out_of_line_vb=False):
    """Build (virt, phys, geom_off) holding one grmGeometry with a 0x42 position stream."""
    n = len(qpos)
    virt = bytearray(0x200)
    phys = bytearray(0x400)
    geom = 0x40
    vbo = 0x100 if out_of_line_vb else geom + 0x50
    struct.pack_into("<Q", virt, geom + 0x08, V | vbo)
    struct.pack_into("<Q", virt, geom + 0x40, V | 0x180)          # meshlet info
    struct.pack_into("<IHH", virt, vbo + 0x08, 0x80 // 4 + n * 2, 4, 9)
    struct.pack_into("<I", virt, vbo + 0x10, 0x1601)
    struct.pack_into("<Q", virt, vbo + 0x18, P | 0x000)            # VB at phys+0
    struct.pack_into("<QHH", virt, 0x180, V | 0x1A0, 1, len(tris))  # -> IB grcBuffer
    struct.pack_into("<IH", virt, 0x1A0 + 0x08, 0x40, 4)
    struct.pack_into("<Q", virt, 0x1A0 + 0x18, P | 0x200)          # IB at phys+0x200
    # VB: slot 0 = 0x42 positions at +0x80, quant header at +0x60
    struct.pack_into("<I", phys, 0, (0x80 << 7) | 0x42)
    struct.pack_into("<3fI", phys, 0x60, *origin, axis)
    struct.pack_into("<4f", phys, 0x70, *scale, 4.0)
    for i, (a, b, c) in enumerate(qpos):
        struct.pack_into("<Q", phys, 0x80 + i * 8, _pack_q(a, b, c))
    # IB: 1 meshlet, uint16 global indices (flag 0x80)
    ib = 0x200
    struct.pack_into("<III", phys, ib, 0x80000001, len(tris), n)
    struct.pack_into("<HH", phys, ib + 0x0C + 4, 0, 0)
    for t, (l0, l1, l2) in enumerate(tris):
        struct.pack_into("<I", phys, ib + 0x1C + t * 4, l0 | (l1 << 7) | (l2 << 14))
    for i in range(n):
        struct.pack_into("<H", phys, ib + 0x1C + 4 * len(tris) + 2 * i, i)
    return bytes(virt), bytes(phys), geom


class TestPositionDecode(unittest.TestCase):
    def test_bit_layout_and_axis_swizzle(self) -> None:
        q = [(0, 0, 0), (0xFFFFFF, 0x123456, 0xFFFF), (0x000100, 0xABCDEF, 0x8000)]
        origin, scale = (1.0, 2.0, 3.0), (0.5, 0.25, 2.0)
        for axis in (0, 1, 2):
            virt, phys, go = _synthetic_geometry(q, origin, scale, axis, [(0, 1, 2)])
            g = me.decode_ydr_geometry(virt, phys, go)
            self.assertIsNotNone(g)
            self.assertEqual(g["triangles"], [(0, 1, 2)])
            for (a, b, c), pos in zip(q, g["positions"]):
                u, v, w = 1.0 + a * 0.5, 2.0 + b * 0.25, 3.0 + c * 2.0
                want = {0: (w, v, u), 1: (v, w, u), 2: (u, v, w)}[axis]
                for got, exp in zip(pos, want):
                    self.assertAlmostEqual(got, exp, places=3)

    def test_vertex_buffer_follows_plus8_pointer(self) -> None:
        virt, phys, go = _synthetic_geometry([(1, 2, 3)] * 3, (0, 0, 0), (1, 1, 1), 2, [(0, 1, 2)],
                                             out_of_line_vb=True)
        self.assertEqual(me.vb_buffer_offset(virt, go), 0x100)
        g = me.decode_ydr_geometry(virt, phys, go)
        self.assertEqual(g["positions"][0], (1.0, 2.0, 3.0))

    def test_fmt_stride(self) -> None:
        self.assertEqual([me.fmt_stride(f) for f in (0x21, 0x26, 0x27, 0x28, 0x42, 0x63)], [4, 4, 4, 4, 8, 12])


class TestQexp(unittest.TestCase):
    def test_documented_examples(self) -> None:
        # core_bvh4.rpf @0x11000 (axis range contains 0 -> max |bound|) and @0xFAD000 BLAS[1] (off-origin)
        self.assertEqual(me.predict_qexp((0.0, -4.5, -2.5645), (3.4595, 4.5, 2.5645)), [141, 140, 141])
        self.assertEqual(me.predict_qexp((-2.4922, 0.1890, 0.8984), (2.5073, 1.3223, 0.9468)), [141, 143, 148])
        self.assertEqual(me.predict_qexp((-0.1001, -0.1001, 0.0), (0.1001, 0.1001, 0.0)), [146, 146, 127])

    def test_exact_power_of_two(self) -> None:
        self.assertEqual(me.predict_qexp((0.0, 1024.0, -2048.0), (1024.0, 2048.0, -1024.0)), [132, 133, 133])


class TestReadRscPages(unittest.TestCase):
    def _write(self, pages_virt, pages_phys) -> str:
        fd, path = tempfile.mkstemp(suffix=".bin")
        with os.fdopen(fd, "wb") as f:
            f.write(b"\x00" * 16)
            for page in pages_virt + pages_phys:
                comp = zlib.compress(page, 9)
                f.write(comp + b"\x00" * ((-len(comp)) % 16))
            f.write(b"\x00" * 32)
        self.addCleanup(os.remove, path)
        return path

    def test_multi_page_virtual_segment(self) -> None:
        v0 = bytearray(0x10000)
        struct.pack_into("<QQ", v0, 0, 0, V | 0x40)   # page map inside the first page
        v0[0x40 + 8], v0[0x40 + 9] = 2, 1              # 2 virtual pages, 1 physical page
        v1 = bytes(range(256)) * 4
        ph = b"\xAB" * 3000
        path = self._write([bytes(v0), v1], [ph])
        with open(path, "rb") as f:
            virt, phys, _ = me.read_rsc(f, 0)
            self.assertEqual(len(virt), 0x10000 + len(v1))
            self.assertEqual(virt[0x10000:], v1)
            self.assertEqual(phys, ph)
            self.assertEqual(me._pagemap_check(f, 0, virt),
                             {"pagemap_ok": 1, "virt_pages": 2, "phys_pages": 1})


class TestVerifyCli(unittest.TestCase):
    def test_verify_bvh4_default_archive(self) -> None:
        ns = _parse(["--game-dir", r"Q:\G", "verify", "--kind", "bvh4", "--offset", "0x11000"])
        me.resolve_paths(ns)
        self.assertEqual(ns.rpf, os.path.join(r"Q:\G", "pack", "core_bvh4", "core_bvh4.rpf"))
        ns = _parse(["verify", "--kind", "ydr", "--offset-mb", "7260", "--game-dir", r"Q:\G"])
        me.resolve_paths(ns)
        self.assertEqual(ns.rpf, os.path.join(r"Q:\G", "levels.rpf"))


def _parse(argv):
    """Run mesh_export's argparse setup without executing the subcommand."""
    captured = {}

    def fake_resolve(ns):
        captured["ns"] = ns
        raise SystemExit(0)

    real = me.resolve_paths
    old_argv = sys.argv
    me.resolve_paths = fake_resolve
    sys.argv = ["mesh_export.py", *argv]
    try:
        me.main()
    except SystemExit:
        pass
    finally:
        me.resolve_paths = real
        sys.argv = old_argv
    return captured["ns"]


if __name__ == "__main__":
    unittest.main()
