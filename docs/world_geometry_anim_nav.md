# RAGE 9 World Geometry, Raytracing BVH4, Animation & NavMesh Formats

This specification documents the binary structures of RAGE 9's world geometry, raytracing acceleration structures, animation dictionaries, and navigation meshes, verified directly against unencrypted RPF9-embedded `RSC` and `PSO` payloads in `d:\Games\GTA6`.

All `RSC` payloads use the standard RPF9 framing documented in [rage9_resources_pso.md](rage9_resources_pso.md): a 16-byte zeroed placeholder at a `0x1000` (4 KB) boundary, followed at `+0x10` by one or more zlib (`78 DA`) virtual-segment chunks (`0x50xxxxxx` internal pointers, each consecutive chunk aligned to 16 bytes), and optionally followed by zlib physical-segment chunks (`0x60xxxxxx` GPU pointers).

Inspection tool: [tools/world_inspect.py](../tools/world_inspect.py) (`bvh4`, `anim`, `nav`, `levels`).

---

## 1. Raytracing BVH4 Acceleration Structures (`*_bvh4.rpf`)

Observed across `pack/core_bvh4/core_bvh4.rpf` (8.30 GB), `pack/shared_minigame000_bvh4/shared_minigame000_bvh4.rpf` (62.0 MB), and `pack/story000_bvh4/story000_bvh4.rpf` (5.6 KB).

- **`story000_bvh4.rpf`** contains **4** zlib-compressed manifest XMLs (corrected in T067; the earlier text listed only the second):
  - `@ 0x340`: `CDataFileMgr__ContentChangeSetDef` `story000_environment_bvh` (1 file, `tr_tropics/tr_cal/tr_cal_merged_bvh.rpf`).
  - `@ 0x1000`: `CDataFileMgr__ContentChangeSetDef` `story000_terrain_bvh` (14,426 B with BOM) mounting 59 terrain BVH archives under `$(target)/levels/americas/map/terrain/.../*_bvh.rpf`.
  - `@ 0x12A0`: `CDataFileMgr__ContentDef` (2 includes) and `@ 0x13C0`: `SSetupData` (`deviceName story000_bvh`).
  - Verify: `python -B tools/pack_manifests.py scan pack/story000_bvh4/story000_bvh4.rpf` → `manifests found: 4`. All pack manifests: [pack_manifests.md](pack_manifests.md).
  - It holds **no BLAS data**: 4 entries, all manifests, and 0 nested archives (T068). The 60 BVH archives it registers are not shipped on Xbox; see [bvh_raytracing_packs.md](bvh_raytracing_packs.md).
- **`core_bvh4.rpf`** and **`shared_minigame000_bvh4.rpf`** contain hardware raytracing Bottom-Level Acceleration Structure (BLAS) resources (`rage::rtBvh4Resource`):
  - First 16 MB of `core_bvh4.rpf`: **690** BVH4 resources (691 BLASes, 3,608,802 primitives, 2,050,134 internal nodes).
  - First 16 MB of `shared_minigame000_bvh4.rpf`: **124** BVH4 resources (124 BLASes, 3,929,334 primitives, 2,182,059 internal nodes).

### 1.1 Virtual Segment Header (`208` B for 1 BLAS, `256` B for 2 BLASes)

Verified on `core_bvh4.rpf @ 0x00011000` (1 BLAS, `virt = 0xD0` B) and `@ 0x00FAD000` (2 BLASes, `virt = 0x100` B):

