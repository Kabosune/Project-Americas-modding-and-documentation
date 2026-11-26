# GTA VI (Xbox Series X|S / RAGE 9) Asset & Format Research

Technical documentation and standalone Python inspection/extraction tools for the asset formats found in the Xbox Series X|S (`Scarlett`) GDK package of *Grand Theft Auto VI* (`Version 1.0.2.1`, `TitleId 7952987A`).

> **Scope:** Asset containers, binary metadata, shaders, audio/video containers, scripts, world geometry/BVH4/navmeshes, tiled texture databases, and read-only PE32+ executable metadata/subsystem analysis (`game_scarlett_master.exe`). Research is performed against a local user-owned console dump decrypted offline with the owner's own console keys (with all DRM and encryption key material removed). No DRM/encryption keys, disassembly, or copyrighted game assets are included in this repository.

---

## Documentation

| Document | Format / Topic | Status |
| :--- | :--- | :--- |
| [docs/rpf9.md](docs/rpf9.md) | **RPF9 (`9FPR`)** archive header (22/22 invariants), 4 top-level `key_id` values (+ `0x5A5B4C6F` in 174 nested headers), **2,637** nested RPF9 headers in 17/22 archives, and plaintext zlib/`SGD5` payloads | Documented & verified (TOC encrypted; payloads scannable) |
| [docs/pso_rage9.md](docs/pso_rage9.md) | **RAGE 9 PSO** (`PSIN`/`LSCH`/`LENM`/`LSNS`/`LGID`/`LRSC`/`CHKS`), `PRD0` v122, 64-bit `psoStructId`, full `psoType` table incl. SSO `STRING_ATSTRING` (`0x44`), `BITSET8/16/32/64`, `MAT34V` (`0x36`), & open-addressed/Swiss-table maps & sets (`0x73`/`0x75`/`0x76`/`0x77`), RFC 4122 UUIDv4 `LGID` | Fully decoded (**5,649/5,649** RAGE 9 PSOs across 6 archives = **100%**, `0` unknown types) |
| [docs/pso_legacy_psch.md](docs/pso_legacy_psch.md) | **Legacy-layout PSOs** in `data.rpf` (`PSIN`/`PMAP`/`PSCH`/`PSIG`/`STNS`/`CHKS`, + `STDN`/`STFN`): 54 PSOs, mixed endianness, `PSCH` struct/enum records | Header-level layout verified (29 checks, 54/54) |
| [docs/ttpf_rds5_etpf.md](docs/ttpf_rds5_etpf.md) | **TTDB / `.ttpf` (`RDS5` + `ETPF`)** — 57 files (`57.94 GB` disk / `141.18 GB` uncomp, **357,115 textures**), Zlib + Xbox **BCPack**, trailing sorted `uint64[N]` hashes, dual `4KB_S` / `64KB_S` Scarlett deswizzle | Fully decoded & `.dds` extractable |
| [docs/rage9_resources_pso.md](docs/rage9_resources_pso.md) | **RAGE 9 `RSC` & `.ytd` (`pgDictionary<grcTexture>`)** — 1,356 YTDs / 4,447 textures in `textures.rpf`, `0x70`-byte `grcTexture`, verified `ADDR_SW_4KB_S` deswizzle (**0/4,096 pixel errors** on `lut_identity`) | Fully decoded & `.dds` extractable |
| [docs/scripts_rage9.md](docs/scripts_rage9.md) | **Scripts (`script.rpf` & `story000_script.rpf`)** — nested RPF9 layout, 32-key-slot stream transform on 741 encrypted `.ysc`s, 2.70 MB RAGE 9 object graph (`30,683` objs), 3,321 `CHKS`-verified script PSOs | Documented & inspectable |
| [docs/world_geometry_anim_nav.md](docs/world_geometry_anim_nav.md) | **World, BVH4, Anim & NavMesh (Wave 1 Overview)** — Raytracing BVH4 BLAS (`0x81020006`), `0DRP`/`PRD0`, `crClipDictionary`/`crAnimation`, `CNavMesh` (`0x00010015`, 512×512 × 128m grid), `rmcDrawable`/`.ydd`/`phBoundComposite` | Documented & inspectable |
| [docs/geometry_and_bounds.md](docs/geometry_and_bounds.md) | **3D Geometry & Physics/RT Bounds** — RAGE 9 `.ydr`/`.ydd` SoA `(24,24,16)` quantized & float32 vertex buffers + meshlet index buffers (`0.0002 m` AABB error), `.ybn` `phBoundBVH` (`0` OOB across 280K polys), and `core_bvh4.rpf` RDNA2 pre-baked topology | Fully decoded & `.obj` exportable |
| [docs/materials_and_skinning.md](docs/materials_and_skinning.md) | **TBN Normals, Skinning & `grmShaderGroup` (Wave 3)** — Slot 2 (`0x21`) `R10G10B10A2` octahedral TBN (`+0.9977` dot agreement), 8-bone ped & 378-bone vehicle skinning + bone palettes, `grmShaderGroup` sampler/`grcTextureRefMeta` `.ytd`/`.ttpf` links, validated glTF 2.0 export | Fully decoded & `.glb`/`.gltf` exportable |
| [docs/pbr_materials_and_tangents.md](docs/pbr_materials_and_tangents.md) | **PBR Materials, Exact Tangents & Cloth (Wave 4)** — Duff (2017) `branchlessONB` Slot 2 tangent (`+1.00000` on `b31=1`), `0x28` Q3.13 UV fix, Slot 11/19 (`0x27`) aux tangents, cloth Slot 8 (`0x8C`) barycentric sim bindings, 35 resolved `grmShader` cbuf/sampler hashes, & pure-Python BC1–BC7 PBR `.glb` | Fully decoded & textured `.glb` exportable |
| [docs/fragments_yft.md](docs/fragments_yft.md) | **Fragment Types (`.yft` / `gtaFragType`, Wave 3)** — Flattened `0x110`-byte `gtaFragType`, `pgBlockMap` multi-chunk split (`5/5`), `fragTypeGroup` (`float16` tuning) & `fragTypeChild` (`100%` JOAAT bone match), `phBoundComposite`, `bgPaneModelInfoBase`, & `HWGV`/`CWGV` vehicle glass windows | Fully decoded & inspectable/exportable |
| [docs/vehicle_shatter_and_tuning.md](docs/vehicle_shatter_and_tuning.md) | **Vehicle Shattermaps, Secondary Bounds & Handling PSO (Wave 4)** — `CWGV` 2-span row-RLE shattermaps (**161/161** byte-exact across 22 vehicles), `fragTypeChild + 0x4A` damaged swaps, `0x40` B `+0x38` convex proxy bounds (**992/992** bone match), & **1,096-vehicle** Handling PSO / `common.rpf` perf cross-link | Fully decoded & `.pgm`/ASCII exportable |
| [docs/vehicle_runtime_handling.md](docs/vehicle_runtime_handling.md) | **Vehicle Handling at Runtime (static)** — handling PSO struct descriptors + 4-slot component vtables (`0x06559480..0x06559AA0`), global handling-record array `0x08FE66B8`, per-entity handling set via typed-id lookup `0x04FE37F0` (`entity+0x9C`), shared-vs-copy verdict and live-session plan; player → vehicle link not found yet | Static only; all layouts **Hypothesis:** until live session |
| [docs/navmesh_rage9.md](docs/navmesh_rage9.md) | **Navigation Meshes (`navmeshes.rpf`)** — Full `CNavMesh` (`0x00010015`) spec (`CSplitArray`, 44 B `TNavMeshPoly`, 12 B `TAdjPoly`, 32 B `CSpecialLinkInfo`, `CNavMeshQuadTree`) + full 6.71 GB scan (**27,629** tiles, **124.8M** polys, 401 km² `americas` minimap) | Fully decoded & `.obj` exportable |
| [docs/heightmesh_and_nav_aux.md](docs/heightmesh_and_nav_aux.md) | **HeightMesh SVO (`.yhm`) & `+0xB8` Obstacles (Wave 3)** — SwissTable-backed Sparse Voxel Octree (**27,482/27,482** 1:1 tiles, **53.8M** SVO nodes, `0.20–0.40 m` median Z error), **6.25M** GUID-sorted dynamic obstacle pairs (`Q8.8` 8-gon/4-gon), & `TNavMeshPoly` `+0x24`/`+0x28` flags | Fully decoded & `.obj` exportable |
| [docs/anim_skeletons_clips.md](docs/anim_skeletons_clips.md) | **Skeletons, Clips & Facial Animation** — `crSkeletonData`/`crBoneData` (`inv_bind_err <= 4.46e-6`), `crClip` (`crProperties`/`crTags`), `crBlockStream` compression (**1,150/1,150** exact), and `audio.rpf` `0x5C` `RSC8` 60 fps facial animations (**500/500** exact) | Fully decoded & inspectable |
| [docs/anim_curves_bucket10.md](docs/anim_curves_bucket10.md) | **Animation Curves `bucket[10]` (Wave 3)** — 64-frame superblock 8-lane SIMD 2nd-order zigzag DPCM (**37,850/37,850** body & **4,312/4,312** facial exact integer anchors), `bucket[7]` smallest-three insertion, `bucket[8]` norm, & multi-block overlap stitching | Fully decoded & `.glb`/`.bvh` exportable |
| [docs/rigged_anim_and_clips.md](docs/rigged_anim_and_clips.md) | **Rigged Animation Assembly & `crTags` (Wave 4)** — 596-bone `ambient_femalebody.#ft` master ped rig binding modular `.ydd`s (`100%`) + `anim.rpf` body & `audio.rpf` `0x5C` 60 fps facial clips into animated `.glb` (`rest_err <= 5.97e-7`), dual-array `crTags`/`crProperties` (32,614 tags), & `AnchorLocation`/`AnchorDistance` | Fully decoded & animated `.glb` exportable |
| [docs/world_asset_pipeline.md](docs/world_asset_pipeline.md) | **World Asset Pipeline & TTDB Index (Wave 3)** — `ETPF` sorted `atHash64` 1:1 index & `atHash64 & mask == k` sharding (**36/36** exact across **357,115** textures), `RDS5` mip chunk tables, and `.ymap` → `.ytyp` (**99.8%**) → `.ydr` → `.ttpf` (**85.5%**) end-to-end linkage | Fully decoded & traceable |
| [docs/mlo_and_world_scenes.md](docs/mlo_and_world_scenes.md) | **MLO Interiors & Instanced World Scenes (Wave 4)** — `CMloArchetypeDef`/`CMloRoomDef`/`CMloPortalDef` (94 MLOs, 378 rooms, 821 portals, `0.00000 m` planarity) & `CMloInstanceDef`, conjugate-quaternion proof, `.ydr`/`.ydd`/`.yft`+`.ytd` (**90.0%** tex), & multi-entity instanced `.glb` scenes (up to 2,164 entities) | Fully decoded & scene `.glb` exportable |
| [docs/dialogue_and_ptfx_deep.md](docs/dialogue_and_ptfx_deep.md) | **Dialogue Cross-Links & `ptxFxList` Internals (Wave 4)** — Speech AWC `0x5C` stream-ID identity (`100%`), `0xBD` facial pre-roll/tier markers, `sounds_common` (`1.50M` hashes), `story000` `PRD0` (`523K` strings), `script.rpf` PSO hits, & full `ptxFxList` (144 `.ypt`, 131K keyframes, 34 resolved KFP hashes) | Fully decoded & inspectable |
| [docs/resolved_schemas.md](docs/resolved_schemas.md) | **RAGE 9 Hash Algorithms & Resolved PSO Schemas** — Verified `atStringHash`, `atLiteralStringHash`, and `atHash64` (`MurmurHash3_x64_128` low 64-bit lane, 1,082/1,082 = 100%), dynamic harvest across 11 sources (245,775 unique strings), and `.ymap`/`.ytyp`/handling/AI/script schemas | Verified & resolvable |
| [docs/packs_and_localization.md](docs/packs_and_localization.md) | **Pack Archives, Localization, PTFX & GridAtlasInfo** — Survey of `packs.rpf`, `story000.rpf`, `core_restofworld.rpf`, `shared_minigame000.rpf`, 5th RPF9 `key_id` (`0x5A5B4C6F`), `PRD0` Swiss-table localization (13 languages, ~3.5M strings), `ptxFxList` (144 `.ypt`), and `GridAtlasInfo` | Fully decoded & inspectable |
| [docs/audio_movies_scripts.md](docs/audio_movies_scripts.md) | **Audio (`audio.rpf`) & Movies (`movies.rpf`)** — AWC (`ADAT` v1: all 4 flag variants `0xFF02`/`0xFF21`/`0xFF25`/`0xFF61`, 10 chunk tags, **99.87% Opus + 0.13% Xbox XMA2**) & full **515-video** `KB2n`/`KB2j` catalog (`3h 56m 21s`) | Fully decoded & exportable (Ogg Opus / RIFF XMA2 / `.bk2`) |
| [docs/shaders_sgd5.md](docs/shaders_sgd5.md) | **Shaders (`shaders.rpf`)** — `SGD5` framing, **4,872/4,875** records inflate to `DXBC` (DXIL part reports SM `6.6`; ps/vs/cs/ms program types; no LLVM bitcode — `NOBC` stub + `XDAT`, plus `PRIV`) | Documented & `.dxbc` extractable |
| [docs/world_and_mounts.md](docs/world_and_mounts.md) | **VFS Mounts & GDK Platform Metadata** — `levels/americas`, `CDataFileMgr` `fileType` enums (115 distinct / 1,063 entries, BOM-aware), 25-chunk GDK layout, `microsoft_gameconfig.bin` (`regf`), `resources.pri` (`Jim_vesz1v3mcwykm`) | Documented |
| [docs/executable_scarlett.md](docs/executable_scarlett.md) | **Scarlett Executable (`game_scarlett_master.exe`)** — 114.61 MiB PE32+, `RSG-LLVM` (`clang 19.1.7`) + April 2026 GRDK/GXDK Update 5, `299,257` `.pdata` funcs, 68 DLLs / 587 imports incl. Scarlett HW (`XboxBvhBuilder`/`xg_xs`/`XCRDAPI`/`chad`/`xapu`/`Bink2`/`FSR`), 209 MSVC RTTI names / 0 `rage::` (`-fno-rtti` Hypothesis), 43 `*Store` names (36 + 7 tail-merged), 49 `aud*Sound`s, `sga_xbsx` / meshlets / `.zmt` | Documented, inspectable & verified |
| [docs/exe_address_map.md](docs/exe_address_map.md) | **Executable Address Map (`game_scarlett_master.exe`)** — static RVA map: `.pdata` functions + leaf functions, `.rdata` string RVAs & pointer tables, RTTI/COL-less vtables (splits, families, constructors), RIP-relative + `.reloc` DIR64 xrefs, `E8` call graph, `*Store` ↔ resource-extension registries, runtime registration tables (addresses and names only, no disassembly) | Documented & inspectable |
| [docs/shader_pipeline_rage9.md](docs/shader_pipeline_rage9.md) | **Shader & Material Pipeline (Wave 5)** — All `4,872` SM `6.6` `NOBC` DXBCs (`ms_6_6`/`cs_6_6`/`ps_6_6`/`vs_6_6`), 4-space `PSV0` root signature (`84,067` bindings), `.rdata` ↔ `SGD5` cross-link, & **91.7%** `grmShader` resolution across 3,153 materials (100% ped, 97.7% vehicle) | Fully decoded & cross-linked |
| [docs/motion_matching_and_facial.md](docs/motion_matching_and_facial.md) | **Motion Matching, Rigs & Facial Compute (Wave 5)** — `142` `.motionmatcher` + `7,736` `.motion` DBs, `PoseMatcherStore` (`14/14` bones), `3,897/3,897` `RIG0` graphs, `306` `FrameFilter`s, `180` `crJointRotationLimit`s, `45` `FacialTranslation` DOF setups (`74/74` overlap w/ AWC `0x5C`), & `9/9` `ComputeGraph`s → `68` `float16` LUTs | Fully decoded & inspectable |
| [docs/modding_vfs_architecture.md](docs/modding_vfs_architecture.md) | **VFS Mounts, DLC Packs & Modding Architecture (Wave 5)** — 64 EXE VFS paths (+1 non-VFS URI) ↔ `2,937` XML `<filename>`s (BOM-aware scan of 4 archives), `22` RPF9s (`150.23 GiB`, 4 `key_id`s) + `11` pack `.ttpf`s (`1.12 GiB`), `28` `CDataFileMgr__ContentChangeSetDef`s (`117` fileTypes / `1,066` entries), `43` `*Store` names (36 + 7 tail-merged; archive/extension pairing Hypothesis), & `.z*` / add-on hooks | Documented & verified |
| [docs/ui_script_audio_meta.md](docs/ui_script_audio_meta.md) | **UI (`ScaleformStore`), Script Graph & Audio Metadata (Wave 5)** — `87` GFx v42 movies + `75` YTDs + `1,132` `fwui` `RBF0`s, `script.rpf` `30,683`-obj strict 483-tree forest (`280/375` = `74.7%` vehicles resolved), & `audio.rpf` `sounds_common` `.dat166` (`241,999` objs; `227,897` in `type_id 1..48` over 46 active ids, `14,102` aux) | Verification V1–V6 (T026); class↔type_id mapping is Hypothesis |
| [docs/camera_system.md](docs/camera_system.md) | **RAGE 9 Camera System & Noclip/FPV Feasibility** — `common:/data/camera.meta` mounts, 205 `0x71D3ED59` PSOs, `camDebugDirectorMetadata` → `camFreeCameraMetadata` (`DEFAULT_FREE_CAMERA`), `PhotoMode` & `FirstPerson` enums, `motionblur.fpv.*`, & `44.3%` `FirstPersonCameraWeight` anim tracks | Documented & inspectable |
| [docs/first_person_and_ads.md](docs/first_person_and_ads.md) | **In-vehicle FPV vs. on-foot ADS vs. on-foot FPV** — view-mode enum `0x4BFBE561`, scope/aim camera PSO conditions (42 `HasScope` PSOs), optics strings, `FirstPersonCameraWeight` curve audit (`0/680` non-zero in sample), gating flags | Documented & inspectable |
| [docs/weather_and_time.md](docs/weather_and_time.md) | **Weather, Time-of-Day Clock & Timecycle Systems** — `<time_data>` (13 keyframe slices), `visualsettings.dat` Leonida lat/lon ephemeris, 168 compositional `WeatherTypes` (`25` base + 8 modifier axes), `CustomClouds` (`630`), `FogVolumeProfileList` (`43`), `27` v2.0 keyframes & `49` v1.0 modifier packs (`4,593` modifiers) | Fully decoded & inspectable |

