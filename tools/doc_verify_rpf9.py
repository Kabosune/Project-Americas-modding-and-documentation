#!/usr/bin/env python3
"""
Re-runnable verification commands for docs/rpf9.md and docs/world_and_mounts.md.

Every subcommand is read-only: it parses only the plaintext 64-byte RPF9 header,
scans archives for *unencrypted* payload signatures (zlib `78 DA`, nested `9FPR`),
and reads GDK package metadata files. It never touches or decrypts the
encrypted RPF9 TOC beyond reporting whether its first 32 bytes are identical
across archives. Large archives are streamed in chunks (never read whole).

Subcommands:
  headers     Dump all 64-byte RPF9 headers (22 archives) + invariant checks.
  layout      Header-region / first-payload boundary checks for one archive.
  nested      Find nested `9FPR` magics in archives (streamed).
  zlib-scan   Count intact zlib streams, XML root tags, CDataFileMgr fileTypes,
              and claimed VFS path substrings (streamed, BOM-aware).
  gdk         Verify Xbox GDK package metadata claims (MicrosoftGame.Config,
              microsoft_gameconfig.bin, resources.pri, layout XML, Catalog000.bin,
              gameos.xvd).

Python 3.13 standard library only.
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from typing import Dict, Iterator, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

DEFAULT_GAME_DIR = os.environ.get("GTA6_DIR", r"D:\Games\GTA6")
DEFAULT_OUT = r"D:\GTA6-work\T004a"

RPF9_MAGIC = b"9FPR"
CHUNK = 64 * 1024 * 1024
MAX_STREAM_OUT = 32 * 1024 * 1024  # cap on decompressed bytes per zlib stream

# VFS path substrings claimed in docs/world_and_mounts.md section 1.
CLAIMED_VFS_SUBSTRINGS = [
    "platform:/levels/americas/map/",
    "platform:/levels/americas/props/",
    "platform:/levels/americas/interiors/",
    "platform:/levels/americas/gameshapes/",
    "platform:/levels/americas/navmeshes/",
    "platform:/levels/americas/dynamicmapscenes/",
    "platform:/levels/americas/ai/",
    "platform:/levels/americas/water/",
    "platform:/anim/ingame/gameplay/",
    "platform:/anim/motions/gameplay/",
    "platform:/anim/megadictionaries/gameplay/",
    "platform:/anim/animscenes/",
    "common:/data/levels/americas/",
    "common:/data/levels/americas/area.meta",
    "common:/data/levels/americas/interiors.meta",
    "common:/data/levels/americas/ip.meta",
    "common:/data/levels/americas/navmesh.meta",
    "common:/data/levels/americas/props.meta",
    "common:/data/levels/americas/terrain_island_01.meta",
    "common:/data/levels/americas/water/content_water.meta",
    "common:/data/timecycle/",
    "common:/data/timecycle/TC_Files.meta",
    "common:/data/timecycle/W_HIGHPRESSURE.XML",
    "common:/data/timecycle/W_SUNNY.XML",
    "$(target)/data/lang/american_final.rpf",
    "$(target)/data/lang/brazilian_final.rpf",
    "$(common)/movies/TV/SPRT/",
]


# ---------------------------------------------------------------------------
# Archive enumeration + header parsing
# ---------------------------------------------------------------------------

def list_archives(game_dir: str) -> List[str]:
    """Return relative paths of all top-level `.rpf` files: root + pack/<name>/*.rpf."""
    out: List[str] = []
    for fn in sorted(os.listdir(game_dir)):
        if fn.lower().endswith(".rpf"):
            out.append(fn)
    pack = os.path.join(game_dir, "pack")
    if os.path.isdir(pack):
        for root, _, files in os.walk(pack):
            for fn in sorted(files):
                if fn.lower().endswith(".rpf"):
                    out.append(os.path.relpath(os.path.join(root, fn), game_dir))
    return out


def parse_header(buf: bytes) -> Dict[str, object]:
    u = struct.unpack_from("<12I", buf, 0)
    return {
        "magic": buf[:4],
        "u1": u[1],
        "u2": u[2],
        "u3": u[3],
        "archive_id": (u[5] << 32) | u[4],
        "const_a": u[6],
        "const_b": u[7],
        "sub_flags": u[8],
        "entry_count": u[9],
        "key_id": u[10],
        "version_flags": u[11],
        "reserved": buf[0x30:0x40],
        "toc32": buf[0x40:0x60],
    }


def read_header(path: str) -> Dict[str, object]:
    with open(path, "rb") as f:
        buf = f.read(0x60)
    if len(buf) < 0x60:
        raise ValueError(f"{path}: shorter than 0x60 bytes")
    h = parse_header(buf)
    h["size"] = os.path.getsize(path)
    return h


def align(v: int, a: int) -> int:
    return (v + a - 1) // a * a


# ---------------------------------------------------------------------------
# headers
# ---------------------------------------------------------------------------

def cmd_headers(args: argparse.Namespace) -> int:
    rels = list_archives(args.game_dir)
    rows: List[Tuple[str, Dict[str, object]]] = [(r, read_header(os.path.join(args.game_dir, r))) for r in rels]
    print(f"Top-level RPF archives: {len(rows)} "
          f"(root={sum(1 for r, _ in rows if os.sep not in r)}, pack={sum(1 for r, _ in rows if os.sep in r)})")
    print(f"{'archive':52s} {'u1':>8s} {'u2':>8s} {'u3':>8s} {'sub_flags':>10s} {'entries':>7s} "
          f"{'key_id':>10s} {'ver_flags':>10s}")
    for rel, h in rows:
        print(f"{rel:52s} {h['u1']:08X} {h['u2']:08X} {h['u3']:08X} 0x{h['sub_flags']:08X} "
              f"{h['entry_count']:7d} 0x{h['key_id']:08X} 0x{h['version_flags']:08X}")

    def dist(field: str) -> Counter:
        return Counter(h[field] for _, h in rows)

    n = len(rows)
    print("\nInvariant checks:")
    print(f"  magic == '9FPR'                 : {sum(1 for _, h in rows if h['magic'] == RPF9_MAGIC)}/{n}")
    print(f"  u1, u2, u3 all 16-byte aligned  : {sum(1 for _, h in rows if h['u1'] % 16 == 0 and h['u2'] % 16 == 0 and h['u3'] % 16 == 0)}/{n}")
    print(f"  u2 < u1                         : {sum(1 for _, h in rows if h['u2'] < h['u1'])}/{n}")
    print(f"  u1 + u3 <= file size            : {sum(1 for _, h in rows if h['u1'] + h['u3'] <= h['size'])}/{n}")
    res_ok = sum(1 for _, h in rows if h["reserved"] == struct.pack("<I", 0x10) + b"\x00" * 12)
    print(f"  +0x30 == 10 00 00 00 + 12x 00   : {res_ok}/{n}")
    ids = Counter(h["archive_id"] for _, h in rows)
    print(f"  distinct archive_id (+0x10, u64): {len(ids)}/{n}")
    print("\nValue distributions:")
    for field in ("const_a", "const_b", "sub_flags", "version_flags", "key_id"):
        d = dist(field)
        print(f"  {field:14s}: " + ", ".join(f"0x{k:08X} x{v}" for k, v in sorted(d.items())))
    ec = [h["entry_count"] for _, h in rows]
    print(f"  entry_count   : min={min(ec)} max={max(ec)}")

    print("\nkey_id -> archives:")
    by_key: Dict[int, List[str]] = {}
    for rel, h in rows:
        by_key.setdefault(int(h["key_id"]), []).append(os.path.basename(rel))
    for k, names in sorted(by_key.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        print(f"  0x{k:08X} ({len(names)}): {', '.join(names)}")

    toc = Counter(h["toc32"] for _, h in rows)
    print(f"\nEncrypted-TOC prefix +0x40..+0x5F: {len(toc)} distinct value(s) across {n} archives")
    for v, c in toc.most_common():
        print(f"  x{c}: {v[:16].hex(' ')}")
        print(f"       {v[16:].hex(' ')}")
    toc16 = Counter(h["toc32"][:16] for _, h in rows)
    print(f"  (first 16 bytes only: {len(toc16)} distinct)")
    return 0


# ---------------------------------------------------------------------------
# layout
# ---------------------------------------------------------------------------

def classify(b: bytes) -> str:
    if b[:2] == b"\x78\xda":
        return "zlib 78 DA"
    if b[:4] == RPF9_MAGIC:
        return "9FPR"
    if b[:4] == b"SGD5":
        return "SGD5"
    return "other"


def cmd_layout(args: argparse.Namespace) -> int:
    n_gap_zero = n_total = n_before_u1 = n_in_u3 = n_probed = 0
    for rpf in (args.rpf or list_archives(args.game_dir)):
        path = rpf if os.path.isabs(rpf) else os.path.join(args.game_dir, rpf)
        h = read_header(path)
        u1, u2, u3, size = int(h["u1"]), int(h["u2"]), int(h["u3"]), int(h["size"])
        end = u1 + u3
        a4k = align(end, 0x1000)
        with open(path, "rb") as f:
            f.seek(end)
            gap = f.read(max(0, min(a4k, size) - end))
            f.seek(a4k)
            first = f.read(16)
            f.seek(u1)
            at_u1 = f.read(16)
        gap_zero = gap.count(0) == len(gap)
        n_total += 1
        n_gap_zero += gap_zero
        # earliest recognisable plaintext payload within the first --probe-mb MB
        probe = args.probe_mb * 1024 * 1024
        first_z = next((r.offset for r in iter_zlib_streams(path, probe) if r.eof), None)
        first_n = next((o for o in iter_find(path, RPF9_MAGIC, probe) if o != 0), None)
        cands = [o for o in (first_z, first_n) if o is not None]
        first_payload = min(cands) if cands else None
        print(f"{os.path.basename(path)}: size=0x{size:X} u1=0x{u1:X} u2=0x{u2:X} u3=0x{u3:X}")
        print(f"  u1+u3 = 0x{end:X}; align4096(u1+u3) = 0x{a4k:X}")
        print(f"  bytes [u1+u3, align4096) all zero: {gap_zero} ({len(gap)} bytes)")
        print(f"  first 4 bytes at u1: {at_u1[:4].hex(' ')} ({classify(at_u1)})")
        if a4k < size:
            print(f"  first 4 bytes at align4096(u1+u3): {first[:4].hex(' ')} ({classify(first)})")
        else:
            print("  align4096(u1+u3) >= file size (no payload after header region)")
        fz = f"0x{first_z:X}" if first_z is not None else "none"
        fn = f"0x{first_n:X}" if first_n is not None else "none"
        print(f"  first intact zlib stream: {fz}; first raw '9FPR' magic after +0: {fn} (within first {args.probe_mb} MB)")
        if first_payload is not None:
            rel = "== u1" if first_payload == u1 else ("< u1 (!)" if first_payload < u1 else
                  ("in [u1, u1+u3)" if first_payload < end else ">= u1+u3"))
            print(f"  earliest plaintext payload 0x{first_payload:X}: {rel}")
            n_before_u1 += first_payload < u1
            n_in_u3 += u1 <= first_payload < end
            n_probed += 1
    print(f"Archives whose [u1+u3, align4096(u1+u3)) gap is all zero: {n_gap_zero}/{n_total}")
    print(f"Archives with a plaintext payload found: {n_probed}/{n_total}; earliest payload < u1: {n_before_u1}; "
          f"earliest payload in [u1, u1+u3): {n_in_u3}")
    return 0


# ---------------------------------------------------------------------------
# nested
# ---------------------------------------------------------------------------

def iter_find(path: str, needle: bytes, max_bytes: int = 0) -> Iterator[int]:
    """Yield absolute offsets of `needle` in a file, streamed in CHUNK blocks."""
    size = os.path.getsize(path)
    limit = min(size, max_bytes) if max_bytes > 0 else size
    ov = len(needle) - 1
    with open(path, "rb") as f:
        base = 0
        tail = b""
        while base < limit:
            blk = f.read(min(CHUNK, limit - base))
            if not blk:
                break
            buf = tail + blk
            start = base - len(tail)
            p = 0
            while True:
                i = buf.find(needle, p)
                if i < 0:
                    break
                yield start + i
                p = i + 1
            tail = buf[-ov:] if ov else b""
            base += len(blk)


def cmd_nested(args: argparse.Namespace) -> int:
    rels = args.rpf or list_archives(args.game_dir)
    max_bytes = args.max_mb * 1024 * 1024
    total_nested = total_aligned = n_with = 0
    all_valid: List[Dict[str, object]] = []
    top_prefix = read_header(os.path.join(args.game_dir, "common.rpf"))["toc32"] if os.path.isfile(
        os.path.join(args.game_dir, "common.rpf")) else None
    for rel in rels:
        path = rel if os.path.isabs(rel) else os.path.join(args.game_dir, rel)
        hits = [o for o in iter_find(path, RPF9_MAGIC, max_bytes) if o != 0]
        valid: List[Tuple[int, Dict[str, object]]] = []
        with open(path, "rb") as f:
            for o in hits:
                f.seek(o)
                buf = f.read(0x60)
                if len(buf) < 0x60:
                    continue
                h = parse_header(buf)
                # A real nested header carries the same constants as top-level ones.
                if h["const_a"] == 0x00047A00 and h["const_b"] == 0x150:
                    valid.append((o, h))
        aligned = sum(1 for o, _ in valid if o % 0x1000 == 0)
        total_nested += len(valid)
        total_aligned += aligned
        n_with += bool(valid)
        all_valid.extend(h for _, h in valid)
        scanned = min(os.path.getsize(path), max_bytes) if max_bytes else os.path.getsize(path)
        print(f"{os.path.basename(path)}: scanned {scanned/1024/1024:.2f} MB, raw '9FPR' hits (excl. +0)={len(hits)}, "
              f"nested headers={len(valid)} (0x1000-aligned {aligned}/{len(valid)})")
        for o, h in valid[: args.limit]:
            print(f"    +0x{o:X}  entries={h['entry_count']}  key_id=0x{h['key_id']:08X}  "
                  f"ver=0x{h['version_flags']:08X}  sub=0x{h['sub_flags']:08X}")
    print(f"Total nested RPF9 headers: {total_nested} "
          f"(0x1000-aligned absolute offset: {total_aligned}/{total_nested}; "
          f"archives containing any: {n_with}/{len(rels)})")
    if all_valid:
        for field in ("key_id", "sub_flags", "version_flags"):
            d = Counter(h[field] for h in all_valid)
            print(f"  nested {field:13s}: " + ", ".join(f"0x{k:08X} x{v}" for k, v in sorted(d.items())))
        ok = sum(1 for h in all_valid if h["reserved"] == struct.pack("<I", 0x10) + b"\x00" * 12)
        print(f"  nested +0x30 == 10 00 00 00 + 12x 00: {ok}/{len(all_valid)}")
        if top_prefix is not None:
            same = sum(1 for h in all_valid if h["toc32"] == top_prefix)
            print(f"  nested +0x40..+0x5F identical to top-level prefix: {same}/{len(all_valid)}")
    return 0


# ---------------------------------------------------------------------------
# zlib-scan
# ---------------------------------------------------------------------------

class StreamResult:
    __slots__ = ("offset", "eof", "in_len", "out")

    def __init__(self, offset: int, eof: bool, in_len: int, out: bytes) -> None:
        self.offset = offset
        self.eof = eof
        self.in_len = in_len
        self.out = out


def try_zlib(f, buf: bytes, i: int, abs_off: int, size: int) -> Optional[StreamResult]:
    """Try to inflate a zlib stream starting at buf[i]; continue reading from `f` past buf end if needed."""
    d = zlib.decompressobj()
    mv = memoryview(buf)
    parts: List[bytes] = []
    out_len = 0
    consumed = 0
    pos = i  # position within buf, then absolute file position once past buf
    in_buf = True
    piece = 64 * 1024
    while not d.eof and out_len < MAX_STREAM_OUT:
        if in_buf:
            if pos >= len(buf):
                in_buf = False
                pos = abs_off + (len(buf) - i)
                continue
            more = mv[pos:pos + piece]
            pos += len(more)
        else:
            if pos >= size:
                break
            f.seek(pos)
            more = f.read(1024 * 1024)
            if not more:
                break
            pos += len(more)
        try:
            chunk = d.decompress(more, MAX_STREAM_OUT - out_len)
        except zlib.error:
            return None
        parts.append(chunk)
        out_len += len(chunk)
        consumed += len(more) - len(d.unused_data) - len(d.unconsumed_tail)
        if d.unconsumed_tail:
            break  # output cap reached
        piece = 1024 * 1024
    return StreamResult(abs_off, d.eof, consumed, b"".join(parts))


def iter_zlib_streams(path: str, max_bytes: int = 0, skip_inside: bool = True) -> Iterator[StreamResult]:
    """Yield every `78 DA` position that inflates without error (eof or truncated), streamed.

    With skip_inside=True, positions inside an already-inflated intact stream are skipped
    (i.e. intact streams are counted non-overlapping).
    """
    size = os.path.getsize(path)
    limit = min(size, max_bytes) if max_bytes > 0 else size
    with open(path, "rb") as f, open(path, "rb") as g:
        base = 0
        skip_until = 0
        while base < limit:
            f.seek(base)
            buf = f.read(min(CHUNK + 1, limit - base))
            if len(buf) < 2:
                break
            p = 0
            scan_end = min(CHUNK, len(buf) - 1)
            while True:
                i = buf.find(b"\x78\xda", p, scan_end + 1)
                if i < 0 or i >= scan_end:
                    break
                p = i + 1
                abs_off = base + i
                if abs_off < skip_until:
                    continue
                r = try_zlib(g, buf, i, abs_off, size)
                if r is None:
                    continue
                if r.eof and skip_inside:
                    skip_until = abs_off + r.in_len
                yield r
            base += CHUNK


def xml_root(out: bytes) -> Optional[str]:
    s = out[:4096]
    if s.startswith(b"\xef\xbb\xbf"):
        s = s[3:]
    s = s.lstrip()
    if not s.startswith(b"<"):
        return None
    txt = s.decode("utf-8", "replace")
    txt = re.sub(r"^<\?xml[^>]*\?>\s*", "", txt)
    txt = re.sub(r"<!--.*?-->\s*", "", txt, flags=re.S)
    m = re.match(r"<([A-Za-z_][A-Za-z0-9_:.-]*)[\s/>]", txt)
    return m.group(1) if m else "?"


def cmd_zlib_scan(args: argparse.Namespace) -> int:
    if args.all:
        rels = list_archives(args.game_dir)
    else:
        rels = args.rpf
    if not rels:
        print("No archives given (pass RPF paths or --all).")
        return 2
    max_bytes = args.max_mb * 1024 * 1024
    g_ft: Counter = Counter()
    g_roots: Counter = Counter()
    g_filenames: set = set()
    g_pairs: set = set()
    all_text: List[str] = []
    tsv = None
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        tsv = open(os.path.join(args.out, "zlib_scan.tsv"), "w", encoding="utf-8")
        tsv.write("archive\toffset\teof\tin_len\tout_len\txml_root\tfileTypes\n")
    for rel in rels:
        path = rel if os.path.isabs(rel) else os.path.join(args.game_dir, rel)
        name = os.path.basename(path)
        n_ok = n_eof = n_xml = n_xml_eof = n_bom = 0
        roots: Counter = Counter()
        ft: Counter = Counter()
        grep_hits: Counter = Counter()
        for r in iter_zlib_streams(path, max_bytes, skip_inside=not args.overlapping):
            n_ok += 1
            n_eof += r.eof
            root = xml_root(r.out) if r.eof else None
            fts: List[str] = []
            if root is not None:
                n_xml += 1
                n_xml_eof += r.eof
                n_bom += r.out.startswith(b"\xef\xbb\xbf")
                roots[root] += 1
                txt = r.out.decode("utf-8", "replace")
                fts = re.findall(r"<fileType>\s*([^<\s]+)\s*</fileType>", txt)
                ft.update(fts)
                g_filenames.update(re.findall(r"<filename>\s*([^<]+?)\s*</filename>", txt))
                for item in re.findall(r"<Item>(.*?)</Item>", txt, flags=re.S):
                    mf = re.search(r"<filename>\s*([^<]+?)\s*</filename>", item)
                    mt = re.search(r"<fileType>\s*([^<\s]+)\s*</fileType>", item)
                    if mf and mt:
                        g_pairs.add((mt.group(1), mf.group(1).lower()))
                if args.check_vfs:
                    all_text.append(txt)
                low = txt.lower()
                for gpat in args.grep:
                    grep_hits[gpat] += low.count(gpat.lower())
            if tsv:
                tsv.write(f"{rel}\t0x{r.offset:X}\t{int(r.eof)}\t{r.in_len}\t{len(r.out)}\t{root or ''}\t"
                          + " ".join(f"{k}x{v}" for k, v in Counter(fts).most_common()) + "\n")
        scanned = min(os.path.getsize(path), max_bytes) if max_bytes else os.path.getsize(path)
        print(f"{name}: scanned {scanned/1024/1024:.2f} MB; zlib streams inflating w/o error={n_ok}, "
              f"intact (eof)={n_eof}; intact XML={n_xml} (UTF-8 BOM {n_bom}); <fileType> entries={sum(ft.values())}")
        for gpat in args.grep:
            print(f"    substring {gpat!r} in intact XML text: {grep_hits[gpat]}")
        if args.verbose:
            for t, c in roots.most_common(args.top):
                print(f"    <{t}> {c}")
        g_ft.update(ft)
        g_roots.update(roots)

    print(f"\nTotal intact XML streams: {sum(g_roots.values())} ({len(g_roots)} distinct root tags)")
    print("Root tags (top):")
    for t, c in g_roots.most_common(args.top):
        print(f"  {t:48s} {c}")
    uniq = Counter(t for t, _ in g_pairs)
    print(f"\nCDataFileMgr <fileType> values: {len(g_ft)} distinct, {sum(g_ft.values())} entries "
          f"({len(g_pairs)} distinct (fileType, filename) pairs)")
    print(f"  {'fileType':48s} {'entries':>7s} {'distinct filenames':>18s}")
    for t, c in g_ft.most_common(args.top):
        print(f"  {t:48s} {c:7d} {uniq.get(t, 0):18d}")
    print(f"\n<filename> entries (distinct): {len(g_filenames)}")
    pref = Counter((fn.split(":/")[0] + ":/") if ":/" in fn else (fn.split("/")[0] + "/") for fn in g_filenames)
    print("  prefixes: " + ", ".join(f"{k} x{v}" for k, v in pref.most_common()))
    levels = Counter(m.group(1).lower() for fn in g_filenames for m in [re.search(r"levels/([^/]+)/", fn)] if m)
    print("  level names in 'levels/<name>/' filenames: " + ", ".join(f"{k} x{v}" for k, v in levels.most_common()))
    if args.check_vfs:
        blob = "\n".join(all_text).lower()
        print("\nClaimed VFS substrings (docs/world_and_mounts.md section 1), case-insensitive, in intact XML text:")
        for s in CLAIMED_VFS_SUBSTRINGS:
            c = blob.count(s.lower())
            print(f"  {'OK ' if c else 'MISSING'} {c:6d}  {s}")
    if tsv:
        tsv.close()
        print(f"\nPer-stream TSV written to {os.path.join(args.out, 'zlib_scan.tsv')}")
    return 0


# ---------------------------------------------------------------------------
# gdk
# ---------------------------------------------------------------------------

def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def cmd_gdk(args: argparse.Namespace) -> int:
    gd = args.game_dir
    cfg = os.path.join(gd, "MicrosoftGame.Config")
    if os.path.isfile(cfg):
        root = ET.parse(cfg).getroot()
        print(f"MicrosoftGame.Config ({os.path.getsize(cfg)} bytes), root <{_localname(root.tag)}>:")
        wanted = {"TitleId", "StoreId", "PersistentLocalStorage", "SizeMB", "Identity", "SMTEnabled",
                  "Executable"}
        for el in root.iter():
            ln = _localname(el.tag)
            if ln in wanted or "Memory" in ln:
                attrs = " ".join(f"{_localname(k)}={v!r}" for k, v in el.attrib.items()
                                 if _localname(k) in ("Name", "Version", "Publisher", "TargetDeviceFamily", "Id"))
                text = (el.text or "").strip()
                print(f"  <{ln}> {attrs} {text!r}" if text else f"  <{ln}> {attrs}")
    else:
        print("MicrosoftGame.Config: missing")

    def magic(fn: str, n: int = 8) -> Tuple[int, bytes]:
        p = os.path.join(gd, fn)
        if not os.path.isfile(p):
            return -1, b""
        with open(p, "rb") as f:
            return os.path.getsize(p), f.read(n)

    sz, m = magic("microsoft_gameconfig.bin")
    print(f"\nmicrosoft_gameconfig.bin: size={sz} magic={m[:4]!r}")
    p = os.path.join(gd, "microsoft_gameconfig.bin")
    if sz > 0:
        with open(p, "rb") as f:
            data = f.read()
        print(f"  UTF-16LE 'GameConfigRegRWVersion' present: {'GameConfigRegRWVersion'.encode('utf-16-le') in data}"
              f"; ASCII: {b'GameConfigRegRWVersion' in data}")

    sz, m = magic("resources.pri", 16)
    print(f"\nresources.pri: size={sz} magic={m[:8]!r}")
    if sz > 0:
        with open(os.path.join(gd, "resources.pri"), "rb") as f:
            data = f.read()
        hits = set()
        for enc in ("utf-16-le", "ascii"):
            for mm in re.finditer(re.escape("ms-appx://".encode(enc)) + (rb"(?:[\x20-\x7e]\x00){1,80}" if enc != "ascii" else rb"[\x20-\x7e]{1,80}"), data):
                hits.add(mm.group(0).decode(enc, "replace"))
        print(f"  ms-appx:// strings: {sorted(hits)}")
        pngs = set(mm.group(0).decode("ascii") for mm in re.finditer(rb"[\x21-\x7e]{1,80}\.png", data))
        print(f"  *.png strings (ASCII): {len(pngs)} distinct: {sorted(pngs)}")

    for fn in sorted(os.listdir(gd)):
        if fn.startswith("layout_") and fn.endswith(".xml"):
            with open(os.path.join(gd, fn), "r", encoding="utf-8", errors="replace") as f:
                txt = f.read()
            ids = [int(x) for x in re.findall(r'<Chunk\s+Id="(\d+)"', txt)]
            core = sorted(i for i in ids if i < 2000)
            ext = sorted(i for i in ids if i >= 2000)
            print(f"\n{fn}: {len(ids)} chunks; ids<2000: {len(core)} ({min(core) if core else '-'}..{max(core) if core else '-'}); "
                  f"ids>=2000: {len(ext)} ({min(ext) if ext else '-'}..{max(ext) if ext else '-'})")
            # file names per chunk (directory attributes, which end in a backslash, are skipped)
            for cid, body in re.findall(r'<Chunk\s+Id="(\d+)"[^>]*>(.*?)</Chunk>', txt, flags=re.S):
                files = [x for x in re.findall(r'(?:Include|Name|Path)="([^"]+)"', body) if not x.endswith("\\")]
                print(f"  chunk {cid}: {len(files)} file(s): {', '.join(files[:8])}{' ...' if len(files) > 8 else ''}")

    sz, m = magic("Catalog000.bin", 0x100)
    if sz > 0:
        pe = b"?"
        if m[:2] == b"MZ":
            lfanew = struct.unpack_from("<I", m, 0x3C)[0]
            with open(os.path.join(gd, "Catalog000.bin"), "rb") as f:
                f.seek(lfanew)
                pe = f.read(4)
        print(f"\nCatalog000.bin: size={sz:,} bytes; magic={m[:2]!r}; PE sig={pe!r}")

    p = os.path.join(gd, "gameos.xvd")
    if os.path.isfile(p):
        sz = os.path.getsize(p)
        with open(p, "rb") as f:
            f.seek(0x200)
            xm = f.read(8)
        ascii_hits = sum(1 for _ in iter_find(p, b"Microsoft.GameOs"))
        u16_hits = sum(1 for _ in iter_find(p, "Microsoft.GameOs".encode("utf-16-le")))
        print(f"\ngameos.xvd: size={sz:,} bytes ({sz/1024/1024:.2f} MiB, {sz/1e6:.2f} MB); +0x200 magic={xm!r}")
        print(f"  'Microsoft.GameOs' occurrences inside gameos.xvd: ASCII={ascii_hits}, UTF-16LE={u16_hits}")

    p = os.path.join(gd, "appxmanifest.xml")
    if os.path.isfile(p):
        root = ET.parse(p).getroot()
        print(f"\nappxmanifest.xml ({os.path.getsize(p)} bytes):")
        for el in root.iter():
            ln = _localname(el.tag)
            if ln in ("OSPackageDependency", "TargetDeviceFamily", "PackageDependency"):
                attrs = " ".join(f"{_localname(k)}={v!r}" for k, v in el.attrib.items())
                print(f"  <{ln}> {attrs}")
    return 0


# ---------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Verification commands for docs/rpf9.md and docs/world_and_mounts.md (read-only)."
    )
    ap.add_argument("--game-dir", default=DEFAULT_GAME_DIR,
                    help="GTA VI install dir (default: env GTA6_DIR else D:\\Games\\GTA6)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("headers", help="Dump all top-level RPF9 64-byte headers + invariant checks.")
    p.set_defaults(func=cmd_headers)

    p = sub.add_parser("layout", help="Header-region / first-payload boundary checks.")
    p.add_argument("rpf", nargs="*", help="Archive path(s), absolute or relative to --game-dir (none = all)")
    p.add_argument("--probe-mb", type=int, default=64, help="MB scanned per archive for the earliest payload")
    p.set_defaults(func=cmd_layout)

    p = sub.add_parser("nested", help="Find nested 9FPR headers (streamed). No args = all archives.")
    p.add_argument("rpf", nargs="*")
    p.add_argument("--max-mb", type=int, default=0, help="Scan at most this many MB per archive (0 = all)")
    p.add_argument("--limit", type=int, default=20, help="Nested headers to print per archive")
    p.set_defaults(func=cmd_nested)

    p = sub.add_parser("zlib-scan", help="Count intact zlib streams / XML roots / fileTypes (streamed).")
    p.add_argument("rpf", nargs="*")
    p.add_argument("--all", action="store_true", help="Scan all 22 top-level archives (150 GB; slow)")
    p.add_argument("--max-mb", type=int, default=0, help="Scan at most this many MB per archive (0 = all)")
    p.add_argument("--overlapping", action="store_true",
                   help="Also try 78 DA positions inside already-inflated streams")
    p.add_argument("--check-vfs", action="store_true", help="Check VFS path substrings claimed in world_and_mounts.md")
    p.add_argument("--grep", action="append", default=[],
                   help="Count case-insensitive occurrences of this substring in each archive's XML (repeatable)")
    p.add_argument("--top", type=int, default=40)
    p.add_argument("--verbose", "-v", action="store_true", help="Per-archive root-tag breakdown")
    p.add_argument("--out", default="", help=f"Write per-stream TSV here (e.g. {DEFAULT_OUT})")
    p.set_defaults(func=cmd_zlib_scan)

    p = sub.add_parser("gdk", help="Verify Xbox GDK package metadata claims.")
    p.set_defaults(func=cmd_gdk)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
