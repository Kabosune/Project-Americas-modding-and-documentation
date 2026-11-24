#!/usr/bin/env python3
"""Inspect and export RAGE AWC (ADAT v1) audio containers in GTA VI audio.rpf.

Supports all observed GTA VI AWC flag variants:
  - 0xFF02 : Compact single-channel bank (no chunk_indices, no 0x20 extra table)
  - 0xFF21 : Tag-indexed single-channel bank (chunk_indices + 0x20 extra table)
  - 0xFF25 : Multichannel/streaming container (chunk_indices + 0x20 table + 0x48 streamformat)
  - 0xFF61 : Tag-indexed bank with 0x40 resident-size prefix + chunk_indices + 0x20 extra table

Supports both observed codecs:
  - Codec 5  (0x05) : Xbox XMA2 (2048-byte packets, 512-sample frames) -> RIFF/WAVE XMA2 (0x0166)
  - Codec 11 (0x0B) : Opus (uint16-length-prefixed packets in 2048-byte pages) -> Ogg Opus (.opus)
"""

import argparse
import os
import struct
from collections import Counter

import gta6_paths
import stream_scan

TOOL = "awc_inspect"


TAG_NAMES = {
    0x36: "peak",
    0x48: "streamformat",
    0x55: "data",
    0x5A: "granulargrains",
    0x5C: "animation_rsc8",
    0x76: "format",
    0xA3: "seektable",
    0xB2: "loudness",
    0xBD: "markers",
    0xD9: "granularloops",
}

CODEC_NAMES = {
    0: "PCM",
    1: "PCM_BE",
    4: "IMA_ADPCM",
    5: "XMA2",
    7: "VORBIS",
    8: "ATRAC9",
    11: "OPUS",
}


def parse_format_0x76(raw: bytes) -> dict:
    """Parse the 32-byte single-channel format chunk (tag 0x76)."""
    (
        samples,
        loop_point,
        sample_rate,
        headroom,
        play_end,
        play_begin,
        play_end_subframes,
        loop_begin,
        loop_end,
        peak_or_crc,
        codec,
        channels,
        reserved,
    ) = struct.unpack_from("<IiHhIHHHiHBBH", raw, 0)
    return {
        "samples": samples,
        "loop_point": loop_point,
        "sample_rate": sample_rate,
        "headroom_cb": headroom,
        "play_end": play_end,
        "play_begin": play_begin,
        "play_end_subframes": play_end_subframes,
        "loop_begin": loop_begin,
        "loop_end": loop_end,
        "peak_or_crc": peak_or_crc,
        "codec": codec,
        "codec_name": CODEC_NAMES.get(codec, f"UNK_{codec}"),
        "channels": channels,
        "reserved": reserved,
    }


def parse_streamformat_0x48(raw: bytes) -> dict:
    """Parse the multichannel/streaming format chunk (tag 0x48)."""
    block_count, block_size, channel_entry_count = struct.unpack_from("<III", raw, 0)
    entries = []
    for i in range(channel_entry_count):
        off = 12 + i * 16
        if off + 16 > len(raw):
            break
        stream_id, samples, headroom, sr, codec, channels, unk = struct.unpack_from("<IIhHBBH", raw, off)
        entries.append(
            {
                "stream_id": stream_id,
                "samples": samples,
                "headroom_cb": headroom,
                "sample_rate": sr,
                "codec": codec,
                "codec_name": CODEC_NAMES.get(codec, f"UNK_{codec}"),
                "channels": channels,
                "unk": unk,
            }
        )
    return {
        "block_count": block_count,
        "block_size": block_size,
        "channel_entries": entries,
    }


def _unpack_from(fmt: str, data, off: int):
    """struct.unpack_from for bytes-like buffers and stream_scan.FileView alike."""
    if isinstance(data, stream_scan.FileView):
        return data.unpack_from(fmt, off)
    return struct.unpack_from(fmt, data, off)