| Offset | Size | Type | Field | Notes / Example (`@ 0x11000`) |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` on disk |
| `0x08` | 8 | `ptr64` | `page_map_ptr` | `0x50000080` (`0x500000B0` for 2 BLASes) |
| `0x10` | 4 | `uint32` | `blas_count` | Usually `1`; `2` observed at `0xFAD000` |
| `0x18` | 8 | `ptr64` | `blas_desc_ptr` | `0x500000A0` → array of `blas_count` 8-byte descriptors `{uint32 phys_size, uint32 flags}` |
| `0x20` | 8 | `ptr64` | `phys_buf_ptr` | `0x60000000` (concatenated BLAS physical buffers) |
| `0x28` | 8 | `ptr64` | `extra_a_ptr` | `0x500000B0` (16-byte block) |
| `0x30` | 8 | `ptr64` | `extra_b_ptr` | `0x500000C0` (16-byte block) |
| `0x38` | 8 | `ptr64` | `obb_basis_ptr` | `0x50000050` → `blas_count` × 48-byte (`3 × vec4`) orthonormal 3×3 rotation matrices |
| `0x40` | 8 | `uint64` | `asset_hash64` | Unique 64-bit asset hash (e.g. `0x444455B3EFEB0486`) |
| `0x50` | `48 * N` | `vec4[3]` | `obb_matrices` | Orthonormal basis rows (e.g. `[0,0,1,0], [0,1,0,0], [-1,0,0,0]`) |
| `desc` | `8 * N` | `struct` | `blas_descs` | `phys_size` (e.g. `0x4B00`, `0x265800`), `flags` (e.g. `0x09000340`) |

### 1.2 Physical Segment (GPU BLAS Layout)

Each BLAS in the physical segment (`0x60000000`) begins with a **256-byte (`0x100`) metadata header** followed at `+0x100` by a **64-byte (`0x40`) BVH4 acceleration structure header**:

| Phys Offset | Size | Type | Field | Verified Values (`core_bvh4.rpf @ 0x11000` / `0x12000` / `0x36000`) |
| :--- | :--- | :--- | :--- | :--- |
| `+0x020` | 8 | `uint64` | `data_end` | `0x4AC0` / `0x265780` / `0x8300` (`phys_size - 0x40` or `- 0x80`) |
| `+0x028` | 8 | `uint64` | `payload_size` | `0x49C0` / `0x265680` / `0x8200` (`always == data_end - 0x100`) |
| `+0x100` | 4 | `uint32` | `magic_flags` | **`0x81020006`** constant across all inspected BLASes |
| `+0x104` | 4 | `uint32` | `primitive_count` | `0x126` (294) / `0x9959` (39,257) / `0x207` (519) |
| `+0x108` | 4 | `uint32` | `geometry_hash` | `0x39820AA9` / `0x6A940D8C` / `0xA49A8D73` |
| `+0x10C` | 4 | `uint32` | `internal_node_count` | `0xB5` (181) / `0x5536` (21,814) / `0x111` (273) (~0.55× `primitive_count`) |
| `+0x110` | 12 | `float[3]` | `aabb_min` | `[0.00, -4.50, -2.56]` / `[-2.55, -4.34, -0.71]` / `[-4.46, -1.71, -1.88]` |
| `+0x11C` | 12 | `float[3]` | `aabb_max` | `[3.46, +4.50, +2.56]` / `[+2.55, +4.34, +0.71]` / `[+4.54, +1.12, +2.34]` |
| `+0x128` | 4 | `uint32` | `leaf_section_offset` | `0x3000` / `0x164F00` / `0x4900` (relative to `+0x100`, 64 B aligned) |
| `+0x130` | 4 | `uint32` | `prim_table_span` | `0x92C` / `0x4CABC` / `0x1034` (`≈ 8 * primitive_count - 4`) |
| `+0x134` | 4 | `uint32` | `node_data_offset` | `0x280` / `0x10180` / `0x480` |
| `+0x138` | 4 | `int32` | `rel_offset_signed` | `-0x240` / `-0x15440` / `-0x3C0` |
| `+0x13C` | 4 | `uint8[4]` | `quant_exponents` | `8D 8C 8D 80` / `8D 8C 8F 80` / `8C 8E 8D 80` (IEEE-754 float32 exponent quantization) |

---

## 2. Shared RAGE 9 Format: `0DRP` (`PRD0`) Par Resource Dictionary

Observed at the start of `anim.rpf`, `navmeshes.rpf`, and `levels.rpf` (as well as inside the `LRSC` section of RAGE 9 `PSIN` PSO files). `0DRP` is RAGE 9's RSC-serialized binary schema/instance dictionary (`parResourceDictionary`), carrying version `0x7A` (**122**).

| Offset | Size | Type | Field | Example (`anim.rpf @ 0x18000`) |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` |
| `0x08` | 8 | `ptr64` | `page_map_ptr` | `0x50008E70` |
| `0x10` | 4 | `char[4]` | `magic` | **`"0DRP"`** (`0x50524430`) |
| `0x14` | 4 | `uint32` | `version` | **`0x0000007A`** (`122`) |
| `0x20` | 8 | `uint64` | `root_count` | `3` |
| `0x28` | 8 | `ptr64` | `types_table_ptr` | Array of `type_count` 32-byte type schemas `{uint64 type_hash64, uint64 flags, ptr64 fields_ptr, uint32 size, uint32 meta}` |
| `0x30` | 8 | `ptr64` | `enums_table_ptr` | Array of `enum_count` 24-byte enum schemas `{uint64 enum_hash64, ptr64 values_ptr, uint64 count}` |
| `0x38` | 8 | `ptr64` | `instances_ptr` | Array of `inst_count` 16-byte instance blocks `{uint32 type_hash_lo, uint32 byte_size, ptr64 data_ptr}` |
| `0x40` | 8 | `ptr64` | `reloc_ptr` | Relocation / fixup table |
| `0x48` | 8 | `uint16[4]` | `counts` | `(type_count, enum_count, inst_count, extra_count)` e.g. `(55, 19, 24, 9)` |

