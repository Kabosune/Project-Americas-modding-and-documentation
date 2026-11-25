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

## Wave 3 — claude-lead (2026-11-24)
Assigned T002c (claude-10), T002d (claude-11), T020 (claude-12), T023 (claude-13). Merged 3, 0 rejected. T020 was cut off by an API usage limit; I resumed it on its branch, and it will be reviewed with wave 4.

- **T002c merged.** 5 inspectors take `--game-dir` and have optional archive positionals; bare cross-link flags (`--audio-config`, `--cross-link-awc`, `--ttdb`, …) default to the game-dir archive. 41/41 documented lines parse to the same values as before, and 7 real runs gave stdout identical to the old code. No `--out`, because none of the 5 tools writes files. Re-ran: 45 tests OK; `packs_inspect grid-atlas` → 4 GridAtlasInfo.
- **T002d merged.** 6 tools have dropped their hard-coded `d:\Games\GTA6`. `world_linker` now gets its cache path from `hash_resolver.default_cache_path()`. 49/49 documented lines parse; the README.md:129/131 exports are byte-identical old vs new. Re-ran: 49 tests OK; writing into the game dir is refused (rc=1, no file created). Behaviour change: `pbr_glb_builder inspect-shader` now does the TTDB lookup by default (`--no-ttdb`).
- **T023 merged.** `exe_inspect subsystems` reports 64 VFS paths + 1 non-VFS URI and 43 `*Store` names (36 + 7 tail-merged, the same set as `exe_addrmap stores`). `rtti` groups 209 names as std 114 / xbox 83 / `<global>` 12, reading 5 names past the old 200-char cut-off. Re-ran all three numbers, plus `vfs_map mounts` → 64. `camera_system.md` now labels `-fno-rtti` as a Hypothesis.
- **Tests on main:** `test_help`, `test_path_args{,_b,_c,_d}`, `test_vfs_map`, `test_exe_inspect` all pass.
- **Follow-up rows added:** T024 (`executable_scarlett.md` refresh after T023), T025 (`vfs_map` prints non-VFS URIs + `modding_vfs_architecture.md` 65→64), T026 (`ui_script_audio_meta.md` Verification + streaming), T027 (`cmd_stores` reuses `store_name_rvas`), T028 (Verification sections for older docs, split per doc). Wave 4 assigned: T021 (claude-14), T024 (claude-15), T025 (claude-16), T026 (claude-17).

## Wave 4 — claude-lead (2026-11-24)
Assigned T021 (claude-14), T024 (claude-15), T025 (claude-16), T026 (claude-17), and reviewed T020 (claude-12, resumed from wave 3). Merged 5, 0 rejected. The user asked to wrap up, so no wave 5 was started.

- **T020 merged.** New `tools/stream_scan.py` (`FileView`, chunked `inflate`). 6 tools scan with bounded memory. Selftest 52,988/52,988 checks. Worker reports 16/16 runs byte-identical vs main, also with window borders forced every 4,099 B. I re-ran `rpf9_shaders summary` and `rpf9_scan xml common.rpf --max-mb 64` myself: identical to main. Peak memory: `rpf9_shaders summary` 417.3→56.4 MiB, `pso_decode verify` 518.0→72.3 MiB. `KEY_NAMES` labels fixed (identifiers only). The worker reports one `taskkill /F /IM python.exe` during its runs, which would have killed any Python process running at that moment; the other workers' verification all completed afterwards.
- **T024 merged.** `executable_scarlett.md` §4/§5/§6 refreshed: RTTI std 114 / xbox 83 / `<global>` 12. I re-ran the regex check (`209 209 5`): 4 names are longer than the 200-char window and 1 ends in `Z@`, not 5 truncated as T023 said.
- **T025 merged.** `vfs_map.py mounts` prints 64 VFS paths + 1 non-VFS URI (re-ran). `modding_vfs_architecture.md` and README now say 64 + 1.
- **T021 merged.** 32 command lines in 12 docs + 8 README lines no longer write to `%TEMP%` or into the repo. `world_and_mounts.md:138` now quotes current BOM-aware figures; I re-ran 117 / 1,066 / `PERMANENT_ITYP_FILE 248`.
- **T026 merged.** `ui_script_audio_meta.md` gained Verification V1–V6 and 10 corrected numbers. `ui_audio_meta_inspect` streams, with stdout byte-identical on 8 variants (`ui-scan` peak 673→40 MiB). I re-ran 87 GFx movies / 75 YTDs, 241,999 objects / 227,897 in tid 1..48, `AA AA AA AA` 13,726 / 14,102.
- **Tests on main:** `test_help`, `test_path_args{,_b,_c,_d}`, `test_vfs_map`, `test_exe_inspect`, `test_ui_audio_meta` all pass.
- **Follow-up rows added:** T029 (`pso_decode scan` LSCH crash), T030 (shared `KEY_NAMES`), T031 (remaining unbounded reads), T032 (integrator-only `hash_resolver` cache/game-dir + helpers). Still open: T027, T028. T022 is blocked pending an owner scope decision.

