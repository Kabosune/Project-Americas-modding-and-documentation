//! Runs wheelprobe's build check on files on disk (read only), e.g. larp's
//! cached `larp-image-*.dll` copies, to show which images the mod would
//! accept. Exit code 0 when every file is accepted, 1 otherwise.
//!
//!     buildcheck D:\Games\Larp\cache\images\larp-image-*.dll
//!     buildcheck --headers-only D:\Games\GTA6\game_scarlett_master.exe

use std::io::Read;
use std::path::Path;

use wheelprobe::buildid;

fn main() {
    let mut headers_only = false;
    let mut all_ok = true;
    let mut any = false;
    for arg in std::env::args().skip(1) {
        if arg == "--headers-only" {
            headers_only = true;
            continue;
        }
        any = true;
        let path = Path::new(&arg);
        let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
        let mut h = vec![0u8; buildid::HEADER_BYTES];
        let n = std::fs::File::open(path).and_then(|mut f| f.read(&mut h));
        let verdict = match n {
            Err(e) => Err(format!("cannot read: {e}")),
            Ok(n) => {
                h.truncate(n);
                let name_check = if headers_only { Ok(()) } else { buildid::check_module_name(&name) };
                name_check.and_then(|()| buildid::check_headers(&h))
            }
        };
        match verdict {
            Ok(()) => println!("ACCEPT  {name}"),
            Err(e) => {
                all_ok = false;
                println!("REFUSE  {name}: {e}");
            }
        }
    }
    if !any {
        eprintln!("usage: buildcheck [--headers-only] <image>...");
        std::process::exit(2);
    }
    std::process::exit(if all_ok { 0 } else { 1 });
}
