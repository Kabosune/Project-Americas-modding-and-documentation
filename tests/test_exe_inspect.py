#!/usr/bin/env python3
"""
Offline tests for tools/exe_inspect.py (T023): VFS-path vs URI split, MSVC TypeDescriptor
outer-scope parsing, and the streaming-store name selection. No game files needed; all
names below are synthetic.

Run: python -B -m unittest tests.test_exe_inspect
"""

from __future__ import annotations

import sys
import unittest
from array import array
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import exe_inspect  # noqa: E402


class TestVfsSplit(unittest.TestCase):
    def test_vfs_paths(self) -> None:
        for s in ("common:/data/x.meta", "platform:/levels/%s/a.zmt", "americas://Foo/startContent",
                  "%s_common:/", "%s_platform:/", "commoncrc:/data/y", "extra:/"):
            with self.subTest(s=s):
                self.assertEqual(exe_inspect.classify_vfs_candidate(s), "vfs")

    def test_non_vfs_uri(self) -> None:
        self.assertEqual(exe_inspect.classify_vfs_candidate("ms-windows-store://somepage"), "uri")
        self.assertEqual(exe_inspect.classify_vfs_candidate("foo-common:/x"), "uri")

    def test_no_match(self) -> None:
        self.assertIsNone(exe_inspect.classify_vfs_candidate("http://example.invalid/"))
        self.assertIsNone(exe_inspect.classify_vfs_candidate("plain string"))


class TestRttiOuterNamespace(unittest.TestCase):
    def check(self, name: str, want: str) -> None:
        with self.subTest(name=name):
            self.assertEqual(exe_inspect.rtti_outer_namespace(name), want)

    def test_simple(self) -> None:
        self.check(".?AVfoo@@", "<global>")
        self.check(".?AUbar@inner@outer@@", "outer")
        self.check(".?AW4color@ns@@", "ns")

    def test_templates(self) -> None:
        # Global template with a primitive argument: not namespace "H".
        self.check(".?AV?$Box@H@@", "<global>")
        # Global template whose argument is in a namespace.
        self.check(".?AV?$Box@Vthing@lib@@@@", "<global>")
        # Namespaced template; arguments use back-references and an integer constant.
        self.check(".?AV?$Pair@Va@lib@@V12@$00@std@@", "std")
        self.check(".?AV?$Ref@$$QEAVa@lib@@PEBD@std@@", "std")

    def test_local_class(self) -> None:
        # Class local to lib::Svc::Run(int) -> counted under 'lib'.
        self.check(".?AVLocal@?1??Run@Svc@lib@@QEAAXH@Z@", "lib")
        # Template in std whose argument is that local class.
        self.check(".?AV?$Holder@VLocal@?1??Run@Svc@lib@@QEAAXH@Z@@std@@", "std")

    def test_bad_name(self) -> None:
        with self.assertRaises(ValueError):
            exe_inspect.rtti_outer_namespace(".?AV?$Broken@")
        with self.assertRaises(ValueError):
            exe_inspect.rtti_outer_namespace("notatype")


class _FakeImg:
    """Duck-typed exe_addrmap.AddrImage for store_name_rvas."""

    def __init__(self) -> None:
        self._strs = [
            (0x1000, "ascii", "BvhThingStore"),
            (0x1020, "ascii", "RemoveFromStore"),
            (0x1040, "ascii", "OtherStore"),
            (0x1060, "ascii", "not a Store"),
            (0x1080, "utf16le", "WideStore"),
        ]
        self._cstr = {0x1003: "ThingStore", 0x1024: "veFromStore", 0x1061: "ot a Store"}

    def strings(self):
        return self._strs

    def riprel_index(self):
        return array("I", [1, 2, 3, 4]), array("I", [0x1000, 0x1003, 0x1024, 0x1061])

    def cstr_at(self, rva: int, min_len: int = 2):
        s = self._cstr.get(rva)
        return s if s and len(s) >= min_len else None


class TestStoreNames(unittest.TestCase):
    def test_run_starts_and_tail_merged(self) -> None:
        got = exe_inspect.store_name_rvas(_FakeImg())
        self.assertEqual(got, {
            0x1000: ("BvhThingStore", False),
            0x1040: ("OtherStore", False),
            0x1003: ("ThingStore", True),
            0x1024: ("veFromStore", True),
        })
        self.assertNotIn("RemoveFromStore", {n for n, _ in got.values()})


class TestPublicApi(unittest.TestCase):
    def test_api_present(self) -> None:
        for n in ("Pe64Image", "PeSection", "harvest_exe_identifiers", "store_name_rvas",
                  "rtti_outer_namespace", "classify_vfs_candidate"):
            with self.subTest(name=n):
                self.assertTrue(hasattr(exe_inspect, n))
        for n in ("scan_rtti", "rtti_names", "analyze_subsystems", "streaming_store_names",
                  "extract_rdata_strings", "parse_imports"):
            with self.subTest(method=n):
                self.assertTrue(hasattr(exe_inspect.Pe64Image, n))


if __name__ == "__main__":
    unittest.main()
