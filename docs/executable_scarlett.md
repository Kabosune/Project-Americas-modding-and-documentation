# GTA VI Xbox Series X|S Executable (`game_scarlett_master.exe`)

## Overview

Static PE32+ metadata, build toolchain provenance, Scarlett hardware/middleware import cross-references, RTTI/stripping analysis, and RAGE 9 subsystem inventory from the unpacked Xbox Series X|S (`Scarlett`) executable `game_scarlett_master.exe`.

> **Tools:** [`tools/exe_inspect.py`](../tools/exe_inspect.py) (`summary`, `imports`, `rtti`, `subsystems`, `harvest-strings`), [`tools/exe_addrmap.py`](../tools/exe_addrmap.py) (`functions`, `strings`, `rtti`, `xref`, `stores`), [`tools/doc_verify_exe.py`](../tools/doc_verify_exe.py) (`pe`, `rtti`, `utf16`, `strings`, `pso-names`: derived figures for this doc).
> **Scope:** Read-only PE metadata, compiler provenance, hardware API bindings, and engine subsystem strings only. No DRM/encryption keys, disassembly, or copyrighted binary dumps are included.

Headline figures (all from §6 Verification): 120,181,760-byte (114.61 MiB) PE32+ image with 10 sections; `299,257` `.pdata` function entries; 68 import DLLs / 587 imports; built with `clang.19.1.7_rsg-llvm` (`RSG-LLVM 0.0.105`) against April 2026 GRDK/GXDK Update 5; 209 MSVC TypeDescriptor names, none in a `rage` namespace; 43 streaming-store names (36 + 7 tail-merged); 49 `aud*Sound` classes.

Layout is §1. §2–§5 are field semantics (toolchain, imports, RTTI/stripping, subsystem strings). Sizes in MiB are bytes / 2^20 (the tools print them as "MB").

### Changes in T067 (what changed and why)

| Old text | New text | Why |
| :--- | :--- | :--- |
| `amd_fidelityfx_loader_xbox.dll`: "AMD FidelityFX Super Resolution (FSR) upscaling". | The upscaler the loader names is **FSR 4**: `amd_fidelityfx_upscaler_xbox.dll` (file version 3.1.5.0) has the internal name `amd_fidelityfx_upscaler_xbox_fsr4_full_720p1080p_input_sanitize_scarlett_opt2.dll` and the strings `4.1.1` and `FSR4-i8`. The exe imports only the loader; the upscaler's file name is not in the exe. | §6.7; details in [platform_metadata.md](platform_metadata.md). |
| (none) | §1 now lists the SHA-256, the TLS callbacks, `GuardFlags`, and that the exe has no Authenticode directory, resources or version info. | §6.7 (`platform_meta.py pe`). |
| (none) | Absent strings: no `PLAYER_PED_ID`, `scrThread`, `scrProgram`, `NativeRegistration`, `.ysc`, `ttdb`, `nointro`, `commandline.txt`, `update:/` or `XCurl.dll`. `zscript` is present (`.rdata 0x06779E0E`). | §6.7 (`platform_meta.py strings`). |

---

## 1. Layout: PE32+ Header & Section Table

| Property | Value |
| :--- | :--- |
| **Filename** | `game_scarlett_master.exe` |
| **File Size** | `120,181,760` bytes (`114.61 MiB`) |
| **Architecture** | Machine `0x8664` (x86-64), optional-header magic `0x20B` (PE32+) |
| **Linker version (optional header)** | `14.0` |
| **Build Timestamp (UTC)** | `2026-11-13T21:40:36+00:00` (`0x6AF783D4`) |
| **ImageBase** | `0x140000000` |
| **EntryPoint RVA** | `0x056A1EC8` (inside `.text`) |
| **SizeOfImage** | `0x0B06D000` (`176.43 MiB` virtual) |
| **`.pdata` Exception Entries** | **`299,257`** (`3,591,084` B / 12; `3.42 MiB`). 515 of them are chained (`UNW_FLAG_CHAININFO`), 298,742 primary |
| **Import Table** | `68` DLLs (`587` total imports) |
| **Export Table** | `1` export: `__XMemAllocationHooks__` |
| **SHA-256** | `e95020b2fa4a721db3df59fdecf75621730ac559d8835252f6c3b658d5a08993` |
| **TLS callbacks** | 2, at RVAs `0x055DD4F4` and `0x055E2EBC` |
| **LoadConfig** | size `0x138`, `GuardFlags = 0x0` (no Control Flow Guard flags) |
| **Other optional-header fields** | `DllCharacteristics 0x8160`, Subsystem 2, `CheckSum 0x072AA97F`; no Authenticode (Security) directory, no resources, no `VS_VERSIONINFO` |

### Section Table (10 Sections)

