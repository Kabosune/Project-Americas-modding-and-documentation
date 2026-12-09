# Mission catalog for a mission-replay feature

## Overview

This catalog lists the story missions, heists, side jobs, stranger stories, hangouts, tutorials and compounds,
plus whatever stage and checkpoint data the shipped **text tables** expose. It is the data a Larp mod-menu
"mission replay" page (pick a mission → start/replay → jump to checkpoint) would need.

Deliverables:

| File | What |
| :--- | :--- |
| `docs/mission-replay/missions.csv` | One row per mission ID (170 rows). |
| `docs/mission-replay/checkpoints.csv` | Launch variants and objective lines per mission (1425 rows). |
| `docs/mission-replay/extra_ids.txt` | Mission IDs that brute force recovered and I accepted by hand. |
| `tools/mission-replay/*.py` | The pipeline that builds the CSVs (stdlib only, `--help` works without the game). |

**The main limit:** compiled scripts (`.ysc`) and the script RPF TOC are encrypted at rest, and I did not try to
decrypt them (that is out of scope). So **real script names, script hashes, stage enums and checkpoint indices
are not in this catalog.** Everything here comes from plaintext localisation tables, the Larp save headers and
string scans of the executable's `.rdata`.

The CSVs contain short English strings (titles, one-line descriptions, objective lines) because the task asked
for `title_en`/`objective_en`. They are catalog data, not dumped assets. If that is too much for the repo's
"no game assets" rule, the integrator can strip the `*_en` columns and keep the label hashes.

## Layout (sources)

| Source | Location | Use |
| :--- | :--- | :--- |
| American text RPF9 | `data.rpf` nested RPF9 @ `0x11DE000` (1115 entries; 1114 PRD0 tables dumped) | All mission text. |
| Global table 898 | inside the above, one zlib stream > 1 MB, 36,888 strings | Mission titles, descriptions, replay descriptions, launch variants, fail/replay UI. |
| Per-mission tables | indices ~650–1092 of the same RPF9 | Objective text (`~o~`/`~e~` markup), labels `<ID>_<WORD>`. |
| story000 American RPF9 | `pack/story000/story000.rpf` @ `0x3578A8000` (1227 tables, 253,811 strings) | Dialogue subtitles; used only to harvest label candidates. |
| Larp saves | `D:\Games\Larp\data\<id>\...\SARC*\v*\1` | Header only: +0x18 four bytes `(0,a,b,c)`, +0x24 UTF‑16 save name = last mission title. Bodies are high-entropy and were not touched. |
| Executable `.rdata` | game exe | Only rich-presence keys (`Activity`, `Chapter`, `CompletionPercent`, …), `MissionGiver`, `BUDDY_MISSION_REACT_DRIVING_WRONG_DIRECTION`. No script names. |

### Label scheme in table 898 (resolved by joaat of upper-case names)

| Label | Meaning |
| :--- | :--- |
| `<ID>` | Mission title (e.g. `INT_CHASE` = "Gone Fishing"). |
| `<ID>_DESC`, `<ID>_DESC_PM` | Short description / pause-menu description. |
| `PROG_<ID>_DESC_REPLAY` | Replay-list description. 110 missions have one; this is the strongest sign a mission is in the native replay list. |
| `PROG_ROB` | "Robberies" category heading. |
| `<ID>_<VARIANT>` with the same title as `<ID>` | Launch variant (e.g. `INT_PRISO_TRIGGER_EARLY/LATE`, `BIL_PICK_DAY/NIGHT_TIME_START`, `ROB_BOAT_J/L`). |

Mission ID prefixes map to strands (`INT_` intro/prologue, `BIL_` Billfold/Port Gellhorn arc, `AIR_`/`BAN_` heists,
`COM_KBOS_` Brian, `CSC_*` side characters, `CSS_*` stranger stories, `HO_PAR_` hangouts, `FT_` feature tutorials,
`CMP_` compounds, …). The table is `STRANDS` in `build_catalog.py`. **Hypothesis:** it is inferred from titles and
descriptions, not from game data.

## Field semantics

### missions.csv

