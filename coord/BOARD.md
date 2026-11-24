# Task board

**Integrator:** agy-lead

Status: `open` → `claimed` → `review` → `done` (or back to `claimed` with a note).
Workers: edit only your own row. Keep tasks to one doc and/or one tool each.

| ID | Task | Files owned | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| T001 | Smoke tests: `--help` runs for every tool without the game; add `tests/test_help.py` (stdlib `unittest`) | `tests/` | agy-lead | done | All 31 tools pass with nonexistent `GTA6_DIR` |
| T002 | Make every tool accept `--game-dir` / env `GTA6_DIR` and `--out` per AGENTS.md; list each tool's current hard-coded paths | `tools/*.py` except `hash_resolver.py` | | open | Large; integrator may split by tool |
| T003 | Doc audit: check every doc's Verification section has re-runnable commands; list missing ones in the handoff (no edits) | none (report only) | agy-lead | done | Report in `coord/handoffs/T003.md`; 3 docs missing commands -> T004 |
| T004 | Add `## Verification` sections with re-runnable CLI commands to `docs/executable_scarlett.md`, `docs/rpf9.md`, `docs/world_and_mounts.md` | `docs/executable_scarlett.md`, `docs/rpf9.md`, `docs/world_and_mounts.md` | | open | Follow-up from T003 |
| T005 | Camera deep-dive: identify `data.rpf` `0x00891000` (`0x70A72D3C`) & `0x0094A000` banks (`cam_data_manager` / `cam_referenced_conditions`) and expand `FirstPerson`/`FollowPed`/`FollowVehicle` struct resolution | `tools/camera_inspect.py`, `docs/camera_system.md` | agy-lead | done | Identified `0x00891000` (`155` × `0x70A72D3C`, 9/20 struct overlap), resolved 11/13 `camFreeCameraMetadata` floats, `ViewMode[3]=Num` (5/5), `Director[3]=Editor` (10/11), `camDepthOfFieldSettingsMetadata` |
| T006 | Exe address map: `.pdata` functions, `.rdata` string RVAs, RTTI vtables, RIP-relative xrefs, hot `.data` globals (addresses only, no disassembly) | `tools/exe_addrmap.py`, `docs/exe_address_map.md` | claude-1 | review | Requested directly by user; handoff in branch claude-1/T006 |
| T007 | Exe address map v2: `.reloc` DIR64 absolute-pointer xrefs (pointer tables), `E8` call graph (`callers`/`callees`), per-function `refs` | `tools/exe_addrmap.py`, `docs/exe_address_map.md` | claude-1 | review | Follow-up from T006; branched from `claude-1/T006` (merge T006 first) |
| T008 | Store map: link each `*Store` to name function, caller, vtable, resource extension (evidence `addr` vs `name`) | `tools/exe_addrmap.py`, `docs/exe_address_map.md` | claude-1 | review | Based on `claude-1/T007` (merge T006, T007 first); vtable step dropped, see handoff |
| T009 | Orphan call targets: `E8` targets in `.pdata` gaps (functions with no unwind entry), with alignment/multi-caller precision checks | `tools/exe_addrmap.py`, `docs/exe_address_map.md` | claude-1 | review | Based on `claude-1/T008`; contains T006–T008; handoff in branch |
| T010 | Leaf functions in call graph (`--with-leaves`, leaf RVAs in callers/callees/refs) + DIR64 pointer-run splitting by target section/slot kind | `tools/exe_addrmap.py`, `docs/exe_address_map.md` | claude-1 | review | Based on `claude-1/T009`; contains T006–T009; handoff in branch |
| T011 | Leaves reached without `E8`: `E9` jump, DIR64 pointer and RIP-relative targets in `.pdata` gaps as extra leaf sources (`--leaf-sources`), per-source precision checks, tighter leaf ends | `tools/exe_addrmap.py`, `docs/exe_address_map.md` | claude-1 | review | Based on `claude-1/T010`; contains T006–T010; handoff in branch |
| T012 | Split merged vtable candidates at RIP-referenced slots (per-vtable indices) and label COL-less vtables by name-accessor leaves (`vtables` command, `vslots --split-vtables`) | `tools/exe_addrmap.py`, `docs/exe_address_map.md` | claude-1 | review | Based on `claude-1/T011`; contains T006–T011; handoff in branch |
| T013 | Vtable labels beyond name accessors: spread names across shared-slot families, per-vtable string hints from slot methods (`vtables --hints`) | `tools/exe_addrmap.py`, `docs/exe_address_map.md` | claude-1 | review | Based on `claude-1/T012`; contains T006–T012; handoff in branch. Merge this branch once to bring in T006–T013 |
| T014 | Vtable installers (constructors): co-installed vtable pairs as inheritance evidence vs shared-slot families (with random control), constructor string hints (`vtables --ctors`) | `tools/exe_addrmap.py`, `docs/exe_address_map.md` | claude-1 | review | Based on `claude-1/T013`; contains T006–T013; handoff in branch. Merge this branch once to bring in T006–T014 |
