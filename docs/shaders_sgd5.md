# Shaders (`shaders.rpf` — `SGD5` / DXBC, DXIL Shader Model 6.6)

## Overview

`shaders.rpf` is `411,695,600 B` (`392.62 MB`) and has RPF9 `key_id = 0xDA72573E` (`+0x28`). Its plaintext body holds `SGD5` shader containers (magic found at `+0x9000` and `+0x10287000`). Inside them, **4,875** shader records are framed by the marker `0x000DDCE7` (`E7 DC 0D 00`). **4,872** of them inflate (raw deflate) to a `DXBC` container of the declared size. The other 3 are truncated streams (V3).

In the inspected dump, `88.94 MB` of the file is non-zero and `303.69 MB` sits in all-zero 64 KiB blocks (V1).

Every verified container holds a `DXIL` part that reports **Shader Model 6.6**. That part does **not** carry LLVM bitcode: its "bitcode" is a 4-byte `NOBC` stub, and the part's body begins with an `XDAT` tag (V4). Code and metadata for the console GPU are probably in `XDAT` and/or `PRIV` (see Open questions).

Tool: [`tools/rpf9_shaders.py`](../tools/rpf9_shaders.py) (`summary`, `list`, `extract`, `verify`).

---

## Layout

### `SGD5` shader record

Each record sits inline in the `SGD5` data around the marker. Offsets are relative to the marker position:

| Relative offset | Size | Field | Notes |
| :--- | :--- | :--- | :--- |
| `-6 - name_len - 1` | 1 | `name_len_plus_1` | ASCII name length + 1 (includes the NUL) |
| `-6 - name_len` | `name_len` | `name` | ASCII shader name, e.g. `MSNC_VS_Cable_268cf7a5_Wrapped` |
| `-6` | 1 | NUL | Name terminator (`0x00`) |
| `-5` | 1 | `flag` | One of `0x32`, `0x3C`, `0x40`, `0x41` (table below) |
| `-4` | 4 | `comp_size_1` | Compressed payload size (`u32`) |
| `+0x0` | 4 | `marker` | Constant `E7 DC 0D 00` (`0x000DDCE7`) |
| `+0x4` | 4 | `comp_size_2` | Same value as `comp_size_1` in 4,875/4,875 records |
| `+0x8` | 4 | `uncomp_size` | Inflated `DXBC` size; equals the DXBC header `total_size` in 4,872/4,872 |
| `+0xC` | `comp_size` | `payload` | Raw deflate (`zlib.decompress(buf, -15)`) → `DXBC` container |

All 4,875 marker hits in the file pass these framing checks (V2).

### DXBC container

This is the standard DirectX container: `DXBC` magic, a 16-byte digest, a `u16` major and `u16` minor version, `u32 total_size` at `+0x18`, `u32 chunk_count` at `+0x1C`, then `chunk_count` `u32` chunk offsets. Each chunk is `fourcc(4) + u32 size + data`.

All 4,872 verified containers have the same 7 chunks in this order (V4):

`SFI0` `ISG1` `OSG1` `PSV0` `HASH` `DXIL` `PRIV`

### `DXIL` part

| Offset (in chunk data) | Size | Field | Observed |
| :--- | :--- | :--- | :--- |
| `+0x00` | 4 | `program_version` | Bits 4–7 = major, 0–3 = minor, 16–31 = program type. SM `6.6` in 4,872/4,872 |
| `+0x04` | 4 | `size_in_u32` | Part size in dwords |
| `+0x08` | 4 | `dxil_magic` | `DXIL` (4,872/4,872) |
| `+0x0C` | 4 | `dxil_version` | Not tallied by `verify` |
| `+0x10` | 4 | `bitcode_offset` | Relative to `+0x08` |
| `+0x14` | 4 | `bitcode_size` | `4` in 4,872/4,872 |
| `+0x18` | 4 | (body tag) | `XDAT` in 4,872/4,872 |
| `+0x08 + bitcode_offset` | 4 | "bitcode" | `NOBC` in 4,872/4,872. These are always the last 4 bytes of the chunk |

---

## Field semantics

### `flag` byte vs. DXIL program type

Counts come from V4. "All" includes the 3 truncated records (all `0x41`). The stage names are the public DXIL program-type numbering (`0` ps, `1` vs, `5` cs, `13` ms).

| `flag` | All | Verified | `prog_type` (count) | Examples |
| :--- | ---: | ---: | :--- | :--- |
| `0x32` | 2,394 | 2,394 | `0` ps (1,157), `1` vs (796), `5` cs (441) | `PS_AIFComposite_*`, `VS_AlphaTransmissionFullScreenTri_*`, `Bloom:CS_BloomDownsampleKaris_*` |
| `0x41` | 2,268 | 2,265 | `13` ms (1,608), `5` cs (657) | `MSNC_VS_Cable_*`, `MST_DS_PNTri_*`, `billboard_nobump:CS_RaytracingResolve_*` |
| `0x3C` | 197 | 197 | `5` cs (197) | `cable:MSTS_VS_PNTri_*` |
| `0x40` | 16 | 16 | `1` vs (16) | `VS_ShadowRender_*` |

No verified shader uses the geometry/hull/domain, library/raytracing (`6`–`12`) or amplification (`14`) program types. Names such as `MST_DS_*` (`DS` = domain) and `MSNC_VS_*` (`VS`) are compiled as mesh shaders (`13`). **Hypothesis:** the engine turns its classic VS/DS tessellation paths into mesh shaders. **Hypothesis:** `flag` selects a pipeline/variant group rather than a stage, since `0x32` spans ps/vs/cs.

