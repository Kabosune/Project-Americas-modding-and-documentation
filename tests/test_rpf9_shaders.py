#!/usr/bin/env python3
"""
Offline tests for tools/rpf9_shaders.py (T028d): SGD5 record framing, DXBC/DXIL header
parsing, the zero-block counter and the `verify` report, all on synthetic bytes (no game
files, no real shader data).

Run: python -B -m unittest tests.test_rpf9_shaders
"""

from __future__ import annotations

import contextlib
import io
import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import rpf9_shaders  # noqa: E402
import stream_scan  # noqa: E402


def make_dxbc(prog_type: int = 13, major: int = 6, minor: int = 6) -> bytes:
    """Minimal DXBC: SFI0 + DXIL (24-byte program header, XDAT tag, 4-byte NOBC stub)."""
    sfi0 = b"SFI0" + struct.pack("<I", 8) + b"\0" * 8
    body = b"XDAT" + b"\0" * 12 + b"NOBC"  # bitcode stub = last 4 bytes of the part
    dxil_ver_hdr_len = 16  # DXIL magic .. bitcode size
    bc_off = dxil_ver_hdr_len + len(body) - 4
    part = struct.pack("<II4sIII", (prog_type << 16) | (major << 4) | minor,
                       (8 + dxil_ver_hdr_len + len(body)) // 4, b"DXIL", 0x106, bc_off, 4) + body
    dxil = b"DXIL" + struct.pack("<I", len(part)) + part
    hdr_len = 32 + 4 * 2
    offs = [hdr_len, hdr_len + len(sfi0)]
    total = hdr_len + len(sfi0) + len(dxil)
    return (b"DXBC" + b"\0" * 16 + struct.pack("<HHII", 1, 0, total, 2)
            + struct.pack("<2I", *offs) + sfi0 + dxil)


def make_record(name: str, flag: int, dxbc: bytes, truncate: int = 0) -> bytes:
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    comp = co.compress(dxbc) + co.flush()
    if truncate:
        comp = comp[:-truncate] + b"\0" * truncate  # same size, broken stream
    nb = name.encode("ascii")
    return (bytes([len(nb) + 1]) + nb + b"\0" + bytes([flag]) + struct.pack("<I", len(comp))
            + rpf9_shaders.SHADER_MARKER + struct.pack("<II", len(comp), len(dxbc)) + comp)


class TestRpf9Shaders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        head = bytearray(b"RPF9".ljust(0x40, b"\0"))
        struct.pack_into("<I", head, 0x28, 0xDA72573E)
        blob = bytes(head).ljust(0x1000, b"\0") + b"SGD5" + b"\0" * 12
        self.dx_ms = make_dxbc(13)
        self.dx_ps = make_dxbc(0)
        blob += make_record("MSNC_VS_Test_0001_Wrapped", 0x41, self.dx_ms)
        blob += b"\x11" * 7
        blob += make_record("PS_Test_0002_Wrapped", 0x32, self.dx_ps)
        blob += make_record("CS_Broken_0003_Wrapped", 0x41, make_dxbc(5), truncate=6)
        blob += b"\0" * (0x2000 + 100)  # zero tail with a short last block
        self.path = os.path.join(self.tmp.name, "synthetic.rpf")
        with open(self.path, "wb") as f:
            f.write(blob)
        self.blob = blob

    def tearDown(self):
        self.tmp.cleanup()

    def test_iter_shaders_bytes_and_fileview_agree(self):
        recs = list(rpf9_shaders.iter_shaders(self.blob))
        self.assertEqual([r[2] for r in recs],
                         ["MSNC_VS_Test_0001_Wrapped", "PS_Test_0002_Wrapped", "CS_Broken_0003_Wrapped"])
        self.assertEqual([r[1] for r in recs], [0x41, 0x32, 0x41])
        with stream_scan.FileView.open_path(self.path) as fv:
            self.assertEqual(list(rpf9_shaders.iter_shaders(fv)), recs)
        idx, _f, _n, csz, usz, coff = recs[0]
        self.assertEqual(coff, idx + 12)
        self.assertEqual(zlib.decompress(self.blob[coff:coff + csz], -15), self.dx_ms)
        self.assertEqual(usz, len(self.dx_ms))

    def test_parse_dxbc(self):
        info = rpf9_shaders.parse_dxbc(self.dx_ms)
        self.assertEqual(info["total_size"], len(self.dx_ms))
        self.assertEqual([c[0] for c in info["chunks"]], ["SFI0", "DXIL"])
        major, minor, pt, magic, bc, bcs, tag = info["dxil"]
        self.assertEqual((major, minor, pt, magic, bc, bcs, tag), (6, 6, 13, b"DXIL", b"NOBC", 4, b"XDAT"))
        with self.assertRaises(ValueError):
            rpf9_shaders.parse_dxbc(b"NOPE" + self.dx_ms[4:])

    def test_count_zero_blocks_short_last_block(self):
        data = b"\1" + b"\0" * 65535 + b"\0" * 65536 + b"\0" * 100
        with open(os.path.join(self.tmp.name, "z.bin"), "wb") as f:
            f.write(data)
        with open(os.path.join(self.tmp.name, "z.bin"), "rb") as f:
            self.assertEqual(rpf9_shaders.count_zero_blocks(f, len(data)), 65536 + 100)

    def test_verify_report(self):
        buf = io.StringIO()
        with stream_scan.FileView.open_path(self.path) as fv, contextlib.redirect_stdout(buf):
            rpf9_shaders._verify(fv, examples=1)
        out = buf.getvalue()
        self.assertIn("key_id(+0x28)=0xDA72573E", out)
        self.assertIn("SGD5 magic: 1 occurrences, 1 4KiB-aligned, first @ 0x1000", out)
        self.assertIn("accepted SGD5 records: 3", out)
        self.assertIn("inflate -> DXBC of declared size: 2/3", out)
        self.assertIn("CS_Broken_0003_Wrapped", out)
        self.assertIn("DXIL shader model: {'6.6': 2}", out)
        self.assertIn("bitcode is the last bytes of the DXIL chunk: 2/2", out)
        self.assertIn("flag=0x41 prog_type=13 (ms)", out)
        self.assertIn("flag=0x32 prog_type=0 (ps)", out)


if __name__ == "__main__":
    unittest.main()
