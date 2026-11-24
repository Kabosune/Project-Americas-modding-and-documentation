# GTA VI Executable Address Map (`game_scarlett_master.exe`)

Static address map of the Xbox Series X|S (Scarlett) executable: `.pdata` function ranges, `.rdata` string RVAs, MSVC RTTI vtables, RIP-relative cross-references, and the most-referenced `.data`/`.bss` globals.

> **Tool:** [`tools/exe_addrmap.py`](../tools/exe_addrmap.py) (`functions`, `strings`, `rtti`, `xref [--abs [--split N]]`, `strtables [--split N]`, `stores`, `leaves`, `callers`/`callees`/`refs [--with-leaves]`, `globals`, `verify`, `index`). It reuses `Pe64Image` from [`tools/exe_inspect.py`](../tools/exe_inspect.py).
> **Scope:** Addresses, names and counts only. No disassembly listings, no decompiled code, no runtime memory reading, and no byte dumps longer than 16 bytes. Full tables are written to `D:\GTA6-work\exe_addrmap\` and are never committed.
> **Companion:** [`docs/executable_scarlett.md`](executable_scarlett.md) has the PE header, section table and toolchain details.

---

## 1. Overview

- **Addressing:** All addresses are **RVAs** (relative virtual addresses). The VA is `0x140000000 + RVA` (preferred ImageBase, before relocation).
- **Build:** Addresses apply only to this build (PE timestamp `0x6AF783D4`, `2026-11-13T21:40:36Z`). Any rebuild will shift them.
- **Static only:** Addresses come from the file on disk. On a retail console the image is relocated, and nothing here touches a running process.
- **Function names:** Game code is compiled with `-fno-rtti` and is symbol-stripped. Function identities are therefore inferred from the strings each function references, and every identity below is labeled **Hypothesis:**.

| Category | Count | Command |
| :--- | ---: | :--- |
| `.pdata` RUNTIME_FUNCTION entries | **299,257** (298,742 primary + 515 chained) | `functions` |
| `.rdata` string runs (`min_len=4`) | **80,103** (80,020 ASCII / 83 UTF-16LE) | `strings` |
| MSVC RTTI TypeDescriptors / COLs / vtables | **204 / 94 / 94** | `rtti` |
| RIP-referenced vtable candidates without RTTI | **14,903** | `rtti` |
| RIP-relative operands indexed | **1,343,433** (1,216,309 inside a `.pdata` function) | `verify` |
| Distinct `.data`/`.bss` targets | **229,987** | `globals` |
| `.reloc` DIR64 absolute pointers (target in image) | **598,282** (160,693 on a function start) | `verify` |
| Direct `E8` calls landing on a `.pdata` function start | **788,339** to 167,264 distinct callees (control: 41) | `verify` |
| String pointer tables (DIR64 runs holding ≥ 1 C-string) | **2,814** (3,642 string slots; 270 table starts RIP-referenced) | `strtables` |
| Same, runs split at slot-kind changes (`--split 4`) | **2,815** (271 starts RIP-referenced; 273 owned by either view) | `strtables --split` |
| Streaming stores (36 run starts + 7 tail-merged names) | **43**; 35 linked to a registry extension, all name-based (**Hypothesis:**) | `stores` |
| Leaf-function starts (16-aligned `E8` targets in `.pdata` gaps) | **57,156** (26,256 with ≥ 2 call sites); est. noise ≤ 2.3% | `leaves` |
| `E8` calls to a leaf start (`--with-leaves`) | **+618,535** → 1,406,874 call sites (control: 5) | `leaves` |
| 16-aligned DIR64 targets in `.pdata` gaps (pointer-reached code) | **45,446** of 45,453 (44,196 not an `E8` leaf start) | `leaves` |
| Extension registries | `0x0618D9A0`: 156 slots (47 × `z`/`i`/`#` + 15 neutral); `0x062FCD30`: 57 slots (18 × 3 + 3) | `stores`, `strtables --min-len 3` |

---

## 2. Layout

### 2.1 `.pdata` (`IMAGE_DIRECTORY_ENTRY_EXCEPTION`)
Each entry is 12 bytes. 299,257 entries span RVA `0x00001000`..`0x05F3FBB0`.

| Offset | Size | Field | Notes |
| :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `BeginAddress` | Function start RVA |
| `+0x04` | 4 | `EndAddress` | Exclusive end RVA |
| `+0x08` | 4 | `UnwindInfoAddress` | RVA of `UNWIND_INFO`. Byte 0 `>> 3` holds the flags; `0x4` = `UNW_FLAG_CHAININFO` (fragment of a parent function) |

**Coverage:** The entries cover 92,353,193 of 99,875,174 `.text` bytes (92.5%). The rest is leaf functions with no unwind data, padding, and jump tables.

**Size histogram** (`EndAddress - BeginAddress`):

| Bucket (bytes) | Entries |
| :--- | ---: |
| `[0, 16)` | 187 |
| `[16, 32)` | 11,289 |
| `[32, 64)` | 60,605 |
| `[64, 128)` | 86,277 |
| `[128, 256)` | 60,220 |
| `[256, 512)` | 39,106 |
| `[512, 1024)` | 24,564 |
| `[1024, 4096)` | 15,617 |
| `[4096, 16384)` | 1,310 |
| `[16384, 65536)` | 76 |
| `>= 65536` | 6 |

### 2.2 `.rdata` strings
- **ASCII runs:** `[\x20-\x7e\t\r\n]{4,}`. There are 80,020 runs (49,027 unique).
- **UTF-16LE runs:** `(?:[\x20-\x7e]\x00){4,}` at even offsets. There are 83 runs (82 unique).
- **Not every run is a string:** Some printable runs are numeric constants. For example, `0x3F333333` (0.7f) reads as `"333?"`.
- **Why the counts differ from the companion doc:** `executable_scarlett.md` reports 45,426 unique ASCII strings. That figure uses `[\x20-\x7e]` only, so runs containing tabs or newlines are split differently.

### 2.3 MSVC RTTI (x64)

| Structure | Layout | Location |
| :--- | :--- | :--- |
| `TypeDescriptor` | `+0x00 pVFTable` (8), `+0x08 spare` (8), `+0x10 name` (`.?AV…@@\0`) | `.data` |
| `CompleteObjectLocator` | `+0x00 signature=1`, `+0x04 offset`, `+0x08 cdOffset`, `+0x0C pTypeDescriptor` (RVA), `+0x10 pClassDescriptor` (RVA), `+0x14 pSelf` (RVA) | `.rdata` |
| vtable | `vtable[-1]` = VA of COL; slots = consecutive qwords pointing into `.text` | `.rdata` |

**What survives:**
- **COL-linked vtables:** 94 of the 204 TypeDescriptors have a valid COL and vtable. All of them are MSVC STL or `xbox::services` (GDK) classes.
- **TypeDescriptors without a COL:** The other 110 are referenced only via `typeid` or exception `CatchableType`s.

**RTTI-stripped classes:**
- **Candidate count:** 14,903 `.rdata` vtable candidates have no COL. A candidate is a RIP-referenced, 8-aligned qword pointing into `.text`, whose previous qword does not.
- **Slot counts:** Median 11 slots; 9,081 candidates have 10 or more.
- **Hypothesis:** Most are vtables of RAGE game classes. The largest runs (up to 2,231 slots) are more likely flat function-pointer tables than vtables.

### 2.4 RIP-relative operand index
`xref`, `globals` and `rtti` share one index of `[rip+disp32]` operands in `.text`.

### 2.5 `.reloc` absolute pointers (`IMAGE_DIRECTORY_ENTRY_BASERELOC`)
The relocation table is a list of blocks. Each block is `{u32 PageRVA, u32 BlockSize, u16 entries[]}`, and each entry is `type << 12 | page_offset`. Type `10` (`IMAGE_REL_BASED_DIR64`) marks a qword that holds an absolute VA. Subtracting `0x140000000` gives the pointer's target RVA.

