# RAGE 9 Camera System & Modding Feasibility (Noclip / Free-Cam & FPV)

> **Tool:** [`tools/camera_inspect.py`](../tools/camera_inspect.py) (`scan-psos`, `inspect-pso`, `rdata-cams`, `fpv-audit`, `dump-params`)
> **Scope:** Read-only analysis of camera metadata PSOs (`data.rpf`), VFS mount & visual/motion-blur configs (`common.rpf`), `.rdata` strings (`game_scarlett_master.exe`, zero disassembly), and first-person animation tracks (`anim.rpf`).

---

## 1. Overview

GTA VI's RAGE 9 camera stack is a **data-driven, polymorphic PSO architecture** mounted by `common:/data/camera.meta` (`common.rpf @ 0x00067540`, `994 B`), which loads four nested RPF9 camera banks plus two single-instance manager/condition configs:

- `platform:/data/camera/cam_core.rpf` (`Locked`)
- `platform:/data/camera/cam_generic.rpf` (`Locked`)
- `platform:/data/camera/cam_locations.rpf` (`Locked`)
- `platform:/data/camera/cam_freeroam.rpf` (`Locked`)
- `platform:/data/camera/cam_data_manager` (`CAMERA_DATA_MANAGER_FILE`)
- `platform:/data/camera/cam_referenced_conditions` (`CAMERA_REFERENCED_CONDITIONS_FILE`)

Inside `data.rpf`, four contiguous nested RPF9 containers (`0x00632000`..`0x0094A000`) hold **360 camera PSOs**: **205** metadata PSOs sharing a `32 B` polymorphic container root (`0x71D3ED59`, spanning **1,039** distinct `LSCH` structs, **3,101** member hashes, **140** `LENM` enums, and **25** plaintext tuning/feature strings) plus **155** location/trigger PSOs (`0x70A72D3C` at `0x00891000`, sharing `9/20` structs and `6/10` enums with `0x71D3ED59`).

Key findings for **Noclip / Free-Cam** and **FPV** modding:

1. **Native Free-Cam & Debug Director metadata already ship in `data.rpf`:** `camDebugDirectorMetadata` (`DEBUG_DIRECTOR`, `0x0065F000`) directly references `camFreeCameraMetadata` (`DEFAULT_FREE_CAMERA`, `0x0063F000`) via `FreeCameraRef = 0x3FCFD27A`, alongside `camMarketingDirectorMetadata`, `camReplayDirectorMetadata`, `camScriptedFlyCameraMetadata`, and a full **Photo Mode** director enum (`PhotoMode` in 15 PSOs, `sc_PhotoModeShowExtraOptions`, and 31 `PhotoMode_*` timecycle modifiers in `common.rpf`).
2. **Native First-Person View (FPV) is deeply wired into shipped assets:** `data.rpf` defines `FirstPerson` in view-mode enum `0x4BFBE561` (`0x006C6000`) and plaintext flag `cam_EnableFPVehicleEnterWithStates`; `common.rpf` ships a dedicated 10-line `motionblur.fpv.*` / `defaultmotionblur.fpv.*` block (`defaultmotionblur.fpv.enabled 1`, `strength 0.2`) and XML flags (`FIRST_PERSON_VIEW`, `UseFirstPersonCameraMatrix`, `FirstPersonDirectionDot = 0.900000`); and a `16 MB` (`8 × 2 MB`) sample of `anim.rpf` shows **293 / 661 (44.3%)** `crAnimation`s carry `FirstPersonCameraWeight` (`0x60D0644C`) paired 1:1 with companion tracks `0x103CA38A` (`Quat`) and `0x7E58C0A0` (`Vec3`), plus `defaultfirstperson` / `defaultshouldersoftfirstperson` joint limits.
3. **Executable `.rdata` is heavily stripped:** `game_scarlett_master.exe` is a Master retail build, leaving only **11** camera/focus strings out of `45,426` unique `.rdata` ASCII strings (e.g., `CameraSetting`, `Camera_Move`, `EntityInteractionCamera`, `PrevCamMode`, `CamFlg`, `core_cameras_cinematic`, `focusPed`, and world-limit check `"The active camera is positioned outside the (expanded) world limits (%f, %f, %f)"`). Neither `script.rpf` (`1,012` PSOs) nor `story000_script.rpf` (`2,309` PSOs) contains camera plaintext strings. **Hypothesis:** the game code is compiled without RTTI (`-fno-rtti`); the flag itself is not recorded in the image. The evidence is **209** MSVC `TypeDescriptor` names in the exe with **0** in a `rage` namespace (see [executable_scarlett.md](executable_scarlett.md) §4 and §6.4).

