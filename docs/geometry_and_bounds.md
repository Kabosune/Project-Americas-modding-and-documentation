# RAGE 9 3D Geometry, Physics Bounds & Raytracing BVH4 Binary Specification

This specification documents the binary layouts of RAGE 9 renderable drawables (`.ydr` / `.ydd`), physics collision bounds (`.ybn`), and AMD RDNA2 / Xbox Scarlett raytracing BVH4 BLAS resources (`*_bvh4.rpf`), verified directly against unencrypted RPF9-embedded `RSC` payloads in `D:\Games\GTA6`.

Companion CLI tool: [tools/mesh_export.py](../tools/mesh_export.py) (`ydr`, `ybn`, `bvh4`, `scan`, `verify`).

> [!NOTE]
> **RSC9 Multi-Page Virtual Segments:** Every `RSC` resource starts with 16 zero bytes followed by one or more 16-byte-aligned zlib streams (`0x78 0xDA`). The page map pointed to by `+0x08` (`page_map_ptr`) stores `uint8 virt_pages` at `+0x08` and `uint8 phys_pages` at `+0x09` (one zlib stream per page). Decoders must read all `virt_pages` streams before starting the physical segment; stopping after the first stream truncates multi-page virtual segments (e.g. `.ybn` resources with `virt > 64 KB`). Verified `pagemap_ok` on `100/100` `.ydr`, `50/50` `.ybn`, and `400/400` BVH4 resources.

---

## 1. Renderable Geometry: `rmcDrawable` (`.ydr`) & `pgDictionary<rmcDrawable>` (`.ydd`)

RAGE 9 replaces traditional interleaved vertex/index buffers with **Structure-of-Arrays (SoA) quantized vertex buffers** and **mesh-shader (`ms_6_6`) meshlet index buffers** in the physical (`0x60xxxxxx`) segment.

### 1.1 Virtual Segment Hierarchy (`0x50xxxxxx`)

Verified on `levels.rpf @ 0x01C5F17000` (`ap_04_bridge_05_detail.#dr`, `virt = 9,072 B`, `phys = 91,488 B`), `@ 0x01C6047000` (`ap_04_bridge_07.#dr`, 13 geometries, 668 meshlets, 70,116 verts, 74,744 tris), `.ydd @ 0x038C0D7000` (6 water drawables, `virt = 24,768 B`, `phys = 9,536 B`), and a 100-resource sweep (`1,157` geometries) at `levels.rpf` `--offset-mb 7260 --max-mb 64`:

- **`pgDictionary<rmcDrawable>` (`.ydd`, `0x40` B)**:
  - `+0x00`: `uint64 vtable = 0`, `+0x08`: `ptr64 page_map_ptr`
  - `+0x20`: `ptr64 hashes_ptr`, `+0x28`: `uint16 count, cap`
  - `+0x30`: `ptr64 drawables_ptr` (`rmcDrawable*[count]`), `+0x38`: `uint16 count, cap`
- **`rmcDrawable` (`0xB0` B)**:
  - `+0x10`: `ptr64 shader_group_ptr` (`grmShaderGroup*`)
  - `+0x18`: `ptr64 skeleton_ptr` (`crSkeletonData*`; `0` in `98/100` drawables in the static-prop sweep)
  - `+0x20`: `vec4 bounding_sphere` `(cx, cy, cz, radius)`
  - `+0x30`: `vec4 aabb_min`, `+0x40`: `vec4 aabb_max` (matches decoded LOD0 vertices within `0.001 m` on `92/100` drawables in the sweep; the remaining `8/100` have wider drawable bounds — see Open questions)
  - `+0x50`: `ptr64[4] lod_ptrs` (`rmcLod*`, 4 LOD levels)
  - `+0x70`: `float[4] lod_dist_thresh` (`9998.0f` when unused; all four `9998.0f` in `99/100` drawables in the sweep)
  - `+0x80`: `uint32 lod_bucket_mask`
  - `+0xA8`: `ptr64 name_ptr` (null-terminated ASCII `*.#dr`)
- **`rmcLod` (`0x10` B)**:
  - `+0x00`: `ptr64 models_ptr` (`grmModel*[count]`), `+0x08`: `uint16 count, cap`
- **`grmModel` (`0x38` B)**:
  - `+0x08`: `ptr64 geoms_ptr` (`grmGeometry*[count]`), `+0x10`: `uint16 count, cap`
  - `+0x18`: `ptr64 aabbs_ptr` (`vec4[2]` min/max pairs: index `0` = model total AABB, verified `< 0.001 m` on `100/100` models; `1..count` = per-geometry AABBs when `count > 1`, verified `< 0.001 m` on `1,157/1,157` geometries, max `0.00028 m`)
  - `+0x20`: `ptr64 shader_indices_ptr` (`uint16[count]` mapping each `grmGeometry` to `grmShaderGroup`)
