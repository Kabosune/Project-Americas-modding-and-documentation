# PS5 Package (`D:\Games\GTA6PS5`): Layout, Inventory & Xbox Comparison

> **Tool:** [`tools/ps5_pkg_inspect.py`](../tools/ps5_pkg_inspect.py) (`header`, `zip`, `inventory`, `param`, `rpf9-frag`, `entropy`)
> **Scope:** read-only plaintext metadata of the PS5 package: the `\x7FFIH` header, the trailing stored ZIP with `pfsimage.xml`, the `\x7FCNT` container's `param.json`, and literal `9FPR` fragments in sampled windows. Nothing is decrypted or decompressed. Digest, seed and key-related fields are reported only as "non-zero" and never printed. The Xbox side is documented in [rpf9.md](rpf9.md) and [ttpf_rds5_etpf.md](ttpf_rds5_etpf.md).

## Overview

The PS5 dump is **one file**, `Grand Theft Auto VI PPSA38500 v01.002.001.pkg` (216,513,692,961 B, magic `\x7FFIH`). It is not an extracted tree: every game file sits inside a nested PFS image whose data is compressed in the package. Its plaintext metadata describes the inner file tree in full, so the PS5 build can be compared file by file with the Xbox Series build.

| | PS5 (`D:\Games\GTA6PS5`) | Xbox Series (`D:\Games\GTA6`) |
| :--- | :--- | :--- |
| Container | 1 × `.pkg` (`\x7FFIH`) | Extracted GDK tree |
| Title / version | `PPSA38500`, `contentVersion 01.002.001` | `TitleId 7952987A`, `1.0.2.1` |
| Build stamp | `pubtools.creationDate 2026-11-14 03:57:48` | PE timestamp 2026-11-13T21:40:36Z |
| Inner files | 186 files, 580,565,178,756 B (540.69 GiB) | 22 RPF9 (150.23 GiB) + 57 `.ttpf` (57.94 GiB) + exe/DLLs |
| RPF archives | 40 files (`X.rpf` + `X_concat.rpf`), 377.40 GiB | 22 files, 150.23 GiB |

Main differences (V3, V5):
1. Most archives are split into `X.rpf` + `X_concat.rpf`.
2. Three PS5-only packs: `core_bvh8`, `shared_minigame000_bvh8`, `story000_bvh8`. `core_restofworld001` is Xbox-only.
3. The RPF9 headers keep the magic `9FPR` and the `key_id` values, but `const_a` is `0x00047000` (Xbox `0x00047A00`), `version_flags` is `0x0007xxxx` (Xbox `0x0009xxxx`), and the first 4 encrypted TOC bytes are `4a4c73bd` (Xbox `5f08daab`).

---

## Layout

### 1. Package map

| File offset | Size | Region |
| :--- | ---: | :--- |
| `0x0` | `0x10000` | `\x7FFIH` header (V1) |
| `0x10000` | `0x324B870000` (216,015,503,360) | Outer PFS image (`pfs-image offset=65536`, `signed=true`, `encrypted=true`). Its files: `inode_flat_path_table` (3,792 B), `uroot/pfs_image.dat` (580,572,872,704 B: the nested image), `uroot/naps_pkg_layout.dat` (50,380,176 B) (V3) |
| `0x324B880000` | — | `\x7FCNT` container; `param.json` at container `+0x3D40` (4,997 B) in plaintext (V4) |
| `0x32544A0000` | 351,192,353 | Trailing **stored ZIP** (8 members, method 0). It starts exactly at `package-size` (216,162,500,608) from `pfsimage.xml` (V2) |

Trailing ZIP members (V2):

| Member | Size (B) |
| :--- | ---: |
| `common/etc/naps_meta_18.dat` | 337,960,848 |
| `common/etc/naps_meta_300.dat`, `_301`, `_302`, `_308` | 48 each |
| `common/etc/pfsimage.xml` | 36,273 |
| `common/etc/playgo-chunk.dat` | 400 |
| `config/EP1004-PPSA38500_00-GRANDTHEFTAUTO00/playgo-chunk.crc` | 13,193,512 |

`pfsimage.xml` config values (V3): `content-id EP1004-PPSA38500_00-GRANDTHEFTAUTO00`, `required-system-version 12.000.000.00000000`, `drm-type PS5`, `content-type PS5GD`, `package-size 216162500608`, `version-date 0x20240508`, `contentVersion 01.002.001`, `masterVersion 01.00`, `chunkinfo sdk=0x00850000` with 1 chunk and 1 scenario. The nested image is PFS v2 with 238 inodes.