| # | Name | Virtual Addr | Virtual Size | Raw Offset | Raw Size | Flags | Purpose |
| :-: | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 0 | `.text` | `0x00001000` | `0x05F3F966` (95.25 MiB) | `0x00000400` | `0x05F3FA00` | `0x60000020` | Executable code (holds the entry point) |
| 1 | `.rdata` | `0x05F41000` | `0x008A0C0C` (8.63 MiB) | `0x05F3FE00` | `0x008A0E00` | `0x40000040` | Read-only data and strings; holds the Export, Import, IAT, Debug, TLS-directory and LoadConfig data directories |
| 2 | `.data` | `0x067E2000` | `0x043EC398` (67.92 MiB) | `0x067E0C00` | `0x00622E00` | `0xC0000040` | Initialized globals + zero-init tail (VirtualSize − RawSize = `64,787,864` B, 61.79 MiB) |
| 3 | `.pdata` | `0x0ABCF000` | `0x0036CBAC` (3.42 MiB) | `0x06E03A00` | `0x0036CC00` | `0x40000040` | Exception directory: x64 `RUNTIME_FUNCTION` table (`299,257` entries) |
| 4 | `.retplne` | `0x0AF3C000` | `0x000000E4` | `0x07170600` | `0x00000200` | `0x00000000` | **Hypothesis:** retpoline metadata (by section name; LLVM convention) |
| 5 | `.tls` | `0x0AF3D000` | `0x00001481` | `0x07170800` | `0x00001600` | `0xC0000040` | **Hypothesis:** thread-local storage template (by name; the TLS *directory* itself is in `.rdata`) |
| 6 | `.voltbl` | `0x0AF3F000` | `0x00000724` | `0x07171E00` | `0x00000800` | `0x00000000` | **Hypothesis:** volatile-metadata table (by section name; MSVC convention) |
| 7 | `.xbld` | `0x0AF40000` | `0x000006B9` (1,721 B) | `0x07172600` | `0x00000800` | `0xC0000040` | GRDK/GXDK + RSG-LLVM build stamps (April 2025 and April 2026 editions, §2) |
| 8 | `.reloc` | `0x0AF41000` | `0x0012A350` (1.16 MiB) | `0x07172E00` | `0x0012A400` | `0x42000040` | Base relocations (BaseReloc directory) |
| 9 | `.xbld` | `0x0B06C000` | `0x000000DC` (220 B) | `0x0729D200` | `0x00000200` | `0xC2000040` | October 2025 GRDK stamp with `mscver=192930159.0` (§2) |

---

## 2. Build Toolchain & Provenance (`RSDS` PDB + `.xbld`)

### CodeView Debug Directory (`RSDS`)
- **PDB Path:** `X:/americas/src/sub_story/game/vs_project/Gaming.Xbox.Scarlett.x64/Build/master/game_scarlett_master.pdb`
- **Linker signature:** GUID bytes 8..15 read as ASCII `LLD PDB.` (`Age = 1`). This marker is consistent with linking by **LLVM LLD** (`lld-link`).
- **Path components:** `americas/src/sub_story`, platform `Gaming.Xbox.Scarlett.x64`, configuration `master`. **Hypothesis:** `sub_story` is a source branch/sub-project name; the path alone does not say.

### `.xbld` Compiler & GDK Stamps
The two `.xbld` sections are NUL-separated `_xbld_edition_*` key/value strings. `.xbld` #1 (1,721 B) carries 5 editions; `.xbld` #2 (220 B) carries 1:

| SDK Edition (`_xbld_edition_name`) | `.xbld` | Product Build | SDK Type | Compiler (`_xbld_edition_mscver`) |
| :--- | :-: | :--- | :--- | :--- |
| **April 2026 GRDK Update 5** + **April 2026 GXDK Update 5** | #1 | `10.0.26100.7901` | `260405` | `clang.19.1.7_rsg-llvm (RSG-LLVM 0.0.105  fe0093d9cc5ad9d4f845af1c49b06dda2fb8ce61)`; GXDK entry also has `clientbldtype=profile` |
| **April 2026 GRDK Update 1** | #1 | `10.0.26100.7839` | `260401` | `clang.19.1.7_rsg-llvm (RSG-LLVM 0.0.105  fe0093d9cc5ad9d4f845af1c49b06dda2fb8ce61)` |
| **April 2025 GRDK Update 2** + **April 2025 GXDK Update 2** | #1 | `10.0.26100.4061` | `250402` | `clang.19.1.7_rsg-llvm (RSG-LLVM 0.0.55  38d77e1a105689927299505b962d32afb4119980)` |
| **October 2025 GRDK** | #2 | `10.0.26100.6151` | `251000` | `192930159.0` |

**Hypothesis:** `192930159.0` is an MSVC compiler version (19.29.30159) and `.xbld` #2 comes from a statically linked MSVC-built GDK library. Which edition the title "targets" is also not stated in the image; the newest stamp is April 2026 Update 5.

---

## 3. Scarlett Hardware & Middleware Imports (Asset Format Cross-Reference)

Import counts and names come from `exe_inspect.py imports` (§6.3). The "Corroborated Asset Research" column points to other docs; their figures (for example the 515 Bink videos) are verified there, not here.

