#!/usr/bin/env python3
"""
Offline unit tests for tools/vehicle_frag_analyzer.py load_handling_catalog (T059).

Builds a tiny synthetic handling PSO in memory (pso_decode dataclasses, no game files)
whose component structs put decoy values at the old hard-coded offsets, so the test
fails if the analyzer reads by offset instead of by schema member name hash:
TopSpeed has an unnamed member 0x8BAEDE6C at +0x08 (0.43) and fMaxSpeed at +0x1C (85).

Run: python -B -m unittest tests.test_vehicle_frag_analyzer
"""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import hash_resolver as hr  # noqa: E402
import handling_inspect as hi  # noqa: E402
import pso_decode as pd  # noqa: E402
import vehicle_frag_analyzer as vfa  # noqa: E402

BASE = 0xB4E0F8B0
TOP = 0x0DA11ED9
TRANS = 0x6FDD2F18  # layout label "Transmission" (legacy analyzer label "CarDynamics")
HOLDER = 0xC746F5ED  # no layout -> legacy label "ChassisFlags"
UNKNOWN = 0x12345678
PTR_ARRAY = 0x0000ABCD
ANON = pd.ANON_MEMBER_HASH


def sid(block_id: int, offset: int) -> int:
    return block_id | (offset << 20)


def mem(i, h, off, t, flags=0):
    return pd.PsoMemberDef(i, h, off, t, 0, flags, 0)


def build_pso() -> pd.PsoFile:
    L = hr.joaat_lit
    structs = {
        hi.RECORD_STRUCT: pd.PsoStructDef(hi.RECORD_STRUCT, 0, 0, 72, 0, [
            mem(0, hi.M_KEY, 0x08, 0x4A), mem(1, hi.M_PARENT, 0x0C, 0x4A),
            mem(2, ANON, 0x00, 0x07), mem(3, hi.M_COMPONENTS, 0x10, 0x5C, flags=2)]),
        # BasePhysics with members deliberately NOT at the shipped offsets (+0x08/+0x20/+0x30/+0xA0)
        BASE: pd.PsoStructDef(BASE, 0, 0, 0x50, 0, [
            mem(0, 0x0BADF00D, 0x08, 0x21), mem(1, L("fMass"), 0x0C, 0x21),
            mem(2, L("CentreOfMassOffset"), 0x10, 0x33), mem(3, L("InertiaMultiplier"), 0x20, 0x33),
            mem(4, L("Flags"), 0x30, 0x65, flags=8), mem(5, L("fInitialDragCoeff"), 0x34, 0x21)]),
        TOP: pd.PsoStructDef(TOP, 0, 0, 0x28, 0, [
            mem(0, 0x8BAEDE6C, 0x08, 0x21), mem(1, L("fMaxSpeed"), 0x1C, 0x21)]),
        TRANS: pd.PsoStructDef(TRANS, 0, 0, 0x10, 0, [mem(0, 0x01010101, 0x08, 0x21)]),
        HOLDER: pd.PsoStructDef(HOLDER, 0, 0, 0x10, 0, [mem(0, 0x02020202, 0x08, 0x21)]),
        UNKNOWN: pd.PsoStructDef(UNKNOWN, 0, 0, 0x10, 0, [mem(0, 0x03030303, 0x08, 0x21)]),
    }

    def base_comp(mass, com, inertia, flags, drag):
        b = bytearray(0x50)
        struct.pack_into("<f", b, 0x08, -1.0)  # decoy at the old fMass offset
        struct.pack_into("<f", b, 0x0C, mass)
        struct.pack_into("<4f", b, 0x10, *com, 0.0)
        struct.pack_into("<4f", b, 0x20, *inertia, 0.0)
        struct.pack_into("<I", b, 0x30, flags)
        struct.pack_into("<f", b, 0x34, drag)
        return bytes(b)

    def top_comp(decoy, vmax):
        b = bytearray(0x28)
        struct.pack_into("<f", b, 0x08, decoy)
        struct.pack_into("<f", b, 0x1C, vmax)
        return bytes(b)

    blk3 = (base_comp(1710.0, (0, 0.015, 0.165), (1.0, 1.24, 1.54), 0x5, 0.00051)
            + base_comp(400.0, (0, -0.18, 0.23), (1.48, 1.72, 1.68), 0x0, 0.00065)
            + base_comp(999.0, (0, 0, 0), (1, 1, 1), 0x0, 0.0))
    blk4 = top_comp(0.43, 85.0)
    blk5 = bytes(0x10)  # TRANS
    blk6 = bytes(0x10)  # HOLDER
    blk7 = bytes(0x10)  # UNKNOWN
    # pointer arrays: zion2 [base0, trans, holder, top, null], caddy [base1, unknown], dup [base2]
    ptrs = [sid(3, 0x00), sid(5, 0), sid(6, 0), sid(4, 0), 0, sid(3, 0x50), sid(7, 0), sid(3, 0xA0)]
    blk2 = b"".join(struct.pack("<Q", p) for p in ptrs)
    rows = [("zion2", "car", 5, 0), ("caddy", None, 2, 40), ("caddy", None, 1, 56)]  # caddy twice
    recs = bytearray(72 * len(rows))
    for i, (name, parent, cnt, off) in enumerate(rows):
        struct.pack_into("<II", recs, i * 72 + 8, hr.joaat_lower(name), hr.joaat_lower(parent) if parent else 0)
        struct.pack_into("<IIQ", recs, i * 72 + 0x10, cnt, cnt, sid(2, off))
    blocks = {
        1: pd.PsoBlock(1, hi.RECORD_STRUCT, len(recs), bytes(recs)),
        2: pd.PsoBlock(2, PTR_ARRAY, len(blk2), blk2),
        3: pd.PsoBlock(3, BASE, len(blk3), blk3),
        4: pd.PsoBlock(4, TOP, len(blk4), blk4),
        5: pd.PsoBlock(5, TRANS, len(blk5), blk5),
        6: pd.PsoBlock(6, HOLDER, len(blk6), blk6),
        7: pd.PsoBlock(7, UNKNOWN, len(blk7), blk7),
    }
    return pd.PsoFile(
        total_size=0, sections=[], lrsc_magic="LRSC", lrsc_version=0, root_id=0,
        num_structs=len(structs), num_enums=0, num_blocks=len(blocks), lrsc_reserved_u16=0,
        chks_total_size=0, chks_checksum=0, chks_tag="", structs=structs,
        struct_list=list(structs.values()), enums={}, enum_list=[], blocks=blocks,
        namespaces=[], guids=[])


