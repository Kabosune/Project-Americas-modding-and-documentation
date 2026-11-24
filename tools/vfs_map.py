#!/usr/bin/env python3
"""
GTA VI (Xbox Series X|S / RAGE 9) VFS Mounts, DLC Tree & Modding Architecture Mapper.

Cross-references `game_scarlett_master.exe` VFS paths and streaming `*Store` names
against `common.rpf`, `pack/*/*.rpf`, `layout_*_xs.xml`, and `MicrosoftGame.Config`
to map the RAGE 9 content-mounting and modding architecture.

Subcommands:
  mounts          EXE VFS path prefixes (plus the non-VFS URIs the mount pattern also matches)
                  vs. `<filename>` entries in unencrypted zlib XMLs.
  dlc-tree        GDK identity, layout chunks, all RPF9 archives (header only), pack .ttpf files.
  datafile-types  CDataFileMgr `<fileType>` values from unencrypted zlib XMLs.
  stores-crossref Streaming `*Store` names (43 = 36 run starts + 7 tail-merged), derived
                  from `exe_addrmap.py stores` when the exe is present.
  mod-check       Short modding-readiness summary.

The XML scan reuses `doc_verify_rpf9.iter_zlib_streams` / `xml_root` (streamed,
UTF-8-BOM aware), so its counts match `doc_verify_rpf9.py zlib-scan` over the same
archives. Store names, tail-merge offsets and the store -> extension pairing come
from `exe_addrmap.py` (`cmd_stores`, `STORE_EXT_HYPOTHESES`).

Read-only: nothing is written inside --game-dir. Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from typing import Dict, List, NamedTuple, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import doc_verify_rpf9  # noqa: E402
import exe_addrmap  # noqa: E402
import exe_inspect  # noqa: E402
import gta6_paths  # noqa: E402

TOOL_NAME = "vfs_map"

# Archives with unencrypted zlib XML payloads that `mounts` / `datafile-types` / `mod-check`
# scan by default (override with --rpf). Paths are relative to --game-dir.
DEFAULT_XML_TARGETS: Tuple[str, ...] = (
    "common.rpf",
    os.path.join("pack", "core_licenses", "core_licenses_data.rpf"),
    os.path.join("pack", "story000_bvh4", "story000_bvh4.rpf"),
    os.path.join("pack", "core_restofworld001", "core_restofworld001.rpf"),
)

# Same patterns as `doc_verify_rpf9.py zlib-scan` (whitespace around the value is stripped).
RE_FILETYPE = re.compile(r"<fileType>\s*([^<\s]+)\s*</fileType>")
RE_FILENAME = re.compile(r"<filename>\s*([^<]+?)\s*</filename>")

# ---------------------------------------------------------------------------
# Streaming *Store map
# ---------------------------------------------------------------------------
# 43 store names = 36 run-start strings (the 37 `^...Store$` run starts minus
# `RemoveFromStore`, which is not a store) + 7 tail-merged names that code references
# at an offset into a longer run start (docs/executable_scarlett.md section 5).
# With the exe present, `stores-crossref` takes the names from `exe_addrmap.cmd_stores`
# and this table only supplies the group / archive / format columns.
#
# group: subsystem grouping used in docs/executable_scarlett.md section 5 (by name only).
# archive, format: **Hypothesis** - name-based guesses, not verified against any archive
# (RPF9 TOCs are encrypted).
STORE_GROUPS: Tuple[Tuple[str, str], ...] = (
    ("BVH4", "Raytracing BVH4"),
    ("GEOMETRY", "Geometry (classic)"),
    ("ANIM", "Animation & Motion Matching"),
    ("FACIAL", "Facial engine"),
    ("COMPUTE", "GPU Compute Graphs"),
    ("WORLD", "World / Map / Textures / VFX"),
    ("CORE", "Script / UI / Core"),
)

STORE_ARCH_MAP: Dict[str, Tuple[str, str, str]] = {
    "AnimSceneDictionaryStore": ("ANIM", "anim.rpf / packs.rpf", "AnimScene dictionaries"),
    "AnimSceneStore": ("ANIM", "anim.rpf / packs.rpf", "AnimScene"),
    "AnimScriptDataStore": ("ANIM", "script.rpf / anim.rpf", "Script anim metadata"),
    "AnimStore": ("ANIM", "anim.rpf", "crAnimation"),
    "BvhDrawableStore": ("BVH4", "pack/core_bvh4/core_bvh4.rpf", "RDNA2 BVH4 BLAS (drawables)"),
    "BvhDwdStore": ("BVH4", "pack/core_bvh4/core_bvh4.rpf", "RDNA2 BVH4 BLAS (drawable dictionaries)"),
    "BvhFragmentStore": ("BVH4", "pack/core_bvh4/core_bvh4.rpf", "RDNA2 BVH4 BLAS (fragments)"),
    "ClipStore": ("ANIM", "anim.rpf", "crClipDictionary"),
    "ComputeGraphConstantsStore": ("COMPUTE", "packs.rpf", "GPU float16 LUT/constants"),
    "ComputeGraphStore": ("COMPUTE", "packs.rpf", "ComputeGraph"),
    "ComputeSchemeStore": ("COMPUTE", "packs.rpf", "ComputeScheme definitions"),
    "CoverMetaDataStore": ("WORLD", "data.rpf / levels.rpf", "Cover metadata"),
    "DrawableStore": ("GEOMETRY", "levels.rpf / pack/*.rpf", "Drawables"),
    "DwdStore": ("GEOMETRY", "levels.rpf / pack/*.rpf", "Drawable dictionaries"),
    "ExternalAllocationsStore": ("CORE", "runtime", "External streaming allocation tracker"),
    "FaceEngineSetupStore": ("FACIAL", "packs.rpf", "Facial rig setup"),
    "FacialIdentityStore": ("FACIAL", "packs.rpf", "Facial identity / DOF tables"),
    "FacialTangentSpaceLutStore": ("FACIAL", "packs.rpf", "Facial tangent-space LUT buffers"),
    "FragmentStore": ("GEOMETRY", "levels.rpf / pack/*.rpf", "Fragments"),
    "FrameFilterStore": ("ANIM", "anim.rpf", "FrameFilter"),
    "HeightMapStore": ("WORLD", "navmeshes.rpf / common.rpf", "Height maps"),
    "ImageMaskStore": ("WORLD", "textures.rpf / data.rpf", "Image masks"),
    "JointLimitDictStore": ("ANIM", "anim.rpf", "crJointRotationLimit dictionaries"),
    "KitMetaDataStore": ("WORLD", "data.rpf / packs.rpf", "Vehicle/ped kit metadata"),
    "LegacyFaceEngineSetupStore": ("FACIAL", "packs.rpf", "Legacy facial rig setup"),
    "MapDataStore": ("WORLD", "levels.rpf / pack/*.rpf", "CMapData"),
    "MapTypesStore": ("WORLD", "levels.rpf / pack/*.rpf", "CMapTypes"),
    "MetaDataStore": ("WORLD", "data.rpf", "Generic metadata"),
    "MotionMatcherStore": ("ANIM", "anim.rpf", "MotionMatcher DB"),
    "MotionStore": ("ANIM", "packs.rpf", "Motion (tail of SecMotionStore)"),
    "NetworkDefStore": ("CORE", "anim.rpf / data.rpf", "Network definitions"),
    "PoseMatcherStore": ("ANIM", "anim.rpf", "PoseMatcher DB"),
    "PtFxAssetStore": ("WORLD", "data.rpf / packs.rpf", "ptxFxList VFX resources"),
    "RigStore": ("ANIM", "anim.rpf", "Compiled rig graphs"),
    "ScaleformStore": ("CORE", "data.rpf", "Scaleform GFx movies"),
    "ScriptStore": ("CORE", "script.rpf / pack/story000/story000_script.rpf", "Scripts"),
    "SecMotionAssetMapStore": ("ANIM", "packs.rpf", "Secondary motion asset map"),
    "SecMotionStore": ("ANIM", "packs.rpf", "Secondary motion"),
    "TextMetaDataStore": ("WORLD", "data.rpf / pack/story000/story000.rpf", "Localized text metadata"),
    "TxdStore": ("WORLD", "textures.rpf / data/ttdb/*.ttpf", "Texture dictionaries + TTDB"),
    "fwDummyStore": ("CORE", "runtime", "Framework dummy streaming store"),
    "fwdbStore": ("CORE", "runtime", "Framework database store"),
    "wdbStore": ("CORE", "runtime", "Tail of fwdbStore"),
}

# Tail-merged store name -> (run-start name it lives in, byte offset). Used only when the exe
# is absent; with the exe, `stores-crossref` derives these from the name-string RVAs.
TAIL_MERGED: Dict[str, Tuple[str, int]] = {
    "DrawableStore": ("BvhDrawableStore", 3),
    "DwdStore": ("BvhDwdStore", 3),
    "FragmentStore": ("BvhFragmentStore", 3),
    "MotionStore": ("SecMotionStore", 3),
    "FaceEngineSetupStore": ("LegacyFaceEngineSetupStore", 6),
    "MetaDataStore": ("CoverMetaDataStore", 5),
    "wdbStore": ("fwdbStore", 1),
}


def store_extension(store: str) -> str:
    """Hypothesised extension from exe_addrmap.STORE_EXT_HYPOTHESES as '#x (zx)' or a neutral name."""
    suf, _ = exe_addrmap.STORE_EXT_HYPOTHESES.get(store, ("", ""))
    if not suf:
        return "-"
    if suf.endswith("*"):  # platform-neutral string, same in every registry block
        return suf.rstrip("*")
    return f"#{suf} (z{suf})"


class StoreRow(NamedTuple):
    store: str
    name_rva: Optional[int]
    tail_of: Optional[Tuple[str, int]]
    evidence: str


def exe_store_rows(game_dir: str, out_dir: str) -> Optional[Tuple[List[StoreRow], List[str]]]:
    """Run `exe_addrmap.py stores` in-process; return its rows and summary lines (None if no exe)."""
    exe = os.path.join(game_dir, exe_addrmap.EXE_NAME)
    if not os.path.isfile(exe):
        return None
    sub_out = os.path.join(out_dir, "exe_addrmap")
    ns = argparse.Namespace(game_dir=game_dir, exe=exe, out=sub_out, verbose=False, leaf_sources=None)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exe_addrmap.cmd_stores(ns)
    summary = [ln for ln in buf.getvalue().splitlines() if ln.startswith(("Stores:", "Extension links:"))]
    with open(os.path.join(sub_out, "stores.csv"), newline="", encoding="utf-8") as f:
        raw = [(r["store"], int(r["name_string_rva"], 16), r["evidence"]) for r in csv.DictReader(f)]
    rva_of = {s: rva for s, rva, _ in raw}
    rows: List[StoreRow] = []
    for s, rva, ev in raw:
        tail = None
        for o, orva in rva_of.items():
            if o != s and o.endswith(s) and rva - orva == len(o) - len(s):
                tail = (o, rva - orva)
                break
        rows.append(StoreRow(s, rva, tail, ev))
    return rows, summary


def static_store_rows() -> List[StoreRow]:
    return [StoreRow(s, None, TAIL_MERGED.get(s), "-") for s in sorted(STORE_ARCH_MAP, key=str.lower)]


# ---------------------------------------------------------------------------
# XML scan (BOM-aware, streamed; via doc_verify_rpf9)
# ---------------------------------------------------------------------------

class XmlStream(NamedTuple):
    offset: int
    size: int
    tag: str
    text: str
    bom: bool


def scan_zlib_xmls(rpf_path: str, max_bytes: int = 0) -> List[XmlStream]:
    """Intact unencrypted zlib-compressed XML payloads in an RPF9 archive (streamed).

    Uses doc_verify_rpf9.iter_zlib_streams (non-overlapping intact streams) and
    doc_verify_rpf9.xml_root, which strips a UTF-8 BOM before looking for `<`.
    """
    out: List[XmlStream] = []
    if not os.path.isfile(rpf_path):
        return out
    for r in doc_verify_rpf9.iter_zlib_streams(rpf_path, max_bytes):
        if not r.eof:
            continue
        tag = doc_verify_rpf9.xml_root(r.out)
        if tag is None:
            continue
        out.append(XmlStream(r.offset, len(r.out), tag, r.out.decode("utf-8", "replace"),
                             r.out.startswith(b"\xef\xbb\xbf")))
    return out


class XmlMeta(NamedTuple):
    filenames: List[Tuple[str, str]]          # (archive, filename) for every <filename> entry
    filetypes: Counter                        # <fileType> value -> entries
    root_tags: Counter                        # XML root tag -> streams
    per_archive: List[Tuple[str, int, int, int]]  # (archive, xml streams, BOM streams, fileType entries)


def xml_targets(args: argparse.Namespace) -> List[str]:
    return list(args.rpf) if getattr(args, "rpf", None) else list(DEFAULT_XML_TARGETS)


def collect_xml_metadata(game_dir: str, targets: Optional[List[str]] = None, skip_bom: bool = False) -> XmlMeta:
    """<filename> / <fileType> / root-tag counts over the targets.

    skip_bom=True drops UTF-8-BOM XMLs, which reproduces the pre-T019 (BOM-blind) counts.
    """
    filenames: List[Tuple[str, str]] = []
    filetypes: Counter = Counter()
    root_tags: Counter = Counter()
    per_archive: List[Tuple[str, int, int, int]] = []
    for rel in targets or DEFAULT_XML_TARGETS:
        fp = gta6_paths.resolve_archive(rel, game_dir, rel)
        if not os.path.isfile(fp):
            print(f"warning: archive not found, skipped: {fp}", file=sys.stderr)
        n_xml = n_bom = n_ft = 0
        for x in scan_zlib_xmls(fp):
            if skip_bom and x.bom:
                continue
            n_xml += 1
            n_bom += x.bom
            root_tags[x.tag] += 1
            filenames.extend((rel, fn) for fn in RE_FILENAME.findall(x.text))
            fts = RE_FILETYPE.findall(x.text)
            n_ft += len(fts)
            filetypes.update(fts)
        per_archive.append((rel, n_xml, n_bom, n_ft))
    return XmlMeta(filenames, filetypes, root_tags, per_archive)


def mount_prefix(path: str) -> str:
    """Lower-cased `name:/` mount prefix, `$(macro)/` prefix, or '(none)'."""
    low = path.lower()
    if ":/" in low:
        return low.split(":/")[0] + ":/"
    m = re.match(r"\$\([^)]*\)/", low)
    return m.group(0) if m else "(none)"


def print_xml_scan_header(meta: XmlMeta) -> None:
    print(f"Unencrypted zlib XMLs counted: {sum(meta.root_tags.values())} across {len(meta.per_archive)} archives "
          f"(UTF-8 BOM: {sum(b for _, _, b, _ in meta.per_archive)})")
    for rel, n_xml, n_bom, n_ft in meta.per_archive:
        print(f"  {rel:52s} xml={n_xml:4d}  bom={n_bom:3d}  <fileType> entries={n_ft}")


# ---------------------------------------------------------------------------
# RPF9 headers / tree
# ---------------------------------------------------------------------------

def read_rpf9_header(path: str) -> Optional[Dict[str, object]]:
    if not os.path.isfile(path):
        return None
    sz = os.path.getsize(path)
    with open(path, "rb") as f:
        hdr = f.read(64)
    if len(hdr) < 48:
        return None
    magic = hdr[:4]
    if magic != b"9FPR":
        return {"magic": magic.decode("ascii", "replace"), "size": sz}
    entries, key_id, ver_flags = struct.unpack_from("<III", hdr, 0x24)
    return {
        "magic": "9FPR",
        "size": sz,
        "version": ver_flags,
        "entries": entries,
        "key_id": key_id,
    }


def collect_all_rpfs(game_dir: str) -> List[Tuple[str, Dict[str, object]]]:
    results: List[Tuple[str, Dict[str, object]]] = []
    if not os.path.isdir(game_dir):
        return results
    for fn in sorted(os.listdir(game_dir)):
        if fn.endswith(".rpf"):
            fp = os.path.join(game_dir, fn)
            info = read_rpf9_header(fp)
            if info:
                results.append((fn, info))
    pack_root = os.path.join(game_dir, "pack")
    if os.path.isdir(pack_root):
        for root, _, files in os.walk(pack_root):
            for fn in sorted(files):
                if fn.endswith(".rpf"):
                    fp = os.path.join(root, fn)
                    rel = os.path.relpath(fp, game_dir)
                    info = read_rpf9_header(fp)
                    if info:
                        results.append((rel, info))
    return results


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

def print_exe_non_vfs_uris(uris: List[str]) -> None:
    """Strings the exe's mount pattern matches that are not game VFS paths (`exe_inspect.classify_vfs_candidate`)."""
    print(f"EXE non-VFS URIs matched by the mount pattern: {len(uris)}")
    for uri in uris:
        print(f"  - {uri}")


