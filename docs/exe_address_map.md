# GTA VI Executable Address Map (`game_scarlett_master.exe`)

Static address map of the Xbox Series X|S (Scarlett) executable: `.pdata` function ranges, `.rdata` string RVAs, MSVC RTTI vtables, RIP-relative cross-references, and the most-referenced `.data`/`.bss` globals.

> **Tool:** [`tools/exe_addrmap.py`](../tools/exe_addrmap.py) (`functions`, `strings`, `rtti`, `xref [--abs [--split N]]`, `strtables [--split N]`, `stores`, `leaves`, `callers`/`callees`/`refs [--with-leaves] [--leaf-sources]`, `vslots [--split-vtables]`, `vtables`, `globals`, `registrars`, `bounded`, `codechains`, `blockreaders`, `shared-globals`, `verify`, `index`). It reuses `Pe64Image` from [`tools/exe_inspect.py`](../tools/exe_inspect.py).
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
| Leaf starts, all sources (`e8`+`e9`+`ptr`+`rip`, 16-aligned) | **142,432** (101,352 with `e8,ptr`) | `leaves --leaf-sources` |
| `E9` jumps landing on a `.pdata` start (tail calls) | **68,525** (control: 49); 17,253 end their function | `leaves` |
| Vtables split at RIP-referenced slots | **25,817** (10,824 were merged into a neighbour); 117 labeled by a name accessor | `vtables` |
| Shared-slot vtable families (cap 32) | **1,795** covering 10,702 vtables; 0 accessor-index conflicts | `vtables` |
| Families after merging equal-length co-installed pairs | **2,308** covering 12,558 vtables; 0 conflicts | `vtables --ctors --merge-ctors` |
| Lone string slots in constant-stride struct arrays | **766** of 1,261 (98 chains; 64 reached via DIR64) | `strtables --periods` |
| Folded trivial-stub leaves in DIR64 slots (`0x4810`/`0x4380`/`0x4870`) | **175,224** slots | `callers` |
| C++ dynamic initializer list (`.CRT$XCU`, iterated by `0x056A1D54`) | **1,114** slots at `0x0678F688`; 720 call `atexit`-like `0x055DCC0C` | `ptrrun --calls-to` |
| Handlers stored into `.bss` tables by bulk loaders (≥ 100 each) | **19,863** exclusive of 20,641 (96%; control 51%) | `registrars` |
| Dense loader blocks (≥ 64 targets) with a non-startup RIP reader | **131** of 224 (random same-size windows: 39–65); 221 of 224 writers link the shared head `0x0ABCE390`; the largest block has 0 readers | `blockreaders` |
| Camera seed `.data`/`.bss` shared globals (8 seeds, 1-hop `E8`) | **0** direct / **6** one-hop shared (control mean 1.60, p95 5, max 15); **3** on 5 independent seeds (control p95 3) — all **Hypothesis:** | `shared-globals` |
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
- **Hypothesis:** Most are vtables of RAGE game classes.
- **The largest runs are vtables too (`ptrrun`).** The five largest merged candidates (2,231, 2,095, 1,987, 1,963 and 1,691 slots) are back-to-back vtables, not flat handler tables. Each has many RIP references *inside* the run, almost all of them on split-vtable starts:

| Run | Slots | Kinds (leaf / func) | Distinct targets | RIP refs inside (functions) | Split-vtable starts | Kind period |
| :--- | ---: | :--- | ---: | :--- | ---: | ---: |
| `0x0650A6F0` | 2,231 | 1,563 / 668 | 938 | 826 (430) | 223 | 10 |
| `0x063EBC60` | 2,095 | 1,919 / 176 | 189 | 184 (184) | 175 | 12 |
| `0x062102F0` | 1,987 | 1,456 / 531 | 176 | 15 (15) | 15 | — |
| `0x063721F0` | 1,963 | 960 / 1,003 | 331 | 100 (87) | 50 | — |
| `0x065BDCB0` | 1,691 | 965 / 726 | 557 | 323 (306) | 127 | 14 |

- **Folded stubs:** Three 16-byte leaves at the start of `.text` dominate these runs, and vtables in general. `0x00004810` is held by 100,069 DIR64 slots, `0x00004380` by 54,468 and `0x00004870` by 20,687, about 29% of all 598,282 DIR64 slots. They reference nothing (`refs`) and have few `E8` callers (25, 66 and 2). **Hypothesis:** They are the linker's folded trivial virtuals (empty body, `return 0`, `return 1` or similar). Because they sit at many indices, the shared-slot families (§4.10) ignore them.
- **Periods:** A period of 10, 12 or 14 in the leaf/func kind sequence means runs of equal-length sibling vtables.

**Split vtables (`vtables`).**
- **Why candidates merge:** A COL-less vtable has no COL pointer in front of it. Back-to-back vtables therefore read as one candidate under the rule "previous qword does not point into `.text`".
- **The split rule:** `split_vtables` starts a vtable at *every* RIP-referenced, 8-aligned `.rdata` qword that points into `.text`, since constructors load each vtable's own start. A vtable ends at the next start or at the first qword that does not point into `.text`.
- **Counts:** This gives 25,817 vtables, against 14,993 merged candidates (both counts include the COL vtables). 10,824 of the starts sit directly after another code pointer, so they were merged before.
- **Slot counts:** Median 9 slots; 11,776 have ≥ 10; maximum 530.
- **Possible false splits:** 700 vtables have 1 slot and 2,723 have 2. 2,476 pieces of 1–2 slots are directly followed by another start. That is an upper bound on false splits from a RIP reference into the middle of a vtable. **Hypothesis:** Most are real small classes, such as interfaces with only a virtual destructor.
- **Validation:** The named families of §4.9 come out with one fixed accessor slot each (§4.10): `ptxu_`/`ptxd_` 30/30 at index 5 of 20-slot vtables, and AI behaviours 15/15 at index 10 of 12-slot vtables.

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

**Run shapes and struct arrays (`strtables --periods`).** Each table's contiguous run is classed by its slot-kind sequence. The kinds are `str`, `func` (`.pdata` begin), `leaf`, other `code`, `rdata`, `.data` and `.data(bss)`, with leaf sources `e8,ptr`. A run has a period `p` when `kind[i] == kind[i+p]` for ≥ 95% of positions.

| Tables | Single-slot run | Period 1 (all one kind) | No period ≤ 16 | Period ≥ 2 with a string |
| :--- | ---: | ---: | ---: | ---: |
| Owned (270) | 91 | 39 | 140 | 0 |
| Unowned (2,544) | 1,170 | 17 | 1,357 | 0 |

- **No pointer-only record arrays:** No run repeats a mixed pattern such as `{str, func}`. **Hypothesis:** Name/handler records keep non-pointer fields between their pointers, so their pointers never form one contiguous run.
- **Struct arrays:** Instead, the lone string slots (1-slot runs) line up at constant strides. 766 of the 1,261 lone slots (61%) form 98 chains of ≥ 3 at a stride of 16..0x100 bytes. The strides are `0xB0` (47 chains), `0x18` (43), `0x10` (4) and one each of `0x20`, `0x28`, `0x30` and `0x60`.
- **How the chains are reached:** 64 of the 98 have a DIR64 pointer at or up to one stride before the head, so they are reached through another pointer, such as a class-info struct. Only 5 have a RIP reference there. This explains much of the "no static owner" result.
- **`0x18` chains:** These hold ActionScript built-in names.
  - `0x0672DD38` (76 entries): `SEMICOLON`, `SHIFT`, `SLASH`, `SPACE`, `STRING_BEGIN`, …
  - `0x0672D258` (72 entries): `KEYNAME_BEGIN`, `KEYNAME_BREAK`, `KEYNAME_CLEARDISPLAY`, …
  - `0x06745368` (28 entries): `PAD_BACK`, `PAD_START`, `PAD_A`, `PAD_B`, `PAD_X`, …
  - `0x06728128`: `NEGATIVE_INFINITY`, `POSITIVE_INFINITY`, `MIN_VALUE`, `MAX_VALUE`
  - `0x06729ED0`: `allowLoadBytesCodeExecution`, `applicationDomain`, `checkPolicyFile`, `securityDomain`
  - **Hypothesis:** These are the Scaleform AS3 VM's built-in class trait tables (`Keyboard`, `GamePad`, `Number`, `LoaderContext`), with a 24-byte member record of a name pointer plus two other fields.
- **`0xB0` chains:** These repeat one name, for example `afactor` × 3 at `0x0656BBA0` and `0x0656C120`. **Hypothesis:** They are arrays of 176-byte parameter descriptors.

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
- **Not covered by `E8` alone:** A leaf reached only by a jump, a pointer or a `lea` has no `E8` site. `--leaf-sources` adds those (below).

**Leaf ranges (default source `e8`).**
- **Definition:** Each leaf start gets the range `[start, min(next leaf start, gap end))`. **Hypothesis:** This is an upper bound on the real extent, since it includes trailing padding and any leaf in the same gap that has no `E8` site.
- **Shape:** 57,156 ranges, median 32 bytes, maximum 87,472 bytes. 17,624 end at the next leaf and 39,532 at the gap end.
- **Known overestimates:** 1,872 ranges contain a 16-aligned DIR64 target after their start (see below), so their real end is earlier.

**Leaves in the call graph (`--with-leaves`).**
- **What it changes:** `callers`, `callees` and `refs` accept a leaf RVA. `parse_func_arg` falls back to the leaf range when the address is in no `.pdata` function. A leaf argument turns `--with-leaves` on automatically, because a leaf has no `E8` caller otherwise. On a `.pdata` function, `--with-leaves` adds leaf callees (tagged `leaf` / `call-leaf`) and maps call sites inside leaves to their leaf.
- **Extra call sites:** 618,535 `E8` sites land on a leaf start. That is equal to the summed call counts in `leaves.csv`, and it takes the index from 788,339 to 1,406,874 sites. Where those sites are: 618,524 inside a `.pdata` function, 9 inside a leaf range, 2 elsewhere. Leaves should make no calls, so finding only 9 sites inside leaf ranges supports the leaf reading.
- **Precision:** The control (`target + 5` on a leaf start) gives 5 hits. Leaf starts are themselves defined by `E8` targets, so this does not bound the ≤ 1,355 noise *starts* (§2.8 noise bound). It does show that random bytes almost never hit a real leaf start.

**Leaf sources (`--leaf-sources`).** A leaf start is any 16-aligned target in a `.pdata` gap, from one or more of four sources:

