# Vehicle Handling (RAGE 9): data model, source entry and patchability

Hub doc for GTA VI vehicle handling. It covers the handling data model, the archive entry the data comes from, how a data-patch mod could override one field, which integrity layers cover the data, and a worked byte-level example (`zion2` `BasePhysics.fMass`). Per-component field maps live in the component docs linked from §1.2.

> **Tools:** [`tools/handling_inspect.py`](../tools/handling_inspect.py) (records, components, field values) and [`tools/handling_patch_locate.py`](../tools/handling_patch_locate.py) (T056: stream table, storage facts, `locate`, `patch-plan`, `integrity`, `find-copies`). Both are read-only. `handling_patch_locate.py` writes no files at all; `patch-plan` works on an in-memory copy.
> **Scope:** format description only. Nothing here was loaded into the game. The RPF9 TOC is encrypted and is not decrypted here ([rpf9.md](rpf9.md)). No signature or encryption layer is analysed beyond noting that it exists.

---

## 1. Overview

### 1.1 Data model

The handling catalog is **one RAGE 9 PSO** ([pso_rage9.md](pso_rage9.md)) at `data.rpf @ 0x1C35B000`. Decompressed, it is 3,811,200 B with 199 structs, 120 blocks and 34 enums (V1).

```
root (block 62, struct 0xC182020B, 16 B)
  +0x00 atArray<POINTER64> 0xD7D2768D, count 1,097  -> block 7 (pointer block)
        each pointer -> one record in block 79
record (block 79, struct 0x90779A14, 72 B, 1,097 records, fixed size)
  +0x08 key     ATFINALHASHSTRING  joaat_lower(model name)
  +0x0C parent  ATFINALHASHSTRING  key of another record (0 = none)
  +0x10 HandlingData  atVector<POINTER64> {u32 count, u32 capacity, u64 psoStructId} -> block 7
        each pointer -> one component instance
component instance (one block per component struct type, 60 blocks)
  BasePhysics 0xB4E0F8B0 (208 B), DrivetrainTraction 0xEDF48412 (528 B), ...
  may contain inline structs or atArrays of nested structs (e.g. Suspension inside 0xC746F5ED)
```

Storage facts (V2, `storage`):
- Records are fixed-size: 72 B each, all in block 79 (its size is an exact multiple of 72). The root's atArray holds 1,097 pointers, and 1,097/1,097 point at a record.
- Only `+0x08`, `+0x0C` and `+0x10..+0x1F` are named schema members. The other 48 B per record (`+0x00..+0x07`, `+0x20..+0x47`) are zero in 1,097/1,097 records. **Hypothesis:** they are runtime-only fields (`+0x00` = vtable slot).
- Components are **not** inline in the record. They are reached through `psoStructId` pointers (`POINTER64` elements of `HandlingData`). The pointer arrays of all records and the root's record-pointer array share block 7 (type `0x00000007`).
- 3,481 component pointers point at 3,481 distinct instances, so no instance is shared between two records' own arrays. All 60 component blocks hold one struct type each.
- 1,097 records have 1,096 unique keys. 624 records have a non-zero parent, and all 624 parents exist as records. 63 records carry no components (V3).

**Parent inheritance (Hypothesis).** A record with a parent carries only some components. `handling_inspect.py --inherit` fills the rest from the parent chain: a component of struct S on the child replaces the parent's S, and other parent components are added. This matches the data (e.g. `zion2` has 7 own components and inherits more through records #198, #41, #3 and #5; V4), but it has not been checked against the game. For patching it matters: a parent's component instance is used by every child that does not override it. Record #3 (`CAR`) component `0x70317F27` is referenced by 1 record directly and by 319 more through inheritance (V5).

### 1.2 Component table

All 60 top-level component struct types (V3, `components`). *Records* = records whose own `HandlingData` array contains the type (without `--inherit`). Each record carries a type at most once: the column sums to 3,481, the pointer count in §1.1. *Named* = members with a name from a layout file or `hash_resolver`, so this column depends on the local hash cache. Labels come from `tools/handling_layouts/*.json`; `–` = no label yet.

