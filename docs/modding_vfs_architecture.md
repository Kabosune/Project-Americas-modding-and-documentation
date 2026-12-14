# VFS Mounts, DLC Packs & RAGE 9 Modding Architecture

## Overview

This doc maps GTA VI's (Xbox Series X|S / RAGE 9) virtual filesystem mounts, GDK chunk and pack layout, `CDataFileMgr` content change sets, and the **43 streaming `*Store` names** (36 run-start strings + 7 tail-merged). It cross-references `game_scarlett_master.exe` against `common.rpf`, three small pack archives, and the headers of all 22 top-level and pack RPF9 archives. Every figure comes from a command in §6 Verification.

> **Tool:** [`tools/vfs_map.py`](../tools/vfs_map.py) (`mounts`, `dlc-tree`, `datafile-types`, `stores-crossref`, `mod-check`). It reuses `doc_verify_rpf9.py` for the streamed, UTF-8-BOM-aware zlib XML scan, `exe_inspect.py` (`analyze_subsystems()`) for the exe VFS paths and non-VFS URIs, and `exe_addrmap.py` for the store list. See also [world_and_mounts.md](world_and_mounts.md), [rpf9.md](rpf9.md) and [executable_scarlett.md](executable_scarlett.md) §5.

**XML scan scope.** By default `mounts`, `datafile-types` and `mod-check` scan four archives for intact, unencrypted zlib streams that decode to XML: `common.rpf`, `pack/core_licenses/core_licenses_data.rpf`, `pack/story000_bvh4/story000_bvh4.rpf` and `pack/core_restofworld001/core_restofworld001.rpf`. That gives **351 XML streams, 52 of them UTF-8-BOM-prefixed**. [world_and_mounts.md](world_and_mounts.md) uses the same scan without `core_restofworld001.rpf` (115 / 1,063 / 2,934). `--rpf` reproduces that set exactly (§6).

---

## 1. VFS Mount Prefixes & Scarlett `.z*` Extension

The exe's `.rdata` holds **64 VFS paths**. The mount pattern also matches **1 non-VFS URI**, `ms-windows-store://offerwallet`. It matches only through the `store:/` tail of its scheme, so `exe_inspect.classify_vfs_candidate` lists it under `non_vfs_uris` and not under `vfs_paths` (T023). `vfs_map.py mounts` prints both lists. The four-archive XML scan holds **2,937 distinct `<filename>` entries** (2,937 entries in total, so no repeats).

| Mount prefix | EXE `.rdata` paths | Distinct XML `<filename>`s | Role (**Hypothesis:**, from the name and example paths) |
| :--- | :-: | :-: | :--- |
| `common:/` | 36 | 31 | Platform-independent data (`common.rpf`: XML metadata, AI, tuning, timecycle, `fallback_heightmap.dat`) |
| `platform:/` | 17 | 2,295 | Platform-specific Scarlett resources (`levels.rpf`, `data.rpf`, `navmeshes.rpf`, `textures.rpf`, `ui/loose`, `gameconfig`) |
| `$(common)/` | – | 524 | Path macro in pack content XMLs, presumably expanding to the pack's common mount |
| `$(target)/` | – | 87 | Path macro in pack content XMLs, presumably expanding to the pack's platform mount |
| `americas://` | 7 | 0 | Content launch URIs (`americas://Story000/startContent?MODE=Story000#Code`, `americas://%s/startContent?MODE=%s`) |
| `%s_common:/` | 1 | 0 | Per-pack common mount template (e.g. `story000_common:/`) |
| `%s_platform:/` | 1 | 0 | Per-pack platform mount template (e.g. `story000_platform:/`) |
| `commoncrc:/` | 1 | 0 | Integrity-checked common mount (`commoncrc:/data/visualsettings`) |
| `extra:/` | 1 | 0 | Add-on / extra-content mount root |
| `ms-windows-store://` (not a VFS mount) | 0 (+1 non-VFS URI) | 0 | Microsoft Store protocol URI (`ms-windows-store://offerwallet`), not a game mount. Not part of the 64 |
| **Total** | **64** (+1 non-VFS URI) | **2,937** | |

`–` means not counted: the exe's VFS filter only matches `name:/` paths. XML prefixes are lower-cased: 2 of the 31 `common:/` entries are spelled `COMMON:/`. The tool prints the `americas` prefix as `americas:/` because it splits on `:/`. It prints the non-VFS URI in full on its own line (`EXE non-VFS URIs matched by the mount pattern: 1`), not in the prefix counts.

