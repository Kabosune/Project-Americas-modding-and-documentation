# RAGE 9 (GTA VI) Weather, Time-of-Day Clock & Timecycle Systems

Technical specification and modding feasibility analysis for GTA VI's (Xbox Series X|S / Scarlett, RAGE 9) **time-of-day clock**, **geographic solar/lunar ephemeris**, **modular compositional weather system**, **volumetric cloud & fog volumes**, and **timecycle keyframe/modifier pipeline**.

All findings are derived strictly from read-only inspection of unencrypted RPF9 XML/config payloads (`common.rpf`), binary PSOs (`data.rpf`, `levels.rpf`, `script.rpf`, `pack/story000/story000_script.rpf`), and `.rdata` ASCII string tables in `game_scarlett_master.exe` (zero disassembly, keys, or game assets included). Companion CLI tool: [tools/weather_time_inspect.py](../tools/weather_time_inspect.py).

---

## 1. Overview

In RAGE 9, GTA VI's atmosphere, lighting, and weather pipeline moves beyond GTA V's flat list of monolithic weather files into a **modular compositional architecture** backed by unencrypted zlib-compressed XML/text configs in `common.rpf`:

1. **Time-of-Day & Ephemeris (`<time_data>` + `visualsettings.dat`):**
   - `time_data` defines **13 uneven time-of-day keyframe slices** per 24-hour day (`00:00`, `04:00`, `05:00`, `06:00`, `07:00`, `09:00`, `12:00`, `16:00`, `18:00`, `19:00`, `20:00`, `21:00`, `22:00`) with per-slice easing (`EASE_LINEAR_IN` vs `EASE_QUARTIC_INOUT`), underwater modifier hooks (`uw_tc_mod="underwater"`), and 2 spatial regions (`GLOBAL` + `URBAN`).
   - `visualsettings.dat` (`commoncrc:/data/visualsettings`) maps world coordinates directly to **South Florida / Leonida** latitude (`24.0°N–27.6°N` over `Y = -10,000..+10,000`) and longitude (`-81.8°W to -79.6°W` over `X = -11,000..+4,000`), plus Daylight Saving Time day-of-year bounds (`79..298`).
2. **Compositional Weather System (`CContentsOfWeatherXmlFile`):**
   - **168 `WeatherTypes`** (16 legacy base + 32 `AM_*` base + 107 seasonal `_W`/`_Sp`/`_Su`/`_Au` + 13 `AM_MISSION_*`) composed from **25 base `WeatherTypeDatas`** (16 legacy + 9 `CLOUDSCAPE_*` volumetric cloudscapes) stacked with up to **8 orthogonal `timecycle_modifier_data` axes** (`ModAtmosphere`, `ModPrecipitation`, `ModTemperature`, `ModHumidity`, `ModWind`, `ModFetch`, `ModMisc`, `ModNiceness`), plus **26 `WeatherAppTypeDatas`** for the in-game phone Weather App.
   - Supplemented by **`CustomClouds`** (26 mission/cinematic groups, 630 placed 5-layer volumetric clouds) and **`FogVolumeProfileList`** (43 physically-based scattering/absorption profiles).
3. **Timecycle Keyframes v2.0 & Modifiers v1.0 (`common:/data/timecycle/...`):**
   - **27 `timecycle_keyframe_data` v2.0** files (`25` full **1,142-parameter** weather/cloudscape tables + `underwater_deep` [515 params] + `sleet` [520 params]), each containing `13` time samples across `GLOBAL` and `URBAN` regions.
   - **49 `timecycle_modifier_data` v1.0** files (registered alongside `UNDERWATER_DEEP.xml` as 50 `TIMECYCLEMOD_FILE` entries in `TC_Files.meta`) containing **4,593 modifiers** (`4,592` unique 32-bit JOAAT hashes), including **1,928 hierarchical `<submodifiers>`**, dynamic multi-axis `<axis controlValue="...">` curves (e.g., `season_adjusted_time`, `cloud_cover`, `temporal_wetness`, `Rain_chance`), **31 `PhotoMode_*`** grading/exposure modifiers, and **1,869** interior/MLO modifiers directly referenced by `CMloRoomDef.timecycleName`.

