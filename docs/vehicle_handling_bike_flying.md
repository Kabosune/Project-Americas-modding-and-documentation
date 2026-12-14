# Vehicle Handling: `BikeHandling` (`BikeHandlingData`) and the flying components (`FlyingHandling`, `FlyingHandlingData` `0xF162038F`, `0x6BBB5D79`)

## 1. Overview

Four components of the vehicle handling PSO (`data.rpf @ 0x1C35B000`, read by [`tools/handling_inspect.py`](../tools/handling_inspect.py); hub: [vehicle_handling_rage9.md](vehicle_handling_rage9.md)) hold the two-wheeler and aircraft data:

| Struct | Label (layout file) | Size | Members | Carried by (direct / `--inherit`) |
| :--- | :--- | ---: | ---: | :--- |
| `0x53C1E998` | `BikeHandlingData`, old label `BikeHandling` (`bike_handling.json`) | 168 | 40 | 39 / 42 records: motorbikes, scooters, quads, bicycles (V4) |
| `0xF162038F` | `FlyingHandlingData`, old label `AircraftHandling` (`flying_container_f162038f.json`) | 352 | 7 (2 helpers) | 33 / 40 records: every helicopter, drone and plane (V4) |
| `0x6BBB5D79` | `VerticalFlyingHandling` (`flying_container_6bbb5d79.json`) | 192 | 4 (1 helper) | 2 / 2 records: the two VTOL planes (V4) |
| `0x6D59C63D` | `FlyingHandling` (`flying_handling.json`) | 160 | 30 (1 helper) | never direct; inline at `0xF162038F +0xC0` and `0x6BBB5D79 +0x20` → 35 instances on 34 records, 42 with `--inherit` (V3) |
| `0xCA68DF05` | `PlaneParts` (`flying_plane_parts.json`) | 144 | 19 (7 helpers) | inline at `0xF162038F +0x08` |
| `0xCF3E8BCC` | `PlanePartBone` (`flying_plane_part_bone.json`) | 12 | 3 | elements of the `PlaneParts` arrays and `PlaneParts.Tail` |
| `0x2D747AC0` | `BendingPart` (`flying_bending_part.json`) | 32 | 8 | elements of `0xF162038F.BendingParts` (`+0xA8`) |

**Struct names (T054, T062).** Struct name hashes in this PSO are `joaat_lit` of the class name, and four labels above are hash-confirmed struct names: `BikeHandlingData` = `0x53C1E998`, `FlyingHandlingData` = `0xF162038F`, `PlaneParts` = `0xCA68DF05` and `BendingPart` = `0x2D747AC0` ([vehicle_handling_rage9.md](vehicle_handling_rage9.md) V13). `handling_inspect.py` prints those names; the old labels `BikeHandling` and `AircraftHandling` stay valid as aliases, and this doc keeps them in its prose. `FlyingHandling`, `VerticalFlyingHandling` and `PlanePartBone` are descriptive labels (**Hypothesis**). `0x6BBB5D79` does hash-match `VerticalFlyingHandlingData` (hub V13), which the tool label lacks. Member names are `joaat_lit` (case-sensitive) and counted as confirmed only on a hash match (V2).

Key findings:

- **BikeHandling** keeps 17 GTA V `CBikeHandlingData` names; T055 adds `fBurnoutTorque`, `fBurnoutSpeed`, `fMinBalanceLoss`, `fMaxBalanceLoss`, `fBalanceRecoveryRate` → **22 of 40** named. GTA V's `fLeanFwdCOMMult`, `fLeanBakCOMMult` and `fBikeWheelGroundSideFrictionMult` are not in the schema (V2 exact list). A block of 8 members (`+0x74…+0xA4`) has one constant value on bicycles and another on every motorised bike (V5).
- **FlyingHandling** is GTA V `CFlyingHandlingData` with the `Initial*`, gear-door and turbulence-detail members removed. T055 adds `fTurbulenceMult` and the jet-blast family `fJetBlastRadius`, `fJetBlastDistance`, `fJetBlastForceMulti`, `JetBlastBones` (the slots of GTA V `fAfterburnerEffect*`) → **26 of 29** named.
- On helicopters and drones every FlyingHandling force term is 0 (V6): their rotor flight model lives in another component (§3.6, open question 1).
- **`0xF162038F`** (label `AircraftHandling`): `PlaneParts` (bone lists `Ailerons`, `Elevators`, `Rudders`, `SpeedBrakes`, `Flaps`, `Wings`, `WingTips`, `Tail`), `BendingParts` (wing flex), a 1-bit `Flags` set on turbine/jet aircraft, and FlyingHandling. Parts arrays are empty on all 11 helicopter/drone records and filled on all 22 plane records (V6).
- **`0x6BBB5D79`** (label `VerticalFlyingHandling`): a second FlyingHandling set (hover mode) plus an engine-bone list, only on the two VTOL planes `0x5F4991ED` (child of `HeavyTurbopropPlane`) and `0x7E3BAC72` (= `joaat_lower("VerticalFighterJet")`, child of `FighterJet`), which also carry `0xF162038F` (V4).
- Bone-name values: 61 of the 63 distinct non-zero hash values in the flying components are `joaat` of plane bone names (`aileron_l`, `wing_l_flex`, `exhaust_16`, …) (V9).

### 1.1 Class records

The catalog has abstract class records that children inherit from. These keys resolve with `joaat_lower` (32-bit; names chosen from plausible candidates, see V4): `BikeBase`, `Bike`, `bicycle`, `MountainBike`, `CruiserBike`, `MotocrossBike`, `SuperBike`, `QuadBike`, `Scooter`; `Aircraft`, `PlaneBase`, `FighterJet`, `VerticalFighterJet`, `JetEnginePlane`, `HeavyTurbopropPlane`, `PropellerPlane`, `LightPropellerPlane`, `LightTurbopropPlane`, `StuntPlane`. The helicopter class (`0x196DDA40`, parent `Aircraft`) and the drone class (`0xF073170B`, parent `0x196DDA40`; children `dzy200`, `DZY80`, `0xB18B6FB0`) did not resolve. **Hypothesis:** class names; a 32-bit match on a short CamelCase phrase is likely but not certain.

## 2. Layout

Statistics come from `fields` (V3): direct records, n = number of instances, then min / max / median / distinct. "C" = confirmed name. Vectors: w equals x on every instance (V7), so only x/y/z are given. Unknown members are left out of the layout JSONs (the tool prints their hash).

### 2.1 `BikeHandling` (`0x53C1E998`, 168 B, n = 39 direct, 42 inherit)

`+0x00..+0x07` is not a PSO member (vtable slot; zero in the PSO on 39/39, V7).

