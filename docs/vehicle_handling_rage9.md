# Vehicle Handling (RAGE 9): data model, source entry and patchability

Hub doc for GTA VI vehicle handling. It covers the handling data model, the archive entry the data comes from, how a data-patch mod could override one field, which integrity layers cover the data, and a worked byte-level example (`zion2` `ChassisHandlingData.fMass`, old label `BasePhysics`). Per-component field maps live in the component docs linked from §1.2. §5 (**For fireball-mods**) is the tuner summary: the first fields to expose with their shipped ranges, how a preset is applied, and the status of the runtime pointer chain.

> **Tools:** [`tools/handling_inspect.py`](../tools/handling_inspect.py) (records, components, field values) and [`tools/handling_patch_locate.py`](../tools/handling_patch_locate.py) (T056: stream table, storage facts, `locate`, `patch-plan`, `integrity`, `find-copies`). Both are read-only. `handling_patch_locate.py` writes no files at all; `patch-plan` works on an in-memory copy.
> **Scope:** format description only. Nothing here was loaded into the game. The RPF9 TOC is encrypted and is not decrypted here ([rpf9.md](rpf9.md)). No signature or encryption layer is analysed beyond noting that it exists.

---

## 1. Overview

### 1.1 Data model

The handling catalog is **one RAGE 9 PSO** ([pso_rage9.md](pso_rage9.md)) at `data.rpf @ 0x1C35B000`. Decompressed, it is 3,811,200 B with 199 structs, 120 blocks and 34 enums (V1).

```
root (block 62, struct 0xC182020B = CHandlingDataList, 16 B)
  +0x00 atArray<POINTER64> 0xD7D2768D, count 1,097  -> block 7 (pointer block)
        each pointer -> one record in block 79
record (block 79, struct 0x90779A14 = CHandlingEntry, 72 B, 1,097 records, fixed size)
  +0x08 key     ATFINALHASHSTRING  joaat_lower(model name)
  +0x0C parent  ATFINALHASHSTRING  key of another record (0 = none)
  +0x10 HandlingData  atVector<POINTER64> {u32 count, u32 capacity, u64 psoStructId} -> block 7
        each pointer -> one component instance
component instance (one block per component struct type, 60 blocks)
  ChassisHandlingData 0xB4E0F8B0 (208 B), WheelsHandlingData 0xEDF48412 (528 B), ...
  may contain inline structs or atArrays of nested structs
  (e.g. SuspensionInfo 0xBDAF2DC0 elements inside SuspensionHandlingData 0xC746F5ED)
```

**Struct names (T054, T062, V13).** Struct name hashes in this PSO are `joaat_lit` of the class name, like the member hashes. 25 of the struct labels that `handling_inspect.py` prints are hash-confirmed (`joaat_lit(label)` = struct hash): 20 top-level components (§1.2) and 5 nested structs (`SuspensionInfo`, `VehicleDifferentialInfo`, `CEngineDamageData`, `PlaneParts`, `BendingPart`). The root and record names also match: `CHandlingDataList` = `0xC182020B`, `CHandlingEntry` = `0x90779A14`. 7 labels are descriptive only (`TyreData`, `FlyingHandling`, `VerticalFlyingHandling`, `WheelVisualBones`, `WheelBoneSet`, `SuspensionBoneEntry`, `PlanePartBone`). Of those, `0x6BBB5D79` does match `joaat_lit('VerticalFlyingHandlingData')` (a single candidate: expected chance 199 / 2^32, about 5e-8); the tool label lacks the `Data` suffix (follow-up). The old labels (`BasePhysics`, `DrivetrainTraction`, `Transmission`, `EngineFluids`, `TopSpeed`, `Suspension`, `Damage`, `BikeHandling`, `AircraftHandling`, `Differential`) stay valid as aliases in every `--field` / `--component` argument.

Storage facts (V2, `storage`):
- Records are fixed-size: 72 B each, all in block 79 (its size is an exact multiple of 72). The root's atArray holds 1,097 pointers, and 1,097/1,097 point at a record.
- Only `+0x08`, `+0x0C` and `+0x10..+0x1F` are named schema members. The other 48 B per record (`+0x00..+0x07`, `+0x20..+0x47`) are zero in 1,097/1,097 records. **Hypothesis:** they are runtime-only fields (`+0x00` = vtable slot).
- Components are **not** inline in the record. They are reached through `psoStructId` pointers (`POINTER64` elements of `HandlingData`). The pointer arrays of all records and the root's record-pointer array share block 7 (type `0x00000007`).
- 3,481 component pointers point at 3,481 distinct instances, so no instance is shared between two records' own arrays. All 60 component blocks hold one struct type each.
- 1,097 records have 1,096 unique keys. 624 records have a non-zero parent, and all 624 parents exist as records. 63 records carry no components (V3).

**Parent inheritance (Hypothesis).** A record with a parent carries only some components. `handling_inspect.py --inherit` fills the rest from the parent chain: a component of struct S on the child replaces the parent's S, and other parent components are added. This matches the data (e.g. `zion2` has 7 own components and inherits more through records #198, #41, #3 and #5; V4), but it has not been checked against the game. For patching it matters: a parent's component instance is used by every child that does not override it. Record #3 (`CAR`) component `0x70317F27` is referenced by 1 record directly and by 319 more through inheritance (V5).

### 1.2 Component table

All 60 top-level component struct types (V3, `components`). *Records* = records whose own `HandlingData` array contains the type (without `--inherit`). Each record carries a type at most once: the column sums to 3,481, the pointer count in §1.1. *Named* = members with a name from a layout file or `hash_resolver`, so this column depends on the local hash cache. *Struct name* is the label `components` prints when `joaat_lit(label)` equals the struct hash (V13); the old pre-T062 label, still accepted as an alias, is in brackets. 21 of the 60 top-level types have a label (20 hash-confirmed, plus the descriptive `VerticalFlyingHandling`); `–` = no name yet (39 types).

