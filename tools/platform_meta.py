#!/usr/bin/env python3
"""
Loose platform files of the Xbox GDK dump (docs/platform_metadata.md): the gameconfig registry
hive, the gameos.xvd header, PE facts for the exe / bundled DLLs / Catalog000.bin, literal
string RVAs, Bink stream 4CCs and the install-layout launch marker.

Read-only. Nothing is decrypted. The XVD key-material field is reported only as zero/non-zero,
and RSA signatures / digests are never printed.

Subcommands:
  regf      Dump microsoft_gameconfig.bin (regf hive): header, keys, values.
  xvd       gameos.xvd header fields (community xvdtool layout; field names are labels only).
  pe        Size, SHA-256, PE header, sections + entropy, TLS callbacks, LoadConfig GuardFlags,
            export DLL name, .xbld strings, VS_FIXEDFILEINFO versions (default: exe, DLLs, catalog).
  strings   First RVA + occurrence count of literal strings (ASCII and UTF-16LE) in a PE.
  bink      Count Bink stream 4CCs (KB2x / BIKx) in Bink2Scarlett.dll.
  layout    Chunk markers in layout_*_xs.xml and the bytes of Update.alignmentchunk.

Python 3.13 standard library only.
"""

from __future__ import annotations

import argparse
import datetime
import glob
import hashlib
import math
import os
import re
import struct
import sys
import uuid
from collections import Counter
from typing import List, Optional

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402
from exe_inspect import Pe64Image  # noqa: E402

EXE = "game_scarlett_master.exe"