---

## 2. Layout

### 2.1 Nested Camera RPF9 Containers (`data.rpf`)

| Nested RPF9 Offset | Header `entry_count` | `key_id` | Root Hash | PSOs | Notable Contents |
| :--- | ---: | :--- | :--- | ---: | :--- |
| `0x00632000` | 17 | `0xDA72573E` | `0x71D3ED59` | 17 | Core camera bank: directors (`0x0065F000`), free/scripted cameras (`0x0063F000`), largest core PSO (`0x00633000`, `168,076 B`) |
| `0x0067A000` | 7 | `0xDA72573E` | `0x71D3ED59` | 7 | FollowPed / FollowVehicle bank (`enum 0xC0D8E626`, `enum 0x7AB6171F`) |
| `0x00690000` | 181 | `0xDA72573E` | `0x71D3ED59` | 181 | Context/freeroam camera banks (`0x006C6000` `FirstPerson`, 15 `PhotoMode` PSOs) |
| `0x00891000` | 155 | `0xDA72573E` | `0x70A72D3C` | 155 | Location/trigger camera bank (`9/20` structs & `6/10` enums shared with `0x71D3ED59`: `BoundingBox`, `Location`, `BlendInDuration`, `InterpolationType`, `PrimaryEntityOverride`, `CAICondition*`) |
| **Total** | **360** | — | — | **360** | Matches the **4** `cam_*.rpf` archives mounted by `common:/data/camera.meta` (adjacent `0x0094A000` has `0` struct overlap and holds weapon data) |

### 2.2 Container Root Struct `0x71D3ED59` (`32 B`)

| Offset | Size | Member Hash | Resolved Name | PSO Type | Notes |
| :--- | ---: | :--- | :--- | :--- | :--- |
| `+0x000` | 8 | `0x00000100` | *(anonymous)* | `POINTER64` | Base/polymorphic header pointer |
| `+0x008` | 4 | `0x639FAA0D` | *(unresolved)* | `ATFINALHASHSTRING` | Bank/owner tag (same hash appears at `+0x010` in every `cam*Metadata` struct, e.g., `Debug` = `0x0ADDD94C` in `camFreeCameraMetadata`) |
| `+0x010` | 16 | `0xF44C8C7F` | `MetadataList` | `ARRAY_ATARRAY` | Polymorphic array of `POINTER64` entries pointing to `cam*Metadata` instances |

### 2.3 `camFreeCameraMetadata` (`0x21F13603`, `128 B`, `data.rpf @ 0x0063F000`)

Single instance: `Name = DEFAULT_FREE_CAMERA (0x3FCFD27A)`. **11 / 13** float fields are resolved by exact literal JOAAT hash:

| Offset | Size | Member Hash | Resolved Name | PSO Type | Observed Value |
| :--- | ---: | :--- | :--- | :--- | :--- |
| `+0x008` | 4 | `0xACEC22BE` | `Name` | `ATFINALHASHSTRING` | `DEFAULT_FREE_CAMERA` (`0x3FCFD27A`) |
| `+0x00C` | 4 | `0x4F62AFBC` | *(base ref)* | `ATFINALHASHSTRING` | `0xE21062AC` |
| `+0x010` | 4 | `0x639FAA0D` | *(owner/tag)* | `ATFINALHASHSTRING` | `Debug` (`0x0ADDD94C`) |
| `+0x018` | 4 | `0x5A1A83AB` | `ShakeRef` | `ATFINALHASHSTRING` | `0x00000000` |
| `+0x01C` | 4 | `0xB57D7888` | `DofSettings` | `ATFINALHASHSTRING` | `0x4959CC61` |
| `+0x020` | 4 | `0x150C7E8B` | *(ref)* | `ATFINALHASHSTRING` | `0x280842C6` |
| `+0x024` | 4 | `0xB726E05E` | *(ref)* | `ATFINALHASHSTRING` | `0xFE481757` |
| `+0x028` | 4 | `0x8EBE843F` | *(ref)* | `ATFINALHASHSTRING` | `0x00000000` |
| `+0x02C` | 1 | `0x753786DB` | *(bool flag)* | `BOOL` | `false` |
| `+0x030` | 48 | `0xF29C03A4` | *(transform)* | `MAT34V` | zeroed default matrix |
| `+0x040` | 4 | `0x01F3A2C8` | `ForwardAcceleration` | `FLOAT` | `35.0` |
| `+0x044` | 4 | `0x514A6C2F` | `StrafeAcceleration` | `FLOAT` | `75.0` |
| `+0x048` | 4 | `0x13FF6921` | `VerticalAcceleration` | `FLOAT` | `75.0` |
| `+0x04C` | 4 | `0x19ABF108` | `MaxTranslationSpeed` | `FLOAT` | `600.0` |
| `+0x050` | 4 | `0x19730845` | `HeadingAcceleration` | `FLOAT` | `10000.0` |
| `+0x054` | 4 | `0xF65FC808` | `PitchAcceleration` | `FLOAT` | `10000.0` |
| `+0x058` | 4 | `0x2FCF0F56` | `RollAcceleration` | `FLOAT` | `230.0` |
| `+0x05C` | 4 | `0x3B1D1624` | `MaxRotationSpeed` | `FLOAT` | `157.6` |
| `+0x060` | 4 | `0x43D07FEB` | `FovAcceleration` | `FLOAT` | `10.0` |
| `+0x064` | 4 | `0x87AFAFDB` | `MaxFovSpeed` | `FLOAT` | `20.0` |
| `+0x068` | 4 | `0xFDFC7009` | `MaxPitch` | `FLOAT` | `89.5` |
| `+0x06C` | 4 | `0x5246DCF8` | *(float)* | `FLOAT` | `0.1` |
| `+0x070` | 4 | `0xC508AEF8` | *(float)* | `FLOAT` | `0.3` |

### 2.4 `camDebugDirectorMetadata` (`0xD09D35BA`, `56 B`, `data.rpf @ 0x0065F000`)

Single instance: `Name = DEBUG_DIRECTOR (0x736701D3)`.

| Offset | Size | Member Hash | Resolved Name | PSO Type | Observed Value |
| :--- | ---: | :--- | :--- | :--- | :--- |
| `+0x008` | 4 | `0xACEC22BE` | `Name` | `ATFINALHASHSTRING` | `DEBUG_DIRECTOR` (`0x736701D3`) |
| `+0x00C` | 4 | `0x4F62AFBC` | *(base ref)* | `ATFINALHASHSTRING` | `0x79FA0EEB` |
| `+0x010` | 4 | `0x639FAA0D` | *(owner/tag)* | `ATFINALHASHSTRING` | `0x00000000` |
| `+0x018` | 1 | `0x753786DB` | *(bool flag)* | `BOOL` | `false` |
| `+0x01C` | 4 | `0xF03BEB52` | *(float)* | `FLOAT` | `0.25` |
| `+0x020` | 4 | `0xF8237669` | *(float)* | `FLOAT` | `-1.0` |
| `+0x028` | 4 | `0xA3E9D158` | `FreeCameraRef` | `ATFINALHASHSTRING` | `DEFAULT_FREE_CAMERA` (`0x3FCFD27A`) |
| `+0x02C` | 4 | `0xA7A9F363` | *(ref)* | `ATFINALHASHSTRING` | `0xBEC50789` |
| `+0x030` | 4 | `0xFC3EC965` | *(ref)* | `ATFINALHASHSTRING` | `0x383B3730` |

### 2.5 Core Director & Camera Struct Inventory (`24` Resolved Structs in `0x71D3ED59`)

All 7 RAGE 9 camera directors are defined in `data.rpf @ 0x0065F000` (`17,008 B`):

| Struct Name | Literal JOAAT Hash | Category |
| :--- | :--- | :--- |
| `camGameplayDirectorMetadata` | `0x6B554FA9` | Primary gameplay director (`600 B`, `92` members) |
| `camDebugDirectorMetadata` | `0xD09D35BA` | Debug director (`56 B`, links `FreeCameraRef -> DEFAULT_FREE_CAMERA`) |
| `camMarketingDirectorMetadata` | `0x54308096` | Marketing / capture director (`56 B`) |
| `camScriptDirectorMetadata` | `0x302BA212` | Scripted camera director (`56 B`, links `DEFAULT_SCRIPTED_CAMERA`) |
| `camCinematicDirectorMetadata` | `0xAFB5FC4F` | Cinematic director (`144 B`, `29` members) |
| `camReplayDirectorMetadata` | `0xC1BAACFB` | Replay director |
| `camAnimSceneDirectorMetadata` | `0xDBDF9591` | Animated scene director |