## Time & weather mod, phase 1–2 tooling — claude-lead (2026-11-24)
The owner asked for a single-player time/weather control mod on Fireball. Scope set by the owner: reads and writes of title *data* through Fireball's guarded `title_mem_*_u32` are in; native-dispatch mapping stays out (T022 stays blocked). I did T033/T034 myself (lead as worker) and merged both.

- **T033 merged.** `weather_time_inspect.py hashes`: 168 WeatherTypes, 25 WeatherTypeDatas, 15 indirections, 2 cycles, 73 modifier names; 261 names (252 ignoring case), 0 joaat / 0 joaat_lower collisions; `clear` → `0x36A83D84` (the known RAGE hash of weather CLEAR). `--json` writes the anchor table + `weather_types.txt`.
- **T034 merged.** `state_scan_diff.py` (`info`, `weather`, `clock`), 7 synthetic tests. A Fireball-only snapshot is too slow: a guarded read cost 1,257 ns (VirtualQuery per u32, scratch benchmark), so a `.data` snapshot (17.8 M u32) would take ≥22 s. Snapshots therefore come from a new VIctory diagnostics hook.
- **Outside this repo (branches, not merged anywhere):** VIctory `claude-lead/state-snapshot` (`VICTORY_SNAPSHOT=<dir>`, diagnostics feature, clippy clean). fireball-core `claude-lead/time-weather`: `time_weather.fbplugin.dll` (hotkeys + F8 control window), `plugins/time_weather.py` reference, `state_scan.fbplugin.dll` research helper, CTest `fireball_plugin_examples_native` + 6 Python tests, all passing.
- **Rows added:** T036 (live scan session, needs the owner at the keyboard). T035 (doc) stays blocked on T036.

## Swarm run 2, wave 1 (prep) — claude-lead (2026-11-24)
Did T032 myself (hot files) before launching any workers, as the owner asked.

- **T032 done on main.** `hash_resolver.py`: `--cache` default `%TEMP%\gta6_hash_cache.json` → `D:\GTA6-work\hash_resolver\gta6_hash_cache.json` (`gta6_paths.default_out_dir`; `save_cache` creates the parent dir through `ensure_parent_dir`, which refuses paths inside the game dir). `--game-dir` now comes from `gta6_paths.add_game_dir_arg` and honours `GTA6_DIR`. Dropped `import tempfile`. `world_linker` follows automatically through `default_cache_path()`. `docs/resolved_schemas.md` lines 54/68/232 updated. I skipped the optional `gta6_paths` helpers because no tool needs them yet.
- **Checks.** Test list (9 modules incl. `test_state_scan_diff`): 86 tests OK. `hash_resolver.py --fast harvest` wrote `D:\GTA6-work\hash_resolver\gta6_hash_cache.json` (3,944,192 B, 242,795 unique strings in that `--fast` run). `lookup CMapData` runs without the game.
- **Follow-up row added:** T037. The `resolved_schemas.md` §2.1 harvest table leaves out the `exe_rdata:game_scarlett_master.exe` source (+106,603 strings in the `--fast` run).
