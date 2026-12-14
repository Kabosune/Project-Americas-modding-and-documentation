# RAGE 9 Vehicle Glass Shattermaps (`HWGV`/`CWGV`), Fragment Tuning & Handling Cross-Links

Hex-backed binary specification for RAGE 9 (GTA VI) vehicle glass 2D shattermaps (`CWGV`), extended `fragTypeGroup` (`0x70` B) `float16` tuning slots, damaged/swappable `fragTypeChild` bounds, the `gtaFragType + 0x38` interior convex proxy bound array (`0x40` B stride), and cross-links between vehicle `.yft` fragments, `data.rpf` modular handling PSOs, and `common.rpf` performance/ratings XMLs.

All findings are verified strictly against unencrypted asset payloads and metadata in `d:\Games\GTA6` (zero executables or DLLs inspected). Companion CLI tool: [tools/vehicle_frag_analyzer.py](../tools/vehicle_frag_analyzer.py) (`shattermap`, `tuning`, `vehicle-link`).

---

## 1. Vehicle Glass Shattermaps (`HWGV` / `CWGV`, `gtaFragType + 0xF0`)

### 1.1 `CVehicleGlassWindow` (`CWGV`) Header Layout (`0x70` = 112 bytes)

Each directory entry `{uint32 component_id, uint32 rel_offset}` in `HWGV` (`+0x0C`) points to a `0x70`-byte `CVehicleGlassWindow` header immediately followed by `data_size` bytes of compressed 2D shattermap data.

**Verified Hex Example (`zion2_mid`, `levels.rpf @ 0x10D84D6000`, `win[2] windscreen`, `61×37`, `data_size = 988` B):**

```text
+0x40: 43 57 47 56  24 00 0B 00  3D 00 25 00  DC 03 00 00   "CWGV", comp=36, geom=11, w=61, h=37, dsz=988
+0x50: 00 00 00 00  00 00 00 00  88 8C 7A BD  21 92 AC 3D   reserved=0, z_min=-0.0612m, z_max=+0.0843m
+0x60: 00 00 02 00  ED 47 D6 40  00 00 00 00  00 00 00 00   flags=(0, 2), scale=6.6963, pad=0
```

| Offset | Size | Type | Field | Notes / Verified Values |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 64 | `Mat34V` | `projection_matrix` | Column-major 3D→2D grid transform (`~40 cells/m` along U and V; Z-column is unit glass normal) |
| `0x40` | 4 | `char[4]` | `magic` | `"CWGV"` (`0x56475743`) |
| `0x44` | 2 | `uint16` | `component_id` | Index into `fragTypeChild[]` → `owner_group` → `crBoneData` |
| `0x46` | 2 | `uint16` | `geom_index` | Geometry index inside `commonDrawable` (`11` on `zion2_mid`, `4` on `supervolito`) |
| `0x48` | 2 | `uint16` | `width` | 2D shattermap column count (`X` dimension; e.g. `61` for `zion2_mid` `windscreen`) |
| `0x4A` | 2 | `uint16` | `height` | 2D shattermap row count (`Y` dimension; e.g. `37` for `zion2_mid` `windscreen`) |
| `0x4C` | 4 | `uint32` | `data_size` | Exact byte length of the `CWGV` payload immediately following `+0x70` |
| `0x58` | 4 | `float32` | `z_min` | Signed min glass curvature offset along window normal (meters) |
| `0x5C` | 4 | `float32` | `z_max` | Signed max glass curvature offset along window normal (meters) |
| `0x60` | 2 | `uint16` | `flags0` | Bit `0` (`0x01`) = **roll-down / exposed-edge side window** (`1` on `zion2_mid` `window_{lf,rf,lr,rr}`; `0` on fixed windscreens, helicopter glass, bus windows) |
| `0x62` | 2 | `uint16` | `flags1` | Format/version flag (`2` across all observed RAGE 9 windows) |
| `0x64` | 4 | `float32` | `scale` | Shattermap thickness/crack scale factor (e.g. `6.44..6.70` on `zion2_mid`, `9.55..12.03` on `supervolito`) |

### 1.2 Exact `CWGV` 2-Span Row-RLE Encoding (`+0x70 .. +0x70 + data_size`)