class TestLoadHandlingCatalog(unittest.TestCase):
    def setUp(self) -> None:
        with mock.patch.object(hi, "load_pso", return_value=build_pso()) as lp:
            self.db = vfa.load_handling_catalog("unused.rpf")
            lp.assert_called_once_with("unused.rpf", hi.HANDLING_OFFSET)

    def test_keys_and_duplicate_last_wins(self) -> None:
        self.assertEqual(set(self.db), {hr.joaat_lower("zion2"), hr.joaat_lower("caddy")})
        caddy = self.db[hr.joaat_lower("caddy")]
        self.assertEqual(caddy["num_components"], 1)
        self.assertAlmostEqual(caddy["fMass"], 999.0)

    def test_fields_by_name_hash(self) -> None:
        z = self.db[hr.joaat_lower("zion2")]
        self.assertEqual(z["parent_hash"], hr.joaat_lower("car"))
        self.assertAlmostEqual(z["fMass"], 1710.0)
        self.assertAlmostEqual(z["fInitialDragCoeff"], 0.00051, places=6)
        self.assertEqual(z["CentreOfMassOffset"], [0.0, 0.015, 0.165])
        self.assertEqual(z["InertiaMultiplier"], [1.0, 1.24, 1.54])
        self.assertEqual(z["base_flags"], 0x5)
        self.assertAlmostEqual(z["fMaxSpeed"], 85.0)  # +0x1C, not the 0.43 at +0x08
        self.assertNotIn("vecCentreOfMassOffset", z)

    def test_component_labels(self) -> None:
        z = self.db[hr.joaat_lower("zion2")]
        self.assertEqual(z["num_components"], 4)  # null pointer skipped
        self.assertEqual(z["components"], ["ChassisHandlingData", "DrivetrainHandlingData", "SuspensionHandlingData",
                                          "WheelsDownforceHandlingData"])  # layout label (T062: struct names) wins over the legacy vfa name

    def test_missing_members_and_components(self) -> None:
        cat = hi.Catalog(build_pso())
        rec = cat.find(hr.joaat_lower("caddy"))[0]  # first caddy record: [BasePhysics, unknown struct]
        self.assertEqual([vfa.handling_component_label(c.struct_hash, {}) for c in rec.components],
                         ["BasePhysics", "0x12345678"])
        self.assertEqual(vfa.read_component_fields(cat, rec.components[1]), {})  # no HANDLING_FIELDS entry
        base = vfa.read_component_fields(cat, rec.components[0])
        self.assertAlmostEqual(base["fMass"], 400.0)
        self.assertNotIn("fMaxSpeed", base)

    def test_member_absent_from_schema(self) -> None:
        pso = build_pso()
        sd = pso.structs[TOP]
        pso.structs[TOP] = pd.PsoStructDef(TOP, 0, 0, sd.size, 0, sd.members[:1])  # drop fMaxSpeed
        cat = hi.Catalog(pso)
        top = [c for c in cat.find(hr.joaat_lower("zion2"))[0].components if c.struct_hash == TOP][0]
        self.assertEqual(vfa.read_component_fields(cat, top), {})


if __name__ == "__main__":
    unittest.main()
