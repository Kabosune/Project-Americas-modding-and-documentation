# Vehicle Handling: `SuspensionHandlingData` (`0xC746F5ED`), `Suspension` / `SuspensionInfo` (`0xBDAF2DC0`) and `Damage` / `VehicleDamageHandlingData` (`0x7475B8EA`)

## 1. Overview

Three structs of the modular vehicle handling PSO (`data.rpf @ 0x1C35B000`, read by [`tools/handling_inspect.py`](../tools/handling_inspect.py); hub: [vehicle_handling_rage9.md](vehicle_handling_rage9.md)):

- **`SuspensionHandlingData`** `0xC746F5ED` (72 B, 12 schema members, 3 of them helpers). A top-level component. It holds the atArray `suspensionInfo` of `SuspensionInfo` elements, a wheel-bone → suspension-bone map, six floats and a `Flags` bitset. It is carried directly by **308** records, and by **566** with `--inherit` (V5).
- **`Suspension`** `0xBDAF2DC0` (240 B, 49 schema members, 4 of them helpers). This is the element struct of `suspensionInfo`; it is never a direct component. **603** elements exist: index `[0]`×308, `[1]`×285, `[2]`×6, `[3]`×2, `[4]`×2 (V4).
- **`Damage`** `0x7475B8EA` (40 B, 7 members). A top-level component. It is carried directly by only **10** records, because it sits on inheritance roots, and by **623** with `--inherit`, which is every record under `VEHICLE` (V5, V9).

**Struct names now resolve.** The struct name hashes in this PSO are `joaat_lit` of the class name, like the member hashes (V2c):

| Struct | Name |
| :--- | :--- |
| `0xC746F5ED` | `SuspensionHandlingData` |
| `0xBDAF2DC0` | `SuspensionInfo` |
| `0x7475B8EA` | `VehicleDamageHandlingData` |

The same search also resolves 17 other struct names; they are listed in the T054 handoff. One of them is `ChassisHandlingData` = `0xB4E0F8B0` (old label `BasePhysics`). So the label `ChassisFlags` that `vehicle_frag_analyzer.py` used to give `0xC746F5ED` was wrong. Since T059 its `vehicle-link` output prints the `handling_inspect.py` label (`SuspensionHandlingData`); the old name survives only in the tool's fallback table. Since T062, `handling_inspect.py` prints the struct names (`SuspensionInfo`, `VehicleDamageHandlingData`, `SuspensionHandlingData`); the old labels `Suspension` and `Damage` stay valid as aliases, so every `--field` / `--component` command in this doc still works. The hub lists all hash-confirmed struct names ([vehicle_handling_rage9.md](vehicle_handling_rage9.md) §1.1, V13).

**Per-axle verdict.** The T051 idea of "one element per axle" is **partly right**. Each `SuspensionInfo` element is one *suspension setup*, and its `Axles` bitset (`FrontAxle`, `MiddleAxle`, `RearAxle`, `AllAxles`) says which axles use it (V6):

- 161 cars and 26 motorbikes use exactly two elements, `[FrontAxle]` and `[RearAxle]`. On 276 of 279 two-element records the front and rear elements carry different values (V6). This is the GTA V front/rear split (`…Front` / `…BiasFront`) turned into array elements.
- Multi-axle trucks use `[FrontAxle]` + `[MiddleAxle|RearAxle]`. This covers 15 heavy records, among them `Bus`, `coach`, `hauler`, `packer`, `biff`, `brigade`, `mb210`.
- Only the tank family has three elements, one per axle: `APC`, `RHINO`, `0x04044647` = `[Front]`, `[Middle]`, `[Rear]`.
- Single-element records apply one setup to several axles:
  - trailers: `AllAxles` (11), `RearAxle` (4) or `Middle|Rear` (3);
  - tractors (`0x61D6BA8C` family): `Front|Rear`;
  - `digger`: `Front|Middle|Rear`.
- No axle bit is ever set in two elements of one record (0/308).
- Some aircraft elements cover no axle at all (`Axles = 0`). These are exactly the 15 elements with `Layout = Single` and a non-empty `Wheels` list of wheel bones, such as one landing-gear leg per element on `jet` and `cargobob`. The match is 15/15 (V6, V7).

**Names.** All names below are `joaat_lit` hash matches (V2):

| Struct | Confirmed | Hypothesis | Unknown | Newly confirmed by T054 |
| :--- | ---: | ---: | ---: | :--- |
| `SuspensionHandlingData` (9 real members) | 2 | 1 | 6 | `suspensionInfo` |
| `Suspension` (45 real members) | 16 | 1 | 28 | `fVisualLowerLimit`, `fExtensionRateMin`, `fExtensionRateMax`, `fRollCentreHeight`, `fBumpStopStiffness`, `fBumpStopSize`, `fVelocityResistance`, `Layout`, `Wheels` (`Axles` came from the resolver) |
| `Damage` (7 members) | 6 | 1 | 0 | — |

Enum values also resolve (V2a, V2c):
- Damage flags: `HF_INDESTRUCTIBLE`, `HF_HEAVYARMOUR`, `HF_ARMOURED`, `HF_REDUCED_DRIVE_OVER_DAMAGE` (4/4).
- `SuspensionHandlingData` flags: `HF_OFFROAD_ABILITIES`, `HF_OFFROAD_ABILITIES_X2`, `HF_TYRES_RAISE_SIDE_IMPACT_THRESHOLD` (3/6).
- `Layout`: `Multi` and `Single` (2/3).

Three GTA V names are **not** in the schema: `fSuspensionForce`, `fSuspensionBiasFront` and `fAntiRollBarBiasFront`. The per-axle stems `fSuspensionBias` and `fAntiRollBarBias` are not in the schema either (V2c).

## 2. Layout

Statistics: n / min / max / median / distinct, from V3 (direct records) and V4 (per element). "Conf." is the confidence of the name or meaning.

### 2.1 `SuspensionHandlingData` `0xC746F5ED` (72 B)

| Off | Type | Member hash | Name | Status | Direct stats (n=308) | Conf. |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | (vtable, 8 B) | — | — | not a member | — | — |
| `+0x08` | ARRAY_ATARRAY of STRUCT `0xBDAF2DC0` | `0xA7494918` | `suspensionInfo` | confirmed (d2) | 1–5 elements: 1 elt ×23, 2 ×279, 3 ×4, 5 ×2 (V6) | high |
| `+0x18` | MAP_ATFLATHASHMAP, key ATHASHSTRING32 → STRUCT `0x61BD2664` | `0x3355ED14` | (`WheelSuspensionBones`) | hypothesis (no hash match) | 0–16 entries; 10 on 240 records (V8) | medium (meaning) |
| `+0x28` | FLOAT | `0x3D56D331` | — | unknown | 1 / 1 / 1 / 1 (constant) | — |
| `+0x2C` | FLOAT | `0x91904E3D` | — | unknown | constant 1 | — |
| `+0x30` | FLOAT | `0x94C87538` | — | unknown | constant 1 | — |
| `+0x34` | FLOAT | `0x830CD632` | — | unknown | constant 1 | — |
| `+0x38` | FLOAT | `0x216E9CA3` | — | unknown | 0 / 0.8 / 0.8 / 2 | low |
| `+0x3C` | FLOAT | `0x90AE6802` | — | unknown | 0.04 / 1 / 0.04 / 2 | low |
| `+0x40` | BITSET32 (enum `0x34FDB7F8`, 6 values) | `0x4B621302` | `Flags` | confirmed | 4 distinct words; 0 on 285 | high |
| `+0x44` | (pad, 4 B) | — | — | — | — | — |

Map entry struct `0x61BD2664` (8 B, label `SuspensionBoneEntry`, 2,677 entries; V3, V7):

| Off | Type | Member hash | Name | Status | Values |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | ATHASHSTRING32 (ns 14) | `0x892AD809` | `SuspensionBone` | confirmed (d2) | 17 distinct bone hashes; 0 on 55. None of them resolve |
| `+0x04` | BOOL | `0xE7632213` | — | unknown | true on 109 entries (32 records) |
| `+0x05` | BOOL | `0x4F088D68` | — | unknown | true on 1 entry |