def parse_awc_header(data: bytes, base: int):
    """Parse an AWC (ADAT v1) header starting at data[base:].

    `data` is `bytes` or a `stream_scan.FileView` (absolute offsets, bounded memory);
    either way nothing at or past len(data) is used.
    """
    if base + 16 > len(data) or data[base : base + 4] != b"ADAT":
        return None
    _, vf, scnt, hsz = _unpack_from("<4sIII", data, base)
    ver = vf & 0xFFFF
    flags = (vf >> 16) & 0xFFFF
    if ver != 1 or scnt == 0 or scnt > 65535 or hsz < 16 or base + hsz > len(data):
        return None

    cur = base + 16
    resident_size = None
    chunk_indices = None
    extra_header = None
    extra_hashes = None

    if flags & 0x40:
        if cur + 4 > base + hsz:
            return None
        resident_size = _unpack_from("<I", data, cur)[0]
        cur += 4

    if flags & 0x01:
        if cur + scnt * 2 > base + hsz:
            return None
        chunk_indices = _unpack_from(f"<{scnt}H", data, cur)
        cur += scnt * 2

    if flags & 0x20:
        if cur + 4 + scnt * 4 > base + hsz:
            return None
        extra_header = _unpack_from("<I", data, cur)[0]
        cur += 4
        extra_hashes = _unpack_from(f"<{scnt}I", data, cur)
        cur += scnt * 4

    if cur + scnt * 4 > base + hsz:
        return None
    stream_info = _unpack_from(f"<{scnt}I", data, cur)
    cur += scnt * 4

    total_chunks = sum((x >> 29) for x in stream_info)
    if (cur - base) + total_chunks * 8 != hsz:
        return None

    streams = []
    c_idx = 0
    for s in range(scnt):
        nc = stream_info[s] >> 29
        stream_id = stream_info[s] & 0x1FFFFFFF
        chunks = {}
        for _ in range(nc):
            q = _unpack_from("<Q", data, cur + c_idx * 8)[0]
            c_idx += 1
            tag = (q >> 56) & 0xFF
            sz = (q >> 28) & 0x0FFFFFFF
            off = q & 0x0FFFFFFF
            chunks[tag] = (off, sz)

        sinfo = {
            "index": s,
            "stream_id": stream_id,
            "extra_hash": extra_hashes[s] if extra_hashes is not None else None,
            "chunks": chunks,
            "format": None,
            "streamformat": None,
        }
        if 0x76 in chunks:
            fo, fs = chunks[0x76]
            if fs >= 32 and base + fo + 32 <= len(data):
                sinfo["format"] = parse_format_0x76(data[base + fo : base + fo + 32])
        if 0x48 in chunks:
            fo, fs = chunks[0x48]
            if fs >= 12 and base + fo + fs <= len(data):
                sinfo["streamformat"] = parse_streamformat_0x48(data[base + fo : base + fo + fs])

        streams.append(sinfo)

    return {
        "offset": base,
        "version": ver,
        "flags": flags,
        "header_size": hsz,
        "resident_size": resident_size,
        "extra_header": extra_header,
        "chunk_indices": chunk_indices,
        "streams": streams,
    }


