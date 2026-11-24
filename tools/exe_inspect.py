#!/usr/bin/env python3
"""
GTA VI (Xbox Series X|S / Scarlett) Executable Metadata & Subsystem Inspector.

Read-only static PE32+ metadata, build provenance (.xbld / RSDS PDB), Scarlett
hardware/middleware import table, MSVC RTTI, and RAGE 9 subsystem string
analyzer for `game_scarlett_master.exe`.

Zero external dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import struct
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402

TOOL = "exe_inspect"
DEFAULT_EXE = "game_scarlett_master.exe"


SCARLETT_KEY_DLLS = {
    "d3d12_xs.dll",
    "xg_xs.dll",
    "XboxBvhBuilder.dll",
    "XCRDAPI.dll",
    "chad.dll",
    "xapu.dll",
    "AcpHal.dll",
    "amd_fidelityfx_loader_xbox.dll",
    "Bink2Scarlett.dll",
    "xmem.dll",
    "GameInput.dll",
    "libHttpClient.GDK.dll",
}

DATA_DIR_NAMES = [
    "Export",
    "Import",
    "Resource",
    "Exception",
    "Security",
    "BaseReloc",
    "Debug",
    "Architecture",
    "GlobalPtr",
    "TLS",
    "LoadConfig",
    "BoundImport",
    "IAT",
    "DelayImport",
    "CLR",
    "Reserved",
]

SHADER_PREFIXES = (
    "ped_",
    "water_",
    "standard_",
    "weapon_",
    "deferred_",
    "deepsurface_",
    "postfx_",
    "vfx_",
    "tiled_",
    "bvh_",
    "river_",
    "road_",
    "scaleform_",
    "cascadeshadows_",
    "minimap_",
    "sky_",
    "terrain_",
)


@dataclass
class PeSection:
    index: int
    name: str
    vaddr: int
    vsize: int
    raw_ptr: int
    raw_size: int
    flags: int


class Pe64Image:
    """Lightweight read-only PE32+ parser."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.file_size = os.path.getsize(path)
        with open(path, "rb") as f:
            self.data = f.read()

        if len(self.data) < 0x100 or self.data[:2] != b"MZ":
            raise ValueError(f"Not a valid MZ/PE executable: {path}")

        self.e_lfanew = struct.unpack_from("<I", self.data, 0x3C)[0]
        if self.data[self.e_lfanew : self.e_lfanew + 4] != b"PE\x00\x00":
            raise ValueError("Missing PE\\x00\\x00 signature")

        coff_off = self.e_lfanew + 4
        (
            self.machine,
            self.num_sections,
            self.timestamp,
            _,
            _,
            self.opt_size,
            self.characteristics,
        ) = struct.unpack_from("<HHIIIHH", self.data, coff_off)

        opt_off = coff_off + 20
        self.opt_magic = struct.unpack_from("<H", self.data, opt_off)[0]
        if self.opt_magic != 0x20B:
            raise ValueError(f"Expected PE32+ (0x20b), got {hex(self.opt_magic)}")

        self.linker_major, self.linker_minor = struct.unpack_from("<BB", self.data, opt_off + 2)
        self.entry_point = struct.unpack_from("<I", self.data, opt_off + 16)[0]
        self.image_base = struct.unpack_from("<Q", self.data, opt_off + 24)[0]
        self.size_of_image = struct.unpack_from("<I", self.data, opt_off + 56)[0]
        self.subsystem, self.dll_chars = struct.unpack_from("<HH", self.data, opt_off + 68)
        self.num_data_dirs = struct.unpack_from("<I", self.data, opt_off + 108)[0]

        self.data_dirs: Dict[str, Tuple[int, int]] = {}
        dd_off = opt_off + 112
        for i in range(min(self.num_data_dirs, len(DATA_DIR_NAMES))):
            rva, sz = struct.unpack_from("<II", self.data, dd_off + i * 8)
            if rva or sz:
                self.data_dirs[DATA_DIR_NAMES[i]] = (rva, sz)

        self.sections: List[PeSection] = []
        sec_off = opt_off + self.opt_size
        for i in range(self.num_sections):
            sh = self.data[sec_off + i * 40 : sec_off + (i + 1) * 40]
            name = sh[:8].rstrip(b"\x00").decode("ascii", "replace")
            vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", sh, 8)
            flags = struct.unpack_from("<I", sh, 36)[0]
            self.sections.append(PeSection(i, name, vaddr, vsize, rptr, rsize, flags))

    def rva_to_off(self, rva: int) -> Optional[int]:
        for sec in self.sections:
            span = max(sec.vsize, sec.raw_size)
            if sec.vaddr <= rva < sec.vaddr + span:
                off = sec.raw_ptr + (rva - sec.vaddr)
                if off < self.file_size:
                    return off
        return None

    def read_cstr(self, off: int) -> str:
        end = self.data.index(b"\x00", off)
        return self.data[off:end].decode("ascii", "replace")

    def get_section(self, name: str) -> Optional[PeSection]:
        for sec in self.sections:
            if sec.name == name:
                return sec
        return None

    def get_section_bytes(self, name: str) -> bytes:
        sec = self.get_section(name)
        if not sec:
            return b""
        return self.data[sec.raw_ptr : sec.raw_ptr + sec.raw_size]

    def timestamp_utc(self) -> str:
        return datetime.datetime.fromtimestamp(self.timestamp, datetime.timezone.utc).isoformat()

    def pdata_function_count(self) -> int:
        if "Exception" not in self.data_dirs:
            return 0
        _, sz = self.data_dirs["Exception"]
        return sz // 12

    def parse_debug_codeview(self) -> List[Dict[str, object]]:
        out: List[Dict[str, object]] = []
        if "Debug" not in self.data_dirs:
            return out
        drva, dsz = self.data_dirs["Debug"]
        doff = self.rva_to_off(drva)
        if doff is None:
            return out
        for i in range(dsz // 28):
            _, dts, dmaj, dmin, dtype, dsize, daddr, dptr = struct.unpack_from(
                "<IIHHIIII", self.data, doff + i * 28
            )
            entry: Dict[str, object] = {
                "index": i,
                "type": dtype,
                "size": dsize,
                "file_offset": dptr,
            }
            if dtype == 2 and dptr and dsize >= 24 and self.data[dptr : dptr + 4] == b"RSDS":
                guid_bytes = self.data[dptr + 4 : dptr + 20]
                age = struct.unpack_from("<I", self.data, dptr + 20)[0]
                pdb_path = self.data[dptr + 24 : dptr + dsize].split(b"\x00", 1)[0].decode(
                    "ascii", "replace"
                )
                entry["signature"] = "RSDS"
                entry["guid_hex"] = guid_bytes.hex()
                entry["guid_ascii_hint"] = "".join(
                    chr(b) if 32 <= b < 127 else "." for b in guid_bytes
                )
                entry["age"] = age
                entry["pdb_path"] = pdb_path
            out.append(entry)
        return out

    def parse_xbld(self) -> List[Dict[str, object]]:
        out: List[Dict[str, object]] = []
        for sec in self.sections:
            if sec.name == ".xbld":
                raw = self.data[sec.raw_ptr : sec.raw_ptr + min(sec.vsize, sec.raw_size)]
                entries = [s.decode("ascii", "replace") for s in raw.split(b"\x00") if s]
                out.append(
                    {
                        "vaddr": sec.vaddr,
                        "vsize": sec.vsize,
                        "entries": entries,
                    }
                )
        return out

    def parse_exports(self) -> Dict[str, object]:
        if "Export" not in self.data_dirs:
            return {"dll_name": None, "names": []}
        erva, _ = self.data_dirs["Export"]
        eoff = self.rva_to_off(erva)
        if eoff is None:
            return {"dll_name": None, "names": []}
        _, _, _, _, ename_rva, base, nfuncs, nnames, f_rva, n_rva, _ = struct.unpack_from(
            "<IIHHIIIIIII", self.data, eoff
        )
        en_off = self.rva_to_off(ename_rva)
        dll_name = self.read_cstr(en_off) if en_off is not None else None
        names: List[str] = []
        n_off = self.rva_to_off(n_rva)
        if n_off is not None:
            for i in range(nnames):
                nrva = struct.unpack_from("<I", self.data, n_off + i * 4)[0]
                str_off = self.rva_to_off(nrva)
                if str_off is not None:
                    names.append(self.read_cstr(str_off))
        return {"dll_name": dll_name, "base": base, "num_functions": nfuncs, "names": names}

    def parse_imports(self) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {}
        if "Import" not in self.data_dirs:
            return out
        irva, _ = self.data_dirs["Import"]
        ioff = self.rva_to_off(irva)
        if ioff is None:
            return out
        pos = ioff
        while True:
            ilt, _, _, name_rva, iat = struct.unpack_from("<IIIII", self.data, pos)
            if not name_rva and not ilt:
                break
            noff = self.rva_to_off(name_rva)
            if noff is None:
                break
            dll = self.read_cstr(noff)
            t_off = self.rva_to_off(ilt if ilt else iat)
            funcs: List[str] = []
            if t_off is not None:
                idx = 0
                while True:
                    val = struct.unpack_from("<Q", self.data, t_off + idx * 8)[0]
                    if val == 0:
                        break
                    if val & (1 << 63):
                        funcs.append(f"Ordinal#{val & 0xFFFF}")
                    else:
                        foff = self.rva_to_off(val & 0x7FFFFFFF)
                        if foff is not None:
                            funcs.append(self.read_cstr(foff + 2))
                    idx += 1
            out[dll] = funcs
            pos += 20
        return out

    def scan_rtti(self) -> Tuple[List[str], Counter]:
        rtti_re = re.compile(rb"\.\?A[VUW][^\x00]{2,200}@@")
        unique = sorted(set(m.decode("ascii", "replace") for m in rtti_re.findall(self.data)))
        ns_counts: Counter = Counter()
        for sym in unique:
            body = sym[4:-2]
            parts = [x for x in body.split("@") if x]
            ns_counts[parts[-1] if len(parts) >= 2 else "<global>"] += 1
        return unique, ns_counts

    def extract_rdata_strings(self, min_len: int = 4) -> List[str]:
        rdata = self.get_section_bytes(".rdata")
        pat = re.compile(rb"[\x20-\x7e]{" + str(min_len).encode() + rb",}")
        return sorted(set(m.decode("ascii") for m in pat.findall(rdata)))

    def analyze_subsystems(self) -> Dict[str, object]:
        strs = self.extract_rdata_strings(min_len=4)
        stores = [s for s in strs if s.endswith("Store") and re.match(r"^[A-Za-z0-9_]+$", s)]
        aud_classes = [s for s in strs if re.match(r"^aud[A-Z][A-Za-z0-9_]+$", s)]
        vfs_paths = [
            s
            for s in strs
            if re.search(
                r"\b(common|platform|americas|commoncrc|s_common|s_platform|extra|scrc|store):/",
                s,
            )
        ]
        shader_families: Dict[str, List[str]] = {}
        for pfx in SHADER_PREFIXES:
            hits = [s for s in strs if s.startswith(pfx) and re.match(r"^[a-z0-9_]+$", s)]
            if hits:
                shader_families[pfx] = hits

        meshlet_hits = [s for s in strs if "meshlet" in s.lower() and len(s) < 80]
        vbuffer_hits = [
            s
            for s in strs
            if ("visibility" in s.lower() or "vbuffer" in s.lower())
            and re.match(r"^[A-Za-z0-9_ ]+$", s)
            and len(s) < 64
        ]
        directstorage_hits = [s for s in strs if "directstorage" in s.lower()]
        sga_hits = [s for s in strs if s.startswith("sga") and re.match(r"^[A-Za-z0-9_]+$", s)]

        return {
            "unique_rdata_strings": len(strs),
            "streaming_stores": stores,
            "audio_sound_classes": aud_classes,
            "vfs_paths": vfs_paths,
            "shader_families": shader_families,
            "meshlet_strings": meshlet_hits,
            "visibility_vbuffer_strings": vbuffer_hits,
            "directstorage_strings": directstorage_hits,
            "sga_strings": sga_hits,
        }


def harvest_exe_identifiers(exe_path: str) -> Set[str]:
    """Harvest clean identifier tokens from .rdata of a Scarlett/PC PE32+ executable."""
    out: Set[str] = set()
    if not os.path.isfile(exe_path):
        return out
    pe = Pe64Image(exe_path)
    rdata = pe.get_section_bytes(".rdata")
    tok_re = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,80}")
    for m in re.findall(rb"[\x20-\x7e]{3,128}", rdata):
        s = m.decode("ascii")
        if len(s) <= 96 and " " not in s:
            out.add(s)
        for tok in tok_re.findall(s):
            out.add(tok)
    return out


