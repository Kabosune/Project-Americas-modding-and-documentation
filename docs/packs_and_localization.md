# Remaining Pack Archives, RAGE 9 Localization (`PRD0`), VFX/PTFX & `GridAtlasInfo`

Derived purely from binary inspection of `.rpf` and `.ttpf` assets in `d:\Games\GTA6` (no executables or DLLs inspected). Implemented in [tools/packs_inspect.py](../tools/packs_inspect.py). The pack manifests themselves (`setup2.xml`, `content.xml`, `ccs_*.meta`) are documented in [pack_manifests.md](pack_manifests.md).

### Changes in T067 (what changed and why)

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| Nested RPF9 counts per archive (e.g. `packs.rpf` 54, `story000.rpf` 371). | Counts now include header variants v5–v8: `packs.rpf` 59, `story000.rpf` 441, `shared_minigame000.rpf` 49, `core_restofworld.rpf` 10. The old counts were v4 only. | The nested-header scan accepted only `const_a = 0x47A00`; see [rpf9.md](rpf9.md) (V3 there). |
| `story000.rpf` has "30 `SSetupData` changesets". | `story000`'s `setup2.xml` declares 30 changeset ids; the 30 changesets and the `ContentDef` are plaintext zlib XML at `0x3E30E2000..0x3E30EB000`, mid-archive. | `pack_manifests.py scan --full` (see [pack_manifests.md](pack_manifests.md)). |
| `story000_bvh4.rpf`: "`story000_environment_bvh` changeset + `SSetupData`". | 2 changesets (`story000_environment_bvh` 1 file, `story000_terrain_bvh` 59 files), a `ContentDef` and `SSetupData`: 4 XMLs. | Same. |
| `core_bvh4.rpf` not listed. | Added: 1,286 entries; plaintext manifests at the end of the file, with a platform-conditional `ContentDef` and 3 copies of the `corebvhpack_rpfs` changeset (1,276 BVH RPFs). | Same. |

---

## 1. Survey of Remaining Large & Pack RPF9 Archives

### RPF9 Headers & New 5th `key_id` (`0x5A5B4C6F`)

Wave 1 documented 4 top-level `key_id` values (`0xD98004D5`, `0xDA72573E`, `0xD5C19F6B`, `0xC0A92754`). Surveying nested RPF9s across `data.rpf`, `packs.rpf`, `shared_minigame000.rpf`, `story000.rpf`, and `story000_restofworld.rpf` reveals a **5th `key_id` (`0x5A5B4C6F`)**, used for all 13 localization language RPFs and selected nested pack archives.

