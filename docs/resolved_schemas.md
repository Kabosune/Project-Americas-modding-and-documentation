# RAGE 9 (GTA VI) Hash Algorithms & Resolved PSO Schemas

Empirical verification of RAGE 9's 32-bit and 64-bit string hash functions, dynamic cross-archive hash harvesting hit rates, and field-by-field reconstructions of top GTA VI PSO (`PSIN`) and Par Resource Dictionary (`0DRP`) schemas.

All findings are derived strictly from unencrypted asset payloads/metadata and read-only `.rdata` identifier strings from `game_scarlett_master.exe` in `D:\Games\GTA6` (zero executable code or disassembly). Tooling: [tools/hash_resolver.py](../tools/hash_resolver.py).

---

## 1. Verified RAGE 9 Hash Algorithms

Three string hash functions are empirically verified across RAGE 9 archives:

| Hash Function | Width | Case | Algorithm | Verified RAGE 9 Usage |
| :--- | :---: | :---: | :--- | :--- |
| **`atStringHash`** | 32-bit | Lowercase (`s.lower()`) | Jenkins One-At-A-Time (JOAAT) | `ATFINALHASHSTRING` (`0x4A`), `ATHASHSTRING32` (`0x4D`), `pgDictionary<grcTexture>` (`.ytd`), `crClipDictionary.dict_hash` (`.ycd`), `script.rpf` 2.70 MB object graph top-level names, AWC chunk tags (`& 0xFF`) and 29-bit `stream_id` (`& 0x1FFFFFFF`) |
| **`atLiteralStringHash`** | 32-bit | **Case-sensitive** | Jenkins One-At-A-Time (JOAAT) | **All PSO / `0DRP` schema identifiers**: `LSCH` struct `name_hash`, `LSCH` member `name_hash`, `LENM` enum `name_hash`, `LENM` enum value `name_hash` |
| **`atHash64`** | 64-bit | Lowercase (`s.lower()`) | **`MurmurHash3_x64_128(s.lower(), seed=0).h1`** (low 64-bit lane) | **`ATHASHSTRING64` (`0x4F`)** fields in `PSIN` PSOs and `0DRP` `.ymap`/`.ytyp` resources |

### 1.1 Proof of 32-bit JOAAT Variants

- **`atStringHash` (lowercase JOAAT):**
  - `textures.rpf @ 0x2000`: 7/7 textures present (`pistol_glass_crack_decals -> 0x78931D95`, `shotgun_glass_crack_decals -> 0x7AC72FA2`, `cracktempered -> 0xFC840C31`).
  - `anim.rpf @ 0x05BF3F000`: `ambient@scenarios@sit@ontable@male_a@average@base@lod -> 0x4525B97B` (exact match).
  - `shared_minigame000.rpf`: **1,082 / 1,094** unique `.#dr` drawable stems match `CBaseArchetypeDef.name` (`+0x078`, `ATFINALHASHSTRING`).
  - `script.rpf` Nested #0 (2.70 MB object graph): **280 / 483 (58.0%)** top-level entries resolve to vehicle names (e.g., `vigero3 -> 0x1635C007`, `Drafter` -> lowercase `drafter -> 0x28EAB80F`, `Pulsebike` -> lowercase `pulsebike -> 0x0535315E`).
  - `audio.rpf` AWC (`ADAT` v1) chunk tags: `data` (`0x5EB5E655` -> `0x55`), `seektable` (`0x021E86A3` -> `0xA3`), `peak` (`0x8B946236` -> `0x36`), `markers` (`0xD4CB98BD` -> `0xBD`), `streamformat` (`0x81F95048` -> `0x48`), `granulargrains` (`0xE787895A` -> `0x5A`), `granularloops` (`0x252C20D9` -> `0xD9`).

- **`atLiteralStringHash` (case-sensitive JOAAT):**
  - Mixed-case `LSCH`/`LENM` schema identifiers in `data.rpf` and `levels.rpf` never match lowercase JOAAT (e.g., `CMapData` hashes to `0x62CAD9F0` lowercase vs. `0xD3593FA6` literal), whereas case-sensitive JOAAT resolves `CMapData` (`0xD3593FA6`), `CMapTypes` (`0xD98BB561`), `CBaseArchetypeDef` (`0x82D6FC83`), `CDistantLODLight` (`0x793441F4`), `CBlockDesc` (`0xB7206E4A`), `CLightAttrDef` (`0xF54B227B`), `CDispatchData` (`0x17A69589`), `CTuningFile` (`0xA89B70F0`), `CAIConditionIsDead` (`0x90DFD06A`), `Name` (`0xACEC22BE`), `Flags` (`0x4B621302`), and `CPED_CONFIG_FLAG_IsSitting` (`0xD67E8906`).

### 1.2 Proof of 64-bit `atHash64` (`MurmurHash3_x64_128` Low Lane `h1`)

