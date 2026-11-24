# GTA VI Executable Address Map (`game_scarlett_master.exe`)

Static address map of the Xbox Series X|S (Scarlett) executable: `.pdata` function ranges, `.rdata` string RVAs, MSVC RTTI vtables, RIP-relative cross-references, and the most-referenced `.data`/`.bss` globals.

> **Tool:** [`tools/exe_addrmap.py`](../tools/exe_addrmap.py) (`functions`, `strings`, `rtti`, `xref [--abs]`, `strtables`, `callers`, `callees`, `refs`, `globals`, `verify`, `index`). It reuses `Pe64Image` from [`tools/exe_inspect.py`](../tools/exe_inspect.py).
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

### 2.6 Direct-call graph
- **What counts as a call:** Every `E8` byte in `.text` whose `rel32` target (`site + 5 + rel32`) is *exactly* a `.pdata` function start.
- **Counts:** 788,339 of 1,680,834 `E8` bytes qualify. The control (`target + 5`) gives only 41 hits, so random bytes almost never pass this test.
- **Scope:** All 788,339 sites except one lie inside a `.pdata` function. Calls to leaf functions without `.pdata` entries, and indirect calls (`FF /2`, used for vtables), are not included.

### 2.7 Tail-merged strings
- **What it is:** The linker merges a string with any longer string that ends in the same characters. Code that wants `CamMode` points 4 bytes into `PrevCamMode` (`0x06783783 + 4 = 0x06783787`).
- **Size of the effect:** `verify` finds 7,060 distinct `.rdata` targets (RIP or absolute) holding a printable NUL-terminated C-string. Of these, 5,720 start a string run and 1,340 point inside a run or at a string shorter than 4 characters.
- **How the tool handles it:** `xref` and `refs` read the C-string at the exact target address, so suffix references are matched and labeled. These rows are tagged `string+`. Use `--starts-only` to turn this off.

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

All three accept any address inside a function. Results are addresses only.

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

- **Hypothesis:** `0x04A248B0` is the active-camera world-limits validation. The "at the origin" check sits immediately after it, at `0x04A24A14`, outside any `.pdata` range.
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

**Resource-extension registry (`0x0618D9A0`).**
- **Contents:** The table holds 27 resource-type suffixes, each repeated with three platform prefixes, in this order:
  - `z` (Scarlett): `zpmd zmap ztyp zldb znvs zscript zascript zsma iasf zlfc zasd zfbs zcps ztsl zmmd zfid zmsk zhdat znmd zsmm zascd zsmam zldbmt znmd zkit zcgc zcov`
  - `i`: `ipmd imap ityp …`
  - `#`: `#pmd #map #typ …`
- **Oddities:** `iasf` appears in all three rows, and `nmd` appears twice per row.
- **Use:** Table slot 0 holds a pointer to `0x01169110`, which in turn RIP-references the table.
- **Hypothesis:** `0x01169110` is the registry's static initialiser.
- **Hypothesis:** `i` is a second console platform, since GTA V and RDR 2 used `x`/`y` and `#` is the platform-neutral form.

**Bounds registry (`0x062FCD30`).** `zdatb zbdr zbdd zbft zvert` (plus `i…` and `#…` forms) follow the same pattern.

**Entity-type table (`0x062E7210`).** Its string `NOTHING` is used by `0x02228290`.
- **Hypothesis:** This is the `eEntityType` enum-to-name table.

### 4.6 Call-graph samples
Each chain step is an `E8` call taken from `callers` or `callees`.

| Chain | Command |
| :--- | :--- |
| `0x04A247E0` → (`0x04A2484C`) → `0x04A248B0` (world-limits check, §4.1) → callees `0x052DBAB0`, `0x0550F720` | `callers 0x04A248B0`; `callees 0x04A248B0` |
| `0x05C57F90` → (`0x05C57F94`) → `0x01E77C40` (references all 48 `aud*Sound` class names) | `callers 0x01E77C40`; `xref --regex "^aud[A-Z][A-Za-z]+Sound$"` |
| `0x05BA6960` → (`0x05BA6964`) → `0x05BA6990` (`FacialIdentityStore`, §4.4) | `callers 0x05BA6990` |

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
2. **Pointer tables are covered by `--abs`, but the table owner can be missed.** Of 2,814 string pointer tables, only 270 have a RIP-relative reference to their run start. The other tables are either merged with a neighbouring run (so the computed start is not the real one), indexed from a mid-table base, or reached through a second pointer. A table-boundary heuristic, such as splitting runs where the target section changes, would raise that number.
3. **Most functions are anonymous.** `-fno-rtti` and stripped PSO names leave about 14.9k COL-less vtable candidates. Their slot-0 functions could be grouped by the strings they reference to name class families. Every such name would be a **Hypothesis:**.
4. **The 2,231-slot pointer run is unidentified.** **Hypothesis:** It is a script-native handler table. Confirming that requires the native hash table, which is not in `.rdata` as plaintext.
5. **Indirect calls are not in the call graph.** Virtual and indirect calls (`FF /2`) do not appear in `callers`. For a virtual function, use `callers` to find its DIR64 vtable slot, then `xref` the vtable start to find the constructors that install it.
6. **Functions outside `.pdata`.** For example, the hits at `0x04A24A14` and `0x04AD39F3` fall outside any `.pdata` range. These are leaf functions or cold-split blocks (`.text` tail fragments) with no unwind entry. Finding their start addresses would need a call-target scan.