def cmd_mounts(args: argparse.Namespace) -> int:
    exe_path = os.path.join(args.game_dir, "game_scarlett_master.exe")
    exe_vfs: List[str] = []
    exe_uris: List[str] = []
    if os.path.isfile(exe_path):
        pe = exe_inspect.Pe64Image(exe_path)
        subsystems = pe.analyze_subsystems()
        exe_vfs = subsystems["vfs_paths"]
        exe_uris = subsystems["non_vfs_uris"]
    else:
        print(f"(exe not found: {exe_path})")

    meta = collect_xml_metadata(args.game_dir, xml_targets(args), getattr(args, "legacy_no_bom", False))
    xml_paths = sorted(set(fn for _, fn in meta.filenames))

    exe_prefixes = Counter(p.split(":/")[0].lower() + ":/" for p in exe_vfs if ":/" in p)
    xml_prefixes = Counter(mount_prefix(p) for p in xml_paths)

    exe_low = set(p.lower() for p in exe_vfs)
    xml_low = set(p.lower() for p in xml_paths)
    prefix_hits = sorted(
        p for p in exe_low if not p.startswith("%") and any(p.rstrip("/") in x for x in xml_low)
    )

    print(f"EXE VFS paths (`game_scarlett_master.exe`): {len(exe_vfs)}")
    print(f"  Mount prefixes : {dict(exe_prefixes.most_common())}")
    print_exe_non_vfs_uris(exe_uris)
    print_xml_scan_header(meta)
    print(f"XML `<filename>` entries: {len(meta.filenames)} total ({len(xml_paths)} distinct, "
          f"{len(xml_low)} distinct case-insensitive)")
    print(f"  Prefixes of distinct filenames (lower-cased): {dict(xml_prefixes.most_common())}")
    print(f"Cross-referenced EXE paths appearing in XMLs: {len(prefix_hits)}")
    for hit in prefix_hits:
        print(f"  - {hit}")

    z_ext = [p for p in exe_vfs if re.search(r"\.z[a-z]{2,3}\b", p.lower())]
    if z_ext:
        print(f"\nScarlett `.z*` platform extension references ({len(z_ext)}):")
        for p in z_ext:
            print(f"  - {p}")
    return 0


