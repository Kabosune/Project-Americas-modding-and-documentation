# RAGE 9 Packed TBN Normals, Skinned Vertex Buffers, `grmShaderGroup` Materials & glTF 2.0 Export

This specification documents the RAGE 9 packed 32-bit TBN normal encoding (Slot 2 `0x21`), full Structure-of-Arrays (SoA) vertex buffer slot/format registry across static and skinned drawables, 4-bone/8-bone/16-bit skinning and bone-palette mapping, and `grmShaderGroup` shader/material parameter blocks with direct `.ytd` / `.ttpf` (TTDB) texture linkage. Every structure and formula is verified directly against unencrypted RPF9-embedded `RSC` payloads in `d:\Games\GTA6`.

Companion CLI tool: [tools/gltf_export.py](../tools/gltf_export.py) (`inspect`, `verify-normals`, `export`).

---

## 1. SoA Vertex Buffer Descriptor Table & Format Registry

Every `grmGeometry` physical vertex buffer (`vb_phys_ptr`, `0x60xxxxxx`) begins with a **22-entry (`0x58` B) `uint32` stream descriptor table**. Analysis of 16-byte vertex attributes (`0x84` on ped armor, `0x8C` on cloth/vehicle geoms) and 1-byte rigid bone indices (`0x00` on vehicles) refines the descriptor bit-packing to an **8-bit format code** and **2-byte-aligned relative offset**:

```text
stream_rel_offset = (desc >> 8) << 1   # Byte offset from vb_phys_ptr (even / aligned)
stream_format     = desc & 0xFF        # 8-bit format & stride code (0x00 is valid when desc != 0)
```

Notice that `(stream_format >> 5) * 4` gives the exact per-vertex byte stride for all multi-byte formats (`0x2x` = 4 B, `0x4x` = 8 B, `0x6x` = 12 B, `0x8x` = 16 B), while `0x00` is 1 B (`R8_UINT`).

### 1.1 Observed Semantic Slots & Format Codes

Verified across static props (`levels.rpf`), ped `.ydd` drawables (`packs.rpf`), cloth `.ydr` (`levels.rpf`), and vehicle `.yft` fragments (`levels.rpf`):

| Slot | Semantic | Observed Format(s) | Stride | Encoding / Notes |
| :---: | :--- | :--- | :---: | :--- |
| `0` | `POSITION` | `0x42` / `0x63` | 8 B / 12 B | Quantized 64-bit `(24, 24, 16)` (§1.2) or `float32[3]` |
| `1` | `COLOR0` | `0x26` | 4 B | `R8G8B8A8_UNORM` primary vertex color / AO |
| `2` | `NORMAL` (TBN) | `0x21` / `0x63` | 4 B / 12 B | Packed 32-bit octahedral TBN (§2) or `float32[3]` |
| `3` | `TEXCOORD0` | `0x28` / `0x42` | 4 B / 8 B | IEEE `float16[2]` (`0x28`) or `float32[2]` (`0x42`) |
| `4` | `TEXCOORD1` | `0x28` / `0x42` | 4 B / 8 B | Secondary UV (`float16[2]` or `float32[2]`) |
| `6` | `BLENDWEIGHT0` | `0x26` | 4 B | `R8G8B8A8_UNORM` bone weights 0..3 |
| `7` | `BLENDWEIGHT1` | `0x26` | 4 B | `R8G8B8A8_UNORM` bone weights 4..7 (8-bone ped skinning) |
| `8` | `BLENDINDICES0` | `0x00` / `0x25` / `0x4A` / `0x8C` | 1 / 4 / 8 / 16 B | `R8_UINT` (rigid 1-bone), `R8G8B8A8_UINT` (≤255 bones), `R16G16B16A16_UINT` (>255 bones, e.g. 378-bone vehicles), `0x8C` (16 B cloth/special) |
| `9` | `BLENDINDICES1` | `0x25` | 4 B | `R8G8B8A8_UINT` bone indices 4..7 (8-bone ped skinning) |
| `11` | `TANGENT0` | `0x27` | 4 B | Packed 32-bit tangent / secondary TBN |
| `12` | `COLOR1` | `0x26` | 4 B | `R8G8B8A8_UNORM` secondary vertex color / blend mask |
| `13` | `COLOR2` | `0x26` | 4 B | `R8G8B8A8_UNORM` tertiary vertex color (peds/vehicles) |
| `14` | `TEXCOORD2` | `0x28` / `0x42` | 4 B / 8 B | Tertiary / lightmap / detail UV |
| `15` | `TEXCOORD3` | `0x28` | 4 B | Quaternary UV (`float16[2]`, peds/vehicles) |
| `17` | `EXTRA_17` | `0x42` / `0x84` | 8 B / 16 B | Vehicle damage / ped morph/cloth auxiliary per-vertex stream |
| `19` | `TANGENT1` | `0x27` | 4 B | Secondary packed 32-bit tangent (ped armor) |

