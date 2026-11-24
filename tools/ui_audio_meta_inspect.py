#!/usr/bin/env python3
"""
GTA VI (Xbox Series X|S / RAGE 9) UI, Scaleform, Script Graph & Audio Metadata Inspector.

Read-only empirical analysis tool covering Track 4:
  1. ui-scan        : ScaleformStore / platform:/data/ui/loose / RBF0 (fwui) / UI PSOs
                      across data.rpf, common.rpf, textures.rpf, and game_scarlett_master.exe .rdata.
  2. scaleform-scan : All 87 Scaleform GFx v42 (GFX\\x2A) movies & 75 companion RSC8 .ytd
                      texture dictionaries in data.rpf Nested #30-#36.
  3. script-graph   : Deep forest & hash resolution of script.rpf's 2.70 MB Binary Object Graph
                      (30,683 objects, 483 roots, 30,200 0x71717171 edges) + 3,321 Script PSOs.
  4. audio-meta     : All 16 unencrypted metadata blobs in audio.rpf Nested #0 (4 manifests +
                      12 RAGE 9 .dat containers), deep sounds_common (.dat166) type_id 1..48 vs
                      49..77 breakdown, and cross-reference to the 49 aud*Sound .rdata classes.

Zero external dependencies (Python 3 standard library + sibling repo tools).
Strictly read-only asset/metadata inspection. No DRM/key extraction or disassembly.
"""

from __future__ import annotations

import argparse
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

import exe_inspect  # noqa: E402
import hash_resolver  # noqa: E402
import pso_decode  # noqa: E402
import script_inspect  # noqa: E402
import gta6_paths  # noqa: E402

# Default archive (relative to --game-dir) per positional / optional input.
DATA_REL = "data.rpf"
SCRIPT_REL = "script.rpf"
AUDIO_REL = "audio.rpf"
COMMON_REL = "common.rpf"
TEXTURES_REL = "textures.rpf"
EXE_REL = "game_scarlett_master.exe"
STORY_SCRIPT_REL = os.path.join("pack", "story000", "story000_script.rpf")


Z16 = b"\x00" * 16

SCALEFORM_NESTED_LABELS: Dict[int, str] = {
    30: "decorations",
    31: "fontlib",
    32: "general",
    33: "loading_screens",
    34: "platform_xbsx",
    35: "startup",
    36: "vehicle_instruments",
}

AUDIO_NESTED0_LABELS: Dict[int, Tuple[str, str]] = {
    0x00005000: ("audioconfig", "Base:audioconfig:AudioConfig (.dat26)"),
    0x00007000: ("waveslots_list", "Plaintext wave-slot names"),
    0x00008000: ("audioconfig_common", "BaseCommon:audioconfig_common:AudioConfig (.dat26)"),
    0x0002E000: ("audioconfig_keys", "Plaintext audio config key table"),
    0x00035000: ("categories_common", "BaseCommon:categories_common:Categories (.dat41)"),
    0x00036000: ("basecommon_manifest", "Plaintext BaseCommon metadata manifest"),
    0x00037000: ("curves_common", "BaseCommon:curves_common:Curves (.dat25)"),
    0x00060000: ("dynamix_common", "BaseCommon:dynamix_common:DynamicMixer (.dat61)"),
    0x00098000: ("game_common", "BaseCommon:game_common:GameObjects (.dat581)"),
    0x0074E000: ("music_common", "BaseCommon:music_common:Music (.dat86)"),
    0x00AAB000: ("optamp_common", "OptimisedCommon:optamp_common:ModularSynth (.dat20)"),
    0x00B01000: ("audio_packs", "Plaintext list of 102 audio packs"),
    0x00B02000: ("sounds_common", "BaseCommon:sounds_common:Sounds (.dat166)"),
    0x01089000: ("speech2_common", "BaseCommon:speech2_common:Speech (.dat18)"),
    0x011E3000: ("speechanimal_common", "SpeechAnimalCommon:speechanimal_common:Speech (.dat18)"),
    0x011E4000: ("speechsfx_common", "SpeechSFXCommon/Scanner:Speech (.dat18)"),
}


# ---------------------------------------------------------------------------
# Bounded-memory file view (local chunked reader; no whole-file reads)
# ---------------------------------------------------------------------------

class ChunkedFile:
    """Read-only, bytes-like view of a file that keeps one bounded read window in memory.

    Supports the subset of the ``bytes`` API the scanners below use: ``len()``, ``[a:b]``
    slicing (step 1), ``[i]`` indexing and ``find(sub, start, end)``. ``find`` scans window
    by window and carries ``len(sub) - 1`` bytes of overlap across each window border, so a
    match that straddles a border is still found; results equal ``bytes.find`` on the whole
    file. Memory is bounded by ``window`` plus whatever slices the caller asks for.
    """

    DEFAULT_WINDOW = 8 << 20  # 8 MiB

    def __init__(self, path: str, window: int = DEFAULT_WINDOW) -> None:
        self._f = open(path, "rb")
        self._size = os.fstat(self._f.fileno()).st_size
        self._window = max(1, int(window))
        self._wstart = 0
        self._wbuf = b""

    def close(self) -> None:
        self._f.close()
        self._wbuf = b""

    def __enter__(self) -> "ChunkedFile":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def __len__(self) -> int:
        return self._size

    def _pread(self, off: int, n: int) -> bytes:
        self._f.seek(off)
        return self._f.read(n)

    def _load(self, off: int, need: int = 0) -> None:
        self._wstart = off
        self._wbuf = self._pread(off, max(self._window, need))

    def _get(self, a: int, b: int) -> bytes:
        if b <= a:
            return b""
        ws = self._wstart
        if ws <= a and b <= ws + len(self._wbuf):
            return self._wbuf[a - ws : b - ws]
        if b - a > self._window:  # larger than the window: read it directly, don't cache
            return self._pread(a, b - a)
        self._load(a)
        return self._wbuf[: b - a]

    def __getitem__(self, key):
        if isinstance(key, slice):
            a, b, step = key.indices(self._size)
            if step != 1:
                raise ValueError("ChunkedFile slices must have step 1")
            return self._get(a, max(a, b))
        i = key + self._size if key < 0 else key
        if not 0 <= i < self._size:
            raise IndexError("ChunkedFile index out of range")
        return self._get(i, i + 1)[0]

    def find(self, sub: bytes, start: Optional[int] = 0, end: Optional[int] = None) -> int:
        n = self._size
        a, b, _ = slice(start, end).indices(n)
        m = len(sub)
        if m == 0:
            return a if a <= b else -1
        pos = a
        while pos + m <= b:
            ws = self._wstart
            if not (ws <= pos and pos + m <= ws + len(self._wbuf)):
                self._load(pos, m)
                ws = pos
            lim = min(b, ws + len(self._wbuf))
            i = self._wbuf.find(sub, pos - ws, lim - ws)
            if i != -1:
                return ws + i
            if lim >= b:
                return -1
            pos = lim - m + 1  # overlap: a match may start in the last m-1 bytes of this window
        return -1


