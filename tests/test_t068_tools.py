#!/usr/bin/env python3
"""Offline tests for the T068 tools (no game files needed; synthetic data only)."""

from __future__ import annotations

import os
import random
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))

import av_census as av  # noqa: E402
import bvh_packs as bp  # noqa: E402
import pack_manifests as pm  # noqa: E402
import rpf9_blob_map as bm  # noqa: E402
import ttpf_inspect as tt  # noqa: E402


def rpf9(u1=0x80, u2=0x50, u3=0x40, n=2, key=0xC0A92754, ver=0x90F01) -> bytes:
    h = struct.pack("<4sIIIQIIIIII", b"9FPR", u1, u2, u3, 0x1122334455667788, 0x47A00, 0x150, 0x10004, n, key, ver)
    return h + struct.pack("<I", 0x10) + bytes(12)


def put(buf: bytearray, off: int, data: bytes) -> None:
    buf[off:off + len(data)] = data


class TestBlobMap(unittest.TestCase):
    def setUp(self):
        rnd = random.Random(68)
        self.trailer = bytes(rnd.randrange(1, 256) for _ in range(0x40))
        xml = b'<?xml version="1.0"?>\n<SSetupData>' + b"<x>pack</x>" * 200 + b"</SSetupData>"
        self.z = zlib.compress(xml)
        buf = bytearray(0x5040)
        put(buf, 0, rpf9(n=2))
        put(buf, 0x1000, self.z)                    # root-level zlib manifest
        put(buf, 0x2000, rpf9(n=1))                 # nested archive
        put(buf, 0x3000, zlib.compress(b"\x01\x02" * 3000))  # nested payload
        put(buf, 0x4000, self.trailer)              # nested EOF trailer (exactly u3 bytes)
        put(buf, 0x5000, self.trailer)              # root trailer (outside the walk limit)
        self.td = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.td.name, "synthetic.rpf")
        with open(self.path, "wb") as f:
            f.write(buf)

    def tearDown(self):
        self.td.cleanup()

    def test_is_rpf9(self):
        self.assertIsNotNone(bm.is_rpf9(rpf9()))
        self.assertIsNone(bm.is_rpf9(rpf9(u1=0x84)))
        self.assertIsNone(bm.is_rpf9(b"XXXX" + rpf9()[4:]))

    def test_walk(self):
        src = bm.Src(self.path)
        try:
            h = bm.is_rpf9(src.read(0, 0x40))
            w = bm.Walker(src)
            root = w.walk_archive(0, h, src.size - h["u3"], 0, -1)
            kinds = [p.kind for p in root.parts]
            self.assertEqual(kinds, ["zlib", "nested"])
            self.assertEqual(root.parts[0].tag, "xml:SSetupData")
            self.assertEqual(root.parts[0].length, len(self.z))
            child = w.archives[1]
            self.assertEqual(child.end_how, "exact")
            self.assertEqual(child.end, 0x4040)
            self.assertEqual([p.kind for p in child.parts], ["zlib", "trailer"])
            g = bm.group_items(root.parts)
            self.assertEqual(len(g["G1 parts"]), 2)
        finally:
            src.f.close()

    def test_zbad_probe(self):
        good = zlib.compress(b"hello world " * 100)
        r = bm.zbad_probe(good)
        self.assertEqual(r["status"], "eof")
        self.assertTrue(r["adler_ok"])
        self.assertEqual(r["out"], 1200)
        bad = bytearray(good)
        bad[-1] ^= 0xFF                                  # break the Adler-32 only
        self.assertFalse(bm.zbad_probe(bytes(bad))["adler_ok"])
        r = bm.zbad_probe(b"\x78\x9c" + b"\xff" * 64)    # invalid block type
        self.assertEqual(r["status"], "error")

    def test_looks_random(self):
        self.assertTrue(bm.looks_random(random.Random(1).randbytes(4096)))
        self.assertFalse(bm.looks_random(b"abcd" * 1024))


def write_xml(d: str, name: str, body: str) -> None:
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        f.write(body)


def ccs(i: str, files, flags="Default", item_flags="Persistent") -> str:
    items = "".join(f"<Item><filename>{f}</filename><fileType>RPF_FILE</fileType><flags>{item_flags}</flags></Item>"
                    for f in files)
    return (f"<CDataFileMgr__ContentChangeSetDef><id>{i}</id><fileList>{items}</fileList>"
            f"<flags>{flags}</flags></CDataFileMgr__ContentChangeSetDef>")