- **`grmGeometry` (`0xA0` B; adjacent pointer delta is `0xA0` in `1,052/1,057` pairs, larger when crossing a virtual page boundary)**:

| Offset | Size | Type | Field | Example (`ap_04_bridge_05_detail.#dr`, `Geom[0] @ 0x1B90`) |
| :--- | :--- | :--- | :--- | :--- |
| `+0x08` | 8 | `ptr64` | `vb_self_ptr` | `0x50001BE0` — points to vertex `grcBuffer`: normally inline at `this + 0x50` (`1,154/1,157`), or relocated to the start of the next `0x10000`-aligned virtual page (`3/3` out-of-line cases) when an inline buffer would straddle a page boundary. Decoders must follow `+0x08`. |
| `+0x40` | 8 | `ptr64` | `meshlet_info_ptr` | `0x50001F50` → `{+0x00: ptr64 ib_grcBuffer_ptr, +0x08: u16 meshlet_count, +0x0A: u16 prim_count}` (`1,157/1,157` match IB header) |
| `+0x50` | 48 | `grcBuffer` | `vertex_buffer` | Inline GPU buffer descriptor when `+0x08 == this + 0x50` (fields below are at `vb_self_ptr + 0x08..+0x1F`): |
| `+0x58` | 4 | `uint32` | `vb_element_count` | `0x18D4` (`6,356`) — `vb_bytes = vb_element_count * vb_bpe` (`25,424` B; matches computed stream end on `1,157/1,157`) |
| `+0x5C` | 2 | `uint16` | `vb_bytes_per_elem` | `4` (`1,157/1,157`) |
| `+0x5E` | 2 | `uint16` | `vb_align_shift` | `9` (`1,157/1,157`) |
| `+0x60` | 4 | `uint32` | `vb_resource_flags` | `0x00001601` (`1,157/1,157`) |
| `+0x68` | 8 | `ptr64` | `vb_phys_ptr` | `0x600074F0` (physical SoA vertex buffer) |

The meshlet/index `grcBuffer` pointed to by `meshlet_info_ptr + 0x00` uses the same `grcBuffer` layout (`+0x08: u32 elem_cnt`, `+0x0C: u16 bpe = 4` on `1,157/1,157`, `+0x18: ptr64 ib_phys_ptr`), with `ib_bytes = align16(0x0C + 16*M + 4*P + stride*V)` verified on `1,157/1,157` geometries.

### 1.2 Physical SoA Vertex Buffer (`vb_phys_ptr`, `0x60xxxxxx`)

Every `grmGeometry` vertex buffer begins with an **88-byte (`0x58`) stream descriptor table** of **22 `uint32` entries** (one per semantic slot):

```text
stream_rel_offset = desc >> 7     # Byte offset from vb_phys_ptr
stream_format     = desc & 0x7F   # Format & stride code (0 = absent)
```

For standard formats, the element stride is `(stream_format >> 5) * 4` bytes (`0x2x` = 4 B, `0x42` = 8 B, `0x63` = 12 B), and streams are packed contiguously with zero inter-stream gaps (`1,155/1,157` geometries in the 100-YDR sweep; the 2 exceptions contain `slot 8` format `0x0C`, which has a non-4B-multiple stride — see Open questions).

Observed semantic slots and format codes across the verified `levels.rpf` samples:

| Slot | Semantic | Format Code | Stride | Encoding |
| :--- | :--- | :--- | :--- | :--- |
| `0` | `POSITION` | `0x42` | 8 B | Quantized 64-bit `(24, 24, 16)` + header at `vb + 0x60..0x7F`, stream at `vb + 0x80` (`1,157/1,157` in sweep) |
| `0` | `POSITION` | `0x63` | 12 B | Uncompressed `float32[3]` `(x, y, z)`, stream at `vb + 0x60` (`6/6` in water `.ydd`) |
| `1` | `COLOR0` | `0x26` | 4 B | **Hypothesis:** `R8G8B8A8_UNORM` |
| `2` | `NORMAL` | `0x21` | 4 B | **Hypothesis:** Packed 32-bit TBN / smallest-three `2+10+10+10` quaternion |
| `2` | `NORMAL` | `0x63` | 12 B | Uncompressed `float32[3]` `(nx, ny, nz)` (`6/6` in water `.ydd`) |
| `3` | `TEXCOORD0` | `0x42` / `0x28` | 8 B / 4 B | `float32[2]` (`0x42`) or IEEE `float16[2]` (`0x28`) |
| `4` | `TEXCOORD1` | `0x42` / `0x28` | 8 B / 4 B | **Hypothesis:** `float32[2]` (`0x42`) or IEEE `float16[2]` (`0x28`) |
| `11` | `TANGENT` | `0x27` | 4 B | **Hypothesis:** Packed 32-bit tangent |
| `12` | `COLOR1` | `0x26` | 4 B | **Hypothesis:** `R8G8B8A8_UNORM` |
| `14` | `TEXCOORD2` | `0x42` / `0x28` | 8 B / 4 B | **Hypothesis:** Secondary / lightmap UV (`float32[2]` or `float16[2]`) |

