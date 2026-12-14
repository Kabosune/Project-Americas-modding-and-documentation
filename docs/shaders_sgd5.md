# Shaders (`shaders.rpf` — `SGD5` / DXBC, DXIL Shader Model 6.6)

> **Tool:** [`tools/rpf9_shaders.py`](../tools/rpf9_shaders.py) (`summary`, `list`, `extract`, `verify`, `xdat`)
> **Scope:** `SGD5` record framing, the DXBC container, the `DXIL` part, and its `XDAT` → `XBCH` → `FSSM` chain down to the per-stage program table. The native GPU code itself is not decoded or disassembled.

## Overview

`shaders.rpf` is `411,695,600 B` (`392.62 MB`) and has RPF9 `key_id = 0xDA72573E` (`+0x28`). Its plaintext body holds two `SGD5` shader containers (magic at `+0x9000` and `+0x10287000`, with 24,804 and 1,699 records). Inside them, **26,503** shader records are framed by the marker `0x000DDCE7` (`E7 DC 0D 00`). **All 26,503** inflate (raw deflate) to a `DXBC` container of the declared size, and 0 bytes of the file are in zero-filled 64 KiB blocks (V1, V3).

Every container holds a `DXIL` part that reports **Shader Model 6.6**. That part does **not** carry LLVM bitcode: its "bitcode" is a 4-byte `NOBC` stub, and the part's body is an `XDAT` index. `XDAT` entry kind `0x0D` is an `XBCH` header plus a zlib stream that inflates to an `FSSM` table of native per-stage programs (V6). `PRIV` is a small (8–560 B) block and does not hold code.

**The archive has 3 entries, not 2 (T068).** `rpf9_blob_map.py map shaders.rpf` (`docs/rpf9.md` V10) matches `entry_count` 3 exactly: SGD5 container 1 (`0x9000`; its last framed record ends at `0xF9027D0`, then an uncompressed table runs to `0x10287000`), SGD5 container 2 (`0x10287000`; records end at `0x1054F500`, then a table to `0x10579000`), and **one 64 KiB-chunked zlib file** from `0x10579000` to the trailer: 4,205 pieces, 137,521,483 B stored, 275,540,780 B inflated. What the third file holds is not identified (open question). The record end offsets come from the walk's part rows (`blob_parts.tsv`, kind `sgd5` / `plain`).

### Changes in T067 (what changed and why)

| Old claim | New claim | Why |
| :--- | :--- | :--- |
| 4,875 records, 4,872 verified, 3 truncated; 303.69 MB zero-filled. | 26,503 records, all verified; 0 MB zero-filled. | The earlier numbers came from a copy of `shaders.rpf` with a zero-filled tail. The current file (same size, dated 2026-12-06) is complete (V1). |
| 4 `flag` values; no `gs`. | 5 values (`0x42` ×4, all cs); 195 `gs` shaders (`GS_VoxelizeGeneric_*`). | V4. |
| Open question: does `XDAT` or `PRIV` hold the GPU code? | `XDAT` kind `0x0D` → `XBCH` v3 → zlib → `FSSM` v`0x101` program table, in 26,698/26,698 blobs. `PRIV` is 8–560 B, always starting `dc e2`. | V6. |

---

## Layout

### `SGD5` shader record

Each record sits inline in the `SGD5` data around the marker. Offsets are relative to the marker position:

| Relative offset | Size | Field | Notes |
| :--- | :--- | :--- | :--- |
| `-6 - name_len - 1` | 1 | `name_len_plus_1` | ASCII name length + 1 (includes the NUL) |
| `-6 - name_len` | `name_len` | `name` | ASCII shader name, e.g. `MSNC_VS_Cable_268cf7a5_Wrapped` |
| `-6` | 1 | NUL | Name terminator (`0x00`) |
| `-5` | 1 | `flag` | One of `0x32`, `0x3C`, `0x40`, `0x41`, `0x42` (table below) |
| `-4` | 4 | `comp_size_1` | Compressed payload size (`u32`) |
| `+0x0` | 4 | `marker` | Constant `E7 DC 0D 00` (`0x000DDCE7`) |
| `+0x4` | 4 | `comp_size_2` | Same value as `comp_size_1` in 26,503/26,503 records |
| `+0x8` | 4 | `uncomp_size` | Inflated `DXBC` size; equals the DXBC header `total_size` in 26,503/26,503 |
| `+0xC` | `comp_size` | `payload` | Raw deflate (`zlib.decompress(buf, -15)`) → `DXBC` container |

