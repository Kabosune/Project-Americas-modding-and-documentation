# Mission Replay for GTA VI under Larp: study and build plan

**Goal.** From a menu inside Larp, pick a story mission, play it again, and jump to any of its checkpoints, without damaging your real story save.

This page sums up three studies and turns them into a plan for you to approve:

| Study | File | What it covers |
| :--- | :--- | :--- |
| Mission catalog | [catalog.md](catalog.md), [missions.csv](missions.csv), [checkpoints.csv](checkpoints.csv) | Which missions exist and what we know about their stages |
| Game mechanism | [mechanism.md](mechanism.md) | Static analysis of how the game starts missions, stores progress and restarts checkpoints |
| Larp side | [larp-menu.md](larp-menu.md) (copy of `docs/mission-replay/larp-menu.md` at larp commit `60e93d3`) | What Larp's menu, hooks and save store can do |
| **Retail `1.0.2.1` live findings** | **[01-retail-1.0.2.1-findings.md](01-retail-1.0.2.1-findings.md)**, **[content-ids.tsv](content-ids.tsv)** | **Supersedes *Assumed* sections below:** runtime `ContentDef`/`ScriptStore` tables (`138/145` `<CMissions>` mapped), `ContentManager`/`story000` lifecycle, proof that `PROGRESS_MENU` replay is unwired, and live-verified `08d17348:T17881::Jump` + `SARC0015` save-safety findings |

**Labels used below.**
- **Confirmed**: checked in the game files, Larp's source or your saves, with the evidence in the linked study.
- **Assumed**: our best guess, mostly from how GTA V works. It still has to be tested.

**The main limit.** The game's mission logic lives in its scripts, and those are encrypted on disk. We did not try to break that, because it is out of scope. So we know *what* the missions and menus are, but not yet the exact internal switches that start a mission at checkpoint 3. Those have to be found by watching the game while you play (Phase 2).

## 1. What we can replay

