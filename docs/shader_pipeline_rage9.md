# RAGE 9 Shader & Material Pipeline (`shaders.rpf` × `game_scarlett_master.exe` × `grmShader`)

Empirical cross-link of the **4,872 DXBC/DXIL SM 6.6 shaders** in `d:\Games\GTA6\shaders.rpf`, the shader technique families in `d:\Games\GTA6\game_scarlett_master.exe` (`.rdata`), and `grmShader` material parameter blocks across `.ydr`/`.ydd`/`.yft` drawables in `levels.rpf` and `packs.rpf`.

> **Companion CLI:** [`tools/shader_link.py`](../tools/shader_link.py) (`scan-sgd5`, `dxil-bindings`, `cross-link`, `material-layers`) — standalone, zero-dependency Python 3 (`python -B`).  
> **Scope:** Read-only asset, DXBC/PSV0 metadata, and material pipeline analysis. No DRM/encryption key extraction, disassembly, or bulk copyrighted dumps.

---

## 1. `SGD5` DXBC / DXIL SM 6.6 Container Architecture (`shaders.rpf`)

All **4,872 verified intact `DXBC` containers** in `shaders.rpf` (`392.62 MB`, `88.94 MB` intact / `303.69 MB` zero-filled) share an identical 7-chunk layout compiled for **Shader Model 6.6** on Xbox Series X|S (AMD RDNA2):

| Chunk | Count | Role in RAGE 9 / Scarlett Shipping Builds |
| :--- | ---: | :--- |
| `SFI0` | 4,872 | 64-bit `D3D_SHADER_FEATURE_*` bitmask (SM 6.6 bindless, FP16, Wave32/64) |
| `ISG1` | 4,872 | Input signature elements (e.g., `TEXCOORD0`: 1,273, `COLOR0`: 1,070, `POSITION0`: 571, `SV_Position0`: 381) |
| `OSG1` | 4,872 | Output signature elements (`SV_Position0`: 2,420, `TEXCOORD0`: 1,977, `SV_Target0`: 1,150) |
| `PSV0` | 4,872 | **`PSVRuntimeInfo2` (52 B header)** + `PSVResourceBindInfo1` (24 B/entry) resource binding table |
| `HASH` | 4,872 | DXBC shader digest |
| `DXIL` | 4,872 | **`NOBC` (100% = 4,872/4,872)** — LLVM 3.7 bitcode stripped by Xbox `dxc_xs`; holds `XDAT`/`XBCH` precompiled headers |
| `PRIV` | 4,872 | Scarlett AMD RDNA2 compiled ISA & private hardware metadata (`dc e2 ..`) |

> [!NOTE]
> `RDEF` and `STAT` reflection chunks are **100% stripped** in `master` builds (`0 / 4,872`). All runtime resource-binding metadata is carried in **`PSV0` (`PSVRuntimeInfo2` + `PSVResourceBindInfo1`)**, while material-level shader/sampler/constant names are stored as 32-bit `atStringHash` (JOAAT) hashes inside drawable `grmShader` parameter descriptors.

### 1.1 Stage Distribution & `SGD5` Flag Matrix

| DXIL Stage | `prog_type` | Total | `flag=0x41` | `flag=0x32` | `flag=0x3C` | `flag=0x40` | Primary Pipeline Role |
| :--- | :-: | ---: | ---: | ---: | ---: | ---: | :--- |
| **`ms_6_6`** (Mesh) | `13` | **1,608** (33.0%) | 1,608 | — | — | — | Meshlet geometry & PN-triangle tessellation (`threads=(128,1,1)`) |
| **`cs_6_6`** (Compute) | `5` | **1,295** (26.6%) | 657 | 441 | 197 | — | Raytracing material resolve (`CS_RaytracingResolve_*`), BVH skinning, culling, lighting, post-FX (`threads=(32,1,1)` Wave32) |
| **`ps_6_6`** (Pixel) | `0` | **1,157** (23.7%) | — | 1,157 | — | — | G-buffer / visibility / composite / transparency passes |
| **`vs_6_6`** (Vertex) | `1` | **812** (16.7%) | — | 796 | — | 16 | Fullscreen triangles, shadows (`0x40`: `VS_ShadowRender_*`), legacy/non-meshlet draws |
| `as_6_6` / `lib_6_6` / `gs` / `hs` / `ds` | — | **0** | — | — | — | — | Not present in intact `shaders.rpf` region |

### 1.2 SM 6.6 Hardware Feature Usage (`SFI0`)

