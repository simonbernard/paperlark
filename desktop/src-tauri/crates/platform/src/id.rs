//! The document ID stored with each file, so the app recognizes a document after it was
//! moved, restored, or recreated (ARCHITECTURE.md, section 6.4). Hard links share it.

use std::io;
use std::path::Path;

#[cfg(target_os = "macos")]
const ATTRIBUTE: &str = "com.paperlark.id";
#[cfg(all(unix, not(target_os = "macos")))]
const ATTRIBUTE: &str = "user.paperlark.id";

/// The document ID stored with the file, if any.
pub fn document_id(path: &Path) -> io::Result<Option<String>> {
    let bytes = read(path)?;
    Ok(bytes.and_then(|bytes| String::from_utf8(bytes).ok()))
}

pub fn set_document_id(path: &Path, id: &str) -> io::Result<()> {
    write(path, id.as_bytes())
}

#[cfg(unix)]
fn read(path: &Path) -> io::Result<Option<Vec<u8>>> {
    xattr::get(path, ATTRIBUTE)
}

#[cfg(unix)]
fn write(path: &Path, value: &[u8]) -> io::Result<()> {
    xattr::set(path, ATTRIBUTE, value)
}

/// An Alternate Data Stream: `file.pdf:paperlark.id`.
#[cfg(windows)]
fn stream(path: &Path) -> std::path::PathBuf {
    let mut name = path.as_os_str().to_owned();
    name.push(":paperlark.id");
    name.into()
}

#[cfg(windows)]
fn read(path: &Path) -> io::Result<Option<Vec<u8>>> {
    match std::fs::read(stream(path)) {
        Ok(bytes) => Ok(Some(bytes)),
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            // The file itself must exist; only the stream may be missing.
            std::fs::metadata(path).map(|_| None)
        }
        Err(error) => Err(error),
    }
}

#[cfg(windows)]
fn write(path: &Path, value: &[u8]) -> io::Result<()> {
    std::fs::write(stream(path), value)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn the_id_travels_with_the_file_and_its_hard_links() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("Rechnung.pdf");
        let link = dir.path().join("Kopie.pdf");
        fs::write(&file, b"%PDF").unwrap();

        assert_eq!(document_id(&file).unwrap(), None);
        set_document_id(&file, "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21").unwrap();
        fs::hard_link(&file, &link).unwrap();
        let moved = dir.path().join("Umbenannt.pdf");
        fs::rename(&file, &moved).unwrap();

        for path in [&moved, &link] {
            assert_eq!(
                document_id(path).unwrap().as_deref(),
                Some("0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21")
            );
        }
    }

    #[test]
    fn a_missing_file_is_an_error() {
        let dir = tempfile::tempdir().unwrap();
        assert!(document_id(&dir.path().join("missing")).is_err());
    }
}