| Imported DLL | Count | Key Imported APIs | Corroborated Asset Research |
| :--- | :-: | :--- | :--- |
| **`XboxBvhBuilder.dll`** | 7 | C++-mangled members of class `XboxBvhBuilder`: constructor, destructor, `BuildRaytracingAccelerationStructureBatched2X`, `CopyRaytracingAccelerationStructure`, `GetRaytracingAccelerationStructurePrebuildInfo`, `RehydrateRaytracingAccelerationStructureBatched2X`, `Set64BitMortonCodes` | Pre-baked RDNA2 BLAS topology & rehydration in `core_bvh4.rpf` ([geometry_and_bounds.md](geometry_and_bounds.md)) |
| **`xg_xs.dll`** | 2 | `XGCreateTextureComputer`, `XGSuggestSwizzleMode` | Scarlett `ADDR_SW_4KB_S` / `ADDR_SW_64KB_S` texture tiling in `.ytd` & `.ttpf` ([rage9_resources_pso.md](rage9_resources_pso.md), [ttpf_rds5_etpf.md](ttpf_rds5_etpf.md)) |
| **`XCRDAPI.dll`** | 1 | `DStorageGetFactory` (+ string `fiDeviceDirectStorage` in `.rdata`) | DirectStorage hardware Zlib & **BCPack** decompression for `.ttpf` (`RDS5`) ([ttpf_rds5_etpf.md](ttpf_rds5_etpf.md)) |
| **`d3d12_xs.dll`** | 3 | `D3D12XboxCreateDevice`, `D3D12ConfigureVirtualMemoryX`, `D3D12SerializeVersionedRootSignature` | Direct3D 12.X Scarlett DXIL / Mesh Shaders ([shaders_sgd5.md](shaders_sgd5.md)) |
| **`amd_fidelityfx_loader_xbox.dll`** | 4 | `ffxCreateContext`, `ffxDispatch`, `ffxQuery`, `ffxDestroyContext` (+ string `FSRCreateMasks` in `.rdata`) | AMD FidelityFX loader v1.0.2.0, which loads the **FSR 4** upscaler `amd_fidelityfx_upscaler_xbox.dll` ([platform_metadata.md](platform_metadata.md)) |
| **`Bink2Scarlett.dll`** | 23 | `BinkOpenWithOptions`, `BinkDoFrameAsyncMulti`, `BinkRegisterFrameBuffers`, `BinkStartAsyncThread` | `movies.rpf` Bink 2 videos (515 per [audio_movies_scripts.md](audio_movies_scripts.md)) |
| **`chad.dll`**, **`xapu.dll`**, **`AcpHal.dll`** | 5 / 5 / 9 | `XDspSubmitCommand`, `XApuEnqueueCommand`, `AcpHalAllocateShapeContexts`, `ApuAlloc` | Xbox Scarlett Audio Coprocessor / Hardware DSP for `audio.rpf` Opus & XMA2 ([audio_movies_scripts.md](audio_movies_scripts.md)) |
| **`xmem.dll`** | 12 | `XMemAlloc`, `XMemAllocatePhysicalPages`, `XMemMapPhysicalPagesScatter`, `XMemTransferMemory` | Direct physical page & scatter-gather memory management |
| **`GameInput.dll`** | 1 | `Ordinal#1` (by ordinal, no name) | Controller input |
| **`libHttpClient.GDK.dll`** | 38 | `HCInitialize`, `HCHttpCall*` (33 names), `HCCleanupAsync`, `HCSettingsGetTraceLevel`, `HCTrace*`. No WebSocket imports. | `.rdata` host strings `%s-%s.ros.rockstargames.com`, `%s.scauth.rockstargames.com`, `cloud.rockstargames.com` |

---

## 4. RTTI Stripping & PSO Schema Hash Stripping

### MSVC RTTI
Scanning the whole 114.61 MiB file with the regex `\.\?A[VUW][^\x00]{2,200}@@` (MSVC `TypeDescriptor` names) yields **209 unique names, all inside `.data`**. 5 of the 209 hits stop short of the name's NUL terminator (4 names are longer than the 200-char window allows; 1 local-class name ends in `Z@` after its last `@@`), so `exe_inspect.py` reads each hit on to its NUL. Grouped by outermost scope, with a local class counted in its function's namespace (`exe_inspect.py rtti`):
- `std` — **114** (MSVC STL)
- `xbox` — **83** (GDK / XSAPI static libraries)
- `<global>` — **12**
- `rage` — **0**; the string `@rage@@` does not occur anywhere in the file

`exe_addrmap.py rtti` validates the structures: **204** TypeDescriptors, **94** valid CompleteObjectLocators (94 vtables with a COL), and **14,903** RIP-referenced vtable candidates in `.rdata` without a COL.

**Hypothesis:** RAGE 9 game code is compiled without RTTI (`-fno-rtti` under `RSG-LLVM`). The evidence is the 0 `rage` TypeDescriptors and the COL-less vtable candidates; the compiler flag itself is not recorded in the image.

