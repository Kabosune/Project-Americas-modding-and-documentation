#!/usr/bin/env python3
"""
vehicle_frag_analyzer.py - RAGE 9 (GTA VI) Vehicle Fragment Shattermap, Tuning & Metadata Cross-Linker

Standalone Python 3 (stdlib-only) CLI for deep analysis of RAGE 9 vehicle & destructible
.yft (gtaFragType) resources in the game dir (--game-dir; default: env GTA6_DIR, else
D:\\Games\\GTA6; assets & metadata only, zero executables):

  - shattermap   : Decode CWGV 2-span RLE 2D shattermaps inside HWGV vehicle windows with
                   exact byte-consumption verification, ASCII silhouette rendering, and
                   optional binary PGM (P5) export.
  - tuning       : Dump complete fragTypeGroup (0x70 B) float16 tuning parameters,
                   damaged/broken swap child ranges ([end_undam .. end_dam), composite_idx=0xFFFF),
                   and gtaFragType +0x38 (0x40 B stride) interior/cloth convex proxy bounds.
  - vehicle-link : Cross-link vehicle .yft fragment geometry/skeleton/mass/wheels/seats/windows
                   against data.rpf (@ 0x1C35B000) modular HandlingData PSO and common.rpf
                   CVehiclePerformanceMaps / CVehicleBaseRatingsAndEstimatesMap XMLs.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import struct
import sys
import zlib
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import yft_inspect as yi  # noqa: E402
import pso_decode as pd  # noqa: E402
import hash_resolver as hr  # noqa: E402
import gta6_paths  # noqa: E402
import handling_inspect as hi  # noqa: E402

TOOL = "vehicle_frag_analyzer"
DEFAULT_REL = "levels.rpf"


ASCII_RAMP = " .:-=+*#%@"

# Known modular handling component struct hashes in data.rpf @ 0x1C35B000
HANDLING_COMP_NAMES: Dict[int, str] = {
    0xB4E0F8B0: "BasePhysics",
    0xEDF48412: "DrivetrainTraction",
    0xBDAF2DC0: "Suspension",
    0x7475B8EA: "Damage",
    0x88D3A1A3: "EngineFluids",
    0x6FDD2F18: "CarDynamics",
    0x0DA11ED9: "TopSpeed",
    0x6D59C63D: "FlyingHandling",
    0x53C1E998: "BikeHandling",
    0xC746F5ED: "ChassisFlags",
    0x82173B9E: "AudioOrSub",
}


# ---------------------------------------------------------------------------
# 1. CWGV 2-Span RLE Shattermap Decoder
# ---------------------------------------------------------------------------

def decode_cwgv_payload(width: int, height: int, payload: bytes) -> Dict[str, Any]:
    """Decode a RAGE 9 CWGV 2D shattermap payload (immediately after +0x70 header).

    Format:
      - uint16 row_offsets[height] : byte offsets into the row stream starting at payload[height*2:]
      - Per-row stream slice data[offs[r] : offs[r+1]]:
          * 0 spans: single 0xFF byte -> entire row is 0x00 (empty / outside glass)
          * 1 span : [c0, c1, val_0..val_{c1-c0}, 0xFF] -> explicit uint8 values at [c0..c1], 0x00 elsewhere
          * 2 spans: [c0, c1, val_0..val_{c1-c0}, d0, d1, val_0..val_{d1-d0}] -> explicit edge ramps at
                     [c0..c1] and [d0..d1], implicit solid 0xFF (255) fill across [c1+1 .. d0-1], 0x00 outside.
      - Armored / placeholder windows have width=1, height=1, data_size=0 (degenerate).
    """
    if width == 1 and height == 1 and len(payload) == 0:
        return {
            "degenerate": True,
            "width": width,
            "height": height,
            "grid": [[0]],
            "consumed_bytes": 0,
            "data_bytes": 0,
            "span_hist": {},
            "errors": [],
            "nonzero_cells": 0,
            "solid_cells": 0,
        }

    tbl_bytes = height * 2
    if len(payload) < tbl_bytes:
        return {
            "degenerate": False,
            "width": width,
            "height": height,
            "grid": None,
            "consumed_bytes": 0,
            "data_bytes": max(0, len(payload) - tbl_bytes),
            "span_hist": {},
            "errors": [f"payload {len(payload)}B < row offset table {tbl_bytes}B"],
            "nonzero_cells": 0,
            "solid_cells": 0,
        }

    offs = struct.unpack_from(f"<{height}H", payload, 0)
    data = payload[tbl_bytes:]
    grid = [[0] * width for _ in range(height)]
    consumed = 0
    span_hist: Dict[int, int] = {}
    errors: List[str] = []

    for r in range(height):
        s = offs[r]
        e = offs[r + 1] if r + 1 < height else len(data)
        if s > e or e > len(data):
            errors.append(f"row {r}: invalid slice [{s}..{e}] (data_len={len(data)})")
            continue
        row_b = data[s:e]
        p = 0
        spans: List[Tuple[int, int, bytes]] = []
        while p < len(row_b):
            b0 = row_b[p]
            if b0 == 0xFF:
                p += 1
                break
            if p + 1 >= len(row_b):
                errors.append(f"row {r}: truncated span header at +{p}")
                break
            c0 = b0
            c1 = row_b[p + 1]
            p += 2
            n = c1 - c0 + 1
            if c0 > c1 or c1 >= width or p + n > len(row_b):
                errors.append(f"row {r}: invalid span [{c0}..{c1}] width={width} rem={len(row_b) - p}")
                break
            vals = row_b[p : p + n]
            p += n
            spans.append((c0, c1, vals))

        if p != len(row_b):
            errors.append(f"row {r}: leftover {len(row_b) - p}B (consumed {p}/{len(row_b)})")
        consumed += p
        span_hist[len(spans)] = span_hist.get(len(spans), 0) + 1

        for idx, (c0, c1, vals) in enumerate(spans):
            for i, v in enumerate(vals):
                grid[r][c0 + i] = v
            if idx + 1 < len(spans):
                nxt_c0 = spans[idx + 1][0]
                for c in range(c1 + 1, nxt_c0):
                    grid[r][c] = 255

    nonzero = sum(1 for row in grid for v in row if v > 0)
    solid = sum(1 for row in grid for v in row if v == 255)
    return {
        "degenerate": False,
        "width": width,
        "height": height,
        "grid": grid,
        "consumed_bytes": consumed,
        "data_bytes": len(data),
        "span_hist": span_hist,
        "errors": errors,
        "nonzero_cells": nonzero,
        "solid_cells": solid,
    }


def parse_vehicle_windows_full(virt: bytes, frag: dict) -> List[Dict[str, Any]]:
    """Parse all HWGV/CWGV vehicle windows including projection matrix, flags, and decoded shattermap."""
    if not frag.get("vgw_hdr"):
        return []
    vo = frag["vgw_hdr"]["off"]
    out: List[Dict[str, Any]] = []
    for w in frag["vehicle_windows"]:
        wo = vo + w["rel_off"]
        if wo + 0x70 > len(virt) or virt[wo + 0x40 : wo + 0x44] != b"CWGV":
            continue
        proj = struct.unpack_from("<16f", virt, wo)
        cid2, geom_idx, width, height, data_sz = struct.unpack_from("<HHHHI", virt, wo + 0x44)
        z_min, z_max = struct.unpack_from("<ff", virt, wo + 0x58)
        fl0, fl1, scale = struct.unpack_from("<HHf", virt, wo + 0x60)
        payload = virt[wo + 0x70 : wo + 0x70 + data_sz]
        dec = decode_cwgv_payload(width, height, payload)

        # Projection matrix axis scales (cells per meter along U and V)
        u_scale = math.sqrt(proj[0] ** 2 + proj[4] ** 2 + proj[8] ** 2)
        v_scale = math.sqrt(proj[1] ** 2 + proj[5] ** 2 + proj[9] ** 2)
        phys_w_m = (width / u_scale) if u_scale > 1e-3 else 0.0
        phys_h_m = (height / v_scale) if v_scale > 1e-3 else 0.0

        out.append({
            "index": w["index"],
            "comp_id": w["comp_id"],
            "group_index": w["group_index"],
            "bone_name": w["bone_name"],
            "geom_index": geom_idx,
            "width": width,
            "height": height,
            "data_size": data_sz,
            "z_min": z_min,
            "z_max": z_max,
            "flags0": fl0,
            "flags1": fl1,
            "is_rolldown": bool(fl0 & 1),
            "scale": scale,
            "proj_u_cpm": u_scale,
            "proj_v_cpm": v_scale,
            "phys_w_m": phys_w_m,
            "phys_h_m": phys_h_m,
            "decoded": dec,
        })
    return out


def render_ascii_grid(grid: List[List[int]]) -> str:
    n_ramp = len(ASCII_RAMP) - 1
    return "\n".join("".join(ASCII_RAMP[v * n_ramp // 255] for v in row) for row in grid)


def write_pgm(grid: List[List[int]], path: str) -> None:
    h = len(grid)
    w = len(grid[0]) if h else 0
    with open(path, "wb") as f:
        f.write(f"P5\n{w} {h}\n255\n".encode("ascii"))
        for row in grid:
            f.write(bytes(row))


# ---------------------------------------------------------------------------
# 2. Detailed fragTypeGroup Tuning, Damaged Swap Children & +0x38 Sec Bounds
# ---------------------------------------------------------------------------

def parse_frag_tuning_details(virt: bytes, frag: dict) -> Dict[str, Any]:
    """Extract extended fragTypeGroup float16 slots, damaged/swap children, and +0x38 convex bounds."""
    p20, p28 = struct.unpack_from("<QQ", virt, 0x20)
    p38 = struct.unpack_from("<Q", virt, 0x38)[0]
    go = yi.voff(p20) if yi.is_vptr(p20) else -1
    co = yi.voff(p28) if yi.is_vptr(p28) else -1

    bone_by_hash = (
        {yi.joaat(b["name"]): b["name"] for b in frag["skeleton"]["bones"]}
        if frag.get("skeleton")
        else {}
    )

    # Extended fragTypeGroup rows
    ext_groups: List[Dict[str, Any]] = []
    damaged_swap_total = 0
    if go >= 0:
        for g in frag["groups"]:
            o = go + g["index"] * 0x70
            f_ch, end_undam, end_dam, end_all = struct.unpack_from("<4H", virt, o + 0x1A)
            u22, u24, u26 = struct.unpack_from("<3h", virt, o + 0x22)
            f28 = struct.unpack_from("<12e", virt, o + 0x28)  # +0x28 .. +0x3E
            f40 = struct.unpack_from("<16e", virt, o + 0x40)  # +0x40 .. +0x5E
            break_preset, u62, u64 = struct.unpack_from("<3h", virt, o + 0x60)
            death_strength = float(struct.unpack_from("<e", virt, o + 0x66)[0])
            order_idx = struct.unpack_from("<H", virt, o + 0x68)[0]
            f6a = struct.unpack_from("<3e", virt, o + 0x6A)

            n_dam = max(0, end_dam - end_undam)
            damaged_swap_total += n_dam
            ext_groups.append({
                "index": g["index"],
                "parent": g["parent"],
                "bone_index": g["bone_index"],
                "bone_name": g["bone_name"],
                "flags0": g["flags0"],
                "flags1": g["flags1"],
                "first_child": f_ch,
                "end_undamaged_child": end_undam,
                "end_damaged_child": end_dam,
                "end_all_child": end_all,
                "num_damaged_swap": n_dam,
                "strength": float(f28[0]),
                "force_trans_up": float(f28[1]),
                "force_trans_down": float(f28[2]),
                "min_damage_force": float(f28[3]),
                "damage_health": float(f28[4]),
                "weapon_health": float(f28[5]),
                "latch_strength": float(f28[6]),       # +0x34
                "f36_min_soft": float(f28[7]),         # +0x36
                "f38_max_vel": float(f28[8]),          # +0x38
                "f3a_scale": float(f28[9]),            # +0x3A
                "f3e_extra_hp": float(f28[11]),        # +0x3E
                "f50_joint_damp": float(f40[8]),       # +0x50
                "f56_break_mult": float(f40[11]),      # +0x56
                "f5a_wpn_scale": float(f40[13]),       # +0x5A
                "break_preset_idx": break_preset,      # +0x60
                "death_strength": death_strength,      # +0x66
                "order_index": order_idx,              # +0x68
                "f6a_debris_scale": float(f6a[0]),     # +0x6A
            })

    # Unattached / damaged-swap children (composite_bound_index == 0xFFFF at fragTypeChild + 0x4A)
    unattached_children: List[Dict[str, Any]] = []
    if co >= 0:
        for ch in frag["children"]:
            ci = ch["index"]
            o = co + ci * 0x50
            owner_grp, comp_idx = struct.unpack_from("<HH", virt, o + 0x48)
            if comp_idx == 0xFFFF:
                gname = frag["groups"][owner_grp]["bone_name"] if owner_grp < len(frag["groups"]) else f"grp_{owner_grp}"
                unattached_children.append({
                    "child_index": ci,
                    "owner_group": owner_grp,
                    "bone_name": gname,
                    "composite_bound_index": comp_idx,
                    "mass": ch["mass"],
                    "bound_type": ch["bound"]["type_name"] if ch["bound"] else None,
                    "poly_count": ch["bound"]["poly_count"] if ch["bound"] else 0,
                })

    # Secondary convex proxy bounds at gtaFragType + 0x38 (0x40 B stride)
    sec_info: Optional[Dict[str, Any]] = None
    if yi.is_vptr(p38):
        o38 = yi.voff(p38)
        if o38 + 0x18 <= len(virt):
            arr_p, u08, cnt = struct.unpack_from("<QQI", virt, o38)
            items: List[Dict[str, Any]] = []
            valid_ptrs = 0
            hash_matches = 0
            btypes: Counter = Counter()
            bones_hist: Counter = Counter()
            flags_hist: Counter = Counter()
            if yi.is_vptr(arr_p):
                ao = yi.voff(arr_p)
                for i in range(cnt):
                    eo = ao + i * 0x40
                    if eo + 0x40 > len(virt):
                        break
                    q = struct.unpack_from("<4f", virt, eo)
                    pos = struct.unpack_from("<3f", virt, eo + 0x10)
                    bptr, layer_meta = struct.unpack_from("<QQ", virt, eo + 0x20)
                    tflags, iflags, bhash, _ = struct.unpack_from("<4I", virt, eo + 0x30)
                    bname = bone_by_hash.get(bhash, f"0x{bhash:08X}")
                    if bhash in bone_by_hash:
                        hash_matches += 1
                    btype_name = "Invalid"
                    brad = 0.0
                    if yi.is_vptr(bptr):
                        valid_ptrs += 1
                        bi = yi.parse_ph_bound_generic(virt, yi.voff(bptr), decode_geom=False)
                        if bi:
                            btype_name = bi["type_name"]
                            brad = bi["radius"]
                    btypes[btype_name] += 1
                    bones_hist[bname] += 1
                    flags_hist[(tflags, iflags)] += 1
                    items.append({
                        "index": i,
                        "bone_name": bname,
                        "bone_hash": bhash,
                        "bound_type": btype_name,
                        "radius": brad,
                        "pos": pos,
                        "rot": q,
                        "type_flags": tflags,
                        "include_flags": iflags,
                        "layer_meta": layer_meta,
                    })
            sec_info = {
                "off": o38,
                "array_off": yi.voff(arr_p) if yi.is_vptr(arr_p) else 0,
                "count": cnt,
                "valid_ptrs": valid_ptrs,
                "bone_hash_matches": hash_matches,
                "bound_types": dict(btypes),
                "top_bones": bones_hist.most_common(12),
                "flags_hist": {f"0x{k[0]:08X}/0x{k[1]:08X}": v for k, v in flags_hist.items()},
                "items": items,
            }

    comp_n = (
        frag["archetype"]["bound_composite"]["num_children"]
        if frag.get("archetype") and frag["archetype"].get("bound_composite")
        else 0
    )
    return {
        "ext_groups": ext_groups,
        "num_children": frag["num_children"],
        "composite_num_children": comp_n,
        "damaged_swap_sum": damaged_swap_total,
        "unattached_children": unattached_children,
        "sec_bounds": sec_info,
    }


# ---------------------------------------------------------------------------
# 3. Vehicle Handling PSO & Performance/Ratings XML Cross-Linker
# ---------------------------------------------------------------------------

def stem_vehicle_model(yft_name: str) -> str:
    s = yft_name.lower()
    for suf in ("_frag_mid", "_frag_hi", "_frag_lo", "_mid", "_hi", "_lo", "_frag"):
        if s.endswith(suf):
            s = s[: -len(suf)]
    return s


# Values pulled from each handling component, by schema member name hash (joaat_lit of the
# name; offsets come from the PSO schema, never hard-coded). Names follow the layouts in
# tools/handling_layouts/ (T051-T055): e.g. TopSpeed.fMaxSpeed is +0x1C (0x2F5D6699), not +0x08.
# Each entry: (output key, schema member name).
HANDLING_FIELDS: Dict[int, List[Tuple[str, str]]] = {
    0xB4E0F8B0: [  # BasePhysics
        ("fMass", "fMass"),
        ("fInitialDragCoeff", "fInitialDragCoeff"),
        ("CentreOfMassOffset", "CentreOfMassOffset"),
        ("InertiaMultiplier", "InertiaMultiplier"),
        ("base_flags", "Flags"),
    ],
    0xEDF48412: [  # DrivetrainTraction
        ("fSteeringLock", "fSteeringLock"),
        ("fDriveBiasFront", "fDriveBiasFront"),
        ("fBrakeForce", "fBrakeForce"),
        ("fHandBrakeForce", "fHandBrakeForce"),
        ("fLowSpeedTractionLossMult", "fLowSpeedTractionLossMult"),
    ],
    0x88D3A1A3: [("fOilVolume", "fOilVolume")],  # EngineFluids
    0x0DA11ED9: [("fMaxSpeed", "fMaxSpeed")],  # TopSpeed
    0x7475B8EA: [  # Damage
        ("fCollisionDamageMult", "fCollisionDamageMult"),
        ("fWeaponDamageMult", "fWeaponDamageMult"),
        ("fDeformationDamageMult", "fDeformationDamageMult"),
        ("fEngineDamageMult", "fEngineDamageMult"),
    ],
}


def handling_component_label(struct_hash: int, layouts: Dict[int, Dict[str, Any]]) -> str:
    """Layout label (tools/handling_layouts) first, then the legacy HANDLING_COMP_NAMES, else hex."""
    if struct_hash in layouts:
        return layouts[struct_hash]["component"]
    return HANDLING_COMP_NAMES.get(struct_hash, f"0x{struct_hash:08X}")


def read_component_fields(cat: "hi.Catalog", comp: "hi.Component") -> Dict[str, Any]:
    """HANDLING_FIELDS values of one component, located by member name hash in its schema struct."""
    sd = cat.pso.structs.get(comp.struct_hash)
    wanted = HANDLING_FIELDS.get(comp.struct_hash)
    if sd is None or not wanted:
        return {}
    by_hash = {m.name_hash: m for m in sd.members}
    buf = cat.component_buf(comp)
    out: Dict[str, Any] = {}
    for key, name in wanted:
        m = by_hash.get(hr.joaat_lit(name))
        if m is None:  # member absent from this PSO's schema: leave the key out
            continue
        pos = comp.offset + m.offset
        wb = pd._BITSET_WORD_BITS.get(m.type_id)
        if wb is not None:  # bitset: raw first word (decode_member returns set-bit indices)
            out[key] = struct.unpack_from({8: "<B", 16: "<H", 32: "<I", 64: "<Q"}[wb], buf, pos)[0]
            continue
        val = cat.decoder.decode_member(sd, m, buf, pos, 1)
        if m.type_id in hi._VEC_TYPES and isinstance(val, list):
            val = val[:3]  # VEC3V: drop the padding lane
        out[key] = val
    return out


def load_handling_catalog(data_rpf: str, offset: int = hi.HANDLING_OFFSET) -> Dict[int, Dict[str, Any]]:
    """Parse the modular HandlingData catalog (data.rpf @ 0x1C35B000) via handling_inspect.

    Keyed by record key (joaat_lower(model)); the one duplicated key keeps its last record.
    Only each record's own components are read (no parent inheritance), as before T059.
    """
    pso = hi.load_pso(data_rpf, offset)
    cat = hi.Catalog(pso)
    layouts = hi.load_layouts()
    out: Dict[int, Dict[str, Any]] = {}
    for r in cat.records:
        rec: Dict[str, Any] = {
            "name_hash": r.key,
            "parent_hash": r.parent,
            "num_components": len(r.components),
            "components": [],
        }
        for comp in r.components:
            rec["components"].append(handling_component_label(comp.struct_hash, layouts))
            rec.update(read_component_fields(cat, comp))
        out[r.key] = rec
    return out


def _reassemble_common_xml(common_rpf: str, offset: int, max_chunks: int = 32) -> str:
    with open(common_rpf, "rb") as f:
        f.seek(offset)
        buf = f.read(max_chunks * 131072)
    out = bytearray()
    cur = 0
    for _ in range(max_chunks):
        if cur + 2 > len(buf) or buf[cur : cur + 2] != b"\x78\xda":
            break
        d = zlib.decompressobj()
        win = buf[cur : min(len(buf), cur + 262144)]
        part = d.decompress(win)
        if not d.eof:
            break
        out.extend(part)
        comp = len(win) - len(d.unused_data)
        cur = (cur + comp + 15) & ~15
        if len(part) < 65536:
            break
    return out.decode("utf-8", errors="ignore")


def load_common_vehicle_perf(common_rpf: str) -> Dict[str, Dict[str, float]]:
    """Parse CVehiclePerformanceMaps (@ 0x00612000) and CVehicleBaseRatingsAndEstimatesMap (@ 0x00616000)."""
    perf_map: Dict[str, Dict[str, float]] = {}
    if not os.path.isfile(common_rpf):
        return perf_map

    txt_perf = _reassemble_common_xml(common_rpf, 0x00612000, max_chunks=24)
    for m in re.finditer(r'<Item\s+key="([^"]+)">(.*?)</Item>', txt_perf, re.S):
        key = m.group(1).lower()
        body = m.group(2)
        vals: Dict[str, float] = {}
        for tag in ("topSpeed", "accelZeroTwenty", "accelZeroSixty", "brakingSixtyZero", "turnRadius", "maxGforceLateral"):
            tm = re.search(rf'<{tag}\s+value="([^"]+)"', body)
            if tm:
                vals[tag] = float(tm.group(1))
        if vals:
            perf_map[key] = vals

    txt_rat = _reassemble_common_xml(common_rpf, 0x00616000, max_chunks=32)
    for m in re.finditer(r'<Item\s+key="([^"]+)">(.*?)</Item>', txt_rat, re.S):
        key = m.group(1).lower()
        body = m.group(2)
        entry = perf_map.setdefault(key, {})
        for tag in ("fOverallRating", "fSpeedRating", "fHandlingRating", "fAccelerationRating", "fBrakesRating"):
            tm = re.search(rf'<{tag}\s+value="([^"]+)"', body)
            if tm:
                entry[tag] = float(tm.group(1))
    return perf_map


def summarize_yft_vehicle_parts(frag: dict) -> Dict[str, Any]:
    bones = [b["name"] for b in frag["skeleton"]["bones"]] if frag.get("skeleton") else []
    grp_bones = [g["bone_name"] for g in frag["groups"]]
    wheels = [b for b in grp_bones if b.startswith("wheel_")]
    brakes = [b for b in grp_bones if b.startswith("brakedisc_")]
    doors = [b for b in grp_bones if b.startswith("door_") and "droop" not in b]
    seats = [
        b for b in bones
        if re.match(r"^seat_(dside|pside)_[frm]\d*$", b)
    ]
    if not seats:
        seats = [b for b in bones if b.startswith("seat_") and not any(k in b for k in ("back", "base", "belt", "cushion"))]
    return {
        "wheels": wheels,
        "brakes": brakes,
        "doors": doors,
        "seats": seats,
    }


# ---------------------------------------------------------------------------
# CLI Subcommands
# ---------------------------------------------------------------------------

def cmd_shattermap(args: argparse.Namespace) -> int:
    off = int(args.offset, 0)
    with open(args.rpf, "rb") as f:
        virt, _, _ = yi.read_rsc_full(f, off, read_phys=False)
    if not virt:
        sys.exit(f"Error: no valid RSC resource at 0x{off:X}")
    frag = yi.parse_gta_frag_type(virt, decode_mesh=False, decode_bounds=False, verify_skel=False)
    if not frag or not frag.get("vgw_hdr"):
        sys.exit(f"Error: resource at 0x{off:X} has no HWGV vehicle glass window data")

    wins = parse_vehicle_windows_full(virt, frag)
    vh = frag["vgw_hdr"]
    print(f"=== CWGV Shattermaps: {frag['name']} @ 0x{off:010X} (HWGV @ 0x{vh['off']:X}, {len(wins)} windows, 0x{vh['total_size']:X}B) ===")

    exact_ok = 0
    degen_cnt = 0
    for w in wins:
        d = w["decoded"]
        if d["degenerate"]:
            degen_cnt += 1
            status = "DEGEN(1x1/armored)"
        elif not d["errors"] and d["consumed_bytes"] == d["data_bytes"]:
            exact_ok += 1
            status = f"OK({d['consumed_bytes']}/{d['data_bytes']}B)"
        else:
            status = f"ERR({len(d['errors'])})"
        role = "rolldown" if w["is_rolldown"] else "fixed"
        print(
            f"  win[{w['index']:2d}] {w['bone_name']:<18s} {w['width']:2d}x{w['height']:<2d} "
            f"({w['phys_w_m']:.2f}x{w['phys_h_m']:.2f}m) dsz={w['data_size']:4d}B  "
            f"{role:<8s} fl=({w['flags0']},{w['flags1']})  spans={d['span_hist']}  {status}"
        )

    print(f"\nVerification: {exact_ok}/{len(wins) - degen_cnt} active windows decoded byte-perfect (0 errors), {degen_cnt} degenerate 1x1 armored/empty.")

    if args.pgm_out:
        os.makedirs(args.pgm_out, exist_ok=True)
        stem = yi.safe_filename(frag["name"])
        exported = 0
        for w in wins:
            d = w["decoded"]
            if d["grid"] and not d["degenerate"]:
                p = os.path.join(args.pgm_out, f"{stem}_win{w['index']:02d}_{yi.safe_filename(w['bone_name'])}.pgm")
                write_pgm(d["grid"], p)
                exported += 1
        print(f"Exported {exported} PGM shattermaps to {args.pgm_out}")

    # Render ASCII art
    selected = []
    if args.all_ascii:
        selected = [w for w in wins if not w["decoded"]["degenerate"]]
    elif args.window is not None:
        q = args.window.lower()
        for w in wins:
            if str(w["index"]) == q or q in w["bone_name"].lower():
                selected.append(w)
    elif not args.no_ascii:
        # Default: show windscreen (or first non-degenerate window)
        ws = [w for w in wins if "windscreen" in w["bone_name"].lower() and not w["decoded"]["degenerate"]]
        selected = ws[:1] if ws else [w for w in wins if not w["decoded"]["degenerate"]][:1]

    for w in selected:
        d = w["decoded"]
        if d["grid"]:
            print(f"\n--- ASCII Silhouette: {frag['name']} win[{w['index']}] {w['bone_name']} ({w['width']}x{w['height']}) ---")
            print(render_ascii_grid(d["grid"]))

    return 0


def cmd_tuning(args: argparse.Namespace) -> int:
    off = int(args.offset, 0)
    with open(args.rpf, "rb") as f:
        virt, _, _ = yi.read_rsc_full(f, off, read_phys=False)
    if not virt:
        sys.exit(f"Error: no valid RSC resource at 0x{off:X}")
    frag = yi.parse_gta_frag_type(virt, decode_mesh=False, decode_bounds=False, verify_skel=False)
    if not frag:
        sys.exit(f"Error: resource at 0x{off:X} is not a gtaFragType (.yft)")

    det = parse_frag_tuning_details(virt, frag)
    print(f"=== Fragment Tuning & Bounds Analysis: {frag['name']} [{frag['kind']}] @ 0x{off:010X} ===")
    print(
        f"  Groups={len(det['ext_groups'])}  Children={det['num_children']}  "
        f"CompositeChildren={det['composite_num_children']}  "
        f"DamagedSwapSum={det['damaged_swap_sum']}  Unattached(0xFFFF)={len(det['unattached_children'])}"
    )

    lim = len(det["ext_groups"]) if args.all_groups else args.groups_limit
    print(f"\n  fragTypeGroup Float16 Tuning Table (showing {min(lim, len(det['ext_groups']))}/{len(det['ext_groups'])}):")
    print(
        f"    {'Grp':>3s} {'Bone':<20s} {'Undam':<9s} {'Dam':<7s} {'Str':>6s} {'Up/Dn':<9s} "
        f"{'HP(D/W)':<11s} {'Latch':>6s} {'+38':>5s} {'+3E':>5s} {'+56':>4s} {'+5A':>4s} {'Pre':>3s} {'DthStr':>6s} {'+6A':>4s}"
    )
    for g in det["ext_groups"][:lim]:
        undam_s = f"[{g['first_child']}..{g['end_undamaged_child']})"
        dam_s = f"[{g['end_undamaged_child']}..{g['end_damaged_child']})" if g["num_damaged_swap"] else "-"
        hp_s = f"{g['damage_health']:.0f}/{g['weapon_health']:.0f}"
        ud_s = f"{g['force_trans_up']:.2f}/{g['force_trans_down']:.2f}"
        print(
            f"    {g['index']:3d} {g['bone_name']:<20s} {undam_s:<9s} {dam_s:<7s} {g['strength']:6.1f} {ud_s:<9s} "
            f"{hp_s:<11s} {g['latch_strength']:6.0f} {g['f38_max_vel']:5.2f} {g['f3e_extra_hp']:5.0f} "
            f"{g['f56_break_mult']:4.1f} {g['f5a_wpn_scale']:4.2f} {g['break_preset_idx']:3d} "
            f"{g['death_strength']:6.0f} {g['f6a_debris_scale']:4.2f}"
        )

    if det["unattached_children"]:
        print(f"\n  Damaged / Swappable fragTypeChild Entries (composite_bound_index == 0xFFFF, count={len(det['unattached_children'])}):")
        for u in det["unattached_children"]:
            print(
                f"    child[{u['child_index']:3d}] grp[{u['owner_group']:2d}]={u['bone_name']:<22s} "
                f"comp_idx=0x{u['composite_bound_index']:04X}  mass={u['mass']:7.2f}kg  "
                f"bound={u['bound_type']}({u['poly_count']}p)"
            )

    sb = det["sec_bounds"]
    if sb:
        print(
            f"\n  Secondary Convex Proxy Bounds (gtaFragType + 0x38 @ 0x{sb['off']:X}, stride=0x40B):"
        )
        print(
            f"    Count={sb['count']}  valid_ptrs={sb['valid_ptrs']}/{sb['count']}  "
            f"bone_hash_matches={sb['bone_hash_matches']}/{sb['count']}"
        )
        print(f"    Bound types : {sb['bound_types']}")
        print(f"    Layer flags : {sb['flags_hist']}")
        top_b = ", ".join(f"{k}({v})" for k, v in sb["top_bones"][:10])
        print(f"    Top bones   : {top_b}")
        if args.sec_limit > 0:
            for it in sb["items"][: args.sec_limit]:
                p = it["pos"]
                print(
                    f"      [{it['index']:3d}] bone={it['bone_name']:<18s} {it['bound_type']:<14s} "
                    f"r={it['radius']:.3f}m pos=({p[0]:+.3f},{p[1]:+.3f},{p[2]:+.3f}) fl=0x{it['type_flags']:08X}"
                )
    else:
        print("\n  Secondary Convex Proxy Bounds (+0x38): None")

    return 0


def cmd_vehicle_link(args: argparse.Namespace) -> int:
    data_rpf = args.data_rpf or os.path.join(args.game_dir, "data.rpf")
    common_rpf = args.common_rpf or os.path.join(args.game_dir, "common.rpf")
    handling_db = load_handling_catalog(data_rpf)
    perf_db = load_common_vehicle_perf(common_rpf)

    offsets = [int(o, 0) for o in args.offsets]
    results = []
    with open(args.rpf, "rb") as f:
        for off in offsets:
            virt, _, _ = yi.read_rsc_full(f, off, read_phys=False)
            if not virt:
                print(f"Warning: no valid RSC resource at 0x{off:X}", file=sys.stderr)
                continue
            frag = yi.parse_gta_frag_type(virt, decode_mesh=False, decode_bounds=False, verify_skel=False)
            if not frag:
                print(f"Warning: 0x{off:X} is not a gtaFragType", file=sys.stderr)
                continue
            det = parse_frag_tuning_details(virt, frag)
            parts = summarize_yft_vehicle_parts(frag)
            model = stem_vehicle_model(frag["name"])
            h32 = hr.joaat_lower(model)
            h_rec = handling_db.get(h32)
            p_rec = perf_db.get(model)
            yft_mass = frag["archetype"]["mass"] if frag.get("archetype") else 0.0

            row = {
                "offset": f"0x{off:010X}",
                "yft_name": frag["name"],
                "model_name": model,
                "model_hash32": f"0x{h32:08X}",
                "yft": {
                    "archetype_mass_kg": round(yft_mass, 2),
                    "orig_cg": [round(x, 4) for x in frag["cg_orig"]],
                    "groups": frag["num_groups"],
                    "children": frag["num_children"],
                    "damaged_swap_children": len(det["unattached_children"]),
                    "sec_convex_bounds": det["sec_bounds"]["count"] if det["sec_bounds"] else 0,
                    "wheels": len(parts["wheels"]),
                    "doors": len(parts["doors"]),
                    "seats": len(parts["seats"]),
                    "windows": len(frag["vehicle_windows"]),
                },
                "handling_pso": h_rec,
                "common_perf": p_rec,
            }
            results.append(row)

    if args.json:
        print(json.dumps(results, indent=2))
        return 0

    print(f"=== Vehicle .yft <-> Handling PSO (data.rpf @ 0x1C35B000, {len(handling_db)} recs) & common.rpf Perf ({len(perf_db)} recs) ===")
    for r in results:
        y = r["yft"]
        h = r["handling_pso"]
        p = r["common_perf"]
        print(f"\n[{r['yft_name']}] @ {r['offset']} -> model='{r['model_name']}' ({r['model_hash32']})")
        print(
            f"  YFT Fragment : arch_mass={y['archetype_mass_kg']:.1f}kg  origCG={tuple(y['orig_cg'])}  "
            f"wheels={y['wheels']}  doors={y['doors']}  seats={y['seats']}  windows={y['windows']}  "
            f"swap_ch={y['damaged_swap_children']}  sec_bounds={y['sec_convex_bounds']}"
        )
        if h:
            com = tuple(round(x, 3) for x in h.get("CentreOfMassOffset", [0, 0, 0]))
            ine = tuple(round(x, 3) for x in h.get("InertiaMultiplier", [0, 0, 0]))
            # fMaxSpeed unit unverified (T054: struct 0x0DA11ED9 resolves as WheelsDownforceHandlingData)
            vmax = f"{h['fMaxSpeed']:.2f}" if "fMaxSpeed" in h else "n/a"
            steer_deg = math.degrees(h.get("fSteeringLock", 0.0))
            print(
                f"  Handling PSO : fMass={h.get('fMass', 0):.1f}kg  drag={h.get('fInitialDragCoeff', 0):.5f}  "
                f"COM={com}  inertiaMult={ine}  maxSpeed={vmax}"
            )
            print(
                f"                 driveBiasF={h.get('fDriveBiasFront', -1):.2f}  steerLock={steer_deg:.1f}deg  "
                f"brake={h.get('fBrakeForce', 0):.2f}  handbrake={h.get('fHandBrakeForce', 0):.2f}  "
                f"comps({h['num_components']})={', '.join(h['components'])}"
            )
        else:
            print("  Handling PSO : (no match)")
        if p:
            ts = p.get("topSpeed", 0.0)
            mph = ts * 2.23694
            print(
                f"  Common Perf  : topSpeed={ts:.2f}m/s ({mph:.1f}mph)  0-60={p.get('accelZeroSixty', 0):.2f}s  "
                f"brake60-0={p.get('brakingSixtyZero', 0):.1f}m  turnR={p.get('turnRadius', 0):.2f}m  "
                f"latG={p.get('maxGforceLateral', 0):.2f}G  overallRating={p.get('fOverallRating', 0):.1f}"
            )
    return 0


def default_pgm_dir(args: argparse.Namespace) -> str:
    """D:\\GTA6-work\\vehicle_frag_analyzer\\<archive>_<OFFSET>_pgm (bare --pgm-out)."""
    stem = os.path.splitext(os.path.basename(args.rpf))[0]
    return gta6_paths.default_out_dir(TOOL, f"{stem}_{int(args.offset, 0):X}_pgm")


def resolve_paths(args: argparse.Namespace) -> None:
    """Fill path defaults after parsing: archives under --game-dir, bare --pgm-out, read-only guard."""
    gd = args.game_dir
    args.rpf = gta6_paths.resolve_archive(args.rpf, gd, DEFAULT_REL)
    if args.cmd == "vehicle-link":
        args.data_rpf = gta6_paths.resolve_archive(args.data_rpf, gd, "data.rpf")
        args.common_rpf = gta6_paths.resolve_archive(args.common_rpf, gd, "common.rpf")
    elif args.cmd == "shattermap" and args.pgm_out is not None:
        if args.pgm_out == "":  # bare --pgm-out
            args.pgm_out = default_pgm_dir(args)
        gta6_paths.check_out_path(args.pgm_out, gd)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RAGE 9 (GTA VI) Vehicle Fragment Shattermap, Tuning & Metadata Cross-Linker"
    )
    gta6_paths.add_game_dir_arg(parser)
    sub = parser.add_subparsers(dest="cmd", required=True)
    rpf_help = gta6_paths.archive_help(DEFAULT_REL, "RPF9 archive")

    # shattermap
    ps = sub.add_parser("shattermap", help="Decode & render CWGV 2D shattermaps inside HWGV vehicle windows")
    ps.add_argument("rpf", nargs="?", help=rpf_help)
    ps.add_argument("--offset", required=True, help="Hex/decimal byte offset of .yft RSC resource")
    ps.add_argument("--window", default=None, help="Window index or bone substring to render in ASCII")
    ps.add_argument("--all-ascii", action="store_true", help="Render ASCII silhouettes for all active windows")
    ps.add_argument("--no-ascii", action="store_true", help="Suppress ASCII silhouette output")
    ps.add_argument("--pgm-out", nargs="?", const="", default=None, metavar="DIR",
                    help="Optional directory to export .pgm shattermaps (bare flag: "
                         + gta6_paths.default_out_dir(TOOL, "<archive>_<OFFSET>_pgm") + ")")
    gta6_paths.add_game_dir_arg(ps, suppress=True)
    ps.set_defaults(func=cmd_shattermap)

    # tuning
    pt = sub.add_parser("tuning", help="Dump fragTypeGroup tuning table, damaged-swap children, and +0x38 bounds")
    pt.add_argument("rpf", nargs="?", help=rpf_help)
    pt.add_argument("--offset", required=True, help="Hex/decimal byte offset of .yft RSC resource")
    pt.add_argument("--groups-limit", type=int, default=20, help="Max fragTypeGroup rows to print")
    pt.add_argument("--all-groups", action="store_true", help="Print all fragTypeGroup rows")
    pt.add_argument("--sec-limit", type=int, default=8, help="Max +0x38 secondary bound rows to print")
    gta6_paths.add_game_dir_arg(pt, suppress=True)
    pt.set_defaults(func=cmd_tuning)

    # vehicle-link
    pl = sub.add_parser("vehicle-link", help="Cross-link vehicle .yft(s) with Handling PSO & common.rpf perf XMLs")
    pl.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_REL, "RPF9 archive containing vehicle .yft(s)"))
    pl.add_argument("--offsets", nargs="+", required=True, help="One or more hex/decimal .yft offsets")
    gta6_paths.add_game_dir_arg(pl, suppress=True)
    pl.add_argument("--data-rpf", default=None, help="Explicit path to data.rpf (default: <game-dir>\\data.rpf)")
    pl.add_argument("--common-rpf", default=None, help="Explicit path to common.rpf (default: <game-dir>\\common.rpf)")
    pl.add_argument("--json", action="store_true", help="Output structured JSON (stdout)")
    pl.set_defaults(func=cmd_vehicle_link)

    args = parser.parse_args()
    resolve_paths(args)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
