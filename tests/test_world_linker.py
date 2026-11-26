#!/usr/bin/env python3
"""
Offline unit tests for tools/world_linker.py (T028e).

Covers hash helpers, RDS5/ETPF parsing & verification invariants, YDR bridge
inspection, CLI --help without the game directory, and verify path resolution.
No game files are required.

Run: python -B -m unittest tests.test_world_linker
"""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import gta6_paths  # noqa: E402
import world_linker as wl  # noqa: E402


def _make_synthetic_ttpf(
    path: Path,
    hashes: list[int],
    extra_bytes: int = 32,
    pad_byte: int = 0,
    stream_mips: int = 1,
    mips: int = 4,
) -> None:
    """Build a minimal valid RDS5 + ETPF .ttpf file for offline testing."""
    cnt = len(hashes)
    chunks_per_tex = stream_mips + 1
    total_chunks = cnt * chunks_per_tex
    chunk_cnt_with_sentinel = total_chunks + 1

    # RDS5 header (24 B) + chunk table (chunk_cnt_with_sentinel * 8 B), rounded up to 0x100
    table_end = 0x18 + chunk_cnt_with_sentinel * 8
    etpf_off = (table_end + 0xFF) & ~0xFF
    index_blocks = etpf_off // 0x100

    etpf_size = 16 + cnt * 32 + extra_bytes
    chunk0_off = (etpf_off + etpf_size + 0xFF) & ~0xFF
    pad_len = chunk0_off - (etpf_off + etpf_size)

    # Build chunk entries (each chunk = 1 page uncompressed, 0x100 bytes on disk)
    chunks = []
    cur_file_off = chunk0_off
    cur_page = 0
    for _ in range(total_chunks):
        chunks.append((cur_file_off, 0x20, cur_page, 0))
        cur_file_off += 0x100
        cur_page += 1
    chunks.append((cur_file_off, 0, cur_page, 0))  # sentinel
    uncomp_size = cur_page * 0x1000

    buf = bytearray(cur_file_off)
    struct.pack_into(
        "<4sIIIII",
        buf,
        0,
        b"RDS5",
        chunk_cnt_with_sentinel,
        uncomp_size & 0xFFFFFFFF,
        (1 << 24) | ((uncomp_size >> 32) & 0x00FFFFFF),
        index_blocks,
        0,
    )
    for i, (fo, cod, up, pad) in enumerate(chunks):
        q = ((fo >> 8) & 0xFFFFFF) | ((cod & 0x3F) << 24) | ((up & 0x3FFFFF) << 30) | ((pad & 0xFFF) << 52)
        struct.pack_into("<Q", buf, 0x18 + i * 8, q)

    struct.pack_into("<4sIII", buf, etpf_off, b"ETPF", 1, cnt, extra_bytes)
    for i in range(cnt):
        w, h = 64, 64
        d0 = (w - 1) | ((h - 1) << 14) | ((mips - 1) << 28)
        d1 = (stream_mips & 7) | (71 << 3) | (1 << 21) | (1 << 24)  # BC1_UNORM, 2D, 4KB_S
        d2 = (i * chunks_per_tex) & 0x1FFFFF
        d3 = 0
        struct.pack_into("<IIII", buf, etpf_off + 16 + i * 16, d0, d1, d2, d3)
    for i, h64 in enumerate(hashes):
        struct.pack_into("<Q", buf, etpf_off + 16 + cnt * 16 + i * 8, h64)
        struct.pack_into("<Q", buf, etpf_off + 16 + cnt * 24 + i * 8, h64 ^ 0x55AA55AA55AA55AA)
    if pad_len > 0 and pad_byte != 0:
        buf[etpf_off + etpf_size : chunk0_off] = bytes([pad_byte]) * pad_len

    path.write_bytes(bytes(buf))


