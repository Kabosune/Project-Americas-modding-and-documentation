#!/usr/bin/env python3
"""
Tests for the path-argument adoption, batch 3 (T002c): --game-dir and optional archive
positionals in anim_inspect, dialogue_ptfx_inspect, motion_facial_inspect, packs_inspect
and world_inspect. None of these tools writes files, so none of them has --out.

- Parse-only checks: every documented command line (README.md + docs/*.md; PowerShell
  backtick continuations joined, trailing `# comment` dropped, cut at a `|` pipe token)
  for these tools must still be accepted by the tool's argparse setup. main() runs only
  up to parse_args(); nothing is read or written.
- resolve_paths(): omitted archives resolve to <game-dir>\\<default for the subcommand>,
  explicit paths are kept, relative names that exist only under the game dir resolve
  there, and the bare cross-link flags (--audio-config, --prd0-rpf, --script-rpf,
  --cross-link-awc, --ttdb) pick their documented defaults. No game files are needed.

Run: python -B -m unittest tests.test_path_args_c
"""

from __future__ import annotations

import ast
import importlib
import os
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import gta6_paths  # noqa: E402
from tests.test_path_args import parse_only  # noqa: E402  (batch-1 harness)
from tests.test_path_args_b import _doc_lines  # noqa: E402  (batch-2 backtick joining)

ADOPTED_C = (
    "anim_inspect",
    "dialogue_ptfx_inspect",
    "motion_facial_inspect",
    "packs_inspect",
    "world_inspect",
)

GD = str(REPO_ROOT / "__nonexistent_gta6_dir__")  # never exists -> resolve_archive just joins

# (tool, subcommand) -> default archive relative to the game dir.
DEFAULTS = {
    ("anim_inspect", "skeleton"): "packs.rpf",
    ("anim_inspect", "clip"): "anim.rpf",
    ("anim_inspect", "awc-facial"): "audio.rpf",
    ("dialogue_ptfx_inspect", "dialogue-link"): "audio.rpf",
    ("dialogue_ptfx_inspect", "ptfx-inspect"): "data.rpf",
    ("dialogue_ptfx_inspect", "ptfx-scan"): "data.rpf",
    ("motion_facial_inspect", "motion-matcher"): "anim.rpf",
    ("motion_facial_inspect", "pose-matcher"): "anim.rpf",
    ("motion_facial_inspect", "rig"): "anim.rpf",
    ("motion_facial_inspect", "frame-filter"): "anim.rpf",
    ("motion_facial_inspect", "joint-limits"): "anim.rpf",
    ("motion_facial_inspect", "facial-compute"): "packs.rpf",
    ("packs_inspect", "survey"): os.path.join("pack", "core_restofworld", "core_restofworld.rpf"),
    ("packs_inspect", "text"): "data.rpf",
    ("packs_inspect", "grid-atlas"): "common.rpf",
    ("packs_inspect", "ptfx"): "data.rpf",
    ("world_inspect", "bvh4"): os.path.join("pack", "core_bvh4", "core_bvh4.rpf"),
    ("world_inspect", "anim"): "anim.rpf",
    ("world_inspect", "nav"): "navmeshes.rpf",
    ("world_inspect", "levels"): "levels.rpf",
}


def documented_command_lines() -> list[tuple[str, str, list[str]]]:
    """(source, tool, argv) for each `python [-B] tools/<tool>.py ...` line in README/docs.

    Same rules as tests/test_path_args_b.py: backtick continuations joined, trailing
    `# comment` dropped, argv cut at a `|` pipe token, surrounding double quotes removed.
    """
    files = [REPO_ROOT / "README.md", *sorted((REPO_ROOT / "docs").glob("*.md"))]
    pat = re.compile(r"python(?:\s+-B)?\s+tools/(" + "|".join(ADOPTED_C) + r")\.py(\s+[^`\r\n]*)?")
    out = []
    for fp in files:
        for lineno, line in _doc_lines(fp):
            for m in pat.finditer(line):
                rest = re.sub(r"(^|\s)#.*$", "", m.group(2) or "").strip()
                argv = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] == '"' else a
                        for a in shlex.split(rest, posix=False)]
                if "|" in argv:
                    argv = argv[:argv.index("|")]
                out.append((f"{fp.name}:{lineno}", m.group(1), argv))
    return out


