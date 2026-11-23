# RAGE 9 `CNavMeshHeightMesh` (`.yhm`), `+0xB8` Dynamic Obstacles & `TNavMeshPoly` `+0x24`/`+0x28` Specification

This document specifies three companion navigation structures stored in `d:\Games\GTA6\navmeshes.rpf` (6.71 GB):

1. **`CNavMeshHeightMesh` (`.yhm`)** — SwissTable-backed Sparse Voxel Octree (SVO) height & air-clearance fields paired 1:1 with all **27,482** world `CNavMesh` tiles.
2. **`CNavMesh` `+0xB8` Auxiliary Records (`96` B)** — Binary-searchable, paired outer-8-gon / inner-4-gon Q8.8 dynamic-obstacle footprints (**6,246,890** records = **3,123,445** pairs across the archive).
3. **`TNavMeshPoly` `+0x24` and `+0x28` Bitfields** — `CSplitArray` chunk self-index (`poly_idx // 372`), local tactical attribute byte, water-depth flags, and surface/ledge/shoreline semantic flags.

Companion CLI tool: [tools/heightmesh_export.py](../tools/heightmesh_export.py) (`inspect-yhm`, `inspect-aux`, `poly-flags`, `stats`, `export-obj`).

---

## 1. `CNavMeshHeightMesh` (`.yhm`) — SwissTable-Backed Sparse Voxel Octree

All **27,482** `.yhm` resources live in the tail of `navmeshes.rpf` (`0x174BCE000 .. 0x18FC70000`) as virtual-only RAGE 9 RSC resources (`0x1000`-aligned, 16 zero bytes + zlib chunks).

> [!NOTE]
> Earlier header scans noted `0x08` at `+0x10` on the first water tile (`@ 0x174BCE000`) and tentatively called it "version 8". Full-archive verification proves `+0x10` is actually **`num_groups`** (a power-of-2 SwissTable group count: `8` for flat ocean tiles, up to `2048` for dense urban tiles), not a format version.

### 1.1 Full-Archive Pairing & Scale (`heightmesh_export.py stats`)

| Metric | Value |
| :--- | ---: |
| World `CNavMesh` tiles (`0x00010015`) | **27,482** (`24,480` unique `nav_idx`) |
| `CNavMeshHeightMesh` (`.yhm`) tiles | **27,482** (`24,480` unique `nav_idx`) |
| Exact 1:1 `nav_idx` multiset match (incl. multi-layer overrides) | **PASS** (0 mismatches) |
| Total SVO nodes (`num_entries`) | **53,835,068** |
| Total SwissTable groups (`16` slots/group) | **5,527,280** (`88,436,480` slots, **60.9%** avg load) |
| `dims` distribution (m³) | `128³`: 16,487 · `256³`: 7,466 · `512³`: 866 · `1024³`: 2,662 · `4096³`: 1 |
| `num_groups` distribution | `8`: 12,778 · `16`: 184 · `32`: 377 · `64`: 356 · `128`: 54 · `256`: 7,131 · `512`: 6,263 · `1024`: 338 · `2048`: 1 |

### 1.2 Header Layout (`0x00..0x5F`, 96 Bytes)

Hex example — flat ocean tile `@ 0x174BCE000` (`nav_idx = 0x166A0`, `grid = (160, 179)`):
```text
+0x00: 00 00 00 00 00 00 00 00  40 0A 00 50 00 00 00 00  | vtable=0, page_map=0x50000A40
+0x10: 08 00 00 00 55 00 00 00  60 00 00 50 00 00 00 00  | num_groups=8, num_entries=85, p_groups=0x50000060
+0x20: E0 08 00 50 00 00 00 00  80 00 00 00 80 00 00 00  | p_values=0x500008E0, dim_x=128, dim_y=128
+0x30: 80 00 00 00 A0 66 01 00  00 00 00 00 00 00 00 00  | dim_z=128, navmesh_index=0x000166A0
+0x40: 00 00 40 C6 00 00 1A C6  00 00 00 00 00 00 00 00  | origin=(-12288.0, -9856.0, 0.0, 0.0)
+0x50: 55 00 00 00 00 00 00 00  00 00 00 00 00 00 00 00  | num_values=85 (=num_entries), pad[12]=0
```