| Slot section | DIR64 slots | | Target section | Pointers |
| :--- | ---: | :--- | :--- | ---: |
| `.rdata` | 539,979 | | `.text` | 529,045 |
| `.data` | 58,301 | | `.data` | 38,266 |
| `.tls` | 2 | | `.rdata` | 18,486 |
| | | | `.data(bss)` | 12,483 |

**What the `.text` pointers are:**
- **Function starts:** 160,693 of the 529,045 `.text` pointers land exactly on a `.pdata` function start. These are vtable slots and callback/handler tables.
- **Hypothesis:** The rest point at leaf functions with no unwind data, or at cold-split code.

**Pointer tables:**
- **Definition:** A pointer table is a run of contiguous 8-byte DIR64 slots. `pointer_run_start` walks backwards to the first slot of the run.
- **Caution:** Adjacent tables with no gap between them merge into one run. `strtables` therefore also reports `str_span`, the first and last slot index that holds a string.

**Splitting runs by slot kind (`--split N`).**
- **Slot kind:** Each DIR64 slot is classed by its target: `code` (`.text`), `str` (`.rdata` with a C-string of ≥ 2 characters at the target), `rdata` (other `.rdata`), `.data`, `.data(bss)`.
- **Rule:** `pointer_run_start(slot, split=N)` walks back only over slots of the same kind, *if* the same-kind sub-run around the slot is at least `N` slots long. Shorter sub-runs keep the contiguous start. `--split` alone means `N = 4`; `--split 1` splits at every kind change.
- **Why the length threshold:** Most string "tables" are a single string slot inside a mixed record (for example a name pointer next to a function pointer). Splitting those cuts the record away from the code that references its start. Measured (`strtables --split N --limit 0`):

| `N` | Tables | Start RIP-referenced | Starts moved by splitting | Owned via split start / contiguous start / either |
| ---: | ---: | ---: | ---: | :--- |
| off | 2,814 | 270 (9.6%) | — | — |
| 1 | 2,862 | 152 (5.3%) | 1,352 | 152 / 272 / 274 |
| 2 | 2,816 | 270 | 59 | 270 / 272 / 274 |
| 3 | 2,816 | 271 | 16 | 271 / 272 / 274 |
| 4 | 2,815 | 271 | 13 | 271 / 271 / 273 |
| 8 | 2,815 | 270 | 8 | 270 / 271 / 272 |

- **Result:** Splitting does not materially raise the number of owned tables. The best case is 274 tables owned by either view, against 270 today. Run merging is therefore not the main reason tables lack an owner (§6 Q2).
- **Where else the 2,544 unowned tables are reached from (`strtables`, contiguous runs):** 70 have a start that is itself a DIR64 target, so they are reached through a second pointer. 80 have a RIP reference on a later slot of the run, which suggests a mid-table base or an indexed record. The rest have no static reference to any slot.

### 2.6 Direct-call graph
- **What counts as a call:** Every `E8` byte in `.text` whose `rel32` target (`site + 5 + rel32`) is *exactly* a `.pdata` function start.
- **Counts:** 788,339 of 1,680,834 `E8` bytes qualify. The control (`target + 5`) gives only 41 hits, so random bytes almost never pass this test.
- **Scope:** All 788,339 sites except one lie inside a `.pdata` function. By default, calls to leaf functions without `.pdata` entries (see §2.8) are not included; `--with-leaves` adds them. Indirect calls (`FF /2`, used for vtables) are never included.

### 2.7 Tail-merged strings
- **What it is:** The linker merges a string with any longer string that ends in the same characters. Code that wants `CamMode` points 4 bytes into `PrevCamMode` (`0x06783783 + 4 = 0x06783787`).
- **Size of the effect:** `verify` finds 7,060 distinct `.rdata` targets (RIP or absolute) holding a printable NUL-terminated C-string. Of these, 5,720 start a string run and 1,340 point inside a run or at a string shorter than 4 characters.
- **How the tool handles it:** `xref` and `refs` read the C-string at the exact target address, so suffix references are matched and labeled. These rows are tagged `string+`. Use `--starts-only` to turn this off.

### 2.8 Leaf functions (no `.pdata` entry)
- **Why they exist:** The x64 ABI lets a function omit its `RUNTIME_FUNCTION` entry if it neither allocates stack nor saves non-volatile registers. Those functions sit in the gaps between `.pdata` ranges. The gaps total 7,518,506 bytes, 7.5% of `.text`.
- **How `leaves` finds them:** It takes every `E8` `rel32` target in `.text` that is not a `.pdata` start and sorts it by where it lands:
  - **In a gap:** 58,426 targets, 97.8% of them 16-byte aligned. MSVC pads function starts to 16 bytes. A uniform random control (100,000 seeded positions) gives 6.1% aligned and 7.6% in gaps.
  - **Inside a `.pdata` function:** 14,819 targets, 8.4% aligned, and none has a second call site. These are random `E8` bytes.
- **Leaf list:** The 57,156 aligned gap targets are written to `leaves.csv` with their call counts and enclosing gap. 26,256 of them have ≥ 2 call sites (99.1% aligned).
- **Noise bound:** 1,270 gap targets are unaligned. If the noise is uniform, at most 1,270 × 16/15 ≈ 1,355 gap targets (2.3%) are noise.
- **Not covered:** A leaf reached only by a jump, a pointer or a tail call has no `E8` site, so the list is a lower bound.

**Leaf ranges.**
- **Definition:** Each leaf start gets the range `[start, min(next leaf start, gap end))`. **Hypothesis:** This is an upper bound on the real extent, since it includes trailing padding and any leaf in the same gap that has no `E8` site.
- **Shape:** 57,156 ranges, median 32 bytes, maximum 87,472 bytes. 17,624 end at the next leaf and 39,532 at the gap end.
- **Known overestimates:** 1,872 ranges contain a 16-aligned DIR64 target after their start (see below), so their real end is earlier.

**Leaves in the call graph (`--with-leaves`).**
- **What it changes:** `callers`, `callees` and `refs` accept a leaf RVA. `parse_func_arg` falls back to the leaf range when the address is in no `.pdata` function. A leaf argument turns `--with-leaves` on automatically, because a leaf has no `E8` caller otherwise. On a `.pdata` function, `--with-leaves` adds leaf callees (tagged `leaf` / `call-leaf`) and maps call sites inside leaves to their leaf.
- **Extra call sites:** 618,535 `E8` sites land on a leaf start. That is equal to the summed call counts in `leaves.csv`, and it takes the index from 788,339 to 1,406,874 sites. Where those sites are: 618,524 inside a `.pdata` function, 9 inside a leaf range, 2 elsewhere. Leaves should make no calls, so finding only 9 sites inside leaf ranges supports the leaf reading.
- **Precision:** The control (`target + 5` on a leaf start) gives 5 hits. Leaf starts are themselves defined by `E8` targets, so this does not bound the ≤ 1,355 noise *starts* (§2.8 noise bound). It does show that random bytes almost never hit a real leaf start.

**Pointer-reached code in gaps.**
- **Count:** `.pdata` gaps hold 45,453 distinct DIR64 targets. 45,446 of them are 16-aligned, and 44,196 of those are not an `E8` leaf start.
- **Hypothesis:** These are leaf functions reached only through vtables or callback tables, such as trivial getters and stubs. They are reported, but not yet added as leaf starts (§6 Q6).

---

## 3. Method