- **Scarlett platform extension:** the exe has exactly one `.z*` path, `platform:/levels/%s/navmeshes/navmeshes_swaps.zmt`. **Hypothesis:** `.z*` is the Scarlett resource prefix, continuing the earlier RAGE convention (`.x*` Xbox 360, `.y*` PC / Gen8). That earlier convention is outside knowledge and was not checked here.
- **Direct EXE ↔ XML path overlap:** 2 exe paths occur as substrings of XML filenames: `common:/data` and `common:/data/ai/pedmotiondata`.

---

## 2. GDK Package, Layout Chunks & 22-Archive RPF9 Tree

- **GDK identity (`MicrosoftGame.Config`):** `Name=RockstarGamesInc.28872443D20A7`, `Version=1.0.2.1`, `TitleId=7952987A`.
- **Streaming install layout (`layout_3202719e-b4b4-421c-9f8f-70d1c4a7d60b_xs.xml`):** **25 chunks**, marker `Launch`.
- **Total RPF9 footprint:** **22 archives** (12 in the game root + 10 under `pack/`), **150.23 GiB** in total. Each archive has one of **4 `key_id` values** (`+0x28`). These are identifier values only, not keys.
  - `0xD98004D5` (**8** archives): `anim.rpf`, `levels.rpf`, `navmeshes.rpf`, `packs.rpf`, `core_bvh4.rpf`, `core_licenses_data.rpf`, `core_restofworld001.rpf`, `shared_minigame000_bvh4.rpf`
  - `0xD5C19F6B` (**6** archives): `data.rpf`, `textures.rpf`, `core_restofworld.rpf`, `shared_minigame000.rpf`, `story000.rpf`, `story000_restofworld.rpf`
  - `0xDA72573E` (**5** archives): `appdata0.rpf`, `common.rpf`, `movies.rpf`, `shaders.rpf`, `story000_bvh4.rpf`
  - `0xC0A92754` (**3** archives): `audio.rpf`, `script.rpf`, `story000_script.rpf`

### Pack-scoped layout (`pack/<pack_name>/`)
The 10 pack RPF9s sit in 9 pack directories. Each directory holds one RPF9 named after the pack (`core_licenses/` holds `core_licenses_data.rpf`). Only `pack/story000/` holds a second archive, `story000_script.rpf`. Raytracing BVH4 data is its own pack (`*_bvh4`), not a file inside the base pack. The 4 packs with a `data/ttdb/` folder hold **11 `.ttpf` files** (**1.12 GiB**). Sizes are as `dlc-tree` prints them, in MB = 2^20 bytes.

| Pack directory | RPF9(s) | `.ttpf` files |
| :--- | :--- | :--- |
| `core_bvh4/` | `core_bvh4.rpf` 7,913.51 MB | – |
| `core_licenses/` | `core_licenses_data.rpf` 0.01 MB | – |
| `core_restofworld/` | `core_restofworld.rpf` 1,235.73 MB | 5: `textures_loose`, `peds/ttdb_peds`, `props/ttdb_props`, `ui/ttdb_ui`, `vfx/ttdb_vfx` |
| `core_restofworld001/` | `core_restofworld001.rpf` 0.76 MB | 1: `ui/ttdb_ui` |
| `shared_minigame000/` | `shared_minigame000.rpf` 773.03 MB | 2: `maps/ttdb_maps`, `terrain/ttdb_terrain_image_based` |
| `shared_minigame000_bvh4/` | `shared_minigame000_bvh4.rpf` 59.12 MB | – |
| `story000/` | `story000.rpf` 19,094.95 MB + `story000_script.rpf` 74.41 MB | 3: `maps/ttdb_maps`, `terrain/ttdb_terrain_image_based`, `vfx/ttdb_vfx` |
| `story000_bvh4/` | `story000_bvh4.rpf` 0.01 MB | – |
| `story000_restofworld/` | `story000_restofworld.rpf` 189.17 MB | – |

---

## 3. `CDataFileMgr` Content Change Sets

The four-archive scan finds **351 XML streams** with **147 distinct root tags**. Among them are **28 `CDataFileMgr__ContentChangeSetDef`** roots. The streams hold **1,066 `<fileType>` entries** across **117 distinct values**:

