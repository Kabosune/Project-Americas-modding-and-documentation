#!/usr/bin/env python3
"""
Tests for the path-argument adoption, batch 2 (T002b): --game-dir / --out / optional
archive positionals in anim_export, gltf_export, heightmesh_export, navmesh_export,
rig_anim_export, mesh_export, exe_inspect and yft_inspect.

- Parse-only checks: every documented command line (README.md + docs/*.md, PowerShell
  backtick continuations joined) for these tools must still be accepted by the tool's
  argparse setup. main() runs only up to parse_args(); nothing is read or written.
- resolve_paths(): omitted archives resolve to <game-dir>\\<default>, explicit paths are
  kept, default --out names derive from input + offset, and any output inside the game
  dir is refused. No game files are needed; no files are written outside a temp dir.

Run: python -B -m unittest tests.test_path_args_b
"""

from __future__ import annotations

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
from tests.test_path_args import parse_only  # noqa: E402  (reuse batch-1 harness)

ADOPTED_B = (
    "anim_export",
    "gltf_export",
    "heightmesh_export",
    "navmesh_export",
    "rig_anim_export",
    "mesh_export",
    "exe_inspect",
    "yft_inspect",
)

GD = str(REPO_ROOT / "__nonexistent_gta6_dir__")  # never exists -> resolve_archive just joins
WORK = gta6_paths.WORK_ROOT


def _doc_lines(fp: Path) -> list[tuple[int, str]]:
    """(first line number, logical line) with PowerShell ` continuations joined."""
    out, buf, start = [], "", 0
    for lineno, line in enumerate(fp.read_text(encoding="utf-8").splitlines(), 1):
        if not buf:
            start = lineno
        stripped = line.rstrip()
        if stripped.endswith(" `") and "python" in (buf + stripped):
            buf += stripped[:-1] + " "
            continue
        out.append((start, buf + line))
        buf = ""
    if buf:
        out.append((start, buf))
    return out


def documented_command_lines() -> list[tuple[str, str, list[str]]]:
    """(source, tool, argv) for each `python [-B] tools/<tool>.py ...` line in README/docs."""
    files = [REPO_ROOT / "README.md", *sorted((REPO_ROOT / "docs").glob("*.md"))]
    pat = re.compile(r"python(?:\s+-B)?\s+tools/(" + "|".join(ADOPTED_B) + r")\.py(\s+[^`\r\n]*)?")
    out = []
    for fp in files:
        for lineno, line in _doc_lines(fp):
            for m in pat.finditer(line):
                rest = re.sub(r"(^|\s)#.*$", "", m.group(2) or "").strip()  # drop trailing `# comment`
                argv = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] == '"' else a
                        for a in shlex.split(rest, posix=False)]
                if "|" in argv:  # shell pipeline: only the tool's own arguments count
                    argv = argv[:argv.index("|")]
                out.append((f"{fp.name}:{lineno}", m.group(1), argv))
    return out


def resolved(tool: str, argv: list[str]):
    """Parse argv (with --game-dir GD) and run the tool's resolve_paths()."""
    import importlib
    ns = parse_only(tool, ["--game-dir", GD, *argv])
    importlib.import_module(tool).resolve_paths(ns)
    return ns


def j(*parts: str) -> str:
    return os.path.join(*parts)


class TestDocumentedLines(unittest.TestCase):
    def test_documented_command_lines_still_parse(self) -> None:
        lines = documented_command_lines()
        self.assertEqual({t for _, t, _ in lines}, set(ADOPTED_B))
        for src, tool, argv in lines:
            with self.subTest(src=src, tool=tool):
                ns = parse_only(tool, argv)
                # Documented explicit archives / outputs are kept verbatim at parse time.
                for a in ("rpf", "exe"):
                    if hasattr(ns, a) and getattr(ns, a) is not None:
                        self.assertIn(getattr(ns, a), argv)
                if getattr(ns, "out", None):
                    self.assertIn(ns.out, argv)

    def test_backtick_continuations_joined(self) -> None:
        combine = [a for s, t, a in documented_command_lines()
                   if t == "rig_anim_export" and a[:1] == ["combine"]]
        self.assertGreaterEqual(len(combine), 2)
        for argv in combine:
            self.assertIn("--mesh-offset", argv)
            self.assertIn("-o", argv)


