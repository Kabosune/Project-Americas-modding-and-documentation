# RAGE 9 Next-Gen Animation, Motion Matching, Compiled Rigs & Facial Systems

This specification documents the binary asset formats, streaming store layouts, and cross-archive linkages for GTA VI's next-gen RAGE 9 animation and facial subsystems (Xbox Series X|S / Scarlett), verified empirically against unencrypted assets in `d:\Games\GTA6\anim.rpf`, `d:\Games\GTA6\packs.rpf`, `d:\Games\GTA6\common.rpf`, and `d:\Games\GTA6\audio.rpf`.

Inspection CLI: [tools/motion_facial_inspect.py](../tools/motion_facial_inspect.py) (`motion-matcher`, `pose-matcher`, `rig`, `frame-filter`, `joint-limits`, `facial-compute`).

---

## 1. Archive & Streaming Store Map

Cross-referencing `.rdata` extension registrations (`.zmmd`/`.zpmd`/`.zfid`/`.zjd`/`.zfd`/`.zrd`), `common.rpf @ 0x00061000` mount manifests, and full binary scans of `anim.rpf` and `packs.rpf` maps every next-gen animation and facial streaming store to its exact contiguous archive region:

| Streaming Store | Extension | Container / Format | Verified Archive Region | Empirical Count |
| :--- | :---: | :--- | :--- | ---: |
| **`AnimSceneStore` / `AnimSceneDictionaryStore`** | `#as` / `#ascd` | RSC-wrapped `0DRPz` (`PRD0` v122; roots `0x1EBDDB5B` / `0x233FA41B`) | `anim.rpf @ 0x000014000..0x01AD58FFF` | `6,201+` sampled (`~429 MiB`) |
| **`FrameFilterStore`** | `#fd` / `.zfd` | `pgDictionary<crFrameFilter>` (`.iff`) | `anim.rpf @ 0x01AD59000..0x01AD68FFF` | **`7`** dicts (**`306`** filters) |
| **`ClipStore`** | `#cd` / `.zcd` | `crClipDictionary` (+ `mega_*` megadicts) | `anim.rpf @ 0x01AD94000..0x1018BCFFF` | *(see [anim_skeletons_clips.md](anim_skeletons_clips.md))* |
| **`JointLimitDictStore`** | `#jd` / `.zjd` | `pgDictionary<crJointData>` | `anim.rpf @ 0x0F9D00000..0x0F9D02FFF` | **`3`** dicts (**`14`** sets / **`180`** limits) |
| **`MotionMatcherStore`** | `#mmd` / `.zmmd` | `atMap` dictionary of `.motionmatcher` | `anim.rpf @ 0x1018BD000..0x101FFAFFF` | **`142`** databases |
| **`Motion` Databases** | `.motion` | `atMap` dictionary of `.motion` clip indices | `anim.rpf @ 0x101FFB000..0x105AF4FFF` | **`7,736`** databases |
| **`PoseMatcherStore`** | `#pmd` / `.zpmd` | `atMap` dictionary of `.pmdb` | `anim.rpf @ 0x105AF5000` | **`1`** database (`standard_poses@male`) |
| **`RigStore`** | `#rd` / `.zrd` | `atMap` dictionary of `RIG\x02` + `RIG0` graphs | `anim.rpf @ 0x105AF8000..0x10608B000` | **`4`** dicts (**`3,897 / 3,897`** `RIG0`) |
| **`crRigSetManager`** | `RBF0` | Multi-chunk zlib `RBF0` (`rage__crRigSetManager`) | `anim.rpf @ 0x106B5F000` | **`1,126`** rigsets / **`3,669`** rig paths |
| **`ComputeGraphStore`** | `#cg` (Hypothesis) / RSC | `0PDP00DD` bytecode + scratch/param/const sizes | `packs.rpf @ 0x00008000..0x00010000` | **`9`** compute graphs |
| **`ComputeGraphConstantsStore` / GPU LUTs** | `#cgc` (Hypothesis) / RSC | `0PP0DD0D` + `0x60000000` physical `float16` buffer | `packs.rpf @ 0x00011000..0x0026E000`+ | **`68`** in header region |
| **Virtual LUT / Index Tables** | RSC | `0P0PDDDD` (`71–206 KiB` virtual tables) | `packs.rpf @ 0x00061000..0x000B9000` | **`25`** tables |
| **Facial DOF Setup (`FacialIdentity` / `LegacyFaceEngine`)** | `#fid` or `#lfc` (Hypothesis) / RSC | `0PDDPDPD` `FacialTranslation` (`0x364D3BDB`) map | `packs.rpf @ 0x002D8000..0x00304000` | **`45`** setups (`74` or `107` DOFs) |
| **`SecMotion` Hair Bound Modifiers** | `RBF0` | `RBF0` (`rage__crsmHairBoundModifierDatabase`) | `packs.rpf @ 0x11DFD8200` | Verified (`215 B` uncomp) |

