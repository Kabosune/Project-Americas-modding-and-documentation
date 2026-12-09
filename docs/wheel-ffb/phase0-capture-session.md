# Wheel + FFB, Phase 0: the capture session

> **Status: untested in-game.** Built and unit-tested offline only; nothing here has been run against the game yet. Project on hold as of 2026-12-09.

## Overview

This is the script for one session at the keyboard, about an hour, that gives the data needed to find the car's steering, pedal, gear, RPM, speed and per-wheel fields in memory. It is Phase 0 of [00-study.md](00-study.md) §3.

What you do: install a small diagnostic mod, drive one car through 20 short scripted actions, and press a key at each one. The mod copies the car's memory to files on `D:\GTA6-work`. Then you uninstall it. An analysis tool compares the files afterwards; you don't need to do anything with them.

The three parts:

| Part | Where | What it does |
| :--- | :--- | :--- |
| `wheelprobe.dll` (mod) | source `mods/wheelprobe/`, built to `D:\GTA6-work\wheel-ffb\wheelprobe-target\x86_64-pc-windows-msvc\release\wheelprobe.dll` | On a key press, copies the player's car (the vehicle object, its components and the objects they point at) to `D:\GTA6-work\wheel-ffb\snaps\session-<time>\`, tagged with the action's name. |
| `tools/state_scan_diff.py vehicle` | this repo | Compares the copies action by action and ranks where each value lives. |
| this page | | The script you follow. |

**What the mod does not do.**

- It never writes game memory and never patches game code. It doesn't touch the two places larp already hooks (`0x065F1CF0`, `0x00D1AB6A`).
- It only reads through `ReadProcessMemory`, so a missing car or a stale pointer just means "nothing captured" (low buzz), not a crash.
- It first checks that the game is the Xbox `1.0.2.1` build larp maps as `larp-image-b99f876b74d4a77f.dll`. If it isn't, it writes `REFUSED` in its log and does nothing else for the rest of the session.
- It only copies read-write data memory (heap objects), never code, and never follows pointers back into the game image.
- The optional write-watch (part 5) is **off** unless you switch it on in the ini file.

## 1. Before you start (5 minutes)

1. **Close the game and larp.**
2. **Back up your larp install.** Copy the whole `D:\Games\Larp` folder somewhere safe (for example `D:\Backups\Larp-before-wheelprobe`). Installing the mod only adds one folder, but keep a backup anyway, so you can always put things back exactly as they were.
3. **Save your game** in a safe place. Step 18 crashes the car on purpose.
4. Pick the spot. You need, close together:
   - a quiet, flat, straight road with room to speed up;
   - a kerb or rumble strip;
   - a small ramp or a crest you can jump;
   - a wall or a solid object you can hit at moderate speed.
5. Pick **one ordinary four-wheeled car** and use it for the whole session: not a bike, boat or aircraft. If you change car halfway, the steps from the other car are thrown away.

## 2. Install the mod (5 minutes)

Installing is your call; nothing has been copied into `D:\Games` for you.

