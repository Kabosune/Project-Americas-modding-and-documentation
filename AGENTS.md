# AGENTS.md — shared rules for every AI agent in this repo

This file is the single source of truth for **all** agents: Claude (Claude Code / T3 / Claude app) and Antigravity (Gemini). Read it fully before doing anything. `CLAUDE.md` just points here.

## Project

Technical documentation + standalone Python inspection/extraction tools for the asset formats of *GTA VI* (Xbox Series X|S GDK package, RAGE 9). Output is **docs/** (format specs) and **tools/** (Python scripts). `README.md` is the index of both.

### Scope (hard rules)
- Read-only research: describe formats, build inspectors/exporters.
- **Never** commit: DRM/encryption keys, key material, decrypted executable code, disassembly listings, or any game asset (textures, meshes, audio, video, scripts, dumps). Small byte excerpts (≤ 64 bytes) to illustrate a header are OK.
- No online/multiplayer, anti-cheat, or DRM-bypass work.

### Local dump provenance
- The local game install at `D:\Games\GTA6` is a user-owned console dump decrypted offline using the owner's own console keys, with all DRM and encryption key material removed from the local dump.
- All scope rules above remain in full effect (`D:\Games\GTA6` is strictly read-only; never commit keys, key material, decrypted executable code/disassembly, or game assets; no DRM-bypass, online/multiplayer, or anti-cheat work).

## Paths

| What | Path | Rule |
| :--- | :--- | :--- |
| Game install | `D:\Games\GTA6` | **READ-ONLY. Never write, rename, or delete anything here.** |
| Repo (main checkout) | `C:\dev\gta6-modding` | Only the integrator merges here (see Swarm). |
| Task worktrees | `C:\dev\gta6-wt\<task-id>` | One per task, one agent per worktree. |
| Scratch / exports | `D:\GTA6-work\<task-id>\` | All extracted/exported files go here. Never inside the repo. |

Tools must accept `--game-dir` (default: env `GTA6_DIR`, else `D:\Games\GTA6`) and `--out` (default under `D:\GTA6-work`). Never hard-code other paths. Use `tools/gta6_paths.py` (`add_path_args`, `resolve_archive`, `ensure_out_dir`) for these defaults; don't re-implement them. `--out` is only needed on tools/subcommands that write files.

## Code conventions
- Python 3.13, **stdlib only** unless a doc says otherwise. One script per topic in `tools/`, `argparse` subcommands (`scan`, `inspect`, `export`, `verify`, ...).
- Reuse existing parsers (`pso_decode.py`, `hash_resolver.py`, RPF readers in existing tools) — import, don't copy-paste.
- Every tool must run `python tools/<x>.py --help` without the game present.
- Large files (`levels.rpf` 76 GB, `audio.rpf` 28 GB): stream/seek, never read whole files into memory.

## Docs conventions
- One topic per `docs/<topic>.md`. Sections: Overview → Layout (offset tables) → Field semantics → Verification → Open questions.
- **Every number you claim (counts, `N/N` match rates, error bounds) must come from a command written in the Verification section that anyone can re-run.** Never estimate or invent figures. Anything not verified is labeled **Hypothesis:**.
- Use hex offsets (`+0x38`), little-endian unless stated, sizes in bytes.

## Swarm protocol (multiple agents at once)

### Roles
- **Integrator** (exactly one at a time; named in `coord/BOARD.md`): plans tasks, reviews handoffs, merges branches into `main`, updates the hot files.
- **Workers** (any number, either app): each takes one task, works in its own worktree and branch, writes a handoff, stops.

### Agent IDs
`claude-<n>` or `agy-<n>` (e.g. `claude-1`, `agy-2`). Put your ID in every commit message and board edit.
The integrator may use a `-lead` ID (e.g. `claude-lead`, `agy-lead`).

### Hot files — workers never edit these
`README.md`, `AGENTS.md`, `CLAUDE.md`, `tools/hash_resolver.py`, `tools/gta6_paths.py`, `docs/resolved_schemas.md`, `.gitignore`.
Workers put proposed changes (README row, new hashes/names, schema additions) in their handoff. The integrator applies them.

### Worker loop
1. In `C:\dev\gta6-modding`: `git pull` is not needed (local only). Read `coord/BOARD.md`. Pick a row with status `open`. Do not take a row someone else has claimed.
2. Claim it: edit **only that row** (owner = your ID, status = `claimed`), then commit right away on `main`:
   `git add coord/BOARD.md && git commit -m "board: <agent-id> claims <task-id>"`
   If the commit fails because of `index.lock`, wait a few seconds and retry. If someone else claimed it first, pick another.
3. Create your worktree:
   `git worktree add C:\dev\gta6-wt\<task-id> -b <agent-id>/<task-id>`
   From here on, work **only** inside that worktree. Edit only the files the task lists, plus new files you create.
4. Work. Commit small, often: `[<task-id>] <what> (<agent-id>)`.
5. Write `coord/handoffs/<task-id>.md` in your worktree (template below) and commit it.
6. In the main checkout, set your board row to `review` and commit (`board: <task-id> ready for review`). Stop. Do not merge.

### Integrator loop
1. For each `review` row: read the handoff, re-run its verification commands, review the diff (`git diff main...<branch>`).
2. Accept: `git merge --no-ff <branch>`, apply hot-file changes from the handoff, set row to `done`, then `git worktree remove C:\dev\gta6-wt\<task-id>` and `git branch -d <branch>`.
3. Reject: set the row back to `claimed` with a note in the Notes column. The worker fixes it on the same branch.
4. Add new `open` rows from the handoffs' "follow-ups" sections. Keep tasks small (one doc and/or one tool each) so they don't overlap.

### Handoff template (`coord/handoffs/<task-id>.md`)
```
# <task-id> — <title>
Agent: <agent-id>   Branch: <agent-id>/<task-id>
## Summary
## Files changed
## Verification (exact commands + output summary)
## Hot-file changes requested (README row, hashes, schemas)
## Open questions / follow-up tasks
```

## Git
- `main` is the only long-lived branch. No force-push, no history rewrites, no `git reset --hard` on shared branches.
- Never commit anything matched by `.gitignore`, and never `git add -A` blindly — add specific paths.