### 2. `\x7FFIH` header

Little-endian. "Matches" = the value equals the named `pfsimage.xml` attribute; the tool lists every attribute with that value, so a match can be a coincidence for small numbers (V1).

| Offset | Size | Value | Matches / note |
| :--- | ---: | :--- | :--- |
| `+0x00` | 4 | `7F 46 49 48` | magic |
| `+0x04` | 4 | `0x00030001` | — |
| `+0x08` | 4 | `1` | e.g. `chunks@num`, `default@initials` |
| `+0x10` | 8 | `0x10000` | `image-size@block-size`, `fixed-info-size` |
| `+0x18` | 8 | `0x324B870000` | `pfs-image-size` (outer image) |
| `+0x20` | 8 | `0x32446F0000` | — |
| `+0x28` | 8 | `0x10000` | block size |
| `+0x30`, `+0x70`, `+0xD0` | 32 each | one digest value repeated 3 times | not printed |
| `+0x50` | 4 | `0x00872CA0` | `inode@index` |
| `+0x58` | 8 | `0x324B880000` | `container-offset` |
| `+0x60` | 4 | `0x10000` | block size |
| `+0x6C` | 4 | `0x8000` | — |
| `+0x90` | 4 | `0x0032416D` | `file@index` |
| `+0x94`, `+0x98` | 4 + 4 | `233`, `233` | `file@inode` |
| `+0x9C` | 4 | `0x01002001` | — |
| `+0xA0` | 8 | `0x872CD70000` | `file@size` of `uroot/pfs_image.dat` |
| `+0xA8` | 4 | `0x0300BD90` | `file@size` of `uroot/naps_pkg_layout.dat` |
| `+0xB0` | 32 | another digest | not printed |
| `+0xF0`, `+0xF8` | 4 + 4 | `0x65`, `2` | — |

### 3. `param.json` (selected keys, V4)

`titleId PPSA38500`, `contentId EP1004-PPSA38500_00-GRANDTHEFTAUTO00`, `contentVersion 01.002.001`, `masterVersion 01.00`, `originContentVersion 01.000.000`, `targetContentVersion 01.002.000`, `applicationDrmType standard`, `kernel.appSizeInGib 320`, `requiredSystemSoftwareVersion` and `sdkVersion` both `0x1200000000000000`, `pubtools.creationDate 2026-11-14 03:57:48`, `pubtools.toolVersion 3.47`, `psml.mfsrVersion 13.60`.

### 4. Inner file tree (`uroot/`)

186 files, 580,565,178,756 B (V3):

| Kind | Files | Bytes | GiB |
| :--- | ---: | ---: | ---: |
| `*_concat.rpf` | 19 | 391,060,173,312 | 364.20 |
| `.ttpf` | 56 | 175,104,208,896 | 163.08 |
| `.rpf` (base) | 21 | 14,166,994,096 | 13.19 |
| `.bin` (`eboot.bin`) | 1 | 195,555,354 | 0.18 |
| `sce_sys/*` | 85 | 28,412,616 | 0.03 |
| `.prx` | 2 | 9,813,937 | 0.01 |
| `.index` (`ampr_emu.index`) | 1 | 20,544 | 0.00 |
| `.alignmentchunk` | 1 | 1 | 0.00 |

### 5. RPF archives, PS5 vs Xbox

"PS5 sum" = `X.rpf` + `X_concat.rpf` (V3).

