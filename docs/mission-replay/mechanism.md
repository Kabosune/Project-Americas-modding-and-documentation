# Mission replay, part 2: how the game launches missions, keeps story progress and restarts checkpoints

This is a study for a "mission replay" feature in larp's mod menu: pick a story mission, start or replay it, and jump to any of its checkpoints. This part covers the **mechanism**: what in the game launches missions, stores story progress and restarts from checkpoints, and how an outside menu could drive that. Other workers cover the mission and checkpoint catalogue and larp's menu.

It was done by static analysis only. The game was not launched, and nothing under `D:\Games` was written.

## 1. Overview

**Build.** Every address is an RVA in the Xbox Series dump `D:\Games\GTA6\game_scarlett_master.exe` (SHA-256 `e95020b2…08993`, title 1.0.2.1), the same build as [`../wheel-ffb/01-game-side-recon.md`](../wheel-ffb/01-game-side-recon.md). Under larp the image is relocated, so a mod adds the module base of `larp-image-<blake3[0..16]>.dll` to each RVA. That page describes how larp loads mod DLLs.

**Confidence labels.**
- **Confirmed**: re-checked with a command in §8. The evidence is named next to the claim: offset, function, table, or a re-runnable count.
- **Assumed**: inferred from the RAGE engine family (GTA V / RDR2 script conventions) or from naming. It is not verified on this build. Treat every *Assumed* line as a **Hypothesis** in the repo's sense.

**The one fact that shapes everything below.** The story logic is not in the executable. Mission flow, mission availability, checkpoints, fail/retry and any replay controller are **compiled scripts**, and all 741 story scripts plus the one in `script.rpf` are **encrypted at rest** ([`../scripts_rage9.md`](../scripts_rage9.md) §3). The executable is stripped: no script names, no native names, no RTTI for the script classes. This repo's rules forbid extracting key material, so no script bytecode was read. Consequently:

- The **engine** side can be confirmed statically: the script VM, script threads, script program streaming, the save system, save headers and telemetry.
- The **story** side cannot: which script is the flow controller, which globals hold progress, how checkpoints are stored. It is described here by analogy with GTA V and labelled *Assumed*. §6 lists what has to be found at runtime instead.

**Short answers.**

| # | Question | Answer | Status |
| :-: | :--- | :--- | :--- |
| 1 | Who launches missions? | Scripts. The engine side is a script-program store (`ScriptStore`), a script-thread class family and one bytecode VM. All of them are located (§2). The launching script(s) and the start native are not identified. | Engine: Confirmed. Scripts and natives: Assumed |
| 2 | Where is story progress? | In the save's **ScriptSaveBlocks** (script globals serialised next to the engine's CodeSaveBlocks, §3.2). The save header also carries plain, readable progress fields: mission display name, completion %, a progress word and the slot (§3.1). The save body is encrypted. | Header: Confirmed. Globals: Assumed |
| 3 | Checkpoints? | No engine-side checkpoint state was found, so retry-from-checkpoint is a script feature. The English text **does** carry a story fail screen: "Failed", "Retry Checkpoint", "Skip Checkpoint", "Restart Mission", "Quit Mission", "Retry or continue to the game." (§4). | Fail-screen text: Confirmed. Mechanism: Assumed |
| 4 | Built-in replay? | Yes, the text carries a **"Mission Replay"** screen ("Replay", "Replay Task?") and 110 per-mission replay descriptions (catalog study). It is driven by scripts. The Xbox activity deep links only offer `Current`, `Story000` and `NEWGAME` modes, with no per-mission parameter (§5). | Text: Confirmed. How it is triggered: Assumed |
| 5 | Recommended approach | First a **save-library replay**: snapshot and restore of save containers at larp's XGameSave layer. It needs no RE and gives mission starts but no checkpoints. Then a **script-global replay**, which needs the runtime discovery in §6 and gives checkpoints. Ranked in §7. | Design |

## 2. Mission launch: the engine side (Q1)

### 2.1 What is confirmed

**The script program store.**