### 2.2 `Suspension` = `SuspensionInfo` `0xBDAF2DC0` (240 B), per element

The `[0]` and `[1]` columns give min / max / median. The range covers all 603 elements; the per-index split, including `[2+]`, is in V4. Helper members (VEC3V ×3, ATHASHSTRING32 ×1, all at `+0x00`) are omitted.

| Off | Type | Member hash | Name | Status | [0] (n=308) | [1] (n=285) | All 603: min/max/med/distinct | Conf. |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | FLOAT | `0xD1EFBA37` | — | unknown | 0/0.6/0 | 0/0.77/0 | 0/0.77/0/11 | medium (aircraft load share, §3.2) |
| `+0x04` | FLOAT | `0xC824367E` | — | unknown | 0.1/1.5/1 | 0.1/1.5/1 | 0.1/1.5/1/9 | low |
| `+0x08` | FLOAT | `0xEFB55BA5` | `fSuspensionCompDamp` | confirmed | 0.0275/2/0.29 | 0.0275/2/0.288 | 0.0275/2/0.29/94 | high |
| `+0x0C` | FLOAT | `0xF92AD261` | `fSuspensionReboundDamp` | confirmed | 0.06625/4/0.63 | 0.06625/4/0.63 | 0.06625/4/0.63/124 | high |
| `+0x10` | FLOAT | `0x73A9346F` | — | unknown | −1 | −1 | constant −1 | — |
| `+0x14` | FLOAT | `0x6354536F` | — | unknown | −1 | −1 | constant −1 | — |
| `+0x18` | ARRAY_ATVECTOR of VEC3V | `0x29BAA7D2` | — | unknown | 0–5 points | | 379 distinct curves | medium (curve, §3.3) |
| `+0x28` | BOOL | `0x6D1ACCF8` | — | unknown | false | false | constant false | — |
| `+0x30` | ARRAY_ATVECTOR of VEC3V | `0x24BC2C69` | — | unknown | empty | empty | always empty | — |
| `+0x40` | BOOL | `0x95212383` | — | unknown | true | true | constant true | — |
| `+0x48` | ARRAY_ATVECTOR of VEC3V | `0x96074B7F` | — | unknown | empty | empty | always empty | — |
| `+0x58` | BOOL | `0xB0B3D27F` | — | unknown | true | true | constant true | — |
| `+0x5C` | FLOAT | `0xD9EE7F35` | — | unknown | 0/8/0 | 0/8/0 | 0/8/0/7 | low (group A) |
| `+0x60` | FLOAT | `0x5F6DD5D5` | — | unknown | 0/35/0.55 | 0/35/0.4 | 0/35/0.5/26 | low |
| `+0x64` | FLOAT | `0x835619BE` | — | unknown | 0/1.55/0 | 0/1.55/0 | 0/1.55/0/4 | low (group A) |
| `+0x68` | FLOAT | `0xE232D630` | — | unknown | 0/2/0.55 | 0/2/0.65 | 0/2/0.65/10 | low |
| `+0x6C` | FLOAT | `0x5A972CC0` | — | unknown | 0/0.99/0 | 0/0.99/0 | 0/0.99/0/5 | low (group B) |
| `+0x70` | FLOAT | `0xE05B630D` | — | unknown | −0.8/0/0 | −0.8/0/0 | −0.8/0/0/5 | low (group B) |
| `+0x74` | FLOAT | `0xAB31EB87` | — | unknown | 0/0.8/0 | 0/0.8/0 | 0/0.8/0/4 | low (group C) |
| `+0x78` | FLOAT | `0xB497E9AC` | — | unknown | −0.8/0/0 | −0.8/0/0 | −0.8/0/0/4 | low (group C) |
| `+0x7C` | FLOAT | `0xDEFD9F52` | — | unknown | 0/3.5/0 | 0/3.5/0 | 0/3.5/0/6 | low (group C) |
| `+0x80` | FLOAT | `0x5503CA75` | — | unknown | 0/9.8/0 | 0/9.8/0 | 0/9.8/0/5 | low (group B) |
| `+0x84` | FLOAT | `0x72F66180` | — | unknown | 0/8/0 | 0/8/0 | 0/8/0/4 | low (group C) |
| `+0x88` | FLOAT | `0x18FB8CEE` | — | unknown | 0/14.8/0 | 0/14.8/0 | 0/14.8/0/4 | low (group C) |
| `+0x8C` | FLOAT | `0xF1CA7F6C` | `fSuspensionUpperLimit` | confirmed | 0/0.42/0.14 | 0/0.42/0.145 | 0/0.42/0.145/47 | high |
| `+0x90` | FLOAT | `0x4E8CB375` | `fSuspensionLowerLimit` | confirmed | −0.32/−0.01/−0.15 | −0.32/−0.01/−0.15 | −0.32/−0.01/−0.15/34 | high |
| `+0x94` | FLOAT | `0xB11E95DA` | `fVisualLowerLimit` | confirmed (d3, neighbour) | −10 | −10 | constant −10 | medium |
| `+0x98` | BOOL | `0xE8C54717` | — | unknown | false | false | constant false | — |
| `+0x9C` | FLOAT | `0x72D22009` | `fSuspensionRaise` | confirmed | 0/0.05/0 | 0/0.04/0 | 0/0.05/0/10 | high |
| `+0xA0` | FLOAT | `0x47B8BA84` | — | unknown | 0/0.05/0 | 0/0.05/0 | 0/0.05/0/3 | low |
| `+0xA4` | FLOAT | `0xF9694457` | `fExtensionRateMin` | confirmed (d3, pair) | 1/3/1 | 1/3/1 | 1/3/1/2 | high |
| `+0xA8` | FLOAT | `0x7D7D7861` | `fExtensionRateMax` | confirmed (d3, pair) | 1.25/4/2 | 2/4/2 | 1.25/4/2/3 | high |
| `+0xAC` | FLOAT | `0x71B90263` | `fAntiRollBarForce` | confirmed | 0/1/0 | 0/1/0 | 0/1/0/24 | high |
| `+0xB0` | FLOAT | `0xBD5CB4D2` | `fRollCentreHeight` | confirmed (d2) | 0/0.8/0 | 0/0.8/0 | 0/0.8/0/6 | high |
| `+0xB4` | FLOAT | `0x8594ABE3` | — | unknown | −1/12/0.945 | −1/15/0.88 | −1/15/0.9/173 | low |
| `+0xB8` | FLOAT | `0x4A8380AE` | — | unknown | −1/5/0.65 | −1/3/0.675 | −1/5/0.66/125 | low |
| `+0xBC` | FLOAT | `0xEA1556D6` | `fBumpStopStiffness` | confirmed (d2, pair) | 0/3/0 | 0/3/0 | 0/3/0/3 | high |
| `+0xC0` | FLOAT | `0x1B159D14` | `fBumpStopSize` | confirmed (d2, pair) | 0.03/0.1/0.03 | 0.03/0.1/0.03 | 0.03/0.1/0.03/2 | high |
| `+0xC4` | FLOAT | `0xB328C73F` | `fVelocityResistance` | confirmed (d2) | 0/0.1/0 | 0/0.1/0 | 0/0.1/0/2 | high |
| `+0xC8` | FLOAT | `0xE8790661` | `fGroundBumpScale` | hypothesis (d3 hash match only) | 0/1.2/1 | 0/1.15/1 | 0/1.2/1/12 | low |
| `+0xCC` | FLOAT | `0x43E5067E` | — | unknown | 0/1.8/1 | 0/1.8/1 | 0/1.8/1/3 | low |
| `+0xD0` | FLOAT | `0xE5E433B6` | — | unknown | 0.015/1/1 | 0.015/1/1 | 0.015/1/1/2 | low |
| `+0xD4` | ENUM32 (enum `0xECDAC1E9`) | `0x7EFEA5A0` | `Layout` | confirmed (d2) | 0 ×587, 1 ×15, 2 ×1 (V6) | | | high |
| `+0xD8` | BITSET32 (enum `0xFF757183`) | `0x9534DE4A` | `Axles` | confirmed | masks 1/4/6/0/8/2/5/7 | | 8 distinct (V10) | high |
| `+0xE0` | ARRAY_ATVECTOR of ATHASHSTRING32 | `0xD244FA73` | `Wheels` | confirmed (d2) | non-empty on 15 elements only | | 8 distinct | high |

