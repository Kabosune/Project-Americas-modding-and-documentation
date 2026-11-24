# RAGE 9 Unified Rigged Animation Assembly, `crTags` / `crProperties` Binary Format & Track Hash Resolution

This specification documents the complete end-to-end rigging and animation pipeline for GTA VI (Xbox Series X|S / RAGE 9):

1. **Modular Ped External-Skeleton Binding & Pose Mathematics** — how modular ped `.ydd` meshes bind to master `.yft` `crSkeletonData` rigs via `grmModel.bone_palette_ptr`, and quantitative proof that `crAnimation` bone tracks are **absolute local transforms** mapping natively into glTF 2.0.
2. **Exact Dual-Array Binary Layout of `crTags` / `crProperties` / `crPropertyAttribute`** — full hex-backed specification of both **Array A (12 B scalar attributes)** and **Array B (32 B complex/self-relative attributes)** across all 15 observed attribute types (`1..33`), including deduplicated shared-capacity arrays (`cap & 0x80000000`).
3. **Resolved Track Type, Clip Property/Tag/Attribute, and Facial Control Hashes** — newly resolved JOAAT identifiers and co-occurrence taxonomy of remaining unnamed track types.
4. **Unified CLI Assembler & Validator** — [tools/rig_anim_export.py](../tools/rig_anim_export.py) (`combine`, `inspect-tags`, `resolve-tracks`, `find-matches`).

---

## 1. Modular Ped Rigging, Bone Matching & Pose Mathematics

### 1.1 External Master Skeleton Binding (Ped `.ydd` → Base `.yft`)

In GTA VI's `packs.rpf`, ped character skeletons and wearable/body meshes are decoupled:

- **Master Ped Skeletons (`.yft` `fragType`)** embed the full `crSkeletonData` hierarchy (e.g. `packs.rpf @ 0x0045404000` `ambient_femalebody.#ft`: **596 bones** spanning `SKEL_*`, `MH_*`, `BM_*`, `IK_*`, `PH_*`, `CH_*`, `OH_*`, `XH_*`, `inv_bind_err = 7.01e-06`).
- **Modular Ped Meshes (`.ydd` `pgDictionary<rmcDrawable>`)** omit an embedded `crSkeletonData` (`rmcDrawable + 0x18 == NULL`), unless they introduce cloth/garment or facial sub-bones (`GM_*`, `FB_*`). Instead, their `grmModel + 0x28` (`bone_palette_ptr`) stores `uint32[matrix_count]` **strictly ascending lowercase `joaat(bone_name)` hashes** that resolve **100%** directly against the external master `.yft` skeleton:
  - `packs.rpf @ 0x0080B4B000` (`hand_fo1_000_nude_full.#dr`, `skeleton_ptr = NULL`): **170 / 170 (100%)** palette hashes resolve in `ambient_femalebody.#ft`.
  - `packs.rpf @ 0x0080B51000` (`hand_fr1_000_croptop_a00.#dr`, `skeleton_ptr = NULL`): **153 / 153 (100%)** palette hashes resolve in `ambient_femalebody.#ft`.
- **Clip Track Binding (`crAnimation` → `crSkeletonData`)**: Every `BoneRotation` (`0x98E1750C`), `BoneTranslation` (`0xF791A95F`), and `BoneScale` (`0x7AAA9F60`) track matches skeleton joints via **32-bit lowercase `joaat(bone_name)`** (not 16-bit `bone_id`, which yields `0` matches). Scanning 60 sampled YCDs (188 animations) in `anim.rpf` matched **188 / 188** animations against `ambient_femalebody.#ft`, up to **137 / 144 (95.1%)** and **102 / 105 (97.1%)** bone tracks per clip.

### 1.2 Proof of Absolute Local Transforms & Native glTF 2.0 Compatibility

