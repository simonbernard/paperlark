//! Putting a document's file in place, for the first sync and later rounds alike: download it,
//! check it, mark it, date it, and link it under all its names.

use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use crate::api::{Client, SnapshotDocument};
use crate::first_sync::{SyncError, local, modified};
use crate::state::Name;

/// Downloads at the same time; enough to keep a home server busy without flooding it.
pub(crate) const DOWNLOADS: usize = 4;

/// Downloads a document into `temporary`, checks its bytes, and marks it with its ID;
/// a photo gets the day it was taken as its modification time.
pub(crate) async fn fetch(
    client: &Client,
    temporary: &Path,
    document: &SnapshotDocument,
) -> Result<PathBuf, SyncError> {
    let file = temporary.join(&document.id);
    let sha256 = client.download(&document.id, &file).await?;
    if sha256 != document.sha256 {
        let _ = fs::remove_file(&file);
        return Err(SyncError::Damaged(document.filename.clone()));
    }
    paperlark_platform::set_document_id(&file, &document.id)
        .map_err(local(format!("mark {}", document.filename)))?;
    date(&file, document).map_err(local(format!("date {}", document.filename)))?;
    Ok(file)
}

/// Gives a photo the day it was taken as its modification time (noon UTC, so the day is the
/// same in every time zone people live in); other documents keep theirs.
pub(crate) fn date(file: &Path, document: &SnapshotDocument) -> io::Result<()> {
    let Some(time) = document.taken_on.as_deref().and_then(noon_of) else {
        return Ok(());
    };
    if fs::metadata(file)?.modified().ok() == Some(time) {
        return Ok(());
    }
    fs::File::options()
        .write(true)
        .open(file)?
        .set_modified(time)
}

/// Noon UTC of a day given as YYYY-MM-DD.
fn noon_of(day: &str) -> Option<SystemTime> {
    let mut parts = day.splitn(3, '-').map(|part| part.parse::<i64>().ok());
    let (year, month, day) = (parts.next()??, parts.next()??, parts.next()??);
    if !(1..=12).contains(&month) || !(1..=31).contains(&day) {
        return None;
    }
    // Days since 1970-01-01 (Howard Hinnant's days_from_civil).
    let year = if month <= 2 { year - 1 } else { year };
    let era = year.div_euclid(400);
    let of_era = year - era * 400;
    let of_year = (153 * ((month + 9) % 12) + 2) / 5 + day - 1;
    let of_cycle = of_era * 365 + of_era / 4 - of_era / 100 + of_year;
    let days = era * 146_097 + of_cycle - 719_468;
    let seconds = days * 86_400 + 12 * 3_600;
    (seconds >= 0).then(|| UNIX_EPOCH + Duration::from_secs(seconds as u64))
}

/// Whether the file at `path` is this document's, by the ID it carries.
pub(crate) fn is_ours(path: &Path, id: &str) -> bool {
    matches!(paperlark_platform::document_id(path), Ok(Some(found)) if found == id)
}

/// Puts `source` under each target path and returns the names for the base. `base` holds the
/// document's names so far: a name that only changes its letter case is renamed (one file to
/// macOS and Windows). A path held by a file Paperlark doesn't know is left alone and
/// added to `skipped`.
pub(crate) fn link(
    root: &Path,
    document: &SnapshotDocument,
    targets: &[(String, Option<String>)],
    source: &Path,
    base: &[Name],
    skipped: &mut Vec<String>,
) -> Result<Vec<Name>, SyncError> {
    let identity =
        paperlark_platform::identity(source).map_err(local("read the downloaded file"))?;
    let mut names = Vec::new();
    for (path, folder) in targets {
        let target = root.join(path);
        if let Some(old) = base
            .iter()
            .find(|name| name.path != *path && name.path.to_lowercase() == path.to_lowercase())
            && paperlark_platform::identity(&root.join(&old.path))
                .is_ok_and(|found| found == identity)
        {
            fs::rename(root.join(&old.path), &target).map_err(local(format!("rename {path}")))?;
        }
        if target.exists() {
            let same = paperlark_platform::identity(&target).is_ok_and(|found| found == identity);
            if !same {
                if !is_ours(&target, &document.id) {
                    skipped.push(path.clone());
                    continue;
                }
                fs::remove_file(&target).map_err(local(format!("replace {path}")))?;
            }
        }
        if !target.exists() {
            if let Some(parent) = target.parent() {
                fs::create_dir_all(parent)
                    .map_err(local(format!("create the folder of {path}")))?;
            }
            fs::hard_link(source, &target).map_err(local(format!("link {path}")))?;
        }
        let metadata = fs::metadata(&target).map_err(local(format!("read {path}")))?;
        names.push(Name {
            path: path.clone(),
            document: document.id.clone(),
            folder: folder.clone(),
            identity: identity.clone(),
            size: metadata.len() as i64,
            modified: modified(&metadata),
            sha256: document.sha256.clone(),
            revision: document.revision,
        });
    }
    Ok(names)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_day_becomes_its_noon() {
        let noon =
            |day| noon_of(day).map(|time| time.duration_since(UNIX_EPOCH).unwrap().as_secs());
        assert_eq!(noon("1970-01-01"), Some(43_200));
        assert_eq!(noon("2015-04-10"), Some(1_428_667_200));
        assert_eq!(noon("2024-02-29"), Some(1_709_208_000));
        assert_eq!(noon("2024-13-01"), None);
        assert_eq!(noon("soon"), None);
    }
}
