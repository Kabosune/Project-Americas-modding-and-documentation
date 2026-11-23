# RAGE 9 Skeletons, Animation Compression & Audio-Embedded Facial Animations

This specification documents the binary formats of RAGE 9's skeletal rigs (`crSkeletonData` / `crBoneData`), clip metadata (`crClip` / `crTags` / `crProperties`), compressed animation streams (`crAnimation` / `crBlockStream`), and audio-embedded facial animations (AWC chunk `0x5C` `RSC8`), verified directly against unencrypted RPF9 assets in `d:\Games\GTA6`.

Inspection tool: [tools/anim_inspect.py](../tools/anim_inspect.py) (`skeleton`, `clip`, `awc-facial`).

---

## 1. Skeletons (`crSkeletonData` & `crBoneData`)

Skinned drawables (`.ydr` `rmcDrawable`), drawable dictionaries (`.ydd` `pgDictionary<rmcDrawable>`), and fragment types (`.yft` `fragType`, whose `+0x18` points to an embedded `rmcDrawable`) reference `crSkeletonData` via `rmcDrawable + 0x18` (`skeleton_ptr`, `0x50xxxxxx`).

Verified across four distinct asset classes:
- **Ped torso/armor (`.ydd`)**: `packs.rpf @ 0x0047827000` (`armortorsoswat_fr1_001_regular_ws02_full.#dr`, `69` bones, `inv_bind_err = 4.46e-06`)
- **Ped head/facial (`.ydd`)**: `packs.rpf @ 0x0072670000` (`hc_cs_firewitch_head_fr1_cau_000_m_eyes.#dr`, `43` bones, `inv_bind_err = 2.04e-06`)
- **Prop cloth (`.ydr`)**: `levels.rpf @ 0x046EDE7000` (`fh_shl_01_housea_01_01_cloth.#dr`, `1` bone)
- **Vehicle fragment (`.yft`)**: `levels.rpf @ 0x10D84D6000` (`zion2_mid`, `378` bones, `inv_bind_err = 1.38e-06`)

### 1.1 `crSkeletonData` Header (`0x80` bytes)

