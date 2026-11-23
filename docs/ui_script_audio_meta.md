# RAGE 9 (GTA VI) UI (`ScaleformStore` / `fwui` / `ui/loose`), Script Graph & Audio Metadata (`aud*Sound`)

Empirical binary format and cross-archive metadata specification for GTA VI (Xbox Series X|S / Scarlett / RAGE 9) across `data.rpf`, `common.rpf`, `textures.rpf`, `script.rpf`, `pack/story000/story000_script.rpf`, `audio.rpf`, and read-only `.rdata` string tables from `game_scarlett_master.exe`.

> **Companion CLI tool:** [`tools/ui_audio_meta_inspect.py`](../tools/ui_audio_meta_inspect.py) (`ui-scan`, `scaleform-scan`, `script-graph`, `audio-meta`)
> **Scope:** Strictly read-only asset formats, UI/script/audio metadata, and hash resolution research. Zero DRM/encryption key extraction, zero disassembly, and zero bulk game text dumps.

---

## 1. UI Architecture: `ScaleformStore` (GFx v42), `fwui` (`RBF0`), & `platform:/data/ui/loose`

### 1.1 Executable `.rdata` UI & Scaleform Inventory

Static `.rdata` inspection of `game_scarlett_master.exe` identifies **9 explicit `platform:/data/ui/loose/*` paths** and **31 Scaleform / GFx / SWF identifiers**:

- **`platform:/data/ui/loose/*` (9 paths):**
  - `platform:/data/ui/loose/feeds/uiFeedConditions`
  - `platform:/data/ui/loose/helpDataset_core`
  - `platform:/data/ui/loose/main_colortable`
  - `platform:/data/ui/loose/map/data/fog_data`
  - `platform:/data/ui/loose/map/data/fwuiAreaBlipStyle`
  - `platform:/data/ui/loose/map/data/gps`
  - `platform:/data/ui/loose/map/data/map_buildings`
  - `platform:/data/ui/loose/map/data/map_interiors_attr`
  - `platform:/data/ui/loose/uiConditionStore`
- **Scaleform / GFx middleware:** `ScaleformStore`, `Scaleform::Render::DrawableImage`, `font_lib_efigs.swf`, `gamepad_icons.gfx`, `gfxfontlib.swf`, `scaleform.gfx.Extensions.*`, and **16 `scaleform_shaders_*.fx`** (`scaleform_shaders_base*.fx`, `scaleform_shaders_Blip.fx`, `scaleform_shaders_DisplacementMap.fx`, `scaleform_shaders_blurs.fx`, `scaleform_shaders_cmatrix.fx`, `scaleform_shaders_depth_based.fx`, `scaleform_shaders_liverenderer.fx`, `scaleform_shaders_mask_clear.fx`, `scaleform_shaders_shadows.fx`, `scaleform_shaders_swatch.fx`), all corroborated in `common.rpf` (`@ 0x0064F1C0`) alongside **5 minimap shader entries** (`minimap.fx`, `minimap.sps`, `minimap_hd_buildings.fx`, `minimap_interior.fx`, `minimap_interior.sps`).
- **UI Texture Databases & Dictionaries:**
  - `d:\Games\GTA6\data\ttdb\ui\platform.ttpf` (`222,976 B`) and `ttdb_ui.ttpf` (`845,115,648 B` / `805.97 MB`) — Scarlett DirectStorage/BCPack UI texture databases.
  - `textures.rpf` Nested #2 (`@ 0x00227000`, `9` entries): `cheatcode_overlays_*` (`ultrawide`, `tv_overlay`, `tv_alpha`, `square`, `rewind`, `fisheye`).
  - `textures.rpf` Nested #15 (`@ 0x09E29000`, `3` entries): `area_rect`, `area_oval`, `blank_white` (backing `fwuiAreaBlipStyle`).

### 1.2 `ScaleformStore` Containers (`data.rpf` Nested #30–#36)

All Scaleform movies in `data.rpf` are stored **unencrypted** (64 KB-chunked zlib) as **Scaleform GFx v42 (`GFX\x2A`, SWF/GFx version `42`)**, paired with **companion RSC8 `.ytd` texture dictionaries** (`4 KB`-aligned `16`-byte zeroed RSC placeholder + zlib). Texture references inside each `GFX\x2A` movie (`<movie>_I<hex>.dds`, e.g., `loading_screen_00_I4.dds`, `analog_instruments_I1.dds`, `drone_overlay_I1.dds`) map 1-to-1 to lowercase texture entries in the companion `.ytd` (`loading_screen_00_i4`, `analog_instruments_i1`, `drone_overlay_i1`).