1. Create the folder `D:\Games\Larp\mods` (it doesn't exist yet).
2. Copy `D:\GTA6-work\wheel-ffb\wheelprobe-target\x86_64-pc-windows-msvc\release\wheelprobe.dll` into it.
3. Optional: put a file `wheelprobe.ini` next to the DLL to change settings (§6). Without it the defaults are used.
4. Start the game the way you always do.
5. Once you're in the game, open `D:\GTA6-work\wheel-ffb\snaps\wheelprobe.log` in Notepad. You should see these two lines:
   - `... build 1.0.2.1 confirmed`
   - `ready: F7 = capture next step, F9 = step back, F11 = write-watch (disabled) ...`

   If you see `REFUSED`, stop here and send the log (§4). The mod is idle and the game is unaffected.

## 3. The script (about 30–40 minutes)

**Keys.** They only work while the game window has focus.

| Key | Does |
| :--- | :--- |
| **F7** | Capture the next step. |
| **F9** | Step back one: the next F7 redoes the previous step. The last take of a step is the one that counts. |
| F11 | Write-watch on/off. Only used in part 5. |

**Beeps.**

1. After F7 you get a short countdown: 3 beeps for "hold" steps, 2 for "event" steps.
2. A **high beep** means recording has started.
3. A **rising double beep** means the step is done.
4. A **long low buzz** means nothing was captured, usually because you're not in a car. Stay where you are and press F7 again.

**How to do a step.**

- **Hold steps** (record for 0.6 s): get the car into the state first. Press F7 and keep holding it in that state until the double beep.
- **Event steps** (record for 4–8 s): get ready, press F7, and start the action **at the high beep**.

"Steer full left" means the stick all the way left, or holding your steer-left key. Use full movements: no half-steering, no half-throttle, except in step 8.

Do the steps in this order. The log prints the next step after each capture, if you want to check where you are.

| # | Press F7, then… | Kind | What you must be doing while it records |
| --: | :--- | :--- | :--- |
| 1 | `idle_stopped` | hold | Sitting in the driver's seat, engine running, car stopped, **no input at all**. |
| 2 | `steer_left_stopped` | hold | Stopped, steering **full left** (hold it). |
| 3 | `steer_centre_stopped` | hold | Stopped, steering released, wheels straight. |
| 4 | `steer_right_stopped` | hold | Stopped, steering **full right** (hold it). |
| 5 | `steer_centre_stopped` | hold | Stopped, steering released again. |
| 6 | `handbrake_stopped` | hold | Stopped, holding the **handbrake** (on an Xbox-style pad: A), nothing else. |
| 7 | `reverse_slow` | hold | Rolling **backwards** slowly in a straight line. |
| 8 | `cruise_straight` | hold | Driving straight at a steady medium speed, light throttle, no steering. |
| 9 | `full_throttle` | hold | Driving straight, **throttle fully down**. |
| 10 | `coast` | hold | Still moving straight, **all pedals released** (rolling). |
| 11 | `brake_moving` | hold | Still moving, **brake fully on** (press F7 while you still have some speed). |
| 12 | `handbrake_moving` | hold | Moving slowly, holding the **handbrake**, no steering. |
| 13 | `steer_left_moving` | hold | Moving at low–medium speed, steering **full left** (driving in a circle). |
| 14 | `steer_right_moving` | hold | Same speed, steering **full right**. |
| 15 | `accelerate_from_stop` | event, 8 s | Car stopped and straight. At the high beep, **full throttle** straight ahead and keep it down the whole 8 s, so the car shifts up through several gears. |
| 16 | `kerb` | event, 4 s | A few metres before a kerb or rumble strip. At the high beep, drive over it at moderate speed. |
| 17 | `jump` | event, 5 s | Lined up with the ramp or crest. At the high beep, drive at it so the car is in the air for a moment and lands within the 5 s. |
| 18 | `crash` | event, 4 s | Facing a wall at a short distance. At the high beep, drive into it at moderate speed. |
| 19 | `idle_stopped` | hold | Car stopped, no input (the same as step 1, to check the result). |
| 20 | `steer_left_stopped` | hold | Stopped, steering full left (the same as step 2). |

**If something goes wrong.**

- A step went wrong (you let go too early, or the jump missed): press **F9** once, get ready again, and press **F7**. Only the last take of a step is used.
- Pressing F7 after step 20 captures extra steps labelled `extra`. Those are harmless and ignored.
- The game crashes or you have to quit mid-session: just restart. The mod starts a new `session-<time>` folder and begins again at step 1. Do all 20 steps in one session.

When step 20 is done, play on or quit as you like.

## 4. Send the data back

Everything is in `D:\GTA6-work\wheel-ffb\snaps\`:

- `wheelprobe.log`: one line per capture, including warnings such as "the player does not look like the driver";
- `session-<time>\`: one pair of files per sample, `snap_00001.bin` + `snap_00001.json`, and so on.

**Same PC (the usual case).** Leave the folder where it is. Tell the analyst (or the agent) the name of the `session-<time>` folder that has all 20 steps. Nothing has to be copied.

**Another PC.** Right-click the `session-<time>` folder and choose *Compress to ZIP file*. Copy the zip and `wheelprobe.log` over, and unzip them into `D:\GTA6-work\wheel-ffb\snaps\` on the analysis machine. The files are copies of game memory: treat them like other game data, and don't post them publicly.

What the analyst then runs:

```powershell
py -3.13 -B tools/state_scan_diff.py vehicle D:\GTA6-work\wheel-ffb\snaps\session-<time> --list --json
```

## 5. Optional second round: find the code that writes the steer field

Only do this once the analyst has a candidate from the diff, for example "steer input is `veh+1A4`". It finds the game function that writes that value: the hook point for Phase 2.

1. Close the game. Next to the DLL, create or edit `D:\Games\Larp\mods\wheelprobe.ini`:
   ```ini
   watch_enabled = 1
   watch_target = veh+1A4   ; the field name exactly as the diff printed it
   watch_len = 4
   watch_seconds = 10
   ```
2. Start the game and get into the same kind of car in the driver's seat.
3. Press **F11**. A long beep means the watch is on.
4. Steer left and right a few times for 10 s.
5. The watch turns itself off: a low beep. F11 also stops it early.
6. The result is `snaps\session-<time>\watch_01.json`, and the log prints the top addresses (`rva_after ...`). Send them back as in §4.
7. Close the game and set `watch_enabled = 0` again, or delete the ini.

**How it works.** It uses a CPU debug register (hardware breakpoint) on every game thread. It doesn't write memory or patch code. The game may stutter slightly while it's on. If anything misbehaves, set `watch_enabled = 0`.

**What the result means.** A data breakpoint fires just *after* the write, so each `rva_after` is the instruction following the store. The analyst then finds the function that contains it with `tools/exe_addrmap.py`.

## 6. Settings (`wheelprobe.ini`, all optional)

| Key | Default | Meaning |
| :--- | :--- | :--- |
| `out_dir` | `D:\GTA6-work\wheel-ffb\snaps` | Where the log and session folders go. |
| `key_capture` / `key_back` / `key_watch` | `F7` / `F9` / `F11` | Change them if the game or larp uses these keys. `F1`–`F24`, `INSERT`, `HOME`, `END`, `PAGEUP`, `PAGEDOWN`, `PAUSE`, `NUMPAD0`–`NUMPAD9`, or a virtual-key number such as `0x76`. larp itself uses F5, F6, F8 and F10. |
| `beep` | `1` | `0` silences the beeps. You then have to time steps by the log. |
| `vehicle_bytes` | `0x2000` | How much of the vehicle object to copy. |
| `component_bytes` | `0x4000` | Cap per vehicle component. |
| `follow_depth` | `2` | Levels of pointers followed from the car (0–3). |
| `follow_bytes` | `0x400` | Bytes copied per followed object. |
| `max_regions` | `384` | Cap on copied objects per sample. |
| `watch_enabled` | `0` | Part 5 only. |
| `watch_target` | (empty) | Field as the diff names it, `<region>+<hex offset>`, e.g. `veh+1A4`, `c0C+40`, `veh+100>+18`. |
| `watch_len` | `4` | 1, 2, 4 or 8 bytes; the address must be aligned to it. |
| `watch_seconds` | `10` | Auto-off time (1–120). |

Lines the mod can't use are listed in the log as `ini line ignored`.

## 7. Remove the mod

1. Close the game.
2. Delete `D:\Games\Larp\mods\wheelprobe.dll` and `wheelprobe.ini`, if you made one. Delete the `D:\Games\Larp\mods` folder too if it is now empty.

That's all: the mod changes nothing else. To switch every mod off for a single run without deleting anything, larp honours the environment variable `LARP_NO_MODS=1` (see [01-game-side-recon.md](01-game-side-recon.md) §2). If anything seems off afterwards, restore the backup from §1 step 2.

## 8. Snapshot format and how the diff ranks fields

**Files.** Each sample is `snap_<seq>.bin`, the regions' bytes back to back, plus `snap_<seq>.json` with format `wheelprobe_vehicle/1`:

- `seq`, `step`, `label`, `sample`, `samples`, `interval_ms`;
- `t` (seconds since the session started) and `wall_time_unix`;
- `image_base`, `build`, `vehicle`, `vehicle_handle`, `driver`, `in_play`;
- `components`: `[id, addr, size]` entries;
- `regions`: `{name, addr, size, offset, fault}` entries.

**Region names** are paths from the car, so the same name means the same object in every sample:

- `veh` is the vehicle object;
- `pc47` is the player's vehicle component (`0x47`);
- `c0C` is vehicle component `0x0C`;
- `veh+1A8>` is the object that the pointer at `veh+0x1A8` points to;
- `veh+1A8>+10>` is the object the pointer at `+0x10` in *that* object points to.

**How the chain is walked** (larp `crates/larp-hle/src/vehicle.rs`, read at `d165fd6`). All offsets are for build `1.0.2.1`; the RVAs are added to the runtime image base.

1. `LOCAL_PLAYER` (`.data` `0x0AB56E38`): the ped, entity type byte `+0x30` == 3, handle `+0x9C`.
2. Ped component `0x47`: taken from the ped component tables (stride `0x0ABBEECC`, map `0x0ABBEED8`, pools `0x0ABBEEE8`). Flag `+0x10` bit `0x20`, vehicle pointer `+0x898`, type byte == 2. larp's fallback, component `0x46` `+0xDA0`, is also tried.
3. Vehicle components: from the registry `0x0ABBF3B0` + type × `0x238`, where stride is `+0x14`, map `+0x20` and pools `+0x30`.
4. Driver check: the seat slot byte `+0x77`, then the seat manager `+0x40`, then the ped pool `0x0ABB6918`.

**How fields are ranked.** For every changing 4-byte word (read as f32 and as a small i32), byte and bit, `state_scan_diff.py vehicle` builds the per-action means. It then scores each field for each target:

| Target | What the score looks for |
| :--- | :--- |
| `steer_input` | Left / centre / right gives −1 / 0 / +1, the same stopped and moving; bonus for \|full\| ≈ 1. |
| `steer_angle` | The same sign pattern; bonus for \|full\| 0.2–0.97 (radians, like `fSteeringLock`) and for less lock when moving. |
| `throttle`, `brake`, `handbrake` | ≈1 in their own action, ≈0 when released, inside 0..1. |
| `gear` | Small integer; steps up by one during `accelerate_from_stop`; lower in reverse. |
| `rpm` | Above zero at idle, higher at full throttle, drops at each upshift. |
| `speed` | ≈0 in every stopped action, clearly non-zero moving, rising during `accelerate_from_stop`. |
| `wheel_slip_angle` | Flips sign between left and right turns at speed; small when steered while stopped. |
| `wheel_slip_ratio` | ≈0 stopped and cruising; large when braking, at full throttle or on the handbrake. |
| `wheel_load` / `wheel_compression` | Steady at rest, a transient over the kerb and in the jump that settles again. Load drops to ≈0 in the air. Size separates them: load in newtons, compression ≤ 2. |
| `airborne` | One value in every hold step, another for a stretch of the jump. |
| `collision` | Constant in every hold take, changes only in the crash. |

Per-wheel targets get a bonus when the same field repeats in sibling objects (pointers 8 bytes apart) or at a fixed stride. A region missing from, or unreadable in, any sample is left out (`--list` shows which).

## Verification

Run from the repo root. Rust comes from `%USERPROFILE%\.cargo\bin` (stable, target `x86_64-pc-windows-msvc`). Python is 3.13.

**V1. The DLL builds, and its unit tests pass.**

```powershell
cd mods/wheelprobe
cargo build --release      # -> D:\GTA6-work\wheel-ffb\wheelprobe-target\x86_64-pc-windows-msvc\release\wheelprobe.dll
cargo test --release       # test result: ok. 14 passed
```

The tests cover:

- the build check, which accepts the 1.0.2.1 header facts and refuses a changed TimeDateStamp, SizeOfImage or `.data` section, and other `larp-image-*` names;
- every `.data` global the probe reads lies inside `.data`;
- the vehicle chain on a fake memory map, including a null player, a null or unmapped vehicle pointer, unmapped or null component tables, and an invalid handle;
- reads of null, non-canonical, unmapped and freed addresses returning "unreadable" instead of faulting, and code memory not counted as data;
- the hardware write-watch end to end in the test process: 5 writes from another thread give 5 hits at 1 RIP, and writes after disarm aren't recorded and don't crash;
- the ini parser, the action table numbering and the sidecar format.

**V2. The build check refuses the wrong image.** This reads larp's cached prepared images; it only reads.

```powershell
D:\GTA6-work\wheel-ffb\wheelprobe-target\x86_64-pc-windows-msvc\release\buildcheck.exe (Get-ChildItem D:\Games\Larp\cache\images\larp-image-*.dll).FullName
# ACCEPT  larp-image-b99f876b74d4a77f.dll
# REFUSE  larp-image-2d3fbea0ca5034e7.dll / -45d7eba75627fecc / -cb71456919aada87 / -f2a1938cf34f2ba6: another build
D:\GTA6-work\wheel-ffb\wheelprobe-target\x86_64-pc-windows-msvc\release\buildcheck.exe --headers-only D:\Games\GTA6\game_scarlett_master.exe
# ACCEPT  game_scarlett_master.exe
```

A wrong image renamed to the expected name is also refused on its headers. Copy `larp-image-2d3fbea0ca5034e7.dll` to a scratch folder as `larp-image-b99f876b74d4a77f.dll` and run `buildcheck` on the copy: you get `REFUSE ... TimeDateStamp 0x69c6a87b (want 0x6af783d4); SizeOfImage 0xde000 ...`.

**V3. The DLL in a real process, without the game.** A Python process maps a larp image with `LoadLibraryExW(..., DONT_RESOLVE_DLL_REFERENCES)`, so no image code runs, then loads `wheelprobe.dll` from a scratch folder whose `wheelprobe.ini` sets `out_dir` to that folder. Results, in `wheelprobe.log`:

- with `larp-image-2d3fbea0ca5034e7.dll` mapped: `REFUSED: title image larp-image-2d3fbea0ca5034e7.dll is another build ... wheelprobe stays idle.`;
- with `larp-image-b99f876b74d4a77f.dll` mapped: `build 1.0.2.1 confirmed` and the `ready: F7 ...` line;
- with no image: it stays at `waiting for the title image`.

In all three runs the host process kept running.

**V3b. No write or patch calls in the mod's own code.**

```powershell
Select-String -Path mods/wheelprobe/src/*.rs,mods/wheelprobe/src/bin/*.rs -Pattern "WriteProcessMemory|VirtualProtect|VirtualAlloc"   # no matches
py -3.13 -B tools/exe_inspect.py imports D:\GTA6-work\wheel-ffb\wheelprobe-target\x86_64-pc-windows-msvc\release\wheelprobe.dll
```

The only mentions of `0x065F1CF0` and `0x00D1AB6A` are in a doc comment saying they are left alone. The DLL imports no `WriteProcessMemory`. Its one `VirtualProtect` import comes from the statically linked MSVC runtime (`+crt-static` in `.cargo/config.toml`, so the player needs no VC++ redistributable). The mod's source never calls it.

**V4. Diff ranking on synthetic snapshots.**

```powershell
py -3.13 -B -m unittest tests.test_state_scan_diff_vehicle -v   # Ran 6 tests, OK
```

The test writes a fake 20-step session in the wheelprobe format, 201 samples. Known fields sit among timers, a position, random floats, random bytes, a counter and a noisy steering decoy. Every target must rank its planted field first:

- `veh+10` steer input, `veh+14` steer angle;
- `veh+18` throttle, `veh+1C` brake, `veh+20` handbrake, `veh+21` gear;
- `veh+22.b2` airborne;
- `veh+24` RPM, `veh+28` speed, `veh+2C` collision counter;
- wheel objects `+0` load, `+4` compression, `+8` slip angle, `+C` slip ratio.

The test also checks that the four wheels are grouped (`x4`), that a redone step keeps only its last take, and that a region present in only one sample is left out. The existing `tests.test_state_scan_diff` and `tests.test_help` still pass.

## Open questions

- **Hypothesis:** six samples over 0.6 s are enough for the hold steps. The game smooths steering, so "full left" must have settled before the high beep; the 3-beep countdown is for that.
- **Hypothesis:** per-wheel physics lives within two pointer levels of the vehicle or its components. If the diff finds steering but no wheel fields, rerun with `follow_depth = 3` (and possibly a larger `max_regions`).
- The mod reads while the game thread writes, so one sample can mix two frames. That's fine for ranking, but not a frame-exact snapshot. Phase 2's in-game hook will read on the game thread.
- The in-play check (`in_play` in the sidecar) skips larp's map-screen test. The owner shouldn't capture with the map or a menu open.
- Not tested on hardware or in the game: the key handling, the beeps, the write-watch inside the game, and the real chain to a real vehicle. Session one is the test. If the log says `NOT captured: ...` while you're clearly driving, send the log: the reason string names the failed link.
