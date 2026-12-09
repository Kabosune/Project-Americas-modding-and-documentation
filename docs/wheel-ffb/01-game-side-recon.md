# Wheel + FFB, part 1: what the game exposes

This is recon for a steering-wheel mod for GTA VI on PC under `larp`, covering wheel, pedals, shifter and force feedback. It asks what in the game, and in the tooling that already runs it, such a mod can hook into. It was done by static analysis only. The game was not launched, and nothing under `D:\Games\*` was written.

## 1. Overview

**Build.** Unless a line says otherwise, every address is for the Xbox Series dump `D:\Games\GTA6\game_scarlett_master.exe`, title version `1.0.2.1`:

- size 120,181,760 B;
- SHA-256 `e95020b2fa4a721db3df59fdecf75621730ac559d8835252f6c3b658d5a08993`;
- larp's BLAKE3 build id `b99f876b74d4a77f…`, which larp's own `play.log` prints for this image.

Addresses are RVAs, which are the same as the VA minus the preferred base `0x140000000`. Under larp the image is relocated. The owner's last `play.log` says `mapped at 0x7ffefa330000 (preferred 0x140000000)`, so a mod must add the runtime module base to every RVA. The PS5 dump is not used.

**Confidence labels** used below:

- **V-static**: re-checked here with a repo tool or a command in §8.
- **V-larp**: taken from larp source code that ships in the owner's build and runs (hooks with byte and pointer checks; the owner's `play.log` shows they installed). Not re-derived here.
- **Hypothesis**: inferred and not verified.

**Short answer.**

