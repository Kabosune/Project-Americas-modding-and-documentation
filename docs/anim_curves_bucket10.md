# RAGE 9 `crBlockStream` `bucket[10]` Curve Compression & Full Track Reconstruction

This specification documents the exact bit-level binary format and decoding mathematics of **`crBlockStream` `bucket[10]`** — RAGE 9's self-framed variable-length curve channel — together with how all `crBlockStream` buckets (`0, 1, 2, 4, 5, 7, 8, 10`) combine to reconstruct full multi-frame skeletal and 60 fps facial animations.

Decoder, verifier, and exporter CLI: [tools/anim_export.py](../tools/anim_export.py) (`verify`, `inspect`, `export`).

---

## 1. Overview of `bucket[10]`

`bucket[10]` implements **64-frame superblock, 8-lane SIMD bit-packed, 2nd-order zigzag DPCM** compression for scalar float channels (bone rotation/translation/scale components, generic controls, and 60 fps `FacialTranslation` tracks):

- Each channel is **self-framed** to an exact 32-bit word length (`word_count * 4` bytes).
- Frames are partitioned into **64-frame superblocks** (`num_sb = ceil(num_frames / 64)`), each storing an explicit quantized anchor value `b_tbl[s]` at `frame = 64 * s` and a cumulative payload bit-offset `a_tbl[s]` for **O(1) random-access seeking** without decoding prior superblocks.
- Within each superblock, up to `64` deltas (forming `num_blk8 = ceil((num_frames - 1) / 8)` groups of 8 deltas across the block) are encoded as **second-order differences** (accelerations), mapped to unsigned integers via **zigzag encoding**, and packed across **8 parallel SIMD lanes** (`8 × uint32` = 32-byte chunks) using per-8-delta unary-coded bit widths.

---

## 2. Binary Layout (`word_count * 4` bytes)

### 2.1 Channel Header (`+0x00 .. +0x0F`, 16 bytes)

| Offset | Size | Type | Field | Description |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | 4 | `uint32` | `word_count` | Total channel size in 32-bit words (`size_bytes = word_count * 4`) |
| `0x04` | 1 | `uint8` | `offset_bits` | Bit width of each entry in `a_tbl[num_sb]` (`0` when all offsets are `0`) |
| `0x05` | 1 | `uint8` | `anchor_bits` | Bit width of each entry in `b_tbl[num_sb]` (`0` when all anchors are `0`) |
| `0x06` | 2 | `uint16` | `num_chunks` | Number of 8-lane × 32-bit (32-byte) SIMD chunks in the delta payload `p2` |
| `0x08` | 4 | `float32` | `quantum` | Dequantization scale factor |
| `0x0C` | 4 | `float32` | `offset` | Dequantization base offset (`value = offset + quantum * y`) |

### 2.2 Header Bitstream `p1` (`+0x10 .. +0x10 + rem_words * 4`)

`rem_words = word_count - 4 - 8 * num_chunks` (always `>= 0`). `p1` is read **LSB-first** as a contiguous bitstream containing three packed sections followed by zero-padding to the 32-bit word boundary:

1. **Superblock Payload Bit-Offset Table `a_tbl`** (`num_sb * offset_bits` bits):
   - `a_tbl[s]` is the cumulative bit offset into `p2` (per lane) where superblock `s` begins:
     $$\text{a\_tbl}[s] = \sum_{k=0}^{8s - 1} w_k$$
   - Always `a_tbl[0] == 0`. Verified exact on **100%** of channels (`8,016 / 8,016`).
2. **Superblock Anchor Table `b_tbl`** (`num_sb * anchor_bits` bits):
   - `b_tbl[s]` is the unsigned quantized integer sample at `frame = 64 * s` (`0, 64, 128, ...`).
3. **Unary Block Bit-Width Table `widths`** (`num_blk8` unary codes, where `num_blk8 = ceil((num_frames - 1) / 8)`):
   - For each 8-delta block `k = 0 .. num_blk8 - 1`, its bit width `w_k >= 0` is encoded as **`w_k` consecutive `0`-bits followed by a terminating `1`-bit** (`w_k = 0` is a single `1`-bit, indicating all 8 deltas in that block are `0`).
4. **Zero Padding**: All remaining bits in `p1` up to `rem_words * 32` are `0` (verified **0** trailing `1`-bits across `8,016 / 8,016` channels).

### 2.3 8-Lane SIMD Delta Payload `p2` (`num_chunks * 32` bytes)

