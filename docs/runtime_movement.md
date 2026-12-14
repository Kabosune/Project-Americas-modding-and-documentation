# Runtime movement sampling

## Overview

One offline VODKA session with ViceHook and ViceMenu 0.9.0 produced the observations below.
These are runtime measurements. Static dump research cannot establish the timing or
cause of motion in this session. The [standalone example](../examples/runtime_movement/)
pairs an opt-in Lua recorder with a C++17 reader that only needs a TSV stream.

## Layout

The first line of `positions.tsv` names the following tab-separated text columns in order.
Each subsequent line represents an accepted sample. There are no fixed byte offsets.

| Column | Meaning |
| --- | --- |
| segment | Contiguous group assigned by the recorder |
| callback | Armed frame callback ordinal starting at 1, including skipped attempts |
| uptime_ms | Windows millisecond clock read before the entity queries |
| x, y, z | Player entity position in game units, formatted with nine significant digits |

## Field semantics

The recorder checks for an existing, living player entity on foot and finite coordinates.
A rejected sample breaks continuity. A changed entity handle, a non-increasing timestamp
or a gap over 250 ms also starts a new segment. These are recorder rules. Even a continuous
segment can contain abrupt motion.

The reader requires increasing callback IDs. Choose two inclusive callbacks in the same
continuous span. A boundary elsewhere generates a warning. A boundary inside the window,
a missing endpoint or a malformed row prevents a result. The reader reports displacement
from the first row, rise to the earliest highest sampled Z and time to that sample.
It divides summed 3D step lengths by elapsed Windows time for inferred mean speed and
reports the largest individual step rate separately. Neither uses a speed native.

## Verification

From the repository root in a Visual Studio developer PowerShell with C++17 floating-point
`from_chars` support, Python 3.13 and Lua 5.4 on PATH, run the following. The mock keeps
writes in memory. Python generates synthetic TSVs and invokes the compiled reader.
Neither test needs the game or a hook.

```powershell
Set-Location examples/runtime_movement
cl /nologo /std:c++17 /EHsc /W4 /Fe:movement.exe analyze.cpp
py -3.13 -B test_analyze.py .\movement.exe
lua test.lua
```

The script cannot detect offline mode. Reloading discards unsaved rows.
For a separate authorized offline capture, check the installed ViceHook and ViceMenu
versions against the host version guard in [main.lua](../examples/runtime_movement/mod/main.lua).
Use the script as `scripts/Movement/main.lua` beside ViceMenu.asi. In ViceMenu's Lua mods,
choose **Movement positions** and **Start recording**. The script stays idle until started.
Use **Stop and save** before unloading. A read exception or the 1800th armed callback also
ends the run. Any nonempty save replaces `positions.tsv` in the script's folder, including
a partial save after a read error. An empty run leaves the file alone. Back up any prior
capture privately before starting and check the file after saving.

**Privacy.** The local file contains absolute locations and system uptime. Keep captures
outside version control. Share only reviewed aggregates. For a private copy, run these
commands from the example directory, substituting your own continuous marks as needed.

```powershell
$file = Read-Host 'Private TSV path'
.\movement.exe --summary $file
.\movement.exe --positions $file --start 680 --end 695
.\movement.exe --positions $file --start 680 --end 713
```

The private reference capture gave the following results. The commands reproduce the
method on new data. The synthetic tests exercise the calculations independently of this run.

* The summary counted 1303 rows through callback 1800 in 5 segments. First to last
  sample spanned 96031 ms (96.031 Windows seconds). The pooled median spacing between
  adjacent rows within segments was 47 ms. No rows appeared for callbacks 1011–1191
  or 1316–1631 inclusive. The file cannot reveal skipped attempts after its last row.
* From callback 680 to 695, Z rose by 1.042 units (rounded) in 657 ms. In the wider
  window through 713 the sampled maximum occurred at that same elapsed time, and the
  final Z was below the starting level.

## Open questions

Was this a jump? The trace cannot identify the action, actual peak, contact or landing.
It cannot establish the cause of a gap, native speed, physics tick rate, frame rate or
performance. An independently annotated recording would help identify actions and
distinguish observed motion from the player's intent.