| Struct | Label | Size (B) | Members | Named | Records | Doc |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| `0xB4E0F8B0` | BasePhysics | 208 | 24 | 14 | 388 | [vehicle_handling_basephysics.md](vehicle_handling_basephysics.md) |
| `0xEDF48412` | DrivetrainTraction | 528 | 100 | 6 | 336 | [vehicle_handling_drivetrain.md](vehicle_handling_drivetrain.md) (in progress, T052) |
| `0x88D3A1A3` | EngineFluids | 352 | 48 | 1 | 328 | – |
| `0xC746F5ED` | – (holds the `Suspension` atArray) | 72 | 12 | 1 | 308 | [vehicle_handling_suspension_damage.md](vehicle_handling_suspension_damage.md) (in progress, T054) |
| `0x6FDD2F18` | – | 248 | 53 | 3 | 278 | – |
| `0x82173B9E` | – | 56 | 1 | 0 | 238 | – |
| `0x634DEA4C` | – | 24 | 2 | 0 | 220 | – |
| `0x97EA49B0` | – | 24 | 3 | 0 | 181 | – |
| `0xE6CE26EA` | – | 24 | 2 | 1 | 174 | – |
| `0x0DA11ED9` | TopSpeed | 40 | 8 | 1 | 125 | – |
| `0xD60B2CF7` | – | 24 | 2 | 0 | 117 | – |
| `0x70317F27` | – | 48 | 9 | 3 | 109 | – |
| `0x0D1B158A` | – | 464 | 48 | 0 | 104 | – |
| `0x20FCCD1C` | – | 288 | 22 | 1 | 52 | – |
| `0x8E179807` | – | 928 | 35 | 0 | 46 | – |
| `0x11FAC1E2` | – | 40 | 8 | 0 | 45 | – |
| `0x76C01D33` | – | 256 | 14 | 0 | 40 | – |
| `0x53C1E998` | BikeHandling | 168 | 40 | 17 | 39 | [vehicle_handling_bike_flying.md](vehicle_handling_bike_flying.md) (in progress, T055) |
| `0x38598D33` | – | 80 | 11 | 0 | 37 | – |
| `0xF162038F` | – (`FlyingHandling` inline) | 352 | 7 | 1 | 33 | [vehicle_handling_bike_flying.md](vehicle_handling_bike_flying.md) (in progress, T055) |
| `0x32EE0B63` | – | 40 | 6 | 0 | 30 | – |
| `0x28EED199` | – | 144 | 34 | 1 | 23 | – |
| `0x63CE6A7B` | – | 104 | 14 | 0 | 21 | – |
| `0x400A266A` | – | 144 | 19 | 0 | 20 | – |
| `0x2E6CB6A6` | – | 24 | 3 | 0 | 16 | – |
| `0x11122ACC` | – | 32 | 5 | 0 | 15 | – |
| `0x0671F6ED` | – | 104 | 22 | 0 | 15 | – |
| `0x7998E78D` | – | 80 | 13 | 2 | 14 | – |
| `0x7475B8EA` | Damage | 40 | 7 | 6 | 10 | [vehicle_handling_suspension_damage.md](vehicle_handling_suspension_damage.md) (in progress, T054) |
| `0x6DD43925` | – | 720 | 16 | 0 | 10 | – |
| `0x1DE29048` | – | 40 | 7 | 0 | 10 | – |
| `0x5ED163EA` | – | 72 | 11 | 4 | 9 | – |
| `0x1E4D355C` | – | 16 | 2 | 0 | 9 | – |
| `0xA63C3811` | – | 32 | 5 | 1 | 9 | – |
| `0x986DF8D9` | – | 144 | 8 | 0 | 8 | – |
| `0xABA6FF99` | – | 80 | 8 | 0 | 8 | – |
| `0x34A5584C` | – | 48 | 9 | 4 | 5 | – |
| `0x6375C236` | – | 104 | 17 | 0 | 5 | – |
| `0xAC3E2823` | – | 72 | 15 | 0 | 5 | – |
| `0x13647D02` | – | 40 | 7 | 0 | 5 | – |
| `0xDD59A158` | – | 64 | 7 | 0 | 4 | – |
| `0x84032B5D` | – | 128 | 3 | 0 | 4 | – |
| `0x0522570E` | – | 200 | 1 | 0 | 3 | – |
| `0x42673D59` | – | 56 | 11 | 0 | 2 | – |
| `0x54E51533` | – | 24 | 4 | 0 | 2 | – |
| `0x6D93D6A0` | – | 200 | 1 | 0 | 2 | – |
| `0x54F1B9DB` | – | 32 | 5 | 0 | 2 | – |
| `0x6BBB5D79` | – (`FlyingHandling` inline) | 192 | 4 | 0 | 2 | [vehicle_handling_bike_flying.md](vehicle_handling_bike_flying.md) (in progress, T055) |
| `0xEAE53D4D` | – | 88 | 2 | 0 | 2 | – |
| `0x65091873` | – | 192 | 46 | 0 | 2 | – |
| `0x79996626` | – | 200 | 1 | 0 | 2 | – |
| `0x1802629D` | – | 24 | 3 | 3 | 1 | – |
| `0xE682D75E` | – | 24 | 3 | 0 | 1 | – |
| `0x8E40FA15` | – | 16 | 1 | 0 | 1 | – |
| `0x648522CA` | – | 16 | 2 | 0 | 1 | – |
| `0xFBB11574` | – | 24 | 3 | 0 | 1 | – |
| `0x1EF0010A` | – | 24 | 3 | 0 | 1 | – |
| `0x556F35F5` | – | 32 | 1 | 0 | 1 | – |
| `0x59CC72B8` | – | 56 | 6 | 1 | 1 | – |
| `0x5B559B3F` | – | 200 | 1 | 0 | 1 | – |