### Name groups

Prefix = the part of the name before the first `_`, counted over all 4,875 records (V1 top-15 list):
`MS` 942, `MSNC` 656, `VS` 375, `standard` 353, `PS` 237, `ped` 170, `indirect` 143, `compute` 65, `normal` 44, `im:CS` 42, `bvh` 41, `cascadeshadows` 37, `prefilter` 31, `InstanceCulling:CS` 30, `postfx` 30.

Substring matches (case-insensitive, V5): `bvh` 52 (e.g. `bvh_skinning:CSComputeSkinningDefault_*`), `raytracing` 587 (e.g. `*:CS_RaytracingResolve_*`), `instanceculling` 30, `indirect` 152.

**Hypothesis:** what these groups do follows from their names (GPU instance culling, indirect draws, BVH skinning/refit for ray tracing next to `core_bvh4.rpf` / `story000_bvh4.rpf`, cascaded shadows). Raytracing work appears only as compute (`cs`) shaders, never as DXIL raytracing program types (V4).

### `PRIV` and `XDAT`

**Hypothesis:** `PRIV` (present in 4,872/4,872) and/or the `DXIL` part's `XDAT` body hold the precompiled Xbox Series (RDNA2-class) GPU code and metadata. Without LLVM bitcode, the containers can't be disassembled as normal DXIL. **Hypothesis (not run):** `dxc -dumpbin` would show at most the container/signature parts.

---

## Verification

Every command below is read-only on `D:\Games\GTA6`. Re-run on the dump described in AGENTS.md (T028d, claude-24).

**V1. File size, integrity, record and prefix counts:**
```
python -B tools/rpf9_shaders.py summary
```
Output summary: `411,695,600 bytes / 392.62 MB`; `88.94 MB intact, 303.69 MB zero-filled`; `Intact SGD5 shaders found: 4,875 (verified DXBC: 4,872, failed/truncated: 3)`; flags `0x32` 2394, `0x41` 2268, `0x3c` 197, `0x40` 16. The top-15 prefixes are listed under Name groups.

**V2–V4. Framing, inflate, DXBC chunks, DXIL SM / program type per flag:**
```
python -B tools/rpf9_shaders.py verify
```
Output summary:
- `key_id(+0x28)=0xDA72573E`; `SGD5 magic: 2 occurrences, 2 4KiB-aligned, @ 0x9000, 0x10287000`.
- (V2) `marker E7 DC 0D 00 hits: 4875; accepted SGD5 records: 4875`; `name_len_plus_1 + NUL ok 4875/4875; comp_size_1 == comp_size_2 4875/4875`.
- (V3) `inflate -> DXBC of declared size: 4872/4875`; `DXBC header total_size == uncomp_size: 4872/4872`. The 3 failures, all flag `0x41` and all `incomplete or truncated stream`, are at `0x00E2A1E7` (`MSNC_VS_PedTransformSkinTransmissionAlpha_af24a1cd_Wrapped`), `0x0CE1EDB8` (`prop_batch_anisotropy:CS_RaytracingResolve_b1139868_Wrapped`) and `0x0EE1EF69` (`standard_vehicle_2lyr_prop:CS_RaytracingResolve_f1ab080b_Wrapped`).
- (V4) Each of the 7 FourCCs is present in 4872 containers, and there is 1 chunk order (`SFI0 ISG1 OSG1 PSV0 HASH DXIL PRIV`, 4872). `DXIL shader model: {'6.6': 4872}`; `DXIL part magic: {'DXIL': 4872}`; `bitcode magic: {'4e 4f 42 43 (NOBC)': 4872}`; `bitcode size (bytes): {4: 4872}`; `bitcode is the last bytes of the DXIL chunk: 4872/4872`; `tag after 24-byte DXIL header: {'XDAT': 4872}`. `verified per flag`: `0x32` 2394, `0x3C` 197, `0x40` 16, `0x41` 2265. The flag x prog_type cells are as in the `flag` table, with 2 examples each.

**V5. Substring counts and the `list` / `extract` paths:**
```
python -B tools/rpf9_shaders.py list --filter bvh --limit 2
python -B tools/rpf9_shaders.py list --filter raytracing --limit 2
python -B tools/rpf9_shaders.py list --filter InstanceCulling --limit 2
python -B tools/rpf9_shaders.py list --filter indirect --limit 2
python -B tools/rpf9_shaders.py extract --filter bvh --limit 2 --out D:\GTA6-work\T028d\dxbc
```
Output summary: `Matched 52`, `Matched 587`, `Matched 30` and `Matched 152 shaders`. The extract prints `Extracted 2 DXBC shaders to D:\GTA6-work\T028d\dxbc (failed/truncated: 0)`. Extracted `.dxbc` files stay in `D:\GTA6-work` and never go in the repo.

**Offline tests** (synthetic bytes, no game needed):
```
python -B -m unittest tests.test_rpf9_shaders
```

---

## Open questions

- What `XDAT` (the `DXIL` part's body) and `PRIV` contain, and which of them holds the executable GPU code.
- What the `flag` byte means exactly (`0x32` / `0x3C` / `0x40` / `0x41`). It does not map one-to-one onto a stage.
- The `SGD5` header itself (the 16+ bytes after the magic at `+0x9000`) and how the two `SGD5` blocks split the records.
- Whether the 3 truncated records and the `303.69 MB` of zero blocks are dump artefacts or real padding.
