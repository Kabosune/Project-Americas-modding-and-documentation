# Pack Discovery, the 71 Pack Changesets, and Mod-Pack Routes

> **Tools:** [`tools/pack_manifests.py`](../tools/pack_manifests.py) (`dump`, `classify`, `overlap`), [`tools/platform_meta.py`](../tools/platform_meta.py) (`strings`), [`tools/exe_inspect.py`](../tools/exe_inspect.py) (`imports`), [`tools/doc_verify_rpf9.py`](../tools/doc_verify_rpf9.py) (`zlib-scan`), [`tools/mod_mirror.py`](../tools/mod_mirror.py) (`build`, `state`, `nlink`, `remove`, `ttpf-variant`, `handles`; T069).
> **Scope:** how `game_scarlett_master.exe` (Xbox Series, GDK 1.0.2.1) could find the `pack\` extra-content packs; every pack changeset (all 71, from plaintext manifests); and ways a mod could add or override files. Read-only: `.rdata` strings, the PE import table, plaintext zlib manifest XML, and the source and logs of the PC compatibility layer VODKA. No decryption and no disassembly. T069 adds owner-approved in-game runs under VODKA from a hardlink mirror.
> **Source:** research note `D:\GTA6-work\research-2026-12-14\07-pack-discovery-and-mod-packs.md`, re-checked in T068. Manifest layout: [pack_manifests.md](pack_manifests.md). Mounts and devices: [world_and_mounts.md](world_and_mounts.md), [modding_vfs_architecture.md](modding_vfs_architecture.md).

**Verified** means reproduced by a command in [Verification](#verification). **Hypothesis:** marks inference. RVAs are image-relative (image base `0x140000000`).

## Overview

- **No plaintext pack list and no `pack` path token in the exe.** `pack\`, `*.rpf`, `content.xml`, `SSetupData`, `EXTRACONTENT`, `GROUP_DEFAULT`, `MapChange`, `extratitleupdate`, `titleupdate`, `update:/`, `dlcpacks`, `pack:/`, `bvhpack`, `core_restofworld` and `XPackage` occur nowhere in the file, as ASCII or UTF-16 substrings (V3).
- **`dlclist.xml` is not readable anywhere.** The exe holds the path `common:/data/levels/%s/dlclist.xml` (`0x0677FD6C`), but none of the 954 intact zlib streams of `common.rpf` (340 XML) or the 28,509 of `data.rpf` (10 XML) contains `dlclist`, `SMandatoryPacks`, `dlcpacks` or `<Paths>` (V4). An encrypted entry cannot be ruled out. **Hypothesis:** the path is legacy loader code that this build does not use.
- **No manifest names a top-level pack archive.** The manifests live inside the archives they describe. So pack archives are found by something outside them: a directory scan, a GDK package query, or a list we cannot read. **Hypothesis (most likely):** a scan of the install's pack folder with the generic directory API. Evidence: the exe imports `FindFirstFileW` / `FindNextFileW` (V5); it holds the UTF-16 wildcard `%s\*` (`0x0678D2D8`) (V3); and the pack set differs between platforms with no list file (PS5 ships `*_bvh8` folders, Xbox ships `core_restofworld001`; [ps5_dump.md](ps5_dump.md)). The root folder name is then built at runtime or hidden. **Refuted for mounting by T069:** an unknown folder under `pack\` is never opened, and only the 9 shipped packs mount ([In-game results](#in-game-results-t069)). Whether the folder is enumerated at all is still open.
- **All 71 pack changesets were counted** (V2): one schema, 2,211 file items, **11 `MapChange`** sets, **5 story-only** sets (`GROUP_GAMEMODE_STORY000`). None of the GTA V-era elements appear (`filesToEnable`, `txdToLoad`, `mapChangeSetData`, …): the only child elements are `id`, `fileList`, `flags`, `registrationGroup`, `mapAddAtPhase`, `mapRemoveAtPhase`, `executionConditions`, `changesetIncludeFlags` and `associatedMap`.
- **The `MapChange` sets add regions.** 0 of their paths, exact or stem, match `core`'s 3,008 registered paths (V6).
- **`NoFileReplacement` exists** on one changeset (`story000_script`). Ordinary registrations can therefore presumably be replaced. 29 pack paths re-register a `core` path and 18 paths are registered by more than one pack (V6). **Hypothesis:** this is a path-replacement layering mechanism and the most promising override hook.
- **The PC compatibility layer has no file overlay.** In VODKA's source the title drive `G:` is the folder of the exe being run, and `mods\` loads only native `.dll` / `.asi` (V7). The practical PC route for file mods is therefore a **mirror game folder** ([routes](#mod-pack-routes-ranked)). **Verified in game by T069:** a hardlink mirror runs with the owner's caches, and a replaced loose `.ttpf` is drawn ([In-game results](#in-game-results-t069)).

## Layout

### 1. Discovery-related executable strings (V3)

`.rdata` strings are pooled and sorted by suffix: neighbours share endings (`%s:/%s/`, `%sCRC:/%s/`, `%scommon/`, `http…/`). **Adjacency in `.rdata` is not evidence of a code relationship.**

| RVA | String | Reading |
| :--- | :--- | :--- |
| `0x0677FD6C` | `common:/data/levels/%s/dlclist.xml` | Per-level DLC list path; no such plaintext file |
| `0x0677FDC9` | `setup2.xml` | Pack identity file (`SSetupData`) |
| `0x067807C3` / `0x067807CE` | `.forcepack` / `-forcepack` | **Hypothesis:** a command-line parameter, plus a marker-file extension or second spelling |
| `0x06780845` | `DlcPack` | **Hypothesis:** a log channel or type name |
| `0x06789754` | `%s%%PLATFORM%%/data/cacheLoaderData_DLC%s/` | `sprintf` keeps `%PLATFORM%` for later macro expansion. **Hypothesis:** a per-DLC cache-loader folder |
| `0x06789EA9` / `0x06789EB0` / `0x06789EC5` | `%ROOT%` / `%PROJECT%` / `%PACKDATA%` | Path macros. **Hypothesis:** `%PACKDATA%` expands to a pack's data root |
| `0x06789809` / `0x0678983E` | `%s_%s:/` / `%s_%sCRC:/` | Two-part device names. **Hypothesis:** `<pack>_<common\|platform>:/` and CRC twins |
| `0x06789818` / `0x06789824` | `%s_common:/` / `%s_platform:/` | Per-pack common and platform devices |
| `0x06789832` | `extra:/` | Extra-content root device |
| `0x06789729` | `G://settings/` | GDK title drive `G:` |
| `0x06789D33` / `0x06789D3B` / `0x06789D71` | `$(root)` / `$(target)` / `$(common)` | Manifest macros. `$(script_override)` is **not** in the exe |
| `0x0677BEBE` | `commoncrc:/data/visualsettings` | The only literal CRC-device path; `platformcrc` is absent |
| `0x0678D2D8` | UTF-16 `%s\*` | Directory enumeration wildcard |
| `0x0677CD41` | `americas://%s/startContent?MODE=%s` | Content / game-mode launch URI. Concrete URIs exist only for `Story000` and `Current` (`americas://Story000/startContent?MODE=Story000` `0x06783969`, `americas://Current/startContent?MODE=Current` `0x0678388F`); `minigame` does not occur |
| `0x06785734` / `0x067855B7` / `0x067856F9` | `XStoreAcquireLicenseForPackageAsync` / `XStoreQueryAssociatedProductsAsync` / `XStoreQueryGameLicenseAsync` | GDK store / licensing operation names |
| `0x0678D480` | `GetPackagesByPackageFamily` | Store service call |
| `0x06778636` / `0x067813D1` | `driverSettings_RpfDirectory` / `driverSettings_RpfConfig` | **Hypothesis:** settings for the RPF driver; role unknown |
| `0x06779885` | `%s%s/config/chunklist.txt` | **Hypothesis:** a cloud or tunables config, not GDK chunks; no such file in the install |
| `0x06786C3C` | `-skipToIIS` | Command-line flag |
| `0x0678E9A0` | UTF-16 `xgameruntime` | The GDK runtime is resolved at runtime; no import names `xgameruntime` or `XPackage` (V5) |

