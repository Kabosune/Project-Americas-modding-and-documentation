# Vehicle Handling: `ChassisHandlingData` ("BasePhysics") component (`0xB4E0F8B0`, 208 B)

## 1. Overview

`BasePhysics` is one of the modular components in the vehicle handling PSO (`data.rpf @ 0x1C35B000`). That PSO is read by [`tools/handling_inspect.py`](../tools/handling_inspect.py), and its container format is described in [vehicle_shatter_and_tuning.md §4](vehicle_shatter_and_tuning.md). The component holds the rigid-body data of a handling record:

- mass and drag;
- the centre-of-mass offset and inertia multiplier;
- five per-axis damping vectors;
- an 8-bit flags bitset;
- a block of ground-clearance values and the speed thresholds between them.

At runtime the component is read at the same offsets as in the PSO, with the vtable at `+0x00` ([vehicle_runtime_handling.md](vehicle_runtime_handling.md)).

**Struct name (T054, T062).** `joaat_lit('ChassisHandlingData')` = `0xB4E0F8B0`, so the tool now labels the component `ChassisHandlingData`. The old label `BasePhysics` is kept as an alias: every `--field BasePhysics.…` / `--component BasePhysics` command still works, and this doc keeps "BasePhysics" in its prose. Likewise `BikeHandling` = `BikeHandlingData` (`0x53C1E998`) and the flying component `0xF162038F` = `FlyingHandlingData` (old label `AircraftHandling`).

- Schema: 208 B, 24 members (V1). **388** records carry it directly, and **623** carry it with `--inherit` (V3). Parent-chain override is a **Hypothesis**, see `handling_inspect.py`.
- Member names are `joaat_lit` (case-sensitive) hashes. **14 of 24** members now have a name that hash-matches (V2). That includes 7 members not named before T053:
  - the damping vectors `LinearC`, `LinearV`, `AngularC`, `AngularV`, `AngularV2`;
  - `CentreOfMassOffset` and `InertiaMultiplier` (the GTA V `vec…` names *without* the `vec` prefix);
  - the four `…GroundClearance…` floats.
- The 10 other members are unnamed. Their value ranges are below.
- The Flags enum `0xC102E9B4` has 8 values. 4 of them hash-match GTA V-style `HF_` handling-flag names (V2).

Naming convention seen here: scalar floats keep the GTA V `f` prefix (`fMass`, `fSlowSpeedGroundClearance`), while the vector members carry **no** prefix (`CentreOfMassOffset`, `LinearC`). **Hypothesis:** the other unnamed `VEC3V` member (`+0x40`) follows the same no-prefix rule.

## 2. Layout

Offsets are from the start of the component. Types are PSO schema types. "n" = number of records carrying the member (direct; with `--inherit` every row has n = 623). Statistics are for direct records (V3). For vectors, x/y/z are given, and w always equals x (V4).