Comparing frame `0` of decoded `anim.rpf` tracks (`biped_q5@biped@0@30_0.anim @ 0x0276B1000`) directly against `ambient_femalebody.#ft` `crBoneData` rest poses confirms that standard `crAnimation` bone tracks store **absolute local transforms** (replacing `crBoneData`'s `default_rotation`, `default_translation`, `default_scale`), not additive deltas:

- `PH_L_Hand` translation: `anim[0] = (+0.0750, +0.0000, +0.0000)`, `rest = (+0.0750, -0.0000, +0.0000)` (`|anim - rest| = 0.0000`).
- `PH_Head` translation: `anim[0] = (+0.0892, +0.0142, +0.0000)`, `rest = (+0.0892, +0.0142, +0.0000)` (`|anim - rest| = 0.0000`).
- `SKEL_L_Forearm` rotation: `anim[0] = (-0.017, -0.004, +0.229, +0.973)`, `rest = (-0.010, -0.027, +0.245, +0.969)` (`|dot| = 0.9996`); across all 68 matched `BoneRotation` tracks, `mean |dot(anim[0], rest)| = 0.9538`.

Furthermore, verifying quaternion-to-`Mat34V` conversion against `crSkeletonData.default_local_matrices` (`+0x38`) yields:
- **Row-vector convention** (`R[0][1] = 2(xy + wz)`, `R[1][0] = 2(xy - wz)`): max error **`8.815e-08`** across all 596 bones.
- **Column-vector transpose equivalence**: Because `R_rage^T == M_gltf(q)` and `InvBind_gltf == InvBind_rage^T`, glTF 2.0's column-vector skinning equation `G_gltf[i] * InvBind_gltf[i] = (InvBind_rage[i] * G_rage[i])^T` is **exact without quaternion conjugation or axis negation**.

### 1.3 Quantitative LBS Skinning & Animated `.glb` Verification

Evaluated via `tools/rig_anim_export.py combine` (CPU Linear Blend Skinning across rest pose and animated frames, plus full glTF 2.0 structural/accessor/quaternion validation):

| Test Assembly | `.glb` Size | Verts / Tris | Joints | Anims / Ch | Matched Bones | Rest LBS Err | Edge Ratio (Mean / P95) | Max Adj Step | Quat Norm Err |
| :--- | ---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `hand_fo1_000_nude_full` + `ambient_femalebody` + `biped_q5` (96f 30fps) + `move_in_01` (74f 60fps) | 466,880 B | 503 / 952 | 596 | 2 / 186 | `96/103` + `90` facial | **`5.97e-07` m** | **`1.0061` / `1.1509`** | `0.0463` m | `3.51e-08` |
| `hand_fr1_000_croptop_a00` + `ambient_femalebody` + `YCD@0x0763DE000` (230f 30fps, multi-block) | 853,012 B | 3,237 / 2,864 | 596 | 1 / 102 | `102/105` (97.1%) | **`4.58e-07` m** | **`1.0008` / `1.1923`** | `0.0222` m | `3.97e-08` |
| `hc_cs_firewitch_head..._eyes` + `move_in_01` (74f 60fps facial) | 142,692 B | 229 / 402 | 43 | 1 / 90 | `90` facial | **`4.15e-07` m** | **`1.0000` / `1.0000`** | `0.0000` m | `0.00e+00` |
| `zion2_mid.#ft` (378-bone vehicle) | 5,284,844 B | 67,445 / 66,546 | 378 | 1 / 0 | `0/6` (rest) | **`4.14e-08` m** | **`1.0000` / `1.0000`** | `0.0000` m | `0.00e+00` |

By contrast, forcing `--additive` on `hand_fo1_000_nude_full` + `biped_q5` degrades edge-length preservation from `mean = 1.0061` (`p95 = 1.1509`) to `mean = 1.1921` (`p95 = 2.1194`), confirming absolute local transforms.

---

## 2. Exact Dual-Array Layout of `crTags` & `crProperties`

Inspecting **150 YCDs (1,017 clips, 7,381 properties, 32,614 tags)** in `anim.rpf` plus `audio.rpf` `0x5C` facial clips reveals that every `crProperty` (`0x48` B) and `crTag` (`0x50` B) stores **two separate fixed-stride attribute arrays** via self-relative `datRef` offsets:

### 2.1 `crProperty` (`0x48` B) / `crTag` (`0x50` B) Layout

| Offset | Size | Type | Field | Description |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 16 | `byte[16]` | `vtable / reserved` | Zeroed on disk |
| `0x10` | 4 | `uint32` | `count_a` | Number of **Array A** (12-byte scalar) attributes |
| `0x14` | 4 | `uint32` | `cap_a` | Capacity of Array A; **bit 31 (`0x80000000`) = shared/non-owning deduplicated array** |
| `0x18` | 8 | `int64` | `rel_a` | Signed self-relative offset: `addr_a = (entry + 0x18) + rel_a` (`1` when empty) |
| `0x20` | 4 | `uint32` | `count_b` | Number of **Array B** (32-byte complex/16B-aligned) attributes |
| `0x24` | 4 | `uint32` | `cap_b` | Capacity of Array B; **bit 31 (`0x80000000`) = shared/non-owning** |
| `0x28` | 8 | `int64` | `rel_b` | Signed self-relative offset: `addr_b = (entry + 0x28) + rel_b` (`1` when empty) |
| `0x30` | 8 | `ptr64` | `parent_container_ptr` | Back-pointer to owning `crProperties` or `crTags` container |
| `0x38` | 2 | `uint16` | `owner_kind` | `1` = `crProperty`, `2` = `crTag` |
| `0x3A` | 2 | `int16` | `tag_index` | `-1` for `crProperty`; `0, 1, 2, ...` for `crTag` |
| `0x3C` | 4 | `uint32` | `signature` | Entry content signature hash |
| `0x40` | 4 | `uint32` | `key_hash` | 32-bit lowercase JOAAT of property/tag key (e.g. `GUID`, `Foot`, `Audio`, `MoveEvent`) |
| `0x48` | 4 | `float32` | `start_phase` | **`crTag` only** — normalized start phase in `[0.0, 1.0]` |
| `0x4C` | 4 | `float32` | `end_phase` | **`crTag` only** — normalized end phase in `[0.0, 1.0]` |

> [!NOTE]
> **Deduplication (`cap & 0x80000000`)**: Across 150 sampled YCDs, **22,370** `crProperty`/`crTag` entries set bit 31 on `cap_a`/`cap_b` to share an identical attribute array with an earlier entry (e.g. `pack:/equip.clip` `TAG[7]` sets `cap_a = 0x80000003` and points to the exact same `0x2E8C` address as `TAG[6]`).

### 2.2 `crPropertyAttribute` Record Layouts (All 15 Observed Types)

#### Array A (`+0x10`, **12 bytes** fixed stride)
Header: `{uint32 name_hash, uint16 attr_type, int16 unk(-1)}` (8 B) + 4-byte scalar payload at `+0x08`:

| `attr_type` | Name | Sample Count (150 YCDs) | Payload (`+0x08..+0x0B`) |
| :---: | :--- | ---: | :--- |
| `1` | `Float` | 32,649 | `float32` |
| `2` | `Int` | 5,503 | `int32` |
| `3` | `Bool` | 13,415 | `uint32` (`0` / `1`) |
| `12` | `HashString` | 16,698 | `uint32` lowercase JOAAT hash |

#### Array B (`+0x20`, **32 bytes** fixed stride, 16-byte aligned)
Header: `{uint32 name_hash, uint16 attr_type, int16 unk(-1), uint64 pad(0)}` (16 B) + 16-byte payload at `+0x10..+0x1F`:

| `attr_type` | Name | Sample Count (150 YCDs) | Payload (`+0x10..+0x1F`) |
| :---: | :--- | ---: | :--- |
| `4` | `String` | 132 | `{u64 0, int64 rel}` → null-terminated ASCII at `rec + 0x18 + rel` (e.g. `"Motion;Primary;Secondary;Tertiary"`, `"Auto_Face_A2A_MAYA_USER_FROMVID"`) |
| `5` | `BitSet` | 12 | `{u64 0, int64 rel}` → `{u16 count, u16 cap, u32 words[count]}` at `rec + 0x18 + rel` |
| `6` | `Vec3` | 7,731 | Inline `float32[3]` + 4 B pad at `+0x10` |
| `7` | `Vec4` | 1,071 | Inline `float32[4]` at `+0x10` |
| `8` | `Quat` | 2,052 | Inline `float32[4]` `(x, y, z, w)` at `+0x10` |
| `11` | `Data` | 9,949 | `{u64 0, int64 rel}` → serialized RAGE blob (`+0x18`: `u32 len, u32 cap, i64 data_rel`) |
| `13` | `NestedProperty` | 13,314 | `{u64 0, int64 rel}` → embedded `crProperty` (`+0x10`: Array A, `+0x20`: Array B, signed `int64` rel offsets) |
| `14` | `GUID` | 1,017 | Inline 16-byte UUID/GUID at `+0x10` (exactly 1 per `crClip`) |
| `23` | `FloatArray` | 375 | `{u32 count, u32 cap, int64 rel}` → `float32[count]` at `rec + 0x18 + rel` |
| `24` | `IntArray` | 312 | `{u32 count, u32 cap, int64 rel}` → `uint32[count]` at `rec + 0x18 + rel` |
| `33` | `HashStringArray` | 9,972 | `{u32 count, u32 cap, int64 rel}` → `uint32[count]` JOAAT hashes at `rec + 0x18 + rel` |

### 2.3 Hex-Backed Walkthrough (`anim.rpf @ 0x0276B1000`, `pack:/equip.clip`)

- `PROPS[0] @ 0x2278` (`key = 0x9A7B6E6D = "GUID"`): `A=(0, 0, rel=1)`, `B=(1, 1, rel=0x1D0 -> 0x2470)`:
  ```text
  0x2470: 6d 6e 7b 9a 0e 00 ff ff 00 00 00 00 00 00 00 00  # name=GUID, type=14, unk=-1, pad=0
  0x2480: 00 48 07 db cf b8 27 12 85 12 e1 6f 03 6d 69 0e  # 16-byte clip GUID
  ```
- `TAGS[9] @ 0x27A8` (`key = 0x1F30DCA7`, `phase = [0.0000..0.0000]`): `A=(5, 5, 0x2EBC)` (`5 * 12 = 0x3C` → `0x2EF8`, padded to `0x2F00`) + `B=(3, 3, 0x2F00)` (`3 * 32 = 0x60` → `0x2F60`, exact start of `TAGS[10]`).
- `audio.rpf @ 0x5A629E000` stream 0 (`pack:/move_in_01.clip`): `prop[0] Int = 60` (60 fps), `prop[1] String = "Auto_Face_A2A_MAYA_USER_FROMVID"`, `prop[2] Float = 0.166667`, `prop[3] GUID = 3e2e1a89368bdc119a2df6a206323df5`.

---

## 3. Resolved Hash Tables & Unnamed Track Taxonomy

### 3.1 Resolved `crAnimation` Track Type Hashes (10 Resolved)

| `track_type_hash` | Resolved Name | Format | Role / Target Bones |
| :---: | :--- | :---: | :--- |
| `0x98E1750C` | `BoneRotation` | `0` (Quat) | Skeletal bone local rotations |
| `0xF791A95F` | `BoneTranslation` | `2` (Vec3) | Skeletal bone local translations |
| `0x7AAA9F60` | `BoneScale` | `2` (Vec3) | Skeletal bone local scales (e.g. `Capsule_Offset`) |
| `0x2DEEFADD` | `GenericControl` | `4` (Float) | Generic scalar / expression controls |
| `0xF5C3A5B6` | `GenericTranslation` | `2` (Vec3) | Generic 3D translation |
| `0x6DDEF121` | `CameraTranslation` | `2` (Vec3) | Camera translation |
| `0x60D0644C` | `FirstPersonCameraWeight` | `4` (Float) | First-person camera blend weight (`bone = 0`) |
| `0x364D3BDB` | `FacialTranslation` | `4` (Float) / `3` (Vec2) | 60 fps AWC `0x5C` facial rig controls (90 tracks / 100 scalars) |
| **`0x3D7142FF`** | **`AnchorLocation`** *(new)* | `2` (Vec3) | Motion-matching foot/toe anchor positions (`SKEL_L_Foot`, `SKEL_L_Toe0`, `SKEL_R_Foot`, `SKEL_R_Toe0`) |
| **`0xA03D21A2`** | **`AnchorDistance`** *(new)* | `2` (Vec3) | Motion-matching foot anchor distances (`SKEL_L_Foot`, `SKEL_R_Foot`) |

### 3.2 Co-Occurring Unnamed Track Type Groups (Open)

Scanning 200 YCDs in `anim.rpf` groups the remaining unnamed track types into clear functional clusters:
- **Foot-Anchor Companion Tracks** (co-occur 1:1 with `AnchorDistance` on `SKEL_L_Foot` / `SKEL_R_Foot`): `0x2BAC5820` (Quat), `0x9E716986` (Vec3), `0x56352445` (Float).
- **First-Person Camera Companion Tracks** (co-occur 1:1 with `FirstPersonCameraWeight` on `bone = 0x00000000`): `0x103CA38A` (Quat), `0x7E58C0A0` (Vec3), `0xBD8D191D` (Quat).
- **Root / Mover Companion Tracks** (co-occur 1:1 on `bone = 0x00000000`): `0x765C7D5F` (Vec3), `0xA8219307` (Quat), `0xAF65CA97` (Quat); and 4-track group `0x2E9D4B33` (Vec3), `0x4B331413` (Quat), `0x8C7154F2` (Vec3), `0xABE4A2D7` (Vec3).
- **Upper-Body / Foot Scalar Weights** (`SKEL_Spine3`, `SKEL_Head`, `SKEL_L_Foot`, `SKEL_R_Foot`): `0xB3C29FF4` (Float), `0x135D54F6` (Float), `0xABD2FEB8` (Float).
- **AWC `0x5C` Facial Control Bone IDs**: All 90 `FacialTranslation` `bone_hash` IDs in `audio.rpf` (`Auto_Face_A2A_MAYA_USER_FROMVID` Maya rig controls) do not appear as plaintext strings in `common.rpf`, `data.rpf`, `packs.rpf`, `script.rpf`, or `anim.rpf` headers; they drive `FACIAL_*` bones indirectly via compiled `.yed` expression graphs and remain hash-only without the Maya facial rig control list.

### 3.3 Resolved `crClip` Property, Tag & Attribute JOAAT Keys

| Hash | Resolved Name | Kind | Sample Count (150 YCDs) |
| :---: | :--- | :--- | ---: |
| `0x9A7B6E6D` | `GUID` | Property / Attr (`type 14`) | 1,094 |
| `0xB82E430B` | `Foot` | Tag (footstep event) | 3,591 |
| `0x7EA9DFC4` | `MoveEvent` | Tag (MoVE state event) | 2,022 |
| `0xB80C6AE8` | `Audio` | Tag (audio trigger) | 1,781 |
| `0x622421C8` | `Blink` | Tag (eye blink event) | 801 |
| `0x4977AB78` | `LookIk` | Tag (look-IK window) | 527 |
| `0x550A14CF` | `Interruptible` | Tag (early-out window) | 462 |
| `0xB8CCC339` | `Right` | Attribute | 1,879 |
| `0x1B60404D` | `ID` | Attribute | 1,187 |
| `0x77DD4010` | `Rotation` | Attribute | 1,166 |
| `0x9C0E774C` | `Weight` | Attribute | 1,150 |

---

## 4. CLI Usage (`tools/rig_anim_export.py`)

```powershell
# 1. Combine modular ped mesh + external 596-bone master skeleton + body clip + 60fps facial clip -> validated .glb
python -B tools/rig_anim_export.py combine `
  --mesh-rpf d:\Games\GTA6\packs.rpf --mesh-offset 0x0080B4B000 `
  --skeleton-rpf d:\Games\GTA6\packs.rpf --skeleton-offset 0x0045404000 `
  --anim-rpf d:\Games\GTA6\anim.rpf --anim-offset 0x0276B1000 --anim-index 2 `
  --facial-rpf d:\Games\GTA6\audio.rpf --facial-offset 0x5A629E000 --facial-stream 0 `
  -o D:\GTA6-work\rig_anim_export\ped_combined.glb

# 2. Combine self-contained ped head mesh + 60fps facial clip -> validated .glb
python -B tools/rig_anim_export.py combine `
  --mesh-rpf d:\Games\GTA6\packs.rpf --mesh-offset 0x0072670000 `
  --facial-rpf d:\Games\GTA6\audio.rpf --facial-offset 0x5A629E000 --facial-stream 0 `
  -o D:\GTA6-work\rig_anim_export\head_facial.glb

# 3. Inspect crClip properties and crTags event timelines (anim.rpf .ycd or audio.rpf 0x5C)
python -B tools/rig_anim_export.py inspect-tags d:\Games\GTA6\anim.rpf --offset 0x0276B1000
python -B tools/rig_anim_export.py inspect-tags d:\Games\GTA6\audio.rpf --offset 0x5A629E000 --stream 0

# 4. Report resolved vs unnamed track type & bone hashes
python -B tools/rig_anim_export.py resolve-tracks d:\Games\GTA6\anim.rpf --sample --limit 100 `
  --skeleton-rpf d:\Games\GTA6\packs.rpf --skeleton-offset 0x0045404000

# 5. Find and rank anim.rpf clips matching a target crSkeletonData
python -B tools/rig_anim_export.py find-matches d:\Games\GTA6\anim.rpf `
  --skeleton-rpf d:\Games\GTA6\packs.rpf --skeleton-offset 0x0045404000 --sample --limit 60 --top 10
```