Additional rare slots observed in the 100-YDR sweep (semantics unverified): `slot 6` (`0x26`, 2 geoms), `slot 8` (`0x0C`, 2 geoms), `slot 13` (`0x26`, 7 geoms), `slot 15` (`0x28`, 3 geoms), `slot 18` (`0x27`, 4 geoms).

#### Quantized 64-bit Position (`0x42`) Decompression & Axis Swizzle

When `slot[0]` has format `0x42`, bytes `vb + 0x60..0x7F` hold the quantization origin, axis selector, and scale (and the position stream begins at `vb + 0x80`, verified `1,157/1,157`):

| VB Offset | Size | Type | Field |
| :--- | :--- | :--- | :--- |
| `+0x60` | 12 | `float[3]` | `origin` `(ox, oy, oz)` (permuted to match `short_axis`) |
| `+0x6C` | 4 | `uint32` | `short_axis` (`0` = X is 16-bit, `1` = Y is 16-bit, `2` = Z is 16-bit; sweep counts: `163`, `158`, `836`) |
| `+0x70` | 12 | `float[3]` | `scale` `(sx, sy, sz)` (`extent / (2^24 - 1)` for 24-bit axes, `extent / 65535` for 16-bit axis; matches `aabb_max` within `1 mm` on `901/925` own-frame geometries) |
| `+0x7C` | 4 | `float32` | Constant `4.0f` (`1,157/1,157`) |

Each `uint64 q` in the position stream uses the byte layout **`[v bits 0..7][u bits 0..23][v bits 8..23][w bits 0..15]`** (little-endian):

```python
u = ox + ((q >> 8) & 0xFFFFFF) * sx
v = oy + ((q & 0xFF) | (((q >> 32) & 0xFFFF) << 8)) * sy
w = oz + ((q >> 48) & 0xFFFF) * sz

# Permute (u, v, w) -> (x, y, z) by short_axis:
#   short_axis == 0 -> (w, v, u)
#   short_axis == 1 -> (v, w, u)
#   short_axis == 2 -> (u, v, w)
```

In the 100-YDR sweep, `925/1,157` geometries use their own per-geometry AABB as the quantization frame (max AABB error `0.00009 m`), while `232/1,157` share a wider quantization frame (max AABB error `0.00028 m`).

### 1.3 Physical Meshlet / Index Buffer (`ib_phys_ptr`, `0x60xxxxxx`)

| IB Offset | Size | Type | Field | Example (`Geom[2] @ 0x15EB0`, `0x6B0` B) |
| :--- | :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `uint32` | `header0` | `0x80000003`: `meshlet_count = header0 & 0xFFFFFF` (`3`), `flags = header0 >> 24` (`0x80` = `uint16` global vertex indices, observed on `1,157/1,157` YDR + `6/6` YDD; **Hypothesis:** `uint32` otherwise) |
| `+0x04` | 4 | `uint32` | `total_prims` | `0x010E` (`270` triangles) |
| `+0x08` | 4 | `uint32` | `total_vert_indices` | `0x011C` (`284` unique meshlet-local vertex references) |
| `+0x0C` | `16 * M` | `MeshletDesc[M]` | `meshlets` | Per-meshlet 16-byte descriptor: `+0x04: uint16 vert_offset`, `+0x06: uint16 prim_offset` (`prim_count[m] = prim_offset[m+1] - prim_offset[m]`; max `128` verts/meshlet on `1,157/1,157`) |
| `+0x0C + 16*M` | `4 * P` | `uint32[P]` | `packed_prims` | 3 × 7-bit meshlet-local triangle indices: `l0 = p & 0x7F`, `l1 = (p >> 7) & 0x7F`, `l2 = (p >> 14) & 0x7F` (`0` OOB local indices across `1,157/1,157` geoms; bits `21..31` are non-zero on `0x42` geoms — see Open questions) |
| `+0x0C + 16*M + 4*P` | `2 * V` (or `4 * V`) | `uint16[V]` | `global_vert_indices` | Global vertex indices: `g_k = global_vert_indices[meshlet.vert_offset + l_k]` |

### 1.4 Verified `.ydr` / `.ydd` Export Metrics