| Off | Type | Member hash | Name | Status | Direct stats (n=388): min / max / median / distinct | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `+0x00` | (vtable, 8 B) | — | — | not a PSO member | always 0 in the PSO (V4) | confirmed (runtime doc) |
| `+0x08` | FLOAT | `0x23762435` | `fMass` | confirmed | 0.3 / 400000 / 1810 / 224 | confirmed |
| `+0x0C` | FLOAT | `0x864AAADD` | `fInitialDragCoeff` | confirmed | 0 / 0.035 / 0.00054 / 71 | confirmed |
| `+0x10` | FLOAT | `0xCAAB66D0` | — | unknown | 0 / 1e-06 / 0 / 2 (non-zero only on `jet`) | low |
| `+0x14` | FLOAT | `0x54FE5761` | — | unknown | 0.5 / 9 / 1 / 4 | low |
| `+0x18` | FLOAT | `0xDDDD9A88` | — | unknown | 0.6 / 1 / 1 / 2 | low |
| `+0x1C` | FLOAT | `0xC8338427` | — | unknown | 0.2 / 0.2 / 0.2 / 1 (constant) | low |
| `+0x20` | VEC3V_ALT | `0x9044A6A6` | `CentreOfMassOffset` | confirmed | x 0/0/0/1 · y −3.3/5.5/−0.01/121 · z −5.5/0.95/0.1/114 | confirmed |
| `+0x30` | VEC3V_ALT | `0x95D1533A` | `InertiaMultiplier` | confirmed | x 0.5/3/1.15/57 · y 0.63/3/1.48/89 · z 0.7/3/1.585/99 | confirmed |
| `+0x40` | VEC3V_ALT | `0xFC208AA4` | — | unknown | (0,0,0,0) on every record | low |
| `+0x50` | VEC3V_ALT | `0x5A80B404` | `LinearC` | confirmed | x 0.01/0.25/0.01/5 · y 0.01/0.2/0.01/4 · z 0/0.2/0.01/7 | confirmed |
| `+0x60` | VEC3V_ALT | `0x0CED1AE2` | `LinearV` | confirmed | x 0.01/1/0.01/12 · y 0.01/0.25/0.01/9 · z 0/0.3/0.01/11 | confirmed |
| `+0x70` | VEC3V_ALT | `0xF166E445` | `AngularC` | confirmed | x 0.02/0.15/0.02/2 · y 0.02/0.15/0.02/3 · z 0.02/0.15/0.02/3 | confirmed |
| `+0x80` | VEC3V_ALT | `0xB32CE7CE` | `AngularV` | confirmed | x 0.01/2/0.01/16 · y 0.01/4/0.01/14 · z 0.01/1.13/0.01/14 | confirmed |
| `+0x90` | VEC3V_ALT | `0xDE6FE440` | `AngularV2` | confirmed | x 0.01/0.75/0.01/12 · y 0.01/0.75/0.01/13 · z 0.01/0.7/0.01/11 | confirmed |
| `+0xA0` | BITSET32 (8 bits, enum `0xC102E9B4`) | `0x4B621302` | `Flags` | confirmed | raw 0 / 0x80 / 0 / 5; non-zero on 18 | confirmed |
| `+0xA4` | ATHASHSTRING32 (ns 14) | `0xDA2511FA` | — | unknown | `0` ×348, `0xAE29F7F3` ×40 (V7) | low (bike-only reference) |
| `+0xA8` | FLOAT | `0x77A1ED1E` | — | unknown | 0 on every record | low |
| `+0xAC` | FLOAT | `0xDC9C7689` | — | unknown | 0 on every record | low |
| `+0xB0` | FLOAT | `0x45DDFC38` | — | unknown | 0 on every record | low |
| `+0xB4` | FLOAT | `0xDB168067` | — | unknown | 0 / 0.5 / 0 / 15; non-zero on 74 | medium (ground-clearance group) |
| `+0xB8` | FLOAT | `0x6107AA32` | `fSlowSpeedGroundClearance` | confirmed | 0 / 0.65 / 0.25 / 15 | confirmed |
| `+0xBC` | FLOAT | `0xEDEA4B9E` | `fHighSpeedGroundClearance` | confirmed | 0.17 / 0.8 / 0.5 / 19 | confirmed |
| `+0xC0` | FLOAT | `0xBD12DA18` | `fMinGroundClearanceSpeedThreshold` | confirmed | 0.1 / 7 / 7 / 3 | confirmed |
| `+0xC4` | FLOAT | `0xD1D7A83B` | `fMaxGroundClearanceSpeedThreshold` | confirmed | 3 / 14.5 / 7 / 3 | confirmed |
| `+0xC8` | (pad, 8 B) | — | — | not a PSO member | always 0 (V4) | confirmed |

Summary: **14 confirmed** names, **0 hypothesis** names, **10 unknown** names. The unknown members are left out of `tools/handling_layouts/base_physics.json`, so the tool prints their hash.

## 3. Field semantics

### 3.1 Mass, drag (`+0x08`, `+0x0C`)
These are the GTA V `handling.meta` fields under their GTA V names. `fMass` is in kg; for `zion2` it is 1710 (see `handling_inspect.py dump --model zion2`). The range over all records is 0.3 to 400000 kg (V3). **Hypothesis:** the very low values belong to the drone records listed under `+0x14` in V7.