Additional resolved camera & helper structs across the 205 PSOs:
`camFreeCameraMetadata` (`0x21F13603`), `camScriptedCameraMetadata` (`0x86191BE7`, `DefaultFov = 70.0` across 3 instances at `0x0063F000`), `camScriptedFlyCameraMetadata` (`0x0C04C3EE`), `camAnimatedCameraMetadata` (`0x949DBBF0`), `camCinematicHeliChaseCameraMetadata` (`0x16F53758`, `832 B`, `NearClip = 0.05..0.10`), `camCinematicInVehicleContextMetadata` (`0x62FC119D`), `camCinematicMountedCameraMetadata` (`0x82410F6D`), `camCinematicMountedPartCameraMetadata` (`0xB3610755`), `camCinematicPositionCameraMetadata` (`0xBE5D1CCB`, `224 B`, `NearClip = 0.15`), `camCinematicStuntCameraMetadata` (`0xBFAA5865`), `camDepthOfFieldSettingsMetadata` (`0xD6D67EC5`), `camLookAheadHelperMetadata` (`0x6129A2B4`), `camLookAtDampingHelperMetadata` (`0x9C44B36A`), `camEnvelopeMetadata` (`0xA24A8086`), `camOscillatorMetadata` (`0x6FE5D9E7`), `camShakeMetadata` (`0x9B9F115C`), and `camSpringMountMetadata` (`0x208349EF`).

---

## 3. Field Semantics

### 3.1 Key Camera Enums (`LENM`)

1. **View Mode Enum `0x4BFBE561` (`5 / 5 = 100%` resolved, `data.rpf @ 0x006C6000`):**
   - `-1 = Invalid`, `0 = ThirdPerson`, `1 = Cinematic`, `2 = FirstPerson`, `3 = Num` (`0xFD2AC99C`)
   - Referenced by `STRUCT 0xBA6A67EF` (`+0x010`, `ENUM32`, observed value `0` = `ThirdPerson`). Confirms RAGE 9 has exactly 3 top-level view modes (`ThirdPerson`, `Cinematic`, `FirstPerson`).
2. **Director Enum `0xCDBB4F7E` (`10 / 11` resolved, present in `15` camera PSOs e.g. `0x006DE000`):**
   - `0 = AnimScene`, `1 = Cinematic`, `2 = Debug`, `3 = Editor` (`0x43D93E5B`, Rockstar Editor), `4 = Gameplay`, `5 = Marketing`, `6 = 0xA381899D`, `7 = PhotoMode`, `8 = Replay`, `9 = Script`, `10 = Switch`
   - Referenced by `STRUCT 0xB0E00B4A` (`+0x010`, `ENUM32`, observed value `10` = `Switch` across 4 instances in `0x006DE000`).
3. **Follow Context Enum `0xC0D8E626` (`5` values, e.g. `0x0067B000`):**
   - `0 = 0x3D06CB4B`, `1 = FollowPed`, `2 = FollowVehicle`, `3 = 0x5FE5DA80`, `4 = 0xF5E19084`

### 3.2 Common Parameter Semantics (`108` Resolved Members)