- **Where it is set up:** `0x05CD9BA0` is the only function that RIP-references the string `ScriptStore` (`0x067820C5`). It initialises the store object at `.bss 0x09DD7BC8`, in the same way the other 42 streaming stores are named ([`../exe_address_map.md`](../exe_address_map.md) §4.8).
- **Users of `0x09DD7BC8`:** 18 functions. A cluster at `0x029D52C0`–`0x029E7CA0` handles program loading and use.
- **A likely load path:** `0x029DFB90` (2,955 B) touches the store 6 times and calls `0x04EAA660`, another store user.

**The script VM interpreter, at `0x03DE2550`–`0x03DE9BAB` (30,299 B).**

- **Dispatch:** It is a *threaded* interpreter. Each handler ends by fetching the next 16-bit opcode, permuting it and jumping through a 64-bit code-pointer table at `.rdata 0x06553900`.
  - That table has 530 consecutive relocated slots and 487 distinct handlers, **all inside this one function**. It is the only dispatch table of that shape in the image apart from one of 84 slots (§8 V3).
  - Operand bytes are de-obfuscated inline (XOR, multiply, shuffle).
  - The value stack uses 8-byte slots.
- **Pointer checks:** The VM guards pointer operands against two arena ranges held at `.bss 0x0ABCE1E8` (16 MiB window) and `0x0ABCE178` (2 MiB window), plus a 136-byte-stride table at `0x0ABC3CB0` indexed by an operand byte.
- **Entry:** There is exactly one way in. The thunk `0x03DE2540` (a single jump to `0x03DE2550`) has one caller, the call at `0x03DE204F`.
- **Why "script VM" is Assumed:** The interpreter is confirmed. That it is *the* `.ysc` script VM is **Assumed (strong)**. It is the only obfuscated, threaded bytecode VM in the image, its 8-byte stack and call frames match RAGE `scrThread`, and its dispatch obfuscation fits the encrypted script programs. No direct code link to `ScriptStore` was traced.

**The thread "run a function" method, at `0x03DE1F10`–`0x03DE20CE` (446 B).** It is vtable slot 17 of the thread classes below. Its steps:

1. It checks that the call-frame stack has room. Frames are `0x38` bytes; the current frame is at `+0x48` and the limit at `+0x58`.
2. It bumps the depth counter at `+0x60`.
3. It copies `argc × 8` bytes of arguments onto the value stack at `+0x90`.
4. It calls `0x03DE2390` with the entry PC.
5. It stores the thread pointer in a TLS "current thread" slot at TLS block `+0x1478`.
6. It runs the VM.
7. If the state byte at `+0x10` is 2 afterwards, it copies return values back out.

Field names are **Assumed**. The offsets are Confirmed from the code.

**The thread class family.** Four vtables share slots 3–17, and all of them have the method above in slot 17 (slot 25 in the larger one):

| Vtable | Slots | Who sets it | Notes |
| :--- | :-: | :--- | :--- |
| `0x0654FD20` | 23 | ctor `0x01C180C0`, dtor `0x03DEA280` | Base class. Slot 3 `0x03DE1CF0` resets the frame stack (Assumed: `Reset`). |
| `0x0654FDE0` | 23 | `0x058D0020` (static instance at `.bss 0x098C1970`), dtor `0x03DEA220` | A singleton thread object. |
| `0x065604F0` | 23 | `0x01C17F00` (allocates; called from `0x00066170` and `0x04EAC510`) | Assumed: the game-specific thread (GTA V `GtaThread`). |
| `0x065603F0` | 31 | `0x0067AFB0`, `0x03EF9A20` | A wider variant. Its slots 8–30 mirror the base class. |

**Telemetry that fires on mission start and end.** It is useful as a runtime "a mission just started or ended" probe.

- **The start metric:** `0x01F92CD0` writes a metric with fields `TriggerType`, `ContentId`, `EvType`, `EvVar`, `EvSubType`, `PlaythroughId`, `MissionGiver`, `LaunchMethod` and `VehName`. It is slot 6 of vtable `0x06203B30`.
- **The end metric:** `0x05CB75E0` writes one with `PlaythroughId`, `EvEndRsn` and `EvEndRsn2`. It is slot 6 of vtable `0x06203AC0`.
- **Where they are built:** Both metric objects are built, back to back, by `0x0262DEB0` and by `0x02632E30`, through the constructors `0x01AC95D0` and `0x05CB7450`.
- **Assumed:** These are the "mission/activity started" and "ended (reason)" metrics. `ContentId` would identify the mission, and `EvEndRsn` would be pass, fail or abandon. Hooking either constructor would log every mission launch with its content id, without understanding the scripts.

