#!/usr/bin/env python3
"""Offline tests for the T070 texture name list (tools/data/ttdb_texture_names.tsv) and its loaders.

No game files needed: the committed list is checked for internal consistency (every name hashes to its key),
and the build/verify path runs on a synthetic RDS5/ETPF file."""

from __future__ import annotations

import io
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))

import hash_resolver as hr  # noqa: E402
import ttpf_inspect as tt  # noqa: E402


def synthetic_ttpf(keys) -> bytes:
    """Smallest RDS5 + ETPF layout etpf_dir() reads: 1 index block, 2 chunk entries, N descriptors and keys."""
    n, e = len(keys), 16 * len(keys)
    hdr = struct.pack("<4sIIIII", b"RDS5", 2, 0x1000 * n, 22 << 24, 1, 0)
    table = struct.pack("<2Q", 0x1000 >> 8, 0x1100 >> 8)
    descs = b"".join(struct.pack("<4I", 0, 0, i, 0) for i in range(n))
    etpf = struct.pack("<4sIII", b"ETPF", 0x27A, n, e) + descs
    etpf += struct.pack(f"<{n}Q", *keys) + struct.pack(f"<{n}Q", *range(n)) + bytes(e)
    buf = bytearray(0x1100)
    buf[: len(hdr)] = hdr
    buf[0x18: 0x18 + len(table)] = table
    buf[0x100: 0x100 + len(etpf)] = etpf
    return bytes(buf)


class TestCommittedList(unittest.TestCase):
    def test_list_is_consistent(self):
        self.assertTrue(os.path.isfile(tt.NAMES_TSV), tt.NAMES_TSV)
        with open(tt.NAMES_TSV, encoding="utf-8", newline="") as f:
            text = f.read()
        self.assertNotIn("\r", text)
        lines = text.split("\n")
        self.assertEqual(lines[0], "\t".join(tt.NAMES_HEADER))
        self.assertEqual(lines[-1], "")
        rows = [ln.split("\t") for ln in lines[1:-1]]
        self.assertGreater(len(rows), 17000)
        parsed = [(int(k, 16), nm, rel, int(i), folder) for k, nm, rel, i, folder in rows]
        self.assertEqual(parsed, sorted(parsed), "rows sorted by key, file, index")
        self.assertEqual(len({(r[2], r[3]) for r in parsed}), len(parsed), "one row per directory entry")
        key_name = {}
        for k, nm, rel, _i, folder in parsed:
            self.assertEqual(hr.at_hash64(nm), k, nm)
            self.assertEqual(key_name.setdefault(k, nm), nm, "one name per key")
            self.assertTrue(rel.startswith(("data/ttdb/", "pack/")) and rel.endswith(".ttpf"), rel)
            self.assertEqual(folder, tt.ttpf_folder(rel))
        self.assertEqual(tt.load_names(), key_name)

    def test_hash_resolver_loads_list(self):
        db = hr.HashDatabase()
        added = db.load_name_tsv(hr.TEXTURE_NAMES_TSV)
        self.assertEqual(added, len(tt.load_names()))
        self.assertEqual(db.resolve_hash64(hr.at_hash64("controller")), "controller")
        self.assertEqual(db.sources["ttdb_texture_names"], added)


class TestReadRows(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.td.cleanup()

    def _write(self, name, text):
        p = os.path.join(self.td.name, name)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return p

    def test_formats(self):
        k = hr.at_hash64("controller")
        want = [(k, "data/ttdb/ui/platform.ttpf", 0, "controller")]
        repo = self._write("repo.tsv", "hash64\tname\tttpf_file\tindex\tfolder\n"
                                       f"{k:016X}\tcontroller\tdata/ttdb/ui/platform.ttpf\t0\tui\n")
        research = self._write("research.tsv", "atHash64\tfile\tindex\tname\tstage\tstatus\r\n"
                                               f"{k:016X}\tdata/ttdb/ui/platform.ttpf\t0\tcontroller\tp\tprior\r\n")
        bare = self._write("bare.tsv", f"# comment\n{k:016X}\tdata/ttdb/ui/platform.ttpf\t0\tcontroller\n")
        for p in (repo, research, bare):
            self.assertEqual(list(tt.read_name_rows(p)), want, p)


class TestBuildRows(unittest.TestCase):
    def setUp(self):
        self.names = ["alpha_nm", "beta_ma", "gamma_tint"]
        self.keys = sorted(hr.at_hash64(n) for n in self.names)
        self.td = tempfile.TemporaryDirectory()
        self.game = os.path.join(self.td.name, "game")
        for sub, keys in (("data/ttdb/props", self.keys), ("data/ttdb/maps", self.keys[:1])):
            os.makedirs(os.path.join(self.game, sub))
            with open(os.path.join(self.game, sub, "t.ttpf"), "wb") as f:
                f.write(synthetic_ttpf(keys))

    def tearDown(self):
        self.td.cleanup()

    def test_build_and_verify(self):
        root = os.path.join(self.game, "data", "ttdb")
        dirs = {os.path.relpath(p, self.game).replace("\\", "/"): tt.etpf_dir(p) for p in tt.iter_ttpf(root)}
        self.assertEqual(sorted(dirs), ["data/ttdb/maps/t.ttpf", "data/ttdb/props/t.ttpf"])
        rows, unplaced, coll = tt.build_name_rows(dirs, self.names + ["not_a_texture"])
        self.assertEqual((len(rows), unplaced, coll), (4, 1, 0))  # first key sits in both files
        for k, nm, rel, i, folder in rows:
            self.assertEqual(dirs[rel]["h1"][i], k)
            self.assertEqual(hr.at_hash64(nm), k)
            self.assertEqual(folder, rel.split("/")[2])
        out = os.path.join(self.td.name, "names.tsv")
        tt.write_name_rows(rows, out)
        # add a row with a wrong hash and one with a wrong index: both must be dropped
        k0 = self.keys[0]
        with open(out, "a", encoding="utf-8", newline="\n") as f:
            f.write(f"{k0:016X}\twrong_name\tdata/ttdb/props/t.ttpf\t0\tprops\n")
            f.write(f"{self.keys[1]:016X}\t{dict((hr.at_hash64(n), n) for n in self.names)[self.keys[1]]}"
                    "\tdata/ttdb/props/t.ttpf\t2\tprops\n")
        out2 = os.path.join(self.td.name, "names2.tsv")
        buf = io.StringIO()
        with redirect_stdout(buf):
            tt.cmd_names(self.game, [root], [out], [], out2)
        log = buf.getvalue()
        self.assertIn("rows 6; passed 4; failed 2 (wrong hash 1, key not at file/index 1)", log)
        self.assertEqual(list(tt.read_name_rows(out2)), [(k, rel, i, nm) for k, nm, rel, i, _f in rows])


class TestHelp(unittest.TestCase):
    def test_names_help(self):
        r = subprocess.run([sys.executable, "-B", str(TOOLS / "ttpf_inspect.py"), "names", "--help"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--candidates", r.stdout)


if __name__ == "__main__":
    unittest.main()
