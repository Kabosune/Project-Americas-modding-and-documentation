# RAGE 9 3D Geometry, Physics Bounds & Raytracing BVH4 Binary Specification

This specification documents the exact binary layouts of RAGE 9 renderable drawables (`.ydr` / `.ydd`), physics collision bounds (`.ybn`), and AMD RDNA2 / Xbox Scarlett raytracing BVH4 BLAS resources (`*_bvh4.rpf`), verified directly against unencrypted RPF9-embedded `RSC` payloads in `d:\Games\GTA6`.

Companion CLI tool: [tools/mesh_export.py](../tools/mesh_export.py) (`ydr`, `ybn`, `bvh4`, `scan`).

---

## 1. Renderable Geometry: `rmcDrawable` (`.ydr`) & `pgDictionary<rmcDrawable>` (`.ydd`)

RAGE 9 replaces traditional interleaved vertex/index buffers with **Structure-of-Arrays (SoA) quantized vertex buffers** and **mesh-shader (`ms_6_6`) meshlet index buffers** in the physical (`0x60xxxxxx`) segment.

### 1.1 Virtual Segment Hierarchy (`0x50xxxxxx`)

Verified on `levels.rpf @ 0x01C5F17000` (`ap_04_bridge_05_detail.#dr`, `virt = 9,072 B`, `phys = 91,488 B`), `@ 0x01C6047000` (`ap_04_bridge_07.#dr`, 13 geometries, 668 meshlets, 70,116 verts, 74,744 tris), and `.ydd @ 0x038C0D7000` (6 water drawables):

- **`pgDictionary<rmcDrawable>` (`.ydd`, `0x40` B)**:
  - `+0x00`: `uint64 vtable = 0`, `+0x08`: `ptr64 page_map_ptr`
  - `+0x20`: `ptr64 hashes_ptr`, `+0x28`: `uint16 count, cap`
  - `+0x30`: `ptr64 drawables_ptr` (`rmcDrawable*[count]`), `+0x38`: `uint16 count, cap`
- **`rmcDrawable` (`0xB0` B)**:
  - `+0x10`: `ptr64 shader_group_ptr` (`grmShaderGroup*`)
  - `+0x18`: `ptr64 skeleton_ptr` (`crSkeletonData*`, `0` for static props)
  - `+0x20`: `vec4 bounding_sphere` `(cx, cy, cz, radius)`
  - `+0x30`: `vec4 aabb_min`, `+0x40`: `vec4 aabb_max`
  - `+0x50`: `ptr64[4] lod_ptrs` (`rmcLod*`, 4 LOD levels)
  - `+0x70`: `float[4] lod_dist_thresh` (`9998.0f` when unused)
  - `+0x80`: `uint32 lod_bucket_mask`
  - `+0xA8`: `ptr64 name_ptr` (null-terminated ASCII `*.#dr`)
- **`rmcLod` (`0x10` B)**:
  - `+0x00`: `ptr64 models_ptr` (`grmModel*[count]`), `+0x08`: `uint16 count, cap`
- **`grmModel` (`0x38` B)**:
  - `+0x08`: `ptr64 geoms_ptr` (`grmGeometry*[count]`), `+0x10`: `uint16 count, cap`
  - `+0x18`: `ptr64 aabbs_ptr` (`vec4[2]` min/max pairs: index `0` = model total AABB, `1..count` = per-geometry AABBs when `count > 1`)
  - `+0x20`: `ptr64 shader_indices_ptr` (`uint16[count]` mapping each `grmGeometry` to `grmShaderGroup`)
- **`grmGeometry` (`0xA0` B)**:

| Offset | Size | Type | Field | Example (`ap_04_bridge_05_detail.#dr`, `Geom[0] @ 0x1B90`) |
| :--- | :--- | :--- | :--- | :--- |
| `+0x08` | 8 | `ptr64` | `vb_self_ptr` | `0x50001BE0` (points to inline `grcBuffer` at `this + 0x50`) |
| `+0x40` | 8 | `ptr64` | `meshlet_info_ptr` | `0x50001F50` → `{+0x00: ptr64 ib_grcBuffer_ptr, +0x08: u16 meshlet_count, +0x0A: u16 prim_count, ...}` |
| `+0x50` | 48 | `grcBuffer` | `vertex_buffer` | Inline GPU buffer descriptor (same layout as `grcTexture`): |
| `+0x58` | 4 | `uint32` | `vb_element_count` | `0x18D4` (6,356) — `vb_bytes = vb_element_count * vb_bpe` (`25,424` B) |
| `+0x5C` | 2 | `uint16` | `vb_bytes_per_elem` | `4` |
| `+0x5E` | 2 | `uint16` | `vb_align_shift` | `9` |
| `+0x60` | 4 | `uint32` | `vb_resource_flags` | `0x00001601` |
| `+0x68` | 8 | `ptr64` | `vb_phys_ptr` | `0x600074F0` (physical SoA vertex buffer) |

The meshlet/index `grcBuffer` pointed to by `meshlet_info_ptr + 0x00` uses the same `grcBuffer` layout (`+0x08: u32 elem_cnt`, `+0x0C: u16 bpe = 4`, `+0x18: ptr64 ib_phys_ptr`).

### 1.2 Physical SoA Vertex Buffer (`vb_phys_ptr`, `0x60xxxxxx`)

Every `grmGeometry` vertex buffer begins with an **88-byte (`0x58`) stream descriptor table** of **22 `uint32` entries** (one per semantic slot):

```text
stream_rel_offset = desc >> 7     # Byte offset from vb_phys_ptr
stream_format     = desc & 0x7F   # Format & stride code (0 = absent)
```

Observed semantic slots and format codes across `levels.rpf`:

| Slot | Semantic | Format Code | Stride | Encoding |
| :--- | :--- | :--- | :--- | :--- |
| `0` | `POSITION` | `0x42` | 8 B | Quantized 64-bit `(24, 24, 16)` + header at `vb + 0x60..0x7F` |
| `0` | `POSITION` | `0x63` | 12 B | Uncompressed `float32[3]` `(x, y, z)` (stream begins at `vb + 0x60`) |
| `1` | `COLOR0` | `0x26` | 4 B | `R8G8B8A8_UNORM` |
| `2` | `NORMAL` | `0x21` | 4 B | Packed 32-bit TBN / smallest-three `2+10+10+10` quaternion |
| `2` | `NORMAL` | `0x63` | 12 B | Uncompressed `float32[3]` `(nx, ny, nz)` |
| `3` | `TEXCOORD0` | `0x42` / `0x28` | 8 B / 4 B | `float32[2]` (`0x42`) or IEEE `float16[2]` (`0x28`) |
| `4` | `TEXCOORD1` | `0x42` / `0x28` | 8 B / 4 B | `float32[2]` (`0x42`) or IEEE `float16[2]` (`0x28`) |
| `11` | `TANGENT` | `0x27` | 4 B | Packed 32-bit tangent |
| `12` | `COLOR1` | `0x26` | 4 B | `R8G8B8A8_UNORM` |
| `14` | `TEXCOORD2` | `0x42` / `0x28` | 8 B / 4 B | Secondary / lightmap UV (`float32[2]` or `float16[2]`) |

#### Quantized 64-bit Position (`0x42`) Decompression & Axis Swizzle

When `slot[0]` has format `0x42`, bytes `vb + 0x60..0x7F` hold the quantization origin, axis selector, and scale (and the position stream begins at `vb + 0x80`):

