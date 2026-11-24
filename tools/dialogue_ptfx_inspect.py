#!/usr/bin/env python3
"""
RAGE 9 (GTA VI) Speech/Dialogue Cross-Linker & ptxFxList (.ypt) Deep Inspector.

Standalone Python 3 CLI (stdlib + sibling tools only; assets & metadata ONLY,
no executables or DLLs touched).

Subcommands:
  dialogue-link  Inspect speech AWC (ADAT v1) containers in audio.rpf / story000.rpf,
                 decode Opus duration (0x76), 0x5C RSC8 60 fps FacialTranslation clip
                 duration/name/hash, 0xBD markers (facial preroll ms & delivery tier),
                 and cross-link against audio.rpf sounds_common (audSpeechSound),
                 PRD0 localization subtitles, and script.rpf / story000_script.rpf PSOs.
  ptfx-inspect   Dump the full RAGE 9 rage::ptxFxList (.ypt) object hierarchy:
                 ptxEffectRule -> ptxEventEmitter -> ptxEmitterRule (+ Creation/Target
                 ptxDomain + 10 resolved KFP curves) -> ptxParticleRule (behaviors,
                 keyframes, shader/texture refs, GPU keyframeTexture LUT).
  ptfx-scan      Survey .ypt (ptxFxList) resources across data.rpf / packs.rpf /
                 restofworld RPFs with aggregate rule, event, domain, behavior,
                 keyframe, and texture reference statistics.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import anim_export  # noqa: E402
import awc_inspect  # noqa: E402
import gta6_paths  # noqa: E402
import hash_resolver  # noqa: E402
import packs_inspect  # noqa: E402
import script_inspect  # noqa: E402

# Default archive per subcommand when the positional is omitted (<game-dir>\<rel>).
DEFAULT_ARCHIVES = {
    "dialogue-link": "audio.rpf",
    "ptfx-inspect": "data.rpf",
    "ptfx-scan": "data.rpf",
}
# dialogue-link cross-link archives used by a bare flag (no value): attr -> <game-dir>\<rel>.
CROSS_LINK_DEFAULTS = {
    "audio_config": "audio.rpf",
    "prd0_rpf": "data.rpf",
    "script_rpf": "script.rpf",
}
_BARE = "\0bare"  # argparse const for a bare optional-path flag


# ---------------------------------------------------------------------------
# Constants & Resolved RAGE 9 Hash Tables
# ---------------------------------------------------------------------------

MARKER_FACIAL_PREROLL_MS = 0xDBEDD43C
MARKER_SPEECH_TIER = 0xE5C74063

# 10 / 10 verified ptxEmitterRule ptxKeyframeProp hashes (stride 0x40 from +0x40)
EMITTER_KFP_NAMES: Dict[int, str] = {
    0x61C50318: "ptxEmitterRule:m_spawnRateOverTimeKFP",
    0xE00E5025: "ptxEmitterRule:m_spawnRateOverDistKFP",
    0x9FC4652B: "ptxEmitterRule:m_particleLifeKFP",
    0x60855078: "ptxEmitterRule:m_playbackRateScalarKFP",
    0xC9FE6ABB: "ptxEmitterRule:m_speedScalarKFP",
    0x4AF0FFA1: "ptxEmitterRule:m_sizeScalarKFP",
    0xA83B53F0: "ptxEmitterRule:m_accnScalarKFP",
    0xDD18B4F2: "ptxEmitterRule:m_dampeningScalarKFP",
    0xE511BC23: "ptxEmitterRule:m_matrixWeightScalarKFP",
    0xD2DF1FA0: "ptxEmitterRule:m_inheritVelocityKFP",
}

# Verified ptxBehaviour (ptxu_*) ptxKeyframeProp hashes
BEHAVIOUR_KFP_NAMES: Dict[int, str] = {
    0x30E327D4: "ptxu_Acceleration:m_xyzMinKFP",
    0x412A554C: "ptxu_Acceleration:m_xyzMaxKFP",
    0x2946E76F: "ptxu_AnimateTexture:m_animRateKFP",
    0x53708FA6: "ptxu_Attractor:m_strengthKFP",
    0x61532D47: "ptxu_Collision:m_bouncinessKFP",
    0x8306B23A: "ptxu_Colour:m_emissiveIntensityKFP",
    0xD0EF73C5: "ptxu_Dampening:m_xyzMinKFP",
    0x64C7FC25: "ptxu_Dampening:m_xyzMaxKFP",
    0xDAFE6982: "ptxu_FogVolume:m_scaleMinKFP",
    0x5473D2FE: "ptxu_FogVolume:m_scaleMaxKFP",
    0xE2C464A6: "ptxu_Light:m_coronaIntensityKFP",
    0xC35AAF9B: "ptxu_Light:m_coronaSizeKFP",
    0xEF500A62: "ptxu_Light:m_intensityKFP",
    0x75990186: "ptxu_Light:m_rangeKFP",
    0xDA8C99A6: "ptxu_Light:m_rgbMinKFP",
    0x12BBE65E: "ptxu_Light:m_rgbMaxKFP",
    0xF0274F77: "ptxu_Rotation:m_angleMinKFP",
    0x687B4382: "ptxu_Rotation:m_angleMaxKFP",
    0x1C256BA4: "ptxu_Rotation:m_initialAngleMinKFP",
    0x351ED852: "ptxu_Rotation:m_initialAngleMaxKFP",
    0x1F641348: "ptxu_Size:m_whdMinKFP",
    0x3DC78098: "ptxu_Size:m_whdMaxKFP",
    0x2ABAAE94: "ptxu_Velocity:m_angleKFP",
    0xCE9ADBFD: "ptxu_ZCull:m_heightKFP",
}

DOMAIN_TYPE_NAMES: Dict[int, str] = {
    0: "Creation",
    1: "Target",
    2: "Attractor",
}

DOMAIN_SHAPE_NAMES: Dict[int, str] = {
    0: "Box",
    1: "Sphere",
    2: "Cylinder",
    3: "Attractor",
    4: "Custom/Mesh",
}


# ---------------------------------------------------------------------------
# Dialogue / Speech AWC + 0x5C Facial + PRD0 + Script Cross-Linking
# ---------------------------------------------------------------------------

def load_prd0_index(
    rpf_path: str, lang_index: int = 0, explicit_offset: Optional[int] = None, max_mb: int = 12
) -> Tuple[Dict[int, Tuple[int, str]], Dict[int, List[Tuple[int, int, str]]], int]:
    """Load PRD0 Swiss-table text entries into (hash32_map, hash29_map, table_count)."""
    if explicit_offset is not None:
        start = explicit_offset
        span = max_mb * 1024 * 1024
    else:
        lang_rpfs = packs_inspect.find_nested_rpf9s(rpf_path, key_filter=0x5A5B4C6F)
        if not lang_rpfs:
            return {}, {}, 0
        # For archives like story000.rpf where non-language 0x5A5B4C6F RPFs precede the 13 languages,
        # pick the lang_index-th RPF that actually contains PRD0 tables, or direct index if 13.
        if len(lang_rpfs) == 13 and 0 <= lang_index < 13:
            rpf = lang_rpfs[lang_index]
            start = rpf["offset"]
            span = min(rpf["approx_span"], max_mb * 1024 * 1024)
        else:
            # Scan backwards from the last 13 entries if > 13
            cand = lang_rpfs[-13:] if len(lang_rpfs) >= 13 else lang_rpfs
            idx = min(lang_index, len(cand) - 1)
            rpf = cand[idx]
            start = rpf["offset"]
            span = min(rpf["approx_span"], max_mb * 1024 * 1024)

    map32: Dict[int, Tuple[int, str]] = {}
    map29: Dict[int, List[Tuple[int, int, str]]] = {}
    tables = 0
    with open(rpf_path, "rb") as f:
        f.seek(start)
        chunk = f.read(span)
    pos = 0
    while True:
        zi = chunk.find(b"\x78\xda", pos)
        if zi == -1:
            break
        pos = zi + 2
        try:
            full, end_pos = packs_inspect.reassemble_paged_zlib(chunk, zi, max_read=524288)
            if not full:
                continue
            meta = packs_inspect.parse_prd0_text_table(full)
            if meta is None:
                continue
            pos = max(pos, end_pos)
            tables += 1
            toff = start + zi
            for kh, _h2, txt in packs_inspect.iter_text_table_entries(full, meta):
                map32[kh] = (toff, txt)
                map29.setdefault(kh & 0x1FFFFFFF, []).append((kh, toff, txt))
        except Exception:
            pass
    return map32, map29, tables


def load_sounds_common_hashes(audio_rpf_path: str) -> set:
    """Decompress audio.rpf nested #0 sounds_common (v0x245 @ 0x00098000) and index 32-bit hashes."""
    if not os.path.exists(audio_rpf_path):
        return set()
    with open(audio_rpf_path, "rb") as f:
        f.seek(0x00098000)
        raw = f.read(12 * 1024 * 1024)
    if raw[:2] != b"\x78\xda":
        return set()
    dec, _ = packs_inspect.reassemble_paged_zlib(raw, 0, max_read=12 * 1024 * 1024, page_size=65536)
    if len(dec) < 16:
        return set()
    return set(struct.unpack_from(f"<{len(dec) // 4}I", dec, 0))


