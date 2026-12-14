#!/usr/bin/env python3
"""Mirror game folder for in-game file-override tests (T069).

A mirror is a folder of NTFS hardlinks to the read-only game install, on the
same volume. VODKA mounts the title drive G: at the folder of the exe it runs,
so `vodka.exe run <mirror>\\game_scarlett_master.exe` sees the mirror. A file
is changed in the mirror by deleting its link and writing a new real file in
its place; a hardlinked file is never opened for writing.

Subcommands:
  build    <dst> [--skip REL] [--alias SRC_REL=DST_REL] [--link SRC_REL=DST_REL]
           hardlink every game file into <dst> (directories are real)
  state    <out.tsv> [--root DIR] [--sha REL]
           size / mtime_ns (/ SHA-256) of every file, to compare before and after
  nlink    [--root DIR]      list files whose hardlink count is not 1
  remove   <dst>             delete a mirror (refuses anything not named *mirror*)
  ttpf-variant <src> <dst> {copy,solid,corrupt} [--chunk N] [--fmt bc7|bc3]
           same-size test copy of a .ttpf: identical; one zlib chunk refilled
           with a solid magenta BCn block (re-deflated to exactly the original
           compressed length, so no table changes); or 64 bytes XORed mid-chunk
  handles  <pid> <out.tsv> [--interval S] [--seconds S]   (Windows only)
           poll a process's open disk-file handles (NtQuerySystemInformation +
           GetFinalPathNameByHandleW); one line per path, first-seen time

Stdlib only. Nothing here writes inside --game-dir.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import struct
import sys
import time
import zlib

import gta6_paths

TOOL = "mod_mirror"


# --- mirror ---------------------------------------------------------------

def _refuse_in_game(path: str, game: str) -> str:
    return gta6_paths.check_out_path(os.path.abspath(path), game)


def _link_tree(src: str, dst: str) -> int:
    n = 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        os.makedirs(os.path.join(dst, rel), exist_ok=True)
        for f in files:
            os.link(os.path.join(root, f), os.path.join(dst, rel, f))
            n += 1
    return n


def cmd_build(a) -> int:
    game = os.path.abspath(a.game_dir)
    dst = _refuse_in_game(a.dst, game)
    if os.path.splitdrive(game)[0].lower() != os.path.splitdrive(dst)[0].lower():
        sys.exit("mirror must be on the same volume as the game (hardlinks)")
    skip = {os.path.normpath(s).lower() for s in a.skip}
    n = 0
    for root, dirs, files in os.walk(game):
        rel = os.path.normpath(os.path.relpath(root, game))
        if rel != "." and any(rel.lower() == s or rel.lower().startswith(s + os.sep) for s in skip):
            dirs[:] = []
            continue
        os.makedirs(os.path.join(dst, rel), exist_ok=True)
        for f in files:
            r = os.path.normpath(os.path.join(rel, f))
            if r.lower() in skip:
                continue
            os.link(os.path.join(game, r), os.path.join(dst, r))
            n += 1
    for spec in a.alias:
        s, d = spec.split("=", 1)
        n += _link_tree(os.path.join(game, s), os.path.join(dst, d))
    for spec in a.link:
        s, d = spec.split("=", 1)
        os.makedirs(os.path.dirname(os.path.join(dst, d)), exist_ok=True)
        os.link(os.path.join(game, s), os.path.join(dst, d))
        n += 1
    print(f"linked {n} files into {dst}")
    return 0


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def cmd_state(a) -> int:
    root = os.path.abspath(a.root or a.game_dir)
    want = {os.path.normpath(s).lower() for s in a.sha}
    rows = []
    for r, ds, fs in os.walk(root):
        ds.sort()
        for f in sorted(fs):
            p = os.path.join(r, f)
            rel = os.path.relpath(p, root)
            st = os.stat(p)
            h = _sha(p) if rel.lower() in want else "-"
            rows.append(f"{rel}\t{st.st_size}\t{st.st_mtime_ns}\t{h}")
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(rows) + "\n")
    print(f"{len(rows)} files -> {a.out}")
    return 0


def cmd_nlink(a) -> int:
    root = os.path.abspath(a.root or a.game_dir)
    total, odd = 0, []
    for r, _ds, fs in os.walk(root):
        for f in fs:
            total += 1
            p = os.path.join(r, f)
            if os.stat(p).st_nlink != 1:
                odd.append(p)
    print(f"files: {total}; with hardlink count != 1: {len(odd)}")
    for p in odd[:50]:
        print("  " + p)
    return 0


def cmd_remove(a) -> int:
    dst = _refuse_in_game(a.dst, a.game_dir)
    if "mirror" not in os.path.basename(dst.rstrip("\\/")).lower():
        sys.exit("refusing: folder name must contain 'mirror'")
    shutil.rmtree(dst)  # removes directory entries; linked game files keep their data
    print("removed", dst)
    return 0


# --- .ttpf variants -------------------------------------------------------

def rds5_chunks(buf: bytes):
    """(file_offset, compressed_size, codec, uncompressed_size) per RDS5 chunk."""
    n = struct.unpack_from("<I", buf, 4)[0]
    ents = [q for q in (struct.unpack_from("<Q", buf, 0x18 + 8 * i)[0] for i in range(n)) if q]
    out = []
    for cur, nxt in zip(ents, ents[1:]):
        off = (cur & 0xFFFFFF) << 8
        pad = (cur >> 52) & 0xFFF
        upages = ((nxt >> 30) & 0x3FFFFF) - ((cur >> 30) & 0x3FFFFF)
        out.append((off, ((nxt & 0xFFFFFF) << 8) - off - pad, (cur >> 24) & 0x3F, upages * 0x1000))
    return out


def bc7_mode6_solid(r: int, g: int, b: int, a: int) -> bytes:
    """One BC7 mode-6 block: both endpoints = (r,g,b,a), all indices 0."""
    v, pos = 0, 0

    def put(val: int, bits: int) -> None:
        nonlocal v, pos
        v |= (val & ((1 << bits) - 1)) << pos
        pos += bits

    put(1 << 6, 7)
    for c in (r, g, b, a):
        put(c >> 1, 7)
        put(c >> 1, 7)
    put(r & 1, 1)
    put(r & 1, 1)
    put(0, 63)
    return v.to_bytes(16, "little")


BC3_MAGENTA = bytes([0xFF, 0xFF, 0, 0, 0, 0, 0, 0, 0x1F, 0xF8, 0x1F, 0xF8, 0, 0, 0, 0])


def exact_zlib(data: bytes, size: int) -> bytes:
    """A zlib stream of `data` that is exactly `size` bytes long.

    deflate(prefix) + sync flush, then the tail as stored blocks (5 bytes of
    header each, <= 65535 bytes), then Adler-32.
    """
    def head_of(k: int) -> bytes:
        c = zlib.compressobj(9, zlib.DEFLATED, 15)
        return c.compress(data[:k]) + c.flush(zlib.Z_SYNC_FLUSH)

    def stored_len(n: int) -> int:
        return n + 5 * max(1, -(-n // 65535))

    def stored(tail: bytes) -> bytes:
        parts = [tail[i:i + 65535] for i in range(0, len(tail), 65535)] or [b""]
        out = b""
        for i, p in enumerate(parts):
            out += bytes([1 if i == len(parts) - 1 else 0]) + struct.pack("<HH", len(p), len(p) ^ 0xFFFF) + p
        return out

    h0 = len(head_of(0))
    n = 1
    while n < len(data) and h0 + stored_len(n) + 4 < size - 64:
        n += 1
    for m in range(max(1, n - 4096), min(len(data), n + 4096) + 1):
        h = head_of(len(data) - m)
        if len(h) + stored_len(m) + 4 == size:
            out = h + stored(data[len(data) - m:]) + struct.pack(">I", zlib.adler32(data))
            assert zlib.decompress(out) == data and len(out) == size
            return out
    raise ValueError(f"cannot fit {len(data)} bytes into exactly {size}")


def make_variant(buf: bytes, mode: str, chunk: int = 0, fmt: str = "bc7") -> tuple[bytes, str]:
    buf = bytearray(buf)
    if mode == "copy":
        return bytes(buf), "copy"
    off, csize, codec, usize = rds5_chunks(buf)[chunk]
    if codec != 0x20 or buf[off] != 0x78:
        raise ValueError(f"chunk {chunk} is not zlib (codec 0x{codec:02X})")
    if mode == "solid":
        raw = zlib.decompress(bytes(buf[off:off + csize]))
        if len(raw) != usize:
            raise ValueError(f"chunk inflates to {len(raw)}, table says {usize}")
        blk = bc7_mode6_solid(255, 0, 255, 255) if fmt == "bc7" else BC3_MAGENTA
        buf[off:off + csize] = exact_zlib(blk * (usize // 16), csize)
    elif mode == "corrupt":
        mid = off + csize // 2
        for i in range(mid, mid + 64):
            buf[i] ^= 0xA5
    else:
        raise ValueError(mode)
    return bytes(buf), f"chunk {chunk}: off=0x{off:X} comp={csize} uncomp={usize} codec=0x{codec:02X} -> {mode}"


def cmd_ttpf_variant(a) -> int:
    src = gta6_paths.resolve_archive(a.src, a.game_dir, a.src)
    dst = _refuse_in_game(a.dst, a.game_dir)
    with open(src, "rb") as fh:
        data, note = make_variant(fh.read(), a.mode, a.chunk, a.fmt)
    with open(dst, "xb") as fh:  # never overwrite (a hardlink, for one)
        fh.write(data)
    print(note)
    print(f"wrote {dst} ({len(data)} bytes) sha256={hashlib.sha256(data).hexdigest()}")
    return 0


# --- handle poller (Windows) ----------------------------------------------

def cmd_handles(a) -> int:
    if os.name != "nt":
        sys.exit("handles: Windows only")
    import ctypes
    import ctypes.wintypes as wt

    ntdll = ctypes.WinDLL("ntdll")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class ENTRY(ctypes.Structure):
        _fields_ = [("Object", ctypes.c_void_p), ("UniqueProcessId", ctypes.c_size_t),
                    ("HandleValue", ctypes.c_size_t), ("GrantedAccess", wt.ULONG),
                    ("CreatorBackTraceIndex", wt.USHORT), ("ObjectTypeIndex", wt.USHORT),
                    ("HandleAttributes", wt.ULONG), ("Reserved", wt.ULONG)]

    k32.OpenProcess.restype = wt.HANDLE
    k32.GetCurrentProcess.restype = wt.HANDLE
    k32.DuplicateHandle.argtypes = [wt.HANDLE, wt.HANDLE, wt.HANDLE, ctypes.POINTER(wt.HANDLE), wt.DWORD, wt.BOOL, wt.DWORD]
    k32.GetFinalPathNameByHandleW.argtypes = [wt.HANDLE, wt.LPWSTR, wt.DWORD, wt.DWORD]
    k32.GetFileType.argtypes = [wt.HANDLE]
    k32.CloseHandle.argtypes = [wt.HANDLE]

    def snapshot(pid):
        size = 1 << 22
        while True:
            buf = ctypes.create_string_buffer(size)
            ret = wt.ULONG()
            st = ntdll.NtQuerySystemInformation(64, buf, size, ctypes.byref(ret)) & 0xFFFFFFFF
            if st == 0:
                break
            if st == 0xC0000004:
                size = max(size * 2, ret.value + 65536)
                continue
            raise OSError(hex(st))
        n = ctypes.c_size_t.from_buffer(buf).value
        return [e for e in (ENTRY * n).from_buffer(buf, 16) if e.UniqueProcessId == pid]

    hp = k32.OpenProcess(0x0040 | 0x1000, False, a.pid)  # DUP_HANDLE | QUERY_LIMITED_INFORMATION
    if not hp:
        sys.exit(f"OpenProcess failed: {ctypes.get_last_error()}")
    me = k32.GetCurrentProcess()
    seen, bad, ftype, t0 = {}, set(), None, time.time()
    with open(a.out, "w", encoding="utf-8", buffering=1) as out:
        while time.time() - t0 < a.seconds:
            try:
                ents = snapshot(a.pid)
            except OSError:
                break
            if not ents:
                break
            for e in ents:
                if ftype is not None and e.ObjectTypeIndex != ftype:
                    continue
                if e.GrantedAccess in (0x0012019F, 0x001A019F, 0x00120189, 0x00100000):
                    continue  # pipe-like access masks: GetFinalPathName can block on them
                key = (e.HandleValue, e.Object)
                if key in bad:
                    continue
                dup = wt.HANDLE()
                if not k32.DuplicateHandle(hp, e.HandleValue, me, ctypes.byref(dup), 0, False, 2):
                    bad.add(key)
                    continue
                try:
                    if k32.GetFileType(dup) != 1:  # FILE_TYPE_DISK
                        bad.add(key)
                        continue
                    b = ctypes.create_unicode_buffer(1024)
                    if k32.GetFinalPathNameByHandleW(dup, b, 1024, 0):
                        ftype = e.ObjectTypeIndex if ftype is None else ftype
                        if b.value not in seen:
                            seen[b.value] = time.time() - t0
                            out.write(f"{seen[b.value]:.1f}\t{b.value}\n")
                    else:
                        bad.add(key)
                finally:
                    k32.CloseHandle(dup)
            time.sleep(a.interval)
    print(f"{len(seen)} distinct paths -> {a.out}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    gta6_paths.add_game_dir_arg(ap)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("build", help="hardlink mirror of the game folder")
    p.add_argument("dst")
    p.add_argument("--skip", action="append", default=[], help="game-relative file or folder to leave out")
    p.add_argument("--alias", action="append", default=[], help="SRC_REL=DST_REL: link a folder again under another name")
    p.add_argument("--link", action="append", default=[], help="SRC_REL=DST_REL: link one file again under another name")
    p.set_defaults(fn=cmd_build)
    p = sp.add_parser("state", help="size/mtime(/sha256) manifest")
    p.add_argument("out")
    p.add_argument("--root", help="folder to list (default: --game-dir)")
    p.add_argument("--sha", action="append", default=[], help="relative path to hash (repeatable)")
    p.set_defaults(fn=cmd_state)
    p = sp.add_parser("nlink", help="files whose hardlink count is not 1")
    p.add_argument("--root")
    p.set_defaults(fn=cmd_nlink)
    p = sp.add_parser("remove", help="delete a mirror folder")
    p.add_argument("dst")
    p.set_defaults(fn=cmd_remove)
    p = sp.add_parser("ttpf-variant", help="same-size test copy of a .ttpf")
    p.add_argument("src", help="a .ttpf (absolute, or relative to --game-dir)")
    p.add_argument("dst")
    p.add_argument("mode", choices=["copy", "solid", "corrupt"])
    p.add_argument("--chunk", type=int, default=0)
    p.add_argument("--fmt", choices=["bc7", "bc3"], default="bc7")
    p.set_defaults(fn=cmd_ttpf_variant)
    p = sp.add_parser("handles", help="poll a process's open file handles (Windows)")
    p.add_argument("pid", type=int)
    p.add_argument("out")
    p.add_argument("--interval", type=float, default=0.25)
    p.add_argument("--seconds", type=float, default=600)
    p.set_defaults(fn=cmd_handles)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