| Source | What lands in a gap | Gap targets | 16-aligned | Noise bound (unaligned × 16/15) | Aligned, not `E8` | Aligned, only this source | References to aligned targets |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `e8` | `call rel32` | 58,426 | 57,156 (97.8%) | 1,355 | 0 | 46,632 | 618,535 |
| `e9` | `jmp rel32` | 17,718 | 15,691 (88.6%) | 2,162 | 6,327 | 5,707 | 46,104 |
| `ptr` | `.reloc` DIR64 slot | 45,453 | 45,446 (100.0%) | 7 | 44,196 | 42,924 | 367,731 |
| `rip` | `[rip+disp32]` operand | 40,005 | 36,979 (92.4%) | 3,228 | 36,451 | 34,997 | 105,074 |

- **Union:** All four sources together give 142,432 aligned starts, 85,276 of them with no `E8` call.
- **Precision ranking:** `ptr` is the cleanest. The loader relocates every DIR64 slot, so these are genuine absolute addresses, and only 7 are unaligned. `rip` and `e9` inherit noise from byte-pattern scanning (§3), and `e9` targets also include jumps to cold blocks.
- **Default:** The default stays `e8`, so every earlier number is unchanged. `e8,ptr` is the recommended setting (`vslots` uses it).

| `--leaf-sources` | Leaf ranges | Median size | End at next leaf / at gap end | Ranges with a DIR64 target inside |
| :--- | ---: | ---: | :--- | ---: |
| `e8` | 57,156 | 32 | 17,624 / 39,532 | 1,872 |
| `e8,ptr` | 101,352 | 16 | 44,549 / 56,803 | 0 |
| `all` | 142,432 | 16 | 71,734 / 70,698 | 0 |

- **`E8` sites are unchanged across settings.** Any `E8` site that lands on an aligned gap target is already an `e8` start, so `--with-leaves` always adds 618,535 sites. The `target+5` control rises from 5 (`e8`) to 9 (`e8,ptr`) and 17 (`all`).

**Where pointer-reached leaves live (`leaves`).**
- **Counts:** 367,731 DIR64 slots point at an aligned `ptr` leaf start. They sit in 17,642 pointer runs, and 367,537 of the slots are in `.rdata`.
- **Context of those slots:**
  - 360,559 are in a run that also points at a `.pdata` function start.
  - 358,349 are in a run whose start is RIP-referenced.
  - 359,071 (97.6%) are inside a RIP-referenced vtable candidate (§2.3).
- **Hypothesis:** Pointer-reached leaves are mostly small virtual methods (getters, empty overrides, name accessors) that need no unwind data. §4.9 shows a name-accessor family.

**Tail jumps (`E9`).**
- **On function starts:** 68,525 of 512,610 `E9` bytes land exactly on a `.pdata` start. The control (`target+5`) gives 49.
- **Final tail calls:** 17,253 of those 68,525 sites are the last 5 bytes of their `.pdata` range.
- **Hypothesis:** The others are tail calls on early-return paths, or sit in chained fragments.
- **In `callers`:** It now lists these as `jmp` rows. For example, `0x04E6A3A0` has 1 `E8` caller and 857 tail-jump sites, and `0x0259ED20` has 616 and 701. Jumps are not added to `callees` or to `--with-leaves`.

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
5. `gap_targets(source)` collects gap targets for `e8`/`e9` (the same `rel32` byte scan, with opcode `E8` or `E9`), `ptr` (`reloc_index` targets) or `rip` (`riprel_index` targets). `leaf_ranges` uses the union of the 16-aligned targets from the sources in `--leaf-sources`.
6. **`vslots <regex>`:**
   1. Finds every `.pdata` function or leaf (sources `e8,ptr`) that RIP-references a string run matching the regex.
   2. Finds the DIR64 slots that hold each owner's start, and maps each slot to its index inside the enclosing RIP-referenced vtable candidate (`count_anonymous_vtables`, §2.3).
   3. Reports the most common difference between indices in one candidate.
   - **Why the stride matters:** A candidate stops only where the previous qword does not point into `.text`. Back-to-back vtables therefore merge into one candidate, and the stride is the vtable length. `index mod stride` is then the slot within each vtable.
   - **`--split-vtables`:** Indexes into the split vtables of step 7 instead. For example, `vslots "^ptxu_" --split-vtables` gives 27 vtables, all at index 5.
7. **`vtables`:**
   1. `split_vtables` (§2.3).
   2. `name_accessors`: leaf ranges ≤ `--max-size` with exactly one RIP operand that points at an identifier C-string.
   3. Each vtable slot is read, and slots holding an accessor become labels.
   4. Families are built with union-find over slot targets that occur at a single index in 2..`--cap` vtables.
   5. Output is `vtables_split.csv`: vtable RVA, slots, merged flag, family RVA (lowest member) and size, accessor indices/RVAs and labels.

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
- **`0x04AD39F3` (`ptxu_CameraEvolution`):** It sits in the 65-byte gap `0x04AD39CF`–`0x04AD3A10`, which has no `E8` target. The gap holds four 16-aligned DIR64 targets: `0x04AD39D0`, `0x04AD39E0`, `0x04AD39F0` and `0x04AD3A00`. All four are held by slots 163 and 165–167 of the pointer run `0x066D16F8`, and `0x04AD39F3` = `0x04AD39F0` + 3. **Hypothesis:** `0x04AD39F0` is a pointer-reached leaf (a vtable or callback-table entry) and is not called directly. With `--leaf-sources e8,ptr`, `refs 0x04AD39F3` resolves it to the 16-byte leaf `0x04AD39F0`–`0x04AD3A00`. Its only reference is `ptxu_CameraEvolution`, and its only reference *to* it is DIR64 slot `0x066D1C28`, index 166 of run `0x066D16F8`. That run is RIP-referenced from `0x00108F90` and `0x009862A0` (`xref 0x066D16F8`). **Hypothesis:** It is the name accessor of the `ptxu_CameraEvolution` particle behaviour (§4.9).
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

**Leaf range caveat.** `leaves --at 0x04A24A14` also shows DIR64 targets at `0x04A24A30` and `0x04A24A50` in the same gap, held by slots 1 and 2 of run `0x066C8430`. **Hypothesis:** The leaf `0x04A24A10` really ends at or before `0x04A24A30`. It is one of the 1,872 overestimated ranges (§2.8). With `--leaf-sources e8,ptr`, its range becomes `0x04A24A10`–`0x04A24A30`.

**Tail jumps.** `callers 0x04E6A3A0` lists 1 `E8` site and 857 `E9` sites (`jmp` rows). The first jump sites, `0x021DEC24`, `0x021E5A34` and `0x021E6304`, each end exactly at the end of their `.pdata` function. **Hypothesis:** `0x04E6A3A0` is a shared epilogue or helper that many functions finish by jumping into.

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
| `wdbStore` | `0x067822AB` (= `fwdbStore+1`) | `0x05C7C920` | `0x05C7C8C0` | — | — | — | — |

**Notes on specific links:**
- **`AnimSceneStore` → `zas`:** The extension is `#as` (platform forms `zas`/`ias`). The registry at `0x0618D9A0` has `zas`, `ias` and `#as`, and no `#asc` (verified in T018).
- **`ScaleformStore` → `gfx`:** `gfx` is a platform-neutral slot (Scaleform movie files), with no `z` form.
- **`MotionStore`:** The `.motion` databases in [modding_vfs_architecture.md](modding_vfs_architecture.md) have no `z`-prefixed registry entry. **Hypothesis:** They are loaded by `MotionStore` under the plain `.motion` name.
- **`FaceEngineSetupStore`:** It shares its name function `0x059A8680` with `LegacyFaceEngineSetupStore`, because that function references both the full string and its suffix.
- **Shared callers:** Five stores share the caller `0x023C2D20`: `ExternalAllocationsStore`, `fwDummyStore`, `FrameFilterStore`, `JointLimitDictStore` and `RigStore`. `0x02B8FB20` (the large `AnimSceneStore` name function) is also the caller of `AnimScriptDataStore`, `LegacyFaceEngineSetupStore` and `FaceEngineSetupStore`.
- **Hypothesis:** These shared callers are subsystem init routines that construct several stores each.
- **Extensions with no store:** Registry slots exist for `zbn` (bounds) and `znv`/`znvs` (navmesh), but there is no matching `*Store` name string, either as a run start or tail-merged. **Hypothesis:** Those stores are named only by hash in this build.

### 4.9 Name-accessor leaves in vtables (`vslots`)
Some classes return their type name from a tiny virtual method that has no `.pdata` entry. `vslots` finds them: the method is a leaf whose only string reference is the name, and whose start sits in a vtable slot.

**Survey (`vslots "^[A-Za-z_][A-Za-z0-9_:]{3,}$" --leaf-only --limit 200`).**
- **Owners:** 12,578 identifier-like strings have 1,875 owner functions. 144 of the owners are leaves, and 98 of those are inside a vtable candidate.
- **Leaf sizes:** Of the 161 leaf rows, the most common range sizes are 16 bytes (114 rows), 48 (12), 32 (12) and 64 (9).
- **Name accessors:** 90 leaves are 16 bytes, reference exactly one string, and sit in a vtable.

**Particle behaviours (`vslots "^ptxu_"`, `vslots "^ptxd_"`).**
- **Counts:** 27 `ptxu_*` names have 29 owners. 27 are 16-byte leaves in a vtable, one per name; the other 2 are `.pdata` functions that reference all of the names (registration lists).
- **Layout:** Indices inside one candidate are mostly 20 apart, so the vtables are 20 slots long.
  - Candidate `0x063069D0` holds `ptxu_Light`, `ptxu_Liquid`, `ptxu_River`, `ptxu_Wind` and `ptxu_ZCull` at indices 5, 25, 45, 65 and 85.
  - Index mod 20 across all 27 leaves: 5 × 19, 6 × 5, 19 × 3.
- **`ptxd_` (draw) types:** `ptxd_Model`, `ptxd_Sprite` and `ptxd_Trail` are 16-byte leaves at indices 26, 46 and 66 of `0x066D16F8`, so their index mod 20 is 6. This is the same run and the same slot position as `ptxu_CameraEvolution` (index 166, §4.1).
- **Hypothesis:** `ptxu_*` (particle update) and `ptxd_*` (particle draw) behaviours derive from a common base whose 20-slot vtable has a `GetName`-style accessor at a fixed slot. The slot shows as 5 or 6 depending on where the merged candidate starts.