The `CWGV` payload encodes an `8-bit` unsigned grayscale 2D field (`0` = outside glass frame, `1..254` = smooth perimeter falloff / distance-to-frame ramp, `255` = solid interior glass) using a **row-indexed 2-span run-length encoding**:

1. **Row Offset Table (`height × 2` bytes at payload `+0x00`):**
   - `uint16 row_offsets[height]` (little-endian), giving byte offsets into the row stream `data = payload[height * 2 :]`.
   - Row `r` occupies `data[row_offsets[r] : row_offsets[r + 1]]` (or `data[row_offsets[r] :]` for `r = height - 1`).
2. **Per-Row Grammar (at most 2 explicit spans per row):**
   - **0 spans (empty row, 1 byte):** `[0xFF]` → entire row is `0x00`.
   - **1 span (`2 + (c1 - c0 + 1) + 1` bytes):** `[c0, c1, val_0, ..., val_{c1-c0}, 0xFF]`
     - Columns `0 .. c0 - 1` = `0x00`; columns `c0 .. c1` = explicit `uint8` values; columns `c1 + 1 .. width - 1` = `0x00`. Trailing `0xFF` signals "no second span".
   - **2 spans (`4 + (c1 - c0 + 1) + (d1 - d0 + 1)` bytes):** `[c0, c1, left_vals..., d0, d1, right_vals...]`
     - Columns `0 .. c0 - 1` = `0x00`
     - Columns `c0 .. c1` = explicit left-edge ramp values
     - **Columns `c1 + 1 .. d0 - 1` = implicit `0xFF` (`255`, solid interior glass)**
     - Columns `d0 .. d1` = explicit right-edge ramp values
     - Columns `d1 + 1 .. width - 1` = `0x00`
     - No trailing `0xFF` terminator (row ends immediately after span 2).
3. **Degenerate / Armored Windows (`width = 1, height = 1, data_size = 0`):**
   - Zero payload bytes and zeroed projection basis (`col3 = (0.5, 0.5, 0, 0.5)`). Observed on all `9/9` armored windows of `stockade_mid` (`levels.rpf @ 0x118A23F000`) and `dominator7` `window_lr`.

### 1.3 Quantitative Verification & ASCII Silhouettes

Tested across **22 vehicle `.yft`s** (`zion2_mid`, `supervolito`, plus 20 sampled vehicles in `levels.rpf`, **171 windows total**):
- **`161 / 161` active windows (100.0%)** decoded with **exact byte consumption (`0` unread bytes, `0` overrun bytes, `0` errors)**.
- **`10 / 10` degenerate `1×1 dsz=0` armored/placeholder windows** cleanly detected (`9` on `stockade_mid`, `1` on `dominator7`).
- Row span histogram across `4,544` rows (20 scanned vehicles): `{0 spans: 1,032, 1 span: 1,054, 2 spans: 2,458, >2 spans: 0}`.

**Verified ASCII Silhouettes (`zion2_mid` `windscreen` `61×37` = `1.52×0.91 m`, `windscreen_r` `43×9` = `1.05×0.21 m`):**

```text
--- zion2_mid win[2] windscreen (61x37, 914/914 B, 0 errs) ---
         ........                           ........         
       .::-------:::::::::::::::::::::::::::-------::.       
     .:--===+++===============-===============+++===--:.     
     .-=++****************+++++++++****************++=-.     
    .:=+**#%%%%%%%%%%%%%#############%%%%%%%%%%%%%#**+=:.    
    :-+*#%@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@%#*+-:    
   .:=+#%@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@%#+=:.   
   .-+*#@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@#*+-.   
   :-+#%@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@%#+-:   
  .-=*%@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@%*=-.  
 .-=*%@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@%*=-. 
.-=*%@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@%*=-.
:-+#@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@#+-:
.-+*%@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@%*+-.
 :-+*#%@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@%#*+-: 
   .--=+*##%%@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@%%##*+=--.   
      .:--==++***####%%%%%%%@@@@@%%%%%%%####***++==--:.      
           ..:::----=======+++++++=======----:::..           
                         ...........                         

--- zion2_mid win[3] windscreen_r (43x9, 382/382 B, 0 errs) ---
     .:::-----===============-----:::.     
  .:--==++++*******************++++==--:.  
 .-=++***########%%%%%%%%%########***++=-. 
.:=+**##%%%%%%%%%%%@@@@@%%%%%%%%%%%##**+=:.
.-=**##%%%@@@@@@@@@@@@@@@@@@@@@@@%%%##**=-.
:-+**##%%%%%%%%%%%%%%%%%%%%%%%%%%%%%##**+-:
.-=+***#############################***+=-.
 :-==+++++++++++++++++++++++++++++++++==-: 
  .::---------------------------------::.  
```