def resolved(tool: str, argv: list[str], game_dir: str = GD):
    """Parse argv (with --game-dir) and run the tool's resolve_paths()."""
    ns = parse_only(tool, ["--game-dir", game_dir, *argv])
    importlib.import_module(tool).resolve_paths(ns)
    return ns


def j(*parts: str) -> str:
    return os.path.join(*parts)


class TestDocumentedLines(unittest.TestCase):
    def test_documented_command_lines_still_parse(self) -> None:
        lines = documented_command_lines()
        self.assertEqual({t for _, t, _ in lines}, set(ADOPTED_C))
        for src, tool, argv in lines:
            with self.subTest(src=src, tool=tool):
                ns = parse_only(tool, argv)
                # Documented explicit archives / cross-link paths are kept verbatim at parse time.
                for a in ("rpf", "audio_config", "prd0_rpf", "script_rpf", "cross_link_awc", "ttdb"):
                    if getattr(ns, a, None):
                        self.assertIn(getattr(ns, a), argv)

    def test_documented_lines_resolve_unchanged(self) -> None:
        # Every documented line names its archive explicitly -> resolve_paths() keeps it.
        for src, tool, argv in documented_command_lines():
            with self.subTest(src=src, tool=tool):
                ns = resolved(tool, argv)
                self.assertIn(ns.rpf, argv)


class TestGameDirAndDefaults(unittest.TestCase):
    def test_game_dir_before_and_after_subcommand(self) -> None:
        for (tool, cmd) in DEFAULTS:
            with self.subTest(tool=tool, cmd=cmd):
                self.assertEqual(parse_only(tool, ["--game-dir", r"Q:\G", cmd]).game_dir, r"Q:\G")
                self.assertEqual(parse_only(tool, [cmd, "--game-dir", r"Q:\H"]).game_dir, r"Q:\H")
                self.assertEqual(parse_only(tool, [cmd]).game_dir, gta6_paths.default_game_dir())

    def test_omitted_archive_resolves_under_game_dir(self) -> None:
        for (tool, cmd), rel in DEFAULTS.items():
            with self.subTest(tool=tool, cmd=cmd):
                self.assertIsNone(parse_only(tool, [cmd]).rpf)
                self.assertEqual(resolved(tool, [cmd]).rpf, j(GD, rel))

    def test_default_table_matches_tools(self) -> None:
        for tool in ADOPTED_C:
            want = {c: r for (t, c), r in DEFAULTS.items() if t == tool}
            self.assertEqual(importlib.import_module(tool).DEFAULT_ARCHIVES, want)

    def test_explicit_archive_kept(self) -> None:
        for (tool, cmd) in DEFAULTS:
            with self.subTest(tool=tool, cmd=cmd):
                self.assertEqual(resolved(tool, [cmd, r"C:\x\some.rpf"]).rpf, r"C:\x\some.rpf")

    def test_relative_name_resolves_via_game_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            Path(td, "story000.rpf").write_bytes(b"")
            ns = resolved("dialogue_ptfx_inspect", ["dialogue-link", "story000.rpf"], game_dir=td)
            self.assertEqual(ns.rpf, j(td, "story000.rpf"))
            ns = resolved("world_inspect", ["anim", "missing_here.rpf"], game_dir=td)
            self.assertEqual(ns.rpf, "missing_here.rpf")  # not under game dir -> unchanged