def iter_zlib_streams(buf, start: int = 0, end: Optional[int] = None):
    """Yield (rel_off, comp_size, decompressed) for each valid zlib stream in buf[start:end].

    Same scan as ``script_inspect.scan_zlib_streams(buf[start:end])`` (256 KB decode window
    clipped at ``end``), but works on a ``ChunkedFile`` and yields lazily instead of holding
    every decompressed stream in memory.
    """
    if end is None:
        end = len(buf)
    pos = start
    while pos < end:
        idx = buf.find(b"\x78\xda", pos, end)
        if idx == -1:
            break
        try:
            d = zlib.decompressobj()
            window = buf[idx : min(end, idx + 262144)]
            out = d.decompress(window)
            consumed = len(window) - len(d.unused_data)
            if d.eof and len(out) > 0:
                yield idx - start, consumed, out
                pos = idx + consumed
                continue
        except Exception:
            pass
        pos = idx + 2


def first_zlib_stream(buf, start: int = 0, end: Optional[int] = None):
    """First item of ``iter_zlib_streams`` (or None) without decoding the rest of the slice."""
    return next(iter_zlib_streams(buf, start, end), None)


def count_psin_starts(buf, start: int, end: int, keep: int) -> Tuple[int, int]:
    """Count PSIN-led zlib streams (= PSO files) in buf[start:end].

    Returns (total, cut): ``script_inspect.reassemble_psos(buf[start:cut], start)`` yields
    exactly the first ``min(total, keep)`` PSOs that ``reassemble_psos(buf[start:end])`` would,
    because each PSO ends where the next PSIN stream begins.
    """
    total = 0
    cut = end
    keep = max(0, keep)
    for rel, _csz, out in iter_zlib_streams(buf, start, end):
        if out[:4] == b"PSIN":
            total += 1
            if total == keep + 1:
                cut = start + rel
    return total, cut


# ---------------------------------------------------------------------------
# Shared RPF9 & Zlib Chunk Reassembly Helpers
# ---------------------------------------------------------------------------

def find_rpf9_headers(data) -> List[Tuple[int, Tuple[int, ...]]]:
    """All 4 KB-aligned ``9FPR`` headers in ``data`` (``bytes`` or ``ChunkedFile``)."""
    out: List[Tuple[int, Tuple[int, ...]]] = []
    pos = 0
    n = len(data)
    while True:
        idx = data.find(b"9FPR", pos)
        if idx == -1:
            break
        if idx % 0x1000 == 0 and idx + 0x40 <= n:
            out.append((idx, struct.unpack("<12I", data[idx : idx + 0x30])))
        pos = idx + 4
    return out


def rpf9_payload_start(start: int, hdr: Tuple[int, ...]) -> int:
    return start + ((hdr[1] + 0xFFF) & ~0xFFF)


def reassemble_chunked_zlib_slice(raw: bytes) -> Tuple[bytes, int, int]:
    """
    Reassemble a single 64 KB-chunked zlib payload (handling intermediate raw
    uncompressed 64 KB chunks) from a bounded slice `raw`.
    Returns (decompressed_bytes, zlib_chunks, raw_chunks).
    """
    pos = 0
    n = len(raw)
    parts: List[bytes] = []
    prev_end: Optional[int] = None
    z_cnt = 0
    r_cnt = 0
    while pos < n:
        z = raw.find(b"\x78\xda", pos)
        if z == -1:
            break
        try:
            d = zlib.decompressobj()
            win = raw[z : min(n, z + 262144)]
            out = d.decompress(win)
            if d.eof and out:
                comp = len(win) - len(d.unused_data)
                if prev_end is not None:
                    ap = (prev_end + 15) & ~15
                    gap = z - ap
                    if gap > 0 and gap % 0x10000 == 0:
                        parts.append(raw[ap:z])
                        r_cnt += gap // 0x10000
                parts.append(out)
                z_cnt += 1
                prev_end = z + comp
                pos = z + comp
                if len(out) < 65536:
                    break
                continue
        except Exception:
            pass
        pos = z + 2
    return b"".join(parts), z_cnt, r_cnt


def extract_exe_ui_audio_strings(exe_path: str) -> Dict[str, List[str]]:
    """Extract UI loose paths, Scaleform/GFx refs, audio metadata paths, and aud*Sound classes from .rdata."""
    img = exe_inspect.Pe64Image(exe_path)
    rdata = img.get_section_bytes(".rdata")
    sec = img.get_section(".rdata")
    vbase = sec.vaddr if sec else 0

    strs = [m.decode("ascii") for m in re.findall(rb"[\x20-\x7e]{4,200}", rdata)]
    ui_loose = sorted(set(s for s in strs if "platform:/data/ui/loose/" in s))
    scaleform = sorted(
        set(
            s
            for s in strs
            if "scaleform" in s.lower() or ".gfx" in s.lower() or ".swf" in s.lower() or "gfxfontlib" in s.lower()
        )
    )
    audio_paths = sorted(
        set(
            s
            for s in strs
            if "metadatapaths_" in s.lower() or "speechevents" in s.lower() or "sounds_common" in s.lower()
        )
    )

    aud_sounds_ordered: List[str] = []
    for m in re.finditer(rb"aud[A-Za-z0-9_]*Sound\x00", rdata):
        name = m.group()[:-1].decode("ascii")
        aud_sounds_ordered.append(f"0x{vbase + m.start():08X}:{name}")

    return {
        "ui_loose": ui_loose,
        "scaleform": scaleform,
        "audio_paths": audio_paths,
        "aud_sounds_ordered": aud_sounds_ordered,
    }


# ---------------------------------------------------------------------------
# Subcommand 1: ui-scan
# ---------------------------------------------------------------------------

