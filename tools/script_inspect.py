import argparse
import struct
from collections import Counter

import gta6_paths
import rpf9_scan
import stream_scan

DEFAULT_REL = "script.rpf"

Z16 = b"\x00" * 16

# Root-header key_id -> identifier label (not key material); single source in rpf9_scan.
KEY_NAMES = rpf9_scan.KEY_NAMES


def _unpack_from(data, fmt: str, off: int):
    if hasattr(data, "unpack_from"):
        return data.unpack_from(fmt, off)
    return struct.unpack_from(fmt, data, off)


def find_rpf9_headers(data):
    """Return list of (offset, header_tuple) for all 9FPR headers in data (bytes or FileView)."""
    out = []
    pos = 0
    n = len(data)
    while True:
        idx = data.find(b"9FPR", pos)
        if idx == -1:
            break
        if idx % 0x1000 == 0 and idx + 0x40 <= n:
            hdr = _unpack_from(data, "<12I", idx)
            out.append((idx, hdr))
        pos = idx + 4
    return out


def iter_zlib_streams(data, start: int = 0, end: int | None = None):
    """Yield (rel_off, comp_sz, decomp_bytes) for valid zlib (78 DA) streams in data[start:end]."""
    n = len(data) if end is None else min(len(data), end)
    pos = start
    while pos < n:
        idx = data.find(b"\x78\xda", pos, n)
        if idx == -1:
            break
        try:
            max_in = min(262144, n - idx)
            out, eof, consumed = stream_scan.inflate(data, idx, max_in)
            if eof and len(out) > 0:
                yield (idx - start, consumed, out)
                pos = idx + consumed
                continue
        except Exception:
            pass
        pos = idx + 2


def first_zlib_stream(data, start: int = 0, end: int | None = None):
    """Return the first valid zlib (78 DA) stream in data[start:end], or None."""
    return next(iter_zlib_streams(data, start, end), None)


def scan_zlib_streams(buf, start: int = 0, end: int | None = None):
    """Scan buf[start:end] for valid zlib (78 DA) streams; returns list of (rel_off, comp_sz, decomp_bytes)."""
    return list(iter_zlib_streams(buf, start, end))


def _finalize_pso(data, start: int, base_off: int, rel_off: int, parts, z_cnt: int, r_cnt: int, end_rel: int, next_rel: int, include_data: bool):
    blob = b"".join(parts)
    secs = parse_pso_sections(blob)

    # If CHKS wasn't reached, check for a raw uncompressed tail chunk after align16(end_rel)
    if not secs or secs[-1][0] != "CHKS":
        aligned_end = (end_rel + 15) & ~15
        if aligned_end < next_rel:
            chks_abs = data.find(b"CHKS", start + aligned_end, start + next_rel)
            if chks_abs != -1:
                chks_pos = chks_abs - (start + aligned_end)
                if chks_pos + 20 <= next_rel - aligned_end:
                    decl_sz = _unpack_from(data, ">I", chks_abs + 8)[0]
                    if len(blob) + chks_pos + 20 == decl_sz:
                        blob = blob + data[start + aligned_end : chks_abs + 20]
                        r_cnt += 1
                        secs = parse_pso_sections(blob)

    chks_ok = False
    root_hash = None
    for tag, sp, ssz in secs:
        if tag == "CHKS" and ssz >= 12:
            decl_sz = struct.unpack_from(">I", blob, sp + 8)[0]
            chks_ok = (decl_sz == len(blob))
        elif tag == "LSCH" and ssz >= 16 and root_hash is None:
            root_hash = struct.unpack_from("<I", blob, sp + 8)[0]

    rec = {
        "offset": base_off + rel_off,
        "zlib_chunks": z_cnt,
        "raw_chunks": r_cnt,
        "chks_ok": chks_ok,
        "root_hash": root_hash,
        "sections": secs,
    }
    if include_data:
        rec["data"] = blob
    else:
        rec["size"] = len(blob)
    return rec