### Compile-Time PSO Schema Name Stripping
- `.rdata` contains **45,426 unique ASCII strings** (`[\x20-\x7e]` runs, `>= 4` chars) and **63 UTF-16LE strings** (`>= 5` chars; 84 runs / 83 unique at `>= 4` chars). `exe_addrmap.py strings` counts differently (49,027 unique ASCII, 82 unique UTF-16LE) because its runs include `\t\r\n` and require 2-byte alignment; see [exe_address_map.md](exe_address_map.md).
- Hashing the 107,133 `.rdata` tokens from `exe_inspect.harvest_exe_identifiers` with 32-bit `atLiteralStringHash` and testing them against the first 50 PSIN PSOs in `data.rpf` resolves **0/80** unique struct-name hashes (69 of the 80 are `> 0x1000`) and **8/245** unique member-name hashes (244 `> 0x1000`): `Default`, `Event`, `Events`, `Layer`, `Map`, `Name`, `Network`, `Type`.
- **Hypothesis:** `master` builds strip `parStructure`, `parMember`, and `parEnum` plaintext names at compile time (for example under a `__FINAL` define) and keep only the 32-bit `atLiteralStringHash` constants. The 0/80 result fits this, but the define name is not in the image.
- `.rdata` still holds **runtime string tables** for streaming stores, audio sound classes, shader/render technique names, VFS mount paths, and Scaleform/UI identifiers. These remain useful for `tools/hash_resolver.py` (`--include-exe`).

---

## 5. RAGE 9 Subsystem Inventory (from `.rdata`)

### Streaming Stores (43 `*Store` names: 36 run starts + 7 tail-merged)
The run-start store names lie between `.rdata` RVAs `0x06782070` (`FacialIdentityStore`) and `0x067822F8` (`CoverMetaDataStore`), mixed with a few other strings. Counting them needs two corrections over a plain `^…Store$` regex (all figures from §6 Verification):
- **36 run-start store names.** The regex `^[A-Za-z0-9_]+Store$` over string-run starts matches **37** strings. One of them is `RemoveFromStore` (`0x0678220E`, 3 code references), which is not a store, so **36** remain.
- **7 tail-merged names.** The linker stores a name that is a suffix of a longer one inside that longer string (see [exe_address_map.md](exe_address_map.md) §2.7). Code references **7** such store names at an offset into a run start, e.g. `DrawableStore` = `BvhDrawableStore`+3. They are marked † below.
- **Total: 43** store names (36 + 7). `exe_inspect.py subsystems` prints the same 43 (§6.5). 42 have a RIP-referencing name function and 38 a direct caller; `fwdbStore` is the only one with no RIP reference (its suffix `wdbStore` has one). Per-store addresses and the name-based extension pairing (**Hypothesis:**, 0 of 35 links have address evidence) are in [exe_address_map.md](exe_address_map.md) §4.8.

| Subsystem | Streaming Stores | Count |
| :--- | :--- | ---: |
| **Raytracing BVH4** | `BvhDrawableStore`, `BvhDwdStore`, `BvhFragmentStore` | 3 |
| **Geometry (classic)** | `DrawableStore`† (`BvhDrawableStore`+3), `DwdStore`† (`BvhDwdStore`+3), `FragmentStore`† (`BvhFragmentStore`+3) | 3 |
| **Animation & Motion Matching** | `AnimStore`, `AnimSceneStore`, `AnimSceneDictionaryStore`, `AnimScriptDataStore`, `ClipStore`, `FrameFilterStore`, `JointLimitDictStore`, `MotionMatcherStore`, `PoseMatcherStore`, `RigStore`, `SecMotionStore`, `SecMotionAssetMapStore`, `MotionStore`† (`SecMotionStore`+3) | 13 |
| **Next-Gen Facial Engine** | `FacialIdentityStore`, `FacialTangentSpaceLutStore`, `LegacyFaceEngineSetupStore`, `FaceEngineSetupStore`† (`LegacyFaceEngineSetupStore`+6) | 4 |
| **GPU Compute Graphs** | `ComputeGraphStore`, `ComputeGraphConstantsStore`, `ComputeSchemeStore` | 3 |
| **World / Map / Textures / VFX** | `MapDataStore`, `MapTypesStore`, `TxdStore`, `HeightMapStore`, `ImageMaskStore`, `PtFxAssetStore`, `CoverMetaDataStore`, `KitMetaDataStore`, `TextMetaDataStore`, `MetaDataStore`† (`CoverMetaDataStore`+5) | 10 |
| **Script / UI / Core** | `ScriptStore`, `ScaleformStore`, `NetworkDefStore`, `ExternalAllocationsStore`, `fwDummyStore`, `fwdbStore`, `wdbStore`† (`fwdbStore`+1) | 7 |
| **Total** | 36 run starts + 7 tail-merged (†) | **43** |

**Hypothesis:** `wdbStore` is a separate store name rather than code that only wants the tail of `fwdbStore`; the executable alone does not distinguish the two. The subsystem grouping above is by name only.