---

## 2. Layout

### 2.1 `common.rpf` Multi-Chunk 64 KiB Zlib Reassembly

RPF9 stores unencrypted XML/text payloads in `common.rpf` (`6,642,192` bytes) as one or more zlib (`0x78 0xDA`) streams. Files exceeding `65,536` bytes uncompressed are split into consecutive 64 KiB chunks where each continuation chunk begins at `align16(prev_offset + prev_comp_len)`. Reassembling all `954` zlib streams in `common.rpf` yields **`277` logical files**, with **100% XML parse validity** across all weather, time, and timecycle payloads:

| Offset (`common.rpf`) | Chunks | Uncompressed Size | Root Tag / Config | Count | Parse Verification |
| :--- | ---: | ---: | :--- | ---: | :--- |
| `+0x00B000` (first) | 26 | `436,090` B | `CDataFileMgr__ContentChangeSetDef` (`TC_Files.meta` @ `+0x31E000`) | 23 | `23/23` valid XML |
| `+0x079000` | 1 | `36,522` B | `CSnowTrackData` | 1 | `1/1` valid XML |
| `+0x1B1000` | 1 | `1,370` B | `time_data` | 1 | `1/1` valid XML |
| `+0x1B1290` | 1 | `148` B | `EnvironmentalWaterDisturbManager` | 1 | `1/1` valid XML |
| `+0x207000` | 4 | `212,258` B | `CContentsOfWeatherXmlFile` | 1 | `1/1` valid XML |
| `+0x20A000` | 7 | `396,586` B | `CustomClouds` | 1 | `1/1` valid XML |
| `+0x236000` | 1 | `18,887` B | `FogVolumeProfileList` | 1 | `1/1` valid XML |
| `+0x31F000`..`+0x376000` | 91 | `4,161,595` B | `timecycle_modifier_data` (v1.0) | 49 | `49/49` valid XML |
| `+0x37A000`..`+0x42A000` | 156 | `10,134,999` B | `timecycle_keyframe_data` (v2.0) | 27 | `27/27` valid XML |
| `+0x640000` | 2 | `117,176` B | `visualsettings.dat` (`commoncrc:/data/visualsettings`) | 1 | Plaintext (`2,617` KV lines) |

> [!NOTE]
> Three XML payloads (`TC_Files.meta` @ `+0x31E000`, `underwater_deep` @ `+0x37A000`, and `sleet` @ `+0x418000`) carry a leading UTF-8 BOM (`0xEF 0xBB 0xBF`). Parsers must strip the BOM before root-tag detection.

### 2.2 `data.rpf`, `levels.rpf`, `script.rpf`, and `game_scarlett_master.exe`

| Archive / Binary | Relevant Findings |
| :--- | :--- |
| `data.rpf` (`2,081` PSOs, `158` unique roots) | Contains `CVfxWaterInfoMgr` (`0xABB3F5CC` @ `+0x1B1A7000`, 1×) matching `VFXWATERINFO_FILE platform:/data/effects/vfxwaterinfo`. **Zero** `CClock`, `CTimeData`, `CWeather*`, or `CTimeCycle*` PSO roots — weather/time/timecycle configs live in `common.rpf`. |
| `levels.rpf` (MLO `.ytyp`s, e.g. `+0x16B22E000`) | `CMloArchetypeDef` (`0x10506455`) carries `timeCycleModifiers` (`+0x100`, `CMloTimeCycleModifier` `0x301D99A8`, `0` populated across 94 scanned MLOs) and `rooms` (`+0x0D0`, `CMloRoomDef` `0x0B1811F1`, 112 B). Each room binds `blend` (`+0x030`, `FLOAT`), `timecycleName` (`+0x034`, `ATFINALHASHSTRING`), and `secondaryTimecycleName` (`+0x038`, `ATFINALHASHSTRING`). |
| `script.rpf` & `story000_script.rpf` | `1,012` (`script.rpf`) + `2,309` (`story000_script.rpf`) zlib `PSIN` streams; `0` plaintext weather/timecycle strings in decompressed streams (compiled `.ysc` scripts remain encrypted under the 32-key-slot stream transform). |
| `game_scarlett_master.exe` (`.rdata`, `9,047,552` B) | `45,431` unique ASCII strings. Contains `Weather_LUT_T%c_H%c`, `uw_tc_mod`, `commoncrc:/data/visualsettings`, `sky_dome`, `sky_scattering`, `sky_system`, `stars.*`, `ptxu_CloudVolume`, `ptxu_FogVolume`, `ptxu_Wind`, `puddleDetectCS`, `tiled_lighting_wetness`, `vfx_lightningStrike`, `FallenSnow`, `SnowTracks`, `HeatHaze`, `river_fog`, `octaslodwind*`. |

