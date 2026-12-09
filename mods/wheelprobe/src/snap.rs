//! Snapshot files: `snap_<seq>.bin` (the regions' bytes back to back) and
//! `snap_<seq>.json` (format `wheelprobe_vehicle/1`), read by
//! `tools/state_scan_diff.py vehicle`.

use std::fmt::Write as _;
use std::io::Write as _;
use std::path::Path;

use crate::chain::{Region, Vehicle};
use crate::mem::Reader;

pub const FORMAT: &str = "wheelprobe_vehicle/1";

pub struct Sample {
    pub t: f64,
    pub wall: f64,
    pub in_play: bool,
    pub bytes: Vec<u8>,
    pub faults: Vec<bool>,
}

/// Reads every region once. Unreadable regions are left zero and flagged.
pub fn take(r: &impl Reader, regions: &[Region], t: f64, wall: f64, in_play: bool) -> Sample {
    let total: usize = regions.iter().map(|g| g.size).sum();
    let mut bytes = vec![0u8; total];
    let mut faults = Vec::with_capacity(regions.len());
    let mut at = 0;
    for g in regions {
        let dst = &mut bytes[at..at + g.size];
        let ok = r.read(g.addr, dst);
        if !ok {
            dst.fill(0);
        }
        faults.push(!ok);
        at += g.size;
    }
    Sample { t, wall, in_play, bytes, faults }
}

pub struct Meta<'a> {
    pub session: &'a str,
    pub seq: u32,
    pub step: u32,
    pub label: &'a str,
    pub sample: u32,
    pub samples: u32,
    pub interval_ms: u32,
    pub image_base: u64,
    pub build: &'a str,
}

pub fn sidecar(m: &Meta, v: &Vehicle, regions: &[Region], s: &Sample) -> String {
    let mut j = String::new();
    let _ = write!(
        j,
        "{{\"format\":\"{FORMAT}\",\"session\":\"{}\",\"seq\":{},\"step\":{},\"label\":\"{}\",\"sample\":{},\"samples\":{},\
\"interval_ms\":{},\"t\":{:.6},\"wall_time_unix\":{:.3},\"image_base\":{},\"build\":\"{}\",\"vehicle\":{},\
\"vehicle_handle\":{},\"driver\":{},\"in_play\":{},\"components\":[{}],\"regions\":[",
        m.session,
        m.seq,
        m.step,
        m.label,
        m.sample,
        m.samples,
        m.interval_ms,
        s.t,
        s.wall,
        m.image_base,
        m.build,
        v.veh,
        v.veh_handle,
        v.driver,
        s.in_play,
        v.components.iter().map(|c| format!("[{},{},{}]", c.id, c.addr, c.size)).collect::<Vec<_>>().join(","),
    );
    let mut off = 0usize;
    for (i, g) in regions.iter().enumerate() {
        if i > 0 {
            j.push(',');
        }
        let _ = write!(
            j,
            "{{\"name\":\"{}\",\"addr\":{},\"size\":{},\"offset\":{},\"fault\":{}}}",
            g.name, g.addr, g.size, off, s.faults[i]
        );
        off += g.size;
    }
    j.push_str("]}\n");
    j
}

pub fn write(dir: &Path, seq: u32, json: &str, bytes: &[u8]) -> std::io::Result<()> {
    std::fs::create_dir_all(dir)?;
    let stem = dir.join(format!("snap_{seq:05}"));
    std::fs::File::create(stem.with_extension("bin"))?.write_all(bytes)?;
    // The sidecar last: a .json means its .bin is complete.
    std::fs::File::create(stem.with_extension("json"))?.write_all(json.as_bytes())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::chain::Component;

    /// Writes one sample to `$WHEELPROBE_SIDECAR_DIR` (or the temp dir) so the
    /// Python loader can be pointed at it; checks the file pair here.
    #[test]
    fn writes_a_sample_pair() {
        let dir = std::env::var_os("WHEELPROBE_SIDECAR_DIR")
            .map(std::path::PathBuf::from)
            .unwrap_or_else(|| std::env::temp_dir().join("wheelprobe_sidecar_test"));
        let v = Vehicle {
            player: 0x2000_0000,
            ped_handle: 0x6_0005,
            ped_vehicle_comp: None,
            veh: 0x2100_0000,
            veh_handle: 0x4_0003,
            driver: true,
            components: vec![Component { id: 12, addr: 0x3102_0000, size: 0x80 }],
        };
        let regions = vec![
            Region { name: "veh".into(), addr: 0x2100_0000, size: 16 },
            Region { name: "veh+100>".into(), addr: 0x3200_0000, size: 8 },
        ];
        let s = Sample { t: 1.5, wall: 1.8e9, in_play: true, bytes: (0..24).collect(), faults: vec![false, true] };
        let m = Meta { session: "session-1", seq: 1, step: 2, label: "steer_left_stopped", sample: 0, samples: 6, interval_ms: 100, image_base: 0x7FF6_0000_0000, build: "b99f876b74d4a77f" };
        let json = sidecar(&m, &v, &regions, &s);
        assert!(json.contains("\"regions\":[{\"name\":\"veh\",\"addr\":553648128,\"size\":16,\"offset\":0,\"fault\":false},{\"name\":\"veh+100>\",\"addr\":838860800,\"size\":8,\"offset\":16,\"fault\":true}]"));
        write(&dir, 1, &json, &s.bytes).unwrap();
        assert_eq!(std::fs::read(dir.join("snap_00001.bin")).unwrap().len(), 24);
    }
}