| Off | Type | Member hash | Name | Status | min / max / median / distinct | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x08` | FLOAT | `0x46DDAD83` | `fLeanFwdForceMult` | C | 0 / 25.3 / 15.5 / 31 | confirmed |
| `+0x0C` | FLOAT | `0x9FF86200` | `fLeanBakForceMult` | C | 0 / 32.5 / 16.8 / 31 | confirmed |
| `+0x10` | FLOAT | `0x927C75AA` | — | unknown | 1 / 2 / 1 / 4 (≠1 only on bicycles) | low |
| `+0x14` | FLOAT | `0xF4E53225` | `fMaxBankAngle` | C | 0 / 0.92 / 0.53 / 24 | confirmed |
| `+0x18` | FLOAT | `0xE941D209` | `fFullAnimAngle` | C | 0 / 0.92 / 0.5 / 24 | confirmed |
| `+0x1C` | FLOAT | `0xA21A0A1E` | `fDesLeanReturnFrac` | C | 0.045 / 0.2 / 0.09 / 16 | confirmed |
| `+0x20` | FLOAT | `0x01E79443` | `fStickLeanMult` | C | 0 / 1.5 / 1.1 / 10 | confirmed |
| `+0x24` | FLOAT | `0xF7728BAC` | — | unknown | 0 / 20 / 1 / 5 | low |
| `+0x28` | FLOAT | `0x0DC12C55` | `fBrakingStabilityMult` | C | 0 / 2.9 / 0.85 / 7 | confirmed |
| `+0x2C` | FLOAT | `0x1B5A9E6E` | `fInAirSteerMult` | C | 0 on all | confirmed |
| `+0x30` | FLOAT | `0xD46E8CB5` | — | unknown | 0.3 on all | low |
| `+0x34` | FLOAT | `0x3E9491D6` | — | unknown | 0.1 / 0.15 / 0.1 / 2 | low |
| `+0x38` | FLOAT | `0xD4A43F45` | `fWheelieBalancePoint` | C | 0 / 0.48 / 0.025 / 8 | confirmed |
| `+0x3C` | FLOAT | `0x1CD9A535` | `fStoppieBalancePoint` | C | −0.42 / 0 / −0.025 / 6 | confirmed |
| `+0x40` | FLOAT | `0xAEC951D2` | `fWheelieSteerMult` | C | −0.5 / 0 / 0 / 3 | confirmed |
| `+0x44` | FLOAT | `0xC93275BD` | — | unknown | 0.22 / 1 / 1 / 4 | low |
| `+0x48` | FLOAT | `0x1D4441E1` | `fRearBalanceMult` | C | 0 / 1600 / 450 / 21 | confirmed |
| `+0x4C` | FLOAT | `0x02B802A4` | `fFrontBalanceMult` | C | 0 / 95 / 41 / 23 | confirmed |
| `+0x50` | FLOAT | `0x3F8E8152` | `fBikeGroundSideFrictionMult` | C | 0.2 / 1.4 / 1 / 3 | confirmed |
| `+0x54` | FLOAT | `0x9CF87F4F` | `fBikeOnStandLeanAngle` | C | −0.335452 / 0 / −0.262 / 6 | confirmed |
| `+0x58` | FLOAT | `0xF0A4A9EE` | `fBikeOnStandSteerAngle` | C | 0.3 / 0.7 / 0.3 / 2 | confirmed |
| `+0x5C` | FLOAT | `0xAC01844D` | `fJumpForce` | C | 0 / 9.6 / 0 / 10 | confirmed |
| `+0x60` | FLOAT | `0x0C6DF567` | — | unknown | 0 on all | low |
| `+0x64` | FLOAT | `0x673A38D2` | `fBurnoutTorque` | C (T055, d2) | −5.3 / −1.5 / −2.5 / 5 | confirmed |
| `+0x68` | FLOAT | `0x3DD313CC` | `fBurnoutSpeed` | C (T055, d2) | 1 / 2.1 / 1.8 / 5 | confirmed |
| `+0x6C` | FLOAT | `0x53801C67` | — | unknown | 0 on all | low |
| `+0x70` | FLOAT | `0x246E6771` | — | unknown | 46 on all | low |
| `+0x74` | FLOAT | `0x20AFC101` | — | unknown | 50 / 65 / 65 / 2 (50 = bicycles) | medium (class constant) |
| `+0x78` | FLOAT | `0x603923D1` | — | unknown | 10 on all | low |
| `+0x7C` | FLOAT | `0xC88C99B1` | — | unknown | 6 / 7 / 6 / 2 (7 = bicycles) | medium (class constant) |
| `+0x80` | FLOAT | `0x54E231E1` | — | unknown | 10 / 22 / 10 / 2 (22 = bicycles) | medium (class constant) |
| `+0x84` | FLOAT | `0xAA5AE489` | — | unknown | 5 / 10 / 10 / 2 (5 = bicycles) | medium (class constant) |
| `+0x88` | FLOAT | `0xB63585DB` | `fMinBalanceLoss` | C (T055, d3 family) | 0 / 0.3 / 0 / 2 (0.3 = bicycles) | confirmed |
| `+0x8C` | FLOAT | `0xCB5B2CD0` | `fMaxBalanceLoss` | C (T055, d3 family) | 0 / 1.35 / 0 / 2 (1.35 = bicycles) | confirmed |
| `+0x90` | FLOAT | `0xD8C42009` | `fBalanceRecoveryRate` | C (T055, d3 family) | 0.5 on all | confirmed |
| `+0x94` | FLOAT | `0xDE93F253` | — | unknown | 0.1 / 0.7 / 0.7 / 2 (0.1 = `eboost`) | low |
| `+0x98` | FLOAT | `0xEBF3DAB2` | — | unknown | 0.8 / 1.5 / 1.3 / 8 | low |
| `+0x9C` | FLOAT | `0x799D75DC` | — | unknown | 1.4 / 5 / 3 / 8 | low |
| `+0xA0` | FLOAT | `0xD4AA208E` | — | unknown | 1.4 / 3 / 3 / 3 (1.4 bicycles, 2 quads, 3 others) | medium (class constant) |
| `+0xA4` | FLOAT | `0x9FB24135` | — | unknown | 0.55 / 0.85 / 0.85 / 2 (0.55 = bicycles) | medium (class constant) |

Summary: **22 confirmed**, **0 hypothesis names**, **18 unknown**.

### 2.2 `FlyingHandling` (`0x6D59C63D`, 160 B, n = 35 instances direct, 42 inherit)

Offsets are inside FlyingHandling; add `+0xC0` (in `0xF162038F`) or `+0x20` (in `0x6BBB5D79`) for the component offset.

| Off | Type | Member hash | Name | Status | min / max / median / distinct | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | FLOAT | `0xFADA0C06` | `fThrust` | C | 0 / 2.248 / 0.84 / 16 | confirmed |
| `+0x04` | FLOAT | `0x171BB8DA` | `fThrustFallOff` | C | 0 / 0.065 / 6e-05 / 14 | confirmed |
| `+0x08` | FLOAT | `0x04C73D97` | — | unknown | 1 on all 35 | low |
| `+0x0C` | FLOAT | `0xB168BE56` | `fThrustVectoring` | C | 0 / 0.2 / 0 / 2 (0.2 = both VTOL instances) | confirmed |
| `+0x10` | FLOAT | `0x3C242A84` | `fYawMult` | C | −3 / 0 / −3e-05 / 5 | confirmed |
| `+0x14` | FLOAT | `0xEF60980D` | `fYawStabilise` | C | 0 / 0.002 / 0.00015 / 5 | confirmed |
| `+0x18` | FLOAT | `0x5E51E778` | `fSideSlipMult` | C | 0 / 0.016 / 0.013 / 4 | confirmed |
| `+0x1C` | FLOAT | `0xCCC2D0CB` | `fRollMult` | C | 0 / 0.6 / 0.0045 / 6 | confirmed |
| `+0x20` | FLOAT | `0x0A493ABD` | `fRollStabilise` | C | 0 / 0.012 / 0.0004 / 4 | confirmed |
| `+0x24` | FLOAT | `0x9C2809CD` | `fPitchMult` | C | 0 / 0.4 / 0.0002 / 6 | confirmed |
| `+0x28` | FLOAT | `0x8A771501` | `fPitchStabilise` | C | 0 / 0.015 / 0.0001 / 6 | confirmed |
| `+0x2C` | FLOAT | `0x4083CCF1` | `fFormLiftMult` | C | 0 / 0.7 / 0.0002 / 6 | confirmed |
| `+0x30` | FLOAT | `0x75F852EE` | `fAttackLiftMult` | C | 0 / 10 / 0.0004 / 6 | confirmed |
| `+0x34` | FLOAT | `0x1DCC598E` | `fAttackDiveMult` | C | 0 / 10 / 0.0004 / 6 | confirmed |
| `+0x38` | FLOAT | `0x17F5FD16` | `fGearDownDragV` | C | 0 / 0.1 / 0.02 / 5 | confirmed |
| `+0x3C` | FLOAT | `0xA5E64E6E` | `fGearDownLiftMult` | C | 0.95 / 1 / 1 / 3 | confirmed |
| `+0x40` | FLOAT | `0xD95566B6` | `fWindMult` | C | 0 / 0.5 / 0.3 / 8 | confirmed |
| `+0x44` | FLOAT | `0xCB16F9A7` | `fTurbulenceMult` | C (T055, d2) | 0.5 / 10 / 1 / 4 | confirmed |
| `+0x48` | FLOAT | `0xA59EB6D9` | `fMoveRes` | C | 0.002 / 0.075 / 0.015 / 11 | confirmed |
| `+0x4C` | (pad, 4 B) | — | — | not a member | zero on 35/35 (V7) | confirmed |
| `+0x50` | VEC3V_ALT | `0x8C62960A` | `vecTurnRes` | C | x 0.1/2.8/0.2/8 · y 0.5/2.7/0.7/7 · z 0.3/2.8/0.5/7 | confirmed |
| `+0x60` | VEC3V_ALT | `0x7FD5E37A` | `vecSpeedRes` | C | x 0.05/1/0.06/6 · y 0.002/0.5/0.078/6 · z 0.05/0.7/0.08/6 | confirmed |
| `+0x70` | FLOAT | `0x2EF9AC48` | `fBodyDamageControlEffectMult` | C | 0 / 0.1 / 0.1 / 2 | confirmed |
| `+0x74` | FLOAT | `0xA8506EDD` | — | unknown | 0 / 3 / 3 / 3 (0 heli/drone, 3 planes, 1 VTOL) | medium (class pattern) |
| `+0x78` | FLOAT | `0xE75282A2` | — | unknown | 0 / 6 / 6 / 2 (6 planes, 0 others) | medium (class pattern) |
| `+0x7C` | FLOAT | `0x7846D27D` | `fJetBlastRadius` | C (T055, d2) | 0.3 / 2.3 / 0.5 / 6 | confirmed |
| `+0x80` | FLOAT | `0xBD920241` | `fJetBlastDistance` | C (T055, d2) | 4 / 60 / 4 / 6 | confirmed |
| `+0x84` | FLOAT | `0xC181AB46` | `fJetBlastForceMulti` | C (T055, family) | 0.2 / 1.8 / 0.2 / 2 | confirmed |
| `+0x88` | ARRAY_ATARRAY of ATHASHSTRING32 (ns 14) | `0x9C0D3988` | `JetBlastBones` | C (T055, d2) | `[]` ×23, `exhaust…exhaust_16` ×9, `exhaust…exhaust_4` ×1, `[afterburner]` ×2 | confirmed |
| `+0x98` | FLOAT | `0x9DF9F15F` | `fSubmergeLevelToPullHeliUnderwater` | C | 0.3 / 0.9 / 0.3 / 2 (0.9 = heli/drone) | confirmed |
| `+0x9C` | (pad, 4 B) | — | — | not a member | zero on 35/35 (V7) | confirmed |

Summary: **26 confirmed**, **0 hypothesis names**, **3 unknown** (plus the array-element helper).

### 2.3 `0xF162038F` — `AircraftHandling` (352 B, n = 33 direct, 40 inherit)

| Off | Type | Member hash | Name | Status | Values | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | (vtable, 8 B) | — | — | not a member | zero on 33/33 (V7) | confirmed |
| `+0x08` | STRUCT `0xCA68DF05` | `0xCA68DF05` | `PlaneParts` | C (T055, d2) | see 2.4 | confirmed |
| `+0x94` | (pad, 4 B) | — | — | not a member | zero 33/33 | confirmed |
| `+0x98` | ARRAY_ATARRAY of STRUCT `0x4FFB658F` | `0x8DC91E41` | — | unknown | empty on 33/33; element struct `0x4FFB658F` is not in the schema (V1) | low |
| `+0xA8` | ARRAY_ATARRAY of STRUCT `0x2D747AC0` | `0x6FC73AA9` | `BendingParts` | C (T055, d2) | 2 elements on 22 planes, empty on 11 helis/drones (V6); see 2.6 | confirmed |
| `+0xB8` | BITSET32 (enum `0x237FEE47`, 1 value `0x05B520B4`) | `0x4B621302` | `Flags` | C | `0` ×21, `0x1` ×12 (V6) | confirmed (name) |
| `+0xBC` | (pad, 4 B) | — | — | not a member | zero 33/33 | confirmed |
| `+0xC0` | STRUCT `0x6D59C63D` | `0xDB9DC63A` | — | unknown | FlyingHandling, see 2.2 | low (name) |

Summary: **3 confirmed**, **0 hypothesis**, **2 unknown** member names.

### 2.4 `0xCA68DF05` — `PlaneParts` (144 B, inline at `0xF162038F +0x08`)

Offsets are inside PlaneParts (add `+0x08` for the component offset). Array elements are `PlanePartBone` (2.5). Element counts are for the 22 plane records; on the 11 heli/drone records every array is empty and `Tail.boneId` = 0 (V6).

| Off | Type | Member hash | Name | Status | Values (V3, V6, V9) | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | FLOAT | `0xF5B9F3EF` | — | unknown | −1 / 15000 / 160 / 8 | medium (see 3.4) |
| `+0x04` | FLOAT | `0x2B14101D` | — | unknown | −1 / 20000 / 260 / 7 | medium |
| `+0x08` | FLOAT | `0x6E00E352` | — | unknown | −1 / 15000 / 200 / 7 | medium |
| `+0x0C` | FLOAT | `0xD10B7701` | — | unknown | 0 on all 33 | low |
| `+0x10` | ARRAY_ATARRAY | `0x516E322E` | `Ailerons` | C (d2) | 2 per plane: `aileron_l`, `aileron_r` | confirmed |
| `+0x20` | ARRAY_ATARRAY | `0xD5F315B1` | `Elevators` | C (d2) | 2: `elevator_l`, `elevator_r` | confirmed |
| `+0x30` | ARRAY_ATARRAY | `0x3B435448` | `Rudders` | C (d2) | 2: `rudder`, `rudder_2` | confirmed |
| `+0x40` | ARRAY_ATARRAY | `0x2C25580F` | `SpeedBrakes` | C (d2) | 6: `airbrake_l`, `_r`, `_ll`, `_rr`, `_l2`, `_r2` | confirmed |
| `+0x50` | ARRAY_ATARRAY | `0x670653BE` | `Flaps` | C (d2) | 4: `flap_l`, `flap_r`, `flap_lm`, `flap_rm` | confirmed |
| `+0x60` | ARRAY_ATARRAY | `0xAC471934` | `Wings` | C (d2) | 2: `wing_l`, `wing_r` | confirmed |
| `+0x70` | ARRAY_ATARRAY | `0x650BF17E` | `WingTips` | C (d2) | 2: `wing_l_tip`, `wing_r_tip`; `duster` has 4: `wing_{l,r}_{upper,lower}_tip` | confirmed |
| `+0x80` | STRUCT `0xCF3E8BCC` | `0xE4C669DE` | `Tail` | C (d2) | `boneId` = `tail` on 22 planes, 0 on 11 | confirmed |
| `+0x8C` | (pad, 4 B) | — | — | not a member | zero 33/33 (`+0x94` of the component) | confirmed |

Summary: **8 confirmed**, **0 hypothesis**, **4 unknown** (plus 7 array-element helpers).

### 2.5 `0xCF3E8BCC` — `PlanePartBone` (12 B)

| Off | Type | Member hash | Name | Status | Values | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | ATHASHSTRING32 (ns 14) | `0xCA4BA271` | `boneId` | C | `joaat` of a bone name (`aileron_l` …) | confirmed |
| `+0x04` | ATFINALHASHSTRING | `0x4EDEAF93` | — | unknown | `joaat` of the bone name without `_` (`aileronl`, `flaplm`, `rudder2`, `airbrakell`, `wingl`) or 0; 0 on `airbrake_l2`/`_r2`, `WingTips` and `Tail` | medium (second name of the part) |
| `+0x08` | BOOL | `0x70A49508` | — | unknown | true on `airbrake_l2` and `airbrake_r2` (`dump --model lazer`); `fields` shows it false on every other array (V3) | low |

Summary: **1 confirmed**, **0 hypothesis**, **2 unknown**.

### 2.6 `0x2D747AC0` — `BendingPart` (32 B, n = 44 elements on 22 planes)

| Off | Type | Member hash | Name | Status | Values | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | ATHASHSTRING32 (ns 14) | `0x0ABCC7E9` | `partBoneId` | C (d2, `--lower-first`) | `wing_l_flex` / `wing_r_flex` | confirmed |
| `+0x04` | ATHASHSTRING32 (ns 14) | `0xD2C242B2` | `wingBoneId` | C (d2, `--lower-first`) | `wing_l` / `wing_r` | confirmed |
| `+0x08` | ATFINALHASHSTRING | `0x1EB78C81` | — | unknown | `wingl` / `wingr` (same as `Wings[i]` `+0x04`) | medium |
| `+0x0C` | FLOAT | `0x114A8B03` | `fMaxOffset` | C (d2) | 0.2 on all | confirmed |
| `+0x10` | FLOAT | `0x01664756` | — | unknown | 0.5 on all | low |
| `+0x14` | FLOAT | `0xC7049A07` | — | unknown | 0.05 on all | low |
| `+0x18` | FLOAT | `0x81FAFCEA` | — | unknown | 8 on all | low |
| `+0x1C` | FLOAT | `0xCB591EAF` | `fAerodynamicDamping` | C (d2) | −1 on all | confirmed |

Summary: **4 confirmed**, **0 hypothesis**, **4 unknown**.

### 2.7 `0x6BBB5D79` — `VerticalFlyingHandling` (192 B, n = 2)

| Off | Type | Member hash | Name | Status | Values | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | (vtable, 8 B) | — | — | not a member | zero 2/2 | confirmed |
| `+0x08` | FLOAT | `0xE315A8CD` | — | unknown | 0.1 (`0x5F4991ED`), 1 (`0x7E3BAC72`) | low |
| `+0x0C` | (pad, 4 B) | — | — | not a member | zero 2/2 | confirmed |
| `+0x10` | ARRAY_ATARRAY of ATHASHSTRING32 (ns 14) | `0x8DD35023` | — | unknown | `[engine_l, engine_r]` (`0x5F4991ED`); `[0x5C4A5981, 0xCE453D71]` (`0x7E3BAC72`, unresolved) | medium (rotating-engine bones) |
| `+0x20` | STRUCT `0x6D59C63D` | `0xDB9DC63A` | — | unknown | FlyingHandling (hover-mode values, 3.5) | low (name) |

Summary: **0 confirmed**, **0 hypothesis**, **3 unknown**.

## 3. Field semantics

### 3.1 Who carries what (V4)

| Class | BikeHandling direct / inherit | Records |
| :--- | :--- | :--- |
| motorbike (under `Bike`, not scooter/quad) | 21 / 22 | `Bike`, `SuperBike` (`alvinov1`, `carbonrs`, `DOUBLE`, `fcr`, `lectro`, `sfb1000`), `MotocrossBike` (`aphid`, `cliffhanger`, `enduro`, `manchez`, `sanchez`), `CruiserBike` (`nightblade2`, `sovereign107`, `0xD60D0A60`→`avarus`, `zombieb`), `esskey`, `Pulsebike` |
| scooter (under `Scooter`) | 4 / 4 | `Scooter`, `eboost`, `nimbe`, `ragno` |
| quad (under `QuadBike`) | 3 / 4 | `QuadBike`, `blazer4`, `verus` (+ `0x01AE51FC` inherits from `blazer4`) |
| bicycle (under `bicycle`) | 11 / 12 | `bicycle`, `MountainBike`, `bmx`, `crusher`, `erode`, `lombike`, `cruiser`, `scorcher`, `tribike`, `0x95E14668`, `0xBAD66589` (+ `0xA0358936` inherits) |

`BikeBase` (parent of `Bike` and `bicycle`) does not carry BikeHandling. Quad bikes use BikeHandling (with `fMaxBankAngle` 0 on `blazer4`).

| Class | `AircraftHandling` direct / inherit | `VerticalFlyingHandling` | Records |
| :--- | :--- | :--- | :--- |
| helicopter (`0x196DDA40` tree) | 10 / 11 | 0 | `0x196DDA40`, `buzzard`, `cargobob`, `crake`, `maverick`, `polmav`, `seasparrow`, `supervolito`, `swift`, `valkyrie` (+ `volatus` inherits) |
| drone (`0xF073170B` tree) | 1 / 4 | 0 | `0xF073170B` (+ `dzy200`, `DZY80`, `0xB18B6FB0` inherit) |
| plane (`PlaneBase` tree) | 22 / 25 | 2 / 2 | `PlaneBase`, `FighterJet`, `lazer`, `JetEnginePlane`, `shamal`, `Nimbus`, `jet`, `jet2`, `HeavyTurbopropPlane`, `LightPropellerPlane`, `mallard`, `StuntPlane`, `duster`, `duster2`, `dodo`, `mammatus`, … (+ `PropellerPlane`, `0xCA56A3D2`, `VerticalFighterJet` inherit) |

- The `Aircraft` root record carries no AircraftHandling; every other record under it does (with `--inherit`).
- No blimp record exists (`blimp`, `blimp2`, `blimp3` keys are absent).
- All 15 records with `BasePhysics +0x14` = 9.0 (T053) are the 11 helicopters and 4 drones above, and all carry AircraftHandling (V4).

### 3.2 BikeHandling
- **Lean and balance** (`+0x08…+0x5C`) are the GTA V `CBikeHandlingData` fields in GTA V order, minus `fLeanFwdCOMMult`/`fLeanBakCOMMult`/`fBikeWheelGroundSideFrictionMult`, with four new members inserted (`+0x10`, `+0x24`, `+0x30`/`+0x34`, `+0x44`). `fFullAnimAngle` ≤ `fMaxBankAngle` on 38 of 39 records (V7).
- **`fJumpForce`** is non-zero on all 11 bicycles and on `eboost` (V5): the bunny hop.
- **`fBurnoutTorque` / `fBurnoutSpeed`** (`+0x64`/`+0x68`): torque is negative on every record (−1.5 … −5.3). **Hypothesis:** a pitch torque applied while doing a standing burnout below `fBurnoutSpeed` (m/s). Not runtime-checked.
- **`fMinBalanceLoss` / `fMaxBalanceLoss` / `fBalanceRecoveryRate`** (`+0x88…+0x90`): Min ≤ Max on 39/39 (V7); both are non-zero only on bicycles (0.3 / 1.35). **Hypothesis:** rider balance loss (e.g. falling off) is modelled only for pedal bikes.
- **Bicycle constants** (`+0x74`, `+0x7C`, `+0x80`, `+0x84`, `+0xA0`, `+0xA4`): one value on every bicycle and another on every motorised bike (quads differ only at `+0xA0`) (V5). **Hypothesis:** rider/pedalling parameters (pedal speed, stamina or ped animation rates). `+0x70` (46) and `+0x78` (10) are constants on all 39.
- `+0x10` is 1 on every motorised bike; bicycles have 1, 1.5 (`bmx`), 1.6 (`scorcher`), 2 (`0xBAD66589`) (V5, V3 CSV). `+0x24` is 20 on `0xBAD66589` and `avarus`.
- `eboost` (child of `Scooter`) is unusual: `fLeanFwdForceMult` = `fLeanBakForceMult` = `fRearBalanceMult` = 0, `+0x94` = 0.1 (only record), `fBikeOnStandSteerAngle` 0.7 (only record). **Hypothesis:** a stand-up e-scooter.

### 3.3 FlyingHandling
- **Heli/drone instances** (11): every thrust, yaw/roll/pitch and lift term is 0, `fGearDownDragV` 0.1, `vecTurnRes` 0.7 (0.6 on `valkyrie`), `vecSpeedRes` 0.1, `fSubmergeLevelToPullHeliUnderwater` 0.9 (planes 0.3) (V6, V3 CSV). The heli flight parameters are therefore elsewhere (open question 1). The one heli-specific named field keeps its GTA V meaning.
- **Jet blast** (`+0x7C…+0x88`): the default is (radius 0.5, distance 4, force 0.2) with no bones, on helis and piston planes. Jets and turboprops have force 1.8 and larger radius/distance (`jet` 2.3 / 60, `jet2` 1.8 / 50, `lazer` 0.7 / 20). `JetBlastBones` lists the emitters: `afterburner` on `lazer`/`FighterJet`, 16 `exhaust…` bones on the jet/turboprop planes (V6). This is the GTA V `fAfterburnerEffectRadius/Distance/ForceMulti` slot under new names.
- **`+0x74` / `+0x78`**: 0/0 on helis and drones, 3/6 on all 22 plane instances, 1/0 on the two hover-mode instances (V6). **Hypothesis:** the GTA V `fOnGroundYawBoostSpeedPeak` / `fOnGroundYawBoostSpeedCap` pair (taxi steering boost), which sits in the same region in GTA V; the GTA V names and ~4.5 M `f`+ground/yaw/boost phrases do not hash-match (V2c).
- `+0x08` is 1.0 on all 35. `fTurbulenceMult` is 1 except `swift` 0.5, `lazer` 4, `jet` 10.

### 3.4 AircraftHandling container
- **`Flags` bit 0** (enum value `0x05B520B4`, unnamed) is set on 12 plane records: `FighterJet`, `lazer`, `JetEnginePlane`, `shamal`, `Nimbus`, `0x9B0DBEC2`, `jet`, `jet2`, `0x14B5EC1A`, `HeavyTurbopropPlane`, `0x5F4991ED`, `LightTurbopropPlane` (V6). These are exactly the plane records with `fJetBlastForceMulti` = 1.8 in AircraftHandling. **Hypothesis:** "turbine engine" (jet or turboprop) flag.
- **`PlaneParts +0x00/+0x04/+0x08`**: −1 on helis; planes use the default 160 / 260 / 200, `mallard` 80 / 100 / 80, `0x8316534F` 370 / 520 / 450, `shamal`/`Nimbus` 400 / 1200 / 700, `lazer` 900 / 1200 / −1, `jet2`/`0x9B0DBEC2` 6000 / 8000 / 6000, `jet` 15000 / 20000 / 15000 (V6). They grow with aircraft size. **Hypothesis:** per-part damage or break-off thresholds (−1 = disabled); not runtime-checked.
- **Bones.** The `PlaneParts` lists name the animated control surfaces. `PlanePartBone +0x04` repeats the name without underscore. **Hypothesis:** a fragment/damage-group name for the part.
- **`BendingParts`**: one wing-flex entry per wing (`wing_l_flex` bending around `wing_l`), with `fMaxOffset` 0.2 and `fAerodynamicDamping` −1 everywhere; the three unnamed floats (0.5, 0.05, 8) are constant too. **Hypothesis:** spring mass / damping / stiffness of the flex.

### 3.5 VerticalFlyingHandling
Its FlyingHandling has helicopter-like values: `fThrust` 1.25 / 1.4, `fThrustFallOff` 0.065 / 0.035, `fThrustVectoring` 0.2, `fYawMult` −1.1 / −3, `fRollMult` 0.2 / 0.6, `fPitchMult` 0.15 / 0.4, `vecTurnRes` ≈ 2.8 (V3). The record's AircraftHandling FlyingHandling has the plane values. **Hypothesis:** the game switches between the two sets with the hover/VTOL mode, like GTA V's `HANDLING_TYPE_VERTICAL_FLYING` second `CFlyingHandlingData` on the Hydra/Tula; `+0x10` is the list of engine bones that rotate. `+0x08` (0.1 / 1) may be a transition time or rate.

## 4. Verification

All commands run from the repo root against an unmodified install (`GTA6_DIR` or `D:\Games\GTA6`). Model names come from the hash cache `D:\GTA6-work\hash_resolver\gta6_hash_cache.json`; without it they print as hashes. All read-only.

**V1: schema** (sizes, members, types, array element refs)
```
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, pso_decode as pd
pso=hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))
for sh in (0x53C1E998,0x6D59C63D,0xF162038F,0xCA68DF05,0xCF3E8BCC,0x2D747AC0,0x6BBB5D79):
  sd=pso.structs[sh]; print('struct',pd.h32(sh),'size',sd.size,'members',len(sd.members))
  for m in sd.members: print('  +0x%02X %-17s %s flags=0x%X ref=%s'%(m.offset, pd.PSO_TYPES.get(m.type_id), pd.h32(m.name_hash), m.flags, pd.h32(m.referent_hash)))