| Nested # | Offset Range | Size | RPF9 Entries | Key ID | Category | GFx v42 Movies | Declared GFx Size | Companion `.ytd` | Representative Assets |
| :---: | :--- | ---: | ---: | :---: | :--- | ---: | ---: | ---: | :--- |
| **#30** | `0x0A3FC000..0x0A3FE000` | `0.01 MB` | `1` | `0xDA72573E` | `decorations` | `1` | `2,688 B` | `0` | `decorations_square_Main` |
| **#31** | `0x0A3FE000..0x0B89C000` | `20.62 MB` | `6` | `0xDA72573E` | `fontlib` | `6` | `24.36 MB` | `0` | `gfxfontlib_{chinese_simplified, chinese_traditional, efigs, japanese, jefigs, korean}` (`noto_sans_sc_bold`, `futura_book`, `gta_art_deco_currency_condensed_bold`) |
| **#32** | `0x0B89C000..0x0B9AC000` | `1.06 MB` | `8` | `0xD98004D5` | `general` | `5` | `1.36 MB` | `3` | `controller_test`, `decoration_text`, `drone_overlay`, `minimap`, `phone` (`1.38 MB`) |
| **#33** | `0x0B9AC000..0x11757000` | `93.67 MB` | `76` | `0xD98004D5` | `loading_screens` | `38` | `0.96 MB` | `38` | `loading_screen_00`..`37` (exact 1:1 `.gfx` + `.ytd` pairs) |
| **#34** | `0x11757000..0x11811000` | `0.73 MB` | `7` | `0xD98004D5` | `platform_xbsx` | `4` | `1.85 MB` | `3` | `generic_movie`, `hud` (`824.9 KB`), `input_icons`, `map_scripted_movie` (`777.1 KB`) |
| **#35** | `0x11811000..0x11B13000` | `3.01 MB` | `4` | `0xD98004D5` | `startup` | `2` | `0.22 MB` | `2` | `blip`, `credits` |
| **#36** | `0x11B13000..0x11D10000` | `1.99 MB` | `60` | `0xD98004D5` | `vehicle_instruments` | `31` | `0.55 MB` | `29` | `analog_instruments`, `default_instruments`, `generic_instruments`, `vit_aircraft_set_*` |
| **Total** | — | **`121.09 MB`** | **`162`** | — | — | **`87`** | **`29.32 MB`** | **`75`** | All `87/87` use `GFX\x2A` (GFx v42) |

### 1.3 `fwui` Scene Graph (`RBF0`) & `ui/loose` Configs (`data.rpf` Nested #27, #28, #37, #41)

RAGE 9 pairs Scaleform GFx with a declarative **`fwui` UI framework** serialized as unencrypted **`RBF0`** (RAGE Binary Format v0) and **`PSIN`** PSOs inside `data.rpf`:

1. **Nested #27 (`0x09E95000..0x09EF1000`, `125` entries):** `125` `RBF0` `CMovieSubtitleContainer` files (`PROMO_TIME`, `PROMO_ALMA`, `AD_BCK_PZZ`, etc.).
2. **Nested #28 (`0x09EF1000..0x09EF3000`, `1` entry):** `1` `RBF0` `uiSettingsGamepadControlsData` (`STANDARD_LAYOUT`, etc.).
3. **Nested #37 (`0x11D10000..0x120D7000`, `3.78 MB`, `1,168` entries):** **`1,132` `RBF0` `fwui` definitions** across **13 root classes**:

| `RBF0` Root Class (`data.rpf` Nested #37) | Count | Role |
| :--- | ---: | :--- |
| `rage__fwuiPrefab` | `603` | Reusable UI widget/control prefabs (`rage__fwuiStackPanel`, `rage__GridChildParams`, etc.) |
| `rage__fwuiAnimationNodeGraph` | `190` | UI transition/tween animation graphs |
| `UIScreen` | `136` | Top-level screen definitions |
| `UIMovieView` | `65` | Scaleform movie view bindings |
| `rage__fwuiFlowBlock` | `61` | Menu/screen state-machine flow blocks (e.g., `activity_launcher_menu`) |
| `uiFeedbackContext` | `28` | Haptic/audio/visual UI feedback contexts |
| `rage__fwuiSubscreenPrefab` | `14` | Nested subscreen prefabs |
| `rage__fwuiCoreControlPrefab` | `11` | Core UI control prefabs |
| `rage__fwuiPanel` / `rage__fwuiGrid` / `rage__fwuiCanvas` | `8` / `6` / `1` | Layout containers |
| `uiProgressDataset` / `uiSafezone` | `5` / `4` | Progress datasets and safezone layouts |

4. **Nested #41 (`0x1A279000..0x1CB3C870`, `40.76 MB`, `1,247` entries — `993` `0DRP` + `332` `PSIN` + `RBF0`):**
   Contains a contiguous **`ui/loose` region (`0x1C270000..0x1C370000`)** with **`3` UI `RBF0`s** and **`19` `PSIN` PSOs**:
   - `@ 0x1C29C000` (`RBF0`, `15,432 B`): `InputContextStyleStore` (`FRONTEND_CORE`, `Styles`, `Actions`).
   - `@ 0x1C2E0000` (`RBF0`, `2,408 B`): `rage__fwuiGpsDefs` (`renderFreq`, `landCheckFreq`, `laneCheckFreq`, `waterCheckFreq`) → **`platform:/data/ui/loose/map/data/gps`**.
   - `@ 0x1C2E3000` (`PSIN`, root `0xD57DDD01`, `137` strings): world map grid cells (`n09w04`, `n09w03`, `n08w06`, `n08w05`, `n08w04`, `n08w03`, …) — map fog/building grid metadata.
   - `@ 0x1C2FB000` (`PSIN`, root `0x5927CCB8`, `20` structs, `7` strings): 3D minimap layer definitions (`minimap`, `3d01_water_std`, `3d01_terrain_std`, `3d01_routes_std`, `3d01_buildings_std`, `3d01_buildings_ind`).
   - `@ 0x1C32A000` & `@ 0x1C32E000` (`PSIN`, shared root `0xB1F683FC`): Scaleform movie manifests (`minimap`, `hud`, `phone` and `blip`, `input_icons`, `generic_movie`, `map_scripted_movie`).
   - `@ 0x1C33E000` (`RBF0`, `18,317 B`): `rage__SafeframeConfig` (`rage__SafeframeProfile`, `DISPLAY_LAYOUT_DEFAULT`).

---

## 2. Script Binary Object Graph (`script.rpf`) & Script PSOs Hash Resolution

Using `tools/hash_resolver.py` (including `game_scarlett_master.exe` `.rdata` harvesting: `242,795` unique strings in `--fast` mode):

### 2.1 `script.rpf` Nested #0 (`@ 0x00053000`, `2,702,384 B`) — Strict 483-Tree Vehicle/Rig Forest

Reassembling all `42 × 64 KB` zlib chunks (`30,683` objects) and validating every `0x71717171`-tagged internal pointer reveals:

- **Strict mathematical forest:** All **`30,200 / 30,200` (`100.0%`)** `0x71717171` pointers resolve to `target_object_base + 8` (`0` dangling edges). Exactly **`483`** objects have `in_degree == 0`, matching the exact **`483`** top-level named entries (`30,683 - 30,200 = 483`), proving every non-root object has `in_degree == 1`.
- **Vehicle model & ped-bone resolution:**
  - **`280 / 375` (`74.7%`)** of the `flags=0xFFFF0000, type=0xC48AB516` roots resolve directly to **GTA VI vehicle model names** (`Sedna`, `Airgator`, `airbus`, `airmule`, `airtug`, `akane`, `vigero3`, `coquette`, `seashark`, `dodo`, `mammatus`, `vivanite`, `stanier55`, `primo`, `verus`, `Trailersmoker`, etc.).
  - The remaining `108` roots (`flags=0x00000000..0x00080000`, led by `0xB0399A69` × `44`, `0xD72178E2` × `23`, `0x01FF9FAD` × `11`) represent auxiliary/shared graph configurations.
  - Child `atArray` (`type_tag = 0x14`) keys resolve to **ped skeleton bone identifiers** (`SKEL_L_CALF`, `SKEL_R_CALF`, `SKEL_L_FOOT`, `SKEL_R_FOOT`, `SKEL_L_HAND`, `SKEL_R_HAND`, `SKEL_NECK2`, `SKEL_SPINE1`, `SKEL_SPINE3`, `SKEL_SPINE5`), confirming the 2.70 MB blob is a **vehicle/ped rig & interaction script metadata graph**.

### 2.2 Script PSOs (`3,321` Files Total)

| Archive / Nested RPF9 | PSO Count | Root `LSCH` | Sampled Schema Hashes (`Structs` / `Members` / `Enums` / `EnumVals`) | Resolved Identifiers (via `hash_resolver.py` + `.rdata`) |
| :--- | ---: | :---: | :--- | :--- |
| `script.rpf` Nested #1 | `1,012` | `0xDE396FE2` | `0/4` / **`6/20`** / `0/1` / `0/6` | Members: `Z`, `attributes`, `childIndex`, `contentType`, `name`, `parentIndex` |
| `story000_script.rpf` Nested #2 | `2,309` | `0xF4FC446B` | `0/71` / **`30/184`** / `0/15` / **`25/113`** | Members: `Animation`, `Config`, `Name`, `Offset`, `ScenarioType`, `State`, `Vehicle`, `Version`, …; EnumVals: `Attack`, `BASE`, `DEFAULT`, `Door`, `None`, `OFF`, `OPEN`, `True`, … |

> Note: `0/4` and `0/71` struct-name resolutions confirm compile-time `parStructure` name stripping in `master` builds (consistent with [`executable_scarlett.md`](executable_scarlett.md)).

---

## 3. Audio Metadata (`audio.rpf` Nested #0) & `aud*Sound` Class Cross-Link

### 3.1 Executable `.rdata` Audio Inventory

`game_scarlett_master.exe` `.rdata` preserves:
- **12 audio metadata paths:** `common:/data/audio/speechevents.meta` plus 11 `metadataPaths_*` identifiers (`Categories`, `Curves`, `DynamicMixer`, `GameObjects`, `Music`, `OptimizedSynth`, `Sounds`, `Speech2`, `SpeechAnimal`, `SpeechSFX`, `SpeechScanner`).
- **49 `aud*Sound` class names** in a single contiguous `.rdata` block (`RVA 0x06784000..0x067843E2`): **1 abstract base class (`audSound`) + 48 concrete `aud*Sound` node classes**.

### 3.2 `audio.rpf` Nested #0 (`0x00002000..0x01294000`, `18.57 MB`, `key = 0xDA72573E`)

Nested #0 stores **16 4 KB-aligned unencrypted blobs** (**4 plaintext manifests** + **12 binary RAGE 9 `.dat` containers**, plus 2 tightly 16B-packed small entries accounting for all `18` RPF9 entries). Every binary `.dat` shares a universal 12-byte header:
- `+0x00`: `uint32 version` (e.g., `166` = `.dat166` for `sounds_common`, `581` = `.dat581` for `game_common`)
- `+0x04`: `uint32 data_size` (byte length of record payload region `[0x08 .. 0x08 + data_size)`)
- `+0x08`: `uint32 build_tag` = **`0x045A88EA`** (identical across all 12 binary `.dat` files)
- At `pos = 8 + data_size`: `[uint32 t1_size][t1_bytes][uint32 t2_size][t2_bytes][uint32 object_count][object_count × (uint32 name_hash, uint32 data_offset)]` (sorted by hash byte 0 `0x00..0xFF`), followed by runtime patch/reference offset tables.

| Offset | Logical Asset | Format | Decompressed Size | Chunks | Objects / Items | Distinct `u8` Types | Notes |
| :--- | :--- | :---: | ---: | :---: | ---: | ---: | :--- |
| `0x00005000` | `audioconfig` | `.dat26` (`0x01A`) | `17,964 B` | `1z` | `238` | `3` | Matches `238` wave-slot names @ `0x00007000` |
| `0x00007000` | `waveslots_list` | `TEXT` (NUL) | `5,242 B` | `1z` | `238` | — | `AMB_STREAM_ANIMAL_01`, … |
| `0x00008000` | `audioconfig_common` | `.dat26` (`0x01A`) | `399,540 B` | `7z` | `4,543` | `24` | Matches `4,543` keys @ `0x0002E000`; refs `audio:/config/waveslots2.xml`, `rpf.xml` |
| `0x0002E000` | `audioconfig_keys` | `TEXT` (NUL) | `195,439 B` | `3z` | `4,543` | — | `driverSettings_WaveRootPath`, … |
| `0x00035000` | `categories_common` | `.dat41` (`0x029`) | `17,412 B` | `1z` | `168` | `1` | `BaseCommon:categories_common:Categories` |
| `0x00036000` | `basecommon_manifest` | `TEXT` (CRLF) | `522 B` | `1z` | `14` | — | Declares all 14 `BaseCommon`/`Base`/`Speech*`/`OptimisedCommon` banks |
| `0x00037000` | `curves_common` | `.dat25` (`0x019`) | `521,572 B` | `8z` | `6,471` | `13` | `BaseCommon:curves_common:Curves` |
| `0x00060000` | `dynamix_common` | `.dat61` (`0x03D`) | `895,898 B` | `14z` | `4,920` | `32` | `BaseCommon:dynamix_common:DynamicMixer` |
| `0x00098000` | `game_common` | `.dat581` (`0x245`) | `19,947,076 B` | `305z` | `115,183` | `225` | **`GameObjects`** (`276` distinct `u32` types; includes `SpeechContext` `0x11`) |
| `0x0074E000` | `music_common` | `.dat86` (`0x056`) | `11,030,779 B` | `169z` | `86,715` | `132` | `BaseCommon:music_common:Music` |
| `0x00AAB000` | `optamp_common` | `.dat20` (`0x014`) | `1,136,793 B` | `18z` | `3,016` | `4` | `OptimisedCommon:optamp_common:ModularSynth` |
| `0x00B01000` | `audio_packs` | `TEXT` (CRLF) | `3,169 B` | `1z` | `102` | — | Plaintext list of 102 audio packs (`core.ambience.*`, `Core.Speech.*`, …) |
| **`0x00B02000`** | **`sounds_common`** | **`.dat166` (`0x0A6`)** | **`15,574,463 B`** | **`235z+3r`** | **`241,999`** | **`70`** | **`BaseCommon:sounds_common:Sounds`** (contains **3 consecutive raw 64 KB chunks** at chunk 147) |
| `0x01089000` | `speech2_common` | `.dat18` (`0x012`) | `3,275,304 B` | `50z` | `25,214` | `221` | `BaseCommon:speech2_common:Speech` |
| `0x011E3000` | `speechanimal_common` | `.dat18` (`0x012`) | `71 B` | `1z` | `2` | `2` | Tightly packed with 71 B `speechscanner_common` |
| `0x011E4000` | `speechsfx_common` | `.dat18` (`0x012`) | `1,318,786 B` | `21z` | `33,217` | `226` | `SpeechSFXCommon:speechsfx_common:Speech` |

> **Correction / Refinement over earlier notes:** Alphabetical ordering and `type_id` cardinality prove that `@ 0x00098000` (`.dat581`, `276` `u32` types) is **`game_common` (`GameObjects`)** (where `0x11` is `SpeechContext`), whereas **`@ 0x00B02000` (`.dat166`, `241,999` objects)** is the true **`sounds_common` (`Sounds`)** container.

### 3.3 `sounds_common` (`.dat166`) Binary Record Layout & `aud*Sound` Type-ID Partition

Parsing all **`241,999`** object records in `sounds_common` (`@ 0x00B02000`) reveals a clean two-tier partition on byte `+0` (`uint8 type_id`) that directly mirrors the **48 concrete `aud*Sound` classes** in `game_scarlett_master.exe`:

1. **`type_id 1..48` (`0x01..0x30`) — Concrete `aud*Sound` Classes (`227,897` instances / `94.2%`, `46` active IDs; only `43` and `47` have 0 instances):**
   - Byte `+0`: `uint8 type_id` (`1..48`).
   - Byte `+1`: `uint8 flags` — RAGE's sparse optional-field header bitmask (omitting default Volume/Pitch/Pan/Category/Rolloff fields when bit is 0).
   - Tail patch table `Table[0]` (`@ 0xB3AAD7`, `51,813` `uint32` offsets) points directly to wave-reference fields (`+1` inside `type_id = 12` records, `41,278` instances, `min = 13 B`, confirming **`type_id = 12` (`0x0C`) = `audSimpleSound`**).
2. **`type_id 49..77` (`0x31..0x4D`) — Auxiliary Sound Metadata Objects (`14,102` instances / `5.8%`, `24` active IDs):**
   - Byte `+0`: `uint8 type_id` (`49..77`).
   - Bytes `+1..+4`: constant **`0xAAAAAAAA`** (`audMetadataObject` base header instead of the `audSound` sparse bitmask), led by `type_id = 49` (`0x31`, `5,590` instances, `avg 106.0 B`, `max 3,451 B` — `SoundSet` container).

| Tier | `type_id` | Count | Min Size | Avg Size | Max Size | Header Fingerprint |
| :--- | :---: | ---: | ---: | ---: | ---: | :--- |
| `aud*Sound` | `6` (`0x06`) | `89,092` | `14 B` | `21.5 B` | `88 B` | `06 <flags> ...` (most common wrapper/env sound) |
| `aud*Sound` | `12` (`0x0C`) | `41,278` | `13 B` | `16.4 B` | `46 B` | `0C 00 <wave_ref>` (**`audSimpleSound`**, patched by `Table[0]`) |
| `aud*Sound` | `14` (`0x0E`) | `15,542` | `3 B` | `16.6 B` | `72 B` | `0E <flags> ...` |
| `aud*Sound` | `30` (`0x1E`) | `13,727` | `8 B` | `172.2 B` | `795 B` | `1E <flags> ...` (large variable-length container sound) |
| `aud*Sound` | `27` (`0x1B`) | `11,516` | `12 B` | `44.4 B` | `212 B` | `1B <flags> ...` |
| `aud*Sound` | `16` (`0x10`) | `9,093` | `29 B` | `32.1 B` | `39 B` | `10 <flags> ...` |
| `aud*Sound` | `2` (`0x02`) | `5,026` | `79 B` | `86.9 B` | `127 B` | `02 <flags> ...` |
| `aud*Sound` | `15` (`0x0F`) | `4,736` | `10 B` | `54.7 B` | `533 B` | `0F <flags> ...` |
| Auxiliary | `49` (`0x31`) | `5,590` | `7 B` | `106.0 B` | `3,451 B` | `31 AA AA AA AA ...` (`SoundSet` / hash list) |
| Auxiliary | `54` (`0x36`) | `2,557` | `28 B` | `28.0 B` | `28 B` | `36 AA AA AA AA ...` (fixed 28 B metadata struct) |
| Auxiliary | `57` (`0x39`) | `2,171` | `88 B` | `88.3 B` | `168 B` | `39 AA AA AA AA ...` |

---

## 4. Verified CLI Usage (`tools/ui_audio_meta_inspect.py`)

```powershell
# 1. Scan UI/fwui RBF0s, ui/loose configs, Scaleform/minimap shaders, and exe .rdata UI refs
python -B tools/ui_audio_meta_inspect.py ui-scan d:\Games\GTA6\data.rpf --common-rpf d:\Games\GTA6\common.rpf --textures-rpf d:\Games\GTA6\textures.rpf --exe d:\Games\GTA6\game_scarlett_master.exe

# 2. Scan all 87 ScaleformStore GFx v42 movies & 75 companion RSC8 YTDs in data.rpf Nested #30-#36
python -B tools/ui_audio_meta_inspect.py scaleform-scan d:\Games\GTA6\data.rpf --limit 6

# 3. Verify 483-tree script object graph & resolve hashes across script.rpf + story000_script.rpf PSOs
python -B tools/ui_audio_meta_inspect.py script-graph d:\Games\GTA6\script.rpf --story-rpf d:\Games\GTA6\pack\story000\story000_script.rpf --game-dir d:\Games\GTA6 --sample-psos 200 --fast

# 4. Inspect all 16 audio.rpf Nested #0 blobs, sounds_common (.dat166) type_ids, and 49 aud*Sound classes
python -B tools/ui_audio_meta_inspect.py audio-meta d:\Games\GTA6\audio.rpf --exe d:\Games\GTA6\game_scarlett_master.exe --top-types 15
```
