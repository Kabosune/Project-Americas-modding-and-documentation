# First-Person View (FPV) & Aim-Down-Sights (ADS) Forensic Analysis

> **Tool:** [`tools/fpv_ads_inspect.py`](../tools/fpv_ads_inspect.py) (`cam-fpv`, `weapons-ads`, `anim-fpv`, `text-settings`, `gating-audit`)
> **Builds on:** [`docs/camera_system.md`](camera_system.md) (camera bank layout, `0x71D3ED59` PSOs, `0x4BFBE561` view-mode enum)
> **Scope:** Read-only forensic comparison of **In-Vehicle FPV**, **On-Foot ADS**, and **On-Foot FPV** across `data.rpf`, `common.rpf`, and `anim.rpf` (`D:\Games\GTA6`, Scarlett Master `1.0.2.1`). Zero disassembly, zero key material, zero game assets committed.

---

## 1. Overview

In *GTA VI*, first-person view is natively accessible inside vehicles, while players have discovered that **on-foot first-person view** and **weapon Aim Down Sights (ADS)** can also be entered via a glitch. Auditing the shipped camera PSOs, weapon/optic metadata, decoded animation curves, `common.rpf` configs, and English `PRD0` localization tables yields a clear three-way split:

1. **In-Vehicle FPV is a shipped, first-class mode:** Supported by top-level view-mode enum `0x4BFBE561` (`FirstPerson = 2`), plaintext camera flag `cam_EnableFPVehicleEnterWithStates` (`data.rpf @ 0x0069F000`), a dedicated 10-line `motionblur.fpv.*` block in `visualsettings.dat` (`common.rpf @ 0x00643650`), and explicit in-game tutorial prompt `0xDF4CC435` (`data.rpf @ 0x01B74010`).
2. **On-Foot Weapon ADS is a shipped, optic-gated feature:** `data.rpf` ships **42** camera PSOs conditioned on `CAIConditionEquippedWeaponHasScope` (`0x67C44CEE`) — `1` core PSO (`0x006A2000`) plus **41 contiguous weapon/scope camera banks** (`0x00833000`..`0x0088D000`) — backed by **8 named weapon optics** (`Flexor Red Dot`, `Stiff Tip Red Dot`, `Brighthour Holo`, `Convert Holo`, `Flexor 2×/3× Fixed Zoom`, `Aftermath 3-9×`, `Convert 4-12×`), `Integrated Optic`, and explicit `PRD0` attachment descriptions: `"Enables first-person view."` (`0xDB8F830B`) and `"Toggle view with ~INPUT_ACCURATE_AIM~ while aiming."` (`0xE2936478`).
3. **General On-Foot FPV (walking/running/unarmed) is NOT a shipped player-facing mode, despite remaining wired in the RAGE 9 engine:**
   - **UI / Settings absence:** Across all **269,797** English `PRD0` strings (`1,112` tables) and all **823** Pause Menu Settings strings (`0x01B83010`), *GTA VI* provides camera-distance cycle toggles for **Near**, **Medium**, and **Far View**, plus a bare `"First Person"` label (`0x0099EC76`/`0xCC61D8CC`) — with **zero** GTA V / RDR2-style on-foot First-Person settings (no FP FOV slider, no dedicated FP Head Bobbing, no FP Ragdoll/Combat Roll, no FP Third-Person Cover, no FP Vehicle Hood Camera).
   - **Animation curve reality check:** While `docs/camera_system.md` noted that `~44%` of `anim.rpf` clips carry the `FirstPersonCameraWeight` (`0x60D0644C`) track header, **decoding the actual curves** across a **32 MB (`16 × 2 MB`)** sample (`1,661` `crAnimation`s, `680` with the track header = `40.9%`) reveals **`0 / 680 (0.00%)`** have `FirstPersonCameraWeight > 0.0001` and only **`1 / 680 (0.15%)`** has non-identity rotation (`> 0.5°`) on companion track `0x103CA38A`. The track slot is an unpopulated exporter template inherited from RAGE 8 / RDR2.
   - **XML flags:** All **7** occurrences of `<UseFirstPersonCameraMatrix>` in `common.rpf` (`0x0003BA30`) are set to `false`.