| Archive | Size | `hdr_end` | `entries` | `key_id` | `version` | Nested RPF9s | Primary Role / Payloads |
| :--- | ---: | :---: | ---: | :---: | :---: | ---: | :--- |
| `packs.rpf` | 4,798,213,264 B (4.47 GiB) | `0x4550` | 172 | `0xD98004D5` | `0x00090F01` | 59 | Character/ped/clothing/animal modular drawables (`.ydd`/`.ydr`), biped bounds, metaped `PRD0` & `PSO` metadata (`backpackcasual`, `hatbeanie`, `head_*`, `slod_mammal_*`, etc.) |
| `pack/story000/story000.rpf` | 20,022,508,672 B (18.65 GiB) | `0xA120` | 763 | `0xD5C19F6B` | `0x00090F02` | 441 | Story mode pack (30 changesets, plaintext at `0x3E30E2000..0x3E30EB000`): **63,874 `ADAT`** audio banks, **225,284 `RSC8`** uncompressed resources, **282 Bink 2** (`KB2n`/`KB2j`) movies, `PRD0`, `PSO`, animscenes, language, VFX, scripts |
| `pack/core_restofworld/core_restofworld.rpf` | 1,295,760,752 B (1.21 GiB) | `0x0AA0` | 39 | `0xD5C19F6B` | `0x00090F01` | 10 | Core rest-of-world pack (8 changesets: `anim_early`, `audio_rpf`, `binks`, `character_data`, `movies`, `props`, `vfx`, `ttdb`); 12 `KB2n`, 1 `ADAT`, `RSC_DATA`, `PSO` |
| `pack/shared_minigame000/shared_minigame000.rpf` | 810,581,008 B (773 MiB) | `0x0FB0` | 68 | `0xD5C19F6B` | `0x00090F01` | 49 | Shared minigame pack (13 changesets: audio, `tr_tropics`/`tr_frt` map env, terrain, watersystem, `ShoreWavePlacementData` XML, 13 language RPFs); **638 `ADAT`**, **1,958 `RSC8`** |
| `pack/story000_restofworld/story000_restofworld.rpf` | 198,354,992 B (189 MiB) | `0x0A40` | 39 | `0xD5C19F6B` | `0x00090F01` | 18 | Story rest-of-world pack (11 changesets: audio, animscenes/gestures, binks, cinematic, ingame anim, VFX, ttdb); 15 `ADAT`, 7 `KB2n`, 9 `RSC8` |
| `pack/shared_minigame000_bvh4/shared_minigame000_bvh4.rpf` | 61,987,040 B (59.1 MiB) | `0x04F0` | 13 | `0xD98004D5` | `0x00090F01` | 8 | Minigame BVH4 collision hierarchies (3 changesets: `props_bvh`, `environment_bvh`, etc.); 2,555 `RSC_DATA` zlib streams |
| `pack/core_restofworld001/core_restofworld001.rpf` | 791,984 B (773 KiB) | `0x03B0` | 6 | `0xD98004D5` | `0x00090F01` | 1 | Small core patch pack (2 changesets: `clip_iteminteraction.rpf` + `ttdb_ui`) |
| `pack/core_licenses/core_licenses_data.rpf` | 13,536 B | `0x0330` | 4 | `0xD98004D5` | `0x00090F01` | 1 | `core_licenses_Licenses` changeset + `SSetupData` |
| `pack/story000_bvh4/story000_bvh4.rpf` | 5,632 B | `0x0340` | 4 | `0xDA72573E` | `0x00090F01` | 0 | `story000_environment_bvh` (1 file) and `story000_terrain_bvh` (59 files) changesets + `ContentDef` + `SSetupData` |
| `pack/core_bvh4/core_bvh4.rpf` | 8,297,921,520 B (7.73 GiB) | `0xFE00` | 1,286 | `0xD98004D5` | `0x00090F02` | 1,281 | BVH4 ray-tracing acceleration RPFs; plaintext manifests at `0x1EE96B000..0x1EE971690`: platform-conditional `ContentDef` and 3 identical `corebvhpack_rpfs` changesets (1,276 files) |
| `appdata0.rpf` | 8,880 B | `0x0360` | 2 | `0xDA72573E` | `0x00090F01` | 0 | Minimal 2-entry archive (no unencrypted zlib payloads). **Hypothesis:** its two entries are opaque (per-file encrypted) payloads at `0x360` and `0x1000` |

### Uncompressed `RSC8` Resource Framing (in `story000.rpf` & `shared_minigame000.rpf`)

Unlike zlib-compressed resources (which are preceded by 16 zero bytes + `78 DA`), uncompressed streaming resources in `story000.rpf` (225,284 hits) and `shared_minigame000.rpf` (1,958 hits) carry an explicit **16-byte `RSC8` header** directly before the `pgBase` virtual segment:

```text
# shared_minigame000.rpf @ 0x0E6009B4
00: 52 53 43 38  41 1F 00 00  24 33 00 00  01 00 00 00  RSC8  flags=0x1F41  vsize=0x3324  u3=1
10: 00 00 00 00  00 00 00 00  C0 32 00 50  00 00 00 00  pgBase: vtable=0, blockMapPtr=0x500032C0
```

### `pack/*/data/ttdb/*.ttpf` — Texture Tile Database (`RDS5`)

All 11 `.ttpf` files across `pack/core_restofworld`, `pack/core_restofworld001`, `pack/shared_minigame000`, and `pack/story000` use magic **`RDS5`** (`52 44 53 35`), storing tiled textures split by category (`maps`, `terrain_image_based`, `peds`, `props`, `ui`, `vfx`, `textures_loose`):