**Natives.** No static native table exists ([`../exe_address_map.md`](../exe_address_map.md) §4.11). The command registry found here does not look like the native table:

- `0x01BB1C30` / `0x01BB1CF0` take a handler and a 32-bit hash; 892 calls, 481 distinct hashes.
- `0x029DF490`, a `ScriptStore` user, is registered through it.
- 8 GTA V native names tested with joaat had 0 hits (§8 V5).

**What remains unknown:** which handler is "start a script thread", and the hash scheme. Both are left to runtime work (§6).

### 2.2 What is assumed (GTA V model)

None of the following is verified for GTA VI. It is the RAGE story-mode model that the GTA VI scripts most likely follow.

- **Flow controller:** A persistent script (GTA V: `flow_controller` / `main_persistent`) owns "strands", meaning story arcs. Each strand has a command pointer into a flow command list. The controller decides which missions are *available*, and writes the mission's trigger data (location, contact, blip) into globals.
- **Mission triggerer:** Ambient triggerer scripts (GTA V: `mission_triggerer_A..D`, plus a `launcher_*` script per contact) watch the player reach a trigger. They request the mission's program (`REQUEST_SCRIPT`, `HAS_SCRIPT_LOADED`). They then start it with `START_NEW_SCRIPT(name, stackSize)` or `START_NEW_SCRIPT_WITH_ARGS(name, &args, argCount, stackSize)`. Mission scripts get the large "MISSION" stack size, and arguments are usually none or a small struct.
- **Before launch:** The triggerer sets the "mission running" flag (`SET_MISSION_FLAG(TRUE)`), the current-mission index global, and candidate-ID / "mission launched" bookkeeping. It also clears the ambient population and wanted level.
- **On pass:** The mission script reports pass, the flow controller advances the strand, and stats are updated. This is where GTA VI's completion % steps up by 0.99 (§3.1). An autosave is requested.

## 3. Story progress (Q2)

### 3.1 Save containers and the readable header (Confirmed)

larp's XGameSave HLE stores each save container as folders: `<Larp>\data\<titleid>\saves\<provider>\<user>\SARC00NN~<hash>\v<N>\{manifest,0,1}` (`crates/larp-hle/src/modules/xgamesave.rs`).

- **Slots:** There are 16 containers, `SARC0000`–`SARC0015`. Slot 15 is the autosave. Saves come from the owner's `D:\Games\Larp\data\7952987A` (§8 V6).
- **Blobs:** The manifest names blob 0 "Save Game Data" and blob 1 "Save Game Header".
- **Plain part:** Blob 0 begins with a plain `ASAV` header of `0x170` bytes. Everything after it is high-entropy, meaning encrypted and/or compressed, and was not touched.
- **Blob 1:** A 296-byte copy of the key header fields. Across 16 containers it agrees with blob 0 on name, time, progress word and size (§8 V6).

| Blob-0 offset | Type | Meaning | Status |
| :--- | :--- | :--- | :--- |
| `+0x00` | `char[4]` | `ASAV` | Confirmed |
| `+0x04`..`+0x0F` | `u32×3` | `2, 1, 3` in every save | Constant. Meaning unknown |
| `+0x10` / `+0x14` | `u32` | `0x180` / `0x170` (`+0x14` = header size) | Confirmed constant; `+0x14` matches the body start |
| `+0x18` / `+0x1C` | `u32` | Close to the file size / about 3.5× larger | **Assumed:** packed size / unpacked size |
| `+0x20` | `u32` | Unix time of the save | Confirmed (matches the file dates) |
| `+0x28` | `utf16[128]` | Display name: the **mission name**, with an `(Autosave) ` prefix in slot 15 | Confirmed |
| `+0x128` | `char[]` | Container name `SARC00NN` | Confirmed |
| `+0x152` | `u8` | 1 = autosave | Confirmed (1 only in slot 15) |
| `+0x154` | `u8[4]` | **Progress word**, rising with story order, e.g. `00 02 10 04` (Gone Fishing) … `00 09 34 10` (Feng Shui) | Values Confirmed. Meaning **Assumed:** packed story counters |
| `+0x158` | `f32` | **Completion %**: 2.97, 3.96 … 9.90, exactly 0.99 × N | Confirmed values. **Assumed:** N = story missions passed |
| `+0x15C` | `u32` | Slot index (0–15) | Confirmed |
| `+0x160` | `u32` | Varies per save | **Assumed:** checksum |
| `+0x168` | `u32` | Blob-0 size in bytes | Confirmed |

