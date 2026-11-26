#!/usr/bin/env python3
"""
Offline unit tests for bounded-memory streaming in tools/script_inspect.py (T031a).

Synthetic data only (no game files): verifies that script_inspect's streaming helpers
(find_rpf9_headers, iter_zlib_streams, first_zlib_stream, iter_psos, reassemble_psos,
reassemble_binary_resource, scan_encrypted_rsc) and all 4 CLI subcommands (summary,
graph, psos, encrypted) produce byte-identical results across bytes and FileView with
small odd chunk boundaries, plus --help / CLI argument parsing.
"""

from __future__ import annotations

import contextlib
import io
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import script_inspect  # noqa: E402
import stream_scan  # noqa: E402


def _pad(buf: bytearray, align: int) -> None:
    rem = len(buf) % align
    if rem:
        buf += b"\x00" * (align - rem)


def _make_rpf9_header(u1: int, count: int, key_id: int = 0x5A5B4C6F, ver: int = 0x00000001) -> bytes:
    fields = [0x52504639, u1, 0, 0, 0, 0, 0, 0, 0, count, key_id, ver]
    return b"9FPR" + struct.pack("<11I", *fields[1:]) + b"\x00" * 16


def _make_pso_blob(root_hash: int, payload_body: bytes) -> bytes:
    """Build a valid PSIN + LSCH + CHKS PSO blob whose CHKS declares exact total size."""
    psin = b"PSIN" + struct.pack(">I", 8 + len(payload_body)) + payload_body
    lsch = b"LSCH" + struct.pack(">I", 16) + struct.pack("<I", root_hash) + b"\x00" * 4
    total_sz = len(psin) + len(lsch) + 20
    chks = b"CHKS" + struct.pack(">I", 20) + struct.pack(">I", total_sz) + b"\x00" * 8
    return psin + lsch + chks


def _make_object_graph_blob() -> bytes:
    """Build a minimal valid RAGE 9 binary object graph accepted by parse_object_graph()."""
    obj_count = 3
    table_end = 0x28 + obj_count * 8
    # Object 0: top-level entry (q0 != 0), 32 bytes
    obj0 = struct.pack("<2Q", (0x12345678 << 32) | 1, 0xAABBCCDD) + b"qqqq" + b"\x00" * 12
    # Object 1: array container (q0 == 0, q1 == 0x14, cnt=5, cap=8, stride=16), 32 bytes
    obj1 = struct.pack("<2Q3I", 0, 0x14, 5, 8, 16) + b"\x00" * 4
    # Object 2: 32-byte typed hash node (q0 == 0, q1 = type_hash), 32 bytes
    obj2 = struct.pack("<2Q", 0, 0xDEADBEEF) + b"qqqq" + b"\x00" * 12

    p0 = table_end
    p1 = p0 + len(obj0)
    p2 = p1 + len(obj1)
    hdr = bytearray(0x28)
    struct.pack_into("<I", hdr, 0x14, obj_count)
    ptrs = struct.pack(f"<{obj_count}Q", p0, p1, p2)
    return bytes(hdr) + ptrs + obj0 + obj1 + obj2


