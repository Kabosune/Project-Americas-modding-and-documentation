# Legacy-layout PSOs (`PSIN / PMAP / PSCH / PSIG / STNS / CHKS`)

## Overview

Most PSOs in `data.rpf` use the RAGE 9 layout described in [pso_rage9.md](pso_rage9.md):
`PSIN, LSCH, LENM, LSNS, LGID, LRSC, CHKS`, with little-endian payloads.
`tools/pso_decode.py` parses that layout.

`data.rpf` also holds **54** PSOs in an older layout. They lie at archive offsets
`0x1AD3E000..0x1C2B8690`. None of them has `LSCH`, `LENM`, `LSNS`, `LGID` or `LRSC`.
Instead they have:

| Count | Top-level sections, in file order |
| ---: | :--- |
| 51 | `PSIN, PMAP, PSCH, PSIG, STNS, CHKS` |
| 2 | `PSIN, PMAP, PSCH, PSIG, STDN, STNS, CHKS` |
| 1 | `PSIN, PMAP, PSCH, PSIG, STFN, STNS, CHKS` |

`pso_decode.parse_pso_bytes` rejects all 54 with `ValueError: Missing required section LSCH`.
**`pso_decode.py verify` counts all 54 as failures.** Its loop calls `parse_pso_bytes`
inside the `try` block that records failures, and `crosscheck` (V3) shows that all 54 fail
there. On the full archive, `verify` reports `1944/2135` passed, or 191 failures. 54 of those
are these legacy PSOs. The other 137 are RAGE 9 PSOs that parse but fail in the decode stage.
They are out of scope here (see Open questions).

`tools/pso_legacy_inspect.py` reads these PSOs at header level: the section list, the
`PMAP` block map, the `PSCH` struct and enum tables, `PSIG`, `STNS`/`STDN`/`STFN` sizes and
`CHKS`. It does not decode the instance data in `PSIN`.

Unlike RAGE 9 PSOs, the `PMAP`, `PSCH`, `PSIG` and `CHKS` payloads are **big-endian**.
`STNS` is little-endian. Every layout statement below is checked by
`pso_legacy_inspect.py verify`, which passes 54/54 on each of its 29 checks (V2), unless it is marked
**Hypothesis:**.

## Layout

### Framing

Each decompressed PSO is a flat run of sections. Each section has an 8-byte header:
`char[4] magic` followed by `u32 BE size`, where the size includes the header. This framing
is the same as in RAGE 9. The sections cover the whole buffer exactly, with no trailing bytes
(check `walk_exact`). All offsets below are from the **start of the section**, header
included.

Section sizes across the 54, in bytes and including the header (V1):

| Section | Min | Max | Present in |
| :--- | ---: | ---: | ---: |
| `PSIN` | 48 | 53,344 | 54 |
| `PMAP` | 56 | 136 | 54 |
| `PSCH` | 56 | 7,100 | 54 |
| `PSIG` | 12 | 92 | 54 |
| `STNS` | 24 | 4,312 | 54 |
| `STDN` | 24 | 88 | 2 |
| `STFN` | 940 | 940 | 1 |
| `CHKS` | 20 | 20 | 54 |
| whole PSO | 216 | 54,948 | 54 |

### `PSIN`: instance data

| Offset | Size | Field | Notes |
| :--- | :--- | :--- | :--- |
| `+0x00` | 8 | header | `PSIN`, size |
| `+0x08` | 8 | lead pad | always `70 × 8` (`pppppppp`), check `psin_lead_pad` |
| `+0x10` | … | blocks | placed at the offsets that `PMAP` gives |

There is no block table inside `PSIN`. In RAGE 9 the table sits at the start of `PSIN`; here
it lives in `PMAP`.

### `PMAP`: block map (big-endian)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x08` | 4 | u32 | `root_id` | 1-based index into the entries, always points to a block named after a `PSCH` struct (`pmap_root_is_struct`) |
| `+0x0C` | 4 | u32 | `unk_0c` | always 0 (`pmap_unk0c_zero`) |
| `+0x10` | 2 | u16 | `count` | number of entries |
| `+0x12` | 6 | — | pad | always `70 70 70 70 70 70` (`pmap_pad`) |
| `+0x18` | 16 × count | entry[] | entries | section size = `0x18 + 16·count` exactly (`pmap_exact`) |