**Extension column (checked in T018, commands in §7.1):**
- **`AnimSceneStore` is `#as`, not `#asc`.** The extension registry at `.rdata` `0x0618D9A0` holds `zas`/`ias`/`#as` (slots 31/83/135) and `zascd`/`iascd`/`#ascd` (52/104/156, `AnimSceneDictionaryStore`). No `.rdata` string is `#asc`, `zasc` or `iasc`; the only strings containing `#asc`/`zasc`/`iasc` are `#ascript`/`zascript`/`iascript` (slots 138/34/86). The registry also has `#asd`/`zasd` (slots 144/40), which `exe_address_map.md` §4.8 pairs with `AnimScriptDataStore`.
- **Other extensions in this table are all in the registry** as both `z` and `#` forms: `fd`, `cd`, `jd`, `mmd`, `pmd`, `rd`, `fid`, `lfc`, `cg`, `cgc`, `as`, `ascd` (24 strings, plus `tsl`, `asd` and `ascript` checked by the same command).
- **The store↔extension pairing itself is name-based.** `exe_addrmap.py stores` finds **0 of 35** links where the store's name function or its caller references the extension string. Every pairing in this column is therefore **Hypothesis:** by RAGE suffix convention (`FrameFilterStore`→`fd`, `RigStore`→`rd`, …), even where the extension string is verified. `ComputeGraphStore`→`#cg`, `ComputeGraphConstantsStore`→`#cgc` and `LegacyFaceEngineSetupStore`→`#lfc` come from that table; which of `#fid`/`#lfc` the `0PDDPDPD` facial setups use is not known.
- **No archive-side confirmation.** RPF9 TOCs are encrypted ([rpf9.md](rpf9.md)), so entry names and extensions cannot be listed. A raw byte scan of `anim.rpf` and `common.rpf` finds **0** `<name>.{#,z,i}as[c|cd|d|cript]` tokens. The **267** unencrypted XML chunks `rpf9_scan.py xml` extracts from `common.rpf` contain **0** such tokens; they name **30** distinct `platform:/anim/animscenes/*.rpf` archives, without per-file extensions.

> [!NOTE]
> **RAGE 9 `atString` Small String Optimization (SSO):** Across `MotionMatcherStore`, `JointLimitDictStore`, and `crClipDictionary`, 16-byte `atString` slots store heap strings as `{ptr64 str, uint16 len, uint16 cap}` when length ≥ 16, or inline ASCII bytes with byte `+0x0F == (0x80 | len)` (e.g. `b"mech_loco@male\x00\x8e"`, `b"amb_approach\x00\x00\x00\x8c"`) or inline null-terminated ASCII (`"dog"`, `"horse"`, `"dead"`) for short names.

---

## 2. `MotionMatcherStore` (`#mmd`) & `.motion` Databases

Scanning `anim.rpf @ 0x1018B0000..0x105AF5000` classifies **100%** of the `7,878` non-YCD RSC resources into **`142`** `MotionMatcher` (`.motionmatcher`) databases (`0x1018BD000..0x101FFAFFF`, e.g. `amb_approach`, `mech_loco@male`, `mech_swim@male`) and **`7,736`** companion `.motion` databases (`0x101FFB000..0x105AF4FFF`, e.g. `gameplay@locomotion@male_generic@evasion@brace@idle`).

### 2.1 Shared Dictionary Container Header (`0x00..0xCF`)

