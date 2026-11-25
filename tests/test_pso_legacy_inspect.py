"""Offline tests for tools/pso_legacy_inspect.py (T038).

Builds a synthetic legacy-layout PSO (PSIN / PMAP / PSCH / PSIG / STDN / STNS / CHKS) from
scratch following docs/pso_legacy_psch.md. No game data is used.
"""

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
import pso_legacy_inspect as L  # noqa: E402

ROOT = 0x11112222
ENUM = 0x33334444
ANON = 0x00000100


def section(magic: bytes, payload: bytes) -> bytes:
    return magic + struct.pack(">I", 8 + len(payload)) + payload


def pad16(b: bytes) -> bytes:
    return b + b"p" * (-len(b) % 16)


def legacy_pso(stdn: bool = True, bad_psig: bool = False) -> bytes:
    # PSIN: 8 'p' lead pad, block 1 (0x01 text, 6 B) at +0x10, block 2 (one ROOT, 32 B) at +0x20
    psin_body = b"p" * 8 + pad16(b"abcde\0") + bytes(32)
    psin = section(b"PSIN", psin_body)
    pmap = (struct.pack(">IIH", 2, 0, 2) + b"p" * 6
            + struct.pack(">IIII", 0x01, 0x10, 0, 6)
            + struct.pack(">IIII", ROOT, 0x20, 0, 32))
    pmap = section(b"PMAP", pmap)
    # PSCH: 2 entries (struct ROOT, enum ENUM)
    members = [
        (0xAAAA0001, 0x07, 0x00, 0x00, 0),           # float
        (0xAAAA0002, 0x0E, 0x01, 0x04, ENUM),        # enum -> ENUM
        (ANON, 0x0B, 0x07, 0x00, 0),                 # anonymous array element
        (0xAAAA0003, 0x0D, 0x00, 0x08, 2),           # array, element = member 2
        (ANON, 0x07, 0x00, 0x00, 0),                 # map key
        (ANON, 0x07, 0x00, 0x00, 0),                 # map value
        (0xAAAA0004, 0x10, 0x01, 0x18, (4 << 16) | 5),
    ]
    srec = struct.pack(">BBHII", 0, 0, len(members), 32, 0) + b"".join(
        struct.pack(">IBBHI", *m) for m in members)
    vals = [(0xBBBB0001, 0), (0xBBBB0002, 1), (0xBBBB0003, -1)]
    erec = struct.pack(">BBH", 1, 0, len(vals)) + b"".join(struct.pack(">IIq", h, 0, v) for h, v in vals)
    first = 0x0C + 2 * 8
    psch = struct.pack(">I", 2) + struct.pack(">II", ROOT, first) + struct.pack(">II", ENUM, first + len(srec))
    psch = section(b"PSCH", psch + srec + erec)
    psig = section(b"PSIG", struct.pack(">II", 0x5151, 0x5252) + (b"\0" * 4 if bad_psig else b""))
    blob = bytes(range(16))
    stns = struct.pack("<III", 1, 0x0101, len(blob)) + blob
    stns = section(b"STNS", stns + bytes(-len(stns) % 16))
    body = psin + pmap + psch + psig + (section(b"STDN", blob) if stdn else b"") + stns
    total = len(body) + 20
    return body + section(b"CHKS", struct.pack(">II4s", total, 0xDEADBEEF, b"zppp"))


def fake_archive(*psos: bytes) -> tuple:
    out = bytearray(b"9FPR" + b"\x00" * 0xFC)
    offs = []
    for p in psos:
        offs.append(len(out))
        z = zlib.compress(p, 9)
        out += z
        out += b"\x00" * (-len(out) % 0x100)
    return bytes(out), offs