| Struct | Struct name (old label) | Size (B) | Members | Named | Records | Doc |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| `0xB4E0F8B0` | `ChassisHandlingData` (BasePhysics) | 208 | 24 | 14 | 388 | [basephysics](vehicle_handling_basephysics.md) |
| `0xEDF48412` | `WheelsHandlingData` (DrivetrainTraction) | 528 | 100 | 32 | 336 | [drivetrain](vehicle_handling_drivetrain.md) |
| `0x88D3A1A3` | `EngineHandlingData` (EngineFluids) | 352 | 48 | 1 | 328 | §5.1 (`fOilVolume` only) |
| `0xC746F5ED` | `SuspensionHandlingData` | 72 | 12 | 3 | 308 | [suspension_damage](vehicle_handling_suspension_damage.md) |
| `0x6FDD2F18` | `DrivetrainHandlingData` (Transmission) | 248 | 53 | 25 | 278 | [drivetrain](vehicle_handling_drivetrain.md) |
| `0x82173B9E` | – | 56 | 1 | 0 | 238 | – |
| `0x634DEA4C` | – | 24 | 2 | 1 | 220 | – |
| `0x97EA49B0` | – | 24 | 3 | 0 | 181 | – |
| `0xE6CE26EA` | – | 24 | 2 | 1 | 174 | – |
| `0x0DA11ED9` | `WheelsDownforceHandlingData` (TopSpeed) | 40 | 8 | 1 | 125 | §5.1 (`fMaxSpeed` only) |
| `0xD60B2CF7` | – | 24 | 2 | 1 | 117 | – |
| `0x70317F27` | `FuelHandlingData` | 48 | 9 | 3 | 109 | – |
| `0x0D1B158A` | – | 464 | 48 | 0 | 104 | – |
| `0x20FCCD1C` | – | 288 | 22 | 1 | 52 | – |
| `0x8E179807` | – | 928 | 35 | 0 | 46 | – |
| `0x11FAC1E2` | – | 40 | 8 | 0 | 45 | – |
| `0x76C01D33` | `AeroHandlingData` | 256 | 14 | 0 | 40 | – |
| `0x53C1E998` | `BikeHandlingData` (BikeHandling) | 168 | 40 | 22 | 39 | [bike_flying](vehicle_handling_bike_flying.md) |
| `0x38598D33` | – | 80 | 11 | 0 | 37 | – |
| `0xF162038F` | `FlyingHandlingData` (AircraftHandling) | 352 | 7 | 3 | 33 | [bike_flying](vehicle_handling_bike_flying.md) |
| `0x32EE0B63` | – | 40 | 6 | 0 | 30 | – |
| `0x28EED199` | `InAirHandlingData` | 144 | 34 | 1 | 23 | – |
| `0x63CE6A7B` | – | 104 | 14 | 0 | 21 | – |
| `0x400A266A` | – | 144 | 19 | 0 | 20 | – |
| `0x2E6CB6A6` | `DoorsHandlingData` | 24 | 3 | 0 | 16 | – |
| `0x11122ACC` | – | 32 | 5 | 0 | 15 | – |
| `0x0671F6ED` | – | 104 | 22 | 0 | 15 | – |
| `0x7998E78D` | `BoatHandlingData` | 80 | 13 | 2 | 14 | – |
| `0x7475B8EA` | `VehicleDamageHandlingData` (Damage) | 40 | 7 | 7 | 10 | [suspension_damage](vehicle_handling_suspension_damage.md) |
| `0x6DD43925` | – | 720 | 16 | 0 | 10 | – |
| `0x1DE29048` | – | 40 | 7 | 0 | 10 | – |
| `0x5ED163EA` | `LandingGearHandlingData` | 72 | 11 | 4 | 9 | – |
| `0x1E4D355C` | – | 16 | 2 | 0 | 9 | – |
| `0xA63C3811` | – | 32 | 5 | 1 | 9 | – |
| `0x986DF8D9` | – | 144 | 8 | 0 | 8 | – |
| `0xABA6FF99` | – | 80 | 8 | 0 | 8 | – |
| `0x34A5584C` | `TracksHandlingData` | 48 | 9 | 4 | 5 | – |
| `0x6375C236` | – | 104 | 17 | 0 | 5 | – |
| `0xAC3E2823` | `PedalBikeHandlingData` | 72 | 15 | 0 | 5 | – |
| `0x13647D02` | – | 40 | 7 | 0 | 5 | – |
| `0xDD59A158` | `TrainHandlingData` | 64 | 7 | 0 | 4 | – |
| `0x84032B5D` | – | 128 | 3 | 0 | 4 | – |
| `0x0522570E` | – | 200 | 1 | 0 | 3 | – |
| `0x42673D59` | `ActiveAeroHandlingData` | 56 | 11 | 0 | 2 | – |
| `0x54E51533` | – | 24 | 4 | 0 | 2 | – |
| `0x6D93D6A0` | – | 200 | 1 | 0 | 2 | – |
| `0x54F1B9DB` | – | 32 | 5 | 0 | 2 | – |
| `0x6BBB5D79` | – (label `VerticalFlyingHandling`; hash = `VerticalFlyingHandlingData`, V13) | 192 | 4 | 0 | 2 | [bike_flying](vehicle_handling_bike_flying.md) |
| `0xEAE53D4D` | – | 88 | 2 | 0 | 2 | – |
| `0x65091873` | – | 192 | 46 | 0 | 2 | – |
| `0x79996626` | – | 200 | 1 | 0 | 2 | – |
| `0x1802629D` | `CarHandlingData` | 24 | 3 | 3 | 1 | – |
| `0xE682D75E` | – | 24 | 3 | 0 | 1 | – |
| `0x8E40FA15` | – | 16 | 1 | 0 | 1 | – |
| `0x648522CA` | – | 16 | 2 | 0 | 1 | – |
| `0xFBB11574` | – | 24 | 3 | 0 | 1 | – |
| `0x1EF0010A` | – | 24 | 3 | 0 | 1 | – |
| `0x556F35F5` | – | 32 | 1 | 0 | 1 | – |
| `0x59CC72B8` | – | 56 | 6 | 3 | 1 | – |
| `0x5B559B3F` | – | 200 | 1 | 0 | 1 | – |

Nested structs with their own docs: `SuspensionInfo` `0xBDAF2DC0` (old label `Suspension`; 240 B, 49 members, 308 records, elements of the `suspensionInfo` atArray of `SuspensionHandlingData` `0xC746F5ED`), `FlyingHandling` `0x6D59C63D` (descriptive label; 160 B, 30 members, 34 records, inline in `0xF162038F` / `0x6BBB5D79`) and the per-tyre `TyreData` `0xCCF2259C` (descriptive label; 52 B, elements of `WheelsHandlingData.WheelTyreData`). `components` lists all 120 nested struct types (92 before T052 flattened maps).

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
- No other copy exists in the archives scanned (§6 V11): 13 archives, 25.79 GiB, 11,618 zlib streams inflating to a `PSIN` header, and exactly 1 block-directory hit for `0x90779A14` / `0xC182020B`, the entry itself. There is no pack- or DLC-level handling override to copy from.

**Hypothesis:** a replacement would have to be a pack (`pack/<name>/<name>.rpf` mounted through `%s_platform:/`, [modding_vfs_architecture.md §5](modding_vfs_architecture.md)) carrying a file at the same VFS path as this entry, plus a content change set entry of whatever data-file type loads it. The path and the type are both unknown, because the entry name sits in the encrypted TOC and the exe holds no plaintext path for it (**Hypothesis:** the path is hashed or built at run time). Producing a mountable RPF9 also means writing an RPF9 TOC, which is encrypted, so this route is blocked for the same reason as (a). Not pursued.

### 3.3 Option (c): runtime memory edit

See [vehicle_runtime_handling.md](vehicle_runtime_handling.md) (T057, T060) and the summary in §5.3. Every handling struct has one parser descriptor in the exe, and its member table gives the C++ member offsets: they equal the PSO member offsets for 1,531/1,531 members (V14, `descriptors --verify`). So the component-relative offsets in this doc are the in-memory offsets of the C++ structs (`ChassisHandlingData +0x08 = fMass`), with a vtable at `+0x00` on the virtual top-level components. `SuspensionInfo`, `FlyingHandling` and `TyreData` are non-virtual value structs (no vtable; first member at `+0x00`) that live inside their containers. Where those structs sit in memory (model-level record array, per-entity component set) is **Hypothesis** until the live session (board row T061). The PSO offsets in §4 are the on-disk layout. At runtime only the component-relative offset (`+0x08`) carries over, not the PSO offset.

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

