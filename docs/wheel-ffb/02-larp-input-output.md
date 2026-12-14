# Wheel / FFB research 02: how larp moves controller input and output

Scope: the PC compatibility layer `larpcity/larp`, read at worktree branch
`Kabosune/wheel-ffb-larp-io` (base `d165fd6`). The question is how pad input
and pad output (rumble, DualSense adaptive triggers, light bar, haptics) pass
between the host PC and the title, and where steering wheel, pedal, shifter
and force feedback (FFB) support would fit.

Every claim is tagged:

- **[V]** verified: read in the source at the path given, or seen in the
  owner's `D:\Games\Larp\logs\play.log` (read only), or in `gh` output.
- **[I]** inference: not checked against hardware or the title's code. It
  needs a test before anyone builds on it.

Line numbers are for `d165fd6`.

---

## 0. The short version

- The title is the Xbox Series build. It reads input only through
  Microsoft's **GameInput** API, and larp implements that API itself
  (`gameinput.dll` HLE, `crates/larp-hle/src/modules/gameinput.rs`). larp
  shows the title up to **4 gamepads + 1 keyboard**. It never reports a
  racing wheel, and the GameInput force-feedback methods return `E_NOTIMPL`. [V]
- Host backends: **SDL3** (only when `SDL3.dll` is present; it is loaded at
  run time), else **XInput**, plus a **native Sony HID** reader for
  DualShock 4 and DualSense. There is no DirectInput, no SDL joystick API
  and no SDL haptic API. [V] The owner's install has no `SDL3.dll`, so it
  runs XInput + native PS HID. [V, play.log]
- The title's vehicle feedback reaches larp as: 4 rumble floats per
  `SetRumbleState` (low, high, L-trigger, R-trigger motor); PS5
  trigger-effect objects caught by a hook on the title's pad "apply"; the
  R2 car notch (a larp-loader port of PS5 code); and the `PadHaptics` audio
  submix (stereo float PCM). None of this is steering torque. [V]
- larp already patches the title's code by RVA (larp-loader / `vehicle.rs`),
  so "larp vs game-side mod" is not a hard line. larp can host title hooks
  that are tied to one build hash. [V]
- **No upstream issue or PR mentions wheels, FFB, pedals, G29 or DirectInput
  wheels.** [V, gh search]

---

## 1. Input backend

### 1.1 What the title sees (the GameInput HLE)