| `SFI0` Bit | D3D12 Feature Flag | Shaders | % of 4,872 | Architectural Significance |
| :-: | :--- | ---: | ---: | :--- |
| 25 | `RESOURCE_DESCRIPTOR_HEAP_INDEXING` | **2,132** | 43.8% | SM 6.6 bindless `ResourceDescriptorHeap[]` for material textures & buffers |
| 26 | `SAMPLER_DESCRIPTOR_HEAP_INDEXING` | **1,624** | 33.3% | SM 6.6 bindless `SamplerDescriptorHeap[]` |
| 18 | `NATIVE_16BIT_OPS` | **1,363** | 28.0% | RDNA2 packed FP16/INT16 ALU (`float16_t` / `min16float`) |
| 14 | `WAVE_OPS` | **790** | 16.2% | RDNA2 Wave32/Wave64 ballot/shuffle/reduction intrinsics |
| 2 | `UAVS_AT_EVERY_STAGE` | **84** | 1.7% | UAV writes from non-compute stages |
| 11 | `TYPED_UAV_LOAD_ADDITIONAL_FORMATS` | **59** | 1.2% | Extended typed UAV loads |
| 15 | `INT64_OPS` | **35** | 0.7% | 64-bit integer / atomic operations |
| 3 | `64_UAVS` | **26** | 0.5% | >8 simultaneous UAV slots |

---

## 2. DXIL `PSV0` Resource Bindings & D3D12 Register-Space Architecture

Across **4,652 shaders with `PSV0` bindings**, `shader_link.py dxil-bindings` extracts **84,067 total resource bindings** (`SRVTyped`: 30,510, `SRVStructured`: 26,196, `CBV`: 12,011, `Sampler`: 6,210, `SRVRaw`: 5,511, `UAVTyped`: 3,195, `UAVStructured`: 292, `UAVRaw`: 142) including **45 `RTAccelerationStructure`** (TLAS/BVH) bindings.

RAGE 9 partitions its D3D12 root signature cleanly across **4 register spaces (`space0`..`space3`)**:

| Space | Total Bindings | Resource Types Observed | Top Register Slots (`count`) | Pipeline Role |
| :---: | ---: | :--- | :--- | :--- |
| **`space0`** | **46,877** | `SRVTyped` (21,540), `SRVStructured` (18,040), `CBV` (4,987), `SRVRaw` (1,987), `UAV*` (323) — **0 Samplers** | `b500`(1,953), `b13`(424), `b503`(338), `b502`(264), `t7`(793), `t13`(668) | **Per-effect / Local pass & material bindings** (`b500`..`b503` = local/root constants & material cbufs; `t*` = local SRVs) |
| **`space1`** | **34,686** | `SRVTyped` (8,970), `SRVStructured` (8,156), `CBV` (6,218), **`Sampler` (6,210 — 100% of all samplers)**, `UAVTyped` (3,030), `SRVRaw` (1,826), `UAV*` (276) | `b0`(2,648), `b4`(551), `s0`(1,181), `s1`(692), `s3`(612), `t2`(773), `u32`(251) | **Global engine & shared sampler table** (`b0` = global frame/scene cbuf; `s*` = shared static/dynamic sampler table; global G-buffer, lighting, BVH, UAV targets) |
| **`space2`** | **806** | **`CBV` only (100%)** | `b7`(430), `b4`(349), `b10`(24), `b20`(3) | **Per-draw / Per-instance / Skinning constant buffers** |
| **`space3`** | **1,698** | **`SRVRaw` only (100%)** | `t0`(645), `t4`(503), `t2`(277), `t1`(269), `t5`(4) | **Raw geometry / meshlet / vertex / index `ByteAddressBuffer` streams** |

---

## 3. Cross-Link: `shaders.rpf` (`SGD5`) × `game_scarlett_master.exe` (`.rdata`)

`shaders.rpf` contains **265 unique colon-prefixed effect namespaces** (`<effect>:<entry>_<hash>_Wrapped`, totaling **1,276 shaders**) plus **3,596 `<global>` shaders**.
- **Exact `.rdata` overlap:** **75 / 265 (28.3%)** `SGD5` effect names appear verbatim in `game_scarlett_master.exe` `.rdata`.
- **Alphabetical truncation boundary:** The last intact effect in `shaders.rpf` is **`standard_vehicle_2lyr_emissive_brakedisc_inst`**. All families sorting alphabetically after `standard_vehicle_2lyr_*` (`terrain_*`, `tiled_*`, `vfx_*`, `water_*`, `weapon_*`) reside in the zero-filled 77.3% tail of `shaders.rpf`, while their technique names survive in `game_scarlett_master.exe` `.rdata`.

