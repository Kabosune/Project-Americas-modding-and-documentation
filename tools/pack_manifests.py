#!/usr/bin/env python3
"""
Extra-content pack manifests (docs/pack_manifests.md): find and summarise the plaintext
`setup2.xml` (SSetupData), `content.xml` (CDataFileMgr__ContentDef) and
`changesets/ccs_<id>.meta` (CDataFileMgr__ContentChangeSetDef) XMLs inside pack RPF9s.

Read-only. Only plaintext zlib (`78 DA`) payloads in bounded head/tail windows are read
(or the whole archive with --full); the encrypted RPF9 TOC is never touched. Payloads split
into 64 KiB zlib chunks are stitched back together.

Subcommands:
  scan        Per archive: header line + every manifest found (+ cross-check of declared ids).
  dump        Same scan, writing each manifest XML under --out (never inside the game dir).
  classify    Over a `dump` folder: every pack changeset declared by an SSetupData, counted by
              group / pack / top-level flags / item flags / contents / fileType (+ optional CSV).
  overlap     Over a `dump` folder: pack paths that collide with base-game (`common.rpf`) paths
              or with other packs, after stripping $(target)/$(common)/device prefixes.
  bvh-mirror  Over a `dump` folder: each `*_bvh.rpf` list against the geometry RPFs it mirrors.

`classify`, `overlap` and `bvh-mirror` read only the XML files that `dump` wrote (no game access).

Python 3.13 standard library only.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from typing import Callable, Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402
from doc_verify_rpf9 import read_header, try_zlib, xml_root  # noqa: E402

TOOL = "pack_manifests"
ROOTS = ("SSetupData", "CDataFileMgr__ContentDef", "CDataFileMgr__ContentChangeSetDef")
PIECE = 0x10000  # 64 KiB zlib chunking of large payloads
WIN_READ = 16 * 1024 * 1024


def default_archives(game_dir: str) -> List[str]:
    out = []
    pack = os.path.join(game_dir, "pack")
    if os.path.isdir(pack):
        for d in sorted(os.listdir(pack)):
            p = os.path.join(pack, d)
            if os.path.isdir(p):
                out += [os.path.join("pack", d, f) for f in sorted(os.listdir(p)) if f.lower().endswith(".rpf")]
    out.append("common.rpf")  # the base game is pack "core"
    return out


def scan_windows(path: str, windows: List[Tuple[int, int]],
                 keep: Optional[Callable[[bytes], bool]] = None) -> List[Tuple[int, bytes]]:
    """Intact zlib streams (offset, inflated bytes) in the given [a, b) windows, in file order,
    with consecutive 64 KiB pieces stitched onto the stream they continue.

    Stitching is done while scanning, and only documents whose first piece passes `keep`
    (default: any) are held, so memory stays bounded on a whole-archive (--full) scan."""
    size = os.path.getsize(path)
    found: List[Tuple[int, bytes]] = []
    cur: Optional[List] = None  # [offset, pieces, wanted] of the document being assembled
    open_doc = False

    def close() -> None:
        if cur is not None and cur[2]:
            found.append((cur[0], b"".join(cur[1])))

    with open(path, "rb") as f, open(path, "rb") as g:
        for a, b in windows:
            base = a
            skip_until = a
            while base < b:
                f.seek(base)
                buf = f.read(min(WIN_READ + 1, b - base))
                if len(buf) < 2:
                    break
                scan_end = min(WIN_READ, len(buf) - 1)
                p = 0
                while True:
                    i = buf.find(b"\x78\xda", p, scan_end + 1)
                    if i < 0 or i >= scan_end:
                        break
                    p = i + 1
                    off = base + i
                    if off < skip_until:
                        continue
                    r = try_zlib(g, buf, i, off, size)
                    if r is None or not r.eof:
                        continue
                    skip_until = off + r.in_len
                    out = r.out
                    if open_doc and cur is not None and xml_root(out) is None:
                        if cur[2]:
                            cur[1].append(out)
                    else:
                        close()
                        cur = [off, [out], keep is None or keep(out)]
                    open_doc = len(out) % PIECE == 0
                base += WIN_READ
    close()
    return found


def _items(block: str) -> List[str]:
    return re.findall(r"<Item>\s*([^<\s][^<]*?)\s*</Item>", block)


def parse_setup(t: str) -> Dict[str, object]:
    def tag(name: str) -> str:
        m = re.search(rf"<{name}>([^<]*)</{name}>", t)
        if m:
            return m.group(1)
        m = re.search(rf'<{name} value="([^"]*)"', t)
        return m.group(1) if m else ""
    groups = []
    for g in re.findall(r"<Item>\s*<NameHash>([^<]*)</NameHash>(.*?)</ContentChangeSets>", t, re.S):
        groups.append((g[0], _items(g[1])))
    return {"deviceName": tag("deviceName"), "nameHash": tag("nameHash"), "datFile": tag("datFile"),
            "type": tag("type"), "order": tag("order"), "minorOrder": tag("minorOrder"),
            "subPackCount": tag("subPackCount"), "platformDataUnderRoot": tag("platformDataUnderRoot"),
            "groups": groups}


def parse_contentdef(t: str) -> List[Tuple[str, str]]:
    """(attributes, path) for every include."""
    out = []
    for attrs, body in re.findall(r"<Item([^>]*)>(.*?)</Item>", t, re.S):
        m = re.search(r"<(?:loadPath|filename)>([^<]*)<", body) or re.search(r"([$][(][a-z]+[)][^<\s]+)", body)
        if m:
            out.append((attrs.strip(), m.group(1)))
    return out


def parse_changeset(t: str) -> Dict[str, object]:
    m = re.search(r"<changeSetName>([^<]*)</changeSetName>", t) or re.search(r"<id>([^<]*)</id>", t)
    return {"id": m.group(1) if m else "?",
            "files": re.findall(r"<filename>([^<]*)</filename>", t),
            "fileTypes": Counter(re.findall(r"<fileType>([^<]*)</fileType>", t)),
            "flags": Counter(re.findall(r"<flags>([^<]*)</flags>", t)),
            "contents": Counter(re.findall(r"<contents>([^<]*)</contents>", t))}


def scan_archive(path: str, head_mb: int, tail_mb: int, full: bool,
                 extra: Optional[List[Tuple[int, int]]] = None) -> List[Tuple[int, str, str, int]]:
    size = os.path.getsize(path)
    if extra:
        windows = [(a, min(b, size)) for a, b in extra]
    elif full or (head_mb + tail_mb) * 1024 * 1024 >= size:
        windows = [(0, size)]
    else:
        windows = [(0, head_mb * 1024 * 1024), (size - tail_mb * 1024 * 1024, size)]
    docs = []
    for off, out in scan_windows(path, windows, keep=lambda out: xml_root(out) in ROOTS):
        root = xml_root(out)
        if root in ROOTS:
            docs.append((off, root, out.decode("utf-8", "replace").lstrip("\ufeff"), len(out)))
    return docs


def cmd_scan(args: argparse.Namespace) -> int:
    rels = args.rpf or default_archives(args.game_dir)
    out_dir = None
    if args.cmd == "dump":
        out_dir = gta6_paths.ensure_out_dir(args.out, args.game_dir)
    tot_decl = tot_found = 0
    all_ft = Counter()
    all_flags = Counter()
    all_contents = Counter()
    for rel in rels:
        path = rel if os.path.isabs(rel) else os.path.join(args.game_dir, rel)
        h = read_header(path)
        wins = [tuple(int(x, 16) for x in w.split(":")) for w in args.window] if args.window else None
        docs = scan_archive(path, args.head_mb, args.tail_mb, args.full, wins)
        print(f"== {rel}: size={h['size']:,} entries={h['entry_count']} sub=0x{h['sub_flags']:08X} "
              f"key_id=0x{h['key_id']:08X} ver=0x{h['version_flags']:08X}; manifests found: {len(docs)}")
        declared: List[str] = []
        found_ids: Dict[str, int] = Counter()
        ccs_names: List[str] = []
        for off, root, t, nbytes in docs:
            if out_dir:
                fn = f"{os.path.basename(path)}__{off:012x}__{root}.xml"
                with open(os.path.join(out_dir, fn), "w", encoding="utf-8", newline="\n") as w:
                    w.write(t)
            if root == "SSetupData":
                s = parse_setup(t)
                print(f"  @0x{off:X} SSetupData deviceName={s['deviceName']} nameHash={s['nameHash']} "
                      f"datFile={s['datFile']} type={s['type']} order={s['order']} minorOrder={s['minorOrder']} "
                      f"subPackCount={s['subPackCount']} platformDataUnderRoot={s['platformDataUnderRoot']}")
                for g, ids in s["groups"]:
                    print(f"      {g}: {', '.join(ids) if ids else '-'}")
                    declared += ids
            elif root == "CDataFileMgr__ContentDef":
                inc = parse_contentdef(t)
                print(f"  @0x{off:X} ContentDef: {len(inc)} include(s)")
                for attrs, pth in inc[: args.limit]:
                    print(f"      {pth}" + (f"  [{attrs}]" if attrs else ""))
                ccs_names += [m.group(1) for _, pth in inc for m in [re.search(r"ccs_([^/]+)\.meta$", pth)] if m]
            else:
                c = parse_changeset(t)
                found_ids[c["id"]] += 1
                all_ft.update(c["fileTypes"])
                all_flags.update(c["flags"])
                all_contents.update(c["contents"])
                ft = ", ".join(f"{k} x{v}" for k, v in c["fileTypes"].most_common())
                print(f"  @0x{off:X} ChangeSet {c['id']}: {len(c['files'])} file(s), {nbytes:,} B; "
                      f"flags {dict(c['flags'])}; fileTypes {ft or '-'}")
        if declared:
            dset = set(declared)
            hit = dset & set(found_ids)
            low = {x.lower() for x in ccs_names}
            name_ok = sum(1 for x in dset if x.lower() in low)
            tot_decl += len(dset)
            tot_found += len(hit)
            dup = {k: v for k, v in found_ids.items() if v > 1}
            print(f"  declared changeset ids {len(dset)}; found as plaintext {len(hit)}; "
                  f"ContentDef has ccs_<lower(id)>.meta for {name_ok}/{len(dset)}"
                  + (f"; copies: {dup}" if dup else ""))
    print(f"\nTotal declared changeset ids: {tot_decl}; found as plaintext: {tot_found}")
    if all_flags:
        print("All changesets found: <flags> " + ", ".join(f"{k} x{v}" for k, v in all_flags.most_common())
              + "; <contents> " + ", ".join(f"{k} x{v}" for k, v in all_contents.most_common()))
        print("  <fileType> " + ", ".join(f"{k} x{v}" for k, v in all_ft.most_common()))
    if out_dir:
        print(f"XMLs written to {out_dir}")
    return 0


# ---------------------------------------------------------------------------
# Analyses over a `dump` folder (T068; research-2026-12-14 notes 07 and 08)
# ---------------------------------------------------------------------------

BVH_SKIP = re.compile(r"_(metadata|instance_placement|terrain_images_merged|occl|ip_slod)\.rpf$", re.I)


def _load_xml(path: str) -> Optional[ET.Element]:
    """Parse a dumped manifest. A changeset that does not parse (e.g. an unstitched 64 KiB piece
    ends mid-file) is rebuilt from its <id>, top-level <flags> and <filename>s by regex."""
    with open(path, "rb") as f:
        b = f.read()
    if b.startswith(b"\xef\xbb\xbf"):
        b = b[3:]
    try:
        return ET.fromstring(b)
    except ET.ParseError:
        t = b.decode("utf-8", "replace")
        if "ContentChangeSetDef" not in t:
            return None
        r = ET.Element("CDataFileMgr__ContentChangeSetDef", {"partial": "1"})
        ET.SubElement(r, "id").text = (re.findall(r"<id>([^<]*)</id>", t) or [os.path.basename(path)])[0]
        m = re.search(r"</fileList>\s*<flags>([^<]*)</flags>", t)
        ET.SubElement(r, "flags").text = m.group(1) if m else ("MapChange" if "<flags>MapChange" in t else "")
        fl = ET.SubElement(r, "fileList")
        for fn in re.findall(r"<filename>([^<]*)</filename>", t):
            ET.SubElement(ET.SubElement(fl, "Item"), "filename").text = fn
        return r


def load_dump(d: str) -> Dict[str, object]:
    """Read a `dump` folder: SSetupData per archive, and changesets keyed by id (first copy kept).

    Returns {"setups": {archive: {"device": str, "groups": {group: [ids]}}},
             "ccs": {id: (archive, Element)}, "copies": Counter(id), "bad": [file names],
             "all": [(archive, id, Element)] for every changeset file, copies included}."""
    setups: Dict[str, Dict[str, object]] = {}
    ccs: Dict[str, Tuple[str, ET.Element]] = {}
    every: List[Tuple[str, str, ET.Element]] = []
    copies: Counter = Counter()
    bad: List[str] = []
    if not os.path.isdir(d):
        raise SystemExit(f"No dump folder {d}: run `pack_manifests.py dump --out {d}` first")
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".xml"):
            continue
        arch = fn.split("__")[0]
        r = _load_xml(os.path.join(d, fn))
        if r is None:
            bad.append(fn)
            continue
        if r.tag == "SSetupData":
            groups: Dict[str, List[str]] = {}
            ccg = r.find("contentChangeSetGroups")
            for it in (ccg if ccg is not None else []):
                lst = it.find("ContentChangeSets")
                groups[it.findtext("NameHash") or ""] = [x.text or "" for x in (lst if lst is not None else [])]
            setups[arch] = {"device": r.findtext("deviceName") or "", "groups": groups}
        elif r.tag == "CDataFileMgr__ContentChangeSetDef":
            i = r.findtext("id") or r.findtext("changeSetName") or fn
            copies[i] += 1
            ccs.setdefault(i, (arch, r))
            every.append((arch, i, r))
    return {"setups": setups, "ccs": ccs, "copies": copies, "bad": bad, "all": every}


def ccs_files(r: ET.Element) -> List[Dict[str, str]]:
    fl = r.find("fileList")
    out = []
    for it in (fl if fl is not None else []):
        out.append({"filename": it.findtext("filename") or "", "fileType": it.findtext("fileType") or "",
                    "flags": it.findtext("flags") or "", "contents": it.findtext("contents") or ""})
    return out


def _nonempty(el: Optional[ET.Element]) -> bool:
    return el is not None and any(len(c) or (c.text or "").strip() for c in el)


def norm_path(f: str) -> str:
    """Lower-case, forward slashes, without $(target)/$(common)/$(root)/ or a device prefix."""
    f = f.strip().lower().replace("\\", "/")
    return re.sub(r"^(\$\((target|common|root)\)/|platform:/|common:/|platformcrc:/|commoncrc:/)", "", f)


def classify_dump(d: str) -> Dict[str, object]:
    """Counts over every changeset id declared by a pack SSetupData (common.rpf = base, excluded)."""
    dd = load_dump(d)
    group_of: Dict[str, Tuple[str, str, str]] = {}
    for arch, s in dd["setups"].items():
        if arch.lower().startswith("common.rpf"):
            continue
        for g, ids in s["groups"].items():
            for i in ids:
                group_of[i] = (arch, s["device"], g)
    declared = set(group_of)
    found = {i for i in declared if i in dd["ccs"]}
    res: Dict[str, object] = {
        "setups": sum(1 for a in dd["setups"] if not a.lower().startswith("common.rpf")),
        "declared": len(declared), "found": len(found), "missing": sorted(declared - found),
        "copies": {k: v for k, v in dd["copies"].items() if v > 1 and k in declared},
        "top_flags": Counter(), "item_flags": Counter(), "contents": Counter(), "fileTypes": Counter(),
        "groups": Counter(), "packs": Counter(), "elements": Counter(), "files": 0,
        "exec_conditions": [], "associatedMap": [], "registrationGroup": Counter(),
        "changesetIncludeFlags": Counter(), "phases": Counter(), "rows": []}
    for i in sorted(found, key=lambda x: (group_of[x][1], x)):
        arch, dev, g = group_of[i]
        r = dd["ccs"][i][1]
        files = ccs_files(r)
        for ch in r:
            res["elements"][ch.tag] += 1
        tf = (r.findtext("flags") or "").strip()
        res["top_flags"][tf] += 1
        res["groups"][g] += 1
        res["packs"][dev] += 1
        res["files"] += len(files)
        for f in files:
            res["item_flags"][f["flags"]] += 1
            res["contents"][f["contents"] or "-"] += 1
            res["fileTypes"][f["fileType"] or "-"] += 1
        if _nonempty(r.find("executionConditions")):
            res["exec_conditions"].append(i)
        if r.find("associatedMap") is not None:
            res["associatedMap"].append((i, (r.findtext("associatedMap") or "").strip()))
        for tag in ("registrationGroup", "changesetIncludeFlags"):
            if r.find(tag) is not None:
                res[tag][(r.findtext(tag) or "").strip()] += 1
        ph = tuple((r.find(t).get("value") if r.find(t) is not None else None) for t in ("mapAddAtPhase", "mapRemoveAtPhase"))
        res["phases"][ph] += 1
        res["rows"].append({"id": i, "pack": dev, "archive": arch, "group": g, "flags": tf, "files": len(files),
                            "fileTypes": ";".join(f"{k}x{v}" for k, v in Counter(f["fileType"] or "-" for f in files).most_common()),
                            "item_flags": ";".join(f"{k}x{v}" for k, v in Counter(f["flags"] for f in files).most_common()),
                            "example": files[0]["filename"] if files else ""})
    return res


def _fmt(c: Counter) -> str:
    return ", ".join(f"{k or '(empty)'} x{v}" for k, v in c.most_common())


def cmd_classify(args: argparse.Namespace) -> int:
    r = classify_dump(args.dir)
    print(f"Pack SSetupData: {r['setups']}; declared changeset ids: {r['declared']}; found: {r['found']}; "
          f"missing: {r['missing'] or '-'}; identical copies: {r['copies'] or '-'}")
    print(f"File items: {r['files']:,}")
    print(f"Top-level <flags>: {_fmt(r['top_flags'])}")
    print(f"Item <flags>: {_fmt(r['item_flags'])}")
    print(f"Item <contents>: {_fmt(r['contents'])}")
    print(f"<fileType> ({len(r['fileTypes'])} values incl. '-'): {_fmt(r['fileTypes'])}")
    print(f"By group: {_fmt(r['groups'])}")
    print(f"By pack deviceName: {_fmt(r['packs'])}")
    print(f"Child elements: {_fmt(r['elements'])}")
    print(f"mapAddAtPhase/mapRemoveAtPhase values: {dict(r['phases'])}")
    print(f"registrationGroup: {_fmt(r['registrationGroup'])}; changesetIncludeFlags: {_fmt(r['changesetIncludeFlags'])}")
    print(f"associatedMap present: {len(r['associatedMap'])} " + str(r["associatedMap"]))
    print(f"Non-empty executionConditions: {len(r['exec_conditions'])} {r['exec_conditions']}")
    mc = [x["id"] for x in r["rows"] if "MapChange" in x["flags"].split()]
    print(f"MapChange changesets: {len(mc)} {mc}")
    so = [x["id"] for x in r["rows"] if x["group"] == "GROUP_GAMEMODE_STORY000"]
    print(f"GROUP_GAMEMODE_STORY000 changesets: {len(so)} {so}")
    nfr = [x["id"] for x in r["rows"] if "NoFileReplacement" in x["item_flags"]]
    print(f"Changesets with an item flag NoFileReplacement: {nfr}")
    if args.csv:
        gta6_paths.ensure_parent_dir(args.csv, args.game_dir)
        with open(args.csv, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(r["rows"][0].keys()) if r["rows"] else ["id"])
            w.writeheader()
            w.writerows(r["rows"])
        print(f"CSV written to {args.csv}")
    return 0


def overlap_dump(d: str) -> Dict[str, object]:
    """Pack-vs-base (every common.rpf changeset file) and pack-vs-pack path collisions.

    Base paths come from every common.rpf changeset XML; pack changesets are counted once per id
    (identical copies such as the 3 `corebvhpack_rpfs` includes are not counted three times)."""
    dd = load_dump(d)
    base: Dict[str, str] = {}
    pack: Dict[str, List[Tuple[str, bool]]] = defaultdict(list)
    for arch, i, r in dd["all"]:
        if arch.lower().startswith("common.rpf"):
            for f in ccs_files(r):
                base[norm_path(f["filename"])] = i
    for i, (arch, r) in dd["ccs"].items():
        files = [norm_path(f["filename"]) for f in ccs_files(r)]
        if arch.lower().startswith("common.rpf"):
            continue
        else:
            mc = "MapChange" in (r.findtext("flags") or "").split()
            pack[i] += [(f, mc) for f in files]

    def stem(p: str) -> str:
        return re.sub(r"(_bvh)?\.[a-z0-9]+$", "", p)
    base_stems = {stem(p) for p in base}
    rows = []
    for i, lst in sorted(pack.items()):
        exact = [p for p, _ in lst if p in base]
        st = [p for p, _ in lst if p not in base and stem(p) in base_stems]
        rows.append({"id": i, "files": len(lst), "mapchange": any(m for _, m in lst), "exact": exact, "stem": st})
    seen: Dict[str, set] = defaultdict(set)
    for i, lst in pack.items():
        for p, _ in lst:
            seen[p].add(i)
    pp = {p: sorted(ids) for p, ids in seen.items() if len(ids) > 1}
    return {"base": len(base), "base_map": base, "rows": rows, "pack_pack": pp}


def cmd_overlap(args: argparse.Namespace) -> int:
    r = overlap_dump(args.dir)
    print(f"Base (common.rpf) registered paths: {r['base']:,}")
    tot = 0
    for row in r["rows"]:
        tot += len(row["exact"])
        if row["exact"] or row["stem"] or row["mapchange"]:
            print(f"  {row['id']:<44} files={row['files']:>5} MapChange={str(row['mapchange']):<5} "
                  f"exact_base={len(row['exact']):>3} stem_base={len(row['stem']):>3}")
            for p in (row["exact"] + row["stem"])[: args.limit]:
                print(f"      {p}  <-> {r['base_map'].get(p, '(stem match)')}")
    mc = [x for x in r["rows"] if x["mapchange"]]
    print(f"MapChange changesets: {len(mc)}; with any exact/stem base match: "
          f"{sum(1 for x in mc if x['exact'] or x['stem'])}")
    print(f"Total exact pack/base path collisions: {tot}")
    print(f"Pack/pack path collisions: {len(r['pack_pack'])}")
    for p, ids in sorted(r["pack_pack"].items())[: max(args.limit, 0) * 5]:
        print(f"    {p}  {ids}")
    return 0


def bvh_mirror_dump(d: str) -> Dict[str, object]:
    """Each BVH list (changesets with *_bvh.rpf files) against the geometry RPFs it mirrors.

    Mirror rule: <geometry>.rpf -> <geometry>_bvh.rpf (lower case), for geometry RPFs only
    (BVH_SKIP suffixes are not geometry)."""
    dd = load_dump(d)
    bvh_lists: Dict[str, List[str]] = {}
    geo: Dict[str, List[str]] = defaultdict(list)
    for arch, i, r in dd["all"]:
        if i in bvh_lists:
            continue
        files = [norm_path(f["filename"]) for f in ccs_files(r)]
        if any(f.endswith("_bvh.rpf") for f in files):
            bvh_lists[i] = files
        else:
            g = [f for f in files if f.endswith(".rpf") and not BVH_SKIP.search(f)]
            if g:
                geo[i] = sorted(set(geo[i]) | set(g))
    all_geo = {p: i for i, lst in geo.items() for p in lst}
    out_lists = []
    for i, files in sorted(bvh_lists.items()):
        twin = [f for f in files if f.endswith("_bvh.rpf") and f[:-8] + ".rpf" in all_geo]
        odd = [f for f in files if not f.endswith("_bvh.rpf")]
        out_lists.append({"id": i, "listed": len(files), "unique": len(set(files)), "with_twin": len(set(twin)),
                          "non_bvh_names": sorted(set(odd))})
    listed = {f for files in bvh_lists.values() for f in files}
    out_geo = []
    for i, g in sorted(geo.items()):
        exp = {p[:-4] + "_bvh.rpf" for p in g}
        hit = exp & listed
        if hit:
            out_geo.append({"id": i, "geometry": len(set(g)), "mirrored": len(hit),
                            "missing": sorted(p[:-8] + ".rpf" for p in exp - listed)})
    return {"lists": out_lists, "geometry": out_geo}


def cmd_bvh_mirror(args: argparse.Namespace) -> int:
    r = bvh_mirror_dump(args.dir)
    print("BVH lists (changesets registering *_bvh.rpf):")
    for x in r["lists"]:
        print(f"  {x['id']:<34} listed {x['listed']:>5} (unique {x['unique']}); with a registered geometry twin "
              f"{x['with_twin']}; names without _bvh: {x['non_bvh_names'] or '-'}")
    print("Geometry changesets mirrored by a BVH list (after the skip-suffix filter):")
    for x in r["geometry"]:
        miss = x["missing"]
        print(f"  {x['id']:<44} geometry {x['geometry']:>5}; _bvh twin listed {x['mirrored']:>5}; "
              f"without: {len(miss)}" + (f" {miss[: args.limit]}" if miss else ""))
    return 0



def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Pack manifests (setup2.xml / content.xml / ccs_*.meta) in RPF9 "
                                             "plaintext payloads. Read-only.")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "dump"):
        p = sub.add_parser(name, help="Find and summarise manifests" if name == "scan"
                           else "Find manifests and write each XML under --out")
        p.add_argument("rpf", nargs="*", help="Archive path(s), absolute or relative to --game-dir "
                                              "(default: every pack\\*\\*.rpf + common.rpf)")
        p.add_argument("--head-mb", type=int, default=16, help="MiB scanned from the start (default 16)")
        p.add_argument("--tail-mb", type=int, default=16, help="MiB scanned before EOF (default 16)")
        p.add_argument("--full", action="store_true", help="Scan whole archives (story000.rpf is 20 GB)")
        p.add_argument("--window", action="append", default=[], metavar="HEXSTART:HEXEND",
                       help="Scan only these absolute byte windows (hex, repeatable); overrides --head-mb/--tail-mb")
        p.add_argument("--limit", type=int, default=6, help="ContentDef includes printed per manifest")
        gta6_paths.add_game_dir_arg(p, suppress=True)
        if name == "dump":
            gta6_paths.add_out_arg(p, TOOL)
        p.set_defaults(func=cmd_scan)
    dflt = gta6_paths.default_out_dir(TOOL)
    for name, fn, hlp in (("classify", cmd_classify, "Count the pack changesets in a dump folder"),
                          ("overlap", cmd_overlap, "Pack paths colliding with base or other packs"),
                          ("bvh-mirror", cmd_bvh_mirror, "*_bvh.rpf lists vs the geometry RPFs they mirror")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("dir", nargs="?", default=dflt, help=f"Folder written by `dump` (default {dflt})")
        p.add_argument("--limit", type=int, default=4, help="Example paths printed per row")
        gta6_paths.add_game_dir_arg(p, suppress=True)
        if name == "classify":
            p.add_argument("--csv", help="Also write one row per changeset to this CSV (outside the game dir)")
        p.set_defaults(func=fn)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
