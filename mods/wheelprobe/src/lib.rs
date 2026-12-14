//! wheelprobe: Phase 0 diagnostic mod for the wheel / FFB study
//! (`docs/wheel-ffb/00-study.md` §3, `docs/wheel-ffb/phase0-capture-session.md`).
//!
//! A plain DLL that larp loads from `Larp\mods\`. It:
//! 1. waits for larp's mapped title image (`larp-image-<hash>.dll`) and
//!    does nothing at all unless it is the Xbox `1.0.2.1` build;
//! 2. on a hotkey, follows `LOCAL_PLAYER` -> ped component `0x47` ->
//!    `+0x898` to the player's vehicle and dumps the vehicle object, its
//!    components and the heap objects they point at, labelled with the
//!    scripted action, to `D:\GTA6-work\wheel-ffb\snaps\session-<time>\`;
//! 3. optionally (off by default) arms a hardware write-watch on one
//!    address and logs the RIPs that write it.
//!
//! It never writes game memory and patches no code (in particular not
//! larp's hook sites `0x065F1CF0` and `0x00D1AB6A`). Every read goes through
//! `ReadProcessMemory`, so a bad pointer is a failed read, not a crash.

pub mod actions;
pub mod buildid;
pub mod chain;
pub mod config;
pub mod mem;
pub mod snap;
pub mod watch;
pub mod win;

