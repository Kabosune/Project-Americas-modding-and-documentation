#!/usr/bin/env python3
"""
Tests for tools/gta6_paths.py and the tools that adopted it (T002a).

- Unit tests of the helper (no game needed).
- Parse-only checks: every documented command line (README.md + docs/*.md) for
  the adopted tools must still be accepted by that tool's argparse setup. The
  tool's main() is run only up to parse_args(); nothing is read or written.
- Defaults: omitting the archive positional resolves to <game-dir>\\<file>.

Run: python -B -m unittest tests.test_path_args
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import os
import re
import shlex
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import gta6_paths  # noqa: E402

ADOPTED = (
    "awc_inspect",
    "movies_catalog",
    "rpf9_scan",
    "rpf9_shaders",
    "pso_inspect",
    "pso_decode",
    "ttpf_inspect",
    "ytd_scan",
    "script_inspect",
)


class _Parsed(Exception):
    def __init__(self, ns: argparse.Namespace):
        super().__init__("parsed")
        self.ns = ns


def parse_only(tool: str, argv: list[str]) -> argparse.Namespace:
    """Run tools/<tool>.py main() with argv, stopping right after the top-level parse_args()."""
    mod = importlib.import_module(tool)
    orig = argparse.ArgumentParser.parse_args

    def fake(self, args=None, namespace=None):
        raise _Parsed(orig(self, args, namespace))

    err = io.StringIO()
    with mock.patch.object(argparse.ArgumentParser, "parse_args", fake), \
            mock.patch.object(sys, "argv", [f"{tool}.py", *argv]), \
            contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        try:
            mod.main()
        except _Parsed as p:
            return p.ns
        except SystemExit as e:
            raise AssertionError(f"{tool} {argv!r} rejected (exit {e.code}): {err.getvalue().strip()}")
    raise AssertionError(f"{tool} main() returned without parsing arguments")


def documented_command_lines() -> list[tuple[str, str, list[str]]]:
    """(source, tool, argv) for each `python [-B] tools/<adopted>.py ...` line in README/docs."""
    files = [REPO_ROOT / "README.md", *sorted((REPO_ROOT / "docs").glob("*.md"))]
    pat = re.compile(r"python(?:\s+-B)?\s+tools/(" + "|".join(ADOPTED) + r")\.py(\s+[^`\r\n]*)?")
    out = []
    for fp in files:
        for lineno, line in enumerate(fp.read_text(encoding="utf-8").splitlines(), 1):
            for m in pat.finditer(line):
                rest = re.sub(r"(^|\s)#.*$", "", m.group(2) or "").strip()  # drop trailing `# comment`
                argv = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] == '"' else a
                        for a in shlex.split(rest, posix=False)]
                if "|" in argv:  # shell pipeline: only the tool's own arguments count
                    argv = argv[:argv.index("|")]
                out.append((f"{fp.name}:{lineno}", m.group(1), argv))
    return out


class TestGta6Paths(unittest.TestCase):
    def test_default_game_dir_env(self) -> None:
        with mock.patch.dict(os.environ, {"GTA6_DIR": r"X:\Game"}):
            self.assertEqual(gta6_paths.default_game_dir(), r"X:\Game")
        with mock.patch.dict(os.environ, {"GTA6_DIR": ""}):
            self.assertEqual(gta6_paths.default_game_dir(), gta6_paths.FALLBACK_GAME_DIR)

    def test_default_out_dir(self) -> None:
        self.assertEqual(gta6_paths.default_out_dir("t"), os.path.join(gta6_paths.WORK_ROOT, "t"))
        self.assertEqual(gta6_paths.default_out_dir("t", "a", "b"), os.path.join(gta6_paths.WORK_ROOT, "t", "a", "b"))

    def test_resolve_archive(self) -> None:
        gd = str(REPO_ROOT / "__nonexistent_gta6_dir__")
        self.assertEqual(gta6_paths.resolve_archive(None, gd, "audio.rpf"), os.path.join(gd, "audio.rpf"))
        self.assertEqual(gta6_paths.resolve_archive("", gd, "audio.rpf"), os.path.join(gd, "audio.rpf"))
        self.assertEqual(gta6_paths.resolve_archive(r"C:\x\y.rpf", gd, "audio.rpf"), r"C:\x\y.rpf")
        # Relative name that exists under game_dir only -> joined with game_dir.
        self.assertEqual(gta6_paths.resolve_archive("README.md", str(REPO_ROOT), "z"), "README.md")
        self.assertEqual(gta6_paths.resolve_archive("test_help.py", str(REPO_ROOT / "tests"), "z"),
                         str(REPO_ROOT / "tests" / "test_help.py"))

    def test_check_out_path_refuses_game_dir(self) -> None:
        gd = str(REPO_ROOT / "__nonexistent_gta6_dir__")
        with self.assertRaises(SystemExit):
            gta6_paths.check_out_path(os.path.join(gd, "sub", "x.bin"), gd)
        with self.assertRaises(SystemExit):
            gta6_paths.check_out_path(gd.upper(), gd)
        self.assertEqual(gta6_paths.check_out_path(str(REPO_ROOT / "elsewhere"), gd), str(REPO_ROOT / "elsewhere"))

    def test_add_path_args_before_and_after_subcommand(self) -> None:
        ap = argparse.ArgumentParser()
        gta6_paths.add_game_dir_arg(ap)
        sub = ap.add_subparsers(dest="cmd", required=True)
        s = sub.add_parser("x")
        gta6_paths.add_game_dir_arg(s, suppress=True)
        gta6_paths.add_out_arg(s, "tool", "x", optional_value=True)
        self.assertEqual(ap.parse_args(["--game-dir", "A", "x"]).game_dir, "A")
        self.assertEqual(ap.parse_args(["x", "--game-dir", "B"]).game_dir, "B")
        self.assertEqual(ap.parse_args(["x"]).game_dir, gta6_paths.default_game_dir())
        self.assertIsNone(ap.parse_args(["x"]).out)
        self.assertEqual(ap.parse_args(["x", "--out"]).out, gta6_paths.default_out_dir("tool", "x"))


class TestAdoptedToolsCli(unittest.TestCase):
    def test_documented_command_lines_still_parse(self) -> None:
        lines = documented_command_lines()
        self.assertGreater(len(lines), 0)
        for src, tool, argv in lines:
            with self.subTest(src=src, tool=tool):
                parse_only(tool, argv)

    def test_every_adopted_tool_accepts_game_dir(self) -> None:
        cases = {
            "awc_inspect": [],
            "movies_catalog": [],
            "rpf9_scan": ["header"],
            "rpf9_shaders": ["summary"],
            "pso_inspect": [],
            "pso_decode": ["scan"],
            "ttpf_inspect": ["summary"],
            "ytd_scan": ["scan"],
            "script_inspect": ["summary"],
        }
        for tool, argv in cases.items():
            with self.subTest(tool=tool):
                ns = parse_only(tool, ["--game-dir", r"Q:\G", *argv])
                self.assertEqual(ns.game_dir, r"Q:\G")

    def test_omitted_archive_defaults(self) -> None:
        # Archive positional left as None at parse time; tools resolve it via resolve_archive().
        for tool, argv, attr in (
            ("awc_inspect", [], "rpf"),
            ("movies_catalog", [], "rpf"),
            ("rpf9_scan", ["audio"], "rpf"),
            ("pso_inspect", [], "rpf"),
            ("pso_decode", ["scan"], "rpf"),
            ("ttpf_inspect", ["list"], "ttpf"),
            ("ytd_scan", ["extract-dds"], "rpf"),
            ("script_inspect", ["graph"], "rpf"),
        ):
            with self.subTest(tool=tool):
                self.assertIsNone(getattr(parse_only(tool, argv), attr))

    def test_ttpf_path_before_or_after_subcommand(self) -> None:
        self.assertEqual(parse_only("ttpf_inspect", ["a.ttpf", "summary"]).ttpf, "a.ttpf")
        self.assertEqual(parse_only("ttpf_inspect", ["summary", "a.ttpf"]).ttpf, "a.ttpf")
        ns = parse_only("ttpf_inspect", ["--game-dir", "G", "a.ttpf", "list", "--limit", "3"])
        self.assertEqual((ns.ttpf, ns.game_dir, ns.cmd, ns.limit), ("a.ttpf", "G", "list", 3))

    def test_ytd_implicit_scan(self) -> None:
        ns = parse_only("ytd_scan", ["t.rpf", "--limit", "5"])
        self.assertEqual((ns.cmd, ns.rpf, ns.limit), ("scan", "t.rpf", 5))
        ns = parse_only("ytd_scan", ["--game-dir", "G", "--limit", "5"])
        self.assertEqual((ns.cmd, ns.rpf, ns.game_dir), ("scan", None, "G"))

    def test_bare_export_flags(self) -> None:
        ns = parse_only("awc_inspect", ["--export-opus"])
        self.assertIsNone(ns.export_opus)  # bare -> resolved to <out>\opus after parsing
        self.assertEqual(parse_only("awc_inspect", []).export_opus, "")
        ns = parse_only("movies_catalog", ["--json", "--extract", "D:\\x"])
        self.assertEqual((ns.json_out, ns.extract, ns.csv_out), ("", "D:\\x", None))


if __name__ == "__main__":
    unittest.main()
