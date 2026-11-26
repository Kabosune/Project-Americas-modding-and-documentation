#!/usr/bin/env python3
"""
Offline unit tests for tools/handling_inspect.py (T051).

Builds a tiny synthetic handling PSO in memory (pso_decode dataclasses, no game
files): three records (base "car", child "zion2" inheriting from it, "caddy"),
a BasePhysics-like component with float / vector / bitset / inline-struct
members, and a 0xC746F5ED-like component holding an atArray of a
Suspension-like struct. Also validates the shipped layout JSONs offline.

Run: python -B -m unittest tests.test_handling_inspect
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import hash_resolver as hr  # noqa: E402
import handling_inspect as hi  # noqa: E402
import pso_decode as pd  # noqa: E402

BASE = 0xB4E0F8B0
SUSP_HOLDER = 0xC746F5ED
SUSP = 0xBDAF2DC0
SUB = 0x11112222
PTR_ARRAY = 0x0000ABCD
H_MASS = hr.joaat_lit("fMass")
H_RAISE = hr.joaat_lit("fSuspensionRaise")
H_FLAGS = hr.joaat_lit("Flags")
H_VEC = 0x9044A6A6
H_SUBM = 0x33334444
H_SUBF = 0x55556666
H_ARR = 0xA7494918
ANON = pd.ANON_MEMBER_HASH


def sid(block_id: int, offset: int) -> int:
    return block_id | (offset << 20)


def mem(i, h, off, t, sub=0, flags=0, ref=0):
    return pd.PsoMemberDef(i, h, off, t, sub, flags, ref)


def build_pso() -> pd.PsoFile:
    structs = {
        hi.RECORD_STRUCT: pd.PsoStructDef(hi.RECORD_STRUCT, 0, 0, 72, 0, [
            mem(0, hi.M_KEY, 0x08, 0x4A), mem(1, hi.M_PARENT, 0x0C, 0x4A),
            mem(2, ANON, 0x00, 0x07), mem(3, hi.M_COMPONENTS, 0x10, 0x5C, flags=2)]),
        BASE: pd.PsoStructDef(BASE, 0, 0, 0x30, 0, [
            mem(0, H_MASS, 0x08, 0x21), mem(1, H_VEC, 0x10, 0x33),
            mem(2, H_FLAGS, 0x20, 0x65, flags=8), mem(3, H_SUBM, 0x28, 0x05, ref=SUB)]),
        SUB: pd.PsoStructDef(SUB, 0, 0, 8, 0, [mem(0, H_SUBF, 0x04, 0x21)]),
        SUSP_HOLDER: pd.PsoStructDef(SUSP_HOLDER, 0, 0, 0x18, 0, [
            mem(0, ANON, 0x00, 0x05, ref=SUSP), mem(1, H_ARR, 0x08, 0x52, flags=0)]),
        SUSP: pd.PsoStructDef(SUSP, 0, 0, 0x10, 0, [mem(0, H_RAISE, 0x08, 0x21)]),
    }

    def base_comp(mass, vec, flags, subf):
        b = bytearray(0x30)
        struct.pack_into("<f", b, 0x08, mass)
        struct.pack_into("<4f", b, 0x10, *vec)
        struct.pack_into("<I", b, 0x20, flags)
        struct.pack_into("<f", b, 0x2C, subf)
        return bytes(b)

    # block 3: three BasePhysics components (car, zion2, caddy)
    blk3 = (base_comp(1000.0, (0, 0.1, 0.2, 0), 0x0, 1.0)
            + base_comp(1710.0, (0, 0.015, 0.165, 0), 0x5, 2.0)
            + base_comp(400.0, (0, -0.18, 0.23, 0), 0x80, 3.0))
    # block 5: two suspension elements for car
    blk5 = bytearray(0x20)
    struct.pack_into("<f", blk5, 0x08, 0.015)
    struct.pack_into("<f", blk5, 0x18, 0.025)
    # block 4: suspension holder for car -> atArray(sid block5, count 2)
    blk4 = bytearray(0x18)
    struct.pack_into("<QHH", blk4, 0x08, sid(5, 0), 2, 2)
    # block 2: component pointer arrays: car [base0, holder], zion2 [base1], caddy [base2]
    ptrs = [sid(3, 0x00), sid(4, 0), sid(3, 0x30), sid(3, 0x60)]
    blk2 = b"".join(struct.pack("<Q", p) for p in ptrs)
    # block 1: records
    recs = bytearray(72 * 3)
    for i, (name, parent, cnt, off) in enumerate([("car", None, 2, 0), ("zion2", "car", 1, 16), ("caddy", None, 1, 24)]):
        struct.pack_into("<II", recs, i * 72 + 8, hr.joaat_lower(name), hr.joaat_lower(parent) if parent else 0)
        struct.pack_into("<IIQ", recs, i * 72 + 0x10, cnt, cnt, sid(2, off))
    blocks = {
        1: pd.PsoBlock(1, hi.RECORD_STRUCT, len(recs), bytes(recs)),
        2: pd.PsoBlock(2, PTR_ARRAY, len(blk2), blk2),
        3: pd.PsoBlock(3, BASE, len(blk3), blk3),
        4: pd.PsoBlock(4, SUSP_HOLDER, len(blk4), bytes(blk4)),
        5: pd.PsoBlock(5, SUSP, len(blk5), bytes(blk5)),
    }
    return pd.PsoFile(
        total_size=0, sections=[], lrsc_magic="LRSC", lrsc_version=0, root_id=0,
        num_structs=len(structs), num_enums=0, num_blocks=len(blocks), lrsc_reserved_u16=0,
        chks_total_size=0, chks_checksum=0, chks_tag="", structs=structs,
        struct_list=list(structs.values()), enums={}, enum_list=[], blocks=blocks,
        namespaces=[], guids=[])


def write_layouts(d: str) -> None:
    docs = {
        "base_physics.json": {"format": 1, "component": "BasePhysics", "struct_hash": f"0x{BASE:08X}",
                              "fields": {f"0x{H_MASS:08X}": {"offset": "0x08", "name": "fMass", "type": "FLOAT",
                                                             "status": "confirmed"},
                                         f"0x{H_VEC:08X}": {"offset": "0x10", "name": "vecCentreOfMassOffset",
                                                            "type": "VEC3V_ALT", "status": "hypothesis"}}},
        "suspension.json": {"format": 1, "component": "Suspension", "struct_hash": f"0x{SUSP:08X}",
                            "fields": {f"0x{H_RAISE:08X}": {"offset": "0x08", "name": "fSuspensionRaise",
                                                            "type": "FLOAT", "status": "confirmed"}}},
    }
    for fn, doc in docs.items():
        with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
            json.dump(doc, f)


class TestCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self.pso = build_pso()
        self.cat = hi.Catalog(self.pso)
        self.tmp = tempfile.TemporaryDirectory()
        write_layouts(self.tmp.name)
        self.namer = hi.Namer(hi.load_layouts(self.tmp.name), None)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def rec(self, name):
        return self.cat.find(hr.joaat_lower(name))[0]

    def test_records_and_components(self) -> None:
        self.assertEqual(len(self.cat.records), 3)
        self.assertEqual(self.cat.record_blocks, [1])
        car, zion = self.rec("car"), self.rec("zion2")
        self.assertEqual([c.struct_hash for c in car.components], [BASE, SUSP_HOLDER])
        self.assertEqual(zion.parent, hr.joaat_lower("car"))
        self.assertEqual(self.cat.find(hr.joaat_lower("nope")), [])

    def test_inheritance(self) -> None:
        zion = self.rec("zion2")
        eff = self.cat.effective_components(zion)
        self.assertEqual([(c.struct_hash, owner.key) for c, owner in eff],
                         [(BASE, zion.key), (SUSP_HOLDER, hr.joaat_lower("car"))])
        own = self.cat.components_of(zion, inherit=False)
        self.assertEqual(len(own), 1)

    def test_flatten_base(self) -> None:
        comp = self.rec("zion2").components[0]
        leaves = {hi.leaf_label(self.namer, lf, self.pso): lf for lf in hi.flatten_component(self.cat, comp)}
        self.assertAlmostEqual(leaves["fMass"].value, 1710.0)
        self.assertEqual(leaves["vecCentreOfMassOffset"].value, [0.0, 0.015, 0.165, 0.0])
        flags = leaves[f"0x{H_FLAGS:08X}"]  # no layout entry, no resolver -> hex label
        self.assertEqual(hi.raw_bitset_hex(flags), "0x00000005")
        self.assertEqual(flags.value, [0, 2])
        nested = leaves[f"0x{H_SUBM:08X}.0x{H_SUBF:08X}"]
        self.assertEqual(nested.abs_offset, 0x2C)
        self.assertEqual(nested.local_offset, 0x04)
        self.assertEqual(nested.container_hash, SUB)

    def test_flatten_array_of_structs(self) -> None:
        comp = self.rec("car").components[1]
        leaves = hi.flatten_component(self.cat, comp)
        self.assertEqual([hi.leaf_label(self.namer, lf, self.pso) for lf in leaves],
                         [f"0x{H_ARR:08X}[0].fSuspensionRaise", f"0x{H_ARR:08X}[1].fSuspensionRaise"])
        self.assertEqual([round(lf.value, 3) for lf in leaves], [0.015, 0.025])
        self.assertTrue(all(lf.abs_offset is None for lf in leaves))

    def _match(self, spec, comp):
        fs = hi.parse_field_spec(self.namer, spec)
        return [lf for lf in hi.flatten_component(self.cat, comp) if hi.leaf_matches(self.namer, self.pso, lf, fs)]

    def test_field_specs(self) -> None:
        base = self.rec("caddy").components[0]
        for spec in ("BasePhysics.fMass", "BasePhysics.FMASS", "BasePhysics.+0x08",
                     f"0x{BASE:08X}.0x{H_MASS:08X}"):
            m = self._match(spec, base)
            self.assertEqual([lf.member.name_hash for lf in m], [H_MASS], spec)
        self.assertEqual(len(self._match("BasePhysics.+0x2C", base)), 1)       # absolute, inside sub-struct
        self.assertEqual(len(self._match(f"0x{SUB:08X}.+0x04", base)), 1)     # nested struct as component
        susp = self.rec("car").components[1]
        self.assertEqual(len(self._match("Suspension.fSuspensionRaise", susp)), 2)
        fs = hi.parse_field_spec(self.namer, "BasePhysics.+0x10.z")
        self.assertEqual(fs.lane, "z")
        with self.assertRaises(SystemExit):
            hi.parse_field_spec(self.namer, "fMass")
        with self.assertRaises(SystemExit):
            hi.parse_field_spec(self.namer, "NoSuchComponent.fMass")

    def test_numeric_lanes(self) -> None:
        comp = self.rec("car").components[0]
        lv = {lf.member.name_hash: lf for lf in hi.flatten_component(self.cat, comp)}
        self.assertEqual(hi.numeric_lanes(lv[H_MASS]), {"": 1000.0})
        self.assertEqual(set(hi.numeric_lanes(lv[H_VEC])), {"x", "y", "z", "w"})
        self.assertEqual(hi.numeric_lanes(lv[H_FLAGS]), {"": 0.0})


class TestPureHelpers(unittest.TestCase):
    def test_summarize(self) -> None:
        s = hi.summarize([3.0, 1.0, 2.0, 2.0])
        self.assertEqual((s["count"], s["min"], s["max"], s["median"], s["distinct"]), (4, 1.0, 3.0, 2.0, 3))
        self.assertEqual(hi.summarize([]), {"count": 0})

    def test_diff_leaves(self) -> None:
        d = hi.diff_leaves({"a": "1", "b": "2", "c": "3"}, {"a": "1", "b": "9", "d": "4"})
        self.assertEqual(d, [("b", "2", "9"), ("c", "3", None), ("d", None, "4")])

    def test_validate_layout(self) -> None:
        good = {"format": 1, "component": "X", "struct_hash": "0x1",
                "fields": {f"0x{H_MASS:08X}": {"name": "fMass", "status": "confirmed"}}}
        self.assertEqual(hi.validate_layout(good), [])
        bad = {"format": 1, "component": "X", "struct_hash": "0x1",
               "fields": {"0x12345678": {"name": "fMass", "status": "confirmed"},
                          "+0x10": {"name": "fGuess", "status": "maybe"},
                          "zz": {"name": "q", "status": "hypothesis"}}}
        errs = hi.validate_layout(bad)
        self.assertEqual(len(errs), 3, errs)
        # schema-aware checks
        pso = build_pso()
        sch = {"format": 1, "component": "B", "struct_hash": f"0x{BASE:08X}", "size": 0x30,
               "fields": {f"0x{H_MASS:08X}": {"name": "fMass", "status": "confirmed", "offset": "0x0C",
                                               "type": "FLOAT"}}}
        errs = hi.validate_layout(sch, pso=pso)
        self.assertEqual(len(errs), 1)
        self.assertIn("offset", errs[0])

    def test_namer_downgrades_wrong_confirmed(self) -> None:
        lay = {BASE: {"component": "B", "by_hash": {H_VEC: {"name": "fMass", "status": "confirmed"}},
                      "by_offset": {}}}
        n = hi.Namer(lay, None)
        name, status, src = n.member_name(BASE, mem(0, H_VEC, 0x10, 0x33))
        self.assertEqual((name, status, src), ("fMass", "hypothesis", "layout"))
        self.assertEqual(n.member_name(BASE, mem(0, 0x1234, 0, 0x21)), (None, "unknown", ""))

    def test_shipped_layouts_valid_offline(self) -> None:
        names = {"base_physics.json", "drivetrain_traction.json", "engine_fluids.json", "top_speed.json",
                 "suspension.json", "damage.json", "flying_handling.json", "bike_handling.json"}
        present = {p.name for p in (TOOLS_DIR / "handling_layouts").glob("*.json")}
        self.assertTrue(names <= present, names - present)
        for p in sorted((TOOLS_DIR / "handling_layouts").glob("*.json")):
            with self.subTest(layout=p.name):
                doc = json.loads(p.read_text(encoding="utf-8"))
                self.assertEqual(hi.validate_layout(doc, p.name), [])


class TestCli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        write_layouts(self.tmp.name)
        self._orig = hi.load_pso
        hi.load_pso = lambda path, offset=hi.HANDLING_OFFSET: build_pso()
        self.common = ["--no-resolver", "--layouts", self.tmp.name,
                       "--game-dir", str(REPO_ROOT / "__nonexistent_gta6_dir__")]

    def tearDown(self) -> None:
        hi.load_pso = self._orig
        self.tmp.cleanup()

    def run_main(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = hi.main(argv)
        return rc, buf.getvalue()

    def test_stats_json(self) -> None:
        rc, out = self.run_main(["stats", "--field", "BasePhysics.fMass", "--json", "--top", "1"] + self.common)
        self.assertEqual(rc, 0)
        res = json.loads(out)
        self.assertEqual(res["records"], 3)
        lane = res["lanes"]["value"]
        self.assertEqual((lane["count"], lane["min"], lane["max"], lane["median"]), (3, 400.0, 1710.0, 1000.0))

    def test_stats_inherit_suspension(self) -> None:
        rc, out = self.run_main(["stats", "--field", "Suspension.fSuspensionRaise", "--json", "--inherit"]
                                + self.common)
        self.assertEqual(json.loads(out)["records"], 2)  # car (own) + zion2 (inherited)

    def test_dump_and_diff(self) -> None:
        rc, out = self.run_main(["dump", "--model", "zion2", "--json", "--inherit"] + self.common)
        d = json.loads(out)
        self.assertEqual([c["label"] for c in d[0]["components"]], ["BasePhysics", f"0x{SUSP_HOLDER:08X}"])
        rc, out = self.run_main(["diff", "--models", "zion2", "caddy", "--json"] + self.common)
        fields = {r["field"] for r in json.loads(out)}
        self.assertIn("BasePhysics.fMass", fields)
        self.assertIn(f"BasePhysics.0x{H_FLAGS:08X}", fields)

    def test_export_csv(self) -> None:
        out_dir = os.path.join(self.tmp.name, "out")
        rc, out = self.run_main(["export-csv", "--component", "Suspension", "--out", out_dir] + self.common)
        self.assertEqual(rc, 0)
        with open(os.path.join(out_dir, "Suspension.csv"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 3)  # header + 2 elements of car
        self.assertIn("fSuspensionRaise", lines[0])

    def test_help_all_subcommands(self) -> None:
        env = os.environ.copy()
        env["GTA6_DIR"] = str(REPO_ROOT / "__nonexistent_gta6_dir__")
        for sub in ([], ["components"], ["dump"], ["stats"], ["diff"], ["export-csv"], ["layouts"]):
            with self.subTest(sub=sub):
                p = subprocess.run([sys.executable, "-B", str(TOOLS_DIR / "handling_inspect.py")] + sub + ["--help"],
                                   cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn("usage:", p.stdout.lower())


if __name__ == "__main__":
    unittest.main()