### Audio Sound Classes (49 `aud*Sound` Identifiers)
The regex `^aud[A-Z][A-Za-z0-9_]+$` over unique `.rdata` strings matches 49 names, all ending in `Sound`:
`audAutomationSound`, `audCollapsingBFormatPannedSound`, `audCollapsingPannedSound`, `audCollapsingStereoSound`, `audContextParameterMapSound`, `audContextSound`, `audCrossfadeSound`, `audDirectionalSound`, `audDynamicEntitySound`, `audEnvelopeSound`, `audEnvironmentSound`, `audExternalStreamSound`, `audFallbackSound`, `audFluctuatorSound`, `audGameEventSound`, `audGranularSound`, `audGraphicalEnvelopeSound`, `audIfSound`, `audImpulseResponseSound`, `audInstanceLimitingSound`, `audKineticSound`, `audLoopingSound`, `audMathOperationSound`, `audMidSideSound`, `audMixerPatchSound`, `audModularSynthSound`, `audMultitrackSound`, `audNetworkSound`, `audOnLimitSound`, `audOnStopSound`, `audParameterTransformSound`, `audRandomizedSound`, `audRandomizedVariationSound`, `audRetriggeredOverlappedSound`, `audSequentialOverlapSound`, `audSequentialSound`, `audSimpleSound`, `audSound`, `audSoundFieldSound`, `audSpeechSelectorSound`, `audSpeechSound`, `audStreamingSound`, `audSubmixedSound`, `audSwitchSound`, `audTwinLoopSound`, `audVariableBlockSound`, `audVariableCurveSound`, `audVariablePrintValueSound`, `audWrapperSound`.

### RAGE 9 Graphics Pipeline (`sga_xbsx`) & Shader Families
All strings below are present in `.rdata` (§6.5). Their roles are read from the names:
- **Graphics Abstraction:** `sga_xbsx`, `sgaWindowClass`. **Hypothesis:** `sga` is the RAGE 9 graphics-API abstraction layer and `xbsx` its Xbox Series X|S backend.
- **Meshlets & Visibility Buffer:** `meshlet_culling`, `preskinnedmeshlets`, `preskinnedtessellatedmeshlets`, `skinnedrigidmeshlets`, `visibility_buffer`, `visibilitydepth`, `visibilityms`, `deferred_to_gbuffer_fill`, `firevbuffer`, `vfx_proj_decal_vbuffer`.
- **Raytracing BVH Skinning:** `bvh_skinning`, `bvh_skinning_smh`.
- **Shader technique families** (unique `.rdata` strings matching `^[a-z0-9_]+$` with the given prefix; counts from `exe_inspect.py subsystems`):
  - `ped_*` (**42**): `ped_skinning_cs`, `ped_standard_head_cs`, `ped_standard_garment_2lyr`, `ped_standard_muv_anisotropy_sheen_secmo`, `ped_standard_muv_diffraction_secmo`, `ped_standard_muv_iridescence_alpha_secmo`, `ped_standard_muv_retroreflection_secmo`, etc.
  - `water_*` (**22**): `water_compressed_simulation_rendertarget`, `water_hierarchical_transmittance_occluders`, `water_interaction_foam`, `water_micro_geom_renderer`, `water_river_flow_tile_cache`, `water_tessellation_surface_primitives`, `water_underwater_mask`, etc.
  - `standard_*` (**14**): `standard_vehicle_2lyr_clearcoat`, `standard_vehicle_2lyr_compute`, `standard_vehicle_2lyr_sheen`, `standard_vehicle_glass_crack`, `standard_glass_breakable_crack_dirt`, `standard_emissive_lightmap_v2`, `standard_rdp_base`.
  - `weapon_*` (**8**): `weapon_garment_2lyr`, `weapon_muv_anisotropy_sheen`, `weapon_muv_clearcoat`, `weapon_muv_iridescence`, etc.
  - `deferred_*` (**8**) & `tiled_*` (**5**): `deferred_tiled`, `deferred_lighting`, `tiled_lighting_global_glints`, `tiled_lighting_underwater`, `tiled_lighting_wetness`.
  - `deepsurface_*` (**7**): `deepsurface_grassflatten_uav`, `deepsurface_prop_grassflatten_uav`, `deepsurface_pxm_uav`.
  - `postfx_*` (**6**): `postfx_aces`, `postfx_exposure_compensation_ev`, `postfx_lut`, `postfx_splines`, `postfx_tonemap_curve`.
  - Smaller families: `vfx_*` (6), `river_*` (5), `road_*` (5), `cascadeshadows_*` (3), `minimap_*` (3), `sky_*` (3), `terrain_*` (3), `bvh_*` (2).
- **UI Middleware:** Scaleform GFx / AS3 (`ScaleformStore`, `scaleform_*` (14), `http://adobe.com/AS3/2006/builtin`, `ADDED_TO_STAGE`).

### VFS Mounts & Scarlett Platform Extension (`.zmt`)
`exe_inspect.py subsystems` splits the unique `.rdata` strings matched by its mount regex into **64** game VFS paths / content URIs and **1** non-VFS URI (`ms-windows-store://offerwallet`, which matches through its `store:/` tail). The 64 by prefix: `common:/` 36, `platform:/` 17, `americas://` 7, `%s_common:/` 1, `%s_platform:/` 1, `commoncrc:/` 1, `extra:/` 1.
- **Scarlett Platform Extension:** `platform:/levels/%s/navmeshes/navmeshes_swaps.zmt` uses the `.z*` extension prefix. **Hypothesis:** Scarlett resources use a `.z*` platform prefix (e.g. `#mt` → `.zmt`), extending the older RAGE per-platform letter convention; this is the only `.rdata` string that is a path with a `.z*` extension (§6.5).
- **Content Launch URIs:** `americas://Story000/startContent?MODE=Story000#Code`, `americas://Current/startContent?MODE=Current&NEWGAME#Code` (7 `americas://` strings in all).
- **Notable Data Paths:** `common:/data/levels/americas/fallback_heightmap.dat`, `common:/data/ModelTagMappings.meta`, `common:/data/ai/vehicleAI/ParkingSplineData`, `common:/data/ai/weapons/fullbodyweaponanimcontrollerdata`, `common:/data/audio/speechevents.meta`, `platform:/data/heightmapStreaming`, `platform:/data/grassPivotPositionTables`, `platform:/data/ui/loose/map/data/fwuiAreaBlipStyle`.