print('0x4FFB658F in schema', 0x4FFB658F in pso.structs, '; enum 0x237FEE47', [(v,pd.h32(h)) for v,h in pso.enums[0x237FEE47].values])
"
```
Output: sizes 168 / 160 / 352 / 144 / 12 / 32 / 192 with 40 / 30 / 7 / 19 / 3 / 8 / 4 members, the rows of §2, `0x4FFB658F in schema False`, enum `[(0, '0x05B520B4')]`.

**V2: names**

(a) probe tiers (`W=tools/handling_layouts/probe_words_bike_flying.txt`; `C="--component BikeHandling --component 0xF162038F --component 0x6BBB5D79 --include-named"`):
```
python -B tools/handling_inspect.py probe $C
python -B tools/handling_inspect.py probe $C --depth 2 --any-prefix --lower-first --enum-values --words $W
python -B tools/handling_inspect.py probe $C --depth 2 --any-prefix --lower-first --enum-values --words $W --decoys 100 --seed 1
python -B tools/handling_inspect.py probe $C --depth 3 --enum-values --words $W
python -B tools/handling_inspect.py probe $C --depth 3 --enum-values --words $W --decoys 100 --seed 1
```

| Run | Targets | Expected chance | Hit hashes | Decoys: targets / hit hashes |
| :--- | ---: | ---: | ---: | :--- |
| default (depth 2) | 99 | 0.012 | 55 | — |
| depth 2, `--any-prefix --lower-first --enum-values --words $W` | 100 | 0.218 | 60 | 100 / 0 |
| depth 3, `--enum-values --words $W` | 100 | 21.0 | 72 | 100 / 17 |

- The default run's built-in vocabulary includes CamelCase tokens of layout names, so after this task's layouts it is not independent evidence; the depth-2 run with the word list is the accepted tier. The word list's compound tokens (`WingTips`, `JetBlast`, GTA V names without prefix …) were added while searching, so for names using them only the low chance count (0.218) and the coherence with neighbours support them.
- Accepted from depth 2: `fBurnoutTorque`, `fBurnoutSpeed`, `fTurbulenceMult`, `fJetBlastRadius`, `fJetBlastDistance`, `JetBlastBones`, `PlaneParts`, `Ailerons`, `Elevators`, `Rudders`, `SpeedBrakes`, `Flaps`, `Wings`, `WingTips`, `Tail`, `BendingParts`, `partBoneId`, `wingBoneId`, `fMaxOffset`, `fAerodynamicDamping`.
- Accepted from depth 3 as a family (three adjacent hits with coherent meaning and Min ≤ Max on 39/39): `fMinBalanceLoss`, `fMaxBalanceLoss`, `fBalanceRecoveryRate`.
- Rejected as chance (depth 3 only, no value/neighbour support): `fReverseThrustCoefficient` (FH `+0x08`, constant 1), `fElevonPitchRatio` (PlaneParts `+0x0C`, constant 0), `fTrimRateHands`, `fMopedLimiterHoverVelocityScale`, `fGrainSeaHandlebars`/`fMudWingsHeight`, `sTrailMissileResist`, `hHotPlayerReduction`, `hScaleAngularDampingHard`, `aRaiseConstantMod`, `nUpshiftCollectivePowered`, `fSeatClutchSkidding`, and second names on already-named hashes (`RegenRightInertia`, `aAutorotateOnGroundYawBoostSpeedCapAlign`, `vecSelfLevelingPitchTorqueScaleSpeedPeakDescent`, `aTurbulencePitchTorqueMultiJetVel`, `StabilityAssistLaunchDoors`).

(b) `fJetBlastForceMulti` (family search next to the two depth-2 `fJetBlast*` hits) and the negative searches:
```
python -B -c "
import sys,itertools; sys.path.insert(0,'tools'); import hash_resolver as hr
T={0xC181AB46:'FH+84',0xA8506EDD:'FH+74',0xE75282A2:'FH+78'}
w='JetBlast Force Mult Multi Multiplier Scale Strength Power Impulse Push Speed Velocity Time Duration Max Min Radius Distance Length Width Angle Cone Falloff FallOff Decay Damage Ped Peds Object Objects Vehicle Vehicles Effect Fx Ptfx Sound Height Offset Range Rate'.split()
n=0
for k in (1,2,3):
  for combo in itertools.product(w,repeat=k):
    for p in ('f','','m_f','b'):
      n+=1; c=p+''.join(combo)
      if hr.joaat_lit(c) in T: print(T[hr.joaat_lit(c)], c)
