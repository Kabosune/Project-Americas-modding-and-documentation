# RPF9 (`9FPR`) Archive Format

> **Tool:** [`tools/doc_verify_rpf9.py`](../tools/doc_verify_rpf9.py) (`headers`, `layout`, `nested`, `trailer`, `entry-table`, `zlib-scan`), [`tools/rpf9_scan.py`](../tools/rpf9_scan.py), [`tools/rpf9_shaders.py`](../tools/rpf9_shaders.py)
> **Scope:** the 64-byte plaintext header, header variants v4–v8, the `u1`/`u2`/`u3` regions, the EOF trailer, nested archives, and plaintext payloads that can be found by signature. The encrypted TOC is out of scope; nothing here decrypts anything.

## Overview

All **22** top-level `.rpf` archives in the package (12 in the game root, 10 under `pack/<name>/`) use **RPF9**. You can tell them apart by the 4-byte magic `39 46 50 52` (`"9FPR"`, LE `0x52504639`). The first 64 bytes of each archive are a plaintext header. The table of contents (TOC) that follows at `+0x40` is encrypted. This doc does not cover decrypting it, and the tools here never try to.

Many payloads are stored in plaintext even though the TOC is encrypted: zlib streams (`78 DA`), `SGD5` shader containers, and **nested RPF9 archives**. There are **4,351** nested `9FPR` headers spread over 17 of the 22 archives (V3). These payloads can be found by signature scanning.

The file is laid out as: 64-byte header → encrypted TOC `[0x40, u2)` → fixed-width per-entry table `[u2, u1)` → payloads → opaque **EOF trailer** of `u3` bytes.

Companion tools:
- [`tools/rpf9_scan.py`](../tools/rpf9_scan.py) dumps one header and lists or extracts XML, Bink, and AWC payloads.
- [`tools/rpf9_shaders.py`](../tools/rpf9_shaders.py) handles the `SGD5` shaders (see [shaders_sgd5.md](shaders_sgd5.md)).
- [`tools/doc_verify_rpf9.py`](../tools/doc_verify_rpf9.py) checks every number in this doc.

### Changes in T067 (what changed and why)

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| 2,637 nested headers, all with `const_a = 0x00047A00`, `const_b = 0x150`, fixed `reserved`. | **4,351** nested headers in five header variants v4–v8 (`const_a` = `0x000N7A00`, N = 4…8). 2,637 of them are v4. In v5–v8, `const_b` and `+0x30` vary. | `doc_verify_rpf9.py nested` used to accept only `const_a == 0x47A00 and const_b == 0x150`. It now accepts `const_a & 0xFFF0FFFF == 0x7A00` (`--v4-only` keeps the old filter). |
| **Hypothesis:** `u3` sizes a region that starts at `u1`. | `u3` is the size of an opaque **trailer that ends at EOF**: `[size − u3, size)`. | V8: no all-zero 16-byte block in the trailer in 22/22 top-level and 388/389 nested archives; it starts after zero padding at a 4 KB boundary, or right after data at 16-byte alignment. |
| **Hypothesis:** `[u2, u1)` holds something like a name table. | `u1 − u2 = align16(entry_count × (8 + w))`, `w` = low byte of `version_flags`, in every class-`0x0001` header (2,908/2,908). | V9. Reconciles the two research rules (below). |
| Identical encrypted 32-byte prefix in every header. | The **first 16 bytes** match in 4,351/4,351 nested headers. The second 16-byte block depends on the variant (4 values). | V3. |
| `shaders.rpf`: 4,875 records, 4,872 verified, 3 failed/truncated. | **26,503** records, all verified, 0 failed. | The old numbers came from a partial copy of `shaders.rpf`; see [shaders_sgd5.md](shaders_sgd5.md). |

---