Summary: **16 confirmed**, **1 hypothesis**, **28 unknown** names among 45 real members.

### 2.3 `Damage` = `VehicleDamageHandlingData` `0x7475B8EA` (40 B)

| Off | Type | Member hash | Name | Status | Direct (n=10) / inherit (n=623): min / max / median / distinct | Conf. |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | (vtable, 8 B) | — | — | — | zero on 10/10 (V9) | — |
| `+0x08` | FLOAT | `0x453939B1` | `fCollisionDamageMult` | confirmed | 0.7 / 1 / 0.7 / 2 | high |
| `+0x0C` | FLOAT | `0x58604D22` | `fWeaponDamageMult` | confirmed | 1 / 1.5 / 1.5 / 2 | high |
| `+0x10` | FLOAT | `0x884436A3` | `fDeformationDamageMult` | confirmed | 0.7 / 1 / 0.7 / 2 | high |
| `+0x14` | FLOAT | `0x56F69B37` | `fEngineDamageMult` | confirmed | 1 / 1.5 / 1.5 / 2 | high |
| `+0x18` | FLOAT | `0x2AC59259` | `fExplosionForceMult` | hypothesis (d3 hash match only) | 0.2 / 1 / 1 / 2 | low |
| `+0x1C` | FLOAT | `0x3F4BACD4` | `fWeaponDamageScaledToVehHealthMult` | confirmed | constant 0.5 | high |
| `+0x20` | BITSET32 (enum `0xFF271538`, 4 values) | `0x4B621302` | `Flags` | confirmed | 0x0 / 0x2 | high |
| `+0x24` | (pad, 4 B) | — | — | — | zero on 10/10 | — |

## 3. Field semantics

### 3.1 Which vehicles carry the components (V5)

Classes come from the first matching ancestor in the parent chain:

| Class | Ancestor records |
| :--- | :--- |
| trailer | `0x5C27AA11` |
| boat | `BOAT` |
| plane | `0x2BBCA379` |
| heli | `0x196DDA40` |
| train | `TRAIN` |
| bicycle | `bicycle` |
| quad | `QuadBike` |
| motorbike | `Bike` |
| heavy | `CAR` children `0x750BA2FE` (vans/box trucks), `0x428100C5` (trucks), `0x31903E62` (military), `Bus`, `0x755FCFFE` (semi tractors), `0x216F7570` (tow trucks), `0x61D6BA8C` (tractors) |
| utility | `UTILITY` |
| car | `CAR` |

The class names are **Hypothesis** labels, drawn from member names in the tree. The 474 "non-vehicle" records are all records outside the `VEHICLE` subtree.

| Class (records) | `SuspensionHandlingData` direct / inherit | `Damage` direct / inherit |
| :--- | ---: | ---: |
| car (382) | 161 / 382 | 0 / 382 |
| heavy (53) | 48 / 53 | 6 / 53 |
| utility (9) | 9 / 9 | 0 / 9 |
| trailer (35) | 23 / 35 | 0 / 35 |
| motorbike (26) | 26 / 26 | 0 / 26 |
| bicycle (12) | 11 / 12 | 0 / 12 |
| quad (4) | 3 / 4 | 0 / 4 |
| plane (25) | 16 / 25 | 1 / 25 |
| heli (15) | 6 / 15 | 1 / 15 |
| boat (44) | 1 / 1 (`Airgator`) | 0 / 44 |
| train (11) | 1 / 1 (`0x045B363C`) | 0 / 11 |
| land root `0xE260F38A` (1) | 1 / 1 | 1 / 1 |
| other vehicle roots (6) | 2 / 2 (`0x4538C3B2`, `WHEELCHAIR`) | 1 / 6 |
| **total** | **308 / 566** | **10 / 623** |

- **`SuspensionHandlingData`** is on every wheeled class.
  - With `--inherit`, every car, heavy, utility, trailer, two-wheeler and aircraft record has it.
  - Boats and trains have it only for the airboat `Airgator` and one train record. **Hypothesis:** the others have no wheel suspension.
- **`Damage`** has 10 owners (V9):
  - `VEHICLE` (all 1.0), inherited by 103 records: boats, trains, the whole two-wheeler tree `0xC6CB471A` and the roots;
  - the land root `0xE260F38A` (collision 0.7, weapon 1.5, deformation 0.7, engine 1.5), inherited by 472 records;
  - the two aircraft roots, inherited by 40 aircraft;
  - six military records (`0x31903E62`, `0x04044647`, `APC`, `brigade`, `RHINO`, `ridgway`), the only ones with `HF_HEAVYARMOUR`.
  - **Hypothesis:** the military records re-declare the land-root values only to set that flag.

### 3.2 Axle assignment (`Axles`, `Layout`, `Wheels`) and the per-axle split

See the verdict in §1 and the table in V6.
- `Axles` uses the same enum (`0xFF757183`) as `TyreData.Axles` in [vehicle_handling_drivetrain.md](vehicle_handling_drivetrain.md).
- `Layout` (`0xECDAC1E9`) takes three values:
  - `Multi` (0) on 587 elements;
  - `Single` (1) on 15, exactly the elements with `Axles` = 0 and a non-empty `Wheels` list;
  - value 2 (unnamed, `0x69EEC649`) on one element, `blazer4[1]`, the rear of a quad.
- **Hypothesis:** `Multi` applies one setup to every wheel on the masked axles. `Single` applies it to the wheels named in `Wheels` (left/right pairs of landing-gear legs, V7). The name `Single` does not obviously fit lists of 2–4 wheels, so this is open.
- Some `Wheels` hashes resolve as `wheel_lf`, `wheel_rf`, `wheel_lm1`, … The rest (`0x8E1FD1C6`, `0xBB2CA178`, `0xB4E550F6`, …) do not resolve.
- `+0x00` is non-zero only on aircraft. There the values of one record sum to about 1 per gear set, for example 0.25/0.75, 0.6/0.4, 0.23/0.77 (V8). **Hypothesis:** the static load share of each gear leg. It is not named `fSuspensionBias` (V2c).

### 3.3 Spring curve (`+0x18`)

- It is an atArray of VEC3V points with z = w = x on every point (V7), so each point is a 2-D (x, y) pair. 546 of 603 elements carry 3–5 points; 57 are empty.
- On 545 of the 546 non-empty curves, the first x is +1 and the last x is −1. x strictly decreases on 542.
- y never increases along the list (546/546) and ends at 1.0 on 538. The y range is 0–3.5.
- **Hypothesis:** a progressive spring-rate (or force) multiplier over normalised travel, where +1 is full compression and −1 is full extension. This would replace the scalar GTA V `fSuspensionForce`, which is absent.
- The two always-empty arrays (`+0x30`, `+0x48`) and the three constant BOOLs that follow each array (`+0x28` false, `+0x40` true, `+0x58` true) have the same shape. **Hypothesis:** they are optional curves for other quantities (for example compression and rebound damping), each with a flag.

### 3.4 Named scalars

- **`fSuspensionCompDamp` / `fSuspensionReboundDamp`.** These keep their GTA V names. Compression ≤ rebound on 601/603 elements (V7b).
- **`fSuspensionUpperLimit` / `fSuspensionLowerLimit`.** Upper ≥ 0 > lower on 603/603.
  - `fVisualLowerLimit` is −10 everywhere, below `fSuspensionLowerLimit` on 603/603.
  - **Hypothesis:** −10 means "no separate visual limit".