Cross-matching `CBaseArchetypeDef` (`0x82D6FC83`) 32-bit `name` (`+0x078`, `5,628` entries / `5,153` unique hashes) against `.#dr` drawable stems (`1,094` unique stems) in `shared_minigame000.rpf` yields **1,082** ground-truth `(plaintext, h32, h64)` pairs. Every matched stem produces an exact **1,082 / 1,082 (100.0%)** match on `CBaseArchetypeDef +0x008` (`ATHASHSTRING64`) via **`MurmurHash3_x64_128(s.lower().encode("utf-8"), seed=0).h1`**:

| Plaintext Identifier | `atStringHash` (32-bit) | `atHash64` (`MurmurHash3_x64_128` `h1`) | Source |
| :--- | :--- | :--- | :--- |
| `tl_shield_03` | `0x2E176C28` | `0xF483F1CE4232AFA9` | `shared_minigame000.rpf` `CBaseArchetypeDef` |
| `a_tj_dc_bossroom_pipes_int_02` | `0x7AC4E02C` | `0x735EF89CA04ED4D9` | `shared_minigame000.rpf` `CBaseArchetypeDef` |
| `td_resi_balcony_cage` | `0x206CFF26` | `0x240780B9820EB950` | `shared_minigame000.rpf` `CBaseArchetypeDef` |
| `s05_w19_010_hd` | `0xDDCD23BC` | `0xF70C0B6F7C0600B4` | `shared_minigame000.rpf` `CBaseArchetypeDef` |
| `prop_am_tl_puzzlepiece_01` | `0x201B407B` | `0x65A77182C45D71B5` | `shared_minigame000.rpf` `CBaseArchetypeDef` |
| `polmav` | `0x1517D4D9` | `0x58FC7079F9A30ABA` | `data.rpf` `0x4F` |
| `Pulsebike` *(lowercased)* | `0x0535315E` | `0x036FE6FD0A3959A0` | `data.rpf` `0x4F` (proves `.lower()`) |
| `SN42_APT_1_S2` *(lowercased)* | `0x9F44163A` | `0x3EB1A609C7E869B0` | `data.rpf` `0x4F` (proves `.lower()`) |

Across all `data.rpf` `0x4F` fields, `MurmurHash3_x64_128(s.lower(), 0).h1` resolves **785 / 8,255 (9.5%)** unique 64-bit hashes (confirming lowercase normalization on mixed-case identifiers like `Pulsebike` and `SN42_APT_1_S2`).

---

## 2. Dynamic Harvest Sources & Resolution Hit Rates

### 2.1 Dynamic Harvester (`tools/hash_resolver.py harvest`)

No copyrighted string dumps are stored in this repository. Running a full (non-`--fast`) `harvest` dynamically extracts **245,775 unique strings** across **11 sources** (`245,769` `atLiteralStringHash`, `235,965` `atStringHash`, `235,916` 29-bit AWC IDs, `235,979` `atHash64`) into `D:\GTA6-work\hash_resolver\gta6_hash_cache.json` (`4,035,242` B, ~3.85 MiB; the `--cache` default, while `--no-cache` keeps everything in memory):