---

## 2. Layout

### 2.1 Camera PSO Banks & View-Mode / Aiming Structures (`data.rpf`)

| Archive Offset | Root / Struct Hash | Resolved Name | Size / Count | Role |
| :--- | :--- | :--- | :--- | :--- |
| `0x0065F000` | `0x6B554FA9` | `camGameplayDirectorMetadata` | `600 B`, `92` members | Master gameplay director (`+0x038` `atArray` `cnt=4`, `+0x080` `cnt=0`, `+0x218` `cnt=1`) |
| `0x0065F000` | `0x62FC119D` | `camCinematicInVehicleContextMetadata` | `80 B`, `21` members | In-vehicle cinematic context (`+0x029=True`, `+0x038=1500`, `+0x040=1.0`) |
| `0x0065F000` | `0x93F54ED4` | `camCinematicOnFootContextMetadata` | `80 B`, `21` members | On-foot cinematic context (`+0x029=False`, `+0x038=6000`, `+0x040=0.82`) |
| `0x0069F000` | `0x71D3ED59` | *(camera context PSO)* | `35` structs | Contains plaintext flag `cam_EnableFPVehicleEnterWithStates` |
| `0x006A2000` | `0x67C44CEE` | `CAIConditionEquippedWeaponHasScope` | `87` structs | Core scope/aiming camera PSO |
| `0x006C6000` | `0x4BFBE561` | *(View-Mode Enum)* | `5` values | `-1=Invalid`, `0=ThirdPerson`, `1=Cinematic`, `2=FirstPerson`, `3=Num`; referenced by `STRUCT 0xBA6A67EF` (`+0x010=0`, `+0x014=True`) |
| `0x006E8000`, `0x007C0000`, `0x007C8000`, `0x007E2000`, `0x007EA000` | `0xC0F3A9D5` | `CAIConditionIsPedAimingWeapon` | `5` PSOs | Aiming-state camera context overrides |
| `0x00833000`..`0x0088D000` | `0x67C44CEE` | `CAIConditionEquippedWeaponHasScope` | **`41` contiguous PSOs** | Per-weapon / per-weapon-class scope & ADS camera modifier banks (`11` distinct owner hashes) |

### 2.2 Scope-Conditioned Weapon Camera Bank Internals (`0x00833000`..`0x0088D000` + `0x006A2000`)

Across all **42** PSOs containing `CAIConditionEquippedWeaponHasScope` (`0x67C44CEE`), three core structs recur in `42/42` (or `41/42`) files:

| Struct Hash | Size | Instances (across 42 PSOs) | Key Observed Members & Ranges |
| :--- | ---: | ---: | :--- |
| `0xDEC1DB96` | `160 B` | `598` | Camera modifier/state entry (`Name`, base ref `0x4F62AFBC`, bool gates `0x55CEC814`/`0x230F7D99`) |
| `0xFF13F51A` | `120 B` | `299` | Weapon shake & ADS blend block (`Name`, `ShakeRef`, float `0x33B518CF` in `0.005..5.0` across `39` unique values) |
| `0x0CA0C319` | `56 B` | `221` | Per-weapon/optic condition wrapper (`Name`, enum `0xDCBC4EF2`, bool `0xCABEE41E`) |
| `0x1FF0A72A` | `32 B` | `42/42` PSOs | `Priority` + float `Value` in `-0.2..75.0` (`20` unique values, e.g. `0.06`, `0.1`, `0.5`) |
| `0x7CA35089` | `128 B` | `41/42` PSOs | Scope/aim scaling block (float `0x07C0E7E7` in `1.0..1.15`, `2` unique values) |

### 2.3 Projection & Clipping Parameter Envelope (All 205 Camera PSOs)