| `<fileType>` | Entries | Purpose (**Hypothesis:**, from the name) |
| :--- | :-: | :--- |
| `BINK_FILE` | 474 | Bink video registrations |
| `PERMANENT_ITYP_FILE` | 248 | Permanent `CMapTypes` archetype registries (presumably `MapTypesStore`) |
| `RPF_FILE` | 65 | Archive registrations (3 in `common.rpf`, 60 in `story000_bvh4.rpf`, 1 in `core_licenses_data.rpf`, 1 in `core_restofworld001.rpf`; see [world_and_mounts.md](world_and_mounts.md)). The 60 `story000_bvh4` files are not shipped on Xbox ([bvh_raytracing_packs.md](bvh_raytracing_packs.md)) |
| `GAME_SHAPE_LAYER_FILE` | 65 | Shape layer data |
| `TIMECYCLEMOD_FILE` | 50 | Timecycle modifiers |
| `PROP_CONTAINER_FILE` | 25 | Prop container definitions |
| `TEXTFILE_METAFILE` | 13 | Text metadata |
| `DESIRED_PED_INFO_FILE` | 9 | Ped streaming and population profiles |
| `DYNAMIC_MAP_SCENE_FILE` | 5 | Dynamic map scene definitions |
| `GRIDSTREAMER_INFO_FILE` | 4 | `GridAtlasInfo` streaming grids |
| `PTFXASSETINFO_FILE` | 2 | Particle asset info |
| 106 single-entry values | 106 | e.g. `CAMERA_DATA_MANAGER_FILE`, `VEHICLE_LAYOUT_SET_FILE`, `SCENARIO_INFO_MGR_FILE`, `PED_BODYTYPES_FILE`, `GRAPHICS_DEFINITIONS_DATA_FILE`, `SHORE_WAVE_PLACEMENT_DATA_FILE` |
| **Total** | **1,066** | 117 distinct values |

The `RPF_FILE` per-archive split comes from `doc_verify_rpf9.py zlib-scan` (§6): 64 for the first three archives, and `core_restofworld001.rpf` adds 1 more. Dropping `core_restofworld001.rpf` (the world_and_mounts.md set) gives 115 distinct / 1,063 entries / 2,934 filenames / 26 `ContentChangeSetDef` roots. The archive adds `TILED_TEXTURE_FILE` and `TILED_TEXTURE_DUPE_FILE` (1 each) and one `RPF_FILE`.

**Earlier figures (BOM bug).** Before T019 this doc quoted 299 XMLs, 14 `ContentChangeSetDef`s, 233 entries over 109 values, `PERMANENT_ITYP_FILE` 86 and 1,065 filenames. The old scan treated a stream as XML only if its first non-whitespace byte was `<`, so it skipped every UTF-8-BOM XML. That is 41 streams in `common.rpf` and all 11 in the three packs. `--legacy-no-bom` reproduces each old number exactly (§6). The whole difference is those 52 BOM streams; the shared non-BOM streams give identical counts. Eight fileTypes occur only in BOM streams: `BINK_FILE`, `RPF_FILE`, `TEXTFILE_METAFILE`, `TILED_TEXTURE_DUPE_FILE`, `TILED_TEXTURE_FILE`, `TIMECYCLEMOD_FILE`, `VFXENTITYINFO_FILE` and `VFXPROJDECAL_FILE`.

---

## 4. Streaming `*Store` Cross-Reference (43 names)

`python -B tools/vfs_map.py stores-crossref` takes the store list from `exe_addrmap.py stores`, so the names, tail-merge offsets and the extension pairing are T018's ([executable_scarlett.md](executable_scarlett.md) §5, [exe_address_map.md](exe_address_map.md) §4.8):
- **36 run-start names.** The regex `^…Store$` matches 37 run-start strings. One of them, `RemoveFromStore`, is not a store and is excluded.
- **7 tail-merged names.** These are suffixes that code references inside a longer run start: `DrawableStore` = `BvhDrawableStore`+3, `DwdStore` = `BvhDwdStore`+3, `FragmentStore` = `BvhFragmentStore`+3, `MotionStore` = `SecMotionStore`+3, `FaceEngineSetupStore` = `LegacyFaceEngineSetupStore`+6, `MetaDataStore` = `CoverMetaDataStore`+5, `wdbStore` = `fwdbStore`+1. The tool derives the offsets from the name-string RVAs and checks them against its static table (`Static TAIL_MERGED table matches the exe: True`).
- **Total: 43.** Every name has a row in `vfs_map`'s table (`Mapped: 43/43`). The row's archive and format columns are **Hypothesis:** guesses from the name only. RPF9 TOCs are encrypted, so no store has been tied to an archive entry.