def _make_synthetic_ydr_virt(name: bytes, tex_h64: int, tex_h32: int) -> bytes:
    """Build a minimal rmcDrawable virtual segment with 1 shader & 1 texture reference."""
    buf = bytearray(0x400)
    # rmcDrawable header
    struct.pack_into("<QQQ", buf, 0x00, 0, 0x50000010, 0x50000100)  # vt=0, pmap, sg_ptr
    struct.pack_into("<4f", buf, 0x20, 0.0, 0.0, 0.0, 2.0)  # bs
    struct.pack_into("<3f", buf, 0x30, -1.0, -2.0, -3.0)  # bb_min
    struct.pack_into("<3f", buf, 0x40, 1.0, 2.0, 3.0)  # bb_max
    struct.pack_into("<Q", buf, 0xA8, 0x50000300)  # name_ptr
    buf[0x300 : 0x300 + len(name) + 1] = name + b"\x00"

    # grmShaderGroup @ 0x100
    struct.pack_into("<QHH", buf, 0x110, 0x50000140, 1, 1)  # sh_arr_ptr, cnt=1, cap=1
    struct.pack_into("<Q", buf, 0x140, 0x50000160)  # sh0_ptr

    # grmShader @ 0x160
    struct.pack_into("<II", buf, 0x160, 0xD41DDCC3, 0x6D657461)  # hash, "atem"
    struct.pack_into("<Q", buf, 0x170, 0x500001C0)  # tref_arr_ptr

    # tref_arr @ 0x1C0 -> slot 0 = 0x50000200
    struct.pack_into("<Q", buf, 0x1C0, 0x50000200)

    # grcTextureReference @ 0x200
    struct.pack_into("<I", buf, 0x210, 0x00000980)  # flags
    struct.pack_into("<Q", buf, 0x230, 0x50000260)  # grcTextureName*

    # grcTextureName @ 0x260
    struct.pack_into("<QQQI", buf, 0x260, 0x50000255, tex_h64, 6, tex_h32)
    return bytes(buf)


