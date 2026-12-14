# RAGE 9 (GTA VI) UI (`ScaleformStore` / `fwui` / `ui/loose`), Script Graph & Audio Metadata (`aud*Sound`)

## Overview

This doc covers the binary formats and cross-archive metadata for GTA VI (Xbox Series X|S / Scarlett / RAGE 9) across `data.rpf`, `common.rpf`, `textures.rpf`, `script.rpf`, `pack/story000/story000_script.rpf`, `audio.rpf`, and the read-only `.rdata` string tables in `game_scarlett_master.exe`.

> **Companion CLI tool:** [`tools/ui_audio_meta_inspect.py`](../tools/ui_audio_meta_inspect.py) (`ui-scan`, `scaleform-scan`, `script-graph`, `audio-meta`). Each subcommand takes `--detail` to print the extra evidence that the Verification section cites.
> **Scope:** Read-only asset formats, UI/script/audio metadata, and hash resolution only. No DRM/encryption key extraction, no disassembly, no bulk game text dumps.

The tool reads `data.rpf` (481,544,304 B), `textures.rpf`, `common.rpf`, `script.rpf` and `story000_script.rpf` through a bounded 8 MiB sliding window (`ChunkedFile`). Matches that straddle a window border are still found, so it never loads a whole archive. `script-graph` counts every PSO by streaming, but it only reassembles the `--sample-psos` PSOs it decodes. `audio-meta` reads only the first 20 MiB of `audio.rpf`. All numbers below come from the commands in [Verification](#verification). Statements the tool output does not show are labelled **Hypothesis:**.

Units: `MB` in tool output and in the tables means MiB (`bytes / 1024 / 1024`). Offsets are absolute file offsets in the named archive, unless they are marked RVA.

---

## Layout

### 1. UI containers

#### 1.1 Executable `.rdata` UI & Scaleform inventory

The `.rdata` section of `game_scarlett_master.exe` holds **9 `platform:/data/ui/loose/*` paths** and **31 Scaleform / GFx / SWF identifiers** (V1):

- **`platform:/data/ui/loose/*` (9 paths):** `feeds/uiFeedConditions`, `helpDataset_core`, `main_colortable`, `map/data/fog_data`, `map/data/fwuiAreaBlipStyle`, `map/data/gps`, `map/data/map_buildings`, `map/data/map_interiors_attr`, `uiConditionStore`.
- **Scaleform / GFx identifiers (31):** These include `ScaleformStore`, `Scaleform::Render::DrawableImage`, `font_lib_efigs.swf`, `gamepad_icons.gfx`, `gfxfontlib.swf`, `scaleform.gfx.Extensions.*`, and 17 `scaleform_shaders_*` names (16 shader names plus the format string `scaleform_shaders_cb_%08X`).
- **`common.rpf` shader declarations (V1):** **16 `scaleform_shaders_*.fx`**: `Blip`, `DisplacementMap`, `base`, `base1`..`base5`, `base_text`, `blurs`, `cmatrix`, `depth_based`, `liverenderer`, `mask_clear`, `shadows`, `swatch`. There are also **5 minimap shaders**: `minimap.fx`, `minimap.sps`, `minimap_hd_buildings.fx`, `minimap_interior.fx`, `minimap_interior.sps`. They are declared in 3 zlib streams at `0x0064E000`, `0x0064F1C0` and `0x00650000`.
- **UI texture databases & dictionaries:**
  - `data\ttdb\ui\platform.ttpf` (`222,976 B`) and `data\ttdb\ui\ttdb_ui.ttpf` (`845,115,648 B` = 805.97 MiB) (V5). **Hypothesis:** these are DirectStorage/BCPack UI texture databases (see `ttpf_inspect.py`).
  - `textures.rpf` Nested #2 (`@ 0x00227000`, `9` entries) contains `cheatcode_overlays_{ultrawide, tv_overlay, tv_alpha, square, rewind, fisheye}` (V1).
  - `textures.rpf` Nested #15 (`@ 0x09E29000`, `3` entries) contains `area_rect`, `area_oval`, `blank_white` (V1). **Hypothesis:** these back `fwuiAreaBlipStyle`.

#### 1.2 `ScaleformStore` containers (`data.rpf` Nested #30–#36)

All Scaleform movies in `data.rpf` Nested #30–#36 decode from plain zlib (no encryption layer) to **Scaleform GFx v42 (`GFX\x2A`)** (V2). They are paired with **companion RSC8 `.ytd` texture dictionaries**. A `.ytd` is detected as a 4 KB-aligned slot that starts with a 16-byte zeroed RSC placeholder followed by `78 DA`.

| Nested # | Offset Range | Size (MiB) | RPF9 Entries | Key ID | Category | GFx v42 Movies | Declared GFx Size (MiB) | Companion `.ytd` | Representative Assets |
| :---: | :--- | ---: | ---: | :---: | :--- | ---: | ---: | ---: | :--- |
| **#30** | `0x0A3FC000..0x0A3FE000` | `0.01` | `1` | `0xDA72573E` | `decorations` | `1` | `2,688 B` | `0` | `decorations_square_Main` |
| **#31** | `0x0A3FE000..0x0B89C000` | `20.62` | `6` | `0xDA72573E` | `fontlib` | `6` | `24.36` | `0` | `gfxfontlib_{chinese_simplified, chinese_traditional, efigs, japanese, jefigs, korean}` (`noto_sans_sc_bold`, `futura_book`, `gta_art_deco_currency_condensed_bold`) |
| **#32** | `0x0B89C000..0x0B9AC000` | `1.06` | `8` | `0xD98004D5` | `general` | `5` | `1.36` | `3` | `controller_test`, `decoration_text`, `drone_overlay`, `minimap`, `phone` (`1,379,793 B`) |
| **#33** | `0x0B9AC000..0x11757000` | `93.67` | `76` | `0xD98004D5` | `loading_screens` | `38` | `0.96` | `38` | `loading_screen_00`..`36` + `loading_screen_spinner` (each name has one `.gfx` and one `.ytd`) |
| **#34** | `0x11757000..0x11811000` | `0.73` | `7` | `0xD98004D5` | `platform_xbsx` | `4` | `1.85` | `3` | `generic_movie`, `hud` (`824,949 B`), `input_icons`, `map_scripted_movie` (`777,092 B`) |
| **#35** | `0x11811000..0x11B13000` | `3.01` | `4` | `0xD98004D5` | `startup` | `2` | `0.22` | `2` | `blip`, `credits` |
| **#36** | `0x11B13000..0x11D10000` | `1.99` | `60` | `0xD98004D5` | `vehicle_instruments` | `31` | `0.55` | `29` | `analog_instruments`, `default_instruments`, `generic_instruments`, `vit_aircraft_set_*` |
| **Total** | `0x0A3FC000..0x11D10000` | **`121.08`** (`126,959,616 B`) | **`162`** | — | — | **`87`** | **`29.32`** | **`75`** | All `87/87` are `GFX` v42 |

#### 1.3 `fwui` scene graph (`RBF0`) & `ui/loose` configs (`data.rpf` Nested #27, #28, #37, #41)

RAGE 9 pairs Scaleform GFx with a declarative **`fwui` UI framework**. It is stored as zlib-compressed **`RBF0`** files (RAGE Binary Format v0) and **`PSIN`** PSOs inside `data.rpf` (V1):

1. **Nested #27 (`0x09E95000..0x09EF1000`, `125` entries):** `125` `RBF0` `CMovieSubtitleContainer` files. Their `TextBlockName` values include `PROMO_TIME`, `PROMO_ALMA`, `AD_BCK_PZZ` and `NEWS_AMB_WZL_PRSN`.
2. **Nested #28 (`0x09EF1000..0x09EF3000`, `1` entry):** `1` `RBF0` `uiSettingsGamepadControlsData` (layout key `STANDARD_LAYOUT`, context `ON_FOOT`).
3. **Nested #37 (`0x11D10000..0x120D7000`, 3.78 MiB, `1,168` entries):** **`1,132` `RBF0` `fwui` definitions** across **13 root classes** (see the [Field semantics](#field-semantics) table).
4. **Nested #41 (`0x1A279000..0x1CB3C870`, 40.76 MiB, `1,247` entries):** It has **993** 4 KB slots that start with a 16-byte zeroed RSC placeholder. Among its zlib streams, **375** decode to `PSIN` first and **5** decode to `RBF0` first. No stream decodes to `0DRP` first.
   It contains a **`ui/loose` region (`0x1C270000..0x1C370000`)** with **`3` UI `RBF0`s** and **`19` `PSIN` PSOs**:
   - `@ 0x1C29C000` (`RBF0`, `15,432 B`): `InputContextStyleStore` (`Styles`, `FRONTEND_CORE`, `Actions`).
   - `@ 0x1C2E0000` (`RBF0`, `2,408 B`): `rage__fwuiGpsDefs` (`renderFreq`, `landCheckFreq`, `laneCheckFreq`, `waterCheckFreq`). **Hypothesis:** this is `platform:/data/ui/loose/map/data/gps`.
   - `@ 0x1C2E3000` (`PSIN`, root `0xD57DDD01`, `137` strings): world-map grid cell names (`n09w04`, `n09w03`, `n08w06`, `n08w05`, `n08w04`, `n08w03`, …). **Hypothesis:** map fog/building grid metadata.
   - `@ 0x1C2FB000` (`PSIN`, root `0x5927CCB8`, `20` structs, `7` strings): `minimap`, `3d01_water_std`, `3d01_terrain_std`, `3d01_routes_std`, `3d01_buildings_std`, `3d01_buildings_ind`, `3d01_reflections`. **Hypothesis:** 3D minimap layer definitions.
   - `@ 0x1C32A000` & `@ 0x1C32E000` (`PSIN`, shared root `0xB1F683FC`): Scaleform movie names (`minimap`, `hud`, `phone` and `blip`, `input_icons`, `generic_movie`, `map_scripted_movie`).
   - `@ 0x1C33E000` (`RBF0`, `18,317 B`): `rage__SafeframeConfig` (`rage__SafeframeProfile`, `DISPLAY_LAYOUT_DEFAULT`).
   - The other 13 `PSIN`s in the region (roots `0xA89B70F0` ×2, `0x70736448`, `0xAF81429F`, `0x009F356B`, `0x34249CC9`, `0x9624A6C1`, `0x4BDB0468`, `0x338D9F91`, `0xBE13D18C`, `0xB7C36703`, `0xD90460B8`, `0xBA2B17A8`, `0x5D09873F`, `0x182ECBF6`) are listed by `ui-scan --detail`.

### 2. `script.rpf` Nested #0 binary object graph

`script.rpf` Nested #0 holds one zlib stream at `0x00053000`. It reassembles from **42 × 64 KB zlib chunks** into a **`2,702,384 B`** blob of **`30,683` objects** (V3):

- `+0x14`: `uint32 object_count` (`30,683`).
- `+0x28`: `object_count × uint64` object offsets. Each object runs to the next offset.
- Object header `+0x00`: `uint64 q0` = `name_hash | flags << 32` (non-zero for top-level named entries). `+0x08`: `uint64 q1` = type hash (low 32 bits); `q1 == 0x14` with `q0 == 0` marks an `atArray`, which has `count, capacity, stride` at `+0x10` and elements from `+0x30`.
- Internal pointers are 8-byte slots whose high dword is **`0x71717171`**. The low dword is `target_object_offset + 8`.

### 3. `audio.rpf` Nested #0 (`0x00002000..0x01294000`, 18.57 MiB, `18` entries, key `0xDA72573E`)

The tool finds **16 unencrypted 4 KB-aligned blobs** in Nested #0: **4 plaintext lists** and **12 binary RAGE 9 `.dat` containers** (V4). **Hypothesis:** the other 2 of the 18 RPF9 entries are small, tightly packed entries, for example a 71 B `speechscanner_common` next to `speechanimal_common`.

All 12 binary `.dat` files parse with this container layout. The parser requires the build tag, and every `.dat` prints `build_tag=0x045A88EA`:
- `+0x00`: `uint32 version` (e.g. `166` = `.dat166` for `sounds_common`, `581` = `.dat581` for `game_common`)
- `+0x04`: `uint32 data_size` (byte length of the record region `[0x08 .. 0x08 + data_size)`)
- `+0x08`: `uint32 build_tag` = **`0x045A88EA`**
- At `pos = 8 + data_size`: `[uint32 t1_size][t1_bytes][uint32 t2_size][t2_bytes][uint32 object_count][object_count × (uint32 name_hash, uint32 data_offset)]`. **Hypothesis:** the pairs are sorted by hash byte 0, and runtime patch/reference offset tables follow them.

| Offset | Logical Asset | Format | Decompressed Size | Chunks | Objects / Items | Distinct `u8` Types | Notes |
| :--- | :--- | :---: | ---: | :---: | ---: | ---: | :--- |
| `0x00005000` | `audioconfig` | `.dat26` (`0x01A`) | `17,964 B` | `1z` | `238` | `3` | Same count as the `238` wave-slot names @ `0x00007000` |
| `0x00007000` | `waveslots_list` | `TEXT` (NUL) | `5,242 B` | `1z` | `238` | — | Wave-slot names |
| `0x00008000` | `audioconfig_common` | `.dat26` (`0x01A`) | `399,540 B` | `7z` | `4,543` | `24` | Same count as the `4,543` keys @ `0x0002E000` |
| `0x0002E000` | `audioconfig_keys` | `TEXT` (NUL) | `195,439 B` | `3z` | `4,543` | — | Config key names |
| `0x00035000` | `categories_common` | `.dat41` (`0x029`) | `17,412 B` | `1z` | `168` | `1` | `Categories` |
| `0x00036000` | `basecommon_manifest` | `TEXT` (CRLF) | `522 B` | `1z` | `14` | — | 14 manifest lines (metadata banks) |
| `0x00037000` | `curves_common` | `.dat25` (`0x019`) | `521,572 B` | `8z` | `6,471` | `13` | `Curves` |
| `0x00060000` | `dynamix_common` | `.dat61` (`0x03D`) | `895,898 B` | `14z` | `4,920` | `32` | `DynamicMixer` |
| `0x00098000` | `game_common` | `.dat581` (`0x245`) | `19,947,076 B` | `305z` | `115,183` | `225` | **`GameObjects`**; `276` distinct `u32` type words |
| `0x0074E000` | `music_common` | `.dat86` (`0x056`) | `11,030,779 B` | `169z` | `86,715` | `132` | `Music` |
| `0x00AAB000` | `optamp_common` | `.dat20` (`0x014`) | `1,136,793 B` | `18z` | `3,016` | `4` | `ModularSynth` |
| `0x00B01000` | `audio_packs` | `TEXT` (CRLF) | `3,169 B` | `1z` | `102` | — | 102 audio pack names. `audio.rpf` holds exactly 102 wave-pack nested archives after this metadata archive (T068, `docs/audio_movies_scripts.md` §2); **Hypothesis:** line *k* names wave pack *k* in file order |
| **`0x00B02000`** | **`sounds_common`** | **`.dat166` (`0x0A6`)** | **`15,574,463 B`** | **`235z+3r`** | **`241,999`** | **`70`** | **`Sounds`**; 3 raw (uncompressed) 64 KB chunks between zlib chunks |
| `0x01089000` | `speech2_common` | `.dat18` (`0x012`) | `3,275,304 B` | `50z` | `25,214` | `221` | `Speech` |
| `0x011E3000` | `speechanimal_common` | `.dat18` (`0x012`) | `71 B` | `1z` | `2` | `2` | Small; see the 18-entry hypothesis above |
| `0x011E4000` | `speechsfx_common` | `.dat18` (`0x012`) | `1,318,786 B` | `21z` | `33,217` | `226` | `Speech` |

The logical names (`game_common`, `sounds_common`, …) are labels hard-coded in the tool (`AUDIO_NESTED0_LABELS`). **Hypothesis:** they are assigned by alphabetical order and `type_id` cardinality. The `.dat581` blob has the most distinct `u32` types (`276`), which fits `GameObjects`. The `.dat166` blob has the most objects (`241,999`), which fits `Sounds`. Also **Hypothesis:** `game_common` type `0x11` is `SpeechContext`, and the 3 raw chunks in `sounds_common` sit at chunk index 147.

---

## Field semantics

### `fwui` `RBF0` root classes (`data.rpf` Nested #37)

| `RBF0` Root Class | Count | Role (**Hypothesis:** inferred from class names/tokens) |
| :--- | ---: | :--- |
| `rage__fwuiPrefab` | `603` | Reusable UI widget/control prefabs (e.g. `activity_launcher_menu/controls/info_label_banner`) |
| `rage__fwuiAnimationNodeGraph` | `190` | UI transition/tween animation graphs |
| `UIScreen` | `136` | Top-level screen definitions |
| `UIMovieView` | `65` | Scaleform movie view bindings (e.g. `MV_Activity_Launcher_Host`) |
| `rage__fwuiFlowBlock` | `61` | Menu/screen state-machine flow blocks (e.g. `activity_launcher_menu`, `app_postamble_flow`) |
| `uiFeedbackContext` | `28` | Haptic/audio/visual UI feedback contexts |
| `rage__fwuiSubscreenPrefab` | `14` | Nested subscreen prefabs |
| `rage__fwuiCoreControlPrefab` | `11` | Core UI control prefabs |
| `rage__fwuiPanel` / `rage__fwuiGrid` / `rage__fwuiCanvas` | `8` / `6` / `1` | Layout containers |
| `uiProgressDataset` / `uiSafezone` | `5` / `4` | Progress datasets and safezone layouts |

### GFx ↔ `.ytd` texture names

Each GFx movie references textures as `<movie>_I<hex>.dds` (e.g. `loading_screen_00_I4.dds`, `drone_overlay_I1.dds`, `analog_instruments_I1.dds`). Its companion `.ytd` holds lowercase `<movie>_i<hex>` names (e.g. `drone_overlay_i1`, `loading_screen_00_i11`). **Hypothesis:** each `_I<hex>.dds` reference maps 1:1 to a `.ytd` entry. `scaleform-scan --detail` prints only the first 3 names per `.ytd`, so not every pair has been checked.

### Script graph topology & name resolution (`script.rpf` Nested #0)

These numbers use `tools/hash_resolver.py` with `--fast` harvesting, which yields **`242,795`** unique strings (V3):

- **Strict forest:** **`30,200 / 30,200`** `0x71717171` pointers resolve to `target_object + 8` (`0` dangling). Exactly **`483`** objects have `in_degree == 0`, and that equals the **`483`** top-level named entries (`30,683 - 30,200 = 483`). So every non-root object has `in_degree == 1`.
- **Top-level names:** `280 / 483` (58.0%) top-level names resolve. All `280` belong to the `flags=0xFFFF0000, type=0xC48AB516` group, so **`280 / 375` (74.7%)** of that group resolve, to vehicle model names (`Sedna`, `Airgator`, `airbus`, `airmule`, `airtug`, `akane`, `vigero3`, `coquette`, `seashark`, `dodo`, `mammatus`, `vivanite`, `stanier55`, `primo`, `verus`, `Trailersmoker`, …).
- **The other `108` roots** fall into 28 `(flags, type)` groups. `98` of them have `flags` `0x00000000`..`0x00080000` (86 with `0x00000000`). The other `10` have `flags=0xFFFF0000`, and each has its own singleton type hash. Counted by type hash across all flags, the largest groups are `0xB0399A69` × `44`, `0xD72178E2` × `24` and `0x01FF9FAD` × `11`. None of these 108 names resolve.
- **`atArray` element keys:** only `17 / 13,499` distinct keys resolve. `11` of them are ped skeleton bones (`SKEL_L_CALF`, `SKEL_R_CALF`, `SKEL_L_FOOT`, `SKEL_R_FOOT`, `SKEL_L_HAND`, `SKEL_R_HAND`, `SKEL_NECK1`, `SKEL_NECK2`, `SKEL_SPINE1`, `SKEL_SPINE3`, `SKEL_SPINE5`). The other 6 are `dodo`, `jet`, `jet2`, `mammatus`, plus 2 numeric-looking strings (**Hypothesis:** hash collisions). **Hypothesis:** the 2.70 MB blob is vehicle/ped rig & interaction script metadata.

### Script PSOs (`3,321` files total)

| Archive / Nested RPF9 | PSO Count | Root `LSCH` | Structs / Members / Enums / EnumVals resolved (first 200 PSOs) | Resolved identifiers (via `hash_resolver.py` + `.rdata`) |
| :--- | ---: | :---: | :--- | :--- |
| `script.rpf` Nested #1 (`@ 0x000C4000`) | `1,012` | `0xDE396FE2` (all 1,012) | `0/4` / **`6/20`** / `0/1` / `0/6` | Members: `Z`, `attributes`, `childIndex`, `contentType`, `name`, `parentIndex` |
| `story000_script.rpf` Nested #2 (`@ 0x03127000`) | `2,309` | `0xF4FC446B` (all 2,309) | `0/71` / **`30/184`** / `0/15` / **`25/113`** | Members: `Animation`, `Config`, `Name`, `Offset`, `ScenarioType`, `State`, `Vehicle`, `Version`, …; EnumVals: `Attack`, `BASE`, `DEFAULT`, `Door`, `None`, `OFF`, `OPEN`, `True`, … |

**Hypothesis:** the `0/4` and `0/71` struct-name results mean that `master` builds strip `parStructure` names at compile time (consistent with [`executable_scarlett.md`](executable_scarlett.md)).

### `sounds_common` (`.dat166`) records & `aud*Sound` type-ID partition

The `.rdata` section of `game_scarlett_master.exe` holds **12 audio metadata identifiers**: `common:/data/audio/speechevents.meta` plus 11 `metadataPaths_*` (`Categories`, `Curves`, `DynamicMixer`, `GameObjects`, `Music`, `OptimizedSynth`, `Sounds`, `Speech2`, `SpeechAnimal`, `SpeechSFX`, `SpeechScanner`). It also holds **49 `aud*Sound` class names** in one block (RVA `0x06784000..0x067843E2`): `audSound` itself (at RVA `0x0678434B`) plus 48 others (V4). **Hypothesis:** `audSound` is the abstract base class and the 48 others are concrete node classes.

All **`241,999`** object records in `sounds_common` split cleanly on byte `+0` (`uint8 type_id`) (V4):

1. **`type_id 1..48` — `227,897` records (94.2%), `46` active IDs.** Only `43` and `47` have 0 instances.
   - **Hypothesis:** these IDs mirror the 48 non-base `aud*Sound` classes, and byte `+1` is RAGE's optional-field bitmask. When a bit is 0, the default Volume/Pitch/Pan/Category/Rolloff field is omitted.
   - **Hypothesis:** `type_id 12` (`0x0C`) is `audSimpleSound`. Earlier notes said a tail patch table (`Table[0]` @ `0xB3AAD7`, `51,813` `uint32` offsets) points at wave-reference fields inside `type_id 12` records. The tool does not parse that table.
2. **`type_id 49..77` — `14,102` records (5.8%), `24` active IDs.**
   - Bytes `+1..+4` equal `AA AA AA AA` in **`13,726 / 14,102`** of these records (97.3%), not in all of them. **Hypothesis:** this is an `audMetadataObject` base header in place of the `audSound` bitmask.
   - **Hypothesis:** `type_id 49` (`0x31`, the largest auxiliary type) is a `SoundSet` / hash-list container.

| Tier | `type_id` | Count | Min Size | Avg Size | Max Size |
| :--- | :---: | ---: | ---: | ---: | ---: |
| `1..48` | `6` (`0x06`) | `89,092` | `14 B` | `21.5 B` | `88 B` |
| `1..48` | `12` (`0x0C`) | `41,278` | `13 B` | `16.4 B` | `46 B` |
| `1..48` | `14` (`0x0E`) | `15,542` | `3 B` | `16.6 B` | `72 B` |
| `1..48` | `30` (`0x1E`) | `13,727` | `8 B` | `172.2 B` | `795 B` |
| `1..48` | `27` (`0x1B`) | `11,516` | `12 B` | `44.4 B` | `212 B` |
| `1..48` | `16` (`0x10`) | `9,093` | `29 B` | `32.1 B` | `39 B` |
| `1..48` | `2` (`0x02`) | `5,026` | `79 B` | `86.9 B` | `127 B` |
| `1..48` | `15` (`0x0F`) | `4,736` | `10 B` | `54.7 B` | `533 B` |
| `49..77` | `49` (`0x31`) | `5,590` | `7 B` | `106.0 B` | `3,451 B` |
| `49..77` | `54` (`0x36`) | `2,557` | `28 B` | `28.0 B` | `28 B` |
| `49..77` | `57` (`0x39`) | `2,171` | `88 B` | `88.3 B` | `168 B` |

Record size is the distance to the next distinct record offset (or to `data_size`).

---

## Verification

Run these from the repo root. `D:\Games\GTA6` is the game directory; any directory works with `--game-dir` or by passing the archive paths. None of the commands write files. Each line says which claims a command backs. V-numbers are cited above.

**V1. UI scan (exe `.rdata`, `data.rpf` #27/#28/#37/#41, `common.rpf`, `textures.rpf`)**
```powershell
python -B tools/ui_audio_meta_inspect.py ui-scan d:\Games\GTA6\data.rpf --common-rpf d:\Games\GTA6\common.rpf --textures-rpf d:\Games\GTA6\textures.rpf --exe d:\Games\GTA6\game_scarlett_master.exe
python -B tools/ui_audio_meta_inspect.py ui-scan d:\Games\GTA6\data.rpf --common-rpf d:\Games\GTA6\common.rpf --textures-rpf d:\Games\GTA6\textures.rpf --exe d:\Games\GTA6\game_scarlett_master.exe --detail
```
Observed output:
- `platform:/data/ui/loose/* paths (9)` and `Scaleform / GFx / SWF references (31)`. `--detail` lists all 31, 17 of them `scaleform_shaders_*`.
- `data.rpf ... (481,544,304 B, 42 RPF9 headers)`.
- Nested #27: `@ 0x09E95000..0x09EF1000 (0.36 MB, entries=125)`, `RBF0 files: 125 across 1 root type(s)`. `--detail` samples show `PROMO_TIME`, `PROMO_ALMA`, `AD_BCK_PZZ`.
- Nested #28: `entries=1`, `RBF0 files: 1`. `--detail` shows `STANDARD_LAYOUT`.
- Nested #37: `@ 0x11D10000..0x120D7000 (3.78 MB, entries=1,168)`, `RBF0 files: 1,132 across 13 root type(s)`, with per-class counts exactly as in the Field semantics table.
- Nested #41: `@ 0x1A279000..0x1CB3C870 (40.76 MB, entries=1,247)`, then `ui/loose RBF0 files ...: 3` and `ui/loose PSIN PSOs ...: 19`, with the offsets, roots and struct/string counts listed in §1.3.
- `--detail` also prints:
  - the RBF0 sizes `decomp=15,432 B`, `2,408 B`, `18,317 B`, and their tokens (`FRONTEND_CORE`, `Actions`, `laneCheckFreq`, `waterCheckFreq`, `rage__SafeframeProfile`, `DISPLAY_LAYOUT_DEFAULT`);
  - the Nested #41 census `PSIN=375, RBF0=5, other=2,541`;
  - `4 KB slots with a 16-byte zeroed RSC placeholder: 993`.
- `common.rpf`: `scaleform_shaders_*.fx (16)` and `minimap*.fx/.sps (5)`. `--detail` shows the full list and the 3 streams `0x0064E000, 0x0064F1C0, 0x00650000`.
- `textures.rpf`: `Nested # 2 @ 0x00227000 (entries=9)` (6 `cheatcode_overlays_*`) and `Nested #15 @ 0x09E29000 (entries=3)` (`area_rect`, `area_oval`, `blank_white`).

**V2. ScaleformStore (`data.rpf` #30–#36)**
```powershell
python -B tools/ui_audio_meta_inspect.py scaleform-scan d:\Games\GTA6\data.rpf --limit 6
python -B tools/ui_audio_meta_inspect.py scaleform-scan d:\Games\GTA6\data.rpf --limit 40 --detail
```
Observed output:
- One `[Nested #N]` line per row of the §1.2 table (offsets, `MB`, `entries`, `key`), plus `GFx movies` / `declared total` / `Companion YTDs`.
- The final line is `TOTAL across Nested #30..#36: 87 GFx v42 movies (29.32 MB declared), 75 companion RSC8 YTDs`.
- Every printed movie is `GFX v42`. Movie sizes: `phone` `size=1,379,793 B`, `hud` `824,949 B`, `map_scripted_movie` `777,092 B`.
- With `--limit 40 --detail`, Nested #33 lists 38 `GFX` movies and 38 YTDs, named `loading_screen_00`..`36` + `loading_screen_spinner`.
- The total range size is `0x11D10000 - 0x0A3FC000 = 126,959,616 B = 121.08 MiB`, and the entry total is `1+6+8+76+7+4+60 = 162`.

**V3. Script graph & script PSOs**
```powershell
python -B tools/ui_audio_meta_inspect.py script-graph d:\Games\GTA6\script.rpf --story-rpf d:\Games\GTA6\pack\story000\story000_script.rpf --game-dir d:\Games\GTA6 --sample-psos 200 --fast
python -B tools/ui_audio_meta_inspect.py script-graph d:\Games\GTA6\script.rpf --story-rpf d:\Games\GTA6\pack\story000\story000_script.rpf --game-dir d:\Games\GTA6 --sample-psos 200 --fast --detail
python -B tools/script_inspect.py psos d:\Games\GTA6\script.rpf --limit 0
python -B tools/script_inspect.py psos d:\Games\GTA6\pack\story000\story000_script.rpf --limit 0
```
Observed output:
- `Harvested 242,795 unique strings ... (fast=True)`.
- `Nested #0 @ 0x00053000`, `Decompressed : 2,702,384 B (42 x 64 KB zlib chunks)`.
- `30,683 objects, 30,200 0x71717171 edges (30,200 valid, 0 dangling)`, `483 roots (in_degree==0) == 483 top-level named entries (strict forest: True)`.
- `Top-level resolved: 280 / 483 (58.0%)` and `flags=0xFFFF0000 type=0xC48AB516 count=375 resolved=280`. With `--detail`, all 16 vehicle names quoted in Field semantics appear in that group's sample list.
- `atArray keys resolved: 17 / 13,499 (skeleton bones: 11 ...)`.
- `--detail` prints `29 (flags,type) groups` and per-type totals `0xC48AB516=375, 0xB0399A69=44, 0xD72178E2=24, 0x01FF9FAD=11, ...`. Summing the `count=` of the 28 non-vehicle groups by `flags` gives `0x00000000=86, 0x00010000=5, 0x00020000=2, 0x00030000=1, 0x00050000=2, 0x00060000=1, 0x00080000=1, 0xFFFF0000=10` (total 108).
- `[Script PSOs] script.rpf Nested #1 (1,012 PSOs, sampled 200)` and `Structs 0/4, Members 6/20, Enums 0/1, EnumVals 0/6`.
- `story000_script.rpf Nested #2 (2,309 PSOs, sampled 200)` and `Structs 0/71, Members 30/184, Enums 0/15, EnumVals 25/113`. `--detail` lists every resolved member and enum value.
- `script_inspect.py psos`: `Nested #1 @ 0x000C4000 ... Reassembled : 1,012 PSOs` with root `0xDE396FE2: 1,012`, and `Nested #2 @ 0x03127000 ... 2,309 PSOs` with root `0xF4FC446B: 2,309`.

**V4. Audio metadata**
```powershell
python -B tools/ui_audio_meta_inspect.py audio-meta d:\Games\GTA6\audio.rpf --exe d:\Games\GTA6\game_scarlett_master.exe --top-types 15
python -B tools/ui_audio_meta_inspect.py audio-meta d:\Games\GTA6\audio.rpf --exe d:\Games\GTA6\game_scarlett_master.exe --top-types 48 --detail
```
Observed output:
- `Audio metadata paths (12)`, `aud*Sound classes (49 ...)`, `Range: 0x06784000 .. 0x067843E2`. `--detail` lists `0x0678434B:audSound` among the 49.
- `[audio.rpf Nested #0] 0x00002000..0x01294000 (18.57 MB, entries=18, key=0xDA72573E)` and `Unencrypted blobs discovered: 16`. That is 12 `.datNN` lines and 4 `TEXT` lines, whose offset, `decomp`, chunk, `objs`/`items` and `u8_types` values match the §3 table.
- `--detail` prints `build_tag=0x045A88EA` on all 12 `.dat` lines, and `u32_types=276` for `game_common`.
- `Total objects : 241,999`, `aud*Sound (tid 1..48) : 227,897 (94.2%) across 46 active type_ids`, `Aux objects (tid 49+ ) : 14,102 (5.8%) across 24 active type_ids`.
- The type rows match the §Field-semantics table.
- `--detail` also prints `type_ids 1..48 with 0 instances: [43, 47]`, `auxiliary type_id range: 49..77`, and `bytes +1..+4 == AA AA AA AA: 13,726 / 14,102`.

**V5. UI texture database sizes**
```powershell
Get-Item d:\Games\GTA6\data\ttdb\ui\platform.ttpf, d:\Games\GTA6\data\ttdb\ui\ttdb_ui.ttpf | Select-Object Name, Length
```
Observed output: `platform.ttpf 222976` and `ttdb_ui.ttpf 845115648`.

**V6. Streaming reader**
```powershell
python -B -m unittest tests.test_ui_audio_meta
```
This checks on synthetic data that `ChunkedFile.find`/slicing equal `bytes` across window borders (window sizes 1 B … 1 MiB). It also checks that the streaming RPF9/zlib/PSIN helpers return the same results as `script_inspect`'s whole-buffer functions. On the real archives, the T026 tool's output for the V1 to V4 commands without `--detail` was byte-identical to the previous whole-file version (see `coord/handoffs/T026.md`).

---

## Open questions

- **`.dat` tail tables:** what are `t1`/`t2` (e.g. `sounds_common` `t1=7,772`, `t2=250,748`) and the trailing patch tables? Earlier notes put `Table[0]` @ `0xB3AAD7` with `51,813` offsets into `type_id 12` records. A parser for these would confirm `type_id 12 = audSimpleSound`.
- **`type_id` → class mapping:** map `type_id 1..48` to the 48 non-base `aud*Sound` names. The `.rdata` order (from `audDynamicEntitySound` at `0x06784000`) is not obviously the ID order.
- **The 376 auxiliary records without `AA AA AA AA` at `+1..+4`:** which `type_id`s are they, and is the `0xAAAAAAAA` header conditional?
- **The 2 audio RPF9 entries not seen as blobs:** confirm the tightly packed `speechscanner_common` hypothesis by reading the Nested #0 TOC.
- **Nested #41 composition:** 993 zeroed-RSC slots, 375 `PSIN` and 5 `RBF0` streams, against 1,247 TOC entries. What are the rest (2,541 non-magic zlib streams, mostly continuation chunks)?
- **The 108 unresolved script-graph roots** (`0xB0399A69`, `0xD72178E2`, `0x01FF9FAD`, …): find their names and what they are.
- **GFx ↔ `.ytd`:** check the 1:1 mapping for every `_I<hex>.dds` reference.
