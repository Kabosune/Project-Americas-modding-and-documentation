# Integrator log

## Wave 1 — claude-lead (2026-11-23/24)
Assigned T017 (claude-2), T018 (claude-3), T004a (claude-4), T002a (claude-5). T017 and T004a were cut off by an API usage limit and resumed on the same branches. All four merged; none rejected.

- **T018 merged.** `*Store` names: 36 run starts + 7 tail-merged = 43; 42 with a name function, 38 with a direct caller (`exe_addrmap.py stores`). 35 store↔extension links, 0 with address evidence. `AnimSceneStore` is `#as` (`zas`/`ias`/`#as` in registry `0x0618D9A0`), not `#asc`.
- **T002a merged.** New hot file `tools/gta6_paths.py`; 9 archive tools take `--game-dir` with optional archive positionals; `tests/test_path_args.py` (11 tests) checks 29 documented command lines still parse. Removed `rpf9_shaders.py` default extract path inside the repo.
- **T017 merged.** `blockreaders`: 224 dense handler blocks (405,027 B); 131/224 have a non-startup reader vs 39–65/224 for random same-size windows. The largest block `0x09DBE8D8` has 0 readers, but so do 415/1,000 random windows of its size, so "native table = largest block" is not supported. 221/224 writers link head `0x0ABCE390`; Hypothesis: one deferred-registration list registering into `0x0ABCD240` via `0x00C884B0` (16,255 of 20,241 handlers call it).
- **T004a merged.** Verification sections for `rpf9.md` and `world_and_mounts.md` + `tools/doc_verify_rpf9.py`. 2,637 nested RPF9 headers in 17/22 archives; 22/22 header invariants; `common.rpf` 954 intact zlib streams (doc said 955+); `CDataFileMgr` fileTypes 115 distinct / 1,063 entries (BOM-aware); corrected `PERMANENT_ITYP_FILE` 163→248 and `RPF_FILE` 65→64.
- **Follow-up rows added:** T002b, T002c, T002d (path args batches 2–4), T019 (vfs_map store list + BOM bug + modding_vfs doc), T020 (streaming whole-file reads + `KEY_NAMES` labels), T021 (doc output-path hygiene), T022 (native-registry follow-up).
