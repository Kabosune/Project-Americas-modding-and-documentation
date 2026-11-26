# RAGE 9 PSO Binary Metadata Format Specification

RAGE 9 (GTA VI) stores structured game metadata (audio, tuning, animation, level placement, etc.) in an updated **little-endian PSO** container inside RPF9 archives (`data.rpf`, `levels.rpf`, `anim.rpf`). Even without decrypting the RPF9 TOC, these PSO files are stored **unencrypted** as zlib (`78 DA`) streams.

This specification is derived directly from binary analysis of real PSO assets in `data.rpf`, `levels.rpf`, and `anim.rpf` (no game executables inspected) and is implemented in [tools/pso_decode.py](../tools/pso_decode.py).

---

## 1. Container Framing

A decompressed RAGE 9 PSO file is a flat sequence of **7 contiguous sections**, each prefixed by an **8-byte big-endian section header**:

| Offset | Size | Type | Field | Description |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `char[4]` | `magic` | 4-byte ASCII section identifier |
| `0x04` | 4 | `uint32_be` | `section_size` | Total section size in bytes **including** this 8-byte header |

All payloads inside the sections are **little-endian** (except `CHKS`, whose header and size fields are big-endian). Every verified RAGE 9 PSO contains the following 7 sections in exact order:

| Order | Magic | Role | GTA V / RDR2 Equivalent |
| :---: | :--- | :--- | :--- |
| 1 | **`PSIN`** | Instance block table + 16-byte-aligned object data | `PSIN` + `PMAP` merged |
| 2 | **`LSCH`** | Little-endian Struct Schema definitions | `PSCH` (was big-endian) |
| 3 | **`LENM`** | Little-endian Enum definitions | `PSCH` enum records |
| 4 | **`LSNS`** | Little-endian String Namespace blobs (16B-aligned ciphertext) | `STRS` / `STRE` / `STRF` |
| 5 | **`LGID`** | Little-endian Global ID (RFC 4122 UUID) table | *(New in RAGE 9)* |
| 6 | **`LRSC`** | Little-endian `psoResourceData` (`PRD0`) master header (`88` bytes) | `PMAP` + runtime header |
| 7 | **`CHKS`** | Integrity trailer (`20` bytes: total size, checksum, `"zppp"`) | `CHKS` |

---

## 2. `LRSC` — Master Resource Header (`PRD0`)

Always **88 bytes** (`0x58`: 8-byte section header + 80-byte payload). It is a serialized `rage::psoResourceData` struct that holds the root instance ID and the exact entry counts for `LSCH`, `LENM`, and `PSIN`.

### Hex Example (`data.rpf @ 0x00012330`, file offset `0x049C`)

```text
049C: 4C 52 53 43 00 00 00 58  30 44 52 50 7A 00 00 00  LRSC...X0DRPz...
04AC: 00 00 00 00 00 00 00 00  03 00 00 00 00 00 00 00  ................
04BC: BB BB BB BB BB BB BB BB  BB BB BB BB BB BB BB BB  ................
04CC: BB BB BB BB BB BB BB BB  BB BB BB BB BB BB BB BB  ................
04DC: 06 00 00 00 03 00 00 00  BB BB BB BB BB BB BB BB  ................
04EC: 00 00 00 00 00 00 00 00                           ........
```

### Payload Layout (`LRSC + 0x08`, 80 bytes)

| Payload Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `char[4]` | `magic` | `"0DRP"` (LE `0x50524430` = `'PRD0'`) |
| `+0x04` | 4 | `uint32_le` | `version` | Always `122` (`0x7A` = ASCII `'z'`, matching `CHKS` `"zppp"`) |
| `+0x08` | 8 | `uint64_le` | `reserved_08` | Always `0` |
| `+0x10` | 4 | `uint32_le` | `root_id` | 1-based `psoStructId` of the root object in `PSIN` (e.g. `3`) |
| `+0x14` | 4 | `uint32_le` | `reserved_14` | Always `0` |
| `+0x18` | 32 | `uint64[4]` | `runtime_ptrs` | Filled with `0xBB` on disk (4 uninitialized 64-bit runtime pointers) |
| `+0x38` | 2 | `uint16_le` | `num_structs` | Number of struct definitions in `LSCH` |
| `+0x3A` | 2 | `uint16_le` | `num_enums` | Number of enum definitions in `LENM` |
| `+0x3C` | 2 | `uint16_le` | `num_blocks` | Number of instance block entries in `PSIN` |
| `+0x3E` | 2 | `uint16_le` | `reserved_3e` | Always `0` |
| `+0x40` | 8 | `uint64_le` | `runtime_ptr_5` | Filled with `0xBB` on disk |
| `+0x48` | 8 | `uint64_le` | `reserved_48` | Always `0` |

