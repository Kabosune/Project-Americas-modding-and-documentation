#!/usr/bin/env python3
"""Find live clock, weather and vehicle state in title memory snapshots (offline).

Input: a folder of snapshots written by Fireball-Core's `state_scan` plugin
(`snap_<n>.bin` + `snap_<n>.json`), each a copy of the same RVA ranges of the
title's main image, taken at different times while the game runs. The differ
looks only at values (data), never at code.

Snapshot sidecar (`fb_state_scan/1`):
    {"format": "fb_state_scan/1", "index": 3, "label": "run" | "paused" | ...,
     "image_base": int, "frame_index": int, "wall_time_unix": float,
     "t_start": float, "t_end": float,           # monotonic seconds (QPC)
     "ranges": [{"rva": int, "size": int, "offset": int}],
     "faults": [[rva, size], ...], "read_errors": int}
Bytes that could not be read are zero in the .bin and listed in "faults".
Each u32 is timestamped by linear interpolation between t_start and t_end
over its position in the .bin (the plugin reads front to back).

Subcommands:
    info     list snapshots and check they cover the same ranges
    weather  u32 slots holding a weather name hash (T033 anchor table),
             ranked by neighbouring weather-hash slots and [0,1] floats
    clock    time-of-day candidates: h/m/s fields side by side, or one
             minutes/seconds-of-day counter, advancing with wall time;
             derives ms per game minute from the slope

    vehicle  (different input, see below) rank vehicle fields for the wheel/FFB
             study: steer input/angle, throttle, brake, handbrake, gear,
             RPM, speed, per-wheel slip/load/compression, airborne, collision

Vehicle mode input: a session folder from the wheelprobe mod
(mods/wheelprobe, docs/wheel-ffb/phase0-capture-session.md), `snap_<seq>.bin`
+ `snap_<seq>.json` (format `wheelprobe_vehicle/1`): named heap regions
(`veh`, `c0C` = vehicle component 0x0C, `veh+1A8>` = object the pointer at
veh+0x1A8 points at), each sample labelled with the scripted action. Fields
are ranked by how well their per-action values match what each target must
do (e.g. steer: -1 / 0 / +1 for full left / centre / right).

Hints narrow both searches when you know the in-game state at a snapshot:
    --clock 3=14:05     clock read off the game at snapshot 3
    --weather 3=AM_Rain weather known at snapshot 3

Stdlib only; snapshots are streamed in 64 KiB blocks.
"""

from __future__ import annotations

import argparse
import array
import glob
import json
import math
import os
import struct
import sys
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gta6_paths  # noqa: E402

FORMAT = "fb_state_scan/1"
BLOCK = 64 * 1024
DAY_S = 86400


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------


@dataclass
class Snapshot:
    index: int
    label: str
    bin_path: str
    meta: dict
    size: int

    @property
    def t_start(self) -> float:
        return float(self.meta["t_start"])

    @property
    def t_end(self) -> float:
        return float(self.meta.get("t_end", self.meta["t_start"]))

    def time_at(self, file_pos: int) -> float:
        if self.size <= 0:
            return self.t_start
        return self.t_start + (self.t_end - self.t_start) * (file_pos / self.size)

    def pos_to_rva(self, file_pos: int) -> int:
        for r in self.meta["ranges"]:
            if r["offset"] <= file_pos < r["offset"] + r["size"]:
                return r["rva"] + (file_pos - r["offset"])
        raise ValueError(f"position {file_pos:#x} outside every range")

    def fault_mask(self) -> List[Tuple[int, int]]:
        return [(int(a), int(a) + int(n)) for a, n in self.meta.get("faults", [])]


