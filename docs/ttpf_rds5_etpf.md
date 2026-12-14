# TTDB / `.ttpf` (`RDS5` + `ETPF`) Tiled Texture Database Format

> **Tool:** [`tools/ttpf_inspect.py`](../tools/ttpf_inspect.py) (`summary`, `survey`, `decompress`, `extract-dds`)
> **Scope:** the `RDS5` chunk container and the `ETPF` texture directory of all `.ttpf` files. BCPack decoding is out of scope.

## Overview

All **57 `.ttpf` files** under `data\ttdb\` (46 files) and `pack\*\data\ttdb\` (11 files) are **completely unencrypted** RAGE 9 tiled texture databases totaling:

- **Disk size:** `62,217,061,888` bytes (57.94 GiB); `data\ttdb\` alone holds `61,010,246,912` bytes
- **Uncompressed size:** `141.18 GB`
- **Total textures indexed:** `357,115`

They consist of two layers:

1. **`RDS5`** — Outer chunked streaming container using **Xbox Series X|S Velocity Architecture hardware decompression** (both **Zlib** and **BCPack**).
2. **`ETPF`** — Inner Embedded Texture Pack File directory describing every texture's dimensions, `DXGI_FORMAT`, 4 KB page offset, streaming mip layout, and sorted 64-bit lookup hash table.

### Changes in T067 (what changed and why)

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| `codec_flags` `0x18`/`0x1C` are "Zlib / multi-tile variant" with `78 DA`; `0x14` is a "BCPack variant flag"; `0x00`, `0x0C`, `0x10` not listed. | The codec field selects the BCPack BCn format: `0x04` BC1, `0x0C` BC3, `0x10` BC4, `0x14` BC5, `0x18` BC6H, `0x1C` BC7; `0x20` = zlib; `0x00` = stored. | `ttpf_inspect.py survey` maps every chunk to the texture that owns it: each BCPack codec only ever owns textures of its BCn format, and `0x18`/`0x1C` chunks never start with `78 DA` (V2). |
| The sentinel is the last chunk-table entry. | 54/57 files have **one extra all-zero `u64`** after the EOF sentinel, and `chunk_count` counts it. | V3. A parser that takes `entries[-1]` as the sentinel reads the zero entry. |
| 12 `DXGI_FORMAT`s game-wide (the old table summed to 356,423, not 357,115). | 20 formats; the table now sums to 357,115. | V4. |
| `tile_mode` `1..3` (2D) and `9..12` (cube). | Also `16..19` on 133 textures. | V4. |
| "57.94 GB" on disk. | 62,217,061,888 bytes = 57.94 **GiB**. | V1. Research note 04 gave 57,180,294,144 B for `data\ttdb`; the survey of that folder gives 61,010,246,912 B. |

---

## Layer 1: `RDS5` Container

### Header (`0x00..0x17`)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `char[4]` | `magic` | `"RDS5"` (`52 44 53 35`) |
| `0x04` | 4 | `uint32` | `chunk_count` | Number of 8-byte entries in the chunk table (including trailing sentinel). |
| `0x08` | 4 | `uint32` | `uncomp_size_lo` | Low 32 bits of total decompressed stream size (4 KB aligned). |
| `0x0C` | 4 | `uint32` | `flags_and_size_hi` | Top byte is `0x16` (format version/flags); low 24 bits hold the upper bits of the >4 GB uncompressed size (e.g. `0x16000001` in `ttdb_maps_0_7.ttpf` → `0x12179D000` bytes). |
| `0x10` | 4 | `uint32` | `index_block_count` | Number of 256-byte (`0x100`) index blocks (`ceil(chunk_count / 32)`). **`ETPF` starts at `index_block_count * 0x100`.** |
| `0x14` | 4 | `uint32` | `reserved` | `0x00000000` |

### Chunk Index Table (`0x18 .. index_block_count * 0x100`)

Each entry is a **bit-packed 64-bit little-endian integer** (`uint64 q`):

| Bits | Width | Field | Formula / Meaning |
| :--- | :--- | :--- | :--- |
| `0..23` | 24 | `file_offset_256` | `file_offset = (q & 0xFFFFFF) << 8` — 256-byte aligned start offset of this chunk in the `.ttpf` file. |
| `24..29` | 6 | `codec_flags` | `(q >> 24) & 0x3F` — Compression codec / mode (see below). |
| `30..51` | 22 | `uncomp_page` | `(q >> 30) & 0x3FFFFF` — 4 KB (`0x1000`) page offset in the decompressed stream (addresses up to 16 GB). Exact uncompressed chunk size = `(next.uncomp_page - cur.uncomp_page) * 0x1000`. |
| `52..63` | 12 | `trailing_pad` | `(q >> 52) & 0xFFF` — Exact number of padding bytes at the end of the chunk. Exact compressed size = `(next.file_offset - cur.file_offset) - trailing_pad`. |

#### Observed `codec_flags` (`bits 24..29`)

| Value | Binary | Codec | Payload Signature |
| :--- | :--- | :--- | :--- |
| Value | Binary | Codec | Chunks (57 files) | Owning texture formats | First 2 payload bytes (sampled) |
| :--- | :--- | :--- | ---: | :--- | :--- |
| `0x00` | `000000` | **Stored** (uncompressed; compressed size == uncompressed in 5/5) | 5 | BC7_UNORM_SRGB 3, BC7_UNORM 1, BC5_UNORM 1 | varies |
| `0x04` | `000100` | **BCPack BC1** | 102,727 | BC1_UNORM 98,232, BC1_UNORM_SRGB 4,495 | `3x DE`, `1f de` |
| `0x08` | `001000` | BCPack BC2 (**Hypothesis:** by the bit pattern; not seen) | 0 | — | — |
| `0x0C` | `001100` | **BCPack BC3** | 35 | BC3_UNORM_SRGB 29, BC3_UNORM 6 | `3x DB` |
| `0x10` | `010000` | **BCPack BC4** | 77 | BC4_UNORM 77 | `3x DE` |
| `0x14` | `010100` | **BCPack BC5** | 333 | BC5_UNORM 333 | `3x DB` |
| `0x18` | `011000` | **BCPack BC6H** | 268 | BC6H_UF16 261, BC6H_SF16 7 | `31 31`, `30 30`, `30 31` … |
| `0x1C` | `011100` | **BCPack BC7** | 5,167 | BC7_UNORM 4,314, BC7_UNORM_SRGB 853 | `30 30`, `31 31`, `30 31` … |
| `0x20` | `100000` | **Zlib** | 918,224 | any (BC1/BC7 most) | `78 DA` (3,393/3,393 sampled) |

**Hypothesis:** bits 26..28 hold the BCn index (1, 3, 4, 5, 6, 7) for BCPack chunks and bit 29 means zlib. `tools/ttpf_inspect.py` decodes only zlib and stored chunks.

- The **`ETPF` header/directory** occupies `[index_block_count * 0x100 .. entry[0].file_offset)` and is stored **uncompressed**.
- Entry `i` describes the compressed chunk spanning `[entry[i].file_offset .. entry[i+1].file_offset)`. The EOF sentinel has `file_offset == file_size` and `uncomp_page * 0x1000 == uncomp_size`.
- **Trailing zero entry:** in 54/57 files the sentinel is followed by one all-zero `u64` that `chunk_count` includes, so the sentinel is entry `chunk_count − 2`. In the other 3 files the sentinel is the last entry (V3). Find the sentinel as the last non-zero entry.
- **Reverse mip chunk order:** Multi-mip textures store their RDS5 chunks **smallest-first** (base mip-tail chunk at `page_offset`, followed by progressively larger streaming mips, with full-resolution **mip 0 in the last chunk** of `[page_offset .. next.page_offset)`). For example, `ttdb_graphics.ttpf[7]` (`128×1024` BC7, 47 pages) splits into chunks `[3p, 4p, 8p, 32p]`.

---

## Layer 2: `ETPF` Texture Directory

Located at file offset `index_block_count * 0x100`:

### `ETPF` Header (`16 bytes`)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `char[4]` | `magic` | `"ETPF"` (`45 54 50 46`) |
| `0x04` | 4 | `uint32` | `version` | `0x0000027A` (634) across all 57 files. |
| `0x08` | 4 | `uint32` | `texture_count` (`N`) | Number of 16-byte texture descriptors following this header (e.g. `10,013` in `data\ttdb\ui\ttdb_ui.ttpf`). |
| `0x0C` | 4 | `uint32` | `extra_size` (`E`) | Size in bytes of the trailing 16-byte-aligned metadata blob after the two hash arrays (`E % 16 == 0` in 57/57 files). |

### Full `ETPF` Directory Layout (Verified 57 / 57 `.ttpf` Files)

| Offset (from `ETPF`) | Size | Structure | Notes |
| :--- | :--- | :--- | :--- |
| `+0x00` | `16` | `ETPFHeader` | `magic`, `version`, `N`, `E` |
| `+0x10` | `16 * N` | `TextureDesc[N]` | 16-byte bit-packed texture descriptors (ordered monotonically by `page_offset`). |
| `+0x10 + 16*N` | `8 * N` | `uint64 sorted_hashes[N]` | **Strictly ascending sorted 64-bit texture lookup hashes** (verified strictly sorted in **57 / 57** `.ttpf` files for binary search). |
| `+0x10 + 24*N` | `8 * N` | `uint64 secondary_hashes[N]` | Parallel 64-bit secondary/content hashes (0 duplicates across all 57 files). |
| `+0x10 + 32*N` | `E` | `uint8 extra_blob[E]` | Trailing high-entropy 16-byte-aligned metadata/hash blob (`nz_end == 16*N + E` after descriptors in **57 / 57** files, zero-padded to 4 KB before chunk 0). |

### Texture Descriptor (`16 bytes` each, at `ETPF + 0x10`)

Four little-endian `uint32` words (`d0, d1, d2, d3`), fully decoded across all 357,115 textures:

| Word | Bits | Width | Field | Meaning / Verified Formula |
| :--- | :--- | :--- | :--- | :--- |
| **`d0`** | `0..13` | 14 | `width_m1` | `width = (d0 & 0x3FFF) + 1` |
| **`d0`** | `14..27` | 14 | `height_m1` | `height = ((d0 >> 14) & 0x3FFF) + 1` |
| **`d0`** | `28..31` | 4 | `mips_m1` | `mips = ((d0 >> 28) & 0xF) + 1` (`1..10` mipmap levels) |
| **`d1`** | `0..2` | 3 | `streaming_mip_count` | Number of extra streamed RDS5 mip chunks above the base mip-tail (`0..3`, i.e., `total_chunks - 1` for multi-mip textures). |
| **`d1`** | `3..9` | 7 | `dxgi_format` | Exact standard `DXGI_FORMAT` enum (`0..127`, zero unknown formats across all 357,115 textures). |
| **`d1`** | `10` | 1 | `non_2d_flag` | `0` for standard 2D textures; `1` for Cubemaps, 3D Volumes, and 2D Arrays. |
| **`d1`** | `11..20` | 10 | `slices_or_depth_m1` | `0` for 2D; `2` for 6-face Cubemaps; `depth - 1` for 3D Volumes; `array_size - 1` for 2D Arrays. |
| **`d1`** | `21..23` | 3 | `resource_dimension` | Only 4 values game-wide: **`1`** = 2D, **`2`** = Cubemap (6 faces), **`3`** = 3D Volume, **`5`** = 2D Texture Array. |
| **`d1`** | `24..31` | 8 | `tile_mode` | **`0`** = pure 64 KB-tiled (`SW_64KB_S`, every chunk is a multiple of 16 pages, `d2[31:21] == 0`, `d3 == 0`); **non-zero** (`1..3` and `16..19` for 2D, `9..12` for Cubemaps) = 4 KB-tiled / packed-mip-tail (`SW_4KB_S`). |
| **`d2`** | `0..20` | 21 | `page_offset` | **21-bit** 4 KB (`0x1000`) page index into the decompressed `RDS5` stream (`byte_offset = page_offset * 0x1000`, addresses up to 8 GB; max observed `0x186D3E` = 6.11 GB in `ttdb_vehicles_loose_1_1.ttpf`; **0 negative deltas** across all 357,115 textures). |
| **`d2`** | `21..31` | 11 | `sub64k_chunk_pack` | Packed 4 KB page sizes of the base chunks when `tile_mode != 0`: `d2[25:21]` = exact chunk 0 size in 4 KB pages (`1..15`), `d2[30:26]` = chunk 1 page code (`2, 4, 8` verbatim; `11` for 16p), `d2[31]` = multi-chunk flag. |
| **`d3`** | `0..31` | 32 | `mip_align_pack` | Non-zero only for multi-chunk textures with sub-64 KB mips (`tile_mode != 0` and `streaming_mip_count >= 2`). Upper bits **`d3[31:21]` = `(-total_pages) % 16`** = exact 4 KB-to-64 KB GPU virtual-memory alignment padding in 4 KB pages (e.g. `512×512` BC7 86p → `(-86)%16 = 10 = 0x150>>5`; `512×1024` BC1 87p → `9 = 0x130>>5`; `1024×256` BC5 88p → `8 = 0x110>>5`). |

### Xbox Scarlett Swizzle Modes in `.ttpf`

`.ttpf` uses **two** AMD RDNA2 / Xbox Scarlett standard swizzle modes (both without pipe/bank XOR), selected directly by `d1[31:24]` (`tile_mode`):

1. **`tile_mode != 0` → `ADDR_SW_4KB_S` (4 KB tiles):** Verified on `pack\core_restofworld001\data\ttdb\ui\ttdb_ui.ttpf[0,2]` (`256×256` BC3, 64 KB): `4KB_S` yields seamless 4 KB tile seams (`H=2.2, V=3.7`) vs `64KB_S` (`H=21.6, V=84.7`).
2. **`tile_mode == 0` → `ADDR_SW_64KB_S` (64 KB tiles):** Verified on `data\ttdb\graphics\ttdb_graphics.ttpf[81]` (`1024×1024` BC4, 512 KB, Zlib) and `data\ttdb\ui\ttdb_ui.ttpf[16,51,53]` (`512×512` BC1, Zlib): `64KB_S` drops the 64 KB vertical seam discontinuity from `62.41` (`4KB_S`) down to `8.30`, and beats pipe/bank XOR variants.

Use [tools/ttpf_inspect.py](../tools/ttpf_inspect.py) to inspect or extract Zlib-compressed textures as deswizzled DX10 `.dds` files:
```powershell
python tools/ttpf_inspect.py D:\Games\GTA6\data\ttdb\graphics\ttdb_graphics.ttpf summary
python tools/ttpf_inspect.py D:\Games\GTA6\data\ttdb\graphics\ttdb_graphics.ttpf extract-dds --index 81
```

### Game-Wide `DXGI_FORMAT` Distribution (All 357,115 Textures)

| Value | `DXGI_FORMAT` | Count |
| :--- | :--- | ---: |
| `71` | `DXGI_FORMAT_BC1_UNORM` | 174,674 |
| `72` | `DXGI_FORMAT_BC1_UNORM_SRGB` | 82,177 |
| `98` | `DXGI_FORMAT_BC7_UNORM` | 52,612 |
| `99` | `DXGI_FORMAT_BC7_UNORM_SRGB` | 25,226 |
| `83` | `DXGI_FORMAT_BC5_UNORM` | 6,904 |
| `80` | `DXGI_FORMAT_BC4_UNORM` | 4,656 |
| `78` | `DXGI_FORMAT_BC3_UNORM_SRGB` | 3,880 |
| `77` | `DXGI_FORMAT_BC3_UNORM` | 3,045 |
| `28` | `DXGI_FORMAT_R8G8B8A8_UNORM` | 1,774 |
| `95` | `DXGI_FORMAT_BC6H_UF16` | 1,000 |
| `54` | `DXGI_FORMAT_R16_FLOAT` | 947 |
| `65` | `DXGI_FORMAT_A8_UNORM` | 121 |
| `87` | `DXGI_FORMAT_B8G8R8A8_UNORM` | 50 |
| `96` | `DXGI_FORMAT_BC6H_SF16` | 25 |
| `61` | `DXGI_FORMAT_R8_UNORM` | 8 |
| `11` | `DXGI_FORMAT_R16G16B16A16_UNORM` | 5 |
| `91` | `DXGI_FORMAT_B8G8R8A8_UNORM_SRGB` | 4 |
| `10` | `DXGI_FORMAT_R16G16B16A16_FLOAT` | 3 |
| `74` | `DXGI_FORMAT_BC2_UNORM` | 2 |
| `29` | `DXGI_FORMAT_R8G8B8A8_UNORM_SRGB` | 2 |

Other per-texture distributions (V4):
- `tile_mode`: 0 ×39,272; 1 ×70,480; 2 ×195,863; 3 ×50,800; 9 ×90; 10 ×75; 11 ×122; 12 ×280; 16 ×11; 17 ×17; 18 ×94; 19 ×11.
- Dimension: 2D ×356,402; cube ×567; 2D array ×143; 3D ×3.
- Keys: 357,115 textures, 357,067 unique `atHash64` keys; 48 keys appear in two files (mostly `interiors_k_3` ↔ `maps_k'_7` pairs, and `data\ttdb\vfx` ↔ `pack\core_restofworld\...\vfx`).

