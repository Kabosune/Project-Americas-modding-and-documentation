# Mission Replay — Verified Retail 1.0.2.1 Findings

## 1. Overview

This document records the runtime and static findings verified against *Grand Theft Auto VI* retail build `1.0.2.1` (`game_scarlett_master.exe`, TitleId `7952987A`), superseding the *Assumed* sections of [00-study.md](00-study.md) and [mechanism.md](mechanism.md).

All executable addresses are RVAs from the loaded title image base (`title+0x...`), little-endian unless stated, and sizes are in bytes. No game assets, encryption keys, or disassembly listings are included.

| Topic | Retail `1.0.2.1` Finding | Status |
| :--- | :--- | :--- |
| Root story controller | `story000` (`0x5b5eeffe`) orchestrates all mission triggers, ambient teardown, story flags, and script launches (via `shared` `0x08d17348`, `0x17ca1d94`, and `0xb63fe7d7`). | **Confirmed (live)** |
| Runtime mission/content registry | All `4,454` `ContentDef` records live in RAM Swiss-tables at `title+0xa922c08/c10`; `746` `.ysc` program hashes live in `ScriptStore` at `title+0x9dd7c48`. **`138 / 145`** `<CMissions>` entries mapped in [content-ids.tsv](content-ids.tsv). | **Confirmed (live + static)** |
| Save hot-swap & mid-mission saves | Save headers are cached at boot (hot-swap black-screens; swap + restart works). **Zero** mid-mission autosaves occur across stages, Retry Checkpoint, or Restart Mission; `SARC0015` writes only in free roam (~6 s after Quit Mission). | **Confirmed (live)** |
| `PROGRESS_MENU` (`0x14b6ffaa`) replay UI | **Unwired in retail `1.0.2.1`.** `0` items in `uiProgressDataset` set `ScriptEventHashParam` or `SelectionHintText`; `story000` does not register or poll `PROGRESS_MENU`. | **Confirmed (live + static)** |
| C++ `ContentManager` activation (`content_cb`) | `ACTIVATE_CONTENT_INNER(flag2=1)` + `INVOKE_CONTENT_CB(status=8)` works cleanly, but `story000` immediately rejects and frees (`DEACTIVATE_CONTENT_INSTANCE` `0x04a805d0`) any node not currently `AVAILABLE`, and accepted `status=8` only arms a world trigger (`state=0`). No C++ `FORCE_START_MISSION` native exists. | **Confirmed (live + static)** |
| `story000` flow-jump launch (`T17881::Jump`) | Invoking `08d17348:T17881::Jump` on the `story000` script thread launches auto-start missions directly and arms map-trigger missions in free roam. **Triggers real `SARC0015` autosaves** — requires save sandboxing (`REPLAY_SAVE_SANDBOX`) or prior backup. | **Confirmed (live)** |

---

## 2. Runtime `ContentDef` Swiss-Tables & `ScriptStore`

### 2.1 On-Disk Manifests vs. Encrypted `ContentDef` Data

- **`common.rpf @ 0x219000`** (`33,563` B, unencrypted zlib XML): `<CMissions>` (v3) manifest listing **`145`** replayable mission entries (`UniqueMissionIndex` `1..146`) with `<MissionId>`, `<Description>` (`PROG_*_DESC_REPLAY`), and `<TextureName>` (`GRID_SML_L_CH1_*`). Contains neither `ContentId` GUIDs nor `.ysc` script hashes.
- **`story000_script.rpf` Nested #2** (`2,309` unencrypted RAGE 9 PSOs, root `LSCH = 0xF4FC446B`): per-script metadata graphs whose root `0xACEC22BE` (`lit:Name`) field holds the `.ysc` program hash (e.g., `PSO @ 0x489a000`, `73,608` B, holds `CSC_TRH_CHART`'s `.ysc` hash `0x1689ef4b` and all 3 live checkpoint stage hashes `0x33824f3b`, `0x8b218caa`, `0x36a84c36`).
- **`ContentDef` records (`parStructure` root `0xD74D16E6`, element `0x199C43CD` at `title+0x699a040`):** Encrypted at rest and loaded at boot by `CDataFileMgr` (`title+0x2b28580`) directly into static `.bss` Swiss-tables in RAM.

### 2.2 Live RAM Table Layout