- **`fExtensionRateMin` / `fExtensionRateMax`.** Min ≤ max on 603/603. The defaults are 1 / 2. `blazer4` uses 3 / 4 and `Outlaw[0]` uses max 1.25 (V8).
- **`fRollCentreHeight`.** The GTA V `fRollCentreHeightFront`/`Rear` become one per-element value, and the suffixed names are not in the schema (V2c). It is 0 on 590 elements; non-zero (0.2–0.8) on bicycles, the military root `0x31903E62`, a train and plane `0xF6D23278` (V8).
- **`fBumpStopStiffness` / `fBumpStopSize`.** These are non-default only on `0x9260426B` and `0xBAD66589` (2 and 3; 0.1) (V8). `fBumpStopSize` = 0.03 elsewhere.
- **`fVelocityResistance`.** 0.1 only on `Bike`.
- **`fAntiRollBarForce`.** 0 on 552 elements (non-zero on 51, V8), so most cars run without an explicit anti-roll bar. **Hypothesis:** another component, or a default, supplies it.
- **`fSuspensionRaise`.** 0–0.05 m, non-zero on 127 elements (V8).

### 3.5 Unnamed groups (V7b, V8)

- **Group A** (`+0x5C`, `+0x64`): always set together, on 21 elements. Examples are `Buffalo`, `bison4`, `Carbonizzare`, `MotocrossBike`, `carbonrs`, `eboost`, plus 0x-records.
- **Group B** (`+0x6C` > 0, `+0x70` < 0, `+0x80` > 0): always set together, on 67 elements (vans, buses, tow trucks, aircraft, `emperor`, `mobilityscooter`). The defaults there are 0.99 / −0.4 / 0.7.
- **Group C** (`+0x74`, `+0x78` < 0, `+0x7C`, `+0x84`, `+0x88`): always set together, on 10 elements (`MotocrossBike`, `carbonrs`, `eboost`, `0x9260426B`, `0xBAD66589`).
- **Hypothesis:** B and C are travel-dependent response parameters, with a positive/negative pair giving the upper and lower travel points. None of them hash-matched.
- **`+0xB4` / `+0xB8`.** These vary widely (173 and 125 distinct values). Both are −1 on 19 elements (aircraft roots, helis, the military root, a train), and `+0xB4` alone is −1 on 8 bicycle elements. **Hypothesis:** −1 means "derive automatically". In ranges they look like a frequency and a damping ratio, but `fSpringFrequency`, `fDampingRatio` and similar names did not match (V2).
- **`+0xC8` (`fGroundBumpScale`, hypothesis)** is 0 on aircraft and 1 on most land vehicles.
- **`+0xCC`** is 1 on 417 elements, 0 on 184 and 1.8 on 2 (V4, V8).

### 3.6 `SuspensionHandlingData` scalars and flags (V9, V9b, V10)

- `+0x28 .. +0x34` are 1.0 on every record.
- `+0x38` / `+0x3C` split cleanly by class:
  - 0.8 / 0.04 on four-wheel land vehicles (car, heavy, utility, trailer and the land root; 242 records);
  - 0 / 1 on everything else: bikes, bicycles, quads, aircraft, boat, train, wheelchair (66 records).
- Flags:
  - bit 1 `HF_OFFROAD_ABILITIES_X2` on 11 records (`UTILITY`, `BULLDOZER`, `digger`, `Forklift`, `Caddy`, `Swamp`, …);
  - bit 4 (unnamed) on 6 motocross/dirt bikes (`Bike`, `MotocrossBike`, `enduro`, `esskey`, `manchez`, `sanchez`);
  - bit 5 (unnamed) on 6 helicopters directly, 15 with `--inherit`;
  - bits 0, 2 and 3 are never set.
- The map at `+0x18`:
  - its keys are wheel bones (`wheel_lf`, …, `wheel_rm3`);
  - 240 land records carry the same 10-key template whatever their real wheel count;
  - two-wheelers have 2 entries, 20 records (aircraft and the wheelchair) have 4, large planes have 14, `RHINO`/`0x04044647` 16 (V8).
- Each map value names a `SuspensionBone`. **Hypothesis:** this links each wheel to the suspension bone that is moved by the travel.
- The member hash `0x3355ED14` is the same as `WheelsHandlingData +0x1B8`, which T052 called `WheelBones`. `joaat_lit('WheelBones')` = `0xBF39765B` does not match (V2c), so that name is wrong. T062 removed it from the layouts: the member now prints as `0x3355ED14`.

### 3.7 Damage flags (V10)

- Only `HF_HEAVYARMOUR` (bit 1) is used: 6 direct records, 8 with `--inherit`. Those are the military family.
- `HF_INDESTRUCTIBLE`, `HF_ARMOURED` and `HF_REDUCED_DRIVE_OVER_DAMAGE` exist in the enum but are never set.
- `fExplosionForceMult` (hypothesis) is 0.2 on the 40 aircraft (inherit) and 1 elsewhere.

### 3.8 Correlations (V11)

Spearman ρ against `common.rpf` ratings / performance. The tool joins 248 records; it uses the first matching leaf, i.e. `suspensionInfo[0]` (the front setup on 276 of 279 two-element records).

| Field (`[0]`) | vs | Direct ρ / N | `--inherit` ρ / N |
| :--- | :--- | ---: | ---: |
| `fSuspensionCompDamp` | fHandlingRating | −0.481 / 241 | −0.518 / 248 |
| `fSuspensionReboundDamp` | brakingSixtyZero | −0.602 / 240 | −0.624 / 247 |
| `fSuspensionUpperLimit` | accelZeroSixty | +0.466 / 240 | +0.480 / 247 |
| `fSuspensionLowerLimit` | brakingSixtyZero | −0.534 / 240 | −0.565 / 247 |
| `fAntiRollBarForce` | fHandlingRating | −0.217 / 241 | −0.201 / 248 |
| `fGroundBumpScale` | fHandlingRating | +0.370 / 241 | +0.351 / 248 |

- **Hypothesis:** these are mostly class effects. Soft, long-travel suspension sits on slow, heavy vehicles (vans, SUVs), and those also score low on handling and brake badly. The correlations do not show what any field does.
- `Damage` fields have only 2 distinct values, so they were not correlated.

## 4. Verification

All commands run from the repo root (`C:\dev\gta6-wt\T054` or the main checkout after merge) against an unmodified install (`GTA6_DIR` or `D:\Games\GTA6`). They are read-only. Model names come from the hash cache `D:\GTA6-work\hash_resolver\gta6_hash_cache.json`; without it, names print as hashes. The class tables use only `joaat_lit` of group names and hashes.

**V1: schema** (members, offsets, types; enums)
```
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, pso_decode as pd
pso=hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))
for s in (0xC746F5ED,0xBDAF2DC0,0x61BD2664,0x7475B8EA):
  sd=pso.structs[s]; print(pd.h32(s),'size',sd.size,'members',len(sd.members))
  for m in sd.members: print('  #%-2d +0x%02X %-17s %s flags=0x%X ref=%s'%(m.index,m.offset,pd.PSO_TYPES.get(m.type_id),pd.h32(m.name_hash),m.flags,pd.h32(m.referent_hash)))
for e in (0x34FDB7F8,0xECDAC1E9,0xFF757183,0xFF271538): print('enum',pd.h32(e),[(v,pd.h32(h)) for v,h in pso.enums[e].values])
"
```
Output:
- `0xC746F5ED size 72 members 12`, `0xBDAF2DC0 size 240 members 49`, `0x61BD2664 size 8 members 3`, `0x7475B8EA size 40 members 7`, with the rows of §2;
- enum `0x34FDB7F8` has 6 values, `0xECDAC1E9` 3, `0xFF757183` 4, `0xFF271538` 4.

