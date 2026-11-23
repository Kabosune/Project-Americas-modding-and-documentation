# RAGE 9 (GTA VI) MLO Interiors, Extended World Linkage & Multi-Entity glTF 2.0 Scene Export

Binary reverse-engineering specification for GTA VI (Xbox Series X|S / RAGE 9) **MLO interiors** (`CMloArchetypeDef`, `CMloRoomDef`, `CMloPortalDef`, `CMloEntitySet`, `CMloInstanceDef`), extended **`.ydr` / `.ydd` / `.yft` + `.ttpf` / `.ytd`** world linkage, empirically verified `.ymap` quaternion handedness, and multi-entity instanced **glTF 2.0 (`.glb`)** scene assembly.

All findings are derived strictly from unencrypted RPF9 and TTDB assets in `d:\Games\GTA6` (zero executables or DLLs touched). Companion CLI tool: [tools/scene_export.py](../tools/scene_export.py).

---

## 1. RAGE 9 `0DRP` MLO Interior Schemas

In `levels.rpf`, interior `.ytyp` (`CMapTypes`) resources are clustered in dedicated sectors (e.g., `0x16A000000..0x16E000000`, where **54 / 54 `.ytyp`s** contain **94 `CMloArchetypeDef`** definitions totaling **24,920 embedded entities**, **378 rooms**, **821 portals**, and **203 entity sets**), sitting adjacent to their alphabetically ordered interior `.ydr` room-shell sectors (`nb09` @ `0x164000000`, `nb15` @ `0x166000000`, `nb23` @ `0x168000000`, `nb46` @ `0x16A000000`).

