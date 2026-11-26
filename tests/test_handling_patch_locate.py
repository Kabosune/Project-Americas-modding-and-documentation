#!/usr/bin/env python3
"""
Offline unit tests for tools/handling_patch_locate.py (T056).

Serializes a tiny synthetic RAGE 9 PSO (PSIN / LSCH / LENM / LSNS / LGID / LRSC /
CHKS) holding three handling records ("car"; "zion2" with parent "car"; "kid" with parent
"zion2" and no components of its own) and a
BasePhysics-like component block, then checks the stream walker, the PSO offset
math, the locator, value encoding, checksum candidates and the copy scanner.
No game files are used; temporary files live in a TemporaryDirectory.

Run: python -B -m unittest tests.test_handling_patch_locate
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import handling_inspect as hi  # noqa: E402
import handling_patch_locate as hpl  # noqa: E402
import hash_resolver as hr  # noqa: E402
import pso_decode as pd  # noqa: E402

BASE = 0xB4E0F8B0
H_MASS = hr.joaat_lit("fMass")
H_VEC = 0x9044A6A6
PTRS = 0x00000007          # pointer-array block type (as in the real PSO)
ANON = pd.ANON_MEMBER_HASH


def sid(block_id: int, offset: int) -> int:
    return block_id | (offset << 20)


def sec(magic: bytes, payload: bytes) -> bytes:
    return magic + struct.pack(">I", 8 + len(payload)) + payload


def serialize(structs, blocks, root_id: int, checksum=None) -> bytes:
    """structs: [(hash, size, [(name_hash, offset, type, sub, flags, ref), ...])]; blocks: [(hash, bytes)]."""
    d = b"".join(struct.pack("<II", h, len(b)) + b"\xAA" * 8 for h, b in blocks) + b"p" * 8
    for _h, b in blocks:
        d += b + b"\0" * (hpl.align16(len(b)) - len(b))
    psin = sec(b"PSIN", d)
    lsch = b"".join(struct.pack("<IIQQIHH", h, 0, 0, 0xAAAAAAAAAAAAAAAA, sz, 0, len(m)) for h, sz, m in structs)
    lsch += b"".join(struct.pack("<IIBBHI", *mm) for _h, _sz, m in structs for mm in m)
    lrsc = bytearray(80)
    lrsc[0:4] = b"0DRP"
    struct.pack_into("<I", lrsc, 4, 122)
    struct.pack_into("<I", lrsc, 0x10, root_id)
    struct.pack_into("<HHHH", lrsc, 0x38, len(structs), 0, len(blocks), 0)
    body = psin + sec(b"LSCH", lsch) + sec(b"LENM", b"") + sec(b"LSNS", b"") + sec(b"LGID", b"") + sec(b"LRSC", bytes(lrsc))
    total = len(body) + 20
    ck = zlib.crc32(body) if checksum is None else checksum
    return body + b"CHKS" + struct.pack(">III", 20, total, ck) + b"zppp"


def build_raw(checksum=None) -> bytes:
    rec_members = [(hi.M_KEY, 0x08, 0x4A, 0, 0, 0), (hi.M_PARENT, 0x0C, 0x4A, 0, 0, 0),
                   (ANON, 0x00, 0x07, 0, 0, 0), (hi.M_COMPONENTS, 0x10, 0x5C, 0, 2, 0)]
    base_members = [(H_MASS, 0x08, 0x21, 0, 0, 0), (H_VEC, 0x10, 0x33, 0, 0, 0)]
    structs = [(hi.RECORD_STRUCT, 72, rec_members), (BASE, 0x20, base_members)]
    # block 1: records, block 2: pointer array, block 3: BasePhysics components
    comps = bytearray(0x40)
    struct.pack_into("<f", comps, 0x08, 1000.0)
    struct.pack_into("<4f", comps, 0x10, 0.0, 0.1, 0.2, 0.0)
    struct.pack_into("<f", comps, 0x28, 1710.0)
    struct.pack_into("<4f", comps, 0x30, 0.0, 0.015, 0.165, 0.0)
    ptrs = struct.pack("<QQ", sid(3, 0x00), sid(3, 0x20))
    recs = bytearray(72 * 3)
    for i, (name, parent, n) in enumerate([("car", None, 1), ("zion2", "car", 1), ("kid", "zion2", 0)]):
        struct.pack_into("<II", recs, i * 72 + 8, hr.joaat_lower(name), hr.joaat_lower(parent) if parent else 0)
        if n:
            struct.pack_into("<IIQ", recs, i * 72 + 0x10, n, n, sid(2, i * 8))
    blocks = [(hi.RECORD_STRUCT, bytes(recs)), (PTRS, ptrs), (BASE, bytes(comps))]
    return serialize(structs, blocks, 1, checksum)


def split_streams(raw: bytes, piece: int) -> bytes:
    """Compress raw in `piece`-sized independent zlib streams, each padded to 16 bytes."""
    out = b""
    for i in range(0, len(raw), piece):
        c = zlib.compress(raw[i:i + piece], 9)
        out += c + b"\0" * (hpl.align16(len(c)) - len(c))
    return out


def write_layout(d: str) -> None:
    doc = {"format": 1, "component": "BasePhysics", "struct_hash": f"0x{BASE:08X}",
           "fields": {f"0x{H_MASS:08X}": {"offset": "0x08", "name": "fMass", "type": "FLOAT", "status": "confirmed"}}}
    with open(os.path.join(d, "base_physics.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f)


class TestStreams(unittest.TestCase):
    def test_walk_streams_and_mapping(self) -> None:
        raw = bytes(range(256)) * 5  # 1280 bytes -> streams of 512, 512, 256
        blob = b"\x11" * 0x30 + split_streams(raw, 512) + b"\0" * 40 + b"\x99"
        streams, out = hpl.walk_streams(blob, 0x30, piece=512)
        self.assertEqual(out, raw)
        self.assertEqual([s.out_size for s in streams], [512, 512, 256])
        self.assertEqual([s.out_off for s in streams], [0, 512, 1024])
        self.assertEqual(streams[0].comp_off, 0)
        for a, b in zip(streams, streams[1:]):
            self.assertEqual(a.comp_off + a.slot, b.comp_off)
            self.assertEqual((0x30 + b.comp_off) % 16, 0)
        self.assertTrue(all(s.adler_ok and s.pad_zero for s in streams))
        self.assertEqual(hpl.stream_for(streams, 600).index, 1)
        self.assertEqual(hpl.stream_for(streams, 1279).index, 2)
        with self.assertRaises(ValueError):
            hpl.stream_for(streams, 1280)
        end = 0x30 + streams[-1].comp_off + streams[-1].comp_size
        n, nxt = hpl.zero_slack(blob, end)
        self.assertEqual(nxt, len(blob) - 1)
        self.assertEqual(n, len(blob) - 1 - end)

    def test_walk_streams_rejects_non_zlib(self) -> None:
        with self.assertRaises(ValueError):
            hpl.walk_streams(b"\0" * 64, 0)


class TestLocator(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = build_raw()
        self.pso = pd.parse_pso_bytes(self.raw)
        self.tmp = tempfile.TemporaryDirectory()
        write_layout(self.tmp.name)
        self.namer = hi.Namer(hi.load_layouts(self.tmp.name), None)
        self.loc = hpl.Locator(self.pso, self.raw, self.namer)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_block_offsets(self) -> None:
        offs = hpl.block_offsets(self.pso)
        self.assertEqual(offs[1], 8 + 3 * 16 + 8)
        for bid, off in offs.items():
            self.assertEqual(self.raw[off:off + self.pso.blocks[bid].size], self.pso.blocks[bid].data)

    def test_locate_scalar(self) -> None:
        rec = self.loc.cat.find(hr.joaat_lower("zion2"))[0]
        hits = self.loc.locate(rec, "BasePhysics.fMass", inherit=False)
        self.assertEqual(len(hits), 1)
        h = hits[0]
        self.assertEqual(h.pso_off, hpl.block_offsets(self.pso)[3] + 0x28)
        self.assertEqual(self.raw[h.pso_off:h.pso_off + h.size], struct.pack("<f", 1710.0))
        self.assertEqual(h.elem_index, 0)
        self.assertEqual(struct.unpack_from("<Q", self.raw, h.ptr_pso_off)[0], sid(3, 0x20))
        self.assertEqual(self.loc.record_pso_off(rec), hpl.block_offsets(self.pso)[1] + 72)
        own, via = self.loc.component_users(h.comp)
        self.assertEqual((own, via), ([1], [2]))  # "kid" has no BasePhysics and inherits zion2's

    def test_locate_vector_lane_and_inherit(self) -> None:
        car = self.loc.cat.find(hr.joaat_lower("car"))[0]
        h = self.loc.locate(car, f"BasePhysics.0x{H_VEC:08X}.z", inherit=False)[0]
        self.assertEqual(h.size, 4)
        self.assertAlmostEqual(struct.unpack_from("<f", self.raw, h.pso_off)[0], 0.2, places=6)
        car_comp = car.components[0]
        own, via = self.loc.component_users(car_comp)
        self.assertEqual(own, [0])
        self.assertEqual(via, [])  # zion2 has its own BasePhysics, so it does not inherit car's

    def test_storage_summary(self) -> None:
        s = hpl.storage_summary(self.loc.cat)
        self.assertEqual(s["record_size"], 72)
        self.assertEqual(s["records"], 3)
        self.assertEqual(s["handlingdata_elem_type"], "POINTER64")
        self.assertEqual(s["component_instances"], 2)
        self.assertEqual(s["instances_shared_by_2plus_records"], 0)
        self.assertEqual(s["pointer_array_blocks"], [2])

    def test_describe_maps_to_stream(self) -> None:
        blob = split_streams(self.raw, 256)
        streams, out = hpl.walk_streams(blob, 0, piece=256)
        self.assertEqual(out, self.raw)
        e = hpl.Entry("synthetic.rpf", 0, streams, self.raw, self.pso, 0, None)
        rec = self.loc.cat.find(hr.joaat_lower("zion2"))[0]
        h = self.loc.locate(rec, "BasePhysics.fMass", inherit=False)[0]
        d = hpl._describe(e, self.loc, rec, h)
        self.assertEqual(d["stream_index"], h.pso_off // 256)
        self.assertEqual(d["offset_in_stream"], h.pso_off % 256)
        self.assertEqual(d["bytes"], struct.pack("<f", 1710.0).hex(" ").upper())


class TestEncodingAndChecksums(unittest.TestCase):
    def test_encode_value(self) -> None:
        self.assertEqual(hpl.encode_value(0x21, 4, "2000"), struct.pack("<f", 2000.0))
        self.assertEqual(hpl.encode_value(0x15, 4, "0x10"), struct.pack("<I", 16))
        self.assertEqual(hpl.encode_value(0x33, 4, "0.5"), struct.pack("<f", 0.5))
        with self.assertRaises(SystemExit):
            hpl.encode_value(0x33, 16, "1")

    def test_crc_references(self) -> None:
        self.assertEqual(hpl.crc32c(b"123456789"), 0xE3069283)
        self.assertEqual(hpl.crc32_bzip2(b"123456789"), 0xFC891918)
        self.assertEqual(hpl.fnv1a32(b"a"), 0xE40C292C)
        self.assertEqual(hpl.joaat_bytes(b"fMass"), hr.joaat_lit("fMass"))

    def test_checksum_test_finds_planted_crc(self) -> None:
        raw = build_raw()  # CHKS checksum = crc32 of everything before CHKS
        tried, hits = hpl.checksum_test(raw, struct.unpack_from(">I", raw, len(raw) - 8)[0], slow=False)
        self.assertGreater(tried, 0)
        self.assertIn("crc32 over pso[:-20] (before CHKS)", hits)
        _t, none = hpl.checksum_test(build_raw(checksum=0x12345678), 0x12345678, slow=False)
        self.assertEqual(none, [])


class TestFindCopies(unittest.TestCase):
    def test_scan_copies(self) -> None:
        raw = build_raw()
        blob = b"\x78\xda junk" + b"\0" * 100 + zlib.compress(raw, 9) + b"\0" * 64 + raw + b"\0" * 32
        hits, nz, nr = hpl.scan_copies(blob, [hi.RECORD_STRUCT, 0xDEADBEEF])
        self.assertEqual((nz, nr), (1, 1))
        self.assertEqual(sorted(h["kind"] for h in hits), ["raw", "zlib"])
        self.assertTrue(all(h["hashes"] == [hi.RECORD_STRUCT] and h["blocks"] == 3 for h in hits))
        self.assertEqual(hpl.psin_directory(b"nope"), [])


class TestCli(unittest.TestCase):
    def test_locate_and_chunks_on_synthetic_archive(self) -> None:
        raw = build_raw()
        with tempfile.TemporaryDirectory() as d:
            write_layout(d)
            path = os.path.join(d, "fake.rpf")
            with open(path, "wb") as f:
                f.write(b"9FPR" + b"\0" * 0xFFC + zlib.compress(raw, 9) + b"\0" * 0x100)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = hpl.main(["--game-dir", d, "locate", "--data-rpf", path, "--offset", "0x1000",
                               "--model", "zion2", "--field", "BasePhysics.fMass", "--no-resolver",
                               "--layouts", d, "--json"])
            self.assertEqual(rc, 0)
            out = json.loads(buf.getvalue())
            self.assertEqual(len(out), 1)
            self.assertEqual(out[0]["bytes"], "00 C0 D5 44")
            self.assertEqual(out[0]["stream_index"], 0)
            self.assertEqual(out[0]["stream_archive_off"], 0x1000)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = hpl.main(["--game-dir", d, "chunks", "--data-rpf", path, "--offset", "0x1000", "--summary"])
            self.assertEqual(rc, 0)
            self.assertIn("1 zlib streams", buf.getvalue())
            self.assertIn("zero slack after last stream: 256 B", buf.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                rc = hpl.main(["--game-dir", d, "patch-plan", "--data-rpf", path, "--offset", "0x1000",
                               "--model", "zion2", "--field", "BasePhysics.fMass", "--value", "2000",
                               "--no-resolver", "--layouts", d])
            self.assertEqual(rc, 0)
            self.assertEqual(sorted(os.listdir(d)), ["base_physics.json", "fake.rpf"])  # nothing written


if __name__ == "__main__":
    unittest.main()