def _build_synthetic_script_rpf() -> tuple[bytes, dict[str, tuple[int, int]]]:
    """
    Build a synthetic RPF9 archive containing:
      - Root RPF9 @ 0x0000
      - Nested #0: mixed (1 encrypted RSC slot + 2-chunk zlib binary object graph)
      - Nested #1: unencrypted PSOs (1 single-chunk PSO + 1 multi-chunk PSO with raw 64KB gap & raw CHKS tail)
      - Nested #2: encrypted RSC (.ysc) 4KB-aligned slots
      - Nested #3: encrypted non-RSC pages (no 16B zeroed RSC header)
    """
    buf = bytearray()
    buf += _make_rpf9_header(u1=0x100, count=4, key_id=0x5A5B4C6F)
    _pad(buf, 0x1000)

    ranges: dict[str, tuple[int, int]] = {}

    # Nested #0: mixed encrypted RSC + binary object graph
    n0_start = len(buf)
    buf += _make_rpf9_header(u1=0x400, count=2)
    _pad(buf, 0x1000)
    # 1 encrypted RSC slot at payload_rel = 0x1000
    buf += b"\x00" * 16 + b"\xab\xcd" + bytes(range(14, 64)) + b"\x00" * (0x1000 - 68)
    # False-positive zlib header before the real graph
    buf += b"\x78\xda\xff\xff\x00\x00"
    _pad(buf, 16)
    og_blob = _make_object_graph_blob()
    # Split object graph into two zlib chunks aligned to 16B
    half = len(og_blob) // 2
    buf += zlib.compress(og_blob[:half], 9)
    _pad(buf, 16)
    buf += zlib.compress(og_blob[half:], 9)
    _pad(buf, 0x1000)
    ranges["nested0"] = (n0_start, len(buf))

    # Nested #1: PSOs (PSIN)
    n1_start = len(buf)
    buf += _make_rpf9_header(u1=0x400, count=2)
    _pad(buf, 0x1000)
    # PSO 0: single zlib chunk
    pso0 = _make_pso_blob(0x11223344, b"A" * 120)
    buf += zlib.compress(pso0, 9)
    _pad(buf, 16)
    # PSO 1: zlib chunk 1 + raw 64KB uncompressed gap + zlib chunk 2 + raw uncompressed tail containing CHKS
    raw_gap = b"G" * 0x10000
    body_part1 = b"B" * 64
    body_part2 = b"C" * 64
    pso1_full = _make_pso_blob(0x55667788, body_part1 + raw_gap + body_part2)
    # Split: [PSIN header + body_part1] (zlib), [raw_gap] (raw 64KB), [body_part2 + LSCH] (zlib), [CHKS] (raw tail)
    p1_end = 8 + len(body_part1)
    gap_end = p1_end + len(raw_gap)
    chks_start = len(pso1_full) - 20
    buf += zlib.compress(pso1_full[:p1_end], 9)
    _pad(buf, 16)
    buf += raw_gap  # exact 0x10000 gap between aligned_prev and next zlib stream
    buf += zlib.compress(pso1_full[gap_end:chks_start], 9)
    _pad(buf, 16)
    buf += pso1_full[chks_start:]  # raw uncompressed CHKS tail
    _pad(buf, 0x1000)
    ranges["nested1"] = (n1_start, len(buf))

    # Nested #2: encrypted RSC (.ysc) 4KB-aligned slots
    n2_start = len(buf)
    buf += _make_rpf9_header(u1=0x400, count=2)
    _pad(buf, 0x1000)
    # Slot 0: 8KB slot with 300B payload (last byte non-zero)
    buf += b"\x00" * 16 + b"\x11\x22" + b"\x5a" * 298
    _pad(buf, 0x2000)
    # Slot 1: 4KB slot with 65B payload (tests 16-byte block rounding)
    buf += b"\x00" * 16 + b"\x33\x44" + b"\x7f" * 63
    _pad(buf, 0x1000)
    ranges["nested2"] = (n2_start, len(buf))

    # Nested #3: encrypted non-RSC pages (no 16B zeroed header)
    n3_start = len(buf)
    buf += _make_rpf9_header(u1=0x400, count=1)
    _pad(buf, 0x1000)
    buf += b"\xde\xad\xbe\xef\x01\x02\x03\x04" + b"\xaa" * (0x2000 - 8)
    ranges["nested3"] = (n3_start, len(buf))

    return bytes(buf), ranges