# ---------------------------------------------------------------------------
# CLI Commands
# ---------------------------------------------------------------------------

def cmd_summary(args: argparse.Namespace) -> int:
    pe = Pe64Image(args.exe)
    imports = pe.parse_imports()
    exports = pe.parse_exports()
    debug = pe.parse_debug_codeview()
    xbld = pe.parse_xbld()

    print(f"File           : {pe.path}")
    print(f"Size           : {pe.file_size:,} bytes ({pe.file_size / (1024 * 1024):.2f} MB)")
    print(f"Machine        : {hex(pe.machine)} (x86-64 PE32+)")
    print(f"Build Time UTC : {pe.timestamp_utc()} (0x{pe.timestamp:08X})")
    print(f"Linker         : {pe.linker_major}.{pe.linker_minor}")
    print(f"ImageBase      : 0x{pe.image_base:X}")
    print(f"EntryPoint RVA : 0x{pe.entry_point:X}")
    print(f"SizeOfImage    : 0x{pe.size_of_image:X} ({pe.size_of_image / (1024 * 1024):.2f} MB)")
    print(f".pdata Funcs   : {pe.pdata_function_count():,}")
    print(f"Import DLLs    : {len(imports)} ({sum(len(v) for v in imports.values()):,} total imports)")
    print(f"Exports        : {len(exports['names'])} ({exports['names']})")

    print("\nSections:")
    for sec in pe.sections:
        print(
            f"  [{sec.index}] {sec.name:8s}  VA=0x{sec.vaddr:08X}  "
            f"VSize=0x{sec.vsize:08X}  Raw=0x{sec.raw_ptr:08X}  "
            f"RSize=0x{sec.raw_size:08X}  Flags=0x{sec.flags:08X}"
        )

    if debug:
        print("\nDebug / CodeView:")
        for d in debug:
            if "pdb_path" in d:
                print(f"  PDB Path : {d['pdb_path']}")
                print(f"  GUID Hint: {d['guid_ascii_hint']}  Age={d['age']}")

    if xbld:
        print("\nXbox Build Provenance (.xbld):")
        for blk in xbld:
            print(f"  [VA 0x{blk['vaddr']:X}, {blk['vsize']} B]")
            for line in blk["entries"]:
                print(f"    {line}")
    return 0