Consequences for replay:

- **Every save names the mission it was made in or after.** The completion % orders the saves along the story. A menu can list "replayable from here" saves without decrypting anything, using [`../../tools/mission-replay/save_headers.py`](../../tools/mission-replay/save_headers.py).
- **The story state itself is out of reach.** Flow flags and checkpoint globals sit in the encrypted body and cannot be read or edited statically. Editing them is also out of scope, because it needs the save key.

### 3.2 Script save blocks (engine side Confirmed, contents Assumed)

The save serialiser keeps two lists, **CodeSaveBlocks** (engine) and **ScriptSaveBlocks** (registered by scripts):

- **The JSON dump:** `0x028AEBD0` writes `{"CodeSaveBlocks":[ … ],"ScriptSaveBlocks":[ … ]}`. It is a debug/telemetry dump of the save layout.
- **The serialiser functions:** `0x028AD8F0`, `0x028AF2A0` and `0x028AF9E0` each reference both `ScriptSaveBlock` (`0x067806E0`) and `CodeSaveBlock` (`0x067806F0`). `0x028AF9E0` also references `count:`.
- **Save type:** `0x02630330` references `SavegameType1` and `SavegameType2`.
- **Save version:** The version string `[SAVEGAME_VERSIO…` is formatted by `0x03D97AF0`, next to `common:/data/version.txt`.

**Assumed (GTA V model):** At start-up, persistent scripts register their global structs as save blocks. In GTA V these are `g_savedGlobals` sections: flow strands and flags, mission completion/stats, the "repeat play" data and the mid-mission stage. The serialiser copies those globals into the save and back on load.

Consequences for avoiding save corruption:

1. **All story progress is one opaque blob per slot.** Corruption can only come from the game *writing* a save during or after a replay. That includes slot 15, which the game overwrites at mission start and pass.
2. **Option 1, a file-level snapshot/restore** of all `SARC*` containers before and after a replay. It is safe, needs no RE, and works at larp's HLE layer (§7 A).
3. **Option 2, a global-level snapshot/restore:** copy the registered ScriptSaveBlock ranges in memory, then write them back. That needs the block table (§6 R4). **Assumed:** GTA V's own repeat play works this way. It snapshots the game to a hidden save before the replay and reloads it afterwards.

## 4. Checkpoints and fail/retry (Q3)

**Correction (2026-12-09).** The first version of this page said no story fail screen or "Replay Mission" text exists. That was wrong. `text_grep.py` read at most 512 KiB of each table and so skipped the one large global UI table (index 898 in the catalog study, `data.rpf` @ `0x019BE010`, > 1 MB). With the limit raised to 16 MiB the scan covers 1,114 tables and 323,915 strings, and the strings are there (§8 V7).

**Confirmed:**

- **No engine-side checkpoint state** was located in the executable.
- **The story fail screen text exists** in table `0x019BE010`: `Failed` (`0x8E5FACA9`), `Passed` (`0x9D806FAF`), `Retry Checkpoint` (`0x236C406C`, `0x91CDE568`), `Skip Checkpoint` (`0xBDB47948`, `0xBE66DC9A`), `Restart Mission` (`0xED9DBA61`, `0xAC16272E`), `Quit Mission` (`0xCD6BAAE0`, `0xFD66A724`) and `Retry or continue to the game.` (`0xF19917B1`). The catalog study resolved some keys by name: `FAIL_RETRY`, `FAIL_SKIP`, `FAIL_RESTART`, `FAIL_QUIT`, `MISSION_FAIL`.
- Separately, races, stunts and minigames have their own `Retry` / `Checkpoint` / `Restart Race` strings (tables `0x01954010`–`0x019AC2E0`).