### 3.2 `+0x10 .. +0x1C`: four unnamed floats
In GTA V, `fInitialDragCoeff` is followed by `fDownforceModifier`, `fPopUpLightRotation` and `fPercentSubmerged`. None of those names, with or without a prefix, hash-matches here (V2).
- `+0x10`: 0 on 387 of 388 records; `1e-06` on `jet` (V7). **Hypothesis:** an unused or legacy coefficient.
- `+0x14`: 1.0 on 368 records. Other values (V7):
  - **9.0** on 15 records: every helicopter and drone (`buzzard`, `cargobob`, `crake`, `maverick`, `polmav`, `seasparrow`, `supervolito`, `swift`, `valkyrie`, `volatus`, `DZY80`, `dzy200`, …). The jet is not among them; it has 1.0.
  - **0.6** on the semi-tractor family (`0x755FCFFE`, `hauler`, `packer`, `phantom3`).
  - **0.5** on one record (`0x0D84C659`, child of `bison3800`).
  - **Hypothesis:** a per-class physics scale, such as buoyancy or a gravity multiplier. Not tested against runtime.
- `+0x18`: 1.0 everywhere except `0x0D84C659` (0.6).
- `+0x1C`: the constant 0.2 on every record.

### 3.3 `CentreOfMassOffset` (`+0x20`), `InertiaMultiplier` (`+0x30`)
- These are the GTA V `vecCentreOfMassOffset` and `vecInertiaMultiplier` without the `vec` prefix. The prefixed names do not match (`0xCCBC5E7A`, `0xDAB00B04`; V2).
- `CentreOfMassOffset.x` is 0 on all 388 records, so every handling record keeps its centre of mass on the vehicle's mid-plane. y and z vary.
- In all five damping vectors, and in these two, the w lane equals x on 388/388 records (V4). **Hypothesis:** the exporter writes a `Vec3V` with x splatted into w. w is not a fourth parameter.

### 3.4 Damping vectors (`+0x50 .. +0x90`) and `+0x40`
- **The names.** `LinearC`, `LinearV`, `AngularC`, `AngularV` and `AngularV2` are the RAGE `phArchetypeDamp` damping terms: C = constant, V = proportional to velocity, V2 = proportional to velocity squared. Each is a per-axis vector.
- **No `LinearV2`.** `LinearV2` (`0x48CA92FA`) is not in the schema. The unnamed, all-zero `+0x40` vector sits *before* `LinearC`, not in the LinearV2 slot, so **Hypothesis:** `+0x40` is not a damping term.
- **Defaults.** 349 of the 388 records use the same values: `+0x40` = 0, `LinearC` = 0.01, `LinearV` = 0.01, `AngularC` = 0.02, `AngularV` = 0.01, `AngularV2` = 0.01, all lanes equal (V6). That includes every car, bike, plane and helicopter.
- **Watercraft.** The other **39** are all watercraft: `BOAT` and its children, `dinghy`, `kayak`, `seashark`, `marquis`, `squalo`, `tao`, `torlan`, `pontoon`, `flatdeck`, `inflatable*`, `Airgator`, `CoastGuard`, … (V6). Of those 39:
  - none carries `BikeHandling` or the flying component `0xF162038F`;
  - all 39 carry (with `--inherit`) the components `0xA63C3811`, `0x13647D02` and `0x7998E78D`, which no other BasePhysics record carries (V7). `0x7998E78D` is `BoatHandlingData` (struct name hash-matches, T054); **Hypothesis:** the other two are boat components as well.
- **Which terms differ.** `LinearC`, `LinearV`, `AngularV` and `AngularV2` differ on all 39 watercraft records. `AngularC` differs on only 2 (`Airgator`, `CoastGuard`) (V6). The watercraft also use per-axis values, for example `LinearC` = (0.1, 0.1, 0.0) on `BOAT`.

### 3.5 `Flags` (`+0xA0`, BITSET32, 8 bits, enum `0xC102E9B4`)
No record sets a bit above 7 (V5). Per-bit counts come from V5. Names are hash-matched enum value names from V2.

