"""Offline test for `state_scan_diff.py vehicle` on synthetic wheelprobe snapshots.

A fake session follows the capture script (mods/wheelprobe/src/actions.rs):
known fields are planted at known offsets among noise, timers, positions and
decoys, and every target must rank its planted field first.
"""

from __future__ import annotations

import contextlib
import io
import json
import math
import os
import random
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import state_scan_diff as ssd  # noqa: E402

# (step, label, samples) as in actions.rs (holds 6 x 100 ms, events 20 Hz).
SCRIPT = [
    (1, "idle_stopped", 6),
    (2, "steer_left_stopped", 6),
    (3, "steer_centre_stopped", 6),
    (4, "steer_right_stopped", 6),
    (5, "steer_centre_stopped", 6),
    (6, "handbrake_stopped", 6),
    (7, "reverse_slow", 6),
    (8, "cruise_straight", 6),
    (9, "full_throttle", 6),
    (10, "coast", 6),
    (11, "brake_moving", 6),
    (12, "handbrake_moving", 6),
    (13, "steer_left_moving", 6),
    (14, "steer_right_moving", 6),
    (15, "accelerate_from_stop", 40),
    (16, "kerb", 20),
    (17, "jump", 25),
    (18, "crash", 20),
    (19, "idle_stopped", 6),
    (20, "steer_left_stopped", 6),
]

VEH_SIZE = 0x200
WHEEL_SIZE = 0x40
WHEELS = ["veh+100>", "veh+108>", "veh+110>", "veh+118>"]

EXPECT = {
    "steer_input": "veh+10",
    "steer_angle": "veh+14",
    "throttle": "veh+18",
    "brake": "veh+1C",
    "handbrake": "veh+20",
    "gear": "veh+21",
    "airborne": "veh+22.b2",
    "rpm": "veh+24",
    "speed": "veh+28",
    "collision": "veh+2C",
}
WHEEL_EXPECT = {"wheel_load": 0x0, "wheel_compression": 0x4, "wheel_slip_angle": 0x8, "wheel_slip_ratio": 0xC}


def state(label: str, k: int, n: int, rng: random.Random, crashed: bool) -> dict:
    frac = k / max(n - 1, 1)
    st = dict(steer=0.0, thr=0.0, brk=0.0, hb=0, gear=1, air=False, rpm=0.2, speed=0.0, coll=1 if crashed else 0)
    moving = {"cruise_straight": 15.0, "full_throttle": 20.0 + 2 * frac, "coast": 14.0 - frac, "brake_moving": 10.0 - 3 * frac,
              "handbrake_moving": 8.0 - 2 * frac, "steer_left_moving": 10.0, "steer_right_moving": 10.0}
    if label in moving:
        st["speed"], st["gear"], st["rpm"] = moving[label], 3, 0.5
    if label == "steer_left_stopped" or label == "steer_left_moving":
        st["steer"] = -1.0
    if label == "steer_right_stopped" or label == "steer_right_moving":
        st["steer"] = 1.0
    if label == "cruise_straight":
        st["thr"] = 0.4
    if label == "full_throttle":
        st["thr"], st["rpm"] = 1.0, 0.9
    if label == "coast":
        st["rpm"] = 0.3
    if label == "brake_moving":
        st["brk"] = 1.0
    if label in ("handbrake_stopped", "handbrake_moving"):
        st["hb"] = 1
    if label == "reverse_slow":
        st["speed"], st["gear"], st["brk"] = -3.0, 0, 1.0
    if label == "accelerate_from_stop":
        g = min(int(frac * 4), 3)
        st.update(thr=1.0, speed=25.0 * frac, gear=1 + g, rpm=0.2 + 0.8 * (frac * 4 - g))
    if label == "jump":
        st["speed"], st["gear"] = 18.0, 3
        st["air"] = 8 <= k <= 15
    if label == "kerb":
        st["speed"], st["gear"] = 8.0, 2
    if label == "crash":
        st["speed"], st["gear"] = max(0.0, 12.0 - 20 * frac), 2
        st["coll"] = 1 if k >= 7 else 0
    st["rpm"] += rng.uniform(-0.003, 0.003)
    return st