| Offset | Size | Type | Field | Notes |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` on disk |
| `0x08` | 8 | `ptr64` | `block_map_ptr` | Standard `pgBase` block map (`0x50xxxxxx`) |
| `0x38` | 16 | `atString` | `dict_name` | Heap pointer or SSO inline string (e.g. `"mech_loco@male"`, `"amb_approach"`) |
| `0x48` | 24 | `atMap` | `entries_map` | `{ptr64 buckets, uint16 bucket_count, ..., uint16 entry_count}` (`24 B` chained nodes `{u64 hash, ptr64 val, ptr64 next}`) |
| `0x68` | 4 | `uint32` | `dict_name_hash` | 32-bit lowercase JOAAT of `dict_name` (e.g. `0xD8977A48` = `mech_loco@male`) |
| `0x70` | 16 | `atArray` | `aux_array` | Optional auxiliary table (`NULL` on `mech_loco@male` / `mech_swim@male`) |
| `0x80` | 24 | `atMap` | `secondary_map` | Secondary lookup map (11 buckets) |
| `0xB0` | 24 | `atMap` | `tertiary_map` | Present in `.motionmatcher`; absent in `.motion` (distinguishes the two formats) |

### 2.2 `.motionmatcher` Entry (`crMotionMatcher`, verified on `mech_loco@male @ 0x101FD0000`, `val @ 0x1DC0`)

| Offset | Size | Type | Field | Verified Example (`pack:/male.motionmatcher`) |
| :--- | :---: | :--- | :--- | :--- |
| `0x10` | 8 | `uint64` | `ref_count` | `1` |
| `0x18` | 8 | `ptr64` | `parent_dict_ptr` | `0x50000000` (back-pointer to container) |
| `0x20` | 8 | `ptr64` | `matcher_data_ptr` | Points to `crMotionMatcherData` (`0x22A0`): `+0x28` points to an **embedded 28-bone `crSkeletonData`** (`SKEL_ROOT`, `SKEL_Pelvis`, `SKEL_L/R_Thigh`, `Calf`, `Foot`, ...), `+0x30/+0x38` to `14` channel descriptors, `+0x40/+0x48` to active feature groups (`count=2, cap=14`) |
| `0x28` | 16 | `byte[16]` | `guid` | RFC 4122 time-ordered UUID (`47622b26155bdd118d689d7870a919d7`) |
| `0x38` | 16 | `atString` | `entry_name` | `"pack:/male.motionmatcher"` |
| `0x58` | 16 | `atArray` | `feature_params` | Contains `30.0f` (`0x41F00000`, 30 fps) and bone name table (`SKEL_Spine_Root`, `SKEL_L_Clavicle`, `SKEL_L_UpperArm`, ...) |

### 2.3 `.motion` Entry (`anim.rpf @ 0x10400C000`, `pack:/brace_start.motion`)

| Offset | Size | Type | Field | Verified Example (`gameplay@locomotion@male_generic@evasion@brace@idle`) |
| :--- | :---: | :--- | :--- | :--- |
| `0x28` | 8 | `uint32[2]` | `entry_hash, dict_hash` | `(0xE18FDB30, 0x571ABD05)` |
| `0x30` | 16 | `atString` | `entry_name` | `"pack:/brace_start.motion"` |
| `0x60` | 12 | `atArray` | `clip_refs` | `count` × 16 B `{u64 pad, uint32 clip_hash, uint32 dict_hash}` (`5` clips referencing `dict 0x571ABD05`) |
| `0x70` | 12 | `atArray` | `clip_meta` | `count` × 40 B records beginning with `float32 duration` (`6.367s`, `8.433s`, `7.767s`, `8.467s`, `9.033s`) + sample sub-arrays |

---

## 3. `PoseMatcherStore` (`#pmd` / `.pmdb`)

Verified on `anim.rpf @ 0x105AF5000` (`standard_poses@male`, `20,704 B` virtual, entry `pack:/male.pmdb`, `hash = 0x1C2B2213`):

- Container header matches `MotionMatcher` (`+0x38` `dict_name = "standard_poses@male"`, `+0x48` `atMap`, `+0x68` `dict_hash = 0x5FE1D9D4`), with `+0x70 == 0x0000001C` (`28` embedded skeleton bones).
- **`crPoseMatcher` (`val @ 0x3C30`)**:
  - `+0x20`: `atArray<ptr64>` of **`17` pose sample records** (48 B each: `{uint32 dict_hash, uint32 clip_hash, float32 weight, uint32 flags, ..., ptr64 pose_arrays_ptr}` where `pose_arrays_ptr` holds two 28-element arrays — one per bone in the embedded 28-bone `crSkeletonData`).
  - `+0x30`: `atArray` of **`14` weighted bone descriptors** (16 B each): `{uint32 bone_hash, float32 weight, float32 inv_weight, float32 pad(0)}`.
  - `+0x40`: `atString` `"pack:/male.pmdb"`.
  - `+0x50`: `ptr64` to an **embedded 28-bone `crSkeletonData`** (`hash_slots = 128`, `hash_entries = 56`, `num_bones = 28`).
  - `+0x68`: `float32 sample_interval = 0.033333 s` (**`30.0 fps`**).