def iter_psos(data, base_off: int, start: int = 0, end: int | None = None, *, include_data: bool = True):
    """
    Stream-reassemble all unencrypted RAGE 9 PSO (PSIN) files from data[start:end],
    handling 16-byte-aligned 64KB zlib chunks AND raw uncompressed 64KB / tail chunks.
    """
    end_abs = len(data) if end is None else min(len(data), end)
    slice_len = end_abs - start
    cur_off = None
    cur_parts = []
    cur_z = 0
    cur_r = 0
    prev_end = 0

    for idx, csz, out in iter_zlib_streams(data, start, end_abs):
        if out[:4] == b"PSIN":
            if cur_parts:
                yield _finalize_pso(data, start, base_off, cur_off, cur_parts, cur_z, cur_r, prev_end, idx, include_data)
            cur_off = idx
            cur_parts = [out]
            cur_z = 1
            cur_r = 0
        else:
            if cur_parts:
                aligned_prev = (prev_end + 15) & ~15
                gap = idx - aligned_prev
                if gap > 0 and gap % 0x10000 == 0:
                    cur_parts.append(data[start + aligned_prev : start + idx])
                    cur_r += gap // 0x10000
                cur_parts.append(out)
                cur_z += 1
        prev_end = idx + csz

    if cur_parts:
        yield _finalize_pso(data, start, base_off, cur_off, cur_parts, cur_z, cur_r, prev_end, slice_len, include_data)


def reassemble_psos(buf, base_off: int, start: int = 0, end: int | None = None):
    """
    Reassemble all unencrypted RAGE 9 PSO (PSIN) files from a nested RPF9 slice,
    handling 16-byte-aligned 64KB zlib chunks AND raw uncompressed 64KB / tail chunks.
    Returns list of dicts: {offset, data, zlib_chunks, raw_chunks, chks_ok, root_hash, sections}.
    """
    return list(iter_psos(buf, base_off, start, end, include_data=True))


def parse_pso_sections(buf: bytes):
    pos = 0
    secs = []
    n = len(buf)
    while pos + 8 <= n:
        magic = buf[pos : pos + 4]
        sz = struct.unpack_from(">I", buf, pos + 4)[0]
        if not all(32 <= b < 127 for b in magic) or sz < 8 or pos + sz > n:
            break
        secs.append((magic.decode("ascii"), pos, sz))
        pos += sz
    return secs


def reassemble_binary_resource(buf, start_rel: int, base_start: int = 0, end: int | None = None):
    """Reassemble a contiguous 64KB-chunked zlib binary resource starting at base_start + start_rel."""
    abs_start = base_start + start_rel
    parts = []
    prev_end = None
    for idx, csz, out in iter_zlib_streams(buf, abs_start, end):
        if prev_end is not None:
            aligned_prev = (prev_end + 15) & ~15
            gap = idx - aligned_prev
            if gap > 0 and gap % 0x10000 == 0:
                parts.append(buf[abs_start + aligned_prev : abs_start + idx])
            elif gap > 16:
                break
        parts.append(out)
        prev_end = idx + csz
    if not parts:
        return b"", 0
    return b"".join(parts), len(parts)


def _last_nonzero_rel(buf, abs_lo: int, abs_hi: int, step: int = 0x10000) -> int:
    """Return index of last non-zero byte in buf[abs_lo:abs_hi] relative to abs_lo, or -1 if all zero."""
    pos = abs_hi
    while pos > abs_lo:
        chunk_lo = max(abs_lo, pos - step)
        chunk = buf[chunk_lo:pos]
        trimmed = chunk.rstrip(b"\x00")
        if trimmed:
            return (chunk_lo - abs_lo) + len(trimmed) - 1
        pos = chunk_lo
    return -1


def scan_encrypted_rsc(buf, base_off: int, payload_start_rel: int, start: int = 0, end: int | None = None):
    """
    Scan 4KB-aligned slots starting at payload_start_rel for 16-byte zeroed RSC placeholders
    followed by encrypted payloads.
    """
    end_abs = len(buf) if end is None else min(len(buf), end)
    n = end_abs - start
    zero_offs = []
    for off in range(payload_start_rel, n, 0x1000):
        if off + 32 <= n:
            hdr32 = buf[start + off : start + off + 32]
            if hdr32[:16] == Z16 and hdr32[16:32] != Z16:
                zero_offs.append(off)
    entries = []
    for i, off in enumerate(zero_offs):
        nxt = zero_offs[i + 1] if i + 1 < len(zero_offs) else n
        nz_rel = _last_nonzero_rel(buf, start + off + 16, start + nxt)
        payload_len = nz_rel + 1
        # Encrypted streams are 16-byte block-padded; round up if last encrypted byte was 0x00
        padded_len = (payload_len + 15) & ~15
        head16 = buf[start + off + 16 : start + off + 32]
        entries.append(
            {
                "offset": base_off + off,
                "slot_size": nxt - off,
                "payload_len": payload_len,
                "padded_len": padded_len,
                "prefix2": head16[:2].hex(),
                "head16": head16.hex(),
            }
        )
    return entries