| Member Name | Instances | Min | Max | Notable Sample Values |
| :--- | ---: | ---: | ---: | :--- |
| `Fov` | `166` | `6.500°` | `90.000°` | `6.5°`, `7.5°`, `13.0°`, `15.0°`, `17.5°`, `18.2°`, `19.5°`, `20.0°` (sniper/optic zoom FOVs) |
| `DefaultFov` | `41` | `35.000°` | `90.000°` | `35.0°`, `37.0°`, `37.5°`, `40.0°`, `45.0°`, `47.0°`, `50.0°`, `52.5°` |
| `BaseFov` | `100` | `18.200°` | `60.000°` | `18.2°`, `27.0°`, `30.0°`, `33.0°`, `35.0°`, `45.0°`, `50.0°`, `60.0°` |
| `MinFov` | `14` | `5.000°` | `20.000°` | `5.0°`, `20.0°` |
| `MaxFov` | `8` | `100.000°` | `100.000°` | `100.0°` |
| `NearClip` | `60` | `0.050 m` | `0.500 m` | `0.05 m`, `0.10 m`, `0.15 m`, `0.50 m` (`0.05 m` close-clipping prevents weapon/optic near-plane clipping) |

### 2.4 English `PRD0` Localization Tables (`data.rpf` `0x011DE000`..`0x01C2E000`)

| Table Offset | Entries | Purpose | Key FPV / ADS / Camera Entries |
| :--- | ---: | :--- | :--- |
| `0x01B23010` | `1,396` | Shop & weapon categories | `0x8D8872A6`/`0xDF3A76A7` `"Iron Sights"`, `0xD372AC49`/`0xD5763AC4` `"Optics"`, `0xDB8F830B`/`0xD9AA9ED6` `"Enables first-person view."` |
| `0x01B47010` | `562` | Weapon attachments & optics | `8` named optics + `Integrated Optic` + `4` ADS/zoom behavior descriptions (`0xCB1A3B74`, `0xE2936478`, `0xA639F7FD`, `0xA4C38369`) |
| `0x01B71010` | `67` | Camera tutorial prompts | `0xD76C7ABA` `"Hold ~INPUT_SELECT_RADAR_MODE~ to view the different camera options."` |
| `0x01B74010` | `58` | Vehicle / FPV tutorial prompts | `0xDF4CC435` `"Use ~INPUTGROUP_LOOK~ to look around.~n~Hold ~INPUT_SELECT_RADAR_MODE~ and press ~INPUT_NEXT_CAMERA~ to switch to first-person view."` |
| `0x01B83010` | `823` | Pause Menu Settings UI | `Near`/`Medium`/`Far View` toggles, bare `"First Person"` (`0x0099EC76`/`0xCC61D8CC`), `Camera Bob`, `Camera Preferences`, `Phone` POV |

---

## 3. Field Semantics

### 3.1 Four-Tier Weapon Aiming & ADS Model (`PRD0 @ 0x01B47010` & `0x01B23010`)

The shipped weapon attachment localization strings define an explicit four-tier aiming hierarchy:

| Tier | Representative Attachments (`0x01B47010` / `0x01B23010`) | Shipped Behavior Description |
| :--- | :--- | :--- |
| **1. Iron Sights (No Optic)** | `Iron Sights` (`0x8D8872A6`) | `0xCB1A3B74`: *"Slight zoom when aiming without optics."* |
| **2. Red Dot / Holo / Fixed Zoom** | `Flexor Red Dot` (`0x9599EDAC`), `Stiff Tip Red Dot` (`0x4C175AA8`), `Brighthour Holo` (`0x56C17130`), `Convert Holo` (`0x112B6605`), `Flexor 2× Fixed Zoom` (`0x65181829`), `Flexor 3× Fixed Zoom` (`0xB8FAA9B3`), `Integrated Optic` (`0x19C66212`) | `0xDB8F830B`: *"Enables first-person view."* / `0xE2936478`: *"Toggle view with `~INPUT_ACCURATE_AIM~` while aiming."* |
| **3. Variable Zoom Optics** | `Aftermath 3-9× Variable Zoom` (`0x4830E63F`), `Convert 4-12× Variable Zoom` (`0xFDC36AA4`) | `0xA639F7FD`: *"Toggle view with `~INPUT_ACCURATE_AIM~` and adjust with `~INPUTGROUP_SNIPER_ZOOM_SECONDARY~`"* |
| **4. Forced-Zoom Sniper Scopes** | Bolt-action scoped rifles (`0x30722FD0`) | `0xA4C38369`: *"Forced zoom while aiming, adjust with `~INPUTGROUP_SNIPER_ZOOM_SECONDARY~`"* |

