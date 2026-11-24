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


# Game VFS mount names matched by analyze_subsystems(). A candidate is a VFS path only if the
# whole scheme token before ":/" is one of these (so "ms-windows-store://..." is not "store:/").
VFS_MOUNT_RE = re.compile(r"\b(common|platform|americas|commoncrc|s_common|s_platform|extra|scrc|store):/")
VFS_MOUNTS = frozenset(
    {"common", "platform", "americas", "commoncrc", "%s_common", "%s_platform", "extra", "scrc", "%scrc"}
)
_SCHEME_TOKEN_RE = re.compile(r"[A-Za-z0-9_%+.\-]+$")

# Streaming store names: same selection as exe_addrmap.cmd_stores (doc executable_scarlett.md §5).
STORE_NAME_RE = re.compile(r"[A-Za-z0-9_]+Store")
STORE_NAME_EXCLUDE = frozenset({"RemoveFromStore"})


def classify_vfs_candidate(s: str) -> Optional[str]:
    """'vfs' / 'uri' for a string matching VFS_MOUNT_RE, else None.

    'uri' means the mount word is only the tail of a longer scheme token (e.g. ms-windows-store://).
    """
    m = VFS_MOUNT_RE.search(s)
    if not m:
        return None
    tok = _SCHEME_TOKEN_RE.search(s[: m.end(1)])
    scheme = tok.group() if tok else m.group(1)
    return "vfs" if scheme in VFS_MOUNTS else "uri"


def store_name_rvas(img: object) -> Dict[int, Tuple[str, bool]]:
    """Streaming *Store name strings: {name_rva: (name, tail_merged)}.

    `img` is an `exe_addrmap.AddrImage` (duck-typed: strings(), riprel_index(), cstr_at()).
    Run starts are .rdata ASCII runs that fully match `[A-Za-z0-9_]+Store`; tail-merged names
    are RIP-referenced RVAs inside a longer run whose C string fully matches (e.g.
    DrawableStore = BvhDrawableStore+3). RemoveFromStore is excluded (not a store).
    This mirrors the name collection in `exe_addrmap.cmd_stores`.
    """
    out: Dict[int, Tuple[str, bool]] = {}
    for rva, enc, text in img.strings():  # type: ignore[attr-defined]
        if enc == "ascii" and STORE_NAME_RE.fullmatch(text) and text not in STORE_NAME_EXCLUDE:
            out[rva] = (text, False)
    _, rtargets = img.riprel_index()  # type: ignore[attr-defined]
    for x in set(rtargets):
        if x not in out:
            cs = img.cstr_at(x, 6)  # type: ignore[attr-defined]
            if cs and STORE_NAME_RE.fullmatch(cs) and cs not in STORE_NAME_EXCLUDE:
                out[x] = (cs, True)
    return out


# ---------------------------------------------------------------------------
# MSVC RTTI TypeDescriptor names: minimal parser for the outermost scope
# ---------------------------------------------------------------------------

class _MsvcNameError(ValueError):
    pass