| Harvest Source | Unique Strings Added | Extraction Method |
| :--- | ---: | :--- |
| `standard_rage_vocab` | 594 | Built-in RAGE/GTA C++ structural class/member/enum names |
| `xml:common.rpf` | 132,926 | Zlib XML chunks (tags, attributes, values, VFS paths, basenames) |
| `xml:story000_bvh4.rpf` | 208 | `CDataFileMgr__ContentChangeSetDef` XML |
| `xml:core_licenses_data.rpf` | 9 | License metadata XML |
| `pso_str:data.rpf` | 1,407 | PSO `0x10` char block inline strings |
| `shaders:shaders.rpf` | 1,611 | Shader/entry-point names (`VS_*`, `*_Wrapped` + stripped stems) |
| `textures:textures.rpf` | 758 | YTD `grcTexture` ASCII names |
| `anim:anim.rpf` | 1,199 | Sampled `crClipDictionary` paths & `@`-split tokens |
| `drawables:levels.rpf` | 374 | Sampled `.#dr`/`.#dd`/`.#ft`/`.#bn`/`.#td` names + stems |
| `drawables:shared_minigame000.rpf` | 112 | Sampled `.#dr`/`.#dd`/`.#ft` names + stems |
| `exe_rdata:game_scarlett_master.exe` | 106,577 | PE32+ `.rdata` ASCII identifier tokens (`exe_inspect.harvest_exe_identifiers`) |
| **Total (11 sources)** | **245,775** | Cached outside the repo in `D:\GTA6-work\hash_resolver\` (`4,035,242` B) |

### 2.2 Resolution Hit Rates Across Archives

Measured with the full 11-source (`245,775`-string) harvest cache:

| Target Archive | Format / Scope | Structs (`LSCH`) | Members (`LSCH`) | Enums (`LENM`) | Enum Values (`LENM`) | 32-bit Values (`0x4A`/`0x4D`/Names) | 64-bit Values (`0x4F`) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`data.rpf`** | 2,215 `PSIN` PSOs (218 roots) | 87 / 3,932 (2.2%) | 632 / 14,179 (4.5%) | 1 / 794 (0.1%) | 619 / 17,702 (3.5%) | 2,704 / 103,136 (2.6%) | **785 / 8,255 (9.5%)** |
| **`levels.rpf`** | 99 sampled `0DRP` (80 regions) | **20 / 99 (20.2%)** | **133 / 504 (26.4%)** | 1 / 27 (3.7%) | 28 / 404 (6.9%) | 114 / 17,159 (0.7%) | 25 / 6,573 (0.4%) |
| **`script.rpf` Nested #0** | 2.70 MB Object Graph (30,683 objs) | — | — | — | — | **280 / 483 (58.0%)** top names; 10 / 1,444 (0.7%) array keys | — |
| **`script.rpf` Nested #1** | 100 / 1,012 `PSIN` PSOs (`0xDE396FE2`) | 0 / 4 (0.0%) | **5 / 19 (26.3%)** | 0 / 1 (0.0%) | 0 / 6 (0.0%) | — | — |
| **`story000_script.rpf` Nested #2** | 50 / 2,309 `PSIN` PSOs (`0xF4FC446B`) | 0 / 38 (0.0%) | **30 / 181 (16.6%)** | 0 / 15 (0.0%) | **25 / 113 (22.1%)** | — | — |
| **`audio.rpf`** | 7 sampled AWC (`ADAT` v1, 20 regions) | — | — | — | — | 1 / 4,516 29-bit `stream_id` (0.0%)*; 0 / 14 `extra_hash` | — |

> *\*Note on `audio.rpf` AWC IDs:* While 7 of 10 AWC chunk tags (`0x55` `data`, `0xA3` `seektable`, `0x36` `peak`, `0xBD` `markers`, `0x48` `streamformat`, `0x5A` `granulargrains`, `0xD9` `granularloops`) are verified `atStringHash(name) & 0xFF` (with `0x76` `format`, `0x5C` `animation_rsc8`, `0xB2` `loudness` using fixed legacy tag IDs), AWC 29-bit `stream_id` values have essentially 0% real overlap with XML/drawable/texture/`.rdata` identifiers because speech and SFX wave names live in RAGE audio metadata containers. The single hit (`0x183377D2 -> UrC`) is a random 29-bit collision (`4,516 * 235,916 / 2^29 ≈ 1.98` expected false positives). Similarly, in `data.rpf` root schemas, short `.rdata` tokens like `0x03C43F68 -> tos` (13x) and `0x68C27E33 -> version` (1x) should be treated as **Hypothesis:** / candidate 32-bit JOAAT collisions unless corroborated by struct members.

> **Note on RAGE 9 `0DRP` Vector/String Type IDs:** Empirical offset spacing in `CMapData` (`streamingExtentsMin` `+0x090` -> `streamingExtentsMax` `+0x0A0` = 16 B) and `CBaseArchetypeDef` (`bbMin` `+0x040` -> `bbMax` `+0x04C` = 12 B) confirms that in RAGE 9 `0DRP`, `type_id = 0x32` is 12-byte `VEC3`, `0x33` is 16-byte SIMD `VEC3V`, `0x34` is 16-byte SIMD `VEC4V`/`QUATV`, and `0x44` is 16-byte `atString` (`{ptr64, u16 len, u16 cap, u32 pad}`).

---

## 3. Top Resolved GTA VI PSO / `0DRP` Schemas

### 3.1 `.ymap` — `CMapData` (`0xD3593FA6`, `levels.rpf @ 0x086C1EA000`, `0DRP` `11,568` B)

Root struct **`CMapData`** (`size = 1120` B, `60` members, `78` instances observed across 80 sampled regions of `levels.rpf`):

| Offset | Resolved Name | Hash (`lit32`) | Type | Sub / Referent | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x008` | `name` | `0x0E04C1B5` | `ATFINALHASHSTRING` | — | 32-bit map name hash |
| `+0x010` | *(unresolved)* | `0x8BFB6095` | `ATHASHSTRING64` | `ns=0x0F` | 64-bit `MurmurHash3` asset/map name |
| `+0x028..+0x048` | *(5 fields)* | `0xE5CDB664` .. `0x65876A4D` | `ATHASHSTRING64` | `ns=0x0F` | 64-bit dependency/streaming hashes |
| `+0x068` | `parent` | `0x0E1B6F87` | `ATFINALHASHSTRING` | — | Parent `.ymap` hash |
| `+0x080` | `flags` | `0xC75F1D53` | `U32` | — | Map flags |
| `+0x084` | `contentFlags` | `0x16B4A359` | `U32` | — | Content type bitmask |
| `+0x090` | `streamingExtentsMin` | `0x57B27B5A` | `VEC3V` (`0x33`) | — | 16 B SIMD min streaming AABB |
| `+0x0A0` | `streamingExtentsMax` | `0x7A4B0C05` | `VEC3V` (`0x33`) | — | 16 B SIMD max streaming AABB |
| `+0x0B0` | `entitiesExtentsMin` | `0x0E1D4952` | `VEC3V` (`0x33`) | — | 16 B SIMD min entity AABB |
| `+0x0C0` | `entitiesExtentsMax` | `0x40A1E0EC` | `VEC3V` (`0x33`) | — | 16 B SIMD max entity AABB |
| `+0x0D0` | `entities` | `0x0C06DC7B` | `ARRAY_ATARRAY` | — | Placed entity defs (`0xBA049770` / `0x7C475B5D`) |
| `+0x0E0` | `entitySets` | `0x8127F1F3` | `ARRAY_ATARRAY` | — | MLO/map entity sets |
| `+0x0F0` | `defaultEntitySets` | `0x08B27D2C` | `ARRAY_ATARRAY` | — | Default active entity sets |
| `+0x100` | `containerLods` | `0x9F2F11E9` | `ARRAY_ATARRAY` | — | Container LOD descriptors |
| `+0x110` | `boxOccluders` | `0x78C90E99` | `ARRAY_ATARRAY` | `sub=0x04` | Box occluders |
| `+0x120` | `occludeModels` | `0xB239A0BC` | `ARRAY_ATARRAY` | `sub=0x04` | Mesh occluders |
| `+0x130` | `physicsDictionaries` | `0x32E79999` | `ARRAY_ATARRAY` | — | Referenced `.ybn` dictionaries |
| `+0x140` | `instancedData` | `0x798D5702` | `STRUCT` | `0xF14A15BE` (`ImapLink` + batches) | Instanced grass/entity batches |
| `+0x170` | `timeCycleModifiers` | `0xB1D23F56` | `ARRAY_ATARRAY` | — | Local timecycle volumes |
| `+0x1B0` | `carGenerators` | `0xA64B6C7B` | `ARRAY_ATARRAY` | — | Parked vehicle generators |
| `+0x1F0` | `LODLightsSOA` | `0x55E93750` | `STRUCT` | `0x87AC4538` (160 B: `direction`, `falloff`, `falloffExponent`, `timeAndStateFlags`, `coneInnerAngle`) | SOA LOD lights |
| `+0x290` | `DistantLODLightsSOA` | `0x2AC0563F` | `STRUCT` | `CDistantLODLight` (`0x793441F4`, 312 B: `position`, `RGB`, `intensity`, `hash`, `offset`, `lightType`, `flags`, `category`) | Distant LOD lights |
| `+0x3C8` | `block` | `0x5E62870D` | `STRUCT` | `CBlockDesc` (`0xB7206E4A`, 72 B: `version`, `flags`, `name`, `exportedBy`, `owner`, `time`) | Export metadata block |