| Offset | Size | Type | Field | Verified Example (`PED_HEAD @ 0x3160` / `VEH_ZION2 @ 0x57600`) |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` on disk |
| `0x08` | 8 | `uint64` | `reserved` | `0` |
| `0x10` | 8 | `uint64` | `ref_count` | `1` |
| `0x18` | 4 | `uint32` | `hash_map_slots` | Power-of-two open-addressing table capacity (`128` / `1024`) |
| `0x1C` | 4 | `uint32` | `hash_map_entries` | Always `2 * num_bones` (`86` / `756`) |
| `0x20` | 8 | `ptr64` | `bone_hash_map_ptr` | Array of `hash_map_slots` 8-byte `{uint32 key, uint32 bone_index}` slots (`0xFFFFFFFF` = empty). Stores **both** 16-bit `bone_id` (zero-extended) and 32-bit lowercase `joaat(bone_name)` for every bone. |
| `0x28` | 8 | `ptr64` | `bones_ptr` | Array of `num_bones` × `0x50`-byte `crBoneData` structs |
| `0x30` | 8 | `ptr64` | `inv_bind_matrices_ptr` | `Mat34V[num_bones]` (64 B each) — cumulative inverse bind-pose transforms |
| `0x38` | 8 | `ptr64` | `default_local_matrices_ptr` | `Mat34V[num_bones]` (64 B each) — rest-pose local transforms |
| `0x40` | 8 | `ptr64` | `parent_indices_ptr` | `int16[num_bones]` — flat parent index array (`-1` for roots); matches `crBoneData.parent_index` 100% |
| `0x48` | 8 | `ptr64` | `bone_name_trie_ptr` | Compressed prefix/radix-trie bone name lookup table (`uint16 num_bones, uint16 byte_size, ...`) |
| `0x60` | 4 | `uint32` | `signature` | Skeleton DOF/hierarchy signature (e.g. `0xB8F35DD9`) |
| `0x64` | 4 | `uint32` | `signature_chiral` | Secondary skeleton signature (e.g. `0x31AAE651`) |
| `0x68` | 4 | `uint32` | `signature_non_chiral` | Tertiary skeleton signature / auth ID (e.g. `0xF975E9BA`) |
| `0x6C` | 2 | `uint16` | `num_bones` | Bone count (`43` / `378`) |
| `0x6E` | 2 | `uint16` | `num_bones_2` | Matches `num_bones` |
| `0x70` | 8 | `uint16[4]` | `lod_or_group_counts` | e.g. `(40, 24, 24, 0)` / `(378, 378, 378, 94)` |

### 1.2 `crBoneData` (`0x50` = 80 bytes per bone)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 16 | `vec4` | `default_rotation` | Rest-pose unit quaternion `(x, y, z, w)` |
| `0x10` | 16 | `vec4` | `default_translation` | Rest-pose local translation `(x, y, z, 0)` |
| `0x20` | 16 | `vec4` | `default_scale` | Rest-pose local scale `(sx, sy, sz, 0)` (typically `1, 1, 1`) |
| `0x30` | 8 | `ptr64` | `name_ptr` | Null-terminated ASCII bone name (e.g. `FACIAL_C_FacialRoot`, `chassis`, `bonnet`) |
| `0x38` | 8 | `uint64` | `reserved` | `0` |
| `0x40` | 2 | `uint16` | `dof_flags` | Bitmask: `0x0007` = Rot XYZ, `0x0008` = RotLimits, `0x0070` = Trans XYZ, `0x0700` = Scale XYZ, `0x1000` = HasChildren |
| `0x42` | 2 | `uint16` | `ext_flags` | `0x0000` on peds; `0x0003`/`0x0007` on vehicles/props |
| `0x44` | 2 | `int16` | `next_sibling_index` | Next sibling bone index (`-1` if last child of parent) |
| `0x46` | 2 | `int16` | `parent_index` | Parent bone index (`-1` for root) |
| `0x48` | 2 | `uint16` | `index` | Sequential bone index (`0 .. num_bones - 1`) |
| `0x4A` | 2 | `uint16` | `bone_id` | 16-bit RAGE bone tag (`0x0000` for bone 0) |
| `0x4C` | 2 | `uint16` | `mirror_index` | Mirror bone index (self if unmirrored) |
| `0x4E` | 2 | `uint16` | `subtree_end_index` | Exclusive depth-first end index of this bone's subtree (e.g. `378` for `chassis`, `16` for `bonnet` spanning `5..15`) |

### 1.3 Matrix Convention Verification

Both `default_local_matrices_ptr` (`+0x38`) and `inv_bind_matrices_ptr` (`+0x30`) store row-vector `Mat34V` affine matrices (4 × `vec4`, rows 0–2 = 3×3 basis, row 3 = translation). Accumulating `G[i] = L[i] * G[parent[i]]` and multiplying `G[i] * InvBind[i]` yields the identity matrix `I` across all bones with max error:
- `PED_HEAD` (43 bones): `2.04e-06`
- `PED_ARMOR` (69 bones): `4.46e-06`
- `VEH_ZION2` (378 bones): `1.38e-06`

---

## 2. Clip Metadata (`crClip`, `crProperties`, `crTags`)

Building on the `crClipDictionary` and `crClip` headers documented in [world_geometry_anim_nav.md](world_geometry_anim_nav.md), `crClip + 0x40` (`tags_ptr`) and `crClip + 0x48` (`properties_ptr`) point to self-relative (`datRef`) containers.

### 2.1 `crProperties` / `crTags` Container (`0x28` bytes)

Verified on `anim.rpf @ 0x0276B1000` (`pack:/equip.clip`: 7 properties, 12 tags; `pack:/unequip.clip`: 7 properties, 13 tags):

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 16 | `byte[16]` | `vtable / reserved` | Zeroed on disk |
| `0x10` | 8 | `ptr64` | `parent_clip_ptr` | Back-pointer to owning `crClip` |
| `0x18` | 4 | `uint32` | `count` | Number of `crProperty` / `crTag` entries |
| `0x1C` | 4 | `uint32` | `capacity` | Matches `count` |
| `0x20` | 8 | `uint64` | `items_rel_offset` | Self-relative offset: `items_addr = (container_addr + 0x20) + items_rel_offset` |

### 2.2 `crProperty` (`0x48` B) & `crTag` (`0x50` B)

`crTag` inherits directly from `crProperty` and appends two normalized phase floats:

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x10` | 8 | `uint32[2]` | `attr_count, attr_cap` | Attribute count/capacity (note: index-0 `crProperty` may place these at `+0x20`/`+0x28`) |
| `0x18` | 8 | `uint64` | `attrs_rel_offset` | Self-relative offset: `attrs_addr = (entry_addr + 0x18) + attrs_rel_offset` |
| `0x28` | 4 | `uint32` | `ref_count` | `1` |
| `0x30` | 8 | `ptr64` | `parent_container_ptr` | Points back to owning `crProperties` or `crTags` |
| `0x38` | 2 | `uint16` | `owner_kind` | `1` = property, `2` = tag |
| `0x3A` | 2 | `int16` | `tag_index` | `-1` for property; `0, 1, 2, ...` for tag |
| `0x3C` | 4 | `uint32` | `signature` | Entry signature hash |
| `0x40` | 4 | `uint32` | `key_hash` | JOAAT hash of property/tag key name |
| `0x48` | 4 | `float32` | `start_phase` | **`crTag` only** — normalized start phase in `[0.0, 1.0]` (e.g. `0.2766`) |
| `0x4C` | 4 | `float32` | `end_phase` | **`crTag` only** — normalized end phase in `[0.0, 1.0]` (e.g. `0.5532`, `1.0000`) |

