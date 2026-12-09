//! Is the mapped title image the Xbox `1.0.2.1` build every RVA here is for?
//!
//! Pure functions over header bytes, so the same check runs on the live
//! image (headers read from the module base) and on a file on disk
//! (`buildcheck` binary, tests). Header fields only: no code bytes are
//! compared or stored.

/// larp names the mapped copy `larp-image-<first 16 hex of BLAKE3>.dll`
/// (`larp-loader/src/prepare.rs` `file_name()`).
pub const MODULE_PREFIX: &str = "larp-image-";
pub const BUILD_ID: &str = "b99f876b74d4a77f";
pub const EXPECTED_MODULE: &str = "larp-image-b99f876b74d4a77f.dll";

/// PE header facts of `game_scarlett_master.exe` 1.0.2.1 (SHA-256 e95020b2…8993),
/// from `python tools/exe_inspect.py summary`. larp's `prepare()` changes the
/// characteristics, entry point, checksum, DLL flags and import directory,
/// none of which are compared here.
pub const MACHINE_AMD64: u16 = 0x8664;
pub const TIME_DATE_STAMP: u32 = 0x6AF7_83D4;
pub const SIZE_OF_IMAGE: u32 = 0x0B06_D000;
pub const NUMBER_OF_SECTIONS: u16 = 10;
/// (name, VirtualAddress, VirtualSize) of the sections the probe relies on.
pub const SECTIONS: [(&str, u32, u32); 3] = [
    (".text", 0x0000_1000, 0x05F3_F966),
    (".rdata", 0x05F4_1000, 0x008A_0C0C),
    (".data", 0x067E_2000, 0x043E_C398),
];

/// Bytes of header the check needs (DOS + PE + section table fit in a page).
pub const HEADER_BYTES: usize = 0x1000;

fn u16_at(b: &[u8], at: usize) -> Option<u16> {
    Some(u16::from_le_bytes(b.get(at..at + 2)?.try_into().ok()?))
}
fn u32_at(b: &[u8], at: usize) -> Option<u32> {
    Some(u32::from_le_bytes(b.get(at..at + 4)?.try_into().ok()?))
}

/// The module name is larp's mapped image for build 1.0.2.1.
pub fn check_module_name(name: &str) -> Result<(), String> {
    let lower = name.to_ascii_lowercase();
    if lower == EXPECTED_MODULE {
        Ok(())
    } else if lower.starts_with(MODULE_PREFIX) {
        Err(format!("title image {name} is another build (want {EXPECTED_MODULE})"))
    } else {
        Err(format!("{name} is not a larp title image"))
    }
}

/// The headers are those of build 1.0.2.1.
pub fn check_headers(h: &[u8]) -> Result<(), String> {
    if h.get(0..2) != Some(b"MZ") {
        return Err("no MZ header".into());
    }
    let pe = u32_at(h, 0x3C).ok_or("short header")? as usize;
    if pe > HEADER_BYTES - 0x108 || h.get(pe..pe + 4) != Some(b"PE\0\0") {
        return Err("no PE signature".into());
    }
    let fh = pe + 4;
    let machine = u16_at(h, fh).ok_or("short header")?;
    let nsec = u16_at(h, fh + 2).ok_or("short header")?;
    let stamp = u32_at(h, fh + 4).ok_or("short header")?;
    let opt_size = u16_at(h, fh + 16).ok_or("short header")? as usize;
    let opt = fh + 20;
    let magic = u16_at(h, opt).ok_or("short header")?;
    let size_of_image = u32_at(h, opt + 56).ok_or("short header")?;
    let mut bad = Vec::new();
    if machine != MACHINE_AMD64 {
        bad.push(format!("machine {machine:#x}"));
    }
    if magic != 0x20B {
        bad.push(format!("optional header magic {magic:#x}"));
    }
    if stamp != TIME_DATE_STAMP {
        bad.push(format!("TimeDateStamp {stamp:#x} (want {TIME_DATE_STAMP:#x})"));
    }
    if size_of_image != SIZE_OF_IMAGE {
        bad.push(format!("SizeOfImage {size_of_image:#x} (want {SIZE_OF_IMAGE:#x})"));
    }
    if nsec != NUMBER_OF_SECTIONS {
        bad.push(format!("{nsec} sections (want {NUMBER_OF_SECTIONS})"));
    }
    let table = opt + opt_size;
    for (i, (name, va, vsize)) in SECTIONS.iter().enumerate() {
        let at = table + i * 40;
        let Some(raw) = h.get(at..at + 8) else {
            bad.push("section table cut short".into());
            break;
        };
        let got_name: String = raw.iter().take_while(|&&c| c != 0).map(|&c| c as char).collect();
        let got_vsize = u32_at(h, at + 8).unwrap_or(0);
        let got_va = u32_at(h, at + 12).unwrap_or(0);
        if got_name != *name || got_va != *va || got_vsize != *vsize {
            bad.push(format!(
                "section {i} is {got_name} {got_va:#x}+{got_vsize:#x} (want {name} {va:#x}+{vsize:#x})"
            ));
        }
    }
    if bad.is_empty() { Ok(()) } else { Err(bad.join("; ")) }
}

