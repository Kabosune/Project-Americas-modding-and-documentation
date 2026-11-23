# TTDB / `.ttpf` (`RDS5` + `ETPF`) Tiled Texture Database Format

All **57 `.ttpf` files** under `data\ttdb\` and `pack\*\data\ttdb\` are **completely unencrypted** RAGE 9 tiled texture databases totaling:

- **Disk size:** `57.94 GB`
- **Uncompressed size:** `141.18 GB`
- **Total textures indexed:** `357,115`

They consist of two layers:

1. **`RDS5`** — Outer chunked streaming container using **Xbox Series X|S Velocity Architecture hardware decompression** (both **Zlib** and **BCPack**).
2. **`ETPF`** — Inner Embedded Texture Pack File directory describing every texture's dimensions, `DXGI_FORMAT`, 4 KB page offset, streaming mip layout, and sorted 64-bit lookup hash table.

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
| `0x20` | `100000` | **Standard Zlib** (Xbox hardware Zlib) | `78 DA` (verified across all tested chunks) |
| `0x04` | `000100` | **Xbox BCPack** (Velocity Architecture hardware BCn codec) | `31 DE` / `33 DE` / `34 DE` (2-byte BCPack header) |
| `0x14` | `010100` | **Xbox BCPack** (variant flag) | `32 DB` / BCPack stream |
| `0x18`, `0x1C` | `011000`, `011100` | Zlib / multi-tile variant | `78 DA` |

- The **`ETPF` header/directory** occupies `[index_block_count * 0x100 .. entry[0].file_offset)` and is stored **uncompressed**.
- Entry `i` describes the compressed chunk spanning `[entry[i].file_offset .. entry[i+1].file_offset)` with trailing sentinel entry at EOF (`file_offset == file_size`, `uncomp_page * 0x1000 == uncomp_size`).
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
| **`d1`** | `24..31` | 8 | `tile_mode` | **`0`** = pure 64 KB-tiled (`SW_64KB_S`, every chunk is a multiple of 16 pages, `d2[31:21] == 0`, `d3 == 0`); **non-zero** (`1..3` for 2D, `9..12` for Cubemaps) = 4 KB-tiled / packed-mip-tail (`SW_4KB_S`). |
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
python tools/ttpf_inspect.py D:\Games\GTA6\data\ttdb\graphics\ttdb_graphics.ttpf extract-dds --out %TEMP%\ttpf_out --index 81
```

### Game-Wide `DXGI_FORMAT` Distribution (All 357,115 Textures)

| Value | `DXGI_FORMAT` | Count |
| :--- | :--- | ---: |
| `71` | `DXGI_FORMAT_BC1_UNORM` | 174,659 |
| `72` | `DXGI_FORMAT_BC1_UNORM_SRGB` | 82,075 |
| `98` | `DXGI_FORMAT_BC7_UNORM` | 52,248 |
| `99` | `DXGI_FORMAT_BC7_UNORM_SRGB` | 25,226 |
| `83` | `DXGI_FORMAT_BC5_UNORM` | 6,895 |
| `80` | `DXGI_FORMAT_BC4_UNORM` | 4,656 |
| `78` | `DXGI_FORMAT_BC3_UNORM_SRGB` | 3,880 |
| `77` | `DXGI_FORMAT_BC3_UNORM` | 3,045 |
| `28` | `DXGI_FORMAT_R8G8B8A8_UNORM` | 1,767 |
| `54` | `DXGI_FORMAT_R16_FLOAT` | 946 |
| `95` | `DXGI_FORMAT_BC6H_UF16` | 905 |
| `65` | `DXGI_FORMAT_A8_UNORM` | 121 |
