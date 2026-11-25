#!/usr/bin/env python3
"""
Offline tests for T027: `exe_addrmap.store_map` takes its names from
`exe_inspect.store_name_rvas` (no inline copy), and `vfs_map.exe_store_rows` derives its
rows from `exe_addrmap.store_map` without a pre-generated `stores.csv`. All addresses and
names below are synthetic except the store names used as STORE_EXT_HYPOTHESES keys.

Run: python -B -m unittest tests.test_store_map
"""

from __future__ import annotations

import inspect
import sys
import tempfile
import unittest
from array import array
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import exe_addrmap  # noqa: E402
import exe_inspect  # noqa: E402
import vfs_map  # noqa: E402

REG = exe_addrmap.EXT_REGISTRIES[0]


class _FakeImg:
    """Duck-typed exe_addrmap.AddrImage with just what store_map / registry_slots use."""

    # .rdata strings: run start "BvhDrawableStore" (DrawableStore tail-merged at +3),
    # "RemoveFromStore" (excluded), extension strings "zbdr" / "zdr".
    STRS = [
        (0x1000, "ascii", "BvhDrawableStore"),
        (0x1020, "ascii", "RemoveFromStore"),
        (0x2000, "ascii", "zbdr"),
        (0x2010, "ascii", "zdr"),
    ]
    CSTR = {0x1003: "DrawableStore", 0x2000: "zbdr", 0x2010: "zdr"}
    # Functions: F1 references BvhDrawableStore, F2 references DrawableStore and "zdr", F3 calls F1.
    FUNCS = [(0x10000, 0x10040), (0x10100, 0x10140), (0x10200, 0x10240)]

    def strings(self):
        return self.STRS

    def riprel_index(self):
        return array("I", [0x10010, 0x10110, 0x10120]), array("I", [0x1000, 0x1003, 0x2010])

    def call_index(self, with_leaves: bool = False):
        return array("I", [0x10210]), array("I", [0x10000])

    def containing_function(self, rva):
        for a, e in self.FUNCS:
            if a <= rva < e:
                return (a, e)
        return None

    def reloc_index(self):
        return array("I", [REG, REG + 8]), array("I", [0x2000, 0x2010])

    def pointer_run_start(self, slot_rva, split=0):
        return REG

    def cstr_at(self, rva, min_len=2):
        s = self.CSTR.get(rva)
        return s if s and len(s) >= min_len else None


class TestStoreMap(unittest.TestCase):
    def test_uses_exe_inspect_names(self) -> None:
        self.assertIs(exe_addrmap.store_name_rvas, exe_inspect.store_name_rvas)
        src = inspect.getsource(exe_addrmap.store_map) + inspect.getsource(exe_addrmap.cmd_stores)
        self.assertNotIn("RemoveFromStore", src)  # no inline copy of the name selection

    def test_rows(self) -> None:
        rows, reg = exe_addrmap.store_map(_FakeImg())
        self.assertEqual([(r[0], r[1]) for r in rows], [("BvhDrawableStore", 0x1000), ("DrawableStore", 0x1003)])
        by = {r[0]: r for r in rows}
        self.assertEqual(by["BvhDrawableStore"][2], (0x10000, 0x10040))
        self.assertEqual(by["BvhDrawableStore"][3], [0x10200])
        self.assertEqual(by["BvhDrawableStore"][4:7], ("zbdr", [(REG, REG, 0)], "name"))
        self.assertEqual(by["DrawableStore"][4:7], ("zdr", [(REG, REG + 8, 1)], "addr"))
        self.assertEqual(set(reg), {"zbdr", "zdr"})
        self.assertEqual(exe_addrmap.store_summary_lines(rows), [
            "Stores: 2  with name function: 2  with direct caller: 1",
            "Extension links: 2 (addr 1, name/Hypothesis 1); extension present in a registry: 2",
        ])


class TestVfsMapRows(unittest.TestCase):
    def test_no_exe_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(vfs_map.exe_store_rows(d))

    def test_tail_from_store_map(self) -> None:
        orig_map, orig_img = exe_addrmap.store_map, exe_addrmap.AddrImage
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / exe_addrmap.EXE_NAME).write_bytes(b"")
            exe_addrmap.AddrImage = lambda path: _FakeImg()  # type: ignore[assignment]
            try:
                got = vfs_map.exe_store_rows(d)
            finally:
                exe_addrmap.store_map, exe_addrmap.AddrImage = orig_map, orig_img
            self.assertFalse(any(Path(d).rglob("*.csv")))
        self.assertIsNotNone(got)
        rows, summary = got
        self.assertEqual(rows, [
            vfs_map.StoreRow("BvhDrawableStore", 0x1000, None, "name"),
            vfs_map.StoreRow("DrawableStore", 0x1003, ("BvhDrawableStore", 3), "addr"),
        ])
        self.assertEqual(summary[0], "Stores: 2  with name function: 2  with direct caller: 1")


if __name__ == "__main__":
    unittest.main()
