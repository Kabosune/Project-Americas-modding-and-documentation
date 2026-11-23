# RPF9 (`9FPR`) Archive Format

All 22 top-level `.rpf` archives (as well as nested `.rpf` archives found inside `script.rpf` and `core_licenses_data.rpf`) use **RPF9**, identified by the 4-byte little-endian magic `39 46 50 52` (`"9FPR"` / `0x52504639`).

---

## 64-Byte Unencrypted Header (`0x00..0x3F`)

All fields are little-endian `uint32` unless noted:

| Offset | Size | Field | Observed Values / Notes |
| :--- | :--- | :--- | :--- |
| `0x00` | 4 | `magic` | `0x52504639` (`"9FPR"`) |
| `0x04` | 4 | `hdr_block_end` (`u1`) | 16-byte aligned offset; end of primary TOC/header block (e.g. `0x360` in `appdata0.rpf`, `0x9580` in `common.rpf`). |
| `0x08` | 4 | `toc_end` (`u2`) | 16-byte aligned offset; always `< u1`. |
| `0x0C` | 4 | `extra_table_size` (`u3`) | 16-byte aligned size; in `common.rpf`, `align4096(u1 + u3) = 0xD000` is the first payload offset. |
| `0x10` | 8 | `archive_id / salt` (`u4..u5`) | Unique 64-bit value per `.rpf` file. |
| `0x18` | 4 | `const_a` (`u6`) | Always `0x00047A00` across all 22 top-level archives. |
| `0x1C` | 4 | `const_b` (`u7`) | Always `0x00000150` across all 22 top-level archives. |
| `0x20` | 4 | `sub_flags` (`u8`) | `0x00010003` – `0x00010007`. |
| `0x24` | 4 | `entry_count` (`u9`) | Scales with archive complexity (e.g. `2` in `appdata0.rpf` / `script.rpf`, `0x1A2` in `common.rpf`, `0x81E` in `levels.rpf`). |
| `0x28` | 4 | `key_id` (`u10`) | Only **4 distinct values** observed across all 22 archives (see table below). |
| `0x2C` | 4 | `version_flags` (`u11`) | `0x00090F01` or `0x00090F02` (byte `0x09` corresponds to RPF9). |
| `0x30` | 16 | `reserved` | `0x00000010` followed by 12 zero bytes. |

### Observed `key_id` (`0x28`) Values

| `key_id` | Example Archives |
| :--- | :--- |
| `0xD98004D5` | `anim.rpf`, `levels.rpf`, `navmeshes.rpf`, `packs.rpf`, `core_bvh4.rpf`, `core_licenses_data.rpf` |
| `0xDA72573E` | `appdata0.rpf`, `common.rpf`, `movies.rpf`, `shaders.rpf`, `story000_bvh4.rpf` |
| `0xD5C19F6B` | `data.rpf`, `textures.rpf`, `story000.rpf`, `core_restofworld.rpf`, `shared_minigame000.rpf` |
| `0xC0A92754` | `audio.rpf`, `script.rpf`, `story000_script.rpf` |

### Encrypted TOC (`0x40..`)

- The TOC region starting at `0x40` is encrypted.
- Notably, the first **32 bytes (`0x40..0x5F`)** are **byte-for-byte identical** across all 22 top-level archives:
  ```
  5F 08 DA AB EC BD D4 02 58 C3 51 68 07 02 4C 24
  FB 9F 75 67 55 EF 4B E4 58 78 5B FE D8 AA 69 89
  ```
  This strongly suggests an identical root/header block encrypted deterministically (e.g. ECB or fixed-IV block).

---

## Unencrypted Embedded Payloads

Even without decrypting the RPF9 TOC, **many file payloads inside `.rpf` archives are stored unencrypted** (compressed with standard zlib `78 DA`, raw deflate, or nested `9FPR`):

1. **`common.rpf` (955+ intact zlib streams):**
   Scanning for `78 DA` yields hundreds of intact XML metadata and tuning files, including:
   - `timecycle_modifier_data` (49) & `timecycle_keyframe_data` (27)
   - `CVehiclePoints` (32), `CVehiclePerformanceMaps`, `CVehicleBoneOffsetsArray`
   - `CDataFileMgr__ContentChangeSetDef` (23) & `CDataFileMgr__ContentDef`
   - `CTuningFile` (10), `CDamageDataManager` (5), `CCoverProcessorTuning` (3), `GridAtlasInfo` (4)
2. **`shaders.rpf` (`SGD5` shader containers):**
   Contains raw-deflate (`wbits=-15`) compiled `DXBC` shaders preceded by a `0x000DDCE7` marker and length-prefixed ASCII shader names. See [tools/rpf9_shaders.py](../tools/rpf9_shaders.py).
3. **Nested RPF9 archives:**
   Archives such as `script.rpf` and `core_licenses_data.rpf` contain nested `9FPR` headers aligned to `0x1000` (4 KB) boundaries.
4. **BVH & Content Changesets:**
   `story000_bvh4.rpf` and `core_licenses_data.rpf` contain unencrypted zlib-compressed `CDataFileMgr__ContentChangeSetDef` XMLs referencing `levels/americas/...` map/BVH paths.