def build_riff_xma2(xma_data: bytes, fmt: dict, seek_entries: list) -> bytes:
    """Build a valid RIFF/WAVE XMA2 file (fmt 0x0166 XMA2WAVEFORMATEX + seek + data)."""
    block_size = 2048
    block_count = len(xma_data) // block_size
    if block_count == 0:
        raise ValueError("XMA2 payload smaller than one 2048-byte packet")

    channels = max(1, fmt["channels"])
    sample_rate = fmt["sample_rate"]
    samples = fmt["samples"]
    play_begin = fmt["play_begin"]
    play_length = fmt["play_end"] if fmt["play_end"] > 0 else samples
    loop_begin = fmt["loop_begin"] if fmt["loop_point"] >= 0 else 0
    loop_length = (
        max(0, fmt["loop_end"] - fmt["loop_begin"])
        if fmt["loop_point"] >= 0 and fmt["loop_end"] > fmt["loop_begin"]
        else 0
    )
    loop_count = 255 if fmt["loop_point"] >= 0 else 0

    # Microsoft XMA2 RIFF 'seek' chunk holds big-endian cumulative sample count at the END of each block
    if len(seek_entries) == block_count:
        end_samples = list(seek_entries[1:]) + [samples]
    elif len(seek_entries) == block_count + 1:
        end_samples = list(seek_entries[1:])
    else:
        # Compute directly from big-endian XMA2 packet headers (top 6 bits = FrameCount, 512 samples/frame)
        end_samples = []
        cum = 0
        for i in range(block_count):
            hdr = struct.unpack_from(">I", xma_data, i * block_size)[0]
            cum += ((hdr >> 26) & 0x3F) * 512
            end_samples.append(cum)
        if end_samples and samples < end_samples[-1]:
            samples = end_samples[-1]

    samples_encoded = end_samples[-1] if end_samples else samples
    duration_s = samples_encoded / sample_rate if sample_rate else 1.0
    avg_bytes_per_sec = max(1, int(len(xma_data) / duration_s))
    block_align = channels * 2
    num_streams = (channels + 1) // 2
    channel_mask = 0x00000004 if channels == 1 else (0x00000003 if channels == 2 else (1 << channels) - 1)

    # 52-byte XMA2WAVEFORMATEX (18-byte WAVEFORMATEX + 34-byte XMA2 extension)
    fmt_body = struct.pack(
        "<HHIIHHHHIIIIIIIBBH",
        0x0166,           # wFormatTag = WAVE_FORMAT_XMA2
        channels,         # nChannels
        sample_rate,      # nSamplesPerSec
        avg_bytes_per_sec,# nAvgBytesPerSec
        block_align,      # nBlockAlign
        16,               # wBitsPerSample
        34,               # cbSize
        num_streams,      # NumStreams
        channel_mask,     # ChannelMask
        samples_encoded,  # SamplesEncoded
        block_size,       # BytesPerBlock
        play_begin,       # PlayBegin
        play_length,      # PlayLength
        loop_begin,       # LoopBegin
        loop_length,      # LoopLength
        loop_count,       # LoopCount
        4,                # EncoderVersion (XMA2 v4)
        block_count,      # BlockCount
    )
    seek_body = struct.pack(f">{len(end_samples)}I", *end_samples)

    fmt_chunk = b"fmt " + struct.pack("<I", len(fmt_body)) + fmt_body
    seek_chunk = b"seek" + struct.pack("<I", len(seek_body)) + seek_body
    data_chunk = b"data" + struct.pack("<I", len(xma_data)) + xma_data
    riff_body = b"WAVE" + fmt_chunk + seek_chunk + data_chunk
    return b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body


def _ogg_crc32(data: bytes) -> int:
    """Standard Ogg CRC-32 (polynomial 0x04C11DB7, MSB-first, init 0, no final XOR)."""
    crc = 0
    for b in data:
        crc ^= b << 24
        for _ in range(8):
            if crc & 0x80000000:
                crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF
            else:
                crc = (crc << 1) & 0xFFFFFFFF
    return crc


def _ogg_page(header_type: int, granule_pos: int, serial: int, seq: int, packets: list) -> bytes:
    """Build a single OggS page containing one or more packets."""
    lacing = bytearray()
    body = bytearray()
    for pkt in packets:
        rem = len(pkt)
        while rem >= 255:
            lacing.append(255)
            rem -= 255
        lacing.append(rem)
        body.extend(pkt)
    hdr = struct.pack(
        "<4sBBqIIIB",
        b"OggS",
        0,
        header_type,
        granule_pos,
        serial,
        seq,
        0,
        len(lacing),
    )
    page = bytearray(hdr) + lacing + body
    crc = _ogg_crc32(page)
    struct.pack_into("<I", page, 22, crc)
    return bytes(page)


def build_ogg_opus(raw_data: bytes, fmt: dict, serial: int = 0x52414745) -> bytes:
    """Unpack length-prefixed Opus packets from 2048-byte AWC pages into a standard Ogg Opus file."""
    channels = max(1, fmt["channels"])
    input_sr = fmt["sample_rate"]
    pre_skip = 312  # standard Opus encoder delay at 48 kHz

    opus_head = struct.pack("<8sBBHIhB", b"OpusHead", 1, channels, pre_skip, input_sr, 0, 0)
    vendor = b"gta6-modding awc_inspect"
    opus_tags = struct.pack("<8sI", b"OpusTags", len(vendor)) + vendor + struct.pack("<I", 0)

    packets = []
    n_pages = len(raw_data) // 2048
    for blk in range(n_pages):
        bdata = raw_data[blk * 2048 : (blk + 1) * 2048]
        p = 0
        while p + 2 <= 2048:
            plen = struct.unpack_from("<H", bdata, p)[0]
            if plen == 0 or p + 2 + plen > 2048:
                break
            packets.append(bdata[p + 2 : p + 2 + plen])
            p += 2 + plen

    out = bytearray()
    out.extend(_ogg_page(0x02, 0, serial, 0, [opus_head]))  # BOS
    out.extend(_ogg_page(0x00, 0, serial, 1, [opus_tags]))

    # Pack up to 25 Opus frames per Ogg page (20ms = 960 samples at 48 kHz)
    granule = 0
    seq = 2
    batch_size = 25
    for i in range(0, len(packets), batch_size):
        batch = packets[i : i + batch_size]
        granule += len(batch) * 960
        is_last = i + batch_size >= len(packets)
        out.extend(_ogg_page(0x04 if is_last else 0x00, granule, serial, seq, batch))
        seq += 1
    return bytes(out)