**V2a: name probe, depth 2** (expected chance 0.191)
```
python -B tools/handling_inspect.py probe --component SuspensionHandlingData --component Damage --enum-values --include-named --depth 2 --any-prefix --rage-vocab --lower-first --words tools/handling_layouts/probe_words_suspension_damage.txt
python -B tools/handling_inspect.py probe --component SuspensionHandlingData --component Damage --enum-values --include-named --depth 2 --any-prefix --rage-vocab --lower-first --words tools/handling_layouts/probe_words_suspension_damage.txt --decoys 80 --seed 1
```
Output (first line): `targets 82 … candidates 12,194,304 … expected chance 32-bit hits 0.191`, with `hit hashes 33`. Those 33 are:
- the earlier names;
- the new `suspensionInfo`, `fRollCentreHeight`, `fBumpStopStiffness`, `fBumpStopSize`, `fVelocityResistance`, `Layout`, `Wheels`, `SuspensionBone`;
- the HF_ enum values of §1.

The decoy run, repeated with `--seed 1`, `2` and `3`, prints `hit hashes 0` each time.

**V2b: name probe, depth 3** (expected chance 6.246)
```
python -B tools/handling_inspect.py probe --component SuspensionHandlingData --component Damage --enum-values --include-named --depth 3 --words tools/handling_layouts/probe_words_suspension_damage.txt
python -B tools/handling_inspect.py probe --component SuspensionHandlingData --component Damage --enum-values --include-named --depth 3 --words tools/handling_layouts/probe_words_suspension_damage.txt --decoys 82 --seed 1
```
Output: `candidates 2,273,537,100 … expected chance 32-bit hits 6.246`, with `hit hashes 43`.
- 8 hits fall on members without a confirmed name: `fExplosionForceMult`, `fArmCoolShake`, `nOutputVectoringCenter`, `AssistStandRevs`/`bMinimumFormWind`, `fTransferSphereCompound`, `fCriticalIdealMatch`, `fGroundBumpScale`, `fSuspWheelbaseFull`. That is as many as chance predicts.
- Decoys print `hit hashes` 11 / 6 / 4 for seeds 1 / 2 / 3.
- Accepted from depth 3, because each hit has independent evidence:
  - `fExtensionRateMin` + `fExtensionRateMax`: two adjacent hits forming a pair, with Min ≤ Max on 603/603 (V7b);
  - `fVisualLowerLimit`: the member directly after `fSuspensionLowerLimit`, and below it on 603/603.
- `fGroundBumpScale` and `fExplosionForceMult` have no such evidence and stay **hypothesis**. The others are rejected as nonsense.

**V2c: struct names, enum values, miss-checks**
```
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
pso=hi.load_pso(gp.resolve_archive(None,None,'data.rpf')); J=hr.joaat_lit
W=list(dict.fromkeys(list(hi.PROBE_WORDS)+[w for l in open('tools/handling_layouts/probe_words_suspension_damage.txt') if not l.startswith('#') for w in l.split()]+['Chassis']))
S=set(pso.structs); n=0; hit={}
for x in (p+a+b+s for p in ('','C') for s in ('HandlingData','Info','Data','Params') for a in W for b in ['']+W):
  n+=1
  if J(x) in S: hit.setdefault(J(x),set()).add(x)
print('struct-name candidates',n,'targets',len(S),'expected chance %.3f'%(n*len(S)/2**32))
for h in (0xC746F5ED,0xBDAF2DC0,0x7475B8EA,0xB4E0F8B0,0xEDF48412,0x6FDD2F18): print('  ',pd.h32(h),sorted(hit.get(h,['-'])))
print('   all struct hits',len(hit))
E={h:'%s[%d]'%(pd.h32(e),v) for e in (0xECDAC1E9,0x34FDB7F8,0xFF271538) for v,h in pso.enums[e].values}
w='Single Double Dual Twin Pair Split Shared Unified Combined Linked Coupled Mono Beam Rigid Live Swing Multi Multiple Per Each Axle Axles Wheel Wheels Side Independent Solid Default Standard Simple Normal Custom Explicit Individual Group Bike Car Quad Mode Type Layout'.split()
fl='INDESTRUCTIBLE NO_DAMAGE NO_DEFORMATION BULLETPROOF EXPLOSION_PROOF FIREPROOF HEAVYARMOUR ARMOURED REDUCED_DRIVE_OVER_DAMAGE OFFROAD_ABILITIES OFFROAD_ABILITIES_X2 TYRES_RAISE_SIDE_IMPACT_THRESHOLD ENABLE_LEAN LOW_SPEED_WHEELIES LESS_SNOW_SINK TYRES_CAN_CLIP HAS_SKIDS LANDING_GEAR'.split()
C={a+b for a in w for b in ['']+w}|{p+f for p in ('HF_','MF_','CF_','DF_') for f in fl}
print('enum-value candidates',len(C),'targets',len(E),'expected chance %.6f'%(len(C)*len(E)/2**32))
for s in sorted(C):
  if J(s) in E: print('  ',E[J(s)],s)
for s in ('fSuspensionForce','fSuspensionBias','fSuspensionBiasFront','fAntiRollBarBiasFront','fRollCentreHeightFront','fRollCentreHeightRear','WheelBones'):
  print('   miss-check',s,pd.h32(J(s)),any(J(s)==m.name_hash for sd in pso.structs.values() for m in sd.members))
"
```
Output:
- `struct-name candidates 2714448 targets 199 expected chance 0.126`;
- `0xC746F5ED ['SuspensionHandlingData']`, `0xBDAF2DC0 ['SuspensionInfo']`, `0x7475B8EA ['VehicleDamageHandlingData']`, `0xB4E0F8B0 ['ChassisHandlingData']`, `0xEDF48412 ['WheelsHandlingData']`, `0x6FDD2F18 ['DrivetrainHandlingData']`, `all struct hits 20`;
- `enum-value candidates 1794 targets 13 expected chance 0.000005`, with the 9 hits `HF_INDESTRUCTIBLE`, `HF_HEAVYARMOUR`, `HF_ARMOURED`, `HF_REDUCED_DRIVE_OVER_DAMAGE`, `HF_OFFROAD_ABILITIES`, `HF_OFFROAD_ABILITIES_X2`, `HF_TYRES_RAISE_SIDE_IMPACT_THRESHOLD`, `Multi`, `Single`;
- every miss-check `False`.

`Multi` and `Single` were first found by an 87,220-candidate scratch search (expected 1e-4). V2c re-checks them with a smaller list.

**V3: per-member statistics** (tool)
```
python -B tools/handling_inspect.py fields --component SuspensionHandlingData
python -B tools/handling_inspect.py fields --component SuspensionHandlingData --inherit
python -B tools/handling_inspect.py fields --component Suspension
python -B tools/handling_inspect.py fields --component SuspensionBoneEntry
python -B tools/handling_inspect.py fields --component Damage
python -B tools/handling_inspect.py fields --component Damage --inherit
```
Output: the status counts quoted in §1 and the n / min / max / median / distinct of §2.
- `SuspensionHandlingData`: `confirmed 2, helper 3, hypothesis 1, unknown 6`.
- `Suspension`: `confirmed 16, helper 4, hypothesis 1, unknown 28`.
- `Damage`: `confirmed 6, hypothesis 1`.
- `SuspensionBoneEntry`: map items n 2677.

**V4: per-element statistics by array index**
```
python -B -c "
import sys,struct,statistics as st; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, pso_decode as pd
from collections import Counter
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); pso=cat.pso; sd=pso.structs[0xC746F5ED]; ss=pso.structs[0xBDAF2DC0]
am=[m for m in sd.members if m.name_hash==0xA7494918][0]
E=[(i,b,p) for r in cat.records for c in r.components if c.struct_hash==0xC746F5ED for i,(b,p,_) in enumerate(hi._array_elements(cat.decoder,sd,am,cat.component_buf(c),c.offset+am.offset)[1])]
print('elements',len(E),'by index',sorted(Counter(i for i,b,p in E).items()))
for m in ss.members:
  t=pd.PSO_TYPES[m.type_id]
  if m.name_hash==0x100 or t not in ('FLOAT','BOOL','ENUM32','BITSET32'): continue
  g=lambda b,p: round(struct.unpack_from('<f',b,p+m.offset)[0],6) if t=='FLOAT' else (b[p+m.offset] if t=='BOOL' else struct.unpack_from('<I',b,p+m.offset)[0])
  out=[]
  for k,sel in (('[0]',lambda i:i==0),('[1]',lambda i:i==1),('[2+]',lambda i:i>=2),('all',lambda i:True)):
    v=[g(b,p) for i,b,p in E if sel(i)]; out.append('%s n=%d %g/%g/%g d=%d'%(k,len(v),min(v),max(v),st.median(v),len(set(v))))
  print('+0x%02X %-8s %s  '%(m.offset,t,pd.h32(m.name_hash)),' | '.join(out))
"
```
Output: `elements 603 by index [(0, 308), (1, 285), (2, 6), (3, 2), (4, 2)]`, then one line per scalar member with `[0]`, `[1]`, `[2+]` and all-element statistics (the §2.2 columns).

