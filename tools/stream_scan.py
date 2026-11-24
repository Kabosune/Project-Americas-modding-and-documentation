#!/usr/bin/env python3
"""Bounded-memory, bytes-like access to large archives (levels.rpf 76 GB, audio.rpf 28 GB).

`FileView(f, end)` exposes the byte range [0, end) of an open binary file with absolute
offsets and the read-only subset of the `bytes` API that the signature scanners in
tools/ use: `len()`, `view[i]`, `view[a:b]`, `view.find(sub, start, end)` and
`view.unpack_from(fmt, off)`. Semantics match `f.read(end)` exactly (slices are clamped
to `end`, negative indices count from `end`), but only one bounded window is held in
memory, so scanner code written against `bytes` can run unchanged on a whole archive.

`find()` walks the window chunk by chunk and keeps `len(sub) - 1` bytes of overlap, so a
signature that straddles a chunk border is found exactly once.

`inflate(view, off, max_in)` feeds a zlib stream to `decompressobj` in small pieces
instead of slicing `max_in` bytes up front. The output, the `eof` flag and any
`zlib.error` are the same as `decompressobj().decompress(view[off:off + max_in])`.

Run `python tools/stream_scan.py selftest` to check border handling on synthetic data.
"""

import argparse
import io
import os
import random
import struct
import sys
import zlib

CHUNK = 16 * 1024 * 1024      # bytes searched per scan-window step (find)
SIDE = 1024 * 1024            # side-window size for random reads outside the scan window
BACKOFF = 64 * 1024           # bytes kept before a requested offset on a side-window reload
INFLATE_PIECE = 64 * 1024     # compressed bytes fed to zlib per step


class FileView:
    """Read-only, bytes-like view of [0, end) of an open binary file (absolute offsets)."""

    def __init__(self, f, end=None, chunk=CHUNK, backoff=BACKOFF, side=SIDE):
        if end is None:
            f.seek(0, os.SEEK_END)
            end = f.tell()
        self.f = f
        self.end = int(end)
        self.chunk = max(1, int(chunk))
        self.backoff = max(0, int(backoff))
        self.side = max(1, min(int(side), self.chunk))
        self._buf = b""         # scan window, moved only by find()
        self._start = 0
        self._sbuf = b""        # side window for header/payload reads around a hit
        self._sstart = 0
        self.bytes_read = 0     # total bytes pulled from disk (for stats)

    @classmethod
    def open_path(cls, path, max_bytes=0, **kw):
        """Open `path` and return a view of its first `max_bytes` (0 = whole file), like f.read(max_bytes)."""
        f = open(path, "rb")
        size = os.fstat(f.fileno()).st_size
        end = min(size, max_bytes) if max_bytes and max_bytes > 0 else size
        return cls(f, end, **kw)

    def close(self):
        self._buf = self._sbuf = b""
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __len__(self):
        return self.end

    # -- window management --------------------------------------------------------
    def _load(self, start, need_end):
        """Load a window that covers [start, need_end) (clamped to self.end)."""
        start = max(0, start)
        stop = min(self.end, max(need_end, start + self.chunk))
        self.f.seek(start)
        self._buf = self.f.read(stop - start)
        self._start = start
        self.bytes_read += len(self._buf)

    def _get(self, a, b):
        """Return (buffer, rel) with buffer[rel:rel + (b - a)] == file[a:b].

        Served from the scan window when possible, else from a small side window, so a
        read far from the current hit (e.g. a format chunk 5 MiB ahead) never evicts the
        scan window and the next find() does not have to reload it.
        """
        s = self._start
        if s <= a and b <= s + len(self._buf):
            return self._buf, a - s
        s = self._sstart
        if s <= a and b <= s + len(self._sbuf):
            return self._sbuf, a - s
        start = a - self.backoff if a - self.backoff >= 0 else 0
        stop = min(self.end, max(b, start + self.side))
        self.f.seek(start)
        self._sbuf = self.f.read(stop - start)
        self._sstart = start
        self.bytes_read += len(self._sbuf)
        return self._sbuf, a - start

    # -- bytes API ----------------------------------------------------------------
    def __getitem__(self, key):
        if isinstance(key, slice):
            a, b, step = key.indices(self.end)
            if step != 1:
                raise ValueError("FileView only supports step-1 slices")
            if b <= a:
                return b""
            if b - a > self.chunk:
                # Large one-off read: do not disturb the scan window.
                self.f.seek(a)
                data = self.f.read(b - a)
                self.bytes_read += len(data)
                return data
            buf, r = self._get(a, b)
            return buf[r : r + (b - a)]
        i = key.__index__()
        if i < 0:
            i += self.end
        if not 0 <= i < self.end:
            raise IndexError("FileView index out of range")
        buf, r = self._get(i, i + 1)
        return buf[r]

    def find(self, sub, start=0, end=None):
        """Same result as bytes.find(sub, start, end) over [0, self.end)."""
        a, b, _ = slice(start, end).indices(self.end)
        n = len(sub)
        if n == 0:
            return a if a <= b else -1
        cur = a
        while cur + n <= b:
            s = self._start
            if cur < s or cur + n > s + len(self._buf):
                self._load(cur, min(b, cur + self.chunk + n - 1))
                s = self._start
            lim = min(b, s + len(self._buf))
            i = self._buf.find(sub, cur - s, lim - s)
            if i != -1:
                return s + i
            if lim >= b:
                return -1
            # Positions [cur, lim - n] were fully searched; the next window starts right
            # after them, so only the n - 1 overlap bytes are looked at twice.
            cur = lim - n + 1
        return -1

    def unpack_from(self, fmt, off=0):
        n = struct.calcsize(fmt)
        if off < 0 or off + n > self.end:
            raise struct.error(f"unpack_from requires a buffer of at least {n} bytes at offset {off}")
        buf, r = self._get(off, off + n)
        return struct.unpack_from(fmt, buf, r)

    def copy_to(self, out_f, off, n, piece=CHUNK):
        """Stream view[off:off + n] into out_f without holding it in memory; return bytes copied."""
        a, b, _ = slice(off, off + n).indices(self.end)
        done = 0
        while a < b:
            k = min(piece, b - a)
            self.f.seek(a)
            data = self.f.read(k)
            self.bytes_read += len(data)
            if not data:
                break
            out_f.write(data)
            a += len(data)
            done += len(data)
        return done