---

## 3. `PSIN` — Instance Block Table & Object Data

`PSIN` merges the old `PMAP` block directory and `PSIN` data buffer into a single section.

### Layout

1. **Block Directory** (`PSIN + 0x08`, `num_blocks * 16` bytes):
   Each 16-byte entry defines a 1-based block (`block_id = index + 1`):

   | Offset | Size | Type | Field | Notes |
   | :--- | :--- | :--- | :--- | :--- |
   | `+0x00` | 4 | `uint32_le` | `struct_hash` | Hash of the struct in `LSCH` (or synthetic ID `0x100`/`0x101`, or primitive type ID like `0x07`, `0x10`, `0x4A` for raw arrays/strings) |
   | `+0x04` | 4 | `uint32_le` | `data_size` | Exact unaligned byte length of this block's payload |
   | `+0x08` | 8 | `uint64_le` | `runtime_ptr` | Filled with `0xAA` on disk (patched to memory pointer at load time) |

2. **Alignment Padding** (`8` bytes):
   Because the section header is 8 bytes and each directory entry is 16 bytes, the directory ends at file offset `8 + 16 * num_blocks`. An **8-byte padding block of `0x70` (`"pppppppp"`)** pads the start of block data to a **16-byte boundary** (`16 + 16 * num_blocks`).

3. **Instance Data Blocks**:
   Each block `i` is stored contiguously, padded up to a **16-byte boundary**:
   ```text
   len(PSIN_payload) == num_blocks * 16 + 8 + sum(align16(block[i].data_size))
   ```

### Hex Example (`data.rpf @ 0x00012330`, file offset `0x0000`)

