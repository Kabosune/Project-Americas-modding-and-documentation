#!/usr/bin/env python3
"""
Tests for the path-argument adoption, batch 4 (T002d): --game-dir / --out / optional
archive positionals in pbr_glb_builder, scene_export, vehicle_frag_analyzer, world_linker,
shader_link and ui_audio_meta_inspect.

- Parse-only checks: every documented command line (README.md + docs/*.md; PowerShell
  backtick continuations joined, trailing `# comment` dropped, cut at a `|` pipe token,
  via tests.test_path_args_b's rules) for these tools must still be accepted by the tool's
  argparse setup. main() runs only up to parse_args(); nothing is read or written.
- resolve_paths(): omitted archives resolve to <game-dir>\\<default>, explicit paths are
  kept, default --out names derive from input + offset, bare flags map to defaults, and
  any output inside the game dir is refused. No game files are needed; nothing is written
  outside a temp dir.

Run: python -B -m unittest tests.test_path_args_d
"""

from __future__ import annotations

import importlib
import os
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import gta6_paths  # noqa: E402
from tests.test_path_args import parse_only  # noqa: E402  (batch-1 harness)
from tests.test_path_args_b import _doc_lines  # noqa: E402  (batch-2 backtick joining)

ADOPTED_D = (
    "pbr_glb_builder",
    "scene_export",
    "vehicle_frag_analyzer",
    "world_linker",
    "shader_link",
    "ui_audio_meta_inspect",
)

GD = str(REPO_ROOT / "__nonexistent_gta6_dir__")  # never exists -> resolve_archive just joins
WORK = gta6_paths.WORK_ROOT
MINIGAME = os.path.join("pack", "shared_minigame000", "shared_minigame000.rpf")


def documented_command_lines() -> list[tuple[str, str, list[str]]]:
    """(source, tool, argv) for each `python [-B] tools/<tool>.py ...` line in README/docs.

    Same extraction rules as tests.test_path_args_b.documented_command_lines.
    """
    files = [REPO_ROOT / "README.md", *sorted((REPO_ROOT / "docs").glob("*.md"))]
    pat = re.compile(r"python(?:\s+-B)?\s+tools/(" + "|".join(ADOPTED_D) + r")\.py(\s+[^`\r\n]*)?")
    out = []
    for fp in files:
        for lineno, line in _doc_lines(fp):
            for m in pat.finditer(line):
                rest = re.sub(r"(^|\s)#.*$", "", m.group(2) or "").strip()  # drop trailing `# comment`
                argv = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] == '"' else a
                        for a in shlex.split(rest, posix=False)]
                if "|" in argv:  # shell pipeline: only the tool's own arguments count
                    argv = argv[:argv.index("|")]
                if not argv:  # prose mention (e.g. "`python -B tools/scene_export.py` into ..."), not a command
                    continue
                out.append((f"{fp.name}:{lineno}", m.group(1), argv))
    return out


def resolved(tool: str, argv: list[str], game_dir: str = GD):
    """Parse argv (with --game-dir game_dir) and run the tool's resolve_paths()."""
    ns = parse_only(tool, ["--game-dir", game_dir, *argv])
    importlib.import_module(tool).resolve_paths(ns)
    return ns


def j(*parts: str) -> str:
    return os.path.join(*parts)


class TestDocumentedLines(unittest.TestCase):
    ARCHIVE_ATTRS = ("rpf", "data_rpf", "script_rpf", "audio_rpf", "common_rpf", "textures_rpf",
                     "story_rpf", "exe", "geom_rpf", "data_rpf", "shaders_rpf")
    OUT_ATTRS = ("out", "json", "pgm_out", "dump_dds", "cache")

    def test_documented_command_lines_still_parse(self) -> None:
        lines = documented_command_lines()
        self.assertEqual({t for _, t, _ in lines}, set(ADOPTED_D))
        for src, tool, argv in lines:
            with self.subTest(src=src, tool=tool):
                ns = parse_only(tool, argv)
                # Documented explicit archives / outputs are kept verbatim at parse time.
                for a in (*self.ARCHIVE_ATTRS, *self.OUT_ATTRS):
                    v = getattr(ns, a, None)
                    if isinstance(v, str) and v:
                        self.assertIn(v, argv, a)

    def test_documented_explicit_game_dir_and_out_are_kept(self) -> None:
        lines = {(s, t): a for s, t, a in documented_command_lines()}
        hits = 0
        for (src, tool), argv in lines.items():
            if "--game-dir" in argv:
                hits += 1
                ns = parse_only(tool, argv)
                self.assertEqual(ns.game_dir, argv[argv.index("--game-dir") + 1], src)
            if "--out" in argv:
                ns = parse_only(tool, argv)
                self.assertEqual(ns.out, argv[argv.index("--out") + 1], src)
        self.assertGreater(hits, 0)


