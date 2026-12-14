# Xbox Package Metadata: Game-Config Hive, `gameos.xvd`, `Catalog000.bin`, Bundled DLLs

> **Tool:** [`tools/platform_meta.py`](../tools/platform_meta.py) (`regf`, `xvd`, `pe`, `strings`, `bink`, `layout`)
> **Scope:** read-only header and metadata parsing of the GDK package files in the game root: `microsoft_gameconfig.bin`, `gameos.xvd`, `Catalog000.bin`, the bundled DLLs, and the chunk layout XML. No code is disassembled; for `gameos.xvd` the signature and key-material fields are reported only as "non-zero", never printed. The main executable is covered in [executable_scarlett.md](executable_scarlett.md), the `MicrosoftGame.Config` / `appxmanifest.xml` basics in [world_and_mounts.md](world_and_mounts.md).

## Overview

| File | Format | Summary |
| :--- | :--- | :--- |
| `microsoft_gameconfig.bin` | Windows registry hive (`regf` v1.3, 8,192 B) | A compiled copy of `MicrosoftGame.Config` (V1) |
| `gameos.xvd` | Xbox Virtual Disk, format v3 (348,069,888 B) | GameOS image; `PackageVersion` 10.0.26100.7901 (V2) |
| `Catalog000.bin` | PE32+ with Subsystem 17 (815,104 B) | One unnamed high-entropy section, no entry point (V3) |
| 16 bundled DLLs | PE32+ | Versions, `.xbld` GDK editions, signatures (V3) |
| `layout_*_xs.xml` | GDK chunk layout | 25 chunks; chunk `3009` has `Marker="Launch"` (V5) |

---

## Layout

### `microsoft_gameconfig.bin` (`regf`)

Header: sequence numbers 4/4, version 1.3, type 0, format 1, root cell `0x20`, hive-bins length `0x1000`. The embedded file name is `Local\Temp\2\MKPE100.tmp\gc.bin`; last written `2026-11-14T16:44:19Z`.

Root key `{01fb2601-56ee-eb12-c6de-5bcb95a5bc32}`:

| Key / value | Type | Value |
| :--- | :--- | :--- |
| `GameConfigRegRWVersion` | DWORD | 1 |
| `configVersion` | DWORD | 1 |
| `Name` | SZ | `RockstarGamesInc.28872443D20A7` |
| `Version` | SZ | `1.0.2.1` |
| `StoreId` | SZ | `9NL3WWNZLZZN` |
| `Languages` | SZ | 39 language tags, `en-US;en-GB;…;es-CO;` |
| `MSAAppId` | QWORD | `0x4060F900` |
| `TitleId` | DWORD | `0x7952987A` |
| `AdvancedUserModel` | DWORD | 1 |
| `Executable\00000000` | key | `Name game_scarlett_master.exe`, `TargetDeviceFamily Scarlett`, `Id GTAO`, `IsDevOnly 0`, `OverrideDisplayName` |
| `PersistentLocalStorage` | key | `SizeMB 2048` |
| `ShellVisuals` | key | display names, the 5 `xbs_*.png` names, `ForegroundText light`, `BackgroundColor #000000` |
| `VirtualMachine` | key | `XboxAnacondaTitleMemory Advanced`, `XboxLockhartTitleMemory Advanced`, `SMTEnabled 1` |
| `ExtendedAttribute`, `Protocol` | key | empty |

The `Publisher` value is a certificate subject (`CN=…`) and is not reproduced here.

### `gameos.xvd` header

The first `0x200` bytes are a signature and are not printed. All offsets below are absolute.

| Offset | Field | Value |
| :--- | :--- | :--- |
| `+0x200` | magic | `msft-xvd` |
| `+0x208` | VolumeFlags | `0x1` (bit 0 read-only = 1; bit 1 "encryption disabled" = 0) |
| `+0x20C` | FormatVersion | 3 |
| `+0x210` | FileTimeCreated | `2026-09-08T23:36:39Z` |
| `+0x218` | DriveSize | `0x20000000` (512 MiB) |
| `+0x220` | VDUID | `a31ea8e8-2999-4f3a-8f22-658edd493b6b` |
| `+0x230` | UDUID | zero |
| `+0x240` | TopHashBlockHash | non-zero |
| `+0x260` | OriginalXvcDataHash | zero |
| `+0x280` | Type / ContentType | 1 / 3 |
| `+0x288` | EmbeddedXvdLength | 0 |
| `+0x28C` | UserDataLength | `0x1F93000` |
| `+0x290` | XvcDataLength | 0 |
| `+0x294` | DynamicHeaderLength | `0xCCC` |
| `+0x298` | BlockSize | `0xAA000` |
| `+0x30C` | PECatalogHash | non-zero |
| `+0x34C` | KeyMaterial | non-zero (**not printed**) |
| `+0x3AC` | PDUID | `1fdf8db7-872d-4a4e-bf8b-9b507a3f322e` |
| `+0x3BC` | PackageVersion | raw `0x800A000065F41EDD` → `10.0.26100.7901` (top bit set) |
| `+0x3C4` | PECatalogCaps | 16 × u16 |
| `+0x3E4` | PECatalogs | 4 non-zero slots |

