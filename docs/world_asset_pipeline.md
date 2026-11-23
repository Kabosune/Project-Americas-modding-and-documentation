# GTA VI (RAGE 9) World Asset Cross-Link Pipeline & `RDS5`/`ETPF` Directory Specification

End-to-end binary linkage specification connecting GTA VI world placements (`.ymap`), archetype definitions (`.ytyp`), renderable drawables (`.ydr`), and tiled streaming textures (`.ttpf` `RDS5`/`ETPF`), verified strictly against unencrypted RPF9 and TTDB assets in `d:\Games\GTA6` (zero executables or DLLs touched).

Companion CLI tool: [tools/world_linker.py](../tools/world_linker.py).

---

## 1. End-to-End World Asset Pipeline Overview

```mermaid
flowchart LR
    YMAP[".ymap (CMapData 0DRP)<br/>CEntityDef: arch_name32 / arch_h64"] --> YTYP[".ytyp (CMapTypes 0DRP)<br/>CBaseArchetypeDef: name32 / asset_h64 / bbMin..bbMax"]
    YTYP --> YDR[".ydr (rmcDrawable RSC)<br/>name (*.#dr) + grmShaderGroup"]
    YDR --> TREF["grcTextureReference (+0x30)<br/>32-byte grcTextureName (+0x08 atHash64, +0x18 atStringHash)"]
    TREF -->|"85.4–85.5% streamed"| TTPF[".ttpf (RDS5 + ETPF)<br/>Sharded by atHash64 & mask, binary-searched in hashes_sorted[N]"]
    TREF -->|"~14.5% resident"| YTD[".ytd (textures.rpf)<br/>Shared/fallback textures (blank_ma, blank_white, ...)"]
```

---

## 2. `RDS5` / `ETPF` (`.ttpf`) Directory, Sharding & Streaming Mip Headers

Across all **57 `.ttpf` files** (`46` in `data\ttdb\**` + `11` in `pack\*\data\ttdb\**`), totaling **57.94 GiB** on disk (`141.18 GiB` uncompressed, **1,026,890 `RDS5` chunks**, **357,115 textures**, **357,067 unique `atHash64` keys**):

### 2.1 `ETPF` Hash Algorithm, 1:1 Parallel Ordering & Sharding Rule

1. **Hash Algorithm (`hashes_sorted[N]`):**
   - Empirically verified as **`atHash64(name) = MurmurHash3_x64_128(name.lower().encode("utf-8"), seed=0).h1`** (same algorithm as PSO `0x4F` `ATHASHSTRING64`).
   - Verified via **669** exact plaintext string matches from harvested XML/shader/texture identifiers (e.g., `INFO_MRSH` → `0x003AB1B4158C824D` at `ttdb_graphics.ttpf[0]`, `AD_SCOO` → `0x0074FB2A5C064239` at `ttdb_graphics.ttpf[1]`) and **26,223+** exact 64-bit hits from `.ydr` shader `grcTextureReference` tables.
2. **1:1 Parallel Layout (`TextureDesc[i]` ↔ `hashes_sorted[i]`):**
   - `hashes_sorted[N]` at `ETPF + 0x10 + 16*N` is **strictly ascending in 57 / 57 `.ttpf` files**, enabling direct $O(\log N)$ binary search.
   - The TTDB compiler sorts textures by `atHash64` *before* packing pages into the `RDS5` stream, so `TextureDesc[i].page_offset` is monotonically increasing and index `i` maps directly 1:1 to `TextureDesc[i]` and `hashes_secondary[i]`.
3. **Deterministic File Sharding (`36 / 36` Sharded Files = 100.0% Exact):**
   - Every multi-shard database named `<base>_<k>_<mask>.ttpf` (e.g., `ttdb_maps_0_7.ttpf..ttdb_maps_7_7.ttpf`, `ttdb_terrain_0_7.ttpf..7_7.ttpf`, `ttdb_interiors_0_3.ttpf..3_3.ttpf`, `ttdb_terrain_image_based_0_1.ttpf..1_1.ttpf`) shards strictly by the low bits of `atHash64`:
     ```text
     shard_index = atHash64 & shard_mask    # verified 0 mismatches across 36/36 sharded files
     ```