def _scan_rbf0_slice(data: bytes, start: int, end: int) -> Tuple[int, Counter, List[Tuple[int, str, List[str]]]]:
    roots: Counter = Counter()
    samples: List[Tuple[int, str, List[str]]] = []
    cnt = 0
    pos = start
    while pos < end:
        z = data.find(b"\x78\xda", pos, end)
        if z == -1:
            break
        try:
            d = zlib.decompressobj()
            out = d.decompress(data[z : min(end, z + 65536)], 4096)
            if out[:4] == b"RBF0":
                cnt += 1
                toks = [m.decode("ascii") for m in re.findall(rb"[A-Za-z_][A-Za-z0-9_:/.-]{2,80}", out[4:256])]
                rt = toks[0] if toks else "?"
                roots[rt] += 1
                samples.append((z, rt, toks[1:4]))
                pos = z + 32
                continue
        except Exception:
            pass
        pos = z + 2
    return cnt, roots, samples


DETAIL_SAMPLES = 8  # --detail: RBF0 samples printed per nested archive
DETAIL_TOKENS = 16  # --detail: identifier tokens printed per sample

_TOKEN_RE = re.compile(rb"[A-Za-z_][A-Za-z0-9_:/.-]{2,80}")


def _rbf0_tokens(data, z: int, limit: int) -> List[str]:
    """Distinct identifier tokens (first-seen order) from the zlib chunk at ``z`` (64 KB window)."""
    try:
        out = zlib.decompressobj().decompress(data[z : min(limit, z + 65536)])
    except Exception:
        return []
    seen: List[str] = []
    for m in _TOKEN_RE.findall(out[4:]):
        t = m.decode("ascii")
        if t not in seen:
            seen.append(t)
    return seen


def _magic_census(data, start: int, end: int) -> Counter:
    """Count zlib streams in data[start:end] by first 4 decoded bytes (0DRP / PSIN / RBF0 / other)."""
    c: Counter = Counter()
    for _rel, _csz, out in iter_zlib_streams(data, start, end):
        m = out[:4]
        c[m.decode("ascii") if m in (b"0DRP", b"PSIN", b"RBF0") else "other"] += 1
    return c


