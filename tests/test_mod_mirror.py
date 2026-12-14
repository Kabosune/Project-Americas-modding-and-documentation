"""Offline tests for tools/mod_mirror.py (synthetic data; no game files)."""
import os
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import mod_mirror  # noqa: E402


def synth_ttpf(payload: bytes, comp: bytes) -> bytes:
    """Minimal RDS5-shaped file: one zlib chunk at 0x1100, sentinel, zero entry."""
    off = 0x1100
    pages = len(payload) // 0x1000
    end = off + len(comp)
    slot_end = (end + 0xFF) & ~0xFF
    pad = slot_end - end
    e0 = (off >> 8) | (0x20 << 24) | (1 << 30) | (pad << 52)
    e1 = (slot_end >> 8) | ((1 + pages) << 30)
    head = bytearray(off)
    head[0:4] = b"RDS5"
    struct.pack_into("<I", head, 4, 3)
    struct.pack_into("<QQQ", head, 0x18, e0, e1, 0)
    return bytes(head) + comp + bytes(pad)


class TtpfVariantTests(unittest.TestCase):
    def setUp(self):
        self.payload = os.urandom(0x2000) + bytes(0x6000)
        self.comp = zlib.compress(self.payload, 6)
        self.buf = synth_ttpf(self.payload, self.comp)

    def test_chunks(self):
        (off, csize, codec, usize), = mod_mirror.rds5_chunks(self.buf)
        self.assertEqual((off, csize, codec, usize), (0x1100, len(self.comp), 0x20, len(self.payload)))

    def test_solid_keeps_size_and_table(self):
        out, _ = mod_mirror.make_variant(self.buf, "solid")
        self.assertEqual(len(out), len(self.buf))
        self.assertEqual(out[:0x1100], self.buf[:0x1100])
        raw = zlib.decompress(out[0x1100:0x1100 + len(self.comp)])
        self.assertEqual(raw, mod_mirror.bc7_mode6_solid(255, 0, 255, 255) * (len(self.payload) // 16))

    def test_corrupt_changes_64_bytes(self):
        out, _ = mod_mirror.make_variant(self.buf, "corrupt")
        self.assertEqual(sum(a != b for a, b in zip(out, self.buf)), 64)

    def test_copy_identical(self):
        self.assertEqual(mod_mirror.make_variant(self.buf, "copy")[0], self.buf)

    def test_exact_zlib_lengths(self):
        data = b"\x11" * 0x20000
        for size in (300, 1000, 70000, 131000):
            out = mod_mirror.exact_zlib(data, size)
            self.assertEqual(len(out), size)
            self.assertEqual(zlib.decompress(out), data)

    def test_bc7_mode6_block(self):
        blk = mod_mirror.bc7_mode6_solid(255, 0, 255, 255)
        self.assertEqual(len(blk), 16)
        self.assertEqual(blk[0] & 0x7F, 0x40)  # mode 6 marker: six 0 bits then a 1


class MirrorTests(unittest.TestCase):
    def test_build_state_remove(self):
        with tempfile.TemporaryDirectory() as t:
            game = os.path.join(t, "game")
            os.makedirs(os.path.join(game, "pack", "p1"))
            for rel in ("a.rpf", os.path.join("pack", "p1", "p1.rpf")):
                with open(os.path.join(game, rel), "wb") as fh:
                    fh.write(b"x" * 10)
            dst = os.path.join(t, "mirror-x")
            rc = mod_mirror.main(["--game-dir", game, "build", dst, "--alias", "pack/p1=pack/p2", "--skip", "a.rpf"])
            self.assertEqual(rc, 0)
            self.assertFalse(os.path.exists(os.path.join(dst, "a.rpf")))
            self.assertEqual(os.stat(os.path.join(game, "pack", "p1", "p1.rpf")).st_nlink, 3)
            tsv = os.path.join(t, "s.tsv")
            mod_mirror.main(["--game-dir", game, "state", tsv, "--sha", "a.rpf"])
            with open(tsv, encoding="utf-8") as fh:
                self.assertEqual(len(fh.read().splitlines()), 2)
            mod_mirror.main(["--game-dir", game, "remove", dst])
            self.assertFalse(os.path.exists(dst))
            self.assertEqual(os.stat(os.path.join(game, "pack", "p1", "p1.rpf")).st_nlink, 1)

    def test_refuses_game_dir(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(SystemExit):
                mod_mirror.main(["--game-dir", t, "build", os.path.join(t, "m")])


if __name__ == "__main__":
    unittest.main()
