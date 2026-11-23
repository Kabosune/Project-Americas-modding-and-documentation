#!/usr/bin/env python3
"""
RAGE 9 (GTA VI) Camera System Inspector & Noclip/FPV Feasibility Auditor.

Read-only inspector for GTA VI's camera metadata PSOs (`data.rpf`), camera mount
and visual/motion-blur configs (`common.rpf`), `.rdata` camera strings
(`game_scarlett_master.exe`, no disassembly), and first-person animation tracks
(`anim.rpf`).

Reuses `pso_decode.py`, `hash_resolver.py`, `exe_inspect.py`, `anim_inspect.py`,
and `script_inspect.py`. Stdlib only (Python 3.13).
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import struct
import sys
import zlib
from collections import Counter
from typing import Dict, Iterable, List, Optional, Set, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import anim_inspect  # noqa: E402
import exe_inspect  # noqa: E402
import hash_resolver  # noqa: E402
import pso_decode  # noqa: E402
import script_inspect  # noqa: E402


DEFAULT_GAME_DIR = os.environ.get("GTA6_DIR", r"D:\Games\GTA6")
DEFAULT_OUT_DIR = r"D:\GTA6-work\camera"

CAMERA_PSO_ROOT = 0x71D3ED59
CAMERA_LOC_PSO_ROOT = 0x70A72D3C
CAMERA_RPF_RANGE = (0x00632000, 0x00891000)
CAMERA_LOC_RPF_RANGE = (0x00891000, 0x0094A000)

# Verified RAGE 9 camera metadata vocabulary (pure algorithmic JOAAT-literal / lowercase lookup)
CAMERA_STRUCT_NAMES: Tuple[str, ...] = (
    "camAnimSceneDirectorMetadata",
    "camAnimatedCameraMetadata",
    "camCinematicDirectorMetadata",
    "camCinematicHeliChaseCameraMetadata",
    "camCinematicInVehicleContextMetadata",
    "camCinematicMountedCameraMetadata",
    "camCinematicMountedPartCameraMetadata",
    "camCinematicPositionCameraMetadata",
    "camCinematicStuntCameraMetadata",
    "camDebugDirectorMetadata",
    "camDepthOfFieldSettingsMetadata",
    "camEnvelopeMetadata",
    "camFreeCameraMetadata",
    "camGameplayDirectorMetadata",
    "camLookAheadHelperMetadata",
    "camLookAtDampingHelperMetadata",
    "camMarketingDirectorMetadata",
    "camOscillatorMetadata",
    "camReplayDirectorMetadata",
    "camScriptDirectorMetadata",
    "camScriptedCameraMetadata",
    "camScriptedFlyCameraMetadata",
    "camShakeMetadata",
    "camSpringMountMetadata",
)

CAMERA_MEMBER_NAMES: Tuple[str, ...] = (
    "AimOffset",
    "Amplitude",
    "AttachOffset",
    "BaseFov",
    "BlendDuration",
    "BlendInDuration",
    "BlendOutDuration",
    "BoneId",
    "BoundingBox",
    "Cameras",
    "CapsuleRadius",
    "CollisionRadius",
    "CollisionSettings",
    "Condition",
    "Conditions",
    "DampingRatio",
    "DefaultFov",
    "Directors",
    "Distance",
    "DistanceLimits",
    "DofSettings",
    "Duration",
    "Enable",
    "Enabled",
    "EnvelopeRef",
    "Flags",
    "ForwardAcceleration",
    "ForwardOffset",
    "Fov",
    "FovAcceleration",
    "FreeCameraRef",
    "Frequency",
    "Heading",
    "HeadingAcceleration",
    "HeadingLimits",
    "HeadingOffset",
    "HeightOffset",
    "InterpolationType",
    "IsEnabled",
    "Location",
    "LookAtOffset",
    "MaxDistance",
    "MaxFov",
    "MaxFovSpeed",
    "MaxOrbitDistance",
    "MaxPitch",
    "MaxRotationSpeed",
    "MaxSpeed",
    "MaxTranslationSpeed",
    "MetadataList",
    "MinDistance",
    "MinFov",
    "MinOrbitDistance",
    "MinPitch",
    "MinSpeed",
    "Mode",
    "MotionBlurStrength",
    "MoveSpeed",
    "Name",
    "NearClip",
    "Offset",
    "OrbitDistance",
    "Orientation",
    "PanSpeed",
    "Pitch",
    "PitchAcceleration",
    "PitchLimits",
    "PivotOffset",
    "PrimaryEntityOverride",
    "Priority",
    "PullAroundSettings",
    "Radius",
    "RelativeAttachOffset",
    "RollAcceleration",
    "Settings",
    "ShakeRef",
    "SideOffset",
    "SpringConstant",
    "StrafeAcceleration",
    "TargetOffset",
    "TestRadius",
    "VerticalAcceleration",
    "VerticalOffset",
    "ZoomSpeed",
)

CAMERA_ENUM_VALUES: Tuple[str, ...] = (
    "AnimScene",
    "Cinematic",
    "Cover",
    "Debug",
    "Default",
    "Editor",
    "FirstPerson",
    "FollowPed",
    "FollowVehicle",
    "Gameplay",
    "Invalid",
    "Marketing",
    "Medium",
    "Num",
    "PhotoMode",
    "Pitch",
    "Position",
    "PullAroundSettings",
    "Replay",
    "Roll",
    "Script",
    "Switch",
    "ThirdPerson",
    "Yaw",
)

CAMERA_ASSET_NAMES: Tuple[str, ...] = (
    "DEFAULT_FREE_CAMERA",
    "DEBUG_DIRECTOR",
    "DEFAULT_SCRIPTED_CAMERA",
    "DEFAULT_SCRIPTED_FLY_CAMERA",
    "DEFAULT_ANIMATED_CAMERA",
    "DEFAULT_GAMEPLAY_DIRECTOR",
    "DEFAULT_MARKETING_DIRECTOR",
    "DEFAULT_CINEMATIC_DIRECTOR",
    "DEFAULT_SCRIPT_DIRECTOR",
    "DEFAULT_REPLAY_DIRECTOR",
    "DEFAULT_ANIM_SCENE_DIRECTOR",
)

FP_TRACK_HASHES: Dict[int, str] = {
    0x60D0644C: "FirstPersonCameraWeight",
    0x6DDEF121: "CameraTranslation",
    0xD9AD1A74: "CameraRotation",
    0x6B9FD04E: "CameraFOV",
    0x103CA38A: "FP_Companion_Quat_0x103CA38A",
    0x7E58C0A0: "FP_Companion_Vec3_0x7E58C0A0",
    0xBD8D191D: "FP_Companion_Quat_0xBD8D191D",
}


def build_camera_luts() -> Tuple[Dict[int, str], Dict[int, str]]:
    """Return (lit32_lut, low32_lut) for camera structs, members, enums, and asset names."""
    lit: Dict[int, str] = {}
    low: Dict[int, str] = {}
    for w in itertools.chain(
        CAMERA_STRUCT_NAMES,
        CAMERA_MEMBER_NAMES,
        CAMERA_ENUM_VALUES,
        hash_resolver.STANDARD_RAGE_VOCAB,
    ):
        lit.setdefault(hash_resolver.joaat_lit(w), w)
        low.setdefault(hash_resolver.joaat_lower(w), w)
    for w in CAMERA_ASSET_NAMES:
        low.setdefault(hash_resolver.joaat_lower(w), w)
        lit.setdefault(hash_resolver.joaat_lit(w), w)
    return lit, low


def find_nested_rpf9_headers(data: bytes, start: int = 0x1000, end: Optional[int] = None) -> List[Tuple[int, int, int, int]]:
    """Find 4KB-aligned nested RPF9 headers returning (offset, entry_count, key_id, version_flags)."""
    out: List[Tuple[int, int, int, int]] = []
    limit = end if end is not None else len(data)
    pos = start
    while pos < limit:
        idx = data.find(b"9FPR", pos, limit)
        if idx == -1:
            break
        if idx % 0x1000 == 0 and idx + 64 <= len(data):
            cnt, key_id, ver = struct.unpack_from("<III", data, idx + 0x24)
            if (ver & 0xFFFF0000) == 0x00090000:
                out.append((idx, cnt, key_id, ver))
        pos = idx + 4
    return out


def iter_camera_psos(data: bytes, start: int = CAMERA_RPF_RANGE[0], end: int = CAMERA_RPF_RANGE[1]):
    """Yield (offset, PsoFile) for all 0x71D3ED59 camera PSOs in [start, end)."""
    pos = start
    limit = min(end, len(data))
    while pos < limit:
        idx = data.find(b"\x78\xda", pos, limit)
        if idx == -1:
            break
        pso, next_pos = hash_resolver.reassemble_pso_at(data, idx)
        if pso is not None:
            rbid, _ = pso_decode.decode_struct_id(pso.root_id)
            rh = pso.blocks[rbid].struct_hash if rbid in pso.blocks else 0
            if rh == CAMERA_PSO_ROOT:
                yield idx, pso
            pos = next_pos
        else:
            pos = idx + 2


def extract_camera_meta_xml(common_rpf: str) -> Optional[Tuple[int, str]]:
    """Locate and decompress common:/data/camera.meta CDataFileMgr__ContentChangeSetDef XML."""
    if not os.path.isfile(common_rpf):
        return None
    with open(common_rpf, "rb") as f:
        data = f.read()
    pos = 0
    n = len(data)
    while pos < n:
        idx = data.find(b"\x78\xda", pos)
        if idx == -1:
            break
        pos = idx + 2
        try:
            d = zlib.decompressobj()
            chunk = d.decompress(data[idx : min(n, idx + 65536)])
            if d.eof and b"<id>common:/data/camera.meta</id>" in chunk:
                return idx, chunk.decode("utf-8", errors="replace")
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# Subcommand: scan-psos
# ---------------------------------------------------------------------------

def cmd_scan_psos(args: argparse.Namespace) -> int:
    data_rpf = os.path.join(args.game_dir, "data.rpf")
    common_rpf = os.path.join(args.game_dir, "common.rpf")
    lit, low = build_camera_luts()

    meta_xml = extract_camera_meta_xml(common_rpf)
    print(f"=== Camera Mount Config ({common_rpf}) ===")
    if meta_xml:
        moff, txt = meta_xml
        files = re.findall(r"<filename>([^<]+)</filename>", txt)
        ftypes = re.findall(r"<fileType>([^<]+)</fileType>", txt)
        print(f"  common:/data/camera.meta @ 0x{moff:08X} ({len(txt)} B)")
        print(f"  Mounted entries ({len(files)}): {', '.join(files)}")
        if ftypes:
            print(f"  FileTypes: {', '.join(ftypes)}")
    else:
        print("  common:/data/camera.meta not found")

    with open(data_rpf, "rb") as f:
        data = f.read()

    nested = find_nested_rpf9_headers(data, CAMERA_RPF_RANGE[0], CAMERA_RPF_RANGE[1])
    by_rpf: Counter = Counter()
    s_all: Set[int] = set()
    m_all: Set[int] = set()
    e_all: Set[int] = set()
    ev_all: Set[int] = set()
    plain_strs: Set[str] = set()
    pso_sizes: List[Tuple[int, int, int, int]] = []

    for off, pso in iter_camera_psos(data):
        enc = None
        for noff, cnt, _kid, _ver in nested:
            if noff <= off:
                enc = (noff, cnt)
            else:
                break
        by_rpf[enc] += 1
        pso_sizes.append((off, pso.total_size, pso.num_structs, pso.num_enums))
        for sd in pso.struct_list:
            if sd.name_hash > 0x1000:
                s_all.add(sd.name_hash)
            for m in sd.members:
                if m.name_hash > 0x1000:
                    m_all.add(m.name_hash)
        for ed in pso.enum_list:
            if ed.name_hash > 0x1000:
                e_all.add(ed.name_hash)
            for _, vh in ed.values:
                if vh > 0x1000:
                    ev_all.add(vh)
        for blk in pso.blocks.values():
            if blk.struct_hash == 0x10:
                for p in blk.data.split(b"\x00"):
                    if 2 <= len(p) <= 128 and all(32 <= b < 127 for b in p):
                        plain_strs.add(p.decode("ascii"))

    print(f"\n=== Camera PSOs in {os.path.basename(data_rpf)} (root=0x{CAMERA_PSO_ROOT:08X}) ===")
    for (noff, cnt), found_cnt in sorted(by_rpf.items()):
        print(f"  Nested RPF9 @ 0x{noff:08X} (hdr_entries={cnt:3d}): {found_cnt:3d} camera PSOs")
    print(f"  Total camera PSOs : {len(pso_sizes)}")
    print(f"  Unique structs    : {len(s_all):,} (resolved by camera LUT: {sum(1 for h in s_all if h in lit)})")
    print(f"  Unique members    : {len(m_all):,} (resolved by camera LUT: {sum(1 for h in m_all if h in lit)})")
    print(f"  Unique enums      : {len(e_all):,} (resolved values: {sum(1 for h in ev_all if h in lit)}/{len(ev_all):,})")
    print(f"  Plaintext strings : {len(plain_strs)}")

    print("\n  Resolved camera structs:")
    for nm in sorted(lit[h] for h in s_all if h in lit):
        print(f"    0x{hash_resolver.joaat_lit(nm):08X}  {nm}")

    print("\n  Largest camera PSOs:")
    for off, sz, ns, ne in sorted(pso_sizes, key=lambda x: -x[1])[: args.limit]:
        print(f"    0x{off:08X}  {sz:8,d} B  structs={ns:3d}  enums={ne:2d}")

    # Also report the 4th camera nested RPF9 (0x00891000, root 0x70A72D3C: location/trigger PSOs)
    loc_psos = 0
    loc_structs: Set[int] = set()
    loc_enums: Set[int] = set()
    pos = CAMERA_LOC_RPF_RANGE[0]
    limit = min(CAMERA_LOC_RPF_RANGE[1], len(data))
    while pos < limit:
        idx = data.find(b"\x78\xda", pos, limit)
        if idx == -1:
            break
        pso, next_pos = hash_resolver.reassemble_pso_at(data, idx)
        if pso is not None:
            rbid, _ = pso_decode.decode_struct_id(pso.root_id)
            rh = pso.blocks[rbid].struct_hash if rbid in pso.blocks else 0
            if rh == CAMERA_LOC_PSO_ROOT:
                loc_psos += 1
                for sd in pso.struct_list:
                    if sd.name_hash > 0x1000:
                        loc_structs.add(sd.name_hash)
                for ed in pso.enum_list:
                    if ed.name_hash > 0x1000:
                        loc_enums.add(ed.name_hash)
            pos = next_pos
        else:
            pos = idx + 2
    print(f"\n=== 4th Camera Nested RPF9 @ 0x{CAMERA_LOC_RPF_RANGE[0]:08X} (root=0x{CAMERA_LOC_PSO_ROOT:08X}) ===")
    print(
        f"  Location/trigger PSOs: {loc_psos}  "
        f"(structs={len(loc_structs)}, overlap w/ 0x71D3ED59={len(loc_structs & s_all)}; "
        f"enums={len(loc_enums)}, overlap={len(loc_enums & e_all)})"
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand: inspect-pso
# ---------------------------------------------------------------------------

def cmd_inspect_pso(args: argparse.Namespace) -> int:
    data_rpf = os.path.join(args.game_dir, "data.rpf")
    off = int(args.offset, 0)
    lit, low = build_camera_luts()

    with open(data_rpf, "rb") as f:
        f.seek(off)
        chunk = f.read(4 * 1024 * 1024)
    pso, _ = hash_resolver.reassemble_pso_at(chunk, 0)
    if pso is None:
        print(f"Failed to parse PSIN PSO at 0x{off:X}", file=sys.stderr)
        return 1

    rbid, _ = pso_decode.decode_struct_id(pso.root_id)
    rh = pso.blocks[rbid].struct_hash if rbid in pso.blocks else 0
    print(f"=== Camera PSO @ 0x{off:08X} ({pso.total_size:,} B) ===")
    print(f"  Root   : {lit.get(rh, f'0x{rh:08X}')} (0x{rh:08X})")
    print(f"  Counts : structs={pso.num_structs}, enums={pso.num_enums}, blocks={pso.num_blocks}")

    shown = 0
    for sd in pso.struct_list:
        sname = lit.get(sd.name_hash)
        if args.resolved_only and not sname:
            continue
        if args.limit and shown >= args.limit:
            break
        shown += 1
        label = sname or f"0x{sd.name_hash:08X}"
        inst_cnt = sum(len(b.data) // sd.size for b in pso.blocks.values() if b.struct_hash == sd.name_hash and sd.size > 0)
        print(f"\n  STRUCT {label} (0x{sd.name_hash:08X}) size={sd.size}B members={len(sd.members)} instances={inst_cnt}")
        for m in sd.members:
            if m.name_hash == pso_decode.ANON_MEMBER_HASH:
                continue
            mname = lit.get(m.name_hash, f"0x{m.name_hash:08X}")
            tname = pso_decode.PSO_TYPES.get(m.type_id, f"0x{m.type_id:02X}")
            print(f"    +0x{m.offset:03X}  {mname:28s}  {tname:18s}  sub=0x{m.sub_type:02X}")

    if args.show_enums and pso.enum_list:
        print("\n  ENUMS:")
        for ed in pso.enum_list:
            enm = lit.get(ed.name_hash, f"0x{ed.name_hash:08X}")
            vals = [f"{v}={lit.get(vh, f'0x{vh:08X}')}" for v, vh in ed.values]
            print(f"    {enm} ({len(ed.values)}): {', '.join(vals[:12])}{' ...' if len(vals) > 12 else ''}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: rdata-cams
# ---------------------------------------------------------------------------

def cmd_rdata_cams(args: argparse.Namespace) -> int:
    exe_path = os.path.join(args.game_dir, "game_scarlett_master.exe")
    pe = exe_inspect.Pe64Image(exe_path)
    strs = pe.extract_rdata_strings(min_len=4)

    cam_exact = [
        s
        for s in strs
        if any(
            k in s.lower()
            for k in (
                "camera",
                "camflg",
                "prevcammode",
                "firstperson",
                "first_person",
                "freecam",
                "noclip",
                "photomode",
                "focusped",
                "focusmodetrail",
            )
        )
    ]

    print(f"=== Scarlett Executable .rdata Camera/Focus Inventory ({os.path.basename(exe_path)}) ===")
    print(f"  Unique .rdata ASCII strings (>=4 chars): {len(strs):,}")
    print(f"  Camera/Focus/PhotoMode strings matched : {len(cam_exact)}")
    for s in sorted(set(cam_exact)):
        print(f"    {s}")

    # Script RPF check
    for rel in ("script.rpf", os.path.join("pack", "story000", "story000_script.rpf")):
        spath = os.path.join(args.game_dir, rel)
        if not os.path.isfile(spath):
            continue
        with open(spath, "rb") as f:
            sdata = f.read()
        rpfs = script_inspect.find_rpf9_headers(sdata)
        cam_hits: Set[str] = set()
        pso_total = 0
        for idx, (start, _hdr) in enumerate(rpfs[1:]):
            end = rpfs[idx + 2][0] if idx + 2 < len(rpfs) else len(sdata)
            buf = sdata[start:end]
            streams = script_inspect.scan_zlib_streams(buf)
            if streams and streams[0][2][:4] == b"PSIN":
                psos = script_inspect.reassemble_psos(buf, start)
                pso_total += len(psos)
                for item in psos:
                    try:
                        pso = pso_decode.parse_pso_bytes(item["data"])
                    except Exception:
                        continue
                    for blk in pso.blocks.values():
                        if blk.struct_hash == 0x10:
                            for p in blk.data.split(b"\x00"):
                                if 3 <= len(p) <= 96 and all(32 <= b < 127 for b in p):
                                    st = p.decode("ascii")
                                    if any(k in st.lower() for k in ("cam", "fpv", "first_person", "firstperson", "photo")):
                                        cam_hits.add(st)
        print(f"\n  Script archive {rel}: {pso_total:,} PSOs scanned, camera plaintext strings={len(cam_hits)}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: fpv-audit
# ---------------------------------------------------------------------------

def cmd_fpv_audit(args: argparse.Namespace) -> int:
    data_rpf = os.path.join(args.game_dir, "data.rpf")
    common_rpf = os.path.join(args.game_dir, "common.rpf")
    anim_rpf = os.path.join(args.game_dir, "anim.rpf")
    lit, _ = build_camera_luts()

    # 1. data.rpf camera PSOs: FirstPerson & PhotoMode enums + plaintext flags
    with open(data_rpf, "rb") as f:
        ddata = f.read()

    h_fp = hash_resolver.joaat_lit("FirstPerson")
    h_pm = hash_resolver.joaat_lit("PhotoMode")
    fp_enum_psos: List[Tuple[int, int, int]] = []
    pm_enum_psos: List[Tuple[int, int, int]] = []
    fp_strings: Set[str] = set()

    for off, pso in iter_camera_psos(ddata):
        for ed in pso.enum_list:
            vhs = {vh for _, vh in ed.values}
            if h_fp in vhs:
                fp_enum_psos.append((off, ed.name_hash, len(ed.values)))
            if h_pm in vhs:
                pm_enum_psos.append((off, ed.name_hash, len(ed.values)))
        for blk in pso.blocks.values():
            if blk.struct_hash == 0x10:
                for p in blk.data.split(b"\x00"):
                    if 3 <= len(p) <= 128 and all(32 <= b < 127 for b in p):
                        s = p.decode("ascii")
                        if any(k in s.lower() for k in ("fp", "first", "photo", "focus")):
                            fp_strings.add(s)

    print("=== 1. Camera PSO FPV & PhotoMode Audit (data.rpf) ===")
    print(f"  PSOs containing enum value 'FirstPerson' : {len(fp_enum_psos)}")
    for off, eh, nvals in fp_enum_psos[:10]:
        print(f"    PSO @ 0x{off:08X}  enum=0x{eh:08X} ({nvals} values)")
    print(f"  PSOs containing enum value 'PhotoMode'   : {len(pm_enum_psos)}")
    print(f"  FP / PhotoMode / Focus plaintext flags   : {sorted(fp_strings)}")

    # 2. common.rpf visualsettings / XML FPV & PhotoMode hooks
    with open(common_rpf, "rb") as f:
        cdata = f.read()
    fpv_mb_lines: List[str] = []
    pm_tc_names: Set[str] = set()
    fp_xml_flags: Set[str] = set()
    pos = 0
    n = len(cdata)
    while pos < n:
        idx = cdata.find(b"\x78\xda", pos)
        if idx == -1:
            break
        pos = idx + 2
        try:
            d = zlib.decompressobj()
            chunk = d.decompress(cdata[idx : min(n, idx + 262144)])
            if not d.eof or len(chunk) < 16:
                continue
        except Exception:
            continue
        low = chunk.lower()
        if b"motionblur.fpv." in low:
            for line in chunk.decode("utf-8", errors="ignore").splitlines():
                if "motionblur.fpv." in line:
                    fpv_mb_lines.append(line.strip())
        if b"photomode_" in low:
            for m in re.findall(rb'name="(PhotoMode_[^"]+)"', chunk):
                pm_tc_names.add(m.decode("ascii", errors="ignore"))
        if b"first_person_view" in low or b"usefirstpersoncameramatrix" in low or b"firstpersondirectiondot" in low:
            for line in chunk.decode("utf-8", errors="ignore").splitlines():
                ls = line.strip()
                if any(k in ls.lower() for k in ("first_person_view", "usefirstpersoncameramatrix", "firstpersondirectiondot")):
                    fp_xml_flags.add(ls)

    print("\n=== 2. common.rpf FPV & PhotoMode Configs ===")
    print(f"  visualsettings motionblur.fpv.* lines ({len(fpv_mb_lines)}):")
    for l in fpv_mb_lines:
        print(f"    {l}")
    print(f"  XML First-Person flags ({len(fp_xml_flags)}): {sorted(fp_xml_flags)}")
    print(f"  PhotoMode timecycle modifiers ({len(pm_tc_names)}): {sorted(pm_tc_names)[:12]}{' ...' if len(pm_tc_names) > 12 else ''}")

    # 3. anim.rpf sampled audit for FirstPersonCameraWeight & camera tracks
    if os.path.isfile(anim_rpf):
        fsize = os.path.getsize(anim_rpf)
        fracs = [0.10 + 0.85 * (i / max(1, args.sample_windows - 1)) for i in range(args.sample_windows)]
        track_counts: Counter = Counter()
        cooccur: Counter = Counter()
        ycds = 0
        anims = 0
        fp_anims = 0
        with open(anim_rpf, "rb") as f:
            for base_off, win_len in anim_inspect.iter_windows(
                fsize, 0, 0, sample_fracs=fracs, sample_window_mb=args.window_mb
            ):
                f.seek(base_off)
                buf = f.read(win_len)
                for rel in range(0, len(buf) - 32, 0x1000):
                    if buf[rel : rel + 16] == b"\x00" * 16 and buf[rel + 16 : rel + 18] == b"\x78\xda":
                        virt = anim_inspect.read_rsc_virtual(f, base_off + rel)
                        if not virt:
                            continue
                        ycd = anim_inspect.parse_clip_dictionary_full(virt)
                        if not ycd:
                            continue
                        ycds += 1
                        for anim in ycd.get("anims", []):
                            anims += 1
                            tsum = anim.get("track_summary", {})
                            present: Set[str] = set()
                            for k, cnt in tsum.items():
                                base_name = k.split("(", 1)[0]
                                if base_name in (
                                    "FirstPersonCameraWeight",
                                    "CameraTranslation",
                                    "CameraRotation",
                                    "CameraFOV",
                                    "0x103CA38A",
                                    "0x7E58C0A0",
                                    "0xBD8D191D",
                                ):
                                    track_counts[k] += cnt
                                    present.add(base_name)
                            if "FirstPersonCameraWeight" in present:
                                fp_anims += 1
                                for comp in ("0x103CA38A", "0x7E58C0A0", "0xBD8D191D"):
                                    if comp in present:
                                        cooccur[comp] += 1

        print(f"\n=== 3. anim.rpf Camera & FPV Track Sample ({args.sample_windows}x{args.window_mb}MB) ===")
        print(f"  YCDs scanned: {ycds:,}, crAnimations: {anims:,}, with FirstPersonCameraWeight: {fp_anims:,}")
        for name, cnt in track_counts.most_common():
            print(f"    {name:34s}: {cnt:,}")
        if fp_anims:
            print(f"  FP companion co-occurrence w/ FirstPersonCameraWeight: {dict(cooccur)}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: dump-params
# ---------------------------------------------------------------------------

def _read_struct_instances(pso: pso_decode.PsoFile, struct_hash: int, lit: Dict[int, str], low: Dict[int, str]) -> List[dict]:
    sd = pso.structs.get(struct_hash)
    if not sd or sd.size <= 0:
        return []
    out: List[dict] = []
    for blk in pso.blocks.values():
        if blk.struct_hash != struct_hash:
            continue
        cnt = len(blk.data) // sd.size
        for i in range(cnt):
            base = i * sd.size
            row: Dict[str, object] = {}
            for m in sd.members:
                if m.name_hash == pso_decode.ANON_MEMBER_HASH:
                    continue
                mname = lit.get(m.name_hash, f"0x{m.name_hash:08X}")
                off = base + m.offset
                if m.type_id == 0x21 and off + 4 <= len(blk.data):
                    row[mname] = round(struct.unpack_from("<f", blk.data, off)[0], 4)
                elif m.type_id == 0x01 and off + 1 <= len(blk.data):
                    row[mname] = bool(blk.data[off])
                elif m.type_id in (0x4A, 0x4D) and off + 4 <= len(blk.data):
                    v = struct.unpack_from("<I", blk.data, off)[0]
                    resolved = low.get(v) or lit.get(v)
                    row[mname] = f"{resolved} (0x{v:08X})" if resolved else f"0x{v:08X}"
                elif m.type_id == 0x15 and off + 4 <= len(blk.data):
                    row[mname] = struct.unpack_from("<I", blk.data, off)[0]
                elif m.type_id == 0x31 and off + 12 <= len(blk.data):
                    row[mname] = [round(x, 4) for x in struct.unpack_from("<3f", blk.data, off)]
            out.append(row)
    return out


def cmd_dump_params(args: argparse.Namespace) -> int:
    data_rpf = os.path.join(args.game_dir, "data.rpf")
    lit, low = build_camera_luts()

    with open(data_rpf, "rb") as f:
        data = f.read()

    pso_free, _ = hash_resolver.reassemble_pso_at(data, 0x0063F000)
    pso_dir, _ = hash_resolver.reassemble_pso_at(data, 0x0065F000)
    pso_core, _ = hash_resolver.reassemble_pso_at(data, 0x00633000)

    dump: Dict[str, object] = {}
    if pso_free:
        dump["camFreeCameraMetadata@0x0063F000"] = _read_struct_instances(
            pso_free, hash_resolver.joaat_lit("camFreeCameraMetadata"), lit, low
        )
        dump["camScriptedCameraMetadata@0x0063F000"] = _read_struct_instances(
            pso_free, hash_resolver.joaat_lit("camScriptedCameraMetadata"), lit, low
        )
    if pso_dir:
        dump["camDebugDirectorMetadata@0x0065F000"] = _read_struct_instances(
            pso_dir, hash_resolver.joaat_lit("camDebugDirectorMetadata"), lit, low
        )
        dump["camScriptDirectorMetadata@0x0065F000"] = _read_struct_instances(
            pso_dir, hash_resolver.joaat_lit("camScriptDirectorMetadata"), lit, low
        )
        dump["camMarketingDirectorMetadata@0x0065F000"] = _read_struct_instances(
            pso_dir, hash_resolver.joaat_lit("camMarketingDirectorMetadata"), lit, low
        )

    if pso_core:
        fov_samples: List[dict] = []
        for sd in pso_core.struct_list:
            for m in sd.members:
                mn = lit.get(m.name_hash)
                if mn in ("Fov", "NearClip", "MinDistance", "MaxDistance"):
                    insts = _read_struct_instances(pso_core, sd.name_hash, lit, low)
                    if insts:
                        fov_samples.append(
                            {
                                "struct": lit.get(sd.name_hash, f"0x{sd.name_hash:08X}"),
                                "size": sd.size,
                                "field": mn,
                                "offset": f"+0x{m.offset:03X}",
                                "samples": [r.get(mn) for r in insts[:4]],
                            }
                        )
        dump["core_fov_clip_samples@0x00633000"] = fov_samples

    for section, val in dump.items():
        print(f"=== {section} ===")
        print(json.dumps(val, indent=2))

    if args.save_json:
        os.makedirs(args.out, exist_ok=True)
        out_path = os.path.join(args.out, "camera_params.json")
        with open(out_path, "w", encoding="utf-8") as wf:
            json.dump(dump, wf, indent=2)
        print(f"\nSaved JSON to {out_path}")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(
        description="RAGE 9 (GTA VI) Camera System Inspector & Noclip/FPV Feasibility Auditor"
    )
    ap.add_argument(
        "--game-dir",
        default=DEFAULT_GAME_DIR,
        help="Path to GTA VI game directory (default: env GTA6_DIR else D:\\Games\\GTA6)",
    )
    ap.add_argument(
        "--out",
        default=DEFAULT_OUT_DIR,
        help="Output directory for exported JSON summaries (default: D:\\GTA6-work\\camera)",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan-psos", help="Scan data.rpf camera PSOs and common:/data/camera.meta mounts")
    p_scan.add_argument("--limit", type=int, default=10, help="Number of largest camera PSOs to list")

    p_insp = sub.add_parser("inspect-pso", help="Inspect a single camera PSO in data.rpf by offset")
    p_insp.add_argument("--offset", required=True, help="Hex or decimal offset in data.rpf (e.g. 0x0063F000)")
    p_insp.add_argument("--resolved-only", action="store_true", help="Only print structs with resolved names")
    p_insp.add_argument("--show-enums", action="store_true", help="Also print enum tables")
    p_insp.add_argument("--limit", type=int, default=20, help="Max structs to print (0 = all)")

    sub.add_parser("rdata-cams", help="Inspect game_scarlett_master.exe .rdata and script RPFs for camera strings")

    p_fpv = sub.add_parser("fpv-audit", help="Audit native FPV and PhotoMode hooks across data.rpf, common.rpf, anim.rpf")
    p_fpv.add_argument("--sample-windows", type=int, default=8, help="Number of anim.rpf sample windows")
    p_fpv.add_argument("--window-mb", type=int, default=2, help="Window size in MB per anim.rpf sample")

    p_dump = sub.add_parser("dump-params", help="Dump decoded parameters for camFreeCamera, camDebugDirector, and core FOV/NearClip structs")
    p_dump.add_argument("--save-json", action="store_true", help="Write camera_params.json to --out directory")

    args = ap.parse_args()
    if args.cmd == "scan-psos":
        return cmd_scan_psos(args)
    if args.cmd == "inspect-pso":
        return cmd_inspect_pso(args)
    if args.cmd == "rdata-cams":
        return cmd_rdata_cams(args)
    if args.cmd == "fpv-audit":
        return cmd_fpv_audit(args)
    if args.cmd == "dump-params":
        return cmd_dump_params(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