def cmd_imports(args: argparse.Namespace) -> int:
    pe = Pe64Image(args.exe)
    imports = pe.parse_imports()
    filt = args.dll.lower() if args.dll else None
    for dll, funcs in sorted(imports.items(), key=lambda kv: kv[0].lower()):
        if args.scarlett_only and dll not in SCARLETT_KEY_DLLS:
            continue
        if filt and filt not in dll.lower():
            continue
        print(f"{dll} ({len(funcs)} imports):")
        for fn in funcs:
            print(f"  - {fn}")
    return 0


def cmd_rtti(args: argparse.Namespace) -> int:
    pe = Pe64Image(args.exe)
    unique, ns_counts = pe.scan_rtti()
    print(f"Unique MSVC RTTI TypeDescriptors: {len(unique):,}")
    print("Namespace distribution:")
    for ns, count in ns_counts.most_common():
        print(f"  {ns:24s}: {count:,}")
    if args.list:
        print("\nTypeDescriptors:")
        for sym in unique:
            print(f"  {sym}")
    return 0


def cmd_subsystems(args: argparse.Namespace) -> int:
    pe = Pe64Image(args.exe)
    info = pe.analyze_subsystems()
    if args.json:
        print(json.dumps(info, indent=2))
        return 0

    print(f"Unique .rdata ASCII strings (>=4 chars): {info['unique_rdata_strings']:,}")
    print(f"\nStreaming *Store names ({len(info['streaming_stores'])}):")
    print("  " + ", ".join(info["streaming_stores"]))

    print(f"\naud*Sound audio classes ({len(info['audio_sound_classes'])}):")
    print("  " + ", ".join(info["audio_sound_classes"]))

    print(f"\nDirectStorage / SGA / Meshlets / Visibility Buffer:")
    print(f"  DirectStorage : {info['directstorage_strings']}")
    print(f"  SGA           : {info['sga_strings']}")
    print(f"  Meshlets      : {info['meshlet_strings']}")
    print(f"  Vis/VBuffer   : {info['visibility_vbuffer_strings']}")

    print("\nShader / Render Technique Families:")
    for pfx, items in info["shader_families"].items():
        print(f"  {pfx:16s} ({len(items):2d}): {', '.join(items[:8])}{' ...' if len(items) > 8 else ''}")

    print(f"\nVFS Mount Paths ({len(info['vfs_paths'])}):")
    for p in info["vfs_paths"]:
        print(f"  {p}")
    return 0


