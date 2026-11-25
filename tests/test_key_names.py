#!/usr/bin/env python3
"""Offline check that packs_inspect and script_inspect share rpf9_scan.KEY_NAMES.

KEY_NAMES maps RPF9 root-header key_id values to identifier labels only (which archives
share a key_id); it holds no key material. Runs without the game directory.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import packs_inspect  # noqa: E402
import rpf9_scan  # noqa: E402
import script_inspect  # noqa: E402


class TestKeyNamesShared(unittest.TestCase):
    def test_packs_inspect_uses_rpf9_scan_dict(self) -> None:
        self.assertIs(packs_inspect.KEY_NAMES, rpf9_scan.KEY_NAMES)

    def test_script_inspect_uses_rpf9_scan_dict(self) -> None:
        self.assertIs(script_inspect.KEY_NAMES, rpf9_scan.KEY_NAMES)

    def test_labels_are_strings_keyed_by_u32(self) -> None:
        self.assertTrue(rpf9_scan.KEY_NAMES)
        for key_id, label in rpf9_scan.KEY_NAMES.items():
            self.assertIsInstance(key_id, int)
            self.assertTrue(0 <= key_id <= 0xFFFFFFFF)
            self.assertIsInstance(label, str)


if __name__ == "__main__":
    unittest.main()