def _fix_fmt_pack():
    """Sanity check that XMA2WAVEFORMATEX packs to exactly 52 bytes."""
    sz = struct.calcsize("<HHIIHHHHIIIII IBBH".replace(" ", ""))
    assert sz == 52, f"Expected 52-byte XMA2WAVEFORMATEX, got {sz}"


def inspect_awc_at_file(f, abs_off: int, args, exported: Counter):
    """Read and parse a complete AWC container directly from an open file handle."""
    f.seek(abs_off)
    hdr = f.read(16)
    if len(hdr) < 16 or hdr[:4] != b"ADAT":
        return None
    _, vf, scnt, hsz = struct.unpack("<4sIII", hdr)
    if (vf & 0xFFFF) != 1 or scnt == 0 or scnt > 65535 or hsz < 16:
        return None
    # Largest header parse_awc_header can accept: 16 + 4 + 2s + 4 + 4s + 4s table bytes plus
    # at most 7 chunk descriptors (8 B) per stream. Anything bigger is rejected there anyway,
    # so skip it here instead of reading a garbage-sized header into memory.
    if hsz > 24 + 66 * scnt:
        return None
    f.seek(abs_off)
    hbuf = f.read(hsz)
    awc = parse_awc_header(hbuf, 0)
    if awc is None:
        return None
    awc["offset"] = abs_off

    # Hydrate format / streamformat chunks that live after header_size
    for st in awc["streams"]:
        if st["format"] is None and 0x76 in st["chunks"]:
            fo, fs = st["chunks"][0x76]
            if fs >= 32:
                f.seek(abs_off + fo)
                st["format"] = parse_format_0x76(f.read(32))
        if st["streamformat"] is None and 0x48 in st["chunks"]:
            fo, fs = st["chunks"][0x48]
            if fs >= 12:
                f.seek(abs_off + fo)
                st["streamformat"] = parse_streamformat_0x48(f.read(fs))

        # Optional exports
        if 0x55 in st["chunks"]:
            do, ds = st["chunks"][0x55]
            if args.export_xma2 and st["format"] and st["format"]["codec"] == 5:
                if args.export_limit <= 0 or exported["xma2"] < args.export_limit:
                    f.seek(abs_off + do)
                    xma_bytes = f.read(ds)
                    seek_entries = []
                    if 0xA3 in st["chunks"]:
                        so, ss = st["chunks"][0xA3]
                        f.seek(abs_off + so)
                        seek_entries = list(struct.unpack(f"<{ss // 4}I", f.read(ss)))
                    wav_bytes = build_riff_xma2(xma_bytes, st["format"], seek_entries)
                    out_name = (
                        f"awc_{abs_off:09X}_s{st['index']:03d}_{st['stream_id']:08X}"
                        f"_{st['format']['sample_rate']}hz.xma2.wav"
                    )
                    with open(os.path.join(args.export_xma2, out_name), "wb") as wf:
                        wf.write(wav_bytes)
                    exported["xma2"] += 1

            if args.export_opus and st["format"] and st["format"]["codec"] == 11:
                if args.export_limit <= 0 or exported["opus"] < args.export_limit:
                    f.seek(abs_off + do)
                    raw_opus = f.read(ds)
                    ogg_bytes = build_ogg_opus(raw_opus, st["format"], serial=st["stream_id"] or 0x52414745)
                    out_name = (
                        f"awc_{abs_off:09X}_s{st['index']:03d}_{st['stream_id']:08X}"
                        f"_{st['format']['sample_rate']}hz.opus"
                    )
                    with open(os.path.join(args.export_opus, out_name), "wb") as wf:
                        wf.write(ogg_bytes)
                    exported["opus"] += 1

            if args.export_raw:
                if args.export_limit <= 0 or exported["raw"] < args.export_limit:
                    f.seek(abs_off + do)
                    cname = st["format"]["codec_name"].lower() if st["format"] else "stream"
                    out_name = f"awc_{abs_off:09X}_s{st['index']:03d}_{st['stream_id']:08X}.{cname}.bin"
                    with open(os.path.join(args.export_raw, out_name), "wb") as wf:
                        wf.write(f.read(ds))
                    exported["raw"] += 1

    return awc