## 4. Worked example: `zion2` `ChassisHandlingData.fMass` = 1710.0

Command (V4): `python -B tools/handling_patch_locate.py locate --model zion2 --field BasePhysics.fMass`

| Step | Value |
| :--- | :--- |
| Record | `#466`, key `0xB8E2AE18` = `joaat_lower("zion2")`, parent `0xF5A200C0` |
| Record bytes | PSO `0x2BD440..0x2BD488` (block 79). First 32 B: `00 00 00 00 00 00 00 00 18 AE E2 B8 C0 00 A2 F5 07 00 00 00 07 00 00 00 07 00 00 FB 05 00 00 00` |
| `HandlingData` (`+0x10`) | count 7, capacity 7, `psoStructId 0x5FB000007` → block 7 `+0x5FB0` = PSO `0x368D0` |
| Element `[0]` | at PSO `0x368D0`: `psoStructId 0xCA5000041` → block 65 (`ChassisHandlingData`) `+0xCA50` |
| Component | `ChassisHandlingData` instance at PSO `0x2A61D0` (block 65 data starts at PSO `0x299780`). It is referenced by 1 record directly and inherited by 0 others |
| Field | `fMass` (`0x23762435`, `FLOAT`) at component `+0x08` |
| **PSO byte range** | **`0x2A61D8..0x2A61DC`** (4 B): `00 C0 D5 44` = 1710.0 |
| Archive location | `data.rpf` zlib stream **#42** at `0x1C371D70` (5,495 B compressed, slot 5,504 B, so stream #43 starts at `0x1C3732F0`). It inflates to PSO `0x2A0000..0x2B0000`, and the field is at `+0x61D8` of that stream's output. Deflate is a bit stream, so there is no fixed compressed byte for the field: a patch rewrites the whole stream |
| Patch plan (in memory) | `--value 2000` → `00 00 FA 44`. Size unchanged, re-parse ok. Python zlib level 9 makes the stream 5,760 B, which does not fit the 5,504 B slot (V6) |

The same command takes any `COMPONENT.FIELD` that `handling_inspect.py` accepts, including vector lanes and old labels (the command above uses the alias `BasePhysics`). For example, `--field BasePhysics.CentreOfMassOffset.z` gives PSO `0x2A61F8..0x2A61FC` = `C3 F5 28 3E` (0.165) in the same stream (V4).

---

## 5. For fireball-mods

This section is the summary for a single-player handling tuner (fireball-mods on fireball-core). It lists the fields to expose first (§5.1), says how a preset can be applied today (§5.2), and gives the status of the runtime pointer chain (§5.3). Field maps with every member are in the component docs linked from §1.2.

### 5.1 Fields to expose first

How to read the table:
- **Struct / offset.** The offset is relative to the start of the struct named in the row. For the top-level components that is also the in-memory offset from the component's vtable pointer (V14: exe member offsets = PSO offsets, 1,531/1,531). Two structs are array elements:
  - `SuspensionInfo` elements sit in the `suspensionInfo` atArray at `SuspensionHandlingData +0x08`. Element `[0]` is the front setup (`Axles = FrontAxle` on 279 of 308 records) and `[1]` the rear one (`RearAxle` on 258 of 285, `MiddleAxle|RearAxle` on 21). Trailers, aircraft and the tank family differ (V15c). The `Axles` mask of the element says which axles it covers, so a tuner should select by mask, not by index.
  - `TyreData` elements sit in the `WheelTyreData` atArray at `WheelsHandlingData +0x1F8`. Element `[0]` is `FrontAxle` (194 records) or `AllAxles` (98), and element `[1]` is `RearAxle` (194/194) (V15c).
- **Status.** `confirmed` = `joaat_lit(name)` equals the schema member hash. The meaning is a separate column, with its own confidence.
- **Exe default** (V14). The constructor default from the exe's parser descriptor (T060). Many defaults are 0, so a default is not a neutral tuning value. **Hypothesis:** it is the value a record gets when it omits the member.
- **Shipped min / median / max** (V15a). The values over all records that carry the struct: *direct* = the record's own component, *inherit* = with `--inherit` (parent-chain fill-in, **Hypothesis**, §1.1). `n` = records (for array elements: elements / records). With `--inherit` the min and max are the same as direct in every row, because `--inherit` only counts the parents' instances again for each child. Only the median and `n` move.
- **Safe min / max = the shipped min / max.** No engine-side bounds exist in the exe: the master build strips the parser's widget min / max / step data, and the member records hold only the default (T060, [vehicle_runtime_handling.md §2.1](vehicle_runtime_handling.md)). The shipped range is the only evidence of values the game handles. Anything outside it is **untested**. The range covers every vehicle class at once (`fMass` runs from drones to trains), so a UI should prefer the range of the vehicle's own class (for example `stats --field ChassisHandlingData.fMass --inherit --carrying BikeHandlingData` gives 80 / 220 / 380 over the 42 two-wheeler records, V15a).