| Item | Where | Notes |
|---|---|---|
| `GameInputCreate` (ordinal #1) | `gameinput.rs:1100` (`GameInputCreate`), `module()` `:1664` | The title imports `gameinput.dll` by ordinal. larp answers with a static `Object`. [V] |
| Device kinds | `gameinput.rs:180-181` `KEYBOARD_KIND=0x10`, `GAMEPAD_KIND=0x4_0000`; `kind()` `:672` | Only these two kinds exist. A racing wheel (`GameInputKindRacingWheel`) is never reported. [V] |
| Devices | `PADS=4`, `FALLBACK`, `KEYBOARD` (`:203-206`) | Host slots 0-3, a keyboard stand-in pad, and the keyboard. [V] |
| `DeviceInfo` | `:651`, `Device::new` `:681` | VID/PID are zero, `supported_input` is gamepad, `rumble_motors` is `0x3` or `0xF` (with trigger motors when the PS hooks are on). [V] |
| Reading vtable | `READING` `:1636` | `0xb0 gamepad_state` is implemented. **`0xb8 racing wheel` → `nothing` (0)**, and so are the controller axes, arcade stick and flight stick slots. [V] |
| Device vtable | `DEVICE` `:1544` | `0x30 force feedback`, `0x48 haptics`, `0x58 input sync` → `unsupported::<SLOT>` (logs a warning, returns `E_NOTIMPL`). Only `0x50 set_rumble` is real. [V] |
| Pad state | `PadState` `:234` | `buttons u32`, triggers `0..1`, sticks `-1..1` with up positive. Same layout as `GameInputGamepadState`. [V] |

Did the title ever call the FFB / haptics / sync slots? The owner's
`play.log` contains **0** "method not implemented" lines. [V] So in that
session the title never called GameInput force feedback, and it only uses
gamepad readings + `SetRumbleState`. This fits a title with no wheel
support on Xbox. [I, but strong]

### 1.2 Polling and threads

- `Hub::start` (`gameinput.rs:890`) starts a **poll thread** that runs every
  `POLL = 8 ms` (~125 Hz). Each poll builds a new reading per change and
  keeps a `HISTORY` of 32 readings per device. It also starts a **rumble
  thread** that runs every 8 ms. [V]
- The host source is `script::wrap(host())` (`:1094`). `host()` (`:1084`)
  tries `sdl::start()` and falls back to `host::Host` (XInput). [V]
- `trait Source` (`:379`) has `pad(slot) -> Option<PadState>`, `keys()` and
  `rumbler()`. **This trait is the natural plug point for a wheel source**,
  and `script.rs` (`wrap` at `:334`) already wraps the host source and
  overrides slot 0's sticks and triggers. [V]

### 1.3 Host backends

**SDL3** (`gameinput/sdl.rs`) [V]
- `SDL3.dll` is loaded from `LARP_SDL_PATH` or from next to the exe
  (`Api::load` `:146`). Without it, larp falls back to XInput. The owner's log
  shows: `SDL3.dll not loaded from D:\Games\Larp\bin ...`.
- `SDL_Init(SDL_INIT_GAMEPAD)` only (`:298`). Joystick and gamepad events
  are turned off, and state is read per tick.
- Bound functions (`api!` macro, `:120`): gamepad functions only
  (`SDL_GetGamepads`, `SDL_OpenGamepad`, `SDL_GetGamepadAxis/Button`,
  `SDL_RumbleGamepad`). **No `SDL_GetJoysticks` / `SDL_OpenJoystick` /
  `SDL_GetJoystickAxis`, no `SDL_Haptic*`.**
- One thread, `TICK = 1 ms`. Slots are given in connect order.
- Mapping (`Raw::state` `:356`): stick = `v/32767` clamped to `-1..1`,
  trigger = `v/32767` clamped to `0..1`, y flipped. **No deadzone, no curve.**
  The comment says "titles apply their own".
- Hints set (`HINTS` `:86`): only `SDL_TIMER_RESOLUTION=0`,
  `SDL_NO_SIGNAL_HANDLERS=1` and `SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS=1`.

**XInput** (`gameinput.rs` `mod host`, `convert` `:1740`) [V]
- Stick `i16/32767`, trigger `u8/255`. Raw, no deadzone.

**Native PlayStation HID** (`gameinput/playstation.rs`) [V]
- A scan thread and one reader thread per pad, using Win32 HID
  (`hid_paths` `:1978`, `open` `:1939`). Only Sony VID/PIDs are opened
  (`Sony::of` `:40`).
- Parsing (`parse` `:845`): stick bytes `0..255`, centred at 128, triggers
  `/255`. No deadzone.
- XInput has priority over HID in `Mode::Auto` (`slots` `:1131`).
- The module comment says "other HID pads are `super::generic`'s", but **no
  `generic` module exists** in this tree, so there is no generic HID or
  DirectInput path today.

**Keyboard / mouse** (`gameinput/mouse.rs`, `crate::vehicle`) [V]
- Keyboard driving maps W/S to RT/LT, and only in the driver's seat. Seat
  detection is `vehicle::seat()` (`vehicle.rs:361`, `Seat::{Driver,
  AircraftPilot, Passenger, None}`), which reads the title's entity and
  component state and is gated on the build hash `b99f876b74d4a77f`.
- **That seat read is exactly what a wheel feature needs**, so wheel axes
  only drive steering and pedals while the player is driving.

### 1.4 Could a wheel be used today without code?

- **Through XInput:** no. G29/G923 (PS/PC), T300, Fanatec and Moza show up
  as DirectInput/HID game controllers and not as XInput devices. The
  exception is the Xbox-licensed wheels (G920/G923 Xbox, some Thrustmaster
  TX/TMX), which do show in XInput with steering as the left stick X and
  the pedals as triggers. [I, from public device behaviour] Through larp,
  such a wheel works as a "pad" with full-range steering and pedals mapped
  to triggers, and its rumble motors (if any) get the title's rumble. [I]
- **Through SDL3:** only devices SDL considers *gamepads* get opened. SDL3
  reads the `SDL_GAMECONTROLLERCONFIG` / `SDL_GAMECONTROLLERCONFIG_FILE`
  environment variables itself, so a user mapping such as
  `...,leftx:a0,righttrigger:a2~,lefttrigger:a3~,...` could turn a
  DirectInput wheel into an SDL gamepad. larp would then feed steering to
  left X and pedals to the triggers, raw and linear. [I, untested; needs
  `SDL3.dll` in `bin\` and a real wheel]
  Limits of this route:
  - Separate USB pedals or a separate shifter (Fanatec/Moza/Heusinkveld,
    or a G29 shifter on its own USB) are separate joysticks, so they get
    separate slots. The title probably reads one player pad, so they
    cannot be merged. [I]
  - Whether SDL lets a mapping turn a full-range pedal axis (rest at
    +32767) into a `0..1` trigger correctly needs checking. SDL's `~`
    (invert) and `+`/`-` (half-axis) modifiers exist for this. [I]
  - The wheel would drive the left stick everywhere, including menus and
    on foot. There is no seat gating. [I]
  - Wheel rotation maps linearly onto the stick range, so 900° of rotation
    is the full stick. The title's own vehicle steering response applies on
    top (see §4).

---

## 2. Output backend

### 2.1 Rumble (`SetRumbleState`, device slot 0x50)

- `set_rumble` (`gameinput.rs:1509`) receives `[low, high, left_trigger,
  right_trigger]` floats in `0..1`. It stores `low/high` as u16 into
  `hub.rumble[slot]` (an atomic; the newest value wins) and returns. If the
  PlayStation hooks are enabled, the trigger levels go to
  `playstation::set_levels` (`playstation.rs:449`). [V]
- The rumble thread (`Hub::rumble` `:915`, every 8 ms) calls the source's
  `Rumbler`. [V]
  - SDL: `SDL_RumbleGamepad(low, high, 2000 ms)`, sent again every 1 s
    (`RUMBLE_HOLD_MS` and `RUMBLE_RESEND`, `sdl.rs:47-53`).
  - XInput: `XInputSetState`.
  - PS HID: `playstation::host::rumble` builds an output report.
- Rate: the title calls it from its input update ("from its input update",
  comment at `:1527`), so up to once per frame. larp passes it on at ≤125 Hz
  and drops intermediate values. [V for larp; the title's call rate is I]
- **Trigger motors are dropped** on XInput and SDL ("shortcut" comment
  `:1506`). They only reach a DualSense, as adaptive-trigger vibration
  (`vibration_for_mode` `playstation.rs:482`: mode 0x26, 28-80 Hz,
  force 0-7). [V]

### 2.2 Single-strength rumble curve (title patch)

- `crates/larp-loader/src/ps5_rumble.rs` replaces the title's single-strength
  emitter table entry (`SLOT 0x6194e18`, emitter `0x41c5e30`) with the PS5
  build's split between the large and small motor. After that it goes out as
  normal two-motor rumble. [V]

### 2.3 PS5 adaptive-trigger effects (title hook)

- `playstation::install_hook` (`playstation.rs:577`) swaps the vtable slot
  of the title's pad "apply" (`APPLY_SLOT_RVA 0x65f1cf0` →
  `APPLY_RVA 0xc16250`, checked against the expected value first). [V]
- `apply_hook` (`:651`) runs the original, then `capture` (`:690`) walks the
  effect list `{ptr, count}`. Each object has a vtable type getter, a
  `target` at `+8` (0/1 rumble motors, 2 L2, 3 R2, 4 light bar) and 16
  value bytes at `+0x10`. [V]
- `ps5_trigger::decode` (`ps5_trigger.rs:236`) knows types 2 Off,
  3 Feedback{position,strength}, 4 Weapon{start,end,strength},
  5 Vibration{position,amplitude,frequency}, 7 MultiFeedback[10],
  8 Slope, 9 MultiVibration. [V]
- Rate: "the title sends an effect when it changes, not every frame". Each
  trigger keeps its last effect. [V, comment `:691`]
- Vehicle presets in the source: `VEH_BRAKE_HEAVY` (10-zone resistance
  curve, `playstation.rs:96`). Light bar colours (police lights and the
  like) come from target 4. [V] The owner's log shows effect kinds and
  targets first seen in play (10 distinct "first effect" lines). [V]

### 2.4 R2 car notch (title patch, PS5 code port)

- `crates/larp-loader/src/vehicle_notch.rs` wraps the per-frame vehicle
  trigger producer (`CALL_SITE 0xd1ab6a` → `PRODUCER 0xd1b510`). After the
  original runs, it applies the PS5 rule: the notch profile on source
  `1937662562` for vehicle classes ≠ 8. It reads the vehicle class
  (`vehicle+250`), component 12/17 flags and the throttle (pad object
  `+0x4c`, "right trigger after its dead zone"). [V]
- This is the best evidence that **per-frame vehicle state is reachable from
  larp's hooks**: player → vehicle pointer → class and components. [V]

### 2.5 DualSense haptics (`PadHaptics` audio submix)

- `gameinput/haptics.rs` hooks the mixer's per-group output step
  (`OUTPUT_STEP 0x4e59960`), copies the `PadHaptics` group's 2 channels × 256
  float samples per mixer frame into a ring, and plays them on the
  DualSense's actuator channels through WASAPI. [V]
- On PS5 this submix carries engine, road and impact textures. [I] It is the
  richest vehicle-feel signal larp already captures, and it is a candidate
  source for wheel **vibration/texture** (envelope → periodic FFB effect). [I]

### 2.6 What a wheel could get from these signals

| Signal | Rate | Vehicle meaning | Useful as FFB? |
|---|---|---|---|
| rumble low/high | ≤ per frame, larp 125 Hz | collisions, engine, surface (title-tuned for pad motors) | Yes as **vibration** (SDL `LEFTRIGHT`/`SINE` effect or DI periodic). Not as torque. [I] |
| trigger motor levels | same | gas/brake rumble | Pedal vibration on Fanatec/Moza pedals at most. [I] |
| trigger effect objects | on change | brake resistance curve, R2 notch | Could feed active pedals. No steering use. [I] |
| PadHaptics PCM | audio rate | road texture, impacts | Envelope → vibration/texture effect. [I] |
| — | — | **self-aligning torque, tyre slip, steering angle, speed** | **Not available.** Has to come from game-side vehicle physics reads. [V that no such signal exists in larp; I that the game has the fields] |

**Can larp forward these as FFB today?** No. There is no DirectInput, no
`SDL_Haptic*` and no GameInput FFB implementation. [V] With SDL3, though,
`SDL_RumbleGamepad` on a wheel that SDL opened as a gamepad through
DirectInput may already turn into a DirectInput periodic effect, because
SDL's DirectInput joystick driver implements rumble with a force-feedback
effect. [I, check against SDL source / hardware] That gives a "buzz" only,
with no centring spring or torque.

---

## 3. Extension points

| Mechanism | Where | Fit for wheel/FFB |
|---|---|---|
| **`mods\` DLL/ASI loader** | `apps/larp/src/mods.rs` `load_mods` `:279`; folders `<root>\mods`, `bin\mods`, `%LOCALAPPDATA%\larp\mods`; `LARP_NO_MODS=1` | **Yes, without forking.** Any DLL is loaded in-process early (`load_all` `:345`, called from `main.rs:275`). A wheel DLL could run its own DirectInput/SDL device thread and hook the title image (build `b99f876b74d4a77f`). It **cannot** call into larp's gameinput HLE: no exported API (#3861 asks about a C-ABI for mods). It would have to hook title code or patch the HLE vtables in memory, which is fragile. [V loader; I for the rest] |
| `controls.ini` / `options.ini` / per-title `settings.ini` | `settings/file.rs`, `mouse.rs` config loader | Where wheel settings belong (rotation, gamma, deadzone, FFB gain). AGENTS.md lists new `LARP_*` env vars as a non-goal. [V] |
| `LARP_INPUT_SCRIPT` | `gameinput/script.rs` | Proves a `Source` wrapper can override slot 0 sticks/triggers. It is not a runtime plug-in. [V] |
| `SDL_GAMECONTROLLERCONFIG` env | read by SDL itself | No-code mapping of a single-device wheel to a gamepad (§1.4). [I] |
| F10 menu live settings | `settings/menu.rs`, `look.rs` | A UI home for wheel gain/rotation. [V exists] |
| Title patches by RVA | `larp-loader` (`detour.rs`, `callhook.rs`), `vehicle.rs` | The mechanism larp already uses for vehicle features. A wheel's "game-side" parts could live here too, upstream-able if tied to the build hash. [V] |

Upstream (`gh`, read only, 2026-12-09) [V]:
- `--search wheel`, `"force feedback"`, `FFB`, `"racing wheel"`, `G29`,
  `Logitech`, `DirectInput`, `pedal`: **no issue or PR about steering
  wheels or FFB.** The hits are the mouse wheel, the weapon wheel and
  DualSense features.
- Related: #3566 (native Windows GameInput host backend, would see some
  wheels), #2421 (Xbox impulse triggers through SDL3), #731 / #2759 (more
  SDL3 use), #3703 (opt-in analog vehicle throttle from the mouse wheel),
  #4329 (smooth keyboard steering), #3861 (C-ABI for mods), #1168
  ("can't steer cars", KBM).
- Per AGENTS.md, a wheel PR would map to `goal:input-audio-ux`, should
  avoid new `LARP_*` env vars, and needs a regression test.

---

## 4. Steering semantics

- larp gives the title **raw linear** stick values with no deadzone (XInput
  `convert`, SDL `Raw::state`, PS `parse`). [V] Everything after that is the
  title's: the pad object's deadzone (`vehicle_notch` reads the trigger
  "after its dead zone" at pad `+0x4c`), stick → vehicle steer input, speed
  sensitive steering, and steering smoothing / assist. [V that a title
  deadzone exists; I for the rest, based on how earlier titles of this
  engine behave]
- larp can pre-shape the stick (inverse deadzone, gamma, rotation →
  stick range). That can cancel the title's **deadzone** and **response
  curve**, but **not time smoothing (rate limiting) or speed-sensitive
  steering**: those are applied after input, inside vehicle control. [I]
- Bypassing that needs a game-side hook: write the vehicle's steer target
  or angle directly (the way GTA V-era wheel mods do, by hooking vehicle
  control and writing steering angle, throttle, brake and gear). The
  `vehicle_notch` / `vehicle.rs` approach (RVA hooks, build-hash gating,
  reading player → vehicle → components) shows larp can host such a hook,
  but nobody has found the steering fields for this build yet. [I]
- Shifter: the title has no manual gearbox exposed to the pad. [I] An
  H-shifter can only be buttons (for example handbrake/horn) unless a
  game-side gearbox mod exists.

---

## 5. Recommendation

**In larp (host side, device I/O):**
1. A **wheel `Source` wrapper** in `crates/larp-hle/src/modules/gameinput/`
   (a new `wheel.rs`, wrapped like `script::wrap`: `wheel::wrap(script::wrap(host()))`).
   - Extend the `sdl.rs` `api!` table with the SDL **joystick** functions
     (`SDL_GetJoysticks`, `SDL_OpenJoystick`, `SDL_GetJoystickAxis/Button`,
     `SDL_GetJoystickName/GUID`), so wheels, separate pedals and shifters
     open by name or GUID without gamepad mappings.
   - Config in `controls.ini` `[wheel]` (no new env vars): device names or
     GUIDs, axis numbers, invert, rotation degrees → stick lock, deadzone,
     gamma, pedal ranges, button → pad bit table.
   - Override slot 0's `left_x`, `right_trigger` and `left_trigger` **only
     while `vehicle::seat() == Driver`**. Outside the driver's seat, leave
     the pad alone (or map wheel buttons only).
   - Unit tests for axis shaping and pedal normalisation (required by
     AGENTS.md).
2. A **basic FFB channel** using SDL haptic (`SDL_INIT_HAPTIC`,
   `SDL_OpenHapticFromJoystick`):
   - a **centring spring** (`SDL_HAPTIC_SPRING`) with a fixed or configured
     gain, so the wheel is not limp;
   - **vibration** from the title's rumble: when the wheel slot is active,
     send `low/high` from `Hub::rumble` to an `SDL_HAPTIC_LEFTRIGHT` or
     `SINE` effect, scaled by an FFB gain.
   This needs no title knowledge and reuses the existing 8 ms rumble thread.
3. Optional later step: the envelope of the `PadHaptics` submix
   (`haptics.rs` ring) → road-texture vibration.

**Game-side (larp-loader-style hooks, build-hash gated, or a `mods\` DLL):**
- Bypassing steering smoothing / speed-sensitive steering (direct steer
  angle).
- Real FFB: self-aligning torque from tyre slip, lateral g, surface and
  speed, which needs reads of vehicle physics. The spring stiffness should
  follow speed.
- Manual gearbox / H-shifter, clutch.
- Higher fidelity uses: brake resistance from trigger effects to active
  pedals.

**Smallest larp change that gets a wheel driving with basic FFB:** about
300-500 lines in one PR (`goal:input-audio-ux`):
1. `sdl.rs`: bind the joystick and haptic functions, and init
   `SDL_INIT_GAMEPAD | SDL_INIT_HAPTIC`.
2. New `gameinput/wheel.rs`: a `Source` wrapper that reads the configured
   joystick axes into slot 0 `left_x`/`right_trigger`/`left_trigger`, gated
   on `vehicle::seat() == Driver`, with config from `controls.ini [wheel]`.
3. In the same module: a constant spring effect, plus the title's rumble
   `low/high` forwarded as a left/right vibration effect with a gain.
It requires `SDL3.dll` (the owner's install has none today; larp already
documents dropping it into `bin\`). It touches no shader or cache code,
so it is `Cache: NONE`.

Before writing code, test on hardware (cheap):
- (a) With `SDL3.dll` in `bin\` and a hand-written
  `SDL_GAMECONTROLLERCONFIG` for the wheel, does the car steer and do the
  pedals work through the existing gamepad path? This answers §1.4 with no
  code.
- (b) Does larp's existing `SDL_RumbleGamepad` already vibrate that wheel?
- (c) Turn on debug logging for `input: device callback registered` and
  confirm the title only registers for the gamepad/keyboard kinds (never
  racing wheel `0x...`).
