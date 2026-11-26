# Vehicle handling: `WheelsHandlingData` ("DrivetrainTraction") and `DrivetrainHandlingData` ("Transmission") (`0xEDF48412`, `0x6FDD2F18`)

## 1. Overview

The modular handling PSO in `data.rpf @ 0x1C35B000` (1,097 records, see the hub
[vehicle_handling_rage9.md](vehicle_handling_rage9.md) and `tools/handling_inspect.py`)
gives each record a list of component structs. This doc maps two of them in full:

* **DrivetrainTraction** = `WheelsHandlingData` `0xEDF48412` (528 B, 100 schema members, carried directly by 336 records):
  steering, drive split, three inline differentials, brakes / ABS, traction and tyre
  parameters, a per-wheel bone map, a tyre list, and `Flags` (GTA V `HF_*` handling flags).
* **Transmission** = `DrivetrainHandlingData` `0x6FDD2F18` (248 B, 53 schema members, 278 records):
  clutch / coupling, shift timing, gearbox speed, limiters, `fGearRatios`.

**Struct names (T054, T062).** Struct name hashes in this PSO are `joaat_lit` of the class name:
`joaat_lit('WheelsHandlingData')` = `0xEDF48412`, `joaat_lit('DrivetrainHandlingData')` = `0x6FDD2F18` and
`joaat_lit('VehicleDifferentialInfo')` = `0x041D94B8` (hub [vehicle_handling_rage9.md](vehicle_handling_rage9.md) V13).
`handling_inspect.py` prints these names; the old labels `DrivetrainTraction`, `Transmission` and `Differential`
stay valid as aliases, and this doc keeps them in its prose and commands. `TyreData`, `WheelBoneSet` and
`WheelVisualBones` are descriptive labels, not struct names.

Nested structs reached from DrivetrainTraction (all mapped here):

| Struct | Size | Members | Where | Label (Hypothesis unless noted) |
|---|---|---|---|---|
| `0x041D94B8` | 24 | 8 | inline x3: `FrontDifferential` +0x6C, `RearDifferential` +0x84, `CentreDifferential` +0x9C | Differential (struct name `VehicleDifferentialInfo`, confirmed) |
| `0xCCF2259C` | 52 | 13 | elements of `WheelTyreData` (+0x1F8, atArray) | TyreData |
| `0x0000010C` | 36 | 2 | entry of the map at +0x1B8 (`Key`, `Item`) | map entry |
| `0xEC2715CD` | 32 | 8 | `Item` of each map entry | WheelBoneSet |
| `0x1158AB6C` | 48 | 10 | inline at +0x1C8 (member `0x7C2B3C5E`) | WheelVisualBones |

Headline results:

| Struct | Schema members | confirmed | hypothesis | unknown | anonymous helpers |
|---|---|---|---|---|---|
| DrivetrainTraction | 100 | 32 | 0 | 65 | 3 |
| Transmission | 53 | 22 | 3 | 25 | 3 |
| Differential | 8 | 7 | 0 | 1 | 0 |
| TyreData | 13 | 9 | 0 | 4 | 0 |
| WheelBoneSet | 8 | 5 | 0 | 3 | 0 |
| map entry `0x0000010C` | 2 | 2 (`Key`, `Item`, hash_resolver) | 0 | 0 | 0 |
| WheelVisualBones | 10 | 2 | 0 | 7 | 1 |

(Before T052: 6 and 3 confirmed. T062 dropped the refuted hypothesis name `WheelBones` for the
map at +0x1B8, so DrivetrainTraction now has 0 hypothesis and 65 unknown members.) The 3 anonymous helpers per struct are the
element / key / value descriptors of arrays and maps (member hash `0x00000100`), not data.

Key findings:

* `fDriveBias` (+0x60) is the drive split (0 RWD, 1 FWD, 0..1 AWD, -1 undriven). The
  GTA V-named `fDriveBiasFront` / `fDriveBiasRear` exist in both structs but are 0 in every
  record (**Hypothesis:** filled at load time).
* GTA V's `fTractionCurveMax/Min/Lateral`, `fInitialDriveForce`, `fInitialDriveMaxFlatVel`,
  `nInitialDriveGears`, `fClutchChangeRateScale*` do **not** hash-match any member of the
  two structs. Grip moved to per-tyre data (`TyreData.fRoadTractionPeak/Sliding`,
  `fOffRoadTractionPeak/Sliding`); top speed tracks `Transmission.fGearboxMaxSpeed`
  (Spearman +0.93 vs `topSpeed`, N 221); gear count = `len(fGearRatios) - 1` when the array
  starts with a negative reverse ratio (245 of 278 arrays; 30 two-wheeler / bicycle arrays have
  no reverse entry, 3 are empty; hub V15d).
* The flag enums use GTA V names: DrivetrainTraction `Flags` (enum `0x599AA56E`) carries
  `HF_STEER_REARWHEELS`, `HF_STEER_ALL_WHEELS`, `HF_NO_HANDBRAKE`, ...; Transmission `Flags`
  (enum `0xEAC85FA2`) has `HF_CVT`, `HF_NO_REVERSE`. `nEngineCouplingType` (enum
  `0x49A24172`) = `Fixed` / `FrictionClutch` / `DualClutch` / `TorqueConverter`.

## 2. Layout

All offsets are from the start of the struct named in each table heading. Values: `N` =
number of values (one per record carrying the struct; per element / map entry for nested
structs), min / max / median / distinct over all of them, from
`handling_inspect.py fields --component <X>` (direct components, no `--inherit`). Status:
`confirmed` = `joaat_lit(name)` equals the schema member hash **and** the hit passed the
checks of §4.1; `hypothesis` = named by behaviour or a hash match that may be chance;
`unknown` = no name. Confidence: the probe tier that found the name (`d2` = depth 2,
`d3` = depth 3, `any-prefix d2`; see §4.1), plus what backs it up (`family` = several related
names on neighbouring members, `pair`, `neighbour`, `values` = the stored values fit the name).
Members whose value never changes in this PSO are marked "0 everywhere" / "constant": their
name may be right, but the data cannot back it up.

#### DrivetrainTraction `0xEDF48412` (528 B, 100 members) - direct members

