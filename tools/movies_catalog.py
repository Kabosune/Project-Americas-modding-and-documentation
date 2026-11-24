#!/usr/bin/env python3
"""Stream-scan GTA VI movies.rpf (or any RPF archive) and catalog all Bink 2 (KB2*) videos.

Reads the archive chunk-by-chunk with low memory usage (~16 MB) and validates
full Bink 2 headers to avoid false positives inside video bitstreams.
"""

import argparse
import csv
import json
import os
import statistics
import struct
import time
from collections import Counter

import gta6_paths

TOOL = "movies_catalog"


HEADER_SIZE = 44  # 4-byte FourCC + 10 uint32 fields through num_audio_tracks
CHUNK_SIZE = 16 * 1024 * 1024  # 16 MB streaming window


def parse_kb2_header(buf: bytes, off: int, abs_off: int, archive_size: int):
    """Validate and parse a Bink 2 (KB2*) header at buf[off:]."""
    if off + HEADER_SIZE > len(buf):
        return None
    fourcc_bytes = buf[off : off + 4]
    if fourcc_bytes[:3] != b"KB2" or not (0x20 <= fourcc_bytes[3] < 0x7F):
        return None

    (
        file_size,
        frame_count,
        max_frame_size,
        frame_count_2,
        width,
        height,
        fps_num,
        fps_den,
        flags,
        audio_tracks,
    ) = struct.unpack_from("<10I", buf, off + 4)

    total_size = file_size + 8
    if (
        frame_count == 0
        or frame_count != frame_count_2
        or frame_count > 10_000_000
        or width < 16
        or width > 16384
        or height < 16
        or height > 16384
        or fps_num == 0
        or fps_den == 0
        or fps_num / fps_den > 1000.0
        or total_size < HEADER_SIZE
        or abs_off + total_size > archive_size
        or audio_tracks > 64
    ):
        return None

    fps = fps_num / fps_den
    duration = frame_count / fps
    return {
        "offset": abs_off,
        "fourcc": fourcc_bytes.decode("ascii"),
        "size": total_size,
        "frames": frame_count,
        "max_frame_size": max_frame_size,
        "width": width,
        "height": height,
        "fps_num": fps_num,
        "fps_den": fps_den,
        "fps": round(fps, 6),
        "duration_s": round(duration, 4),
        "flags": flags,
        "audio_tracks": audio_tracks,
    }


def scan_movies(rpf_path: str):
    """Stream-scan the entire RPF file and return list of validated KB2 video entries."""
    archive_size = os.path.getsize(rpf_path)
    videos = []
    overlap = HEADER_SIZE
    next_valid_off = 0

    with open(rpf_path, "rb") as f:
        base_off = 0
        while base_off < archive_size:
            # Fast-forward past already-confirmed video payload if it spans past this chunk
            if next_valid_off > base_off:
                base_off = next_valid_off
                if base_off >= archive_size:
                    break
                f.seek(base_off)

            to_read = min(CHUNK_SIZE + overlap, archive_size - base_off)
            buf = f.read(to_read)
            if not buf:
                break

            search_limit = min(len(buf), CHUNK_SIZE)
            pos = 0
            while pos < search_limit:
                idx = buf.find(b"KB2", pos, search_limit + 3)
                if idx == -1 or idx >= search_limit:
                    break
                abs_off = base_off + idx
                if abs_off < next_valid_off:
                    pos = idx + 3
                    continue
                entry = parse_kb2_header(buf, idx, abs_off, archive_size)
                if entry is None:
                    pos = idx + 3
                    continue
                videos.append(entry)
                next_valid_off = abs_off + entry["size"]
                # Advance pos inside current buffer if next_valid_off is still within this chunk
                if next_valid_off < base_off + search_limit:
                    pos = next_valid_off - base_off
                else:
                    break

            base_off += CHUNK_SIZE

    return archive_size, videos