def parse_object_graph(blob: bytes):
    """Parse the RAGE 9 binary object graph format (e.g. script.rpf nested#0 @ 0x53000)."""
    if len(blob) < 0x30:
        return None
    obj_count = struct.unpack_from("<I", blob, 0x14)[0]
    table_end = 0x28 + obj_count * 8
    if obj_count == 0 or table_end > len(blob):
        return None
    ptrs = struct.unpack_from(f"<{obj_count}Q", blob, 0x28)
    if ptrs[0] != table_end:
        return None

    top_types = Counter()
    node_types_32 = Counter()
    array_strides = Counter()
    array_elems = 0
    array_cnt = 0
    size_hist = Counter()

    for i in range(obj_count):
        p = ptrs[i]
        nxt = ptrs[i + 1] if i + 1 < obj_count else len(blob)
        sz = nxt - p
        size_hist[sz] += 1
        if sz < 16:
            continue
        q0, q1 = struct.unpack_from("<2Q", blob, p)
        if q0 != 0:
            top_types[(q0 >> 32, q1 & 0xFFFFFFFF)] += 1
        elif q1 == 0x14 and sz >= 0x20:
            cnt, cap, stride = struct.unpack_from("<3I", blob, p + 0x10)
            array_cnt += 1
            array_strides[stride] += 1
            array_elems += cnt
        elif sz == 32:
            node_types_32[q1 & 0xFFFFFFFF] += 1

    return {
        "total_bytes": len(blob),
        "object_count": obj_count,
        "table_end": table_end,
        "qqqq_ptr_count": blob.count(b"qqqq"),
        "top_level_count": sum(top_types.values()),
        "top_types": top_types,
        "array_count": array_cnt,
        "array_elements": array_elems,
        "array_strides": array_strides,
        "node_types_32": node_types_32,
        "size_hist": size_hist,
    }