All **14 / 14** weighted bones resolve to human skeleton joints and satisfy `weight * inv_weight == 1.000000` exactly:
`SKEL_Pelvis` (`1.0000`), `SKEL_L/R_Calf` (`0.5798`), `SKEL_L/R_Foot` (`1.0045`), `SKEL_Spine0..3` (`0.0119`, `0.0713`, `0.1335`, `0.2013`), `SKEL_L/R_Forearm` (`1.0352`), `SKEL_L/R_Hand` (`1.2940`), `SKEL_Head` (`0.6268`).

---

## 4. `RigStore` (`#rd` / `RIG\x02` + `RIG0`) & `rage__crRigSetManager`

RAGE 9 introduces a dedicated compiled rig evaluation store (`RigStore`) backing procedural body deformation, cloth surfels, facial bases, and vehicle suspension/controllers. All **4** dictionaries listed in `common.rpf @ 0x00061000` (`platform:/anim/rig/*.rpf`) sit contiguously at the end of `anim.rpf`:

| Offset (`anim.rpf`) | Dictionary Name | `dict_hash` | Virtual Size | Entries | Valid `RIG0` Blobs | Total `RIG0` Payload |
| :---: | :--- | :---: | ---: | ---: | ---: | ---: |
| `0x105AF8000` | `canonical@legacy` | `0xDE87E787` | `95,936 B` | `22` | `22 / 22` (100%) | `93,566 B` |
| `0x105B03000` | `canonical@source` | `0x9F8975C6` | `1,247,136 B` | `543` | `543 / 543` (100%) | `1,194,855 B` |
| `0x105B45000` | `generated@source` | `0x0AF7D93C` | `9,709,120 B` | `1,256` | `1,256 / 1,256` (100%) | `9,588,805 B` |
| `0x10608B000` | `pipelined@source` | `0x86405E4E` | `5,870,496 B` | `2,076` | `2,076 / 2,076` (100%) | `5,667,276 B` |
| **Total** | **4 dictionaries** | — | **`16,922,688 B`** | **`3,897`** | **`3,897 / 3,897` (100%)** | **`16,544,502 B`** |

### 4.1 `RIG\x02` / `RIG0` Binary Layout

- **Dictionary Container (`0x00..0x78`)**: `+0x38` `atString` dict name, `+0x48` `atMap<uint32, crRig*>`, `+0x68` `dict_hash`, `+0x70` magic **`"RIG\x02"` (`0x02474952`)**.
- **`crRig` Wrapper (`0x30 B`)**: `+0x10` `ref_count = 1`, `+0x20` `ptr64` to the compiled rig blob.
- **Compiled Rig Blob**:
  - `+0x00..+0x07`: `"RIG\x02"` (4 B) + `uint32 payload_size` (e.g. `2,212 B` .. `18,465 B`), padded to `0x100` bytes.
  - **`+0x100` (`"RIG0"` Compiled Rig Graph)**:
    - `+0x00`: `"RIG0"` (4 B)
    - `+0x04`: `uint32 flags` (`0x4C010C00`)
    - `+0x08`: `uint32 payload_size` (matches `RIG\x02 + 0x04`)
    - `+0x10`: `uint32 num_sections` (`6` or `7`)
    - `+0x14`: `uint32 section_offsets[num_sections]` (strictly ascending offsets into the `RIG0` bytecode/table payload, e.g. `[0x2C, 0x1E0, 0x2FC, 0x338, 0x728, 0x75C]`).

### 4.2 `rage__crRigSetManager` (`anim.rpf @ 0x106B5F000`)

A multi-chunk zlib `RBF0` catalog (`1,348,436 B` uncompressed) mapping **`1,126`** unique rigsets (`anim/rigset/...`) to **`3,669`** unique compiled rig paths (`anim/rig/...`) across all four dictionaries (`canonical@legacy: 38`, `canonical@source: 888`, `generated@source: 3,616`, `pipelined@source: 2,135` references), covering human/infant/kid body deformations, garment surfaces, cloth surfels, animal facial bases (`Bird_Small_Facial_Base`), and vehicle controllers/suspensions.

