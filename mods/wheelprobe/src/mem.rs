//! Reads that cannot fault. Every byte the probe takes from the game goes
//! through a [`Reader`]; the live one uses `ReadProcessMemory` on its own
//! process, which returns an error instead of raising an access violation
//! when a page is gone, so a null, stale or freed pointer only costs a
//! failed read.

use crate::win;

pub trait Reader {
    /// Copies `buf.len()` bytes from `addr`; false if any byte is unreadable.
    fn read(&self, addr: u64, buf: &mut [u8]) -> bool;
    /// `[addr, addr+len)` is committed, non-guard, read-write *data*
    /// (no execute permission), so it is never code.
    fn is_data(&self, addr: u64, len: usize) -> bool;

    fn u8(&self, addr: u64) -> Option<u8> {
        let mut b = [0u8; 1];
        self.read(addr, &mut b).then_some(b[0])
    }
    fn u16(&self, addr: u64) -> Option<u16> {
        let mut b = [0u8; 2];
        self.read(addr, &mut b).then(|| u16::from_le_bytes(b))
    }
    fn u32(&self, addr: u64) -> Option<u32> {
        let mut b = [0u8; 4];
        self.read(addr, &mut b).then(|| u32::from_le_bytes(b))
    }
    fn u64(&self, addr: u64) -> Option<u64> {
        let mut b = [0u8; 8];
        self.read(addr, &mut b).then(|| u64::from_le_bytes(b))
    }
}

/// A user-mode pointer that could point at an object (same test as larp's
/// `vehicle.rs` `ptr_ok`, alignment relaxed to `align`).
pub fn ptr_ok(at: u64, align: u64) -> bool {
    at >= 0x1_0000 && (at >> 47) == 0 && at % align == 0
}

pub struct Live {
    process: win::HANDLE,
}

impl Live {
    pub fn new() -> Self {
        // SAFETY: pseudo-handle, always valid.
        Self { process: unsafe { win::GetCurrentProcess() } }
    }
}

impl Default for Live {
    fn default() -> Self {
        Self::new()
    }
}

impl Reader for Live {
    fn read(&self, addr: u64, buf: &mut [u8]) -> bool {
        if buf.is_empty() {
            return true;
        }
        if !ptr_ok(addr, 1) || addr.checked_add(buf.len() as u64).is_none_or(|e| (e >> 47) != 0) {
            return false;
        }
        let mut got = 0usize;
        // SAFETY: ReadProcessMemory validates the source range itself and
        // fails (no exception) on unreadable pages; `buf` is ours.
        let ok = unsafe {
            win::ReadProcessMemory(
                self.process,
                addr as *const _,
                buf.as_mut_ptr().cast(),
                buf.len(),
                &mut got,
            )
        };
        ok != 0 && got == buf.len()
    }

    fn is_data(&self, addr: u64, len: usize) -> bool {
        if !ptr_ok(addr, 1) {
            return false;
        }
        let end = addr.saturating_add(len as u64);
        let mut at = addr;
        while at < end {
            let mut mbi = win::MEMORY_BASIC_INFORMATION::default();
            // SAFETY: VirtualQuery only inspects the address space.
            let n = unsafe {
                win::VirtualQuery(at as *const _, &mut mbi, size_of::<win::MEMORY_BASIC_INFORMATION>())
            };
            if n == 0 || mbi.State != win::MEM_COMMIT {
                return false;
            }
            let prot = mbi.Protect;
            if prot & (win::PAGE_GUARD | win::PAGE_NOACCESS) != 0 {
                return false;
            }
            let base = prot & 0xFF;
            if base != win::PAGE_READWRITE && base != win::PAGE_WRITECOPY {
                return false; // read-only or executable: not object data
            }
            let next = (mbi.BaseAddress as u64).saturating_add(mbi.RegionSize as u64);
            if next <= at {
                return false;
            }
            at = next;
        }
        true
    }
}

#[cfg(test)]
mod live_tests {
    use super::*;

    #[test]
    fn live_reads_never_fault() {
        let r = Live::new();
        let heap = vec![0x11u8, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88];
        assert_eq!(r.u64(heap.as_ptr() as u64), Some(0x8877_6655_4433_2211));
        assert!(r.is_data(heap.as_ptr() as u64, heap.len()));
        // Null, low, non-canonical and unmapped addresses: a failed read, no fault.
        for bad in [0u64, 8, 0xFFFF, 0x8000_0000_0000, u64::MAX - 4, 0x10_0000] {
            assert_eq!(r.u64(bad), None, "{bad:#x}");
        }
        // A freed allocation (released pages).
        let big = vec![1u8; 64 << 20];
        let at = big.as_ptr() as u64 + (32 << 20);
        drop(big);
        let _ = r.u64(at); // may or may not still be mapped; must not fault
        // Code is not data.
        assert!(!r.is_data(live_reads_never_fault as usize as u64, 8));
    }
}

#[cfg(test)]
pub mod fake {
    use super::Reader;
    use std::collections::BTreeMap;

    /// Sparse memory for tests: (start -> bytes). Everything mapped is data.
    #[derive(Default)]
    pub struct Fake {
        pub blocks: BTreeMap<u64, Vec<u8>>,
    }

    impl Fake {
        pub fn map(&mut self, at: u64, len: usize) {
            self.blocks.insert(at, vec![0; len]);
        }
        pub fn put(&mut self, at: u64, bytes: &[u8]) {
            let (start, block) = self.blocks.range_mut(..=at).next_back().expect("unmapped");
            let off = (at - start) as usize;
            block[off..off + bytes.len()].copy_from_slice(bytes);
        }
        pub fn put_u64(&mut self, at: u64, v: u64) {
            self.put(at, &v.to_le_bytes());
        }
        pub fn put_u32(&mut self, at: u64, v: u32) {
            self.put(at, &v.to_le_bytes());
        }
        pub fn put_u16(&mut self, at: u64, v: u16) {
            self.put(at, &v.to_le_bytes());
        }
        fn span(&self, addr: u64, len: usize) -> Option<&[u8]> {
            let (start, block) = self.blocks.range(..=addr).next_back()?;
            let off = (addr - start) as usize;
            block.get(off..off.checked_add(len)?)
        }
    }

    impl Reader for Fake {
        fn read(&self, addr: u64, buf: &mut [u8]) -> bool {
            match self.span(addr, buf.len()) {
                Some(s) => {
                    buf.copy_from_slice(s);
                    true
                }
                None => false,
            }
        }
        fn is_data(&self, addr: u64, len: usize) -> bool {
            self.span(addr, len).is_some()
        }
    }
}