def cmd_summary(path: str):
    with stream_scan.FileView.open_path(path) as data:
        sz = len(data)
        rpfs = find_rpf9_headers(data)
        if not rpfs or rpfs[0][0] != 0:
            raise ValueError(f"Not a valid RPF9 archive: {path}")

        root_hdr = rpfs[0][1]
        print(f"=== RPF9 Script Archive: {path} ({sz:,} bytes / {sz/1024/1024:.2f} MB) ===")
        print(
            f"Root @ 0x00000000: entries={root_hdr[9]}  key=0x{root_hdr[10]:08X} [{KEY_NAMES.get(root_hdr[10], 'unknown')}]  ver=0x{root_hdr[11]:08X}"
        )

        nested = rpfs[1:]
        print(f"Nested RPF9 archives: {len(nested)}\n")
        for idx, (start, hdr) in enumerate(nested):
            end = nested[idx + 1][0] if idx + 1 < len(nested) else sz
            payload_rel = (hdr[1] + 0xFFF) & ~0xFFF
            print(
                f"[Nested #{idx}] @ 0x{start:08X}..0x{end:08X} ({end - start:10,d} B / {(end-start)/1024/1024:5.2f} MB)"
            )
            print(
                f"  RPF9 hdr: u1=0x{hdr[1]:X} u2=0x{hdr[2]:X} u3=0x{hdr[3]:X}  count={hdr[9]:4d}  key=0x{hdr[10]:08X}  ver=0x{hdr[11]:08X}"
            )

            first = first_zlib_stream(data, start, end)
            if first and first[2][:4] == b"PSIN":
                pso_cnt = 0
                chks_ok = 0
                tot_decomp = 0
                roots = Counter()
                raw_used = 0
                for p in iter_psos(data, start, start, end, include_data=False):
                    pso_cnt += 1
                    if p["chks_ok"]:
                        chks_ok += 1
                    tot_decomp += p["size"]
                    roots[p["root_hash"]] += 1
                    if p["raw_chunks"] > 0:
                        raw_used += 1
                top_root, top_cnt = roots.most_common(1)[0]
                print(
                    f"  Type    : Unencrypted RAGE 9 PSOs (PSIN) — {pso_cnt:,} files ({chks_ok:,}/{pso_cnt:,} CHKS verified)"
                )
                print(
                    f"  Payload : {tot_decomp:,} B decompressed ({tot_decomp/1024/1024:.2f} MB), root LSCH=0x{top_root:08X} ({top_cnt:,}), raw-chunk files={raw_used}"
                )
            elif first:
                # Mixed archive (e.g. script.rpf nested#0: encrypted RSC + unencrypted binary resource)
                enc = scan_encrypted_rsc(data, start, payload_rel, start, start + first[0])
                if enc:
                    print(
                        f"  Enc RSC : {len(enc)} encrypted RSC resource(s) before 0x{start+first[0]:08X} (prefix2={[e['prefix2'] for e in enc]})"
                    )
                blob, nch = reassemble_binary_resource(data, first[0], start, end)
                og = parse_object_graph(blob)
                if og:
                    print(
                        f"  Type    : Unencrypted RAGE 9 Binary Object Graph @ 0x{start+first[0]:08X} ({nch} x 64KB zlib chunks -> {len(blob):,} B)"
                    )
                    print(
                        f"  Graph   : {og['object_count']:,} objects, {og['top_level_count']:,} top-level entries, {og['array_count']:,} arrays ({og['array_elements']:,} elems), {og['qqqq_ptr_count']:,} 0x71717171 ptrs"
                    )
                else:
                    print(
                        f"  Type    : Unencrypted zlib binary resource @ 0x{start+first[0]:08X} ({nch} chunks -> {len(blob):,} B)"
                    )
            else:
                enc = scan_encrypted_rsc(data, start, payload_rel, start, end)
                if enc:
                    p2_cnt = Counter(e["prefix2"] for e in enc)
                    tot_pay = sum(e["padded_len"] for e in enc)
                    max_e = max(enc, key=lambda e: e["padded_len"])
                    print(
                        f"  Type    : Encrypted RAGE 9 Compiled Scripts (.ysc / RSC) — {len(enc):,} entries (16B zeroed RSC header @ 4KB align)"
                    )
                    print(
                        f"  Payload : {tot_pay:,} B ({tot_pay/1024/1024:.2f} MB), max={max_e['padded_len']:,} B @ 0x{max_e['offset']:08X}, distinct 2B key-slot prefixes={len(p2_cnt)}"
                    )
                else:
                    # Non-RSC encrypted entries
                    pages = ((end - start) - payload_rel) // 0x1000
                    head = data[start + payload_rel : start + payload_rel + 8].hex()
                    print(
                        f"  Type    : Encrypted non-RSC entries (no 16B zeroed RSC header), {pages} x 4KB payload pages, head={head}"
                    )
            print()


def cmd_graph(path: str):
    with stream_scan.FileView.open_path(path) as data:
        rpfs = find_rpf9_headers(data)
        found = False
        for idx, (start, hdr) in enumerate(rpfs[1:]):
            end = rpfs[idx + 2][0] if idx + 2 < len(rpfs) else len(data)
            first = first_zlib_stream(data, start, end)
            if not first or first[2][:4] == b"PSIN":
                continue
            blob, nch = reassemble_binary_resource(data, first[0], start, end)
            og = parse_object_graph(blob)
            if not og:
                continue
            found = True
            print(f"=== RAGE 9 Binary Object Graph in {path} (Nested #{idx} @ 0x{start+first[0]:08X}) ===")
            print(f"  Chunks             : {nch} x 64KB zlib")
            print(f"  Decompressed size  : {og['total_bytes']:,} bytes (0x{og['total_bytes']:X})")
            print(f"  Object count (+0x14): {og['object_count']:,} (0x{og['object_count']:X})")
            print(f"  Pointer table      : 0x000028 .. 0x{og['table_end']:06X} ({og['object_count']:,} x uint64)")
            print(f"  0x71717171 ptrs    : {og['qqqq_ptr_count']:,}")
            print(f"  Top-level entries  : {og['top_level_count']:,}")
            print(f"  Array containers   : {og['array_count']:,} (type 0x14, total elements = {og['array_elements']:,})")
            print("\n  Top-level entries by (flags_hi32, type_hash):")
            for (fl, th), c in og["top_types"].most_common(12):
                print(f"    flags=0x{fl:08X}  type=0x{th:08X}  count={c:4d}")
            print("\n  Top 10 32-byte typed hash nodes:")
            for th, c in og["node_types_32"].most_common(10):
                print(f"    type=0x{th:08X}  count={c:5d}")
            print("\n  Array container element strides (bytes):")
            for st, c in og["array_strides"].most_common(10):
                print(f"    stride={st:3d}B  count={c:5d}")
        if not found:
            print(f"No unencrypted RAGE 9 binary object graph found in {path}.")


