//! What differs between macOS/Linux and Windows (W7): private files and folders, opening without following a link,
//! and the private control channel the toolkit (core/mesh/net.py) talks to.
//!
//! - Unix: `ctl.sock` in the data folder, mode 0600; files 0600 and folders 0700; O_NOFOLLOW.
//! - Windows: a named pipe `\\.\pipe\turtle-net-<random>` whose name is written to `ctl.pipe` in the data folder.
//!   Its access list comes from `--pipe-sddl` (the toolkit passes: deny Turtle's task turns, allow SYSTEM and this
//!   Windows account only), default SYSTEM + the pipe's owner; remote clients refused; the first instance is ours or
//!   we do not start (no one can sit on the name before us). The data folder's private list is set by the toolkit
//!   (lib/win makes 0o700 folders private); files and folders made here inherit it. Opening never follows a link
//!   (FILE_FLAG_OPEN_REPARSE_POINT; the caller then refuses anything that is not a plain file).
use std::path::{Path, PathBuf};

#[cfg(unix)]
mod imp {
    use super::*;
    use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};

    pub fn mkdir_private(p: &Path) -> std::io::Result<()> {
        std::fs::DirBuilder::new().mode(0o700).create(p)
    }

    pub fn mkdir_all_private(p: &Path) -> std::io::Result<()> {
        std::fs::DirBuilder::new().recursive(true).mode(0o700).create(p)?;
        std::fs::set_permissions(p, std::fs::Permissions::from_mode(0o700))
    }

    pub fn open_read_nofollow(p: &Path) -> std::io::Result<std::fs::File> {
        std::fs::OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW).open(p)
    }

    pub fn create_new_private(p: &Path) -> std::io::Result<std::fs::File> {
        std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(p)
    }

    pub type Stream = tokio::net::UnixStream;

    pub struct Control {
        listener: tokio::net::UnixListener,
        sock: PathBuf,
    }

    pub struct Marker {
        path: PathBuf,
        id: Option<(u64, u64)>,
    }

    impl Marker {
        pub fn still_ours(&self) -> bool {
            let now = std::fs::symlink_metadata(&self.path).map(|m| (m.dev(), m.ino())).ok();
            now.is_some() && now == self.id
        }
    }

    impl Control {
        pub fn bind(dir: &Path, _sddl: Option<&str>) -> Result<Control, String> {
            let sock = dir.join("ctl.sock");
            let _ = std::fs::remove_file(&sock);
            let listener = tokio::net::UnixListener::bind(&sock).map_err(|e| format!("control socket: {e}"))?;
            std::fs::set_permissions(&sock, std::fs::Permissions::from_mode(0o600)).map_err(|e| e.to_string())?;
            Ok(Control { listener, sock })
        }

        pub fn marker(&self) -> Marker {
            let id = std::fs::symlink_metadata(&self.sock).map(|m| (m.dev(), m.ino())).ok();
            Marker { path: self.sock.clone(), id }
        }

        pub async fn accept(&mut self) -> Result<Stream, String> {
            self.listener.accept().await.map(|(s, _)| s).map_err(|e| e.to_string())
        }

        /// After an accept error: nothing to rebuild for a Unix listener.
        pub fn recover(&mut self) {}
    }
}

#[cfg(windows)]
mod imp {
    use super::*;
    use std::os::windows::fs::OpenOptionsExt;
    use tokio::net::windows::named_pipe::{NamedPipeServer, ServerOptions};
    use windows_sys::Win32::Security::{
        Authorization::ConvertStringSecurityDescriptorToSecurityDescriptorW, SECURITY_ATTRIBUTES,
    };

    const FILE_FLAG_OPEN_REPARSE_POINT: u32 = 0x0020_0000;
    // SYSTEM and the pipe's owner (OWNER RIGHTS): used only when the toolkit passes no list
    const DEFAULT_SDDL: &str = "D:P(A;;GA;;;SY)(A;;GA;;;OW)";

    pub fn mkdir_private(p: &Path) -> std::io::Result<()> {
        std::fs::create_dir(p)
    }

    pub fn mkdir_all_private(p: &Path) -> std::io::Result<()> {
        std::fs::create_dir_all(p)
    }

