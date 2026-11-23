# RAGE 9 (GTA VI) Dialogue/Speech Cross-Links & `ptxFxList` (`.ypt`) Deep Internals

Hex-backed binary analysis and cross-archive linkage study of GTA VI's speech/dialogue pipeline (`audio.rpf`, `story000.rpf`, `data.rpf` `PRD0`, `script.rpf`, `story000_script.rpf`) and `rage::ptxFxList` (`.ypt`) particle systems (`data.rpf`, `core_restofworld.rpf`, `story000_restofworld.rpf`). All findings are derived strictly from game assets and metadata (zero executable or DLL inspection).

Companion CLI tool: [tools/dialogue_ptfx_inspect.py](../tools/dialogue_ptfx_inspect.py) (`dialogue-link`, `ptfx-inspect`, `ptfx-scan`).

---

## 1. Speech AWC (`ADAT` v1) ↔ `0x5C` Facial Clips ↔ `0xBD` Markers ↔ `sounds_common` ↔ `PRD0` / `script.rpf`

### 1.1 Multi-Modal Speech Stream Anatomy

Every resident speech stream in `audio.rpf` (ambient ped/combat banks, e.g. `@ 0x5A629E000`, `flags=0xFF02`, `576` streams) and `pack/story000/story000.rpf` (story dialogue banks, e.g. `@ 0x22CEFA000` `aft_int_airau_*`, `@ 0x22CF02000`, `con_showau_*`) carries **7 synchronized chunks**:

| Tag | Name | Role in Speech Stream |
| :---: | :--- | :--- |
| `0x55` | `data` | Opus (`codec = 11`) audio waveform in 2 KB pages |
| `0x76` | `format` | 32-byte format struct (`samples`, `sample_rate`, `channels`, `codec=11`) → exact audio duration |
| `0xA3` | `seektable` | `uint32[]` cumulative sample offsets per 2 KB Opus page |
| `0x36` | `peak` | Peak amplitude envelope |
| `0xB2` | `loudness` | `(uint32 sample_off, float32 dB)` pairs at 4,800-sample steps |
| `0x5C` | `animation_rsc8` | Embedded `RSC8` `crClipDictionary` carrying a **60 fps `FacialTranslation`** clip (`Auto_Face_A2A_MAYA_USER_FROMWAV`, audio-to-animation lipsync) |
| `0xBD` | `markers` | Array of 16-byte cue entries (`<IfII`: `uint32 hash`, `float32 val`, `uint32 u2`, `uint32 u3`) |

### 1.2 Exact 100% Stream-ID ↔ `0x5C` Wave-Name Hash Identity

Inside each `0x5C` `RSC8` `crClipDictionary` virtual segment (`pay[0x10:]`):

```text
# audio.rpf @ 0x5A629E000, stream[0] (sid = 0x000133C4)
0x5C virt+38: 6D 6F 76 65 5F 69 6E 5F 30 31 00        "move_in_01"
0x5C virt+68: C4 33 01 C0                             uint32 = 0xC00133C4 == joaat_lower("move_in_01")
```

- **Verified invariant (`100 / 100` streams on `audio.rpf @ 0x5A629E000` and `100%` on `story000.rpf @ 0x22CF02000`):**
  `ADAT.stream_info[i] & 0x1FFFFFFF == joaat_lower(wave_name) & 0x1FFFFFFF == u32(0x5C_virt + 0x68) & 0x1FFFFFFF`.
- Thus `0x5C` directly recovers the **plaintext wave name** (e.g., `move_in_01`, `threaten_shut_up_01`, `aft_int_airau_aaaa_01`, `con_showau_aasc_01`) for every facial-animated speech stream without needing RPF9 TOC decryption.

### 1.3 Opus Audio Duration vs. 60 fps `0x5C` Facial Duration & `0xBD` Markers

Every speech stream's `0xBD` chunk (`16 B` or `32 B`) uses two universal marker hashes:

| `0xBD` Hash | `value_f32` | `u3` | Meaning (Empirical) |
| :---: | :--- | :--- | :--- |
| `0xDBEDD43C` | `100.0`, `167.0`, `200.0`, `233.0`, `267.0`, `300.0` | `0` | **Facial pre-roll / lead-in in ms** (`6..18` frames @ 60 fps; present on `78/100` streams in `0x5A629E000`, mean `209.8 ms`) |
| `0xE5C74063` | `2.0 .. 5.0` | `2 .. 5` | **Speech delivery / vocal intensity tier** (`u3 == int(value_f32)`; present on `100%` of streams) |