def cmd_ui_scan(args: argparse.Namespace) -> int:
    print(f"=== GTA VI (RAGE 9) UI / fwui / ui/loose Scanner ===")
    if args.exe and os.path.isfile(args.exe):
        info = extract_exe_ui_audio_strings(args.exe)
        print(f"\n[EXE .rdata] {args.exe}")
        print(f"  platform:/data/ui/loose/* paths ({len(info['ui_loose'])}):")
        for p in info["ui_loose"]:
            print(f"    - {p}")
        print(f"  Scaleform / GFx / SWF references ({len(info['scaleform'])}):")
        print(f"    {', '.join(info['scaleform'][:12])}" + (f" (+{len(info['scaleform'])-12} more)" if len(info["scaleform"]) > 12 else ""))
        if args.detail:
            for p in info["scaleform"]:
                print(f"      * {p}")

    data = ChunkedFile(args.data_rpf)  # streamed: bounded window, never the whole archive
    rpfs = find_rpf9_headers(data)
    print(f"\n[data.rpf] {args.data_rpf} ({len(data):,} B, {len(rpfs)} RPF9 headers)")

    def _slice(idx: int) -> Tuple[int, int, int, Tuple[int, ...]]:
        s, h = rpfs[idx]
        e = rpfs[idx + 1][0] if idx + 1 < len(rpfs) else len(data)
        return s, rpf9_payload_start(s, h), e, h

    # Nested #27 (Movie Subtitles RBF0), #28 (Gamepad Controls RBF0), #37 (fwui RBF0)
    for idx, label in [
        (27, "Movie Subtitles (CMovieSubtitleContainer)"),
        (28, "UI Gamepad Controls (uiSettingsGamepadControlsData)"),
        (37, "fwui Scene Graph / Prefabs / FlowBlocks"),
    ]:
        if idx >= len(rpfs):
            continue
        s, pay, e, h = _slice(idx)
        cnt, roots, samples = _scan_rbf0_slice(data, pay, e)
        print(f"\n  Nested #{idx} @ 0x{s:08X}..0x{e:08X} ({(e-s)/1024/1024:.2f} MB, entries={h[9]:,}) — {label}")
        print(f"    RBF0 files: {cnt:,} across {len(roots)} root type(s)")
        for rt, c in roots.most_common(15):
            print(f"      {rt:40s}: {c:4d}")
        if args.detail:
            print(f"    [detail] first {min(len(samples), DETAIL_SAMPLES)} RBF0 samples (offset, root, tokens):")
            for off, rt, _toks in samples[:DETAIL_SAMPLES]:
                print(f"      @ 0x{off:08X}  {rt}  {_rbf0_tokens(data, off, e)[:DETAIL_TOKENS]}")

    # Nested #41: ui/loose contiguous block (0x1C270000..0x1C360000)
    if len(rpfs) > 41:
        s, pay, e, h = _slice(41)
        print(f"\n  Nested #41 @ 0x{s:08X}..0x{e:08X} ({(e-s)/1024/1024:.2f} MB, entries={h[9]:,}) — Loose Data & UI Configs")
        ui_start = max(pay, 0x1C270000)
        ui_end = min(e, 0x1C370000)
        rcnt, rroots, rsamples = _scan_rbf0_slice(data, ui_start, ui_end)
        print(f"    ui/loose RBF0 files in 0x{ui_start:08X}..0x{ui_end:08X}: {rcnt}")
        for off, rt, toks in rsamples:
            print(f"      @ 0x{off:08X}  RBF0  {rt:38s}  {toks}")
        if args.detail:
            for off, rt, _toks in rsamples:
                blob, zc, rc = reassemble_chunked_zlib_slice(data[off:ui_end])
                print(f"      [detail] @ 0x{off:08X}  decomp={len(blob):,} B ({zc}z+{rc}r)  "
                      f"tokens={_rbf0_tokens(data, off, ui_end)[:DETAIL_TOKENS]}")

        # Reassemble UI-related PSIN PSOs in the same block
        buf = data[ui_start:ui_end]
        pos = 0
        pso_hits = []
        while pos < len(buf):
            z = buf.find(b"\x78\xda", pos)
            if z == -1:
                break
            pso, nxt = hash_resolver.reassemble_pso_at(buf, z, max_chunks=64)
            if pso is not None:
                strs = []
                for blk in pso.blocks.values():
                    if blk.struct_hash == 0x10:
                        for pc in blk.data.split(b"\x00"):
                            if 2 <= len(pc) <= 80 and all(32 <= b < 127 for b in pc):
                                strs.append(pc.decode("ascii"))
                rblk = pso.blocks.get(pso.root_id)
                rh = rblk.struct_hash if rblk else 0
                pso_hits.append((ui_start + z, len(pso.structs), len(pso.enums), rh, strs))
                pos = max(nxt, z + 16)
            else:
                pos = z + 2
        print(f"    ui/loose PSIN PSOs in 0x{ui_start:08X}..0x{ui_end:08X}: {len(pso_hits)}")
        for off, ns, ne, rh, strs in pso_hits:
            if strs:
                print(f"      @ 0x{off:08X}  PSIN  root=0x{rh:08X}  structs={ns:3d} enums={ne:2d}  strs({len(strs)})={strs[:5]}")
        if args.detail:
            print(f"    [detail] all {len(pso_hits)} ui/loose PSIN PSOs:")
            for off, ns, ne, rh, strs in pso_hits:
                print(f"      @ 0x{off:08X}  PSIN  root=0x{rh:08X}  structs={ns:3d} enums={ne:2d}  "
                      f"strs({len(strs)})={strs[:DETAIL_TOKENS]}")
            census = _magic_census(data, pay, e)
            print("    [detail] Nested #41 zlib streams by first 4 decoded bytes: "
                  + ", ".join(f"{k}={v:,}" for k, v in sorted(census.items())))
            rsc_slots = sum(
                1 for o in range(pay, e - 32, 0x1000) if data[o : o + 16] == Z16 and data[o + 16 : o + 32] != Z16
            )
            print(f"    [detail] Nested #41 4 KB slots with a 16-byte zeroed RSC placeholder: {rsc_slots:,}")

    # Optional: common.rpf Scaleform/Minimap shader list
    data.close()
    if args.common_rpf and os.path.isfile(args.common_rpf):
        cdata = ChunkedFile(args.common_rpf)
        sf_fx = set()
        mm_fx = set()
        hit_offs: List[int] = []
        pos = 0
        while pos < len(cdata):
            z = cdata.find(b"\x78\xda", pos)
            if z == -1:
                break
            pos = z + 2
            try:
                out = zlib.decompressobj().decompress(cdata[z : min(len(cdata), z + 131072)])
                hit = False
                for m in re.findall(rb"scaleform_shaders_[A-Za-z0-9_]+\.fx", out):
                    sf_fx.add(m.decode("ascii"))
                    hit = True
                for m in re.findall(rb"minimap[A-Za-z0-9_]*\.(?:fx|sps)", out):
                    mm_fx.add(m.decode("ascii"))
                    hit = True
                if hit:
                    hit_offs.append(z)
            except Exception:
                pass
        cdata.close()
        print(f"\n[common.rpf] Scaleform/Minimap shader declarations:")
        print(f"  scaleform_shaders_*.fx ({len(sf_fx)}): {', '.join(sorted(sf_fx)[:8])}" + (" ..." if len(sf_fx) > 8 else ""))
        print(f"  minimap*.fx/.sps       ({len(mm_fx)}): {', '.join(sorted(mm_fx))}")
        if args.detail:
            print(f"  [detail] scaleform_shaders_*.fx: {', '.join(sorted(sf_fx))}")
            print(f"  [detail] zlib streams declaring them ({len(hit_offs)}): "
                  + ", ".join(f"0x{o:08X}" for o in hit_offs))

    # Optional: textures.rpf UI blip/overlay texture dictionaries
    if args.textures_rpf and os.path.isfile(args.textures_rpf):
        print(f"\n[textures.rpf] UI Area-Blip & Overlay Texture Dictionaries:")
        tdata = ChunkedFile(args.textures_rpf)
        trpfs = find_rpf9_headers(tdata)
        for tidx, (ts, th) in enumerate(trpfs[1:], 1):
            pay = rpf9_payload_start(ts, th)
            if pay + 32 <= len(tdata) and tdata[pay : pay + 16] == Z16 and tdata[pay + 16 : pay + 18] == b"\x78\xda":
                try:
                    virt = zlib.decompressobj().decompress(tdata[pay + 16 : pay + 16 + 65536], 8192)
                    toks = [m.decode("ascii") for m in re.findall(rb"[a-zA-Z_][a-zA-Z0-9_-]{3,48}\x00", virt)]
                    toks = [t[:-1] for t in toks]
                    if any(k in t.lower() for t in toks for k in ("area_rect", "area_oval", "cheatcode_overlay")):
                        print(f"  Nested #{tidx:2d} @ 0x{ts:08X} (entries={th[9]}): {toks[:6]}")
                except Exception:
                    pass
        tdata.close()
    return 0


# ---------------------------------------------------------------------------
# Subcommand 2: scaleform-scan
# ---------------------------------------------------------------------------