Entry, 16 bytes:

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x0` | 4 | u32 | `name` | a `PSCH` struct hash (237 of 287 entries), or a small value below `0x100` (50 entries) |
| `+0x4` | 4 | u32 | `offset` | from the start of `PSIN`; 16-aligned, ascending, ≥ `0x10` (`pmap_blocks_aligned_ordered`) |
| `+0x8` | 4 | u32 | `unk_08` | always 0 (`pmap_entry_unk08_zero`) |
| `+0xC` | 4 | u32 | `size` | in bytes; `offset + size ≤ PSIN size` (`pmap_blocks_inside_psin`) |

Every `PSIN` byte from `+0x10` that no block covers is `0x70` (`psin_gaps_pad`). Example (`0x1C27CAC0`, first 56 of the
section's 72 bytes):

```text
00: 50 4D 41 50 00 00 00 48  00 00 00 02 00 00 00 00   PMAP size=0x48, root_id=2, unk_0c=0
10: 00 03 70 70 70 70 70 70  00 00 00 0C 00 00 00 10   count=3, pad | e1: name=0x0C off=0x10
20: 00 00 00 00 00 00 00 08  A8 9B 70 F0 00 00 00 20   e1: unk=0 size=8 | e2: name=0xA89B70F0 off=0x20
30: 00 00 00 00 00 00 00 10                            e2: unk=0 size=0x10
```

### `PSCH`: schema (big-endian)

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x08` | 4 | u32 | `count` | number of structs plus enums |
| `+0x0C` | 8 × count | index[] | index | `{u32 name_hash, u32 offset}`; offset is from the section start |
| `+0x0C + 8·count` | … | records | struct and enum records | contiguous, in index order, ending exactly at the section end (`psch_exact`) |

The first byte of each record gives its kind. Only `0` (struct) and `1` (enum) occur
(`psch_kinds_0_or_1`).

**Struct record**: a 12-byte header, then `n_members × 12` bytes.

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x0` | 1 | u8 | `kind` | 0 |
| `+0x1` | 1 | u8 | `unk_01` | 0 on all 686 named structs, 2 on the 3 structs indexed under name `0x00000100` (`psch_struct_unk01_nonzero_only_anon`) |
| `+0x2` | 2 | u16 | `n_members` | |
| `+0x4` | 4 | u32 | `size` | struct size in bytes; every `PMAP` block named after a struct is a whole multiple of it (`pmap_struct_blocks_whole`) |
| `+0x8` | 4 | u32 | `unk_08` | always 0 (`psch_struct_unk08_zero`) |

**Member**, 12 bytes:

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x0` | 4 | u32 | `name_hash` | `0x00000100` = anonymous element member, as in RAGE 9 |
| `+0x4` | 1 | u8 | `type` | see Field semantics |
| `+0x5` | 1 | u8 | `sub_type` | |
| `+0x6` | 2 | u16 | `offset` | inside the struct; always `< size` (`psch_member_offset_lt_size`) |
| `+0x8` | 4 | u32 | `ref` | meaning depends on `type` |

**Enum record**: a 4-byte header, then `n_values × 16` bytes.

| Offset | Size | Type | Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `+0x0` | 1 | u8 | `kind` | 1 |
| `+0x1` | 1 | u8 | `unk_01` | always 0 (`psch_enum_hdr_unk_zero`) |
| `+0x2` | 2 | u16 | `n_values` | |

Value, 16 bytes: `u32 name_hash`, `u32 unk_04`, `i64 value` (BE). `unk_04` is the same for
every value of an enum (`psch_enum_value_unk04_uniform`). Across all 662 values it is
`0x00000000` 638 times and `0xFFFFFFFF` 24 times; the 24 all come from the single PSO
`0x1C258500`.

Example (`0x1C2B8690`, first 48 bytes of `PSCH`):

```text
00: 50 53 43 48 00 00 00 74  00 00 00 01 82 5F 53 94   PSCH size=0x74, count=1, idx[0].hash
10: 00 00 00 14 00 00 00 07  00 00 00 28 00 00 00 00   idx[0].off=0x14 | struct: kind 0, 7 members, size 0x28, unk 0
20: 72 EA FB 24 0B 07 00 00  00 00 00 00 2E 30 02 B3   m0: hash, type 0x0B/0x07, +0x000, ref 0 | m1 ...
```

