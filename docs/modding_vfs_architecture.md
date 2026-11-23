# VFS Mounts, DLC Packs & RAGE 9 Modding Architecture

Empirical map of GTA VI's (Xbox Series X|S / RAGE 9) virtual filesystem mounts, GDK chunk/pack layout, `CDataFileMgr` content change sets, and 37 streaming `*Store`s — cross-referenced between `game_scarlett_master.exe`, `common.rpf`, and all 22 top-level/pack RPF9 archives.

> **Tool:** [`tools/vfs_map.py`](../tools/vfs_map.py) (`mounts`, `dlc-tree`, `datafile-types`, `stores-crossref`, `mod-check`).

---

## 1. VFS Mount Prefixes & Scarlett `.z*` Extension

Cross-referencing the **65 VFS paths** in `game_scarlett_master.exe` `.rdata` against **1,065 unique `<filename>` entries** in unencrypted zlib XMLs (`common.rpf` + pack metadata archives):

| Mount Prefix | EXE `.rdata` Paths | XML `<filename>` Entries | Role |
| :--- | :-: | :-: | :--- |
| `common:/` | 36 | 31 | Platform-independent data (`common.rpf`: XML metadata, AI, tuning, timecycle, `dlclist.xml`, `fallback_heightmap.dat`) |
| `platform:/` | 17 | 1,030 | Platform-specific Scarlett resources (`levels.rpf`, `data.rpf`, `navmeshes.rpf`, `textures.rpf`, `ui/loose`, `gameconfig`) |
| `americas://` | 7 | 0 | Content launch URIs (`americas://Story000/startContent?MODE=Story000#Code`) |
| `%s_common:/` | 1 | 0 | Per-pack common mount template (e.g. `story000_common:/`) |
| `%s_platform:/` | 1 | 0 | Per-pack platform mount template (e.g. `story000_platform:/`) |
| `commoncrc:/` | 1 | 0 | Integrity-checked common mount (`commoncrc:/data/visualsettings`) |
| `extra:/` | 1 | 0 | Add-on / extra-content mount root |
| `ms-windows-store://` | 1 | 0 | Xbox Store / GDK offer URI |

- **Scarlett Platform Extension:** `platform:/levels/%s/navmeshes/navmeshes_swaps.zmt` confirms `.z*` as the Xbox Series X|S platform extension prefix (extending `.x*` Xbox 360 and `.y*` PC/Gen8).
- **Direct EXE ↔ XML Path Overlap:** `common:/data` and `common:/data/ai/pedmotiondata` appear in both `.rdata` and `common.rpf` XMLs.

---

## 2. GDK Package, Layout Chunks & 22-Archive RPF9 Tree

- **GDK Identity (`MicrosoftGame.Config`):** `Name=RockstarGamesInc.28872443D20A7`, `Version=1.0.2.1`, `TitleId=7952987A`.
- **Streaming Install Layout (`layout_3202719e-b4b4-421c-9f8f-70d1c4a7d60b_xs.xml`):** **25 chunks** (`Launch` marker).
- **Total RPF9 Footprint:** **22 archives** (`12` base + `10` pack) totaling **`150.23 GiB`**, partitioned across exactly **4 `key_id` values** (`+0x28`):
  - `0xD98004D5` (**8** archives): `anim.rpf`, `levels.rpf`, `navmeshes.rpf`, `packs.rpf`, `core_bvh4.rpf`, `core_licenses_data.rpf`, `core_restofworld001.rpf`, `shared_minigame000_bvh4.rpf`
  - `0xD5C19F6B` (**6** archives): `data.rpf`, `textures.rpf`, `core_restofworld.rpf`, `shared_minigame000.rpf`, `story000.rpf`, `story000_restofworld.rpf`
  - `0xDA72573E` (**5** archives): `appdata0.rpf`, `common.rpf`, `movies.rpf`, `shaders.rpf`, `story000_bvh4.rpf`
  - `0xC0A92754` (**3** archives): `audio.rpf`, `script.rpf`, `story000_script.rpf`