| Bit | Enum value hash | Name (V2) | Direct | Inherit | Records (direct; `name<parent`) |
| :--- | :--- | :--- | ---: | ---: | :--- |
| 0 | `0xC81BA81F` | `HF_DONT_FORCE_GRND_CLEARANCE` | 1 | 1 | `Forklift<UTILITY` |
| 1 | `0x2913E109` | — | 0 | 0 | — |
| 2 | `0xA14E3F7A` | `HF_DONT_RAISE_BOUNDS_AT_SPEED` | 8 | 9 | `APC`, `brigade`, `ridgway` (<`0x31903E62`); `RIOT`, `stockade`, `0x779926C5`, `wastelander` (<`0x61D93720`); `Forklift<UTILITY`. With inherit also `0xDD9AE4F2<brigade` |
| 3 | `0x33BE4556` | — | 0 | 0 | — |
| 4 | `0x2A9EDD59` | — | 0 | 0 | — |
| 5 | `0x900ADB15` | `HF_IMPROVED_RIGHTING_FORCE` | 0 | 0 | — |
| 6 | `0xC7269C03` | `HF_RAISE_BOUNDS_AT_SPEED` | 1 | 1 | `airtug<CAR` |
| 7 | `0x47CE390F` | — | 9 | 9 | vans: `boxville`, `burrito`, `rumpo`, `SPEEDO`, `taco`, `0xB0FA08F4<taco`, `shifter`, `youga2`, `yougaxl` |

- **Bits 2 and 6.** These are the GTA V `strHandlingFlags` names (`HF_DONT_RAISE_BOUNDS_AT_SPEED` is a GTA V flag) and they sit next to the ground-clearance block (§3.6). **Hypothesis:** bit 6 forces, and bit 2 suppresses, the speed-dependent raise from `fSlowSpeedGroundClearance` to `fHighSpeedGroundClearance`. The bit-2 set is mostly armoured or heavy vehicles plus the forklift.
- **Bit 0.** GTA V had `MF_DONT_FORCE_GRND_CLEARANCE` as a *model* flag. Here the same suffix sits under an `HF_` prefix.
- **Bit 7.** Set only on vans. **Hypothesis:** it has the meaning of GTA V `MF_IS_VAN`. However, `MF_IS_VAN` (`0xE178F7B5`) and `HF_IS_VAN` (`0x51B4B924`) do not hash-match (V2).
- **Bit 5.** The name hash-matches but no record sets the bit.
- **Bits 1, 3, 4.** Unnamed and unused.

### 3.6 Ground clearance block (`+0xA8 .. +0xC4`)
- `fSlowSpeedGroundClearance` ≤ `fHighSpeedGroundClearance` on all 388 records, and so does `fMinGroundClearanceSpeedThreshold` ≤ `fMaxGroundClearanceSpeedThreshold` (V4). The defaults are 0.25 / 0.5 clearance and thresholds 7 / 7.
- Bikes: 39 records do not have `+0xC0` = 7, and 38 of them carry `BikeHandling` (with `--inherit`), which covers every BasePhysics record that has `BikeHandling` (V7). Bikes use thresholds 3.5 / 14.5; `eboost` uses 0.1 / 3.0.
- **Hypothesis:** the bounds' ground clearance is blended from the slow value to the high value as speed goes from the min threshold to the max threshold. The `HF_*RAISE_BOUNDS_AT_SPEED` flags (§3.5) switch that behaviour. This is not tested against runtime code.
- `+0xB4` (unnamed) is 0 on 314 records and non-zero (0.1–0.5) on 74. The non-zero records are SUVs, off-roaders, pickups and work vehicles (`mesa`, `rancher`, `riata`, `kamacho`, `crawler`, `digger`, `crane`, `bison4`, …). It is ≤ `fSlowSpeedGroundClearance` on all 388 (V4, V7). **Hypothesis:** a third ground-clearance value, such as a stationary or off-road clearance.
- `+0xA8`, `+0xAC` and `+0xB0` are 0 on every record (V3).

### 3.7 `+0xA4` (ATHASHSTRING32, namespace 14)
- The value is 0 on 348 records and `0xAE29F7F3` on 40 (V7). Those 40 are the 38 records with `BikeHandling` (inherit) plus `mobilityscooter` and `0x42BD8F69`; no `BikeHandling` record lacks it (V7).
- **Hypothesis:** a reference to a shared two-wheeler physics/ragdoll setup. The value hash is not in the hash cache and did not match simple `bike`/`bicycle`/`motorbike` spellings.

