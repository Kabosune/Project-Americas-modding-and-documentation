#!/usr/bin/env python3
"""
PS5 package (`.pkg`, magic \\x7FFIH) inspector for docs/ps5_dump.md.

Read-only and bounded: reads the 256-byte header, the trailing stored ZIP (central directory +
the stored `pfsimage.xml` member), the plaintext `param.json` in the \\x7FCNT container, and
sampled windows of the compressed body. Nothing is decrypted or decompressed. Digest, seed and
ICV values are never printed (only "matches"/"non-zero"); RPF9 key_ids are identifiers only.

Subcommands:
  header     \\x7FFIH header fields (+ cross-check against pfsimage.xml values).
  zip        Trailing ZIP: location and member list.
  inventory  pfsimage.xml config + inner `uroot/` tree, compared with the Xbox dump (--game-dir).
  param      Scalar fields of sce_sys/param.json from the \\x7FCNT container.
  rpf9-frag  Sample N windows of W MiB for `9FPR` literals and read the header fields that survive.
  entropy    Entropy / plaintext-magic census of N evenly spaced 1 MiB windows.

Python 3.13 standard library only.
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import math
import os
import struct
import sys
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

DEFAULT_PS5_DIR = os.environ.get("GTA6_PS5_DIR") or r"D:\Games\GTA6PS5"
MAGICS = {
    b"9FPR": "RPF9", b"\x7fELF": "ELF", b"\x4f\x15\x3d\x1d": "SELF", b"\x89PNG": "PNG",
    b"PK\x03\x04": "ZIPlocal", b"PFSC": "PFSC", b"RDS5": "RDS5", b"ETPF": "ETPF", b"SGD5": "SGD5",
    b"ADAT": "ADAT", b"KB2": "Bink2", b"\x7fFIH": "FIH", b"\x7fCNT": "CNT",
}


def find_pkg(args: argparse.Namespace) -> str:
    if args.pkg:
        return args.pkg
    hits = sorted(glob.glob(os.path.join(args.ps5_dir, "*.pkg")))
    if not hits:
        sys.exit(f"error: no .pkg in {args.ps5_dir} (use --pkg)")
    return hits[0]


def entropy(b: bytes) -> float:
    if not b:
        return 0.0
    c = collections.Counter(b)
    n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())


# ---------------------------------------------------------------------------
# trailing ZIP + pfsimage.xml
# ---------------------------------------------------------------------------

def zip_directory(pkg: str) -> Tuple[int, int, List[Dict[str, object]]]:
    """(eocd_offset, zip_start, members)."""
    size = os.path.getsize(pkg)
    tail = min(size, 1 << 20)
    with open(pkg, "rb") as f:
        f.seek(size - tail)
        buf = f.read(tail)
        i = buf.rfind(b"PK\x05\x06")
        if i < 0:
            raise ValueError("no ZIP end-of-central-directory record in the last 1 MiB")
        eocd = size - tail + i
        _sig, _d, _cd, _nh, n, cd_size, cd_off, _cl = struct.unpack_from("<IHHHHIIH", buf, i)
        zip_start = eocd - cd_size - cd_off
        f.seek(eocd - cd_size)
        cd = f.read(cd_size)
    members = []
    pos = 0
    while cd[pos:pos + 4] == b"PK\x01\x02":
        meth, mt, md, crc, csz, usz, nl, el, cl = struct.unpack_from("<HHHIIIHHH", cd, pos + 10)
        lho = struct.unpack_from("<I", cd, pos + 42)[0]
        name = cd[pos + 46:pos + 46 + nl].decode("utf-8", "replace")
        members.append({"name": name, "method": meth, "size": usz, "csize": csz, "lho": lho,
                        "date": f"{1980 + (md >> 9):04d}-{(md >> 5) & 15:02d}-{md & 31:02d}"})
        pos += 46 + nl + el + cl
    return eocd, zip_start, members


def read_member(pkg: str, want: str) -> bytes:
    _eocd, zip_start, members = zip_directory(pkg)
    for m in members:
        if m["name"] == want:
            if m["method"] != 0:
                raise ValueError(f"{want}: compressed member (method {m['method']}); not read")
            with open(pkg, "rb") as f:
                f.seek(zip_start + int(m["lho"]))
                lh = f.read(30)
                lnl, lel = struct.unpack_from("<HH", lh, 26)
                f.seek(zip_start + int(m["lho"]) + 30 + lnl + lel)
                return f.read(int(m["size"]))
    raise ValueError(f"{want} not in trailing ZIP")


def pfsimage(pkg: str) -> ET.Element:
    return ET.fromstring(read_member(pkg, "common/etc/pfsimage.xml"))


def _walk(node: ET.Element, path: List[str], out: List[Tuple[str, int, int]]) -> None:
    for ch in node:
        if ch.tag == "dir":
            _walk(ch, path + [ch.get("name", "")], out)
        elif ch.tag == "file":
            out.append(("/".join(path + [ch.get("name", "")]),
                        int(ch.get("plain") or ch.get("size") or 0), int(ch.get("poffset", "-1"))))


def numeric_texts(root: ET.Element) -> Dict[int, List[str]]:
    """Integer-valued element texts/attributes of pfsimage.xml (no digests: hex-byte lists are skipped)."""
    out: Dict[int, List[str]] = collections.defaultdict(list)
    for el in root.iter():
        vals = [(f"{el.tag}@text", (el.text or "").strip())] + [(f"{el.tag}@{k}", v) for k, v in el.attrib.items()]
        for label, v in vals:
            if not v or " " in v:
                continue
            try:
                out[int(v, 0)].append(label)
            except ValueError:
                pass
    return out


# ---------------------------------------------------------------------------
# subcommands
# ---------------------------------------------------------------------------

def cmd_header(args: argparse.Namespace) -> int:
    pkg = find_pkg(args)
    size = os.path.getsize(pkg)
    with open(pkg, "rb") as f:
        h = f.read(0x100)
    print(f"{os.path.basename(pkg)}: {size:,} bytes (0x{size:X}); magic={h[:4]!r}")
    try:
        nums = numeric_texts(pfsimage(pkg))
    except ValueError as e:
        nums = {}
        print(f"  (pfsimage.xml not read: {e})")
    # 32-byte digest fields: never printed (+0x30/+0x70/+0xD0 hold one repeated value, +0xB0 another).
    spans = [(0x30, 0x50), (0x70, 0x90), (0xB0, 0xD0), (0xD0, 0xF0)]
    in_digest = lambda o: any(a <= o < b for a, b in spans)  # noqa: E731
    for off in range(0x04, 0x100, 4):
        if in_digest(off):
            continue
        v = struct.unpack_from("<I", h, off)[0]
        if v:
            print(f"  +0x{off:02X} u32 0x{v:08X} ({v:,})" + (f"  = {sorted(set(nums[v]))[:4]}" if v in nums else ""))
    for off in range(0x08, 0x100, 8):
        if in_digest(off):
            continue
        v = struct.unpack_from("<Q", h, off)[0]
        if v and v >= 1 << 32:
            print(f"  +0x{off:02X} u64 0x{v:X} ({v:,})" + (f"  = {sorted(set(nums[v]))[:4]}" if v in nums else ""))
    for a, b in spans:
        print(f"  +0x{a:02X}..+0x{b - 1:02X}: 32-byte digest field, non-zero={any(h[a:b])} (bytes not printed)")
    blocks = collections.Counter(h[o:o + 32] for o in range(0, 0x100, 16) if any(h[o:o + 32]))
    for k, v in blocks.items():
        if v > 1:
            offs = [f"0x{o:X}" for o in range(0, 0x100, 16) if h[o:o + 32] == k]
            print(f"  repeated 32-byte value x{v} at {offs} (a digest; bytes not printed)")
    return 0


def cmd_zip(args: argparse.Namespace) -> int:
    pkg = find_pkg(args)
    size = os.path.getsize(pkg)
    eocd, zip_start, members = zip_directory(pkg)
    print(f"EOCD at 0x{eocd:X}; members={len(members)}; ZIP starts at 0x{zip_start:X} ({zip_start:,}); "
          f"ZIP length {size - zip_start:,} B")
    for m in members:
        print(f"  {m['name']:72s} method={m['method']} size={m['size']:>13,} date={m['date']}")
    return 0


def cmd_inventory(args: argparse.Namespace) -> int:
    pkg = find_pkg(args)
    root = pfsimage(pkg)
    cfg = root.find("config")
    prm = root.find("params")
    _eocd, zip_start, _m = zip_directory(pkg)
    print("== pfsimage.xml config")
    for k in ("content-id", "required-system-version", "drm-type", "content-type", "package-size", "version-date"):
        print(f"  {k}: {cfg.findtext(k) if cfg is not None else '?'}")
    if prm is not None:
        for k in ("contentVersion", "masterVersion"):
            print(f"  {k}: {prm.findtext(k)}")
    ci = root.find("chunkinfo")
    if ci is not None:
        print(f"  chunkinfo sdk={ci.get('sdk')} chunks={ci.find('chunks').get('num')} "
              f"scenarios={ci.find('scenarios').get('num')}")
    if cfg is not None and cfg.findtext("package-size"):
        print(f"  trailing ZIP starts at package-size: {zip_start == int(cfg.findtext('package-size'))}")
    outer = root.find("pfs-image")
    if outer is not None:
        sb = outer.find("sblock")
        print(f"== outer pfs-image v{outer.get('version')} offset={outer.get('offset')} "
              f"signed={sb.get('signed')} encrypted={sb.get('encrypted')}")
        of: List[Tuple[str, int, int]] = []
        _walk(outer.find("root"), [], of)
        for n, s, _ in of:
            print(f"  outer file {n} {s:,}")
    nested = root.find("nested-image")
    files: List[Tuple[str, int, int]] = []
    if nested is not None:
        nsb = nested.find("sblock")
        si = nsb.find("super-inode") if nsb is not None else None
        print(f"== nested-image v{nested.get('version')} inodes={si.get('inodes') if si is not None else '?'}")
        _walk(nested.find("root"), [], files)
    files = [(n[6:], s, o) for n, s, o in files if n.startswith("uroot/")]
    tot = sum(s for _, s, _ in files)
    print(f"  uroot files={len(files)} total={tot:,} ({tot / 2**30:.2f} GiB)")
    cats: Dict[str, int] = collections.Counter()
    catn: Dict[str, int] = collections.Counter()
    for n, s, _ in files:
        leaf = n.rsplit("/", 1)[-1]
        key = ("sce_sys/*" if n.startswith("sce_sys/") else "*_concat.rpf" if n.endswith("_concat.rpf")
               else (leaf.rsplit(".", 1)[-1] if "." in leaf else "(none)"))
        cats[key] += s
        catn[key] += 1
    for k, v in sorted(cats.items(), key=lambda kv: -kv[1]):
        print(f"    {k:14s} n={catn[k]:4d} {v:>18,} ({v / 2**30:8.2f} GiB)")
    if args.tree:
        for n, s, _ in files:
            if not n.startswith("sce_sys/trophy2/trophy00/"):
                print(f"  {s:>16,}  {n}")
    ps = {n: s for n, s, _ in files}
    xb: Dict[str, int] = {}
    xt: Dict[str, int] = {}
    if os.path.isdir(args.game_dir):
        for dp, _dn, fn in os.walk(args.game_dir):
            for x in fn:
                rel = os.path.relpath(os.path.join(dp, x), args.game_dir).replace("\\", "/")
                if x.endswith(".rpf"):
                    xb[rel] = os.path.getsize(os.path.join(dp, x))
                elif x.endswith(".ttpf"):
                    xt[rel] = os.path.getsize(os.path.join(dp, x))
    print(f"== RPF archives: PS5 base + _concat vs Xbox ({args.game_dir})")
    bases = sorted({(n[:-len("_concat.rpf")] + ".rpf") if n.endswith("_concat.rpf") else n
                    for n in ps if n.endswith(".rpf")} | set(xb))
    fmt = lambda v: f"{v:,}" if v is not None else "-"  # noqa: E731
    print(f"  {'archive':54s} {'PS5 .rpf':>15s} {'PS5 _concat':>17s} {'PS5 sum':>17s} {'Xbox':>17s} {'ratio':>6s}")
    for b in bases:
        a, c, x = ps.get(b), ps.get(b[:-4] + "_concat.rpf"), xb.get(b)
        sm = (a or 0) + (c or 0)
        r = f"{sm / x:6.2f}" if x and sm else "     -"
        print(f"  {b:54s} {fmt(a):>15s} {fmt(c):>17s} {fmt(sm if (a or c) else None):>17s} {fmt(x):>17s} {r}")
    ps_rpf = sum(s for n, s in ps.items() if n.endswith(".rpf"))
    print(f"  totals: PS5 {sum(1 for n in ps if n.endswith('.rpf'))} files {ps_rpf:,} ({ps_rpf / 2**30:.2f} GiB); "
          f"Xbox {len(xb)} files {sum(xb.values()):,} ({sum(xb.values()) / 2**30:.2f} GiB)")
    pt = {n: s for n, s in ps.items() if n.endswith(".ttpf")}
    same = sorted(set(pt) & set(xt))
    print(f"== TTPF: PS5 {len(pt)} files {sum(pt.values()):,} ({sum(pt.values()) / 2**30:.2f} GiB); "
          f"Xbox {len(xt)} files {sum(xt.values()):,} ({sum(xt.values()) / 2**30:.2f} GiB); same path {len(same)}")
    print(f"  PS5-only: {sorted(set(pt) - set(xt))}")
    print(f"  Xbox-only: {sorted(set(xt) - set(pt))}")
    rs = sorted(pt[n] / xt[n] for n in same)
    if rs:
        print(f"  size ratio PS5/Xbox: min {rs[0]:.2f} median {rs[len(rs) // 2]:.2f} max {rs[-1]:.2f}")
    return 0


def cmd_param(args: argparse.Namespace) -> int:
    pkg = find_pkg(args)
    root = pfsimage(pkg)
    co = None
    for el in root.iter():
        if el.tag == "container-offset" and (el.text or "").strip():
            co = int(el.text.strip(), 0)
            break
    ent = next((e for e in root.iter("entry") if e.get("name") == "param.json"), None)
    if co is None or ent is None:
        sys.exit("error: container-offset or param.json entry missing from pfsimage.xml")
    off, sz = int(ent.get("offset"), 0), int(ent.get("size"), 0)
    with open(pkg, "rb") as f:
        f.seek(co)
        magic = f.read(4)
        f.seek(co + off)
        data = f.read(sz)
    print(f"container @0x{co:X} magic={magic!r}; param.json @ +0x{off:X} ({sz:,} B)")
    keep = ("titleId", "contentId", "contentVersion", "masterVersion", "originContentVersion",
            "targetContentVersion", "requiredSystemSoftwareVersion", "sdkVersion", "applicationDrmType",
            "userDefinedParam1", "creationDate", "toolVersion", "mfsrVersion", "appSizeInGib")

    def walk(o, pre=""):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{pre}.{k}" if pre else k)
        elif not isinstance(o, list) and pre.rsplit(".", 1)[-1] in keep:
            print(f"  {pre} = {o}")
    walk(json.loads(data))
    return 0


def cmd_rpf9_frag(args: argparse.Namespace) -> int:
    pkg = find_pkg(args)
    size = os.path.getsize(pkg)
    w = args.mib << 20
    hits = 0
    const = collections.Counter()
    sub = collections.Counter()
    keys = collections.Counter()
    ver = collections.Counter()
    pref = collections.Counter()
    clean = 0
    with open(pkg, "rb") as f:
        for k in range(args.windows):
            off = ((size - w - (1 << 20)) * k // max(1, args.windows - 1)) & ~0xFFFF
            f.seek(off)
            d = f.read(w + 128)
            i = d.find(b"9FPR")
            while 0 <= i < w:
                hits += 1
                seg = d[i + 4:i + 64]
                for ca in (b"\x00\x70\x04\x00", b"\x00\x7a\x04\x00"):
                    j = seg.find(ca + b"\x50\x01\x00\x00")
                    if j < 0:
                        continue
                    const[f"0x{struct.unpack('<I', ca)[0]:08X}"] += 1
                    t = seg[j + 8:j + 24]
                    if len(t) == 16:
                        sf, _ec, kid, vf = struct.unpack("<IIII", t)
                        if (sf >> 16) in (1, 2) and ((vf >> 8) & 0xFF) == 0x0F:
                            clean += 1
                            sub[f"0x{sf:08X}"] += 1
                            keys[f"0x{kid:08X}"] += 1
                            ver[f"0x{vf:08X}"] += 1
                    if seg.find(b"\x4a\x4c\x73\xbd") >= 0:
                        pref["4a4c73bd"] += 1
                    elif seg.find(b"\x5f\x08\xda\xab") >= 0:
                        pref["5f08daab (Xbox)"] += 1
                    else:
                        pref["not in window"] += 1
                i = d.find(b"9FPR", i + 1)
    print(f"windows={args.windows} x {args.mib} MiB ({args.windows * w / 2**30:.2f} GiB read); '9FPR' literals={hits}")
    print("const_a next to const_b=0x150:", dict(const))
    print(f"rows with clean sub_flags/version_flags: {clean}")
    print("sub_flags:", dict(sub.most_common()))
    print("key_id:", dict(keys.most_common()))
    print("version_flags:", dict(ver.most_common()))
    print("TOC prefix (first 4 bytes after the header):", dict(pref))
    return 0


def cmd_entropy(args: argparse.Namespace) -> int:
    pkg = find_pkg(args)
    size = os.path.getsize(pkg)
    win = 1 << 20
    hist = collections.Counter()
    hmin, hmax = 9.0, 0.0
    with open(pkg, "rb") as f:
        for k in range(args.windows):
            off = ((size - win) * k // max(1, args.windows - 1)) & ~0xFFFF
            f.seek(off)
            b = f.read(win)
            e = entropy(b)
            hmin, hmax = min(hmin, e), max(hmax, e)
            z = b.count(0) / len(b)
            mc = collections.Counter(nm for m, nm in MAGICS.items() for _ in range(b.count(m)))
            cls = "zero" if z > 0.99 else ("high(>=7.99)" if e >= 7.99 else ("mid(7-7.99)" if e >= 7.0 else "low(<7)"))
            hist[cls] += 1
            if args.verbose:
                print(f"  0x{off:011X} ({off / 2**30:7.2f} GiB) H={e:6.4f} zero={z:5.3f} {cls} {dict(mc) if mc else ''}")
    print(f"windows={args.windows} x 1 MiB; H min {hmin:.4f} max {hmax:.4f}; classes: {dict(hist)}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="PS5 .pkg (\\x7FFIH) inspector: header, trailing ZIP, pfsimage.xml "
                                             "tree, param.json, RPF9 header fragments. Read-only, bounded reads.")
    ap.add_argument("--ps5-dir", default=DEFAULT_PS5_DIR,
                    help=r"PS5 dump folder holding one .pkg (default: env GTA6_PS5_DIR, else D:\Games\GTA6PS5)")
    ap.add_argument("--pkg", default="", help="Explicit .pkg path (overrides --ps5-dir)")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("header", help="\\x7FFIH header fields").set_defaults(func=cmd_header)
    sub.add_parser("zip", help="Trailing ZIP member list").set_defaults(func=cmd_zip)
    p = sub.add_parser("inventory", help="pfsimage.xml config + inner tree vs the Xbox dump (--game-dir)")
    p.add_argument("--tree", action="store_true", help="Print every inner file")
    p.set_defaults(func=cmd_inventory)
    sub.add_parser("param", help="param.json scalar fields").set_defaults(func=cmd_param)
    p = sub.add_parser("rpf9-frag", help="Sample windows for 9FPR header fragments")
    p.add_argument("--windows", type=int, default=48)
    p.add_argument("--mib", type=int, default=32)
    p.set_defaults(func=cmd_rpf9_frag)
    p = sub.add_parser("entropy", help="Entropy census of evenly spaced 1 MiB windows")
    p.add_argument("--windows", type=int, default=120)
    p.add_argument("--verbose", "-v", action="store_true")
    p.set_defaults(func=cmd_entropy)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