### Pack-Scoped Architecture (`pack/<pack_name>/`)
Each content pack isolates its own RPF9 archive(s), optional raytracing BVH4 sidecar (`*_bvh4.rpf`), optional script archive (`story000_script.rpf`), and pack-scoped TTDB texture databases (**11 `.ttpf` files**, **`1.12 GiB`**):
- `pack/core_bvh4/` (`7,913.51 MB` BLAS archive)
- `pack/core_restofworld/` (`1,235.73 MB` RPF9 + 5 `.ttpf`s: `textures_loose`, `peds`, `props`, `ui`, `vfx`)
- `pack/core_restofworld001/` (`0.76 MB` RPF9 + `ui/ttdb_ui.ttpf`)
- `pack/shared_minigame000/` (`773.03 MB` RPF9 + `shared_minigame000_bvh4.rpf` + 2 `.ttpf`s)
- `pack/story000/` (`19,094.95 MB` RPF9 + `74.41 MB` `story000_script.rpf` + `story000_bvh4.rpf` + `story000_restofworld.rpf` + 3 `.ttpf`s)

---

## 3. `CDataFileMgr` Content Change Sets

Scanning unencrypted zlib XMLs in `common.rpf` yields **299 XML documents**, including **14 `CDataFileMgr__ContentChangeSetDef`** manifests registering **233 `<fileType>` entries across 109 unique enum values**:

| Top `<fileType>` Enums | Count | Purpose |
| :--- | :-: | :--- |
| `PERMANENT_ITYP_FILE` | 86 | Permanent `CMapTypes` (`.ytyp` / `#typ`) archetype registries (`MapTypesStore`) |
| `PROP_CONTAINER_FILE` | 25 | Prop container definitions |
| `DESIRED_PED_INFO_FILE` | 9 | Ped streaming & population profiles |
| `DYNAMIC_MAP_SCENE_FILE` | 5 | Dynamic map scene definitions (`MapDataStore`) |
| `GRIDSTREAMER_INFO_FILE` | 4 | `GridAtlasInfo` streaming grids |
| Single-instance core configs | 104 | `CAMERA_DATA_MANAGER_FILE`, `VEHICLE_LAYOUT_SET_FILE`, `SCENARIO_INFO_MGR_FILE`, `PED_BODYTYPES_FILE`, `GRAPHICS_DEFINITIONS_DATA_FILE`, `SHORE_WAVE_PLACEMENT_DATA_FILE`, etc. |

---

## 4. Streaming `*Store` Cross-Reference (37/37 Mapped)

All **37 `*Store` identifiers** from `game_scarlett_master.exe` map cleanly to their backing archives and formats (`python -B tools/vfs_map.py stores-crossref`):
- **World / Map / Textures:** `MapDataStore`, `MapTypesStore`, `TxdStore`, `HeightMapStore`, `ImageMaskStore`, `PtFxAssetStore`, `CoverMetaDataStore`, `KitMetaDataStore`, `TextMetaDataStore`
- **Raytracing BVH4:** `BvhDrawableStore`, `BvhDwdStore`, `BvhFragmentStore` (`pack/core_bvh4/core_bvh4.rpf`)
- **Animation / Motion Matching / Secondary Motion:** `AnimStore`, `AnimSceneStore`, `AnimSceneDictionaryStore`, `AnimScriptDataStore`, `ClipStore`, `FrameFilterStore`, `JointLimitDictStore`, `MotionMatcherStore`, `PoseMatcherStore`, `RigStore`, `SecMotionStore`, `SecMotionAssetMapStore`, `NetworkDefStore`
- **Facial & GPU Compute Graphs:** `FacialIdentityStore`, `FacialTangentSpaceLutStore`, `LegacyFaceEngineSetupStore`, `ComputeGraphStore`, `ComputeGraphConstantsStore`, `ComputeSchemeStore`
- **UI / Script / Core:** `ScaleformStore`, `ScriptStore`, `ExternalAllocationsStore`, `RemoveFromStore`, `fwDummyStore`, `fwdbStore`

---

## 5. Add-On & Replacement Modding Integration Points

For future RAGE 9 mod loaders (e.g. PC release / OpenIV-style VFS overrides):
1. **Mount-Layer Overrides:** Hooking `%s_common:/`, `%s_platform:/`, and `extra:/` allows isolated add-on packs mirroring `pack/<name>/<name>.rpf` without modifying base archives.
2. **Metadata Registration:** Add-on packs register new archetypes/scenes via `common:/data/levels/americas/dlclist.xml`, `CDataFileMgr__ContentChangeSetDef` (`PERMANENT_ITYP_FILE`, `DYNAMIC_MAP_SCENE_FILE`), `platform:/data/gameconfig` (pool sizes), and `common:/data/ModelTagMappings.meta`.
3. **Sidecar Synchronization:** Adding or replacing high-res textures or world geometry requires updating pack-scoped TTDB sidecars (`pack/<name>/data/ttdb/*.ttpf`, sorted `atHash64` `ETPF` index) and, for raytraced geometry, companion `*_bvh4.rpf` BLAS entries.