| Name | Struct (hash) | Offset | PSO type | Status | Exe default | Shipped min / median / max: direct (n) · inherit (n) | Safe min .. max | Meaning (confidence) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `fMass` | `ChassisHandlingData` (`0xB4E0F8B0`) | `+0x08` | FLOAT | confirmed | 1 | 0.3 / 1810 / 400000 (388) · 0.3 / 1100 / 400000 (623) | 0.3 .. 400000 | Vehicle mass (GTA V name; **Hypothesis:** kg as in GTA V; `zion2` 1710) (high) |
| `fInitialDragCoeff` | `ChassisHandlingData` | `+0x0C` | FLOAT | confirmed | 1e-05 | 0 / 0.00054 / 0.035 (388) · 0 / 0.00055 / 0.035 (623) | 0 .. 0.035 | Aerodynamic drag (GTA V name) (medium) |
| `CentreOfMassOffset` | `ChassisHandlingData` | `+0x20` (x), `+0x24` (y), `+0x28` (z) | VEC3V_ALT | confirmed | (0, 0, 0) | x 0 everywhere; y −3.3 / −0.01 / 5.5, z −5.5 / 0.1 / 0.95 (388) · y −3.3 / 0 / 5.5, z −5.5 / 0 / 0.95 (623) | x 0 only; y −3.3 .. 5.5; z −5.5 .. 0.95 | Centre-of-mass shift from the model origin, **Hypothesis:** metres. Shipped records keep `w` (`+0x2C`) equal to `x` ([basephysics §3.3](vehicle_handling_basephysics.md)), so write `w` along with `x` (high name, medium unit) |
| `InertiaMultiplier` | `ChassisHandlingData` | `+0x30` (x), `+0x34` (y), `+0x38` (z) | VEC3V_ALT | confirmed | (1, 1, 1) | x 0.5 / 1.15 / 3, y 0.63 / 1.48 / 3, z 0.7 / 1.585 / 3 (388) · x 0.5 / 1 / 3, y 0.63 / 1.18 / 3, z 0.7 / 1.2 / 3 (623) | x 0.5 .. 3; y 0.63 .. 3; z 0.7 .. 3 | Per-axis scale of the rotational inertia (GTA V name without `vec`) (high name, medium meaning) |
| `fSlowSpeedGroundClearance` | `ChassisHandlingData` | `+0xB8` | FLOAT | confirmed | 0.25 | 0 / 0.25 / 0.65 (388) · 0 / 0.25 / 0.65 (623) | 0 .. 0.65 | Ground clearance at low speed (**Hypothesis:** of the collision bounds, blended to the high-speed value between the two speed thresholds at `+0xC0` / `+0xC4`) (medium) |
| `fHighSpeedGroundClearance` | `ChassisHandlingData` | `+0xBC` | FLOAT | confirmed | 0.5 | 0.17 / 0.5 / 0.8 (388) · 0.17 / 0.5 / 0.8 (623) | 0.17 .. 0.8 | Ground clearance at high speed (same caveat) (medium) |
| `fSteeringLock` | `WheelsHandlingData` (`0xEDF48412`) | `+0x08` | FLOAT | confirmed | 0 | 0 / 0.695 / 1 (336) · 0 / 0.635 / 1 (576) | 0 .. 1 | Maximum steering angle. **Hypothesis:** radians (`zion2` 0.75, V16; = 43°) (high name, medium unit) |
| `fDriveBias` | `WheelsHandlingData` | `+0x60` | FLOAT | confirmed | 0 | −1 / 0 / 1 (336; 0 ×192, −1 ×39, 0.5 ×30, 1 ×16) · −1 / 0 / 1 (576) | −1 .. 1 | Front share of the drive: 0 = RWD, 1 = FWD, between = AWD, −1 = undriven (trailers, train). Use this, **not** `fDriveBiasFront` (`+0x64`), which is 0 in every record (high) |
| `fBrakeForce` | `WheelsHandlingData` | `+0xB4` | FLOAT | confirmed | 0 | 0 / 0.385 / 5 (336) · 0 / 0.32 / 5 (576) | 0 .. 5 | Brake strength (GTA V name) (high) |
| `fBrakeBias` | `WheelsHandlingData` | `+0xB8` | FLOAT | confirmed | 0 | 0 / 0.54 / 1 (336) · 0 / 0.37 / 1 (576) | 0 .. 1 | **Hypothesis:** front share of the brake force (like GTA V `fBrakeBiasFront`) (medium) |
| `fHandBrakeForce` | `WheelsHandlingData` | `+0xCC` | FLOAT | confirmed | 0 | 0 / 0.38 / 1.95 (336) · 0 / 0.31625 / 1.95 (576) | 0 .. 1.95 | Handbrake strength (GTA V name) (high) |
| `fRoadTractionPeak` | `TyreData` (`0xCCF2259C`), `WheelTyreData[i]` | `+0x24` | FLOAT | confirmed | 0 | 0 / 1.61 / 3.2 (486 / 292) · 0 / 1.58 / 3.2 (546 / 342) | 0 .. 3.2 | Peak tyre grip on road; replaces GTA V `fTractionCurveMax` (absent, V15b) (high name, medium meaning) |
| `fRoadTractionSliding` | `TyreData`, `WheelTyreData[i]` | `+0x28` | FLOAT | confirmed | 0 | 0 / 1.3575 / 3.4 (486 / 292) · 0 / 1.3375 / 3.4 (546 / 342) | 0 .. 3.4 | Sliding grip on road (high name, medium meaning) |
| `fOffRoadTractionPeak` / `fOffRoadTractionSliding` | `TyreData`, `WheelTyreData[i]` | `+0x2C` / `+0x30` | FLOAT | confirmed | 0 / 0 | both 0 / 0 / 2.1 (486 / 292) · both 0 / 0 / 2.1 (546 / 342) | 0 .. 2.1 | Off-road peak and sliding grip; non-zero only on off-road tyres (high name, medium meaning) |
| `fGearRatios` | `DrivetrainHandlingData` (`0x6FDD2F18`) | `+0xB8` | ARRAY_ATARRAY of FLOAT | confirmed | – (array) | direct 278 records: 245 start with a reverse ratio (−10.99 / −3 / −1), 30 are forward-only (no negative entry: motorbikes, bicycles, `WHEELCHAIR`, …), 3 empty (`CAR`, `0xE260F38A`, `0x2BBCA379`); forward ratios 0.42 / 1.45 / 10.99 (1,256 values); length 0–17 · inherit 586: 269 empty, i.e. children that inherit a base record's empty array (V15d). **Hypothesis:** an empty array means "use a default gearbox" | per value: −10.99 .. −1 (reverse), 0.42 .. 10.99 (forward); keep the length | `[reverse, 1st … top]` when the first entry is negative; gear count = length − 1 then. Keep the length: the elements sit in their own storage behind the array header, so a longer array needs new storage (**Hypothesis:** in memory as on disk) (high name, medium layout) |
| `fFinalDriveRatio` | `DrivetrainHandlingData` | `+0xD8` | FLOAT | confirmed | −1 | −1 everywhere (278) · −1 (586) | do not expose | **Hypothesis:** −1 = derived from `fGearRatios` or unused (low) |
| `fGearboxMaxSpeed` | `DrivetrainHandlingData` | `+0x9C` | FLOAT | confirmed | 100 | 4.2 / 59.5 / 133 (278) · 4.2 / 100 / 133 (586) | 4.2 .. 133 | **The top-speed driver.** Spearman ρ vs `common.rpf` `topSpeed` +0.933 (N 221) and vs `fSpeedRating` +0.940 (N 222); +0.842 vs `topSpeed` with `--inherit` (N 236) (V15e). **Hypothesis:** m/s (high) |
| `fUpShiftDelay` | `DrivetrainHandlingData` | `+0x84` | FLOAT | confirmed | 0 | 0 / 0.2475 / 0.6 (278) · 0 / 0.2 / 0.6 (586) | 0 .. 0.6 | Up-shift time, **Hypothesis:** seconds (high name) |
| `fDownShiftDelay` | `DrivetrainHandlingData` | `+0x88` | FLOAT | confirmed | 0 | 0 / 0.05 / 0.65 (278) · 0 / 0.05 / 0.65 (586) | 0 .. 0.65 | Down-shift time, **Hypothesis:** seconds (high name) |
| `fSuspensionCompDamp` | `SuspensionInfo` (`0xBDAF2DC0`), `suspensionInfo[i]` | `+0x08` | FLOAT | confirmed | 0 | 0.0275 / 0.29 / 2 (603 / 308) · 0.0275 / 0.266 / 2 (1,116 / 566) | 0.0275 .. 2 | Compression damping (GTA V name) (high) |
| `fSuspensionReboundDamp` | `SuspensionInfo`, `suspensionInfo[i]` | `+0x0C` | FLOAT | confirmed | 0 | 0.06625 / 0.63 / 4 (603 / 308) · 0.06625 / 0.62 / 4 (1,116 / 566) | 0.06625 .. 4 | Rebound damping (GTA V name) (high) |
| `fSuspensionUpperLimit` | `SuspensionInfo`, `suspensionInfo[i]` | `+0x8C` | FLOAT | confirmed | 0 | 0 / 0.145 / 0.42 (603 / 308) · 0 / 0.155 / 0.42 (1,116 / 566) | 0 .. 0.42 | Upper travel limit, **Hypothesis:** metres (high name) |
| `fSuspensionLowerLimit` | `SuspensionInfo`, `suspensionInfo[i]` | `+0x90` | FLOAT | confirmed | 0 | −0.32 / −0.15 / −0.01 (603 / 308) · −0.32 / −0.15 / −0.01 (1,116 / 566) | −0.32 .. −0.01 | Lower travel limit (negative), **Hypothesis:** metres (high name) |
| `fSuspensionRaise` | `SuspensionInfo`, `suspensionInfo[i]` | `+0x9C` | FLOAT | confirmed | 0 | 0 / 0 / 0.05 (603 / 308) · 0 / 0.005 / 0.05 (1,116 / 566) | 0 .. 0.05 | Ride-height raise (GTA V name) (high name, medium meaning) |
| `fAntiRollBarForce` | `SuspensionInfo`, `suspensionInfo[i]` | `+0xAC` | FLOAT | confirmed | 0 | 0 / 0 / 1 (603 / 308) · 0 / 0 / 1 (1,116 / 566) | 0 .. 1 | Anti-roll bar stiffness per axle setup; 0 on most elements (high name, medium meaning) |
| `fCollisionDamageMult` / `fDeformationDamageMult` | `VehicleDamageHandlingData` (`0x7475B8EA`) | `+0x08` / `+0x10` | FLOAT | confirmed | 1 / 1 | both 0.7 / 0.7 / 1 (10) · both 0.7 / 0.7 / 1 (623) | 0.7 .. 1 | Collision-damage and deformation multipliers. Only 10 records own the component, so most vehicles share a root's instance at data level (§5.2) (high) |
| `fWeaponDamageMult` / `fEngineDamageMult` | `VehicleDamageHandlingData` | `+0x0C` / `+0x14` | FLOAT | confirmed | 1 / 1 | both 1 / 1.5 / 1.5 (10) · both 1 / 1.5 / 1.5 (623) | 1 .. 1.5 | Weapon-damage and engine-damage multipliers (high) |
| `fMaxSpeed` | `WheelsDownforceHandlingData` (`0x0DA11ED9`, old label `TopSpeed`) | `+0x1C` | FLOAT | confirmed | 49.6 | 55 / 85 / 85 (125; 85 ×124, 55 on `bicycle` only) · 55 / 85 / 85 (486) | 55 .. 85 | **Not top speed.** Two values in the whole catalog; constant on the 88 records that join the ratings XML (no correlation possible), ρ +0.301 vs `topSpeed` with `--inherit` (N 225), which is a car-vs-bicycle group effect (V15e). **Hypothesis:** a speed parameter of the wheel-downforce model. Do not show it as "top speed" (low) |

