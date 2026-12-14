#!/usr/bin/env python3
"""
Offline unit tests for tools/handling_inspect.py (T051; T052: probe/fields/bits/correlate, maps;
T062: struct-name labels + aliases, element-index selector, stats --by-value, bits --records).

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
                 "suspension.json", "damage.json", "flying_handling.json", "bike_handling.json",
                 "transmission_6fdd2f18.json", "drivetrain_differential.json", "drivetrain_tyre_data.json",
                 "drivetrain_wheel_bones.json", "drivetrain_wheel_visuals.json"}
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


MAPHOLD = 0x0A0A0A0A
GROUP = 0x0B0B0B0B
ENTRY = 0x0C0C0C0C
H_MAP = 0x3355ED14
H_KEY = hr.joaat_lit("Key")
H_BONE = hr.joaat_lit("HubBone")
ENUM_AXLES = 0xFF757183


def build_map_pso() -> pd.PsoFile:
    """One record whose only component holds an atFlatHashMap of 2 struct entries (T052 map flattening)."""
    structs = {
        hi.RECORD_STRUCT: pd.PsoStructDef(hi.RECORD_STRUCT, 0, 0, 72, 0, [
            mem(0, hi.M_KEY, 0x08, 0x4A), mem(1, hi.M_PARENT, 0x0C, 0x4A),
            mem(2, ANON, 0x00, 0x07), mem(3, hi.M_COMPONENTS, 0x10, 0x5C, flags=2)]),
        MAPHOLD: pd.PsoStructDef(MAPHOLD, 0, 0, 0x18, 0, [
            mem(0, ANON, 0x00, 0x4D), mem(1, ANON, 0x00, 0x05, ref=ENTRY),
            mem(2, H_MAP, 0x08, 0x75, ref=(1 << 16) | 0)]),
        ENTRY: pd.PsoStructDef(ENTRY, 0, 0, 8, 0, [mem(0, H_KEY, 0x00, 0x4D), mem(1, H_BONE, 0x04, 0x4D)]),
        GROUP: pd.PsoStructDef(GROUP, 0, 0, 16 + 16 * 8, 0, [
            mem(0, ANON, 0, 0x11), mem(1, ANON, 0, 0x11), mem(2, ANON, 0x10, 0x05, ref=ENTRY),
            mem(3, 0x12345678, 0x10, 0x53, flags=2, ref=16)]),
    }
    grp = bytearray(16 + 16 * 8)
    grp[0:16] = bytes([0x80] * 16)
    for slot, (k, v) in ((3, ("wheel_lf", "hub_lf")), (9, ("wheel_rf", "hub_rf"))):
        grp[slot] = 0x11
        struct.pack_into("<II", grp, 16 + slot * 8, hr.joaat_lower(k), hr.joaat_lower(v))
    hold = bytearray(0x18)
    struct.pack_into("<IIQ", hold, 0x08, 1, 2, sid(4, 0))
    ptrs = struct.pack("<Q", sid(3, 0))
    rec = bytearray(72)
    struct.pack_into("<II", rec, 8, hr.joaat_lower("car"), 0)
    struct.pack_into("<IIQ", rec, 0x10, 1, 1, sid(2, 0))
    blocks = {1: pd.PsoBlock(1, hi.RECORD_STRUCT, 72, bytes(rec)), 2: pd.PsoBlock(2, PTR_ARRAY, 8, ptrs),
              3: pd.PsoBlock(3, MAPHOLD, 0x18, bytes(hold)), 4: pd.PsoBlock(4, GROUP, len(grp), bytes(grp))}
    fa, ra = hr.joaat_lit("FrontAxle"), hr.joaat_lit("RearAxle")
    enums = {ENUM_AXLES: pd.PsoEnumDef(ENUM_AXLES, 0, [(0, fa), (2, ra)], {0: fa, 2: ra})}
    return pd.PsoFile(
        total_size=0, sections=[], lrsc_magic="LRSC", lrsc_version=0, root_id=0,
        num_structs=len(structs), num_enums=1, num_blocks=len(blocks), lrsc_reserved_u16=0,
        chks_total_size=0, chks_checksum=0, chks_tag="", structs=structs,
        struct_list=list(structs.values()), enums=enums, enum_list=list(enums.values()), blocks=blocks,
        namespaces=[], guids=[])


class TestT052Helpers(unittest.TestCase):
    def test_joaat_inverse_roundtrip(self) -> None:
        for s in ("fTractionCurveMax", "", "HubBone", "x"):
            h = hi.joaat_feed(0, s)
            self.assertEqual(hi.joaat_final(h), hr.joaat_lit(s))
            self.assertEqual(hi.joaat_unfinal(hi.joaat_final(h)), h)
        mid = hi.joaat_feed(0, "fTraction")
        self.assertEqual(hi.joaat_unfeed(hi.joaat_feed(mid, "CurveMax"), "CurveMax"), mid)

    def test_probe_names_forward_and_backward(self) -> None:
        words = ["Traction", "Curve", "Max", "Min", "Lateral"]
        t1, t2 = hr.joaat_lit("fTractionCurveMax"), hr.joaat_lit("bLateral")
        targets = {t1: {"f"}, t2: {"b"}}
        for back in (0, 1, 2):
            hits, st = hi.probe_names(targets, words, depth=3, back=back)
            self.assertIn("fTractionCurveMax", hits[t1], back)
            self.assertEqual(hits[t2], ["bLateral"])
            self.assertEqual(st["candidates"], 2 * (5 + 25 + 125))
        hits, _ = hi.probe_names({t1: {"b"}}, words, depth=3)  # prefix not allowed for this target
        self.assertNotIn(t1, hits)
        hits, _ = hi.probe_names({t1: {"f"}}, words, depth=2)  # too shallow
        self.assertNotIn(t1, hits)
        hits, _ = hi.probe_names({t1: {"f"}}, [], depth=1, exact=["fTractionCurveMax"])
        self.assertEqual(hits[t1], ["fTractionCurveMax"])
        lo = hr.joaat_lit("modelName")
        self.assertNotIn(lo, hi.probe_names({lo: {""}}, ["Model", "Name"], depth=2)[0])
        self.assertIn(lo, hi.probe_names({lo: {""}}, ["Model", "Name"], depth=2, lower_first=True)[0])

    def test_type_class_and_tokens(self) -> None:
        self.assertEqual(hi.type_class(0x21), "float")
        self.assertEqual(hi.type_class(0x65), "bitset")
        self.assertEqual(hi.type_class(0x52), "array")
        self.assertEqual(hi.camel_tokens("fClutchChangeRateScaleUpShift"),
                         ["Clutch", "Change", "Rate", "Scale", "Up", "Shift"])
        self.assertEqual(hi.camel_tokens("vecCentreOfMassOffset"), ["Centre", "Of", "Mass", "Offset"])
        self.assertEqual(hi.camel_tokens("ABSBias"), ["ABS", "Bias"])
        self.assertEqual(hi.phrase_vocab(["fDriveMaxFlatVel"], 2),
                         ["Drive", "DriveMax", "Max", "MaxFlat", "Flat", "FlatVel", "Vel"])
        self.assertEqual(hi._star("WheelTyreData[12].TyreName"), "WheelTyreData[*].TyreName")

    def test_spearman(self) -> None:
        self.assertEqual(hi.average_ranks([10.0, 20.0, 20.0, 5.0]), [2.0, 3.5, 3.5, 1.0])
        self.assertAlmostEqual(hi.spearman([1, 2, 3, 4], [10, 20, 30, 400]), 1.0)
        self.assertAlmostEqual(hi.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertIsNone(hi.spearman([1, 1, 1], [1, 2, 3]))
        self.assertIsNone(hi.spearman([1, 2], [1, 2]))
        rows = hi.correlate_table({1: 1.0, 2: 2.0, 3: 3.0, 4: 9.0},
                                  {1: {"m": 3.0}, 2: {"m": 2.0}, 3: {"m": 1.0}, 9: {"m": 0.0}}, ["m", "x"])
        self.assertEqual(rows[0]["n"], 3)
        self.assertAlmostEqual(rows[0]["spearman"], -1.0)
        self.assertEqual(rows[1]["n"], 0)

    def test_map_flattening(self) -> None:
        pso = build_map_pso()
        cat = hi.Catalog(pso)
        namer = hi.Namer({}, None)
        leaves = hi.flatten_component(cat, cat.records[0].components[0])
        self.assertEqual(len(leaves), 4)
        self.assertTrue(all(lf.abs_offset is None for lf in leaves))
        self.assertEqual(hi.leaf_label(namer, leaves[0], pso), f"0x{H_MAP:08X}[0].0x{H_KEY:08X}")
        bones = sorted(lf.value["hash32"] for lf in leaves if lf.member.name_hash == H_BONE)
        self.assertEqual(bones, sorted(pd.h32(hr.joaat_lower(b)) for b in ("hub_lf", "hub_rf")))

    def test_layout_enums_validation(self) -> None:
        pso = build_map_pso()
        ek = f"0x{ENUM_AXLES:08X}"
        doc = {"format": 1, "component": "M", "struct_hash": f"0x{MAPHOLD:08X}", "fields": {},
               "enums": {ek: {"0": "FrontAxle", "2": "RearAxle"}}}
        self.assertEqual(hi.validate_layout(doc, pso=pso), [])
        doc["enums"][ek]["2"] = "BackAxle"
        self.assertEqual(len(hi.validate_layout(doc, pso=pso)), 1)
        self.assertEqual(hi.validate_layout(doc), [])  # offline: name/value check needs the schema
        doc["enums"][ek]["2"] = "RearAxle"
        n = hi.Namer({MAPHOLD: dict(doc, by_hash={}, by_offset={})}, None)
        self.assertEqual(n.enum_value_name(ENUM_AXLES, 0), "FrontAxle")
        self.assertIsNone(n.enum_value_name(ENUM_AXLES, 1))


class TestT052Cli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        write_layouts(self.tmp.name)
        self._orig = hi.load_pso
        self._orig_rat = hi.load_ratings
        hi.load_pso = lambda path, offset=hi.HANDLING_OFFSET: build_pso()
        hi.load_ratings = lambda path: {"car": {"fSpeedRating": 1.0}, "zion2": {"fSpeedRating": 3.0},
                                        "caddy": {"fSpeedRating": 0.5}, "notarecord": {"fSpeedRating": 9.0}}
        self.common = ["--no-resolver", "--layouts", self.tmp.name,
                       "--game-dir", str(REPO_ROOT / "__nonexistent_gta6_dir__")]

    def tearDown(self) -> None:
        hi.load_pso = self._orig
        hi.load_ratings = self._orig_rat
        self.tmp.cleanup()

    def run_main(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = hi.main(argv)
        return rc, buf.getvalue()

    def test_fields(self) -> None:
        rc, out = self.run_main(["fields", "--component", "BasePhysics", "--json"] + self.common)
        rows = {r["label"]: r for r in json.loads(out)}
        self.assertEqual(rows["fMass"]["lanes"]["value"]["count"], 3)
        self.assertEqual(rows["fMass"]["status"], "confirmed")
        self.assertAlmostEqual(rows["vecCentreOfMassOffset"]["lanes"]["y"]["max"], 0.1, places=6)
        rc, out = self.run_main(["fields", "--component", "BasePhysics"] + self.common)
        self.assertIn("schema members 4: confirmed 1, hypothesis 1, unknown 2", out)

    def test_bits(self) -> None:
        rc, out = self.run_main(["bits", "--field", f"BasePhysics.0x{H_FLAGS:08X}", "--json"] + self.common)
        res = json.loads(out)
        self.assertEqual(res["values"], 3)
        self.assertEqual({k: v["count"] for k, v in res["per_bit"].items()}, {"0": 1, "2": 1, "7": 1})

    def test_correlate(self) -> None:
        rc, out = self.run_main(["correlate", "--field", "BasePhysics.fMass", "--against", "fSpeedRating",
                                 "--json"] + self.common)
        res = json.loads(out)
        self.assertEqual(res["summary"]["joined_to_records"], 3)
        m = res["results"][0]["metrics"][0]
        self.assertEqual(m["n"], 3)
        self.assertAlmostEqual(m["spearman"], 1.0)  # mass 400/1000/1710 vs rating 0.5/1/3

    def test_probe(self) -> None:
        wf = os.path.join(self.tmp.name, "w.txt")
        with open(wf, "w", encoding="utf-8") as f:
            f.write("# test words\nGrip Scale\nMass\n")
        h = hr.joaat_lit("fGripScale")
        rc, out = self.run_main(["probe", "--hash-target", f"0x{h:08X}", "--no-builtin", "--words", wf,
                                 "--prefixes", "f", "--json"] + self.common)
        res = json.loads(out)
        self.assertEqual(res["hits"][0]["names"], ["fGripScale"])
        self.assertLess(res["stats"]["expected_chance_hits"], 1e-6)
        rc, out = self.run_main(["probe", "--component", "BasePhysics", "--include-named", "--no-builtin",
                                 "--words", wf, "--json"] + self.common)
        hits = {r["hash"]: r for r in json.loads(out)["hits"]}
        self.assertEqual(hits[f"0x{H_MASS:08X}"]["names"], ["fMass"])
        self.assertEqual(hits[f"0x{H_MASS:08X}"]["known"], "fMass")
        rc, out = self.run_main(["probe", "--component", "BasePhysics", "--no-builtin", "--words", wf,
                                 "--decoys", "5", "--json"] + self.common)
        self.assertEqual(json.loads(out)["stats"]["targets"], 5)

    def test_help_new_subcommands(self) -> None:
        env = os.environ.copy()
        env["GTA6_DIR"] = str(REPO_ROOT / "__nonexistent_gta6_dir__")
        for sub in (["fields"], ["bits"], ["probe"], ["correlate"]):
            with self.subTest(sub=sub):
                p = subprocess.run([sys.executable, "-B", str(TOOLS_DIR / "handling_inspect.py")] + sub + ["--help"],
                                   cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn("usage:", p.stdout.lower())


# ---------------------------------------------------------------------------
# T062: struct-name labels + aliases, element-index selector, stats --by-value, bits --records
# ---------------------------------------------------------------------------

OLD_LABELS = {  # every pre-T062 label used by doc commands -> struct hash (must keep resolving)
    "BasePhysics": 0xB4E0F8B0, "DrivetrainTraction": 0xEDF48412, "Transmission": 0x6FDD2F18,
    "EngineFluids": 0x88D3A1A3, "TopSpeed": 0x0DA11ED9, "Suspension": 0xBDAF2DC0, "Damage": 0x7475B8EA,
    "BikeHandling": 0x53C1E998, "AircraftHandling": 0xF162038F, "Differential": 0x041D94B8,
    "SuspensionHandlingData": 0xC746F5ED, "VerticalFlyingHandling": 0x6BBB5D79, "FlyingHandling": 0x6D59C63D,
    "TyreData": 0xCCF2259C, "WheelBoneSet": 0xEC2715CD, "WheelVisualBones": 0x1158AB6C,
    "SuspensionBoneEntry": 0x61BD2664, "PlaneParts": 0xCA68DF05, "PlanePartBone": 0xCF3E8BCC,
    "BendingPart": 0x2D747AC0,
}
NEW_LABELS = {
    0xB4E0F8B0: "ChassisHandlingData", 0xEDF48412: "WheelsHandlingData", 0x6FDD2F18: "DrivetrainHandlingData",
    0x88D3A1A3: "EngineHandlingData", 0x0DA11ED9: "WheelsDownforceHandlingData", 0xC746F5ED: "SuspensionHandlingData",
    0xBDAF2DC0: "SuspensionInfo", 0x7475B8EA: "VehicleDamageHandlingData", 0x53C1E998: "BikeHandlingData",
    0xF162038F: "FlyingHandlingData", 0x041D94B8: "VehicleDifferentialInfo", 0xCA68DF05: "PlaneParts",
    0x2D747AC0: "BendingPart",
}


def write_t062_layouts(d: str) -> None:
    """Same synthetic layouts as write_layouts, relabelled to struct names with the old labels as aliases."""
    docs = {
        "base_physics.json": {"format": 1, "component": "ChassisHandlingData", "aliases": ["BasePhysics"],
                              "label_status": "confirmed", "struct_hash": f"0x{BASE:08X}",
                              "fields": {f"0x{H_MASS:08X}": {"name": "fMass", "status": "confirmed"}}},
        "suspension.json": {"format": 1, "component": "SuspensionInfo", "aliases": ["Suspension"],
                            "label_status": "confirmed", "struct_hash": f"0x{SUSP:08X}",
                            "fields": {f"0x{H_RAISE:08X}": {"name": "fSuspensionRaise", "status": "confirmed"}}},
    }
    for fn, doc in docs.items():
        with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
            json.dump(doc, f)


def _key(name: str) -> str:
    return pd.h32(hr.joaat_lower(name))


class TestT062Labels(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        write_t062_layouts(self.tmp.name)
        self.namer = hi.Namer(hi.load_layouts(self.tmp.name), None)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_label_and_aliases(self) -> None:
        n = self.namer
        self.assertEqual(n.component_label(BASE), "ChassisHandlingData")
        for spec in ("ChassisHandlingData", "chassishandlingdata", "BasePhysics", "BASEPHYSICS", f"0x{BASE:08X}"):
            self.assertEqual(n.parse_component(spec), BASE, spec)
        self.assertEqual(n.parse_component("Suspension"), SUSP)
        self.assertEqual(n.component_aliases(BASE), ["BasePhysics"])
        self.assertEqual(n.component_label_status(BASE), "confirmed")  # joaat_lit('ChassisHandlingData') == BASE
        self.assertEqual(n.component_label_status(0x12345678), "unknown")  # bare hash
        n2 = hi.Namer({BASE: {"component": "BasePhysics", "by_hash": {}, "by_offset": {}}}, None)
        self.assertEqual(n2.component_label_status(BASE), "hypothesis")
        with self.assertRaises(SystemExit):
            n.parse_component("NoSuchLabel")

    def test_label_beats_alias_on_clash(self) -> None:
        lay = {1: {"component": "A", "aliases": ["B"]}, 2: {"component": "B", "aliases": []}}
        self.assertEqual(hi.Namer(lay, None).parse_component("B"), 2)

    def test_resolver_struct_names(self) -> None:
        db = hr.HashDatabase()
        db.load_standard_vocab()
        n = hi.Namer({}, db)
        boat = hr.joaat_lit("BoatHandlingData")
        self.assertEqual(boat, 0x7998E78D)
        self.assertEqual(n.component_label(boat), "BoatHandlingData")
        self.assertEqual(n.component_label_status(boat), "confirmed")
        n.struct_hashes = {boat}
        self.assertEqual(n.parse_component("BoatHandlingData"), boat)
        with self.assertRaises(SystemExit):
            n.parse_component("fMass")  # resolves, but is not a struct of the schema
        n.struct_hashes = set()
        with self.assertRaises(SystemExit):
            n.parse_component("BoatHandlingData")

    def test_validate_label_status_and_aliases(self) -> None:
        ok = {"format": 1, "component": "ChassisHandlingData", "struct_hash": f"0x{BASE:08X}",
              "label_status": "confirmed", "aliases": ["BasePhysics"], "fields": {}}
        self.assertEqual(hi.validate_layout(ok), [])
        self.assertEqual(len(hi.validate_layout(dict(ok, label_status="hypothesis"))), 1)  # matches -> confirmed
        self.assertEqual(len(hi.validate_layout(dict(ok, component="BasePhysics"))), 1)    # 'confirmed', no match
        self.assertEqual(hi.validate_layout(dict(ok, component="BasePhysics", label_status="hypothesis")), [])
        self.assertEqual(len(hi.validate_layout(dict(ok, label_status="maybe"))), 1)
        self.assertEqual(len(hi.validate_layout(dict(ok, aliases="BasePhysics"))), 1)

    def test_layouts_cmd_rejects_duplicate_alias(self) -> None:
        with open(os.path.join(self.tmp.name, "z_dup.json"), "w", encoding="utf-8") as f:
            json.dump({"format": 1, "component": "Other", "aliases": ["basephysics"], "struct_hash": "0x1",
                       "fields": {}}, f)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = hi.main(["layouts", "--offline", "--layouts", self.tmp.name])
        self.assertEqual(rc, 1)
        self.assertIn("already used by base_physics.json", buf.getvalue())

    def test_shipped_layouts_labels(self) -> None:
        lays = hi.load_layouts()
        n = hi.Namer(lays, None)
        for old, sh in OLD_LABELS.items():
            self.assertEqual(n.parse_component(old), sh, old)
        for sh, new in NEW_LABELS.items():
            self.assertEqual(n.component_label(sh), new)
            self.assertEqual(hr.joaat_lit(new), sh, new)
            self.assertEqual(lays[sh].get("label_status"), "confirmed", new)
        for sh, doc in lays.items():
            self.assertIn(doc.get("label_status"), ("confirmed", "hypothesis"), doc["_file"])
            self.assertEqual(doc["label_status"] == "confirmed", hr.joaat_lit(doc["component"]) == sh, doc["_file"])
            self.assertNotIn("WheelBones", [e.get("name") for e in doc["fields"].values()], doc["_file"])
        present = {p.name for p in (TOOLS_DIR / "handling_layouts").glob("*.json")}
        self.assertIn("suspension_handling_c746f5ed.json", present)
        self.assertNotIn("chassis_c746f5ed.json", present)
        self.assertNotEqual(hr.joaat_lit("WheelBones"), 0x3355ED14)  # why T052's name was dropped

    def test_element_index_selector(self) -> None:
        cat = hi.Catalog(build_pso())
        car = cat.find(hr.joaat_lower("car"))[0]
        base, susp = car.components

        def match(spec, comp):
            fs = hi.parse_field_spec(self.namer, spec)
            return [lf for lf in hi.flatten_component(cat, comp) if hi.leaf_matches(self.namer, cat.pso, lf, fs)]
        self.assertEqual([round(lf.value, 3) for lf in match("SuspensionInfo[1].fSuspensionRaise", susp)], [0.025])
        self.assertEqual([round(lf.value, 3) for lf in match("Suspension[0].fSuspensionRaise", susp)], [0.015])
        self.assertEqual([round(lf.value, 3) for lf in match(f"0x{SUSP:08X}[1].+0x08", susp)], [0.025])
        self.assertEqual(match("Suspension[2].fSuspensionRaise", susp), [])
        self.assertEqual(len(match("Suspension.fSuspensionRaise", susp)), 2)  # no index: all elements
        self.assertEqual(match("BasePhysics[0].fMass", base), [])           # top-level: no enclosing element
        self.assertEqual(hi.parse_field_spec(self.namer, "Suspension[3].fSuspensionRaise").elem, 3)
        self.assertIsNone(hi.parse_field_spec(self.namer, "Suspension.fSuspensionRaise").elem)
        with self.assertRaises(SystemExit):
            hi.parse_field_spec(self.namer, "Suspension[x].fSuspensionRaise")

    def test_element_index_in_map(self) -> None:
        pso = build_map_pso()
        cat = hi.Catalog(pso)
        leaves = hi.flatten_component(cat, cat.records[0].components[0])
        self.assertEqual([hi.leaf_element_index(lf) for lf in leaves], [0, 0, 1, 1])
        n = hi.Namer({}, None)
        fs = hi.parse_field_spec(n, f"0x{ENTRY:08X}[1].0x{H_BONE:08X}")
        m = [lf for lf in leaves if hi.leaf_matches(n, pso, lf, fs)]
        self.assertEqual([lf.value["hash32"] for lf in m], [_key("hub_rf")])

    def test_by_value_helpers(self) -> None:
        f32 = lambda x: struct.unpack("<f", struct.pack("<f", x))[0]  # noqa: E731
        self.assertEqual(hi.exact_num_str(f32(0.1), 0x21), "0.1")
        self.assertEqual(hi.exact_num_str(f32(1e-06), 0x21), "1e-06")
        self.assertEqual(hi.exact_num_str(f32(0.1234567), 0x21), "0.1234567")  # :g would print 0.123457
        self.assertEqual(hi.exact_num_str(7.0, 0x11), "7")
        a, b, c = (hi.Record(i, 100 + i, 0) for i in range(3))
        g = hi.by_value_groups([((0, 2.0, ""), "2", a), ((0, 1.0, ""), "1", b), ((0, 2.0, ""), "2", c),
                                ((0, 2.0, ""), "2", c), ((0, 3.0, ""), "3", a)])
        self.assertEqual([(x["value"], x["count"], [r.index for r in x["records"]]) for x in g],
                         [("2", 3, [0, 2]), ("1", 1, [1]), ("3", 1, [0])])


class TestT062Cli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        write_t062_layouts(self.tmp.name)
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

    def test_old_and_new_labels_same_output_except_label(self) -> None:
        rc_a, a = self.run_main(["stats", "--field", "BasePhysics.fMass", "--hist", "3"] + self.common)
        rc_b, b = self.run_main(["stats", "--field", "ChassisHandlingData.fMass", "--hist", "3"] + self.common)
        self.assertEqual((rc_a, rc_b), (0, 0))
        self.assertEqual(a.replace("BasePhysics.fMass", "ChassisHandlingData.fMass"), b)
        self.assertIn("component ChassisHandlingData", a)

    def test_stats_by_value(self) -> None:
        rc, out = self.run_main(["stats", "--field", "BasePhysics.fMass", "--by-value", "--json"] + self.common)
        bv = json.loads(out)["by_value"]
        self.assertEqual([(g["value"], g["count"], g["models"]) for g in bv],
                         [("400", 1, [_key("caddy")]), ("1000", 1, [_key("car")]), ("1710", 1, [_key("zion2")])])
        rc, out = self.run_main(["stats", "--field", "BasePhysics.fMass", "--by-value", "--json", "--inherit"]
                                + self.common)
        self.assertEqual(sum(g["count"] for g in json.loads(out)["by_value"]), 3)
        # vector without a lane: grouped by the whole value; with a lane: by that lane
        rc, out = self.run_main(["stats", "--field", f"BasePhysics.0x{H_VEC:08X}", "--by-value", "--json"]
                                + self.common)
        self.assertEqual(len(json.loads(out)["by_value"]), 3)
        rc, out = self.run_main(["stats", "--field", f"BasePhysics.0x{H_VEC:08X}.x", "--by-value", "--json"]
                                + self.common)
        self.assertEqual([(g["value"], g["count"]) for g in json.loads(out)["by_value"]], [("0", 3)])
        # bitset: raw words
        rc, out = self.run_main(["stats", "--field", f"BasePhysics.0x{H_FLAGS:08X}", "--by-value", "--json"]
                                + self.common)
        self.assertEqual(sorted(g["value"] for g in json.loads(out)["by_value"]),
                         ["0x00000000", "0x00000005", "0x00000080"])
        # array-held struct: one value per element; the element index narrows it to one per record
        rc, out = self.run_main(["stats", "--field", "SuspensionInfo.fSuspensionRaise", "--by-value", "--json",
                                 "--inherit"] + self.common)
        self.assertEqual(sum(g["count"] for g in json.loads(out)["by_value"]), 4)  # car + zion2, 2 elements each
        rc, out = self.run_main(["stats", "--field", "SuspensionInfo[1].fSuspensionRaise", "--by-value", "--json",
                                 "--inherit"] + self.common)
        res = json.loads(out)
        self.assertEqual(res["records"], 2)
        self.assertEqual([(g["value"], g["count"]) for g in res["by_value"]], [("0.025", 2)])
        self.assertIn(f"{_key('zion2')}<{_key('car')}", res["by_value"][0]["tags"])

    def test_stats_by_value_text_and_max_names(self) -> None:
        rc, out = self.run_main(["stats", "--field", "SuspensionInfo.fSuspensionRaise", "--by-value", "--inherit",
                                 "--max-names", "1", "--parents"] + self.common)
        self.assertEqual(rc, 0)
        self.assertIn("by value: 2 distinct", out)
        self.assertIn(f"0.015  x2  [{_key('car')}<-, ... (+1)]", out)

    def test_stats_carrying_lacking(self) -> None:
        rc, out = self.run_main(["stats", "--field", "BasePhysics.fMass", "--by-value", "--json",
                                 "--carrying", f"0x{SUSP_HOLDER:08X}"] + self.common)
        res = json.loads(out)
        self.assertEqual(res["records"], 2)  # car (own) + zion2 (via parent) carry the suspension holder
        self.assertEqual(sorted(g["value"] for g in res["by_value"]), ["1000", "1710"])
        rc, out = self.run_main(["stats", "--field", "BasePhysics.fMass", "--json",
                                 "--lacking", f"0x{SUSP_HOLDER:08X}"] + self.common)
        self.assertEqual(json.loads(out)["records"], 1)  # caddy
        rc, out = self.run_main(["stats", "--field", "BasePhysics.fMass", "--carrying", "BasePhysics",
                                 "--lacking", "BasePhysics"] + self.common)
        self.assertEqual(rc, 1)
        self.assertIn("no records carry", out)

    def test_bits_records(self) -> None:
        rc, out = self.run_main(["bits", "--field", f"BasePhysics.0x{H_FLAGS:08X}", "--records", "--json"]
                                + self.common)
        res = json.loads(out)
        self.assertEqual(res["nonzero"], 2)
        self.assertIsNone(res["enum_values"])  # the synthetic PSO has no enum
        z = f"{_key('zion2')}<{_key('car')}"
        self.assertEqual(res["per_bit"]["0"]["records"], [z])
        rc, out = self.run_main(["bits", "--field", f"BasePhysics.0x{H_FLAGS:08X}", "--records"] + self.common)
        self.assertIn("non-zero 2", out)
        self.assertIn("bit  1", out)  # unset bits are listed too
        self.assertIn(z, out)
        rc, out = self.run_main(["bits", "--field", f"BasePhysics.0x{H_FLAGS:08X}"] + self.common)
        self.assertNotIn("non-zero", out)  # default output unchanged
        self.assertNotIn("bit  1", out)

    def test_correlate_element_index(self) -> None:
        orig = hi.load_ratings
        hi.load_ratings = lambda path: {"car": {"fSpeedRating": 1.0}, "zion2": {"fSpeedRating": 3.0}}
        try:
            rc, out = self.run_main(["correlate", "--field", "Suspension[1].fSuspensionRaise", "--field",
                                     "Suspension.fSuspensionRaise", "--inherit", "--against", "fSpeedRating",
                                     "--json"] + self.common)
        finally:
            hi.load_ratings = orig
        r = json.loads(out)["results"]
        self.assertEqual((r[0]["label"], r[0]["records_with_field"], r[0]["extra_leaves_ignored"]),
                         (f"0x{H_ARR:08X}[1].fSuspensionRaise", 2, 0))
        self.assertEqual((r[1]["label"], r[1]["extra_leaves_ignored"]), (f"0x{H_ARR:08X}[0].fSuspensionRaise", 2))

    def test_components_json_label_status(self) -> None:
        rc, out = self.run_main(["components", "--json"] + self.common)
        rows = {r["struct_hash"]: r for r in json.loads(out)}
        self.assertEqual((rows[f"0x{BASE:08X}"]["label"], rows[f"0x{BASE:08X}"]["label_status"]),
                         ("ChassisHandlingData", "confirmed"))
        self.assertEqual(rows[f"0x{SUSP_HOLDER:08X}"]["label_status"], "unknown")  # no layout, no resolver

    def test_help_mentions_new_options(self) -> None:
        env = os.environ.copy()
        env["GTA6_DIR"] = str(REPO_ROOT / "__nonexistent_gta6_dir__")
        for sub, opts in ((["stats"], ("--by-value", "--carrying", "--lacking", "--max-names", "--parents")),
                          (["bits"], ("--records",))):
            p = subprocess.run([sys.executable, "-B", str(TOOLS_DIR / "handling_inspect.py")] + sub + ["--help"],
                               cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            for o in opts:
                self.assertIn(o, p.stdout)


if __name__ == "__main__":
    unittest.main()