```text
0000: 50 53 49 4E 00 00 02 10  00 01 00 00 10 00 00 00  PSIN............  <- blk 1: hash=0x100, sz=0x10
0010: AA AA AA AA AA AA AA AA  01 01 00 00 18 00 00 00  ................  <- blk 2: hash=0x101, sz=0x18
0020: AA AA AA AA AA AA AA AA  60 59 6A CC A0 01 00 00  ........`Yj.....  <- blk 3: hash=0xCC6A5960, sz=0x1A0
0030: AA AA AA AA AA AA AA AA  70 70 70 70 70 70 70 70  ........pppppppp  <- 8B alignment pad
0040: 80 E6 B9 27 87 87 12 BD  09 83 FD B5 54 0C 85 7B  ...               <- blk 1 data (0x40..0x4F)
0050: ED E2 53 F7 80 E6 B9 27  F8 4F FA 61 4E 1C 25 5D  ...               <- blk 2 data (0x50..0x67, padded to 0x70)
0070: 01 00 00 00 00 00 00 00  ...                                        <- blk 3 data (0x70..0x20F, root!)
```

### `psoStructId` Pointer Encoding (64-bit)

All inter-block references (`POINTER64`, `STRING_POINTER64`, `ARRAY_ATARRAY`, `ARRAY_ATVECTOR`, `MAP_ATBINARYMAP`, `MAP_ATFLATHASHMAP`) store a `psoStructId` where:

```text
block_id_1based = sid & 0xFFFFF     # low 20 bits (0 = NULL)
byte_offset     = sid >> 20         # upper bits: byte offset within blocks[block_id]
```

**Hex proof (`data.rpf @ 0x00013000`, `struct 0x7622C7F9`):**
- `blocks[6]` (`hash=0x10`, `len=34`): `b"TEMP_0653AU_AAAA\x00TEMP_0653_TEMP_1\x00"`
- Field 0 (`STRING_POINTER64`): `06 00 00 00 00 00 00 00` → `sid = 0x00000006` → `block=6, offset=0` → `"TEMP_0653AU_AAAA"`
- Field 1 (`STRING_POINTER64`): `06 00 10 01 00 00 00 00` → `sid = 0x01100006` → `block=6, offset=0x11 (17)` → `"TEMP_0653_TEMP_1"`

---

## 4. `LSCH` — Struct Schema Definitions

`LSCH` contains `num_structs` **32-byte struct headers**, followed immediately by all **16-byte member definitions** concatenated in struct order:

```text
len(LSCH_payload) == num_structs * 32 + sum(struct[i].num_members) * 16
```

### Struct Header (32 bytes, `<IIQQIHH`)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `uint32_le` | `name_hash` | Struct name Jenkins hash (or synthetic `0x100`, `0x101` for map entries) |
| `+0x04` | 4 | `uint32_le` | `signature` | Schema version/layout signature hash |
| `+0x08` | 8 | `uint64_le` | `flags` | Observed values: `0x0`, `0x200`, `0x20C`, `0x300`, `0x30C`, `0x400` (`0x0C` marks synthetic map-entry structs) |
| `+0x10` | 8 | `uint64_le` | `members_ptr` | Filled with `0xAA` on disk |
| `+0x18` | 4 | `uint32_le` | `size` | Byte size of one instance of this struct |
| `+0x1C` | 2 | `uint16_le` | `unknown_1c` | Always `0` |
| `+0x1E` | 2 | `uint16_le` | `num_members` | Number of 16-byte member records belonging to this struct |

### Member Definition (16 bytes, `<IIBBHI`)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `uint32_le` | `name_hash` | Member name Jenkins hash (`0x00000100` = anonymous array/map element template or base-class struct) |
| `+0x04` | 4 | `uint32_le` | `offset` | Byte offset of field within parent struct |
| `+0x08` | 1 | `uint8` | `type_id` | `psoType` enum (see table below) |
| `+0x09` | 1 | `uint8` | `sub_type` | Subtype / string namespace index (e.g. `0x12` for `0x4D`, `0x0F` for `0x4F`) |
| `+0x0A` | 2 | `uint16_le` | `flags` | Type-dependent: element member index for arrays (`0x50`/`0x52`/`0x53`/`0x5C`), bit count for `BITSET` (`0x65`) |
| `+0x0C` | 4 | `uint32_le` | `referent_hash` | Type-dependent: struct hash (`0x05`), enum hash (`0x62`/`0x65`), fixed array count (`0x50`/`0x53`), or packed `(val_idx << 16) \| key_idx` for maps (`0x71`/`0x75`) |

### RAGE 9 `psoType` Field Type Table

All 44 `type_id` values empirically observed and decoded with **0 unknown hits** across `data.rpf` (full), `script.rpf` (full), `pack\story000\story000_script.rpf` (full), `anim.rpf`, `levels.rpf`, and `packs.rpf` (types whose exact C++ class name is inferred rather than string-confirmed are labeled **Hypothesis:**):

| `type_id` | `sub_type` | Name | Size (B) | Binary Layout in `PSIN` |
| :---: | :---: | :--- | :---: | :--- |
| `0x01` | `0x00` | `BOOL` | 1 | `uint8` (`0` = false, `1` = true) |
| `0x05` | `0x00` | `STRUCT` | `S.size` | Inline embedded struct (`referent_hash` = struct hash in `LSCH`) |
| `0x07` | `0x00` | `POINTER64` | 8 | `uint64 psoStructId` (`0` = NULL; target struct type comes from `blocks[bid].struct_hash`) |
| `0x08` | `0x00` | `GUID_REF` | 8 | `uint64` global ID handle/hash (100% correlated with non-empty `LGID` section) |
| `0x0C` | `0x00` | `HASH64_REF` | 8 | `uint64_le` (all 51/51 hits in `data.rpf` hold a 32-bit hash in low 4B and `0` in high 4B; **Hypothesis:** serialized `parStructure*` / 64-bit type-hash slot) |
| `0x0D` | `0x00` | `GUID128` | 16 | 16-byte little-endian GUID / 128-bit ID (`uuid.UUID(bytes_le=...)`; RFC 4122 UUIDv4 in `data.rpf`, 128-bit ID in `story000_script.rpf`; **Hypothesis:** `atGuid`) |
| `0x10` | `0x00` | `S8` | 1 | `int8` |
| `0x11` | `0x00` | `U8` | 1 | `uint8` (used e.g. for Swiss-table control bytes in `0x75`/`0x77`) |
| `0x12` | `0x00` | `S16` | 2 | `int16_le` |
| `0x13` | `0x00` | `U16` | 2 | `uint16_le` |
| `0x14` | `0x00` | `S32` | 4 | `int32_le` (signed) |
| `0x15` | `0x00` | `U32` | 4 | `uint32_le` (unsigned) |
| `0x16` | `0x00` | `S64` | 8 | `int64_le` |
| `0x17` | `0x00` | `U64` | 8 | `uint64_le` |
| `0x20` | `0x00` | `FLOAT16` | 2 | IEEE 754 binary16 `float16_le` |
| `0x21` | `0x00` | `FLOAT` | 4 | IEEE 754 `float32_le` |
| `0x30` | `0x00` | `VEC2V` | 8 | 2 × `float32_le` |
| `0x31` | `0x00` | `VEC3V` | 16 | 4 × `float32_le` (16-byte SIMD vector) |
| `0x32` | `0x00` | `VECTOR3` | 12 | 3 × `float32_le` (12-byte non-SIMD vector) |
| `0x33` | `0x00` | `VEC3V_ALT` | 16 | 4 × `float32_le` (16-byte SIMD vector) |
| `0x34` | `0x00` | `VEC4V` | 16 | 4 × `float32_le` (16-byte SIMD vector) |
| `0x36` | `0x00` | `MAT34V` | 64 | 16 × `float32_le` (4 × 16-byte `Vec3V` rows, 64 bytes) |
| `0x40` | `0x00` | `STRING_MEMBER` | `N` | Inline fixed-size NUL-terminated `char[N]` (`referent_hash` = `N`) |
| `0x42` | `0x00` | `STRING_POINTER64` | 8 | `uint64 psoStructId` pointing to NUL-terminated UTF-8/ASCII string in a `PSIN` char block (`hash=0x10`) |
| `0x44` | `0x00` | `STRING_ATSTRING` | 16 | 16-byte Small-String-Optimized (SSO) `atString` (see below) |
| `0x4A` | `0x00` | `ATFINALHASHSTRING` | 4 | `uint32_le` Jenkins hash |
| `0x4B` | `0x00` | `ATNONFINALHASHSTRING` | 4 | `uint32_le` hash (**Hypothesis:** `atHashValue` / non-final 32-bit hash string) |
| `0x4D` | `0x12` | `ATHASHSTRING32` | 4 | `uint32_le` hash in string namespace `sub_type` |
| `0x4F` | `0x0F` | `ATHASHSTRING64` | 8 | `uint64_le` hash in string namespace `sub_type` |
| `0x50` | `0x00` | `ARRAY_MEMBER` | `N * esz` | Fixed C array `T[N]` inline (`flags` = element member index, `referent_hash` = `N`) |
| `0x52` | `0x00` | `ARRAY_ATARRAY` | 16 | `uint64 psoStructId`, `uint16 count`, `uint16 capacity`, `uint32 pad` (`flags` = element member index) |
| `0x53` | `0x00` | `ARRAY_ATFIXEDARRAY` | `N * esz + 8` | Inline `T[N]` followed by `uint32 count`, `uint32 pad` (`flags` = elem index, `referent_hash` = `N`) |
| `0x54` | `0x00` | `ARRAY_ATFIXEDVECTOR` | `8 + N * esz` | Header-first fixed array: `uint32 capacity` (`= N`), `uint32 count`, followed by inline `T[N]` (`flags` = elem index, `referent_hash` = `N`; **Hypothesis:** `atFixedVector` / `atFixedArray` variant) |
| `0x5C` | `0x00` | `ARRAY_ATVECTOR` | 16 | `uint32 count`, `uint32 capacity`, `uint64 psoStructId` (`flags` = element member index) |
| `0x60` | `0x00` | `ENUM8` | 1 | `int8` enum value (`referent_hash` = enum hash in `LENM`) |
| `0x62` | `0x00` | `ENUM32` | 4 | `int32_le` enum value (`referent_hash` = enum hash in `LENM`) |
| `0x63` | `0x00` | `BITSET8` | `ceil(bits/8)` | `uint8` bitmask bytes (`flags` = bit count, `referent_hash` = enum hash in `LENM`) |
| `0x64` | `0x00` | `BITSET16` | `ceil(bits/16)*2` | `uint16_le` bitmask words (`flags` = bit count, `referent_hash` = enum hash in `LENM`) |
| `0x65` | `0x00` | `BITSET32` | `ceil(bits/32)*4` | `uint32_le` bitmask words (`flags` = bit count, `referent_hash` = enum hash in `LENM`) |
| `0x68` | `0x00` | `BITSET64` | `ceil(bits/64)*8` | `uint64_le` bitmask words (`flags` = bit count, `referent_hash` = enum hash in `LENM`) |
| `0x71` | `0x00` | `MAP_ATBINARYMAP` | 24 | `uint64 sorted`, `uint64 psoStructId`, `uint16 count`, `uint16 capacity`, `uint32 pad` (`referent_hash` = `(val_idx << 16) \| key_idx`) |
| `0x73` | `0x00` | `MAP_ATHASHMAP` | 16 | Open-addressed hash map: `uint32 capacity`, `uint32 count`, `uint64 psoStructId` (`referent_hash` = `(val_idx << 16) \| key_idx`) |
| `0x75` | `0x00` | `MAP_ATFLATHASHMAP` | 16 | Swiss-table flat hash map: `uint32 num_groups`, `uint32 count`, `uint64 psoStructId` (`referent_hash` = `(val_idx << 16) \| key_idx`) |
| `0x76` | `0x00` | `SET_ATHASHSET` | 16 | Open-addressed hash set: `uint32 capacity`, `uint32 count`, `uint64 psoStructId` (`referent_hash` = `key_idx` in low 16 bits) |
| `0x77` | `0x00` | `SET_ATFLATHASHSET` | 16 | Swiss-table flat hash set: `uint32 num_groups`, `uint32 count`, `uint64 psoStructId` (`referent_hash` = `key_idx` in low 16 bits) |

#### RAGE 9 SSO `STRING_ATSTRING` (`0x44`)

Always **16 bytes** (`PRIMITIVE_SIZES[0x44] = 16`). Byte `+0x0F` selects inline small-string optimization vs heap-backed `PSIN` storage:
- **Inline SSO (`buf[+0x0F] & 0x80 != 0`)**: string length `L = buf[+0x0F] & 0x7F` (`0..14`), stored inline at `buf[+0x00 : +0x00 + L]` (verified e.g. in `packs.rpf @ 0x08A49040` `blk#1`: `"pedprofiletags\x00\x8E"`, `"pickups\x00...\x87"`).
- **Heap-backed (`buf[+0x0F] & 0x80 == 0`)**: `<QHHI` (`uint64 psoStructId`, `uint16 length`, `uint16 capacity`, `uint32 flags` = `1`). If `sid == 0` or `length == 0`, the string is empty (`""`); otherwise `sid` points to `length` UTF-8 bytes in a `PSIN` char block (`hash=0x10`).