Body entropy: 7.9969 (middle 64 KiB) and 7.9972 (last 64 KiB) bits/byte.

### `Catalog000.bin`

PE32+ (machine `0x8664`), Subsystem **17**, `ImageBase 0`, entry point 0, timestamp 0, no data directories, 1 unnamed section (`raw 0xC6000`, entropy 7.992). SHA-256 `4afbdbe22aad2bc338a5ba1ffe83cccb96e072eb4e92f6a5dd90b49b2e227c59`.

### Bundled DLLs

| DLL | Size (B) | VS_FIXEDFILEINFO | `.xbld` edition | Authenticode | Notes |
| :--- | ---: | :--- | :--- | :-: | :--- |
| `Bink2Scarlett.dll` | 255,488 | — | June 2022 GXDK Update 4 | no | built 2023-02-08; 74 exports |
| `XCurl.dll` | 199,152 | 2604.5.0.0 | April 2026 GRDK Update 5 | yes | not named in the exe's strings |
| `XboxBvhBuilder.dll` | 884,224 | — | April 2025 GXDK Update 5 | no | built 2026-03-27; 12 exports (the exe imports 7) |
| `amd_fidelityfx_loader_xbox.dll` | 13,312 | 1.0.2.0 | — | no | names `amd_fidelityfx_upscaler_xbox.dll` and the string `framegeneration` |
| `amd_fidelityfx_upscaler_xbox.dll` | 786,432 | 3.1.5.0 | October 2026 GXDK | no | export-directory name `amd_fidelityfx_upscaler_xbox_fsr4_full_720p1080p_input_sanitize_scarlett_opt2.dll`; strings `FSR4` (×41), `fsr4` (×31), `4.1.1`, `FSR4-i8` |
| `libHttpClient.GDK.dll` | 975,856 | 2.0.2608.31002 | October 2025 GRDK | yes | `2.3.4` occurs only as a UTF-16 string in `.rsrc` |
| `concrt140`, `msvcp140`, `msvcp140_1`, `msvcp140_2`, `msvcp140_atomic_wait`, `msvcp140_codecvt_ids`, `vccorlib140`, `vcomp140`, `vcruntime140`, `vcruntime140_1` | — | 14.29.30157.0 | — | yes | Microsoft runtime |

Only the Microsoft-built DLLs (`XCurl`, `libHttpClient.GDK`, the MSVC runtime) carry an Authenticode directory. SHA-256 values are printed by V3.

`Bink2Scarlett.dll` contains the 4CCs `BIKf` ×2, `BIKg` ×2, `BIKh` ×2, `BIKi` ×4, `BIKk` ×3, `KB2f` ×3, `KB2g` ×3, `KB2h` ×3, `KB2i` ×4, `KB2j` ×4, `KB2k` ×4, `KB2l` ×1, `KB2m` ×4, `KB2n` ×4 (V4). `KB2n` is the revision used by the game's movies.

### Chunk layout marker

In `layout_3202719e-b4b4-421c-9f8f-70d1c4a7d60b_xs.xml`, chunk `3009` is the only chunk with an extra attribute, `Marker="Launch"`. Its single file `Update.alignmentchunk` is 1 byte, `0x30` (V5).

---

## Field semantics