def summarize(archive_size: int, videos: list):
    total_video_bytes = sum(v["size"] for v in videos)
    total_duration_s = sum(v["duration_s"] for v in videos)
    durations = [v["duration_s"] for v in videos]
    sizes = [v["size"] for v in videos]

    fourccs = Counter(v["fourcc"] for v in videos)
    resolutions = Counter(f"{v['width']}x{v['height']}" for v in videos)
    fps_counts = Counter(f"{v['fps_num']}/{v['fps_den']} ({v['fps']:.3f} fps)" for v in videos)
    audio_counts = Counter(v["audio_tracks"] for v in videos)
    flags_counts = Counter(f"0x{v['flags']:08X}" for v in videos)
    aligned_4k = sum(1 for v in videos if (v["offset"] & 0xFFF) == 0)

    return {
        "archive_size": archive_size,
        "video_count": len(videos),
        "aligned_4k_count": aligned_4k,
        "total_video_bytes": total_video_bytes,
        "archive_coverage_pct": round(100.0 * total_video_bytes / archive_size, 2) if archive_size else 0.0,
        "total_duration_s": round(total_duration_s, 2),
        "duration_min_s": round(min(durations), 3) if durations else 0.0,
        "duration_max_s": round(max(durations), 3) if durations else 0.0,
        "duration_median_s": round(statistics.median(durations), 3) if durations else 0.0,
        "duration_mean_s": round(statistics.mean(durations), 3) if durations else 0.0,
        "size_min_bytes": min(sizes) if sizes else 0,
        "size_max_bytes": max(sizes) if sizes else 0,
        "fourccs": dict(fourccs.most_common()),
        "resolutions": dict(resolutions.most_common()),
        "frame_rates": dict(fps_counts.most_common()),
        "audio_tracks": dict(sorted(audio_counts.items())),
        "flags": dict(flags_counts.most_common()),
    }


