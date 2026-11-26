#!/usr/bin/env python3
"""Offline tests for tools/navmesh_export.py (no game files needed).

Run: python -B -m unittest tests.test_navmesh_export
"""

from __future__ import annotations

import contextlib
import io
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import navmesh_export as ne  # noqa: E402
import stream_scan  # noqa: E402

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

    def test_stream_scan_and_verify_all_synthetic(self) -> None:
        def pack_rsc(virt: bytes) -> bytes:
            comp = zlib.compress(virt)
            raw = b"\x00" * 16 + comp
            pad = (-len(raw)) & 0xFFF
            return raw + b"\x00" * pad

        def make_rich_tile(
            own_idx: int,
            flags: int,
            polys_spec: list[tuple[int, int, int, int]],
            links_spec: list[tuple[int, int, int, int, int, int, int, int, int, int, int]],
            aux_pairs: int = 0,
        ) -> bytes:
            """Build a valid CNavMesh with CSplitArrays, quadtree leaf, special links, and aux pairs.

            polys_spec items: (f0, flags2, u28, slink_count)  -- each poly has 3 vertices.
            links_spec items: (x1, y1, z1, x2, y2, z2, fp, tp, fn, tn, link_type).
            """
            buf = bytearray(0x2000)
            gx, gy = ne.decode_nav_idx(own_idx)
            wx, wy = ne.grid_to_world_min(gx, gy)
            ext = (128.0, 128.0, 10.0)
            n_polys = len(polys_spec)
            n_vidx = n_polys * 3
            n_verts = max(3, n_polys * 3) if n_polys else 0

            # Layout inside virtual segment:
            # 0x0000: header (0xF0)
            # 0x0100: quadtree root (0x60) + leaf data at 0x0180 (0x20)
            # 0x0200: 4 CSplitArray headers (0x30 each) + chunk/start tables
            # 0x0500: compressed_verts, vertex_indices, adj_polys, polys data
            # 0x1000: special_links, special_link_indices, aux_b8
            def write_split(hdr_off: int, data_off: int, tag: int, count: int, payload: bytes) -> int:
                chunks_off = hdr_off + 0x30
                starts_off = hdr_off + 0x40
                struct.pack_into("<QII", buf, hdr_off, tag, count, 0)
                struct.pack_into("<QQI", buf, hdr_off + 0x10, V | chunks_off, V | starts_off, 1 if count else 0)
                if count:
                    struct.pack_into("<QII", buf, chunks_off, V | data_off, count, 0)
                    struct.pack_into("<I", buf, starts_off, 0)
                    buf[data_off : data_off + len(payload)] = payload
                return V | hdr_off

            verts_bytes = b"".join(struct.pack("<3H", (i * 100) & 0xFFFF, (i * 200) & 0xFFFF, 0) for i in range(n_verts))
            vidx_bytes = b"".join(struct.pack("<H", i % max(1, n_verts)) for i in range(n_vidx))
            adj_bytes = b"".join(struct.pack("<IHBBI", 0xFFFFFFFF, 0xFFFF, 0xFF, 0xFF, 0x10) for _ in range(n_vidx))

            sl_idx_list = []
            poly_parts = []
            for pi, (f0, flags2, u28, sl_cnt) in enumerate(polys_spec):
                f1 = 3 | ((pi * 3) << 4)
                first_sl = len(sl_idx_list)
                for j in range(sl_cnt):
                    sl_idx_list.append(j)
                u20 = (sl_cnt & 0x3F) | ((first_sl & 0xFFFF) << 6)
                poly_parts.append(
                    struct.pack("<III6hHH2sHIII", own_idx, f1, f0, 0, 1, 0, 1, 0, 1, 0, flags2, b"\x00\x00", 0, u20, 0, u28)
                )
            polys_bytes = b"".join(poly_parts)

            p_cv = write_split(0x200, 0x500, 0x141264AB8, n_verts, verts_bytes)
            p_vi = write_split(0x260, 0x700, 0x141264AA8, n_vidx, vidx_bytes)
            p_ad = write_split(0x2C0, 0x800, 0x141264AC8, n_vidx, adj_bytes)
            p_po = write_split(0x320, 0xA00, 0x141264AD8, n_polys, polys_bytes)

            # Quadtree root (leaf) at 0x100, leaf data at 0x180
            struct.pack_into("<4f4f6h", buf, 0x100, wx, wy, 0.0, 0.0, wx + 128.0, wy + 128.0, 10.0, 0.0, 0, 0, 0, 0, 0, 0)
            struct.pack_into("<Q", buf, 0x12C, V | 0x180)
            struct.pack_into("<QQQH", buf, 0x180, 0, 0, 0, 0)

            # Special links at 0x1000
            p_sl = 0
            if links_spec:
                p_sl = V | 0x1000
                for i, (x1, y1, z1, x2, y2, z2, fp, tp, fn, tn, lt) in enumerate(links_spec):
                    struct.pack_into("<6HHHIIII", buf, 0x1000 + i * 32, x1, y1, z1, x2, y2, z2, fp, tp, fn, tn, lt << 20, 0)

            p_sli = 0
            if sl_idx_list:
                p_sli = V | 0x1400
                struct.pack_into(f"<{len(sl_idx_list)}H", buf, 0x1400, *sl_idx_list)

            p_aux = 0
            if aux_pairs:
                p_aux = V | 0x1600
                for k in range(aux_pairs):
                    pos_bytes = struct.pack("<3f", wx + k, wy + k, 1.5)
                    buf[0x1600 + (2 * k) * 96 + 8 : 0x1600 + (2 * k) * 96 + 20] = pos_bytes
                    buf[0x1600 + (2 * k + 1) * 96 + 8 : 0x1600 + (2 * k + 1) * 96 + 20] = pos_bytes

            # Header
            struct.pack_into("<QQII", buf, 0x00, 0, V | 0x1FF0, flags, ne.NAVMESH_VERSION_RAGE9)
            struct.pack_into("<16f", buf, 0x20, *ne.IDENTITY_34)
            struct.pack_into("<3f", buf, 0x60, *ext)
            struct.pack_into("<4Q", buf, 0x70, p_cv, 0, p_vi, p_ad)
            struct.pack_into("<4Q", buf, 0x90, n_vidx, p_po, V | 0x100, p_sl)
            struct.pack_into("<2Q", buf, 0xB0, p_sli, p_aux)
            struct.pack_into("<4I", buf, 0xC0, n_verts, n_polys, own_idx, len(buf))
            struct.pack_into("<4I", buf, 0xD0, 0, len(links_spec), len(sl_idx_list), aux_pairs * 2)
            struct.pack_into("<I", buf, 0xE8, ne.PRIMARY_BUILD_ID)
            return bytes(buf)

        # Synthetic 0DRP + heightmesh-like RSC + two navmesh tiles (0x03 inland, 0x0B coastal)
        drp = bytearray(0x60)
        drp[0x10:0x14] = b"0DRP"
        hm = bytearray(0x100)
        struct.pack_into("<QQI", hm, 0x00, 0, V | 0xF0, 8)

        own_land = nav_idx(195, 295)
        own_coast = nav_idx(195, 296)
        west = nav_idx(194, 295)

        t_land = make_rich_tile(
            own_land,
            ne.FLAG_COMPRESSED_VERTS | ne.FLAG_HAS_SPECIAL_LINKS,  # 0x03
            polys_spec=[(0x01, 0x200, 42, 1), (0x01, 0x000, 0, 0)],
            links_spec=[
                (0, 0, 0, 1000, 0, 32768, 0, 1, own_land, own_land, 4),      # same-tile dz=+5.0m
                (65535, 0, 32768, 0, 0, 0, 0, 1, west, own_land, 5),         # cross-tile dz=-5.0m
            ],
            aux_pairs=2,
        )
        t_coast = make_rich_tile(
            own_coast,
            ne.FLAG_COMPRESSED_VERTS | ne.FLAG_HAS_SPECIAL_LINKS | ne.FLAG_HAS_WATER,  # 0x0B
            polys_spec=[(0x80, 0x0008, 0, 0), (0x01, 0x0000, 7, 0)],
            links_spec=[],
            aux_pairs=0,
        )

        archive = pack_rsc(bytes(drp)) + pack_rsc(bytes(hm)) + pack_rsc(t_land) + pack_rsc(t_coast)

        # FileView with a tiny odd chunk size (257 B) must match raw bytes exactly.
        view = stream_scan.FileView(io.BytesIO(archive), len(archive), chunk=257, backoff=16, side=128)
        self.assertEqual(list(ne.scan_view_headers(view)), list(ne.scan_view_headers(archive)))

        res = ne.verify_view_all(view)
        self.assertEqual(res["archive"]["n_0drp"], 1)
        self.assertEqual(res["archive"]["other"], 1)
        self.assertEqual(res["archive"]["n_nav"], 2)
        self.assertEqual(res["tiles_checked"], 2)
        self.assertEqual(res["decompress_fail"], 0)
        self.assertEqual(res["tree_ext_ok"], 2)
        self.assertEqual(res["world_origin_ok"], 2)
        self.assertEqual(res["sum_nverts_ok"], 2)
        self.assertEqual(res["slice_gaps_total"], 0)
        self.assertEqual(res["poly_nav_idx_mismatch"], 0)
        self.assertEqual(res["pad1e_nonzero"], 0)
        self.assertEqual(res["slink_slice_refs"], 1)
        self.assertEqual(res["slink_slice_mismatch"], 0)
        self.assertEqual(res["aux_pairs_same_pos"], 2)
        self.assertEqual(res["aux_pairs_total"], 2)
        self.assertEqual(res["qt_leaf_reserved_nz"], 0)

        # Water-bit & +0x28 checks by flags
        self.assertEqual(res["per_flags"][0x03]["water_polys"], 0)
        self.assertEqual(res["per_flags"][0x03]["tiles_with_water"], 0)
        self.assertEqual(res["per_flags"][0x03]["u28_nonzero_on_land"], 1)
        self.assertEqual(res["per_flags"][0x0B]["water_polys"], 1)
        self.assertEqual(res["per_flags"][0x0B]["u28_zero_on_water"], 1)
        self.assertEqual(res["per_flags"][0x0B]["f2_bits123_on_water"], 1)

        # Special-link type & neighbour-tile dz checks
        self.assertEqual(sorted(res["link_by_type"]), [4, 5])
        self.assertEqual(res["link_same_tile"]["n"], 1)
        self.assertEqual(res["link_cross_tile"]["n"], 1)
        self.assertAlmostEqual(res["link_cross_tile"]["dz_min"], -5.0, places=2)
        self.assertEqual(res["link_cross_kind"]["from_only"], 1)

        # End-to-end CLI verify --all on a temp archive file
        with tempfile.TemporaryDirectory() as td:
            rpf = Path(td) / "navmeshes.rpf"
            rpf.write_bytes(archive)
            ns = type("Args", (), {"rpf": str(rpf), "all": True, "skip_archive": False, "offset": None})()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                ne.cmd_verify(ns)
            text = out.getvalue()
            self.assertIn("Full-Archive Per-Tile Checks (2 tiles", text)
            self.assertIn("Water Bit (flags0&0x80) & +0x28 by Tile Flags", text)
            self.assertIn("Special Links: Same-Tile vs Neighbour-Tile", text)


if __name__ == "__main__":
    unittest.main()
