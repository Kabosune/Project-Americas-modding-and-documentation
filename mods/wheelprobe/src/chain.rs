//! Local player -> vehicle -> the vehicle's components, as larp reads them
//! (`crates/larp-hle/src/vehicle.rs` at `d165fd6`: `vehicle_ped_is_in`,
//! `veh_seat_comp`, `is_driver_of`). Every read goes through a
//! [`Reader`], every pointer is checked before it is followed, and any
//! failure ends the walk with a reason instead of a fault.
//!
//! RVAs are for the Xbox `1.0.2.1` image (`buildid`), relative to the
//! runtime module base.

use std::collections::HashSet;

use crate::mem::{Reader, ptr_ok};

pub const LOCAL_PLAYER: usize = 0x0AB5_6E38;
pub const PED_COMP_STRIDE: usize = 0x0ABB_EECC;
pub const PED_COMP_MAP: usize = 0x0ABB_EED8;
pub const PED_COMP_POOLS: usize = 0x0ABB_EEE8;
pub const PED_POOL: usize = 0x0ABB_6918;
pub const ENTITY_POOL_PED: usize = 0x0ABB_E7D8;
pub const GLOBAL_COMP_REGISTRY: usize = 0x0ABB_F3B0;
pub const GLOBAL_COMP_REG_STRIDE: usize = 0x238;
pub const UI_FRONTEND_ACTIVE: usize = 0x0984_8C01;
pub const USER_PAUSE: usize = 0x0ABB_E2E0;
pub const MENU_PAUSE: usize = 0x0ABB_E2E1;
pub const SYS_PAUSE: usize = 0x0744_6278;

/// Every `.data` global read (checked against the section in tests).
pub const GLOBALS: [usize; 11] = [
    LOCAL_PLAYER,
    PED_COMP_STRIDE,
    PED_COMP_MAP,
    PED_COMP_POOLS,
    PED_POOL,
    ENTITY_POOL_PED,
    GLOBAL_COMP_REGISTRY + 2 * GLOBAL_COMP_REG_STRIDE + 0x38,
    UI_FRONTEND_ACTIVE,
    USER_PAUSE,
    MENU_PAUSE,
    SYS_PAUSE,
];

const ENTITY_TYPE_VEHICLE: u8 = 2;
const ENTITY_TYPE_PED: u8 = 3;
const IDX_MASK: u32 = 0x0001_FFFF;
const PED_COMP_VEH_ALT: usize = 0x46;
pub const PED_COMP_VEHICLE: usize = 0x47;
const PED_IN_VEHICLE_BIT: u32 = 0x20;
const VEH_FROM_COMP: u64 = 0x898;
const VEH_SEAT_COMP_SLOT_OFF: usize = 0x77;
/// Largest component element dumped (larger elements are cut).
pub const COMP_SIZE_LIMIT: u64 = 0x4_0000;

#[derive(Debug, Clone)]
pub struct Component {
    pub id: usize,
    pub addr: u64,
    pub size: u64,
}

#[derive(Debug, Clone)]
pub struct Vehicle {
    pub player: u64,
    pub ped_handle: u32,
    pub ped_vehicle_comp: Option<Component>,
    pub veh: u64,
    pub veh_handle: u32,
    pub driver: bool,
    pub components: Vec<Component>,
}

/// The title is in play: no front end or pause (larp's `in_play`, without
/// its map check).
pub fn in_play(r: &impl Reader, base: u64) -> bool {
    [UI_FRONTEND_ACTIVE, USER_PAUSE, MENU_PAUSE, SYS_PAUSE]
        .iter()
        .all(|&rva| r.u8(base + rva as u64) == Some(0))
}

