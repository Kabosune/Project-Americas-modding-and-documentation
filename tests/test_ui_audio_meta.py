#!/usr/bin/env python3
"""
Unit tests for the bounded-memory reader in tools/ui_audio_meta_inspect.py (T026).

Synthetic data only (no game files): checks that ChunkedFile behaves like bytes for
find()/slicing across window borders, and that the streaming zlib/RPF9/PSIN helpers
return the same results as the whole-buffer helpers in script_inspect.
"""

from __future__ import annotations

import os
import random
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import script_inspect  # noqa: E402
import ui_audio_meta_inspect as ua  # noqa: E402


class _TmpFile:
    def __init__(self, data: bytes) -> None:
        fd, self.path = tempfile.mkstemp(prefix="t026_", suffix=".bin")
        with os.fdopen(fd, "wb") as f:
            f.write(data)

    def __enter__(self) -> str:
        return self.path

    def __exit__(self, *exc) -> None:
        os.remove(self.path)


def _synthetic_archive(seed: int = 1) -> bytes:
    """Random bytes with planted 9FPR headers, zlib streams (some PSIN-led) and stray 78 DA pairs."""
    rnd = random.Random(seed)
    out = bytearray(rnd.randbytes(3000))
    for k in range(6):
        # 4 KB-aligned RPF9 header
        out += b"\x00" * ((-len(out)) % 0x1000)
        out += b"9FPR" + struct.pack("<11I", *range(k, k + 11)) + b"\x00" * 16
        for j in range(5):
            out += b"\x00" * ((-len(out)) % 16)
            magic = b"PSIN" if j % 2 == 0 else b"RBF0"
            out += zlib.compress(magic + rnd.randbytes(200) + b"CHKS" + bytes(16), 9)
            out += b"\x78\xda" + rnd.randbytes(7)  # false-positive zlib header
        out += rnd.randbytes(rnd.randrange(50, 500))
    out += b"9FPR"  # unaligned / truncated: must be ignored
    return bytes(out)


class TestChunkedFile(unittest.TestCase):
    def test_find_matches_bytes_across_windows(self) -> None:
        data = _synthetic_archive()
        pats = [b"9FPR", b"\x78\xda", b"PSIN", b"CHKS", b"\x00\x00\x00", b"not-present"]
        with _TmpFile(data) as path:
            for window in (1, 2, 3, 5, 64, 4096, 1 << 20):
                with ua.ChunkedFile(path, window=window) as cf:
                    self.assertEqual(len(cf), len(data))
                    for pat in pats:
                        for start, end in ((0, None), (17, None), (100, 5000), (0, len(data) + 99), (4000, 4001)):
                            with self.subTest(window=window, pat=pat, start=start, end=end):
                                pos = start
                                for _ in range(200):  # walk successive matches
                                    i = cf.find(pat, pos, end)
                                    self.assertEqual(i, data.find(pat, pos, end))
                                    if i == -1:
                                        break
                                    pos = i + 1

    def test_slices_and_index(self) -> None:
        data = _synthetic_archive(2)
        rnd = random.Random(7)
        with _TmpFile(data) as path, ua.ChunkedFile(path, window=37) as cf:
            for _ in range(500):
                a = rnd.randrange(0, len(data) + 50)
                b = a + rnd.randrange(0, 300)
                self.assertEqual(cf[a:b], data[a:b])
            self.assertEqual(cf[:10], data[:10])
            self.assertEqual(cf[len(data) - 5 :], data[-5:])
            self.assertEqual(cf[123], data[123])
            self.assertEqual(cf[-1], data[-1])
            self.assertEqual(cf[100:50], b"")

    def test_rpf9_headers_and_zlib_streams_match_whole_buffer(self) -> None:
        data = _synthetic_archive(3)
        with _TmpFile(data) as path, ua.ChunkedFile(path, window=513) as cf:
            self.assertEqual(ua.find_rpf9_headers(cf), script_inspect.find_rpf9_headers(data))
            self.assertEqual(ua.find_rpf9_headers(cf), ua.find_rpf9_headers(data))
            streams = list(ua.iter_zlib_streams(cf))
            self.assertEqual(streams, script_inspect.scan_zlib_streams(data))
            hdrs = ua.find_rpf9_headers(cf)
            st, en = hdrs[1][0], hdrs[2][0]
            self.assertEqual(list(ua.iter_zlib_streams(cf, st, en)), script_inspect.scan_zlib_streams(data[st:en]))
            self.assertEqual(ua.first_zlib_stream(cf, st, en), script_inspect.scan_zlib_streams(data[st:en])[0])

    def test_psin_cut_keeps_first_psos(self) -> None:
        data = _synthetic_archive(4)
        with _TmpFile(data) as path, ua.ChunkedFile(path, window=300) as cf:
            st, en = 0, len(data)
            full = script_inspect.reassemble_psos(data, st)
            self.assertGreater(len(full), 5)
            for keep in (0, 1, 2, 5, len(full), len(full) + 3):
                with self.subTest(keep=keep):
                    total, cut = ua.count_psin_starts(cf, st, en, keep)
                    self.assertEqual(total, len(full))
                    part = script_inspect.reassemble_psos(cf[st:cut], st)
                    n = min(keep, total)
                    self.assertEqual(len(part), n)
                    for a, b in zip(part, full[:n]):
                        self.assertEqual(a["offset"], b["offset"])
                        self.assertEqual(a["data"], b["data"])


if __name__ == "__main__":
    unittest.main()