def parse_0x5c_facial_summary(pay: bytes) -> Optional[Dict[str, Any]]:
    """Extract clip name, 32-bit hash (+0x68), duration, frame count, and fps from 0x5C RSC8."""
    if len(pay) < 0x90 or pay[:4] != b"RSC8":
        return None
    virt = pay[0x10:]
    h32_hdr = struct.unpack_from("<I", virt, 0x68)[0] if len(virt) >= 0x6C else 0
    is_a2a = b"Auto_Face_A2A" in virt
    anims = list(anim_export.iter_decoded_anims_in_ycd(virt))
    if not anims:
        return None
    a = anims[0]
    raw_name = a["name"]
    wave_name = raw_name.split("/")[-1]
    if wave_name.endswith(".clip"):
        wave_name = wave_name[:-5]
    return {
        "raw_name": raw_name,
        "wave_name": wave_name,
        "hash32_hdr": h32_hdr,
        "joaat_wave": hash_resolver.joaat_lower(wave_name),
        "duration_s": a["duration"],
        "num_frames": a["total_frames"],
        "fps": a["fps"],
        "num_tracks": len(a["tracks"]),
        "is_a2a": is_a2a,
    }


def parse_0xbd_markers(raw: bytes) -> List[Dict[str, Any]]:
    """Parse 16-byte AWC 0xBD marker entries."""
    out = []
    for off in range(0, len(raw) - 15, 16):
        h, fval, u2, u3 = struct.unpack_from("<IfII", raw, off)
        label = "facial_preroll_ms" if h == MARKER_FACIAL_PREROLL_MS else (
            "speech_tier" if h == MARKER_SPEECH_TIER else f"0x{h:08X}"
        )
        out.append({"hash": h, "label": label, "value_f32": fval, "u2": u2, "u3": u3})
    return out