def cmd_harvest_strings(args: argparse.Namespace) -> int:
    tokens = harvest_exe_identifiers(args.exe)
    print(f"Harvested {len(tokens):,} unique .rdata identifier tokens from {args.exe}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            for tok in sorted(tokens):
                f.write(tok + "\n")
        print(f"Wrote token list to {args.out}")
    return 0


def resolve_paths(args: argparse.Namespace) -> None:
    """Fill path defaults after parsing: exe under --game-dir, bare harvest-strings --out, read-only guard."""
    args.exe = gta6_paths.resolve_archive(args.exe, args.game_dir, DEFAULT_EXE)
    out = getattr(args, "out", None)
    if out is None:
        return
    if out == "":  # bare --out
        stem = os.path.splitext(os.path.basename(args.exe))[0]
        args.out = os.path.join(gta6_paths.default_out_dir(TOOL), f"{stem}_tokens.txt")
    gta6_paths.ensure_parent_dir(args.out, args.game_dir)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect GTA VI (Scarlett) game_scarlett_master.exe PE metadata, imports, RTTI, and RAGE 9 subsystems."
    )
    gta6_paths.add_game_dir_arg(parser)
    sub = parser.add_subparsers(dest="cmd", required=True)
    exe_help = gta6_paths.archive_help(DEFAULT_EXE, "game_scarlett_master.exe")

    p_sum = sub.add_parser("summary", help="Show PE header, sections, PDB path, .xbld toolchain, and counts.")
    p_sum.add_argument("exe", nargs="?", help=exe_help)
    gta6_paths.add_game_dir_arg(p_sum, suppress=True)
    p_sum.set_defaults(func=cmd_summary)

    p_imp = sub.add_parser("imports", help="List imported DLLs and functions.")
    p_imp.add_argument("exe", nargs="?", help=exe_help)
    p_imp.add_argument("--dll", help="Substring filter for DLL name")
    p_imp.add_argument("--scarlett-only", action="store_true", help="Show only key Scarlett/GDK/middleware DLLs")
    gta6_paths.add_game_dir_arg(p_imp, suppress=True)
    p_imp.set_defaults(func=cmd_imports)

    p_rtti = sub.add_parser("rtti", help="Scan MSVC RTTI TypeDescriptors and namespace distribution.")
    p_rtti.add_argument("exe", nargs="?", help=exe_help)
    p_rtti.add_argument("--list", action="store_true", help="Print all TypeDescriptor symbols")
    gta6_paths.add_game_dir_arg(p_rtti, suppress=True)
    p_rtti.set_defaults(func=cmd_rtti)

    p_sub = sub.add_parser("subsystems", help="Survey RAGE 9 streaming stores, audio classes, VFS paths, and shader families.")
    p_sub.add_argument("exe", nargs="?", help=exe_help)
    p_sub.add_argument("--json", action="store_true", help="Output as JSON")
    gta6_paths.add_game_dir_arg(p_sub, suppress=True)
    p_sub.set_defaults(func=cmd_subsystems)

    p_harv = sub.add_parser("harvest-strings", help="Harvest unique .rdata identifier tokens for hash resolution.")
    p_harv.add_argument("exe", nargs="?", help=exe_help)
    p_harv.add_argument("--out", nargs="?", const="", default=None, metavar="PATH",
                        help="Also write the sorted token list to PATH (bare flag: "
                             + gta6_paths.default_out_dir(TOOL, "<exe>_tokens.txt") + ")")
    gta6_paths.add_game_dir_arg(p_harv, suppress=True)
    p_harv.set_defaults(func=cmd_harvest_strings)

    args = parser.parse_args(argv)
    resolve_paths(args)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
