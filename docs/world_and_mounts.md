# Virtual Filesystem (VFS), Content Mounts & Platform Metadata

Extracted from unencrypted `CDataFileMgr__ContentDef` and `CDataFileMgr__ContentChangeSetDef` XMLs in `common.rpf`, `story000_bvh4.rpf`, and `core_licenses_data.rpf`, plus Xbox Series X|S GDK package files.

---

## 1. Internal Virtual Filesystem Paths

The main world level is **`americas`** (`levels/americas`), organized under these VFS mount roots:

- `platform:/levels/americas/map/...` (map geometry, terrain, environment, BVH)
- `platform:/levels/americas/props/...`
- `platform:/levels/americas/interiors/...`
- `platform:/levels/americas/gameshapes/...`
- `platform:/levels/americas/navmeshes/...`
- `platform:/levels/americas/dynamicmapscenes/...`
- `platform:/levels/americas/ai/...`
- `platform:/levels/americas/water/...`
- `platform:/anim/ingame/gameplay/...`, `platform:/anim/motions/gameplay/...`, `platform:/anim/megadictionaries/gameplay/...`, `platform:/anim/animscenes/...`
- `common:/data/levels/americas/...` (`area.meta`, `interiors.meta`, `ip.meta`, `navmesh.meta`, `props.meta`, `terrain_island_01.meta`, `water/content_water.meta`)
- `common:/data/timecycle/...` (`TC_Files.meta`, `W_HIGHPRESSURE.XML`, `W_SUNNY.XML`, etc.)
- `$(target)/data/lang/american_final.rpf` (localization archives)
- `$(common)/movies/TV/SPRT/...` (Bink 2 TV/in-game movies)

---

## 2. Observed `CDataFileMgr` `fileType` Values

| `fileType` | Observed Count | Purpose |
| :--- | ---: | :--- |
| `BINK_FILE` | 474 | Bink 2 (`KB2n`) in-game movies / TV / stingers |
| `PERMANENT_ITYP_FILE` | 163 | Always-loaded `.ityp` archetype definitions |
| `RPF_FILE` | 65 | Mounted nested RPF9 archives (including `*_merged_bvh.rpf`, `*_bvh.rpf`) |
| `GAME_SHAPE_LAYER_FILE` | 65 | World game-shape / region layers (`GAMESHAPES_BASE`, `GAMESHAPES_VAULT_BASE`) |
| `TIMECYCLEMOD_FILE` | 50 | Timecycle modifier XMLs |
| `PROP_CONTAINER_FILE` | 25 | Prop containers |
| `TEXTFILE_METAFILE` | 13 | Language / text archives (`american_final.rpf`, `brazilian_final.rpf`, etc.) |
| `DESIRED_PED_INFO_FILE` | 9 | Ped population / spawn info |
| `DYNAMIC_MAP_SCENE_FILE` | 5 | Dynamic map scenes |
| `GRIDSTREAMER_INFO_FILE` | 4 | World grid streamer configuration (`GridAtlasInfo`) |
| `SHORE_WAVE_PLACEMENT_DATA_FILE` | 1 | Ocean / shoreline wave placement splines |
| `CAMERA_DATA_MANAGER_FILE` | 1 | Camera tuning (`common:/data/camera.meta`) |
| `VEHICLE_BONE_COLLISION_FLAG_FILE` | 1 | Vehicle bone collision flags |
| `VEHICLE_LAYOUT_SET_FILE` | 1 | Vehicle layout definitions |

---

## 3. Xbox Series X|S GDK Package Metadata

| File | Format | Key Contents |
| :--- | :--- | :--- |
| `MicrosoftGame.Config` | XML | `TitleId = 7952987A`, `StoreId = 9NL3WWNZLZZN`, `Version = 1.0.2.1`, `TargetDeviceFamily = Scarlett`, `SMTEnabled = true`, `Advanced` title memory on Lockhart (Series S) & Anaconda (Series X), `PersistentLocalStorage = 2048 MB`. |
| `microsoft_gameconfig.bin` | Windows Registry Hive (`regf`) | Binary compiled copy of `MicrosoftGame.Config` (`GameConfigRegRWVersion`). |
| `resources.pri` | `mrm_pri2` | Package Resource Index referencing splash/logo PNGs under `ms-appx://Jim_vesz1v3mcwykm/`. |
| `layout_*_xs.xml` | GDK Chunk Layout XML | Maps all package files across Chunks `1000..1014` (core) and `3000..3009` (story, minigame, licenses, BVH4, restofworld). |
| `Catalog000.bin` | PE-wrapped binary (`MZ`/`PE`) | Package catalog (`815,104` bytes). |
| `gameos.xvd` | Xbox Virtual Disk (`348 MB`) | Xbox GameOS runtime image (`Microsoft.GameOs 10.0.18362.0`). |