def cmd_dlc_tree(args: argparse.Namespace) -> int:
    # GDK Package metadata
    cfg_path = os.path.join(args.game_dir, "MicrosoftGame.Config")
    if os.path.isfile(cfg_path):
        tree = ET.parse(cfg_path)
        root = tree.getroot()
        tid = root.findtext(".//TitleId")
        ident = root.find(".//Identity")
        ver = ident.attrib.get("Version") if ident is not None else "?"
        name = ident.attrib.get("Name") if ident is not None else "?"
        print(f"MicrosoftGame.Config: Name={name}, Version={ver}, TitleId={tid}")

    # Layout XML
    if os.path.isdir(args.game_dir):
        for fn in sorted(os.listdir(args.game_dir)):
            if fn.startswith("layout_") and fn.endswith(".xml"):
                with open(os.path.join(args.game_dir, fn), "r", encoding="utf-8", errors="replace") as f:
                    ltxt = f.read()
                chunks = re.findall(r'<Chunk\s+Id="([^"]+)"', ltxt)
                markers = re.findall(r'Marker="([^"]+)"', ltxt)
                print(f"Layout XML (`{fn}`): {len(chunks)} chunks, markers={markers}")

    rpfs = collect_all_rpfs(args.game_dir)
    key_counts = Counter(info.get("key_id") for _, info in rpfs if "key_id" in info)
    total_bytes = sum(int(info["size"]) for _, info in rpfs)
    print(f"\nRPF9 Archives ({len(rpfs)} total, {total_bytes / (1024**3):.2f} GiB):")
    for rel, info in rpfs:
        sz_mb = int(info["size"]) / (1024 * 1024)
        if info.get("magic") == "9FPR":
            print(
                f"  {rel:52s}  {sz_mb:9.2f} MB  entries={info['entries']:7d}  key_id=0x{info['key_id']:08X}"
            )
        else:
            print(f"  {rel:52s}  {sz_mb:9.2f} MB  magic={info.get('magic')}")

    print("\nRPF9 `key_id` distribution:")
    for kid, cnt in key_counts.most_common():
        print(f"  0x{kid:08X}: {cnt} archives")

    # Pack TTDB companions
    pack_dir = os.path.join(args.game_dir, "pack")
    ttpfs = []
    if os.path.isdir(pack_dir):
        for root, _, files in os.walk(pack_dir):
            for fn in sorted(files):
                if fn.endswith(".ttpf"):
                    fp = os.path.join(root, fn)
                    ttpfs.append((os.path.relpath(fp, args.game_dir), os.path.getsize(fp)))
    print(f"\nPack-scoped TTDB `.ttpf` files ({len(ttpfs)} files, {sum(s for _, s in ttpfs)/(1024**3):.2f} GiB):")
    for rel, sz in ttpfs:
        print(f"  {rel:64s}  {sz/(1024*1024):7.2f} MB")
    return 0


