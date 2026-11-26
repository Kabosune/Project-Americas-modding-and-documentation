# RAGE 9 Fragment Types (`.yft` / `gtaFragType`) Binary Specification

This specification documents the binary layout of RAGE 9 destructible & vehicle fragment resources (`.yft` / `gtaFragType`), verified directly against unencrypted RPF9-embedded `RSC` payloads in `d:\Games\GTA6\levels.rpf` and `d:\Games\GTA6\packs.rpf` (no executables or DLLs inspected).

Companion CLI tool: [tools/yft_inspect.py](../tools/yft_inspect.py) (`scan`, `inspect`, `verify`, `export`). Every number below is reproduced by a command in [Verification](#verification).

---

## 1. Architectural Shift in RAGE 9 (`gtaFragType`)

Compared to RAGE 7/8 (GTA V / RDR2), RAGE 9 **flattens** the fragment hierarchy and compacts per-group physics parameters:

1. **Direct Inline Physics Pointers**: Instead of an intermediate `fragPhysicsLODGroup` → `fragPhysicsLOD[3]` indirection, `gtaFragType` directly stores pointers to `phArchetypeDamp` (`+0x10`), `fragDrawable` (`+0x18`), `fragTypeGroup[]` (`+0x20`), and `fragTypeChild[]` (`+0x28`), with counts packed into `uint16[4]` at `+0x30`.
2. **Half-Precision (`float16`) Group Physics Parameters**: `fragTypeGroup` (`0x70` = 112 B) packs `strength`, `forceTransmissionScaleUp/Down`, `minDamageForce`, `damageHealth`, `weaponHealth`, and joint limits as **IEEE 754 `float16`** (`<e`).
3. **`phBoundComposite` ↔ `fragTypeChild` Bound Sharing & Damaged-Swap Children**: `phArchetypeDamp->bounds_ptr` points to a `phBoundComposite` containing all **undamaged** child bounds. Each `fragTypeChild` (`0x50` B) stores `composite_bound_index` at `+0x4A`, which indexes `phBoundComposite.child_bounds_ptr[]` directly (`100%` exact pointer match on all attached children across all 10 verified `.yft`s: `605/605`). Assets with swappable damaged collision bounds (e.g. `supervolito`: `87` children vs `78` composite slots; `bus2_frag_mid`: `163` vs `151`; `dodo`: `130` vs `114`; `volatus_mid`: `110` vs `99`) place those `9 / 12 / 16 / 11` (`48` total) damaged-state children in `fragTypeGroup`'s `[end_undamaged_child .. end_damaged_child)` range (`+0x1C..+0x1E`), set `composite_bound_index = 0xFFFF`, and omit them from the undamaged `phBoundComposite`. Because damaged swaps are interleaved inside `fragTypeChild[]`, match children to composite slots by **`composite_bound_index` (`+0x4A`) or `bound_ptr`**, not by `fragTypeChild` array index.
4. **Paged Virtual/Physical Chunks via `pgBlockMap`**: Large `.yft` virtual segments (e.g. `zion2_mid`, `476,640 B = 0x70000 + 0x45E0`) span multiple 64 KiB-aligned zlib chunks; `pgBlockMap + 0x08` stores exact `(uint8 num_virt_chunks, uint8 num_phys_chunks)` (chunk counts equal the blockMap bytes on `7/7` sampled `.yft`).
5. **Skinned/Vehicle Meshlet Header Flags**: In `rmcDrawable` physical meshlet index buffers (`ib_phys_ptr`), vehicle geometries set bit 30 (`0x40000000`) and sub-flags in bits `16..23` (e.g. `ml_hdr0 = 0xC0020022`). Bit 30 is set on `34/38` `zion2_mid` and `5/5` `supervolito` LOD0 geometries, and on `0` of the `10` prop/glass/biped geometries. The meshlet count is the **low 16 bits** (`ml_hdr0 & 0xFFFF`): all `53` LOD0 geometries across the 7 samples decode with `oob=0`. **Hypothesis:** bit 31 (`0x80000000`) selects `uint16` global vertex indices. It is set on `53/53` sampled geometries, so the `uint32` case was never observed.

---

## 2. `gtaFragType` Top-Level Header (`0x110` bytes)

### Verified Hex Example (`levels.rpf @ 0x10D84D6000`, `zion2_mid`, `virt = 0x745E0`, `phys = 0x70D4C0`)

```text
0000: 00 00 00 00 00 00 00 00  80 C0 06 50 00 00 00 00  vtable=0, blockMap=0x5006C080 (v=2,p=2)
0010: 20 58 05 50 00 00 00 00  50 5D 04 50 00 00 00 00  archetype=0x50055820, commonDrawable=0x50045D50
0020: D8 EE 01 50 00 00 00 00  20 06 02 50 00 00 00 00  groups=0x5001EED8, children=0x50020620
0030: 01 00 01 00 35 00 36 00  80 DB 06 50 00 00 00 00  counts=(1,1,53,54), secBounds=0x5006DB80
```

Further fields of the same header (decoded values only; the raw-byte excerpt above is capped at 64 B per AGENTS.md):

```text
+0x0060: origCG=(-0.001,-0.167,+0.239), hash=0xD418625E
+0x0080: sphere=(-0.001,-0.073,+0.340, r=2.701m)
+0x00A0: name_ptr=0x5006EDF0 ("zion2_mid")
+0x00D0: gravityFactor=0.70, glassPaneCount=0xFFFF (none)
+0x00F0: vehicleGlassWindowData=0x50021700 ("HWGV")
+0x0100: u32=378 (0x17A) = num_bones here (meaning: Hypothesis)
```

### Field Layout Table

| Offset | Size | Type | Field | Notes / Verified Values |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` on disk (`pgBase`) |
| `0x08` | 8 | `ptr64` | `block_map_ptr` | `pgBlockMap*` (`+0x08: u8 virt_chunks, u8 phys_chunks`) |
| `0x10` | 8 | `ptr64` | `archetype_ptr` | `phArchetypeDamp*` (`0` on simple non-physics parts) |
| `0x18` | 8 | `ptr64` | `common_drawable_ptr` | Embedded `fragDrawable` (`rmcDrawable`, `+0x18` → `crSkeletonData*`) |
| `0x20` | 8 | `ptr64` | `groups_ptr` | `fragTypeGroup[num_groups]` (`0x70` B stride) |
| `0x28` | 8 | `ptr64` | `children_ptr` | `fragTypeChild[num_children]` (`0x50` B stride) |
| `0x30` | 2 | `uint16` | `num_lods_or_flags` | `1` on `5/7` samples; `2` on the glass prop and `supervolito` (**Hypothesis:** meaning) |
| `0x32` | 2 | `uint16` | `num_root_groups` | `1` for vehicles/props; `6` for `char_bipedbounds` |
| `0x34` | 2 | `uint16` | `num_groups` | Breakable group count (`53` on `zion2_mid`, `65` on `supervolito`, `8` on `prop_am_bin_30a`) |
| `0x36` | 2 | `uint16` | `num_children` | Fragment child count (`54` on `zion2_mid`, `87` on `supervolito`, `26` on `prop_am_bin_30a`) |
| `0x38` | 8 | `ptr64` | `secondary_bounds_ptr` | Optional descriptor `{ptr64 items_ptr, u64 flags (0x1000000000), u32 count, u32 pad}` pointing to an array of **`0x40`-byte (64 B)** interior/cloth/IK convex proxy bound entries (§3.4). Verified `1,004/1,004` valid `phBound*` and `1,004/1,004` exact bone JOAAT matches across all 7 assets with `+0x38 != 0` in the verified set (`262` `zion2_mid`, `169` `supervolito`, `7` `prop_am_bin_30a`, `4` `prop_am_bin_27a`, `40` `prop_am_mopbucket_01a`, `306` `dodo`, `216` `volatus_mid`) |
| `0x60` | 16 | `vec4` | `original_root_cg_offset` | Rest-pose center-of-gravity `(x, y, z)`; `.w` equals `joaat(bone[0].name)` on `2/2` vehicles (`0xD418625E` = `joaat("chassis")`) but on `0/5` non-vehicle samples (**Hypothesis:** different meaning there) |
| `0x70` | 16 | `vec4` | `unbroken_cg_offset` | Optional alternate unbroken CG (non-zero only on `prop_am_glass_frag_bk04_apt_1m2_2m95`, `1/7` samples) |
| `0x80` | 16 | `vec4` | `bounding_sphere` | `(cx, cy, cz, radius)` in meters |
| `0x90` | 8 | `ptr64` | `undamaged_matrices_ptr` | Optional `crMatrixSet` (`+0x10: u16 count, u16 cap`, `+0x20: Mat34V[count]`; `count == num_bones` on the `6/6` samples with a non-null pointer; null on `zion2_mid`) |
| `0x98` | 8 | `ptr64` | `glass_pane_model_infos_ptr` | Optional `bgPaneModelInfoBase*[glass_pane_count]` (non-zero on destructible glass props) |
| `0xA8` | 8 | `ptr64` | `name_ptr` | Null-terminated ASCII fragment name (e.g. `"zion2_mid"`, `"prop_am_bin_30a"`) |
| `0xB8` | 8 | `uint32[2]` | `flags_and_break_dist` | **Hypothesis:** fragment type flags + breakable distance / tuning float |
| `0xD0` | 4 | `float32` | `gravity_factor` | `0.70f` (`0x3F333333`) on `7/7` samples |
| `0xD8` | 4 | `uint16[2]` | `glass_pane_count, cap` | `0xFFFF` when absent; `(1, 1)` on `prop_am_glass_frag_bk04_apt_1m2_2m95`; `supervolito` has `(1, 0)` with a null `+0x98` (open question) |
| `0xF0` | 8 | `ptr64` | `vehicle_glass_window_ptr` | Vehicle-only `CVehicleGlassWindowData*` starting with magic `"HWGV"` |
| `0x100` | 4 | `uint32` | unknown | **Hypothesis:** count meta. It equals `num_bones` on both vehicles and `num_children` on `prop_am_bin_27a` and the biped bounds; it matches neither on the other 3 |

---

## 3. Physics Archetype, Groups & Children

### 3.1 `phArchetypeDamp` (`hdr + 0x10`)

| Offset | Size | Type | Field | Example (`prop_am_bin_27a`, `levels.rpf @ 0x1050105000`, archetype at virt `0x30F0`) |
| :--- | :---: | :--- | :--- | :--- |
| `0x10` | 4 | `uint32` | `archetype_type` | `2` (`ARCHETYPE_DAMP`) |
| `0x18` | 8 | `ptr64` | `filename_ptr` | `"prop_am_bin_27a"` |
| `0x20` | 8 | `ptr64` | `bounds_ptr` | `phBoundComposite*` (`bound_type = 0x06`) |
| `0x40` | 16 | `vec4` | `ang_inertia_and_mass` | `(1.639, 1.639, 0.267, mass = 28.000 kg)` |
| `0x50` | 16 | `vec4` | `inv_ang_inertia_and_inv_mass` | `(0.610, 0.610, 3.748, 1/mass = 0.0357)` |

### 3.2 `fragTypeGroup` (`hdr + 0x20`, `0x70` = 112 bytes/group)

Every group binds to a skeleton bone via both `bone_index` (`+0x10`) and `bone_name_hash` (`+0x08`, lowercase `joaat(bone_name)` — verified **100% exact**: `53/53` on `zion2_mid`, `65/65` on `supervolito`, `8/8` on `prop_am_bin_30a`, `10/10` on `prop_am_mopbucket_01a`, `6/6` on `char_bipedbounds`, `2/2` glass prop, `1/1` `prop_am_bin_27a`).

| Offset | Size | Type | Field | Notes |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 4 | `uint32` | `flags0` | Bit `1` (`0x02`) is set on the glass prop's `Glass` group (`0x00800002`). **Hypothesis:** bit 1 = `GLASS`, bit `2` (`0x04`) = frame/disappear, upper bits = damage/latch flags |
| `0x04` | 4 | `uint32` | `flags1` | Secondary group flags (observed: `0`, `0x08`, `0x0C`, `0x0E`) |
| `0x08` | 4 | `uint32` | `bone_name_hash` | Lowercase `joaat(crBoneData.name)` (e.g. `0xD418625E` = `"chassis"`) |
| `0x10` | 2 | `uint16` | `bone_index` | Index into `crSkeletonData.bones_ptr` |
| `0x14` | 2 | `uint16` | `first_child_group` | First sub-group index (`0xFFFF` iff leaf: `145/145` groups) |
| `0x16` | 2 | `int16` | `parent_group_index` | Parent `fragTypeGroup` index (`-1` = `0xFFFF` for root groups) |
| `0x18` | 2 | `uint16` | `num_child_groups` | Number of direct sub-groups (equals the number of groups naming it as parent on `145/145`; `37` for `zion2_mid` `chassis`) |
| `0x1A` | 2 | `uint16` | `first_child_index` | Inclusive start index into `fragTypeChild[]` for undamaged children |
| `0x1C` | 2 | `uint16` | `end_undamaged_child` | Exclusive end index of undamaged children (`[first .. end_undamaged)` — sum equals `phBoundComposite.num_children` on `10/10` verified `.yft`s) |
| `0x1E` | 2 | `uint16` | `end_damaged_child` | Exclusive end index of **damaged-swap children** (`[end_undamaged .. end_damaged)` — `9` on `supervolito`, `12` on `bus2_frag_mid`, `16` on `dodo`, `11` on `volatus_mid`; `sum(end_damaged - first) == num_children` on `10/10` verified `.yft`s) |
| `0x20` | 2 | `uint16` | `end_all_child` | Exclusive end of all children owned by this group (`== end_damaged_child` on `406/406` groups across all 10 verified `.yft`s) |
| `0x28` | 2 | `float16` | `strength` | Break impulse threshold (observed `100`, `75`, `500`, `2000`, `2500`, `5000`, `0`, `-1`; **Hypothesis:** `-1.0` = unbreakable) |
| `0x2A` | 2 | `float16` | `force_trans_scale_up` | Mostly `0.25` or `1.0`; `supervolito` also has `0.0` and `≈0.1` (`0.09998`) |
| `0x2C` | 2 | `float16` | `force_trans_scale_down` | Mostly `0.25`; `supervolito` also has `0.0` and `≈0.1` |
| `0x2E` | 2 | `float16` | `min_damage_force` | `0.0` or `1.0` |
| `0x30` | 2 | `float16` | `damage_health` | Damage HP (observed `100`, `250`, `500`, `1000`, `0`, `-1`) |
| `0x32` | 2 | `float16` | `weapon_health` | Weapon damage HP (observed `1000`, `500`, `100`, `2000`, `0`, `65504` = f16 max) |
| `0x34..0x6F` | 60 | `float16[]` | `joint_and_damage_tuning` | **Hypothesis:** soft/hard joint angle limits, latch strength, weapon scale, etc. (not decoded by the tool) |

### 3.3 `fragTypeChild` (`hdr + 0x28`, `0x50` = 80 bytes/child)

| Offset | Size | Type | Field | Notes |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 16 | `quat` | `local_rotation` | Principal-axis / local orientation quaternion `(x, y, z, w)` |
| `0x10` | 12 | `vec3` | `local_offset` | Local centroid / offset `(x, y, z)` |
| `0x1C` | 4 | `uint32` | `flags` | Child flags (observed `0` or `1`) |
| `0x20` | 16 | `vec4` | `ang_inertia_and_mass` | `(Ix, Iy, Iz, undamaged_mass_kg)` |
| `0x30` | 8 | `ptr64` | `bound_ptr` | `phBound*`. Same pointer as one `phBoundComposite.child_bounds_ptr[]` slot (index-aligned except on `supervolito`, see §1) |
| `0x38` | 8 | `uint64` | `bound_meta_flags` | **Hypothesis:** collision layer / sub-flags |
| `0x40` | 4 | `uint32` | `type_flags` | RAGE physics collision type bitmask (`0x07F33E40` on `141/141` vehicle children) |
| `0x44` | 4 | `uint32` | `include_flags` | RAGE physics collision include bitmask (`0x00000020` on `141/141` vehicle children) |
| `0x48` | 2 | `uint16` | `owner_group_index` | Owning `fragTypeGroup` index (`index` lies in `[first_child .. end_damaged_child)` on `100%` of children across all 10 verified `.yft`s) |
| `0x4A` | 2 | `uint16` | `composite_bound_index` | Index into `phBoundComposite.child_bounds_ptr[]` (`comp_bound_ptrs[comp_idx] == bound_ptr` on `605/605` attached children across all 10 verified `.yft`s), or **`0xFFFF`** for damaged-swap children (`48/48` in `[end_undamaged .. end_damaged)` and absent from the undamaged `phBoundComposite`) |

### 3.4 Secondary Convex Proxy Bound Array (`hdr + 0x38`, `0x40` = 64 bytes/entry)

When `hdr + 0x38` is non-null, it points to a `0x18`-byte descriptor `{ptr64 items_ptr, uint64 desc_flags, uint32 count, uint32 pad}` where `desc_flags = 0x0000001000000000` on `7/7` verified assets with `+0x38 != 0` (both vehicles and destructible props). Each entry in `items_ptr[count]` is **`0x40` bytes (64 B)** (not `0x30` B; see also [vehicle_shatter_and_tuning.md](vehicle_shatter_and_tuning.md)):

| Offset | Size | Type | Field | Verified Values & Semantics |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 16 | `quat` | `rotation` | Local orientation quaternion `(x, y, z, w)` |
| `0x10` | 12 | `vec3` | `position` | Local position `(x, y, z)` (`+0x1C` = `0`) |
| `0x20` | 8 | `ptr64` | `bound_ptr` | `phBound*` to a convex primitive (`ConvexHull` `0x0D`, `TaperedCylinder` `0x0E`, `TaperedCapsule` `0x02`, `Capsule` `0x01`, `Sphere` `0x00`, `Cylinder` `0x09`, `Box` `0x03`) — `1,004/1,004` valid |
| `0x28` | 8 | `uint64` | `layer_meta` | Constant `0x0000001000000000` on `1,004/1,004` entries |
| `0x30` | 4 | `uint32` | `type_flags` | Constant `0x03E00000` (interior/cloth/IK convex collision layers) on `1,004/1,004` entries |
| `0x34` | 4 | `uint32` | `include_flags` | `0x00000000` |
| `0x38` | 4 | `uint32` | `bone_name_hash` | Lowercase `joaat(crBoneData.name)` — `1,004/1,004` (`100%`) exact matches against the fragment's skeleton (vehicles and props alike) |
| `0x3C` | 4 | `uint32` | `pad` | `0` |

---

## 4. `phBoundComposite` & Observed Child `phBound` Types

`phBoundComposite` (`+0x10 = 0x06`, documented in [geometry_and_bounds.md](geometry_and_bounds.md)) stores `child_bounds_ptr` (`+0x70`) and `current_matrices_ptr` (`+0x78`, `Mat34V[num_children]`, column-major with translation in `col3`). Across the 7 sampled `.yft`, fragment children use nine `phBound::Type` codes (`0x00–0x04`, `0x08`, `0x09`, `0x0D`, `0x0E`). The composite itself is `0x06`, and `0x05` (BVH) was not seen in any `.yft`. Shape-field semantics in the right column are **Hypothesis:** unless a count is given, because the tool builds proxy meshes from the AABB only.

| `bound_type` | RAGE Class | Key Fields & Usage |
| :---: | :--- | :--- |
| `0x00` | `phBoundSphere` | `+0x14: float radius` (e.g. prop eyes/ornaments) |
| `0x01` | `phBoundCapsule` | Y-axis capsule from `box_min/box_max` (e.g. `prop_am_bin_30a` bags/head) |
| `0x02` | `phBoundTaperedCapsule` | `+0x70: float3 (radius_a, radius_b, half_height)` — **all 28/28 bounds** in `packs.rpf` `char_bipedbounds_*` |
| `0x03` | `phBoundBox` | Exact AABB `[box_min, box_max]` (e.g. `chassis_dummy`, `door_droop_*`, glass frame/pane) |
| `0x04` | `phBoundGeometry` | Same quantized vertex/polygon layout as `phBoundBVH` (`+0x88 polys_ptr`, `+0x90 quantum`, `+0xA0 qoff`, `+0xB0 compressed_verts_ptr`, `+0xD0 vc/pc`) — **43/54** children of `zion2_mid` |
| `0x05` | `phBoundBVH` | Static/world BVH collision mesh (see [geometry_and_bounds.md](geometry_and_bounds.md)) |
| `0x06` | `phBoundComposite` | Top-level compound container referenced by `phArchetypeDamp + 0x20` |
| `0x08` | `phBoundDisc` | X-axis wheel/brake disc (`half_thickness = max.x`, `radius = max.y`) — **8/54** children of `zion2_mid` (4 wheels + 4 brake discs) |
| `0x09` | `phBoundCylinder` | Y-axis cylinder (`radius = max.x`, `half_height = max.y`) — e.g. bin bodies, mop wheels, secondary bounds |
| `0x0D` | `phBoundConvexHull` | **Hypothesis:** inline convex vertices starting at `+0x70` (seen on `prop_am_mopbucket_01a` `3/29`, `prop_am_bin_27a` `8/20`) |
| `0x0E` | `phBoundTaperedCylinder` | Y-axis circular frustum (`0x90` B, §4.1) with Minkowski margin — seen on `prop_am_bin_27a` primary children (`2/20`, non-zero margin) and in `+0x38` secondary-bound arrays (`75` unique instances across the verified set) |

### 4.1 `phBound` Type `0x0E` (`phBoundTaperedCylinder`, `0x90` = 144 bytes)

Type `0x0E` is a **Y-axis tapered cylinder (circular frustum)** with Minkowski collision margin `m = box_max.w` (`+0x2C`), confirmed to IEEE-754 `float32` precision (`max_err <= 1.38e-7`) across all **`75` unique instances** in the verified `.yft` set (`7` `zion2_mid`, `18` `supervolito`, `3` `prop_am_bin_30a`, `5` `prop_am_bin_27a`, `7` `prop_am_mopbucket_01a`, `17` `dodo`, `18` `volatus_mid`; `16` tapered with `r_top != r_bot`, `2` with `margin > 0` on `prop_am_bin_27a` primary children). Struct size is **`0x90` bytes** (consecutive `0x0E` allocations in `zion2_mid` and `supervolito` are spaced by `0x90` B).

| Offset | Size | Type | Field | Verified Semantics & Exact Relations |
| :--- | :---: | :--- | :--- | :--- |
| `0x10` | 2 | `uint8[2]` | `bound_type, flags` | `0x0E` (14), `0x01` |
| `0x14` | 4 | `float32` | `radius` | `hypot(max(R_top, R_bot), height)` (`max_err = 1.38e-7`) |
| `0x20` | 16 | `vec4` | `box_max_and_margin` | `(R_max, +height/2, R_max, margin)` where `R_max = max(R_top, R_bot)` (`max_err = 3.75e-9`) |
| `0x30` | 16 | `vec3 + u32` | `box_min_and_flag` | `(-R_max, -height/2, -R_max, 1)` |
| `0x40` | 12 | `vec3` | `centroid` | `(0, 0, 0)` on `75/75` instances |
| `0x50` | 12 | `vec3` | `cg_offset` | `(0, (h / 4) * (R_top² - R_bot²) / (R_top² + R_top·R_bot + R_bot²), 0)` (`max_err = 6.35e-9`) |
| `0x60` | 16 | `vec4` | `volume_distribution` | `(Ix, Iy, Iz, volume)` where `volume = (π·h / 3) * (R_top² + R_top·R_bot + R_bot²)` (`max_rel_err = 1.33e-7`) |
| `0x70` | 4 | `float32` | `r_top_inner` | Inner top radius at `y = +height/2 - margin` |
| `0x74` | 4 | `float32` | `r_bot_inner` | Inner bottom radius at `y = -height/2 + margin` |
| `0x78` | 4 | `float32` | `height` | Outer total height `= box_max.y - box_min.y` (`max_err = 0.0`) |
| `0x7C` | 4 | `float32` | `taper_factor_top` | `√(1 + t²) + t`, where `t = (r_top_inner - r_bot_inner) / (height - 2·margin)` (`max_err = 1.20e-7`) |
| `0x80` | 4 | `float32` | `taper_factor_bot` | `√(1 + t²) - t = 1 / taper_factor_top` (`max_err = 1.03e-7`) |
| `0x84..0x8F` | 12 | `uint32[3]` | `pad` | All zero on `75/75` instances |

The outer top and bottom radii (shifted outward from the shrunk core by `margin` normal to both the flat caps and the slanted wall) are:

```text
R_top = r_top_inner + margin * taper_factor_top
R_bot = r_bot_inner + margin * taper_factor_bot
```

When `r_top_inner == r_bot_inner` (untapered cylinder), `t = 0` and `taper_factor_top = taper_factor_bot = 1.0`.

---

## 5. Breakable Glass: `bgPaneModelInfoBase` & Vehicle `HWGV` / `CWGV`

RAGE 9 uses two distinct glass representations depending on asset class:

### 5.1 Architectural / Prop Glass Panes (`bgPaneModelInfoBase`, `hdr + 0x98`)

Verified on `levels.rpf @ 0x103995B000` (`prop_am_glass_frag_bk04_apt_1m2_2m95`, `hdr + 0xD8 = (1, 1)`):
- `hdr + 0x98` points to `bgPaneModelInfoBase*[glass_pane_count]`.
- Each `bgPaneModelInfoBase` record (e.g. `@ 0x0F40`):
  - `+0x00`: `vec3 pos_base` = `(+0.600, +0.010, +1.475)`
  - `+0x10`: `vec3 vec_width` = `(-1.200, 0.000, 0.000)` → **`1.20 m` width** (matches `1m2` in asset name)
  - `+0x20`: `vec3 vec_height` = `(0.000, 0.000, -2.950)` → **`2.95 m` height** (matches `2m95` in asset name)
  - `+0x30`: `vec4 uv_bounds` = `(0.100, -0.117, 0.900, 1.850)`
  - `+0x40`: `uint32[2] flags` = `(1, 4)`
- The corresponding `fragTypeGroup` (`G[1] Glass`) sets `flags0 = 0x00800002` (`bit 1 = GLASS`).

### 5.2 Vehicle Glass Windows (`CVehicleGlassWindowData` `"HWGV"` / `"CWGV"`, `hdr + 0xF0`)

Verified on `zion2_mid` (6 windows, `0xDF0` B) and `supervolito` (10 windows, `0x21A0` B):

1. **`HWGV` Header (`+0x00`)**:
   - `+0x00`: `char[4] magic = "HWGV"` (`0x56475748`)
   - `+0x04`: `uint16 win_header_size` (`0x70`)
   - `+0x06`: `uint16 num_windows` (`6` on `zion2_mid`, `10` on `supervolito`)
   - `+0x08`: `uint32 total_size` (`0x0DF0` on `zion2_mid`)
   - `+0x0C`: `num_windows` directory entries of `{uint32 component_id, uint32 rel_offset}` where `component_id` indexes **`fragTypeChild[]`** (which links via `owner_group` → `fragTypeGroup` → `crBoneData`!).
2. **Per-Window `CVehicleGlassWindow` (`vo + rel_offset`, `0x70` B header + compressed shattermap)**:
   - `+0x00..+0x3F`: **Hypothesis:** `Mat34V projection_matrix` (projects 3D local vertex positions onto the 2D shattermap grid)
   - `+0x40`: `char[4] magic = "CWGV"` (`0x56475743`; `16/16` windows across both vehicles)
   - `+0x44`: `uint16 component_id` (equals the directory entry on `16/16`), `+0x46`: `uint16 geom_index` (geometry index in `commonDrawable`, e.g. `11` on `zion2_mid`, `4` on `supervolito`)
   - `+0x48`: `uint16 rows`, `+0x4A`: `uint16 cols` (shattermap grid dimensions, e.g. `61×37` for `zion2_mid` `windscreen`)
   - `+0x4C`: `uint32 data_size` (shattermap payload after `+0x70`; `rel_offset + 0x70 + data_size` stays within the next window / `total_size` on `16/16`)
   - **Hypothesis:** `+0x58`: `float32 z_min`, `+0x5C`: `float32 z_max`, `+0x64`: `float32 scale`

---

## 6. Verified Case Studies

### 6.1 Summary Metrics Across 5 Diverse `.yft` Assets

| Archive & Offset | Asset Name | Class | Bones (`inv_bind_err`) | Groups (JOAAT) | Children (Comp Match) | LOD0 Mesh (`oob` / `aabb_err`) | Glass / VGW |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `levels.rpf @ 0x10D84D6000` | `zion2_mid` | Vehicle (Coupe) | `378` (`1.38e-06`) | `53` (`53/53`) | `54` (`54/54`) | `38g, 87,951v, 92,244t` (`0` / `0.00004m`) | `6` `HWGV` |
| `levels.rpf @ 0x1160AB9000` | `supervolito` | Vehicle (Heli) | `225` (`1.24e-06`) | `65` (`65/65`) | `87` (`78/87` by ptr, `41` index-aligned) | `5g, 5,099v, 3,454t` (`0` / `0.00009m`) | `10` `HWGV` |
| `levels.rpf @ 0x1050119000` | `prop_am_bin_30a` | Destructible Prop | `11` (`4.47e-08`) | `8` (`8/8`) | `26` (`26/26`) | `3g, 4,076v, 6,385t` (`0` / `0.00041m`) | — |
| `levels.rpf @ 0x103995B000` | `prop_am_glass_frag_bk04_apt_1m2_2m95` | Glass Prop | `4` (`0.00e+00`) | `2` (`2/2`) | `6` (`6/6`) | `2g, 92v, 50t` (`0` / `0.00024m`) | `1` Pane (`1.20×2.95m`) |
| `packs.rpf @ 0x0044A3A000` | `char_bipedbounds_male_pantscargo_…` | Biped Bounds | `7` (`0.00e+00`) | `6` (`6/6`) | `28` (`28/28`) | `1g, 25v, 32t` (`0` / `0.00000m`) | — |

### 6.2 `zion2_mid` Vehicle Hierarchy Cross-Reference (`levels.rpf @ 0x10D84D6000`)

Selected chains showing `fragTypeGroup` → `parent` → `crBoneData` → `fragTypeChild` → `phBound` → `HWGV`:

| Group | Parent | Bone Index & Name | Child | Bound Type & Mass | Composite Translation | Window / Role |
| :---: | :---: | :--- | :---: | :--- | :---: | :--- |
| `G[0]` | `-1` | `[0] chassis` | `c0, c1` | `Geometry` (506p / 20p, `1565.4 + 2532.5 kg`) | `(0.00, 0.00, 0.00)` | Root chassis (`37` child groups) |
| `G[3]` | `G[0]` | `[5] bonnet` | `c4` | `Geometry` (32p, `47.3 kg`) | `(0.00, +0.71, +0.54)` | Hood panel |
| `G[4]` | `G[0]` | `[17] boot` | `c5` | `Geometry` (46p, `34.6 kg`) | `(0.00, -1.79, +0.61)` | Trunk → `G[38] plate_r` |
| `G[10]` | `G[0]` | `[54] convertible_roof` | `c11` | `Geometry` (`245.4 kg`) | `(0.00, 0.00, 0.00)` | Roof → `G[40] windscreen_r`, `G[41] roof_cover`, `G[42] softtop_lowlod` |
| `G[11]` | `G[0]` | `[92] door_droop_dside_f` | `c12` | `Box` (`0.1 kg`) | `(-0.90, +0.72, +0.14)` | Driver hinge → `G[43] door_dside_f` (`42.7 kg`) → `G[44] mirror_l`, `G[45] window_lf` (`HWGV win[4]`) |
| `G[12]` | `G[0]` | `[104] door_droop_pside_f` | `c13` | `Box` (`0.1 kg`) | `(+0.90, +0.72, +0.14)` | Pass. hinge → `G[46] door_pside_f` (`42.7 kg`) → `G[47] mirror_r`, `G[48] window_rf` (`HWGV win[5]`) |
| `G[25..32]` | `G[0]` | `brakedisc_*` / `wheel_*` | `c26..c33` | `Disc` (`0.7 kg` / `28.0 kg`) | wheels `x=±0.85` front / `±0.83` rear, discs `±0.83` / `±0.81`; `y=+1.40/-1.37`, `z=-0.05` | All 4 wheels + 4 brake discs (`8/8` `phBoundDisc`) |
| `G[33..35]` | `G[0]` | `window_lr/rr`, `windscreen` | `c34..c36` | `Geometry` (`0.2 / 0.2 / 3.5 kg`) | `(-0.73/+0.73/0.00, …)` | `HWGV win[0..2]` (`24×11`, `24×10`, `61×37`) |
| `G[40]` | `G[10]` | `[61] windscreen_r` | `c41` | `Geometry` (`0.1 kg`) | `(0.00, -1.45, +0.76)` | `HWGV win[3]` (`43×9`) |

---

## 7. CLI Usage ([tools/yft_inspect.py](../tools/yft_inspect.py))

```powershell
# Scan levels.rpf or packs.rpf for .yft resources (vehicles, props, glass, biped bounds)
python -B tools/yft_inspect.py scan d:\Games\GTA6\levels.rpf --sample --sample-mb 2 --limit 12
python -B tools/yft_inspect.py scan d:\Games\GTA6\packs.rpf --sample --sample-mb 4 --limit 5

# Inspect a vehicle, destructible prop, glass prop, or biped bounds .yft
python -B tools/yft_inspect.py inspect d:\Games\GTA6\levels.rpf --offset 0x10D84D6000 --all-groups
python -B tools/yft_inspect.py inspect d:\Games\GTA6\levels.rpf --offset 0x1050119000 --all-groups
python -B tools/yft_inspect.py inspect d:\Games\GTA6\levels.rpf --offset 0x103995B000 --all-groups
python -B tools/yft_inspect.py inspect d:\Games\GTA6\packs.rpf --offset 0x0044A3A000 --all-groups

# Print the raw header / group / child / HWGV / meshlet facts this doc cites
python -B tools/yft_inspect.py verify d:\Games\GTA6\levels.rpf --offset 0x10D84D6000

# Export JSON hierarchy summary + LOD0 drawable .obj + transformed phBoundComposite .obj
python -B tools/yft_inspect.py export d:\Games\GTA6\levels.rpf --offset 0x10D84D6000
```

---

## Verification

All commands are read-only against the game dir (`--game-dir` / `GTA6_DIR` override `D:\Games\GTA6`). Only `export` writes, under `D:\GTA6-work\yft_inspect\...` by default. Re-run on 2026-11-24 with `tools/yft_inspect.py` at this commit.

**Sample set (7 `.yft`).** The scan lines locate the offsets of the two props that are not in §6.1:

```powershell
python -B tools/yft_inspect.py scan D:\Games\GTA6\levels.rpf --offset-mb 66800 --max-mb 32 --filter prop_am_bin_27 --limit 3
python -B tools/yft_inspect.py scan D:\Games\GTA6\levels.rpf --offset-mb 67000 --max-mb 1000 --filter mopbucket --limit 3
```
→ `0x1050105000 prop_am_bin_27a`, `0x107D7A2000 prop_am_mopbucket_01a` (`prop_am_mopbucket_02a` follows at `0x107D7B1000`).

**§6.1 table, §6.2 hierarchy, §5 glass panes / windows, §1.3 bound sharing.** `inspect` prints, per asset:
- segment sizes and chunk/blockMap counts;
- bones, `inv_bind_err` and `group_joaat_match`;
- `composite==child ptrs` and the bound-type histogram;
- LOD0 `geoms/verts/tris/oob/aabb_err`;
- the `HWGV` windows (comp → group → bone, grid, geom, data size);
- every group row (parent, bone index/name, and each child's bound type, poly count, mass and composite translation).

```powershell
python -B tools/yft_inspect.py inspect D:\Games\GTA6\levels.rpf --offset 0x10D84D6000 --all-groups
python -B tools/yft_inspect.py inspect D:\Games\GTA6\levels.rpf --offset 0x1160AB9000 --all-groups
python -B tools/yft_inspect.py inspect D:\Games\GTA6\levels.rpf --offset 0x1050119000 --all-groups
python -B tools/yft_inspect.py inspect D:\Games\GTA6\levels.rpf --offset 0x103995B000 --all-groups
python -B tools/yft_inspect.py inspect D:\Games\GTA6\packs.rpf --offset 0x0044A3A000 --all-groups
```

Key lines observed:

| Asset | `RSC Segments` | `Bound Links` | `Skeleton` |
| :--- | :--- | :--- | :--- |
| `zion2_mid` | `virt=476,640B (chunks=2/bm=2) phys=7,394,496B (chunks=2/bm=2)` | `54/54 {Geometry: 43, Box: 3, Disc: 8}` | `bones=378 inv_bind_err=1.38e-06 53/53` |
| `supervolito` | `virt=812,960B (2/2) phys=324,272B (2/2)` | `41/87 … (in composite by ptr 78/87)`; composite `children=78` | `bones=225 1.24e-06 65/65` |
| `prop_am_bin_30a` | `virt=64,208B (1/1) phys=296,080B (2/2)` | `26/26` (`Geometry 15, Sphere 4, Capsule 3, Box 2, Cylinder 2`) | `bones=11 4.47e-08 8/8` |
| glass prop | `virt=15,264B (1/1) phys=11,504B (1/1)` | `6/6 {Box: 6}`; `pane[0] @ 0xF40 size=1.20m x 2.95m flags=(1, 4)` | `bones=4 0.00e+00 2/2` |
| `char_bipedbounds_…` | `virt=16,608B (1/1) phys=1,040B (1/1)` | `28/28 {TaperedCapsule: 28}` | `bones=7 0.00e+00 6/6` |

For `zion2_mid`, the `HWGV` block (`count=6, total=0xDF0B`) lists 6 windows with grids `24x11, 24x10, 61x37, 43x9, 51x20, 51x17` and `geom=11`. `supervolito` (`count=10, total=0x21A0B`) lists `geom=4`.

**§2 header, §3 groups/children/secondary bounds, §3.1 archetype, §4.1 Type `0x0E` (`TaperedCylinder`), §5.2 CWGV, §1.5 meshlet flags.** `verify` prints:
- raw header fields: the `+0x30` counts, `+0x6C` vs `joaat(bone[0])`, `+0x70`, `+0xB8`, `+0xD0`, `+0xD8`, `+0x100`, and the `+0x90` count vs bones;
- archetype inertia and inverse values;
- per-field histograms for groups and children, plus the group-tree and damaged-swap consistency checks (`sum(end_dam-end_undam)`, `end_all==end_dam`, `comp_idx(+0x4A)==composite slot`, `damaged_swaps(0xFFFF)`);
- the `+0x38` secondary-bound `0x40`-byte stride check (`valid_ptrs`, `bone_hash_matches`, `desc_flags`, `type_flags`, `layer_meta`, bound types);
- the `[t14]` `phBound` Type `0x0E` (`TaperedCylinder`) geometric invariant residuals;
- `HWGV`/`CWGV` consistency;
- the LOD0 `ml_hdr0` histogram.

```powershell
python -B tools/yft_inspect.py verify D:\Games\GTA6\levels.rpf --offset 0x10D84D6000  # zion2_mid
python -B tools/yft_inspect.py verify D:\Games\GTA6\levels.rpf --offset 0x1160AB9000  # supervolito
python -B tools/yft_inspect.py verify D:\Games\GTA6\levels.rpf --offset 0x1050119000  # prop_am_bin_30a
python -B tools/yft_inspect.py verify D:\Games\GTA6\levels.rpf --offset 0x103995B000  # glass prop
python -B tools/yft_inspect.py verify D:\Games\GTA6\levels.rpf --offset 0x1050105000  # prop_am_bin_27a
python -B tools/yft_inspect.py verify D:\Games\GTA6\levels.rpf --offset 0x107D7A2000  # prop_am_mopbucket_01a
python -B tools/yft_inspect.py verify D:\Games\GTA6\packs.rpf --offset 0x0044A3A000   # char_bipedbounds
python -B tools/yft_inspect.py verify D:\Games\GTA6\levels.rpf --offset 0x10CA330000  # bus2_frag_mid
python -B tools/yft_inspect.py verify D:\Games\GTA6\levels.rpf --offset 0x115A1A9000  # dodo
python -B tools/yft_inspect.py verify D:\Games\GTA6\levels.rpf --offset 0x1162101000  # volatus_mid
```

Results, aggregated over the 7 base runs (plus the 3 extra damaged-swap vehicles `bus2_frag_mid`, `dodo`, `volatus_mid` for the 10-asset rows):

| Claim | Per-asset `verify` output | Total |
| :--- | :--- | :--- |
| chunks == blockMap `+0x08` | `chunks==blockMap: True` on each | `7/7` (`10/10`) |
| `+0x30` u16[0] | `1` ×5, `2` on glass prop + `supervolito` + `bus2_frag_mid` + `dodo` + `volatus_mid` | — |
| `+0x6C` == `joaat(bone[0])` | `match=True` on `zion2_mid`, `supervolito`; `False` on 5 others | `2/7` |
| `+0x70` unbroken CG non-zero | glass prop only | `1/7` |
| `+0xD0` gravity | `0.7000 (0x3F333333)` on each | `7/7` |
| `+0xD8` | `(0xFFFF, 0)` ×5; glass `(1, 1)`; `supervolito` `(1, 0)` | — |
| `+0x100` | `378` / `225` (= bones), `20` / `28` (= children), `2049`, `2359327`, `1057606083` | — |
| `+0x90` count == bones | `True` ×6; `zion2_mid` pointer null (`undamaged_mats=0`) | `6/6` |
| archetype `prop_am_bin_27a` | `@0x30F0 type=2 … inertia=(1.639,1.639,0.267) mass=28.000 inv=(0.610,0.610,3.748) inv_mass=0.0357` | — |
| group JOAAT | `53/53, 65/65, 8/8, 2/2, 1/1, 10/10, 6/6` (+ `88, 102, 71`) | `145/145` (`406/406`) |
| `num_child_groups` == #children-by-parent | same per-asset counts | `145/145` (`406/406`) |
| `first_child_group==0xFFFF` iff leaf | same per-asset counts | `145/145` (`406/406`) |
| `G[0].num_child_groups` on `zion2_mid` | `37` | — |
| roots (`parent=-1`) | `1` ×6, `6` on biped bounds | — |
| `end_all == end_dam` | all groups on all 10 verified `.yft`s | `406/406` |
| `sum(end_undam - first)` == composite slots | `54, 78, 26, 6, 20, 29, 28, 151, 114, 99` | `10/10` (`605/605`) |
| `comp_idx(+0x4A) == composite slot` (attached) | `54/54, 78/78, 26/26, 6/6, 20/20, 29/29, 28/28, 151/151, 114/114, 99/99` | `605/605` |
| `damaged_swaps(0xFFFF)` in `[end_undam..end_dam)` & not in composite | `supervolito` `9/9`, `bus2_frag_mid` `12/12`, `dodo` `16/16`, `volatus_mid` `11/11` | `48/48` |
| child `+0x1C` flags | values `0` and `1` only | — |
| vehicle `type_flags` / `include_flags` | `0x07F33E40: 54` + `87`, `0x00000020: 54` + `87` | `141/141` |
| bound types | `TaperedCylinder: 2` on `prop_am_bin_27a`; `ConvexHull: 3` mopbucket, `8` bin_27a; no `BVH` | — |
| secondary bounds (`+0x38`, `0x40` B stride) | `262` zion, `169` supervolito, `7` bin_30a, `4` bin_27a, `40` mopbucket, `306` dodo, `216` volatus — all `valid_ptrs`, `bone_hash_matches`, `0x03E00000`, `0x1000000000` | `1,004/1,004` |
| `phBound` Type `0x0E` (`TaperedCylinder`, `0x90` B) | `7` zion, `18` supervolito, `3` bin_30a, `5` bin_27a (`2` margin>0), `7` mopbucket, `17` dodo, `18` volatus — `tail_zero` `75/75`, `max_err <= 1.38e-7` | `75/75` |
| `CWGV` magic / `+0x44` comp id / data fits | `6/6` + `10/10` each | `16/16` |
| `win_hdr_size` | `0x70` on both vehicles | — |
| LOD0 `ml_hdr0` bit 30 | `34/38` zion, `5/5` supervolito, `0` on the 3+2+2+2+1 prop/glass/biped geoms | — |
| LOD0 `ml_hdr0` bit 31 / `oob` | `38/38, 5/5, 3/3, 2/2, 2/2, 2/2, 1/1`, `oob=0` each | `53/53` |
| `0xC0020022` present | in the `zion2_mid` histogram | — |

**Export** (OBJ/JSON round-trip of the hierarchy; writes outside the repo):

```powershell
python -B tools/yft_inspect.py export D:\Games\GTA6\levels.rpf --offset 0x10D84D6000 --out D:\GTA6-work\T028b\export_zion2_mid
```
→ `38 geoms, 87,951 verts, 92,244 faces, oob=0, aabb_err=0.00004m`; bounds `54 children, 1,489 verts, 2,656 faces, oob=0`.

**Doc scan lines (§7)** run unchanged. They list 12 props (`Scanned 16.00 MiB`) and 5 `char_bipedbounds_*` (`packs.rpf @ 0x0044A3A000` first, `Scanned 12.00 MiB`).

**Offline tests** (no game needed): `python -B -m unittest tests.test_yft_inspect` verifies pointer-based composite mapping, damaged-swap child ranges and `0xFFFF` `composite_bound_index`, `0x40`-byte `+0x38` secondary bounds, and `phBound` Type `0x0E` (`TaperedCylinder`) decoding and frustum mesh generation on a synthetic resource.

---

## Open questions

- `+0x6C` (`origCG.w`) matches the root bone JOAAT only on some vehicles (`zion2_mid`, `supervolito`; off by 1 on `volatus_mid`). On props it is a near-miss or float-like value (`0x7F800000` = +inf on the mopbucket). Is it a float or uninitialized pad there?
- What does `+0x100` mean? It equals bones on vehicles and children on two other samples, and matches neither on the remaining three.
- `supervolito` and `volatus_mid` have `+0xD8 = (1, 0)` with a null `+0x98`.
- `ml_hdr0` bit 31: no `uint32`-index geometry has been observed yet. Bits `24..29` (e.g. `0xE1460001`) are undecoded.