def print_awc(idx_num: int, awc: dict):
    extra = f"  res_sz=0x{awc['resident_size']:X}" if awc["resident_size"] is not None else ""
    print(
        f"[AWC #{idx_num:4d}] @ 0x{awc['offset']:09X}  flags=0x{awc['flags']:04X}  "
        f"streams={len(awc['streams'])}  hsz=0x{awc['header_size']:X}{extra}"
    )
    for st in awc["streams"][:5]:
        tags_str = ",".join(f"0x{t:02X}({TAG_NAMES.get(t, '?')})" for t in sorted(st["chunks"]))
        if st["format"]:
            fm = st["format"]
            dur = fm["samples"] / fm["sample_rate"] if fm["sample_rate"] else 0.0
            dsz = st["chunks"].get(0x55, (0, 0))[1]
            print(
                f"    stream[{st['index']:3d}] id=0x{st['stream_id']:08X}  {fm['codec_name']:4s} "
                f"{fm['channels']}ch {fm['sample_rate']:5d}Hz  {fm['samples']:7d} samp ({dur:5.2f}s)  "
                f"data={dsz:7d}B  tags=[{tags_str}]"
            )
        elif st["streamformat"]:
            sf = st["streamformat"]
            dsz = st["chunks"].get(0x55, (0, 0))[1]
            c_desc = ", ".join(
                f"{e['codec_name']}/{e['channels']}ch/{e['sample_rate']}Hz/{e['samples']}s"
                for e in sf["channel_entries"][:3]
            )
            print(
                f"    stream[{st['index']:3d}] id=0x{st['stream_id']:08X}  STREAM "
                f"{sf['block_count']}x{sf['block_size']//1024}KB  data={dsz:,}B  "
                f"entries({len(sf['channel_entries'])})=[{c_desc}]  tags=[{tags_str}]"
            )
        else:
            print(f"    stream[{st['index']:3d}] id=0x{st['stream_id']:08X}  tags=[{tags_str}]")
    if len(awc["streams"]) > 5:
        print(f"    ... (+{len(awc['streams']) - 5} more streams)")