Hex example — dense coastal/urban `256³` tile `@ 0x18CDEC000` (`nav_idx = 0x21AFE`, `grid = (254, 269)`):
```text
+0x00: 00 00 00 00 00 00 00 00  F0 5D 02 50 00 00 00 00  | vtable=0, page_map=0x50025DF0
+0x10: 00 02 00 00 62 0F 00 00  60 00 00 50 00 00 00 00  | num_groups=512, num_entries=3938, p_groups=0x50000060
+0x20: 60 20 02 50 00 00 00 00  00 01 00 00 00 01 00 00  | p_values=0x50022060, dim_x=256, dim_y=256
+0x30: 00 01 00 00 FE 1A 02 00  00 00 00 00 00 00 00 00  | dim_z=256, navmesh_index=0x00021AFE
+0x40: 00 00 80 C3 00 00 D0 44  00 00 00 C3 00 00 00 00  | origin=(-256.0, 1664.0, -128.0, 0.0)
+0x50: 62 0F 00 00 00 00 00 00  00 00 00 00 00 00 00 00  | num_values=3938, pad[12]=0
```

| Offset | Size | Type | Field | Description |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `vtable` | `0` on disk |
| `0x08` | 8 | `ptr64` | `page_map_ptr` | RSC page map pointer |
| `0x10` | 4 | `uint32` | `num_groups` | Number of 272-byte SwissTable SIMD groups (always a power of 2: `8..2048`) |
| `0x14` | 4 | `uint32` | `num_entries` | Total occupied SVO nodes in the hash table |
| `0x18` | 8 | `ptr64` | `p_groups` | Pointer to `num_groups` × 272-byte SwissTable groups (always `0x50000060`) |
| `0x20` | 8 | `ptr64` | `p_values` | Pointer to `num_entries` × 4-byte node payload array (`0x60 + num_groups * 272`) |
| `0x28` | 12 | `uint32[3]` | `dims` | Root octree cube extent `(dx, dy, dz)` in meters (always cubic power of 2: `128..4096`) |
| `0x34` | 4 | `uint32` | `navmesh_index` | Exact `CNavMesh.navmesh_index` (`grid_x = idx & 0x1FF`, `grid_y = (idx >> 9) & 0x1FF`) |
| `0x40` | 16 | `vec4` | `origin` | World-space root octree minimum corner `(ox, oy, oz, 0.0)` |
| `0x50` | 4 | `uint32` | `num_values` | Always equals `num_entries` (`0` mismatches across all 27,482 tiles) |
| `0x54` | 12 | `byte[12]` | `pad` | Always `0` across all 27,482 tiles |

### 1.3 SwissTable Group Layout (`272` Bytes = `0x110`)

Each of the `num_groups` buckets at `p_groups` is a 16-way SIMD SwissTable group:
- `+0x00..+0x0F` (`uint8[16] ctrl`): `0x80` = empty slot; `0x00..0x7F` = 7-bit H2 hash tag for an occupied slot.
- `+0x10..+0x10F` (`{uint64 locational_code, uint64 value_index}[16]`): Key/value slots (`16 × 16 = 256` B). `value_index` indexes `p_values[0 .. num_entries - 1]`.

### 1.4 Hashed Octree Locational Code & Axis Mapping

Each `locational_code` is a standard sentinel-bit Morton code:
- Root node = `1` (`depth = 0`).
- Child `c` (`0..7`) of node `k` = `(k << 3) | c`, so `depth = (code.bit_length() - 1) // 3`.
- Leaf resolution is **4.0 m** (`depth = 5` for `128³`, `depth = 6` for `256³`, etc.); flat ocean tiles terminate at `depth = 3` (`16 m`, `1 + 4 + 16 + 64 = 85` nodes).

Exhaustive permutation/flip verification against paired `CNavMesh` terrain proves the exact 3-bit octant convention (`perm=(1,0,2), flip=(1,1,1)`):
- **`bit 0`** = `!Y` (`0` → `+Y` high half, `1` → `-Y` low half)
- **`bit 1`** = `!X` (`0` → `+X` high half, `1` → `-X` low half)
- **`bit 2`** = `!Z` (`0` → `+Z` high half, `1` → `-Z` low half)

### 1.5 4-Byte Node Payload (`p_values[value_index]`, `uint8[4] = (b0, b1, b2, b3)`)

| `b0` | Role | `b1` | `b2` | `b3` | Observed Depths & Semantics |
| :---: | :--- | :--- | :--- | :---: | :--- |
| `0` | Internal node / ocean / solid | `0xFF` | `0` | `0` | 100% of internal nodes, all 64 leaves of flat ocean tiles, and ~16–18 below-ground 8 m leaves on land tiles |
| `1` | Air / vertical clearance leaf | `0` (land air), `7/11/13/15` (water volume) | `0, 2, 4, 6` | `0` | Spans from immediately above surface up to sky (`z = +128 m`); `b2 >> 1` (`0..3`) encodes ascending vertical clearance altitude bands |
| `3` | **Surface / heightfield leaf** | `(h4 << 3) \| submerged` | `0` | `0` | Always finest **4 m** leaf. **`h4 = b1 >> 3`** (`0..15`) encodes sub-voxel surface Z in **0.25 m** steps: `z_surf = box.z0 + h4 * 0.25`. **`b1 & 1`** = `1` iff underwater (`z <= 0 m`) |