/// `.data` bounds, for asserting that every global the probe reads lies in it.
pub fn in_data(rva: usize, len: usize) -> bool {
    let (_, va, vsize) = SECTIONS[2];
    rva >= va as usize && rva + len <= (va + vsize) as usize
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A minimal header that passes: what the 1.0.2.1 image's headers say.
    fn good() -> Vec<u8> {
        let mut h = vec![0u8; HEADER_BYTES];
        h[0..2].copy_from_slice(b"MZ");
        let pe = 0x80usize;
        h[0x3C..0x40].copy_from_slice(&(pe as u32).to_le_bytes());
        h[pe..pe + 4].copy_from_slice(b"PE\0\0");
        let fh = pe + 4;
        h[fh..fh + 2].copy_from_slice(&MACHINE_AMD64.to_le_bytes());
        h[fh + 2..fh + 4].copy_from_slice(&NUMBER_OF_SECTIONS.to_le_bytes());
        h[fh + 4..fh + 8].copy_from_slice(&TIME_DATE_STAMP.to_le_bytes());
        h[fh + 16..fh + 18].copy_from_slice(&0xF0u16.to_le_bytes());
        let opt = fh + 20;
        h[opt..opt + 2].copy_from_slice(&0x20Bu16.to_le_bytes());
        h[opt + 56..opt + 60].copy_from_slice(&SIZE_OF_IMAGE.to_le_bytes());
        let table = opt + 0xF0;
        for (i, (name, va, vsize)) in SECTIONS.iter().enumerate() {
            let at = table + i * 40;
            h[at..at + name.len()].copy_from_slice(name.as_bytes());
            h[at + 8..at + 12].copy_from_slice(&vsize.to_le_bytes());
            h[at + 12..at + 16].copy_from_slice(&va.to_le_bytes());
        }
        h
    }

    #[test]
    fn accepts_the_expected_headers() {
        assert_eq!(check_headers(&good()), Ok(()));
    }

    #[test]
    fn refuses_other_builds() {
        let fh = 0x84;
        let opt = fh + 20;
        let mut stamp = good();
        stamp[fh + 4] ^= 1;
        assert!(check_headers(&stamp).unwrap_err().contains("TimeDateStamp"));
        let mut size = good();
        size[opt + 57] ^= 0x10;
        assert!(check_headers(&size).unwrap_err().contains("SizeOfImage"));
        let mut data = good();
        data[opt + 0xF0 + 2 * 40 + 12] ^= 0x10;
        assert!(check_headers(&data).unwrap_err().contains("section 2"));
        assert!(check_headers(b"not a pe").is_err());
        assert!(check_headers(&[]).is_err());
    }

    #[test]
    fn module_names() {
        assert!(check_module_name("larp-image-b99f876b74d4a77f.dll").is_ok());
        assert!(check_module_name("LARP-IMAGE-B99F876B74D4A77F.DLL").is_ok());
        assert!(check_module_name("larp-image-2d3fbea0ca5034e7.dll").unwrap_err().contains("another build"));
        assert!(check_module_name("kernel32.dll").is_err());
    }

    #[test]
    fn globals_are_in_data() {
        for rva in crate::chain::GLOBALS {
            assert!(in_data(rva, 8), "{rva:#x}");
        }
    }
}