---

## 6. Verification

Every figure in §1–§5 comes from the commands below (first run in T004b, §6.6 from T018; all re-run in T024). All commands are read-only and print names, addresses and counts only. Run from the repo root in PowerShell. The `exe_inspect.py` subcommands take the exe path as a positional argument; the other tools take `--game-dir` / `--exe`.

```powershell
$g = if ($env:GTA6_DIR) { $env:GTA6_DIR } else { 'D:\Games\GTA6' }
$exe = "$g\game_scarlett_master.exe"
```

### 6.1 PE header and section table (§1)

```powershell
# Size 120,181,760 bytes (114.61 MB); Machine 0x8664; Build Time 2026-11-13T21:40:36+00:00 (0x6AF783D4);
# Linker 14.0; ImageBase 0x140000000; EntryPoint RVA 0x56A1EC8; SizeOfImage 0xB06D000 (176.43 MB);
# .pdata Funcs 299,257; Import DLLs 68 (587 total imports); Exports 1 (['__XMemAllocationHooks__']);
# 10 section rows (VA / VSize / Raw / RSize / Flags exactly as in the §1 table)
python -B tools/exe_inspect.py summary $exe

# Optional magic 0x20B; EntryPoint in [0].text; VSize MiB: .text 95.25, .rdata 8.63, .data 67.92, .pdata 3.42,
# .reloc 1.16, .xbld 1,721 B / 220 B; .data zero-init 64,787,864 B = 61.79 MiB;
# data directories: Export/Import/Debug/TLS/LoadConfig/IAT -> [1].rdata, Exception -> [3].pdata, BaseReloc -> [8].reloc;
# ".pdata VSize 3,591,084 B / 12 = 299,257 entries (remainder 0)"; RSDS Age 1, GUID bytes 8..15 = 'LLD PDB.'
python -B tools/doc_verify_exe.py pe

# ".pdata RUNTIME_FUNCTION entries : 299,257", "chained (UNW_FLAG_CHAININFO) : 515", "primary (non-chained) : 298,742"
python -B tools/exe_addrmap.py functions --out D:\GTA6-work\T004b
```

### 6.2 Toolchain (§2)

```powershell
# "Debug / CodeView": PDB Path X:/americas/src/sub_story/.../game_scarlett_master.pdb, GUID hint ending "LLD PDB.", Age=1.
# "Xbox Build Provenance (.xbld)": [VA 0xAF40000, 1721 B] has 5 _xbld_edition_name entries
# (April 2025 GRDK Update 2, April 2025 GXDK Update 2, April 2026 GRDK Update 1, April 2026 GRDK Update 5,
# April 2026 GXDK Update 5) with the productbuild / sdktype / mscver values in the §2 table and
# _xbld_edition_clientbldtype=GXDK,profile; [VA 0xB06C000, 220 B] has October 2025 GRDK, 10.0.26100.6151, 251000, 192930159.0
python -B tools/exe_inspect.py summary $exe
```

### 6.3 Imports (§3)

```powershell
# Count of "<dll> (<n> imports):" header lines = 68. --scarlett-only per-DLL counts: AcpHal 9, amd_fidelityfx_loader_xbox 4, Bink2Scarlett 23,
# chad 5, d3d12_xs 3, GameInput 1 (Ordinal#1), libHttpClient.GDK 38, xapu 5, XboxBvhBuilder 7, XCRDAPI 1, xg_xs 2, xmem 12
(python -B tools/exe_inspect.py imports $exe | Select-String 'imports\):' | Measure-Object).Count
python -B tools/exe_inspect.py imports --scarlett-only $exe

# libHttpClient: 38 names, 33 start with HCHttpCall, 0 contain "WebSocket"
python -B tools/exe_inspect.py imports --dll libHttpClient $exe | Select-String 'HCHttpCall' | Measure-Object
python -B tools/exe_inspect.py imports --dll libHttpClient $exe | Select-String 'websocket' | Measure-Object

# .rdata strings named in §3: FSRCreateMasks 0x0677BDCD, fiDeviceDirectStorage 0x067835D6,
# '%s-%s.ros.rockstargames.com' 0x0677FAB6, '%s.scauth.rockstargames.com' 0x0677FAD2, 'cloud.rockstargames.com' 0x0677FAEE
python -B tools/exe_addrmap.py strings --out D:\GTA6-work\T004b --grep "^FSRCreateMasks$|^fiDeviceDirectStorage$|adobe\.com/AS3|^ADDED_TO_STAGE$|rockstargames\.com"
```

### 6.4 RTTI and PSO name stripping (§4)

