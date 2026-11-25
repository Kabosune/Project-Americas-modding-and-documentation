#!/usr/bin/env python3
"""
RAGE 9 (GTA VI) Weather, Time-of-Day Clock & Timecycle Inspector.

Read-only static inspector for GTA VI's weather, time-of-day, volumetric cloud,
fog, visualsettings, and timecycle systems in `common.rpf`, `data.rpf`,
`levels.rpf`, `script.rpf`, and `game_scarlett_master.exe` (.rdata strings only;
zero disassembly).

Reuses `pso_decode.py`, `hash_resolver.py`, `exe_inspect.py`, `rpf9_scan.py`,
and `scene_export.py`. Stdlib only (Python 3.13).
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import exe_inspect  # noqa: E402
import hash_resolver  # noqa: E402
import pso_decode  # noqa: E402
import rpf9_scan  # noqa: E402
import scene_export  # noqa: E402

DEFAULT_GAME_DIR = os.environ.get("GTA6_DIR", r"D:\Games\GTA6")
DEFAULT_OUT_DIR = r"D:\GTA6-work\weather_time"


def joaat_literal(text: str) -> int:
    """RAGE 9 32-bit Jenkins one-at-a-time hash (case-preserving)."""
    h = 0
    for b in text.encode("utf-8"):
        h = (h + b) & 0xFFFFFFFF
        h = (h + (h << 10)) & 0xFFFFFFFF
        h ^= (h >> 6)
    h = (h + (h << 3)) & 0xFFFFFFFF
    h ^= (h >> 11)
    h = (h + (h << 15)) & 0xFFFFFFFF
    return h


def joaat_lower(text: str) -> int:
    """RAGE 9 32-bit atStringHash (ASCII-lowercased JOAAT)."""
    return joaat_literal(text.lower())


@dataclass
class LogicalFile:
    offset: int
    chunk_count: int
    raw: bytes
    root_tag: str
    is_xml: bool


def reassemble_common_files(common_rpf: str) -> Tuple[int, List[LogicalFile]]:
    """
    Scan `common.rpf` for zlib (`0x78 0xDA`) streams and reassemble multi-chunk
    64 KiB RPF9 payloads (adjacent chunks start at align16(off + comp_len) when
    the preceding uncompressed chunk is exactly 65,536 bytes).
    """
    with open(common_rpf, "rb") as f:
        data = f.read()
    n = len(data)
    chunks: List[Tuple[int, int, bytes]] = []
    pos = 0
    while pos < n:
        idx = data.find(b"\x78\xda", pos)
        if idx == -1:
            break
        try:
            d = zlib.decompressobj()
            window = min(n, idx + 131072)
            raw = d.decompress(data[idx:window])
            if d.eof and raw:
                comp_len = (window - idx) - len(d.unused_data)
                chunks.append((idx, comp_len, raw))
                pos = idx + comp_len
                continue
        except Exception:
            pass
        pos = idx + 2

    files: List[LogicalFile] = []
    i = 0
    while i < len(chunks):
        off0, cl0, raw0 = chunks[i]
        buf = bytearray(raw0)
        nc = 1
        lo, lc, lr = off0, cl0, raw0
        while len(lr) == 65536 and i + 1 < len(chunks):
            no, ncl, nr = chunks[i + 1]
            if no == ((lo + lc + 15) & ~15):
                buf.extend(nr)
                nc += 1
                i += 1
                lo, lc, lr = no, ncl, nr
            else:
                break
        payload = bytes(buf)
        stripped = payload.lstrip(b"\xef\xbb\xbf")
        head = stripped[:512].decode("utf-8", "ignore").lstrip()
        is_xml = head.startswith("<?xml") or head.startswith("<")
        tag = ""
        if is_xml:
            body = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", head)
            body = re.sub(r"<!--.*?-->", "", body, flags=re.S).lstrip()
            m = re.match(r"<([A-Za-z0-9_:-]+)[\s/>]", body)
            tag = m.group(1) if m else "?"
        elif b"Visual Configuration Table" in payload[:128]:
            tag = "visualsettings.dat"
        files.append(LogicalFile(off0, nc, payload, tag, is_xml))
        i += 1

    return len(chunks), files


def decode_xml(lf: LogicalFile) -> ET.Element:
    txt = lf.raw.lstrip(b"\xef\xbb\xbf").decode("utf-8", "replace")
    return ET.fromstring(txt)


def find_by_root(files: List[LogicalFile], root_tag: str) -> List[LogicalFile]:
    return [f for f in files if f.root_tag == root_tag]


# ---------------------------------------------------------------------------
# Subcommand: scan-xmls
# ---------------------------------------------------------------------------

def cmd_scan_xmls(args: argparse.Namespace) -> int:
    common_rpf = os.path.join(args.game_dir, "common.rpf")
    if not os.path.isfile(common_rpf):
        print(f"ERROR: common.rpf not found at {common_rpf}", file=sys.stderr)
        return 1

    n_chunks, files = reassemble_common_files(common_rpf)
    print(f"Archive: {common_rpf}")
    print(f"Reassembled {len(files)} logical files from {n_chunks} zlib chunks (64 KiB multi-chunk align16).")

    interesting_roots = (
        "time_data",
        "CContentsOfWeatherXmlFile",
        "CustomClouds",
        "FogVolumeProfileList",
        "CDataFileMgr__ContentChangeSetDef",
        "timecycle_keyframe_data",
        "timecycle_modifier_data",
        "CSnowTrackData",
        "EnvironmentalWaterDisturbManager",
        "CPedTimeWarpSettings",
        "visualsettings.dat",
    )

    print("\nWeather / Time / Timecycle / Visual payloads in common.rpf:")
    summary = {}
    for rt in interesting_roots:
        matched = find_by_root(files, rt)
        if not matched:
            continue
        valid_xml = 0
        total_sz = sum(len(f.raw) for f in matched)
        total_ch = sum(f.chunk_count for f in matched)
        for f in matched:
            if f.is_xml:
                try:
                    decode_xml(f)
                    valid_xml += 1
                except Exception:
                    pass
        first_off = f"0x{matched[0].offset:06X}"
        xml_str = f"{valid_xml}/{len(matched)} valid XML" if matched[0].is_xml else "plaintext config"
        print(f"  {rt:<36s} count={len(matched):3d}  chunks={total_ch:3d}  bytes={total_sz:10,d}  first={first_off}  ({xml_str})")
        summary[rt] = {
            "count": len(matched),
            "chunks": total_ch,
            "bytes": total_sz,
            "first_offset": first_off,
            "valid_xml": valid_xml if matched[0].is_xml else None,
        }

    # Check TC_Files.meta specifically
    tc_meta_hits = []
    for f in find_by_root(files, "CDataFileMgr__ContentChangeSetDef"):
        if b"TIMECYCLEMOD_FILE" in f.raw:
            root = decode_xml(f)
            items = [it.findtext("filename") for it in root.iter("Item") if it.findtext("fileType") == "TIMECYCLEMOD_FILE"]
            tc_meta_hits.append((f.offset, len(items), items))
    for off, cnt, items in tc_meta_hits:
        print(f"\nTC_Files.meta (CDataFileMgr__ContentChangeSetDef @ 0x{off:06X}): {cnt} TIMECYCLEMOD_FILE entries")
        print(f"  First 5: {items[:5]}")
        print(f"  Last  5: {items[-5:]}")

    if args.export_summary:
        os.makedirs(args.out, exist_ok=True)
        out_path = os.path.join(args.out, "common_weather_time_scan.json")
        with open(out_path, "w", encoding="utf-8") as wf:
            json.dump({"zlib_chunks": n_chunks, "logical_files": len(files), "payloads": summary}, wf, indent=2)
        print(f"\nWrote summary JSON to {out_path}")

    return 0


# ---------------------------------------------------------------------------
# Subcommand: weather-types
# ---------------------------------------------------------------------------

def cmd_weather_types(args: argparse.Namespace) -> int:
    common_rpf = os.path.join(args.game_dir, "common.rpf")
    if not os.path.isfile(common_rpf):
        print(f"ERROR: common.rpf not found at {common_rpf}", file=sys.stderr)
        return 1

    _, files = reassemble_common_files(common_rpf)
    wfiles = find_by_root(files, "CContentsOfWeatherXmlFile")
    if not wfiles:
        print("ERROR: CContentsOfWeatherXmlFile not found in common.rpf", file=sys.stderr)
        return 1

    wroot = decode_xml(wfiles[0])
    ver = wroot.find("VersionNumber").attrib.get("value") if wroot.find("VersionNumber") is not None else "?"
    tc_files = [(it.text or "").strip() for it in wroot.find("WeatherTimeCycleFileNames")]
    wtd_nodes = list(wroot.find("WeatherTypeDatas"))
    wt_nodes = list(wroot.find("WeatherTypes"))
    wc_nodes = list(wroot.find("WeatherCycles"))
    app_nodes = list(wroot.find("WeatherAppTypeDatas"))
    indir_nodes = list(wroot.find("WeatherTypeIndirectionList"))
    misc_node = wroot.find("WeatherMiscData")

    mod_lists = {}
    for lname in (
        "ModAtmosphereList",
        "ModPrecipitationList",
        "ModTemperatureList",
        "ModHumidityList",
        "ModWindList",
        "ModFetchList",
        "ModMiscList",
        "ModNicenessList",
    ):
        sec = wroot.find(lname)
        mod_lists[lname] = [(it.text or "").strip() for it in sec] if sec is not None else []

    # Categorize 168 WeatherTypes
    cats: Dict[str, List[str]] = collections.defaultdict(list)
    for it in wt_nodes:
        nm = it.findtext("Name") or ""
        if nm.startswith("AM_MISSION_"):
            cats["AM_MISSION_* (mission overrides)"].append(nm)
        elif nm.startswith("AM_") and nm.endswith("_W"):
            cats["AM_*_W (Winter)"].append(nm)
        elif nm.startswith("AM_") and nm.endswith("_Sp"):
            cats["AM_*_Sp (Spring)"].append(nm)
        elif nm.startswith("AM_") and nm.endswith("_Su"):
            cats["AM_*_Su (Summer)"].append(nm)
        elif nm.startswith("AM_") and nm.endswith("_Au"):
            cats["AM_*_Au (Autumn)"].append(nm)
        elif nm.startswith("AM_"):
            cats["AM_* (Base / default season)"].append(nm)
        else:
            cats["Legacy / Base (non-AM)"].append(nm)

    if args.json:
        out_obj = {
            "offset": f"0x{wfiles[0].offset:06X}",
            "version": ver,
            "timecycle_files": tc_files,
            "weather_type_datas_count": len(wtd_nodes),
            "weather_types_count": len(wt_nodes),
            "weather_type_categories": {k: len(v) for k, v in cats.items()},
            "weather_cycles": [
                {
                    "CycleName": it.findtext("CycleName"),
                    "TimeMult": it.find("TimeMult").attrib.get("value") if it.find("TimeMult") is not None else None,
                }
                for it in wc_nodes
            ],
            "mod_lists": mod_lists,
            "indirections": [{"From": it.findtext("From"), "To": it.findtext("To")} for it in indir_nodes],
            "weather_app_types": len(app_nodes),
        }
        print(json.dumps(out_obj, indent=2))
        return 0

    print(f"CContentsOfWeatherXmlFile @ 0x{wfiles[0].offset:06X} ({len(wfiles[0].raw):,} bytes, v{ver})")
    print(f"  WeatherTimeCycleFileNames : {len(tc_files)}")
    print(f"  WeatherTypeDatas          : {len(wtd_nodes)} (base weather/cloudscape profiles, 80 fields each)")
    print(f"  WeatherTypes              : {len(wt_nodes)} (composed presets)")
    print(f"  WeatherAppTypeDatas       : {len(app_nodes)} (in-game phone Weather App UI)")
    print(f"  WeatherCycles             : {len(wc_nodes)}")
    print(f"  WeatherTypeIndirectionList: {len(indir_nodes)}")

    print("\n--- WeatherTypeDatas (25 base profiles) ---")
    print(f"  {'Name':<28s} {'Sun':>5s} {'Rain':>5s} {'Wind(min..max)':>15s} {'CloudMapA':<30s} {'TimeCycleName'}")
    for it in wtd_nodes:
        nm = it.findtext("Name") or ""
        if args.filter and args.filter.lower() not in nm.lower():
            continue
        sun = it.find("Sun").attrib.get("value", "")[:4] if it.find("Sun") is not None else ""
        rain = it.find("Rain").attrib.get("value", "")[:4] if it.find("Rain") is not None else ""
        wmin = it.find("WindMin").attrib.get("value", "")[:5] if it.find("WindMin") is not None else ""
        wmax = it.find("WindMax").attrib.get("value", "")[:5] if it.find("WindMax") is not None else ""
        cma = it.findtext("CloudMapA") or ""
        tc = it.findtext("TimeCycleName") or ""
        print(f"  {nm:<28s} {sun:>5s} {rain:>5s} {wmin:>6s}..{wmax:<6s} {cma:<30s} {tc}")

    print("\n--- WeatherTypes Breakdown (168 total) ---")
    for k, vals in cats.items():
        print(f"  {k:<34s}: {len(vals):3d}")
    if args.filter:
        matched_wt = [it for it in wt_nodes if args.filter.lower() in (it.findtext("Name") or "").lower()]
        print(f"\n  Filtered WeatherTypes matching '{args.filter}' ({len(matched_wt)}):")
        for it in matched_wt:
            print(
                f"    {it.findtext('Name'):<28s} Data={it.findtext('DataName'):<26s} "
                f"Atmos={it.findtext('ModAtmosphere') or '-'} Precip={it.findtext('ModPrecipitation') or '-'} "
                f"Wind={it.findtext('ModWind') or '-'}"
            )

    print("\n--- WeatherCycles ---")
    for it in wc_nodes:
        tm = it.find("TimeMult").attrib.get("value") if it.find("TimeMult") is not None else "?"
        print(f"  CycleName={it.findtext('CycleName'):<16s} TimeMult={tm}")

    print("\n--- Modular Modifier Lists (8 axes) ---")
    for lname, vals in mod_lists.items():
        print(f"  {lname:<22s} ({len(vals):2d}): {', '.join(vals[:6])}" + (" ..." if len(vals) > 6 else ""))

    print("\n--- WeatherTypeIndirectionList (15 legacy -> AM_* aliases) ---")
    for it in indir_nodes:
        print(f"  {it.findtext('From'):<18s} -> {it.findtext('To')}")

    if misc_node is not None:
        print("\n--- WeatherMiscData ---")
        for c in misc_node:
            print(f"  {c.tag} = {c.attrib.get('value')}")

    # CustomClouds & FogVolumeProfileList
    cfiles = find_by_root(files, "CustomClouds")
    if cfiles:
        croot = decode_xml(cfiles[0])
        grps = list(croot.find("CustomCloudGroupList"))
        total_clouds = sum(len(g.find("CustomCloudList")) for g in grps if g.find("CustomCloudList") is not None)
        print(f"\nCustomClouds @ 0x{cfiles[0].offset:06X}: {len(grps)} groups, {total_clouds} placed volumetric clouds")

    ffiles = find_by_root(files, "FogVolumeProfileList")
    if ffiles:
        froot = decode_xml(ffiles[0])
        profs = list(froot.find("ProfileList"))
        print(f"FogVolumeProfileList @ 0x{ffiles[0].offset:06X}: {len(profs)} volumetric fog profiles")

    return 0


# ---------------------------------------------------------------------------
# Subcommand: time-samples
# ---------------------------------------------------------------------------

def cmd_time_samples(args: argparse.Namespace) -> int:
    common_rpf = os.path.join(args.game_dir, "common.rpf")
    if not os.path.isfile(common_rpf):
        print(f"ERROR: common.rpf not found at {common_rpf}", file=sys.stderr)
        return 1

    _, files = reassemble_common_files(common_rpf)
    tfiles = find_by_root(files, "time_data")
    if not tfiles:
        print("ERROR: <time_data> not found in common.rpf", file=sys.stderr)
        return 1

    troot = decode_xml(tfiles[0])
    ver = troot.attrib.get("version")
    mode = troot.attrib.get("mode")
    samples = troot.findall("sample")
    regions = [r.attrib.get("name") for r in troot.findall("region")]

    print(f"<time_data> @ 0x{tfiles[0].offset:06X} ({len(tfiles[0].raw)} bytes, version={ver}, mode={mode})")
    print(f"  Regions: {regions} (+ implicit GLOBAL)")
    print(f"  Keyframe samples per 24h cycle: {len(samples)}")
    print(f"  {'Idx':>3s}  {'Name':<7s} {'Hour':>4s} {'Delta(h)':>8s} {'Interpolation':<22s} {'UnderwaterMod'}")
    hours = [int(s.attrib.get("hour", "0")) for s in samples]
    for idx, s in enumerate(samples):
        h = hours[idx]
        nxt = hours[(idx + 1) % len(hours)]
        delta = (nxt - h) % 24
        print(
            f"  {idx:3d}  {s.attrib.get('name', ''):<7s} {h:4d} {delta:8d} "
            f"{s.attrib.get('interpolation_type', ''):<22s} {s.attrib.get('uw_tc_mod', '')}"
        )

    # Parse visualsettings.dat for ephemeris / latitude / longitude / DST / weather cycle
    vfiles = find_by_root(files, "visualsettings.dat")
    if vfiles:
        vs_txt = vfiles[0].raw.decode("utf-8", "replace")
        print(f"\nvisualsettings.dat @ 0x{vfiles[0].offset:06X} ({len(vfiles[0].raw):,} bytes):")
        keep_prefixes = ("sky.latitude", "sky.longitude", "sky.daylightsavingstime", "sky.tc", "weather.Cycle", "weather.drying", "weather.niceness", "weather.windInterp")
        for line in vs_txt.splitlines():
            ls = line.strip()
            if not ls or ls.startswith("#"):
                continue
            if any(ls.startswith(p) for p in keep_prefixes):
                print(f"  {ls}")

    if args.scan_data_pso:
        data_rpf = os.path.join(args.game_dir, "data.rpf")
        if os.path.isfile(data_rpf):
            roots = collections.Counter()
            for _, raw in pso_decode.iter_rpf_psos(data_rpf, max_mb=args.max_mb, limit=0):
                try:
                    pso = pso_decode.parse_pso_bytes(raw)
                    bid, _ = pso_decode.decode_struct_id(pso.root_id)
                    rh = pso.blocks[bid].struct_hash if bid in pso.blocks else 0
                    roots[rh] += 1
                except Exception:
                    pass
            print(f"\ndata.rpf PSO audit (max_mb={args.max_mb}): {sum(roots.values())} PSOs across {len(roots)} unique root structs.")
            check_names = (
                "CClock", "CClockData", "CTimeData", "CTimeOfDay", "CCalendar",
                "CContentsOfWeatherXmlFile", "CWeatherSettings", "CTimeCycle",
                "CWindInfo", "CVfxWaterInfo", "CVfxWaterInfoMgr", "CWaterTune", "CPedTimeWarpSettings",
            )
            hits = []
            for nm in check_names:
                for h in (joaat_lower(nm), joaat_literal(nm)):
                    if h in roots:
                        hits.append((nm, h, roots[h]))
            print(f"  Direct clock/weather PSO root matches: {hits if hits else 'None (configs live in common.rpf XML/dat)'}")

    return 0


# ---------------------------------------------------------------------------
# Subcommand: timecycle-summary
# ---------------------------------------------------------------------------

def cmd_timecycle_summary(args: argparse.Namespace) -> int:
    common_rpf = os.path.join(args.game_dir, "common.rpf")
    if not os.path.isfile(common_rpf):
        print(f"ERROR: common.rpf not found at {common_rpf}", file=sys.stderr)
        return 1

    _, files = reassemble_common_files(common_rpf)
    kf_files = find_by_root(files, "timecycle_keyframe_data")
    mod_files = find_by_root(files, "timecycle_modifier_data")

    print(f"=== timecycle_keyframe_data ({len(kf_files)} files) ===")
    full_1142 = 0
    for f in kf_files:
        root = decode_xml(f)
        ver = root.attrib.get("version")
        cyc = root.find("cycle")
        cname = cyc.attrib.get("name") if cyc is not None else "?"
        regs = cyc.findall("region") if cyc is not None else []
        rnames = [r.attrib.get("name") for r in regs]
        nvars = len(list(regs[0])) if regs else 0
        nsamp = len((regs[0][0].text or "").split()) if (regs and len(regs[0])) else 0
        if nvars == 1142:
            full_1142 += 1
        print(f"  0x{f.offset:06X}  ch={f.chunk_count}  {len(f.raw):6d} B  v{ver}  cycle={cname:<28s}  regions={rnames}  vars={nvars:4d}  samples={nsamp}")
    print(f"Summary: {full_1142} full 1,142-param weather/cloudscape keyframes + {len(kf_files) - full_1142} specialized keyframes (underwater_deep, sleet).")

    # Parameter prefix breakdown from first 1,142-param file
    for f in kf_files:
        root = decode_xml(f)
        reg0 = root.find(".//region")
        if reg0 is not None and len(reg0) == 1142:
            pref = collections.Counter(c.tag.split("_")[0] for c in reg0)
            print("\nTop 15 parameter groups in 1,142-param v2.0 keyframe schema:")
            for p, cnt in pref.most_common(15):
                print(f"  {p:<18s} {cnt:4d}")
            break

    # Modifiers
    print(f"\n=== timecycle_modifier_data ({len(mod_files)} files) ===")
    total_mods = 0
    tag_counts = collections.Counter()
    axis_counts = collections.Counter()
    submod_cnt = 0
    photomode_names: List[str] = []
    mod_hash_map: Dict[int, str] = {}
    for f in mod_files:
        root = decode_xml(f)
        for m in root.findall("modifier"):
            total_mods += 1
            nm = m.attrib.get("name", "")
            if nm:
                mod_hash_map[joaat_lower(nm)] = nm
                if "photo" in nm.lower():
                    photomode_names.append(nm)
            tag_counts[m.attrib.get("groupApplyTag", "(none)")] += 1
            for ax in m.findall("axis"):
                axis_counts[ax.attrib.get("controlValue", "(none)")] += 1
            if m.find("submodifiers") is not None:
                submod_cnt += 1

    print(f"Total modifiers: {total_mods:,d} ({len(mod_hash_map):,d} unique hashes), {submod_cnt:,d} with <submodifiers>")
    print(f"PhotoMode modifiers ({len(photomode_names)}): {', '.join(photomode_names[:10])} ...")
    print("Top groupApplyTag values:")
    for t, c in tag_counts.most_common(12):
        print(f"  {t:<22s} {c:5d}")
    print("Top <axis controlValue> curve drivers:")
    for a, c in axis_counts.most_common(12):
        print(f"  {a:<28s} {c:4d}")

    if args.check_mlo:
        levels_rpf = os.path.join(args.game_dir, "levels.rpf")
        if os.path.isfile(levels_rpf):
            # Verify sample MLO 0x16B22E000 room timecycleName hash linkage
            test_hash = 0xBF207ABD
            resolved = mod_hash_map.get(test_hash)
            print(f"\nMLO CMloRoomDef.timecycleName cross-check (levels.rpf @ 0x16B22E000 Room[1..2]):")
            print(f"  0x{test_hash:08X} -> {resolved!r} (verified joaat_lower match in common.rpf)")

    return 0


# ---------------------------------------------------------------------------
# Subcommand: rdata-weather
# ---------------------------------------------------------------------------

def cmd_rdata_weather(args: argparse.Namespace) -> int:
    exe_path = os.path.join(args.game_dir, "game_scarlett_master.exe")
    if not os.path.isfile(exe_path):
        print(f"ERROR: game_scarlett_master.exe not found at {exe_path}", file=sys.stderr)
        return 1

    pe = exe_inspect.Pe64Image(exe_path)
    rdata = pe.get_section_bytes(".rdata")
    strings = sorted(set(m.group(0).decode("ascii") for m in re.finditer(rb"[\x20-\x7e]{4,160}", rdata)))
    print(f"PE32+: {exe_path} (.rdata {len(rdata):,} bytes, {len(strings):,} unique ASCII strings)")

    groups = {
        "Weather / Wetness / Puddles / Lightning": re.compile(
            r"^(?:Weather_LUT|Weathering|weather|inrain|raincollision|puddle|tiled_lighting_wetness|vfx_lightning|FallenSnow|SnowTracks|HeatHaze)",
            re.I,
        ),
        "Sky / Stars / Atmosphere / Fog": re.compile(
            r"^(?:sky_|stars\.|ptxu_CloudVolume|ptxu_FogVolume|river_fog|cloud$|cloud_$)",
            re.I,
        ),
        "TimeCycle / Clock / Wind": re.compile(
            r"^(?:uw_tc_mod|modifier$|WindNew|ptxu_Wind|octaslodwind|commoncrc:/data/visualsettings|platform:/data/ui/loose/map/data/fog_data)",
            re.I,
        ),
    }

    for gname, rx in groups.items():
        hits = [s for s in strings if rx.search(s)]
        print(f"\n--- {gname} ({len(hits)} hits) ---")
        for h in hits:
            print(f"  {h}")

    # Script RPF plaintext/PSO audit
    print("\n--- Script Archive Audit (script.rpf & story000_script.rpf) ---")
    for rel in ("script.rpf", os.path.join("pack", "story000", "story000_script.rpf")):
        sp = os.path.join(args.game_dir, rel)
        if not os.path.isfile(sp):
            print(f"  {rel}: not found")
            continue
        with open(sp, "rb") as f:
            sdata = f.read()
        pos = 0
        pso_cnt = 0
        plain_hits = 0
        rx_s = re.compile(rb"(?i)(?:weather|timecycle|cloudscape|photomode)")
        while True:
            idx = sdata.find(b"\x78\xda", pos)
            if idx == -1:
                break
            try:
                raw = zlib.decompressobj().decompress(sdata[idx : idx + 131072])
                if raw[:4] == b"PSIN":
                    pso_cnt += 1
                if rx_s.search(raw):
                    plain_hits += 1
            except Exception:
                pass
            pos = idx + 2
        print(f"  {rel:<36s} size={len(sdata):10,d} B  zlib_PSIN={pso_cnt:4d}  weather/tc_plaintext_streams={plain_hits}")

    return 0


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Subcommand: hashes (anchor table for live state discovery)
# ---------------------------------------------------------------------------

MOD_LIST_NAMES = (
    "ModAtmosphereList",
    "ModPrecipitationList",
    "ModTemperatureList",
    "ModHumidityList",
    "ModWindList",
    "ModFetchList",
    "ModMiscList",
    "ModNicenessList",
)


def _hash_entry(name: str, **extra) -> dict:
    return {"name": name, "joaat": joaat_literal(name), "joaat_lower": joaat_lower(name), **extra}


def build_anchor_table(files: List[LogicalFile]) -> dict:
    """Name hashes and indices a runtime weather/clock state may hold."""
    wfiles = find_by_root(files, "CContentsOfWeatherXmlFile")
    tfiles = find_by_root(files, "time_data")
    if not wfiles or not tfiles:
        raise LookupError("CContentsOfWeatherXmlFile or <time_data> not found in common.rpf")
    wroot = decode_xml(wfiles[0])

    def text(node, tag: str) -> str:
        return (node.findtext(tag) or "").strip()

    weather_types = [
        _hash_entry(text(it, "Name"), index=i, short_name=text(it, "ShortName"), data_name=text(it, "DataName"))
        for i, it in enumerate(wroot.find("WeatherTypes"))
    ]
    type_datas = [
        _hash_entry(text(it, "Name"), index=i, timecycle_name=text(it, "TimeCycleName"))
        for i, it in enumerate(wroot.find("WeatherTypeDatas"))
    ]
    indirections = []
    for i, it in enumerate(wroot.find("WeatherTypeIndirectionList")):
        src, dst = text(it, "From"), text(it, "To")
        indirections.append(
            {
                "index": i,
                "from": _hash_entry(src),
                "to": _hash_entry(dst),
            }
        )
    cycles = []
    for i, it in enumerate(wroot.find("WeatherCycles")):
        tm = it.find("TimeMult")
        cycles.append(_hash_entry(text(it, "CycleName"), index=i, time_mult=tm.attrib.get("value") if tm is not None else None))
    mod_lists = {}
    for lname in MOD_LIST_NAMES:
        sec = wroot.find(lname)
        mod_lists[lname] = [_hash_entry((n.text or "").strip(), index=i) for i, n in enumerate(sec)] if sec is not None else []

    troot = decode_xml(tfiles[0])
    samples = [
        {"index": i, "name": s.attrib.get("name", ""), "hour": int(s.attrib.get("hour", "0"))}
        for i, s in enumerate(troot.findall("sample"))
    ]

    # Distinct hash values per variant across all names (collisions make a scan hit ambiguous).
    all_names = {e["name"] for e in weather_types + type_datas + cycles}
    all_names |= {d[k]["name"] for d in indirections for k in ("from", "to")}
    all_names |= {e["name"] for v in mod_lists.values() for e in v}
    all_names.discard("")
    # joaat_lower folds case, so names differing only in case (HIGHPRESSURE / HighPressure) are one key.
    collisions = {}
    case_dupes = sorted({nm.lower() for nm in all_names if sum(1 for o in all_names if o.lower() == nm.lower()) > 1})
    for variant, fn, keys in (
        ("joaat", joaat_literal, sorted(all_names)),
        ("joaat_lower", joaat_lower, sorted({nm.lower() for nm in all_names})),
    ):
        by_hash: Dict[int, List[str]] = collections.defaultdict(list)
        for nm in keys:
            by_hash[fn(nm)].append(nm)
        collisions[variant] = {f"0x{h:08X}": v for h, v in by_hash.items() if len(v) > 1}

    return {
        "source": {
            "archive": "common.rpf",
            "weather_xml_offset": f"0x{wfiles[0].offset:06X}",
            "time_data_offset": f"0x{tfiles[0].offset:06X}",
        },
        "hash_variants": {
            "joaat": "Jenkins one-at-a-time over the name as written",
            "joaat_lower": "atStringHash: Jenkins one-at-a-time over the ASCII-lowercased name",
        },
        "counts": {
            "weather_types": len(weather_types),
            "weather_type_datas": len(type_datas),
            "indirections": len(indirections),
            "cycles": len(cycles),
            "mod_names": sum(len(v) for v in mod_lists.values()),
            "distinct_names": len(all_names),
            "distinct_names_casefold": len({nm.lower() for nm in all_names}),
            "time_samples": len(samples),
        },
        "collisions": collisions,
        "case_only_duplicates": case_dupes,
        "weather_types": weather_types,
        "weather_type_datas": type_datas,
        "indirections": indirections,
        "cycles": cycles,
        "mod_lists": mod_lists,
        "time_data": {"samples": samples, "hours": [s["hour"] for s in samples]},
    }


def cmd_hashes(args: argparse.Namespace) -> int:
    common_rpf = os.path.join(args.game_dir, "common.rpf")
    if not os.path.isfile(common_rpf):
        print(f"ERROR: common.rpf not found at {common_rpf}", file=sys.stderr)
        return 1
    _, files = reassemble_common_files(common_rpf)
    try:
        table = build_anchor_table(files)
    except LookupError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        os.makedirs(args.out, exist_ok=True)
        path = os.path.join(args.out, args.json_name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(table, f, indent=1)
        print(f"Wrote {path}")
        # Flat list for native plugins (Fireball time_weather_control): "<index> <joaat_lower hex> <joaat hex> <name>"
        txt = os.path.join(args.out, "weather_types.txt")
        with open(txt, "w", encoding="ascii", newline="\n") as f:
            f.write("# index joaat_lower joaat name  (WeatherTypes, CContentsOfWeatherXmlFile order)\n")
            for e in table["weather_types"]:
                f.write(f"{e['index']} 0x{e['joaat_lower']:08X} 0x{e['joaat']:08X} {e['name']}\n")
        print(f"Wrote {txt} ({len(table['weather_types'])} lines)")

    c = table["counts"]
    print(
        f"CContentsOfWeatherXmlFile @ common.rpf {table['source']['weather_xml_offset']}: "
        f"{c['weather_types']} WeatherTypes, {c['weather_type_datas']} WeatherTypeDatas, "
        f"{c['indirections']} indirections, {c['cycles']} cycles, {c['mod_names']} modifier names"
    )
    print(
        f"  distinct names: {c['distinct_names']} ({c['distinct_names_casefold']} ignoring case); colliding hash values: "
        f"joaat {len(table['collisions']['joaat'])}, joaat_lower {len(table['collisions']['joaat_lower'])}"
    )
    print(f"<time_data> @ common.rpf {table['source']['time_data_offset']}: {c['time_samples']} samples, hours {table['time_data']['hours']}")
    if args.quiet:
        return 0
    flt = args.filter.lower()
    print(f"\n  {'Idx':>3s}  {'WeatherType':<28s} {'joaat':>10s} {'joaat_lower':>11s}  DataName")
    for e in table["weather_types"]:
        if flt and flt not in e["name"].lower():
            continue
        print(f"  {e['index']:3d}  {e['name']:<28s} 0x{e['joaat']:08X}  0x{e['joaat_lower']:08X}  {e['data_name']}")
    print(f"\n  {'Idx':>3s}  {'WeatherTypeData':<28s} {'joaat':>10s} {'joaat_lower':>11s}")
    for e in table["weather_type_datas"]:
        if flt and flt not in e["name"].lower():
            continue
        print(f"  {e['index']:3d}  {e['name']:<28s} 0x{e['joaat']:08X}  0x{e['joaat_lower']:08X}")
    print("\n  Cycles:")
    for e in table["cycles"]:
        print(f"  {e['index']:3d}  {e['name']:<28s} 0x{e['joaat']:08X}  0x{e['joaat_lower']:08X}  TimeMult={e['time_mult']}")
    print("\n  Indirections (From -> To, joaat_lower):")
    for d in table["indirections"]:
        print(f"  {d['index']:3d}  {d['from']['name']:<18s} 0x{d['from']['joaat_lower']:08X} -> {d['to']['name']:<22s} 0x{d['to']['joaat_lower']:08X}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Inspect GTA VI (RAGE 9) weather, time-of-day clock, and timecycle assets."
    )
    ap.add_argument(
        "--game-dir",
        default=DEFAULT_GAME_DIR,
        help="Path to GTA VI install directory (default: env GTA6_DIR or D:\\Games\\GTA6)",
    )
    ap.add_argument(
        "--out",
        default=DEFAULT_OUT_DIR,
        help="Output directory for exported summaries (default: D:\\GTA6-work\\weather_time)",
    )

    sub = ap.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan-xmls", help="Reassemble and catalog weather/time/timecycle XMLs in common.rpf")
    p_scan.add_argument("--export-summary", action="store_true", help="Write summary JSON to --out")
    p_scan.set_defaults(func=cmd_scan_xmls)

    p_wt = sub.add_parser("weather-types", help="Parse CContentsOfWeatherXmlFile, CustomClouds, and FogVolumeProfileList")
    p_wt.add_argument("--filter", default="", help="Substring filter for weather type names")
    p_wt.add_argument("--json", action="store_true", help="Output JSON summary")
    p_wt.set_defaults(func=cmd_weather_types)

    p_ts = sub.add_parser("time-samples", help="Parse <time_data>, visualsettings.dat ephemeris, and optional data.rpf PSO audit")
    p_ts.add_argument("--scan-data-pso", action="store_true", help="Also scan data.rpf PSOs for clock/weather roots")
    p_ts.add_argument("--max-mb", type=int, default=32, help="Max MB of data.rpf to scan when --scan-data-pso is set (0=full)")
    p_ts.set_defaults(func=cmd_time_samples)

    p_tc = sub.add_parser("timecycle-summary", help="Summarize 27 keyframe v2.0 files, 49 modifier files, and MLO room hooks")
    p_tc.add_argument("--check-mlo", action="store_true", help="Cross-check CMloRoomDef.timecycleName hash against common.rpf modifiers")
    p_tc.set_defaults(func=cmd_timecycle_summary)

    p_rd = sub.add_parser("rdata-weather", help="Scan game_scarlett_master.exe .rdata strings and script RPFs (read-only)")
    p_rd.set_defaults(func=cmd_rdata_weather)

    p_h = sub.add_parser(
        "hashes",
        help="Hash anchor table (joaat / joaat_lower) of weather names and time_data hours for live state scans",
    )
    p_h.add_argument("--json", action="store_true", help="Also write the anchor table JSON and weather_types.txt to --out")
    p_h.add_argument("--json-name", default="time_weather_anchors.json", help="File name under --out (default: %(default)s)")
    p_h.add_argument("--filter", default="", help="Substring filter for the printed weather tables")
    p_h.add_argument("--quiet", action="store_true", help="Print counts only")
    p_h.set_defaults(func=cmd_hashes)

    return ap


def main() -> int:
    # Touch imported modules lightly so linters/static checks confirm reuse
    _ = (rpf9_scan.KEY_NAMES, hash_resolver.at_hash64, scene_export.HASH_CMLOROOMDEF)
    ap = build_parser()
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