4. **Trailing `extra_blob[E]` (`ETPF + 0x10 + 32*N`):**
   - Always 16-byte aligned (`E % 16 == 0` in 57/57 files) and zero-padded to the 4 KB boundary before `RDS5` chunk 0.
   - Average size per texture (`E / N`) ranges from `16.0 B` (`platform.ttpf`, `N=1, E=16`) and `18.68 B` (`ttdb_graphics.ttpf`, short UI/ad names) to `30.58 B` (`ttdb_maps_0_7.ttpf`) and `47.47 B` (`decorations_0_3.ttpf`, long ped decoration names) with uniform high entropy — consistent with a 16-byte block-encrypted string/metadata table (not needed for hash lookup or pixel extraction).

### 2.2 Hex-Backed `ETPF` & `RDS5` Mip/Tile Chunk Mapping

Every texture in `ETPF` starts on an **exact `RDS5` chunk boundary** (`0` unaligned starts across all `17,773` textures in `ttdb_maps_0_7.ttpf` and all `912` textures in `ttdb_graphics.ttpf`).

For a texture at `[page_offset .. page_offset + page_span)`:
- Binary-searching `RDS5` chunk table entries on `uncomp_page = (q >> 30) & 0x3FFFFF` yields the exact chunk sequence `[c_0, c_1, ..., c_m]` stored **smallest mip-tail first** and **full-resolution mip 0 last**.
- For 2D textures, `len(chunks) - 1 == streaming_mip_count` (`d1[2:0]`). For 2D arrays / 3D volumes (`dim_type` `3` or `5`, `tile_mode == 0`), each 64 KB slice occupies its own 16-page chunk (e.g., `ttdb_graphics.ttpf[78]`, `256×256` BC5 64-slice volume → `64 × 16p = 1,024p`).

#### Concrete Hex-Verified Lookup Examples

| Query / Source | `atHash64` | `.ttpf` File & Index | Dims / Mips / Format | Swizzle / `d2_pack` / `d3` | `RDS5` Chunks (Pages & Codec) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `INFO_MRSH` | `0x003AB1B4158C824D` | `data\ttdb\graphics\ttdb_graphics.ttpf[0]` | `32×32`, m=2, `R8G8B8A8_UNORM` | `4KB_S` (`tm=1`), `d2p=0x000`, `d3=0x0` | `[1p]` (`0x0000F100`, 1,413 B, `ZLIB`) |
| `AD_SCOO` | `0x0074FB2A5C064239` | `data\ttdb\graphics\ttdb_graphics.ttpf[1]` | `64×32`, m=2, `R8G8B8A8_UNORM` | `4KB_S` (`tm=1`), `d2p=0x000`, `d3=0x0` | `[2p]` (`0x0000F700`, 2,462 B, `ZLIB`) |
| `ap_04_bridge_05_detail.#dr` | `0x9BF85C063EEBEC40` | `data\ttdb\terrain\ttdb_terrain_0_7.ttpf[5426]` | `1024×512`, m=6 (sm=3), `BC7_UNORM_SRGB` | `4KB_S` (`tm=2`), `d2p=0x504` (`c0=4p,c1=8,lg=1`), `d3=0x00900106` (`pad=4p = (-172)%16`) | `[4p, 8p, 32p, 128p]` (total `172p`, `0x62EA4000..`, `ZLIB`) |
| `a_bfyb01_bangforyourbuck_ground_lvl1_dtl.#dr` | `0x239E561341E59B20` | `data\ttdb\terrain\ttdb_terrain_image_based_0_1.ttpf[223]` | `1024×1024`, m=7 (sm=3), `BC7_UNORM` | `64KB_S` (`tm=0`), `d2p=0x000`, `d3=0x0` | `[16p, 16p, 64p, 256p]` (total `352p`, `0x0FB8EB00..`, `ZLIB`) |