All 26,503 marker hits in the file pass these framing checks (V2).

### DXBC container

This is the standard DirectX container: `DXBC` magic, a 16-byte digest, a `u16` major and `u16` minor version, `u32 total_size` at `+0x18`, `u32 chunk_count` at `+0x1C`, then `chunk_count` `u32` chunk offsets. Each chunk is `fourcc(4) + u32 size + data`.

All 26,503 containers have the same 7 chunks in this order (V4):

`SFI0` `ISG1` `OSG1` `PSV0` `HASH` `DXIL` `PRIV`

### `DXIL` part

| Offset (in chunk data) | Size | Field | Observed |
| :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `program_version` | Bits 4–7 = major, 0–3 = minor, 16–31 = program type. SM `6.6` in 26,503/26,503 |
| `+0x04` | 4 | `size_in_u32` | Part size in dwords |
| `+0x08` | 4 | `dxil_magic` | `DXIL` (26,503/26,503) |
| `+0x0C` | 4 | `dxil_version` | Not tallied by `verify` |
| `+0x10` | 4 | `bitcode_offset` | Relative to `+0x08` |
| `+0x14` | 4 | `bitcode_size` | `4` in 26,503/26,503 |
| `+0x18` | 4 | `XDAT` tag | `XDAT` in 26,503/26,503 |
| `+0x1C` | 4 | `xdat_count` | `3` ×26,308, `4` ×195 |
| `+0x20` | 4 | `xdat_hdr` | `0x24` (36) in 26,503/26,503 = offset of the first entry |
| `+0x24` | 12 × count | `XDAT` entries | `u32 kind, u32 offset, u32 size` (offset relative to the part data) |
| `+0x08 + bitcode_offset` | 4 | "bitcode" | `NOBC` in 26,503/26,503. These are always the last 4 bytes of the chunk |

### `XDAT` entries

| Kind | Count | Size min / median / max | Content |
| :--- | ---: | :--- | :--- |
| `0x07` | 26,503 | 28 / 28 / 28 | **Hypothesis:** program header (it is the region holding the `NOBC` stub) |
| `0x0D` | 26,698 | 184 / 3,900 / 106,045 | `XBCH` blob (below). 195 containers have two |
| `0x12` | 26,503 | 16 / 16 / 16 | **Hypothesis:** a 16-byte hash |

### `XBCH` → `FSSM`

| Offset | Size | Field | Observed |
| :--- | :--- | :--- | :--- |
| `XBCH +0x00` | 4 | magic | `XBCH` |
| `XBCH +0x04` | 4 | version | `3` in 26,698/26,698 |
| `XBCH +0x08` | 8 | packed size | zlib stream length |
| `XBCH +0x10` | 8 | unpacked size | equals the inflated length in 26,698/26,698 |
| `XBCH +0x18` | packed | zlib stream | inflates to `FSSM` |
| `FSSM +0x00` | 4 | magic | `FSSM` |
| `FSSM +0x04` | 4 | version | `0x101` in 26,698/26,698 |
| `FSSM +0x08` | 8 | payload size | |
| `FSSM +0x10` | … | payload | `u64` record offsets per hardware stage slot at payload `+0x08` LS, `+0x10` HS, `+0x18` ES, `+0x20` GS, `+0x28` VS, `+0x30` PS, `+0x48` MS, `+0x60` CS; unused = `0xDEADBEEFDEADBEEF` |