---

## 5. `FrameFilterStore` (`#fd`) & `JointLimitDictStore` (`#jd`)

### 5.1 `FrameFilterStore` (`#fd` / `.iff`, `anim.rpf @ 0x01AD59000..0x01AD68000`)

**7 `pgDictionary<crFrameFilter>`** resources containing **`306`** filters (`8, 7, 13, 1, 262, 2, 13`):
- Each `crFrameFilter` (`0x40 B`): `+0x08` `{uint32 ref_count, uint32 sig}`, `+0x10` `uint32 filter_type` (`0x0E`), `+0x18` `atString` name (e.g. `pack:/rightlegonly_filter.iff`, `pack:/bonemask_bodyonly.iff`, `pack:/moveronly.iff`), `+0x28` `atArray` of **`0x30`-byte (48 B) rules**:
  - `+0x00`: `uint32 bone_hash` (`0xFFFFFFFF` = wildcard all bones, `0x00000000` = root/mover/camera)
  - `+0x04`: `float32 weight` (e.g. `1.000`, `0.000`, `1000.000`)
  - `+0x28`: `uint32 track_type_hash` (`0x98E1750C` `BoneRotation`, `0xF791A95F` `BoneTranslation`, `0x2DEEFADD` `GenericControl`, `0x60D0644C` `FirstPersonCameraWeight`, etc.).
- **Track Hash Insight**: `pack:/moveronly.iff` (`0x01AD68000`) contains 3 rules on `bone = 0x00000000` with track types `0x103CA38A` and `0x7E58C0A0`, confirming those previously unnamed companion tracks from [rigged_anim_and_clips.md](rigged_anim_and_clips.md) are **Mover** tracks.

### 5.2 `JointLimitDictStore` (`#jd`, `anim.rpf @ 0x0F9D00000..0x0F9D02000`)

**3 `pgDictionary<crJointData>`** resources containing **`14` sets** and **`180` joint rotation limits**:
- `0x0F9D00000` (`10` sets, `19,168 B`): `default` (`28`), `default_old` (`28`), `default_candidate` (`28`), `defaultfirstperson` (`28`), `defaultclavicleonly` (`2`), `defaultanklehighheel` (`2`), `defaultanklemidheel` (`2`), `defaultanklesuperheel` (`2`), `defaultshouldersoft` (`2`), `defaultshouldersoftfirstperson` (`2`).
- `0x0F9D01000` (`3` sets, `5,104 B`): `horseshouldersoft` (`2`), `dog` (`16`), `horse` (`14`).
- `0x0F9D02000` (`1` set, `3,968 B`): `dead` (`26`).

Each `crJointData` (`0x70 B`) stores `+0x18` `{uint32 count, uint32 cap}`, `+0x20` `ptr64 joints_ptr`, `+0x58` `atString` name. Each **`crJointRotationLimit` (`0x90` = 144 bytes)** stores:

| Offset | Size | Type | Field | Verified Example (`defaultclavicleonly`: L vs R Clavicle) |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 16 | `vec4` | `zero_rotation` | Identity quaternion `(0, 0, 0, 1)` |
| `0x10` | 8 | `float32[2]` | `twist_min, twist_max` | L: `[-0.3086, +0.1252]` rad (`[-17.7°, +7.2°]`); R: `[-0.1252, +0.3086]` rad (exact mirror) |
| `0x20` | 88 | `12B × 8` | `swing_control_points` | Up to 8 swing-cone boundary angles in radians at `+0x20 + i*12` (`L`: `[0.56, 0.22, 0.12, 0.24, 0.25, 0.73, 1.10, 0.75]`; `R`: exact reversed mirror) |
| `0x78` | 4 | `uint32` | `num_control_points` | `1`, `4`, or `8` |
| `0x7C` | 4 | `uint32` | `flags` | `4` |
| `0x80` | 4 | `uint32` | `bone_hash` | `0xFB61FBB5` (`SKEL_L_Clavicle`), `0xB13045DC` (`SKEL_R_Clavicle`) |

---

## 6. Next-Gen Facial Pipeline, Compute Graphs & `SecMotion` (`packs.rpf`)

Scanning the header block of `packs.rpf @ 0x00008000..0x00310000` reveals four tightly coupled RSC stores plus a `SecMotion` RBF0 database at the archive tail:

### 6.1 `FacialTranslation` DOF Setup Tables (`0PDDPDPD`, `packs.rpf @ 0x002D8000..0x00304000`, `45` assets)

Each resource binds a facial identity/engine setup (`+0x10` `{uint32 id_hash, uint32 id_hash_2}`) to **`74` or `107` `(bone_hash, track_type_hash)` pairs** (`+0x18` `{count, cap, ptr64}`, 8 B stride), a `count + 4` mapping table (`+0x28`, `uint16[]`), and a `count` flag table (`+0x38`, `uint16[]`), with `+0x4C = count - 4` and `+0x50 = 4`.

- **100% of DOFs** across all 45 assets carry `track_type_hash == 0x364D3BDB` (**`FacialTranslation`**).
- **Verified Cross-Link to `audio.rpf` `0x5C` RSC8 Facial Clips**: Comparing the `74` `bone_hash`es in `packs.rpf @ 0x002D8000` (`id = 0xDC4BC645`) directly against the `90` `FacialTranslation` tracks in `audio.rpf @ 0x5A629E000` (`pack:/move_in_01.clip`) yields **`74 / 74` (100.0%) exact hash overlap** (and `74 / 90` on the `107`-DOF setups, which add `33` extended facial rig controls).

### 6.2 `ComputeGraphStore` (`0PDP00DD`) ↔ GPU `float16` LUTs (`0PP0DD0D`) ↔ Virtual LUTs (`0P0PDDDD`)

All **9 / 9 (100%)** `ComputeGraph` resources (`0x00008000..0x00010000`) cross-link by a shared **64-bit `h64` graph hash** to either GPU `float16` constant/LUT buffers (`6 / 9`) or virtual LUT tables (`3 / 9`):

| Class | Region (`packs.rpf`) | Count | Key Binary Layout |
| :--- | :---: | ---: | :--- |
| **`ComputeGraph`** (`0PDP00DD`) | `0x00008000..0x00010000` | `9` | `+0x10`: `{u32 op_bytes, u32 cap, ptr64 ops}`; `+0x34..+0x47`: `scratch`, `(param, aligned)`, `(const, aligned)`; `+0x48`: **`uint64 h64`** |
| **`ComputeGraphConstants_F16`** (`0PP0DD0D`) | `0x00011000..0x0026E000`+ | `68`+ | `+0x20`: **`uint64 h64`**; `+0x28`: `u64 phys_size` (exact match to physical zlib segment, e.g. `4,880 B` / `6,048 B`); `+0x38`: `u32 elem_count` (`phys_size / 4`); `+0x48`: `0x60000000` physical GPU buffer storing IEEE-754 **`float16`** values (`[0.0, 1.0, 0.5, 3.0, 2.0, ...]`) |
| **`VirtualLUT_Table`** (`0P0PDDDD`) | `0x00061000..0x000B9000` | `25` | `+0x18`: `ptr64 data_ptr` (`0x50000030`); `+0x20`: **`uint64 h64`**; `+0x28`: `u64 data_size` (`71,520..206,688 B`), beginning with a sequential `uint32` index table |

### 6.3 `SecMotion` Hair Bound Modifiers (`packs.rpf @ 0x11DFD8200`)

Standalone zlib `RBF0` (`215 B` uncompressed) containing `rage__crsmHairBoundModifierDatabase` (`crsm` = `crSecMotion`) with `HairBoundModifiers` (`TranslationOffset`, `ScaleModifier`) keyed by modular hair drawable names (e.g. `haircornrows_mr1_012_braided_l04_f01_non_n_full`), complementing `platform:/levels/americas/props/secmotion_hair/am_ped_hair_accs.rpf` declared in `common.rpf @ 0x001AF9D0`.

---

## 7. Verified CLI Usage (`tools/motion_facial_inspect.py`)