/// `(element, element size)` of component `comp_id` of entity `ent_idx`
/// in an ECS table (`map` = u16 slot per entity x stride, `pools` = 16-byte
/// `{base, element size}` per component).
pub fn ecs_slot(r: &impl Reader, ent_idx: usize, stride: usize, map: u64, pools: u64, comp_id: usize) -> Option<(u64, u64)> {
    if ent_idx == IDX_MASK as usize || !(1..=512).contains(&stride) || comp_id >= stride || !ptr_ok(map, 2) || !ptr_ok(pools, 4) {
        return None;
    }
    let slot = r.u16(map.checked_add(((ent_idx * stride + comp_id) * 2) as u64)?)?;
    if slot == 0xFFFF {
        return None;
    }
    let pool_base = r.u64(pools + (comp_id * 16) as u64)?;
    let elem = r.u64(pools + (comp_id * 16 + 8) as u64)?;
    if !ptr_ok(pool_base, 4) || !(1..=COMP_SIZE_LIMIT).contains(&elem) {
        return None;
    }
    let at = pool_base.checked_add(u64::from(slot).checked_mul(elem)?)?;
    ptr_ok(at, 4).then_some((at, elem))
}

fn ped_comp(r: &impl Reader, base: u64, ped_handle: u32, comp_id: usize) -> Option<(u64, u64)> {
    if ped_handle & 0x003E_0000 != 0x0006_0000 {
        return None;
    }
    let stride = r.u32(base + PED_COMP_STRIDE as u64)? as usize;
    let map = r.u64(base + PED_COMP_MAP as u64)?;
    let pools = r.u64(base + PED_COMP_POOLS as u64)?;
    ecs_slot(r, (ped_handle & IDX_MASK) as usize, stride, map, pools, comp_id)
}

/// The vehicle registry entry for a vehicle handle: `(stride, map, pools, seat slot)`.
fn veh_registry(r: &impl Reader, base: u64, veh_handle: u32) -> Option<(usize, u64, u64, u8)> {
    if veh_handle & 0x003E_0000 != 0x0004_0000 {
        return None;
    }
    let type_idx = ((veh_handle >> 17) & 0x1F) as u64;
    let reg = base + GLOBAL_COMP_REGISTRY as u64 + type_idx * GLOBAL_COMP_REG_STRIDE as u64;
    let stride = r.u32(reg + 0x14)? as usize;
    let seat_slot = r.u8(reg + VEH_SEAT_COMP_SLOT_OFF as u64)?;
    let map = r.u64(reg + 0x20)?;
    let pools = r.u64(reg + 0x30)?;
    Some((stride, map, pools, seat_slot))
}

fn ped_from_pool_ref(r: &impl Reader, base: u64, ped_ref: u32) -> Option<u64> {
    let idx = ped_ref & IDX_MASK;
    if idx == IDX_MASK {
        return None;
    }
    let mut pool = r.u64(base + PED_POOL as u64)?;
    if !ptr_ok(pool, 4) {
        pool = r.u64(base + ENTITY_POOL_PED as u64)?;
    }
    if !ptr_ok(pool, 4) {
        return None;
    }
    let storage = r.u64(pool)?;
    let elem = u64::from(r.u32(pool + 0x08)?);
    let flags_ptr = r.u64(pool + 0x28)?;
    let occ = r.u32(pool + 0x30)?;
    if !ptr_ok(storage, 4) || !ptr_ok(flags_ptr, 4) || occ == 0 || !(1..=COMP_SIZE_LIMIT).contains(&elem) {
        return None;
    }
    let flag = r.u32(flags_ptr + u64::from(idx) * 4)?;
    if flag & occ != occ || flag & 0x07FE_0000 != ped_ref & 0xFFFE_0000 {
        return None;
    }
    let ped = storage.checked_add(u64::from(idx).checked_mul(elem)?)?;
    (ptr_ok(ped, 4) && r.u8(ped + 0x30)? == ENTITY_TYPE_PED).then_some(ped)
}