Each `crPropertyAttribute` record begins with `{uint32 name_hash, uint16 attr_type, int16 unk(-1)}` followed by its value payload (`1` = `Float` 4 B, `2` = `Int` 4 B, `3` = `Bool` 4 B, `6/7/8` = `Vec3/Vec4/Quat` 16 B, `12` = `HashString` 4 B, `14` = `Data16` 24 B with 8 B alignment pad).

---

## 3. `crAnimation` Tracks & `crBlockStream` Compression

### 3.1 Track / DOF Descriptor Table (`crAnimation + 0x60`, 12 bytes per track)

Each entry in `tracks_ptr` (`track_count` entries) is a **12-byte** descriptor sorted by `(track_type_hash, bone_hash)`:

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `uint32` | `bone_hash` | 32-bit lowercase `joaat(bone_name)` (`0x00000000` for root/mover/camera) |
| `0x04` | 4 | `uint32` | `track_type_hash` | 32-bit lowercase JOAAT of the track type name (see table below) |
| `0x08` | 4 | `uint32` | `format_enum` | **`0` = Quaternion (4f)**, **`2` = Vector3 (3f)**, **`3` = Vector2 (2f)**, **`4` = Float (1f)** |

Verified JOAAT track types across `anim.rpf` and `audio.rpf`:

| `track_type_hash` | Resolved Track Name | `format_enum` | Observed Role |
| :--- | :--- | :--- | :--- |
| `0x98E1750C` | `BoneRotation` | `0` (Quat) | Skeletal bone rotations (35,977 in sample) |
| `0xF791A95F` | `BoneTranslation` | `2` (Vec3) | Skeletal bone translations (11,880) |
| `0x7AAA9F60` | `BoneScale` | `2` (Vec3) | Skeletal bone scales (175) |
| `0x2DEEFADD` | `GenericControl` | `4` (Float) | Generic scalar / expression controls (6,134) |
| `0xF5C3A5B6` | `GenericTranslation` | `2` (Vec3) | Generic 3D translation tracks (343) |
| `0x6DDEF121` | `CameraTranslation` | `2` (Vec3) | Camera translation (343) |
| `0x60D0644C` | `FirstPersonCameraWeight` | `4` (Float) | First-person camera blend weight (463) |
| `0x364D3BDB` | `FacialTranslation` | `4` (Float) / `3` (Vec2) | 60 fps facial rig / lip-sync controls in AWC `0x5C` |

### 3.2 `crBlockStream` Binary Layout (Verified 1,150 / 1,150 Exact in `anim.rpf`)

Each pointer in `crAnimation.blocks_ptr` (`+0x50`) points to a self-contained `crBlockStream` block. Every block consists of four contiguous regions:

1. **32-byte Header (`+0x00..+0x1F`)**:
   - `+0x00` (`uint32`): `signature`
   - `+0x04` (`uint32`): `data_size` (`total_block_size - 0x20`)
   - `+0x08` (`uint32`): `start_frame` (`0` for block 0)
   - `+0x0C` (`uint32`): `frames_rel_offset` — offset to frame bitstream **relative to `+0x20`** (`frames_off = 0x20 + frames_rel_offset`)
   - `+0x10` (`uint32`): `total_block_size` (exact byte length of the block)
   - `+0x14` (`uint16`): `unk_14` (`2`)
   - `+0x16` (`uint16`): `num_frames` (frames in this block, e.g. `50`, `96`, `176`)
   - `+0x18` (`uint16`): `frame_stride` (bytes per frame in the bitstream, 4-byte aligned, e.g. `16`, `48`, `132`; `0` when all animated channels are variable-length)
   - `+0x1A` (`uint16`): `indirect_meta`
   - `+0x1C` (`uint16`): `direct_bit_count` — exact sum of `bits` across all `bucket[4]` direct quantized float channels
   - `+0x1E` (`uint16`): `dof_or_stride_meta`

2. **Channel Descriptor Region (`+0x20 .. frames_off`)**, laid out strictly in bucket order:
   - **`bucket[0]` (`counts[0]` × 12 B)**: Static Quaternions (`float32 x, y, z`; `w = +sqrt(max(0, 1 - x^2 - y^2 - z^2))`).
   - **`bucket[1]` (`counts[1]` × 12 B)**: Static Vector3s (`float32 x, y, z`).
   - **`bucket[2]` (`counts[2]` × 4 B)**: Static single Floats (`float32 val`).
   - **`bucket[4]` (`counts[4]` × 12 B)**: Direct Quantized Floats (`crAnimChannelQuantizeFloat`):
     `{uint32 bits, float32 quantum, float32 offset}`. Each frame stores a `bits`-wide unsigned integer `v` in the LSB-first frame bitstream; decoded value is **`offset + quantum * v`**.
   - **`bucket[5]` (`counts[5]` × variable)**: Indirect / Palette Quantized Floats (`crAnimChannelIndirectQuantizeFloat`):
     `{uint32 index_bits, uint32 val_bits, uint32 palette_words, float32 quantum, float32 offset, uint32 palette[palette_words]}` (`20 + 4 * palette_words` bytes). Each frame stores an `index_bits`-wide index `idx` immediately following `bucket[4]` bits; `pv` is read as `val_bits` at bit offset `idx * val_bits` in `palette[]`, yielding **`offset + quantum * pv`**.
   - **`bucket[10]` (`counts[10]` × variable)**: Variable-length / sparse curve float channels, self-framed by `{uint32 word_count, uint8 bits_a, uint8 bits_b, uint16 flags, float32 quantum, float32 offset, ...}` (exact size = `word_count * 4` bytes).

3. **Frame Bitstream (`frames_off .. frames_off + num_frames * frame_stride`)**:
   - `num_frames` fixed-stride rows of `frame_stride` bytes, packed LSB-first: all `bucket[4]` direct quantized integers followed by all `bucket[5]` indirect palette indices.

4. **SIMD Channel Index Tail (`tail_off .. total_block_size`)**:
   - Starts with `uint16 counts[11]` (22 bytes).
   - Followed for each non-zero `counts[i]` by `((counts[i] + 3) & ~3)` `uint16` component indices (`4 * track_idx + component`, padded to 4-wide SIMD lanes with sentinel `4 * track_count`).
   - **`bucket[7]`**: Smallest-three positive quaternion component reconstruction (`q[c] = +sqrt(max(0, 1 - sum_{j!=c} q[j]^2))`, where `c = idx % 4` can be any of `x, y, z, w`).
   - **`bucket[8]`**: Smallest-three negative quaternion component reconstruction (`q[c] = -sqrt(max(0, 1 - sum_{j!=c} q[j]^2))`).

Across **1,150** `crBlockStream` blocks sampled from `anim.rpf`:
- Channel descriptor byte span matches `frames_rel_offset`: **1,150 / 1,150 (100%)**
- `bucket[4]` bit sum matches `direct_bit_count`: **1,150 / 1,150 (100%)**
- SIMD index tail matches `total_block_size`: **1,150 / 1,150 (100%)**

### 3.3 Decoded Sample Curve (`anim.rpf @ 0x0276B1000`, `biped_q5@biped@0@30_1.anim`)

13 direct quantized float channels across 50 frames (`stride = 16 B`, `bits = 99`):

```text
fr[0]: -0.0000  +0.0001  -0.0383  +0.0037  -0.0001  -0.0659
fr[1]: +0.0041  +0.0069  -0.0333  +0.0032  -0.0112  -0.0605
fr[2]: +0.0131  +0.0159  -0.0262  +0.0032  -0.0236  -0.0294
fr[3]: +0.0173  +0.0249  -0.0294  +0.0032  -0.0215  +0.0268
```