#### RAGE 9 Hash Maps & Sets (`0x73`, `0x75`, `0x76`, `0x77`)

- **Open-addressed (`0x73` `MAP_ATHASHMAP`, `0x76` `SET_ATHASHSET`)**: 16-byte header `<IIQ` (`uint32 capacity`, `uint32 count`, `uint64 psoStructId`). `psoStructId` points to a contiguous array of `capacity` slots (entry structs for `0x73`, raw key elements for `0x76`). Empty slots have all-zero key bytes; across all verified instances in `data.rpf` (27/27) and `packs.rpf` (10/10), the number of non-zero key slots equals `count` exactly.
- **Swiss-table (`0x75` `MAP_ATFLATHASHMAP`, `0x77` `SET_ATFLATHASHSET`)**: 16-byte header `<IIQ` (`uint32 num_groups`, `uint32 count`, `uint64 psoStructId`). `psoStructId` points to `num_groups` synthetic group structs (`0x00000100` / `0x00000101` / etc.) containing:
  - `uint8 control[16]` (`type=0x50` of `0x11`): `0x80` = empty slot, `0x00..0x7F` = occupied slot (H2 hash tag)
  - `Entry entries[16]` (`type=0x50` of `0x05` for `0x75` maps, or `type=0x50` of the key type such as `0x4F` for `0x77` sets).