| Static RVA (`title+`) | Type | Meaning |
| :--- | :--- | :--- |
| `0x0a922c08` | `u32` | Primary `ContentDef` Swiss-table `group_count` (`512` observed live) |
| `0x0a922c0c` | `u32` | Primary `ContentDef` Swiss-table `entry_count` (`4,454` observed live) |
| `0x0a922c10` | `*const Group` | Pointer to `group_count` Swiss-table groups (stride `0x110`: `+0x00..+0x0f` = 16 control bytes where `(ctrl & 0x80) == 0` is occupied; `+0x10 + slot*0x10` = `{ key_hash64: u64, def: *const ContentDef }`) |
| `0x0a922c18` / `0x0a922c20` | `u32` / `*const Group` | Secondary `ContentDef` Swiss-table keyed by `u32 [ContentDef + 0x10]` |
| `0x0a922d08` / `0x0a922d0c` / `0x0a922d10` | Swiss-table | Active `ContentInstance` map (`ContentId` -> live instance; pool at `0x0a922ec8`, foreground list at `0x0a922d4c/d50`) |
| `0x09dd7bc8` (`+0x80` = `0x09dd7c48`) | `ScriptStore` hash table | Separate-chaining table of all streaming `.ysc` hashes (`0x09dd7c48` entries, stride `12` B: `{ prog_hash: u32, slot_packed: u32, next_idx: i32 }`; buckets at `0x09dd7c58`, bucket count `409` at `0x09dd7c60`; `746` unique `.ysc` hashes live) |

### 2.3 `ContentDef` Struct Layout (`0xe0` = 224 bytes)

| Offset | Size | `parMember` Hash | Type | Verified Semantics |
| :--- | --: | :--- | :--- | :--- |
| `+0x00` | `16` | `0xe30a73b2` | `GUID128` | `Id` — 128-bit `ContentId` GUID (stored in raw memory byte order) |
| `+0x10` | `4` | `0xf8628ad3` | `atHashString` | `key` — unique per-`ContentDef` key (`joaat_lower(mission_id)` or launch-variant ID; equals `.ysc` hash for `35` compounds and `4` `ContactTip`s) |
| `+0x14` | `4` | `0xacec22be` | `atHashString` | `Name` — content/parameter name hash (NOT the story mission `.ysc` hash; passed as `start_args[0]` for free-roam/tutorial scripts) |
| `+0x18` | `4` | `0xcf0f5c35` | `atHashString` | `h18` — parent `mission_id` / activity ID hash (written to `GtaThread +0x420` on live mission threads) |
| `+0x1c` | `4` | `0xf60c0503` | `atHashString` | `EvType` — content category (`joaat_lower`) |
| `+0x20` | `1` | `0x92e2b1fe` | `ENUM` | Activation/trigger mode (`1` for almost all Story/Character/Contact missions; `3` bypasses rule check) |
| `+0x24` | `12` | `0x4b621302` | `BITSET` | `Flags` |
| `+0x60` | `4` | `0x6317cc33` | `atHashString` | Secondary template key (`0` on `StoryMission` / `ContactMission`) |
| `+0x64` | `4` | `0x77a7b28a` | `atHashString` | Direct `.ysc` script hash in `ScriptStore` for `710` ambient/encounter/hangout defs (`139` unique scripts); `0` on `104 / 104` `StoryMission`s and `109 / 120` `CharacterMission`s |
| `+0x80` / `+0x88` | `8` + `2` | `0xad61ef62` | `atArray<Rule*>` | `Rules` pointer (`+0x80`) and `u16` count (`+0x88`) for trigger coordinates/conditions |

### 2.4 Coverage & `EvType` Breakdown (`4,454` Live `ContentDef`s)

Walking all `512` Swiss-table groups (`4,454 / 4,454` readable) and `409` `ScriptStore` buckets (`746` hashes) resolved `19 / 30` `EvType` buckets and mapped **`138 / 145` (`95.2%`)** `<CMissions>` entries (**`106 / 110` (`96.4%`)** replayable [missions.csv](missions.csv) entries; `155 / 170` total) to live `ContentId`s. Full table: [content-ids.tsv](content-ids.tsv) (`207` unique `ContentDef` rows).

Primary mission `EvType` categories:

| `EvType` Hash | Resolved Name (`joaat_lower`) | Live Records | Role |
| :--- | :--- | --: | :--- |
| `0x303b6e25` | `StoryMission` | `104` | Main story & heist missions (`INT_*`, `AIR_*`, `BAN_*`, `BIL_*`, `CLB_*`, `COA_*`, `MTL_*`, `ANT_*`, `ROB_*`) |
| `0x9258e032` | `CharacterMission` | `120` | Side-character & stranger missions (`CSC_*`, `CSS_*`, including `CSC_TRH_CHART`) |
| `0x98eb7fe1` | `ContactMission` | `37` | Contact & safehouse missions (`COM_*`, `CTI_*`, `UP_*`) |
| `0xcbde051f` | *(unresolved)* | `102` | Feature tutorials (`FT_*`) & free-roam intros |

Of the `7` `<CMissions>` entries without a direct `ContentDef` match: `4` are parent/alias wrappers for already-matched entries (`CTI_PIL_RD_BC_PARENT`, `BIL_PENT`, `RecoverDropTipShackDonnieAlive`, `RecoverDropTipShackDonnieDeadUnknown`), `1` (`robbergetawaydriverprep`, `0x6a131547`) is directly in `ScriptStore`, and `2` (`AO_DEAL_T_SYNTH`, `AO_SHOW_L_EXP`) are multi-location ambient objectives (`AO_*`).

**`.ysc` script hash resolution:** No engine native returns a story mission's `.ysc` program hash. Live memory captures show `story000` loads `(trigger_ysc, mission_ysc)` directly from its own compiled script data onto its VM heap (e.g., for `CSC_TRH_CHART`, trigger script `0x3d03f188` and mission script `0x1689ef4b`).

---

## 3. `ContentManager`, `story000` Lifecycle & Checkpoint Internals

### 3.1 Live Script & Checkpoint Architecture

Live gameplay captures on `CSC_TRH_CHART` (*Island Dreams*, `.ysc` `0x1689ef4b`, `mission_id` `0x617a1865`, `ContentId` `dad9454f5818fc15 57599b2fff4dc204`) confirmed:

- **Thread spawning & binding:** `story000` (`0x5b5eeffe`) spawns child scripts via `START_NEW_SCRIPT_WITH_ARGS` (`title+0x03ddf420` → `0x03dec030` `scrThread::CreateThread`, executing inside `shared` `0x08d17348`), releases the streaming ref via `SET_SCRIPT_WITH_NAME_HASH_AS_NO_LONGER_NEEDED` (`title+0x04469bb0`), and binds the thread via `BIND_THREAD_TO_CONTENT` (`title+0x03e912e0`, executing inside `0x17ca1d94`), writing `ContentId` to `GtaThread +0x410..+0x41f` and `mission_id` to `+0x420`.
- **Checkpoint stage tracking:** The mission script (executing inside `0xb63fe7d7`) writes its active 32-bit stage hash to `GtaThread +0x424` via `SET_SCRIPT_STAGE` (`title+0x03e92240`) and registers it via `REGISTER_CONTENT_STAGE` (`title+0x044cb180`). On `CSC_TRH_CHART`, `+0x424` stepped through `0x33824f3b` → `0x8b218caa` → `0x36a84c36`.
- **Retry Checkpoint vs. Restart Mission:** On Retry Checkpoint, static `vm-window-A` globals `+0x398138` and `+0x39c2c8` carried `0x36a84c36`, the relaunched mission thread jumped directly to Stage 3, and `7` story flags cleared mid-mission remained cleared. On Restart Mission, the relaunched thread reset to `0x33824f3b` and restored all `7` flags.
- **Deterministic static `vm-window-A` mission globals (identical across reboots):**
  - `+0x322738`: mission-active boolean (`0 -> 1 -> 0`)
  - `+0x3a0eb8`: mission state (`0` = free roam, `2` = in mission, `1` = cleanup)
  - `+0x343b04`: active `mission_id` hash (`0x617a1865`)
  - `+0x328840..+0x32884f` & `+0x38d4f0`: active 128-bit `ContentId`
  - `+0x398138` / `+0x39c2c8`: Retry Checkpoint target / stored stage hash
- **Save cadence:** Zero saves occurred across 3 stages, Fail, Retry Checkpoint, and Restart Mission. `SARC0015` autosaved only in free roam (including ~6 s after Quit Mission).

### 3.2 `ContentManager` C++ Lifecycle RVAs

