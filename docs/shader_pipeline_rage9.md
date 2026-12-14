# RAGE 9 Shader & Material Pipeline (`shaders.rpf` × `game_scarlett_master.exe` × `grmShader`)

> **Tool:** [`tools/shader_link.py`](../tools/shader_link.py) (`scan-sgd5`, `dxil-bindings`, `cross-link`, `material-layers`), [`tools/rpf9_shaders.py`](../tools/rpf9_shaders.py) (`xdat`)
> **Scope:** Read-only asset, DXBC/PSV0 metadata, and material pipeline analysis. No DRM/encryption key extraction, disassembly, or bulk copyrighted dumps.

## Overview

Empirical cross-link of the **26,503 DXBC/DXIL SM 6.6 shaders** in `D:\Games\GTA6\shaders.rpf`, the shader technique families in `game_scarlett_master.exe` (`.rdata`), and `grmShader` material parameter blocks across `.ydr`/`.ydd`/`.yft` drawables in `levels.rpf` and `packs.rpf`. Record framing and the `XDAT`/`FSSM` layout are in [shaders_sgd5.md](shaders_sgd5.md).

### Changes in T067 (what changed and why)

The earlier version of this doc was measured on a copy of `shaders.rpf` in which 303.69 MB were zero-filled, so only 4,872 shaders were readable. The current dump (same size, 411,695,600 B, dated 2026-12-06) has 0 zero-filled bytes and 26,503 shaders (V1). Every count in §1–§3 was re-run on the full file.

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| 4,872 shaders; no `gs`. | 26,503 shaders: ps 12,101, ms 9,282, cs 2,689, vs 2,236, **gs 195**; flag `0x42` (4 cs) is new. | V1. |
| `PRIV` = "Scarlett AMD RDNA2 compiled ISA". | `PRIV` is 8–560 B (median 380) and always starts `dc e2`: too small for ISA. The native GPU programs are in the `DXIL` part's `XDAT` body (`XBCH` → `FSSM`). | V4 (`rpf9_shaders.py xdat`). |
| cs is "Wave32 (`32×1×1`)". | Wave mode is per program: CS wave32 1,535 / wave64 1,154; PS wave32 1,127 / wave64 10,974; VS, MS, ES, GS always wave64. | V4. **Hypothesis:** the bit meaning comes from an external tool's `FSSM` layout. |
| 265 effect namespaces (1,276 shaders), 3,596 global; 75/265 in `.rdata`. | **573** namespaces (2,633 shaders), 23,870 global; **130/573** in `.rdata`. | V3. |
| "Alphabetical truncation boundary": `terrain_*`, `tiled_*`, `vfx_*`, `water_*`, `weapon_*` sit in a zero-filled tail. | No truncation. Those families are in `shaders.rpf` (`water_` 13 effects/142 shaders, `terrain_` 10/26, `vfx_` 7/63, `weapon_` 10/30, `tiled_` 1/11). The last effect alphabetically is `weathering`. | V3. `shader_link.py cross-link` no longer prints the "zero-filled tail" remark. |

---

## 1. `SGD5` DXBC / DXIL SM 6.6 Container Architecture (`shaders.rpf`)

All **26,503 `DXBC` containers** in `shaders.rpf` (`392.62 MB`, 0 MB zero-filled) share an identical 7-chunk layout compiled for **Shader Model 6.6** on Xbox Series X|S (V1):

| Chunk | Count | Role |
| :--- | ---: | :--- |
| `SFI0` | 26,503 | 64-bit `D3D_SHADER_FEATURE_*` bitmask |
| `ISG1` | 26,503 | Input signature elements |
| `OSG1` | 26,503 | Output signature elements |
| `PSV0` | 26,503 | **`PSVRuntimeInfo2` (52 B header)** + `PSVResourceBindInfo1` (24 B/entry) resource binding table |
| `HASH` | 26,503 | DXBC shader digest |
| `DXIL` | 26,503 | **`NOBC` stub (26,503/26,503)**: no LLVM bitcode. The body is `XDAT`, whose kind-`0x0D` entry is an `XBCH` v3 header + zlib stream that inflates to an `FSSM` v`0x101` native-program table (26,698 tables; 195 containers carry 2) |
| `PRIV` | 26,503 | Small private block, 8–560 B, always starting `dc e2` |