class TestGameDirAndDefaults(unittest.TestCase):
    # tool: list of (argv, attr, expected default rel under the game dir)
    CASES = {
        "pbr_glb_builder": [
            (["verify-tangents", "--offset", "0x10"], "rpf", "levels.rpf"),
            (["inspect-shader", "--offset", "0x10"], "rpf", "levels.rpf"),
            (["export", "--offset", "0x10"], "rpf", "levels.rpf"),
        ],
        "scene_export": [
            (["mlo-scan"], "rpf", "levels.rpf"),
            (["mlo-inspect", "--offset", "0x10"], "rpf", "levels.rpf"),
            (["link-stats"], "rpf", MINIGAME),
            (["export-ymap", "--ymap-offset", "0x10"], "rpf", MINIGAME),
            (["export-mlo", "--ytyp-offset", "0x10"], "rpf", "levels.rpf"),
        ],
        "vehicle_frag_analyzer": [
            (["shattermap", "--offset", "0x10"], "rpf", "levels.rpf"),
            (["tuning", "--offset", "0x10"], "rpf", "levels.rpf"),
            (["vehicle-link", "--offsets", "0x10"], "rpf", "levels.rpf"),
            (["vehicle-link", "--offsets", "0x10"], "data_rpf", "data.rpf"),
            (["vehicle-link", "--offsets", "0x10"], "common_rpf", "common.rpf"),
        ],
        "world_linker": [
            (["ytyp-scan"], "rpf", "levels.rpf"),
            (["ymap-scan"], "rpf", "levels.rpf"),
            (["trace"], "rpf", MINIGAME),
        ],
        "shader_link": [
            (["scan-sgd5"], "shaders_rpf", "shaders.rpf"),
            (["cross-link"], "exe", "game_scarlett_master.exe"),
        ],
        "ui_audio_meta_inspect": [
            (["ui-scan"], "data_rpf", "data.rpf"),
            (["scaleform-scan"], "data_rpf", "data.rpf"),
            (["script-graph"], "script_rpf", "script.rpf"),
            (["audio-meta"], "audio_rpf", "audio.rpf"),
        ],
    }
    # subcommands that only exist for --game-dir placement checks
    EXTRA_SUBCMDS = {
        "world_linker": [["ttdb-index"], ["ttdb-lookup", "INFO_MRSH"]],
        "shader_link": [["dxil-bindings"], ["material-layers"]],
    }

    def _all_argvs(self, tool: str):
        seen = []
        for argv, _, _ in self.CASES[tool]:
            if argv not in seen:
                seen.append(argv)
        return seen + self.EXTRA_SUBCMDS.get(tool, [])

    def test_game_dir_before_and_after_subcommand(self) -> None:
        for tool in ADOPTED_D:
            for argv in self._all_argvs(tool):
                with self.subTest(tool=tool, argv=argv):
                    self.assertEqual(parse_only(tool, ["--game-dir", r"Q:\G", *argv]).game_dir, r"Q:\G")
                    self.assertEqual(parse_only(tool, [*argv, "--game-dir", r"Q:\H"]).game_dir, r"Q:\H")

    def test_game_dir_default_follows_env(self) -> None:
        with mock.patch.dict(os.environ, {"GTA6_DIR": r"Q:\EnvGame"}):
            for tool in ADOPTED_D:
                for argv in self._all_argvs(tool):
                    with self.subTest(tool=tool, argv=argv):
                        ns = parse_only(tool, argv)
                        importlib.import_module(tool).resolve_paths(ns)
                        self.assertEqual(ns.game_dir, r"Q:\EnvGame")

    def test_omitted_archive_resolves_under_game_dir(self) -> None:
        for tool, cases in self.CASES.items():
            for argv, attr, rel in cases:
                with self.subTest(tool=tool, argv=argv, attr=attr):
                    self.assertFalse(getattr(parse_only(tool, argv), attr))
                    self.assertEqual(getattr(resolved(tool, argv), attr), j(GD, rel))

    def test_explicit_archive_kept(self) -> None:
        explicit = r"C:\x\some.rpf"
        for tool, cases in self.CASES.items():
            for argv, attr, _ in cases:
                if attr not in ("rpf", "data_rpf", "script_rpf", "audio_rpf") or tool == "vehicle_frag_analyzer" and attr != "rpf":
                    continue
                with self.subTest(tool=tool, argv=argv):
                    ns = resolved(tool, [argv[0], explicit, *argv[1:]])
                    self.assertEqual(getattr(ns, attr), explicit)

    def test_explicit_option_inputs_kept(self) -> None:
        x = r"C:\x\f.bin"
        cases = [
            ("vehicle_frag_analyzer", ["vehicle-link", "--offsets", "1", "--data-rpf", x], "data_rpf"),
            ("vehicle_frag_analyzer", ["vehicle-link", "--offsets", "1", "--common-rpf", x], "common_rpf"),
            ("scene_export", ["export-ymap", "--ymap-offset", "1", "--geom-rpf", x], "geom_rpf"),
            ("shader_link", ["--shaders-rpf", x, "cross-link"], "shaders_rpf"),
            ("shader_link", ["cross-link", "--shaders-rpf", x], "shaders_rpf"),
            ("shader_link", ["cross-link", "--exe", x], "exe"),
            ("shader_link", ["material-layers", "--rpf", x, "--offset", "0x10"], "rpf"),
            ("ui_audio_meta_inspect", ["ui-scan", "--common-rpf", x], "common_rpf"),
            ("ui_audio_meta_inspect", ["script-graph", "--story-rpf", x], "story_rpf"),
            ("ui_audio_meta_inspect", ["audio-meta", "--exe", x], "exe"),
        ]
        for tool, argv, attr in cases:
            with self.subTest(tool=tool, argv=argv):
                self.assertEqual(getattr(resolved(tool, argv), attr), x)

    def test_shader_link_overrides_before_and_after_subcommand(self) -> None:
        ns = resolved("shader_link", ["--exe", r"C:\a.exe", "scan-sgd5", "--shaders-rpf", r"C:\s.rpf"])
        self.assertEqual((ns.exe, ns.shaders_rpf), (r"C:\a.exe", r"C:\s.rpf"))
        ns = resolved("shader_link", ["material-layers"])
        self.assertEqual(ns.rpf, "")  # no --rpf -> scan the default windows under --game-dir

    def test_ui_audio_optional_inputs(self) -> None:
        # Omitted optional inputs stay None (that part is skipped, as before); bare flag -> game-dir default.
        ns = resolved("ui_audio_meta_inspect", ["ui-scan"])
        self.assertEqual((ns.common_rpf, ns.textures_rpf, ns.exe), (None, None, None))
        ns = resolved("ui_audio_meta_inspect", ["ui-scan", "--common-rpf", "--textures-rpf", "--exe"])
        self.assertEqual((ns.common_rpf, ns.textures_rpf, ns.exe),
                         (j(GD, "common.rpf"), j(GD, "textures.rpf"), j(GD, "game_scarlett_master.exe")))
        ns = resolved("ui_audio_meta_inspect", ["script-graph", "--story-rpf"])
        self.assertEqual(ns.story_rpf, j(GD, "pack", "story000", "story000_script.rpf"))
        self.assertIsNone(resolved("ui_audio_meta_inspect", ["script-graph"]).story_rpf)

    def test_ui_audio_script_graph_harvest_is_opt_in(self) -> None:
        import ui_audio_meta_inspect as ua
        # No --game-dir: standard vocab, as before (the old --game-dir had no default).
        ns = parse_only("ui_audio_meta_inspect", ["script-graph"])
        ua.resolve_paths(ns)
        self.assertFalse(ns.harvest)
        self.assertEqual(ns.game_dir, gta6_paths.default_game_dir())
        # Explicit --game-dir (either position) or --harvest: harvest.
        for argv in (["--game-dir", GD, "script-graph"], ["script-graph", "--game-dir", GD]):
            ns = parse_only("ui_audio_meta_inspect", argv)
            ua.resolve_paths(ns)
            self.assertTrue(ns.harvest, argv)
            self.assertEqual(ns.game_dir, GD)
        ns = parse_only("ui_audio_meta_inspect", ["script-graph", "--harvest"])
        ua.resolve_paths(ns)
        self.assertTrue(ns.harvest)