def inflate(data, off, max_in, wbits=zlib.MAX_WBITS, piece=INFLATE_PIECE):
    """Decompress a zlib stream at data[off:off + max_in] incrementally.

    Returns (output, eof, consumed). `output` and `eof` equal those of
    `d = zlib.decompressobj(wbits); d.decompress(data[off:off + max_in])`, and a
    `zlib.error` is raised in the same cases. `consumed` is the number of input bytes
    used up to the end of the stream (`max_in` clamped to len(data) if no end was seen).
    `data` may be `bytes` or a `FileView`.
    """
    a, b, _ = slice(off, off + max_in).indices(len(data))
    d = zlib.decompressobj(wbits)
    parts = []
    pos = a
    while pos < b and not d.eof:
        k = min(piece, b - pos)
        parts.append(d.decompress(data[pos : pos + k]))
        pos += k
    consumed = (pos - a) - len(d.unused_data)
    return b"".join(parts), d.eof, consumed


def peak_memory_bytes():
    """Peak resident memory of this process in bytes, or None if unavailable (stdlib only)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
            return int(pmc.PeakWorkingSetSize)
        return None
    try:
        import resource

        kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(kb) * (1 if sys.platform == "darwin" else 1024)
    except Exception:
        return None


# ---------------------------------------------------------------------------------
# CLI: selftest (synthetic data only) and peak (run another tool, report peak memory)
# ---------------------------------------------------------------------------------

def _selftest(seed: int, rounds: int) -> int:
    rng = random.Random(seed)
    fails = 0
    checks = 0
    sigs = [b"\x78\xda", b"ADAT", b"KB2", b"\xe7\xdc\x0d\x00"]
    for r in range(rounds):
        chunk = rng.choice([1, 2, 3, 5, 7, 16, 64, 257])
        size = rng.randint(0, 3000)
        blob = bytearray(rng.getrandbits(8) for _ in range(size))
        sig = rng.choice(sigs)
        # Plant signatures right on and around chunk borders.
        for k in range(rng.randint(0, 40)):
            p = rng.choice([rng.randint(0, max(0, size)), (rng.randint(1, 50) * chunk) - rng.randint(0, len(sig))])
            if 0 <= p <= size - len(sig):
                blob[p : p + len(sig)] = sig
        blob = bytes(blob)
        end = rng.choice([size, rng.randint(0, size)]) if size else 0
        ref = blob[:end]
        v = FileView(io.BytesIO(blob), end, chunk=chunk, backoff=rng.choice([0, 1, 4, 64]),
                     side=rng.choice([1, 3, chunk]))
        # All hits by repeated find (stepping by 1 and by len(sig)).
        for step in (1, len(sig)):
            want, got = [], []
            p = 0
            while (i := ref.find(sig, p)) != -1:
                want.append(i)
                p = i + step
            p = 0
            while (i := v.find(sig, p)) != -1:
                got.append(i)
                p = i + step
                # Interleave reads around and far from the hit, as the tools do.
                for lo, hi in ((max(0, i - 3), i + 9), (i + rng.randint(0, 600), i + rng.randint(0, 900))):
                    checks += 1
                    if v[lo:hi] != ref[lo:hi]:
                        fails += 1
                        print(f"  FAIL interleaved slice round={r} [{lo}:{hi}]")
            checks += 1
            if want != got:
                fails += 1
                print(f"  FAIL find round={r} chunk={chunk} end={end} step={step}: {want[:5]} vs {got[:5]}")
        # Random slices / indices / bounded finds / unpack.
        for _ in range(20):
            a = rng.randint(-10, end + 10)
            b = rng.randint(-10, end + 10)
            checks += 1
            if ref[a:b] != v[a:b]:
                fails += 1
                print(f"  FAIL slice round={r} [{a}:{b}]")
            s = rng.randint(-5, end + 5)
            e = rng.choice([None, rng.randint(-5, end + 5)])
            checks += 1
            if ref.find(sig, s, e) != v.find(sig, s, e):
                fails += 1
                print(f"  FAIL find({s},{e}) round={r}")
            if end:
                i = rng.randint(-end, end - 1)
                checks += 1
                if ref[i] != v[i]:
                    fails += 1
                    print(f"  FAIL index round={r} [{i}]")
            if end >= 8:
                o = rng.randint(0, end - 8)
                checks += 1
                if struct.unpack_from("<Q", ref, o) != v.unpack_from("<Q", o):
                    fails += 1
                    print(f"  FAIL unpack round={r} @{o}")
    # inflate() vs one-shot decompressobj on valid, truncated and corrupt streams.
    for r in range(max(1, rounds // 10)):
        payload = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 5000))) * rng.randint(1, 4)
        comp = zlib.compress(payload)
        tail = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 300)))
        blob = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 100))) + comp + tail
        off = blob.find(comp)
        variants = [blob]
        if comp:
            cut = bytearray(blob)
            cut[off + rng.randint(2, len(comp) - 1)] ^= 0xFF
            variants.append(bytes(cut))
        for data in variants:
            for max_in in (len(comp) // 2, len(comp), len(comp) + 50, 10**6):
                d = zlib.decompressobj()
                try:
                    want = (d.decompress(data[off : off + max_in]), d.eof)
                except zlib.error:
                    want = "error"
                try:
                    out, eof, _ = inflate(FileView(io.BytesIO(data), len(data), chunk=97), off, max_in, piece=rng.choice([1, 13, 4096]))
                    got = (out, eof)
                except zlib.error:
                    got = "error"
                checks += 1
                if want != got:
                    fails += 1
                    print(f"  FAIL inflate round={r} max_in={max_in}")
    print(f"stream_scan selftest: {checks - fails}/{checks} checks passed (seed={seed}, rounds={rounds})")
    return 0 if fails == 0 else 1


def _peak(argv, chunk: int = 0, use_tracemalloc: bool = False) -> int:
    """Run `tools/<script>.py args...` in this process and print peak memory to stderr.

    chunk > 0 overrides the FileView window size (e.g. a tiny odd size to force many
    chunk borders, for old-vs-new equivalence runs on real archives). tracemalloc is
    opt-in because it slows allocation-heavy code (e.g. ytd_scan deswizzling) a lot.
    """
    import runpy
    import tracemalloc

    if not argv:
        print("peak: give a script path and its arguments", file=sys.stderr)
        return 2
    script = argv[0]
    sys.argv = list(argv)
    sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
    if chunk > 0:
        # Tools do `import stream_scan`, which is a different module object than this __main__.
        import importlib

        mod = importlib.import_module("stream_scan")
        mod.FileView.__init__.__defaults__ = (None, chunk, min(mod.BACKOFF, chunk), min(mod.SIDE, chunk))
    if use_tracemalloc:
        tracemalloc.start()
    rc = 0
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        tm = ""
        if use_tracemalloc:
            tm = f"tracemalloc_peak={tracemalloc.get_traced_memory()[1] / 1024**2:.1f} MiB  "
            tracemalloc.stop()
        ws = peak_memory_bytes()
        ws_s = f"{ws / 1024**2:.1f} MiB" if ws is not None else "n/a"
        print(f"[peak] {tm}process_peak_working_set={ws_s}", file=sys.stderr)
    return rc


def main():
    ap = argparse.ArgumentParser(description="Bounded-memory archive view helpers (library); selftest and peak-memory runner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_t = sub.add_parser("selftest", help="Check FileView.find/slices/inflate against bytes on synthetic data (no game needed)")
    p_t.add_argument("--seed", type=int, default=1234)
    p_t.add_argument("--rounds", type=int, default=400)
    p_p = sub.add_parser("peak", help="Run a tool script in-process and print its peak memory to stderr")
    p_p.add_argument("--tracemalloc", action="store_true", help="Also report the tracemalloc peak (slow)")
    p_p.add_argument("--chunk", type=int, default=0, help="Override the FileView window size in bytes (0 = default)")
    p_p.add_argument("script_args", nargs=argparse.REMAINDER, help="tools/<x>.py followed by its arguments")
    args = ap.parse_args()
    if args.cmd == "selftest":
        return _selftest(args.seed, args.rounds)
    return _peak(args.script_args, args.chunk, args.tracemalloc)


if __name__ == "__main__":
    sys.exit(main())