**170 missions and activities are catalogued** (Confirmed, from the game's own text). [missions.csv](missions.csv) has one row per mission.

| Kind | All | In the game's own replay list |
| :--- | --: | --: |
| Story | 74 | 70 |
| Heist | 25 | 22 |
| Side character | 23 | 4 |
| Stranger story | 15 | 0 |
| Compound (a place, not a mission) | 11 | 0 |
| Side job | 9 | 6 |
| Feature tutorial | 6 | 6 |
| Hangout | 6 | 2 |
| Contact | 1 | 0 |
| **Total** | **170** | **110** |

**"In the game's own replay list"** means the game ships a replay description for that mission (`PROG_<ID>_DESC_REPLAY`). These 110 are the realistic targets. Confidence: high that these are the game's replayable missions (Confirmed text; Assumed that the list is complete).

**Checkpoints.** We do *not* know checkpoint numbers yet: they are inside the encrypted scripts. What we have is in [checkpoints.csv](checkpoints.csv) (1,425 rows):

- **38 launch variants** (Confirmed names). These are alternate starts such as day/night, early/late, or which earlier choice you made.
- **1,387 objective lines** such as "Go to the ~o~boat~s~" (Confirmed text). They are matched to missions with medium (370) or low (1,017) confidence, and they are **not in story order**.
- For the 110 replay-list missions, objective data is matched with high confidence for 19, medium for 52 and low for 20; 19 have none.

So a menu could show *names* for checkpoints, but which internal checkpoint number each one is must be learned in play.

**Unsafe or not replayable** (Assumed from the game's descriptions; nothing was tested in game):

- **Branching finale:** `BIL_FINAL`, `BIL_PENT` and its variants. The ending branch depends on an earlier choice.
- **Not a mission:** `FIN_CONT` (the game's own "return to before the finale" option); `CMP_*` compounds; `AIR_PLAN`, `AIR_TRSTP` (planning scenes); `CSS_MISCV/MISJV/MISTV/MISZV/MISP` (sub-steps of one stranger story).
- **Start depends on earlier results:** `AIR_FINAL`, `AIR_CATER`, `MTL_CHECK`, `BIL_MOTEL`. The menu must pick a variant.
- **Change the world for good:** `ROB_DEATH`, `AIR_FINAL`, `BIL_HOUSE`, `COM_KBOS_CLEAN`. They are only safe inside a replay that is fully undone afterwards.
- **Prologue / credits:** `INT_CRED`, `INT_PROLO`.
- **Not in the replay list:** the other 60 IDs. The game's own replay flow may refuse them.

## 2. How it would work

### What the game already has (Confirmed in its text)

- A **fail screen**: "Failed", "Retry Checkpoint", "Skip Checkpoint", "Restart Mission", "Quit Mission", "Retry or continue to the game."
- A **"Mission Replay"** screen ("Replay", "Replay Task?") with the 110 per-mission descriptions.
- A post-finale "return to the game before the finale" option (`FIN_CONT`).

This corrects the first version of [mechanism.md](mechanism.md), which said this text did not exist. A search limit in its tool had skipped the one large table that holds it; [mechanism.md §4](mechanism.md) has the correction.

**Assumed:** like GTA V, this replay screen runs a past mission and then puts you back without keeping the result, and "Retry Checkpoint" restarts the mission script at a stored stage. If so, our menu should *ask the game to do it* rather than rebuild it.

### What Larp gives us (Confirmed in Larp's source)

- **No mod menu today.** `LARP_TRAINER=1` only shares the pad with a third-party menu, and no such menu is installed. The only in-game UI is the F10 settings overlay.
- **No way to call game script functions.** Larp cannot start missions, fade the screen or teleport.
- **It owns the save files.** Your 16 save slots (`SARC0000`–`SARC0015`) are plain folders that Larp writes itself, so copying and restoring them is easy and safe.
- **It has a per-frame hook on the game's update thread.** This is where later "start mission" calls would run.
- **Upstream will not take a mod menu** (issue #3133). It would live in your fork, `Kabosune/larp`, switched on by `LARP_MISSION_REPLAY=1`.

### Where the page goes: the F10 overlay, not the `LARP_TRAINER` page

You asked for the page as an addition to Larp's in-game menu, in your fork. Larp has two things that sound like a menu. The F10 overlay is the right host ([larp-menu.md §1](larp-menu.md)):

- **The `LARP_TRAINER=1` "trainer"** is only a 4 KiB shared memory page (§1.2). Larp writes your pad buttons into it so that an *external* menu DLL can borrow them. It has no drawing, no menu and no game logic. Building on it would mean writing a whole separate menu DLL, and such windows are invisible with frame generation on (issue #4643).
- **The F10 overlay** (§1.1) already draws inside Larp's own frame, so it shows with frame generation. It already takes pad and keyboard input and blocks the game while it is open, and it is in the same program as Larp's save store and game-update hook.

So the Mission Replay page is a **new page of the F10 overlay** in `Kabosune/larp`. Its existing tabs are setting = value lists, so the page gets its own list → checkpoint → action layout, reached from F10 like the other tabs. `LARP_TRAINER` stays as it is, so a third-party menu can still use it.

### The recommended path, end to end

1. **Back up first.** Before the feature does anything, it copies your saves and Larp settings to a dated folder under `D:\Games\Larp\backups\`, the same pattern you already use.
2. **Menu.** A "Mission Replay" page in Larp's F10 overlay. It lists the 110 replay-list missions from the catalog, grouped by strand.
3. **Mission starts, by save library (Phase 1).** For each mission the menu keeps a copy of a save made at its start; your own backup folders can seed it. "Replay" puts that save back **into the slot number it came from**, after backing that slot up, and you load it from the game's Load menu. (Each save records its own slot number and container name inside it, and Larp ignores a version whose manifest names another slot; both Confirmed. So moving a save to a *different* slot would need rewriting, and is left out.) "Back to my story" puts all 16 slots back exactly as they were.
4. **Checkpoints and one-click starts, by the game's own systems (Phases 2–3).** Once we have learned, while you play, how the game opens its Mission Replay screen and how "Retry Checkpoint" stores the stage, the menu asks the game to "replay mission X" or "retry at checkpoint N". Before every such action the menu snapshots all save slots, and it restores them afterwards.

### Alternatives, ranked

| # | Approach | Gives | Effort | Risk to your story |
| :-: | :--- | :--- | :--- | :--- |
| A | **Save library** (Phase 1) | Mission starts you have a save for. No checkpoints. | Low | Very low: real slots are backed up and restored byte for byte |
| B | **Drive the game's Mission Replay and Retry Checkpoint** (Phases 2–3) | Any listed mission, any checkpoint, one click | High, and the result is not guaranteed | Medium; covered by snapshot/restore around every action |
| C | **Write mission/stage values in script memory ourselves** | The same as B, if B's screens cannot be driven | High | Higher: wrong values could end up in an autosave. Same protection as B |
| D | **Start the mission script directly** | Fast starts once found | Medium | High: missions expect set-up the game does first, so soft-locks are likely |

## 3. Build plan

All work happens in your fork and in this repo. The menu only touches `D:\Games\Larp` when you run it. Every phase that can write saves starts with the backup in step 1 above.

| Phase | You get | It needs | Risk to your story save, and the protection | Rough size |
| :-- | :--- | :--- | :--- | :--- |
| **0. Backup + first live test session** | A dated backup of `data\` (saves, `settings.ini`, `menu_style.ini`) plus `options.ini`, `controls.ini` and `bin\launch.ps1`. Answers to: (a) does the game's Load menu see a slot restored while the game is running; (b) does the autosave slot change at mid-mission checkpoints; (c) the first R1/R3/R5 logs. Steps in §4. | Part A: your current Larp, today. Part B: a logging-only "diag" build from the fork, about 2 days of work first. | None: Part A changes one slot and is undone at the end; Part B only reads. Backup first. | Small: 2–3 days (mostly the diag build) |
| **1. Mission Replay page (save library)** | The page with 110 missions. Buttons: "Save this as mission start" (captures the newest save into the library), "Replay" (restores into the save's own slot) and "Back to my story" (restores all 16 slots). The library is seeded from your existing `saves N …` folders, matched by mission name in the save header (Confirmed readable). | Phase 0 check (a). If the game does not rescan, the page tells you to go back to the title screen first. | Very low. A full backup is taken before the first use; a slot is backed up before it is replaced and "Back to my story" puts it back byte for byte. | Medium: about 1,000 lines of Rust in the fork, about a week |
| **2. Learn the game's internals (diagnostics only)** | A log, made while you play, of: which scripts run (R1), mission start/end events with mission IDs (R5), which game functions a mission start calls (R3), which values change at a checkpoint, fail, retry and Mission Replay (R4), plus Larp's story-flag reader (open PR #3744). | The first live session (§4, Part B) plus 1–2 more of about 30 minutes: start a mission, reach a checkpoint, fail, use Retry Checkpoint, open Mission Replay if you can find it. The steps R1–R5 are in [mechanism.md §6](mechanism.md). | Low. The logging build only reads, but a crash is possible, so saves are backed up before each session. | Medium to large: 1–2 weeks. **The outcome is not guaranteed.** |
| **3. One-click replay and checkpoint jump** | "Replay mission X" and "Start at checkpoint N" buttons, done through the game's own Mission Replay / Retry Checkpoint path (B), or by writing the values ourselves (C) if that path cannot be driven. Checkpoint names come from the catalog and are confirmed in play. | Phase 2 results. One test session per mission strand. | Medium, and fully covered: before each action the menu snapshots all 16 slots and restores them afterwards, so an autosave made during a replay cannot stick. The unsafe missions in §1 are hidden or marked. | Large: 2–4 weeks. Depends on Phase 2. |

**Recommendation.** Approve Phases 0 and 1 now. They are cheap and safe and give you mission replays from saves. Decide on Phases 2 and 3 after Phase 0, once we know whether checkpoints autosave. If they do, the save library also covers checkpoints and Phase 3 becomes much smaller.

## 4. First live test session

Two parts. **Part A** needs nothing new and can be done today. **Part B** needs the logging-only diag build from the fork; we will ping you when it is ready.

### Before anything: back up (both parts)

1. Close the game and Larp completely.
2. In PowerShell, run (it only copies, nothing is deleted):
   ```powershell
   $b = "D:\Games\Larp\backups\$(Get-Date -Format yyyy-MM-dd)-pre-mission-replay"
   robocopy D:\Games\Larp\data "$b\data" /E
   Copy-Item D:\Games\Larp\options.ini, D:\Games\Larp\controls.ini, D:\Games\Larp\game-dir.txt $b
   Copy-Item D:\Games\Larp\bin\launch.ps1 $b
   ```
3. Check that `$b\data\7952987A\saves` exists and holds 16 `SARC…` folders. If anything goes wrong later, copying `$b\data` back over `D:\Games\Larp\data` (game closed) returns you exactly to this point.

### Part A: can a save be swapped while the game runs? (about 10 minutes, current Larp)

This uses slot 10. Right now slot 10 holds a **Feng Shui** save; your older folder `saves 4 petted cat` has an **Unwanted Attention** save in the same slot (Confirmed from the save headers).

1. Start the game with `series-x.cmd` as usual, and open **Load Game**. Note what slot 10 shows. Leave the game on that screen.
2. In Explorer, open `D:\Games\Larp\data\7952987A\saves\0009000000000001\00000000-0000-0000-0000-00007952987a\SARC0010~f3ad3ae1a05a861f\`. It holds a folder `v2`.
3. Copy the folder `v1` from `D:\Games\Larp\data\7952987A\saves 4 petted cat\0009000000000001\00000000-0000-0000-0000-00007952987a\SARC0010~f3ad3ae1a05a861f\` into that slot folder, then rename the copy from `v1` to `v9`. Larp always uses the highest `v` number, and the next time it reads the slot it **deletes the older `v2`** (Confirmed in `xgamesave.rs` `current()`), which is why the backup matters.
4. In the game, back out of Load Game and open it again. **Report:** does slot 10 now say *Unwanted Attention*? If yes, load it and report whether it loads normally. If no, quit to the title screen, open Load Game again and report what it shows.
5. Quit the game. In the slot 10 folder, delete `v9` and copy `v2` back from the same folder inside your backup (`$b\data\7952987A\saves\…\SARC0010~f3ad3ae1a05a861f\v2`). Slot 10 is then your Feng Shui save again. Restoring the whole backup works too.

### Part B: watch the game run a mission (about 30 minutes, diag build)

1. Do the backup again (a new dated folder).
2. Replace `bin\larp.exe` with the diag build we send. Keep the old one as `bin\larp.exe.bak`.
3. Start it from a command prompt in `D:\Games\Larp`: `set LARP_MISSION_DIAG=1` then `series-x.cmd`. It only reads the game and writes `logs\mission-diag.log`.
4. Load your latest **Feng Shui** save and write down the clock time for each of these steps:
   1. Start the next story mission and play to its **first checkpoint**.
   2. Fail on purpose (die, or lose the target). At the fail screen pick **Retry Checkpoint**.
   3. Fail again and pick **Restart Mission**.
   4. Fail again and pick **Quit Mission**.
   5. Open the pause menu and look for anything called **Mission Replay** or **Replay**. If you find it, replay any mission for a minute, then quit it.
5. Close the game and run `bin\larp.exe zip-logs`.
6. **Report back:** the ZIP from `logs\`, your list of clock times, where (if anywhere) you found Mission Replay, and whether the game autosaved during the mission (the autosave icon). The diag log also records every save write, which answers question (b).
7. Put back `bin\larp.exe.bak` as `bin\larp.exe`.

What Part B unlocks: the log ties each step to the running scripts (R1), the mission start/end events with their mission IDs (R5), the game functions called when a mission starts (R3) and the values that change at a checkpoint, retry and replay (R4). That is what Phase 3 needs to jump to checkpoints ([mechanism.md §6](mechanism.md)).

## 5. Questions for you

1. Have you seen a "Mission Replay" option anywhere in the game (pause menu, phone, after the finale)? If so, where?
2. Is it OK for "Replay" to temporarily replace a save slot (backed up first, put back with "Back to my story")?
