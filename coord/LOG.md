# Integrator log

## Wave 1 — claude-lead (2026-11-23/24)
Assigned T017 (claude-2), T018 (claude-3), T004a (claude-4), T002a (claude-5). T017 and T004a were cut off by an API usage limit and resumed on the same branches. All four merged; none rejected.

- **T018 merged.** `*Store` names: 36 run starts + 7 tail-merged = 43; 42 with a name function, 38 with a direct caller (`exe_addrmap.py stores`). 35 store↔extension links, 0 with address evidence. `AnimSceneStore` is `#as` (`zas`/`ias`/`#as` in registry `0x0618D9A0`), not `#asc`.
- **T002a merged.** New hot file `tools/gta6_paths.py`; 9 archive tools take `--game-dir` with optional archive positionals; `tests/test_path_args.py` (11 tests) checks 29 documented command lines still parse. Removed `rpf9_shaders.py` default extract path inside the repo.
- **T017 merged.** `blockreaders`: 224 dense handler blocks (405,027 B); 131/224 have a non-startup reader vs 39–65/224 for random same-size windows. The largest block `0x09DBE8D8` has 0 readers, but so do 415/1,000 random windows of its size, so "native table = largest block" is not supported. 221/224 writers link head `0x0ABCE390`; Hypothesis: one deferred-registration list registering into `0x0ABCD240` via `0x00C884B0` (16,255 of 20,241 handlers call it).
- **T004a merged.** Verification sections for `rpf9.md` and `world_and_mounts.md` + `tools/doc_verify_rpf9.py`. 2,637 nested RPF9 headers in 17/22 archives; 22/22 header invariants; `common.rpf` 954 intact zlib streams (doc said 955+); `CDataFileMgr` fileTypes 115 distinct / 1,063 entries (BOM-aware); corrected `PERMANENT_ITYP_FILE` 163→248 and `RPF_FILE` 65→64.
- **Follow-up rows added:** T002b, T002c, T002d (path args batches 2–4), T019 (vfs_map store list + BOM bug + modding_vfs doc), T020 (streaming whole-file reads + `KEY_NAMES` labels), T021 (doc output-path hygiene), T022 (native-registry follow-up).

## Wave 2 — claude-lead (2026-11-24)
Assigned T004b (claude-6), T019 (claude-7), T022 (claude-8), T002b (claude-9). Merged 3, 0 rejected, 1 blocked.

- **Integrator fixes on main.** I merged T004a without running `tests/test_path_args.py`; its inline `# comments` in `docs/rpf9.md` broke 3 doc-line tests. Fixed the test to strip trailing comments. After the wave 2 merges, T004b's PowerShell pipelines (`| Select-String`) broke 5 tests in `test_path_args_b.py`; both doc-line tests now stop at a `|` token. All 4 test modules pass.
- **T004b merged.** Full Verification for `executable_scarlett.md` + `tools/doc_verify_exe.py`. Reproduced: 120,181,760 B (114.61 MiB), 10 sections, 299,257 `.pdata` entries (515 chained), 68 DLLs / 587 imports, 209 MSVC RTTI names with 0 `@rage@@`. Corrected: sizes are MiB; the "65 VFS paths" are 64 + 1 `ms-windows-store://` URI; no WebSocket imports in libHttpClient. `-fno-rtti` is now labeled Hypothesis.
- **T019 merged.** `vfs_map.py stores-crossref` gives 43/43 stores (from `exe_addrmap` by import); BOM-aware XML scan gives 115 fileTypes / 1,063 entries on T004a's three archives (matches `doc_verify_rpf9`) and 117 / 1,066 / 2,937 filenames on vfs_map's default four; `--legacy-no-bom` reproduces the old 109 / 233 / 1,065. `modding_vfs_architecture.md` rewritten with Verification; pack table corrected.
- **T002b merged.** 8 more tools use `gta6_paths`; 64/64 previously-accepted documented command lines parse identically; 3 exports byte-identical old vs new.
- **T022 blocked.** The worker stopped after a safety check halted it: locating the runtime script-native lookup/dispatch path is close to building hooking tooling. No work was done. Needs a scope decision from the repo owner before anyone continues the native-registry line (§4.11–4.12 Q4).
- **Follow-up rows added:** T023 (`exe_inspect.py` subsystems/rtti/store-list fixes + `camera_system.md` `-fno-rtti` wording). Still open from before: T002c, T002d, T020, T021.