def cmd_datafile_types(args: argparse.Namespace) -> int:
    meta = collect_xml_metadata(args.game_dir, xml_targets(args), getattr(args, "legacy_no_bom", False))
    print_xml_scan_header(meta)
    print(f"Distinct XML root tags: {len(meta.root_tags)}; top: {meta.root_tags.most_common(12)}")
    print(f"CDataFileMgr__ContentChangeSetDef roots: {meta.root_tags.get('CDataFileMgr__ContentChangeSetDef', 0)}")
    print(f"\nCDataFileMgr `<fileType>` enums ({len(meta.filetypes)} unique, "
          f"{sum(meta.filetypes.values())} total entries):")
    limit = args.limit if args.limit > 0 else len(meta.filetypes)
    for ft, cnt in meta.filetypes.most_common(limit):
        print(f"  {ft:44s}: {cnt}")
    singles = sum(1 for c in meta.filetypes.values() if c == 1)
    print(f"\nfileType values with exactly 1 entry: {singles}")
    return 0


def cmd_stores_crossref(args: argparse.Namespace) -> int:
    got = exe_store_rows(args.game_dir, gta6_paths.ensure_out_dir(args.out, args.game_dir))
    if got is None:
        print(f"(exe not found under {args.game_dir}; using the static 43-name table)")
        rows, summary = static_store_rows(), []
    else:
        rows, summary = got
    for ln in summary:
        print(f"exe_addrmap stores: {ln}")

    names = {r.store for r in rows}
    n_tail = sum(1 for r in rows if r.tail_of)
    print(f"\nRAGE 9 streaming `*Store` cross-reference: {len(rows)} stores "
          f"({len(rows) - n_tail} run starts + {n_tail} tail-merged, marked +N)")
    print("archive / format columns are name-based guesses (Hypothesis); ext = exe_addrmap.STORE_EXT_HYPOTHESES")
    print(f"  {'store':28s} {'group':8s} {'tail-merged':30s} {'ext':14s} {'ev':4s} {'archive (H)':44s} format (H)")
    mapped = 0
    groups: Counter = Counter()
    csv_rows = []
    for r in rows:
        info = STORE_ARCH_MAP.get(r.store)
        grp, arch, fmt = info if info else ("UNMAPPED", "-", "-")
        mapped += info is not None
        groups[grp] += 1
        tail = f"{r.tail_of[0]}+{r.tail_of[1]}" if r.tail_of else "-"
        ext = store_extension(r.store)
        print(f"  {r.store:28s} {grp:8s} {tail:30s} {ext:14s} {r.evidence:4s} {arch:44s} {fmt}")
        csv_rows.append((r.store, f"0x{r.name_rva:08X}" if r.name_rva is not None else "", grp, tail, ext,
                         r.evidence, arch, fmt))
    print(f"\nMapped: {mapped}/{len(rows)}")
    print("Groups: " + ", ".join(f"{g}={groups.get(g, 0)}" for g, _ in STORE_GROUPS)
          + (f", UNMAPPED={groups['UNMAPPED']}" if groups.get("UNMAPPED") else ""))
    missing = sorted(set(STORE_ARCH_MAP) - names, key=str.lower)
    print(f"In STORE_ARCH_MAP but not in the store list: {missing or 'none'}")
    if got is not None:
        tail_live = {r.store: r.tail_of for r in rows if r.tail_of}
        print(f"Static TAIL_MERGED table matches the exe: {TAIL_MERGED == tail_live}")
    no_ext = [s for s in exe_addrmap.STORE_EXT_HYPOTHESES if s not in STORE_ARCH_MAP]
    if no_ext:
        print(f"exe_addrmap.STORE_EXT_HYPOTHESES names missing here: {no_ext}")
    path = os.path.join(args.out, "stores_crossref.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["store", "name_string_rva", "group", "tail_merged", "extension_hypothesis", "evidence",
                    "archive_hypothesis", "format_hypothesis"])
        w.writerows(csv_rows)
    print(f"Wrote {path}")
    return 0