**Not in the table, on purpose.**
- **Engine power / torque: no field is named.** `EngineHandlingData` (`0x88D3A1A3`, old label `EngineFluids`) has 48 members, and only `fOilVolume` hash-matches. None of the GTA V or common engine names (`fInitialDriveForce`, `fInitialDriveMaxFlatVel`, `nInitialDriveGears`, `fDriveInertia`, `fEngineTorque`, `fMaxTorque`, `fPower`, `fMaxRPM`, …) matches any member hash in the PSO (V15b). Some unnamed `EngineHandlingData` floats have torque- or rpm-like ranges: `+0x20` 0.7–18500 (median 416) and `+0x2C` / `+0x34` 0–21800 (median 4000) (V15f). **Hypothesis** only; do not expose them as power. Today a tuner changes acceleration and top speed through `fGearRatios`, `fGearboxMaxSpeed`, the shift delays and tyre grip.
- **Suspension spring force: not in the schema.** `fSuspensionForce`, `fSuspensionBiasFront` and `fAntiRollBarBiasFront` match no member hash (V15b). **Hypothesis:** the spring rate is the point curve at `SuspensionInfo +0x18` ([suspension_damage §3.3](vehicle_handling_suspension_damage.md)). Editing a curve in place is possible, but its meaning is unverified.
- **Constant fields.** `fDriveBiasFront` / `fDriveBiasRear` (`WheelsHandlingData +0x64` / `+0x68`, `DrivetrainHandlingData +0xAC` / `+0xB0`) and `fSteeringLockInv` (`WheelsHandlingData +0x0C`) are 0 in every record; `fFinalDriveRatio`, `fSpeedLimiter` and `fReverseSpeedLimiter` are −1 in every record (V14 `[min .. max]` column). The data says nothing about what an edit would do. **Hypothesis:** filled at load time, or unused.

### 5.2 How a tuner applies a preset

**Verdict (T056, §3).** A preset cannot ship as a data patch today:
- **Archive byte patch: blocked.** The edited 64 KiB zlib stream no longer fits its slot when recompressed with Python's zlib, and neither does the whole entry. Moving streams or growing the entry changes sizes that live in the encrypted RPF9 TOC (§3.1).
- **VFS replacement file: blocked.** No plaintext VFS path or data-file type for the handling PSO is known, and a mountable RPF9 needs an encrypted TOC (§3.2).
- **PSO `CHKS` checksum: unknown algorithm** (0 of 90 candidates match, §3.4), so even an in-place patch would leave it stale.

So a preset is **a list of runtime writes**, one row per field: `(model, struct hash, element selector, component offset, type, value)`. It becomes a data patch only if a fitting route is found later: a deflate encoder that fits the slot, plus a known `CHKS` algorithm, or a readable TOC.

**Worked preset row** (V16): `zion2`, `WheelsHandlingData` (`0xEDF48412`), no element selector, `+0xB4` `fBrakeForce`, f32, 0.43 → 0.6 (inside the shipped 0 .. 5).

| Side | Value |
| :--- | :--- |
| Runtime write (§5.3) | `f32` at `component +0xB4` of `zion2`'s `WheelsHandlingData` instance (vtable `image + 0x065594C0`). It is zion2's own component, referenced by 1 record directly and inherited by 0 others (`locate`) |
| Data side (`locate`) | record `#466`, `HandlingData` element `[6]`, `psoStructId 0x2208000056` → block 86 `+0x22080`; component at PSO `0x2F7D40`; field bytes PSO `0x2F7DF4..0x2F7DF8` = `F6 28 DC 3E` (0.43) |
| Archive location | `data.rpf` zlib stream #47 at `0x1C379890` (5,333 B compressed, slot 5,344 B), inflating to PSO `0x2F0000..0x300000`; the field is at `+0x7DF4` of that output |
| `patch-plan --value 0.6` (in memory) | `F6 28 DC 3E` → `9A 99 19 3F`; size unchanged, re-parse ok; stream #47 recompressed with Python zlib level 9 = 5,525 B > 5,344 B slot → **does not fit**; whole entry 247,632 B > 241,664 B slot → **does not fit**; `CHKS` not recomputed |

**Inheritance matters for presets.** Run `locate` for each preset row first. When it reports that the model has no own instance of the struct ("via parent inheritance"), the data-side value lives in a parent record and is shared with every child that does not override it. For example, only 10 records own a `VehicleDamageHandlingData` (§5.1). At runtime the per-vehicle set may hold a separate copy (§5.3, **Hypothesis**). A runtime tuner should therefore write the per-vehicle component, not the model record.

### 5.3 Phase 2: runtime pointer chain (T057, T060)

Full detail, with the live test plan, is in [vehicle_runtime_handling.md](vehicle_runtime_handling.md). All addresses are RVAs of the build in that doc (PE timestamp `0x6AF783D4`); a rebuild moves them.

