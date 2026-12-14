#!/usr/bin/env python3
"""
Full audio / movie census (docs/audio_movies_scripts.md): every AWC container in audio.rpf and
every Bink 2 video in movies.rpf, from headers and format chunks only.

Read-only. Archives are streamed in 64 MiB windows (audio, about 1-2 min for 28.5 GB) or
16 MiB windows (movies). No audio or video payload is read beyond format chunks, frame-index
tables and the plaintext metadata lists; nothing is decrypted. Outputs (TSV / JSON) go only
under --out, never inside the game directory.

Subcommands
  awc     Every `ADAT` container (validated with awc_inspect.parse_awc_header), plus every
          4 KiB-aligned nested `9FPR` header met on the way. Prints container / stream / codec /
          duration counts and one row per nested archive (AWC count vs entry_count). With
          --packs-at, the plaintext pack-name list is read and lined up with the nested archives
          in file order (pack name for archive k = line k of the list; Hypothesis, see the doc).
  lists   Inflate the plaintext metadata lists (consecutive 64 KiB zlib pieces) at given offsets;
          prints byte / line counts and printable ratio. Content is written only with --out.
  bink    Every Bink 2 (`KB2?`) header: size, frames, resolution, fps, flags, the 4-byte field
          at +0x2C, the audio-track block (rate / flags / ids) and the frame-index table check.

Examples (docs/audio_movies_scripts.md, Verification):
  python -B tools/av_census.py awc --packs-at 0xB01000
  python -B tools/av_census.py lists audio.rpf 0x7000 0x2E000 0x36000 0xB01000
  python -B tools/av_census.py bink

Ported from research scratch (research-2026-12-14, note 11) for T068. Python 3.13 stdlib only.
"""

from __future__ import annotations

import argparse
import bisect
import json
import os
import statistics
import struct
import sys
import zlib
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402
from awc_inspect import parse_awc_header, parse_format_0x76, parse_streamformat_0x48  # noqa: E402
from doc_verify_rpf9 import is_rpf9_header, parse_header  # noqa: E402

TOOL = "av_census"
WIN = 64 * 1024 * 1024
BUCKETS = ((1, "<1s"), (5, "1-5s"), (15, "5-15s"), (60, "15-60s"), (180, "1-3min"),
           (600, "3-10min"), (1800, "10-30min"), (3600, "30-60min"))


def dur_bucket(sec: float) -> str:
    for lim, name in BUCKETS:
        if sec < lim:
            return name
    return ">=60min"


def _fmt(c: Counter, n: int = 0) -> str:
    items = c.most_common(n) if n else c.most_common()
    return ", ".join(f"{k} x{v:,}" for k, v in items)


# ---------------------------------------------------------------------------
# AWC census
# ---------------------------------------------------------------------------

