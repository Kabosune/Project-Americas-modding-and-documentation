# Mission Replay: the Larp side (study)

Study notes for a "Mission Replay" page in Larp's in-game menu: pick a story
mission, start or replay it, jump to any of its checkpoints. This covers only
the Larp side. The mission/checkpoint catalog and how the title starts and
restarts missions are separate studies in the gta6-modding repo.

- Source read: this branch (`main` at `d165fd6`). The installed build
  (`D:\Games\Larp`, LarpCity v1.3.0-rc.1, `BUILD.txt` commit `a6a5cf9`) is 220
  commits ahead of it. I fetched that commit and diffed the files that matter here:
  `gameinput.rs`, `modules/mod.rs` and `settings/menu.rs` are identical. `mods.rs`
  differs (ViceHook support, see §1.4), and so does `settings/extra.rs`
  (unrelated `controls.ini` and NVIDIA shader-heap rows).
- I did not launch the game, and I wrote nothing under `D:\Games`.
- Tags: **[source]** means confirmed in code at the cited line. **[upstream]** means
  stated in a larpcity/larp issue or PR. **[assumed]** means not verified.

## TL;DR

1. **Larp has no trainer or mod menu of its own.** "The trainer" in Larp
   means three things:
   - `LARP_TRAINER=1`, which only maps a 4 KiB page that a *third-party* menu
     (Z-ROX) uses to borrow the pad buttons;
   - the `mods\` DLL/ASI loader;
   - the F10 **settings** overlay.

   The owner's install sets `LARP_TRAINER=1` (`bin\launch.ps1:48`), but no
   `mods\` folder exists in `Larp\`, `Larp\bin\` or `%LOCALAPPDATA%\larp\`, so
   **no mod menu is loaded today**. Issue #4214 describes the same setup as
   "shared page only, no mod menu loaded".
2. **Larp has no game-script primitives.** It cannot call natives, read or write
   script globals or locals, start or kill script threads, teleport, spawn,
   change time, or fade. The whole layer is HLE (Xbox OS APIs), GPU, and a
   short list of build-specific detours, each with a narrow purpose.
3. **The cheap building block Larp *does* own is the save store.** Saves are
   plain folders on the host, written by Larp's own `XGameSave` code under one
   lock. A file-level snapshot or restore of a save slot needs no reverse
   engineering. This is the same thing the owner already does by hand: there
   are `saves 1 six stars`, `saves 2 bigfoot and acid`, ... folders beside
   `saves`.
4. **Upstream will not take this.** A bundled mod menu was declined (#3133),
   and game-content features are a non-goal (`AGENTS.md` §3). Build it in the
   fork (Kabosune/larp) or as an out-of-tree `mods\` DLL.
5. Proposal (§5):
   - **Phase 1:** a Mission Replay page whose checkpoints are save-slot
     snapshots. It works without knowing any title internals.
   - **Phase 2:** when the gta6-modding studies give us the title's
     mission-start and checkpoint functions, add direct "start mission" and
     "jump to checkpoint" actions. They would run on the in-game tick hook
     Larp already has.

---

## 1. Where the menu and trainer live, how they draw, how input reaches them, how to extend them

### 1.1 The F10 settings overlay (Larp's only in-game menu) [source]

- **Module:** `crates/larp-hle/src/settings/menu.rs`. Header `:1-6`: "The
  settings menu over the game: toggled with F10, driven by a pad's d-pad or
  left stick, A and B and the shoulders, or by the keyboard's arrows, Enter,
  Escape, Tab and the page keys … Drawn by `larp_gpu::overlay`."
- **Siblings:**
  - `settings/look.rs`: the "new look" renderer, 1,828 lines.
  - `settings/extra.rs`: start-option rows kept in the menu's own file or in
    `controls.ini`.
  - `settings/share.rs`: settings export and import.
  - `settings/file.rs`: `settings.ini`.
  - The modules are declared in `crates/larp-hle/src/settings.rs:21-25`.
- **Menu actions** are bitflags (`menu.rs:18-32`): `UP DOWN LEFT RIGHT CONFIRM
  BACK PREV_PAGE NEXT_PAGE TOGGLE FIRST_PERSON RESET RESET_ALL`.
- **Tabs are hard-coded:** `PAGE_COUNT = 3`, `TAB_PICTURE = 0`,
  `TAB_CONTROLS = 1`, `TAB_UNTESTED = 2` (`menu.rs:98-101`).
  - Picture and Untested rows come from a static table in
    `crates/larp-game/src/settings.rs`. There, `enum Page { Picture, Untested }`
    is at `:153`, and each row is a `Target` (`:27-63`): either a field of the
    title's graphics-settings block or one of the layer's own options.
  - `on_page()` (`menu.rs:258`) filters that table by page.
  - Controls has its own row type (`menu.rs:110-138`) and its own renderer
    (`show_controls`, `:1102`).
- **Drawing:**
  - `show()` (`menu.rs:1234`) picks either the new look
    (`look::show`, `look.rs:965`) or `show_classic()` (`:1242`).
  - Both build a `larp_gpu::overlay::Panel` out of `Row`s and `Span`s, with a
    `Tone` and a `Band`.
  - They hand it to `larp_gpu::overlay::show(panel)` (`crates/larp-gpu/src/overlay.rs:205`)
    or to `show_painted(painter)` (`:211`). `hide()` is at `:216`.
  - The overlay is drawn into Larp's own back buffer at present, so it is
    visible with frame generation on. Mod windows are not (#4643, see §1.4).
- **Input path:**
  - `gameinput::poll()` (`crates/larp-hle/src/modules/gameinput.rs:928-958`)
    reads the host pads and keys.
  - It calls `menu_input()` (`:536`), which turns them into menu bits. F10 is
    VK `0x79` → `TOGGLE` (`:478`), and View+Menu also toggles (test at `:612`).
  - It then calls `settings::menu::input_with_state(held, pad_buttons, raw_vks)`
    (`menu.rs:363`).
  - When that returns `true`, **the title gets no pad or keyboard input** for
    that poll (`gameinput.rs:954`, `blocked`). After the menu closes, held
    inputs stay swallowed for up to 2 s (`Swallow`, `menu.rs:45-80`, #1254).
- **Adding a page or entry:**
  - Only by changing Rust code and rebuilding Larp. Add a tab constant, bump
    `PAGE_COUNT`, then add a renderer branch in `show_classic` and in
    `look::show`, and an `act_on_*` branch for input.
  - The existing tabs are all "option = value" lists. Nothing in them
    supports an action row that runs a command and nothing else.
  - The UI strings are localized through `larp_core::i18n` and
    `locales/*.json`. A new page's strings need keys there, and `AGENTS.md`
    requires every locale file to stay valid JSON.
- **No route that avoids a rebuild:**
  - There is no Lua or JS scripting, and no ini-driven menu entries.
  - The only data-driven parts are `settings.ini` and `controls.ini` values,
    and the menu's own start-options file.

### 1.2 `LARP_TRAINER=1`: the Z-ROX shared page [source]

- **The switch:** `crates/larp-hle/src/modules/mod.rs:76-91` (`trainer()`,
  trimmed parse, PR #1046). `DARNER_TRAINER` is also accepted.
- **The page:** `gameinput.rs:1921-2004` (`mod menu_share`), "Ported from Darner /
  Zettrox's `cgbj-controller-hold.patch` (Z-ROX), GPL-3.0".
  - It maps 4 KiB at the fixed address `0x5A52_4F58_0000` ("ZROX").
  - Layout: `{magic, version, buttons, menu_open, heartbeat}`, all `u32`
    atomics.
- **Each poll** (`gameinput.rs:936-944`): Larp writes the host's pad buttons
  into the page. While the menu writes `menu_open = 1` and keeps changing its
  `heartbeat`, Larp holds back D-pad, A, B, LB and RB from the title. A
  heartbeat older than 1 s ends the hold.
- **What it is:** an input-sharing contract and nothing more. **The menu itself
  is an external DLL.** Larp contains none of its drawing or game logic.
- **Docs:** `docs/controls-and-input.md:136-143` and
  `docs/environment-variables.md:104`.

### 1.3 The `mods\` loader [source]

- **Code:** `apps/larp/src/mods.rs:279-336` (`load_mods`). It runs
  `LoadLibraryW` on every `.dll` / `.asi` found in these folders, in this
  order, deduplicated by file name:
  - `<larp-root>\mods`
  - `<exe-dir>\mods`
  - `%LOCALAPPDATA%\larp\mods`
- **Disable:** `LARP_NO_MODS=1`.
- **When it runs:** `load_all()` (`:345`) is called once at startup, before the
  title runs.
- **No API is exported to mods.** The loader only calls `LoadLibraryW` on each
  file; it exports no functions for mods to call and has no callbacks.
  - RFC PR #1895 (`docs/modding-api.md`, open) proposes a versioned C ABI with
    `on_title_mapped` and `on_frame` callbacks. Its security section says "no
    game/save access through the API".
  - Issue #3861: a maintainer advised against even a 7-function settings
    C-ABI until "maintainers explicitly approve a mod-ABI design".

### 1.4 ViceHook (installed build only) [source @ `a6a5cf9`, upstream]

- **Loader change:** the installed v1.3.0-rc.1 `mods.rs` adds
  `ASI_HOSTS = ["vicehook.dll"]`. The `.asi` files beside `ViceHook.dll` are
  left for ViceHook to load (PR #2741, merged, fixes #2740).
- **What ViceHook is:** an out-of-tree plugin host. It has a console, and
  plugin menus such as "ViceMenu F4" (#4643).
- **Drawing problem:** its layered window is invisible with frame generation
  on (#4643). Open PR #4644 routes it into Larp's overlay.
- **What ViceHook can do to the game** cannot be determined from Larp's
  source. Nothing about it is in this repo.

---

## 2. What the menu can do to the running game today

| Capability | In Larp? | Where / notes |
|---|---|---|
| Call game script natives | **No** | No native table, invoker or script-VM code anywhere in the tree. The only VM details upstream are in issue #4214 (a crash decode, not code): interpreter at title `+0x3de2540`, 530-entry dispatch table at `+0x6553900`, operand-byte XOR key, `rbp` = script thread, `[rbp+0x90]` = stack top. |
| Read/write script globals, thread statics/locals | **No** | — |
| Start or kill script threads | **No** | — |
| Teleport / set player state / spawn | **No** | It reads one piece of player state: the vehicle seat, from the entity/component state (`crates/larp-hle/src/vehicle.rs:1-23`, build 1.0.2.1 only). It writes one: the camera view mode (`crates/larp-hle/src/firstperson.rs:1-40`, hook in `apps/larp/src/hooks.rs:2443`). |
| Time / weather | **No** (on `main`) | Open PRs only. #3715 (`LARP_WEATHER_FIX`) adds 10 detours plus a patch on the weather schedule. #3744 (`LARP_WEATHER=chapters`) reads the **story flag table** and calls the title's set-cycle-by-hash under its lock (§3.3). |
| Graphics settings | Yes | Writes fields of the title's 0x6F8-byte settings block (`crates/larp-game/src/settings.rs:1-13`, `Target::Field`). |
| Load / save the game, pick a slot | **Indirect** | Larp *implements* the title's save API (`crates/larp-hle/src/modules/xgamesave.rs`, §3.1), so it owns the save files on disk. It cannot tell the title to load or save. |
| Fade the screen | **No** | The overlay can draw a full panel (`overlay::show_painted`). That covers the image, but the title does not fade. |
| Inject input | Yes | `LARP_INPUT_SCRIPT=<path>` (`crates/larp-hle/src/modules/gameinput/script.rs:1-23`) plays timed pad presses on slot 0 (`press A`, `stick l x y`, …). Times are seconds since process start, or frame numbers. It can drive the title's own menus, but blind and only at fixed times. |
| Per-frame callback on the update thread | Yes (hook exists) | `frame_game_state_ingame_tick_q` is detoured (`crates/larp-game/src/hooks.rs:1236-1242`, RVA `0x81_2620` at `:1497`; replacement `apps/larp/src/hooks.rs:1250-1258`, installed `:1283-1300`). Today it only calls `reflex::tick_begin` and `tick_end`. This is the right thread for calling title functions that touch the simulation. |

**Hooking toolkit a new feature would use [source].** `crates/larp-loader` has:

- `detour::detour(target, entry, rip_relative, hook, &original)` (`detour.rs:82`),
  `replace` (`:242`), `call_site` (`:284`) and `patch` (`:314`);
- `callhook::hook_entry(entry, prologue, before)` (`callhook.rs:172`),
  `redirect_call` (`:150`) and `patch_bytes` (`:194`);
- `after::call_after` (`after.rs:112`);
- `LoadedImage::{code_address, read_pointer, write_pointer}` (`windows.rs:341-365`).

Every title hook is keyed by the exe's BLAKE3. There is one known build:
`b99f876b…e93`, "Xbox Series master", 1.0.2.1 (`crates/larp-game/src/lib.rs:24-38`).
Before writing, a hook checks the function's entry bytes and refuses on a
mismatch.

## 3. Save-state, script inspection, native-call hooks

### 3.1 Save slots: Larp owns them (cheap snapshot path) [source]

- **Code:** `crates/larp-hle/src/modules/xgamesave.rs:1-19`. Saves live on the
  host under `runtime::Title::saves()` (`crates/larp-hle/src/runtime.rs:120`),
  which is `<data>\<TitleId>\saves`.
  - Layout: one folder per container, and in it one folder per committed
    version `v<N>` holding a `manifest` and blob files `0`, `1`, ….
  - An update writes `v<N>.new/` and commits it with a rename.
  - All save IO takes `static SAVES: Mutex<()>` (`:72-78`).
  - There is no in-memory cache: enumerate and read go to disk each time
    (`containers()` `:289`, `current()` `:191`, `read()` `:598`).
- **Owner's install, observed read-only:**
  - `D:\Games\Larp\data\7952987A\saves\0009000000000001\00000000-…-00007952987a\`
    holds `Player~…`, `SettingsProfileSettings~…` and **16 slots
    `SARC0000~…` to `SARC0015~…`**.
  - Each slot's manifest names two blobs: `Save Game Data` and
    `Save Game Header`. Example: `Player` is at version `v43`.
  - Beside `saves` are hand-made copies: `saves 1 six stars`,
    `saves 2 bigfoot and acid`, `saves 3 first full list of saves hey arnold 1719`,
    `saves 4 petted cat`, `saves steal scooter get shirley car`.
- **What Larp could add cheaply:**
  - **Snapshot:** under `saves_lock()`, copy a slot's current `v<N>` to a
    library folder.
  - **Restore:** under `saves_lock()`, write the snapshot back as a new
    committed version of a chosen slot. Reuse `commit()` (`:255`) so the swap
    stays all-or-nothing.
  - Neither needs any title knowledge. The player then loads that slot from
    the title's own Load menu.
- **[assumed]** The title rescans the slot list when its Load menu opens. If it
  caches the list or the headers, a restore made mid-session may not show until
  the next scan or restart. This needs a live test.

### 3.2 Script-thread inspection (list scripts, names/hashes, locals) [source: none exists]

- Nothing in Larp lists or reads script threads.
- What upstream knows is only #4214's decode: the interpreter's registers, and
  that the title's own `crashes.log` names the crashing script thread
  ("PID 7, `0x5b5eeffe`") with a "SCRIPT TRACE".
- To enumerate threads you need the title's script-thread array or pool and
  its thread struct layout (program hash, state, PC, stack and locals). That
  belongs in the gta6-modding studies.
- **On the Larp side it would be cheap once the address is known:** a
  read-only walk from the in-game tick hook, drawn in an overlay panel.

### 3.3 Observing the active mission or stage [upstream PR code, not on `main`]

Three candidates, from cheapest to hardest:

1. **Story flags.**
   - Open PR #3744 (`apps/larp/src/weather_chapters.rs` on `pr/3744`) reads the
     title's flag table: `+0x9df7a28` capacity (a power of two), `+0x9df7a2c`
     count used, `+0x9df7a30` entries of 12 bytes. Lookup is by
     `hash & (cap-1)` with linear probing; the title's own lookup is at
     `+0x1ac6620`.
   - The PR checks five chapter flags (`0x01612dbb` winter … `0x98175b29`
     autumn).
   - It detects a save load when the flag table is emptied or replaced.
   - Per-mission or per-checkpoint flags could be read the same way, if the
     catalog study yields their hashes.
2. **Script-event dispatch.**
   - Open PR #2530 (`crates/larp-hle/src/scriptevents.rs`) hooks
     `StateDispatchScriptEvent` vtable slot 8 (`EVENT_SLOT 0x062f1010`, enter
     `0x027dd320`).
   - Every script event's 32-bit hash goes to registered `Receiver`s, which can
     swallow it.
   - It is meant for the pause menu, but a receiver that only logs hashes would
     show mission-start and checkpoint events, if they pass through this
     dispatcher. **[assumed]**
3. **Script-VM opcode hook.**
   - Hook the call-native or call-method opcode handler of the interpreter at
     `+0x3de2540` (#4214) to log method hashes.
   - This is a hot path. Fine for a diagnostics build, not for play.

---

## 4. Mission-related material already in code, issues and docs

- **Code [source]:** nothing. I grepped for `mission|replay|checkpoint|stage|flow|z-skip|debug menu`.
  The hits are GPU terms: "sub*mission*", shader "stage", and
  `larp_loader::replay` (renderer setter replay).
  - The installed `larp.exe`'s strings agree: only "submission", "permission"
    and similar words.
- **Upstream issues and discussions [upstream]:**
  - #3133 *Mod Menu Included in Build*: **closed** by a maintainer:
    "bundling mods or a mod menu in the release download isn't planned".
  - #3861: a scope question about putting Larp settings in the title's native
    menu. Advice: a narrow, build-checked hook for Larp-owned settings only, and
    no general mod ABI.
  - #4214: script-VM decode (§2).
  - Discussion #1591 "mod menu" ("is there a mod menu i can install"):
    unanswered.
  - Mission softlock and crash reports (#4622, #4655, #4695, #4040, #2898,
    #4605, D#2869, D#3567): these are useful as a list of mission names, but
    they contain nothing about how missions work.
- **Upstream PRs [upstream]:**
  - #1895 modding-API RFC (open).
  - #3411 Pause → Mods load manager (open). It is a separate GDI screen beside
    F10, not an F10 tab, and is a design precedent for a separate panel.
  - #2530 pause-menu entry and shared script-event dispatcher (open).
  - #3282 quit to desktop (open, stacked on #2530).
  - #3715 and #3744 weather (open, §3.3).
  - #4644 ViceHook overlay (open).
- **Trainer roadmap:** none upstream. The project's stated direction is no
  bundled menu, plus a possible future mod ABI.
  `AGENTS.md` §3 lists "Game mods / DMCA risk … game content mods" as a
  non-goal.

---

## 5. Proposal: a "Mission Replay" page

**Where it lives:**

- The owner's fork only, in a branch never sent upstream (§4).
- Alternative: an out-of-tree `mods\` DLL. That has no Larp API to call, so it
  would have to reimplement its own hooks and UI, and its window does not show
  with frame generation on (#4643). **Recommendation: build it in the fork.**
  Larp already has the overlay, input capture, hooking toolkit and save store.

**Gating:**

- Off unless `LARP_MISSION_REPLAY=1`, following the `LARP_TRAINER` pattern
  (`modules/mod.rs:76-91`).
- Retail BLAKE3 only. Each address is checked before it is hooked, as in
  #3744's `checks()`.

### 5.1 Data file

Use `<larp-root>\missions.ini`, or `data\<TitleId>\missions.ini`. Parse it
with the repo's own ini reader (`gameinput::mouse::parse_ini_text`, `mouse.rs:697`, private today: make it `pub(crate)`) rather than
adding serde or toml: neither `larp-hle` nor `larp-game` depends on them
today. Each section is one mission.

```ini
[mission.hey_arnold]
name = Hey Arnold!
chapter = 1
; Phase 2 only (from the gta6-modding catalog / start study):
script = 0x12345678          ; program hash or id the title starts
start_flag = 0x...            ; story flag set when it starts (for "active mission" display)
done_flag = 0x...
checkpoint.1 = Brian's pool   ; checkpoint index = title's own stage/checkpoint id
checkpoint.2 = ...
; Phase 1: snapshots captured by the page itself; written by Larp, not by hand
snap.0 = snapshots\hey_arnold\start
snap.2 = snapshots\hey_arnold\cp2
```

The mission and checkpoint lists, ids and hashes are the gta6-modding catalog
study's output. **[assumed]** fields: `script`, `start_flag`, `done_flag` and
the meaning of checkpoint ids depend on what that study finds.

### 5.2 Primitives the page calls

**Phase 1 (no title internals; everything confirmed to exist in source):**

| Action | Implementation | Built on |
|---|---|---|
| **Capture checkpoint** | Copy the current `v<N>` of the slot the title last wrote, plus `Player`, to `snapshots\<mission>\<cp>` under `saves_lock()`. | `xgamesave.rs` `current()` `:191`, `SAVES` `:72`. A new hook-free fn in `xgamesave.rs` that records the last committed container. |
| **Restore checkpoint** | Write the snapshot into a chosen slot as a new version under `saves_lock()`, then tell the player to load that slot. | `commit()` `:255` |
| **List** | Read `missions.ini` and draw the rows, marking which checkpoints have snapshots. | `overlay::show` |

This automates what the owner does today by copying `saves N …` folders, but
per slot rather than for the whole store. The open risk is in §3.1: whether the
title's Load menu sees a restore made mid-session.

**Phase 2 (needs the gta6-modding "how the title starts and restarts missions" study):**

| Action | Needs from the study | Larp side |
|---|---|---|
| **Start / replay mission** | The title function, with its arguments, that its own replay or mission-trigger path calls. Or the script-thread start function plus the program hash and args. | Queue the request from the menu thread. Run it on the update thread inside `ingame_ticking` (`apps/larp/src/hooks.rs:1250`), before or after `original(state)`, under whatever lock the title's own caller takes (cf. #3744 calling `+0x2370890` under the weather lock). |
| **Jump to checkpoint N** | The title's checkpoint-restart entry, or the global or local that holds the restart stage and the call that restarts. | Same queue. Write the stage, then call restart. |
| **Show active mission/stage** | The flag hashes, or the script-thread table layout | A read-only walk on the tick (§3.2 and §3.3). A small status `Panel` row. |
| **Fade / teleport** | Only if the title's own start path does not do them already. | Prefer the title's own path; Larp has no fade or teleport. |

### 5.3 Where the code goes

| File | Content |
|---|---|
| `crates/larp-game/src/missions.rs` (new) | Per-build offsets: flag table, Phase 2 function RVAs, entry bytes to check. Same shape as `hooks.rs`'s `Function { rva, entry, rip_relative }`. Pure data, unit-testable. |
| `crates/larp-hle/src/missions.rs` (new, `pub mod` in `lib.rs:31-40`) | `missions.ini` parsing; the snapshot store; the request queue (`Mutex<Option<Request>>`) drained by `tick()`; the flag-table reader. |
| `crates/larp-hle/src/modules/xgamesave.rs` | Two small `pub(crate)` fns: `snapshot(slot, to)` and `restore(from, slot)`, both under `saves_lock()` and using `commit()`. |
| `apps/larp/src/hooks.rs:1250` `ingame_ticking` | One call: `larp_hle::missions::tick()`. |
| `apps/larp/src/run.rs:237-270` | Install beside `reflex` and `first_person`, gated by the env var and the BLAKE3. |
| UI: `crates/larp-hle/src/settings/menu.rs` | Either a 4th tab (`TAB_MISSIONS = 3`, `PAGE_COUNT = 4`, with branches in `show_classic`, `look::show` and `act_on`), or a separate panel on its own hotkey, as #3411 does for Pause → Mods. A separate panel is simpler: the F10 tabs are option/value lists. A mission list → checkpoint list → action is a different model. Reuse `menu_input`'s blocking contract (`gameinput.rs:954`) so the title gets no input while it is open. |
| `locales/en.json` (+ others) | Strings, or English-only if this stays fork-only. |

### 5.4 Confirmed vs assumed

- **Confirmed in source:**
  - The overlay and its panel API.
  - Input capture and blocking while a Larp menu is open.
  - The in-game-tick detour on the update thread.
  - The hooking toolkit and its BLAKE3 and entry-byte checks.
  - The save store layout, its lock and all-or-nothing commit, and that it has
    no in-memory cache.
  - That Larp has no script primitives and no trainer.
  - Flag-table addresses, but only in open-PR code (#3744), not on `main`.
- **Assumed / unknown:**
  - Whether the title's Load menu picks up a slot restored mid-session.
  - Whether mission events pass through the script-event dispatcher (#2530).
  - Every Phase 2 function, its address, arguments, thread and lock rules.
    These come from the gta6-modding studies.
  - ViceHook's capabilities.

### 5.5 Live tests worth asking for (not run)

1. Phase 1 restore: copy one slot's snapshot over another slot while the title
   sits in its Load menu, then reopen the menu and load. Run this on a `%TEMP%`
   copy of the Larp root, never `D:\Games\Larp`.
2. A logging-only receiver on #2530's dispatcher, or the flag-table walk, while
   starting and failing a mission, to see whether mission and checkpoint changes
   show up.