fn is_driver(r: &impl Reader, base: u64, veh_handle: u32, player: u64) -> bool {
    let Some((stride, map, pools, seat_slot)) = veh_registry(r, base, veh_handle) else {
        return false;
    };
    if seat_slot == 0xFF {
        return false;
    }
    let Some((seat_comp, _)) = ecs_slot(r, (veh_handle & IDX_MASK) as usize, stride, map, pools, seat_slot as usize) else {
        return false;
    };
    let mgr = seat_comp + 0x40;
    let Some(driver_seat) = r.u8(mgr) else { return false };
    if driver_seat > 0x0F {
        return false;
    }
    let Some(ped_ref) = r.u32(mgr + 0x44 + u64::from(driver_seat) * 4) else {
        return false;
    };
    ped_from_pool_ref(r, base, ped_ref) == Some(player)
}

/// The local player's vehicle and all its components, or why not.
pub fn resolve(r: &impl Reader, base: u64) -> Result<Vehicle, &'static str> {
    let player = r.u64(base + LOCAL_PLAYER as u64).ok_or("LOCAL_PLAYER unreadable")?;
    if !ptr_ok(player, 4) {
        return Err("no local player");
    }
    if r.u8(player + 0x30) != Some(ENTITY_TYPE_PED) {
        return Err("local player is not a ped");
    }
    let ped_handle = r.u32(player + 0x9C).ok_or("ped handle unreadable")?;
    let mut ped_vehicle_comp = None;
    let mut veh = 0u64;
    if let Some((comp, size)) = ped_comp(r, base, ped_handle, PED_COMP_VEHICLE) {
        ped_vehicle_comp = Some(Component { id: PED_COMP_VEHICLE, addr: comp, size });
        let flags = r.u32(comp + 0x10).unwrap_or(0);
        let v = r.u64(comp + VEH_FROM_COMP).unwrap_or(0);
        if flags & PED_IN_VEHICLE_BIT != 0 && ptr_ok(v, 4) && r.u8(v + 0x30) == Some(ENTITY_TYPE_VEHICLE) {
            veh = v;
        }
    }
    if veh == 0
        && let Some((comp, _)) = ped_comp(r, base, ped_handle, PED_COMP_VEH_ALT)
        && r.u8(comp + 0xDB2).unwrap_or(0) & 1 != 0
    {
        let v = r.u64(comp + 0xDA0).unwrap_or(0);
        if ptr_ok(v, 4) && r.u8(v + 0x30) == Some(ENTITY_TYPE_VEHICLE) {
            veh = v;
        }
    }
    if veh == 0 {
        return Err("player is not in a vehicle");
    }
    let veh_handle = r.u32(veh + 0x9C).ok_or("vehicle handle unreadable")?;
    let mut components = Vec::new();
    if let Some((stride, map, pools, _)) = veh_registry(r, base, veh_handle) {
        for id in 0..stride.min(512) {
            if let Some((addr, size)) = ecs_slot(r, (veh_handle & IDX_MASK) as usize, stride, map, pools, id) {
                components.push(Component { id, addr, size });
            }
        }
    }
    let driver = is_driver(r, base, veh_handle, player);
    Ok(Vehicle { player, ped_handle, ped_vehicle_comp, veh, veh_handle, driver, components })
}

/// One dumped address range, named so the same range can be found again in
/// every snapshot of a session (the name is the path from the vehicle).
#[derive(Debug, Clone, PartialEq)]
pub struct Region {
    pub name: String,
    pub addr: u64,
    pub size: usize,
}

#[derive(Debug, Clone)]
pub struct Limits {
    pub vehicle_bytes: usize,
    pub component_bytes: usize,
    pub follow_depth: u32,
    pub follow_bytes: usize,
    pub max_regions: usize,
}

/// Bytes of `[addr, addr+want)` that are readable data, page by page.
pub fn data_len(r: &impl Reader, addr: u64, want: usize) -> usize {
    let mut len = 0usize;
    while len < want {
        let page_end = ((addr + len as u64) | 0xFFF) + 1;
        let step = ((page_end - (addr + len as u64)) as usize).min(want - len);
        if !r.is_data(addr + len as u64, step) {
            break;
        }
        len += step;
    }
    len
}