| Archive | PS5 `.rpf` | PS5 `_concat.rpf` | PS5 sum | Xbox | PS5/Xbox |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `anim.rpf` | 20,223,936 | 15,722,066,816 | 15,742,290,752 | 4,407,626,384 | 3.57 |
| `appdata0.rpf` | 7,232 | — | 7,232 | 8,880 | 0.81 |
| `audio.rpf` | — | 29,292,182,640 | 29,292,182,640 | 28,543,454,672 | 1.03 |
| `common.rpf` | 58,591,712 | — | 58,591,712 | 6,642,192 | 8.82 |
| `data.rpf` | 121,714,736 | 1,552,799,360 | 1,674,514,096 | 481,544,304 | 3.48 |
| `levels.rpf` | 16,172,928 | 202,542,676,032 | 202,558,848,960 | 76,155,065,056 | 2.66 |
| `movies.rpf` | 8,894,761,680 | — | 8,894,761,680 | 8,832,481,776 | 1.01 |
| `navmeshes.rpf` | 524,368 | 26,580,430,896 | 26,580,955,264 | 6,707,512,496 | 3.96 |
| `packs.rpf` | 60,898,224 | 12,240,394,064 | 12,301,292,288 | 4,798,213,264 | 2.56 |
| `script.rpf` | — | 7,858,928 | 7,858,928 | 4,358,960 | 1.80 |
| `shaders.rpf` | 246,563,760 | — | 246,563,760 | 411,695,600 | 0.60 |
| `textures.rpf` | 1,490,352 | 501,529,392 | 503,019,744 | 192,585,024 | 2.61 |
| `pack/core_bvh4/core_bvh4.rpf` | 944,944 | 34,452,043,904 | 34,452,988,848 | 8,297,921,520 | 4.15 |
| `pack/core_bvh8/core_bvh8.rpf` | 944,944 | 35,630,256,848 | 35,631,201,792 | — | — |
| `pack/core_licenses/core_licenses_data.rpf` | 2,832 | 393,216 | 396,048 | 13,536 | 29.26 |
| `pack/core_restofworld/core_restofworld.rpf` | 1,243,135,008 | 141,595,984 | 1,384,730,992 | 1,295,760,752 | 1.07 |
| `pack/core_restofworld001/core_restofworld001.rpf` | — | — | — | 791,984 | — |
| `pack/shared_minigame000/shared_minigame000.rpf` | 60,784 | 1,477,479,184 | 1,477,539,968 | 810,581,008 | 1.82 |
| `pack/shared_minigame000_bvh4/…_bvh4.rpf` | 6,208 | 202,046,960 | 202,053,168 | 61,987,040 | 3.26 |
| `pack/shared_minigame000_bvh8/…_bvh8.rpf` | 6,208 | 202,498,848 | 202,505,056 | — | — |
| `pack/story000/story000.rpf` | 3,379,845,280 | 29,237,060,192 | 32,616,905,472 | 20,022,508,672 | 1.63 |
| `pack/story000/story000_script.rpf` | — | 198,726,880 | 198,726,880 | 78,023,728 | 2.55 |
| `pack/story000_bvh4/story000_bvh4.rpf` | 17,568 | — | 17,568 | 5,632 | 3.12 |
| `pack/story000_bvh8/story000_bvh8.rpf` | 17,568 | 905,406,224 | 905,423,792 | — | — |
| `pack/story000_restofworld/story000_restofworld.rpf` | 121,063,824 | 172,726,944 | 293,790,768 | 198,354,992 | 1.48 |
| **Total** | | | **405,227,167,408** (40 files, 377.40 GiB) | **161,307,137,472** (22 files, 150.23 GiB) | |

**TTDB** (V3): PS5 has 56 `.ttpf` (175,104,208,896 B, 163.08 GiB), Xbox 57 (62,217,061,888 B, 57.94 GiB). All 56 PS5 paths exist on Xbox; the only Xbox-only file is `pack/core_restofworld001/data/ttdb/ui/ttdb_ui.ttpf`. Per-file size ratio PS5/Xbox: min 1.76, median 3.20, max 14.69.

### 6. RPF9 fragments in the package body

The body is high-entropy: over 120 evenly spaced 1 MiB windows, `H` = 7.8072–7.9998 bits/byte (91 windows ≥ 7.99, 29 between 7 and 7.99) (V6). It still contains literal byte runs, among them `9FPR` headers at unaligned offsets with some zero runs missing, so only some header fields can be read. In 48 × 32 MiB windows (1.5 GiB) (V5):

| Field | PS5 | Xbox (top level) |
| :--- | :--- | :--- |
| `9FPR` literals | 21 | — |
| `const_a` (next to `const_b = 0x150`) | `0x00047000` ×9 | `0x00047A00` |
| `sub_flags` (8 clean rows) | `0x00010004` ×4, `0x00010003` ×2, `0x00010005` ×1, `0x00020005` ×1 | same classes |
| `key_id` | `0xDA72573E` ×5, `0xC0A92754` ×3 | same values occur |
| `version_flags` | `0x00070F01` ×7, `0x00070F02` ×1 | `0x00090F01`, `0x00090F02` |
| first 4 TOC bytes | `4a4c73bd` ×9 | `5f08daab` (all 22 + 4,351 nested) |

---

## Field semantics