class AwcCensus:
    """Streaming census of AWC containers and nested RPF9 headers in one archive."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.size = os.path.getsize(path)
        self.fh = open(path, "rb")
        self.c: Dict[str, Counter] = defaultdict(Counter)
        self.containers: List[Dict[str, object]] = []
        self.nested: List[Tuple[int, Dict[str, object]]] = []
        self.inner_hits = 0
        self.res_seconds = 0.0
        self.sf_seconds = 0.0
        self.res_bytes = 0
        self.res_samples = Counter()   # codec -> samples (for byte rates)
        self.res_dbytes = Counter()    # codec -> data chunk bytes
        self.longest: List[Tuple[float, int, int, int]] = []  # (seconds, awc_off, entries, stereo entries)

    def read_at(self, off: int, n: int) -> bytes:
        self.fh.seek(off)
        return self.fh.read(n)

    def handle(self, off: int) -> Optional[int]:
        """Parse one container at `off`; returns its extent, or None (rejected)."""
        hdr = self.read_at(off, 16)
        _, vf, scnt, hsz = struct.unpack("<4sIII", hdr)
        if (vf & 0xFFFF) != 1 or scnt == 0 or scnt > 65535 or hsz < 16 or hsz > 24 + 66 * scnt:
            self.c["rejected"]["empty-or-prefilter" if scnt == 0 else "prefilter"] += 1
            if scnt == 0 and (vf & 0xFFFF) == 1:
                self.c["empty"][f"0x{off:X} flags=0x{vf >> 16:04X} hdr=0x{hsz:X}"] += 1
            return None
        awc = parse_awc_header(self.read_at(off, hsz), 0)
        if awc is None:
            self.c["rejected"]["parse"] += 1
            return None
        flags = awc["flags"]
        fl = f"0x{flags:04X}"
        extent = hsz
        want = []
        for st in awc["streams"]:
            for tag, (co, cs) in st["chunks"].items():
                extent = max(extent, co + cs)
                if tag in (0x76, 0x48):
                    want.append((co, cs))
        # format chunks: one bounded read when they sit close together, else one read each
        lo = min((o for o, _ in want), default=0)
        hi = max((o + s for o, s in want), default=0)
        blob = self.read_at(off + lo, hi - lo) if want and hi - lo <= (32 << 20) else None

        def chunk(co: int, n: int) -> bytes:
            return blob[co - lo:co - lo + n] if blob is not None else self.read_at(off + co, n)
        for st in awc["streams"]:
            if 0x76 in st["chunks"] and st["format"] is None and st["chunks"][0x76][1] >= 32:
                st["format"] = parse_format_0x76(chunk(st["chunks"][0x76][0], 32))
            if 0x48 in st["chunks"] and st["streamformat"] is None and st["chunks"][0x48][1] >= 12:
                st["streamformat"] = parse_streamformat_0x48(chunk(*st["chunks"][0x48]))
        self.c["flags"][fl] += 1
        self.c["flags_streams"][fl] += len(awc["streams"])
        self.c["align"]["4K" if off % 4096 == 0 else ("16" if off % 16 == 0 else "odd")] += 1
        n_anim = 0
        tot = 0.0
        for st in awc["streams"]:
            if 0x5C in st["chunks"]:
                n_anim += 1
            fm, sf = st["format"], st["streamformat"]
            if fm:
                sr, ch, name = fm["sample_rate"], fm["channels"], fm["codec_name"]
                self.c["codec"][name] += 1
                self.c["codec_where"][f"{name}:{fl}"] += 1
                self.c["sr"][sr] += 1
                self.c["codec_sr_ch"][f"{name}/{sr}/{ch}ch"] += 1
                self.c["loop"]["loop" if fm["loop_point"] >= 0 else "oneshot"] += 1
                d = fm["samples"] / sr if sr else 0.0
                self.c["dur"][dur_bucket(d)] += 1
                self.res_seconds += d
                tot += d
                self.res_samples[name] += fm["samples"] * max(1, ch)
                self.res_dbytes[name] += st["chunks"].get(0x55, (0, 0))[1]
            elif sf:
                ents = sf["channel_entries"]
                self.c["sf_entries"][len(ents)] += 1
                self.c["sf_block_size"][f"0x{sf['block_size']:X}"] += 1
                for e in ents:
                    self.c["sf_codec_sr_ch"][f"{e['codec_name']}/{e['sample_rate']}/{e['channels']}ch"] += 1
                d = max(((e["samples"] / e["sample_rate"]) if e["sample_rate"] else 0.0) for e in ents) if ents else 0.0
                self.c["sf_dur"][dur_bucket(d)] += 1
                self.sf_seconds += d
                tot += d
                self.longest.append((d, off, len(ents), sum(1 for e in ents if e["channels"] == 2)))
        self.containers.append({"offset": off, "flags": flags, "streams": len(awc["streams"]), "extent": extent,
                                "seconds": tot, "anim": n_anim, "streamed": any(s["streamformat"] for s in awc["streams"])})
        return extent

    def run(self, max_bytes: int = 0, progress: bool = True) -> None:
        end = self.size if not max_bytes else min(self.size, max_bytes)
        pos = 0
        next_valid = 0
        while pos < end:
            buf = self.read_at(pos, min(WIN + 16, end - pos))
            if not buf:
                break
            lim = min(len(buf), WIN)
            # nested RPF9 headers (4 KiB aligned) and the root header
            i = buf.find(b"9FPR", 0, lim)
            while 0 <= i < lim:
                a = pos + i
                if a % 0x1000 == 0 and len(buf) >= i + 0x40:
                    h = parse_header(buf[i:i + 0x40])
                    if is_rpf9_header(h):
                        if a == 0:
                            self.root = h
                        else:
                            self.nested.append((a, h))
                i = buf.find(b"9FPR", i + 4, lim)
            i = buf.find(b"ADAT", 0, lim + 3)
            while 0 <= i < lim:
                a = pos + i
                if a < next_valid:
                    self.inner_hits += 1
                else:
                    ext = self.handle(a)
                    if ext:
                        next_valid = a + ext
                i = buf.find(b"ADAT", i + 4, lim + 3)
            pos += WIN
            if progress and (pos // WIN) % 64 == 0:
                print(f"  ... {pos / 1024 ** 3:5.1f} GiB, {len(self.containers):,} AWCs", file=sys.stderr, flush=True)
        self.fh.close()

    def per_nested(self) -> List[Dict[str, object]]:
        starts = [o for o, _ in self.nested]
        rows = [{"offset": o, "entries": h["entry_count"], "sub_flags": h["sub_flags"], "version_flags": h["version_flags"],
                 "key_id": h["key_id"], "awc": 0, "empty": 0, "streams": 0, "bytes": 0, "res_s": 0.0, "sf_s": 0.0,
                 "anim": 0, "flags": Counter()} for o, h in self.nested]
        for c in self.containers:
            k = bisect.bisect_right(starts, c["offset"]) - 1
            if k < 0:
                continue
            r = rows[k]
            r["awc"] += 1
            r["streams"] += c["streams"]
            r["bytes"] += c["extent"]
            r["anim"] += c["anim"]
            r["flags"][f"{c['flags']:04X}"] += 1
            r["sf_s" if c["streamed"] else "res_s"] += c["seconds"]
        for key in self.c["empty"]:
            off = int(key.split()[0], 16)
            k = bisect.bisect_right(starts, off) - 1
            if k >= 0:
                rows[k]["empty"] += 1
        return rows


def read_zlib_list(path: str, off: int, max_bytes: int = 4 << 20) -> Tuple[bytes, int]:
    """Inflate consecutive 64 KiB zlib pieces starting at `off`. Returns (bytes, pieces)."""
    with open(path, "rb") as f:
        f.seek(off)
        data = f.read(max_bytes)
    pos, n, res = 0, 0, bytearray()
    while pos < len(data) - 2 and data[pos] == 0x78:
        d = zlib.decompressobj()
        try:
            part = d.decompress(data[pos:])
        except zlib.error:
            break
        res += part
        if not d.eof:
            break
        pos = len(data) - len(d.unused_data)
        n += 1
        if len(part) < 0x10000:
            break
        while pos < len(data) and data[pos] == 0:
            pos += 1
    return bytes(res), n


def list_lines(b: bytes) -> List[str]:
    return [x.strip() for x in b.decode("utf-8", "replace").replace("\0", "\n").splitlines() if x.strip()]


def cmd_awc(args: argparse.Namespace) -> int:
    path = gta6_paths.resolve_archive(args.rpf, args.game_dir, "audio.rpf")
    cen = AwcCensus(path)
    cen.run(int(args.max_gb * (1 << 30)) if args.max_gb else 0, progress=not args.quiet)
    c = cen.c
    n_streams = sum(x["streams"] for x in cen.containers)
    ext = sum(x["extent"] for x in cen.containers)
    print(f"== {os.path.basename(path)}: size {cen.size:,} B")
    print(f"AWC containers parsed: {len(cen.containers):,}; streams: {n_streams:,}; extents {ext:,} B "
          f"({100.0 * ext / cen.size:.2f}% of the archive); ADAT hits inside an extent skipped: {cen.inner_hits}")
    print(f"Empty AWCs (stream_count 0): {sum(c['empty'].values())} {list(c['empty'])}; other rejects: "
          f"{dict((k, v) for k, v in c['rejected'].items() if k != 'empty-or-prefilter')}")
    print(f"Container alignment: {dict(c['align'])}")
    print(f"flags: {_fmt(c['flags'])}")
    print(f"streams per flags: {_fmt(c['flags_streams'])}")
    print(f"Max streams in one container: {max((x['streams'] for x in cen.containers), default=0):,}")
    print("Resident streams (0x76):")
    print(f"  codec: {_fmt(c['codec'])}")
    print(f"  codec by container flags: {_fmt(c['codec_where'])}")
    print(f"  sample rate: {_fmt(c['sr'])}")
    print(f"  codec/rate/channels: {_fmt(c['codec_sr_ch'])}")
    print(f"  loop: {_fmt(c['loop'])}")
    print(f"  durations: {_fmt(c['dur'])}; total {cen.res_seconds / 3600:,.1f} h")
    rates = ", ".join(f"{k} {cen.res_dbytes[k] / cen.res_samples[k]:.4f}" for k in cen.res_samples if cen.res_samples[k])
    print(f"  data bytes per sample (0x55 size / samples x channels): {rates}")
    print("Streamed containers (0x48):")
    print(f"  channel entries per container: {dict(sorted(c['sf_entries'].items()))}")
    print(f"  entry codec/rate/channels: {_fmt(c['sf_codec_sr_ch'])}")
    print(f"  block size: {_fmt(c['sf_block_size'])}")
    print(f"  durations (longest entry): {_fmt(c['sf_dur'])}; total {cen.sf_seconds / 3600:,.1f} h")
    top = sorted(cen.longest, reverse=True)[: args.top]
    print("  longest: " + "; ".join(f"0x{o:X} {d:,.0f} s ({n} entr., {s} stereo)" for d, o, n, s in top))
    root = getattr(cen, "root", None)
    print(f"Root header: entry_count {root['entry_count'] if root else '?'}; nested RPF9 headers (4 KiB aligned): "
          f"{len(cen.nested)}")
    if cen.nested:
        hc = Counter((f"0x{h['key_id']:08X}", f"0x{h['sub_flags']:08X}", f"0x{h['version_flags']:08X}") for _, h in cen.nested)
        print("  key_id/sub_flags/version_flags: " + _fmt(hc))
        rows = cen.per_nested()
        packs: List[str] = []
        if args.packs_at:
            b, _ = read_zlib_list(path, int(args.packs_at, 16))
            packs = list_lines(b)
            print(f"  pack-name list at {args.packs_at}: {len(b):,} B, {len(packs)} lines")
        wave = [r for r in rows if r["awc"] or r["empty"]]
        print(f"  nested archives holding AWCs: {len(wave)}; sum entry_count {sum(r['entries'] for r in wave):,}; "
              f"sum AWCs {sum(r['awc'] for r in wave):,} + empty {sum(r['empty'] for r in wave)}; "
              f"entry_count == AWCs + empty in {sum(1 for r in wave if r['entries'] == r['awc'] + r['empty'])}/{len(wave)}")
        print(f"  {'k':>3} {'offset':>12} {'entries':>7} {'awc':>5} {'streams':>8} {'MB':>8} {'res_h':>8} {'str_h':>7} "
              f"{'anim':>7} flags  pack (by list order)")
        for k, r in enumerate(rows):
            name = packs[k - 1] if packs and 1 <= k <= len(packs) else "-"
            print(f"  {k:3d} {r['offset']:#12x} {r['entries']:7d} {r['awc']:5d} {r['streams']:8,d} "
                  f"{r['bytes'] / 2 ** 20:8.1f} {r['res_s'] / 3600:8.2f} {r['sf_s'] / 3600:7.2f} {r['anim']:7,d} "
                  + ",".join(f"{f}x{n}" for f, n in sorted(r["flags"].items())) + f"  {name}")
    if args.out:
        od = gta6_paths.ensure_out_dir(args.out, args.game_dir)
        with open(os.path.join(od, "awc_containers.tsv"), "w", encoding="utf-8", newline="\n") as f:
            f.write("offset\tflags\tstreams\textent\tseconds\tanim5C\tstreamed\n")
            for x in cen.containers:
                f.write(f"0x{x['offset']:X}\t0x{x['flags']:04X}\t{x['streams']}\t{x['extent']}\t{x['seconds']:.3f}\t"
                        f"{x['anim']}\t{int(x['streamed'])}\n")
        with open(os.path.join(od, "awc_summary.json"), "w", encoding="utf-8") as f:
            json.dump({k: dict(v) for k, v in c.items()}, f, indent=1, default=str)
        print(f"Written: awc_containers.tsv, awc_summary.json under {od}")
    return 0


def cmd_lists(args: argparse.Namespace) -> int:
    path = gta6_paths.resolve_archive(args.rpf, args.game_dir, "audio.rpf")
    od = gta6_paths.ensure_out_dir(args.out, args.game_dir) if args.out else None
    for spec in args.offsets:
        off = int(spec, 16)
        b, n = read_zlib_list(path, off)
        pr = sum(1 for ch in b if 32 <= ch < 127 or ch in (0, 9, 10, 13)) / max(1, len(b))
        print(f"0x{off:X}: zlib pieces {n}; {len(b):,} B; lines {len(list_lines(b)):,}; printable {pr:.3f}")
        if od:
            with open(os.path.join(od, f"list_{off:X}.txt"), "wb") as f:
                f.write(b)
    if od:
        print(f"Written under {od}")
    return 0


# ---------------------------------------------------------------------------
# Bink 2 census
# ---------------------------------------------------------------------------

def parse_bink2(head: bytes, tail: bytes, off: int, size: int) -> Optional[Dict[str, object]]:
    """Bink 2 header at `off`. head = 44 header bytes; tail = the bytes that follow (at least
    8 + 12*tracks + 4*(frames+1)). The extra field E (0/4/8 B after audio_tracks) is chosen so
    that frame_index[0] & ~1 == the header length."""
    if len(head) < 44 or head[:3] != b"KB2" or not (0x61 <= head[3] <= 0x7A):
        return None
    fs, nf, maxf, nf2, w, hgt, fn, fd, flags, nat = struct.unpack_from("<10I", head, 4)
    total = fs + 8
    if (nf == 0 or nf != nf2 or w < 16 or hgt < 16 or w > 16384 or hgt > 16384 or fn == 0 or fd == 0
            or nat > 64 or off + total > size or total < 44):
        return None
    rec: Dict[str, object] = {"offset": off, "fourcc": head[:4].decode(), "size": total, "frames": nf, "width": w,
                              "height": hgt, "fps": f"{fn}/{fd}", "duration_s": nf * fd / fn, "flags": flags,
                              "audio_tracks": nat, "extra_len": None, "extra": None, "tracks": [], "keyframes": None,
                              "index_ok": None}
    for e in (0, 4, 8):
        p = e + 12 * nat
        if p + 4 * (nf + 1) > len(tail):
            continue
        if (struct.unpack_from("<I", tail, p)[0] & ~1) == 44 + p + 4 * (nf + 1):
            rec["extra_len"] = e
            break
    e = rec["extra_len"]
    if e is None:
        return rec
    if e:
        rec["extra"] = "0x" + "".join(f"{x:08X}" for x in struct.unpack_from(f"<{e // 4}I", tail, 0))
    p = e + 4 * nat
    for t in range(nat):
        sr, af = struct.unpack_from("<HH", tail, p + 4 * t)
        rec["tracks"].append({"sample_rate": sr, "flags": af, "channels": 2 if af & 0x2000 else 1,
                              "dct": bool(af & 0x1000)})
    p += 4 * nat
    for t, tid in enumerate(struct.unpack_from(f"<{nat}I", tail, p) if nat else ()):
        rec["tracks"][t]["id"] = tid
    p += 4 * nat
    idx = struct.unpack_from(f"<{nf + 1}I", tail, p)
    rec["keyframes"] = sum(1 for x in idx[:nf] if x & 1)
    rec["index_ok"] = (idx[nf] & ~1) <= total
    return rec


def scan_bink(path: str) -> Tuple[int, List[Dict[str, object]], int]:
    """Walk the archive video by video. Returns (size, videos, lead bytes before the first)."""
    size = os.path.getsize(path)
    vids: List[Dict[str, object]] = []
    with open(path, "rb") as f:
        pos = 0
        while pos < size:
            f.seek(pos)
            buf = f.read(16 * 1024 * 1024 + 4)
            if not buf:
                break
            found = None
            i = buf.find(b"KB2")
            while 0 <= i < min(len(buf), 16 * 1024 * 1024):
                f.seek(pos + i)
                head = f.read(44)
                if len(head) == 44 and head[:3] == b"KB2":
                    nf, nat = struct.unpack_from("<I", head, 8)[0], struct.unpack_from("<I", head, 40)[0]
                    if 0 < nf < 10_000_000 and nat <= 64:
                        tail = f.read(8 + 12 * nat + 4 * (nf + 1) + 8)
                        found = parse_bink2(head, tail, pos + i, size)
                        if found:
                            break
                i = buf.find(b"KB2", i + 1)
            if not found:
                pos += 16 * 1024 * 1024
                continue
            vids.append(found)
            pos = found["offset"] + found["size"]
    lead = vids[0]["offset"] if vids else 0
    return size, vids, lead


def cmd_bink(args: argparse.Namespace) -> int:
    path = gta6_paths.resolve_archive(args.rpf, args.game_dir, "movies.rpf")
    size, vids, lead = scan_bink(path)
    payload = sum(v["size"] for v in vids)
    gaps = sum(vids[k]["offset"] - (vids[k - 1]["offset"] + vids[k - 1]["size"]) for k in range(1, len(vids)))
    tail = size - (vids[-1]["offset"] + vids[-1]["size"]) if vids else size
    durs = [v["duration_s"] for v in vids]
    print(f"== {os.path.basename(path)}: size {size:,} B; videos {len(vids)}; 4 KiB-aligned "
          f"{sum(1 for v in vids if v['offset'] % 4096 == 0)}")
    print(f"Bytes: payload {payload:,} + lead {lead:,} + gaps {gaps:,} + tail {tail:,} = {payload + lead + gaps + tail:,}")
    print(f"fourcc: {_fmt(Counter(v['fourcc'] for v in vids))}; fps: {_fmt(Counter(v['fps'] for v in vids))}")
    print(f"resolutions ({len(set((v['width'], v['height']) for v in vids))}): "
          + _fmt(Counter(f"{v['width']}x{v['height']}" for v in vids)))
    if durs:
        print(f"duration: total {sum(durs):,.2f} s; min {min(durs):.2f}; median {statistics.median(durs):.2f}; "
              f"mean {statistics.mean(durs):.2f}; max {max(durs):.2f}")
    print(f"extra field length after audio_tracks (frame-index check): {_fmt(Counter(str(v['extra_len']) for v in vids))}")
    print(f"extra field values: {_fmt(Counter(str(v['extra']) + ' ' + str(v['fourcc']) for v in vids))}")
    print(f"frame index last entry <= size: {_fmt(Counter(str(v['index_ok']) for v in vids))}")
    print(f"audio tracks per video: {dict(sorted(Counter(v['audio_tracks'] for v in vids).items()))}")
    trs = [t for v in vids for t in v["tracks"]]
    print(f"tracks: {len(trs)}; rate/channels/dct/flags: "
          + _fmt(Counter(f"{t['sample_rate']}/{t['channels']}ch/{'dct' if t['dct'] else 'rdft'}/0x{t['flags']:04X}" for t in trs)))
    print("track id sets (2+ tracks): " + _fmt(Counter(tuple(t.get("id") for t in v["tracks"]) for v in vids
                                                        if v["audio_tracks"] >= 2)))
    print(f"alpha (flags & 0x00100000): {sum(1 for v in vids if v['flags'] & 0x00100000)}; flags low bit vs audio: "
          + _fmt(Counter(f"bit0={v['flags'] & 1} audio={'yes' if v['audio_tracks'] else 'no'}" for v in vids)))
    if args.out:
        od = gta6_paths.ensure_out_dir(args.out, args.game_dir)
        with open(os.path.join(od, "bink_videos.tsv"), "w", encoding="utf-8", newline="\n") as f:
            f.write("idx\toffset\tfourcc\tsize\tframes\tw\th\tfps\tdur_s\tflags\ttracks\textra\ttrack_fmt\tkeyframes\n")
            for n, v in enumerate(vids):
                tr = ";".join(f"{t['sample_rate']}/{t['channels']}ch/0x{t['flags']:04X}/id{t.get('id')}" for t in v["tracks"])
                f.write(f"{n}\t0x{v['offset']:X}\t{v['fourcc']}\t{v['size']}\t{v['frames']}\t{v['width']}\t{v['height']}\t"
                        f"{v['fps']}\t{v['duration_s']:.3f}\t0x{v['flags']:08X}\t{v['audio_tracks']}\t{v['extra']}\t{tr}\t"
                        f"{v['keyframes']}\n")
        print(f"Written: bink_videos.tsv under {od}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Full AWC / Bink 2 census of audio.rpf and movies.rpf (read-only).",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("awc", help="Every AWC container + nested RPF9 header in audio.rpf")
    a.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("audio.rpf"))
    a.add_argument("--packs-at", metavar="HEXOFF", help="Offset of the plaintext pack-name list (e.g. 0xB01000)")
    a.add_argument("--max-gb", type=float, default=0, help="Stop after this many GiB (0 = whole archive)")
    a.add_argument("--top", type=int, default=7, help="Longest streamed containers printed")
    a.add_argument("--quiet", action="store_true", help="No progress lines on stderr")
    gta6_paths.add_out_arg(a, TOOL, "awc", flags=("--out",), optional_value=True,
                           help_text="Also write awc_containers.tsv / awc_summary.json")
    gta6_paths.add_game_dir_arg(a, suppress=True)
    a.set_defaults(func=cmd_awc)
    lp = sub.add_parser("lists", help="Inflate plaintext metadata lists at given offsets (counts only)")
    lp.add_argument("rpf", help="Archive (e.g. audio.rpf), absolute or relative to --game-dir")
    lp.add_argument("offsets", nargs="+", help="Hex offsets of the first zlib piece")
    gta6_paths.add_out_arg(lp, TOOL, "lists", flags=("--out",), optional_value=True,
                           help_text="Also write the inflated lists")
    gta6_paths.add_game_dir_arg(lp, suppress=True)
    lp.set_defaults(func=cmd_lists)
    b = sub.add_parser("bink", help="Every Bink 2 header in movies.rpf")
    b.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("movies.rpf"))
    gta6_paths.add_out_arg(b, TOOL, "bink", flags=("--out",), optional_value=True,
                           help_text="Also write bink_videos.tsv")
    gta6_paths.add_game_dir_arg(b, suppress=True)
    b.set_defaults(func=cmd_bink)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
