#!/usr/bin/env python3
"""
Smoke tests verifying every CLI script in tools/ supports `--help`
without requiring the GTA VI game directory to exist.
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"


class TestToolsHelp(unittest.TestCase):
    def test_all_tools_help_without_game_dir(self) -> None:
        scripts = sorted(TOOLS_DIR.glob("*.py"))
        self.assertGreater(len(scripts), 0, "No Python tools found in tools/")

        env = os.environ.copy()
        env["GTA6_DIR"] = str(REPO_ROOT / "__nonexistent_gta6_dir__")
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        for script in scripts:
            with self.subTest(tool=script.name):
                proc = subprocess.run(
                    [sys.executable, "-B", str(script), "--help"],
                    cwd=str(REPO_ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"{script.name} --help failed (rc={proc.returncode}):\n{proc.stderr}",
                )
                combined = (proc.stdout or "") + (proc.stderr or "")
                self.assertIn(
                    "usage:",
                    combined.lower(),
                    f"{script.name} --help did not print usage text",
                )


if __name__ == "__main__":
    unittest.main()
