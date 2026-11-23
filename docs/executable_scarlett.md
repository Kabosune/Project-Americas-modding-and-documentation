# GTA VI Xbox Series X|S Executable (`game_scarlett_master.exe`)

Static PE32+ metadata, build toolchain provenance, Scarlett hardware/middleware import cross-references, RTTI/stripping analysis, and RAGE 9 subsystem inventory from the unpacked Xbox Series X|S (`Scarlett`) executable `game_scarlett_master.exe`.

> **Tool:** [`tools/exe_inspect.py`](../tools/exe_inspect.py) (`summary`, `imports`, `rtti`, `subsystems`, `harvest-strings`).
> **Scope:** Read-only PE metadata, compiler provenance, hardware API bindings, and engine subsystem strings only. No DRM/encryption keys, disassembly, or copyrighted binary dumps are included.

---

## 1. PE32+ Header & Section Layout

| Property | Value |
| :--- | :--- |
| **Filename** | `game_scarlett_master.exe` |
| **File Size** | `120,181,760` bytes (`114.61 MB`) |
| **Architecture** | `0x8664` (x86-64 / PE32+ `0x20B`) |
| **Build Timestamp (UTC)** | `2026-11-13T21:40:36+00:00` (`0x6AF783D4`) |
| **ImageBase** | `0x140000000` |
| **EntryPoint RVA** | `0x056A1EC8` |
| **SizeOfImage** | `0x0B06D000` (`176.43 MB` virtual) |
| **`.pdata` Exception Entries** | **`299,257`** functions (3.42 MB unwind table) |
| **Import Table** | `68` DLLs (`587` total imports) |
| **Export Table** | `1` export: `__XMemAllocationHooks__` |

### Section Table (10 Sections)

| # | Name | Virtual Addr | Virtual Size | Raw Offset | Raw Size | Flags | Purpose |
| :-: | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 0 | `.text` | `0x00001000` | `0x05F3F966` (95.2 MB) | `0x00000400` | `0x05F3FA00` | `0x60000020` | Executable code |
| 1 | `.rdata` | `0x05F41000` | `0x008A0C0C` (8.6 MB) | `0x05F3FE00` | `0x008A0E00` | `0x40000040` | Read-only constants, imports, debug dir, strings |
| 2 | `.data` | `0x067E2000` | `0x043EC398` (67.9 MB) | `0x067E0C00` | `0x00622E00` | `0xC0000040` | Initialized globals + BSS (`61.8 MB` zero-init) |
| 3 | `.pdata` | `0x0ABCF000` | `0x0036CBAC` (3.4 MB) | `0x06E03A00` | `0x0036CC00` | `0x40000040` | x64 unwind table (`299,257` functions) |
| 4 | `.retplne` | `0x0AF3C000` | `0x000000E4` | `0x07170600` | `0x00000200` | `0x00000000` | Retpoline metadata |
| 5 | `.tls` | `0x0AF3D000` | `0x00001481` | `0x07170800` | `0x00001600` | `0xC0000040` | Thread-local storage template |
| 6 | `.voltbl` | `0x0AF3F000` | `0x00000724` | `0x07171E00` | `0x00000800` | `0x00000000` | Volatile metadata table |
| 7 | `.xbld` | `0x0AF40000` | `0x000006B9` (1,721 B) | `0x07172600` | `0x00000800` | `0xC0000040` | Primary GRDK/GXDK & RSG-LLVM build stamp |
| 8 | `.reloc` | `0x0AF41000` | `0x0012A350` (1.16 MB) | `0x07172E00` | `0x0012A400` | `0x42000040` | Base relocations |
| 9 | `.xbld` | `0x0B06C000` | `0x000000DC` (220 B) | `0x0729D200` | `0x00000200` | `0xC2000040` | Secondary MSVC static-lib GDK stamp |

---

## 2. Build Toolchain & Provenance (`RSDS` PDB + `.xbld`)

### CodeView Debug Directory (`RSDS`)
- **PDB Path:** `X:/americas/src/sub_story/game/vs_project/Gaming.Xbox.Scarlett.x64/Build/master/game_scarlett_master.pdb`
- **Linker Signature:** `LLD PDB.` embedded in the RSDS GUID (`Age = 1`), confirming linking via **LLVM LLD**.
- **Repository Branch:** `americas/src/sub_story` (`Gaming.Xbox.Scarlett.x64`, `master` configuration).

### `.xbld` Compiler & GDK Stamps
The two `.xbld` sections record the exact Rockstar LLVM fork and Microsoft GDK versions linked into the image:

| SDK Edition | Product Build | SDK Type | Compiler (`_xbld_edition_mscver`) |
| :--- | :--- | :--- | :--- |
| **April 2026 GRDK / GXDK Update 5** | `10.0.26100.7901` | `260405` | `clang.19.1.7_rsg-llvm (RSG-LLVM 0.0.105  fe0093d9cc5ad9d4f845af1c49b06dda2fb8ce61)` (`clientbldtype=profile`) |
| **April 2026 GRDK Update 1** | `10.0.26100.7839` | `260401` | `clang.19.1.7_rsg-llvm (RSG-LLVM 0.0.105  fe0093d9cc5ad9d4f845af1c49b06dda2fb8ce61)` |
| **April 2025 GRDK / GXDK Update 2** | `10.0.26100.4061` | `250402` | `clang.19.1.7_rsg-llvm (RSG-LLVM 0.0.55  38d77e1a105689927299505b962d32afb4119980)` |
| **October 2025 GRDK** (`.xbld` #2) | `10.0.26100.6151` | `251000` | `192930159.0` (MSVC static libraries) |

---

## 3. Scarlett Hardware & Middleware Imports (Asset Format Cross-Reference)

The import table directly corroborates the hardware-accelerated asset pipelines documented across this repository:

| Imported DLL | Count | Key Imported APIs | Corroborated Asset Research |
| :--- | :-: | :--- | :--- |
| **`XboxBvhBuilder.dll`** | 7 | `RehydrateRaytracingAccelerationStructureBatched2X`, `BuildRaytracingAccelerationStructureBatched2X`, `GetRaytracingAccelerationStructurePrebuildInfo`, `Set64BitMortonCodes` | Pre-baked RDNA2 BLAS topology & rehydration in `core_bvh4.rpf` ([geometry_and_bounds.md](geometry_and_bounds.md)) |
| **`xg_xs.dll`** | 2 | `XGCreateTextureComputer`, `XGSuggestSwizzleMode` | Scarlett `ADDR_SW_4KB_S` / `ADDR_SW_64KB_S` texture tiling in `.ytd` & `.ttpf` ([rage9_resources_pso.md](rage9_resources_pso.md), [ttpf_rds5_etpf.md](ttpf_rds5_etpf.md)) |
| **`XCRDAPI.dll`** | 1 | `DStorageGetFactory` (+ `fiDeviceDirectStorage` in `.rdata`) | DirectStorage hardware Zlib & **BCPack** decompression for `.ttpf` (`RDS5`) ([ttpf_rds5_etpf.md](ttpf_rds5_etpf.md)) |
| **`d3d12_xs.dll`** | 3 | `D3D12XboxCreateDevice`, `D3D12ConfigureVirtualMemoryX`, `D3D12SerializeVersionedRootSignature` | Direct3D 12.X Scarlett SM `6.6` DXIL / Mesh Shaders ([shaders_sgd5.md](shaders_sgd5.md)) |
| **`amd_fidelityfx_loader_xbox.dll`** | 4 | `ffxCreateContext`, `ffxDispatch`, `ffxQuery`, `ffxDestroyContext` (+ `FSRCreateMasks`) | AMD FidelityFX Super Resolution (FSR) upscaling |
| **`Bink2Scarlett.dll`** | 23 | `BinkOpenWithOptions`, `BinkDoFrameAsyncMulti`, `BinkRegisterFrameBuffers`, `BinkStartAsyncThread` | 515 `KB2n`/`KB2j` videos in `movies.rpf` ([audio_movies_scripts.md](audio_movies_scripts.md)) |
| **`chad.dll`**, **`xapu.dll`**, **`AcpHal.dll`** | 5 / 5 / 9 | `XDspSubmitCommand`, `XApuEnqueueCommand`, `AcpHalAllocateShapeContexts`, `ApuAlloc` | Xbox Scarlett Audio Coprocessor / Hardware DSP for `audio.rpf` Opus & XMA2 ([audio_movies_scripts.md](audio_movies_scripts.md)) |
| **`xmem.dll`** | 12 | `XMemAlloc`, `XMemAllocatePhysicalPages`, `XMemMapPhysicalPagesScatter`, `XMemTransferMemory` | Direct physical page & scatter-gather memory management |
| **`libHttpClient.GDK.dll`** | 38 | GDK HTTP/WebSocket stack | ROS / Social Club (`ros.rockstargames.com`, `scauth.rockstargames.com`, `cloud.rockstargames.com`) |

---

## 4. RTTI Stripping & PSO Schema Hash Stripping

### MSVC RTTI (`-fno-rtti` on Game Code)
Scanning the entire 114.61 MB binary for MSVC `TypeDescriptor` symbols (`.?A...@@`) yields only **209 unique symbols** (all located in `.data`):
- `std::` — **113** (MSVC STL)
- `xbox::` — **82** (GDK / XSAPI static libraries)
- `<global>` / numeric — **14**
- `rage::` / RAGE 9 game classes — **0**

This confirms that RAGE 9 game code is compiled with `-fno-rtti` under `RSG-LLVM`.

### Compile-Time PSO Schema Name Stripping
In `master` builds (`__FINAL`), `parStructure`, `parMember`, and `parEnum` plaintext names are stripped at compile time and replaced with precomputed 32-bit `atLiteralStringHash` constants.
- `.rdata` contains **45,426 unique ASCII strings** (`>= 4` chars) and **63 UTF-16LE strings**.
- Testing `.rdata` tokens alone against the first 50 PSOs in `data.rpf` resolves **0/80** struct names and **8/245** common member names (`Map`, `Name`, `Type`, `Layer`, `Network`, `Event`, `Events`, `Default`).
- However, `.rdata` preserves **runtime string tables** for streaming stores, audio sound classes, shader/render technique names, VFS mount paths, and Scaleform/UI identifiers, which remain valuable for `tools/hash_resolver.py` (`--include-exe`).

---

## 5. RAGE 9 Subsystem Inventory (from `.rdata`)

### Streaming Stores (37 `*Store` Identifiers)
The `.rdata` string table enumerates 37 RAGE 9 streaming stores, highlighting major architectural additions over GTA V / RDR 2:

| Subsystem | Streaming Stores |
| :--- | :--- |
| **Raytracing BVH4** | `BvhDrawableStore`, `BvhDwdStore`, `BvhFragmentStore` |
| **Animation & Motion Matching** | `AnimStore`, `AnimSceneStore`, `AnimSceneDictionaryStore`, `AnimScriptDataStore`, `ClipStore`, `FrameFilterStore`, `JointLimitDictStore`, `MotionMatcherStore`, `PoseMatcherStore`, `RigStore`, `SecMotionStore`, `SecMotionAssetMapStore` |
| **Next-Gen Facial Engine** | `FacialIdentityStore`, `FacialTangentSpaceLutStore`, `LegacyFaceEngineSetupStore` |
| **GPU Compute Graphs** | `ComputeGraphStore`, `ComputeGraphConstantsStore`, `ComputeSchemeStore` |
| **World / Map / Textures / VFX** | `MapDataStore`, `MapTypesStore`, `TxdStore`, `HeightMapStore`, `ImageMaskStore`, `PtFxAssetStore`, `CoverMetaDataStore`, `KitMetaDataStore`, `TextMetaDataStore` |
| **Script / UI / Core** | `ScriptStore`, `ScaleformStore`, `NetworkDefStore`, `ExternalAllocationsStore`, `fwDummyStore`, `fwdbStore` |

### Audio Sound Classes (49 `aud*Sound` Identifiers)
49 `aud*` sound node classes survive in `.rdata`, including:
`audAutomationSound`, `audCollapsingBFormatPannedSound`, `audCollapsingPannedSound`, `audCollapsingStereoSound`, `audContextParameterMapSound`, `audContextSound`, `audCrossfadeSound`, `audDirectionalSound`, `audDynamicEntitySound`, `audEnvelopeSound`, `audEnvironmentSound`, `audExternalStreamSound`, `audFallbackSound`, `audFluctuatorSound`, `audGameEventSound`, `audGranularSound`, `audGraphicalEnvelopeSound`, `audIfSound`, `audImpulseResponseSound`, `audInstanceLimitingSound`, `audKineticSound`, `audLoopingSound`, `audMathOperationSound`, `audMidSideSound`, `audMixerPatchSound`, `audModularSynthSound`, `audMultitrackSound`, `audNetworkSound`, `audOnLimitSound`, `audOnStopSound`, `audParameterTransformSound`, `audRandomizedSound`, `audRandomizedVariationSound`, `audRetriggeredOverlappedSound`, `audSequentialOverlapSound`, `audSequentialSound`, `audSimpleSound`, `audSound`, `audSoundFieldSound`, `audSpeechSelectorSound`, `audSpeechSound`, `audStreamingSound`, `audSubmixedSound`, `audSwitchSound`, `audTwinLoopSound`, `audVariableBlockSound`, `audVariableCurveSound`, `audVariablePrintValueSound`, `audWrapperSound`.

### RAGE 9 Graphics Pipeline (`sga_xbsx`) & Shader Families
Strings in `.rdata` confirm RAGE 9's modern Scarlett rendering architecture:
- **Graphics Abstraction:** `sga_xbsx` (Scarlett Graphics API), `sgaWindowClass`.
- **Meshlets & Visibility Buffer:** `meshlet_culling`, `preskinnedmeshlets`, `preskinnedtessellatedmeshlets`, `skinnedrigidmeshlets`, `visibility_buffer`, `visibilitydepth`, `visibilityms`, `deferred_to_gbuffer_fill`, `firevbuffer`, `vfx_proj_decal_vbuffer`.
- **Raytracing BVH Skinning:** `bvh_skinning`, `bvh_skinning_smh` (skinned mesh / strand hair BVH updates).
- **Major Shader Technique Families:**
  - `ped_*` (**42**): `ped_skinning_cs`, `ped_standard_head_cs`, `ped_standard_garment_2lyr`, `ped_standard_muv_anisotropy_sheen_secmo`, `ped_standard_muv_diffraction_secmo`, `ped_standard_muv_iridescence_alpha_secmo`, `ped_standard_muv_retroreflection_secmo`, etc.
  - `water_*` (**22**): `water_compressed_simulation_rendertarget`, `water_hierarchical_transmittance_occluders`, `water_interaction_foam`, `water_micro_geom_renderer`, `water_river_flow_tile_cache`, `water_tessellation_surface_primitives`, `water_underwater_mask`, etc.
  - `standard_*` (**14**): `standard_vehicle_2lyr_clearcoat`, `standard_vehicle_2lyr_compute`, `standard_vehicle_2lyr_sheen`, `standard_vehicle_glass_crack`, `standard_glass_breakable_crack_dirt`, `standard_emissive_lightmap_v2`, `standard_rdp_base`.
  - `weapon_*` (**8**): `weapon_garment_2lyr`, `weapon_muv_anisotropy_sheen`, `weapon_muv_clearcoat`, `weapon_muv_iridescence`, etc.
  - `deferred_*` (**8**) & `tiled_*` (**5**): `deferred_tiled`, `deferred_lighting`, `tiled_lighting_global_glints`, `tiled_lighting_underwater`, `tiled_lighting_wetness`.
  - `deepsurface_*` (**7**): `deepsurface_grassflatten_uav`, `deepsurface_prop_grassflatten_uav`, `deepsurface_pxm_uav` (GPU UAV deformable terrain & grass flattening).
  - `postfx_*` (**6**): `postfx_aces`, `postfx_exposure_compensation_ev`, `postfx_lut`, `postfx_splines`, `postfx_tonemap_curve`.
- **UI Middleware:** Scaleform GFx / AS3 (`ScaleformStore`, `scaleform_*` (14), `http://adobe.com/AS3/2006/builtin`, `ADDED_TO_STAGE`).

### VFS Mounts & Scarlett Platform Extension (`.zmt`)
`.rdata` preserves 65 explicit VFS mount paths across `common:/`, `platform:/`, `americas://`, `commoncrc:/`, `extra:/`, `%s_common:/`, and `%s_platform:/`:
- **Scarlett Platform Extension:** `platform:/levels/%s/navmeshes/navmeshes_swaps.zmt` confirms that Xbox Series X|S (`Scarlett`) uses the `.z*` platform extension prefix (e.g. `#mt` → `.zmt`), extending the GTA V/RDR 2 console convention (`.x*` Xbox 360, `.y*` PC/Gen8, `.z*` Scarlett).
- **Content Launch URIs:** `americas://Story000/startContent?MODE=Story000#Code`, `americas://Current/startContent?MODE=Current&NEWGAME#Code`.
- **Notable Data Paths:** `common:/data/levels/americas/fallback_heightmap.dat`, `common:/data/ModelTagMappings.meta`, `common:/data/ai/vehicleAI/ParkingSplineData`, `common:/data/ai/weapons/fullbodyweaponanimcontrollerdata`, `common:/data/audio/speechevents.meta`, `platform:/data/heightmapStreaming`, `platform:/data/grassPivotPositionTables`, `platform:/data/ui/loose/map/data/fwuiAreaBlipStyle`.