#### Placed Entity Structs inside `CMapData` (`0xBA049770`, `368` B; `0x7C475B5D`, `416` B)

RAGE 9 replaces GTA V's `CEntityDef` (128 B) with expanded 368 B / 416 B entity definitions adding a 64-bit `GUID_REF`, 64-bit `ATHASHSTRING64` (`ns=0x05`), and embedded LOD/streaming sub-structs:

| Offset | Resolved Name | Type | Notes |
| :--- | :--- | :--- | :--- |
| `+0x008` | `id` (`0x1B60404D`) | `GUID_REF` | 64-bit global entity ID |
| `+0x010` | `rotation` | `QUATV` (`0x34`) | 16 B quaternion `(x, y, z, w)` |
| `+0x020` | *(archetype64)* (`0xC8A7B90A`) | `ATHASHSTRING64` (`ns=0x05`) | 64-bit `MurmurHash3` archetype reference |
| `+0x028` | `extensions` | `ARRAY_ATARRAY` | Entity extension list |
| `+0x038` | `position` | `VEC3` (`0x32`) | 12 B world XYZ |
| `+0x044` | `archetypeName` | `ATFINALHASHSTRING` | 32-bit `atStringHash` archetype name |
| `+0x048` | `flags` | `U32` | Entity placement flags |
| `+0x054` | `scaleXY` | `FLOAT` | Horizontal scale |
| `+0x058` | `scaleZ` | `FLOAT` | Vertical scale |
| `+0x05C` | `parentIndex` | `S16` | LOD parent index in `entities[]` |
| `+0x060` | `lodDist` | `FLOAT` | LOD draw distance |
| `+0x064` | `childLodDist` | `FLOAT` | Child LOD draw distance |
| `+0x068` | `numChildren` | `U32` | Number of LOD children |
| `+0x070` | `tintValue` | `U32` | Tint/palette index |
| `+0x07C` | `priorityLevel` | `ENUM8` (`0x0701AF5F`) | Streaming priority enum |
| `+0x07E` | `lodLevel` | `ENUM8` (`0x4B5ACC2F`) | LOD depth enum (`LODTYPES_DEPTH_*`) |

---

### 3.2 `.ytyp` — `CMapTypes` (`0xD98BB561`, `levels.rpf @ 0x011BBE6000`, `0DRP` `546,816` B)

Root struct **`CMapTypes`** (`size = 80` B, `9` members, `44` total structs / `8` enums / `39` instances in sample):