print('candidates', n, 'expected chance', round(n*len(T)/2**32,4))
import handling_inspect as hi, gta6_paths as gp
pso=hi.load_pso(gp.resolve_archive(None,None,'data.rpf')); M={m.name_hash for sh in (0x53C1E998,0x6D59C63D,0xF162038F,0xCA68DF05,0xCF3E8BCC,0x2D747AC0,0x6BBB5D79) for m in pso.structs[sh].members}
for s in ('fLeanFwdCOMMult','fLeanBakCOMMult','fBikeWheelGroundSideFrictionMult','fOnGroundYawBoostSpeedPeak','fOnGroundYawBoostSpeedCap','fAfterburnerEffectRadius','fInitialThrust','fGearDoorFrontOpen','FlyingHandling'): print('miss-check', s, '0x%08X'%hr.joaat_lit(s), hr.joaat_lit(s) in M)
"
```
Output: `FH+84 fJetBlastForceMulti`, `candidates 262560 expected chance 0.0002`, and every `miss-check` line ends in `False` (not a member hash of these 7 structs).

(c) `+0x74`/`+0x78` ground-yaw-boost phrases (no hit):
```
python -B -c "
import sys,itertools; sys.path.insert(0,'tools'); import hash_resolver as hr
T={0xA8506EDD,0xE75282A2}
w='On Ground OnGround Taxi Taxiing Yaw Steer Steering Turn Turning Boost Speed Peak Cap Max Min Mult Multi Rate Torque Force Low High Wheel Nose NoseWheel Rudder Assist Limit Threshold Start End Full Zero Thrust Reverse Initial Idle Base Vertical Hover Transition Mode Time Duration Blend Lerp Ratio Scale'.split()
n=0
for k in (1,2,3,4):
  for combo in itertools.product(w,repeat=k):
    n+=1
    if hr.joaat_lit('f'+''.join(combo)) in T: print('hit','f'+''.join(combo))