> [!NOTE]
> `RDEF` and `STAT` reflection chunks are absent (only the 7 FourCCs above occur, V1). All runtime resource-binding metadata is in **`PSV0`**, while material-level shader/sampler/constant names are stored as 32-bit `atStringHash` (JOAAT) hashes inside drawable `grmShader` parameter descriptors.

### 1.1 Stage Distribution & `SGD5` Flag Matrix

| DXIL Stage | `prog_type` | Total | `0x41` | `0x32` | `0x3C` | `0x40` | `0x42` | Examples |
| :--- | :-: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| **`ps_6_6`** (Pixel) | `0` | **12,101** | 3 | 11,962 | — | 136 | — | `PS_ClearCube_*`, `PS_ShadowRender_CSM_*` (`0x40`) |
| **`ms_6_6`** (Mesh) | `13` | **9,282** | 9,282 | — | — | — | — | `MSNC_VS_Cable_*`, `MST_DS_PNTri_*` |
| **`cs_6_6`** (Compute) | `5` | **2,689** | 1,186 | 1,055 | 444 | — | 4 | `*:CS_RaytracingResolve_*`, `cable:MSTS_VS_PNTri_*` (`0x3C`), `*:CS_WavePerSplineConstraint_*` (`0x42`) |
| **`vs_6_6`** (Vertex) | `1` | **2,236** | — | 2,220 | — | 16 | — | `VS_AlphaTransmissionFullScreenTri_*`, `VS_ShadowRender_*` (`0x40`) |
| **`gs_6_6`** (Geometry) | `2` | **195** | — | 195 | — | — | — | `GS_VoxelizeGeneric_*` |
| `as` / `lib` / `hs` / `ds` | — | **0** | — | — | — | — | — | Not present |

`FSSM` slots used per container (V4): PS 12,101; MS 9,282; CS 2,689; VS 2,041; ES+VS 195; GS 195. The 2,236 `vs` containers = 2,041 with a VS program + 195 with two native programs (VS and ES). **Hypothesis:** the ES copy is the same vertex shader compiled for use in front of the 195 `GS_VoxelizeGeneric_*` geometry shaders.

### 1.2 SM 6.6 Hardware Feature Usage (`SFI0`)

| D3D12 Feature Flag | Shaders | % of 26,503 |
| :--- | ---: | ---: |
| `RESOURCE_DESCRIPTOR_HEAP_INDEXING` | **18,227** | 68.8% |
| `NATIVE_16BIT_OPS` | **11,451** | 43.2% |
| `SAMPLER_DESCRIPTOR_HEAP_INDEXING` | **10,584** | 39.9% |
| `WAVE_OPS` | **6,603** | 24.9% |
| `INT64_OPS` | **989** | 3.7% |
| `UAVS_AT_EVERY_STAGE` | **912** | 3.4% |
| `ATOMIC_INT64_TYPED` | **685** | 2.6% |
| `TYPED_UAV_LOAD_ADDITIONAL_FORMATS` | **341** | 1.3% |
| `64_UAVS` | **85** | 0.3% |
| `TILED_RESOURCES` | **30** | 0.1% |
| `ROVS` | **10** | 0.0% |
| `DOUBLES` | **5** | 0.0% |

---

## 2. DXIL `PSV0` Resource Bindings & D3D12 Register-Space Architecture

Across **25,868 shaders with `PSV0` bindings** (of 26,503), `shader_link.py dxil-bindings` extracts **445,394 resource bindings**: `SRVStructured` 170,204, `SRVTyped` 119,715, `CBV` 73,547, `SRVRaw` 36,841, `Sampler` 31,926, `UAVTyped` 11,256, `UAVStructured` 1,435, `UAVRaw` 470. Resource kinds include **113 `RTAccelerationStructure`** bindings (V2).

The bindings fall into **4 register spaces (`space0`..`space3`)**:

| Space | Total Bindings | Resource Types (count) | Top Register Slots (`count`) | **Hypothesis:** role |
| :---: | ---: | :--- | :--- | :--- |
| **`space0`** | **254,349** | `SRVStructured` 103,757, `SRVTyped` 100,218, `CBV` 28,523, `SRVRaw` 16,781, `UAVTyped` 3,902, `UAVStructured` 964, `UAVRaw` 204 — **0 Samplers** | `b500` (14,330), `b11` (2,167), `b501` (1,930), `t12` (6,935), `t24` (4,921) | Per-effect / per-pass bindings |
| **`space1`** | **168,780** | `SRVStructured` 66,447, `CBV` 33,046, **`Sampler` 31,926 (all samplers)**, `SRVTyped` 19,497, `SRVRaw` 9,773, `UAVTyped` 7,354, `UAVStructured` 471, `UAVRaw` 266 | `b0` (16,508), `s0` (4,059), `s3` (3,679), `t14` (6,490), `u32` (504) | Global engine tables and the shared sampler table |
| **`space2`** | **11,978** | **`CBV` only** | `b4` (9,181), `b7` (2,020), `b5` (467), `b10` (274) | Per-draw / per-instance constant buffers |
| **`space3`** | **10,287** | **`SRVRaw` only** | `t5` (3,190), `t4` (1,738), `t0` (1,706), `t2` (1,126) | Raw geometry / meshlet `ByteAddressBuffer` streams |

---

## 3. Cross-Link: `shaders.rpf` (`SGD5`) × `game_scarlett_master.exe` (`.rdata`)

`shaders.rpf` contains **573 unique colon-prefixed effect namespaces** (`<effect>:<entry>_<hash>_Wrapped`, **2,633 shaders**) plus **23,870 `<global>` shaders** (V3). The largest namespaces are `scattering_transmittance_system` 129, `indirect_light_probes` 72, `indirect_diffuse_lighting` 71, `compute_graph_ops` 65, `im` 42, `ShallowWaterSim` 41, `water_underwater_mask` 41, `bvh_skinning` 39.
- **Exact `.rdata` overlap:** **130 / 573 (22.7%)** `SGD5` effect names appear verbatim in `game_scarlett_master.exe` `.rdata`.
- The last effect alphabetically is `weathering`; there is no truncation boundary.

| Technique Family | `.rdata` Names | `SGD5` Effects | Exact Overlap | `SGD5` Shaders | Observed `SGD5` Stages |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **`ped_*`** | 42 | 51 | 31 | 170 | `cs_6_6`: 170 |
| **`standard_*`** | 14 | 194 | 3 | 588 | `cs_6_6`: 588 |
| **`water_*`** | 22 | 13 | 10 | 142 | `cs_6_6`: 142 |
| **`weapon_*`** | 8 | 10 | 6 | 30 | `cs_6_6`: 30 |
| **`vfx_*`** | 6 | 7 | 4 | 63 | `cs_6_6`: 63 |
| **`deferred_*`** | 8 | 6 | 6 | 26 | `cs_6_6`: 26 |
| **`tiled_*`** | 5 | 1 | 1 | 11 | `cs_6_6`: 11 |
| **`bvh_*`** | 2 | 2 | 2 | 41 | `cs_6_6`: 41 |
| **`postfx_*`** | 6 | 3 | 3 | 30 | `cs_6_6`: 30 |
| **`cascadeshadows_*`** | 3 | 3 | 3 | 37 | `cs_6_6`: 37 |
| **`terrain_*`** | 3 | 10 | 3 | 26 | `cs_6_6`: 26 |
| **`sky_*`** | 3 | 3 | 3 | 9 | `cs_6_6`: 9 |
| `deepsurface_*` / `road_*` / `river_*` / `scaleform_*` / `minimap_*` | 7 / 5 / 5 / 14 / 3 | 0 | 0 | 0 | — |

**Hypothesis:** the families with `.rdata` names but no `SGD5` effects use un-namespaced (`<global>`) kernels, or live in another shader store.