| VB Offset | Size | Type | Field |
| :--- | :--- | :--- | :--- |
| `+0x60` | 12 | `float[3]` | `origin` `(ox, oy, oz)` (permuted to match `axis`) |
| `+0x6C` | 4 | `uint32` | `short_axis` (`0` = X is 16-bit, `1` = Y is 16-bit, `2` = Z is 16-bit) |
| `+0x70` | 12 | `float[3]` | `scale` `(sx, sy, sz)` (`extent / (2^24 - 1)` for 24-bit axes, `extent / 65535` for 16-bit axis) |
| `+0x7C` | 4 | `float32` | Constant `4.0f` |

For each `uint64 q` in the position stream:
```python
u = ox + (q & 0xFFFFFF) * sx
v = oy + ((q >> 24) & 0xFFFFFF) * sy
w = oz + ((q >> 48) & 0xFFFF) * sz

# Permute (u, v, w) -> (x, y, z) by short_axis:
#   short_axis == 0 -> (w, v, u)
#   short_axis == 1 -> (v, w, u)
#   short_axis == 2 -> (u, v, w)
```

### 1.3 Physical Meshlet / Index Buffer (`ib_phys_ptr`, `0x60xxxxxx`)

| IB Offset | Size | Type | Field | Example (`Geom[2] @ 0x15EB0`, `0x6B0` B) |
| :--- | :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `uint32` | `header0` | `0x80000003`: `meshlet_count = header0 & 0xFFFFFF` (`3`), `flags = header0 >> 24` (`0x80` = `uint16` global vertex indices; otherwise `uint32`) |
| `+0x04` | 4 | `uint32` | `total_prims` | `0x010E` (`270` triangles) |
| `+0x08` | 4 | `uint32` | `total_vert_indices` | `0x011C` (`284` unique meshlet-local vertex references) |
| `+0x0C` | `16 * M` | `MeshletDesc[M]` | `meshlets` | Per-meshlet 16-byte descriptor: `+0x04: uint16 vert_offset`, `+0x06: uint16 prim_offset` (`prim_count[m] = prim_offset[m+1] - prim_offset[m]`) |
| `+0x0C + 16*M` | `4 * P` | `uint32[P]` | `packed_prims` | 3 × 7-bit meshlet-local triangle indices: `l0 = p & 0x7F`, `l1 = (p >> 7) & 0x7F`, `l2 = (p >> 14) & 0x7F` |
| `+0x0C + 16*M + 4*P` | `2 * V` (or `4 * V`) | `uint16[V]` | `global_vert_indices` | Global vertex indices: `g_k = global_vert_indices[meshlet.vert_offset + l_k]` |

### 1.4 Verified `.ydr` / `.ydd` Export Metrics

| Archive Offset | Asset | Format / Axes | Geoms | Meshlets | Verts | Faces | OOB | Max AABB Error |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `0x01C5F17000` | `ap_04_bridge_05_detail.#dr` | `0x42` (`axis=2`) | 3 | 27 | 2,824 | 3,030 | 0 | **0.00021 m** |
| `0x01C5F25000` | `ap_04_bridge_06.#dr` | `0x42` (`axis=0,2`) | 13 | — | 74,566 | 80,974 | 0 | **0.00028 m** |
| `0x01C6047000` | `ap_04_bridge_07.#dr` | `0x42` (`axis=0,1,2`) | 13 | 668 | 70,116 | 74,744 | 0 | **0.00028 m** |
| `0x038C0D7000` | `.ydd` (6 water drawables) | `0x63` (`float32` + `vn`) | 6×1 | 6×1 | 229 | 241 | 0 | **0.00009–0.00020 m** |

---

## 2. Physics Collision Bounds: `phBoundComposite` / `phBoundBVH` (`.ybn`)

Verified across 50 `phBoundComposite` resources (116 `phBoundBVH` children, 280,069 polygons, 0 out-of-bounds vertex indices) in `levels.rpf`, including `@ 0x08DD9E4000` (`virt = 280,000 B`, 2 children, 4,898 verts, 8,822 triangles). `.ybn` resources are virtual-only (`phys = 0`).

