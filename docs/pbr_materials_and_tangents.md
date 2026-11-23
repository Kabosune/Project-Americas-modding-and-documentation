# RAGE 9 Tangent-Frame Encoding, Cloth/Extra Vertex Slots, `grmShader` PBR Constant Buffers & Textured GLB Export

This specification documents the exact RAGE 9 tangent-frame reconstruction formulas (**Slot 2 `0x21` Duff-ONB octahedral TBN** and **Slot 11 / Slot 19 `0x27` `R10G10B10A2_UNORM`**), the corrected **`0x28` Q3.13 signed fixed-point UV** encoding, **Cloth Slot 8 (`0x8C`) barycentric simulation bindings**, **Slot 17 (`0x42`/`0x84`) auxiliary streams**, **`grmShader` constant buffer parameter blocks** with resolved JOAAT names, and end-to-end textured PBR glTF 2.0 `.glb` export (BC1/BC3/BC4/BC5/BC7/RGBA8/A8 → embedded PNG).

All structures, formulas, and metrics are verified directly against unencrypted RPF9 and TTDB (`.ttpf`) assets in `d:\Games\GTA6` (zero executables or DLLs touched).

Companion CLI tool: [tools/pbr_glb_builder.py](../tools/pbr_glb_builder.py) (`verify-tangents`, `inspect-shader`, `export`).

---

## 1. Exact Tangent-Frame Encoding & Verification

### 1.1 Slot 2 (`0x21`) — Packed 32-Bit Octahedral TBN (Duff-Z ONB)

Each 32-bit little-endian word `v` in Slot 2 (`0x21`) encodes a complete orthonormal TBN frame:

| Bits | Width | Field | Exact Formula / Meaning |
| :--- | :---: | :--- | :--- |
| `0..9` | 10 | `oct_x` | `x = (v & 0x3FF) * (2.0 / 1023.0) - 1.0` |
| `10..19` | 10 | `oct_y` | `y = ((v >> 10) & 0x3FF) * (2.0 / 1023.0) - 1.0` |
| `20..29` | 10 | `tangent_angle` | Clockwise rotation in the Duff-Z tangent plane: `θ = -((v >> 20) & 0x3FF) * (2π / 1023.0)` |
| `30` | 1 | `handedness` | Bitangent sign: `0 → -1.0`, `1 → +1.0` (`B = handedness * (N × T)`) |
| `31` | 1 | `tangent_valid` | `1` = authored tangent present (**99.2%–99.8%** of vertices); `0` = unauthored/degenerate UV seam |

#### Exact Reconstruction Formula (Duff et al. 2017 Z-Axis `branchlessONB`)