---

## 3. Binary Linkage Fields: `.ymap` → `.ytyp` → `.ydr` → `.ttpf`

### 3.1 `.ymap` (`CMapData`, `0xD3593FA6`) → `.ytyp` (`CMapTypes`, `0xD98BB561`)

Both `.ymap` and `.ytyp` are stored as paged-zlib `0DRP` (`PRD0`) resources in `levels.rpf` and pack world RPFs (`shared_minigame000.rpf`, `story000.rpf`). Note that `data.rpf` contains `0` `CMapTypes` / `CMapData` (`11,859` other `0DRP` resources, primarily localization tables).

- **`CMapData` (`0xD3593FA6`, 1,120 B):**
  - `+0x008`: `name` (`uint32` `atStringHash`), `+0x010`: `h64` (`uint64` `atHash64`)
  - `+0x090/+0x0A0`: `streamingExtentsMin/Max` (`VEC3V`), `+0x0B0/+0x0C0`: `entitiesExtentsMin/Max` (`VEC3V`)
  - `+0x0D0`: `entities` (`ARRAY_ATARRAY` of `CEntityDef` or derived `0xBA049770` 368 B / `0x7C475B5D` 416 B)
- **Entity Placement Base Layout (`CEntityDef` `0xCE501483` 144 B, `0xBA049770` 368 B, `0x7C475B5D` 416 B):**
  - `+0x008`: `guid` (`uint64`)
  - `+0x010`: `rotation` (`float[4]` quaternion)
  - **`+0x020`: `arch_h64` (`uint64` `atHash64` — links to `CBaseArchetypeDef +0x008`)**
  - `+0x038`: `position` (`float[3]` world XYZ)
  - **`+0x044`: `arch_name32` (`uint32` `atStringHash` — links to `CBaseArchetypeDef +0x078`)**
  - `+0x048`: `flags`, `+0x054/+0x058`: `scaleXY/scaleZ`, `+0x05C`: `parentIndex` (`int16`), `+0x060`: `lodDist` (`float`), `+0x07E`: `lodLevel` (`uint8`)

### 3.2 `.ytyp` (`CMapTypes`, `0xD98BB561`) → `.ydr` (`rmcDrawable`)

- **`CMapTypes` (`0xD98BB561`, 80 B):**
  - `+0x018`: `archetypes` (`ARRAY_ATARRAY` of `POINTER64` → `CBaseArchetypeDef` `0x82D6FC83`, 184 B)
  - `+0x028`: `name` (`uint32` `atStringHash`)
- **`CBaseArchetypeDef` (`0x82D6FC83`, 184 B):**
  - **`+0x008`: `asset_h64` (`uint64` `atHash64(stem)`)** — matches `rmcDrawable` name stem (`*.#dr` without `.#dr`)
  - `+0x010`: `txd_h64` (`uint64`, `ns=0x02`), `+0x018`: `dd_h64` (`uint64`, `ns=0x06`), `+0x020`: `phys_h64` (`uint64`, `ns=0x03`)
  - `+0x038`: `lodDist` (`float`), **`+0x040/+0x04C`: `bbMin/bbMax` (`float[3]`)** — matches `rmcDrawable +0x30/+0x40` to `< 0.0005 m`
  - **`+0x078`: `name32` (`uint32` `atStringHash(stem)`)**, `+0x084`: `assetType` (`1`=Fragment, `2`=Drawable, `3`=DrawableDict), `+0x088`: `assetName32`

### 3.3 `.ydr` (`rmcDrawable`) → `.ttpf` (`RDS5`/`ETPF`) Texture Bridge

Verified by hex-dumping `levels.rpf @ 0x01C5F17000` (`ap_04_bridge_05_detail.#dr`):

