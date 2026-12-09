//! Optional hardware write-watch (off unless `watch_enabled = 1`): debug
//! register DR0 is set to break on writes to one address on every thread of
//! the process, and a vectored exception handler records the instruction
//! pointer of each hit. No game memory is written; the game's code is not
//! patched. The CPU reports a data breakpoint *after* the writing
//! instruction ran, so each recorded RIP is the instruction following the
//! write.

use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};

use crate::win::{self, CONTEXT};

const SLOTS: usize = 64;
const PAST: usize = 8;

static ARMED: AtomicBool = AtomicBool::new(false);
static ADDR: AtomicU64 = AtomicU64::new(0);
/// Addresses armed earlier in this run: a late hit on one of them is still
/// ours (cleared and swallowed, never passed on as an unhandled exception).
static PAST_ADDRS: [AtomicU64; PAST] = [const { AtomicU64::new(0) }; PAST];
static PAST_NEXT: AtomicUsize = AtomicUsize::new(0);
static RIPS: [AtomicU64; SLOTS] = [const { AtomicU64::new(0) }; SLOTS];
static COUNTS: [AtomicU64; SLOTS] = [const { AtomicU64::new(0) }; SLOTS];
static TOTAL: AtomicU64 = AtomicU64::new(0);
static DROPPED: AtomicU64 = AtomicU64::new(0);
static HANDLER: AtomicUsize = AtomicUsize::new(0);

fn ours(dr0: u64) -> bool {
    dr0 != 0 && (dr0 == ADDR.load(Ordering::Acquire) || PAST_ADDRS.iter().any(|a| a.load(Ordering::Acquire) == dr0))
}

fn record(rip: u64) {
    TOTAL.fetch_add(1, Ordering::Relaxed);
    let start = (rip as usize).wrapping_mul(0x9E37_79B9) % SLOTS;
    for i in 0..SLOTS {
        let k = (start + i) % SLOTS;
        let cur = RIPS[k].load(Ordering::Acquire);
        let mine = cur == rip
            || (cur == 0
                && match RIPS[k].compare_exchange(0, rip, Ordering::AcqRel, Ordering::Acquire) {
                    Ok(_) => true,
                    Err(won) => won == rip,
                });
        if mine {
            COUNTS[k].fetch_add(1, Ordering::Relaxed);
            return;
        }
    }
    DROPPED.fetch_add(1, Ordering::Relaxed);
}

/// DR7 with breakpoint 0 enabled (local) for writes of `len` bytes.
pub fn dr7_for(old: u64, len: u8) -> u64 {
    let len_bits: u64 = match len {
        1 => 0b00,
        2 => 0b01,
        8 => 0b10,
        _ => 0b11,
    };
    (old & !(0b11 | (0xF << 16))) | 1 | (0b01 << 16) | (len_bits << 18)
}

/// DR7 with breakpoint 0 off.
pub fn dr7_off(old: u64) -> u64 {
    old & !(0b11 | (0xF << 16))
}

unsafe extern "system" fn handler(ep: *mut win::EXCEPTION_POINTERS) -> i32 {
    // SAFETY: the OS passes valid exception pointers.
    let (code, ctx) = unsafe {
        let ep = &*ep;
        ((*ep.ExceptionRecord).ExceptionCode, &mut *ep.ContextRecord)
    };
    if code != win::STATUS_SINGLE_STEP {
        return win::EXCEPTION_CONTINUE_SEARCH;
    }
    let dr6 = ctx.get_u64(CONTEXT::DR6);
    let dr0 = ctx.get_u64(CONTEXT::DR0);
    let dr7 = ctx.get_u64(CONTEXT::DR7);
    if dr6 & 1 == 0 || dr7 & 1 == 0 || !ours(dr0) {
        return win::EXCEPTION_CONTINUE_SEARCH;
    }
    if ARMED.load(Ordering::Acquire) && dr0 == ADDR.load(Ordering::Acquire) {
        record(ctx.get_u64(CONTEXT::RIP));
    } else {
        // A late hit after disarm: switch this thread's breakpoint off.
        ctx.set_u64(CONTEXT::DR7, dr7_off(dr7));
        ctx.set_u64(CONTEXT::DR0, 0);
    }
    ctx.set_u64(CONTEXT::DR6, dr6 & !0xF);
    win::EXCEPTION_CONTINUE_EXECUTION
}

/// Sets (or clears, `addr == 0`) DR0/DR7 on every other thread of the
/// process. One thread is suspended at a time and nothing is allocated
/// while it is. Returns how many threads took it.
fn apply_all(addr: u64, len: u8) -> u32 {
    // SAFETY: plain Win32 calls on handles we open and close here.
    unsafe {
        let pid = win::GetCurrentProcessId();
        let me = win::GetCurrentThreadId();
        let snap = win::CreateToolhelp32Snapshot(win::TH32CS_SNAPTHREAD, 0);
        if snap == win::INVALID_HANDLE_VALUE {
            return 0;
        }
        let mut te = win::THREADENTRY32 { dwSize: size_of::<win::THREADENTRY32>() as u32, ..Default::default() };
        let mut n = 0;
        let mut more = win::Thread32First(snap, &mut te) != 0;
        let mut ctx = Box::new(CONTEXT::zeroed());
        while more {
            if te.th32OwnerProcessID == pid && te.th32ThreadID != me {
                let h = win::OpenThread(
                    win::THREAD_GET_CONTEXT | win::THREAD_SET_CONTEXT | win::THREAD_SUSPEND_RESUME,
                    0,
                    te.th32ThreadID,
                );
                if !h.is_null() {
                    if win::SuspendThread(h) != u32::MAX {
                        ctx.raw.fill(0);
                        ctx.set_u32(CONTEXT::CONTEXT_FLAGS, win::CONTEXT_DEBUG_REGISTERS);
                        if win::GetThreadContext(h, &mut *ctx) != 0 {
                            let dr7 = ctx.get_u64(CONTEXT::DR7);
                            if addr != 0 {
                                ctx.set_u64(CONTEXT::DR0, addr);
                                ctx.set_u64(CONTEXT::DR7, dr7_for(dr7, len));
                            } else {
                                ctx.set_u64(CONTEXT::DR0, 0);
                                ctx.set_u64(CONTEXT::DR7, dr7_off(dr7));
                            }
                            ctx.set_u32(CONTEXT::CONTEXT_FLAGS, win::CONTEXT_DEBUG_REGISTERS);
                            if win::SetThreadContext(h, &*ctx) != 0 {
                                n += 1;
                            }
                        }
                        win::ResumeThread(h);
                    }
                    win::CloseHandle(h);
                }
            }
            more = win::Thread32Next(snap, &mut te) != 0;
        }
        win::CloseHandle(snap);
        n
    }
}