Nested structs with their own docs: `Suspension` `0xBDAF2DC0` (240 B, 49 members, 308 records, inside `0xC746F5ED`) and `FlyingHandling` `0x6D59C63D` (160 B, 30 members, 34 records, inside `0xF162038F` / `0x6BBB5D79`). `components` lists all 92 nested struct types.

Related: [vehicle_runtime_handling.md](vehicle_runtime_handling.md) (where the running game keeps this data, T057), [vehicle_shatter_and_tuning.md §4](vehicle_shatter_and_tuning.md) (`.yft` ↔ handling cross-links).

---

## 2. Layout

### 2.1 Source entry: `data.rpf @ 0x1C35B000`

| Property | Value | Source |
| :--- | :--- | :--- |
| Archive | `data.rpf` (game root; `key_id 0xD5C19F6B`, see [rpf9.md](rpf9.md)) | – |
| Entry start | `0x1C35B000`, 4 KiB aligned. The first zlib stream starts at entry `+0x0`. There is **no** 16-byte zero RSC placeholder, so this is a plain compressed file entry and not a `#rsc`-style resource ([rage9_resources_pso.md §1](rage9_resources_pso.md)) | V1 |
| Compression | 59 independent zlib streams (`78 DA`, each with its own Adler-32). 58 inflate to exactly `0x10000` B and the last to 10,112 B. Each next stream starts at the next 16-byte boundary; the padding is zero in 59/59 cases (426 B in total) | V1 |
| Compressed span | `0x1C35B000..0x1C3952B6` = 238,262 B (237,836 B of zlib data + 426 B padding), ratio 16.0 | V1 |
| Uncompressed size | 3,811,200 B = `CHKS.total_size` | V1, V7 |
| Slack after the last stream | 3,418 zero bytes up to the next non-zero byte at `0x1C396010`. The next entry starts at the 4 KiB page `0x1C396000` with a 16-byte zero placeholder, so it is a resource. The entry's slot `0x1C35B000..0x1C396000` is 241,664 B (`0x3B000`) | V1 |
| TOC entry (name, path hash, flags, offset/size fields) | **Not readable.** The RPF9 TOC at `+0x40` is encrypted ([rpf9.md](rpf9.md)). The entry name, its flags and its stored compressed and uncompressed sizes cannot be read from plaintext, and this doc does not try | – |
| Chunk table | None in plaintext. A reader finds the streams by inflating them in sequence (that is how `hash_resolver.reassemble_pso_at` and `handling_patch_locate.walk_streams` do it). **Hypothesis:** the game takes the 64 KiB piece size and the compressed size from the encrypted TOC entry | – |

Stream table (V1 prints all 59 rows). The rows that matter for the worked example:

