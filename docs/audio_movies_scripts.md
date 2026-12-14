# Media, Audio, Script & Metadata Formats

Summary of unencrypted asset containers discovered inside the RPF9 archives without decrypting the RPF9 TOC.

**T068:** §1 and §2 now carry a **full census** of `movies.rpf` and `audio.rpf` (every Bink 2 header and every AWC container; `tools/av_census.py`), replacing the earlier 250-region audio sample. Every number in §1–§2 comes from a command in [Verification](#verification). The "Changes in T068" table at the end lists what changed.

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
| `0x2C` | 4 | `uint32` | *(unnamed)* | Present in **515/515** files, including the 319 with no audio. `0x87E90500` (487), `0x87E80400` (17), `0x87E70200` (1), all `KB2n`; `0x02070D00` (10, all `KB2j`). **Hypothesis:** an encoder version or feature word |
| `0x30` | `4 × tracks` | `uint32[]` | max decoded audio size | One per track |
| … | `4 × tracks` | `(uint16, uint16)[]` | `sample_rate`, `audio_flags` | Flags: `0x2000` stereo, `0x1000` DCT, `0x4000` 16-bit (the same bits as FFmpeg's Bink 1 demuxer). All 229 tracks: 48,000 Hz stereo DCT, flags `0x7000` (227) or `0x3000` (2) |
| … | `4 × tracks` | `uint32[]` | `track_id` | 2-track files: (0,1) ×21, (3,1) ×6, (1,3) ×2, (0,2) ×1; the 4-track file (0,1,2,3) |
| … | `4 × (frames + 1)` | `uint32[]` | frame index | Bit 0 = keyframe. Entry 0 `& ~1` = `0x30 + 12 × tracks + 4 × (frames + 1)` in 515/515 (this only holds with the `+0x2C` field counted); the last entry is ≤ the file size in 515/515 |

- **`flags` bit `0x01`** does not track audio presence: it is set in 252 files without audio and clear in 5 files with audio.
- **Bytes outside the videos:** 28,672 B before the first video (`0x7000`), 1,093,400 B of padding between videos and 22,812 B after the last. With the 8,831,336,892 B of video this adds up to the exact file size. `movies.rpf` has **0** nested RPF9 headers (`doc_verify_rpf9.py nested`).

### Full Archive Catalog Statistics (`tools/movies_catalog.py`)

- **Total videos:** `515` (all 4 KB-aligned, all `30.000 fps`)
- **Total duration:** `14,181.33 s` (**3h 56m 21.33s**) — min `0.50 s`, median `6.37 s`, mean `27.54 s`, max `533.83 s`
- **File size range:** `50,552 B` .. `373,705,456 B` (`356.39 MiB`)
- **FourCC variants:** `KB2n` (`505`), `KB2j` (`10`)
- **Audio tracks:** `0` tracks (`319`), `1` track (`165`), `2` tracks (`30`), `4` tracks (`1`)
- **Audio:** 229 tracks, all 48 kHz stereo Bink audio (DCT).
- **Resolutions (19 distinct):**
  - Standard 16:9 / 4K: `1280x720` (246), `1920x1080` (130), `2560x1440` (14), `3840x2160` (1)
  - Vertical / portrait: `720x1280` (67), `1407x1600` (1). **Hypothesis:** the 67 `720x1280` videos are the `snapmatic/*` group (see the group table below).
  - Square / UI / signage: `512x512` (23), `1024x1024` (19), `1080x1080` (1)
  - Wide / billboard / custom: `512x256` (2), `2048x558` (2), `2048x512` (2), `1024x512` (1), `2048x468` (1), `2048x1024` (1), `512x384` (1), `1635x720` (1), `1920x850` (1), `1024x768` (1)

### Physical order (Hypothesis)

**Hypothesis:** the videos are stored in case-insensitive path order, the order in which the `core_binks` changeset in `common.rpf` lists them. Under that reading the archive splits into the groups below. The names are not in `movies.rpf` (the TOC is encrypted), so the group boundaries are inferred from resolution, audio and duration runs. They were not re-derived in T068, except for the facts marked *(V)*, which `av_census.py bink --out` gives per index in `bink_videos.tsv`.

| Index | Group (`core_binks` path) | Videos | Evidence |
| :--- | :--- | ---: | :--- |
| 0–23 | `movies/ArcadeGames/*` | 24 | 2560×1440 videos sit here |
| 24–109 | `FFX/*` + `set_dressing/*` | 86 | square and billboard sizes, alpha videos |
| 110–176 | `snapmatic/*` | 67 | 720×1280, one audio track each |
| 177 | `Stinger/RSG_STINGER` | 1 | the only 3840×2160 video *(V)* |
| 178–281 | `TV/*` | 104 | all 2- and 4-track files; all videos ≥ 2 min |
| 282–514 | `TV/SPRT/BSKT/*` | 233 | a block of 1280×720 videos |

None of the 515 videos is a story cutscene: the longest is 533.83 s *(V)*. Pack-registered Bink sets (`cctv`, `cutscene_exclusive`, …) are registered by `story000*` / `core_restofworld` changesets (`docs/pack_discovery_and_mod_packs.md`) and are not in `movies.rpf`.

### Usage

```powershell
python tools/movies_catalog.py "d:\Games\GTA6\movies.rpf" --list --limit 25
python tools/movies_catalog.py "d:\Games\GTA6\movies.rpf" --extract --extract-limit 5
```

---

## 2. Audio (`audio.rpf`) — Unencrypted RAGE AWC (`ADAT` v1): Opus & XMA2

`audio.rpf` (`28,543,454,672` bytes / `26.583 GiB`) stores **unencrypted RAGE Audio Wave Containers (`ADAT` v1)** aligned to 4 KB (`0x1000`) boundaries. A **full streamed census** (T068, `av_census.py awc`) finds **7,160 AWC containers** with **1,606,241 streams**, plus **2 empty AWCs** (`stream_count 0`, header size `0x14`, at `0x1129DB950` and `0x28022ED20`). Their extents add up to 28,505,691,492 B, **99.87%** of the archive. 7,159 containers start at a 4 KB boundary and 1 at a 16-byte boundary. Every header passed the exact `header_size` check (0 parse rejects).

**Nested archives.** `audio.rpf` holds **103 nested RPF9 archives** (root `entry_count` 103), all v4 with `key_id 0xDA72573E`: one metadata archive at `+0x2000` (18 entries, `sub_flags 0x00010005`) and **102 wave-pack archives** (`sub_flags 0x00010004`; `version_flags 0x90F01` ×97, `0x90F02` ×5). In **102/102** wave packs `entry_count` = the number of AWCs in it (counting the 2 empty AWCs), so **each wave-pack entry is exactly one AWC file**. The 102 names in the plaintext `audio_packs` list (`ui_script_audio_meta.md` §3, `0xB01000`) line up with the 102 wave packs in file order. **Hypothesis:** list line *k* names wave pack *k*. The content of each archive fits its name (table below), but the TOC that would confirm it is encrypted.

### `ADAT` Header & Variable Table Layout

Fixed 16-byte header (`0x00..0x0F`):

| Offset | Size | Type | Field | Observed Values |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `char[4]` | `magic` | `"ADAT"` (`41 44 41 54`) |
| `0x04` | 2 | `uint16` | `version` | `1` (100% of containers) |
| `0x06` | 2 | `uint16` | `flags` | `0xFF02`, `0xFF21`, `0xFF25`, `0xFF61` |
| `0x08` | 4 | `uint32` | `stream_count` | Number of stream entries (`1`..`2,499`; `0` in the 2 empty AWCs) |
| `0x0C` | 4 | `uint32` | `header_size` | Exact byte size through end of chunk descriptors |

Immediately following `0x10`, optional sections appear in exact bit-flag order:

1. **If `flags & 0x40`:** `uint32 resident_size` (`4` bytes — resident memory/payload budget prefix)
2. **If `flags & 0x01`:** `uint16 chunk_indices[stream_count]` (`stream_count * 2` bytes — starting chunk index per stream)
3. **If `flags & 0x20`:** `uint32 extra_header` (`4` bytes) + `uint32 extra_hashes[stream_count]` (`stream_count * 4` bytes — per-stream 32-bit hash/metadata)
4. **Always:** `uint32 stream_info[stream_count]` (`stream_count * 4` bytes, sorted ascending by `stream_id`):
   - `chunk_count = (entry >> 29) & 0x7` (upper 3 bits)
   - `stream_id   = entry & 0x1FFFFFFF` (lower 29-bit stream name hash; `0` for container-level stream in `0xFF25`)
5. **Always:** `uint64 chunk_descriptors[total_chunks]` (`total_chunks * 8` bytes, where `total_chunks = sum(chunk_count)`), ending at `header_size`.

### AWC Flag Variants (full census)

| Flags | Bits (`6,5,2,1,0`) | Containers (streams) | Role |
| :--- | :--- | ---: | :--- |
| `0xFF02` | `0,0,0,1,0` | 2,071 (1,496,430) | Compact single-channel banks (speech, dispatch, wave-loaded ambience; no `chunk_indices` or `0x20` table) |
| `0xFF21` | `0,1,0,0,1` | 1,271 (37,896) | Tag-indexed single-channel banks (`chunk_indices` + `0x20` table; ambience, score stems, `core.vehicles` XMA2, script, weapons, system) |
| `0xFF25` | `0,1,1,0,1` | 3,008 (6,124) | Multichannel / streaming containers (`flags & 0x04`; uses `0x48` `streamformat` and mostly 512 KB streaming blocks): radio, score, streams |
| `0xFF61` | `1,1,0,0,1` | 810 (65,791) | Tag-indexed banks with `0x40` `resident_size` prefix + `chunk_indices` + `0x20` table (animals, props, resident, engines, VOFX) |

### Chunk Descriptor (`8 bytes`, bit-packed `uint64`)

- `tag    = (q >> 56) & 0xFF` (`joaat(chunk_name) & 0xFF` for standard RAGE tags)
- `size   = (q >> 28) & 0x0FFFFFFF`
- `offset = q & 0x0FFFFFFF` (relative to `ADAT` start)

All **10** observed chunk tags (counts from the earlier 4 GiB sample; not re-counted in T068):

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
| `0x08` | 2 | `uint16` | `sample_rate` | `32000` Hz (1,068,339) or `48000` Hz (531,705); 71 streams use other rates: 12,000 ×30, 28,000 ×20, 22,050 ×8, 36,000 ×4, 11,025 ×2, 44,100 ×1, and XMA2 32,007 ×3 / 32,016 / 32,035 / 32,040 |
| `0x0A` | 2 | `int16` | `headroom` | Signed centibels (e.g., `259` = `+2.59 dB`, `-200` = `-2.00 dB`) |
| `0x0C` | 4 | `uint32` | `play_end` | Playable sample count (`== samples` for Opus; `<= samples` for XMA2) |
| `0x10` | 2 | `uint16` | `play_begin` | Playback start sample offset |
| `0x12` | 2 | `uint16` | `play_end_subframes` | XMA2: `ceil(play_end / 128)`; Opus: `0` |
| `0x14` | 2 | `uint16` | `loop_begin` | Loop begin offset/subframe |
| `0x16` | 4 | `int32` | `loop_end` | Loop end (`-1` for Opus / `0` for XMA2 when non-looping) |
| `0x1A` | 2 | `uint16` | `peak_or_crc` | Per-stream 16-bit value |
| `0x1C` | 1 | `uint8` | `codec` | **`11` (`0x0B`) = Opus**, **`5` (`0x05`) = XMA2**, **`0` = PCM s16** (2 B/sample), **`2`** (4 B/sample; **Hypothesis:** float32 PCM) |
| `0x1D` | 1 | `uint8` | `channels` | `1` (mono) or `2` (stereo) |
| `0x1E` | 2 | `uint16` | `reserved` | Always `0` |

#### Streaming `0x48` (`streamformat`, `12 + 16 * channel_entry_count` bytes)

- `+0x00` (`uint32`): `block_count`
- `+0x04` (`uint32`): `block_size`: `0x80000` = 512 KB (2,979), `0x1E000` (15), `0x1B9000` (12), `0x73800` (1), `0x1B000` (1)
- `+0x08` (`uint32`): `channel_entry_count`: 1 ×2,958, 2 ×24, 3 ×8, 4 ×13, 5 ×2, 8 ×3
- Repeated 16-byte channel entry: `uint32 stream_id`, `uint32 samples`, `int16 headroom`, `uint16 sample_rate` (`48000` Hz), `uint8 codec` (`11` = Opus), `uint8 channels` (`1` or `2`), `uint16 unk` (`0xFFFF`).

### Codecs (full census)

Resident (`0x76`) streams: Opus 1,598,051, XMA2 1,818, codec `2` 227, PCM 19 (1,600,115 in total). All 3,116 streaming channel entries are Opus 48 kHz (2,560 stereo, 556 mono). No ADPCM, Vorbis or ATRAC9 was seen.

1. **Codec `11` (`0x0B`) — Opus (99.87% of resident streams; 100% of streaming entries):**
   - Sample rates: `32000 Hz` and `48000 Hz`; channels: mono (`1`) and stereo (`2`).
   - Resident (`0xFF02`/`0xFF21`/`0xFF61`): packed as `uint16_le` length-prefixed Opus packets inside 2 KB (`0x800`) zero-padded pages (e.g., `A0 00 F8 ...` = `len=160` + Opus TOC `0xF8` CELT FB 20 ms mono = `960` samples/frame at 48 kHz). `seektable` has `N+1` entries for `N` 2 KB pages.
   - Streaming (`0xFF25`): 512 KB (`0x80000`) RAGE streaming blocks with per-block header (`-1`, sub-block count, skip samples, block samples) + Opus frames.
2. **Codec `5` (`0x05`) — Xbox XMA2 (1,818 streams, 0.11% of resident streams; all in `0xFF21` containers of the `core.vehicles` pack). The engine pack `core.vehicles.engines` is Opus 48 kHz:**
   - `32000 Hz`, mono, standard 2 KB (`0x800`) XMA2 packets with 32-bit big-endian XMA2 packet headers (`FrameCount` × 512 samples matching `seektable` 1:1; `N` seek entries for `N` packets).
3. **Codec `0` — PCM s16:** 19 mono streams (48 kHz ×18, 44.1 kHz ×1), all in `Core.Resident`. Measured `data` size / samples = 2.0000.
4. **Codec `2` (no name in `awc_inspect`):** 227 mono 48 kHz streams, all in `Core.System`. Measured `data` size / samples = 4.0000. **Hypothesis:** float32 PCM (test tones or impulse responses).

### Census details (T068, `av_census.py awc`)

- **Resident streams:** 1,600,115. Loop point ≥ 0 in 21,796; one-shot (`-1`) in 1,578,319. Durations: <1 s 118,246 · 1–5 s 1,282,364 · 5–15 s 186,192 · 15–60 s 12,528 · 1–3 min 604 · 3–10 min 160 · 10–30 min 20 · 30–60 min 1. Total 1,547.9 h, of which `Core.Dispatch.Dispatch_central` holds 1,010.2 h.
- **Streamed containers (`0xFF25`):** 3,008, one channel-entry block each. Longest channel entry per container: 1–5 s 18 · 5–15 s 359 · 15–60 s 1,031 · 1–3 min 514 · 3–10 min 909 · 10–30 min 164 · 30–60 min 6 · ≥ 60 min 7. Total 182.2 h. The longest container is 14,463 s (4.0 h, one stereo entry).
- **Opus density:** `data` size / (samples × channels) = 0.0723 B/sample over all resident Opus streams.
- **`0x5C` facial animation:** present in every `Core.Speech.Ped` stream (388,154), in 14,203 of 30,398 `Core.Speech.Player` streams and 11,824 of 12,834 `Core.Speech.VOFX` streams. No radio pack carries `0x5C`.

Selected wave packs (pack name by list order, **Hypothesis**; all 102 rows are printed by `av_census.py awc --packs-at 0xB01000`):

| # | Pack | AWCs | Flags | Streams | MiB | Resident h | Streamed h | Note |
| ---: | :--- | ---: | :--- | ---: | ---: | ---: | ---: | :--- |
| 1 | `core.ambience.bankloaded` | 529 | FF21 | 8,600 | 63.0 | 3.71 | – | |
| 6 | `Core.Dispatch.Dispatch_central` | 512 | FF02 | 992,605 | 3,871.5 | 1,010.19 | – | |
| 7 | `Core.Dispatch.Dispatch_heli` | 512 | FF02 | 73,922 | 218.5 | 51.64 | – | |
| 10 | `Core.Props` | 355 (+1 empty) | FF21/FF61 | 19,167 | 74.8 | 3.88 | – | |
| 11–88 | `Core.RadioStation.*` (78 packs) | | FF25 (+ one FF02 bank in some) | | | | | radio, talk, podcasts, venue music |
| 89 | `Core.Resident` | 230 (+1 empty) | FF21/FF61 | 26,868 | 136.4 | 7.48 | – | the 19 PCM streams |
| 90 | `Core.Score.Stems` | 254 | FF21 ×243, FF25 ×11 | 17,661 | 2,061.4 | 133.50 | 1.07 | |
| 93 | `Core.Speech.Ped` | 704 | FF02 | 388,154 | 13,502.0 | 284.98 | – | all with `0x5C` |
| 94 | `Core.Speech.Player` | 198 | FF02 | 30,398 | 805.1 | 22.21 | – | |
| 98 | `Core.System` | 43 | FF21 | 227 | 55.8 | 0.08 | – | all codec `2` |
| 99 | `core.vehicles.engines` | 99 | FF21/FF61 | 5,165 | 39.4 | 2.42 | – | Opus |
| 100 | `core.vehicles` | 151 | FF21 | 1,818 | 106.5 | 3.70 | – | all XMA2 |

**Modding notes (Hypothesis).** A radio track is one `0xFF25` AWC in one `Core.RadioStation.<station>` archive. A same-size or smaller in-place swap avoids the encrypted TOC, but whether nested trailers are checked is unknown (`rpf9.md` Open questions). Track length and talk-over markers probably also live in the `game_common` / `music_common` radio objects. Ped lines carry their lip-sync as embedded `RSC8` clips (`0x5C`), so replacing only the audio keeps the old lip-sync.

### Usage (`tools/awc_inspect.py`, `tools/av_census.py`)

```powershell
# Multi-region scan across the 26.58 GiB audio.rpf
python tools/awc_inspect.py "d:\Games\GTA6\audio.rpf" --sample-regions 20 --limit 10

# Export Codec 5 XMA2 as valid RIFF/WAVE (fmt 0x0166 XMA2WAVEFORMATEX + seek + data)
python tools/awc_inspect.py "d:\Games\GTA6\audio.rpf" --offset 0x6A45B7000 --export-xma2

# Export Codec 11 Opus as standard Ogg Opus (.opus)
python tools/awc_inspect.py "d:\Games\GTA6\audio.rpf" --offset 0x112DF8000 --export-opus

# Full census (headers and format chunks only; about 1-2 min)
python tools/av_census.py awc --packs-at 0xB01000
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

---

## Verification

Python 3.13, run from the repo root. Every command only reads the game files. Times were measured on the owner's machine.

- **V1 (movies, about 10 s):** `python -B tools/av_census.py bink`
  - `videos 515; 4 KiB-aligned 515`; `Bytes: payload 8,831,336,892 + lead 28,672 + gaps 1,093,400 + tail 22,812 = 8,832,481,776`
  - `fourcc: KB2n x505, KB2j x10; fps: 30/1 x515`; `resolutions (19)`; `duration: total 14,181.33 s; min 0.50; median 6.37; mean 27.54; max 533.83`
  - `extra field length after audio_tracks (frame-index check): 4 x515`; `extra field values: 0x87E90500 KB2n x487, 0x87E80400 KB2n x17, 0x02070D00 KB2j x10, 0x87E70200 KB2n x1`; `frame index last entry <= size: True x515`
  - `audio tracks per video: {0: 319, 1: 165, 2: 30, 4: 1}`; `tracks: 229; rate/channels/dct/flags: 48000/2ch/dct/0x7000 x227, 48000/2ch/dct/0x3000 x2`; `track id sets (2+ tracks): (0, 1) x21, (3, 1) x6, (1, 3) x2, (0, 2) x1, (0, 1, 2, 3) x1`
  - `alpha (flags & 0x00100000): 40; flags low bit vs audio: bit0=1 audio=no x252, bit0=1 audio=yes x191, bit0=0 audio=no x67, bit0=0 audio=yes x5`
  - Cross-check: `python -B tools/movies_catalog.py` gives the same totals (515 videos, 14,181.33 s).
- **V2 (audio, about 1–2 min for 28.5 GB):** `python -B tools/av_census.py awc --packs-at 0xB01000`
  - `AWC containers parsed: 7,160; streams: 1,606,241; extents 28,505,691,492 B (99.87% of the archive); ADAT hits inside an extent skipped: 12`
  - `Empty AWCs (stream_count 0): 2 ['0x1129DB950 flags=0xFF21 hdr=0x14', '0x28022ED20 flags=0xFF21 hdr=0x14']`; `Container alignment: {'4K': 7159, '16': 1}`
  - `flags: 0xFF25 x3,008, 0xFF02 x2,071, 0xFF21 x1,271, 0xFF61 x810`; `streams per flags: 0xFF02 x1,496,430, 0xFF61 x65,791, 0xFF21 x37,896, 0xFF25 x6,124`; `Max streams in one container: 2,499`
  - `codec: OPUS x1,598,051, XMA2 x1,818, UNK_2 x227, PCM x19`; `sample rate: 32000 x1,068,339, 48000 x531,705, 12000 x30, 28000 x20, 22050 x8, 36000 x4, 32007 x3, 11025 x2, 44100 x1, 32040 x1, 32016 x1, 32035 x1`
  - `loop: oneshot x1,578,319, loop x21,796`; resident `total 1,547.9 h`; `data bytes per sample ...: OPUS 0.0723, PCM 2.0000, UNK_2 4.0000, XMA2 0.2402`
  - `channel entries per container: {1: 2958, 2: 24, 3: 8, 4: 13, 5: 2, 8: 3}`; `entry codec/rate/channels: OPUS/48000/2ch x2,560, OPUS/48000/1ch x556`; `block size: 0x80000 x2,979, 0x1E000 x15, 0x1B9000 x12, 0x73800 x1, 0x1B000 x1`; streamed `total 182.2 h`
  - `Root header: entry_count 103; nested RPF9 headers (4 KiB aligned): 103`; `('0xDA72573E', '0x00010004', '0x00090F01') x97, ('0xDA72573E', '0x00010004', '0x00090F02') x5, ('0xDA72573E', '0x00010005', '0x00090F01') x1`
  - `pack-name list at 0xB01000: 3,169 B, 102 lines`; `nested archives holding AWCs: 102; sum entry_count 7,162; sum AWCs 7,160 + empty 2; entry_count == AWCs + empty in 102/102`, then one row per nested archive (the pack table above).
- **V3 (plaintext lists in the metadata archive):** `python -B tools/av_census.py lists audio.rpf 0x7000 0x2E000 0x36000 0xB01000` → `0x7000: zlib pieces 1; 5,242 B; lines 238`, `0x2E000: zlib pieces 3; 195,439 B; lines 4,543`, `0x36000: zlib pieces 1; 522 B; lines 14`, `0xB01000: zlib pieces 1; 3,169 B; lines 102`, each `printable 1.000`: the wave-slot list, the audioconfig keys, the `BaseCommon` manifest and `audio_packs` (`ui_script_audio_meta.md` §3).
- **V4 (nested headers):** `python -B tools/doc_verify_rpf9.py nested audio.rpf movies.rpf --limit 3` gives `nested headers=103` for `audio.rpf` (all 4 KiB-aligned, v4) and `0` for `movies.rpf`.

## Changes in T068

| Was | Now | Why |
| :--- | :--- | :--- |
| 250-region sample: 1,055 AWCs, 236,544 streams; flags FF02 316 / FF21 141 / FF25 467 / FF61 131 | Full census: 7,160 AWCs + 2 empty, 1,606,241 streams, 99.87% of the archive; FF02 2,071 / FF21 1,271 / FF25 3,008 / FF61 810 | V2 reads every container |
| "No PCM … observed"; Opus ~99.87%, XMA2 ~0.13% | PCM ×19 (`Core.Resident`) and codec `2` ×227 (`Core.System`) exist; XMA2 is 0.11% and only in `core.vehicles` | V2 |
| `sample_rate` 32,000 or 48,000 Hz | plus 71 streams at other rates | V2 |
| `stream_count` 1..2000+ | 1..2,499, and 2 AWCs with 0 streams | V2 |
| XMA2 = "granular vehicle/engine banks" | XMA2 is all in `core.vehicles`; `core.vehicles.engines` is Opus | V2 pack rows |
| Bink header ends at `+0x2B` | A 4-byte field at `+0x2C` in 515/515, then the audio-track block and the frame index | V1 frame-index check |
| `audio.rpf` structure not described | 103 nested archives: 1 metadata + 102 wave packs; entry = one AWC in 102/102 | V2, V4 |
| Portrait videos = phone/social clips | Kept, labelled **Hypothesis** (snapmatic group) | names are not readable |

