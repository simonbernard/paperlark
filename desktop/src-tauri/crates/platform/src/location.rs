//! Where a folder lies: inside a cloud sync folder, or on a network share. The app rejects
//! both as sync folders (ARCHITECTURE.md, section 6.4): another sync service would fight
//! over the same files, and file system events are unreliable on network shares.

use std::path::Path;

/// Files and folders a sync client keeps at the root of the folders it syncs.
const MARKERS: &[(&str, &str)] = &[
    (".dropbox", "Dropbox"),
    (".dropbox.cache", "Dropbox"),
    (".tmp.drivedownload", "Google Drive"),
    (".tmp.driveupload", "Google Drive"),
    (".nextcloudsync.log", "Nextcloud"),
    (".owncloudsync.log", "ownCloud"),
    (".sync_journal.db", "Nextcloud"),
    (".pcloud", "pCloud"),
];

/// Folders directly in the home folder that the usual clients sync, by name prefix.
const HOME_FOLDERS: &[(&str, &str)] = &[
    ("Dropbox", "Dropbox"),
    ("OneDrive", "OneDrive"),
    ("Google Drive", "Google Drive"),
    ("iCloudDrive", "iCloud Drive"),
    ("Nextcloud", "Nextcloud"),
    ("pCloud Drive", "pCloud"),
    ("Box Sync", "Box"),
];

/// The cloud service that syncs `path`, if one does.
pub fn cloud_service(path: &Path) -> Option<&'static str> {
    let home = std::env::home_dir()?;
    cloud_service_in(path, &home).or_else(|| windows_onedrive(path))
}

/// Like [`cloud_service`], with the home folder given, for tests.
pub fn cloud_service_in(path: &Path, home: &Path) -> Option<&'static str> {
    for folder in path.ancestors() {
        for (marker, service) in MARKERS {
            if folder.join(marker).exists() {
                return Some(service);
            }
        }
    }
    let inside = path.strip_prefix(home).ok()?;
    let mut parts = inside
        .components()
        .map(|part| part.as_os_str().to_string_lossy());
    let first = parts.next()?;
    // macOS: services built on the File Provider live in ~/Library/CloudStorage/<Service>-<account>,
    // iCloud Drive in ~/Library/Mobile Documents.
    if first == "Library" {
        return match parts.next()?.as_ref() {
            "CloudStorage" => {
                let account = parts.next()?;
                Some(
                    HOME_FOLDERS
                        .iter()
                        .chain(&[("GoogleDrive", "Google Drive"), ("Box", "Box")])
                        .find(|(prefix, _)| account.starts_with(prefix))
                        .map_or("a cloud service", |(_, service)| service),
                )
            }
            "Mobile Documents" => Some("iCloud Drive"),
            _ => None,
        };
    }
    // macOS: with "Desktop & Documents Folders" turned on, iCloud Drive syncs both.
    if (first == "Desktop" || first == "Documents")
        && home
            .join("Library/Mobile Documents/com~apple~CloudDocs")
            .join(first.as_ref())
            .exists()
    {
        return Some("iCloud Drive");
    }
    // Box Drive's folder is just "Box"; as a prefix it would also match e.g. "Boxen".
    if first == "Box" {
        return Some("Box");
    }
    HOME_FOLDERS
        .iter()
        .find(|(prefix, _)| first.starts_with(prefix))
        .map(|(_, service)| *service)
}

/// Windows names the OneDrive folders in environment variables.
fn windows_onedrive(path: &Path) -> Option<&'static str> {
    if !cfg!(windows) {
        return None;
    }
    ["OneDrive", "OneDriveConsumer", "OneDriveCommercial"]
        .iter()
        .filter_map(std::env::var_os)
        .any(|root| path.starts_with(root))
        .then_some("OneDrive")
}

/// Whether `path` lies on a network share (SMB, NFS, AFP, WebDAV, …).
pub fn is_network(path: &Path) -> bool {
    network(path).unwrap_or(false)
}

#[cfg(target_os = "macos")]
fn network(path: &Path) -> Option<bool> {
    let info = statfs(path)?;
    let name: Vec<u8> = info
        .f_fstypename
        .iter()
        .take_while(|&&c| c != 0)
        .map(|&c| c as u8)
        .collect();
    let name = String::from_utf8_lossy(&name);
    Some(matches!(
        name.as_ref(),
        "smbfs" | "nfs" | "afpfs" | "webdav" | "cifs" | "ftp"
    ))
}