| Offset | Resolved Name | Type | Notes |
| :--- | :--- | :--- | :--- |
| `+0x008` | `extensions` | `ARRAY_ATARRAY` | MapTypes-level extensions |
| `+0x018` | `archetypes` | `ARRAY_ATARRAY` | Polymorphic array of `CBaseArchetypeDef` / derived archetypes |
| `+0x028` | `name` | `ATFINALHASHSTRING` | 32-bit `.ytyp` name hash |
| `+0x030` | `dependencies` | `ARRAY_ATARRAY` | `.ytyp` dependency hashes |
| `+0x040` | `compositeEntityTypes` | `ARRAY_ATARRAY` | Composite entity definitions |

#### `CBaseArchetypeDef` (`0x82D6FC83`, `size = 184` B, `27` members)

| Offset | Resolved Name | Type | Sub / Referent | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x008` | *(assetHash64)* (`0x8BFB6095`) | `ATHASHSTRING64` | `ns=0x05` | Verified `MurmurHash3_x64_128(name.lower(), 0).h1` |
| `+0x010` | *(txdHash64)* (`0x3594390A`) | `ATHASHSTRING64` | `ns=0x02` | 64-bit texture dictionary hash |
| `+0x018` | *(ddHash64)* (`0x4101BA4D`) | `ATHASHSTRING64` | `ns=0x06` | 64-bit drawable dictionary hash |
| `+0x020` | *(phys/extra64)* (`0x99D56B7B`) | `ATHASHSTRING64` | `ns=0x03` | 64-bit namespace `0x03` hash |
| `+0x028` | *(extra64)* (`0xD76AC020`) | `ATHASHSTRING64` | `ns=0x07` | 64-bit namespace `0x07` hash |
| `+0x038` | `lodDist` | `FLOAT` | — | Archetype LOD distance |
| `+0x03C` | `specialAttribute` | `U32` | — | Special archetype attribute |
| `+0x040` | `bbMin` | `VEC3` (`0x32`) | — | 12 B local bounding box min |
| `+0x04C` | `bbMax` | `VEC3` (`0x32`) | — | 12 B local bounding box max |
| `+0x058` | `bsCentre` | `VEC3` (`0x32`) | — | 12 B bounding sphere center |
| `+0x064` | `bsRadius` | `FLOAT` | — | Bounding sphere radius |
| `+0x068` | `flags` | `U32` | — | Archetype flags |
| `+0x070` | `hdTextureDist` | `FLOAT` | — | HD texture streaming distance |
| `+0x078` | `name` | `ATFINALHASHSTRING` | — | 32-bit `atStringHash` archetype name |
| `+0x07C` | `clipDictionary` | `ATFINALHASHSTRING` | — | 32-bit clip dictionary hash |
| `+0x080` | `physicsDictionary` | `ATFINALHASHSTRING` | — | 32-bit physics dictionary hash |
| `+0x084` | `assetType` | `ENUM32` | `0x76BAF7C7` | `ASSET_TYPE_DRAWABLE` / `FRAGMENT` / etc. |
| `+0x088` | `assetName` | `ATFINALHASHSTRING` | — | 32-bit asset name hash |
| `+0x090` | `extensions` | `ARRAY_ATARRAY` | — | `CExtensionDefLightEffect` (`0x27922C43`), `CExtensionDefWindDisturbance` (`0x21EDBC73`), `CLightAttrDef` (`0xF54B227B`, 672 B, 107 members) |
| `+0x0A0` | `guid` | `U64` | — | 64-bit archetype GUID |
| `+0x0A8` | `id` (`0x1B60404D`) | `GUID_REF` | — | Global ID reference |

---

### 3.3 Vehicle & Modular Handling (`data.rpf @ 0x1C35B000`, `3,811,200` B, `PSIN`)

Root `0xC182020B` (`199` structs, `34` enums, `120` blocks) is the largest PSO in `data.rpf`. Unlike GTA V's monolithic `CHandlingData`, RAGE 9 splits vehicle handling into modular component structs referenced via `HandlingData` (`ARRAY_ATVECTOR` in `0x90779A14`) and Swiss-table `MAP_ATFLATHASHMAP` tables:

| Component Struct | Hash | Size | Resolved Members | Key Verified Fields |
| :--- | :--- | ---: | :---: | :--- |
| **Damage Handling** | `0x7475B8EA` | 40 B | **5 / 7 (71.4%)** | `+0x008 fCollisionDamageMult`, `+0x00C fWeaponDamageMult`, `+0x010 fDeformationDamageMult`, `+0x014 fEngineDamageMult`, `+0x020 Flags` (`BITSET`) |
| **Flying Handling** | `0x6D59C63D` | 160 B | **19 / 30 (63.3%)** | `+0x000 fThrust`, `+0x004 fThrustFallOff`, `+0x00C fThrustVectoring`, `+0x010 fYawMult`, `+0x014 fYawStabilise`, `+0x018 fSideSlipMult`, `+0x01C fRollMult`, `+0x020 fRollStabilise`, `+0x024 fPitchMult`, `+0x028 fPitchStabilise`, `+0x02C fFormLiftMult`, `+0x030 fAttackLiftMult`, `+0x034 fAttackDiveMult`, `+0x038 fGearDownDragV`, `+0x03C fGearDownLiftMult`, `+0x040 fWindMult`, `+0x048 fMoveRes`, `+0x050 vecTurnRes`, `+0x060 vecSpeedRes` |
| **Bike Handling** | `0x53C1E998` | 168 B | **17 / 40 (42.5%)** | `+0x008 fLeanFwdForceMult`, `+0x00C fLeanBakForceMult`, `+0x014 fMaxBankAngle`, `+0x018 fFullAnimAngle`, `+0x01C fDesLeanReturnFrac`, `+0x020 fStickLeanMult`, `+0x028 fBrakingStabilityMult`, `+0x02C fInAirSteerMult`, `+0x038 fWheelieBalancePoint`, `+0x03C fStoppieBalancePoint`, `+0x040 fWheelieSteerMult`, `+0x048 fRearBalanceMult`, `+0x04C fFrontBalanceMult`, `+0x050 fBikeGroundSideFrictionMult`, `+0x054 fBikeOnStandLeanAngle`, `+0x058 fBikeOnStandSteerAngle`, `+0x05C fJumpForce` |
| **Suspension Handling** | `0xBDAF2DC0` | 240 B | 6 / 49 | `+0x008 fSuspensionCompDamp`, `+0x00C fSuspensionReboundDamp`, `+0x08C fSuspensionUpperLimit`, `+0x090 fSuspensionLowerLimit`, `+0x09C fSuspensionRaise`, `+0x0AC fAntiRollBarForce` |
| **Drivetrain / Traction** | `0xEDF48412` | 528 B | 6 / 100 | `+0x008 fSteeringLock`, `+0x064 fDriveBiasFront`, `+0x0B4 fBrakeForce`, `+0x0CC fHandBrakeForce`, `+0x108 fLowSpeedTractionLossMult`, `+0x208 Flags` (`BITSET`) |

---

### 3.4 Gameplay, AI, Tuning, Camera & World PSOs (`data.rpf`, `2,215` PSOs / `218` Roots)

| Root Hash | Resolved Name / Subsystem | Count | Max Size | Structs / Enums | Highlights / Resolved Identifiers |
| :--- | :--- | ---: | ---: | :---: | :--- |
| `0x956E57D0` | **`Witnesses__Informations`** (`@ 0x1AD05000`) | 1 | 124,528 B | 18 / 1 | **77 / 92 (83.7%)** members resolved |
| `0x17A69589` | **`CDispatchData`** (`@ 0x1AF3D000`) | 1 | 397,640 B | 69 / 15 | **104 / 345 (30.1%)** members, 9/63 structs, 16/117 enum values (`CombatInfo`, `MinDistance`, etc.) |
| `0xA89B70F0` | **`CTuningFile`** (`@ 0x1C256000` max) | 5 | 12,824 B | 15 / 2 | Gameplay tuning overrides |
| `0x7402A4EC` | **`CAmbientModelSets`** (`@ 0x1AB49000` max) | 3 | 15,224 B | 5 / 0 | 5/9 members resolved; ambient ped/prop model sets |
| `0x0F271702` | **`CExplosionInfoManager`** (`@ 0x1B806000`) | 1 | 16,744 B | 2 / 2 | Explosion tag tuning table |
| `0xF54B227B` | **`CLightAttrDef`** (`@ 0x1B35B000`) | 1 | 2,792 B | 3 / 0 | Standalone light attribute definition (`21/106` members) |
| `0x49869527` | AI / Combat Behavior (`@ 0x1B1BB000`) | 1 | 1,863,240 B | 497 / 95 | `54/488` structs, `673/1,721 (39.1%)` members (`CAIConditionAnd`, `CAIConditionOr`, `CAIConditionNot`, `CAIConditionIsOnMount`, `CAIConditionIsInWater`, `CAIConditionDistanceBetweenEntities`, `CombatIntent`, `CanFightArmedPedsWhenNotArmed`, `Personality`) |
| `0x90BA59AF` | Ped Personality / Combat (`@ 0x1B871000`) | 1 | 674,128 B | 112 / 22 | `94/414 (22.7%)` members, `85/357 (23.8%)` enum vals (`Affluence`, `BehaviorFlags`, `Behaviours`, `CombatInfo`, `Damage`, `EmotionalPreset`, `Personality`, `RelationshipGroup`) |
| `0x71D3ED59` | Camera / Cutscene (`@ 0x00633000`) | 205 | 168,076 B | 55 / 13 | `48/1,250` members (`Fov`, `NearClip`, `MinDistance`, `MaxDistance`, `InterpolationType`) |
| `0xBE026D8A` | Ped Damage / Bleedout (`@ 0x1AA07000`) | 1 | 471,920 B | 25 / 5 | `34/187 (18.2%)` members (`BleedoutType`, `CriticalChance`, `Profiles`, `Overrides`) |
| `0x5D09873F` | Decals / Visuals (`@ 0x1C33F000`) | 1 | 595,480 B | 33 / 26 | `37/122 (30.3%)` members (`Alpha`, `Angle`, `Color`, `Distance`, `Ratio`, `Rotation`, `Spread`, `Strength`, `Texture`) |

---

### 3.5 Script Metadata (`script.rpf` & `story000_script.rpf`)

1. **`script.rpf` Nested #0 — 2.70 MB Binary Object Graph (`30,683` objects, `483` top-level entries):**
   - **280 / 483 (58.0%)** top-level `name_hash` entries resolve via lowercase `atStringHash` to **vehicle model names** (e.g., `vigero3`, `coquette`, `elegy`, `dominator`, `cheetah2`, `pulsebike`, `hermes`, `chino`, `tempesta`, `baller2`, `bandito`, `duster2`, `tiptruck`, `granger3600lx`, `bison1800`, `carbonrs`, `flatdeck`, `phantom3`), and **10 / 1,444 (0.7%)** array keys resolve to skeleton bones (`SKEL_L_FOOT`, `SKEL_R_FOOT`, `SKEL_L_CALF`, `SKEL_R_CALF`, `SKEL_L_HAND`, `SKEL_R_HAND`) and aircraft (`jet`, `jet2`, `mammatus`, `dodo`).
   - This identifies the 2.70 MB binary object graph as a **compiled vehicle/entity script metadata catalog**.
2. **`script.rpf` Nested #1 — `1,012` Script PSOs (`root = 0xDE396FE2`):**
   - Compact 4-struct / 1-enum schema with **5 / 19 (26.3%)** members resolved (`attributes`, `childIndex`, `contentType`, `name`, `parentIndex`).
3. **`story000_script.rpf` Nested #2 — `2,309` Mission/Story Script PSOs (`root = 0xF4FC446B`):**
   - 38-struct / 15-enum schema using Swiss-table `MAP_ATFLATHASHMAP` (`0x00000100..0x00000105` with `Key`/`Item` pairs).
   - **30 / 181 (16.6%)** members resolved (`Animation`, `Components`, `Config`, `Entries`, `Flags`, `Guid`, `Heading`, `Id`, `Item`, `Key`, `ModelNames`, `Name`, `Offset`, `Ped`, `Personality`, `Position`, `Radius`, `RelationshipGroup`, `Role`, `Rotation`) and **25 / 113 (22.1%)** enum values (`Default`, `DEFAULT`, `V2`, etc.) — confirming these are **per-mission entity/ped/scene spawn & choreography descriptors**.

---

## 4. CLI Usage ([tools/hash_resolver.py](../tools/hash_resolver.py))

```powershell
# 1. Harvest plaintext identifiers from --game-dir (default: env GTA6_DIR, else D:\Games\GTA6)
#    into D:\GTA6-work\hash_resolver\gta6_hash_cache.json (override with --cache PATH)
python -B tools/hash_resolver.py harvest

