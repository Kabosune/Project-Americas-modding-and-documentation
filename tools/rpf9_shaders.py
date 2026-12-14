import argparse
import os
import struct
import zlib
from collections import Counter

import gta6_paths
import stream_scan

TOOL = "rpf9_shaders"
DEFAULT_REL = "shaders.rpf"
SHADER_MARKER = b"\xe7\xdc\x0d\x00"


def iter_shaders(data):
    """Yield (offset, flag, name, comp_size, uncomp_size, comp_offset) for all intact SGD5 shaders.

    `data` is `bytes` or a `stream_scan.FileView` (bounded memory, same results).
    """
    pos = 0
    n = len(data)
    while True:
        idx = data.find(SHADER_MARKER, pos)
        if idx == -1:
            break
        pos = idx + 4
        if idx < 8 or idx + 12 > n:
            continue
        comp_sz1 = struct.unpack("<I", data[idx - 4 : idx])[0]
        comp_sz2, uncomp_sz = struct.unpack("<II", data[idx + 4 : idx + 12])
        if comp_sz1 != comp_sz2 or not (16 <= comp_sz1 <= 16 * 1024 * 1024) or uncomp_sz < comp_sz1:
            continue
        comp_off = idx + 12
        if comp_off + comp_sz1 > n:
            continue

        flag = data[idx - 5]
        name_end = idx - 6
        if data[name_end] != 0:
            continue

        name = None
        for back in range(1, 255):
            len_pos = name_end - back - 1
            if len_pos >= 0 and data[len_pos] == back + 1:
                cand = data[name_end - back : name_end]
                if all(32 <= b < 127 for b in cand):
                    name = cand.decode("ascii")
                    break
        if name is None:
            continue

        yield (idx, flag, name, comp_sz1, uncomp_sz, comp_off)


def count_zero_blocks(f, size: int, blk: int = 65536) -> int:
    """Bytes in all-zero `blk`-sized blocks of f[0:size] (stream read, one block at a time)."""
    zero_bytes = 0
    f.seek(0)
    for off in range(0, size, blk):
        b = f.read(min(blk, size - off))
        if b.count(0) == len(b):
            zero_bytes += len(b)  # count the real length (the last block may be short)
    return zero_bytes


def cmd_summary(rpf_path: str):
    with stream_scan.FileView.open_path(rpf_path) as data:
        _summary(rpf_path, data)


def _summary(rpf_path: str, data):
    magic = data[:4]
    hdr_end, toc_end, hdr_meta = struct.unpack("<III", data[4:16])
    print(f"File: {rpf_path} ({len(data):,} bytes / {len(data)/1024/1024:.2f} MB)")
    print(f"Header: magic={magic!r} (RPF9), toc_end=0x{toc_end:X}, hdr_block_end=0x{hdr_end:X}, meta=0x{hdr_meta:X}")

    # Count zeroed vs intact data
    with open(rpf_path, "rb") as zf:
        zero_bytes = count_zero_blocks(zf, len(data))
    print(f"Data integrity: {(len(data)-zero_bytes)/1024/1024:.2f} MB intact, {zero_bytes/1024/1024:.2f} MB zero-filled")

    # Shaders
    shaders = list(iter_shaders(data))
    ok = 0
    bad = 0
    flags = Counter()
    prefixes = Counter()
    for idx, flag, name, csz, usz, coff in shaders:
        flags[flag] += 1
        pref = name.split("_")[0] if "_" in name else name
        prefixes[pref] += 1
        try:
            out = zlib.decompress(data[coff : coff + csz], -15)
            if len(out) == usz and out[:4] == b"DXBC":
                ok += 1
            else:
                bad += 1
        except Exception:
            bad += 1

    print(f"Intact SGD5 shaders found: {len(shaders):,} (verified DXBC: {ok:,}, failed/truncated: {bad:,})")
    print("Flags:", {hex(k): v for k, v in flags.most_common()})
    print("Top shader groups/prefixes:")
    for k, v in prefixes.most_common(15):
        print(f"  {k:<24s} {v:5d}")


def cmd_list(rpf_path: str, pattern: str, limit: int):
    with stream_scan.FileView.open_path(rpf_path) as data:
        _list(data, pattern, limit)