## 4. Verification

All commands run from the repo root against an unmodified install (`GTA6_DIR` or `D:\Games\GTA6`). V5–V7 use the hash cache `D:\GTA6-work\hash_resolver\gta6_hash_cache.json` for model names only; without it, names print as hashes. Each command is read-only.

**V1: schema** (24 members, offsets, types, enum values)
```
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, pso_decode as pd
pso=hi.load_pso(gp.resolve_archive(None,None,'data.rpf')); sd=pso.structs[0xB4E0F8B0]
print('size', sd.size, 'members', len(sd.members))
for m in sd.members: print('  +0x%02X %-15s %s flags=0x%X ref=%s'%(m.offset, pd.PSO_TYPES.get(m.type_id), pd.h32(m.name_hash), m.flags, pd.h32(m.referent_hash)))
e=pso.enums[0xC102E9B4]; print('enum 0xC102E9B4', [(v,pd.h32(h)) for v,h in e.values])
"
```
Output: `size 208 members 24`, the 24 rows of §2, and enum `0xC102E9B4` with 8 values (0..7).

**V2: name probe** (`joaat_lit` of a candidate list against all 24 member hashes and 8 enum value hashes)

The candidate list has four parts:
- GTA V `handling.meta` names from `STANDARD_RAGE_VOCAB`, with their type prefix stripped and 12 prefixes re-applied (`''`, `f`, `v`, `vec`, `m_`, `m_f`, `m_v`, `m_vec`, `n`, `u`, `b`, `str`);
- `Linear`/`Angular` × `C`/`V`/`V2`, with and without `Damping`/`Damp`;
- the `f…GroundClearance…` family;
- GTA V `HF_`/`MF_` flag suffixes.
```
python -B -c "
import sys; sys.path.insert(0,'tools'); import hash_resolver as hr, handling_inspect as hi, gta6_paths as gp, re
pso=hi.load_pso(gp.resolve_archive(None,None,'data.rpf')); sd=pso.structs[0xB4E0F8B0]
T={m.name_hash:'member +0x%02X'%m.offset for m in sd.members}; T.update({h:'Flags bit %d'%v for v,h in pso.enums[0xC102E9B4].values})
P=('','f','v','vec','m_','m_f','m_v','m_vec','n','u','b','str')
core={re.sub(r'^(vec|str|f|n|b|u|v)(?=[A-Z])','',s) for s in hr.STANDARD_RAGE_VOCAB if re.match(r'^[a-z]{0,3}[A-Z]',s)}
core|={'CenterOfMassOffset','CentreOfMass','CenterOfMass','COMOffset','InertiaMult','DampingLinear','DampingAngular','PopUpLightRotation','BuoyancyMult','GravityScale'}
core|={a+b for a in ('Linear','Angular') for b in ('C','V','V2')}|{d+a+b for d in ('Damping','Damp') for a in ('Linear','Angular') for b in ('C','V','V2')}
C={p+c for p in P for c in core}
C|={'f'+a+b+'GroundClearance'+s for a in ('','Slow','Low','High','Fast','Min','Max','Mid','Medium','Default') for b in ('','Speed') for s in ('','SpeedThreshold','Speed','Threshold')}
fl='SMOOTHED_COMPRESSION REDUCED_MOD_MASS HAS_KERS HAS_RALLY_TYRES NO_HANDBRAKE STEER_REARWHEELS HANDBRAKE_REARWHEELSTEER STEER_ALL_WHEELS FREEWHEEL_NO_GAS NO_REVERSE REDUCED_RIGHTING_FORCE STEER_NO_WHEELS CVT ALT_EXT_WHEEL_BOUNDS_BEH DONT_RAISE_BOUNDS_AT_SPEED RAISE_BOUNDS_AT_SPEED EXT_WHEEL_BOUNDS_COL LESS_SNOW_SINK TYRES_CAN_CLIP REDUCED_DRIVE_OVER_DAMAGE ALT_EXT_WHEEL_BOUNDS_SHRINK OFFROAD_ABILITIES OFFROAD_ABILITIES_X2 TYRES_RAISE_SIDE_IMPACT_THRESHOLD OFFROAD_INCREASED_GRAVITY_NO_FOLIAGE_DRAG ENABLE_LEAN FORCE_NO_TC_OR_SC HEAVYARMOUR ARMOURED SELF_RIGHTING_IN_WATER IMPROVED_RIGHTING_FORCE LOW_SPEED_WHEELIES IS_VAN IS_BUS IS_LOW IS_BIG NO_DOORS HAS_TRACKS DONT_FORCE_GRND_CLEARANCE FORCE_GRND_CLEARANCE IS_RC INDESTRUCTIBLE NO_WHEEL_BURST'.split()
C|={p+f for p in ('HF_','MF_','') for f in fl}
print('candidates', len(C), 'targets', len(T))
hits={}
for s in sorted(C): hits.setdefault(hr.joaat_lit(s),[]).append(s)
for h,d in sorted(T.items(), key=lambda kv: kv[1]): print('%-14s 0x%08X  %s'%(d,h,', '.join(hits.get(h,['-']))))
for s in ('vecCentreOfMassOffset','vecInertiaMultiplier','LinearV2','fDownforceModifier','fPercentSubmerged','HF_IS_VAN','MF_IS_VAN'): print('miss-check', s, '0x%08X'%hr.joaat_lit(s), hr.joaat_lit(s) in T)
"
```
Output: `candidates 5885 targets 32`, the 14 member hits and 4 enum hits of §2 and §3.5, and every `miss-check` False. At 5885 × 32 / 2^32 ≈ 4e-5, a chance collision from this list is not expected.