### 1.2 Corrected `0x42` Quantized 64-Bit Position Bit Layout & Meshlet Flag

> [!IMPORTANT]
> **Critical Correction to `0x42` Quantized Position Unpacking:**
> Normal-vs-face-normal verification exposed a subtle bit-order difference in the 64-bit quantized position word `uint64 q` compared to earlier `(q & 0xFFFFFF)` / `((q >> 24) & 0xFFFFFF)` assumptions. While both span the same aggregate AABB, the true RAGE 9 bit-packing places `u` in bits `8..31` and splits `v` across bits `32..47` (high 16) and bits `0..7` (low 8):
>
> ```python
> u = ox + ((q >> 8) & 0xFFFFFF) * sx
> v = oy + ((((q >> 32) & 0xFFFF) << 8) | (q & 0xFF)) * sy
> w = oz + ((q >> 48) & 0xFFFF) * sz
> # Permute (u, v, w) -> (x, y, z) by short_axis (vb + 0x6C):
> #   axis == 0 -> (w, v, u),  axis == 1 -> (v, w, u),  axis == 2 -> (u, v, w)
> ```
>
> Applying this exact bit layout raises triangle face-normal agreement from `mean_dot = +0.05..+0.24` (with 24–36% inverted faces) to **`mean_dot = +0.945..+0.998`** with **`0.0–0.1%` inverted faces** across every tested mesh.
>
> Additionally, vehicle `.yft` meshlet headers use `ml_flag = 0xC0` (`0x80 | 0x40`); the 16-bit global vertex index check must test **`bool(ml_flag & 0x80)`** rather than `ml_flag == 0x80`.

---

## 2. Slot 2 (`0x21`) Packed 32-Bit Octahedral TBN Format

Slot 2 with format code `0x21` stores a **32-bit `R10G10B10A2_UNORM`-style packed TBN frame** per vertex:

| Bits | Width | Field | Decoding / Meaning |
| :--- | :---: | :--- | :--- |
| `0..9` | 10 | `oct_x` | Unsigned 10-bit octahedral X coordinate: `x = oct_x * (2.0 / 1023.0) - 1.0` |
| `10..19` | 10 | `oct_y` | Unsigned 10-bit octahedral Y coordinate: `y = oct_y * (2.0 / 1023.0) - 1.0` |
| `20..29` | 10 | `tangent_angle` | Unsigned 10-bit tangent rotation angle in `[0, 2π)` around `N` (`512 ≈ 180°`) |
| `30` | 1 | `handedness` | Bitangent handedness sign: `0` → `-1.0`, `1` → `+1.0` (verified **99.3–99.6%** against UV0 `sign(dot(cross(N, T), B))` on `ap_04_bridge_07.#dr`: `52,735/53,106` neg for bit30=0, `20,505/20,582` pos for bit30=1) |
| `31` | 1 | `tbn_flag` | Mode / tangent-space flag bit (set on >99% of static/ped vertices) |

### 2.1 Octahedral Normal Decoding Formula

```python
def decode_slot2_oct_normal(v: int) -> tuple[float, float, float]:
    x = (v & 0x3FF) * (2.0 / 1023.0) - 1.0
    y = ((v >> 10) & 0x3FF) * (2.0 / 1023.0) - 1.0
    z = 1.0 - abs(x) - abs(y)
    if z < 0.0:
        ox = (1.0 - abs(y)) * (1.0 if x >= 0.0 else -1.0)
        oy = (1.0 - abs(x)) * (1.0 if y >= 0.0 else -1.0)
        x, y = ox, oy
    inv_len = math.sqrt(x * x + y * y + z * z)
    return (x / inv_len, y / inv_len, z / inv_len)
```