print('candidates', n)
"
```
Output: no `hit` line; `candidates 5884900`.

**V3: per-member statistics** (the §2 numbers)
```
python -B tools/handling_inspect.py fields --component BikeHandling
python -B tools/handling_inspect.py fields --component FlyingHandling
python -B tools/handling_inspect.py fields --component AircraftHandling
python -B tools/handling_inspect.py fields --component VerticalFlyingHandling
python -B tools/handling_inspect.py fields --component BikeHandling --inherit
python -B tools/handling_inspect.py fields --component FlyingHandling --inherit
python -B tools/handling_inspect.py export-csv --component FlyingHandling --out D:\GTA6-work\T055
python -B tools/handling_inspect.py export-csv --component BikeHandling --out D:\GTA6-work\T055
```
Output: headers `schema members 40: confirmed 22, unknown 18`; `30: confirmed 26, helper 1, unknown 3`; `7: confirmed 3, helper 2, unknown 2`; `4: helper 1, unknown 3`; n = 39 / 35 / 33 / 2 direct, 42 / 42 with `--inherit` (AircraftHandling 40). `fields --component PlaneParts|BendingPart|PlanePartBone` give `19: confirmed 8, helper 7, unknown 4`, `8: confirmed 4, unknown 4`, `3: confirmed 1, unknown 2`. The CSVs (FlyingHandling 35 rows, BikeHandling 39 rows) hold the per-record values quoted in §3 (`valkyrie`, `swift`, `eboost`, `bmx`, `scorcher`, `0xBAD66589`, `avarus`).

**V4: carriers by class; class-record names**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
from collections import Counter
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf')))
db=hr.HashDatabase(); db.load_standard_vocab(); db.load_cache(hr.default_cache_path(), index_64=False); nm=lambda k: db.resolve_low32(k) or pd.h32(k)
CL='BikeBase Bike bicycle MountainBike CruiserBike MotocrossBike SuperBike QuadBike Scooter Aircraft PlaneBase FighterJet VerticalFighterJet JetEnginePlane HeavyTurbopropPlane PropellerPlane LightPropellerPlane LightTurbopropPlane StuntPlane'.split()
print('class keys present', sum(1 for n in CL if cat.by_key.get(hr.joaat_lower(n))), 'of', len(CL))
def anc(r):
  out=[]; seen=set()
  while r is not None and r.key not in seen: seen.add(r.key); out.append(r.key); p=cat.by_key.get(r.parent) if r.parent else None; r=p[0] if p else None
  return out
J=hr.joaat_lower
bc=lambda r: 'bicycle' if J('bicycle') in anc(r) else 'scooter' if J('Scooter') in anc(r) else 'quad' if J('QuadBike') in anc(r) else 'motorbike'
fc=lambda r: 'drone' if 0xF073170B in anc(r) else 'heli' if 0x196DDA40 in anc(r) else 'plane' if J('PlaneBase') in anc(r) else 'other'
for sh,cl in ((0x53C1E998,bc),(0xF162038F,fc),(0x6BBB5D79,fc)):
  for inh in (False,True):
    rs=[r for r in cat.records if any(c.struct_hash==sh for c,_ in cat.components_of(r,inh))]
    print(pd.h32(sh),'inherit' if inh else 'direct',len(rs),dict(Counter(cl(r) for r in rs)),' '.join(nm(r.key) for r in rs))
print('blimp keys', [n for n in ('blimp','blimp2','blimp3') if cat.by_key.get(J(n))])
print('Aircraft tree without 0xF162038F (inherit)', [nm(r.key) for r in cat.records if J('Aircraft') in anc(r) and not any(c.struct_hash==0xF162038F for c,_ in cat.effective_components(r))])
bp=lambda r: [c for c,_ in cat.effective_components(r) if c.struct_hash==0xB4E0F8B0]
nine=[r for r in cat.records if bp(r) and struct.unpack_from('<f',cat.component_buf(bp(r)[0]),bp(r)[0].offset+0x14)[0]==9.0]
print('BasePhysics+0x14==9:', len(nine), dict(Counter(fc(r) for r in nine)), 'with 0xF162038F:', sum(any(c.struct_hash==0xF162038F for c,_ in cat.effective_components(r)) for r in nine))
"
```
Output: `class keys present 19 of 19`; BikeHandling direct 39 `{motorbike 21, scooter 4, quad 3, bicycle 11}`, inherit 42 `{22, 4, 4, 12}`; `0xF162038F` direct 33 `{heli 10, drone 1, plane 22}`, inherit 40 `{11, 4, 25}`; `0x6BBB5D79` 2 / 2 `{plane 2}` (`0x5F4991ED`, `0x7E3BAC72`); `blimp keys []`; Aircraft tree without it `['0x4538C3B2']` (= `Aircraft`); `BasePhysics+0x14==9: 15 {heli 11, drone 4} with 0xF162038F: 15`.