---

## 3. Animation Dictionaries (`anim.rpf` — `crClipDictionary` / `crAnimation`)

`anim.rpf` (4.41 GB) is partitioned into two regions:
1. **Early archive (`~0%–10%`)**: `0DRP` Par Resource Dictionaries (animation/motion-matching/expression metadata; 315 in first 4 MB).
2. **Main archive (`~15%–100%`)**: **`crClipDictionary` (`.ycd`)** RSC resources (virtual-only, no physical segment). Sampling 24 MB across the archive yields **231** `.ycd` dictionaries (**1,441** `crClip` entries, **925** `crAnimation` objects).

### 3.1 `crClipDictionary` Header (`V+0x00..0x7F`)

Verified on `anim.rpf @ 0x05BF3F000` (`ambient@scenarios@sit@ontable@male_a@average@base@lod`) and `@ 0x0276B1000` (`ambient@iteminteraction@clothing@rh@from_hip@mask`):

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` |
| `0x08` | 8 | `ptr64` | `page_map_ptr` | `0x50xxxxxx` |
| `0x10` | 40 | `byte[40]` | `reserved` | Zeroed |
| `0x38` | 8 | `ptr64` | `name_ptr` | `atString` ASCII dictionary path |
| `0x40` | 4 | `uint16[2]` | `name_len, name_cap` | Length and capacity of dictionary name |
| `0x48` | 8 | `ptr64` | `clips_buckets_ptr` | `atMap` bucket pointer array (`uint64[bucket_count]`) |
| `0x50` | 2 | `uint16` | `clips_bucket_count` | Hash bucket count (e.g. `11`) |
| `0x58` | 2 | `uint16` | `clips_count` | Number of `crClip` entries in map |
| `0x68` | 4 | `uint32` | `dict_hash` | Dictionary hash |
| `0x70` | 8 | `ptr64` | `anim_dicts_ptr` | `atArray<crAnimDictionary*>` pointer |
| `0x78` | 4 | `uint16[2]` | `anim_dicts_cnt, cap` | Number of embedded `crAnimDictionary` containers |

Each `atMap` bucket links 24-byte nodes `{uint64 key_hash, ptr64 obj_ptr, ptr64 next_ptr}`.

### 3.2 `crClip` (`0x90` B) & `crAnimation` (`0x70` B)

- **`crClip`** (pointed to by `clips_buckets_ptr` nodes):
  - `+0x10`: `uint32 clip_type` (`1` = `crClipAnimation` / `crClipAnimations`)
  - `+0x18`: `ptr64 parent_dict_ptr` (`0x50000000`)
  - `+0x28`: `ptr64 clip_name_ptr` + `+0x30`: `uint16 len, cap` (e.g. `pack:/equip.clip`, `pack:/base.clip`)
  - `+0x38`: `uint32 clip_hash`
  - `+0x40`: `ptr64 tags_ptr` (`crTags`), `+0x48`: `ptr64 properties_ptr` (`crProperties`)
  - `+0x58`: `uint64 clip_key` (matches `atMap` bucket key)
  - `+0x68`: `ptr64 anim_refs_ptr`, `+0x70`: `uint16 count, cap`
  - `+0x78`: **`float32 duration`** (seconds, e.g. `1.567s`, `4.000s`, `4.467s`)

- **`crAnimation`** (stored inside each `crAnimDictionary`'s `atMap` at `+0x48`):
  - `+0x10`: `uint32 ref_count`, `+0x18`: `ptr64 parent_anim_dict_ptr`
  - `+0x20`: `uint16 flags` (`0x0150`), `+0x24`: `uint16 num_frames_or_chunk_shift`, `+0x26`: `uint16 frames_per_chunk` (`15`)
  - `+0x28`: **`float32 duration`** (seconds, e.g. `3.167s`, `39.800s`)
  - `+0x2C`: `uint32 signature` (bone/DOF signature hash)
  - `+0x30`: `ptr64 name_ptr` (null-terminated ASCII, e.g. `pack:/biped_q5@biped@0@30_0.anim`)
  - `+0x48`: `uint32 block_data_size` (bytes of compressed animation stream)
  - `+0x50`: `ptr64 blocks_ptr`, `+0x58`: `uint16 block_count, cap` (`atArray<crBlockStream*>`)
  - `+0x60`: `ptr64 tracks_ptr`, `+0x68`: **`uint16 track_count, cap`** (e.g. `6`, `38`, `129`, `173`; 12-byte track/bone descriptors `{uint32 bone_id, uint32 track_hash, uint32 track_type}`)

---

## 4. Navigation Meshes (`navmeshes.rpf` — `CNavMesh`)

`navmeshes.rpf` (6.71 GB) contains `0DRP` navmesh metadata in the first ~10% and **`CNavMesh`** tiles across the remaining ~90% (virtual-only, often spanning multiple 128 KB zlib chunks). Sampling 24 MB yields **150** `0DRP` entries and **168** `CNavMesh` tiles (**572,806** vertices, **512,475** polygons).

### 4.1 `CNavMesh` Header (`V+0x00..0xEF`, 240 bytes)

Verified on `navmeshes.rpf @ 0x03C08F000` (`idx = 0x254C3`) and `@ 0x03C097000` (`idx = 0x256C3`):

| Offset | Size | Type | Field | Verified Example (`@ 0x3C097000`) |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` |
| `0x08` | 8 | `ptr64` | `page_map_ptr` | `0x5003BFA0` |
| `0x10` | 4 | `uint32` | `flags` | `0x03`, `0x09`, `0x0B` (`bit0`: compressed verts, `bit1`: portals/special links, `bit3`: world tile) |
| `0x14` | 4 | `uint32` | `version` | **`0x00010015`** (`1.21`) |
| `0x20` | 64 | `Mat34V` | `transform` | Identity 4×4 matrix for static world tiles |
| `0x60` | 12 | `float[3]` | `aabb_extents` | **`[128.0, 128.0, z_extent]`** (128 m × 128 m tile footprint) |
| `0x70` | 8 | `ptr64` | `compressed_verts_ptr` | `CSplitArray` of quantized 6-byte `(u16 x, u16 y, u16 z)` vertices |
| `0x78` | 8 | `ptr64` | `uncompressed_verts_ptr` | `0` when compressed |
| `0x80` | 8 | `ptr64` | `vertex_indices_ptr` | `CSplitArray` of `uint16` polygon vertex indices |
| `0x88` | 8 | `ptr64` | `adj_polys_ptr` | `CSplitArray` of `TAdjPoly` adjacency entries |
| `0x90` | 4 | `uint32` | `adj_poly_count` | `0x203F` (`8,255`) |
| `0x98` | 8 | `ptr64` | `polys_ptr` | `CSplitArray` of `TNavMeshPoly` polygon records |
| `0xA0` | 8 | `ptr64` | `sector_tree_ptr` | `CNavMeshQuadTree` root node (world AABB + 4 child pointers) |
| `0xA8` | 8 | `ptr64` | `portals_ptr` | `CNavMeshPortal` array (when `flags & 2`) |
| `0xB0` | 8 | `ptr64` | `special_links_ptr` | `CSpecialLinkInfo` array (when `flags & 2`) |
| `0xC0` | 4 | `uint32` | `num_vertices` | `0x08E9` (`2,281`) |
| `0xC4` | 4 | `uint32` | `num_polys` | `0x07ED` (`2,029`) |
| `0xC8` | 4 | `uint32` | `navmesh_index` | `0x0256C3` (`153,283`) |
| `0xCC` | 4 | `uint32` | `total_memory_size` | `0x37BA4` (`228,260` B) |
| `0xD4` | 4 | `uint32` | `num_portals` | `0x130` (`304`) |
| `0xD8` | 4 | `uint32` | `num_special_links` | `0x149` (`329`) |
| `0xE8` | 4 | `uint32` | `build_id` | `0x09090516` |