class TestDefaultOutputs(unittest.TestCase):
    def test_pbr_export_defaults(self) -> None:
        import pbr_glb_builder as pbr
        pk = r"C:\x\packs.rpf"
        self.assertEqual(resolved("pbr_glb_builder", ["export", pk, "--offset", "0x0047827000"]).out,
                         j(WORK, "pbr_glb_builder", "packs_47827000.glb"))
        self.assertEqual(resolved("pbr_glb_builder", ["export", pk, "--offset", "0x10", "--index", "2"]).out,
                         j(WORK, "pbr_glb_builder", "packs_10_i2.glb"))
        ns = parse_only("pbr_glb_builder", ["export", pk, "--offset", "0x038C0D7000", "--all"])
        self.assertEqual(pbr.default_export_path(ns), j(WORK, "pbr_glb_builder", "packs_38C0D7000"))
        # --dump-dds: omitted -> None, bare -> default dir, explicit -> kept.
        ns = resolved("pbr_glb_builder", ["export", pk, "--offset", "0x10", "--out", r"C:\o\a.glb"])
        self.assertIsNone(ns.dump_dds)
        ns = resolved("pbr_glb_builder", ["export", pk, "--offset", "0x10", "--out", r"C:\o\a.glb", "--dump-dds"])
        self.assertEqual(ns.dump_dds, j(WORK, "pbr_glb_builder", "packs_10_dds"))
        ns = resolved("pbr_glb_builder", ["export", pk, "--offset", "0x10", "--dump-dds", r"C:\o\dds"])
        self.assertEqual(ns.dump_dds, r"C:\o\dds")

    def test_pbr_inspect_shader_ttdb_switch(self) -> None:
        self.assertFalse(parse_only("pbr_glb_builder", ["inspect-shader", "--offset", "1"]).no_ttdb)
        self.assertTrue(parse_only("pbr_glb_builder", ["inspect-shader", "--offset", "1", "--no-ttdb"]).no_ttdb)

    def test_scene_export_defaults(self) -> None:
        import scene_export as se
        mg = r"C:\x\shared_minigame000.rpf"
        lv = r"C:\x\levels.rpf"
        self.assertEqual(resolved("scene_export", ["export-ymap", mg, "--ymap-offset", "0x27521000"]).out,
                         j(WORK, "scene_export", "shared_minigame000_27521000.glb"))
        self.assertEqual(resolved("scene_export", ["export-mlo", lv, "--ytyp-offset", "0x16B1C7000"]).out,
                         j(WORK, "scene_export", "levels_16B1C7000.glb"))
        self.assertEqual(resolved("scene_export", ["export-mlo", lv, "--ytyp-offset", "0x10", "--mlo-index", "2"]).out,
                         j(WORK, "scene_export", "levels_10_m2.glb"))
        # mlo-inspect --json: omitted -> None, bare -> default name (checked without creating dirs), explicit -> kept.
        self.assertIsNone(resolved("scene_export", ["mlo-inspect", lv, "--offset", "0x16B22E000"]).json)
        ns = parse_only("scene_export", ["mlo-inspect", lv, "--offset", "0x16B22E000", "--json"])
        self.assertEqual(ns.json, "")
        self.assertEqual(se.default_export_path(ns), j(WORK, "scene_export", "levels_16B22E000.json"))
        with tempfile.TemporaryDirectory() as td:
            want = os.path.join(td, "sub", "m.json")
            self.assertEqual(resolved("scene_export", ["mlo-inspect", lv, "--offset", "1", "--json", want]).json, want)
            self.assertTrue(os.path.isdir(os.path.dirname(want)))

    def test_vehicle_pgm_out(self) -> None:
        lv = r"C:\x\levels.rpf"
        base = ["shattermap", lv, "--offset", "0x10D84D6000"]
        self.assertIsNone(resolved("vehicle_frag_analyzer", base).pgm_out)
        self.assertEqual(resolved("vehicle_frag_analyzer", [*base, "--pgm-out"]).pgm_out,
                         j(WORK, "vehicle_frag_analyzer", "levels_10D84D6000_pgm"))
        self.assertEqual(resolved("vehicle_frag_analyzer", [*base, "--pgm-out", r"C:\o\p"]).pgm_out, r"C:\o\p")

    def test_world_linker_bare_flags(self) -> None:
        import hash_resolver
        self.assertIsNone(resolved("world_linker", ["ttdb-index"]).out)
        self.assertEqual(resolved("world_linker", ["ttdb-index", "--out"]).out,
                         j(WORK, "world_linker", "ttdb_index.json"))
        self.assertEqual(resolved("world_linker", ["ttdb-index", "--out", r"C:\o\i.json"]).out, r"C:\o\i.json")
        ns = resolved("world_linker", ["ttdb-lookup", "INFO_MRSH", "--json", "--cache"])
        self.assertEqual(ns.json, j(WORK, "world_linker", "ttdb_lookup.json"))
        self.assertEqual(ns.cache, hash_resolver.default_cache_path())
        ns = resolved("world_linker", ["ttdb-lookup", "INFO_MRSH"])
        self.assertEqual((ns.json, ns.cache, ns.queries), (None, None, ["INFO_MRSH"]))
        self.assertEqual(resolved("world_linker", ["trace", r"C:\x\shared_minigame000.rpf", "--json"]).json,
                         j(WORK, "world_linker", "shared_minigame000_trace.json"))

    def test_world_linker_cache_default_is_hash_resolvers(self) -> None:
        import hash_resolver
        import world_linker
        self.assertEqual(world_linker.default_name_cache_path(), hash_resolver.default_cache_path())
        with tempfile.TemporaryDirectory() as td:
            missing = os.path.join(td, "none.json")
            self.assertEqual(world_linker.load_name_cache(missing), ({}, {}))

    def test_refuses_output_inside_game_dir(self) -> None:
        bad = j(GD, "sub", "x.out")
        cases = [
            ("pbr_glb_builder", ["export", "--offset", "0x10", "--out", bad]),
            ("pbr_glb_builder", ["export", "--offset", "0x10", "--out", r"C:\o\a.glb", "--dump-dds", bad]),
            ("scene_export", ["export-ymap", "--ymap-offset", "0x10", "--out", bad]),
            ("scene_export", ["export-mlo", "--ytyp-offset", "0x10", "--out", bad]),
            ("scene_export", ["mlo-inspect", "--offset", "0x10", "--json", bad]),
            ("vehicle_frag_analyzer", ["shattermap", "--offset", "0x10", "--pgm-out", bad]),
            ("world_linker", ["ttdb-index", "--out", bad]),
            ("world_linker", ["ttdb-lookup", "X", "--json", bad]),
            ("world_linker", ["trace", "--json", bad]),
        ]
        for tool, argv in cases:
            with self.subTest(tool=tool, argv=argv):
                with self.assertRaises(SystemExit):
                    resolved(tool, argv)
        self.assertFalse(os.path.exists(GD))


class TestImporters(unittest.TestCase):
    def test_public_api_still_importable(self) -> None:
        import pbr_glb_builder
        import scene_export
        import shader_link
        import ui_audio_meta_inspect
        import vehicle_frag_analyzer
        import world_linker
        for mod, names in (
            (scene_export, ("HASH_CMLOROOMDEF", "parse_ytyp_0drp", "parse_ymap_0drp", "write_glb", "main")),
            (pbr_glb_builder, ("TextureResolver", "load_drawables", "build_pbr_glb", "write_glb", "main")),
            (world_linker, ("load_name_cache", "build_ttdb_memory_index", "find_ttpf_files", "main")),
            (vehicle_frag_analyzer, ("parse_vehicle_windows_full", "main")),
            (shader_link, ("build_joaat_dictionary", "main")),
            (ui_audio_meta_inspect, ("extract_exe_ui_audio_strings", "main")),
        ):
            for n in names:
                with self.subTest(mod=mod.__name__, name=n):
                    self.assertTrue(hasattr(mod, n))


if __name__ == "__main__":
    unittest.main()