| Column | Meaning |
| :--- | :--- |
| `script_name` | Lower-case mission ID. **Hypothesis:** that the `.ysc` uses this name. It is unverified, and the test below came out at chance level. |
| `script_hash` | joaat(`script_name`). Inherits the same Hypothesis. |
| `mission_id` | Upper-case ID as used in text labels (verified: joaat matches a 898 key holding the title). |
| `title_label` | `<ID> (0xHASH)` key of the title string. |
| `title_en`, `desc_en`, `replay_desc_en` | English text of `<ID>`, `<ID>_DESC`, `PROG_<ID>_DESC_REPLAY` (falls back to a child `PROG_<ID>_*_DESC_REPLAY`). |
| `category`, `strand_or_character` | From the prefix table above (Hypothesis). |
| `flow_order` | Progress value `b/4` from Larp save headers whose save name equals this title. Only 8 missions have one. **Hypothesis:** that `b/4` is a story-progress counter (it rises monotonically with narrative order across the saves). |
| `checkpoint_count` | Number of rows in checkpoints.csv for this mission (variants + objective lines). Not a real checkpoint count. |
| `confidence` | `high` = has a replay description; `medium` = has a `_DESC`; `low` = title only. |
| `objective_table` / `objective_table_confidence` | Text table index assigned by alignment (see Method) and its confidence. |
| `notes` | Variants, alignment evidence and scores. |

### checkpoints.csv