def main():
    ap = argparse.ArgumentParser(description="Catalog all Bink 2 (KB2*) videos in GTA6 movies.rpf")
    ap.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("movies.rpf"))
    gta6_paths.add_path_args(ap, TOOL, out_help="Base directory for bare --json/--csv/--extract")
    ap.add_argument("--list", action="store_true", help="Print per-video listing")
    ap.add_argument("--limit", type=int, default=25, help="Max videos to display with --list (0 = all)")
    ap.add_argument("--json", dest="json_out", nargs="?", const="", default=None, metavar="PATH",
                    help="Write JSON catalog to PATH (bare flag: <out>\\movies_catalog.json)")
    ap.add_argument("--csv", dest="csv_out", nargs="?", const="", default=None, metavar="PATH",
                    help="Write CSV catalog to PATH (bare flag: <out>\\movies_catalog.csv)")
    ap.add_argument("--extract", nargs="?", const="", default=None, metavar="DIR",
                    help="Extract .bk2 files to DIR (bare flag: <out>\\bk2)")
    ap.add_argument("--extract-limit", type=int, default=5, help="Max videos to extract with --extract (0 = all)")
    args = ap.parse_args()
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, "movies.rpf")
    # Bare flags (const "") resolve under --out; omitted flags (None) disable that output.
    if args.json_out == "":
        args.json_out = os.path.join(args.out, "movies_catalog.json")
    if args.csv_out == "":
        args.csv_out = os.path.join(args.out, "movies_catalog.csv")
    if args.extract == "":
        args.extract = os.path.join(args.out, "bk2")
    for p in (args.json_out, args.csv_out):
        if p:
            gta6_paths.ensure_parent_dir(p, args.game_dir)
    if args.extract:
        gta6_paths.check_out_path(args.extract, args.game_dir)

    t0 = time.perf_counter()
    archive_size, videos = scan_movies(args.rpf)
    elapsed = time.perf_counter() - t0
    stats = summarize(archive_size, videos)

    print(f"Scanned {args.rpf} ({archive_size:,} bytes / {archive_size / 1024**3:.3f} GiB) in {elapsed:.2f}s")
    print(f"Total KB2 videos   : {stats['video_count']:,} ({stats['aligned_4k_count']:,} 4KB-aligned)")
    print(
        f"Total video payload: {stats['total_video_bytes']:,} bytes "
        f"({stats['total_video_bytes'] / 1024**3:.3f} GiB, {stats['archive_coverage_pct']:.2f}% of archive)"
    )
    tot_m, tot_s = divmod(stats["total_duration_s"], 60)
    tot_h, tot_m = divmod(tot_m, 60)
    print(
        f"Total duration     : {stats['total_duration_s']:,.2f}s ({int(tot_h)}h {int(tot_m):02d}m {tot_s:05.2f}s) "
        f"[min={stats['duration_min_s']:.2f}s, median={stats['duration_median_s']:.2f}s, "
        f"mean={stats['duration_mean_s']:.2f}s, max={stats['duration_max_s']:.2f}s]"
    )
    print(f"Size range         : {stats['size_min_bytes']:,} B .. {stats['size_max_bytes']:,} B ({stats['size_max_bytes']/1024**2:.2f} MiB)")

    print("\nFourCC variants:")
    for k, v in stats["fourccs"].items():
        print(f"  {k}: {v:,}")

    print("\nResolutions:")
    for k, v in stats["resolutions"].items():
        print(f"  {k:12s}: {v:,}")

    print("\nFrame rates:")
    for k, v in stats["frame_rates"].items():
        print(f"  {k:28s}: {v:,}")

    print("\nAudio track counts:")
    for k, v in stats["audio_tracks"].items():
        print(f"  {k} track(s): {v:,}")

    print("\nHeader flags:")
    for k, v in stats["flags"].items():
        print(f"  {k}: {v:,}")

    if videos:
        top_size = sorted(videos, key=lambda x: x["size"], reverse=True)[:5]
        print("\nTop 5 largest videos:")
        for v in top_size:
            print(
                f"  @ 0x{v['offset']:09X}  {v['fourcc']}  {v['width']}x{v['height']}  "
                f"{v['fps']:.2f}fps  {v['duration_s']:6.2f}s  audio={v['audio_tracks']}  "
                f"{v['size']/1024**2:7.2f} MiB"
            )

    if args.list:
        print("\nVideo listing:")
        show = videos if args.limit <= 0 else videos[: args.limit]
        for i, v in enumerate(show, 1):
            print(
                f"  [{i:4d}] @ 0x{v['offset']:09X}  {v['fourcc']}  {v['width']:4d}x{v['height']:<4d}  "
                f"{v['fps']:6.2f}fps  {v['frames']:6d}f ({v['duration_s']:6.2f}s)  "
                f"audio={v['audio_tracks']}  {v['size']:11,d} B"
            )
        if args.limit > 0 and len(videos) > args.limit:
            print(f"  ... (+{len(videos) - args.limit} more videos)")

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as jf:
            json.dump({"summary": stats, "videos": videos}, jf, indent=2)
        print(f"\nWrote JSON catalog to {args.json_out}")

    if args.csv_out:
        fields = [
            "offset",
            "fourcc",
            "size",
            "frames",
            "max_frame_size",
            "width",
            "height",
            "fps_num",
            "fps_den",
            "fps",
            "duration_s",
            "flags",
            "audio_tracks",
        ]
        with open(args.csv_out, "w", newline="", encoding="utf-8") as cf:
            w = csv.DictWriter(cf, fieldnames=fields)
            w.writeheader()
            for v in videos:
                row = dict(v)
                row["offset"] = f"0x{v['offset']:X}"
                row["flags"] = f"0x{v['flags']:08X}"
                w.writerow(row)
        print(f"Wrote CSV catalog to {args.csv_out}")

    if args.extract:
        os.makedirs(args.extract, exist_ok=True)
        to_ext = videos if args.extract_limit <= 0 else videos[: args.extract_limit]
        with open(args.rpf, "rb") as rf:
            for i, v in enumerate(to_ext, 1):
                out_name = f"movie_{i:04d}_{v['offset']:09X}_{v['width']}x{v['height']}_{v['fourcc']}.bk2"
                out_path = os.path.join(args.extract, out_name)
                rf.seek(v["offset"])
                rem = v["size"]
                with open(out_path, "wb") as wf:
                    while rem > 0:
                        chunk = rf.read(min(4 * 1024 * 1024, rem))
                        if not chunk:
                            break
                        wf.write(chunk)
                        rem -= len(chunk)
        print(f"Extracted {len(to_ext)} .bk2 file(s) to {args.extract}")


if __name__ == "__main__":
    main()