`common.rpf @ 0x0005D000` (`WeaponAnimations__FullbodyControllerData`) defines `11` full-body weapon animation request states (`Unholster`, `AimIntro`, `AimOutro`, `Holster`, `DropWeapon`, `RepositionLocalMovement`, `Reload`, `Unload`, `FullBodyCombat`, `FullBodyCover`, `External_Radio`) with no separate `FirstPerson*` full-body state tree.

### 3.2 `anim.rpf` Decoded Curve Audit (`FirstPersonCameraWeight` & Companion Tracks)

Decoding `1,661` `crAnimation`s across `16 × 2 MB` (`32 MB`) of `anim.rpf` (`680` with `FirstPersonCameraWeight` = `40.9%`):

| Track Hash | Name / Type | Active Rate (`680` clips) | Interpretation |
| :--- | :--- | ---: | :--- |
| `0x60D0644C` | `FirstPersonCameraWeight` (`Float`) | **`0 / 680` (`0.00%`)** `> 1e-4` | Exported as constant `0.0` across sampled general ped clips; pipeline slot retained from RAGE 8, not authored for general on-foot locomotion. |
| `0x103CA38A` | Companion `Quat` (`bone = 0`) | **`1 / 680` (`0.15%`)** `> 0.5°` | Identity quaternion in `99.85%` of sampled clips. |
| `0x7E58C0A0` | Companion `Vec3` (`bone = 0`) | `524 / 680` (`77.06%`) varies; **`608 / 680` (`89.41%`)** uniform `(x == y == z)` | Predominantly identical 3-axis values (`(0,0,0)`, `(0.003,0.003,0.003)`, `(-0.018,-0.018,-0.018)`), consistent with a uniform 3-component vector/scale channel rather than an asymmetric 3D eye-camera offset. |

Meanwhile, `JointLimitDictStore` (`anim.rpf @ 0x0F9D00000`, `19,168 B`, `10` sets) still ships `defaultfirstperson` and `defaultshouldersoftfirstperson` alongside `default` and `defaultshouldersoft`.

### 3.3 `common.rpf` & `data.rpf` Gating Flags

- **`common.rpf` `visualsettings.dat` (`0x00643650`):** `10` `motionblur.fpv.*` / `defaultmotionblur.fpv.*` lines (`defaultmotionblur.fpv.enabled 1`, `strength 0.2`).
- **`common.rpf` XMLs:**
  - `0x0003A000` (`CLadderMetadataManager`): `<FirstPersonDirectionDot value="0.900000" />` (`1` occurrence).
  - `0x0003BA30`: `<UseFirstPersonCameraMatrix value="false" />` (`7` occurrences, all `false`).
  - `0x00073000` (`CDamageDataManager`): `<RecoveryDirection>FIRST_PERSON_VIEW</RecoveryDirection>` (`1` occurrence).
- **`data.rpf` camera PSOs:** `cam_EnableFPVehicleEnterWithStates` (`0x0069F000`) explicitly gates first-person vehicle-entry state transitions; `camCinematicInVehicleContextMetadata` (`0x62FC119D`) vs `camCinematicOnFootContextMetadata` (`0x93F54ED4`) differ on `+0x029` (`True` vs `False`), `+0x038` (`1500` vs `6000`), `+0x040` (`1.0` vs `0.82`), and `+0x044` (`0` vs `0x81F0FB6A`).

---