| Group (by name, as in executable_scarlett.md §5) | Stores | Count |
| :--- | :--- | -: |
| Raytracing BVH4 | `BvhDrawableStore`, `BvhDwdStore`, `BvhFragmentStore` | 3 |
| Geometry (classic) | `DrawableStore`†, `DwdStore`†, `FragmentStore`† | 3 |
| Animation & Motion Matching | `AnimStore`, `AnimSceneStore`, `AnimSceneDictionaryStore`, `AnimScriptDataStore`, `ClipStore`, `FrameFilterStore`, `JointLimitDictStore`, `MotionMatcherStore`, `PoseMatcherStore`, `RigStore`, `SecMotionStore`, `SecMotionAssetMapStore`, `MotionStore`† | 13 |
| Facial engine | `FacialIdentityStore`, `FacialTangentSpaceLutStore`, `LegacyFaceEngineSetupStore`, `FaceEngineSetupStore`† | 4 |
| GPU Compute Graphs | `ComputeGraphStore`, `ComputeGraphConstantsStore`, `ComputeSchemeStore` | 3 |
| World / Map / Textures / VFX | `MapDataStore`, `MapTypesStore`, `TxdStore`, `HeightMapStore`, `ImageMaskStore`, `PtFxAssetStore`, `CoverMetaDataStore`, `KitMetaDataStore`, `TextMetaDataStore`, `MetaDataStore`† | 10 |
| Script / UI / Core | `ScriptStore`, `ScaleformStore`, `NetworkDefStore`, `ExternalAllocationsStore`, `fwDummyStore`, `fwdbStore`, `wdbStore`† | 7 |
| **Total** | 36 run starts + 7 tail-merged (†) | **43** |

**Extensions (Hypothesis:, name-based).** `exe_addrmap.STORE_EXT_HYPOTHESES` pairs 35 stores with an extension string from the exe's resource-extension registries. All 35 pairings are name-based and **0 of 35** have address evidence (`Extension links: 35 (addr 0, name/Hypothesis 35)`). Examples are `AnimSceneStore` → `#as` and `AnimSceneDictionaryStore` → `#ascd`. For `#as`, Scarlett `zas` sits at registry `0x0618D9A0` slot 31. The registry's z → i → # blocks (47/47 at +52 / +104 slots) put `ias` and `#as` at slots 83 and 135. More examples are `ClipStore` → `#cd`, `MapTypesStore` → `#typ`, `TxdStore` → `#td` and `ScaleformStore` → `gfx` (platform-neutral). No extension is paired with the 8 stores `ExternalAllocationsStore`, `FaceEngineSetupStore`, `fwdbStore`, `fwDummyStore`, `MetaDataStore`, `MotionStore`, `TextMetaDataStore` and `wdbStore`. The full per-store list is in the tool output and in `stores_crossref.csv`.

---

## 5. Add-On & Replacement Modding Integration Points

**Hypothesis:** this whole section is a design reading of the strings above. None of it has been exercised in the running game.
1. **Mount-layer overrides.** The exe has the mount templates `%s_common:/` and `%s_platform:/` and the root `extra:/`. An add-on pack laid out like `pack/<name>/<name>.rpf` could be mounted through them without changing the base archives.
2. **Metadata registration.** The exe has `common:/data/levels/%s/dlclist.xml`, `platform:/data/gameconfig` and `common:/data/ModelTagMappings.meta`. *(T068: no `dlclist.xml` exists in any of the 954 + 28,509 intact zlib streams of `common.rpf` and `data.rpf`; treat the path as unused or legacy (**Hypothesis**), not as an available hook. Pack discovery and ranked mod-pack routes: [pack_discovery_and_mod_packs.md](pack_discovery_and_mod_packs.md).)* Pack content XMLs register files through `CDataFileMgr__ContentChangeSetDef` (`PERMANENT_ITYP_FILE`, `DYNAMIC_MAP_SCENE_FILE`, `RPF_FILE`, …). `americas` is the only level name in the XML filenames ([world_and_mounts.md](world_and_mounts.md)).
3. **Sidecar synchronization.** Replacing textures or world geometry would also need the pack-scoped TTDB sidecars (`pack/<name>/data/ttdb/*.ttpf`; see [ttpf_rds5_etpf.md](ttpf_rds5_etpf.md)) and, for raytraced geometry, the matching `*_bvh4` pack.

---

## 6. Verification

