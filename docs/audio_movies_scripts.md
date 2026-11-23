# Media, Audio, Script & Metadata Formats

Summary of unencrypted asset containers discovered inside the RPF9 archives without decrypting the RPF9 TOC.

---

## 1. Movies (`movies.rpf`) — Unencrypted Bink 2 (`KB2n` / `KB2j`)

`movies.rpf` (`8,832,481,776` bytes / `8.226 GiB`) stores **515 raw, unencrypted Bink 2 video files**, 100% aligned to 4 KB (`0x1000`) boundaries, accounting for **99.99%** of the archive (`8,831,336,892` bytes / `8.225 GiB`; remaining ~1.1 MiB is RPF9 header/TOC + 4 KB alignment padding).

### Bink 2 Header Layout (`0x00..0x2F`)

| Offset | Size | Type | Field | Observed Values |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `char[4]` | `fourcc` | `KB2n` (505), `KB2j` (10) |
| `0x04` | 4 | `uint32` | `file_size` | `total_bytes = file_size + 8` |
| `0x08` | 4 | `uint32` | `frame_count` | Total video frames |
| `0x0C` | 4 | `uint32` | `max_frame_size` | Largest single frame in bytes |
| `0x10` | 4 | `uint32` | `frame_count_2` | Matches `frame_count` |
| `0x14` | 4 | `uint32` | `width` | Frame width in pixels |
| `0x18` | 4 | `uint32` | `height` | Frame height in pixels |
| `0x1C` | 4 | `uint32` | `fps_num` | `30` (all 515 videos) |
| `0x20` | 4 | `uint32` | `fps_den` | `1` (all 515 videos) |
| `0x24` | 4 | `uint32` | `flags` | `0x00040013` (441), `0x00040012` (33), `0x00140012` (29), `0x00100012` (9), `0x00140013` (2), `0x00000012` (1) — bit `0x00100000` = alpha plane (40 videos) |
| `0x28` | 4 | `uint32` | `audio_tracks` | `0` (319), `1` (165), `2` (30), `4` (1) |

### Full Archive Catalog Statistics (`tools/movies_catalog.py`)

- **Total videos:** `515` (all 4 KB-aligned, all `30.000 fps`)
- **Total duration:** `14,181.33 s` (**3h 56m 21.33s**) — min `0.50 s`, median `6.37 s`, mean `27.54 s`, max `533.83 s`
- **File size range:** `50,552 B` .. `373,705,456 B` (`356.39 MiB`)
- **FourCC variants:** `KB2n` (`505`), `KB2j` (`10`)
- **Audio tracks:** `0` tracks (`319`), `1` track (`165`), `2` tracks (`30`), `4` tracks (`1`)
- **Resolutions (19 distinct):**
  - Standard 16:9 / 4K: `1280x720` (246), `1920x1080` (130), `2560x1440` (14), `3840x2160` (1)
  - Vertical / portrait (in-game phone / social clips): `720x1280` (67), `1407x1600` (1)
  - Square / UI / signage: `512x512` (23), `1024x1024` (19), `1080x1080` (1)
  - Wide / billboard / custom: `512x256` (2), `2048x558` (2), `2048x512` (2), `1024x512` (1), `2048x468` (1), `2048x1024` (1), `512x384` (1), `1635x720` (1), `1920x850` (1), `1024x768` (1)

### Usage

```powershell
python tools/movies_catalog.py "d:\Games\GTA6\movies.rpf" --list --limit 25
python tools/movies_catalog.py "d:\Games\GTA6\movies.rpf" --extract "%TEMP%\bk2_out" --extract-limit 5
```

---

## 2. Audio (`audio.rpf`) — Unencrypted RAGE AWC (`ADAT` v1): Opus & XMA2

`audio.rpf` (`28,543,454,672` bytes / `26.583 GiB`) stores **unencrypted RAGE Audio Wave Containers (`ADAT` v1)** aligned to 4 KB (`0x1000`) boundaries. A 250-region scan (`4.0 GiB` sampled evenly across the entire archive) validated **1,055 AWC containers** (`236,544` streams) with **0 header mismatches**.

### `ADAT` Header & Variable Table Layout

Fixed 16-byte header (`0x00..0x0F`):

| Offset | Size | Type | Field | Observed Values |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `char[4]` | `magic` | `"ADAT"` (`41 44 41 54`) |
| `0x04` | 2 | `uint16` | `version` | `1` (100% of containers) |
| `0x06` | 2 | `uint16` | `flags` | `0xFF02`, `0xFF21`, `0xFF25`, `0xFF61` |
| `0x08` | 4 | `uint32` | `stream_count` | Number of stream entries (`1`..`2000+`) |
| `0x0C` | 4 | `uint32` | `header_size` | Exact byte size through end of chunk descriptors |

Immediately following `0x10`, optional sections appear in exact bit-flag order:

1. **If `flags & 0x40`:** `uint32 resident_size` (`4` bytes — resident memory/payload budget prefix)
2. **If `flags & 0x01`:** `uint16 chunk_indices[stream_count]` (`stream_count * 2` bytes — starting chunk index per stream)
3. **If `flags & 0x20`:** `uint32 extra_header` (`4` bytes) + `uint32 extra_hashes[stream_count]` (`stream_count * 4` bytes — per-stream 32-bit hash/metadata)
4. **Always:** `uint32 stream_info[stream_count]` (`stream_count * 4` bytes, sorted ascending by `stream_id`):
   - `chunk_count = (entry >> 29) & 0x7` (upper 3 bits)
   - `stream_id   = entry & 0x1FFFFFFF` (lower 29-bit stream name hash; `0` for container-level stream in `0xFF25`)
5. **Always:** `uint64 chunk_descriptors[total_chunks]` (`total_chunks * 8` bytes, where `total_chunks = sum(chunk_count)`), ending at `header_size`.

### Observed AWC Flag Variants (4.0 GiB / 250-region sample)

| Flags | Bits (`6,5,2,1,0`) | Containers | Role |
| :--- | :--- | ---: | :--- |
| `0xFF02` | `0,0,0,1,0` | 316 | Compact single-channel banks (large dialogue/SFX banks, up to 2,000+ streams; no `chunk_indices` or `0x20` table) |
| `0xFF21` | `0,1,0,0,1` | 141 | Tag-indexed single-channel banks (`chunk_indices` + `0x20` table; includes granular engine/vehicle banks using XMA2) |
| `0xFF25` | `0,1,1,0,1` | 467 | Multichannel / streaming containers (`flags & 0x04`; uses `0x48` `streamformat` and 512 KB streaming blocks) |
| `0xFF61` | `1,1,0,0,1` | 131 | Tag-indexed banks with `0x40` `resident_size` prefix + `chunk_indices` + `0x20` table |

### Chunk Descriptor (`8 bytes`, bit-packed `uint64`)

- `tag    = (q >> 56) & 0xFF` (`joaat(chunk_name) & 0xFF` for standard RAGE tags)
- `size   = (q >> 28) & 0x0FFFFFFF`
- `offset = q & 0x0FFFFFFF` (relative to `ADAT` start)

All **10** observed chunk tags:

| Tag | Name | Verified Hash (`joaat`) | Observed Count (4 GiB) | Details |
| :--- | :--- | :--- | ---: | :--- |
| `0x55` | `data` | `0x5EB5E655` | 236,544 | Audio waveform payload (Opus or XMA2) |
| `0xA3` | `seektable` | `0x021E86A3` | 236,544 | `uint32[]` cumulative sample offsets per 2 KB block (or 512 KB block in `0xFF25`) |
| `0x76` | `format` | — | 236,077 | 32-byte single-channel format struct (`0xFF02`/`0xFF21`/`0xFF61`) |
| `0x36` | `peak` | `0x8B946236` | 232,904 | Peak amplitude envelope |
| `0xBD` | `markers` | `0xD4CB98BD` | 67,696 | 16-byte cue/marker entries |
| `0xB2` | `loudness` | — | 67,420 | Array of `(uint32 sample_offset, float32 dB)` pairs at 4,800-sample steps (speech banks) |
| `0x5C` | `animation_rsc8` | — | 66,783 | Embedded `RSC8` resource (facial/gesture animation clip in speech banks) |
| `0x48` | `streamformat` | `0x81F95048` | 467 | Multichannel streaming format (`12 + 16*N` bytes, `0xFF25` only) |
| `0x5A` | `granulargrains` | `0xE787895A` | 152 | Granular synthesis grain table (`0xFF21`) |
| `0xD9` | `granularloops` | `0x252C20D9` | 106 | Granular synthesis loop table (`0xFF21`) |

### Format Chunks (`0x76` and `0x48`)

#### Single-Channel `0x76` (`format`, always 32 bytes)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `uint32` | `samples` | Total encoded/decoded sample count |
| `0x04` | 4 | `int32` | `loop_point` | Loop start sample (`-1` if non-looping) |
| `0x08` | 2 | `uint16` | `sample_rate` | `32000` Hz or `48000` Hz |
| `0x0A` | 2 | `int16` | `headroom` | Signed centibels (e.g., `259` = `+2.59 dB`, `-200` = `-2.00 dB`) |
| `0x0C` | 4 | `uint32` | `play_end` | Playable sample count (`== samples` for Opus; `<= samples` for XMA2) |
| `0x10` | 2 | `uint16` | `play_begin` | Playback start sample offset |
| `0x12` | 2 | `uint16` | `play_end_subframes` | XMA2: `ceil(play_end / 128)`; Opus: `0` |
| `0x14` | 2 | `uint16` | `loop_begin` | Loop begin offset/subframe |
| `0x16` | 4 | `int32` | `loop_end` | Loop end (`-1` for Opus / `0` for XMA2 when non-looping) |
| `0x1A` | 2 | `uint16` | `peak_or_crc` | Per-stream 16-bit value |
| `0x1C` | 1 | `uint8` | `codec` | **`11` (`0x0B`) = Opus**, **`5` (`0x05`) = XMA2** |
| `0x1D` | 1 | `uint8` | `channels` | `1` (mono) or `2` (stereo) |
| `0x1E` | 2 | `uint16` | `reserved` | Always `0` |