| Leaf | Vtable candidate | Index | String |
| :--- | :--- | ---: | :--- |
| `0x0297FF00` | `0x063069D0` | 5 | `ptxu_Light` |
| `0x0297F9C0` | `0x063069D0` | 25 | `ptxu_Liquid` |
| `0x0297F8D0` | `0x063069D0` | 45 | `ptxu_River` |
| `0x0297F7F0` | `0x063069D0` | 65 | `ptxu_Wind` |
| `0x0297F6A0` | `0x063069D0` | 85 | `ptxu_ZCull` |
| `0x04AD4760` | `0x066D16F8` | 26 | `ptxd_Model` |
| `0x04AD4680` | `0x066D16F8` | 46 | `ptxd_Sprite` |
| `0x04AD4060` | `0x066D16F8` | 66 | `ptxd_Trail` |

**Other families in the survey.**
- **AI behaviours:** Candidate `0x064022F0` holds 14 name leaves: `TakeVehicle` (10), `Scenario` (22), `InteriorCover` (34), `Hide` (48), `Trapped` (60), `Town` (72), `CrimeReport` (84), `BurstFly` (96), `Penned` (108), `InteriorEscape` (120), `FishFlee` (132), `Flock` (144), `FleeGoal` (168) and `GameShapeEscape` (180). From `Hide` onward the indices are exactly 12 apart, with one 24-slot step at `FleeGoal`. The first three are 12 apart and 14 before `Hide`. `Cower` (22) and `Traffic` (34) sit in candidate `0x0640A7D0`.
  - **Hypothesis:** These are ped behaviour or flee-context classes, mostly with 12-slot vtables. Not every 12-slot vtable in the run carries a name.
- **Zone shapes:** `RectangularZone`, `CircularZone` and `StaticZoneClipSelectionRule` are each at index 4 of their own small candidates (`0x063C8FB0`, `0x063C8F70`, `0x063C8F20`).
- **Paired accessors:** A `*Param` name and a type name sit in adjacent slots. Examples: `resetParam` and `RollingReset` (360/361 in `0x0639D3C0`), `penaltyParam` and `Penalty` (140/141 in `0x0639CEF0`), `earlyParam` and `EarlyResetTrackingActivation` (360/361 in `0x0639BCF0`), and `bindParam` and `Binding` (146/147 in `0x0639BCF0`).
  - **Hypothesis:** These are adjacent "parameter name" and "type name" virtuals of a configurable-rule class family.
- **Stream backends:** `TcpIp`, `GrowBuffer`, `DStorage` and `RawStreamer` are all at index 62 of their own candidates.
  - **Hypothesis:** These are file-device / stream-backend classes that share a base vtable, with the name accessor at slot 62.

The indices above are positions inside *merged* candidates. §4.10 replaces them with per-vtable indices.

### 4.10 Vtable families (`vtables`)
Every COL-less vtable is split as in §2.3. Each slot that points at a name-accessor leaf labels the vtable. A name accessor is a leaf range (sources `e8,ptr`) of ≤ 16 bytes with exactly one RIP operand, and that operand points at an identifier C-string of ≥ 3 characters.

**Labels.**
- **Accessors found:** 105 name-accessor leaves, 96 of them in a vtable slot.
- **Labeled vtables:** 117 of 25,817 (11 have more than one accessor).
- **Sensitivity:** Labeling barely depends on the settings. It gives 117–119 vtables for `--leaf-sources e8,ptr`/`all` with `--max-size` 16, 32 or 128. `e8` alone labels 0, because every accessor is pointer-reached.
- **Hypothesis:** Most classes in this build carry no plaintext name, which is why only 0.5% of vtables get a label.

**Name families: same vtable length, same accessor slot.** Families with ≥ 2 vtables:

| Slots | Accessor index | Vtables | Names (accessor leaf) | Hypothesis |
| ---: | ---: | ---: | :--- | :--- |
| 20 | 5 | 30 | 27 `ptxu_*`, `ptxd_Model`/`Sprite`/`Trail` | Particle behaviour base class with a name getter at slot 5 |
| 29 / 28 | 25 | 20 / 6 | `Event` (one shared leaf `0x04D413E0` in all 24 named vtables at index 25), plus `NetStatusEvent`, `TimerEvent` | Event class hierarchy; most subclasses inherit the base name getter |
| 12 | 10 | 16 | `Scenario`, `InteriorCover`, `Hide`, …, `GameShapeEscape` (`0x06402350`…`0x06402840`), `Cower`, `Traffic` | Ped behaviour / flee-context classes |
| 13 / 14 | 3 | 8 / 5 | `Base`, `GetTitle`, `GetMember`, `PostMember`, `DeleteMember`, `GetGlobal`, `GetSimpleHosted`, `PostSimpleHosted`, `UNKNOWN` | Web-API request classes (method + resource kind) |
| 81 | 62 | 6 | `DStorage`, `TcpIp`, `Local`, `Memory`, `Count`, `GrowBuffer` (+ `RawStreamer`, 130 slots, also index 62) | File-device family (`fiDevice`-style) |
| 70 | 68 | 5 | `bindParam`, `earlyParam`, `penaltyParam`, `resetParam` (+ type name at 69) | Configurable rule classes |
| 15 | 7 | 4 | `Gameplay`, `Transport`, `Vehicles`, `Weapons` (+ shared `_common` at 8, `*info` at 11) | Data-category descriptors |
| 5 | 4 | 3 | `NAME_NOT_AVAILABLE` (shared leaf) | — |
| 7 | 4 | 2 | `CircularZone`, `RectangularZone` | Zone shapes |
| 8 | 1 | 2 | `StatUpdate`, `gtri` | — |

**Grouping by shared slots (no strings needed).**
- **Rule:** Two vtables are linked when they hold the same function at the same index. That is how an inherited, non-overridden virtual looks.
- **Identical-code folding:** The linker folds identical stubs (`return 0`, empty bodies) into one function shared by unrelated classes. A slot target therefore links only if two things hold:
  - it occurs at a single index across all vtables;
  - at most `--cap` vtables hold it (default 32).
- **Inputs:** There are 93,040 distinct slot targets. 90,813 of them occur at a single index, and 9,611 qualify as links.
- **Result (cap 32):** 1,795 families with ≥ 2 vtables, covering 10,702 of the 25,817 vtables. The largest have 177, 150, 140, 113 and 102 vtables.

| `--cap` | Families (≥ 2) | Vtables covered | Largest | Accessor-index conflicts | Vtables in a family with a named member |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 2,138 | 7,934 | 57 | 0 of 51 | 172 |
| 32 | 1,795 | 10,702 | 177 | 0 of 39 | 227 |
| 64 | 1,593 | 12,339 | 242 | 0 of 39 | 333 |
| 256 | 1,373 | 14,746 | 837 | 0 of 39 | 512 |

**Purity check against the name labels.**
- **Definition:** A conflict is a family whose named members share no accessor index. There are none at any cap.
- **Families with more than one name family (7):** In each, the members agree on the accessor index and the vtable lengths differ by one or two slots. That fits a derived class adding virtuals (`Event` 28/29, rules 70/71, web API 13/14, devices 81/130, …).
- **What grouping misses:** Particle behaviours split into 9 families (largest 10) and AI behaviours into 15. Those classes override every non-stub method, so nothing inherited links them. Only names reunite them.
- **Spreading names (`vtables`):** 110 unnamed vtables share a family with a named one, which raises the labeled total to 227. A spread label means "same base as X", not "is X" (**Hypothesis:**).
- **String hints (`vtables --hints`):** For each vtable, the hint is the identifier string (≥ 6 characters, used by ≤ 20 functions) that its slot methods reference most often. Name-accessor slots are skipped, so the hint is independent evidence.
  - **Coverage:** 209 of 25,817 vtables get a hint, and only 2 hints rest on ≥ 2 methods. Game code in this build references very few plaintext strings.
  - **Agreement with names:** 16 named vtables have a hint, and 9 of those hints share a word with the name.
  - **File-device confirmation:** The file-device family gets independent support. Its methods reference the path prefixes `tcpip:`, `memory:`, `count:` and `growbuffer:`, and the `DStorage` vtable's methods reference the class name `fiDeviceDirectStorage`. That reference comes from `0x028C9460`, which starts right after the name leaf `0x028C9450`, and it is the only `fi*` class-name string in `.rdata`.
  - **Hypothesis:** The 81-slot family is RAGE's `fiDevice` hierarchy (`fiDeviceLocal`, `fiDeviceMemory`, `fiDeviceCount`, `fiDeviceGrowBuffer`, `fiDeviceTcpIp`, `fiDeviceDirectStorage`), with the device name at slot 62.
- **Installers (`vtables --ctors`):** An installer is a function (`.pdata` or leaf) that RIP-references a vtable start.
  - **Coverage:** 25,761 of 25,817 vtables have one. This follows almost by construction, since starts are defined by RIP references; the 56 without an installer are referenced from outside any function range. There are 43,515 installer functions in total.
  - **Installers per vtable:** 11,231 vtables have 1, 11,079 have 2, and 3,451 have ≥ 3. **Hypothesis:** The common 2 is a constructor plus a destructor, since MSVC destructors re-install the class's own vtable.
  - **Vtables per installer:** 35,896 installers touch 1 vtable, 5,171 touch 2, 1,056 touch 3, 384 touch 4, 178 touch 5, and 830 touch ≥ 6. The last group are probably registries or tables, and are ignored below (`--ctor-max 4`).
- **Co-installed pairs as inheritance evidence:** An installer that touches 2–4 vtables gives 7,188 vtable pairs.
  - **Agreement with shared slots:** 1,059 pairs (14.7%) are in the same shared-slot family, against 4 of 7,188 (0.1%) for seeded random pairs. That is about 150 times the control. Of the 2,181 pairs where both vtables are in a multi-vtable family, 1,059 agree.
  - **Agreement with names:** All 15 pairs where both vtables are named share an accessor index.
  - **Hypothesis:** A constructor installs its base vtable and then its own, after inlining, so co-installation is a second inheritance signal independent of shared slots. The non-agreeing pairs are either inheritance that shared slots miss (fully overriding classes, §4.10 above) or composition: a constructor that also constructs a member object. Co-installation is reported but not merged into the families, because of the composition risk.
- **Which co-installed pairs are related (`vtables --ctors --merge-ctors`):** The 7,188 distinct pairs are scored against shared-slot families. Only the 2,181 pairs whose two vtables are both in multi-vtable families can be scored, and 1,059 of those (48.6%) share a family.