The slot offsets and the record fields below are taken from the external larp project (`crates/larp-shader/src/native.rs`); the tool checks the magic, version and slot hits on every blob. Per program record (**Hypothesis** for field meanings): `+0x00` code offset, `+0x08` code size, `+0x14` flags (bit 5 = wave32), `+0x50` bits 0–9 = VGPR count.

Slots used (programs): PS 12,101; MS 9,282; CS 2,689; VS 2,236; ES 195; GS 195. Per container: PS 12,101; MS 9,282; CS 2,689; VS 2,041; ES+VS 195; GS 195 (V6).

---

## Field semantics

### `flag` byte vs. DXIL program type

Counts come from V4. The stage names are the public DXIL program-type numbering (`0` ps, `1` vs, `2` gs, `5` cs, `13` ms).

| `flag` | Count | `prog_type` (count) | Examples |
| :--- | ---: | :--- | :--- |
| `0x32` | 15,432 | `0` ps (11,962), `1` vs (2,220), `2` gs (195), `5` cs (1,055) | `PS_ClearCube_*`, `VS_AlphaTransmissionFullScreenTri_*`, `GS_VoxelizeGeneric_*`, `alphaResolve:CS_AlphaTransmissionDenoise_*` |
| `0x41` | 10,471 | `13` ms (9,282), `5` cs (1,186), `0` ps (3) | `MSNC_VS_Cable_*`, `MST_DS_PNTri_*`, `billboard_nobump:CS_RaytracingResolve_*` |
| `0x3C` | 444 | `5` cs (444) | `cable:MSTS_VS_PNTri_*` |
| `0x40` | 152 | `0` ps (136), `1` vs (16) | `PS_ShadowRender_CSM_*`, `VS_ShadowRender_*` |
| `0x42` | 4 | `5` cs (4) | `smh_sim_1:CS_WavePerSplineConstraint_32_*` |

No shader uses the hull/domain, library/raytracing (`6`–`12`) or amplification (`14`) program types. Names such as `MST_DS_*` (`DS` = domain) and `MSNC_VS_*` (`VS`) are compiled as mesh shaders (`13`). **Hypothesis:** the engine turns its classic VS/DS tessellation paths into mesh shaders. **Hypothesis:** `flag` selects a pipeline/variant group rather than a stage, since `0x32` spans ps/vs/gs/cs.

### Wave mode

**Hypothesis** (bit meaning from larp): CS programs are wave32 in 1,535 and wave64 in 1,154; PS wave32 in 1,127 and wave64 in 10,974; ES, GS, MS and VS always wave64 (V6).

### Name groups

Prefix = the part of the name before the first `_`, counted over all 26,503 records (V1 top-15 list):
`PS` 10,604, `MS` 5,227, `MSNC` 3,614, `VS` 1,755, `standard` 588, `MSR` 394, `ptfx` 241, `TL` 227, `GS` 195, `ped` 170, `indirect` 143, `water` 142, `smh` 132, `scattering` 129, `prop` 75.

Substring matches (case-insensitive, V5): `bvh` 52, `raytracing` 1,006, `instanceculling` 30, `indirect` 202.

**Hypothesis:** what these groups do follows from their names (GPU instance culling, indirect draws, BVH skinning/refit for ray tracing next to `core_bvh4.rpf` / `story000_bvh4.rpf`, cascaded shadows, voxelization). Raytracing work appears only as compute (`cs`) shaders, never as DXIL raytracing program types (V4).

### `PRIV`

`PRIV` is present in 26,503/26,503 containers, always starts with the bytes `dc e2`, and is 8–560 B long (median 380) (V6). It is too small to hold compiled GPU code. **Hypothesis:** compiler or pipeline metadata.

---

## Verification

Every command below is read-only on `D:\Games\GTA6`.

**V1. File size, integrity, record and prefix counts:**
```
python -B tools/rpf9_shaders.py summary
```
Output summary: `411,695,600 bytes / 392.62 MB`; `392.62 MB intact, 0.00 MB zero-filled`; `Intact SGD5 shaders found: 26,503 (verified DXBC: 26,503, failed/truncated: 0)`; `Flags: {'0x32': 15432, '0x41': 10471, '0x3c': 444, '0x40': 152, '0x42': 4}`. The top-15 prefixes are listed under Name groups.