---

## Tools

| Script | Purpose |
| :--- | :--- |
| [tools/pso_decode.py](tools/pso_decode.py) | Full RAGE 9 PSO (`PSIN`/`LSCH`/`LENM`/`LSNS`/`LGID`/`LRSC`/`CHKS`) inspector, JSON decoder, and batch verifier (`scan`, `inspect`, `decode`, `verify`). `scan` records per-PSO parse errors by kind and keeps going (`--json` stays a list; summary on stderr; `--errors-json` writes the full report). |
| [tools/pso_legacy_inspect.py](tools/pso_legacy_inspect.py) | Header-level inspector for the legacy `PMAP`/`PSCH` PSO layout (`scan`, `inspect`, `verify`, `crosscheck`); imports `pso_decode`. |
| [tools/pso_inspect.py](tools/pso_inspect.py) | Lightweight RAGE 9 PSO section scanner. |
| [tools/ytd_scan.py](tools/ytd_scan.py) | Scan `textures.rpf` for RAGE 9 `pgDictionary<grcTexture>` (`.ytd`) resources and export deswizzled (`ADDR_SW_4KB_S`) DX10 `.dds` textures (`extract-dds`). |
| [tools/ttpf_inspect.py](tools/ttpf_inspect.py) | Summarize `.ttpf` (`RDS5`/`ETPF`) files, list textures, decompress `RDS5` streams, and export deswizzled (`4KB_S`/`64KB_S`) DX10 `.dds` textures (`extract-dds`). |
| [tools/script_inspect.py](tools/script_inspect.py) | Inspect `script.rpf` & `story000_script.rpf` nested RPF9 layout, 2.70 MB binary object graph, 3,321 script PSOs, and 32-slot encrypted `.ysc` catalog (`summary`, `graph`, `psos`, `encrypted`). |
| [tools/world_inspect.py](tools/world_inspect.py) | Inspect raytracing BVH4 BLASes, `crClipDictionary`/`crAnimation`, `CNavMesh` tiles, and `levels.rpf` drawables/bounds (`bvh4`, `anim`, `nav`, `levels`). |
| [tools/mesh_export.py](tools/mesh_export.py) | Decode and export RAGE 9 `.ydr`/`.ydd` meshlet drawables, `.ybn` `phBoundComposite`/`phBoundBVH` collision meshes, and `core_bvh4.rpf` BLAS metadata/AABBs to `.obj`, plus format verification (`ydr`, `ybn`, `bvh4`, `scan`, `verify`). |
| [tools/gltf_export.py](tools/gltf_export.py) | Export RAGE 9 `.ydr`/`.ydd`/`.yft` meshes (positions, decoded Slot 2 octahedral TBN normals, UVs, materials, and 8-bone/378-bone skeletons & skinning) to validated glTF 2.0 `.glb`/`.gltf` (`inspect`, `verify-normals`, `export`). |
| [tools/pbr_glb_builder.py](tools/pbr_glb_builder.py) | Verify Duff-ONB Slot 2 & Slot 11/19 tangents, inspect `grmShader` cbuf/samplers, and export fully textured PBR glTF 2.0 `.glb`s with pure-Python BC1–BC7/RGBA8 deswizzled PNGs from `.ttpf` + `textures.rpf` (`verify-tangents`, `inspect-shader`, `export`). |
| [tools/yft_inspect.py](tools/yft_inspect.py) | Scan, inspect, and export RAGE 9 `.yft` (`gtaFragType`) fragment hierarchies, breakable groups/children, `phBoundComposite` bounds, prop glass panes, and `HWGV`/`CWGV` vehicle windows (`scan`, `inspect`, `export`, `verify`). |
| [tools/vehicle_frag_analyzer.py](tools/vehicle_frag_analyzer.py) | Decode `CWGV` 2D vehicle shattermaps (ASCII + `.pgm`), inspect extended `fragTypeGroup` tuning / damaged-swap children / `+0x38` convex proxy bounds, and cross-link `.yft`s with Handling PSO & `common.rpf` perf (`shattermap`, `tuning`, `vehicle-link`). |
| [tools/handling_inspect.py](tools/handling_inspect.py) | Modular vehicle handling PSO (`data.rpf @ 0x1C35B000`, 1,097 records / 60 component types): `components`, `dump --model`, `stats --field COMP.FIELD`, `diff`, `export-csv`, `layouts`; names from `tools/handling_layouts/*.json` (`joaat_lit`-checked) |
| [tools/vehicle_runtime_scan.py](tools/vehicle_runtime_scan.py) | `static` handling evidence in the exe (descriptors, vtables, lookup leaves, RVAs only); `ids` player-vehicle id/pointer slots in `state_scan` snapshots; `find` values/vtable pointers in raw dumps |
| [tools/navmesh_export.py](tools/navmesh_export.py) | Inspect `CNavMesh` (`0x00010015`) tiles, export world-space `.obj` navmeshes, and run full-archive 512×512 `americas` grid surveys (`inspect`, `export-obj`, `grid-stats`, `verify`). |
| [tools/heightmesh_export.py](tools/heightmesh_export.py) | Inspect and export `CNavMeshHeightMesh` (`.yhm`) SwissTable SVOs, `CNavMesh` `+0xB8` GUID-sorted dynamic obstacle footprints, and `TNavMeshPoly` `+0x24`/`+0x28` flag distributions (`inspect-yhm`, `inspect-aux`, `poly-flags`, `stats`, `export-obj`). |
| [tools/anim_inspect.py](tools/anim_inspect.py) | Inspect `crSkeletonData` hierarchies/rest poses, decode `crClipDictionary`/`crAnimation`/`crBlockStream` curves, and decode `audio.rpf` `0x5C` `RSC8` 60 fps facial clips (`skeleton`, `clip`, `awc-facial`). |
| [tools/anim_export.py](tools/anim_export.py) | Decode full multi-frame `crBlockStream` (`bucket[10]` 2nd-order zigzag DPCM + `bucket[7]`/`[8]`) body & 60 fps facial animations and export to `.glb`, `.bvh`, or `.json` with optional `crSkeletonData` (`verify`, `inspect`, `export`). |
| [tools/rig_anim_export.py](tools/rig_anim_export.py) | Combine skinned `.ydd`/`.yft` meshes + `crSkeletonData` + decoded `anim.rpf` body & `audio.rpf` `0x5C` facial clips into playable animated `.glb`s, dump `crTags`/`crProperties`, and match/resolve tracks (`combine`, `inspect-tags`, `resolve-tracks`, `find-matches`). |
| [tools/world_linker.py](tools/world_linker.py) | Index all 57 `.ttpf` (`RDS5`/`ETPF`) files for direct `atHash64`/`atStringHash` lookup and trace `.ymap` → `.ytyp` → `.ydr` → `.ttpf` world asset chains (`ttdb-index`, `ttdb-lookup`, `ytyp-scan`, `ymap-scan`, `trace`, `verify`). |
| [tools/scene_export.py](tools/scene_export.py) | Scan/inspect RAGE 9 MLO interiors (`CMloArchetypeDef`/`CMloInstanceDef`), compute `.ydr`/`.ydd`/`.yft`+`.ytd` link stats, and assemble multi-entity `.ymap` blocks & MLO interiors into instanced glTF 2.0 `.glb` scenes (`mlo-scan`, `mlo-inspect`, `link-stats`, `export-ymap`, `export-mlo`). |
| [tools/dialogue_ptfx_inspect.py](tools/dialogue_ptfx_inspect.py) | Cross-link speech AWCs (`ADAT` Opus + `0x5C` facial + `0xBD` markers + `sounds_common` + `PRD0` + `script.rpf`) and inspect/survey `ptxFxList` (`.ypt`) rules, domains, behaviors, and keyframes (`dialogue-link`, `ptfx-inspect`, `ptfx-scan`). |
| [tools/hash_resolver.py](tools/hash_resolver.py) | Dynamically harvest plaintext identifiers from `d:\Games\GTA6` and resolve `atStringHash`, `atLiteralStringHash`, and `atHash64` (`MurmurHash3_x64_128`) across PSOs, AWC, and `script.rpf` (`harvest`, `resolve-pso`, `resolve-awc`, `resolve-script`, `lookup`). |
| [tools/packs_inspect.py](tools/packs_inspect.py) | Survey large pack RPF9s, decode RAGE 9 `PRD0` Swiss-table localization text, inspect `GridAtlasInfo` XMLs, and inspect `ptxFxList` (`.ypt`) VFX resources (`survey`, `text`, `grid-atlas`, `ptfx`). |
| [tools/awc_inspect.py](tools/awc_inspect.py) | Parse all 4 AWC (`ADAT` v1) flag variants & 10 chunk tags across `audio.rpf`, and export valid **Ogg Opus** (`--export-opus`) and **RIFF/WAVE XMA2** (`--export-xma2`) files. |
| [tools/movies_catalog.py](tools/movies_catalog.py) | High-speed full-archive cataloger for `movies.rpf` (`KB2n`/`KB2j` resolutions, FPS, duration, audio tracks, alpha flags). |
| [tools/rpf9_scan.py](tools/rpf9_scan.py) | Inspect RPF9 headers, list/extract unencrypted zlib XML metadata (`common.rpf`), scan/extract `.bk2` movies, and list `ADAT` audio containers. |
| [tools/exe_inspect.py](tools/exe_inspect.py) | Inspect `game_scarlett_master.exe` PE32+ headers, `.xbld` GDK/`RSG-LLVM` provenance, Scarlett hardware/middleware imports, MSVC RTTI, RAGE 9 subsystems (43 `*Store` names = 36 + 7 tail-merged via `exe_addrmap`, `aud*Sound`, shader families, 64 VFS mount paths + 1 non-VFS URI), and `.rdata` hash tokens (`summary`, `imports`, `rtti`, `subsystems`, `harvest-strings`). |
| [tools/exe_addrmap.py](tools/exe_addrmap.py) | Static address map of `game_scarlett_master.exe` (addresses and names only, no disassembly): functions, strings, RTTI, RIP/`.reloc` xrefs, `E8` call graph with `--with-leaves`/`--leaf-sources`, streaming-store map, vtable splitting/labels/hints/constructors/families, pointer runs, registration tables and handler-block readers (`functions`, `strings`, `rtti`, `xref`, `globals`, `strtables`, `stores`, `callers`, `callees`, `refs`, `leaves`, `vslots`, `vtables`, `ptrrun`, `registrars`, `bounded`, `codechains`, `blockreaders`, `shared-globals` (camera `.data`/`.bss` shortlist + random control), `index`, `verify`). |
| [tools/shader_link.py](tools/shader_link.py) | Cross-link `shaders.rpf` `SGD5` DXBC/DXIL (`PSV0` bindings, `SFI0` features) with `game_scarlett_master.exe` `.rdata` families and `grmShader` multi-layer material profiles (`scan-sgd5`, `dxil-bindings`, `cross-link`, `material-layers`). |
| [tools/motion_facial_inspect.py](tools/motion_facial_inspect.py) | Inspect RAGE 9 `MotionMatcherStore`, `PoseMatcherStore`, `RigStore` (`RIG0`), `FrameFilterStore`, `JointLimitDictStore`, and `packs.rpf` `FacialTranslation`/`ComputeGraph`/`float16` LUTs (`motion-matcher`, `pose-matcher`, `rig`, `frame-filter`, `joint-limits`, `facial-compute`). |
| [tools/gta6_paths.py](tools/gta6_paths.py) | Shared path helper: `--game-dir` (env `GTA6_DIR`, else `D:\Games\GTA6`), `--out` defaults under `D:\GTA6-work\<tool>`, optional archive positionals resolved against the game dir, read-only game-dir guard. |
| [tools/stream_scan.py](tools/stream_scan.py) | Shared bounded-memory scanning helper: `FileView` (bytes-like view of a file range; 16 MiB search window with border overlap + 1 MiB side window) and chunked `inflate()`; used by `rpf9_shaders`, `rpf9_scan`, `pso_decode`, `pso_inspect`, `awc_inspect`, `ytd_scan`, `navmesh_export`, `script_inspect` (`selftest`, `peak`). |
| [tools/doc_verify_rpf9.py](tools/doc_verify_rpf9.py) | Re-runnable verification for `docs/rpf9.md` and `docs/world_and_mounts.md`: all 22 RPF9 headers + invariants, header-region vs payload checks, streamed nested-`9FPR` scan, BOM-aware zlib XML / `CDataFileMgr` fileType counts, GDK package metadata (`headers`, `layout`, `nested`, `zlib-scan`, `gdk`). |
| [tools/doc_verify_exe.py](tools/doc_verify_exe.py) | Re-runnable verification for `docs/executable_scarlett.md`: PE header/sections/data directories, MSVC RTTI names, UTF-16LE strings, literal-string presence, PSO name matches (`pe`, `rtti`, `utf16`, `strings`, `pso-names`). Names, sizes and counts only. |
| [tools/vfs_map.py](tools/vfs_map.py) | Map VFS mounts (64 EXE paths + 1 non-VFS URI), 22-archive RPF9 + pack TTDB tree, `CDataFileMgr` `<fileType>` enums, 43 streaming `*Store` names (36 run starts + 7 tail-merged, via `exe_addrmap.py`), BOM-aware XML scan via `doc_verify_rpf9.py`, and RAGE 9 add-on/replacement modding hooks (`mounts`, `dlc-tree`, `datafile-types`, `stores-crossref`, `mod-check`). |
| [tools/ui_audio_meta_inspect.py](tools/ui_audio_meta_inspect.py) | Scan `ScaleformStore` GFx v42 movies + `fwui` `RBF0`s + `ui/loose` configs, analyze `script.rpf` 483-tree object graph resolution, and inspect `audio.rpf` Nested #0 `.dat166`/`.dat581` `aud*Sound` metadata (`ui-scan`, `scaleform-scan`, `script-graph`, `audio-meta`; `--detail` prints the doc's evidence). Streams `data.rpf`/`script.rpf` in bounded memory. |
| [tools/rpf9_shaders.py](tools/rpf9_shaders.py) | Scan, list, and extract raw-deflate `DXBC` (SM 6.6 DXIL) shaders from `SGD5` blocks inside `shaders.rpf`; `verify` re-runs the doc's framing/DXBC/DXIL checks. |
| [tools/camera_inspect.py](tools/camera_inspect.py) | Scan and inspect RAGE 9 camera PSOs (`0x71D3ED59`), `common:/data/camera.meta`, `.rdata` camera strings, native FPV/PhotoMode hooks, and decoded free-cam/director parameters (`scan-psos`, `inspect-pso`, `rdata-cams`, `fpv-audit`, `dump-params`). |
| [tools/fpv_ads_inspect.py](tools/fpv_ads_inspect.py) | FPV/ADS comparison: `cam-fpv`, `weapons-ads`, `anim-fpv`, `text-settings`, `gating-audit` (read-only, prints only). |
| [tools/weather_time_inspect.py](tools/weather_time_inspect.py) | Inspect RAGE 9 weather, time-of-day clock, volumetric clouds/fog, `visualsettings.dat`, and timecycle v2.0/v1.0 XML payloads in `common.rpf` and `.rdata` (`scan-xmls`, `weather-types`, `time-samples`, `timecycle-summary`, `rdata-weather`, `hashes`: joaat/joaat_lower anchor table of weather names + `weather_types.txt` for the Fireball time/weather plugin). |
| [tools/state_scan_diff.py](tools/state_scan_diff.py) | Find live clock and weather state in VIctory `VICTORY_SNAPSHOT` title-memory snapshots by value: weather-hash slots with prev/next/interp neighbours, time-of-day fields advancing with wall time, ms per game minute (`info`, `weather`, `clock`). |

