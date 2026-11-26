#!/usr/bin/env python3
"""Vehicle handling at runtime: static evidence in the exe + offline snapshot/dump search.

Subcommands:
    static   Handling struct descriptors in game_scarlett_master.exe (the PSO struct
             hashes of the handling record and its components), their accessor leaves,
             the 4-slot vtables those leaves sit in, the Clone slot's allocation size,
             the two handling lookup leaves (by entity id / by archetype index) with a
             histogram of where their argument is loaded from, and which functions that
             touch a handling component use which lookup. Addresses, offsets and counts
             only - no instruction text.
    ids      Offline, on Fireball-Core `state_scan` snapshots (fb_state_scan/1, see
             tools/state_scan_diff.py): u32 slots that hold a typed entity id (id type in
             bits 17..21, default type 2 = the vehicle id type used by the handling
             lookup) and follow the labelled player state - absent on foot, the same
             while in the same vehicle, different for another vehicle. --ptr does the
             same for 8-aligned qword pointers.
    find     Offline, on any raw memory dump (.bin plus the VA of its first byte): every
             f32 / u32 / u64 / byte-pattern / vtable-pointer hit, and (--refs) every
             qword in the dump that points at or just before a hit (struct bases).

All addresses are RVAs (exe) or VAs (dumps). Everything this tool reports about game
structures is a hypothesis until a live session confirms it; see
docs/vehicle_runtime_handling.md. Stdlib only. `static` reuses exe_addrmap.AddrImage;
`ids` reuses state_scan_diff's snapshot reader.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import math
import os
import random
import struct
import sys
from collections import Counter
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gta6_paths  # noqa: E402

TOOL = "vehicle_runtime_scan"
EXE_NAME = "game_scarlett_master.exe"

# Handling PSO struct name hashes (data.rpf handling PSO, docs/vehicle_shatter_and_tuning.md §4)
# with the struct size the PSO schema gives, where a doc states it.
HANDLING_STRUCTS: List[Tuple[str, int, Optional[int]]] = [
    ("HandlingRecord", 0x90779A14, 72),
    ("BasePhysics", 0xB4E0F8B0, 208),
    ("DrivetrainTraction", 0xEDF48412, 528),
    ("EngineFluids", 0x88D3A1A3, 352),
    ("TopSpeed", 0x0DA11ED9, 40),
    ("Suspension", 0xBDAF2DC0, None),
    ("Damage", 0x7475B8EA, None),
    ("FlyingHandling", 0x6D59C63D, None),
    ("BikeHandling", 0x53C1E998, None),
]

# Lookup leaves found by T057 (Hypothesis names): typed entity id -> per-id handling set,
# archetype s16 handling index -> global handling record array.
DEFAULT_ID_LOOKUP = 0x04FE37F0
DEFAULT_INDEX_LOOKUP = 0x05289D30

ID_TYPE_SHIFT = 17
ID_TYPE_MASK = 0x1F << ID_TYPE_SHIFT  # 0x003E0000
ID_INDEX_MASK = (1 << ID_TYPE_SHIFT) - 1  # 0x0001FFFF


# ---------------------------------------------------------------------------
# Byte-level helpers (pure; unit-tested)
# ---------------------------------------------------------------------------


def is_rip_qword_return(code: bytes, pos: int) -> bool:
    """True if `code[pos:pos+8]` is the 8-byte accessor shape: REX.W 8B /r rax,[rip+disp32] ; ret."""
    return len(code) >= pos + 8 and code[pos : pos + 3] == b"\x48\x8b\x05" and code[pos + 7] == 0xC3


def alloc_size_before_call(code: bytes, code_rva: int, max_scan: int = 0x40) -> Optional[Tuple[int, int]]:
    """First `mov ecx, imm32 ; call rel32` (B9 imm32 E8 rel32) in the first `max_scan` bytes.

    Returns (imm32, call_target_rva) or None. This is the shape of `operator new(size)`
    at the start of a Clone/factory method.
    """
    end = min(len(code) - 10, max_scan)
    for p in range(0, max(end, 0) + 1):
        if code[p] == 0xB9 and code[p + 5] == 0xE8:
            imm = struct.unpack_from("<I", code, p + 1)[0]
            rel = struct.unpack_from("<i", code, p + 6)[0]
            return imm, code_rva + p + 10 + rel
    return None


def ecx_load_before(code: bytes, site: int) -> Optional[Tuple[str, int]]:
    """Memory load into ecx/rcx that ends exactly at `site` (the call's E8 byte).

    Recognised shapes (optional REX 0x40-0x4F with REX.R = 0; ModRM reg = 1, mod = 01/10):
      8B /r            mov ecx|rcx, [base+disp]       -> kind "mov32" / "mov64"
      0F BF / 0F B7 /r movsx / movzx ecx, word [...]  -> kind "movsx16" / "movzx16"
      0F BE / 0F B6 /r movsx / movzx ecx, byte [...]  -> kind "movsx8" / "movzx8"
    Returns (kind, signed displacement) or None. Heuristic: byte shapes only.
    """
    best = None
    for disp_len in (1, 4):
        for sib in (0, 1):
            for opc in (b"\x8b", b"\x0f\xbf", b"\x0f\xb7", b"\x0f\xbe", b"\x0f\xb6"):
                n_modrm = site - disp_len - sib - 1
                start = n_modrm - len(opc)
                if start < 0:
                    continue
                if code[start:n_modrm] != opc:
                    continue
                modrm = code[n_modrm]
                mod, reg, rm = modrm >> 6, (modrm >> 3) & 7, modrm & 7
                if reg != 1 or mod != (1 if disp_len == 1 else 2):
                    continue
                if (rm == 4) != bool(sib):
                    continue
                rex = code[start - 1] if start >= 1 and 0x40 <= code[start - 1] <= 0x4F else None
                if rex is not None and rex & 0x4:
                    continue  # REX.R: reg would be r9, not rcx
                dpos = site - disp_len
                disp = code[dpos] - 256 * (code[dpos] >> 7) if disp_len == 1 else struct.unpack_from("<i", code, dpos)[0]
                if opc == b"\x8b":
                    kind = "mov64" if rex is not None and rex & 0x8 else "mov32"
                else:
                    kind = {b"\x0f\xbf": "movsx16", b"\x0f\xb7": "movzx16", b"\x0f\xbe": "movsx8", b"\x0f\xb6": "movzx8"}[opc]
                cand = (kind, disp)
                if best is None:
                    best = cand
    return best


def lookup_constants(code: bytes) -> Dict[str, List[int]]:
    """Immediates/displacements of the shapes the typed-id lookup leaf is built from.

      25 imm32            and eax, imm32        -> "and_eax"   (id type mask)
      3D imm32            cmp eax, imm32        -> "cmp_eax"   (expected type << 17)
      81 E1 imm32         and ecx, imm32        -> "and_ecx"   (id index mask)
      83 C1 imm8          add ecx, imm8         -> "add_ecx"   (component column)
      48 0F AF /r mod=10  imul r64, [r+disp32]  -> "imul_disp" (pool stride field)
      48 03 /r mod=10     add r64, [r+disp32]   -> "add_disp"  (pool base field)
    Byte shapes only; every match is listed in code order.
    """
    out: Dict[str, List[int]] = {k: [] for k in ("and_eax", "cmp_eax", "and_ecx", "add_ecx", "imul_disp", "add_disp")}
    n = len(code)
    for p in range(n):
        b = code[p]
        if b == 0x25 and p + 5 <= n:
            out["and_eax"].append(struct.unpack_from("<I", code, p + 1)[0])
        elif b == 0x3D and p + 5 <= n:
            out["cmp_eax"].append(struct.unpack_from("<I", code, p + 1)[0])
        elif b == 0x81 and p + 6 <= n and code[p + 1] == 0xE1:
            out["and_ecx"].append(struct.unpack_from("<I", code, p + 2)[0])
        elif b == 0x83 and p + 3 <= n and code[p + 1] == 0xC1:
            out["add_ecx"].append(code[p + 2])
        elif b == 0x48 and p + 8 <= n and code[p + 1 : p + 3] == b"\x0f\xaf" and code[p + 3] >> 6 == 2 and code[p + 3] & 7 != 4:
            out["imul_disp"].append(struct.unpack_from("<i", code, p + 4)[0])
        elif b == 0x48 and p + 7 <= n and code[p + 1] == 0x03 and code[p + 2] >> 6 == 2 and code[p + 2] & 7 != 4:
            out["add_disp"].append(struct.unpack_from("<i", code, p + 3)[0])
    return out


def is_typed_id(v: int, id_type: int) -> bool:
    return v != 0 and v != 0xFFFFFFFF and (v & ID_TYPE_MASK) == (id_type << ID_TYPE_SHIFT) and (v >> 22) == 0


# ---------------------------------------------------------------------------
# static
# ---------------------------------------------------------------------------


def _load_image(args):
    import exe_addrmap  # noqa: WPS433 (lazy: --help must not need the exe)

    path = args.exe or os.path.join(args.game_dir, EXE_NAME)
    if not os.path.isfile(path):
        raise SystemExit(f"error: executable not found: {path} (use --game-dir or --exe)")
    return exe_addrmap, exe_addrmap.AddrImage(path)


def _raw_hits(img, needle: bytes) -> List[Tuple[str, int]]:
    out = []
    for sec in img.pe.sections:
        raw = img.data[sec.raw_ptr : sec.raw_ptr + sec.raw_size]
        p = raw.find(needle)
        while p >= 0:
            out.append((sec.name, sec.vaddr + p))
            p = raw.find(needle, p + 1)
    return out


def _bytes_at(img, rva: int, n: int) -> bytes:
    off = img.pe.rva_to_off(rva)
    return b"" if off is None else img.data[off : off + n]


def _u32(img, rva: int) -> Optional[int]:
    b = _bytes_at(img, rva, 4)
    return struct.unpack("<I", b)[0] if len(b) == 4 else None


class _RipIndex:
    """target -> [(hit_rva)] over exe_addrmap's RIP-relative operand index."""

    def __init__(self, img) -> None:
        hits, targets = img.riprel_index()
        order = sorted(range(len(targets)), key=targets.__getitem__)
        self.t = [targets[i] for i in order]
        self.h = [hits[i] for i in order]

    def to(self, lo: int, hi: Optional[int] = None) -> List[Tuple[int, int]]:
        hi = lo + 1 if hi is None else hi
        a, b = bisect.bisect_left(self.t, lo), bisect.bisect_left(self.t, hi)
        return [(self.t[k], self.h[k]) for k in range(a, b)]


def _owner(img, rva: int) -> Optional[Tuple[int, int]]:
    return img.owner(rva, with_leaves=True)


def _calls_to(img, target: int) -> List[int]:
    sites, callees = img.call_index(True)
    return [s for s, c in zip(sites, callees) if c == target]


def cmd_static(args) -> int:
    xam, img = _load_image(args)
    hx = xam.hx
    rip = _RipIndex(img)
    slots, slot_targets = img.reloc_index()
    dir64 = dict(zip(slots, slot_targets))
    by_target: Dict[int, List[int]] = {}
    for s, t in zip(slots, slot_targets):
        by_target.setdefault(t, []).append(s)
    text = img.section(".text")
    rows_out = []

    print("== 1. Handling struct descriptors (PSO struct hash as a u32 in the image)")
    print(f"{'struct':20s} {'hash':>10s} {'hits':>4s} {'hash_rva':>10s} {'section':8s} {'head':>10s} {'size':>5s} {'pso':>5s} {'members->':>10s} {'head_refs':>9s} {'fns':>4s}")
    heads: Dict[str, int] = {}
    for name, h, pso_size in HANDLING_STRUCTS:
        hits = _raw_hits(img, struct.pack("<I", h))
        if len(hits) != 1:
            print(f"{name:20s} {hx(h)} {len(hits):4d}  (expected exactly 1 hit; skipped)")
            continue
        sec, rva = hits[0]
        head = rva - 0x10
        size = _u32(img, rva + 4)
        mem = dir64.get(rva - 8)
        refs = rip.to(head)
        fns = {(_owner(img, hr) or (hr, hr))[0] for _, hr in refs}
        heads[name] = head
        print(f"{name:20s} {hx(h)} {len(hits):4d} {hx(rva)} {sec:8s} {hx(head)} {size:5d} {pso_size if pso_size else '-':>5} "
              f"{hx(mem) if mem is not None else '-':>10s} {len(refs):9d} {len(fns):4d}")
        rows_out.append(("descriptor", name, hx(h), hx(rva), hx(head), size, len(refs), len(fns)))

    print("\n== 2. Accessor leaves (8-byte `return [head]`), the vtable slot holding them, Clone allocation")
    print(f"{'struct':20s} {'accessor':>10s} {'slots':>5s} {'vtable':>10s} {'vt_refs':>7s} {'slot3':>10s} {'alloc':>6s} {'alloc_fn':>10s} {'=size':>5s}")
    vtables: Dict[str, int] = {}
    alloc_fns: Counter = Counter()
    for name, h, _ in HANDLING_STRUCTS:
        head = heads.get(name)
        if head is None:
            continue
        acc = None
        for _, hr in rip.to(head):
            if is_rip_qword_return(_bytes_at(img, hr - 3, 8), 0):
                acc = hr - 3
                break
        if acc is None:
            print(f"{name:20s} {'-':>10s}")
            continue
        holders = by_target.get(acc, [])
        vt = holders[0] - 8 if len(holders) == 1 and (holders[0] - 8) in dir64 else None
        vt_refs = len(rip.to(vt)) if vt is not None else 0
        slot3 = dir64.get(vt + 0x18) if vt is not None else None
        alloc = None
        if slot3 is not None and img.section_of(slot3) == ".text":
            alloc = alloc_size_before_call(_bytes_at(img, slot3, 0x50), slot3)
        size = _u32(img, head + 0x14)
        if alloc:
            alloc_fns[alloc[1]] += 1
        if vt is not None:
            vtables[name] = vt
        print(f"{name:20s} {hx(acc)} {len(holders):5d} {hx(vt) if vt is not None else '-':>10s} {vt_refs:7d} "
              f"{hx(slot3) if slot3 is not None else '-':>10s} {hex(alloc[0]) if alloc else '-':>6s} "
              f"{hx(alloc[1]) if alloc else '-':>10s} {('yes' if alloc and alloc[0] == size else 'no') if alloc else '-':>5s}")
        rows_out.append(("accessor", name, hx(acc), len(holders), hx(vt) if vt is not None else "", vt_refs,
                         hx(slot3) if slot3 is not None else "", hex(alloc[0]) if alloc else "", hx(alloc[1]) if alloc else ""))
    if alloc_fns:
        print("alloc call targets: " + ", ".join(f"{hx(a)} x{c}" for a, c in alloc_fns.most_common()))

    rec_vt = vtables.get("HandlingRecord")
    if rec_vt is not None:
        print(f"\nHandlingRecord vtable {hx(rec_vt)} is RIP-referenced by:")
        for _, hr in rip.to(rec_vt):
            fn = _owner(img, hr)
            ncall = len(_calls_to(img, fn[0])) if fn else 0
            ptrs = len(by_target.get(fn[0], [])) if fn else 0
            print(f"  {hx(hr)}  fn {hx(fn[0]) + '-' + hx(fn[1]) if fn else '(no .pdata/leaf)'}  E8 callers {ncall}  DIR64 slots {ptrs}")

    print("\n== 3. Lookup leaves: globals read, E8 call sites, where the ecx argument is loaded from")
    lookups = [("id-lookup", args.id_lookup), ("index-lookup", args.index_lookup)]
    tcode = img.data[text.raw_ptr : text.raw_ptr + min(text.raw_size, text.vsize)]
    sites_all, callees_all = img.call_index(True)
    rnd = random.Random(args.seed)
    lookup_callers: Dict[str, set] = {}
    for label, fn_rva in lookups:
        fn = _owner(img, fn_rva)
        if fn is None:
            print(f"{label}: {hx(fn_rva)} is not a .pdata function or E8 leaf")
            continue
        hits, targets = img.riprel_index()
        lo, hi = bisect.bisect_left(hits, fn[0]), bisect.bisect_left(hits, fn[1])
        globs = sorted({targets[i] for i in range(lo, hi)})
        sites = _calls_to(img, fn[0])
        lookup_callers[label] = {(_owner(img, s) or (s, s))[0] for s in sites}
        hist: Counter = Counter()
        for s in sites:
            hist[ecx_load_before(tcode, s - text.vaddr)] += 1
        print(f"{label} {hx(fn[0])}-{hx(fn[1])}: globals {', '.join(hx(g) + ' ' + img.section_of(g) for g in globs)}")
        consts = {k: v for k, v in lookup_constants(_bytes_at(img, fn[0], fn[1] - fn[0])).items() if v}
        if consts:
            print("  constants: " + "; ".join(f"{k} " + ",".join(hex(x) for x in v) for k, v in consts.items()))
        print(f"  E8 call sites {len(sites)} from {len(lookup_callers[label])} functions; argument load right before the call:")
        for key, c in hist.most_common(args.limit):
            print(f"    {c:5d}  {'(no recognised load)' if key is None else f'{key[0]:8s} [reg{key[1]:+#x}]'}")
        top = next((k for k, _ in hist.most_common() if k is not None), None)
        if top is not None:
            ctrl_n = min(args.control, len(sites_all))
            pick = rnd.sample(range(len(sites_all)), ctrl_n)
            ctrl = sum(1 for i in pick if callees_all[i] != fn[0] and ecx_load_before(tcode, sites_all[i] - text.vaddr) == top)
            share = 100.0 * hist[top] / max(len(sites), 1)
            print(f"  {top[0]} [reg{top[1]:+#x}] before {hist[top]} of {len(sites)} sites ({share:.1f}%); "
                  f"control: {ctrl} of {ctrl_n} random E8 sites to other callees ({100.0 * ctrl / max(ctrl_n, 1):.1f}%, seed {args.seed})")
        rows_out.append(("lookup", label, hx(fn[0]), len(sites), len(lookup_callers[label]),
                         " ".join(hx(g) for g in globs), ";".join(f"{k}:{c}" for k, c in hist.most_common())))

    print("\n== 4. Functions that RIP-reference a handling descriptor head, by lookup used")
    cons = set()
    for name, head in heads.items():
        for _, hr in rip.to(head):
            fn = _owner(img, hr)
            if fn is not None:
                cons.add(fn[0])
    idc = lookup_callers.get("id-lookup", set())
    ixc = lookup_callers.get("index-lookup", set())
    print(f"  functions {len(cons)}; call id-lookup {len(cons & idc)}; call index-lookup {len(cons & ixc)}; "
          f"both {len(cons & idc & ixc)}; neither {len(cons - idc - ixc)}")
    for f in sorted(cons & idc & ixc):
        print(f"  both: {hx(f)}; DIR64 slots holding it: " + (", ".join(hx(s) for s in by_target.get(f, [])) or "-"))
    print(f"  any function calling both lookups: {len(idc & ixc)} -> " + ", ".join(hx(f) for f in sorted(idc & ixc)))
    rows_out.append(("consumers", len(cons), len(cons & idc), len(cons & ixc), len(cons & idc & ixc), len(cons - idc - ixc)))

    print("\n== 5. Non-zero imm32 stores (C7 05) into the index-lookup globals' neighbourhood (+-0x200)")
    fn = _owner(img, args.index_lookup)
    if fn is not None:
        hits, targets = img.riprel_index()
        lo, hi = bisect.bisect_left(hits, fn[0]), bisect.bisect_left(hits, fn[1])
        for g in sorted({targets[i] for i in range(lo, hi)}):
            for t, hr in rip.to(g - 0x200, g + 0x200):
                b = _bytes_at(img, hr - 2, 10)
                if b[:2] == b"\xc7\x05":
                    imm = struct.unpack_from("<I", b, 6)[0]
                    if imm == 0:
                        continue
                    owner = _owner(img, hr)
                    print(f"  [{hx(t)}] (= {hx(g)}{t - g:+#x}) := {imm:#010x}  in {hx(owner[0]) if owner else '-'}")
            break  # the neighbourhood is shared; one pass is enough

    if args.out:
        out = gta6_paths.ensure_out_dir(args.out, args.game_dir)
        path = os.path.join(out, "vehicle_runtime_static.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for r in rows_out:
                w.writerow(r)
        print(f"\nWrote {path}")
    return 0


# ---------------------------------------------------------------------------
# ids
# ---------------------------------------------------------------------------


def parse_states(items: Sequence[str]) -> Dict[int, str]:
    out: Dict[int, str] = {}
    for it in items or ():
        idx, _, st = it.partition("=")
        if not st:
            raise SystemExit(f"--state {it!r}: expected IDX=foot or IDX=car:<name>")
        st = st.strip()
        if st != "foot" and not st.startswith("car:"):
            raise SystemExit(f"--state {it!r}: state must be 'foot' or 'car:<name>'")
        out[int(idx, 0)] = st
    return out


def scan_ids(
    snaps, states: Dict[int, str], *, id_type: int = 2, ptr: bool = False, ptr_min: int = 0x10000, ptr_max: int = 1 << 47
) -> List[Tuple[int, Dict[str, int], Dict[str, int]]]:
    """Slots whose value follows the player state.

    Rules: every snapshot labelled car:<X> holds a valid value (typed id, or a 16-aligned
    pointer with --ptr) that is the same for every snapshot of X and differs between
    different X; no `foot` snapshot holds any of the car values. Needs >= 1 car label.
    Returns [(rva, {car: value}, {foot_index: value})].
    """
    import state_scan_diff as ssd  # noqa: WPS433

    labelled = [s for s in snaps if s.index in states]
    if not any(states[s.index].startswith("car:") for s in labelled):
        raise SystemExit("ids: label at least one snapshot as car:<name> (see --state)")
    step = 8 if ptr else 4
    fmt = "<Q" if ptr else "<I"
    out = []
    for pos, blocks in ssd.iter_blocks(labelled):
        n = len(blocks[0])
        for off in range(0, n - step + 1, step):
            cars: Dict[str, int] = {}
            ok = True
            for s, b in zip(labelled, blocks):
                st = states[s.index]
                if not st.startswith("car:"):
                    continue
                v = struct.unpack_from(fmt, b, off)[0]
                valid = (ptr_min <= v < ptr_max and v % 16 == 0) if ptr else is_typed_id(v, id_type)
                if not valid or cars.setdefault(st, v) != v:
                    ok = False
                    break
            if not ok or len(set(cars.values())) != len(cars):
                continue
            foot: Dict[str, int] = {}
            for s, b in zip(labelled, blocks):
                if states[s.index] == "foot":
                    v = struct.unpack_from(fmt, b, off)[0]
                    if v in cars.values():
                        ok = False
                        break
                    foot[str(s.index)] = v
            if ok:
                out.append((labelled[0].pos_to_rva(pos + off), cars, foot))
    return out


def cmd_ids(args) -> int:
    import state_scan_diff as ssd  # noqa: WPS433

    snaps = ssd.load_snapshots(args.snapshots)
    err = ssd.check_same_layout(snaps)
    if err:
        raise SystemExit(f"ERROR: {err}")
    states = parse_states(args.state)
    for s in snaps:
        if s.index not in states and (s.label == "foot" or s.label.startswith("car:")):
            states[s.index] = s.label
    rows = scan_ids(snaps, states, id_type=args.id_type, ptr=args.ptr)
    cars = sorted({v for v in states.values() if v.startswith("car:")})
    kind = "qword pointer" if args.ptr else f"typed id (type {args.id_type})"
    print(f"{len(snaps)} snapshots, {len(states)} labelled ({', '.join(f'{k}={v}' for k, v in sorted(states.items()))})")
    print(f"{len(rows)} slots hold a {kind} that follows the player state")
    for rva, cv, fv in rows[: args.limit]:
        cells = "  ".join(f"{c}={cv[c]:#x}" + (f" (idx {cv[c] & ID_INDEX_MASK})" if not args.ptr else "") for c in cars if c in cv)
        foot = "  foot " + ",".join(f"{v:#x}" for v in fv.values()) if fv else ""
        print(f"  {rva:#010x}  {cells}{foot}")
    if len(rows) > args.limit:
        print(f"  ... {len(rows) - args.limit} more (raise --limit)")
    return 0


# ---------------------------------------------------------------------------
# find
# ---------------------------------------------------------------------------


def find_values(
    data_iter: Iterable[Tuple[int, bytes]],
    *,
    f32: Sequence[float] = (),
    eps: float = 0.0,
    u32: Sequence[int] = (),
    u64: Sequence[int] = (),
    patterns: Sequence[bytes] = (),
    align: int = 4,
) -> List[Tuple[int, str]]:
    """Hits as (file_offset, label). data_iter yields (file_offset, chunk) with chunks
    overlapping by at least max(pattern length, 8) - 1 bytes; duplicates are removed."""
    seen = set()
    out = []
    pats = list(patterns) + [struct.pack("<I", v) for v in u32] + [struct.pack("<Q", v) for v in u64]
    labels = [f"bytes:{p.hex()}" for p in patterns] + [f"u32:{v:#x}" for v in u32] + [f"u64:{v:#x}" for v in u64]
    for base, chunk in data_iter:
        for p, lab in zip(pats, labels):
            k = chunk.find(p)
            while k >= 0:
                pos = base + k
                if (pos % align == 0 or lab.startswith("bytes:")) and (pos, lab) not in seen:
                    seen.add((pos, lab))
                    out.append((pos, lab))
                k = chunk.find(p, k + 1)
        if f32:
            start = (-base) % 4
            for k in range(start, len(chunk) - 3, 4):
                v = struct.unpack_from("<f", chunk, k)[0]
                if math.isnan(v):
                    continue
                for want in f32:
                    if abs(v - want) <= eps * max(1.0, abs(want)) and (base + k, f"f32:{want:g}") not in seen:
                        seen.add((base + k, f"f32:{want:g}"))
                        out.append((base + k, f"f32:{want:g}"))
    out.sort()
    return out


def find_refs(data_iter: Iterable[Tuple[int, bytes]], base_va: int, hit_vas: Sequence[int], back: int) -> List[Tuple[int, int, int]]:
    """Qwords (8-aligned file offsets) whose value is in [hit - back, hit] for some hit VA.
    Returns (file_offset, value, hit_va)."""
    hv = sorted(set(hit_vas))
    seen = set()
    out = []
    for base, chunk in data_iter:
        start = (-base) % 8
        for k in range(start, len(chunk) - 7, 8):
            v = struct.unpack_from("<Q", chunk, k)[0]
            i = bisect.bisect_left(hv, v)
            if i < len(hv) and hv[i] - v <= back and (base + k) not in seen:
                seen.add(base + k)
                out.append((base + k, v, hv[i]))
    out.sort()
    return out


def iter_file(path: str, chunk: int = 1 << 20, overlap: int = 64) -> Iterable[Tuple[int, bytes]]:
    with open(path, "rb") as f:
        pos = 0
        prev = b""
        while True:
            b = f.read(chunk)
            if not b:
                break
            yield pos - len(prev), prev + b
            prev = b[-overlap:] if len(b) >= overlap else b
            pos += len(b)


def _int(s: str) -> int:
    return int(s, 0)


def cmd_find(args) -> int:
    base = args.base
    u64 = list(args.u64 or [])
    for rva in args.vtable or []:
        if args.image_base is None:
            raise SystemExit("--vtable needs --image-base (the title image base VA of the run that made the dump)")
        u64.append(args.image_base + rva)
    pats = [bytes.fromhex(h) for h in args.hex or []]
    hits = find_values(iter_file(args.dump), f32=args.f32 or [], eps=args.eps, u32=args.u32 or [], u64=u64, patterns=pats)
    print(f"{len(hits)} hits in {args.dump} (base VA {base:#x})")
    for off, lab in hits[: args.limit]:
        print(f"  {base + off:#018x}  (+{off:#x})  {lab}")
    if len(hits) > args.limit:
        print(f"  ... {len(hits) - args.limit} more (raise --limit)")
    if args.refs and hits:
        refs = find_refs(iter_file(args.dump), base, [base + o for o, _ in hits], args.back)
        print(f"{len(refs)} qwords point at a hit or up to {args.back:#x} bytes before one")
        for off, v, h in refs[: args.limit]:
            print(f"  {base + off:#018x} -> {v:#018x} (hit {h:#x} {v - h:+#x})")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("static", help="Handling descriptors, accessors, vtables and lookups in the exe")
    gta6_paths.add_game_dir_arg(p)
    gta6_paths.add_out_arg(p, TOOL, default=None, optional_value=True, help_text="Also write vehicle_runtime_static.csv here")
    p.add_argument("--exe", help=f"Explicit exe path (default: <game-dir>\\{EXE_NAME})")
    p.add_argument("--id-lookup", type=_int, default=DEFAULT_ID_LOOKUP, help="Entity-id lookup leaf RVA (default: %(default)#x)")
    p.add_argument("--index-lookup", type=_int, default=DEFAULT_INDEX_LOOKUP, help="Handling-index lookup leaf RVA (default: %(default)#x)")
    p.add_argument("--control", type=int, default=5000, help="Random E8 sites in the argument-load control (default: %(default)s)")
    p.add_argument("--seed", type=int, default=17, help="Control RNG seed (default: %(default)s)")
    p.add_argument("--limit", type=int, default=6, help="Histogram rows per lookup (default: %(default)s)")
    p.set_defaults(func=cmd_static)

    p = sub.add_parser("ids", help="Snapshot slots holding the player's vehicle id / pointer (offline)")
    p.add_argument("snapshots", help="Folder with snap_<n>.bin/.json from Fireball-Core state_scan")
    p.add_argument("--state", action="append", metavar="IDX=STATE",
                   help="Player state at snapshot IDX: foot | car:<name> (repeatable; same name = same vehicle). "
                        "A sidecar label 'foot' or 'car:<name>' counts too")
    p.add_argument("--id-type", type=int, default=2, help="Id type in bits 17..21 (default: %(default)s)")
    p.add_argument("--ptr", action="store_true", help="Look for 16-aligned qword pointers instead of typed ids")
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_ids)

    p = sub.add_parser("find", help="Values / patterns / vtable pointers in a raw memory dump (offline)")
    p.add_argument("dump", help="Raw dump file (.bin)")
    p.add_argument("--base", type=_int, default=0, help="VA of the dump's first byte (default: 0)")
    p.add_argument("--f32", type=float, action="append", help="Float value, e.g. a model's fMass (repeatable)")
    p.add_argument("--eps", type=float, default=1e-6, help="Relative float tolerance (default: %(default)s)")
    p.add_argument("--u32", type=_int, action="append", help="u32 value, e.g. joaat(model) (repeatable)")
    p.add_argument("--u64", type=_int, action="append", help="u64 value (repeatable)")
    p.add_argument("--hex", action="append", help="Byte pattern in hex, e.g. a component's first 16 PSO bytes (repeatable)")
    p.add_argument("--vtable", type=_int, action="append", help="Vtable RVA; searched as image_base + RVA (repeatable)")
    p.add_argument("--image-base", type=_int, help="Title image base VA for --vtable")
    p.add_argument("--refs", action="store_true", help="Also list qwords pointing at (or <= --back bytes before) a hit")
    p.add_argument("--back", type=_int, default=0x10, help="Struct-base window for --refs (default: 0x10)")
    p.add_argument("--limit", type=int, default=60)
    p.set_defaults(func=cmd_find)
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