**V5: BikeHandling per class**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); BK=0x53C1E998; J=hr.joaat_lower
def anc(r):
  out=[]; seen=set()
  while r is not None and r.key not in seen: seen.add(r.key); out.append(r.key); p=cat.by_key.get(r.parent) if r.parent else None; r=p[0] if p else None
  return out
cls=lambda r: 'bicycle' if J('bicycle') in anc(r) else 'scooter' if J('Scooter') in anc(r) else 'quad' if J('QuadBike') in anc(r) else 'motorbike'
rows=[(cls(r),cat.component_buf(c),c.offset) for r in cat.records for c in r.components if c.struct_hash==BK]
for m in cat.pso.structs[BK].members:
  out=[]
  for k in ('motorbike','scooter','quad','bicycle'):
    v=[round(struct.unpack_from('<f',b,o+m.offset)[0],5) for c,b,o in rows if c==k]
    out.append('%s %g..%g(%d)'%(k[:4],min(v),max(v),len(set(v))))
  print('+0x%02X %s  %s'%(m.offset,pd.h32(m.name_hash),'  '.join(out)))
"
```
Output: one line per member. For `+0x74`/`+0x7C`/`+0x80`/`+0x84`/`+0x88`/`+0x8C`/`+0xA4`: one value per class (`(1)`), bicycles 50 / 7 / 22 / 5 / 0.3 / 1.35 / 0.55 vs 65 / 6 / 10 / 10 / 0 / 0 / 0.85 for the others; `+0xA0` 3 / 3 / 2 / 1.4; `fJumpForce` bicy 5.5..9.6, moto 0..0, scoo 0..8.

**V6: flying per instance**

The command prints one line per AircraftHandling / VerticalFlyingHandling instance (class, record, `Flags` bit 0, PlaneParts floats, `Tail` bone, FH `+0x08`, `+0x74`, `+0x78`, jet-blast triple and bones, submerge level, thrust, yaw), then per-class counters. It is reproduced here:
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
from collections import Counter
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); FC,VF,FH=0xF162038F,0x6BBB5D79,0x6D59C63D
db=hr.HashDatabase(); db.load_standard_vocab(); db.load_cache(hr.default_cache_path(), index_64=False); nm=lambda k: db.resolve_low32(k) or pd.h32(k)
B={hr.joaat_lower(s):s for s in ['exhaust','afterburner','engine_l','engine_r','tail']+['exhaust_%d'%i for i in range(2,17)]}
def anc(r):
  out=[]; seen=set()
  while r is not None and r.key not in seen: seen.add(r.key); out.append(r.key); p=cat.by_key.get(r.parent) if r.parent else None; r=p[0] if p else None
  return out
cls=lambda r: 'drone' if 0xF073170B in anc(r) else 'heli' if 0x196DDA40 in anc(r) else 'plane'
hl=lambda v: ','.join(B.get(int(x['hash32'],16),x['hash32']) for x in v) or '-'
G={}
for r in cat.records:
  for c in r.components:
    if c.struct_hash not in (FC,VF): continue
    b=cat.component_buf(c); o=c.offset; f=lambda a: round(struct.unpack_from('<f',b,o+a)[0],6); u=lambda a: struct.unpack_from('<I',b,o+a)[0]
    L={(lf.container_hash,lf.member.name_hash):lf for lf in hi.flatten_component(cat,c) if lf.abs_offset is not None}
    fh=0xC0 if c.struct_hash==FC else 0x20; k=('vtol' if c.struct_hash==VF else cls(r))
    extra=('flag0=%d pp=(%g,%g,%g,%g) tail=%s'%(u(0xB8)&1,f(8),f(0xC),f(0x10),f(0x14),B.get(u(0x88),hex(u(0x88)))) if c.struct_hash==FC else '6BBB+08=%g bones=%s'%(f(8),hl(L[(VF,0x8DD35023)].value)))
    print('%-5s %-12s %s %s | FH+08=%g +74=%g +78=%g blast=(%g,%g,%g) bones=%s submerge=%g thrust=%g yaw=%g'%(k,nm(r.key),pd.h32(c.struct_hash),extra,f(fh+8),f(fh+0x74),f(fh+0x78),f(fh+0x7C),f(fh+0x80),f(fh+0x84),hl(L[(FH,0x9C0D3988)].value),f(fh+0x98),f(fh),f(fh+0x10)))
    G.setdefault(k,[]).append((f(fh+0x74),f(fh+0x78),f(fh+0x98),f(fh+0x84),bool(L[(FH,0x9C0D3988)].value),(u(0xB8)&1) if c.struct_hash==FC else None, f(fh)))
for k,v in G.items(): print(k,len(v),'+74',dict(Counter(x[0] for x in v)),'+78',dict(Counter(x[1] for x in v)),'submerge',dict(Counter(x[2] for x in v)),'blastForce',dict(Counter(x[3] for x in v)),'bones nonempty',sum(x[4] for x in v),'flag0',dict(Counter(x[5] for x in v)),'thrust==0',sum(x[6]==0 for x in v))
"
```
Output (last 4 lines):
- `heli 10 +74 {0.0: 10} +78 {0.0: 10} submerge {0.9: 10} blastForce {0.2: 10} bones nonempty 0 flag0 {0: 10} thrust==0 10`
- `drone 1 … submerge {0.9: 1} … flag0 {0: 1} thrust==0 1`
- `plane 22 +74 {3.0: 22} +78 {6.0: 22} submerge {0.3: 22} blastForce {0.2: 10, 1.8: 12} bones nonempty 11 flag0 {0: 10, 1: 12} thrust==0 0`
- `vtol 2 +74 {1.0: 2} +78 {0.0: 2} submerge {0.3: 2} blastForce {0.2: 1, 1.8: 1} bones nonempty 1 flag0 {None: 2} thrust==0 0`

