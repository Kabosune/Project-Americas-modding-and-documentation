"""Offline tests for tools/state_scan_diff.py on synthetic snapshots (no game needed)."""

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
import weather_time_inspect as wti  # noqa: E402

BASE_RVA = 0x067E2000
SIZE = 0x30000  # three 64 KiB blocks
CLOCK_OFF = 0x20010
PREV_OFF = 0x08000
NOISE_OFF = 0x12000
COUNTER_OFF = 0x14000
DECOY_OFF = 0x2F000

WEATHER = ["AM_Clear", "AM_Rain", "AM_Thunder"]


def f32(x: float) -> int:
    return struct.unpack("<I", struct.pack("<f", x))[0]


def write_anchors(path: str) -> None:
    table = {
        "weather_types": [
            {"name": n, "index": i, "joaat": wti.joaat_literal(n), "joaat_lower": wti.joaat_lower(n)}
            for i, n in enumerate(WEATHER)
        ],
        "weather_type_datas": [],
        "cycles": [],
        "indirections": [],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(table, f)


def write_snapshots(folder: str, read_seconds: float = 0.0) -> None:
    # (wall time, label, clock seconds of day, prev, next, interp, noise h/m)
    plan = [
        (0.0, "run", 10 * 3600, 0, 1, 0.10, (3, 17)),
        (10.0, "run", 10 * 3600 + 300, 0, 1, 0.40, (17, 2)),
        (20.0, "run", 10 * 3600 + 600, 0, 1, 0.70, (9, 41)),
        (30.0, "paused", 10 * 3600 + 900, 1, 2, 0.05, (1, 30)),
        (40.0, "paused", 10 * 3600 + 900, 1, 2, 0.05, (20, 5)),
    ]
    for idx, (t, label, tod, prev, nxt, interp, noise) in enumerate(plan):
        buf = bytearray(SIZE)
        h, m, s = tod // 3600, tod % 3600 // 60, tod % 60
        struct.pack_into("<III", buf, CLOCK_OFF, h, m, s)
        struct.pack_into(
            "<III",
            buf,
            PREV_OFF,
            wti.joaat_lower(WEATHER[prev]),
            wti.joaat_lower(WEATHER[nxt]),
            f32(interp),
        )
        struct.pack_into("<II", buf, NOISE_OFF, *noise)  # small values that jump around
        struct.pack_into("<I", buf, COUNTER_OFF, 1000 + int(t * 60))  # frame counter, never pauses
        struct.pack_into("<I", buf, DECOY_OFF, wti.joaat_lower("AM_Thunder"))  # lone static hash
        name = os.path.join(folder, f"snap_{idx:03d}")
        with open(name + ".bin", "wb") as f:
            f.write(buf)
        meta = {
            "format": ssd.FORMAT,
            "index": idx,
            "label": label,
            "image_base": 0x7FF600000000,
            "frame_index": int(t * 30),
            "wall_time_unix": 1_800_000_000 + t,
            "t_start": t,
            "t_end": t + read_seconds,
            "ranges": [{"rva": BASE_RVA, "size": SIZE, "offset": 0}],
            "faults": [],
            "read_errors": 0,
        }
        with open(name + ".json", "w", encoding="utf-8") as f:
            json.dump(meta, f)


class StateScanDiffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.anchors = os.path.join(self.dir, "anchors.json")
        write_anchors(self.anchors)
        write_snapshots(self.dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_layout_check(self) -> None:
        snaps = ssd.load_snapshots(self.dir)
        self.assertEqual(len(snaps), 5)
        self.assertIsNone(ssd.check_same_layout(snaps))

    def test_clock_found_with_rate(self) -> None:
        snaps = ssd.load_snapshots(self.dir)
        cands = ssd.scan_clock(snaps, {}, max_spread=1.5, hint_tolerance_s=120)
        groups = ssd.group_candidates(cands)
        self.assertEqual(groups[0][0].moving, (BASE_RVA + CLOCK_OFF + 4,), "the minutes field is what moves")
        true = next(c for c in groups[0] if c.rva == BASE_RVA + CLOCK_OFF and c.layout == "h,m,s")
        self.assertAlmostEqual(true.ms_per_game_minute, 2000.0, places=3)
        self.assertEqual(true.paused_still, 1)
        # Without a hint, shifted readings of the same field tie; with one, the true layout wins.
        hinted = ssd.scan_clock(snaps, {0: "10:00", 2: "10:10"}, max_spread=1.5, hint_tolerance_s=120)
        self.assertEqual((hinted[0].rva, hinted[0].layout), (BASE_RVA + CLOCK_OFF, "h,m,s"))
        noise_rvas = {BASE_RVA + NOISE_OFF, BASE_RVA + NOISE_OFF + 4}
        self.assertFalse(any(c.rva in noise_rvas for c in cands), "jumping small values must not pass")

    def test_clock_hint_rejects_wrong_time(self) -> None:
        snaps = ssd.load_snapshots(self.dir)
        cands = ssd.scan_clock(snaps, {2: "10:10"}, max_spread=1.5, hint_tolerance_s=120)
        self.assertEqual(cands[0].hint_match, 1)
        bad = ssd.scan_clock(snaps, {2: "03:00"}, max_spread=1.5, hint_tolerance_s=120)
        true_bad = next(c for c in bad if c.rva == BASE_RVA + CLOCK_OFF and c.layout == "h,m,s")
        self.assertEqual(true_bad.hint_miss, 1)
        self.assertLess(true_bad.score, cands[0].score)

    def test_in_snapshot_timestamps(self) -> None:
        # A slow read (5 s per snapshot) shifts each u32's time by its file position.
        write_snapshots(self.dir, read_seconds=5.0)
        snaps = ssd.load_snapshots(self.dir)
        s = snaps[0]
        self.assertAlmostEqual(s.time_at(CLOCK_OFF), 5.0 * CLOCK_OFF / SIZE)
        cands = ssd.scan_clock(snaps, {0: "10:00"}, max_spread=1.5, hint_tolerance_s=120)
        self.assertEqual((cands[0].rva, cands[0].layout), (BASE_RVA + CLOCK_OFF, "h,m,s"))

    def test_weather_prev_next_ranked_first(self) -> None:
        snaps = ssd.load_snapshots(self.dir)
        slots = ssd.scan_weather(snaps, ssd.load_anchor_hashes(self.anchors), 0x40, {})
        top2 = {s.rva for s in slots[:2]}
        self.assertEqual(top2, {BASE_RVA + PREV_OFF, BASE_RVA + PREV_OFF + 4})
        decoy = next(s for s in slots if s.rva == BASE_RVA + DECOY_OFF)
        self.assertLess(decoy.score, slots[1].score)
        self.assertIn("type:AM_Clear#0", slots[0].names[0] + slots[1].names[0])

    def test_weather_hint(self) -> None:
        snaps = ssd.load_snapshots(self.dir)
        slots = ssd.scan_weather(snaps, ssd.load_anchor_hashes(self.anchors), 0x40, {3: "AM_Rain"})
        self.assertEqual(slots[0].rva, BASE_RVA + PREV_OFF)
        self.assertEqual(slots[0].hint_match, 1)

    def test_cli_runs(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ssd.main(["info", self.dir]), 0)
            self.assertEqual(ssd.main(["clock", self.dir, "--limit", "3"]), 0)
            self.assertEqual(ssd.main(["weather", self.dir, "--anchors", self.anchors, "--limit", "3"]), 0)
        self.assertIn("h,m,s", out.getvalue())


if __name__ == "__main__":
    unittest.main()