> [!IMPORTANT]
> **`psoStructId` Collision Fix (`0x51xxxxxx`):** Inside `0DRP` instance blocks, all inter-block references are 64-bit `psoStructId` values (`bid = ref & 0xFFFFF`, `boff = ref >> 20`). When an element offset within a block reaches `0x500` (e.g., entity #9 in `0x16B22E000`: `9 × 0x90 = 0x510` → `ref = 0x51000023`), `(ref >> 28)` equals `5`, colliding with virtual pointer prefix `0x50xxxxxx`. Always resolve `psoStructId` against `bmap` (`bid in bmap and boff <= bsz`) **before** falling back to virtual pointers. Fixing this recovered **+44 archetypes** and **+115 entities** in `shared_minigame000.rpf`.

### 1.1 `CMloArchetypeDef` (`0x10506455`, `544 B`, 46 members — `levels.rpf @ 0x16B22E000`)

Inherits `CBaseArchetypeDef` (`+0x000..+0x0B0`, 184 B) and adds MLO topology and RAGE 9 interior sub-structures:

| Offset | Field Name | Hash (`lit32`) | Type | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x008..+0x0A8` | *(inherited)* | `CBaseArchetypeDef` | — | `asset_h64`, `txd_h64`, `bbMin`/`bbMax`, `name` (`+0x078`), `extensions`, `guid`, `id` |
| `+0x0B8` | `mloFlags` | `0x46794F6A` | `U32` | MLO archetype flags |
| `+0x0C0` | `entities` | `0x0C06DC7B` | `ARRAY_ATARRAY` | `POINTER64` → embedded `CEntityDef` (`0xCE501483`, 144 B) |
| `+0x0D0` | `rooms` | `0x90D2E9B4` | `ARRAY_ATARRAY` | Inline `CMloRoomDef` (`0x0B1811F1`, 112 B stride) |
| `+0x0E0` | `portals` | `0x1E675C65` | `ARRAY_ATARRAY` | Inline `CMloPortalDef` (`0x995072CA`, 88 B stride) |
| `+0x0F0` | `entitySets` | `0x8127F1F3` | `ARRAY_ATARRAY` | Inline `CMloEntitySet` (`0xD6A799F9`, 40 B stride) |
| `+0x100` | `timeCycleModifiers` | `0xB1D23F56` | `ARRAY_ATARRAY` | Inline `CMloTimeCycleModifier` (`0x301D99A8`); `0` populated across the 94 scanned MLOs |
| `+0x110..+0x1F8` | *(RAGE 9 ext)* | `0x8471928B`..`0x7331FDFA` | `ATARRAY` / `STRUCT` | New RAGE 9 interior arrays/structs (`0x4EB04539`, `0xFB36133A` 32 B, `0x2E08E196` 160 B, `0x25771B45` 40 B) |

### 1.2 `CMloRoomDef` (`0x0B1811F1`, `112 B`, 14 members)

Unlike GTA V (where `CMloRoomDef.name` was an `atString`), RAGE 9 hashes room names as 32-bit `ATFINALHASHSTRING` (`limbo` = `joaat_lower("limbo")` = `0xE69E4C84`):

| Offset | Field Name | Type | Notes |
| :--- | :--- | :--- | :--- |
| `+0x000` | `name` | `ATFINALHASHSTRING` | 32-bit `atStringHash` (`0xE69E4C84` = `limbo` for room 0) |
| `+0x010` | `bbMin` | `VEC3V` (`0x33`, 16 B) | Room local AABB min |
| `+0x020` | `bbMax` | `VEC3V` (`0x33`, 16 B) | Room local AABB max |
| `+0x030` | `blend` | `FLOAT` | Timecycle blend weight (`0.0` for limbo, `1.0` for interior rooms) |
| `+0x034` | `timecycleName` | `ATFINALHASHSTRING` | Primary interior timecycle hash |
| `+0x038` | `secondaryTimecycleName` | `ATFINALHASHSTRING` | Secondary interior timecycle hash |
| `+0x03C` | `flags` | `U32` | Room flags (`0x100` for limbo, `0x20` for standard rooms) |
| `+0x040` | `portalCount` | `U32` | Exact count of incident portals |
| `+0x044` | `floorId` | `S32` | Floor index |
| `+0x048` | `exteriorVisibiltyDepth` | `S32` | Exterior portal traversal depth (`-1` = default; original Rockstar typo preserved) |
| `+0x050` | `attachedObjects` | `ARRAY_ATARRAY` (`U32`) | Indices into `CMloArchetypeDef.entities[]` belonging to this room |
| `+0x060` | `0x4B496F93` | `ARRAY_ATARRAY` (`0x7BEF699E`, 96 B) | New RAGE 9 per-room sub-volumes (4 × `VEC3V` + `QUATV` + `U8` + `GUID_REF`) |

### 1.3 `CMloPortalDef` (`0x995072CA`, `88 B`, 16 members)

| Offset | Field Name | Type | Notes |
| :--- | :--- | :--- | :--- |
| `+0x000` | `id` | `GUID_REF` (8 B) | New in RAGE 9: global portal ID reference |
| `+0x008` | `roomFrom` | `U32` | Source room index (`0` = limbo/exterior) |
| `+0x00C` | `roomTo` | `U32` | Destination room index (`0` = limbo/exterior) |
| `+0x010` | `flags` | `U32` | Portal flags (e.g. `0x40`, `0x42`) |
| `+0x014` | `mirrorPriority` | `U32` | Mirror reflection priority |
| `+0x018` | `opacity` | `U32` | Portal opacity |
| `+0x01C..+0x02C` | `0x7C096C2E`..`0xEFA8EF56` | `FLOAT[5]` | New in RAGE 9: 5 floats (typically `[1.0, 1.0, 1.0, 1.0, 0.75]`) |
| `+0x030` | `audioOcclusion` | `U32` | Audio occlusion mask/factor |
| `+0x038` | `corners` | `ARRAY_ATARRAY` (`VEC3V` 16 B) | 4 coplanar quad corner vertices in MLO local space |
| `+0x048` | `attachedObjects` | `ARRAY_ATARRAY` (`U32`) | Entity indices attached to the portal (doors, glass frames) |

### 1.4 `CMloEntitySet` (`0xD6A799F9`, `40 B`, 5 members)

| Offset | Field Name | Type | Notes |
| :--- | :--- | :--- | :--- |
| `+0x000` | `name` | `ATFINALHASHSTRING` | 32-bit entity set name hash |
| `+0x008` | `locations` | `ARRAY_ATARRAY` (`U32`) | Target room index per entity in `entities[]` |
| `+0x018` | `entities` | `ARRAY_ATARRAY` (`POINTER64`) | `CEntityDef*` list toggled when this entity set is active |

### 1.5 `CMloInstanceDef` (`0x09CC28BE`, `592 B`, 47 members — `levels.rpf @ 0x4F6F9B000`)

Placed inside `.ymap` (`CMapData.entities[]`). Inherits `CEntityDef` (`+0x000..+0x082`, 144 B) and extends it to 592 B:

| Offset | Field Name | Type | Concrete Example (`levels.rpf @ 0x4F6F9B000`) |
| :--- | :--- | :--- | :--- |
| `+0x008..+0x082` | *(inherited `CEntityDef`)* | — | `arch32=0x0DE861C5`, `arch64=0x5BE2091F8C31B972`, `pos=(-5346.58, 3444.74, 65.80)`, `rot=(0, 0, 0.2504, 0.9681)` |
| `+0x090` | `groupId` | `U32` | `0` |
| `+0x094` | `floorId` | `U32` | `0` |
| `+0x098` | `0x330689B3` | `ATHASHSTRING64` | `0x5BE2091F8C31B972` (matches `arch64`) |
| `+0x0A0` | `defaultEntitySets` | `ARRAY_ATARRAY` (`0x4A`) | `['0x47a94bc5', '0x7391ad6c']` |
| `+0x0B0` | `numExitPortals` | `U32` | `5` (and `23` at `0x6EA560000`) |
| `+0x0C0..+0x238` | *(RAGE 9 interior runtime)* | `STRUCT` / `ATARRAY` | `0x25771B45` (40 B) + 5 × `0x0ED24903` (64 B) + `0x72631399` (`ATARRAY`) |

---

## 2. Portal, Room & Quaternion Geometry Verification

### 2.1 Portal Planarity & Room Topology (`levels.rpf @ 0x16B22E000`, `MLO[0]`, `name32=0xA474E553`)

- **Exact Entity Partition:** Room `attachedObjects` (`1 + 74 + 23 = 98`) + Portal `attachedObjects` (`3 + 0 + 1 + 1 = 5`) = **`103 / 103` (100.0%)** of embedded `CEntityDef`s.
- **Exact Portal Incidence:** `Room[0]` (`limbo`) `portalCount = 3` (matches 3 exit portals `1→0`, `2→0`, `2→0`); `Room[1]` `portalCount = 2`; `Room[2]` `portalCount = 3`.
- **Sub-Millimeter Portal Quad Planarity:** All 4 portals have **`0.00000 m`** out-of-plane error and sit flush on room AABB walls:
  - `Portal[0]` (`1→2`): `2.32 × 1.83 m` interior doorway at `y = 4.75 m` (exact match to `Room[2].bbMin.y = 4.75 m`).
  - `Portal[1]` (`1→0`, exit): `4.87 × 2.91 m` storefront window at `y = -9.42 m` (exact match to `Room[1].bbMin.y = -9.42 m`).
  - `Portal[2..3]` (`2→0`, exits): pair of `2.32 × 1.83 m` double exit doors on `x = 7.81 m`.

### 2.2 Empirical Proof of Conjugated Quaternion Convention

Like GTA V, RAGE 9 `CEntityDef.rotation` (`+0x010`) stores the **inverse/conjugate quaternion** `(x, y, z, w)`. Converting to glTF 2.0 node `rotation` requires conjugating to `(-x, -y, -z, w)` (and normalizing):

| Test Dataset | Forward `q = (x, y, z, w)` Error | Conjugate `q = (-x, -y, -z, w)` Error | Improvement |
| :--- | ---: | ---: | :---: |
| 53 rotated `.ymap`s vs `CMapData.entitiesExtents` (`shared_minigame000.rpf`) | `285.844 m` (`5.39 m` avg) | **`139.848 m` (`2.64 m` avg)** | **2.04× smaller** |
| Single-entity `.ymap` `0x275BB000` (`rot=(0, 0, -0.707, 0.707)`) | `12.5771 m` | **`0.8008 m`** | **15.7× smaller** |
| Single-entity `.ymap` `0x275BD000` (`rot=(0, 0, -0.707, 0.707)`) | `12.6289 m` | **`0.2461 m`** | **51.3× smaller** |
| 77 rotated MLO entities vs `CMloRoomDef` AABB (`levels.rpf @ 0x16B22E000`) | `1.370 m` protrusion | **`1.079 m` protrusion** | **1.27× smaller** |

---

## 3. Extended World Geometry & Texture Linkage Hit Rates

Expanding resolution from `.ydr`-only to **`.ydr` + `.ydd` (`pgDictionary<rmcDrawable>`) + `.yft` (`gtaFragType` `commonDrawable`)**, fixing the `0x51xxxxxx` `psoStructId` collision, and adding **`textures.rpf` `.ytd` fallback** (`1,355` YTDs, `3,406` textures) boosts end-to-end linkage across both archives:

| Archive & Scope | `.ytyp` (`Archs`) | `.ymap` (`Ents`) | Geometry Scanned (`.ydr` / `.ydd` / `.yft`) | `.ytyp` → Geom (Baseline → Extended) | `.ymap` → Geom (Baseline → Extended) | TexRefs → `.ttpf` + `.ytd` (Combined) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`shared_minigame000.rpf`** *(full 773 MB)* | `27` (`5,628`) | `678` (`20,339`) | `849` / `78` (`245` ent) / `9` | `16.9%` → **`21.9%`** (`1,233/5,628`: `970` `.ydr`, `245` `.ydd`, `18` `.yft`) | `18.9%` → **`21.1%`** (`4,301/20,339`) | **`90.0%`** (`25,671/28,513`: `86.1%` TTDB + `4.0%` `.ytd`) |
| **`levels.rpf`** *(120 × 512 KB sample)* | `7` (`3,322`) | `81` (`440`) | `94` / `13` (`47` ent) / `22` | `0.0%` → `0.0%` (`1/3,322` `.yft`*) | `0.0%` → `0.0%`* | **`85.7%`** (`4,160/4,856`: `83.7%` TTDB + `2.0%` `.ytd`) |

\*In a 0.08% random sample of 70.92 GiB `levels.rpf`, `.ymap`/`.ytyp` and geometry reside in separate sectors; targeting the adjacent `nb09` sector (`0x163000000..+40 MB`) immediately resolves **22 / 22** interior room shells & structures for `nb09_apt1b` (`YTYP @ 0x16B1C7000`).

---

## 4. Validated Multi-Entity glTF 2.0 (`.glb`) Scene Exports

All exports below were generated with `python -B tools/scene_export.py` into `%TEMP%\gta6_w4_scene_*`, passed full binary GLB structural + accessor + unit-normal + unit-quaternion + bounds validation, and were deleted after verification:

| Scene / Source | Mode | Placed / Total | Unique Meshes (Instancing) | Vertices / Tris / Lines | GLB Size | Max `\|n\|-1` / `\|q\|-1` | Validated Bounds (m) |
| :--- | :--- | :---: | :---: | :---: | ---: | :---: | :--- |
| **`shared_minigame000.rpf` `0x1EB71000`** (`0x024084FE`) | `export-ymap` (centered) | `29 / 222` (`.ydr`) | `28` | `159,448` / `209,578` / `0` | `5.78 MB` | `4.49e-08` / `0.00e+00` | `[-567.0, -924.6, -76.0] .. [1481.0, 611.4, 326.1]` |
| **`shared_minigame000.rpf` `0x1EB71000`** (`0x024084FE`) | `export-ymap --world-coords` | `29 / 222` (`.ydr`) | `28` | `159,448` / `209,578` / `0` | `5.78 MB` | `4.49e-08` / `0.00e+00` | `[-10240.0, -3328.0, -0.8] .. [-8192.0, -1792.0, 401.4]` |
| **`shared_minigame000.rpf` `0x27521000`** (`0x41754CFF`) | `export-ymap` (`.ydd`+`.ydr`) | **`246 / 476`** (`236` `.ydd`, `10` `.ydr`) | **`48`** (**5.1×**) | `47,660` / `28,143` / `0` | `1.84 MB` | `3.97e-08` / `1.11e-16` | `[-361.9, -289.0, -57.0] .. [274.3, 614.4, 131.4]` |
| **`shared_minigame000.rpf` `0x275D6000`** (`0x65012230`) | `export-ymap` (`.ydr`+`.yft`) | **`2,164 / 6,024`** (`2,139` `.ydr`, `25` `.yft`) | **`223`** (**9.7×**) | `4,424,018` / `3,869,569` / `0` | `167.25 MB` | `4.94e-08` / `2.22e-16` | `[-251.8, -338.2, -115.0] .. [248.2, 274.4, 84.5]` |
| **`levels.rpf` `0x16B1C7000[0]`** (`nb09_apt1b`) | `export-mlo` (geom+portals+rooms) | `22 / 208` + `11` portals + `3` rooms | `36` | `369,248` / `385,786` / `36` | `14.32 MB` | `4.77e-08` / `0.00e+00` | `[-11.6, -22.0, -3.9] .. [12.0, 20.6, 4.6]` |
| **`levels.rpf` `0x16B253000[0]`** (`0x1CD87DDD`) | `export-mlo --no-geometry` | `61` portals + `23` rooms | `84` | `428` / `122` / `276` | `65.9 KB` | `0.00e+00` / `0.00e+00` | `[-21.0, -9.9, 0.5] .. [21.6, 10.0, 3.5]` |

---

## 5. CLI Usage ([tools/scene_export.py](../tools/scene_export.py))

```powershell
# 1. Scan an RPF9 archive (window or sampled) for CMloArchetypeDef and CMloInstanceDef
python -B tools/scene_export.py mlo-scan d:\Games\GTA6\levels.rpf --start-offset 0x16B100000 --max-mb 16 --limit 10

# 2. Inspect a full MLO interior (.ytyp) or MLO instance (.ymap)
python -B tools/scene_export.py mlo-inspect d:\Games\GTA6\levels.rpf --offset 0x16B22E000 --mlo-index 0
python -B tools/scene_export.py mlo-inspect d:\Games\GTA6\levels.rpf --offset 0x4F6F9B000

# 3. Measure extended .ydr/.ydd/.yft geometry + .ttpf/.ytd texture linkage
python -B tools/scene_export.py link-stats d:\Games\GTA6\pack\shared_minigame000\shared_minigame000.rpf
python -B tools/scene_export.py link-stats d:\Games\GTA6\levels.rpf --sample-regions 120

# 4. Export a multi-entity .ymap block to a validated instanced glTF 2.0 .glb scene
python -B tools/scene_export.py export-ymap d:\Games\GTA6\pack\shared_minigame000\shared_minigame000.rpf --ymap-offset 0x27521000 --out %TEMP%\ymap_scene.glb
python -B tools/scene_export.py export-ymap d:\Games\GTA6\pack\shared_minigame000\shared_minigame000.rpf --ymap-offset 0x1EB71000 --world-coords --out %TEMP%\ymap_world.glb

# 5. Export an MLO interior (resolved entities + portal quads + room AABB wireframes) to .glb
python -B tools/scene_export.py export-mlo d:\Games\GTA6\levels.rpf --ytyp-offset 0x16B1C7000 --mlo-index 0 --geom-start 0x163000000 --geom-mb 40 --out %TEMP%\mlo_nb09.glb
```