| Path | Size | Magic | `u32@0x04` (count/id) |
| :--- | ---: | :---: | ---: |
| `pack/story000/data/ttdb/maps/ttdb_maps.ttpf` | 697,378,560 B | `RDS5` | 7,359 |
| `pack/story000/data/ttdb/terrain/ttdb_terrain_image_based.ttpf` | 222,333,440 B | `RDS5` | 512 |
| `pack/shared_minigame000/data/ttdb/maps/ttdb_maps.ttpf` | 193,522,176 B | `RDS5` | 2,398 |
| `pack/core_restofworld/data/ttdb/props/ttdb_props.ttpf` | 35,286,784 B | `RDS5` | 717 |
| `pack/core_restofworld/data/ttdb/peds/ttdb_peds.ttpf` | 24,529,408 B | `RDS5` | 549 |
| `pack/core_restofworld/data/ttdb/textures_loose.ttpf` | 21,081,856 B | `RDS5` | 676 |
| `pack/core_restofworld/data/ttdb/ui/ttdb_ui.ttpf` | 4,729,600 B | `RDS5` | 45 |
| `pack/story000/data/ttdb/vfx/ttdb_vfx.ttpf` | 3,357,184 B | `RDS5` | 53 |
| `pack/core_restofworld/data/ttdb/vfx/ttdb_vfx.ttpf` | 3,129,600 B | `RDS5` | 48 |
| `pack/shared_minigame000/data/ttdb/terrain/ttdb_terrain_image_based.ttpf` | 1,427,712 B | `RDS5` | 38 |
| `pack/core_restofworld001/data/ttdb/ui/ttdb_ui.ttpf` | 38,656 B | `RDS5` | 7 |

---

## 2. RAGE 9 Localization Format (`PRD0` Swiss-Table Text Resources)

### Legacy `GXT2` (`2TXG`) Replaced by `pgBase` + `PRD0`

RAGE 9 **does not use `GXT2` (`2TXG`)** for localization. Instead, all 13 `TEXTFILE_METAFILE` archives declared in `common.rpf @ 0x0000D000` (`$(target)/data/lang/<lang>_final.rpf`) are stored sequentially as nested RPF9s (`key_id = 0x5A5B4C6F`, `entries = 1115`, `version = 0x00090F02`) inside `data.rpf` (`0x011DE000..0x09E13000`), and similarly as 13 nested RPF9s in `shared_minigame000.rpf` (`0x15858000..`, 7 entries each).

| Index | Language Archive | Offset in `data.rpf` | Approx Size | `PRD0` Tables | Decoded Strings |
| :---: | :--- | :---: | ---: | ---: | ---: |
| 0 | `american_final.rpf` | `0x011DE000` | 10.31 MiB | 1,112 | 269,797 |
| 1 | `brazilian_final.rpf` | `0x01C2E000` | 10.71 MiB | 1,112 | 269,798 |
| 2 | `chinesesimp_final.rpf` | `0x026E3000` | 10.84 MiB | 1,112 | 269,798 |
| 3 | `chinesetrad_final.rpf` | `0x031BB000` | 10.90 MiB | 1,112 | 269,798 |
| 4 | `french_final.rpf` | `0x03CA2000` | 10.68 MiB | 1,111 | 268,974 |
| 5 | `german_final.rpf` | `0x04751000` | 10.87 MiB | 1,112 | 269,798 |
| 6 | `italian_final.rpf` | `0x05230000` | 10.48 MiB | 1,112 | 269,798 |
| 7 | `japanese_final.rpf` | `0x05CAC000` | 10.29 MiB | 1,112 | 269,798 |
| 8 | `korean_final.rpf` | `0x066F7000` | 11.04 MiB | 1,111 | 268,562 |
| 9 | `mexican_final.rpf` | `0x07200000` | 10.67 MiB | 1,112 | 269,798 |
| 10 | `polish_final.rpf` | `0x07CAC000` | 10.88 MiB | 1,111 | 269,617 |
| 11 | `russian_final.rpf` | `0x0878D000` | 11.60 MiB | 1,111 | 267,910 |
| 12 | `spanish_final.rpf` | `0x09326000` | 10.93 MiB | 1,112 | 269,798 |