### 2.1 `phBoundComposite` (`+0x10 = 0x06`)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x10` | 1 | `uint8` | `bound_type` | `0x06` (`phBoundComposite`) |
| `+0x14` | 4 | `float32` | `radius_around_centroid` | `70.21 m` (`@ 0x08DD9E4000`) |
| `+0x20` | 16 | `vec4` | `box_max` | `w = margin` (`0.005 m`) |
| `+0x30` | 16 | `vec4` | `box_min` | |
| `+0x70` | 8 | `ptr64` | `child_bounds_ptr` | `phBound*[num_children]` |
| `+0x78` | 8 | `ptr64` | `current_matrices_ptr` | `Mat34V[num_children]` (4 column `vec4`s per child; `col3 = translation`) |
| `+0x80` | 8 | `ptr64` | `last_matrices_ptr` | `Mat34V[num_children]` |
| `+0x88` | 8 | `ptr64` | `child_bboxes_ptr` | Per-child AABBs |
| `+0x98` | 4 | `uint16[2]` | `num_children, max_children` | `2, 2` (`@ 0x08DD9E4000`) |

### 2.2 `phBoundBVH` (`0x150` B, `+0x10 = 0x05`)

> [!NOTE]
> Earlier preliminary notes listed `+0xF0` as `bvh_ptr`. Hex inspection of `levels.rpf @ 0x08DD9E4000` confirms **`+0xF0` is `materials_ptr`** (`uint64[num_materials]` `phMaterialMgr::Id`), **`+0x118` is `poly_material_indices_ptr`** (`uint8[poly_count]`), **`+0x120` is `uint8 num_materials`**, and **`+0x130` is `bvh_ptr` (`phOptimizedBvh*`)**.

| Offset | Size | Type | Field | Example (`@ 0x08DD9E4000`, `Child[0]`) |
| :--- | :--- | :--- | :--- | :--- |
| `+0x10` | 1 | `uint8` | `bound_type` | `0x05` (`phBoundBVH`) |
| `+0x20` | 16 | `vec4` | `box_max` | `(-216.21, 2706.63, 1.75, margin=0.005)` |
| `+0x30` | 16 | `vec4` | `box_min` | `(-288.19, 2680.97, 0.06)` (terrain tiles include `-1.0 m` downward extrusion in `box_min.z`) |
| `+0x84` | 4 | `uint32` | `vertex_count` | `1,702` (`0x06A6`) |
| `+0x88` | 8 | `ptr64` | `polys_ptr` | `0x50027B80` → `phPolygon[poly_count]` (16 B each) |
| `+0x90` | 16 | `vec4` | `quantum` | `(0.0010984, 0.0003916, 0.0000258)` |
| `+0xA0` | 16 | `vec4` | `quantum_offset` | `(-252.1971, 2693.8018, 0.9021)` |
| `+0xB0` | 8 | `ptr64` | `compressed_vertices_ptr` | `0x50040000` → `int16[3]` per vertex: `pos = int16 * quantum + quantum_offset` |
| `+0xD0` | 8 | `uint32[2]` | `vertex_count, poly_count` | `1,702`, `2,834` |
| `+0xF0` | 8 | `ptr64` | `materials_ptr` | `0x500443D0` → `uint64[num_materials]` (`phMaterialMgr::Id`) |
| `+0x118` | 8 | `ptr64` | `poly_material_indices_ptr` | `0x5003F0C0` → `uint8[poly_count]` (index into `materials_ptr`) |
| `+0x120` | 1 | `uint8` | `num_materials` | `16` (`Child[0]`), `42` (`Child[1]`) |
| `+0x130` | 8 | `ptr64` | `bvh_ptr` | `0x50044450` → `phOptimizedBvh` (`0x70` B) |

### 2.3 `phPolygon` (`16` B) & `phOptimizedBvh` (`0x70` B)