The per-line output gives the record lists of §3.3–§3.5 (flag0 = 1 exactly where blast force = 1.8; `LightTurbopropPlane` (`0x89701E06`) has force 1.8 and no bones). PlaneParts element counts per record (2/2/2/6/4/2/2, `duster` WingTips 4) come from `python -B tools/handling_inspect.py dump --model duster` and `--model lazer`.

**V7: vector lanes, padding, orderings**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf')))
inst=[(cat.component_buf(c),c.offset,c.struct_hash) for r in cat.records for c in r.components if c.struct_hash in (0x53C1E998,0xF162038F,0x6BBB5D79)]
fh=[(b,o+(0xC0 if s==0xF162038F else 0x20)) for b,o,s in inst if s!=0x53C1E998]
for a in (0x50,0x60):
  v=[struct.unpack_from('<4f',b,o+a) for b,o in fh]; print('FH +0x%02X w==x %d/%d x==y==z %d/%d'%(a,sum(t[3]==t[0] for t in v),len(v),sum(t[0]==t[1]==t[2] for t in v),len(v)))
z=lambda b,o,a,n: b[o+a:o+a+n]==bytes(n)
print('FH pad +0x4C', sum(z(b,o,0x4C,4) for b,o in fh), '+0x9C', sum(z(b,o,0x9C,4) for b,o in fh), 'of', len(fh))
for s,pads in ((0x53C1E998,((0,8),)),(0xF162038F,((0,8),(0xBC,4),(0x94,4))),(0x6BBB5D79,((0,8),(0xC,4)))):
  rows=[(b,o) for b,o,t in inst if t==s]
  print(hex(s), len(rows), ' '.join('+0x%02X..+%d zero %d'%(a,n,sum(z(b,o,a,n) for b,o in rows)) for a,n in pads))