### 2.2 Quantitative Normal Verification Across Real Assets

Measured via `tools/gltf_export.py verify-normals` comparing averaged decoded Slot 2 vertex normals against geometric triangle face normals (`normalize(e1 × e2)`):

| Archive & Offset | Asset | Class | Geoms | Triangles | `|n|` Range | `mean_dot` | `mean_|dot|` | `dot > 0.9` | `dot < -0.9` |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `levels.rpf @ 0x01C5F17000` | `ap_04_bridge_05_detail.#dr` | Static `.ydr` | 3 | 3,030 | `[1.00000, 1.00000]` | **+0.9977** | 0.9978 | **99.6%** | 0.0% |
| `levels.rpf @ 0x01C6047000` | `ap_04_bridge_07.#dr` | Static `.ydr` | 13 | 74,744 | `[1.00000, 1.00000]` | **+0.9837** | 0.9841 | **96.8%** | 0.0% |
| `packs.rpf @ 0x0047827000` | `armortorsoswat_fr1_001...#dr` | Skinned Ped `.ydd` | 1 | 5,404 | `[1.00000, 1.00000]` | **+0.9769** | 0.9769 | **93.6%** | 0.0% |
| `packs.rpf @ 0x0072670000` | `hc_cs_firewitch_head..._eyes.#dr` | Skinned Ped `.ydd` | 1 | 402 | `[1.00000, 1.00000]` | **+0.9549** | 0.9581 | **86.6%** | 0.0% |
| `levels.rpf @ 0x10D84D6000` | `zion2_mid.#ft` | Skinned Vehicle `.yft` | 19 | 66,225 | `[1.00000, 1.00000]` | **+0.9454** | 0.9498 | **86.8%** | 0.1% |

---

## 3. Skinned Drawables: Blend Weights, Blend Indices & Bone Palettes

RAGE 9 supports three skinning modes depending on bone count and influence count:

1. **8-Bone Skinned Peds** (e.g. `packs.rpf @ 0x0047827000` `armortorsoswat`, 69 bones; `@ 0x0072670000` `firewitch_head`, 43 bones):
   - **Slots 6 & 7 (`0x26`, `R8G8B8A8_UNORM`)**: `BLENDWEIGHT0` (influences 0..3) and `BLENDWEIGHT1` (influences 4..7).
   - **Slots 8 & 9 (`0x25`, `R8G8B8A8_UINT`)**: `BLENDINDICES0` (palette indices 0..3) and `BLENDINDICES1` (palette indices 4..7).
   - **Exact normalization**: `sum(w0) + sum(w1) == 255` on **4,932 / 4,932** vertices (`armortorsoswat`) and **229 / 229** vertices (`firewitch_head`).
2. **4-Bone 16-Bit Skinned Vehicles** (e.g. `levels.rpf @ 0x10D84D6000` `zion2_mid.#ft`, 378 bones > 255):
   - **Slot 6 (`0x26`, `R8G8B8A8_UNORM`)**: `BLENDWEIGHT0` (4 weights summing to 255).
   - **Slot 8 (`0x4A`, `R16G16B16A16_UINT`)**: 4 × 16-bit direct skeleton bone indices (`0..377`).
3. **Rigid Single-Bone Vehicle Parts** (e.g. `zion2_mid.#ft` `geom[0], geom[2], ...`):
   - **Slot 6 absent**; **Slot 8 (`0x00`, `R8_UINT`)**: 1 byte per vertex giving a single rigid bone index (weight = `1.0`).

### 3.1 Bone Palette Mapping (`grmModel + 0x28`)

| `grmModel` Offset | Size | Type | Field | Notes |
| :--- | :---: | :--- | :--- | :--- |
| `+0x14` | 2 | `uint16` | `matrix_count` | Number of palette entries (`62` on `armortorsoswat`, `6` on `firewitch_head`, `378` on `zion2_mid`). Matches `grmGeometry + 0x2C` (`uint32`). |
| `+0x28` | 8 | `ptr64` | `bone_palette_ptr` | On ped drawables: array of `uint32[matrix_count]` **strictly ascending lowercase `joaat(bone_name)` hashes**. |