1. **Candidate bytes.** Every `.text` byte whose ModRM has `mod=00, rm=101` (`byte & 0xC7 == 0x05`) is a candidate. There are 2,421,552.
2. **Opcode-shape filter.** A candidate is accepted only if one of these shapes precedes it:
   - VEX3 (`C4`, map 1/2/3)
   - VEX2 (`C5`)
   - `0F 38` or `0F 3A`
   - `0F xx`
   - a known legacy one-byte ModRM opcode (`mov`/`lea`/ALU/`cmp`/`test`/group 1/x87, …)
3. **Next-IP correction.** The tool adds the size of any trailing immediate:
   - imm8: group 1 `80`/`83`, `C6`, `C0`/`C1`, `0F 3A`, `0F 70`-`73`/`C2`/`C6`/…
   - imm32: `81`, `C7`, `69`
   - imm16 instead of imm32 under a `66` prefix
4. **Target.** `target = disp_field_rva + 4 + imm + disp32`. Only targets inside `SizeOfImage` are kept, which leaves 1,343,433 operands.
5. **Function mapping.** Each hit is mapped to its `.pdata` entry by binary search. Hits in leaf functions with no `.pdata` entry show as `-`.

**Output stays addresses-only.**
- **Recorded fields:** For each hit the tool records only `(disp_field_rva, target_rva, func_begin, func_end)`.
- **What it never decodes:** Instruction boundaries, mnemonics and operands.

**Precision.** `verify` measures how much of the index is noise:

| Check | Result | Random baseline |
| :--- | ---: | ---: |
| `.data`/`.bss` targets 4-aligned | 709,807 / 745,768 (**95.2%**) | 25% |
| `.data`/`.bss` targets 8-aligned | 599,763 / 745,768 (**80.4%**) | 12.5% |
| Upper bound on noise, `.data` targets (misaligned / 0.75) | **6.4%** | — |
| Targets exactly on a `.pdata` function begin | **67,192** | control `target+5`: 135 |
| Targets exactly on an `.rdata` string start | **12,940** | control `target+5`: 3,426 |

The control for string starts is high because strings are densely packed: `target+5` often lands on the start of the next string.

**Absolute-pointer xrefs (`xref --abs`).**
1. The tool finds every DIR64 slot holding the target.
2. It maps each slot to its table start.
3. It looks up the table start in the RIP-relative index, giving the functions that use the table. A string reached as `table[i]` is attributed to whoever loads `&table`.
4. The result is reported as `(target, slot, table, index, functions)`.

**Call-graph commands.**
- **`callers <rva>`:** Lists three kinds of reference to a function:
  - `E8` call sites, with the calling function
  - RIP-relative address-taken references (`lea`)
  - DIR64 pointer slots (vtables, callback tables)
- **`callees <rva>`:** Lists the `E8` calls made inside a function.
- **`refs <rva>`:** Lists everything a function references: strings (including `string+`), globals, function addresses and direct calls.

All three accept any address inside a `.pdata` function or an `E8`-called leaf range (§2.8). `--with-leaves` adds `E8` calls to leaf starts. Results are addresses only.

**Leaf and pointer-run steps.**
1. `leaf_ranges` takes the 16-aligned gap targets from `leaves` and closes each range at the next leaf start or the next `.pdata` begin, whichever comes first.
2. `call_index(with_leaves=True)` accepts an `E8` target that is either a `.pdata` begin or a leaf start. `owner(rva)` maps a site to its `.pdata` function, else to its leaf range.
3. `slot_kinds` classes every DIR64 slot once (§2.5). `pointer_run_start(slot, split=N)` then stops at a kind change if the same-kind sub-run is ≥ `N` slots. `stores` and the registry lookup keep the contiguous start, so §4.8 is unchanged.
4. `leaves --at <rva>` prints the enclosing gap and the RIP, DIR64 and any-alignment `E8` targets inside it, plus the pointer-table slots that hold each DIR64 target.

**`globals` labels.**
- **How they're picked:** Each global is labeled with the identifier-like `.rdata` string (6+ characters, containing a 4+ letter word) that is co-referenced most often by the functions touching that global.
- **Filtering:** Strings referenced from more than 50 functions are ignored (`--max-label-funcs`).
- **Confidence:** Most top globals are touched by thousands of functions, so a label such as `(1/6834 funcs)` is a weak hint, not an identity.

---

## 4. Sample tables

Only RVAs are shown. Full tables are in `D:\GTA6-work\exe_addrmap\xref_*.csv`. `hit` is the RVA of the disp32 field.

### 4.1 Camera (`xref --regex "[Cc]amera|focusPed|CamFlg|PrevCamMode"`)
10 strings, 17 hits, 11 functions. Strings: [camera_system.md](camera_system.md).

| String RVA | String | Hit RVA | Function |
| :--- | :--- | :--- | :--- |
| `0x061837A0` | `The active camera is at the orig…` | `0x04A24A14` | no `.pdata` |
| `0x0677EDA2` | `ptxu_CameraEvolution` | `0x04AD39F3` | no `.pdata` |
| `0x0677EDA2` | `ptxu_CameraEvolution` | `0x059152DE` | `0x05915250`–`0x059154F5` |
| `0x06780E78` | `CameraSetting` | `0x0324A2EC`, `0x0324A3CA` | `0x0324A230`–`0x0324A3FF` |
| `0x06780E78` | `CameraSetting` | `0x0324A55E` | `0x0324A400`–`0x0324A57F` |
| `0x06780E78` | `CameraSetting` | `0x0324A781` | `0x0324A580`–`0x0324A849` |
| `0x06780E78` | `CameraSetting` | `0x05A4482A` | `0x05A44800`–`0x05A448F0` |
| `0x0678130B` | `CamFlg` | `0x0262D92E`, `0x0262D95D` | `0x0262D810`–`0x0262DA6F` |
| `0x06783783` | `PrevCamMode` | `0x0262D88F`, `0x0262D8BE` | `0x0262D810`–`0x0262DA6F` |
| `0x0678187F` | `Camera_Move` | `0x026512E5` | `0x02650D40`–`0x02651340` |
| `0x06784B74` | `focusPed` | `0x0261AC97` | `0x0261AC20`–`0x0261ACCB` |
| `0x067858B4` | `core_cameras_cinematic` | `0x0416CB06` | `0x0416CAC0`–`0x0416CB58` |
| `0x06785E83` | `EntityInteractionCamera` | `0x02F8F50A` | `0x02F8F340`–`0x02F8F5DA` |
| `0x06789D90` | `The active camera is positioned outside the (expanded) world limits (%f, %f, %f)` | `0x04A249B3` | `0x04A248B0`–`0x04A24A02` |

- **Hypothesis:** `0x04A248B0` is the active-camera world-limits validation. The "at the origin" check sits immediately after it, at `0x04A24A14`, outside any `.pdata` range. With leaves in the call graph, `0x04A24A14` is in leaf `0x04A24A10`, and `0x04A248B0` calls that leaf from `0x04A24968` (§4.6).
- **`0x04AD39F3` (`ptxu_CameraEvolution`):** It sits in the 65-byte gap `0x04AD39CF`–`0x04AD3A10`, which has no `E8` target. The gap holds four 16-aligned DIR64 targets: `0x04AD39D0`, `0x04AD39E0`, `0x04AD39F0` and `0x04AD3A00`. All four are held by slots 163 and 165–167 of the pointer run `0x066D16F8`, and `0x04AD39F3` = `0x04AD39F0` + 3. **Hypothesis:** `0x04AD39F0` is a pointer-reached leaf (a vtable or callback-table entry) and is not called directly.
- **Hypothesis:** `0x0262D810` serialises or debug-prints camera mode state, since it references both `CamFlg` and `PrevCamMode`.

### 4.2 Weather / time (`xref --regex "[Ww]eather|[Tt]imecycle|TimeOfDay|[Cc]lock"`)
5 strings, 6 hits. Timecycle and weather type names are hashed in this build, so few plaintext strings remain.