- **`_concat.rpf`.** The 5 Xbox archives with no nested RPF9s (`appdata0`, `common`, `movies`, `shaders`, `story000_bvh4`; [rpf9.md](rpf9.md)) are exactly the 5 PS5 archives with no `_concat` file. **Hypothesis:** `X.rpf` keeps the parent TOC and the loose entries, and `X_concat.rpf` holds the nested archives back to back.
- **Sizes.** Compressible content is 2.5–4× larger on PS5 (anim, levels, navmeshes, BVH, TTDB), while Bink movies (1.01×) and audio (1.03×) are about the same size. **Hypothesis:** PS5 RPF entries and TTPF chunks are stored uncompressed and compressed once at the package layer; the logical 580.57 GB fit in a 216.0 GB image.
- **`const_a` / `version_flags`.** Both differ from Xbox while the magic stays `9FPR`. **Hypothesis:** these fields encode a platform or toolchain target; the byte `0x09` in Xbox `version_flags` is then not "RPF version 9".
- **`*_bvh8` packs.** These match the `platform="ps5" subplatform="trinity"` include `ps5_bvh8_rpfs.meta` in the Xbox `core_bvh4` `content.xml` ([pack_manifests.md](pack_manifests.md)). **Hypothesis:** BVH8 data for one PS5 hardware model.

---

## Verification

All commands are read-only. `--ps5-dir` defaults to `%GTA6_PS5_DIR%`, else `D:\Games\GTA6PS5`; `--game-dir` (Xbox side) to `%GTA6_DIR%`, else `D:\Games\GTA6`.

**V1. Header:**
```
python -B tools/ps5_pkg_inspect.py header
```
Output summary: `Grand Theft Auto VI PPSA38500 v01.002.001.pkg: 216,513,692,961 bytes (0x326938C521); magic=b'\x7fFIH'`; one line per non-zero field as in §2; `+0x30..+0x4F: 32-byte digest field, non-zero=True (bytes not printed)` (likewise `+0x70`, `+0xB0`, `+0xD0`); `repeated 32-byte value x3 at ['0x30', '0x70', '0xD0']`.

**V2. Trailing ZIP:**
```
python -B tools/ps5_pkg_inspect.py zip
```
Output summary: `EOCD at 0x326938C50B; members=8; ZIP starts at 0x32544A0000 (216,162,500,608); ZIP length 351,192,353 B`; the 8 members of §1, all `method=0`, `date=2026-11-25`.

**V3. `pfsimage.xml` and the inventory:**
```
python -B tools/ps5_pkg_inspect.py inventory
```
Output summary: the config values of §1 and `trailing ZIP starts at package-size: True`; `outer pfs-image v2 offset=65536 signed=true encrypted=true`; `nested-image v2 inodes=238`; `uroot files=186 total=580,565,178,756 (540.69 GiB)` and the kind table of §4; the archive table of §5 ending `totals: PS5 40 files 405,227,167,408 (377.40 GiB); Xbox 22 files 161,307,137,472 (150.23 GiB)`; `TTPF: PS5 56 files ...; Xbox 57 files ...; same path 56`, `Xbox-only: ['pack/core_restofworld001/data/ttdb/ui/ttdb_ui.ttpf']`, `size ratio PS5/Xbox: min 1.76 median 3.20 max 14.69`. `--tree` prints every inner file.

**V4. `param.json`:**
```
python -B tools/ps5_pkg_inspect.py param
```
Output summary: `container @0x324B880000 magic=b'\x7fCNT'; param.json @ +0x3D40 (4,997 B)` and the keys of §3.

**V5. RPF9 fragments** (48 × 32 MiB = 1.5 GiB read):
```
python -B tools/ps5_pkg_inspect.py rpf9-frag --windows 48 --mib 32
```
Output summary: `'9FPR' literals=21`; `const_a next to const_b=0x150: {'0x00047000': 9}`; `rows with clean sub_flags/version_flags: 8`; `key_id: {'0xDA72573E': 5, '0xC0A92754': 3}`; `version_flags: {'0x00070F01': 7, '0x00070F02': 1}`; `TOC prefix (first 4 bytes after the header): {'4a4c73bd': 9}`.

**V6. Entropy:**
```
python -B tools/ps5_pkg_inspect.py entropy --windows 120
```
Output summary: `windows=120 x 1 MiB; H min 7.8072 max 7.9998; classes: {'mid(7-7.99)': 29, 'high(>=7.99)': 91}`.

**Offline tests:** `python -B -m unittest tests.test_t067_tools` (trailing-ZIP location on a synthetic package).

---

## Open questions

- The package compression codec and the role of `naps_pkg_layout.dat` / `naps_meta_18.dat` (**Hypothesis:** block maps).
- The format of `eboot.bin` (195,555,354 B): its location in the compressed body is not known, so it was not examined.
- Whether PS5 `X_concat.rpf` is a plain concatenation of the nested archives (needs a readable copy of the inner files).
- What `const_a = 0x47000` and `version_flags = 0x0007xxxx` select, and why the first encrypted TOC block differs between the platforms.