Across `100` streams of `audio.rpf @ 0x5A629E000`, the 60 fps `FacialTranslation` clip is **always longer than the Opus audio** (`mean(facial - audio) = +0.333 s`), following a crisp bimodal A2A pad of **`+0.400 s` (+24 frames)** or **`+0.150 s` (+9 frames)** for pre-roll + post-roll blend-out:

| Archive & AWC Offset | Stream | Wave Name (`0x5C`) | `stream_id` (29b) | Opus Dur | `0x5C` Facial Dur (60 fps) | `Δ(fac−aud)` | `0xBD` Preroll | `0xBD` Tier | `sounds_common` (`0x11`) |
| :--- | :---: | :--- | :---: | ---: | ---: | ---: | ---: | :---: | :---: |
| `audio.rpf @ 0x5A629E000` | `s[0]` | `move_in_01` | `0x000133C4` | `0.817 s` | `1.217 s` (`74 f`) | `+0.400 s` | — | `5` | **Match** (`0xFE77E72A`) |
| `audio.rpf @ 0x5A629E000` | `s[1]` | `drug_deal_exchange_skittish_01` | `0x0023A3C6` | `2.107 s` | `2.250 s` (`136 f`) | `+0.143 s` | `200 ms` | `3` | **Match** |
| `audio.rpf @ 0x5A629E000` | `s[2]` | `threaten_shut_up_01` | `0x003E279F` | `1.287 s` | `1.700 s` (`103 f`) | `+0.413 s` | `100 ms` | `3` | **Match** (`0x37396E02`) |
| `audio.rpf @ 0x5A629E000` | `s[4]` | `snap_execution_button_01` | `0x004B11B6` | `0.746 s` | `1.150 s` (`70 f`) | `+0.404 s` | `267 ms` | `2` | **Match** |
| `story000.rpf @ 0x22CEFA000` | `s[0]` | `aft_int_airau_aaaa_01` | `0x090EE76F` | `1.129 s` | `1.533 s` (`93 f`) | `+0.404 s` | `267 ms` | `2` | story bank |
| `story000.rpf @ 0x22CF02000` | `s[0]` | `aft_int_airau_aaan_01` | `0x034C2998` | `2.132 s` | `2.533 s` (`153 f`) | `+0.401 s` | `233 ms` | `2` | story bank |
| `story000.rpf @ 0x22CF02000` | `s[1]` | `aft_int_airau_aaag_01` | `0x0694F77A` | `3.966 s` | `4.367 s` (`263 f`) | `+0.401 s` | `200 ms` | `2` | story bank |
| `story000.rpf @ 0x22CF02000` | `s[2]` | `aft_int_airau_aaah_01` | `0x1CFD5859` | `1.765 s` | `2.167 s` (`131 f`) | `+0.402 s` | `200 ms` | `2` | story bank |

### 1.4 Unencrypted `audio.rpf` Config Metadata (`0x00002000`) & `audSpeechSound` Linkage

Nested RPF9 `#0` of `audio.rpf` (`@ 0x00002000..0x01294000`, `18.57 MB`, `18` entries, `key=0xDA72573E`) stores **19 unencrypted zlib-compressed audio metadata blobs**, including:
- `@ 0x00036000`: manifest declaring `BaseCommon:sounds_common:Sounds`, `BaseCommon:speech2_common:Speech`, `BaseCommon:dynamix_common:DynamicMixer`, `BaseCommon:audioconfig_common:AudioConfig`, `BaseCommon:curves_common:Curves`, `BaseCommon:categories_common:Categories`.
- `@ 0x00B01000` (`3,169 B`): plaintext list of **102 audio packs**, including `Core.Speech.Ped`, `Core.Speech.Player`, `Core.Speech.Silent`, `Core.Speech.VOFX`.
- `@ 0x00098000` (`19,947,076 B`, version `0x245`): `sounds_common` relational metadata. Stripping the trailing `_NN` variation suffix from `0x5C` wave names (e.g., `move_in_01` → `move_in` = `0xFE77E72A`, `threaten_shut_up_01` → `threaten_shut_up` = `0x37396E02`, `fall_back_01` → `fall_back` = `0x593C4004`) resolves **111 / 506** unique context stems in `audio.rpf @ 0x5A629E000` directly to `audSpeechSound` (`type_id = 0x11`) records in `sounds_common` (`@ 0xA973E0`, `0xA95068`, `0xA975B0`, carrying `min/max` repeat cooldowns `0x1B58..0x2EE0` = `7,000..12,000 ms`).
- `@ 0x01089000` (`3,275,304 B`, `54,540` objects) & `@ 0x011E4000` (`1,318,786 B`): `speech2_common` (`version = 18`, `.dat18`) with hashed name tables.

