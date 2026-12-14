# TTDB / `.ttpf` (`RDS5` + `ETPF`) Tiled Texture Database Format

> **Tool:** [`tools/ttpf_inspect.py`](../tools/ttpf_inspect.py) (`summary`, `survey`, `etpf`, `names`, `decompress`, `extract-dds`)
> **Data:** [`tools/data/ttdb_texture_names.tsv`](../tools/data/ttdb_texture_names.tsv): resolved texture names (names and `atHash64` keys only, no texture data)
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

### Changes in T068 (what changed and why)

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| `secondary_hashes`: "secondary/content hashes", "0 duplicates across all 57 files". | **Not unique:** 357,113 distinct values for 357,115 entries. Two values occur twice, both at index 0 and 1 of `interiors\ttdb_interiors_0_3` and `ttdb_interiors_2_3`, on different textures. **Not a content hash** (and not a name hash). | V6. A texture with the same key in two files never has the same h2 (0/48), even when its descriptor and stored bytes are identical (45 pairs). |
| `extra_blob`: "metadata/hash blob". | Size behaves like a packed name table. **Hypothesis:** NUL-terminated texture names, padded to 16 B, obfuscated or encrypted. | V7: bounds from the resolved names. |
| Directory "zero-padded to 4 KB before chunk 0". | Padded to whole 4 KB pages **counted from the `ETPF` start** (55/57), not from file offset 0 (chunk 0 is 4 KB-aligned in the file in only 5/57). | V6. |
| 673 texture names known (research note 04). | 17,414 keys have a hash-checked name (4.9% of unique keys). The list is kept outside the repo; naming patterns and counts are in [Names](#texture-names-t068). | V7. |

### Changes in T070 (what changed and why)

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| The 17,414-name list stays in the research folder, outside the repo. | The list is in the repo as `tools/data/ttdb_texture_names.tsv` (17,420 rows, 17,414 keys). `hash_resolver.py` loads it for reverse `atHash64` lookups, `ttpf_inspect.py etpf --names` checks it by default, and `ttpf_inspect.py names` rebuilds and extends it. | The owner approved committing the hash-to-name list. Every row was re-verified before the commit: 0 of 17,420 failed (V8). |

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
| `+0x10 + 24*N` | `8 * N` | `uint64 secondary_hashes[N]` | Parallel 64-bit values ("h2"). Not a function of the name, the texel data or the descriptor (see [Secondary hashes](#secondary_hashes-h2-t068)). 357,113 distinct values over 357,115 entries (V6). |
| `+0x10 + 32*N` | `E` | `uint8 extra_blob[E]` | Trailing high-entropy blob; `E % 16 == 0` and the blob starts 16-aligned in **57 / 57** files (V6). **Hypothesis:** an obfuscated packed name table ([extra_blob](#extra_blob-t068)). The directory (`16 + 32*N + E` bytes from the `ETPF` magic) is zero-padded to whole 4 KB pages counted from `ETPF`: `chunk0 − etpf_off == align4K(16 + 32*N + E)` in **55 / 57** (V6). |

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
- Keys: 357,115 textures, 357,067 unique `atHash64` keys; 48 keys appear in two files: interiors ↔ maps ×29, maps ↔ terrain ×13, `pack\core_restofworld` ↔ vfx ×4, maps ↔ vehicles ×1, peds ↔ peds ×1 (V6). 46 of the 48 have the same descriptor (`d0`, `d1`, `d3`) in both files, and 45 of those 46 have byte-identical stored chunks.

---

## `ETPF` secondary hashes, `extra_blob` and names (T068)

### `secondary_hashes` (h2) (T068)

- **Not a function of the name.** The 48 keys that appear in two files have a different h2 in each file: 0/48 equal (V6). Any function of the name alone would give the same value.
- **Not a function of the texel data or descriptor.** 45 of those pairs have the same descriptor and byte-identical stored chunks, yet different h2 values (V6).
- **Not unique.** Two h2 values occur twice (V6):
  - `0x47580380A6715F38`: `interiors\ttdb_interiors_0_3.ttpf[0]` (h1 `0x0016B0320E9F015C`, 1024×1024) and `ttdb_interiors_2_3.ttpf[0]` (h1 `0x000F720FD2D027A2`, 1024×512);
  - `0xE812595AFEFCB889`: index 1 of the same two files (1024×1024 and 1024×512).

  Different keys, sizes and contents share the value, at the same index in both files. **Hypothesis:** h2 is a per-entry value from a per-file process that starts from the same state in these two shards (for example a chained IV or nonce tied to the encrypted names), not a lookup hash.
- Research note 10 also reports brute-force hash searches (about 5.6 M comparisons across 64-bit and 32-bit name, content, parameter and `h1` hash families) with 0 hits. Those scripts were not ported, so the result is cited, not re-verified.

### `extra_blob` (T068)

- `E % 16 == 0` in 57/57 files; `E ≥ 16·N` in 57/57; `E/N` ranges from 16.00 (`ui\platform.ttpf`, N = 1) to 57.84 (`props\octa_imposters.ttpf`) (V6). By folder: graphics 18.7, terrain 21.3, maps 30.5, props 34.5, interiors 34.6, vehicles 43.5, peds 44.1 B per texture.
- With the resolved names (V7), `E` fits a packed name table and not the two other layouts that were proposed:
  - `ttdb_graphics.ttpf`: N 912, 773 names known, E 17,040. The known names take Σ(len+1) = 14,394 B, which leaves 19.04 B per unknown name against 18.62 B per known name. A "16 B record per texture + names" layout would need 16·912 + 14,394 > E, so it does not fit.
  - `ui\platform.ttpf`: its single key resolves to `controller` (11 B with the NUL), and E = 16.
  - All 41 files with at least one known name pass the packed bound (known names + 2 B per unknown ≤ E).
- **Hypothesis (strong):** `extra_blob` is a NUL-terminated name table, padded to 16 B and encrypted or obfuscated (its bytes look random). The repo does not decrypt it.

### Texture names (T068)

- 17,414 keys have a name whose `atHash64` (`hash_resolver.at_hash64`: MurmurHash3 x64 h1, lower-case, seed 0) equals the key at the stated file and index: 17,420 rows, 0 wrong hashes, 0 position errors (V7). That is 4.9% of the 357,067 unique keys.
- By folder: props 10,753, maps 3,116, terrain 1,384, graphics 773, interiors 709, ui 456, `pack\story000` 147, `pack\shared_minigame000` 21, vehicles 20, lighting 13, peds 10, weapons 4, vfx 4, `pack\core_restofworld` 4.
- By naming pattern (V7; the pattern rules are `NAME_KINDS` in `ttpf_inspect.py`):

  | Pattern | Keys | Shape |
  | :--- | ---: | :--- |
  | Prop material maps | 11,879 | `prop_<model>_nm` / `_ma` / `_mb` (almost no diffuse `_d`) |
  | Map / interior area atlases | 2,202 | `<AREA><NN>_<TYPE>_<n>_<part>[_BESPOKE]_lod_{nm,ma}` |
  | Terrain grid tiles | 1,541 | `{n,s}NN_{w,e}NN_{nm,tint}`, `…_lod_nm` (the terrain tile names of `docs/bvh_raytracing_packs.md`) |
  | Video / screen / billboard | 576 | the `graphics` textures carry the basenames of the Bink videos registered in story000's `BINK_FILE` changesets |
  | UI | 364 | `REGION_*_GLOW`, `CONTACT_*`, `WEAPONSPEC_*_DEFAULT`, … |
  | Map screens / decals | 270 | `le_screen_*`, `LO_*`, `MA_*` |
  | Other | 582 | |

- **Hypothesis:** `_ma` / `_mb` are packed material maps (albedo plus extra channels, and roughness / metal / AO). Confirming it needs one decoded texture per suffix.
- **The name list is in the repo (T070):** [`tools/data/ttdb_texture_names.tsv`](../tools/data/ttdb_texture_names.tsv). It holds names and keys only, no texture data.

#### The name list file (T070)

UTF-8, LF line ends, tab-separated, one header line, then one row per `ETPF` directory entry that has a name. Rows are sorted by key, then file, then index.

| Column | Meaning |
| :--- | :--- |
| `hash64` | the entry's `atHash64` key (`textures_hashes[N]`), 16 upper-case hex digits |
| `name` | the texture name; `hash_resolver.at_hash64(name)` equals `hash64` |
| `ttpf_file` | the `.ttpf` file, relative to the game folder, forward slashes |
| `index` | the entry's index in that file's `ETPF` directory |
| `folder` | `ttdb` sub-folder (`props`, `maps`, …), or `pack/<pack>` for pack files (`ttpf_inspect.ttpf_folder`) |

17,420 rows and 17,414 distinct keys: 6 keys sit in two files and get one row per file. No two names share a key.

**How it was built.** T068 hashed about 600 M candidate names from a 2.51 M-string dictionary (exe string tables, the hash-resolver cache, pack XMLs, the PS5 package lists, community tool sources, repo docs) and from naming patterns: model name × material suffix (`_nm`, `_ma`, `_mb`, …), terrain grid tiles, area atlases, mutations and suffix swaps. A name was kept when its `atHash64` equalled a key in one of the 57 `ETPF` directories. With 357k keys the expected number of false 64-bit matches is about 10⁻⁵. T070 re-verified every row with `ttpf_inspect.py names` and wrote the sorted file (V8).

**Regenerate or extend.** `ttpf_inspect.py names` reads only `.ttpf` headers, chunk tables and `ETPF` directories (no texture data). It re-checks every row of the `--from` lists (default: the repo file): the name must hash to the key, and the key must be at that file and index. It drops rows that fail and prints the count. Then it hashes the `--candidates` names (plain text, one per line) and keeps those whose key is in any file. Each kept name gets one row per directory entry that holds its key. The command writes the sorted list to `--out`:
```
python -B tools/ttpf_inspect.py names --candidates my_names.txt --out tools/data/ttdb_texture_names.tsv
```
Without `--out` it only prints the counts. Review the diff before committing: rows are only added for names whose key is in the game files.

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

**V6. ETPF directory checks** (all 57 files, about 5 s):
```
python -B tools/ttpf_inspect.py etpf
```
Output summary:
- `Files: 57; directory entries: 357,115`
- `secondary_hashes: distinct 357,113 of 357,115; values occurring more than once: 2`, then the two values with their file, index, h1 and size.
- `atHash64 keys: unique 357,067; keys in more than one file: 48 (occurrences 96)`; `same h2 in both files: 0/48; same descriptor (d0, d1, d3): 46/48; byte-identical compressed chunks (of those): 45/46`; `folder pairs: interiors<->maps x29, maps<->terrain x13, pack/core_restofworld<->vfx x4, maps<->vehicles x1, peds<->peds x1`
- `extra_blob: E % 16 == 0 in 57/57; blob start 16-aligned in 57/57; E >= 16*N in 57/57`
- `Directory padding: chunk0 - etpf_off == align4K(16 + 32*N + E) in 55/57; chunk0 4 KiB-aligned in the file in 5/57; padding all zero in 57/57; padding bytes 176..4032`; the 2 others are `maps\ttdb_maps_0_7.ttpf` and `vfx\ttdb_vfx.ttpf`.
- `E/N: min 16.00 (data/ttdb/ui/platform.ttpf), max 57.84 (data/ttdb/props/octa_imposters.ttpf)` and the per-folder `E/N` line.

**V7. Name list check** (T068 ran it on the research list; T070 gives the same output on the repo list with `--names` alone):
```
python -B tools/ttpf_inspect.py etpf --names D:\GTA6-work\research-2026-12-14\work-ttdb2\ttdb_names_resolved.tsv --limit 0
```
Output summary: `Names: rows confirmed 17,420 (hash and position); distinct keys 17,414 (4.9% of unique keys); wrong hash 0; key not at file/index 0`, the folder and naming-pattern lines above, and one bound line per named file (41 files, all `packed names fit ... True`). For `ttdb_graphics.ttpf`: `N 912, named 773, E 17,040; sum(len+1) known 14,394; ... 16 B/texture + names fit: False; avg bytes left per unknown 19.04 vs known avg 18.62`. Spot check: `python -B tools/hash_resolver.py lookup controller` gives `0xA55E8BE9366FB118`, the only key of `ui\platform.ttpf`.

**V8. Repo name list re-verification and rebuild** (T070, about 10 s):
```
python -B tools/ttpf_inspect.py names --from D:\GTA6-work\research-2026-12-14\work-ttdb2\ttdb_names_resolved.tsv --out D:\GTA6-work\T070\from_research.tsv
python -B tools/ttpf_inspect.py names --out D:\GTA6-work\T070\ttdb_texture_names.tsv
fc /b tools\data\ttdb_texture_names.tsv D:\GTA6-work\T070\ttdb_texture_names.tsv
python -B tools/ttpf_inspect.py etpf --names --limit 0
```
Output summary: both `names` runs print `Files: 57; directory entries: 357,115`, `rows 17,420; passed 17,420; failed 0 (wrong hash 0, key not at file/index 0)` and `Names in: 17,414; placed rows 17,420; distinct keys 17,414; names with no key in any file 0; extra names for an already named key 0`. The first run builds the repo file from the T068 research list; the second rebuilds it from the repo file, and `fc` reports no differences. `etpf --names` (default: the repo list) prints the same `Names:` line as V7. The offline test `python -B -m unittest tests.test_t070_texture_names` checks, without the game, that every row's name hashes to its key, that the rows are sorted, and that each entry and each key appears only once.

**V5. One file:**
```
python -B tools/ttpf_inspect.py D:\Games\GTA6\data\ttdb\graphics\ttdb_graphics.ttpf summary
```
Output summary: header, chunk count, codec counts by name (`ZLIB`, `BCPACK_BC7`, …), and the ETPF directory.

---

## Open questions

- BCPack bitstream format (`3x DE` / `3x DB` / ASCII-digit prefixes per BCn type). Without it, 108,607 chunks cannot be decoded with the stdlib.
- What `secondary_hashes[N]` is. It is per file and per entry (V6); which routine reads it, and why `interiors_0_3` and `interiors_2_3` share it at entries 0–1 only, is unknown.
- Whether `extra_blob[E]` is the name table (V7 bounds fit it; the content is not readable). Its order (h1 order, page order or neither) cannot be checked without decryption, which is out of scope.
- The 2/57 files that break the 4 KB-from-`ETPF` padding rule (`maps_0_7`, `vfx`).
- More names: about 340,000 keys are still unknown. Likely sources: `.ytyp` / `.ymap` archetype names (props are about 25% covered), ped component names, vehicle model × livery names.
- Research note 04 also reports engine-side behavior (RDS5 header read with a 40-bit size field, `ETPF` `version & 0x200` check, shard-name checks, per-file limits). These came from reading the executable and are not reproduced here.