def load_snapshots(folder: str) -> List[Snapshot]:
    snaps = []
    for js in sorted(glob.glob(os.path.join(folder, "snap_*.json"))):
        with open(js, encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("format") != FORMAT:
            raise ValueError(f"{js}: format {meta.get('format')!r}, expected {FORMAT!r}")
        bin_path = js[:-5] + ".bin"
        size = os.path.getsize(bin_path)
        want = sum(int(r["size"]) for r in meta["ranges"])
        if size != want:
            raise ValueError(f"{bin_path}: {size} bytes, ranges say {want}")
        snaps.append(Snapshot(int(meta["index"]), str(meta.get("label", "run")), bin_path, meta, size))
    snaps.sort(key=lambda s: s.t_start)
    return snaps


def check_same_layout(snaps: Sequence[Snapshot]) -> Optional[str]:
    if not snaps:
        return "no snapshots"
    ref = [(r["rva"], r["size"], r["offset"]) for r in snaps[0].meta["ranges"]]
    for s in snaps[1:]:
        if [(r["rva"], r["size"], r["offset"]) for r in s.meta["ranges"]] != ref:
            return f"snapshot {s.index} covers different ranges than snapshot {snaps[0].index}"
        if s.meta.get("image_base") != snaps[0].meta.get("image_base"):
            return f"snapshot {s.index} has another image base (different run?)"
    return None


def iter_blocks(snaps: Sequence[Snapshot]) -> Iterator[Tuple[int, List[bytes]]]:
    """Yield (file_pos, [block bytes per snapshot]) in step across all snapshots."""
    files = [open(s.bin_path, "rb") for s in snaps]
    try:
        pos = 0
        size = snaps[0].size
        while pos < size:
            blocks = [f.read(BLOCK) for f in files]
            yield pos, blocks
            pos += len(blocks[0])
    finally:
        for f in files:
            f.close()


def u32s(block: bytes) -> array.array:
    a = array.array("I")
    a.frombytes(block[: len(block) & ~3])
    if sys.byteorder != "little":
        a.byteswap()
    return a


def as_f32(v: int) -> float:
    return struct.unpack("<f", struct.pack("<I", v))[0]


def unit_float(v: int) -> bool:
    f = as_f32(v)
    return not math.isnan(f) and 0.0 <= f <= 1.0


# ---------------------------------------------------------------------------
# Hints
# ---------------------------------------------------------------------------


def parse_hints(items: Sequence[str]) -> Dict[int, str]:
    out = {}
    for it in items or ():
        idx, _, val = it.partition("=")
        if not val:
            raise SystemExit(f"bad hint {it!r} (want INDEX=VALUE)")
        out[int(idx)] = val.strip()
    return out


def parse_hhmm(text: str) -> int:
    parts = [int(p) for p in text.split(":")]
    h, m = parts[0], parts[1] if len(parts) > 1 else 0
    s = parts[2] if len(parts) > 2 else 0
    return h * 3600 + m * 60 + s


# ---------------------------------------------------------------------------
# Weather
# ---------------------------------------------------------------------------


def load_anchor_hashes(path: str) -> Dict[int, str]:
    """hash value -> 'kind:name[#index]' for every weather/data/cycle name (both variants)."""
    with open(path, encoding="utf-8") as f:
        t = json.load(f)
    out: Dict[int, str] = {}
    groups = [("type", t["weather_types"]), ("data", t["weather_type_datas"]), ("cycle", t["cycles"])]
    for d in t.get("indirections", []):
        groups.append(("alias", [d["from"]]))
    for kind, entries in groups:
        for e in entries:
            for variant in ("joaat_lower", "joaat"):
                tag = f"{kind}:{e['name']}" + (f"#{e['index']}" if "index" in e else "") + ("" if variant == "joaat_lower" else " (case-kept)")
                out.setdefault(int(e[variant]), tag)
    return out


@dataclass
class WeatherSlot:
    rva: int
    names: List[str]  # per snapshot: anchor tag or hex value
    hits: int = 0
    changes: int = 0
    neighbours: int = 0  # other weather-hash slots within the window
    unit_floats: int = 0  # [0,1] floats within the window
    moving_floats: int = 0  # of those, how many change across snapshots
    hint_match: int = 0
    hint_miss: int = 0

    @property
    def score(self) -> float:
        return (
            3.0 * self.hint_match
            - 5.0 * self.hint_miss
            + 2.0 * min(self.neighbours, 3)
            + 1.0 * min(self.unit_floats, 4)
            + 1.5 * min(self.moving_floats, 2)
            + 1.0 * (self.changes > 0)
        )


def scan_weather(snaps: Sequence[Snapshot], anchors: Dict[int, str], window: int, hints: Dict[int, str]) -> List[WeatherSlot]:
    hint_pos = {i: n for i, s in enumerate(snaps) for k, n in hints.items() if s.index == k}
    slots: List[WeatherSlot] = []
    keys = set(anchors)
    for pos, blocks in iter_blocks(snaps):
        distinct = [blocks[0]] + [b for k, b in enumerate(blocks[1:], 1) if b != blocks[k - 1]]
        hit_idx = set()
        for b in distinct:
            a = u32s(b)
            if keys.isdisjoint(a):
                continue
            hit_idx.update(i for i, v in enumerate(a) if v in keys)
        if not hit_idx:
            continue
        hit_idx = sorted(hit_idx)
        arrs = [u32s(b) for b in blocks]
        n = len(arrs[0])
        if not hit_idx:
            continue
        hit_set = set(hit_idx)
        wslots = window // 4
        for i in hit_idx:
            names = []
            hits = 0
            for a in arrs:
                v = a[i]
                if v in anchors:
                    names.append(anchors[v])
                    hits += 1
                else:
                    names.append(f"0x{v:08X}")
            slot = WeatherSlot(snaps[0].pos_to_rva(pos + 4 * i), names, hits=hits)
            slot.changes = sum(1 for k in range(1, len(arrs)) if arrs[k][i] != arrs[k - 1][i])
            lo, hi = max(0, i - wslots), min(n, i + wslots + 1)
            slot.neighbours = sum(1 for j in range(lo, hi) if j != i and j in hit_set)
            for j in range(lo, hi):
                if j == i or j in hit_set:
                    continue
                vals = [a[j] for a in arrs]
                if all(unit_float(v) for v in vals) and any(v != 0 for v in vals):
                    slot.unit_floats += 1
                    if len(set(vals)) > 1:
                        slot.moving_floats += 1
            for si, want in hint_pos.items():
                got = names[si].split(":", 1)[-1].split("#")[0].split(" ")[0]
                if got.lower() == want.lower():
                    slot.hint_match += 1
                else:
                    slot.hint_miss += 1
            slots.append(slot)
    slots.sort(key=lambda s: (-s.score, s.rva))
    return slots


# ---------------------------------------------------------------------------
# Clock
# ---------------------------------------------------------------------------

# Field layouts: (name, number of u32 fields, function fields -> seconds of day or None)
def _hms(v):
    h, m, s = v
    return h * 3600 + m * 60 + s if h < 24 and m < 60 and s < 60 else None


def _smh(v):
    s, m, h = v
    return h * 3600 + m * 60 + s if h < 24 and m < 60 and s < 60 else None


def _hm(v):
    h, m = v
    return h * 3600 + m * 60 if h < 24 and m < 60 else None


def _mh(v):
    m, h = v
    return h * 3600 + m * 60 if h < 24 and m < 60 else None


def _min_of_day(v):
    return v[0] * 60 if v[0] < 1440 else None


def _sec_of_day(v):
    return v[0] if v[0] < DAY_S else None


def _f32_hours(v):
    f = as_f32(v[0])
    return f * 3600.0 if not math.isnan(f) and 0.0 <= f < 24.0 else None


LAYOUTS = (
    ("h,m,s", 3, _hms),
    ("s,m,h", 3, _smh),
    ("h,m", 2, _hm),
    ("m,h", 2, _mh),
    ("minutes_of_day", 1, _min_of_day),
    ("seconds_of_day", 1, _sec_of_day),
    ("f32_hours", 1, _f32_hours),
)


@dataclass
class ClockCandidate:
    rva: int
    layout: str
    tod: List[float]  # seconds of day per snapshot
    rates: List[float] = field(default_factory=list)  # game seconds per wall second, run intervals
    paused_still: int = 0
    paused_moved: int = 0
    hint_match: int = 0
    hint_miss: int = 0
    moving: Tuple[int, ...] = ()  # RVAs of the fields that change across snapshots

    @property
    def rate(self) -> float:
        return sorted(self.rates)[len(self.rates) // 2] if self.rates else 0.0

    @property
    def spread(self) -> float:
        if len(self.rates) < 2 or min(self.rates) <= 0:
            return float("inf") if not self.rates else 1.0
        return max(self.rates) / min(self.rates)

    @property
    def ms_per_game_minute(self) -> Optional[float]:
        return 60000.0 / self.rate if self.rate > 0 else None

    @property
    def score(self) -> float:
        sc = 4.0 * self.hint_match - 6.0 * self.hint_miss
        sc += 2.0 * self.paused_still - 3.0 * self.paused_moved
        sc += {3: 2.0, 2: 1.0, 1: 0.0}[LAYOUT_FIELDS[self.layout]]
        if self.rates and min(self.rates) > 0:
            sc += 3.0 / max(self.spread, 1.0)
        return sc


LAYOUT_FIELDS = {name: n for name, n, _ in LAYOUTS}


def scan_clock(
    snaps: Sequence[Snapshot],
    hints: Dict[int, str],
    max_spread: float,
    hint_tolerance_s: int,
    ms_range: Tuple[float, float] = (250.0, 120000.0),
) -> List[ClockCandidate]:
    if len(snaps) < 2:
        raise SystemExit("clock needs at least 2 snapshots")
    hint_pos = {i: parse_hhmm(v) for i, s in enumerate(snaps) for k, v in hints.items() if s.index == k}
    labels = [s.label for s in snaps]
    out: List[ClockCandidate] = []
    for pos, blocks in iter_blocks(snaps):
        if all(b == blocks[0] for b in blocks[1:]):
            continue  # nothing in this block moves
        arrs = [u32s(b) for b in blocks]
        n = len(arrs[0])
        changed = [i for i in range(n) if any(a[i] != arrs[0][i] for a in arrs[1:])]
        if not changed:
            continue
        starts = set()
        for i in changed:
            for back in range(3):
                if i - back >= 0:
                    starts.add(i - back)
        for i in sorted(starts):
            for name, width, fn in LAYOUTS:
                if i + width > n:
                    continue
                if not any(i <= c < i + width for c in changed):
                    continue
                tod = []
                for a in arrs:
                    v = fn(tuple(a[i : i + width]))
                    if v is None:
                        break
                    tod.append(float(v))
                if len(tod) != len(arrs) or len(set(tod)) < 2:
                    continue
                rva0 = snaps[0].pos_to_rva(pos + 4 * i)
                moving = tuple(rva0 + 4 * (c - i) for c in changed if i <= c < i + width)
                cand = ClockCandidate(rva0, name, tod, moving=moving)
                ok = True
                for k in range(1, len(snaps)):
                    dt = snaps[k].time_at(pos + 4 * i) - snaps[k - 1].time_at(pos + 4 * i)
                    dg = (tod[k] - tod[k - 1]) % DAY_S
                    if labels[k] == "paused" and labels[k - 1] == "paused":
                        if dg == 0:
                            cand.paused_still += 1
                        else:
                            cand.paused_moved += 1
                        continue
                    if dt <= 0:
                        continue
                    if dg == 0 or dg > DAY_S / 2:
                        ok = False  # a running clock moves forward by less than half a day
                        break
                    cand.rates.append(dg / dt)
                if not ok or not cand.rates:
                    continue
                if cand.spread > max_spread:
                    continue
                ms = cand.ms_per_game_minute
                if ms is None or not ms_range[0] <= ms <= ms_range[1]:
                    continue  # GTA V runs 2,000 ms per game minute; real time is 60,000
                for si, want in hint_pos.items():
                    diff = abs((tod[si] - want + DAY_S / 2) % DAY_S - DAY_S / 2)
                    if diff <= hint_tolerance_s:
                        cand.hint_match += 1
                    else:
                        cand.hint_miss += 1
                out.append(cand)
    out.sort(key=lambda c: (-c.score, c.spread, -LAYOUT_FIELDS[c.layout], c.rva))
    return out


def group_candidates(cands: Sequence[ClockCandidate]) -> List[List[ClockCandidate]]:
    """Group readings of the same moving field(s).

    Shifting a layout by one slot (e.g. `h,m,s` at X vs `s,m,h` at X-4) reads the
    same changing u32 and often advances just as steadily, so snapshots alone
    cannot tell them apart: a --clock hint or a write test decides. Groups keep
    the input order (best first); each group lists its readings best first.
    """
    groups: Dict[Tuple[int, ...], List[ClockCandidate]] = {}
    for c in cands:
        groups.setdefault(c.moving, []).append(c)
    return list(groups.values())


# ---------------------------------------------------------------------------
# Vehicle (wheelprobe snapshots, docs/wheel-ffb/phase0-capture-session.md)
# ---------------------------------------------------------------------------

VEHICLE_FORMAT = "wheelprobe_vehicle/1"

# Labels the capture script uses (mods/wheelprobe/src/actions.rs).
STOPPED = ("idle_stopped", "steer_left_stopped", "steer_centre_stopped", "steer_right_stopped", "handbrake_stopped")
MOVING = (
    "cruise_straight",
    "full_throttle",
    "coast",
    "brake_moving",
    "handbrake_moving",
    "steer_left_moving",
    "steer_right_moving",
)
HOLDS = STOPPED + MOVING + ("reverse_slow",)
EVENTS = ("accelerate_from_stop", "kerb", "jump", "crash")

STEER_PATTERN = {
    "steer_left_stopped": -1.0,
    "steer_centre_stopped": 0.0,
    "steer_right_stopped": 1.0,
    "idle_stopped": 0.0,
    "cruise_straight": 0.0,
    "steer_left_moving": -1.0,
    "steer_right_moving": 1.0,
}
THROTTLE_PATTERN = {
    "full_throttle": 1.0,
    "coast": 0.0,
    "idle_stopped": 0.0,
    "brake_moving": 0.0,
    "steer_left_stopped": 0.0,
    "steer_right_stopped": 0.0,
    "handbrake_stopped": 0.0,
}
BRAKE_PATTERN = {
    "brake_moving": 1.0,
    "coast": 0.0,
    "full_throttle": 0.0,
    "cruise_straight": 0.0,
    "idle_stopped": 0.0,
    "steer_left_moving": 0.0,
    "steer_right_moving": 0.0,
}
HANDBRAKE_PATTERN = {
    "handbrake_stopped": 1.0,
    "handbrake_moving": 1.0,
    "idle_stopped": 0.0,
    "coast": 0.0,
    "cruise_straight": 0.0,
    "brake_moving": 0.0,
    "full_throttle": 0.0,
    "steer_left_stopped": 0.0,
    "steer_right_stopped": 0.0,
}
SLIP_ANGLE_PATTERN = {
    "steer_left_moving": -1.0,
    "steer_right_moving": 1.0,
    "cruise_straight": 0.0,
    "coast": 0.0,
    "idle_stopped": 0.0,
}

TARGETS = (
    "steer_input",
    "steer_angle",
    "throttle",
    "brake",
    "handbrake",
    "gear",
    "rpm",
    "speed",
    "wheel_slip_angle",
    "wheel_slip_ratio",
    "wheel_load",
    "wheel_compression",
    "airborne",
    "collision",
)
PER_WHEEL = {"wheel_slip_angle", "wheel_slip_ratio", "wheel_load", "wheel_compression"}

SHORT = {
    "idle_stopped": "idle",
    "steer_left_stopped": "L_stop",
    "steer_centre_stopped": "C_stop",
    "steer_right_stopped": "R_stop",
    "handbrake_stopped": "hbrk_stop",
    "reverse_slow": "reverse",
    "cruise_straight": "cruise",
    "full_throttle": "full_thr",
    "coast": "coast",
    "brake_moving": "brake",
    "handbrake_moving": "hbrk_move",
    "steer_left_moving": "L_move",
    "steer_right_moving": "R_move",
}

# Label means shown next to each candidate (column headers: SHORT).
SHOW = {
    "steer_input": ("steer_left_stopped", "steer_centre_stopped", "steer_right_stopped", "steer_left_moving", "steer_right_moving"),
    "steer_angle": ("steer_left_stopped", "steer_centre_stopped", "steer_right_stopped", "steer_left_moving", "steer_right_moving"),
    "throttle": ("idle_stopped", "cruise_straight", "full_throttle", "coast", "brake_moving"),
    "brake": ("idle_stopped", "full_throttle", "coast", "brake_moving", "handbrake_moving"),
    "handbrake": ("idle_stopped", "handbrake_stopped", "handbrake_moving", "brake_moving"),
    "gear": ("reverse_slow", "idle_stopped", "cruise_straight", "full_throttle"),
    "rpm": ("idle_stopped", "cruise_straight", "full_throttle", "coast"),
    "speed": ("idle_stopped", "reverse_slow", "cruise_straight", "full_throttle", "coast"),
    "wheel_slip_angle": ("steer_left_stopped", "cruise_straight", "steer_left_moving", "steer_right_moving"),
    "wheel_slip_ratio": ("idle_stopped", "cruise_straight", "full_throttle", "brake_moving", "handbrake_moving"),
    "wheel_load": ("idle_stopped", "cruise_straight"),
    "wheel_compression": ("idle_stopped", "cruise_straight"),
    "airborne": ("idle_stopped", "cruise_straight"),
    "collision": ("idle_stopped", "cruise_straight"),
}


@dataclass
class VehSnap:
    seq: int
    step: int
    label: str
    sample: int
    t: float
    vehicle: int
    bin_path: str
    regions: Dict[str, Tuple[int, int, bool]]  # name -> (offset in .bin, size, fault)


@dataclass
class Take:
    """One burst: the samples of one key press, in time order."""

    step: int
    label: str
    snaps: List[VehSnap]


def load_vehicle_snaps(folder: str) -> Tuple[List[VehSnap], List[str]]:
    """Snapshots of the most common vehicle in the folder, and warnings."""
    snaps: List[VehSnap] = []
    warnings: List[str] = []
    for js in sorted(glob.glob(os.path.join(folder, "snap_*.json"))):
        with open(js, encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("format") != VEHICLE_FORMAT:
            raise ValueError(f"{js}: format {meta.get('format')!r}, expected {VEHICLE_FORMAT!r}")
        bin_path = js[:-5] + ".bin"
        want = sum(int(r["size"]) for r in meta["regions"])
        if not os.path.exists(bin_path) or os.path.getsize(bin_path) != want:
            warnings.append(f"{os.path.basename(bin_path)}: missing or not {want} bytes, skipped")
            continue
        regions = {r["name"]: (int(r["offset"]), int(r["size"]), bool(r.get("fault"))) for r in meta["regions"]}
        snaps.append(
            VehSnap(int(meta["seq"]), int(meta["step"]), str(meta["label"]), int(meta["sample"]), float(meta["t"]), int(meta["vehicle"]), bin_path, regions)
        )
    snaps.sort(key=lambda s: s.seq)
    if snaps:
        counts: Dict[int, int] = {}
        for s in snaps:
            counts[s.vehicle] = counts.get(s.vehicle, 0) + 1
        main = max(counts, key=lambda v: counts[v])
        if len(counts) > 1:
            dropped = sorted({s.label for s in snaps if s.vehicle != main})
            warnings.append(f"{len(counts)} different vehicles; using {main:#x}, dropped takes of: {', '.join(dropped)}")
        snaps = [s for s in snaps if s.vehicle == main]
    return snaps, warnings


def vehicle_takes(snaps: Sequence[VehSnap]) -> List[Take]:
    """Bursts, keeping only the last take of each step (F9 + F7 redoes a step)."""
    takes: List[Take] = []
    for s in snaps:
        if s.sample == 0 or not takes or takes[-1].step != s.step:
            takes.append(Take(s.step, s.label, []))
        takes[-1].snaps.append(s)
    last: Dict[int, Take] = {}
    for tk in takes:
        last[tk.step] = tk
    return sorted(last.values(), key=lambda tk: tk.snaps[0].seq)


def common_regions(snaps: Sequence[VehSnap]) -> Tuple[Dict[str, int], List[str]]:
    """Regions in every snapshot, never faulted: name -> smallest size. Plus the names left out."""
    names = set(snaps[0].regions)
    for s in snaps[1:]:
        names &= set(s.regions)
    all_names = set().union(*(s.regions for s in snaps))
    keep: Dict[str, int] = {}
    for n in sorted(names):
        if any(s.regions[n][2] for s in snaps):
            continue
        keep[n] = min(s.regions[n][1] for s in snaps)
    return keep, sorted(all_names - set(keep))


def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _std(xs: Sequence[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))


def _pearson(a: Sequence[float], b: Sequence[float]) -> Optional[float]:
    ma, mb = _mean(a), _mean(b)
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def _spearman_time(xs: Sequence[float]) -> float:
    """Rank correlation of a series with time (1 = only ever rises)."""
    n = len(xs)
    if n < 3:
        return 0.0
    order = sorted(range(n), key=lambda i: xs[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2.0
        i = j + 1
    r = _pearson(ranks, list(range(n)))
    return r if r is not None else 0.0


@dataclass
class Series:
    """One field's values across the session, split by label and take."""

    holds: Dict[str, List[List[float]]]  # hold label -> takes -> values
    events: Dict[str, List[float]]  # event label -> values in time order (last take)

    def mean(self, label: str) -> Optional[float]:
        takes = self.holds.get(label)
        if not takes:
            return None
        return _mean([_mean(t) for t in takes])

    def noise(self, label: str) -> float:
        takes = self.holds.get(label) or []
        return _mean([_std(t) for t in takes]) if takes else 0.0

    def means(self) -> Dict[str, float]:
        return {l: self.mean(l) for l in self.holds}  # type: ignore[misc]

    def all_hold_values(self) -> List[float]:
        return [v for takes in self.holds.values() for t in takes for v in t]


def _pattern(s: Series, pattern: Dict[str, float]) -> Optional[Tuple[float, float, Dict[str, float]]]:
    """(correlation with the pattern, noise / spread, label means) over the labels present."""
    m = {l: s.mean(l) for l in pattern if s.mean(l) is not None}
    if len(m) < 3:
        return None
    labels = list(m)
    r = _pearson([m[l] for l in labels], [pattern[l] for l in labels])
    if r is None:
        return None
    spread = max(m.values()) - min(m.values())
    noise = _mean([s.noise(l) for l in labels]) / spread if spread > 0 else 1.0
    return r, min(noise, 1.0), m  # type: ignore[return-value]


def _finite(xs: Sequence[float], limit: float = 1e6) -> bool:
    return all(not math.isnan(x) and abs(x) < limit for x in xs)


def _integral(xs: Sequence[float]) -> bool:
    return all(abs(x - round(x)) < 1e-4 for x in xs)


def _pulse(xs: Sequence[float], base: float) -> Tuple[int, bool]:
    """Longest run of values != base, and whether the series starts and ends at base."""
    best = run = 0
    for x in xs:
        run = run + 1 if x != base else 0
        best = max(best, run)
    return best, bool(xs) and xs[0] == base and xs[-1] == base


def _transient(xs: Sequence[float]) -> Tuple[float, float]:
    """(largest move from the starting level, how far the end is from the start)."""
    if len(xs) < 4:
        return 0.0, 0.0
    head = sorted(xs[: max(2, len(xs) // 8)])
    start = head[len(head) // 2]
    tail = sorted(xs[-max(2, len(xs) // 8) :])
    end = tail[len(tail) // 2]
    return max(abs(x - start) for x in xs), abs(end - start)


def score_field(s: Series, kind: str) -> Dict[str, Tuple[float, str]]:
    """Score one field for every target. kind: f32, i32, u8 or bit.
    Returns {target: (score, note)}; targets the field cannot be are absent."""
    out: Dict[str, Tuple[float, str]] = {}
    vals = s.all_hold_values() + [v for e in s.events.values() for v in e]
    if not vals or not _finite(vals):
        return out
    if kind == "f32" and any(0 < abs(v) < 1e-30 for v in vals):
        return out  # denormals: an integer read as a float; the i32 reading covers it
    m = s.means()
    integral = kind in ("i32", "u8", "bit") or _integral(vals)

    def mean(l: str) -> Optional[float]:
        return m.get(l)

    # Steering: sign flips left/right, ~0 at centre.
    if kind in ("f32",):
        p = _pattern(s, STEER_PATTERN)
        mL, mR = mean("steer_left_stopped"), mean("steer_right_stopped")
        if p and abs(p[0]) > 0.8 and mL is not None and mR is not None and mL * mR < 0:
            r, noise, _ = p
            mag = (abs(mL) + abs(mR)) / 2
            base = abs(r) - noise
            out["steer_input"] = (base + 1.0 - min(abs(mag - 1.0), 1.0), f"|full|={mag:.3f}")
            bonus = 1.0 if 0.2 <= mag <= 0.97 else 0.0
            mLm = mean("steer_left_moving")
            if mLm is not None and abs(mLm) < abs(mL) * 0.95:
                bonus += 0.5  # less lock at speed
            out["steer_angle"] = (base + bonus, f"|full|={mag:.3f} rad?")

    # Pedals and handbrake: 0..1 levels.
    for target, pattern, key in (
        ("throttle", THROTTLE_PATTERN, "full_throttle"),
        ("brake", BRAKE_PATTERN, "brake_moving"),
        ("handbrake", HANDBRAKE_PATTERN, "handbrake_stopped" if "handbrake_stopped" in m else "handbrake_moving"),
    ):
        if target != "handbrake" and kind != "f32":
            continue
        p = _pattern(s, pattern)
        if not p or p[0] < 0.8:
            continue
        r, noise, pm = p
        hi = pm.get(key)
        sc = r - noise
        in_range = all(-0.01 <= v <= 1.05 for v in pm.values())
        if in_range and hi is not None and 0.9 <= hi <= 1.05:
            sc += 1.0
        if all(abs(pm[l]) < 0.02 for l in pm if pattern[l] == 0.0):
            sc += 0.5  # released pedal / lever reads ~0
        if kind in ("bit", "u8") and all(v in (0.0, 1.0) for v in vals):
            sc += 0.5
        out[target] = (sc, f"on={hi:.3f}" if hi is not None else "")

    # Gear: small integers stepping up by one while accelerating.
    acc = s.events.get("accelerate_from_stop")
    if integral and acc and all(-2 <= v <= 12 for v in vals):
        diffs = [b - a for a, b in zip(acc, acc[1:]) if b != a]
        ups = sum(1 for d in diffs if d == 1)
        downs = sum(1 for d in diffs if d < 0)
        distinct = len(set(acc))
        cruise = mean("cruise_straight")
        static_ok = all(s.noise(l) == 0 for l in STOPPED if l in s.holds)
        if distinct >= 2 and ups >= 1 and downs <= 1 and ups >= len(diffs) - 1 and static_ok and (cruise is None or cruise >= 1):
            sc = min(distinct, 6) / 2.0 + (1.0 if downs == 0 else 0.0)
            rev, idle = mean("reverse_slow"), mean("idle_stopped")
            if rev is not None and cruise is not None and rev < cruise:
                sc += 1.0
            if idle is not None and idle in (0.0, 1.0):
                sc += 0.5
            out["gear"] = (sc, f"accel gears {sorted(set(int(v) for v in acc))}")

    # RPM: idles above zero, rises with throttle, drops at each upshift.
    if kind == "f32" and acc:
        idle, full = mean("idle_stopped"), mean("full_throttle")
        if idle is not None and full is not None and idle > 0 and full > idle * 1.2:
            plausible = (0.05 < idle < 1.5 and max(acc) < 2.0) or (300 < idle < 3000 and max(acc) < 20000)
            rng = max(acc) - min(acc)
            drops = sum(1 for a, b in zip(acc, acc[1:]) if rng > 0 and a - b > 0.15 * rng)
            if plausible and drops >= 1:
                sc = 1.0 + min(drops, 4) / 2.0 + (1.0 if s.noise("idle_stopped") < 0.1 * idle else 0.0)
                out["rpm"] = (sc, f"idle={idle:.3f} drops={drops}")

    # Speed: ~0 stopped, clearly non-zero moving, rising while accelerating.
    if kind == "f32":
        st = [abs(mean(l)) for l in STOPPED if mean(l) is not None]  # type: ignore[arg-type]
        mv = [abs(mean(l)) for l in MOVING if mean(l) is not None]  # type: ignore[arg-type]
        if st and mv and max(st) < max(0.3, 0.02 * max(mv)) and min(mv) > 1.0 and max(mv) < 400:
            rho = _spearman_time([abs(v) for v in acc]) if acc else 0.0
            sc = 2.0 + 2.0 * max(rho, 0.0)
            rev, cr = mean("reverse_slow"), mean("cruise_straight")
            if rev is not None and cr is not None and rev * cr < 0:
                sc += 0.5
            out["speed"] = (sc, f"cruise={cr if cr is not None else float('nan'):.2f} rho={rho:.2f}")

    # Per-wheel slip angle: flips sign between left and right turns at speed,
    # small when the wheel is steered but the car is stopped.
    if kind == "f32":
        p = _pattern(s, SLIP_ANGLE_PATTERN)
        lm, rm, ls = mean("steer_left_moving"), mean("steer_right_moving"), mean("steer_left_stopped")
        if p and abs(p[0]) > 0.8 and lm is not None and rm is not None and lm * rm < 0 and max(abs(lm), abs(rm)) < 1.6:
            r, noise, _ = p
            stopped_small = ls is not None and abs(ls) < 0.3 * abs(lm)
            if stopped_small:
                out["wheel_slip_angle"] = (abs(r) - noise + 1.0, f"turn={lm:.3f}/{rm:.3f}")

    # Per-wheel slip ratio: ~0 stopped and cruising, large braking / spinning.
    if kind == "f32":
        st = [abs(mean(l)) for l in STOPPED if mean(l) is not None]  # type: ignore[arg-type]
        cr = mean("cruise_straight")
        peaks = [abs(mean(l)) for l in ("brake_moving", "full_throttle", "handbrake_moving") if mean(l) is not None]  # type: ignore[arg-type]
        if st and cr is not None and peaks:
            peak = max(peaks)
            if peak > 3 * abs(cr) + 1e-3 and max(st) < 0.1 * peak and peak < 50:
                ratio = min(peak / (abs(cr) + 0.01), 10.0)
                lm, rm = mean("steer_left_moving"), mean("steer_right_moving")
                flips = lm is not None and rm is not None and lm * rm < 0 and min(abs(lm), abs(rm)) > 0.3 * peak
                if not flips:  # that is a slip angle
                    out["wheel_slip_ratio"] = (ratio / 5.0 + 1.0, f"peak={peak:.3f} cruise={cr:.3f}")

    # Suspension: steady at rest, a transient over the kerb / jump that settles.
    jump, kerb = s.events.get("jump"), s.events.get("kerb")
    if kind == "f32" and (jump or kerb):
        idle = mean("idle_stopped")
        quiet = max([s.noise(l) for l in STOPPED if l in s.holds] or [0.0])
        st_means = [mean(l) for l in STOPPED if mean(l) is not None]
        if idle is not None and st_means:
            amp_k, drift_k = _transient(kerb or [])
            amp_j, drift_j = _transient(jump or [])
            amp = max(amp_k, amp_j)
            spread_st = max(st_means) - min(st_means)  # type: ignore[type-var]
            if amp > 0 and spread_st < 0.3 * amp and max(drift_k, drift_j) < 0.5 * amp and amp > 5 * (quiet + 1e-9):
                cr = mean("cruise_straight")
                flat = cr is None or abs(cr - idle) < 0.3 * amp
                if flat:
                    sc = 1.0 + (1.0 if amp_k > 0 else 0.0) + (1.0 if amp_j > 0 else 0.0)
                    # Magnitude separates the two: compression is metres (or a
                    # 0..1 fraction), load is newtons (hundreds to thousands).
                    small = max(abs(v) for v in vals) < 2.0
                    out["wheel_compression"] = (sc + (1.0 if small else 0.0), f"rest={idle:.3f} amp={amp:.3f}")
                    if idle > 0 and jump and min(jump) < 0.25 * idle and jump[-1] > 0.5 * idle:
                        out["wheel_load"] = (sc + 1.0 + (0.0 if small else 1.0), f"rest={idle:.3f} min_in_jump={min(jump):.3f}")

    # Airborne: one value at every hold, another for a stretch of the jump.
    if jump and kind in ("bit", "u8", "i32", "f32") and integral:
        hold_vals = set(s.all_hold_values())
        if len(hold_vals) == 1:
            base = next(iter(hold_vals))
            run, settles = _pulse(jump, base)
            if 2 <= run <= 0.9 * len(jump) and settles:
                sc = 3.0 + (1.0 if kind == "bit" else 0.5 if kind == "u8" else 0.0)
                for other in ("accelerate_from_stop", "crash"):
                    if any(v != base for v in s.events.get(other, [])):
                        sc -= 1.0
                out["airborne"] = (sc, f"{run} samples in the air")

    # Collision: constant in every hold take, changes only in the crash.
    crash = s.events.get("crash")
    if crash and len(set(crash)) > 1:
        takes_const = all(len(set(t)) == 1 for takes in s.holds.values() for t in takes)
        quiet_events = [e for e in ("accelerate_from_stop",) if e in s.events]
        if takes_const and all(len(set(s.events[e])) == 1 for e in quiet_events):
            sc = 2.0 + (0.5 if len(set(s.events.get("jump", [0.0]))) == 1 else 0.0)
            sc += 0.5 if kind != "f32" else 0.0
            out["collision"] = (sc, f"crash range {min(crash):.3g}..{max(crash):.3g}")
    return out


@dataclass
class VehCandidate:
    target: str
    region: str
    offset: int
    kind: str
    score: float
    note: str
    means: Dict[str, float]
    replicas: List[str] = field(default_factory=list)

    @property
    def where(self) -> str:
        if self.kind == "bit":
            byte, bit = divmod(self.offset, 8)
            return f"{self.region}+{byte:X}.b{bit}"
        return f"{self.region}+{self.offset:X}"


def _series_for(takes: Sequence[Take], values: Dict[int, List[float]]) -> Series:
    """values: take index -> values (one per sample)."""
    holds: Dict[str, List[List[float]]] = {}
    events: Dict[str, List[float]] = {}
    for i, tk in enumerate(takes):
        v = values[i]
        if tk.label in EVENTS:
            events[tk.label] = v
        else:
            holds.setdefault(tk.label, []).append(v)
    return Series(holds, events)


def scan_vehicle(
    takes: Sequence[Take], regions: Dict[str, int], targets: Sequence[str] = TARGETS
) -> Dict[str, List[VehCandidate]]:
    """Rank candidate fields for every target over all regions."""
    want = set(targets)
    found: Dict[str, List[VehCandidate]] = {t: [] for t in targets}
    flat = [(ti, s) for ti, tk in enumerate(takes) for s in tk.snaps]
    for name, size in regions.items():
        blobs: List[bytes] = []
        for _, s in flat:
            off = s.regions[name][0]
            with open(s.bin_path, "rb") as f:
                f.seek(off)
                blobs.append(f.read(size))
        ref = blobs[0]
        changing = set()
        for b in blobs[1:]:
            if b == ref:
                continue
            for c in range(0, size, 64):
                if b[c : c + 64] != ref[c : c + 64]:
                    for k in range(c, min(c + 64, size)):
                        if b[k] != ref[k]:
                            changing.add(k)
        if not changing:
            continue
        slots = sorted({k & ~3 for k in changing if (k & ~3) + 4 <= size})
        f32s = [array.array("f", b[: size & ~3]) for b in blobs]
        i32s = [array.array("i", b[: size & ~3]) for b in blobs]
        if sys.byteorder != "little":
            for a in f32s + i32s:
                a.byteswap()

        def per_take(get) -> Dict[int, List[float]]:
            vals: Dict[int, List[float]] = {}
            for (ti, _), x in zip(flat, get):
                vals.setdefault(ti, []).append(x)
            return vals

        # 4-byte words with many distinct values hold a number, so their single
        # bytes and bits are rarely flags (e.g. the top byte of a float load).
        busy = {off for off in slots if len({a[off // 4] for a in i32s}) > 32}

        def add(kind: str, offset: int, series_vals: Sequence[float]) -> None:
            sr = _series_for(takes, per_take(series_vals))
            byte = offset // 8 if kind == "bit" else offset
            penalty = 2.0 if kind in ("u8", "bit") and (byte & ~3) in busy else 0.0
            for target, (sc, note) in score_field(sr, kind).items():
                sc -= penalty
                if target in want:
                    shown = {l: sr.mean(l) for l in SHOW[target] if sr.mean(l) is not None}
                    found[target].append(VehCandidate(target, name, offset, kind, sc, note, shown))  # type: ignore[arg-type]

        for off in slots:
            i = off // 4
            add("f32", off, [a[i] for a in f32s])
            iv = [a[i] for a in i32s]
            if all(-4 <= v <= 64 for v in iv):
                add("i32", off, iv)
        for k in sorted(changing):
            bv = [b[k] for b in blobs]
            distinct = len(set(bv))
            if distinct <= 16:
                add("u8", k, bv)
            if distinct <= 4:
                for bit in range(8):
                    col = [(v >> bit) & 1 for v in bv]
                    if len(set(col)) > 1:
                        add("bit", k * 8 + bit, col)
    for target, cands in found.items():
        best: Dict[Tuple[str, int], VehCandidate] = {}
        for c in cands:
            key = (c.region, c.offset // 8 if c.kind == "bit" else c.offset)
            if key not in best or c.score > best[key].score:
                best[key] = c
        ranked = sorted(best.values(), key=lambda c: (-c.score, c.region, c.offset))
        if target in PER_WHEEL:
            _group_wheels(ranked)
            ranked.sort(key=lambda c: (-c.score, c.region, c.offset))
        found[target] = ranked
    return found


def _region_stem(name: str) -> Tuple[str, Optional[int]]:
    """'veh+3A8>' -> ('veh+', 0x3A8): followed pointers in one array share a stem."""
    if name.endswith(">") and "+" in name:
        stem, _, off = name[:-1].rpartition("+")
        try:
            return stem + "+", int(off, 16)
        except ValueError:
            pass
    return name, None


def _group_wheels(cands: List[VehCandidate]) -> None:
    """Boost candidates that repeat per wheel: the same field in sibling
    objects (pointers 8 bytes apart), or at a fixed stride in one region."""
    by_key = {(c.region, c.offset): c for c in cands}
    for c in cands:
        reps: List[str] = []
        stem, ptr_off = _region_stem(c.region)
        if ptr_off is not None:
            for d in (-24, -16, -8, 8, 16, 24):
                other = by_key.get((f"{stem}{ptr_off + d:X}>", c.offset))
                if other is not None:
                    reps.append(other.where)
        for stride in range(4, 0x401, 4):
            row = [by_key.get((c.region, c.offset + k * stride)) for k in (-3, -2, -1, 1, 2, 3)]
            near = [o for o in row if o is not None]
            if len(near) >= 3:
                reps.extend(o.where for o in near)
                break
        c.replicas = sorted(set(reps))
        c.score += 0.25 * min(len(c.replicas), 3)


def cmd_vehicle(args) -> int:
    snaps, warnings = load_vehicle_snaps(args.snapshots)
    for w in warnings:
        print(f"WARNING: {w}")
    if not snaps:
        raise SystemExit(f"ERROR: no {VEHICLE_FORMAT} snapshots in {args.snapshots}")
    takes = vehicle_takes(snaps)
    regions, left_out = common_regions([s for tk in takes for s in tk.snaps])
    have = {tk.label for tk in takes}
    missing = [l for l in HOLDS + EVENTS if l not in have]
    print(
        f"{sum(len(tk.snaps) for tk in takes)} snapshots in {len(takes)} takes, vehicle {snaps[0].vehicle:#x}; "
        f"{len(regions)} regions ({sum(regions.values())} B) in every snapshot, {len(left_out)} left out"
    )
    if args.list:
        for tk in takes:
            print(f"  step {tk.step:2d} {tk.label:<22s} {len(tk.snaps):3d} samples")
        for n, sz in regions.items():
            print(f"  region {n:<24s} {sz:#x}")
    if missing:
        print(f"  labels not captured (their targets rank weaker or not at all): {', '.join(missing)}")
    targets = args.target or list(TARGETS)
    found = scan_vehicle(takes, regions, targets)
    for target in targets:
        cands = found[target]
        print(f"\n== {target}: {len(cands)} candidates")
        if not cands:
            continue
        cols = SHOW[target]
        print(f"  {'score':>5s} {'field':<28s} {'type':<4s} " + " ".join(f"{SHORT[c]:>10s}" for c in cols) + "  note")
        for c in cands[: args.limit]:
            vals = " ".join(f"{c.means[l]:10.4g}" if l in c.means else f"{'-':>10s}" for l in cols)
            rep = f"  x{len(c.replicas) + 1}: {', '.join(c.replicas[:3])}" if c.replicas else ""
            print(f"  {c.score:5.2f} {c.where:<28s} {c.kind:<4s} {vals}  {c.note}{rep}")
    _write_json(
        args,
        "vehicle_candidates.json",
        {
            t: [
                {"field": c.where, "region": c.region, "offset": c.offset, "type": c.kind, "score": round(c.score, 4), "note": c.note, "label_means": c.means, "replicas": c.replicas}
                for c in found[t][: args.limit]
            ]
            for t in targets
        },
    )
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def fmt_tod(sec: float) -> str:
    s = int(sec) % DAY_S
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _load(args) -> List[Snapshot]:
    snaps = load_snapshots(args.snapshots)
    err = check_same_layout(snaps)
    if err:
        raise SystemExit(f"ERROR: {err}")
    return snaps


def cmd_info(args) -> int:
    snaps = _load(args)
    base = snaps[0].meta.get("image_base", 0)
    print(f"{len(snaps)} snapshots in {args.snapshots}, image base {base:#x}")
    for r in snaps[0].meta["ranges"]:
        print(f"  range rva {r['rva']:#010x} size {r['size']:#x}")
    t0 = snaps[0].t_start
    for s in snaps:
        faults = sum(n for _, n in s.meta.get("faults", []))
        print(
            f"  snap {s.index:3d}  label={s.label:<7s} t={s.t_start - t0:8.2f}s read {s.t_end - s.t_start:6.2f}s "
            f"frame={s.meta.get('frame_index')} faults={faults} B"
        )
    return 0


def _write_json(args, name: str, obj) -> None:
    if not args.json:
        return
    out = gta6_paths.ensure_out_dir(args.out, args.game_dir)
    path = os.path.join(out, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    print(f"Wrote {path}")


def cmd_weather(args) -> int:
    snaps = _load(args)
    anchors = load_anchor_hashes(args.anchors)
    hints = parse_hints(args.weather)
    slots = scan_weather(snaps, anchors, args.window, hints)
    print(f"{len(slots)} u32 slots hold a weather anchor hash in at least one of {len(snaps)} snapshots")
    print(f"  {'rva':>10s} {'score':>5s} {'hits':>4s} {'chg':>3s} {'nbr':>3s} {'f01':>3s} {'mov':>3s}  values per snapshot")
    for s in slots[: args.limit]:
        print(
            f"  {s.rva:#010x} {s.score:5.1f} {s.hits:4d} {s.changes:3d} {s.neighbours:3d} {s.unit_floats:3d} {s.moving_floats:3d}  "
            + " | ".join(s.names)
        )
    _write_json(
        args,
        "weather_candidates.json",
        [
            {
                "rva": f"{s.rva:#x}",
                "score": s.score,
                "values": s.names,
                "changes": s.changes,
                "neighbours": s.neighbours,
                "unit_floats": s.unit_floats,
                "moving_floats": s.moving_floats,
                "hint_match": s.hint_match,
                "hint_miss": s.hint_miss,
            }
            for s in slots[: args.limit]
        ],
    )
    return 0


def cmd_clock(args) -> int:
    snaps = _load(args)
    hints = parse_hints(args.clock)
    cands = scan_clock(snaps, hints, args.max_spread, args.hint_tolerance, (args.min_ms, args.max_ms))
    groups = group_candidates(cands)
    print(
        f"{len(cands)} clock readings in {len(groups)} groups of moving fields over {len(snaps)} snapshots "
        f"(rate spread <= {args.max_spread}, {args.min_ms:g}..{args.max_ms:g} ms per game minute)"
    )
    print(f"  {'rva':>10s} {'layout':<15s} {'score':>5s} {'rate':>8s} {'spread':>6s} {'ms/gmin':>8s} {'paused ok/moved':>15s}  time of day per snapshot")
    for g, members in enumerate(groups[: args.limit]):
        print(f"  group {g}: moving field(s) " + ", ".join(f"{r:#010x}" for r in members[0].moving))
        for c in members[: args.alternatives]:
            ms = c.ms_per_game_minute
            print(
                f"  {c.rva:#010x} {c.layout:<15s} {c.score:5.1f} {c.rate:8.2f} {c.spread:6.2f} "
                f"{(f'{ms:8.0f}' if ms else '       -')} {c.paused_still:7d}/{c.paused_moved:<7d}  "
                + " ".join(fmt_tod(t) for t in c.tod)
            )
        if len(members) > args.alternatives:
            print(f"             ... {len(members) - args.alternatives} more readings of this group")
    cands = [c for members in groups[: args.limit] for c in members]
    _write_json(
        args,
        "clock_candidates.json",
        [
            {
                "rva": f"{c.rva:#x}",
                "moving_fields": [f"{r:#x}" for r in c.moving],
                "layout": c.layout,
                "score": c.score,
                "game_s_per_wall_s": c.rate,
                "rate_spread": c.spread,
                "ms_per_game_minute": c.ms_per_game_minute,
                "time_of_day": [fmt_tod(t) for t in c.tod],
                "paused_still": c.paused_still,
                "paused_moved": c.paused_moved,
                "hint_match": c.hint_match,
                "hint_miss": c.hint_miss,
            }
            for c in cands[: args.limit]
        ],
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    gta6_paths.add_path_args(ap, "state_scan_diff")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("snapshots", help="Folder with snap_<n>.bin/.json (e.g. D:\\GTA6-work\\T034\\scan1)")
        p.add_argument("--limit", type=int, default=40, help="Rows to print/write (default: %(default)s)")
        p.add_argument("--json", action="store_true", help="Also write the candidates as JSON to --out")

    p = sub.add_parser("info", help="List snapshots and check they cover the same ranges")
    p.add_argument("snapshots")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("weather", help="Slots holding weather name hashes, ranked by neighbourhood")
    common(p)
    p.add_argument("--anchors", required=True, help="time_weather_anchors.json from weather_time_inspect.py hashes --json")
    p.add_argument("--window", type=lambda s: int(s, 0), default=0x40, help="Neighbourhood half-width in bytes (default: 0x40)")
    p.add_argument("--weather", action="append", metavar="IDX=NAME", help="Known weather at snapshot IDX (repeatable)")
    p.set_defaults(func=cmd_weather)

    p = sub.add_parser("clock", help="Time-of-day candidates advancing with wall time")
    common(p)
    p.add_argument("--max-spread", type=float, default=1.5, help="Max ratio between fastest and slowest interval rate (default: %(default)s)")
    p.add_argument("--clock", action="append", metavar="IDX=HH:MM", help="In-game clock at snapshot IDX (repeatable)")
    p.add_argument("--alternatives", type=int, default=4, help="Readings printed per group (default: %(default)s)")
    p.add_argument("--min-ms", type=float, default=250.0, help="Slowest plausible clock: min ms per game minute (default: %(default)s)")
    p.add_argument("--max-ms", type=float, default=120000.0, help="Max ms per game minute (default: %(default)s; real time is 60000)")
    p.add_argument("--hint-tolerance", type=int, default=120, help="Seconds of game time a hint may be off (default: %(default)s)")
    p.set_defaults(func=cmd_clock)

    p = sub.add_parser("vehicle", help="Rank vehicle fields (wheelprobe snapshots) for the wheel/FFB study")
    common(p)
    p.add_argument("--target", action="append", choices=TARGETS, help="Only this target (repeatable; default: all)")
    p.add_argument("--list", action="store_true", help="Also list the takes and regions used")
    p.set_defaults(func=cmd_vehicle, limit=12)
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