def cmd_scaleform_scan(args: argparse.Namespace) -> int:
    data = ChunkedFile(args.data_rpf)  # streamed: bounded window, never the whole archive
    rpfs = find_rpf9_headers(data)
    print(f"=== GTA VI (RAGE 9) ScaleformStore GFx v42 & Companion YTD Scanner ===")
    print(f"Archive: {args.data_rpf} ({len(data):,} B)\n")

    total_gfx = 0
    total_ytd = 0
    total_gfx_bytes = 0

    for idx in range(30, 37):
        if idx >= len(rpfs):
            break
        s, hdr = rpfs[idx]
        e = rpfs[idx + 1][0] if idx + 1 < len(rpfs) else len(data)
        pay = rpf9_payload_start(s, hdr)
        label = SCALEFORM_NESTED_LABELS.get(idx, f"nested_{idx}")

        # Count companion RSC8 YTDs (4KB-aligned 16B zeroed header + 78 DA)
        ytds: List[Tuple[int, List[str]]] = []
        for off in range(pay, e - 32, 0x1000):
            if data[off : off + 16] == Z16 and data[off + 16 : off + 18] == b"\x78\xda":
                try:
                    virt = zlib.decompressobj().decompress(data[off + 16 : min(e, off + 16 + 65536)], 4096)
                    toks = [m[:-1].decode("ascii") for m in re.findall(rb"[a-zA-Z_][a-zA-Z0-9_-]{3,48}\x00", virt)[:3]]
                    ytds.append((off, toks))
                except Exception:
                    ytds.append((off, []))

        # Scan for GFx / SWF zlib streams (GFX\x2A = v42)
        gfx_list: List[Tuple[int, str, int, int, List[str]]] = []
        pos = pay
        while pos < e:
            z = data.find(b"\x78\xda", pos, e)
            if z == -1:
                break
            try:
                d = zlib.decompressobj()
                out = d.decompress(data[z : min(e, z + 131072)], 4096)
                if out[:3] in (b"GFX", b"CFX", b"FWS", b"CWS"):
                    ver = out[3]
                    fsz = struct.unpack_from("<I", out, 4)[0]
                    strs = [m.decode("ascii") for m in re.findall(rb"[A-Za-z_][A-Za-z0-9_.-]{3,64}", out[:4096])[:4]]
                    gfx_list.append((z, out[:3].decode("ascii"), ver, fsz, strs))
                    pos = z + 64
                    continue
            except Exception:
                pass
            pos = z + 2

        total_gfx += len(gfx_list)
        total_ytd += len(ytds)
        total_gfx_bytes += sum(x[3] for x in gfx_list)

        print(
            f"[Nested #{idx}] {label:20s} @ 0x{s:08X}..0x{e:08X} ({(e-s)/1024/1024:5.2f} MB, entries={hdr[9]:2d}, key=0x{hdr[10]:08X})"
        )
        print(f"  GFx movies: {len(gfx_list):2d} (declared total {sum(x[3] for x in gfx_list)/1024/1024:5.2f} MB) | Companion YTDs: {len(ytds):2d}")
        for z, mag, ver, fsz, strs in gfx_list[: args.limit]:
            print(f"    @ 0x{z:08X}  {mag} v{ver}  size={fsz:9,d} B  {strs[:3]}")
        if len(gfx_list) > args.limit:
            print(f"    ... ({len(gfx_list) - args.limit} more GFx movies)")
        if args.detail:
            for off, toks in ytds:
                print(f"    [detail] YTD @ 0x{off:08X}  {toks}")
        print()

    data.close()
    print(
        f"TOTAL across Nested #30..#36: {total_gfx} GFx v42 movies ({total_gfx_bytes/1024/1024:.2f} MB declared), {total_ytd} companion RSC8 YTDs"
    )
    return 0


# ---------------------------------------------------------------------------
# Subcommand 3: script-graph
# ---------------------------------------------------------------------------