def rage9_pso() -> bytes:
    lrsc = bytearray(80)
    lrsc[0:4] = b"0DRP"
    body = (section(b"PSIN", b"p" * 8) + section(b"LSCH", b"") + section(b"LENM", b"")
            + section(b"LSNS", b"") + section(b"LGID", b"") + section(b"LRSC", bytes(lrsc)))
    total = len(body) + 20
    return body + section(b"CHKS", struct.pack(">II4s", total, 0, b"zppp"))


class ParseTests(unittest.TestCase):
    def test_all_checks_pass(self):
        info = L.parse_legacy_pso(legacy_pso())
        failed = [k for k, v in info["checks"].items() if not v]
        self.assertEqual(failed, [])
        self.assertEqual(info["pmap"]["root_id"], 2)
        self.assertEqual([e["name_hash"] for e in info["pmap"]["entries"]], [0x01, ROOT])
        ps = info["psch"]
        self.assertEqual((ps["count"], len(ps["structs"]), len(ps["enums"])), (2, 1, 1))
        self.assertEqual(len(ps["structs"][0]["members"]), 7)
        self.assertEqual([v["value"] for v in ps["enums"][0]["values"]], [0, 1, -1])
        self.assertEqual(info["psig"]["count"], 2)
        self.assertEqual(info["stns"]["namespaces"][0]["ns_id"], 0x0101)
        self.assertEqual(info["string_sections"]["STDN"]["common_prefix"], 16)
        self.assertEqual(info["chks"]["tag"], "zppp")

    def test_pso_decode_rejects_it(self):
        with self.assertRaisesRegex(ValueError, "Missing required section LSCH"):
            pso_decode.parse_pso_bytes(legacy_pso())

    def test_bad_psig_detected(self):
        info = L.parse_legacy_pso(legacy_pso(bad_psig=True))
        self.assertFalse(info["checks"]["psig_count_eq_psch_count"])

    def test_psin_gap_not_pad_detected(self):
        raw = bytearray(legacy_pso())
        raw[0x16] = 0x00  # inside the 'p' gap after the 6-byte text block at PSIN+0x10
        self.assertFalse(L.parse_legacy_pso(bytes(raw))["checks"]["psin_gaps_pad"])

    def test_rage9_is_not_legacy(self):
        with self.assertRaisesRegex(ValueError, "Not a legacy"):
            L.parse_legacy_pso(rage9_pso())


class CliTests(unittest.TestCase):
    def _run(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = L.main(argv)
        return rc, out.getvalue()

    def test_scan_verify_crosscheck(self):
        data, offs = fake_archive(rage9_pso(), legacy_pso(), legacy_pso(stdn=False))
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "fake.rpf")
            with open(path, "wb") as f:
                f.write(data)
            rc, out = self._run(["scan", path, "--json"])
            self.assertEqual(rc, 0)
            doc = json.loads(out)
            self.assertEqual(doc["count"], 2)
            self.assertEqual([r["offset"] for r in doc["psos"]], [f"0x{o:08X}" for o in offs[1:]])
            # --start skips the first legacy PSO; offsets stay absolute
            rc, out = self._run(["scan", path, "--json", "--start", hex(offs[2])])
            self.assertEqual([r["offset"] for r in json.loads(out)["psos"]], [f"0x{offs[2]:08X}"])
            rc, out = self._run(["verify", path])
            self.assertEqual(rc, 0)
            self.assertIn("Legacy PSOs: 2 (0 parse error(s))", out)
            rc, out = self._run(["crosscheck", path])
            self.assertIn("(legacy PSCH layout: 2)", out)
            self.assertIn("Missing required section LSCH", out)

    def test_inspect_standalone(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "one.pso")
            with open(path, "wb") as f:
                f.write(legacy_pso())
            rc, out = self._run(["inspect", path, "--members"])
            self.assertEqual(rc, 0)
            self.assertIn("PSCH: 2 entries = 1 structs (7 members), 1 enums (3 values)", out)
            self.assertIn("Checks: 29/29 passed", out)


if __name__ == "__main__":
    unittest.main()