class _MsvcName:
    """Recursive-descent reader for MSVC-mangled qualified names (names only, no demangled output).

    Only what is needed to find the top-level scope of a `.?AV/.?AU/.?AW4` type name: name
    fragments, back-references, templates (skipped argument by argument), anonymous
    namespaces and local scopes (`?1??func@...@@<signature>`).
    """

    PRIMITIVES = set("CDEFGHIJKMNOXZ")

    def __init__(self, s: str) -> None:
        self.s = s
        self.i = 0

    def _peek(self, n: int = 1) -> str:
        return self.s[self.i : self.i + n]

    def _take(self, n: int = 1) -> str:
        if self.i + n > len(self.s):
            raise _MsvcNameError("unexpected end")
        t = self.s[self.i : self.i + n]
        self.i += n
        return t

    def _ident(self) -> str:
        end = self.s.find("@", self.i)
        if end < 0:
            raise _MsvcNameError("unterminated identifier")
        t = self.s[self.i : end]
        self.i = end + 1
        return t

    def _number(self) -> None:
        if self._peek() == "?":
            self.i += 1
        if self._peek().isdigit():
            self.i += 1
        else:
            self._ident()

    def qualified(self) -> List[object]:
        """Fragments inner -> outer. A fragment is str, ('backref', str|None) or ('local', [fragments])."""
        frags: List[object] = []
        names: List[str] = []
        while True:
            c = self._peek()
            if not c:
                raise _MsvcNameError("unterminated qualified name")
            if c == "@":
                self.i += 1
                return frags
            if c.isdigit():
                self.i += 1
                k = int(c)
                frags.append(("backref", names[k] if k < len(names) else None))
            elif self._peek(2) == "?$":
                self.i += 2
                nm = self._ident()
                self._template_args()
                frags.append(nm + "<>")
                names.append(nm + "<>")
            elif c == "?" and self._peek(2)[1:].isdigit():
                self.i += 1
                self._number()
                if self._take() != "?":
                    raise _MsvcNameError("bad local scope")
                frags.append(("local", self._symbol()))
            elif self._peek(2) == "?A":
                frags.append(self._ident())  # anonymous namespace ?A0x...
            else:
                nm = self._ident()
                frags.append(nm)
                names.append(nm)

    def _template_args(self) -> None:
        while self._peek() != "@":
            if not self._peek():
                raise _MsvcNameError("unterminated template")
            self._type()
        self.i += 1

    def _type(self) -> None:
        c = self._peek()
        two, three = self._peek(2), self._peek(3)
        if c.isdigit() or c in self.PRIMITIVES:
            self.i += 1
        elif c == "_":
            self.i += 2
        elif c in "VUT":
            self.i += 1
            self.qualified()
        elif c == "W":
            self.i += 2
            self.qualified()
        elif c in "PQRSAB":
            self.i += 1
            self._pointee()
        elif three in ("$$Q", "$$R"):
            self.i += 3
            self._pointee()
        elif three in ("$$C", "$$B"):
            self.i += 3
            if three == "$$C":
                self.i += 1  # cv
            self._type()
        elif three in ("$$V", "$$Z") or two == "$S":
            self.i += 3 if three in ("$$V", "$$Z") else 2
        elif two == "$0":
            self.i += 2
            self._number()
        elif three == "$$A":
            self.i += 3
            if self._take() != "6":
                raise _MsvcNameError("unsupported $$A type")
            self._func_type(member=False)
        else:
            raise _MsvcNameError(f"unsupported type code {c!r} at {self.i}")

    def _pointee(self) -> None:
        while self._peek() in ("E", "I", "F"):
            self.i += 1
        if self._peek() == "6":
            self.i += 1
            self._func_type(member=False)
            return
        if self._peek() not in ("A", "B", "C", "D"):
            raise _MsvcNameError("bad cv qualifier")
        self.i += 1
        self._type()

    def _func_type(self, member: bool) -> None:
        if member:
            if self._peek() == "E":
                self.i += 1
            self.i += 1  # this cv
        self.i += 1  # calling convention
        if self._peek() == "@":  # ctor/dtor: no return type
            self.i += 1
        else:
            if self._peek(2) in ("?A", "?B"):
                self.i += 2
            self._type()
        if self._peek() == "X":
            self.i += 1
        else:
            while self._peek() not in ("@", "Z"):
                if not self._peek():
                    raise _MsvcNameError("unterminated parameter list")
                self._type()
            self.i += 1
        if self._take() != "Z":
            raise _MsvcNameError("unsupported throw spec")

    def _symbol(self) -> List[object]:
        if self._take() != "?":
            raise _MsvcNameError("bad symbol")
        frags = self.qualified()
        acc = self._take()
        if acc in "YZ":  # global function
            self._func_type(member=False)
        elif acc in "CDKLST":  # static member function
            self._func_type(member=False)
        elif acc in "ABEFIJMNQRUV":  # (virtual) member function
            self._func_type(member=True)
        else:
            raise _MsvcNameError(f"unsupported symbol kind {acc!r}")
        return frags


def _outer_scope(frags: List[object]) -> str:
    if len(frags) < 2:
        return "<global>"
    last = frags[-1]
    if isinstance(last, tuple):
        kind, val = last
        if kind == "local":
            return _outer_scope(val)  # type: ignore[arg-type]
        return val if val else "<backref>"  # type: ignore[return-value]
    return str(last)