### 2. The 71 pack changesets (V2)

`classify` counts every changeset id that a pack `SSetupData` declares (9 packs, 71 ids, all found; `corebvhpack_rpfs` exists as 3 identical copies, counted once):

| Field | Values |
| :--- | :--- |
| Top-level `<flags>` | `Default` ×59, `MapChange` ×11, none ×1 (`core_bvh4`'s hand-written `corebvhpack_rpfs`) |
| Item `<flags>` | `Persistent` ×920, `Persistent ScriptRPF NoFileReplacement` ×1, empty ×1,290 |
| Item `<contents>` | `CONTENTS_DEFAULT` 739, `CONTENTS_MAP` 158, `CONTENTS_AUDIO_WAVEDATA` 19, `CONTENTS_AUDIO_METADATA` 4, absent 1,291 |
| `<fileType>` | 33 named types; `RPF_FILE` 536, `BINK_FILE` 289, `TEXTFILE_METAFILE` 26, `AUDIO_RPF_FILE` 23, …; 1,277 items have none (the 1,276 `corebvhpack_rpfs` items among them) |
| Group | `GROUP_DEFAULT` 56, `GROUP_AUDIO` 6, `GROUP_GAMEMODE_STORY000` 5, `GROUP_EARLY` 2, `GROUP_BVH_RPFS` 1, `GROUP_TTDB` 1 |
| Pack (`deviceName`) | `story000` 30, `minigame000` 13, `story000_restofworld` 11, `core_restofworld` 8, `minigame000_bvh` 3, `core_restofworld001` 2, `story000_bvh` 2, `bvhpack` 1, `core_licenses` 1 |
| `mapAddAtPhase` / `mapRemoveAtPhase` | `0` / `0` in 70; absent in 1 |
| `registrationGroup` / `changesetIncludeFlags` | present in 70 / 66, always empty |
| `associatedMap` | present but empty in 4 (`core_restofworld_binks`, `minigame000_gameshapes_manifest`, `story000_itemdatabase_manual`, `story000_script`) |
| Non-empty `executionConditions` | 4: `story000_datb`, `story000_parseddata_gamemode_story000`, `story000_script`, `story000_scriptdata` |
| File items | 2,211 |

- **`MapChange` (11):** `minigame000_{environment,gameshapes_rpf,props,terrain}`, `minigame000_{environment,props,terrain}_bvh`, `story000_{environment,terrain}`, `story000_{environment,terrain}_bvh`. Together they register 165 files (V6 row counts): for example the terrain block `s09_w13_s12_w16` (story000) and `s05_w17_s08_w20` (minigame000), and the environment areas `tr_cal` and `tr_frt` / `sea_cargo`.
- **Story-only (5):** all in `GROUP_GAMEMODE_STORY000`: `story000_gamemode_story000`, `story000_gameshapes_rpf`, `story000_parseddata_gamemode_story000`, `story000_script`, `story000_scriptdata`. The other story000-family changesets sit in `GROUP_DEFAULT` or `GROUP_AUDIO`.
- **Other content** (examples from `classify --csv`): cinematics and animscenes (`story000_cinematic`, 256 files), movies (`BINK_FILE`; `story000_binks`, `core_restofworld_binks`), audio (`AUDIO_RPF_FILE`), gameplay data (`DOOR_LOGIC_FILE`, `COLLECTIBLES_FILE`, `ITEMDATABASECATALOG_SP_*`, `LOOT_TABLES_FILE`), TTDB (`TILED_TEXTURE_FILE`), VFX (`PTFXASSETINFO_FILE`), language (`TEXTFILE_METAFILE`, 13 per pack), water data (`SHORE_WAVE_PLACEMENT_DATA_FILE`).

### 3. Same-path registrations (V6)

`overlap` strips `$(target)/`, `$(common)/`, `$(root)/` and device prefixes, lower-cases, and compares pack paths with the 3,008 paths of every `common.rpf` changeset:

- **29 pack ↔ `core` collisions**, counting each pack changeset once:
  - `story000_vfx` (4), `story000_restofworld_vfx` (3), `core_restofworld_vfx` (4) ↔ `core_vfx` (`data/effects/ptfx/drawables.rpf`, `fxlists.rpf`, `projdecal`, `ptfxassetinfo`, …);
  - `story000_animscenes` (3), `story000_ingame_animation` (4), the two `*_animscenes_gestures` and two `*restofworld*_animation` sets ↔ `common:/data/anim/anim.meta` (`anim/animscenes/cine.rpf`, `gesture/gesture.rpf`, …);
  - `story000_data` (2) ↔ `common.meta` (`data/metadata/doorlogic`, `doornames`); `story000_camera_loose` ↔ `camera.meta` (`data/camera/cam_data_manager`); `minigame000_watersystem` ↔ `core_init_level_with_map_unloaded_misc` (`shorewaveplacementdata.xml`);
  - `corebvhpack_rpfs` (2): the two BVH list entries without the `_bvh` suffix ([bvh_raytracing_packs.md](bvh_raytracing_packs.md)).
- **18 paths registered by more than one pack:** every `story000_restofworld_{cinematic,animscenes,ingame_animation,generic,vfx,ttdb}` path re-registers a `story000_*` path (`ban_carte.rpf`, `bil_fun.rpf`, `scripted@story.rpf`, `clip_story.rpf`, …); `ttdb/globalduplicates` is registered by several packs.
- **`MapChange`:** 11 sets, 0 with any exact or stem match in `core`. Their terrain blocks and environment areas are absent from `core`'s registrations, so they **add** regions.
- **Hypothesis:** `$(target)` is per pack, so same-name paths are physically different files with one logical name. Either the later registration replaces the earlier one, or they are merged (ptfx, ttdb). For replacement: the `NoFileReplacement` flag only makes sense if replacement is the default, and the `restofworld` packs ship territory variants of exactly the `story000` cinematics, animscenes and streaming lists. All packs have `order 1` / `minorOrder 0` ([pack_manifests.md](pack_manifests.md)), so precedence among packs is unknown.
- `minigame000` is the only pack tied to the map-swap machinery: its `-tblux` water textures match `common.rpf`'s `GridAtlasInfo` sector override `mapswap_tblux` ([packs_and_localization.md](packs_and_localization.md) §3). **Hypothesis:** `minigame000` is an alternate map state (an added island plus water) that a game mode enables at runtime.

### 4. `story000_script.rpf` (Hypothesis)

The four script registrations of `GROUP_GAMEMODE_STORY000` and `story000_datb` point at `$(target)/levels/americas/script/` (`script_story000_$(script_override).rpf`, `scriptdatb_final.rpf`, `scriptdata_story000_final.rpf`, `parseddata_story000_final.rpf`). `story000_script.rpf` has `entry_count` 4 and 4 nested RPF9s ([scripts_rage9.md](scripts_rage9.md)), and no manifest names it. **Hypothesis:** every `.rpf` in a pack folder is mounted under the pack's device, so `$(target)` is the union of `story000.rpf`, `story000_script.rpf` and the loose `data\` folder.

## Field semantics

- **`executionConditions/genericConditions`** (text verified, semantics **Hypothesis**): a boolean language over build variables, e.g. `story000_datb`: `($buildvariant=default | $buildvariant=final) & ($script=final | $script=final_logging | $script=master)`; `story000_script`: `!%NoScriptSplitRPFs=true & (…)`. `$name` reads a build variable and `%Name` a flag. **Hypothesis:** `$(script_override)` expands to the `$script` value, so only one script archive is mounted. None of these names is a plain exe string (V3), so the variable table is hashed or built elsewhere.
- **`NoFileReplacement`** (only on `story000_script`, with `Persistent ScriptRPF`). **Hypothesis:** forbids a later same-name registration from replacing this archive.
- **`MapChange`.** **Hypothesis:** applied as a map delta by the map-change system rather than at group load; phase `0` = default phase.
- **Device naming.** **Hypothesis:** a pack's `deviceName` produces devices through `%s:/%s/`, `%s_%s:/`, `%s_common:/`, `%s_platform:/` (plus `…CRC:/`). `$(target)` maps to the platform device and the loose `pack\<dir>\data\`; `$(common)` to the common device. Not confirmed: the TOC is encrypted and nothing was disassembled.
- **`-forcepack`.** **Hypothesis:** forces a named pack to mount. **Tested by T069** through VODKA's argument passthrough: bare and `-forcepack=zz_t069` changed nothing in the open-file set (B1, B2). Its syntax or build gating is unknown.
- **GDK add-on content.** VODKA's HLE answers the title's content-package enumeration with "none" (source comment: "The title enumerates only content (kind 1, title+0x2937bf0)") and fails package mounts as "not installed" (V7). The installed VODKA log shows the title asking for two durable licences at every launch, `9PN4LLBR8RCH` and `9PLVSSH8849X`, 13 times each (V7). **Hypothesis:** durables unlock content already shipped; content packages would add new pack roots.

## Mod-pack routes (ranked)

Ranked by how likely each is to work given what is verified now. T069 ran routes 1, 2, 4 (discovery only) and 5 in game; see [In-game results](#in-game-results-t069).

1. **Mirror game folder under VODKA / LarpCity** (delivery vehicle). Verified in source: VODKA mounts `G:` at the folder of the exe it runs (`run.rs`: `title_dir = exe.parent()`, `mount_at('G', title_dir)`). A folder of hardlinks to `D:\Games\GTA6\*` plus changed or added files, run as `vodka.exe run <mirror>\game_scarlett_master.exe`, exposes any file-level change without touching the dump. Prerequisite for routes 2–5 on PC.
2. **Replace a loose `.ttpf`** in `pack\<dir>\data\ttdb\…` or root `data\ttdb\…` (in the mirror). These files are loose on disk and registered as `TILED_TEXTURE_FILE`; no RPF writing is needed ([ttpf_rds5_etpf.md](ttpf_rds5_etpf.md)). **Verified (T069 C1):** loaded and drawn with no integrity check, when the replacement keeps the RDS5 chunk table. The cheapest real asset override.
3. **Replace an existing pack archive with a rebuilt one** (e.g. `core_restofworld001.rpf`). Discovery is solved (the folder and name exist), but it needs an RPF9 writer the engine accepts; the TOC is encrypted. Blocked.
4. **Add `pack\<newdir>\<newdir>.rpf`** with its own `setup2.xml`, `content.xml` and `changesets/ccs_<id>.meta`. **Discovery refuted (T069 A1r, B2):** a copy of `core_restofworld001` under `pack\zz_t069\` (archive under both names) is never opened. The RPF9 blocker remains as well.
5. **`-forcepack`** through VODKA's title arguments (`kernel::set_title_args`). **No effect seen (T069 B1, B2)**; the syntax and whether the master build honours it are unknown.
6. **Emulated GDK content package** (VODKA fork): return one package from the kind-1 enumeration and map its mount to a mod folder. What the title does after mounting is unknown.
7. **Native hook** (`mods\` `.dll`/`.asi`) calling the engine's pack mount: needs reverse engineering, out of scope here.
8. **`dlclist.xml`**: absent, and may not be read at all. Lowest priority.

Not file mechanisms: `LARP_OWNED` and the launcher's edition toggles only flip licences; `shader-replace\` swaps GPU shaders by hash; `mods\` loads native code only. The only `LARP_*` variables in `vodka.exe` are `LARP_GAME_DIR`, `LARP_MODS_DIR`, `LARP_OWNED` and `LARP_OVERLAY_THEME` (a UI theme, not a file overlay) (V7).

## In-game results (T069)

Owner-approved runs on 2026-12-14 under VODKA 0.7.3 (`vodka.exe`, build `8ae22b02f19c-20261214171456`), title 1.0.2.1 (image hash `b99f876b74d4a77f…`), from a hardlink mirror of the install (`tools/mod_mirror.py build`). Evidence: the open disk-file handles of `vodka.exe`, polled every 0.25–0.5 s (`mod_mirror.py handles`), VODKA's stderr log, and screenshots. Raw logs, handle lists and screenshots are in `D:\GTA6-work\T069\` (not in the repo). The VODKA release build has no trace or debug logging (`LARP_LOG=larp_hle::modules::files=trace` printed nothing), so these runs show which files stay open, not every `CreateFileW` or `FindFirstFileW` call. A file opened and closed between two polls is not seen.

**Run setup (V8).** `vodka.exe run <mirror>\game_scarlett_master.exe --execute --console series-s [-- <title args>]` was run directly, without the launcher. `LARP_DATA_DIR` pointed to a copy of `D:\Games\Vodka\data`, so saves and `settings.ini` went to the copy. The other settings were `LARP_NO_MODS=1` and `LARP_DSTORAGE_CACHE_GB=4`. The owner's `LARP_CACHE_DIR` was reused: VODKA keys its caches by content, not by game path. The image cache is keyed by the exe hash (`larp-image-<hash>.dll`). Shaders and pipelines are keyed by their own hashes. The DirectStorage store is keyed by the path the title opened, plus size, mtime and offset; a hardlink keeps the size and mtime. No run rebuilt the image or shader cache. The DirectStorage store loaded its existing 18,228 entries and stayed at the same size (V10).

| Run | Mirror change | Title args | Result |
| :--- | :--- | :--- | :--- |
| A0 | none (109 links) | — | Baseline. At the landing screen only `packs.rpf`, `pack\core_bvh4\core_bvh4.rpf` and `pack\core_licenses\core_licenses_data.rpf` (plus all 12 root RPFs and all 46 root `data\ttdb\*.ttpf`) are open. After Enter (profile sign-in) the other packs open in two waves: `core_restofworld001` + `core_restofworld` (+ their loose `.ttpf`), then about 15 s later `shared_minigame000(_bvh4)`, `story000` + `story000_script`, `story000_bvh4`, `story000_restofworld` (+ `.ttpf`). The story save loads. 79 distinct mirror files, 10 pack RPFs. |
| A1 | `pack\zz_t069\` = links to `core_restofworld001`'s 2 files, plus `zz_t069.rpf` (same file) | — | 1st run: the title stopped on `int3` (0x80000003) during "Game Init", 10 s after start, before the landing screen; Breakpad wrote a crash log (no message text). Repeat (A1r, same mirror): no crash; **nothing under `pack\zz_t069` was ever opened**; the same 9 packs opened. The crash did not recur (1 of 2 runs) and is not attributed to the extra folder. |
| A2 | `pack\core_restofworld001\` left out | — | No crash; the world and story save load. **`core_restofworld` was not opened either**: 8 pack RPFs (the other 7 packs) and 71 mirror files. |
| B1 | none | `-forcepack` | Same 79 mirror files as A0; no crash; no visible change. |
| B2 | `pack\zz_t069\` as in A1 | `-forcepack=zz_t069` | Same 79 mirror files as A0; 0 under `zz_t069`; no crash. |
| C0 | `data\ttdb\ui\platform.ttpf` replaced by a byte-identical real file (new mtime) | — | Loads; the Settings → Control Scheme controller image looks the same as in A0. |
| C1 | same file, chunk 0 refilled with solid magenta BC7 (same size; RDS5 table unchanged) | — | **Loaded:** the controller image (texture `controller`, `0xA55E8BE9366FB118`, 1024×512 BC7) renders as a solid magenta rectangle. No crash, no warning. |
| C2 | same file, 64 bytes of chunk 0 XORed | — | No crash. VODKA logs `dstorage: request failed: zlib (incomplete stream or insufficient output space) … archive="platform.ttpf" offset=4352 source_size=218411 destination_size=524288 … hr=0x8007000d` when Settings opens; the controller image is missing (blank). |

Conclusions (all only for this build under VODKA):

- **Route 1 (mirror folder) verified.** A hardlink mirror run with `vodka.exe run <mirror>\…` works. It reuses the owner's caches with no rebuild and needs only directory entries on disk.
- **Route 2 (loose `.ttpf` replace) verified.** The title reads a replaced loose `.ttpf` and draws its contents. It does no hash, size-table or signature check on that file (C1). A chunk that does not inflate leaves the texture unloaded without a crash (C2). Loose `.ttpf` files are opened at start-up and kept open. Texture chunks are read on demand through DirectStorage: C2's read happened when Settings opened.
- **Directory-scan hypothesis refuted for mounting.** An unknown folder under `pack\` is not mounted, whether its archive keeps the source name or is named `<folder>.rpf` (A1r, B2). The title opens only the 9 shipped packs, in fixed stages tied to profile sign-in. A missing pack folder is tolerated (A2). Whether the folder is enumerated at all is still open: directory handles from `FindFirstFileW` are not caught by polling. **Hypothesis:** the pack set comes from a list or licence table, not from the folder listing.
- **`core_restofworld` depends on `core_restofworld001`** (A2). **Hypothesis:** they are mounted as a unit, with `001` first or as the gate (it holds 2 changesets: [pack_manifests.md](pack_manifests.md)).
- **`-forcepack` has no visible effect** on the file set, bare or as `-forcepack=zz_t069` (B1, B2). VODKA passes arguments after `--` to the title (`kernel::set_title_args`). No log line confirms that the title parsed them, and the master build may ignore the parameter. **Hypothesis:** `-forcepack` is a development-only switch, or it takes another syntax.
- **Route 4 (new pack folder) is closed for discovery** unless the pack list can be extended. Routes 3 and 6 are unchanged.

## Verification

All commands are read-only. Run them from the repo root. `D:\GTA6-work\T068\manifests` is a scratch folder.

**V1. Dump all manifests** (117 XMLs, about 15 s):
```
python -B tools/pack_manifests.py dump --out D:\GTA6-work\T068\manifests --limit 0
python -B tools/pack_manifests.py dump pack/core_restofworld/core_restofworld.rpf --window 1000000:6000000 --out D:\GTA6-work\T068\manifests --limit 0
python -B tools/pack_manifests.py dump pack/story000_restofworld/story000_restofworld.rpf --window 4000000:5000000 --out D:\GTA6-work\T068\manifests --limit 0
python -B tools/pack_manifests.py dump pack/story000/story000.rpf --window 3E30E0000:3E30F0000 --out D:\GTA6-work\T068\manifests --limit 0
```
The windows are the mid-archive manifest locations from [pack_manifests.md](pack_manifests.md) V2. The last three runs print `manifests found: 9`, `12` and `31`.

**V2. Classification:**
```
python -B tools/pack_manifests.py classify D:\GTA6-work\T068\manifests
```
Output summary: `Pack SSetupData: 9; declared changeset ids: 71; found: 71; missing: -; identical copies: {'corebvhpack_rpfs': 3}`; `File items: 2,211`; `Top-level <flags>: Default x59, MapChange x11, (empty) x1`; `Item <flags>: (empty) x1290, Persistent x920, Persistent ScriptRPF NoFileReplacement x1`; `Item <contents>: - x1291, CONTENTS_DEFAULT x739, CONTENTS_MAP x158, CONTENTS_AUDIO_WAVEDATA x19, CONTENTS_AUDIO_METADATA x4`; `<fileType> (34 values incl. '-')`; the group, pack, child-element, phase, `associatedMap`, `executionConditions`, `MapChange` (11) and `GROUP_GAMEMODE_STORY000` (5) lines as in §2; `Changesets with an item flag NoFileReplacement: ['story000_script']`. `--csv <file>` writes one row per changeset.

**V3. Executable strings:**
```
python -B tools/platform_meta.py strings game_scarlett_master.exe -- "common:/data/levels/%s/dlclist.xml" setup2.xml .forcepack -forcepack DlcPack "%PACKDATA%" "%s_%s:/" "%s_%sCRC:/" "%s_common:/" "%s_platform:/" extra:/ "$(root)" "$(target)" "$(common)" "$(script_override)" commoncrc:/data/visualsettings "%s\*" xgameruntime "pack\" pack/ "*.rpf" content.xml SSetupData EXTRACONTENT GROUP_DEFAULT MapChange extratitleupdate titleupdate update:/ dlcpacks pack:/ platformcrc buildvariant NoScriptSplitRPFs core_restofworld bvhpack minigame XPackage
```
Output summary: one `1x A .rdata RVA …` line per present string with the RVAs of §1 (`%s\*` and `xgameruntime` as `U`, UTF-16); `MISSING` for `$(script_override)` and every name from `pack\` onward. The command searches the whole file as a substring, in ASCII and UTF-16, so `MISSING` also rules out longer strings that contain the name. Add the other §1 strings (`G://settings/`, `americas://%s/startContent?MODE=%s`, `XStore…Async`, `GetPackagesByPackageFamily`, `driverSettings_Rpf…`, `-skipToIIS`, …) to see their RVAs.

**V4. `dlclist.xml` absent from plaintext** (about 1 min):
```
python -B tools/doc_verify_rpf9.py zlib-scan common.rpf data.rpf --max-mb 0 --grep dlclist --grep SMandatoryPacks --grep dlcpacks --grep "<Paths>"
```
Output summary: `common.rpf` 954 intact streams (340 XML), `data.rpf` 28,509 (10 XML); every `--grep` count is 0.

**V5. Imports:**
```
python -B tools/exe_inspect.py imports --dll file-l1-1-0
python -B tools/exe_inspect.py imports
```
Output summary: `api-ms-win-core-file-l1-1-0.dll (22 imports)` including `FindFirstFileW`, `FindNextFileW`, `FindClose`, `CreateFileW`, `GetFileAttributesW`. The full list has no DLL or function containing `xgameruntime` or `XPackage`.

**V6. Overlaps:**
```
python -B tools/pack_manifests.py overlap D:\GTA6-work\T068\manifests
```
Output summary: `Base (common.rpf) registered paths: 3,008`; one row per changeset with collisions or `MapChange` (every `MapChange` row `exact_base=  0 stem_base=  0`); `MapChange changesets: 11; with any exact/stem base match: 0`; `Total exact pack/base path collisions: 29`; `Pack/pack path collisions: 18`.

**V7. Compatibility layer (source and logs, outside the repo):**
```
git grep -n "mount_at('G'" -- apps/larp/src/run.rs              # in C:\dev\vodka-Copia: title_dir = exe.parent()
git grep -n "kind 1\|not installed" -- crates/larp-hle/src/modules/xpackage.rs
git grep -n "\"dll\"\|\"asi\"" -- apps/larp/src/mods.rs
```
`D:\Games\Vodka\logs\launcher.log`: `durable licence asked store_id=9PLVSSH8849X` ×13 and `…9PN4LLBR8RCH` ×13 (Git Bash: `grep -o "durable licence asked store_id=\w*" launcher.log | sort | uniq -c`). `vodka.exe` contains `LARP_GAME_DIR`, `LARP_MODS_DIR`, `LARP_OWNED` and `LARP_OVERLAY_THEME` (`grep -aoE "LARP_[A-Z_]+" vodka.exe | sort -u`). Version caveat: the source copy is older than the installed `vodka.exe`.

**V8. In-game runs (T069; needs VODKA and the owner's go-ahead; writes only under `D:\GTA6-work`).** Mirror and test files:
```
python -B tools/mod_mirror.py state D:\GTA6-work\T069\originals_before.tsv --sha game_scarlett_master.exe --sha data/ttdb/ui/platform.ttpf
python -B tools/mod_mirror.py build D:\GTA6-work\mirror-T069
python -B tools/mod_mirror.py build D:\GTA6-work\mirror-T069 --alias pack/core_restofworld001=pack/zz_t069 --link pack/core_restofworld001/core_restofworld001.rpf=pack/zz_t069/zz_t069.rpf   # A1, B2
python -B tools/mod_mirror.py build D:\GTA6-work\mirror-T069 --skip pack/core_restofworld001                                                                                       # A2
python -B tools/mod_mirror.py ttpf-variant data/ttdb/ui/platform.ttpf D:\GTA6-work\T069\variants\platform.solid.ttpf solid                                                         # C0/C1/C2: copy/solid/corrupt
```
`ttpf-variant` prints `chunk 0: off=0x1100 comp=218411 uncomp=524288 codec=0x20 -> solid` and the SHA-256 values `3e64d01e…` (copy, same as the original), `92d66e8f…` (solid) and `7ed18c9e…` (corrupt). For C0–C2, delete the mirror's `data\ttdb\ui\platform.ttpf` link and copy the variant in its place. Run, from `D:\Games\Vodka`, with `LARP_GAME_DIR=<mirror>`, `LARP_DATA_DIR=<a copy of D:\Games\Vodka\data>`, `LARP_CACHE_DIR=D:\Games\Vodka\cache`, `LARP_NO_MODS=1`, `LARP_DSTORAGE_CACHE_GB=4`, plus `Vodka.cmd`'s `LARP_SHADER_REPLACE`, `LARP_DLSS_PATH`, `LARP_STREAMLINE_DIR`, `LARP_RESOLUTION`:
```
vodka.exe run D:\GTA6-work\mirror-T069\game_scarlett_master.exe --execute --console series-s [-- -forcepack | -- -forcepack=zz_t069]
python -B tools/mod_mirror.py handles <vodka pid> D:\GTA6-work\T069\logs\<run>_handles.tsv
```
Wait for the landing screen, press Enter, and open Pause → Settings → Control Scheme. The `<run>_handles.tsv` files give the file sets in the table: 79 mirror paths and 10 `pack\*.rpf` for A0, B1, B2 and C0–C2; 71 and 8 for A2; 0 paths under `zz_t069` for B2. The texture name comes from `tools/data/ttdb_texture_names.tsv` (`A55E8BE9366FB118 controller data/ttdb/ui/platform.ttpf 0`).

**V9. Originals untouched:**
```
python -B tools/mod_mirror.py remove D:\GTA6-work\mirror-T069
python -B tools/mod_mirror.py state D:\GTA6-work\T069\originals_after.tsv --sha game_scarlett_master.exe --sha data/ttdb/ui/platform.ttpf
fc D:\GTA6-work\T069\originals_before.tsv D:\GTA6-work\T069\originals_after.tsv
python -B tools/mod_mirror.py nlink
```
Output summary (T069): 109 files in both lists with the same size, mtime and hashes (`fc`: no differences), and `files: 109; with hardlink count != 1: 0`.

**V10. VODKA caches (source `C:\dev\vodka-Copia`, older than 0.7.3):** `crates/larp-loader/src/prepare.rs` names images `larp-image-<first 16 hex of the exe hash>.dll`. `crates/larp-hle/src/modules/dstorage/store.rs` says an entry is "keyed by … the file as the title opened it (its path, size and modification time), the source offset and size, …", and that the store "stops taking entries at `LARP_DSTORAGE_CACHE_GB`". The runs' stderr logs print `build Series X 1.0.2.1 (b99f876b74d4a77f…)` and `dstorage store: read … entries=18228 mb=2455 cap_gb=4`. `du -sb D:\Games\Vodka\cache\dstorage D:\Games\Vodka\cache\images` gave 2,576,419,226 and 122,310,640 bytes both before and after.

## Open questions

- Is the `pack\` folder enumerated at all, and where does the list of 9 packs come from? File-handle polling cannot see `FindFirstFileW`, and the VODKA release build has no file trace. A VODKA build with `files=trace`, or an ETW file-I/O trace (needs admin), would settle it.
- What gates `core_restofworld` on `core_restofworld001` (A2)?
- Does a replaced loose `.ttpf` with a *different* layout (other chunk sizes or texture count) also load? C1 kept the RDS5 table byte-identical.
- Whether same-path registrations replace or merge, and the precedence when all packs have `order 1`.
- What `-forcepack` (no visible effect in B1/B2), `.forcepack`, `DlcPack`, `%PACKDATA%` and `cacheLoaderData_DLC` do.
- Whether the engine accepts a rebuilt or unencrypted RPF9 TOC (the blocker for routes 3 and 4), and whether CRC devices check pack content.
- Who applies `minigame000`'s `MapChange` sets, and which mode string selects them (only `Story000` and `Current` are literals).
- What the title does after mounting a GDK content package, and whether the two durables gate any shipped pack.
- The empty `associatedMap` on 4 changesets, and the variable table behind `$buildvariant`, `$script` and `%NoScriptSplitRPFs`.

## Changes in T068 to other docs

| Doc | Was | Now |
| :--- | :--- | :--- |
| [pack_manifests.md](pack_manifests.md), [world_and_mounts.md](world_and_mounts.md) | `$(target)` resolves to the mount point "as the macros appear next to the `%s:/%s/` mount template in `.rdata`" | Adjacency argument dropped (suffix-pooled strings); the macro meaning stays a hypothesis |
| [modding_vfs_architecture.md](modding_vfs_architecture.md) §5.2 | `dlclist.xml` listed as a metadata registration point | Absent from every plaintext stream (V4); unused or legacy (**Hypothesis**) |
| Research note 03 (not in the repo) | `MapChange` ×9, `Persistent` ×176 (from 41 of 71 changesets) | `MapChange` ×11, `Default` ×59, item `Persistent` ×920 over all 71 (V2) |
| Research note 07 | "33 pack ↔ core collisions" | 29 when each pack changeset is counted once; 33 counted the three identical `corebvhpack_rpfs` copies three times |