## 4. Readiness Matrix & Gating Analysis ("Cut / Unfinished / Intentionally Gated?")

| Subsystem | In-Vehicle FPV | On-Foot ADS (Optics/Scopes) | General On-Foot FPV (Locomotion) |
| :--- | :--- | :--- | :--- |
| **Camera PSOs (`data.rpf`)** | **Shipped** (`enum 0x4BFBE561 = 2`, `cam_EnableFPVehicleEnterWithStates`) | **Shipped** (`42` `CAIConditionEquippedWeaponHasScope` PSOs: `1` core + `41` weapon banks; `6.5°–20°` FOV; `0.05 m` `NearClip`) | **Engine-capable, not exposed** (view mode `2` exists globally, default `0 = ThirdPerson`) |
| **Weapon / Optic Data** | N/A | **Shipped** (`8` named optics + `Integrated Optic`, `4` explicit ADS tiers via `~INPUT_ACCURATE_AIM~`) | **Not configured** (iron sights explicitly state *"Slight zoom when aiming without optics"*, not 1st-person ADS) |
| **Animations & Joint Limits (`anim.rpf`)** | Supported (vehicle interior rig) | Supported (`WeaponAnimations__FullbodyControllerData` + `defaultfirstperson` joint limits) | **Unpopulated in general clips** (`0 / 680` non-zero `FirstPersonCameraWeight`; `1 / 680` non-identity `0x103CA38A`) |
| **UI / Settings / Tutorials (`PRD0`)** | **Shipped** (`0xDF4CC435` tutorial prompt, `"First Person"` label) | **Shipped** (`0xDB8F830B`, `0xE2936478`, `0xA639F7FD`, `0xA4C38369`) | **Absent** (`0` dedicated FP FOV/Head Bob/Ragdoll/Roll/Cover settings; no FP distance-cycle toggle in `0x01B83010`) |
| **XML / Visual Flags (`common.rpf`)** | **Active** (`defaultmotionblur.fpv.enabled 1`) | **Active** (`NearClip = 0.05 m`) | **Disabled / Legacy** (`UseFirstPersonCameraMatrix = false` x7; legacy ladder/damage hooks) |

**Conclusion & Glitch Mechanism:**
- **Verified:** *GTA VI* (`1.0.2.1`) was designed with **in-vehicle FPV** and **optic-gated first-person ADS** (`~INPUT_ACCURATE_AIM~`), **not** a full GTA V/RDR2-style on-foot first-person mode with dedicated Pause Menu settings and per-clip `FirstPersonCameraWeight` animation authoring.
- **Hypothesis:** Because RAGE 9 retains `FirstPerson` (`2`) as a global top-level view mode in enum `0x4BFBE561` (needed for in-vehicle FPV, optic ADS, and phone POV `0xF8325EEB`), along with `defaultfirstperson` joint limits and `0.05 m` near-clipping, a state-transition glitch (e.g., exiting a vehicle, interrupting an optic/phone/interaction camera transition, or desyncing view-mode context restoration) can leave the gameplay director in view mode `2` while on foot — allowing the player to walk in first person and even trigger ADS without an optic or normal vehicle context.
- **Target Modding Environment Note:** Future mod-loader and on-foot FPV/ADS toggle development is planned for a PC recompilation of the local decrypted dump (`D:\Games\GTA6`), using a clean-room VFS overlay + runtime script/hook layer so the base dump remains strictly read-only and no keys, disassembly, or game assets are committed to the repository.

---

## 5. Verification

Every count, offset, hash, and percentage above is directly reproduced by [`tools/fpv_ads_inspect.py`](../tools/fpv_ads_inspect.py):