| # | Link | How | Status |
| :--- | :--- | :--- | :--- |
| 0 | fireball-core → image base | `resolve_engine_symbol("fb.image")` + RVA. fireball-core's `get_store_singleton` is a stub that returns `NULL` for every store name (`fb_core.c`, V17), and no `*Store` holds handling (T057) | verified (source; see also [runtime §2.8](vehicle_runtime_handling.md)) |
| 1 | local player → player ped | – | **not found yet** |
| 2 | player ped → current vehicle | – | **not found yet**. **Hypothesis:** the ped stores the vehicle's typed id rather than a pointer |
| 3 | vehicle entity → typed id | `id = u32 [vehicle + 0x9C]`; type 2 = `(id & 0x3E0000) == 0x40000` | **Hypothesis**; static support: the id lookup's argument is loaded from `[reg+0x9C]` at 132 of 376 call sites (35.1%) vs 2.6% at random call sites (V17) |
| 4 | id → per-entity handling set | lookup `0x04FE37F0`: `ncols = u32 [image+0x0ABBDFE4]`, `slot = u16 table[(id & 0x1FFFF) * ncols + 0x17]` with `table = [image+0x0ABBDFF0]`, `set = [mgr+0x170] + slot * [mgr+0x178]` with `mgr = [image+0x0ABBE000]` | constants verified statically (V17); the layout is **Hypothesis** |
| 5 | set → component | component map: values at `set+0x28`, group count at `+0x30`, groups at `+0x38`; pick the component by its first qword (vtable): `image+0x06559480` `ChassisHandlingData`, `0x065594C0` `WheelsHandlingData`, `0x06559500` `EngineHandlingData`, `0x065594A0` `WheelsDownforceHandlingData`, `0x06559640` `VehicleDamageHandlingData`, `0x06559740` `BikeHandlingData` | vtables verified statically (V17: accessor in slot 1, Clone allocates exactly the struct size 6/6); map offsets **Hypothesis** (read from operands, no command). Vtables of `DrivetrainHandlingData`, `SuspensionHandlingData` and the other top-level types are **not mapped yet** (`static` covers 9 structs) |
| 6 | component → field | component-relative offsets of §5.1 | verified statically: exe member offsets = PSO offsets, 1,531/1,531 (V14). `SuspensionInfo` / `TyreData` elements are reached through the atArray at `+0x08` / `+0x1F8` (pointer + count, **Hypothesis:** same `atArray` layout as on disk) |
| 3b | model-level alternative | `arch = [vehicle+0x20]`, `idx = s16 [arch+0x3C8]`, `rec = [[image+0x08FE66B8] + idx*8]`; or scan the `u16 [image+0x08FE66C0]` records for `u32 [rec+0x08] == joaat_lower(model)`, which needs no vehicle pointer | `+0x3C8` load at 18 of 37 index-lookup sites, 0 of 5,000 random sites (V17); `+0x20` and the record map offsets are **Hypothesis** |

**Shared or per-vehicle copy: Hypothesis, per-vehicle copy.** The evidence:
- Components have a Clone slot (slot 3 allocates exactly the struct size).
- 97 of the 138 functions that use a handling descriptor go through the per-entity id lookup, and only 5 through the model array (V17).
- One function, `0x001F2F70`, calls both lookups (V17). **Hypothesis**, from its operands: it reads `fMass` from both levels and compares them.

If `+0x9C` turns out to be per archetype, both levels are per model, and a write changes every vehicle of that model.

**Blocking next step: the live session (board row T061, owner at the keyboard; needs fireball-core pointer-chain reads and absolute-VA writes).** It must confirm:
1. **Anchors.** `[image+0x08FE6758]` = `image + 0x06559A90` (record vtable), `[image+0x08FE6760]` = `0x314B0C48`, and the record count at `0x08FE66C0` ≈ catalog size + 1.
2. **Player vehicle id.** Snapshots on foot / in car A / in a second car A2 of the same model / in car B, scanned with `vehicle_runtime_scan.py ids`, should find a `.bss` slot or pointer that holds the current vehicle's type-2 id (links 1–3).
3. **Pointer walk.** `zion2`'s record has a `ChassisHandlingData` with `+0x08 == 1710.0f`. `set(A) != set(A2)` with different component pointers means a per-vehicle copy; the same pointer as the record means shared.
4. **Write test.** Write `fMass` in car A's per-vehicle component: A's behaviour changes, A2 does not, and the model record keeps its value.

Until T061 has run, a tuner can rely on rows 0, 6 and the static constants only.

---

## 6. Verification

Run from the repo root with the game at `D:\Games\GTA6` (or `--game-dir` / env `GTA6_DIR`) in PowerShell (V15a uses `foreach`). All commands are read-only. `handling_patch_locate.py` writes nothing. `doc_verify_rpf9.py zlib-scan` writes a TSV only when `--out` is given, and `vehicle_runtime_scan.py static` writes one CSV under `--out`. V13–V17 were re-run on 2026-11-26 (T058); on the owner's machine a few `handling_inspect.py` runs ended in a Python segfault with no output; each gave the expected output when re-run once.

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

# V13 (§1.1, §1.2): struct labels vs joaat_lit. Prints "labels == joaat_lit(label): 25 (top 20) | labels that are not the hash: 7
#     ['VerticalFlyingHandling/top', 'WheelVisualBones/nested', 'WheelBoneSet/nested', 'SuspensionBoneEntry/nested', 'TyreData/nested',
#     'FlyingHandling/nested', 'PlanePartBone/nested'] | top-level without label: 39", then "CHandlingDataList 0xC182020B True",
#     "CHandlingEntry 0x90779A14 True", "VerticalFlyingHandlingData 0x6BBB5D79 True"
python -B tools/handling_inspect.py components | python -B -c "
import sys; sys.path.insert(0,'tools'); import hash_resolver as hr
R=[p for p in (l.split() for l in sys.stdin) if len(p)>3 and p[0].startswith('0x') and p[2] in ('top','nested')]
ok=[p[1]+'/'+p[2] for p in R if not p[1].startswith('0x') and hr.joaat_lit(p[1])==int(p[0],16)]
bad=[p[1]+'/'+p[2] for p in R if not p[1].startswith('0x') and hr.joaat_lit(p[1])!=int(p[0],16)]
print('labels == joaat_lit(label):',len(ok),'(top %d)'%sum(x.endswith('/top') for x in ok),'| labels that are not the hash:',len(bad),bad,'| top-level without label:',sum(p[2]=='top' and p[1].startswith('0x') for p in R))
for n,h in (('CHandlingDataList',0xC182020B),('CHandlingEntry',0x90779A14),('VerticalFlyingHandlingData',0x6BBB5D79)): print(n,'0x%08X'%hr.joaat_lit(n),hr.joaat_lit(n)==h)
"

