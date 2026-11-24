#!/usr/bin/env python3
"""
rig_anim_export.py - RAGE 9 Unified Rigged-Animation (.glb) Assembler, crTags/crProperties Decoder & Track Matcher

Standalone Python 3 CLI (stdlib only; imports sibling tools gltf_export.py & anim_export.py)
for GTA VI (Xbox Series X|S / RAGE 9) skeletal rigging, animation assembly, and clip metadata inspection:

Subcommands:
  combine        : Combine a skinned .ydr/.ydd/.yft mesh + embedded or external master crSkeletonData +
                   one or more decoded anim.rpf body clips and/or audio.rpf 0x5C 60fps facial clips into
                   a single playable, validated glTF 2.0 (.glb) file with LBS pose-math verification.
  inspect-tags   : Decode and dump crClip crProperties & crTags event timelines (both 12B Array A and
                   32B Array B crPropertyAttribute variants) from anim.rpf (.ycd) or audio.rpf (0x5C).
  resolve-tracks : Scan anim.rpf / audio.rpf and report resolved vs unnamed crAnimation track type and
                   bone/facial control JOAAT hashes.
  find-matches   : Scan anim.rpf to find and rank crAnimation clips matching a given crSkeletonData.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
from collections import Counter
from typing import Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import anim_export as ae  # noqa: E402
import gltf_export as ge  # noqa: E402
import gta6_paths  # noqa: E402

TOOL = "rig_anim_export"


# ---------------------------------------------------------------------------
# Resolved RAGE 9 JOAAT Dictionaries (Track Types, Clip Tags/Props/Attrs)
# ---------------------------------------------------------------------------

def joaat(s: str) -> int:
    return ae.joaat(s)


KNOWN_TRACK_TYPES: Dict[int, str] = {
    joaat(n): n
    for n in (
        # Core skeletal & camera tracks (Wave 2/3)
        "BoneRotation",
        "BoneTranslation",
        "BoneScale",
        "GenericControl",
        "GenericTranslation",
        "GenericRotation",
        "CameraTranslation",
        "CameraRotation",
        "CameraFOV",
        "FirstPersonCameraWeight",
        "FacialTranslation",
        "FacialRotation",
        "FacialControl",
        "MoverTranslation",
        "MoverRotation",
        # Newly resolved Wave 4 motion-matching / foot-anchor tracks
        "AnchorLocation",
        "AnchorDistance",
    )
}

KNOWN_CLIP_KEYS: Dict[int, str] = {
    joaat(n): n
    for n in (
        # Properties
        "GUID",
        # Tags
        "Foot",
        "Audio",
        "Blink",
        "MoveEvent",
        "Interruptible",
        "LookIk",
        # Attributes
        "Right",
        "Left",
        "ID",
        "Rotation",
        "Translation",
        "Position",
        "Weight",
        "Phase",
        "Duration",
        "Flags",
        "Name",
        "Type",
        "Value",
        "Scale",
        "Offset",
        "Heel",
        "Toe",
    )
}

ATTR_TYPE_NAMES: Dict[int, str] = {
    1: "Float",
    2: "Int",
    3: "Bool",
    4: "String",
    5: "BitSet",
    6: "Vec3",
    7: "Vec4",
    8: "Quat",
    9: "Mat34",
    10: "Situation",
    11: "Data",
    12: "HashString",
    13: "NestedProperty",
    14: "GUID",
    23: "FloatArray",
    24: "IntArray",
    33: "HashStringArray",
}


def resolve_key(h: int) -> str:
    nm = KNOWN_CLIP_KEYS.get(h)
    return f"{nm}(0x{h:08X})" if nm else f"0x{h:08X}"


def resolve_track_type(h: int) -> str:
    return KNOWN_TRACK_TYPES.get(h, f"0x{h:08X}")


# ---------------------------------------------------------------------------
# Full crTags / crProperties / crPropertyAttribute Dual-Array Parser
# ---------------------------------------------------------------------------

def _parse_attr_array_a(virt: bytes, base: int, count: int) -> List[dict]:
    """Parse Array A (+0x10): 12-byte fixed-stride scalar attributes (Float, Int, Bool, HashString)."""
    out = []
    n = min(count, 512)
    if base < 0 or base + n * 12 > len(virt):
        return out
    for i in range(n):
        off = base + i * 12
        name_hash, atype, unk = struct.unpack_from("<IHh", virt, off)
        tname = ATTR_TYPE_NAMES.get(atype, f"T{atype}")
        if atype == 1:
            val = round(struct.unpack_from("<f", virt, off + 8)[0], 6)
        elif atype == 2:
            val = struct.unpack_from("<i", virt, off + 8)[0]
        elif atype == 3:
            val = bool(struct.unpack_from("<I", virt, off + 8)[0])
        elif atype == 12:
            hval = struct.unpack_from("<I", virt, off + 8)[0]
            val = resolve_key(hval)
        else:
            val = f"0x{struct.unpack_from('<I', virt, off + 8)[0]:08X}"
        out.append({
            "array": "A",
            "name_hash": f"0x{name_hash:08X}",
            "name": KNOWN_CLIP_KEYS.get(name_hash, ""),
            "type_id": atype,
            "type": tname,
            "value": val,
        })
    return out


def _parse_attr_array_b(virt: bytes, base: int, count: int, depth: int = 0) -> List[dict]:
    """Parse Array B (+0x20): 32-byte fixed-stride (16B-aligned) complex/self-relative attributes."""
    out = []
    n = min(count, 512)
    if base < 0 or base + n * 32 > len(virt):
        return out
    for i in range(n):
        rec = base + i * 32
        name_hash, atype, unk = struct.unpack_from("<IHh", virt, rec)
        tname = ATTR_TYPE_NAMES.get(atype, f"T{atype}")
        val = None
        if atype == 4:  # String (self-relative offset at +0x18)
            rel = struct.unpack_from("<q", virt, rec + 0x18)[0]
            tgt = rec + 0x18 + rel
            val = ae.read_cstr(virt, tgt, maxlen=256) if 0 <= tgt < len(virt) else ""
        elif atype == 5:  # BitSet (self-relative offset at +0x18 -> u16 words/bits, u16 cap, u32[])
            rel = struct.unpack_from("<q", virt, rec + 0x18)[0]
            tgt = rec + 0x18 + rel
            if 0 <= tgt + 4 <= len(virt):
                w0, w1 = struct.unpack_from("<HH", virt, tgt)
                nwords = min(w0, 16)
                if tgt + 4 + nwords * 4 <= len(virt):
                    words = list(struct.unpack_from(f"<{nwords}I", virt, tgt + 4))
                    val = {"count": w0, "cap": w1, "words": [f"0x{w:08X}" for w in words]}
        elif atype == 6:  # Vec3 (inline 16B at +0x10)
            x, y, z = struct.unpack_from("<3f", virt, rec + 0x10)
            val = [round(x, 6), round(y, 6), round(z, 6)]
        elif atype in (7, 8):  # Vec4 / Quat (inline 16B at +0x10)
            x, y, z, w = struct.unpack_from("<4f", virt, rec + 0x10)
            val = [round(x, 6), round(y, 6), round(z, 6), round(w, 6)]
        elif atype == 11:  # Data blob (self-relative offset at +0x18 -> RAGE serialized blob)
            rel = struct.unpack_from("<q", virt, rec + 0x18)[0]
            tgt = rec + 0x18 + rel
            if 0 <= tgt + 0x28 <= len(virt):
                d_len, d_cap, d_rel = struct.unpack_from("<IIq", virt, tgt + 0x18)
                d_off = tgt + 0x20 + d_rel
                preview = virt[d_off : min(len(virt), d_off + min(d_len, 24))].hex() if 0 <= d_off < len(virt) else ""
                val = {"byte_length": d_len, "preview_hex": preview}
        elif atype == 13:  # NestedProperty (embedded crProperty at rec + 0x18 + rel)
            rel = struct.unpack_from("<q", virt, rec + 0x18)[0]
            tgt = rec + 0x18 + rel
            if depth < 2 and 0 <= tgt + 0x30 <= len(virt):
                na_cnt, na_cap, na_rel = struct.unpack_from("<IIq", virt, tgt + 0x10)
                nb_cnt, nb_cap, nb_rel = struct.unpack_from("<IIq", virt, tgt + 0x20)
                sub_attrs = []
                if 0 < na_cnt < 512:
                    sub_attrs.extend(_parse_attr_array_a(virt, tgt + 0x18 + na_rel, na_cnt))
                if 0 < nb_cnt < 512:
                    sub_attrs.extend(_parse_attr_array_b(virt, tgt + 0x28 + nb_rel, nb_cnt, depth=depth + 1))
                val = {"attr_count": len(sub_attrs), "shared_a": bool(na_cap & 0x80000000), "attrs": sub_attrs[:8]}
            else:
                val = {"nested_offset": f"0x{tgt:X}"}
        elif atype == 14:  # 16-byte GUID / Hash128 (inline at +0x10)
            raw16 = virt[rec + 0x10 : rec + 0x20]
            val = raw16.hex()
        elif atype == 23:  # FloatArray ({u32 cnt, u32 cap, i64 rel} at +0x10)
            cnt, cap, rel = struct.unpack_from("<IIq", virt, rec + 0x10)
            tgt = rec + 0x18 + rel
            n_el = min(cnt, 64)
            if 0 <= tgt and tgt + n_el * 4 <= len(virt):
                val = [round(x, 6) for x in struct.unpack_from(f"<{n_el}f", virt, tgt)]
        elif atype == 24:  # IntArray ({u32 cnt, u32 cap, i64 rel} at +0x10)
            cnt, cap, rel = struct.unpack_from("<IIq", virt, rec + 0x10)
            tgt = rec + 0x18 + rel
            n_el = min(cnt, 64)
            if 0 <= tgt and tgt + n_el * 4 <= len(virt):
                val = list(struct.unpack_from(f"<{n_el}I", virt, tgt))
        elif atype == 33:  # HashStringArray ({u32 cnt, u32 cap, i64 rel} at +0x10)
            cnt, cap, rel = struct.unpack_from("<IIq", virt, rec + 0x10)
            tgt = rec + 0x18 + rel
            n_el = min(cnt, 64)
            if 0 <= tgt and tgt + n_el * 4 <= len(virt):
                val = [resolve_key(h) for h in struct.unpack_from(f"<{n_el}I", virt, tgt)]
        else:
            val = virt[rec + 0x10 : rec + 0x20].hex()

        out.append({
            "array": "B",
            "name_hash": f"0x{name_hash:08X}",
            "name": KNOWN_CLIP_KEYS.get(name_hash, ""),
            "type_id": atype,
            "type": tname,
            "value": val,
        })
    return out


def parse_clip_container_v2(virt: bytes, ptr: int, is_tags: bool) -> List[dict]:
    """Parse crProperties (stride 0x48) or crTags (stride 0x50) with full dual-array (A+B) support."""
    if not ae.is_vptr(ptr):
        return []
    base = ae.voff(ptr)
    if base + 0x28 > len(virt):
        return []
    count, cap, rel_off = struct.unpack_from("<IIq", virt, base + 0x18)
    if count == 0 or count > 2048 or rel_off == 0:
        return []
    arr_off = base + 0x20 + rel_off
    stride = 0x50 if is_tags else 0x48
    if arr_off < 0 or arr_off + count * stride > len(virt):
        return []

    items = []
    for i in range(count):
        e = arr_off + i * stride
        a_cnt, a_cap, a_rel = struct.unpack_from("<IIq", virt, e + 0x10)
        b_cnt, b_cap, b_rel = struct.unpack_from("<IIq", virt, e + 0x20)
        owner_kind, tag_idx, sig, key_hash = struct.unpack_from("<HhII", virt, e + 0x38)

        attrs = []
        if 0 < a_cnt < 512:
            attrs.extend(_parse_attr_array_a(virt, e + 0x18 + a_rel, a_cnt))
        if 0 < b_cnt < 512:
            attrs.extend(_parse_attr_array_b(virt, e + 0x28 + b_rel, b_cnt))

        rec = {
            "index": i,
            "key_hash": f"0x{key_hash:08X}",
            "key_name": KNOWN_CLIP_KEYS.get(key_hash, ""),
            "sig": f"0x{sig:08X}",
            "owner_kind": owner_kind,
            "tag_index": tag_idx,
            "count_a": a_cnt,
            "count_b": b_cnt,
            "shared_a": bool(a_cap & 0x80000000),
            "shared_b": bool(b_cap & 0x80000000),
            "attrs": attrs,
        }
        if is_tags:
            sp, ep = struct.unpack_from("<ff", virt, e + 0x48)
            rec["start_phase"] = round(sp, 6)
            rec["end_phase"] = round(ep, 6)
        items.append(rec)
    return items


def parse_ycd_clips_v2(virt: bytes) -> List[dict]:
    """Parse all crClip entries (name, duration, properties, tags) from a crClipDictionary."""
    if len(virt) < 0x80:
        return []
    vt, pmap = struct.unpack_from("<QQ", virt, 0x00)
    if vt != 0 or not ae.is_vptr(pmap) or virt[0x10:0x38] != b"\x00" * 40:
        return []
    clips_map_ptr = struct.unpack_from("<Q", virt, 0x48)[0]
    b_cnt = struct.unpack_from("<H", virt, 0x50)[0]
    if not ae.is_vptr(clips_map_ptr) or b_cnt > 2048 or ae.voff(clips_map_ptr) + b_cnt * 8 > len(virt):
        return []

    clips = []
    bo = ae.voff(clips_map_ptr)
    for i in range(b_cnt):
        ep = struct.unpack_from("<Q", virt, bo + i * 8)[0]
        while ae.is_vptr(ep):
            eo = ae.voff(ep)
            if eo + 24 > len(virt):
                break
            h, cptr, nxt = struct.unpack_from("<QQQ", virt, eo)
            ep = nxt
            if not ae.is_vptr(cptr):
                continue
            co = ae.voff(cptr)
            if co + 0x80 > len(virt):
                continue
            cn_ptr, cn_len, _ = struct.unpack_from("<QHH", virt, co + 0x28)
            cname = ""
            if ae.is_vptr(cn_ptr) and 0 < cn_len < 256 and ae.voff(cn_ptr) + cn_len <= len(virt):
                cname = virt[ae.voff(cn_ptr) : ae.voff(cn_ptr) + cn_len].decode("ascii", errors="ignore")
            tags_ptr, props_ptr = struct.unpack_from("<QQ", virt, co + 0x40)
            dur = struct.unpack_from("<f", virt, co + 0x78)[0]
            clips.append({
                "name": cname or f"clip_0x{h:016X}",
                "duration": round(dur, 6),
                "props": parse_clip_container_v2(virt, props_ptr, is_tags=False),
                "tags": parse_clip_container_v2(virt, tags_ptr, is_tags=True),
            })
    return clips


# ---------------------------------------------------------------------------
# External Skeleton Binding & Drawable Loader
# ---------------------------------------------------------------------------

def load_drawable_with_skeleton(
    mesh_rpf: str,
    mesh_off: int,
    lod_index: int = 0,
    mesh_index: int = 0,
    ext_skel_rpf: Optional[str] = None,
    ext_skel_off: Optional[int] = None,
) -> Tuple[str, dict]:
    """Load a .ydr/.ydd/.yft drawable, optionally binding an external master crSkeletonData."""
    ext_skel = None
    if ext_skel_rpf and ext_skel_off is not None:
        _, _, _, skel_drws = ge.load_drawables(ext_skel_rpf, ext_skel_off, lod_index=0, index=0)
        if not skel_drws or not skel_drws[0].get("skeleton"):
            sys.exit(f"Error: no crSkeletonData found in {ext_skel_rpf} @ 0x{ext_skel_off:X}")
        ext_skel = skel_drws[0]["skeleton"]

    with open(mesh_rpf, "rb") as f:
        virt, phys, _ = ge.read_rsc(f, mesh_off, read_phys=True)
    if not virt:
        sys.exit(f"Error: no valid RSC resource in {mesh_rpf} @ 0x{mesh_off:X}")

    # Determine drawable base offset
    ydd = ge.parse_ydd_entries(virt)
    if ydd:
        if mesh_index < 0 or mesh_index >= len(ydd):
            sys.exit(f"Error: --mesh-index {mesh_index} out of range (0..{len(ydd)-1})")
        kind = f"pgDictionary<rmcDrawable> (.ydd [{mesh_index}/{len(ydd)}])"
        base_off = ydd[mesh_index][1]
    else:
        drw_try = ge.parse_rmc_drawable_full(virt, phys, 0, lod_index=lod_index)
        if drw_try:
            kind = "rmcDrawable (.ydr)"
            base_off = 0
        else:
            dptr = struct.unpack_from("<Q", virt, 0x18)[0] if len(virt) >= 0x30 else 0
            if ge.is_virt_ptr(dptr):
                kind = "fragType (.yft)"
                base_off = ge.voff(dptr)
            else:
                sys.exit(f"Error: resource at 0x{mesh_off:X} is not a .ydr, .ydd, or .yft")

    drw = ge.parse_rmc_drawable_full(virt, phys, base_off, lod_index=lod_index)
    if not drw:
        sys.exit(f"Error: failed to parse drawable at 0x{mesh_off:X}")

    # If external skeleton was provided (e.g. modular ped .ydd with skeleton_ptr == NULL), re-decode geoms bound to ext_skel!
    if ext_skel is not None:
        drw["skeleton"] = ext_skel
        lods = struct.unpack_from("<4Q", virt, base_off + 0x50)
        lo = ge.voff(lods[drw["lod_index"]])
        m_ptr, m_cnt, _ = struct.unpack_from("<QHH", virt, lo)
        mo_arr = ge.voff(m_ptr)
        new_geoms = []
        new_palettes = []
        for mi in range(m_cnt):
            mp = struct.unpack_from("<Q", virt, mo_arr + mi * 8)[0]
            if not ge.is_virt_ptr(mp):
                continue
            mo = ge.voff(mp)
            g_ptr, g_cnt, _ = struct.unpack_from("<QHH", virt, mo + 0x08)
            mat_cnt = struct.unpack_from("<H", virt, mo + 0x14)[0]
            shd_idx_ptr = struct.unpack_from("<Q", virt, mo + 0x20)[0]
            pal_ptr = struct.unpack_from("<Q", virt, mo + 0x28)[0]

            bone_palette = None
            pal_mode = "none"
            if mat_cnt > 0 and ge.is_virt_ptr(pal_ptr) and ge.voff(pal_ptr) + mat_cnt * 4 <= len(virt):
                u32s = struct.unpack_from(f"<{mat_cnt}I", virt, ge.voff(pal_ptr))
                mapped = [ext_skel["joaat_to_idx"].get(h, -1) for h in u32s]
                hits = sum(1 for x in mapped if x >= 0)
                if hits > 0:
                    bone_palette = [x if x >= 0 else 0 for x in mapped]
                    pal_mode = f"ext_joaat32({hits}/{mat_cnt})"
            new_palettes.append((mi, mat_cnt, pal_mode))

            shd_indices = []
            if ge.is_virt_ptr(shd_idx_ptr) and ge.voff(shd_idx_ptr) + g_cnt * 2 <= len(virt):
                shd_indices = list(struct.unpack_from(f"<{g_cnt}H", virt, ge.voff(shd_idx_ptr)))
            if not ge.is_virt_ptr(g_ptr):
                continue
            go_arr = ge.voff(g_ptr)
            for gi in range(g_cnt):
                gp = struct.unpack_from("<Q", virt, go_arr + gi * 8)[0]
                if not ge.is_virt_ptr(gp):
                    continue
                g = ge.decode_ydr_geometry(virt, phys, ge.voff(gp), bone_palette=bone_palette, skel=ext_skel)
                if g:
                    g["model_index"] = mi
                    g["geom_index"] = gi
                    g["shader_index"] = shd_indices[gi] if gi < len(shd_indices) else 0
                    new_geoms.append(g)
        drw["geoms"] = new_geoms
        drw["model_palettes"] = new_palettes

    return kind, drw


# ---------------------------------------------------------------------------
# Unified Rigged-Animation glTF 2.0 Assembler & LBS Pose-Math Verifier
# ---------------------------------------------------------------------------

def _quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _quat_to_mat3_rowvec(q):
    x, y, z, w = q
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return [
        [1.0 - 2.0 * (yy + zz), 2.0 * (xy + wz), 2.0 * (xz - wy)],
        [2.0 * (xy - wz), 1.0 - 2.0 * (xx + zz), 2.0 * (yz + wx)],
        [2.0 * (xz + wy), 2.0 * (yz - wx), 1.0 - 2.0 * (xx + yy)],
    ]


def _trs_to_mat34_rowvec(t, q, s):
    R = _quat_to_mat3_rowvec(q)
    return [
        [R[0][0] * s[0], R[0][1] * s[0], R[0][2] * s[0]],
        [R[1][0] * s[1], R[1][1] * s[1], R[1][2] * s[1]],
        [R[2][0] * s[2], R[2][1] * s[2], R[2][2] * s[2]],
        [t[0], t[1], t[2]],
    ]


def assemble_rigged_gltf(
    drw: dict,
    anim_entries: List[Tuple[dict, Optional[dict]]],
    include_colors: bool = True,
    additive: bool = False,
) -> Tuple[dict, bytes, List[dict]]:
    """
    Combine a skinned drawable (mesh + crSkeletonData) with one or more decoded crAnimations
    (body clips and/or 0x5C facial clips) into a single glTF 2.0 payload + binary buffer.
    Returns (gltf_dict, bin_bytes, per_anim_stats).
    """
    gltf, base_bin = ge.build_gltf_payload(drw, include_skin=True, include_colors=include_colors)
    bin_buf = bytearray(base_bin)
    buffer_views = gltf["bufferViews"]
    accessors = gltf["accessors"]
    nodes = gltf["nodes"]
    skel = drw.get("skeleton")

    def add_accessor(raw_bytes: bytes, comp_type: int, acc_type: str, count: int, min_v=None, max_v=None) -> int:
        pad = ge.align4(len(bin_buf)) - len(bin_buf)
        if pad:
            bin_buf.extend(b"\x00" * pad)
        off = len(bin_buf)
        bin_buf.extend(raw_bytes)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw_bytes)})
        acc = {
            "bufferView": bv_idx,
            "byteOffset": 0,
            "componentType": comp_type,
            "count": count,
            "type": acc_type,
        }
        if min_v is not None:
            acc["min"] = min_v
        if max_v is not None:
            acc["max"] = max_v
        acc_idx = len(accessors)
        accessors.append(acc)
        return acc_idx

    # Joint nodes live at node indices 1 .. num_bones (node 0 is the mesh node)
    joaat_to_node: Dict[int, int] = {}
    bone_by_node: Dict[int, dict] = {}
    if skel and gltf.get("skins"):
        joint_nodes = gltf["skins"][0]["joints"]
        for bi, b in enumerate(skel["bones"]):
            n_idx = joint_nodes[bi]
            bone_by_node[n_idx] = b
            if b["name"]:
                joaat_to_node[joaat(b["name"])] = n_idx

    # Helper node for facial control channels that don't map to skeleton joints
    facial_ctrl_nodes: Dict[int, int] = {}
    facial_root_node: Optional[int] = None

    def get_or_create_facial_node(bhash: int, bname: str) -> int:
        nonlocal facial_root_node
        if bhash in facial_ctrl_nodes:
            return facial_ctrl_nodes[bhash]
        if facial_root_node is None:
            facial_root_node = len(nodes)
            nodes.append({"name": "FacialControlsRoot", "children": []})
            gltf["scenes"][0]["nodes"].append(facial_root_node)
        n_idx = len(nodes)
        nodes.append({
            "name": f"CTRL_{bname}" if not bname.startswith("bone_") else f"FacialCtrl_0x{bhash:08X}",
            "translation": [0.0, 0.0, 0.0],
        })
        nodes[facial_root_node]["children"].append(n_idx)
        facial_ctrl_nodes[bhash] = n_idx
        return n_idx

    animations = []
    anim_stats = []

    for an, clip_meta in anim_entries:
        nf = an["total_frames"]
        if nf <= 0:
            continue
        dt = 1.0 / an["fps"] if an["fps"] > 0 else (1.0 / 30.0)
        times = [fr * dt for fr in range(nf)]
        time_acc = add_accessor(
            struct.pack(f"<{nf}f", *times),
            5126,
            "SCALAR",
            nf,
            [times[0]],
            [times[-1]],
        )

        samplers = []
        channels = []
        scalar_extras = {}
        matched_bone_tracks = 0
        total_bone_tracks = 0
        facial_tracks = 0
        max_q_err = 0.0

        for tr in an["tracks"]:
            ti = tr["index"]
            if ti not in an["stitched"]:
                continue
            series = an["stitched"][ti]
            tname = resolve_track_type(tr["track_type_hash"])
            bhash = tr["bone_hash"]

            if tname in ("BoneRotation", "BoneTranslation", "BoneScale"):
                total_bone_tracks += 1
                n_idx = joaat_to_node.get(bhash)
                if n_idx is None:
                    continue
                matched_bone_tracks += 1
                rest_b = bone_by_node[n_idx]

                if tname == "BoneRotation" and tr["format"] == 0:
                    flat = []
                    for fr in range(nf):
                        q = (series[0][fr], series[1][fr], series[2][fr], series[3][fr])
                        if additive:
                            q = _quat_mul(rest_b["rot"], q)
                        nrm = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
                        if nrm > 1e-12:
                            q = (q[0] / nrm, q[1] / nrm, q[2] / nrm, q[3] / nrm)
                            max_q_err = max(max_q_err, abs(nrm - 1.0))
                        else:
                            q = (0.0, 0.0, 0.0, 1.0)
                        flat.extend(q)
                    out_acc = add_accessor(struct.pack(f"<{nf * 4}f", *flat), 5126, "VEC4", nf)
                    s_idx = len(samplers)
                    samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": out_acc})
                    channels.append({"sampler": s_idx, "target": {"node": n_idx, "path": "rotation"}})

                elif tname == "BoneTranslation" and tr["format"] == 2:
                    flat = []
                    rt = rest_b["trn"]
                    for fr in range(nf):
                        if additive:
                            flat.extend((rt[0] + series[0][fr], rt[1] + series[1][fr], rt[2] + series[2][fr]))
                        else:
                            flat.extend((series[0][fr], series[1][fr], series[2][fr]))
                    out_acc = add_accessor(struct.pack(f"<{nf * 3}f", *flat), 5126, "VEC3", nf)
                    s_idx = len(samplers)
                    samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": out_acc})
                    channels.append({"sampler": s_idx, "target": {"node": n_idx, "path": "translation"}})

                elif tname == "BoneScale" and tr["format"] == 2:
                    flat = []
                    rs = rest_b["scl"]
                    for fr in range(nf):
                        if additive:
                            flat.extend((rs[0] * series[0][fr], rs[1] * series[1][fr], rs[2] * series[2][fr]))
                        else:
                            flat.extend((series[0][fr], series[1][fr], series[2][fr]))
                    out_acc = add_accessor(struct.pack(f"<{nf * 3}f", *flat), 5126, "VEC3", nf)
                    s_idx = len(samplers)
                    samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": out_acc})
                    channels.append({"sampler": s_idx, "target": {"node": n_idx, "path": "scale"}})

            elif tname == "FacialTranslation" and tr["format"] in (3, 4):
                facial_tracks += 1
                n_idx = joaat_to_node.get(bhash)
                if n_idx is None:
                    n_idx = get_or_create_facial_node(bhash, tr["bone_name"])
                flat = []
                for fr in range(nf):
                    x = series[0][fr]
                    y = series[1][fr] if tr["format"] == 3 else 0.0
                    flat.extend((x, y, 0.0))
                out_acc = add_accessor(struct.pack(f"<{nf * 3}f", *flat), 5126, "VEC3", nf)
                s_idx = len(samplers)
                samplers.append({"input": time_acc, "interpolation": "LINEAR", "output": out_acc})
                channels.append({"sampler": s_idx, "target": {"node": n_idx, "path": "translation"}})
            else:
                key = f"{tname}_{tr['bone_name']}"
                scalar_extras[key] = [round(series[0][fr], 6) for fr in range(min(nf, 16))]

        anim_obj = {
            "name": an["name"],
            "channels": channels,
            "samplers": samplers,
        }
        extras = {
            "fps": round(an["fps"], 3),
            "numFrames": nf,
            "duration": round(an["duration"], 6),
            "transformMode": "additive" if additive else "absolute",
        }
        if clip_meta:
            extras["rageClipMetadata"] = {
                "clipName": clip_meta["name"],
                "propsCount": len(clip_meta["props"]),
                "tagsCount": len(clip_meta["tags"]),
                "tags": [
                    {
                        "key": resolve_key(int(t["key_hash"], 16)),
                        "startPhase": t["start_phase"],
                        "endPhase": t["end_phase"],
                        "startTime": round(t["start_phase"] * an["duration"], 4),
                        "endTime": round(t["end_phase"] * an["duration"], 4),
                    }
                    for t in clip_meta["tags"][:64]
                ],
            }
        if scalar_extras:
            extras["auxTracksPreview"] = scalar_extras
        anim_obj["extras"] = extras
        animations.append(anim_obj)
        anim_stats.append({
            "name": an["name"],
            "frames": nf,
            "fps": an["fps"],
            "duration": an["duration"],
            "matched_bone_tracks": matched_bone_tracks,
            "total_bone_tracks": total_bone_tracks,
            "facial_tracks": facial_tracks,
            "gltf_channels": len(channels),
            "max_quat_norm_err": max_q_err,
        })

    if animations:
        gltf["animations"] = animations

    pad = ge.align4(len(bin_buf)) - len(bin_buf)
    if pad:
        bin_buf.extend(b"\x00" * pad)
    gltf["buffers"] = [{"byteLength": len(bin_buf)}]
    gltf["asset"]["generator"] = "gta6-modding rig_anim_export.py (RAGE 9 native Z-up)"
    return gltf, bytes(bin_buf), anim_stats


def verify_lbs_pose_math(drw: dict, anim: dict, additive: bool = False) -> Optional[dict]:
    """
    Numerically evaluate Linear Blend Skinning (LBS) on geom[0] at rest pose and across
    sampled animation frames to verify finite, non-degenerate, physically coherent deformation.
    """
    skel = drw.get("skeleton")
    if not skel or not drw["geoms"]:
        return None
    g = next((x for x in drw["geoms"] if x["joints0"] is not None and x["positions"] and x["triangles"]), None)
    if g is None:
        return None

    inv_binds = [
        [
            [m16[0], m16[1], m16[2]],
            [m16[4], m16[5], m16[6]],
            [m16[8], m16[9], m16[10]],
            [m16[12], m16[13], m16[14]],
        ]
        for m16 in skel["inv_bind_gltf"]
    ]
    rot_tr, trn_tr, scl_tr = {}, {}, {}
    for tr in anim["tracks"]:
        ti = tr["index"]
        if ti not in anim["stitched"]:
            continue
        bi = skel["joaat_to_idx"].get(tr["bone_hash"])
        if bi is None:
            continue
        tname = resolve_track_type(tr["track_type_hash"])
        if tname == "BoneRotation":
            rot_tr[bi] = anim["stitched"][ti]
        elif tname == "BoneTranslation":
            trn_tr[bi] = anim["stitched"][ti]
        elif tname == "BoneScale":
            scl_tr[bi] = anim["stitched"][ti]

    pos = g["positions"]
    tris = g["triangles"]
    j0, w0 = g["joints0"], g["weights0"]
    j1, w1 = g["joints1"], g["weights1"]
    nv = len(pos)

    def eval_frame(fr: Optional[int]):
        globals_m = []
        for bi, b in enumerate(skel["bones"]):
            t, q, sc = b["trn"], b["rot"], b["scl"]
            if fr is not None:
                if bi in rot_tr:
                    s = rot_tr[bi]
                    qa = (s[0][fr], s[1][fr], s[2][fr], s[3][fr])
                    q = _quat_mul(q, qa) if additive else qa
                if bi in trn_tr:
                    s = trn_tr[bi]
                    ta = (s[0][fr], s[1][fr], s[2][fr])
                    t = (t[0] + ta[0], t[1] + ta[1], t[2] + ta[2]) if additive else ta
                if bi in scl_tr:
                    s = scl_tr[bi]
                    sa = (s[0][fr], s[1][fr], s[2][fr])
                    sc = (sc[0] * sa[0], sc[1] * sa[1], sc[2] * sa[2]) if additive else sa
            lm = _trs_to_mat34_rowvec(t, q, sc)
            p = b["parent"]
            gm = lm if p < 0 else ge._mat34_mul(lm, globals_m[p])
            globals_m.append(gm)
        skin_m = [ge._mat34_mul(inv_binds[bi], globals_m[bi]) for bi in range(skel["num_bones"])]
        out_p = []
        for vi in range(nv):
            px, py, pz = pos[vi]
            ox = oy = oz = 0.0
            for ji, wi in zip(j0[vi], w0[vi]):
                if wi > 0.0:
                    m = skin_m[ji]
                    ox += wi * (px * m[0][0] + py * m[1][0] + pz * m[2][0] + m[3][0])
                    oy += wi * (px * m[0][1] + py * m[1][1] + pz * m[2][1] + m[3][1])
                    oz += wi * (px * m[0][2] + py * m[1][2] + pz * m[2][2] + m[3][2])
            if j1 is not None:
                for ji, wi in zip(j1[vi], w1[vi]):
                    if wi > 0.0:
                        m = skin_m[ji]
                        ox += wi * (px * m[0][0] + py * m[1][0] + pz * m[2][0] + m[3][0])
                        oy += wi * (px * m[0][1] + py * m[1][1] + pz * m[2][1] + m[3][1])
                        oz += wi * (px * m[0][2] + py * m[1][2] + pz * m[2][2] + m[3][2])
            out_p.append((ox, oy, oz))
        return out_p

    p_rest = eval_frame(None)
    rest_err = max(
        math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)
        for a, b in zip(p_rest, pos)
    )

    nf = anim["total_frames"]
    sample_frames = sorted({0, min(1, nf - 1), nf // 2, min(nf // 2 + 1, nf - 1), nf - 1})
    non_finite = 0
    edge_ratios = []
    max_step = 0.0
    prev_f = None
    prev_p = None
    tri_step = max(1, len(tris) // 500)

    for fr in sample_frames:
        cur_p = eval_frame(fr)
        for p in cur_p:
            if not (math.isfinite(p[0]) and math.isfinite(p[1]) and math.isfinite(p[2])):
                non_finite += 1
        for i0, i1, _ in tris[::tri_step]:
            p0, p1 = pos[i0], pos[i1]
            d0 = math.sqrt((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2 + (p1[2] - p0[2]) ** 2)
            if d0 < 1e-4:
                continue
            q0, q1 = cur_p[i0], cur_p[i1]
            d1 = math.sqrt((q1[0] - q0[0]) ** 2 + (q1[1] - q0[1]) ** 2 + (q1[2] - q0[2]) ** 2)
            edge_ratios.append(d1 / d0)
        if prev_p is not None and fr == prev_f + 1:
            step = max(
                math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)
                for a, b in zip(cur_p, prev_p)
            )
            max_step = max(max_step, step)
        prev_f = fr
        prev_p = cur_p

    edge_ratios.sort()
    mean_er = sum(edge_ratios) / len(edge_ratios) if edge_ratios else 1.0
    p95_er = edge_ratios[int(len(edge_ratios) * 0.95)] if edge_ratios else 1.0
    return {
        "verts_checked": nv,
        "frames_checked": sample_frames,
        "rest_lbs_err": rest_err,
        "non_finite": non_finite,
        "mean_edge_ratio": mean_er,
        "p95_edge_ratio": p95_er,
        "max_adj_frame_step_m": max_step,
    }


def validate_animated_glb(path: str) -> Tuple[bool, dict]:
    """Extend gltf_export.validate_gltf_file with full animation channel/sampler/node validation."""
    ok, rep = ge.validate_gltf_file(path)
    errors = list(rep.get("errors", []))
    with open(path, "rb") as f:
        raw = f.read()
    jlen, _ = struct.unpack_from("<I4s", raw, 12)
    gltf = json.loads(raw[20 : 20 + jlen].decode("utf-8"))
    boff = 20 + jlen
    blen, _ = struct.unpack_from("<I4s", raw, boff)
    bin_bytes = raw[boff + 8 : boff + 8 + blen]

    nodes = gltf.get("nodes", [])
    accs = gltf.get("accessors", [])
    bvs = gltf.get("bufferViews", [])
    anims = gltf.get("animations", [])
    total_channels = 0
    max_anim_q_err = 0.0

    for ai_idx, an in enumerate(anims):
        samplers = an.get("samplers", [])
        channels = an.get("channels", [])
        total_channels += len(channels)
        for ch in channels:
            si = ch["sampler"]
            tgt = ch["target"]
            if si < 0 or si >= len(samplers):
                errors.append(f"anim[{ai_idx}] invalid sampler index {si}")
                continue
            ni = tgt["node"]
            if ni < 0 or ni >= len(nodes):
                errors.append(f"anim[{ai_idx}] invalid target node {ni}")
                continue
            smp = samplers[si]
            in_acc = accs[smp["input"]]
            out_acc = accs[smp["output"]]
            if in_acc["count"] != out_acc["count"]:
                errors.append(f"anim[{ai_idx}] sampler[{si}] input/output count mismatch")
            if tgt["path"] == "rotation":
                bv = bvs[out_acc["bufferView"]]
                off = bv["byteOffset"] + out_acc.get("byteOffset", 0)
                cnt = out_acc["count"]
                step = max(1, cnt // 16)
                for k in range(0, cnt, step):
                    qx, qy, qz, qw = struct.unpack_from("<4f", bin_bytes, off + k * 16)
                    if not all(math.isfinite(v) for v in (qx, qy, qz, qw)):
                        errors.append(f"anim[{ai_idx}] non-finite quaternion")
                        break
                    nrm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
                    max_anim_q_err = max(max_anim_q_err, abs(nrm - 1.0))

    if max_anim_q_err > 1e-3:
        errors.append(f"Animated quaternion unit-norm error too high: {max_anim_q_err}")

    rep["errors"] = errors
    rep["animations"] = len(anims)
    rep["anim_channels"] = total_channels
    rep["max_anim_quat_err"] = max_anim_q_err
    return (len(errors) == 0), rep


# ---------------------------------------------------------------------------
# CLI Subcommand 1: combine
# ---------------------------------------------------------------------------

def cmd_combine(args):
    mesh_off = ge.parse_int(args.mesh_offset)
    ext_off = ge.parse_int(args.skeleton_offset) if args.skeleton_offset else None
    kind, drw = load_drawable_with_skeleton(
        args.mesh_rpf,
        mesh_off,
        lod_index=args.lod,
        mesh_index=args.mesh_index,
        ext_skel_rpf=args.skeleton_rpf or None,
        ext_skel_off=ext_off,
    )
    skel = drw.get("skeleton")
    print(f"Mesh     : {kind} {drw['name']} (geoms={len(drw['geoms'])}, palettes={drw['model_palettes']})")
    if skel:
        err_s = f"{skel['inv_bind_err']:.2e}" if skel.get("inv_bind_err") is not None else "n/a"
        print(f"Skeleton : {skel['num_bones']} bones (inv_bind_err={err_s})")

    anim_entries: List[Tuple[dict, Optional[dict]]] = []

    # Load body clips from anim.rpf (.ycd)
    if args.anim_rpf and args.anim_offset:
        a_off = ge.parse_int(args.anim_offset)
        with open(args.anim_rpf, "rb") as f:
            ycd_virt = ae.read_rsc_virtual(f, a_off, max_chunks=16)
        if not ycd_virt:
            sys.exit(f"Error: no valid RSC virtual segment in {args.anim_rpf} @ 0x{a_off:X}")
        anims = list(ae.iter_decoded_anims_in_ycd(ycd_virt))
        clips = parse_ycd_clips_v2(ycd_virt)
        if not anims:
            sys.exit(f"Error: no crAnimation found in {args.anim_rpf} @ 0x{a_off:X}")
        selected = anims if args.all_anims else [anims[min(args.anim_index, len(anims) - 1)]]
        for idx_s, an in enumerate(selected):
            c_meta = clips[idx_s] if idx_s < len(clips) else (clips[0] if clips else None)
            anim_entries.append((an, c_meta))

    # Load optional 60 fps facial clip from audio.rpf (AWC 0x5C RSC8)
    if args.facial_rpf and args.facial_offset:
        f_off = ge.parse_int(args.facial_offset)
        found_facial = False
        with open(args.facial_rpf, "rb") as f:
            for item in ae.iter_awc_facial_chunks(f, f_off, limit_per_awc=64):
                if item["stream_index"] == args.facial_stream:
                    f_anims = list(ae.iter_decoded_anims_in_ycd(item["virt"]))
                    f_clips = parse_ycd_clips_v2(item["virt"])
                    if f_anims:
                        anim_entries.append((f_anims[0], f_clips[0] if f_clips else None))
                        found_facial = True
                    break
        if not found_facial:
            sys.exit(f"Error: no AWC 0x5C facial stream {args.facial_stream} at {args.facial_rpf} @ 0x{f_off:X}")

    if not anim_entries:
        sys.exit("Error: provide at least one animation via --anim-rpf/--anim-offset and/or --facial-rpf/--facial-offset")

    gltf, bin_bytes, a_stats = assemble_rigged_gltf(
        drw, anim_entries, include_colors=not args.no_colors, additive=args.additive
    )
    parent = os.path.dirname(os.path.abspath(args.out))
    if parent:
        os.makedirs(parent, exist_ok=True)
    ge.write_glb(gltf, bin_bytes, args.out)

    ok, rep = validate_animated_glb(args.out)
    status = "VALID" if ok else f"FAILED ({rep['errors']})"
    print(
        f"Output   : {args.out} [{status}]  size={rep['file_bytes']:,}B  verts={rep['verts']:,}  "
        f"tris={rep['tris']:,}  joints={rep['joints']}  anims={rep['animations']}  channels={rep['anim_channels']}  "
        f"q_err={rep['max_anim_quat_err']:.2e}"
    )
    for st in a_stats:
        print(
            f"  anim   : {st['name']:<40s}  {st['frames']:3d}f @ {st['fps']:.1f}fps ({st['duration']:.3f}s)  "
            f"bones={st['matched_bone_tracks']}/{st['total_bone_tracks']}  facial={st['facial_tracks']}  ch={st['gltf_channels']}"
        )

    if not args.no_lbs_verify:
        for an, _ in anim_entries:
            lbs = verify_lbs_pose_math(drw, an, additive=args.additive)
            if lbs:
                print(
                    f"  LBS    : {an['name']:<40s}  rest_err={lbs['rest_lbs_err']:.2e}  non_fin={lbs['non_finite']}  "
                    f"edge_ratio(mean={lbs['mean_edge_ratio']:.4f}, p95={lbs['p95_edge_ratio']:.4f})  "
                    f"max_step={lbs['max_adj_frame_step_m']:.4f}m"
                )
    if not ok:
        sys.exit(1)


# ---------------------------------------------------------------------------
# CLI Subcommand 2: inspect-tags
# ---------------------------------------------------------------------------

def cmd_inspect_tags(args):
    mode = args.mode
    if mode == "auto":
        mode = "audio" if "audio" in os.path.basename(args.rpf).lower() else "anim"
    off = ge.parse_int(args.offset)

    virts = []
    with open(args.rpf, "rb") as f:
        if mode == "audio":
            for item in ae.iter_awc_facial_chunks(f, off, limit_per_awc=64):
                if args.stream >= 0 and item["stream_index"] != args.stream:
                    continue
                virts.append((f"AWC@0x{off:09X} s[{item['stream_index']}]", item["virt"]))
                if args.stream >= 0:
                    break
        else:
            virt = ae.read_rsc_virtual(f, off, max_chunks=16)
            if virt:
                virts.append((f"YCD@0x{off:09X}", virt))

    if not virts:
        sys.exit(f"Error: no valid crClipDictionary at {args.rpf} @ 0x{off:X}")

    all_out = []
    for label, virt in virts:
        clips = parse_ycd_clips_v2(virt)
        all_out.append({"source": label, "clips": clips})
        if args.json:
            continue
        print(f"=== {label}: {len(clips)} crClip(s) ===")
        for ci, cl in enumerate(clips[: args.limit_clips]):
            dur = cl["duration"]
            print(f"\n[Clip #{ci}] {cl['name']}  duration={dur:.4f}s  props={len(cl['props'])}  tags={len(cl['tags'])}")
            if cl["props"]:
                print("  Properties:")
                for p in cl["props"]:
                    kstr = resolve_key(int(p["key_hash"], 16))
                    sh = " [SHARED]" if (p["shared_a"] or p["shared_b"]) else ""
                    print(f"    prop[{p['index']:2d}] key={kstr:<26s} A={p['count_a']} B={p['count_b']}{sh}")
                    for a in p["attrs"][: args.max_attrs]:
                        anm = resolve_key(int(a["name_hash"], 16))
                        print(f"      [{a['array']}] {anm:<24s} {a['type']:<15s} = {a['value']}")
            if cl["tags"]:
                print("  Tag Timeline (sorted by start_phase):")
                for t in sorted(cl["tags"], key=lambda x: (x["start_phase"], x["end_phase"]))[: args.max_tags]:
                    kstr = resolve_key(int(t["key_hash"], 16))
                    sh = " [SHARED]" if (t["shared_a"] or t["shared_b"]) else ""
                    t0 = t["start_phase"] * dur
                    t1 = t["end_phase"] * dur
                    print(
                        f"    tag[{t['index']:2d}] phase=[{t['start_phase']:.4f}..{t['end_phase']:.4f}] "
                        f"({t0:.3f}s..{t1:.3f}s)  key={kstr:<26s} A={t['count_a']} B={t['count_b']}{sh}"
                    )
                    for a in t["attrs"][: args.max_attrs]:
                        anm = resolve_key(int(a["name_hash"], 16))
                        print(f"      [{a['array']}] {anm:<24s} {a['type']:<15s} = {a['value']}")

    if args.json:
        print(json.dumps(all_out, indent=2))


# ---------------------------------------------------------------------------
# CLI Subcommand 3: resolve-tracks
# ---------------------------------------------------------------------------

def cmd_resolve_tracks(args):
    bone_names: Dict[int, str] = dict(ae.KNOWN_BONE_NAMES)
    if args.skeleton_rpf and args.skeleton_offset:
        sk = ae.load_skeleton_from_rpf(args.skeleton_rpf, ge.parse_int(args.skeleton_offset))
        if sk:
            for b in sk["bones"]:
                if b["name"]:
                    bone_names[b["name_hash"]] = b["name"]
            print(f"Loaded {sk['num_bones']} bone names from {args.skeleton_rpf} @ {args.skeleton_offset}")

    track_counts = Counter()
    track_fmts: Dict[int, Counter] = {}
    track_bones: Dict[int, Counter] = {}
    n_ycds = 0
    n_anims = 0

    for label, virt in ae._load_ycd_virts(args):
        anims = list(ae.iter_decoded_anims_in_ycd(virt))
        if not anims:
            continue
        n_ycds += 1
        for an in anims:
            n_anims += 1
            for tr in an["tracks"]:
                th = tr["track_type_hash"]
                track_counts[th] += 1
                track_fmts.setdefault(th, Counter())[tr["format_name"]] += 1
                track_bones.setdefault(th, Counter())[tr["bone_hash"]] += 1

    print(f"\n=== Track Type & Bone Hash Resolution ({args.rpf}: {n_ycds} YCDs, {n_anims} anims) ===")
    resolved_types = 0
    for th, cnt in track_counts.most_common():
        nm = KNOWN_TRACK_TYPES.get(th)
        if nm:
            resolved_types += 1
        fmts = ",".join(f"{k}:{v}" for k, v in track_fmts[th].most_common())
        b_samples = []
        for bh, _ in track_bones[th].most_common(3):
            bn = bone_names.get(bh)
            b_samples.append(bn if bn else f"0x{bh:08X}")
        print(
            f"  0x{th:08X}  {nm or '<UNKNOWN>':<26s}  count={cnt:6d}  fmts=[{fmts:<14s}]  "
            f"bones={len(track_bones[th]):4d}  top={b_samples}"
        )
    print(f"\nResolved track types: {resolved_types}/{len(track_counts)}")


# ---------------------------------------------------------------------------
# CLI Subcommand 4: find-matches
# ---------------------------------------------------------------------------

def cmd_find_matches(args):
    skel_off = ge.parse_int(args.skeleton_offset)
    sk = ae.load_skeleton_from_rpf(args.skeleton_rpf, skel_off)
    if not sk:
        sys.exit(f"Error: failed to load crSkeletonData from {args.skeleton_rpf} @ 0x{skel_off:X}")
    skel_hashes = {b["name_hash"] for b in sk["bones"] if b["name_hash"]}
    print(f"Target skeleton: {args.skeleton_rpf} @ 0x{skel_off:X} ({sk['num_bones']} bones, {len(skel_hashes)} unique hashes)")

    # Scan anim.rpf using ae._load_ycd_virts
    args.mode = "anim"
    args.offset = ""
    args.stream = -1
    args.per_awc = 1

    matches = []
    scanned_ycds = 0
    scanned_anims = 0
    for label, virt in ae._load_ycd_virts(args):
        anims = list(ae.iter_decoded_anims_in_ycd(virt))
        if not anims:
            continue
        scanned_ycds += 1
        for ai_idx, an in enumerate(anims):
            scanned_anims += 1
            b_trs = [
                tr for tr in an["tracks"]
                if resolve_track_type(tr["track_type_hash"]) in ("BoneRotation", "BoneTranslation", "BoneScale")
            ]
            if not b_trs:
                continue
            matched = sum(1 for tr in b_trs if tr["bone_hash"] in skel_hashes)
            if matched >= args.min_bones:
                pct = 100.0 * matched / len(b_trs)
                matches.append((matched, pct, label, ai_idx, an, len(b_trs)))

    matches.sort(key=lambda x: (-x[0], -x[1]))
    print(f"Scanned {scanned_ycds} YCDs ({scanned_anims} anims) in {args.rpf} -> {len(matches)} matches (>= {args.min_bones} bone tracks):\n")
    for rank, (matched, pct, label, ai_idx, an, tot) in enumerate(matches[: args.top], 1):
        print(
            f"  #{rank:2d} {label} anim[{ai_idx}]  matched={matched:3d}/{tot:3d} ({pct:5.1f}%)  "
            f"{an['total_frames']:3d}f @ {an['fps']:.0f}fps ({an['duration']:.2f}s)  {an['name']}"
        )


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def default_combine_path(args) -> str:
    """D:\\GTA6-work\\rig_anim_export\\<mesh archive>_<MESHOFF>[_i<n>][_a<ANIMOFF>][_f<FACIALOFF>s<n>].glb"""
    name = f"{os.path.splitext(os.path.basename(args.mesh_rpf))[0]}_{ge.parse_int(args.mesh_offset):X}"
    if args.mesh_index:
        name += f"_i{args.mesh_index}"
    if args.anim_offset:
        name += f"_a{ge.parse_int(args.anim_offset):X}" + ("" if args.all_anims else f"i{args.anim_index}")
    if args.facial_offset:
        name += f"_f{ge.parse_int(args.facial_offset):X}s{args.facial_stream}"
    return os.path.join(gta6_paths.default_out_dir(TOOL), f"{name}.glb")


def resolve_paths(args) -> None:
    """Fill path defaults after parsing: archives under --game-dir, combine --out, read-only guard.

    An archive option left out while its --*-offset is given defaults to the archive the docs use:
    mesh/skeleton -> packs.rpf, anim -> anim.rpf, facial -> audio.rpf.
    """
    gd = args.game_dir

    def arch(path, default_rel, needed=True):
        return gta6_paths.resolve_archive(path, gd, default_rel) if (path or needed) else path

    if args.cmd == "combine":
        args.mesh_rpf = arch(args.mesh_rpf, "packs.rpf")
        args.skeleton_rpf = arch(args.skeleton_rpf, "packs.rpf", bool(args.skeleton_offset))
        args.anim_rpf = arch(args.anim_rpf, "anim.rpf", bool(args.anim_offset))
        args.facial_rpf = arch(args.facial_rpf, "audio.rpf", bool(args.facial_offset))
        if not args.out:
            args.out = default_combine_path(args)
        gta6_paths.check_out_path(args.out, gd)
        return
    default_rel = "audio.rpf" if getattr(args, "mode", "anim") == "audio" else "anim.rpf"
    args.rpf = gta6_paths.resolve_archive(args.rpf, gd, default_rel)
    if args.cmd == "resolve-tracks":
        args.skeleton_rpf = arch(args.skeleton_rpf, "packs.rpf", bool(args.skeleton_offset))
    elif args.cmd == "find-matches":
        args.skeleton_rpf = arch(args.skeleton_rpf, "packs.rpf")


def main():
    ap = argparse.ArgumentParser(
        description="RAGE 9 Unified Rigged-Animation (.glb) Assembler, crTags/crProperties Decoder & Track Matcher"
    )
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rpf_help = "Path to anim.rpf or audio.rpf (default: <game-dir>\\anim.rpf, or audio.rpf with --mode audio)"

    # combine
    pc = sub.add_parser("combine", help="Combine skinned mesh + skeleton + body/facial clips into validated .glb")
    pc.add_argument("--mesh-rpf", default="",
                    help="RPF containing skinned .ydr/.ydd/.yft mesh (default: <game-dir>\\packs.rpf)")
    pc.add_argument("--mesh-offset", required=True, help="RSC offset of mesh resource (hex/dec)")
    pc.add_argument("--mesh-index", type=int, default=0, help="Drawable index inside .ydd (default 0)")
    pc.add_argument("--lod", type=int, default=0, help="LOD level (default 0)")
    pc.add_argument("--skeleton-rpf", default="", help="Optional external master crSkeletonData RPF (e.g. ped .yft)")
    pc.add_argument("--skeleton-offset", default="", help="Optional external master crSkeletonData RSC offset")
    pc.add_argument("--anim-rpf", default="", help="Optional anim.rpf containing crClipDictionary (.ycd)")
    pc.add_argument("--anim-offset", default="", help="Optional RSC offset of .ycd in anim.rpf")
    pc.add_argument("--anim-index", type=int, default=0, help="Animation index inside .ycd (default 0)")
    pc.add_argument("--all-anims", action="store_true", help="Include all animations from the .ycd")
    pc.add_argument("--facial-rpf", default="", help="Optional audio.rpf containing AWC 0x5C 60fps facial clips")
    pc.add_argument("--facial-offset", default="", help="Optional AWC offset in audio.rpf")
    pc.add_argument("--facial-stream", type=int, default=0, help="AWC stream index for facial clip (default 0)")
    pc.add_argument("--additive", action="store_true", help="Treat bone tracks as additive deltas (default: absolute)")
    pc.add_argument("--no-colors", action="store_true", help="Omit COLOR_0 vertex colors")
    pc.add_argument("--no-lbs-verify", action="store_true", help="Skip CPU LBS skinned vertex verification")
    pc.add_argument("-o", "--out", default=None, metavar="PATH",
                    help="Output .glb path (default: "
                         + gta6_paths.default_out_dir(TOOL, "<mesh archive>_<MESHOFF>[_a<ANIMOFF>][_f<FACIALOFF>].glb") + ")")
    gta6_paths.add_game_dir_arg(pc, suppress=True)
    pc.set_defaults(func=cmd_combine)

    # inspect-tags
    pt = sub.add_parser("inspect-tags", help="Decode and dump crClip crProperties & crTags timelines")
    pt.add_argument("rpf", nargs="?", help=rpf_help)
    pt.add_argument("--offset", required=True, help="Exact RSC (.ycd) or AWC offset (hex/dec)")
    pt.add_argument("--mode", choices=["auto", "anim", "audio"], default="auto")
    pt.add_argument("--stream", type=int, default=0, help="AWC stream index in audio mode (-1 = all)")
    pt.add_argument("--limit-clips", type=int, default=8, help="Max clips to print")
    pt.add_argument("--max-tags", type=int, default=32, help="Max tags to print per clip")
    pt.add_argument("--max-attrs", type=int, default=12, help="Max attributes to print per prop/tag")
    pt.add_argument("--json", action="store_true", help="Emit structured JSON instead of text")
    gta6_paths.add_game_dir_arg(pt, suppress=True)
    pt.set_defaults(func=cmd_inspect_tags)

    # resolve-tracks
    pr = sub.add_parser("resolve-tracks", help="Report resolved vs unnamed crAnimation track type & bone hashes")
    pr.add_argument("rpf", nargs="?", help=rpf_help)
    pr.add_argument("--mode", choices=["auto", "anim", "audio"], default="auto")
    pr.add_argument("--offset", default="", help="Inspect single RSC or AWC offset")
    pr.add_argument("--stream", type=int, default=-1, help="Filter AWC stream index (-1 = all)")
    pr.add_argument("--offset-mb", type=int, default=0)
    pr.add_argument("--max-mb", type=int, default=16)
    pr.add_argument("--sample", action="store_true", help="Sample windows across archive")
    pr.add_argument("--sample-mb", type=int, default=2)
    pr.add_argument("--limit", type=int, default=100, help="Max YCD / AWC-0x5C payloads")
    pr.add_argument("--per-awc", type=int, default=4)
    pr.add_argument("--skeleton-rpf", default="", help="Optional skeleton RPF for bone name resolution")
    pr.add_argument("--skeleton-offset", default="", help="Optional skeleton RSC offset")
    gta6_paths.add_game_dir_arg(pr, suppress=True)
    pr.set_defaults(func=cmd_resolve_tracks)

    # find-matches
    pf = sub.add_parser("find-matches", help="Find and rank anim.rpf clips matching a given crSkeletonData")
    pf.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("anim.rpf", "anim.rpf"))
    pf.add_argument("--skeleton-rpf", default="",
                    help="RPF containing target crSkeletonData (default: <game-dir>\\packs.rpf)")
    pf.add_argument("--skeleton-offset", required=True, help="RSC offset of target crSkeletonData")
    pf.add_argument("--offset-mb", type=int, default=0)
    pf.add_argument("--max-mb", type=int, default=16)
    pf.add_argument("--sample", action="store_true", help="Sample windows across anim.rpf")
    pf.add_argument("--sample-mb", type=int, default=2)
    pf.add_argument("--limit", type=int, default=100, help="Max YCDs to scan")
    pf.add_argument("--min-bones", type=int, default=5, help="Minimum matched bone tracks")
    pf.add_argument("--top", type=int, default=15, help="Top matches to display")
    gta6_paths.add_game_dir_arg(pf, suppress=True)
    pf.set_defaults(func=cmd_find_matches)

    args = ap.parse_args()
    resolve_paths(args)
    args.func(args)


if __name__ == "__main__":
    main()