class TestGameDirAndDefaults(unittest.TestCase):
    CASES = {
        # tool: (argv after the subcommand-less prefix, attr, expected default rel)
        "anim_export": (["verify"], "rpf", "anim.rpf"),
        "gltf_export": (["inspect", "--offset", "0x1000"], "rpf", "levels.rpf"),
        "heightmesh_export": (["stats"], "rpf", "navmeshes.rpf"),
        "navmesh_export": (["grid-stats"], "rpf", "navmeshes.rpf"),
        "rig_anim_export": (["inspect-tags", "--offset", "0x1000"], "rpf", "anim.rpf"),
        "mesh_export": (["scan"], "rpf", "levels.rpf"),
        "exe_inspect": (["summary"], "exe", "game_scarlett_master.exe"),
        "yft_inspect": (["scan"], "rpf", "levels.rpf"),
    }

    def test_game_dir_before_and_after_subcommand(self) -> None:
        for tool, (argv, _, _) in self.CASES.items():
            with self.subTest(tool=tool):
                self.assertEqual(parse_only(tool, ["--game-dir", r"Q:\G", *argv]).game_dir, r"Q:\G")
                self.assertEqual(parse_only(tool, [*argv, "--game-dir", r"Q:\H"]).game_dir, r"Q:\H")
                self.assertEqual(parse_only(tool, argv).game_dir, gta6_paths.default_game_dir())

    def test_omitted_archive_resolves_under_game_dir(self) -> None:
        for tool, (argv, attr, rel) in self.CASES.items():
            with self.subTest(tool=tool):
                self.assertIsNone(getattr(parse_only(tool, argv), attr))
                self.assertEqual(getattr(resolved(tool, argv), attr), j(GD, rel))

    def test_explicit_archive_kept(self) -> None:
        for tool, (argv, attr, _) in self.CASES.items():
            with self.subTest(tool=tool):
                ns = resolved(tool, [argv[0], r"C:\x\some.bin", *argv[1:]])
                self.assertEqual(getattr(ns, attr), r"C:\x\some.bin")

    def test_mode_dependent_and_special_defaults(self) -> None:
        self.assertEqual(resolved("anim_export", ["verify", "--mode", "audio"]).rpf, j(GD, "audio.rpf"))
        self.assertEqual(resolved("rig_anim_export", ["inspect-tags", "--mode", "audio", "--offset", "1"]).rpf,
                         j(GD, "audio.rpf"))
        self.assertEqual(resolved("mesh_export", ["bvh4", "--offset", "0x11000"]).rpf,
                         j(GD, "pack", "core_bvh4", "core_bvh4.rpf"))
        ns = resolved("rig_anim_export", ["find-matches", "--skeleton-offset", "0x45404000"])
        self.assertEqual((ns.rpf, ns.skeleton_rpf), (j(GD, "anim.rpf"), j(GD, "packs.rpf")))