- **Helper-member ownership**: Maps (`0x71`, `0x73`, `0x75`) pack `(val_idx << 16) | key_idx` into `referent_hash`, while sets (`0x76`, `0x77`) store only `key_idx` in the low 16 bits (high 16 bits are `0`). Decoders must only mark `key_idx` as a skipped anonymous (`0x00000100`) helper for `0x76`/`0x77`, not index `0`.

---

## 5. `LENM` — Enum Definitions

`LENM` contains `num_enums` **24-byte enum headers**, followed by all **16-byte enum value entries** concatenated in enum order:

```text
len(LENM_payload) == num_enums * 24 + sum(enum[i].num_values) * 16
```

### Enum Header (24 bytes, `<IIQII`)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `uint32_le` | `name_hash` | Enum name Jenkins hash |
| `+0x04` | 4 | `uint32_le` | `signature` | Enum schema signature hash |
| `+0x08` | 8 | `uint64_le` | `values_ptr` | Filled with `0xEE` on disk |
| `+0x10` | 4 | `uint32_le` | `num_values` | Number of 16-byte value entries |
| `+0x14` | 4 | `uint32_le` | `reserved` | Always `0` |

### Enum Value Entry (16 bytes, `<qII`)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x00` | 8 | `int64_le` | `value` | Enumerator numeric value |
| `+0x08` | 4 | `uint32_le` | `name_hash` | Enumerator name Jenkins hash |
| `+0x0C` | 4 | `uint32_le` | `reserved` | Always `0` |