def setup(device: str, groups) -> str:
    g = "".join(f"<Item><NameHash>{n}</NameHash><ContentChangeSets>"
                + "".join(f"<Item>{i}</Item>" for i in ids) + "</ContentChangeSets></Item>" for n, ids in groups)
    return f"<SSetupData><deviceName>{device}</deviceName><contentChangeSetGroups>{g}</contentChangeSetGroups></SSetupData>"


class TestPackManifests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        d = self.d = self.td.name
        write_xml(d, "common.rpf__0__ccs.xml", ccs("core_terrain", [
            "platform:/levels/americas/map/terrain/n01_e01.rpf",
            "platform:/levels/americas/map/terrain/n01_e01_metadata.rpf",
            "platform:/levels/americas/map/terrain/n01_e02.rpf"]))
        write_xml(d, "common.rpf__1__ccs.xml", ccs("core_vfx", ["common:/data/effects/ptfx/fxlists.rpf"]))
        write_xml(d, "story.rpf__0__setup.xml", setup("story", [("GROUP_DEFAULT", ["story_vfx", "story_terrain"]),
                                                               ("GROUP_GAMEMODE_STORY000", ["story_script"])]))
        write_xml(d, "story.rpf__1__ccs.xml", ccs("story_vfx", ["$(target)/data/effects/ptfx/fxlists.rpf"]))
        write_xml(d, "story.rpf__2__ccs.xml", ccs("story_terrain", ["$(target)/levels/americas/map/terrain/s09_w13.rpf"],
                                                  flags="MapChange"))
        write_xml(d, "story.rpf__3__ccs.xml", ccs("story_script", ["$(target)/script.rpf"],
                                                  item_flags="Persistent ScriptRPF NoFileReplacement"))
        write_xml(d, "bvh.rpf__0__setup.xml", setup("bvhpack", [("GROUP_BVH_RPFS", ["bvh_rpfs"])]))
        bvh = ccs("bvh_rpfs", ["$(target)/levels/americas/map/terrain/n01_e01_bvh.rpf",
                               "$(target)/levels/americas/props/odd.rpf"], flags="")
        write_xml(d, "bvh.rpf__1__ccs.xml", bvh)
        write_xml(d, "bvh.rpf__2__ccs.xml", bvh)    # identical copy
        write_xml(d, "bvh.rpf__3__ccs.xml", "<CDataFileMgr__ContentChangeSetDef><id>cut</id><fileList>"
                  "<Item><filename>$(target)/a.rpf</filename></Item></fileList><flags>MapChange</flags>")  # truncated

    def tearDown(self):
        self.td.cleanup()

    def test_norm_path(self):
        self.assertEqual(pm.norm_path("$(target)/Levels\\A.rpf"), "levels/a.rpf")
        self.assertEqual(pm.norm_path("commoncrc:/data/x"), "data/x")

    def test_load_dump_truncated(self):
        dd = pm.load_dump(self.d)
        self.assertIn("cut", dd["ccs"])
        self.assertEqual(dd["ccs"]["cut"][1].findtext("flags"), "MapChange")
        self.assertEqual(dd["copies"]["bvh_rpfs"], 2)
        with self.assertRaises(SystemExit):
            pm.load_dump(os.path.join(self.d, "missing"))

    def test_classify(self):
        r = pm.classify_dump(self.d)
        self.assertEqual((r["setups"], r["declared"], r["found"]), (2, 4, 4))
        self.assertEqual(r["copies"], {"bvh_rpfs": 2})
        self.assertEqual(r["top_flags"]["MapChange"], 1)
        self.assertEqual(r["item_flags"]["Persistent ScriptRPF NoFileReplacement"], 1)
        self.assertEqual(r["groups"]["GROUP_GAMEMODE_STORY000"], 1)
        self.assertEqual(r["files"], 5)

    def test_overlap(self):
        r = pm.overlap_dump(self.d)
        self.assertEqual(r["base"], 4)
        rows = {x["id"]: x for x in r["rows"]}
        self.assertEqual(rows["story_vfx"]["exact"], ["data/effects/ptfx/fxlists.rpf"])
        self.assertEqual(rows["story_terrain"]["exact"] + rows["story_terrain"]["stem"], [])
        self.assertTrue(rows["story_terrain"]["mapchange"])
        self.assertEqual(rows["bvh_rpfs"]["stem"], ["levels/americas/map/terrain/n01_e01_bvh.rpf"])

    def test_bvh_mirror(self):
        r = pm.bvh_mirror_dump(self.d)
        lst = {x["id"]: x for x in r["lists"]}
        self.assertEqual(lst["bvh_rpfs"]["with_twin"], 1)
        self.assertEqual(lst["bvh_rpfs"]["non_bvh_names"], ["levels/americas/props/odd.rpf"])
        geo = {x["id"]: x for x in r["geometry"]}
        self.assertEqual(geo["core_terrain"]["geometry"], 2)        # _metadata skipped
        self.assertEqual(geo["core_terrain"]["missing"], ["levels/americas/map/terrain/n01_e02.rpf"])