class TestScriptInspectStreaming(unittest.TestCase):
    def setUp(self) -> None:
        self.blob, self.ranges = _build_synthetic_script_rpf()

    def test_helpers_match_bytes_across_small_chunk_boundaries(self) -> None:
        ref_rpfs = script_inspect.find_rpf9_headers(self.blob)
        self.assertEqual(len(ref_rpfs), 5)

        n0_s, n0_e = self.ranges["nested0"]
        n1_s, n1_e = self.ranges["nested1"]
        n2_s, n2_e = self.ranges["nested2"]

        ref_n0_streams = script_inspect.scan_zlib_streams(self.blob[n0_s:n0_e])
        ref_n1_psos = script_inspect.reassemble_psos(self.blob[n1_s:n1_e], n1_s)
        ref_og_blob, ref_og_nch = script_inspect.reassemble_binary_resource(
            self.blob[n0_s:n0_e], ref_n0_streams[0][0]
        )
        ref_enc_n0 = script_inspect.scan_encrypted_rsc(
            self.blob[n0_s : n0_s + ref_n0_streams[0][0]], n0_s, 0x1000
        )
        ref_enc_n2 = script_inspect.scan_encrypted_rsc(self.blob[n2_s:n2_e], n2_s, 0x1000)

        self.assertEqual(len(ref_n1_psos), 2)
        self.assertTrue(all(p["chks_ok"] for p in ref_n1_psos))
        self.assertEqual(ref_n1_psos[1]["zlib_chunks"], 2)
        self.assertEqual(ref_n1_psos[1]["raw_chunks"], 2)  # 1 raw 64KB gap + 1 raw CHKS tail
        self.assertIsNotNone(script_inspect.parse_object_graph(ref_og_blob))
        self.assertEqual(len(ref_enc_n0), 1)
        self.assertEqual(len(ref_enc_n2), 2)

        for chunk in (17, 127, 4099):
            with self.subTest(chunk=chunk):
                view = stream_scan.FileView(
                    io.BytesIO(self.blob), len(self.blob), chunk=chunk, backoff=min(32, chunk), side=min(64, chunk)
                )
                self.assertEqual(script_inspect.find_rpf9_headers(view), ref_rpfs)
                self.assertEqual(
                    script_inspect.scan_zlib_streams(view, n0_s, n0_e),
                    ref_n0_streams,
                )
                self.assertEqual(
                    script_inspect.first_zlib_stream(view, n0_s, n0_e),
                    ref_n0_streams[0],
                )
                self.assertIsNone(script_inspect.first_zlib_stream(view, n2_s, n2_e))
                self.assertEqual(
                    script_inspect.reassemble_psos(view, n1_s, n1_s, n1_e),
                    ref_n1_psos,
                )
                meta_psos = list(script_inspect.iter_psos(view, n1_s, n1_s, n1_e, include_data=False))
                self.assertEqual(len(meta_psos), len(ref_n1_psos))
                for m, full in zip(meta_psos, ref_n1_psos):
                    self.assertNotIn("data", m)
                    self.assertEqual(m["size"], len(full["data"]))
                    for k in ("offset", "zlib_chunks", "raw_chunks", "chks_ok", "root_hash", "sections"):
                        self.assertEqual(m[k], full[k])

                got_og_blob, got_og_nch = script_inspect.reassemble_binary_resource(
                    view, ref_n0_streams[0][0], n0_s, n0_e
                )
                self.assertEqual((got_og_blob, got_og_nch), (ref_og_blob, ref_og_nch))
                self.assertEqual(
                    script_inspect.scan_encrypted_rsc(view, n0_s, 0x1000, n0_s, n0_s + ref_n0_streams[0][0]),
                    ref_enc_n0,
                )
                self.assertEqual(
                    script_inspect.scan_encrypted_rsc(view, n2_s, 0x1000, n2_s, n2_e),
                    ref_enc_n2,
                )

    def test_commands_identical_across_chunk_sizes(self) -> None:
        fd, path = tempfile.mkstemp(prefix="t031a_", suffix=".rpf")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(self.blob)

            def _run_all() -> dict[str, str]:
                outputs: dict[str, str] = {}
                for name, fn in (
                    ("summary", lambda: script_inspect.cmd_summary(path)),
                    ("graph", lambda: script_inspect.cmd_graph(path)),
                    ("psos", lambda: script_inspect.cmd_psos(path, 5)),
                    ("encrypted", lambda: script_inspect.cmd_encrypted(path, 5)),
                ):
                    sio = io.StringIO()
                    with contextlib.redirect_stdout(sio):
                        fn()
                    outputs[name] = sio.getvalue()
                return outputs

            default_out = _run_all()
            self.assertIn("Nested RPF9 archives: 4", default_out["summary"])
            self.assertIn("2/2 CHKS verified", default_out["summary"])
            self.assertIn("Object count (+0x14): 3", default_out["graph"])
            self.assertIn("CHKS exact match: 2/2", default_out["psos"])
            self.assertIn("Entries (16B zeroed RSC @ 4KB): 2", default_out["encrypted"])

            orig_defaults = stream_scan.FileView.__init__.__defaults__
            try:
                stream_scan.FileView.__init__.__defaults__ = (None, 257, 64, 128)
                small_chunk_out = _run_all()
            finally:
                stream_scan.FileView.__init__.__defaults__ = orig_defaults

            self.assertEqual(default_out, small_chunk_out)
        finally:
            os.remove(path)

    def test_cli_help_offline(self) -> None:
        script = str(TOOLS_DIR / "script_inspect.py")
        for args in (
            ["--help"],
            ["summary", "--help"],
            ["graph", "--help"],
            ["psos", "--help"],
            ["encrypted", "--help"],
        ):
            with self.subTest(args=args):
                p = subprocess.run(
                    [sys.executable, "-B", script, *args],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(p.returncode, 0, msg=p.stderr)
                self.assertIn("usage:", p.stdout.lower())


if __name__ == "__main__":
    unittest.main()