| Feature | Value | Pairs | Same family (scored) |
| :--- | :--- | ---: | ---: |
| Installers of the pair | 1 | 5,627 | 858 / 1,686 (51%) |
| | ≥ 2 | 1,561 | 201 / 495 (41%) |
| Install order vs length | equal length | 3,996 | 874 / 1,293 (68%) |
| | first-installed longer | 2,007 | 117 / 607 (19%) |
| | first-installed shorter | 1,185 | 68 / 281 (24%) |
| `.rdata` distance | near (≤ 0x400) | 2,553 | 408 / 770 (53%) |
| | mid (≤ 0x4000) | 1,317 | 259 / 427 (61%) |
| | far | 3,318 | 392 / 984 (40%) |

  - **Base-then-derived is not the pattern:** A base-then-derived constructor would install a shorter vtable first. Pairs with different lengths, in either order, agree only 19–24% of the time.
  - **Equal length is the pattern:** Equal-length pairs agree 68% of the time. **Hypothesis:** Most functions that install two vtables are factories or `switch`-style creators that build one of several *sibling* classes, which share a base and a vtable length. They are not constructor chains.
  - **Merged buckets:** Four buckets reach ≥ 80% precision on ≥ 20 scored pairs, and all four are equal-length: `inst=1/equal/near` 299/352 (85%), `inst=1/equal/mid` 159/192 (83%), `inst>=2/equal/far` 50/59 (85%) and `inst>=2/equal/mid` 45/52 (87%). Merging their 2,287 pairs joins 1,343 pairs of different families.
  - **Result:** 2,308 families with ≥ 2 vtables, covering 12,558 vtables (up from 10,702), largest 194. There are still 0 accessor-index conflicts (0 of 38 families with a named member).
  - **Effect on named families:** AI behaviours go from 15 families to 14, particles stay at 9, and the web-API family stays at 3. 235 vtables now share a family with a named one.
  - **Caveat:** The buckets were chosen on the same pairs they are scored on. The accessor-index purity check is the independent test.
- **Base classes inside families (`vtables --hierarchy`).** There are two views, run over the 869 shared-slot families with ≥ 3 vtables.
  - **Prefix edges:** A → B when A is strictly shorter and ≥ 50% of A's slots are identical at the same index in B, meaning inherited and not overridden.
    - **Counts:** 32,197 edges. 51 families are *rooted*, meaning one vtable is a base of ≥ 80% of the others.
    - **Longest chain:** 1 (no edge) in 679 families, 2 in 125, 3 in 33, 4 in 10, 5 in 7, and ≥ 6 in 15.
    - **At 80%:** 14,064 edges and 22 rooted families.
    - **What this shows:** Most families are flat groups of equal-length siblings. This matches the co-install result above.
  - **Consensus medoid:** For each index, the consensus is the most common target among members. The *medoid* is the member that matches the consensus at the most slots. It is the base-class candidate, and it works for equal-length siblings too.
    - **Full matches:** 393 of 869 families contain a member equal to the consensus at every slot. **Hypothesis:** That member is a concrete base, or a derived class that overrides nothing.
    - **Overriding:** Across families, the median share of shared indices where members disagree (overridden virtuals) is 67%; the quartiles are 41% and 83%.

| Family (probe) | Members (slots) | Prefix root | Consensus medoid | Medoid label |
| :--- | :--- | :--- | :--- | :--- |
| `Event` (`0x0673CB10`) | 26 (28 × 6, 29 × 20) | `0x0673E5C0` (28 slots, base of 20), label `Event` | `0x0673D360` (29 slots, 97%) | `Event` |
| Web API (`0x0655D540`) | 7 (13 × 2, 14 × 5) | — | `0x0655D5B0` (14 slots, 93%) | **`Base`** |
| Data categories (`0x063DF0D0`) | 5 (15 × 5) | — | `0x063DF050` (15 slots, 80%) | **`_common`** |
| File devices (`0x062FC550`) | 13 (35 × 1, 81 × 10, 130 × 2) | `0x062FCAA0` (81 slots, base of 2) | `0x062FCF00` (81 slots, 85%) | `TcpIp` |
| Rule classes (`0x0639AD40`) | 28 (65–71 slots) | `0x0639BAE0` (65 slots, base of 8) | `0x0639B670` (66 slots, 98%) | — |

  - **The labels support the medoid:** Two families have a medoid whose own name accessor differs from the members' names. In both, the name says "base": the web-API medoid returns `Base`, and the data-category medoid returns `_common`, the name that all four members (`Gameplay`, `Transport`, `Vehicles`, `Weapons`) inherit at slot 8. In the `Event` family, the 28-slot prefix root is a base of all twenty 29-slot vtables and is itself named `Event`.
  - **Hypothesis:** The medoid is a usable base-class pointer for a family. Where the base is abstract (file devices: `TcpIp` is only 85% consensus), the medoid is just the most typical sibling.
- **Constructor string hints:** Strings referenced by installers (same filter as `--hints`, installers with ≤ 4 vtables) label 139 vtables. Only 1 of the 5 named vtables with a constructor hint agrees with its name, so these hints are weak. The most common are `UNNAMED_CHARACTER` (6), `QR_CODE_TXD`, `atMemoryPool`, `americas` and `rockstar_message` (4 each).
- **Hypothesis:** Shared-slot families are mostly correct where they link, but the purity test only covers the 39 families that hold a named vtable. Above cap 64, the largest family jumps to 837, which suggests that generic shared helpers start bridging unrelated hierarchies.

### 4.11 Startup code and runtime-built handler tables (`registrars`, `bounded`, `codechains`)
This section looks for where the engine registers handlers, such as script natives, commands and factories. It also maps the CRT startup lists that run that code.

**C++ dynamic initializers.**
- **The list:** `ptrrun 0x0678F688 --calls-to 0x055DCC0C` shows a 1,114-slot `.rdata` run of code pointers (728 leaves, 385 `.pdata` functions, 1 other code).
  - **Contents:** 1,113 distinct targets, 952 of 1,113 consecutive pairs ascending, and no RIP reference to its first slot or to anything inside.
  - **The iterator:** One function, `0x056A1D54`–`0x056A1EC5`, RIP-references both the qword *before* the run (`0x0678F680`) and the end (`0x06791958`). That is the `_initterm(__xc_a, __xc_z)` pattern: the null sentinels have no relocation, so they are not part of the DIR64 run.
  - **Hypothesis:** `0x0678F688` is `.CRT$XCU`, the per-translation-unit C++ dynamic initializers. The same iterator also bounds the 3-slot run `0x067919F0`, which is probably a second CRT list (`bounded`).
- **`atexit`:** `0x055DCC0C` (23 bytes) is called from 6,270 `E8` sites in 1,057 functions, plus 579 `E9` tail jumps. 720 of the 1,113 initializers call or tail-jump to it, against 1,558 callers in the whole image.
  - **Hypothesis:** `0x055DCC0C` is `atexit` (or `_onexit`). Initializers of globals with non-trivial destructors register the destructor there. This is why it tops the naive "one callee, many code addresses" ranking.
- **Bounded tables:** `bounded` scans all 65,718 DIR64 runs for tables whose start−8 and end are referenced by the same function. It finds 43. Apart from the two CRT lists, they are small `.data` arrays iterated by `0x05E9D2A0` (20,355 bytes) and `0x05EA23C0`. One false positive is a vtable whose neighbours happen to be referenced together: `0x066503A0`, 165 slots, which contains the folded stubs.

**No static native table.**
- **What a static table would look like:** A static `{u64 hash, handler}` array would put one relocated code pointer every `0x10` bytes, with the hash qwords unrelocated.
- **What `codechains` finds:** Only 255 lone code-pointer slots (1-slot runs) exist in the whole image. They form just 5 constant-stride chains of ≥ 8, the longest being 32 records (`0x066237B8`, stride `0x10`).
- **Conclusion:** No static native table exists in this file. This agrees with §2.3, where the five largest runs turned out to be vtables.

**Runtime-built handler tables.**
- **How they were found:** `registrars` ranks functions by the number of *distinct code addresses* they load with `lea`.
- **Counts:** 74 functions load ≥ 100, 8 load ≥ 500, and 1 loads ≥ 1,000.
- **Exclusive addresses:** Across the 74, 20,641 addresses are loaded, and 19,863 (96%) are *exclusive*: no other function loads them, nothing calls them with `E8`, and no DIR64 slot holds them. The control (functions loading < 100) has 68,400 loaded and 35,202 (51%) exclusive.
- **Who the loaders are:** 59 of the 74 are entries of the initializer table above. 7 make no `E8` call at all.

| Loader | Size | Code addresses (exclusive) | `E8` calls | Densest `.bss` block written | Initializer slot |
| :--- | ---: | ---: | ---: | :--- | :--- |
| `0x05E15980` | 47,898 | 1,619 (1,618) | 1 (to `0x055DCC0C`) | `0x09DBE8D8`–`0x09DC23F8`, 1,892 targets | 209 |
| `0x05F1C8E0` (leaf) | 31,840 | 977 (971) | 0 | `0x09E31308`–`0x09E321C8`, 452 targets | 221 |
| `0x05C287E0` | 29,929 | 897 (892) | 37 | `0x09AA1050`–`0x09AA1950`, 284 targets | 194 |
| `0x02AB3D70` | 46,353 | 864 (855) | 256 | `0x07BD29A0`–`0x07BD4830`, 963 targets | 63 |
| `0x05EE3850` (leaf) | 24,816 | 860 (857) | 0 | `0x08F00B30`–`0x08F01DD0`, 596 targets | 122 |
| `0x05F2C920` (leaf) | 18,272 | 482 (479) | 0 | `0x09FE7EE0`–`0x09FE9128`, 568 targets | 245 |

Block ends are exclusive. Initializer slots come from `callers <loader> --leaf-sources e8,ptr`. The leaf rows need `e8,ptr`: with `e8` only, those addresses resolve to a different, enclosing leaf.

- **What these functions do:** They store the addresses of hundreds of `.pdata` functions into dense `.bss` blocks, at 8-byte steps (`0x05E15980`: 3,441 of its 3,477 `.data`/`.bss` targets are 8 bytes apart). Each of those functions is referenced nowhere else.
- **Hypothesis:** These are the runtime registries. The script-native table is the most likely large one, alongside command, event and parser callback tables. The 19,863 exclusive handlers are more than a native count alone, so several registries are mixed in.
- **Possible next steps:** Separating them would need the hash immediates, which this tool deliberately does not decode, or a link from each `.bss` block to its lookup function. §4.12 tests the second route.

### 4.12 Readers of the handler blocks (`blockreaders`)
This section asks which code reads each dense block that the §4.11 loaders fill, and whether one of them is the script-native lookup table.

