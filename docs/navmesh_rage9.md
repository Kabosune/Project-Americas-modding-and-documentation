# RAGE 9 Navigation Mesh Format (`CNavMesh` v0x00010015) & `americas` World Grid Survey

This document specifies the binary layout of RAGE 9's `CNavMesh` (`version = 0x00010015`) resources stored in `navmeshes.rpf` (under `--game-dir`; 6.71 GB), together with a complete full-archive survey of the `americas` 512 × 512 navigation grid.

Every figure below is reproduced by a command in [Verification](#verification); statements not backed by such a command are labelled **Hypothesis:**. Field *names* (e.g. `CLIMB_UP`, `free_space_a`) follow RAGE naming conventions and are themselves hypotheses unless a check is cited.

Companion CLI tool: [tools/navmesh_export.py](../tools/navmesh_export.py) (`inspect`, `export-obj`, `grid-stats`, `verify`).

---

## 1. Archive Overview (`navmeshes.rpf`)

Every `CNavMesh` is stored as a virtual-only RAGE 9 RSC resource at a `0x1000` (4 KB) boundary: 16 zero bytes followed at `+0x10` by one or more 16-byte-aligned zlib (`78 DA`) chunks (no physical GPU segment).

Scanning the entire **6.71 GB** archive (`6,707,512,496` B = 6.25 GiB; a few seconds via `navmesh_export.py grid-stats`) yields:

| Resource Type | Count | Notes |
| :--- | ---: | :--- |
| `0DRP` Par Resource Dictionary | **9,595** | All at the start of the archive: offsets `0x000037000..0x02ED47000` (first 11.7% of the file). **Hypothesis:** navigation metadata |
| `CNavMesh` (`0x00010015`) — World Tiles | **27,482** | 128 m × 128 m tiles across **24,480** unique `(grid_x, grid_y)` cells |
| `CNavMesh` (`0x00010015`) — Dynamic / Vehicle | **146** | `flags = 0x07`, `navmesh_index = 0`, `build_id = 0` (boats, yachts, trains, trucks) |
| `CNavMesh` (`0x00010015`) — Global Hierarchical | **1** | `@ 0x174AF2000`, `flags = 0x45`, spans `17.404 km × 23.036 km` (`25,165` v, `14,200` p) |
| Paired `CNavMeshHeightMesh` (`.yhm`) | **27,482** | Exact 1-to-1 `navmesh_index` pairing with world tiles (24,480 unique indices on both sides). `+0x10` is `num_groups` of a SwissTable sparse voxel octree, not a version — see [heightmesh_and_nav_aux.md](heightmesh_and_nav_aux.md) |

### Full-Archive Geometry Totals (All 27,629 `CNavMesh` Resources)

| Metric | Total |
| :--- | ---: |
| Quantized Vertices (`6` B each) | **138,041,624** |
| Navigation Polygons (`44` B each) | **124,768,101** |
| Polygon Adjacency Edges (`12` B each) | **493,024,006** |
| Special Links (`32` B each) | **26,678,934** (26,902,935 polygon index refs) |
| Auxiliary `0xB8` Records (`96` B each) | **6,246,890** |
| Total Uncompressed Runtime Memory (`total_memory_size`) | **13.11 GiB** (`14,074,108,160` B) |

### `flags` & `build_id` Distributions

| `flags` | Bits | Count | Meaning |
| :--- | :--- | ---: | :--- |
| `0x01` | `COMPRESSED_VERTS` | 35 | World tiles with neither the water nor the special-link bit |
| `0x03` | `COMPRESSED_VERTS \| HAS_SPECIAL_LINKS` | 3,149 | Inland world tiles with climbs/drops/vaults |
| `0x07` | `COMPRESSED_VERTS \| HAS_SPECIAL_LINKS \| IS_DYNAMIC` | 146 | Dynamic / vehicle navmeshes |
| `0x09` | `COMPRESSED_VERTS \| HAS_WATER` | 18,791 | Open ocean / water-only world tiles |
| `0x0B` | `COMPRESSED_VERTS \| HAS_SPECIAL_LINKS \| HAS_WATER` | 5,507 | Coastal / canal / pool tiles (both land links & water) |
| `0x45` | `COMPRESSED_VERTS \| IS_DYNAMIC \| IS_HIERARCHICAL` | 1 | Global world-wide low-res navmesh (`17.404 km × 23.036 km`) |

| `build_id` | Count | Unique Cells | Notes |
| :--- | ---: | ---: | :--- |
| `0x09090516` | **24,474** | 24,474 | Primary `americas` world grid |
| `0x160E3132` | **3,003** | 940 | 938 of the 940 cells also have a primary tile; 3,003 / 940 ≈ 3.2 tiles/cell. **Hypothesis:** multi-layer / interior / swap overrides |
| `0x00000000` | **147** | — | All 146 dynamic vehicle meshes + 1 global hierarchical mesh |
| Other (`0x0F0E1B37`, `0x1D07151C`, `0x18101739`, `0x0B0A2F1A`) | **5** | 5 | Individual patched tiles |

---

## 2. `CNavMesh` Header (`0x00..0xEF`, 240 Bytes)

Verified on `@ 0x03C08F000` (water, `flags=0x09`), `@ 0x03C097000` (coastal, `flags=0x0B`), `@ 0x03BFA6000` (urban/land, `flags=0x03`), and `@ 0x174AF2000` (global, `flags=0x45`):

| Offset | Size | Type | Field | Verified Example (`@ 0x03BFA6000`) |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` on disk |
| `0x08` | 8 | `ptr64` | `page_map_ptr` | `0x500C6A40` |
| `0x10` | 4 | `uint32` | `flags` | `0x00000003` (`bit0`: compressed verts, `bit1`: special links, `bit2`: dynamic, `bit3`: water, `bit6`: hierarchical) |
| `0x14` | 4 | `uint32` | `version` | **`0x00010015`** (`1.21`) |
| `0x20` | 64 | `Mat34V` | `transform` | Identity `4×4` (`(1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,0)`) across all 27,629 resources |
| `0x60` | 12 | `float[3]` | `aabb_extents` | `(128.0, 128.0, 11.999817)` — exact `(tmax - tmin)` |
| `0x70` | 8 | `ptr64` | `compressed_verts_ptr` | `CSplitArray<TCompressedVertex>` (`6` B/elem) |
| `0x78` | 8 | `ptr64` | `uncompressed_verts_ptr` | `0` on all 27,629 resources (all meshes use compressed vertices) |
| `0x80` | 8 | `ptr64` | `vertex_indices_ptr` | `CSplitArray<uint16>` (`2` B/elem) |
| `0x88` | 8 | `ptr64` | `adj_polys_ptr` | `CSplitArray<TAdjPoly>` (`12` B/elem) |
| `0x90` | 4 | `uint32` | `adj_poly_count` | `23,087` (equals `vertex_indices.total_count`) |
| `0x98` | 8 | `ptr64` | `polys_ptr` | `CSplitArray<TNavMeshPoly>` (`44` B/elem) |
| `0xA0` | 8 | `ptr64` | `sector_tree_ptr` | `CNavMeshQuadTree*` root node (`96` B) |
| `0xA8` | 8 | `ptr64` | `special_links_ptr` | `CSpecialLinkInfo*` (`32` B/elem, count at `+0xD4`) |
| `0xB0` | 8 | `ptr64` | `special_link_indices_ptr` | `uint16*` indirection table (count at `+0xD8`) |
| `0xB8` | 8 | `ptr64` | `aux_records_ptr` | Paired world-space obstacle records (`96` B/elem, count at `+0xDC`; see §7.3) |
| `0xC0` | 4 | `uint32` | `num_vertices` | `6,765` |
| `0xC4` | 4 | `uint32` | `num_polys` | `5,911` |
| `0xC8` | 4 | `uint32` | `navmesh_index` | `0x024EC3` -> `grid = (195, 295)` |
| `0xCC` | 4 | `uint32` | `total_memory_size` | `0x000B54D4` (`742,612` B) |
| `0xD4` | 4 | `uint32` | `num_special_links` | `3,710` |
| `0xD8` | 4 | `uint32` | `num_special_link_indices` | `3,726` |
| `0xDC` | 4 | `uint32` | `num_aux_records` | `398` (even on all 27,629 resources — stored in world-position pairs) |
| `0xE8` | 4 | `uint32` | `build_id` | `0x09090516` |

---

## 3. `CSplitArray` Chunked Storage (`0x30` Bytes)

All four geometry arrays (`compressed_verts`, `vertex_indices`, `adj_polys`, `polys`) are stored in `CSplitArray<T>` containers that split contiguous data into **16 KB (`0x4000` B) chunks** so RSC page allocation stays fragmented-friendly:

| Offset | Size | Type | Field | Notes |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `type_tag` | Non-zero tag, identical on all 4 sample tiles: `0x141264AB8` verts, `0x141264AA8` vertex indices, `0x141264AC8` adj polys, `0x141264AD8` polys. **Hypothesis:** runtime vtable address |
| `0x08` | 4 | `uint32` | `total_count` | Total number of elements across all chunks |
| `0x10` | 8 | `ptr64` | `chunks_ptr` | Pointer to array of `chunk_count` **16-byte** descriptors `{ptr64 data_ptr, uint32 elem_count, uint32 pad}` |
| `0x18` | 8 | `ptr64` | `start_indices_ptr` | Pointer to `uint32[chunk_count]` cumulative start index per chunk (`0, cap, 2*cap, ...`) |
| `0x20` | 4 | `uint32` | `chunk_count` | Number of 16 KB chunks |

Observed per-chunk capacities (`floor(16384 / sizeof(T))`; on all 4 sample tiles every non-final chunk is exactly at capacity and `start_indices` are the cumulative counts):

| Array | Element Size | Elements / 16 KB Chunk | Verified (`@ 0x03BFA6000`) |
| :--- | ---: | ---: | :--- |
| `compressed_verts` | `6` B | `2,730` | `2730 + 2730 + 1305 = 6,765` |
| `vertex_indices` | `2` B | `8,192` | `8192 + 8192 + 6703 = 23,087` |
| `adj_polys` | `12` B | `1,365` | `16 × 1365 + 1247 = 23,087` |
| `polys` | `44` B | `372` | `15 × 372 + 331 = 5,911` |

---

## 4. World Grid Formula & Vertex Dequantization

RAGE 9 partitions `americas` into a **512 × 512 grid of 128 m × 128 m tiles** covering `[-32768 m, +32768 m]` in X and Y:

```text
grid_x      = navmesh_index & 0x1FF
grid_y      = (navmesh_index >> 9) & 0x1FF
world_min_x = (grid_x - 256) * 128.0
world_min_y = (grid_y - 256) * 128.0
```

Each vertex in `compressed_verts` is 6 bytes: `<HHH` `(qx, qy, qz)` in `[0, 65535]`. Using the `CNavMeshQuadTree` root node's `aabb_min` `(ox, oy, oz)` (where `(ox, oy) == (world_min_x, world_min_y)` for world tiles, and arbitrary local/world origin for dynamic/global meshes) and `header.aabb_extents` `(ex, ey, ez)`:

```python
x = ox + (qx / 65535.0) * ex
y = oy + (qy / 65535.0) * ey
z = oz + (qz / 65535.0) * ez
```

- On all 4 sample tiles, 100% of dequantized vertices fall inside `[tree.aabb_min, tree.aabb_max]` within `0.001 m` (`6,765/6,765`, `2,281/2,281`, `1,360/1,360`, `25,165/25,165`).
- Polygon `TShortMinMax` (§5 `+0x0C`) is reproduced by `x: floor(min + 0.005), ceil(max - 0.005)`, same for `y`, `z: floor(min), ceil(max)` (the `0.005 m` tolerance absorbs the ~`0.002 m` quantization step) for `5,847/5,911` (`0x03BFA6000`), `1,965/2,029` (`0x03C097000`) and `1,279/1,343` (`0x03C08F000`) polygons. Every mismatch (64 per tile) is a `flags1 = 0x8800` stitching polygon whose stored `min_x` is one metre lower than the rule. The rule does **not** fit the global `flags=0x45` mesh (`1,754/14,200`) — see Open questions.
- Using `/ 65535.0` ensures `q = 65535` hits `world_min + 128.0` exactly, producing watertight seams with adjacent tiles (`q = 0`).

---

## 5. `TNavMeshPoly` (`44` Bytes = `0x2C`)

Hex example (`@ 0x03C097000`, `poly[0]`, water polygon with 6 vertices):
```text
C3 56 02 00 | 06 00 00 00 | 80 00 00 00 | AC E1 B0 E1 F0 15 F4 15 00 00 01 00
00 00 | 08 00 | AA 72 | 00 00 | 00 00 00 00 | 00 00 00 00 | 00 00 00 00
```

| Offset | Size | Type | Field | Description |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 4 | `uint32` | `navmesh_index` | Owning `CNavMesh.navmesh_index` |
| `0x04` | 4 | `uint32` | `vert_slice` | `num_verts = val & 0xF` (bits 0..3), `first_vertex_index = (val >> 4) & 0x0FFFFFFF` (bits 4..31). Contiguous across all polys (`sum(num_verts) == adj_poly_count`, 0 gaps). |
| `0x08` | 4 | `uint32` | `flags0` | **`bit 7` (`0x80`) `POLY_IS_WATER`**: `0/5,911` on land tile `0x03BFA6000` (`flags=0x03`), `1,215/1,343` on ocean tile `0x03C08F000` (`flags=0x09`), `1,657/2,029` on coastal `0x03C097000`. **Hypothesis:** `bit 0` (`0x01`) standard/walkable, `bit 3` (`0x08`) boundary/isolated. |
| `0x0C` | 12 | `int16[6]` | `short_minmax` | `TShortMinMax`: `(min_x, max_x, min_y, max_y, min_z, max_z)` in integer world meters. |
| `0x18` | 2 | `uint16` | `flags1` | `0x8800` (bits 11 & 15) marks tile-boundary stitching polygons: `131`/`128`/`128` on the 3 world sample tiles, mostly `nverts = 2` (`96`/`106`/`120`) but up to `10`; **none** is referenced by any quadtree leaf; they form the trailing block of the poly array on `0x03C097000` and `0x03C08F000` but not on `0x03BFA6000`. **Hypothesis:** other bits are ped/shelter/pavement/interior flags. |
| `0x1A` | 2 | `uint16` | `flags2` | Some of `bits 1..3` set on every water poly of the 2 water sample tiles (`1,657/1,657`, `1,215/1,215`); `bit 9` set on `225` land polys of `0x03BFA6000` and `13` of `0x03C097000`, never on water polys. **Hypothesis:** water-depth / surface flags; `bit 9` = pavement/road. |
| `0x1C` | 2 | `uint8[2]` | `centroid_xy` | **Hypothesis:** quantized `(cx, cy)` in `[0..255]` within the `short_minmax` XY box. |
| `0x1E` | 2 | `uint16` | `pad` | `0` on every poly of the 4 sample tiles. |
| `0x20` | 4 | `uint32` | `special_link_slice` | `num_special_links = val & 0x3F` (bits 0..5), `first_special_link_idx = (val >> 6) & 0xFFFF` (bits 6..21, index into `uint16 m_SpecialLinksIndices[]`), `bits 22..31` = extra flags (**Hypothesis**). Every sliced link has this poly as its `from_poly` or `to_poly` (0 mismatches over `3,726` refs on `0x03BFA6000` and `329` on `0x03C097000`). |
| `0x24` | 4 | `uint32` | `cover_ped_flags` | **Hypothesis:** low bits `0..5` + byte `+0x25` (`bits 8..15`, 8-octant cover/clearance mask); see [heightmesh_and_nav_aux.md](heightmesh_and_nav_aux.md). |
| `0x28` | 4 | `uint32` | `audio_surface_flags` | Zero on `1,651/1,657` (`0x03C097000`) and `1,215/1,215` (`0x03C08F000`) water polys; non-zero on `2,837/5,911` land polys of `0x03BFA6000` but on `0/372` and `0/128` land polys of the two water tiles. **Hypothesis:** material/audio/ped attributes. |

---

## 6. `TAdjPoly` (`12` Bytes = `0x0C`)

Indexed 1-to-1 with `vertex_indices`: for polygon edge `k` connecting `v[first + k]` to `v[first + (k+1) % nverts]`, `adj_polys[first + k]` describes the adjacent polygon across that edge. Every same-tile adjacency on the 4 sample tiles points to a polygon that has the same edge (by vertex position): `20,860/20,860`, `7,860/7,860`, `5,140/5,140`, `33,000/33,000`.

| Offset | Size | Type | Field | Description |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 4 | `uint32` | `adj_navmesh_index` | Target `navmesh_index`, or `0xFFFFFFFF` if no adjacent polygon |
| `0x04` | 2 | `uint16` | `adj_poly_index` | Target polygon index, or `0xFFFF` if none |
| `0x06` | 1 | `uint8` | `free_space_a` | **Hypothesis:** clearance around vertex (`0xFF` = unobstructed) |
| `0x07` | 1 | `uint8` | `free_space_b` | **Hypothesis:** clearance beyond edge (`0xFF` = unobstructed) |
| `0x08` | 4 | `uint32` | `edge_flags` | `bit 1` (`0x02`): always `no_adj` (`1,232/1,232`, `65/65`); `bit 3` (`0x08`): always `no_adj` (`140/140`, `128/128`, `128/128`); **`bit 5` (`0x20`)**: edge lies on the 128 m tile border (`364/364`, `292/292`, `268/268`), and only these edges have non-zero upper 16 bits, constant per tile (`0x40C8` on `0x03BFA6000`, `0x3EB3` on both water tiles). **Hypothesis:** `0x02` = wall/drop boundary, `0x08` = open tile edge, `0x10` = walkable, upper 16 bits = high half of a float32 (`0x3EB3xxxx` ≈ `0.35`, the water-surface `z` of those tiles). |

---

## 7. `CSpecialLinkInfo` (`32` B), `m_SpecialLinksIndices` (`2` B), and Auxiliary `0xB8` Records (`96` B)

### 7.1 `CSpecialLinkInfo` (`+0xA8`, 32 Bytes = `0x20`)

| Offset | Size | Type | Field | Description |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 6 | `uint16[3]` | `from_pos_q` | Quantized start position in `from_navmesh` tile space |
| `0x06` | 6 | `uint16[3]` | `to_pos_q` | Quantized end position in `to_navmesh` tile space |
| `0x0C` | 2 | `uint16` | `from_poly` | Source polygon index |
| `0x0E` | 2 | `uint16` | `to_poly` | Destination polygon index |
| `0x10` | 4 | `uint32` | `from_navmesh` | Source `navmesh_index` |
| `0x14` | 4 | `uint32` | `to_navmesh` | Destination `navmesh_index` (may differ for cross-tile links) |
| `0x18` | 4 | `uint32` | `flags` | `link_type = (flags >> 20) & 0xF`; lower bits encode heading/clearance/bidirectional flags |
| `0x1C` | 4 | `uint32` | `extra` | Heading / link metadata |

Observed `link_type = (flags >> 20) & 0xF` geometry, combined over `0x03BFA6000` and `0x03C097000` (`dz = p2.z - p1.z`, `dxy` = horizontal distance; each endpoint is dequantized in the tile space of its own `from_navmesh` / `to_navmesh`). The names are **Hypothesis:**, inferred from the geometry:

| Type | Name (hypothesis) | Count | Observed `dz` | Observed `dxy` |
| :---: | :--- | ---: | :--- | :--- |
| `1`, `2` | `LADDER` / vertical climb | 0 | not present on the sample tiles (**Hypothesis** only) | — |
| `3` | `CLIMB_OVER_VAULT` | 978 | `-0.24..+3.38 m` (avg `+0.01 m`) | `0.65..1.91 m` (avg `1.01 m`) |
| `4` | `CLIMB_UP` | 1,001 | `-2.00..+3.38 m` (avg `+0.88 m`; 252 negative) | `0.56..1.99 m` (avg `1.07 m`) |
| `5` | `DROP_DOWN` | 1,777 | `-11.32..+0.00 m` (avg `-3.72 m`; 1,762 negative) | `0.03..3.88 m` (avg `0.95 m`) |
| `6` | `JUMP_GAP` | 258 | `-5.10..+2.15 m` (avg `-0.82 m`) | `1.38..4.88 m` (avg `2.76 m`) |

### 7.2 `m_SpecialLinksIndices` (`+0xB0`, `uint16[]`)

Indirection array of `uint16` indices into `CSpecialLinkInfo[]`, sliced per polygon by `TNavMeshPoly.special_link_slice` (`+0x20`).

### 7.3 Auxiliary World-Space Records (`+0xB8`, 96 Bytes = `0x60`)

`num_aux_records` (`+0xDC`) is even on all 27,629 resources (6,246,890 records in total). Each 96-byte record starts with `{+0x00: uint64 guid/hash, +0x08: float[3] world_pos, +0x14: uint8 flags, +0x15: uint8 num_verts, +0x16..0x55: int16[] Q8.8 local offsets}`; on `0x03BFA6000` all `199/199` even/odd pairs share an identical `world_pos`. The full layout and wider pairing checks are in [heightmesh_and_nav_aux.md](heightmesh_and_nav_aux.md) §2.

---

## 8. `CNavMeshQuadTree` (`96` B) & `CNavMeshQuadTreeLeafData` (`32` B)

### `CNavMeshQuadTree` Node (`0x60` = 96 Bytes)

| Offset | Size | Type | Field | Description |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 16 | `vec4` | `aabb_min` | World-space minimum `(x, y, z, 0)` |
| `0x10` | 16 | `vec4` | `aabb_max` | World-space maximum `(x, y, z, 0)` |
| `0x20` | 12 | `int16[6]` | `short_minmax` | Integer meter AABB `(min_x, max_x, min_y, max_y, min_z, max_z)` |
| `0x2C` | 8 | `ptr64` | `leaf_data_ptr` | Non-NULL on leaf nodes (`CNavMeshQuadTreeLeafData*`); `0` on internal nodes |
| `0x34` | 32 | `ptr64[4]` | `children[4]` | 4 child `CNavMeshQuadTree*` pointers on internal nodes; `0` on leaf nodes |
| `0x54` | 12 | `byte[12]` | `pad` | Zeroed |

All 3 world sample tiles: **depth 3**, **85 nodes** (`1 + 4 + 16 + 64`), **64 leaves** (each leaf = 16 m × 16 m). The global `flags=0x45` mesh has `2,225` nodes, `1,669` leaves, depth `9`.

### `CNavMeshQuadTreeLeafData` (`0x20` = 32 Bytes)

| Offset | Size | Type | Field | Description |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 8 | `ptr64` | `reserved_00` | `0` on every leaf of the 4 sample tiles |
| `0x08` | 8 | `ptr64` | `poly_indices_ptr` | `uint16[num_polys]` polygon indices intersecting this leaf |
| `0x10` | 8 | `uint64` | `reserved_10` | `0` on every leaf of the 4 sample tiles |
| `0x18` | 2 | `uint16` | `num_polys` | Number of polygon indices in this leaf |

---

## 9. `americas` World Grid Bounds & ASCII Minimap

- **Grid X**: `[160, 295]` (136 tiles) → **`[-12,288 m, +5,120 m]`** (**17.408 km** East–West)
- **Grid Y**: `[179, 358]` (180 tiles) → **`[-9,856 m, +13,184 m]`** (**23.040 km** South–North)
- **Populated Area**: **24,480** unique 128 m × 128 m tiles = **401.08 km²** (land + navigable ocean)

```text
=== Americas NavMesh Minimap (North=Top, ~ water, . sparse, + medium, # dense, @ urban) ===
 +13.1km |~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~|
 +12.4km |~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~|
 +11.8km |~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~|
 +11.1km |~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~|
 +10.5km |~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~|
  +9.9km |~~~~~~~~~~~~~~~~~~~~~~~~~~~~....~~~~.....~~~~~~~~~~~~~~~~~~~~~~~~~~~|
  +9.2km |~~~~~~~~~~~~~~~~~~~~~~~~~~..........###++.~~~~~~~~~~~~~~~~~~~~~~~~~~|
  +8.6km |~~~~~~~~~~~~~~~~~~~~~~~..+++..#@@@@#######++.~~~~~~~~~~~~~~~~~~~~~~~|
  +7.9km |~~~~~~~~~~~~~~~~~~~~~~~.####+#@@@@@@@@@@@###..~~~~~~~~~~~~~~~~~~~~~~|
  +7.3km |~~~~~~~~~~~~~~~~~~~~~....##@@@@@@@@@@@@@@####.....~~~~~~~~~~~~~~~~~~|
  +6.7km |~~~~~~~~~~~~~~~~~~~~.++.#@@@@@@@@@@@@@@@@@####+..++.~~~~~~~~~~~~~~~~|
  +6.0km |~~~~~~~~~~~~~~.....+++++#@@@@@@@@@@@@@@###++###+.+..~~~~~~~~~~~~~~~~|
  +5.4km |~~~~~~~~~~~~~..+++###++#@@@@@@@@@@@@@###+++++####+..~~~~~~~~~~~~~~~~|
  +4.7km |~~~~~~~~~~~~..+##+...+@@@@@@@@@@@@###@#+.+####@###.~~~~~~~~~~~~~~~~~|
  +4.1km |~~~~~~~~~~......+..+#@@@@@@@@##@@##@#####@@@###@@##..~~~~~~~~~~~~~~~|
  +3.5km |~~~~~~~~~..+...~~+#++#@@@@@#######@@######@@########+..~~~~~~~~~~~~~|
  +2.8km |~~~~~~~~~.......~..++##@@@@###@@#####################@#..~~~~~~~~~~~|
  +2.2km |~~~~~~~~~~......~.+####@@@####@@##@####+####@@@##++##@@@+~~~~~~~~~~~|
  +1.5km |~~~~~~~~~~~~...~~~.+###@@@##+#####@@######@@@@@+#####@@@#~~~~~~~~~~~|
  +0.9km |~~~~~~~~~~~~.+.~~~#@####@###########@@@@@@@@@@@######@@@+~~~~~~~~~~~|
  +0.3km |~~~~~~~~~~~~.++...+#@@#@@########++++++##@@@@@@###+##@@@+~~~~~~~~~~~|
  -0.4km |~~~~~~~~~~~~~.+++...+##@@#########+..+###@@@@@@#########+.~~~~~~~~~~|
  -1.0km |~~~~~~~~~~~~~~~~~~~~.+#@@@############++#@@@@##@######@@+.~~~~~~~~~~|
  -1.7km |~~~~~~~~~~~~~~~~~~~~~+#@@@@###########@@@@@@#+#@####++++.~~~~~~~~~~~|
  -2.3km |~~~~~~~~~~~~.~~~~~~~~.+#@@######@@###@@@#@@#++##...~~~~~~~~~~~~~~~~~|
  -2.9km |~~~~~~~~~~~~~~~~~.~~~~~~.+#@@@@@@@@#@@@######+...~~~~~~~~~~~~~~~~~~~|
  -3.6km |~~~~~~~~~~~~~~~~~~..~~~~~..#@@@@@@@@@@####+#+..~~~~~~~~~~~~~~~~~~~~~|
  -4.2km |~~~~~~~~~~~~~~~~~..~~~~..~~.+##@@@@@@@#++##+.~~~~~~~~~~~~~~~~~~~~~~~|
  -4.9km |~~~~~~~~~~~~~~.....~~~~..~~~~~.+#@@@#+#@##+.~~~~~~~~~~~~~~~~~~~~~~~~|
  -5.5km |~~~~~.~~~~.~~~.+.+++##+....~~~~.++.++#@@#.~..~~~~~~~~~~~~~~~~~~~~~~~|
  -6.1km |~~~~~~~~~~.~~..+#@+++#@##++.....~.+#@@+....~~~~~~~~~~~~~~~~~~~~~~~~~|
  -6.8km |~~~~~~~~~~~~~.~.+++#++#++.+++#@#+.++..~~~..~~~~~~~~~.~..~~~~~~~~~~~~|
  -7.4km |~~~~~~~~~~~~~~~~~~.....~~~...+++....~~~~~~~~~~~~~~~~.~.~~~~~~~~~~~~~|
  -8.1km |~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~..~~~~..~~~~~~~~~~~~~~~~~~~~~~~~~~~~|
  -8.7km |~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~|
  -9.3km |~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~|
         |-12.3km                                                      +5.1km|
```

---

## 10. CLI Usage (`tools/navmesh_export.py`)

The archive defaults to `<--game-dir>\navmeshes.rpf` (`--game-dir` defaults to env `GTA6_DIR`, else `D:\Games\GTA6`); `export-obj` writes to `D:\GTA6-work\navmesh_export\<archive>_<selector>.obj` unless `-o` is given.

```powershell
# Inspect a tile by archive offset, grid coordinates, or the global flags=0x45 mesh
python tools/navmesh_export.py inspect --offset 0x03BFA6000
python tools/navmesh_export.py inspect --grid 195 299
python tools/navmesh_export.py inspect --global-mesh

# Export one or more tiles (or a grid rectangle, or the global mesh) to world-space .obj
python tools/navmesh_export.py export-obj --offset 0x03C097000 0x03BFA6000            # -> D:\GTA6-work\navmesh_export\navmeshes_3C097000_3BFA6000.obj
python tools/navmesh_export.py export-obj --grid-rect 194 295 196 297 --no-water      # -> ...\navmeshes_rect_194_295_196_297_nowater.obj
python tools/navmesh_export.py export-obj --global-mesh -o D:\GTA6-work\navmesh_export\americas_global.obj

# Full-archive streaming scan & ASCII minimap
python tools/navmesh_export.py grid-stats

# Re-run every check behind this document (archive pass + the 4 sample tiles)
python tools/navmesh_export.py verify
```

---

## Verification

All commands only read the game archive. Run them from the repo root. Outputs were captured to `D:\GTA6-work\T028a\` on 2026-11-24.

```powershell
# (1) Archive counts, flags/build_id distributions, totals, grid bounds, area, ASCII minimap (§1, §9)
python -B tools/navmesh_export.py grid-stats

# (2) Archive-wide header invariants + per-tile deep checks on 0x03BFA6000, 0x03C097000, 0x03C08F000, 0x174AF2000 (§1–§8)
python -B tools/navmesh_export.py verify

# (3) Special-link table (§7.1) restricted to the two tiles it cites
python -B tools/navmesh_export.py verify --skip-archive --offset 0x03BFA6000 0x03C097000

# (4) Per-tile header / CSplitArray example values (§2, §3) and grid lookup
python -B tools/navmesh_export.py inspect --offset 0x03BFA6000 --limit 0
python -B tools/navmesh_export.py inspect --grid 195 299 --limit 0

# (5) Heightmesh 1-to-1 pairing (§1 table)
python -B tools/heightmesh_export.py stats

# (6) Exports with AABB check
python -B tools/navmesh_export.py export-obj --offset 0x03C097000 0x03BFA6000 -o D:\GTA6-work\T028a\tiles.obj
python -B tools/navmesh_export.py export-obj --grid-rect 194 295 196 297 --no-water -o D:\GTA6-work\T028a\patch.obj
python -B tools/navmesh_export.py export-obj --global-mesh -o D:\GTA6-work\T028a\americas_global.obj

# (7) Offline unit tests (no game needed)
python -B -m unittest tests.test_navmesh_export
```

Results (summarised):

| Claim | Source | Result |
| :--- | :--- | :--- |
| File size | (2) | `6,707,512,496 B (6.71 GB, 6.25 GiB)` |
| 0DRP count / position | (1), (2) | `9,595`; first `0x000037000`, last `0x02ED47000` (11.7% of file) |
| CNavMesh counts | (1) | `27,629` total: world `27,482`, unique cells `24,480`, dynamic `146`, global `1`; all version `0x10015` |
| Flags distribution | (1) | `0x1: 35, 0x3: 3149, 0x7: 146, 0x9: 18791, 0xb: 5507, 0x45: 1` |
| Build IDs | (1), (2) | `0x09090516`: 24,474 tiles / 24,474 cells; `0x160E3132`: 3,003 / 940 (938 also primary); `0x0`: 147; `0x0F0E1B37`: 2; `0x1D07151C`, `0x18101739`, `0x0B0A2F1A`: 1 each (5 cells in total) |
| Dynamic invariants | (2) | all 146: `flags=0x07 navmesh_index=0x0 build_id=0x00000000` |
| Global mesh | (2), (4) | `@ 0x174AF2000 flags=0x45 verts=25,165 polys=14,200 extents=(17404.000, 23036.000, 29.6245)` |
| Totals | (1) | verts `138,041,624`; polys `124,768,101`; adj `493,024,006`; links `26,678,934` (index refs `26,902,935`); aux `6,246,890`; mem `13.11 GiB (14,074,108,160 B)` |
| Transform identity / uncompressed ptr 0 / aux even | (2) | `27,629/27,629`, `27,629/27,629`, `0` odd |
| Heightmesh pairing | (1), (5) | `27,482` heightmesh resources; `1:1 nav_idx pairing : EXACT MATCH` (24,480 unique each side) |
| Header example `0x03BFA6000` | (2), (4) | `page_map_ptr=0x500C6A40`, grid `(195, 295)`, verts `6,765`, polys `5,911`, adj `23,087`, links `3,710`, link indices `3,726`, aux `398`, mem `742,612 B (0xB54D4)` |
| CSplitArray chunks | (2), (4) | caps `2730/8192/1365/372`; chunk counts `3/3/17/16` on `0x03BFA6000`; all `full_chunks_at_cap=True starts_cumulative=True` |
| `--grid 195 299` resolves to | (4) | `@ 0x03C097000`, `flags=0x0B` |
| Vertex AABB | (2) | `6,765/6,765`, `2,281/2,281`, `1,360/1,360`, `25,165/25,165` |
| Vertex slices contiguous | (2) | `sum(num_verts) == adj_poly_count == vertex_indices`, `slice_gaps=0` on all 4 tiles |
| `short_minmax` rule | (2) | `5,847/5,911`, `1,965/2,029`, `1,279/1,343` (all 64 mismatches per tile are `0x8800`); global `1,754/14,200` |
| `poly[0]` bytes `0x03C097000` | (2) | identical to the §5 hex example |
| Adjacency agreement | (2) | `20,860/20,860`, `7,860/7,860`, `5,140/5,140`, `33,000/33,000` |
| Edge flags | (2) | see §6; boundary upper16 `{'0x40c8': 364}` / `{'0x3eb3': 292}` / `{'0x3eb3': 268}` |
| Special-link slices | (2) | `3,726` refs / 0 mismatches; `329` / 0 |
| Link geometry | (3) | §7.1 table |
| Aux pairs | (2) | `0x03BFA6000`: `398` records, `199 / 199` pairs with identical `world_pos` |
| Quadtree | (2) | `nodes=85 leaves=64 max_depth=3` on the 3 world tiles; global `2225 / 1669 / 9`; `leaf_reserved_nonzero=0` on all 4 |
| Grid bounds / area / minimap | (1) | X `[160, 295]` → `[-12288 m, +5120 m]` (17.408 km); Y `[179, 358]` → `[-9856 m, +13184 m]` (23.040 km); `24,480 tiles = 401.08 km^2`; the minimap output is identical to §9 (`diff` of the 37 lines: no differences) |
| Exports | (6) | `2 tile(s), 9,046 vertices, 7,729 faces`; `9 tile(s), 70,152 vertices, 56,185 faces`; `1 tile(s), 25,165 vertices, 14,200 faces`; all `AABB_check=PASS` |

Scope: the per-tile claims (§3–§8) are checked only on the 4 sample tiles, not across the whole archive. The archive-wide claims are the rows backed by (1), the archive pass of (2), or (5).

## Open questions

- **Global mesh `TShortMinMax`:** the world-tile rule fits only `1,754/14,200` polygons of the `flags=0x45` mesh, where the quantization step is ~`0.27 m`. Its exact rounding is unknown.
- **`0x8800` stitch polygons:** why their stored `min_x` is one metre below the vertex bound, and why they are not the trailing block on `0x03BFA6000`.
- **Cross-tile special-link `z`:** endpoints in a neighbour tile are dequantized with the *own* tile's `z` origin and extent. **Hypothesis:** correct only when both tiles share a `z` range. Unverified.
- **`link_type` 1 and 2** do not occur on the sample tiles. An archive-wide link-type histogram, which needs every tile decompressed, is not implemented yet.
- Archive-wide versions of the per-tile checks: water bit absent on all `flags=0x03` tiles, adjacency agreement, slice integrity.
- Meaning of the per-tile constant upper 16 bits of `0x20` boundary edges, and of the 9,595 `0DRP` resources.