def rtti_outer_namespace(name: str) -> str:
    """Outermost scope of an MSVC TypeDescriptor name (`.?AV...@@`), or '<global>'.

    A class local to a function counts in that function's outermost namespace. Raises
    ValueError if the name cannot be parsed.
    """
    if not name.startswith(".?A") or len(name) < 5:
        raise ValueError(f"not a TypeDescriptor name: {name!r}")
    p = _MsvcName(name)
    p.i = 5 if name[3] == "W" else 4
    frags = p.qualified()
    if p.i != len(name):
        raise _MsvcNameError(f"trailing characters at {p.i}")
    return _outer_scope(frags)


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

    def rtti_names(self) -> List[str]:
        """Unique MSVC TypeDescriptor names: regex hits extended to their NUL terminator.

        The regex `\\.\\?A[VUW][^\\x00]{2,200}@@` finds the names; a long name can run past
        the 200-char window, so each hit is read up to its terminating NUL.
        """
        rtti_re = re.compile(rb"\.\?A[VUW][^\x00]{2,200}@@")
        out: Set[str] = set()
        for m in rtti_re.finditer(self.data):
            end = self.data.find(b"\x00", m.start())
            raw = self.data[m.start() : end if end >= 0 else len(self.data)]
            out.add(raw.decode("ascii", "replace"))
        return sorted(out)

    def scan_rtti(self) -> Tuple[List[str], Counter]:
        """(unique TypeDescriptor names, Counter of outermost namespace).

        The namespace is the outermost scope from `rtti_outer_namespace` (template arguments
        and back-references parsed, local classes counted in their function's namespace).
        Names that do not parse fall back to the last `@`-component and are counted under
        '<unparsed:...>'.
        """
        unique = self.rtti_names()
        ns_counts: Counter = Counter()
        for sym in unique:
            try:
                ns = rtti_outer_namespace(sym)
            except ValueError:
                parts = [x for x in sym[4:].split("@") if x]
                ns = f"<unparsed:{parts[-1] if len(parts) >= 2 else 'global'}>"
            ns_counts[ns] += 1
        return unique, ns_counts

    def extract_rdata_strings(self, min_len: int = 4) -> List[str]:
        rdata = self.get_section_bytes(".rdata")
        pat = re.compile(rb"[\x20-\x7e]{" + str(min_len).encode() + rb",}")
        return sorted(set(m.decode("ascii") for m in pat.findall(rdata)))

    def streaming_store_names(self) -> List[Tuple[int, str, bool]]:
        """[(name_rva, name, tail_merged)] sorted by name: 36 run starts + 7 tail-merged = 43 here.

        Uses `exe_addrmap.AddrImage` (imported lazily: exe_addrmap imports this module) for its
        .rdata string runs and RIP-relative index; see `store_name_rvas`.
        """
        import exe_addrmap  # noqa: E402  (lazy: avoids a circular import at load time)

        img = exe_addrmap.AddrImage(self.path)
        names = store_name_rvas(img)
        return sorted(((rva, n, tm) for rva, (n, tm) in names.items()), key=lambda r: (r[1], r[0]))

    def analyze_subsystems(self) -> Dict[str, object]:
        strs = self.extract_rdata_strings(min_len=4)
        store_rows = self.streaming_store_names()
        stores = sorted({n for _, n, _ in store_rows})
        stores_tail = sorted({n for _, n, tm in store_rows if tm})
        aud_classes = [s for s in strs if re.match(r"^aud[A-Z][A-Za-z0-9_]+$", s)]
        vfs_paths: List[str] = []
        other_uris: List[str] = []
        for s in strs:
            kind = classify_vfs_candidate(s)
            if kind == "vfs":
                vfs_paths.append(s)
            elif kind == "uri":
                other_uris.append(s)
        prefix_re = re.compile(r"^[^:]*:/+")
        vfs_prefixes = Counter(m.group() for m in map(prefix_re.match, vfs_paths) if m)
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
            "streaming_stores_tail_merged": stores_tail,
            "audio_sound_classes": aud_classes,
            "vfs_paths": vfs_paths,
            "vfs_prefix_counts": dict(vfs_prefixes.most_common()),
            "non_vfs_uris": other_uris,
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
    print("Namespace distribution (outermost scope; local classes count in their function's namespace):")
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
    n_st, n_tail = len(info["streaming_stores"]), len(info["streaming_stores_tail_merged"])
    print(f"\nStreaming *Store names ({n_st}: {n_st - n_tail} run starts + {n_tail} tail-merged):")
    print("  " + ", ".join(info["streaming_stores"]))
    print(f"  tail-merged: {', '.join(info['streaming_stores_tail_merged'])}")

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
    print("  by prefix: " + ", ".join(f"{k} {v}" for k, v in info["vfs_prefix_counts"].items()))
    for p in info["vfs_paths"]:
        print(f"  {p}")
    print(f"\nNon-VFS URIs matched by the mount pattern ({len(info['non_vfs_uris'])}):")
    for p in info["non_vfs_uris"]:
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