- **Hook framework.** The game runs as a DLL-mapped image inside `larp.exe`. larp loads any `*.dll`/`*.asi` from `Larp\mods\` with `LoadLibraryW` *before* the title image is mapped. There is no mod API. A mod finds the image itself and patches or reads memory directly.
- **Input.** Steering, throttle and brake reach the game only as an Xbox gamepad: GameInput `GetGamepadState`, with stick and trigger floats. The title never asks GameInput for a racing wheel and never uses GameInput force feedback (§3.1).
- **FFB data.** Rich data exists, but its runtime locations are not mapped yet:
  - a per-vehicle slip-curve tyre model (`CTyreDataSet`);
  - per-vehicle gear ratios, transmission type and differentials;
  - steering lock;
  - haptics the game already computes (rumble levels, PS5 trigger effects, and a `PadHaptics` audio submix).

## 2. How the game is hooked today (Q1)

There are three generations of tooling on disk. Only larp is used for play now.

| Layer | Where | How a mod gets in | Status for this project |
| :--- | :--- | :--- | :--- |
| **larp** (fork of VIctory) | `C:\dev\larp`, installed `D:\Games\Larp` | `apps/larp/src/mods.rs` `load_mods()`: every `.dll`/`.asi` in `<Larp>\mods`, `<Larp>\bin\mods`, `%LOCALAPPDATA%\larp\mods` (deduplicated by name, sorted), `LoadLibraryW`. Off with `LARP_NO_MODS=1`. | **Use this.** `D:\Games\Larp\mods\` does not exist yet. |
| Fireball-Core | `C:\dev\fireball-core` | C11 plugin ABI (`include/fireball_plugin.h`, `*.fbplugin.dll`), guarded `title_mem_read_u32`/`write_u32`, frame/input callbacks. Loaded by a VIctory bridge (`bridges/victory-fireball`, VIctory branch `feat/fireball-bridge`). | No bridge in larp (`grep -ri fireball C:\dev\larp` → no hits). Fireball mods (`C:\dev\fireball-mods`) carry placeholder addresses only. |
| This repo | `tools/*.py` | Read-only static research (no runtime hooking). `state_scan_diff.py` diffs VIctory `VICTORY_SNAPSHOT` memory dumps; that hook is on VIctory branch `claude-lead/state-snapshot`, not in larp. | Useful for static RVA checks (`exe_addrmap.py`). |

**larp load order (V-larp).** `apps/larp/src/main.rs` calls `mods::load_all(host)` and only then `run::run(...)`, which maps the title. At `DllMain` time a mod therefore sees no game image. It has to start a thread, or register a DLL notification, and wait for the module named `larp-image-<blake3[0..16]>.dll`. That name comes from `crates/larp-loader/src/prepare.rs` `file_name()`. larp writes the patched exe copy with `IMAGE_FILE_DLL` set and maps it with `LoadLibraryExW`. Its base is the module handle, and `GetModuleHandleW` with that name returns it.

**How larp itself reads and writes the game (V-larp).** These are the patterns a wheel mod would copy:

- **Plain pointer reads** from the image's `.data`, each checked, for example `crates/larp-hle/src/vehicle.rs` `seat()`.
- **Vtable-slot swap**, done before title code runs: `VirtualProtect`, write the slot, restore. Example: `gameinput/playstation.rs` `install_hook()` on slot `0x065F1CF0`.
- **Call-site detour** with an expected-bytes check: `crates/larp-loader/src/detour.rs` `call_site()`, used by `vehicle_notch.rs` on `call` `0x00D1AB6A`.
- **Calling title functions directly** through function pointers at image base + RVA. `vehicle_notch.rs` calls `PLAYER_VEHICLE`, `CONTROL_MODE`, `PROFILE_CHOOSER` and others this way.
- **Gating on the build id.** Every larp hook checks the BLAKE3 id or the expected bytes before it patches anything.

**Adding a new mod.**

1. Build a 64-bit DLL. Rust `cdylib` matches larp; C/C++ works too.
2. In `DllMain`, start a thread that waits for the `larp-image-*.dll` module.
3. Verify the build: compare bytes at the planned hook sites, or hash the image.
4. Install the hooks.
5. Drop the DLL in `D:\Games\Larp\mods\`.

There is no build step in larp for mods. **Collision warning:** larp already owns two of the hook points below:

- the vtable slot `0x065F1CF0`, which is the pad-effects apply;
- the call site `0x00D1AB6A`, which is the vehicle trigger producer.

A mod must chain after larp, or the feature should go into larp itself. The other worker's larp-side findings decide which.

## 3. Vehicle input path (Q2)

### 3.1 What the title reads (V-larp)

The title uses GameInput. `GameInput.dll` is imported for 1 function, which **V-static** confirms with `exe_inspect.py imports`. larp's HLE implements the interfaces in `crates/larp-hle/src/modules/gameinput.rs`:

- `IGameInputReading` slot `0xb0` `GetGamepadState` is the only reading kind implemented. Slot `0xb8`, the racing-wheel state, returns nothing.
- The pad state is the standard GameInput gamepad struct:
  - buttons;
  - triggers `0..1`;
  - sticks `-1..1` floats.

  **Steering is the left stick X, a float in `[-1, 1]`. Throttle and brake are the right and left trigger, floats in `[0, 1]`. Handbrake is a button, Xbox A: larp's control table (`gameinput/mouse.rs`, entry `sprint`/`a`) describes A as "handbrake in vehicles" in the default game layout.** No clutch or gear axis exists on a gamepad.
- `IGameInputDevice` slot `0x30` (force feedback) and slot `0x48` (haptics) are `unsupported::<SLOT>` stubs that log `input device: method not implemented`. The owner's `D:\Games\Larp\logs\play.log` has no such warning (§8 V6), so in that session the title never called them. **Hypothesis:** the title has no GameInput FFB path at all. That needs a session that includes driving to confirm.

**Where the game keeps the processed pad (V-larp).** larp's pad-effects hook receives the title's pad object. In it, `+0x48` holds the left trigger and `+0x4C` the right trigger, *after the title's dead zone* (`vehicle_notch.rs` `throttle()`). Stick offsets in that object are not documented.

### 3.2 Per-frame overwrite: options

| Option | Where | Range | Notes |
| :--- | :--- | :--- | :--- |
| A. Feed a virtual gamepad | larp `GetGamepadState` (owned by the larp-input worker) | LX `-1..1`, RT/LT `0..1` | Simplest, and needs no title RVAs. It inherits every title-side dead zone, response curve and speed filter. |
| B. Write the title's pad object after it is processed | pad object (`+0x48`/`+0x4C` triggers; stick fields unknown) | same, post-dead-zone | Skips the dead zone. Still goes through the vehicle-control layer. |
| C. Write the vehicle's steer input/angle | vehicle object or one of its components (offset **unknown**) | Hypothesis: `-1..1` input, or radians against `fSteeringLock` | The only real 1:1 path. Needs a runtime memory diff (§9). |

### 3.3 Speed-sensitive steering, assists and filters

Nothing below is located in code. This is what the data shows:

- **`fSteeringLock`** (`DrivetrainTraction 0xEDF48412 +0x08`, V-static) is in **radians**. Across the 336 `DrivetrainTraction` records it ranges from `0.0` to `1.0` rad (57.3° max); the common values are `0.7` (35×) and `0.675` (20×), and `0.0` (40×) is used for non-steered or inheriting records. A 1:1 wheel mapping needs this value, together with the wheel's own rotation and the vehicle's ratio, which is unknown.
- **Steering sub-struct `0xDC92D839`** (46 instances, all under member `0x6777516F` of struct `0x8E179807`) holds:
  - `fMaxSteerAngle +0x00`;
  - `fSteerSpeed +0x04`;
  - `fSteerReturnSpeed +0x08`.

  Steer *speed* and *return speed* are a rate limiter and a self-centring filter that sit between input and wheel angle. A 1:1 wheel has to bypass both or set them very high. Names are by dictionary hash match (§8 V2). The 3-word names carry roughly a 1-in-1,000 per-name false-match risk.
- **`fBrakeSteerAssist`** (`DrivetrainTraction +0xD4`, value `1.0` in 8 of 336 records, otherwise `0.0`) is a **Hypothesis** name, a 3-word match. If it is right, the assist is enabled per vehicle.
- **Control mode** `CONTROL_MODE` RVA `0x0074F3B0` is a 51-B function, V-static. It takes the player, and larp's port of the PS5 logic treats modes `{0, 2, 3}` as "simple". It has 7 callers, one of them the vehicle trigger producer (§8 V4). **Hypothesis:** it is a player control-scheme or assist setting that vehicle code reads. Check whether it changes steering behaviour.
- `DrivetrainTraction +0x10` is `30.0` in all 336 records; its name is unknown. **Hypothesis:** a speed threshold, possibly for steering reduction.

No GTA-V-style "steer reduction with speed" field was found among the resolved names; 497 handling member hashes are still unresolved.

## 4. Vehicle physics state for FFB (Q3)

The runtime layout is **not mapped yet**. What is known: the inputs to the model, which are static data, plus the object chain to reach the vehicle.

### 4.1 Reaching the player's vehicle (V-larp, two independent larp modules agree)

`crates/larp-hle/src/vehicle.rs` and `crates/larp-loader/src/vehicle_notch.rs` reach the player's vehicle two independent ways:

| Step | RVA / offset |
| :--- | :--- |
| Local player ped pointer | `.data` `0x0AB56E38` (`LOCAL_PLAYER`) |
| Ped entity type byte | ped `+0x30` == 3 (vehicle == 2) |
| Ped handle | ped `+0x9C` |
| Ped component map | `.data` `0x0ABBEECC` stride, `0x0ABBEED8` map, `0x0ABBEEE8` pools; component `0x47` = vehicle |
| … or the title's getter | `0x04DD7540` (`PLAYER_VEHICLE`; 2,966 call sites, V-static) |
| In-vehicle flag / vehicle pointer | component `+0x10` bit `0x20` / component `+0x898` |
| Vehicle handle / class byte | vehicle `+0x9C` / vehicle `+0xFA` (class 8 is skipped by the PS5 notch, 9–11 special) |
| Model info → vehicle type | vehicle `+0x20` → `+0x99 & 7` == 5, `+0x1DC` type (aircraft mask `0x62`) |
| Driver check | seat component through registry `.data` `0x0ABBF3B0` (stride `0x238`, slot byte `+0x77`), seat manager `+0x40` |
| Vehicle components by handle | `0x04EC2D10` "component 12" (495 sites), `0x04E24670` "component 17" (1,022 sites); component 17 `+0x5D0`/`+0x5D8` u16 ≠ `0xFFFF` is what larp calls "geared" (meaning **Hypothesis**) |
| Pause / menu gates | `.data` `0x09848C01`, `0x0ABBE2E0`, `0x0ABBE2E1`, `0x07446278` |

The game stores state in an ECS-style component layout: per-entity `u16` slot map plus per-component pools. Per-wheel and physics state probably sits in further vehicle components (**Hypothesis**), so a runtime diff should scan the component pools reachable from the vehicle handle, not only the vehicle object.

### 4.2 Static model data that runtime state is computed from (V-static)

| Data | Where | Why it matters for FFB |
| :--- | :--- | :--- |
| **`CTyreDataSet`** | `common.rpf` XML chunk at `0x00611000` (first 64 KiB inflated: 35 `<Item>`s, e.g. `default`, `PlaneTyre`, `RoadBicycle`) | Slip-curve tyre model: `fPeakSlipAngle` (6.75° default), `fAdhesionLimitAngle`, `fPeakSlipRatio`, `fAdhesionLimitRatio`, `fPeakForceCoefficient`, `fSlidingForceCoefficient`, road/off-road sets, material and wet penalties, `fLoadSensitivity`, `fLoadStability`, tyre temperature (`fOptimumTyreTemp`, `fGripDropOffWithTemp`), puncture/burst grip. **So the game computes per-wheel slip angle, slip ratio and load at runtime (Hypothesis by construction). Those are the inputs for a self-aligning-torque FFB model.** |
| Handling PSO | `data.rpf` `0x1C35B000`, block 79 (1,096 vehicles) – see `docs/vehicle_shatter_and_tuning.md` §4 | `fSteeringLock`, brake/handbrake force, `fDriveBias*`, `fTractionBias`, `fFrontToe`/`fRearToe`, `fWheelMass`, Front/Rear/Centre differential sub-structs, suspension damping and limits, `fAntiRollBarForce`, `fMass`. |
| `CVehiclePerformanceMaps` | `common.rpf` `0x00612000` | `maxGforceSteering`, `maxGforceLateral` per vehicle, for normalising FFB gain. |
| Surface strings | `ROAD_TARMAC_RUMBLE_STRIP`, `ROAD_CONCRETE_RUMBLE_STRIP`, `RUMBLE_STRIP` (harvested strings) | Surface/material types exist by name; runtime surface id per wheel is unmapped. |
| Collision tuning | `common.rpf` `sCollisionEventScannerTuning` (`0x00436000`) | Ped/ragdoll collision thresholds only; no vehicle-impact FFB data seen. |

**Not found (static):** rack force, self-aligning torque, per-wheel suspension compression, wheel speed, RPM, current gear, airborne flag, collision impulse. All need the runtime diff (§9).

## 5. Haptics the game already computes (Q4)

These are the cheapest FFB event sources. All are **V-larp** (hooked and running in the owner's build) unless marked.

| Output | Title entry (RVA) | Payload | Notes |
| :--- | :--- | :--- | :--- |
| Rumble motors + trigger rumble | GameInput `IGameInputDevice::SetRumbleState` (slot `0x50`), larp `set_rumble` | `[low, high, leftTrigger, rightTrigger]` floats `0..1`, sent from the title's input update | Covers every rumble, vehicles included. Trigger levels are Xbox impulse-trigger values. Intercept here: zero code in the title, and it is already larp's. |
| Single-strength rumble emitter | `0x041C5E30` (vtable slot `0x06194E18`, table `0x06194E10` idx 1) → two-motor emitter `0x00C16170` (table `0x065B4C68`) | object `+0x10` f32 strength, `+0x08` id | One scalar "how hard" value before the motor split (larp `ps5_rumble.rs`). Good for an FFB "bump/impact" channel. V-static: slot and function bounds confirmed (§8 V4). |
| Pad effect list (PS5 adaptive triggers, light bar) | pad-class apply `0x00C16250`, vtable slot `0x065F1CF0` (table `0x065F1CC0` idx 6) | list `{ptr, u32 count}` of effect objects: vtable getter → kind, `+0x08` target (0/1 motors, 2 L2, 3 R2, 4 light bar), `+0x10` values | Kinds 2 Off, 3 Feedback, 4 Weapon, 5 Vibration, 7 MultiFeedback, 8 Slope, 9 MultiVibration (`ps5_trigger.rs`). The owner's log saw kinds 0, 1, 2, 3, 7 on targets 0–4. Sent on change, not every frame. |
| Vehicle trigger producer | `0x00D1B510` (1,436 B), called once from `0x00D1AB40` at `0x00D1AB6A`; caller of that: `0x03CC9670` | Per-frame; drives named trigger-effect "sources" (registry at `owner+704`) | On PS5 it gives R2 a car "notch" at 70% throttle; the Xbox build has the data but switches the source off. larp re-adds the PS5 logic. **Hypothesis:** other PS5 vehicle trigger sources (ABS, gear shift, engine) live in the same registry. Helpers: `PROFILE_CHOOSER 0x00D1BC90`, gate `0x00D1BAB0`, find `0x00D1B0B0`, get `0x00D1B010`. |
| `PadHaptics` audio submix | mixer per-group output step `0x04E59960`; mix-group manager `.data` `0x0A924088`; PadHaptics group index `0x0AA36944` (u16) | 48 kHz stereo float, 256 samples/frame per channel (group `+0x670` buffers, `+0x7D0` channel count) | Sounds with effect route 7: haptic *audio* designed for the DualSense actuators (engine, road, impacts – **Hypothesis**; content not classified). The Xbox build builds the group but sends it nowhere. **An envelope follower or band-split on this signal is a ready-made road/engine-texture FFB channel.** |

## 6. Manual transmission (Q5) (V-static)

Handling struct `0x6FDD2F18` (248 B) has 278 instances:

- `+0x10` is the transmission type, enum `0x49A24172`:
  - 0 `Fixed`
  - 1 `FrictionClutch`
  - 2 `DualClutch`
  - 3 `TorqueConverter`
  - 4 unknown hash `0x03E8209F`

  Distribution: 273 `FrictionClutch`, 5 `Fixed`.
- `+0xB8` is `fGearRatios`, an `atArray<float>`. Of the 275 non-empty arrays, 245 start with a negative entry, which is reverse. Example: `[-3.06, 4.03, 2.24, 1.53, 1.15, 0.85, 0.67]` = R + 6 forward.
  - Array lengths: 0–11 entries, plus one 17-entry array.
  - Most common: 7 entries (56), 5 (52), 6 (42) and 2 (42).
- `+0xC8` is an unnamed float array, e.g. `[1.0, 1.0, 1.0, 1.0, 1.05, …, 1.25]`. **Hypothesis:** a per-RPM or per-gear torque scale.
- `+0xD8` is `fFinalDriveRatio`; `-1.0` means unset.
- `+0xA4` is `fSpeedLimiter`; `-1.0` means unset.
- A smaller 56-B struct `0x59CC72B8` (1 instance) also carries `fGearRatios`/`fFinalDriveRatio`.

The engine struct `EngineFluids 0x88D3A1A3` has `fTorqueCurve` (sub-struct at `+0x08`) and `fEngineInertia` (`+0x18`). The harvested string set also contains `fClutchChangeRateScaleUpShift`, `fClutchChangeRateScaleDownShift` and `nInitialDriveGears`, but no handling PSO member carries them.

**What this means.** The simulation models discrete gears with real ratios and a clutch type, so a shifter has something real to drive. Whether the player can select gears is **unknown**: the gamepad has no gear inputs, so the game must choose gears automatically. An H-pattern mod would need either:

- (a) the runtime "current gear / target gear" field (and clutch state), to override the automatic choice; or
- (b) the title's gear-change function.

Neither is located yet.

## 7. Recommended hook points (top 3)

1. **Input: write a virtual gamepad in larp's `GetGamepadState`, then move to a direct vehicle write.** Start with LX = wheel angle ÷ (`fSteeringLock` × steering ratio), RT/LT = pedals. That works today with no title RVAs. Then use the runtime diff (§9) to find the vehicle's steer-input and steer-angle fields and write them per frame after vehicle control runs. That bypasses `fSteerSpeed`/`fSteerReturnSpeed` and any dead zone.
2. **FFB events: intercept the haptics the game already computes.** Three sources:
   - `SetRumbleState` (slot `0x50`; four floats);
   - the single-strength rumble emitter `0x041C5E30` (impact magnitude);
   - the `PadHaptics` submix at `0x04E59960` (road/engine texture as audio).

   All three are already hooked by larp, so extend larp or chain after it rather than double-patching.
3. **FFB physics: a per-frame read of the player's vehicle components.** Use `LOCAL_PLAYER 0x0AB56E38` → ped component `0x47` → vehicle (`+0x898`) → component pools. From those, read per-wheel slip angle, slip ratio and load (the tyre model's inputs, §4.2), speed, steer angle, gear and RPM, and compute aligning torque on the PC side. The call site `0x00D1AB6A` (vehicle trigger producer, per frame, has the player and vehicle in hand) is a proven per-frame vehicle-context tick. larp already detours it.

## 8. Verification

All commands are run from the repo root. Python 3.13 (`py -3.13` on this machine).

**V1: imports and image facts.**
```powershell
python -B tools/exe_inspect.py imports | Select-String GameInput        # GameInput.dll (1 imports)
python -B tools/exe_inspect.py summary | Select-String "ImageBase|SizeOfImage"   # 0x140000000, 0xB06D000
Get-FileHash D:\Games\GTA6\game_scarlett_master.exe -Algorithm SHA256   # E95020B2…8993
```

**V2: handling PSO names and figures.** Save as `D:\GTA6-work\wheel-ffb\verify_handling.py` and run `python -B D:\GTA6-work\wheel-ffb\verify_handling.py tools D:\Games\GTA6\data.rpf`.
```python
import sys, math
from collections import Counter
sys.path.insert(0, sys.argv[1])
import hash_resolver as hr, pso_decode as pd
with open(sys.argv[2], "rb") as f:
    f.seek(0x1C35B000); pso, _ = hr.reassemble_pso_at(f.read(4 << 20), 0)
J = hr.joaat_lit
names = ["fSteeringLock", "fGearRatios", "fFinalDriveRatio", "fMaxSteerAngle", "fSteerSpeed", "fSteerReturnSpeed",
         "fBrakeSteerAssist", "fSpeedLimiter", "FrontDifferential", "RearDifferential", "CentreDifferential",
         "Fixed", "FrictionClutch", "DualClutch", "TorqueConverter"]
where = {}
for sh, sd in pso.structs.items():
    for m in sd.members:
        where.setdefault(m.name_hash, []).append(f"0x{sh:08X}+0x{m.offset:03X}")
for e in pso.enums.values():
    for v, nh in e.values:
        where.setdefault(nh, []).append(f"enum 0x{e.name_hash:08X} value {v}")
for n in names:
    print(f"{n:20s} 0x{J(n):08X} -> {where.get(J(n), ['not found'])}")
root = pd.PsoDecoder(pso).decode_root()
by = {}
def walk(o):
    if isinstance(o, dict):
        by.setdefault(o.get("__type__"), []).append(o)
        for v in o.values(): walk(v)
    elif isinstance(o, list):
        for v in o: walk(v)
walk(root)
h = lambda s: f"0x{J(s):08X}"
tr = by["0x6FDD2F18"]
print("transmission structs (0x6FDD2F18):", len(tr))
print(" type histogram:", sorted(Counter(o["0x44FEBC76"]["value"] for o in tr).items()))
print(" gear-array length histogram:", sorted(Counter(len(o[h("fGearRatios")]) for o in tr).items()))
neg = sum(1 for o in tr if o[h("fGearRatios")] and o[h("fGearRatios")][0] < 0)
print(" arrays whose first entry is negative (reverse):", neg, "/", sum(1 for o in tr if o[h("fGearRatios")]))
print(" example:", tr[2][h("fGearRatios")])
dt = by["0xEDF48412"]
sl = [o[h("fSteeringLock")] for o in dt]
print("DrivetrainTraction structs:", len(dt), " fSteeringLock min/max:", min(sl), max(sl),
      " max as degrees:", round(math.degrees(max(sl)), 1), " zero:", sl.count(0.0))
print(" top values:", Counter(round(x, 3) for x in sl).most_common(5))
print(" fBrakeSteerAssist(+0xD4) values:", sorted(Counter(o[h("fBrakeSteerAssist")] for o in dt).items()))
st = by["0xDC92D839"]
print("steer sub-struct 0xDC92D839:", len(st), " fMaxSteerAngle top:", Counter(round(o[h("fMaxSteerAngle")], 3) for o in st).most_common(4))
```

Output on this dump:

- Every name maps to the struct offset quoted in §3.3 and §6; enum `0x49A24172` values 0–3 = `Fixed`, `FrictionClutch`, `DualClutch`, `TorqueConverter`.
- `transmission structs (0x6FDD2F18): 278`; type histogram `[(0, 5), (1, 273)]`; gear-array lengths `[(0,3),(1,6),(2,42),(3,3),(4,32),(5,52),(6,42),(7,56),(8,22),(9,15),(10,2),(11,2),(17,1)]`; reverse-first `245 / 275`.
- `DrivetrainTraction structs: 336`; `fSteeringLock` min/max `0.0 1.0` (57.3°), zero ×40, top `0.7`×35 and `0.675`×20.
- `fBrakeSteerAssist` `[(0.0, 328), (1.0, 8)]`.
- Steer sub-struct: 46.

Name-match caveat: the names were found by hashing candidate words with `atLiteralStringHash` against the 497 unresolved member hashes. Single- and 2-word names are reliable: about 0.02 expected false matches over 180K candidates. 3-word names (`fMaxSteerAngle`, `fSteerReturnSpeed`, `fBrakeSteerAssist`) are about 1/1,000 each by chance, but each sits next to the confirmed `fSteerSpeed` or `fSteeringLock`.

**V3: `CTyreDataSet`.**
```powershell
python -B tools/rpf9_scan.py xml D:\Games\GTA6\common.rpf --out D:\GTA6-work\wheel-ffb\common_xml --max-mb 0
(Select-String -Path D:\GTA6-work\wheel-ffb\common_xml\CTyreDataSet\*.xml -Pattern "<Item ").Count   # 35
```

**V4: larp's RVAs against the static function and pointer map.** This only checks addresses; it prints no code.
```powershell
python -B tools/exe_addrmap.py callers 0x00D1B510   # 0x00D1B510-0x00D1BAAC, 1 call site 0x00D1AB6A in 0x00D1AB40
python -B tools/exe_addrmap.py callers 0x00D1AB40   # 1 call site 0x03CC9674 in 0x03CC9670
python -B tools/exe_addrmap.py callers 0x0074F3B0   # 51 B, 7 call sites incl. 0x00D1B573 (producer)
python -B tools/exe_addrmap.py callers 0x00C16250   # ptr slot 0x065F1CF0, table 0x065F1CC0 index 6
python -B tools/exe_addrmap.py callers 0x041C5E30   # ptr slot 0x06194E18, table 0x06194E10 index 1
python -B tools/exe_addrmap.py callers 0x00C16170   # 1 call site 0x041C5E66; ptr slot 0x065B4C70, table 0x065B4C68
python -B tools/exe_addrmap.py callers 0x04DD7540   # leaf; 2,966 call sites from 2,721 functions
python -B tools/exe_addrmap.py callers 0x04E24670   # leaf; 1,022 call sites from 893 functions
python -B tools/exe_addrmap.py callers 0x04EC2D10   # leaf; 495 call sites from 463 functions
```

**V5: haptic and rumble strings.**
```powershell
python -B tools/exe_addrmap.py strings --grep "rumble|haptic|vibrat|padshake|ForceFeedback|trigger.?effect|DualSense"
# 2 matches: 0x0677C821 'PadHaptics', 0x067842D7 'audImpulseResponseSound'
```

**V6: GameInput FFB/haptics never called in the owner's last session.** This is evidence from a single session.
```powershell
Select-String -Path D:\Games\Larp\logs\play.log -Pattern "method not implemented"   # no matches
Select-String -Path D:\Games\Larp\logs\play.log -Pattern "first effect of this kind" # 10 lines: kinds 0,1,2,3,7
```

**larp source.** The V-larp items are in larp `main` at `d165fd6`:

- `apps/larp/src/mods.rs`, `apps/larp/src/main.rs`;
- `crates/larp-loader/src/{prepare,vehicle_notch,ps5_rumble,detour}.rs`;
- `crates/larp-hle/src/vehicle.rs`;
- `crates/larp-hle/src/modules/gameinput.rs`, `gameinput/{playstation,haptics,ps5_trigger}.rs`.

## 9. Open questions

The biggest unknown is where the vehicle's runtime input and physics state lives. Nothing static names these fields. The cheapest way to find them is a runtime memory diff in a controlled session, with the owner at the wheel:

- follow the larp chain to the vehicle and its component pools;
- dump them while doing the following, one at a time:
  - steer full left, centre, full right while stopped;
  - the same at speed;
  - throttle only;
  - brake only;
  - handbrake;
  - drive over a kerb or rumble strip;
  - jump;
  - collide.
- Diff the dumps. `tools/state_scan_diff.py` only covers VIctory snapshots, so it would need a larp-side snapshot hook or a small mod that dumps the components. That is a new task.

Fields to find:

- steer input (`-1..1`) and steer angle (rad);
- throttle, brake, handbrake;
- current gear, target gear, clutch;
- RPM;
- per-wheel slip angle, slip ratio, load and compression, surface id, contact flag;
- velocity;
- collision impulse.

Other open questions:

- Where the dead zone and response curve are applied to LX before vehicle control, and whether steering is speed-scaled, and by what.
- What `CONTROL_MODE 0x0074F3B0` values mean and whether a "simple" mode adds steering assist.
- Which other PS5 trigger "sources" exist in the producer's registry (names `0x737E6262` and type `0xBDD7E983` are unresolved).
- What the `PadHaptics` content is while driving (record it with `LARP_HAPTICS_LOG=1` while driving).
- Whether the title ever calls GameInput force feedback (V6 is one session, and may not include driving).
- The rest of `CTyreDataSet` beyond the first 64 KiB chunk, and transmission type value 4 (`0x03E8209F`).
- The vehicle-input dispatch path through script natives, which is out of scope here (see `coord/LOG.md`, T022 blocked).