---

## 2. Extended `fragTypeGroup` (`0x70` B) Tuning & Damaged-Swap `fragTypeChild` Bounds

### 2.1 Complete `fragTypeGroup` Field Map (`+0x1A .. +0x6F`)

Cross-referencing `zion2_mid` (53 groups), `supervolito` (65 groups), `prop_am_bin_30a` (8 groups), `prop_am_glass_frag_bk04_apt_1m2_2m95` (2 groups), and `char_bipedbounds` (6 groups) resolves the previously undocumented tail of `fragTypeGroup`:

| Offset | Size | Type | Field | Verified Values & Semantics |
| :--- | :---: | :--- | :--- | :--- |
| `0x1A` | 2 | `uint16` | `first_child` | Start index in `fragTypeChild[]` for undamaged bounds |
| `0x1C` | 2 | `uint16` | `end_undamaged_child` | Exclusive end of undamaged children (attached to `phBoundComposite`) |
| `0x1E` | 2 | `uint16` | `end_damaged_child` | Exclusive end of **damaged/broken swap children** (`[end_undamaged .. end_damaged)`) |
| `0x20` | 2 | `uint16` | `end_all_child` | Exclusive end of all children owned by this group (equals `end_damaged_child` in all tested assets) |
| `0x22..0x26` | 6 | `int16[3]` | `aux_indices` | `-1` (`0xFFFF`) when unused |
| `0x28` | 2 | `float16` | `strength` | Break impulse threshold (`-1.0` = unbreakable, `75..5000`) |
| `0x2A..0x2C` | 4 | `float16[2]` | `force_trans_up/down` | Force transmission multipliers (`0.0`, `0.10`, `0.25`, `1.0`) |
| `0x2E` | 2 | `float16` | `min_damage_force` | Minimum impulse to apply damage (`0.0` or `1.0`) |
| `0x30..0x32` | 4 | `float16[2]` | `damage_health`, `weapon_health` | Collision HP & weapon HP (`0`, `100`, `250`, `500`, `1000`, `2000`, `65504`) |
| `0x34` | 2 | `float16` | `latch_strength` | Break-latch threshold (`0` default; `2000` on `supervolito` `frag_lrg_top_*`/`stabilizer_*`, `20000` on rotor blades) |
| `0x36` | 2 | `float16` | `f36_min_soft` | Hinge/door soft parameter (`0.05` on front heli doors, `0.25` on rear sliding/hinged heli doors) |
| `0x38` | 2 | `float16` | `f38_max_vel` | Door/joint velocity or mass scale (`1.0` default; `7.74` on `supervolito` front doors, `15.80` on rear doors) |
| `0x3A` | 2 | `float16` | `f3a_scale` | Secondary joint scale (`0.50` default; `0.65`/`1.58` on `supervolito` doors) |
| `0x3E` | 2 | `float16` | `f3e_extra_hp` | Door/hinge break threshold (`0` default; `500` front doors, `2500` rear doors on `supervolito`) |
| `0x40..0x48` | 10 | `float16[5]` | `neg_limits` | Default `-1.0` (`+0x44` = `0.0`) |
| `0x4A..0x5E` | 22 | `float16[11]` | `scale_multipliers` | Default `1.0`; `+0x50 = 0.5` on `supervolito` doors (`0.0` on prop roots); `+0x56 = 10.0` on high-strength heli rotors/stabilizers; `+0x5A` = `0.02..0.08` weapon/collision scale on glass/bin props |
| `0x60` | 2 | `int16` | `break_preset_idx` | `-1` default; shared break/debris preset index on `supervolito` (`6` = stabilizers, `7` = `frag_lrg_top`/`rotor_rear_slow`, `8` = `slow_*_01`, `9` = `slow_*_01_frag`, `11` = `ROTOR_REAR`) |
| `0x66` | 2 | `float16` | `death_strength` | Secondary/death break strength (`100` on `zion2_mid`; `4× strength` on `prop_am_bin_30a` `75 → 300` and `supervolito` `5000 → 20000`) |
| `0x68` | 2 | `uint16` | `order_index` | Group sort/parenting order index (`0 .. num_groups - 1`) |
| `0x6A..0x6E` | 6 | `float16[3]` | `debris_scales` | Default `1.0` (`+0x6A = 0.10..0.20` on `prop_am_bin_30a`) |

