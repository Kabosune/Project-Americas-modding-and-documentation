# Ray-Tracing BVH Packs (`pack\*_bvh4`)

> **Tools:** [`tools/bvh_packs.py`](../tools/bvh_packs.py) (`nested`, `blas`, `pe`), [`tools/pack_manifests.py`](../tools/pack_manifests.py) (`dump`, `classify`, `bvh-mirror`), [`tools/doc_verify_rpf9.py`](../tools/doc_verify_rpf9.py) (`nested --tsv`), [`tools/platform_meta.py`](../tools/platform_meta.py) (`strings`), [`tools/mesh_export.py`](../tools/mesh_export.py) (BVH4 parser).
> **Scope:** the three Xbox BVH packs (`core_bvh4`, `shared_minigame000_bvh4`, `story000_bvh4`): which pack lists which BVH archives, where they are stored, how BVH names mirror geometry names, the nested-header census, the first BLAS of each nested archive, and how the exe links `XboxBvhBuilder.dll`. Read-only: 64-byte nested headers, plaintext manifests, the first RSC pages of BVH resources, PE tables and data-section strings. No TOC reads, no decryption, no disassembly.
> **Source:** research note `D:\GTA6-work\research-2026-12-14\08-bvh-raytracing-packs.md`, re-checked in T068. BVH4 resource layout: [geometry_and_bounds.md](geometry_and_bounds.md) §3. Pack manifests: [pack_manifests.md](pack_manifests.md), [pack_discovery_and_mod_packs.md](pack_discovery_and_mod_packs.md).

