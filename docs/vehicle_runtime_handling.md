# Vehicle Handling at Runtime (`game_scarlett_master.exe`, static research)

Where a running game keeps vehicle handling, and how a single-player tuner plugin (fireball-mods on fireball-core) could reach the local player's vehicle and its handling components. This is **static** research on the executable on disk: RVAs, struct offsets, counts. Nothing here has been checked against a running game yet, so every layout and meaning below is a **Hypothesis:** until the live session in §4 confirms it.

> **Tool:** [`tools/vehicle_runtime_scan.py`](../tools/vehicle_runtime_scan.py) (`static`, `descriptors`, `ids`, `find`), on top of [`tools/exe_addrmap.py`](../tools/exe_addrmap.py) (`xref`, `callers`, `ptrrun`, `strings`, `rtti`, `stores`) and [`tools/handling_inspect.py`](../tools/handling_inspect.py) (`pso_decode`, `hash_resolver`).
> **Build:** PE timestamp `0x6AF783D4`, as in [exe_address_map.md](exe_address_map.md). All addresses are RVAs (VA = image base + RVA). A rebuild moves them.
> **Scope:** RVAs, offsets, counts and hash values only. No instruction listings or code bytes are in this doc. Where an offset was read from the operands of one function, the doc says so and labels it **Hypothesis:**.
> **Handling data:** The PSO side (record struct `0x90779A14` = `CHandlingEntry`, components, `1,097` records) is in the hub [vehicle_handling_rage9.md](vehicle_handling_rage9.md), whose §5 "For fireball-mods" summarises this doc's chain for a tuner.
> **Names:** This doc and `vehicle_runtime_scan.py` use the pre-T062 labels. The hash-confirmed struct names (hub V13) are: BasePhysics = `ChassisHandlingData`, DrivetrainTraction = `WheelsHandlingData`, Transmission = `DrivetrainHandlingData`, EngineFluids = `EngineHandlingData`, TopSpeed = `WheelsDownforceHandlingData`, Suspension = `SuspensionInfo` (nested in `SuspensionHandlingData` `0xC746F5ED`), Damage = `VehicleDamageHandlingData`, BikeHandling = `BikeHandlingData`, `0xF162038F` = `FlyingHandlingData`. FlyingHandling `0x6D59C63D` is a descriptive label (nested in `0xF162038F` / `0x6BBB5D79`).

---

## 1. Overview

**Summary of the chain:**

| Link | Status | Where |
| :--- | :--- | :--- |
| Local player → player ped | **not found yet** | §2.7 |
| Player ped → current vehicle | **not found yet** | §2.7 |
| Vehicle entity → handling, per-entity set: `+0x9C` typed id → id lookup `0x04FE37F0` → set | found statically (**Hypothesis:** layout) | §2.4, §2.5 |
| Vehicle entity → handling, model record: `+0x20` archetype → `s16 +0x3C8` → array `0x08FE66B8` | found statically (**Hypothesis:** layout) | §2.3, §2.5 |
| Handling set / record → component (BasePhysics, …) → field (`fMass` at `+0x08`) | found statically (**Hypothesis:** layout) | §2.2, §2.5 |

**Main finding.** The PSO struct hash of the handling record and of each of the 8 handling structs below (6 top-level components plus the nested, non-virtual `SuspensionInfo` and `FlyingHandling`) appears exactly once in the image, inside a parser struct descriptor in `.data`. From each descriptor the tool follows a chain of links:
- **Accessor leaf:** each descriptor has an 8-byte leaf that returns the descriptor pointer.
- **Vtable:** the accessor sits at slot 1 of a small vtable. That vtable is the runtime class vtable of the component.
- **Clone:** slot 3 of the vtable allocates exactly the component's size, 6 of 6 times.
- **Consumers:** the 138 functions that use a descriptor fetch their components through one of two lookups:
  - **Id lookup `0x04FE37F0`, called by 97 of the 138.** Its argument is a typed id loaded from `[entity+0x9C]`.
  - **Index lookup `0x05289D30`, called by 5.** Its argument is an `s16` loaded from `[archetype+0x3C8]`. It indexes a global array of handling records (one record per handling name).

**Shared or per-vehicle (verdict, Hypothesis).** There are two levels:
- **Model level:** a shared handling record per model, in the global array.
- **Instance level:** a per-entity component set, reached by the entity's typed id.

Most handling consumers read the per-entity set. Function `0x001F2F70` reads `BasePhysics+0x08` from both levels, which looks like a "current vs model" comparison. Components have a Clone slot, so the per-entity set is most likely a **per-vehicle copy** of the model record's components.

This depends on one assumption: that the id at `+0x9C` is per entity rather than per archetype. §4 gives the decisive live test: two vehicles of the same model, each checked for its own set.

**Stores.** None of the 43 `*Store` names in [exe_address_map.md §4.8](exe_address_map.md) holds handling or vehicle model data (§2.8). In current fireball-core, `get_store_singleton` is a stub that returns `NULL` for every name. A tuner should use `resolve_engine_symbol("fb.image")` (image base) plus the RVAs below.

---

## 2. Layout

### 2.1 Handling struct descriptors and member tables (`static` §1, `descriptors`)
Each struct hash is the PSO struct name hash (`atLiteralStringHash`) from the handling PSO (`data.rpf @ 0x1C35B000`). Across all `199` structs in that PSO, `31` (`0x00000100..0x0000011E`) are PSO-synthetic Swiss-table helper structs and **`168` are real C++ structs** (`1` root `0xC182020B` + `1` `HandlingRecord` + `60` top-level components + `92` nested structs + `14` schema-only sub-structs). All **`168/168`** have a unique `parStructureStaticData` descriptor in `.data` (`descriptors --verify`).

#### Struct descriptor header (`head`, in `.data`)
All offsets are relative to `head` (`hash_rva - 0x10`):