def _list(data, pattern: str, limit: int):
    pat = pattern.lower() if pattern else ""
    shown = 0
    total = 0
    for idx, flag, name, csz, usz, coff in iter_shaders(data):
        if not pat or pat in name.lower():
            total += 1
            if shown < limit:
                print(f"0x{idx:08X}  flag=0x{flag:02X}  {usz:7d}B  {name}")
                shown += 1
    print(f"Matched {total:,} shaders (shown {shown:,}).")


def cmd_extract(rpf_path: str, out_dir: str, pattern: str, limit: int):
    os.makedirs(out_dir, exist_ok=True)
    with stream_scan.FileView.open_path(rpf_path) as data:
        _extract(data, out_dir, pattern, limit)


def _extract(data, out_dir: str, pattern: str, limit: int):
    pat = pattern.lower() if pattern else ""
    extracted = 0
    failed = 0
    for idx, flag, name, csz, usz, coff in iter_shaders(data):
        if pat and pat not in name.lower():
            continue
        if limit and extracted >= limit:
            break
        try:
            out = zlib.decompress(data[coff : coff + csz], -15)
            safe_name = name.replace(":", "__").replace("/", "_").replace("\\", "_")
            out_path = os.path.join(out_dir, f"{safe_name}_{idx:08X}.dxbc")
            with open(out_path, "wb") as wf:
                wf.write(out)
            extracted += 1
        except Exception:
            failed += 1
    print(f"Extracted {extracted:,} DXBC shaders to {out_dir} (failed/truncated: {failed:,}).")


# DXIL program types (ProgramVersion >> 16), per the public DXIL spec.
DXIL_PROG_TYPES = {
    0: "ps", 1: "vs", 2: "gs", 3: "hs", 4: "ds", 5: "cs", 6: "lib",
    7: "raygen", 8: "intersection", 9: "anyhit", 10: "closesthit", 11: "miss", 12: "callable",
    13: "ms", 14: "as",
}


def parse_dxbc(blob: bytes):
    """Parse a DXBC container header + chunk table.

    Returns dict(total_size, chunks=[(fourcc, offset, size)], dxil=(major, minor, prog_type,
    dxil_magic, bitcode_magic, bitcode_size, after_header_tag) or None), where after_header_tag
    is the 4 bytes right after the 24-byte DXIL program header. Raises ValueError on a
    malformed container.
    """
    if len(blob) < 32 or blob[:4] != b"DXBC":
        raise ValueError("no DXBC magic")
    total, count = struct.unpack_from("<II", blob, 24)
    if 32 + 4 * count > len(blob):
        raise ValueError("chunk table out of range")
    offs = struct.unpack_from(f"<{count}I", blob, 32)
    chunks = []
    dxil = None
    for off in offs:
        if off + 8 > len(blob):
            raise ValueError(f"chunk header out of range @0x{off:X}")
        fourcc = blob[off : off + 4].decode("latin-1")
        (size,) = struct.unpack_from("<I", blob, off + 4)
        if off + 8 + size > len(blob):
            raise ValueError(f"chunk {fourcc!r} overruns container")
        chunks.append((fourcc, off, size))
        if fourcc == "DXIL" and size >= 24:
            prog_ver, _dwords, magic, _dxil_ver, bc_off, bc_size = struct.unpack_from("<II4sIII", blob, off + 8)
            bc_pos = off + 8 + 8 + bc_off  # bitcode offset is relative to the DXIL magic
            dxil = ((prog_ver >> 4) & 0xF, prog_ver & 0xF, prog_ver >> 16, magic,
                    blob[bc_pos : bc_pos + 4], bc_size, blob[off + 32 : off + 36])
    return {"total_size": total, "chunks": chunks, "dxil": dxil}


def cmd_verify(rpf_path: str, examples: int):
    with stream_scan.FileView.open_path(rpf_path) as data:
        _verify(data, examples)


