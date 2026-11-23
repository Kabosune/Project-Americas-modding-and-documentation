# RAGE 9 Binary Resources (`RSC`, `pgDictionary<grcTexture>`, and `PSO`)

Even without decrypting the RPF9 TOC, RAGE 9 binary resources inside `textures.rpf`, `levels.rpf`, `data.rpf`, `anim.rpf`, `navmeshes.rpf`, `core_bvh4.rpf`, and `script.rpf` are stored **unencrypted** as zlib (`78 DA`) streams.

---

## 1. RAGE 9 `RSC` Resource Framing in RPF9

Like RDR2's RPF8, RPF9 strips the 16-byte `RSC` header into the encrypted TOC entry and leaves a **16-byte zeroed placeholder** at a 4 KB (`0x1000`) boundary:

| Offset | Content |
| :--- | :--- |
| `base + 0x00 .. 0x0F` | 16 zero bytes (`00 00 00 00 ...`) |
| `base + 0x10` | **Virtual segment** (`0x50xxxxxx` pointers) — zlib (`78 DA`) compressed. Mega-resources exceeding 128 KB (`0x20000`) split across multiple `align16`-padded zlib chunks (e.g. `textures.rpf @ 0x09049000`, 1,198 minimap blip textures: `0x20000` + `0xEEF0` virtual chunks). |
| `align16(end_of_virt)` | **Physical segment** (`0x60xxxxxx` pointers, e.g. GPU vertex/texture buffers) — 1+ zlib (`78 DA`) chunks, each zero-padded to a 16-byte boundary. Verified across **1,356 / 1,356 YTDs** in `textures.rpf` (0 alignment exceptions, 12 multi-chunk physical segments up to 32 MB = `0x2000000` per chunk, e.g. `0x00AA3000`: `0x2000000 + 0x600000 + 0x4000`). |

Internal 64-bit resource pointers use the classic RAGE segment tags:
- **`0x50000000 | offset`** → Virtual / System segment pointer
- **`0x60000000 | offset`** → Physical / Graphics segment pointer

---

## 2. RAGE 9 `pgDictionary<grcTexture>` (`.ytd`)

Verified across all **1,356 YTD dictionaries (4,447+ textures)** in `textures.rpf` (e.g. `@ 0x00002000` containing `shotgun_glass_crack_decals`, `pistol_glass_crack_decals`, `non_break_glass_decals`, `hiresdecal`, `defnormbroken`, `cracktempered`, `blank_mb`):

### `pgDictionary` Header (`0x00..0x3F`, 64 bytes)

| Offset | Size | Field | Notes |
| :--- | :--- | :--- | :--- |
| `0x00` | 8 | `vtable` | Zeroed on disk |
| `0x08` | 8 | `page_map_ptr` | `0x50xxxxxx` virtual pointer |
| `0x20` | 8 | `hashes_ptr` | `0x50xxxxxx` pointer to `uint32[count]` Jenkins hashes |
| `0x28` | 2 | `hash_count` | Number of textures in dictionary |
| `0x2A` | 2 | `hash_capacity` | Allocated capacity |
| `0x30` | 8 | `textures_ptr` | `0x50xxxxxx` pointer to `uint64[count]` pointers to `grcTexture` structs |
| `0x38` | 2 | `tex_count` | Number of textures |
| `0x3A` | 2 | `tex_capacity` | Allocated capacity |

### `grcTexture` Entry (`0x70` = 112 bytes each)