**V5: carriers by class**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
from collections import Counter
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); J=hr.joaat_lit
G={0x5C27AA11:'trailer',J('boat'):'boat',0x2BBCA379:'plane',0x196DDA40:'heli',J('train'):'train',J('bicycle'):'bicycle',J('quadbike'):'quad',J('bike'):'motorbike',0x750BA2FE:'heavy',0x428100C5:'heavy',0x31903E62:'heavy',J('bus'):'heavy',0x755FCFFE:'heavy',0x216F7570:'heavy',0x61D6BA8C:'heavy',J('utility'):'utility',J('car'):'car',0xE260F38A:'land-root',J('vehicle'):'vehicle-root'}
def cls(r):
  seen=set()
  while r is not None and r.key not in seen:
    seen.add(r.key)
    if r.key in G: return G[r.key]
    r=cat.by_key[r.parent][0] if r.parent and cat.by_key.get(r.parent) else None
  return 'non-vehicle'
K=sorted(set(G.values()))+['non-vehicle']
tot=Counter(cls(r) for r in cat.records); print('%-28s %5s '%('class','all')+' '.join('%9s'%k[:9] for k in K)); print('%-28s %5d '%('records',sum(tot.values()))+' '.join('%9d'%tot[k] for k in K))
for sh,lab in ((0xC746F5ED,'SuspensionHandlingData'),(0x7475B8EA,'Damage')):
  for inh in (False,True):
    c=Counter(cls(r) for r in cat.records if any(x.struct_hash==sh for x,_ in cat.components_of(r,inh)))
    print('%-28s %5d '%(lab+(' inherit' if inh else ' direct'),sum(c.values()))+' '.join('%9d'%c[k] for k in K))
"
```
Output: the §3.1 table, i.e. `SuspensionHandlingData direct 308`, `inherit 566`, `Damage direct 10`, `inherit 623`, per class.

**V6: axle masks, Layout, element count per record**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
from collections import Counter, defaultdict
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); pso=cat.pso; J=hr.joaat_lit; sd=pso.structs[0xC746F5ED]; am=[m for m in sd.members if m.name_hash==0xA7494918][0]
db=hr.HashDatabase(); db.load_standard_vocab(); db.load_cache(hr.default_cache_path(), index_64=False); nm=lambda k: db.resolve_low32(k) or pd.h32(k)
G={0x5C27AA11:'trailer',J('boat'):'boat',0x2BBCA379:'plane',0x196DDA40:'heli',J('train'):'train',J('bicycle'):'bicycle',J('quadbike'):'quad',J('bike'):'motorbike',0x750BA2FE:'heavy',0x428100C5:'heavy',0x31903E62:'heavy',J('bus'):'heavy',0x755FCFFE:'heavy',0x216F7570:'heavy',0x61D6BA8C:'heavy',J('utility'):'utility',J('car'):'car',0xE260F38A:'land-root',J('vehicle'):'vehicle-root'}
def cls(r):
  seen=set()
  while r is not None and r.key not in seen:
    seen.add(r.key)
    if r.key in G: return G[r.key]
    r=cat.by_key[r.parent][0] if r.parent and cat.by_key.get(r.parent) else None
WN={J('wheel_'+s+t):s+t for s in 'lr' for t in ('f','r','m1','m2','m3')}
pat=Counter(); ex=defaultdict(list); ov=0; same=0; two=0; wl=Counter()
for r in cat.records:
  for c in r.components:
    if c.struct_hash!=0xC746F5ED: continue
    el=[(b,p) for b,p,_ in hi._array_elements(cat.decoder,sd,am,cat.component_buf(c),c.offset+am.offset)[1]]
    mk=[struct.unpack_from('<I',b,p+0xD8)[0] for b,p in el]; ly=[struct.unpack_from('<I',b,p+0xD4)[0] for b,p in el]
    wh=[struct.unpack_from('<I',b,p+0xE0)[0] for b,p in el]
    acc=0
    for m in mk: ov+=bool(acc&m); acc|=m
    if len(el)==2:
      two+=1; (b0,p0),(b1,p1)=el; same+= b0[p0:p0+0xD8]==b1[p1:p1+0xD8]
    for (b,p),n in zip(el,wh): wl[(struct.unpack_from('<I',b,p+0xD8)[0]==0, struct.unpack_from('<I',b,p+0xD4)[0], n>0)]+=1
    k=(cls(r),len(el),tuple(mk),tuple(ly)); pat[k]+=1; ex[k].append(nm(r.key))
print('masks: bit0 FrontAxle, bit1 MiddleAxle, bit2 RearAxle, bit3 AllAxles; Layout 0 Multi, 1 Single')
for k,n in sorted(pat.items(), key=lambda kv:(kv[0][1],kv[0][2],kv[0][0])): print('%4d  %-12s n=%d masks=%-16s layout=%-16s %s'%(n,k[0],k[1],k[2],k[3],' '.join(ex[k][:10])+(' ...' if n>10 else '')))
print('records with an axle bit in two elements:',ov)
print('2-element records',two,'with [0] and [1] byte-identical over +0x00..+0xD7 (all but Axles/Wheels):',same)
print('(mask==0, Layout, Wheels non-empty) per element:',sorted(wl.items()))
"
```
Output:
- one line per (class, element count, masks, layouts) pattern, for example `161 car n=2 masks=(1, 4)`, `15 heavy n=2 masks=(1, 6)`, `3 heavy n=3 masks=(1, 2, 4)`, `11 trailer n=1 masks=(8,)`, `2 plane n=5 masks=(0, 0, 0, 0, 0) layout=(1, 1, 1, 1, 1)`;
- `records with an axle bit in two elements: 0`;
- `2-element records 279 with [0] and [1] byte-identical …: 3`;
- `(mask==0, Layout, Wheels non-empty) per element: [((False, 0, False), 587), ((False, 2, False), 1), ((True, 1, True), 15)]`.