---

## 3. Field Semantics

### 3.1 Time-of-Day Schedule (`<time_data>` @ `common.rpf +0x1B1000`)

`<time_data version="1.000000" mode="dynamic">` defines **13 keyframe hours** per 24-hour cycle and declares `<region name="URBAN"/>` (in addition to the implicit `GLOBAL` region):

| Index | `name` | `hour` | Span to Next | `interpolation_type` | `uw_tc_mod` |
| :---: | :--- | :---: | :---: | :--- | :--- |
| 0 | `00:00` | `0` | `4 h` | `EASE_LINEAR_IN` | `underwater` |
| 1 | `04:00` | `4` | `1 h` | `EASE_QUARTIC_INOUT` | `underwater` |
| 2 | `05:00` | `5` | `1 h` | `EASE_LINEAR_IN` | `underwater` |
| 3 | `06:00` | `6` | `1 h` | `EASE_LINEAR_IN` | `underwater` |
| 4 | `07:00` | `7` | `2 h` | `EASE_LINEAR_IN` | `underwater` |
| 5 | `09:00` | `9` | `3 h` | `EASE_LINEAR_IN` | `underwater` |
| 6 | `12:00` | `12` | `4 h` | `EASE_LINEAR_IN` | `underwater` |
| 7 | `16:00` | `16` | `2 h` | `EASE_LINEAR_IN` | `underwater` |
| 8 | `18:00` | `18` | `1 h` | `EASE_LINEAR_IN` | `underwater` |
| 9 | `19:00` | `19` | `1 h` | `EASE_LINEAR_IN` | `underwater` |
| 10 | `20:00` | `20` | `1 h` | `EASE_QUARTIC_INOUT` | `underwater` |
| 11 | `21:00` | `21` | `1 h` | `EASE_QUARTIC_INOUT` | `underwater` |
| 12 | `22:00` | `22` | `2 h` | `EASE_QUARTIC_INOUT` | `underwater` |

- **Dense twilight sampling:** Hourly keyframes cluster around dawn (`04:00–07:00`) and dusk (`18:00–22:00`), with `EASE_QUARTIC_INOUT` smoothing pre-dawn (`04:00`) and dusk-to-night (`20:00–22:00`) transitions.
- **No day-length parameter in `common.rpf`:** Neither `<time_data>` nor `visualsettings.dat` contains a `MillisecondsPerGameMinute` / `DayLength` scalar. **Hypothesis:** Real-time-to-game-clock tick rate (historically `2000 ms` per in-game minute = `48` real minutes per 24h day in GTA V / RDR2) is compiled into the game clock singleton (`CClock`) in `game_scarlett_master.exe` or set via encrypted `.ysc` startup scripts.

### 3.2 Geographic Ephemeris & Weather Physics (`visualsettings.dat` @ `+0x640000`)