Provenance:
- `HF_RAISE_BOUNDS_AT_SPEED`, `HF_DONT_FORCE_GRND_CLEARANCE` and the four `…GroundClearance…` names were first found by much larger dictionary searches in a scratch tool, which is not committed. At that scale chance collisions are expected, and that search also produced obvious nonsense collisions, which were rejected.
- These names were kept because each forms a consistent pair with an independent hit:
  - `RAISE`/`DONT_RAISE_BOUNDS_AT_SPEED`;
  - `Slow`/`High` clearance with Slow ≤ High on 388/388;
  - `Min`/`Max` threshold with Min ≤ Max on 388/388;
  - `DONT_FORCE_GRND_CLEARANCE` is an existing GTA V flag.
- V2 re-checks every accepted name.

**V3: per-member statistics** (direct, then `--inherit` view)
```
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, pso_decode as pd
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf'))); BP=0xB4E0F8B0
for inh in (False,True):
  vals={}; n=0
  for r in cat.records:
    for c,_ in cat.components_of(r,inh):
      if c.struct_hash!=BP: continue
      n+=1
      for lf in hi.flatten_component(cat,c):
        for ln,v in hi.numeric_lanes(lf).items(): vals.setdefault((lf.member.offset,pd.PSO_TYPES[lf.member.type_id],pd.h32(lf.member.name_hash),ln),[]).append(v)
  print('inherit' if inh else 'direct', 'records', n)
  for k,v in sorted(vals.items()): s=hi.summarize(v); print('  +0x%02X %-14s %s %-1s n=%d min=%g max=%g med=%g distinct=%d nonzero=%d'%(k+(s['count'],s['min'],s['max'],s['median'],s['distinct'],sum(1 for x in v if x))))
"
```
Output: `direct records 388` and `inherit records 623`, then one line per member/lane. These are the §2 numbers: count, min, max, median, distinct and non-zero count. `+0xA4` is non-numeric; see V7.

**V4: vector lanes, orderings, padding**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf')))
rows=[(r,cat.component_buf(c),c.offset) for r in cat.records for c in r.components if c.struct_hash==0xB4E0F8B0]
f=lambda b,o,a: struct.unpack_from('<f',b,o+a)[0]
for a in range(0x20,0xA0,0x10):
  v=[struct.unpack_from('<4f',b,o+a) for r,b,o in rows]
  print('+0x%02X w==x %d/%d  x==y==z %d/%d'%(a,sum(t[3]==t[0] for t in v),len(v),sum(t[0]==t[1]==t[2] for t in v),len(v)))