1. `rmcDrawable +0x10` → **`grmShaderGroup*`** (`0x50001D70`)
2. `grmShaderGroup +0x10` → **`grmShader**`** (`0x50002030`), `+0x18`: `uint16 shader_count, capacity` (`3, 3`)
3. Each **`grmShader`** (64 B, e.g. `0x50001DF0`):
   - `+0x00`: `uint32 shader_hash` (`0xD41DDCC3`), `+0x04`: `0x6D657461` (`"atem"` marker)
   - `+0x10`: **`grcTextureReference**`** (`0x50000BE8`) — array of pointers to texture references (`0` for unbound sampler slots)
4. Each **`grcTextureReference`** (80 B / `0x50` B stride, e.g. `0x50001500`):
   - `+0x10`: `0x00000980` (`grcTexture` reference flags)
   - `+0x30`: **`grcTextureName*`** (`0x500020A0`)
5. **`grcTextureName` (32 B / `0x20` B stride, e.g. `0x500020A0`):**

```text
# levels.rpf @ 0x01C5F17000 (ap_04_bridge_05_detail.#dr), virt +0x20A0:
+0x00: 75 20 00 50 00 00 00 00  -> ptr64 empty/inline string (0x50002095)
+0x08: 40 EC EB 3E 06 5C F8 9B  -> uint64 atHash64 = 0x9BF85C063EEBEC40  (ttdb_terrain_0_7.ttpf[5426])
+0x10: 06 00 00 00 00 00 00 00  -> uint64 namespace = 6 (TTDB/texture namespace)
+0x18: 56 3C 27 DB 00 00 00 00  -> uint32 atStringHash = 0xDB273C56
```

The ~14.5% of `.ydr` `grcTextureName` hashes not present in any `.ttpf` file resolve to **resident `.ytd` fallback textures** in `textures.rpf` (verified via `hash_resolver.py`: `0xAA3EEFF23A15DC75` = `blank_ma`, `0x1E2C9340E14A7D07` = `blank_white`, `0x8017FC8D8F665CD6` = `blank_terrain_ma`).

---

## 4. Measured Cross-Link Hit Rates

| Archive & Scope | `.ytyp` (`Archetypes`) | `.ymap` (`Entities`) | `.ydr` (`With TTDB Hits`) | `.ymap` → `.ytyp` (32b & 64b) | `.ytyp` → `.ydr` | `.ydr` TexRef → `.ttpf` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`shared_minigame000.rpf`** *(full 773 MB scan)* | `27` (`5,584`) | `678` (`20,224`) | `849` (`844 / 844 = 100%`) | **`20,185 / 20,224` (`99.8%`)** | `942 / 5,584` (`16.9%`*) | **`22,761 / 26,632` (`85.5%`)** |
| **`levels.rpf`** *(120 × 512 KB = 60 MB sample of 70.92 GiB)* | `7` (`3,308`) | `81` (`432`) | `94` (`94 / 94 = 100%`) | `11 / 432` (`2.5%`†) | `0 / 3,308` (`0.0%`†) | **`3,462 / 4,055` (`85.4%`)** |

\*Remaining archetypes in `shared_minigame000.rpf` reference `.ydd` drawable dictionaries, `.yft` fragments, uncompressed `RSC8` drawables, or shared props located in `levels.rpf`.  
†In a 0.08% random slice of the 70.92 GiB `levels.rpf`, `.ymap`, `.ytyp`, and `.ydr` resources sit in separate streaming sectors; `.ydr` → `.ttpf` resolution remains **85.4%** across every sampled drawable.

---

## 5. Concrete Traced End-to-End Entity Chains (`shared_minigame000.rpf`)