---

## 4. Audio-Embedded Facial Animations (AWC `0x5C` `RSC8` in `audio.rpf`)

Speech banks in `audio.rpf` (`ADAT` v1, e.g. `flags = 0xFF02`) attach a **`0x5C` (`animation_rsc8`)** chunk to each dialogue stream. Sampling **500** `0x5C` chunks across `audio.rpf` confirms **100% (500/500)** are **uncompressed inline `RSC8` `crClipDictionary` resources** driving a **60 fps** facial rig.

### 4.1 `RSC8` Framing Header (`0x00..0x0F`, 16 bytes)

| Offset | Size | Type | Field | Observed Values (500/500) |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `char[4]` | `magic` | `"RSC8"` (`52 53 43 38`) |
| `0x04` | 4 | `uint32` | `version_flags` | `0x00001F41` |
| `0x08` | 4 | `uint32` | `virtual_size_flags` | `(virtual_size & ~0xF) \| 0x4` (e.g. `0x2324` → `0x2320` B virtual segment; chunk size = `0x10 + 0x2320 = 9008` B) |
| `0x0C` | 4 | `uint32` | `physical_flags` | `0x00000001` (virtual-only, no physical segment) |

Immediately at `+0x10` begins a standard, **uncompressed** RAGE 9 `crClipDictionary` virtual segment (`0x50xxxxxx` pointers relative to `+0x10`).

### 4.2 Facial Rig Structure & Decoded 60 fps Example

Every inspected `0x5C` payload (500/500) contains:
- `1` `crClip` (e.g. `pack:/move_in_01.clip`, `pack:/drug_deal_exchange_skittish_01.clip`, `pack:/threaten_shut_up_01.clip`, `pack:/berate_agitated_bow_out_no_response_01.clip`) with `4` `crProperties`.
- `1` `crAnimation` with **90 `FacialTranslation` (`0x364D3BDB`) tracks**: `80` scalar `Float` (`format = 4`) tracks + `10` `Vec2` (`format = 3`) tracks = **100 scalar facial rig controls**, sampled at **60 fps** (`(num_frames - 1) / duration == 60.0 Hz`).

Decoded 60 fps `FacialTranslation` curves from `audio.rpf` AWC `@ 0x5A629E000`, stream 0 (`pack:/move_in_01`, `1.217 s`, `74` frames, `45` quantized + `24` static + `31` variable channels):

```text
fr[0] (t=0.000s): +0.0259  +0.1136  +0.0960  -0.0635  +0.0153  +0.0268
fr[1] (t=0.017s): +0.0259  +0.1165  +0.0993  -0.0653  +0.0159  +0.0273
fr[2] (t=0.033s): +0.0279  +0.1243  +0.1060  -0.0702  +0.0172  +0.0284
fr[3] (t=0.050s): +0.0307  +0.1349  +0.1168  -0.0774  +0.0190  +0.0307
```

---

## 5. CLI Usage (`tools/anim_inspect.py`)

```powershell
# Inspect specific ped/vehicle skeletons and verify inverse-bind matrices
python tools/anim_inspect.py skeleton d:\Games\GTA6\packs.rpf --offset 0x0072670000 --bones-limit 12
python tools/anim_inspect.py skeleton d:\Games\GTA6\levels.rpf --offset 0x10D84D6000 --bones-limit 12
python tools/anim_inspect.py skeleton d:\Games\GTA6\packs.rpf --sample --sample-mb 2 --limit 4 --stop-at-limit

# Inspect crClipDictionary, crTags/crProperties, tracks, and decoded crBlockStream keyframes
python tools/anim_inspect.py clip d:\Games\GTA6\anim.rpf --offset 0x0276B1000 --tags --frames 5
python tools/anim_inspect.py clip d:\Games\GTA6\anim.rpf --sample --sample-mb 2 --limit 5 --frames 3

# Extract & decode 0x5C RSC8 60fps facial animations from audio.rpf
python tools/anim_inspect.py awc-facial d:\Games\GTA6\audio.rpf --offset 0x5A629E000 --limit 3 --frames 5
python tools/anim_inspect.py awc-facial d:\Games\GTA6\audio.rpf --sample --sample-mb 8 --limit 5 --per-awc 2 --stop-at-limit
```