def cmd_psos(path: str, limit: int):
    with stream_scan.FileView.open_path(path) as data:
        rpfs = find_rpf9_headers(data)
        for idx, (start, hdr) in enumerate(rpfs[1:]):
            end = rpfs[idx + 2][0] if idx + 2 < len(rpfs) else len(data)
            first = first_zlib_stream(data, start, end)
            if not first or first[2][:4] != b"PSIN":
                continue
            psos = list(iter_psos(data, start, start, end, include_data=False))
            sizes = [p["size"] for p in psos]
            chks_ok = sum(1 for p in psos if p["chks_ok"])
            multi = sum(1 for p in psos if p["zlib_chunks"] + p["raw_chunks"] > 1)
            raw_c = sum(1 for p in psos if p["raw_chunks"] > 0)
            aligned_4k = sum(1 for p in psos if p["offset"] % 0x1000 == 0)
            roots = Counter(p["root_hash"] for p in psos)
            print(f"=== Script PSOs in {path} (Nested #{idx} @ 0x{start:08X}, RPF9 count={hdr[9]}) ===")
            print(f"  Reassembled   : {len(psos):,} PSOs (CHKS exact match: {chks_ok:,}/{len(psos):,})")
            print(f"  Alignment     : {aligned_4k:,} at 4KB (0x1000), {len(psos)-aligned_4k:,} tightly 16B-packed")
            print(f"  Chunking      : {multi:,} multi-chunk, {raw_c:,} with raw uncompressed 64KB/tail chunks")
            print(
                f"  Sizes         : min={min(sizes):,}B, median={sorted(sizes)[len(sizes)//2]:,}B, max={max(sizes):,}B, total={sum(sizes):,}B ({sum(sizes)/1024/1024:.2f} MB)"
            )
            print("  Root LSCH hashes:")
            for rh, c in roots.most_common(5):
                print(f"    0x{rh:08X}: {c:,}")
            if limit > 0:
                print(f"\n  Top {limit} largest PSOs:")
                for p in sorted(psos, key=lambda x: -x["size"])[:limit]:
                    sec_s = ",".join(f"{t}({s})" for t, _, s in p["sections"])
                    print(
                        f"    @ 0x{p['offset']:08X}  size={p['size']:9,d}B  chunks={p['zlib_chunks']}z+{p['raw_chunks']}r  CHKS={'OK' if p['chks_ok'] else 'NO'}  [{sec_s}]"
                    )
            print()


def find_packed_encrypted(data, lo: int, hi: int, prefixes) -> list:
    """Encrypted resources packed at 16-byte (not 4 KiB) alignment: 16 zero bytes preceded by a
    non-zero byte and followed by one of the 2-byte key-slot prefixes seen at 4 KiB starts."""
    out = []
    zero = bytes(16)
    for page in range(lo & ~0xFFF, hi, 0x1000):
        a = max(page, lo) - 16
        b = min(page + 0x1000, hi) + 18
        if a < 0:
            a = 0
        blk = bytes(data[a:b])
        for p in range(max(page, lo), min(page + 0x1000, hi), 16):
            if p % 0x1000 == 0:
                continue
            i = p - a
            if blk[i - 1] != 0 and blk[i:i + 16] == zero and blk[i + 16:i + 18].hex() in prefixes:
                out.append(p)
    return out