Once `N = (nx, ny, nz)` is decoded via standard octahedral unfolding, the reference tangent basis `(b1, b2)` is constructed using **Duff et al. (2017) Z-axis `branchlessONB`** (proven over Frisvad 2012 on `nz < 0` vertices, where Duff achieves **`+0.980..+0.998`** vs Frisvad's `+0.107..+0.268`):

```python
def decode_slot2_tbn(v: int):
    # 1. Octahedral normal N
    x = (v & 0x3FF) * (2.0 / 1023.0) - 1.0
    y = ((v >> 10) & 0x3FF) * (2.0 / 1023.0) - 1.0
    z = 1.0 - abs(x) - abs(y)
    if z < 0.0:
        x, y = (1.0 - abs(y)) * (1.0 if x >= 0.0 else -1.0), (1.0 - abs(x)) * (1.0 if y >= 0.0 else -1.0)
    inv = 1.0 / math.sqrt(x * x + y * y + z * z)
    nx, ny, nz = x * inv, y * inv, z * inv

    # 2. Duff et al. (2017) Z-axis branchless ONB
    s = 1.0 if nz >= 0.0 else -1.0
    a = -1.0 / (s + nz)
    b = nx * ny * a
    b1 = (1.0 + s * nx * nx * a, s * b, -s * nx)
    b2 = (b, s + ny * ny * a, -ny)

    # 3. Rotate in tangent plane & attach handedness
    theta = -((v >> 20) & 0x3FF) * (2.0 * math.pi / 1023.0)
    c, sn = math.cos(theta), math.sin(theta)
    tx = c * b1[0] + sn * b2[0]
    ty = c * b1[1] + sn * b2[1]
    tz = c * b1[2] + sn * b2[2]
    w  = 1.0 if ((v >> 30) & 1) else -1.0
    return (nx, ny, nz), (tx, ty, tz, w), (v >> 31) & 1
```

### 1.2 Slot 11 & Slot 19 (`0x27`) — Auxiliary `R10G10B10A2_UNORM` Tangents

Auxiliary tangent streams **Slot 11 (`TANGENT1`, paired with `UV1`)** and **Slot 19 (`TANGENT2`, paired with `UV3`)** use format code `0x27` = **`DXGI_FORMAT_R10G10B10A2_UNORM`** remapped to `[-1, +1]`:

```python
x = (v & 0x3FF) * (2.0 / 1023.0) - 1.0
y = ((v >> 10) & 0x3FF) * (2.0 / 1023.0) - 1.0
z = ((v >> 20) & 0x3FF) * (2.0 / 1023.0) - 1.0
w = 1.0 if ((v >> 30) & 3) >= 2 else -1.0   # observed values: 0 (-1.0) and 3 (+1.0)
```

- Raw decoded vector lengths lie in **`[0.9985, 1.0015]`** and orthogonality to Slot 2 `N` is **`mean |T·N| = 0.0018..0.0026`** (pure 10-bit quantization noise).

### 1.3 Critical Correction: Format `0x28` UV Encoding (`int16 / 8192.0`)

> [!IMPORTANT]
> **Vertex Format `0x28` (Slots 3, 4, 14, 15) is Signed Q3.13 Fixed-Point (`int16[2] / 8192.0`), NOT IEEE `float16[2]`:**
> Interpreting `0x28` as `float16` produces subnormal `0.000..0.008` values and `-63904` spikes on negative UVs (causing `NaN` / flipped tangent signs on `ap_04_bridge_05_detail.#dr g[1]` and `zion2_mid`). Decoding `0x28` as **`R16G16_SNORM × 4.0` (`struct.unpack("<2h", ...) / 8192.0`, range `[-4.0, +4.0)`)** immediately restores valid UDIM/tiling coordinates (`armortorsoswat`: `u ∈ [0.005, 1.983]`, `v ∈ [0.006, 0.990]`) and raises `ap_04_bridge_05_detail.#dr g[1]` tangent cosine agreement from `-0.417` to **`+1.00000` (100.0%)**.

### 1.4 Quantitative Verification Against Geometric UV-Gradient Tangents

Measured via `tools/pbr_glb_builder.py verify-tangents` across static, ped, and vehicle drawables:

| Asset (`Archive @ Offset`) | Verts (`UV0`) | Slot 2 `mean_dot` | `b31=1` `mean_dot` | `mean_\|dot\|` | `dot > 0.9` | Handedness Match | `max \|T·N\|` | Slot 11 vs `UV1` | Slot 19 vs `UV3` |
| :--- | ---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `ap_04_bridge_05_detail.#dr` (`levels.rpf @ 0x01C5F17000`) | 2,824 | **+0.99234** | **+1.00000** | 0.99915 | **99.6%** | **99.9%** | `1.12e-16` | **+0.99454** (280v) | — |
| `ap_04_bridge_07.#dr` (`levels.rpf @ 0x01C6047000`) | 70,114 | **+0.99320** | **+0.99976** | 0.99802 | **99.4%** | **99.5%** | `5.24e-16` | **+0.99706** (13,181v) | — |
| `armortorsoswat` (`packs.rpf @ 0x0047827000`) | 4,310 | **+0.99560** | **+0.99787** | 0.99709 | **99.4%** | **99.9%** | `3.89e-16` | **+0.99897** (4,928v) | **+0.97992** (4,245v) |
| `zion2_mid.#ft` (`levels.rpf @ 0x10D84D6000`) | 57,747 | **+0.96295** | **+0.96573** | 0.98252 | **95.6%** | **98.0%** | `4.86e-16` | **+0.99621** (66,789v) | — |

---

## 2. Cloth (`Slot 8 = 0x8C`) & Auxiliary (`Slot 17 = 0x42 / 0x84`) Vertex Streams

### 2.1 Cloth Slot 8 (`0x8C`, 16 B/v) — Barycentric Cloth-Simulation Bindings

Verified on `levels.rpf @ 0x046EDE7000` (`fh_shl_01_housea_01_01_cloth.#dr`, geoms `0..3`):

```text
# fh_shl_01_housea_01_01_cloth.#dr g[2] Slot 8 (0x8C) @ vb + 0x72E0:
v[0]: 00 40 5C 02 | 00 30 62 02 | 00 80 F1 02 | 00 00 10 B2
      u0=0x025C4000  u1=0x02623000  u2=0x02F18000  u3=0xB2100000
      -> sim_vtx = (37, 38, 47), weights = (0xC4=196, 0x23=35, 0x18=24) -> sum = 255
v[1]: 00 90 33 02 | 00 60 4C 02 | 00 00 D0 02 | 00 00 10 B2
      -> sim_vtx = (35, 36, 45), weights = (0x39=57, 0xC6=198, 0x00=0) -> sum = 255
```

Each 16-byte record is `uint32[4]`:
- **`u0, u1, u2`** (3 driving cloth-simulation triangle vertices):
  - `bits [31:20]` (12-bit unsigned): simulation mesh vertex index (`0..4095`; `max_sim_vtx = 121` on `housea_cloth`).
  - `bits [19:12]` (8-bit unsigned): barycentric weight (`w0 + w1 + w2 == 255`).
  - `bits [11:0]`: `0`.
- **`u3`**: cloth surface/binding flag & normal-offset header (`0xB2400000` on `g[0..1]`, `0xB2100000` on `g[2..3]`).
- **Exact verification**: `w0 + w1 + w2 == 255` on **2,484/2,484** (`g[0]`), **12,044/12,044** (`g[1]`), **1,822/1,830** (`g[2]`, remaining 8 are all-zero pinned vertices), and **450/450** (`g[3]`).

### 2.2 Slot 17 (`0x42` / `0x84`) Auxiliary Per-Vertex Streams

- **Vehicles (`0x42`, 8 B/v — `zion2_mid.#ft`)**: First `uint16` holds a discrete part/deform zone ID (`14..26` unique values per geom, e.g. `0x00A5=165`, `0x00C0=192`), followed by 3 smoothly-varying `uint16` spatial coordinates (`u16[1..3]`) tracking vertex position for vehicle deformation/damage mapping.
- **Skinned Ped Armor (`0x84`, 16 B/v — `armortorsoswat`)**: 100% populated (`4,932/4,932` non-zero) packed 16-byte auxiliary stream (consistent with ped wrinkle/morph/cloth-collision binding data; exact bit-field layout remains open).

---

## 3. `grmShader` Constant Buffer Layouts & Resolved JOAAT Dictionary

Each `grmShader` (`+0x20` `param_desc_ptr`) pairs `tex_count` sampler descriptors (`meta = slot * 4`) with constant buffer descriptors (`meta & 0xFF == 0x03`, `cbuf_offset = (meta >> 8) & 0xFFF`, `cbuf_size = (meta >> 20) & 0xFFF` relative to `cbuf_ptr + 8`).

### 3.1 Resolved Shader, Sampler & Constant Buffer JOAAT Hashes (`atStringHash`)

| Category | Hash (`uint32`) | Resolved Name | Size / Type | Observed Example Value(s) |
| :--- | :--- | :--- | :---: | :--- |
| **Shader** | `0xBCF03FC1` | `standard` | preset | Static / generic PBR shader |
| **Sampler** | `0xC8E8C282` | `DiffuseTex` | sampler | Primary albedo (`BC7_UNORM_SRGB` / `BC1`) |
| **Sampler** | `0x0DF47048` | `DiffuseTex2` | sampler | Secondary blend albedo |
| **Sampler** | `0x1E77BF4C` | `BumpTex` | sampler | Tangent-space normal (`BC5_UNORM` / `BC1`) |
| **Sampler** | `0xC6F46E79` | `SpecularTex` | sampler | Roughness/metallic/spec mask (`BC1` / `BC7`) |
| **Sampler** | `0x739E3D0D` | `SpecularTex2` | sampler | Secondary specular/detail mask |
| **Sampler** | `0x2C8D7182` | `TintPaletteTex` | sampler | Palette tint LUT |
| **Sampler** | `0x7485DAFB` | `DirtDiffuseTex` | sampler | Dirt/weathering overlay albedo |
| **Sampler** | `0x8E0D63EE` | `EmissiveTex` | sampler | Emissive map (vehicles/lights) |
| **Cbuf** | `0xF08653A5` | `tintOverride` | `16 B` (`vec4`) | `[1.0, 1.0, 1.0, 0.0]` (`baseColorFactor` RGB) |
| **Cbuf** | `0xF6712B81` | `bumpiness` | `4 B` (`float`) | `[1.0]` (`normalTexture.scale`) |
| **Cbuf** | `0xB5FE3ACB` | `fresnel` | `4 B` (`float`) | `[0.0]` |
| **Cbuf** | `0xA98E2243` | `specularColor` | `4 B` (`float`) | `[1.0]` (`armortorsoswat`) |
| **Cbuf** | `0xFF11711D` | `specMapIntMask` | `12 B` (`vec3`) | `[1.0, 0.0, 0.0]` |
| **Cbuf** | `0x5EEBED48` | `emissiveMultiplier` | `4 B` (`float`) | `[1.0]` (`zion2_mid`) |
| **Cbuf** | `0x7AB0FD74` | `emissiveColorMultiplier` | `12 B` (`vec3`) | `[1.0, 1.0, 1.0]` (`zion2_mid`) |
| **Cbuf** | `0x4F0F4EA6` | `transmission_roughness` | `4 B` (`float`) | `[0.85]` (`zion2_mid` glass) |
| **Cbuf** | `0x8B8582AC` | `translucency` | `4 B` (`float`) | `[0.0]` |
| **Cbuf** | `0xCFF102ED` | `wrinkleMultiplier` | `4 B` (`float`) | `[1.0]` (`armortorsoswat`) |
| **Cbuf** | `0xE1691203` | `eyeWetness` | `4 B` (`float`) | `[0.0]` (`firewitch_head`) |
| **Cbuf** | `0x67B37BF1` | `dirtRoughness` | `4 B` (`float`) | `[0.0]` |
| **Cbuf** | `0x7E2AD953` | `dirtIntensity` | `4 B` (`float`) | `[0.0]` |
| **Cbuf** | `0x3BB5EB4C` | `dirtDiffuseIntensity` | `4 B` (`float`) | `[1.0]` |
| **Cbuf** | `0xDC50E20B` | `dirtUVScale` | `8 B` (`vec2`) | `[1.0, 1.0]` |
| **Cbuf** | `0x90F20D1D` | `dirtUVBias` | `8 B` (`vec2`) | `[0.0, 0.0]` |
| **Cbuf** | `0xE9D92747` | `dirtTileScale` | `4 B` (`float`) | `[1.0]` (`zion2_mid`) |
| **Cbuf** | `0x3EECFE54` / `0x458013DC` | `dirtFactor` / `dirtBlend` | `4 B` (`float`) | `[1.0]` (`bridge_07`) |
| **Cbuf** | `0x52894254` | `dustIntensity` | `4 B` (`float`) | `[0.0]` |
| **Cbuf** | `0xD87B4F49` / `0xFB382D27` | `puddleHeightBias` / `puddleMaskScale` | `4 B` (`float`) | `[0.0]` / `[2.0]` |
| **Cbuf** | `0x29265D05` / `0xBA3B95DB` / `0xCBC6C5B3` | `blendOffset` / `blendIntensity` / `blendSoftness` | `4 B` (`float`) | `[0.0]` / `[1.0]` / `[0.2]` |
| **Cbuf** | `0xC48F7509` | `shadowAlpha` | `4 B` (`float`) | `[1.0]` (`bridge_07`) |

Notice a **shared core PBR sub-block** across static (`bridge_05_detail` `+0x040`), ped (`armortorsoswat` `+0x010`), and vehicle (`zion2_mid` `+0x100`) shaders: `tintOverride` (`vec4`), followed at `+0x2C` by `bumpiness` (`float`), and `0x6022028B` (`vec4` `[0, 0, 24, 24]` detail UV offset/tiling).

---

## 4. Textured PBR glTF 2.0 Export (`tools/pbr_glb_builder.py`)

`tools/pbr_glb_builder.py` is a standalone, stdlib-only Python 3 CLI that:
1. Resolves every `grmShader` `grcTextureReference` across all **57 `.ttpf` files** (`data\ttdb\**` + `pack\*\data\ttdb\**`) via deterministic sharding + on-disk binary search, with fallback to **`textures.rpf` `.ytd`** dictionaries by `ytd_hash32`.
2. Selects the optimal Zlib streaming mip (`--max-tex-size`, defaulting to `256`, or `0` for full mip 0), automatically falling back to the nearest Zlib mip when a mip chunk uses Xbox BCPack.
3. Deswizzles AMD RDNA2 / Xbox Scarlett `ADDR_SW_4KB_S` and `ADDR_SW_64KB_S`, decodes **BC1, BC3, BC4, BC5 (with tangent-space Z reconstruction), full 8-mode BC7, RGBA8, BGRA8, and A8** in pure Python, and embeds valid PNG images directly into the `.glb` binary chunk (with optional `--dump-dds` for DX10 `.dds` sidecars).
4. Exports `POSITION`, `NORMAL`, **`TANGENT` (`VEC4` with Duff-ONB XYZ + handedness W)**, corrected Q3.13/`f32` `TEXCOORD_0`/`TEXCOORD_1`, `COLOR_0`, optional 4/8-bone skinning, and `pbrMetallicRoughness` + `normalTexture` + `emissiveTexture`, followed by full structural and numerical validation.

### 4.1 Verified PBR `.glb` Export Metrics (`--max-tex-size 256`)

| Asset | Class | Output Size | Verts | Tris | Mats | Embedded PNGs (Decoded Formats) | Joints | `norm_err` | `tan_err` | `orth_err` (`\|T·N\|`) | `w_err` |
| :--- | :---: | ---: | ---: | ---: | :---: | :--- | :---: | :---: | :---: | :---: | :---: |
| `ap_04_bridge_05_detail.#dr` | Static `.ydr` | 268,624 B | 2,824 | 3,030 | 3 | **5** (`BC7_SRGB`, `BC1`, `BC3`) | 0 | `3.03e-08` | `3.76e-08` | `3.61e-08` | `0.00e+00` |
| `armortorsoswat` | Ped `.ydd` | 905,144 B | 4,932 | 5,404 | 1 | **3** (`BC4`, `BC5` normal, `BC1`) | 69 | `4.05e-08` | `3.98e-08` | `7.55e-08` | `5.49e-08` |
| `zion2_mid.#ft` | Vehicle `.yft` | 6,370,816 B | 67,445 | 66,546 | 39 | **7** (`BC7_SRGB`, `BC5`, `BC3_SRGB`, `A8`) | 378 | `4.76e-08` | `4.62e-08` | `7.69e-08` | `4.66e-08` |

### 4.2 CLI Usage

```powershell
# 1. Verify Slot 2 (0x21) Duff-ONB tangents and Slot 11/19 (0x27) auxiliary tangents
python -B tools/pbr_glb_builder.py verify-tangents d:\Games\GTA6\levels.rpf --offset 0x01C5F17000
python -B tools/pbr_glb_builder.py verify-tangents d:\Games\GTA6\levels.rpf --offset 0x01C6047000
python -B tools/pbr_glb_builder.py verify-tangents d:\Games\GTA6\packs.rpf --offset 0x0047827000
python -B tools/pbr_glb_builder.py verify-tangents d:\Games\GTA6\levels.rpf --offset 0x10D84D6000

# 2. Inspect grmShaderGroup samplers, TTDB hits, and resolved cbuf parameters
python -B tools/pbr_glb_builder.py inspect-shader d:\Games\GTA6\levels.rpf --offset 0x01C5F17000 --game-dir d:\Games\GTA6 --resolved-only
python -B tools/pbr_glb_builder.py inspect-shader d:\Games\GTA6\packs.rpf --offset 0x0047827000 --game-dir d:\Games\GTA6 --resolved-only

# 3. Export fully textured PBR .glb (with embedded PNGs + TANGENT vec4 + optional DX10 .dds dump)
python -B tools/pbr_glb_builder.py export d:\Games\GTA6\levels.rpf --offset 0x01C5F17000 --out $env:TEMP\bridge_05_pbr.glb --game-dir d:\Games\GTA6 --max-tex-size 256
python -B tools/pbr_glb_builder.py export d:\Games\GTA6\packs.rpf --offset 0x0047827000 --out $env:TEMP\armortorsoswat_pbr.glb --game-dir d:\Games\GTA6 --max-tex-size 256
python -B tools/pbr_glb_builder.py export d:\Games\GTA6\levels.rpf --offset 0x10D84D6000 --out $env:TEMP\zion2_mid_pbr.glb --game-dir d:\Games\GTA6 --max-tex-size 256
```

---

## 5. Open Items

- **Xbox BCPack hardware decompression**: Textures whose chunks are exclusively `BCPACK` (`0x04`/`0x14`) cannot be decoded without an Xbox Velocity Architecture BCPack decoder; `pbr_glb_builder.py` gracefully falls back to any Zlib mip chunk when present.
- **Remaining shader preset & cbuf hashes**: 35 shader/sampler/constant JOAAT names are now resolved; remaining vehicle/ped-specific hashes (e.g. `0xD41DDCC3`, `0xD5ED50F4`, `0x4AA38282`, `0x8ADB8480`) remain hash-only without an external shader preset dictionary.
- **Ped Slot 17 (`0x84`) bit layout**: Confirmed as a populated 16 B/v auxiliary stream on skinned ped armor; exact per-field unpacking remains to be mapped.