```powershell
# "Unique MSVC RTTI TypeDescriptors: 209"; outermost scope: std 114, xbox 83, <global> 12 (no rage entry)
python -B tools/exe_inspect.py rtti $exe

# Regex hits / unique / hits not followed by NUL: "209 209 5"; then (match length, length to NUL) for the 5:
# (160, 162) local class ending 'Z@', and (203, 246), (205, 238), (185, 369), (205, 214) past the 200-char window
python -B -c "import re; d=open(r'$exe','rb').read(); h=list(re.finditer(rb'\.\?A[VUW][^\x00]{2,200}@@',d)); print(len(h), len({m.group() for m in h}), sum(d[m.end()]!=0 for m in h)); [print(len(m.group()), d.find(b'\x00',m.start())-m.start()) for m in h if d[m.end()]]"

# "TypeDescriptor-name regex matches: 209 (209 unique)", "[2].data : 209 matches";
# "Unique names containing a '@rage@@' namespace: 0"; "Occurrences of '@rage@@' anywhere in the file: 0"
python -B tools/doc_verify_exe.py rtti

# "RTTI TypeDescriptors : 204", "CompleteObjectLocators (valid) : 94", "vtables with COL : 94",
# "without COL (RTTI stripped, Hypothesis) : 14,903"
python -B tools/exe_addrmap.py rtti --out D:\GTA6-work\T004b

# "Unique .rdata ASCII strings (>=4 chars): 45,426"
python -B tools/exe_inspect.py subsystems $exe | Select-String 'Unique .rdata'

# "UTF-16LE runs in .rdata, >= 4 chars: 84 (83 unique)", ">= 5 chars: 63 (63 unique)"
python -B tools/doc_verify_exe.py utf16

# "ascii : 80,020 runs, 49,027 unique", "utf16le : 83 runs, 82 unique" (exe_addrmap's run definition)
python -B tools/exe_addrmap.py strings --out D:\GTA6-work\T004b --grep "^$" --limit 0

# "Harvested 107,133 unique .rdata identifier tokens"
python -B tools/exe_inspect.py harvest-strings $exe

# ".rdata tokens ...: 107,133"; "PSIN PSOs parsed: 50 (parse failures 0; first 50 in first 64 MiB of data.rpf)";
# "Unique struct name hashes : 80 (69 > 0x1000) resolved by .rdata tokens: 0";
# "Unique member name hashes : 245 (244 > 0x1000) resolved by .rdata tokens: 8";
# member hits: Default, Event, Events, Layer, Map, Name, Network, Type
python -B tools/doc_verify_exe.py pso-names
```

### 6.5 Subsystem strings (§5 audio, graphics, shaders, UI, VFS)

```powershell
# "Streaming *Store names (43: 36 run starts + 7 tail-merged)" (no RemoveFromStore; see 6.6); "aud*Sound audio classes (49)";
# DirectStorage ['fiDeviceDirectStorage']; SGA ['sgaWindowClass', 'sga_xbsx']; Meshlets / Vis-VBuffer lists;
# shader families ped_ 42, water_ 22, standard_ 14, weapon_ 8, deferred_ 8, deepsurface_ 7, postfx_ 6, vfx_ 6,
# tiled_ 5, bvh_ 2, river_ 5, road_ 5, scaleform_ 14, cascadeshadows_ 3, minimap_ 3, sky_ 3, terrain_ 3;
# "VFS Mount Paths (64)" with "by prefix: common:/ 36, platform:/ 17, americas:// 7, %s_common:/ 1, %s_platform:/ 1,
# commoncrc:/ 1, extra:/ 1"; "Non-VFS URIs matched by the mount pattern (1)": ms-windows-store://offerwallet
python -B tools/exe_inspect.py subsystems $exe

# vfs_prefix_counts {common:/ 36, platform:/ 17, americas:// 7, %s_common:/ 1, %s_platform:/ 1, commoncrc:/ 1, extra:/ 1};
# non_vfs_uris ['ms-windows-store://offerwallet']; aud classes 49, all 49 end in "Sound"
python -B tools/exe_inspect.py subsystems --json $exe | Out-File -Encoding ascii D:\GTA6-work\T004b\subsystems.json
python -B -c "import json; d=json.load(open(r'D:\GTA6-work\T004b\subsystems.json')); print(d['vfs_prefix_counts']); print(d['non_vfs_uris']); a=d['audio_sound_classes']; print(len(a), sum(x.endswith('Sound') for x in a))"

# subsystems' 43 store names vs the `store` column of exe_addrmap's stores.csv (§6.6): "43 43 True" (same name set)
python -B tools/exe_addrmap.py stores --out D:\GTA6-work\T004b
python -B -c "import json,csv; d=json.load(open(r'D:\GTA6-work\T004b\subsystems.json')); s={r['store'] for r in csv.DictReader(open(r'D:\GTA6-work\T004b\stores.csv'))}; print(len(d['streaming_stores']), len(s), set(d['streaming_stores'])==s)"

# .z* extensions: "Matches for /\.z[a-z]{1,3}$/: 5"; only 0x0677A52C platform:/levels/%s/navmeshes/navmeshes_swaps.zmt
# is a path (the other 4 are 4-5 char non-path runs: 'UQ.zc', '#.zf' x2, '<.zi')
python -B tools/exe_addrmap.py strings --out D:\GTA6-work\T004b\zext --case --grep "\.z[a-z]{1,3}$"

# Every literal string named in §3 and §5 (graphics, shader examples, UI, VFS paths and URIs):
# "imports : 5/5", "graphics : 14/14", "shader : 38/38", "ui : 3/3", "vfs : 15/15", "TOTAL : 75/75"
# (-v prints each string with its .rdata RVA)
python -B tools/doc_verify_exe.py strings
```