### Hex Example (`data.rpf @ 0x00014000`, `LENM` header #0 + first 2 values)

```text
06E0: 1A C5 7F F2 B4 44 85 C1  EE EE EE EE EE EE EE EE  <- enum 0xF27FC51A, sig=0xC18544B4, ptr=0xEE..
06F0: 05 00 00 00 00 00 00 00                           <- num_values = 5
...
0770: 00 00 00 00 00 00 00 00  34 5B B6 9C 00 00 00 00  <- value=0, hash=0x9CB65B34
0780: 01 00 00 00 00 00 00 00  A2 06 9D 7C 00 00 00 00  <- value=1, hash=0x7C9D06A2
```

---

## 6. `LSNS` — String Namespaces

`LSNS` stores a table of namespace-tagged opaque blobs (100% of non-empty blobs are exact multiples of **16 bytes** with high entropy, consistent with block-encrypted string tables analogous to `STRE` in GTA V / RDR2).

### Payload Layout (`LSNS + 0x08`)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `uint32_le` | `num_namespaces` | `0`, `1`, or `2` |
| `+0x04` | `8 * N` | `Desc[N]` | `descriptors` | Each descriptor: `uint32_le namespace_id`, `uint32_le blob_size` |
| `+0x04 + 8*N` | `sum(blob_size)` | `bytes` | `blobs` | Concatenated 16-byte-aligned encrypted string blobs |

Observed `namespace_id` values: `0x0101` (most common), `0x0113`, `0x0211`.

### Hex Example (`data.rpf @ 0x001C0000`, `cnt = 2`, payload = `212` bytes)

```text
00: 02 00 00 00              <- num_namespaces = 2
04: 01 01 00 00 B0 00 00 00  <- desc[0]: ns_id = 0x0101, size = 0xB0 (176B)
0C: 13 01 00 00 10 00 00 00  <- desc[1]: ns_id = 0x0113, size = 0x10 (16B)
14: 60 7C F2 7C ...          <- 176B + 16B = 192B (4 + 16 + 192 = 212B exact)
```

---

## 7. `LGID` — Global IDs (UUID Table)

When empty, `LGID` is just its 8-byte header (`4C 47 49 44 00 00 00 08`). When populated, it holds a `uint32_le count` followed by `count` standard 16-byte **RFC 4122 UUIDv4** values:

```text
len(LGID_payload) == 0  OR  4 + count * 16
```

### Hex Example (`data.rpf @ 0x001C8000`, `count = 2`, payload = `36` bytes)

```text
00: 02 00 00 00                                      <- count = 2
04: 07 50 B3 18 CA FD EA 4D 97 C1 AB 1D 9E 31 E0 D4  <- 0750b318-cafd-ea4d-97c1-ab1d9e31e0d4
14: 6A 66 20 08 5D 1D 35 43 93 66 A8 C1 6B 34 8F EF  <- 6a662008-5d1d-3543-9366-a8c16b348fef
```

Across all verified files, `LGID` is non-empty **if and only if** the file contains `type_id = 0x08` (`GUID_REF`) fields.

---

## 8. `CHKS` — Integrity Trailer

Always **20 bytes** (`0x14`) at the end of the PSO file:

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `char[4]` | `magic` | `"CHKS"` |
| `0x04` | 4 | `uint32_be` | `section_size` | Always `20` (`0x00000014`) |
| `0x08` | 4 | `uint32_be` | `total_file_size` | Exact decompressed byte length of the entire PSO file (including `CHKS`) |
| `0x0C` | 4 | `uint32_be` | `checksum` | 32-bit integrity checksum |
| `0x10` | 4 | `char[4]` | `tag` | Always `"zppp"` (`7A 70 70 70`) |

