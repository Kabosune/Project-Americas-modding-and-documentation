# Virtual Filesystem (VFS), Content Mounts & Platform Metadata

## Overview

This doc pulls content-mount information from the plaintext (zlib-compressed) `CDataFileMgr__ContentDef` and `CDataFileMgr__ContentChangeSetDef` XMLs found in three archives:
- `common.rpf`
- `pack/story000_bvh4/story000_bvh4.rpf`
- `pack/core_licenses/core_licenses_data.rpf`

It also covers the Xbox Series X|S GDK package files in the game root. The XMLs are found by scanning for signatures (see [rpf9.md](rpf9.md)); the encrypted RPF9 TOC is not touched.

Companion tools:
- [`tools/doc_verify_rpf9.py`](../tools/doc_verify_rpf9.py): `zlib-scan` and `gdk`.
- [`tools/vfs_map.py`](../tools/vfs_map.py): `dlc-tree` and `mounts`.

All counts below cover those three archives unless a row says otherwise (see [Verification](#verification)). The manifests of all 9 packs are in [pack_manifests.md](pack_manifests.md); the GDK files are described in more depth in [platform_metadata.md](platform_metadata.md).

### Changes in T067 (what changed and why)

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| **Hypothesis:** `microsoft_gameconfig.bin` is a compiled registry-hive form of `MicrosoftGame.Config`. | **Confirmed.** The hive's values repeat the config: `TitleId 0x7952987A`, `StoreId 9NL3WWNZLZZN`, `Version 1.0.2.1`, `Executable\00000000\Name game_scarlett_master.exe`, `TargetDeviceFamily Scarlett`, `PersistentLocalStorage\SizeMB 2048`, `VirtualMachine` memory modes and `SMTEnabled 1`, plus the `ShellVisuals` logo names. | V4 (`platform_meta.py regf` parses the hive). |
| Chunk `3009` holds only `Update.alignmentchunk`; **Hypothesis:** padding for title updates. | Chunk `3009` is the only chunk with an attribute: `Marker="Launch"`. `Update.alignmentchunk` is 1 byte (`0x30`). | V4 (`platform_meta.py layout`). |
| **Hypothesis:** `$(target)/` and `$(common)/` expand to `platform:/` and `common:/`. | The manifests use three macros: `$(root)` (the pack's own `changesets/` and `include/` files), `$(target)` (registered data files) and `$(common)` (shared movies). All three are `.rdata` strings in the exe. *(T068: an earlier version said they sit next to the mount templates `%s:/%s/` and `%sCRC:/%s/`; `.rdata` strings are suffix-pooled, so that adjacency is not evidence and is dropped.)* How they expand is still a hypothesis. | [pack_manifests.md](pack_manifests.md) V3. |

---

## Layout

### 1. Internal virtual filesystem paths

The XMLs contain 2,934 distinct `<filename>` values. By mount prefix: `platform:/` ×2,295, `$(common)/` ×524, `$(target)/` ×84, `common:/` ×29, `COMMON:/` ×2.

The only level name in any `levels/<name>/` path is **`americas`** (2,043 filenames). The executable also has an `americas:/` mount prefix, with 7 VFS strings (V3).

The table lists each claimed path prefix and how often it occurs in the XML text (case-insensitive substring count, V1):

| Path prefix | Occurrences | Content |
| :--- | ---: | :--- |
| `platform:/levels/americas/map/` | 912 | map geometry, terrain, environment, BVH |
| `platform:/levels/americas/props/` | 609 | |
| `platform:/levels/americas/interiors/` | 182 | |
| `platform:/levels/americas/gameshapes/` | 66 | |
| `platform:/levels/americas/navmeshes/` | 28 | |
| `platform:/levels/americas/dynamicmapscenes/` | 5 | |
| `platform:/levels/americas/ai/` | 12 | |
| `platform:/levels/americas/water/` | 2 | |
| `platform:/anim/ingame/gameplay/` | 71 | |
| `platform:/anim/motions/gameplay/` | 64 | |
| `platform:/anim/megadictionaries/gameplay/` | 13 | |
| `platform:/anim/animscenes/` | 30 | |
| `common:/data/levels/americas/` | 66 | `area.meta`, `interiors.meta`, `ip.meta`, `navmesh.meta`, `props.meta`, `terrain_island_01.meta`, `water/content_water.meta` (2 occurrences each) |
| `common:/data/timecycle/` | 26 | `TC_Files.meta`, `W_HIGHPRESSURE.XML`, `W_SUNNY.XML` (1 each), etc. |
| `$(target)/data/lang/` | 1 each | `american_final.rpf`, `brazilian_final.rpf` (localization archives) |
| `$(common)/movies/TV/SPRT/` | 170 | Bink 2 TV / in-game movies |

### 2. `CDataFileMgr` `<fileType>` values

The three archives hold **1,063** `<fileType>` entries over **115** distinct values. Each (`fileType`, `filename`) pair is unique, so the entry count equals the distinct-filename count for every row (V1).

| `fileType` | Count | Where | Purpose (interpretation, see Field semantics) |
| :--- | ---: | :--- | :--- |
| `BINK_FILE` | 474 | `common.rpf` | Bink 2 (`KB2n`) in-game movies / TV / stingers |
| `PERMANENT_ITYP_FILE` | 248 | `common.rpf` | Always-loaded `.ityp` archetype definitions |
| `GAME_SHAPE_LAYER_FILE` | 65 | `common.rpf` | World game-shape / region layers (`GAMESHAPES_BASE`, `GAMESHAPES_VAULT_BASE`) |
| `RPF_FILE` | 64 | 3 `common.rpf` + 60 `story000_bvh4.rpf` + 1 `core_licenses_data.rpf` | Registered nested RPF9 archives (including `*_merged_bvh.rpf`, `*_bvh.rpf`). The 60 `story000_bvh4` registrations name files that are **not shipped** on Xbox: `story000_bvh4.rpf` has 0 nested archives (T068, [bvh_raytracing_packs.md](bvh_raytracing_packs.md)) |
| `TIMECYCLEMOD_FILE` | 50 | `common.rpf` | Timecycle modifier XMLs |
| `PROP_CONTAINER_FILE` | 25 | `common.rpf` | Prop containers |
| `TEXTFILE_METAFILE` | 13 | `common.rpf` | Language / text archives (`american_final.rpf`, `brazilian_final.rpf`, etc.) |
| `DESIRED_PED_INFO_FILE` | 9 | `common.rpf` | Ped population / spawn info |
| `DYNAMIC_MAP_SCENE_FILE` | 5 | `common.rpf` | Dynamic map scenes |
| `GRIDSTREAMER_INFO_FILE` | 4 | `common.rpf` | World grid streamer configuration (`GridAtlasInfo`) |
| `PTFXASSETINFO_FILE` | 2 | `common.rpf` | Particle FX asset info |
| `SHORE_WAVE_PLACEMENT_DATA_FILE` | 1 | `common.rpf` | Ocean / shoreline wave placement splines |
| `CAMERA_DATA_MANAGER_FILE` | 1 | `common.rpf` | Camera tuning (`common:/data/camera.meta`) |
| `VEHICLE_BONE_COLLISION_FLAG_FILE` | 1 | `common.rpf` | Vehicle bone collision flags |
| `VEHICLE_LAYOUT_SET_FILE` | 1 | `common.rpf` | Vehicle layout definitions |

The other 100 values each occur once. Most are VFX, scenario, and population files, for example `VFXFOOTINFO_FILE`, `SCENARIO_INFO_MGR_FILE`, and `POPSCHED_FILE`. Run V1 with `--top 200` to list them all.

### 3. Xbox Series X|S GDK package metadata

| File | Format | Key contents |
| :--- | :--- | :--- |
| `MicrosoftGame.Config` | XML (2,542 bytes) | <ul><li>`TitleId = 7952987A`, `StoreId = 9NL3WWNZLZZN`, `Identity Version = 1.0.2.1`.</li><li>`Executable game_scarlett_master.exe` with `TargetDeviceFamily = Scarlett`.</li><li>`SMTEnabled = true`.</li><li>`XboxLockhartTitleMemory` (Series S) and `XboxAnacondaTitleMemory` (Series X) both `Advanced`.</li><li>`PersistentLocalStorage/SizeMB = 2048`.</li></ul> |
| `microsoft_gameconfig.bin` | Windows Registry Hive (`regf`, 8,192 bytes) | Contains the ASCII value name `GameConfigRegRWVersion`. |
| `resources.pri` | `mrm_pri2` (1,152 bytes) | <ul><li>Package Resource Index with `ms-appx://Jim_vesz1v3mcwykm/`.</li><li>5 PNG names: `xbs_logo_150.png`, `xbs_logo_44.png`, `xbs_logo_480.png`, `xbs_logo_store.png`, `xbs_splash.png`.</li></ul> |
| `layout_*_xs.xml` | GDK chunk layout XML | 25 chunks: `1000..1014` (15) and `3000..3009` (10). Per-chunk contents are in the table below. |
| `Catalog000.bin` | PE-wrapped binary (`MZ` / `PE\0\0`) | Package catalog, 815,104 bytes. |
| `gameos.xvd` | Xbox Virtual Disk (`msft-xvd` at `+0x200`) | <ul><li>348,069,888 bytes (348.07 MB, 331.95 MiB).</li><li>The string `Microsoft.GameOs` does not occur in it (ASCII or UTF-16LE).</li><li>The GameOS version comes from `appxmanifest.xml` (next row).</li></ul> |
| `appxmanifest.xml` | XML (3,394 bytes) | <ul><li>`uap7:OSPackageDependency Name="Microsoft.GameOs" Version="10.0.18362.0"`.</li><li>`TargetDeviceFamily Name="Windows.Universal" MinVersion/MaxVersionTested = 10.0.18362.0`.</li></ul> |

#### GDK chunk contents (`layout_*_xs.xml`)

File counts exclude directory entries.

| Chunk | Files | Contents |
| :--- | ---: | :--- |
| `1000` | 8 | `MicrosoftGame.Config`, the 5 `xbs_*.png` logos/splash, `resources.pri`, `appdata0.rpf` |
| `1001` | 1 | `game_scarlett_master.exe` |
| `1002` | 16 | Runtime DLLs (`Bink2Scarlett.dll`, `amd_fidelityfx_*_xbox.dll`, MSVC runtime, `libHttpClient.GDK.dll`, ...) |
| `1003` | 46 | Root `data/ttdb` `.ttpf` texture databases (`ttdb_graphics.ttpf`, `ttdb_interiors_*_3.ttpf`, `lighting.ttpf`, `ttdb_maps_*_7.ttpf`, ...) |
| `1004..1014` | 1 each | `common.rpf`, `movies.rpf`, `shaders.rpf`, `anim.rpf`, `data.rpf`, `levels.rpf`, `navmeshes.rpf`, `packs.rpf`, `textures.rpf`, `audio.rpf`, `script.rpf` (in chunk order) |
| `3000` | 5 | `story000.rpf`, `story000_script.rpf` + story000 `ttdb_maps` / `ttdb_terrain_image_based` / `ttdb_vfx` `.ttpf` |
| `3001` | 1 | `story000_bvh4.rpf` |
| `3002` | 1 | `story000_restofworld.rpf` |
| `3003` | 3 | `shared_minigame000.rpf` + its `ttdb_maps` / `ttdb_terrain_image_based` `.ttpf` |
| `3004` | 1 | `shared_minigame000_bvh4.rpf` |
| `3005` | 1 | `core_licenses_data.rpf` |
| `3006` | 1 | `core_bvh4.rpf` |
| `3007` | 6 | `core_restofworld.rpf` + 5 `.ttpf` (`textures_loose`, `ttdb_peds`, `ttdb_props`, `ttdb_ui`, `ttdb_vfx`) |
| `3008` | 2 | `core_restofworld001.rpf`, `ttdb_ui.ttpf` |
| `3009` | 1 | `Update.alignmentchunk` (1 byte, `0x30`); the chunk carries `Marker="Launch"` |

---

## Field semantics

- The `fileType` "Purpose" column and the "Content" column in section 1 are read off the enum names and file paths. **Hypothesis:** they have not been checked against how the engine consumes each type.
- **Hypothesis:** `PERMANENT_ITYP_FILE` archetypes load at startup and stay resident. The name suggests this; it has not been verified.
- `microsoft_gameconfig.bin` is a registry-hive form of `MicrosoftGame.Config`: its values repeat the config's (V4).
- **Hypothesis:** the `$(target)/` and `$(common)/` prefixes are macro roots that expand to the `platform:/` and `common:/` mounts of the pack (`%s:/%s/`). `$(root)` is the pack's own root.
- **Hypothesis:** the `Marker="Launch"` on chunk `3009`, the last chunk, is the GDK launch marker: the title can start once the chunks up to the marker are installed, so here the whole package must be installed first.
- `gameos.xvd` is the GameOS runtime image named by the `Microsoft.GameOs` package dependency. Its contents are not inspected here.

---

## Verification

All commands are read-only. Run them from the repo root. `--game-dir` defaults to `%GTA6_DIR%`, or `D:\Games\GTA6` if that is not set.

**V1. Sections 1 and 2: VFS paths, `<fileType>` counts, filename prefixes, level names** (under 1 s):
```
python -B tools/doc_verify_rpf9.py zlib-scan common.rpf pack/story000_bvh4/story000_bvh4.rpf pack/core_licenses/core_licenses_data.rpf --check-vfs --grep GAMESHAPES_BASE --grep GAMESHAPES_VAULT_BASE --grep common:/data/camera.meta --grep _merged_bvh.rpf --grep _bvh.rpf --grep _final.rpf --top 20
```
Output summary:
- Per-archive `<fileType> entries`: `common.rpf` 1002, `story000_bvh4.rpf` 60, `core_licenses_data.rpf` 1.
- `CDataFileMgr <fileType> values: 115 distinct, 1063 entries (1063 distinct (fileType, filename) pairs)`.
- Rows: `BINK_FILE 474`, `PERMANENT_ITYP_FILE 248`, `GAME_SHAPE_LAYER_FILE 65`, `RPF_FILE 64`, `TIMECYCLEMOD_FILE 50`, `PROP_CONTAINER_FILE 25`, `TEXTFILE_METAFILE 13`, `DESIRED_PED_INFO_FILE 9`, `DYNAMIC_MAP_SCENE_FILE 5`, `GRIDSTREAMER_INFO_FILE 4`, `PTFXASSETINFO_FILE 2`, then 1 each.
- `<filename> entries (distinct): 2934`; `prefixes: platform:/ x2295, $(common)/ x524, $(target)/ x84, common:/ x29, COMMON:/ x2`; `level names ...: americas x2043`.
- `--check-vfs`: all 27 claimed substrings print `OK`, with the counts in the section 1 table.
- `--grep` (`common.rpf`): `GAMESHAPES_BASE` 2, `GAMESHAPES_VAULT_BASE` 2, `common:/data/camera.meta` 2, `_final.rpf` 13.
- `--grep` (`story000_bvh4.rpf`): `_bvh.rpf` 60, `_merged_bvh.rpf` 1.

Per-archive `RPF_FILE` split (`common.rpf` 3, `story000_bvh4.rpf` 60, `core_licenses_data.rpf` 1): run the same command on one archive at a time, for example `python -B tools/doc_verify_rpf9.py zlib-scan common.rpf --top 12`, which prints `RPF_FILE 3`.

> Note: `python -B tools/vfs_map.py datafile-types --limit 0` is also BOM-aware, but by default it scans a fourth archive, `pack/core_restofworld001/core_restofworld001.rpf`. It prints `Unencrypted zlib XMLs counted: 351 across 4 archives (UTF-8 BOM: 52)` (`common.rpf` `xml= 340 bom= 41`) and `117 unique, 1066 total entries`, with `BINK_FILE 474`, `PERMANENT_ITYP_FILE 248` and `RPF_FILE 65`. The extra archive adds `3 unique, 3 total entries` (`RPF_FILE 1`, `TILED_TEXTURE_FILE 1`, `TILED_TEXTURE_DUPE_FILE 1`; check with `python -B tools/vfs_map.py datafile-types --limit 0 --rpf pack/core_restofworld001/core_restofworld001.rpf`). Restricted to the three archives above (`python -B tools/vfs_map.py datafile-types --limit 0 --rpf common.rpf --rpf pack/core_licenses/core_licenses_data.rpf --rpf pack/story000_bvh4/story000_bvh4.rpf`), it prints `115 unique, 1063 total entries` and `RPF_FILE 64`, matching V1. An older BOM-blind scan treated a stream as XML only if its first non-whitespace byte was `<`, so it skipped every UTF-8-BOM-prefixed XML. Those carry the `BINK_FILE`, most `PERMANENT_ITYP_FILE`, and the pack `RPF_FILE` entries. `python -B tools/vfs_map.py datafile-types --limit 0 --legacy-no-bom` reproduces it: `299 across 4 archives (UTF-8 BOM: 0)`, `109 unique, 233 total entries`, `PERMANENT_ITYP_FILE 86`, no `BINK_FILE`. An earlier version of this table listed `PERMANENT_ITYP_FILE 163` and `RPF_FILE 65`. Neither number came from a recorded command. `163` does not reproduce with any of the commands above. `RPF_FILE 65` appears only in the four-archive `vfs_map.py` scan, not for the three archives this table covers.

**V2. Section 3: GDK metadata** (about 1 s; streams the 348 MB `gameos.xvd`):
```
python -B tools/doc_verify_rpf9.py gdk
```
Output summary:
- `MicrosoftGame.Config (2542 bytes)`: `<TitleId> '7952987A'`, `<StoreId> '9NL3WWNZLZZN'`, `<Identity> ... Version='1.0.2.1'`, `<Executable> Name='game_scarlett_master.exe' ... TargetDeviceFamily='Scarlett'`, `<SizeMB> '2048'`, `<SMTEnabled> 'true'`, `<XboxLockhartTitleMemory> 'Advanced'`, `<XboxAnacondaTitleMemory> 'Advanced'`.
- `microsoft_gameconfig.bin: size=8192 magic=b'regf'`, `ASCII: True` for `GameConfigRegRWVersion`.
- `resources.pri: size=1152 magic=b'mrm_pri2'`, `ms-appx://Jim_vesz1v3mcwykm/`, `*.png strings (ASCII): 5 distinct`.
- `layout_...xs.xml: 25 chunks; ids<2000: 15 (1000..1014); ids>=2000: 10 (3000..3009)`, followed by one `chunk <id>: <n> file(s): ...` line per chunk that matches the chunk table (for example `chunk 1003: 46 file(s)`, `chunk 3009: 1 file(s): Update.alignmentchunk`).
- `Catalog000.bin: size=815,104 bytes; magic=b'MZ'; PE sig=b'PE\x00\x00'`.
- `gameos.xvd: size=348,069,888 bytes (331.95 MiB, 348.07 MB); +0x200 magic=b'msft-xvd'`; `'Microsoft.GameOs' occurrences inside gameos.xvd: ASCII=0, UTF-16LE=0`.
- `appxmanifest.xml (3394 bytes)`: `<TargetDeviceFamily> Name='Windows.Universal' MinVersion='10.0.18362.0' ...`, `<OSPackageDependency> Name='Microsoft.GameOs' Version='10.0.18362.0'`.

Cross-check with the existing tool: `python -B tools/vfs_map.py dlc-tree` prints `MicrosoftGame.Config: ... Version=1.0.2.1, TitleId=7952987A` and `Layout XML (...): 25 chunks`.

**V3. Executable VFS mount prefixes:**
```
python -B tools/vfs_map.py mounts
```
Output summary: `EXE VFS paths (game_scarlett_master.exe): 65`; prefixes `common:/` 36, `platform:/` 17, `americas:/` 7, `%s_common:/` 1, `%s_platform:/` 1, `commoncrc:/` 1, `extra:/` 1, `ms-windows-store:/` 1. These are plain `.rdata` string counts; nothing is disassembled.

**V4. GDK hive and layout marker (T067):**
```
python -B tools/platform_meta.py regf
python -B tools/platform_meta.py layout
```
Output summary: `microsoft_gameconfig.bin: 8,192 bytes; regf seq=4/4 version=1.3`; key `[{01fb2601-56ee-eb12-c6de-5bcb95a5bc32}]` with `GameConfigRegRWVersion (DWORD) = 1`, `Version (SZ) = 1.0.2.1`, `StoreId (SZ) = 9NL3WWNZLZZN`, `TitleId (DWORD) = 2035456122 (0x7952987A)`, subkeys `Executable\00000000` (`Name = game_scarlett_master.exe`, `TargetDeviceFamily = Scarlett`), `PersistentLocalStorage` (`SizeMB = 2048`), `ShellVisuals`, `VirtualMachine` (`XboxAnacondaTitleMemory = Advanced`, `SMTEnabled = 1`, `XboxLockhartTitleMemory = Advanced`). `layout`: `25 chunks; chunks with a Marker attribute: [('3009', 'Marker="Launch"')]`; `Update.alignmentchunk: 1 byte(s): 30`.

---

## Open questions

- ~~More pack archives probably carry their own content XMLs.~~ Answered in [pack_manifests.md](pack_manifests.md): every pack has its manifests in plaintext (`story000`'s are mid-archive at `0x3E30E2000`).
- How `$(target)/` and `$(common)/` map to concrete mounts per pack (see Field semantics).
- Why the launch-marker chunk `3009` holds only a 1-byte `Update.alignmentchunk`.