### `PSIG`: signatures (big-endian)

`(size − 8) / 4` u32 values with no header (`psig_exact`). The count always equals the
`PSCH` count (`psig_count_eq_psch_count`), and the totals over all 54 are 835 = 835 (V2).
Example: `50 53 49 47 00 00 00 0C 2E 05 6C AA` is one signature, for the one `PSCH` entry of
`0x1C2B8690`.

### `STNS`: string namespaces (little-endian)

| Offset | Size | Type | Field |
| :--- | :--- | :--- | :--- |
| `+0x08` | 4 | u32 LE | `count` |
| `+0x0C` | 8 × count | `{u32 LE ns_id, u32 LE size}` | descriptors |
| … | Σ size | bytes | blobs |
| … | < 16 | zero | pad, so that the payload length is a multiple of 16 (`stns_pad16_zero`) |

This matches the RAGE 9 `LSNS` layout, plus the trailing zero pad. Every blob size is a
multiple of 16 (`stns_blobs_mult16`). Namespace ids seen across all 54 PSOs: `0x0101` (51
times), `0x0204` (2), `0x0102` (1). One PSO (`0x1C2717B0`) has `count = 0`.

### `STDN` / `STFN`

These sections have a header and raw payload only. In every case the payload starts with
the same bytes as one `STNS` blob, at least 16 bytes in common (`string_sections_prefix_in_stns`):

* `STDN` (`0x1C27CAC0`, `0x1C243000`): the payload (16 B and 80 B) equals the whole `STNS`
  `ns 0x0101` blob.
* `STFN` (`0x1B7AE000`): the payload is 932 B, which is not a multiple of 16. Its first 928 B
  equal the 944 B `STNS` `ns 0x0102` blob, and the remaining 4 bytes differ from it.

### `CHKS`

Always 20 bytes: `u32 BE total_size` (equal to the PSO size, `chks_total_eq_size`),
`u32 BE checksum`, and the tag `zppp` (`chks_tag_zppp`). This matches RAGE 9.

## Field semantics

* **Root**: `PMAP.root_id` (1-based) selects the root block. 10 distinct root struct hashes
  occur. `0x542AAFDF` is the root of 36 of the 54 PSOs, `0xA89B70F0` of 6 and `0xEDAF33B4`
  of 5; seven others occur once each (V2). Only two struct names resolve through the
  `hash_resolver` cache: `0xA89B70F0 = CTuningFile` and `0x43A59E4A = CAISpeed`. Two
  resolved member names are `0x1E502F7B = Tunables` (the array in `CTuningFile`) and
  `0xAFD5E93E = Archetypes` (V4).
* **Small `PMAP` names (< `0x100`)**: 50 entries use the values `0x01`, `0x06`, `0x08` and
  `0x0C`. All 41 blocks named `0x01` are printable ASCII and end in NUL, so they are string
  pools (V2). **Hypothesis:** the small name is the element type id of a block of primitive
  values (e.g. `0x0C` for blocks of 8-byte pointers).
* **Member `ref` field** (V2):
  * `type 0x0E` (sub `0x01`, 185 members): `ref` is always the hash of an enum in the same
    PSO's `PSCH` (`psch_enum_refs_resolve`).
  * `type 0x0D` (226 members): the low 16 bits of `ref` always index an anonymous (`0x100`)
    member of the same struct, which is the element (`psch_array_refs_anon_member`). For the
    one `0x0D/0x04` member (`0x1C258500`, at `+0x050`, `ref = 0x40002`), the high 16 bits are 4.
    The next member is at `+0x070`, and that 32-byte gap holds 4 × the 8-byte element struct
    `0x4D36DF59` (V4). **Hypothesis:** the high 16 bits are a fixed
    element count.
  * `type 0x10` (sub `0x01`, 3 members): both 16-bit halves of `ref` index anonymous members
    of the same struct (`psch_map_refs_anon_members`). **Hypothesis:** these are the map's
    key and value.
  * `type 0x0C`, sub `0x00` (707 members): `ref` is a struct hash. 671 of them name a struct
    in the same `PSCH`; 36 name a struct that this PSO does not define. Subs `0x03` (8) and
    `0x04` (3) always have `ref = 0`.
