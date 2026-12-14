# Wheel input and force feedback: prior art and host APIs

Research date: 2026-12-09. Author: research worker (task_7c6fefe14123).
This is part 3 of the wheel/FFB research set. Parts 1 and 2 cover the game-side hooks and larp's input/output path; this part covers outside prior art and the Windows-side wheel/FFB technology.

## Overview

- The best prior art is ikt's **Manual Transmission & Steering Wheel Support** for GTA V. It reads wheels through DirectInput 8 and writes steering, throttle and brake straight into vehicle memory. It patches out the game's own steering input and countersteer assist, and computes force feedback "from scratch" out of tyre slip, suspension and collision data. [README](https://github.com/ikt32/GTAVManualTransmission/blob/master/README.md)
- One GTA VI wheel project exists as of 2026-12-09: [`ChuangHoward902/wheel-support`](https://github.com/ChuangHoward902/wheel-support). It targets the **ReVIctory/VIctory** runtime, not larp. Its input maps the wheel onto a virtual pad and its FFB uses only canned effects. Its distribution route carries risk (see §2).
- Host API: **DirectInput 8** (used directly, or through SDL3's haptic subsystem, which wraps DirectInput on Windows) covers the most wheels with FFB. Windows.Gaming.Input and GameInput are cleaner APIs, but their device coverage is narrower and worse documented. Vendor SDKs only add extras such as LEDs and TrueForce, and their licences are restrictive.
- The recommended FFB model is computed in our own code, not taken from the title. It is self-aligning torque from front-tyre slip, plus a speed-scaled damper, a stationary centre spring, a road-detail term, collision pulses and a soft lock. The output runs on its own fixed-rate thread (≈100–200 Hz) with slew limiting and hard safety cut-offs.

## 1. Prior art in the same series: GTA V Manual Transmission (ikt)

Repo: <https://github.com/ikt32/GTAVManualTransmission>. Checked 2026-12-09 with `gh repo view`: **archived**, 228 stars, last push 2025-01-10, last commit `74019c8`. The README says development continues on [Patreon](https://www.patreon.com/ikt) (latest public post found: [Manual Transmission 5.7.0](https://www.patreon.com/ikt/posts/manual-5-7-0-119318684)).

**Licence: none.** `licenseInfo` is null. `Licenses/` holds only `DashboardIcons.LICENSE` and `ScriptHookVDotNet.LICENSE`, so the mod's own code is all-rights-reserved. **Take the ideas only. Do not copy its code.**

### 1.1 Architecture

- It is a ScriptHookV `.asi` (`Gears.asi`) plus a companion `WheelSetup.exe` for testing wheel inputs and writing configs ([README](https://github.com/ikt32/GTAVManualTransmission/blob/master/README.md)).
- It runs one script tick per game frame. Input, the steering override and the FFB calculation all happen in that tick ([`Gears/WheelInput.cpp`](https://github.com/ikt32/GTAVManualTransmission/blob/master/Gears/WheelInput.cpp)).

### 1.2 Input API: DirectInput 8

Source: [`Gears/Input/WheelDirectInput.cpp`](https://github.com/ikt32/GTAVManualTransmission/blob/master/Gears/Input/WheelDirectInput.cpp).
- Devices are found with `EnumDevices(DI8DEVCLASS_GAMECTRL, …)`. Several devices can be open at once (for example a wheel, separate pedals and a shifter), and each axis or button is bound by device GUID.
- The FFB device is opened with `SetCooperativeLevel(hwnd, DISCL_EXCLUSIVE | DISCL_BACKGROUND)`. Exclusive access is required for FFB. Background access keeps the wheel working when the window loses focus.
- `Poll()` runs every tick. When it fails, the code calls `Acquire()` again. Hot-plug support was added later, through `USBNotify.cpp` ([issue #50](https://github.com/ikt32/GTAVManualTransmission/issues/50)).
- Logitech rev LEDs are driven with `IDirectInputDevice8::Escape` and a Logitech-specific escape command (`ESCAPE_COMMAND_LEDS`). The Logitech SDK is not linked.

### 1.3 Overriding steering, throttle and brake: memory, not natives

- **Steering:** `VExt::SetSteeringInputAngle(veh, -clamp(effSteer,-1,1))` writes the normalized steering input into the `CVehicle` instance. When the engine is off it also writes the actual wheel angle (`SetSteeringAngle`). The 3D steering-wheel bone is turned to match the real wheel 1:1 ([`WheelInput.cpp` `DoSteering`](https://github.com/ikt32/GTAVManualTransmission/blob/master/Gears/WheelInput.cpp)).
- **Steering ratio:** `effSteer = (AngleMax / AngleCar) * gamma(steer)`, where `AngleMax` is the physical wheel's rotation (900° by default) and `AngleCar`/`AngleBike`/`AngleBoat` is the in-game lock-to-lock range (720/180/360 by default). Each vehicle class therefore gets a sensible ratio, and the soft lock (below) starts where the vehicle's steering runs out.
- **Bypassing the game's steering processing** is done with byte-pattern patches ([`Gears/Memory/MemoryPatcher.cpp`](https://github.com/ikt32/GTAVManualTransmission/blob/master/Gears/Memory/MemoryPatcher.cpp)):
  - "Steer: Steering input": NOPs the game's write of the smoothed pad steering input, giving the script total control.
  - "Steer: Steering assist": a jump patch that disables countersteer/steering assist.
  - "Wheel: Throttle", "Wheel: Brake" and "Wheel: ABS": stop the game from overwriting per-wheel drive force, brake pressure and ABS flags, so the mod can write them itself.
  - Five gearbox patches (shift up/down, clutch at low RPM and at the rev limiter, throttle lift) belong to the custom transmission.
  The patterns are kept per game build (comments such as "Valid for 877 to 1868, in 2060 last byte changed"), and every patch is undone when the mod is disabled. **Lesson:** build-specific patterns broke with each game update ([issue #70](https://github.com/ikt32/GTAVManualTransmission/issues/70), [#148](https://github.com/ikt32/GTAVManualTransmission/issues/148)). Each patch needs a fallback, and the wheel must stay usable (as a stick-mapped wheel) when a patch fails to resolve.
- **Throttle and brake:** written through `VExt::SetThrottleP` / `SetBrakeP` (vehicle memory), with special cases for reversing, burnouts and handbrake. Natives are used only for "button" actions (`PAD::SET_CONTROL_VALUE_NEXT_FRAME` for horn, handbrake, look-behind and camera) ([`WheelInput.cpp`](https://github.com/ikt32/GTAVManualTransmission/blob/master/Gears/WheelInput.cpp)).
- Bikes, quads and boats that have no wheel steering path fall back to a stick-mapped control value with an anti-dead-zone (`SetControlADZAlt`).

### 1.4 FFB model

All forces are in DirectInput units (±10000). Source: [`WheelInput.cpp`](https://github.com/ikt32/GTAVManualTransmission/blob/master/Gears/WheelInput.cpp), functions `calculateSat`, `calculateDamper`, `calculateDetail`, `calculateSoftLock`, `PlayFFBGround`, `PlayFFBWater`.

| Term | Inputs | What it does |
|---|---|---|
| **SAT (self-aligning torque)** | Lateral slip angle of the steered wheels (computed from wheel-bone velocity vs. traction vector); handling `fTractionCurveLateral` (the optimal slip angle); wheel loads; CoM offset; mass; tyre-burst and wet-grip multipliers | Slip is normalized to the optimal slip: it rises 0→1 up to `slipOpt`, then falls to `postOptSlipMin` by 2.5× `slipOpt`, so the wheel goes light at the limit as an understeer cue. A response curve (`FFBProfile`, `ResponseCurve`, normalized for different `fTractionCurveLateral` via `SlipOpt*`) is applied. The result is scaled by **weight transfer** (heaviest steered-wheel load ÷ static front-wheel design load; heavier under braking), by **speed fade-in** (0 at 0.5 m/s to 1 at 2 m/s, because slip is unstable at crawl speed) and by **longitudinal slip** (lightens on lock-up or wheelspin; the increase is lerped at 1.0×frame time to smooth GTA's ABS jerks). |
| **Anti-dead-force / LUT** | `AntiDeadForce` or a LUT file | Adds a minimum force so weak wheels get past their own deadband. It can be replaced with a WheelCheck/[LUT Generator for AC](https://www.racedepartment.com/downloads/lut-generator-for-ac.9740/) calibration curve ([issue #117](https://github.com/ikt32/GTAVManualTransmission/issues/117)). |
| **Damper** (implemented with `GUID_Friction`, not `GUID_Damper`) | Forward speed; wheels-off-ground ratio; tyre burst; grip; engine running | Maps `DamperMax` at 0 m/s down to `DamperMin` at `DamperMinSpeed` (6.4 m/s by default). It is reduced when airborne or on low grip, and doubled with the engine off (no power steering). |
| **Detail** | Front-left vs. front-right suspension compression *speed* | `1000 × DetailMult × (−comp[0] + comp[1])`, clamped to `DetailLim`. This gives bumps, potholes and kerbs that the collision mesh models. |
| **Collision** | Longitudinal acceleration in g | Above a g threshold, a `GUID_Square` periodic effect is played at a magnitude mapped from g × `CollisionMult`. |
| **Soft lock** | Effective steering beyond the vehicle's lock | Past ±1.0 normalized, force ramps toward ±40000 (clamped to ±10000). The damper is set to max when moving *outward* and to 0 when returning, so the wheel is not sticky on the way back. |
| **Airborne / water** | Wheels off ground, boat/aircraft | On the ground, airborne cuts detail to 1/10 and SAT to 1/5 and sets the damper to minimum. Boats use a yaw-rate-based SAT (`calculateSatNonWheel`). |

Output path: `PlayFFBDynamics(constant, damper)` / `PlayFFBCollision`. Each tick sets the params with `SetParameters(DIEP_DIRECTION | DIEP_TYPESPECIFICPARAMS | DIEP_START)` ([`WheelDirectInput.cpp`](https://github.com/ikt32/GTAVManualTransmission/blob/master/Gears/Input/WheelDirectInput.cpp)). **Hypothesis:** setting `DIEP_START` every frame restarts the effect, which can cause small discontinuities on some drivers. Updating with `DIEP_TYPESPECIFICPARAMS` alone (the effect left running) is the documented way to change a running effect ([IDirectInputEffect::SetParameters](https://learn.microsoft.com/en-us/windows/win32/api/dinput/nf-dinput-idirectinputeffect-setparameters)).

### 1.5 Config format

INI files in `ManualTransmission\` ([`stage/ManualTransmission/settings_wheel.ini`](https://github.com/ikt32/GTAVManualTransmission/blob/master/stage/ManualTransmission/settings_wheel.ini)):
- `[FORCE_FEEDBACK]`: `Enable, SATAmpMult, DamperMax, DamperMin, DamperMinSpeed, DetailMult, DetailLim, DetailMaw, CollisionMult, AntiDeadForce, FFBProfile, ResponseCurve, SlipOptMin/Max(+Mult), SATFactor, Gamma, MaxSpeed`.
- `[STEER]`: `ANTIDEADZONE, DEADZONE, DEADZONEOFFSET, SteerAngleMax, SteerAngleCar/Bike/Boat, GAMMA`. `[THROTTLE]` and `[BRAKE]` have `GAMMA, ANTIDEADZONE`.
- Device bindings (by DirectInput GUID) go in `[INPUT_DEVICES]` and in `settings_controls.ini`. There are also per-vehicle config files (`VehicleConfig.cpp`, [issue #49](https://github.com/ikt32/GTAVManualTransmission/issues/49)) that override soft lock and SAT multiplier per model.
- Everything can be edited from an in-game menu. The INI header says "Please use the in-game menu to configure the mod".

### 1.6 Lessons and pitfalls from its issue tracker

- **Lateral-G-based SAT oscillates at speed.** An early version drove FFB from lateral G. That built a feedback loop and the car swayed until the driver grabbed the wheel. More damper only moved the speed at which it started ([issue #7](https://github.com/ikt32/GTAVManualTransmission/issues/7)). The slip-angle SAT above was the fix. **Do not drive SAT from body acceleration.**
- **Xbox-oriented wheels (G920, Thrustmaster TMX)** had FFB effect creation fail in some setups, and ikt considered moving to `Windows.Gaming.Input` ([issue #109](https://github.com/ikt32/GTAVManualTransmission/issues/109), [#17](https://github.com/ikt32/GTAVManualTransmission/issues/17)). G920 FFB needs G HUB installed ([issue #56](https://github.com/ikt32/GTAVManualTransmission/issues/56)).
- **Alt-tab and hot-plug** lost the device or its effects, so devices must be re-acquired and effects re-created ([issue #50](https://github.com/ikt32/GTAVManualTransmission/issues/50): "These DirectInput FFB effects confuse me").
- **Flat-collision surfaces** (rumble strips, cobbles, grass) give no detail force because the collision mesh is flat there. The proposed fix is "canned" material-based effects, which is still open ([issue #137](https://github.com/ikt32/GTAVManualTransmission/issues/137)).
- **Per-wheel calibration matters:** a minimum force and a LUT were added ([issue #117](https://github.com/ikt32/GTAVManualTransmission/issues/117)).
- Users still look for updated builds through other channels ([LCPDFR forum thread](https://www.lcpdfr.com/forums/topic/138860-seeking-guidance-on-using-outdated-manual-transmission-mod-with-steering-wh/)), so plan for version drift.

### 1.7 Other wheel-in-non-wheel-game approaches

- **Telemetry-driven FFB tools.** [irFFB](https://github.com/nlp80/irFFB/wiki/Configuration) reads a game's DirectInput FFB through a virtual vJoy device, or builds force from 60 Hz suspension telemetry. The telemetry path has lower latency but loses high-frequency detail. [TF4ALL](https://www.nexusmods.com/assettocorsa/mods/112) builds the whole steering force from telemetry in supported games. [FFFSake](https://code-monet.github.io/sim-gamer-kit/fffsake) forwards vJoy FFB to a physical wheel. All of these confirm the same pattern: **compute force from physics state in your own code** rather than relying on the game's FFB.
- **SimHub ShakeIt** sends tactile effects to bass shakers and rumble motors, not steering torque ([overview](https://blekenbleu.github.io/pedals/shakeit.htm)). It suits surface and engine rumble as an *optional* UDP telemetry consumer. MT already exports a UDP telemetry packet (`Gears/UDPTelemetry/`).
- **x360ce** ([repo](https://github.com/x360ce/x360ce), active, last push 2026-12-09) translates a DirectInput wheel into an XInput pad. FFB is only the pad's two rumble motors mapped to wheel effects, and steering becomes a stick axis that the game's stick smoothing and assists then process. A 2021 guide used it for a G29 in Cyberpunk 2077 ([blog](https://wapmaxi.blogspot.com/2021/03/pc-only-guide-first-person-driving-in.html)). No dedicated Cyberpunk wheel FFB mod was found.
- **Emulators.** Dolphin passes FFB through for GameCube wheel titles, with a history of regressions ([Batocera wiki](https://wiki.batocera.org/emulators:wheel_games), [Dolphin #10609](https://bugs.dolphin-emu.org/issues/10609)). RPCS3 has a long-standing request for G25/G27 support ([forum](https://forums.rpcs3.net/showthread.php?pid=319376)). Xenia is listed as wheel "not optimized" ([Batocera wiki](https://wiki.batocera.org/emulators:wheel_games)). Emulators can pass through *native* wheel protocols because the original games had wheel FFB. GTA VI on console does not ([SimRacingNation](https://www.simracingnation.com/articles/gta-vi-console-steering-wheel-support-stays-unconfirmed-8557)), so there is nothing to pass through.
- **Roblox [RoWheel Bridge](https://devforum.roblox.com/t/rowheel-bridge-enabling-steering-wheel-force-feedback-in-roblox/3892808)** uses an external helper process that owns the wheel and talks to the game over a local channel. This model is worth considering if in-process DirectInput conflicts with larp's input thread.

## 2. Existing GTA VI wheel/FFB efforts (as of 2026-12-09)

| Project | State | Notes |
|---|---|---|
| [`ChuangHoward902/wheel-support`](https://github.com/ChuangHoward902/wheel-support) | Live. Created 2026-12-02, last push 2026-12-04, 0 stars, 0 forks, GPL-3.0, not a fork | A Rust patch to **ReVIctory** (`runtime-patch/revictory-shvi-and-wheel.patch`, against ReVIctory `631b2ed`) plus an SHVI plugin `wheel_link` (`src/main.cpp`). **Input:** `winmm` `joyGetPosEx`, mapped onto the **virtual pad** (steering → left stick with an anti-dead-zone, pedals → triggers), so the game's stick smoothing and assists still apply. **FFB:** DirectInput on a dedicated `victory-ffb` thread, `DISCL_EXCLUSIVE \| DISCL_BACKGROUND` with a foreground fallback. Two `GUID_Spring` effects (proportional plus a "flat" capped one), a `GUID_Damper`, and a `GUID_Sine` "shake" driven by the title's **XInput rumble** (low motor → 60 ms period, high → 25 ms). No physics-based SAT. `wheel_link` polls `IS_PED_IN_ANY_VEHICLE` and sets the env var `VICTORY_IN_VEHICLE`, which the runtime reads to turn the wheel off on foot. Settings come from `VICTORY_WHEEL_*` env vars, re-read every 0.5 s. Tested on a MOZA R3 only. |
| [`ChuangHoward902/gta6-fov-wheel`](https://github.com/ChuangHoward902/gta6-fov-wheel) | Release v1.0 (2026-12-04), 1 star | ⚠️ **Flag:** ships `GTA6-FOV-Wheel.zip` (98,997,675 bytes) containing a **prebuilt patched `victory.exe`** and plugins from a new, unvetted account (created 2022-09, 0 followers, 11 public repos). Not downloaded or inspected. Treat it as untrusted and only ever build from source. |
| [`ReTerryDavis/ReVIctory`](https://github.com/ReTerryDavis/ReVIctory) | Live, 1172 stars, 256 forks, last push 2026-12-09 | The runtime that the above patches. Stock ReVIctory has no wheel support (per the wheel-support README). |
| [`larpcity/larp`](https://github.com/larpcity/larp) | Live, 13,063 stars, **2,111 forks**, last push 2026-12-09 | `gh search issues` for "steering wheel", "racing wheel", "force feedback", "DirectInput OR GameInput" and "rumble OR vibration OR haptic" found **no wheel/FFB issue or PR**. The only related hits are #862 (DS5 adaptive triggers, closed) and #3861 (asking larp for a C-ABI for mods, open). With 2,111 forks, expect clone repos carrying release binaries: only take builds from the upstream repo. |

Web search found no other GTA VI wheel mod. Press coverage says GTA VI launched without wheel or FFB support on console, and direct-drive users are waiting for PC mods ([SimRacingNation](https://www.simracingnation.com/articles/gta-vi-direct-drive-support-waits-on-pc-mods-3784), [Pro-Gamer.gg](https://pro-gamer.gg/how-to-play-gta-6-with-steering-wheel-on-ps5-guide/)). `gh search repos` for "gta6 steering", "gta vi wheel", "gtavi force feedback", "larp wheel", "gta6 ffb" and "gta6 manual transmission" returned nothing.

**Takeaways from wheel-support:** passing the title's rumble through as a wheel shake is a cheap and useful layer (impacts and kerbs for free). Stick mapping keeps the game's steering assist, so a game-side hook is needed for 1:1 steering. Using an env var as the IPC channel between plugin and runtime works, but a proper shared-memory or C-ABI channel is cleaner (compare larp #3861).

## 3. Host APIs on Windows

| API | Wheel input | FFB effects | Coverage | Notes |
|---|---|---|---|---|
| **DirectInput 8** ([dinput.h reference](https://learn.microsoft.com/en-us/windows/win32/api/dinput/)) | Any HID game controller, with any number of axes and buttons | Constant, Ramp, Periodic (Sine/Square/Triangle/Sawtooth), Condition (Spring/Damper/Inertia/Friction), Custom | **Widest.** Logitech, Thrustmaster, Fanatec, MOZA and Simucube drivers all expose DI FFB. Fanatec says its SDK is *not* needed for FFB, which works through "standard direct input commands" (quoted in search results from Fanatec's SDK FAQ; that FAQ URL now returns 404). | Needs an HWND plus `DISCL_EXCLUSIVE` for FFB. Effects are lost on unacquire (alt-tab or device loss) and must be re-downloaded. COM, legacy, but still shipped in Windows. Used by both MT and wheel-support. |
| **SDL3 joystick + haptic** ([SDL_haptic.h](https://github.com/libsdl-org/SDL/blob/main/include/SDL3/SDL_haptic.h), [SDL_HapticConstant](https://wiki.libsdl.org/SDL3/SDL_HapticConstant)) | `SDL_JOYSTICK_TYPE_WHEEL` exists in `SDL_joystick.h` | `SDL_HAPTIC_CONSTANT, SINE, SQUARE, TRIANGLE, SAWTOOTH*, RAMP, SPRING, DAMPER, INERTIA, FRICTION, LEFTRIGHT, CUSTOM`, plus `GAIN, AUTOCENTER`. `SDL_HAPTIC_STEERING_AXIS` direction. | Same as DirectInput on Windows: the Windows backend is `src/haptic/windows/SDL_dinputhaptic.c`, verified with `gh api repos/libsdl-org/SDL/contents/src/haptic/windows`. Also covers Linux evdev FF (Proton). | Latest release `release-3.4.22` (2026-12-01). A zlib licence; one DLL. `SDL_OpenHapticFromJoystick` ties FFB to the input device. Adds a dependency but gives the same wheel code on Windows and Linux. |
| **Windows.Gaming.Input `RacingWheel`** ([guide](https://learn.microsoft.com/en-us/windows/uwp/gaming/racing-wheel-and-force-feedback), [`WheelMotor`](https://learn.microsoft.com/en-us/uwp/api/windows.gaming.input.racingwheel.wheelmotor)) | Wheel, throttle, brake, clutch, handbrake, pattern shifter, `MaxWheelAngle` | `ConstantForceEffect`, `PeriodicForceEffect`, `ConditionForceEffect`, `RampForceEffect` ([namespace](https://learn.microsoft.com/en-us/uwp/api/windows.gaming.input.forcefeedback)). `WheelMotor` is null if there is no FFB. | **Narrower.** It only enumerates devices that Windows classifies as racing wheels (Xbox/GIP wheels and some HID). The page names no supported models. "No racing wheel currently supports any feedback axis other than that of wheel rotation." | Nice semantic axes (it reports the physical rotation range), but in practice it misses many PC-only DirectInput wheels. Hypothesis, to be tested on hardware. |
| **GameInput (GDK)** ([force feedback](https://learn.microsoft.com/en-us/gaming/gdk/_content/gc/input/advanced/input-forcefeedback)) | Raw HID plus racing-wheel state | Constant, Ramp, Sine/Square/Triangle/Sawtooth, Spring, Friction, Damper, Inertia | Works on PC through GIP or HID drivers. "Installing vendor drivers generally converts them to HID mode." HID FFB is "restricted to the AngularX axis", which is fine for wheels. Capabilities are "limited by the DirectInput API for which they were originally designed". | This is the API the Xbox title itself expects. **Hypothesis:** if larp already implements GameInput for the title, a wheel *could* be surfaced through it, but the title has no wheel path to consume it. Our FFB still has to be our own. The redistributable and runtime version requirements need checking. |
| **Logitech Steering Wheel SDK** ([developer lab](https://www.logitechg.com/en-us/innovation/developer-lab.html)) | It wraps DirectInput ("wraps the wheel's DirectInput controls so you don't have to") | Predefined effects plus custom forces, and LEDs | Logitech only. "G HUB Gaming Software is needed." | No redistribution terms on the page. Wrapper projects either claim permission to bundle the DLL ([pypi](https://pypi.org/project/logitech-steering-wheel/)) or make users fetch it ([LogiDrivePy](https://www.github.com/cengizozel/LogiDrivePy)). **Do not bundle it.** TRUEFORCE (audio-rate haptics, "1ms rate") is a separate, partner-only SDK ([TRUEFORCE](https://www.logitechg.com/en-ca/innovation/trueforce.html)). |
| **Fanatec SDK** | Extended features (LEDs, displays, FullForce) | Not needed for FFB | Fanatec only | Not public: you contact Fanatec and may then get an **NDA** before receiving the SDK (Fanatec FAQ, via search results; the page now 404s). |
| **MOZA Racing SDK** ([page](https://mozaracing.com/pages/sdk)) | HID input capture, device parameters, calibration | Constant, Spring, Damper, Inertia, Friction, Sine | MOZA only. C++ (MSVC 2022, x86/x64) and C#. Integrates with Pit House "SDK version". | Public download (hosted on `cdn.gudsen.vip`). The page shows no licence or redistribution text, so assume no redistribution until the bundled licence has been read. |
| **Thrustmaster** | — | — | — | No public SDK found. Thrustmaster wheels use the standard DirectInput FFB driver (not verified from a Thrustmaster source). |

### 3.1 Which single API?

**DirectInput 8**: either directly through the Rust `windows` crate (as wheel-support does), or through **SDL3 haptic + joystick**, which is DirectInput underneath on Windows. It is the only path that reaches essentially every PC wheel with FFB, from G29/G920 to Thrustmaster, Fanatec, MOZA and Simucube direct-drive, because every vendor ships a DirectInput-compatible FFB driver. Fanatec states this directly. WGI and GameInput are tidier, but their wheel coverage is narrower and undocumented, and they still inherit DirectInput's FFB model. Use vendor SDKs only as optional add-ons, for LEDs, loaded at runtime from the user's own install and never redistributed.

### 3.2 Latency and update-rate expectations

- **Game-side compute rate.** Successful titles compute FFB at the physics rate, not the frame rate. LFS caps its DirectInput "FF Rate" at 100 Hz to match physics and argues for output that does not depend on frame rate ([LFS forum](https://www.lfs.net/forum/post/1949825)). iRacing historically computed FFB at 60 Hz and later produced 360 Hz samples ([Fanatec forum](https://admin.forum.fanatec.com/discussion/comment/119451/)).
- **Practical DirectInput ceiling.** An iRacing developer post (quoted in the forum thread above) says plain `SetParameters` updates top out "around 20–30 Hz" for meaningful high-frequency content, and that a custom-force trick reaches 120–180 Hz. Treat this as a single-source claim. **Hypothesis:** a 100–200 Hz constant-force update rate is achievable on modern drivers. This must be measured per wheel.
- **Driver-to-wheel loop.** One vendor measured a consumer wheel's USB loop at 250 Hz, possibly falling to 125 Hz, and notes that the two-loop design always adds lag ([AccuForce doc](https://www.simxperience.com/slides/slide/why-is-forza-framerate-lower-with-a-dd-wheel-93)). The same page reports that frame rate *drops* in a title when FFB calls block the render thread. **Never call DirectInput FFB from the game or render thread.**
- **Budget.** Expect about 10–20 ms from a physics sample to torque at the wheel with a 100–200 Hz output thread. This is fine for an arcade-sim title. Bumps and impacts should use device-side periodic and condition effects (which run on the wheel's own MCU, typically at 1 kHz) rather than constant-force updates sent from the host. **Hypothesis:** the 1 kHz on-device figure is typical but not verified here.

## 4. Recommended FFB model for GTA VI (arcade-sim)

### 4.1 Effects and their physics inputs

| Effect | DI effect type | Physics inputs (from game-side hooks, see part 1) | Model |
|---|---|---|---|
| **Self-aligning torque** (main force) | Constant force, updated every output tick | Front-wheel lateral slip angle (or wheel velocity vs. heading); the handling's optimal lateral slip (GTA V analogue `fTractionCurveLateral`); front-axle load; speed; tyre grip and wetness; tyre burst | A curve that rises to peak at the optimal slip, then falls off past it (an understeer cue). × load ratio (heavier under braking) × speed fade-in (0→1 over ~0.5–2 m/s) × longitudinal-slip lightening (lock-up or wheelspin). Same structure as MT §1.4. **Never use lateral G** (MT issue #7). Fallback when per-wheel slip is not available: the slip angle of the front axle from body velocity, yaw rate and steering angle. |
| **Damper** | `GUID_Damper` (condition, on-device) | Speed, airborne, grip, engine on | High at a standstill (parking effort), dropping to a minimum by ~6–10 m/s. × (1 − airborne ratio). Engine off ⇒ ×2 (no power assist). |
| **Centre spring when stationary / slow** | `GUID_Spring` (condition, on-device) | Speed, in-vehicle | A spring that fades in below ~1–2 m/s, where the SAT is faded out, so the wheel never goes dead-limp at standstill. Zero above that. |
| **Road detail** | Added into the constant force | Front L/R suspension compression *velocity* | `k × (v_FR − v_FL)`, clamped and high-pass filtered. Gives potholes and kerbs on modelled geometry. |
| **Surface texture** | `GUID_Sine`/`Triangle` periodic (on-device) | Material under each front tyre, speed | A per-material amplitude and frequency table (rumble strip, cobbles, gravel, grass, dirt) with frequency ∝ speed. This covers geometry that the collision mesh leaves flat (MT issue #137). |
| **Collisions** | `GUID_Square` or a short constant pulse | Jerk or Δv spike, lateral and longitudinal, plus impact direction | A short pulse (50–150 ms) signed by the impact side. Its magnitude comes from Δv, not raw acceleration. |
| **Title rumble passthrough** (optional, cheap) | Periodic | The title's XInput rumble motor levels, which larp already receives | wheel-support's approach. Off by default if the physics terms above are available, to avoid double counting. |
| **Soft lock** | Constant force plus damper override | Normalized steer vs. this vehicle's lock | Past the lock, a steep spring toward the lock, a max damper when moving outward and none when returning (MT §1.4). |

### 4.2 Update rate and smoothing

- Run a dedicated **FFB thread at a fixed 200 Hz**, which the user can lower to 60–100 Hz for weak drivers. It reads the latest physics snapshot, published once per game physics step through a lock-free double buffer.
- Interpolate the SAT between physics snapshots. Low-pass the SAT with a one-pole filter (~15–25 Hz cut-off). Low-pass the road detail separately, at a higher cut-off.
- **Slew-rate limit** the total constant force, for example ≤ 25 % of full scale per 10 ms, user-tunable. Rise fast and fall slower to smooth ABS chatter, as MT does with its lerp on longitudinal slip.
- Update running effects with `SetParameters(DIEP_TYPESPECIFICPARAMS)` only. Never use `DIEP_START` per tick. Create effects once and re-create them after an acquire is lost.

### 4.3 Safety

- **Global torque cap:** the user sets a max output (% of device). Hard-clamp it after all terms are summed. Ship with a conservative default (for example 60 %), because direct-drive bases can injure.
- **Zero force (then a ramp back in over ~0.5 s) on:** pause or menus, cutscenes, phone/map UI, on foot, loading or teleport, vehicle change, death or respawn, window losing focus (optional), and any physics snapshot older than ~100 ms (**watchdog**). On unload, crash or exit, stop all effects (`SendForceFeedbackCommand(DISFFC_STOPALL)` or `DISFFC_RESET`) from an exit handler.
- **Spike suppression:** ignore Δv spikes on the first frames after spawn or teleport, and cap per-tick force changes (slew limit) so that a physics glitch cannot slam the wheel.
- **Soft lock** always on, matched to the vehicle's steering lock and the user's set rotation range.
- **Stationary centre spring** so the wheel does not drift or flop when the car is parked.

### 4.4 User-facing settings

Keep the MT parameter set, which has proven workable, with clearer names:
- Device: wheel/pedal/shifter device and axis binding (multi-device), rotation range (degrees), invert per axis, and per-axis dead zone, anti-dead-zone and gamma.
- Steering ratio per vehicle class (car, bike, boat, aircraft) plus per-model overrides.
- FFB: master gain, max torque cap, SAT gain, SAT response curve, damper min/max and fade speed, stationary spring strength, detail gain, surface gain, collision gain, rumble passthrough gain, and minimum force (anti-deadforce) **or** a LUT file (WheelCheck/[LUT Generator for AC](https://www.racedepartment.com/downloads/lut-generator-for-ac.9740/) format).
- Behaviour: FFB update rate, smoothing amount, soft lock on/off, "disable FFB on foot", "keep FFB when unfocused".
- Format: an INI/TOML file that is re-read live, plus an in-game overlay page, editable while driving (both MT and wheel-support found live editing essential). Include a "force test" button (sweep, then centre) for direction and strength checks.

## Verification

All counts, dates and metadata above come from these commands, run 2026-12-09 from this worktree (needs `gh` authenticated; all read-only):

```sh
gh repo view ikt32/GTAVManualTransmission --json description,pushedAt,stargazerCount,licenseInfo,isArchived
gh api repos/ikt32/GTAVManualTransmission/commits?per_page=1 --jq '.[0].sha+" "+.[0].commit.committer.date'
gh api repos/ikt32/GTAVManualTransmission/contents/Licenses --jq '.[].name'
gh api -H "Accept: application/vnd.github.raw" repos/ikt32/GTAVManualTransmission/contents/Gears/WheelInput.cpp | grep -n "calculateSat\|calculateDamper\|calculateDetail\|calculateSoftLock\|PlayFFB"
gh api -H "Accept: application/vnd.github.raw" repos/ikt32/GTAVManualTransmission/contents/Gears/Input/WheelDirectInput.cpp | grep -n "GUID_\|DISCL_\|DIEP_"
gh api -H "Accept: application/vnd.github.raw" repos/ikt32/GTAVManualTransmission/contents/Gears/Memory/MemoryPatcher.cpp | grep -n "Patcher "
gh issue view 7 -R ikt32/GTAVManualTransmission   # likewise 17 49 50 56 70 109 117 137 148
gh repo view ChuangHoward902/wheel-support --json createdAt,pushedAt,stargazerCount,forkCount,isFork,licenseInfo
gh api repos/ChuangHoward902/wheel-support/git/trees/HEAD?recursive=1 --jq '.tree[].path'
gh api -H "Accept: application/vnd.github.raw" repos/ChuangHoward902/wheel-support/contents/runtime-patch/revictory-shvi-and-wheel.patch | grep -n "GUID_\|joyGetPosEx\|DISCL\|VICTORY_WHEEL"
gh repo view ChuangHoward902/gta6-fov-wheel --json createdAt,pushedAt,stargazerCount
gh release view -R ChuangHoward902/gta6-fov-wheel --json assets --jq '.assets[]|.name+" "+(.size|tostring)'
gh api users/ChuangHoward902 --jq '.created_at+" repos="+(.public_repos|tostring)+" followers="+(.followers|tostring)'
gh repo view ReTerryDavis/ReVIctory --json pushedAt,stargazerCount,forkCount
gh repo view larpcity/larp --json pushedAt,stargazerCount,forkCount
gh search issues --repo larpcity/larp "steering wheel" --limit 15   # also "racing wheel", "force feedback", "DirectInput OR GameInput", "rumble OR vibration OR haptic"
gh search repos "gta6 steering"   # also "gta vi wheel", "gtavi force feedback", "larp wheel", "gta6 ffb", "gta6 manual transmission"
gh api repos/libsdl-org/SDL/contents/src/haptic/windows --jq '.[].name'
gh api -H "Accept: application/vnd.github.raw" repos/libsdl-org/SDL/contents/include/SDL3/SDL_joystick.h | grep -n SDL_JOYSTICK_TYPE_WHEEL
gh api repos/libsdl-org/SDL/releases/latest --jq '.tag_name+" "+.published_at'
gh repo view x360ce/x360ce --json pushedAt,stargazerCount
```

Web sources are cited inline. Vendor-page statements (Logitech, MOZA, Fanatec) were read on 2026-12-09. The Fanatec FAQ and `logitechg.com/en-us/developers` returned 404 on that date, so the Fanatec statements rely on the search-engine snippet of that FAQ.

## Open questions

- Which physics values (per-wheel slip, loads, suspension velocity, material) can parts 1 and 2 expose from GTA VI's vehicle structures, and at what rate does the title step vehicle physics?
- Does larp own an HWND we can use for `DISCL_EXCLUSIVE`, and on which thread should DirectInput live? Is an out-of-process "wheel bridge" (RoWheel-style) safer?
- Can steering be written after the title's stick smoothing and countersteer assist (the MT approach), or only as a pad axis (the wheel-support approach)?
- Measure the achievable `SetParameters` rate per wheel (G29/G923, T300, a Fanatec CSL DD, MOZA R-series) before choosing defaults.
- Check whether WGI/GameInput enumerate the common PC wheels as racing wheels with FFB on Windows 11 today.

## Recommendation

Build the wheel layer on **DirectInput 8**, called from a dedicated FFB/input thread inside the larp-side runtime (directly through the Rust `windows` crate, or through SDL3 if Linux/Proton parity matters). It is the only API that gives FFB on essentially every PC wheel without vendor SDKs or licensing problems. Treat vendor SDKs as optional, user-installed extras for LEDs only. On the game side, follow ikt's GTA V Manual Transmission *design*, but reimplement it, because that repo has no licence. Write the normalized steering input after the title's stick smoothing and assist rather than mapping onto the pad stick. Keep the stick mapping (as wheel-support does) as the fallback when a hook fails to resolve. Compute FFB ourselves from front-tyre slip-angle SAT, a speed-scaled damper, a stationary spring, suspension-velocity detail, material-based surface effects, collision pulses and a soft lock. Run it at a fixed ~200 Hz, decoupled from frame rate, with slew limiting, a user torque cap, a stale-data watchdog and zero-force states for menus and on foot. Optionally pass the title's rumble through as an extra shake layer. Do not use or recommend the prebuilt `victory.exe` bundle from `gta6-fov-wheel`. Build any third-party runtime patch from source.