class TestWorldLinkerHelpers(unittest.TestCase):
    def test_known_hashes(self) -> None:
        self.assertEqual(wl.at_hash64("INFO_MRSH"), 0x003AB1B4158C824D)
        self.assertEqual(wl.at_hash64("AD_SCOO"), 0x0074FB2A5C064239)
        self.assertEqual(wl.at_hash64("blank_ma"), 0xAA3EEFF23A15DC75)
        self.assertEqual(wl.at_hash64("blank_white"), 0x1E2C9340E14A7D07)
        self.assertEqual(wl.at_hash64("blank_terrain_ma"), 0x8017FC8D8F665CD6)
        self.assertEqual(wl.joaat_lit("CMapTypes"), wl.HASH_CMAPTYPES)
        self.assertEqual(wl.joaat_lit("CMapData"), wl.HASH_CMAPDATA)
        self.assertEqual(wl.joaat_lit("CBaseArchetypeDef"), wl.HASH_CBASEARCHETYPEDEF)

    def test_parse_shard_info(self) -> None:
        self.assertEqual(wl.parse_shard_info("ttdb_maps_3_7.ttpf"), (3, 7))
        self.assertEqual(wl.parse_shard_info("ttdb_terrain_image_based_0_1.ttpf"), (0, 1))
        self.assertIsNone(wl.parse_shard_info("ttdb_graphics.ttpf"))
        self.assertIsNone(wl.parse_shard_info("bad_5_3.ttpf"))  # k > mask
        self.assertIsNone(wl.parse_shard_info("bad_1_6.ttpf"))  # non-(2^n - 1) mask

    def test_verify_ttpf_file_and_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ttdb_test_1_3.ttpf"
            # Two strictly ascending hashes with (h & 3) == 1
            hashes = [0x0000000100000001, 0x0000000200000005]
            _make_synthetic_ttpf(p, hashes, extra_bytes=32, stream_mips=2, mips=5)

            res = wl.verify_ttpf_file(str(p), td)
            self.assertIsNotNone(res)
            self.assertEqual(res["textures"], 2)
            self.assertEqual(res["chunks"], 6)
            self.assertTrue(res["hashes_sorted"])
            self.assertTrue(res["pages_strict"])
            self.assertEqual(res["shard"], [1, 3])
            self.assertEqual(res["shard_mismatches"], 0)
            self.assertTrue(res["extra_align16"])
            self.assertTrue(res["zero_padded_to_chunk0"])
            self.assertTrue(res["chunk0_align256"])
            self.assertEqual(res["unaligned_starts"], 0)
            self.assertEqual(res["dim2d_gt1_total"], 2)
            self.assertEqual(res["dim2d_gt1_exact"], 2)

            hit = wl.lookup_hash_in_ttpf(str(p), hashes[1], td)
            self.assertIsNotNone(hit)
            self.assertEqual(hit["index"], 1)
            self.assertEqual(len(hit["chunks"]), 3)
            # Wrong shard skips without reading
            self.assertIsNone(wl.lookup_hash_in_ttpf(str(p), 0x0000000100000002, td))

    def test_verify_ttpf_detects_shard_mismatch_and_nonzero_pad(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ttdb_bad_0_3.ttpf"
            hashes = [0x0000000100000000, 0x0000000200000001]  # second violates & 3 == 0
            _make_synthetic_ttpf(p, hashes, extra_bytes=20, pad_byte=0xFF)
            res = wl.verify_ttpf_file(str(p), td)
            self.assertIsNotNone(res)
            self.assertEqual(res["shard_mismatches"], 1)
            self.assertFalse(res["extra_align16"])
            self.assertFalse(res["zero_padded_to_chunk0"])

    def test_inspect_ydr_bridge(self) -> None:
        virt = _make_synthetic_ydr_virt(
            b"test_prop.#dr",
            tex_h64=0x9BF85C063EEBEC40,
            tex_h32=0xDB273C56,
        )
        bridge = wl.inspect_ydr_bridge(virt)
        self.assertIsNotNone(bridge)
        self.assertEqual(bridge["name"], "test_prop.#dr")
        self.assertEqual(bridge["shader_count"], 1)
        self.assertEqual(bridge["sh0_hash"], 0xD41DDCC3)
        self.assertEqual(bridge["sh0_marker"], 0x6D657461)
        fr = bridge["first_ref"]
        self.assertIsNotNone(fr)
        self.assertEqual(fr["flags"], 0x00000980)
        self.assertEqual(fr["hash64"], 0x9BF85C063EEBEC40)
        self.assertEqual(fr["namespace"], 6)
        self.assertEqual(fr["hash32"], 0xDB273C56)


class TestWorldLinkerCLI(unittest.TestCase):
    def test_help_and_verify_help_without_game_dir(self) -> None:
        env = os.environ.copy()
        env["GTA6_DIR"] = str(REPO_ROOT / "__nonexistent_gta6_dir__")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        for argv in (["--help"], ["verify", "--help"]):
            with self.subTest(argv=argv):
                proc = subprocess.run(
                    [sys.executable, "-B", str(TOOLS_DIR / "world_linker.py"), *argv],
                    cwd=str(REPO_ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("usage:", (proc.stdout + proc.stderr).lower())

    def test_verify_bare_json_and_readonly_guard(self) -> None:
        from tests.test_path_args import parse_only

        gd = str(REPO_ROOT / "__nonexistent_gta6_dir__")
        ns = parse_only("world_linker", ["verify", "--game-dir", gd, "--json"])
        wl.resolve_paths(ns)
        self.assertEqual(ns.json, gta6_paths.default_out_dir("world_linker", "world_verify.json"))

        bad_out = os.path.join(gd, "out.json")
        ns_bad = parse_only("world_linker", ["verify", "--game-dir", gd, "--json", bad_out])
        with self.assertRaises(SystemExit):
            wl.resolve_paths(ns_bad)


if __name__ == "__main__":
    unittest.main()