- **Projection & Clipping:** `Fov`, `BaseFov`, `DefaultFov` (`70.0` on `DEFAULT_SCRIPTED_CAMERA`; `18.2..39.3` on cinematic cameras in `0x00633000`), `MinFov`, `MaxFov`, `NearClip` (`0.05..0.15 m` in `0x00633000`), `DofSettings`, `MotionBlurStrength`.
- **Orbit, Framing & Bone Attachment:** `OrbitDistance`, `MinOrbitDistance`, `MaxOrbitDistance`, `MinDistance`/`MaxDistance` (`VEC3V` e.g. `(4.0, 6.0, 4.0)`..`(10.0, 12.5, 10.0)` in `0x05C7ED60`), `PitchLimits`, `HeadingLimits`, `MinPitch`, `MaxPitch` (`89.5°` in `camFreeCameraMetadata`), `AttachOffset`, `RelativeAttachOffset`, `PivotOffset`, `LookAtOffset`, `TargetOffset`, `AimOffset`, `SideOffset`, `VerticalOffset`, `HeightOffset`, `ForwardOffset`, `HeadingOffset`, `BoneId`.
- **Collision & Pull-Around:** `CollisionSettings`, `CollisionRadius`, `TestRadius`, `CapsuleRadius`, `PullAroundSettings`.
- **Movement & Blending:** `MoveSpeed`, `PanSpeed`, `ZoomSpeed`, `MinSpeed`, `MaxSpeed`, `BlendDuration`, `BlendInDuration`, `BlendOutDuration`, `InterpolationType`, `DampingRatio`, `SpringConstant`.

### 3.3 First-Person Config & Animation Hooks (`common.rpf` & `anim.rpf`)

- **`common.rpf` (`visualsettings.dat @ 0x00643650`):** Ships a dedicated 10-entry FPV motion blur block with `defaultmotionblur.fpv.enabled 1` and `defaultmotionblur.fpv.strength 0.2`, plus velocity/rotation scaling (`motionblur.fpv.MBTargetMinSpeed 0.1`, `MBTargetMaxSpeed 10.0`, `MBCameraRotMinSpeed 0.0`, `MBCameraRotMaxSpeed 5.0`, `MBLowCameraRotSpeedScale 0.75`, `MBHighCameraRotSpeedScale 0.3`).
- **`common.rpf` XMLs:** Reference `<RecoveryDirection>FIRST_PERSON_VIEW</RecoveryDirection>`, `<UseFirstPersonCameraMatrix value="false" />`, `<FirstPersonDirectionDot value="0.900000" />`, and `31` `PhotoMode_*` timecycle modifiers (`PhotoMode_BloomMax/Min`, `PhotoMode_ExposureMax/Min`, `PhotoMode_ChromaticAberration`, etc.).
- **`anim.rpf` (`8 × 2 MB` sample, `183` YCDs / `661` `crAnimation`s):** **293 / 661 (44.3%)** animations include `FirstPersonCameraWeight` (`0x60D0644C`, `Float`), co-occurring **293/293 (100%)** with `0x103CA38A` (`Quat`) and `0x7E58C0A0` (`Vec3`), and **270/293 (92.2%)** with `CameraTranslation` (`0x6DDEF121`, `Vec3`) and `0xBD8D191D` (`Quat`). Combined with `defaultfirstperson` and `defaultshouldersoftfirstperson` joint limits (see [docs/motion_matching_and_facial.md](motion_matching_and_facial.md)), first-person camera-driven animation blending is built into the core animation pipeline.

---

## 4. Modding Feasibility (Noclip & FPV)

> **Platform constraint:** The inspected package is the signed Xbox Series X|S GDK build (`game_scarlett_master.exe`, RPF9 TOC encrypted). Modifying RPF9 archives or injecting runtime code is not possible on retail consoles; the feasibility split below applies to any future unlocked/PC RAGE 9 modding environment (e.g., VFS override / script hook).

### 4.1 Detached Noclip (Free-Cam Without Moving the Character)

| Capability | Data-Only Override (`data.rpf` PSOs) | Runtime Script / Code Hook Required? |
| :--- | :--- | :--- |
| **Free-cam tuning** (speeds, pitch clamp `89.5°`, DOF, clip planes) | **Yes** — `camFreeCameraMetadata` (`DEFAULT_FREE_CAMERA @ 0x0063F000`) and `camScriptedFlyCameraMetadata` already exist as PSO structs. | No (once active). |
| **Activating / toggling free-cam live** | **No** — `camDebugDirectorMetadata` has `+0x018 BOOL = false` and `camMarketingDirectorMetadata` has `+0x018 BOOL = false`; Master builds gate debug directors behind runtime checks. | **Yes** — either invoke the `camScriptDirector` / `camScriptedFlyCamera` native script API (`CREATE_CAM` / `RENDER_SCRIPT_CAMS` equivalent) or activate `camDebugDirector` / `PhotoMode` director at runtime. |
| **Disabling camera collision** | **Partial** — `CollisionSettings` / `CollisionRadius` / `TestRadius` are data-driven in camera PSOs, and `camFreeCameraMetadata` omits collision settings entirely. | **No** for `camFreeCamera` / scripted cams; **Hypothesis:** `PhotoMode` enforces a tether radius around the ped unless patched at runtime. |
| **World streaming / LOD focus when far from ped** | **No** — `game_scarlett_master.exe` `.rdata` shows world-limit checks on the active camera and a `focusPed` concept. | **Yes** — detached free-cam far from the player requires updating the streaming focus position (`SET_FOCUS_POS_AND_VEL` equivalent) each frame so map/LOD/collision tiles stream around the camera instead of the stationary ped. |