# V14 (§3.3, §5.1, §5.3): exe parser descriptors. --verify: "members (hash/off/type): 1531/1531 exe, offset 1531/1531, type 1531/1531";
#     "virtual (u18&0x400): 168/168". The two --struct runs print the "Exe default" column of §5.1 (fMass 1, fInitialDragCoeff 1e-05,
#     CentreOfMassOffset (0, 0, 0), InertiaMultiplier (1, 1, 1), ground clearance 0.25 / 0.5, fGearboxMaxSpeed 100, fFinalDriveRatio -1,
#     fMaxSpeed 49.6, damage mults 1, every other §5.1 scalar 0) next to the shipped [min .. max]; TyreData "u18=0x0100 (virt=False",
#     Suspension(Info) "u18=0x0180 (virt=False"
python -B tools/vehicle_runtime_scan.py descriptors --verify
python -B tools/vehicle_runtime_scan.py descriptors --struct ChassisHandlingData --struct WheelsHandlingData --with-pso-ranges
python -B tools/vehicle_runtime_scan.py descriptors --struct TyreData --struct DrivetrainHandlingData --struct WheelsDownforceHandlingData --struct SuspensionInfo --struct VehicleDamageHandlingData --with-pso-ranges

# V15a (§5.1): shipped min / median / max, direct then --inherit, for every scalar row ("[value] count N  min ..  max ..  median ..";
#     vectors print one line per lane; array-element rows print "records" = carrying records and "count" = elements).
#     Class example (last line): "count 42  min 80  max 380  median 220"
foreach ($f in 'ChassisHandlingData.fMass','ChassisHandlingData.fInitialDragCoeff','ChassisHandlingData.CentreOfMassOffset','ChassisHandlingData.InertiaMultiplier','ChassisHandlingData.fSlowSpeedGroundClearance','ChassisHandlingData.fHighSpeedGroundClearance','WheelsHandlingData.fSteeringLock','WheelsHandlingData.fDriveBias','WheelsHandlingData.fBrakeForce','WheelsHandlingData.fBrakeBias','WheelsHandlingData.fHandBrakeForce','TyreData.fRoadTractionPeak','TyreData.fRoadTractionSliding','TyreData.fOffRoadTractionPeak','TyreData.fOffRoadTractionSliding','DrivetrainHandlingData.fFinalDriveRatio','DrivetrainHandlingData.fGearboxMaxSpeed','DrivetrainHandlingData.fUpShiftDelay','DrivetrainHandlingData.fDownShiftDelay','SuspensionInfo.fSuspensionCompDamp','SuspensionInfo.fSuspensionReboundDamp','SuspensionInfo.fSuspensionUpperLimit','SuspensionInfo.fSuspensionLowerLimit','SuspensionInfo.fSuspensionRaise','SuspensionInfo.fAntiRollBarForce','VehicleDamageHandlingData.fCollisionDamageMult','VehicleDamageHandlingData.fDeformationDamageMult','VehicleDamageHandlingData.fWeaponDamageMult','VehicleDamageHandlingData.fEngineDamageMult','WheelsDownforceHandlingData.fMaxSpeed') { python -B tools/handling_inspect.py stats --field $f; python -B tools/handling_inspect.py stats --field $f --inherit }
python -B tools/handling_inspect.py stats --field WheelsHandlingData.fDriveBias --hist 4                 # "0 x192, -1 x39, 0.5 x30, 1 x16"
python -B tools/handling_inspect.py stats --field WheelsDownforceHandlingData.fMaxSpeed --by-value       # "85  x124", "55  x1  [bicycle]"
python -B tools/handling_inspect.py stats --field ChassisHandlingData.fMass --inherit --carrying BikeHandlingData

# V15b (§5.1): GTA V / common engine and suspension names vs every member hash. Prints "members in PSO 1458", then False for every
#     name except the 3 controls fInitialDragCoeff, fGearboxMaxSpeed, fOilVolume (True)
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr
pso=hi.load_pso(gp.resolve_archive(None,None,'data.rpf')); M={m.name_hash for sd in pso.structs.values() for m in sd.members}
N='fInitialDriveForce fInitialDriveMaxFlatVel nInitialDriveGears fDriveInertia fClutchChangeRateScaleUpShift fTractionCurveMax fTractionCurveMin fTractionCurveLateral fSuspensionForce fSuspensionBiasFront fAntiRollBarBiasFront fEngineTorque fMaxTorque fTorque fPower fMaxPower fEnginePower fHorsePower fMaxRPM fRedlineRPM fIdleRPM fTopSpeed fMaxVelocity fInitialDragCoeff fGearboxMaxSpeed fOilVolume'.split()
print('members in PSO',len(M)); [print('  %-30s 0x%08X %s'%(n,hr.joaat_lit(n),hr.joaat_lit(n) in M)) for n in N]
"

# V15c (§5.1): element index -> axle mask. TyreData[0]: "0x00000001  x194", "0x00000008  x98"; TyreData[1]: "0x00000004  x194";
#     SuspensionInfo[0] (308 records): "0x00000001  x279"; SuspensionInfo[1] (285 records): "0x00000004  x258", "0x00000006  x21"
python -B tools/handling_inspect.py stats --field "TyreData[0].Axles" --by-value --max-names 3
python -B tools/handling_inspect.py stats --field "TyreData[1].Axles" --by-value --max-names 3
python -B tools/handling_inspect.py stats --field "SuspensionInfo[0].Axles" --by-value --max-names 3
python -B tools/handling_inspect.py stats --field "SuspensionInfo[1].Axles" --by-value --max-names 3

# V15d (§5.1 fGearRatios): "direct records 278 lengths [(0, 3), (1, 6), (2, 42), (3, 3), (4, 32), (5, 52), (6, 42), (7, 56), (8, 22),
#     (9, 15), (10, 2), (11, 2), (17, 1)] reverse-first 245 no-reverse 30 empty 3",
#     "forward n 1256 min 0.42 median 1.45 max 10.99 | reverse min -10.99 median -3 max -1 | last entry n 269 min 0.42 median 0.917 max 3.66";
#     "inherit records 586 ... reverse-first 279 no-reverse 38 empty 269"
python -B -c "
import sys,statistics as st; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp
from collections import Counter
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf')))
for inh in (False,True):
  G=[lf.value for r in cat.records for c,_ in cat.components_of(r,inh) if c.struct_hash==0x6FDD2F18 for lf in hi.flatten_component(cat,c) if lf.member.name_hash==0x15ADD5EF]
  fw=[x for g in G for x in g if x>0]; rv=[g[0] for g in G if g and g[0]<0]; tg=[g[-1] for g in G if len(g)>1]
  print('inherit' if inh else 'direct','records',len(G),'lengths',sorted(Counter(len(g) for g in G).items()),'reverse-first',len(rv),'no-reverse',sum(1 for g in G if g and g[0]>0),'empty',sum(1 for g in G if not g))
  print('  forward n %d min %g median %g max %g | reverse min %g median %g max %g | last entry n %d min %g median %g max %g'%(len(fw),min(fw),st.median(fw),max(fw),min(rv),st.median(rv),max(rv),len(tg),min(tg),st.median(tg),max(tg)))
