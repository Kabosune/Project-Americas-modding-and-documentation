"""Offline tests for tools/vehicle_runtime_scan.py (synthetic bytes, dumps and snapshots; no game needed)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import state_scan_diff as ssd  # noqa: E402
import vehicle_runtime_scan as vrs  # noqa: E402

E8 = b"\xe8\x00\x00\x00\x00"


def vid(index: int, id_type: int = 2) -> int:
    return (id_type << vrs.ID_TYPE_SHIFT) | index


class TestByteHelpers(unittest.TestCase):
    def test_accessor_shape(self) -> None:
        code = b"\xcc" + b"\x48\x8b\x05\x10\x20\x30\x40\xc3"
        self.assertTrue(vrs.is_rip_qword_return(code, 1))
        self.assertFalse(vrs.is_rip_qword_return(code, 0))
        self.assertFalse(vrs.is_rip_qword_return(b"\x48\x8b\x05\x10\x20\x30\x40\x90", 0))  # no ret
        self.assertFalse(vrs.is_rip_qword_return(b"\x48\x8b\x05\x10", 0))  # truncated

    def test_alloc_size_before_call(self) -> None:
        # push rsi; sub rsp,0x28; mov rsi,rcx; mov ecx,0xd0; call +0x100
        code = b"\x56\x48\x83\xec\x28\x48\x89\xce" + b"\xb9\xd0\x00\x00\x00" + b"\xe8\x00\x01\x00\x00"
        imm, target = vrs.alloc_size_before_call(code, 0x1000)
        self.assertEqual(imm, 0xD0)
        self.assertEqual(target, 0x1000 + 8 + 10 + 0x100)
        self.assertIsNone(vrs.alloc_size_before_call(b"\x90" * 32, 0x1000))

    def test_ecx_load_shapes(self) -> None:
        cases = [
            (b"\x8b\x89\x9c\x00\x00\x00", ("mov32", 0x9C)),        # mov ecx,[rcx+0x9c]
            (b"\x8b\x8d\x9c\x00\x00\x00", ("mov32", 0x9C)),        # mov ecx,[rbp+0x9c]
            (b"\x41\x8b\x8e\x9c\x00\x00\x00", ("mov32", 0x9C)),    # mov ecx,[r14+0x9c]
            (b"\x0f\xbf\x8a\xc8\x03\x00\x00", ("movsx16", 0x3C8)),  # movsx ecx,word [rdx+0x3c8]
            (b"\x48\x8b\x4b\x08", ("mov64", 0x08)),                # mov rcx,[rbx+8]
            (b"\x8b\x4b\xf8", ("mov32", -8)),                      # mov ecx,[rbx-8]
            (b"\x8b\x4c\x24\x30", ("mov32", 0x30)),                # mov ecx,[rsp+0x30] (SIB)
        ]
        for prefix, want in cases:
            with self.subTest(code=prefix.hex()):
                code = b"\x90\x90" + prefix + E8
                self.assertEqual(vrs.ecx_load_before(code, len(code) - 5), want)

    def test_ecx_load_rejects(self) -> None:
        rejects = [
            b"\x4c\x8b\x4b\x08",              # mov r9,[rbx+8] (REX.R)
            b"\x8b\x0d\x10\x00\x00\x00",      # mov ecx,[rip+0x10] (mod 00)
            b"\x8b\x91\x9c\x00\x00\x00",      # mov edx,[rcx+0x9c] (reg 2)
            b"\x89\x89\x9c\x00\x00\x00",      # store, not a load
        ]
        for prefix in rejects:
            with self.subTest(code=prefix.hex()):
                code = b"\x90\x90" + prefix + E8
                self.assertIsNone(vrs.ecx_load_before(code, len(code) - 5))

    def test_typed_id(self) -> None:
        self.assertTrue(vrs.is_typed_id(vid(5), 2))
        self.assertFalse(vrs.is_typed_id(vid(5, 3), 2))
        self.assertFalse(vrs.is_typed_id(0, 2))
        self.assertFalse(vrs.is_typed_id(0xFFFFFFFF, 2))
        self.assertFalse(vrs.is_typed_id(vid(5) | (1 << 25), 2))  # bits above the type field


class TestFind(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "dump.bin")
        buf = bytearray(0x3000)
        struct.pack_into("<f", buf, 0x0FFC, 1710.0)  # straddles a 4 KiB chunk boundary in the test
        struct.pack_into("<f", buf, 0x2008, 1710.0)
        struct.pack_into("<f", buf, 0x2100, 1710.5)  # near miss
        struct.pack_into("<Q", buf, 0x2000, 0x7FF600000000 + 0x06559480)  # "vtable" pointer of the 0x2000 object
        struct.pack_into("<Q", buf, 0x0400, 0x10000000 + 0x2000)  # pointer to the object base (hit - 8)
        struct.pack_into("<Q", buf, 0x0408, 0x10000000 + 0x2008)  # pointer exactly at the hit
        struct.pack_into("<Q", buf, 0x0410, 0x10000000 + 0x1F00)  # too far before any hit
        struct.pack_into("<I", buf, 0x1800, 0xB8E2AE18)
        with open(self.path, "wb") as f:
            f.write(buf)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_values_across_chunks(self) -> None:
        hits = vrs.find_values(vrs.iter_file(self.path, chunk=0x1000, overlap=16), f32=[1710.0], eps=1e-6, u32=[0xB8E2AE18])
        self.assertEqual(hits, [(0x0FFC, "f32:1710"), (0x1800, "u32:0xb8e2ae18"), (0x2008, "f32:1710")])

    def test_refs(self) -> None:
        refs = vrs.find_refs(vrs.iter_file(self.path, chunk=0x1000, overlap=16), 0x10000000, [0x10002008], back=0x10)
        self.assertEqual([(o, h) for o, _, h in refs], [(0x0400, 0x10002008), (0x0408, 0x10002008)])

    def test_cli_vtable(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = vrs.main(["find", self.path, "--base", "0x10000000", "--vtable", "0x06559480",
                           "--image-base", "0x7FF600000000", "--refs"])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("1 hits", text)
        self.assertIn("0x0000000010002000", text)
        self.assertIn("1 qwords point", text)  # only 0x0400; 0x0408 points past the hit


class TestIds(unittest.TestCase):
    SIZE = 0x20000  # two 64 KiB blocks
    RVA = 0x08000000

    def write(self, folder: str, plan) -> None:
        for idx, (label, slots) in enumerate(plan):
            buf = bytearray(self.SIZE)
            for off, fmt, v in slots:
                struct.pack_into(fmt, buf, off, v)
            with open(os.path.join(folder, f"snap_{idx}.bin"), "wb") as f:
                f.write(buf)
            meta = {"format": ssd.FORMAT, "index": idx, "label": label, "image_base": 0x7FF600000000,
                    "frame_index": idx * 100, "wall_time_unix": 1.0e9 + idx, "t_start": float(idx), "t_end": float(idx),
                    "ranges": [{"rva": self.RVA, "size": self.SIZE, "offset": 0}], "faults": [], "read_errors": 0}
            with open(os.path.join(folder, f"snap_{idx}.json"), "w", encoding="utf-8") as f:
                json.dump(meta, f)

    def test_vehicle_id_slots(self) -> None:
        a, b = vid(0x123), vid(0x456)
        good, const, stale, ptr = 0x10010, 0x00020, 0x1F000, 0x10100
        plan = [
            ("foot", [(good, "<I", 0), (const, "<I", a), (stale, "<I", a), (ptr, "<Q", 0)]),
            ("run", [(good, "<I", a), (const, "<I", a), (stale, "<I", a), (ptr, "<Q", 0x2000_0000_10)]),
            ("run", [(good, "<I", a), (const, "<I", a), (stale, "<I", a), (ptr, "<Q", 0x2000_0000_10)]),
            ("car:B", [(good, "<I", b), (const, "<I", a), (stale, "<I", b), (ptr, "<Q", 0x2000_0004_20)]),
        ]
        with tempfile.TemporaryDirectory() as d:
            self.write(d, plan)
            snaps = ssd.load_snapshots(d)
            states = vrs.parse_states(["1=car:A", "2=car:A"])
            states.update({0: "foot", 3: "car:B"})  # what cmd_ids takes from the sidecar labels
            rows = vrs.scan_ids(snaps, states)
            self.assertEqual([r[0] for r in rows], [self.RVA + good])
            self.assertEqual(rows[0][1], {"car:A": a, "car:B": b})
            prow = vrs.scan_ids(snaps, states, ptr=True)
            self.assertEqual([r[0] for r in prow], [self.RVA + ptr])

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = vrs.main(["ids", d, "--state", "1=car:A", "--state", "2=car:A"])
            self.assertEqual(rc, 0)
            self.assertIn("1 slots hold a typed id (type 2)", out.getvalue())
            self.assertIn(f"{self.RVA + good:#010x}", out.getvalue())

    def test_state_parsing(self) -> None:
        self.assertEqual(vrs.parse_states(["0=foot", "0x3=car:sentinel"]), {0: "foot", 3: "car:sentinel"})
        with self.assertRaises(SystemExit):
            vrs.parse_states(["1=bike"])
        with self.assertRaises(SystemExit):
            vrs.parse_states(["1"])


if __name__ == "__main__":
    unittest.main()