* **Member type histogram** (`type/sub_type: count`, 3,250 members in total; V2):
  `0x00/00: 549`, `0x02/00: 1`, `0x05/00: 66`, `0x06/00: 30`, `0x06/01: 3`, `0x07/00: 955`,
  `0x08/00: 2`, `0x0B/02: 108`, `0x0B/03: 49`, `0x0B/07: 122`, `0x0B/08: 1`, `0x0B/0E: 2`,
  `0x0C/00: 707`, `0x0C/03: 8`, `0x0C/04: 3`, `0x0D/00: 45`, `0x0D/04: 1`, `0x0D/0A: 180`,
  `0x0E/01: 185`, `0x10/01: 3`, `0x13/00: 3`, `0x14/00: 188`, `0x24/00: 39`.
  **Hypothesis:** the ids follow the GTA V-era `PsoDataType` numbering used by public tools
  (`0x00` bool, `0x05` s32, `0x06` u32, `0x07` float, `0x0B` string (sub `0x07` =
  32-bit hash), `0x0C` struct (sub `0x03` = pointer), `0x0D` array, `0x0E` enum, `0x10`
  map, `0x14` 16-byte vector). Only the `ref` semantics above are verified. For example,
  the 4-byte spacing of runs of `0x07` members agrees with "float" but does not prove it.
* **Totals across the 54** (V2): 287 `PMAP` blocks, 835 `PSCH` entries (689 structs with
  3,250 members, 146 enums with 662 values), and 835 `PSIG` signatures.
* **Hypothesis (comparison with earlier titles):** this is the RAGE PSO layout of the GTA V
  / RDR2 era: big-endian `PMAP` + `PSCH` + `PSIG` + `CHKS`, as described by public GTA V
  tooling. Two differences from that recalled layout were observed here, and neither has
  been checked against the old files: `PMAP` has an extra zero u32 at `+0x0C` before the u16
  count (16 bytes of header fields instead of 12), and enum values are 16 bytes
  (`hash, unk, i64`) instead of 8. `STNS`/`STDN`/`STFN` replace the old
  `STRF`/`STRS`/`STRE` string sections, and `STNS` uses the RAGE 9 `LSNS` namespace-table
  shape.
* **Hypothesis:** the `STNS` blobs are encrypted string tables, like `LSNS`. Their sizes are
  multiples of 16, and in the examples they do not look like plain text; entropy was not
  measured. `STDN`/`STFN` look like unpadded or alternative copies of the same data.

## Verification

Run from the repo root with the game at the default `D:\Games\GTA6` (Python 3.13). Each
archive scan is a single pass over `data.rpf` (481,544,304 B) through `stream_scan.FileView`.