| String RVA | String | Hit RVA | Function |
| :--- | :--- | :--- | :--- |
| `0x0677C322` | `Weathering Tiles` | `0x0359D12F` | `0x0359C170`–`0x0359DC63` |
| `0x0678104A` | `weathering` | `0x00CC7912` | `0x00CC7900`–`0x00CC80FA` |
| `0x0678104A` | `weathering` | `0x05D5D3D7` | `0x05D5D3D0`–`0x05D5D420` |
| `0x06782EFD` | `weatherparticle` | `0x015EE0B4` | `0x015EE090`–`0x015EEE42` |
| `0x067859E2` | `Weather_LUT_T%c_H%c` | `0x015E7A65` | `0x015E77F0`–`0x015E82AB` |
| `0x06781A28` | `clockwiseGutterValue` | `0x02A52D62` | no `.pdata` (unrelated to time) |

**Hypothesis:** `0x015E77F0` builds the names of per-temperature/humidity weather LUT textures. `0x015EE090` sets up weather particles. These two neighbour each other, which suggests the same translation unit.

### 4.3 First-person / ADS (`xref --regex "FirstPerson|[Ff]irst.?[Pp]erson|[Aa]im[A-Z_]|ADS"`)
1 string, 2 hits. The first-person and ADS parameters live in hashed PSO data ([first_person_and_ads.md](first_person_and_ads.md)), not in `.rdata`.

| String RVA | String | Hit RVA | Function |
| :--- | :--- | :--- | :--- |
| `0x067798EB` | `PrecisionAimContext` | `0x00F1B1A4` | `0x00F1B130`–`0x00F1B225` |
| `0x067798EB` | `PrecisionAimContext` | `0x04ACB8A8` | `0x04ACB720`–`0x04ACB931` |

### 4.4 VFS streaming stores (`xref --regex "^[A-Za-z0-9_]+Store$"`)
37 strings, 38 hits. The regex also matches `RemoveFromStore`, which has 3 of those hits. 30 rows shown here; the rest are in the CSV.

| String RVA | Store | Function |
| :--- | :--- | :--- |
| `0x06782070` | `FacialIdentityStore` | `0x05BA6990`–`0x05BA6A37` |
| `0x06782084` | `AnimSceneDictionaryStore` | `0x02227710`–`0x022277E2` |
| `0x0678209D` | `fwDummyStore` | `0x05CA75B0`–`0x05CA76BF` |
| `0x067820AA` | `FacialTangentSpaceLutStore` | `0x05B92CD0`–`0x05B92D77` |
| `0x067820C5` | `ScriptStore` | `0x05CD9BA0`–`0x05CD9C47` |
| `0x067820D1` | `BvhFragmentStore` | `0x05BA62D0`–`0x05BA6377` |
| `0x067820E2` | `PtFxAssetStore` | `0x05C37770`–`0x05C37817` |
| `0x067820F1` | `JointLimitDictStore` | `0x05CA7860`–`0x05CA7907` |
| `0x06782105` | `ComputeGraphConstantsStore` | `0x05B8D050`–`0x05B8D0F7` |
| `0x06782120` | `ExternalAllocationsStore` | `0x05CA76C0`–`0x05CA77AD` |
| `0x06782139` | `MapTypesStore` | `0x05BB1EE0`–`0x05BB1F87` |
| `0x06782147` | `FrameFilterStore` | `0x05CA77B0`–`0x05CA7857` |
| `0x06782158` | `MotionMatcherStore` | `0x05B40DF0`–`0x05B40E97` |
| `0x0678216B` | `PoseMatcherStore` | `0x05B92B00`–`0x05B92BA7` |
| `0x0678217C` | `LegacyFaceEngineSetupStore` | `0x059A8680`–`0x059A86E0` |
| `0x06782197` | `ClipStore` | `0x05BADF30`–`0x05BADFD7` |
| `0x067821A1` | `HeightMapStore` | `0x05BBBD70`–`0x05BBBE17` |
| `0x067821B0` | `SecMotionAssetMapStore` | `0x05BAC0F0`–`0x05BAC197` |
| `0x067821C7` | `SecMotionStore` | `0x01DB51A0`–`0x01DB5272` |
| `0x067821FF` | `ScaleformStore` | `0x05C6C4C0`–`0x05C6C567` |
| `0x0678221E` | `AnimStore` | `0x05BAE100`–`0x05BAE1A7` |
| `0x06782228` | `ImageMaskStore` | `0x05BBBB50`–`0x05BBBBF7` |
| `0x06782237` | `ComputeGraphStore` | `0x05B8CFA0`–`0x05B8D047` |
| `0x06782249` | `RigStore` | `0x05CA7910`–`0x05CA79B7` |
| `0x06782252` | `NetworkDefStore` | `0x05BBBC60`–`0x05BBBD07` |
| `0x06782262` | `AnimSceneStore` | `0x02B8FB20`–`0x02B939FE` |
| `0x06782271` | `ComputeSchemeStore` | `0x05CF1850`–`0x05CF18F7` |
| `0x06782284` | `BvhDrawableStore` | `0x05BA61F0`–`0x05BA6297` |
| `0x06782295` | `TxdStore` | `0x01DC8660`–`0x01DC8732` |
| `0x067822C8` | `MapDataStore` | `0x05BECA30`–`0x05BECAD7` |

**Hypothesis:** Each store is set up by its own static-initialiser or constructor. **24** of the 38 hit functions are exactly `0xA7` bytes, and all 24 sit in `0x05B40DF0`–`0x05CF1850`. That is consistent with one templated store constructor (`fwAssetStore<T>`-style) instantiated per type. The 14 functions of other sizes include 3 at `0xD2` (`AnimSceneDictionaryStore`, `SecMotionStore`, `TxdStore`), possibly a second template variant. The others are large functions that only mention the name: `AnimSceneStore` `0x3EDE`, `KitMetaDataStore` `0x3AB8`, `CoverMetaDataStore` `0x14C9`, and the 3 `RemoveFromStore` hits.

### 4.5 String pointer tables (`strtables --limit 15`)
2,814 tables, of which 47 hold 4 or more strings. A `-` in the users column means the table has no RIP-relative reference to its start; it is probably reached through an offset or another pointer.

| Table RVA | Strings | Slot span | Used by (func begin) | First entries |
| :--- | ---: | :--- | :--- | :--- |
| `0x0618D9A0` | 81 | 13..163 | `0x01169110`, `0x055073D0` | `zpmd`, `zmap`, `ztyp`, `zldb`, … |
| `0x06470920` | 38 | 0..37 | `0x00CC5B40` | `ped_standard`, `ped_standard_secmo`, `ped_standard_muv`, … |
| `0x0656A500` | 36 | 18..55 | `0x0403A7B0`, `0x057F75C0` | `alphatex`, `backColor`, `boundColor`, `cmatadd` |
| `0x0631E3D0` | 32 | 6..37 | `0x02A94CB0` | `L_H_S`, `R_H_S`, `L_H_L`, … |
| `0x063DD5C0` | 25 | 0..24 | `0x01116B90` | `Cascade`, `Misc`, `Cascade CB`, `Misc CB` |
| `0x0631E070` | 17 | 0..16 | `0x05BFCEF0` | `SPOKEN`, `SHOUTED`, `MEGAPHONE`, `FRONTEND` |
| `0x06598988` | 16 | 0..15 | `0x00B5A4C0` | `scaleform_shaders_base`, `…base1`, `…base2`, `…base3` |
| `0x066825B0` | 16 | 0..15 | - | `GolfCourse`, `Grassfield`, `Scrub`, `Meadow` |
| `0x062FCD30` | 15 | 14..56 | `0x04EBBC60` | `zdatb`, `zbdr`, `zbdd`, `zbft`, `zvert` |
| `0x062E7210` | 13 | 0..14 | `0x02228290` | `NOTHING`, `BUILDING`, `VEHICLE`, `OBJECT`, … |