---

## 9. Tooling & Verification

Use [tools/pso_decode.py](../tools/pso_decode.py) to scan, inspect, decode to JSON, or batch-verify RAGE 9 PSO files:

```powershell
# Scan an RPF9 archive for unencrypted PSO files
python tools/pso_decode.py scan d:\Games\GTA6\data.rpf --max-mb 16 --limit 20

# Inspect sections, LSCH structs, LENM enums, LGID UUIDs, and LSNS namespaces
python tools/pso_decode.py inspect d:\Games\GTA6\data.rpf --offset 0x12330

# Recursively decode a PSO instance tree into JSON
python tools/pso_decode.py decode d:\Games\GTA6\data.rpf --offset 0x13000 --include-schema

# Automated batch verification across RPF9 archives
python tools/pso_decode.py verify d:\Games\GTA6\data.rpf d:\Games\GTA6\levels.rpf d:\Games\GTA6\anim.rpf --max-mb 64 --limit 100
```

### Automated Verification Results

#### Full `data.rpf` sweep

```powershell
python -B tools/pso_decode.py verify data.rpf --max-mb 0 --limit 0
```

- **2,081 / 2,081 RAGE 9 PSOs passed (100.00%)** (`2,081 / 2,135` total zlib-wrapped PSOs; the remaining **54** are legacy big-endian `PMAP`/`PSCH` PSOs documented in [pso_legacy_psch.md](pso_legacy_psch.md), which fail `parse_pso_bytes` with `Missing required section LSCH`):
  - **44,672** schema structs, **291,558** schema members, **13,540** schema enums parsed with exact byte accounting across all 7 sections (`PSIN`, `LSCH`, `LENM`, `LSNS`, `LGID`, `LRSC`, `CHKS`).
  - **377,560** struct instances and **2,122,147** fields recursively decoded into valid JSON with **`Unknown types hit: None`** and **0 RAGE 9 decode errors**.

#### Full `script.rpf` + `pack\story000\story000_script.rpf` sweep

```powershell
python -B tools/pso_decode.py verify script.rpf pack\story000\story000_script.rpf --max-mb 0 --limit 0
```

- **3,127 / 3,127 RAGE 9 PSOs passed (100.00%)** (`1,009 / 1,009` in `script.rpf`, `2,118 / 2,118` in `story000_script.rpf`):
  - **56,817** schema structs, **479,319** schema members, **9,305** schema enums.
  - **558,051** struct instances and **2,010,890** fields recursively decoded into valid JSON with **`Unknown types hit: None`** and **0 errors**.

#### Bounded multi-archive sample (`anim.rpf`, `levels.rpf`, `packs.rpf`)

```powershell
python -B tools/pso_decode.py verify anim.rpf levels.rpf packs.rpf --max-mb 256 --limit 500
```

- **441 / 441 RAGE 9 PSOs passed (100.00%)** across `anim.rpf` (1/1), `levels.rpf` (6/6), and `packs.rpf` (434/434):
  - **4,043** schema structs, **40,770** schema members, **1,211** schema enums.
  - **24,638** struct instances and **132,610** fields recursively decoded into valid JSON with **`Unknown types hit: None`** and **0 errors**.

---

## 10. Open Questions

- **Exact C++ class names for rare `psoType` IDs**: Binary layouts are empirically verified for `0x0C` (8B hash/type ref), `0x0D` (16B GUID/128-bit ID), `0x4B` (4B hash), and `0x54` (header-first fixed array), but their exact RAGE 9 C++ type names (`parStructure*` / `atGuid` / `atHashValue` / `atFixedVector`) are hypotheses pending further schema name correlation.
- **Exact distinction between `0x31` (`VEC3V`) and `0x33` (`VEC3V_ALT`)**: Both are 16-byte 4-float SIMD vectors; distinguishing their semantic C++ types (e.g. `Vec3V` vs `QuatV` or color/direction subtype) requires further schema correlation.
- **Unscanned regions of multi-GB archives**: Full sweeps of `packs.rpf` (4.8 GB), `anim.rpf` (4.4 GB), and `levels.rpf` (76 GB) beyond the first 256 MiB may reveal additional rare `psoType` IDs (e.g., `0x22` `DOUBLE` or `0x61` `ENUM16`, which are already implemented in `pso_decode.py` but not yet hit in the verified subsets).