**V7: curve shape, Wheels lists, wheel → suspension-bone map**
```
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
from collections import Counter
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); J=hr.joaat_lit
db=hr.HashDatabase(); db.load_standard_vocab(); db.load_cache(hr.default_cache_path(), index_64=False); nm=lambda k: db.resolve_low32(k) or pd.h32(k)
WN={J(n):n for n in ['wheel_'+s+t for s in 'lr' for t in ('f','r','m1','m2','m3')]+['wheel_fr']}
hv=lambda v: int(v['hash32'],16) if isinstance(v,dict) else v
cv=[]; keys=Counter(); items=Counter(); bl=Counter(); maps=Counter()
for r in cat.records:
  for c in r.components:
    if c.struct_hash!=0xC746F5ED: continue
    L=hi.flatten_component(cat,c); nk=0
    for lf in L:
      h=lf.member.name_hash
      if h==0x29BAA7D2: cv.append([(p[0],p[1],p[2],p[3]) for p in lf.value])
      if h==0xD244FA73 and lf.value: print('  Wheels',nm(r.key),[WN.get(hv(x),pd.h32(hv(x))) for x in lf.value])
      if h==0x6098A50E: keys[WN.get(hv(lf.value),pd.h32(hv(lf.value)))]+=1; nk+=1
      if h==0x892AD809: items[hv(lf.value)]+=1
      if h in (0xE7632213,0x4F088D68): bl[(pd.h32(h),lf.value)]+=1
    maps[nk]+=1
ne=[v for v in cv if v]
print('curves',len(cv),'empty',len(cv)-len(ne),'points',sorted(Counter(len(v) for v in cv).items()))
print('  z==x and w==x on every point:',all(p[2]==p[0] and p[3]==p[0] for v in ne for p in v))
print('  first x == 1:',sum(v[0][0]==1 for v in ne),' last x == -1:',sum(v[-1][0]==-1 for v in ne),' x strictly decreasing:',sum(all(v[i][0]>v[i+1][0] for i in range(len(v)-1)) for v in ne),' y non-increasing:',sum(all(v[i][1]>=v[i+1][1]-1e-6 for i in range(len(v)-1)) for v in ne),' y(last)==1:',sum(abs(v[-1][1]-1)<1e-6 for v in ne),' min y>=1:',sum(min(p[1] for p in v)>=1-1e-6 for v in ne),'of',len(ne))
print('  y range %g..%g'%(min(p[1] for v in ne for p in v),max(p[1] for v in ne for p in v)))
print('map entries per record',sorted(maps.items()))
print('map keys',keys.most_common())
print('map SuspensionBone values: distinct',len(items),'zero',items[0])
print('map bools',sorted(bl.items()))
"
```
Output:
- 15 `Wheels` lines (`cargobob`, `volatus`, `0x97DC3669`, `jet`, `Nimbus`);
- `curves 603 empty 57 points [(0, 57), (3, 114), (4, 371), (5, 61)]` and `z==x and w==x on every point: True`;
- `first x == 1: 545 last x == -1: 545 x strictly decreasing: 542 y non-increasing: 546 y(last)==1: 538 min y>=1: 539 of 546` and `y range 0..3.5`;
- map entry counts and keys as in §3.6, `distinct 17 zero 55`;
- bools: `0xE7632213` true 109 and `0x4F088D68` true 1.

**V7b: value relations inside each element**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); sd=cat.pso.structs[0xC746F5ED]; am=[m for m in sd.members if m.name_hash==0xA7494918][0]
E=[(b,p) for r in cat.records for c in r.components if c.struct_hash==0xC746F5ED for b,p,_ in hi._array_elements(cat.decoder,sd,am,cat.component_buf(c),c.offset+am.offset)[1]]
f=lambda b,p,o: struct.unpack_from('<f',b,p+o)[0]; n=len(E); c=lambda pr: sum(1 for b,p in E if pr(b,p))
print('elements',n)
print('fExtensionRateMin <= fExtensionRateMax:',c(lambda b,p: f(b,p,0xA4)<=f(b,p,0xA8)))
print('fSuspensionUpperLimit >= 0 > fSuspensionLowerLimit:',c(lambda b,p: f(b,p,0x8C)>=0>f(b,p,0x90)), ' UpperLimit == 0:',c(lambda b,p: f(b,p,0x8C)==0))
print('fVisualLowerLimit < fSuspensionLowerLimit:',c(lambda b,p: f(b,p,0x94)<f(b,p,0x90)))
print('fSuspensionCompDamp <= fSuspensionReboundDamp:',c(lambda b,p: f(b,p,0x08)<=f(b,p,0x0C)))
print('+0x6C>0 and +0x70<0 and +0x80>0 together / any of them:',c(lambda b,p: f(b,p,0x6C)>0 and f(b,p,0x70)<0 and f(b,p,0x80)>0),c(lambda b,p: f(b,p,0x6C) or f(b,p,0x70) or f(b,p,0x80)))
print('+0x74>0 and +0x78<0 and +0x7C>0 and +0x84>0 and +0x88>0 / any:',c(lambda b,p: f(b,p,0x74)>0>f(b,p,0x78) and f(b,p,0x7C)>0 and f(b,p,0x84)>0 and f(b,p,0x88)>0),c(lambda b,p: any(f(b,p,o) for o in (0x74,0x78,0x7C,0x84,0x88))))
print('+0x5C!=0 and +0x64!=0 / any:',c(lambda b,p: f(b,p,0x5C) and f(b,p,0x64)),c(lambda b,p: f(b,p,0x5C) or f(b,p,0x64)))
print('+0x6C == -(+0x70)? ',c(lambda b,p: abs(f(b,p,0x6C)+f(b,p,0x70))<1e-6), ' +0x74 == -(+0x78):',c(lambda b,p: abs(f(b,p,0x74)+f(b,p,0x78))<1e-6))
"
```
Output:
- `elements 603`;
- Min ≤ Max: 603;
- Upper ≥ 0 > Lower: 603 (UpperLimit == 0: 2);
- Visual < Lower: 603;
- Comp ≤ Rebound: 601;
- groups B / C / A set together: `67 67`, `10 10`, `21 21`.

**V8: non-default values, −1 sentinels, map sizes**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
from collections import Counter, defaultdict
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); pso=cat.pso; sd=pso.structs[0xC746F5ED]; am=[m for m in sd.members if m.name_hash==0xA7494918][0]
db=hr.HashDatabase(); db.load_standard_vocab(); db.load_cache(hr.default_cache_path(), index_64=False); nm=lambda k: db.resolve_low32(k) or pd.h32(k)
f=lambda b,o: round(struct.unpack_from('<f',b,o)[0],4)
D={0x00:0,0x04:1,0x9C:0,0xAC:0,0xCC:1,0x5C:0,0x64:0,0x6C:0,0x70:0,0x74:0,0x78:0,0x7C:0,0x80:0,0x84:0,0x88:0,0xA0:0,0xA4:1,0xA8:2,0xB0:0,0xBC:0,0xC0:0.03,0xC4:0,0xC8:1,0xD0:1}
g=defaultdict(list); neg=defaultdict(list); mp=defaultdict(list); tr=Counter()
for r in cat.records:
  for c in r.components:
    if c.struct_hash!=0xC746F5ED: continue
    el=[(b,p) for b,p,_ in hi._array_elements(cat.decoder,sd,am,cat.component_buf(c),c.offset+am.offset)[1]]
    for i,(b,p) in enumerate(el):
      for o,d in D.items():
        if f(b,p+o)!=d: g[o].append('%s[%d]=%g'%(nm(r.key),i,f(b,p+o)))
      neg[(f(b,p+0xB4)==-1,f(b,p+0xB8)==-1)].append('%s[%d]'%(nm(r.key),i))
    L=hi.flatten_component(cat,c); ks=[lf for lf in L if lf.member.name_hash==0x6098A50E]; mp[len(ks)].append(nm(r.key))
    cur=None
    for lf in L:
      if lf.member.name_hash==0x6098A50E: cur=lf.value
      if lf.member.name_hash==0xE7632213 and lf.value: tr[nm(r.key)]+=1
for o in D: print('+0x%02X non-default (default %g) on %d elements: %s'%(o,D[o],len(g[o]),' '.join(g[o][:24])+(' ...' if len(g[o])>24 else '')))
for k,v in sorted(neg.items()): print('(+0xB4==-1, +0xB8==-1)=%s on %d elements: %s'%(k,len(v),' '.join(v[:20])+(' ...' if len(v)>20 else '')))
for k,v in sorted(mp.items()): print('map entries %d on %d records: %s'%(k,len(v),' '.join(v[:14])+(' ...' if len(v)>14 else '')))
print('map bool 0xE7632213 true: %d entries on %d records: %s'%(sum(tr.values()),len(tr),' '.join('%s x%d'%kv for kv in tr.most_common(20))))
"
```
Output: the lists quoted in §3.2–§3.6. These include `+0x00 … on 17 elements` (aircraft only), `(+0xB4==-1, +0xB8==-1)=(True, True) on 19 elements`, `map entries 10 on 240 records` and `map bool 0xE7632213 true: 109 entries on 32 records`.

