//! `wheelprobe.ini`, next to the DLL. Every key is optional.

use std::path::PathBuf;

#[derive(Debug, Clone)]
pub struct Config {
    pub out_dir: PathBuf,
    pub key_capture: i32,
    pub key_back: i32,
    pub key_watch: i32,
    pub beep: bool,
    pub vehicle_bytes: usize,
    pub component_bytes: usize,
    pub follow_depth: u32,
    pub follow_bytes: usize,
    pub max_regions: usize,
    /// Hardware write-watch: off unless `watch_enabled = 1`.
    pub watch_enabled: bool,
    /// `<region name>+<hex offset>`, e.g. `veh+1A4` or `c0C+40` or `veh+100>+18`.
    pub watch_target: String,
    pub watch_len: u8,
    pub watch_seconds: u32,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            out_dir: PathBuf::from(r"D:\GTA6-work\wheel-ffb\snaps"),
            key_capture: 0x76, // F7
            key_back: 0x78,    // F9
            key_watch: 0x7A,   // F11
            beep: true,
            vehicle_bytes: 0x2000,
            component_bytes: 0x4000,
            follow_depth: 2,
            follow_bytes: 0x400,
            max_regions: 384,
            watch_enabled: false,
            watch_target: String::new(),
            watch_len: 4,
            watch_seconds: 10,
        }
    }
}

fn parse_num(v: &str) -> Option<u64> {
    let v = v.trim();
    match v.strip_prefix("0x").or_else(|| v.strip_prefix("0X")) {
        Some(h) => u64::from_str_radix(h, 16).ok(),
        None => v.parse().ok(),
    }
}

/// `F1`..`F24`, `INSERT`, `HOME`, `END`, `PAGEUP`, `PAGEDOWN`, `PAUSE`,
/// `NUMPAD0`..`NUMPAD9`, or a virtual-key number (`0x76`).
pub fn parse_key(v: &str) -> Option<i32> {
    let u = v.trim().to_ascii_uppercase();
    if let Some(n) = u.strip_prefix('F').and_then(|n| n.parse::<i32>().ok())
        && (1..=24).contains(&n)
    {
        return Some(0x70 + n - 1);
    }
    if let Some(n) = u.strip_prefix("NUMPAD").and_then(|n| n.parse::<i32>().ok())
        && (0..=9).contains(&n)
    {
        return Some(0x60 + n);
    }
    match u.as_str() {
        "INSERT" => Some(0x2D),
        "HOME" => Some(0x24),
        "END" => Some(0x23),
        "PAGEUP" => Some(0x21),
        "PAGEDOWN" => Some(0x22),
        "PAUSE" => Some(0x13),
        _ => parse_num(&u).map(|n| n as i32).filter(|n| (1..=0xFE).contains(n)),
    }
}

impl Config {
    /// Applies `key = value` lines (`;` / `#` comments, `[sections]` ignored).
    /// Returns the lines it could not use, for the log.
    pub fn apply(&mut self, text: &str) -> Vec<String> {
        let mut bad = Vec::new();
        for line in text.lines() {
            let line = line.split([';', '#']).next().unwrap_or("").trim();
            if line.is_empty() || line.starts_with('[') {
                continue;
            }
            let Some((k, v)) = line.split_once('=') else {
                bad.push(line.to_string());
                continue;
            };
            let (k, v) = (k.trim().to_ascii_lowercase(), v.trim());
            let ok = match k.as_str() {
                "out_dir" => {
                    self.out_dir = PathBuf::from(v);
                    true
                }
                "key_capture" => parse_key(v).map(|x| self.key_capture = x).is_some(),
                "key_back" => parse_key(v).map(|x| self.key_back = x).is_some(),
                "key_watch" => parse_key(v).map(|x| self.key_watch = x).is_some(),
                "beep" => parse_num(v).map(|x| self.beep = x != 0).is_some(),
                "vehicle_bytes" => parse_num(v).map(|x| self.vehicle_bytes = (x as usize).clamp(0x100, 0x4_0000)).is_some(),
                "component_bytes" => parse_num(v).map(|x| self.component_bytes = (x as usize).clamp(0x10, 0x4_0000)).is_some(),
                "follow_depth" => parse_num(v).map(|x| self.follow_depth = (x as u32).min(3)).is_some(),
                "follow_bytes" => parse_num(v).map(|x| self.follow_bytes = (x as usize).clamp(0x10, 0x1_0000)).is_some(),
                "max_regions" => parse_num(v).map(|x| self.max_regions = (x as usize).clamp(1, 4096)).is_some(),
                "watch_enabled" => parse_num(v).map(|x| self.watch_enabled = x != 0).is_some(),
                "watch_target" => {
                    self.watch_target = v.to_string();
                    true
                }
                "watch_len" => parse_num(v)
                    .filter(|x| matches!(x, 1 | 2 | 4 | 8))
                    .map(|x| self.watch_len = x as u8)
                    .is_some(),
                "watch_seconds" => parse_num(v).map(|x| self.watch_seconds = (x as u32).clamp(1, 120)).is_some(),
                _ => false,
            };
            if !ok {
                bad.push(line.to_string());
            }
        }
        bad
    }
}

/// `veh+100>+18` -> (`veh+100>`, 0x18): the region name and offset in it.
pub fn split_target(t: &str) -> Option<(String, u64)> {
    let t = t.trim();
    let at = t.rfind('+')?;
    let (name, off) = (&t[..at], &t[at + 1..]);
    let off = off.trim_start_matches("0x").trim_start_matches("0X");
    Some((name.to_string(), u64::from_str_radix(off, 16).ok()?))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_ini() {
        let mut c = Config::default();
        let bad = c.apply("[probe]\nkey_capture = F6 ; comment\nfollow_depth=1\nwatch_enabled = 1\nwatch_target = c0C+40\nwatch_len = 3\nnonsense\n");
        assert_eq!(c.key_capture, 0x75);
        assert_eq!(c.follow_depth, 1);
        assert!(c.watch_enabled);
        assert_eq!(c.watch_len, 4); // 3 refused
        assert_eq!(bad, ["watch_len = 3", "nonsense"]);
        assert!(!Config::default().watch_enabled);
    }

    #[test]
    fn targets() {
        assert_eq!(split_target("veh+1A4"), Some(("veh".into(), 0x1A4)));
        assert_eq!(split_target("veh+100>+0x18"), Some(("veh+100>".into(), 0x18)));
        assert_eq!(split_target("veh"), None);
    }
}