### 6.6 Streaming stores (§5, from T018)

Tool: [`tools/exe_addrmap.py`](../tools/exe_addrmap.py); `--out` only sets where the CSV goes.

```powershell
# 37 run-start strings matching *Store (36 stores + RemoveFromStore @ 0x0678220E, 3 hits); 38 RIP hits;
# 1 target with no RIP hit (fwdbStore @ 0x067822AA); first 0x06782070 FacialIdentityStore, last 0x067822F8 CoverMetaDataStore
python -B tools/exe_addrmap.py xref --regex "^[A-Za-z0-9_]+Store$" --starts-only --limit 100

# Same regex including tail-merged targets: 44 targets (37 + 7 suffix names), 45 RIP hits, 1 target with no RIP hit
python -B tools/exe_addrmap.py xref --regex "^[A-Za-z0-9_]+Store$" --limit 100

# Store map: "Stores: 43  with name function: 42  with direct caller: 38";
# "Extension links: 35 (addr 0, name/Hypothesis 35)". Tail-merge offsets = name_str minus the run start's name_str:
# DrawableStore 0x06782287-0x06782284 = +3, DwdStore 0x067822A1-0x0678229E = +3, FragmentStore 0x067820D4-0x067820D1 = +3,
# FaceEngineSetupStore 0x06782182-0x0678217C = +6, MetaDataStore 0x067822FD-0x067822F8 = +5, MotionStore 0x067821CA-0x067821C7 = +3,
# wdbStore 0x067822AB-0x067822AA = +1
python -B tools/exe_addrmap.py stores
```

### 6.7 Hashes, PE flags, FSR 4 and absent strings (T067)

Tool: [`tools/platform_meta.py`](../tools/platform_meta.py).

```powershell
# "== game_scarlett_master.exe: 120,181,760 bytes sha256=e95020b2...a08993"; "Authenticode (Security dir): none; resources: none";
# "TLS callbacks: 2 0x055DD4F4 0x055E2EBC"; "LoadConfig size=0x138 GuardFlags=0x0"; "dll_chars=0x8160 checksum=0x072AA97F"
python -B tools/platform_meta.py pe --no-sections game_scarlett_master.exe

# Upscaler: "export DLL name: amd_fidelityfx_upscaler_xbox_fsr4_full_720p1080p_input_sanitize_scarlett_opt2.dll"; "VS_FIXEDFILEINFO: file 3.1.5.0"
python -B tools/platform_meta.py pe --no-sections amd_fidelityfx_upscaler_xbox.dll
# "1x A .rdata RVA 0x000483D0 '4.1.1'", "1x A .rdata RVA 0x000483D8 'FSR4-i8'"
python -B tools/platform_meta.py strings amd_fidelityfx_upscaler_xbox.dll -- 4.1.1 FSR4-i8

# Every literal below prints "MISSING" except zscript (0x06779E0E), FSRCreateMasks (0x0677BDCD) and amd_fidelityfx_loader_xbox.dll (0x06798BB0)
python -B tools/platform_meta.py strings game_scarlett_master.exe -- PLAYER_PED_ID scrThread scrProgram NativeRegistration nointro commandline.txt XCurl.dll amd_fidelityfx_upscaler_xbox.dll update:/ ttdb .ysc zscript FSRCreateMasks amd_fidelityfx_loader_xbox.dll
```

### Not verified here
- Figures quoted from other docs (515 Bink videos, BCPack, DXIL / mesh-shader details, texture swizzle modes) are verified in the linked docs.

## 7. Open questions
- `wdbStore` (`fwdbStore`+1, `0x067822AB`) has its own name function (`0x05C7C920`) while `fwdbStore` has no RIP reference. Whether these are two stores or one store referenced by its suffix is open (see §5 **Hypothesis:**).
- Whether game code is built with `-fno-rtti` or RTTI is dropped some other way (§4 **Hypothesis:**). The COL-less vtable candidates from `exe_addrmap.py rtti` are a heuristic count.
- What `.xbld` #2 (`October 2025 GRDK`, `mscver=192930159.0`) belongs to, and why `.xbld` #1 lists both April 2025 and April 2026 editions.
- How the other Scarlett `.z*` extensions are formed at runtime. `.zmt` is the only `.z*` path string in `.rdata`, so the rest are presumably built from a platform letter plus a type suffix (**Hypothesis:**).
- **Hypothesis:** command-line parameter names (`nointro`, …) and script-native names are hashed in `master` builds, as PSO names are (§4); the strings are absent, which does not by itself say how the engine finds them.
