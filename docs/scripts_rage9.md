# RAGE 9 Script Archives (`script.rpf` & `story000_script.rpf`)

Hex-backed binary analysis of GTA 6's two script RPF9 containers in `d:\Games\GTA6`:
- `d:\Games\GTA6\script.rpf` (`4,358,960` bytes / `4.16 MB`)
- `d:\Games\GTA6\pack\story000\story000_script.rpf` (`78,023,728` bytes / `74.41 MB`)

All findings below are derived strictly from archive metadata and asset payloads (zero executable analysis).

### Changes in T067 (what changed and why)

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| `script.rpf` Nested #1 spans `0xC4000..0x428330` (to EOF). | It ends at `0x4282B0`. The last `0x80` bytes (`0x4282B0..0x428330`) are the root archive's EOF trailer (root `u3 = 0x80`). | Each RPF9 archive ends with a `u3`-byte trailer (see [rpf9.md](rpf9.md), EOF trailer); Nested #1's own trailer is `0x422000..0x4282B0` (V2). |
| `story000_script.rpf` Nested #1 holds 741 encrypted `.ysc` resources. | It holds **745**: 741 start at 4 KB boundaries and **4 are packed at 16-byte alignment** (`0x605D0`, `0xFBE0D0`, `0x22965E0`, `0x2BDC120`). 745 = the nested `entry_count`. | `script_inspect.py encrypted` now also counts zero-headed resources that start at 16-byte (not 4 KB) offsets (V1). |
| `0x3123000` is an unexplained "high-entropy non-zero-header page". | It is Nested #1's EOF trailer, `0x3123000..0x3126E30` = `u3 = 0x3E30` bytes. | V2. |
| Nested #3's file at `0x4A38000` is `199,728` B. | That span runs to EOF and includes Nested #3's trailer (`0x4A68B00..0x4A68B50`) and the root trailer (`0x4A68B50..0x4A68C30`), so the file is at most `199,424` B. | V2 trailer offsets. |

---

## 1. Archive Hierarchy & Nested RPF9 Layout

Both top-level script archives use root RPF9 `key_id = 0xC0A92754` (`KEY_D`, shared with `audio.rpf`) and `version_flags = 0x00090F01`. Their root `entry_count` equals the exact number of 4 KB-aligned nested RPF9 (`9FPR`) sub-archives they contain.

### 1.1 `script.rpf` (`4,358,960` bytes, 2 nested RPF9s)

| Sub-archive | Offset Range | Size | RPF9 `u1` / `u2` / `u3` | `entry_count` | `key_id` | `ver` | Contents |
| :--- | :--- | ---: | :--- | ---: | :--- | :--- | :--- |
| **Root** | `0x00000000` | `4,358,960` | `0x260` / `0x240` / `0x80` | `2` | `0xC0A92754` | `0x90F01` | Container for Nested #0 & #1 |
| **Nested #0** | `0x00001000..0x000C4000` | `798,720` | `0x480` / `0x460` / `0x40` | `2` | `0x5A5B4C6F` | `0x90F01` | 1 encrypted RSC (`0x2000`) + 1 unencrypted 2.70 MB RAGE 9 Binary Object Graph (`0x53000`) |
| **Nested #1** | `0x000C4000..0x004282B0` | `3,556,016` | `0x11F10` / `0xEF90` / `0x62B0` | `1,012` | `0xDA72573E` | `0x90F02` | **1,012 unencrypted RAGE 9 PSOs (`PSIN`)**, all root `LSCH = 0xDE396FE2` (`1,012/1,012` `CHKS` verified) |

> **Root trailer:** `0x004282B0..0x00428330` (`0x80` B = root `u3`).

> **Note on `key_id = 0x5A5B4C6F`:** Nested #0 of `script.rpf` introduces a 5th RPF9 `key_id` not seen among the 22 top-level `.rpf` headers.

### 1.2 `story000_script.rpf` (`78,023,728` bytes, 4 nested RPF9s)