**Resource-extension registries.**
- **Correction to the first pass:** The table rows above use the default `--min-len 4`, which skips three-letter extensions. With `strtables --min-len 3`, both registries are complete and regular (`stores` prints this check):

| Registry | String slots | Platform-specific per prefix | Neutral | Block stride | `z`→`i`→`#` at +stride / +2·stride |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `0x0618D9A0` | 156 (slots 8..163) | 47 × `z`/`i`/`#` | 15 (`mrf cut gfx rdb iasf` × 3) | 52 | 47/47 |
| `0x062FCD30` | 57 (slots 0..56) | 18 × `z`/`i`/`#` | 3 (`rpf` × 3) | 19 | 18/18 |

- **`0x0618D9A0`, `z` block (slots 8..59):** `mrf cut gfx zcd zld zpmd zpm zed zpt zmap ztyp zch zldb zjd zad znv znvs zpl znd zvr zwr znh zfd zas zsm zscript zascript zsma iasf zfc zlfc zcg zasd rdb zfbs zcps zsp ztsl zmmd zfid zmsk zhdat znmd zsmm zascd zrd zsmam zldbmt znmd zkit zcgc zcov`. Slots 60..111 repeat it with `i`, and slots 112..163 with `#`. `znmd` occurs twice per block.
- **`0x062FCD30`, `z` block (slots 0..18):** `rpf zmf zdr zft zdd ztd zbn zbd zpd zbs zsd zmt zsc zcs zdatb zbdr zbdd zbft zvert`, then `i…` (19..37) and `#…` (38..56). This is the core resource set (`td`/`dr`/`dd`/`ft`/`bn`/`mt`/`sc`) plus the BVH4 forms (`bdr`/`bdd`/`bft`). It is not a bounds-only table, as the first pass described it.
- **Use:** Slot 0 of the `0x0618D9A0` run holds a pointer to `0x01169110`, which in turn RIP-references the run.
- **Hypothesis:** `0x01169110` is the registry's static initialiser.
- **Hypothesis:** `z` = Scarlett. `i` is a second console platform, and `#` is the platform-neutral form; GTA V and RDR 2 used `x`/`y`/`#`.

**Split view (`strtables --split --limit 15`).** Splitting at slot-kind changes (§2.5) gives the same 47 tables with ≥ 4 strings. Some of them gain a start or an owner:

| Contiguous start (owner) | Split start (owner) | First entries |
| :--- | :--- | :--- |
| `0x0618D9A0` (`0x01169110`, `0x055073D0`) | `0x0618D9E0` (`0x055AA770`) | `zpmd`, `zmap`, … (extension registry; slots 0..7 are not strings) |
| `0x0656A500` (`0x0403A7B0`, `0x057F75C0`) | `0x0656A590` (`0x00B5B430`) | `alphatex`, `backColor`, … |
| `0x06C31E20` (-) | `0x06C31E30` (`0x03DD65D0`) | `http://`, `https://`, `ftp://`, … |
| `0x062025F0` (-) | `0x062028F0` (`0x05803E50`) | `vehicleLiveryOffOnly`, … |

- **Hypothesis:** `0x055AA770` and `0x00B5B430` iterate the string part of their tables, while the contiguous-start owners use the whole record block.
- **URL schemes and vehicle livery names:** Splitting finds the only owners of these two tables.

**Entity-type table (`0x062E7210`).** Its string `NOTHING` is used by `0x02228290`.
- **Hypothesis:** This is the `eEntityType` enum-to-name table.

### 4.6 Call-graph samples
Each chain step is an `E8` call taken from `callers` or `callees`.

| Chain | Command |
| :--- | :--- |
| `0x04A247E0` → (`0x04A2484C`) → `0x04A248B0` (world-limits check, §4.1) → callees `0x052DBAB0`, `0x0550F720` | `callers 0x04A248B0`; `callees 0x04A248B0` |
| `0x05C57F90` → (`0x05C57F94`) → `0x01E77C40` (references all 48 `aud*Sound` class names) | `callers 0x01E77C40`; `xref --regex "^aud[A-Z][A-Za-z]+Sound$"` |
| `0x05BA6960` → (`0x05BA6964`) → `0x05BA6990` (`FacialIdentityStore`, §4.4) | `callers 0x05BA6990` |
| `0x04A248B0` → (`0x04A24968`) → leaf `0x04A24A10`–`0x04A24A60` (refs `0x061837A0`, "at the origin") | `callees 0x04A248B0 --with-leaves`; `callers 0x04A24A10`; `refs 0x04A24A14` |

**Leaf range caveat.** `leaves --at 0x04A24A14` also shows DIR64 targets at `0x04A24A30` and `0x04A24A50` in the same gap, held by slots 1 and 2 of run `0x066C8430`. **Hypothesis:** The leaf `0x04A24A10` really ends at or before `0x04A24A30`. It is one of the 1,872 overestimated ranges (§2.8).

**Hypothesis:** `0x01E77C40` (`0x47F` bytes) is the `audSound` type-name registry. It references all 48 class names, and its only caller is a 27-byte thunk at `0x05C57F90`.

**Hypothesis:** `0x0262D810` serialises or debug-prints a camera-mode record. `refs` shows it touching seven field names in order: `TriggerType`, `PrevCamMode`, `CamMode`, `CamFlg`, `GenFlg`, `Preset` and `VehName`. Four of these are tail-merged references (`string+`).

### 4.7 Most-referenced globals (`globals --limit 10`)

| RVA | Section | Refs | Functions | Co-referenced string (weak hint) |
| :--- | :--- | ---: | ---: | :--- |
| `0x06E08B2C` | `.data(bss)` | 35,765 | 11,825 | `content` (7 funcs) |
| `0x0ABBE7C0` | `.data(bss)` | 9,830 | 6,834 | — |
| `0x0AAD44E0` | `.data(bss)` | 7,755 | 6,698 | — |
| `0x0ABB6918` | `.data(bss)` | 7,323 | 5,193 | — |
| `0x0ABBEF40` | `.data(bss)` | 7,140 | 4,795 | — |
| `0x0ABCC310` | `.data(bss)` | 4,104 | 1,613 | `RegExp` (3 funcs) |
| `0x06DF5B88` | `.data` | 3,605 | 1,285 | `atMemoryPool` (1 func) |
| `0x0A943AB8` | `.data(bss)` | 3,339 | 722 | — |
| `0x0ABCE178` | `.data(bss)` | 3,176 | 2,538 | — |
| `0x0AB56668` | `.data(bss)` | 2,949 | 2,302 | `fDefaultMinDuration` (5 funcs) |

Labels that rest on a single function are shown as —.

**Hypothesis:** `0x06E08B2C` is a process-wide singleton, such as an allocator or thread-context pointer. It is touched by 11,825 of 299,257 `.pdata` functions (about 4%). It sits in zero-initialised `.bss`, which rules out the MSVC `__security_cookie`, since that lives in initialised `.data`. The `0x0ABCE178`/`…E1E8`/`…E1F8` cluster, each with about 2.5k functions, looks like adjacent members of one global manager object.

### 4.8 Store map (`stores`)
This table joins each streaming store's name string, the function that references it (§4.4), that function's direct `E8` caller, and its extension slot in the registries above.

**Counts:**
- **Stores:** 43 store names: 36 that start a string run, plus 7 *tail-merged* names (§2.7) that live inside a longer store name. For example, `DrawableStore` is `BvhDrawableStore`+3.
- **Earlier counts:** `executable_scarlett.md` counts 37 `*Store` strings. That figure includes `RemoveFromStore` and misses the tail-merged names.
- **Name function:** 42 stores have one. `fwdbStore` has no RIP-relative reference, but its suffix `wdbStore` does.
- **Direct caller:** 38 stores have one.

