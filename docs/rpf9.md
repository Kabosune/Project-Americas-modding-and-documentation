# RPF9 (`9FPR`) Archive Format

## Overview

All **22** top-level `.rpf` archives in the package (12 in the game root, 10 under `pack/<name>/`) use **RPF9**. You can tell them apart by the 4-byte magic `39 46 50 52` (`"9FPR"`, LE `0x52504639`). The first 64 bytes of each archive are a plaintext header. The table of contents (TOC) that follows at `+0x40` is encrypted. This doc does not cover decrypting it, and the tools here never try to.

Many payloads are stored in plaintext even though the TOC is encrypted: zlib streams (`78 DA`), `SGD5` shader containers, and **nested RPF9 archives**. There are 2,637 nested `9FPR` headers spread over 17 of the 22 archives. These payloads can be found by signature scanning.

Companion tools:
- [`tools/rpf9_scan.py`](../tools/rpf9_scan.py) dumps one header and lists or extracts XML, Bink, and AWC payloads.
- [`tools/rpf9_shaders.py`](../tools/rpf9_shaders.py) handles the `SGD5` shaders.
- [`tools/doc_verify_rpf9.py`](../tools/doc_verify_rpf9.py) checks every number in this doc (`headers`, `layout`, `nested`, `zlib-scan`).

---

## Layout

### 64-byte plaintext header (`+0x00..+0x3F`)

