//! The few Win32 calls the probe needs, declared by hand so the crate has no
//! dependencies (it builds offline).
#![allow(non_snake_case, clippy::upper_case_acronyms)]

use core::ffi::c_void;

pub type HANDLE = *mut c_void;
pub type HMODULE = *mut c_void;
pub type BOOL = i32;

pub const DLL_PROCESS_ATTACH: u32 = 1;
pub const MEM_COMMIT: u32 = 0x1000;
pub const PAGE_GUARD: u32 = 0x100;
pub const PAGE_NOACCESS: u32 = 0x01;
pub const PAGE_READWRITE: u32 = 0x04;
pub const PAGE_WRITECOPY: u32 = 0x08;
pub const PAGE_READONLY: u32 = 0x02;

pub const TH32CS_SNAPTHREAD: u32 = 0x4;
pub const THREAD_SUSPEND_RESUME: u32 = 0x2;
pub const THREAD_GET_CONTEXT: u32 = 0x8;
pub const THREAD_SET_CONTEXT: u32 = 0x10;
pub const INVALID_HANDLE_VALUE: HANDLE = -1isize as HANDLE;

/// `CONTEXT_AMD64 | CONTEXT_DEBUG_REGISTERS`.
pub const CONTEXT_DEBUG_REGISTERS: u32 = 0x0010_0010;
pub const STATUS_SINGLE_STEP: u32 = 0x8000_0004;
pub const EXCEPTION_CONTINUE_EXECUTION: i32 = -1;
pub const EXCEPTION_CONTINUE_SEARCH: i32 = 0;

#[repr(C)]
#[derive(Default, Clone, Copy)]
pub struct MEMORY_BASIC_INFORMATION {
    pub BaseAddress: usize,
    pub AllocationBase: usize,
    pub AllocationProtect: u32,
    pub PartitionId: u16,
    pub RegionSize: usize,
    pub State: u32,
    pub Protect: u32,
    pub Type: u32,
}

#[repr(C)]
#[derive(Default, Clone, Copy)]
pub struct THREADENTRY32 {
    pub dwSize: u32,
    pub cntUsage: u32,
    pub th32ThreadID: u32,
    pub th32OwnerProcessID: u32,
    pub tpBasePri: i32,
    pub tpDeltaPri: i32,
    pub dwFlags: u32,
}

/// x64 `CONTEXT` (0x4D0 bytes, 16-aligned). Only the fields used are named;
/// the rest is opaque.
#[repr(C, align(16))]
pub struct CONTEXT {
    pub raw: [u8; 0x4D0],
}

impl CONTEXT {
    pub const CONTEXT_FLAGS: usize = 0x30;
    pub const DR0: usize = 0x48;
    pub const DR6: usize = 0x68;
    pub const DR7: usize = 0x70;
    pub const RIP: usize = 0xF8;

    pub fn zeroed() -> Self {
        Self { raw: [0; 0x4D0] }
    }
    pub fn get_u64(&self, at: usize) -> u64 {
        u64::from_le_bytes(self.raw[at..at + 8].try_into().unwrap())
    }
    pub fn set_u64(&mut self, at: usize, v: u64) {
        self.raw[at..at + 8].copy_from_slice(&v.to_le_bytes());
    }
    pub fn set_u32(&mut self, at: usize, v: u32) {
        self.raw[at..at + 4].copy_from_slice(&v.to_le_bytes());
    }
}

#[repr(C)]
pub struct EXCEPTION_RECORD {
    pub ExceptionCode: u32,
    pub ExceptionFlags: u32,
    pub ExceptionRecord: *mut EXCEPTION_RECORD,
    pub ExceptionAddress: *mut c_void,
    // parameters follow; unused
}

#[repr(C)]
pub struct EXCEPTION_POINTERS {
    pub ExceptionRecord: *mut EXCEPTION_RECORD,
    pub ContextRecord: *mut CONTEXT,
}

pub type ThreadProc = unsafe extern "system" fn(*mut c_void) -> u32;
pub type VectoredHandler = unsafe extern "system" fn(*mut EXCEPTION_POINTERS) -> i32;

#[link(name = "kernel32")]
unsafe extern "system" {
    pub fn GetCurrentProcess() -> HANDLE;
    pub fn GetCurrentProcessId() -> u32;
    pub fn GetCurrentThreadId() -> u32;
    pub fn CloseHandle(h: HANDLE) -> BOOL;
    pub fn CreateThread(
        attrs: *mut c_void,
        stack: usize,
        start: ThreadProc,
        param: *mut c_void,
        flags: u32,
        tid: *mut u32,
    ) -> HANDLE;
    pub fn DisableThreadLibraryCalls(m: HMODULE) -> BOOL;
    pub fn GetModuleFileNameW(m: HMODULE, buf: *mut u16, n: u32) -> u32;
    pub fn K32EnumProcessModules(p: HANDLE, mods: *mut HMODULE, cb: u32, needed: *mut u32) -> BOOL;
    pub fn K32GetModuleBaseNameW(p: HANDLE, m: HMODULE, buf: *mut u16, n: u32) -> u32;
    pub fn ReadProcessMemory(
        p: HANDLE,
        addr: *const c_void,
        buf: *mut c_void,
        n: usize,
        read: *mut usize,
    ) -> BOOL;
    pub fn VirtualQuery(addr: *const c_void, mbi: *mut MEMORY_BASIC_INFORMATION, n: usize) -> usize;
    pub fn Sleep(ms: u32);
    pub fn Beep(freq: u32, ms: u32) -> BOOL;
    pub fn CreateToolhelp32Snapshot(flags: u32, pid: u32) -> HANDLE;
    pub fn Thread32First(snap: HANDLE, te: *mut THREADENTRY32) -> BOOL;
    pub fn Thread32Next(snap: HANDLE, te: *mut THREADENTRY32) -> BOOL;
    pub fn OpenThread(access: u32, inherit: BOOL, tid: u32) -> HANDLE;
    pub fn SuspendThread(h: HANDLE) -> u32;
    pub fn ResumeThread(h: HANDLE) -> u32;
    pub fn GetThreadContext(h: HANDLE, ctx: *mut CONTEXT) -> BOOL;
    pub fn SetThreadContext(h: HANDLE, ctx: *const CONTEXT) -> BOOL;
    pub fn AddVectoredExceptionHandler(first: u32, h: VectoredHandler) -> *mut c_void;
    pub fn RemoveVectoredExceptionHandler(h: *mut c_void) -> u32;
}

#[link(name = "user32")]
unsafe extern "system" {
    pub fn GetAsyncKeyState(vk: i32) -> i16;
    pub fn GetForegroundWindow() -> *mut c_void;
    pub fn GetWindowThreadProcessId(hwnd: *mut c_void, pid: *mut u32) -> u32;
}

pub fn wide_to_string(buf: &[u16]) -> String {
    let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
    String::from_utf16_lossy(&buf[..end])
}