`p2` immediately follows `p1` and consists of `num_chunks` contiguous chunks of `8 × uint32` (`u32s[chunk * 8 + lane]`, `lane = 0 .. 7`):

- `num_chunks == ceil(sum(widths) / 32)` (verified **100%** across `8,016 / 8,016` channels).
- Each 8-delta block `k` with width `w_k > 0` occupies bits `[bit_off .. bit_off + w_k - 1]` across all 8 lanes in parallel (with `bit_off` advancing continuously by `w_k`, splitting across `chunk = bit_off // 32` and `chunk + 1` whenever `(bit_off % 32) + w_k > 32`).
- Lane `lane` (`0 .. 7`) carries the `w_k`-bit unsigned integer `raw_d` for delta `8 * k + lane`.

---

## 3. Exact Decoding Algorithm & Pseudocode

```python
num_sb   = (num_frames + 63) // 64
num_blk8 = (num_frames - 1 + 7) // 8 if num_frames > 1 else 0

# 1. Read superblock tables and unary widths from p1 (LSB-first)
a_tbl = [read_bits_lsb(p1, s * offset_bits, offset_bits) for s in range(num_sb)]
b_tbl = [read_bits_lsb(p1, num_sb * offset_bits + s * anchor_bits, anchor_bits) for s in range(num_sb)]
cur   = num_sb * (offset_bits + anchor_bits)
widths = []
for _ in range(num_blk8):
    w = 0
    while get_bit_lsb(p1, cur) == 0:
        w += 1
        cur += 1
    cur += 1  # consume terminating '1'
    widths.append(w)

# 2. Reconstruct all num_frames samples per 64-frame superblock
ints = [0] * num_frames
bit_off = 0
blk_idx = 0
for s in range(num_sb):
    y = b_tbl[s]      # anchor at frame 64 * s
    v = 0             # velocity resets to 0 at every superblock boundary
    base_f = s * 64
    ints[base_f] = y
    deltas_in_sb = min(64, num_frames - 1 - base_f)
    d_done = 0
    for _ in range((deltas_in_sb + 7) // 8):
        w = widths[blk_idx]
        lanes = extract_8_lanes(u32s, bit_off, w)  # continuous across 32-bit chunk boundaries
        bit_off += w
        blk_idx += 1
        for lane in range(8):
            if d_done >= deltas_in_sb:
                break
            raw_d = lanes[lane]
            d = (raw_d >> 1) ^ -(raw_d & 1)  # zigzag: 0->0, 1->-1, 2->+1, 3->-2, 4->+2, ...
            v += d
            y += v
            d_done += 1
            ints[base_f + d_done] = y
    # Invariant: if s + 1 < num_sb, y == b_tbl[s + 1] (exact integer equality!)

floats = [offset + quantum * y for y in ints]
```

> [!NOTE]
> Because `v` resets to `0` at every `frame = 64 * s` and `a_tbl[s]` gives the exact per-lane bit offset into `p2`, random access to any frame `f` requires only decoding the `<= 64` deltas inside superblock `s = f // 64`. Furthermore, integrating all 64 deltas of superblock `s` produces `y == b_tbl[s + 1]` **exactly** (`0` integer error across **42,162 / 42,162** verified superblock boundaries).

---

## 4. Hex-Backed Walkthrough Examples

### 4.1 Body Clip (`anim.rpf @ 0x0276B1000`, `pack:/biped_q5@biped@0@30_0.anim`)

- Track 51, comp 0: **`BoneRotation`** of **`SKEL_Spine0`** (`0x41E5D6A1`), `num_frames = 96`, `num_sb = 2`, `num_blk8 = 12`.
- Raw 60 bytes (`word_count = 15`):

```text
Header (16B): 0f000000 05 06 0100 214b7a39 725c1ab9
  word_count=15 (60B), offset_bits=5, anchor_bits=6, num_chunks=1
  quantum=0.000238698 (0x397A4B21), offset=-0.000147210 (0xB91A5C72)

p1 (12B = 3 words): c0723184 88128944 02000000
  a_tbl (2 x 5b) = [0, 22]
  b_tbl (2 x 6b) = [28, 49]
  widths (12 unary codes) = [4, 4, 3, 3, 1, 2, 3, 2, 3, 2, 3, 2]  (sum = 32 == 1 chunk)
  Check: sum(widths[:8]) = 4+4+3+3+1+2+3+2 = 22 == a_tbl[1]

p2 (32B = 1 chunk of 8 uint32s):
  a5d43001 40406051 16122170 029442b2 57055134 00b8401a 80944004 00b34c62
```