### 1.6 World-Space Alignment Residuals vs. Paired `CNavMesh`

Comparing every `CNavMesh` vertex `(vx, vy, vz)` against the nearest `b0 == 3` surface leaf `z_surf` in the same 4 m XY cell:

| Tile (`nav_idx`) | Type | `dims` | Matched Verts | Median `vz - z_surf` | Median `\|vz - z_surf\|` | Notes |
| :--- | :--- | :---: | ---: | ---: | ---: | :--- |
| `0x22CD7` (`215, 278`) | Inland hill | `128³` | `2,402 / 2,402` (100%) | `-0.350 m` | `0.350 m` | Terrain slopes; `z_surf` tracks max height in 4 m cell |
| `0x24EC3` (`195, 295`) | Urban | `128³` | `6,765 / 6,765` (100%) | `-0.150 m` | `0.200 m` | Street-level match `0.20 m`; rooftops cause negative tail |
| `0x1DCF3` (`243, 238`) | Urban / hill | `128³` | `10,271 / 10,271` (100%) | `-0.901 m` | `0.950 m` | Dense buildings/overhangs above street navmesh |
| `0x21AFE` (`254, 269`) | Coastal | `256³` | `8,652 / 8,652` (100%) | `-0.200 m` | `0.400 m` | `b1 & 1 == 1` cleanly separates 257 seabed leaves (`[-8..0] m`) from 845 land leaves (`[0..20] m`) |

---

## 2. `CNavMesh` `+0xB8` Auxiliary Records (`96` Bytes = `0x60`)

Present on urban, inland, and coastal tiles (**6,246,890** records = **3,123,445** pairs across `navmeshes.rpf`). These are **pre-baked dynamic/breakable obstacle footprints** (props, fences, trees, utility poles, dumpsters, bollards) stored as **sorted-by-GUID pairs** so the runtime pathfinder can binary-search a broken/moved entity's `uint64` GUID and toggle its navmesh cutout in O(log N).

### 2.1 Verified Invariants (124 Diverse Tiles, 18,896 Records / 9,448 Pairs)

- **100% Paired (`same_pos = 9,448/9,448`, `same_guid = 9,448/9,448`)**: Every even record `rec[2k]` and odd record `rec[2k+1]` share identical `guid` and `float[3] world_pos`.
- **100% Sorted Ascending by `uint64 guid` (`124/124` tiles)**: `guid == 0` entries (`11.2%`) appear first, followed by strictly non-decreasing 64-bit entity hashes.
- **100% Outer-8-gon / Inner-4-gon Pairs**:
  - Even (`rec[2k]`): `num_verts = 8` (`9,448/9,448`) — ped-radius-expanded chamfered 8-gon, expanded outward from the inner 4-gon by **median `128.0` units = `0.50 m` in Q8.8** (`128 / 256`).
  - Odd (`rec[2k+1]`): `num_verts = 4` (`9,448/9,448`) — raw unexpanded 4-vertex OBB footprint.
- **100% Strictly Positive Height (`z_above + z_below > 0` on `18,896/18,896`)** and **100% Zero Tail Padding (`+0x5A..+0x5F == 0`)**.

### 2.2 Exact 96-Byte Struct Layout

Hex example (`@ 0x03BFA6000`, `rec[4]` & `rec[5]`, `guid = 0x007ABAAF257DD818`, `8.23 m × 1.41 m × 2.09 m` wall/container):
```text
rec[4] (outer 8-gon):
  +0x00: 18 D8 7D 25 AF BA 7A 00  | guid = 0x007ABAAF257DD818
  +0x08: 00 49 EF C5 5E 6C 9D 45  | pos.x = -7672.938, pos.y = 5037.469
  +0x10: 5D EB 9E 40 00 08        | pos.z = 4.966, flags = 0x00, num_verts = 8
  +0x16: 28 FD 47 FC ... F4 FC    | 8 x (int16 dx, int16 dy) in Q8.8 meters (/ 256.0)
  +0x56: 74 01 A4 00 00 00 00 00 00 00 | z_above = +372 (+1.45m), z_below = +164 (-0.64m), pad[6] = 0

rec[5] (inner 4-gon):
  +0x00: 18 D8 7D 25 AF BA 7A 00  | guid = 0x007ABAAF257DD818
  +0x08: 00 49 EF C5 5E 6C 9D 45  | pos = (-7672.938, 5037.469, 4.966)
  +0x14: 08 04                    | flags = 0x08 (IS_INNER_OBB), num_verts = 4
  +0x56: 69 01 98 00 00 00 00 00 00 00 | z_above = +361 (+1.41m), z_below = +152 (-0.59m), pad[6] = 0
```

