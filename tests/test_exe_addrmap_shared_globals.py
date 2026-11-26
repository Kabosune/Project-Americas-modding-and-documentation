#!/usr/bin/env python3
"""
Offline synthetic tests for T044 (`exe_addrmap.py shared-globals` and
`collect_shared_globals` / `build_global_call_maps`).

All addresses, sections, call edges, and RIP-relative hits below are synthetic.
No game files are read and no files are written.

Run: python -B -m unittest tests.test_exe_addrmap_shared_globals
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from array import array
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import exe_addrmap  # noqa: E402


class _FakeImg:
    """Minimal duck-typed AddrImage for testing shared-globals offline."""

    base = 0x140000000
    leaf_sources = ("e8",)

    # Sections:
    #   .text  : 0x00001000..0x00004000
    #   .rdata : 0x00005000..0x00006000
    #   .data  : 0x00007000..0x00009000 (raw_size=0x1000 -> .data is 0x7000..0x7FFF, .data(bss) is 0x8000..0x8FFF)
    DATA_SEC = SimpleNamespace(name=".data", vaddr=0x7000, vsize=0x2000, raw_size=0x1000, raw_ptr=0)

    # .pdata functions (6 total so random sampling has room):
    #   F1 (0x1000): direct ref G_DATA_1 (0x7010), G_BSS_1 (0x8010), RDATA_1 (0x5010 - ignored); calls LEAF1 (0x2000) & H_CALLEE (0x1500)
    #   F2 (0x1100): direct ref G_DATA_1 (0x7010); calls H_CALLEE (0x1500)
    #   F3 (0x1200): direct ref none; caller is H_CALLER (0x1400) which refs G_BSS_2 (0x8020); calls H_CALLEE (0x1500)
    #   H_CALLER (0x1400): direct ref G_BSS_2 (0x8020); calls F3 (0x1200)
    #   H_CALLEE (0x1500): direct ref G_BSS_SHARED (0x8030), G_BSS_2 (0x8020)
    #   F_OTHER (0x1600): direct ref G_BSS_SHARED (0x8030) (makes img_funcs(G_BSS_SHARED) == 2)
    FUNCS = [
        (0x1000, 0x1080),
        (0x1100, 0x1180),
        (0x1200, 0x1280),
        (0x1400, 0x1480),
        (0x1500, 0x1580),
        (0x1600, 0x1680),
    ]
    # Leaves (2 total):
    #   LEAF1 (0x2000): direct ref none; called by F1 (0x1000)
    #   LEAF2 (0x2100): direct ref G_BSS_1 (0x8010)
    LEAVES = [
        (0x2000, 0x2020),
        (0x2100, 0x2120),
    ]

    # RIP-relative (hit_rva, target_rva) sorted by hit_rva:
    RIP_HITS = [
        (0x1010, 0x7010),  # F1 -> .data G_DATA_1
        (0x1020, 0x8010),  # F1 -> .data(bss) G_BSS_1
        (0x1030, 0x5010),  # F1 -> .rdata (must be excluded)
        (0x1110, 0x7010),  # F2 -> .data G_DATA_1
        (0x1410, 0x8020),  # H_CALLER -> .data(bss) G_BSS_2
        (0x1510, 0x8030),  # H_CALLEE -> .data(bss) G_BSS_SHARED
        (0x1520, 0x8020),  # H_CALLEE -> .data(bss) G_BSS_2
        (0x1610, 0x8030),  # F_OTHER -> .data(bss) G_BSS_SHARED
        (0x2110, 0x8010),  # LEAF2 -> .data(bss) G_BSS_1
    ]

    # E8 calls (site_rva, callee_rva):
    CALLS = [
        (0x1040, 0x2000),  # F1 -> LEAF1
        (0x1050, 0x1500),  # F1 -> H_CALLEE
        (0x1140, 0x1500),  # F2 -> H_CALLEE
        (0x1240, 0x1500),  # F3 -> H_CALLEE
        (0x1440, 0x1200),  # H_CALLER -> F3
    ]

    def section(self, name: str):
        if name == ".data":
            return self.DATA_SEC
        raise KeyError(name)

    def section_of(self, rva: int) -> str:
        if 0x7000 <= rva < 0x8000:
            return ".data"
        if 0x8000 <= rva < 0x9000:
            return ".data(bss)"
        if 0x5000 <= rva < 0x6000:
            return ".rdata"
        return "?"

    def functions(self):
        return (
            array("I", [a for a, _ in self.FUNCS]),
            array("I", [e for _, e in self.FUNCS]),
            array("B", [0] * len(self.FUNCS)),
        )

    def leaf_ranges(self):
        return (
            array("I", [a for a, _ in self.LEAVES]),
            array("I", [e for _, e in self.LEAVES]),
            {},
        )

    def containing_function(self, rva: int):
        for a, e in self.FUNCS:
            if a <= rva < e:
                return (a, e)
        return None

    def resolve_function(self, rva: int):
        return self.containing_function(rva)

    def containing_leaf(self, rva: int):
        for a, e in self.LEAVES:
            if a <= rva < e:
                return (a, e)
        return None

    def owner(self, rva: int, with_leaves: bool = False):
        fn = self.containing_function(rva)
        if fn is None and with_leaves:
            fn = self.containing_leaf(rva)
        return fn

    def riprel_index(self):
        return (
            array("I", [h for h, _ in self.RIP_HITS]),
            array("I", [t for _, t in self.RIP_HITS]),
        )

    def call_index(self, with_leaves: bool = False):
        leaf_starts = {a for a, _ in self.LEAVES}
        pairs = [(s, c) for s, c in self.CALLS if with_leaves or c not in leaf_starts]
        return (
            array("I", [s for s, _ in pairs]),
            array("I", [c for _, c in pairs]),
        )


class TestSharedGlobals(unittest.TestCase):
    def setUp(self) -> None:
        self.img = _FakeImg()
        self.seeds = [(0x1000, 0x1080), (0x1100, 0x1180), (0x1200, 0x1280), (0x2000, 0x2020)]

    def test_direct_and_one_hop_separated(self) -> None:
        res = exe_addrmap.collect_shared_globals(
            self.img,
            self.seeds,
            with_leaves=True,
            one_hop=True,
            min_seeds=2,
            trials=0,
        )
        # Direct shared: only 0x7010 (.data) is directly referenced by F1 and F2.
        # 0x5010 (.rdata) must not appear.
        self.assertEqual(len(res["direct_shared"]), 1)
        d0 = res["direct_shared"][0]
        self.assertEqual(d0["rva"], 0x7010)
        self.assertEqual(d0["section"], ".data")
        self.assertEqual(d0["seeds"], [0x1000, 0x1100])
        self.assertEqual(d0["img_funcs"], 2)

        # 1-hop shared across [F1, F2, F3, LEAF1]:
        #   0x8020 (.data(bss)): F1 (via H_CALLEE), F2 (via H_CALLEE), F3 (via H_CALLER & H_CALLEE) -> 3 seeds, img_funcs=2
        #   0x8030 (.data(bss)): F1, F2, F3 (all via H_CALLEE) -> 3 seeds, img_funcs=2
        #   0x7010 (.data):      F1 (self), F2 (self), LEAF1 (via caller F1) -> 3 seeds, img_funcs=2
        #   0x8010 (.data(bss)): F1 (self), LEAF1 (via caller F1) -> 2 seeds, img_funcs=2 (F1 + LEAF2)
        by_rva = {r["rva"]: r for r in res["hop1_shared"]}
        self.assertEqual(set(by_rva), {0x7010, 0x8010, 0x8020, 0x8030})
        self.assertEqual(by_rva[0x7010]["seeds"], [0x1000, 0x1100, 0x2000])
        self.assertEqual(by_rva[0x7010]["section"], ".data")
        self.assertEqual(by_rva[0x8010]["seeds"], [0x1000, 0x2000])
        self.assertEqual(by_rva[0x8010]["via_funcs"], [0x1000])
        self.assertEqual(by_rva[0x8010]["img_funcs"], 2)
        self.assertEqual(by_rva[0x8020]["seeds"], [0x1000, 0x1100, 0x1200])
        self.assertEqual(by_rva[0x8020]["via_funcs"], [0x1400, 0x1500])
        self.assertEqual(by_rva[0x8030]["seeds"], [0x1000, 0x1100, 0x1200])
        self.assertEqual(by_rva[0x8030]["via_funcs"], [0x1500])
        self.assertEqual(by_rva[0x8030]["img_funcs"], 2)

        # Sorting: 3-seed entries before 2-seed entries; tie-break by img_funcs then RVA.
        self.assertEqual([r["rva"] for r in res["hop1_shared"]], [0x7010, 0x8020, 0x8030, 0x8010])
        self.assertIsNone(res["control"])

    def test_no_one_hop_and_min_seeds(self) -> None:
        res = exe_addrmap.collect_shared_globals(
            self.img,
            self.seeds,
            with_leaves=True,
            one_hop=False,
            min_seeds=2,
            trials=50,
            rng_seed=17,
        )
        self.assertEqual([r["rva"] for r in res["direct_shared"]], [0x7010])
        self.assertEqual(res["hop1_shared"], [])
        self.assertIsNotNone(res["control"])
        self.assertIsNone(res["control"]["hop1"])
        self.assertEqual(res["control"]["n_pdata"], 3)
        self.assertEqual(res["control"]["n_leaf"], 1)

        res3 = exe_addrmap.collect_shared_globals(
            self.img,
            self.seeds,
            with_leaves=True,
            one_hop=True,
            min_seeds=3,
            trials=0,
        )
        self.assertEqual(res3["direct_shared"], [])
        self.assertEqual([r["rva"] for r in res3["hop1_shared"]], [0x7010, 0x8020, 0x8030])

    def test_control_deterministic_and_bounded(self) -> None:
        r1 = exe_addrmap.collect_shared_globals(self.img, self.seeds, trials=200, rng_seed=42)
        r2 = exe_addrmap.collect_shared_globals(self.img, self.seeds, trials=200, rng_seed=42)
        self.assertEqual(r1["control"], r2["control"])
        ctl = r1["control"]
        self.assertEqual(ctl["trials"], 200)
        self.assertEqual(ctl["seed"], 42)
        self.assertEqual(ctl["n_pdata"], 3)
        self.assertEqual(ctl["n_leaf"], 1)
        for key in ("direct", "hop1", "hop1_max_seeds"):
            st = ctl[key]
            self.assertGreaterEqual(st["max"], st["p95"])
            self.assertGreaterEqual(st["p95"], st["median"])
            self.assertTrue(0 <= st["ge_obs"] <= 200)
            self.assertTrue(0.0 <= st["percentile"] <= 100.0)

    def test_cli_print_only_and_dedup(self) -> None:
        orig_load = exe_addrmap.load
        exe_addrmap.load = lambda args: _FakeImg()  # type: ignore[assignment]
        buf = io.StringIO()
        try:
            with tempfile.TemporaryDirectory() as d:
                unused_out = os.path.join(d, "must_not_be_created")
                with contextlib.redirect_stdout(buf):
                    rc = exe_addrmap.main([
                        "shared-globals",
                        "0x1000", "0x1010", "0x1100", "0x1200", "0x2000",
                        "--trials", "50", "--seed", "17", "--out", unused_out,
                    ])
                self.assertEqual(rc, 0)
                self.assertFalse(os.path.exists(unused_out))
        finally:
            exe_addrmap.load = orig_load

        out = buf.getvalue()
        self.assertIn("duplicate seed 0x00001000 skipped", out)
        self.assertIn("--with-leaves enabled for a leaf function", out)
        self.assertIn("0x00007010 .data", out)
        self.assertIn("0x00008030 .data(bss)", out)
        self.assertIn("Control (50 random sets of 3 .pdata + 1 leaf, seed 17):", out)

    def test_help_without_game(self) -> None:
        env = os.environ.copy()
        env["GTA6_DIR"] = r"Z:\__nonexistent_gta6_dir__"
        for cmd in (["--help"], ["shared-globals", "--help"]):
            proc = subprocess.run(
                [sys.executable, "-B", str(TOOLS_DIR / "exe_addrmap.py"), *cmd],
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("shared-globals", proc.stdout)


if __name__ == "__main__":
    unittest.main()
