# RAGE 9 Navigation Mesh Format (`CNavMesh` v0x00010015) & `americas` World Grid Survey

This document specifies the binary layout of RAGE 9's `CNavMesh` (`version = 0x00010015`) resources stored in `d:\Games\GTA6\navmeshes.rpf` (6.71 GB), together with a complete full-archive survey of the `americas` 512 × 512 navigation grid.

Companion CLI tool: [tools/navmesh_export.py](../tools/navmesh_export.py) (`inspect`, `export-obj`, `grid-stats`).

---

## 1. Archive Overview (`d:\Games\GTA6\navmeshes.rpf`)

Every `CNavMesh` is stored as a virtual-only RAGE 9 RSC resource at a `0x1000` (4 KB) boundary: 16 zero bytes followed at `+0x10` by one or more 16-byte-aligned zlib (`78 DA`) chunks (no physical GPU segment).

Scanning the entire **6.71 GB** archive (`6,710,886,400` B; ~4.9 s via `navmesh_export.py grid-stats`) yields:

| Resource Type | Count | Notes |
| :--- | ---: | :--- |
| `0DRP` Par Resource Dictionary | **9,595** | Navigation metadata in early archive (~0%–10%) |
| `CNavMesh` (`0x00010015`) — World Tiles | **27,482** | 128 m × 128 m tiles across **24,480** unique `(grid_x, grid_y)` cells |
| `CNavMesh` (`0x00010015`) — Dynamic / Vehicle | **146** | `flags = 0x07`, `navmesh_index = 0`, `build_id = 0` (boats, yachts, trains, trucks) |
| `CNavMesh` (`0x00010015`) — Global Hierarchical | **1** | `@ 0x174AF2000`, `flags = 0x45`, spans `17.404 km × 23.036 km` (`25,165` v, `14,200` p) |
| Paired `CNavMeshHeightMesh` (`.yhm`) | **27,482** | Exact 1-to-1 pairing with world tiles (`version = 8`, 128 × 128 heightfield, 85 quadtree nodes) |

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
| `0x01` | `COMPRESSED_VERTS` | 35 | Flat inland world tiles (no water, no special links) |
| `0x03` | `COMPRESSED_VERTS \| HAS_SPECIAL_LINKS` | 3,149 | Inland world tiles with climbs/drops/vaults |
| `0x07` | `COMPRESSED_VERTS \| HAS_SPECIAL_LINKS \| IS_DYNAMIC` | 146 | Dynamic / vehicle navmeshes |
| `0x09` | `COMPRESSED_VERTS \| HAS_WATER` | 18,791 | Open ocean / water-only world tiles |
| `0x0B` | `COMPRESSED_VERTS \| HAS_SPECIAL_LINKS \| HAS_WATER` | 5,507 | Coastal / canal / pool tiles (both land links & water) |
| `0x45` | `COMPRESSED_VERTS \| IS_DYNAMIC \| IS_HIERARCHICAL` | 1 | Global world-wide low-res navmesh (`17.404 km × 23.036 km`) |

| `build_id` | Count | Unique Cells | Notes |
| :--- | ---: | ---: | :--- |
| `0x09090516` | **24,474** | 24,474 | Primary `americas` world grid |
| `0x160E3132` | **3,003** | 940 | Multi-layer / interior / swap overrides (938 overlap primary, ~3.2 tiles/cell) |
| `0x00000000` | **147** | — | All 146 dynamic vehicle meshes + 1 global hierarchical mesh |
| Other (`0x0F0E1B37`, `0x1D07151C`, `0x18101739`, `0x0B0A2F1A`) | **5** | 5 | Individual patched tiles |

---

## 2. `CNavMesh` Header (`0x00..0xEF`, 240 Bytes)

Verified on `@ 0x03C08F000` (water, `flags=0x09`), `@ 0x03C097000` (coastal, `flags=0x0B`), `@ 0x03BFA6000` (urban/land, `flags=0x03`), and `@ 0x174AF2000` (global, `flags=0x45`):

