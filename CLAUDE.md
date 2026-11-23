@AGENTS.md

Claude-specific notes:
- For a swarm, workers must follow the manual worktree steps in AGENTS.md (`git worktree add C:\dev\gta6-wt\<task-id> -b <agent-id>/<task-id>`) — do NOT use `isolation: "worktree"`. Each worker still claims a row in `coord/BOARD.md` first.
- Agent IDs for Claude workers: `claude-<n>`.