**V2–V4. Framing, inflate, DXBC chunks, DXIL SM / program type per flag:**
```
python -B tools/rpf9_shaders.py verify
```
Output summary:
- `key_id(+0x28)=0xDA72573E`; `SGD5 magic: 2 occurrences, 2 4KiB-aligned, @ 0x9000, 0x10287000`.
- (V2) `marker E7 DC 0D 00 hits: 26503; accepted SGD5 records: 26503`; `name_len_plus_1 + NUL ok 26503/26503; comp_size_1 == comp_size_2 26503/26503`.
- (V3) `inflate -> DXBC of declared size: 26503/26503`; `DXBC header total_size == uncomp_size: 26503/26503`; no failed records.
- (V4) Each of the 7 FourCCs is present in 26503 containers, 1 chunk order (`SFI0 ISG1 OSG1 PSV0 HASH DXIL PRIV`, 26503). `DXIL shader model: {'6.6': 26503}`; `bitcode magic: {'4e 4f 42 43 (NOBC)': 26503}`; `bitcode size (bytes): {4: 26503}`; `bitcode is the last bytes of the DXIL chunk: 26503/26503`; `tag after 24-byte DXIL header: {'XDAT': 26503}`. The `flag x DXIL program type` lines match the `flag` table.

**V5. Substring counts and the `list` / `extract` paths:**
```
python -B tools/rpf9_shaders.py list --filter bvh --limit 2
python -B tools/rpf9_shaders.py list --filter raytracing --limit 2
python -B tools/rpf9_shaders.py list --filter InstanceCulling --limit 2
python -B tools/rpf9_shaders.py list --filter indirect --limit 2
python -B tools/rpf9_shaders.py extract --filter bvh --limit 2 --out D:\GTA6-work\T067\dxbc
```
Output summary: `Matched 52`, `Matched 1,006`, `Matched 30` and `Matched 202 shaders`. The extract prints `Extracted 2 DXBC shaders to D:\GTA6-work\T067\dxbc (failed/truncated: 0)`. Extracted `.dxbc` files stay in `D:\GTA6-work` and never go in the repo.

**V6. `XDAT` / `XBCH` / `FSSM` / `PRIV`** (about 1 min):
```
python -B tools/rpf9_shaders.py xdat
```
Output summary: `SGD5 blocks: 2 @ 0x9000, 0x10287000`; `records per SGD5 block: block1: 24804, block2: 1699`; `status: {'records': 26503, 'xbch_size_ok': 26698, 'xdat': 26503}`; `XDAT entry counts: {3: 26308, 4: 195} ; XDAT header field +8: {36: 26503}`; `XDAT kinds: {'0x07': 26503, '0x0D': 26698, '0x12': 26503}` with the sizes in the `XDAT` table; `XBCH versions: {3: 26698}  FSSM versions: {'0x101': 26698}`; slot and wave-mode lines as above; `PRIV first 2 bytes: {'dce2': 26503} ; PRIV size min/median/max: 8 / 380 / 560`.

**Offline tests** (synthetic bytes, no game needed):
```
python -B -m unittest tests.test_rpf9_shaders tests.test_t067_tools
```

---

## Open questions

- What the third `shaders.rpf` entry (the 275.5 MB inflated zlib file at `0x10579000`) holds, and what the uncompressed tables after each SGD5 container's last record are.

- The `FSSM` record layout beyond the slot table (field meanings come from an external project and are not verified here), and the `XDAT` kinds `0x07` and `0x12`.
- What the `flag` byte means exactly (`0x32` / `0x3C` / `0x40` / `0x41` / `0x42`). It does not map one-to-one onto a stage.
- The `SGD5` header itself (the bytes after the magic at `+0x9000` and `+0x10287000`) and why the records split 24,804 / 1,699 between the two blocks.
- What `PRIV` (`dc e2 …`) holds.