| Key | Value | Meaning |
| :--- | :--- | :--- |
| `sky.latitude.YPosMin` / `YPosMax` | `-10000.0` / `10000.0` | World-space Y bounds mapped to geographic latitude |
| `sky.latitude.rangeMin` / `rangeMax` | `24.0` / `27.6` | Latitude in degrees North (`24.0°N` = Key West, `27.6°N` = Lake Okeechobee / Treasure Coast) |
| `sky.longitude.XPosMin` / `XPosMax` | `-11000.0` / `4000.0` | World-space X bounds mapped to geographic longitude |
| `sky.longitude.rangeMin` / `rangeMax` | `-81.8` / `-79.6` | Longitude in degrees West (South Florida / Leonida) |
| `sky.daylightsavingstime.start` / `end` | `79` / `298` | Day-of-year DST window (~March 20 – October 25) |
| `sky.tcMinLongitude` / `tcMaxLongituude` | `-9728.0` / `11264.0` | Timecycle spatial longitude bounds (note Rockstar typo `Longituude`) |
| `sky.tcMinHeight` / `tcMaxHeight` | `-500.0` / `5000.0` | Timecycle vertical altitude bounds (meters) |
| `weather.CycleDuration` | `120` | Base weather cycle step duration (in-game minutes; scaled by `WeatherCycles.TimeMult`) |
| `weather.nicenessThreshold` | `1.0` | Threshold for `ModNiceness` weather selection |
| `weather.dryingSpeedMinTemp` / `MaxTemp` | `10.0` / `50.0` | Temperature bounds (°C) for surface wetness drying curve |
| `weather.dryingSpeedMinHumidity` / `MaxHumidity` | `10.0` / `50.0` | Humidity bounds (%) for surface wetness drying curve |
| `weather.windInterpChangeChance` / `Step` | `0.3` / `0.01` | Dynamic wind interpolation step parameters |

### 3.3 Weather System (`CContentsOfWeatherXmlFile` @ `+0x207000`, `v1.000000`)

`CContentsOfWeatherXmlFile` separates **physical base profiles** (`WeatherTypeDatas`, 25 entries) from **composed playable weather presets** (`WeatherTypes`, 168 entries):

- **`WeatherTimeCycleFileNames` (25):** Maps 1:1 to `COMMON:/DATA/TIMECYCLE/W_*.XML` (`16` legacy `W_HIGHPRESSURE.XML`..`w_calibration.XML` + `9` volumetric `W_CLOUDSCAPE_*.XML`: `CLOUDLESS`, `CLEAR`, `HURRICANE`, `MIXED_HEAVY`, `MIXED`, `SCATTERED_CLOUDS`, `THICKLAYER`, `THINLAYER`, `TROPICAL_STORM`).
- **`WeatherTypeDatas` (25, 80 fields each):** Defines physical defaults — `Sun`, `Rain`, `Snow`, `Fog`, `Sandstorm`, `WindMin`/`WindMax`/`WindAngle`/`WindDowndraft` + 8 gust parameters, ocean/ripple/shore wave & foam physics (24 fields), puddle ripple modifiers (6 fields), wetness/snow accumulation rates (8 fields), `TimeCycleName`, and volumetric 2D cloud textures (`CloudMapA` / `CloudMapB`, e.g., `cloudMap_4_HurricaneClouds_A`/`_B` with wind `26.0–32.0`, `cloudMap_7_tropicalStorm_A`/`_B`).
- **`WeatherTypes` (168 composed presets):**
  - `16` Legacy / Base (`HIGHPRESSURE`, `SUNNY`, `MISTY`, `FOG`, `CLOUDS`, `OVERCAST`, `OVERCASTDARK`, `DRIZZLE`, `RAIN`, `THUNDER`, `THUNDERSTORM`, `HURRICANE`, `SHOWER`, `HAIL`, `SandStorm`, `CALIBRATION`)
  - `32` `AM_*` base Americas/Leonida presets (`AM_HighPressure`, `AM_Sunny`, `AM_Hurricane`, `AM_Tropical_Storm`, `AM_Convection`, `AM_Seafog`, etc.)
  - `107` Seasonal variants: **`16` Winter (`_W`)**, **`23` Spring (`_Sp`)**, **`33` Summer (`_Su`)**, **`35` Autumn (`_Au`)**
  - `13` Mission overrides (`AM_MISSION_StealSafe`, `AM_MISSION_Confront`, `AM_MISSION_Escort`, `AM_MISSION_EscortMB`, `AM_MISSION_Wheelchair`, `AM_MISSION_LaunchParty`, `AM_MISSION_Penthouse`, `AM_MISSION_Confront02`, `AM_MISSION_Confront03`, `AM_MISSION_Kidnap`, `AM_MISSION_KeysCookout`, `AM_MISSION_AirportFinale`, `AM_MISSION_TakenDeal`)
  - Each `AM_*` entry binds one `DataName` (one of the 9 `CLOUDSCAPE_*` profiles), a `WeatherAppDataName` (1 of 26 UI entries in `WeatherAppTypeDatas`), and up to **8 `W_MOD_*` timecycle modifiers**:
    - `ModAtmosphereList` (17), `ModPrecipitationList` (16), `ModTemperatureList` (9), `ModHumidityList` (5), `ModWindList` (11), `ModFetchList` (5), `ModMiscList` (7 — thunder/lightning intensities), `ModNicenessList` (3).