**Recommended Detached Noclip Design:** Drive a `camScriptedCamera` / `camScriptedFlyCamera` (or un-gated `DEFAULT_FREE_CAMERA`) from a runtime script hook, read stick/mouse/WASD input to integrate 6-DOF position + yaw/pitch (`MaxPitch = 89.5°`), leave the player ped frozen or AI-idle at its origin, and update the engine's streaming focus to the camera coordinates.

### 4.2 Attached Noclip (Character Follows Camera Through Collision)

- **Data-only override:** **Not feasible.** Camera metadata only controls camera placement and collision probes; it cannot disable ped physics/collision or teleport the ped through world geometry.
- **Runtime hook required:**
  1. Disable ped collision & gravity / freeze velocity (equivalent to RAGE `SET_ENTITY_COLLISION(ped, false, false)` + `FREEZE_ENTITY_POSITION` / zeroing velocity).
  2. Either drive the ped transform directly from input (with the normal `FollowPed` / `FirstPerson` camera following behind or inside the head) **or** drive a detached free-cam and sync `ped.pos = cam.pos + offset` and `ped.heading = cam.yaw` every tick.
  3. **Hypothesis:** Because the ped moves with the camera, world streaming automatically follows the ped without needing a separate focus override, though interior/MLO portal transitions (`CMloPortalDef`) may require refreshing interior bounds when clipping directly through exterior walls into an MLO.

### 4.3 First-Person View (FPV) Mod (On-Foot & In-Vehicle)

- **Native FPV readiness:** High. Shipped data already includes `FirstPerson` in view-mode enum `0x4BFBE561`, `cam_EnableFPVehicleEnterWithStates`, `defaultmotionblur.fpv.enabled = 1`, `FIRST_PERSON_VIEW` / `UseFirstPersonCameraMatrix` XML hooks, `defaultfirstperson` joint limits, and `FirstPersonCameraWeight` (`44.3%` of sampled `anim.rpf` animations).
- **What a Data-Only FPV mod can do (modifying `0x71D3ED59` PSOs):**
  - Tune FOV (`Fov`, `MinFov`, `MaxFov`), `NearClip` (reduce to `~0.03–0.05 m` to prevent weapon/interior near-plane clipping), `PitchLimits` (`MinPitch`/`MaxPitch`), `AttachOffset` / `RelativeAttachOffset` / `PivotOffset` / `HeightOffset` / `ForwardOffset`, and `MotionBlurStrength` (plus `common.rpf` `motionblur.fpv.*` values).
  - **Hypothesis:** If a third-person `FollowPed` / `FollowVehicle` camera's `OrbitDistance` is zeroed and `AttachOffset` is moved to the head bone (`BoneId`), a crude data-only pseudo-FPV is possible, *but* without hiding the player's head mesh (`ShouldHideHead` / ped head-visibility flag) the camera will clip inside the head/hair geometry.
- **What a Runtime Hook adds for a complete FPV mod:**
  - Force/toggle view mode `2` (`FirstPerson` in enum `0x4BFBE561`) on-foot and in-vehicle, override FOV/near-clip dynamically beyond metadata clamps (e.g. >90° wide FOV), enforce head-mesh hiding when in custom FPV, and optionally decouple head-bob by overriding `FirstPersonCameraWeight` or attaching a custom scripted camera to the head bone with smoothed rotation.

---

## 5. Verification

Every count, offset, hash, and value above was produced directly by [`tools/camera_inspect.py`](../tools/camera_inspect.py) (step 7, the RTTI check, uses [`tools/doc_verify_exe.py`](../tools/doc_verify_exe.py)):