# 2. Compute all RAGE 9 hashes for arbitrary strings or reverse-lookup hex hashes
python -B tools/hash_resolver.py lookup CMapData CMapTypes tl_shield_03 polmav data
python -B tools/hash_resolver.py lookup 0xD3593FA6 0xD98BB561 0x58FC7079F9A30ABA 0x1635C007

# 3. Resolve PSO / 0DRP hashes across archives or dump a specific offset's resolved schema
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\levels.rpf --sample-regions 80
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\levels.rpf --offset 0x86C1EA000 --dump-schema --limit 15
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf --offset 0x1C35B000 --dump-schema --limit 10

# 4. Resolve AWC (ADAT) stream IDs and chunk tags in audio.rpf
python -B tools/hash_resolver.py resolve-awc D:\Games\GTA6\audio.rpf --sample-regions 20

# 5. Resolve hashes in script.rpf object graph and script PSOs
python -B tools/hash_resolver.py resolve-script D:\Games\GTA6\script.rpf
python -B tools/hash_resolver.py resolve-script D:\Games\GTA6\pack\story000\story000_script.rpf --limit 50
```

---

## 5. Verification

Every count, match rate, and schema offset in this document is reproducible from the repo root against `D:\Games\GTA6` (cache written under `D:\GTA6-work\hash_resolver\gta6_hash_cache.json`, or pass `--cache D:\GTA6-work\...\gta6_hash_cache.json`):

```powershell
# V1. Full 11-source harvest (§2.1: 245,775 unique strings, 4,035,242 B cache)
python -B tools/hash_resolver.py harvest