class TestCrossLinkFlags(unittest.TestCase):
    def test_dialogue_link_cross_link_flags(self) -> None:
        dl = ["dialogue-link", "--offset", "0x5A629E000"]
        ns = resolved("dialogue_ptfx_inspect", dl)
        self.assertEqual((ns.audio_config, ns.prd0_rpf, ns.script_rpf), ("", "", ""))  # omitted -> off
        ns = resolved("dialogue_ptfx_inspect", [*dl, "--audio-config", "--prd0-rpf", "--script-rpf"])
        self.assertEqual((ns.audio_config, ns.prd0_rpf, ns.script_rpf),
                         (j(GD, "audio.rpf"), j(GD, "data.rpf"), j(GD, "script.rpf")))
        ns = resolved("dialogue_ptfx_inspect", [*dl, "--prd0-rpf", r"C:\x\story000.rpf", "--script-rpf"])
        self.assertEqual((ns.prd0_rpf, ns.script_rpf), (r"C:\x\story000.rpf", j(GD, "script.rpf")))
        # A bare flag before the positional must not swallow it when followed by an option.
        ns = resolved("dialogue_ptfx_inspect", ["dialogue-link", "--audio-config", "--offset", "1"])
        self.assertEqual((ns.audio_config, ns.rpf), (j(GD, "audio.rpf"), j(GD, "audio.rpf")))

    def test_facial_compute_cross_link_awc(self) -> None:
        self.assertIsNone(resolved("motion_facial_inspect", ["facial-compute"]).cross_link_awc)
        ns = resolved("motion_facial_inspect", ["facial-compute", "--cross-link-awc"])
        self.assertEqual(ns.cross_link_awc, j(GD, "audio.rpf"))
        ns = resolved("motion_facial_inspect", ["facial-compute", "--cross-link-awc", r"C:\x\audio.rpf"])
        self.assertEqual(ns.cross_link_awc, r"C:\x\audio.rpf")

    def test_survey_ttdb(self) -> None:
        self.assertEqual(resolved("packs_inspect", ["survey"]).ttdb, "")
        ns = resolved("packs_inspect", ["survey", "--ttdb"])
        self.assertEqual(ns.ttdb, j(GD, "pack", "core_restofworld", "data", "ttdb"))
        ns = resolved("packs_inspect", ["survey", r"C:\x\pack\p1\p1.rpf", "--ttdb"])
        self.assertEqual(ns.ttdb, j(r"C:\x\pack\p1", "data", "ttdb"))
        ns = resolved("packs_inspect", ["survey", "--ttdb", r"C:\x\ttdb"])
        self.assertEqual(ns.ttdb, r"C:\x\ttdb")
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(j(td, "pack", "p2", "data", "ttdb"))
            ns = resolved("packs_inspect", ["survey", "--ttdb", j("pack", "p2", "data", "ttdb")], game_dir=td)
            self.assertEqual(ns.ttdb, j(td, "pack", "p2", "data", "ttdb"))


class TestNoWritesNoHardcodedPaths(unittest.TestCase):
    """These tools only print, so they take no --out; keep it that way unless one is added."""

    def _source_without_docstring(self, tool: str) -> str:
        src = (TOOLS_DIR / f"{tool}.py").read_text(encoding="utf-8")
        body = ast.parse(src).body
        lines = src.splitlines()
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
            del lines[body[0].lineno - 1:body[0].end_lineno]  # drop the module docstring
        return "\n".join(lines)

    def test_no_write_mode_opens(self) -> None:
        pat = re.compile(r"open\([^)]*[\"'][wax]b?\+?[\"']")
        for tool in ADOPTED_C:
            with self.subTest(tool=tool):
                self.assertIsNone(pat.search(self._source_without_docstring(tool)))

    def test_no_out_option(self) -> None:
        for (tool, cmd) in DEFAULTS:
            with self.subTest(tool=tool, cmd=cmd):
                with self.assertRaises(AssertionError):
                    parse_only(tool, [cmd, "--out", r"C:\x"])

    def test_no_hardcoded_paths(self) -> None:
        pat = re.compile(r"temp%|\$env:temp|gettempdir|tempfile|[a-z]:\\\\", re.IGNORECASE)
        for tool in ADOPTED_C:
            with self.subTest(tool=tool):
                self.assertIsNone(pat.search(self._source_without_docstring(tool)))


class TestImporters(unittest.TestCase):
    def test_public_api_still_importable(self) -> None:
        import anim_inspect
        import camera_inspect  # noqa: F401  (imports anim_inspect)
        import dialogue_ptfx_inspect  # noqa: F401  (imports packs_inspect)
        import packs_inspect
        for mod, names in (
            (anim_inspect, ("iter_windows", "read_rsc_virtual", "parse_clip_dictionary_full")),
            (packs_inspect, ("find_nested_rpf9s", "reassemble_paged_zlib", "parse_prd0_text_table",
                             "iter_text_table_entries", "read_rsc_ptr", "read_cstr")),
        ):
            for n in names:
                with self.subTest(mod=mod.__name__, name=n):
                    self.assertTrue(callable(getattr(mod, n, None)))


if __name__ == "__main__":
    unittest.main()