**Method.**
- **Loaders:** The same 74 functions as `registrars`: each `lea`s ≥ 100 distinct code addresses (`--leaf-sources e8,ptr`).
- **Blocks:** Each loader's `.data`/`.bss` RIP targets are split into dense runs (neighbours ≤ `0x10` apart). Runs with ≥ 64 targets are kept, and overlapping runs of different loaders are merged. A block ends 8 bytes after its last target (exclusive).
- **Readers:** Every RIP-relative operand that lands inside a block, whose owner (`.pdata` function or leaf) is neither a writer of that block nor an entry of the initializer list `0x0678F688`. These are the "non-initializer" users. `xref` on the block start is the special case `first_off = +0`.
- **Access kind:** Each operand is classed as `lea`, `store`, `load` or indirect call from the opcode byte before its ModRM. Only the kind names are counted; no instruction is printed.
- **Shared heads:** `.data`/`.bss` globals outside every block that ≥ 10 *startup* functions (loaders ∪ initializer-list entries) store to.
- **Control:** For each block, a window of the same size and 8-byte alignment at a random `.data`/`.bss` offset that overlaps no block. Its readers are counted like a block's: any owner that is not an initializer-list entry. A window has no writer, so a loader that touches it counts as a reader, which can only raise the control (20 rounds, seed 17). The largest block gets its own 1,000-window control.

**Totals.**
- **Blocks:** 224, covering 405,027 bytes, from 224 per-loader runs (no two loaders share a block).
- **Record shape:** In 210 of 224 blocks, the writer's stores split about evenly between offsets `+0` and `+8` (mod 16), each ≥ 10% of the writer's references. **Hypothesis:** The blocks are arrays of 16-byte, two-qword records rather than plain pointer arrays.
- **Readers:** 131 of 224 blocks have ≥ 1 reader; 1,936 distinct reader functions in total. Only 28 blocks have a reader of the block start.
- **Control:** Random same-size windows have ≥ 1 reader in 39–65 of 224 cases (mean 46.1 over 20 rounds), and the median window has 0 readers against 1 for the blocks. So blocks are read *more* often than the surrounding `.bss`, but most of their reads go to a few slots, not the start.
- **Static pointers:** 201 blocks have a DIR64 slot pointing into them (6,682 slots in `.data`, 34 in `.rdata`).
- **One shared head:** The writers of **221 of 224** blocks store to the same global, `0x0ABCE390`.
  - **Who uses it:** 203 startup functions store to it (59 of them loaders). It has 1,755 RIP references: 888 stores, 867 loads, no `lea`.
  - **Non-startup users:** Only two. `0x04065600` (207 B) loads it once and stores it once; it is called twice, both from `0x012D8800`, which has 6 callers. The leaf `0x05F36B00` (1,024 B) stores it once and has 1 caller (`0x0412E150`).
  - **Second head:** `0x0ABCE170` is stored to by 29 startup functions, including the writers of 7 blocks. It has no non-startup user.
- **Handlers:** The 74 loaders `lea` 20,241 distinct code addresses. `registrars`' 20,641 counts each loader separately, so addresses shared by two loaders are counted twice there. The median handler is 93 bytes and 20,148 make an `E8` call.
  - **One common callee:** 16,255 of the handlers call `0x00C884B0`, which has 19,178 call sites (one per calling function) in the whole image. The next most shared callees are `0x003AA8F0` (15,729 handlers) and `0x004284E0` (11,491).
  - **A shared global:** `0x00C884B0`, the head user `0x04065600` and its caller `0x012D8800` all RIP-reference the same `.bss` global `0x0ABCD240` (`xref`: 386 references from 264 functions).

**Largest blocks** (by size; `st+0`/`st+8`/`lea+0` are writer references by kind and offset mod 16; readers as function count / reference count / distinct slots).

| Block (end exclusive) | Bytes | Writer | Writer refs `st+0`/`st+8`/`lea+0` | Readers fns / refs / slots | Start readers | DIR64 in | Head | Top readers (refs) |
| :--- | ---: | :--- | :--- | :--- | ---: | ---: | :--- | :--- |
| `0x09DBE8D8`–`0x09DC23F8` | 15,136 | `0x05E15980` | 946 / 946 / 946 | 0 / 0 / 0 | 0 | 0 | `0x0ABCE390` | — |
| `0x0ABC72E0`–`0x0ABCAA20` | 14,144 | `0x05E9D2A0` | 857 / 882 / 1 | 3 / 26 / 25 | 0 | 15 | none | `0x05710C90` (23), `0x04D1E220` (2), `0x0274EA70` (1) |
| `0x098D2760`–`0x098D4650` | 7,920 | `0x01ED0060` | 492 / 495 / 194 | 22 / 62 / 4 | 0 | 225 | `0x0ABCE390`, `0x0ABCE170` | `0x00FB65A0` (11), `0x02779C30` (11), `0x0026A9E0` (2) |
| `0x07BD29A0`–`0x07BD4830` | 7,824 | `0x02AB3D70` | 480 / 482 / 26 | 13 / 29 / 7 | 0 | 141 | `0x0ABCE390` | `0x02B068A0` (5), `0x02ABF550` (4), `0x05CED0F0` (4) |
| `0x07C2BC38`–`0x07C2D9B0` | 7,544 | `0x01E2B0F0` | 472 / 471 / 450 | 1 / 7 / 1 | 0 | 21 | `0x0ABCE390` | `0x01894130` (7) |
| `0x07BD6148`–`0x07BD7924` | 6,108 | `0x02AB3D70` | 376 / 376 / 69 | 46 / 123 / 14 | 10 | 253 | `0x0ABCE390` | `0x02B30300` (14), `0x01D1EA70` (7), `0x00410080` (6) |

**Most-read blocks:**
- **`0x0AB7ED28`** (552 B, writer `0x05B6FDC0`, no head): 518 reader functions and 1,089 references, all on 3 slots. **Hypothesis:** A few heavily used globals that happen to sit inside the block, not a table lookup.
- **`0x07BC4FF8`** (472 B, writer `0x0298B0E0`, head `0x0ABCE390`): 108 functions, 372 references on 99 slots. Its start is read by `0x01E00D70` and `0x05963870`.
- **Full lists:** `blockreaders.csv` (one row per block) and `blockreaders_readers.csv` (one row per block × reader).

**The largest block, `0x09DBE8D8`.**
- **No reader:** `xref 0x09DBE8D8` finds 2 hits, both in its writer `0x05E15980`. All 2,838 RIP references into the block come from the writer, and no DIR64 slot points into it.
- **Shape:** The writer stores every one of the 946 records at `+0` and at `+8`, and takes each record's address once (`lea +0`). 946 × 16 = 15,136 bytes. It stores the head `0x0ABCE390` 3 times and loads it 2 times.
  - **Hypothesis:** Each record is a node of a singly linked list, holding a link and a handler (which field is which was not checked). The writer chains the nodes and publishes the chain through `0x0ABCE390`.
- **Handlers:** 1,619 loaded (median 93 B); 1,617 call `0x00C884B0`.

**Which block does the native lookup read?**
- **Not the largest block, as far as static references show.** It has no reader and no static pointer. Its only static path is the shared head `0x0ABCE390`, which the writers of 220 other blocks also use.
- **"No readers" is not evidence by itself.** 415 of 1,000 random 15,136-byte windows outside the blocks also have 0 readers (median 1). So the largest block is not unusually unread, and the direct-reader test cannot single it out.
- **One list, not 221 tables (Hypothesis):** The 221 linked blocks look like the node pools of a single registration list:
  - **The walker:** `0x04065600` is the only non-startup code that loads the head.
  - **The registrar:** Most handlers call `0x00C884B0`.
  - **The link between them:** Both, and the walker's caller `0x012D8800`, reference the same global `0x0ABCD240`.
  - **What that suggests:** A runtime pass (`0x012D8800` → `0x04065600`) walks the list and runs each node's handler, which registers itself with the object at `0x0ABCD240` through `0x00C884B0`.
  - **Consequence for natives:** If script natives are registered this way, the dispatch lookup reads the heap structure behind `0x0ABCD240`, not any `.bss` block. Then no block in this table is "the native table".