| Archive Offset | Asset | Format / Axes | Geoms | Meshlets | Verts | Faces | OOB | Max Drawable AABB Error |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `0x01C5F17000` | `ap_04_bridge_05_detail.#dr` | `0x42` (`axis=2`) | 3 | 27 | 2,824 | 3,030 | 0 | **0.00021 m** (per-geom `0.00000 m`) |
| `0x01C5F25000` | `ap_04_bridge_06.#dr` | `0x42` (`axis=0,2`) | 13 | 720 | 74,566 | 80,974 | 0 | **0.00024 m** (per-geom `0.00000 m`) |
| `0x01C6047000` | `ap_04_bridge_07.#dr` | `0x42` (`axis=0,1,2`) | 13 | 668 | 70,116 | 74,744 | 0 | **0.00018 m** (per-geom `0.00000 m`) |
| `0x038C0D7000` | `.ydd` (6 water drawables) | `0x63` (`float32` + `vn`) | 6×1 | 6×1 | 229 | 241 | 0 | **0.00009–0.00020 m** (per-geom `0.00000 m`) |

---

## 2. Physics Collision Bounds: `phBoundComposite` / `phBoundBVH` (`.ybn`)

Verified across `50` `phBoundComposite` resources (`116/116` `phBoundBVH` children, `180,411` vertices, `328,356` polygons, `0` OOB vertex indices, `0` OOB adjacency indices, `0` OOB material indices) in `levels.rpf` (`--offset-mb 36310 --max-mb 128 --limit 50`), including `@ 0x08DD9E4000` (`virt = 280,000 B`, 2 virtual pages, 2 children, 4,898 verts, 8,822 triangles). `.ybn` resources are virtual-only (`phys_pages = 0` on `50/50`).

### 2.1 `phBoundComposite` (`+0x10 = 0x06`)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x10` | 1 | `uint8` | `bound_type` | `0x06` (`phBoundComposite`) |
| `+0x14` | 4 | `float32` | `radius_around_centroid` | `70.2080 m` (`@ 0x08DD9E4000`) |
| `+0x20` | 16 | `vec4` | `box_max` | `w = margin` (`0.005 m`) |
| `+0x30` | 16 | `vec4` | `box_min` | |
| `+0x70` | 8 | `ptr64` | `child_bounds_ptr` | `phBound*[num_children]` |
| `+0x78` | 8 | `ptr64` | `current_matrices_ptr` | `Mat34V[num_children]` (4 column `vec4`s per child; `col3 = translation`; all `116/116` children in the verified window are identity) |
| `+0x80` | 8 | `ptr64` | `last_matrices_ptr` | **Hypothesis:** `Mat34V[num_children]` (not read by `mesh_export.py`) |
| `+0x88` | 8 | `ptr64` | `child_bboxes_ptr` | **Hypothesis:** Per-child AABBs (not read by `mesh_export.py`) |
| `+0x98` | 4 | `uint16[2]` | `num_children, max_children` | `2, 2` (`@ 0x08DD9E4000`) |

### 2.2 `phBoundBVH` (`0x150` B, `+0x10 = 0x05`)

> [!NOTE]
> Earlier preliminary notes listed `+0xF0` as `bvh_ptr`. Verification on `levels.rpf @ 0x08DD9E4000` and the 50-YBN sweep confirms **`+0xF0` is `materials_ptr`** (`uint64[num_materials]` `phMaterialMgr::Id`), **`+0x118` is `poly_material_indices_ptr`** (`uint8[poly_count]`), **`+0x120` is `uint8 num_materials`**, and **`+0x130` is `bvh_ptr` (`phOptimizedBvh*`)**.