```powershell
# 1. Inspect MotionMatcher (#mmd) and Motion (.motion) databases in anim.rpf
python -B tools/motion_facial_inspect.py motion-matcher d:\Games\GTA6\anim.rpf --offset 0x101FD0000 --details
python -B tools/motion_facial_inspect.py motion-matcher d:\Games\GTA6\anim.rpf --offset 0x10400C000 --details

# 2. Inspect PoseMatcher (#pmd / standard_poses@male) and verify bone weight reciprocals
python -B tools/motion_facial_inspect.py pose-matcher d:\Games\GTA6\anim.rpf --samples 5

# 3. Inspect all 4 RigStore (RIG\x02 / RIG0) dictionaries (3,897 rigs) and crRigSetManager (RBF0)
python -B tools/motion_facial_inspect.py rig d:\Games\GTA6\anim.rpf --limit 3
python -B tools/motion_facial_inspect.py rig d:\Games\GTA6\anim.rpf --rigset-manager 0x106B5F000 --limit 10

# 4. Inspect all 7 FrameFilterStore (#fd, 306 filters) and 3 JointLimitDictStore (#jd, 14 sets / 180 limits)
python -B tools/motion_facial_inspect.py frame-filter d:\Games\GTA6\anim.rpf --limit 4 --entries 3
python -B tools/motion_facial_inspect.py joint-limits d:\Games\GTA6\anim.rpf --joints 4

# 5. Inspect packs.rpf Facial DOF setups (with live audio.rpf 0x5C cross-link), ComputeGraphs, Float16 LUTs & SecMotion
python -B tools/motion_facial_inspect.py facial-compute d:\Games\GTA6\packs.rpf --limit 4 --cross-link-awc d:\Games\GTA6\audio.rpf
python -B tools/motion_facial_inspect.py facial-compute d:\Games\GTA6\packs.rpf --secmotion-rbf 0x11DFD8200
```

### 7.1 Store ↔ extension checks (T018)

Re-runnable checks for the §1 *Extension column* note. `--out` only sets where CSVs go; scratch goes under `D:\GTA6-work\T018`.

```powershell
# a) #asc / zasc / iasc are absent; only *ascript contains them -> 3 matches: zascript 0x06779E1E, iascript 0x06779E27, #ascript 0x06779E30
python -B tools/exe_addrmap.py strings --grep '[#zi]asc($|[^d])' --case --min-len 3 --limit 50

# b) the anim-scene family in the registry -> 9 targets, all in table 0x0618D9A0:
#    zas 31, ias 83, #as 135; zasd 40, iasd 92, #asd 144; zascd 52, iascd 104, #ascd 156 (0 RIP hits)
python -B tools/exe_addrmap.py xref --regex "^[#zi]asc?d?$" --abs --limit 50

# c) every z/# extension used in §1 (+ tsl, asd, ascript) -> 30 targets = 15 x {z,#}, all in table 0x0618D9A0; no "zasc"/"#asc"
python -B tools/exe_addrmap.py xref --regex "^[#z](as|asc|ascd|asd|ascript|fd|cd|jd|mmd|pmd|rd|cg|cgc|fid|lfc|tsl)$" --abs --limit 100

# d) store -> extension pairing: "Extension links: 35 (addr 0, name/Hypothesis 35)";
#    AnimSceneStore zas (idx 31), AnimSceneDictionaryStore zascd (52), ComputeGraphStore zcg (39),
#    ComputeGraphConstantsStore zcgc (58), FacialIdentityStore zfid (47), LegacyFaceEngineSetupStore zlfc (38)
python -B tools/exe_addrmap.py stores

# e) archive side: raw byte scan (mmap, not read into memory) -> anim.rpf {} and common.rpf {}
python -B -c "import mmap,re,collections;[print(fn,dict(collections.Counter(x.group(0) for x in re.finditer(rb'[A-Za-z0-9_@]\.[#zi]as(?:cd|c|d|cript)?(?![a-z])',mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ))))) for fn in [r'D:\Games\GTA6\anim.rpf',r'D:\Games\GTA6\common.rpf'] for f in [open(fn,'rb')]]"

# f) unencrypted common.rpf XMLs -> "Extracted 267 XML chunks"; then: files 267, animscene mounts 30, ext tokens 0
python -B tools/rpf9_scan.py xml D:\Games\GTA6\common.rpf --out D:\GTA6-work\T018\common_xml --limit 100000 --max-mb 0
python -B -c "import pathlib,re;fs=[f for f in pathlib.Path(r'D:\GTA6-work\T018\common_xml').rglob('*') if f.is_file()];b=[f.read_bytes() for f in fs];print('files',len(fs),'animscene mounts',len(set(m for t in b for m in re.findall(rb'platform:/anim/animscenes/[^<\x22\s]+',t))),'ext tokens',sum(len(re.findall(rb'\.[#zi]as(?:cd|c|d)?(?![a-z])',t)) for t in b))"
```