**How the extension column is filled:**
- **`addr` evidence:** `stores` checks whether a store's name function or its caller RIP-references the extension string. **0 of 35** links pass that test, because the store code never references an extension string directly.
- **Every link is `name` evidence**, which makes all of them **Hypothesis:**. Each comes from the RAGE suffix convention (`TxdStore`→`td`, `DrawableStore`→`dr`, `ClipStore`→`cd`, …), or from the store/extension pairing already stated in the linked format doc.
- **What is verified:** The *registry slot* column is a verified address: the slot holds a pointer to that exact extension string.
- **No-extension stores:** 8 stores have no plausible extension and show —. These are `ExternalAllocationsStore`, `fwDummyStore`, `fwdbStore`/`wdbStore`, `TextMetaDataStore`, `MetaDataStore`, `FaceEngineSetupStore` and `MotionStore`.

| Store | Name string | Name function | Caller | Extension (Hypothesis) | Registry slot (index) | Evidence | Format doc |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `AnimSceneDictionaryStore` | `0x06782084` | `0x02227710` | `0x02227670` | `zascd` | `0x0618DB40` (52) | name | [motion_matching_and_facial.md](motion_matching_and_facial.md) |
| `AnimSceneStore` | `0x06782262` | `0x02B8FB20` | — | `zas` | `0x0618DA98` (31) | name | [motion_matching_and_facial.md](motion_matching_and_facial.md) |
| `AnimScriptDataStore` | `0x067822B4` | `0x05CEFEC0` | `0x02B8FB20` | `zasd` | `0x0618DAE0` (40) | name | — |
| `AnimStore` | `0x0678221E` | `0x05BAE100` | `0x05BADFE0` | `zad` | `0x0618DA50` (22) | name | — |
| `BvhDrawableStore` | `0x06782284` | `0x05BA61F0` | `0x05BA61C0` | `zbdr` | `0x062FCDA8` (15) | name | [geometry_and_bounds.md](geometry_and_bounds.md) |
| `BvhDwdStore` | `0x0678229E` | `0x05B92BD0` | `0x05B92BB0` | `zbdd` | `0x062FCDB0` (16) | name | [geometry_and_bounds.md](geometry_and_bounds.md) |
| `BvhFragmentStore` | `0x067820D1` | `0x05BA62D0` | `0x05BA62A0` | `zbft` | `0x062FCDB8` (17) | name | [geometry_and_bounds.md](geometry_and_bounds.md) |
| `ClipStore` | `0x06782197` | `0x05BADF30` | `0x05BADE10` | `zcd` | `0x0618D9F8` (11) | name | [anim_skeletons_clips.md](anim_skeletons_clips.md) |
| `ComputeGraphConstantsStore` | `0x06782105` | `0x05B8D050` | `0x05B8CF70` | `zcgc` | `0x0618DB70` (58) | name | [motion_matching_and_facial.md](motion_matching_and_facial.md) |
| `ComputeGraphStore` | `0x06782237` | `0x05B8CFA0` | `0x05B8CF70` | `zcg` | `0x0618DAD8` (39) | name | [motion_matching_and_facial.md](motion_matching_and_facial.md) |
| `ComputeSchemeStore` | `0x06782271` | `0x05CF1850` | `0x02B94140` | `zcs` | `0x062FCD98` (13) | name | — |
| `CoverMetaDataStore` | `0x067822F8` | `0x05920CE0` | — | `zcov` | `0x0618DB78` (59) | name | — |
| `DrawableStore` | `0x06782287` (= `BvhDrawableStore+3`) | `0x01DC40C0` | `0x05BBD880` | `zdr` | `0x062FCD40` (2) | name | [geometry_and_bounds.md](geometry_and_bounds.md) |
| `DwdStore` | `0x067822A1` (= `BvhDwdStore+3`) | `0x01DC41A0` | `0x05BBD8B0` | `zdd` | `0x062FCD50` (4) | name | [geometry_and_bounds.md](geometry_and_bounds.md) |
| `ExternalAllocationsStore` | `0x06782120` | `0x05CA76C0` | `0x023C2D20` | — | — | — | — |
| `FaceEngineSetupStore` | `0x06782182` (= `LegacyFaceEngineSetupStore+6`) | `0x059A8680` | `0x02B8FB20` | — | — | — | — |
| `FacialIdentityStore` | `0x06782070` | `0x05BA6990` | `0x05BA6960` | `zfid` | `0x0618DB18` (47) | name | [motion_matching_and_facial.md](motion_matching_and_facial.md) |
| `FacialTangentSpaceLutStore` | `0x067820AA` | `0x05B92CD0` | `0x05B92CB0` | `ztsl` | `0x0618DB08` (45) | name | — |
| `FragmentStore` | `0x067820D4` (= `BvhFragmentStore+3`) | `0x01DC87D0` | `0x05BC52E0` | `zft` | `0x062FCD48` (3) | name | [fragments_yft.md](fragments_yft.md) |
| `FrameFilterStore` | `0x06782147` | `0x05CA77B0` | `0x023C2D20` | `zfd` | `0x0618DA90` (30) | name | [modding_vfs_architecture.md](modding_vfs_architecture.md) |
| `fwdbStore` | `0x067822AA` | — | — | — | — | — | — |
| `fwDummyStore` | `0x0678209D` | `0x05CA75B0` | `0x023C2D20` | — | — | — | — |
| `HeightMapStore` | `0x067821A1` | `0x05BBBD70` | `0x05BBBD10` | `zhdat` | `0x0618DB28` (49) | name | [heightmesh_and_nav_aux.md](heightmesh_and_nav_aux.md) |
| `ImageMaskStore` | `0x06782228` | `0x05BBBB50` | `0x05BBBAF0` | `zmsk` | `0x0618DB20` (48) | name | — |
| `JointLimitDictStore` | `0x067820F1` | `0x05CA7860` | `0x023C2D20` | `zjd` | `0x0618DA48` (21) | name | [modding_vfs_architecture.md](modding_vfs_architecture.md) |
| `KitMetaDataStore` | `0x067822E7` | `0x01ED0060` | — | `zkit` | `0x0618DB68` (57) | name | — |
| `LegacyFaceEngineSetupStore` | `0x0678217C` | `0x059A8680` | `0x02B8FB20` | `zlfc` | `0x0618DAD0` (38) | name | — |
| `MapDataStore` | `0x067822C8` | `0x05BECA30` | `0x05BEC8B0` | `zmap` | `0x0618DA28` (17) | name | [mlo_and_world_scenes.md](mlo_and_world_scenes.md) |
| `MapTypesStore` | `0x06782139` | `0x05BB1EE0` | `0x05BB1EA0` | `ztyp` | `0x0618DA30` (18) | name | [mlo_and_world_scenes.md](mlo_and_world_scenes.md) |
| `MetaDataStore` | `0x067822FD` (= `CoverMetaDataStore+5`) | `0x05C0AF10` | — | — | — | — | — |
| `MotionMatcherStore` | `0x06782158` | `0x05B40DF0` | `0x05B40CD0` | `zmmd` | `0x0618DB10` (46) | name | [motion_matching_and_facial.md](motion_matching_and_facial.md) |
| `MotionStore` | `0x067821CA` (= `SecMotionStore+3`) | `0x05B54EA0` | `0x05B54D80` | — | — | — | — |
| `NetworkDefStore` | `0x06782252` | `0x05BBBC60` | `0x05BBBC00` | `znd` | `0x0618DA70` (26) | name | — |
| `PoseMatcherStore` | `0x0678216B` | `0x05B92B00` | `0x05B92AE0` | `zpmd` | `0x0618DA08` (13) | name | [motion_matching_and_facial.md](motion_matching_and_facial.md) |
| `PtFxAssetStore` | `0x067820E2` | `0x05C37770` | `0x05C37660` | `zpt` | `0x0618DA20` (16) | name | [dialogue_and_ptfx_deep.md](dialogue_and_ptfx_deep.md) |
| `RigStore` | `0x06782249` | `0x05CA7910` | `0x023C2D20` | `zrd` | `0x0618DB48` (53) | name | [modding_vfs_architecture.md](modding_vfs_architecture.md) |
| `ScaleformStore` | `0x067821FF` | `0x05C6C4C0` | `0x05C6C480` | `gfx` | `0x0618D9F0` (10) | name | [ui_script_audio_meta.md](ui_script_audio_meta.md) |
| `ScriptStore` | `0x067820C5` | `0x05CD9BA0` | `0x029918F0` | `zsc` | `0x062FCD90` (12) | name | [scripts_rage9.md](scripts_rage9.md) |
| `SecMotionAssetMapStore` | `0x067821B0` | `0x05BAC0F0` | `0x05BAC0B0` | `zsmam` | `0x0618DB50` (54) | name | — |
| `SecMotionStore` | `0x067821C7` | `0x01DB51A0` | `0x05BAC0B0` | `zsm` | `0x0618DAA0` (32) | name | — |
| `TextMetaDataStore` | `0x067822D5` | `0x05BBDB00` | `0x05BBDA30` | — | — | — | — |
| `TxdStore` | `0x06782295` | `0x01DC8660` | `0x05BC3FC0` | `ztd` | `0x062FCD58` (5) | name | [materials_and_skinning.md](materials_and_skinning.md) |
| `wdbStore` | `0x067822AB` (= `fwdbStore+2`) | `0x05C7C920` | `0x05C7C8C0` | — | — | — | — |