| Offset | Size | Type | Field | Example (`@ 0x08DD9E4000`, `Child[0] @ virt+0x43F60`) |
| :--- | :--- | :--- | :--- | :--- |
| `+0x10` | 1 | `uint8` | `bound_type` | `0x05` (`phBoundBVH`) |
| `+0x20` | 16 | `vec4` | `box_max` | `(-216.2059, 2706.6343, 1.7468, margin=0.0050)` |
| `+0x30` | 16 | `vec4` | `box_min` | `(-288.1884, 2680.9692, 0.0573)` (**Hypothesis:** terrain tiles include `-1.0 m` downward extrusion in `box_min.z`; `0/116` children in the verified 50-YBN window exhibited `-1.0 m` extrusion) |
| `+0x84` | 4 | `uint32` | `vertex_count` | `1,702` (`0x06A6`; equals `+0xD0` on `116/116`) |
| `+0x88` | 8 | `ptr64` | `polys_ptr` | `0x50027B80` → `phPolygon[poly_count]` (16 B each) |
| `+0x90` | 16 | `vec4` | `quantum` | `(0.0010984, 0.0003916, 0.0000258)` |
| `+0xA0` | 16 | `vec4` | `quantum_offset` | `(-252.1971, 2693.8018, 0.9021)` |
| `+0xB0` | 8 | `ptr64` | `compressed_vertices_ptr` | `0x50040000` → `int16[3]` per vertex: `pos = int16 * quantum + quantum_offset` |
| `+0xD0` | 8 | `uint32[2]` | `vertex_count, poly_count` | `1,702`, `2,834` |
| `+0xF0` | 8 | `ptr64` | `materials_ptr` | `0x500443D0` → `uint64[num_materials]` (`phMaterialMgr::Id`) |
| `+0x118` | 8 | `ptr64` | `poly_material_indices_ptr` | `0x5003F0C0` → `uint8[poly_count]` (index into `materials_ptr`; `0` OOB across `328,356` polys) |
| `+0x120` | 1 | `uint8` | `num_materials` | `16` (`Child[0]`), `42` (`Child[1]`) |
| `+0x130` | 8 | `ptr64` | `bvh_ptr` | `0x50044450` → `phOptimizedBvh` (`0x70` B) |

### 2.3 `phPolygon` (`16` B) & `phOptimizedBvh` (`0x70` B)

- **`phPolygon` (`16` B)**:
  - `+0x00`: `uint32 edge_flags_or_meta` (high byte is `0x00` on `328,356/328,356` polygons; **Hypothesis:** low 24 bits encode edge/face flags)
  - `+0x04..+0x09`: `uint16 v0, v1, v2` (indices into `compressed_vertices_ptr`; `0` OOB across `328,356` polys)
  - `+0x0A..+0x0F`: `uint16 adj0, adj1, adj2` (neighbor polygon indices, `0xFFFF` on boundary edges; `31,044` boundary edges and `0` OOB indices across `328,356` polys)
- **`phOptimizedBvh` (`0x70` B)**:
  - `+0x00`: `vec4 aabb_min`, `+0x10`: `vec4 aabb_max`, `+0x20`: `vec4 center`, `+0x30`: `vec4 inv_quantum`, `+0x40`: `vec4 quantum` (**Hypothesis:** quantization header fields; not individually asserted by `verify`)
  - `+0x50`: `ptr64 nodes_ptr`, `+0x58`: `uint32 node_count`, `+0x5C`: `uint32 node_cap` (`1,939` nodes on `Child[0]`, `4,169` on `Child[1]`; `node_count == node_cap` on `112/116` children)
- **`phOptimizedBvhNode` (`16` B)**:
  - `+0x00..+0x05`: `int16 min[3]`, `+0x06..+0x0B`: `int16 max[3]` (**Hypothesis:** quantized with `quantum`/`center`)
  - `+0x0C`: `uint16 poly_index_or_subtree_size`, `+0x0E`: `uint8 poly_count` (`0` = internal node, `> 0` = leaf), `+0x0F`: `uint8 pad`
  - Verified on `116/116` children: `leaves == (node_count + 1) // 2`, sum of leaf `poly_count` equals `phBoundBVH.poly_count`, and leaf `(poly_index, poly_count)` ranges tile `0..poly_count` contiguously.

**Verified `.ybn` export (`levels.rpf @ 0x08DD9E4000`)**: `4,898` vertices, `8,822` faces, `0` OOB indices, AABB error **`0.00218 m`** (`Child[0]`) and **`0.00221 m`** (`Child[1]`, within `margin = 0.005 m`).

---

## 3. Raytracing BVH4 BLAS (`core_bvh4.rpf` / `shared_minigame000_bvh4.rpf`, `0x81020006`)

