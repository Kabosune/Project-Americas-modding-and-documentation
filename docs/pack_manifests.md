# Extra-Content Pack Manifests (`setup2.xml`, `content.xml`, `ccs_*.meta`)

> **Tool:** [`tools/pack_manifests.py`](../tools/pack_manifests.py) (`scan`, `dump`), [`tools/platform_meta.py`](../tools/platform_meta.py) (`strings`)
> **Scope:** the plaintext manifest XMLs that describe each extra-content pack under `pack\` and the base pack `core` in `common.rpf`. They are found by scanning for plaintext zlib streams; the encrypted RPF9 TOC is never read. Pack payload contents are covered in [packs_and_localization.md](packs_and_localization.md); the RPF9 container in [rpf9.md](rpf9.md).

## Overview

`D:\Games\GTA6\pack\` holds **9 extra-content packs** in 10 RPF9 archives (`story000` has two: `story000.rpf` and `story000_script.rpf`). Every pack ships the same three manifest layers as plaintext zlib XML inside its RPF9:

1. **`setup2.xml` → `SSetupData`.** Pack identity (`deviceName`, `nameHash`), `datFile = content.xml`, `type = EXTRACONTENT_LEVEL_PACK`, `order`, and the **changeset groups**: which changesets load in which engine phase.
2. **`content.xml` → `CDataFileMgr__ContentDef`.** The list of `$(root)/changesets/ccs_<id>.meta` files to include.
3. **`changesets/ccs_<id>.meta` → `CDataFileMgr__ContentChangeSetDef`.** The file registrations (`<filename>`, `<fileType>`, flags such as `Persistent`, `Default`, `MapChange`).

**The base game is itself a pack named `core`.** `common.rpf @0x64D000` holds an `SSetupData` with `deviceName core`, and `common.rpf @0x14000` holds its `ContentDef` with 28 includes. It uses the same schema and the same `EXTRACONTENT_LEVEL_PACK` type. The `pack\` folders are peers of `core` that layer on top of it (V1).

The executable contains `setup2.xml`, the path macros `$(root)`, `$(target)`, `$(common)`, the mount templates `%s:/%s/`, `%sCRC:/%s/`, `%scommon/`, `DlcPack`, and the switch `-forcepack`, each once in `.rdata`. It has **no** `update:/` string (V3).

---

## Layout

### Where the manifests sit

The manifests are small zlib streams (`78 DA`) near the start or end of each archive. A manifest larger than 64 KiB is stored as consecutive 64 KiB zlib pieces; `pack_manifests.py` joins pieces whose inflated size is a multiple of 64 KiB with the next stream.

| Archive | Size (B) | Manifests found (V1/V2) | Offsets |
| :--- | ---: | :--- | :--- |
| `core_bvh4.rpf` | 8,297,921,520 | ContentDef, 3 × ChangeSet, SSetupData | `0x1EE96B000`, `0x1EE96C000`, `0x1EE96E000`, `0x1EE970000`, `0x1EE971690` |
| `core_licenses_data.rpf` | 13,536 | ChangeSet, ContentDef, SSetupData | `0x3000`, `0x31A0`, `0x32B0` |
| `core_restofworld.rpf` | 1,295,760,752 | 8 × ChangeSet, ContentDef (window), SSetupData (tail) | `0x33B5240`…`0x33B6590`; `0x4D3BB000` |
| `core_restofworld001.rpf` | 791,984 | 2 × ChangeSet, ContentDef, SSetupData | `0xC0B30`, `0xC1000`, `0xC11C0`, `0xC12F0` |
| `shared_minigame000.rpf` | 810,581,008 | 13 × ChangeSet, ContentDef, SSetupData | `0x30500330`…`0x305062F0` |
| `shared_minigame000_bvh4.rpf` | 61,987,040 | 3 × ChangeSet, ContentDef, SSetupData | `0x3B1CA40`…`0x3B1D380`, … |
| `story000.rpf` | 20,022,508,672 | 30 × ChangeSet, ContentDef (mid-archive, V2), SSetupData (tail) | `0x3E30E2000`…`0x3E30EA4E0`, ContentDef `0x3E30EB000`; SSetupData `0x4A96EB4F0` |
| `story000_script.rpf` | 78,023,728 | none | — |
| `story000_bvh4.rpf` | 5,632 | 2 × ChangeSet, ContentDef, SSetupData | `0x340`, `0x1000`, `0x12A0`, `0x13C0` |
| `story000_restofworld.rpf` | 198,354,992 | 11 × ChangeSet, ContentDef (window), SSetupData (tail) | `0x4A854F0`…`0x4A871D0`; `0xBD2A000` |
| `common.rpf` (`core`) | 6,642,192 | 26 manifests: ChangeSets, 2 ContentDefs, SSetupData | ContentDef `0x14000`; SSetupData `0x64D000` |

### `SSetupData` per pack

| Pack dir | `deviceName` = `nameHash` | Changeset groups → changeset ids |
| :--- | :--- | :--- |
| `core_bvh4` | `bvhpack` | `GROUP_BVH_RPFS`: `corebvhpack_rpfs` |
| `core_licenses` | `core_licenses` | `GROUP_DEFAULT`: `core_licenses_Licenses` |
| `core_restofworld` | `core_restofworld` | `GROUP_EARLY`: `_anim_early` · `GROUP_AUDIO`: `_audio_rpf` · `GROUP_DEFAULT`: `_binks`, `_character_data`, `_movies`, `_props`, `_vfx` · `GROUP_TTDB`: `_ttdb` |
| `core_restofworld001` | `core_restofworld001` | `GROUP_DEFAULT`: `_ingame_animation`, `_ttdb` |
| `shared_minigame000` | `minigame000` | `GROUP_EARLY`: `_sec_motion` · `GROUP_AUDIO`: `_audio_rpf` · `GROUP_DEFAULT`: `_props`, `_environment`, `_terrain`, `_gameshapes_rpf`, `_gameshapes_manifest`, `_audio_generated`, `_language`, `_scenario`, `_textures`, `_ttdb`, `_watersystem` |
| `shared_minigame000_bvh4` | `minigame000_bvh` | `GROUP_DEFAULT`: `_environment_bvh`, `_props_bvh`, `_terrain_bvh` |
| `story000` | `story000` | `GROUP_AUDIO`: `_audio_rpf`, `_audio_metadata` · `GROUP_DEFAULT` (23): `_environment`, `_terrain`, `_animscenes`, `_animscenes_gestures`, `_audio`, `_binks`, `_camera`, `_camera_loose`, `_cinematic`, `_cinematic_restricted`, `_data`, `_datb`, `_gameshapes_manifest`, `_generic`, `_ingame_animation`, `_itemdatabase`, `_itemdatabase_manual`, `_language`, `_loot_tables`, `_motions`, `_scenario`, `_ttdb`, `_vfx` · `GROUP_GAMEMODE_STORY000`: `_gamemode_story000`, `_gameshapes_rpf`, `_parseddata_gamemode_story000`, `_script`, `_scriptdata` |
| `story000_bvh4` | `story000_bvh` | `GROUP_DEFAULT`: `_environment_bvh`, `_terrain_bvh` |
| `story000_restofworld` | `story000_restofworld` | `GROUP_AUDIO`: `_audio_rpf`, `_audio_metadata` · `GROUP_DEFAULT`: `_animscenes`, `_animscenes_gestures`, `_audio_generated`, `_binks`, `_cinematic`, `_generic`, `_ingame_animation`, `_ttdb`, `_vfx` |
| *(base)* `common.rpf` | `core` | `GROUP_DEFAULT`, `GROUP_EARLY`, `INIT_LEVEL_WITH_MAP_UNLOADED_PRE`, `INIT_LEVEL_WITH_MAP_UNLOADED`, `INIT_SESSION`, `GROUP_SCRIPT_BASIC`, `GROUP_GAMEMODE_BASIC`, `GROUP_GAMEMODE_STORY000` (→ `ELEVATORS_AMERICAS`, `LICENSE_AWARDS`) |

`_x` is short for the pack's prefix (`core_restofworld_…`, `minigame000_…`, `story000_…`). The 9 packs declare **71 changeset ids**; `core` declares 33 more. All packs have `type EXTRACONTENT_LEVEL_PACK` and `order 1`; all but `core_bvh4` also have `minorOrder 0`, `subPackCount 0`, `platformDataUnderRoot false` (`core_bvh4` leaves those fields out).

### `ContentDef`

In 8 of 9 packs it is a flat list of `$(root)/changesets/ccs_<lower(id)>.meta`; the file name equals the lower-cased id in every pack where both were found. `core_bvh4` is the exception. Its includes carry **platform attributes**:

```xml
<Item platform="ps5" subplatform="original"><loadPath>$(root)/include/ps5_corebvh_rpfs.meta</loadPath></Item>
<Item platform="ps5" subplatform="trinity"> <loadPath>$(root)/include/ps5_bvh8_rpfs.meta</loadPath></Item>
<Item platform="xbsx">                      <loadPath>$(root)/include/xbsx_corebvh_rpfs.meta</loadPath></Item>
```

The Xbox archive contains **three identical copies** of the `corebvhpack_rpfs` changeset at `0x1EE96C000`, `0x1EE96E000`, `0x1EE970000` (1,276 files each, 157,888 B inflated; each stored as 2 zlib pieces). **Hypothesis:** these are the three platform includes above, built from the same list.

### Per-pack changesets (found in plaintext)

| Pack | Changesets → files (`fileType`) |
| :--- | :--- |
| `core_bvh4` | `corebvhpack_rpfs` → 1,276 `$(target)/…_bvh.rpf` files, no `fileType` |
| `core_licenses` | `core_licenses_Licenses` → 1 (`RPF_FILE`: `$(target)/data/licenses/license_additional_content.rpf`) |
| `core_restofworld` | `_anim_early` 3 (`RPF_FILE`×2, `SECMOTION_GENERATED_FILE`) · `_audio_rpf` 1 (`AUDIO_RPF_FILE`) · `_binks` 11 (`BINK_FILE`) · `_character_data` 4 (`METAPED_ASSETS`×3, `RPF_FILE`) · `_movies` 1 · `_props` 2 · `_ttdb` 7 (`TILED_TEXTURE_FILE`×5, `TILED_TEXTURE_DUPE_FILE`, `VFX_TEXTURE_ATLAS_METADATA_FILE`) · `_vfx` 4 (`RPF_FILE`×2, `VFXPROJDECAL_FILE`, `PTFXASSETINFO_FILE`) |
| `core_restofworld001` | `_ingame_animation` 1 (`RPF_FILE`) · `_ttdb` 2 (`TILED_TEXTURE_FILE`, `TILED_TEXTURE_DUPE_FILE`) |
| `shared_minigame000` | `_audio_generated` 1 · `_audio_rpf` 5 (`AUDIO_RPF_FILE`) · `_environment` 8 (MapChange) · `_gameshapes_manifest` 3 (`GAME_SHAPE_LAYER_FILE`) · `_gameshapes_rpf` 1 (MapChange) · `_language` 13 (`TEXTFILE_METAFILE`) · `_props` 4 (MapChange) · `_scenario` 2 (`RPF_FILE`, `SCENARIO_MANIFEST_FILE`) · `_sec_motion` 2 · `_terrain` 10 (MapChange) · `_textures` 3 · `_ttdb` 3 · `_watersystem` 2 (`SHORE_WAVE_PLACEMENT_DATA_FILE`, `RPF_FILE`) |
| `shared_minigame000_bvh4` | `_environment_bvh` 2, `_props_bvh` 2, `_terrain_bvh` 4 (all `RPF_FILE`, MapChange) |
| `story000_bvh4` | `_environment_bvh` 1, `_terrain_bvh` 59 (all `RPF_FILE`, MapChange) |
| `story000_restofworld` | `_animscenes` 2 · `_animscenes_gestures` 1 · `_audio_generated` 1 · `_audio_metadata` 1 (`AUDIO_RPF_FILE`) · `_audio_rpf` 2 (`AUDIO_RPF_FILE`) · `_binks` 7 (`BINK_FILE`) · `_cinematic` 6 · `_generic` 1 · `_ingame_animation` 2 · `_ttdb` 2 (`TILED_TEXTURE_FILE`, `VFX_TEXTURE_ATLAS_METADATA_FILE`) · `_vfx` 3 (`RPF_FILE`×2, `PTFXASSETINFO_FILE`) |
| `story000` | `_animscenes` 24 · `_animscenes_gestures` 1 · `_audio` 6 · `_audio_metadata` 1 (`AUDIO_RPF_FILE`) · `_audio_rpf` 13 (`AUDIO_RPF_FILE`) · `_binks` 271 (`BINK_FILE`) · `_camera` 1 · `_camera_loose` 1 (`CAMERA_DATA_MANAGER_FILE`) · `_cinematic` 256 · `_cinematic_restricted` 4 · `_data` 12 (`RPF_FILE`×5 + 7 data-file types such as `DOOR_LOGIC_FILE`, `COLLECTIBLES_FILE`) · `_datb` 1 · `_environment` 3 (MapChange) · `_gamemode_story000` 2 · `_gameshapes_manifest` 1 · `_gameshapes_rpf` 2 (`RPF_FILE`, `VEHICLEGEN_OVERVIEW_FILE`) · `_generic` 1 · `_ingame_animation` 30 · `_itemdatabase` 2 · `_itemdatabase_manual` 4 (`ITEMDATABASECATALOG_SP_*`) · `_language` 13 (`TEXTFILE_METAFILE`) · `_loot_tables` 9 · `_motions` 2 · `_parseddata_gamemode_story000` 1 · `_scenario` 2 · `_script` 1 (flags `Persistent ScriptRPF NoFileReplacement`, no `fileType`) · `_scriptdata` 1 · `_terrain` 71 (MapChange) · `_ttdb` 5 · `_vfx` 4 |

**All 71 pack changeset ids are found in plaintext**: 22 in the default 16 MiB head/tail windows, and 49 more with the windows in V2 (8 in `core_restofworld.rpf`, 11 in `story000_restofworld.rpf`, 30 in `story000.rpf`, where they sit about 16.7 GB into the 20 GB archive). In every pack except `core_bvh4` the `ContentDef` follows its changesets directly; the `SSetupData` is always the last manifest, near the end of the archive.

---

## Field semantics

- **`SSetupData.contentChangeSetGroups`**: group name → changeset ids. The group names look like load phases (`GROUP_EARLY`, `INIT_LEVEL_WITH_MAP_UNLOADED_PRE`, `INIT_SESSION`, `GROUP_GAMEMODE_STORY000`, …). **Hypothesis:** the engine applies each group at the matching phase; `GROUP_GAMEMODE_STORY000` loads only for the story game mode.
- **`ContentDef` `platform` / `subplatform`**: **Hypothesis:** the loader keeps only includes whose `platform` matches the running platform (`xbsx` here). The values `ps5` + `original` / `trinity` suggest a separate BVH8 build for one PS5 model.
- **Path macros**: `$(root)` is the pack's own root (manifests use it for `changesets/` and `include/`); `$(target)` is where registered files live; `$(common)` is used for shared movies (`$(common)/movies/…`). **Hypothesis:** `$(target)` resolves to the pack's own device (its mount point). *(T068: the earlier argument that the macros sit next to the `%s:/%s/` template in `.rdata` is dropped. `.rdata` strings are pooled and sorted by suffix, so neighbours share endings and adjacency says nothing about code: `$(root)` at `0x06789D33` sits between unrelated format strings. The macro meaning stays a hypothesis; see [pack_discovery_and_mod_packs.md](pack_discovery_and_mod_packs.md).)*
- **`MapChange`**: set on all map changesets (environment, props, terrain, BVH): 11 of the 71 pack changesets. All 11 add map regions that `core` does not register (0 exact or stem path matches against `core`'s 3,008 registered paths), so they add regions and do not replace tiles. **Hypothesis:** these are applied as map data changes rather than plain file registrations. Counts and the other analyses over a `dump` folder (`classify`, `overlap`, `bvh-mirror`): [pack_discovery_and_mod_packs.md](pack_discovery_and_mod_packs.md).

---

## Verification

All commands are read-only. Run them from the repo root.

**V1. Default scan** (every `pack\*\*.rpf` + `common.rpf`, 16 MiB head + 16 MiB tail each, about 10 s):
```
python -B tools/pack_manifests.py scan --limit 3
```
Output summary: one block per archive, e.g.
- `core_bvh4.rpf ... manifests found: 5`; `@0x1EE96B000 ContentDef: 3 include(s)` with the three `platform=` lines above; `ChangeSet corebvhpack_rpfs: 1276 file(s), 157,888 B` at `0x1EE96C000`, `0x1EE96E000`, `0x1EE970000`; `copies: {'corebvhpack_rpfs': 3}`.
- `core_licenses_data.rpf ... declared changeset ids 1; found as plaintext 1`.
- `shared_minigame000.rpf ... manifests found: 15`; `declared changeset ids 13; found as plaintext 13; ContentDef has ccs_<lower(id)>.meta for 13/13`.
- `story000.rpf ... manifests found: 1`; `@0x4A96EB4F0 SSetupData deviceName=story000`; `declared changeset ids 30; found as plaintext 0` (its changesets lie outside the default windows; see V2).
- `core_restofworld.rpf ... declared changeset ids 8; found as plaintext 0` and `story000_restofworld.rpf ... declared changeset ids 11; found as plaintext 0` (same reason).
- `common.rpf ... manifests found: 26`; `@0x14000 ContentDef: 28 include(s)`; `@0x64D000 SSetupData deviceName=core`; `declared changeset ids 33; found as plaintext 10`.
- Last line: `Total declared changeset ids: 104; found as plaintext: 32` (71 + 33 declared; 22 + 10 found).

**V2. Windows for `core_restofworld`, `story000_restofworld` and `story000`:**
```
python -B tools/pack_manifests.py scan pack/core_restofworld/core_restofworld.rpf --window 1000000:6000000 --limit 0
python -B tools/pack_manifests.py scan pack/story000_restofworld/story000_restofworld.rpf --window 4000000:5000000 --limit 0
python -B tools/pack_manifests.py scan pack/story000/story000.rpf --window 3E30E0000:3E30F0000 --limit 0
python -B tools/pack_manifests.py scan pack/story000/story000.rpf --full --limit 3
```
Output summary: `core_restofworld.rpf ... manifests found: 9` (8 ChangeSets from `@0x33B5240`, ContentDef `@0x33B6590` with 8 includes); `story000_restofworld.rpf ... manifests found: 12` (11 ChangeSets from `@0x4A854F0`, ContentDef `@0x4A871D0` with 11 includes); `story000.rpf ... manifests found: 31` (30 ChangeSets from `@0x3E30E2000`, ContentDef `@0x3E30EB000` with 30 includes). The `--full` run (whole 20 GB, about 4 min, bounded memory) finds the same 30 + ContentDef + the `SSetupData` (`manifests found: 32`) and ends `declared changeset ids 30; found as plaintext 30; ContentDef has ccs_<lower(id)>.meta for 30/30`; there is no other manifest of the three types in the archive.

**V3. Executable strings:**
```
python -B tools/platform_meta.py strings game_scarlett_master.exe -- setup2.xml '$(root)' '$(target)' '$(common)' '%s:/%s/' '%sCRC:/%s/' '%scommon/' DlcPack -forcepack update:/ americas://Story000/startContent
```
Output summary: `1x A .rdata RVA 0x0677FDC9 'setup2.xml'`, `0x06789D33 '$(root)'`, `0x06789D3B '$(target)'`, `0x06789D71 '$(common)'`, `0x06789792 '%s:/%s/'`, `0x0678979A '%sCRC:/%s/'`, `0x067897A5 '%scommon/'`, `0x06780845 'DlcPack'`, `0x067807CE '-forcepack'`; `MISSING 'update:/'`; `4x ... 'americas://Story000/startContent'`.

**V4. Write the manifest texts to scratch** (for reading; they stay outside the repo):
```
python -B tools/pack_manifests.py dump pack/story000_bvh4/story000_bvh4.rpf --out D:\GTA6-work\T067\manifests
```

**Offline tests:** `python -B -m unittest tests.test_t067_tools` (setup parsing, platform attributes, 64 KiB stitching).

---

## Open questions

- Whether the `ps5` / `trinity` includes mean a separate BVH8 data set for one PS5 model, and whether the PS5 build ships it (see [ps5_dump.md](ps5_dump.md)).
- What exactly `GROUP_*` and `INIT_*` phases correspond to in the engine's startup.