- **`phPolygon` (`16` B)**:
  - `+0x00`: `uint32 edge_flags_or_meta`
  - `+0x04..+0x09`: `uint16 v0, v1, v2` (indices into `compressed_vertices_ptr`)
  - `+0x0A..+0x0F`: `uint16 adj0, adj1, adj2` (neighbor polygon indices, `0xFFFF` on boundary edges)
- **`phOptimizedBvh` (`0x70` B)**:
  - `+0x00`: `vec4 aabb_min`, `+0x10`: `vec4 aabb_max`, `+0x20`: `vec4 center`, `+0x30`: `vec4 inv_quantum`, `+0x40`: `vec4 quantum`
  - `+0x50`: `ptr64 nodes_ptr`, `+0x58`: `uint32 node_count`, `+0x5C`: `uint32 node_cap` (`1,939` nodes on `Child[0]`, `4,169` on `Child[1]`)
- **`phOptimizedBvhNode` (`16` B)**:
  - `+0x00..+0x05`: `int16 min[3]`, `+0x06..+0x0B`: `int16 max[3]` (quantized with `quantum`/`center`)
  - `+0x0C`: `uint16 poly_index_or_subtree_size`, `+0x0E`: `uint8 poly_count` (`0` = internal node, `> 0` = leaf), `+0x0F`: `uint8 pad`

**Verified `.ybn` export (`levels.rpf @ 0x08DD9E4000`)**: `4,898` vertices, `8,822` faces, `0` OOB indices, AABB error **`0.00218 m`** (`Child[0]`) and **`0.00221 m`** (`Child[1]`, within `margin = 0.005 m`).

---

## 3. Raytracing BVH4 BLAS (`core_bvh4.rpf` / `shared_minigame000_bvh4.rpf`, `0x81020006`)

> [!IMPORTANT]
> **Key Finding — Pre-Baked Topology Only (No On-Disk Vertex Positions):**
> Exhaustive byte-level inspection of `core_bvh4.rpf` and `shared_minigame000_bvh4.rpf` (including the minimal 2-node BLAS at `core_bvh4.rpf @ 0x03A000`, `phys = 0x300` B, and large 11-stripe BLASes like `@ 0x012000`, `phys = 2.55 MB`) proves that `rage::rtBvh4Resource` stores **pre-baked AMD RDNA2 / Xbox Scarlett BVH4 tree topology and triangle-pair metadata**, NOT self-contained vertex coordinates. Both the internal `box16` node AABBs (`+0x140 .. +0x100+node_off`) and the 48-byte vertex payloads inside every 128 KB triangle-node stripe are **100% zero-filled on disk** (`vertex_slot_nonzero = 0 B` across all verified BLASes) so zlib compresses them ~10:1; at runtime the GPU populates the triangle vertices from the corresponding `.ydr` mesh via `(geom_idx, prim0, prim1)` and executes a bottom-up refit pass using the level table at `+leaf_off`.

### 3.1 Physical BLAS Layout (`0x60000000`)

| Phys Offset | Size | Description |
| :--- | :--- | :--- |
| `+0x000..+0x0FF` | `0x100` B | Metadata header (`+0x20: u64 data_end`, `+0x28: u64 payload_size = data_end - 0x100`) |
| `+0x100..+0x13F` | `0x40` B | BVH4 Header: `magic = 0x81020006`, `+0x104: u32 slot_count` (`prim_span = 8*slot_count - 4`), `+0x108: u32 geom_hash`, `+0x10C: u32 tri_node_count`, `+0x110: float[3] aabb_min`, `+0x11C: float[3] aabb_max`, `+0x128: u32 leaf_off`, `+0x130: u32 prim_span`, `+0x134: u32 node_off`, `+0x138: i32 rel_off`, `+0x13C: uint8[4] quant_exponents` |
| `+0x140 .. +0x100+node_off` | variable | Pre-allocated zeroed buffer for internal AMD RDNA2 `box16` nodes |
| `+0x100+node_off .. +0x100+leaf_off` | `ceil(N/2048) × 0x20000` B | **2048-node (128 KB) triangle-pair stripes** (see §3.2). Only the first `cnt × 11` bytes of each stripe are populated; the remaining `cnt × 53` bytes (vertex slots) are zeroed on disk. |
| `+0x100+leaf_off .. data_end` | variable | **Bottom-up refit level table**: per-level child counts (`u32`, values `2..4`) and 8-byte-scaled node pointers (`low 3 bits = RDNA2 node type`), terminated at `data_end - 4` by `uint32 num_levels` and preceding level offsets relative to `+0x100+leaf_off`. |

