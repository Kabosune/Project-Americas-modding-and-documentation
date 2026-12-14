# Steering wheel + force feedback for GTA VI on PC: study

> **Status: untested in-game.** Built and unit-tested offline only; nothing here has been run against the game yet. Project on hold as of 2026-12-09.

Read this first. It combines three research notes in this folder:

- [01-game-side-recon.md](01-game-side-recon.md): what the game exposes. Gives addresses for the Xbox `1.0.2.1` build.
- [02-larp-input-output.md](02-larp-input-output.md): how larp moves pad input and output. From larp at `ca9f3f5`, based on `d165fd6`.
- [03-prior-art-and-host-apis.md](03-prior-art-and-host-apis.md): other projects, Windows wheel APIs, and an FFB model.

The details and their evidence are in those notes. This page gives the decisions. Date: 2026-12-09.

## 1. Summary

**Can it be done? Yes, in stages.** Each stage is useful on its own.

- **Input is easy.** The game only knows an Xbox pad. larp already turns host devices into that pad, so a wheel can be added the same way. Steering goes to the left stick X and the pedals to the triggers.
- **Basic FFB is easy.** It needs no game knowledge:
  - a centring spring;
  - a damper;
  - vibration from the rumble the game already sends.
- **"Real" steering and real FFB are harder.** The game smooths and filters stick steering. There are rate and return-speed fields in the handling data, plus a dead zone. Real FFB (self-aligning torque from tyre slip) needs live vehicle physics values that nobody has located in memory yet. The game has them, because it runs a slip-angle tyre model. Finding them needs one runtime "memory diff" session with the owner driving.
- **An H-shifter is plausible.** The game simulates real gearboxes: 278 transmission records with per-car gear ratios, mostly "FrictionClutch" type. There are no gear controls on a pad, so the game shifts for you. A shifter needs the runtime gear field found first.

What the owner gets at each stage:

| Phase | You get | Rough size |
|---|---|---|
| 0 | A tool that finds the vehicle's steer, throttle, gear, RPM and slip fields in memory. No feature for players yet. | 1–2 weeks |
| 1 | Wheel and pedals drive the car (only in the driver's seat). Centre spring, damper, and the game's rumble felt as wheel vibration. | ~1 week, ~500 lines in larp |
| 2 | 1:1 steering. The wheel angle sets the car's steering directly, with no stick smoothing, plus a soft lock at the car's real lock. | 1–2 weeks |
| 3 | Physics FFB: tyre-slip self-aligning torque, road detail, kerbs, collisions, airborne. | 2–4 weeks, most of it tuning |
| 4 | H-shifter and clutch pedal (sequential paddles first). | 1–3 weeks, highest risk |

Sizes are for one experienced developer and assume Phase 0 finds the fields. They are guesses, not measurements.

## 2. Recommended architecture

Split the work by what each side is good at.

- **larp** owns devices: reading the wheel, sending forces, the settings UI.
- **A game-side mod DLL** owns game knowledge: vehicle memory reads and writes at build-specific addresses.

The two talk through one small block of shared memory.

```
 host devices                    larp.exe process
 ┌──────────┐   SDL3 joystick   ┌───────────────────────────────────────────┐
 │ wheel    │ ────────────────▶ │ larp: wheel Source (gameinput/wheel.rs)   │
 │ pedals   │                   │   poll 8 ms → title's pad slot 0 (LX,RT,LT)│
 │ shifter  │ ◀──────────────── │ larp: FFB thread 200 Hz (SDL3 haptic)     │
 └──────────┘   SDL3 haptic     │   spring/damper/vibration + physics torque │
                                │          ▲ reads             │ writes      │
                                │   shared memory "wheel link" (seqlock)     │
                                │          │ writes            ▼ reads       │
                                │ mod DLL (Larp\mods\wheelmod.dll)           │
                                │   hook in vehicle update (game thread):    │
                                │   read vehicle state → snapshot            │
                                │   write steer / throttle / brake / gear    │
                                └───────────────────────────────────────────┘
```

### 2.1 In larp, upstreamable and with no game addresses

This follows note 02 §5.

- **Wheel `Source`.** It wraps the existing host source the way `script::wrap` does. It reads wheel, pedals and shifter as SDL3 *joysticks*, by name or GUID, and can read several devices at once. It maps them onto pad slot 0, **only while `vehicle::seat()` is `Driver`**. larp already has that seat check.
- **Shaping.** Rotation range to stick range, dead zone, anti-dead-zone, gamma, and pedal normalisation. Configured in `controls.ini [wheel]`, with no new `LARP_*` variables, per larp's AGENTS rules.
- **FFB thread.** A fixed ~200 Hz thread that owns the SDL3 haptic device:
  - a constant force, updated each tick, carries the physics torque;
  - spring and damper conditions run on the wheel itself;
  - a periodic effect carries the vibration.

  It applies the safety rules in §4.
- **Rumble passthrough.** The game's `SetRumbleState` low and high levels, which larp already receives, are scaled into a vibration effect. That gives impacts and bumps with no game knowledge.
- **Wheel-link consumer.** If the shared block exists and is fresh, larp reads the vehicle snapshot for FFB and lets the mod take steering. Otherwise it falls back to pad mapping with spring, damper and rumble.

### 2.2 In the mod DLL, build-specific (`Larp\mods\`, a Rust cdylib in its own repo)

- **Wait for the image.** larp loads mods *before* it maps the game. The mod waits for the module named `larp-image-<hash>.dll` and checks the build. The base is relocated, so the mod adds it to every RVA.
- **A per-frame hook on the game thread, at the vehicle-control update.** That function is not found yet; Phase 0 finds it. The hook does two jobs:
  - writes a vehicle snapshot: speed, steer angle and lock, per-wheel slip, load and compression, surface, gear, RPM, contact and airborne flags, collision Δv;
  - applies wheel-owned values: the normalised steer input written *after* the game's smoothing, plus throttle, brake and the gearbox in Phase 4.
- **Reaching the vehicle.** It uses the chain from note 01 §4.1: `LOCAL_PLAYER` `0x0AB56E38`, then ped component `0x47`, then `+0x898` to the vehicle, then the vehicle's component pools.

### 2.3 Why the split, and the conflicts between the notes

1. **SDL3 vs raw DirectInput.** Note 03 recommends DirectInput 8 "directly, or via SDL3". Note 02 recommends SDL3, because larp already loads it. **Decision: SDL3 joystick + haptic.** SDL3 uses DirectInput underneath on Windows, so it reaches the same wheels. It also handles acquire and re-acquire and works under Proton.

   One catch, found in note 02 §1.3 and the larp docs: when `SDL3.dll` starts, SDL becomes the *pad* source, and larp's native DualSense reader (adaptive triggers, light bar) is switched off. The wheel module must start SDL's joystick and haptic subsystems **without** making SDL the pad source. If that can't be cleanly separated, fall back to DirectInput through the `windows` crate. It's the same API underneath and has no DLL dependency.
2. **Device code in the mod vs in larp.** The prior GTA VI project (`wheel-support`) put devices in the runtime and game state in a plugin, joined by an environment variable. GTA V's Manual Transmission put everything in one `.asi`. **Decision:** devices in larp, game state in the mod, joined by shared memory. Reasons:
   - larp has no mod API (#3861 is still open);
   - a mod DLL can't reach larp's pad pipeline without fragile vtable patching;
   - larp already has the window, seat check, config and F10 menu;
   - the larp part carries no game addresses, so upstream can accept it.
3. **Who owns the hook points (from note 01 §2).** larp already patches two places:
   - the pad-effects vtable slot `0x065F1CF0`;
   - the call site `0x00D1AB6A`, the per-frame vehicle trigger producer.

   The mod **must not** patch either one. It takes its own hook at the vehicle-control update found in Phase 0, and only reads larp's outputs. If the mod ever needs those exact sites, the change goes into larp's code instead, so one owner chains the hooks.
4. **Stick mapping vs direct steering.** Note 02 and the existing GTA VI project map the wheel to the stick; note 03 and GTA V's Manual Transmission write steering into the vehicle. **Decision: both.** Stick mapping is Phase 1 and stays as the fallback whenever the mod is missing or its build check fails. The direct write is Phase 2.
5. **FFB source.** Note 02 offers the game's rumble and `PadHaptics` signals; note 03 says to compute force from physics. **Decision:** compute the torque ourselves (note 03 §4). Use the game's signals only as an optional texture and vibration layer, off by default once physics FFB works, so effects aren't counted twice.

### 2.4 Threads and rates

| Thread | Rate | Work |
|---|---|---|
| Game thread (mod hook) | once per vehicle update; frame or physics rate, unknown | Publish the snapshot. Apply the steer, throttle, brake and gear writes. No blocking calls. |
| larp poll thread (existing) | 8 ms (125 Hz) | Read wheel axes, shape them, fill pad slot 0, publish wheel axes to the link. |
| larp FFB thread (new) | fixed 200 Hz, user-lowerable | Read the newest snapshot, interpolate, filter, slew-limit, cap, update the running effects. Never runs on the game or render thread. |
| larp rumble thread (existing) | 8 ms | Rumble levels to the FFB thread's vibration term. |

**The wheel link** is a versioned, fixed-size struct in a named file mapping (`Local\larp-wheel-link-v1`), written with a sequence counter (a seqlock). It has two halves:

- larp → mod: wheel angle, pedals, gear selector, clutch, "wheel active".
- mod → larp: vehicle snapshot, timestamp, build id.

Both sides treat data older than ~100 ms as absent.

## 3. Phased plan

Every phase ends with a test the owner can feel or see.

**Phase 0: find the fields (runtime memory diff).**
- Build a small diagnostic mod DLL. It follows the vehicle chain and, on a hotkey, dumps the vehicle object and its component-pool entries to `D:\GTA6-work\wheel-ffb\snaps`.
- Add a "vehicle" mode to `tools/state_scan_diff.py`. Today it reads VIctory snapshots only.
- Script the driving actions:
  - steer full left / centre / right, stopped and at speed;
  - throttle only, brake only, handbrake;
  - shift up through the gears;
  - a kerb, a jump, a crash.
- Find the function that writes the steer field. Narrow it down with a hardware write-watch in the diagnostic DLL, then confirm it statically with `tools/exe_addrmap.py` caller and callee maps.
- *Exit:* each of these has a documented offset with a re-runnable verification:
  - steer input, steer angle;
  - throttle, brake, handbrake;
  - current gear, RPM, speed;
  - per-wheel slip angle, slip ratio, load and compression;
  - contact and airborne flags.

  Also needed: one candidate hook point in vehicle control, and the dead-zone and speed-scaling behaviour of stick steering measured.

**Phase 1: wheel as a pad, plus basic FFB (larp only).**
- First, test without code (note 02 §5): put `SDL3.dll` in `bin\` with an `SDL_GAMECONTROLLERCONFIG` mapping, and see whether the wheel already steers and vibrates.
- Then build the wheel `Source`, the FFB thread with spring, damper and rumble vibration, the safety rules, and the `controls.ini [wheel]` settings, with unit tests.
- *Exit:* the owner drives a lap with the wheel and pedals. The wheel centres when stopped and vibrates on impacts. It goes limp on pause, menus and on foot, and the pad and keyboard still work outside the car.

**Phase 2: 1:1 steering + soft lock (mod + wheel link).**
- The mod writes the normalised steer *after* the game's smoothing:
  - `steer = wheel_angle ÷ (vehicle lock × ratio)`;
  - the lock comes from `fSteeringLock` in radians (typically 0.7 rad ≈ 40°);
  - default ratios per vehicle class, as in note 03 §1.3.
- If that write isn't enough, also patch out the game's own write, the way GTA V's Manual Transmission does.
- Add a soft lock at the vehicle's lock.
- *Exit:* a slow full-lock turn shows the steering bone and front wheels tracking the wheel without lag or self-centring. The soft lock hits at the car's real lock. Removing the mod falls back to Phase 1 cleanly.

**Phase 3: physics FFB.**
- Self-aligning torque from front-tyre slip, peaking at the tyre's optimum slip. `CTyreDataSet` gives `fPeakSlipAngle` 6.75° for the default tyre. **Never derive the torque from lateral g.**
- A speed-scaled damper, a stationary spring, road detail from suspension-compression velocity, a surface-texture table, collision pulses from Δv, and airborne fade.
- *Exit:* the wheel goes light at the grip limit and on ice or wet, kerbs and potholes are felt, and crashes kick the wheel the right way. There is no oscillation at speed hands-off for 10 s. The torque cap and the watchdog are tested by killing the game mid-corner: the force must drop to zero.

**Phase 4: shifter and clutch.**
- First, find out whether the game exposes a manual gear request. If it does, H-pattern gates and paddles write the target gear, and the clutch pedal drives the clutch state.
- If it doesn't, patch the automatic shift logic (the Manual Transmission approach). That is the riskiest work, because it's build-specific.
- *Exit:* the owner launches in 1st, shifts through the gears with the H-pattern, stalls or bogs on a bad clutch release (if the game models it), and nothing is left broken when the mod is unloaded.

## 4. Risks and unknowns

- **Build-specific addresses.** Every game address is for the Xbox `1.0.2.1` image (larp build id `b99f876b74d4a77f`). A game or dump update breaks Phases 2–4 until they are re-found.
  - Use pattern scans with expected-byte checks, as larp does.
  - Disable the mod on a mismatch and fall back to Phase 1.
  - Keep the larp part free of addresses.
- **PS5 vs Xbox dump.** The PS5 dump has different addresses. All larp behaviour above is the Xbox build's. larp ports some PS5-only logic, such as the R2 notch and the rumble curve, into the Xbox build. Don't mix the two dumps' addresses.
- **larp upstream acceptance.** The wheel `Source` and FFB PR (`goal:input-audio-ux`) has a fair chance upstream. Nobody has asked for wheels yet, but the change carries no game addresses and adds no env vars. The wheel-link consumer is more debatable. Fallback: keep a small fork branch and rebase it.
- **The SDL3 vs DualSense conflict.** See §2.3 point 1. Until it is solved, owners with a DualSense lose adaptive triggers while SDL3 is loaded.
- **Online and anti-tamper.** larp runs single-player offline only. The mod patches game memory and must stay single-player. No multiplayer, anti-cheat or DRM work, per AGENTS.md.
- **Hardware coverage.** Logitech G29/G923 (DirectInput), Xbox-licensed wheels (G920/TMX had FFB creation failures in the GTA V mod, and G920 needs G HUB), Thrustmaster, Fanatec and Moza direct drive all differ:
  - FFB update rates vary per driver; 20–30 Hz claims exist, so measure;
  - separate pedals and shifter mean several devices;
  - only the owner's wheel can be tested here.
- **Game behaviour unknowns.**
  - Where the stick dead zone and speed-sensitive steering apply.
  - What `CONTROL_MODE` (`0x0074F3B0`) means.
  - Whether the player can choose a gear at all.
  - Whether the title ever calls GameInput FFB. One logged session says no, but it may not have included driving.
- **Safety.** These are hard requirements; direct-drive bases can hurt hands:
  - a user torque cap, applied last, defaulting to about 60%;
  - a slew-rate limit;
  - zero force, with a ~0.5 s ramp back, on pause, menus, cutscenes, phone or map, on foot, loading or teleport, vehicle change, death, and stale data (>100 ms watchdog);
  - stop-all on exit and crash, with an exit handler and SDL haptic stop or DirectInput `DISFFC_STOPALL`;
  - spike suppression after spawn or teleport;
  - FFB calls never on the game or render thread.

## 5. Safety flags from prior art

- **Do not use `ChuangHoward902/gta6-fov-wheel` v1.0.** It ships a ~99 MB zip with a **prebuilt patched `victory.exe`** and plugins, from a new account with no followers. It was not downloaded or inspected. Treat it as untrusted.
- **Build from source only.** That covers any third-party runtime patch, including `wheel-support` (GPL-3.0, ReVIctory-based, readable as a reference). larp has 2,111 forks, so take larp builds only from the upstream repo.
- **GTA V Manual Transmission (ikt) has no licence.** Use its design ideas only, never its code. Don't bundle vendor SDK DLLs (Logitech, Fanatec, Moza).

## 6. What the owner needs to decide or provide

1. **Which wheel, pedals and shifter you own**, with model and connection. That sets what can be tested, and whether it is Xbox-licensed (XInput) or DirectInput.
2. **Fork or upstream.** Do you want the larp part proposed upstream, or kept on your own larp branch? Upstream means following larp's PR rules: tests, no new env vars, `controls.ini` config.
3. **Where the mod DLL's code lives.** Options: a new repo, `fireball-mods`, or a crate inside your larp fork. This research repo stays documentation-only by its rules.
4. **Do you still play with a DualSense?** If yes, the SDL3 coupling has to be solved before Phase 1 ships (§2.3 point 1).
5. **Time for one Phase 0 session at the keyboard**, about 1 hour of scripted driving, so the memory diff can find the vehicle fields.
6. **Your torque-cap default and comfort level**, especially for a direct-drive base.
7. **Scope of Phase 4.** Is a manual gearbox wanted, given it is the highest-risk and most build-specific part?