- First 8 deltas (`blk[0]`, `w = 4`, bits `0..3` of each lane):
  - `raw_d = [1, 1, 0, 2, 4, 10, 4, 2]` -> zigzag `d = [-1, -1, 0, +1, +2, +5, +2, +1]`
  - Starting from `y[0] = 28, v = 0`:
    - `y[0..5] = [28, 27, 25, 23, 22, 23]`
    - `val[0..5] = [+0.00654, +0.00630, +0.00582, +0.00534, +0.00510, +0.00534]`
  - After all 64 deltas of superblock 0: **`y[64] == 49 == b_tbl[1]`** (exact).

### 4.2 Audio-Embedded 60 fps Facial Clip (`audio.rpf @ 0x5A629E000`, stream 0, `pack:/move_in_01`)

- Track 0, comp 0: **`FacialTranslation`** (`0x036D4CA9`), `num_frames = 74` (60 fps), `num_sb = 2`, `num_blk8 = 10`.
- Raw 92 bytes (`word_count = 23`):

```text
Header (16B): 17000000 05 09 0200 d5b32d3a 00000000
  word_count=23 (92B), offset_bits=5, anchor_bits=9, num_chunks=2
  quantum=0.000662622 (0x3A2DB3D5), offset=0.0

p1 (12B = 3 words): c0034839 84100202 82080000
  a_tbl (2 x 5b) = [0, 30]
  b_tbl (2 x 9b) = [0, 297]
  widths (10 unary codes) = [0, 0, 4, 4, 4, 4, 7, 7, 5, 3]  (sum = 38 -> ceil(38/32) = 2 chunks)
  Check: sum(widths[:8]) = 0+0+4+4+4+4+7+7 = 30 == a_tbl[1]

p2 (64B = 2 chunks of 8 uint32s):
  chunk 0: f5a8c0c0 b866205e 80b60a57 010a0123 008f039b 801f0302 81430526 007f0762
  chunk 1: 00000027 00000000 00000000 00000001 00000001 00000000 00000001 00000001
```

- Superblock 0 starts at `y[0] = 0`, integrates 64 deltas through `blk[0..7]` to hit **`y[64] == 297 == b_tbl[1]`** (`0.19680`, exact!).
- Superblock 1 resets `v = 0` at `y[64] = 297` and decodes `blk[8]` (`raw_d = [31, 2, 2, 4, 4, 2, 6, 4]` -> `d = [-16, +1, +1, +2, +2, +1, +3, +2]`) smoothly continuing the pre-boundary slope (`v[64] = -17` -> `v[65] = -16`) to `y[73] = 209` (`0.13849`).

---

## 5. Full `crBlockStream` Bucket Interaction & Multi-Block Stitching

Every `crBlockStream` block populates track components `(track_idx, comp)` from the SIMD tail index tables (`counts[0..10]`):

| Bucket | Descriptor Format | Target Slots & Reconstruction |
| :--- | :--- | :--- |
| **`bucket[0]`** | `float32 x, y, z` (12 B) | Static Quaternion at `ti = idx // 4`: `q = (x, y, z, +sqrt(max(0, 1 - x^2 - y^2 - z^2)))` |
| **`bucket[1]`** | `float32 x, y, z` (12 B) | Static Vec3 at `ti = idx // 4`: `(x, y, z)` |
| **`bucket[2]`** | `float32 val` (4 B) | Static scalar float at `(ti, comp) = divmod(idx, 4)` |
| **`bucket[4]`** | `{u32 bits, f32 q, f32 off}` (12 B) | Direct quantized float in frame bitstream: `off + q * v` at `divmod(idx, 4)` |
| **`bucket[5]`** | `{u32 ib, u32 vb, u32 wc, f32 q, f32 off, u32 pal[wc]}` | Palette/indirect quantized float in frame bitstream: `off + q * pal[idx]` at `divmod(idx, 4)` |
| **`bucket[10]`** | Self-framed (`wc * 4` B) | 64-frame superblock 2nd-order zigzag DPCM curve at `divmod(idx, 4)` |
| **`bucket[7]`** | Tail indices only (0 B descriptor) | **Smallest-three positive quaternion reconstruction (`insert` at `c = idx % 4`)**: the 3 stored components always occupy slots `(ti, 0..2)`. Compute `v = +sqrt(max(0, 1 - s0^2 - s1^2 - s2^2))` and **insert** `v` at component `c`, shifting slots `c..2` to `c+1..3` (verified against 16 cross-block `c != 3` transitions: `insert(c)` mean `1 - |dot| = 3.56e-06` vs `swap(c, 3)` mean `0.4809`). |
| **`bucket[8]`** | Tail indices only (0 B descriptor) | **4-component quaternion normalization**: all 4 slots `(ti, 0..3)` are already populated (`pre-norm ||q||` in `[0.997956, 1.001451]`); normalize `q /= ||q||`. |

