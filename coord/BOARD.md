# Task board

**Integrator:** claude-lead

Status: `open` → `claimed` → `review` → `done` (or back to `claimed` with a note).
Workers: edit only your own row. Keep tasks to one doc and/or one tool each.

| ID | Task | Files owned | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| T001 | Smoke tests: `--help` runs for every tool without the game; add `tests/test_help.py` (stdlib `unittest`) | `tests/` | | open | |
| T002 | Make every tool accept `--game-dir` / env `GTA6_DIR` and `--out` per AGENTS.md; list each tool's current hard-coded paths | `tools/*.py` except `hash_resolver.py` | | open | Large; integrator may split by tool |
| T003 | Doc audit: check every doc's Verification section has re-runnable commands; list missing ones in the handoff (no edits) | none (report only) | | open | Produces follow-up tasks |