| Stream | Archive offset | Comp (B) | Slot (B) | Inflated PSO range |
| ---: | :--- | ---: | ---: | :--- |
| #0 | `0x1C35B000` | 7,503 | 7,504 | `0x000000..0x010000` |
| #4 | `0x1C361A50` | 8,968 | 8,976 | `0x040000..0x050000` |
| #42 | `0x1C371D70` | 5,495 | 5,504 | `0x2A0000..0x2B0000` |
| #58 | `0x1C392B40` | 10,102 | 10,112 | `0x3A0000..0x3A2780` |

### 2.2 Decompressed PSO sections

| Section | PSO offset | Size (B) |
| :--- | :--- | ---: |
| `PSIN` | `0x000000` | 3,729,056 |
| `LSCH` | `0x38E6A0` | 34,472 |
| `LENM` | `0x396D48` | 6,472 |
| `LSNS` | `0x398690` | 41,084 |
| `LGID` | `0x3A270C` | 8 (empty) |
| `LRSC` | `0x3A2714` | 88 (`PRD0`, version 122, root id 62) |
| `CHKS` | `0x3A276C` | 20 |

Block data offsets follow [pso_rage9.md §3](pso_rage9.md): block 1 data starts at `PSIN + 8 + 16 × 120 + 8`, and each block is padded to 16 B. `handling_patch_locate.block_offsets` computes them, and the locator compares every block's bytes at that offset with the parsed block and stops on a mismatch.

### 2.3 Record (`0x90779A14`, 72 B)

| Offset | Size | Type | Field | Notes |
| :--- | ---: | :--- | :--- | :--- |
| `+0x00` | 8 | – | (not a schema field) | Zero on disk in 1,097/1,097. The schema's anonymous `POINTER64` at `+0x00` is only the element template of `HandlingData` (member index 2) |
| `+0x08` | 4 | `ATFINALHASHSTRING` | key `0x93DB5464` | `joaat_lower(model)` |
| `+0x0C` | 4 | `ATFINALHASHSTRING` | parent `0x49A01A86` | 0 = none |
| `+0x10` | 16 | `ARRAY_ATVECTOR` | `HandlingData` `0x41C8DEC7` | `u32 count, u32 capacity, u64 psoStructId` → `POINTER64[count]` in block 7 |
| `+0x20` | 40 | – | (not a schema field) | Zero on disk in 1,097/1,097 |

---

## 3. Field semantics: overriding a handling value

### 3.1 Option (a): byte patch of the archive copy