def inspect_speech_awc(
    f,
    awc_off: int,
    stream_limit: int = 20,
    sounds_hashes: Optional[set] = None,
    prd0_map32: Optional[Dict[int, Tuple[int, str]]] = None,
) -> Optional[Dict[str, Any]]:
    f.seek(awc_off)
    hdr = f.read(16)
    if len(hdr) < 16 or hdr[:4] != b"ADAT":
        return None
    _, vf, scnt, hsz = struct.unpack("<4sIII", hdr)
    if (vf & 0xFFFF) != 1 or scnt == 0 or scnt > 65535 or hsz < 16:
        return None
    f.seek(awc_off)
    awc = awc_inspect.parse_awc_header(f.read(hsz), 0)
    if awc is None:
        return None

    has_5c = sum(1 for st in awc["streams"] if 0x5C in st["chunks"])
    if has_5c == 0:
        return None

    records = []
    n_sid_exact = 0
    n_sounds_hit = 0
    n_prd0_hit = 0
    diffs = []
    prerolls = []

    to_inspect = awc["streams"][:stream_limit] if stream_limit > 0 else awc["streams"]
    for st in to_inspect:
        fmt = None
        if 0x76 in st["chunks"]:
            fo, fs = st["chunks"][0x76]
            if fs >= 32:
                f.seek(awc_off + fo)
                fmt = awc_inspect.parse_format_0x76(f.read(32))
        audio_dur = (fmt["samples"] / fmt["sample_rate"]) if (fmt and fmt["sample_rate"]) else 0.0

        facial = None
        if 0x5C in st["chunks"]:
            co, cs = st["chunks"][0x5C]
            f.seek(awc_off + co)
            facial = parse_0x5c_facial_summary(f.read(cs))

        markers = []
        preroll_ms = None
        speech_tier = None
        if 0xBD in st["chunks"]:
            mo, ms = st["chunks"][0xBD]
            f.seek(awc_off + mo)
            markers = parse_0xbd_markers(f.read(ms))
            for mk in markers:
                if mk["hash"] == MARKER_FACIAL_PREROLL_MS:
                    preroll_ms = mk["value_f32"]
                    prerolls.append(preroll_ms)
                elif mk["hash"] == MARKER_SPEECH_TIER:
                    speech_tier = mk["u3"]

        loudness_pts = st["chunks"][0xB2][1] // 8 if 0xB2 in st["chunks"] else 0

        sid_match = False
        stem = ""
        stem_hash = 0
        sounds_hit = False
        prd0_hit = None
        diff_s = None

        if facial:
            sid_match = (facial["joaat_wave"] & 0x1FFFFFFF) == st["stream_id"]
            if sid_match:
                n_sid_exact += 1
            diff_s = facial["duration_s"] - audio_dur
            diffs.append(diff_s)
            wn = facial["wave_name"]
            m = re.match(r"^(.+)_(\d{2})$", wn)
            stem = m.group(1) if m else wn
            stem_hash = hash_resolver.joaat_lower(stem)
            if sounds_hashes and stem_hash in sounds_hashes:
                sounds_hit = True
                n_sounds_hit += 1
            if prd0_map32:
                for cand in (wn, stem, stem.replace("au_", "_", 1)):
                    ch = hash_resolver.joaat_lower(cand)
                    if ch in prd0_map32:
                        toff, txt = prd0_map32[ch]
                        prd0_hit = {"key": cand, "hash": f"0x{ch:08X}", "table_off": f"0x{toff:08X}", "text": txt}
                        n_prd0_hit += 1
                        break

        records.append(
            {
                "index": st["index"],
                "stream_id": f"0x{st['stream_id']:08X}",
                "codec": fmt["codec_name"] if fmt else None,
                "sample_rate": fmt["sample_rate"] if fmt else 0,
                "audio_dur_s": round(audio_dur, 4),
                "facial": {
                    "wave_name": facial["wave_name"],
                    "hash32_hdr": f"0x{facial['hash32_hdr']:08X}",
                    "joaat_wave": f"0x{facial['joaat_wave']:08X}",
                    "sid29_exact": sid_match,
                    "duration_s": round(facial["duration_s"], 4),
                    "num_frames": facial["num_frames"],
                    "fps": round(facial["fps"], 2),
                    "num_tracks": facial["num_tracks"],
                    "is_a2a": facial["is_a2a"],
                }
                if facial
                else None,
                "facial_minus_audio_s": round(diff_s, 4) if diff_s is not None else None,
                "preroll_ms": preroll_ms,
                "speech_tier": speech_tier,
                "loudness_pts": loudness_pts,
                "context_stem": stem,
                "context_hash": f"0x{stem_hash:08X}" if stem_hash else None,
                "in_sounds_common": sounds_hit,
                "prd0_match": prd0_hit,
                "markers": [
                    {"label": mk["label"], "hash": f"0x{mk['hash']:08X}", "val": mk["value_f32"], "u3": mk["u3"]}
                    for mk in markers
                ],
            }
        )

    return {
        "awc_offset": f"0x{awc_off:09X}",
        "flags": f"0x{awc['flags']:04X}",
        "total_streams": len(awc["streams"]),
        "streams_with_0x5c": has_5c,
        "inspected_streams": len(records),
        "sid29_exact_matches": n_sid_exact,
        "sounds_common_context_hits": n_sounds_hit,
        "prd0_direct_hits": n_prd0_hit,
        "mean_facial_minus_audio_s": round(sum(diffs) / len(diffs), 4) if diffs else None,
        "mean_preroll_ms": round(sum(prerolls) / len(prerolls), 1) if prerolls else None,
        "streams": records,
    }


def crosslink_script_psos_to_prd0(
    script_rpf_path: str, prd0_map32: Dict[int, Tuple[int, str]], limit: int = 10
) -> Dict[str, Any]:
    """Cross-link unencrypted script PSOs (PSIN data blocks) against PRD0 text hashes."""
    with open(script_rpf_path, "rb") as f:
        sdata = f.read()
    rpfs = script_inspect.find_rpf9_headers(sdata)
    nested_reports = []
    for idx, (start, _hdr) in enumerate(rpfs[1:]):
        end = rpfs[idx + 2][0] if idx + 2 < len(rpfs) else len(sdata)
        buf = sdata[start:end]
        streams = script_inspect.scan_zlib_streams(buf[:256 * 1024])
        if not streams or streams[0][2][:4] != b"PSIN":
            continue
        psos = script_inspect.reassemble_psos(buf, start)
        psos_with_hit = 0
        total_hits = 0
        unique_hashes = set()
        samples = []
        for p in psos:
            blob = p["data"]
            psin_sz = struct.unpack_from(">I", blob, 4)[0]
            hit_here = False
            for v in struct.unpack_from(f"<{(psin_sz - 8) // 4}I", blob, 8):
                if v in prd0_map32:
                    total_hits += 1
                    unique_hashes.add(v)
                    hit_here = True
                    if len(samples) < limit:
                        toff, txt = prd0_map32[v]
                        samples.append(
                            {
                                "pso_offset": f"0x{p['offset']:08X}",
                                "hash": f"0x{v:08X}",
                                "prd0_table_offset": f"0x{toff:08X}",
                                "text": txt,
                            }
                        )
            if hit_here:
                psos_with_hit += 1
        nested_reports.append(
            {
                "nested_index": idx,
                "offset": f"0x{start:08X}",
                "total_psos": len(psos),
                "psos_with_prd0_hit": psos_with_hit,
                "total_prd0_hits": total_hits,
                "unique_prd0_hashes": len(unique_hashes),
                "samples": samples,
            }
        )
    return {"script_rpf": script_rpf_path, "nested_pso_archives": nested_reports}