**V9: Damage records, SuspensionHandlingData scalars**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
from collections import Counter, defaultdict
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf')))
db=hr.HashDatabase(); db.load_standard_vocab(); db.load_cache(hr.default_cache_path(), index_64=False); nm=lambda k: db.resolve_low32(k) or pd.h32(k)
f=lambda b,o: round(struct.unpack_from('<f',b,o)[0],4); u=lambda b,o: struct.unpack_from('<I',b,o)[0]
print('Damage direct records: key<parent  +0x08 +0x0C +0x10 +0x14 +0x18 +0x1C Flags  pad(+0x00..07,+0x24..27 zero)')
for r in cat.records:
  for c in r.components:
    if c.struct_hash!=0x7475B8EA: continue
    b=cat.component_buf(c); o=c.offset
    print('  %s<%s'%(nm(r.key),nm(r.parent) if r.parent else '-'),' '.join('%g'%f(b,o+a) for a in range(8,0x20,4)),hex(u(b,o+0x20)),b[o:o+8]==bytes(8) and b[o+0x24:o+0x28]==bytes(4))
ow=Counter(); fx=Counter()
for r in cat.records:
  for c,own in cat.components_of(r,True):
    if c.struct_hash==0x7475B8EA: ow[nm(own.key)]+=1; b=cat.component_buf(c); fx[(f(b,c.offset+0x18),hex(u(b,c.offset+0x20)))]+=1
print('Damage --inherit: records per owning record',ow.most_common(),' (+0x18, Flags) counts',sorted(fx.items()))
g=Counter(); ex=defaultdict(list)
for r in cat.records:
  for c in r.components:
    if c.struct_hash!=0xC746F5ED: continue
    b=cat.component_buf(c); o=c.offset; k=tuple(f(b,o+a) for a in range(0x28,0x40,4))+(hex(u(b,o+0x40)),); g[k]+=1; ex[k].append(nm(r.key))
print('SuspensionHandlingData direct: (+0x28 +0x2C +0x30 +0x34 +0x38 +0x3C Flags)')
for k,n in g.most_common(): print('  %3d %s %s'%(n,k,' '.join(ex[k][:16])+(' ...' if n>16 else '')))
"
```
Output:
- the 10 Damage rows of §3.1, with padding `True` on each;
- `Damage --inherit: records per owning record [('0xE260F38A', 472), ('VEHICLE', 103), ('0x2BBCA379', 25), ('0x196DDA40', 15), …]`;
- `(+0x18, Flags) counts [((0.2, '0x0'), 40), ((1.0, '0x0'), 575), ((1.0, '0x2'), 8)]`;
- the 5 scalar groups (231 / 54 / 11 / 6 / 6).

**V9b: `+0x38` / `+0x3C` by class**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
from collections import Counter
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); J=hr.joaat_lit
G={0x5C27AA11:'trailer',J('boat'):'boat',0x2BBCA379:'plane',0x196DDA40:'heli',J('train'):'train',J('bicycle'):'bicycle',J('quadbike'):'quad',J('bike'):'motorbike',0x750BA2FE:'heavy',0x428100C5:'heavy',0x31903E62:'heavy',J('bus'):'heavy',0x755FCFFE:'heavy',0x216F7570:'heavy',0x61D6BA8C:'heavy',J('utility'):'utility',J('car'):'car',0xE260F38A:'land-root',J('vehicle'):'vehicle-root'}
def cls(r):
  seen=set()
  while r is not None and r.key not in seen:
    seen.add(r.key)
    if r.key in G: return G[r.key]
    r=cat.by_key[r.parent][0] if r.parent and cat.by_key.get(r.parent) else None
c=Counter()
for r in cat.records:
  for x in r.components:
    if x.struct_hash==0xC746F5ED: b=cat.component_buf(x); c[(cls(r),round(struct.unpack_from('<f',b,x.offset+0x38)[0],3),round(struct.unpack_from('<f',b,x.offset+0x3C)[0],3))]+=1
for k,n in sorted(c.items()): print('  %-12s +0x38=%g +0x3C=%g  %d'%(k+(n,)))
"
```
Output: car, heavy, utility, trailer and land-root are `0.8 / 0.04` (161 + 48 + 9 + 23 + 1 = 242). All other classes are `0 / 1` (66).

**V10: bitsets** (tool)
```
python -B tools/handling_inspect.py bits --field Suspension.Axles
python -B tools/handling_inspect.py bits --field Suspension.Axles --inherit
python -B tools/handling_inspect.py bits --field SuspensionHandlingData.Flags
python -B tools/handling_inspect.py bits --field SuspensionHandlingData.Flags --inherit
python -B tools/handling_inspect.py bits --field Damage.Flags
python -B tools/handling_inspect.py bits --field Damage.Flags --inherit
```
Output:
- Axles: `FrontAxle 283`, `MiddleAxle 30`, `RearAxle 294`, `AllAxles 11` (direct elements, 603 values);
- SuspensionHandlingData.Flags: bit 1 `HF_OFFROAD_ABILITIES_X2` 11, bit 4 6, bit 5 6 (15 with `--inherit`);
- Damage.Flags: bit 1 `HF_HEAVYARMOUR` 6 (8 with `--inherit`).

**V11: correlations** (tool)
```
python -B tools/handling_inspect.py correlate --field Suspension.fSuspensionCompDamp --field Suspension.fSuspensionReboundDamp --field Suspension.fAntiRollBarForce --field Suspension.fSuspensionUpperLimit --field Suspension.fSuspensionLowerLimit --field Suspension.fSuspensionRaise --field Suspension.+0xB4 --field Suspension.+0xB8 --field Suspension.fGroundBumpScale
python -B tools/handling_inspect.py correlate --field Suspension.fSuspensionCompDamp --field Suspension.fSuspensionReboundDamp --field Suspension.fAntiRollBarForce --field Suspension.fSuspensionUpperLimit --field Suspension.fSuspensionLowerLimit --field Suspension.fSuspensionRaise --field Suspension.+0xB4 --field Suspension.+0xB8 --field Suspension.fGroundBumpScale --inherit
```
Output: `joined … 248`, label `suspensionInfo[0].…`, and the ρ / N cells quoted in §3.8.

**V12: layouts, dump, tests**
```
python -B tools/handling_inspect.py layouts
python -B tools/handling_inspect.py dump --model zion2 --inherit
python -B -m unittest discover -s tests
```
Output:
- `chassis_c746f5ed.json … SuspensionHandlingData … fields 3 confirmed 2 OK`, `damage.json … fields 7 confirmed 6 OK`, `suspension.json … fields 17 confirmed 16 OK`, `suspension_bone_entry_61bd2664.json … fields 1 confirmed 1 OK`, `problems 0`;
- `zion2` shows `suspensionInfo[0].fSuspensionCompDamp 0.28` and `Damage … (inherited from #5)`;
- `Ran 207 tests … OK`.

## 5. Open questions

1. **Names of the 28 unknown `SuspensionInfo` members**, chiefly:
   - the spring curve `+0x18` and its two empty sibling arrays;
   - the always-constant `+0x10`/`+0x14` (−1) and the three BOOLs;
   - groups A, B and C (§3.5);
   - `+0xB4`/`+0xB8` (−1 = auto?);
   - `+0x00` (aircraft load share).
2. **The six `SuspensionHandlingData` floats** (`+0x28 .. +0x3C`), the map member `0x3355ED14` (also in `WheelsHandlingData`), and the two map-entry BOOLs.
3. **Enum values without names:**
   - `Layout` value 2 (`0x69EEC649`, on `blazer4[1]` only);
   - Flags bits 3, 4 (dirt bikes) and 5 (helicopters) of `0x34FDB7F8`.
4. **What `Single` means.** `Layout = Single` elements list 2–4 wheels each; the name does not obviously fit.
5. **Real axle counts.** Whether mask `MiddleAxle|RearAxle` really marks three-axle trucks needs the vehicles' wheel-bone sets from their `.yft` models (not checked here). The `SuspensionHandlingData` map is a template, so it does not give real wheel counts.
6. **Runtime check.** Whether `--inherit` (child component replaces parent component) matches the game. This matters most for `Damage`, which is almost entirely inherited.
7. **Correlations by element.** `correlate` uses only `suspensionInfo[0]`. A per-index selector would allow front/rear comparisons (proposed in the T054 handoff).