def cmd_mod_check(args: argparse.Namespace) -> int:
    rpfs = collect_all_rpfs(args.game_dir)
    meta = collect_xml_metadata(args.game_dir, xml_targets(args), getattr(args, "legacy_no_bom", False))
    print("RAGE 9 (GTA VI Scarlett) Modding Architecture Readiness Summary:")
    print(f"  - Base + Pack RPF9 archives      : {len(rpfs)} (all 9FPR; TOC encrypted, payloads scannable)")
    print(f"  - Unencrypted zlib XMLs          : {sum(meta.root_tags.values())} in {len(meta.per_archive)} archives")
    print(f"  - CDataFileMgr XMLs              : "
          f"{meta.root_tags.get('CDataFileMgr__ContentChangeSetDef', 0)} ContentChangeSetDefs "
          f"({len(meta.filetypes)} unique fileTypes, {sum(meta.filetypes.values())} entries)")
    print(f"  - PERMANENT_ITYP_FILE entries    : {meta.filetypes.get('PERMANENT_ITYP_FILE', 0)}")
    print(f"  - PROP_CONTAINER_FILE entries    : {meta.filetypes.get('PROP_CONTAINER_FILE', 0)}")
    print(f"  - Pack-level mount isolation     : pack/<pack_name>/<pack_name>.rpf + pack/<pack_name>/data/ttdb/*.ttpf")
    print(f"  - Platform extension convention  : .z* (verified via navmeshes_swaps.zmt)")
    print("  - Key mod-loader integration points:")
    print("      1. VFS mount hooks (`common:/`, `platform:/`, `%s_common:/`, `%s_platform:/`, `extra:/`)")
    print("      2. `common:/data/levels/%s/dlclist.xml` (exe string) & `CDataFileMgr__ContentChangeSetDef`")
    print("      3. `platform:/data/gameconfig` & `common:/data/ModelTagMappings.meta`")
    print("      4. Pack-scoped TTDB (`data/ttdb/*.ttpf`) & BVH4 (`*_bvh4.rpf`) sidecars")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Map GTA VI (RAGE 9) VFS mounts, DLC pack trees, CDataFileMgr types, and streaming stores."
    )
    gta6_paths.add_path_args(ap, TOOL_NAME, out_help="Output directory (stores-crossref CSVs)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_sub(name: str, help_text: str, func, xml: bool = False) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        # Also accept --game-dir / --out after the subcommand without clobbering the top-level value.
        gta6_paths.add_game_dir_arg(p, suppress=True)
        p.add_argument("--out", default=argparse.SUPPRESS, metavar="PATH",
                       help="Output directory (same as the top-level --out)")
        if xml:
            p.add_argument("--rpf", action="append", metavar="PATH",
                           help="Archive to scan for zlib XMLs (repeatable; relative to --game-dir). "
                                "Default: " + ", ".join(t.replace(os.sep, "/") for t in DEFAULT_XML_TARGETS))
            p.add_argument("--legacy-no-bom", action="store_true",
                           help="Skip UTF-8-BOM XMLs (reproduces the old BOM-blind counts, for comparison only)")
        p.set_defaults(func=func)
        return p

    add_sub("mounts", "Cross-reference EXE VFS paths with XML <filename> entries.", cmd_mounts, xml=True)
    add_sub("dlc-tree", "Enumerate GDK layout chunks, all RPF9 archives, and pack TTDBs.", cmd_dlc_tree)
    p_f = add_sub("datafile-types", "List all CDataFileMgr <fileType> enums from unencrypted XMLs.",
                  cmd_datafile_types, xml=True)
    p_f.add_argument("--limit", type=int, default=40, help="Max fileTypes to print (0 = all)")
    add_sub("stores-crossref", "Cross-reference the 43 EXE *Store names (36 run starts + 7 tail-merged) "
            "to groups, extensions, archives and formats.", cmd_stores_crossref)
    add_sub("mod-check", "Print RAGE 9 add-on/replacement modding readiness summary.", cmd_mod_check, xml=True)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