- **Palette-mapped ped drawables**: Vertex `BLENDINDICES` value `k ∈ [0 .. matrix_count - 1]` indexes `bone_palette_ptr[k]`, which resolves via `crSkeletonData`'s `joaat(bone_name)` table to the exact bone index:
  - `armortorsoswat`: **62 / 62 (100%)** palette hashes resolve in `crSkeletonData` (`GM_U01_C_Spine4_CB`, `GM_U01_C_Spine1_LB`, ...).
  - `firewitch_head`: **6 / 6 (100%)** resolve (`FB_L_Iris`, `FB_L_Pupil`, `FB_L_Eyeball_Roll`, `FB_R_Iris`, `FB_R_Pupil`, `FB_R_Eyeball_Roll`), and spatial verification confirms 100% of `FB_L_*` vertices lie on the left eyeball (`X ∈ [+0.0166, +0.0439]`) and 100% of `FB_R_*` vertices lie on the right eyeball (`X ∈ [-0.0444, -0.0166]`).
- **Direct-indexed vehicle fragments**: When `matrix_count == num_bones` (e.g. `378 == 378` on `zion2_mid`), vertex `BLENDINDICES` index directly into `crSkeletonData.bones[0..num_bones-1]`.

### 3.2 `Mat34V` Inverse-Bind Matrix to glTF 2.0 `MAT4` Conversion

RAGE 9 `crSkeletonData.inv_bind_matrices_ptr` (`+0x30`) stores row-vector `Mat34V` matrices (`4 × vec4`, rows 0–2 = 3×3 basis, row 3 = translation). Because a row-major row-vector matrix `M` has the exact same 16-float memory order as a column-major column-vector matrix `M^T`, setting the fourth component of each row to `(0, 0, 0, 1)` yields the exact glTF 2.0 column-major `inverseBindMatrices` `MAT4`.

---

## 4. `grmShaderGroup`, `grmShader` & Texture Reference Linkage

`rmcDrawable + 0x10` points to `grmShaderGroup`:

### 4.1 `grmShaderGroup` Header (`0x40` B)

| Offset | Size | Type | Field | Example (`ap_04_bridge_05_detail.#dr @ 0x1D70`) |
| :--- | :---: | :--- | :--- | :--- |
| `+0x00` | 8 | `uint64` | `vtable` | `0` on disk |
| `+0x08` | 8 | `ptr64` | `tex_dict_ptr` | Optional embedded `pgDictionary<grcTexture>*` (`0` when external) |
| `+0x10` | 8 | `ptr64` | `shaders_ptr` | `grmShader*[shader_count]` (`0x50002030`) |
| `+0x18` | 4 | `uint16[2]` | `shader_count, shader_cap` | `3, 3` (`39, 39` on `zion2_mid`) |

### 4.2 `grmShader` Entry (`0x40` B each)

| Offset | Size | Type | Field | Example (`PED_ARMOR grmShader[0] @ 0x4DF0`) |
| :--- | :---: | :--- | :--- | :--- |
| `+0x00` | 4 | `uint32` | `shader_hash` | `0xD5ED50F4` (`0xD41DDCC3` on bridge, `0x4AA38282` on `zion2_mid`) |
| `+0x04` | 4 | `char[4]` | `tag` | `"atem"` (`6D 65 74 61` LE = `"meta"` reversed) |
| `+0x08` | 8 | `ptr64` | `cbuf_ptr` | Constant buffer block (`+0x00`: self-pointer `cbuf_ptr + 8`; `+0x08..`: packed float/vec4 constants) |
| `+0x10` | 8 | `ptr64` | `tex_refs_ptr` | `grcTextureReference*[tex_count]` (`0` for unbound optional sampler slots) |
| `+0x20` | 8 | `ptr64` | `param_desc_ptr` | Parameter descriptor table (8-byte header + `total_params × 8`-byte entries) |
| `+0x38` | 8 | `uint64` | `flags_and_size` | Bits `16..31` = `param_block_size` (`0x00E8 = 232 B`), bits `32..39` = `draw_bucket` (`1` = ped/veh, `4` = static) |

