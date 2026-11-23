# Shaders (`shaders.rpf` — `SGD5` / DXIL Shader Model 6.6)

`shaders.rpf` (`392.62 MB`, `key_id = 0xDA72573E`) contains **4,872 verified intact `DXBC`-wrapped DXIL shaders** stored unencrypted inside `SGD5` blocks (note: in the inspected dump, `88.94 MB` is intact and `303.69 MB` is zero-filled).

---

## `SGD5` Shader Entry Format

Each shader entry inside `shaders.rpf` has the following inline framing around the `0x000DDCE7` (`E7 DC 0D 00`) marker:

| Relative Offset | Size | Field | Notes |
| :--- | :--- | :--- | :--- |
| `marker - 6 - name_len - 1` | 1 | `name_len_plus_1` | Length of ASCII shader name + null terminator |
| `marker - 6 - name_len` | `name_len + 1` | `name` | Null-terminated ASCII shader name (e.g. `MSNC_VS_Cable_268cf7a5_Wrapped`) |
| `marker - 5` | 1 | `flag` | Shader pipeline / stage group flag (`0x32`, `0x3C`, `0x40`, `0x41`) |
| `marker - 4` | 4 | `comp_size_1` | Compressed payload size in bytes (`uint32`) |
| `marker + 0` | 4 | `marker` | Constant `E7 DC 0D 00` (`0x000DDCE7`) |
| `marker + 4` | 4 | `comp_size_2` | Duplicate of `comp_size_1` |
| `marker + 8` | 4 | `uncomp_size` | Uncompressed `DXBC` container size in bytes |
| `marker + 12` | `comp_size` | `payload` | **Raw deflate** (`zlib.decompress(buf, -15)`) → valid `DXBC` container |

---

## DXBC / DXIL Shader Model 6.6 Analysis

Every verified shader decompresses to a standard DirectX **DXBC** container holding **Shader Model `6.6` DXIL** (LLVM 3.7 bitcode) plus an Xbox Scarlett **`PRIV`** chunk (AMD RDNA2 / GDK compiled ISA/metadata):

### Observed DXBC Chunks
`SFI0` (Shader Feature Info), `ISG1` (Input Signature), `OSG1` (Output Signature), `PSV0` (Pipeline State Validation), `HASH`, **`DXIL`** (SM 6.6 bytecode), **`PRIV`** (Scarlett private ISA/metadata).

### `flag` Byte Breakdown

| `flag` | Count | DXIL Stages (`prog_type`) | Shader Model | Examples |
| :--- | ---: | :--- | :--- | :--- |
| `0x32` | 2,394 | `0` (`ps_6_6`), `1` (`vs_6_6`), `5` (`cs_6_6`) | **SM 6.6** | `VS_AlphaTransmissionFullScreenTri_*`, `VS_BlitGenAmbCube_*` |
| `0x41` | 2,268 | `5` (`cs_6_6`), `13` (`ms_6_6` **Mesh Shader**) | **SM 6.6** | `MSNC_VS_Cable_*`, `MST_DS_PNTri_*` |
| `0x3C` | 197 | `5` (`cs_6_6`) | **SM 6.6** | `cable:MSTS_VS_PNTri_*` |
| `0x40` | 16 | `1` (`vs_6_6`) | **SM 6.6** | `VS_ShadowRender_*`, `VS_ShadowRevealDenoising_*` |

### Notable Rendering Subsystems Evident in Shader Names
- **Mesh Shaders (`MS`: 942, `MSNC`: 656):** Heavy use of DirectX 12 Mesh Shaders (`ms_6_6`) for geometry pipelines.
- **GPU-Driven Culling (`InstanceCulling:CS`: 30, `indirect`: 143):** Compute-driven instance culling and indirect draw dispatch.
- **Raytracing / BVH (`bvh`: 41):** Acceleration structure / raytracing shaders (paired with `core_bvh4.rpf` and `story000_bvh4.rpf`).
- **Shadows & Lighting (`cascadeshadows`: 37, `prefilter`: 31, `postfx`: 30).**

---

## Extraction & Disassembly

```powershell
# Summarize shaders.rpf
python tools/rpf9_shaders.py summary

# List BVH or Mesh Shaders
python tools/rpf9_shaders.py list --filter bvh --limit 30

# Extract .dxbc files (can be disassembled with Microsoft dxc.exe -dumpbin)
python tools/rpf9_shaders.py extract --filter bvh --out extracted_shaders
```