#### Streaming `0x48` (`streamformat`, `12 + 16 * channel_entry_count` bytes)

- `+0x00` (`uint32`): `block_count`
- `+0x04` (`uint32`): `block_size` (`0x80000` = 512 KB)
- `+0x08` (`uint32`): `channel_entry_count` (observed: `1`, `2`, `3`, `4`, `5`, `8`)
- Repeated 16-byte channel entry: `uint32 stream_id`, `uint32 samples`, `int16 headroom`, `uint16 sample_rate` (`48000` Hz), `uint8 codec` (`11` = Opus), `uint8 channels` (`1` or `2`), `uint16 unk` (`0xFFFF`).

### Codecs Discovered (No PCM, ADPCM, Vorbis, or ATRAC9 observed)

1. **Codec `11` (`0x0B`) — Opus (~99.87% of resident streams; 100% of streaming containers):**
   - Sample rates: `32000 Hz` and `48000 Hz`; channels: mono (`1`) and stereo (`2`).
   - Resident (`0xFF02`/`0xFF21`/`0xFF61`): packed as `uint16_le` length-prefixed Opus packets inside 2 KB (`0x800`) zero-padded pages (e.g., `A0 00 F8 ...` = `len=160` + Opus TOC `0xF8` CELT FB 20 ms mono = `960` samples/frame at 48 kHz). `seektable` has `N+1` entries for `N` 2 KB pages.
   - Streaming (`0xFF25`): 512 KB (`0x80000`) RAGE streaming blocks with per-block header (`-1`, sub-block count, skip samples, block samples) + Opus frames.
2. **Codec `5` (`0x05`) — Xbox XMA2 (~0.13% of resident streams; granular vehicle/engine banks in `0xFF21`):**
   - `32000 Hz`, mono, standard 2 KB (`0x800`) XMA2 packets with 32-bit big-endian XMA2 packet headers (`FrameCount` × 512 samples matching `seektable` 1:1; `N` seek entries for `N` packets).

### Usage (`tools/awc_inspect.py`)

```powershell
# Multi-region scan across the 26.58 GiB audio.rpf
python tools/awc_inspect.py "d:\Games\GTA6\audio.rpf" --sample-regions 20 --limit 10

# Export Codec 5 XMA2 as valid RIFF/WAVE (fmt 0x0166 XMA2WAVEFORMATEX + seek + data)
python tools/awc_inspect.py "d:\Games\GTA6\audio.rpf" --offset 0x6A45B7000 --export-xma2 "%TEMP%\xma2_out"

# Export Codec 11 Opus as standard Ogg Opus (.opus)
python tools/awc_inspect.py "d:\Games\GTA6\audio.rpf" --offset 0x112DF8000 --export-opus "%TEMP%\opus_out"
```

---

## 3. Scripts (`script.rpf`, `story000_script.rpf`)

- Contain **nested RPF9 (`9FPR`) archives** aligned to `0x1000` (e.g. `0x1000` and `0xC4000` in `script.rpf`).
- Embedded payloads are compressed in **64 KB (`0x10000`) zlib (`78 DA`) chunks** (matching Xbox Velocity Architecture hardware Zlib), decompressing to RAGE 9 relocatable binary resource pages (64-bit internal pointer tables).

---

## 4. XML Metadata & Tuning (`common.rpf`, `data.rpf`)

Like scripts, large XML/metadata files in RPF9 are split into **64 KB (`0x10000`) zlib (`78 DA`) chunks**. Scanning `common.rpf` yields **955+ intact zlib streams** across **118 unique XML root schemas**, including:

- **World & Timecycle:** `timecycle_modifier_data` (49), `timecycle_keyframe_data` (27), `CContentsOfWeatherXmlFile`, `time_data`, `GridAtlasInfo`
- **Content & Mounts:** `CDataFileMgr__ContentChangeSetDef` (23), `CDataFileMgr__ContentDef` (referencing `levels/americas/...` and `COMMON:/DATA/TIMECYCLE/...`)
- **Vehicles & Physics:** `CVehiclePoints` (32), `CVehiclePerformanceMaps`, `CVehicleBoneOffsetsArray`, `CBreakableVehicleDoorLockManagerData`, `sCollisionEventScannerTuning`, `CClimbTuneMgr`
- **Combat, AI & Tuning:** `CCombatInfoMgr`, `CTuningFile` (10), `CDamageDataManager` (5), `CCoverProcessorTuning`, `sPedDamageModifiers`, `sPedDistractionModifiers`, `CAnimalAttackBehaviours`, `CConversationDictionary`, `CDynamicScenarioManager`, `rage__MediaDecoderSettings`

Use `tools/rpf9_scan.py xml "d:\Games\GTA6\common.rpf"` to list or extract them by root tag.
