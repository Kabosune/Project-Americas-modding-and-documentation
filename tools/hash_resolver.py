#!/usr/bin/env python3
"""
RAGE 9 (GTA VI) Hash Harvester & Resolver.

Implements and verifies the three RAGE 9 string hash functions empirically confirmed
against GTA VI RPF9 archives (plus read-only .rdata string harvesting from game_scarlett_master.exe):
  1. 32-bit atStringHash        : Case-insensitive (lowercase) Jenkins One-At-A-Time (JOAAT)
                                  Used for runtime asset/texture/clip/archetype/vehicle/AWC names
                                  (0x4A ATFINALHASHSTRING, 0x4D ATHASHSTRING32, YTD, YCD, AWC 29-bit).
  2. 32-bit atLiteralStringHash : Case-sensitive Jenkins One-At-A-Time (JOAAT)
                                  Used for all PSO / 0DRP schema identifiers (LSCH struct names,
                                  LSCH member names, LENM enum names, LENM enum value names).
  3. 64-bit atHash64            : MurmurHash3_x64_128(s.lower().encode('utf-8'), seed=0).h1
                                  Used for 0x4F ATHASHSTRING64 fields in PSO and 0DRP assets.

Dynamically harvests plaintext identifiers on the fly from the game archives
(--game-dir, default env GTA6_DIR else D:\\Games\\GTA6: XMLs, shaders, textures, clips,
drawables, PSO strings) and caches them outside the repo in
D:\\GTA6-work\\hash_resolver\\gta6_hash_cache.json (or in-memory with --no-cache).
No game text dumps are stored in the repository.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import zlib
from collections import Counter
from typing import Dict, Iterable, List, Optional, Set, Tuple

# Allow importing sibling tools when invoked from repo root or tools/
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gta6_paths  # noqa: E402
import pso_decode  # noqa: E402
import script_inspect  # noqa: E402
import awc_inspect  # noqa: E402


# ---------------------------------------------------------------------------
# Verified RAGE 9 Hash Functions
# ---------------------------------------------------------------------------

_M32 = 0xFFFFFFFF
_M64 = 0xFFFFFFFFFFFFFFFF


def joaat_lit(s: str) -> int:
    """32-bit atLiteralStringHash (case-sensitive JOAAT)."""
    h = 0
    for b in s.encode("utf-8"):
        h = (h + b) & _M32
        h = (h + (h << 10)) & _M32
        h ^= (h >> 6)
    h = (h + (h << 3)) & _M32
    h ^= (h >> 11)
    h = (h + (h << 15)) & _M32
    return h


def joaat_lower(s: str) -> int:
    """32-bit atStringHash (case-insensitive lowercase JOAAT)."""
    return joaat_lit(s.lower())


def awc_stream_id(s: str) -> int:
    """29-bit AWC (ADAT) stream_id = atStringHash(s) & 0x1FFFFFFF."""
    return joaat_lower(s) & 0x1FFFFFFF


def _rotl64(x: int, r: int) -> int:
    return ((x << r) | (x >> (64 - r))) & _M64


def murmur3_x64_128(data: bytes, seed: int = 0) -> Tuple[int, int]:
    """Standard MurmurHash3_x64_128 returning (h1, h2)."""
    c1 = 0x87C37B91114253D5
    c2 = 0x4CF5AD432745937F

    def fmix64(k: int) -> int:
        k ^= k >> 33
        k = (k * 0xFF51AFD7ED558CCD) & _M64
        k ^= k >> 33
        k = (k * 0xC4CEB9FE1A85EC53) & _M64
        k ^= k >> 33
        return k

    h1 = h2 = seed & _M64
    n = len(data)
    nblocks = n // 16
    for i in range(nblocks):
        k1, k2 = struct.unpack_from("<QQ", data, i * 16)
        k1 = (k1 * c1) & _M64
        k1 = _rotl64(k1, 31)
        k1 = (k1 * c2) & _M64
        h1 ^= k1
        h1 = _rotl64(h1, 27)
        h1 = (h1 + h2) & _M64
        h1 = (h1 * 5 + 0x52DCE729) & _M64

        k2 = (k2 * c2) & _M64
        k2 = _rotl64(k2, 33)
        k2 = (k2 * c1) & _M64
        h2 ^= k2
        h2 = _rotl64(h2, 31)
        h2 = (h2 + h1) & _M64
        h2 = (h2 * 5 + 0x38495AB5) & _M64

    tail = data[nblocks * 16 :]
    k1 = k2 = 0
    for i in range(len(tail) - 1, -1, -1):
        if i >= 8:
            k2 = (k2 << 8) | tail[i]
        else:
            k1 = (k1 << 8) | tail[i]
    if len(tail) > 8:
        k2 = (k2 * c2) & _M64
        k2 = _rotl64(k2, 33)
        k2 = (k2 * c1) & _M64
        h2 ^= k2
    if len(tail) > 0:
        k1 = (k1 * c1) & _M64
        k1 = _rotl64(k1, 31)
        k1 = (k1 * c2) & _M64
        h1 ^= k1

    h1 ^= n
    h2 ^= n
    h1 = (h1 + h2) & _M64
    h2 = (h2 + h1) & _M64
    h1 = fmix64(h1)
    h2 = fmix64(h2)
    h1 = (h1 + h2) & _M64
    h2 = (h2 + h1) & _M64
    return h1, h2


def at_hash64(s: str) -> int:
    """RAGE 9 64-bit ATHASHSTRING64 (0x4F): MurmurHash3_x64_128(s.lower(), seed=0).h1."""
    return murmur3_x64_128(s.lower().encode("utf-8"), 0)[0]


def at_literal_hash64(s: str) -> int:
    """Case-sensitive MurmurHash3_x64_128(s, seed=0).h1."""
    return murmur3_x64_128(s.encode("utf-8"), 0)[0]


# ---------------------------------------------------------------------------
# Standard RAGE / GTA Structural Vocabulary (Engine & Schema Identifiers Only)
# ---------------------------------------------------------------------------

STANDARD_RAGE_VOCAB: Tuple[str, ...] = (
    # --- Map / World (.ymap, .ytyp) ---
    "CMapData", "CMapTypes", "CEntityDef", "CMloInstanceDef", "CBaseArchetypeDef",
    "CMloArchetypeDef", "CTimeArchetypeDef", "fwArchetypeDef", "fwEntityDef",
    "fwMapData", "fwMapTypes", "CMapDataContents", "CBlockDesc", "CLodLight",
    "CDistantLODLight", "CBoxOccluder", "COccludeModel", "CCarGen", "CExtensionDef",
    "CMloRoomDef", "CMloPortalDef", "CMloEntitySet", "CMloTimeCycleModifier",
    "CTimeCycleModifier", "CGrassBatch", "CEntityBatch", "CCompositeEntityType",
    "CInstancedMapData", "CEntityBatchBitField", "CGrassInstanceListDef",
    "CLightAttrDef", "C2dEffect", "CScenarioPoint", "CWaterCalmingQuad",
    "CInteriorProxy", "CInteriorLocation", "CExtensionDefParticleEffect",
    "CExtensionDefAudioCollisionSettings", "CExtensionDefAudioEmitter",
    "CExtensionDefExplosionEffect", "CExtensionDefLadder", "CExtensionDefBuoyancy",
    "CExtensionDefLightShaft", "CExtensionDefSpawnPoint", "CExtensionDefSpawnPointOverride",
    "CExtensionDefWindDisturbance", "CExtensionDefProcObject", "CExtensionDefExpression",
    "CExtensionDefLightEffect", "CExtensionDefDoor", "CExtensionDefScrollbars",
    "CExtensionDefSwayableEffect", "CExtensionDefClimbHandHold", "CExtensionDefDecal",
    "CExtensionDefScenario", "CExtensionDefVerletClothCustomBounds",
    "rage::fwMapData", "rage::fwMapTypes", "rage::fwEntityDef", "rage::fwArchetypeDef",
    "rage::fwBaseArchetypeDef", "rage::fwMloArchetypeDef", "rage::fwTimeArchetypeDef",
    "rage::fwExtensionDef", "rage::CBlockDesc", "rage::CLodLight", "rage::CDistantLODLight",
    # Map / Archetype fields
    "name", "parent", "flags", "contentFlags", "streamingExtentsMin", "streamingExtentsMax",
    "entitiesExtentsMin", "entitiesExtentsMax", "entities", "containerLods", "boxOccluders",
    "occludeModels", "physicsDictionaries", "instancedData", "timeCycleModifiers",
    "carGenerators", "LODLightsSOA", "DistantLODLightsSOA", "block", "hdEntities",
    "version", "exportedBy", "owner", "time", "guid", "GUID", "Guid", "ImapLink",
    "archetypeName", "position", "rotation", "scaleXY", "scaleZ", "parentIndex",
    "lodDist", "childLodDist", "lodLevel", "numChildren", "priorityLevel", "extensions",
    "ambientOcclusionMultiplier", "artificialAmbientOcclusion", "tintValue", "tintIndex",
    "groupId", "floorId", "defaultEntitySets", "numExitPortals", "MLOInstflags",
    "archetypes", "compositeEntityTypes", "dependencies", "specialAttribute",
    "bbMin", "bbMax", "bsCentre", "bsRadius", "hdTextureDist", "textureDictionary",
    "clipDictionary", "drawableDictionary", "physicsDictionary", "assetType",
    "assetName", "txdName", "ptfxAssetName", "timeFlags", "mloFlags", "rooms",
    "portals", "entitySets", "roomFrom", "roomTo", "corners", "attachedObjects",
    "mirrorPriority", "opacity", "audioOcclusion", "portalCount", "blend",
    "timecycleName", "secondaryTimecycleName", "attachedEntities", "startHour", "endHour",
    "direction", "falloff", "falloffExponent", "coneInnerAngle", "coneOuterAngle",
    "coronaIntensity", "color", "timeAndStateFlags", "hash", "category", "numStreetLights",
    "RGBI", "intensity", "centerX", "centerY", "centerZ", "length", "width", "height",
    "sinZ", "cosZ", "bmin", "bmax", "dataSize", "verts", "numVertsInBytes", "numTris",
    "orientX", "orientY", "perpendicularLength", "carModel", "popGroup", "livery",
    "bodyColorRemap1", "bodyColorRemap2", "bodyColorRemap3", "bodyColorRemap4",
    "offsetPosition", "offsetRotation", "lightType", "boneId", "lightHash",
    "flashiness", "volumeIntensity", "volumeSizeScale", "coronaSize", "coronaZBias",
    "projectedTextureKey", "cullingPlaneNormal", "cullingPlaneOffset",
    # Map enums
    "eLodType", "ePriorityLevel", "eAssetType", "eContentFlags",
    "LODTYPES_DEPTH_HD", "LODTYPES_DEPTH_LOD", "LODTYPES_DEPTH_SLOD1",
    "LODTYPES_DEPTH_SLOD2", "LODTYPES_DEPTH_SLOD3", "LODTYPES_DEPTH_ORPHANHD",
    "LODTYPES_DEPTH_SLOD4", "PRI_REQUIRED", "PRI_OPTIONAL_HIGH", "PRI_OPTIONAL_MEDIUM",
    "PRI_OPTIONAL_LOW", "ASSET_TYPE_UNINITIALIZED", "ASSET_TYPE_FRAGMENT",
    "ASSET_TYPE_DRAWABLE", "ASSET_TYPE_DRAWABLEDICTIONARY", "ASSET_TYPE_ASSETLESS",
    # --- Vehicle & Handling ---
    "CVehicleModelInfo", "CVehicleModelInfo__InitDataList", "CVehicleModelInfo__InitData",
    "CHandlingDataMgr", "CHandlingData", "CBoatHandlingData", "CFlyingHandlingData",
    "CBikeHandlingData", "CSubHandlingData", "CCarHandlingData", "CSeaPlaneHandlingData",
    "CSubmarineHandlingData", "CTrailerHandlingData", "CSpecialFlightHandlingData",
    "CVehicleMetadataMgr", "CVehicleLayoutInfo", "CVehicleSeatInfo", "CVehicleEntryPointInfo",
    "CVehicleModKit", "CVehicleKit", "CVehicleShopData", "CVehicleWeaponInfo",
    "CVehicleExplosionInfo", "CVehicleCoverBoundOffsetInfo", "CVehicleVarData",
    "handlingName", "fMass", "fInitialDragCoeff", "fDownforceModifier", "fPercentSubmerged",
    # Handling names confirmed by joaat_lit == handling PSO member hash (T051)
    "fWeaponDamageScaledToVehHealthMult", "fGearDoorFrontOpen", "fGearDoorRearOpen",
    "fGearDoorRearOpen2", "fGearDoorRearMOpen", "fGearRatios", "fPetrolConsumptionRate",
    "fUvAnimationMult", "fMiscGadgetVar", "fWheelImpactOffset", "fBodyDamageControlEffectMult",
    "fSubmergeLevelToPullHeliUnderwater", "fPropRadius", "fImpellerOffset",
    "fImpellerForceMult", "fProwRaiseMult",
    # BasePhysics names confirmed by joaat_lit == schema member / enum hash (T053)
    "CentreOfMassOffset", "InertiaMultiplier", "LinearC", "LinearV", "AngularC",
    "AngularV", "AngularV2", "fSlowSpeedGroundClearance", "fHighSpeedGroundClearance",
    "fMinGroundClearanceSpeedThreshold", "fMaxGroundClearanceSpeedThreshold",
    "HF_DONT_FORCE_GRND_CLEARANCE", "HF_DONT_RAISE_BOUNDS_AT_SPEED",
    "HF_IMPROVED_RIGHTING_FORCE", "HF_RAISE_BOUNDS_AT_SPEED",
    # Handling struct names (joaat_lit == PSO struct hash) + suspension/damage members (T054)
    "BendingPart",  # 0x2D747AC0, FlyingHandlingData BendingParts element struct (T062)
    "VerticalFlyingHandlingData",  # 0x6BBB5D79 (T058)
    "SuspensionHandlingData", "SuspensionInfo", "VehicleDamageHandlingData",
    "ChassisHandlingData", "WheelsHandlingData", "DrivetrainHandlingData", "EngineHandlingData",
    "CarHandlingData", "BikeHandlingData", "PedalBikeHandlingData", "TracksHandlingData",
    "FuelHandlingData", "AeroHandlingData", "ActiveAeroHandlingData", "InAirHandlingData",
    "LandingGearHandlingData", "WheelsDownforceHandlingData", "VehicleDifferentialInfo",
    "CEngineDamageData", "BoatHandlingData", "FlyingHandlingData", "DoorsHandlingData",
    "TrainHandlingData", "CHandlingDataList", "CHandlingEntry", "suspensionInfo",
    "SuspensionBone", "Wheels", "Layout", "fVisualLowerLimit", "fExtensionRateMin",
    "fExtensionRateMax", "fRollCentreHeight", "fBumpStopStiffness", "fBumpStopSize",
    "fVelocityResistance", "Multi", "Single", "HF_INDESTRUCTIBLE",
    # BikeHandling/FlyingHandling names, joaat_lit == handling PSO hash (T055)
    "fBurnoutTorque", "fBurnoutSpeed", "fMinBalanceLoss", "fMaxBalanceLoss",
    "fBalanceRecoveryRate", "fTurbulenceMult", "fJetBlastRadius", "fJetBlastDistance",
    "fJetBlastForceMulti", "JetBlastBones", "PlaneParts", "BendingParts", "Ailerons",
    "Elevators", "Rudders", "SpeedBrakes", "Flaps", "Wings", "WingTips", "Tail", "partBoneId",
    "wingBoneId", "fMaxOffset", "fAerodynamicDamping",
    # Drivetrain/Transmission names + enum values, joaat_lit == handling PSO hash (T052)
    "fSteeringLockInv", "fSteeringWheelTurnMult", "fSteeringWheelReturnMult",
    "fMaxSteeringWheelAngle", "fDriveBias", "fDriveBiasRear", "FrontDifferential",
    "RearDifferential", "CentreDifferential", "fBrakeBias", "fHandBrakeGripMult",
    "fBrakeSteerAssist", "fABSStrengthScale", "fABSBias", "bLinkBikeBrakes", "fTractionBias",
    "fMinimumTyreLoad", "fTyreHeatRateScale", "fWheelieTorqueScale", "fWheelMass",
    "fWheelOffset", "fRearToeBase", "fRearToeScale", "fFrontToe", "fRearToe", "WheelTyreData",
    "fPreloadStrength", "fRampStrength", "fMaxRampStrength", "fAccelerationRamp",
    "fDecelerationRamp", "bForceLocked", "bAllowLocking", "TyreName", "Axles", "TyrePressure",
    "fTractionPeak", "fTractionSliding", "fRoadTractionPeak", "fRoadTractionSliding",
    "fOffRoadTractionPeak", "fOffRoadTractionSliding", "SteeringBone", "CamberBone", "HubBone",
    "BrakeDiscBone", "fSteerAngleScale", "RimOffsetBone", "WidthControlBone",
    "fDrivetrainInputInertia", "fDrivetrainOutputInertia", "nEngineCouplingType",
    "fFrictionClutchSlipStrength", "fFrictionClutchStickStrength", "fClutchSpeedSlow",
    "fClutchSpeedFast", "fClutchDelay", "fClutchSlipRatioMax", "fShiftDelay", "fUpShiftDelay",
    "fDownShiftDelay", "fGearboxMaxSpeed", "fReverseThrottleMult", "fSpeedLimiter",
    "fReverseSpeedLimiter", "bElectric", "fFinalDriveRatio", "HF_STEER_REARWHEELS",
    "HF_HANDBRAKE_REARWHEELSTEER", "HF_STEER_ALL_WHEELS", "HF_STEER_NO_WHEELS",
    "HF_NO_HANDBRAKE", "HF_EXT_WHEEL_BOUNDS_COL", "HF_ALT_EXT_WHEEL_BOUNDS_SHRINK",
    "HF_FREEWHEEL_NO_GAS", "HF_CVT", "HF_NO_REVERSE", "Fixed", "FrictionClutch", "DualClutch",
    "TorqueConverter", "FrontAxle", "MiddleAxle", "RearAxle", "AllAxles",
    "vecCentreOfMassOffset", "vecInertiaMultiplier", "fDriveBiasFront", "nInitialDriveGears",
    "fInitialDriveForce", "fDriveInertia", "fClutchChangeRateScaleUpShift",
    "fClutchChangeRateScaleDownShift", "fInitialDriveMaxFlatVel", "fBrakeForce",
    "fBrakeBiasFront", "fHandBrakeForce", "fSteeringLock", "fTractionCurveMax",
    "fTractionCurveMin", "fTractionCurveLateral", "fTractionSpringDeltaMax",
    "fLowSpeedTractionLossMult", "fCamberStiffnesss", "fTractionBiasFront",
    "fTractionLossMult", "fSuspensionForce", "fSuspensionCompDamp", "fSuspensionReboundDamp",
    "fSuspensionUpperLimit", "fSuspensionLowerLimit", "fSuspensionRaise",
    "fSuspensionBiasFront", "fAntiRollBarForce", "fAntiRollBarBiasFront",
    "fRollCentreHeightFront", "fRollCentreHeightRear", "fCollisionDamageMult",
    "fWeaponDamageMult", "fDeformationDamageMult", "fEngineDamageMult",
    "fPetrolTankVolume", "fOilVolume", "fSeatOffsetDistX", "fSeatOffsetDistY",
    "fSeatOffsetDistZ", "nMonetaryValue", "strModelFlags", "strHandlingFlags",
    "strDamageFlags", "AIHandling", "SubHandlingData", "fMaxSpeed", "fThrust",
    "fThrustFallOff", "fThrustVectoring", "fYawMult", "fYawStabilise", "fSideSlipMult",
    "fRollMult", "fRollStabilise", "fPitchMult", "fPitchStabilise", "fFormLiftMult",
    "fAttackLiftMult", "fAttackDiveMult", "fGearDownDragV", "fGearDownLiftMult",
    "fWindMult", "fMoveRes", "vecTurnRes", "vecSpeedRes", "fLeanFwdCOMMult",
    "fLeanFwdForceMult", "fLeanBakCOMMult", "fLeanBakForceMult", "fMaxBankAngle",
    "fFullAnimAngle", "fDesLeanReturnFrac", "fStickLeanMult", "fBrakingStabilityMult",
    "fInAirSteerMult", "fWheelieBalancePoint", "fStoppieBalancePoint", "fWheelieSteerMult",
    "fRearBalanceMult", "fFrontBalanceMult", "fBikeGroundSideFrictionMult",
    "fBikeWheelGroundSideFrictionMult", "fBikeOnStandLeanAngle", "fBikeOnStandSteerAngle",
    "fJumpForce", "fBoxFrontMult", "fBoxRearMult", "fBoxSideMult", "fSampleTop",
    "fSampleBottom", "fAquaplaneForce", "fAquaplanePushWaterMult", "fAquaplanePushWaterCap",
    "fAquaplanePushWaterApply", "fRudderForce", "fRudderOffsetSubmerge",
    "fRudderOffsetForce", "fRudderOffsetForceZMult", "fWaveAudioMult", "vecMoveResistance",
    "fBackEndPopUpCarImpulseMult", "fBackEndPopUpBuildingImpulseMult",
    "fBackEndPopUpMaxDeltaSpeed", "fCamberFront", "fCamberRear", "fCastor", "fToeFront",
    "fToeRear", "fEngineResistance", "fPopUpLightRotation", "fDownforceScale",
    "modelName", "handlingId", "gameName", "vehicleMakeName", "audioNameHash",
    "vehicleClass", "layout", "InitDatas", "txdRelationships", "HandlingData",
    # --- Ped / AI / Combat / Dispatch / Witnesses ---
    "CPedModelInfo", "CPedModelInfo__InitDataList", "CPedModelInfo__InitData",
    "CPedMetadataMgr", "CPedPerceptionInfo", "CPedPersonality", "CPedPersonalityDataList",
    "CPedTaskSpecificData", "CPedInventoryLoadOut", "CPedHealthMetaInfo", "CPedAccuracyInfo",
    "CPedMotionData", "CPedCapsuleInfo", "CPedBoundsInfo", "CCombatBehaviour",
    "CCombatInfoMgr", "CRelationshipData", "CRelationshipGroup", "CScenarioInfo",
    "CScenarioInfoManager", "CAmbientModelSets", "CPopGroupList", "CPopCycle",
    "CDispatchData", "CWantedResponse", "CCrimeInformation", "CTaskDataInfo",
    "Witnesses__Informations", "Witnesses::Informations",
    # --- Weapons / Explosions / Pickups ---
    "CWeaponInfoBlob", "CWeaponInfo", "CAmmoInfo", "CItemInfo", "CWeaponComponentInfo",
    "CWeaponAnimationsSets", "CExplosionInfoManager", "CExplosionTagData",
    "CPickupDataManager", "CPickupData", "CLoadOutInfo",
    # --- Camera / Tuning / Config / Audio / Anim / Script ---
    "camMetadataStore", "camBaseObjectMetadata", "camFollowPedCameraMetadata",
    "camFollowVehicleCameraMetadata", "camAimCameraMetadata", "camShakeMetadata",
    "CGameConfig", "CTuningFile", "CTunableData", "CClipSetManager", "CClipSet",
    "CClipItem", "CExpressionSets", "CExpressionSet", "CMoveNetworkDef",
    "CDataFileMgr", "CDataFileMgr__ContentChangeSetDef", "CDataFileMgr__ContentDef",
    "CVisualSettings", "CWeatherType", "CTimeCycle", "CWaterTune",
    # Common PascalCase / camelCase RAGE PSO field names
    "Name", "Flags", "Version", "Type", "Id", "Hash", "Index", "Count", "Items", "Data",
    "Entries", "Values", "List", "Map", "Key", "Item", "Value", "Parent", "Children",
    "Position", "Rotation", "Scale", "Offset", "Min", "Max", "Radius", "Range", "Distance",
    "Duration", "Speed", "Weight", "Priority", "Enabled", "Active", "Default", "Color",
    "Colour", "Alpha", "Intensity", "Damage", "Health", "Mass", "Time", "Delay", "Rate",
    "Angle", "Pitch", "Yaw", "Roll", "Fov", "NearClip", "FarClip", "MinDistance",
    "MaxDistance", "InterpolationType", "Vec3V", "Components", "Extensions", "Modifiers",
    "Overrides", "Metadata", "Condition", "Conditions", "Action", "Actions", "Event",
    "Events", "State", "States", "Transition", "Transitions", "Parameters", "Properties",
    "Attributes", "Settings", "Group", "Category", "Tag", "Tags", "ClipSet", "TaskHash",
    "Variation", "Variations", "Labels", "ModelSet", "Exceptions", "Chance", "Chances",
    "Options", "Profiles", "Config", "ConfigFlags", "CombatInfo", "Personality",
    "RelationshipGroup", "BehaviourFlags", "BehaviorFlags", "Behaviours", "Categories",
    "Entity", "DefaultRange", "DamageTypes", "BleedoutType", "CriticalChance", "Depth",
    "Length", "Width", "Height", "Ratio", "Spread", "Strength", "Texture", "DecayRate",
    "Disable", "Any", "None", "DEFAULT", "V1", "V2",
    # AWC chunk tag names
    "data", "seektable", "format", "peak", "markers", "loudness", "animation",
    "streamformat", "granulargrains", "granularloops", "mid", "gesture", "lipsync",
    "events", "metadata", "speech", "dialogue", "sfx", "music", "ambience", "radio",
)


# ---------------------------------------------------------------------------
# Hash Table & Dynamic Harvester
# ---------------------------------------------------------------------------

class HashDatabase:
    """In-memory lookup tables for all verified RAGE 9 hash functions."""

    def __init__(self) -> None:
        self.lit32: Dict[int, str] = {}
        self.low32: Dict[int, str] = {}
        self.awc29: Dict[int, str] = {}
        self.hash64: Dict[int, str] = {}
        self.lit64: Dict[int, str] = {}
        self.sources: Dict[str, int] = {}
        self.all_strings: Set[str] = set()

    def add_strings(self, strings: Iterable[str], source_name: str, index_64: bool = True) -> int:
        added = 0
        for s in strings:
            if not s or len(s) > 160:
                continue
            if s in self.all_strings:
                continue
            self.all_strings.add(s)
            added += 1
            hl = joaat_lit(s)
            self.lit32.setdefault(hl, s)
            lo = joaat_lower(s)
            self.low32.setdefault(lo, s)
            self.awc29.setdefault(lo & 0x1FFFFFFF, s)
            if index_64:
                h64 = at_hash64(s)
                self.hash64.setdefault(h64, s)
                hl64 = at_literal_hash64(s)
                self.lit64.setdefault(hl64, s)
        self.sources[source_name] = self.sources.get(source_name, 0) + added
        return added

    def load_standard_vocab(self) -> int:
        expanded: Set[str] = set(STANDARD_RAGE_VOCAB)
        for w in STANDARD_RAGE_VOCAB:
            if "__" in w:
                expanded.add(w.replace("__", "::"))
            elif "::" in w:
                expanded.add(w.replace("::", "__"))
        return self.add_strings(expanded, "standard_rage_vocab")

    def load_name_tsv(self, path: str, source_name: str = "ttdb_texture_names") -> int:
        """Add atHash64 -> name rows from a name TSV whose header has `hash64` and `name` columns
        (tools/data/ttdb_texture_names.tsv). Rows are taken as listed (that file is verified by
        `ttpf_inspect.py names`); only the 64-bit table is filled. Returns rows added."""
        added = 0
        with open(path, "r", encoding="utf-8") as f:
            head = f.readline().rstrip("\r\n").split("\t")
            jk, jn = head.index("hash64"), head.index("name")
            for line in f:
                c = line.rstrip("\r\n").split("\t")
                if len(c) <= max(jk, jn):
                    continue
                k = int(c[jk], 16)
                if k not in self.hash64:
                    self.hash64[k] = c[jn]
                    added += 1
        self.sources[source_name] = self.sources.get(source_name, 0) + added
        return added

    def resolve_lit32(self, h: int) -> Optional[str]:
        return self.lit32.get(h)

    def resolve_low32(self, h: int) -> Optional[str]:
        return self.low32.get(h)

    def resolve_any32(self, h: int) -> Optional[Tuple[str, str]]:
        if h in self.lit32:
            return self.lit32[h], "atLiteralStringHash"
        if h in self.low32:
            return self.low32[h], "atStringHash"
        return None

    def resolve_hash64(self, h: int) -> Optional[str]:
        return self.hash64.get(h) or self.lit64.get(h)

    def resolve_awc29(self, h29: int) -> Optional[str]:
        return self.awc29.get(h29 & 0x1FFFFFFF)

    def save_cache(self, cache_path: str) -> None:
        gta6_paths.ensure_parent_dir(cache_path)
        payload = {
            "sources": self.sources,
            "strings": sorted(self.all_strings),
        }
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(payload, f)

    def load_cache(self, cache_path: str, index_64: bool = True) -> int:
        with open(cache_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        self.sources.update(payload.get("sources", {}))
        return self.add_strings(payload.get("strings", []), "cache", index_64=index_64)


# Resolved ETPF (.ttpf) texture names: names and keys only, verified against the game (docs/ttpf_rds5_etpf.md).
TEXTURE_NAMES_TSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ttdb_texture_names.tsv")


def default_cache_path() -> str:
    """D:\\GTA6-work\\hash_resolver\\gta6_hash_cache.json (outside the repo and game dir)."""
    return gta6_paths.default_out_dir("hash_resolver", "gta6_hash_cache.json")


# --- Archive Harvesters ---

_RE_XML_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_:.-]{1,96}")
_RE_XML_PATH = re.compile(r"[A-Za-z0-9_/.:$\\-]{3,128}")
_RE_CSTR_ASCII = re.compile(rb"[a-zA-Z_][a-zA-Z0-9_@.-]{3,80}\x00")
_RE_DRAWABLE = re.compile(rb"[a-zA-Z0-9_-]{3,72}\.#(?:dr|dd|ft|bn|td)\x00")


def _extract_path_variants(token: str, out: Set[str]) -> None:
    out.add(token)
    norm = token.replace("\\", "/")
    if "/" in norm:
        out.add(norm)
        base = norm.rsplit("/", 1)[-1]
        if base:
            out.add(base)
            if "." in base:
                stem = base.split(".", 1)[0]
                if stem:
                    out.add(stem)
    elif "." in token and not token.startswith("."):
        stem = token.split(".", 1)[0]
        if len(stem) >= 2:
            out.add(stem)


def harvest_xml_rpf(rpf_path: str, max_mb: int = 0) -> Set[str]:
    """Harvest XML tags, attributes, values, VFS paths, and basenames from zlib XMLs in an RPF9."""
    out: Set[str] = set()
    if not os.path.isfile(rpf_path):
        return out
    sz = os.path.getsize(rpf_path)
    read_len = min(sz, max_mb * 1024 * 1024) if max_mb > 0 else sz
    with open(rpf_path, "rb") as f:
        data = f.read(read_len)

    pos = 0
    n = len(data)
    while pos < n:
        idx = data.find(b"\x78\xda", pos)
        if idx == -1:
            break
        pos = idx + 2
        try:
            d = zlib.decompressobj()
            chunk = d.decompress(data[idx : min(n, idx + 262144)])
            if not d.eof or len(chunk) < 16:
                continue
        except Exception:
            continue
        if b"<?xml" in chunk[:64] or (b"<" in chunk[:128] and b">" in chunk[:256]):
            txt = chunk.decode("utf-8", errors="ignore")
            for m in _RE_XML_IDENT.findall(txt):
                out.add(m)
                if "__" in m:
                    out.add(m.replace("__", "::"))
                    for part in m.split("__"):
                        if len(part) >= 2:
                            out.add(part)
            for m in _RE_XML_PATH.findall(txt):
                if "/" in m or "\\" in m or "." in m:
                    _extract_path_variants(m, out)
    return out


def harvest_pso_strings_rpf(rpf_path: str, max_mb: int = 0) -> Set[str]:
    """Harvest plaintext strings from PSO 0x10 char blocks in an RPF9."""
    out: Set[str] = set()
    if not os.path.isfile(rpf_path):
        return out
    for _off, raw in pso_decode.iter_rpf_psos(rpf_path, max_mb=max_mb, limit=0):
        try:
            pso = pso_decode.parse_pso_bytes(raw)
        except Exception:
            continue
        for blk in pso.blocks.values():
            if blk.struct_hash == 0x10:
                for piece in blk.data.split(b"\x00"):
                    if 2 <= len(piece) <= 128 and all(32 <= b < 127 for b in piece):
                        _extract_path_variants(piece.decode("ascii"), out)
    return out


def harvest_shaders_rpf(rpf_path: str, max_mb: int = 64) -> Set[str]:
    """Harvest shader/entry-point/parameter names from shaders.rpf."""
    out: Set[str] = set()
    if not os.path.isfile(rpf_path):
        return out
    sz = os.path.getsize(rpf_path)
    read_len = min(sz, max_mb * 1024 * 1024) if max_mb > 0 else sz
    with open(rpf_path, "rb") as f:
        data = f.read(read_len)
    for m in _RE_CSTR_ASCII.findall(data):
        s = m[:-1].decode("ascii")
        if 3 <= len(s) <= 80:
            out.add(s)
            if s.endswith("_Wrapped"):
                base = s[:-8]
                out.add(base)
                parts = base.rsplit("_", 1)
                if len(parts) == 2 and len(parts[1]) == 8:
                    out.add(parts[0])
    return out


def harvest_textures_rpf(rpf_path: str, max_mb: int = 200) -> Set[str]:
    """Harvest texture names from YTD virtual segments in textures.rpf."""
    out: Set[str] = set()
    if not os.path.isfile(rpf_path):
        return out
    sz = os.path.getsize(rpf_path)
    read_len = min(sz, max_mb * 1024 * 1024) if max_mb > 0 else sz
    with open(rpf_path, "rb") as f:
        data = f.read(read_len)
    for off in range(0, len(data) - 32, 0x1000):
        if data[off : off + 16] == b"\x00" * 16 and data[off + 16 : off + 18] == b"\x78\xda":
            try:
                virt = zlib.decompressobj().decompress(data[off + 16 : off + 16 + 131072])
            except Exception:
                continue
            for m in _RE_CSTR_ASCII.findall(virt):
                s = m[:-1].decode("ascii")
                if 3 <= len(s) <= 80:
                    out.add(s)
    return out


def harvest_anim_rpf(rpf_path: str, regions: int = 40, region_kb: int = 512) -> Set[str]:
    """Harvest crClipDictionary / clip names from sampled regions of anim.rpf."""
    out: Set[str] = set()
    if not os.path.isfile(rpf_path):
        return out
    sz = os.path.getsize(rpf_path)
    with open(rpf_path, "rb") as f:
        for r in range(regions):
            # Skip first 10% (0DRP metadata) where clip dicts are sparser, include 10..99%
            frac = 0.10 + 0.89 * (r / max(1, regions - 1))
            off = int(sz * frac) & ~0xFFF
            f.seek(off)
            buf = f.read(region_kb * 1024)
            for rel in range(0, len(buf) - 32, 0x1000):
                if buf[rel : rel + 16] == b"\x00" * 16 and buf[rel + 16 : rel + 18] == b"\x78\xda":
                    try:
                        virt = zlib.decompressobj().decompress(buf[rel + 16 : rel + 16 + 65536])
                    except Exception:
                        continue
                    for m in _RE_CSTR_ASCII.findall(virt):
                        s = m[:-1].decode("ascii")
                        if 4 <= len(s) <= 96 and ("@" in s or "_" in s):
                            out.add(s)
                            if "@" in s:
                                for part in s.split("@"):
                                    if len(part) >= 3:
                                        out.add(part)
    return out


def harvest_drawables_rpf(rpf_path: str, regions: int = 80, region_kb: int = 512) -> Set[str]:
    """Harvest drawable/fragment/bound names (.#dr, .#dd, .#ft, .#bn, .#td) from levels.rpf or pack RPFs."""
    out: Set[str] = set()
    if not os.path.isfile(rpf_path):
        return out
    sz = os.path.getsize(rpf_path)
    with open(rpf_path, "rb") as f:
        for r in range(regions):
            off = int(sz * (r / max(1, regions))) & ~0xFFF
            f.seek(off)
            buf = f.read(region_kb * 1024)
            for rel in range(0, len(buf) - 32, 0x1000):
                if buf[rel : rel + 16] == b"\x00" * 16 and buf[rel + 16 : rel + 18] == b"\x78\xda":
                    try:
                        virt = zlib.decompressobj().decompress(buf[rel + 16 : rel + 16 + 65536])
                    except Exception:
                        continue
                    for m in _RE_DRAWABLE.findall(virt):
                        s = m[:-1].decode("ascii")
                        out.add(s)
                        out.add(s.split(".#", 1)[0])
    return out


def harvest_game_dir(game_dir: str, db: HashDatabase, index_64: bool = True, fast: bool = False) -> Dict[str, int]:
    """Dynamically harvest plaintext identifiers across GTA VI archives into `db`."""
    stats: Dict[str, int] = {}
    stats["standard_rage_vocab"] = db.load_standard_vocab()

    xml_targets = [
        ("common.rpf", os.path.join(game_dir, "common.rpf"), 0),
        ("story000_bvh4.rpf", os.path.join(game_dir, "pack", "story000_bvh4", "story000_bvh4.rpf"), 0),
        ("core_licenses_data.rpf", os.path.join(game_dir, "pack", "core_licenses", "core_licenses_data.rpf"), 0),
    ]
    for label, path, max_mb in xml_targets:
        if os.path.isfile(path):
            s = harvest_xml_rpf(path, max_mb=max_mb)
            stats[f"xml:{label}"] = db.add_strings(s, f"xml:{label}", index_64=index_64)

    data_rpf = os.path.join(game_dir, "data.rpf")
    if os.path.isfile(data_rpf):
        s = harvest_pso_strings_rpf(data_rpf, max_mb=128 if fast else 0)
        stats["pso_str:data.rpf"] = db.add_strings(s, "pso_str:data.rpf", index_64=index_64)

    shaders_rpf = os.path.join(game_dir, "shaders.rpf")
    if os.path.isfile(shaders_rpf):
        s = harvest_shaders_rpf(shaders_rpf, max_mb=16 if fast else 64)
        stats["shaders:shaders.rpf"] = db.add_strings(s, "shaders:shaders.rpf", index_64=index_64)

    textures_rpf = os.path.join(game_dir, "textures.rpf")
    if os.path.isfile(textures_rpf):
        s = harvest_textures_rpf(textures_rpf, max_mb=64 if fast else 200)
        stats["textures:textures.rpf"] = db.add_strings(s, "textures:textures.rpf", index_64=index_64)

    anim_rpf = os.path.join(game_dir, "anim.rpf")
    if os.path.isfile(anim_rpf):
        s = harvest_anim_rpf(anim_rpf, regions=16 if fast else 40, region_kb=256 if fast else 512)
        stats["anim:anim.rpf"] = db.add_strings(s, "anim:anim.rpf", index_64=index_64)

    levels_rpf = os.path.join(game_dir, "levels.rpf")
    if os.path.isfile(levels_rpf):
        s = harvest_drawables_rpf(levels_rpf, regions=32 if fast else 80, region_kb=256 if fast else 512)
        stats["drawables:levels.rpf"] = db.add_strings(s, "drawables:levels.rpf", index_64=index_64)

    minigame_rpf = os.path.join(game_dir, "pack", "shared_minigame000", "shared_minigame000.rpf")
    if os.path.isfile(minigame_rpf):
        s = harvest_drawables_rpf(minigame_rpf, regions=24 if fast else 64, region_kb=256 if fast else 512)
        stats["drawables:shared_minigame000.rpf"] = db.add_strings(
            s, "drawables:shared_minigame000.rpf", index_64=index_64
        )

    exe_path = os.path.join(game_dir, "game_scarlett_master.exe")
    if os.path.isfile(exe_path):
        import exe_inspect

        s = exe_inspect.harvest_exe_identifiers(exe_path)
        stats["exe_rdata:game_scarlett_master.exe"] = db.add_strings(
            s, "exe_rdata:game_scarlett_master.exe", index_64=index_64
        )

    return stats


def load_or_harvest_db(game_dir: str, cache_path: Optional[str], use_cache: bool, fast: bool = False) -> HashDatabase:
    db = HashDatabase()
    cpath = cache_path or default_cache_path()
    if use_cache and os.path.isfile(cpath):
        db.load_standard_vocab()
        db.load_cache(cpath, index_64=True)
    else:
        harvest_game_dir(game_dir, db, index_64=True, fast=fast)
    if os.path.isfile(TEXTURE_NAMES_TSV):
        db.load_name_tsv(TEXTURE_NAMES_TSV)
    return db


# ---------------------------------------------------------------------------
# Multi-chunk PSIN & 0DRP Readers
# ---------------------------------------------------------------------------

def reassemble_pso_at(data: bytes, start_idx: int, max_chunks: int = 128) -> Tuple[Optional[pso_decode.PsoFile], int]:
    """Reassemble a single- or multi-chunk RAGE 9 PSIN PSO starting at zlib stream `start_idx`."""
    n = len(data)
    parts: List[bytes] = []
    cur = start_idx
    for ch in range(max_chunks):
        if cur + 2 > n:
            break
        if data[cur : cur + 2] == b"\x78\xda":
            try:
                d = zlib.decompressobj()
                win = data[cur : min(n, cur + 262144)]
                out = d.decompress(win)
                if not d.eof or not out:
                    break
                comp = len(win) - len(d.unused_data)
            except Exception:
                break
            if ch == 0 and out[:4] != b"PSIN":
                return None, start_idx + 2
            parts.append(out)
            cur = (cur + comp + 15) & ~15
            if len(out) >= 20 and b"CHKS" in out[-24:]:
                try:
                    return pso_decode.parse_pso_bytes(b"".join(parts)), cur
                except Exception:
                    pass
            if len(out) < 65536:
                try:
                    return pso_decode.parse_pso_bytes(b"".join(parts)), cur
                except Exception:
                    break
        else:
            tail = data[cur : min(n, cur + 65536)]
            cp = tail.find(b"CHKS")
            if cp != -1 and cp + 20 <= len(tail):
                decl_sz = struct.unpack_from(">I", tail, cp + 8)[0]
                if sum(len(p) for p in parts) + cp + 20 == decl_sz:
                    parts.append(tail[: cp + 20])
                    try:
                        return pso_decode.parse_pso_bytes(b"".join(parts)), (cur + cp + 20 + 15) & ~15
                    except Exception:
                        pass
            if cur + 65536 + 2 <= n and data[cur + 65536 : cur + 65538] == b"\x78\xda":
                parts.append(data[cur : cur + 65536])
                cur += 65536
                continue
            break
    return None, start_idx + 2


def read_0drp_virtual(f, base: int, max_chunks: int = 64) -> Optional[bytes]:
    """Read full virtual segment of a RAGE 9 0DRP (PRD0) RSC resource at `base`."""
    f.seek(base)
    if f.read(16) != b"\x00" * 16:
        return None
    cur = base + 16
    out = bytearray()
    for _ in range(max_chunks):
        f.seek(cur)
        if f.read(2) != b"\x78\xda":
            break
        f.seek(cur)
        raw = f.read(2 * 1024 * 1024)
        d = zlib.decompressobj()
        try:
            part = d.decompress(raw)
        except Exception:
            break
        if not d.eof:
            break
        out.extend(part)
        comp = len(raw) - len(d.unused_data)
        cur = (cur + comp + 15) & ~15
        if len(part) < 65536:
            break
    if len(out) < 0x50 or out[0x10:0x14] != b"0DRP":
        return None
    return bytes(out)


def parse_0drp_schema(virt: bytes) -> Optional[dict]:
    """Parse 0DRP (PRD0) struct schemas, enum schemas, and instance table from a virtual segment."""
    if len(virt) < 0x50 or virt[0x10:0x14] != b"0DRP":
        return None
    ver = struct.unpack_from("<I", virt, 0x14)[0]
    root_id = struct.unpack_from("<Q", virt, 0x20)[0]
    tp, ep, ip, _rp = struct.unpack_from("<4Q", virt, 0x28)
    nt, ne, ni, _nx = struct.unpack_from("<4H", virt, 0x48)

    structs = []
    if (tp >> 28) == 5:
        toff = tp & 0x0FFFFFFF
        for i in range(nt):
            if toff + (i + 1) * 32 > len(virt):
                break
            sh, ssig, sflg, mptr, ssz, _sunk, nmem = struct.unpack_from("<IIQQIHH", virt, toff + i * 32)
            members = []
            if (mptr >> 28) == 5:
                moff = mptr & 0x0FFFFFFF
                for j in range(nmem):
                    if moff + (j + 1) * 16 > len(virt):
                        break
                    mh, off_f, tid, sub, mflg, ref = struct.unpack_from("<IIBBHI", virt, moff + j * 16)
                    members.append(pso_decode.PsoMemberDef(j, mh, off_f, tid, sub, mflg, ref))
            structs.append(pso_decode.PsoStructDef(sh, ssig, sflg, ssz, 0, members))

    enums = []
    if (ep >> 28) == 5:
        eoff = ep & 0x0FFFFFFF
        for i in range(ne):
            if eoff + (i + 1) * 24 > len(virt):
                break
            eh, esig, vptr, nval, _pad = struct.unpack_from("<IIQII", virt, eoff + i * 24)
            ed = pso_decode.PsoEnumDef(eh, esig)
            if (vptr >> 28) == 5:
                voff = vptr & 0x0FFFFFFF
                for j in range(nval):
                    if voff + (j + 1) * 16 > len(virt):
                        break
                    v_i64, vh, _vpad = struct.unpack_from("<qII", virt, voff + j * 16)
                    ed.values.append((v_i64, vh))
                    ed.value_to_hash.setdefault(v_i64, vh)
            enums.append(ed)

    root_hash = 0
    instances = []
    if (ip >> 28) == 5:
        ioff = ip & 0x0FFFFFFF
        for i in range(ni):
            if ioff + (i + 1) * 16 > len(virt):
                break
            sh, bsz, dptr = struct.unpack_from("<IIQ", virt, ioff + i * 16)
            instances.append((i + 1, sh, bsz, dptr & 0x0FFFFFFF if (dptr >> 28) == 5 else -1))
        rbid = root_id & 0xFFFFF
        if 1 <= rbid <= len(instances):
            root_hash = instances[rbid - 1][1]

    return {
        "version": ver,
        "root_id": root_id,
        "root_hash": root_hash,
        "structs": structs,
        "enums": enums,
        "instances": instances,
        "virt": virt,
    }


# ---------------------------------------------------------------------------
# Subcommand: harvest
# ---------------------------------------------------------------------------

def cmd_harvest(args: argparse.Namespace) -> int:
    db = HashDatabase()
    stats = harvest_game_dir(args.game_dir, db, index_64=True, fast=args.fast)
    cpath = args.cache or default_cache_path()
    if not args.no_save:
        db.save_cache(cpath)

    print(f"=== RAGE 9 Hash Harvester ({args.game_dir}) ===")
    for k, v in stats.items():
        print(f"  {k:36s}: +{v:7,d} unique strings")
    print(f"\n  Total unique strings : {len(db.all_strings):,}")
    print(f"  atLiteralStringHash  : {len(db.lit32):,} unique 32-bit hashes")
    print(f"  atStringHash         : {len(db.low32):,} unique 32-bit hashes")
    print(f"  AWC 29-bit stream ID : {len(db.awc29):,} unique 29-bit hashes")
    print(f"  atHash64 (Murmur3)   : {len(db.hash64):,} unique 64-bit hashes")
    if not args.no_save:
        print(f"  Saved cache          : {cpath} ({os.path.getsize(cpath):,} B)")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: resolve-pso
# ---------------------------------------------------------------------------

def _fmt_rate(hit: int, total: int) -> str:
    pct = 100.0 * hit / total if total else 0.0
    return f"{hit:,}/{total:,} ({pct:.1f}%)"


def _dump_struct_schema(sd: pso_decode.PsoStructDef, db: HashDatabase) -> None:
    sname = db.resolve_lit32(sd.name_hash) or f"0x{sd.name_hash:08X}"
    print(f"  STRUCT {sname} (0x{sd.name_hash:08X}) size={sd.size} members={len(sd.members)}")
    for m in sd.members:
        if m.name_hash == 0x100:
            continue
        mname = db.resolve_lit32(m.name_hash) or f"0x{m.name_hash:08X}"
        tname = pso_decode.PSO_TYPES.get(m.type_id, f"0x{m.type_id:02X}")
        rname = db.resolve_lit32(m.referent_hash) if m.referent_hash > 0x1000 else None
        ref_str = rname or (f"0x{m.referent_hash:08X}" if m.referent_hash > 0x1000 else str(m.referent_hash))
        print(f"    +0x{m.offset:03X}  {mname:34s}  {tname:18s}  sub=0x{m.sub_type:02X}  ref={ref_str}")


def cmd_resolve_pso(args: argparse.Namespace) -> int:
    db = load_or_harvest_db(args.game_dir, args.cache, use_cache=not args.no_cache, fast=args.fast)
    rpf = args.rpf

    # Single-offset inspection mode (supports both PSIN and 0DRP!)
    if args.offset is not None:
        off = int(args.offset, 0)
        with open(rpf, "rb") as f:
            f.seek(off)
            head = f.read(32)
        if head[:16] == b"\x00" * 16 and head[16:18] == b"\x78\xda":
            with open(rpf, "rb") as f:
                virt = read_0drp_virtual(f, off)
            if not virt:
                print(f"Failed to read 0DRP at 0x{off:X}", file=sys.stderr)
                return 1
            parsed = parse_0drp_schema(virt)
            rh = parsed["root_hash"]
            print(f"=== Resolved 0DRP @ 0x{off:X} in {os.path.basename(rpf)} (virt={len(virt):,} B) ===")
            print(f"  Root   : {db.resolve_lit32(rh) or f'0x{rh:08X}'} (0x{rh:08X})")
            print(f"  Counts : structs={len(parsed['structs'])}, enums={len(parsed['enums'])}, instances={len(parsed['instances'])}")
            s_hit = sum(1 for sd in parsed["structs"] if sd.name_hash in db.lit32)
            m_tot = sum(1 for sd in parsed["structs"] for m in sd.members if m.name_hash > 0x1000)
            m_hit = sum(1 for sd in parsed["structs"] for m in sd.members if m.name_hash in db.lit32)
            print(f"  Hits   : structs={_fmt_rate(s_hit, len(parsed['structs']))}, members={_fmt_rate(m_hit, m_tot)}")
            if args.dump_schema:
                for sd in parsed["structs"][: args.limit]:
                    _dump_struct_schema(sd, db)
            return 0
        else:
            with open(rpf, "rb") as f:
                f.seek(off)
                chunk = f.read(8 * 1024 * 1024)
            pso, _ = reassemble_pso_at(chunk, 0)
            if pso is None:
                print(f"Failed to parse PSIN PSO at 0x{off:X}", file=sys.stderr)
                return 1
            rbid, _ = pso_decode.decode_struct_id(pso.root_id)
            rh = pso.blocks[rbid].struct_hash if rbid in pso.blocks else 0
            print(f"=== Resolved PSIN PSO @ 0x{off:X} in {os.path.basename(rpf)} ({pso.total_size:,} B) ===")
            print(f"  Root   : {db.resolve_lit32(rh) or f'0x{rh:08X}'} (0x{rh:08X})")
            print(f"  Counts : structs={pso.num_structs}, enums={pso.num_enums}, blocks={pso.num_blocks}")
            s_tot = sum(1 for sd in pso.struct_list if sd.name_hash > 0x1000)
            s_hit = sum(1 for sd in pso.struct_list if sd.name_hash in db.lit32)
            m_tot = sum(1 for sd in pso.struct_list for m in sd.members if m.name_hash > 0x1000)
            m_hit = sum(1 for sd in pso.struct_list for m in sd.members if m.name_hash in db.lit32)
            e_tot = len(pso.enum_list)
            e_hit = sum(1 for ed in pso.enum_list if ed.name_hash in db.lit32)
            ev_tot = sum(len(ed.values) for ed in pso.enum_list)
            ev_hit = sum(1 for ed in pso.enum_list for _, vh in ed.values if vh in db.lit32)
            print(f"  Hits   : structs={_fmt_rate(s_hit, s_tot)}, members={_fmt_rate(m_hit, m_tot)}, enums={_fmt_rate(e_hit, e_tot)}, enum_vals={_fmt_rate(ev_hit, ev_tot)}")
            if args.dump_schema:
                for sd in pso.struct_list[: args.limit]:
                    _dump_struct_schema(sd, db)
            return 0

    # Archive-wide scan mode
    s_hashes: Set[int] = set()
    m_hashes: Set[int] = set()
    e_hashes: Set[int] = set()
    ev_hashes: Set[int] = set()
    val32_hashes: Set[int] = set()
    val64_hashes: Set[int] = set()
    roots: Counter = Counter()
    pso_count = 0
    drp_count = 0

    fsize = os.path.getsize(rpf)
    if args.mode in ("auto", "psin") and fsize <= 600 * 1024 * 1024:
        with open(rpf, "rb") as f:
            data = f.read(min(fsize, args.max_mb * 1024 * 1024) if args.max_mb > 0 else fsize)
        pos = 0
        n = len(data)
        while pos < n:
            idx = data.find(b"\x78\xda", pos)
            if idx == -1:
                break
            pso, next_pos = reassemble_pso_at(data, idx)
            if pso is not None:
                pso_count += 1
                rbid, _ = pso_decode.decode_struct_id(pso.root_id)
                rh = pso.blocks[rbid].struct_hash if rbid in pso.blocks else 0
                roots[rh] += 1
                for sd in pso.struct_list:
                    if sd.name_hash > 0x1000:
                        s_hashes.add(sd.name_hash)
                    m32 = []
                    m64 = []
                    for m in sd.members:
                        if m.name_hash > 0x1000:
                            m_hashes.add(m.name_hash)
                        if m.type_id in (0x4A, 0x4D):
                            m32.append(m)
                        elif m.type_id == 0x4F:
                            m64.append(m)
                    if (m32 or m64) and sd.size > 0:
                        for blk in pso.blocks.values():
                            if blk.struct_hash == sd.name_hash:
                                for i in range(len(blk.data) // sd.size):
                                    base = i * sd.size
                                    for m in m32:
                                        v = struct.unpack_from("<I", blk.data, base + m.offset)[0]
                                        if v:
                                            val32_hashes.add(v)
                                    for m in m64:
                                        v = struct.unpack_from("<Q", blk.data, base + m.offset)[0]
                                        if v:
                                            val64_hashes.add(v)
                for ed in pso.enum_list:
                    if ed.name_hash > 0x1000:
                        e_hashes.add(ed.name_hash)
                    for _, vh in ed.values:
                        if vh > 0x1000:
                            ev_hashes.add(vh)
                pos = next_pos
                if args.limit > 0 and pso_count >= args.limit:
                    break
            else:
                pos = idx + 2

    if args.mode in ("auto", "0drp") and (fsize > 600 * 1024 * 1024 or args.mode == "0drp"):
        regions = args.sample_regions
        win_len = 1024 * 1024
        with open(rpf, "rb") as f:
            for r in range(regions):
                off = int(fsize * (r / max(1, regions))) & ~0xFFF
                f.seek(off)
                buf = f.read(win_len)
                for rel in range(0, len(buf) - 32, 0x1000):
                    if buf[rel : rel + 16] == b"\x00" * 16 and buf[rel + 16 : rel + 18] == b"\x78\xda":
                        virt = read_0drp_virtual(f, off + rel)
                        if not virt:
                            continue
                        parsed = parse_0drp_schema(virt)
                        if not parsed:
                            continue
                        drp_count += 1
                        roots[parsed["root_hash"]] += 1
                        for sd in parsed["structs"]:
                            if sd.name_hash > 0x1000:
                                s_hashes.add(sd.name_hash)
                            m32 = [m for m in sd.members if m.type_id in (0x4A, 0x4D)]
                            m64 = [m for m in sd.members if m.type_id == 0x4F]
                            for m in sd.members:
                                if m.name_hash > 0x1000:
                                    m_hashes.add(m.name_hash)
                            if (m32 or m64) and sd.size > 0:
                                for _bid, bsh, bsz, doff in parsed["instances"]:
                                    if bsh == sd.name_hash and doff >= 0 and doff + bsz <= len(virt):
                                        for i in range(bsz // sd.size):
                                            base = doff + i * sd.size
                                            for m in m32:
                                                v = struct.unpack_from("<I", virt, base + m.offset)[0]
                                                if v:
                                                    val32_hashes.add(v)
                                            for m in m64:
                                                v = struct.unpack_from("<Q", virt, base + m.offset)[0]
                                                if v:
                                                    val64_hashes.add(v)
                        for ed in parsed["enums"]:
                            if ed.name_hash > 0x1000:
                                e_hashes.add(ed.name_hash)
                            for _, vh in ed.values:
                                if vh > 0x1000:
                                    ev_hashes.add(vh)

    s_hit = sum(1 for h in s_hashes if h in db.lit32)
    m_hit = sum(1 for h in m_hashes if h in db.lit32)
    e_hit = sum(1 for h in e_hashes if h in db.lit32)
    ev_hit = sum(1 for h in ev_hashes if h in db.lit32)
    v32_hit = sum(1 for h in val32_hashes if h in db.low32 or h in db.lit32)
    v64_hit = sum(1 for h in val64_hashes if h in db.hash64 or h in db.lit64)

    print(f"=== PSO/0DRP Hash Resolution: {os.path.basename(rpf)} ===")
    print(f"  Files scanned      : PSIN={pso_count:,}, 0DRP={drp_count:,}, distinct roots={len(roots):,}")
    print(f"  LSCH structs (lit) : {_fmt_rate(s_hit, len(s_hashes))}")
    print(f"  LSCH members (lit) : {_fmt_rate(m_hit, len(m_hashes))}")
    print(f"  LENM enums   (lit) : {_fmt_rate(e_hit, len(e_hashes))}")
    print(f"  LENM values  (lit) : {_fmt_rate(ev_hit, len(ev_hashes))}")
    print(f"  0x4A/4D vals (low) : {_fmt_rate(v32_hit, len(val32_hashes))}")
    print(f"  0x4F hash64  (mm3) : {_fmt_rate(v64_hit, len(val64_hashes))}")
    print("\n  Resolved root schemas:")
    for rh, cnt in roots.most_common():
        nm = db.resolve_lit32(rh)
        if nm:
            print(f"    0x{rh:08X}  {nm:40s}  ({cnt:,}x)")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: resolve-awc
# ---------------------------------------------------------------------------

def cmd_resolve_awc(args: argparse.Namespace) -> int:
    db = load_or_harvest_db(args.game_dir, args.cache, use_cache=not args.no_cache, fast=args.fast)
    rpf = args.rpf
    fsize = os.path.getsize(rpf)

    awcs = 0
    stream_ids_29: Set[int] = set()
    extra_hashes_32: Set[int] = set()
    chunk_tags: Counter = Counter()

    with open(rpf, "rb") as f:
        if args.offset is not None:
            offsets = [(int(args.offset, 0), 1024 * 1024)]
        else:
            offsets = [
                (int(fsize * (r / max(1, args.sample_regions))) & ~0xFFF, 2 * 1024 * 1024)
                for r in range(args.sample_regions)
            ]

        for base_off, win_len in offsets:
            f.seek(base_off)
            buf = f.read(win_len)
            for rel in range(0, len(buf) - 16, 0x1000):
                if buf[rel : rel + 4] != b"ADAT":
                    continue
                hdr = awc_inspect.parse_awc_header(buf, rel)
                if not hdr:
                    continue
                awcs += 1
                for st in hdr["streams"]:
                    if st["stream_id"] != 0:
                        stream_ids_29.add(st["stream_id"])
                    if st.get("extra_hash"):
                        extra_hashes_32.add(st["extra_hash"])
                    for tag in st["chunks"]:
                        chunk_tags[tag] += 1

    tag_lut = {joaat_lower(t) & 0xFF: t for t in (
        "data", "seektable", "peak", "markers", "streamformat",
        "granulargrains", "granularloops", "format", "loudness", "animation",
    )}
    # Note: 0x76 (format), 0xB2 (loudness), 0x5C (animation_rsc8) use legacy/fixed tag IDs in RAGE 9
    s29_hits = [(h, db.resolve_awc29(h)) for h in stream_ids_29 if h in db.awc29]
    e32_hits = [(h, db.resolve_low32(h)) for h in extra_hashes_32 if h in db.low32]

    print(f"=== AWC (ADAT v1) Hash Resolution: {os.path.basename(rpf)} ===")
    print(f"  AWC containers scanned : {awcs:,}")
    print(f"  Unique 29-bit streamId : {_fmt_rate(len(s29_hits), len(stream_ids_29))}")
    print(f"  Unique 32-bit extraHash: {_fmt_rate(len(e32_hits), len(extra_hashes_32))}")
    print("\n  Chunk tags observed:")
    for tag, cnt in chunk_tags.most_common():
        known = awc_inspect.TAG_NAMES.get(tag, "unknown")
        joaat_match = tag_lut.get(tag, "-")
        print(f"    0x{tag:02X}  ({cnt:7,d}x)  spec={known:16s}  joaat_low&0xFF={joaat_match}")
    if s29_hits:
        print("\n  Sample 29-bit stream_id matches (note: 29-bit space has ~1/536M random collision rate per candidate):")
        for h, nm in s29_hits[:15]:
            print(f"    0x{h:08X} -> {nm}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: resolve-script
# ---------------------------------------------------------------------------

def cmd_resolve_script(args: argparse.Namespace) -> int:
    db = load_or_harvest_db(args.game_dir, args.cache, use_cache=not args.no_cache, fast=args.fast)
    rpf = args.rpf
    with open(rpf, "rb") as f:
        data = f.read()
    rpfs = script_inspect.find_rpf9_headers(data)

    print(f"=== Script Archive Hash Resolution: {os.path.basename(rpf)} ===")
    for idx, (start, hdr) in enumerate(rpfs[1:]):
        end = rpfs[idx + 2][0] if idx + 2 < len(rpfs) else len(data)
        buf = data[start:end]
        streams = script_inspect.scan_zlib_streams(buf)
        if not streams:
            continue
        if streams[0][2][:4] == b"PSIN":
            psos = script_inspect.reassemble_psos(buf, start)
            s_hashes, m_hashes, e_hashes, ev_hashes, v32_hashes, v64_hashes = set(), set(), set(), set(), set(), set()
            sample_psos = psos[: args.limit] if args.limit > 0 else psos
            for item in sample_psos:
                try:
                    pso = pso_decode.parse_pso_bytes(item["data"])
                except Exception:
                    continue
                for sd in pso.struct_list:
                    if sd.name_hash > 0x1000:
                        s_hashes.add(sd.name_hash)
                    for m in sd.members:
                        if m.name_hash > 0x1000:
                            m_hashes.add(m.name_hash)
                for ed in pso.enum_list:
                    if ed.name_hash > 0x1000:
                        e_hashes.add(ed.name_hash)
                    for _, vh in ed.values:
                        if vh > 0x1000:
                            ev_hashes.add(vh)
            s_hit = sum(1 for h in s_hashes if h in db.lit32)
            m_hit = sum(1 for h in m_hashes if h in db.lit32)
            e_hit = sum(1 for h in e_hashes if h in db.lit32)
            ev_hit = sum(1 for h in ev_hashes if h in db.lit32)
            print(f"\n  [Nested #{idx}] Script PSOs ({len(sample_psos):,} of {len(psos):,} scanned):")
            print(f"    LSCH structs : {_fmt_rate(s_hit, len(s_hashes))}")
            print(f"    LSCH members : {_fmt_rate(m_hit, len(m_hashes))}")
            print(f"    LENM enums   : {_fmt_rate(e_hit, len(e_hashes))}")
            print(f"    LENM values  : {_fmt_rate(ev_hit, len(ev_hashes))}")
            m_names = sorted(db.lit32[h] for h in m_hashes if h in db.lit32)
            if m_names:
                print(f"    Resolved members: {m_names[:20]}")
        else:
            blob, _nch = script_inspect.reassemble_binary_resource(buf, streams[0][0])
            og = script_inspect.parse_object_graph(blob)
            if not og:
                continue
            obj_count = struct.unpack_from("<I", blob, 0x14)[0]
            ptrs = struct.unpack_from(f"<{obj_count}Q", blob, 0x28)
            g_names: Set[int] = set()
            g_types: Set[int] = set()
            arr_keys: Set[int] = set()
            for i in range(obj_count):
                p = ptrs[i]
                nxt = ptrs[i + 1] if i + 1 < obj_count else len(blob)
                sz = nxt - p
                if sz < 16:
                    continue
                q0, q1 = struct.unpack_from("<2Q", blob, p)
                if q0 != 0:
                    g_names.add(q0 & _M32)
                    g_types.add(q1 & _M32)
                elif q1 == 0x14 and sz >= 0x30:
                    cnt, _cap, stride = struct.unpack_from("<3I", blob, p + 0x10)
                    et = struct.unpack_from("<I", blob, p + 0x28)[0]
                    if et:
                        g_types.add(et)
                    if stride == 16 and cnt <= 4096:
                        for j in range(cnt):
                            ep = p + 0x30 + j * 16
                            if ep + 16 <= nxt:
                                k = struct.unpack_from("<I", blob, ep)[0]
                                if k > 0x1000:
                                    arr_keys.add(k)
                else:
                    g_types.add(q1 & _M32)

            name_hits = sorted((h, db.low32[h]) for h in g_names if h in db.low32)
            type_hits = sorted((h, db.lit32.get(h) or db.low32.get(h)) for h in g_types if h in db.lit32 or h in db.low32)
            key_hits = sorted((h, db.low32[h]) for h in arr_keys if h in db.low32)

            print(f"\n  [Nested #{idx}] 2.70 MB Binary Object Graph ({obj_count:,} objects):")
            print(f"    Top-level names (low) : {_fmt_rate(len(name_hits), len(g_names))}")
            print(f"    Node/elem types       : {_fmt_rate(len(type_hits), len(g_types))}")
            print(f"    Array entry keys (low): {_fmt_rate(len(key_hits), len(arr_keys))}")
            if name_hits:
                print(f"    Sample top names      : {[nm for _, nm in name_hits[:20]]}")
            if key_hits:
                print(f"    Sample array keys     : {[nm for _, nm in key_hits[:15]]}")
    return 0


# ---------------------------------------------------------------------------
# Subcommand: lookup
# ---------------------------------------------------------------------------

def cmd_lookup(args: argparse.Namespace) -> int:
    need_db = any(q.lower().startswith("0x") for q in args.queries)
    db = load_or_harvest_db(args.game_dir, args.cache, use_cache=not args.no_cache, fast=args.fast) if need_db else None

    for q in args.queries:
        if q.lower().startswith("0x"):
            val = int(q, 16)
            print(f"Reverse lookup {q}:")
            if val <= _M32:
                lit = db.resolve_lit32(val)
                low = db.resolve_low32(val)
                a29 = db.resolve_awc29(val) if val <= 0x1FFFFFFF else None
                print(f"  atLiteralStringHash : {lit or '<not found>'}")
                print(f"  atStringHash (low)  : {low or '<not found>'}")
                if val <= 0x1FFFFFFF:
                    print(f"  AWC 29-bit streamId : {a29 or '<not found>'}")
            else:
                h64 = db.hash64.get(val)
                hl64 = db.lit64.get(val)
                print(f"  atHash64 (mm3 low)  : {h64 or '<not found>'}")
                print(f"  atHash64 (mm3 lit)  : {hl64 or '<not found>'}")
        else:
            print(f"Hash '{q}':")
            print(f"  atStringHash (low)        : 0x{joaat_lower(q):08X}")
            print(f"  atLiteralStringHash (lit) : 0x{joaat_lit(q):08X}")
            print(f"  AWC 29-bit stream_id      : 0x{awc_stream_id(q):08X}  (tag8=0x{joaat_lower(q) & 0xFF:02X})")
            print(f"  atHash64 (Murmur3 low h1) : 0x{at_hash64(q):016X}")
            print(f"  atHash64 (Murmur3 lit h1) : 0x{at_literal_hash64(q):016X}")
    return 0


# ---------------------------------------------------------------------------
# Main CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(
        description="RAGE 9 (GTA VI) JOAAT / MurmurHash3 Hash Harvester & Resolver"
    )
    gta6_paths.add_game_dir_arg(ap)
    ap.add_argument("--cache", default=None, metavar="PATH",
                    help=f"Path to hash cache JSON (default: {default_cache_path()})")
    ap.add_argument("--no-cache", action="store_true", help="Ignore existing cache and harvest fresh in memory")
    ap.add_argument("--fast", action="store_true", help="Use smaller sample windows for faster harvesting")

    sub = ap.add_subparsers(dest="cmd", required=True)

    p_harv = sub.add_parser("harvest", help="Dynamically harvest plaintext identifiers from GTA VI archives into the hash cache")
    p_harv.add_argument("--no-save", action="store_true", help="Do not write cache file to disk")

    p_pso = sub.add_parser("resolve-pso", help="Resolve LSCH/LENM/string hashes in RAGE 9 PSIN or 0DRP PSOs")
    p_pso.add_argument("rpf", help="Path to RPF9 archive (e.g. data.rpf, levels.rpf, script.rpf)")
    p_pso.add_argument("--offset", default=None, help="Inspect a single PSIN or 0DRP at hex/dec offset")
    p_pso.add_argument("--dump-schema", action="store_true", help="Dump resolved struct/member tables (with --offset)")
    p_pso.add_argument("--mode", choices=("auto", "psin", "0drp"), default="auto", help="Scan mode")
    p_pso.add_argument("--max-mb", type=int, default=0, help="Max MB to scan for PSIN mode (0 = full)")
    p_pso.add_argument("--sample-regions", type=int, default=80, help="Number of 1MB regions to sample for 0DRP mode")
    p_pso.add_argument("--limit", type=int, default=0, help="Limit number of PSOs or structs printed (0 = all)")

    p_awc = sub.add_parser("resolve-awc", help="Resolve AWC (ADAT) stream IDs and chunk tags in audio.rpf")
    p_awc.add_argument("rpf", help="Path to audio.rpf")
    p_awc.add_argument("--offset", default=None, help="Inspect a single AWC at hex/dec offset")
    p_awc.add_argument("--sample-regions", type=int, default=20, help="Number of 2MB regions to sample")

    p_scr = sub.add_parser("resolve-script", help="Resolve hashes in script.rpf object graph and script PSOs")
    p_scr.add_argument("rpf", help="Path to script.rpf or story000_script.rpf")
    p_scr.add_argument("--limit", type=int, default=100, help="Max script PSOs to scan (0 = all)")

    p_lkp = sub.add_parser("lookup", help="Compute hashes for strings or reverse-lookup 0x... hex hashes")
    p_lkp.add_argument("queries", nargs="+", help="Plaintext strings or 0x... hex hashes")

    args = ap.parse_args()
    if args.cmd == "harvest":
        return cmd_harvest(args)
    if args.cmd == "resolve-pso":
        return cmd_resolve_pso(args)
    if args.cmd == "resolve-awc":
        return cmd_resolve_awc(args)
    if args.cmd == "resolve-script":
        return cmd_resolve_script(args)
    if args.cmd == "lookup":
        return cmd_lookup(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
