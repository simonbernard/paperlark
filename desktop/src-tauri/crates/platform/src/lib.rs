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

use std::io;
use std::path::Path;

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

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
    fn a_missing_file_has_no_identity() {
        let dir = tempfile::tempdir().unwrap();
        assert!(identity(&dir.path().join("missing")).is_err());
    }
}