print('slow<=high', sum(f(b,o,0xB8)<=f(b,o,0xBC) for r,b,o in rows), 'min<=max', sum(f(b,o,0xC0)<=f(b,o,0xC4) for r,b,o in rows), '+0xB4<=slow', sum(f(b,o,0xB4)<=f(b,o,0xB8) for r,b,o in rows), 'of', len(rows))
print('pad +0x00..+0x07 zero', sum(b[o:o+8]==bytes(8) for r,b,o in rows), ' +0xC8..+0xCF zero', sum(b[o+0xC8:o+0xD0]==bytes(8) for r,b,o in rows))
"
```
Output:
- `w==x 388/388` for every vector;
- `x==y==z` counts of 45 / 67 / 388 / 355 / 358 / 387 / 360 / 353 for `+0x20`…`+0x90`;
- `slow<=high 388 min<=max 388 +0xB4<=slow 388 of 388`;
- both padding counts 388.

**V5: Flags per bit** (direct and inherit)
```
python -B tools/handling_inspect.py bits --field ChassisHandlingData.Flags --records
python -B tools/handling_inspect.py bits --field ChassisHandlingData.Flags --records --inherit
```
Output:
- direct: `values 388`, `non-zero 18  enum values 8  values with a bit outside the enum 0`, then one line per enum bit 0–7 with its value hash, name, count and every record as `name<parent`: the per-bit lists of §3.5;
- inherit: `values 623`, `non-zero 19`, bit 2 set in 9 (adds `0xDD9AE4F2<brigade`).

T062 replaced the earlier `python -B -c` one-liner with these two commands. Both print the same records, non-zero counts (18 / 19), `bits>7` count (0, now "outside the enum") and the same 16 per-bit rows (re-checked on the T062 branch: one-liner on `main` vs `bits --records` on the branch, 16/16 rows equal).

**V6: damping defaults vs. watercraft**
```
python -B -c "
import sys,struct; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf')))
db=hr.HashDatabase(); db.load_standard_vocab(); db.load_cache(hr.default_cache_path(), index_64=False); nm=lambda k: db.resolve_low32(k) or pd.h32(k)
rows=[(r,cat.component_buf(c),c.offset) for r in cat.records for c in r.components if c.struct_hash==0xB4E0F8B0]
D={0x40:0,0x50:.01,0x60:.01,0x70:.02,0x80:.01,0x90:.01}
odd=[(r,[a for a,d in D.items() if any(abs(x-d)>1e-6 for x in struct.unpack_from('<4f',b,o+a))]) for r,b,o in rows]
odd=[(r,a) for r,a in odd if a]
cs=lambda r:{c.struct_hash for c in r.components}
print('default (0,.01,.01,.02,.01,.01) on', len(rows)-len(odd), 'of', len(rows), '; non-default', len(odd), '; of those with BikeHandling 0x53C1E998:', sum(0x53C1E998 in cs(r) for r,_ in odd), 'with 0xF162038F (flying):', sum(0xF162038F in cs(r) for r,_ in odd))
for a in D: print('  +0x%02X differs on %d'%(a, sum(a in x for _,x in odd)))
print('  ', ', '.join(nm(r.key) for r,_ in odd))
"
```
Output: `default … on 349 of 388 ; non-default 39`, with 0 BikeHandling and 0 flying among the 39. Per-member differ counts: `+0x40` 0, `+0x50` 39, `+0x60` 39, `+0x70` 2, `+0x80` 39, `+0x90` 39. Then the 39 names.

**V7: value → vehicles maps; component correlations**
```
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0x10 --by-value --max-names 16
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0x14 --by-value --max-names 16
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0x18 --by-value --max-names 16
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0xB4 --by-value --max-names 16
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0xC0 --by-value --max-names 16
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0xC4 --by-value --max-names 16
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0xA4 --by-value --max-names 16
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0xA4 --by-value --carrying BikeHandlingData
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0xA4 --by-value --lacking BikeHandlingData --max-names 16
python -B tools/handling_inspect.py stats --field ChassisHandlingData.+0xC0 --by-value --carrying BikeHandlingData --max-names 3
python -B tools/handling_inspect.py stats --field ChassisHandlingData.LinearC --by-value --max-names 3
python -B tools/handling_inspect.py stats --field ChassisHandlingData.LinearC --by-value --max-names 3 --carrying 0xA63C3811
python -B tools/handling_inspect.py stats --field ChassisHandlingData.LinearC --by-value --max-names 3 --carrying 0x8E179807
python -B tools/handling_inspect.py stats --field ChassisHandlingData.LinearC --by-value --max-names 3 --carrying 0x13647D02
python -B tools/handling_inspect.py stats --field ChassisHandlingData.LinearC --by-value --max-names 3 --carrying BoatHandlingData
```
`--carrying` / `--lacking` test the record's parent-chain-resolved component set (own or inherited, as `--inherit` would see it) while the field itself stays direct. Output:
- the first seven commands: the value groups quoted in §3.2, §3.6 and §3.7 (`+0x10`: 0 ×387, 1e-06 ×1 `jet`; `+0x14`: 1 ×368, 9 ×15, 0.6 ×4, 0.5 ×1; `+0x18`: 1 ×387, 0.6 ×1; `+0xB4`: 15 values, 0 ×314; `+0xC0`: 7 ×349, 3.5 ×38, 0.1 ×1; `+0xC4`: 7 ×349, 14.5 ×38, 3 ×1; `+0xA4`: `0x00000000` ×348, `0xAE29F7F3` ×40);
- `+0xA4` carrying `BikeHandlingData`: `records 38`, one value `0xAE29F7F3` ×38 (no BikeHandling record has 0); lacking it: `0xAE29F7F3` ×2 `[mobilityscooter, 0x42BD8F69]`;
- `+0xC0` carrying `BikeHandlingData`: `records 38`, 3.5 ×37 and 0.1 ×1, so all 38 BikeHandling records are among the 388 − 349 = 39 with `+0xC0` ≠ 7;
- `LinearC`: default `(0.01, 0.01, 0.01, 0.01)` ×349, so 39 non-default; carrying `0xA63C3811`, `0x13647D02` or `BoatHandlingData`: `records 39`, all non-default (no default group); carrying `0x8E179807`: `records 41`, the 39 plus a default group ×2 `[seasparrow, dodo]`.

T062 replaced the earlier `python -B -c` one-liner with these commands. They print the same counts: the 7 value maps (count and first 16 names per value) are 7/7 identical to the one-liner's output on `main`, and the cross-checks give the same 38 / 2 names / 0 and 38 of 39 / 38 and 39/39 + 0 others (×3), 39/39 + 2 others (`0x8E179807`). The one-liner rounded values to 7 decimals; `--by-value` groups by the exact value and prints the shortest float32 text.

**V8: layout and tests**
```
python -B tools/handling_inspect.py layouts
python -B tools/handling_inspect.py dump --model zion2
python -B -m unittest discover -s tests
```
Output:
- `base_physics.json … fields 14 confirmed 14 OK` and `problems 0`;
- `zion2` shows the 14 names with status `C`;
- 231 tests OK (T062).

## 5. Open questions

1. Names of `+0x10`, `+0x14`, `+0x18`, `+0x1C`, `+0x40`, `+0xA4`, `+0xA8`, `+0xAC`, `+0xB0` and `+0xB4`. The `+0xA8..+0xB4` block sits inside the ground-clearance group (try more `…GroundClearance…` / `…Clearance…` names). `+0x14` (9.0 on helicopters, 0.6 on semi tractors) is the most informative of the unnamed fields.
2. Enum bits 1, 3, 4 and 7 (bit 7 = vans). The GTA V `HF_`/`MF_` names in V2 do not cover them.
3. The `+0xA4` value `0xAE29F7F3` and what namespace 14 is. Whether the value occurs elsewhere in the PSO or other archives is not yet checked by a V-command.
4. Runtime confirmation of the clearance blend (§3.6) and the meaning of the bounds flags. This needs the consumers of `BasePhysics+0xB8..+0xC4` ([vehicle_runtime_handling.md](vehicle_runtime_handling.md)).
5. Whether `--inherit` (parent fill-in) matches the game. All statistics above are given for direct records; the inherit view changes only medians and counts (V3).