rows=[(b,o) for b,o,t in inst if t==0x53C1E998]
f=lambda b,o,a: struct.unpack_from('<f',b,o+a)[0]
print('bike MinBalanceLoss<=MaxBalanceLoss', sum(f(b,o,0x88)<=f(b,o,0x8C) for b,o in rows), 'of', len(rows), '; fFullAnimAngle<=fMaxBankAngle', sum(f(b,o,0x18)<=f(b,o,0x14)+1e-6 for b,o in rows))
"
```
Output: `w==x 35/35` for both vectors (`x==y==z 11/35`); FH pads 35 / 35 of 35; every listed pad zero on 39 / 33 / 2; `MinBalanceLoss<=MaxBalanceLoss 39 of 39 ; fFullAnimAngle<=fMaxBankAngle 38`.

**V8: layouts and tests**
```
python -B tools/handling_inspect.py layouts
python -B -m unittest discover -s tests
```
Output: the 7 T055 layout files report `OK` (`bike_handling.json` 22 confirmed, `flying_handling.json` 26, `flying_container_f162038f.json` 3, `flying_container_6bbb5d79.json` 0, `flying_plane_parts.json` 8, `flying_plane_part_bone.json` 1, `flying_bending_part.json` 4), `problems 0`; `Ran 207 tests … OK`.

**V9: bone-name hashes**
```
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf')))
N='aileron_l aileron_r elevator_l elevator_r rudder rudder_2 airbrake_l airbrake_r airbrake_ll airbrake_rr airbrake_l2 airbrake_r2 flap_l flap_r flap_lm flap_rm wing_l wing_r wing_l_tip wing_r_tip wing_l_upper_tip wing_l_lower_tip wing_r_upper_tip wing_r_lower_tip tail wing_l_flex wing_r_flex engine_l engine_r exhaust afterburner'.split()+['exhaust_%d'%i for i in range(2,17)]
N+=[n.replace('_','') for n in N if n.count('_')==1 and not n.startswith(('exhaust','engine'))]+['rudder2','flaplm','flaprm','airbrakell','airbrakerr']
H={hr.joaat_lower(n):n for n in N}; vals=set()
for r in cat.records:
  for c in r.components:
    if c.struct_hash not in (0xF162038F,0x6BBB5D79): continue
    for lf in hi.flatten_component(cat,c):
      for x in (lf.value if isinstance(lf.value,list) else [lf.value]):
        h=int(x['hash32'],16) if isinstance(x,dict) and 'hash32' in x else (int(x,16) if isinstance(x,str) and x.startswith('0x') else 0)
        if h: vals.add(h)
print('distinct non-zero hash values', len(vals), 'resolved by list', sum(1 for h in vals if h in H), 'unresolved', [pd.h32(h) for h in vals if h not in H])
"
```
Output: `distinct non-zero hash values 63 resolved by list 61 unresolved ['0x5C4A5981', '0xCE453D71']`. The bone names are lower-case, so `joaat_lower` = `joaat_lit` for them.

**V10: components specific to helicopters/drones, planes, bikes** (with `--inherit`; `x/y` = carriers in the group / carriers overall)
```
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
from collections import Counter
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf')))
def anc(r):
  out=[]; seen=set()
  while r is not None and r.key not in seen: seen.add(r.key); out.append(r.key); p=cat.by_key.get(r.parent) if r.parent else None; r=p[0] if p else None
  return out
eff=lambda r: {c.struct_hash for c,_ in cat.effective_components(r)}
H=[r for r in cat.records if 0x196DDA40 in anc(r)]; D=[r for r in H if 0xF073170B in anc(r)]; P=[r for r in cat.records if hr.joaat_lower('PlaneBase') in anc(r)]
B=[r for r in cat.records if 0x53C1E998 in eff(r)]; BC=[r for r in B if hr.joaat_lower('bicycle') in anc(r)]
ALL=Counter(); [ALL.update(eff(r)) for r in cat.records]
for lab,G in (('heli+drone',H),('drone',D),('plane',P),('bike',B),('bicycle',BC)):
  cnt=Counter(); [cnt.update(eff(r)) for r in G]
  print(lab,len(G),'specific:',' '.join('%s:%d/%d'%(pd.h32(k),v,ALL[k]) for k,v in sorted(cnt.items()) if ALL[k]-v<=1 and v>1))
"
```
Output: `heli+drone 15 specific: 0x0671F6ED:15/15 0x11122ACC:15/16 0x1DE29048:15/15 0x6375C236:15/15 0x84032B5D:4/4`; `drone 4 specific: 0x84032B5D:4/4`; `plane 25 specific: 0x1E4D355C:25/25 0x6BBB5D79:2/2`; `bike 42 specific: 0x53C1E998:42/42 0xAC3E2823:12/12 0xEAE53D4D:42/43`; `bicycle 12 specific: 0xAC3E2823:12/12`.

## 5. Open questions

1. **Helicopter flight model.** Heli/drone FlyingHandling is all-zero in its force terms. Components carried by all 15 heli/drone records and no plane: `0x6375C236`, `0x1DE29048`, `0x0671F6ED` (15/15 each), `0x11122ACC` (15 of 16), drones only `0x84032B5D` (4/4); planes only `0x1E4D355C` (25/25). Bicycles only: `0xAC3E2823` (12/12) (V10). Which of these holds the rotor model is untested.
2. Names of the 18 unknown BikeHandling members, especially the bicycle-constant block `+0x70…+0x84` and `+0x94…+0xA4`.
3. FlyingHandling `+0x08`, `+0x74`, `+0x78`; the FlyingHandling member name `0xDB9DC63A` (same in both containers); `VerticalFlyingHandling +0x08` and `+0x10`; AircraftHandling `+0x98` (array of struct `0x4FFB658F`, which is missing from the schema because every array is empty).
4. `Flags` enum value `0x05B520B4` (turbine flag hypothesis); PlaneParts `+0x00…+0x0C`; `PlanePartBone +0x04/+0x08`; the three constant `BendingPart` floats.
5. Bone hashes `0x5C4A5981`, `0xCE453D71` (VTOL jet engine bones of `0x7E3BAC72`).
6. Runtime checks: hover-mode switching between the two FlyingHandling sets; whether `--inherit` matches the game (all §2 statistics are for direct records).