### Changes in T068 (what changed and why)

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| No reconciliation of payloads with `entry_count`. | `entry_count` counts files, with a nested archive counted as one file: payload items (grouping rule G2) equal `entry_count` in the `appdata0` and `script` roots, `shaders.rpf`, and 58 of 63 nested archives (`script` 2/2, `textures` 20/20, `data` 36/41). Remaining balance: `common` +27, `textures` −2, `data` +83. | V10, [Payload census](#payload-census-blob-map-t068). |
| **Hypothesis (note 02):** `appdata0.rpf` holds 2 opaque payloads; `common.rpf` holds ~100 opaque payloads. | **Verified:** `appdata0` 2 opaque payloads (`0x360`, 496 B in the `u1` slack; `0x1000`, 4,720 B); `common` = 276 zlib files + 114 opaque payloads + 1 text file (+2 `zlib-bad` pieces). | V10. |
| Note 02: encrypted payload lengths are multiples of 16. | Only when measured to the end of their 16-byte block. 23/114 (`common`) and 188/324 (`data`) opaque payloads end with zero bytes inside their last block, and their first 2 bytes are shared far more than chance allows. | V10. Weakens the per-file block-cipher reading. |
| `zlib-scan` counts intact zlib streams only. | 219 zlib-headed 64 KiB continuation pieces fail to inflate (bad Adler-32 or invalid data): `common` 2, `textures` 4, `data` 213 (+1 in a `packs.rpf` sample). | V10–V12. |

## Layout

### 64-byte plaintext header (`+0x00..+0x3F`)

All fields are little-endian `uint32` unless noted. The "Observed" column covers all 22 top-level archives (V1 in [Verification](#verification)). Nested archives differ in some fields; see [Header variants](#header-variants-v4v8).

| Offset | Size | Field (working name) | Observed values (top level) |
| :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `magic` | `0x52504639` (`"9FPR"`) in 22/22. |
| `+0x04` | 4 | `hdr_block_end` (`u1`) | 16-byte aligned in 22/22. Examples: `0x360` (`appdata0.rpf`), `0x9580` (`common.rpf`), `0x1B070` (`levels.rpf`). |
| `+0x08` | 4 | `toc_end` (`u2`) | 16-byte aligned. `u2 < u1` in 22/22. |
| `+0x0C` | 4 | `trailer_size` (`u3`) | 16-byte aligned. Size of the EOF trailer (V8). |
| `+0x10` | 8 | `archive_id / salt` (`u64`) | 22 distinct values across 22 archives. |
| `+0x18` | 4 | `const_a` | `0x00047A00` (v4) in 22/22. Bits 16–19 are the header variant. |
| `+0x1C` | 4 | `const_b` | `0x00000150` in 22/22. Always `+0x30` value + `0x140` except in v6. |
| `+0x20` | 4 | `sub_flags` | `0x00010003` ×3, `0x00010004` ×1, `0x00010005` ×11, `0x00010006` ×6, `0x00010007` ×1. High word = archive class. |
| `+0x24` | 4 | `entry_count` | Ranges from 2 to 2,078. Examples: `2` (`appdata0.rpf`, `script.rpf`), `418` = `0x1A2` (`common.rpf`), `2078` = `0x81E` (`levels.rpf`). |
| `+0x28` | 4 | `key_id` | 4 distinct values (table below). |
| `+0x2C` | 4 | `version_flags` | `0x00090F01` ×15, `0x00090F02` ×7. Low byte = index width (V9). |
| `+0x30` | 16 | `reserved` / `extra_size` | `10 00 00 00` followed by 12 zero bytes in 22/22. |

### Header variants (v4–v8)

`const_a` bits 16–19 give the variant. Top-level archives are all v4. Nested archives use all five (V3):

| Variant | `const_a` | Nested count | `const_b − (+0x30)` | 2nd encrypted block (`+0x50`, first 4 bytes) |
| :--- | :--- | ---: | :--- | :--- |
| v4 | `0x00047A00` | 2,637 | `0x140` ×2,637 | `fb9f7567` ×2,637 |
| v5 | `0x00057A00` | 1,583 | `0x140` ×1,583 | `b8cf2622` ×1,336, `fb9f7567` ×247 |
| v6 | `0x00067A00` | 67 | varies, `0x160`…`0x4D70` (64 distinct values) | `9b7bf4bd` ×67 |
| v7 | `0x00077A00` | 2 | `0x140` ×2 | `cc0fc398` ×2 |
| v8 | `0x00087A00` | 62 | `0x140` ×62 | `b8cf2622` ×62 |

- `+0x30` holds `0x10` in all 2,637 v4 headers and varies in v5–v8. The most common v5 values are `0x180` (×257), `0x30` (×61), `0x70` (×39).
- The research note claimed a fixed `const_b − (+0x30) = 0x310` for v6, based on 1 header. The full scan finds 64 different values over 67 v6 headers; `0x310` occurs once.
- Per archive (V3): `levels.rpf` v4 431 / v5 1,498 / v6 64 / v7 1 / v8 56; `shared_minigame000.rpf` v4 31 / v5 9 / v6 2 / v7 1 / v8 6; `story000.rpf` v4 371 / v5 69 / v6 1; `packs.rpf` v4 54 / v5 5; `data.rpf` v4 40 / v5 1; `core_restofworld.rpf` v4 9 / v5 1. All other archives hold only v4.

### `key_id` (`+0x28`) by archive (top level)

`key_id` is a 32-bit identifier stored in the plaintext header. It is **not** key material. This doc and its tools record only these identifier values, never any key bytes.

| `key_id` | Count | Archives |
| :--- | ---: | :--- |
| `0xD98004D5` | 8 | `anim.rpf`, `levels.rpf`, `navmeshes.rpf`, `packs.rpf`, `core_bvh4.rpf`, `core_licenses_data.rpf`, `core_restofworld001.rpf`, `shared_minigame000_bvh4.rpf` |
| `0xD5C19F6B` | 6 | `data.rpf`, `textures.rpf`, `core_restofworld.rpf`, `shared_minigame000.rpf`, `story000.rpf`, `story000_restofworld.rpf` |
| `0xDA72573E` | 5 | `appdata0.rpf`, `common.rpf`, `movies.rpf`, `shaders.rpf`, `story000_bvh4.rpf` |
| `0xC0A92754` | 3 | `audio.rpf`, `script.rpf`, `story000_script.rpf` |

Nested archives use 6 more values that no top-level archive uses: `0xABE9B070` ×198, `0x5A5B4C6F` ×174, `0x1C1945BB` ×67, `0x1481D21E` ×26, `0x333761B4` ×8, `0xE7642D58` ×7 (V3).

### Encrypted TOC (`+0x40..u2`)

- The region starting at `+0x40` is encrypted.
- Its first **16 bytes (`+0x40..+0x4F`)** are byte-for-byte identical in all 22 top-level archives and in all 4,351 nested headers, under 10 different `key_id` values:
  ```
  5F 08 DA AB EC BD D4 02 58 C3 51 68 07 02 4C 24
  ```
- The next 16 bytes (`+0x50..+0x5F`) take one of 4 values, chosen by variant (table above). The v4 value `FB 9F 75 67 55 EF 4B E4 58 78 5B FE D8 AA 69 89` is the one in all 22 top-level archives. The full 32-byte top-level prefix matches in 2,884/4,351 nested headers (2,637 v4 + 247 v5).

### Per-entry table (`[u2, u1)`)

`u1 − u2 = align16(entry_count × k)` with `k = 8 + w`, where `w` is the low byte of `version_flags` (1 or 2). This holds in **2,909/4,373** headers (22 top-level + 4,351 nested): all 2,908 headers of class `0x0001` (`sub_flags >> 16`) and 1 of class `0x0002`. Headers in classes `0x0002`–`0x0008` (1,465) do not fit any single `k` (V9).

### EOF trailer (`[size − u3, size)`)

- Top level: the `u3` bytes before EOF contain no all-zero 16-byte block in **22/22** archives. Entropy is 5.7–8.0 bits/byte (higher for longer trailers).
- 10/22 trailers start at a 4 KB boundary after 1,137–3,886 zero bytes of padding (`anim`, `audio`, `common`, `data`, `levels`, `movies`, `packs`, `core_bvh4`, `shared_minigame000`, `story000`). 12/22 start at 16-byte alignment with 0–12 zero bytes before them.
- Each nested archive has its own trailer of its own `u3` bytes, ending where that nested archive ends: 388/389 nested trailers tested contain no zero block; 252 start 4 KB-aligned, 130 16-aligned, 7 at other offsets.
  - `script.rpf`: the nested archive at `+0xC4000` has `u3 = 0x62B0`; its trailer is `0x422000..0x4282B0`. The top-level trailer is the last `0x80` bytes, `0x4282B0..0x428330`.
  - `packs.rpf`: nested `+0x2D6000` (`u3 = 0x740`) has its trailer at `0x305000..0x305740`, right before the next nested header at `0x306000`.
- The first 4 trailer bytes are shared by some top-level archives: `appdata0` and `script` (`b7da7c1d`); `core_licenses_data`, `story000_script`, and `story000_bvh4` (`5a178c51`); `core_restofworld` and `story000_restofworld` (`9b038e98`). All other first-4 values are distinct.

### Header region vs. payload region

- In none of the 19 archives where a plaintext payload turns up in the first 64 MB does that first payload sit **before** `u1`.
- In 2 archives the first payload sits exactly at `u1`:
  - `story000_bvh4.rpf`: a zlib stream at `+0x340`.
  - `core_restofworld.rpf`: a nested `9FPR` at `+0xAA0`.
- In 12 of the 19, the first payload also falls inside `[u1, u1+u3)`. Since `u3` is the trailer size, `[u1, u1+u3)` is not a structure; this was a coincidence of the old reading.

### Nested RPF9 archives

- A full streamed scan of all 22 archives finds **4,351** embedded headers (variants above).
- They appear in 17/22 archives. None appear in `appdata0.rpf`, `common.rpf`, `movies.rpf`, `shaders.rpf`, or `story000_bvh4.rpf`.
- 4,308/4,351 start at a 4 KB-aligned (`0x1000`) absolute file offset. The rest are not aligned, for example `core_restofworld.rpf` `+0xAA0`.
- Nested value distributions:
  - `key_id`: `0xC0A92754` ×2,567, `0xDA72573E` ×1,106, `0xABE9B070` ×198, `0xD98004D5` ×191, `0x5A5B4C6F` ×174, `0x1C1945BB` ×67, `0x1481D21E` ×26, `0x333761B4` ×8, `0xD5C19F6B` ×7, `0xE7642D58` ×7.
  - `sub_flags`: 18 values; high words `0x0001`–`0x0008`.
  - `version_flags`: `0x00090F01` ×3,625, `0x00090F02` ×726.

---

## Field semantics

- **`u1` / `hdr_block_end`**: the end of the header + TOC + entry-table block. No plaintext payload was found before `u1` (0/19), and two archives have a payload exactly at `u1`.
- **`u2` / `toc_end`**: end of the encrypted TOC; `[u2, u1)` is a fixed-width per-entry table in class-`0x0001` archives. **Hypothesis:** 8 bytes per entry (e.g. a name hash) followed by a `w`-byte entry index.
- **`u3` / `trailer_size`**: size of the opaque EOF trailer (V8). **Hypothesis:** an integrity block (signature or digest table): it has no structure, it is at the end, and its size grows with `entry_count` but not linearly (64 B for 2 entries, 119,520 B for 2,078).
- **`version_flags` low byte `w`**: the per-entry index width. In 4,373/4,373 headers it equals `1` when `entry_count ≤ 255` and `2` otherwise (V9). The research had two rules for `k` in `[u2, u1)`: "`k` = 8 + version byte" (note 02) and "`k` = 8 + width by entry count" (note 03). They are the same rule: the writer sets the version byte from the entry count. No header has `entry_count` 255 or 256 (the largest with `w = 1` is 254, the smallest with `w = 2` is 257), so whether the cut-off is `≤ 255` or `≤ 256` is not tested.
- **`const_a` bits 16–19**: header variant (4–8). **Hypothesis:** a writer/format revision; v5–v8 appear only in nested archives.
- **`const_b` / `+0x30`**: in v4, v5, v7 and v8, `const_b = (+0x30) + 0x140` (22/22 top-level, 4,284/4,284 nested). **Hypothesis:** `+0x30` is the size of a variable extra section and `0x140` a fixed prologue size; v6 does not follow this.
- **Hypothesis:** `archive_id` is a per-archive salt or nonce for the TOC cipher.
- **Hypothesis:** `key_id` selects which key or keyset decrypts the TOC. Archives with the same `key_id` share it.
- **Hypothesis:** The identical first encrypted block under 10 `key_id` values, and second blocks that depend only on the variant, mean these blocks are **not** keyed by `key_id`/`archive_id`. This fits a deterministic chaining mode with a fixed IV over a header plaintext that differs by variant.
- **Hypothesis:** `sub_flags` high word (`0x0001`…`0x0008`) is an archive class. Only class `0x0001` follows the `[u2, u1)` rule above.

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
   - The first payload, at `0x9000`, starts with `SGD5`.
   - `rpf9_shaders.py` finds **26,503** shader records. Each has a length-prefixed ASCII name and a `u32` marker `0x000DDCE7` (bytes `E7 DC 0D 00`), followed by the compressed and uncompressed sizes and a raw-deflate (`wbits=-15`) payload.
   - **26,503/26,503** records inflate to a `DXBC` blob of the declared size (V6).
   - Exact record layout: [tools/rpf9_shaders.py](../tools/rpf9_shaders.py) and [shaders_sgd5.md](shaders_sgd5.md).
3. **Nested RPF9 archives:** 4,351 nested headers in 17/22 archives. Details are in [Layout → Nested RPF9 archives](#nested-rpf9-archives). Examples:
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
   - Manifests across all packs: [pack_manifests.md](pack_manifests.md).

---

## Payload census (blob map, T068)

`tools/rpf9_blob_map.py map` walks the payload space `[u1, size − u3)` without the TOC. It skips all-zero 16-byte blocks and classifies each non-zero 16-aligned run as a **part**:

| Class | Test | Extent |
| :--- | :--- | :--- |
| `zlib` | `78 01/5E/9C/DA` that inflates to the end of the stream | exact stream length |
| `zlib-bad` | zlib header, but inflate fails (data error, Adler-32 mismatch, truncation) | to the next zero block or split point |
| `deflate` | raw deflate (`wbits −15`) ending within 16 B of the run end, output ≥ 32 B | exact stream length |
| `nested` | `9FPR` header with `const_a & 0xFFF0FFFF == 0x7A00` (walked recursively) | header to the end of its trailer |
| `trailer` | a nested archive's own `u3` trailer | `u3` |
| `sgd5` | `SGD5` magic | to the end of its last framed shader record |
| `rawchunk` | non-zlib run of ≤ `0x10000` B right after a zlib piece with `0x10000` B of output | to the next zero block or split point |
| `opaque` | byte statistics of random data (distinct-byte count ≥ 0.85 × expected, entropy ≥ 7.0) | as `rawchunk` |
| `text`, `plain`, `magic:*` | ≥ 95% printable / anything else / a known magic (`RSC7/8`, `PSIN`, `ADAT`, `RBF0`, …) | as `rawchunk` |

A run is split where a valid zlib stream or nested header starts at a 16-aligned offset inside it.

**Grouping parts into items (candidate entries).** G1: every part is an item (upper bound). G3: every part that starts within 16 B of the previous end joins it (lower bound). **G2** (used below): a part joins the previous item only if it starts within 16 B and the previous piece is a 64 KiB chunk (zlib output `0x10000`, a raw chunk of `0x10000`, or a `zlib-bad` piece), or it is a raw chunk, or the item began after a 16-zero-byte resource prefix (`z16`: virtual + physical segments). SGD5 items absorb their trailing `plain` table. A nested archive is one item of its parent. G2 is the only rule that fits both resource archives and archives of small 16-packed files.

**Nested archive end.** Inside a nested archive, a trailer candidate is an `opaque` / `rawchunk` / `plain` part at least `u3` long. The archive ends at the last candidate of exactly `u3` bytes; with none, the trailer is fused behind a payload (`--fused auto` takes the earliest candidate with fewer than `u3` bytes in front of the trailer). Exact 61 of 63 (`textures` 20/20, `script` 2/2, `data` 39/41); fused 2 (`data +0x120D7000`, `+0x1A279000`).

### Census (V10, full walks, G2 items)

| Archive | `n` | Root items (G2) | `n − G2` (root) | Nested (G2 == `n`) | Whole archive: `n` / items / diff | Parts (all depths) |
| :--- | ---: | :--- | ---: | :--- | :--- | :--- |
| `appdata0` | 2 | opaque 2 | 0 | 0 | 2 / 2 / 0 | opaque 2 |
| `script` | 2 | nested 2 | 0 | 2 (2/2) | 1,016 / 1,016 / 0 | zlib, opaque 1, trailer 2 |
| `shaders` | 3 | sgd5 2, zlib 1 | 0 | 0 | 3 / 3 / 0 | sgd5 2, zlib, plain |
| `textures` | 22 | nested 20, opaque 2, zlib 2 | −2 | 20 (20/20) | 1,387 / 1,389 / −2 | zlib, `zlib-bad` 4, opaque 2, trailer 20 |
| `common` | 418 | zlib 276, opaque 114, text 1 | +27 | 0 | 418 / 391 / +27 | zlib 954, opaque 114, `zlib-bad` 2, text 1 |
| `data` | 699 | zlib 404, opaque 257, nested 41, zlib+raw 12, rsc-zlib 1 | −16 | 41 (36/41) | 23,075 / 22,992 / **+83** | opaque 324, `zlib-bad` 213, … |

- **`entry_count` = files + nested archives.** Where items match exactly, no directory entries are visible. **Hypothesis:** the `common` +27 and `data` +83 surplus are directory entries or entries without their own payload (shared or empty). The `data` nested archive at `+0x964000` (156 entries, 55 items, 16 identical 484 B `RBF0` files) is the strongest candidate for shared payloads. The whole-archive `data` balance is +83 with `--fused latest`, `earliest` and `auto` (V11).
- **`shaders.rpf` = 3 entries:** SGD5 container 1 (`0x9000`), SGD5 container 2 (`0x10287000`), each followed by an uncompressed table, and **one 64 KiB-chunked zlib file** at `0x10579000` (4,205 pieces, 137,521,483 B stored, 275,540,780 B inflated; content not identified). See [shaders_sgd5.md](shaders_sgd5.md).
- **`textures.rpf` root:** besides the 20 nested archives, two mixed files: an opaque head (2,176 B) followed with no gap by a 12-piece zlib chain (4 of the pieces `zlib-bad`), and a 5-piece zlib chain followed by a 638,288 B opaque part. G3 joins each pair (22 = `n`); G2 does not. **Hypothesis:** a file can mix a stored or encrypted segment with zlib pieces.
- **`data.rpf` root:** after the 41 nested archives comes a run of about 670 root-level files (zlib PSO/`RBF0` plus 253 opaque payloads), `0x1A71D000..0x1CB30000`. This is why the root `entry_count` is 699 and not 41.

### Opaque payloads (V10)

| Archive | Count | Bytes | Last 16-B block full | First 4 bytes: distinct values at positions 0–3 (random expectation) | First 2 bytes shared with another part |
| :--- | ---: | ---: | ---: | :--- | ---: |
| `appdata0` | 2 | 5,216 | 2/2 | – | 0/2 |
| `script` | 1 | 331,728 | 1/1 | – | – |
| `common` | 114 | 197,584 | 91/114 | 27 30 76 82 (92) | 111/114 (chance ≈ 0.2) |
| `textures` | 2 | 640,464 | 0/2 | – | 0/2 |
| `data` | 324 | 9,361,984 | 136/324 | 70 76 156 170 (184) | 282/324 (chance ≈ 1.6) |
| `packs` (32 × 8 MiB sample) | 70 | 5,018,144 | – | – | 49/70 (`03 00 00 00` ×49) |

- No opaque part shares its whole first 16-byte block with another in any fully walked archive.
- Ciphertext of a 16-byte block mode would end with a full last block in about 255 of 256 cases. Most `data` payloads do not, and the first bytes cluster.
- **Hypothesis:** the opaque payloads are a byte-granular deterministic encryption (stream or CTR-like with a fixed nonce) or a partial-block scheme over plaintexts that share a short header, or a compressed format with a 2-byte header. They are not independently keyed block-cipher files.
- **Hypothesis:** the 49 `packs` parts that start `03 00 00 00` sit 16-aligned right behind resource zlib parts with lengths ≡ 12 mod 16; they look like stored (uncompressed) resource segments, not encrypted files.
- `common` opaque payloads sit mostly near `CDataFileMgr__ContentChangeSetDef` and `CTuningFile` XMLs; `data` opaque payloads near `PSIN` PSO and `RBF0` files. **Hypothesis:** the encrypted files are mostly script-side or tuning data, not resources.

### `zlib-bad` pieces (V10, V12)

All 219 are 64 KiB-chunk continuation pieces (gap < 16 B, no `z16` prefix, after a piece with exactly `0x10000` B of output). Locations: `common` `0x212190` and `0x21BA50` (inside one XML file), `textures` 4 in the root file at `0xB6C1880`, `data` 199 in the root file run and 14 in `+0x120D7000`, and 1 in the `packs.rpf` sample (`0x11DFD08F0`). In `common`, the output decoded before the failure is 100% printable text (V12). **Hypothesis:** these pieces are partly encrypted or altered in this dump. A tool should report them, not skip them silently (`doc_verify_rpf9.py zlib-scan` counts only intact streams).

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
- `common.rpf`: `u1+u3 = 0xCF90; align4096(u1+u3) = 0xD000`; `first intact zlib stream: 0xB000` → `in [u1, u1+u3)`.
- `story000_bvh4.rpf`: earliest payload `0x340: == u1`.
- `core_restofworld.rpf`: earliest payload `0xAA0: == u1`.
- `shaders.rpf`: `53 47 44 35 (SGD5)` at `0x9000`.
- Final line: `Archives with a plaintext payload found: 19/22; earliest payload < u1: 0; earliest payload in [u1, u1+u3): 12`.

**V3. Nested RPF9 headers, all variants** (full 150 GB streamed scan, about 6 min):
```
python -B tools/doc_verify_rpf9.py nested --limit 3 --tsv D:\GTA6-work\T067\nested.tsv
```
Output summary:
- Per-archive lines, e.g. `levels.rpf: ... nested headers=2050 (0x1000-aligned 2037/2050; variants v4 x431, v5 x1498, v6 x64, v7 x1, v8 x56)`.
- `Total nested RPF9 headers [const_a & 0xFFF0FFFF == 0x7A00]: 4351 (0x1000-aligned absolute offset: 4308/4351; archives containing any: 17/22)`.
- `nested const_a: 0x00047A00 x2637, 0x00057A00 x1583, 0x00067A00 x67, 0x00077A00 x2, 0x00087A00 x62`.
- `nested key_id`: the 10 values listed under [Nested RPF9 archives](#nested-rpf9-archives).
- `nested version_flags: 0x00090F01 x3625, 0x00090F02 x726`.
- `nested +0x30 == 10 00 00 00 + 12x 00: 2637/4351`.
- `const_b - (+0x30) by variant: v4:0x140 x2637, v5:0x140 x1583, v6:0x160 x2, ... (64 distinct v6 values) ..., v7:0x140 x2, v8:0x140 x62`.
- `nested +0x40..+0x5F identical to top-level prefix: 2884/4351 (first 16 bytes: 4351/4351)`.
- `2nd cipher block (+0x50, first 4 bytes) by variant: v4:fb9f7567 x2637, v5:b8cf2622 x1336, v5:fb9f7567 x247, v6:9b7bf4bd x67, v7:cc0fc398 x2, v8:b8cf2622 x62`.

The old count can be reproduced with the old filter: `python -B tools/doc_verify_rpf9.py nested --v4-only script.rpf data.rpf packs.rpf` → `Total nested RPF9 headers [v4 only (const_a 0x47A00, const_b 0x150)]: 96`. In the full scan, the 2,637 v4 headers are the ones the old filter counted.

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

**V6. `SGD5` shaders** (about 10 s):
```
python -B tools/rpf9_shaders.py --rpf D:\Games\GTA6\shaders.rpf summary
```
Output summary: `Data integrity: 392.62 MB intact, 0.00 MB zero-filled`; `Intact SGD5 shaders found: 26,503 (verified DXBC: 26,503, failed/truncated: 0)`.

**V7. Bink payloads in `movies.rpf`** (first 64 MB):
```
python -B tools/rpf9_scan.py movies D:\Games\GTA6\movies.rpf --limit 3 --max-mb 64
```
Output summary: first `KB2n` at `0x000007000` (2560x1440).

**V8. EOF trailer = `u3`:**
```
python -B tools/doc_verify_rpf9.py trailer
python -B tools/doc_verify_rpf9.py trailer --nested --limit 12 script.rpf pack/story000/story000_script.rpf packs.rpf anim.rpf pack/core_licenses/core_licenses_data.rpf pack/story000_bvh4/story000_bvh4.rpf appdata0.rpf
```
Output summary:
- First command: one row per archive (`u3`, `trailer_start`, alignment, entropy, `zero16`, zero-gap before, first 4 bytes), e.g. `levels.rpf 1D2E0 11BB304000 4K 7.999 0/7470 1325 911d8284`, `script.rpf 80 4282B0 16 6.598 0/8 0 b7da7c1d`. Last line: `Top-level: trailer [size-u3, size) has no all-zero 16-byte block: 22/22; trailer start alignment: 16 x12, 4K x10`.
- Second command: `script.rpf +0xC4000: u3=0x62B0 trailer 0x422000..0x4282B0 align=4K`; `packs.rpf +0x2D6000: u3=0x740 trailer 0x305000..0x305740 align=4K`; `story000_script.rpf +0x18000: u3=0x3E30 trailer 0x3123000..0x3126E30`. Last line: `Nested: archives tested 389; trailer has no zero 16-byte block: 388/389; trailer start alignment: 16 x130, 4K x252, odd x7`.

**V9. `[u2, u1)` per-entry width** (reads the V3 TSV, under 1 s):
```
python -B tools/doc_verify_rpf9.py entry-table --tsv D:\GTA6-work\T067\nested.tsv
```
Output summary:
- `Headers tested: 4373 (top-level 22, nested 4351)`.
- Per class/variant rows: `0x0001 v4 2423 2423 2423 2423`, `0x0001 v5 485 485 485 485`; every other class has `V fits` and `C fits` of 0 except `0x0002 v4` (1).
- `All: V fits 2909/4373, C fits 2909/4373, +0x2C == width_by_count(n) 4373/4373`.
- `Headers where the two rules predict different widths: 0`.

Without `--tsv`, the command re-runs the V3 scan first.

**V10. Payload census** (6 archives, 1.1 GB read, about 30 s):
```
python -B tools/rpf9_blob_map.py map appdata0.rpf script.rpf common.rpf textures.rpf shaders.rpf data.rpf --out D:\GTA6-work\T068\blobmap
```
Output summary (`blob_map.txt`, plus `blob_parts.tsv` and `blob_items.tsv`):
- Reconciliation rows (`archive depth entries G1 G2 G3 n-G2 end classes`): `appdata0` `+0x0 0 2 2 2 2 0 root opaque 2`; `common` `+0x0 0 418 1071 391 298 27 root zlib 276, opaque 114, text 1`; `textures` `+0x0 0 22 39 24 22 -2 root nested 20, opaque 2, zlib 2`; `shaders` `+0x0 0 3 11375 3 7170 0 root sgd5 2, zlib 1`; `data` `+0x0 0 699 2184 715 607 -16 root zlib 404, opaque 257, nested 41, zlib+raw 12, rsc-zlib 1`.
- `script`: `nested archives: 2; sum entries 1,014; sum G2 items 1,014; entries == G2 in 2/2; end method {'exact': 2}`; `textures`: `entries == G2 in 20/20`; `data`: `nested archives: 41; sum entries 22,376; sum G2 items 22,277; entries == G2 in 36/41; end method {'exact': 39, 'fused': 2}` and `Whole archive (root + all nested): entries 23,075; G2 items 22,992 ... = +83`.
- Opaque lines, e.g. `common`: `length % 16 == 0 (block walk): 114/114; last byte non-zero (trimmed length also % 16 == 0): 91/114`, `distinct byte values at positions 0..3 across parts: 27 30 76 82 (random expectation 92)`, `first 2 bytes shared by >1 part: 28 values covering 111/114 parts`; `data`: `136/324`, `70 76 156 170 (random expectation 184)`, `49 values covering 282/324 parts`.
- `zlib-headed parts that do not inflate`: `common` 2, `textures` 4, `data` 213.
- The `shaders.rpf` item row in `blob_items.tsv`: `0x10579000 137521483 zlib 4205 4K 275540780`.

**V11. Nested-end sensitivity:**
```
python -B tools/rpf9_blob_map.py map data.rpf --fused latest --tag data_latest --out D:\GTA6-work\T068\blobmap
python -B tools/rpf9_blob_map.py map data.rpf --fused earliest --tag data_earliest --out D:\GTA6-work\T068\blobmap
```
Root `n − G2`: latest +651, earliest −42 (auto −16). Whole archive `+83` in all three.

**V12. `packs.rpf` sample and the `zlib-bad` probe:**
```
python -B tools/rpf9_blob_map.py map packs.rpf --windows 32 --window-mb 8 --tag packs_sample --out D:\GTA6-work\T068\blobmap
python -B tools/rpf9_blob_map.py zbad common.rpf 0x212190 0x21BA50
```
- Sample: `zlib 7,299`, `opaque 70`, `rawchunk 22`, `nested 4`, `zlib-bad 1`; `first 4 bytes: 22 distinct over 70; shared: 03000000 x49`; `0x11dfd08f0 incorrect_data_check`. Reconciliation is not meaningful in sample mode.
- Probe: `0x212190: error (invalid bit length repeat) after 672 input B, 0x1477 output B; printable ratio of decoded prefix: min 1.00 over 11 x 512 B` and `0x21ba50: eof after 2,981 input B, 0x1164b output B; adler MISMATCH; printable ratio ...: min 1.00 over 140 x 512 B`. The second piece decodes to more than `0x10000` B, which a valid 64 KiB piece cannot do.
- Cross-checks: `doc_verify_rpf9.py zlib-scan common.rpf` gives 954 intact streams (= the 954 `zlib` parts); `doc_verify_rpf9.py nested script.rpf textures.rpf data.rpf --limit 0` gives 2 / 20 / 41 nested headers.

---

## Open questions

- What the EOF trailer is (signature, digest table, or encrypted secondary index), and whether it is checked at mount or on file read. If it is an integrity block, in-place payload edits may fail validation.
- The record layout of `[u2, u1)` in classes `0x0002`–`0x0008`, which do not fit `align16(n × k)`.
- What v5–v8 change, what `+0x30` sizes, and why v6 breaks the `const_b = +0x30 + 0x140` tie.
- The `entry_count` cut-off for `w = 2` (255 vs 256 entries); no archive in this build has 255 or 256 entries.
- Why 43 nested headers sit at offsets that are not 4 KB-aligned, for example `core_restofworld.rpf +0xAA0`, exactly at `u1`.
- What the `common` +27 and `data` +83 surplus entries are (directories, shared payloads, zero-length files). `data +0x964000` is the best place to test sharing.
- Why opaque payloads share 2-byte prefixes and often end with zero bytes inside their last 16-byte block (stream-like mode, partial-block encryption, or a compressed format).
- What the 219 `zlib-bad` pieces are: partial encryption of selected 64 KiB pieces, or damage in this dump. Comparing the PS5 dump's matching files would decide it.
- Mixed files in the `textures` root (opaque head + zlib pieces), which G2 does not join; and the nested-end rule for archives whose trailer is fused (`data +0x120D7000`, `u3 = 0x250`).