| Function / Symbol | RVA (`title+`) | Verified Behavior |
| :--- | :--- | :--- |
| `ACTIVATE_CONTENT_INNER` (wrapper `0x04a965a0`) | `0x01b9b970` → `0x01b9ba00` | Takes `(const ContentId16* [16B-aligned], u32* out_handle, const void* extra, u8 flag1, u8 flag2) -> u32 status`. Passing `flag2 = 1` bypasses `ContentDef` rule evaluation (`0x02b2d320`), allocates a `ContentInstance` from pool `0x0a922ec8`, inserts into active map `0x0a922d10`, and returns `status = 8`. If already active (`status == 0`), `GET_ACTIVE_CONTENT_HANDLE` (`0x0213b410`) retrieves the live handle. |
| `INVOKE_CONTENT_CB` | `0x01fc5c10` | Single binary caller: `ContentManager::Update` (`0x02b2cfbf`). Dispatches a 24-byte `{ ContentId[16], status: u32, handle: u32 }` payload to `story000`'s callback registered via `0x04a8dc60` in static globals `0x0a922db8` (`cb_func_id`), `0x0a922dbc` (`vm_domain`), and `0x0a922dc0` (`cb_thread_handle`), bracketed by `VM_GUARD_ENTER` (`0x00644b10`), `THREAD_LOOKUP` (`0x04f61f30`), and `VM_GUARD_EXIT` (`0x00644920`). |
| `SET_CONTENT_STATE_INNER` (wrapper `0x04a8ffc0`) | `0x0173cd90` → `0x0173cde0` | Transitions `[ContentInstance + 0x00]` between `0` (armed/background), `1` (transition), and `2` (foreground; appends to `0x0a922d50` and cancels conflicting `[other+0x50] == 1` ambient instances). Fires **zero** callbacks into `story000`. |
| `DEACTIVATE_CONTENT_INSTANCE` | `0x04a805d0` → `0x01a385c0` | Tears down `ContentDef` rules (`[def+0x80]`), removes the instance from `0x0a922d10`, and recycles the pool slot (incrementing generation). Distinct from read-only `GET_CONTENT_EVTYPE` (`0x04a834f0`). |

### 3.3 Why `content_cb(status=8)` Alone Cannot Force-Launch Arbitrary Missions

Live testing of `ACTIVATE_CONTENT_INNER(flag2=1)` + `INVOKE_CONTENT_CB(status=8, handle)` across 8 launches covering both completed (`INT_CHASE`, `COM_KBOS_SHOP`, `COM_KBOS_CLEAN`) and locked (`INT_PLNSH`, `INT_PRISO`, `INT_AIR`) missions proved a **two-layer blocker**:

1. **In-VM story-flow gating:** After receiving the handle and reading only immutable `ContentDef` properties (`0x4a82540` flags, `0x4a880b0` script/children, `0x4a81a90` mode, `0x4a89b40` exists — calling **zero** C++ completion or rule natives), `story000` checked its own in-VM story-flow table. Because none of the 6 tested missions were currently `AVAILABLE / ON OFFER` on the loaded save, `story000` marked its `ContentController` (`0x1716bad108`) aborted (`+0x78 = 0x4`, `+0x88 = 0xe`), cleared its handle slot, and called `DEACTIVATE_CONTENT_INSTANCE` (`0x04a805d0`) within ~0.3–0.5 s (8/8 launches). Blocking `0x04a805d0` only leaks pool handles because rejection already happened inside `story000`.
2. **Trigger-arming semantics only:** Comparing organic boot (`20 / 20` accepted handles, including `CSC_TRH_CHART` `0xa01`) and auditing `ContentManager` proved `content_cb(status=8)` **only arms a free-roam world trigger** (`SET_CONTENT_STATE(h, 0)` + `SET_CONTENT_READY` `0x04a8fed0`). Auditing all `963` wrappers in `0x04a80000..0x04a98000` (`152` `ContentManager` natives), `70+` in `0x04509000..0x0450b800`, and `150+` in `0x03e90000..0x03e94000` confirmed retail `1.0.2.1` contains **no** C++ `FORCE_START_MISSION`, `DEBUG_LAUNCH_CONTENT`, or `START_MISSION_REPLAY` native.

---

## 4. Proof That `PROGRESS_MENU` (`0x14b6ffaa`) Replay Is Unwired in Retail 1.0.2.1

Although `data.rpf` retains UI scaffolding (`map_scripted` `PRE_Tab_Progress` → `PRE_Tile_Replay` `PROG_TASKS` and `progress/screens/progress_sub_page_info` @ `0x12047000` binding `ItemScriptEventHotkey` to `PROGRESS_MENU` `0x14b6ffaa` via `rage__fwuiScreenInputScriptEventOperation` `title+0x022f8eb0` → `PUSH_UI_SCRIPT_EVENT` `title+0x01b96760` on `[title+0x074fc240]`), both static data and live runtime captures prove it is **unwired** in retail `1.0.2.1`:

1. **Static `uiProgressDataset` proof (`data.rpf @ 0x12010000..0x12034190`, full `2,372,401`-byte RBF + secondary `0x12035000..0x12036000`):** `uiProgressDataProvider::OnCurrentItemIndexChanged` (`title+0x023b3ed0`) reads `SelectionHintText` (`+0x60`) and `ScriptEventHashParam` (`+0x64`) from each `uiProgressItem`. Across the entire `uiProgressDataset` — including all 110+ mission cards under `missions_card` — **`0` items set `ScriptEventHashParam` or `SelectionHintText`**. Every mission entry defines only display/unlock metadata (`ID`, `UnlockId`, `LabelText`, `DisplayTiledTextureId`, `uiUnlockEvaluatorMission`, `HideIfLocked=true`, `PROG_*_DESC_REPLAY`).
2. **Runtime `story000` channel proof:** The `UIEVENTS` polling natives (`0x044cc5c0` `IS_EVENT_PENDING`, `0x044ccba0` `PEEK`, `0x044ccc00` `POP`) were called **`0` times** in live gameplay. Instead, `story000` uses `UIEVENTS_REGISTER_CALLBACK` (`title+0x044ccf90`) to register exactly **5 channels** at boot (100% resolved against `.rdata 0x061ca820`):

| Channel Hash | Resolved Name | Notes |
| :--- | :--- | :--- |
| `0xe1b6886f` | `PHOTOMODE` | Photo mode UI |
| `0x8d41e8ea` | `HOME_MENU` | Home / Landing menu |
| `0xf352993a` | `EXIT_GAME` | Exit confirmation |
| `0x01c46ad2` | `PAUSE_MENU` | Pause menu |
| `0x7ee5dfb9` | `MAP_MENU` | Map / Pause tabs (`map_scripted`) |

Neither `PROGRESS_MENU` (`0x14b6ffaa`) nor `ACTIVITY_LAUNCHER_MENU` (`0x56aa63a6`) is registered by `story000`. Six live `PUSH_UI_SCRIPT_EVENT(mgr, 0x14b6ffaa, ITEM_SELECTED, ...)` injections (`INT_CHASE` ×5 completed, `INT_AIR` ×1 locked) enqueued cleanly into `[mgr+0x28/+0x30]` and elicited `0` extra natives and `0` state changes from `story000`.

---

## 5. Live-Verified `story000` Flow-Jump Launch (`08d17348:T17881::Jump`)

