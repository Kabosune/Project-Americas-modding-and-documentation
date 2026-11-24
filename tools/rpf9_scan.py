import argparse
import os
import re
import struct
import zlib
from collections import Counter

import gta6_paths

TOOL = "rpf9_scan"

KEY_NAMES = {
    0xD98004D5: "KEY_A (levels/anim/nav/bvh)",
    0xDA72573E: "KEY_B (common/movies/shaders/appdata)",
    0xD5C19F6B: "KEY_C (data/textures/story/packs)",
    0xC0A92754: "KEY_D (audio/script)",
}


def cmd_header(path: str):
    sz = os.path.getsize(path)
    with open(path, "rb") as f:
        hdr = f.read(0x60)
    u = struct.unpack_from("<12I", hdr, 0)
    magic = hdr[:4]
    if magic != b"9FPR":
        raise ValueError(f"Not an RPF9 file (magic={magic!r})")
    print(f"File: {path} ({sz:,} bytes / {sz/1024/1024:.2f} MB)")
    print(f"  magic           = {magic!r}")
    print(f"  hdr_block_end   = 0x{u[1]:08X}")
    print(f"  toc_end         = 0x{u[2]:08X}")
    print(f"  extra_table_sz  = 0x{u[3]:08X}")
    print(f"  archive_id/salt = 0x{u[5]:08X}{u[4]:08X}")
    print(f"  const_a/b       = 0x{u[6]:08X} / 0x{u[7]:08X}")
    print(f"  sub_flags       = 0x{u[8]:08X}")
    print(f"  entry_count     = {u[9]:,} (0x{u[9]:X})")
    print(f"  key_id          = 0x{u[10]:08X}  [{KEY_NAMES.get(u[10], 'unknown')}]")
    print(f"  version_flags   = 0x{u[11]:08X}")
    print(f"  toc[0x40..0x4F] = {hdr[0x40:0x50].hex()}")


def cmd_xml(path: str, out_dir: str, limit: int, max_mb: int):
    max_bytes = max_mb * 1024 * 1024 if max_mb > 0 else os.path.getsize(path)
    with open(path, "rb") as f:
        data = f.read(max_bytes)

    pos = 0
    roots = Counter()
    extracted = 0
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    while True:
        idx = data.find(b"\x78\xda", pos)
        if idx == -1:
            break
        pos = idx + 2
        try:
            d = zlib.decompressobj()
            out = d.decompress(data[idx : idx + 524288])
            if len(out) < 16:
                continue
            if b"<?xml" in out[:16] or out[:1] == b"<":
                s = out[:256].decode("utf-8", "ignore").replace("<?xml", "")
                m = re.search(r"<([A-Za-z0-9_:-]+)", s)
                if not m:
                    continue
                root = m.group(1)
                roots[root] += 1
                if out_dir and (limit == 0 or extracted < limit):
                    sub = os.path.join(out_dir, root)
                    os.makedirs(sub, exist_ok=True)
                    fp = os.path.join(sub, f"{root}_{idx:08X}.xml")
                    with open(fp, "wb") as wf:
                        wf.write(out)
                    extracted += 1
        except Exception:
            pass

    print(f"Scanned {len(data)/1024/1024:.2f} MB of {path}")
    print(f"Found {sum(roots.values()):,} XML zlib chunks across {len(roots):,} unique root tags:")
    for tag, cnt in roots.most_common(25):
        print(f"  <{tag:<42s}> {cnt:5d}")
    if out_dir:
        print(f"Extracted {extracted:,} XML chunks to {out_dir}")