| Offset | Size | Type | Content |
| :--- | ---: | :--- | :--- |
| `+0x00` | 8 | `u64` | Runtime `parStructure*` (zero in PE; populated by static initialisers and returned by the accessor leaf) |
| `+0x08` | 8 | `DIR64` | Pointer to the packed `mem_table` blob in `.data` |
| `+0x10` | 4 | `u32` | `struct_hash` (`atLiteralStringHash`, matches PSO `LSCH`) |
| `+0x14` | 4 | `u32` | `struct_size` in bytes (`168/168` == PSO `sd.size`) |
| `+0x18` | 2 | `u16` | `flags`: bits `7..9` (`(u18 & 0x0380) >> 7`) = `log2(align)` (`(u18 & 0x0380) << 1 == pso_flags` on `168/168`); bit `10` (`0x0400`) = `HAS_VIRTUALS` (`bool(u18 & 0x0400) == (first_offset >= 8)` on `168/168`) |
| `+0x1A` | `4 × cnt` | `u32[cnt]` | Byte offset of each member inside the C++ struct (`1,531/1,531` == PSO member offsets) |

| Struct | Hash | Head | Size | `u18` (virt / align) | Members (`nz` def) | Member table (`bytes`) | Head RIP refs | Functions |
| :--- | :--- | :--- | ---: | :--- | ---: | :--- | ---: | ---: |
| HandlingRecord | `0x90779A14` | `0x06C51068` | 72 | `0x0580` (Y / 8) | 3 (0) | `0x06C50F72` (245) | 3 | 2 |
| BasePhysics | `0xB4E0F8B0` | `0x06DC9DC8` | 208 | `0x0600` (Y / 16) | 24 (15) | `0x06C39998` (1,178) | 56 | 46 |
| DrivetrainTraction | `0xEDF48412` | `0x06DC9BC0` | 528 | `0x0580` (Y / 8) | 97 (64) | `0x06C3A822` (4,936) | 65 | 53 |
| EngineFluids | `0x88D3A1A3` | `0x06D7A268` | 352 | `0x0580` (Y / 8) | 47 (15) | `0x06C3D0D2` (2,421) | 22 | 21 |
| TopSpeed | `0x0DA11ED9` | `0x06C3A2A0` | 40 | `0x0580` (Y / 8) | 8 (8) | `0x06C3A128` (371) | 5 | 4 |
| Suspension | `0xBDAF2DC0` | `0x06C3C4F8` | 240 | `0x0180` (N / 8) | 45 (14) | `0x06C3BBB0` (2,371) | 4 | 3 |
| Damage | `0x7475B8EA` | `0x06C40ED8` | 40 | `0x0580` (Y / 8) | 7 (6) | `0x06C40D88` (336) | 5 | 4 |
| FlyingHandling | `0x6D59C63D` | `0x06C49270` | 160 | `0x0200` (N / 16) | 29 (6) | `0x06C48CEA` (1,413) | 3 | 2 |
| BikeHandling | `0x53C1E998` | `0x06CD95C0` | 168 | `0x0580` (Y / 8) | 40 (18) | `0x06C434AB` (1,843) | 31 | 26 |

*(Additional key containers decoded identically: `0x6FDD2F18` `DrivetrainHandlingData` (Transmission) `head 0x06C3E460`, `mt 0x06C3DA88`, 248 B, `0x0580`, 50 members; `0xC746F5ED` `SuspensionHandlingData` (the T057 label "Chassis" was wrong, T054) `head 0x06C3C930`, `mt 0x06C3C676`, 72 B, `0x0580`, 9 members; `0xF162038F` `FlyingHandlingData` (flying wrapper) `head 0x06DC9D98`, `mt 0x06C4DFE2`, 352 B, `0x0600`, 5 members.)*

#### Member table blob (`mem_table`, at `head+0x08`)
- `+0x00` (`u8`): header byte (`0x00` in `168/168`).
- `+0x01` (`u16`): `member_count` (`cnt`).
- `+0x03` (`u16[cnt]`): `record_offsets[cnt]`, each a byte offset relative to `mem_table` pointing to the start of member `i`'s record.
- **Inline child records:** For `ARRAY` (`0x0D`) and `MAP` (`0x10`) members, their anonymous child member records (`Item` = `0x063FA3F2`, `Key` = `0x6098A50E`, `Value` = `0xF4E53011`) sit inside the same blob immediately before their parent record and are referenced by `DIR64` pointers inside the parent record. Every byte of all **`168/168`** `mem_table` blobs is covered with zero gaps and zero overlaps (`descriptors --verify`).

#### Per-member record layout
Every member record (top-level or child) starts with a **36-byte (`0x24`) common header**:

| Offset | Size | Type | Content |
| :--- | ---: | :--- | :--- |
| `+0x00` | 24 | `u8[24]` | Zero in PE (`0` non-zero across all `1,661` records). **Hypothesis:** runtime `parMember` / vtable scratch slots populated at startup |
| `+0x18` | 4 | `u32` | `name_hash` (`atLiteralStringHash`, matches PSO `LSCH`) |
| `+0x1C` | 1 | `u8` | `type` (`parMemberType::Enum`) |
| `+0x1D` | 1 | `u8` | `subtype` (`parMember*::SubType`) |
| `+0x1E` | 2 | `u16` | `flags1`: `0x0001` on scalars, vectors, strings, enums, bitsets, GUID refs; `0x0009` on `STRUCT`/`ARRAY`/`MAP` |
| `+0x20` | 2 | `u16` | `flags2`: `0xFFFF` on all 17 handling types (`0xFFFE` on `0x22 GUID_REF` in base class `0xCA59C20B`) |
| `+0x22` | 2 | `u16` | `extra`: hash namespace ID for `ATHASHSTRING32` (`14`/`30`) and `ATHASHSTRING64` (`5`), matching PSO `sub_type` on `50/50` top-level members; `0` otherwise |

The payload at `+0x24` is fixed-size per `type` (18 distinct `(type, subtype)` pairs across the 168 structs + inherited base `0xCA59C20B`, **100% bijective** with PSO `psoType`):