```powershell
# 1. CLI help works without game files
python -B tools/camera_inspect.py --help

# 2. Mount config + 205 camera PSOs + 155 location/trigger PSOs across 4 nested RPF9s + 24 resolved structs
python -B tools/camera_inspect.py scan-psos --limit 10
# Observed: common:/data/camera.meta @ 0x00067540 (994 B, 6 mounted entries);
#           205 camera PSOs (17 @ 0x00632000, 7 @ 0x0067A000, 181 @ 0x00690000);
#           1,039 unique structs (24 resolved), 3,101 members (108 resolved), 140 enums (31 values), 25 plaintext strings;
#           4th camera nested RPF9 @ 0x00891000 (0x70A72D3C): 155 PSOs (20 structs, 9 overlap; 10 enums, 6 overlap).

# 3. Inspect director PSO (0x0065F000) and FirstPerson view-mode enum PSO (0x006C6000)
python -B tools/camera_inspect.py inspect-pso --offset 0x0065F000 --resolved-only --show-enums
python -B tools/camera_inspect.py inspect-pso --offset 0x006C6000 --resolved-only --show-enums --limit 5

# 4. Scarlett .rdata camera/focus strings & script RPF audit
python -B tools/camera_inspect.py rdata-cams
# Observed: 45,426 unique .rdata strings, 11 camera/focus matches;
#           script.rpf (1,012 PSOs) and story000_script.rpf (2,309 PSOs) have 0 camera plaintext strings.

# 5. Native FPV & PhotoMode audit across data.rpf, common.rpf, anim.rpf
python -B tools/camera_inspect.py fpv-audit --sample-windows 8 --window-mb 2
# Observed: 1 PSO w/ FirstPerson enum (0x006C6000), 15 PSOs w/ PhotoMode enum, 4 FP/PhotoMode/Focus flags;
#           10 motionblur.fpv.* lines, 3 FP XML flags, 31 PhotoMode_* timecycle modifiers in common.rpf;
#           183 YCDs / 661 crAnimations sampled in anim.rpf -> 293 (44.3%) with FirstPersonCameraWeight
#           (293/293 w/ 0x103CA38A & 0x7E58C0A0; 270/293 w/ CameraTranslation & 0xBD8D191D).

# 6. Concrete parameter dump (camFreeCameraMetadata, camDebugDirectorMetadata, core FOV/NearClip)
python -B tools/camera_inspect.py dump-params
# Observed: camDebugDirectorMetadata.FreeCameraRef == camFreeCameraMetadata.Name == DEFAULT_FREE_CAMERA (0x3FCFD27A),
#           camFreeCameraMetadata.MaxPitch = 89.5, camScriptedCameraMetadata.DefaultFov = 70.0.

# 7. RTTI evidence for the -fno-rtti Hypothesis (§1 item 3; details in executable_scarlett.md §4 / §6.4)
python -B tools/doc_verify_exe.py rtti
# Observed: "TypeDescriptor-name regex matches: 209 (209 unique)", "Unique names containing a '@rage@@' namespace: 0",
#           "Occurrences of '@rage@@' anywhere in the file: 0"
```

---

## 6. Open Questions

1. **Unresolved camera metadata structs (`1,015 / 1,039`) and root hashes (`0x71D3ED59`, `0x70A72D3C`):** While 24 core director/camera/helper structs resolved via standard RAGE camera vocabulary, RAGE 9 introduces many new behavior/condition/follow/first-person metadata structs whose exact PascalCase names are not in `.rdata` (stripped Master build).
2. **Single-instance files (`CAMERA_DATA_MANAGER_FILE`, `CAMERA_REFERENCED_CONDITIONS_FILE`):** All 4 nested `cam_*.rpf` banks (`0x00632000`, `0x0067A000`, `0x00690000`, `0x00891000` = `360` PSOs) are identified; locating the two standalone manager/referenced-conditions files inside `data.rpf` remains open.
3. **Unresolved Director enum value:** Value `6` (`0xA381899D`, alphabetically between `Marketing` and `PhotoMode`) in Director enum `0xCDBB4F7E` is not yet named.
4. **Remaining 2 `camFreeCameraMetadata` float fields (`+0x06C`, `+0x070`):** 11/13 floats are resolved (`ForwardAcceleration`..`MaxPitch`); `+0x06C` (`0.1`) and `+0x070` (`0.3`) likely represent damping/smoothing or stick deadzone parameters (**Hypothesis:**).
