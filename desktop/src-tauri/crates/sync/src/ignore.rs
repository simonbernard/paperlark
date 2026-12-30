//! Names the sync never touches: what the system and programs leave behind (SYNC.md, step 2).

use std::ffi::OsStr;

/// Whether a file or directory of this name stays out of the sync, with everything in it.
pub fn is_ignored(name: &OsStr) -> bool {
    let name = name.to_string_lossy();
    let lower = name.to_lowercase();
    name.starts_with('.')                       // hidden, .DS_Store, .paperlark-…
        || name.starts_with("~$")               // Office lock files
        || name == "Icon\r"                     // macOS custom folder icon
        || lower == "thumbs.db"
        || lower == "desktop.ini"
        || lower.ends_with(".tmp")
        || lower.ends_with(".part")
        || lower.ends_with(".crdownload") // downloads in progress
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn system_and_temporary_files_are_ignored_documents_are_not() {
        for name in [
            ".DS_Store",
            ".hidden",
            "~$Brief.docx",
            "Thumbs.db",
            "Desktop.ini",
            "x.TMP",
            "a.pdf.part",
            "Icon\r",
        ] {
            assert!(is_ignored(OsStr::new(name)), "{name:?}");
        }
        for name in ["Rechnung.pdf", "Steuer 2025", "photo.heic", "tmp.pdf"] {
            assert!(!is_ignored(OsStr::new(name)), "{name:?}");
        }
    }
}