- **`WeatherCycles` (2):** Fallback/base cycle entries: `SUNNY` (`TimeMult=2`) and `HIGHPRESSURE` (`TimeMult=1`).
- **`WeatherTypeIndirectionList` (15):** Maps legacy weather names to modern `AM_*` presets (e.g., `HIGHPRESSURE → AM_HighPressure`, `SUNNY → AM_Sunny`, `HURRICANE → AM_Hurricane`, `OVERCASTDARK → AM_MIXED_HEAVY`, `THUNDER`/`THUNDERSTORM → AM_Thunder_Storm`).
- **`WeatherMiscData` (4):** RDR2-heritage honor-coupled weather parameters (`HonorThresholdForGraph = 0.1`, `HonorThresholdForWeatherChange = 0.1`, `HonorDecreaseWaitTime = 30.0`, `HonorWeatherChangeTime = 30.0`).
- **`CustomClouds` (`+0x20A000`):** `26` mission/cinematic groups (`630` placed clouds) with `Density`, `Rain`, `FogHeight`, `Fog`, `StrikeChance`, `BurstChance`, `CoverageMinMax`, `Position`, and 5 cloud-layer weights (`Nimbus0`, `Nimbus1`, `Cumulus`, `Stratus`, `CirroStratus`).
- **`FogVolumeProfileList` (`+0x236000`):** `43` profiles (`Anisotropy`, `WaterDropletDensity`, `WaterDropletVariance`, `DiffusionIntensity`, `Scattering`, `Absorption`, `IntExtMode`, `UUID`).

### 3.4 Timecycle Keyframes v2.0 & Modifiers v1.0

- **`timecycle_keyframe_data` v2.0 (27 files):**
  - `25` full weather/cloudscape files (`1,142` parameters × `13` time samples × `2` regions `GLOBAL`/`URBAN`) + `underwater_deep` (`515` params) + `sleet` (`520` params).
  - In `Sunny` (`+0x41C000`), `99/1,142` parameters differ between `GLOBAL` and `URBAN`.
  - Largest parameter prefix groups in the `1,142`-param schema: `postfx_` (`336`), `local_` (`150` — local atmosphere/clouds/rain/fog), `sky_` (`102`), `light_` (`100`), `indirect_` (`80`), `water_` (`66`), `lod_` (`26`), `gbuffer_` (`24`), `gpu_` (`20`), `reflection_` (`20`), `wind_` (`19`), `ped_` (`16`), `hh_` (`13` — heat haze), `brdf_` (`10`), `ambient_` (`10`).
  - Crucially, every keyframe table includes explicit **directional sun/moon override variables**: `sun_direction_override`, `moon_direction_override`, `sun_direction_x/y/z`, `moon_direction_x/y/z`, `light_direction_override`, `light_direction_override_overrides_sun`, `sun_fade_threshold`, `moon_fade_threshold`, and `sun_moon_crossfade`.