/// The vehicle object, the player's vehicle component, every vehicle
/// component, then (breadth first, `follow_depth` levels) every heap
/// pointer found in them. Pointers into the title image (vtables, code,
/// globals) are not followed, and only read-write non-executable memory is
/// taken, so a dump never holds code.
pub fn regions(r: &impl Reader, v: &Vehicle, image: (u64, u64), lim: &Limits) -> Vec<Region> {
    let mut out: Vec<Region> = Vec::new();
    let mut seen: HashSet<u64> = HashSet::new();
    let mut push = |out: &mut Vec<Region>, name: String, addr: u64, want: usize| {
        if out.len() >= lim.max_regions || !seen.insert(addr) {
            return;
        }
        let size = data_len(r, addr, want) & !7;
        if size >= 8 {
            out.push(Region { name, addr, size });
        }
    };
    push(&mut out, "veh".into(), v.veh, lim.vehicle_bytes);
    if let Some(c) = &v.ped_vehicle_comp {
        push(&mut out, format!("pc{:02X}", c.id), c.addr, (c.size as usize).min(lim.component_bytes));
    }
    for c in &v.components {
        push(&mut out, format!("c{:02X}", c.id), c.addr, (c.size as usize).min(lim.component_bytes));
    }
    let mut level_start = 0;
    for _ in 0..lim.follow_depth {
        let level_end = out.len();
        for i in level_start..level_end {
            let parent = out[i].clone();
            let mut buf = vec![0u8; parent.size];
            if !r.read(parent.addr, &mut buf) {
                continue;
            }
            for (k, q) in buf.chunks_exact(8).enumerate() {
                let p = u64::from_le_bytes(q.try_into().unwrap());
                let in_image = p >= image.0 && p < image.0 + image.1;
                let in_parent = p >= parent.addr && p < parent.addr + parent.size as u64;
                if !ptr_ok(p, 8) || in_image || in_parent {
                    continue;
                }
                push(&mut out, format!("{}+{:X}>", parent.name, k * 8), p, lim.follow_bytes);
            }
        }
        level_start = level_end;
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mem::fake::Fake;

    const BASE: u64 = 0x7FF0_0000_0000;
    const PLAYER: u64 = 0x2000_0000;
    const VEH: u64 = 0x2100_0000;

    /// A world with the player driving one vehicle with components 0x0C and 0x11.
    fn world() -> Fake {
        let mut m = Fake::default();
        m.map(BASE + 0x0700_0000, 0x0500_0000); // .data window
        m.map(PLAYER, 0x1000);
        m.map(VEH, 0x3000);
        m.map(0x3000_0000, 0x10_0000); // ped component tables
        m.map(0x3100_0000, 0x10_0000); // vehicle component tables
        m.map(0x3200_0000, 0x1000); // a heap object the vehicle points at
        m.put_u64(BASE + LOCAL_PLAYER as u64, PLAYER);
        m.put(PLAYER + 0x30, &[3]);
        m.put_u32(PLAYER + 0x9C, 0x0006_0005); // ped type, index 5
        // ped component table: stride 0x50, map, pools
        m.put_u32(BASE + PED_COMP_STRIDE as u64, 0x50);
        m.put_u64(BASE + PED_COMP_MAP as u64, 0x3000_0000);
        m.put_u64(BASE + PED_COMP_POOLS as u64, 0x3001_0000);
        for c in 0..0x50u64 {
            m.put_u16(0x3000_0000 + (5 * 0x50 + c) * 2, 0xFFFF);
        }
        m.put_u16(0x3000_0000 + (5 * 0x50 + 0x47) * 2, 2);
        m.put_u64(0x3001_0000 + 0x47 * 16, 0x3002_0000);
        m.put_u64(0x3001_0000 + 0x47 * 16 + 8, 0x900);
        let comp = 0x3002_0000 + 2 * 0x900;
        m.put_u32(comp + 0x10, 0x20);
        m.put_u64(comp + 0x898, VEH);
        m.put(VEH + 0x30, &[2]);
        m.put_u32(VEH + 0x9C, 0x0004_0003); // vehicle type 2, index 3
        m.put_u64(VEH + 0x100, 0x3200_0000); // heap pointer, followed
        m.put_u64(VEH + 0x108, BASE + 0x0700_0010); // into the image, not followed
        // vehicle registry (type 2)
        let reg = BASE + GLOBAL_COMP_REGISTRY as u64 + 2 * GLOBAL_COMP_REG_STRIDE as u64;
        m.put_u32(reg + 0x14, 0x20);
        m.put(reg + 0x77, &[0xFF]);
        m.put_u64(reg + 0x20, 0x3100_0000);
        m.put_u64(reg + 0x30, 0x3101_0000);
        for c in 0..0x20u64 {
            m.put_u16(0x3100_0000 + (3 * 0x20 + c) * 2, 0xFFFF);
        }
        for (c, slot) in [(0x0Cu64, 1u16), (0x11, 0)] {
            m.put_u16(0x3100_0000 + (3 * 0x20 + c) * 2, slot);
            m.put_u64(0x3101_0000 + c * 16, 0x3102_0000 + c * 0x1000);
            m.put_u64(0x3101_0000 + c * 16 + 8, 0x80);
        }
        m
    }

    #[test]
    fn resolves_vehicle_and_components() {
        let m = world();
        let v = resolve(&m, BASE).unwrap();
        assert_eq!(v.veh, VEH);
        assert_eq!(v.components.iter().map(|c| c.id).collect::<Vec<_>>(), vec![0x0C, 0x11]);
        assert_eq!(v.components[0].addr, 0x3102_0000 + 0xC000 + 0x80);
        assert!(!v.driver); // no seat component in this world
        let lim = Limits { vehicle_bytes: 0x2000, component_bytes: 0x4000, follow_depth: 1, follow_bytes: 0x400, max_regions: 64 };
        let regs = regions(&m, &v, (BASE, 0x0B06_D000), &lim);
        let names: Vec<&str> = regs.iter().map(|r| r.name.as_str()).collect();
        assert_eq!(names, ["veh", "pc47", "c0C", "c11", "veh+100>"]);
        assert_eq!(regs[0].size, 0x2000);
    }

    #[test]
    fn null_and_bad_pointers_fail_cleanly() {
        let mut m = world();
        m.put_u64(BASE + LOCAL_PLAYER as u64, 0);
        assert_eq!(resolve(&m, BASE).unwrap_err(), "no local player");

        let mut m = world();
        m.put_u64(0x3002_0000 + 2 * 0x900 + 0x898, 0); // vehicle pointer null
        assert_eq!(resolve(&m, BASE).unwrap_err(), "player is not in a vehicle");

        let mut m = world();
        m.put_u64(0x3002_0000 + 2 * 0x900 + 0x898, 0x5555_0000); // unmapped
        assert_eq!(resolve(&m, BASE).unwrap_err(), "player is not in a vehicle");

        let mut m = world();
        m.put_u64(BASE + PED_COMP_MAP as u64, 0xDEAD_0000); // unmapped table
        assert!(resolve(&m, BASE).is_err());

        let mut m = world();
        m.put_u64(BASE + PED_COMP_POOLS as u64, 0); // null pools
        assert!(resolve(&m, BASE).is_err());

        let mut m = world();
        m.put_u32(PLAYER + 0x9C, 0x0006_FFFF | 0x1_0000); // invalid index
        assert!(resolve(&m, BASE).is_err());

        // Image not mapped at all: every read fails, nothing faults.
        assert!(resolve(&Fake::default(), BASE).is_err());
    }
}