**Notes on specific links:**
- **`AnimSceneStore` → `zas`:** `motion_matching_and_facial.md` writes this as `#asc`, but the registry only has `#as`/`zas`. The shorter form is what the executable registers.
- **`ScaleformStore` → `gfx`:** `gfx` is a platform-neutral slot (Scaleform movie files), with no `z` form.
- **`MotionStore`:** The `.motion` databases in [modding_vfs_architecture.md](modding_vfs_architecture.md) have no `z`-prefixed registry entry. **Hypothesis:** They are loaded by `MotionStore` under the plain `.motion` name.
- **`FaceEngineSetupStore`:** It shares its name function `0x059A8680` with `LegacyFaceEngineSetupStore`, because that function references both the full string and its suffix.
- **Shared callers:** Five stores share the caller `0x023C2D20`: `ExternalAllocationsStore`, `fwDummyStore`, `FrameFilterStore`, `JointLimitDictStore` and `RigStore`. `0x02B8FB20` (the large `AnimSceneStore` name function) is also the caller of `AnimScriptDataStore`, `LegacyFaceEngineSetupStore` and `FaceEngineSetupStore`.
- **Hypothesis:** These shared callers are subsystem init routines that construct several stores each.
- **Extensions with no store:** Registry slots exist for `zbn` (bounds) and `znv`/`znvs` (navmesh), but there is no matching `*Store` name string, either as a run start or tail-merged. **Hypothesis:** Those stores are named only by hash in this build.

---

## 5. Verification

Every number in this doc comes from one of these commands. They take about 2–4 s each with the exe in `D:\Games\GTA6`; set `--game-dir` or `GTA6_DIR` to point elsewhere.

```powershell
python -B tools/exe_addrmap.py functions
# -> 299,257 entries, 515 chained, 92,353,193 / 99,875,174 bytes, size histogram
python -B tools/exe_addrmap.py strings
# -> 80,103 runs; ascii 80,020 (49,027 unique); utf16le 83 (82 unique)
python -B tools/exe_addrmap.py strings --grep "focusPed|world limits"
# -> 0x06784B74 focusPed, 0x06789D90 "The active camera is positioned outside ..."
python -B tools/exe_addrmap.py rtti
# -> 204 TypeDescriptors, 94 COLs, 94 vtables, 110 without COL, 14,993 candidates (90 with COL, 14,903 without)
python -B tools/exe_addrmap.py verify
# -> 2,421,552 candidates, 1,343,433 accepted, 1,216,309 in .pdata, 95.2% / 80.4% alignment, 67,192 vs 135, 12,940 vs 3,426
python -B tools/exe_addrmap.py xref --regex "[Cc]amera|focusPed|CamFlg|PrevCamMode"   # 10 targets, 17 hits, 11 funcs
python -B tools/exe_addrmap.py xref --regex "[Ww]eather|[Tt]imecycle|TimeOfDay|[Cc]lock"   # 5 targets, 6 hits
python -B tools/exe_addrmap.py xref --regex "FirstPerson|[Ff]irst.?[Pp]erson|[Aa]im[A-Z_]|ADS"   # 1 target, 2 hits
python -B tools/exe_addrmap.py xref --regex "^[A-Za-z0-9_]+Store$"   # 37 targets, 38 hits
python -B tools/exe_addrmap.py globals --limit 10   # 229,987 distinct .data/.bss targets; table 4.7
python -B tools/exe_addrmap.py index   # full CSV of all 1,343,433 operands
# verify (cont.) -> 598,282 DIR64 slots (.rdata 539,979 / .data 58,301 / .tls 2; targets .text 529,045 ...),
#   160,693 on a function begin; 7,060 C-string targets (5,720 run start / 1,340 inside or short);
#   1,680,834 E8 bytes, 788,339 on a function begin (control 41), 167,264 distinct callees
python -B tools/exe_addrmap.py strtables --limit 15   # 2,814 tables, 3,642 string slots, 270 RIP-referenced, 47 with >= 4; table 4.5
python -B tools/exe_addrmap.py strtables --grep "^(zpmd|zdatb)$"   # both registries; CSV lists all 81 + 15 entries
python -B tools/exe_addrmap.py xref 0x062E7210   # entity-type table -> 0x02228290
python -B tools/exe_addrmap.py callers 0x01169110   # 0 calls, 1 DIR64 slot at 0x0618D9A0 index 0
python -B tools/exe_addrmap.py callers 0x04A248B0   # 1 call site 0x04A2484C in 0x04A247E0
python -B tools/exe_addrmap.py callees 0x04A248B0   # 0x052DBAB0, 0x0550F720
python -B tools/exe_addrmap.py callers 0x01E77C40   # 1 call site 0x05C57F94 in 0x05C57F90
python -B tools/exe_addrmap.py callers 0x05BA6990   # 1 call site 0x05BA6964 in 0x05BA6960
python -B tools/exe_addrmap.py refs 0x0262D810   # 14 RIP refs, 1 call; 7 field names incl. 4 string+
python -B tools/exe_addrmap.py xref CamMode --exact   # tail-merged: 0x06783787 = PrevCamMode+4, 2 hits
python -B tools/exe_addrmap.py strtables --min-len 3 --limit 3   # 3,494 tables, 4,522 string slots, 294 RIP-referenced; 0x0618D9A0 = 156, 0x062FCD30 = 57
python -B tools/exe_addrmap.py stores
# -> 43 stores (36 run starts + 7 tail-merged), 42 with name function, 38 with caller; 35 extension links (addr 0, name 35), 35 in a registry
# -> 0x0618D9A0: 156 slots (z/i/# = 47 each, neutral 15), stride 52, 47/47
# -> 0x062FCD30: 57 slots (z/i/# = 18 each, neutral 3), stride 19, 18/18; table 4.8 = stores.csv
python -B tools/exe_addrmap.py xref --regex "(?i)(nav|bound|bnd|path).*store$"   # no match (no bounds/navmesh store name)
python -B tools/exe_addrmap.py xref DrawableStore --exact   # tail-merged 0x06782287 -> 0x01DC40C0 (same for DwdStore, FragmentStore, MotionStore, ...)
python -B tools/exe_addrmap.py xref --regex "^z[a-z]{2,6}$" --abs --limit 0
# -> 64 absolute-pointer hits in 2 tables (0x0618D9A0, 0x062FCD30), 0 z-extension RIP hits inside any store name function
python -B tools/exe_addrmap.py leaves --at 0x04A24A14 0x04AD39F3
# -> .pdata gaps 7,518,506 / 99,875,174 bytes (7.5%); 73,245 non-begin E8 targets
# -> gap 58,426 (97.8% aligned), >=2 calls 26,484 (99.1%), >=5 calls 9,801 (99.0%); inside 14,819 (8.4%), >=2 calls 0
# -> control 7.6% in gaps, 6.1% aligned; 1,270 unaligned gap targets -> noise <= 1,355 (2.3%); leaves.csv 57,156 rows
# -> 0x04A24A14 in leaf 0x04A24A10 (+0x4); 0x04AD39F3 no E8-called leaf in its gap
# -> leaf ranges 57,156, median 32, max 87472; 17,624 end at next leaf, 39,532 at gap end
# -> E8 sites 788,339; --with-leaves adds 618,535 (= sum of leaf call counts) -> 1,406,874
# -> leaf call sites 618,524 in .pdata / 9 in a leaf range / 2 elsewhere; control (target+5) 5
# -> DIR64 targets in gaps 45,453 (45,446 16-aligned, 44,196 not an E8 leaf); 1,872 leaf ranges overestimated
# -> 0x04A24A14: leaf_range 0x04A24A10-0x04A24A60, gap DIR64 0x04A24A30 0x04A24A50 <- run 0x066C8430 idx 1, 2
# -> 0x04AD39F3: gap 0x04AD39CF-0x04AD3A10, RIP 0, E8 0, DIR64 0x04AD39D0/E0/F0/3A00 <- run 0x066D16F8 idx 163/165/166/167
python -B tools/exe_addrmap.py callees 0x04A248B0 --with-leaves   # 3 calls, 1 to leaf 0x04A24A10 (site 0x04A24968)
python -B tools/exe_addrmap.py callers 0x04A24A10   # leaf (auto --with-leaves): 1 site 0x04A24968 in 0x04A248B0
python -B tools/exe_addrmap.py refs 0x04A24A14   # leaf 0x04A24A10-0x04A24A60: 1 RIP ref -> 0x061837A0
python -B tools/exe_addrmap.py refs 0x04AD39F3   # error: not in a .pdata function or E8-called leaf
python -B tools/exe_addrmap.py strtables --limit 0
# -> 2,814 tables, 270 starts RIP-referenced (9.6%); 2,544 without: 70 start is a DIR64 target, 80 RIP ref on a later slot
python -B tools/exe_addrmap.py strtables --split --limit 15   # N=4: 2,815 tables, 271 (273 either view); 47 with >= 4; split table in 4.5
python -B tools/exe_addrmap.py strtables --split 1 --limit 0   # 2,862, 152 (5.3%), 1,352 moved, 152/272/274
python -B tools/exe_addrmap.py strtables --split 2 --limit 0   # 2,816, 270, 59 moved, 270/272/274
python -B tools/exe_addrmap.py strtables --split 3 --limit 0   # 2,816, 271, 16 moved, 271/272/274
python -B tools/exe_addrmap.py strtables --split 8 --limit 0   # 2,815, 270, 8 moved, 270/271/272
python -B tools/exe_addrmap.py xref --regex "^z[a-z]{2,6}$" --abs --split --limit 0   # 64 hits, 2 tables: 0x0618D9E0 (0x055AA770), 0x062FCD30
python -B -m unittest tests.test_help   # --help for every tool without the game
```