### 1.5 `PRD0` Localization & `script.rpf` / `story000_script.rpf` Cross-Links

1. **Hash Function Verification (`PRD0`):** Harvesting `11,987` XML tokens from `common.rpf` confirms `PRD0` keys use 32-bit lowercase JOAAT (`atStringHash`):
   - `joaat_lower("WEAPONSPEC_MELEE_SPADE_01A") = 0x44B3E022` → `'Spade'`
   - `joaat_lower("AMMO_SMG") = 0x6C7D23B8` → `'SMG Ammo'`
   - `joaat_lower("WEAPONSPEC_PISTOL_MILITARY_DEFAULT") = 0x362C337E` → `'Girardi ES9'`
   - `joaat_lower("AMMO_LAUNCHED_SPEAR") = 0x785B097B` → `'Speargun Ammo'`
2. **Story Localization Archive Found:** `story000.rpf` carries its own 13 `PRD0` language RPFs (`key = 0x5A5B4C6F`) starting with `american` at **`0x3578A8000`** (`1,227` `PRD0` tables, `253,811` story strings, alongside `data.rpf @ 0x011DE000`'s `1,112` tables / `269,784` unique strings = **`523,573`** combined unique `american` `PRD0` keys).
3. **`script.rpf` & `story000_script.rpf` PSO ↔ `PRD0` Verified Chains:**
   - **`script.rpf` Nested #1 (`1,012` PSOs, root `0xDE396FE2`)**: **`228 / 1,012`** PSOs reference `data.rpf` `PRD0` hashes directly (`3,061` total hits, `513` unique strings), e.g., `PSO @ 0x000D7000` → `0xB42AA560` (`'Neckwear'`), `0x48C6D7C5` (`'Hats'`), `0x28ABCF3B` (`'T-Shirts'`), `0x26DC3B8F` (`'Body Armor'`), `0xB918A251` (`'Parachute'`), `0x2C9FE006` (`'Comet S2'`), `0x25EAE03C` (`'Sticky Bomb'`).
   - **`story000_script.rpf` Nested #2 (`2,309` PSOs, root `0xF4FC446B`)**: references both `data.rpf` and `story000.rpf` `PRD0` entries (e.g., `PSO @ 0x0332C000` & `0x03330000` → `0x015CB8DF` `'Staff Member'`, `PSO @ 0x0318E000` → `0xC4DE2DF5` `'In position and ready!'`).
4. **Open Item — Direct AWC Wave Name → `PRD0` Subtitle Key Mapping:**
   - Testing `696` story `0x5C` wave names (`aft_int_airau_*`, `con_showau_*`) and `576` ambient waves (`move_in_01`, etc.) with 19 string transforms (`exact`, `stem`, `no_au_stem`, `colon`, `_1`/`_0`/`_s`/`_sub`, upper/lower JOAAT, CRC32) yielded **0** direct hits against `523,573` `PRD0` hashes.
   - Cause: In RAGE 9, ambient speech subtitles are stored per-voice (`~1,890` lines/table in `data.rpf @ 0x011F4010`, carrying `~sl:start:dur~` timing tags) keyed with the encrypted voice/bank identifier (stored hashed in `speech2_common.dat18`), while story dialogue `PRD0` keys use Dialogue Star line IDs distinct from the internal `au_aaaa_01` wave suffix. Recovering the voice/dialogue-star string table (outside RPF9 TOC decryption) will close this final hop.

---

## 2. Deep Binary Format of `rage::ptxFxList` (`.ypt`)

Surveyed across **`data.rpf` (`fxlists.rpf @ 0x00B07000`, `144` `.ypt` files)**, **`core_restofworld.rpf` (`core_blood @ 0x01FD1000`)**, and **`story000_restofworld.rpf` (`story000_blood @ 0x043AB000`)**.

### 2.1 `rage::ptxFxList` Root Header (`0x00..0x3F`)

```text
# data.rpf @ 0x00B13000 ("anm_arc_st", decompressed 73,904 B)
0000: 00 00 00 00 00 00 00 00  30 03 01 50 00 00 00 00  pgBase: vtable=0, blockMap=0x50010330
0010: F8 1F 01 50 00 00 00 00  00 00 00 00 00 00 00 00  m_Name=0x50011FF8 ("anm_arc_st")
0020: 80 1C 01 50 00 00 00 00  A0 EF 00 50 00 00 00 00  m_pAssetRefs (+0x20), m_pEffectRuleDict (+0x28)
0030: 60 ED 00 50 00 00 00 00  E0 E5 00 50 00 00 00 00  m_pEmitterRuleDict (+0x30), m_pParticleRuleDict (+0x38)
```

- `+0x20` (`m_pAssetRefs`): points to a header (`+0x08`: `ptr` to 16-byte entries, `+0x10`: `uint16 count, uint16 cap`) storing `(0, 0, uint32 asset_hash, uint32 dict_hash)` pairs (`4,176` entries across `144` `.ypt`s, grouping textures/models by dictionary hash).
- `+0x28`, `+0x30`, `+0x38`: standard 64-bit `pgDictionary<T>` (`+0x20`: `uint32* hashes`, `+0x28`: `u16 count, cap`, `+0x30`: `T** items`).

### 2.2 `rage::ptxEffectRule` (`version = 4.2f`) & `rage::ptxEventEmitter` (`0x88` bytes)

| Offset | Size | Type | Field | Verified Example (`anm_arc_st` @ `0x04A90`) |
| :--- | :---: | :--- | :--- | :--- |
| `+0x10` | 4 | `uint32` | `m_refCount` | `1` |
| `+0x18` | 4 | `float32` | `m_fileVersion` | `4.2` (`0x40866666`) |
| `+0x20` | 8 | `char*` | `m_Name` | `"ent_anm_arc_st_graffiti_super_paint_spray"` |
| `+0x28` | 8 | `ptxFxList*` | `m_pFxList` | `0x50000000` (offset `0`) |
| `+0x38` | 8 | `ptxEvent**` | `m_pEvents` | `0x50009B70` (array of `ptxEventEmitter*`) |
| `+0x40` | 4 | `u16, u16` | `m_numEvents, cap` | `3, 32` |
| `+0x48` | 8 | `ptr` | `m_pEvolutionList` | `0x5000F520` (e.g. `"camSideView"`) |
| `+0x50` | 4 | `int32` | `m_numLoops` | `-1` (infinite) or `0` (play once) |
| `+0x70` | 8 | `f32, f32` | `m_preUpdateTime, Interval` | `0.0, 0.25` |
| `+0x78` | 8 | `f32, f32` | `m_durationMin, Max` | `1.0, 1.0` (`5.0, 7.0` in `core_blood`) |
| `+0x80` | 8 | `f32, f32` | `m_playbackRateMin, Max` | `1.0, 1.0` (`1.0, 1.5` in `core_blood`) |
| `+0x90` | 12 | `vec3` | `m_viewportCullingSphereOffset` | `(0.0, 0.0, 0.5)` |
| `+0xA0` | 4 | `float32` | `m_viewportCullingSphereRadius` | `1.0 m` |
| `+0xA4` | 8 | `f32, f32` | `m_renderDistMin, Max` | `20.0, 40.0 m` |
| `+0xAC` | 8 | `f32, f32` | `m_lodEvoDistMin, Max` | `10.0, 20.0 m` |
| `+0xB8` | 4 | `float32` | `m_maxAngle` | `360.0 deg` |
| `+0xE8` | 8 | `u32, u32` | `m_dataVolumeKFP` hashes | `0xE5480B3B, 0xE5480B3B` |

**`ptxEventEmitter` (`0x88` bytes, e.g. `0x0AB68`, `0x0ABF0`, `0x0AC78`):**
- `+0x08`: `uint32 m_index` (`0, 1, 2, ...`)
- `+0x10..+0x1B`: `float32 m_startRatio, m_endRatio, m_playbackRate` (`0.0, 1.0, 1.0`)
- `+0x30`: `ptr m_pEvolutionList`
- `+0x40`: `char* m_pEmitterRuleName`, `+0x48`: `char* m_pParticleRuleName`
- `+0x50`: `ptxEmitterRule* m_pEmitterRule`, `+0x58`: `ptxParticleRule* m_pParticleRule`

### 2.3 `rage::ptxKeyframeEntry` (`0x20` B) & `rage::ptxKeyframeProp` (`0x40` B)

Every keyframe curve (`ptxKeyframe`) is a 12-byte header (`+0x00`: `ptxKeyframeEntry*`, `+0x08`: `uint16 count, uint16 cap`) embedded inside a `0x40`-byte `ptxKeyframeProp` (with `uint32 m_propertyId, uint32 m_defHash` at `+0x20` from the `ptxKeyframe` header). Each `ptxKeyframeEntry` is **32 bytes (`2 × Vec4V`)**:

```text
# anm_arc_st Beh[6] keyframe @ 0x0E720 (count = 2)
entry[0]: vec0 = [0.0000, 0.0000, 0.0, 0.0]   vec1 = [2.5, 10.0, 0.0, 0.0]
entry[1]: vec0 = [0.7486, 1.3358, 0.0, 0.0]   vec1 = [0.0,  0.0, 0.0, 0.0]
# Check: inv_delta_time = 1.0 / (0.7486 - 0.0) = 1.335827 (exact!)
```

### 2.4 `rage::ptxEmitterRule` (`version = 4.1f`) & `rage::ptxDomain` (`version = 2.1f`)

- `+0x18`: `float32 m_fileVersion = 4.1f`, `+0x1C`: `uint32 m_nameHash`, `+0x20`: `char* m_Name`
- `+0x30`: `ptxDomain* m_pCreationDomain`, `+0x38`: `ptxDomain* m_pTargetDomain`
- `+0x40..+0x2BF`: **10 contiguous `0x40`-byte `ptxKeyframeProp`s** (10/10 exact JOAAT matches!), followed at `+0x2C8` by `atArray<ptxKeyframeProp*>` (`count = 10`):

| Offset (`kf` / `hash`) | Verified Hash | Resolved `ptxKeyframeProp` Name |
| :---: | :---: | :--- |
| `+0x50` / `+0x70` | `0x61C50318` | `ptxEmitterRule:m_spawnRateOverTimeKFP` |
| `+0x90` / `+0xB0` | `0xE00E5025` | `ptxEmitterRule:m_spawnRateOverDistKFP` |
| `+0xD0` / `+0xF0` | `0x9FC4652B` | `ptxEmitterRule:m_particleLifeKFP` |
| `+0x110` / `+0x130` | `0x60855078` | `ptxEmitterRule:m_playbackRateScalarKFP` |
| `+0x150` / `+0x170` | `0xC9FE6ABB` | `ptxEmitterRule:m_speedScalarKFP` |
| `+0x190` / `+0x1B0` | `0x4AF0FFA1` | `ptxEmitterRule:m_sizeScalarKFP` |
| `+0x1D0` / `+0x1F0` | `0xA83B53F0` | `ptxEmitterRule:m_accnScalarKFP` |
| `+0x210` / `+0x230` | `0xDD18B4F2` | `ptxEmitterRule:m_dampeningScalarKFP` |
| `+0x250` / `+0x270` | `0xE511BC23` | `ptxEmitterRule:m_matrixWeightScalarKFP` |
| `+0x290` / `+0x2B0` | `0xD2DF1FA0` | `ptxEmitterRule:m_inheritVelocityKFP` |

**`ptxDomain` (`0x1A0` bytes):** 6 `ptxKeyframeProp`s at `+0x10..+0x18F` (def hashes `0x45E377E9`, `0x5E692D43`, `0x1104051E`, `0x841AB3DA`, `0xB70D8F2C`, `0x68A5C8AC`), followed by `+0x188`: `uint32 m_type` (`0` = Creation, `1` = Target), `+0x18C`: `uint32 m_shape` (`0` = Box, `1` = Sphere, `2` = Cylinder, `4` = Custom/Mesh), `+0x194`: `float32 m_fileVersion = 2.1f`.

### 2.5 `rage::ptxParticleRule`, `ptxBehaviour` (`ptxu_*`), Shader Vars & GPU `keyframeTexture`

- `+0x174`: `uint32 render_flags`, `+0x178`: `char* m_Name`, `+0x180`: `uint32 state_word` (blend/draw/sort flags)
- `+0x188`: `atArray<ptxBehaviour*> m_behaviours` (`+0x190`: `u16 count, cap`) — 24 behavior KFP hashes resolved across 12 `ptxu_*` classes (`ptxu_Velocity`, `ptxu_Size`, `ptxu_Colour`, `ptxu_Acceleration`, `ptxu_Dampening`, `ptxu_Rotation`, `ptxu_AnimateTexture`, `ptxu_ZCull`, `ptxu_Light`, `ptxu_Collision`, `ptxu_Attractor`, `ptxu_FogVolume`).
- `+0x2F0..+0x348`: 64-bit `atHash64` shader/material references.
- `+0x370`: `atArray<ShaderVar>` (`uint32 var_hash, uint32 value_hash` × `count`) — texture & shader parameter bindings (`15,267` non-zero bindings across `144` `.ypt`s).
- `+0x388`: `grcTexture* m_keyframeTexture` — embedded **16×4 GPU-baked keyframe LUT texture** (`format = 0x0A`, physical pointer `0x6000xxxx`).
- `+0x390`: `grcBuffer*` (physical pointer `0x6000xxxx`).

### 2.6 Quantitative Survey Across `data.rpf`, `core_restofworld.rpf`, and `story000_restofworld.rpf`

| Archive | `.ypt` Files | Effects | Events | Emitters | Particles | Behaviours | Active Keyframes (Emt / Dom / Beh) | Shader/Tex Refs (`+0x370`) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `data.rpf` (`fxlists.rpf @ 0x00B07000`) | **144** | **1,704** | **6,893** | **5,400** | **5,089** | **46,591** | **131,264** (`22,258` / `31,515` / `77,491`, max `25` pts) | **15,267** |
| `core_restofworld.rpf` (`core_blood @ 0x01FD1000`) | **1** | **13** | — | **79** | **70** | — | verified via `ptfx-inspect` | verified |
| `story000_restofworld.rpf` (`story000_blood @ 0x043AB000`) | **1** | **7** | — | **47** | **47** | — | verified via `ptfx-scan` | verified |

Domain shape breakdown across all `5,400` emitters (`10,800` domains = `100.0%` coverage) in `data.rpf`:
- **Creation (`type=0`):** Sphere `1,949`, Cylinder `1,945`, Box `1,265`, Custom/Mesh `241` (`5,400` total)
- **Target (`type=1`):** Sphere `2,270`, Cylinder `2,208`, Box `922` (`5,400` total)

---

## 3. CLI Usage (`tools/dialogue_ptfx_inspect.py`)

```powershell
# 1. Cross-link speech AWC (Opus + 0x5C facial + 0xBD markers) with sounds_common, PRD0 & script.rpf
python -B tools/dialogue_ptfx_inspect.py dialogue-link d:\Games\GTA6\audio.rpf --offset 0x5A629E000 --streams 100 --audio-config d:\Games\GTA6\audio.rpf --prd0-rpf d:\Games\GTA6\data.rpf --script-rpf d:\Games\GTA6\script.rpf --script-samples 8

# 2. Inspect a story000 speech AWC (aft_int_airau_*)
python -B tools/dialogue_ptfx_inspect.py dialogue-link d:\Games\GTA6\pack\story000\story000.rpf --offset 0x22CF02000 --streams 10

# 3. Dump full ptxFxList (.ypt) hierarchy + decoded keyframe curves
python -B tools/dialogue_ptfx_inspect.py ptfx-inspect d:\Games\GTA6\data.rpf --offset 0xB13000 --effect graffiti_super_paint_spray --show-keyframes
python -B tools/dialogue_ptfx_inspect.py ptfx-inspect d:\Games\GTA6\pack\core_restofworld\core_restofworld.rpf --offset 0x1FD1000 --effect blood_dismemberment_foot --show-keyframes

# 4. Survey all 144 .ypt files in data.rpf fxlists.rpf (or story000_restofworld.rpf)
python -B tools/dialogue_ptfx_inspect.py ptfx-scan d:\Games\GTA6\data.rpf --offset 0xB07000 --max-mb 8
python -B tools/dialogue_ptfx_inspect.py ptfx-scan d:\Games\GTA6\pack\story000_restofworld\story000_restofworld.rpf --offset 0x43A0000 --max-mb 4
```