def cmd_dialogue_link(args: argparse.Namespace) -> int:
    sounds_hashes = load_sounds_common_hashes(args.audio_config) if args.audio_config else set()
    prd0_map32: Dict[int, Tuple[int, str]] = {}
    prd0_tables = 0
    if args.prd0_rpf:
        exp_off = int(args.prd0_offset, 0) if args.prd0_offset else None
        prd0_map32, _, prd0_tables = load_prd0_index(
            args.prd0_rpf, lang_index=args.prd0_lang_index, explicit_offset=exp_off
        )

    awcs = []
    with open(args.rpf, "rb") as f:
        if args.offset:
            off = int(args.offset, 0)
            res = inspect_speech_awc(f, off, args.streams, sounds_hashes, prd0_map32)
            if res:
                awcs.append(res)
        else:
            fsize = os.path.getsize(args.rpf)
            n_reg = max(1, args.sample_regions)
            for i in range(n_reg):
                base = (int(fsize * (i / float(n_reg))) // 0x1000) * 0x1000
                f.seek(base)
                buf = f.read(2 * 1024 * 1024)
                p = 0
                while True:
                    idx = buf.find(b"ADAT", p)
                    if idx == -1:
                        break
                    p = idx + 4
                    if (base + idx) % 0x1000 != 0:
                        continue
                    res = inspect_speech_awc(f, base + idx, args.streams, sounds_hashes, prd0_map32)
                    if res:
                        awcs.append(res)
                        if args.limit > 0 and len(awcs) >= args.limit:
                            break
                if args.limit > 0 and len(awcs) >= args.limit:
                    break

    script_report = None
    if args.script_rpf and prd0_map32:
        script_report = crosslink_script_psos_to_prd0(args.script_rpf, prd0_map32, limit=args.script_samples)

    out = {
        "rpf": args.rpf,
        "sounds_common_hashes": len(sounds_hashes),
        "prd0_tables_loaded": prd0_tables,
        "prd0_unique_hashes": len(prd0_map32),
        "speech_awcs": awcs,
        "script_prd0_crosslink": script_report,
    }

    if args.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    print(f"Speech AWC Dialogue Cross-Link: {args.rpf}")
    if sounds_hashes:
        print(f"  audio.rpf sounds_common (v0x245) indexed: {len(sounds_hashes):,} 32-bit hashes")
    if prd0_map32:
        print(f"  PRD0 localization indexed ({args.prd0_rpf}): {len(prd0_map32):,} unique hashes across {prd0_tables:,} tables")
    print(f"  Speech AWCs (carrying 0x5C facial RSC8) inspected: {len(awcs)}")

    for a in awcs:
        print(
            f"\n  [AWC @ {a['awc_offset']}] flags={a['flags']}  streams={a['total_streams']} (0x5C={a['streams_with_0x5c']})  "
            f"sid29_exact={a['sid29_exact_matches']}/{a['inspected_streams']}  "
            f"sounds_common={a['sounds_common_context_hits']}  "
            f"mean(facial-audio)={a['mean_facial_minus_audio_s']:+.3f}s  mean_preroll={a['mean_preroll_ms']}ms"
        )
        for st in a["streams"][:10]:
            fac = st["facial"]
            if fac:
                sc = " [sounds_common]" if st["in_sounds_common"] else ""
                pr = f" preroll={st['preroll_ms']:.0f}ms" if st["preroll_ms"] is not None else ""
                tr = f" tier={st['speech_tier']}" if st["speech_tier"] is not None else ""
                sub = f" PRD0={st['prd0_match']['text'][:45]!r}" if st["prd0_match"] else ""
                print(
                    f"    s[{st['index']:3d}] sid={st['stream_id']} (eq29={fac['sid29_exact']})  "
                    f"audio={st['audio_dur_s']:5.3f}s  facial={fac['duration_s']:5.3f}s({fac['num_frames']:3d}f@{fac['fps']:.0f}fps, "
                    f"diff={st['facial_minus_audio_s']:+.3f}s){pr}{tr}  wave={fac['wave_name']}{sc}{sub}"
                )

    if script_report:
        print(f"\nScript PSO <-> PRD0 Localization Cross-Link ({script_report['script_rpf']}):")
        for nr in script_report["nested_pso_archives"]:
            print(
                f"  Nested #{nr['nested_index']} @ {nr['offset']}: {nr['psos_with_prd0_hit']}/{nr['total_psos']} PSOs hit PRD0 "
                f"({nr['total_prd0_hits']:,} total hits, {nr['unique_prd0_hashes']:,} unique strings)"
            )
            for sm in nr["samples"]:
                print(f"    PSO @ {sm['pso_offset']} -> {sm['hash']} (PRD0 @ {sm['prd0_table_offset']}): {sm['text'][:70]!r}")
    return 0


# ---------------------------------------------------------------------------
# ptxFxList (.ypt) Deep Hierarchy Parser
# ---------------------------------------------------------------------------

def parse_ptx_keyframe(buf: bytes, kf_off: int) -> Optional[List[Dict[str, Any]]]:
    """Parse a ptxKeyframe at `kf_off` (+0x00=entries_ptr, +0x08=u16 count, +0x0A=u16 cap)."""
    if kf_off + 12 > len(buf):
        return None
    ptr = packs_inspect.read_rsc_ptr(buf, kf_off)
    cnt, cap = struct.unpack_from("<HH", buf, kf_off + 8)
    if ptr is None or cnt == 0 or cnt > 512 or cnt != cap or ptr + cnt * 32 > len(buf):
        return None
    entries = []
    for i in range(cnt):
        base = ptr + i * 32
        t, inv_dt, _t2, _t3 = struct.unpack_from("<4f", buf, base)
        v0, v1, v2, v3 = struct.unpack_from("<4f", buf, base + 16)
        entries.append(
            {
                "time": round(t, 5),
                "inv_delta_time": round(inv_dt, 5),
                "value": [round(v0, 5), round(v1, 5), round(v2, 5), round(v3, 5)],
            }
        )
    return entries


def parse_ptx_domain(buf: bytes, dom_off: int) -> Optional[Dict[str, Any]]:
    if dom_off is None or dom_off + 0x1A0 > len(buf):
        return None
    dtype, dshape = struct.unpack_from("<II", buf, dom_off + 0x188)
    fver = struct.unpack_from("<f", buf, dom_off + 0x194)[0]
    kfps = []
    for idx, off in enumerate(range(0x10, 0x190, 0x40)):
        h_prop, h_def = struct.unpack_from("<II", buf, dom_off + off + 0x20)
        entries = parse_ptx_keyframe(buf, dom_off + off)
        if entries:
            kfps.append(
                {
                    "slot": idx,
                    "offset": f"+0x{off:03X}",
                    "prop_hash": f"0x{h_prop:08X}",
                    "def_hash": f"0x{h_def:08X}",
                    "count": len(entries),
                    "entries": entries,
                }
            )
    return {
        "offset": f"0x{dom_off:05X}",
        "type_id": dtype,
        "type_name": DOMAIN_TYPE_NAMES.get(dtype, f"Type_{dtype}"),
        "shape_id": dshape,
        "shape_name": DOMAIN_SHAPE_NAMES.get(dshape, f"Shape_{dshape}"),
        "file_version": round(fver, 2),
        "active_keyframes": kfps,
    }


def parse_ptx_emitter_rule(buf: bytes, ep: int, h: int, name: Optional[str]) -> Dict[str, Any]:
    fver = struct.unpack_from("<f", buf, ep + 0x18)[0] if ep + 0x20 <= len(buf) else 0.0
    creation_dom = parse_ptx_domain(buf, packs_inspect.read_rsc_ptr(buf, ep + 0x30))
    target_dom = parse_ptx_domain(buf, packs_inspect.read_rsc_ptr(buf, ep + 0x38))
    kfps = []
    for off in range(0x50, 0x2D0, 0x40):
        if ep + off + 0x28 > len(buf):
            break
        h_prop, h_def = struct.unpack_from("<II", buf, ep + off + 0x20)
        entries = parse_ptx_keyframe(buf, ep + off)
        if entries:
            kfps.append(
                {
                    "offset": f"+0x{off:03X}",
                    "prop_hash": f"0x{h_prop:08X}",
                    "prop_name": EMITTER_KFP_NAMES.get(h_prop, f"0x{h_prop:08X}"),
                    "count": len(entries),
                    "entries": entries,
                }
            )
    return {
        "hash": f"0x{h:08X}",
        "offset": f"0x{ep:05X}",
        "name": name,
        "file_version": round(fver, 2),
        "creation_domain": creation_dom,
        "target_domain": target_dom,
        "active_keyframes": kfps,
    }


def parse_ptx_behaviour(buf: bytes, bp: int) -> Dict[str, Any]:
    """Inspect a ptxBehaviour object, identifying class from embedded KFP hashes and extracting keyframes."""
    kfps = []
    inferred_class = None
    for off in range(0x10, 0x1D0, 0x40):
        if bp + off + 0x28 > len(buf):
            break
        h_prop, h_def = struct.unpack_from("<II", buf, bp + off + 0x20)
        if h_prop != 0 and h_prop == h_def and h_prop in BEHAVIOUR_KFP_NAMES:
            inferred_class = BEHAVIOUR_KFP_NAMES[h_prop].split(":")[0]
        entries = parse_ptx_keyframe(buf, bp + off)
        if entries:
            pname = BEHAVIOUR_KFP_NAMES.get(h_prop, f"0x{h_prop:08X}")
            if inferred_class is None and h_prop in BEHAVIOUR_KFP_NAMES:
                inferred_class = pname.split(":")[0]
            kfps.append(
                {
                    "offset": f"+0x{off:03X}",
                    "prop_hash": f"0x{h_prop:08X}",
                    "prop_name": pname,
                    "count": len(entries),
                    "entries": entries,
                }
            )
    return {
        "offset": f"0x{bp:05X}",
        "class_name": inferred_class or "ptxBehaviour_unknown",
        "active_keyframes": kfps,
    }


def parse_ptx_particle_rule(buf: bytes, pp: int, h: int) -> Dict[str, Any]:
    name = packs_inspect.read_cstr(buf, packs_inspect.read_rsc_ptr(buf, pp + 0x178), max_len=128)
    render_flags = struct.unpack_from("<I", buf, pp + 0x174)[0] if pp + 0x178 <= len(buf) else 0
    state_word = struct.unpack_from("<I", buf, pp + 0x180)[0] if pp + 0x184 <= len(buf) else 0

    behaviours = []
    ba = packs_inspect.read_rsc_ptr(buf, pp + 0x188)
    bc, _ = struct.unpack_from("<HH", buf, pp + 0x190) if pp + 0x194 <= len(buf) else (0, 0)
    if ba and bc < 64 and ba + bc * 8 <= len(buf):
        for i in range(bc):
            bp = packs_inspect.read_rsc_ptr(buf, ba + i * 8)
            if bp is not None:
                behaviours.append(parse_ptx_behaviour(buf, bp))

    shader_vars = []
    va = packs_inspect.read_rsc_ptr(buf, pp + 0x370)
    vc, _ = struct.unpack_from("<HH", buf, pp + 0x378) if pp + 0x37C <= len(buf) else (0, 0)
    if va and vc < 64 and va + vc * 8 <= len(buf):
        for i in range(vc):
            vh, vv = struct.unpack_from("<II", buf, va + i * 8)
            shader_vars.append({"var_hash": f"0x{vh:08X}", "value_hash": f"0x{vv:08X}"})

    kf_tex = None
    tp = packs_inspect.read_rsc_ptr(buf, pp + 0x388)
    if tp and tp + 0x40 <= len(buf):
        phys_ptr = struct.unpack_from("<Q", buf, tp + 0x18)[0]
        w, h_px, depth, mips = struct.unpack_from("<HHBB", buf, tp + 0x38)
        fmt_b = buf[tp + 0x3F]
        kf_tex = {
            "offset": f"0x{tp:05X}",
            "phys_ptr": f"0x{phys_ptr:08X}",
            "width": w,
            "height": h_px,
            "depth": depth,
            "mips": mips,
            "format_byte": f"0x{fmt_b:02X}",
        }

    return {
        "hash": f"0x{h:08X}",
        "offset": f"0x{pp:05X}",
        "name": name,
        "render_flags": f"0x{render_flags:08X}",
        "state_word": f"0x{state_word:08X}",
        "behaviours": behaviours,
        "shader_vars": shader_vars,
        "keyframe_texture": kf_tex,
    }


def parse_ptx_effect_rule(
    buf: bytes, ep: int, h: int, name: Optional[str], emitter_by_off: Dict[int, str], particle_by_off: Dict[int, str]
) -> Dict[str, Any]:
    fver = struct.unpack_from("<f", buf, ep + 0x18)[0] if ep + 0x20 <= len(buf) else 0.0
    ev_arr = packs_inspect.read_rsc_ptr(buf, ep + 0x38)
    ev_cnt, _ev_cap = struct.unpack_from("<HH", buf, ep + 0x40) if ep + 0x44 <= len(buf) else (0, 0)
    num_loops = struct.unpack_from("<i", buf, ep + 0x50)[0] if ep + 0x54 <= len(buf) else 0

    pre_upd, pre_upd_int, dur_min, dur_max, rate_min, rate_max = (
        struct.unpack_from("<6f", buf, ep + 0x70) if ep + 0x88 <= len(buf) else (0.0,) * 6
    )
    cx, cy, cz, _c3, c_rad, rmin, rmax, lmin, lmax, _b4, max_ang = (
        struct.unpack_from("<11f", buf, ep + 0x90) if ep + 0xBC <= len(buf) else (0.0,) * 11
    )

    # Evolution list names at +0x48
    evos = []
    evo_p = packs_inspect.read_rsc_ptr(buf, ep + 0x48)
    if evo_p and evo_p + 12 <= len(buf):
        ea = packs_inspect.read_rsc_ptr(buf, evo_p)
        ec, _ = struct.unpack_from("<HH", buf, evo_p + 8)
        if ea and ec < 32 and ea + ec * 8 <= len(buf):
            for i in range(ec):
                # evolution struct has name ptr at +0x00 or inline
                en_p = packs_inspect.read_rsc_ptr(buf, ea + i * 8)
                s = packs_inspect.read_cstr(buf, en_p, max_len=64) if en_p else None
                if s:
                    evos.append(s)

    events = []
    if ev_arr and ev_cnt < 256 and ev_arr + ev_cnt * 8 <= len(buf):
        for i in range(ev_cnt):
            p = packs_inspect.read_rsc_ptr(buf, ev_arr + i * 8)
            if p is None or p + 0x88 > len(buf):
                continue
            ev_idx = struct.unpack_from("<I", buf, p + 0x08)[0]
            start_r, end_r, play_r = struct.unpack_from("<3f", buf, p + 0x10)
            emt_nm = packs_inspect.read_cstr(buf, packs_inspect.read_rsc_ptr(buf, p + 0x40), max_len=128)
            ptx_nm = packs_inspect.read_cstr(buf, packs_inspect.read_rsc_ptr(buf, p + 0x48), max_len=128)
            emt_ptr = packs_inspect.read_rsc_ptr(buf, p + 0x50)
            ptx_ptr = packs_inspect.read_rsc_ptr(buf, p + 0x58)
            events.append(
                {
                    "index": ev_idx,
                    "offset": f"0x{p:05X}",
                    "start_ratio": round(start_r, 4),
                    "end_ratio": round(end_r, 4),
                    "playback_rate": round(play_r, 4),
                    "emitter_name": emt_nm or emitter_by_off.get(emt_ptr or -1),
                    "particle_name": ptx_nm or particle_by_off.get(ptx_ptr or -1),
                    "emitter_ptr": f"0x{emt_ptr:05X}" if emt_ptr is not None else None,
                    "particle_ptr": f"0x{ptx_ptr:05X}" if ptx_ptr is not None else None,
                }
            )

    return {
        "hash": f"0x{h:08X}",
        "offset": f"0x{ep:05X}",
        "name": name,
        "file_version": round(fver, 2),
        "num_loops": num_loops,
        "pre_update_time": round(pre_upd, 4),
        "pre_update_interval": round(pre_upd_int, 4),
        "duration_min": round(dur_min, 4),
        "duration_max": round(dur_max, 4),
        "playback_rate_min": round(rate_min, 4),
        "playback_rate_max": round(rate_max, 4),
        "cull_sphere_offset": [round(cx, 3), round(cy, 3), round(cz, 3)],
        "cull_sphere_radius": round(c_rad, 3),
        "render_dist_min": round(rmin, 2),
        "render_dist_max": round(rmax, 2),
        "lod_evo_dist_min": round(lmin, 2),
        "lod_evo_dist_max": round(lmax, 2),
        "max_angle": round(max_ang, 2),
        "evolutions": evos,
        "events": events,
    }


def parse_ptx_fxlist_deep(buf: bytes) -> Optional[Dict[str, Any]]:
    base = packs_inspect.parse_ptx_fxlist(buf)
    if base is None:
        return None

    # Asset/texture hash pair table at +0x20
    asset_refs = []
    p20 = packs_inspect.read_rsc_ptr(buf, 0x20)
    if p20 and p20 + 0x14 <= len(buf):
        p_arr = packs_inspect.read_rsc_ptr(buf, p20 + 0x08)
        cnt, _ = struct.unpack_from("<HH", buf, p20 + 0x10)
        if p_arr and cnt < 4096 and p_arr + cnt * 16 <= len(buf):
            for i in range(cnt):
                _u0, _u1, h_asset, h_dict = struct.unpack_from("<4I", buf, p_arr + i * 16)
                asset_refs.append({"asset_hash": f"0x{h_asset:08X}", "dict_hash": f"0x{h_dict:08X}"})

    emitters = [parse_ptx_emitter_rule(buf, ep, h, nm) for h, ep, nm in base["emitters"] if ep is not None]
    particles = [parse_ptx_particle_rule(buf, pp, h) for h, pp, _ in base["particles"] if pp is not None]
    emitter_by_off = {int(e["offset"], 16): e["name"] for e in emitters if e["name"]}
    particle_by_off = {int(p["offset"], 16): p["name"] for p in particles if p["name"]}
    effects = [
        parse_ptx_effect_rule(buf, ep, h, nm, emitter_by_off, particle_by_off)
        for h, ep, nm in base["effects"]
        if ep is not None
    ]

    return {
        "name": base["name"],
        "size_bytes": base["size"],
        "asset_ref_count": len(asset_refs),
        "asset_refs": asset_refs,
        "effects": effects,
        "emitters": emitters,
        "particles": particles,
    }


def iter_fxlists_in_rpf(rpf_path: str, start_off: int = 0, max_mb: int = 32):
    fsize = os.path.getsize(rpf_path)
    scan_len = min(max_mb * 1024 * 1024, fsize - start_off) if max_mb > 0 else (fsize - start_off)
    chunk_sz = 32 * 1024 * 1024
    with open(rpf_path, "rb") as f:
        off = start_off
        end = start_off + scan_len
        while off < end:
            read_len = min(chunk_sz, end - off)
            f.seek(off)
            data = f.read(read_len)
            if not data:
                break
            first_4k = (4096 - (off % 4096)) % 4096
            for rel in range(first_4k, len(data) - 32, 4096):
                if data[rel : rel + 16] != b"\x00" * 16 or data[rel + 16 : rel + 18] != b"\x78\xda":
                    continue
                try:
                    buf, _ = packs_inspect.reassemble_paged_zlib(data, rel + 16, max_read=524288, page_size=65536)
                except Exception:
                    continue
                fx = parse_ptx_fxlist_deep(buf)
                if fx is not None:
                    fx["offset"] = f"0x{off + rel:08X}"
                    yield fx
            off += read_len


def cmd_ptfx_inspect(args: argparse.Namespace) -> int:
    target = None
    if args.offset:
        off = int(args.offset, 0)
        with open(args.rpf, "rb") as f:
            f.seek(off)
            raw = f.read(1024 * 1024)
        if raw[:16] != b"\x00" * 16 or raw[16:18] != b"\x78\xda":
            print(f"ERROR: No 16B-zero + 78DA resource at 0x{off:X} in {args.rpf}", file=sys.stderr)
            return 1
        buf, _ = packs_inspect.reassemble_paged_zlib(raw, 16, max_read=1024 * 1024, page_size=65536)
        target = parse_ptx_fxlist_deep(buf)
        if target:
            target["offset"] = f"0x{off:08X}"
    else:
        scan_off = int(args.scan_offset, 0)
        for fx in iter_fxlists_in_rpf(args.rpf, start_off=scan_off, max_mb=args.max_mb):
            if not args.name or args.name.lower() in fx["name"].lower():
                target = fx
                break

    if target is None:
        print("ERROR: No matching ptxFxList (.ypt) resource found.", file=sys.stderr)
        return 1

    if args.effect:
        target["effects"] = [e for e in target["effects"] if e["name"] and args.effect.lower() in e["name"].lower()]

    if args.json:
        print(json.dumps(target, indent=2))
        return 0

    print(
        f"=== ptxFxList '{target['name']}' @ {target['offset']} ({target['size_bytes']:,} B) ===\n"
        f"  Effects={len(target['effects'])}  Emitters={len(target['emitters'])}  "
        f"Particles={len(target['particles'])}  AssetRefs(+0x20)={target['asset_ref_count']}"
    )

    emt_by_ptr = {e["offset"]: e for e in target["emitters"]}
    ptx_by_ptr = {p["offset"]: p for p in target["particles"]}

    for eff in target["effects"]:
        print(
            f"\n  [EffectRule] {eff['name']} ({eff['hash']} @ {eff['offset']})  ver={eff['file_version']}  "
            f"loops={eff['num_loops']}  dur=[{eff['duration_min']}, {eff['duration_max']}]s  "
            f"rate=[{eff['playback_rate_min']}, {eff['playback_rate_max']}]"
        )
        print(
            f"    CullSphere: offset={eff['cull_sphere_offset']} radius={eff['cull_sphere_radius']}m  "
            f"RenderDist=[{eff['render_dist_min']}, {eff['render_dist_max']}]m  "
            f"LodEvoDist=[{eff['lod_evo_dist_min']}, {eff['lod_evo_dist_max']}]m"
        )
        for ev in eff["events"]:
            print(
                f"    Event[{ev['index']}] @ {ev['offset']}: t=[{ev['start_ratio']}, {ev['end_ratio']}] rate={ev['playback_rate']}  "
                f"emitter={ev['emitter_name']} ({ev['emitter_ptr']})  particle={ev['particle_name']} ({ev['particle_ptr']})"
            )
            eobj = emt_by_ptr.get(ev["emitter_ptr"] or "")
            if eobj:
                cd = eobj["creation_domain"]
                td = eobj["target_domain"]
                cd_s = f"{cd['shape_name']}({len(cd['active_keyframes'])}kf)" if cd else "None"
                td_s = f"{td['shape_name']}({len(td['active_keyframes'])}kf)" if td else "None"
                print(
                    f"      EmitterRule v{eobj['file_version']}: CreationDomain={cd_s}  TargetDomain={td_s}  "
                    f"ActiveKFPs={len(eobj['active_keyframes'])}"
                )
                if args.show_keyframes:
                    for kf in eobj["active_keyframes"]:
                        pts = ", ".join(f"t={pt['time']}->{pt['value'][:2]}" for pt in kf["entries"][:4])
                        print(f"        KFP {kf['prop_name']} ({kf['count']} pts): {pts}")
            pobj = ptx_by_ptr.get(ev["particle_ptr"] or "")
            if pobj:
                bnames = [b["class_name"] for b in pobj["behaviours"]]
                nz_vars = [v for v in pobj["shader_vars"] if v["value_hash"] != "0x00000000"]
                kt = pobj["keyframe_texture"]
                kt_s = f"{kt['width']}x{kt['height']} fmt={kt['format_byte']} phys={kt['phys_ptr']}" if kt else "None"
                print(
                    f"      ParticleRule: flags={pobj['render_flags']} state={pobj['state_word']}  "
                    f"behaviours({len(bnames)})={bnames}  texRefs={len(nz_vars)}/{len(pobj['shader_vars'])}  kfTex={kt_s}"
                )
                if args.show_keyframes:
                    for b in pobj["behaviours"]:
                        for kf in b["active_keyframes"]:
                            pts = ", ".join(f"t={pt['time']}->{pt['value'][:2]}" for pt in kf["entries"][:3])
                            print(f"        BehKFP {kf['prop_name']} ({kf['count']} pts): {pts}")
    return 0


def cmd_ptfx_scan(args: argparse.Namespace) -> int:
    start_off = int(args.offset, 0)
    rows = []
    tot = Counter()
    dom_shapes: Counter = Counter()
    beh_classes: Counter = Counter()
    max_kf_pts = 0

    for fx in iter_fxlists_in_rpf(args.rpf, start_off=start_off, max_mb=args.max_mb):
        n_ev = sum(len(e["events"]) for e in fx["effects"])
        n_beh = sum(len(p["behaviours"]) for p in fx["particles"])
        n_kf_e = sum(len(e["active_keyframes"]) for e in fx["emitters"])
        n_kf_d = 0
        for e in fx["emitters"]:
            for kf in e["active_keyframes"]:
                max_kf_pts = max(max_kf_pts, kf["count"])
            for dom in (e["creation_domain"], e["target_domain"]):
                if dom:
                    dom_shapes[f"{dom['type_name']}:{dom['shape_name']}"] += 1
                    n_kf_d += len(dom["active_keyframes"])
                    for kf in dom["active_keyframes"]:
                        max_kf_pts = max(max_kf_pts, kf["count"])
        n_kf_b = 0
        n_tex = 0
        for p in fx["particles"]:
            for b in p["behaviours"]:
                beh_classes[b["class_name"]] += 1
                n_kf_b += len(b["active_keyframes"])
                for kf in b["active_keyframes"]:
                    max_kf_pts = max(max_kf_pts, kf["count"])
            n_tex += sum(1 for v in p["shader_vars"] if v["value_hash"] != "0x00000000")

        tot["fxlists"] += 1
        tot["effects"] += len(fx["effects"])
        tot["events"] += n_ev
        tot["emitters"] += len(fx["emitters"])
        tot["particles"] += len(fx["particles"])
        tot["behaviours"] += n_beh
        tot["kf_emitter"] += n_kf_e
        tot["kf_domain"] += n_kf_d
        tot["kf_behaviour"] += n_kf_b
        tot["shader_tex_refs"] += n_tex
        tot["asset_refs_p20"] += fx["asset_ref_count"]

        rows.append(
            {
                "offset": fx["offset"],
                "name": fx["name"],
                "size": fx["size_bytes"],
                "effects": len(fx["effects"]),
                "events": n_ev,
                "emitters": len(fx["emitters"]),
                "particles": len(fx["particles"]),
                "behaviours": n_beh,
                "keyframes": n_kf_e + n_kf_d + n_kf_b,
                "shader_tex_refs": n_tex,
            }
        )
        if args.limit > 0 and len(rows) >= args.limit:
            break

    report = {
        "rpf": args.rpf,
        "start_offset": f"0x{start_off:08X}",
        "totals": dict(tot),
        "max_keyframe_entries": max_kf_pts,
        "domain_shapes": dict(dom_shapes.most_common()),
        "behaviour_classes_top15": dict(beh_classes.most_common(15)),
        "fxlists": rows,
    }
    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print(f"PTFX (.ypt) Scan: {args.rpf} (start=0x{start_off:08X}, max_mb={args.max_mb})")
    print(
        f"  Total: {tot['fxlists']} fxlists | effects={tot['effects']:,}  events={tot['events']:,}  "
        f"emitters={tot['emitters']:,}  particles={tot['particles']:,}  behaviours={tot['behaviours']:,}"
    )
    print(
        f"  Active Keyframes: {tot['kf_emitter']+tot['kf_domain']+tot['kf_behaviour']:,} "
        f"(emitter={tot['kf_emitter']:,}, domain={tot['kf_domain']:,}, behaviour={tot['kf_behaviour']:,}, max_pts={max_kf_pts})"
    )
    print(f"  Shader/Texture Refs (PR+0x370 non-zero): {tot['shader_tex_refs']:,}  |  FxList+0x20 AssetRefs: {tot['asset_refs_p20']:,}")
    print(f"  Domain Shapes: {dict(dom_shapes.most_common())}")
    print(f"  Top Behaviour Classes: {dict(beh_classes.most_common(10))}")
    for r in rows[:20]:
        print(
            f"    @ {r['offset']}  {r['name']:<26s} {r['size']:8,d}B  eff={r['effects']:3d} ev={r['events']:3d} "
            f"emt={r['emitters']:3d} ptx={r['particles']:3d} kf={r['keyframes']:5d} tex={r['shader_tex_refs']:4d}"
        )
    if len(rows) > 20:
        print(f"    ... ({len(rows) - 20} more fxlists)")
    return 0


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def resolve_paths(args: argparse.Namespace) -> None:
    """Fill an omitted archive positional with <game-dir>\\<default for the subcommand>.

    dialogue-link --audio-config / --prd0-rpf / --script-rpf: a bare flag means
    <game-dir>\\audio.rpf / data.rpf / script.rpf; a relative name that only exists
    under the game dir (e.g. `data.rpf`) resolves there; omitted stays "" (off).
    """
    gd = args.game_dir
    args.rpf = gta6_paths.resolve_archive(args.rpf, gd, DEFAULT_ARCHIVES[args.cmd])
    for attr, rel in CROSS_LINK_DEFAULTS.items():
        val = getattr(args, attr, "")
        if val:
            setattr(args, attr, gta6_paths.resolve_archive(None if val == _BARE else val, gd, rel))


def main() -> int:
    ap = argparse.ArgumentParser(
        description="RAGE 9 (GTA VI) Speech/Dialogue Cross-Linker & ptxFxList (.ypt) Deep Inspector."
    )
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_dl = sub.add_parser("dialogue-link", help="Inspect speech AWCs (Opus + 0x5C facial + 0xBD markers) and cross-link PRD0/script")
    p_dl.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["dialogue-link"], "audio.rpf or story000.rpf"))
    p_dl.add_argument("--offset", default="", help="Inspect a single AWC at this hex/dec offset")
    p_dl.add_argument("--sample-regions", type=int, default=12, help="Sample N regions when --offset is omitted")
    p_dl.add_argument("--limit", type=int, default=5, help="Max speech AWCs to inspect in scan mode")
    p_dl.add_argument("--streams", type=int, default=20, help="Max streams per AWC to inspect (0 = all)")
    p_dl.add_argument("--audio-config", nargs="?", const=_BARE, default="", metavar="AUDIO_RPF",
                      help="Optional path to audio.rpf to cross-link sounds_common (v0x245) "
                           "(bare flag: <game-dir>\\audio.rpf)")
    p_dl.add_argument("--prd0-rpf", nargs="?", const=_BARE, default="", metavar="RPF",
                      help="Optional path to data.rpf or story000.rpf for PRD0 subtitle lookup "
                           "(bare flag: <game-dir>\\data.rpf)")
    p_dl.add_argument("--prd0-lang-index", type=int, default=0, help="PRD0 language index (0 = american)")
    p_dl.add_argument("--prd0-offset", default="", help="Optional explicit offset of PRD0 language RPF (e.g. 0x3578A8000)")
    p_dl.add_argument("--script-rpf", nargs="?", const=_BARE, default="", metavar="RPF",
                      help="Optional path to script.rpf or story000_script.rpf for PSO<->PRD0 cross-link "
                           "(bare flag: <game-dir>\\script.rpf)")
    p_dl.add_argument("--script-samples", type=int, default=10, help="Max script PSO<->PRD0 sample matches to print")
    p_dl.add_argument("--json", action="store_true", help="Output JSON")
    gta6_paths.add_game_dir_arg(p_dl, suppress=True)

    p_pi = sub.add_parser("ptfx-inspect", help="Dump full ptxFxList (.ypt) hierarchy (EffectRule -> Events -> EmitterRule -> ParticleRule -> Keyframes)")
    p_pi.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["ptfx-inspect"], "RPF9 archive (e.g. data.rpf, core_restofworld.rpf)"))
    p_pi.add_argument("--offset", default="", help="Exact offset of .ypt resource (e.g. 0xB13000)")
    p_pi.add_argument("--scan-offset", default="0xB07000", help="Start offset when searching by --name")
    p_pi.add_argument("--max-mb", type=int, default=16, help="Max MB to scan when searching by --name")
    p_pi.add_argument("--name", default="", help="FxList name substring to match")
    p_pi.add_argument("--effect", default="", help="Filter effects by substring")
    p_pi.add_argument("--show-keyframes", action="store_true", help="Print decoded keyframe curve points")
    p_pi.add_argument("--json", action="store_true", help="Output JSON")
    gta6_paths.add_game_dir_arg(p_pi, suppress=True)

    p_ps = sub.add_parser("ptfx-scan", help="Survey .ypt (ptxFxList) resources across an RPF9 archive")
    p_ps.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["ptfx-scan"], "RPF9 archive (e.g. data.rpf, core_restofworld.rpf)"))
    p_ps.add_argument("--offset", default="0", help="Start scan offset (e.g. 0xB07000 for data.rpf fxlists.rpf)")
    p_ps.add_argument("--max-mb", type=int, default=16, help="Max MB to scan (0 = to EOF)")
    p_ps.add_argument("--limit", type=int, default=0, help="Max fxlists to return (0 = unlimited)")
    p_ps.add_argument("--json", action="store_true", help="Output JSON")
    gta6_paths.add_game_dir_arg(p_ps, suppress=True)

    args = ap.parse_args()
    resolve_paths(args)
    if args.cmd == "dialogue-link":
        return cmd_dialogue_link(args)
    if args.cmd == "ptfx-inspect":
        return cmd_ptfx_inspect(args)
    if args.cmd == "ptfx-scan":
        return cmd_ptfx_scan(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