def wheel(label: str, k: int, w: int, st: dict, rng: random.Random) -> tuple:
    load, comp, slip_a, slip_r = 4000.0 + rng.uniform(-5, 5), 0.1 + rng.uniform(-1e-4, 1e-4), rng.uniform(-1e-3, 1e-3), rng.uniform(-1e-3, 1e-3)
    front = w < 2
    if label == "steer_left_moving":
        slip_a = -0.06 if front else -0.03
    if label == "steer_right_moving":
        slip_a = 0.06 if front else 0.03
    if label == "brake_moving":
        slip_r = 0.3
    if label == "full_throttle":
        slip_r = 0.15 if not front else 0.0
    if label == "handbrake_moving":
        slip_r = 0.6 if not front else 0.02
    if label == "kerb" and 8 <= k <= 10 and w in (0, 2):
        load, comp = 6000.0, 0.2
    if label == "jump":
        if st["air"]:
            load, comp = 0.0, 0.0
        elif k == 16:
            load, comp = 8000.0, 0.25
    return load, comp, slip_a, slip_r


def write_session(folder: str) -> None:
    rng = random.Random(1)
    seq = 0
    t = 0.0
    crashed = False
    pos = 0.0
    for step, label, n in SCRIPT:
        for k in range(n):
            seq += 1
            t += 0.1 if n == 6 else 0.05
            st = state(label, k, n, rng, crashed)
            pos += st["speed"] * 0.1
            veh = bytearray(VEH_SIZE)
            angle = st["steer"] * (0.45 if st["speed"] > 1 else 0.7)
            struct.pack_into("<ffff", veh, 0x10, st["steer"], angle, st["thr"], st["brk"])
            veh[0x20] = st["hb"]
            veh[0x21] = st["gear"]
            veh[0x22] = 0x81 | (0x04 if st["air"] else 0)  # other bits constant
            struct.pack_into("<ffI", veh, 0x24, st["rpm"], st["speed"], st["coll"])
            struct.pack_into("<ffff", veh, 0x30, t, pos, rng.random(), st["steer"] * 0.5 + rng.uniform(-0.4, 0.4))
            struct.pack_into("<f", veh, 0x40, rng.choice((-1.0, 1.0)))
            veh[0x44] = rng.randrange(256)  # a noisy byte
            struct.pack_into("<I", veh, 0x48, seq)  # frame counter
            wheels = []
            for w in range(4):
                buf = bytearray(WHEEL_SIZE)
                struct.pack_into("<ffff", buf, 0, *wheel(label, k, w, st, rng))
                struct.pack_into("<f", buf, 0x20, rng.random())
                wheels.append(bytes(buf))
            comp = bytearray(0x80)
            struct.pack_into("<fI", comp, 0, rng.random(), 0xDEADBEEF)
            regions = [("veh", bytes(veh)), ("c0C", bytes(comp))] + list(zip(WHEELS, wheels))
            if seq == 3:
                regions.append(("veh+1F0>", b"\0" * 16))  # present in one snapshot only
            blob = b"".join(b for _, b in regions)
            meta = {
                "format": ssd.VEHICLE_FORMAT, "session": "session-1", "seq": seq, "step": step, "label": label,
                "sample": k, "samples": n, "interval_ms": 100 if n == 6 else 50, "t": t, "wall_time_unix": 1.8e9 + t,
                "image_base": 0x7FF600000000, "build": "b99f876b74d4a77f", "vehicle": 0x2100_0000, "vehicle_handle": 0x40003,
                "driver": True, "in_play": True, "components": [[12, 0x31020000, 0x80]], "regions": [],
            }
            off = 0
            for name, b in regions:
                meta["regions"].append({"name": name, "addr": 0x3000_0000, "size": len(b), "offset": off, "fault": False})
                off += len(b)
            stem = os.path.join(folder, f"snap_{seq:05d}")
            with open(stem + ".bin", "wb") as f:
                f.write(blob)
            with open(stem + ".json", "w", encoding="utf-8") as f:
                json.dump(meta, f)
            if label == "crash" and k >= 7:
                crashed = True


class VehicleModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        write_session(cls.tmp.name)
        snaps, cls.warnings = ssd.load_vehicle_snaps(cls.tmp.name)
        cls.takes = ssd.vehicle_takes(snaps)
        cls.regions, cls.left_out = ssd.common_regions([s for tk in cls.takes for s in tk.snaps])
        cls.found = ssd.scan_vehicle(cls.takes, cls.regions)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_session_layout(self) -> None:
        self.assertEqual(self.warnings, [])
        self.assertEqual(len(self.takes), 20)
        self.assertEqual(self.left_out, ["veh+1F0>"])
        self.assertEqual(sorted(self.regions), sorted(["veh", "c0C"] + WHEELS))

    def test_each_target_ranks_its_field_first(self) -> None:
        for target, where in EXPECT.items():
            with self.subTest(target=target):
                cands = self.found[target]
                self.assertTrue(cands, f"no candidates for {target}")
                top = cands[0].where
                self.assertTrue(top == where or (target == "handbrake" and top.startswith(where)), f"{target}: got {[c.where for c in cands[:4]]}")

    def test_per_wheel_fields_and_replicas(self) -> None:
        for target, off in WHEEL_EXPECT.items():
            with self.subTest(target=target):
                cands = self.found[target]
                self.assertTrue(cands, f"no candidates for {target}")
                top = cands[0]
                self.assertIn(top.region, WHEELS, [c.where for c in cands[:4]])
                self.assertEqual(top.offset, off, [c.where for c in cands[:4]])
                self.assertGreaterEqual(len(top.replicas), 1, top.replicas)
        load = self.found["wheel_load"][0]
        self.assertEqual(len(load.replicas), 3, "all four wheels lift off in the jump")

    def test_noise_is_not_ranked(self) -> None:
        noisy = {"veh+38", "veh+40", "veh+44", "veh+48", "veh+30", "veh+34", "c0C+0"}
        for target, cands in self.found.items():
            with self.subTest(target=target):
                self.assertFalse(noisy & {c.where for c in cands[:1]}, [c.where for c in cands[:3]])

    def test_redo_keeps_last_take(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            write_session(d)
            # Simulate F9 + F7 on step 9: a second take whose throttle reads 0.5.
            names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
            last_seq = len(names)
            for k in range(6):
                src = os.path.join(d, names[0][:-5])
                with open(src + ".json", encoding="utf-8") as f:
                    meta = json.load(f)
                with open(src + ".bin", "rb") as f:
                    blob = bytearray(f.read())
                struct.pack_into("<f", blob, 0x18, 0.5)
                meta.update(seq=last_seq + 1 + k, step=9, label="full_throttle", sample=k)
                stem = os.path.join(d, f"snap_{last_seq + 1 + k:05d}")
                with open(stem + ".bin", "wb") as f:
                    f.write(blob)
                with open(stem + ".json", "w", encoding="utf-8") as f:
                    json.dump(meta, f)
            snaps, _ = ssd.load_vehicle_snaps(d)
            takes = ssd.vehicle_takes(snaps)
            ft = [tk for tk in takes if tk.step == 9]
            self.assertEqual(len(ft), 1)
            self.assertEqual(ft[0].snaps[0].seq, last_seq + 1)

    def test_cli_runs(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ssd.main(["vehicle", self.tmp.name, "--limit", "3", "--list"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("== steer_input", out)
        self.assertIn("step 20 steer_left_stopped", out)
        self.assertNotIn("nan", out.split("== steer_input")[1].split("\n")[2])


if __name__ == "__main__":
    unittest.main()
