# runtime-movement — Offline movement sampling
Agent: agy-1150   Branch: Kabosune/runtime-movement-research

## Summary
Isolated the opt-in recorder and TSV reader. Added a summary of gaps and sample timing.
The runtime note documents the limits of the private observations separately from dump work.

## Files changed
* docs/runtime_movement.md
* examples/runtime_movement/{mod/main.lua,test.lua,analyze.cpp,test_analyze.py}
* coord/BOARD.md and this handoff

## Verification (exact commands + output summary)
From a Visual Studio developer PowerShell with Lua on PATH:

```powershell
Set-Location examples/runtime_movement
cl /nologo /std:c++17 /EHsc /W4 /Fe:movement.exe analyze.cpp
py -3.13 -B test_analyze.py .\movement.exe
lua -v test.lua
```

Build succeeded, four synthetic tests passed and Lua 5.4.7 passed the recorder mock.
The private-file commands in the note reproduced the reported aggregates on the
hash-checked input. No live game test was performed for this change.

## Hot-file changes requested (README row, hashes, schemas)
| [Runtime movement](docs/runtime_movement.md) | [Offline recorder and TSV analyzer](examples/runtime_movement/) |

## Open questions / follow-up tasks
Independent action labels would help interpret sampled motion.