"
#     list of the empty / forward-only / >9-entry arrays (direct): "CAR 0 []", "0xE260F38A 0 []", "0x2BBCA379 0 []", "WHEELCHAIR 1 [1.0]",
#     "bicycle 1 [1.0]", "Bike 5 [2.6, 1.97, ...]", "MotocrossBike 6 [...]", "sanchez 6 [...]", ..., "0x755FCFFE 17 [-4.03, 8.56, ...]"
python -B -c "
import sys; sys.path.insert(0,'tools'); import handling_inspect as hi, gta6_paths as gp, hash_resolver as hr, pso_decode as pd
cat=hi.Catalog(hi.load_pso(gp.resolve_archive(None,None,'data.rpf')))
db=hr.HashDatabase(); db.load_standard_vocab(); db.load_cache(hr.default_cache_path(), index_64=False); nm=lambda k: db.resolve_low32(k) or pd.h32(k)
for r in cat.records:
  for c in r.components:
    if c.struct_hash!=0x6FDD2F18: continue
    g=[lf.value for lf in hi.flatten_component(cat,c) if lf.member.name_hash==0x15ADD5EF][0]
    if (g and min(g)>=0) or len(g)>9 or not g: print(nm(r.key),len(g),[round(x,2) for x in g][:12])
"

# V15e (§5.1): fGearboxMaxSpeed "+0.940/222 ... +0.933/221" (direct; fSpeedRating ... topSpeed), "+0.842/236" vs topSpeed (--inherit);
#     fMaxSpeed "-/88" (constant, direct), "+0.301/225" vs topSpeed (--inherit)
python -B tools/handling_inspect.py correlate --field DrivetrainHandlingData.fGearboxMaxSpeed --field WheelsDownforceHandlingData.fMaxSpeed
python -B tools/handling_inspect.py correlate --field DrivetrainHandlingData.fGearboxMaxSpeed --field WheelsDownforceHandlingData.fMaxSpeed --inherit

# V15f (§5.1): "schema members 48: confirmed 1, helper 1, unknown 46"; "+0x48 ... fOilVolume"; "+0x20 ... min 0.7  max 18500  med 416";
#     "+0x2C" and "+0x34 ... min 0  max 21800  med 4000"
python -B tools/handling_inspect.py fields --component EngineHandlingData

# V16 (§5.2): worked preset row. locate: "element [6] at PSO 0x36900 = psoStructId 0x2208000056 -> block 86 +0x22080",
#     "component 0xEDF48412 WheelsHandlingData at PSO 0x2F7D40; instance referenced by 1 record(s) directly, 0 more via parent inheritance",
#     "field fBrakeForce (0xE490391B, FLOAT) value 0.43", "PSO bytes 0x2F7DF4..0x2F7DF8 (4 B): F6 28 DC 3E",
#     "zlib stream #47 at 0x1C379890 (comp 5333 B, slot 5344 B) inflates to PSO 0x2F0000..0x300000; field at +0x7DF4";
#     patch-plan: "F6 28 DC 3E -> 9A 99 19 3F", "re-parse ok: True", "Python zlib level 9: unpatched 5524 B, patched 5525 B -> fits slot: False",
#     "whole entry recompressed (all streams, align16): 247632 B vs entry slot 241664 B -> fits: False"; third command: "value 0.75"
python -B tools/handling_patch_locate.py locate --model zion2 --field WheelsHandlingData.fBrakeForce
python -B tools/handling_patch_locate.py patch-plan --model zion2 --field WheelsHandlingData.fBrakeForce --value 0.6
python -B tools/handling_patch_locate.py locate --model zion2 --field WheelsHandlingData.fSteeringLock

# V17 (§5.3): static chain. §2: vtables 0x06559480 / 0x065594C0 / 0x06559500 / 0x065594A0 / 0x06559640 / 0x06559740 (accessor in slot 1),
#     "alloc call targets: 0x04F97130 x6", "=size" yes 6/6; Suspension and FlyingHandling "slots 0" (no vtable);
#     §3 "constants: and_eax 0x3e0000; cmp_eax 0x40000,0xffff; and_ecx 0x1ffff; add_ecx 0x17; imul_disp 0x178; add_disp 0x170",
#     "mov32 [reg+0x9c] before 132 of 376 sites (35.1%); control: 132 of 5000 random E8 sites to other callees (2.6%, seed 17)",
#     "movsx16 [reg+0x3c8] before 18 of 37 sites (48.6%); control: 0 of 5000"; §4 "functions 138; call id-lookup 97; call index-lookup 5;
#     both 1; neither 37", "both: 0x001F2F70"; §5 "[0x08FE6760] (= 0x08FE66B8+0xa8) := 0x314b0c48". Writes D:\GTA6-work\T058\vehicle_runtime_static.csv
python -B tools/vehicle_runtime_scan.py static --out D:\GTA6-work\T058
# fireball-core stub (sibling checkout C:\dev\fireball-core): prints the 4 lines 590-593, "static void* fb_svc_get_store_singleton(const char* store_name) {",
#     "(void)store_name;", "return NULL;", "}"
python -B -c "l=open(r'C:\dev\fireball-core\src\core\fb_core.c',encoding='utf-8').read().splitlines(); print('\n'.join(l[589:593]))"

# Offline tests (no game needed): synthetic PSO serializer + multi-stream archive; "Ran 12 tests ... OK"
python -B -m unittest tests.test_handling_patch_locate
```

**Other copies: archive choice for V11.** The scan inflates the first 32 KiB of every `78 DA` candidate and also looks for raw `PSIN` headers. A hit means the `PSIN` block directory names the record struct `0x90779A14` or the root `0xC182020B`. Scanned: every top-level and pack archive that holds metadata PSOs and is under 2 GiB, plus `packs.rpf` (4.5 GiB) and `pack/story000/story000.rpf` (18.6 GiB, the story content pack, the most likely place for an override). Not scanned, to keep the load bounded on a machine that has crashed under parallel I/O: `levels.rpf` (76 GB world data), `audio.rpf`, `movies.rpf`, `anim.rpf`, `navmeshes.rpf`, `textures.rpf`, `shaders.rpf` and the two `*_bvh4` geometry packs. **Hypothesis:** they hold no handling copy, since their content types (world geometry, audio, video, animation, navmesh, textures, shaders, BVH) are not vehicle metadata. A hit would show up with `find-copies --rpf <archive>`.

## 7. Open questions

- The RPF9 TOC entry for `0x1C35B000`: its name/VFS path, flags, stored sizes and any per-entry hash. It is encrypted, so out of scope here.
- Which data-file type and content change set load the handling PSO. No plaintext registration was found (V8–V10).
- The `CHKS` checksum algorithm (90 common candidates fail, V7), and whether the game verifies it at load.
- Whether the game's loader needs each 64 KiB stream to stay in its original slot, or recomputes stream positions from the TOC sizes.
- Parent-chain inheritance semantics (§1.1, **Hypothesis**), and what the 40 zero bytes at record `+0x20..+0x47` hold at runtime.
- Names for the 39 unnamed top-level component types (§1.2, V13), and struct names for the 7 descriptive labels (`TyreData`, `FlyingHandling`, …). `0x6BBB5D79` = `VerticalFlyingHandlingData` should replace the tool label `VerticalFlyingHandling` (V13).
- Engine power / torque: no `EngineHandlingData` member besides `fOilVolume` has a name (V15b, V15f), so a tuner has no named power field yet.
- The runtime chain (§5.3): local player → vehicle, the per-entity set layout, the vtables of the top-level types outside the 9 that `static` covers (`DrivetrainHandlingData`, `SuspensionHandlingData`, …), and shared vs per-vehicle copy. All wait on the live session T061.
