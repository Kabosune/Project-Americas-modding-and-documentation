"""List GTA VI story save containers kept by larp's XGameSave HLE and decode the
plain (unencrypted) header fields: slot, display name (the mission the save was
made in/after), autosave flag, completion percent, timestamp, progress bytes.

Layout on disk (larp `crates/larp-hle/src/modules/xgamesave.rs`):
  <saves-root>/<provider>/<user>/<container~hash>/v<N>/{manifest,0,1}
Container names are `SARC0000`..`SARC0015`; blob 0 = "Save Game Data",
blob 1 = "Save Game Header" (names from the manifest).

Only the header is decoded. The save body after blob-0 offset 0x170 is
encrypted/compressed and is NOT touched. Read-only: never writes anywhere.
See docs/mission-replay/mechanism.md section 3.
"""
import argparse
import datetime as dt
import glob
import os
import struct
import sys

DEFAULT_SAVES = r'D:\Games\Larp\data'


def current_version(container_dir):
    best = None
    for d in os.listdir(container_dir):
        if d.startswith('v') and d[1:].isdigit() and os.path.isdir(os.path.join(container_dir, d)):
            n = int(d[1:])
            if best is None or n > best[0]:
                best = (n, os.path.join(container_dir, d))
    return best


def parse_data_header(b):
    """Blob 0 ("Save Game Data") header, first 0x170 bytes."""
    if len(b) < 0x170 or b[:4] != b'ASAV':
        return None
    u32 = lambda o: struct.unpack_from('<I', b, o)[0]  # noqa: E731
    return {
        'magic': 'ASAV',
        'hdr_words': (u32(0x04), u32(0x08), u32(0x0C)),
        'hdr_alloc': u32(0x10),
        'hdr_size': u32(0x14),
        'field_18': u32(0x18),
        'field_1c': u32(0x1C),
        'time': u32(0x20),
        'name': b[0x28:0x128].decode('utf-16le', 'replace').split('\0')[0],
        'container': b[0x128:0x150].split(b'\0')[0].decode('ascii', 'replace'),
        'autosave': b[0x152],
        'progress': b[0x154:0x158].hex(),
        'completion': struct.unpack_from('<f', b, 0x158)[0],
        'slot': u32(0x15C),
        'field_160': u32(0x160),
        'blob_size': u32(0x168),
    }


def parse_header_blob(b):
    """Blob 1 ("Save Game Header"), 296 bytes."""
    if len(b) < 0x28:
        return None
    return {
        'version': struct.unpack_from('<I', b, 0)[0],
        'data_size': struct.unpack_from('<I', b, 4)[0],
        'raw_08': b[8:0x10].hex(),
        'time': struct.unpack_from('<I', b, 0x10)[0],
        'progress': b[0x18:0x1C].hex(),
        'name': b[0x24:].decode('utf-16le', 'replace').split('\0')[0],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--saves-root', default=os.environ.get('LARP_DATA_DIR', DEFAULT_SAVES),
                    help=f'larp data dir or any folder below it (default: env LARP_DATA_DIR, else {DEFAULT_SAVES})')
    ap.add_argument('--all', action='store_true', help='also list backup folders (every SARC* found below the root)')
    a = ap.parse_args()
    root = a.saves_root
    if not os.path.isdir(root):
        print(f'not a directory: {root}', file=sys.stderr)
        return 1
    pattern = os.path.join(root, '**', 'SARC*~*')
    dirs = sorted(d for d in glob.glob(pattern, recursive=True) if os.path.isdir(d))
    if not a.all:
        dirs = [d for d in dirs if os.sep + 'saves' + os.sep in d]
    rows = 0
    mismatches = 0
    print('folder | container v | slot | auto | completion | progress | time (UTC) | name')
    for d in dirs:
        cv = current_version(d)
        if not cv:
            continue
        p0, p1 = os.path.join(cv[1], '0'), os.path.join(cv[1], '1')
        if not os.path.isfile(p0):
            continue
        with open(p0, 'rb') as f:
            h0 = parse_data_header(f.read(0x170))
        h1 = None
        if os.path.isfile(p1):
            with open(p1, 'rb') as f:
                h1 = parse_header_blob(f.read())
        if not h0:
            continue
        rows += 1
        if h1 and (h1['name'] != h0['name'] or h1['time'] != h0['time'] or h1['progress'] != h0['progress']
                   or h1['data_size'] != os.path.getsize(p0)):
            mismatches += 1
        rel = os.path.relpath(d, root)
        top = rel.split(os.sep)[0]
        t = dt.datetime.fromtimestamp(h0['time'], dt.timezone.utc).strftime('%Y-%m-%d %H:%M')
        print(f"{top} | {h0['container']} v{cv[0]} | {h0['slot']:2d} | {h0['autosave']} | "
              f"{h0['completion']:6.2f} | {h0['progress']} | {t} | {h0['name']}")
    print(f'containers: {rows}; blob-1 header disagreeing with blob 0 (name/time/progress/size): {mismatches}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
