"""Offline tests for `pso_decode.py scan` per-PSO error handling (T029).

Builds synthetic PSO buffers (no game data): one minimal valid RAGE 9 PSO and one
that walks cleanly but has no LSCH section, then scans a fake archive holding both.
"""

import argparse
import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import pso_decode  # noqa: E402


def section(magic: bytes, payload: bytes) -> bytes:
    return magic + struct.pack(">I", 8 + len(payload)) + payload


def valid_pso() -> bytes:
    """Minimal RAGE 9 PSO: 0 structs/enums/blocks, all seven required sections."""
    lrsc = bytearray(80)
    lrsc[0:4] = b"0DRP"
    body = (
        section(b"PSIN", b"p" * 8)  # 0 block headers + 8-byte alignment pad
        + section(b"LSCH", b"")
        + section(b"LENM", b"")
        + section(b"LSNS", b"")
        + section(b"LGID", b"")
        + section(b"LRSC", bytes(lrsc))
    )
    total = len(body) + 20
    return body + section(b"CHKS", struct.pack(">II4s", total, 0x12345678, b"zppp"))


def no_lsch_pso() -> bytes:
    """Section walk is valid but the RAGE 9 schema sections are absent (PMAP/PSCH/PSIG/STNS layout)."""
    body = (
        section(b"PSIN", b"\x00" * 16)
        + section(b"PMAP", b"\x00" * 16)
        + section(b"PSCH", b"\x00" * 16)
        + section(b"PSIG", b"\x00" * 4)
        + section(b"STNS", b"\x00" * 8)
    )
    total = len(body) + 20
    return body + section(b"CHKS", struct.pack(">II4s", total, 0, b"zppp"))


def fake_archive(*psos: bytes) -> tuple:
    """Bytes with each PSO zlib-compressed at a 0x100-aligned offset; returns (data, offsets)."""
    out = bytearray(b"9FPR" + b"\x00" * 0xFC)
    offs = []
    for p in psos:
        offs.append(len(out))
        z = zlib.compress(p, 9)
        assert z[:2] == b"\x78\xda"
        out += z
        out += b"\x00" * (-len(out) % 0x100)
    return bytes(out), offs


class ScanErrorTests(unittest.TestCase):
    def test_synthetic_buffers(self):
        self.assertEqual(pso_decode.parse_pso_bytes(valid_pso()).num_structs, 0)
        with self.assertRaisesRegex(ValueError, "Missing required section LSCH"):
            pso_decode.parse_pso_bytes(no_lsch_pso())

    def test_iter_finds_both(self):
        data, offs = fake_archive(valid_pso(), no_lsch_pso())
        self.assertEqual([o for o, _ in pso_decode.iter_psos_in(data)], offs)

    def test_error_kind(self):
        self.assertEqual(pso_decode.pso_error_kind(ValueError("Missing required section LSCH")),
                         "ValueError: Missing required section LSCH")
        self.assertEqual(pso_decode.pso_error_kind(ValueError("LSCH size mismatch: expected 96, got 0x50")),
                         "ValueError: LSCH size mismatch: expected N, got N")

    def test_scan_rows_continues(self):
        items = [(0x100, valid_pso()), (0x200, no_lsch_pso()), (0x300, valid_pso())]
        lines = []
        rows, errors = pso_decode.scan_rows(items, emit=lines.append)
        self.assertEqual([r["index"] for r in rows], [1, 3])
        self.assertEqual(len(errors), 1)
        e = errors[0]
        self.assertEqual((e["index"], e["offset"]), (2, "0x00000200"))
        self.assertEqual(e["kind"], "ValueError: Missing required section LSCH")
        self.assertEqual([s["magic"] for s in e["sections"]], ["PSIN", "PMAP", "PSCH", "PSIG", "STNS", "CHKS"])
        self.assertEqual(len(lines), 3)
        self.assertIn("PARSE ERROR", lines[1])
        self.assertEqual(pso_decode.error_summary(errors), {"ValueError: Missing required section LSCH": 1})


class CmdScanTests(unittest.TestCase):
    def _run(self, data: bytes, as_json: bool) -> str:
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "fake.rpf")
            with open(path, "wb") as f:
                f.write(data)
            args = argparse.Namespace(rpf=path, max_mb=0, limit=0, json=as_json)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = pso_decode.cmd_scan(args)
            self.assertEqual(rc, 0)
            return buf.getvalue()

    def test_text_reports_and_continues(self):
        data, offs = fake_archive(valid_pso(), no_lsch_pso(), valid_pso())
        out = self._run(data, False)
        self.assertIn(f"[#   2] @ 0x{offs[1]:08X}", out)
        self.assertIn("PARSE ERROR: Missing required section LSCH", out)
        self.assertIn(f"[#   3] @ 0x{offs[2]:08X}", out)
        self.assertIn("Found 2 complete RAGE 9 PSO files", out)
        self.assertIn("Parse errors: 1 PSO(s) failed to parse", out)
        self.assertIn("     1  ValueError: Missing required section LSCH", out)

    def test_json_with_errors(self):
        data, offs = fake_archive(valid_pso(), no_lsch_pso())
        d = json.loads(self._run(data, True))
        self.assertEqual(sorted(d), ["parse_errors", "psos"])
        self.assertEqual(len(d["psos"]), 1)
        self.assertEqual(sorted(d["psos"][0]), sorted(
            ["index", "offset", "size", "root_id", "root_struct", "structs", "enums", "blocks", "guids", "namespaces"]))
        pe = d["parse_errors"]
        self.assertEqual(pe["count"], 1)
        self.assertEqual(pe["by_kind"], {"ValueError: Missing required section LSCH": 1})
        self.assertEqual(pe["errors"][0]["offset"], f"0x{offs[1]:08X}")

    def test_json_without_errors_is_plain_list(self):
        data, _ = fake_archive(valid_pso(), valid_pso())
        d = json.loads(self._run(data, True))
        self.assertIsInstance(d, list)
        self.assertEqual(len(d), 2)

    def test_text_without_errors_has_no_error_block(self):
        data, _ = fake_archive(valid_pso())
        out = self._run(data, False)
        self.assertIn("Found 1 complete RAGE 9 PSO files", out)
        self.assertNotIn("Parse errors", out)
        self.assertNotIn("PARSE ERROR", out)


if __name__ == "__main__":
    unittest.main()