    pub fn open_read_nofollow(p: &Path) -> std::io::Result<std::fs::File> {
        std::fs::OpenOptions::new().read(true).custom_flags(FILE_FLAG_OPEN_REPARSE_POINT).open(p)
    }

    pub fn create_new_private(p: &Path) -> std::io::Result<std::fs::File> {
        std::fs::OpenOptions::new().write(true).create_new(true).custom_flags(FILE_FLAG_OPEN_REPARSE_POINT).open(p)
    }

    pub type Stream = NamedPipeServer;

    pub struct Control {
        name: String,
        next: NamedPipeServer,
        sd: usize, // the security descriptor (LocalAlloc'd once, kept for the life of the process)
        mark: PathBuf,
    }

    pub struct Marker {
        path: PathBuf,
        name: String,
    }

    impl Marker {
        /// Gone or naming another pipe: stop. Any other read error (a virus scanner holding the file a moment) is
        /// not a reason to stop (W7 r1).
        pub fn still_ours(&self) -> bool {
            match std::fs::read_to_string(&self.path) {
                Ok(s) => s.trim() == self.name,
                Err(e) => e.kind() != std::io::ErrorKind::NotFound,
            }
        }
    }

    fn descriptor(sddl: &str) -> Result<usize, String> {
        let w: Vec<u16> = sddl.encode_utf16().chain(std::iter::once(0)).collect();
        let mut sd: *mut core::ffi::c_void = std::ptr::null_mut();
        // SAFETY: w is NUL-terminated; sd receives a LocalAlloc'd descriptor that we keep for the process's life
        let ok = unsafe { ConvertStringSecurityDescriptorToSecurityDescriptorW(w.as_ptr(), 1, &mut sd, std::ptr::null_mut()) };
        if ok == 0 || sd.is_null() {
            return Err(format!("control pipe: bad access list ({})", std::io::Error::last_os_error()));
        }
        Ok(sd as usize)
    }

    fn instance(name: &str, sd: usize, first: bool) -> std::io::Result<NamedPipeServer> {
        let mut sa = SECURITY_ATTRIBUTES {
            nLength: std::mem::size_of::<SECURITY_ATTRIBUTES>() as u32,
            lpSecurityDescriptor: sd as *mut core::ffi::c_void,
            bInheritHandle: 0,
        };
        let mut o = ServerOptions::new();
        o.first_pipe_instance(first).reject_remote_clients(true).max_instances(64);
        // SAFETY: sa and the descriptor it points to are valid for the duration of the call
        unsafe { o.create_with_security_attributes_raw(name, &mut sa as *mut SECURITY_ATTRIBUTES as *mut _) }
    }

    impl Control {
        pub fn bind(dir: &Path, sddl: Option<&str>) -> Result<Control, String> {
            let sd = descriptor(sddl.unwrap_or(DEFAULT_SDDL))?;
            let name = format!(r"\\.\pipe\turtle-net-{:016x}{:016x}", rand::random::<u64>(), rand::random::<u64>());
            let next = instance(&name, sd, true).map_err(|e| format!("control pipe: {e}"))?;
            // the toolkit finds the pipe by this file; replacing or removing it stops us (watchdog)
            let mark = dir.join("ctl.pipe");
            let tmp = dir.join(format!(".ctl.pipe.{:016x}.tmp", rand::random::<u64>()));
            std::fs::write(&tmp, format!("{name}\n")).map_err(|e| e.to_string())?;
            std::fs::rename(&tmp, &mark).map_err(|e| e.to_string())?;
            Ok(Control { name, next, sd, mark })
        }

        pub fn marker(&self) -> Marker {
            Marker { path: self.mark.clone(), name: self.name.clone() }
        }

        pub async fn accept(&mut self) -> Result<Stream, String> {
            self.next.connect().await.map_err(|e| format!("control pipe: {e}"))?;
            let fresh = instance(&self.name, self.sd, false).map_err(|e| format!("control pipe: {e}"))?;
            Ok(std::mem::replace(&mut self.next, fresh))
        }

        /// After an accept error (a client that closed before we answered: ERROR_NO_DATA): drop the waiting instance
        /// and wait on a new one. If none can be made now, the next accept tries again.
        pub fn recover(&mut self) {
            if let Ok(fresh) = instance(&self.name, self.sd, false) {
                self.next = fresh;
            }
        }
    }

}

pub use imp::*;