def _verify(data, examples: int = 2):
    """Print every fact docs/shaders_sgd5.md cites (framing, DXBC chunks, DXIL stage/SM per flag)."""
    n = len(data)
    print(f"file_size={n} key_id(+0x28)=0x{data.unpack_from('<I', 0x28)[0]:08X}")

    # SGD5 magic occurrences (all positions, then 4 KiB-aligned ones).
    sgd5 = []
    pos = 0
    while (i := data.find(b"SGD5", pos)) != -1:
        sgd5.append(i)
        pos = i + 1
    aligned = [o for o in sgd5 if o % 0x1000 == 0]
    shown = ", ".join(f"0x{o:X}" for o in sgd5[:8]) + (" ..." if len(sgd5) > 8 else "")
    print(f"SGD5 magic: {len(sgd5)} occurrences, {len(aligned)} 4KiB-aligned, @ {shown or '-'}")

    # Raw marker hits vs. accepted records (framing checks).
    markers = 0
    pos = 0
    while (i := data.find(SHADER_MARKER, pos)) != -1:
        markers += 1
        pos = i + 4
    records = list(iter_shaders(data))
    print(f"marker E7 DC 0D 00 hits: {markers}; accepted SGD5 records: {len(records)}")
    nl_ok = sum(1 for idx, _f, name, *_ in records
                if data[idx - 6 - len(name) - 1] == len(name) + 1 and data[idx - 6] == 0)
    dup_ok = sum(1 for idx, *_r in records
                 if data[idx - 4 : idx] == data[idx + 4 : idx + 8])
    print(f"framing: name_len_plus_1 + NUL ok {nl_ok}/{len(records)}; comp_size_1 == comp_size_2 {dup_ok}/{len(records)}")

    ok = 0
    fails = []
    chunk_sets = Counter()
    chunk_any = Counter()
    sm = Counter()
    dxil_magic = Counter()
    bc_magic = Counter()
    bc_sizes = Counter()
    after_tag = Counter()
    bc_at_end = 0
    size_match = 0
    cell = Counter()
    cell_ex = {}
    flags_ok = Counter()
    for idx, flag, name, csz, usz, coff in records:
        try:
            out = zlib.decompress(data[coff : coff + csz], -15)
        except zlib.error as e:
            fails.append((idx, flag, name, f"inflate error: {e}"))
            continue
        if len(out) != usz or out[:4] != b"DXBC":
            fails.append((idx, flag, name, f"inflated {len(out)} B (declared {usz}), magic {out[:4]!r}"))
            continue
        ok += 1
        flags_ok[flag] += 1
        try:
            info = parse_dxbc(out)
        except ValueError as e:
            fails.append((idx, flag, name, f"DXBC parse: {e}"))
            continue
        if info["total_size"] == usz:
            size_match += 1
        names = tuple(c[0] for c in info["chunks"])
        chunk_sets[names] += 1
        for c in set(names):
            chunk_any[c] += 1
        d = info["dxil"]
        if d is None:
            key = (flag, None)
        else:
            major, minor, pt, magic, bc, bcs, tag = d
            sm[(major, minor)] += 1
            dxil_magic[magic] += 1
            bc_magic[bc] += 1
            bc_sizes[bcs] += 1
            after_tag[tag] += 1
            doff, dsz = next((c[1], c[2]) for c in info["chunks"] if c[0] == "DXIL")
            bc_off = struct.unpack_from("<I", out, doff + 24)[0]
            if doff + 16 + bc_off + bcs == doff + 8 + dsz:
                bc_at_end += 1
            key = (flag, pt)
        cell[key] += 1
        cell_ex.setdefault(key, [])
        if len(cell_ex[key]) < examples:
            cell_ex[key].append(name)

    print(f"inflate -> DXBC of declared size: {ok}/{len(records)}")
    print(f"DXBC header total_size == uncomp_size: {size_match}/{ok}")
    print("verified per flag:", {f"0x{k:02X}": v for k, v in sorted(flags_ok.items())})
    print("all records per flag:", {f"0x{k:02X}": v for k, v in sorted(Counter(r[1] for r in records).items())})
    print("failed records:")
    for idx, flag, name, why in fails:
        print(f"  0x{idx:08X} flag=0x{flag:02X} {name}: {why}")
    print("chunk presence (shaders containing each FourCC):")
    for k, v in chunk_any.most_common():
        print(f"  {k}  {v}")
    print("chunk order sets:")
    for k, v in chunk_sets.most_common():
        print(f"  {v:5d}  {' '.join(k)}")
    print("DXIL shader model:", {f"{a}.{b}": v for (a, b), v in sorted(sm.items())})
    print("DXIL part magic:", {k.decode('latin-1'): v for k, v in dxil_magic.items()})
    print("bitcode magic:", {f"{k.hex(' ')} ({k.decode('latin-1')})": v for k, v in bc_magic.items()})
    print("bitcode size (bytes):", dict(bc_sizes.most_common()))
    print(f"bitcode is the last bytes of the DXIL chunk: {bc_at_end}/{sum(bc_sizes.values())}")
    print("tag after 24-byte DXIL header:", {k.decode('latin-1'): v for k, v in after_tag.items()})
    print("flag x DXIL program type (count, examples):")
    for (flag, pt), v in sorted(cell.items(), key=lambda kv: (kv[0][0], -1 if kv[0][1] is None else kv[0][1])):
        label = "none" if pt is None else f"{pt} ({DXIL_PROG_TYPES.get(pt, '?')})"
        print(f"  flag=0x{flag:02X} prog_type={label:<18s} {v:5d}  {', '.join(cell_ex[(flag, pt)])}")