| Rel. Offset | Size | Field | Notes |
| :--- | :--- | :--- | :--- |
| `+0x00` | 8 | `vtable` | Zeroed on disk |
| `+0x08` | 4 | `element_count` | Number of allocated elements (BCn blocks or uncompressed texels) in the physical buffer. **`physical_size_bytes = element_count * bytes_per_element`** (exact match on 1,337/1,356 YTDs, 0 underflows across all 1,356 YTDs). |
| `+0x0C` | 2 | `bytes_per_element` | Block/texel size in bytes (`1`, `2`, `4`, `8`, or `16`). |
| `+0x0E` | 2 | `align_shift` | Observed `0x0008`. |
| `+0x10` | 4 | `resource_flags` | Observed `0x00000980` (4,427 textures) / `0x00000982` (20 textures). |
| `+0x18` | 8 | `physical_data_ptr` | `0x60xxxxxx` pointer into physical segment (GPU pixel data). |
| `+0x28` | 8 | `prev_or_link_ptr` | `0x50xxxxxx` virtual pointer. |
| `+0x30` | 8 | `name_ptr` | `0x50xxxxxx` pointer to string object (8-byte zeroed header followed at `+0x08` by null-terminated ASCII texture name). |
| `+0x38` | 2 | `width` | `uint16` texture width in pixels |
| `+0x3A` | 2 | `height` | `uint16` texture height in pixels |
| `+0x3C` | 2 | `depth` | `uint16` depth / array slice count (`1` for 2D, `N` for 2D array / 3D / cube array) |
| `+0x3E` | 1 | `layer_or_flag` | Observed `0x01` |
| `+0x3F` | 1 | `dxgi_format` | **Standard `DXGI_FORMAT` enum** (e.g. `0x4E` = `78` `BC3_UNORM_SRGB`, `0x63` = `99` `BC7_UNORM_SRGB`) |
| `+0x40` | 1 | `swizzle_mode` | AMD RDNA2 / Xbox Scarlett `AddrSwizzleMode` — **`0x05` (`ADDR_SW_4KB_S`)** across all 4,447 textures in `textures.rpf`. |
| `+0x42` | 1 | `mip_count` | Number of mipmap levels (`1..11`). Sub-4KB tail mips pack into a single trailing 4 KB tile (e.g. 512x512 BC7 8-mip = `0x40000 + 0x10000 + 0x4000 + 0x1000 + 0x1000 = 0x56000`). |
| `+0x60` | 1 | `dimension_flags` | Resource dimension type: `0x41` = 2D (4,270), `0x61` = 2D Array (56), `0xA3` = 3D Volume (120, e.g. `lut3d_identity` 33x33x33), `0x92` = Cubemap Array (1, `lod_gobo_cube` 32x32x156). |

### Xbox Scarlett / RDNA2 `ADDR_SW_4KB_S` (Mode `5`) Swizzle Layout

All textures in `textures.rpf` use **AMD RDNA2 4 KB Standard Swizzle (`ADDR_SW_4KB_S`, no pipe/bank XOR)** — row-major 4 KB tiles whose internal byte-offset bits interleave `(lx, ly)` element coordinates as follows:

| `bpe` | 4 KB Tile (elements) | Byte-offset bit layout (`bit 0` → `bit 11`) | Verification |
| :--- | :--- | :--- | :--- |
| `1 B` | `64 × 64` | `[x0, x1, x2, x3, y0, y1, y2, y3, x4, y4, x5, y5]` | RDNA2 `4KB_S` spec |
| `2 B` | `64 × 32` | `[b0, x0, x1, x2, y0, y1, y2, x3, y3, x4, y4, x5]` | RDNA2 `4KB_S` spec |
| `4 B` | `32 × 32` | `[b0, b1, x0, x1, y0, y1, y2, x2, y3, x3, y4, x4]` | **Exact 0 / 4,096 pixel errors** on `lut_identity` (`256×16` `B8G8R8A8_UNORM` @ `0x02263000`, padded to `256×32` = `0x8000` B) |
| `8 B` | `32 × 16` | `[b0, b1, b2, x0, y0, y1, x1, x2, y2, x3, y3, x4]` | Exact bit match on `lut_identity_hdr` (`256×16` `R16G16B16A16_FLOAT`) + seamless 4 KB boundaries on `1024×1024` BC1 (`game_arcadeshooter_playerhit`) |
| `16 B` | `16 × 16` | `[b0, b1, b2, b3, y0, y1, x0, x1, y2, x2, y3, x3]` | Seamless 4 KB tile boundaries on `1024×1024` BC3 (`non_break_glass_decals`: H interior `42.78`, 4 KB seam `42.93` vs `89.02` under `64KB_S`) |

Use [tools/ytd_scan.py](../tools/ytd_scan.py) to list or extract deswizzled DX10 `.dds` textures from `textures.rpf`:
```powershell
python tools/ytd_scan.py scan D:\Games\GTA6\textures.rpf --limit 20
python tools/ytd_scan.py extract-dds D:\Games\GTA6\textures.rpf --out %TEMP%\ytd_out --offset 0x2000
```

---

## 3. RAGE 9 `PSO` Binary Metadata (`PSIN` / `LSCH` / `LENM` / `LSNS`)

Binary metadata files in `data.rpf` (199+ in the first 16 MB), `levels.rpf`, and `anim.rpf` use an updated **RAGE 9 PSO** container with **big-endian 8-byte section headers** (`char magic[4]`, `uint32_be section_size`):

| Section | Role (compared to GTA V / RDR2 PSO) |
| :--- | :--- |
| **`PSIN`** | Instance data (serialized object payload) |
| **`LSCH`** | Little-endian Schema definitions (replaces big-endian `PSCH`) |
| **`LENM`** | Little-endian Enum definitions |
| **`LSNS`** | Little-endian String / Namespace table |
| **`LGID`** | Global ID / GUID section (`8` bytes) |
| **`LRSC`** | Resource / Relocation metadata |
| **`CHKS`** | Checksum / integrity trailer (`20` bytes) |
