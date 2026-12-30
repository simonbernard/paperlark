//! Whether a folder may become a sync folder (SYNC.md, section 2).

use std::io;
use std::path::{Path, PathBuf};

use walkdir::WalkDir;

use crate::ignore::is_ignored;

/// Why a folder can't be a sync folder; each names what to do about it.
#[derive(Debug, thiserror::Error)]
pub enum Problem {
    #[error("the folder does not exist")]
    Missing,
    #[error("the folder can't be written: {0}")]
    NotWritable(io::Error),
    /// Another sync folder is inside it, or it is inside another.
    #[error("the folder is inside the other sync folder, or contains it")]
    Nested,
    #[error("the folder is on a network share")]
    Network,
    #[error("the folder is synced by {0}")]
    Cloud(&'static str),
    #[error("hard links don't work in this folder")]
    NoHardLinks,
    /// Holds files Paperlark doesn't know; only empty or synced folders may be chosen.
    #[error("the folder holds {0} files without a Paperlark document ID")]
    Unknown(usize),
}

impl Problem {
    /// The stable name the interface shows its own text for.
    pub fn code(&self) -> &'static str {
        match self {
            Problem::Missing => "folder_missing",
            Problem::NotWritable(_) => "folder_not_writable",
            Problem::Nested => "folder_nested",
            Problem::Network => "folder_on_network",
            Problem::Cloud(_) => "folder_in_cloud",
            Problem::NoHardLinks => "folder_no_hard_links",
            Problem::Unknown(_) => "folder_not_empty",
        }
    }
}

/// Checks `path` as a sync folder, beside the other one if it is set; returns the folder's
/// canonical path, which the app stores.
pub fn check(path: &Path, other: Option<&Path>) -> Result<PathBuf, Problem> {
    let path = path.canonicalize().map_err(|_| Problem::Missing)?;
    if !path.is_dir() {
        return Err(Problem::Missing);
    }
    if let Some(other) = other.and_then(|other| other.canonicalize().ok())
        && (path.starts_with(&other) || other.starts_with(&path))
    {
        return Err(Problem::Nested);
    }
    // Before anything is written there.
    if paperlark_platform::is_network(&path) {
        return Err(Problem::Network);
    }
    if let Some(service) = paperlark_platform::cloud_service(&path) {
        return Err(Problem::Cloud(service));
    }
    if !paperlark_platform::supports_hard_links(&path).map_err(Problem::NotWritable)? {
        return Err(Problem::NoHardLinks);
    }
    match unknown_files(&path) {
        0 => Ok(path),
        count => Err(Problem::Unknown(count)),
    }
}

/// Files without a document ID, leaving out ignored names and everything inside them.
fn unknown_files(path: &Path) -> usize {
    WalkDir::new(path)
        .min_depth(1)
        .into_iter()
        .filter_entry(|entry| !is_ignored(entry.file_name()))
        .filter_map(Result::ok)
        .filter(|entry| entry.file_type().is_file())
        .filter(|entry| !matches!(paperlark_platform::document_id(entry.path()), Ok(Some(_))))
        .count()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn an_empty_folder_may_be_chosen() {
        let dir = tempfile::tempdir().unwrap();
        let chosen = check(dir.path(), None).unwrap();
        assert_eq!(chosen, dir.path().canonicalize().unwrap());
    }

    #[test]
    fn synced_files_and_ignored_ones_are_fine_unknown_files_are_not() {
        let dir = tempfile::tempdir().unwrap();
        fs::create_dir_all(dir.path().join("Haus/.cache")).unwrap();
        fs::write(dir.path().join(".DS_Store"), b"").unwrap();
        fs::write(dir.path().join("Haus/.cache/x"), b"").unwrap();
        let synced = dir.path().join("Haus/Rechnung.pdf");
        fs::write(&synced, b"%PDF").unwrap();
        paperlark_platform::set_document_id(&synced, "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21")
            .unwrap();
        assert!(check(dir.path(), None).is_ok());

        fs::write(dir.path().join("Haus/Fremd.pdf"), b"%PDF").unwrap();
        fs::write(dir.path().join("Brief.docx"), b"").unwrap();
        assert!(matches!(check(dir.path(), None), Err(Problem::Unknown(2))));
    }

    #[test]
    fn folders_inside_each_other_are_rejected() {
        let dir = tempfile::tempdir().unwrap();
        let inner = dir.path().join("Fotos");
        fs::create_dir(&inner).unwrap();

        assert!(matches!(
            check(&inner, Some(dir.path())),
            Err(Problem::Nested)
        ));
        assert!(matches!(
            check(dir.path(), Some(&inner)),
            Err(Problem::Nested)
        ));
        let beside = tempfile::tempdir().unwrap();
        assert!(check(beside.path(), Some(&inner)).is_ok());
    }

    #[test]
    fn a_missing_folder_is_rejected() {
        let dir = tempfile::tempdir().unwrap();
        assert!(matches!(
            check(&dir.path().join("missing"), None),
            Err(Problem::Missing)
        ));
    }
}
