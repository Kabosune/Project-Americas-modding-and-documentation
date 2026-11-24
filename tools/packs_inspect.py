#!/usr/bin/env python3
"""
RAGE 9 (GTA VI) Pack Archive, Localization (PRD0), GridAtlasInfo & PTFX Inspector.

Standalone Python 3 CLI (stdlib only) for inspecting RPF9 archives and assets in
the game directory (--game-dir; default: env GTA6_DIR, else D:\\Games\\GTA6)
without touching any executables or DLLs. Every archive positional may be omitted
and then defaults to a file under the game directory (see DEFAULT_ARCHIVES).

Subcommands:
  survey      Fast sampled/full classification of RPF9 headers, nested RPF9s,
              direct magics (RSC8/ADAT/KB2/SGD5), zlib payload classes, SSetupData,
              and optional pack/*/data/ttdb/*.ttpf (RDS5) files.
  text        Locate & inspect RAGE 9 PRD0 Swiss-table (0x99331089) localization
              archives (key=0x5A5B4C6F), report counts, and lookup hashes.
  grid-atlas  Parse & display GridAtlasInfo (GRIDSTREAMER_INFO_FILE) XMLs and
              optional ContentChangeSetDef / SSetupData changeset metadata.
  ptfx        Locate & inspect rage::ptxFxList (.ypt) particle/VFX resources,
              reporting effect, emitter, and particle rule dictionaries.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import time
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

# Default archive per subcommand when the positional is omitted (<game-dir>\<rel>).
DEFAULT_ARCHIVES = {
    "survey": os.path.join("pack", "core_restofworld", "core_restofworld.rpf"),
    "text": "data.rpf",
    "grid-atlas": "common.rpf",
    "ptfx": "data.rpf",
}
_BARE = "\0bare"  # argparse const for a bare optional-path flag


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

RPF9_MAGIC = b"9FPR"
RPF9_CONST_A = 0x00047A00
RPF9_CONST_B = 0x00000150

KEY_NAMES: Dict[int, str] = {
    0xD98004D5: "KEY_A (levels/anim/nav/bvh/packs)",
    0xDA72573E: "KEY_B (common/movies/shaders/appdata/meta)",
    0xD5C19F6B: "KEY_C (data/textures/story/restofworld)",
    0xC0A92754: "KEY_D (audio/script/drawables)",
    0x5A5B4C6F: "KEY_E (localization/lang/nested-packs)",
}

KNOWN_LANGUAGES_13 = [
    "american",
    "brazilian",
    "chinesesimp",
    "chinesetrad",
    "french",
    "german",
    "italian",
    "japanese",
    "korean",
    "mexican",
    "polish",
    "russian",
    "spanish",
]

TEXT_TABLE_ROOT_HASH = 0x99331089
TEXT_ENTRY_STRUCT_HASH = 0xA8478889
SWISS_GROUP_STRUCT_HASH = 0x00000101
SWISS_GROUP_SIZE = 0x110  # 16 control bytes + 16 * 16B entries


# ---------------------------------------------------------------------------
# Shared Binary Helpers
# ---------------------------------------------------------------------------

def align16(n: int) -> int:
    return (n + 15) & ~15


def parse_rpf9_header(buf: bytes, offset: int = 0) -> Optional[Dict[str, Any]]:
    if offset + 0x40 > len(buf) or buf[offset : offset + 4] != RPF9_MAGIC:
        return None
    u = struct.unpack_from("<12I", buf, offset)
    if u[6] != RPF9_CONST_A or u[7] != RPF9_CONST_B:
        return None
    return {
        "hdr_block_end": u[1],
        "toc_end": u[2],
        "extra_table_size": u[3],
        "archive_id": (u[5] << 32) | u[4],
        "sub_flags": u[8],
        "entry_count": u[9],
        "key_id": u[10],
        "version_flags": u[11],
    }


def read_rsc_ptr(buf: bytes, off: int) -> Optional[int]:
    if off < 0 or off + 8 > len(buf):
        return None
    val = struct.unpack_from("<Q", buf, off)[0]
    if 0x50000000 <= val < 0x50000000 + len(buf):
        return val - 0x50000000
    return None


def read_cstr(buf: bytes, off: Optional[int], max_len: int = 2048) -> Optional[str]:
    if off is None or off < 0 or off >= len(buf):
        return None
    end = buf.find(b"\x00", off, min(len(buf), off + max_len))
    if end == -1:
        return None
    return buf[off:end].decode("utf-8", errors="replace")


def reassemble_paged_zlib(
    buf: bytes, start_off: int, max_read: int = 524288, page_size: int = 131072
) -> Tuple[bytes, int]:
    """
    Decompress a single or multi-chunk 16B-aligned zlib stream (e.g. 128KB/64KB
    paged RAGE 9 resources). Returns (decompressed_bytes, end_offset_in_buf).
    """
    d = zlib.decompressobj()
    slice_len = min(max_read, len(buf) - start_off)
    b1 = d.decompress(buf[start_off : start_off + slice_len])
    if not d.eof:
        return b"", start_off
    comp = slice_len - len(d.unused_data)
    cur_end = start_off + comp
    full = bytearray(b1)

    last_len = len(b1)
    while last_len >= 65536 and last_len % 65536 == 0:
        nxt = align16(cur_end)
        if nxt + 2 > len(buf) or buf[nxt : nxt + 2] != b"\x78\xda":
            break
        d2 = zlib.decompressobj()
        sl2 = min(max_read, len(buf) - nxt)
        try:
            b2 = d2.decompress(buf[nxt : nxt + sl2])
        except Exception:
            break
        if not d2.eof or len(b2) == 0:
            break
        # Stop if this is the start of a brand-new PRD0 resource
        if len(b2) >= 0x14 and b2[0x10:0x14] == b"0DRP":
            break
        full.extend(b2)
        cur_end = nxt + (sl2 - len(d2.unused_data))
        last_len = len(b2)
        if last_len < page_size and (align16(cur_end) + 2 > len(buf) or buf[align16(cur_end) : align16(cur_end) + 2] != b"\x78\xda"):
            break

    return bytes(full), cur_end


def find_nested_rpf9s(path: str, key_filter: Optional[int] = None, max_mb: int = 0) -> List[Dict[str, Any]]:
    fsize = os.path.getsize(path)
    limit = min(fsize, max_mb * 1024 * 1024) if max_mb > 0 else fsize
    chunk_sz = 16 * 1024 * 1024
    overlap = 64
    found: List[Dict[str, Any]] = []

    with open(path, "rb") as f:
        off = 0
        while off < limit:
            f.seek(off)
            buf = f.read(min(chunk_sz + overlap, limit - off))
            if not buf:
                break
            scan_end = min(chunk_sz, len(buf))
            pos = 4096 if off == 0 else 0
            while True:
                idx = buf.find(RPF9_MAGIC, pos, scan_end)
                if idx == -1:
                    break
                abs_off = off + idx
                if abs_off % 16 == 0 and idx + 0x40 <= len(buf):
                    hdr = parse_rpf9_header(buf, idx)
                    if hdr is not None and (key_filter is None or hdr["key_id"] == key_filter):
                        hdr["offset"] = abs_off
                        found.append(hdr)
                pos = idx + 4
            off += chunk_sz

    # Compute approximate span for each nested RPF9
    for i, item in enumerate(found):
        nxt = found[i + 1]["offset"] if i + 1 < len(found) else fsize
        item["approx_span"] = nxt - item["offset"]
    return found


# ---------------------------------------------------------------------------
# Subcommand 1: survey
# ---------------------------------------------------------------------------

def extract_tail_setup_data(path: str, tail_mb: int = 4) -> Optional[Dict[str, Any]]:
    fsize = os.path.getsize(path)
    read_sz = min(fsize, tail_mb * 1024 * 1024)
    with open(path, "rb") as f:
        f.seek(max(0, fsize - read_sz))
        buf = f.read(read_sz)
    pos = 0
    while True:
        zi = buf.find(b"\x78\xda", pos)
        if zi == -1:
            break
        pos = zi + 2
        try:
            out = zlib.decompressobj().decompress(buf[zi : zi + 65536])
            if b"<SSetupData" in out[:128]:
                txt = out.decode("utf-8", errors="ignore")
                dev = re.search(r"<deviceName>(.*?)</deviceName>", txt)
                nh = re.search(r"<nameHash>(.*?)</nameHash>", txt)
                csets = re.findall(r"<ContentChangeSets>(.*?)</ContentChangeSets>", txt, re.S)
                cs_list: List[str] = []
                for blk in csets:
                    cs_list.extend(re.findall(r"<Item>([A-Za-z0-9_]+)</Item>", blk))
                return {
                    "deviceName": dev.group(1) if dev else None,
                    "nameHash": nh.group(1) if nh else None,
                    "changesets": cs_list,
                }
        except Exception:
            pass
    return None


def scan_ttdb_dir(base_dir: str) -> List[Dict[str, Any]]:
    results = []
    if not os.path.isdir(base_dir):
        return results
    for dp, _dn, fns in os.walk(base_dir):
        for fn in sorted(fns):
            if fn.lower().endswith(".ttpf"):
                fp = os.path.join(dp, fn)
                sz = os.path.getsize(fp)
                with open(fp, "rb") as f:
                    hdr = f.read(32)
                magic = hdr[:4].decode("ascii", errors="replace")
                u1, u2, u3 = struct.unpack_from("<III", hdr, 4) if len(hdr) >= 16 else (0, 0, 0)
                results.append(
                    {
                        "path": os.path.relpath(fp, base_dir),
                        "size": sz,
                        "magic": magic,
                        "field_04": u1,
                        "field_08": f"0x{u2:08X}",
                        "field_0c": f"0x{u3:08X}",
                    }
                )
    return results


def cmd_survey(args: argparse.Namespace) -> int:
    path = args.rpf
    fsize = os.path.getsize(path)
    with open(path, "rb") as f:
        hdr = parse_rpf9_header(f.read(0x60), 0)
    if hdr is None:
        print(f"ERROR: {path} is not a valid RPF9 archive.", file=sys.stderr)
        return 1

    limit = min(fsize, args.max_mb * 1024 * 1024) if args.max_mb > 0 else fsize
    chunk_sz = 16 * 1024 * 1024
    overlap = 64
    t0 = time.time()

    nested_keys: Counter = Counter()
    nested_vers: Counter = Counter()
    nested_count = 0
    magics: Counter = Counter()
    z_types: Counter = Counter()
    xml_roots: Counter = Counter()

    with open(path, "rb") as f:
        off = 0
        chunk_idx = 0
        while off < limit:
            f.seek(off)
            buf = f.read(min(chunk_sz + overlap, limit - off))
            if not buf:
                break
            scan_end = min(chunk_sz, len(buf))

            # 1. Nested RPF9s
            p = 4096 if off == 0 else 0
            while True:
                idx = buf.find(RPF9_MAGIC, p, scan_end)
                if idx == -1:
                    break
                abs_off = off + idx
                if abs_off % 16 == 0 and idx + 0x40 <= len(buf):
                    nh = parse_rpf9_header(buf, idx)
                    if nh is not None:
                        nested_count += 1
                        nested_keys[f"0x{nh['key_id']:08X}"] += 1
                        nested_vers[f"0x{nh['version_flags']:08X}"] += 1
                p = idx + 4

            # 2. Direct magics
            for m in (b"ADAT", b"KB2n", b"KB2j", b"RSC8", b"RSC7", b"SGD5", b"2TXG"):
                c = buf.count(m, 0, scan_end)
                if c:
                    magics[m.decode("ascii")] += c

            # 3. Sampled or full zlib 78 DA classification
            if args.zlib_stride <= 1 or chunk_idx == 0 or chunk_idx % args.zlib_stride == 0:
                p = 0
                z_in_chunk = 0
                while args.zlib_per_chunk == 0 or z_in_chunk < args.zlib_per_chunk:
                    idx = buf.find(b"\x78\xda", p, scan_end)
                    if idx == -1:
                        break
                    p = idx + 2
                    try:
                        d = zlib.decompressobj()
                        out = d.decompress(buf[idx : idx + 32768], 4096)
                        if len(out) < 8:
                            continue
                        z_in_chunk += 1
                        if out[:4] == b"PSIN":
                            z_types["PSO (PSIN)"] += 1
                        elif len(out) >= 0x14 and out[0x10:0x14] == b"0DRP":
                            z_types["PRD0_RSC"] += 1
                        elif b"<?xml" in out[:32] or out[:1] == b"<":
                            z_types["XML"] += 1
                            s = out[:256].decode("utf-8", errors="ignore").replace("<?xml", "")
                            mm = re.search(r"<([A-Za-z0-9_:-]+)", s)
                            if mm:
                                xml_roots[mm.group(1)] += 1
                        elif out[:8] == b"\x00" * 8:
                            z_types["RSC_DATA"] += 1
                        elif all(32 <= b < 127 or b in (9, 10, 13) for b in out[:48]):
                            z_types["TEXT"] += 1
                        else:
                            z_types["OTHER_BIN"] += 1
                    except Exception:
                        pass

            off += chunk_sz
            chunk_idx += 1

    setup_data = extract_tail_setup_data(path)
    ttdb_files = scan_ttdb_dir(args.ttdb) if args.ttdb else []
    dt = time.time() - t0

    report = {
        "file": path,
        "size_bytes": fsize,
        "scanned_bytes": limit,
        "elapsed_sec": round(dt, 2),
        "header": {
            "hdr_block_end": f"0x{hdr['hdr_block_end']:08X}",
            "toc_end": f"0x{hdr['toc_end']:08X}",
            "extra_table_size": f"0x{hdr['extra_table_size']:08X}",
            "entry_count": hdr["entry_count"],
            "key_id": f"0x{hdr['key_id']:08X}",
            "key_name": KEY_NAMES.get(hdr["key_id"], "unknown"),
            "version_flags": f"0x{hdr['version_flags']:08X}",
            "sub_flags": f"0x{hdr['sub_flags']:08X}",
        },
        "nested_rpf9_count": nested_count,
        "nested_rpf9_keys": dict(nested_keys),
        "nested_rpf9_versions": dict(nested_vers),
        "direct_magics": dict(magics),
        "zlib_classes": dict(z_types.most_common()),
        "xml_roots_top15": dict(xml_roots.most_common(15)),
        "setup_data": setup_data,
        "ttdb_files": ttdb_files,
    }

    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print(f"Archive: {path} ({fsize:,} B / {fsize/1024/1024:.2f} MB)  [scanned {limit/1024/1024:.1f} MB in {dt:.1f}s]")
    print(
        f"  RPF9 Header: entries={hdr['entry_count']:,}  key=0x{hdr['key_id']:08X} ({KEY_NAMES.get(hdr['key_id'], 'unknown')})  "
        f"ver=0x{hdr['version_flags']:08X}  hdr_end=0x{hdr['hdr_block_end']:X}"
    )
    print(f"  Nested RPF9s: {nested_count:,}  keys={dict(nested_keys)}  vers={dict(nested_vers)}")
    print(f"  Direct Magics: {dict(magics) if magics else 'none'}")
    print(f"  Zlib 78DA Classes: {dict(z_types.most_common()) if z_types else 'none'}")
    if xml_roots:
        print(f"  XML Roots (top 10): {dict(xml_roots.most_common(10))}")
    if setup_data:
        print(f"  SSetupData: device={setup_data['deviceName']}  changesets({len(setup_data['changesets'])})={setup_data['changesets'][:10]}")
    if ttdb_files:
        print(f"  TTDB (.ttpf) files ({len(ttdb_files)}):")
        for tf in ttdb_files:
            print(f"    {tf['path']:56s} {tf['size']:12,d} B  magic={tf['magic']}  entries/u1={tf['field_04']}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 2: text (RAGE 9 PRD0 Swiss-table localization)
# ---------------------------------------------------------------------------

def parse_prd0_text_table(buf: bytes) -> Optional[Dict[str, Any]]:
    """
    Parse a decompressed RAGE 9 pgBase + PRD0 localization text table
    (root struct 0x99331089 with Swiss-table 0x75 -> 0xA8478889 -> UTF-8 strings).
    """
    if len(buf) < 0x60 or buf[0x10:0x14] != b"0DRP":
        return None
    root_id = struct.unpack_from("<I", buf, 0x20)[0]
    ptr_structs, _ptr_enums, ptr_blocks, _ptr_ns = struct.unpack_from("<4Q", buf, 0x28)
    n_structs, n_enums, n_blocks, _u3e = struct.unpack_from("<4H", buf, 0x48)

    if not (0x50000000 <= ptr_blocks < 0x50000000 + len(buf)):
        return None
    blk_off = ptr_blocks - 0x50000000
    if blk_off + n_blocks * 16 > len(buf):
        return None

    blocks: Dict[int, Tuple[int, int, int]] = {}
    for i in range(n_blocks):
        bh, bsz, bptr = struct.unpack_from("<IIQ", buf, blk_off + i * 16)
        if not (0x50000000 <= bptr < 0x50000000 + len(buf)):
            return None
        blocks[i + 1] = (bh, bsz, bptr - 0x50000000)

    if root_id not in blocks or blocks[root_id][0] != TEXT_TABLE_ROOT_HASH:
        return None

    roff = blocks[root_id][2]
    num_groups, count, sid = struct.unpack_from("<IIQ", buf, roff)
    gbid = sid & 0xFFFFF
    if gbid not in blocks:
        return None
    goff = blocks[gbid][2] + (sid >> 20)

    return {
        "root_id": root_id,
        "num_structs": n_structs,
        "num_enums": n_enums,
        "num_blocks": n_blocks,
        "num_groups": num_groups,
        "count": count,
        "groups_off": goff,
        "blocks": blocks,
    }


def iter_text_table_entries(buf: bytes, meta: Dict[str, Any]):
    blocks = meta["blocks"]
    goff = meta["groups_off"]
    for g in range(meta["num_groups"]):
        gbase = goff + g * SWISS_GROUP_SIZE
        if gbase + SWISS_GROUP_SIZE > len(buf):
            break
        ctrl = buf[gbase : gbase + 16]
        for s in range(16):
            if ctrl[s] < 0x80:
                ebase = gbase + 16 + s * 16
                key_hash, _pad, val_sid = struct.unpack_from("<IIQ", buf, ebase)
                vbid = val_sid & 0xFFFFF
                if vbid not in blocks:
                    continue
                voff = blocks[vbid][2] + (val_sid >> 20)
                if voff + 16 > len(buf):
                    continue
                str_sid = struct.unpack_from("<Q", buf, voff + 8)[0]
                sbid = str_sid & 0xFFFFF
                if sbid not in blocks:
                    continue
                soff = blocks[sbid][2] + (str_sid >> 20)
                text = read_cstr(buf, soff, max_len=16384)
                yield key_hash, ctrl[s], text or ""


def cmd_text(args: argparse.Namespace) -> int:
    path = args.rpf
    lang_rpfs = find_nested_rpf9s(path, key_filter=0x5A5B4C6F)
    if not lang_rpfs:
        print(f"No nested RPF9s with localization key 0x5A5B4C6F found in {path}.")
        return 1

    target_hash = int(args.lookup, 0) if args.lookup else None
    indices = [args.lang_index] if args.lang_index is not None else list(range(len(lang_rpfs)))

    summary_rows = []
    lookup_hits = []

    with open(path, "rb") as f:
        for idx_i in indices:
            if idx_i < 0 or idx_i >= len(lang_rpfs):
                continue
            rpf_info = lang_rpfs[idx_i]
            start = rpf_info["offset"]
            span = min(rpf_info["approx_span"], 32 * 1024 * 1024)
            f.seek(start)
            chunk = f.read(span)

            lang_guess = KNOWN_LANGUAGES_13[idx_i] if len(lang_rpfs) == 13 else f"lang_{idx_i:02d}"
            tables = 0
            total_strings = 0
            samples = []
            pos = 0
            while True:
                zi = chunk.find(b"\x78\xda", pos)
                if zi == -1:
                    break
                pos = zi + 2
                try:
                    full, end_pos = reassemble_paged_zlib(chunk, zi, max_read=524288)
                    if not full:
                        continue
                    meta = parse_prd0_text_table(full)
                    if meta is None:
                        continue
                    pos = max(pos, end_pos)
                    tables += 1
                    total_strings += meta["count"]

                    if target_hash is not None or len(samples) < args.sample:
                        for kh, h2, text in iter_text_table_entries(full, meta):
                            if target_hash is not None and kh == target_hash:
                                lookup_hits.append(
                                    {
                                        "lang_index": idx_i,
                                        "lang": lang_guess,
                                        "table_offset": f"0x{start + zi:08X}",
                                        "hash": f"0x{kh:08X}",
                                        "h2": f"0x{h2:02X}",
                                        "length": len(text),
                                        "text": text,
                                    }
                                )
                            if len(samples) < args.sample and 4 <= len(text) <= 48:
                                samples.append(
                                    {
                                        "table_offset": f"0x{start + zi:08X}",
                                        "hash": f"0x{kh:08X}",
                                        "h2": f"0x{h2:02X}",
                                        "length": len(text),
                                        "preview": text[:40],
                                    }
                                )
                except Exception:
                    pass

            row = {
                "index": idx_i,
                "lang_guess": lang_guess,
                "offset": f"0x{start:08X}",
                "approx_size": rpf_info["approx_span"],
                "rpf9_entries": rpf_info["entry_count"],
                "prd0_tables": tables,
                "total_strings": total_strings,
                "samples": samples,
            }
            summary_rows.append(row)
            if not args.json:
                print(
                    f"  [{idx_i:2d}] {lang_guess:<13s} @ 0x{start:08X}  {rpf_info['approx_span']/1024/1024:5.2f} MB  "
                    f"entries={rpf_info['entry_count']:4d}  tables={tables:4d}  strings={total_strings:7,d}"
                )
                for sm in samples:
                    print(f"       sample @ {sm['table_offset']}  hash={sm['hash']} (h2={sm['h2']}) len={sm['length']}: {sm['preview']!r}")

    if args.json:
        print(json.dumps({"archive": path, "languages": summary_rows, "lookup_hits": lookup_hits}, indent=2, ensure_ascii=False))
    elif target_hash is not None:
        print(f"\nLookup results for 0x{target_hash:08X} ({len(lookup_hits)} matches):")
        for h in lookup_hits:
            print(f"  [{h['lang_index']:2d}] {h['lang']:<13s} @ {h['table_offset']}  h2={h['h2']}  len={h['length']}: {h['text']!r}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 3: grid-atlas (GridAtlasInfo & ContentChangeSetDef)
# ---------------------------------------------------------------------------

def parse_grid_atlas_xml(xml_bytes: bytes) -> Optional[Dict[str, Any]]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return None
    if root.tag != "GridAtlasInfo":
        return None

    def txt(tag: str) -> Optional[str]:
        el = root.find(tag)
        return el.text.strip() if el is not None and el.text else None

    def val(tag: str) -> Optional[str]:
        el = root.find(tag)
        return el.attrib.get("value") if el is not None else None

    origin_el = root.find("origin")
    origin = (
        {k: float(origin_el.attrib.get(k, "0")) for k in ("x", "y", "z")}
        if origin_el is not None
        else None
    )
    width = int(val("width") or 0)
    height = int(val("height") or 0)
    tile_size = int(val("tileSize") or 1)

    overrides = []
    ov_parent = root.find("sectorOverrides")
    if ov_parent is not None:
        for item in ov_parent.findall("Item"):
            sectors = []
            sec_parent = item.find("sectors")
            if sec_parent is not None:
                for sit in sec_parent.findall("Item"):
                    sectors.append(
                        {
                            "start_x": int(sit.find("SectorStartX").attrib["value"]),
                            "start_y": int(sit.find("SectorStartY").attrib["value"]),
                            "span_x": int(sit.find("SectorSpanX").attrib["value"]),
                            "span_y": int(sit.find("SectorSpanY").attrib["value"]),
                        }
                    )
            overrides.append(
                {
                    "sectorName": (item.findtext("sectorName") or "").strip(),
                    "suffix": (item.findtext("suffix") or "").strip(),
                    "fallback": (item.findtext("sectorOverrideGlobalFallbackName") or "").strip(),
                    "sectors": sectors,
                }
            )

    return {
        "type": txt("type"),
        "clientSystemName": txt("clientSystemName"),
        "tileTextureNamePrefix": txt("tileTextureNamePrefix"),
        "tileTextureNameSuffix": txt("tileTextureNameSuffix"),
        "globalFallbackTextureName": txt("globalFallbackTextureName"),
        "useGlobalFallback": val("useGlobalFallback") == "true",
        "origin": origin,
        "width": width,
        "height": height,
        "tileSize": tile_size,
        "gridCols": width // tile_size if tile_size else 0,
        "gridRows": height // tile_size if tile_size else 0,
        "streamRadius": float(val("streamRadius") or 0),
        "zInflation": float(val("zInflation") or 0),
        "sectorOverrides": overrides,
    }


def cmd_grid_atlas(args: argparse.Namespace) -> int:
    path = args.rpf
    fsize = os.path.getsize(path)
    read_len = min(fsize, args.max_mb * 1024 * 1024) if args.max_mb > 0 else fsize
    with open(path, "rb") as f:
        data = f.read(read_len)

    atlases = []
    changesets = []
    pos = 0
    while True:
        zi = data.find(b"\x78\xda", pos)
        if zi == -1:
            break
        pos = zi + 2
        try:
            out = zlib.decompressobj().decompress(data[zi : zi + 262144])
            if b"<GridAtlasInfo" in out[:128]:
                parsed = parse_grid_atlas_xml(out)
                if parsed is not None:
                    parsed["offset"] = f"0x{zi:08X}"
                    parsed["xml_bytes"] = len(out)
                    atlases.append(parsed)
            elif args.changesets and b"<CDataFileMgr__ContentChangeSetDef" in out[:128]:
                txt = out.decode("utf-8", errors="ignore")
                cid = re.search(r"<id>(.*?)</id>", txt)
                ftypes = Counter(re.findall(r"<fileType>(.*?)</fileType>", txt))
                changesets.append(
                    {
                        "offset": f"0x{zi:08X}",
                        "id": cid.group(1) if cid else "unknown",
                        "file_types": dict(ftypes),
                    }
                )
        except Exception:
            pass

    if args.json:
        print(json.dumps({"archive": path, "grid_atlases": atlases, "changesets": changesets}, indent=2))
        return 0

    print(f"Found {len(atlases)} GridAtlasInfo definition(s) in {path}:")
    for a in atlases:
        o = a["origin"] or {"x": 0, "y": 0, "z": 0}
        print(f"\n  [{a['clientSystemName']}] @ {a['offset']} ({a['xml_bytes']:,} B)  type={a['type']}")
        print(f"    Tiles:    prefix={a['tileTextureNamePrefix']!r}  suffix={a['tileTextureNameSuffix']!r}  fallback={a['globalFallbackTextureName']!r}")
        print(f"    Bounds:   origin=({o['x']}, {o['y']}, {o['z']})  size={a['width']}x{a['height']}  tileSize={a['tileSize']} -> {a['gridCols']}x{a['gridRows']} cells")
        print(f"    Stream:   streamRadius={a['streamRadius']}  zInflation={a['zInflation']}")
        for ov in a["sectorOverrides"]:
            print(f"    Override: {ov['sectorName']} (suffix={ov['suffix']!r}, fallback={ov['fallback']!r}) sectors={ov['sectors']}")

    if args.changesets:
        print(f"\nFound {len(changesets)} ContentChangeSetDef XML(s):")
        for cs in changesets:
            print(f"  @ {cs['offset']}  id={cs['id']:<36s}  types={cs['file_types']}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 4: ptfx (rage::ptxFxList .ypt resources)
# ---------------------------------------------------------------------------

def parse_pgdict(buf: bytes, dp: Optional[int]) -> Optional[List[Tuple[int, Optional[int], Optional[str]]]]:
    if dp is None or dp + 0x40 > len(buf):
        return None
    hp = read_rsc_ptr(buf, dp + 0x20)
    cnt, cap = struct.unpack_from("<HH", buf, dp + 0x28)
    ip = read_rsc_ptr(buf, dp + 0x30)
    if hp is None or ip is None or cnt != cap or cnt > 4096:
        return None
    if hp + cnt * 4 > len(buf) or ip + cnt * 8 > len(buf):
        return None
    items: List[Tuple[int, Optional[int], Optional[str]]] = []
    for i in range(cnt):
        h = struct.unpack_from("<I", buf, hp + i * 4)[0]
        item_p = read_rsc_ptr(buf, ip + i * 8)
        name = None
        if item_p is not None and item_p + 0x28 <= len(buf):
            np = read_rsc_ptr(buf, item_p + 0x20)
            s = read_cstr(buf, np, max_len=128)
            if s and len(s) >= 2 and all(32 <= ord(c) < 127 for c in s[:16]):
                name = s
        items.append((h, item_p, name))
    return items


def parse_ptx_fxlist(buf: bytes) -> Optional[Dict[str, Any]]:
    if len(buf) < 0x40 or buf[:8] != b"\x00" * 8:
        return None
    name = read_cstr(buf, read_rsc_ptr(buf, 0x10), max_len=128)
    if not name or not re.match(r"^[A-Za-z0-9_./-]{2,64}$", name):
        return None
    eff = parse_pgdict(buf, read_rsc_ptr(buf, 0x28))
    emt = parse_pgdict(buf, read_rsc_ptr(buf, 0x30))
    ptx = parse_pgdict(buf, read_rsc_ptr(buf, 0x38))
    if eff is None or emt is None or ptx is None:
        return None
    return {
        "name": name,
        "size": len(buf),
        "effects": eff,
        "emitters": emt,
        "particles": ptx,
    }


def cmd_ptfx(args: argparse.Namespace) -> int:
    path = args.rpf
    fsize = os.path.getsize(path)
    start_off = int(args.offset, 0) if args.offset else 0
    scan_len = (args.max_mb * 1024 * 1024) if args.max_mb > 0 else (fsize - start_off)
    scan_len = min(scan_len, fsize - start_off)

    fxlists = []
    with open(path, "rb") as f:
        f.seek(start_off)
        data = f.read(scan_len)

    # Scan 4KB-aligned resources starting with 16 zero bytes + 78 DA
    first_4k = (4096 - (start_off % 4096)) % 4096
    for rel in range(first_4k, len(data) - 32, 4096):
        if data[rel : rel + 16] != b"\x00" * 16 or data[rel + 16 : rel + 18] != b"\x78\xda":
            continue
        try:
            buf, _ = reassemble_paged_zlib(data, rel + 16, max_read=524288, page_size=65536)
        except Exception:
            continue
        parsed = parse_ptx_fxlist(buf)
        if parsed is None:
            continue
        if args.name and args.name.lower() not in parsed["name"].lower():
            continue
        parsed["offset"] = f"0x{start_off + rel:08X}"
        fxlists.append(parsed)
        if args.limit > 0 and len(fxlists) >= args.limit:
            break

    if args.json:
        out_json = [
            {
                "offset": fx["offset"],
                "name": fx["name"],
                "size": fx["size"],
                "effect_count": len(fx["effects"]),
                "emitter_count": len(fx["emitters"]),
                "particle_count": len(fx["particles"]),
                "effects": [{"hash": f"0x{h:08X}", "name": n} for h, _, n in fx["effects"]]
                if args.detail
                else [],
                "emitters": [{"hash": f"0x{h:08X}", "name": n} for h, _, n in fx["emitters"]]
                if args.detail
                else [],
            }
            for fx in fxlists
        ]
        print(json.dumps(out_json, indent=2))
        return 0

    tot_eff = sum(len(x["effects"]) for x in fxlists)
    tot_emt = sum(len(x["emitters"]) for x in fxlists)
    tot_ptx = sum(len(x["particles"]) for x in fxlists)
    print(f"Found {len(fxlists)} ptxFxList (.ypt) resources in {path} (effects={tot_eff:,}, emitters={tot_emt:,}, particles={tot_ptx:,}):")
    for fx in fxlists:
        print(
            f"  @ {fx['offset']}  {fx['name']:<28s}  {fx['size']:9,d} B  "
            f"effects={len(fx['effects']):3d}  emitters={len(fx['emitters']):3d}  particles={len(fx['particles']):3d}"
        )
        if args.detail:
            for h, _, n in fx["effects"][:12]:
                print(f"      effect  0x{h:08X}  {n}")
            for h, _, n in fx["emitters"][:12]:
                print(f"      emitter 0x{h:08X}  {n}")
    return 0


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def default_ttdb_dir(rpf_path: str) -> str:
    """pack/<name>/data/ttdb next to a pack archive (target of a bare `survey --ttdb`)."""
    return os.path.join(os.path.dirname(os.path.abspath(rpf_path)), "data", "ttdb")


def resolve_paths(args: argparse.Namespace) -> None:
    """Fill an omitted archive positional with <game-dir>\\<default for the subcommand>.

    survey --ttdb: bare flag -> <archive dir>\\data\\ttdb; a relative directory that
    only exists under the game dir (e.g. `pack\\core_restofworld\\data\\ttdb`) resolves there.
    """
    gd = args.game_dir
    args.rpf = gta6_paths.resolve_archive(args.rpf, gd, DEFAULT_ARCHIVES[args.cmd])
    if getattr(args, "ttdb", ""):
        if args.ttdb == _BARE:
            args.ttdb = default_ttdb_dir(args.rpf)
        else:
            args.ttdb = gta6_paths.resolve_archive(args.ttdb, gd, "")


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Inspect RAGE 9 pack RPF9 archives, PRD0 localization tables, GridAtlasInfo, and ptxFxList VFX."
    )
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_surv = sub.add_parser("survey", help="Classify RPF9 headers, nested RPF9s, magics, zlib payloads, and SSetupData")
    p_surv.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["survey"], ".rpf archive"))
    p_surv.add_argument("--max-mb", type=int, default=0, help="Max MB to scan (0 = full file)")
    p_surv.add_argument("--zlib-stride", type=int, default=1, help="Sample zlib every N 16MB chunks (default 1)")
    p_surv.add_argument("--zlib-per-chunk", type=int, default=500, help="Max zlib streams classified per chunk (0 = unlimited)")
    p_surv.add_argument("--ttdb", nargs="?", const=_BARE, default="", metavar="DIR",
                        help="Optional pack/*/data/ttdb directory to scan for RDS5 .ttpf files "
                             "(bare flag: <archive dir>\\data\\ttdb)")
    p_surv.add_argument("--json", action="store_true", help="Output JSON")
    gta6_paths.add_game_dir_arg(p_surv, suppress=True)

    p_txt = sub.add_parser("text", help="Locate & inspect RAGE 9 PRD0 Swiss-table localization archives")
    p_txt.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["text"], ".rpf archive containing localization RPF9s"))
    p_txt.add_argument("--lang-index", type=int, default=None, help="Only inspect a specific 0-based language archive index")
    p_txt.add_argument("--sample", type=int, default=0, help="Show up to N short sample entries per language")
    p_txt.add_argument("--lookup", default="", help="Lookup a 32-bit text label hash (e.g. 0x1853B00E)")
    p_txt.add_argument("--json", action="store_true", help="Output JSON")
    gta6_paths.add_game_dir_arg(p_txt, suppress=True)

    p_grid = sub.add_parser("grid-atlas", help="Parse GridAtlasInfo XMLs and optional ContentChangeSetDef metadata")
    p_grid.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["grid-atlas"], ".rpf archive"))
    p_grid.add_argument("--max-mb", type=int, default=0, help="Max MB to scan (0 = full file)")
    p_grid.add_argument("--changesets", action="store_true", help="Also list ContentChangeSetDef IDs")
    p_grid.add_argument("--json", action="store_true", help="Output JSON")
    gta6_paths.add_game_dir_arg(p_grid, suppress=True)

    p_ptfx = sub.add_parser("ptfx", help="Locate & inspect rage::ptxFxList (.ypt) particle/VFX resources")
    p_ptfx.add_argument("rpf", nargs="?", help=gta6_paths.archive_help(DEFAULT_ARCHIVES["ptfx"], ".rpf archive"))
    p_ptfx.add_argument("--offset", default="0", help="Start scan offset (hex or decimal, e.g. 0xB07000 for fxlists.rpf)")
    p_ptfx.add_argument("--max-mb", type=int, default=32, help="Max MB to scan from offset (0 = to EOF)")
    p_ptfx.add_argument("--name", default="", help="Filter by fxlist name substring")
    p_ptfx.add_argument("--detail", action="store_true", help="List effect & emitter rule names/hashes")
    p_ptfx.add_argument("--limit", type=int, default=0, help="Max fxlists to return (0 = unlimited)")
    p_ptfx.add_argument("--json", action="store_true", help="Output JSON")
    gta6_paths.add_game_dir_arg(p_ptfx, suppress=True)

    args = ap.parse_args()
    resolve_paths(args)
    if args.cmd == "survey":
        return cmd_survey(args)
    if args.cmd == "text":
        return cmd_text(args)
    if args.cmd == "grid-atlas":
        return cmd_grid_atlas(args)
    if args.cmd == "ptfx":
        return cmd_ptfx(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