def cmd_movies(path: str, out_dir: str, limit: int, max_mb: int):
    max_bytes = max_mb * 1024 * 1024 if max_mb > 0 else os.path.getsize(path)
    with open(path, "rb") as f:
        data = f.read(max_bytes)

    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    pos = 0
    found = 0
    while True:
        idx = data.find(b"KB2", pos)
        if idx == -1:
            break
        pos = idx + 3
        if idx + 44 > len(data):
            continue
        sig = data[idx : idx + 4]
        if not (0x61 <= sig[3] <= 0x7A):
            continue
        fsz, frames, max_frame, _, w, h, fps_num, fps_den = struct.unpack_from("<IIIIIIII", data, idx + 4)
        if not (64 <= w <= 8192 and 64 <= h <= 8192 and 1 <= frames <= 1_000_000 and fps_den > 0):
            continue
        total_sz = fsz + 8
        print(f"  [{found:3d}] 0x{idx:09X}  {sig.decode('ascii')}  {w}x{h}  {frames:5d} frames  {fps_num}/{fps_den} fps  {total_sz/1024/1024:6.2f} MB")
        if out_dir and idx + total_sz <= len(data):
            fp = os.path.join(out_dir, f"movie_{found:03d}_{idx:08X}_{w}x{h}.bk2")
            with open(fp, "wb") as wf:
                wf.write(data[idx : idx + total_sz])
        found += 1
        pos = idx + total_sz
        if limit and found >= limit:
            break
    print(f"Found {found:,} Bink 2 videos in first {len(data)/1024/1024:.1f} MB.")


def cmd_audio(path: str, limit: int, max_mb: int):
    max_bytes = max_mb * 1024 * 1024 if max_mb > 0 else os.path.getsize(path)
    with open(path, "rb") as f:
        data = f.read(max_bytes)

    pos = 0
    found = 0
    while True:
        idx = data.find(b"ADAT", pos)
        if idx == -1:
            break
        pos = idx + 4
        if idx + 16 > len(data):
            continue
        _, vf, scnt, hsz = struct.unpack_from("<4sIII", data, idx)
        ver = vf & 0xFFFF
        fl = (vf >> 16) & 0xFFFF
        if ver != 1 or scnt == 0 or scnt > 4096:
            continue
        print(f"  [{found:3d}] 0x{idx:09X}  AWC/ADAT v{ver}  flags=0x{fl:04X}  streams={scnt:4d}  hdr=0x{hsz:X}")
        found += 1
        if limit and found >= limit:
            break
    print(f"Found {found:,} ADAT (AWC) containers in first {len(data)/1024/1024:.1f} MB.")


def main():
    ap = argparse.ArgumentParser(description="Inspect RPF9 headers and unencrypted embedded payloads")
    gta6_paths.add_game_dir_arg(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_hdr = sub.add_parser("header")
    p_hdr.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("common.rpf"))
    gta6_paths.add_game_dir_arg(p_hdr, suppress=True)

    p_xml = sub.add_parser("xml")
    p_xml.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("common.rpf"))
    gta6_paths.add_out_arg(p_xml, TOOL, "xml", optional_value=True,
                           help_text="Optional output directory to extract XML chunks")
    p_xml.add_argument("--limit", type=int, default=0)
    p_xml.add_argument("--max-mb", type=int, default=0, help="Max MB to scan (0 = full file)")
    gta6_paths.add_game_dir_arg(p_xml, suppress=True)

    p_mov = sub.add_parser("movies")
    p_mov.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("movies.rpf"))
    gta6_paths.add_out_arg(p_mov, TOOL, "movies", optional_value=True,
                           help_text="Optional output directory to extract .bk2 videos")
    p_mov.add_argument("--limit", type=int, default=20)
    p_mov.add_argument("--max-mb", type=int, default=128)
    gta6_paths.add_game_dir_arg(p_mov, suppress=True)

    p_aud = sub.add_parser("audio")
    p_aud.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("audio.rpf"))
    p_aud.add_argument("--limit", type=int, default=20)
    p_aud.add_argument("--max-mb", type=int, default=64)
    gta6_paths.add_game_dir_arg(p_aud, suppress=True)

    args = ap.parse_args()
    default_rel = {"header": "common.rpf", "xml": "common.rpf", "movies": "movies.rpf", "audio": "audio.rpf"}[args.cmd]
    rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, default_rel)
    out = getattr(args, "out", None)
    if out:
        gta6_paths.check_out_path(out, args.game_dir)
    if args.cmd == "header":
        cmd_header(rpf)
    elif args.cmd == "xml":
        cmd_xml(rpf, out, args.limit, args.max_mb)
    elif args.cmd == "movies":
        cmd_movies(rpf, out, args.limit, args.max_mb)
    elif args.cmd == "audio":
        cmd_audio(rpf, args.limit, args.max_mb)


if __name__ == "__main__":
    main()