> [!IMPORTANT]
> **Key Finding — Pre-Baked Topology Only (No On-Disk Vertex Positions):**
> Verification across `200` resources in `core_bvh4.rpf` (`1,156,854` tri nodes) and `200` resources in `shared_minigame000_bvh4.rpf` (`3,035,890` tri nodes) — including the minimal 2-node BLAS at `core_bvh4.rpf @ 0x03A000` (`phys = 768 B = 0x300 B`) and large 11-stripe BLASes like `@ 0x012000` (`phys = 2,555,904 B`) — proves that `rage::rtBvh4Resource` stores **pre-baked AMD RDNA2 / Xbox Scarlett BVH4 tree topology and triangle-pair metadata**, NOT self-contained vertex coordinates. Both the internal `box16` node AABBs (`+0x140 .. +0x100+node_off`) and the 53-byte-per-node vertex-slot tails inside every triangle-node stripe are **100% zero-filled on disk** (`box16_zero = 400/400`, `tail16_zero = 400/400`, `tail_zero = 400/400`), yielding aggregate zlib compression ratios of **`16.2:1`** (`core_bvh4.rpf`) and **`15.8:1`** (`shared_minigame000_bvh4.rpf`); at runtime (**Hypothesis:**) the GPU populates the triangle vertices from the corresponding `.ydr` mesh via `(geom_idx, prim0, prim1)` and executes a bottom-up refit pass using the level table at `+leaf_off`. *(T068: strings now support this strongly. The exe statically imports `XboxBvhBuilder::RehydrateRaytracingAccelerationStructureBatched2X`, and `XboxBvhBuilder.dll` embeds `Box16Rehydration` / `LeafRehydration` / `DecompressHeader` compute shaders and the message "Detected a mismatch between the dehydrated BVH and the build desc supplied to rehydrate it." The mechanism is Microsoft's XDXR dehydrate/rehydrate, not a RAGE-specific refit; see [bvh_raytracing_packs.md](bvh_raytracing_packs.md).)*

### 3.1 Physical BLAS Layout (`0x60000000`)

| Phys Offset | Size | Description |
| :--- | :--- | :--- |
| `+0x000..+0x0FF` | `0x100` B | Metadata header (`+0x20: u64 data_end`, `+0x28: u64 payload_size = data_end - 0x100`, verified `400/400`) |
| `+0x100..+0x13F` | `0x40` B | BVH4 Header: `magic = 0x81020006` (`400/400`), `+0x104: u32 slot_count`, `+0x108: u32 geom_hash`, `+0x10C: u32 tri_node_count`, `+0x110: float[3] aabb_min`, `+0x11C: float[3] aabb_max`, `+0x128: u32 leaf_off`, `+0x130: u32 prim_span = 8*slot_count - 4 - 8*(num_levels // 8)` (`400/400`), `+0x134: u32 node_off`, `+0x138: i32 rel_off`, `+0x13C: uint8[4] quant_exponents` |
| `+0x140 .. +0x100+node_off` | variable | Pre-allocated zeroed buffer for internal AMD RDNA2 `box16` nodes (`0 B` non-zero on `400/400`) |
| `+0x100+node_off .. +0x100+leaf_off` | `(stripes - 1) × 0x20000 + even(last_cnt) × 64` B | **2048-node (`0x20000` B) triangle-pair stripes** (see §3.2), with the final stripe trimmed to `even(last_cnt) × 64` B (`even(x) = (x + 1) & ~1`; verified `400/400`). Only the first `cnt × 11` bytes of each stripe are populated; the remaining vertex-slot tail is `0 B` non-zero on `400/400`. |
| `+0x100+leaf_off .. data_end` | variable | **Bottom-up refit level table**: per-level child counts and node pointers (**Hypothesis:** 8-byte-scaled with low 3 bits = RDNA2 node type), terminated at `data_end - 4` by `uint32 num_levels` (`400/400`). |

### 3.2 Triangle-Pair Metadata Stripe Layout (`11` B/node, up to `2048` nodes per `0x20000` B stripe)

Each stripe of `cnt = min(remaining_tri_nodes, 2048)` AMD RDNA2 triangle-pair nodes starts at `0x100 + node_off + stripe_idx * 0x20000` as 5 contiguous SoA arrays:

| Array | Size | Element Type | Meaning |
| :--- | :--- | :--- | :--- |
| `geom_idx` | `cnt * 3` B | `uint24` | Sub-geometry index in the source `.ydr` (`0, 1, 2, ...`) |
| `flags` | `cnt * 1` B | `uint8` | Bit 7 (`0x80`) is set **iff** `prim1 != 0xFFFFFF` (triangle pair vs single triangle; verified `4,192,744/4,192,744` = 100%). Observed values: `0x00`, `0x01`, `0x80`, `0x81` (**Hypothesis:** bit 0 = opaque flag). |
| `prim0` | `cnt * 3` B | `uint24` | First triangle index (`0xFFFFFF` never observed: `0/4,192,744`) |
| `prim1` | `cnt * 3` B | `uint24` | Second triangle index in the RDNA2 triangle pair (`0xFFFFFF` for single-triangle nodes: `184,340` in `core_bvh4.rpf` sweep, `459,758` in `shared_minigame000_bvh4.rpf` sweep) |
| `tri_id` | `cnt * 1` B | `uint8` | **Hypothesis:** AMD RDNA2 `triangle_id` / barycentric permutation byte (e.g. `0x94`, `0x09`) |

### 3.3 `quant_exponents` (`+0x13C`, `uint8[4]`) Formula

For each axis `k ∈ {0, 1, 2}`:

```text
r = max(|aabb_min[k]|, |aabb_max[k]|)   if aabb_min[k] <= 0 <= aabb_max[k]
  = (aabb_max[k] - aabb_min[k]) / 2     otherwise

quant_exponents[k] = 0x7F                             if r <= 0
                   = 143 - frexp(r)[1]                otherwise  (= 142 - floor(log2(r)))
```

Verified exact on all documented offsets (`15/15` axes: `core_bvh4.rpf @ 0x011000` `[141, 140, 141]`, `@ 0x012000` `[141, 140, 143]`, `@ 0x03A000` `[146, 146, 127]`, and both BLASes of `@ 0xFAD000` `[141, 141, 142]` and `[141, 143, 148]`, including off-center `Z ∈ [0.8984, 0.9468]`), on **`600/600` axes (`200/200` BLASes)** in `core_bvh4.rpf`, and on **`576/600` axes (`176/200` BLASes)** in `shared_minigame000_bvh4.rpf`. The 4th byte `quant_exponents[3]` (`+0x13F`, observed `128` / `192`) is unverified (see Open questions).

---

## 4. CLI Usage (`tools/mesh_export.py`)

```powershell
# Export a quantized rmcDrawable (.ydr) to .obj (validates AABB & meshlets)
python tools/mesh_export.py ydr D:\Games\GTA6\levels.rpf --offset 0x01C5F17000 --out

# Export all drawables from a pgDictionary<rmcDrawable> (.ydd)
python tools/mesh_export.py ydr D:\Games\GTA6\levels.rpf --offset 0x038C0D7000 --all --out

# Export a phBoundComposite / phBoundBVH (.ybn) collision mesh to .obj
python tools/mesh_export.py ybn D:\Games\GTA6\levels.rpf --offset 0x08DD9E4000 --out

# Inspect & validate a raytracing BVH4 BLAS resource (and optionally export its AABB box)
python tools/mesh_export.py bvh4 D:\Games\GTA6\pack\core_bvh4\core_bvh4.rpf --offset 0x00011000 --out

# Scan an archive window for exportable offsets
python tools/mesh_export.py scan D:\Games\GTA6\levels.rpf --kind ydr --offset-mb 7260 --max-mb 8 --limit 10
```

Bare `--out` writes under `D:\GTA6-work\mesh_export\`.

---

## 5. Verification

Every count, match rate, offset, and error bound in this document is reproducible with the commands below (run from the repo root with `D:\Games\GTA6` present, or with `--game-dir <path>`).

### Offline unit tests (no game files required)

```powershell
python -B -m unittest tests.test_mesh_export
```

Tests synthetic `0x42` position bit-layout & axis swizzles, out-of-line `+0x08` vertex `grcBuffer` pointer resolution, `fmt_stride`, `predict_qexp` (including exact powers of two), multi-page `read_rsc` virtual segment reading, and `verify` CLI path resolution.

### Single-resource field dumps & export metrics

```powershell
# .ydr / .ydd raw field dumps and export metrics (§1.1–§1.4)
python tools/mesh_export.py verify --kind ydr --offset 0x01C5F17000
python tools/mesh_export.py verify --kind ydr --offset 0x01C5F25000
python tools/mesh_export.py verify --kind ydr --offset 0x01C6047000
python tools/mesh_export.py verify --kind ydr --offset 0x038C0D7000
python tools/mesh_export.py ydr --offset 0x01C5F17000
python tools/mesh_export.py ydr --offset 0x01C5F25000
python tools/mesh_export.py ydr --offset 0x01C6047000
python tools/mesh_export.py ydr --offset 0x038C0D7000 --all

# .ybn raw field dump and export metrics (§2)
python tools/mesh_export.py verify --kind ybn --offset 0x08DD9E4000
python tools/mesh_export.py ybn --offset 0x08DD9E4000

# BVH4 raw field dumps and AABB checks (§3)
python tools/mesh_export.py verify --kind bvh4 --offset 0x011000
python tools/mesh_export.py verify --kind bvh4 --offset 0x012000
python tools/mesh_export.py verify --kind bvh4 --offset 0x03A000
python tools/mesh_export.py verify --kind bvh4 --offset 0xFAD000
python tools/mesh_export.py bvh4 --offset 0xFAD000
```

### Population sweeps

```powershell
# 100 .ydr resources (1,157 geometries) in levels.rpf
python tools/mesh_export.py verify --kind ydr --offset-mb 7260 --max-mb 64 --limit 100

# 50 .ybn resources (116 phBoundBVH children, 328,356 polygons) in levels.rpf
python tools/mesh_export.py verify --kind ybn --offset-mb 36310 --max-mb 128 --limit 50

# 200 BVH4 resources (1,156,854 tri nodes) in core_bvh4.rpf
python tools/mesh_export.py verify --kind bvh4 --offset-mb 0 --max-mb 64 --limit 200

# 200 BVH4 resources (3,035,890 tri nodes) in shared_minigame000_bvh4.rpf
python tools/mesh_export.py verify D:\Games\GTA6\pack\shared_minigame000_bvh4\shared_minigame000_bvh4.rpf --kind bvh4 --offset-mb 0 --max-mb 64 --limit 200
```

Observed sweep summary:

| Sweep | Resources | Primary Checks |
| :--- | :---: | :--- |
| `ydr` (`levels.rpf`, MB 7260+64) | 100 (`1,157` geoms) | `pagemap_ok` 100/100; `geoms_undecodable` 0; `geom_aabb` 1,157/1,157 (max `0.00028 m`); `model_aabb0` 100/100; `drawable_aabb` 92/100; `self_ptr` inline 1,154/1,157 + page-start 3/3; `vb_bytes` 1,157/1,157; `ib_bytes` 1,157/1,157; `mi_ok` 1,157/1,157; `q_const_4` 1,157/1,157; `ml_le_128` 1,157/1,157; `local_ok` 1,157/1,157; `gaps_zero` 1,155/1,157 |
| `ybn` (`levels.rpf`, MB 36310+128) | 50 (`116` children) | `pagemap_ok` 50/50 (`phys_pages=0`); `180,411` verts, `328,356` polys; `oob` 0; `adj_oob` 0; `mat_idx_oob` 0; `vc_dup_ok` 116/116; `leaf_sum_ok` 116/116; `leaves_half_nodes` 116/116; `leaf_ranges_tile` 116/116; `node_cap_eq` 112/116 |
| `bvh4` (`core_bvh4.rpf`, MB 0+64) | 200 (`200` BLASes) | `pagemap_ok` 200/200; `magic_ok` 200/200; `payload_ok` 200/200; `prim_span_lvl_rule` 200/200; `stripe_region_ok` 200/200; `box16_zero` 200/200; `tail16_zero` 200/200; `tail_zero` 200/200; `levels_ok` 200/200; `flag80_iff_pair` 1,156,854/1,156,854; `qexp_axes_ok` 600/600; ratio `16.2:1` |
| `bvh4` (`shared_minigame000_bvh4.rpf`, MB 0+64) | 200 (`200` BLASes) | `pagemap_ok` 200/200; `magic_ok` 200/200; `payload_ok` 200/200; `prim_span_lvl_rule` 200/200; `stripe_region_ok` 200/200; `box16_zero` 200/200; `tail16_zero` 200/200; `tail_zero` 200/200; `levels_ok` 200/200; `flag80_iff_pair` 3,035,890/3,035,890; `qexp_axes_ok` 576/600; ratio `15.8:1` |

---

## 6. Open Questions

1. **Rare SoA vertex slots & format `0x0C`**: In the 100-YDR sweep, `slot 6 (0x26)`, `slot 8 (0x0C)`, `slot 13 (0x26)`, `slot 15 (0x28)`, and `slot 18 (0x27)` appear rarely; `slot 8 (0x0C)` does not follow `(fmt >> 5) * 4` stride (causing the 2/1,157 non-zero gap reports). Exact semantics and stride formula for `< 0x20` format codes remain to be determined.
2. **Packed normal (`0x21`) and tangent (`0x27`) bit-exact decoding**: Currently documented as **Hypothesis:**; decoding and verifying orthogonality/unit length against `0x63` normals is open.
3. **`packed_prims` bits `21..31`**: Non-zero on `0x42` geometries (e.g. `814/926` prims in `ap_04_bridge_05_detail.#dr` `Geom[0]`), zero on the `0x63` water `.ydd`. Exact meaning (edge/culling/winding flags) is unverified.
4. **Drawable AABB vs LOD0 vertices (`8/100` in sweep)**: `model_aabb0` and per-geometry AABBs match `100%`, while `8/100` `rmcDrawable` header AABBs exceed LOD0 vertices by `> 1 mm` (up to `35.81 m`), likely due to multi-LOD, skinned, or decal/light bounds.
5. **`.ybn` unverified fields**: `phBoundComposite` `+0x80` (`last_matrices_ptr`) and `+0x88` (`child_bboxes_ptr`), `phPolygon +0x00` low 24 bits, `phOptimizedBvh` node AABB dequantization, and terrain-tile `-1.0 m` Z extrusion (`0/116` in the MB 36310 window).
6. **BVH4 `quant_exponents` edge cases & 4th byte**: `predict_qexp` matches `600/600` axes in `core_bvh4.rpf` but `576/600` in `shared_minigame000_bvh4.rpf` (24 axes off, likely pre-padding or rounding). The 4th byte `quant_exponents[3]` (`+0x13F`, observed `128` / `192`) and `flags` bit 0 (`0x01`) exact shader/opacity semantics are also open.