| Sub-archive | Offset Range | Size | RPF9 `u1` / `u2` / `u3` | `entry_count` | `key_id` | `ver` | Contents |
| :--- | :--- | ---: | :--- | ---: | :--- | :--- | :--- |
| **Root** | `0x00000000` | `78,023,728` | `0x2B0` / `0x280` / `0xE0` | `4` | `0xC0A92754` | `0x90F01` | Container for Nested #0–#3 |
| **Nested #0** | `0x00001000..0x00018000` | `94,208` | `0x8A0` / `0x810` / `0x140` | `13` | `0xDA72573E` | `0x90F01` | **12 encrypted non-RSC files** (+1 root dir = 13), 22 × 4 KB payload pages (`0x2000..0x17FFF`), no 16-byte zeroed RSC header |
| **Nested #1** | `0x00018000..0x03127000` | `51,441,664` | `0xE5F0` / `0xBB70` / `0x3E30` | `745` | `0xDA72573E` | `0x90F02` | **745 encrypted compiled script (`zscript`) resources**: 741 at 4 KB boundaries + 4 packed at 16 B (`0x27000..0x3122FFF`) + 1 non-`00*16` page (`0x0716000`); EOF trailer `0x3123000..0x3126E30` |
| **Nested #2** | `0x03127000..0x04A37000` | `26,279,936` | `0x28500` / `0x22AC0` / `0x199F0` | `2,309` | `0xDA72573E` | `0x90F02` | **2,309 unencrypted RAGE 9 PSOs (`PSIN`)**, all root `LSCH = 0xF4FC446B` (`2,309/2,309` `CHKS` verified, `75.67 MB` decompressed) |
| **Nested #3** | `0x04A37000..0x04A68B50` | `203,600` | `0x330` / `0x320` / `0x50` | `1` | `0xDA72573E` | `0x90F01` | **1 encrypted non-RSC file** @ `0x4A38000` (≤ `199,424` B, prefix `1f f8 39 11`); trailer `0x4A68B00..0x4A68B50`. Root trailer `0x4A68B50..0x4A68C30` (`0xE0`). |