| Offset | Size | Type | Field | Description |
| :--- | ---: | :--- | :--- | :--- |
| `0x00` | 8 | `uint64` | `entity_guid` | Entity/prop GUID hash (sorted ascending across array for binary search; `0` for static/unindexed) |
| `0x08` | 12 | `float[3]` | `world_pos` | World-space center `(x, y, z)`; `pos.z` aligns with underlying `CNavMesh` surface within `~0.01–0.10 m` |
| `0x14` | 1 | `uint8` | `flags` | `0x00` (92.5% of outer 8-gons), `0x04` (7.5% of outer 8-gons), **`0x08`** (100% of inner 4-gons: `IS_UNEXPANDED_INNER`) |
| `0x15` | 1 | `uint8` | `num_verts` | Number of 2D vertices (`8` for even outer expanded polygon, `4` for odd inner OBB; max capacity `16`) |
| `0x16` | 64 | `int16[32]` | `local_xy_q88` | Up to 16 `(dx, dy)` pairs in **Q8.8 meters**: `wx = pos.x + dx / 256.0`, `wy = pos.y + dy / 256.0` |
| `0x56` | 2 | `int16` | `z_above_q88` | Vertical extent **above** `pos.z` in Q8.8 meters: `z_max = pos.z + z_above_q88 / 256.0` |
| `0x58` | 2 | `int16` | `z_below_q88` | Vertical extent **below** `pos.z` in Q8.8 meters: `z_min = pos.z - z_below_q88 / 256.0` |
| `0x5A` | 6 | `byte[6]` | `pad` | Always `0` |

> [!TIP]
> Notice why both `z_above` and `z_below` increase by the same positive delta (`+1..+65` Q8.8 units) from the inner 4-gon (`rec[2k+1]`) to the outer 8-gon (`rec[2k]`): expanding the vertical interval `[z_min, z_max]` symmetrically upward and downward increases both `z_max - pos.z` (`z_above`) and `pos.z - z_min` (`z_below`).

---

## 3. `TNavMeshPoly` `+0x24` and `+0x28` Bitfields

Correlated across **200 diverse world tiles (788,473 polygons)** plus **160 primary/override/dynamic tiles (~1.02M polygons)**:

### 3.1 Field `+0x24` (`uint32`)

| Bits | Mask | Type | Verified Semantics |
| :---: | :--- | :--- | :--- |
| `0..7` | `0x000000FF` | `uint8` | **`split_chunk_idx = poly_idx // 372`** — Exact `CSplitArray<TNavMeshPoly>` 16 KB chunk index (`0` mismatches across all verified tiles), enabling O(1) polygon-index recovery from a raw `TNavMeshPoly*` pointer |
| `8..15` | `0x0000FF00` | `uint8` | **Per-polygon local tactical/cover attribute** (`0` on 100% of pure ocean polys; low neighbor agreement `12.7%–19.3%`; higher values correlate monotonically with rising `HasSL%` `9.6%→21.9%`, rising `NoAdj%` `4.9%→13.3%`, and shrinking area `5.1→2.3 m²`) |
| `16..20` | `0x001F0000` | — | Unused (`0` across all 788,473 polys) |
| `21` | `0x00200000` | `bool` | **`WATER_SHALLOW`** — **100.0% water**, `AvgArea = 5.7 m²`, `NoAdj = 1.0%` (mutually exclusive with bit 22) |
| `22` | `0x00400000` | `bool` | **`WATER_DEEP`** — **100.0% water**, `AvgArea = 14.1 m²`, `NoAdj = 0.0%` (mutually exclusive with bit 21) |
| `23..31` | `0xFF800000` | — | Unused (`0` across all 788,473 polys) |

### 3.2 Field `+0x28` (`uint32`)

Zero on 100% of pure ocean (`flags=0x09`) and dynamic vehicle tiles; active on **31.6%** of primary urban (`flags=0x03`) and **41.9%** of override (`build_id=0x160E3132`) polygons:

| Bits | Mask | Pct (788k) | Water% | HasSL% | AvgArea | AvgZ | NoAdj% | Neighbor Agree | Verified Semantics |
| :---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `0` | `0x00000001` | `11.0%` | `0.8%` | `0.3%` | `1.9 m²` | `7.3 m` | `3.0%` | `40%–49%` | `b0_active` (100% set whenever `byte 0 != 0`) |
| `1..3` | `0x0000000E` | `11.0%` | `0.9%` | `0.3%` | `1.8 m²` | `7.1 m` | `3.0%` | `40%–49%` | 3-bit urban surface/ped sub-attribute (`1..4`) |
| `6..7` | `0x000000C0` | `4.5%` | `0.8%` | `0.2%` | `1.9 m²` | `7.3 m` | `3.7%` | `40%–49%` | 2-bit urban surface/material modifier (`0..2`) |
| `8, 11..13` | `0x00003900` | `0.9%` | `0.0%` | `0.3%` | `1.5 m²` | `5.5 m` | `4.5%` | **`76%–88%`** | Contiguous zone/audio-room or ped-density band (`(u28 >> 11) & 7` in `1..4`, rare `bit 8`) |
| `17..18` | `0x00060000` | `0.5%` | `0.0%` | `3.5%` | **`10.0 m²`** | `8.5 m` | **`0.4%`** | **`70%–76%`** | **Road / wide pavement** (`99%+` co-occurs with `flags1 & 0x2000`, flat `slope = 0.30`) |
| `19` | `0x00080000` | `1.4%` | `0.0%` | **`42.8%`** | `2.3 m²` | `13.2 m` | `17.0%` | **`70%–76%`** | **Climb / drop-off ledge** (`CSpecialLinkInfo`: `DROP_DOWN` 6,455, `CLIMB_UP` 1,984) |
| `20` | `0x00100000` | `0.1%` | `0.0%` | `1.8%` | `6.1 m²` | `14.5 m` | `0.4%` | **`70%–76%`** | **Shelter / covered vault zone** (`100%` co-occurs with `flags2 = 0x0800` on `0x21AFE`; `CLIMB_OVER_VAULT` 753) |
| `22` | `0x00400000` | `0.5%` | `0.0%` | **`39.4%`** | `4.6 m²` | **`20.6 m`** | `20.0%` | **`70%–76%`** | **High elevated / rooftop ledge** (highest `AvgZ`; `DROP_DOWN` 8,982, `CLIMB_UP` 7,063) |
| `23` | `0x00800000` | `0.2%` | **`100.0%`** | `0.6%` | `4.3 m²` | `0.5 m` | **`61.8%`** | — | **Shoreline / water-land boundary edge** (`100%` `flags2 = 0x0008`) |
| `24..31` | `0xFF000000` | `0.0%` | — | — | — | — | — | — | Unused (`0` across all 788,473 polys) |

---

## 4. CLI Usage (`tools/heightmesh_export.py`)

```powershell
# Inspect a .yhm heightmesh SVO and verify Z residuals against its paired CNavMesh
python -B tools/heightmesh_export.py inspect-yhm d:\Games\GTA6\navmeshes.rpf --offset 0x17CDEA000 --verify-navmesh
python -B tools/heightmesh_export.py inspect-yhm d:\Games\GTA6\navmeshes.rpf --grid 195 295 --verify-navmesh

# Inspect CNavMesh +0xB8 96-byte paired dynamic obstacles
python -B tools/heightmesh_export.py inspect-aux d:\Games\GTA6\navmeshes.rpf --offset 0x03BFA6000 --limit 10

# Correlate TNavMeshPoly +0x24 and +0x28 bitfields on one tile or a multi-tile sample
python -B tools/heightmesh_export.py poly-flags d:\Games\GTA6\navmeshes.rpf --offset 0x03BFA6000
python -B tools/heightmesh_export.py poly-flags d:\Games\GTA6\navmeshes.rpf --sample 60

# Full-archive scan of .yhm SVOs, 1:1 pairing, and +0xB8 totals (~10-15s for 6.71 GB)
python -B tools/heightmesh_export.py stats d:\Games\GTA6\navmeshes.rpf

# Export .yhm surface quads + +0xB8 obstacle prisms + CNavMesh overlay to Wavefront .obj
python -B tools/heightmesh_export.py export-obj d:\Games\GTA6\navmeshes.rpf --grid 254 269 --include-aux --overlay-navmesh -o $env:TEMP\tile_254_269.obj
python -B tools/heightmesh_export.py export-obj d:\Games\GTA6\navmeshes.rpf --yhm-offset 0x17CDEA000 --nav-offset 0x06A709000 --overlay-navmesh -o $env:TEMP\hill.obj
```