use std::ffi::c_void;
use std::fs::{File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use config::Config;
use mem::{Live, Reader};

static SELF_MODULE: AtomicUsize = AtomicUsize::new(0);
static LOG: Mutex<Option<File>> = Mutex::new(None);

/// How long to wait for larp to map the title before giving up.
const IMAGE_WAIT_S: u64 = 30 * 60;

fn log(msg: &str) {
    let line = format!("{:.3} {msg}\r\n", unix_now());
    if let Ok(mut g) = LOG.lock()
        && let Some(f) = g.as_mut()
    {
        let _ = f.write_all(line.as_bytes());
        let _ = f.flush();
    }
}

fn unix_now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

fn beep(cfg: &Config, freq: u32, ms: u32) {
    if cfg.beep {
        // SAFETY: plain Win32 call.
        unsafe { win::Beep(freq, ms) };
    } else {
        // SAFETY: plain Win32 call.
        unsafe { win::Sleep(ms) };
    }
}

fn own_dir() -> Option<PathBuf> {
    let m = SELF_MODULE.load(Ordering::Acquire) as win::HMODULE;
    let mut buf = [0u16; 1024];
    // SAFETY: our own module handle and a local buffer.
    let n = unsafe { win::GetModuleFileNameW(m, buf.as_mut_ptr(), buf.len() as u32) };
    if n == 0 || n as usize >= buf.len() {
        return None;
    }
    PathBuf::from(win::wide_to_string(&buf)).parent().map(Path::to_path_buf)
}

/// `(name, base, size)` of every `larp-image-*` module in the process.
fn find_title_images() -> Vec<(String, u64)> {
    let mut mods = vec![std::ptr::null_mut::<c_void>(); 1024];
    let mut needed = 0u32;
    // SAFETY: Win32 module enumeration into our buffer.
    unsafe {
        let p = win::GetCurrentProcess();
        if win::K32EnumProcessModules(p, mods.as_mut_ptr(), (mods.len() * 8) as u32, &mut needed) == 0 {
            return Vec::new();
        }
        let n = (needed as usize / 8).min(mods.len());
        let mut out = Vec::new();
        for &m in &mods[..n] {
            let mut name = [0u16; 260];
            if win::K32GetModuleBaseNameW(p, m, name.as_mut_ptr(), name.len() as u32) == 0 {
                continue;
            }
            let name = win::wide_to_string(&name);
            if name.to_ascii_lowercase().starts_with(buildid::MODULE_PREFIX) {
                out.push((name, m as u64));
            }
        }
        out
    }
}

/// Waits for the title image and checks its build. `None`: leave the game alone.
fn wait_for_build(r: &Live) -> Option<u64> {
    let start = Instant::now();
    loop {
        let images = find_title_images();
        if let Some((name, base)) = images.into_iter().next() {
            if let Err(e) = buildid::check_module_name(&name) {
                log(&format!("REFUSED: {e}. wheelprobe stays idle."));
                return None;
            }
            let mut h = vec![0u8; buildid::HEADER_BYTES];
            if !r.read(base, &mut h) {
                log("REFUSED: title image headers unreadable. wheelprobe stays idle.");
                return None;
            }
            if let Err(e) = buildid::check_headers(&h) {
                log(&format!("REFUSED: {name} headers do not match build 1.0.2.1: {e}. wheelprobe stays idle."));
                return None;
            }
            log(&format!("title image {name} at {base:#x}: build 1.0.2.1 confirmed"));
            return Some(base);
        }
        if start.elapsed().as_secs() > IMAGE_WAIT_S {
            log("no larp title image after 30 minutes; wheelprobe stays idle.");
            return None;
        }
        // SAFETY: plain Win32 call.
        unsafe { win::Sleep(250) };
    }
}

fn game_has_focus() -> bool {
    // SAFETY: plain Win32 calls.
    unsafe {
        let w = win::GetForegroundWindow();
        if w.is_null() {
            return false;
        }
        let mut pid = 0u32;
        win::GetWindowThreadProcessId(w, &mut pid);
        pid == win::GetCurrentProcessId()
    }
}

struct Keys {
    down: [bool; 3],
}

impl Keys {
    /// Rising edges of `[capture, back, watch]`, only while the game has focus.
    fn poll(&mut self, cfg: &Config) -> [bool; 3] {
        let focus = game_has_focus();
        let mut out = [false; 3];
        for (i, vk) in [cfg.key_capture, cfg.key_back, cfg.key_watch].into_iter().enumerate() {
            // SAFETY: plain Win32 call.
            let now = focus && unsafe { win::GetAsyncKeyState(vk) } as u16 & 0x8000 != 0;
            out[i] = now && !self.down[i];
            self.down[i] = now;
        }
        out
    }
}

struct Session {
    cfg: Config,
    r: Live,
    base: u64,
    dir: PathBuf,
    name: String,
    t0: Instant,
    seq: u32,
    next: usize,
    watch_started: Option<(Instant, String, u64)>,
    watch_runs: u32,
}

impl Session {
    fn limits(&self) -> chain::Limits {
        chain::Limits {
            vehicle_bytes: self.cfg.vehicle_bytes,
            component_bytes: self.cfg.component_bytes,
            follow_depth: self.cfg.follow_depth,
            follow_bytes: self.cfg.follow_bytes,
            max_regions: self.cfg.max_regions,
        }
    }

    fn current_action(&self) -> actions::Action {
        actions::ACTIONS.get(self.next).copied().unwrap_or(actions::Action {
            step: self.next as u32 + 1,
            label: "extra",
            countdown_s: 3,
            samples: 6,
            interval_ms: 100,
        })
    }

    fn capture(&mut self) {
        let a = self.current_action();
        log(&format!("step {} {}: countdown {} s", a.step, a.label, a.countdown_s));
        for _ in 0..a.countdown_s {
            beep(&self.cfg, 880, 80);
            // SAFETY: plain Win32 call.
            unsafe { win::Sleep(920) };
        }
        let v = match chain::resolve(&self.r, self.base) {
            Ok(v) => v,
            Err(e) => {
                log(&format!("step {} {}: NOT captured: {e}", a.step, a.label));
                beep(&self.cfg, 220, 700);
                return;
            }
        };
        beep(&self.cfg, 1760, 120);
        let regions = chain::regions(&self.r, &v, (self.base, u64::from(buildid::SIZE_OF_IMAGE)), &self.limits());
        let mut samples = Vec::with_capacity(a.samples as usize);
        let burst = Instant::now();
        for k in 0..a.samples {
            let due = u128::from(k) * u128::from(a.interval_ms);
            while burst.elapsed().as_millis() < due {
                // SAFETY: plain Win32 call.
                unsafe { win::Sleep(1) };
            }
            let play = chain::in_play(&self.r, self.base);
            samples.push(snap::take(&self.r, &regions, self.t0.elapsed().as_secs_f64(), unix_now(), play));
        }
        beep(&self.cfg, 1320, 80);
        beep(&self.cfg, 1760, 80);
        let mut written = 0;
        let mut faults = 0;
        for (k, s) in samples.iter().enumerate() {
            self.seq += 1;
            faults += s.faults.iter().filter(|&&f| f).count();
            let meta = snap::Meta {
                session: &self.name,
                seq: self.seq,
                step: a.step,
                label: a.label,
                sample: k as u32,
                samples: a.samples,
                interval_ms: a.interval_ms,
                image_base: self.base,
                build: buildid::BUILD_ID,
            };
            let json = snap::sidecar(&meta, &v, &regions, s);
            match snap::write(&self.dir, self.seq, &json, &s.bytes) {
                Ok(()) => written += 1,
                Err(e) => log(&format!("write failed: {e}")),
            }
        }
        let bytes: usize = regions.iter().map(|g| g.size).sum();
        log(&format!(
            "step {} {}: {written}/{} samples, {} regions, {bytes} B each, {} components, vehicle {:#x}, driver {}, region read faults {faults}",
            a.step,
            a.label,
            a.samples,
            regions.len(),
            v.components.len(),
            v.veh,
            v.driver,
        ));
        if !v.driver {
            log("  warning: the player does not look like the driver of this vehicle");
        }
        self.next += 1;
        if let Some(n) = actions::ACTIONS.get(self.next) {
            log(&format!("  next: step {} {}", n.step, n.label));
        } else {
            log("  script done; further presses capture steps labelled 'extra'");
        }
    }

    fn back(&mut self) {
        self.next = self.next.saturating_sub(1);
        let a = self.current_action();
        log(&format!("back: next capture is step {} {} again", a.step, a.label));
        beep(&self.cfg, 330, 150);
        beep(&self.cfg, 330, 150);
    }

    fn watch_toggle(&mut self) {
        if !self.cfg.watch_enabled {
            log("write-watch key pressed, but watch_enabled = 0 in wheelprobe.ini");
            return;
        }
        if watch::armed() {
            self.watch_stop("key");
            return;
        }
        let Some((region, off)) = config::split_target(&self.cfg.watch_target) else {
            log(&format!("write-watch: bad watch_target {:?} (want e.g. veh+1A4)", self.cfg.watch_target));
            return;
        };
        let v = match chain::resolve(&self.r, self.base) {
            Ok(v) => v,
            Err(e) => {
                log(&format!("write-watch: no vehicle: {e}"));
                return;
            }
        };
        let regions = chain::regions(&self.r, &v, (self.base, u64::from(buildid::SIZE_OF_IMAGE)), &self.limits());
        let Some(g) = regions.iter().find(|g| g.name == region) else {
            log(&format!("write-watch: region {region} not found for this vehicle"));
            return;
        };
        if off + u64::from(self.cfg.watch_len) > g.size as u64 {
            log(&format!("write-watch: offset {off:#x} is past region {region} ({:#x} B)", g.size));
            return;
        }
        let addr = g.addr + off;
        match watch::arm(addr, self.cfg.watch_len) {
            Ok(n) => {
                log(&format!(
                    "write-watch ARMED on {} = {addr:#x} ({} B) on {n} threads for {} s",
                    self.cfg.watch_target, self.cfg.watch_len, self.cfg.watch_seconds
                ));
                self.watch_started = Some((Instant::now(), self.cfg.watch_target.clone(), addr));
                beep(&self.cfg, 1200, 300);
            }
            Err(e) => log(&format!("write-watch: {e}")),
        }
    }

    fn watch_stop(&mut self, why: &str) {
        let Some((t, target, addr)) = self.watch_started.take() else { return };
        let (hits, total, dropped, n) = watch::disarm();
        self.watch_runs += 1;
        let image_end = self.base + u64::from(buildid::SIZE_OF_IMAGE);
        let rows: Vec<String> = hits
            .iter()
            .map(|&(rip, c)| {
                let rva = if rip >= self.base && rip < image_end { format!("{}", rip - self.base) } else { "null".into() };
                format!("{{\"rip_after\":{rip},\"rva_after\":{rva},\"hits\":{c}}}")
            })
            .collect();
        let json = format!(
            "{{\"format\":\"wheelprobe_watch/1\",\"session\":\"{}\",\"target\":\"{target}\",\"addr\":{addr},\"len\":{},\
\"seconds\":{:.2},\"stopped_by\":\"{why}\",\"total_hits\":{total},\"dropped\":{dropped},\"image_base\":{},\
\"note\":\"rip_after is the instruction after the write (data breakpoints trap after the store)\",\"rips\":[{}]}}\n",
            self.name,
            self.cfg.watch_len,
            t.elapsed().as_secs_f64(),
            self.base,
            rows.join(",")
        );
        let path = self.dir.join(format!("watch_{:02}.json", self.watch_runs));
        let _ = std::fs::create_dir_all(&self.dir);
        let ok = std::fs::write(&path, json).is_ok();
        log(&format!(
            "write-watch stopped ({why}) after {:.1} s, {n} threads cleared: {total} hits at {} RIPs{} -> {} {}",
            t.elapsed().as_secs_f64(),
            hits.len(),
            if dropped > 0 { format!(" ({dropped} hits at further RIPs not kept)") } else { String::new() },
            path.display(),
            if ok { "" } else { "(write FAILED)" }
        ));
        for (rip, c) in hits.iter().take(8) {
            if *rip >= self.base && *rip < image_end {
                log(&format!("  rva_after {:#010x}  {c} hits", rip - self.base));
            } else {
                log(&format!("  rip_after {rip:#x} (outside the title image)  {c} hits"));
            }
        }
        beep(&self.cfg, 600, 300);
    }

    fn run(&mut self) {
        let mut keys = Keys { down: [true; 3] };
        loop {
            let [cap, back, w] = keys.poll(&self.cfg);
            if cap {
                self.capture();
                keys.down = [true; 3]; // ignore keys held through the capture
            } else if back {
                self.back();
            } else if w {
                self.watch_toggle();
            }
            if let Some((t, _, _)) = &self.watch_started
                && t.elapsed().as_secs() >= u64::from(self.cfg.watch_seconds)
            {
                self.watch_stop("timeout");
            }
            // SAFETY: plain Win32 call.
            unsafe { win::Sleep(10) };
        }
    }
}

fn main_thread() {
    let mut cfg = Config::default();
    let ini = own_dir().map(|d| d.join("wheelprobe.ini"));
    let mut bad = Vec::new();
    if let Some(p) = &ini
        && let Ok(text) = std::fs::read_to_string(p)
    {
        bad = cfg.apply(&text);
    }
    if std::fs::create_dir_all(&cfg.out_dir).is_ok()
        && let Ok(f) = OpenOptions::new().create(true).append(true).open(cfg.out_dir.join("wheelprobe.log"))
        && let Ok(mut g) = LOG.lock()
    {
        *g = Some(f);
    }
    log(&format!(
        "wheelprobe {} loaded (ini {}); waiting for the title image",
        env!("CARGO_PKG_VERSION"),
        ini.as_ref().map(|p| p.display().to_string()).unwrap_or_else(|| "?".into())
    ));
    for b in bad {
        log(&format!("ini line ignored: {b}"));
    }
    let r = Live::new();
    let Some(base) = wait_for_build(&r) else { return };
    let start = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let name = format!("session-{start}");
    let dir = cfg.out_dir.join(&name);
    log(&format!(
        "ready: {} = capture next step, {} = step back, {} = write-watch ({}). Snapshots go to {}",
        vk_name(cfg.key_capture),
        vk_name(cfg.key_back),
        vk_name(cfg.key_watch),
        if cfg.watch_enabled { "enabled" } else { "disabled" },
        dir.display()
    ));
    log(&format!("  next: step 1 {}", actions::ACTIONS[0].label));
    let mut s = Session { cfg, r, base, dir, name, t0: Instant::now(), seq: 0, next: 0, watch_started: None, watch_runs: 0 };
    s.run();
}

fn vk_name(vk: i32) -> String {
    if (0x70..=0x87).contains(&vk) { format!("F{}", vk - 0x6F) } else { format!("VK {vk:#x}") }
}

unsafe extern "system" fn thread_entry(_: *mut c_void) -> u32 {
    if std::panic::catch_unwind(main_thread).is_err() {
        log("wheelprobe: internal error (panic caught); probe stopped, game untouched");
        if watch::armed() {
            watch::disarm();
        }
    }
    0
}

/// # Safety
/// Called by the Windows loader.
#[unsafe(no_mangle)]
pub unsafe extern "system" fn DllMain(module: win::HMODULE, reason: u32, _: *mut c_void) -> win::BOOL {
    if reason == win::DLL_PROCESS_ATTACH {
        SELF_MODULE.store(module as usize, Ordering::Release);
        // SAFETY: Win32 calls allowed under the loader lock (the new thread
        // only starts running once DllMain returns).
        unsafe {
            win::DisableThreadLibraryCalls(module);
            let h = win::CreateThread(std::ptr::null_mut(), 0, thread_entry, std::ptr::null_mut(), 0, std::ptr::null_mut());
            if !h.is_null() {
                win::CloseHandle(h);
            }
        }
    }
    1
}