So the game has a GTA V-style fail screen with **retry from checkpoint, skip checkpoint and restart mission**. That makes the model below much more likely, but the screen's logic is in the encrypted scripts, so how it stores the checkpoint is still Assumed.

**Assumed (GTA V model) for how story checkpoints work:**

- **During a mission:** The mission script keeps its own *stage* variable. At each checkpoint it calls a script helper (GTA V `SET_REPLAY_MID_MISSION_STAGE…`) that writes the stage index into a saved global (the "replay" struct). That helper is not a native.
- **On fail:** The mission sets the fail reason and terminates. A **replay controller** script then shows the fail screen and offers Retry, Skip or Quit.
- **On retry:** The controller sets "replay in progress" and keeps the stored stage, then relaunches the mission script. At its start, the mission checks `is replay in progress` and calls `get replay mid-mission stage`. It then runs its own *skip-to-stage* code: warp the player, spawn entities, set the time of day, and so on.
- **"Skip" after repeated fails:** This uses the same path with stage + 1.
- **Therefore:** "Start at checkpoint N" = set *replay in progress = true* and *stage = N* in the replay globals, then launch the mission the way the replay controller does. The mission's own skip code does the rest. Debug stage skips (GTA V J-skip / Z-menu) are compiled out of `master` scripts. Since this executable is a `master` configuration, the same is expected here. That is Assumed: the scripts are encrypted.

## 5. Built-in replay (Q4)

- **The deep links (Confirmed):** The Xbox activity deep links in `.rdata` are exactly four: `americas://Story000/startContent?MODE=Current#Code`, `…MODE=Current&NEWGAME#Code`, `…MODE=Story000&NEWGAME#Code` and `…MODE=Story000#Code`. They are all used by `0x02930890`, which is called from 5 sites. There is no mission or chapter parameter, so the system-level "launch into content" path cannot select a mission.
- **Activity and achievement progress:** These strings exist and are used:
  - `"Activity":` (`0x058523B0`) and `"CompletionPercent":` (`0x0220A610`);
  - `percentComplete` / `PercentComplete` / `InProgress` (`0x05617A10`, `0x0561B570`, `0x05619720`);
  - `SpStoryId` / `PlaythroughId` (`0x01C39B30`, `0x03DD1CD0`).

  They report progress *out* to the platform. They are not a way in.
- **Replay in the text (Confirmed):** table `0x019BE010` has `Mission Replay` (`0x47AB6A68`), `Replay` (`0x524883F8`), `Replay Task` / `Replay Task?` (`0x8EBD195D`, `0x87B4A950`). The catalog study found 110 `PROG_<ID>_DESC_REPLAY` descriptions, the per-mission entries of a replay list, plus `FIN_CONT`, a post-finale "return to the game pre-finale" option.
- **Assumed:** these belong to a script-driven "Mission Replay" screen like GTA V's pause-menu replay, which runs a past mission without keeping its result. Where it is opened from (pause menu, phone, after the finale only) is not known.

## 6. What must be found at runtime

This is ordered by how much it unlocks. Each item names the static anchor that makes it practical. All of them suit a larp mod DLL that uses larp's own patterns ([`../wheel-ffb/01-game-side-recon.md`](../wheel-ffb/01-game-side-recon.md) §2): wait for the image, check expected bytes, then hook.

