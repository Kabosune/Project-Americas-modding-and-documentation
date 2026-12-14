#!/usr/bin/env python3
"""Offline tests for the T067 tool changes (no game files needed; synthetic data only)."""

from __future__ import annotations

import io
import os
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from contextlib import redirect_stdout
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))

import doc_verify_rpf9 as dv  # noqa: E402
import pack_manifests as pm  # noqa: E402
import platform_meta as pmeta  # noqa: E402
import ps5_pkg_inspect as ps5  # noqa: E402
import ttpf_inspect as tt  # noqa: E402


def rpf9_header(u1=0x360, u2=0x340, u3=0x40, const_a=0x47A00, const_b=0x150, sub=0x10006, n=2,
                key=0xDA72573E, ver=0x90F01, r30=0x10) -> bytes:
    h = struct.pack("<4sIIIQIIIIII", b"9FPR", u1, u2, u3, 0x1122334455667788, const_a, const_b, sub, n, key, ver)
    h += struct.pack("<I", r30) + bytes(12)
    return h + bytes(0x20)


class TestRpf9Header(unittest.TestCase):
    def test_variant_filter(self):
        for ca, ok, ok4 in ((0x47A00, True, True), (0x57A00, True, False), (0x87A00, True, False),
                            (0x47000, False, False)):
            h = dv.parse_header(rpf9_header(const_a=ca))
            self.assertEqual(dv.is_rpf9_header(h), ok, hex(ca))
            self.assertEqual(dv.is_rpf9_header(h, v4_only=True), ok4, hex(ca))
        self.assertEqual(dv.header_variant(dv.parse_header(rpf9_header(const_a=0x67A00))), 6)

    def test_width_by_count(self):
        self.assertEqual(dv.width_by_count(254), 1)
        self.assertEqual(dv.width_by_count(255), 1)
        self.assertEqual(dv.width_by_count(256), 2)
        self.assertEqual(dv.width_by_count(70000), 4)

    def test_tsv_roundtrip(self):
        h = dv.parse_header(rpf9_header(const_a=0x57A00, n=2896, ver=0x90F02))
        row = dv.header_row("data.rpf", 0x1228E000, h)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "n.tsv")
            dv.write_tsv(p, [row], game_dir=os.path.join(td, "nogame"))
            back = dv.read_tsv(p)[0]
        self.assertEqual(back["offset"], 0x1228E000)
        self.assertEqual(back["variant"], 5)
        self.assertEqual(back["entry_count"], 2896)
        self.assertEqual(back["version_flags"], 0x90F02)

    def test_trailer_report(self):
        body = bytes(0x1000) + os.urandom(0x40)
        r = dv.trailer_report(io.BytesIO(body), len(body), 0x40)
        self.assertEqual(r["start"], 0x1000)
        self.assertEqual(r["align"], "4K")
        self.assertEqual(r["zero16"], 0)
        self.assertEqual(r["gap"], 0x1000)


class TestPackManifests(unittest.TestCase):
    SETUP = """<?xml version="1.0" encoding="UTF-8"?>
<SSetupData>
  <deviceName>story000_bvh</deviceName>
  <datFile>content.xml</datFile>
  <nameHash>story000_bvh</nameHash>
  <contentChangeSetGroups>
    <Item><NameHash>GROUP_DEFAULT</NameHash>
      <ContentChangeSets><Item>story000_environment_bvh</Item><Item>story000_terrain_bvh</Item></ContentChangeSets>
    </Item>
  </contentChangeSetGroups>
  <type>EXTRACONTENT_LEVEL_PACK</type>
  <order value="1" />
</SSetupData>"""

    def test_parse_setup(self):
        s = pm.parse_setup(self.SETUP)
        self.assertEqual(s["deviceName"], "story000_bvh")
        self.assertEqual(s["order"], "1")
        self.assertEqual(s["groups"], [("GROUP_DEFAULT", ["story000_environment_bvh", "story000_terrain_bvh"])])

    def test_contentdef_platform_attrs(self):
        t = ('<CDataFileMgr__ContentDef><includedXmlFiles>'
             '<Item platform="xbsx"><loadPath>$(root)/include/xbsx_corebvh_rpfs.meta</loadPath></Item>'
             '</includedXmlFiles></CDataFileMgr__ContentDef>')
        self.assertEqual(pm.parse_contentdef(t), [('platform="xbsx"', "$(root)/include/xbsx_corebvh_rpfs.meta")])

    def test_scan_stitches_64k_pieces(self):
        xml = ("<?xml version=\"1.0\"?>\n<CDataFileMgr__ContentChangeSetDef><changeSetName>big</changeSetName>"
               + "".join(f"<Item><filename>$(target)/f{i:05d}.rpf</filename></Item>" for i in range(3000))
               + "</CDataFileMgr__ContentChangeSetDef>").encode()
        pieces = [xml[i:i + 0x10000] for i in range(0, len(xml), 0x10000)]
        self.assertGreater(len(pieces), 1)
        blob = bytearray(bytes(0x100))
        for p in pieces:
            blob += zlib.compress(p, 9)
            blob += bytes((-len(blob)) % 16)
        with tempfile.TemporaryDirectory() as td:
            f = os.path.join(td, "x.rpf")
            with open(f, "wb") as w:
                w.write(blob)
            docs = pm.scan_archive(f, 1, 1, True)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0][3], len(xml))
        self.assertEqual(len(pm.parse_changeset(docs[0][2])["files"]), 3000)


class TestPs5Zip(unittest.TestCase):
    def test_trailing_zip_member(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            z.writestr("common/etc/pfsimage.xml", "<package-configuration><config/></package-configuration>")
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "t.pkg")
            with open(p, "wb") as w:
                w.write(b"\x7fFIH" + bytes(0x2000 - 4) + buf.getvalue())
            _eocd, start, members = ps5.zip_directory(p)
            self.assertEqual(start, 0x2000)
            self.assertEqual(members[0]["name"], "common/etc/pfsimage.xml")
            self.assertEqual(ps5.pfsimage(p).tag, "package-configuration")


class TestMisc(unittest.TestCase):
    def test_codec_names(self):
        self.assertEqual(tt.CODEC_NAMES[0x20], "ZLIB")
        self.assertEqual(tt.CODEC_NAMES[0x18], "BCPACK_BC6H")
        self.assertEqual(tt.CODEC_NAMES[0x00], "STORED")

    def test_fixed_file_info(self):
        blob = b"xx" + struct.pack("<6I", 0xFEEF04BD, 0x10000, (3 << 16) | 1, (5 << 16) | 0, 0x10002, 0)
        self.assertEqual(pmeta.fixed_file_info(blob), "file 3.1.5.0 / product 1.2.0.0")

    def test_bink_counts(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "b.dll")
            with open(p, "wb") as w:
                w.write(b"..KB2n..KB2n..BIKi..")
            out = io.StringIO()
            with redirect_stdout(out):
                pmeta.main(["--game-dir", td, "bink", p])
        self.assertIn("KB2n 2", out.getvalue())
        self.assertIn("BIKi 1", out.getvalue())


if __name__ == "__main__":
    unittest.main()
