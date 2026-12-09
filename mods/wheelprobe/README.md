# wheelprobe

> **Status: untested in-game.** Built and unit-tested offline only (`cargo test`); it has never been loaded into the game. Project on hold as of 2026-12-09.

Phase 0 diagnostic mod DLL for the steering-wheel / force-feedback study. It is loaded by larp from `Larp\mods\`, does nothing unless the title is the Xbox `1.0.2.1` build, and on a hotkey dumps the player's vehicle object and the objects it points at to `D:\GTA6-work\wheel-ffb\snaps\`. It only reads memory (`ReadProcessMemory`) and patches no code. See `src/lib.rs` for the full description.

- Study: [docs/wheel-ffb/00-study.md](../../docs/wheel-ffb/00-study.md)
- Capture script: [docs/wheel-ffb/phase0-capture-session.md](../../docs/wheel-ffb/phase0-capture-session.md)
- Analysis: `python tools/state_scan_diff.py vehicle --help`

Build and test (Rust, MSVC toolchain):

```
cargo build --release
cargo test
```

Build output goes to `D:\GTA6-work\wheel-ffb\wheelprobe-target` (set in `.cargo/config.toml`), never into the repo.