- **The three unlinked blocks** are `0x0ABC72E0` (writer `0x05E9D2A0`) and `0x0AB6C9E0` / `0x0AB7ED28` (writer `0x05B6FDC0`). They are read directly, by 3, 44 and 518 functions. Their handlers call different routines (`0x05E9D2A0`'s: `0x00EA9F40`, `0x05282AF0`, `0x01A1BBD0`).
- **Status:** The hypothesis "the native lookup reads the largest block" is **not supported**. Which registry holds the natives stays open (§6 Q4).

### 4.13 Camera `.data`/`.bss` global shortlist (`shared-globals`)
This section builds a static, addresses-only shortlist of `.data`/`.bss` RVAs referenced by the eight string-anchored camera functions from §4.1 and §4.6, as a **hint list for `state_scan_diff`** (`tools/state_scan_diff.py`). **Every candidate below is a Hypothesis:** until live memory snapshots (T036) confirm it.

**Method (`shared-globals <rva...>`).**
- **Seeds (8 functions):** `0x04A248B0` (world-limits), leaf `0x04A24A10` (at-origin), `0x0261AC20` (`focusPed`), `0x02650D40` (`Camera_Move`), `0x0262D810` (`CamFlg`/`PrevCamMode`), and `0x0324A230` / `0x0324A400` / `0x0324A580` (`CameraSetting`). Because `0x04A24A10` is a leaf, `--with-leaves` is enabled automatically (default `--leaf-sources e8`; `--leaf-sources e8,ptr` gives the same shared RVAs).
- **Direct vs one-hop:** Reported separately. For each seed, direct `.data`/`.bss` targets come from RIP-relative operands inside the seed itself; one-hop targets come from the seed plus its direct `E8` callers and direct `E8` callees. Any `.data`/`.bss` RVA reached by `≥ 2` seeds is listed with its section, the sharing seeds, the bridging one-hop functions (`via`), and the total number of functions (`img_fns`, `.pdata` + leaves) that reference it across the whole image.
- **Control:** 1,000 seeded random equal-size function sets (seed `17`) matching the seed mix (`7` `.pdata` + `1` leaf), expanded with the exact same one-hop `E8` rule.

**Per-seed `.data`/`.bss` coverage:**

| Seed RVA | End RVA | Kind | String anchor (§4.1) | Direct `.data`/`.bss` | `E8` callers | `E8` callees | 1-hop `.data`/`.bss` | Direct `.data`/`.bss` RVAs |
| :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| `0x04A248B0` | `0x04A24A02` | `pdata` | world-limits | 3 | 1 | 3 | 5 | `0x08012968`, `0x098C1380`, `0x098C1390` |
| `0x04A24A10` | `0x04A24A60` | `leaf` | at-origin (`e8,ptr`: `0x04A24A30`) | 0 | 1 | 0 | 3 | — |
| `0x0261AC20` | `0x0261ACCB` | `pdata` | `focusPed` | 0 | 1 | 7 | 16 | — |
| `0x02650D40` | `0x02651340` | `pdata` | `Camera_Move` | 4 | 2 | 39 | 42 | `0x09DF735C`, `0x0A943768`, `0x0A951450`, `0x0AB7F658` |
| `0x0262D810` | `0x0262DA6F` | `pdata` | `CamFlg` / `PrevCamMode` | 0 | 0 | 3 | 1 | — |
| `0x0324A230` | `0x0324A3FF` | `pdata` | `CameraSetting` | 0 | 1 | 1 | 1 | — |
| `0x0324A400` | `0x0324A57F` | `pdata` | `CameraSetting` | 0 | 1 | 1 | 1 | — |
| `0x0324A580` | `0x0324A849` | `pdata` | `CameraSetting` | 0 | 1 | 1 | 1 | — |

- **Direct sharing:** **0** of the **7** distinct direct `.data(bss)` RVAs are shared by `≥ 2` seeds (`6` of `8` seeds have `0` direct `.data`/`.bss` references).
- **One-hop shortlist (`≥ 2` of 8 seeds, out of 61 distinct 1-hop `.data`/`.bss` RVAs — all candidates Hypothesis):**

| RVA | Section | Seeds | Image-wide funcs | Via function(s) | Sharing seeds | Hint assessment (**Hypothesis:**) |
| :--- | :--- | ---: | ---: | :--- | :--- | :--- |
| `0x099FED18` | `.data(bss)` | 5 | 10 | `0x04FC2180` | `0x0261AC20`, `0x0262D810`, `0x0324A230`, `0x0324A400`, `0x0324A580` | **Hypothesis:** likely non-camera shared helper state. All 5 seeds reach it solely via leaf `0x04FC2180`, which has 647 direct `E8` callers image-wide across unrelated telemetry/serialization code. |
| `0x08012968` | `.data(bss)` | 2 | 2 | `0x04A248B0` | `0x04A248B0`, `0x04A24A10` | **Hypothesis:** narrow hint (2 image-wide functions), direct ref of `0x04A248B0`; shared only because `0x04A248B0` directly calls leaf `0x04A24A10`. |
| `0x098C1380` | `.data(bss)` | 2 | 9 | `0x04A248B0`, `0x052DBAB0` | `0x04A248B0`, `0x04A24A10` | **Hypothesis:** narrow hint (9 image-wide functions), paired `0x10` B below `0x098C1390`; shared via `0x04A248B0 → 0x04A24A10`. |
| `0x098C1390` | `.data(bss)` | 2 | 9 | `0x04A248B0`, `0x052DBAB0` | `0x04A248B0`, `0x04A24A10` | **Hypothesis:** paired with `0x098C1380` (same 9 functions); callee `0x052DBAB0` also refs `0x098C13A0`, and `Camera_Move` callee `0x00809010` refs `0x098C13B0` (`+0x20` B). Plausible `0x40`-byte world-limits / bounds block. |
| `0x0ABBEF40` | `.data(bss)` | 2 | 5,366 | `0x01B9DFB0`, `0x053FFBD0` | `0x0261AC20`, `0x02650D40` | **Hypothesis:** generic engine global (#5 most-referenced in §4.7; 5,408 with `e8,ptr`), not camera-specific. |
| `0x06E08B2C` | `.data(bss)` | 2 | 11,828 | `0x0261A710`, `0x052DBAB0` | `0x04A248B0`, `0x0261AC20` | **Hypothesis:** process-wide singleton (#1 most-referenced in §4.7), not camera-specific. |

**Random equal-size function-set control (1,000 trials, seed `17`):**

| Seed set | Expansion | Metric | Observed | Random mean | Median | p95 | Max | Random `≥ obs` | Percentile |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 camera seeds (`e8`) | direct | shared `≥ 2` | 0 | 0.08 | 0 | 1 | 3 | 1,000 / 1,000 (100.0%) | 0.0% |
| 8 camera seeds (`e8`) | 1-hop `E8` | shared `≥ 2` | 6 | 1.60 | 1 | 5 | 15 | 44 / 1,000 (4.4%) | 95.6% |
| 8 camera seeds (`e8`) | 1-hop `E8` | max seeds / RVA | 5 | 1.93 | 2 | 3 | 5 | 1 / 1,000 (0.1%) | 99.9% |
| 8 camera seeds (`e8,ptr`) | 1-hop `E8` | shared `≥ 2` | 6 | 1.46 | 1 | 5 | 15 | 40 / 1,000 (4.0%) | 96.0% |
| 8 camera seeds (`e8,ptr`) | 1-hop `E8` | max seeds / RVA | 5 | 1.83 | 2 | 3 | 5 | 2 / 1,000 (0.2%) | 99.8% |
| 5 independent seeds (`e8`) | direct | shared `≥ 2` | 0 | 0.04 | 0 | 0 | 3 | 1,000 / 1,000 (100.0%) | 0.0% |
| 5 independent seeds (`e8`) | 1-hop `E8` | shared `≥ 2` | 3 | 0.71 | 0 | 3 | 9 | 97 / 1,000 (9.7%) | 90.3% |
| 5 independent seeds (`e8`) | 1-hop `E8` | max seeds / RVA | 3 | 1.45 | 1 | 3 | 4 | 61 / 1,000 (6.1%) | 93.9% |

**Reading the control & implications for `state_scan_diff`:**
- **Seed coupling explains the 8-seed tail:** On the full 8 seeds, `6` one-hop shared RVAs sit at the `95.6th` percentile (`4.4%` by chance) and `max_seeds = 5` at the `99.9th` (`0.1%`). However, the 8 seeds are not independent: `0x04A248B0` directly calls `0x04A24A10` (creating the 3 shared world-limits RVAs), and `0x0324A230`/`0x0324A400`/`0x0324A580` are three sibling `CameraSetting` functions sharing the same caller (`0x03248BB0`) and callee (`0x04FC2180`).
- **5 independent seeds (`0x04A248B0`, `0x0261AC20`, `0x02650D40`, `0x0262D810`, `0x0324A230`):** Once coupled seeds are collapsed to one representative per group, one-hop sharing drops to **3** RVAs (`0x099FED18`, `0x0ABBEF40`, `0x06E08B2C`), which falls inside chance (`97/1,000 = 9.7%`, right on random `p95 = 3`). None of those three looks camera-specific.
- **Practical hint list for `state_scan_diff` (Hypothesis):**
  1. The narrowest static `.data(bss)` hints are the `0x098C1380` / `0x098C1390` pair (adjacent to `0x098C13A0` in `0x052DBAB0` and `0x098C13B0` in `Camera_Move` callee `0x00809010`), `0x08012968` (world-limits), plus the unshared direct `Camera_Move` globals (`0x09DF735C`, `0x0A951450`, `0x0A943768`, `0x0AB7F658`).
  2. Skip `0x06E08B2C` and `0x0ABBEF40` as camera candidates (ubiquitous engine globals), and treat `0x099FED18` as low-priority (reached only through the 647-caller leaf `0x04FC2180`).
  3. **Hypothesis:** The absence of any directly shared `.data`/`.bss` global across the camera seeds (`0/7` direct; `6/8` seeds have `0` direct `.data`/`.bss` refs) is consistent with live camera/director objects living on the heap (reached via pointers or `this` registers) rather than in a single static `.data`/`.bss` struct; `state_scan_diff` should therefore not rely on `.data`/`.bss` alone if T036 snapshots expose heap ranges.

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
python -B tools/exe_addrmap.py leaves
# -> leaf sources: e8 58,426/57,156 (97.8%) noise<=1,355; e9 17,718/15,691 (88.6%) 2,162 not_e8 6,327 only 5,707 refs 46,104;
#    ptr 45,453/45,446 (100.0%) 7, 44,196, 42,924, 367,731; rip 40,005/36,979 (92.4%) 3,228, 36,451, 34,997, 105,074;
#    e8 only_src 46,632, refs 618,535; union 142,432 (85,276 not E8-called)
# -> E9 bytes 512,610: 68,525 on a .pdata begin (control 49), 17,253 end their function; gaps 17,718, inside 199,906
# -> pointer-reached leaf slots 367,731 in 17,642 runs; .rdata 367,537; run with .pdata begin 360,559;
#    run start RIP-referenced 358,349; inside a vtable candidate 359,071
python -B tools/exe_addrmap.py leaves --leaf-sources e8,ptr --at 0x04A24A14 0x04AD39F3
# -> 101,352 ranges, median 16, 44,549 / 56,803; control 9; overestimated 0
# -> 0x04A24A14 in 0x04A24A10-0x04A24A30; 0x04AD39F3 in 0x04AD39F0-0x04AD3A00 (+0x3)
python -B tools/exe_addrmap.py leaves --leaf-sources all   # 142,432 ranges, median 16, 71,734 / 70,698; control 17
python -B tools/exe_addrmap.py refs 0x04AD39F3 --leaf-sources e8,ptr   # leaf 0x04AD39F0-0x04AD3A00 (16 bytes) -> 0x0677EDA2 ptxu_CameraEvolution
python -B tools/exe_addrmap.py callers 0x04AD39F0 --leaf-sources e8,ptr   # 0 E8, 0 E9, 1 ptr slot 0x066D1C28 = 0x066D16F8 idx 166
python -B tools/exe_addrmap.py xref 0x066D16F8   # 2 hits: 0x00108F90, 0x009862A0
python -B tools/exe_addrmap.py callers 0x04E6A3A0   # 1 E8, 857 E9 (0x021DEC24, 0x021E5A34, 0x021E6304 ...)
python -B tools/exe_addrmap.py callers 0x0259ED20   # 616 E8 from 67 functions, 701 E9
python -B tools/exe_addrmap.py xref --regex "^ptxu_" --with-leaves --leaf-sources e8,ptr --limit 0   # 27 targets, 54 hits, 29 funcs, 27 in a leaf
python -B tools/exe_addrmap.py vslots "^ptxu_"   # 27 strings, 29 owners (27 leaves), 27 in vtable, 5 candidates, stride 20; mod 20 5x19 6x5 19x3; table 4.9
python -B tools/exe_addrmap.py vslots "^ptxd_"   # 3 leaves in 0x066D16F8 idx 26/46/66, stride 20, mod 6x3
python -B tools/exe_addrmap.py vslots "^[A-Za-z_][A-Za-z0-9_:]{3,}$" --leaf-only --limit 200
# -> 12,578 strings, 1,875 owners (144 leaves), 161 leaf rows, 98 owners in a vtable; sizes 16x114 48x12 32x12 64x9;
#    90 16-byte one-string vtable leaves; family rows in 4.9 (0x064022F0, 0x063C8Fxx, 0x0639xxxx, index 62 backends)
python -B tools/exe_addrmap.py vtables --limit 0
# -> 14,993 merged candidates; 25,817 split vtables, 10,824 merged; median 9, >= 10 11,776, max 530; 1-slot 700, 2-slot 2,723; 2,476 tiny pieces
# -> 105 accessors, 96 in a slot; 117 labeled (11 multi); 12 name families / 107 vtables (table 4.10)
# -> 93,040 slot targets, 90,813 single-index, 9,611 links; 1,795 families / 10,702 vtables, largest 177; 0 of 39 conflicts; 227 reached
python -B tools/exe_addrmap.py vtables --cap 8 --limit 0     # 2,138 / 7,934, largest 57; 0 of 51; 172
python -B tools/exe_addrmap.py vtables --cap 64 --limit 0    # 1,593 / 12,339, largest 242; 0 of 39; 333
python -B tools/exe_addrmap.py vtables --cap 256 --limit 0   # 1,373 / 14,746, largest 837; 0 of 39; 512
python -B tools/exe_addrmap.py vtables --leaf-sources all --limit 0       # 107 accessors, 119 labeled
python -B tools/exe_addrmap.py vtables --leaf-sources e8 --limit 0        # 5 accessors, 0 labeled
python -B tools/exe_addrmap.py vtables --max-size 128 --limit 0           # 113 accessors, 118 labeled
python -B tools/exe_addrmap.py vtables --grep "^ptxu_" --limit 30         # 27 vtables, index 5x27, slots 20x27
python -B tools/exe_addrmap.py vtables --grep "^Event$" --limit 30        # 24 vtables, index 25x24 (leaf 0x04D413E0), slots 29x18 28x6
python -B tools/exe_addrmap.py vtables --grep "^(Count|Local|Memory|TcpIp|GrowBuffer|DStorage|RawStreamer)$"   # 7, index 62x7, 81x6 130x1
python -B tools/exe_addrmap.py vtables --grep "^(Gameplay|Transport|Vehicles|Weapons)$"   # 4, index 7, 15 slots; _common/ *info at 8/11
python -B tools/exe_addrmap.py vslots "^ptxu_" --split-vtables --limit 0  # 27 candidates, index 5x27
python -B tools/exe_addrmap.py vtables --hints --limit 0
# -> family-spread 110 (total labeled 227); hints 209 of 25,817, 16 named with a hint, 9 share a word, 2 backed by >= 2 methods
# -> vtables_split.csv hint column: 0x062FC550 DStorage | fiDeviceDirectStorage; 0x062FCF00 TcpIp | tcpip:; 0x062FDD70 Memory | memory:
python -B tools/exe_addrmap.py strings --grep "^fiDevice|^fiPackfile|^fiStream"   # 1 match: 0x067835D6 fiDeviceDirectStorage
python -B tools/exe_addrmap.py xref fiDeviceDirectStorage   # 1 hit 0x028C9503 in 0x028C9460-0x028C960C
python -B tools/exe_addrmap.py vtables --ctors --merge-ctors --limit 0
# -> 7,188 pairs, scored 2,181, same 1,059 (48.6%); feature table in 4.10; 4 buckets >= 80%
# -> merged 2,287 pairs (1,343 joins): 2,308 families, 12,558 vtables, largest 194; conflicts 0 of 38; AI 15 -> 14; 235 reached
python -B tools/exe_addrmap.py ptrrun 0x0650A6F0   # 2,231 slots; leaf 1,563 func 668; 938 distinct; 0x00004380 x653; period 10; 826 refs/430 fns; 223 starts
python -B tools/exe_addrmap.py ptrrun 0x063EBC60   # 2,095; 1,919/176; 189; 0x00004810 x1056; period 12; 184/184; 175
python -B tools/exe_addrmap.py ptrrun 0x062102F0   # 1,987; 1,456/531; 176; period -; 15/15; 15
python -B tools/exe_addrmap.py ptrrun 0x063721F0   # 1,963; 960/1,003; 331; period -; 100/87; 50
python -B tools/exe_addrmap.py ptrrun 0x065BDCB0   # 1,691; 965/726; 557; period 14; 323/306; 127
python -B tools/exe_addrmap.py callers 0x00004810 --leaf-sources e8,ptr --limit 0   # 16-byte leaf, 25 E8, 100,069 DIR64 slots
python -B tools/exe_addrmap.py callers 0x00004380 --leaf-sources e8,ptr --limit 0   # 66 E8, 54,468 slots
python -B tools/exe_addrmap.py callers 0x00004870 --leaf-sources e8,ptr --limit 0   # 2 E8, 20,687 slots
python -B tools/exe_addrmap.py refs 0x00004810 --leaf-sources e8,ptr   # 0 RIP refs, 0 calls (same for 0x00004380, 0x00004870)
python -B tools/exe_addrmap.py strtables --periods --limit 0
# -> owned: no period 140, single 91, p=1 39; unowned: no period 1,357, single 1,170, p=1 17; no period>=2 records
# -> 1,261 lone slots, 766 in 98 chains; head RIP 5, DIR64 64; strides 0xB0 x47, 0x18 x43, 0x10 x4, ...
# -> longest 0x0672DD38 +0x18 x76, 0x0672D258 x72, 0x06745368 x28; sample chains 0x06728128, 0x06729ED0, 0x0656BBA0
python -B tools/exe_addrmap.py vtables --hierarchy --hier-probe 0x0673CB10 0x062FC550 0x0639AD40 0x0655D540 0x063DF0D0 --limit 0
# -> 869 families >= 3; 32,197 edges; rooted 51; chain 1:679 2:125 3:33 4:10 5:7 >=6:15; named check 1/1
# -> consensus: 393 of 869 full match; overridden median 67% (41% / 83%); probe rows = table 4.10
python -B tools/exe_addrmap.py vtables --hierarchy --base-min 0.8 --limit 0   # 14,064 edges; rooted 22; chain 1:769 2:76 3:13 4:4 5:2 >=6:5
python -B tools/exe_addrmap.py ptrrun 0x0678F688 --calls-to 0x055DCC0C
# -> 1,114 slots (leaf 728, func 385, code 1); 1,113 distinct; 952/1,113 ascending; 0 refs to start/inside
# -> start-8 and end both referenced by 0x056A1D54-0x056A1EC5; 720 of 1,113 targets call/jump to 0x055DCC0C (1,558 callers)
python -B tools/exe_addrmap.py callers 0x055DCC0C --leaf-sources e8,ptr --limit 0   # 23 B; 6,270 E8 from 1,057 fns; 579 E9
python -B tools/exe_addrmap.py xref 0x0678F680   # 1 hit in 0x056A1D54 (same for 0x06791958)
python -B tools/exe_addrmap.py bounded   # 65,718 runs, 43 bounded; 0x0678F688 + 0x067919F0 (0x056A1D54); 0x066503A0 (vtable); .data 0x05E9D2A0 / 0x05EA23C0
python -B tools/exe_addrmap.py codechains   # 255 lone code slots; 5 chains (118 slots), longest 0x066237B8 stride 0x10 x32
python -B tools/exe_addrmap.py registrars --init-table --limit 25
# -> 283,324 functions with E8; score >= 50: 55, >= 200: 2, max 300; 15 routines, top 0x055DCC0C (19 registrars, 2,269 / 6,270 sites)
# -> loaders >= 100 code addresses 74, >= 500 8, >= 1000 1; 20,641 loaded, 19,863 exclusive (96%), 7 with no E8;
#    control < 100: 68,400 / 35,202 (51%); 59 of 74 in the initializer table; table 4.11 rows
python -B tools/exe_addrmap.py callers 0x05E15980   # ptr slot 0x0678FD10 = 0x0678F688 index 209 (0x05C287E0: index 194)
python -B tools/exe_addrmap.py callers 0x02AB3D70 --leaf-sources e8,ptr   # index 63 (0x05F1C8E0: 221, 0x05EE3850: 122, 0x05F2C920: 245)
python -B tools/exe_addrmap.py vtables --ctors --limit 0
# -> installers 25,761 of 25,817 (43,515 functions); per vtable 1:11,231 2:11,079 >=3:3,451
# -> per installer 1:35,896 2:5,171 3:1,056 4:384 5:178 >=6:830
# -> 7,188 co-installed pairs; same family 1,059 (14.7%); both multi 2,181; random control 4 (0.1%); named 15/15
# -> constructor hints 139; named 5, agree 1; top UNNAMED_CHARACTER x6, QR_CODE_TXD x4, atMemoryPool x4, americas x4, rockstar_message x4
python -B tools/exe_addrmap.py blockreaders   # ~10 s; writes blockreaders.csv, blockreaders_readers.csv, blockreaders_heads.csv
# -> 74 loaders; 1,113 init-list owners; 224 blocks from 224 per-loader blocks, 405,027 bytes
# -> 131 of 224 with >= 1 reader; 28 with a start reader; 1,936 reader functions; DIR64 into 201 (.data 6,682 / .rdata 34); head-linked 221
# -> 210 of 224 with writer stores split +0/+8; table 4.12 rows (largest 0x09DBE8D8: 2,838 writer refs, 0 readers, 0 DIR64, head store 3/load 2)
# -> control (20 rounds, seed 17): 39-65 of 224 windows read (mean 46.1), median 0 vs 1; largest-size windows with 0 readers 415 of 1,000
# -> handlers 20,241 distinct, median 93 B, 20,148 with E8; 0x00C884B0 called by 16,255 of them (19,178 sites image-wide)
# -> heads: 0x0ABCE390 203 linkers (59 loaders), 221 blocks, 1,755 refs = 888 store + 867 load; others 0x04065600, 0x05F36B00; 0x0ABCE170 29 / 7 / 0
python -B -c "import csv;r=list(csv.DictReader(open(r'D:\GTA6-work\exe_addrmap\blockreaders.csv')));print([(x['block_rva'],x['writers'],x['reader_funcs']) for x in r if not x['heads']])"
# -> [('0x0ABC72E0', '0x05E9D2A0', '3'), ('0x0AB6C9E0', '0x05B6FDC0', '44'), ('0x0AB7ED28', '0x05B6FDC0', '518')]
python -B tools/exe_addrmap.py xref 0x09DBE8D8   # 2 hits, both in 0x05E15980
python -B tools/exe_addrmap.py xref 0x0ABCD240   # 386 hits in 264 functions
python -B tools/exe_addrmap.py refs 0x04065600   # 0x0ABCD240 x2, 0x0ABCE390 x2, calls 0x04EC6720 / 0x04EC6670
python -B tools/exe_addrmap.py refs 0x012D8800   # 0x0ABCD240; calls 0x04065600 twice
python -B tools/exe_addrmap.py refs 0x00C884B0   # 0x0ABCD240
python -B tools/exe_addrmap.py callers 0x04065600 --leaf-sources e8,ptr   # 2 sites, both in 0x012D8800
python -B tools/exe_addrmap.py callers 0x012D8800 --leaf-sources e8,ptr   # 6 sites from 6 functions
python -B tools/exe_addrmap.py callers 0x05F36B00 --leaf-sources e8,ptr   # leaf; 1 site in 0x0412E150
python -B tools/exe_addrmap.py shared-globals 0x04A248B0 0x04A24A10 0x0261AC20 0x02650D40 0x0262D810 0x0324A230 0x0324A400 0x0324A580 --trials 1000 --seed 17
# -> 8 seeds (7 .pdata + 1 leaf); direct 7 distinct, 0 shared (control mean 0.08, p95 1, max 3);
#    1-hop 61 distinct, 6 shared (.data(bss)): 0x099FED18 (5, via 0x04FC2180), 0x08012968 (2), 0x098C1380 (2), 0x098C1390 (2), 0x0ABBEF40 (2, 5,366 fns), 0x06E08B2C (2, 11,828 fns)
#    control (1,000 sets, seed 17): 1-hop >=2 mean 1.60, median 1, p95 5, max 15 (>=6: 44/1000 = 4.4%, pctile 95.6%); max seeds/RVA >=5: 1/1000 (0.1%)
python -B tools/exe_addrmap.py shared-globals 0x04A248B0 0x04A24A10 0x0261AC20 0x02650D40 0x0262D810 0x0324A230 0x0324A400 0x0324A580 --leaf-sources e8,ptr --trials 1000 --seed 17
# -> same 6 shared RVAs (0x04A24A10 range 0x04A24A10-0x04A24A30; 0x0ABBEF40 img_fns 5,408); control mean 1.46, p95 5, max 15 (>=6: 40/1000 = 4.0%)
python -B tools/exe_addrmap.py shared-globals 0x04A248B0 0x0261AC20 0x02650D40 0x0262D810 0x0324A230 --with-leaves --trials 1000 --seed 17
# -> 5 independent seeds: direct 0 shared; 1-hop 3 shared (0x099FED18, 0x0ABBEF40, 0x06E08B2C); control mean 0.71, p95 3, max 9 (>=3: 97/1000 = 9.7%)
python -B tools/exe_addrmap.py refs 0x052DBAB0   # .data(bss) 0x06E08B2C, 0x098C1380, 0x098C1390, 0x098C13A0
python -B tools/exe_addrmap.py refs 0x00809010   # .data(bss) 0x098C13B0 (Camera_Move callee, +0x20 past 0x098C1390)
python -B tools/exe_addrmap.py callers 0x04FC2180 --with-leaves --limit 5   # leaf 0x04FC2180-0x04FC21D0; 1,330 E8 sites from 647 functions
python -B tools/exe_addrmap.py callers 0x0324A230   # 1 site in 0x03248BB0 (same caller for 0x0324A400 and 0x0324A580)
python -B -m unittest discover -s tests   # all offline tests incl. tests/test_exe_addrmap_shared_globals.py and test_help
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
2. **Most pointer tables have no static owner.** Of 2,814 string pointer tables, 270 have a RIP-relative reference to their run start. Splitting runs at slot-kind changes (§2.5) was measured and does not fix this: the best result is 274 tables owned by either view. Splitting at every change *lowers* the count to 152, because most string slots are fields of mixed records. Of the 2,544 unowned tables, 70 are reached through a second DIR64 pointer and 80 through a RIP reference to a later slot. **Hypothesis:** The remaining ~2,400 are reached through a register base plus offset (for example a record inside a larger `.rdata` struct), which an addresses-only scan cannot see.
   - **Stride check done (`strtables --periods`, §2.5):** No pointer-only `{str, code}` arrays exist. 766 lone string slots do form 98 constant-stride struct arrays, mostly Scaleform AS3 trait tables (`0x18`) and `0xB0` descriptors. 64 of those chains are reached through a DIR64 pointer.
   - **Still open:** The 495 lone slots outside chains, and the 1,357 unowned multi-slot runs with no period.
3. **Most functions are anonymous.** `-fno-rtti` and stripped PSO names leave about 14.9k COL-less vtable candidates. Their slot-0 functions could be grouped by the strings they reference to name class families. Every such name would be a **Hypothesis:**. `vtables` (§4.10) now splits the candidates into 25,817 vtables and labels 117 of them by name-accessor leaves. It also groups 10,702 of them into 1,795 shared-slot families. Most vtables still have no name. Next steps:
   - **Done:** Family spreading (227 labeled) and string hints (209 vtables, `--hints`) are in place. String hints are sparse, because this build references few plaintext strings.
   - **Constructors:** Tried, and weak (139 hints, `--ctors`). Co-installation is the stronger use of constructors: it is a second inheritance signal (14.7% agreement with shared-slot families, against a 0.1% control).
   - **Next:** Merge co-installed pairs into the families only where both vtables also have compatible lengths (derived ≥ base). Measure the result with the same accessor-index purity check.
   Every such label stays a **Hypothesis:**.
4. **The 2,231-slot pointer run: resolved.** It is not a script-native handler table. `ptrrun 0x0650A6F0` shows about 223 back-to-back vtables: 826 RIP references from 430 functions land inside the run, it has 223 split-vtable starts and a kind period of 10, and 653 of its slots hold the folded stub `0x00004380`. The next four largest runs look the same (§2.3). The script-native table is not a static array: `codechains` finds only 255 lone code slots image-wide. §4.11 finds runtime-built handler tables instead: 74 functions, mostly C++ initializers, store 19,863 exclusive handler addresses into dense `.bss` blocks. `blockreaders` (§4.12) then looked for the readers of each block. The largest block (`0x09DBE8D8`) has none: its nodes are reached only through the head `0x0ABCE390`, which the writers of 221 of 224 blocks share. So the "largest block is the native table" hypothesis is not supported, and a zero-reader block is not unusual (415 of 1,000 random same-size windows). **Hypothesis:** The 221 linked blocks are one deferred-registration list, walked by `0x04065600` (called from `0x012D8800`), whose handlers register through `0x00C884B0` into the object at `0x0ABCD240`. If natives are registered this way, the lookup reads that heap structure, not a block. **Next:** Follow the non-startup readers of `0x0ABCD240` (264 functions), and the indirect calls out of `0x04065600`. Separating natives from other registrations would still need the hash immediates.
5. **Indirect calls are not in the call graph.** Virtual and indirect calls (`FF /2`) do not appear in `callers`. For a virtual function, use `callers` to find its DIR64 vtable slot, then `xref` the vtable start to find the constructors that install it.
6. **Functions outside `.pdata`.** Resolved for both sample addresses.
   - **`0x04A24A14`:** It is in leaf `0x04A24A10`, which `0x04A248B0` calls.
   - **`0x04AD39F3`:** With `--leaf-sources e8,ptr` it is in the pointer-reached 16-byte leaf `0x04AD39F0` (`ptxu_CameraEvolution`, §4.1, §4.9). The `ptr` source has only 7 unaligned targets out of 45,453 (§2.8).
   - **Still open, leaf ends:** Ends are still an upper bound (**Hypothesis:**). Adding `ptr` starts removes all 1,872 known overestimates, but a leaf followed only by padding still runs to the gap end. Padding detection would mean reading `.text` bytes. That stays addresses-only only if nothing is printed, so it is left out.
   - **Still open, default source:** `e8,ptr` is not the default, so that the earlier counts stay reproducible. **Hypothesis:** It is the better default. Making it the default would change the §2.8 `e8` numbers, so that is a separate decision for the integrator.
7. **No address evidence for store↔extension links.** None of the 35 links is backed by an address relationship: no store's name function or caller references its extension string. The registry is probably consumed by index or by hash elsewhere, so confirming a link would need a different kind of evidence, such as pairing each RPF9 entry's extension with the store that loads it in a format doc. Until then, every row in §4.8 stays **Hypothesis:**.
8. **Tail jumps are only in `callers`.** `E9` jumps onto function starts are listed as `jmp` rows, but `callees` and `--with-leaves` count `E8` only. Only 17,253 of the 68,525 jump sites end their function. The rest are not verified as tail calls: they could be jumps into a function's first block from a cold fragment.
9. **Vtable boundaries.** Splitting at RIP-referenced slots (§2.3) fixes the merged-candidate offsets: the particle families now sit at index 5 in all 30 vtables. Two problems remain:
   - **Never-referenced starts:** A vtable whose start is never RIP-referenced stays merged into its neighbour. For example, `RawStreamer`'s 130-slot vtable `0x0631CDD0` holds its accessor at both 62 and 103.
   - **False splits:** Up to 2,476 short pieces may be false splits.
   - **Possible fix:** Constructors usually store the vtable through a register, so pairing each `lea` of a vtable with the function that does it (`xref`) could confirm the true starts.
10. **Co-installed pairs are siblings, not base/derived.** Install order vs length does not separate base from derived (19–24% agreement), but equal length does (68%). So co-installation gives sibling groups, not base→derived edges.
   - **Partly answered by `--hierarchy`:** Prefix edges root only 51 of 869 families, but the consensus medoid identifies a base candidate in every family, and it agrees with the `Base` / `_common` / `Event` names where those exist.
   - **Still open:** Abstract bases (pure-virtual slots) have no vtable of their own in the family, so their medoid is only the most typical sibling.
11. **Family grouping depends on `--cap`.** No conflicts were found at any cap, but the check only covers named families. The jump to an 837-vtable family at cap 256 is a sign of over-merging. A stronger check would require two shared slots per link, or compare slot-count compatibility (a derived class is never shorter than its base).
12. **Camera `.data`/`.bss` shortlist (§4.13) is unconfirmed statically.** Every RVA in the §4.13 hint list is a **Hypothesis:** until live T036 snapshots checked by `state_scan_diff` confirm whether `0x098C1380`–`0x098C13BF`, `0x08012968`, or any unshared `Camera_Move` global holds camera/world-limit state, or whether active camera state lives exclusively on the heap behind pointers.
