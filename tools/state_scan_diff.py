#!/usr/bin/env python3
"""Find live clock and weather state in title memory snapshots (offline).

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
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