### Multi-Chunk Paged Zlib Compression

Each localization table is stored unencrypted as one or more **16-byte-aligned zlib (`78 DA`) chunks** preceded by 16 zero bytes. Tables exceeding **128 KiB (`0x20000`)** are split across consecutive `0x20000`-byte decompressed pages (e.g., `data.rpf @ 0x011FF000`: Chunk 1 = `0x20000` B, padded to 16B at `+0x55E0`, Chunk 2 = `0xFE20` B; concatenated size `0x2FE20`, with Block 4's UTF-8 string pool starting at exact offset `0x20000`).

### Binary Layout: `pgBase` + `rage::psoResourceData` (`PRD0`)

Unlike the IFF-sectioned PSO format (`PSIN`/`LSCH`/…/`LRSC`/`CHKS` in [pso_rage9.md](pso_rage9.md)), resource-serialized PSOs place the exact same 80-byte `PRD0` struct directly after `pgBase` (`0x00..0x0F`), with all runtime pointers populated as RAGE virtual pointers (`0x50000000 + offset`):

#### Hex Example (`data.rpf @ 0x01230010`, decompressed `0x6030` bytes, 328 strings)

```text
0000: 00 00 00 00 00 00 00 00  E0 5E 00 50 00 00 00 00  pgBase: vtable=0, blockMap=0x50005EE0
0010: 30 44 52 50 7A 00 00 00  00 00 00 00 00 00 00 00  PRD0 ("0DRP"), version=122 (0x7A)
0020: 02 00 00 00 00 00 00 00  08 5F 00 50 00 00 00 00  root_id=2, ptr_structs=0x50005F08
0030: 00 00 00 00 00 00 00 00  A0 5E 00 50 00 00 00 00  ptr_enums=0, ptr_blocks=0x50005EA0
0040: 28 60 00 50 00 00 00 00  04 00 00 00 04 00 06 00  ptr_ns=0x50006028, structs=4, enums=0, blocks=4
0050: 00 00 00 00 00 00 00 00  00 00 00 00 00 00 00 00  ptr_guids=0, reserved=0
```

| Offset | Size | Type | Field | Notes |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` on disk (`pgBase`) |
| `0x08` | 8 | `uint64` | `blockMapPtr` | `0x50000000 + offset` |
| `0x10` | 4 | `char[4]` | `magic` | `"0DRP"` (LE `PRD0`) |
| `0x14` | 4 | `uint32` | `version` | `122` (`0x7A`) |
| `0x20` | 4 | `uint32` | `root_id` | 1-based block ID (`2` for text tables) |
| `0x28` | 8 | `uint64` | `ptr_structs` | Virtual ptr to `num_structs * 32B` `LSCH`-format struct headers |
| `0x30` | 8 | `uint64` | `ptr_enums` | Virtual ptr to `LENM`-format enum headers (`0` in text tables) |
| `0x38` | 8 | `uint64` | `ptr_blocks` | Virtual ptr to `num_blocks * 16B` block directory (`<IIQ`: `struct_hash`, `size`, `vptr`) |
| `0x40` | 8 | `uint64` | `ptr_namespaces` | Virtual ptr to namespace metadata |
| `0x48` | 8 | `uint16[4]` | `counts` | `num_structs`, `num_enums`, `num_blocks`, `flags` |

### Localization Swiss-Table Schema & Lookup Formula

Every localization `PRD0` table uses the exact same 4-block / 4-struct schema:

1. **Block 2 (`root_id = 2`, struct `0x99331089`, 16 bytes)** — `MAP_ATFLATHASHMAP` (`type_id = 0x75`):
   - `+0x00`: `uint32 num_groups` (power of 2, e.g. `32`)
   - `+0x04`: `uint32 count` (number of strings, e.g. `328`)
   - `+0x08`: `uint64 psoStructId` (`block_id = sid & 0xFFFFF`, `byte_off = sid >> 20` → Block 3)
2. **Block 3 (struct `0x00000101`, `num_groups * 0x110` bytes)** — Array of Swiss-table groups (`272` bytes each):
   - `+0x00..0x0F`: `uint8 ctrl[16]` — `0x80` = empty slot; `0x00..0x7F` = occupied slot carrying H2 tag
   - `+0x10..0x10F`: `Entry entries[16]` (struct `0x00000100`, 16 bytes each: `uint32 key_hash`, `uint32 pad`, `uint64 val_psoStructId` → Block 1)
   - **Verified Hashing Formula** (328/328 exact match on `data.rpf @ 0x01230010`):
     - `h2_tag = key_hash & 0x7F` (328/328 = 100%)
     - `home_group = (key_hash >> 7) & (num_groups - 1)` (327/328 = 99.7%, linear probe on collision)
3. **Block 1 (struct `0xA8478889`, `count * 16` bytes)** — Value wrapper:
   - `+0x00`: `uint64 reserved` (`0`)
   - `+0x08`: `uint64 str_psoStructId` (`STRING_POINTER64`, `0x42` → Block 4)
4. **Block 4 (`hash = 0x00000010`)** — Contiguous NUL-terminated **UTF-8** string pool (verified across Latin, CJK, Hangul, Cyrillic, and accented scripts).

---

## 3. `GridAtlasInfo` (`GRIDSTREAMER_INFO_FILE`)

`common.rpf` contains **4 unencrypted zlib-compressed `GridAtlasInfo` XMLs**, all sharing an identical world-space grid for `levels/americas`:

| Offset in `common.rpf` | `clientSystemName` | Tile Prefix | Tile Suffix | Global Fallback |
| :---: | :--- | :--- | :--- | :--- |
| `0x001B2760` | `shorelinegrid1` | `shorewave-` | `shore_wave_placement_set1` | `shore_wave_placement_set1_gfb` |
| `0x002059D0` | `waterfogatlas` | `waterfogatlas-` | `waterfog` | `waterfogatlas_gfb` |
| `0x00206000` | `waterfogatlas2` | `waterfogatlas-` | `waterfog2` | `waterfogatlas_gfb2` |
| `0x002061B0` | `WaterSystemHeightMap` | `watersystemheightmap-` | `watersystemheightmap` | `watersystemheightmap_gfb` |

**Shared Grid Streaming Parameters:**
- `type`: `GS_TYPE_2D_TEXTURE_ATLAS`
- `origin`: `(-5120.0, 7680.0, 0.0)`
- `width × height`: `16384 × 33792` world units
- `tileSize`: `512` → **`32 × 66` grid cells** (`2,112` cells total)
- `streamRadius`: `512.0`, `zInflation`: `1000.0`
- `sectorOverrides`: `mapswap_tblux` (`suffix = "tblux-"`, `SectorStart = (0, 0)`, `SectorSpan = (32, 66)`) with dedicated `*_tblux_gfb` fallback textures.

---

## 4. Particle / VFX (`ptfx` / `rage::ptxFxList`)

The `core_vfx` changeset (`common.rpf @ 0x00012490`) mounts three PTFX archives under `$(target)/data/effects/ptfx/`, all located inside `data.rpf`:

| Nested RPF9 in `data.rpf` | Offset | Size | Entries | `key_id` | Contents |
| :--- | :---: | ---: | ---: | :---: | :--- |
| `drawables.rpf` | `0x0009CA000` | 786 KB | 11 | `0xC0A92754` | `pgDictionary<rmcDrawable>` particle model meshes (`ptfx_model_bulb_incan_*`, `ptfx_model_mussels_*`, `ptfx_model_animal_gore_*`, `ptfx_model_debris_flax_*`) |
| `drawablesamplers.rpf` | `0x000A8A000` | 512 KB | 12 | `0xC0A92754` | Drawable sampler resources (`amb_lights.`, `anm_car_wash.`, `anm_com_deal.`) |
| `fxlists.rpf` | `0x000B07000` | 6.98 MB | 147 | `0xDA72573E` | **144 `rage::ptxFxList` (`.ypt`) resources** totaling **1,704 effect rules**, **5,400 emitter rules**, and **5,089 particle rules** |

### `rage::ptxFxList` (`.ypt`) Binary Header (`data.rpf @ 0x00B13000`, `anm_arc_st`)

Stored as 16-byte-aligned paged zlib chunks (`0x10000`-byte pages) preceded by 16 zero bytes:

```text
0000: 00 00 00 00 00 00 00 00  30 03 01 50 00 00 00 00  pgBase: vtable=0, blockMap=0x50010330
0010: F8 1F 01 50 00 00 00 00  00 00 00 00 00 00 00 00  m_Name=0x50011FF8 ("anm_arc_st"), pad=0
0020: 80 1C 01 50 00 00 00 00  A0 EF 00 50 00 00 00 00  m_pModel/TexDict, m_pEffectRuleDict
0030: 60 ED 00 50 00 00 00 00  E0 E5 00 50 00 00 00 00  m_pEmitterRuleDict, m_pParticleRuleDict
```

Each rule dictionary (`+0x28`, `+0x30`, `+0x38`) is a standard 64-bit `pgDictionary<T>`:
- `+0x20`: `uint64 hashes_ptr` (`uint32[count]` Jenkins hashes)
- `+0x28`: `uint16 count`, `uint16 capacity`
- `+0x30`: `uint64 items_ptr` (`T*[count]` virtual pointers)
- `+0x38`: `uint16 count`, `uint16 capacity`
- For `ptxEffectRule` and `ptxEmitterRule`, the rule's ASCII name string pointer sits at item offset `+0x20`.

---

## 5. CLI Usage (`tools/packs_inspect.py`)

```powershell
# 1. Survey any RPF9 archive (+ optional RDS5 .ttpf TTDB directory)
python tools/packs_inspect.py survey d:\Games\GTA6\pack\core_restofworld\core_restofworld.rpf --max-mb 64 --ttdb d:\Games\GTA6\pack\core_restofworld\data\ttdb

# 2. Inspect RAGE 9 PRD0 localization archives & lookup a 32-bit label hash
python tools/packs_inspect.py text d:\Games\GTA6\data.rpf --lang-index 0 --lookup 0x1853B00E
python tools/packs_inspect.py text d:\Games\GTA6\pack\shared_minigame000\shared_minigame000.rpf

# 3. Parse GridAtlasInfo XMLs & optional ContentChangeSetDef IDs
python tools/packs_inspect.py grid-atlas d:\Games\GTA6\common.rpf --changesets

# 4. Inspect rage::ptxFxList (.ypt) particle/VFX resources in fxlists.rpf
python tools/packs_inspect.py ptfx d:\Games\GTA6\data.rpf --offset 0xB07000 --max-mb 8 --name anm_arc_st --detail
```

---

## 6. Verification (T067 changes)

```
python -B tools/doc_verify_rpf9.py nested --limit 0      # per-archive "nested headers=N (... variants ...)" lines
python -B tools/pack_manifests.py scan --limit 3          # per-pack manifests and "declared changeset ids N; found as plaintext M"
python -B tools/pack_manifests.py scan pack/story000/story000.rpf --window 3E30E0000:3E30F0000 --limit 0
python -B tools/rpf9_scan.py header D:\Games\GTA6\pack\core_bvh4\core_bvh4.rpf
```
Output summary: `packs.rpf ... nested headers=59`, `story000.rpf ... nested headers=441`, `shared_minigame000.rpf ... nested headers=49`, `core_restofworld.rpf ... nested headers=10`, `core_bvh4.rpf ... nested headers=1281`; `story000.rpf` with `--window 3E30E0000:3E30F0000` → `manifests found: 31`; `story000_bvh4.rpf ... manifests found: 4`.