# V2. Verify 32-bit atStringHash / atLiteralStringHash & 64-bit atHash64 (§1.1, §1.2)
python -B tools/hash_resolver.py lookup CMapData CMapTypes tl_shield_03 polmav data Pulsebike SN42_APT_1_S2 a_tj_dc_bossroom_pipes_int_02 td_resi_balcony_cage s05_w19_010_hd prop_am_tl_puzzlepiece_01
python -B tools/hash_resolver.py lookup 0xD3593FA6 0xD98BB561 0x58FC7079F9A30ABA 0x1635C007

# V3. Verify YTD (7/7) and YCD clip dict name (§1.1)
python -B tools/ytd_scan.py D:\Games\GTA6\textures.rpf --limit 1 --max-mb 1
python -B tools/anim_inspect.py clip D:\Games\GTA6\anim.rpf --offset 0x05BF3F000 --limit 1

# V4. Verify shared_minigame000.rpf 1,082/1,082 atHash64 cross-match (§1.1, §1.2)
python -B -c "import sys, struct, zlib, re; sys.path.insert(0, 'tools'); import hash_resolver as hr; path = r'D:\Games\GTA6\pack\shared_minigame000\shared_minigame000.rpf'; data = open(path, 'rb').read(); dr = set(); arch = {}; f2 = open(path, 'rb'); [([dr.update(m.decode('ascii') for m in re.findall(rb'([a-zA-Z0-9_-]{3,72})\.#dr\x00', v)), (lambda fv: [arch.update({struct.unpack_from('<I', fv, doff+i*sd.size+0x78)[0]: struct.unpack_from('<Q', fv, doff+i*sd.size+0x08)[0] for i in range(bsz//sd.size)}) for sd in (hr.parse_0drp_schema(fv) or {}).get('structs', []) if sd.name_hash == 0x82D6FC83 and sd.size > 0 for _b, bsh, bsz, doff in (hr.parse_0drp_schema(fv) or {}).get('instances', []) if bsh == 0x82D6FC83 and 0 <= doff and doff+bsz <= len(fv)] if fv else None)(hr.read_0drp_virtual(f2, off)) if len(v) >= 0x50 and v[0x10:0x14] == b'0DRP' else None]) for off in range(0, len(data)-32, 0x1000) if data[off:off+16] == b'\x00'*16 and data[off+16:off+18] == b'\x78\xda' for v in [zlib.decompressobj().decompress(data[off+16:off+16+131072])]]; m32 = [s for s in dr if hr.joaat_lower(s) in arch]; m64 = [s for s in m32 if hr.at_hash64(s) == arch[hr.joaat_lower(s)]]; print(f'dr_stems={len(dr)}, unique_arch32={len(arch)}, m32={len(m32)}, m64={len(m64)}')"