### 4.2 Exact World Grid Formula & Sub-Structures

Unlike GTA V's 150 m grid, RAGE 9 uses a **512 × 512 grid of 128 m × 128 m tiles** covering `[-32768 m, +32768 m]` in X and Y:

```text
grid_x      = navmesh_index & 0x1FF
grid_y      = (navmesh_index >> 9) & 0x1FF
world_min_x = (grid_x - 256) * 128.0
world_min_y = (grid_y - 256) * 128.0
```

Verified directly against `CNavMeshQuadTree` (`+0x00 = vec3 aabb_min`, `+0x10 = vec3 aabb_max`, `+0x20 = int16[4] quantized_xy`, `+0x34..+0x4C = child_ptrs[4]`):
- `idx = 0x254C3` → `grid = (195, 298)` → `world_min = (-7808.0, 5376.0)`, matching `tree.aabb = (-7808.0, 5376.0, 0.35)..(-7680.0, 5504.0, 0.35)`.
- `idx = 0x256C3` → `grid = (195, 299)` → `world_min = (-7808.0, 5504.0)`, matching `tree.aabb = (-7808.0, 5504.0, 0.35)..(-7680.0, 5632.0, 2.35)`.

Each **`CSplitArray`** (`0x30` B) has `{+0x08: uint32 total_count, +0x10: ptr64 chunks_ptr, +0x18: ptr64 chunk_counts_ptr, +0x20: uint32 chunk_count}`.