| Technique Family | `.rdata` Names | `SGD5` Effects | Exact Overlap | `SGD5` Shaders | Observed `SGD5` Stages | Representative Effects |
| :--- | ---: | ---: | ---: | ---: | :--- | :--- |
| **`ped_*`** | 42 | **51** | **31** | 170 | `cs_6_6`: 170 | `ped_skinning_cs`, `ped_standard_head_cs`, `ped_standard_garment_2lyr`, `ped_standard_muv_anisotropy_sheen_secmo` |
| **`standard_*`** | 14 | **116** | **3** | 352 | `cs_6_6`: 352 | `standard_vehicle_2lyr`, `standard_vehicle_2lyr_clearcoat`, `standard_uber_4lyr_dpm_dfm_dm_hbb`, `standard_uber_8lyr_pxm_hbb` |
| **`deferred_*`** | 8 | **6** | **6** | 26 | `cs_6_6`: 26 | `deferred_tiled`, `deferred_lighting` |
| **`bvh_*`** | 2 | **2** | **2** | 41 | `cs_6_6`: 41 | `bvh_skinning` (`CSComputeSkinningDefault`, `CSComputeSkinningSecMotion`), `bvh_skinning_smh` |
| **`postfx_*`** | 6 | **3** | **3** | 30 | `cs_6_6`: 30 | `postfx_aces`, `postfx_lut`, `postfx_splines` |
| **`cascadeshadows_*`** | 3 | **3** | **3** | 37 | `cs_6_6`: 37 | `cascadeshadows_rendering`, `cascadeshadows_classify`, `cascadeshadows_processing` |
| `water_*` / `weapon_*` / `deepsurface_*` / `vfx_*` / `tiled_*` / `terrain_*` / `road_*` / `river_*` / `sky_*` / `scaleform_*` / `minimap_*` | 81 | 0 | 0 | 0 | — | Preserved in `.rdata` (located in zero-filled tail of `shaders.rpf` or non-colon global kernels) |

> [!IMPORTANT]
> Every colon-prefixed material shader in `standard_*` (352) and `ped_*` (170) is a **`cs_6_6` Wave32 (`32×1×1`) compute kernel** (`CS_RaytracingResolve_*`) with `RESOURCE_DESCRIPTOR_HEAP_INDEXING` + `SAMPLER_DESCRIPTOR_HEAP_INDEXING`, confirming RAGE 9's bindless compute-based raytracing/visibility material resolve pipeline.

---

## 4. `grmShader` Material Layers & JOAAT Hash-Resolution Rates

Combining the **265 `shaders.rpf` effect names**, **98,870 `.rdata` identifier tokens**, and **RAGE 9 shader/PBR grammar** raises shader-preset resolution from 1 known name (`standard`) to **91.7% of all material occurrences** across a 677-asset / 3,153-material multi-category corpus in `levels.rpf` and `packs.rpf`:

### 4.1 Empirical Hash-Resolution Rates (677 Assets, 3,153 Materials)

| Corpus Window (`Archive @ Offset`, 32 MB each) | Assets (Types) | Mats | Shader Presets (Occ / Unique) | Samplers (Occ / Unique) | Cbuf Constants (Occ / Unique) |
| :--- | :--- | ---: | :---: | :---: | :---: |
| **`levels_static`** (`levels.rpf @ 0x01C5000000`) | 74 (`.ydr`) | 903 | **89.0%** (21/39) | **68.2%** (9/48) | **16.2%** (22/269) |
| **`levels_cloth`** (`levels.rpf @ 0x046E000000`) | 68 (`.ydr`) | 1,173 | **87.7%** (25/44) | **63.4%** (9/49) | **16.1%** (22/310) |
| **`levels_veh`** (`levels.rpf @ 0x10D8000000`) | 253 (250 `.yft`, 3 `.ydr`) | 795 | **97.7%** (8/11) | **18.9%** (9/34) | **10.7%** (16/149) |
| **`packs_peds`** (`packs.rpf @ 0x0047000000`) | 282 (`.ydd`) | 282 | **100.0%** (12/12) | **66.4%** (4/13) | **23.7%** (7/39) |
| **Combined Corpus** | **677** | **3,153** | **91.7%** (2,892/3,153; 48/78u) | **41.5%** (14,005/33,757) | **14.8%** (28,324/191,346) |

### 4.2 Multi-Layer PBR Material Profiles (`grmShader` Parameter Blocks)