### 4.3 Parameter Descriptor Table (`param_desc_ptr`)

- **Header (`+0x00..+0x07`)**:
  - `+0x01` (`uint8`): `tex_count` — number of texture sampler slots (`6` on bridge, `4` on `PED_ARMOR`, `7` on `PED_HEAD`).
  - `+0x04` (`uint16`): `total_params` — total parameter count (`61`, `33`, `42`).
- **Entries (`+0x08 + i * 8`, `{uint32 name_hash, uint32 meta}`)**:
  - **Texture samplers (`i < tex_count`)**: `meta = i * 4`. Verified JOAAT parameter hashes:
    - `0xC8E8C282` = `DiffuseTex`
    - `0x2C8D7182` = `TintPaletteTex`
    - `0xC6F46E79` = `SpecularTex`
    - `0x1E77BF4C` = `BumpTex`
    - `0x739E3D0D` = `SpecularTex2`
  - **Constant buffer parameters (`i >= tex_count`, `meta & 0xFF == 0x03`)**:
    - `cbuf_offset = (meta >> 8) & 0xFFF` (byte offset from `cbuf_ptr + 8`)
    - `cbuf_size   = (meta >> 20) & 0xFFF` (`4` = `float`, `8` = `vec2`, `12` = `vec3`, `16` = `vec4`)

### 4.4 `grcTextureReference` (`0x50` B) → `.ytd` & `.ttpf` (TTDB) Linkage

Each non-null pointer in `tex_refs_ptr[i]` points to a `0x50`-byte `grcTextureReference` whose `+0x30` (`ptr64 meta_ptr`) points to a **16-byte `grcTextureRefMeta`** preceded by a 16-byte header (`meta_ptr - 0x10`):

| Offset (rel. `meta_ptr`) | Size | Type | Field | Verified Link |
| :--- | :---: | :--- | :--- | :--- |
| `-0x10` | 8 | `uint64` | `ref_type` | `6` (`0x0000000000000006`) |
| `-0x08` | 4 | `uint32` | `ytd_hash32` | `atStringHash` lookup key for `.ytd` (`pgDictionary<grcTexture>`) |
| `+0x00` | 8 | `ptr64` | `name_ptr` | Points to `meta_ptr - 0x0B` (stripped empty `""` string in shipping builds) |
| `+0x08` | 8 | `uint64` | `ttdb_hash64` | **`atHash64` direct binary-search key into `.ttpf` `ETPF` `sorted_hashes[]`** |

Direct cross-archive TTDB verification (9/14 sampled texture references matched directly in `d:\Games\GTA6\data\ttdb\*.ttpf`, including **4/4** on `PED_ARMOR`):
- `PED_ARMOR` `SpecularTex` `0xF80ED7AEFF40D8BF` → `data\ttdb\peds\ttdb_peds_3_3.ttpf[6278]`
- `PED_ARMOR` `BumpTex` `0xBEAB442767510AF6` → `data\ttdb\peds\ttdb_peds_2_3.ttpf[4775]`
- `PED_ARMOR` `SpecularTex2` `0xE716BD3D10A7C801` → `data\ttdb\peds\ttdb_peds_1_3.ttpf[5827]`
- `PED_ARMOR` `0x8ADB8480` `0x8D1FC201087BAF69` → `data\ttdb\peds\ttdb_peds_1_3.ttpf[3528]`
- `PED_HEAD` `DiffuseTex` `0x429453B7A2EB9980` → `data\ttdb\peds\ttdb_peds_0_3.ttpf[1766]`
- `BRIDGE_05_DETAIL` `DiffuseTex` `0x9BF85C063EEBEC40` → `data\ttdb\terrain\ttdb_terrain_0_7.ttpf[5426]`

---

## 5. CLI Usage & Verified Export Results (`tools/gltf_export.py`)