def cmd_script_graph(args: argparse.Namespace) -> int:
    print("=== GTA VI (RAGE 9) Script Binary Object Graph & PSO Hash Resolution ===")
    db = hash_resolver.HashDatabase()
    if getattr(args, "harvest", True) and args.game_dir and os.path.isdir(args.game_dir):
        stats = hash_resolver.harvest_game_dir(args.game_dir, db, index_64=False, fast=args.fast)
        print(f"[Hash DB] Harvested {len(db.all_strings):,} unique strings from {args.game_dir} (fast={args.fast})")
        for k, v in stats.items():
            if v:
                print(f"  {k:36s}: +{v:7,d}")
    else:
        db.load_standard_vocab()
        print(f"[Hash DB] Loaded standard RAGE vocab ({len(db.all_strings):,} strings)")

    with ChunkedFile(args.script_rpf) as sdata:  # streamed; only Nested #0's slice is materialized
        rpfs = find_rpf9_headers(sdata)
        buf0 = sdata[rpfs[1][0] : rpfs[2][0]]
    first0 = first_zlib_stream(buf0)
    if first0 is None:
        print(f"error: no zlib stream in {args.script_rpf} Nested #0", file=sys.stderr)
        return 1
    blob, nch = script_inspect.reassemble_binary_resource(buf0, first0[0])
    del buf0

    obj_count = struct.unpack_from("<I", blob, 0x14)[0]
    ptrs = struct.unpack_from(f"<{obj_count}Q", blob, 0x28)
    ptr_to_idx = {p: i for i, p in enumerate(ptrs)}

    by_type: Dict[Tuple[int, int], List[Tuple[int, Optional[str]]]] = {}
    arr_keys = set()
    in_degree: Counter = Counter()
    out_edges = 0
    dangling = 0

    for i in range(obj_count):
        p = ptrs[i]
        nxt = ptrs[i + 1] if i + 1 < obj_count else len(blob)
        sz = nxt - p
        if sz < 16:
            continue
        q0, q1 = struct.unpack_from("<2Q", blob, p)
        if q0 != 0:
            nh = q0 & 0xFFFFFFFF
            fl = q0 >> 32
            th = q1 & 0xFFFFFFFF
            res = db.resolve_any32(nh)
            by_type.setdefault((fl, th), []).append((nh, res[0] if res else None))
        elif q1 == 0x14 and sz >= 0x30:
            cnt, _cap, stride = struct.unpack_from("<3I", blob, p + 0x10)
            if stride in (8, 16, 32, 48) and cnt > 0:
                for j in range(cnt):
                    eo = p + 0x30 + j * stride
                    if eo + 4 <= nxt:
                        arr_keys.add(struct.unpack_from("<I", blob, eo)[0])

        for off in range(p, nxt - 7, 8):
            lo, hi = struct.unpack_from("<II", blob, off)
            if hi == 0x71717171:
                out_edges += 1
                tgt = lo - 8
                if tgt in ptr_to_idx:
                    in_degree[ptr_to_idx[tgt]] += 1
                else:
                    dangling += 1

    roots_in0 = sum(1 for i in range(obj_count) if in_degree[i] == 0)
    tot_top = sum(len(v) for v in by_type.values())
    tot_top_res = sum(1 for v in by_type.values() for _, nm in v if nm)

    print(f"\n[Binary Object Graph] {args.script_rpf} Nested #0 @ 0x{rpfs[1][0] + first0[0]:08X}")
    print(f"  Decompressed : {len(blob):,} B ({nch} x 64 KB zlib chunks)")
    print(f"  Topology     : {obj_count:,} objects, {out_edges:,} 0x71717171 edges ({out_edges - dangling:,} valid, {dangling} dangling)")
    print(f"  Forest check : {roots_in0:,} roots (in_degree==0) == {tot_top:,} top-level named entries (strict forest: {roots_in0 == tot_top and dangling == 0})")
    print(f"  Top-level resolved: {tot_top_res:,} / {tot_top:,} ({100.0 * tot_top_res / max(1, tot_top):.1f}%)")
    groups = sorted(by_type.items(), key=lambda x: -len(x[1]))
    for (fl, th), items in groups[: None if args.detail else 10]:
        res_names = sorted(nm for _, nm in items if nm)
        print(f"    flags=0x{fl:08X} type=0x{th:08X}  count={len(items):3d}  resolved={len(res_names):3d}  samples={res_names[: None if args.detail else 6]}")
    if args.detail:
        by_th: Counter = Counter()
        for (_fl, th), items in groups:
            by_th[th] += len(items)
        print(f"  [detail] {len(groups)} (flags,type) groups; top-level count per type hash: "
              + ", ".join(f"0x{th:08X}={c}" for th, c in by_th.most_common()))

    arr_hits = sorted((db.resolve_any32(h)[0], h) for h in arr_keys if db.resolve_any32(h))
    skel_hits = [nm for nm, _ in arr_hits if nm.startswith("SKEL_")]
    print(f"  atArray keys resolved: {len(arr_hits):,} / {len(arr_keys):,} (skeleton bones: {len(skel_hits)} -> {skel_hits[: None if args.detail else 8]})")
    if args.detail:
        print(f"  [detail] all resolved atArray keys: {[nm for nm, _ in arr_hits]}")

    # Script PSOs (script.rpf Nested #1 and optional story000_script.rpf Nested #2)
    targets = [(args.script_rpf, "script.rpf Nested #1")]
    if args.story_rpf and os.path.isfile(args.story_rpf):
        targets.append((args.story_rpf, "story000_script.rpf Nested #2"))

    for rpf_path, label in targets:
        with ChunkedFile(rpf_path) as d:  # streamed: bounded window, never the whole archive
            psin_nested = []
            rs = find_rpf9_headers(d)
            for idx, (st, hdr) in enumerate(rs[1:]):
                en = rs[idx + 2][0] if idx + 2 < len(rs) else len(d)
                first = first_zlib_stream(d, st, en)
                if first is None or first[2][:4] != b"PSIN":
                    continue
                # Count every PSO by streaming; reassemble only the slice holding the sampled ones.
                total, cut = count_psin_starts(d, st, en, args.sample_psos)
                psin_nested.append((total, script_inspect.reassemble_psos(d[st:cut], st)))
        for total, psos in psin_nested:
            sample_n = min(total, args.sample_psos)
            sh_set, mh_set, eh_set, ev_set = set(), set(), set(), set()
            for p in psos[:sample_n]:
                try:
                    pf = pso_decode.parse_pso_bytes(p["data"])
                except Exception:
                    continue
                for sh, sd in pf.structs.items():
                    sh_set.add(sh)
                    for m in sd.members:
                        mh_set.add(m.name_hash)
                for eh, ed in pf.enums.items():
                    eh_set.add(eh)
                    for _, vh in ed.values:
                        ev_set.add(vh)

            def _res(hs):
                hits = [(h, db.resolve_any32(h)[0]) for h in hs if db.resolve_any32(h)]
                return len(hits), len(hs), [s for _, s in sorted(hits, key=lambda x: x[1])[: None if args.detail else 10]]

            sr, mr, er, evr = _res(sh_set), _res(mh_set), _res(eh_set), _res(ev_set)
            print(f"\n[Script PSOs] {label} ({total:,} PSOs, sampled {sample_n})")
            print(f"  Structs  : {sr[0]:3d}/{sr[1]:3d}")
            print(f"  Members  : {mr[0]:3d}/{mr[1]:3d}  {mr[2]}")
            print(f"  Enums    : {er[0]:3d}/{er[1]:3d}")
            print(f"  EnumVals : {evr[0]:3d}/{evr[1]:3d}  {evr[2]}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 4: audio-meta
# ---------------------------------------------------------------------------

def _parse_rage_audio_dat(blob: bytes) -> Optional[dict]:
    """Parse RAGE 9 audio .dat container (header + data + ref/name tables + hash->offset table)."""
    if len(blob) < 16:
        return None
    ver, dsz, tag = struct.unpack_from("<III", blob, 0)
    if tag != 0x045A88EA or 8 + dsz + 8 > len(blob):
        return None
    p1 = 8 + dsz
    t1 = struct.unpack_from("<I", blob, p1)[0]
    p2 = p1 + 4 + t1
    if p2 + 4 > len(blob):
        return None
    t2 = struct.unpack_from("<I", blob, p2)[0]
    p3 = p2 + 4 + t2
    if p3 + 4 > len(blob):
        return None
    n1 = struct.unpack_from("<I", blob, p3)[0]
    if p3 + 4 + n1 * 8 > len(blob):
        return None
    entries = [struct.unpack_from("<II", blob, p3 + 4 + i * 8) for i in range(n1)]
    return {
        "version": ver,
        "data_size": dsz,
        "build_tag": tag,
        "t1_size": t1,
        "t2_size": t2,
        "object_count": n1,
        "entries": entries,
        "tail_offset": p3 + 4 + n1 * 8,
        "blob": blob,
    }


def cmd_audio_meta(args: argparse.Namespace) -> int:
    print("=== GTA VI (RAGE 9) Audio Metadata & aud*Sound Cross-Link Inspector ===")
    if args.exe and os.path.isfile(args.exe):
        info = extract_exe_ui_audio_strings(args.exe)
        print(f"\n[EXE .rdata] {args.exe}")
        print(f"  Audio metadata paths ({len(info['audio_paths'])}): {', '.join(info['audio_paths'])}")
        print(f"  aud*Sound classes    ({len(info['aud_sounds_ordered'])} in contiguous .rdata block):")
        first_rva = info["aud_sounds_ordered"][0].split(":")[0] if info["aud_sounds_ordered"] else "?"
        last_rva = info["aud_sounds_ordered"][-1].split(":")[0] if info["aud_sounds_ordered"] else "?"
        print(f"    Range: {first_rva} .. {last_rva} (48 concrete aud*Sound + 1 base audSound)")
        if args.detail:
            print(f"    [detail] {', '.join(info['aud_sounds_ordered'])}")

    # Read first 20 MB of audio.rpf (covers root + Nested #0 0x00002000..0x01294000)
    with open(args.audio_rpf, "rb") as f:
        buf = f.read(20 * 1024 * 1024)
    rpfs = find_rpf9_headers(buf)
    s0, h0 = rpfs[1]
    e0 = rpfs[2][0] if len(rpfs) > 2 else len(buf)
    pay0 = rpf9_payload_start(s0, h0)
    print(f"\n[audio.rpf Nested #0] 0x{s0:08X}..0x{e0:08X} ({(e0-s0)/1024/1024:.2f} MB, entries={h0[9]}, key=0x{h0[10]:08X})")

    # Locate all 16 known blob starts (4KB-aligned zlib starts)
    starts: List[int] = []
    off = pay0
    while off < e0:
        if buf[off : off + 2] == b"\x78\xda":
            starts.append(off)
            # Advance past contiguous zlib chunks (or known next boundary)
            cur = off
            while cur < e0 and buf[cur : cur + 2] == b"\x78\xda":
                d = zlib.decompressobj()
                win = buf[cur : min(e0, cur + 262144)]
                try:
                    out = d.decompress(win)
                    if not d.eof or not out:
                        break
                    comp = len(win) - len(d.unused_data)
                    cur = (cur + comp + 15) & ~15
                    if len(out) < 65536:
                        break
                except Exception:
                    break
            # If this is sounds_common (0x00B02000), skip to 0x01089000 because of 3 raw 64KB chunks
            if off == 0x00B02000 and 0x01089000 < e0:
                off = 0x01089000
            else:
                off = (cur + 0xFFF) & ~0xFFF
        else:
            off += 0x1000

    print(f"  Unencrypted blobs discovered: {len(starts)}\n")
    sounds_dat: Optional[dict] = None
    for i, st in enumerate(starts):
        en = starts[i + 1] if i + 1 < len(starts) else e0
        blob, zc, rc = reassemble_chunked_zlib_slice(buf[st:en])
        short_name, desc = AUDIO_NESTED0_LABELS.get(st, (f"blob_{st:08X}", "Unknown"))
        dat = _parse_rage_audio_dat(blob)
        if dat:
            tids_u8 = Counter(blob[8 + o] for _, o in dat["entries"] if o < dat["data_size"])
            print(
                f"  @ 0x{st:08X}  {short_name:20s}  .dat{dat['version']:<3d} (0x{dat['version']:03X})  "
                f"decomp={len(blob):10,d} B ({zc:3d}z+{rc}r)  objs={dat['object_count']:7,d}  u8_types={len(tids_u8):3d}"
            )
            if args.detail:
                tids_u32 = Counter(
                    struct.unpack_from("<I", blob, 8 + o)[0] for _, o in dat["entries"] if o + 4 <= dat["data_size"]
                )
                print(f"      [detail] build_tag=0x{dat['build_tag']:08X} data_size={dat['data_size']:,} "
                      f"t1={dat['t1_size']:,} t2={dat['t2_size']:,} u32_types={len(tids_u32)}")
            if st == 0x00B02000:
                sounds_dat = dat
        else:
            raw_txt = blob.replace(b"\x00", b"\n").decode("ascii", "ignore")
            lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
            print(
                f"  @ 0x{st:08X}  {short_name:20s}  TEXT             "
                f"decomp={len(blob):10,d} B ({zc:3d}z+{rc}r)  items={len(lines):6,d}  [{desc}]"
            )

    if sounds_dat:
        b = sounds_dat["blob"]
        dsz = sounds_dat["data_size"]
        entries = sounds_dat["entries"]
        offs_sorted = sorted(set(o for _, o in entries if o < dsz))
        off_to_sz = {o: (offs_sorted[i + 1] if i + 1 < len(offs_sorted) else dsz) - o for i, o in enumerate(offs_sorted)}

        sound_stats: Dict[int, List[int]] = {}
        aux_stats: Dict[int, List[int]] = {}
        for _, o in entries:
            if o not in off_to_sz:
                continue
            tid = b[8 + o]
            sz = off_to_sz[o]
            target = sound_stats if 1 <= tid <= 48 else aux_stats
            st = target.setdefault(tid, [sz, sz, 0, 0])
            st[0] = min(st[0], sz)
            st[1] = max(st[1], sz)
            st[2] += 1
            st[3] += sz

        snd_total = sum(v[2] for v in sound_stats.values())
        aux_total = sum(v[2] for v in aux_stats.values())
        print(f"\n[sounds_common (.dat166) Deep Record Layout @ 0x00B02000]")
        print(f"  Total objects          : {sounds_dat['object_count']:,}")
        print(f"  aud*Sound (tid 1..48)  : {snd_total:,} ({100.0*snd_total/sounds_dat['object_count']:.1f}%) across {len(sound_stats)} active type_ids (sparse bitmask header)")
        print(f"  Aux objects (tid 49+ ) : {aux_total:,} ({100.0*aux_total/sounds_dat['object_count']:.1f}%) across {len(aux_stats)} active type_ids (0xAAAAAAAA header)")
        print(f"\n  Top {args.top_types} aud*Sound type_ids (1..48) by instance count:")
        for tid, (mn, mx, cnt, tot) in sorted(sound_stats.items(), key=lambda x: -x[1][2])[: args.top_types]:
            print(f"    type_id={tid:2d} (0x{tid:02X}): count={cnt:7,d}  size min={mn:3d} B  avg={tot/cnt:5.1f} B  max={mx:4d} B")
        n_aux = None if args.detail else 8
        print(f"\n  Top {len(aux_stats) if args.detail else 8} auxiliary metadata type_ids (49..77) by instance count:")
        for tid, (mn, mx, cnt, tot) in sorted(aux_stats.items(), key=lambda x: -x[1][2])[:n_aux]:
            print(f"    type_id={tid:2d} (0x{tid:02X}): count={cnt:7,d}  size min={mn:3d} B  avg={tot/cnt:5.1f} B  max={mx:4d} B")
        if args.detail:
            zero = [t for t in range(1, 49) if t not in sound_stats]
            print(f"\n  [detail] aud*Sound type_ids 1..48 with 0 instances: {zero}")
            print(f"  [detail] auxiliary type_id range: {min(aux_stats)}..{max(aux_stats)}")
            aaaa = Counter(
                b[8 + o + 1 : 8 + o + 5] == b"\xAA\xAA\xAA\xAA" for _, o in entries if o in off_to_sz and not 1 <= b[8 + o] <= 48
            )
            print(f"  [detail] auxiliary records with bytes +1..+4 == AA AA AA AA: {aaaa[True]:,} / {sum(aaaa.values()):,}")
    return 0


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

# (attr, default rel) of each input per subcommand: positionals first, then optional inputs.
_POSITIONAL = {
    "ui-scan": ("data_rpf", DATA_REL),
    "scaleform-scan": ("data_rpf", DATA_REL),
    "script-graph": ("script_rpf", SCRIPT_REL),
    "audio-meta": ("audio_rpf", AUDIO_REL),
}
_OPTIONAL = {
    "ui-scan": (("common_rpf", COMMON_REL), ("textures_rpf", TEXTURES_REL), ("exe", EXE_REL)),
    "scaleform-scan": (),
    "script-graph": (("story_rpf", STORY_SCRIPT_REL),),
    "audio-meta": (("exe", EXE_REL),),
}


def resolve_paths(args: argparse.Namespace) -> None:
    """Fill path defaults after parsing (the tool writes no files).

    - Omitted positional archive -> <game-dir>\\<default>.
    - Optional inputs (--common-rpf, --textures-rpf, --exe, --story-rpf): omitted -> None (that part is
      skipped, as before); bare flag -> <game-dir>\\<default>; relative names resolve via the game dir.
    - script-graph: hash harvesting from the game dir runs only with an explicit --game-dir or --harvest
      (as before, when --game-dir had no default); args.game_dir is then filled with the default.
    """
    explicit_gd = args.game_dir is not None
    if not explicit_gd:
        args.game_dir = gta6_paths.default_game_dir()
    gd = args.game_dir
    if args.cmd == "script-graph":
        args.harvest = bool(args.harvest or explicit_gd)
    attr, rel = _POSITIONAL[args.cmd]
    setattr(args, attr, gta6_paths.resolve_archive(getattr(args, attr), gd, rel))
    for attr, rel in _OPTIONAL[args.cmd]:
        val = getattr(args, attr)
        if val is not None:  # "" (bare flag) -> default under the game dir
            setattr(args, attr, gta6_paths.resolve_archive(val, gd, rel))


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Inspect GTA VI (RAGE 9) UI (ScaleformStore / fwui / ui/loose), Script Graph, and Audio Metadata"
    )
    gta6_paths.add_game_dir_arg(ap)
    ap.set_defaults(game_dir=None)  # resolve_paths() fills the default; None here = "not given explicitly"
    sub = ap.add_subparsers(dest="cmd", required=True)

    def opt_input(p: argparse.ArgumentParser, flag: str, what: str, rel: str) -> None:
        p.add_argument(flag, nargs="?", const="", default=None, metavar="PATH",
                       help=f"Optional path to {what}; omit to skip (bare flag: <game-dir>\\{rel})")

    p_ui = sub.add_parser("ui-scan", help="Scan UI/fwui RBF0s, ui/loose configs, and exe .rdata UI references")
    p_ui.add_argument("data_rpf", nargs="?", help=gta6_paths.archive_help(DATA_REL, "data.rpf"))
    opt_input(p_ui, "--common-rpf", "common.rpf", COMMON_REL)
    opt_input(p_ui, "--textures-rpf", "textures.rpf", TEXTURES_REL)
    opt_input(p_ui, "--exe", "game_scarlett_master.exe", EXE_REL)
    p_ui.add_argument("--detail", action="store_true",
                      help="Also print RBF0 samples/tokens, ui/loose sizes, all PSIN PSOs, a Nested #41 "
                           "stream census and full shader lists (used by the doc's Verification section)")
    gta6_paths.add_game_dir_arg(p_ui, suppress=True)

    p_sf = sub.add_parser("scaleform-scan", help="Scan all ScaleformStore GFx v42 movies & companion YTDs in data.rpf")
    p_sf.add_argument("data_rpf", nargs="?", help=gta6_paths.archive_help(DATA_REL, "data.rpf"))
    p_sf.add_argument("--limit", type=int, default=6, help="Sample GFx movies to print per nested archive")
    p_sf.add_argument("--detail", action="store_true", help="Also list every companion YTD (offset + first names)")
    gta6_paths.add_game_dir_arg(p_sf, suppress=True)

    p_sg = sub.add_parser("script-graph", help="Analyze script.rpf 2.70 MB object graph & Script PSO hash resolution")
    p_sg.add_argument("script_rpf", nargs="?", help=gta6_paths.archive_help(SCRIPT_REL, "script.rpf"))
    opt_input(p_sg, "--story-rpf", "story000_script.rpf", STORY_SCRIPT_REL)
    gta6_paths.add_game_dir_arg(p_sg, suppress=True)
    p_sg.add_argument("--harvest", action="store_true",
                      help="Harvest hash names from --game-dir (implied by an explicit --game-dir; "
                           "otherwise the standard vocab is used)")
    p_sg.add_argument("--sample-psos", type=int, default=200, help="Number of PSOs to sample per script archive")
    p_sg.add_argument("--fast", action="store_true", help="Use fast hash harvesting mode")
    p_sg.add_argument("--detail", action="store_true",
                      help="Print every root group, all resolved names, and per-type-hash root totals")

    p_au = sub.add_parser("audio-meta", help="Inspect audio.rpf Nested #0 .dat containers & cross-link aud*Sound classes")
    p_au.add_argument("audio_rpf", nargs="?", help=gta6_paths.archive_help(AUDIO_REL, "audio.rpf"))
    opt_input(p_au, "--exe", "game_scarlett_master.exe", EXE_REL)
    p_au.add_argument("--top-types", type=int, default=15, help="Top N aud*Sound type_ids to display")
    p_au.add_argument("--detail", action="store_true",
                      help="Also print the aud*Sound class list, .dat header fields / u32 type counts, "
                           "all auxiliary type_ids and the 0xAAAAAAAA header check")
    gta6_paths.add_game_dir_arg(p_au, suppress=True)

    args = ap.parse_args()
    resolve_paths(args)
    if args.cmd == "ui-scan":
        return cmd_ui_scan(args)
    if args.cmd == "scaleform-scan":
        return cmd_scaleform_scan(args)
    if args.cmd == "script-graph":
        return cmd_script_graph(args)
    if args.cmd == "audio-meta":
        return cmd_audio_meta(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
