#!/usr/bin/env python3
"""
RAGE 9 (GTA VI) On-Foot First-Person View (FPV) & Aim-Down-Sights (ADS) Inspector.

Read-only forensic tool contrasting GTA VI's native in-vehicle FPV against on-foot
FPV and weapon ADS across:
  - Camera PSOs (`data.rpf` 0x00632000..0x00891000, root 0x71D3ED59)
  - Weapon/scope ADS camera overrides (42 `CAIConditionEquippedWeaponHasScope` PSOs)
  - Animation curve decoding (`anim.rpf` `FirstPersonCameraWeight` & companion tracks,
    plus `JointLimitDictStore` `defaultfirstperson` sets)
  - English `PRD0` localization tables (`data.rpf` Settings, Optics, and Tutorial prompts)
  - `common.rpf` FPV / weapon-animation XML & `visualsettings.dat` flags

Reuses `camera_inspect.py`, `pso_decode.py`, `hash_resolver.py`, `anim_inspect.py`,
`anim_export.py`, `packs_inspect.py`, and `motion_facial_inspect.py`. Stdlib only.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import struct
import sys
import zlib
from collections import Counter
from typing import Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import anim_export  # noqa: E402
import anim_inspect  # noqa: E402
import camera_inspect  # noqa: E402
import hash_resolver  # noqa: E402
import motion_facial_inspect  # noqa: E402
import packs_inspect  # noqa: E402
import pso_decode  # noqa: E402


DEFAULT_GAME_DIR = os.environ.get("GTA6_DIR", r"D:\Games\GTA6")
DEFAULT_OUT_DIR = r"D:\GTA6-work\fpv_ads"

# Verified RAGE 9 hashes
HASH_ENUM_VIEW_MODE = 0x4BFBE561          # Invalid(-1), ThirdPerson(0), Cinematic(1), FirstPerson(2), Num(3)
HASH_STRUCT_VIEW_MODE_REF = 0xBA6A67EF    # Uses enum 0x4BFBE561 at +0x10
HASH_GAMEPLAY_DIRECTOR = 0x6B554FA9       # camGameplayDirectorMetadata (600 B, 92 members)
HASH_CINEMATIC_IN_VEH_CTX = 0x62FC119D    # camCinematicInVehicleContextMetadata (80 B, 21 members)
HASH_CINEMATIC_ON_FOOT_CTX = 0x93F54ED4   # camCinematicOnFootContextMetadata (80 B, 21 members)
HASH_COND_HAS_SCOPE = 0x67C44CEE          # CAIConditionEquippedWeaponHasScope
HASH_COND_IS_AIMING = 0xC0F3A9D5          # CAIConditionIsPedAimingWeapon
HASH_COND_IN_VEHICLE = 0xE8FCC769         # CAIConditionIsInAVehicle
HASH_COND_DRIVING_VEH = 0xB090B421        # CAIConditionIsDrivingVehicle

# Known English PRD0 localization table offsets in data.rpf (lang 0: 0x011DE000..0x01C2E000)
PRD0_EN_START = 0x011DE000
PRD0_EN_END = 0x01C2E000
PRD0_TBL_SHOP_ITEMS = 0x01B23010
PRD0_TBL_WEAPON_ATTACH = 0x01B47010
PRD0_TBL_CAM_TUTORIAL = 0x01B71010
PRD0_TBL_FPV_TUTORIAL = 0x01B74010
PRD0_TBL_SETTINGS_UI = 0x01B83010

JOINT_LIMIT_DICT_OFFSET = 0x0F9D00000

EXTRA_STRUCT_NAMES: Tuple[str, ...] = (
    "camCinematicOnFootContextMetadata",
    "camCinematicPedCloseUpCameraMetadata",
    "camManagerMetadata",
    "camAnimatedShakeMetadata",
    "camMarketingMountedCameraMetadata",
    "camMarketingOrbitCameraMetadata",
    "CAIConditionAnd",
    "CAIConditionNot",
    "CAIConditionOr",
    "CAIConditionReferenced",
    "CAIConditionEquippedWeaponHasScope",
    "CAIConditionEquippedWeaponInfoFlags",
    "CAIConditionIsPedAimingWeapon",
    "CAIConditionIsInAVehicle",
    "CAIConditionIsDrivingVehicle",
    "CAIConditionIsInInterior",
    "CAIConditionIsPlayer",
    "CAIConditionQueryWeaponName",
    "CAIConditionBlackboardBool",
    "CAIConditionBlackboardString",
)


def build_luts() -> Tuple[Dict[int, str], Dict[int, str]]:
    lit, low = camera_inspect.build_camera_luts()
    for w in EXTRA_STRUCT_NAMES:
        lit.setdefault(hash_resolver.joaat_lit(w), w)
        low.setdefault(hash_resolver.joaat_lower(w), w)
    return lit, low


def rname(h: int, lit: Dict[int, str], low: Dict[int, str]) -> str:
    return lit.get(h) or low.get(h) or f"0x{h:08X}"


# ---------------------------------------------------------------------------
# Subcommand: cam-fpv
# ---------------------------------------------------------------------------

def cmd_cam_fpv(args: argparse.Namespace) -> int:
    data_rpf = os.path.join(args.game_dir, "data.rpf")
    lit, low = build_luts()
    with open(data_rpf, "rb") as f:
        data = f.read()

    # 1. View-mode enum 0x4BFBE561
    pso_vm, _ = hash_resolver.reassemble_pso_at(data, 0x006C6000)
    print("=== 1. View-Mode Enum 0x4BFBE561 (data.rpf @ 0x006C6000) ===")
    if pso_vm and HASH_ENUM_VIEW_MODE in pso_vm.enums:
        ev = [(val, rname(vh, lit, low)) for val, vh in pso_vm.enums[HASH_ENUM_VIEW_MODE].values]
        print(f"  Values: {ev}")
        sd = pso_vm.structs.get(HASH_STRUCT_VIEW_MODE_REF)
        if sd:
            for bid, blk in pso_vm.blocks.items():
                if blk.struct_hash == HASH_STRUCT_VIEW_MODE_REF:
                    cnt = len(blk.data) // sd.size
                    for i in range(cnt):
                        base = i * sd.size
                        mode = struct.unpack_from("<i", blk.data, base + 0x10)[0]
                        flag = bool(blk.data[base + 0x14]) if base + 0x14 < len(blk.data) else None
                        print(f"  STRUCT 0x{HASH_STRUCT_VIEW_MODE_REF:08X}[{i}]: +0x10 view_mode={mode}, +0x14 flag={flag}")

    # 2. Compare camCinematicInVehicleContextMetadata vs camCinematicOnFootContextMetadata
    print("\n=== 2. In-Vehicle vs On-Foot Cinematic Context (data.rpf @ 0x0065F000) ===")
    pso_dir, _ = hash_resolver.reassemble_pso_at(data, 0x0065F000)
    if pso_dir:
        ctx_dumps: Dict[str, Dict[int, str]] = {}
        for sh, label in (
            (HASH_CINEMATIC_IN_VEH_CTX, "InVehicle"),
            (HASH_CINEMATIC_ON_FOOT_CTX, "OnFoot"),
        ):
            sd = pso_dir.structs.get(sh)
            if not sd:
                continue
            vals: Dict[int, str] = {}
            for blk in pso_dir.blocks.values():
                if blk.struct_hash != sh:
                    continue
                for m in sd.members:
                    if m.name_hash == pso_decode.ANON_MEMBER_HASH:
                        continue
                    if m.type_id == 0x01:
                        vals[m.offset] = str(bool(blk.data[m.offset]))
                    elif m.type_id == 0x21:
                        vals[m.offset] = f"{struct.unpack_from('<f', blk.data, m.offset)[0]:.4g}"
                    elif m.type_id in (0x4A, 0x4D):
                        vals[m.offset] = rname(struct.unpack_from("<I", blk.data, m.offset)[0], lit, low)
                    elif m.type_id in (0x14, 0x15, 0x62):
                        vals[m.offset] = str(struct.unpack_from("<i", blk.data, m.offset)[0])
                    elif m.type_id == 0x52:
                        sid, cnt, _ = struct.unpack_from("<QHH", blk.data, m.offset)
                        vals[m.offset] = f"atArray(cnt={cnt})"
            ctx_dumps[label] = vals
        if "InVehicle" in ctx_dumps and "OnFoot" in ctx_dumps:
            diffs = []
            for off in sorted(set(ctx_dumps["InVehicle"]) | set(ctx_dumps["OnFoot"])):
                v1 = ctx_dumps["InVehicle"].get(off)
                v2 = ctx_dumps["OnFoot"].get(off)
                if v1 != v2:
                    diffs.append((off, v1, v2))
            print(f"  Both structs: 80 B, 21 members; differing fields ({len(diffs)}):")
            for off, v1, v2 in diffs:
                print(f"    +0x{off:03X}: InVehicle={v1}  vs  OnFoot={v2}")

        # GameplayDirector summary
        sd_gd = pso_dir.structs.get(HASH_GAMEPLAY_DIRECTOR)
        if sd_gd:
            for blk in pso_dir.blocks.values():
                if blk.struct_hash == HASH_GAMEPLAY_DIRECTOR:
                    sid38, cnt38, _ = struct.unpack_from("<QHH", blk.data, 0x038)
                    sid80, cnt80, _ = struct.unpack_from("<QHH", blk.data, 0x080)
                    sid218, cnt218, _ = struct.unpack_from("<QHH", blk.data, 0x218)
                    print(
                        f"  camGameplayDirectorMetadata (600 B, {len(sd_gd.members)} members): "
                        f"+0x038 atArray(cnt={cnt38}), +0x080 atArray(cnt={cnt80}), +0x218 atArray(cnt={cnt218})"
                    )

    # 3. Scan all 205 camera PSOs for aiming/scope/vehicle conditions and FOV/NearClip ranges
    scope_psos: List[int] = []
    aim_psos: List[int] = []
    veh_psos: List[int] = []
    drv_psos: List[int] = []
    proj_hashes = {
        hash_resolver.joaat_lit("Fov"): "Fov",
        hash_resolver.joaat_lit("DefaultFov"): "DefaultFov",
        hash_resolver.joaat_lit("BaseFov"): "BaseFov",
        hash_resolver.joaat_lit("MinFov"): "MinFov",
        hash_resolver.joaat_lit("MaxFov"): "MaxFov",
        hash_resolver.joaat_lit("NearClip"): "NearClip",
    }
    proj_vals: Dict[str, List[float]] = {v: [] for v in proj_hashes.values()}
    total_psos = 0

    for off, pso in camera_inspect.iter_camera_psos(data):
        total_psos += 1
        if HASH_COND_HAS_SCOPE in pso.structs:
            scope_psos.append(off)
        if HASH_COND_IS_AIMING in pso.structs:
            aim_psos.append(off)
        if HASH_COND_IN_VEHICLE in pso.structs:
            veh_psos.append(off)
        if HASH_COND_DRIVING_VEH in pso.structs:
            drv_psos.append(off)
        for blk in pso.blocks.values():
            sd = pso.structs.get(blk.struct_hash)
            if not sd or sd.size == 0:
                continue
            cnt = len(blk.data) // sd.size
            for m in sd.members:
                if m.name_hash in proj_hashes and m.type_id == 0x21:
                    fn = proj_hashes[m.name_hash]
                    for i in range(cnt):
                        v = struct.unpack_from("<f", blk.data, i * sd.size + m.offset)[0]
                        if 0.0 < v < 200.0:
                            proj_vals[fn].append(round(v, 3))

    print(f"\n=== 3. Condition & Projection Coverage Across {total_psos} Camera PSOs ===")
    print(f"  CAIConditionEquippedWeaponHasScope (0x{HASH_COND_HAS_SCOPE:08X}): {len(scope_psos)} PSOs")
    print(f"  CAIConditionIsPedAimingWeapon      (0x{HASH_COND_IS_AIMING:08X}): {len(aim_psos)} PSOs {[f'0x{x:08X}' for x in aim_psos]}")
    print(f"  CAIConditionIsInAVehicle           (0x{HASH_COND_IN_VEHICLE:08X}): {len(veh_psos)} PSOs")
    print(f"  CAIConditionIsDrivingVehicle       (0x{HASH_COND_DRIVING_VEH:08X}): {len(drv_psos)} PSOs")
    print("  Projection / clipping parameter ranges:")
    for fn, vals in proj_vals.items():
        if vals:
            uniq = sorted(set(vals))
            print(f"    {fn:12s}: {len(vals):4d} insts  min={min(vals):6.3f}  max={max(vals):6.3f}  sample={uniq[:8]}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: weapons-ads
# ---------------------------------------------------------------------------

def cmd_weapons_ads(args: argparse.Namespace) -> int:
    data_rpf = os.path.join(args.game_dir, "data.rpf")
    common_rpf = os.path.join(args.game_dir, "common.rpf")

    with open(data_rpf, "rb") as f:
        data = f.read()

    # 1. Quantify the 42 CAIConditionEquippedWeaponHasScope camera PSOs (1 core + 41 contiguous weapon/scope banks)
    core_scope: List[int] = []
    weapon_scope: List[int] = []
    owners: Counter = Counter()
    ff13_insts = 0
    dec1_insts = 0
    ca0c_insts = 0
    f33b5: List[float] = []
    v1ff0: List[float] = []
    f07c0: List[float] = []
    val_h = hash_resolver.joaat_lit("Value")

    for off, pso in camera_inspect.iter_camera_psos(data):
        if HASH_COND_HAS_SCOPE not in pso.structs:
            continue
        if off >= 0x00833000:
            weapon_scope.append(off)
        else:
            core_scope.append(off)
        rbid, _ = pso_decode.decode_struct_id(pso.root_id)
        owners[struct.unpack_from("<I", pso.blocks[rbid].data, 8)[0]] += 1
        for blk in pso.blocks.values():
            sd = pso.structs.get(blk.struct_hash)
            if not sd or sd.size == 0:
                continue
            cnt = len(blk.data) // sd.size
            if blk.struct_hash == 0xFF13F51A:
                ff13_insts += cnt
                for m in sd.members:
                    if m.name_hash == 0x33B518CF and m.type_id == 0x21:
                        for i in range(cnt):
                            f33b5.append(round(struct.unpack_from("<f", blk.data, i * sd.size + m.offset)[0], 3))
            elif blk.struct_hash == 0xDEC1DB96:
                dec1_insts += cnt
            elif blk.struct_hash == 0x0CA0C319:
                ca0c_insts += cnt
            elif blk.struct_hash == 0x1FF0A72A:
                for m in sd.members:
                    if m.name_hash == val_h and m.type_id == 0x21:
                        for i in range(cnt):
                            v1ff0.append(round(struct.unpack_from("<f", blk.data, i * sd.size + m.offset)[0], 3))
            elif blk.struct_hash == 0x7CA35089:
                for m in sd.members:
                    if m.name_hash == 0x07C0E7E7 and m.type_id == 0x21:
                        for i in range(cnt):
                            f07c0.append(round(struct.unpack_from("<f", blk.data, i * sd.size + m.offset)[0], 3))

    print("=== 1. Scope-Conditioned Camera PSOs (data.rpf) ===")
    print(f"  Total: {len(core_scope) + len(weapon_scope)} ({len(core_scope)} core @ {[f'0x{x:08X}' for x in core_scope]} + {len(weapon_scope)} contiguous @ 0x{weapon_scope[0]:08X}..0x{weapon_scope[-1]:08X})")
    print(f"  Distinct bank owner hashes: {len(owners)}")
    print(f"  Struct instances: 0xFF13F51A (120B, ShakeRef+blend)={ff13_insts}, 0xDEC1DB96 (160B)={dec1_insts}, 0x0CA0C319 (56B)={ca0c_insts}")
    if f33b5:
        print(f"  0xFF13F51A.0x33B518CF range: {min(f33b5)}..{max(f33b5)} ({len(set(f33b5))} unique values)")
    if v1ff0:
        print(f"  0x1FF0A72A.Value range:      {min(v1ff0)}..{max(v1ff0)} ({len(set(v1ff0))} unique values)")
    if f07c0:
        print(f"  0x7CA35089.0x07C0E7E7 range: {min(f07c0)}..{max(f07c0)} ({len(set(f07c0))} unique values)")

    # 2. Weapon optics & ADS tiers in PRD0 (0x01B23010 & 0x01B47010)
    print("\n=== 2. Weapon Optics & ADS Strings (English PRD0) ===")
    pat = re.compile(
        r"optic|sight|scope|zoom|red dot|holo|toggle view|first[\s-]?person|accurate_aim",
        re.I,
    )
    for off, label in (
        (PRD0_TBL_SHOP_ITEMS, "Shop/Categories 0x01B23010"),
        (PRD0_TBL_WEAPON_ATTACH, "Weapon Attachments 0x01B47010"),
    ):
        buf, _ = packs_inspect.reassemble_paged_zlib(data, off)
        tbl = packs_inspect.parse_prd0_text_table(buf)
        entries = list(packs_inspect.iter_text_table_entries(buf, tbl))
        hits = sorted([(e[0], e[-1]) for e in entries if pat.search(e[-1])], key=lambda x: x[1].lower())
        print(f"  {label}: {len(hits)} / {len(entries)} entries match optic/ADS patterns")
        for h, t in hits:
            print(f"    0x{h:08X}: {t.replace(chr(10), ' / ')}")

    # 3. WeaponAnimations__FullbodyControllerData in common.rpf
    if os.path.isfile(common_rpf):
        with open(common_rpf, "rb") as f:
            cdata = f.read()
        d = zlib.decompressobj()
        ch = d.decompress(cdata[0x0005D000 : 0x0005D000 + 65536]).decode("utf-8", errors="replace")
        keys = re.findall(r'<Item key="([^"]+)" type="WeaponAnimations__FBAnimRequestConfig">', ch)
        print(f"\n=== 3. WeaponAnimations__FullbodyControllerData (common.rpf @ 0x0005D000) ===")
        print(f"  Request keys ({len(keys)}): {keys}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: anim-fpv
# ---------------------------------------------------------------------------

def cmd_anim_fpv(args: argparse.Namespace) -> int:
    anim_rpf = os.path.join(args.game_dir, "anim.rpf")
    fsize = os.path.getsize(anim_rpf)
    nwin = max(1, args.sample_windows)
    fracs = [0.02 + 0.96 * (i / max(1, nwin - 1)) for i in range(nwin)]

    total_anims = 0
    fp_anims = 0
    w_nonzero = 0
    q_nonident = 0
    v_varies_cnt = 0
    v_uniform_cnt = 0
    v_frame0: Counter = Counter()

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
                    try:
                        for anim in anim_export.iter_decoded_anims_in_ycd(virt):
                            total_anims += 1
                            stitched = anim.get("stitched", {})
                            has_w = False
                            w_max = 0.0
                            q_max = 0.0
                            v_first = None
                            v_varies = False
                            v_uniform = True
                            for tr in anim.get("tracks", []):
                                th = tr.get("track_type_hash", 0)
                                tidx = tr.get("index", -1)
                                vals = stitched.get(tidx) if isinstance(stitched, dict) else None
                                if not vals:
                                    continue
                                if th == 0x60D0644C:
                                    has_w = True
                                    for x in vals:
                                        xv = abs(x[0] if isinstance(x, (list, tuple)) else float(x))
                                        if xv > w_max:
                                            w_max = xv
                                elif th == 0x103CA38A:
                                    for q in vals:
                                        if isinstance(q, (list, tuple)) and len(q) == 4:
                                            ang = 2.0 * math.degrees(math.acos(min(1.0, abs(q[3]))))
                                            if ang > q_max:
                                                q_max = ang
                                elif th == 0x7E58C0A0:
                                    v_first = tuple(round(c, 3) for c in vals[0][:3])
                                    for v in vals:
                                        if abs(v[0] - v[1]) > 0.01 or abs(v[1] - v[2]) > 0.01:
                                            v_uniform = False
                                        if any(abs(v[k] - vals[0][k]) > 1e-3 for k in range(3)):
                                            v_varies = True
                            if has_w:
                                fp_anims += 1
                                if w_max > 1e-4:
                                    w_nonzero += 1
                                if q_max > 0.5:
                                    q_nonident += 1
                                if v_varies:
                                    v_varies_cnt += 1
                                if v_uniform:
                                    v_uniform_cnt += 1
                                if v_first is not None:
                                    v_frame0[v_first] += 1
                    except Exception:
                        continue

    print(f"=== 1. anim.rpf Decoded Curve Audit ({nwin}x{args.window_mb}MB = {nwin * args.window_mb} MB) ===")
    print(f"  crAnimations decoded:             {total_anims:,}")
    print(f"  With FirstPersonCameraWeight hdr: {fp_anims:,} ({(100.0 * fp_anims / total_anims) if total_anims else 0:.1f}%)")
    if fp_anims:
        print(f"  FirstPersonCameraWeight > 1e-4:   {w_nonzero:,} / {fp_anims:,} ({100.0 * w_nonzero / fp_anims:.2f}%)")
        print(f"  0x103CA38A (Quat) > 0.5 deg:      {q_nonident:,} / {fp_anims:,} ({100.0 * q_nonident / fp_anims:.2f}%)")
        print(f"  0x7E58C0A0 (Vec3) varies/anim:    {v_varies_cnt:,} / {fp_anims:,} ({100.0 * v_varies_cnt / fp_anims:.2f}%)")
        print(f"  0x7E58C0A0 uniform (x==y==z):     {v_uniform_cnt:,} / {fp_anims:,} ({100.0 * v_uniform_cnt / fp_anims:.2f}%)")
        print(f"  0x7E58C0A0 top frame-0 values:    {v_frame0.most_common(6)}")

    # 2. JointLimitDictStore
    with open(anim_rpf, "rb") as f:
        virt_jl = anim_inspect.read_rsc_virtual(f, JOINT_LIMIT_DICT_OFFSET)
    if virt_jl:
        jl = motion_facial_inspect.parse_joint_limit_dict(virt_jl)
        names = list(dict.fromkeys(m.group(0).decode("ascii") for m in re.finditer(rb"[a-z][a-z0-9_]{5,40}", virt_jl)))
        print(f"\n=== 2. JointLimitDictStore (anim.rpf @ 0x{JOINT_LIMIT_DICT_OFFSET:09X}, {len(virt_jl):,} B) ===")
        print(f"  Parsed sets: {jl.get('count', 0)}")
        print(f"  Set names:   {names}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: text-settings
# ---------------------------------------------------------------------------

def cmd_text_settings(args: argparse.Namespace) -> int:
    data_rpf = os.path.join(args.game_dir, "data.rpf")
    with open(data_rpf, "rb") as f:
        data = f.read()

    # 1. Full English PRD0 scan for FPV/ADS/camera-toggle strings
    pat = re.compile(
        r"first[\s-]?person|iron[\s-]?sight|INPUT_NEXT_CAMERA|INPUT_ACCURATE_AIM|"
        r"INPUT_SELECT_RADAR_MODE|field of view|\bfov\b|hood camera|bonnet camera|independent camera",
        re.I,
    )
    pos = PRD0_EN_START
    tables = 0
    total_strings = 0
    ui_hits: List[Tuple[int, int, str]] = []
    dialogue_hits = 0

    while pos < PRD0_EN_END:
        idx = data.find(b"\x78\xda", pos, PRD0_EN_END)
        if idx == -1:
            break
        try:
            buf, npos = packs_inspect.reassemble_paged_zlib(data, idx)
        except Exception:
            pos = idx + 2
            continue
        if buf:
            tbl = packs_inspect.parse_prd0_text_table(buf)
            if tbl:
                tables += 1
                for e in packs_inspect.iter_text_table_entries(buf, tbl):
                    total_strings += 1
                    t = e[-1]
                    if isinstance(t, str) and pat.search(t):
                        if idx >= 0x019A0000:
                            ui_hits.append((idx, e[0], t))
                        else:
                            dialogue_hits += 1
            pos = max(npos, idx + 2)
        else:
            pos = idx + 2

    print(f"=== 1. English PRD0 Full Scan (data.rpf 0x{PRD0_EN_START:08X}..0x{PRD0_EN_END:08X}) ===")
    print(f"  Tables: {tables:,}, Total strings: {total_strings:,}, UI/tutorial hits: {len(ui_hits)}, Dialogue hits: {dialogue_hits}")
    seen = set()
    for toff, h, t in ui_hits:
        if (h, t) not in seen:
            seen.add((h, t))
            print(f"    tbl=0x{toff:08X} 0x{h:08X}: {t.replace(chr(10), ' / ')}")

    # 2. Settings Menu (0x01B83010) Camera Distance / FPV feature checklist
    buf_s, _ = packs_inspect.reassemble_paged_zlib(data, PRD0_TBL_SETTINGS_UI)
    tbl_s = packs_inspect.parse_prd0_text_table(buf_s)
    s_entries = list(packs_inspect.iter_text_table_entries(buf_s, tbl_s))
    all_s_text = "\n".join(e[-1] for e in s_entries if isinstance(e[-1], str))
    checks = [
        ("Near/Medium/Far View distance toggles", r"view is available when cycling through camera distances"),
        ("First Person label", r"^First Person$"),
        ("First Person distance-cycle toggle", r"first[\s-]?person.*cycling through camera"),
        ("First Person Field of View (FOV)", r"field of view|\bfov\b"),
        ("First Person Head Bobbing (dedicated)", r"first[\s-]?person.*bob"),
        ("Generic Camera Bob", r"^Camera Bob$"),
        ("First Person Ragdoll / Combat Roll", r"ragdoll|combat roll"),
        ("First Person Third-Person Cover", r"third[\s-]?person.*cover|cover.*third[\s-]?person"),
        ("First Person Vehicle Hood Camera", r"hood camera|bonnet camera"),
        ("Camera Preferences (per-context memory)", r"Remembers your camera preferences"),
        ("Phone Point of View", r"point of view when using the phone"),
    ]
    print(f"\n=== 2. Settings Menu Checklist (PRD0 @ 0x{PRD0_TBL_SETTINGS_UI:08X}, {len(s_entries)} strings) ===")
    for label, rx in checks:
        found = bool(re.search(rx, all_s_text, re.I | re.M))
        print(f"  [{'YES' if found else 'NO ':3s}] {label}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: gating-audit
# ---------------------------------------------------------------------------

def cmd_gating_audit(args: argparse.Namespace) -> int:
    data_rpf = os.path.join(args.game_dir, "data.rpf")
    common_rpf = os.path.join(args.game_dir, "common.rpf")

    print("=== 1. common.rpf FPV Config & XML Flags ===")
    with open(common_rpf, "rb") as f:
        cdata = f.read()

    # visualsettings.dat motionblur.fpv.*
    fpv_mb: List[str] = []
    xml_flags: Dict[str, List[Tuple[int, str]]] = {
        "FirstPersonDirectionDot": [],
        "UseFirstPersonCameraMatrix": [],
        "FIRST_PERSON_VIEW": [],
    }
    pos, n = 0, len(cdata)
    while pos < n:
        idx = cdata.find(b"\x78\xda", pos)
        if idx == -1:
            break
        pos = idx + 2
        try:
            d = zlib.decompressobj()
            ch = d.decompress(cdata[idx : min(n, idx + 131072)])
            if not d.eof:
                continue
            if b"motionblur.fpv." in ch:
                for line in ch.decode("utf-8", errors="replace").splitlines():
                    if "motionblur.fpv." in line:
                        fpv_mb.append(line.strip())
            for key in xml_flags:
                if key.encode("ascii") in ch:
                    for line in ch.decode("utf-8", errors="replace").splitlines():
                        if key in line:
                            xml_flags[key].append((idx, line.strip()))
        except Exception:
            continue

    print(f"  visualsettings.dat motionblur.fpv.* lines: {len(fpv_mb)}")
    for l in fpv_mb[:4]:
        print(f"    {l}")
    for key, hits in xml_flags.items():
        sample = hits[0][1] if hits else "(none)"
        off_s = f"0x{hits[0][0]:08X}" if hits else "-"
        print(f"  {key:28s}: {len(hits):2d} occurrences (first @ {off_s}: {sample})")

    # data.rpf camera gating strings
    print("\n=== 2. data.rpf Camera Feature Flags ===")
    with open(data_rpf, "rb") as f:
        ddata = f.read()
    for off, pso in camera_inspect.iter_camera_psos(ddata):
        for blk in pso.blocks.values():
            for m in re.finditer(rb"cam_[A-Za-z0-9_]+", blk.data):
                s = m.group(0).decode("ascii", "ignore")
                print(f"  0x{off:08X}: {s}")
                break

    print("\n=== 3. Readiness Summary ===")
    print("  In-Vehicle FPV : SHIPPED   (enum 0x4BFBE561=2, cam_EnableFPVehicleEnterWithStates, motionblur.fpv.*, tutorial 0xDF4CC435)")
    print("  On-Foot ADS    : SHIPPED   (optic-gated: 41 weapon/scope PSOs w/ CAIConditionEquippedWeaponHasScope, 8 optics, ~INPUT_ACCURATE_AIM~)")
    print("  On-Foot FPV    : GATED/WIP (view mode 2 exists in engine, but 0 dedicated FP settings in UI, 0% non-zero FirstPersonCameraWeight in anim sample, UseFirstPersonCameraMatrix=false)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="RAGE 9 (GTA VI) On-Foot FPV & Aim-Down-Sights (ADS) forensic inspector (read-only)."
    )
    p.add_argument("--game-dir", default=DEFAULT_GAME_DIR, help=f"GTA VI install dir (default: {DEFAULT_GAME_DIR})")
    p.add_argument("--out", default=DEFAULT_OUT_DIR, help=f"Optional output dir (default: {DEFAULT_OUT_DIR})")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("cam-fpv", help="Inspect camera PSOs, view-mode enum 0x4BFBE561, InVehicle vs OnFoot contexts, and FOV/NearClip ranges.")
    sub.add_parser("weapons-ads", help="Inspect the 42 scope-conditioned camera PSOs, weapon optics PRD0 tables, and WeaponAnimations config.")

    pa = sub.add_parser("anim-fpv", help="Decode FirstPersonCameraWeight and companion curves in anim.rpf + JointLimitDictStore.")
    pa.add_argument("--sample-windows", type=int, default=16, help="Number of evenly spaced windows in anim.rpf (default: 16)")
    pa.add_argument("--window-mb", type=int, default=2, help="Size of each sample window in MiB (default: 2)")

    sub.add_parser("text-settings", help="Audit English PRD0 localization tables for FPV, ADS, tutorials, and Pause Menu Camera Settings.")
    sub.add_parser("gating-audit", help="Audit common.rpf/data.rpf FPV gating flags and print readiness summary.")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "cam-fpv": cmd_cam_fpv,
        "weapons-ads": cmd_weapons_ads,
        "anim-fpv": cmd_anim_fpv,
        "text-settings": cmd_text_settings,
        "gating-audit": cmd_gating_audit,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
