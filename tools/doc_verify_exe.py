#!/usr/bin/env python3
"""
Re-runnable verification checks for docs/executable_scarlett.md.

Complements tools/exe_inspect.py and tools/exe_addrmap.py with the derived
figures those tools do not print directly. Every subcommand is read-only and
prints only addresses, sizes, counts and names (no code bytes, no disassembly).

Subcommands:
  pe         Derived PE figures: section sizes in MiB, .data zero-init tail,
             .pdata entry count vs Exception directory, which section holds
             each data directory and the entry point, RSDS GUID tail.
  rtti       Where the MSVC TypeDescriptor name matches (.?AV/.?AU/.?AW ... @@)
             lie by section, and whether any names a rage:: namespace.
  utf16      UTF-16LE string counts in .rdata at several minimum lengths.
  strings    Presence check (exact .rdata string run, else substring) for every
             literal string named in the doc, with its .rdata RVA.
  pso-names  Resolve PSO struct / member name hashes from the first N PSIN PSOs
             in data.rpf using only .rdata tokens (32-bit atLiteralStringHash).

Python 3.13 standard library only.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import Counter
from typing import Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

TOOL_NAME = "doc_verify_exe"
EXE_NAME = "game_scarlett_master.exe"
MIB = 1024 * 1024

# Literal strings named in docs/executable_scarlett.md. (label, text, mode)
# mode "exact": must be a whole printable .rdata run; "sub": substring of .rdata.
DOC_STRINGS: List[Tuple[str, str, str]] = [
    # section 3 (imports cross-reference)
    ("imports", "FSRCreateMasks", "exact"),
    ("imports", "fiDeviceDirectStorage", "exact"),
    ("imports", ".ros.rockstargames.com", "sub"),
    ("imports", ".scauth.rockstargames.com", "sub"),
    ("imports", "cloud.rockstargames.com", "exact"),
    # section 5 graphics
    ("graphics", "sga_xbsx", "exact"),
    ("graphics", "sgaWindowClass", "exact"),
    ("graphics", "meshlet_culling", "exact"),
    ("graphics", "preskinnedmeshlets", "exact"),
    ("graphics", "preskinnedtessellatedmeshlets", "exact"),
    ("graphics", "skinnedrigidmeshlets", "exact"),
    ("graphics", "visibility_buffer", "exact"),
    ("graphics", "visibilitydepth", "exact"),
    ("graphics", "visibilityms", "exact"),
    ("graphics", "deferred_to_gbuffer_fill", "exact"),
    ("graphics", "firevbuffer", "exact"),
    ("graphics", "vfx_proj_decal_vbuffer", "exact"),
    ("graphics", "bvh_skinning", "exact"),
    ("graphics", "bvh_skinning_smh", "exact"),
    # section 5 shader families (examples named in the doc)
    ("shader", "ped_skinning_cs", "exact"),
    ("shader", "ped_standard_head_cs", "exact"),
    ("shader", "ped_standard_garment_2lyr", "exact"),
    ("shader", "ped_standard_muv_anisotropy_sheen_secmo", "exact"),
    ("shader", "ped_standard_muv_diffraction_secmo", "exact"),
    ("shader", "ped_standard_muv_iridescence_alpha_secmo", "exact"),
    ("shader", "ped_standard_muv_retroreflection_secmo", "exact"),
    ("shader", "water_compressed_simulation_rendertarget", "exact"),
    ("shader", "water_hierarchical_transmittance_occluders", "exact"),
    ("shader", "water_interaction_foam", "exact"),
    ("shader", "water_micro_geom_renderer", "exact"),
    ("shader", "water_river_flow_tile_cache", "exact"),
    ("shader", "water_tessellation_surface_primitives", "exact"),
    ("shader", "water_underwater_mask", "exact"),
    ("shader", "standard_vehicle_2lyr_clearcoat", "exact"),
    ("shader", "standard_vehicle_2lyr_compute", "exact"),
    ("shader", "standard_vehicle_2lyr_sheen", "exact"),
    ("shader", "standard_vehicle_glass_crack", "exact"),
    ("shader", "standard_glass_breakable_crack_dirt", "exact"),
    ("shader", "standard_emissive_lightmap_v2", "exact"),
    ("shader", "standard_rdp_base", "exact"),
    ("shader", "weapon_garment_2lyr", "exact"),
    ("shader", "weapon_muv_anisotropy_sheen", "exact"),
    ("shader", "weapon_muv_clearcoat", "exact"),
    ("shader", "weapon_muv_iridescence", "exact"),
    ("shader", "deferred_tiled", "exact"),
    ("shader", "deferred_lighting", "exact"),
    ("shader", "tiled_lighting_global_glints", "exact"),
    ("shader", "tiled_lighting_underwater", "exact"),
    ("shader", "tiled_lighting_wetness", "exact"),
    ("shader", "deepsurface_grassflatten_uav", "exact"),
    ("shader", "deepsurface_prop_grassflatten_uav", "exact"),
    ("shader", "deepsurface_pxm_uav", "exact"),
    ("shader", "postfx_aces", "exact"),
    ("shader", "postfx_exposure_compensation_ev", "exact"),
    ("shader", "postfx_lut", "exact"),
    ("shader", "postfx_splines", "exact"),
    ("shader", "postfx_tonemap_curve", "exact"),
    # UI middleware
    ("ui", "ScaleformStore", "exact"),
    ("ui", "http://adobe.com/AS3/2006/builtin", "exact"),
    ("ui", "ADDED_TO_STAGE", "exact"),
    # VFS / launch URIs
    ("vfs", "platform:/levels/%s/navmeshes/navmeshes_swaps.zmt", "exact"),
    ("vfs", "americas://Story000/startContent?MODE=Story000#Code", "exact"),
    ("vfs", "americas://Current/startContent?MODE=Current&NEWGAME#Code", "exact"),
    ("vfs", "common:/data/levels/americas/fallback_heightmap.dat", "exact"),
    ("vfs", "common:/data/ModelTagMappings.meta", "exact"),
    ("vfs", "common:/data/ai/vehicleAI/ParkingSplineData", "exact"),
    ("vfs", "common:/data/ai/weapons/fullbodyweaponanimcontrollerdata", "exact"),
    ("vfs", "common:/data/audio/speechevents.meta", "exact"),
    ("vfs", "platform:/data/heightmapStreaming", "exact"),
    ("vfs", "platform:/data/grassPivotPositionTables", "exact"),
    ("vfs", "platform:/data/ui/loose/map/data/fwuiAreaBlipStyle", "exact"),
    ("vfs", "%s_common:/", "exact"),
    ("vfs", "%s_platform:/", "exact"),
    ("vfs", "commoncrc:/data/visualsettings", "exact"),
    ("vfs", "extra:/", "exact"),
]

RTTI_RE = re.compile(rb"\.\?A[VUW][^\x00]{2,200}@@")


def _exe_path(args: argparse.Namespace) -> str:
    return args.exe or os.path.join(args.game_dir, EXE_NAME)


def _load_pe(args: argparse.Namespace):
    import exe_inspect

    path = _exe_path(args)
    if not os.path.isfile(path):
        sys.exit(f"error: executable not found: {path}")
    return exe_inspect.Pe64Image(path)


def _section_of_rva(pe, rva: int) -> str:
    for s in pe.sections:
        if s.vaddr <= rva < s.vaddr + max(s.vsize, s.raw_size):
            return f"[{s.index}]{s.name}"
    return "<none>"


def _section_of_off(pe, off: int) -> str:
    for s in pe.sections:
        if s.raw_ptr <= off < s.raw_ptr + s.raw_size:
            return f"[{s.index}]{s.name}"
    return "<headers/overlay>"


def _off_to_rva(pe, off: int) -> Optional[int]:
    for s in pe.sections:
        if s.raw_ptr <= off < s.raw_ptr + s.raw_size:
            return s.vaddr + (off - s.raw_ptr)
    return None


# ---------------------------------------------------------------------------


def cmd_pe(args: argparse.Namespace) -> int:
    pe = _load_pe(args)
    print(f"File size      : {pe.file_size:,} B = {pe.file_size / MIB:.2f} MiB")
    print(f"SizeOfImage    : 0x{pe.size_of_image:X} = {pe.size_of_image / MIB:.2f} MiB")
    print(f"Optional magic : 0x{pe.opt_magic:X}   Machine 0x{pe.machine:X}   Sections {pe.num_sections}")
    print(f"EntryPoint RVA : 0x{pe.entry_point:08X} in {_section_of_rva(pe, pe.entry_point)}")
    print("\nSections (MiB = VirtualSize / 2^20; zero-init = VirtualSize - RawSize when positive):")
    for s in pe.sections:
        zi = s.vsize - s.raw_size
        zi_txt = f"  zero-init {zi:,} B = {zi / MIB:.2f} MiB" if zi > 0 else ""
        print(f"  [{s.index}] {s.name:8s} VSize {s.vsize:>11,} B = {s.vsize / MIB:7.2f} MiB{zi_txt}")
    print("\nData directories (RVA, size, containing section):")
    for name, (rva, sz) in pe.data_dirs.items():
        print(f"  {name:12s} RVA 0x{rva:08X} size {sz:>10,} -> {_section_of_rva(pe, rva)}")
    pdata = pe.get_section(".pdata")
    if pdata is not None:
        exc = pe.data_dirs.get("Exception", (0, 0))
        print(
            f"\n.pdata VSize {pdata.vsize:,} B / 12 = {pdata.vsize // 12:,} entries "
            f"(remainder {pdata.vsize % 12}); Exception dir size {exc[1]:,} / 12 = {exc[1] // 12:,}; "
            f"{pdata.vsize / MIB:.2f} MiB"
        )
    xb = [s for s in pe.sections if s.name == ".xbld"]
    print(f".xbld sections : {len(xb)} -> " + ", ".join(f"[{s.index}] VSize {s.vsize} B" for s in xb))
    for d in pe.parse_debug_codeview():
        if "pdb_path" in d:
            guid = bytes.fromhex(str(d["guid_hex"]))
            print(f"RSDS           : Age {d['age']}, GUID bytes 8..15 as ASCII = {guid[8:16].decode('ascii', 'replace')!r}")
    exports = pe.parse_exports()
    print(f"Exports        : {len(exports['names'])} {exports['names']}")
    return 0


def cmd_rtti(args: argparse.Namespace) -> int:
    pe = _load_pe(args)
    by_sec: Counter = Counter()
    uniq_sec: Dict[str, set] = {}
    names = set()
    for m in RTTI_RE.finditer(pe.data):
        sec = _section_of_off(pe, m.start())
        by_sec[sec] += 1
        uniq_sec.setdefault(sec, set()).add(m.group())
        names.add(m.group())
    print(f"TypeDescriptor-name regex matches: {sum(by_sec.values()):,} ({len(names):,} unique)")
    for sec, n in by_sec.most_common():
        print(f"  {sec:12s}: {n:,} matches, {len(uniq_sec[sec]):,} unique")
    rage = sorted(n.decode("ascii", "replace") for n in names if b"@rage@@" in n or n.startswith(b".?AVrage"))
    print(f"Unique names containing a '@rage@@' namespace: {len(rage)}")
    for r in rage[:20]:
        print(f"  {r}")
    any_rage = len(re.findall(rb"@rage@@", pe.data))
    print(f"Occurrences of '@rage@@' anywhere in the file: {any_rage}")
    return 0


def cmd_utf16(args: argparse.Namespace) -> int:
    pe = _load_pe(args)
    rdata = pe.get_section_bytes(".rdata")
    for n in args.min_len:
        pat = re.compile(rb"(?:[\x20-\x7e]\x00){%d,}" % n)
        hits = pat.findall(rdata)
        print(f"UTF-16LE runs in .rdata, >= {n} chars: {len(hits):,} ({len(set(hits)):,} unique)")
    return 0


def cmd_strings(args: argparse.Namespace) -> int:
    pe = _load_pe(args)
    sec = pe.get_section(".rdata")
    rdata = pe.get_section_bytes(".rdata")
    runs = {}
    for m in re.finditer(rb"[\x20-\x7e]{4,}", rdata):
        runs.setdefault(m.group(), m.start())
    found = Counter()
    missing: List[str] = []
    for label, text, mode in DOC_STRINGS:
        b = text.encode("ascii")
        if b in runs:
            rva = sec.vaddr + runs[b]
            how = "exact"
        else:
            idx = rdata.find(b)
            rva = sec.vaddr + idx if idx >= 0 else None
            how = "substring" if idx >= 0 else "MISSING"
        ok = how == "exact" or (how == "substring" and mode == "sub")
        if ok:
            found[label] += 1
        else:
            missing.append(f"{label}:{text} ({how})")
        if args.verbose or not ok:
            rtxt = f"0x{rva:08X}" if rva is not None else "-"
            print(f"  {label:9s} {how:9s} {rtxt}  {text}")
    total = Counter(label for label, _, _ in DOC_STRINGS)
    print("Doc-named literal strings found in .rdata:")
    for label in total:
        print(f"  {label:9s}: {found[label]}/{total[label]}")
    print(f"  TOTAL    : {sum(found.values())}/{len(DOC_STRINGS)}")
    if missing:
        print("Not found as required: " + "; ".join(missing))
    return 0


def cmd_pso_names(args: argparse.Namespace) -> int:
    import exe_inspect
    import pso_decode
    from hash_resolver import joaat_lit

    exe = _exe_path(args)
    if not os.path.isfile(exe):
        sys.exit(f"error: executable not found: {exe}")
    rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, "data.rpf")
    if not os.path.isfile(rpf):
        sys.exit(f"error: archive not found: {rpf}")

    tokens = exe_inspect.harvest_exe_identifiers(exe)
    lit = {}
    for t in tokens:
        lit.setdefault(joaat_lit(t), t)
    print(f".rdata tokens (exe_inspect.harvest_exe_identifiers): {len(tokens):,}")

    s_hashes: set = set()  # all unique struct name hashes
    m_hashes: set = set()  # all unique member name hashes
    n_pso = 0
    n_fail = 0
    for _off, raw in pso_decode.iter_rpf_psos(rpf, max_mb=args.max_mb, limit=args.limit):
        try:
            pso = pso_decode.parse_pso_bytes(raw)
        except Exception:
            n_fail += 1
            continue
        n_pso += 1
        for sd in pso.struct_list:
            s_hashes.add(sd.name_hash)
            for m in sd.members:
                m_hashes.add(m.name_hash)
    s_hit = sorted(lit[h] for h in s_hashes if h in lit)
    m_hit = sorted(lit[h] for h in m_hashes if h in lit)
    s_big = sum(1 for h in s_hashes if h > 0x1000)
    m_big = sum(1 for h in m_hashes if h > 0x1000)
    print(f"PSIN PSOs parsed: {n_pso} (parse failures {n_fail}; first {args.limit} in first {args.max_mb} MiB of {os.path.basename(rpf)})")
    print(f"Unique struct name hashes : {len(s_hashes)} ({s_big} > 0x1000)  resolved by .rdata tokens: {len(s_hit)}")
    print(f"Unique member name hashes : {len(m_hashes)} ({m_big} > 0x1000)  resolved by .rdata tokens: {len(m_hit)}")
    if s_hit:
        print("  struct hits: " + ", ".join(s_hit))
    if m_hit:
        print("  member hits: " + ", ".join(m_hit))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Verification checks for docs/executable_scarlett.md (read-only; names, sizes, counts only)."
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        gta6_paths.add_game_dir_arg(p)
        p.add_argument("--exe", help=f"Explicit exe path (default: <game-dir>\\{EXE_NAME})")

    p = sub.add_parser("pe", help="Derived PE header / section / directory figures")
    common(p)
    p.set_defaults(func=cmd_pe)

    p = sub.add_parser("rtti", help="Section location of TypeDescriptor name matches; rage:: check")
    common(p)
    p.set_defaults(func=cmd_rtti)

    p = sub.add_parser("utf16", help="UTF-16LE .rdata string counts")
    common(p)
    p.add_argument("--min-len", type=int, nargs="+", default=[4, 5], help="Minimum lengths (default: 4 5)")
    p.set_defaults(func=cmd_utf16)

    p = sub.add_parser("strings", help="Presence check for literal strings named in the doc")
    common(p)
    p.add_argument("-v", "--verbose", action="store_true", help="Print every string with its RVA")
    p.set_defaults(func=cmd_strings)

    p = sub.add_parser("pso-names", help="Resolve PSO name hashes in data.rpf using only .rdata tokens")
    common(p)
    p.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("data.rpf"))
    p.add_argument("--limit", type=int, default=50, help="Number of PSIN PSOs to read (default 50)")
    p.add_argument("--max-mb", type=int, default=64, help="MiB of the archive to scan (default 64)")
    p.set_defaults(func=cmd_pso_names)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
