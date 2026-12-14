#!/usr/bin/env python3
"""
Ray-tracing BVH packs (docs/bvh_raytracing_packs.md): nested-archive census of `pack\\*_bvh4`
archives, first-BLAS classification of each nested archive, and the XboxBvhBuilder link facts.

Read-only. Works from the header TSV written by
`doc_verify_rpf9.py nested ... --tsv <file>`; the `blas` subcommand additionally reads the first
resource (virtual + physical RSC pages only) of each nested archive and parses it with
mesh_export.parse_bvh4_resource. Nothing is decrypted; no TOC is read.

Subcommands
  nested   Per archive in the TSV: header variants, key_id / sub_flags / version_flags,
           the `version_flags` low byte vs entry count rule, the `u1 - u2` table-size rule,
           4 KiB vs 16-byte alignment, entry totals and extents (distance to the next header).
  blas     Classify each nested archive of one pack by its first BLAS AABB (XY extent):
           64 m cells (tiles / blocks), >= 500 m single-BLAS archives (block LOD), other.
           With --deep, archives whose first BLAS is not a 64 m cell (2..300 entries) get up to
           8 resources read to find mostly-64 m archives. Takes a few minutes for core_bvh4.
  pe       Imports of game_scarlett_master.exe from XboxBvhBuilder.dll, and the DLL's exports
           and imports (names only, from the PE tables).

Examples (docs/bvh_raytracing_packs.md, Verification):
  python -B tools/doc_verify_rpf9.py nested pack/core_bvh4/core_bvh4.rpf --limit 5 --tsv D:\\GTA6-work\\T068\\nested_bvh.tsv
  python -B tools/bvh_packs.py nested D:\\GTA6-work\\T068\\nested_bvh.tsv
  python -B tools/bvh_packs.py blas D:\\GTA6-work\\T068\\nested_bvh.tsv --deep
  python -B tools/bvh_packs.py pe

Ported from research scratch (research-2026-12-14, note 08) for T068. Python 3.13 stdlib only.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
from collections import Counter
from typing import Dict, List, Optional

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402
from doc_verify_rpf9 import read_tsv, width_by_count  # noqa: E402

TOOL = "bvh_packs"
Z16 = bytes(16)


def u1_u2_ok(r: Dict[str, object]) -> bool:
    """[u2, u1) = align16(n x (8 + w)) with w from the version_flags low byte (rpf9.md)."""
    n = int(r["entry_count"])
    w = int(r["version_flags"]) & 0xFF
    return int(r["u1"]) - int(r["u2"]) == (n * (8 + w) + 15) // 16 * 16


def nested_stats(rows: List[Dict[str, object]], archive_size: Optional[int] = None) -> Dict[str, object]:
    rows = sorted(rows, key=lambda r: int(r["offset"]))
    ents = [int(r["entry_count"]) for r in rows]
    ext = [int(rows[k + 1]["offset"]) - int(rows[k]["offset"]) for k in range(len(rows) - 1)]
    return {
        "n": len(rows),
        "variants": Counter(int(r["variant"]) for r in rows),
        "key_sub": Counter((f"0x{int(r['key_id']):08X}", f"0x{int(r['sub_flags']):08X}") for r in rows),
        "version_flags": Counter(f"0x{int(r['version_flags']):X}" for r in rows),
        "width_rule": sum(1 for r in rows if (int(r["version_flags"]) & 0xFF) == width_by_count(int(r["entry_count"]))),
        "u1u2_rule": sum(1 for r in rows if u1_u2_ok(r)),
        "align4k": sum(1 for r in rows if int(r["offset"]) % 0x1000 == 0),
        "entries_total": sum(ents), "entries_min": min(ents, default=0), "entries_max": max(ents, default=0),
        "one_entry": sum(1 for e in ents if e == 1), "eq64": sum(1 for e in ents if e == 64),
        "extent_min": min(ext, default=0), "extent_median": int(statistics.median(ext)) if ext else 0,
        "extent_max": max(ext, default=0),
        "non4k": [(int(r["offset"]), int(r["entry_count"]), f"0x{int(r['key_id']):08X}") for r in rows
                  if int(r["offset"]) % 0x1000],
    }


def cmd_nested(args: argparse.Namespace) -> int:
    rows = read_tsv(args.tsv)
    for arch in sorted({str(r["archive"]) for r in rows}):
        sub = [r for r in rows if r["archive"] == arch and int(r["offset"]) != 0]
        print(f"== {arch}: nested headers {len(sub)}")
        if not sub:
            continue
        s = nested_stats(sub)
        print(f"  variants {dict(s['variants'])}; key_id/sub_flags {dict(s['key_sub'])}; "
              f"version_flags {dict(s['version_flags'])}")
        print(f"  version_flags low byte == width_by_count(entries): {s['width_rule']}/{s['n']}; "
              f"u1 - u2 == align16(n x (8 + w)): {s['u1u2_rule']}/{s['n']}")
        print(f"  entries total {s['entries_total']:,}, min {s['entries_min']}, max {s['entries_max']:,}; "
              f"1-entry archives {s['one_entry']}; 64-entry archives {s['eq64']}")
        print(f"  4 KiB-aligned {s['align4k']}/{s['n']}; extent to next header min 0x{s['extent_min']:X}, "
              f"median 0x{s['extent_median']:X}, max 0x{s['extent_max']:X}")
        if s["non4k"]:
            print(f"  not 4 KiB-aligned ({len(s['non4k'])}): " + ", ".join(
                f"0x{o:X}(n={n},{k})" for o, n, k in s["non4k"][: args.limit]))
        byk = Counter(f"0x{int(r['key_id']):08X} n={int(r['entry_count'])}" for r in sub if int(r["key_id"]) != 0xC0A92754)
        if byk:
            print("  key_id != 0xC0A92754: " + ", ".join(f"{k} x{v}" for k, v in byk.most_common()))
    return 0


def first_rsc(f, start: int, span: int) -> Optional[int]:
    """First 16-aligned `16 zero bytes + 78 DA` (resource placeholder + zlib) in [start, start+span)."""
    f.seek(start)
    d = f.read(span)
    for k in range(0, len(d) - 18, 16):
        if d[k:k + 16] == Z16 and d[k + 16:k + 18] == b"\x78\xda":
            return start + k
    return None


def rsc_starts(f, start: int, end: int, limit: int) -> List[int]:
    f.seek(start)
    d = f.read(min(end - start, 0x400000))
    out = [start + k for k in range(0, len(d) - 18, 16) if d[k:k + 16] == Z16 and d[k + 16:k + 18] == b"\x78\xda"]
    return out[:limit]


def first_blas(f, off: int):
    import mesh_export as M
    try:
        virt, phys, _ = M.read_rsc(f, off, max_virt_chunks=4, max_phys_chunks=64, read_phys=True)
        res = M.parse_bvh4_resource(virt, phys) if virt and phys else None
    except Exception:  # noqa: BLE001 - a resource that is not BVH4 is reported as unparsed
        res = None
    if not res or not res["blases"]:
        return None
    b = res["blases"][0]
    mn, mx = b["aabb_min"], b["aabb_max"]
    return res, (mx[0] - mn[0], mx[1] - mn[1])


def is_cell(ex: float, ey: float) -> bool:
    return 30 < ex <= 64.5 and 30 < ey <= 64.5


def cmd_blas(args: argparse.Namespace) -> int:
    rows = sorted((r for r in read_tsv(args.tsv) if args.pack in str(r["archive"]) and int(r["offset"]) != 0),
                  key=lambda r: int(r["offset"]))
    path = gta6_paths.resolve_archive(args.rpf, args.game_dir, os.path.join("pack", "core_bvh4", "core_bvh4.rpf"))
    c = Counter()
    lod_ext = Counter()
    slots = Counter()
    deep_rows = []
    with open(path, "rb") as f:
        for k, r in enumerate(rows):
            o, n = int(r["offset"]), int(r["entry_count"])
            s = first_rsc(f, o + int(r["u1"]), 0x20000)
            got = first_blas(f, s) if s is not None else None
            if got is None:
                c["unparsed"] += 1
                continue
            res, (ex, ey) = got
            slots["vertex_slot_nonzero=0" if not res.get("vertex_slot_nonzero") else "vertex_slot_nonzero>0"] += 1
            if is_cell(ex, ey):
                c["first BLAS 64 m cell, entries >= 297" if n >= 297 else
                  ("first BLAS 64 m cell, entries <= 168" if n <= 168 else "first BLAS 64 m cell, other")] += 1
            elif n == 1 and max(ex, ey) >= 500:
                c["1 entry, BLAS >= 500 m"] += 1
                lod_ext[(round(ex / 512), round(ey / 512))] += 1
            else:
                c["other"] += 1
                if args.deep and 2 <= n <= 300:
                    end = int(rows[k + 1]["offset"]) if k + 1 < len(rows) else o + 0x1000000
                    cells = tot = 0
                    for st in rsc_starts(f, o, end, 8):
                        g = first_blas(f, st)
                        if g:
                            tot += 1
                            cells += is_cell(*g[1])
                    if tot and cells >= tot // 2:
                        deep_rows.append((k, o, n, cells, tot))
    print(f"{args.pack}: nested archives {len(rows)}")
    for k, v in c.most_common():
        print(f"  {k}: {v}")
    print(f"  >= 500 m single-BLAS extents in 512 m units: {dict(lod_ext)}")
    print(f"  first-resource vertex slots: {dict(slots)}")
    if args.deep:
        print(f"  'other' archives (2..300 entries) whose sampled BLASes are mostly 64 m cells: {len(deep_rows)} "
              + ", ".join(f"#{k} @0x{o:X} n={n} ({cl}/{t})" for k, o, n, cl, t in deep_rows))
    return 0


def cmd_pe(args: argparse.Namespace) -> int:
    from exe_inspect import Pe64Image
    exe = Pe64Image(os.path.join(args.game_dir, "game_scarlett_master.exe"))
    imp = exe.parse_imports()
    names = [d for d in imp if d.lower() == "xboxbvhbuilder.dll"]
    print(f"game_scarlett_master.exe: import descriptors {len(imp)}; delay-import directory "
          f"{'present' if 'DelayImport' in exe.data_dirs and exe.data_dirs['DelayImport'][0] else 'absent'}")
    for d in names:
        print(f"  {d}: {len(imp[d])} imports")
        for fn in imp[d]:
            print(f"    {fn}")
    dll = Pe64Image(os.path.join(args.game_dir, "XboxBvhBuilder.dll"))
    ex = dll.parse_exports()
    print(f"XboxBvhBuilder.dll: {os.path.getsize(dll.path):,} B; timestamp {dll.timestamp_utc()}; "
          f"named exports {len(ex.get('names', []))}")
    for fn in ex.get("names", []):
        print(f"    E {fn}")
    for d, fns in dll.parse_imports().items():
        print(f"  imports {d}: {len(fns)}" + (f" ({', '.join(fns)})" if len(fns) <= 4 else ""))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Ray-tracing BVH pack census (read-only).",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("nested", help="Header census from a doc_verify_rpf9 nested --tsv file")
    p.add_argument("tsv", help="TSV written by `doc_verify_rpf9.py nested ... --tsv`")
    p.add_argument("--limit", type=int, default=8, help="Unaligned headers listed per archive")
    gta6_paths.add_game_dir_arg(p, suppress=True)
    p.set_defaults(func=cmd_nested)
    p = sub.add_parser("blas", help="Classify nested archives by their first BLAS extent")
    p.add_argument("tsv", help="TSV written by `doc_verify_rpf9.py nested ... --tsv`")
    p.add_argument("--pack", default="core_bvh4", help="Archive name filter in the TSV (default core_bvh4)")
    p.add_argument("--rpf", help=gta6_paths.archive_help(os.path.join("pack", "core_bvh4", "core_bvh4.rpf")))
    p.add_argument("--deep", action="store_true", help="Sample up to 8 resources of the 'other' archives")
    gta6_paths.add_game_dir_arg(p, suppress=True)
    p.set_defaults(func=cmd_blas)
    p = sub.add_parser("pe", help="XboxBvhBuilder.dll imports of the exe, and the DLL's exports/imports")
    gta6_paths.add_game_dir_arg(p, suppress=True)
    p.set_defaults(func=cmd_pe)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