1. **`a_bfyb01_bangforyourbuck_ground_lvl1_dtl.#dr`**
   - **`.ymap`** `0x01EB71000` (`name32=0x024084FE`) → `CEntityDef` at `pos=(-9986.854, -2342.558, 15.393)`, `arch32=0x54DC4095`, `arch64=0xD0555D67AB96D648`
   - **`.ytyp`** `0x01EC8C000` → `CBaseArchetypeDef` `txd64=0x1390B205A565322D`, `bb=(-47.416, -25.742, -5.625)..(47.416, 25.742, 5.625)` (**AABB match error = `0.00026 m`**)
   - **`.ydr`** `0x01597A000` → `2` shaders, `21` tex refs, **`20 / 21` (95.2%) in TTDB**:
     - `data\ttdb\terrain\ttdb_terrain_image_based_0_1.ttpf[223]` (`1024×1024` m=7 `BC7_UNORM`, `page=0x1CC27`, `+352p`, `h64=0x239E561341E59B20`)
     - `data\ttdb\terrain\ttdb_terrain_7_7.ttpf[7730]` (`1024×1024` m=7 `BC7_UNORM`, `page=0xE4A27`, `+352p`, `h64=0xD978ECB5D3E2A1DF`)
     - `data\ttdb\terrain\ttdb_terrain_2_7.ttpf[8146]` (`1024×1024` m=1 `BC1_UNORM`, `page=0xEB23B`, `+128p`, `h64=0xDF5AD6085BCAD482`)
2. **`a_bfyb01_lgs_lvl1_bits.#dr`**
   - **`.ymap`** `0x01EB71000` → `CEntityDef` at `pos=(-10010.485, -2343.916, 13.448)`, `arch32=0xB957B163`, `arch64=0x4ACB2E24DCAFB31E`
   - **`.ytyp`** `0x01EC8C000` → `CBaseArchetypeDef` (**AABB match error = `0.00049 m`**)
   - **`.ydr`** `0x015999000` → `6` shaders, `38` tex refs, **`34 / 38` (89.5%) in TTDB** (`ttdb_terrain_{0,3,4,7}_7.ttpf`, `1024×512` `BC1`/`BC7`)
3. **`a_bfyb_01_cables_00.#dr`**
   - **`.ymap`** `0x01EB71000` → `CEntityDef` at `pos=(-9944.283, -2351.025, 20.278)`, `arch32=0x65CE1DC7`, `arch64=0xB361D7B5A93E5A44`
   - **`.ytyp`** `0x01EC8A000` → `CBaseArchetypeDef` (**AABB match error = `0.00011 m`**)
   - **`.ydr`** `0x015E00000` → `5` shaders, `7` tex refs, **`7 / 7` (100.0%) in TTDB** (`ttdb_maps_{0,1,2,5}_7.ttpf`, `64×1024` `BC1`)

---

## 6. CLI Usage ([tools/world_linker.py](../tools/world_linker.py))

```powershell
# 1. Index & verify all 57 RDS5/ETPF .ttpf files (sorting + 36/36 sharding checks)
python -B tools/world_linker.py ttdb-index --game-dir d:\Games\GTA6 --list-files

# 2. Direct binary-search lookup by plaintext name or 64-bit atHash64 (prints exact RDS5 chunks)
python -B tools/world_linker.py ttdb-lookup INFO_MRSH AD_SCOO 0x9BF85C063EEBEC40 0x239E561341E59B20

# 3. Scan CMapTypes (.ytyp) archetypes and CMapData (.ymap) placements in levels.rpf
python -B tools/world_linker.py ytyp-scan d:\Games\GTA6\levels.rpf --sample-regions 120 --limit 10
python -B tools/world_linker.py ymap-scan d:\Games\GTA6\levels.rpf --sample-regions 120 --limit 10

# 4. End-to-end cross-link trace (.ymap -> .ytyp -> .ydr -> .ttpf)
python -B tools/world_linker.py trace d:\Games\GTA6\pack\shared_minigame000\shared_minigame000.rpf --limit 5
python -B tools/world_linker.py trace d:\Games\GTA6\levels.rpf --sample-regions 120 --limit 5
```
