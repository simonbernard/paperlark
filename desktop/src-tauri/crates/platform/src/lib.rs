//! File system features the sync relies on, behind one interface for macOS, Windows, and Linux.

mod id;
mod location;

pub use id::{document_id, set_document_id};

/// A file's identity, the same for all its hard links and kept when it is renamed or moved:
/// device and inode, or on Windows the volume and file index.
pub fn identity(path: &Path) -> io::Result<String> {
    Ok(match file_id::get_file_id(path)? {
        file_id::FileId::Inode {
            device_id,
            inode_number,
        } => format!("{device_id}:{inode_number}"),
        file_id::FileId::LowRes {
            volume_serial_number,
            file_index,
        } => {
            format!("{volume_serial_number}:{file_index}")
        }
        file_id::FileId::HighRes {
            volume_serial_number,
            file_id,
        } => {
            format!("{volume_serial_number}:{file_id}")
        }
    })
}
pub use location::{cloud_service, cloud_service_in, is_network};

use std::fs;
use std::io::{self, Write};
use std::path::Path;
use std::process;

/// Whether `dir` can hold several names of one file (ARCHITECTURE.md, section 6.4).
///
/// Writes a probe file, links a second name to it, and checks that a change through one
/// name shows through the other. Fails only if `dir` itself cannot be written; a file
/// system without hard links (FAT, many network shares) answers `false`.
pub fn supports_hard_links(dir: &Path) -> io::Result<bool> {
    let first = dir.join(format!(".paperlark-probe-{}", process::id()));
    let second = dir.join(format!(".paperlark-probe-{}-link", process::id()));
    fs::write(&first, b"a")?;
    let result = probe(&first, &second);
    let _ = fs::remove_file(&second);
    fs::remove_file(&first)?;
    result
}

fn probe(first: &Path, second: &Path) -> io::Result<bool> {
    if fs::hard_link(first, second).is_err() {
        return Ok(false);
    }
    fs::OpenOptions::new()
        .append(true)
        .open(first)?
        .write_all(b"b")?;
    Ok(fs::read(second)? == b"ab")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_temp_dir_supports_hard_links_and_leaves_nothing_behind() {
        let dir = tempfile::tempdir().unwrap();
        assert!(supports_hard_links(dir.path()).unwrap());
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 0);
    }

    #[test]
    fn hard_links_share_an_identity_copies_do_not() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("a");
        fs::write(&file, b"x").unwrap();
        fs::hard_link(&file, dir.path().join("b")).unwrap();
        fs::copy(&file, dir.path().join("c")).unwrap();

        let a = identity(&file).unwrap();
        assert_eq!(a, identity(&dir.path().join("b")).unwrap());
        assert_ne!(a, identity(&dir.path().join("c")).unwrap());
    }

    #[test]
    fn missing_dir_is_an_error() {
        let dir = tempfile::tempdir().unwrap();
        assert!(supports_hard_links(&dir.path().join("missing")).is_err());
    }
}