# V5. Verify archive-wide resolution hit rates (§2.2)
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\levels.rpf --sample-regions 80
python -B tools/hash_resolver.py resolve-awc D:\Games\GTA6\audio.rpf --sample-regions 20
python -B tools/hash_resolver.py resolve-script D:\Games\GTA6\script.rpf
python -B tools/hash_resolver.py resolve-script D:\Games\GTA6\pack\story000\story000_script.rpf --limit 50

# V6. Verify individual schema dumps (§3.1–§3.4)
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\levels.rpf --offset 0x86C1EA000 --dump-schema --limit 15
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\levels.rpf --offset 0x11BBE6000 --dump-schema --limit 5
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf --offset 0x1C35B000
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf --offset 0x1AF3D000
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf --offset 0x1B1BB000
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf --offset 0x1B871000
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf --offset 0x00633000
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf --offset 0x1AA07000
python -B tools/hash_resolver.py resolve-pso D:\Games\GTA6\data.rpf --offset 0x1C33F000
```

---

## 6. Open Questions

1. **Unresolved `LSCH`/`LENM` schema identifiers (`95.5%` of `data.rpf` members, `97.8%` of `data.rpf` structs):** RAGE 9 strips most C++ PSO reflection strings from retail builds (**Hypothesis:** `-fno-rtti`, see [executable_scarlett.md](executable_scarlett.md) §6; `LSCH` stores only 32-bit `atLiteralStringHash`). Expanding resolution further requires harvesting additional structured vocabularies (e.g., `PRD0` localization/audio metadata keys or GTA V/RDR2 parCodeGen symbol dictionaries).
2. **AWC 29-bit `stream_id` and `audio.rpf` wave names:** Current harvest sources do not include RAGE audio metadata (`.dat166`/`.dat581`) wave/speech names, leaving AWC `stream_id` resolution at effectively `0%` (1 random 29-bit collision in 4,516 IDs).
3. **Unresolved `ATHASHSTRING64` namespaces (`ns=0x02..0x0F`):** While `ns=0x05` (`CBaseArchetypeDef +0x008`) is verified 100% (`1,082/1,082`) as `atHash64(drawable_stem)`, the exact plaintext naming conventions for `ns=0x02` (`.ytd`), `ns=0x03`, `ns=0x06`, `ns=0x07`, and `ns=0x0F` (`CMapData +0x010..+0x048`) need systematic cross-archive verification.
4. **32-bit JOAAT false positives from `.rdata`:** Adding `106,577` short/generic `.rdata` tokens introduces occasional 32-bit JOAAT collisions on `LSCH` roots (e.g., `0x03C43F68 -> tos`, `0x68C27E33 -> version`). Filtering or confidence-scoring short lowercase tokens when resolving `LSCH` struct names (which are conventionally PascalCase C++ types) would reduce noise.