def entropy(b: bytes) -> float:
    if not b:
        return 0.0
    c = Counter(b)
    n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def filetime(x: int) -> str:
    return (datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=x // 10)).isoformat() + "Z"


def _path(args: argparse.Namespace, rel: str) -> str:
    return rel if os.path.isabs(rel) else os.path.join(args.game_dir, rel)


# ---------------------------------------------------------------------------
# regf
# ---------------------------------------------------------------------------

REGTYPES = {0: "NONE", 1: "SZ", 2: "EXPAND_SZ", 3: "BINARY", 4: "DWORD", 7: "MULTI_SZ", 11: "QWORD"}


class Hive:
    BASE = 0x1000

    def __init__(self, data: bytes) -> None:
        if data[:4] != b"regf":
            raise ValueError("not a regf hive")
        self.d = data

    def cell(self, off: int) -> int:
        return self.BASE + off + 4

    def value(self, off: int):
        d = self.d
        o = self.cell(off)
        if d[o:o + 2] != b"vk":
            raise ValueError(f"bad vk cell at 0x{off:X}")
        nlen, dlen, doff, vtype, flags = struct.unpack_from("<HIIIH", d, o + 2)
        raw_name = d[o + 0x14:o + 0x14 + nlen]
        name = raw_name.decode("latin-1") if flags & 1 else raw_name.decode("utf-16-le")
        inline = dlen & 0x80000000
        dlen &= 0x7FFFFFFF
        raw = struct.pack("<I", doff)[:dlen] if inline else d[self.cell(doff):self.cell(doff) + dlen]
        if vtype in (1, 2):
            v = raw.decode("utf-16-le", "replace").rstrip("\0")
        elif vtype == 7:
            v = [x for x in raw.decode("utf-16-le", "replace").split("\0") if x]
        elif vtype == 4:
            x = struct.unpack("<I", raw[:4])[0]
            v = f"{x} (0x{x:08X})"
        elif vtype == 11:
            x = struct.unpack("<Q", raw[:8])[0]
            v = f"{x} (0x{x:016X})"
        else:
            v = raw.hex()
        return name or "(default)", REGTYPES.get(vtype, str(vtype)), v

    def subkeys(self, listoff: int) -> List[int]:
        d = self.d
        o = self.cell(listoff)
        sig = d[o:o + 2]
        n = struct.unpack_from("<H", d, o + 2)[0]
        if sig in (b"lf", b"lh"):
            return [struct.unpack_from("<I", d, o + 4 + 8 * i)[0] for i in range(n)]
        if sig == b"li":
            return [struct.unpack_from("<I", d, o + 4 + 4 * i)[0] for i in range(n)]
        if sig == b"ri":
            out: List[int] = []
            for i in range(n):
                out += self.subkeys(struct.unpack_from("<I", d, o + 4 + 4 * i)[0])
            return out
        return []

    def walk(self, off: int, depth: int = 0) -> None:
        d = self.d
        o = self.cell(off)
        if d[o:o + 2] != b"nk":
            raise ValueError(f"bad nk cell at 0x{off:X}")
        flags = struct.unpack_from("<H", d, o + 2)[0]
        nsub, = struct.unpack_from("<I", d, o + 0x14)
        sublist, = struct.unpack_from("<I", d, o + 0x1C)
        nval, = struct.unpack_from("<I", d, o + 0x24)
        vlist, = struct.unpack_from("<I", d, o + 0x28)
        nlen, = struct.unpack_from("<H", d, o + 0x48)
        raw = d[o + 0x4C:o + 0x4C + nlen]
        name = raw.decode("latin-1") if flags & 0x20 else raw.decode("utf-16-le")
        ind = "  " * depth
        print(f"{ind}[{name}]")
        if nval:
            vo = self.cell(vlist)
            for i in range(nval):
                n, t, v = self.value(struct.unpack_from("<I", d, vo + 4 * i)[0])
                print(f"{ind}  {n} ({t}) = {v}")
        if nsub:
            for s in self.subkeys(sublist):
                self.walk(s, depth + 1)


def cmd_regf(args: argparse.Namespace) -> int:
    p = _path(args, args.hive)
    with open(p, "rb") as f:
        data = f.read()
    h = Hive(data)
    seq1, seq2, ts = struct.unpack_from("<IIQ", data, 4)
    maj, mnr, typ, fmt, root, hlen = struct.unpack_from("<IIIIII", data, 20)
    fname = data[0x30:0x70].decode("utf-16-le", "replace").rstrip("\0")
    print(f"{os.path.basename(p)}: {len(data):,} bytes; regf seq={seq1}/{seq2} version={maj}.{mnr} type={typ} "
          f"format={fmt} root_cell=0x{root:X} hbins_len=0x{hlen:X}")
    print(f"embedded file name: {fname}")
    print(f"last written: {filetime(ts)}")
    h.walk(root)
    return 0


# ---------------------------------------------------------------------------
# xvd
# ---------------------------------------------------------------------------

def cmd_xvd(args: argparse.Namespace) -> int:
    p = _path(args, args.xvd)
    size = os.path.getsize(p)
    with open(p, "rb") as f:
        h = f.read(0x1000)
        mid = size // 2
        f.seek(mid)
        body_mid = f.read(0x10000)
        f.seek(size - 0x10000)
        body_end = f.read(0x10000)
    print(f"{os.path.basename(p)}: {size:,} bytes; +0x200 magic={h[0x200:0x208]!r} (+0x000..+0x1FF signature not printed)")
    vf, fv, created, drive = struct.unpack_from("<IIQQ", h, 0x208)
    print(f"  +0x208 VolumeFlags=0x{vf:X} (bit0 ReadOnly={vf & 1}, EncryptionDisabled bit1={(vf >> 1) & 1})  "
          f"+0x20C FormatVersion={fv}")
    print(f"  +0x210 FileTimeCreated={filetime(created)}  +0x218 DriveSize=0x{drive:X} ({drive / 2**20:.0f} MiB)")
    print(f"  +0x220 VDUID={uuid.UUID(bytes_le=h[0x220:0x230])}  +0x230 UDUID non-zero={any(h[0x230:0x240])}")
    print(f"  +0x240 TopHashBlockHash non-zero={any(h[0x240:0x260])}  "
          f"+0x260 OriginalXvcDataHash non-zero={any(h[0x260:0x280])}")
    t, ct, emb, ud, xvc, dyn, bs = struct.unpack_from("<IIIIIII", h, 0x280)
    print(f"  +0x280 Type={t} +0x284 ContentType={ct} +0x288 EmbeddedXvdLength=0x{emb:X} "
          f"+0x28C UserDataLength=0x{ud:X} +0x290 XvcDataLength=0x{xvc:X} +0x294 DynamicHeaderLength=0x{dyn:X} "
          f"+0x298 BlockSize=0x{bs:X}")
    print(f"  +0x30C PECatalogHash non-zero={any(h[0x30C:0x32C])}  +0x34C KeyMaterial non-zero={any(h[0x34C:0x36C])} "
          f"(value not printed)")
    print(f"  +0x3AC PDUID={uuid.UUID(bytes_le=h[0x3AC:0x3BC])}")
    pv = struct.unpack_from("<Q", h, 0x3BC)[0]
    print(f"  +0x3BC PackageVersion raw=0x{pv:016X} -> {(pv >> 48) & 0x7FFF}.{(pv >> 32) & 0xFFFF}."
          f"{(pv >> 16) & 0xFFFF}.{pv & 0xFFFF} (top bit {pv >> 63})")
    print("  +0x3C4 PECatalogCaps " + ",".join(f"0x{x:X}" for x in struct.unpack_from("<16H", h, 0x3C4)))
    print("  +0x3E4 PECatalogs non-zero slots " + str([any(h[0x3E4 + 32 * i:0x404 + 32 * i]) for i in range(4)]))
    print(f"  body entropy: middle 64 KiB {entropy(body_mid):.4f}, last 64 KiB {entropy(body_end):.4f}")
    return 0


# ---------------------------------------------------------------------------
# pe
# ---------------------------------------------------------------------------

def default_pe_files(game_dir: str) -> List[str]:
    out = [EXE] if os.path.isfile(os.path.join(game_dir, EXE)) else []
    out += sorted(os.path.basename(p) for p in glob.glob(os.path.join(game_dir, "*.dll")))
    if os.path.isfile(os.path.join(game_dir, "Catalog000.bin")):
        out.append("Catalog000.bin")
    return out


def fixed_file_info(data: bytes) -> Optional[str]:
    i = data.find(struct.pack("<I", 0xFEEF04BD))
    if i < 0:
        return None
    _sig, _sv, fms, fls, pms, pls = struct.unpack_from("<6I", data, i)
    return (f"file {fms >> 16}.{fms & 0xFFFF}.{fls >> 16}.{fls & 0xFFFF} / "
            f"product {pms >> 16}.{pms & 0xFFFF}.{pls >> 16}.{pls & 0xFFFF}")


def pe_report(path: str, show_sections: bool) -> None:
    img = Pe64Image(path)
    d = img.data
    opt = img.e_lfanew + 24
    checksum = struct.unpack_from("<I", d, opt + 64)[0]
    print(f"== {os.path.basename(path)}: {img.file_size:,} bytes sha256={hashlib.sha256(d).hexdigest()}")
    ts = img.timestamp
    when = img.timestamp_utc() if 0 < ts < 0x80000000 else "n/a (not a date)"
    print(f"  machine=0x{img.machine:X} characteristics=0x{img.characteristics:04X} timestamp=0x{ts:08X} ({when}) "
          f"linker={img.linker_major}.{img.linker_minor} subsystem={img.subsystem} dll_chars=0x{img.dll_chars:04X} "
          f"checksum=0x{checksum:08X} entry=0x{img.entry_point:08X} image_base=0x{img.image_base:X} "
          f"size_of_image=0x{img.size_of_image:X} data_dirs={img.num_data_dirs}")
    sec_dir = img.data_dirs.get("Security")
    print(f"  Authenticode (Security dir): {'present' if sec_dir else 'none'}; "
          f"resources: {'present' if 'Resource' in img.data_dirs else 'none'}")
    if "TLS" in img.data_dirs:
        to = img.rva_to_off(img.data_dirs["TLS"][0])
        cb_va = struct.unpack_from("<Q", d, to + 24)[0] if to is not None else 0
        cbs = []
        co = img.rva_to_off(cb_va - img.image_base) if cb_va else None
        while co is not None:
            va = struct.unpack_from("<Q", d, co)[0]
            if not va:
                break
            cbs.append(va - img.image_base)
            co += 8
        print(f"  TLS callbacks: {len(cbs)} " + " ".join(f"0x{r:08X}" for r in cbs))
    if "LoadConfig" in img.data_dirs:
        lo = img.rva_to_off(img.data_dirs["LoadConfig"][0])
        if lo is not None:
            lsz = struct.unpack_from("<I", d, lo)[0]
            gf = struct.unpack_from("<I", d, lo + 0x90)[0] if lsz >= 0x94 else None
            print(f"  LoadConfig size=0x{lsz:X} GuardFlags=" + ("n/a" if gf is None else f"0x{gf:X}"))
    ex = img.parse_exports()
    if ex.get("dll_name"):
        print(f"  export DLL name: {ex['dll_name']} ({len(ex['names'])} named exports)")
    ffi = fixed_file_info(d)
    if ffi:
        print(f"  VS_FIXEDFILEINFO: {ffi}")
    for x in img.parse_xbld():
        print(f"  .xbld @0x{x['vaddr']:X}: " + " | ".join(x["entries"]))
    if show_sections:
        for s in img.sections:
            body = d[s.raw_ptr:s.raw_ptr + s.raw_size]
            print(f"    {s.name or '(unnamed)':8s} va=0x{s.vaddr:08X} vsize=0x{s.vsize:X} raw=0x{s.raw_size:X} "
                  f"flags=0x{s.flags:08X} entropy={entropy(body):.3f}")


def cmd_pe(args: argparse.Namespace) -> int:
    for rel in (args.file or default_pe_files(args.game_dir)):
        try:
            pe_report(_path(args, rel), not args.no_sections)
        except ValueError as e:
            print(f"== {rel}: {e}")
    return 0


# ---------------------------------------------------------------------------
# strings / bink / layout
# ---------------------------------------------------------------------------

def cmd_strings(args: argparse.Namespace) -> int:
    img = Pe64Image(_path(args, args.pe))
    d = img.data

    def where(off: int):
        for s in img.sections:
            if s.raw_ptr <= off < s.raw_ptr + s.raw_size:
                return s.name, off - s.raw_ptr + s.vaddr
        return "?", None

    for lit in args.literal:
        hits = []
        for enc, tag in (("ascii", "A"), ("utf-16-le", "U")):
            try:
                needle = lit.encode(enc)
            except UnicodeEncodeError:
                continue
            i = d.find(needle)
            while i != -1:
                hits.append((tag, i))
                i = d.find(needle, i + 1)
        if not hits:
            print(f"MISSING  {lit!r}")
            continue
        tag, off = hits[0]
        sec, rva = where(off)
        r = f"RVA 0x{rva:08X}" if rva is not None else f"file 0x{off:X}"
        print(f"{len(hits):3d}x  {tag} {sec:8s} {r}  {lit!r}")
    return 0


def cmd_bink(args: argparse.Namespace) -> int:
    with open(_path(args, args.dll), "rb") as f:
        data = f.read()
    c = Counter(m.group(0).decode("ascii") for m in re.finditer(rb"(?:KB2|BIK)[a-z]", data))
    print(", ".join(f"{k} {v}" for k, v in sorted(c.items())))
    return 0


def cmd_layout(args: argparse.Namespace) -> int:
    for p in sorted(glob.glob(os.path.join(args.game_dir, "layout_*_xs.xml"))):
        with open(p, encoding="utf-8", errors="replace") as f:
            txt = f.read()
        marks = re.findall(r'<Chunk\s+Id="(\d+)"([^>]*)>', txt)
        tagged = [(cid, a.strip()) for cid, a in marks if "Marker" in a]
        print(f"{os.path.basename(p)}: {len(marks)} chunks; chunks with a Marker attribute: {tagged}")
    p = os.path.join(args.game_dir, "Update.alignmentchunk")
    if os.path.isfile(p):
        with open(p, "rb") as f:
            b = f.read(64)
        print(f"Update.alignmentchunk: {os.path.getsize(p)} byte(s): {b.hex(' ')}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Xbox GDK loose platform files: hive, XVD header, PE facts. Read-only.")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("regf", help="Dump microsoft_gameconfig.bin (regf hive)")
    p.add_argument("hive", nargs="?", default="microsoft_gameconfig.bin")
    p.set_defaults(func=cmd_regf)

    p = sub.add_parser("xvd", help="gameos.xvd header fields (no key material, no signature)")
    p.add_argument("xvd", nargs="?", default="gameos.xvd")
    p.set_defaults(func=cmd_xvd)

    p = sub.add_parser("pe", help="PE facts for the exe, bundled DLLs and Catalog000.bin")
    p.add_argument("file", nargs="*", help="PE file(s), absolute or relative to --game-dir")
    p.add_argument("--no-sections", action="store_true", help="Skip the per-section table")
    p.set_defaults(func=cmd_pe)

    p = sub.add_parser("strings", help="First RVA and count of literal strings (ASCII + UTF-16LE)")
    p.add_argument("pe", help=f"PE file, e.g. {EXE}")
    p.add_argument("literal", nargs="+")
    p.set_defaults(func=cmd_strings)

    p = sub.add_parser("bink", help="Bink stream 4CC counts in Bink2Scarlett.dll")
    p.add_argument("dll", nargs="?", default="Bink2Scarlett.dll")
    p.set_defaults(func=cmd_bink)

    p = sub.add_parser("layout", help="layout_*_xs.xml chunk markers + Update.alignmentchunk bytes")
    p.set_defaults(func=cmd_layout)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