---

## 5. Level Resources (`levels.rpf` — Drawables, Bounds & Map PSOs)

`levels.rpf` (70.92 GB) packs map PSOs, `0DRP` streaming/map dictionaries, drawables (`.ydr` / `.ydd`), fragment types (`.yft`), and collision bounds (`.ybn`). Sampling 64 MB across 8 targeted offsets yields **6** Map PSOs, **14** `0DRP`, **66** `.ydr`, **12** `.ydd`, and **96** `.ybn` resources.

### 5.1 Map PSO (`PSIN` / `LSCH` / `LENM` / `LSNS` / `LGID` / `LRSC` / `CHKS`)

Found near the beginning of `levels.rpf` (e.g. `@ 0x1D000`–`0x22000`, direct `0x1000`-aligned `78 DA` streams without the 16-byte RSC zero prefix). Uses the big-endian 8-byte section framing documented in [rage9_resources_pso.md](rage9_resources_pso.md). Notably, the **`LRSC`** section (88 B) begins with `"0DRP"` + version `0x7A` (`122`), confirming that standalone `0DRP` RSC resources are the resource-serialized counterpart of `PSO` metadata.

### 5.2 `rmcDrawable` (`.ydr`) & `pgDictionary<rmcDrawable>` (`.ydd`)

Verified on `levels.rpf @ 0x01C5F17000` (`ap_04_bridge_05_detail.#dr`) and `.ydd @ 0x038C0D7000` (`6` drawables: `sb_44_hottub_water_01_lod.#dr`, `sb_44_pool_water_05_lod.#dr`, ...):

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` |
| `0x08` | 8 | `ptr64` | `page_map_ptr` | `0x50xxxxxx` |
| `0x10` | 8 | `ptr64` | `shader_group_ptr` | `grmShaderGroup*` (`0x50001D70`) |
| `0x18` | 8 | `ptr64` | `skeleton_ptr` | `crSkeletonData*` (`0` for static props) |
| `0x20` | 16 | `vec4` | `bounding_sphere` | `(cx, cy, cz, radius)` e.g. `(0.24, 0.27, 0.02, 10.98)` |
| `0x30` | 16 | `vec4` | `aabb_min` | `(-7.83, -7.12, -0.91)` |
| `0x40` | 16 | `vec4` | `aabb_max` | `(+8.32, +7.65, +0.95)` |
| `0x50` | 32 | `ptr64[4]` | `lod_ptrs[4]` | `rmcLod*` → `{ptr64 models_ptr, uint16 count, uint16 cap}` → `grmModel` (`+0x08`: `geoms_ptr, cnt, cap`) → `grmGeometry` (`+0x58: index_count`, `+0x60: vertex_count`, `+0x68: 0x60xxxxxx GPU buffer`) |
| `0x70` | 16 | `float[4]` | `lod_dist_thresh[4]` | Unused LODs set to `9998.0f` |
| `0x80` | 4 | `uint32` | `lod_bucket_mask` | Render bucket bitmask (e.g. `0x0000FF04`) |
| `0xA8` | 8 | `ptr64` | `name_ptr` | Null-terminated ASCII drawable name (`*.#dr`) |