# FSSM slot offsets in the payload (layout from the external larp project,
# crates/larp-shader/src/native.rs; magic/version/slot hits are checked here).
FSSM_SLOTS = {0x08: "LS", 0x10: "HS", 0x18: "ES", 0x20: "GS", 0x28: "VS", 0x30: "PS", 0x48: "MS", 0x60: "CS"}
FSSM_UNUSED = 0xDEADBEEFDEADBEEF


def dxbc_parts(blob: bytes) -> dict:
    """FourCC -> part data (without the 8-byte part header)."""
    count = struct.unpack_from("<I", blob, 0x1C)[0]
    parts = {}
    for i in range(count):
        po = struct.unpack_from("<I", blob, 0x20 + 4 * i)[0]
        sz = struct.unpack_from("<I", blob, po + 4)[0]
        parts[blob[po:po + 4]] = blob[po + 8:po + 8 + sz]
    return parts


def cmd_xdat(rpf_path: str):
    with stream_scan.FileView.open_path(rpf_path) as data:
        _xdat(data)


def _xdat(data):
    """DXIL part -> XDAT index -> kind 0x0d XBCH (zlib) -> FSSM native-program table; PRIV sizes."""
    st = Counter()
    blocks = []
    pos = 0
    while (i := data.find(b"SGD5", pos)) != -1:
        blocks.append(i)
        pos = i + 1
    per_block = Counter()
    nxdat = Counter()
    xdat_hdr = Counter()
    kinds = Counter()
    ksz = {}
    xbch_ver = Counter()
    fssm_ver = Counter()
    slots = Counter()
    slot_sets = Counter()
    wave = Counter()
    vgpr = {}
    priv_head = Counter()
    priv_sz = []
    for idx, flag, name, csz, usz, coff in iter_shaders(data):
        st["records"] += 1
        per_block[sum(1 for b in blocks if b < idx)] += 1
        try:
            out = zlib.decompress(data[coff:coff + csz], -15)
        except zlib.error:
            st["inflate_fail"] += 1
            continue
        if len(out) != usz or out[:4] != b"DXBC":
            st["bad_dxbc"] += 1
            continue
        parts = dxbc_parts(out)
        priv = parts.get(b"PRIV")
        if priv is not None:
            priv_head[priv[:2].hex()] += 1
            priv_sz.append(len(priv))
        dxil = parts.get(b"DXIL")
        if not dxil or dxil[0x18:0x1C] != b"XDAT":
            st["no_xdat"] += 1
            continue
        st["xdat"] += 1
        ne, hdr = struct.unpack_from("<II", dxil, 0x1C)
        nxdat[ne] += 1
        xdat_hdr[hdr] += 1
        used = []
        for e in range(ne):
            k, off, sz = struct.unpack_from("<III", dxil, 0x24 + 12 * e)
            kinds[k] += 1
            ksz.setdefault(k, []).append(sz)
            if k != 0x0D:
                continue
            blob = dxil[off:off + sz]
            if blob[:4] != b"XBCH":
                st["xbch_magic_bad"] += 1
                continue
            xbch_ver[struct.unpack_from("<I", blob, 4)[0]] += 1
            psz, rsz = struct.unpack_from("<QQ", blob, 8)
            try:
                raw = zlib.decompress(blob[24:24 + psz])
            except zlib.error:
                st["xbch_inflate_fail"] += 1
                continue
            st["xbch_size_ok"] += len(raw) == rsz
            if raw[:4] != b"FSSM":
                st["fssm_magic_bad"] += 1
                continue
            fssm_ver[struct.unpack_from("<I", raw, 4)[0]] += 1
            pay = raw[16:16 + struct.unpack_from("<Q", raw, 8)[0]]
            for so, sn in FSSM_SLOTS.items():
                r = struct.unpack_from("<Q", pay, so)[0]
                if r == FSSM_UNUSED or r + 0x54 > len(pay):
                    continue
                used.append(sn)
                slots[sn] += 1
                fl = struct.unpack_from("<I", pay, r + 0x14)[0]
                wave[(sn, "wave32" if fl & 0x20 else "wave64")] += 1
                vgpr.setdefault(sn, []).append(struct.unpack_from("<I", pay, r + 0x50)[0] & 0x3FF)
        slot_sets["+".join(sorted(used))] += 1
    print(f"SGD5 blocks: {len(blocks)} @ " + ", ".join(f"0x{b:X}" for b in blocks))
    print("records per SGD5 block: " + ", ".join(f"block{k}: {v}" for k, v in sorted(per_block.items())))
    print("status:", dict(sorted(st.items())))
    print("XDAT entry counts:", dict(sorted(nxdat.items())), "; XDAT header field +8:", dict(xdat_hdr))
    print("XDAT kinds:", {f"0x{k:02X}": v for k, v in sorted(kinds.items())})
    for k, v in sorted(ksz.items()):
        v.sort()
        print(f"  kind 0x{k:02X} size min/median/max: {v[0]} / {v[len(v) // 2]} / {v[-1]}")
    print("XBCH versions:", dict(xbch_ver), " FSSM versions:", {f"0x{k:X}": v for k, v in fssm_ver.items()})
    print("FSSM slots used (programs):", dict(slots.most_common()))
    print("FSSM slot sets per container:", dict(slot_sets.most_common()))
    print("wave mode per slot (record +0x14 bit 5):",
          {f"{a}/{b}": v for (a, b), v in sorted(wave.items())})
    for sn, v in sorted(vgpr.items()):
        v.sort()
        print(f"  {sn}: VGPR field (+0x50 bits 0-9) median {v[len(v) // 2]} max {v[-1]} (n={len(v)})")
    priv_sz.sort()
    if priv_sz:
        print("PRIV first 2 bytes:", dict(priv_head.most_common(4)),
              f"; PRIV size min/median/max: {priv_sz[0]} / {priv_sz[len(priv_sz) // 2]} / {priv_sz[-1]}")