Buckets `3`, `6`, and `9` were `0` across all sampled blocks in both `anim.rpf` and `audio.rpf`.

### Multi-Block Stitching
In multi-block `crAnimation` resources (`len(blocks) > 1`), `crAnimation + 0x26` (`fpc`, frames per chunk) governs block boundaries: block `bi` spans `[bi * fpc .. bi * fpc + nf_bi - 1]`, overlapping block `bi - 1` by **1 shared boundary frame** (`sum(nf_i) - (len(blocks) - 1) == nf_hdr`). Dropping frame `0` of each block `bi > 0` yields the exact `nf_hdr`-frame continuous animation.

---

## 6. Quantitative Verification Metrics

Verified via `python -B tools/anim_export.py verify`:

| Metric | `anim.rpf` (100 YCDs, 308 anims) | `audio.rpf` (30 AWC `0x5C` 60 fps clips) |
| :--- | :--- | :--- |
| Exact `crBlockStream` layout | **316 / 316** (100%) | **30 / 30** (100%) |
| Full track-DOF coverage | **308 / 308** anims (100%) | **30 / 30** anims (100%) |
| `bucket[10]` channels decoded OK | **6,235 / 6,235** (100%) | **1,781 / 1,781** (100%) |
| Zero trailing `1`-bits in `p1` | **6,235 / 6,235** (100%) | **1,781 / 1,781** (100%) |
| Exact `rem_words` & `num_chunks` | **6,235 / 6,235** (100%) | **1,781 / 1,781** (100%) |
| Exact `a_tbl[s] == sum(widths[:8*s])` | **6,235 / 6,235** (100%) | **1,781 / 1,781** (100%) |
| Exact superblock anchors (`y[64*s] == b_tbl[s]`) | **37,850 / 37,850** (100%) | **4,312 / 4,312** (100%) |
| Negative quantized integers | **0 / 6,235** (0%) | **0 / 1,781** (0%) |
| Max quaternion unit-norm error `|‖q‖ - 1|` | **`1.192e-07`** | N/A (scalar/vec2 facial) |
| Multi-block stitch continuity (872 joins) | `max(1-|dot|) = 9.969e-05`, `max_scalar = 3.168e-03` | N/A (single-block) |
| Value bounds | `BoneRotation [-1, +1]`, `BoneScale [+1, +1]`, `BoneTranslation [-1.694, +1.663]` | `FacialTranslation [-1.00000, +1.00000]` |

---

## 7. CLI Usage (`tools/anim_export.py`)

```powershell
# Verify bucket[10] framing, superblock anchors, quaternion norms & multi-block stitching
python -B tools/anim_export.py verify d:\Games\GTA6\anim.rpf --sample --sample-mb 2 --limit 100
python -B tools/anim_export.py verify d:\Games\GTA6\audio.rpf --sample --sample-mb 4 --limit 100 --per-awc 10

# Inspect a single body clip or 60 fps facial clip's bucket[10] channels and decoded samples
python -B tools/anim_export.py inspect d:\Games\GTA6\anim.rpf --offset 0x0276B1000 --anim-index 2 --channels 6 --frames 8
python -B tools/anim_export.py inspect d:\Games\GTA6\audio.rpf --offset 0x5A629E000 --stream 0 --channels 6 --frames 8

# Export decoded multi-frame animation tracks to .glb, .bvh, or .json (with optional crSkeletonData)
python -B tools/anim_export.py export d:\Games\GTA6\anim.rpf --offset 0x0276B1000 --anim-index 2 -o out_body.glb
python -B tools/anim_export.py export d:\Games\GTA6\anim.rpf --offset 0x0276B1000 --anim-index 2 -o out_body.bvh
python -B tools/anim_export.py export d:\Games\GTA6\audio.rpf --offset 0x5A629E000 --stream 0 -o out_facial.glb
python -B tools/anim_export.py export d:\Games\GTA6\audio.rpf --offset 0x5A629E000 --stream 0 -o out_facial.json
```