```text
V1  python -B tools/pso_legacy_inspect.py scan data.rpf
    -> "Found 54 legacy PSCH-layout PSO(s)"; layouts 51 / 2 / 1 as in the Overview table;
       "Size ranges ...": PSIN 48..53344, PMAP 56..136, PSCH 56..7100, PSIG 12..92,
       STNS 24..4312, CHKS 20..20, total 216..54948 (n=54), STFN 940..940 (n=1), STDN 24..88 (n=2);
       "PMAP block counts: 2=3, 3=6, 4=2, 5=6, 6=34, 7=3";
       "PSCH entry counts: 1=2, 2=3, 3=2, 4=2, 7=1, 10=6, 11=1, 12=1, 20=33, 21=3";
       "Offsets: 0x1AD3E000..0x1C2B8690"
    (same 54 with --start 0x1AD3E000 --end 0x1C2B9000)

V2  python -B tools/pso_legacy_inspect.py verify data.rpf --names      # exit 0
    -> "Legacy PSOs: 54 (0 parse error(s))", every one of the 29 checks "54/54";
       Totals: pmap_blocks=287, psch_entries=835, structs=689, members=3250, enums=146,
               enum_values=662, psig=835
       PMAP block names: small(<0x100)=50, struct=237
       PMAP blocks named 0x01: 41, printable-ASCII and NUL-terminated: 41
       Distinct root struct hashes: 10 (0x542AAFDF=36, 0xA89B70F0=6, 0xEDAF33B4=5, 7 x 1)
       STNS namespace ids: 0x0101=51, 0x0102=1, 0x0204=2
       Struct records by (name, unk_01): anon/2=3, named/0=686
       Enum value +0x04 field: 0x00000000=638, 0xFFFFFFFF=24; non-zero in PSO(s): 0x1C258500
       0x0C member refs by (sub_type, kind): 0x00 ref in PSCH=671, 0x00 ref not in PSCH=36,
               0x03 ref=0=8, 0x04 ref=0=3
       member type histogram as listed in Field semantics
       Distinct hashes resolved: struct 2/69, enum 0/17, member 227/499, enum_value 5/204

V3  python -B tools/pso_legacy_inspect.py crosscheck data.rpf
    -> "PSOs found by pso_decode.iter_rpf_psos: 2135 (legacy PSCH layout: 54)"
       "legacy 54  ValueError: Missing required section LSCH"
       "rage9 2081  parse OK"
    python -B tools/pso_decode.py verify data.rpf --max-mb 0 --limit 0      # exit 1
    -> "data.rpf: 1944/2135 passed", "Failures (191):"  (54 legacy + 137 RAGE 9 decode failures)

V4  python -B tools/pso_legacy_inspect.py inspect --offset 0x1C27CAC0 --members --names
    -> struct 0xA89B70F0(CTuningFile), member 0x1E502F7B(Tunables) type=0x0D/0x00;
       STNS ns=0x0101 16B; STDN 24B (payload 16B, first 16B equal STNS ns 0x0101); Checks: 29/29 passed
    python -B tools/pso_legacy_inspect.py inspect --offset 0x1C243000
    -> STNS ns=0x0101 80B; STDN 88B (payload 80B, first 80B equal STNS ns 0x0101)
    python -B tools/pso_legacy_inspect.py inspect --offset 0x1B7AE000
    -> STNS ns=0x0102 944B; STFN 940B (payload 932B, first 928B equal STNS ns 0x0102)
    python -B tools/pso_legacy_inspect.py inspect --offset 0x1C258500 --members --names
    -> struct 0x43A59E4A(CAISpeed); [ 3] +0x050 0x505019F7 type=0x0D/0x04 ref=0x40002,
       [ 4] +0x070 ...; struct 0x4D36DF59 size=8
    python -B tools/pso_legacy_inspect.py inspect --offset 0x1B9164A0 --members --names
    -> member 0xAFD5E93E(Archetypes) type=0x0D/0x00

V5  python -B tools/pso_legacy_inspect.py crosscheck common.rpf   # -> 0 PSOs
    python -B tools/pso_legacy_inspect.py crosscheck script.rpf   # -> 1009 PSOs, 0 legacy, 1009 parse OK

Offline: python -B -m unittest tests.test_pso_legacy_inspect   # synthetic PSO, 7 tests
```

`--names` loads the existing `hash_resolver` cache
(`D:\GTA6-work\hash_resolver\gta6_hash_cache.json`) plus the standard vocabulary. It never
harvests, so its resolve counts depend on that cache.

## Open questions

* What `type` ids `0x13`, `0x14`, `0x24` and `0x0B` subs `0x02/0x03/0x08/0x0E` are. Mapping
  them needs a `PSIN` instance decoder. That is a follow-up: a big-endian legacy decoder
  that reuses this tool's tables.
* `PSIN` instance encoding: pointer format, array header layout, and whether all instance
  data is big-endian.
* What `PSIG` signatures are computed from, and what the `CHKS` checksum algorithm is.
  A quick ad-hoc test of CRC-32, Adler-32 and JOAAT over the body found no match. That test
  is not part of the tool, so treat it as unverified.
* Why `unk_04` in enum values is `0xFFFFFFFF` in one PSO, and why `unk_01 = 2` appears on
  anonymous struct records.
* The 36 `0x0C/0x00` members whose `ref` names a struct that their PSO does not define.
* How `STFN` relates to its `STNS` blob (the last 4 bytes differ), and what `STDN` vs `STFN`
  vs namespace ids `0x0101/0x0102/0x0204` mean.
* Whether other archives (`levels.rpf`, `anim.rpf`, `packs.rpf`) hold legacy PSOs. Only
  `data.rpf`, `common.rpf` and `script.rpf` were scanned.
* The other 137 `pso_decode verify` failures on `data.rpf` are RAGE 9 decode errors such as
  `unpack_from requires a buffer of at least ...`, not legacy PSOs.