### 2.2 Resolution of Unattached / Swappable `fragTypeChild` Entries (`supervolito` 87 vs 78)

In `fragTypeChild` (`0x50` B stride), **`+0x4A` (`uint16`) is `composite_bound_index`** — the index into `phBoundComposite.child_bounds_ptr[]`. For **damaged/broken swap collision bounds** (which live in `fragTypeGroup`'s `[end_undamaged_child .. end_damaged_child)` range and are swapped in at runtime when a part breaks), `composite_bound_index` is **`0xFFFF`**, and their `bound_ptr` is absent from the undamaged `phBoundComposite`:

| Vehicle `.yft` (`levels.rpf`) | `num_children` | `phBoundComposite` | Diff | `sum(end_dam - end_undam)` | `comp_idx == 0xFFFF` | Swappable Damaged Parts |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `supervolito @ 0x1160AB9000` | `87` | `78` | **`9`** | **`9`** | **`9`** | `tail` (`109.2 kg`), `slow_{e,n,s,w}_01` (`21.5 kg`), `slow_{e,n,s,w}_01_frag` (`29.1 kg`) |
| `bus2_frag_mid @ 0x10CA330000` | `163` | `151` | **`12`** | **`12`** | **`12`** | `rear_frag_rear1`, `rear_frag_roof1..11` |
| `dodo @ 0x115A1A9000` | `130` | `114` | **`16`** | **`16`** | **`16`** | `engine_cowl*`, `stabilizer_l/r`, `tail_fin`, `wing_l/r*`, `prop_1_slow` |
| `volatus_mid @ 0x1162101000` | `110` | `99` | **`11`** | **`11`** | **`11`** | `tail` (`1118.5 kg`) + 5 main rotor blade pairs |

---

## 3. Secondary Convex Proxy Bounds (`gtaFragType + 0x38`, `0x40` B Stride)

> **Correction to earlier notes:** The array at `gtaFragType + 0x38` uses a **`0x40`-byte (64 B) entry stride** (not `0x30` B).

Descriptor at `voff(hdr + 0x38)`: `{ptr64 items_ptr, uint64 flags (0x1000000000), uint32 count, uint32 pad}`.

**Verified Hex Example (`zion2_mid @ 0x10D84D6000`, `items_ptr = 0x50013430`, entry `[0]`):**

```text
+0x00: 6B 9C F5 BE  6B 9C F5 3E  E4 FD 04 3F  E4 FD 04 3F   quat=(-0.480, +0.480, +0.519, +0.519)
+0x10: 68 05 06 BB  1C 0A 0F 3F  F0 20 B6 3E  00 00 00 00   pos=(-0.002, +0.559, +0.356)
+0x20: 80 76 05 50  00 00 00 00  00 00 00 00  10 00 00 00   bound_ptr=0x50057680 (Cylinder), layer=0x1000000000
+0x30: 00 00 E0 03  00 00 00 00  5E 62 18 D4  00 00 00 00   type_flags=0x03E00000, inc=0, bone_hash=0xD418625E ("chassis")
```

| Offset | Size | Type | Field | Notes |
| :--- | :---: | :--- | :--- | :--- |
| `0x00` | 16 | `quat` | `rotation` | Local orientation quaternion `(x, y, z, w)` |
| `0x10` | 12 | `vec3` | `position` | Local position `(x, y, z)` (`+0x1C` = `0`) |
| `0x20` | 8 | `ptr64` | `bound_ptr` | `phBound*` — strictly convex primitives (`ConvexHull` `0x0D`, `Capsule`, `TaperedCapsule`, `Cylinder`, `Sphere`, `Box`, `Type14` `0x0E`) |
| `0x28` | 8 | `uint64` | `layer_meta` | Constant `0x0000001000000000` across all `992/992` sampled entries |
| `0x30` | 4 | `uint32` | `type_flags` | Constant `0x03E00000` (bits 21..25: interior/cloth/IK/camera/cover convex collision layers) |
| `0x34` | 4 | `uint32` | `include_flags` | `0x00000000` |
| `0x38` | 4 | `uint32` | `bone_name_hash` | Lowercase `atStringHash(crBoneData.name)` — **`992 / 992` (100.0%)** exact matches! |

**Verification across 4 vehicles (`992 / 992` valid pointers & `992 / 992` exact bone hashes):**
- `zion2_mid`: `262/262` (`229 ConvexHull`, `12 Capsule`, `7 Type14`, `6 TaperedCapsule`, `4 Sphere`, `2 Cylinder`, `2 Box`) — attached to `bodyshell` (44), `door_pside_f` (32), `door_dside_f` (31), `chassis` (25), `interior` (25), `bonnet` (20), `steeringwheel` (13), `boot` (12), `seat_back_lf/rf` (8 each).
- `supervolito`: `169/169` (`148 ConvexHull`, `18 Type14`, `2 Sphere`, `1 Cylinder`) — attached to `bodyshell` (57), `seat_{d,p}side_{f,r}` (13 each), `interior` (10), `cyclic_{d,p}side_mover` (8 each).
- `bison1800_mid`: `402/402` (`361 ConvexHull`, `12 Capsule`, `10 Sphere`, `7 Type14`, `6 TaperedCapsule`, `4 Box`, `2 Cylinder`).
- `caddy`: `159/159` (`137 ConvexHull`, `12 Capsule`, `5 Type14`, `2 Cylinder`, `2 Sphere`, `1 TaperedCapsule`) — including `steeringwheel` (13), `seat_{d,p}side_f` (13 each), `brake_mover` (1), `gas_mover` (1).

These entries form RAGE 9's **interior / cloth / ped-IK / seat / control convex proxy bound array**, keeping ped limbs, clothing, hands, and interior cameras from clipping through seats, doors, dashboards, pedals, and steering wheels.

---

## 4. Vehicle `.yft` ↔ Modular Handling PSO & Performance XML Cross-Links

**The handling data now has its own docs.** The hub is [vehicle_handling_rage9.md](vehicle_handling_rage9.md). It covers the data model, the hash-confirmed struct names, the component table, patchability, and the tuner field table with shipped ranges and the runtime chain (§5 "For fireball-mods"). The per-component field maps are in:
- [vehicle_handling_basephysics.md](vehicle_handling_basephysics.md) (`ChassisHandlingData`);
- [vehicle_handling_drivetrain.md](vehicle_handling_drivetrain.md) (`WheelsHandlingData`, `DrivetrainHandlingData`, tyres);
- [vehicle_handling_suspension_damage.md](vehicle_handling_suspension_damage.md) (`SuspensionHandlingData` / `SuspensionInfo`, `VehicleDamageHandlingData`);
- [vehicle_handling_bike_flying.md](vehicle_handling_bike_flying.md) (`BikeHandlingData`, `FlyingHandlingData`).

The running game's copy is covered in [vehicle_runtime_handling.md](vehicle_runtime_handling.md).

In short, handling and performance metadata are split across three places:
1. **`data.rpf @ 0x1C35B000`**: one `PSIN` PSO with 1,097 handling records. A record (`CHandlingEntry` `0x90779A14`, 72 B) maps `joaat_lower(model)` (`+0x08`) and a parent key (`+0x0C`) to an `atVector` of pointers to component structs (`+0x10`, `HandlingData`).
2. **`common.rpf @ 0x00612000`** (`<CVehiclePerformanceMaps>`, `251` vehicles): empirical `topSpeed`, `accelZeroTwenty`, `accelZeroSixty`, `brakingSixtyZero`, `turnRadius`, `maxGforceLateral`.
3. **`common.rpf @ 0x00616000`** (`<CVehicleBaseRatingsAndEstimatesMap>`, `252` vehicles): `estimatesRoad` and `ratingsRoad` (`fOverallRating`, `fSpeedRating`, `fHandlingRating`, `fAccelerationRating`, `fBrakesRating`).

**Corrections to the earlier version of this section** (T051, T053, T054, T059, T062; the hub has the commands):
- **Struct names.** The component structs have hash-confirmed names. Old labels are in brackets:
  - `0xB4E0F8B0` = `ChassisHandlingData` (`BasePhysics`);
  - `0xEDF48412` = `WheelsHandlingData` (`DrivetrainTraction`);
  - `0x6FDD2F18` = `DrivetrainHandlingData` (`Transmission`);
  - `0x88D3A1A3` = `EngineHandlingData` (`EngineFluids`);
  - `0x0DA11ED9` = `WheelsDownforceHandlingData` (`TopSpeed`);
  - `0xC746F5ED` = `SuspensionHandlingData`;
  - `0x7475B8EA` = `VehicleDamageHandlingData` (`Damage`);
  - `0x53C1E998` = `BikeHandlingData` (`BikeHandling`);
  - `0xF162038F` = `FlyingHandlingData` (`AircraftHandling`).
- **`fMaxSpeed`** is at **`+0x1C`** of `WheelsDownforceHandlingData`, not `+0x08`. `+0x08` is the unnamed member `0x8BAEDE6C`. `fMaxSpeed` has only two shipped values (85, and 55 on `bicycle`), so it is **not** top speed. Top speed tracks `DrivetrainHandlingData.fGearboxMaxSpeed` (hub §5.1).
- **Centre of mass and inertia.** The vectors are `CentreOfMassOffset` (`+0x20`) and `InertiaMultiplier` (`+0x30`), type `VEC3V_ALT`. They are the GTA V names **without** the `vec` prefix; `vecCentreOfMassOffset` / `vecInertiaMultiplier` do not hash-match.
- **Drive split.** The drive split is `WheelsHandlingData.fDriveBias` (`+0x60`). `fDriveBiasFront` (`+0x64`) is 0 in every record.
- **Nested structs.** `SuspensionInfo` `0xBDAF2DC0` (old label `Suspension`) and `FlyingHandling` `0x6D59C63D` are **not** components. `SuspensionInfo` is the element of the `suspensionInfo` atArray in `SuspensionHandlingData`. `FlyingHandling` is inline in `FlyingHandlingData` and in `0x6BBB5D79`.
- **`EngineHandlingData`** has only one named member, `fOilVolume`.

### Verified Cross-Link Table (6 Diverse Vehicles, `100%` Match on Handling PSO)

Re-run on 2026-11-26 (T058) with §6 command 3 (`vehicle-link`): all six rows reproduce, including `fMass` and `CentreOfMassOffset`. `vehicle_frag_analyzer.py` now reads `fMaxSpeed` at `+0x1C` (T059): it prints `maxSpeed=85.00` for `zion2` and `n/a` for the other five, which have no own `WheelsDownforceHandlingData`.

| `.yft` (`levels.rpf`) | Model (`atStringHash`) | YFT Arch Mass | PSO `fMass` | PSO `CentreOfMassOffset` | Wheels / Doors / Seats / Win | Swap / `+0x38` | Common Perf (`topSpeed` / `0-60` / Rating) |
| :--- | :--- | ---: | ---: | :---: | :---: | :---: | :--- |
| `zion2_mid` (`0x10D84D6000`) | `zion2` (`0xB8E2AE18`) | `10,939.0 kg` | **`1,710.0 kg`** | `(0, +0.015, +0.165)` | `4 / 2 / 2 / 6` | `0 / 262` | `111.3 mph` / `6.78 s` / `488.8` |
| `supervolito` (`0x1160AB9000`) | `supervolito` (`0x2A54C47D`) | `2,124.0 kg` | **`2,000.0 kg`** | `(0, -0.190, -0.220)` | `0 / 6 / 4 / 10` | `9 / 169` | `114.1 mph` / `5.88 s` / `536.6` |
| `dodo` (`0x115A1A9000`) | `dodo` (`0xCA495705`) | **`1,233.0 kg`** | **`1,233.0 kg`** | `(0, +0.250, -0.150)` | `4 / 6 / 4 / 8` | `16 / 306` | *(not in road perf XML)* |
| `stockade_mid` (`0x118A23F000`) | `stockade` (`0x6827CF72`) | `43,550.2 kg` | **`7,100.0 kg`** | `(0, -0.110, +0.700)` | `4 / 13 / 6 / 9*` | `0 / 287` | `74.6 mph` / `25.38 s` / `223.9` |
| `bison1800_mid` (`0x1102274000`) | `bison1800` (`0x17B17BF8`) | `16,701.7 kg` | **`2,235.0 kg`** | `(0, +0.100, +0.105)` | `4 / 4 / 4 / 6` | `0 / 402` | `100.0 mph` / `8.00 s` / `406.6` |
| `caddy` (`0x119A25A000`) | `caddy` (`0x44623884`) | `3,882.5 kg` | **`400.0 kg`** | `(0, -0.180, +0.230)` | `4 / 0 / 3 / 1` | `0 / 159` | `39.5 mph` / `turnR 3.50m` / `110.3` |

*\*All 9 windows on `stockade_mid` are degenerate `1×1 dsz=0` armored/bulletproof windows.*

---

## 5. Open Items

1. **`phBound` Type `0x0E`: resolved (T040).** It is `phBoundTaperedCylinder`, a `0x90`-byte Y-axis circular frustum with a Minkowski margin, which also appears in the `gtaFragType + 0x38` secondary-bound arrays. Layout and verification: [fragments_yft.md §4.1](fragments_yft.md).
2. **`CVehicleModelInfo` (`vehicles.meta`)**: Standalone `vehicles.meta` PSO was not located under GTA V's literal `CVehicleModelInfo` struct hash in `data.rpf`; vehicle model/tag/bounds catalogs in `data.rpf` (`0x1AC63000`, `0x1ACE1000`) use `ATHASHSTRING64` (`atHash64`) Swiss-table maps, while handling lives in `data.rpf @ 0x1C35B000` (`1,097` records with `1,096` unique keys, including abstract class records; [vehicle_handling_rage9.md](vehicle_handling_rage9.md) V3) and empirical performance/ratings live in `common.rpf @ 0x00612000` / `0x00616000`.

---

## 6. CLI Usage ([tools/vehicle_frag_analyzer.py](../tools/vehicle_frag_analyzer.py))

```powershell
# 1. Decode CWGV shattermaps, verify byte-exactness, render ASCII silhouette, and export PGM to D:\GTA6-work
python -B tools/vehicle_frag_analyzer.py shattermap d:\Games\GTA6\levels.rpf --offset 0x10D84D6000 --window windscreen --pgm-out
python -B tools/vehicle_frag_analyzer.py shattermap d:\Games\GTA6\levels.rpf --offset 0x1160AB9000 --window windscreen_lf
python -B tools/vehicle_frag_analyzer.py shattermap d:\Games\GTA6\levels.rpf --offset 0x118A23F000 --no-ascii

# 2. Dump extended fragTypeGroup float16 tuning, damaged-swap children, and +0x38 convex proxy bounds
python -B tools/vehicle_frag_analyzer.py tuning d:\Games\GTA6\levels.rpf --offset 0x10D84D6000 --all-groups --sec-limit 10
python -B tools/vehicle_frag_analyzer.py tuning d:\Games\GTA6\levels.rpf --offset 0x1160AB9000 --groups-limit 15

# 3. Cross-link vehicle .yft(s) with data.rpf HandlingData PSO and common.rpf performance/ratings XMLs
python -B tools/vehicle_frag_analyzer.py vehicle-link d:\Games\GTA6\levels.rpf --offsets 0x10D84D6000 0x1160AB9000 0x115A1A9000 0x118A23F000 0x1102274000 0x119A25A000
```