pub fn armed() -> bool {
    ARMED.load(Ordering::Acquire)
}

/// Arms the watch on `addr` (aligned to `len`). Returns threads armed.
pub fn arm(addr: u64, len: u8) -> Result<u32, String> {
    if addr % u64::from(len) != 0 {
        return Err(format!("{addr:#x} is not aligned to {len}"));
    }
    if HANDLER.load(Ordering::Acquire) == 0 {
        // SAFETY: registers a handler that only claims our own breakpoint.
        let h = unsafe { win::AddVectoredExceptionHandler(1, handler) };
        if h.is_null() {
            return Err("AddVectoredExceptionHandler failed".into());
        }
        HANDLER.store(h as usize, Ordering::Release);
    }
    for (r, c) in RIPS.iter().zip(COUNTS.iter()) {
        r.store(0, Ordering::Release);
        c.store(0, Ordering::Release);
    }
    TOTAL.store(0, Ordering::Release);
    DROPPED.store(0, Ordering::Release);
    let k = PAST_NEXT.fetch_add(1, Ordering::AcqRel) % PAST;
    PAST_ADDRS[k].store(addr, Ordering::Release);
    ADDR.store(addr, Ordering::Release);
    ARMED.store(true, Ordering::Release);
    Ok(apply_all(addr, len))
}

/// Disarms and returns `(rip, hits)` sorted by hits, plus total and dropped.
/// The handler stays installed so late hits are still swallowed.
pub fn disarm() -> (Vec<(u64, u64)>, u64, u64, u32) {
    ARMED.store(false, Ordering::Release);
    let n = apply_all(0, 1);
    let mut hits: Vec<(u64, u64)> = RIPS
        .iter()
        .zip(COUNTS.iter())
        .map(|(r, c)| (r.load(Ordering::Acquire), c.load(Ordering::Acquire)))
        .filter(|&(r, _)| r != 0)
        .collect();
    hits.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
    (hits, TOTAL.load(Ordering::Acquire), DROPPED.load(Ordering::Acquire), n)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The hit table is process-global: tests that use it run one at a time.
    static SERIAL: std::sync::Mutex<()> = std::sync::Mutex::new(());

    #[test]
    fn dr7_bits() {
        assert_eq!(dr7_for(0, 4), 1 | (0b01 << 16) | (0b11 << 18));
        assert_eq!(dr7_for(0, 8), 1 | (0b01 << 16) | (0b10 << 18));
        assert_eq!(dr7_for(0, 1), 1 | (0b01 << 16));
        // Other breakpoints' bits are kept.
        assert_eq!(dr7_off(dr7_for(0b1100, 4)), 0b1100);
    }

    /// The real thing, in this test process: arm DR0 on a variable, have
    /// another (already running) thread write it, check the hits, disarm,
    /// write again (no hit, no crash).
    #[test]
    fn hardware_watch_end_to_end() {
        let _g = SERIAL.lock().unwrap();
        use std::sync::mpsc::channel;
        static TARGET: AtomicU64 = AtomicU64::new(0);
        let (go_tx, go_rx) = channel::<u32>();
        let (done_tx, done_rx) = channel::<()>();
        let writer = std::thread::spawn(move || {
            while let Ok(n) = go_rx.recv() {
                for i in 0..n {
                    TARGET.store(u64::from(i) + 1, Ordering::SeqCst);
                }
                done_tx.send(()).unwrap();
            }
        });
        let addr = &TARGET as *const AtomicU64 as u64;
        let threads = arm(addr, 8).unwrap();
        assert!(threads >= 1);
        go_tx.send(5).unwrap();
        done_rx.recv().unwrap();
        let (hits, total, dropped, _) = disarm();
        assert_eq!(total, 5, "{hits:x?}");
        assert_eq!(dropped, 0);
        assert_eq!(hits.len(), 1);
        go_tx.send(3).unwrap(); // after disarm: not recorded, no fault
        done_rx.recv().unwrap();
        assert_eq!(TOTAL.load(Ordering::SeqCst), 5);
        drop(go_tx);
        writer.join().unwrap();
    }

    #[test]
    fn records_hits() {
        let _g = SERIAL.lock().unwrap();
        record(0x1234);
        record(0x1234);
        record(0x5678);
        let got: Vec<_> = RIPS.iter().zip(COUNTS.iter()).map(|(r, c)| (r.load(Ordering::Relaxed), c.load(Ordering::Relaxed))).filter(|x| x.0 != 0).collect();
        assert!(got.contains(&(0x1234, 2)) && got.contains(&(0x5678, 1)));
    }
}