- **Game-config hive:** its values repeat `MicrosoftGame.Config` (`TitleId`, `StoreId`, `Version`, executable, storage size, memory modes, `SMTEnabled`, shell visuals). The embedded name `MKPE100.tmp\gc.bin` suggests it is written by the packaging tool. **Hypothesis:** the root-key GUID is a per-title or per-package identifier.
- **`gameos.xvd`:** read-only (`VolumeFlags` bit 0) and **Hypothesis:** encrypted, because the "encryption disabled" bit is clear and the body entropy is ~8 bits/byte. `PackageVersion` `10.0.26100.7901` equals the product build of the April 2026 GRDK/GXDK Update 5 stamp in the exe's `.xbld` ([executable_scarlett.md](executable_scarlett.md)). **Hypothesis:** `ContentType 3` marks a GameOS/system image.
- **`Catalog000.bin`:** **Hypothesis:** Subsystem 17 is the Xbox code-catalog subsystem; the single section is opaque.
- **Upscaler:** the upscaler DLL's file version (3.1.5.0) does not say FSR 4, but its internal name and strings do. **Hypothesis:** the game uses AMD FSR 4 (INT8 model, `FSR4-i8`) for upscaling. The loader names a frame-generation component that is not in the package.
- **`Marker="Launch"`:** **Hypothesis:** the GDK launch marker; with the marker on the last chunk, the whole package must be installed before the title can start.

---

## Verification

All commands are read-only and default to `D:\Games\GTA6`.

**V1. Hive:**
```
python -B tools/platform_meta.py regf
```
Output summary: `microsoft_gameconfig.bin: 8,192 bytes; regf seq=4/4 version=1.3 type=0 format=1 root_cell=0x20 hbins_len=0x1000`; `embedded file name: Local\Temp\2\MKPE100.tmp\gc.bin`; `last written: 2026-11-14T16:44:19.474436Z`; then the key tree in the table above.

**V2. XVD header:**
```
python -B tools/platform_meta.py xvd
```
Output summary: `gameos.xvd: 348,069,888 bytes; +0x200 magic=b'msft-xvd' (+0x000..+0x1FF signature not printed)`; `VolumeFlags=0x1`, `FormatVersion=3`, `DriveSize=0x20000000 (512 MiB)`, `KeyMaterial non-zero=True (value not printed)`, `PackageVersion raw=0x800A000065F41EDD -> 10.0.26100.7901 (top bit 1)`; `body entropy: middle 64 KiB 7.9969, last 64 KiB 7.9972`.

**V3. PE metadata of the exe, the DLLs and `Catalog000.bin`:**
```
python -B tools/platform_meta.py pe --no-sections
```
Output summary: one `== <file>: <size> bytes sha256=<hex>` block per file with `Authenticode (Security dir): present|none`, `LoadConfig ... GuardFlags=...`, `export DLL name: ...`, `VS_FIXEDFILEINFO: file ... / product ...` and the `.xbld` stamps, matching the DLL table. `Catalog000.bin: 815,104 bytes ... subsystem=17 ... size_of_image=0xC7000 data_dirs=0`.

**V4. Strings and Bink revisions:**
```
python -B tools/platform_meta.py strings amd_fidelityfx_upscaler_xbox.dll -- FSR4 4.1.1 FSR4-i8 fsr4
python -B tools/platform_meta.py strings amd_fidelityfx_loader_xbox.dll -- framegeneration amd_fidelityfx_upscaler_xbox.dll
python -B tools/platform_meta.py strings libHttpClient.GDK.dll -- 2.3.4 2.0.2608
python -B tools/platform_meta.py bink
```
Output summary: `41x A .rdata RVA 0x00047FEB 'FSR4'`, `1x A .rdata RVA 0x000483D0 '4.1.1'`, `1x A .rdata RVA 0x000483D8 'FSR4-i8'`, `31x A .rdata RVA 0x0004E7D3 'fsr4'`; `1x A .rdata RVA 0x00003227 'framegeneration'`, `1x A .rdata RVA 0x000031F0 'amd_fidelityfx_upscaler_xbox.dll'`; `1x U .rsrc RVA 0x000F2434 '2.3.4'`, `MISSING '2.0.2608'` (the file version is binary, in `VS_FIXEDFILEINFO`); `BIKf 2, BIKg 2, ..., KB2m 4, KB2n 4`.

**V5. Layout marker:**
```
python -B tools/platform_meta.py layout
```
Output summary: `layout_3202719e-b4b4-421c-9f8f-70d1c4a7d60b_xs.xml: 25 chunks; chunks with a Marker attribute: [('3009', 'Marker="Launch"')]`; `Update.alignmentchunk: 1 byte(s): 30`.

**Offline tests:** `python -B -m unittest tests.test_t067_tools` (`VS_FIXEDFILEINFO` parsing, Bink 4CC counts).

---

## Open questions

- What the 4 `PECatalogs` slots and `PECatalogCaps` values of `gameos.xvd` refer to, and how they relate to `Catalog000.bin`.
- Whether the frame-generation DLL the loader names is meant to ship in a later update.
- What the hive's root-key GUID identifies (the package has no XVC header to compare it with).