def main():
    ap = argparse.ArgumentParser(description="Inspect and extract shaders from GTA6 Xbox shaders.rpf (RPF9/SGD5)")
    ap.add_argument("--rpf", default=None, help=gta6_paths.archive_help(DEFAULT_REL, "shaders.rpf"))
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def _common(p):
        # Positional form (`rpf9_shaders.py summary <rpf>`) in addition to the top-level --rpf.
        p.add_argument("rpf_pos", nargs="?", metavar="rpf", help=gta6_paths.archive_help(DEFAULT_REL, "shaders.rpf"))
        gta6_paths.add_game_dir_arg(p, suppress=True)

    p_sum = sub.add_parser("summary")
    _common(p_sum)

    p_list = sub.add_parser("list")
    p_list.add_argument("--filter", default="", help="Case-insensitive substring filter")
    p_list.add_argument("--limit", type=int, default=50)
    _common(p_list)

    p_ext = sub.add_parser("extract")
    gta6_paths.add_out_arg(p_ext, TOOL, help_text="Output directory for .dxbc files")
    p_ext.add_argument("--filter", default="", help="Case-insensitive substring filter")
    p_ext.add_argument("--limit", type=int, default=0, help="Max shaders to extract (0 = all)")
    _common(p_ext)

    p_ver = sub.add_parser("verify", help="Print the framing/DXBC/DXIL facts docs/shaders_sgd5.md cites")
    p_ver.add_argument("--examples", type=int, default=2, help="Example names per flag x stage cell")
    _common(p_ver)

    p_x = sub.add_parser("xdat", help="DXIL XDAT index -> XBCH -> FSSM native program table; PRIV sizes")
    _common(p_x)

    args = ap.parse_args()
    rpf = gta6_paths.resolve_archive(args.rpf_pos or args.rpf, args.game_dir, DEFAULT_REL)
    if args.cmd == "summary":
        cmd_summary(rpf)
    elif args.cmd == "list":
        cmd_list(rpf, args.filter, args.limit)
    elif args.cmd == "verify":
        cmd_verify(rpf, args.examples)
    elif args.cmd == "xdat":
        cmd_xdat(rpf)
    elif args.cmd == "extract":
        gta6_paths.check_out_path(args.out, args.game_dir)
        cmd_extract(rpf, args.out, args.filter, args.limit)


if __name__ == "__main__":
    main()