Run from the repo root with the game at `D:\Games\GTA6` (or `--game-dir` / env `GTA6_DIR`). `vfs_map.py` is read-only. Only `stores-crossref` writes files, as CSVs under `--out` (default `D:\GTA6-work\vfs_map`). The `.txt` outputs for T019 are in `D:\GTA6-work\T019\`.

```powershell
# §1: "EXE VFS paths (`game_scarlett_master.exe`): 64", prefixes common:/ 36, platform:/ 17, americas:/ 7,
#     %s_common:/ 1, %s_platform:/ 1, commoncrc:/ 1, extra:/ 1 (no ms-windows-store:/);
#     "EXE non-VFS URIs matched by the mount pattern: 1" / "- ms-windows-store://offerwallet"; "Unencrypted zlib XMLs counted: 351 across 4 archives (UTF-8 BOM: 52)";
#     "XML `<filename>` entries: 2937 total (2937 distinct, ...)"; prefixes platform:/ 2295, $(common)/ 524, $(target)/ 87,
#     common:/ 31; "Cross-referenced EXE paths appearing in XMLs: 2"; one `.z*` path (navmeshes_swaps.zmt)
python -B tools/vfs_map.py mounts

# §1 / §6 note: same split from exe_inspect itself: "Streaming *Store names (43: 36 run starts + 7 tail-merged)",
#     "VFS Mount Paths (64)", "by prefix: common:/ 36, platform:/ 17, americas:// 7, %s_common:/ 1, %s_platform:/ 1,
#     commoncrc:/ 1, extra:/ 1", "Non-VFS URIs matched by the mount pattern (1)" / "ms-windows-store://offerwallet"
python -B tools/exe_inspect.py subsystems

# §1: exact exe strings for the americas:// (7), ms-windows-store, commoncrc, dlclist, gameconfig, ModelTagMappings, extra:/ rows
python -B tools/exe_addrmap.py strings --grep "americas:/|navmeshes_swaps|ms-windows-store" --out D:\GTA6-work\T019\addrmap
python -B tools/exe_addrmap.py strings --grep "dlclist|gameconfig|ModelTagMappings|extra:/|_common:/|_platform:/|commoncrc" --out D:\GTA6-work\T019\addrmap

# §2: GDK identity, "25 chunks, markers=['Launch']", "RPF9 Archives (22 total, 150.23 GiB)", per-archive sizes,
#     key_id 8/6/5/3, "Pack-scoped TTDB `.ttpf` files (11 files, 1.12 GiB)"
python -B tools/vfs_map.py dlc-tree

# §3: per archive xml/bom/<fileType> = common.rpf 340/41/1002, core_licenses_data 3/3/1, story000_bvh4 4/4/60,
#     core_restofworld001 4/4/3; "Distinct XML root tags: 147"; "CDataFileMgr__ContentChangeSetDef roots: 28";
#     "117 unique, 1066 total entries"; table counts; "fileType values with exactly 1 entry: 106"
python -B tools/vfs_map.py datafile-types --limit 0

# §3: world_and_mounts.md set: 347 XMLs (48 BOM), 26 ContentChangeSetDef, "115 unique, 1063 total entries",
#     single-entry 104; mounts: 2934 distinct filenames
python -B tools/vfs_map.py datafile-types --limit 0 --rpf common.rpf --rpf pack/story000_bvh4/story000_bvh4.rpf --rpf pack/core_licenses/core_licenses_data.rpf
python -B tools/vfs_map.py mounts --rpf common.rpf --rpf pack/story000_bvh4/story000_bvh4.rpf --rpf pack/core_licenses/core_licenses_data.rpf

# §3 cross-check with the independent scan: "115 distinct, 1063 entries", "<filename> entries (distinct): 2934"
python -B tools/doc_verify_rpf9.py zlib-scan common.rpf pack/story000_bvh4/story000_bvh4.rpf pack/core_licenses/core_licenses_data.rpf
# Same four archives as vfs_map: 351 XMLs, "117 distinct, 1066 entries", 2937 filenames, ContentChangeSetDef 28 (--top 200),
#     RPF_FILE 65, prefixes "common:/ x29, COMMON:/ x2"; the per-archive line for core_restofworld001.rpf shows "<fileType> entries=3"
python -B tools/doc_verify_rpf9.py zlib-scan common.rpf pack/core_licenses/core_licenses_data.rpf pack/story000_bvh4/story000_bvh4.rpf pack/core_restofworld001/core_restofworld001.rpf --top 200
# §3 RPF_FILE per archive, one archive per run: common.rpf 3, story000_bvh4.rpf 60, core_licenses_data.rpf 1,
#     core_restofworld001.rpf 1 (plus TILED_TEXTURE_FILE 1, TILED_TEXTURE_DUPE_FILE 1)
python -B tools/doc_verify_rpf9.py zlib-scan common.rpf --top 200
python -B tools/doc_verify_rpf9.py zlib-scan pack/story000_bvh4/story000_bvh4.rpf --top 200
python -B tools/doc_verify_rpf9.py zlib-scan pack/core_licenses/core_licenses_data.rpf --top 200
python -B tools/doc_verify_rpf9.py zlib-scan pack/core_restofworld001/core_restofworld001.rpf --top 200