> [!IMPORTANT]
> Every colon-prefixed material shader in the families above is a **`cs_6_6`** compute kernel (mostly `CS_RaytracingResolve_*`). **Hypothesis:** this is a bindless, compute-based raytracing/visibility material resolve pipeline.

---

## 4. `grmShader` Material Layers & JOAAT Hash-Resolution Rates

Combining the **265 `shaders.rpf` effect names** (the count from the earlier partial copy; §4 was not re-run in T067), **98,870 `.rdata` identifier tokens**, and **RAGE 9 shader/PBR grammar** raises shader-preset resolution from 1 known name (`standard`) to **91.7% of all material occurrences** across a 677-asset / 3,153-material multi-category corpus in `levels.rpf` and `packs.rpf`:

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

## 5. Verification (`tools/shader_link.py`, `tools/rpf9_shaders.py`)

All commands are read-only. They default to `D:\Games\GTA6\shaders.rpf`.

**V1. Stages, chunks, flags, `SFI0`:**
```
python -B tools/shader_link.py scan-sgd5 --top 20
python -B tools/rpf9_shaders.py summary
```
Output summary: `Verified DXBC Shaders: 26,503 (matched: 26,503, NOBC stripped: 26,503)`; `DXBC Chunks : SFI0=26,503, ISG1=26,503, OSG1=26,503, PSV0=26,503, HASH=26,503, DXIL=26,503, PRIV=26,503`; `DXIL Stages (SM 6.6) : ps_6_6=12,101, ms_6_6=9,282, cs_6_6=2,689, vs_6_6=2,236, gs_6_6=195`; the `SGD5 Flag x DXIL Stage` and `SFI0 Shader Feature Flags` blocks match §1.1 and §1.2. `rpf9_shaders.py summary`: `Data integrity: 392.62 MB intact, 0.00 MB zero-filled`.

**V2. `PSV0` bindings:**
```
python -B tools/shader_link.py dxil-bindings --limit 0
```
Output summary: `Shaders Scanned : 26,503 (with PSV0 bindings: 25,868)`; `Total PSV0 Bindings : 445,394`; the `Resource Types`, `Resource Kinds` (`RTAccelerationStructure=113`) and per-space lines match §2.

**V3. Cross-link:**
```
python -B tools/shader_link.py cross-link
```
Output summary: `SGD5 Colon-Prefixed Effects : 573 (2,633 shaders; 23,870 global)`; `Last Alphabetical Effect : weathering`; `Exact Matches in .rdata : 130 / 573 (22.7%)`; family table as in §3.

**V4. `XDAT` / `FSSM` / `PRIV`:**
```
python -B tools/rpf9_shaders.py xdat
```
Output summary: `XBCH versions: {3: 26698}  FSSM versions: {'0x101': 26698}`; `FSSM slot sets per container: {'PS': 12101, 'MS': 9282, 'CS': 2689, 'VS': 2041, 'ES+VS': 195, 'GS': 195}`; `wave mode per slot (record +0x14 bit 5): {'CS/wave32': 1535, 'CS/wave64': 1154, ..., 'PS/wave32': 1127, 'PS/wave64': 10974, 'VS/wave64': 2236}`; `PRIV first 2 bytes: {'dce2': 26503} ; PRIV size min/median/max: 8 / 380 / 560`.

Further examples:
```powershell
python -B tools/shader_link.py dxil-bindings --effect standard_vehicle_2lyr --limit 6
python -B tools/shader_link.py dxil-bindings --effect bvh_skinning --limit 4
python -B tools/shader_link.py material-layers --top 20
python -B tools/shader_link.py material-layers --rpf D:\Games\GTA6\levels.rpf --offset 0x10D84D6000
```

## 6. Open questions

- The `FSSM` record layout beyond magic, version and slot offsets (taken from an external tool, so the wave-mode bit and VGPR fields are **Hypothesis**).
- Whether the §4 hash-resolution rates rise with the 573 namespaces now available (re-run `material-layers` with the full effect list).
- Where the `.rdata` families with no `SGD5` effects (`scaleform_*`, `road_*`, `river_*`, `deepsurface_*`, `minimap_*`) get their shaders.