```powershell
# 1. CLI help works without game files
python -B tools/fpv_ads_inspect.py --help

# 2. View-mode enum 0x4BFBE561, InVehicle vs OnFoot cinematic contexts, aiming/scope conditions, FOV/NearClip ranges
python -B tools/fpv_ads_inspect.py cam-fpv
# Observed: enum 0x4BFBE561 (5 values, default 0=ThirdPerson); 42 CAIConditionEquippedWeaponHasScope PSOs;
#           5 CAIConditionIsPedAimingWeapon PSOs; Fov 6.500..90.000 (166), NearClip 0.050..0.500 (60).

# 3. 42 scope-conditioned camera PSOs (1 core + 41 contiguous weapon banks), optics PRD0 tables, WeaponAnimations
python -B tools/fpv_ads_inspect.py weapons-ads
# Observed: 42 scope PSOs (0x006A2000 + 41 @ 0x00833000..0x0088D000, 11 owners, 299x 0xFF13F51A, 598x 0xDEC1DB96);
#           0x01B23010 (7/1396 hits), 0x01B47010 (17/562 hits incl. 8 named optics + 4 ADS tier prompts).

# 4. Decoded anim.rpf curve audit (FirstPersonCameraWeight + 0x103CA38A + 0x7E58C0A0) & JointLimitDictStore
python -B tools/fpv_ads_inspect.py anim-fpv --sample-windows 16 --window-mb 2
# Observed: 1,661 crAnimations decoded, 680 (40.9%) with FirstPersonCameraWeight header;
#           0/680 (0.00%) weight > 1e-4; 1/680 (0.15%) 0x103CA38A > 0.5 deg; 608/680 (89.41%) 0x7E58C0A0 uniform;
#           JointLimitDictStore @ 0x0F9D00000: 10 sets incl. defaultfirstperson & defaultshouldersoftfirstperson.

# 5. Full English PRD0 scan (269,797 strings) & Pause Menu Settings checklist (0x01B83010)
python -B tools/fpv_ads_inspect.py text-settings
# Observed: 1,112 tables, 269,797 strings, 14 UI/tutorial hits; 0x01B83010 (823 strings) has Near/Medium/Far toggles
#           and bare "First Person" label, but NO FP distance-cycle toggle, FP FOV, FP Head Bob, FP Ragdoll/Roll/Cover.

# 6. common.rpf & data.rpf gating flags + readiness summary
python -B tools/fpv_ads_inspect.py gating-audit
# Observed: 10 motionblur.fpv.* lines, 7x UseFirstPersonCameraMatrix=false, 1x FirstPersonDirectionDot=0.9,
#           1x FIRST_PERSON_VIEW, cam_EnableFPVehicleEnterWithStates @ 0x0069F000.
```

---

## 6. Open Questions

1. **Unresolved weapon/scope camera struct names (`0xFF13F51A`, `0xDEC1DB96`, `0x0CA0C319`, `0x7CA35089`):** All `41` contiguous weapon/scope camera PSOs (`0x00833000`..`0x0088D000`) share these structs; resolving their exact RAGE 9 PascalCase class names and the `11` owner hashes will map each bank to its exact weapon category (pistols, rifles, SMGs, sniper rifles, etc.).
2. **Encrypted weapon definition archive (`data.rpf @ 0x00964000`, `156` entries):** Unlike the unencrypted zlib camera PSOs, the `156`-entry nested RPF9 at `0x00964000` has encrypted/non-zlib payloads (`key_id = 0xDA72573E`); per repository read-only scope, no decryption is performed.
3. **Rare non-zero `FirstPersonCameraWeight` clips:** Our `32 MB` (`16 × 2 MB`) sample found `0 / 680` non-zero `FirstPersonCameraWeight` curves across general `anim.rpf` YCDs; a targeted full-archive scan of weapon-aiming or vehicle-entry YCDs could verify whether *any* specialized clip dictionary authors non-zero weights.
4. **Runtime view-mode gate (`camGameplayDirectorMetadata + 0x038`):** The 4-element hash array at `+0x038` (`0x8C40FB35`, `0x88AE1971`, `0x45AE6BF6`, `0xD734AA1C`) and single-element array at `+0x218` remain unresolved hashes; resolving them will clarify how `camGameplayDirector` partitions on-foot vs. in-vehicle view-mode contexts.