def main():
    ap = argparse.ArgumentParser(description="Inspect and export RAGE AWC (ADAT v1) containers in GTA6 audio.rpf")
    ap.add_argument("rpf", nargs="?", help=gta6_paths.archive_help("audio.rpf"))
    gta6_paths.add_path_args(ap, TOOL, out_help="Base directory for bare --export-* flags")
    ap.add_argument("--offset", default="", help="Inspect a single AWC at an exact hex/dec offset (e.g. 0x6A45B7000)")
    ap.add_argument("--limit", type=int, default=10, help="Max AWC containers to print")
    ap.add_argument("--max-mb", type=int, default=64, help="Max MB to scan from start (ignored if --sample-regions > 0)")
    ap.add_argument("--sample-regions", type=int, default=0, help="Sample N evenly spaced regions across the full file")
    ap.add_argument("--region-mb", type=int, default=16, help="Size in MB of each sampled region")
    # Each --export-* takes an optional DIR; given bare it means <out>\<format>; omitted means no export.
    ap.add_argument("--export-xma2", nargs="?", const=None, default="", metavar="DIR",
                    help="Export Codec 5 XMA2 streams as RIFF/WAVE (.xma2.wav) to DIR (bare flag: <out>\\xma2)")
    ap.add_argument("--export-opus", nargs="?", const=None, default="", metavar="DIR",
                    help="Export Codec 11 Opus streams as Ogg Opus (.opus) to DIR (bare flag: <out>\\opus)")
    ap.add_argument("--export-raw", nargs="?", const=None, default="", metavar="DIR",
                    help="Export raw 0x55 payloads to DIR (bare flag: <out>\\raw)")
    ap.add_argument("--export-limit", type=int, default=10, help="Max streams to export per format (0 = unlimited)")
    args = ap.parse_args()
    args.rpf = gta6_paths.resolve_archive(args.rpf, args.game_dir, "audio.rpf")

    for attr, sub_dir in (("export_xma2", "xma2"), ("export_opus", "opus"), ("export_raw", "raw")):
        if getattr(args, attr) is None:  # bare flag
            setattr(args, attr, os.path.join(args.out, sub_dir))
        d = getattr(args, attr)
        if d:
            gta6_paths.ensure_out_dir(d, args.game_dir)

    exported = Counter()
    flags_cnt = Counter()
    tag_cnt = Counter()
    codec_cnt = Counter()
    sr_cnt = Counter()
    ch_cnt = Counter()
    total_awcs = 0
    total_streams = 0

    with open(args.rpf, "rb") as f:
        if args.offset:
            off = int(args.offset, 0)
            awc = inspect_awc_at_file(f, off, args, exported)
            if not awc:
                print(f"No valid AWC (ADAT v1) container at offset 0x{off:X}")
                return
            print_awc(1, awc)
            if exported:
                print(f"\nExported: {dict(exported)}")
            return

        fsize = os.path.getsize(args.rpf)
        if args.sample_regions > 0:
            rcnt = args.sample_regions
            rsz = args.region_mb * 1024 * 1024
            regions = [
                (int((fsize - rsz) * i / max(1, rcnt - 1)) & ~0xFFF, min(rsz, fsize))
                for i in range(rcnt)
            ]
        else:
            scan_bytes = min(args.max_mb * 1024 * 1024, fsize) if args.max_mb > 0 else fsize
            regions = [(0, scan_bytes)]

        scanned_bytes = 0
        seen_offsets = set()
        for reg_off, reg_sz in regions:
            f.seek(reg_off)  # same error as before for an invalid (negative) region start
            # Bounded-memory view of the region [reg_off, reg_off + reg_sz) clamped to EOF, with
            # absolute offsets: identical bytes to f.read(reg_sz), but never held whole in memory.
            reg_end = min(reg_off + reg_sz, fsize)
            buf = stream_scan.FileView(f, max(reg_off, reg_end))
            scanned_bytes += max(0, reg_end - reg_off)
            pos = reg_off
            while True:
                abs_off = buf.find(b"ADAT", pos)
                if abs_off == -1:
                    break
                pos = abs_off + 4
                if abs_off in seen_offsets:
                    continue
                awc = parse_awc_header(buf, abs_off)
                if awc is None:
                    continue
                seen_offsets.add(abs_off)
                # Re-hydrate/export from file handle if any chunks sit past buf or export requested
                if args.export_xma2 or args.export_opus or args.export_raw or any(
                    (0x76 in s["chunks"] and s["format"] is None)
                    or (0x48 in s["chunks"] and s["streamformat"] is None)
                    for s in awc["streams"]
                ):
                    awc = inspect_awc_at_file(f, abs_off, args, exported) or awc
                else:
                    awc["offset"] = abs_off

                total_awcs += 1
                total_streams += len(awc["streams"])
                flags_cnt[awc["flags"]] += 1
                for st in awc["streams"]:
                    for t in st["chunks"]:
                        tag_cnt[t] += 1
                    if st["format"]:
                        fm = st["format"]
                        codec_cnt[fm["codec_name"]] += 1
                        sr_cnt[fm["sample_rate"]] += 1
                        ch_cnt[fm["channels"]] += 1
                    if st["streamformat"]:
                        for e in st["streamformat"]["channel_entries"]:
                            codec_cnt[f"{e['codec_name']}(stream)"] += 1
                            sr_cnt[e["sample_rate"]] += 1
                            ch_cnt[e["channels"]] += 1

                if total_awcs <= args.limit:
                    print_awc(total_awcs, awc)

    print(
        f"\nScanned {scanned_bytes / 1024**2:.1f} MiB across {len(regions)} region(s): "
        f"found {total_awcs:,} AWC containers ({total_streams:,} streams)."
    )
    print("Flags       :", {f"0x{k:04X}": v for k, v in flags_cnt.most_common()})
    print("Chunk tags  :", {f"0x{k:02X}({TAG_NAMES.get(k, '?')})": v for k, v in tag_cnt.most_common()})
    print("Codecs      :", dict(codec_cnt.most_common()))
    print("Sample rates:", dict(sr_cnt.most_common()))
    print("Channels    :", dict(ch_cnt.most_common()))
    if exported:
        print("Exported    :", dict(exported))


if __name__ == "__main__":
    main()