The slot statistics for RTTI-stripped vtables (median 11, 9,081 with ≥ 10, max 2,231) come from `rtti`'s output file:

```powershell
python -B -c "import csv;s=sorted(int(r['slots']) for r in csv.DictReader(open(r'D:\GTA6-work\exe_addrmap\vtables_no_rtti.csv')));print(len(s),s[len(s)//2],sum(v>=10 for v in s),s[-1])"
# -> 14903 11 9081 2231
```

The count of 24 store functions that are exactly `0xA7` bytes comes from the `xref` CSV:

```powershell
python -B -c "import csv;r=[x for x in csv.DictReader(open(r'D:\GTA6-work\exe_addrmap\xref__A_Za_z0_9__Store_.csv')) if x['func_begin_rva']];print(sum(int(x['func_end_rva'],16)-int(x['func_begin_rva'],16)==0xA7 for x in r))"
# -> 24
```

---

## 6. Open questions

1. **Recall of the xref scan is unmeasured.** The opcode-shape filter rejects about 1.08M of the 2.42M candidate bytes. Some of those are real `[rip+disp32]` operands with uncommon opcodes (for example EVEX, `F6`/`F7` non-TEST forms, or 3DNow), so an `xref` with zero hits does not prove a string is unreferenced. Measuring recall would need an instruction-length decoder, which is out of scope for an addresses-only tool.
2. **Most pointer tables have no static owner.** Of 2,814 string pointer tables, 270 have a RIP-relative reference to their run start. Splitting runs at slot-kind changes (§2.5) was measured and does not fix this: the best result is 274 tables owned by either view. Splitting at every change *lowers* the count to 152, because most string slots are fields of mixed records. Of the 2,544 unowned tables, 70 are reached through a second DIR64 pointer and 80 through a RIP reference to a later slot. **Hypothesis:** The remaining ~2,400 are reached through a register base plus offset (for example a record inside a larger `.rdata` struct), which an addresses-only scan cannot see. Next steps: follow the DIR64 pointer to the 70 tables, and add a stride check that recognises record arrays (`{str, code}` repeating).
3. **Most functions are anonymous.** `-fno-rtti` and stripped PSO names leave about 14.9k COL-less vtable candidates. Their slot-0 functions could be grouped by the strings they reference to name class families. Every such name would be a **Hypothesis:**.
4. **The 2,231-slot pointer run is unidentified.** **Hypothesis:** It is a script-native handler table. Confirming that requires the native hash table, which is not in `.rdata` as plaintext.
5. **Indirect calls are not in the call graph.** Virtual and indirect calls (`FF /2`) do not appear in `callers`. For a virtual function, use `callers` to find its DIR64 vtable slot, then `xref` the vtable start to find the constructors that install it.
6. **Functions outside `.pdata`.** Leaves from `E8` targets are now in the call graph (`--with-leaves`, §2.8), and `callers`/`callees`/`refs` accept a leaf RVA. `0x04A24A14` resolves to leaf `0x04A24A10`, which `0x04A248B0` calls. `0x04AD39F3` is still unresolved by `E8`, but its gap holds four 16-aligned DIR64 targets, and it lies at `0x04AD39F0` + 3 (§4.1). **Hypothesis:** It is a pointer-reached leaf. Still open:
   - **Pointer-reached leaves:** 44,196 16-aligned DIR64 gap targets are not `E8` leaf starts. Adding them as leaf starts would let `refs 0x04AD39F3` work, and would shorten the 1,872 leaf ranges known to be too long. Their noise has not been measured yet (an alignment control like §2.8's is needed).
   - **Leaf ends:** Ends are an upper bound (**Hypothesis:**). Measuring the real end needs either the next pointer-reached start or padding detection. Padding detection would read bytes, which stays within the ≤ 16-byte rule only if no bytes are printed.
7. **No address evidence for store↔extension links.** None of the 35 links is backed by an address relationship: no store's name function or caller references its extension string. The registry is probably consumed by index or by hash elsewhere, so confirming a link would need a different kind of evidence, such as pairing each RPF9 entry's extension with the store that loads it in a format doc. Until then, every row in §4.8 stays **Hypothesis:**.