| Exe `(type, sub)` | Rec size | PSO type | Payload from `+0x24` |
| :--- | ---: | :--- | :--- |
| `(0x00, 0x00)` | 44 B | `0x01 BOOL` | `+0x24` `f64` default (`0.0` or `1.0`) |
| `(0x05, 0x00)` | 44 B | `0x14 S32` | `+0x24` `f64` default (exact integer stored as IEEE-754 double) |
| `(0x07, 0x00)` | 44 B | `0x21 FLOAT` | `+0x24` `f64` default (`0` non-finite across all floats) |
| `(0x0B, 0x07 / 0x0B / 0x0E)` | 40 B | `0x4A ATFINALHASHSTRING` / `0x4D ATHASHSTRING32` / `0x4F ATHASHSTRING64` | `+0x24` `u32 = 0` (hash namespace in `+0x22` for `0x0B`/`0x0E`) |
| `(0x0C, 0x00 / 0x03)` | 92 B | `0x05 STRUCT` / `0x07 POINTER64` | `+0x24..+0x5B` (56 B zeroed in PE). `140/140` records have a `.text` RIP reference at `+0x24` (**Hypothesis:** static init writes the target `parStructure*` there) |
| `(0x0D, 0x00 / 0x01 / 0x0A)` | 64 B | `0x52 ARRAY_ATARRAY` / `0x53 ARRAY_ATFIXEDARRAY` / `0x5C ARRAY_ATVECTOR` | `+0x24` `u32 elem_size`; `+0x28` `u32 = 0`; `+0x2C` `u32 fixed_count` (for `sub=0x01`, else `0`); `+0x30` `DIR64` → element record; `+0x38` `DIR64` → `.bss` callback/resize slot (`0` on `sub=0x01`) |
| `(0x0E, 0x01)` | 55 B | `0x62 ENUM32` | `+0x24` `i64` default; `+0x2C` `DIR64` → 32-B `parEnumData`; `+0x34` `u8[3] = 0` |
| `(0x0F, 0x00)` | 55 B | `0x65 BITSET32` | `+0x24` `i64` default; `+0x2C` `DIR64` → 32-B `parEnumData`; `+0x34` `u16 num_bits` (`18/18` == PSO `flags`); `+0x36` `u8 = 0` |
| `(0x10, 0x03)` | 68 B | `0x75 MAP_ATFLATHASHMAP` | `+0x24`/`+0x2C` `DIR64` → `.bss` slots; `+0x34` `DIR64` → key record; `+0x3C` `DIR64` → value record |
| `(0x13, 0x00)` / `(0x14, 0x00)` | 52 B | `0x31 VEC3V` / `0x33 VEC3V_ALT` | `+0x24` `f32[4]` default (`x, y, z, 0`) |
| `(0x22, 0x00)` | 36 B | `0x08 GUID_REF` | Common header only (observed in inherited base `0xCA59C20B`) |
| `(0x24, 0x00)` | 52 B | `0x34 VEC4V` | `+0x24` `f32[4]` default (`x, y, z, w`) |

#### Enum / bitset descriptor (`parEnumData`, 32 B in `.data`)
Pointed to by `+0x2C` of every `ENUM`/`BITSET` member record (`34` distinct descriptors = all `34/34` enums in the handling PSO `LENM`):
- `+0x00` (`DIR64`): pointer to packed 12-byte value entries `{u32 name_hash, i64 value}` in `.rdata`, terminated by `{0, -1}` (`34/34`).
- `+0x08` (`u64`): `0` (`m_Names` string table stripped in `master`).
- `+0x10` (`u64`): `0`.
- `+0x18` (`u32`): `enum_hash`; `+0x1C` (`u16`): `count`; `+0x1E` (`u16`): `flags`.
- **Flags rule (`34/34`):** Bit 3 (`0x0008`) is set (`0x0009`, `32/34`) iff the enum values are contiguous `0..count-1`; the `2` enums starting at `-1` (`0xF9202DF0`, `0x7A8433C3`) have `flags = 0x0001`.
- **PSO cross-check:** `34/34` match `LENM` `(value, name_hash)` lists identically.

#### PSO cross-check, inheritance, and min/max bounds
- **Members (`1,531/1,531` exe, `1,533/1,533` PSO):** Every exe member across all `168` structs matches PSO `(name_hash, offset, type)` (`1,531/1,531`), plus `130/130` array/map child types. Only one struct (`0xCDAFF092`) has `2` extra PSO-flattened members (`+0x08 0xACEC22BE`, `+0x10 0xD8CBE729`); both come from its base class `0xCA59C20B` (`head 0x06BC9C30`, `mt 0x06BC9BD6`, size 24), accounting for `1,533/1,533` (`100%`).
- **Min/max/step bounds (verified absent):** Retail `game_scarlett_master.exe` strips widget `min`/`max`/`step` attributes (just like `parEnumData` name strings): `168/168` `mem_table` blobs have `0` spare bytes, and `44`-byte scalar records hold only the `f64` default. Safe tuner bounds for T058 therefore combine these exe defaults with the shipped PSO `[min .. max]` ranges (`descriptors --struct ... --with-pso-ranges`).

#### Decoded defaults vs. shipped PSO ranges (BasePhysics, TopSpeed, Damage)
From `descriptors --struct BasePhysics --struct TopSpeed --struct Damage --with-pso-ranges`:

| Struct / Offset | Hash | Name (confirmed `C`) | Type | Exe default | Shipped PSO `[min .. max]` (`n`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **BasePhysics** `+0x08` | `0x23762435` | `fMass` (`C`) | `FLOAT` | `1` | `[0.3 .. 400000]` (388) |
| `+0x0C` | `0x864AAADD` | `fInitialDragCoeff` (`C`) | `FLOAT` | `1e-05` | `[0 .. 0.035]` (388) |
| `+0x10` / `+0x14` / `+0x18` / `+0x1C` | `0xCAAB66D0` / `0x54FE5761` / `0xDDDD9A88` / `0xC8338427` | — | `FLOAT` | `0` / `1` / `1` / `0.2` | `[0..1e-6]` / `[0.5..9]` / `[0.6..1]` / `[0.2..0.2]` (388) |
| `+0x20` / `+0x30` / `+0x40` | `0x9044A6A6` / `0x95D1533A` / `0xFC208AA4` | `CentreOfMassOffset` (`C`) / `InertiaMultiplier` (`C`) / — | `VEC3V_ALT` | `(0,0,0)` / `(1,1,1)` / `(0,0,0)` | *(vector)* |
| `+0x50` / `+0x60` / `+0x70` / `+0x80` / `+0x90` | `0x5A80B404`..`0xDE6FE440` | `LinearC`/`V`, `AngularC`/`V`/`V2` (`C`) | `VEC3V_ALT` | `(0.01,0.01,0.01)` (`AngularC`: `0.02`) | *(matches T053's 349/388 default cluster)* |
| `+0xA0` | `0x4B621302` | `Flags` (`C`) | `BITSET32` | `0` (8 bits, `0xC102E9B4`) | `[0 .. 128]` (388) |
| `+0xA8..+0xB4` | `0x77A1ED1E`..`0xDB168067` | — (4 floats) | `FLOAT` | `0` | `[0..0]` ×3, `[0..0.5]` (388) |
| `+0xB8` / `+0xBC` | `0x6107AA32` / `0xEDEA4B9E` | `fSlowSpeedGroundClearance` / `fHighSpeedGroundClearance` (`C`) | `FLOAT` | `0.25` / `0.5` | `[0 .. 0.65]` / `[0.17 .. 0.8]` (388) |
| `+0xC0` / `+0xC4` | `0xBD12DA18` / `0xD1D7A83B` | `fMinGroundClearanceSpeedThreshold` / `fMax...` (`C`) | `FLOAT` | `7` / `7` | `[0.1 .. 7]` / `[3 .. 14.5]` (388) |
| **TopSpeed** `+0x08..+0x18` | `0x8BAEDE6C`..`0xDD3CD3C9` | — (5 floats) | `FLOAT` | `0.5`, `0.9`, `0.2`, `0.3`, `1` | `[0.345..0.56]`, `0.665`, `0.035`, `0`, `[0.4..1]` (125) |
| `+0x1C` | `0x2F5D6699` | `fMaxSpeed` (`C`) | `FLOAT` | `49.6` | `[55 .. 85]` (125) |
| `+0x20` / `+0x24` | `0xDE00A25F` / `0xAF022437` | — (2 floats) | `FLOAT` | `1` / `1` | `[1 .. 1]` (125) |
| **Damage** `+0x08..+0x18` | `0x453939B1`..`0x2AC59259` | `fCollision`/`Weapon`/`Deformation`/`EngineDamageMult` (`C`), +1 | `FLOAT` | `1` (all 5) | `[0.7..1]`, `[1..1.5]`, `[0.7..1]`, `[1..1.5]`, `[0.2..1]` (10) |
| `+0x1C` | `0x3F4BACD4` | `fWeaponDamageScaledToVehHealthMult` (`C`) | `FLOAT` | `0.5` | `[0.5 .. 0.5]` (10) |
| `+0x20` | `0x4B621302` | `Flags` (`C`) | `BITSET32` | `0` (4 bits, `0xFF271538`) | `[0 .. 2]` (10) |

### 2.2 Component classes: accessor, vtable, Clone (`static` §2)

| Struct | Accessor leaf | Vtable (slot 1 = accessor) | RIP refs to vtable | Slot 3 (Clone) | Alloc size | = size |
| :--- | :--- | :--- | ---: | :--- | :--- | :---: |
| HandlingRecord | `0x00A64430` | `0x06559A90` | 6 | — | — | — |
| BasePhysics | `0x008DFEE0` | `0x06559480` | 2 | `0x00FAF1B0` | `0xD0` | yes |
| DrivetrainTraction | `0x008DFED0` | `0x065594C0` | 3 | `0x054DEE80` | `0x210` | yes |
| EngineFluids | `0x0147E180` | `0x06559500` | 4 | `0x01F7FB90` | `0x160` | yes |
| TopSpeed | `0x03E32620` | `0x065594A0` | 2 | `0x0209F550` | `0x28` | yes |
| Suspension | `0x03E32410` | none (non-virtual value struct: `u18 = 0x0180`, first member `+0x00`) | — | — | — | — |
| Damage | `0x03E2F910` | `0x06559640` | 2 | `0x03E2F920` | `0x28` | yes |
| FlyingHandling | `0x03E2BE00` | none (non-virtual value struct: `u18 = 0x0200`, first member `+0x00`) | — | — | — | — |
| BikeHandling | `0x03E2E0B0` | `0x06559740` | 2 | `0x03E2E0C0` | `0xA8` | yes |

**The vtable run.**
- **Range:** All seven vtables sit in one `.rdata` pointer run, `0x06559480`–`0x06559AA0`. It has 196 slots with a kind period of 4 (`ptrrun`).
- **Shared slot 2:** `0x05413E80` fills 48 slots.
- **Hypothesis:** These are the 4-slot vtables of the parsable handling classes: `[0]` destructor, `[1]` `GetStructure` accessor, `[2]` shared, `[3]` Clone.

**Clone.** All 6 slot-3 functions start by calling `0x04F97130` with exactly the struct size.
- **Hypothesis:** `0x04F97130` is `operator new`, and slot 3 is `Clone()` (allocate, set vtable, copy).
- **The record has no Clone:** HandlingRecord's vtable has only 2 slots before the run ends.

**Live anchor.** A heap component of class X begins with the qword `image_base + vtable_RVA(X)`. `find --vtable` searches for that value.

**Who installs the record vtable `0x06559A90`.** Six functions reference it:
- **Static initialisers:** `0x03CF00F0` is entry 156 of the C++ initialiser list `0x0678F688`, and `0x05C3B9B0` is a static initialiser.
- **Address-taken factory:** `0x03E26CA0` (56 bytes, 0 E8 callers, 1 RIP reference).
- **Destructor:** `0x00EE1A20`.
- **Two leaf ranges:** `0x00A98210` and `0x05EFE110`. Leaf ends are upper bounds, so these two are unclassified.
- **Hypothesis:** No gameplay function constructs a whole handling record. Records are created once, at load.

### 2.3 Model level: global handling record array (`static` §3, §5)

| RVA | Section | Use (**Hypothesis:**) | Evidence |
| :--- | :--- | :--- | :--- |
| `0x05289D30` | `.text` (leaf, 48 B) | `GetHandlingByIndex(int idx)`: returns `array[idx]`, or `array[0]` when `idx <= 0` or `idx >= count` | 37 `E8` sites from 35 functions; 18 of 37 load the argument with `movsx16 [reg+0x3C8]` right before the call (control: 0 of 5,000 random sites) |
| `0x08FE66B8` | `.bss` | `atArray` data pointer (qword): handling record pointers | read by `0x05289D30`; 16 RIP hits, 9 functions (`xref`) |
| `0x08FE66C0` | `.bss` | `u16 count` (`+0x0A` = capacity, Hypothesis) | 19 RIP hits, 6 functions |
| `0x08FE6758` | `.bss` | static default record. `0x05813410` stores `0x314B0C48` (record key, unresolved hash) at `0x08FE6760` and appends it to the array, so it is index 0 | `static` §5 |
| `0x05C3B9B0` | `.text` | static initialiser that zeroes the array and writes the record vtable `0x06559A90` into the static record | refs both (`static` §2, `xref`) |

**Hypothesis:** The live count at `0x08FE66C0` equals the PSO record count (`1,097`) plus the default record. `0x00EF9A50` loops over the array and stores each record's own index at `record+0x40`.

### 2.4 Instance level: typed-id lookup (`static` §3)
`0x04FE37F0` (leaf, 80 B) takes a u32 id. It reads three `.bss` globals: `0x0ABBDFE4`, `0x0ABBDFF0` and `0x0ABBE000`. They have 464, 466 and 417 RIP hits across 155, 155 and 104 `.pdata` functions, most of them inline copies of the same lookup.

**Constants in the leaf:**
- `and 0x3E0000`, then `cmp 0x40000` (id type 2 in bits 17..21)
- `and 0x1FFFF` (index)
- `add 0x17` (column 23)
- pool fields `+0x178` (stride) and `+0x170` (base)

**Address formula (Hypothesis:)**
```
if ((id & 0x3E0000) != 0x40000) -> none                     ; id type 2
ncols = u32  [image+0x0ABBDFE4]
table = u64  [image+0x0ABBDFF0]                             ; u16 slots
slot  = u16  table[(id & 0x1FFFF) * ncols + 0x17]           ; 0xFFFF -> none
mgr   = u64  [image+0x0ABBE000]
set   = u64 [mgr+0x170] + slot * u64 [mgr+0x178]            ; per-id handling set
```

**Argument source.** 376 `E8` sites from 353 functions. 132 of them (35.1%) load the argument with `mov32 [reg+0x9C]` right before the call. At random call sites the same load appears in 2.6% (seed 17) and 3.5% (seed 5) of cases.
- **Hypothesis:** `+0x9C` is the entity's typed id. It is also passed to other id-keyed lookups, which explains the non-zero control.
- **Other kinds:** The same leaf shape with column `0x2C` and pool fields `+0x2C0`/`+0x2C8` sits at `0x04FE39F0`. So the table maps one id to several component kinds, like an entity-component store.

### 2.5 Runtime layouts (**Hypothesis:**, read from the operands of `0x01527120`, `0x01A5DC80` and `0x001F2F70`)

**Handling record** (`0x08FE66B8[i]`, 72 B):
| Offset | Type | Meaning |
| :--- | :--- | :--- |
| `+0x00` | ptr | vtable `0x06559A90` |
| `+0x08` | u32 | record key (PSO key at `+0x08` is `joaat_lower(model)`; default record `0x314B0C48`) |
| `+0x18` | ptr | component pointer array (indexed by the map's value index) |
| `+0x20` | u32 | map group count (power of two; `0` = empty) |
| `+0x28` | ptr | map groups |
| `+0x40` | u32 | own index in the global array (written by `0x00EF9A50`) |

**Per-id handling set** (from §2.4): the same map type, shifted by `+0x10`. The component pointer array is at `+0x28`, the group count at `+0x30` and the groups at `+0x38`.

**Component map** (both containers):
- **Groups:** Each group is `0x90` bytes: 16 control bytes, then 16 slots of `{u32 key, u32 value_index}`.
- **Key:** The u32 at `[*(descriptor head)]+0x68`. **Hypothesis:** That is the struct hash from §2.1.
- **Probing:** The probe hashes the key with the murmur3 `fmix32` constants `0x85EBCA6B`/`0xC2B2AE35`. The low 7 bits are the tag, and `(h >> 7) & (groups - 1)` is the first group. A control byte with its sign bit set means an empty slot.
- **Simpler lookup for a plugin:** Walk every slot whose control byte is `< 0x80`. Take `comp = values[value_index]`, and identify the component by its vtable qword (§2.2) instead of hashing.

**Components:** The fields follow the PSO layout, starting with the vtable at `+0x00`. `BasePhysics+0x08` = `fMass` (f32), the same offset as in the PSO.
- **Both levels are read:** `0x001F2F70` reads `+0x08` of the record's BasePhysics component and of the per-id set's BasePhysics component.
- **Where it sits:** It is slot `0x06535F20` (index 190) of the 196-slot vtable `0x06535930`. That vtable is in a 7-vtable family in the `exe_addrmap.py vtables` output.
- **Hypothesis:** `0x06535930` is a vehicle-side class.

### 2.6 Entity and archetype offsets (**Hypothesis:**)

| Object | Offset | Type | Meaning | Static support |
| :--- | :--- | :--- | :--- | :--- |
| entity | `+0x9C` | u32 | typed id (type 2 for the handling lookup) | 132 / 376 id-lookup sites (§2.4) |
| entity | `+0x20` | ptr | archetype (model info) | `0x001F2F70`: `[entity+0x20]` → `+0x3C8` → index lookup |
| entity | `+0x30` | u8 | entity type; `0x001F2F70` requires `== 2` before both lookups | operand read |
| archetype | `+0x3C8` | s16 | handling index into `0x08FE66B8` | 18 / 37 index-lookup sites (§2.3) |

Some callers reach the entity as `[obj+0x08] & ~0xF` (a tagged back-pointer from a sub-object) or as `[obj+0x48]`.

### 2.7 Player → vehicle: not found yet
What was tried, and why it does not reach the chain:
- **Strings:** `strings --grep handling` finds 2 runs: `common:/data/ai/DefaultVehicleAiHandlingEntry` and a GDK DLL name. A grep for `fMass|handlingId|CHandling|HandlingData|handling.meta|CVehicle|CPed|CPlayer|CAutomobile|ModelInfo` finds 2: `ModelInfo` and `GenericVehicle`.
- **RTTI:** None of the 204 TypeDescriptors or 94 COL vtables mention `vehicle` or `handling`. `player` matches only 10 rows, all `xbox::services` multiplayer classes. Game classes are RTTI-stripped ([exe_address_map.md §2.3](exe_address_map.md)).
- **Debug-name strings:** `PedVehName`/`PedFlg` (`0x02633C70`, `0x0262EEC0`, `0x0262FE50`) and `focusPed` (`0x0261AC20`) are used by functions that serialise a stored hash or id value. They do not follow a pointer from a ped to a vehicle.
- **Hypothesis:** Entities refer to each other by typed id (§2.4), so a ped may store its vehicle's **id**, not a pointer. A global for the local player, or the player's vehicle id, should then show up as a type-2 id in a `.bss` snapshot. `ids` (§4) searches for exactly that.

### 2.8 `*Store` singletons and fireball-core
- **No handling store:** No §4.8 store is for handling, vehicle model infos or entities.
- **Nearest neighbours:** `FragmentStore` (vehicle `.yft`), `DrawableStore`, `TxdStore` and `MapTypesStore` (archetype `.ytyp`). They are resources, not handling.
- **The handling container:** The handling record array is a plain `atArray` in `.bss` (§2.3), not a store.
- **fireball-core today:** `fb_svc_get_store_singleton` in `C:\dev\fireball-core\src\core\fb_core.c` returns `NULL` for every name.
- **What a tuner should use:** `resolve_engine_symbol("fb.image")`, which the `state_scan` example uses for the image base, plus `title_mem_read_u32` at `image + RVA`.

---

## 3. Field semantics

**Read path for a tuner** (each step **Hypothesis:** until §4):
1. **Vehicle → id:** `id = u32 [vehicle+0x9C]` (vehicle = player's vehicle, link not found yet).
2. **Per-vehicle set:** Apply the §2.4 formula to the id.
3. **Model record** (alternative): `arch = [vehicle+0x20]`, then `idx = s16 [arch+0x3C8]`, then `rec = [[image+0x08FE66B8] + idx*8]`. Or scan all `count = u16 [image+0x08FE66C0]` records for `u32 [rec+0x08] == joaat_lower(model)`. This needs no vehicle pointer at all.
4. **Component:** Walk the set's or record's map (§2.5). Pick the component whose first qword is `image + 0x06559480` (BasePhysics = `ChassisHandlingData`), `0x065594C0` (DrivetrainTraction = `WheelsHandlingData`), `0x06559500` (EngineFluids = `EngineHandlingData`), `0x065594A0` (TopSpeed = `WheelsDownforceHandlingData`), `0x06559640` (Damage = `VehicleDamageHandlingData`) or `0x06559740` (BikeHandling = `BikeHandlingData`). The vtables of `DrivetrainHandlingData`, `SuspensionHandlingData` and the other top-level types are not mapped yet (`static` covers only the 9 structs of §2.1).
5. **Field:** Use the PSO field offsets from T052–T055. Example: `fMass = f32 [BasePhysics+0x08]`.

**Shared vs per-vehicle** (**Hypothesis:**):
- **Model level:** One record per handling name, shared by every vehicle of that model. It is created at load (§2.2, §2.3).
- **Instance level:** A per-entity set, read by most physics code (97 of 138 handling-descriptor users).
- **Likely effect of writes:** A tuner should write the per-vehicle component for an immediate effect on the current car only. Writing the model record probably affects only vehicles created afterwards, if sets are cloned at spawn.
- **If the id is per archetype:** Both levels would be per model, and writes would affect every vehicle of the model.

---

## 4. Live confirmation plan (owner at the keyboard, T036-style)

**Setup.** As T036: the VIctory diag build plus fireball-core `state_scan`, with snapshots to `D:\GTA6-work\T057\snaps`. Snapshots copy only the title image's writable sections (`.data`/`.bss`). Heap objects are reached by reading pointers, not from the `.bin`.

**A. Watch only** (no writes). Add these RVAs to `watch.txt`:

| RVA | Expect (**Hypothesis:**) |
| :--- | :--- |
| `0x08FE66C0` | low u16 = record count, about 1,097 + 1, constant in world; high u16 = capacity ≥ count |
| `0x08FE66B8` / `0x08FE66BC` | heap VA, low and high halves; constant |
| `0x08FE6760` | `0x314B0C48` (default record key) |
| `0x08FE6758` / `0x08FE675C` | `image_base + 0x06559A90` (record vtable) |
| `0x0ABBDFE4` | small `ncols` (≥ `0x2D`, since columns `0x17` and `0x2C` are used) |
| `0x0ABBDFF0` / `0x0ABBDFF4`, `0x0ABBE000` / `0x0ABBE004` | heap VAs |

If `0x08FE6758` holds `image_base + 0x06559A90` and `0x08FE6760` holds `0x314B0C48`, the model-level anchors are confirmed.

**B. Snapshots** (F9), labelled in the sidecar or with `--state`:

| Snap | Player state |
| :--- | :--- |
| S0 | on foot |
| S1 | in car A, standing still |
| S2 | in car A, driving |
| S3 | in car A2: a second car of the same model as A (for example two `zion2`) |
| S4 | in car B: a different model, with a very different `fMass` from [vehicle_shatter_and_tuning.md §4](vehicle_shatter_and_tuning.md): `zion2` 1,710 kg vs `caddy` 400 kg |
| S5 | on foot again |

Run:
```
python tools/vehicle_runtime_scan.py ids D:\GTA6-work\T057\snaps --state 0=foot --state 1=car:A --state 2=car:A --state 3=car:A2 --state 4=car:B --state 5=foot
python tools/vehicle_runtime_scan.py ids D:\GTA6-work\T057\snaps ... --ptr
```
- **Typed-id slots:** A `.bss` slot that holds a type-2 id equal for S1/S2 and different for S3 and S4 is a candidate for the player's vehicle id. So is a pointer slot with `--ptr`. Its index part is `id & 0x1FFFF`.
- **A vs A2:** Different ids for A and A2 confirm per-entity ids. Then the per-id set (§2.4) is per vehicle.
- **No result:** If nothing shows up, the link lives on the heap (player ped object). Step C then needs a pointer walk from a `.bss` pointer found with `--ptr`.

**C. Pointer walk** (needs reads outside the image, see the handoff for the proposed `state_scan` feature):
- **Records:** Read `count` records from `0x08FE66B8`. For the record with `+0x08 == 0xB8E2AE18` (`zion2`), the BasePhysics component (vtable `0x06559480`) should hold `+0x08 == 1710.0f`. This confirms §2.5.
- **Per-vehicle sets:** With the S1 id, compute `set` (§2.4) and find its BasePhysics component.
  - **Per-vehicle copy:** `set(A) != set(A2)` with different component pointers.
  - **Shared components:** the same component pointer as the record.
- **Offline alternative:** Given any raw dump of those heap ranges, `find dump.bin --base <VA> --f32 1710 --vtable 0x06559480 --image-base <base> --refs` lists every `fMass` copy and every pointer to it.

**D. Write test** (F11, last). Write `fMass` of the per-vehicle component for car A. Check three things:
- car A's behaviour changes;
- car A2 is unchanged (per-vehicle copy);
- the model record keeps its value.

The current `write_tests` take image RVAs only (see handoff).

---

## 5. Verification
All commands run from the repo root. `--game-dir` defaults to `D:\Games\GTA6`; outputs go to `D:\GTA6-work`. Numbers are from runs on 2026-11-25.

```text
python tools/vehicle_runtime_scan.py static --out D:\GTA6-work\T057
# §1 9/9 hashes: exactly 1 hit each, all in .data; head = hash RVA - 0x10; sizes 72/208/528/352/40 = PSO sizes (5/5);
#    Suspension 240, Damage 40, FlyingHandling 160, BikeHandling 168; head RIP refs 3/56/65/22/5/4/5/3/31 (table 2.1)
# §2 9 accessor leaves; 7 held by exactly 1 DIR64 slot (Suspension, FlyingHandling: 0); vtables table 2.2;
#    slot-3 alloc = struct size 6/6, all via 0x04F97130; record vtable 0x06559A90 RIP-referenced by 6 functions
# §3 id-lookup 0x04FE37F0: globals 0x0ABBDFE4/0x0ABBDFF0/0x0ABBE000; constants and_eax 0x3e0000, cmp_eax 0x40000,
#    and_ecx 0x1ffff, add_ecx 0x17, imul_disp 0x178, add_disp 0x170; 376 sites / 353 fns; mov32 [reg+0x9c] 132 (35.1%),
#    control 132/5000 (2.6%, seed 17)
#    index-lookup 0x05289D30: globals 0x08FE66B8, 0x08FE66C0; 37 sites / 35 fns; movsx16 [reg+0x3c8] 18 (48.6%), control 0/5000
# §4 functions 138; call id-lookup 97; call index-lookup 5; both 1 (0x001F2F70, DIR64 slot 0x06535F20); neither 37;
#    functions calling both lookups: 2 (0x001F2F70, 0x00C938B0)
# §5 non-zero imm32 stores: [0x08FE65A0] := 1 in 0x05C3B9B0; [0x08FE6760] := 0x314b0c48 in 0x05813410
python tools/vehicle_runtime_scan.py static --seed 5          # control 175/5000 (3.5%) for [reg+0x9c]; 0/5000 for [reg+0x3c8]
python tools/vehicle_runtime_scan.py static --id-lookup 0x04FE39F0   # same type/index constants; add_ecx 0x2c, imul_disp 0x2c8, add_disp 0x2c0; 649 sites / 596 fns
python tools/exe_addrmap.py ptrrun 0x06559488                 # run 0x06559480-0x06559AA0, 196 slots, kind period 4, 0x05413E80 x48
python tools/exe_addrmap.py xref 0x08FE66B8                   # 16 RIP hits, 9 functions
python tools/exe_addrmap.py xref 0x08FE66C0                   # 19 RIP hits, 6 functions
python tools/exe_addrmap.py xref 0x0ABBDFE4                   # 464 RIP hits, 155 functions
python tools/exe_addrmap.py xref 0x0ABBDFF0                   # 466 RIP hits, 155 functions
python tools/exe_addrmap.py xref 0x0ABBE000                   # 417 RIP hits, 104 functions
python tools/exe_addrmap.py callers 0x04FE37F0                # leaf 0x04FE37F0-0x04FE3840; 376 E8 sites from 353 functions
python tools/exe_addrmap.py callers 0x05289D30                # leaf 0x05289D30-0x05289D60; 37 E8 sites from 35 functions
python tools/exe_addrmap.py callers 0x001F2F70                # 1 E8 caller (0x050B75E0); ptr slot 0x06535F20 in table 0x065358F0 index 198
python tools/exe_addrmap.py callers 0x03CF00F0                # 0 E8; ptr slot 0x0678FB68 in table 0x0678F688 index 156 (initialiser list)
python tools/exe_addrmap.py xref 0x06559A90                   # 6 RIP hits (0x00A9821F, 0x00EE1A28, 0x03CF06F3, 0x03E26CBB, 0x05C3BA4F, 0x05EFE3B8)
python tools/exe_addrmap.py strings --grep handling           # 2 matches
python tools/exe_addrmap.py strings --grep "fMass|handlingId|CHandling|HandlingData|handling\.meta|CVehicle|CPed|CPlayer|CAutomobile|ModelInfo"   # 2 (ModelInfo, GenericVehicle)
python tools/exe_addrmap.py rtti --out D:\GTA6-work\T057      # 204 TypeDescriptors, 94 COLs
findstr /i /c:"vehicle" /c:"handling" D:\GTA6-work\T057\rtti_vtables.csv D:\GTA6-work\T057\rtti_no_col.csv   # no output (0 lines)
findstr /i /c:"player" D:\GTA6-work\T057\rtti_vtables.csv D:\GTA6-work\T057\rtti_no_col.csv   # 10 lines, all xbox::services Multiplayer* classes
python tools/exe_addrmap.py stores                            # 43 stores; none for handling/vehicles (§2.8)
python tools/exe_addrmap.py xref PedVehName --exact           # 6 hits in 0x0262EEC0, 0x0262FE50, 0x02633C70
python -c "import csv;r=[x for x in csv.DictReader(open(r'D:\GTA6-work\exe_addrmap\vtables_split.csv')) if x['family_rva']=='0x06208640'];print(len(r),[(x['vtable_rva'],x['slots']) for x in r])"
#   (CSV from `exe_addrmap.py vtables`) 7 vtables; 0x06535930 has 196 slots, so slot 0x06535F20 = index 190
python -m unittest tests.test_vehicle_runtime_scan tests.test_vehicle_runtime_descriptors
#   13 tests OK (synthetic byte helpers, dump, snapshots, and parStructure/parMember/parEnum decoders)

# T060 parser descriptor & member-table verification (2026-11-25):
python -B tools/vehicle_runtime_scan.py descriptors --verify
#   Handling PSO structs: 199 total (168 real + 31 synthetic 0x100..0x11E)
#   .data descriptors found: 168/168 (top 60/60, nested 105/105; 92/92 before T052 map flattening exposed 13 more real nested structs)
#   size 168/168; align ((u18&0x380)<<1) 168/168; virtual (u18&0x400) 168/168; mem_table byte-exact 168/168 (mt[0]==0: 168/168)
#   members: 1531/1531 exe (offset 1531/1531, type 1531/1531); PSO non-anon 1533 (+2/2 inherited from 0xCA59C20B)
#   hash namespaces (+0x22) 50/50; bitset num_bits (+0x34) 18/18; array/map child types 130/130
#   enum/bitset tables: 34/34 exact vs LENM (34 in PSO); sentinel 34/34; flag 0x08==0..N-1 34/34
#   STRUCT (0x0C) +0x24 RIP: 140/140; 24-B prefix non-zero: 0; bad floats: 0; bad vecs: 0; (type,sub) pairs: 17
python -B tools/vehicle_runtime_scan.py descriptors --struct BasePhysics --struct TopSpeed --struct Damage --with-pso-ranges
#   reproduces the §2.1 defaults vs shipped PSO [min .. max] table (24/24, 8/8, 7/7 exact)
python -B tools/vehicle_runtime_scan.py descriptors --all-handling
#   168 rows, all exact; confirms Suspension (u18=0x0180, virt=N) and FlyingHandling (u18=0x0200, virt=N)
python -B tools/vehicle_runtime_scan.py descriptors --struct HandlingRecord --struct BasePhysics --struct DrivetrainTraction --struct 0x6FDD2F18 --struct EngineFluids --struct TopSpeed --struct 0xC746F5ED --struct Suspension --struct Damage --struct 0xF162038F --struct FlyingHandling --struct BikeHandling --out D:\GTA6-work\T060
#   writes D:\GTA6-work\T060\handling_descriptors.json (12 key structs, all mt_bytes exact)
```

The fireball-core stub: `findstr /n /c:"fb_svc_get_store_singleton" C:\dev\fireball-core\src\core\fb_core.c` shows line 590. Lines 591–592 are `(void)store_name; return NULL;`.

**Not verified by a command, from reading operands (Hypothesis:):**
- the map and record offsets in §2.5;
- the entity `+0x20`/`+0x30` and archetype offsets in §2.6, except `+0x9C` and `+0x3C8`, whose counts are above;
- `0x001F2F70` reading `BasePhysics+0x08` from both levels;
- `0x00EF9A50` writing `record+0x40`;
- the static record at `0x08FE6758`.

§4 step A/C checks each of these.

---

## 6. Open questions
- **Local player and current vehicle:** No static anchor found. The `ids` scan on S0–S5 (§4) is the next step.
- **Is `+0x9C` per entity or per archetype?** This decides per-vehicle copy vs shared (A vs A2, §4).
- **Where per-id sets are filled:** Probably at spawn, via the components' Clone slot. Static analysis cannot follow virtual calls.
- **Unresolved key:** `0x314B0C48` (default record key) does not resolve in the hash cache.
- **Runtime binding of `STRUCT` (`0x0C`) and base classes:** Every `STRUCT` member record's `+0x24` is RIP-referenced by `.text` (`140/140`), and `0xCDAFF092` inherits 2 members from `0xCA59C20B` without an inline base-class pointer in `head`. How static initialisers pass the target `parStructure*` / base pointer is not mapped statically here.
- **Minor descriptor flags:** `flags2` (`+0x20`) is `0xFFFF` on all 17 handling member types and `0xFFFE` on `0x22 GUID_REF` in `0xCA59C20B`; its exact bit semantics remain untested outside the handling catalog.
- **Write path:** Whether `title_mem_write_u32` accepts heap VAs (the guarded API) is untested.