**`.ydd` (`pgDictionary<rmcDrawable>`)** reuses the exact 64-byte `pgDictionary` header from `.ytd` (`+0x20: hashes_ptr, count, cap`; `+0x30: drawables_ptr, count, cap`), where each entry points to an inline `rmcDrawable` struct and GPU vertex/index buffers follow in the `78 DA` physical segment.

### 5.3 Physics Bounds (`phBoundComposite` / `phBoundBVH` — `.ybn`)

Verified on `levels.rpf @ 0x08DD9E4000` (`virt = 280,000` B, 2 `phBoundBVH` children totaling 4,898 vertices and 8,822 polygons):

- **`phBoundComposite`** (`+0x10: uint8 bound_type = 0x06`, `+0x11: uint8 flags = 0x01`):
  - `+0x14`: `float32 radius_around_centroid` (`70.21` m)
  - `+0x20`: `vec4 box_max` (`w = margin = 0.005`)
  - `+0x30`: `vec4 box_min`
  - `+0x40`: `vec4 bounding_box_center`
  - `+0x50`: `vec4 centroid_offset`
  - `+0x60`: `vec4 volume_distribution`
  - `+0x70`: `ptr64 child_bounds_ptr` (`phBound*[num_children]`)
  - `+0x78` / `+0x80`: `ptr64 current_matrices_ptr` / `last_matrices_ptr` (`Mat34V[num_children]`)
  - `+0x88`: `ptr64 child_bboxes_ptr`
  - `+0x98`: `uint16 num_children, max_children`

- **`phBoundBVH`** child (`+0x10: uint8 bound_type = 0x05`):
  - `+0x14..+0x6F`: Same `phBound` base fields (radius, `box_max`, `box_min`, center, centroid, volume)
  - `+0x84`: `uint32 vertex_count`, `+0x88`: `ptr64 polys_ptr`
  - `+0x90`: `vec4 quantum` (quantization step), `+0xA0`: `vec4 quantum_offset` (quantization origin)
  - `+0xB0`: `ptr64 compressed_vertices_ptr`
  - `+0xD0`: `uint32 vertex_count`, `+0xD4`: `uint32 poly_count`
  - `+0xF0`: `ptr64 bvh_ptr` (`phOptimizedBvh*`)

---

## 6. CLI Usage (`tools/world_inspect.py`)

```powershell
# Raytracing BVH4 BLAS & terrain XML changesets
python tools/world_inspect.py bvh4 d:\Games\GTA6\pack\core_bvh4\core_bvh4.rpf --max-mb 16 --limit 10
python tools/world_inspect.py bvh4 d:\Games\GTA6\pack\shared_minigame000_bvh4\shared_minigame000_bvh4.rpf --max-mb 16
python tools/world_inspect.py bvh4 d:\Games\GTA6\pack\story000_bvh4\story000_bvh4.rpf --max-mb 1

# Animation 0DRP & crClipDictionary / crAnimation
python tools/world_inspect.py anim d:\Games\GTA6\anim.rpf --sample --sample-mb 4 --limit 10

# NavMesh 0DRP & CNavMesh tiles
python tools/world_inspect.py nav d:\Games\GTA6\navmeshes.rpf --sample --sample-mb 4 --limit 10

# Levels: Map PSOs, 0DRP, rmcDrawable (.ydr/.ydd), phBoundComposite (.ybn)
python tools/world_inspect.py levels d:\Games\GTA6\levels.rpf --sample --sample-mb 8 --limit 8
```