> **Attribution (MIT License):** The `08d17348:T17881` VM method offsets, script-VM heap discovery pattern, and `storylist.h` flow-node table are derived from [`0x000NULL/vicehook`](https://github.com/0x000NULL/vicehook) by **Ethan Aldrich** (`src/flow.cpp`, `src/patterns.cpp`, `menu/storylist.h`), used under the MIT License.

### 5.1 Mechanism

Because retail `1.0.2.1` delegates all story-flow transitions and mission script dispatch to `story000`'s compiled bytecode, launching an arbitrary mission requires invoking `story000`'s internal flow controller (`08d17348:T17881`) directly on the `story000` script thread (inside a re-entrancy-guarded hook on `RUN` `title+0x03de1f10` using `NEWOBJ` `title+0x007cd470`, young/old VM arena bounds `0x0abce178` / `0x0abce1e8`, and GC collection counter `tls_heap + 0x3978`):

| `08d17348` Method / Engine Helper | Offset / RVA | Role |
| :--- | :--- | :--- |
| `RUN` (`script_call`) | `title+0x03de1f10` | Executes a script function reference `{ offset, program }` on `story000` |
| `NEWOBJ` | `title+0x007cd470` | Allocates a young-space VM object (bounds-checked against `0x200000`) |
| `T17881::IsRunning` | `0x38B3ED` | Queries whether story flow is currently running |
| `T17881::StopFlow` | `0x38B3B8` | Pauses story flow prior to jump |
| `T17881::StartFlow` | `0x38B381` | Resumes story flow (also required on every failure/recovery path) |
| `Comparer` / `Set::Add` | `0x3426C` / `0x1EFC10` | Constructs the target flow-node set passed to `Jump` |
| `T17881::Jump` | `0x7BC90E` | Jumps `story000` flow state to the target node set (`{ ctl, set, 30, 0, 1 }`) |

Cross-referencing `storylist.h` against the 110-mission replay catalog maps **`96 / 110`** replay-list missions cleanly (`80` exact ID matches, `11` canonical variant matches, `5` unique unnamed title matches; `14` unmapped/ambiguous entries safely excluded).

### 5.2 Live-Verified Node Behavior & Caveats

- **Auto-start nodes (`selfStart = true`)** — e.g., `INT_PROLO`, `INT_CHASE` (`0x8584206E`): immediately transition into the mission cutscene and foreground mission script upon `Jump`.
- **Map-trigger / world-armed nodes (`selfStart = false` or chapter-triggered)** — e.g., `COM_KBOS_SHOP` (`0xAA6777D0`), `INT_PLNSH`, `INT_AIR` (`0x8A13EAEB`), `MTL_WAKE` (`0xA03CE927`): move `story000` to the target chapter/story state and arm the mission trigger in free roam rather than immediately starting the foreground script.
- **Active-mission teardown caveat:** Invoking `T17881::Jump` while a foreground mission script (such as `INT_PROLO`) is already running does **not** cleanly tear down the active foreground script. Always initiate jumps from **free roam**.

### 5.3 Critical Save-Safety Finding (`SARC0015` Autosave Overwrite)

> [!CAUTION]
> **Live testing proved that `T17881::Jump` triggers real `SARC0015` autosaves reflecting the jumped chapter and story progression (observed live: e.g., `22.77%` *Discharge Time*).** Without isolation, a flow jump will **overwrite the player's real story autosave slot (`SARC0015`)** with the jumped progression state.

Any launcher implementing `T17881::Jump` must protect real saves before executing `StopFlow` / `Jump`:

- **Host `xgamesave` container sandbox (`REPLAY_SAVE_SANDBOX`):** Redirect all reads, writes, enumerations, and deletes on story containers (`SARC0000`–`SARC0015`) to a throwaway per-session overlay directory (seeding reads from the real save folder on first access and recording tombstones for deletes), while keeping the `Player` settings container writable without pruning real `SARC*` directories. Keep the sandbox active after the jump completes (because `SARC0015` autosaves in free roam after quitting or jumping) until the session ends or the user explicitly exits sandbox mode.
- **Offline fallback:** If running without a host save sandbox, take a full backup of `<saves-dir>` before jumping and restore it while the game is closed.

---

## 6. Verification

Static counts and structures in this document can be re-verified against a local `<game-dir>` (read-only) with existing repository tools:

```powershell
# Confirm <CMissions> XML presence in common.rpf (145 entries, UniqueMissionIndex 1..146)
python tools/rpf9_scan.py --game-dir "<game-dir>" common.rpf

# Confirm story000_script.rpf Nested #2 RAGE 9 PSOs (root LSCH 0xF4FC446B, incl. 0x489a000)
python tools/script_inspect.py summary "<game-dir>\pack\story000\story000_script.rpf"

# Confirm ScriptStore and executable address-map invariants on game_scarlett_master.exe
python tools/exe_addrmap.py verify --game-dir "<game-dir>"
```

Runtime findings (`ContentDef` RAM dump `4,454 / 4,454` across `512` Swiss-table groups, `ScriptStore` `746` hashes across `409` buckets, `CSC_TRH_CHART` stage/flag/save traces, `PROGRESS_MENU` 6/6 no-op proof, `content_cb` 8/8 `DEACTIVATE_CONTENT_INSTANCE` proof, and `T17881::Jump` live launches + `22.77%` *Discharge Time* `SARC0015` autosave observation) were captured from live diagnostic instrumentation sessions against retail build `1.0.2.1` (`game_scarlett_master.exe`, TitleId `7952987A`).

---

## 7. Open Questions

1. **Remaining `14 / 110` flow nodes:** Map or confirm exclusion reasons for the 14 replay-list catalog entries not yet matched in `storylist.h`.
2. **Direct checkpoint-stage jumping:** Validate whether writing a target 32-bit stage hash into `vm-window-A +0x398138` / `+0x39c2c8` and driving `story000`'s native Retry Checkpoint path reliably jumps to an arbitrary mid-mission checkpoint across missions beyond `CSC_TRH_CHART`.
3. **Clean mid-mission teardown before jump:** Identify the clean `story000` abort/quit transition so a flow jump can be triggered safely even when a foreground mission is already running.