class TestAvCensus(unittest.TestCase):
    def bink(self, nf=3, nat=1, extra=4):
        hdr_len = 44 + extra + 12 * nat + 4 * (nf + 1)
        frames = [hdr_len | 1] + [hdr_len + 100 * k for k in range(1, nf)] + [hdr_len + 100 * nf]
        total = frames[-1]
        head = b"KB2j" + struct.pack("<10I", total - 8, nf, 100, nf, 1280, 720, 30, 1, 0, nat)
        tail = bytes(extra) if not extra else struct.pack("<I", 0x0005E987)
        tail += struct.pack("<I", 0) * nat + struct.pack("<HH", 48000, 0x2000) * nat + struct.pack("<I", 0) * nat
        tail += struct.pack(f"<{nf + 1}I", *frames)
        return head, tail, total

    def test_parse_bink2(self):
        head, tail, total = self.bink()
        r = av.parse_bink2(head, tail, 0, total)
        self.assertEqual(r["extra_len"], 4)
        self.assertEqual(r["extra"], "0x0005E987")
        self.assertEqual(r["tracks"][0]["sample_rate"], 48000)
        self.assertEqual(r["tracks"][0]["channels"], 2)
        self.assertEqual(r["keyframes"], 1)
        self.assertTrue(r["index_ok"])
        self.assertAlmostEqual(r["duration_s"], 0.1)
        head0, tail0, total0 = self.bink(extra=0)
        self.assertEqual(av.parse_bink2(head0, tail0, 0, total0)["extra_len"], 0)
        self.assertIsNone(av.parse_bink2(b"BIKi" + head[4:], tail, 0, total))

    def test_read_zlib_list(self):
        a = (b"x" * 63 + b"\n") * 1024
        b = b"tail\0last\n"
        blob = zlib.compress(a) + bytes(16) + zlib.compress(b) + bytes(32)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "l.bin")
            with open(p, "wb") as f:
                f.write(b"junk" + blob)
            data, pieces = av.read_zlib_list(p, 4)
        self.assertEqual(pieces, 2)
        self.assertEqual(data, a + b)
        lines = av.list_lines(data)
        self.assertEqual(lines[-2:], ["tail", "last"])


class TestBvhPacks(unittest.TestCase):
    def row(self, off, n, w=1, key=0xC0A92754):
        u2 = 0x150
        return {"offset": off, "entry_count": n, "version_flags": 0x90F00 | w, "u1": u2 + (n * (8 + w) + 15) // 16 * 16,
                "u2": u2, "variant": 4, "key_id": key, "sub_flags": 0x10004}

    def test_rules(self):
        r = self.row(0x1000, 64)
        self.assertTrue(bp.u1_u2_ok(r))
        r["u1"] += 16
        self.assertFalse(bp.u1_u2_ok(r))

    def test_nested_stats(self):
        rows = [self.row(0x3000, 300, w=2), self.row(0x1000, 64), self.row(0x2010, 1, key=0xDA72573E)]
        s = bp.nested_stats(rows)
        self.assertEqual(s["n"], 3)
        self.assertEqual((s["width_rule"], s["u1u2_rule"], s["align4k"]), (3, 3, 2))
        self.assertEqual((s["entries_total"], s["one_entry"], s["eq64"]), (365, 1, 1))
        self.assertEqual((s["extent_min"], s["extent_max"]), (0xFF0, 0x1010))
        self.assertEqual(s["non4k"], [(0x2010, 1, "0xDA72573E")])

    def test_is_cell(self):
        self.assertTrue(bp.is_cell(64.0, 64.0))
        self.assertFalse(bp.is_cell(2048.0, 2048.0))


class TestTtpfNames(unittest.TestCase):
    def test_name_kind(self):
        self.assertTrue(tt.name_kind("s09_w13_nm").startswith("terrain"))
        self.assertTrue(tt.name_kind("prop_bench_01").startswith("prop"))
        self.assertTrue(tt.name_kind("REGION_VICE").startswith("UI"))
        self.assertEqual(tt.name_kind("zzz"), "other")


class TestHelp(unittest.TestCase):
    def test_help_runs(self):
        import subprocess
        for tool in ("rpf9_blob_map", "av_census", "bvh_packs"):
            r = subprocess.run([sys.executable, "-B", str(TOOLS / f"{tool}.py"), "--help"],
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, tool + r.stderr)


if __name__ == "__main__":
    unittest.main()
