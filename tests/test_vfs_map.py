#!/usr/bin/env python3
"""
Offline tests for tools/vfs_map.py (T019, T025): BOM-aware zlib XML scan, the
43-name streaming *Store table, and the `mounts` VFS / non-VFS URI output.
No game files needed.

Run: python -B -m unittest tests.test_vfs_map
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import exe_addrmap  # noqa: E402
import exe_inspect  # noqa: E402
import vfs_map  # noqa: E402

XML_PLAIN = (b'<?xml version="1.0"?>\n<CDataFileMgr__ContentChangeSetDef><Item>'
             b"<filename>platform:/a.rpf</filename><fileType>RPF_FILE</fileType></Item>"
             b"</CDataFileMgr__ContentChangeSetDef>")
XML_BOM = (b'\xef\xbb\xbf<?xml version="1.0"?>\n<CDataFileMgr__ContentChangeSetDef><Item>'
           b"<filename> $(common)/b.ytyp </filename><fileType> PERMANENT_ITYP_FILE </fileType></Item>"
           b"</CDataFileMgr__ContentChangeSetDef>")


def zlib_best(data: bytes) -> bytes:
    out = zlib.compress(data, 9)
    assert out[:2] == b"\x78\xda"
    return out


class TestXmlScan(unittest.TestCase):
    def test_bom_and_plain_xml_both_found(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            blob = b"\x00" * 100 + zlib_best(XML_PLAIN) + b"\x00" * 37 + zlib_best(XML_BOM) + b"\x00" * 50
            Path(d, "x.rpf").write_bytes(blob)
            meta = vfs_map.collect_xml_metadata(d, ["x.rpf"])
        self.assertEqual(meta.per_archive, [("x.rpf", 2, 1, 2)])
        self.assertEqual(meta.root_tags["CDataFileMgr__ContentChangeSetDef"], 2)
        self.assertEqual(dict(meta.filetypes), {"RPF_FILE": 1, "PERMANENT_ITYP_FILE": 1})
        self.assertEqual(sorted(f for _, f in meta.filenames), ["$(common)/b.ytyp", "platform:/a.rpf"])

    def test_mount_prefix(self) -> None:
        self.assertEqual(vfs_map.mount_prefix("COMMON:/data/x"), "common:/")
        self.assertEqual(vfs_map.mount_prefix("$(target)/y"), "$(target)/")
        self.assertEqual(vfs_map.mount_prefix("z.xml"), "(none)")


class TestStoreTable(unittest.TestCase):
    def test_43_names_36_plus_7(self) -> None:
        rows = vfs_map.static_store_rows()
        self.assertEqual(len(rows), 43)
        self.assertEqual(sum(1 for r in rows if r.tail_of), 7)
        self.assertNotIn("RemoveFromStore", vfs_map.STORE_ARCH_MAP)

    def test_tail_merged_names_are_suffixes(self) -> None:
        for name, (host, off) in vfs_map.TAIL_MERGED.items():
            self.assertIn(host, vfs_map.STORE_ARCH_MAP)
            self.assertEqual(host[off:], name)

    def test_exe_addrmap_names_covered(self) -> None:
        self.assertLessEqual(set(exe_addrmap.STORE_EXT_HYPOTHESES), set(vfs_map.STORE_ARCH_MAP))

    def test_groups_and_extensions(self) -> None:
        groups = {g for g, _, _ in vfs_map.STORE_ARCH_MAP.values()}
        self.assertEqual(groups, {g for g, _ in vfs_map.STORE_GROUPS})
        self.assertEqual(vfs_map.STORE_ARCH_MAP["NetworkDefStore"][0], "CORE")
        self.assertEqual(vfs_map.store_extension("AnimSceneStore"), "#as (zas)")
        self.assertEqual(vfs_map.store_extension("AnimSceneDictionaryStore"), "#ascd (zascd)")


# Synthetic exe strings: 3 VFS paths (one `.z*`) plus 1 store URI that the mount regex also matches.
FAKE_EXE_STRINGS = [
    "common:/data",
    "platform:/levels/%s/navmeshes/x_swaps.zmt",
    "americas://Story000/startContent",
    "ms-windows-store://offerwallet",
]


class _FakePe64Image:
    """Stands in for exe_inspect.Pe64Image; splits FAKE_EXE_STRINGS with the real classifier."""

    def __init__(self, path: str) -> None:
        self.path = path

    def analyze_subsystems(self) -> dict:
        kinds = [(s, exe_inspect.classify_vfs_candidate(s)) for s in FAKE_EXE_STRINGS]
        return {
            "vfs_paths": [s for s, k in kinds if k == "vfs"],
            "non_vfs_uris": [s for s, k in kinds if k == "uri"],
        }


class TestMounts(unittest.TestCase):
    def run_mounts(self, with_exe: bool) -> str:
        with tempfile.TemporaryDirectory() as d:
            Path(d, "x.rpf").write_bytes(b"\x00" * 16 + zlib_best(XML_PLAIN) + b"\x00" * 16)
            if with_exe:
                Path(d, "game_scarlett_master.exe").write_bytes(b"MZ")
            args = argparse.Namespace(game_dir=d, rpf=["x.rpf"], legacy_no_bom=False)
            real = exe_inspect.Pe64Image
            exe_inspect.Pe64Image = _FakePe64Image
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(vfs_map.cmd_mounts(args), 0)
            finally:
                exe_inspect.Pe64Image = real
        return buf.getvalue()

    def test_classifier_split(self) -> None:
        self.assertEqual(exe_inspect.classify_vfs_candidate("ms-windows-store://offerwallet"), "uri")
        self.assertEqual(exe_inspect.classify_vfs_candidate("common:/data"), "vfs")

    def test_mounts_prints_vfs_and_non_vfs_uris(self) -> None:
        lines = self.run_mounts(with_exe=True).splitlines()
        self.assertEqual(lines[0], "EXE VFS paths (`game_scarlett_master.exe`): 3")
        self.assertEqual(lines[1], "  Mount prefixes : {'common:/': 1, 'platform:/': 1, 'americas:/': 1}")
        self.assertEqual(lines[2], "EXE non-VFS URIs matched by the mount pattern: 1")
        self.assertEqual(lines[3], "  - ms-windows-store://offerwallet")
        self.assertTrue(lines[4].startswith("Unencrypted zlib XMLs counted: 1 across 1 archives"))
        self.assertNotIn("ms-windows-store:/", lines[1])
        self.assertIn("Cross-referenced EXE paths appearing in XMLs: 0", lines)
        self.assertIn("Scarlett `.z*` platform extension references (1):", lines)
        self.assertIn("  - platform:/levels/%s/navmeshes/x_swaps.zmt", lines)

    def test_mounts_without_exe(self) -> None:
        lines = self.run_mounts(with_exe=False).splitlines()
        self.assertTrue(lines[0].startswith("(exe not found: "))
        self.assertEqual(lines[1], "EXE VFS paths (`game_scarlett_master.exe`): 0")
        self.assertEqual(lines[3], "EXE non-VFS URIs matched by the mount pattern: 0")
        self.assertTrue(lines[4].startswith("Unencrypted zlib XMLs counted: 1 across 1 archives"))


if __name__ == "__main__":
    unittest.main()