# §3 old figures: 299 XMLs (0 BOM), 14 ContentChangeSetDef, "109 unique, 233 total entries", PERMANENT_ITYP_FILE 86,
#     PROP_CONTAINER_FILE 25; mounts: 1065 filenames, platform:/ 1030, common:/ 31
#     The 8 BOM-only fileTypes are the names in the first listing missing from this one.
python -B tools/vfs_map.py datafile-types --limit 0 --legacy-no-bom
python -B tools/vfs_map.py mounts --legacy-no-bom

# §4: "Stores: 43  with name function: 42  with direct caller: 38"; "Extension links: 35 (addr 0, name/Hypothesis 35)";
#     "43 stores (36 run starts + 7 tail-merged)"; "Mapped: 43/43"; Groups BVH4=3, GEOMETRY=3, ANIM=13, FACIAL=4,
#     COMPUTE=3, WORLD=10, CORE=7; "Static TAIL_MERGED table matches the exe: True"; AnimSceneStore "#as (zas)",
#     AnimSceneDictionaryStore "#ascd (zascd)"; 8 rows with ext "-"
python -B tools/vfs_map.py stores-crossref
# AnimSceneStore row: "zas 0x0618DA98 31"; "0x0618D9A0: 156 string slots ... block stride 52 slots; z->i->#: 47/47"
python -B tools/exe_addrmap.py stores

# Summary of the above (22 archives, 351 XMLs, 28 ContentChangeSetDefs, 117 fileTypes / 1066 entries,
#     PERMANENT_ITYP_FILE 248, PROP_CONTAINER_FILE 25)
python -B tools/vfs_map.py mod-check

# Offline tests (no game needed): BOM + plain XML both found, 43 = 36 + 7 store table, tail-merge suffixes,
#     `mounts` prints the VFS paths and the non-VFS URIs as separate lists (fake exe, synthetic RPF); "Ran 9 tests ... OK"
python -B -m unittest tests.test_vfs_map

# Earlier VFS figure (note below): pre-T023 tools (commit 43cc74c) print "EXE VFS paths (`game_scarlett_master.exe`): 65"
#     with "'ms-windows-store:/': 1" in the prefixes
git archive -o D:\GTA6-work\T025\pre_t023.tar 43cc74c tools
New-Item -ItemType Directory -Force D:\GTA6-work\T025\pre_t023 | Out-Null
tar -xf D:\GTA6-work\T025\pre_t023.tar -C D:\GTA6-work\T025\pre_t023
python -B D:\GTA6-work\T025\pre_t023\tools\vfs_map.py mounts
```

**Earlier store and VFS figures.** Before T019 the store list came from `exe_inspect.Pe64Image.analyze_subsystems()["streaming_stores"]`. That was a plain `…Store` filter over `.rdata` string runs, so it gave 37 names: it included `RemoveFromStore` and missed the tail-merged names. Since T023 the same key returns the 43 names, using the `exe_addrmap` selection (`exe_inspect.py subsystems` above). `stores-crossref` still reads `exe_addrmap.py stores` directly. Before T023 `analyze_subsystems()["vfs_paths"]` also held `ms-windows-store://offerwallet`, so `mounts` printed `EXE VFS paths: 65` with a `ms-windows-store:/ 1` prefix.

## 7. Open questions
- What `$(common)/` and `$(target)/` expand to in pack content XMLs. They presumably map to the `%s_common:/` and `%s_platform:/` mounts, but this is not verified.
- Whether `wdbStore` is a separate store or code that only wants the tail of `fwdbStore` (see executable_scarlett.md §5).
- Store ↔ archive ↔ extension pairing: all 43 archive and format columns, and all 35 extension pairings, are name-based. Address evidence (e.g. a store's registration code referencing its extension string) would settle them.
- The other packs (`core_restofworld`, `shared_minigame000`, `story000`, …) were not scanned for content XMLs here. `doc_verify_rpf9.py zlib-scan --all` (150 GB) would list them.