---

## Verification

All commands are read-only. Run them from the repo root.

**V1–V4. Whole-install survey** (all 57 files, about 45 s):
```
python -B tools/ttpf_inspect.py survey D:\Games\GTA6
```
Output summary:
- V1: `Files: 57; bytes on disk: 62,217,061,888; RDS5 version byte: {22: 57}; ETPF version: {0x27A: 57}; sorted hashes: 57/57`; `Textures: 357,115; unique atHash64 keys: 357,067; keys present in 2 files: 48`.
- V2: the `Chunks per codec -> owning texture DXGI format` block matches the codec table above; `Stored (0x00) chunks with compressed size == uncompressed size: {True: 5}`; `0x20: 78 da x3393`, and no `78 da` under `0x18`/`0x1C`.
- V3: `Chunk table: last non-zero entry offset == file size: 54/57; trailing all-zero u64 entries per file: {0: 3, 1: 54}`.
- V4: the `DXGI formats (textures)`, `tile_mode` and `dimension` lines match the tables above.

The default folder is `<game-dir>\data\ttdb` (46 files): `Files: 46; bytes on disk: 61,010,246,912`, `Textures: 352,461; unique atHash64 keys: 352,417; keys present in 2 files: 44`, trailing zero entry in 44/46.

**V5. One file:**
```
python -B tools/ttpf_inspect.py D:\Games\GTA6\data\ttdb\graphics\ttdb_graphics.ttpf summary
```
Output summary: header, chunk count, codec counts by name (`ZLIB`, `BCPACK_BC7`, …), and the ETPF directory.

---

## Open questions

- BCPack bitstream format (`3x DE` / `3x DB` / ASCII-digit prefixes per BCn type). Without it, 108,607 chunks cannot be decoded with the stdlib.
- What `secondary_hashes[N]` and `extra_blob[E]` hold. **Hypothesis (research note 04, not re-verified with a repo tool):** neither is a name hash or deflate data, and the engine's directory loader does not read them.
- Research note 04 also reports engine-side behavior (RDS5 header read with a 40-bit size field, `ETPF` `version & 0x200` check, shard-name checks, per-file limits). These came from reading the executable and are not reproduced here.