| Column | Meaning |
| :--- | :--- |
| `kind` | `launch_variant` (a resolved `<ID>_<VARIANT>` label) or `objective_text` (an objective line from the mission's table). |
| `index` | Row order. For `objective_text` it is **hash-slot order inside the Swiss table, not story order**. |
| `stage_name_or_id` | Variant label, or the key hash for objective lines (stage IDs are not recoverable from text). |
| `objective_label` | Resolved label (`<ID>_<WORD>`) where joaat matched, else empty. |
| `confidence` | `medium` for variants and for objectives from a high-confidence table; `low` otherwise. |

## Method (reproducible)

All commands run from the worktree root. `O` is any scratch directory (I used `%TEMP%\mission-replay`).

1. Dump the text tables (American = language index 0):
   ```
   py -3 tools/mission-replay/text_dump.py dump --out "$O"
   py -3 tools/mission-replay/text_dump.py dump --archive pack/story000/story000.rpf --nested-offset 0x3578A8000 --out "$O"
   py -3 tools/mission-replay/text_dump.py gaps --nested-offset 0x11DE000
   ```
   `gaps` showed that the large "unreadable" region was one big zlib table (898), so `max_read` is 16 MB.
2. Harvest identifier candidates and resolve labels:
   ```
   py -3 tools/mission-replay/label_resolve.py harvest --out "$O" common.rpf data.rpf script.rpf pack/story000_restofworld/story000_restofworld.rpf pack/shared_minigame000/shared_minigame000.rpf pack/core_restofworld/core_restofworld.rpf
   mkdir -p "$O/s0"; py -3 tools/mission-replay/label_resolve.py harvest --out "$O/s0" --cache none pack/story000/story000.rpf pack/story000/story000_script.rpf
   py -3 tools/mission-replay/label_resolve.py resolve --out "$O" --text "$O/text_data_lang0.tsv" --suffix _DESC_PM
   cat "$O/label_candidates.txt" "$O/s0/label_candidates.txt" | sort -u > "$O/cands_all.txt"
   py -3 tools/mission-replay/label_resolve.py resolve --out "$O" --text "$O/text_data_lang0.tsv" --candidates "$O/cands_all.txt" --suffix _DESC --suffix _DESC_PM --result "$O/labels_resolved2.tsv"
   ```
3. Brute-force more IDs (one prefix per process; needs both `ID` and `ID_DESC`/`ID_DESC_PM` in table 898):
   ```
   py -3 tools/mission-replay/id_bruteforce.py --text "$O/text_data_lang0.tsv" --table 898 --prefix CSS_ --max-len 5 --confirm _DESC
   ```
   I ran this for each prefix listed in `STRANDS`. A two-hash match is still only about 32 bits of evidence
   (joaat state collisions), so I accepted hits by hand only when the title fit the strand. The accepted ones are
   in `docs/mission-replay/extra_ids.txt`.
4. Map IDs to objective tables (`<ID>_<WORD>` label hits):
   ```
   awk -F'\t' '$3==898 && $2 ~ /^[A-Z]{3}_/ {print $2}' "$O/labels_resolved.tsv" | grep -v _DESC | sort -u > "$O/ids_v1.txt"
   printf "AIR_PLAN\nAIR_TRSTP\nCOA_RAID\n" >> "$O/ids_v1.txt"
   py -3 tools/mission-replay/table_map.py --text "$O/text_data_lang0.tsv" --ids "$O/ids_v1.txt" --words "$O/label_candidates.txt" --out "$O" --text-words
   ```
5. Read save headers, then build the catalog:
   ```
   py -3 tools/mission-replay/build_catalog.py saves --out "$O"
   py -3 tools/mission-replay/build_catalog.py catalog --text "$O/text_data_lang0.tsv" --labels "$O/labels_resolved2.tsv" --objlabels "$O/objective_labels.tsv" --extra-ids docs/mission-replay/extra_ids.txt --saves "$O/save_headers.tsv" --out docs/mission-replay
   ```

How `catalog` assigns tables: candidate tables are those other than 898, with 2–1300 strings, that contain
`~o~`/`~e~` objective markup. Each (mission, table) pair gets a score: IDF-weighted proper-noun overlap with the
mission's title and descriptions, +8 if the title appears in the table, and +6 for each resolved `<ID>_*` label.
A monotone DP then aligns the alphabetically sorted IDs to ascending table indices, with a 4.0 match bonus.
**Hypothesis (strongly supported):** tables are stored in lower-case alphabetical order of mission ID. Anchors such
as `BIL_PRECI`→713, `COM_KBOS_CLEAN`→755, `COM_KBOS_SHOP`→761, `INT_PLNSH`→1059 and `ROB_BANK`…`ROB_VEH`→1081…1085
are all in order.

## Coverage

| Figure | Value |
| :--- | :--- |
| Mission IDs | 170 (story 74, heist 25, side-character 23, stranger 15, compound 11, side-job 9, feature-tutorial 6, hangout 6, contact 1) |
| With replay description (native replay list) | 110 (story 70, heist 22, feature-tutorial 6, side-job 6, side-character 4, hangout 2) |
| Objective table confidence | high 20, medium 65, low 35, none 50 |
| checkpoints.csv rows | 1425 = 38 launch variants + 1387 objective lines (370 medium, 1017 low) |
| Missions with at least one checkpoints.csv row | 89 |
| Missions with save-derived flow order | 8 |
| Resolved text labels | 3067 of 323,901 distinct key hashes |

**Coverage estimate (Hypothesis):** the 110 replay-listed missions are probably close to the full native replay
list, because every `PROG_*_DESC_REPLAY` string in 898 that I could read was resolved, apart from the one gap
listed below. Side content outside the replay list (60 IDs) is incomplete. CSC/CSS IDs were found only where
brute force reached them, and the stranger and side-character strands look larger than what I found.

## Debug / dev leftovers that enumerate missions or stages

- **Native replay and checkpoint UI strings in table 898**:
  - `FAIL_RESTART` "Restart Mission"
  - `FAIL_RETRY` "Retry Checkpoint"
  - `FAIL_SKIP` "Skip Checkpoint"
  - `FAIL_QUIT` "Quit Mission"
  - `MISSION_FAIL` "Failed"
  - unresolved keys `0x47AB6A68` "Mission Replay", `0x524883F8` "Replay", `0x8EBD195D` "Replay Task", `0x87B4A950` "Replay Task?", `0xF19917B1` "Retry or continue to the game.", `0x39140271` "Restart Challenge"

  The game ships a replay menu plus retry/skip checkpoints, so the mod can drive the native replay flow instead of
  building its own.
- **`PROG_<ID>_DESC_REPLAY`** (110) and **`PROG_ROB`** ("Robberies"): these are the replay list and its category
  headings.
- **Launch-variant labels** (38): these are alternate start states the script picks between, such as an
  early/late trigger, day/night start, which character you play, or a pass/fail result from an earlier mission
  (`AIR_FINAL_DATA_HACK_PASSED/FAILED`, `AIR_CATER_DHF/DHP/DHS`, `MTL_CHECK_HIGH/LOW_REL`,
  `BIL_MOTEL_VIOLENT/NON_VIOLENT`).
- **`FIN_CONT`**: "Return to the game pre-finale and progress toward 100% completion, or start a new game." This
  is a built-in post-finale rollback.
- **Not found:** no debug mission launcher, z-menu or j-skip strings, and no stage or script names in the exe
  `.rdata` (it is stripped). Any real debug launcher would be inside the encrypted scripts.

## Missions that are unsafe or impossible to replay as-is

All of these are **Hypothesis**, inferred from the descriptions and launch-variant labels. None was live-tested,
because the game was not launched.

| Mission(s) | Why |
| :--- | :--- |
| `BIL_FINAL` / `BIL_PENT` (+ `_B`, `_M`, `_B_BRIAN`, `_M_MENDEZ`) | Branching finale: the variant chosen depends on an earlier choice. Replaying the wrong branch could desync the ending state. `BIL_FINAL` has no replay description. |
| `FIN_CONT` | Not a mission. It is the post-finale "return pre-finale" switch. Do not list it as replayable. |
| `INT_CRED`, `INT_PROLO` | Prologue and credits sequences, mostly cutscene and tutorial. `INT_CRED` has no replay description. |
| `AIR_FINAL`, `AIR_CATER`, `MTL_CHECK`, `BIL_MOTEL` | Starting state depends on earlier results (hack pass/fail, relationship high/low, violent/non-violent). The mod must pick a variant, and the wrong one may break continuity. |
| `ROB_DEATH`, `AIR_FINAL`, `BIL_HOUSE`, `COM_KBOS_CLEAN` | One-way world changes (a crew member dies, a house is attacked/trashed, Donnie is dead). Replaying them after later progress may conflict with the current world state, so replay should run in the game's own sandboxed replay mode, never as a "start mission" in the live save. |
| `CSS_MISCV`, `CSS_MISJV`, `CSS_MISTV`, `CSS_MISZV`, `CSS_MISP` | Sub-steps (photos/info) of the "Missing Tourists" stranger strand. They are not standalone missions. |
| `AIR_PLAN`, `AIR_TRSTP` | Planning-room and training setup scenes for the airport heist, not standalone missions. |
| `CMP_*` (11) | Compounds and businesses (locations), not missions. They have no replay description. |
| `HO_PAR_*` (6) | Repeatable hangouts. Only 2 are in the replay list. |
| Any mission without `replay_desc_en` (60) | Not in the native replay list, so the native replay flow may refuse them. |

## Gaps (what could not be determined)

- **Script names, hashes, stage enums and checkpoint indices** are all inside the encrypted `.ysc`/script TOC.
  Test of the `script_name` Hypothesis: joaat(lower-case ID) matched 3 of 170 in story PSOs, 0 in `script.rpf` and
  1 (`coa_ship`) in the exe. That is chance level, so it neither confirms nor rules it out.
- **Objective order:** objective lines come in Swiss-table slot order. The real stage order needs the script.
- **Flow order:** only 8 missions have a save-based order. Everything else is ordered only by narrative inference,
  which is not in the CSV.
- **Unresolved items:**
  - table 1067: an ambulance mission (replay text "Lucia goes to get rid of the ambulance…") whose ID was not found
  - "Overly Ripe Grapes", "Takedown" and "It's an Old Term" in table 686 are not titled in 898
  - "Jason, Raul, and Lucia meet up in the planning room…" is probably `AIR_PLAN` (Hypothesis)
  - most `<ID>_<WORD>` objective labels are unresolved, so the CSV gives the key hash instead
- **Save `a` byte:** it might be a mission enum index (values 2, 5, 121, 8, 119, 6, 7, 9 for the 8 saves).
  **Hypothesis**, unverified.

## Verification

Run these after step 5. They print every figure in the Coverage section.

```
py -3 tools/mission-replay/build_catalog.py catalog ...   # step 5: prints category counts, table confidences, row count, replay-listed
py -3 - <<'EOF'
import csv, collections as C
m = list(csv.DictReader(open('docs/mission-replay/missions.csv', encoding='utf-8')))
c = list(csv.DictReader(open('docs/mission-replay/checkpoints.csv', encoding='utf-8')))
print(len(m), len(c))
print(C.Counter(r['category'] for r in m))
print(C.Counter(r['category'] for r in m if r['replay_desc_en']))
print(C.Counter(r['objective_table_confidence'] for r in m))
print(C.Counter((r['kind'], r['confidence']) for r in c))
print(len({r['script_name'] for r in c}), sum(1 for r in m if r['flow_order']))
EOF
wc -l "$O/labels_resolved2.tsv"   # 3067 resolved labels + header
```

Output (2026-12-09): `170 1425`; story 74 / heist 25 / side-character 23 / stranger 15 / compound 11 / side-job 9 /
feature-tutorial 6 / hangout 6 / contact 1; replay-listed 110; tables none 50 / medium 65 / low 35 / high 20;
checkpoint rows (launch_variant, medium) 38, (objective_text, medium) 370, (objective_text, low) 1017; 89 missions
with rows; 8 with flow order.

## Requested hot-file changes

- README.md: add a row "Mission replay catalog — `docs/mission-replay/catalog.md`, `tools/mission-replay/`".
- hash_resolver: the 170 mission IDs plus the `FAIL_*`, `PROG_*_DESC_REPLAY` and `PROG_ROB` labels could go into
  the shared name list.