```powershell
# Inspect vertex slots, skeleton/bone-palette, and grmShaderGroup materials
python -B tools/gltf_export.py inspect d:\Games\GTA6\packs.rpf --offset 0x0047827000
python -B tools/gltf_export.py inspect d:\Games\GTA6\levels.rpf --offset 0x10D84D6000 --max-shaders 3

# Quantitatively verify decoded Slot 2 (0x21) normals against triangle face normals
python -B tools/gltf_export.py verify-normals d:\Games\GTA6\levels.rpf --offset 0x01C6047000
python -B tools/gltf_export.py verify-normals d:\Games\GTA6\levels.rpf --offset 0x10D84D6000

# Export validated glTF 2.0 (.glb or .gltf + .bin) for static, ped, and vehicle drawables
python -B tools/gltf_export.py export d:\Games\GTA6\levels.rpf --offset 0x01C5F17000 --out $env:TEMP\bridge_05_detail.glb
python -B tools/gltf_export.py export d:\Games\GTA6\levels.rpf --offset 0x01C6047000 --out $env:TEMP\bridge_07.gltf
python -B tools/gltf_export.py export d:\Games\GTA6\levels.rpf --offset 0x038C0D7000 --all --out $env:TEMP\ydd_water
python -B tools/gltf_export.py export d:\Games\GTA6\packs.rpf --offset 0x0047827000 --out $env:TEMP\ped_armor_8bone.glb
python -B tools/gltf_export.py export d:\Games\GTA6\levels.rpf --offset 0x10D84D6000 --out $env:TEMP\zion2_vehicle.glb
```

### Verified glTF 2.0 Validation Metrics

All exported `.glb` and `.gltf` + `.bin` files passed full structural and numerical validation (`0` OOB triangle or joint indices, exact `POSITION` accessor min/max bounds):

| Asset | Format | Output Size | Verts | Tris | Mats | Joints | Max `|n|-1` | Max `|Σw-1|` |
| :--- | :---: | ---: | ---: | ---: | :---: | :---: | :---: | :---: |
| `ap_04_bridge_05_detail.#dr` | `.glb` | 135,792 B | 2,824 | 3,030 | 3 | 0 | `3.03e-08` | `0.00e+00` |
| `ap_04_bridge_07.#dr` | `.gltf`+`.bin` | 135,173 B (JSON) | 70,116 | 74,744 | 14 | 0 | `4.15e-08` | `0.00e+00` |
| `ydd_water` (6 drawables) | `.glb` × 6 | 42,408 B | 229 | 241 | 6 × 1 | 0 | `0.00e+00` | `0.00e+00` |
| `armortorsoswat` (8-bone) | `.glb` | 511,112 B | 4,932 | 5,404 | 1 | 69 | `4.05e-08` | `5.49e-08` |
| `hc_cs_firewitch_head` (eyes) | `.glb` | 35,128 B | 229 | 402 | 1 | 43 | `2.97e-08` | `2.98e-08` |
| `zion2_mid.#ft` (vehicle) | `.glb` | 5,283,164 B | 67,445 | 66,546 | 39 | 378 | `4.76e-08` | `4.66e-08` |

---

## 6. Open Items

- **Slot 11 / 19 (`0x27`) packed tangent & Slot 2 `[29:20]` tangent basis**: While `bits [29:20]` of Slot 2 are confirmed to store the 10-bit tangent angle and `bit 30` the bitangent handedness sign (99.3–99.6% agreement), the exact reference-axis construction (`Frisvad` vs `Duff` vs `cross(N, up)`) for reconstructing `T` from the 10-bit angle and the exact bit layout of auxiliary Slot 11/19 (`0x27`) remain to be pinpointed.
- **Slot 17 (`0x42`/`0x84`) & Slot 8 (`0x8C`)**: Observed on ped armor (`0x84`, 16 B/v), vehicles (`0x42`, 8 B/v), and cloth (`0x8C`, 16 B/v); likely vehicle deformation/damage offsets and cloth simulation bindings.
- **Shader/constant JOAAT dictionary**: Five core sampler names (`DiffuseTex`, `TintPaletteTex`, `SpecularTex`, `BumpTex`, `SpecularTex2`) are resolved; remaining shader preset hashes (e.g. `0xD41DDCC3`, `0xD5ED50F4`, `0x4AA38282`) and constant buffer parameter names remain hash-only without an external shader name dictionary.