### 3.2 Triangle-Pair Metadata Stripe Layout (`11` B/node, `2048` nodes per `0x20000` B stripe)

Each stripe of `cnt = min(remaining_tri_nodes, 2048)` AMD RDNA2 triangle-pair nodes starts at `0x100 + node_off + stripe_idx * 0x20000` as 5 contiguous SoA arrays:

| Array | Size | Element Type | Meaning |
| :--- | :--- | :--- | :--- |
| `geom_idx` | `cnt * 3` B | `uint24` | Sub-geometry index in the source `.ydr` (`0, 1, 2, ...`) |
| `flags` | `cnt * 1` B | `uint8` | Geometry/opacity flags (`0x81` = opaque pair, `0x01` = single/alpha) |
| `prim0` | `cnt * 3` B | `uint24` | First triangle index (`0xFFFFFF` if unused) |
| `prim1` | `cnt * 3` B | `uint24` | Second triangle index in the RDNA2 triangle pair (`0xFFFFFF` if single triangle) |
| `tri_id` | `cnt * 1` B | `uint8` | AMD RDNA2 `triangle_id` / barycentric permutation byte (e.g. `0x94`, `0x09`) |

### 3.3 `quant_exponents` (`+0x13C`, `uint8[4]`) Formula

For each axis `k ∈ {0, 1, 2}` with half-extent `h = (aabb_max[k] - aabb_min[k]) / 2`:

```text
quant_exponents[k] = 0x7F                             if h == 0
                   = 127 + 16 - ceil(log2(h))         otherwise
```

Verified exact on `core_bvh4.rpf @ 0x011000` (`[141, 140, 141]`), `@ 0x012000` (`[141, 140, 143]`), `@ 0x03A000` (`[146, 146, 127]`), and both BLASes of `@ 0xFAD000` (`[141, 141, 142]` and `[141, 143, 148]`, including off-center `Z ∈ [0.8984, 0.9468]`).

---

## 4. CLI Usage (`tools/mesh_export.py`)

```powershell
# Export a quantized rmcDrawable (.ydr) to .obj (validates AABB & meshlets)
python tools/mesh_export.py ydr d:\Games\GTA6\levels.rpf --offset 0x01C5F17000 --out $env:TEMP\bridge_05_detail.obj

# Export all drawables from a pgDictionary<rmcDrawable> (.ydd)
python tools/mesh_export.py ydr d:\Games\GTA6\levels.rpf --offset 0x038C0D7000 --all --out $env:TEMP\ydd_water

# Export a phBoundComposite / phBoundBVH (.ybn) collision mesh to .obj
python tools/mesh_export.py ybn d:\Games\GTA6\levels.rpf --offset 0x08DD9E4000 --out $env:TEMP\collision_tile.obj

# Inspect & validate a raytracing BVH4 BLAS resource (and optionally export its AABB box)
python tools/mesh_export.py bvh4 d:\Games\GTA6\pack\core_bvh4\core_bvh4.rpf --offset 0x00011000 --out $env:TEMP\bvh4_bounds.obj

# Scan an archive window for exportable offsets
python tools/mesh_export.py scan d:\Games\GTA6\levels.rpf --kind ydr --offset-mb 7260 --max-mb 8 --limit 10
```