class TestDefaultOutputs(unittest.TestCase):
    def test_single_file_export_defaults(self) -> None:
        a = r"C:\x\anim.rpf"
        cases = [
            ("anim_export", ["export", a, "--offset", "0x0276B1000", "--anim-index", "2"],
             j(WORK, "anim_export", "anim_276B1000_a2.glb")),
            ("anim_export", ["export", r"C:\x\audio.rpf", "--offset", "0x5A629E000", "--format", "json"],
             j(WORK, "anim_export", "audio_5A629E000_s0.json")),
            ("gltf_export", ["export", r"C:\x\packs.rpf", "--offset", "0x0047827000"],
             j(WORK, "gltf_export", "packs_47827000.glb")),
            ("gltf_export", ["export", r"C:\x\levels.rpf", "--offset", "0x10", "--format", "gltf", "--index", "3"],
             j(WORK, "gltf_export", "levels_10_i3.gltf")),
            ("rig_anim_export", ["combine", "--mesh-rpf", r"C:\x\packs.rpf", "--mesh-offset", "0x0080B4B000",
                                 "--anim-rpf", a, "--anim-offset", "0x0276B1000", "--anim-index", "2",
                                 "--facial-offset", "0x5A629E000"],
             j(WORK, "rig_anim_export", "packs_80B4B000_a276B1000i2_f5A629E000s0.glb")),
            ("yft_inspect", ["export", r"C:\x\levels.rpf", "--offset", "0x10D84D6000"],
             j(WORK, "yft_inspect", "levels_10D84D6000")),
        ]
        for tool, argv, want in cases:
            with self.subTest(tool=tool, argv=argv):
                self.assertEqual(resolved(tool, argv).out, want)

    def test_obj_export_default_names(self) -> None:
        import heightmesh_export
        import navmesh_export
        n = r"C:\x\navmeshes.rpf"
        ns = parse_only("heightmesh_export", ["export-obj", n, "--grid", "254", "269"])
        self.assertEqual(heightmesh_export.default_export_path(ns),
                         j(WORK, "heightmesh_export", "navmeshes_grid_254_269.obj"))
        ns = parse_only("heightmesh_export", ["export-obj", n, "--yhm-offset", "0x17CDEA000",
                                              "--nav-offset", "0x06A709000", "--aux-only"])
        self.assertEqual(heightmesh_export.default_export_path(ns),
                         j(WORK, "heightmesh_export", "navmeshes_yhm_17CDEA000_nav_6A709000_aux.obj"))
        ns = parse_only("navmesh_export", ["export-obj", n, "--offset", "0x03C097000", "0x03BFA6000"])
        self.assertEqual(navmesh_export.default_export_path(ns),
                         j(WORK, "navmesh_export", "navmeshes_3C097000_3BFA6000.obj"))
        ns = parse_only("navmesh_export", ["export-obj", n, "--grid-rect", "194", "295", "196", "297", "--no-water"])
        self.assertEqual(navmesh_export.default_export_path(ns),
                         j(WORK, "navmesh_export", "navmeshes_rect_194_295_196_297_nowater.obj"))
        ns = parse_only("navmesh_export", ["export-obj", n, "--global-mesh"])
        self.assertEqual(navmesh_export.default_export_path(ns), j(WORK, "navmesh_export", "navmeshes_global.obj"))

    def test_directory_export_default_names(self) -> None:
        import gltf_export
        import mesh_export
        ns = parse_only("gltf_export", ["export", r"C:\x\levels.rpf", "--offset", "0x038C0D7000", "--all"])
        self.assertEqual(gltf_export.default_export_path(ns), j(WORK, "gltf_export", "levels_38C0D7000"))
        ns = parse_only("mesh_export", ["ydr", r"C:\x\levels.rpf", "--offset", "0x038C0D7000", "--all", "--out"])
        self.assertEqual(mesh_export.default_export_path(ns), j(WORK, "mesh_export", "levels_38C0D7000"))

    def test_optional_out_flags(self) -> None:
        # mesh_export: omitted -> inspect only (None); bare -> derived file; explicit -> kept.
        lv = r"C:\x\levels.rpf"
        self.assertIsNone(resolved("mesh_export", ["ybn", lv, "--offset", "0x8DD9E4000"]).out)
        self.assertEqual(resolved("mesh_export", ["ybn", lv, "--offset", "0x8DD9E4000", "--out"]).out,
                         j(WORK, "mesh_export", "levels_8DD9E4000.obj"))
        self.assertEqual(resolved("mesh_export", ["ydr", lv, "--offset", "0x1C5F17000", "--out"]).out,
                         j(WORK, "mesh_export", "levels_1C5F17000.obj"))
        self.assertEqual(resolved("mesh_export", ["bvh4", r"C:\x\core_bvh4.rpf", "--offset", "0x11000", "--out"]).out,
                         j(WORK, "mesh_export", "core_bvh4_11000_bounds.obj"))
        self.assertEqual(resolved("mesh_export", ["ybn", lv, "--offset", "1", "--out", r"C:\o\b.obj"]).out,
                         r"C:\o\b.obj")
        # exe_inspect harvest-strings: omitted -> None (count only); bare/explicit -> file.
        self.assertIsNone(resolved("exe_inspect", ["harvest-strings"]).out)
        with tempfile.TemporaryDirectory() as td:
            want = os.path.join(td, "sub", "tokens.txt")
            self.assertEqual(resolved("exe_inspect", ["harvest-strings", "--out", want]).out, want)
            self.assertTrue(os.path.isdir(os.path.dirname(want)))
        self.assertIsNone(parse_only("exe_inspect", ["harvest-strings"]).out)
        self.assertEqual(parse_only("exe_inspect", ["harvest-strings", "--out"]).out, "")

    def test_explicit_obj_out_kept_and_parent_created(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for tool, argv in (
                ("heightmesh_export", ["export-obj", "--grid", "254", "269"]),
                ("navmesh_export", ["export-obj", "--global-mesh"]),
            ):
                with self.subTest(tool=tool):
                    for flag in ("-o", "--out"):
                        want = os.path.join(td, tool, flag.strip("-"), "x.obj")
                        self.assertEqual(resolved(tool, [*argv, flag, want]).out, want)
                        self.assertTrue(os.path.isdir(os.path.dirname(want)))

    def test_refuses_output_inside_game_dir(self) -> None:
        bad = j(GD, "sub", "x.out")
        cases = [
            ("anim_export", ["export", "--offset", "0x10", "-o", bad]),
            ("gltf_export", ["export", "--offset", "0x10", "--out", bad]),
            ("heightmesh_export", ["export-obj", "--grid", "1", "2", "-o", bad]),
            ("navmesh_export", ["export-obj", "--grid", "1", "2", "-o", bad]),
            ("rig_anim_export", ["combine", "--mesh-offset", "0x10", "-o", bad]),
            ("mesh_export", ["ydr", "--offset", "0x10", "--out", bad]),
            ("exe_inspect", ["harvest-strings", "--out", bad]),
            ("yft_inspect", ["export", "--offset", "0x10", "--out", bad]),
        ]
        for tool, argv in cases:
            with self.subTest(tool=tool):
                with self.assertRaises(SystemExit):
                    resolved(tool, argv)
        self.assertFalse(os.path.exists(GD))


class TestImporters(unittest.TestCase):
    def test_public_api_still_importable(self) -> None:
        import anim_export
        import exe_inspect
        import gltf_export
        import yft_inspect
        for mod, names in (
            (exe_inspect, ("Pe64Image", "PeSection", "harvest_exe_identifiers")),
            (anim_export, ("iter_decoded_anims_in_ycd", "_load_ycd_virts", "load_skeleton_from_rpf",
                           "read_rsc_virtual", "iter_awc_facial_chunks")),
            (gltf_export, ("build_gltf_payload", "load_drawables", "write_glb", "validate_gltf_file", "parse_int")),
            (yft_inspect, ("parse_gta_frag_type", "read_rsc_full", "safe_filename")),
        ):
            for n in names:
                with self.subTest(mod=mod.__name__, name=n):
                    self.assertTrue(hasattr(mod, n))


if __name__ == "__main__":
    unittest.main()