| # | Find | How (anchor) |
| :-: | :--- | :--- |
| R1 | **Live threads and their programs** | Detour the one VM entry call at `0x03DE204F` (`E8` to `0x03DE2540`; larp's `detour::call_site` handles exactly this 5-byte shape). `rcx` there is the thread object. Log it per frame with its vtable, the `+0x10` state and the program pointer chain from `+0x08`, then de-duplicate. The result is every running script, including the flow controller and the current mission. |
| R2 | **Script names ↔ programs** | The program object behind each thread should carry its name hash (Assumed: RAGE `scrProgram`). Match the hashes against joaat of candidate names; the catalogue worker's mission names are the input. |
| R3 | **"Start script" and the other key natives** | Hook the VM's native-call handler. It is one of the 487 handlers of table `0x06553900`: the one that ends in an indirect call outside the VM. Log `(handler, args)` while a mission starts, using the start metric `0x01F92CD0` as the trigger. The handler that receives a program hash and a stack size just before a new thread appears in R1 is the script-start native. |
| R4 | **Globals and the save-block table** | The globals live behind the VM's global opcodes. The candidates are the arena pointers at `0x0ABCE1E8`, `0x0ABCE178` and `0x0ABC3CB0`. The ScriptSaveBlock list is what `0x028AD8F0` / `0x028AF9E0` iterate. Diffing those ranges around a mission pass, a checkpoint and a fail gives the progress, current-mission and replay-stage globals. Use `tools/state_scan_diff.py`, which diffs memory snapshots. |
| R5 | **Mission IDs** | Hook the constructors `0x01AC95D0` (start metric) and `0x05CB7450` (end metric). Log `ContentId`, `LaunchMethod`, `MissionGiver` and `EvEndRsn` for every mission launch, pass and fail. This builds the id ↔ name map with no script knowledge. |

## 7. Recommended approach and alternatives (Q5)

### A. Save-library replay: recommended first

**What it is.** larp's menu keeps a *library* of save containers. Each is a copy of a `SARC00NN\v<N>` folder made at a mission start, either the autosave or a manual save. Each is keyed by the mission name and completion % read from the plain header (§3.1). "Replay mission X" restores the library copy into a spare slot; the player then loads it from the game's own Load menu. The owner already does this by hand: the backup folders "saves 1 six stars", "saves 3 first full list of saves…".

**Sequence.**

1. Before the first replay, snapshot **all 16** live containers to `…\data\<title>\replay-backup\`.
2. Copy library save X over a chosen slot, for example `SARC0014`. Write a new `v<N+1>`, in the same atomic way the HLE writes.
3. The player loads that slot. **Assumed:** the game re-enumerates containers each time the Load menu opens. If larp's HLE or the title caches the list, do this step from the title screen.
4. After the replay, restore the 16-container snapshot, then load the real save.

**What it gives.** Any mission start the owner has a save for. Story state is protected by construction: the real containers are restored byte for byte, including the autosave slot that the replay overwrites. **No checkpoints**, because the game does not save mid-mission.

**Effort and risk.** Effort: low. It is file operations in larp's Rust, with no game RE, and the header parsing is in `save_headers.py`. Risk: low. The only failure modes are a hot-swap while the game is mid-write, which is avoided by doing it from a menu screen, and an untested assumption about how the save list is enumerated.

### B. Script-global replay: the path to checkpoints

**Update after the catalog study.** The game ships its own "Mission Replay" screen and a fail screen with "Retry Checkpoint" / "Skip Checkpoint" (§4, §5). The best form of B is therefore to **open or drive those native screens** (find the script state or event that opens them, R1/R3/R4) rather than writing mission and stage globals by hand. The game then does its own clean-up, launch and story-state protection, and steps 2–4 and 7 below shrink to "request replay of mission X" plus "request retry at checkpoint N". Writing the globals directly stays the fallback.

**What it is.** Drive the game's own replay controller by setting its globals. This needs R1–R4.

**Sequence** (the global indices and native hashes are the R-items still to find):

1. Fade out. Use the fade native found in R3, or wait for an existing fade.
2. **Snapshot** the registered ScriptSaveBlock ranges (R4) to memory.
3. If a mission thread is running (R1), end it cleanly. Use the same path the fail flow uses: set the fail reason, then the terminate native (R3). Killing the thread raw risks leaking the mission's entities and flags.
4. Set the replay globals: mission index = X, replay in progress = 1, stored stage = N (R4).
5. Request and start the mission program with its stack size and arguments, copied from a logged natural launch (R3/R5). A better option is to let the replay controller do it by setting its "retry requested" state.
6. The mission's own skip-to-stage code places the player at checkpoint N.
7. On pass, fail or quit (end metric, R5): restore the step-2 snapshot, so story progress and stats are unchanged. Then reload the real save, or simply restore the snapshot and let the flow controller re-trigger.

**What it gives.** Mission start and any checkpoint. No save files are touched if the snapshot in step 7 is correct.

**Effort and risk.** Effort: high. It needs the runtime discovery in §6 plus per-mission validation. Risk: medium to high. Wrong globals can corrupt a story save if the game autosaves before the restore. Mitigate by combining with A: snapshot the files too.

### C. Direct thread launch

**What it is.** From a hook running inside a script thread (R1), call the script-start handler (R3) for mission X directly, with no flow or replay globals.

**What it gives.** The fastest mission start once R3 is known. No checkpoint control unless combined with B.

**Effort and risk.** Effort: medium. Risk: high. Missions expect launcher-side set-up, such as the mission flag, trigger entities and the current-mission index, so a bare launch may soft-lock or fail at once. Story state is changed on pass unless it is snapshotted as in B.

**Ranking.** By effort-adjusted value: **A** (now, no RE) → **B** (the real feature, after §6) → **C** (a fallback probe, useful during R3 work).

## 8. Verification

All commands are read-only and run from the repo root with Python 3.13.

| # | Claim | Command | Result |
| :-: | :--- | :--- | :--- |
| V1 | String anchors (`ScriptStore`, `ScriptSaveBlock`, `MissionGiver`, `SavegameType*`, …) and their functions | `python tools/exe_addrmap.py xref --out %TEMP%\mrm --regex "^(ScriptSaveBlock\|ScriptStore\|MissionGiver\|\[SAVEGAME_VERSIO\|SavegameType[12]\|AMBIENT_SCRIPT_SLOT_.*)$\|ScriptSaveBlocks"` | 16 RIP hits in 10 functions, including `0x05CD9BA0` (`ScriptStore`), `0x028AD8F0`/`0x028AF2A0`/`0x028AF9E0` (`ScriptSaveBlock`), `0x028AEBD0` (`"ScriptSaveBlocks"`), `0x01F92CD0` (`MissionGiver`), `0x02630330` (`SavegameType1/2`), `0x03D97AF0` (`[SAVEGAME_VERSIO`) |
| V2 | Metric vtables, constructors and builders | `python tools/exe_addrmap.py callers 0x01F92CD0 --out %TEMP%\mrm`; the same for `0x05CB75E0`; then `xref 0x06203B30`, `xref 0x06203AC0`, `callers 0x01AC95D0`, `callers 0x05CB7450` | `0x01F92CD0` = slot 6 of `0x06203B30`. `0x05CB75E0` = slot 6 of `0x06203AC0`. Both constructors are called from `0x0262DEB0` and `0x02632E30`. |
| V3 | The VM's dispatch table | `python tools/mission-replay/ptrdispatch.py --min 40` | 2 runs. `0x06553900`: 530 slots, 487 distinct, all in `0x03DE2550`–`0x03DE9BAB` (30,299 B). `0x06681640`: 84 slots in `0x05141100`. |
| V3b | The table is used only by the VM | `python tools/exe_addrmap.py xref 0x06553900 --out %TEMP%\mrm` | 10 RIP hits, 1 function (`0x03DE2550`) |
| V3c | The VM has a single entry | `python tools/exe_addrmap.py callers 0x03DE2540 --out %TEMP%\mrm --leaf-sources e8,ptr` | 1 E8 site, `0x03DE204F` in `0x03DE1F10` |
| V3d | `0x03DE1F10` is a vtable method | `python tools/exe_addrmap.py callers 0x03DE1F10 --out %TEMP%\mrm --leaf-sources e8,ptr` | 4 pointer slots: index 17 of `0x0654FD20`, `0x0654FDE0` and `0x065604F0`; index 25 of `0x065603F0` |
| V3e | Who sets the thread vtables | `python tools/exe_addrmap.py xref 0x0654FD20 --out %TEMP%\mrm` (and `0x0654FDE0`, `0x065603F0`, `0x065604F0`) | 2, 2, 2 and 1 functions, as in the §2.1 table |
| V4 | Other switch tables are not the script VM | `python tools/mission-replay/jumptables.py --min 60 --limit 30` | 30 int32 jump tables ≥ 60 entries. The largest are `0x05CC3120` (479), `0x01127FB0` (306), `0x00040EC0` (264). The ones inspected (`0x05CC3120`, `0x01127FB0`, `0x00040EC0`, `0x0061D090`, `0x045E4960`, `0x01055E90`) are ordinary switches or other small VMs, not an obfuscated threaded loop like §2.1. `0x01055E90` is a 97-opcode byte VM that is not linked to scripts |
| V5 | Command registry (negative result) | `python tools/mission-replay/cmd_registry.py --list 5 --name START_NEW_SCRIPT --name WAIT --name GET_HASH_KEY --name PLAYER_ID --name DO_SCREEN_FADE_OUT --name REQUEST_SCRIPT --name HAS_SCRIPT_LOADED --name TERMINATE_THIS_THREAD` | 892 registration calls (566 to `0x01BB1C30`, 326 to `0x01BB1CF0`), 481 distinct hashes, 0/8 name hits |
| V6 | Save headers | `python tools/mission-replay/save_headers.py` (add `--all` to include the backup folders) | 16 containers. Names, slots 0–15, autosave flag only on slot 15. Completion 7.92–9.90. 0 blob-0/blob-1 mismatches. With `--all`, completion values are 2.97, 3.96, 4.95, 5.94, 6.93, 7.92, 8.91, 9.90 against progress words `00021004` … `00093410` |
| V7 | UI text search | `python tools/mission-replay/text_grep.py "fail\|passed\|^skip\|restart\|replay\|^retry\|checkpoint\|^load\|autosave\|mission\|story\|progress\|complet" --max-len 45 --limit 300` and `python tools/mission-replay/text_grep.py --rpf D:\Games\GTA6\pack\story000\story000.rpf --all-nested "^(mission )?(failed\|passed)\|^skip\|^replay\|replay mission\|^retry\|checkpoint\|restart\|story mission" --max-len 60` (set `PYTHONIOENCODING=utf-8`) 1,114 tables and 323,915 strings in `data.rpf` American (after the 16 MiB fix; the first run read 1,112 / 269,797 and missed table `0x019BE010`). Fail-screen and replay strings as quoted in §4/§5. `story000.rpf` gives dialogue lines only. Quick check: `python tools/mission-replay/text_grep.py "^(Retry Checkpoint\|Skip Checkpoint\|Restart Mission\|Quit Mission\|Mission Replay\|Replay\|Replay Task\??\|Retry or continue to the game\.)$"` → 13 matches, all in `0x019BE010`. |
| V8 | Deep-link modes | `python tools/exe_addrmap.py xref --out %TEMP%\mrm --regex "^americas://Story000/.*$"` | 4 strings, all in `0x02930890` |
| V9 | Exe identity | `certutil -hashfile D:\Games\GTA6\game_scarlett_master.exe SHA256` | `e95020b2…08993` |

Every address in §2 that is not in this table, such as frame size `0x38`, the state byte `+0x10` and the stack at `+0x90`, was read from a local disassembly of the named function. Per repo rules, no listing is committed. Re-derive them with any disassembler at the given RVA.

## 9. Open questions (what could not be determined)

- **Which script is which.** The flow controller, mission triggerers, replay controller and mission scripts cannot be named. The programs are encrypted and the executable carries no script names.
- **Native hashes and handlers.** These include script start, terminate, fade, the mission flag and request/has-loaded. The registry at `0x01BB1C30` does not match joaat names. The real native table is built at runtime (R3).
- **Global indices.** No global for story progress, the current mission, the replay-in-progress flag or the checkpoint stage is known. The VM's global arenas are only candidates (`0x0ABCE1E8`, `0x0ABCE178`, `0x0ABC3CB0`).
- **How the fail screen and the Mission Replay screen are opened and what state they write** (§4, §5). Their text is confirmed; their logic is in the scripts.
- **Save header semantics.** The meaning of the progress word bytes and of `+0x18`/`+0x1C`/`+0x160`. The 0.99-per-mission completion step is inferred from 8 data points.
- **Save list enumeration.** Whether the title re-reads the save list on every Load menu open under larp (§7 A step 3).
- **PS5 build.** Its executable is not readable yet, so nothing here is cross-checked against it.
