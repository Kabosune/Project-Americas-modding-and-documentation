#!/usr/bin/env python3
"""
Extra-content pack manifests (docs/pack_manifests.md): find and summarise the plaintext
`setup2.xml` (SSetupData), `content.xml` (CDataFileMgr__ContentDef) and
`changesets/ccs_<id>.meta` (CDataFileMgr__ContentChangeSetDef) XMLs inside pack RPF9s.

Read-only. Only plaintext zlib (`78 DA`) payloads in bounded head/tail windows are read
(or the whole archive with --full); the encrypted RPF9 TOC is never touched. Payloads split
into 64 KiB zlib chunks are stitched back together.

Subcommands:
  scan     Per archive: header line + every manifest found (+ cross-check of declared ids).
  dump     Same scan, writing each manifest XML under --out (never inside the game dir).

Python 3.13 standard library only.
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import sys
from collections import Counter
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
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