| Material Family / Preset | `grmShader` Hash | Draw Bucket | Param Block | Samplers | Constants | Key Resolved Parameters & Pipeline Link |
| :--- | :---: | :-: | ---: | :-: | :-: | :--- |
| **`standard`** (base opaque PBR) | `0xBCF03FC1` | `1` (opaque) | `344 B` | 6 | 49 | `DiffuseTex`, `BumpTex`, `SpecularTex`, `SpecularTex2`, `TintPaletteTex`, `tintOverride`, `bumpiness` |
| **`standard_2lyr`** / **`standard_2lyr_pxm`** | `0x77D8AB27` / `0xB217B263` | `1` | `632 B` | 12 | 92–96 | Dual-layer blend (`DiffuseTex`, `DiffuseTex2`, `blendOffset`, `blendIntensity`, `blendSoftness`, `puddleHeightBias`) + PXM |
| **`standard_vehicle_2lyr`** / **`_lod`** | `0x4AA38282` / `0x476AC73A` | `1` | `576 B` | **23** | **75** | 2-layer vehicle paint/clearcoat (`TintPaletteTex`, `DiffuseTex`, `DirtDiffuseTex`, `DustTexture`, `ScratchTexture`, `dirtTileScale`, `dirtRoughness`, `blendSoftness`, `blendIntensity`, `puddleMaskScale`, `tintOverride`); linked to `standard_vehicle_2lyr:CS_RaytracingResolve_*` (92–96 PSV0 bindings) |
| **`standard_vehicle_glass`** | `0xFA9CC069` | `2` (alpha/glass) | `584 B` | 18 | 72 | Vehicle glass/crack (`DiffuseTex`, `BumpTex`, `SpecularTex`, `SpecularTex2`, `fresnel`, `specMapIntMask`, `bumpiness`, `transmission_roughness=0.0`); paired with `.rdata` `standard_vehicle_glass_crack` |
| **`standard_vehicle_alpha`** | `0x389206D1` | `2` | `536 B` | 14 | 69 | Transmissive vehicle parts (`transmission_roughness=0.85`, `fresnel`, `dirtTileScale`) |
| **`standard_vehicle_emissive_layer`** | `0x5A693BBE` | `1` | `424 B` | 8 | 56 | Vehicle emissive lights (`EmissiveTex`, `emissiveMultiplier`, `emissiveColorMultiplier`); paired with `standard_emissive_lightmap_v2` in `.rdata` |
| **`ped_standard_muv`** / **`_secmo`** | `sgd5_effect` | `1` | `232 B` | 4 | 29 | Multi-UV ped garment/armor + secondary motion (`SpecularTex`, `BumpTex`, `SpecularTex2`, `specularColor`, `wrinkleMultiplier`); paired with `ped_standard_garment_2lyr:CS_RaytracingResolve_*` (105–109 PSV0 bindings) & `bvh_skinning:CSComputeSkinningSecMotion` |
| **`standard_secmo`** / **`standard_dirt_cutout_secmo`** | `0xB18928D9` / `sgd5_effect` | `1` | `344–432 B` | 6–7 | 49–61 | Secondary-motion cloth/foliage props (e.g., `fh_shl_01_housea_01_01_cloth.#dr` with Slot 8 `0x8C` cloth bindings) |
| **`standard_decal`** / **`standard_decal_blend`** / **`standard_pxm_decal`** | `0xE0B4C573` / `0xD41DDCC3` / `0xEA9CCE3A` | `4` (decal) | `360–392 B` | 6 | 47–59 | Deferred/blended decals (bucket `4`) |

> **Draw Bucket Mapping (verified):** `1` = opaque G-buffer, `2` = alpha / transmissive / glass, `4` = decals (`standard_decal*`), `8` = cutout (`standard_vehicle_2lyr_cutout`).

---

## 5. Verified CLI Usage (`tools/shader_link.py`)

```powershell
# 1. Scan all 4,872 SGD5 DXBC/DXIL shaders, SM 6.6 stages, SFI0 features, and effect namespaces
python -B tools/shader_link.py scan-sgd5 --top 15

# 2. Inspect PSV0 resource bindings & 4-space D3D12 register-space layout (or filter by effect/stage)
python -B tools/shader_link.py dxil-bindings --limit 3
python -B tools/shader_link.py dxil-bindings --effect standard_vehicle_2lyr --limit 6
python -B tools/shader_link.py dxil-bindings --effect ped_standard_garment_2lyr --limit 4
python -B tools/shader_link.py dxil-bindings --effect bvh_skinning --limit 4

# 3. Cross-link shaders.rpf effects against game_scarlett_master.exe .rdata shader families
python -B tools/shader_link.py cross-link

# 4. Scan grmShader materials across levels.rpf/packs.rpf (or inspect a single drawable offset)
python -B tools/shader_link.py material-layers --top 20
python -B tools/shader_link.py material-layers --rpf d:\Games\GTA6\levels.rpf --offset 0x10D84D6000
```