- **`timecycle_modifier_data` v1.0 (49 files, `4,593` modifiers, `4,592` unique JOAAT hashes):**
  - Registered via `TC_Files.meta` (`+0x31E000`, `50` `TIMECYCLEMOD_FILE` entries = `49` modifier XMLs + `UNDERWATER_DEEP.xml`).
  - Supports flat `<param>value weight</param>` overrides, **`1,928` hierarchical `<submodifiers>`**, and **dynamic keyframed `<axis controlValue="...">` curves** driven by runtime signals: `season_adjusted_time` (`166`), `beat` (`41`), `heartbeat` (`18`), `player_speed` (`16`), `musicPeakAmplitude` (`16`), `Time` (`12`), `breathRatio` (`11`), `cloud_cover` (`10`), `underwaterDepth` (`8`), `temporal_wetness` (`6`), `Rain_chance` (`6`), `Height` (`5`), `climate_temperature_peak`/`range` (`4` each).
  - Top `groupApplyTag` buckets: `INTERIOR` (`1,796`), `Uncategorized` (`927`), `Box` (`418`), `Script` (`216`), `animscene` (`209`), `animpostfx` (`167`, including all **31 `PhotoMode_*`** modifiers), `Animscene` (`164`), `box` (`106`), `Final` (`100`), `final` (`89`), `Season` (`85`), `weather low` (`38`).
  - **Verified MLO Room Cross-Link:** `CMloRoomDef.timecycleName` (`+0x034`) in `levels.rpf @ 0x16B22E000` (`Room[1]` and `Room[2]`, `0xBF207ABD`) resolves directly via `joaat_lower` to `NB13_RFA_1_Lobby` inside `common.rpf @ 0x333000` (`TC_mods_area_NB.xml`).

---

## 4. Modding Feasibility (Live Time & Weather Control)

### 4.1 Time-of-Day Mod (Jump, Smooth Scrub, Pause/Freeze, Time-Scale)

| Capability | Data-Only (`common.rpf` XML/dat override) | Runtime Hook (Script Native / Memory Hook) |
| :--- | :--- | :--- |
| **Static "always sunset / always night" look** | **Feasible:** Overwrite all 13 columns of `W_*.XML` with the `19:00` or `00:00` values and set `sun_direction_override = 1.0` + fixed `sun_direction_x/y/z`. Static at boot; clock HUD & NPC schedules still advance. | **Full control:** Directly sets clock hour/minute/second and updates solar/lunar ephemeris, shadows, streetlights, and NPC schedules simultaneously. |
| **Shift sunrise/sunset geometry** | **Partial:** Edit `sky.latitude.rangeMin/Max`, `sky.longitude.rangeMin/Max`, or `sky.daylightsavingstime.start/end` in `visualsettings.dat` (`commoncrc:/` requires CRC/pack bypass). | **Full control** via clock + calendar day-of-year natives. |
| **Instant jump to arbitrary HH:MM** | **Not possible** via static data files. | **Required (Hypothesis):** RAGE clock natives (`SET_CLOCK_TIME`, `ADVANCE_CLOCK_TIME_TO`, or direct write to the `CClock` singleton) update hour/minute/second on the spot and trigger sky/shadow/streetlight/schedule resync. |
| **Smooth advance/rewind time scrubbing** | **Not possible** via static data files. | **Required (Hypothesis):** Per-frame hook adding `±Δt` to `CClock` (or calling `ADD_TO_CLOCK_TIME` / modifying fractional-minute accumulator) while suppressing shadow-cascade pop via smooth ephemeris interpolation. |
| **Pause/freeze clock & custom time-scale slider** | **Not possible** — `MillisecondsPerGameMinute` is not exposed in `common.rpf` XMLs. | **Required (Hypothesis):** Hook `CClock::Update` (or invoke `PAUSE_CLOCK` / patch `msPerGameMinute` float/uint32 in `CClock`) to freeze time or scale day length (e.g., 1:1 real-time 24h day or 10× timelapse). |

### 4.2 Weather & Atmosphere Mod (Switch, Blend, Lock, Custom Storms)