---

## Quick Usage Examples

```powershell
# Decode & verify 50 RAGE 9 PSO files from data.rpf
python tools/pso_decode.py verify "d:\Games\GTA6\data.rpf" --limit 50 --max-mb 16

# Extract deswizzled DX10 .dds textures from textures.rpf or a .ttpf file
python tools/ytd_scan.py "d:\Games\GTA6\textures.rpf" --limit 5 --max-mb 16
python tools/ttpf_inspect.py "d:\Games\GTA6\data\ttdb\ui\platform.ttpf" summary

# Inspect script archives, BVH4/anim/nav/levels, audio, and movies
python tools/script_inspect.py summary "d:\Games\GTA6\script.rpf"
python tools/world_inspect.py bvh4 "d:\Games\GTA6\pack\core_bvh4\core_bvh4.rpf" --max-mb 8 --limit 5
python tools/awc_inspect.py "d:\Games\GTA6\audio.rpf" --max-mb 32 --limit 5
python tools/movies_catalog.py "d:\Games\GTA6\movies.rpf" --limit 10

# Wave 2: 3D mesh/bound/navmesh OBJ export, skeletons/clips/facials, hash resolver & packs/localization
python tools/mesh_export.py ydr "d:\Games\GTA6\levels.rpf" --offset 0x1C5F17000 --out
python tools/mesh_export.py ybn "d:\Games\GTA6\levels.rpf" --offset 0x8DD9E4000 --out
python tools/navmesh_export.py grid-stats "d:\Games\GTA6\navmeshes.rpf"
python tools/anim_inspect.py clip "d:\Games\GTA6\anim.rpf" --offset 0x05BF3F000 --limit 1
python tools/anim_inspect.py awc-facial "d:\Games\GTA6\audio.rpf" --sample --sample-mb 8 --limit 2 --stop-at-limit
python tools/hash_resolver.py --game-dir "d:\Games\GTA6" --fast resolve-script "d:\Games\GTA6\script.rpf" --limit 10
python tools/packs_inspect.py text "d:\Games\GTA6\data.rpf" --lang-index 0 --lookup 0x1853B00E
python tools/packs_inspect.py ptfx "d:\Games\GTA6\data.rpf" --offset 0xB07000 --max-mb 4 --limit 5

# Wave 3: glTF 2.0 (TBN + skinning), bucket[10] anim export, .yft fragments, .yhm SVO + obstacles, & world/TTDB linker
python -B tools/gltf_export.py verify-normals "d:\Games\GTA6\levels.rpf" --offset 0x01C5F17000
python -B tools/gltf_export.py export "d:\Games\GTA6\packs.rpf" --offset 0x0047827000
python -B tools/anim_export.py verify "d:\Games\GTA6\anim.rpf" --sample --sample-mb 2 --limit 25
python -B tools/anim_export.py export "d:\Games\GTA6\anim.rpf" --offset 0x0276B1000
python -B tools/yft_inspect.py inspect "d:\Games\GTA6\levels.rpf" --offset 0x10D84D6000
python -B tools/heightmesh_export.py inspect-yhm "d:\Games\GTA6\navmeshes.rpf" --offset 0x17CDEA000
python -B tools/heightmesh_export.py export-obj "d:\Games\GTA6\navmeshes.rpf" --grid 254 269
python -B tools/world_linker.py ttdb-lookup INFO_MRSH AD_SCOO 0x9BF85C063EEBEC40
python -B tools/world_linker.py trace "d:\Games\GTA6\pack\shared_minigame000\shared_minigame000.rpf" --limit 5

# Wave 4: Textured PBR glTF, rigged animated glTF, MLO & world scenes, vehicle shattermaps/handling, dialogue & PTFX
python -B tools/pbr_glb_builder.py export "d:\Games\GTA6\packs.rpf" --offset 0x0047827000 --game-dir "d:\Games\GTA6" --max-tex-size 256
python -B tools/rig_anim_export.py combine --mesh-rpf "d:\Games\GTA6\packs.rpf" --mesh-offset 0x0080B4B000 --skeleton-rpf "d:\Games\GTA6\packs.rpf" --skeleton-offset 0x0045404000 --anim-rpf "d:\Games\GTA6\anim.rpf" --anim-offset 0x0276B1000 --anim-index 2 --facial-rpf "d:\Games\GTA6\audio.rpf" --facial-offset 0x5A629E000 --facial-stream 0 -o "D:\GTA6-work\rig_anim_export\ped_combined.glb"
python -B tools/scene_export.py export-ymap "d:\Games\GTA6\pack\shared_minigame000\shared_minigame000.rpf" --ymap-offset 0x27521000
python -B tools/vehicle_frag_analyzer.py shattermap "d:\Games\GTA6\levels.rpf" --offset 0x10D84D6000 --window windscreen
python -B tools/vehicle_frag_analyzer.py vehicle-link "d:\Games\GTA6\levels.rpf" --offsets 0x10D84D6000 0x1160AB9000
python -B tools/dialogue_ptfx_inspect.py dialogue-link "d:\Games\GTA6\audio.rpf" --offset 0x5A629E000 --streams 20 --audio-config "d:\Games\GTA6\audio.rpf"
python -B tools/dialogue_ptfx_inspect.py ptfx-inspect "d:\Games\GTA6\data.rpf" --offset 0xB13000 --effect graffiti_super_paint_spray --show-keyframes

# Scarlett Executable (game_scarlett_master.exe) metadata, imports, RTTI, & RAGE 9 subsystems
python -B tools/exe_inspect.py summary "d:\Games\GTA6\game_scarlett_master.exe"
python -B tools/exe_inspect.py imports "d:\Games\GTA6\game_scarlett_master.exe" --scarlett-only
python -B tools/exe_inspect.py subsystems "d:\Games\GTA6\game_scarlett_master.exe"
python -B tools/exe_addrmap.py verify --game-dir "d:\Games\GTA6"

# Wave 5: Shader pipeline cross-link, Motion Matching/Rig/Facial Compute, VFS/DLC architecture, & UI/Script/Audio metadata
python -B tools/shader_link.py cross-link
python -B tools/motion_facial_inspect.py pose-matcher "d:\Games\GTA6\anim.rpf"
python -B tools/vfs_map.py dlc-tree
python -B tools/ui_audio_meta_inspect.py scaleform-scan "d:\Games\GTA6\data.rpf" --limit 5
```
