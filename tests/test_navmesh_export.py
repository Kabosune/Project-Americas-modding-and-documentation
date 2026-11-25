#!/usr/bin/env python3
"""Offline tests for tools/navmesh_export.py (no game files needed).

Run: python -B -m unittest tests.test_navmesh_export
"""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import navmesh_export as ne  # noqa: E402

V = 0x50000000  # virtual pointer base


def synth_tile(own_idx: int, from_idx: int, to_idx: int) -> bytes:
    """Minimal CNavMesh segment: header, quadtree root at 0x100, one special link at 0x200."""
    buf = bytearray(0x300)
    struct.pack_into("<QQII", buf, 0x00, 0, V | 0x2F0, ne.FLAG_COMPRESSED_VERTS | ne.FLAG_HAS_SPECIAL_LINKS,
                     ne.NAVMESH_VERSION_RAGE9)
    struct.pack_into("<16f", buf, 0x20, *ne.IDENTITY_34)
    struct.pack_into("<3f", buf, 0x60, 128.0, 128.0, 10.0)
    struct.pack_into("<Q", buf, 0xA0, V | 0x100)          # sector tree
    struct.pack_into("<Q", buf, 0xA8, V | 0x200)          # special links
    struct.pack_into("<4I", buf, 0xC0, 0, 0, own_idx, len(buf))
    struct.pack_into("<4I", buf, 0xD0, 0, 1, 0, 0)        # one special link
    struct.pack_into("<I", buf, 0xE8, ne.PRIMARY_BUILD_ID)
    gx, gy = ne.decode_nav_idx(own_idx)
    wx, wy = ne.grid_to_world_min(gx, gy)
    struct.pack_into("<4f4f", buf, 0x100, wx, wy, 0.0, 0.0, wx + 128.0, wy + 128.0, 10.0, 0.0)
    # Link from q=(65535, 0) in from-tile space to q=(0, 0) in to-tile space, type 4.
    struct.pack_into("<6HHHIIII", buf, 0x200, 65535, 0, 0, 0, 0, 65535, 1, 2, from_idx, to_idx, 4 << 20, 0)
    return bytes(buf)


def nav_idx(gx: int, gy: int) -> int:
    return (gy << 9) | gx


class TestNavmeshExport(unittest.TestCase):
    def test_grid_formula(self) -> None:
        self.assertEqual(ne.decode_nav_idx(0x024EC3), (195, 295))
        self.assertEqual(ne.grid_to_world_min(195, 295), (-7808.0, 4992.0))

    def test_header_parse(self) -> None:
        h = ne.parse_navmesh_header(synth_tile(nav_idx(195, 295), nav_idx(195, 295), nav_idx(195, 295)))
        self.assertIsNotNone(h)
        self.assertTrue(h["is_world_tile"])
        self.assertEqual(tuple(h["transform"]), ne.IDENTITY_34)
        self.assertEqual(h["num_special_links"], 1)

    def test_link_endpoints_use_own_navmesh_origin(self) -> None:
        own, west = nav_idx(195, 295), nav_idx(194, 295)
        # from_navmesh = western neighbour: p1 at its east edge == own west edge (-7808).
        mesh = ne.parse_navmesh_full(synth_tile(own, west, own))
        s = mesh["special_links"][0]
        self.assertAlmostEqual(s["p1"][0], -7808.0, places=3)
        self.assertAlmostEqual(s["p2"][0], -7808.0, places=3)
        self.assertLess(abs(s["p2"][0] - s["p1"][0]), 1.0)
        # to_navmesh = eastern neighbour: p2 at its west edge (-7680).
        mesh = ne.parse_navmesh_full(synth_tile(own, own, nav_idx(196, 295)))
        s = mesh["special_links"][0]
        self.assertAlmostEqual(s["p1"][0], -7680.0, places=3)
        self.assertAlmostEqual(s["p2"][0], -7680.0, places=3)

    def test_short_minmax_rule(self) -> None:
        pts = [(-7763.9993, 5616.0017, 0.35), (-7759.9993, 5619.7518, 0.35)]
        self.assertEqual(ne.short_minmax_rule(pts), (-7764, -7760, 5616, 5620, 0, 1))

    def test_tile_checks_on_synthetic(self) -> None:
        virt = synth_tile(nav_idx(195, 295), nav_idx(195, 295), nav_idx(195, 295))
        r = ne.tile_checks(virt, ne.parse_navmesh_full(virt))
        self.assertTrue(r["transform_identity"])
        self.assertEqual(r["polys_total"], 0)
        self.assertEqual(list(r["link_types"]), [4])


if __name__ == "__main__":
    unittest.main()