All fields are little-endian `uint32` unless noted. The "Observed" column covers all 22 top-level archives (V1 in [Verification](#verification)).

| Offset | Size | Field (working name) | Observed values |
| :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `magic` | `0x52504639` (`"9FPR"`) in 22/22. |
| `+0x04` | 4 | `hdr_block_end` (`u1`) | 16-byte aligned in 22/22. Examples: `0x360` (`appdata0.rpf`), `0x9580` (`common.rpf`), `0x1B070` (`levels.rpf`). |
| `+0x08` | 4 | `toc_end` (`u2`) | 16-byte aligned. `u2 < u1` in 22/22. |
| `+0x0C` | 4 | `extra_size` (`u3`) | 16-byte aligned. `u1 + u3 <= file size` in 22/22. |
| `+0x10` | 8 | `archive_id / salt` (`u64`) | 22 distinct values across 22 archives. |
| `+0x18` | 4 | `const_a` | `0x00047A00` in 22/22. |
| `+0x1C` | 4 | `const_b` | `0x00000150` in 22/22. |
| `+0x20` | 4 | `sub_flags` | `0x00010003` ×3, `0x00010004` ×1, `0x00010005` ×11, `0x00010006` ×6, `0x00010007` ×1. |
| `+0x24` | 4 | `entry_count` | Ranges from 2 to 2,078. Examples: `2` (`appdata0.rpf`, `script.rpf`), `418` = `0x1A2` (`common.rpf`), `2078` = `0x81E` (`levels.rpf`). |
| `+0x28` | 4 | `key_id` | 4 distinct values (table below). |
| `+0x2C` | 4 | `version_flags` | `0x00090F01` ×15, `0x00090F02` ×7. |
| `+0x30` | 16 | `reserved` | `10 00 00 00` followed by 12 zero bytes in 22/22. |

### `key_id` (`+0x28`) by archive (top level)

`key_id` is a 32-bit identifier stored in the plaintext header. It is **not** key material. This doc and its tools record only these identifier values, never any key bytes.

| `key_id` | Count | Archives |
| :--- | ---: | :--- |
| `0xD98004D5` | 8 | `anim.rpf`, `levels.rpf`, `navmeshes.rpf`, `packs.rpf`, `core_bvh4.rpf`, `core_licenses_data.rpf`, `core_restofworld001.rpf`, `shared_minigame000_bvh4.rpf` |
| `0xD5C19F6B` | 6 | `data.rpf`, `textures.rpf`, `core_restofworld.rpf`, `shared_minigame000.rpf`, `story000.rpf`, `story000_restofworld.rpf` |
| `0xDA72573E` | 5 | `appdata0.rpf`, `common.rpf`, `movies.rpf`, `shaders.rpf`, `story000_bvh4.rpf` |
| `0xC0A92754` | 3 | `audio.rpf`, `script.rpf`, `story000_script.rpf` |

Nested archives (see below) use one more value, `0x5A5B4C6F`, which no top-level archive uses (174 nested headers).

### Encrypted TOC (`+0x40..`)

- The region starting at `+0x40` is encrypted.
- Its first **32 bytes (`+0x40..+0x5F`)** are byte-for-byte identical in all 22 top-level archives and in all 2,637 nested headers, even though those headers carry 5 different `key_id` values:
  ```
  5F 08 DA AB EC BD D4 02 58 C3 51 68 07 02 4C 24
  FB 9F 75 67 55 EF 4B E4 58 78 5B FE D8 AA 69 89
  ```

### Header region vs. payload region

- In none of the 19 archives where a plaintext payload turns up in the first 64 MB does that first payload sit **before** `u1`.
- In 2 archives the first payload sits exactly at `u1`:
  - `story000_bvh4.rpf`: a zlib stream at `+0x340`.
  - `core_restofworld.rpf`: a nested `9FPR` at `+0xAA0`.
- In 12 of the 19, the first payload falls inside `[u1, u1+u3)`.
  - Example, `common.rpf`: the first intact zlib stream is at `+0xB000`, while `u1+u3 = 0xCF90`.
- Rounding up gives `align4096(u1 + u3) = 0xD000` for `common.rpf`. An intact zlib stream starts there and the 112 bytes before it are zero. But `0xD000` is **not** the first payload, so `u1 + u3` cannot be the general start of the payload area.
- Only 11/22 archives have an all-zero gap between `u1 + u3` and the next 4 KB boundary.

### Nested RPF9 archives

- A full streamed scan of all 22 archives finds **2,637** embedded headers. Each has magic `9FPR`, `const_a = 0x00047A00`, and `const_b = 0x150`.
- They appear in 17/22 archives. None appear in `appdata0.rpf`, `common.rpf`, `movies.rpf`, `shaders.rpf`, or `story000_bvh4.rpf`.
- 2,594/2,637 start at a 4 KB-aligned (`0x1000`) absolute file offset. The rest are not aligned, for example `core_restofworld.rpf` `+0xAA0`.
- Every nested header has the same `reserved` pattern (2,637/2,637) and the same encrypted 32-byte TOC prefix (2,637/2,637) as the top-level archives.
- Nested value distributions:
  - `key_id`: `0x5A5B4C6F` ×174, `0xC0A92754` ×1,336, `0xD5C19F6B` ×1, `0xD98004D5` ×20, `0xDA72573E` ×1,106.
  - `sub_flags`: also includes `0x00020005`, `0x00020006`, and `0x00020007`.
  - `version_flags`: `0x00090F01` ×2,223, `0x00090F02` ×414.

---

## Field semantics

- **`u1` / `hdr_block_end`**: the end of the header + TOC block. The data supports this: no plaintext payload was found before `u1` (0/19), and two archives have a payload exactly at `u1`.
- **Hypothesis:** `u2` / `toc_end` marks the end of the entry table inside the encrypted block, and `[u2, u1)` holds something else (for example, a name table).
- **Hypothesis:** `u3` sizes a region that starts at `u1`. Its meaning is unknown. It is *not* an extra table that sits in front of all payloads, because payloads occur inside `[u1, u1+u3)` in 12/19 archives.
- **Hypothesis:** `archive_id` is a per-archive salt or nonce for the TOC cipher.
- **Hypothesis:** `key_id` selects which key or keyset decrypts the TOC. Archives with the same `key_id` share it.
- **Hypothesis:** The identical 32-byte TOC prefix, seen under 5 different `key_id` values, means this first block is **not** keyed by `key_id`. It may be a fixed-key or fixed-IV block over a constant structure. The older reading, "same plaintext encrypted deterministically under one key (ECB / fixed IV)", would require all `key_id`s to share that block's key.
- **Hypothesis:** In `version_flags`, the byte `0x09` is the RPF version (RPF**9**), and the low byte (`01`/`02`) is a format sub-revision.
- **Hypothesis:** `sub_flags` high word `0x0001` vs `0x0002` (the latter only in nested archives) distinguishes archive classes.

---

## Unencrypted embedded payloads

These payloads are found by scanning for plaintext signatures, without decrypting the TOC:

1. **`common.rpf`** contains **954** intact zlib streams (`78 DA`, inflated to stream end, counted without overlap). **340** of them are XML, and 41 of those start with a UTF-8 BOM. XML root-tag counts:

   | Root tag | Count |
   | :--- | ---: |
   | `timecycle_modifier_data` | 49 |
   | `CVehiclePoints` | 32 |
   | `timecycle_keyframe_data` | 27 |
   | `CDataFileMgr__ContentChangeSetDef` | 23 |
   | `CTuningFile` | 10 |
   | `CDamageDataManager` | 5 |
   | `GridAtlasInfo` | 4 |
   | `CCoverProcessorTuning` | 3 |
   | `CDataFileMgr__ContentDef` | 2 |
   | `CVehiclePerformanceMaps` | 2 |
   | `CVehicleBoneOffsetsArray` | 2 |

2. **`shaders.rpf` (`SGD5` shader containers):**
   - The first payload, at `align4096(u1+u3) = 0x9000`, starts with `SGD5`.
   - `rpf9_shaders.py` finds **4,875** shader records. Each has a length-prefixed ASCII name and a `u32` marker `0x000DDCE7` (bytes `E7 DC 0D 00`), followed by the compressed and uncompressed sizes and a raw-deflate (`wbits=-15`) payload.
   - **4,872** records inflate to a `DXBC` blob of the declared size. The other 3 fail or are truncated.
   - Exact record layout: [tools/rpf9_shaders.py](../tools/rpf9_shaders.py).
3. **Nested RPF9 archives:** 2,637 nested headers in 17/22 archives. Details are in [Layout → Nested RPF9 archives](#nested-rpf9-archives). Examples:
   - `script.rpf`: `+0x1000` and `+0xC4000`.
   - `core_licenses_data.rpf`: `+0x1000`.
4. **BVH and content changesets:**
   - `story000_bvh4.rpf`:
     - Contains 4 intact BOM-prefixed XMLs: 2 `CDataFileMgr__ContentChangeSetDef`, 1 `CDataFileMgr__ContentDef`, and 1 `SSetupData`.
     - These list 60 `RPF_FILE` entries.
     - The text contains `levels/americas/` 60 times and `_merged_bvh.rpf` once.
   - `core_licenses_data.rpf`:
     - Contains the same three root types (1 each).
     - It has one `RPF_FILE` entry, `$(target)/data/licenses/license_additional_content.rpf`.
     - It does **not** reference `levels/americas/` (0 occurrences).

---

## Verification

All commands are read-only and stream the archives. Run them from the repo root. `--game-dir` defaults to `%GTA6_DIR%`, or `D:\Games\GTA6` if that is not set.

**V1. Headers, invariants, `key_id` table, TOC prefix** (22 archives, under 1 s):
```
python -B tools/doc_verify_rpf9.py headers
```
Output summary:
- `Top-level RPF archives: 22 (root=12, pack=10)`.
- `magic` 22/22; `u1,u2,u3` 16-byte aligned 22/22; `u2 < u1` 22/22; `u1 + u3 <= file size` 22/22; `+0x30 == 10 00 00 00 + 12x 00` 22/22; distinct `archive_id` 22/22.
- `const_a 0x00047A00 x22`; `const_b 0x00000150 x22`.
- `sub_flags 0x00010003 x3, 0x00010004 x1, 0x00010005 x11, 0x00010006 x6, 0x00010007 x1`.
- `version_flags 0x00090F01 x15, 0x00090F02 x7`.
- `entry_count min=2 max=2078`.
- The `key_id -> archives` block matches the table above (8/6/5/3).
- `Encrypted-TOC prefix +0x40..+0x5F: 1 distinct value(s) across 22 archives`.

Per-archive spot checks with the existing tool:
```
python -B tools/rpf9_scan.py header D:\Games\GTA6\common.rpf     # hdr_block_end=0x9580, entry_count=418 (0x1A2), key_id=0xDA72573E
python -B tools/rpf9_scan.py header D:\Games\GTA6\appdata0.rpf   # hdr_block_end=0x360, entry_count=2
python -B tools/rpf9_scan.py header D:\Games\GTA6\levels.rpf     # entry_count=2,078 (0x81E)
python -B tools/vfs_map.py dlc-tree                              # "RPF9 Archives (22 total, ...)", key_id distribution 8/6/5/3
```

**V2. Header region vs. payload region** (about 2 s):
```
python -B tools/doc_verify_rpf9.py layout
```
Output summary:
- `common.rpf`: `u1+u3 = 0xCF90; align4096(u1+u3) = 0xD000`; gap all zero (112 bytes); `78 da` at `0xD000`; `first intact zlib stream: 0xB000` → `in [u1, u1+u3)`.
- `story000_bvh4.rpf`: earliest payload `0x340: == u1`.
- `core_restofworld.rpf`: earliest payload `0xAA0: == u1`.
- `shaders.rpf`: `53 47 44 35 (SGD5)` at `0x9000`.
- Final lines:
  - `Archives whose [u1+u3, align4096(u1+u3)) gap is all zero: 11/22`
  - `Archives with a plaintext payload found: 19/22; earliest payload < u1: 0; earliest payload in [u1, u1+u3): 12`

**V3. Nested RPF9 headers** (full 150 GB streamed scan, about 3.5 min):
```
python -B tools/doc_verify_rpf9.py nested --limit 3
```
Output summary:
- `script.rpf ... nested headers=2 (0x1000-aligned 2/2)` at `+0x1000` and `+0xC4000`.
- `core_licenses_data.rpf ... nested headers=1` at `+0x1000`.
- `Total nested RPF9 headers: 2637 (0x1000-aligned absolute offset: 2594/2637; archives containing any: 17/22)`.
- `nested key_id: 0x5A5B4C6F x174, 0xC0A92754 x1336, 0xD5C19F6B x1, 0xD98004D5 x20, 0xDA72573E x1106`.
- `nested sub_flags: 0x00010004 x1434, 0x00010005 x922, 0x00010006 x44, 0x00010007 x1, 0x00020005 x3, 0x00020006 x187, 0x00020007 x46`.
- `nested version_flags: 0x00090F01 x2223, 0x00090F02 x414`.
- `nested +0x30 ... 2637/2637`; `nested +0x40..+0x5F identical to top-level prefix: 2637/2637`.

**V4. `common.rpf` zlib / XML counts** (under 1 s):
```
python -B tools/doc_verify_rpf9.py zlib-scan common.rpf --top 20
```
Output summary:
- `zlib streams inflating w/o error=954, intact (eof)=954; intact XML=340 (UTF-8 BOM 41)`.
- Root tags match the table above (49 / 32 / 27 / 23 / 10 / 5 / 4 / 3 / 2 / 2 / 2).
- Adding `--overlapping` (which also tries `78 DA` positions inside already-inflated streams) still gives 954.
- Cross-check: `python -B tools/rpf9_scan.py xml D:\Games\GTA6\common.rpf` reports the same root-tag counts for these 11 tags. Its total is `Found 267 XML zlib chunks`, because it uses a different XML-detection heuristic.

**V5. `story000_bvh4.rpf` / `core_licenses_data.rpf` content XMLs:**
```
python -B tools/doc_verify_rpf9.py zlib-scan pack/story000_bvh4/story000_bvh4.rpf pack/core_licenses/core_licenses_data.rpf --grep levels/americas/ --grep _merged_bvh.rpf -v --out D:\GTA6-work\T004a\small2
```
Output summary:
- `story000_bvh4.rpf`: `intact XML=4 (UTF-8 BOM 4); <fileType> entries=60`; `'levels/americas/'` 60; `'_merged_bvh.rpf'` 1.
- `core_licenses_data.rpf`: `intact XML=3 (UTF-8 BOM 3); <fileType> entries=1`; `'levels/americas/'` 0.
- `zlib_scan.tsv` lists `RPF_FILEx59` at `+0x1000` and `RPF_FILEx1` at `+0x340` (story000_bvh4), and `RPF_FILEx1` at `+0x3000` (core_licenses_data).

**V6. `SGD5` shaders:**
```
python -B tools/rpf9_shaders.py --rpf D:\Games\GTA6\shaders.rpf summary
```
Output summary: `Intact SGD5 shaders found: 4,875 (verified DXBC: 4,872, failed/truncated: 3)`.

**V7. Bink payloads in `movies.rpf`** (first 64 MB):
```
python -B tools/rpf9_scan.py movies D:\Games\GTA6\movies.rpf --limit 3 --max-mb 64
```
Output summary: first `KB2n` at `0x000007000` (2560x1440). That offset falls inside `[u1, u1+u3) = [0x6AC0, 0xB4B0)`.

---

## Open questions

- What `u2` and `u3` mean exactly, and how `[u2, u1)` and `[u1, u1+u3)` are used. The TOC is encrypted, so this can't be settled from plaintext alone.
- Why the first 32 encrypted bytes are identical under 5 different `key_id` values (fixed IV/key block vs. a shared outer layer).
- What the `0x0002xxxx` `sub_flags` class (seen only in nested archives) and the nested-only `key_id 0x5A5B4C6F` stand for.
- Why 43 nested headers sit at offsets that are not 4 KB-aligned, for example `core_restofworld.rpf +0xAA0`, exactly at `u1`.
- `movies.rpf`, `shaders.rpf`, and `appdata0.rpf` have no plaintext zlib or `9FPR` payload in their first 64 MB (V2). They are not counted in the "19 archives" above.
  - `movies.rpf` has a Bink `KB2n` at `+0x7000` (V7). That is also after `u1` and inside `[u1, u1+u3)`.
  - `shaders.rpf` has `SGD5` from `+0x9000` (V2).
  - `appdata0.rpf` (8,880 bytes) has no identified plaintext payload.