> **Payload start rule:** In all nested RPF9s, the payload region begins at `nested_start + align4096(hdr.u1)` (e.g., `0x18000 + align4096(0xE5F0) = 0x27000` in `story000_script.rpf` Nested #1).

---

## 2. 64 KB Chunked Zlib & Mixed Raw-Stored-Chunk Reassembly

Unencrypted payloads inside RPF9 (both binary resources and PSOs) are split into **64 KB (`0x10000`) chunks** matching Xbox Velocity Architecture hardware Zlib:

1. **Compressed chunks (`78 DA`):** Each compressed chunk is a standalone zlib stream (`CMF=0x78, FLG=0xDA`) decompressing to `65,536` bytes (or `< 65,536` for the final chunk). The next chunk starts at `align16(prev_chunk_end)`.
2. **Intermediate raw (uncompressed) 64 KB chunks:** When a 64 KB block is incompressible, RPF9 stores the **raw uncompressed `0x10000` bytes** starting at `align16(prev_chunk_end)`, and the following compressed chunk resumes with `78 DA` at `align16(prev_chunk_end) + 0x10000`.
   - Verified in `story000_script.rpf` Nested #2 (e.g., `stream[30]` @ `0x31B7BE0`: gap after `prev_end` is `65,545 = 9 (align16 pad) + 65,536 (raw chunk)`).
3. **Raw (uncompressed) tail chunks:** When the final `< 64 KB` tail chunk (commonly `LSNS` + `LGID` + `LRSC` + `CHKS`) does not compress smaller than its raw size, it is stored **uncompressed** immediately after `align16(last_zlib_end)`.
   - Verified on **34 PSOs** in `story000_script.rpf` Nested #2 (39 total files with raw intermediate or tail chunks); appending the raw tail chunk yields **2,309 / 2,309 (100.0%) exact `CHKS` declared-size matches** (e.g. PSO @ `0x3212000`: `65,536` zlib + `5,696` raw tail = `71,232` == `CHKS.declared_size`).
4. **Tight 16-byte packing for small files:** While all 2,309 PSOs in `story000_script.rpf` Nested #2 are 4 KB-aligned, `script.rpf` Nested #1 packs **311 of its 1,012 small PSOs** at 16-byte (`0x10`) boundaries rather than 4 KB boundaries (701 at `0x1000`, 311 at `0x10`).

---

## 3. Compiled Scripts (`.ysc` / `scrProgram`) — Encryption & Forensic Fingerprint

### 3.1 On-Disk Layout (`story000_script.rpf` Nested #1 & `script.rpf` Nested #0)

Compiled RAGE 9 script resources (`.ysc`) are stored in **`story000_script.rpf` Nested #1 (`745` entries: `741` 4 KB-aligned, `49.87 MB`, plus 4 small ones packed at 16 B)** and **`script.rpf` Nested #0 (`1` entry @ `0x2000`, `331,760` bytes)**:

- **Alignment:** 741/745 entries start on a **4 KB (`0x1000`)** boundary. The other 4 are packed at 16-byte alignment behind a preceding entry. The statistics below cover the 741 4 KB-aligned entries.
- **16-byte Zeroed RSC Placeholder (`+0x00..+0x0F`):** All 16 bytes are `0x00`, matching the zeroed RSC header placeholder used for RAGE 9 binary resources across RPF9.
- **Encrypted Payload (`+0x10..`):** Immediately follows the 16 zero bytes. Every entry's encrypted payload length is padded to a **16-byte multiple** (`740/741` end on `mod 16 == 0`; the 1 entry ending on `mod 16 == 15` has `0x00` as its final ciphertext byte).

```text
Offset    00 01 02 03 04 05 06 07 08 09 0A 0B 0C 0D 0E 0F
00027000: 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00   (16-byte zeroed RSC placeholder)
00027010: 99 35 b8 4f f8 b9 2d 19 97 b8 93 0e d4 05 79 64   (encrypted compressed scrProgram)
```

- **Size distribution across the 741 story scripts:**
  - Min: `96 B` | Median: `32,624 B` | Max: `4,370,688 B` (`4.17 MB` @ `0x02652000`) | Total: `49,869,152 B` (`47.56 MB`).
- **Top 5 largest encrypted scripts in `story000_script.rpf` Nested #1:**
  - `0x02652000`: `4,370,688 B` (slot `4,374,528 B`, prefix `4263`)
  - `0x0151C000`: `1,922,208 B` (slot `1,925,120 B`, prefix `af93`)
  - `0x02049000`: `1,525,984 B` (slot `1,527,808 B`, prefix `d0f3`)
  - `0x013C0000`: `1,422,016 B` (slot `1,425,408 B`, prefix `3d56`)
  - `0x01872000`: `943,712 B` (slot `946,176 B`, prefix `af93`)

### 3.2 Empirical 32-Key-Slot Fingerprint

Without inspecting any executable, statistical analysis of the `+0x10` headers across all 741 entries in `story000_script.rpf` Nested #1 reveals:

1. **Exactly 32 distinct 2-byte prefixes** appear at `+0x10..+0x11`, distributed uniformly (`15` to `33` scripts per slot, mean `23.16`):
   `9935(33), af93(33), 5f73(31), d0f3(28), feb4(28), acb8(27), f0b3(25), daeb(25), 9fd9(25), 955e(25), c0ca(24), 4263(24), cfd1(24), 3641(24), 2549(23), cfcc(23), caef(23), 14f0(23), 310b(23), e1d3(22), 32bf(21), 105e(21), 64ee(21), aae5(21), 3d56(21), 6fb6(20), 1333(19), 34c0(19), 5625(18), 8aa6(17), cc3d(15), 8b94(15)`.
   - The single encrypted RSC in `script.rpf` Nested #0 (`0x0002000`) also uses slot `daeb` (`da eb 47 b8 30 6d 23 c2 ...`).
2. **Bit-preserving similarity within each slot:** Entries sharing a 2-byte prefix also share most bits of bytes `2..7`:
   ```text
   script.rpf @ 0x0002010: da eb 47 b8 30 6d 23 c2 ...
   story000   @ 0x00BF010: da eb 5f b8 30 6d e3 c2 ...
   story000   @ 0x0736010: da eb 7f b9 30 69 23 c2 ...
   story000   @ 0x0AAC010: da eb 47 b8 36 71 23 42 ...
   ```
   A block cipher in ECB/CBC mode would exhibit full avalanche across all 16 bytes from any 1-bit plaintext difference. The observed 1–2 bit differences in bytes `2..7` prove that:
   - The underlying plaintext begins with a **zlib `78 DA` header** compressing a RAGE 9 `scrProgram` header (whose leading zero fields produce nearly identical initial deflate Huffman headers), and
   - The encryption is a **32-slot byte/bit-preserving stream-cipher or XOR keystream transform** (**Hypothesis:** a counter-mode cipher where entries sharing a slot share a key/IV, so ≤ 32 distinct key/IV pairs are in use) (analogous in role to GTA V / RDR2's multi-key NG script encryption, but using 32 slots instead of 101).
3. **Same cipher on non-RSC entries:** `story000_script.rpf` Nested #0 (`0x02000`, `1f f8 11 5b...`) and Nested #3 (`0x4A38000`, `1f f8 39 11...`) share the prefix `1f f8`, and Nested #0 `0x07000` (`5a 7a c4 7b...`) and `0x13000` (`5a 7a c5 79...`) share `5a 7a`.
4. **Two non-`00*16` pages in `story000_script.rpf` Nested #1:**
   - `0x0716000` (`5,296` B): preceded by a non-zero 16-byte header (`00 fe 9f fc 0b f4 85 01 5e 00 00 00 00 00 00 00`) followed by `78 da dc 59 ...` which inflates `5,796` structured bytes (`0x800000xx` flags and `-1` sentinels) before hitting `invalid distance too far back` at relative offset `0x59F`.
   - `0x3123000`: not a resource. It is Nested #1's EOF trailer (`u3 = 0x3E30`, `0x3123000..0x3126E30`).

### 3.3 Comparison with GTA V / RDR2 `scrProgram` (`.ysc`)

In GTA V (RAGE 7) and RDR2 (RAGE 8), a compiled `.ysc` is a `pgBase`-derived `scrProgram` resource (code page table, code size, statics/globals count, native hash count + native table pointer, string page table, script name pointer/hash, argument count) whose bytecode/opcodes and native hashes live inside the resource virtual segment. In GTA 6 (RAGE 9):
- **Compiled `.ysc` bytecode, `scrProgram` headers, native hash tables, and string pages** in `story000_script.rpf` Nested #1 (`741` scripts) and `script.rpf` Nested #0 (`0x2000`) are **encrypted at rest** under the 32-slot stream transform described above, so raw opcodes and native hashes are not readable in plaintext from the `.rpf` files alone.
- **Companion script metadata** — both the **2.70 MB RAGE 9 Binary Object Graph** (`script.rpf` Nested #0 @ `0x53000`) and all **3,321 Script PSOs** (`script.rpf` Nested #1 + `story000_script.rpf` Nested #2) — are stored **completely unencrypted** (64 KB zlib).

---

## 4. Unencrypted 2.70 MB RAGE 9 Binary Object Graph (`script.rpf` @ `0x53000`)

Reassembling all **42 × 64 KB zlib chunks** starting at `0x00053000` in `script.rpf` Nested #0 produces a **`2,702,384`-byte (`0x293C30`)** unencrypted RAGE 9 binary resource containing **30,683** typed objects in a hash-keyed graph (no plaintext ASCII names; all keys and types are 32-bit hashes).

### 4.1 Resource Header (`0x00..0x27`) & Object Offset Table (`0x28..0x3BF00`)

```text
0000: 00 00 00 00 00 00 00 00  00 00 00 00 00 00 00 00  (pgBase / vtable placeholder)
0010: 00 00 00 00 db 77 00 00  00 00 00 00 00 00 00 00  (+0x14: object_count = 0x77DB = 30,683)
0020: 00 00 00 00 00 00 00 00  00 bf 03 00 00 00 00 00  (+0x28: object_offsets[0] = 0x03BF00)
0030: 20 bf 03 00 00 00 00 00  40 bf 03 00 00 00 00 00  (object_offsets[1] = 0x03BF20, [2] = 0x03BF40)
```

| Offset | Size | Field | Value / Description |
| :--- | :--- | :--- | :--- |
| `0x00` | `0x14` | `reserved / pgBase` | Zeroed |
| `0x14` | `4` | `object_count` | `30,683` (`0x77DB`) |
| `0x18` | `0x10` | `reserved` | Zeroed |
| `0x28` | `8 * N` | `object_offsets[N]` | Monotonically increasing 64-bit offsets (`0x03BF00 .. 0x293C00`); table ends at `0x28 + 30683 * 8 = 0x03BF00` (`== object_offsets[0]`) |

### 4.2 Internal Tagged Pointers (`0x71717171`)

Inside the `30,683` objects, internal pointers are encoded as **8-byte tagged offsets** (`30,200` occurrences):
- Low `uint32`: byte offset from the start of the decompressed blob pointing to **`target_object_base + 8`** (skipping the target's 8-byte header slot).
- High `uint32`: constant sentinel **`0x71717171`** (`"qqqq"` in ASCII).

### 4.3 Object Node Types

1. **Top-Level Named / Flagged Entries (`483` objects, `q0 != 0`):**
   - `+0x00`: `uint32 name_hash`, `+0x04`: `uint32 flags` (`0xFFFF0000` for 375 entries of type `0xC48AB516`; `0x00000000` for 86 entries; `0x00010000..0x00080000` for 12 entries).
   - `+0x08`: `uint32 type_hash` (top types: `0xC48AB516` × 375, `0xB0399A69` × 44, `0xD72178E2` × 23, `0x01FF9FAD` × 11).
   - `+0x10`: `0x71717171`-tagged pointer to child node (or inline IEEE-754 float payload, e.g. `entry[7862]` @ `0x157670`).
2. **Typed Hash Nodes (`19,906` objects, `q0 == 0`, `q1 != 0x14`):**
   - `16,624` × 32-byte nodes, `1,641` × 48-byte nodes, `1,641` × 64-byte nodes.
   - `+0x08`: `uint32 type_hash` (top 32B types: `0xD2AFC0B6` × 3,165, `0x6503B274` × 3,043, `0xB24165EB` × 2,491, `0xA03E7C22` × 1,935, `0x114CE194` × 1,935, `0xA12C8B39` × 1,641, `0xFC86DDE2` × 1,230).
   - `+0x10`: `0x71717171`-tagged pointer to an `atArray` container or child node.
3. **`atArray` / `atBinaryMap` Containers (`10,294` objects, `q0 == 0`, `q1 == 0x14`, `46,334` total elements):**
   ```text
   03bf40: 00 00 00 00 00 00 00 00  14 00 00 00 00 00 00 00  (q0=0, type_tag=0x14)
   03bf50: 66 00 00 00 66 00 00 00  10 00 00 00 00 00 00 00  (count=102, capacity=102, stride=16)
   03bf60: 00 00 00 00 00 00 00 00  4e a0 87 53 00 00 00 00  (pad + element_type_hash=0x5387A04E)
   03bf70: ae c2 6b ef 00 00 00 00  d8 c5 03 00 71 71 71 71  (elem[0]: key=0xEF6BC2AE, ptr=0x03C5D8|qqqq)
   ```
   - Exact object size = `0x30 + count * stride` (e.g., `0x30 + 102 * 16 = 0x690` bytes).
   - Observed element strides: `8 B` (`4,759`), `48 B` (`3,240`), `32 B` (`1,937`), `16 B` (`178`), `4 B` (`134`), `24 B` (`39`), `12 B` (`4`), `20/64/128 B` (`1` each).

---

## 5. Unencrypted Script PSOs (`3,321` Files Total)

Both script archives include dedicated nested RPF9s of unencrypted RAGE 9 PSOs (`PSIN`, `LSCH`, `LENM`, `LSNS`, `LGID`, `LRSC/PRD0`, `CHKS`):

| Archive / Sub-archive | PSO Count | `CHKS` Verified | Root `LSCH` Hash | Alignment | Multi-chunk / Raw-chunk | Decompressed Size (Min / Med / Max / Total) |
| :--- | ---: | ---: | :--- | :--- | :--- | :--- |
| `script.rpf` Nested #1 (`0x000C4000`) | `1,012` | `1,012 / 1,012` | `0xDE396FE2` (100%) | 701 @ 4 KB, 311 @ 16 B | `3` multi / `0` raw | `992 B` / `2,208 B` / `119,920 B` / `3.32 MB` |
| `story000_script.rpf` Nested #2 (`0x03127000`) | `2,309` | `2,309 / 2,309` | `0xF4FC446B` (100%) | 2,309 @ 4 KB | `191` multi / `39` raw | `5,256 B` / `21,088 B` / `1,453,952 B` / `72.16 MB` |

- All `3,321` PSOs contain binary/hashed `LSNS` sections rather than plaintext ASCII script names.

---

## 6. CLI Tool (`tools/script_inspect.py`)

```powershell
# Full nested-RPF9 summary of both script archives
python tools/script_inspect.py summary "d:\Games\GTA6\script.rpf"
python tools/script_inspect.py summary "d:\Games\GTA6\pack\story000\story000_script.rpf"

# Deep inspection of the 2.70 MB RAGE 9 Binary Object Graph
python tools/script_inspect.py graph "d:\Games\GTA6\script.rpf"

# Reassemble and CHKS-verify all 3,321 script PSOs (including raw stored chunks)
python tools/script_inspect.py psos "d:\Games\GTA6\script.rpf" --limit 10
python tools/script_inspect.py psos "d:\Games\GTA6\pack\story000\story000_script.rpf" --limit 10

# Summarize the 741 encrypted .ysc script resources and 32-key-slot distribution
python tools/script_inspect.py encrypted "d:\Games\GTA6\pack\story000\story000_script.rpf" --limit 10
```

---

## 7. Verification

All commands are read-only. Run them from the repo root.

**V1. 745 script resources** (under 1 s):
```
python -B tools/script_inspect.py encrypted "D:\Games\GTA6\pack\story000\story000_script.rpf" --limit 3
```
Output summary: `Nested #1 @ 0x00018000, RPF9 count=745`; `Entries (16B zeroed RSC @ 4KB): 741`; `Distinct 2-byte prefixes : 32 (key-slot distribution: min=15, max=33)`; `16B-packed starts (not @ 4KB) : 4 (file offsets 0x605D0, 0xFBE0D0, 0x22965E0, 0x2BDC120); 4KB + packed = 745`.

**V2. Nested and root trailers:**
```
python -B tools/doc_verify_rpf9.py trailer script.rpf pack/story000/story000_script.rpf
python -B tools/doc_verify_rpf9.py trailer --nested --limit 12 script.rpf pack/story000/story000_script.rpf
```
Output summary: root rows `script.rpf 80 4282B0 16 ...` and `story000_script.rpf E0 4A68B50 16 ...`; nested rows `script.rpf +0xC4000: u3=0x62B0 trailer 0x422000..0x4282B0`, `story000_script.rpf +0x18000: u3=0x3E30 trailer 0x3123000..0x3126E30`, `story000_script.rpf +0x4A37000: u3=0x50 trailer 0x4A68B00..0x4A68B50`.

**V3. `script.rpf` layout:**
```
python -B tools/script_inspect.py summary "D:\Games\GTA6\script.rpf"
```
Output summary: `Nested #0 ... key=0x5A5B4C6F`, `1 encrypted RSC resource(s) before 0x00053000 (prefix2=['daeb'])`, `42 x 64KB zlib chunks -> 2,702,384 B`; `Nested #1 ... count=1012 ... 1,012/1,012 CHKS verified`. (The tool still prints Nested #1's end as `0x00428330`, the file end.)

**Hypothesis (research note 05, from an external tool, not reproduced here):** the 2,702,384-byte "binary object graph" in Nested #0 is a single `.zasd` (`AnimScriptDataStore`) file rather than compiled-script metadata, and the 1,012 PSOs in `script.rpf` Nested #1 are placement files.