| Offset | Size | Type | Field | Verified Example (`@ 0x03BFA6000`) |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` on disk |
| `0x08` | 8 | `ptr64` | `page_map_ptr` | `0x500C6970` |
| `0x10` | 4 | `uint32` | `flags` | `0x00000003` (`bit0`: compressed verts, `bit1`: special links, `bit2`: dynamic, `bit3`: water, `bit6`: hierarchical) |
| `0x14` | 4 | `uint32` | `version` | **`0x00010015`** (`1.21`) |
| `0x20` | 64 | `Mat34V` | `transform` | Identity `4×4` (`(1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,0)`) across all 27,629 resources |
| `0x60` | 12 | `float[3]` | `aabb_extents` | `(128.0, 128.0, 11.999817)` — exact `(tmax - tmin)` |
| `0x70` | 8 | `ptr64` | `compressed_verts_ptr` | `CSplitArray<TCompressedVertex>` (`6` B/elem) |
| `0x78` | 8 | `ptr64` | `uncompressed_verts_ptr` | `0` (all meshes use compressed vertices) |
| `0x80` | 8 | `ptr64` | `vertex_indices_ptr` | `CSplitArray<uint16>` (`2` B/elem) |
| `0x88` | 8 | `ptr64` | `adj_polys_ptr` | `CSplitArray<TAdjPoly>` (`12` B/elem) |
| `0x90` | 4 | `uint32` | `adj_poly_count` | `23,087` (equals `vertex_indices.total_count`) |
| `0x98` | 8 | `ptr64` | `polys_ptr` | `CSplitArray<TNavMeshPoly>` (`44` B/elem) |
| `0xA0` | 8 | `ptr64` | `sector_tree_ptr` | `CNavMeshQuadTree*` root node (`96` B) |
| `0xA8` | 8 | `ptr64` | `special_links_ptr` | `CSpecialLinkInfo*` (`32` B/elem, count at `+0xD4`) |
| `0xB0` | 8 | `ptr64` | `special_link_indices_ptr` | `uint16*` indirection table (count at `+0xD8`) |
| `0xB8` | 8 | `ptr64` | `aux_records_ptr` | Paired world-space obstacle/cover records (`96` B/elem, count at `+0xDC`) |
| `0xC0` | 4 | `uint32` | `num_vertices` | `6,765` |
| `0xC4` | 4 | `uint32` | `num_polys` | `5,911` |
| `0xC8` | 4 | `uint32` | `navmesh_index` | `0x024EC3` -> `grid = (195, 295)` |
| `0xCC` | 4 | `uint32` | `total_memory_size` | `0x000B54D4` (`742,612` B) |
| `0xD4` | 4 | `uint32` | `num_special_links` | `3,710` |
| `0xD8` | 4 | `uint32` | `num_special_link_indices` | `3,726` |
| `0xDC` | 4 | `uint32` | `num_aux_records` | `398` (always even — stored in world-position pairs) |
| `0xE8` | 4 | `uint32` | `build_id` | `0x09090516` |

---

## 3. `CSplitArray` Chunked Storage (`0x30` Bytes)

All four geometry arrays (`compressed_verts`, `vertex_indices`, `adj_polys`, `polys`) are stored in `CSplitArray<T>` containers that split contiguous data into **16 KB (`0x4000` B) chunks** so RSC page allocation stays fragmented-friendly:

| Offset | Size | Type | Field | Notes |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `type_tag` | Non-zero runtime type/vtable tag (e.g. `0x141264AB8` for verts, `0x141264AD8` for polys) |
| `0x08` | 4 | `uint32` | `total_count` | Total number of elements across all chunks |
| `0x10` | 8 | `ptr64` | `chunks_ptr` | Pointer to array of `chunk_count` **16-byte** descriptors `{ptr64 data_ptr, uint32 elem_count, uint32 pad}` |
| `0x18` | 8 | `ptr64` | `start_indices_ptr` | Pointer to `uint32[chunk_count]` cumulative start index per chunk (`0, cap, 2*cap, ...`) |
| `0x20` | 4 | `uint32` | `chunk_count` | Number of 16 KB chunks |

Observed per-chunk capacities (`floor(16384 / sizeof(T))`):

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

- **Verification**: Across all tested tiles (`0x03C097000`, `0x03BFA6000`, `0x174AF2000`), 100% of dequantized vertices fall inside `[tree.aabb_min, tree.aabb_max]` within `0.001 m`, and 100% of polygon vertex bounds (`2,029 / 2,029` on `0x03C097000`) match each polygon's integer `TShortMinMax` with zero mismatches.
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
| `0x08` | 4 | `uint32` | `flags0` | Primary flags: `bit 0` (`0x01`) standard/walkable, `bit 3` (`0x08`) boundary/isolated, **`bit 7` (`0x80`) `POLY_IS_WATER`** (100% absent on `flags=0x03` land tiles, dominant on `flags=0x09` ocean tiles). |
| `0x0C` | 12 | `int16[6]` | `short_minmax` | `TShortMinMax`: `(min_x, max_x, min_y, max_y, min_z, max_z)` in integer world meters. |
| `0x18` | 2 | `uint16` | `flags1` | Extended flags (ped/shelter/pavement/interior). `0x8800` (bits 11 & 15) marks trailing tile-boundary stitching polygons (`nverts = 2` or `3`, omitted from quadtree leaves). |
| `0x1A` | 2 | `uint16` | `flags2` | Surface/water-depth/ped-density flags (`bits 1..3` on water polys; `bit 9` on urban pavement/road polys). |
| `0x1C` | 2 | `uint8[2]` | `centroid_xy` | Quantized `(cx, cy)` in `[0..255]` within `short_minmax` XY box. |
| `0x1E` | 2 | `uint16` | `pad` | Always `0`. |
| `0x20` | 4 | `uint32` | `special_link_slice` | `num_special_links = val & 0x3F` (bits 0..5), `first_special_link_idx = (val >> 6) & 0xFFFF` (bits 6..21, index into `uint16 m_SpecialLinksIndices[]`), `bits 22..31` = extra flags. Verified 0 mismatches against `from_poly`/`to_poly` on all links. |
| `0x24` | 4 | `uint32` | `cover_ped_flags` | Low nibble (`bits 0..5`) + byte `+0x25` (`bits 8..15`, 8-octant cover/clearance mask). |
| `0x28` | 4 | `uint32` | `audio_surface_flags` | Zero on all water polygons; non-zero on land polygons (material/audio/ped attributes). |

---

## 6. `TAdjPoly` (`12` Bytes = `0x0C`)

Indexed 1-to-1 with `vertex_indices`: for polygon edge `k` connecting `v[first + k]` to `v[first + (k+1) % nverts]`, `adj_polys[first + k]` describes the adjacent polygon across that edge. Verified 100% shared-edge agreement on `0x03BFA6000`.

| Offset | Size | Type | Field | Description |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 4 | `uint32` | `adj_navmesh_index` | Target `navmesh_index`, or `0xFFFFFFFF` if no adjacent polygon |
| `0x04` | 2 | `uint16` | `adj_poly_index` | Target polygon index, or `0xFFFF` if none |
| `0x06` | 1 | `uint8` | `free_space_a` | Clearance around vertex (`0xFF` = unobstructed in open terrain/water) |
| `0x07` | 1 | `uint8` | `free_space_b` | Clearance beyond edge (`0xFF` = unobstructed) |
| `0x08` | 4 | `uint32` | `edge_flags` | `bit 1` (`0x02`): unwalkable/drop/wall boundary (100% `no_adj`); `bit 3` (`0x08`): open tile boundary (`no_adj`); `bit 4` (`0x10`): walkable/external; **`bit 5` (`0x20`) + upper `0x40C8` (`0x40C80030`/`32`/`38`)**: 100% on 128 m tile boundary. |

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

Observed `link_type = (flags >> 20) & 0xF` semantics (verified on `0x03BFA6000` & `0x03C097000`):

| Type | Name | Observed `dz` (`p2.z - p1.z`) | Observed `dxy` |
| :---: | :--- | :--- | :--- |
| `1`, `2` | `LADDER` / vertical climb | Vertical climb / ladder links | Short horizontal |
| `3` | `CLIMB_OVER_VAULT` | Avg `+0.01 m` (same elevation) | `0.65..1.91 m` (avg `1.01 m`) |
| `4` | `CLIMB_UP` | Avg `+0.95 m` (up to `+3.38 m`) | `0.58..1.95 m` |
| `5` | `DROP_DOWN` | 100% negative: `-11.32..-0.01 m` (avg `-4.18 m`) | `0.03..2.0 m` |
| `6` | `JUMP_GAP` | `-5.10..+2.15 m` (avg `-0.82 m`) | `>= 1.38 m` |

### 7.2 `m_SpecialLinksIndices` (`+0xB0`, `uint16[]`)

Indirection array of `uint16` indices into `CSpecialLinkInfo[]`, sliced per polygon by `TNavMeshPoly.special_link_slice` (`+0x20`).

### 7.3 Auxiliary World-Space Records (`+0xB8`, 96 Bytes = `0x60`)

Present on urban and coastal tiles (`num_aux_records` at `+0xDC` is always even). Each 96-byte record starts with `{+0x00: uint64 hash, +0x08: float[3] world_pos, +0x14: uint8 offset, +0x15: uint8 count, +0x16..0x55: int16[] local offsets}`. Records appear in world-position pairs (identical `float[3] world_pos` on consecutive even/odd entries).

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

Typical 128 m × 128 m tile tree: **depth 3**, **85 nodes** (`1 + 4 + 16 + 64`), **64 leaves** (each leaf = 16 m × 16 m).

### `CNavMeshQuadTreeLeafData` (`0x20` = 32 Bytes)

| Offset | Size | Type | Field | Description |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 8 | `ptr64` | `reserved_00` | `0` across sampled tiles |
| `0x08` | 8 | `ptr64` | `poly_indices_ptr` | `uint16[num_polys]` polygon indices intersecting this leaf |
| `0x10` | 8 | `uint64` | `reserved_10` | `0` across sampled tiles |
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

```powershell
# Inspect a tile by archive offset, grid coordinates, or the global flags=0x45 mesh
python tools/navmesh_export.py inspect d:\Games\GTA6\navmeshes.rpf --offset 0x03BFA6000
python tools/navmesh_export.py inspect d:\Games\GTA6\navmeshes.rpf --grid 195 299
python tools/navmesh_export.py inspect d:\Games\GTA6\navmeshes.rpf --global-mesh

# Export one or more tiles (or a grid rectangle, or the global mesh) to world-space .obj
python tools/navmesh_export.py export-obj d:\Games\GTA6\navmeshes.rpf --offset 0x03C097000 0x03BFA6000 -o $env:TEMP\tiles.obj
python tools/navmesh_export.py export-obj d:\Games\GTA6\navmeshes.rpf --grid-rect 194 295 196 297 --no-water -o $env:TEMP\patch.obj
python tools/navmesh_export.py export-obj d:\Games\GTA6\navmeshes.rpf --global-mesh -o $env:TEMP\americas_global.obj

# Full-archive streaming scan & ASCII minimap (~5s for 6.71 GB)
python tools/navmesh_export.py grid-stats d:\Games\GTA6\navmeshes.rpf
```