def cmd_encrypted(path: str, limit: int):
    with stream_scan.FileView.open_path(path) as data:
        rpfs = find_rpf9_headers(data)
        for idx, (start, hdr) in enumerate(rpfs[1:]):
            end = rpfs[idx + 2][0] if idx + 2 < len(rpfs) else len(data)
            payload_rel = (hdr[1] + 0xFFF) & ~0xFFF
            first = first_zlib_stream(data, start, end)
            if first and first[2][:4] == b"PSIN":
                continue
            scan_end_abs = (start + first[0]) if first else end
            enc = scan_encrypted_rsc(data, start, payload_rel, start, scan_end_abs)
            if not enc:
                continue
            plens = [e["padded_len"] for e in enc]
            p2 = Counter(e["prefix2"] for e in enc)
            print(f"=== Encrypted RSC Script Resources in {path} (Nested #{idx} @ 0x{start:08X}, RPF9 count={hdr[9]}) ===")
            print(f"  Entries (16B zeroed RSC @ 4KB): {len(enc):,}")
            print(
                f"  Encrypted payload sizes       : min={min(plens):,}B, median={sorted(plens)[len(plens)//2]:,}B, max={max(plens):,}B, total={sum(plens):,}B ({sum(plens)/1024/1024:.2f} MB)"
            )
            print(f"  Distinct 2-byte prefixes      : {len(p2)} (key-slot distribution: min={min(p2.values())}, max={max(p2.values())})")
            slots_str = " ".join(f"{k}:{v}" for k, v in p2.most_common())
            print(f"  Prefix slots                  : {slots_str}")
            packed = find_packed_encrypted(data, start + payload_rel, scan_end_abs, set(p2))
            print(f"  16B-packed starts (not @ 4KB) : {len(packed)} "
                  f"(file offsets {', '.join(f'0x{o:X}' for o in packed[:8]) or '-'})"
                  f"; 4KB + packed = {len(enc) + len(packed):,}")
            if limit > 0:
                print(f"\n  Top {limit} largest encrypted script resources:")
                for e in sorted(enc, key=lambda x: -x["padded_len"])[:limit]:
                    print(
                        f"    @ 0x{e['offset']:08X}  slot={e['slot_size']:9,d}B  payload={e['padded_len']:9,d}B  slot_p2={e['prefix2']}  head16={e['head16']}"
                    )
            print()


def main():
    ap = argparse.ArgumentParser(
        description="Inspect GTA 6 (RAGE 9) script RPF9 archives (script.rpf & story000_script.rpf)"
    )
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def _rpf(p, what):
        p.add_argument("rpf", nargs="?", help=f"Path to {what} (default: <game-dir>" + chr(92) + f"{DEFAULT_REL})")
        gta6_paths.add_game_dir_arg(p, suppress=True)

    p_sum = sub.add_parser("summary", help="Summarize root/nested RPF9s, object graph, PSOs, and encrypted scripts")
    _rpf(p_sum, "script.rpf or story000_script.rpf")

    p_gr = sub.add_parser("graph", help="Deep-inspect the unencrypted RAGE 9 binary object graph (script.rpf)")
    _rpf(p_gr, "script.rpf")

    p_pso = sub.add_parser("psos", help="Reassemble and verify all unencrypted script PSO (PSIN) files")
    _rpf(p_pso, "script.rpf or story000_script.rpf")
    p_pso.add_argument("--limit", type=int, default=10, help="Number of largest PSOs to list")

    p_enc = sub.add_parser("encrypted", help="Summarize encrypted 4KB-aligned RSC script resources (.ysc)")
    _rpf(p_enc, "script.rpf or story000_script.rpf")
    p_enc.add_argument("--limit", type=int, default=10, help="Number of largest encrypted scripts to list")

    args = ap.parse_args()
    rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, DEFAULT_REL)
    if args.cmd == "summary":
        cmd_summary(rpf)
    elif args.cmd == "graph":
        cmd_graph(rpf)
    elif args.cmd == "psos":
        cmd_psos(rpf, args.limit)
    elif args.cmd == "encrypted":
        cmd_encrypted(rpf, args.limit)


if __name__ == "__main__":
    main()