What is **verified** (V1, V2, V6):
- A scalar edit (e.g. one `FLOAT`) changes **no sizes**. Records are fixed-size (72 B), components are fixed-size instances in per-type blocks, and all references are `psoStructId` (block, offset) pairs. Overwriting 4 bytes in place keeps every block size, offset, pointer and `CHKS.total_size` (3,811,200 B) valid, and the patched PSO re-parses (`patch-plan`: `re-parse ok: True`).
- The bytes are **not** stored in the archive as-is. They sit inside one deflate stream, so the patch cannot be a byte poke into `data.rpf`. The 64 KiB stream holding the field must be recompressed (§4 has the example: stream #42).
- The original encoder is **not** Python's zlib. 0/59 streams are reproduced byte-exactly under any of 40 settings (level 0–9 × memLevel 8/9 × default/filtered strategy). At level 9, Python's output is 247,123 B against the original 237,836 B (9,287 B larger), and only 8/59 streams would fit their original 16-byte-aligned slots (`chunks --recompress-check`).
- For the worked example (`zion2` `fMass` 1710 → 2000), stream #42 recompresses to 5,760 B, but its slot is 5,504 B, so it does not fit. Recompressing the whole entry at level 9 gives 247,616 B, more than the 241,664 B entry slot (`patch-plan`).

So an in-place patch would have to move later streams, or grow the entry past its 4 KiB slot. Either way the entry's compressed size, and possibly its offset, change. Those values live in the encrypted TOC, so this route ends at the TOC, and this doc goes no further.

**Hypothesis:** a stronger deflate encoder could make a patched stream fit its own slot. Then only the 64 KiB piece would change and no size anywhere would move. This is untested. Whether the game re-validates anything over the entry (see §3.4) is also unknown.

### 3.2 Option (b): replacement file through the VFS / pack mechanism

What is **verified** (V8, V9, V10):
- No VFS path for the handling data is known. The exe's `.rdata` holds only 2 strings matching `handling`: `common:/data/ai/DefaultVehicleAiHandlingEntry` (AI driving data) and `api-ms-win-core-errorhandling-l1-1-0.dll`. No `:/…vehicle…` data path names handling.
- No content change set registers it. The 4-archive content-XML scan ([modding_vfs_architecture.md §3](modding_vfs_architecture.md)) has 117 `<fileType>` values and 1,066 entries, and none contains `HANDL`. All 665 `handling` substrings in `common.rpf` XML text are rating/group/surface tokens: `fHandlingRating` 374, `handlingGroup` 194 and `HANDLING_*` surface names 97. The 10 intact XMLs in `data.rpf` contain `handling` 0 times.
- No other copy exists in the archives scanned (§5 V11): 13 archives, 25.79 GiB, 11,618 zlib streams inflating to a `PSIN` header, and exactly 1 block-directory hit for `0x90779A14` / `0xC182020B`, the entry itself. There is no pack- or DLC-level handling override to copy from.

**Hypothesis:** a replacement would have to be a pack (`pack/<name>/<name>.rpf` mounted through `%s_platform:/`, [modding_vfs_architecture.md §5](modding_vfs_architecture.md)) carrying a file at the same VFS path as this entry, plus a content change set entry of whatever data-file type loads it. The path and the type are both unknown, because the entry name sits in the encrypted TOC and the exe holds no plaintext path for it (**Hypothesis:** the path is hashed or built at run time). Producing a mountable RPF9 also means writing an RPF9 TOC, which is encrypted, so this route is blocked for the same reason as (a). Not pursued.

### 3.3 Option (c): runtime memory edit

See [vehicle_runtime_handling.md](vehicle_runtime_handling.md) (T057). The PSO struct hashes of the record and the components each appear once in the exe, in parser descriptors. The runtime components keep the PSO offsets (`BasePhysics +0x08 = fMass`) with a vtable at `+0x00`. There is a model-level record array and a per-entity component set. All of this is **Hypothesis** until the live session (board row T061). The PSO offsets in §4 are the on-disk layout. At runtime only the component-relative offset (`+0x08`) carries over, not the PSO offset.

### 3.4 Integrity layers

| Layer | What exists | Size / location | Status |
| :--- | :--- | :--- | :--- |
| zlib Adler-32 | One trailer per stream | 4 B × 59 = 236 B | Verified 59/59 (V1). Plain checksum. Any zlib encoder writes it, so recompressing regenerates it |
| PSO `CHKS` | `total_size`, `checksum`, tag `zppp` (big-endian) | 20 B at PSO `0x3A276C`: `43 48 4B 53 00 00 00 14 00 3A 27 80 41 BA 4E EC 7A 70 70 70` | `total_size` = 3,811,200 = decompressed size (V7). `checksum = 0x41BA4EEC`: the algorithm is **unknown**. 90 candidates (CRC-32, CRC-32C, CRC-32/BZIP2, Adler-32, JOAAT, FNV-1a32; plain, inverted and byte-swapped; over 5 byte ranges) give 0 matches (V7). **Hypothesis:** a 32-bit content checksum; whether the game checks it is unknown. A value patch leaves `total_size` valid but would leave a content checksum stale |
| PSO `LRSC` | `PRD0` header, version 122, root id 62, counts | 88 B at PSO `0x3A2714` | No hash field ([pso_rage9.md §2](pso_rage9.md)). Unchanged by a value patch |
| PSO `LSNS` | Namespace string blobs, high-entropy, 16 B-aligned ([pso_rage9.md §6](pso_rage9.md)) | 41,084 B at PSO `0x398690` | Not known to be an integrity field. Untouched by a value patch. Not analysed |
| RPF9 header | 64 B plaintext: sizes, `archive_id`, `key_id`, flags | `data.rpf +0x00..+0x3F` | No per-entry hash or CRC field ([rpf9.md](rpf9.md)) |
| RPF9 TOC entry | Name, flags, offset and size fields, and possibly a hash | Encrypted, `+0x40..` | **Exists but unreadable.** Not analysed (scope) |
| GDK package | The local dump is an extracted file tree. It has no `AppxBlockMap.xml`, `AppxSignature.p7x`, `.p7x`, `.cat` or title `.xvd`/`.xvc`; the only `.xvd` is `gameos.xvd` (**Hypothesis:** the title's OS image, from its name) (V12) | – | **Hypothesis:** retail Xbox packages are integrity-protected at package level (outside knowledge, not checked). Out of scope: not analysed |

---

## 4. Worked example: `zion2` `BasePhysics.fMass` = 1710.0

Command (V4): `python -B tools/handling_patch_locate.py locate --model zion2 --field BasePhysics.fMass`

| Step | Value |
| :--- | :--- |
| Record | `#466`, key `0xB8E2AE18` = `joaat_lower("zion2")`, parent `0xF5A200C0` |
| Record bytes | PSO `0x2BD440..0x2BD488` (block 79). First 32 B: `00 00 00 00 00 00 00 00 18 AE E2 B8 C0 00 A2 F5 07 00 00 00 07 00 00 00 07 00 00 FB 05 00 00 00` |
| `HandlingData` (`+0x10`) | count 7, capacity 7, `psoStructId 0x5FB000007` → block 7 `+0x5FB0` = PSO `0x368D0` |
| Element `[0]` | at PSO `0x368D0`: `psoStructId 0xCA5000041` → block 65 (`BasePhysics`) `+0xCA50` |
| Component | `BasePhysics` instance at PSO `0x2A61D0` (block 65 data starts at PSO `0x299780`). It is referenced by 1 record directly and inherited by 0 others |
| Field | `fMass` (`0x23762435`, `FLOAT`) at component `+0x08` |
| **PSO byte range** | **`0x2A61D8..0x2A61DC`** (4 B): `00 C0 D5 44` = 1710.0 |
| Archive location | `data.rpf` zlib stream **#42** at `0x1C371D70` (5,495 B compressed, slot 5,504 B, so stream #43 starts at `0x1C3732F0`). It inflates to PSO `0x2A0000..0x2B0000`, and the field is at `+0x61D8` of that stream's output. Deflate is a bit stream, so there is no fixed compressed byte for the field: a patch rewrites the whole stream |
| Patch plan (in memory) | `--value 2000` → `00 00 FA 44`. Size unchanged, re-parse ok. Python zlib level 9 makes the stream 5,760 B, which does not fit the 5,504 B slot (V6) |

The same command takes any `COMPONENT.FIELD` that `handling_inspect.py` accepts, including vector lanes. For example, `--field BasePhysics.CentreOfMassOffset.z` gives PSO `0x2A61F8..0x2A61FC` = `C3 F5 28 3E` (0.165) in the same stream (V4).

---

## For fireball-mods

*Filled by T058.*

---

## 5. Verification

Run from the repo root with the game at `D:\Games\GTA6` (or `--game-dir` / env `GTA6_DIR`). All commands are read-only. `handling_patch_locate.py` writes nothing. `doc_verify_rpf9.py zlib-scan` writes a TSV only when `--out` is given.

```powershell
# V1 (§1.1, §2.1, §2.2, §3.4): stream table (59 rows), "59 zlib streams (58 x 0x10000 B + last 10112 B); inflated 3811200 B;
#     compressed span 0x1C35B000..0x1C3952B6 = 238262 B (ratio 16.00)"; "stream starts 16-byte aligned: 59/59; padding all zero: 59/59;
#     adler32 ok: 59/59; padding bytes total 426"; "entry start 0x1C35B000 is 4 KiB aligned; first stream at entry +0x0";
#     "zero slack after last stream: 3418 B (next non-zero byte 0x1C396010, entry slot ... = 241664 B)";
#     sections PSIN@0x0+3729056, LSCH@0x38E6A0+34472, LENM@0x396D48+6472, LSNS@0x398690+41084, LGID@0x3A270C+8, LRSC@0x3A2714+88,
#     CHKS@0x3A276C+20; "root id 62 (struct 0xC182020B), 199 structs, 120 blocks, 34 enums"
python -B tools/handling_patch_locate.py chunks

# V2 (§1.1, §2.3): root 0xC182020B block 62, root_member 0xD7D2768D ARRAY_ATARRAY count 1097 -> block 7, root_pointers_to_records 1097/1097;
#     record_size 72, record_blocks [79], records 1097, record_blocks_whole_multiple 1/1, record_bytes_outside_named_members 48,
#     records_with_those_bytes_zero 1097/1097; ARRAY_ATVECTOR of POINTER64; pointer_array_blocks [7] type 0x00000007;
#     component_pointers 3481, component_instances 3481, instances_shared_by_2plus_records 0; component_blocks 60 (single struct 60/60)
python -B tools/handling_patch_locate.py storage

# V3 (§1.1, §1.2): "records 1097 (unique keys 1096) in block(s) [79]; with parent 624; parent present as record 624";
#     the 60 top-level rows of the table (size / mem / named / records); Suspension 240/49/308 inside 0xC746F5ED,
#     FlyingHandling 160/30/34 inside 0x6BBB5D79,0xF162038F; "top-level component types 60; nested struct types 120 (92 before T052 flattened maps);
#     records with no components 63". The "named" column depends on the local hash_resolver cache.
python -B tools/handling_inspect.py components

# V4 (§1.1, §4): worked example (record #466, sid 0x5FB000007 -> PSO 0x368D0, element [0] sid 0xCA5000041 -> block 65 +0xCA50,
#     component PSO 0x2A61D0, "referenced by 1 record(s) directly, 0 more via parent inheritance", PSO bytes 0x2A61D8..0x2A61DC
#     "00 C0 D5 44", stream #42 at 0x1C371D70 comp 5495 B slot 5504 B, PSO 0x2A0000..0x2B0000, field at +0x61D8);
#     vector lane: 0x2A61F8..0x2A61FC "C3 F5 28 3E"; zion2 --inherit: 7 own components + inherited from #198, #41, #3, #5
python -B tools/handling_patch_locate.py locate --model zion2 --field BasePhysics.fMass
python -B tools/handling_patch_locate.py locate --model zion2 --field BasePhysics.CentreOfMassOffset.z
python -B tools/handling_inspect.py dump --model zion2 --inherit

# V5 (§1.1): record #3 key 0x69697274 component 0x70317F27 "referenced by 1 record(s) directly, 319 more via parent inheritance"
python -B tools/handling_patch_locate.py locate --index 3 --field 0x70317F27.+0x08

# V6 (§3.1, §4): "recompress check: 40 Python zlib settings ...; best byte-exact match 0/59 streams";
#     "Python zlib level 9: total 247123 B vs original 237836 B; streams fitting their original slot: 8/59"
python -B tools/handling_patch_locate.py chunks --summary --recompress-check
#     "00 C0 D5 44 -> 00 00 FA 44"; "decompressed size unchanged: 3811200 B; ... re-parse ok: True";
#     "stream #42: original comp 5495 B, slot 5504 B; Python zlib level 9: unpatched 5761 B, patched 5760 B -> fits slot: False";
#     "whole entry recompressed (all streams, align16): 247616 B vs entry slot 241664 B -> fits: False"
python -B tools/handling_patch_locate.py patch-plan --model zion2 --field BasePhysics.fMass --value 2000

# V7 (§3.4): CHKS bytes "43 48 4B 53 00 00 00 14 00 3A 27 80 41 BA 4E EC 7A 70 70 70"; "total_size 3811200 (== decompressed size
#     3811200: True); checksum 0x41BA4EEC; tag 'zppp'"; LRSC "PRD0 version 122 root 62"; "zlib Adler-32 trailers: 59/59 match
#     (4 B per stream, 236 B total)"; "CHKS checksum candidates: 90 tried (adler32, crc32, crc32_bzip2, crc32c, fnv1a32, joaat; ...;
#     5 byte ranges): 0 match"  (--slow adds the pure-Python algorithms; about 15 s)
python -B tools/handling_patch_locate.py integrity --slow

# V8 (§3.2): "Matches for /(?i)handling/: 2" = common:/data/ai/DefaultVehicleAiHandlingEntry, api-ms-win-core-errorhandling-l1-1-0.dll;
#     second grep: 3 matches, all common:/data/ai/... (DefaultVehicleAiHandlingEntry, VehicleDrivingStyles, vehicleAI/ParkingSplineData)
python -B tools/exe_addrmap.py strings --grep "(?i)handling" --out D:\GTA6-work\T056\addrmap
python -B tools/exe_addrmap.py strings --grep "(?i)(:/.*vehicle|vehicle.*\.(meta|xml|pso))" --out D:\GTA6-work\T056\addrmap

# V9 (§3.2): "117 unique, 1066 total entries"; no line of the output contains "HANDL" (Select-String count 0)
python -B tools/vfs_map.py datafile-types --limit 0 | Select-String -Pattern "handl" | Measure-Object
# substring counts in common.rpf XML: handling 665 = fHandlingRating 374 + handlingGroup 194 + HANDLING_ 97
python -B tools/doc_verify_rpf9.py zlib-scan common.rpf --grep handling --grep fHandlingRating --grep handlingGroup --grep HANDLING_ --top 1

# V10 (§3.2): data.rpf "intact XML=10"; "substring 'handling' in intact XML text: 0"
python -B tools/doc_verify_rpf9.py zlib-scan data.rpf --grep handling --top 1

# V11 (§3.2, "Other copies"): 11-archive default set plus packs.rpf and story000.rpf, one sequential reader (about 2 min).
#     data.rpf "PSIN PSOs zlib 2281, raw 0; directory hits 1" / "0x1C35B000 zlib blocks 120 PSIN 3729056 B hashes 0x90779A14, 0xC182020B";
#     PSIN zlib counts: common 0, script 1012, appdata0 0, core_licenses_data 0, core_restofworld 6, core_restofworld001 0,
#     shared_minigame000 73, story000_script 2309, story000_bvh4 0, story000_restofworld 3, packs 586, story000 5348 (0 hits each);
#     "total: 13 archive(s) scanned, 26,413.7 MiB (25.79 GiB); PSIN PSOs zlib 11618, raw 0; directory hits for 0x90779A14, 0xC182020B: 1"
#     (the default set alone, without --extra, takes about 10 s)
python -B tools/handling_patch_locate.py find-copies --extra packs.rpf --extra pack/story000/story000.rpf

# V12 (§3.4): package signature/hash files in the dump: prints "1 ['...\gameos.xvd']"
python -B -c "import os;g=os.environ.get('GTA6_DIR',r'D:\Games\GTA6');n=[os.path.join(r,f) for r,_,fs in os.walk(g) for f in fs if f.lower() in ('appxblockmap.xml','appxsignature.p7x') or f.lower().endswith(('.p7x','.cat','.xvd','.xvc'))];print(len(n),n)"

# Offline tests (no game needed): synthetic PSO serializer + multi-stream archive; "Ran 12 tests ... OK"
python -B -m unittest tests.test_handling_patch_locate
```

**Other copies: archive choice for V11.** The scan inflates the first 32 KiB of every `78 DA` candidate and also looks for raw `PSIN` headers. A hit means the `PSIN` block directory names the record struct `0x90779A14` or the root `0xC182020B`. Scanned: every top-level and pack archive that holds metadata PSOs and is under 2 GiB, plus `packs.rpf` (4.5 GiB) and `pack/story000/story000.rpf` (18.6 GiB, the story content pack, the most likely place for an override). Not scanned, to keep the load bounded on a machine that has crashed under parallel I/O: `levels.rpf` (76 GB world data), `audio.rpf`, `movies.rpf`, `anim.rpf`, `navmeshes.rpf`, `textures.rpf`, `shaders.rpf` and the two `*_bvh4` geometry packs. **Hypothesis:** they hold no handling copy, since their content types (world geometry, audio, video, animation, navmesh, textures, shaders, BVH) are not vehicle metadata. A hit would show up with `find-copies --rpf <archive>`.

## 6. Open questions

- The RPF9 TOC entry for `0x1C35B000`: its name/VFS path, flags, stored sizes and any per-entry hash. It is encrypted, so out of scope here.
- Which data-file type and content change set load the handling PSO. No plaintext registration was found (V8–V10).
- The `CHKS` checksum algorithm (90 common candidates fail, V7), and whether the game verifies it at load.
- Whether the game's loader needs each 64 KiB stream to stay in its original slot, or recomputes stream positions from the TOC sizes.
- Parent-chain inheritance semantics (§1.1, **Hypothesis**), and what the 40 zero bytes at record `+0x20..+0x47` hold at runtime.
- Names for the 53 unlabelled top-level component types (§1.2). T052–T055 cover the labelled ones.