#[cfg(all(unix, not(target_os = "macos")))]
fn network(path: &Path) -> Option<bool> {
    // Linux file system magic numbers (statfs(2)).
    const NETWORK: &[u64] = &[
        0x6969,      // NFS
        0x517B,      // SMB
        0xFF53_4D42, // CIFS
        0xFE53_4D42, // SMB2
        0x5346_414F, // AFS
        0x00C3_6400, // Ceph
        0x7375_7245, // Coda
    ];
    let info = statfs(path)?;
    let kind = (info.f_type as u64) & 0xFFFF_FFFF;
    Some(NETWORK.contains(&kind))
}

#[cfg(unix)]
fn statfs(path: &Path) -> Option<libc::statfs> {
    use std::ffi::CString;
    use std::os::unix::ffi::OsStrExt;
    let path = CString::new(path.as_os_str().as_bytes()).ok()?;
    let mut info = std::mem::MaybeUninit::<libc::statfs>::uninit();
    // SAFETY: `path` is a valid C string and `info` has room for one statfs.
    let result = unsafe { libc::statfs(path.as_ptr(), info.as_mut_ptr()) };
    // SAFETY: statfs filled `info` when it returned 0.
    (result == 0).then(|| unsafe { info.assume_init() })
}

#[cfg(windows)]
fn network(path: &Path) -> Option<bool> {
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::Storage::FileSystem::{GetDriveTypeW, GetVolumePathNameW};
    const DRIVE_REMOTE: u32 = 4;

    let text = path.as_os_str().to_string_lossy();
    // \\server\share, or its extended form \\?\UNC\server\share; \\?\C:\ is local.
    if text.starts_with(r"\\?\UNC\") || (text.starts_with(r"\\") && !text.starts_with(r"\\?\")) {
        return Some(true);
    }
    let wide: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
    let mut root = vec![0u16; 1024];
    // SAFETY: both buffers are valid, `wide` ends in 0, and `root` holds 1024 characters.
    let found = unsafe { GetVolumePathNameW(wide.as_ptr(), root.as_mut_ptr(), root.len() as u32) };
    if found == 0 {
        return None;
    }
    // SAFETY: GetVolumePathNameW wrote a 0-terminated root path into `root`.
    Some(unsafe { GetDriveTypeW(root.as_ptr()) } == DRIVE_REMOTE)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn a_marker_in_any_parent_names_the_service() {
        let home = tempfile::tempdir().unwrap();
        let synced = home.path().join("Sachen");
        fs::create_dir_all(synced.join("Archiv/2025")).unwrap();
        fs::write(synced.join(".dropbox"), b"").unwrap();

        assert_eq!(
            cloud_service_in(&synced.join("Archiv/2025"), home.path()),
            Some("Dropbox")
        );
    }

    #[test]
    fn known_folders_in_the_home_folder() {
        let home = tempfile::tempdir().unwrap();
        let home = home.path();
        let cases = [
            (
                "Library/CloudStorage/OneDrive-Personal/Paperlark",
                Some("OneDrive"),
            ),
            (
                "Library/CloudStorage/GoogleDrive-a@b.c/Paperlark",
                Some("Google Drive"),
            ),
            (
                "Library/Mobile Documents/com~apple~CloudDocs/Paperlark",
                Some("iCloud Drive"),
            ),
            ("Dropbox (Privat)/Paperlark", Some("Dropbox")),
            ("Documents/Paperlark", None),
            ("Paperlark/Dokumente", None),
        ];
        for (inside, expected) in cases {
            assert_eq!(
                cloud_service_in(&home.join(inside), home),
                expected,
                "{inside}"
            );
        }
    }

    #[test]
    fn documents_synced_by_icloud() {
        let home = tempfile::tempdir().unwrap();
        fs::create_dir_all(
            home.path()
                .join("Library/Mobile Documents/com~apple~CloudDocs/Documents"),
        )
        .unwrap();

        assert_eq!(
            cloud_service_in(&home.path().join("Documents/Paperlark"), home.path()),
            Some("iCloud Drive")
        );
    }

    #[test]
    fn a_local_temp_folder_is_not_on_the_network() {
        let dir = tempfile::tempdir().unwrap();
        assert!(!is_network(dir.path()));
    }
}