| Offset | Type | Hash | Name | Status | N | Min | Max | Median | Distinct | Confidence | Behaviour / evidence |
|---|---|---|---|---|---|---|---|---|---|---|---|
| +0x8 | FLOAT | 0xD9CD734B | fSteeringLock | confirmed | 336 | 0 | 1 | 0.695 | 92 | confirmed (T051) | steering lock; 0 on base CAR, 0.4 RHINO, 0.89 sanchez; radians-like |
| +0xC | FLOAT | 0x2E65EB26 | fSteeringLockInv | confirmed | 336 | 0 | 0 | 0 | 1 | confirmed (d3, neighbour) | 0 everywhere: **Hypothesis:** runtime 1/fSteeringLock |
| +0x10 | FLOAT | 0xACE520B0 | - | unknown | 336 | 30 | 30 | 30 | 1 | unknown | constant 30 |
| +0x14 | FLOAT | 0x42A57295 | fSteeringWheelTurnMult | confirmed | 336 | 0.15 | 1 | 0.65 | 38 | confirmed (d3 family) | steering-wheel turn multiplier: 0.85 supercars, 0.65 muscle, 0.34 coach, 0.22 packer |
| +0x18 | FLOAT | 0xB5AE0094 | fSteeringWheelReturnMult | confirmed | 336 | -1 | 1 | 0.6 | 39 | confirmed (d3 family) | = +0x14 except aircraft (-1) |
| +0x1C | FLOAT | 0x9D79DCCE | - | unknown | 336 | 0.25 | 0.8 | 0.35 | 4 | unknown (low) | 0.35 cars, 0.8 two-wheelers/aircraft, 0.25 buses |
| +0x20 | FLOAT | 0x5E1E1AD9 | - | unknown | 336 | -1 | 0.8 | 0.8 | 4 | unknown (low) | 0.8 cars, -1 two-wheelers/aircraft, 0.25 buses |
| +0x24 | FLOAT | 0x2D12B2A9 | fMaxSteeringWheelAngle | confirmed | 336 | 135 | 360 | 135 | 2 | confirmed (d3 family) | 135 four-wheelers, 360 bikes/aircraft (**Hypothesis:** degrees) |
| +0x28 | FLOAT | 0xB7D4F948 | - | unknown | 336 | 135 | 180 | 135 | 2 | unknown (medium) | 135 / 180 on the same 65 records as +0x24 = 360: **Hypothesis:** second steering-wheel angle limit |
| +0x2C | FLOAT | 0x638462AE | - | unknown | 336 | 0 | 1 | 1 | 4 | unknown (low) | 1; 0.1/0.08/0 on APC, Forklift, marshall |
| +0x30 | FLOAT | 0xD1E587F0 | - | unknown | 336 | -1 | 0.48 | 0.34 | 39 | unknown (low) | 0.195-0.48; -1 on 27 aircraft/train/wheelchair |
| +0x34 | FLOAT | 0x4931249C | - | unknown | 336 | -1 | 0 | 0 | 2 | unknown (low) | differs only on the 37 aircraft/bicycle/train/wheelchair records (+0x38: 6 motocross bikes): group default |
| +0x38 | FLOAT | 0x5FFF140C | - | unknown | 336 | 0.6 | 1 | 1 | 2 | unknown (low) | differs only on the 37 aircraft/bicycle/train/wheelchair records (+0x38: 6 motocross bikes): group default |
| +0x3C | FLOAT | 0xA33C557C | - | unknown | 336 | 0 | 1 | 1 | 2 | unknown (low) | differs only on the 37 aircraft/bicycle/train/wheelchair records (+0x38: 6 motocross bikes): group default |
| +0x40 | FLOAT | 0xFC27BEEA | - | unknown | 336 | 0 | 1 | 1 | 2 | unknown (low) | differs only on the 37 aircraft/bicycle/train/wheelchair records (+0x38: 6 motocross bikes): group default |
| +0x44 | FLOAT | 0xE5E8C090 | - | unknown | 336 | 1 | 20 | 1 | 2 | unknown (low) | differs only on the 37 aircraft/bicycle/train/wheelchair records (+0x38: 6 motocross bikes): group default |
| +0x48 | FLOAT | 0x5E5479A9 | - | unknown | 336 | 30 | 80 | 80 | 2 | unknown (low) | differs only on the 37 aircraft/bicycle/train/wheelchair records (+0x38: 6 motocross bikes): group default |
| +0x4C | FLOAT | 0xC9E13880 | - | unknown | 336 | 0.1 | 0.2 | 0.2 | 2 | unknown (low) | differs only on the 37 aircraft/bicycle/train/wheelchair records (+0x38: 6 motocross bikes): group default |
| +0x50 | FLOAT | 0x03957DD4 | - | unknown | 336 | 0.85 | 0.85 | 0.85 | 1 | unknown | constant 0.85 |
| +0x54 | FLOAT | 0x32456443 | - | unknown | 336 | 0.025 | 0.0435 | 0.025 | 2 | unknown (low) | 0.0435 on 28 motorbikes/quads, else 0.025 |
| +0x58 | FLOAT | 0x34FF3900 | - | unknown | 336 | 0.1 | 0.1 | 0.1 | 1 | unknown | constant 0.1 |
| +0x5C | FLOAT | 0xB30F6E26 | - | unknown | 336 | 0.005 | 0.005 | 0.005 | 1 | unknown | constant 0.005 |
| +0x60 | FLOAT | 0xBD115D49 | fDriveBias | confirmed | 336 | -1 | 1 | 0 | 22 | confirmed (d2) | front drive share: 0 RWD (192), 1 FWD (16), 0<x<1 AWD, -1 undriven (39 trailers/train) |
| +0x64 | FLOAT | 0xE2971AA2 | fDriveBiasFront | confirmed | 336 | 0 | 0 | 0 | 1 | confirmed (T051) | 0 everywhere: **Hypothesis:** runtime-derived from fDriveBias |
| +0x68 | FLOAT | 0xB6E58AD2 | fDriveBiasRear | confirmed | 336 | 0 | 0 | 0 | 1 | confirmed (d3, pair) | 0 everywhere: **Hypothesis:** runtime-derived |
| +0xB4 | FLOAT | 0xE490391B | fBrakeForce | confirmed | 336 | 0 | 5 | 0.385 | 93 | confirmed (T051) | brake force; Spearman +0.67 vs fBrakesRating (N 243) |
| +0xB8 | FLOAT | 0x14552442 | fBrakeBias | confirmed | 336 | 0 | 1 | 0.54 | 84 | confirmed (d2) | front brake share 0.42-0.65 (GTA V fBrakeBiasFront range); 0.05 bmx |
| +0xBC | FLOAT | 0x74354AD0 | - | unknown | 336 | 0 | 0.62 | 0 | 3 | unknown | non-zero only on AMBULANCE2 (0.62), Pulsebike (0.51) |
| +0xC0 | FLOAT | 0x833D631F | - | unknown | 336 | 0.2 | 0.4 | 0.2 | 2 | unknown | 0.2; 0.4 on one record |
| +0xC4 | FLOAT | 0x1FF038EC | - | unknown | 336 | 0.8 | 0.9 | 0.9 | 2 | unknown | 0.9; 0.8 on one record |
| +0xC8 | FLOAT | 0x12420318 | - | unknown | 336 | 0 | 90.5 | 0 | 3 | unknown | non-zero only on AMBULANCE2 / Pulsebike (50, 90.5) |
| +0xCC | FLOAT | 0x4317F291 | fHandBrakeForce | confirmed | 336 | 0 | 1.95 | 0.38 | 70 | confirmed (T051) | handbrake force |
| +0xD0 | FLOAT | 0xC3355261 | fHandBrakeGripMult | confirmed | 336 | -1 | 1 | -1 | 4 | confirmed (d3, neighbour) | -1 (unset) on 294 records; 0.95 motorbikes |
| +0xD4 | FLOAT | 0x0FBFADFE | fBrakeSteerAssist | confirmed | 336 | 0 | 1 | 0 | 2 | confirmed (d3, medium) | 1 only on 8 road superbikes |
| +0xD8 | FLOAT | 0x6C3F0DC8 | fABSStrengthScale | confirmed | 336 | 0 | 1.5 | 0.45 | 52 | confirmed (d3, neighbour) | ABS strength 0..1.5 (0 coach/bmx, 1 emerus) |
| +0xDC | FLOAT | 0x2C3D3AE9 | fABSBias | confirmed | 336 | 0 | 0.9 | 0.5 | 24 | confirmed (d2) | ~0.5 |
| +0xE0 | FLOAT | 0x124DF1D8 | - | unknown | 336 | 0.035 | 0.3 | 0.13 | 8 | unknown (low) | 0.13 cars, 0.3 bikes, 0.08 aircraft/trailers, 0.035 RHINO |
| +0xE4 | FLOAT | 0x34D93951 | - | unknown | 336 | 0.025 | 0.15 | 0.1 | 9 | unknown (low) | moves with +0xE0 (0.1 / 0.14 / 0.08 / 0.025) |
| +0xE8 | FLOAT | 0x903B3CFB | - | unknown | 336 | 1 | 4 | 1 | 3 | unknown (low) | 1 cars, 2 two-wheelers, 4 aircraft/trailers |
| +0xEC | FLOAT | 0xCA4B5B08 | - | unknown | 336 | 3 | 15 | 3 | 3 | unknown (low) | 3 / 4 / 15, same groups as +0xE8 |
| +0xF0 | FLOAT | 0xE1790DA6 | - | unknown | 336 | 5 | 25 | 9 | 4 | unknown (low) | 9; 25 aircraft/trailers; 17 RHINO |
| +0xF4 | FLOAT | 0xA2DA0875 | - | unknown | 336 | 0.15 | 10 | 10 | 2 | unknown (low) | 10; 0.15 on 25 aircraft/trailers |
| +0xF8 | FLOAT | 0x4EDBE517 | - | unknown | 336 | 0 | 0.01 | 0.01 | 2 | unknown | 0.01 (one record 0) |
| +0xFC | BOOL | 0x80BF2500 | bLinkBikeBrakes | confirmed | 336 | 0 | 1 | 0 | 2 | confirmed (d3, values) | true only on the 9 bicycles |
| +0x100 | FLOAT | 0x26689441 | fTractionBias | confirmed | 336 | 0.33 | 0.8 | 0.4885 | 112 | confirmed (d2) | ~0.5 (0.33-0.8), like GTA V fTractionBiasFront |
| +0x104 | FLOAT | 0x73555CA1 | fMinimumTyreLoad | confirmed | 336 | 0 | 1 | 0 | 11 | confirmed (d3, medium) | non-zero (0.8-1) only on two-wheelers and 3 jets |
| +0x108 | FLOAT | 0xC2D58F77 | fLowSpeedTractionLossMult | confirmed | 336 | 0 | 3 | 0.74 | 80 | confirmed (T051) | 0 .. 3; Spearman +0.49 vs fBrakesRating |
| +0x10C | FLOAT | 0xB5B7E078 | - | unknown | 336 | 1 | 8 | 5 | 3 | unknown (low) | 5 cars, 8 motorbikes, 1 aircraft/bicycles |
| +0x110 | FLOAT | 0x149D9A09 | - | unknown | 336 | 1 | 1 | 1 | 1 | unknown | constant 1 |
| +0x114 | FLOAT | 0x241B25DE | - | unknown | 336 | 0 | 1 | 0 | 9 | unknown (medium) | 0..1 (0 x222, 0.5 x72, 1 x29); sample: 1 on FWD Blista2, 0.5 on AWD tempesta/sandkingxt/Sultan but also on RWD packer: **Hypothesis:** front-axle share of some drive-side effect |
| +0x118 | FLOAT | 0x2FCD2E01 | - | unknown | 336 | 0.8 | 5 | 0.8 | 2 | unknown (low) | 0.8; 5 on the 37-record aircraft/bicycle group |
| +0x11C | FLOAT | 0x77010666 | - | unknown | 336 | 0.9 | 5 | 3.5 | 3 | unknown (low) | 3.5; 5 on that group; 0.9 on 25 motorbikes |
| +0x120 | FLOAT | 0xC351B5A2 | - | unknown | 336 | 0 | 0.16 | 0.13 | 8 | unknown (low) | 0.13 typical (0-0.16) |
| +0x124 | FLOAT | 0xC7C2731A | - | unknown | 336 | 0 | 0.7 | 0.7 | 13 | unknown (low) | 0.7 typical (0-0.7); Spearman +0.49 vs fSpeedRating |
| +0x128 | FLOAT | 0x3329F87C | - | unknown | 336 | 0 | 2.75 | 0 | 2 | unknown (low) | 2.75 on the 38 two-wheelers, else 0 |
| +0x12C | FLOAT | 0x0DDA8933 | - | unknown | 336 | 0 | 1 | 0 | 2 | unknown (low) | 1 on 55 aircraft/motorbikes/quads |
| +0x130 | FLOAT | 0x145E2104 | - | unknown | 336 | 1 | 1 | 1 | 1 | unknown | constant 1 |
| +0x134 | FLOAT | 0x2591DFCA | fTyreHeatRateScale | confirmed | 336 | 0.1 | 1 | 1 | 2 | confirmed (d3, medium) | 0.1 on the 9 bicycles, else 1 |
| +0x138 | FLOAT | 0xEE8C16A8 | - | unknown | 336 | 1 | 3 | 1 | 2 | unknown (low) | 3 on the 9 bicycles, else 1: **Hypothesis:** tyre cooling-rate scale (pairs with +0x134) |
| +0x13C | FLOAT | 0x1F3C880C | - | unknown | 336 | 0.5 | 0.75 | 0.5 | 2 | unknown (low) | group A of 5 (0.5, 0.38, 0.3, 0.3, 70); near-constant: **Hypothesis:** front tyre thermal/wear model (70 = optimum temperature?) |
| +0x140 | FLOAT | 0xC63799A3 | - | unknown | 336 | 0.1 | 0.38 | 0.38 | 2 | unknown (low) | group A of 5 (0.5, 0.38, 0.3, 0.3, 70); near-constant: **Hypothesis:** front tyre thermal/wear model (70 = optimum temperature?) |
| +0x144 | FLOAT | 0x4D6E4419 | - | unknown | 336 | 0.3 | 0.3 | 0.3 | 1 | unknown (low) | group A of 5 (0.5, 0.38, 0.3, 0.3, 70); near-constant: **Hypothesis:** front tyre thermal/wear model (70 = optimum temperature?) |
| +0x148 | FLOAT | 0x8F50878D | - | unknown | 336 | 0.3 | 0.75 | 0.3 | 2 | unknown (low) | group A of 5 (0.5, 0.38, 0.3, 0.3, 70); near-constant: **Hypothesis:** front tyre thermal/wear model (70 = optimum temperature?) |
| +0x14C | FLOAT | 0x6E0946E9 | - | unknown | 336 | 70 | 70 | 70 | 1 | unknown (low) | group A of 5 (0.5, 0.38, 0.3, 0.3, 70); near-constant: **Hypothesis:** front tyre thermal/wear model (70 = optimum temperature?) |
| +0x150 | FLOAT | 0x6DE4E3B7 | - | unknown | 336 | 0.55 | 0.75 | 0.55 | 2 | unknown (low) | group B of 5 (0.55, 0.38, 0.3, 0.3, 70): rear counterpart of group A (**Hypothesis**) |
| +0x154 | FLOAT | 0xAAC9C80C | - | unknown | 336 | 0.1 | 0.38 | 0.38 | 2 | unknown (low) | group B of 5 (0.55, 0.38, 0.3, 0.3, 70): rear counterpart of group A (**Hypothesis**) |
| +0x158 | FLOAT | 0x9B535B36 | - | unknown | 336 | 0.3 | 0.3 | 0.3 | 1 | unknown (low) | group B of 5 (0.55, 0.38, 0.3, 0.3, 70): rear counterpart of group A (**Hypothesis**) |
| +0x15C | FLOAT | 0xEC183DBA | - | unknown | 336 | 0.3 | 0.75 | 0.3 | 2 | unknown (low) | group B of 5 (0.55, 0.38, 0.3, 0.3, 70): rear counterpart of group A (**Hypothesis**) |
| +0x160 | FLOAT | 0x436F4D17 | - | unknown | 336 | 70 | 70 | 70 | 1 | unknown (low) | group B of 5 (0.55, 0.38, 0.3, 0.3, 70): rear counterpart of group A (**Hypothesis**) |
| +0x164 | FLOAT | 0x6425A0D0 | - | unknown | 336 | 0.75 | 1 | 1 | 3 | unknown (low) | 1; 0.85 / 0.75 on two-wheelers |
| +0x168 | FLOAT | 0x1AB65C3F | - | unknown | 336 | 3 | 3 | 3 | 1 | unknown | constant 3 |
| +0x16C | FLOAT | 0x1C0A9083 | - | unknown | 336 | 1 | 1 | 1 | 1 | unknown | constant 1 |
| +0x170 | FLOAT | 0xB82A844A | - | unknown | 336 | 1 | 1 | 1 | 1 | unknown | constant 1 |
| +0x174 | FLOAT | 0x30E38559 | - | unknown | 336 | 1 | 2 | 2 | 2 | unknown (low) | 2 on four-wheelers, 1 on trailers/bikes/aircraft (count-like) |
| +0x178 | FLOAT | 0x7C3A14E9 | fWheelieTorqueScale | confirmed | 336 | 0.0188 | 4.5 | 4.5 | 3 | confirmed (d3, medium) | 4.5; 0.11 quads, 0.0188 marshall/Swamp + 2 |
| +0x17C | FLOAT | 0x541F1506 | - | unknown | 336 | 1.58 | 11 | 7.2 | 4 | unknown (low) | 7.2; moves with +0x178 (1.58 / 11 / 4.4): wheelie-related **Hypothesis** |
| +0x180 | FLOAT | 0x35BAEA56 | - | unknown | 336 | 0 | 0.25 | 0.25 | 2 | unknown (low) | 0.25; 0 on two-wheelers/wheelchair |
| +0x184 | FLOAT | 0x287EDB26 | - | unknown | 336 | 0.07 | 0.1 | 0.07 | 2 | unknown (low) | 0.07; 0.1 on the same records as +0x180 = 0 |
| +0x188 | FLOAT | 0x39A50FE0 | fWheelMass | confirmed | 336 | 3 | 440 | 22 | 27 | confirmed (d2) | wheel mass 3..440 (cars 15-30, marshall 440) |
| +0x18C | FLOAT | 0xB57DF2B9 | fWheelOffset | confirmed | 336 | 0 | 0 | 0 | 1 | confirmed (d2) | 0 everywhere |
| +0x190 | FLOAT | 0xE7906BF3 | fRearToeBase | confirmed | 336 | 0 | 0 | 0 | 1 | confirmed (d3, medium) | 0 everywhere |
| +0x194 | FLOAT | 0x8BC7E62F | fRearToeScale | confirmed | 336 | 0 | 0 | 0 | 1 | confirmed (d3, medium) | 0 everywhere |
| +0x198 | FLOAT | 0x496902D0 | - | unknown | 336 | 0 | 0 | 0 | 1 | unknown | 0 everywhere (between the toe fields) |
| +0x19C | FLOAT | 0x1AE80313 | fFrontToe | confirmed | 336 | 0 | 0 | 0 | 1 | confirmed (d2) | 0 everywhere |
| +0x1A0 | FLOAT | 0xE542508B | fRearToe | confirmed | 336 | 0 | 0.001 | 0.001 | 2 | confirmed (d2) | 0.001 on four-wheelers, 0 otherwise |
| +0x1A4 | FLOAT | 0x730669F6 | - | unknown | 336 | 1 | 1 | 1 | 1 | unknown | constant 1 |
| +0x1A8 | FLOAT | 0x969FAF0D | - | unknown | 336 | 1 | 1 | 1 | 1 | unknown | constant 1 |
| +0x1AC | FLOAT | 0x12CAEFFA | - | unknown | 336 | 1 | 1 | 1 | 1 | unknown | constant 1 |
| +0x1B0 | BOOL | 0xBBA0D1A5 | - | unknown | 336 | 0 | 0 | 0 | 1 | unknown | always false |
| +0x1B4 | FLOAT | 0x2FDFE818 | - | unknown | 336 | -11.3526 | 0 | 0 | 3 | unknown | 0; -11.35 duster, -9.86 mallard (planes) |
| +0x1B8 | MAP_ATFLATHASHMAP | 0x3355ED14 | - | unknown | 2 | - | - | - | 1 | unknown (T052's `WheelBones` refuted: `joaat_lit('WheelBones')` = `0xBF39765B`) | atFlatHashMap wheel bone -> WheelBoneSet (2-10 entries; empty on 2 records); the same member hash is the wheel -> suspension-bone map at `SuspensionHandlingData +0x18` |
| +0x1F8 | ARRAY_ATARRAY | 0xBC174DC7 | WheelTyreData | confirmed | 44 | - | - | - | 1 | confirmed (d3, values) | atArray of TyreData (empty on 44 records) |
| +0x208 | BITSET32 | 0x4B621302 | Flags | confirmed | 336 | - | - | - | 25 | confirmed (resolver) | BITSET32, enum 0x599AA56E (HF_* names, §3.6) |
| +0x6C | STRUCT -> 0x041D94B8 | 0xE43AEF0E | FrontDifferential | confirmed | - | - | - | - | - | see sub-struct | inline struct |
| +0x84 | STRUCT -> 0x041D94B8 | 0x93F0D90A | RearDifferential | confirmed | - | - | - | - | - | see sub-struct | inline struct |
| +0x9C | STRUCT -> 0x041D94B8 | 0xDD53A106 | CentreDifferential | confirmed | - | - | - | - | - | see sub-struct | inline struct |
| +0x1C8 | STRUCT -> 0x1158AB6C | 0x7C2B3C5E | - | unknown | - | - | - | - | - | see sub-struct | inline struct |

#### Differential `0x041D94B8` (24 B) x3

Per instance: N / min / max / distinct over the 336 DrivetrainTraction records.

| Offset | Type | Hash | Name | Status | Front (+0x6C) | Rear (+0x84) | Centre (+0x9C) | Confidence | Behaviour / evidence |
|---|---|---|---|---|---|---|---|---|---|
| +0x0 | FLOAT | 0x8A8BBB97 | fPreloadStrength | confirmed | 336 / 0 / 0.2 / 2 | 336 / 0 / 0.2 / 3 | 336 / 0 / 0.1 / 2 | confirmed (d2) | 0.2 on 5 front / 3 rear, 0.1 on 1 rear+1 centre instance |
| +0x4 | FLOAT | 0x0688BAF8 | fRampStrength | confirmed | 336 / 0 / 0.75 / 8 | 336 / 0 / 0.7 / 9 | 336 / 0 / 0 / 1 | confirmed (d2) | LSD ramp: 0.36 typical rear, 0.7 AWD |
| +0x8 | FLOAT | 0x42B73DB6 | fMaxRampStrength | confirmed | 336 / 0 / 1 / 8 | 336 / 0 / 1 / 7 | 336 / 0 / 0 / 1 | confirmed (d3 family) | equals fRampStrength except 4 front instances |
| +0xC | FLOAT | 0xE30880C6 | fAccelerationRamp | confirmed | 336 / 0 / 1 / 2 | 336 / 0 / 1 / 2 | 336 / 0 / 0 / 1 | confirmed (d2) | 0/1 switch |
| +0x10 | FLOAT | 0xDCABF5C1 | fDecelerationRamp | confirmed | 336 / 0 / 0 / 1 | 336 / 0 / 0 / 1 | 336 / 0 / 0 / 1 | confirmed (d3, pair) | 0 everywhere |
| +0x14 | BOOL | 0xD430CAE1 | bForceLocked | confirmed | 336 / 0 / 0 / 1 | 336 / 0 / 1 / 2 | 336 / 0 / 1 / 2 | confirmed (d2) | rear: 14 trucks/buses, centre: 88 AWD |
| +0x15 | BOOL | 0xD8F49A37 | bAllowLocking | confirmed | 336 / 0 / 0 / 1 | 336 / 0 / 0 / 1 | 336 / 0 / 0 / 1 | confirmed (d2) | always false |
| +0x16 | BOOL | 0xD97E9159 | - | unknown | 336 / 0 / 0 / 1 | 336 / 0 / 0 / 1 | 336 / 0 / 0 / 1 | unknown | always false |

#### TyreData `0xCCF2259C` (52 B) - elements of WheelTyreData (+0x1F8), 486 elements

| Offset | Type | Hash | Name | Status | N | Min | Max | Median | Distinct | Confidence | Behaviour / evidence |
|---|---|---|---|---|---|---|---|---|---|---|---|
| +0x0 | ATFINALHASHSTRING | 0x48E2ED21 | TyreName | confirmed | 486 | - | - | - | 23 | confirmed (d2, values) | 23 tyre names (AverageA x222, AverageC, Track1A/B/C, AllTerrain*, PlaneTyre, SuperBike, ...) |
| +0x4 | BITSET32 | 0x9534DE4A | Axles | confirmed | 486 | - | - | - | 3 | confirmed (d2) | bits FrontAxle 194, RearAxle 194, AllAxles 98 |
| +0x8 | FLOAT | 0xA183F24F | TyrePressure | confirmed | 486 | 30 | 30 | 30 | 1 | confirmed (any-prefix d2) | 30 in every element (psi-like) |
| +0xC | FLOAT | 0x32588BAB | - | unknown | 486 | -0.01 | -0.01 | -0.01 | 1 | unknown | -0.01 in every element (unset marker?) |
| +0x10 | FLOAT | 0x451794D9 | - | unknown | 486 | -0.01 | -0.01 | -0.01 | 1 | unknown | -0.01 in every element (unset marker?) |
| +0x14 | FLOAT | 0x27A83E8F | - | unknown | 486 | -0.01 | -0.01 | -0.01 | 1 | unknown | -0.01 in every element (unset marker?) |
| +0x18 | FLOAT | 0xF31C71EB | - | unknown | 486 | -0.01 | -0.01 | -0.01 | 1 | unknown | -0.01 in every element (unset marker?) |
| +0x1C | FLOAT | 0x5F013C8A | fTractionPeak | confirmed | 486 | 0 | 1.62 | 0 | 2 | confirmed (d2) | 0 except 1.62 on a few elements |
| +0x20 | FLOAT | 0xE48A2CE8 | fTractionSliding | confirmed | 486 | 0 | 1.62 | 0 | 2 | confirmed (d2) | 0 except 1.62 on a few elements |
| +0x24 | FLOAT | 0xEEC0C4FA | fRoadTractionPeak | confirmed | 486 | 0 | 3.2 | 1.61 | 119 | confirmed (d3 family) | road peak grip 0..3.2; Spearman +0.79 vs fHandlingRating |
| +0x28 | FLOAT | 0x7CE64D35 | fRoadTractionSliding | confirmed | 486 | 0 | 3.4 | 1.3575 | 106 | confirmed (d3 family) | road sliding grip 0..3.4 (below peak for most tyres) |
| +0x2C | FLOAT | 0xEFDCB96A | fOffRoadTractionPeak | confirmed | 486 | 0 | 2.1 | 0 | 31 | confirmed (d3 family) | 0 except off-road tyres (up to 2.1) |
| +0x30 | FLOAT | 0x1608DD0E | fOffRoadTractionSliding | confirmed | 486 | 0 | 2.1 | 0 | 29 | confirmed (d3 family) | 0 except off-road tyres |

#### WheelBoneSet `0xEC2715CD` (32 B) - values of the map at +0x1B8 (`0x3355ED14`), 2,883 entries

| Offset | Type | Hash | Name | Status | N | Min | Max | Median | Distinct | Confidence | Behaviour / evidence |
|---|---|---|---|---|---|---|---|---|---|---|---|
| +0x0 | ATHASHSTRING32 | 0xF9710FAC | SteeringBone | confirmed | 2883 | - | - | - | 10 | confirmed (d2, values) | steering bone; handlebars on bikes; 0 on 2189 unsteered wheels |
| +0x4 | ATHASHSTRING32 | 0xE6DC5D20 | CamberBone | confirmed | 2883 | - | - | - | 11 | confirmed (d2, values) | camber_<wheel> |
| +0x8 | ATHASHSTRING32 | 0x9A02940D | HubBone | confirmed | 2883 | - | - | - | 11 | confirmed (d2, values) | hub_<wheel> |
| +0xC | ATHASHSTRING32 | 0x0D32747C | BrakeDiscBone | confirmed | 2883 | - | - | - | 13 | confirmed (d3, values) | brakedisc_<wheel> |
| +0x10 | ATHASHSTRING32 | 0xF9C20B90 | - | unknown | 2883 | - | - | - | 11 | unknown | per-wheel bone hash, not resolved |
| +0x14 | ATHASHSTRING32 | 0x2282262C | - | unknown | 2883 | - | - | - | 11 | unknown | per-wheel bone hash, not resolved |
| +0x18 | FLOAT | 0xB45435B7 | fSteerAngleScale | confirmed | 2883 | 1 | 1 | 1 | 1 | confirmed (d2) | 1 in every entry |
| +0x1C | BOOL | 0x240AF930 | - | unknown | 2883 | 0 | 0 | 0 | 1 | unknown | always false |

#### WheelVisualBones `0x1158AB6C` (48 B) - inline at +0x1C8 (member `0x7C2B3C5E`)

| Offset | Type | Hash | Name | Status | N | Min | Max | Median | Distinct | Confidence | Behaviour / evidence |
|---|---|---|---|---|---|---|---|---|---|---|---|
| +0x0 | ARRAY_ATVECTOR | 0x7D52F71A | - | unknown | 336 | - | - | - | 2 | unknown | atVector of 5 hashes (same list on 334 records) |
| +0x10 | ATHASHSTRING32 | 0xC3FCA99D | - | unknown | 336 | - | - | - | 2 | unknown | one hash, same on 334 records, 0 on 2 |
| +0x14 | ATHASHSTRING32 | 0xDBB07D19 | - | unknown | 336 | - | - | - | 2 | unknown | one hash, same on 334 records, 0 on 2 |
| +0x18 | ATHASHSTRING32 | 0x32EDED91 | RimOffsetBone | confirmed | 336 | - | - | - | 2 | confirmed (d3, medium) | hash not resolved |
| +0x1C | ATHASHSTRING32 | 0xD50C19AA | - | unknown | 336 | - | - | - | 2 | unknown | one hash, same on 334 records, 0 on 2 |
| +0x20 | ATHASHSTRING32 | 0xDF466FBA | - | unknown | 336 | - | - | - | 2 | unknown | one hash, same on 334 records, 0 on 2 |
| +0x24 | ATHASHSTRING32 | 0xCD208B89 | - | unknown | 336 | - | - | - | 2 | unknown | one hash, same on 334 records, 0 on 2 |
| +0x28 | ATHASHSTRING32 | 0x5DE87E41 | - | unknown | 336 | - | - | - | 2 | unknown | one hash, same on 334 records, 0 on 2 |
| +0x2C | ATHASHSTRING32 | 0xB3FB8AD1 | WidthControlBone | confirmed | 336 | - | - | - | 2 | confirmed (d3, medium) | hash not resolved |

#### Transmission `0x6FDD2F18` (248 B, 53 members)

| Offset | Type | Hash | Name | Status | N | Min | Max | Median | Distinct | Confidence | Behaviour / evidence |
|---|---|---|---|---|---|---|---|---|---|---|---|
| +0x8 | FLOAT | 0x151369AA | fDrivetrainInputInertia | confirmed | 278 | 0 | 0 | 0 | 1 | confirmed (d3 pair) | 0 everywhere (**Hypothesis:** runtime-derived) |
| +0xC | FLOAT | 0x4DE6B6A5 | fDrivetrainOutputInertia | confirmed | 278 | 0 | 0 | 0 | 1 | confirmed (d3 pair) | 0 everywhere |
| +0x10 | ENUM32 | 0x44FEBC76 | nEngineCouplingType | confirmed | 278 | 0 | 1 | 1 | 2 | confirmed (d3, enum values) | enum 0x49A24172: Fixed (5: RHINO, BULLDOZER, crane, digger, 0x04044647), FrictionClutch (273) |
| +0x14 | FLOAT | 0x6F4437AB | fFrictionClutchSlipStrength | confirmed | 278 | 0.55 | 2.2 | 0.9 | 25 | confirmed (d3 family) | 0.55-2.2 (0.9 typical); stick > slip in every record |
| +0x18 | FLOAT | 0x50FEE6C4 | fFrictionClutchStickStrength | confirmed | 278 | 1 | 5 | 3.5 | 28 | confirmed (d3 family) | 1-5 (3.5 typical) |
| +0x1C | FLOAT | 0x91EB9D8B | - | unknown | 278 | 0 | 0.05 | 0 | 3 | unknown | 0 except 0.05 / 0.001 on 2 records |
| +0x20 | FLOAT | 0x837AB9C8 | - | unknown | 278 | 0 | 0.226 | 0 | 16 | unknown (low) | 0 on 225, up to 0.226 on 53 (trucks, motorbikes, boats) |
| +0x24 | FLOAT | 0xCDB4D0B9 | fClutchSpeedSlow | confirmed | 278 | 0.5 | 100 | 1.45 | 43 | confirmed (d3 pair) | 0.5-100; Spearman -0.51 vs accelZeroSixty |
| +0x28 | FLOAT | 0x0D90486E | fClutchSpeedFast | confirmed | 278 | 0.95 | 100 | 2 | 49 | confirmed (d3 pair) | >= slow in every sampled record; Spearman -0.56 vs accelZeroSixty |
| +0x2C | FLOAT | 0x90B105F5 | fClutchDelay | confirmed | 278 | 0 | 0.25 | 0 | 7 | confirmed (d2) | 0; 0.2 on 29 boats/bicycles |
| +0x30 | FLOAT | 0xDA10417C | - | unknown | 278 | 1 | 3 | 1.7 | 3 | unknown (low) | 1.7; 3 on 33 boats/bicycles/wheelchair |
| +0x34 | FLOAT | 0x3E403B3C | - | unknown | 278 | 0.3 | 0.6 | 0.35 | 4 | unknown (low) | 0.35; 0.3 on 31 boats/bicycles |
| +0x38 | FLOAT | 0x33C2204F | fClutchSlipRatioMax | confirmed | 278 | 0.75 | 0.99 | 0.75 | 3 | confirmed (d3, medium) | 0.75; 0.9 / 0.99 on 11 |
| +0x3C | FLOAT | 0x116E4545 | - | unknown | 278 | 0.098 | 0.95 | 0.605 | 31 | unknown | 0.098-0.95, 31 distinct, no rating correlation (|rho| < 0.04) |
| +0x40 | FLOAT | 0x94F73490 | fAbsAxleVelocityThreshold | hypothesis | 278 | 0 | 0.9 | 0.45 | 10 | hypothesis (hash match, low) | name hash-matches fAbsAxleVelocityThreshold (single deep hit); 0 on 30 boats/bicycles/wheelchair |
| +0x44 | FLOAT | 0xA09AA589 | - | unknown | 278 | 0 | 0 | 0 | 1 | unknown | constant 0 |
| +0x48 | FLOAT | 0xF4825837 | - | unknown | 278 | 1.2 | 1.2 | 1.2 | 1 | unknown | constant 1.2 |
| +0x4C | FLOAT | 0xE3474432 | fDownShiftGearBias | hypothesis | 278 | -1 | 0 | 0 | 2 | hypothesis (hash match, low) | name hash-matches fDownShiftGearBias (single deep hit); -1 on the same 30 records |
| +0x50 | FLOAT | 0x630D3AB6 | - | unknown | 278 | 0.17 | 0.25 | 0.17 | 2 | unknown (low) | 0.17; 0.25 on 31 boats/bicycles |
| +0x54 | FLOAT | 0xCD3A36A5 | - | unknown | 278 | 0.24 | 0.7 | 0.5065 | 84 | unknown (medium) | 0.24-0.7, 84 distinct; Spearman +0.49 vs fBrakesRating, +0.43 vs fAccelerationRating: **Hypothesis:** drive/clutch torque scale |
| +0x58 | FLOAT | 0x45B3E19E | - | unknown | 278 | 0.33 | 0.5 | 0.33 | 2 | unknown (low) | 0.33; 0.5 on 31 boats/bicycles |
| +0x5C | FLOAT | 0x138D6563 | - | unknown | 278 | 0.805 | 0.975 | 0.905 | 35 | unknown (medium) | 0.805-0.975, 35 distinct: **Hypothesis:** drivetrain efficiency |
| +0x60 | FLOAT | 0x50A21068 | - | unknown | 278 | 0.9 | 0.9 | 0.9 | 1 | unknown | constant 0.9 |
| +0x64 | FLOAT | 0xF3882348 | - | unknown | 278 | 0 | 0 | 0 | 1 | unknown | constant 0 |
| +0x68 | FLOAT | 0xE04CCCD3 | - | unknown | 278 | 0.01 | 0.01 | 0.01 | 1 | unknown | constant 0.01 |
| +0x6C | FLOAT | 0x8714A694 | - | unknown | 278 | 0.8 | 0.8 | 0.8 | 1 | unknown | constant 0.8 |
| +0x70 | FLOAT | 0x81F82D80 | - | unknown | 278 | 0.95 | 0.95 | 0.95 | 1 | unknown | constant 0.95 (deep-search hit fTransmissionSteps0 rejected as chance) |
| +0x74 | FLOAT | 0x97489747 | - | unknown | 278 | 1.75 | 1.75 | 1.75 | 1 | unknown | constant 1.75 |
| +0x78 | FLOAT | 0x7DA8B4B1 | - | unknown | 278 | 1.2 | 1.375 | 1.375 | 2 | unknown (low) | 1.375; 1.2 on 31 boats/bicycles |
| +0x7C | FLOAT | 0x5C8717D7 | - | unknown | 278 | 0.75 | 1 | 1 | 2 | unknown (low) | 1; 0.75 on 31 boats/bicycles |
| +0x80 | FLOAT | 0xDFFF1519 | fShiftDelay | confirmed | 278 | 0 | 0.45 | 0 | 2 | confirmed (d2) | 0 except 0.45 on one record |
| +0x84 | FLOAT | 0x70AC2122 | fUpShiftDelay | confirmed | 278 | 0 | 0.6 | 0.2475 | 61 | confirmed (d3 pair) | 0-0.6; Spearman +0.60 vs accelZeroSixty |
| +0x88 | FLOAT | 0x2247B8D5 | fDownShiftDelay | confirmed | 278 | 0 | 0.65 | 0.05 | 28 | confirmed (d3 pair) | 0-0.65; Spearman +0.57 vs accelZeroSixty |
| +0x8C | FLOAT | 0x9562EE7A | - | unknown | 278 | 0.2 | 0.2 | 0.2 | 1 | unknown | constant 0.2 |
| +0x90 | FLOAT | 0xEFAB750C | - | unknown | 278 | 0.15 | 1.75 | 1.75 | 2 | unknown (low) | 1.75; 0.15 on 31 boats/bicycles |
| +0x94 | FLOAT | 0x6641AB8B | - | unknown | 278 | 0 | 0.35 | 0.35 | 2 | unknown | 0.35; 0 on one record |
| +0x98 | FLOAT | 0x3AEF1384 | fOffThrottleTransmission | hypothesis | 278 | 0 | 1 | 1 | 2 | hypothesis (hash match, medium) | name hash-matches fOffThrottleTransmission; 0 only on 4 bicycles (freewheel) |
| +0x9C | FLOAT | 0xB52D7A76 | fGearboxMaxSpeed | confirmed | 278 | 4.2 | 133 | 59.5 | 180 | confirmed (d2) | m/s-like (Banshee 74.35, emerus 89.6, coach 41.9); Spearman +0.93 vs topSpeed (N 221) |
| +0xA0 | FLOAT | 0x5C9AB192 | fReverseThrottleMult | confirmed | 278 | 0.35 | 1 | 0.9 | 12 | confirmed (d3) | 0.35-1 |
| +0xA4 | FLOAT | 0x156E7A10 | fSpeedLimiter | confirmed | 278 | -1 | -1 | -1 | 1 | confirmed (d2) | -1 everywhere (limiter off) |
| +0xA8 | FLOAT | 0x589D4EDB | fReverseSpeedLimiter | confirmed | 278 | -1 | -1 | -1 | 1 | confirmed (d3) | -1 everywhere |
| +0xAC | FLOAT | 0xE2971AA2 | fDriveBiasFront | confirmed | 278 | 0 | 0 | 0 | 1 | confirmed (T051) | 0 everywhere |
| +0xB0 | FLOAT | 0xB6E58AD2 | fDriveBiasRear | confirmed | 278 | 0 | 0 | 0 | 1 | confirmed (d3 pair) | 0 everywhere |
| +0xB4 | BOOL | 0x72AC9598 | - | unknown | 278 | 0 | 0 | 0 | 1 | unknown | always false |
| +0xB5 | BOOL | 0xF9CE2EE8 | bElectric | confirmed | 278 | 0 | 1 | 0 | 2 | confirmed (d2, values) | true on 8 electric vehicles (Caddy, caddy2, mobilityscooter, neon, Raiden, vivanite, eboost, 0x42BD8F69) |
| +0xB8 | ARRAY_ATARRAY | 0x15ADD5EF | fGearRatios | confirmed | 278 | - | - | - | 214 | confirmed (T051) | [reverse, 1st..top] on 245 records; forward-only (no negative entry) on 30 two-wheeler / bicycle / wheelchair records; empty on 3; 0-17 entries (hub V15d) |
| +0xC8 | ARRAY_ATARRAY | 0x3FE74A32 | - | unknown | 278 | - | - | - | 3 | unknown (medium) | atArray<float> of 12 (1,1,1,1,1.05..1.25) on 248, empty on 30: **Hypothesis:** per-gear scale table |
| +0xD8 | FLOAT | 0xD752DF18 | fFinalDriveRatio | confirmed | 278 | -1 | -1 | -1 | 1 | confirmed (d3) | -1 everywhere (**Hypothesis:** derived from fGearRatios) |
| +0xE0 | ARRAY_ATARRAY | 0xF00A4AA7 | - | unknown | 278 | - | - | - | 3 | unknown | atArray<S32> [0,1,3,5,7,9,10]-like on 3 records (0x755FCFFE, mb210, rubble) |
| +0xF0 | BITSET32 | 0x4B621302 | Flags | confirmed | 278 | - | - | - | 4 | confirmed (resolver) | BITSET32, enum 0xEAC85FA2 (§3.6) |

Map at DrivetrainTraction +0x1B8 (`0x3355ED14`, `MAP_ATFLATHASHMAP`): key = wheel bone
name (`Key` = `wheel_lf`, `wheel_rf`, `wheel_lr`, `wheel_rr`, `wheel_lm1`, `wheel_rm1`,
`wheel_lm2`, `wheel_rm2`, ... as `joaat` of the bone name), value = `Item` (WheelBoneSet).
`handling_inspect.py` now flattens such maps like arrays (leaf label `0x3355ED14[i].Item.<member>`).

## 3. Field semantics

### 3.1 Vehicle sample

Fourteen deliberately different records (supercar, AWD supercar, sports, muscle x2,
off-roader, bus, truck, AWD saloon, FWD hatch, electric golf cart, tank, motocross bike,
bicycle). Values from `export-csv --component DrivetrainTraction` / `--component Transmission`
(direct components; `-` = record has no own Transmission component: bmx inherits it from
`bicycle`). `DT.` = DrivetrainTraction, `TR.` = Transmission; `N vals` = array length.

| field | emerus | tempesta | Banshee | Dominator | Buccaneer | sandkingxt | coach | packer | Sultan | Blista2 | Caddy | RHINO | sanchez | bmx |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| DT.fDriveBias | 0 | 0.2 | 0 | 0 | 0 | 0.33 | 0 | 0 | 0.24 | 1 | 0 | 0.5 | 0 | 0 |
| DT.FrontDifferential.fRampStrength | 0 | 0.7 | 0 | 0 | 0 | 0.7 | 0 | 0 | 0.7 | 0.75 | 0 | 0 | 0 | 0 |
| DT.FrontDifferential.fAccelerationRamp | 0 | 1 | 0 | 0 | 0 | 1 | 1 | 1 | 1 | 1 | 0 | 0 | 0 | 0 |
| DT.RearDifferential.fRampStrength | 0.36 | 0.7 | 0.36 | 0.36 | 0.36 | 0.7 | 0 | 0 | 0.7 | 0 | 0.36 | 0 | 0 | 0 |
| DT.RearDifferential.fAccelerationRamp | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 |
| DT.RearDifferential.bForceLocked | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| DT.CentreDifferential.bForceLocked | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| DT.fSteeringLock | 0.665 | 0.6775 | 0.735 | 0.73 | 0.744 | 0.7 | 0.695 | 0.695 | 0.76 | 0.6975 | 0.6 | 0.4 | 0.89 | 0.735 |
| DT.fSteeringWheelTurnMult | 0.85 | 0.75 | 0.75 | 0.66 | 0.65 | 0.5 | 0.34 | 0.22 | 0.85 | 0.85 | 0.4 | 1 | 0.7 | 0.62 |
| DT.fMaxSteeringWheelAngle | 135 | 135 | 135 | 135 | 135 | 135 | 135 | 135 | 135 | 135 | 135 | 135 | 360 | 360 |
| DT.fBrakeForce | 0.55 | 0.525 | 0.45 | 0.415 | 0.335 | 0.4 | 0.23 | 0.21 | 0.44 | 0.355 | 0.345 | 0.22 | 0.94 | 5 |
| DT.fBrakeBias | 0.63 | 0.62 | 0.58 | 0.594 | 0.615 | 0.565 | 0.47 | 0.6 | 0.625 | 0.61 | 0.488 | 0.5 | 0.42 | 0.05 |
| DT.fHandBrakeForce | 0.46 | 0.585 | 0.5 | 0.33 | 0.33 | 0.38 | 0.5 | 0.35 | 0.44 | 0.37 | 0.6 | 0 | 1.2 | 0.6 |
| DT.fABSStrengthScale | 1 | 0.8 | 0.4 | 0.95 | 0.1 | 0.65 | 0 | 0.15 | 0.68 | 0.45 | 0.4 | 1 | 0.22 | 0 |
| DT.fTractionBias | 0.4655 | 0.4945 | 0.5 | 0.498 | 0.503 | 0.467 | 0.465 | 0.44 | 0.503 | 0.498 | 0.457 | 0.5 | 0.481 | 0.433 |
| DT.fLowSpeedTractionLossMult | 0.7 | 1.5 | 0.7 | 0.88 | 0.88 | 1.88 | 0.4 | 0.3 | 1.55 | 0.2 | 0.75 | 0 | 0.75 | 0 |
| DT.fWheelMass | 16 | 19 | 19 | 19 | 22 | 28 | 30 | 30 | 16 | 16 | 8 | 20 | 10 | 30 |
| DT.0xB5B7E078 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 8 | 1 |
| DT.0xE1790DA6 | 9 | 9 | 9 | 9 | 9 | 9 | 9 | 9 | 9 | 9 | 9 | 17 | 9 | 9 |
| TR.nEngineCouplingType | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 0 | 1 | - |
| TR.fFrictionClutchSlipStrength | 0.95 | 0.95 | 0.9 | 0.85 | 0.9 | 0.9 | 0.85 | 0.98 | 0.95 | 0.85 | 0.9 | 0.9 | 0.9 | - |
| TR.fFrictionClutchStickStrength | 4 | 3.3 | 3.5 | 3 | 4 | 3.8 | 3.1 | 3.3 | 3.5 | 3.75 | 3.5 | 5 | 3.5 | - |
| TR.fClutchSpeedSlow | 2.8 | 2.8 | 1.8 | 1.6 | 1.15 | 1.9 | 1.45 | 1.75 | 1.3 | 1.4 | 3 | 1.8 | 1.9 | - |
| TR.fClutchSpeedFast | 2.8 | 2.8 | 2.8 | 2.5 | 1.75 | 2.4 | 1.45 | 1.75 | 1.9 | 1.9 | 3 | 1.8 | 1.9 | - |
| TR.fUpShiftDelay | 0.15 | 0.16 | 0.4 | 0.445 | 0.425 | 0.245 | 0.54 | 0.55 | 0.35 | 0.5 | 0.2 | 0.2 | 0.12 | - |
| TR.fDownShiftDelay | 0.03 | 0.023 | 0.065 | 0.08 | 0.075 | 0.07 | 0.05 | 0.08 | 0.06 | 0.075 | 0.05 | 0.05 | 0.03 | - |
| TR.fGearboxMaxSpeed | 89.6 | 76.3 | 74.35 | 67.2 | 57 | 59.5 | 41.9 | 44.5 | 57 | 59.6 | 20 | 16.7 | 49.2 | - |
| TR.0xCD3A36A5 | 0.575 | 0.56 | 0.56 | 0.53 | 0.46 | 0.6 | 0.512 | 0.48 | 0.555 | 0.52 | 0.5 | 0.54 | 0.6 | - |
| TR.0x138D6563 | 0.93 | 0.925 | 0.9 | 0.905 | 0.89 | 0.92 | 0.805 | 0.85 | 0.94 | 0.9 | 0.88 | 0.82 | 0.916 | - |
| TR.fGearRatios | 8 vals | 8 vals | 7 vals | 6 vals | 4 vals | 7 vals | 7 vals | 7 vals | 6 vals | 6 vals | 2 vals | 2 vals | 6 vals | - |
| TR.bElectric | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | - |

### 3.2 Drive layout and differentials

* `fDriveBias` (+0x60): 0 x192, -1 x39, 0.5 x30, 1 x16, then AWD values 0.1-0.7
  (`stats --hist`). Records with -1 are trailers, the train and other undriven records.
* The three Differential instances follow the drive layout in the sample: FWD Blista2 has
  ramp values only on the front instance, the RWD cars only on the rear, the AWD records
  (tempesta, sandkingxt, Sultan) on both. `fRampStrength` 0.36 is the common rear value in
  the sample, 0.7 the AWD value. `fMaxRampStrength` equals `fRampStrength` in every sample
  record.
* `bForceLocked` is set on the rear differential of 14 heavy trucks / buses (coach, packer,
  hauler, phantom3, tiptruck, ...) and on the centre differential of 88 records (all AWD in
  the sample). `bAllowLocking` and `fDecelerationRamp` are false / 0 in every record.
* **Hypothesis:** `fAccelerationRamp` is an on/off switch for the ramp (LSD) action under
  power; it is 1 on 126 front and 218 rear instances. It is not a pure "axle driven" flag:
  coach and packer (RWD) have it set on the front instance.

### 3.3 Brakes, ABS, steering

* `fBrakeForce` in the sample 0.21 (packer) .. 0.94 (sanchez), 5 on bmx; `fBrakeBias` 0.42-0.65 on motor
  vehicles, i.e. the range of GTA V `fBrakeBiasFront`. `fHandBrakeGripMult` is -1 (unset) on
  294 records.
* `fABSStrengthScale` varies widely (0 coach, 0.1 Buccaneer, 1 emerus) and correlates with
  `topSpeed` (+0.41) more than with `fBrakesRating` (+0.20).
* Steering: `fSteeringLock` (radians-like, 0.4 RHINO .. 0.89 sanchez);
  `fSteeringWheelTurnMult` / `fSteeringWheelReturnMult` fall with vehicle size (0.85 emerus,
  0.65 Buccaneer, 0.34 coach, 0.22 packer); `fMaxSteeringWheelAngle` 135 on 271 records, 360
  on 65 (two-wheelers and aircraft, e.g. sanchez, bmx, buzzard; `stats --top 65`). **Hypothesis:** these drive the visual steering wheel /
  input response, not the road-wheel angle.
* `bLinkBikeBrakes` is true only on the 9 bicycles; `fBrakeSteerAssist` is 1 only on 8 road
  superbikes.

### 3.4 Tyres and traction

* `WheelTyreData` (+0x1F8) holds 0-n TyreData elements: `TyreName` (23 compound names, e.g.
  `AverageA` x222, `Track1A` on Banshee), `Axles` (bitset: `FrontAxle` 194, `RearAxle` 194,
  `AllAxles` 98), `TyrePressure` (30 everywhere) and peak / sliding grip for road and
  off-road. `fRoadTractionPeak` correlates with `fHandlingRating` (+0.79, N 239, first
  element per record); this pair is the closest equivalent of GTA V
  `fTractionCurveMax` / `fTractionCurveMin`. **Hypothesis:** lateral grip
  (GTA V `fTractionCurveLateral`) lives elsewhere (other components) or is derived.
* `fTractionBias` ~0.5 (GTA V `fTractionBiasFront` range); `fLowSpeedTractionLossMult` 0-3.
* Two-wheeler specifics: `fMinimumTyreLoad` non-zero on 32 records (two-wheelers and 3 jets);
  `fTyreHeatRateScale` 0.1 only on the 9 bicycles, which also have +0x138 = 3.

### 3.5 Transmission

* `nEngineCouplingType`: `FrictionClutch` on 273 records, `Fixed` on 5 tracked / heavy
  machines (RHINO, BULLDOZER, crane, digger, `0x04044647`). `DualClutch` and
  `TorqueConverter` exist in the enum but no record uses them.
* Clutch: `fFrictionClutchStickStrength` > `fFrictionClutchSlipStrength` (static vs kinetic
  friction) in every sample record; `fClutchSpeedFast` >= `fClutchSpeedSlow` in every sample
  record.
* Shift timing: `fUpShiftDelay` (0.12 sanchez .. 0.55 packer) and `fDownShiftDelay` correlate
  with `accelZeroSixty` (+0.60 and +0.57, N 221): longer shifts, slower 0-60.
* `fGearboxMaxSpeed` is m/s-like (emerus 89.6 = 323 km/h; coach 41.9) and is the top-speed
  driver (Spearman +0.94 vs `fSpeedRating`, +0.93 vs `topSpeed`). With `--inherit` it
  drops to +0.84 vs `topSpeed` (N 236); **Hypothesis:** the 15 extra records take parent
  values (the base CAR record has 100) that do not fit them.
* `fSpeedLimiter`, `fReverseSpeedLimiter`, `fFinalDriveRatio` are -1 everywhere (off /
  derived). `bElectric` is true on 8 electric vehicles.
* Behaviour groups: several unknown Transmission members differ only on boats / bicycles /
  the wheelchair (e.g. +0x50 = 0.25 on 31 such records, `stats --top 31`): **Hypothesis:**
  defaults for vehicles without a road gearbox.

### 3.6 Flags

Per-bit counts from `bits` (bit = enum value index; names from the layouts' `enums`
sections, all hash-checked by `layouts`):

| Bitset | Bit | Name | Records |
|---|---|---|---|
| DrivetrainTraction.Flags (`0x599AA56E`) | 5 | HF_STEER_REARWHEELS | 4 (Forklift, duster, ...) |
| | 7 | HF_STEER_ALL_WHEELS | 5 (APC, ...) |
| | 8 | HF_STEER_NO_WHEELS | 6 (0x04044647, TRAIN, BULLDOZER, crane, ...) |
| | 9 | HF_NO_HANDBRAKE | 14 |
| | 11 | HF_EXT_WHEEL_BOUNDS_COL | 1 (TRAIN) |
| | 13 | HF_FREEWHEEL_NO_GAS | 26 (aircraft) |
| | 24 / 26 | unknown | 271 / 247 |
| | 0, 1, 3, 4, 17, 18, 19, 25, 27, 29 | unknown | 12, 6, 23, 6, 30, 17, 31, 4, 4, 2 |
| Transmission.Flags (`0xEAC85FA2`) | 0 | unknown | 4 (bicycles) |
| | 6 | unknown | 174 |
| | 7 | unknown | 5 (tracked / heavy machines) |
| TyreData.Axles (`0xFF757183`) | 0 / 2 / 3 | FrontAxle / RearAxle / AllAxles | 194 / 194 / 98 |

`HF_HANDBRAKE_REARWHEELSTEER` (6), `HF_ALT_EXT_WHEEL_BOUNDS_SHRINK` (12), `HF_CVT` and
`HF_NO_REVERSE` name enum values that no record sets. The GTA VI bit order differs from
GTA V (e.g. `HF_NO_HANDBRAKE` is bit 9 here, 0x10 = bit 4 in GTA V).

### 3.7 Ratings / performance correlation

`common.rpf` has 252 entries in the ratings / performance XMLs; 248 join a handling record
(`joaat_lower(name)` == record key). Spearman rho / N, direct components (no `--inherit`):

| Field | fSpeedRating | fAccelerationRating | fBrakesRating | fHandlingRating | topSpeed | accelZeroSixty | brakingSixtyZero |
|---|---|---|---|---|---|---|---|
| Transmission.fGearboxMaxSpeed | +0.940/222 | +0.886/222 | +0.820/222 | +0.869/222 | +0.933/221 | -0.331/221 | -0.323/221 |
| TyreData.fRoadTractionPeak ([0]) | +0.689/239 | +0.702/239 | +0.752/239 | +0.794/239 | +0.632/238 | -0.421/238 | -0.389/238 |
| TyreData.fRoadTractionSliding ([0]) | +0.617/239 | +0.636/239 | +0.690/239 | +0.720/239 | +0.559/238 | -0.420/238 | -0.396/238 |
| DrivetrainTraction.fBrakeForce | +0.534/243 | +0.612/243 | +0.667/243 | +0.628/243 | +0.514/242 | -0.375/242 | -0.323/242 |
| Transmission.fClutchSpeedFast | +0.429/222 | +0.464/222 | +0.487/222 | +0.439/222 | +0.437/221 | -0.556/221 | -0.567/221 |
| Transmission.fUpShiftDelay | -0.351/222 | -0.509/222 | -0.536/222 | -0.488/222 | -0.351/221 | +0.597/221 | +0.615/221 |
| Transmission.fDownShiftDelay | -0.191/222 | -0.333/222 | -0.368/222 | -0.313/222 | -0.189/221 | +0.566/221 | +0.578/221 |
| Transmission +0x54 (unknown) | +0.317/222 | +0.428/222 | +0.485/222 | +0.442/222 | +0.308/221 | -0.098/221 | -0.127/221 |
| DrivetrainTraction.fSteeringWheelTurnMult | +0.441/243 | +0.484/243 | +0.365/243 | +0.430/243 | +0.448/242 | -0.147/242 | -0.143/242 |
| DrivetrainTraction.fLowSpeedTractionLossMult | +0.414/243 | +0.337/243 | +0.488/243 | +0.415/243 | +0.248/242 | +0.020/242 | +0.169/242 |
| DrivetrainTraction.fSteeringLock | +0.391/243 | +0.329/243 | +0.395/243 | +0.388/243 | +0.275/242 | -0.137/242 | -0.072/242 |
| DrivetrainTraction.fABSStrengthScale | +0.172/243 | +0.315/243 | +0.201/243 | +0.159/243 | +0.411/242 | -0.247/242 | -0.385/242 |
| DrivetrainTraction.fDriveBias | +0.162/243 | +0.020/243 | +0.190/243 | +0.162/243 | -0.066/242 | +0.056/242 | +0.166/242 |
| BasePhysics.fMass | -0.264/248 | -0.326/248 | -0.256/248 | -0.320/248 | -0.198/247 | +0.298/247 | +0.255/247 |

The four ratings are strongly inter-correlated, so a field that tracks one tracks all
(e.g. `fBrakeForce` is highest vs `fBrakesRating`, but only by a small margin). With
`--inherit` N rises to 237-248; the DrivetrainTraction rho values move by < 0.1, the
Transmission ones more (`fGearboxMaxSpeed` above; `fClutchSpeedFast` vs `fSpeedRating`
+0.429 -> +0.184; `fUpShiftDelay` vs `fAccelerationRating` -0.509 -> -0.245). `correlate --component X` gives the same table for
every varying member; several unknown DrivetrainTraction members show |rho| ~0.5 only because
they differ on the aircraft / bicycle group (a group effect, not a tuning signal).

## 4. Method and verification

### 4.1 Names by hash (`probe`)

`handling_inspect.py probe` tries `prefix + word_1 + ... + word_k` against every member hash
of the chosen components (and every struct nested in them) with `joaat_lit`. joaat is
invertible, so the last word is matched backwards from the hash (meet-in-the-middle), which
keeps depth 3 at ~3 M forward states. Prefixes depend on the PSO type (`f` float, `b`/"" bool,
`n`/`i`/`u` int, `e`/`n` enum, ...; `--any-prefix` tries all). Vocabulary: the built-in word
list (`PROBE_WORDS`), CamelCase tokens of confirmed layout names, and
`tools/handling_layouts/probe_words_drivetrain.txt` (compound tokens such as `SteeringWheel`,
`FrictionClutch`, `DownShift`; note these were added after deeper searches suggested them, so
for names that use them the depth-2/any-prefix tier is not independent evidence; they are
counted as d3 names). Whole GTA V names (`STANDARD_RAGE_VOCAB`) and GTA V flag names
(`PROBE_FLAG_NAMES`) are tried as-is.

Every run prints `expected chance 32-bit hits` = sum over targets of the candidates allowed
for that target / 2^32. `--decoys N` re-runs the identical search against N random hashes
to show what chance hits look like:

| Run (all with `--component DrivetrainTraction --component 0x6FDD2F18 --include-named`) | Targets | Expected chance | Hit hashes | Decoy run: targets / hit hashes |
|---|---|---|---|---|
| default (depth 2) | 184 | 0.018 | 37 | 175 / 0 |
| `--depth 2 --any-prefix --words probe_words_drivetrain.txt` | 184 | 0.187 | 46 | 175 / 0 |
| `--depth 3 --enum-values --words probe_words_drivetrain.txt` | 231 | 14.1 | 101 | 222 / 21 |

Depth-2 hits are accepted as they are. At depth 3 about 14 of the 101 are expected to be
chance, and decoy hits can look plausible (`fHandBrakeEffectHard`, `fBlendKickdownScaler`),
so a depth-3 hit is only accepted when the values or neighbours back it up (a family of
related names on adjacent members, a name that matches the stored values, or a name that
pairs with a depth-2 name). Rejected as chance: `fTransmissionSteps0` (+0x70, constant),
`SoundEFluid` (WheelVisualBones +0x10), the enum-value hits `LandingUpshiftSoft`,
`TerrainBrakingLocked`, `TurboTotalWidth`, and the second names on 7 already-named hashes
(`BrakesSmoothingAlign`, `DisabledTravelGravity`, `fCouplingStepsDownforce`,
`fCountersteerPreloadAll`, `fWeaponTransRain`, `hCountersteerGrainingStiffness`,
`sDampingDirtDeformation`). Kept as **hypothesis** with the matching name in the layout:
`fAbsAxleVelocityThreshold` (+0x40), `fDownShiftGearBias` (+0x4C), `fOffThrottleTransmission`
(+0x98) — single deep hits whose values only weakly support them. Depth 4 (`--core`) is not
used: its expected chance count is above 80.

### 4.2 Commands

Run from the repo root (game at `D:\Games\GTA6` or `--game-dir` / `GTA6_DIR`).

```
# schema / layouts (0 problems; the 6 T052 layouts are checked against the schema incl. enum names)
python tools/handling_inspect.py layouts
python tools/handling_inspect.py components            # 336 / 278 carrier counts; nested struct types 120
# per-member tables (section 2) and member status counts (section 1)
python tools/handling_inspect.py fields --component DrivetrainTraction   # "schema members 100: confirmed 32, helper 3, unknown 65" (T062 dropped WheelBones)
python tools/handling_inspect.py fields --component Transmission         # "schema members 53: confirmed 22, helper 3, hypothesis 3, unknown 25"
python tools/handling_inspect.py fields --component Differential
python tools/handling_inspect.py fields --component TyreData
python tools/handling_inspect.py fields --component WheelBoneSet
python tools/handling_inspect.py fields --component WheelVisualBones
python tools/handling_inspect.py fields --component 0x0000010C
# probe tiers (section 4.1); add --decoys 175 (or 222 for the depth-3 run) for the calibration column
python tools/handling_inspect.py probe --component DrivetrainTraction --component 0x6FDD2F18 --include-named
python tools/handling_inspect.py probe --component DrivetrainTraction --component 0x6FDD2F18 --include-named --depth 2 --any-prefix --words tools/handling_layouts/probe_words_drivetrain.txt
python tools/handling_inspect.py probe --component DrivetrainTraction --component 0x6FDD2F18 --include-named --depth 3 --enum-values --words tools/handling_layouts/probe_words_drivetrain.txt
# flags (section 3.6)
python tools/handling_inspect.py bits --field DrivetrainTraction.Flags
python tools/handling_inspect.py bits --field Transmission.Flags
python tools/handling_inspect.py bits --field TyreData.Axles
# value distributions quoted in sections 2-3 (examples; any member works)
python tools/handling_inspect.py stats --field DrivetrainTraction.fDriveBias --hist 12
python tools/handling_inspect.py stats --field DrivetrainTraction.RearDifferential.bForceLocked --hist 2 --top 14
python tools/handling_inspect.py stats --field DrivetrainTraction.CentreDifferential.bForceLocked --hist 2
python tools/handling_inspect.py stats --field DrivetrainTraction.FrontDifferential.fAccelerationRamp --hist 2
python tools/handling_inspect.py stats --field DrivetrainTraction.RearDifferential.fAccelerationRamp --hist 2
python tools/handling_inspect.py stats --field Transmission.nEngineCouplingType --hist 3 --top 5
python tools/handling_inspect.py stats --field Transmission.bElectric --hist 2 --top 8
python tools/handling_inspect.py stats --field DrivetrainTraction.bLinkBikeBrakes --hist 2 --top 9
python tools/handling_inspect.py stats --field DrivetrainTraction.fBrakeSteerAssist --hist 2 --top 8
python tools/handling_inspect.py stats --field DrivetrainTraction.fTyreHeatRateScale --hist 2 --top 9
python tools/handling_inspect.py stats --field DrivetrainTraction.fHandBrakeGripMult --hist 4
python tools/handling_inspect.py stats --field DrivetrainTraction.fMaxSteeringWheelAngle --hist 2
python tools/handling_inspect.py stats --field DrivetrainTraction.fMaxSteeringWheelAngle --hist 2 --top 65
python tools/handling_inspect.py stats --field DrivetrainTraction.fMinimumTyreLoad --hist 5 --top 32
python tools/handling_inspect.py stats --field DrivetrainTraction.+0x114 --hist 5
python tools/handling_inspect.py stats --field DrivetrainTraction.+0x138 --hist 2 --top 9
python tools/handling_inspect.py stats --field DrivetrainTraction.+0x44 --hist 2 --top 37
python tools/handling_inspect.py stats --field DrivetrainTraction.+0x10C --hist 3 --top 25
python tools/handling_inspect.py stats --field DrivetrainTraction.+0x128 --hist 2 --top 38
python tools/handling_inspect.py stats --field DrivetrainTraction.+0xBC --top 2
python tools/handling_inspect.py stats --field DrivetrainTraction.+0x1B4 --top 2
python tools/handling_inspect.py stats --field DrivetrainTraction.fWheelieTorqueScale --top 7
python tools/handling_inspect.py stats --field Transmission.fOffThrottleTransmission --hist 2 --top 4
python tools/handling_inspect.py stats --field Transmission.+0x50 --hist 2 --top 31
# bone / tyre names behind the hash values (compare with `dump --model Banshee` output)
python -c "import sys; sys.path.insert(0,'tools'); import hash_resolver as h; [print(hex(h.joaat_lower(n)), n) for n in 'wheel_lf wheel_rf wheel_lr wheel_rr wheel_lm1 wheel_rm1 wheel_lm2 wheel_rm2 camber_lf hub_lf brakedisc_lf handlebars AverageA AverageC Track1A Track1B AllTerrain2C PlaneTyre SuperBike'.split()]"
# sample table (section 3.1) and drive-layout cross-checks
python tools/handling_inspect.py export-csv --component DrivetrainTraction --out D:\GTA6-work\T052
python tools/handling_inspect.py export-csv --component Transmission --out D:\GTA6-work\T052
# correlations (section 3.7); add --inherit for the inherited variant
python tools/handling_inspect.py correlate --field Transmission.fGearboxMaxSpeed --field TyreData.fRoadTractionPeak --field TyreData.fRoadTractionSliding --field DrivetrainTraction.fBrakeForce --field Transmission.fClutchSpeedFast --field Transmission.fUpShiftDelay --field Transmission.fDownShiftDelay --field Transmission.+0x54 --field DrivetrainTraction.fSteeringWheelTurnMult --field DrivetrainTraction.fLowSpeedTractionLossMult --field DrivetrainTraction.fSteeringLock --field DrivetrainTraction.fABSStrengthScale --field DrivetrainTraction.fDriveBias --field BasePhysics.fMass
python tools/handling_inspect.py correlate --component DrivetrainTraction
python tools/handling_inspect.py correlate --component Transmission
# offline tests
python -B -m unittest discover -s tests
```

Output summary (2026-11-25): `layouts` problems 0; carriers 336 / 278; member status as in
§1; probe tiers as in §4.1; `correlate`: "common.rpf entries 252; joined ... 248".

## 5. Open questions

* 65 DrivetrainTraction and 25 Transmission members are still unnamed (including the map at +0x1B8). Most are constant or
  only move between vehicle groups (aircraft / bicycles / boats / two-wheelers), so values
  alone cannot name them. The exe's handling parser descriptors (T060) may give defaults /
  ranges that narrow them down.
* The two 5-float groups at DrivetrainTraction +0x13C and +0x150 (0.5/0.55, 0.38, 0.3, 0.3, 70)
  look like front / rear tyre thermal or wear models (**Hypothesis**).
* GTA V traction-curve lateral, drive force and inertia names were not found here; check
  EngineFluids `0x88D3A1A3` and BasePhysics (T053) with the same `probe` setup.
* WheelVisualBones hash values and WheelBoneSet +0x10 / +0x14 bone hashes do not resolve
  yet (try more bone names from the vehicle skeletons).
* Flags bits 24 and 26 (set on most cars) and Transmission bit 6 have no name. Their enum
  value hashes are listed by `bits`.
* Whether `--inherit` (parent component override) matches the game is still a
  **Hypothesis** (T051); all numbers here use direct components unless noted.
* `TyreData` correlations use the first element per record; vehicles with separate front /
  rear tyres have a second element.