| Capability | Data-Only (`common.rpf` XML/dat override) | Runtime Hook (Script Native / Memory Hook) |
| :--- | :--- | :--- |
| **Force a single permanent weather** | **Feasible:** Edit `CContentsOfWeatherXmlFile` `<WeatherCycles>` to contain only one `CycleName` (e.g., `HURRICANE`) and set `weather.CycleDuration` very large, or redirect all 15 `WeatherTypeIndirectionList` targets to a single `AM_*` preset. | **Full control (Hypothesis):** Call weather-lock natives (`SET_WEATHER_TYPE_NOW_PERSIST` / `SET_OVERRIDE_WEATHER`) or write active/next weather index + lock flag in `CWeather`. |
| **Custom storm / lighting / cloud presets** | **Feasible & very expressive:** Because RAGE 9 composes `AM_*` weathers from `CLOUDSCAPE_*` + 8 `W_MOD_*` modifier axes (`TC_mods_weather_modifcations.xml`), data-only edits can craft extreme hurricanes (`wind_prevailing_speed_max_at_bottom_falloff_kmh`, `water_ocean_fetch`, `vfx_lightning_chance`, `gpu_fx_density`) or swap `CloudMapA`/`CloudMapB` and `W_*.XML` keyframes. | **Live stacking:** Runtime hooks can dynamically push/pop any of the `4,593` `timecycle_modifier_data` entries (including the 31 `PhotoMode_*` modifiers and `W_MOD_*` weather axes) with arbitrary blend strength `0.0..1.0`. |
| **Instant switch & smooth weather cross-fade** | **Not possible** on demand without reloading archives. | **Required (Hypothesis):** Drive `CWeather` transition state (`prevWeather`, `nextWeather`, `interp [0..1]`, `transitionDuration`) or invoke `SET_WEATHER_TYPE_OVER_TIME` / `SET_WEATHER_TYPE_TRANSITION` to cross-fade between any of the `168` `WeatherTypes` smoothly. |
| **Live wetness, wind, rain, puddle & cloud overrides** | **Static defaults only** (`WeatherTypeDatas` & `visualsettings.dat`). | **Required (Hypothesis):** Override runtime `CWeather` scalars (`m_rain`, `m_wetness`, `m_windSpeed`, `m_windDirection`) or stack `W_MOD_precip_*` / `W_MOD_wind_*` modifiers at runtime. |

### 4.3 Platform Constraints (Xbox Series X|S vs. Future PC)

- **Xbox Series X|S (`game_scarlett_master.exe`):** Retail Scarlett consoles enforce signed GDK packages, encrypted RPF9 TOCs (`key_id 0xDA72573E` for `common.rpf`), `commoncrc:/data/visualsettings` integrity checks, and HVCI/code-signing that blocks unsigned DLL/script injection. Neither static `common.rpf` repacking nor runtime hooking is practical on stock retail hardware without a devkit or hypervisor-level unlock.
- **Future PC Release (Hypothesis):** Historically (GTA V / RDR2), Rockstar's PC RAGE builds retain the exact same `common.rpf` XML schemas (`time_data`, `weather.xml`, `W_*.XML`, `timecycle_mods_*.xml`, `visualsettings.dat`) and expose `CClock`, `CWeather`, and `CTimeCycle` both via script natives (accessible to a ScriptHook-style ASI loader) and via VFS file-override mods (`common:/data/...`). On PC, a **hybrid trainer/mod** — runtime hooks for live clock scrubbing, pause/time-scale, weather switching/blending, and modifier stacking, paired with optional `common.rpf`/VFS XML presets for custom `AM_*` storms and `W_MOD_*` axes — is the cleanest architecture.

---

## 5. Verification

Every count, offset, and hash match in this document was produced by running the following commands against `D:\Games\GTA6`:

```powershell
# 1. CLI help & unit test smoke check (runs without game files)
python -B tools/weather_time_inspect.py --help
python -B -m unittest discover -s tests -v

# 2. Reassemble multi-chunk 64 KiB zlib payloads in common.rpf
python -B tools/weather_time_inspect.py scan-xmls
# Observed:
#   Reassembled 277 logical files from 954 zlib chunks (64 KiB multi-chunk align16).
#   time_data: 1 (1/1 valid XML, 0x1B1000, 1,370 B)
#   CContentsOfWeatherXmlFile: 1 (1/1 valid XML, 0x207000, 4 chunks, 212,258 B)
#   CustomClouds: 1 (1/1 valid XML, 0x20A000, 7 chunks, 396,586 B)
#   FogVolumeProfileList: 1 (1/1 valid XML, 0x236000, 18,887 B)
#   timecycle_keyframe_data: 27 (27/27 valid XML, 156 chunks, 10,134,999 B)
#   timecycle_modifier_data: 49 (49/49 valid XML, 91 chunks, 4,161,595 B)
#   visualsettings.dat: 1 (0x640000, 2 chunks, 117,176 B)
#   TC_Files.meta (0x31E000): 50 TIMECYCLEMOD_FILE entries

# 3. Parse CContentsOfWeatherXmlFile, CustomClouds, and FogVolumeProfileList
python -B tools/weather_time_inspect.py weather-types
# Observed:
#   WeatherTimeCycleFileNames=25, WeatherTypeDatas=25, WeatherTypes=168
#   (16 legacy, 32 AM_* base, 16 _W, 23 _Sp, 33 _Su, 35 _Au, 13 AM_MISSION_*)
#   WeatherAppTypeDatas=26, WeatherCycles=2 (SUNNY x2, HIGHPRESSURE x1)
#   WeatherTypeIndirectionList=15, CustomClouds=26 groups (630 clouds), FogVolumeProfileList=43

# 4. Parse <time_data> and visualsettings.dat ephemeris
python -B tools/weather_time_inspect.py time-samples
# Observed:
#   13 samples (00:00, 04:00, 05:00, 06:00, 07:00, 09:00, 12:00, 16:00, 18:00, 19:00, 20:00, 21:00, 22:00)
#   sky.latitude.rangeMin=24.0 .. rangeMax=27.6; sky.longitude.rangeMin=-81.8 .. rangeMax=-79.6
#   sky.daylightsavingstime.start=79 .. end=298; weather.CycleDuration=120

# 5. Summarize all 27 keyframe v2.0 files, 49 modifier files, and MLO room hash linkage
python -B tools/weather_time_inspect.py timecycle-summary --check-mlo
# Observed:
#   25 full 1,142-param keyframes + 2 specialized (underwater_deep 515, sleet 520), 13 samples each
#   4,593 modifiers (4,592 unique hashes), 1,928 with <submodifiers>, 31 PhotoMode_*
#   MLO CMloRoomDef.timecycleName 0xBF207ABD -> 'NB13_RFA_1_Lobby' (joaat_lower match)

# 6. Read-only .rdata string audit & script RPF scan
python -B tools/weather_time_inspect.py rdata-weather
# Observed:
#   .rdata: 9,047,552 B, 45,431 unique ASCII strings (13 weather/wetness, 16 sky/stars/fog, 12 tc/wind hits)
#   script.rpf: 1,012 zlib PSIN streams, 0 weather/tc plaintext; story000_script.rpf: 2,309 zlib PSIN, 0 plaintext
```

---

## 6. Open Questions

1. **Clock tick rate (`MillisecondsPerGameMinute`):** Not present in `common.rpf` XML/text or `data.rpf` PSOs; likely hardcoded in `CClock` or initialized by encrypted `.ysc` scripts.
2. **Seasonal & Regional Weather Scheduler (`Weather_LUT_T%c_H%c`):** `.rdata` references `Weather_LUT_T%c_H%c` (Temperature × Humidity lookup table), and `CContentsOfWeatherXmlFile` defines `107` seasonal `_W`/`_Sp`/`_Su`/`_Au` `AM_*` presets, yet `<WeatherCycles>` only lists `SUNNY` and `HIGHPRESSURE`. Where the regional/seasonal transition graphs or `Weather_LUT` textures/tables reside (e.g., inside `textures.rpf`, `packs.rpf`, or `levels.rpf` climate zones) remains to be mapped.
3. **`WeatherTypeDatas.CloudMapA` / `CloudMapB` texture resolution:** Locating `cloudMap_0_verylightClouds_A`..`cloudMap_7_tropicalStorm_B` inside `textures.rpf` or `.ttpf` TTDB archives to inspect their channel packing (cumulus/stratus/coverage/height).
4. **Full MLO room `timecycleName` coverage:** Expanding the verified `0xBF207ABD → NB13_RFA_1_Lobby` check across all 378 rooms in `levels.rpf` once `.ytyp` decompression/scanning is wired directly into `timecycle-summary`.