**Verified** means reproduced by a command in [Verification](#verification). **Hypothesis:** marks inference.

## Overview

- **Three packs, three device names.**
  - `core_bvh4` (`deviceName bvhpack`) lists 1,276 BVH RPFs.
  - `shared_minigame000_bvh4` (`minigame000_bvh`) lists 8.
  - `story000_bvh4` (`story000_bvh`) lists 60.
  - Each pack declares its own list in its own changesets (V2).
- **`minigame000_bvh` ships its 8 archives; `story000_bvh` ships none.**
  - `shared_minigame000_bvh4.rpf` holds 8 nested RPF9s, beside its 5 manifests.
  - `story000_bvh4.rpf` holds 0 nested RPF9s, so its 60 registered `RPF_FILE`s are not on the Xbox disc (V1).
  - **Hypothesis:** the story-mode terrain blocks and `tr_cal` therefore have no prebuilt BVH4 on Xbox. Research note 06 (PS5 sizes, not re-checked here) finds a payload only in PS5 `story000_bvh8`.
- **BVH names mirror geometry names.** The rule is `<geometry>.rpf` → `<geometry>_bvh.rpf`, applied only to geometry RPFs; `_metadata`, `_instance_placement`, `_terrain_images_merged`, `_occl` and `_ip_slod` are skipped. Every pack BVH list matches its geometry twin list exactly (V3). Two `core` entries break the rule: they carry no `_bvh` suffix.
- **`core_bvh4` holds 1,281 nested archives, 5 more than it lists.** All are v4 headers. The `version_flags` index-width rule and the `u1 − u2` table-size rule hold 1,281/1,281 (V1). **Hypothesis** (from first-BLAS shapes, V4): 4 of the 5 extra archives are terrain-shaped.
- **The BVHs are prebuilt but dehydrated, and are rehydrated through XDXR.**
  - On disk, node boxes and leaf vertex slots are zero ([geometry_and_bounds.md](geometry_and_bounds.md) §3).
  - The exe statically imports 7 `XboxBvhBuilder` methods, including `RehydrateRaytracingAccelerationStructureBatched2X` and `BuildRaytracingAccelerationStructureBatched2X` (V5).
  - The DLL embeds the `Box16Rehydration` / `LeafRehydration` / `DecompressHeader` shader names and the message "Detected a mismatch between the dehydrated BVH and the build desc supplied to rehydrate it." (V6).

## Layout

### 1. Packs (V1, V2)

| Archive | Top `entries` | Manifests | Nested RPF9s | `deviceName` | Changesets → files | Changeset flags / group |
| :--- | --: | :--- | --: | :--- | :--- | :--- |
| `core_bvh4.rpf` | 1,286 | 5 (`content.xml`, 3 × `include/*_rpfs.meta`, `setup2.xml`) | **1,281** | `bvhpack` | `corebvhpack_rpfs` → 1,276 (no `fileType`, no item flags) | none; `GROUP_BVH_RPFS` |
| `shared_minigame000_bvh4.rpf` | 13 | 5 (3 changesets, `content.xml`, `setup2.xml`) | **8** | `minigame000_bvh` | `_environment_bvh` 2, `_props_bvh` 2, `_terrain_bvh` 4 (`RPF_FILE`, `Persistent`) | `MapChange` ×3; `GROUP_DEFAULT` |
| `story000_bvh4.rpf` | 4 | 4 (2 changesets, `content.xml`, `setup2.xml`) | **0** | `story000_bvh` | `_environment_bvh` 1, `_terrain_bvh` 59 (`RPF_FILE`, `Persistent`) | `MapChange` ×2; `GROUP_DEFAULT` |

Top `entries` equals manifests plus nested archives in all three packs: 5 + 1,281, 5 + 8, 4 + 0. The top-level entry counts come from [pack_manifests.md](pack_manifests.md) / [rpf9.md](rpf9.md); the nested counts come from V1.

- `core_bvh4`'s `content.xml` has three platform includes: `ps5`+`original` → `ps5_corebvh_rpfs.meta`, `ps5`+`trinity` → `ps5_bvh8_rpfs.meta`, `xbsx` → `xbsx_corebvh_rpfs.meta`. All three hold the same changeset `corebvhpack_rpfs`, as identical copies (V2: `identical copies: {'corebvhpack_rpfs': 3}`). So on Xbox, choosing one of the three does not change any file.
- **Hypothesis:** `trinity` is PS5 Pro (BVH8) and `original` is base PS5. The Xbox exe has no `trinity`, `corebvh`, `GROUP_BVH_RPFS`, `bvh4`, `bvh8` or `_bvh.` string (V5). Which `*_bvhN` folder exists is decided by packaging.
- No `common.rpf` or `story000.rpf` changeset names a `*_bvh.rpf` (V3: only the six BVH changesets appear as BVH lists).

### 2. Geometry ↔ BVH mirror (V3)

`bvh-mirror` normalises paths. It counts each BVH list's entries that have a registered geometry twin (path without `_bvh`), and each geometry changeset's RPFs, after the skip-suffix filter, that have a listed `_bvh` twin:

| Geometry changeset | Geometry RPFs | `_bvh` twin listed | Without a twin |
| :--- | --: | --: | :--- |
| `terrain_island_01.meta` (core) | 803 | 797 | 6: `occlusion/generatedoccluders`, `s13_e01_s16_e04/{s14_e03,s14_e04,s15_e03,s15_e04}`, `terrain_low_poly_collisions` |
| `area.meta` (core) | 89 | 85 | 4: `area_codes_low_poly_collisions`, `dn_occl_2`, `ds_occl_2`, `sn_occl2` |
| `interiors.meta` (core) | 91 | 91 | 0 |
| `props.meta` (core) | 162 | 158 | 4: `am_ib_attachments`, `am_veh_batchlod`, `des_ctb_lobby_door_exp`, `am_ld_mission_frag` |
| `common.meta` (core) | 1 | 1 | 0 |
| `story000_terrain` / `story000_environment` | 59 / 1 | 59 / 1 | 0 |
| `minigame000_{environment,props,terrain}` | 2 / 2 / 4 | 2 / 2 / 4 | 0 |

- **BVH lists:** `corebvhpack_rpfs` 1,276 unique, of which 1,132 have a registered geometry twin. All `story000_*_bvh` and `minigame000_*_bvh` entries have a twin (60/60, 8/8).
- **Hypothesis:** the 144 core BVH entries without a twin (vehicles, vegetation, other props) name assets that are registered outside the plaintext `common.rpf` changesets.
- **Non-`_bvh` names in `bvhpack`:** `props/batchslod/am_veh_batchlod.rpf` and `props/destruction/des_ctb_lobby_door_exp.rpf`. Their paths equal those of the base geometry RPFs, and they are 2 of the 29 pack ↔ `core` collisions ([pack_discovery_and_mod_packs.md](pack_discovery_and_mod_packs.md) §3). Hence those two geometry RPFs show "no twin listed" in the `props.meta` row.
- **Packs add, they do not replace.** The story000 blocks (`s09_w13_s12_w16`, `s09_w17_s12_w20`, `s13_w13_s16_w16`, `s13_w17_s16_w20`) and the minigame block `s05_w17_s08_w20` are absent from `core`'s registrations. All 11 `MapChange` sets have 0 exact or stem matches in `core` ([pack_discovery_and_mod_packs.md](pack_discovery_and_mod_packs.md) V6). So the BVH lists are disjoint from `core`'s by construction.

### 3. Nested BVH RPF9 headers (V1)

| | `core_bvh4` | `shared_minigame000_bvh4` |
| :--- | :--- | :--- |
| Nested archives | 1,281 | 8 |
| Header variant | v4 ×1,281 | v4 ×8 |
| `key_id` / `sub_flags` | `0xC0A92754` / `0x10004` ×1,261; `0xDA72573E` / `0x10005` ×20 | `0xC0A92754` / `0x10004` ×8 |
| `version_flags` | `0x90F01` ×1,105, `0x90F02` ×176. Low byte = index width for the entry count: 1,281/1,281 | `0x90F01` ×7, `0x90F02` ×1: 8/8 |
| `u1 − u2 = align16(n × (8 + w))` | 1,281/1,281 | 8/8 |
| Entries total / min / max | 293,958 / 1 / 25,711 | 1,318 / 90 / 468 |
| 1-entry / 64-entry archives | 84 / 357 | 0 / 0 |
| 4 KiB-aligned | 1,260 / 1,281 | 8 / 8 |
| Extent to next header | min `0x2D0`, median `0x294000`, max `0xBC5E000` | min `0x131000`, median `0x4AD000`, max `0x1B4B000` |

- The 21 archives that are not 4 KiB-aligned are all 1-entry archives.
- All 20 `0xDA72573E` archives are 1-entry. **Hypothesis** (from research note 08): they are empty placeholders with a 16-byte payload, which keep the name mirror 1:1.
- `story000.rpf` holds 441 nested archives and `shared_minigame000.rpf` 49 (V1, second command). Neither archive's changesets list a `_bvh` file (V3).

### 4. First BLAS of each nested archive (V4)

`bvh_packs.py blas --deep` reads the first resource of each `core_bvh4` nested archive and classifies it by its BLAS XY extent. BLAS AABBs are object-space, centred on the cell (for example −32..+32 m):

| Class | Count | Reading |
| :--- | --: | :--- |
| First BLAS is a 64 m cell, ≤ 168 entries | 695 | Terrain tiles: up to 64 cells of 64 m = 8 × 8 = 512 m tile |
| First BLAS is a 64 m cell, ≥ 297 entries | 51 | Multi-resolution terrain block archives |
| 1 entry, BLAS ≥ 500 m | 53 (41 are about 2,048 m × 2,048 m) | Block LOD: one BLAS for a 4 × 4-tile block |
| Other, of which mostly-64 m in the `--deep` sample | 461; #685, #963 | Props, interiors, environment, vehicles … |
| Unparsed | 21 | The 20 placeholders, plus #178 (no RSC in the first window) |

- Every parsed resource has `vertex_slot_nonzero = 0` (1,260/1,260): the dehydrated format of [geometry_and_bounds.md](geometry_and_bounds.md) §3.
- Terrain-shaped total: 695 + 51 + 2 + 53 = 801, against 797 terrain BVH entries listed. That is **+4**. Non-terrain: 1,281 − 801 = 480, against 479 listed. That is **+1**.
- **Hypothesis:** the 5 unlisted archives are 4 terrain and 1 other. Note 08 guesses `s14_e03`, `s14_e04`, `s15_e03`, `s15_e04` (base terrain geometry without a listed BVH) plus one occluder or collision archive. Naming them needs the TOC.
- The physical order of the archives is not the alphabetical order of the list, so no name can be given to a physical archive.
- Note 08 counted the 64 m-first blocks as 52 (≥ 297 entries) and the tiles as 694. The ported tool counts 51 and 695. One archive sits on the boundary; the total of 746 agrees.

### 5. `XboxBvhBuilder` link (V5, V6)

- **Static import, no delay-load.** `game_scarlett_master.exe` imports 7 names from `XboxBvhBuilder.dll`:
  - `XboxBvhBuilder(ID3D12Device11*, bool)` and `~XboxBvhBuilder()`;
  - `BuildRaytracingAccelerationStructureBatched2X(ID3D12GraphicsCommandList6*, UINT, const D3D12XBOX_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_BATCHED_DESC2*)`;
  - `CopyRaytracingAccelerationStructure(…, D3D12_RAYTRACING_ACCELERATION_STRUCTURE_COPY_MODE)`;
  - `GetRaytracingAccelerationStructurePrebuildInfo(…, const D3D12XBOX_XDXR_STREAM_DESC*, …)`;
  - `RehydrateRaytracingAccelerationStructureBatched2X(ID3D12GraphicsCommandList8*, UINT, const D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC*, const UINT64*)`;
  - `Set64BitMortonCodes(bool)`.
  - There is no delay-import directory.
- **The DLL** is 884,224 B, PE timestamp 2026-03-27T15:55:39Z, with 12 named exports: the 7 above plus `BuildRaytracingAccelerationStructure` (non-batched), `CpuValidateResultX`, `RehydrateRaytracingAccelerationStructureBatchedX`, `RehydrateRaytracingAccelerationStructureX` and `ValidateRehydrateAccelerationStructureBuildDesc`.
  - Its only non-CRT imports are `d3d12_xs!D3D12SerializeVersionedRootSignature` and `xmem!XMemVirtualQuery`. It has no file I/O imports.
- **DLL strings (V6):**

  | RVA | String |
  | :--- | :--- |
  | `0x000CDE80` | "Detected a mismatch between the dehydrated BVH and the build desc supplied to rehydrate it." |
  | `0x00029F0B` / `0x000273DF` / `0x0002D0BB` / `0x00035F8F` | `Box16Rehydration` / `Box32Rehydration` / `LeafRehydration` / `DecompressHeader` |
  | `0x000477B6` / `0x0004D3B3` | `ConstructBVH4` / `RefitBVH4` (full GPU builder) |
  | `0x000CAC80` (UTF-16) | "This version of XDXR limits the maximum BVH size to 2GB." |
  | `0x00025EF8` (52×) | `rage\3rdparty\Microsoft\XboxBvhBuilder` (build paths) |

- **Exe strings:** `BvhDrawableStore` `0x06782284`, `bvh_skinning` (2×, first `0x06780C78`), `subplatform` `0x0677F9D4`. `ps5` occurs only as 3 bytes inside `.text`, not as a string.

## Field semantics

- **`bvhpack` versus the per-mode BVH packs.** `bvhpack` is the persistent base-world BVH, loaded in `GROUP_BVH_RPFS`, without `MapChange` or `fileType`. **Hypothesis:** an implicit `RPF_FILE`. `story000_bvh` and `minigame000_bvh` are `MapChange` changesets, like their geometry twins. **Hypothesis:** BVH and geometry are added and removed together with the map delta.
- **Rehydration.** **Hypothesis:** at stream-in, the engine builds a `D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC` from the drawable's vertex and index buffers and calls `RehydrateRaytracingAccelerationStructureBatched2X`. The DLL checks the desc against the dehydrated header (the mismatch message), then fills boxes and vertex slots on the GPU. The stored topology (`geom_idx`, `prim0/1`, level table) is what makes the result console-identical.
- **Runtime build.** **Hypothesis:** `BuildRaytracingAccelerationStructureBatched2X`, `GetPrebuildInfo` and `Copy` serve dynamic and skinned BLASes (`bvh_skinning*`) and the TLAS. Whether they also build BLASes for geometry without a prebuilt BVH, such as story000's tiles on Xbox, is **not verified**.
- **Tile coordinates.** **Hypothesis:** `nNN`/`sNN` are 512 m rows north or south of the origin, and `eNN`/`wNN` are 512 m columns east or west. A block such as `s09_w13_s12_w16` spans 4 × 4 tiles = 2,048 m. The BLAS AABBs are object-space, so world placement needs `instance_placement` or TLAS transforms.

### Consequences for mods and PC compatibility layers (Hypothesis)

- **Missing BVHs are normal.** The retail game registers 60 BVH RPFs that it does not ship. A layer should neither fail nor "repair" these registrations.
- **A layer must provide `XboxBvhBuilder` semantics.** The static import means the exe needs the DLL. Desktop DXR has no rehydration API. The practical route is to ignore the dehydrated tree and build BLASes from the drawable's buffers with standard DXR. `Build`, `Copy` and `PrebuildInfo` map onto DXR once the `D3D12XBOX_*` descs are translated.
- **Moving geometry should not need a new BVH.** BLASes are object-space and the TLAS is built at runtime.
- **A mesh with a changed triangle or geometry layout needs a matching BVH, or the rehydrate check fails.** A runtime build on PC avoids this.
- **A new map region follows the `minigame000` template.** Ship a geometry pack plus a `*_bvh` pack with the same paths plus `_bvh`, both `MapChange`. Alternatively, omit the BVH pack, as `story000` does on Xbox.

## Verification

All commands are read-only. Run them from the repo root. Outputs go to `D:\GTA6-work\T068\`.

**V1. Nested headers** (core_bvh4 is 7.9 GB streamed, about 2 min; story000 is 19 GB, about 4 min):
```
python -B tools/doc_verify_rpf9.py nested pack/core_bvh4/core_bvh4.rpf pack/shared_minigame000_bvh4/shared_minigame000_bvh4.rpf pack/story000_bvh4/story000_bvh4.rpf --limit 5 --tsv D:\GTA6-work\T068\nested_bvh.tsv
python -B tools/bvh_packs.py nested D:\GTA6-work\T068\nested_bvh.tsv
python -B tools/doc_verify_rpf9.py nested pack/story000/story000.rpf pack/shared_minigame000/shared_minigame000.rpf --limit 3 --tsv D:\GTA6-work\T068\nested_story000.tsv
```
- The first command prints `nested headers=1281` for `core_bvh4`, `8` for the minigame pack and `0` for `story000_bvh4`.
- `nested` then prints, for core:
  - `variants {4: 1281}`;
  - `key_id/sub_flags {('0xC0A92754', '0x00010004'): 1261, ('0xDA72573E', '0x00010005'): 20}`;
  - `version_flags {'0x90F01': 1105, '0x90F02': 176}`;
  - both rules `1281/1281`;
  - `entries total 293,958, min 1, max 25,711; 1-entry archives 84; 64-entry archives 357`;
  - `4 KiB-aligned 1260/1281`;
  - extents `0x2D0` / `0x294000` / `0xBC5E000`.
- For the minigame pack, `nested` prints the values in §3.
- The third command prints `nested headers=441` for `story000.rpf` and `49` for `shared_minigame000.rpf`.

**V2. Manifests:** run [pack_discovery_and_mod_packs.md](pack_discovery_and_mod_packs.md) V1 (the `dump` commands), then:
```
python -B tools/pack_manifests.py classify D:\GTA6-work\T068\manifests
```
Output summary:
- `identical copies: {'corebvhpack_rpfs': 3}`;
- `By group: … GROUP_BVH_RPFS x1`;
- `By pack deviceName: … minigame000_bvh x3, … story000_bvh x2, bvhpack x1`;
- the `MapChange` list includes the 5 `*_bvh` changesets.
- `--csv` gives the per-changeset file counts in §1: 1,276; 2 / 2 / 4; 1 / 59.

**V3. Mirror rule:**
```
python -B tools/pack_manifests.py bvh-mirror D:\GTA6-work\T068\manifests --limit 10
```
Output summary:
- `corebvhpack_rpfs listed 1276 (unique 1276); with a registered geometry twin 1132; names without _bvh: [am_veh_batchlod.rpf, des_ctb_lobby_door_exp.rpf]`;
- every story000 and minigame000 BVH list has all entries twinned;
- the geometry rows of §2 (`terrain_island_01.meta geometry 803; _bvh twin listed 797; without: 6`, …).

**V4. First-BLAS classification** (about 5 min; reads only the first RSC pages of each nested archive):
```
python -B tools/bvh_packs.py blas D:\GTA6-work\T068\nested_bvh.tsv --deep
```
Output summary:
- 64 m-first archives 746: 695 with ≤ 168 entries and 51 with ≥ 297;
- 1-entry archives with a BLAS ≥ 500 m: 53;
- other: 461, of which #685 and #963 are mostly 64 m;
- unparsed: 21;
- `vertex_slot_nonzero=0` in every parsed resource.

**V5. PE link and exe strings:**
```
python -B tools/bvh_packs.py pe
python -B tools/platform_meta.py strings game_scarlett_master.exe -- BvhDrawableStore bvh_skinning subplatform trinity ps5 GROUP_BVH_RPFS corebvh bvh4 bvh8 "_bvh."
```
Output summary:
- `delay-import directory absent`; `XboxBvhBuilder.dll: 7 imports` (the names in §5);
- the DLL is `884,224 B; timestamp 2026-03-27T15:55:39+00:00; named exports 12`, with imports `d3d12_xs.dll: 1`, `xmem.dll: 1` and CRT / core API sets;
- `MISSING` for `trinity`, `GROUP_BVH_RPFS`, `corebvh`, `bvh4`, `bvh8` and `_bvh.`; `ps5` only `.text`.

**V6. DLL strings:**
```
python -B tools/platform_meta.py strings XboxBvhBuilder.dll -- "Detected a mismatch between the dehydrated BVH and the build desc supplied to rehydrate it." Box16Rehydration Box32Rehydration LeafRehydration DecompressHeader ConstructBVH4 RefitBVH4 "This version of XDXR limits the maximum BVH size to 2GB." "rage\3rdparty\Microsoft\XboxBvhBuilder"
```
Output summary: the RVAs of §5.

**Not reproduced in T068 (scratch-only, cited from note 08):**
- the per-tile BLAS extents of sample archives (#181 64 × 64 m ×62, #182 1,577 entries, #183 2,068 × 2,069 m);
- the PS5 sizes;
- the 440 `.rpf` registrations of `story000.rpf`'s changesets (against 441 nested);
- the 51 embedded shader names.

## Open questions

- What happens to the 60 registered but absent `story000_bvh` files: a silent mount failure, a runtime BLAS build, or no ray tracing for those tiles? A runtime test under a compatibility layer (with RT reflections or shadows over the story000 islands) would tell.
- The names of the 5 unlisted `core_bvh4` archives (needs the TOC, or a resource → drawable hash link).
- Whether the 20 `0xDA72573E` 1-entry archives are placeholders.
- Whether `am_veh_batchlod.rpf` and `des_ctb_lobby_door_exp.rpf` in `bvhpack` shadow the geometry of the same path (a tooling slip?) or are BVH payloads with odd names.
- 64-entry archives: the tool counts 357, note 08 says 355. The 64 m-first blocks: the tool counts 51, note 08 says 52. The other figures match.
- Which code calls Rehydrate versus Build, and what `Header.crc32` covers. This needs code analysis, which is out of scope.
