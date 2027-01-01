//! The first sync of a sync folder: the server's state onto an empty disk (SYNC.md, section 2).

use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::{self, Read};
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;

use futures_util::{StreamExt, stream};
use sha2::{Digest, Sha256};

use crate::api::{Client, Snapshot, SnapshotDocument};
use crate::place::{DOWNLOADS, fetch, link};
use crate::state::Store;

/// Where downloads wait until they are complete and checked; ignored by the sync (leading dot),
/// and on the same volume, so they can be linked into place.
pub(crate) const TEMPORARY: &str = ".paperlark-downloads";
/// Documents and folders a round should try again, because a file was in the way or an error
/// kept them from being put in place; see `pull`.
pub(crate) const RETRY_DOCUMENTS: &str = "retry_documents";
pub(crate) const RETRY_FOLDERS: &str = "retry_folders";
/// The sync folder's own identity, to notice another directory in its place.
pub(crate) const ROOT_IDENTITY: &str = "root_identity";

#[derive(Debug, thiserror::Error)]
pub enum SyncError {
    #[error(transparent)]
    Api(#[from] crate::api::Error),
    #[error("{0}: {1}")]
    Local(String, io::Error),
    #[error("the base could not be written: {0}")]
    Store(#[from] rusqlite::Error),
    /// The bytes that arrived are not the document's; nothing was put in place.
    #[error("the download of {0} was damaged")]
    Damaged(String),
    #[error("the sync folder is gone")]
    RootMissing,
    #[error("another folder is in the sync folder's place")]
    RootReplaced,
}

impl SyncError {
    /// The stable name the interface shows its own text for.
    pub fn code(&self) -> &str {
        match self {
            SyncError::Api(error) => error.code(),
            SyncError::Local(..) => "local_file_failed",
            SyncError::Store(_) => "storage_failed",
            SyncError::Damaged(_) => "download_damaged",
            SyncError::RootMissing => "sync_folder_missing",
            SyncError::RootReplaced => "sync_folder_replaced",
        }
    }

    /// The server can't be reached: the whole round waits, nothing is given up on.
    pub fn is_offline(&self) -> bool {
        self.code() == "network"
    }
}

pub(crate) fn local(what: impl Into<String>) -> impl FnOnce(io::Error) -> SyncError {
    let what = what.into();
    move |error| SyncError::Local(what, error)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Progress {
    pub done: usize,
    pub total: usize,
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Outcome {
    pub documents: usize,
    pub names: usize,
    /// Paths where a file Paperlark doesn't know already lies; left untouched, tried again.
    pub skipped: Vec<String>,
}

/// Brings the server's documents of `library` into `root`, a folder `setup::check` accepted.
/// `inbox` names the inbox folder; it is kept for later rounds.
pub async fn first_sync(
    client: &Client,
    root: &Path,
    library: &str,
    inbox: &str,
    store: &mut Store,
    progress: &mut (dyn FnMut(Progress) + Send),
) -> Result<Outcome, SyncError> {
    let snapshot = client.snapshot().await?;
    let folders = make_folders(&snapshot, root, library, inbox, store)?;
    let temporary = root.join(TEMPORARY);
    fs::create_dir_all(&temporary).map_err(local("create the download folder"))?;

    let documents: Vec<&SnapshotDocument> = snapshot
        .documents
        .iter()
        .filter(|document| document.library == library)
        .collect();
    let total = documents.len();
    // Names already given out, as the case-insensitive file systems of macOS and Windows see them.
    let mut taken = HashSet::new();
    let plans: Vec<_> = documents
        .into_iter()
        .map(|document| {
            let targets = targets(document, &folders, inbox, &mut taken);
            // A sync that was interrupted, or a reinstall, left the file already in place.
            let existing = targets
                .iter()
                .map(|(path, _)| root.join(path))
                .find(|path| is_this_document(path, document));
            (document, targets, existing)
        })
        .collect();

    let mut outcome = Outcome::default();
    let mut retry = Vec::new();
    progress(Progress { done: 0, total });
    // Several downloads at once; each document is put in place as soon as its file is there.
    // Collected first: a stream that made them from borrowed plans could not be proven safe
    // to run on other threads.
    let arrivals: Vec<_> = plans
        .into_iter()
        .map(|(document, targets, existing)| {
            arrive(client, &temporary, document, targets, existing)
        })
        .collect();
    let mut arrivals = stream::iter(arrivals).buffer_unordered(DOWNLOADS);
    while let Some((document, targets, source)) = arrivals.next().await {
        let (source, downloaded) = source?;
        let skipped_before = outcome.skipped.len();
        let names = link(root, document, &targets, &source, &[], &mut outcome.skipped)?;
        if outcome.skipped.len() > skipped_before {
            retry.push(document.id.clone());
        }
        if downloaded {
            let _ = fs::remove_file(&source);
        }
        store.put_names(&names)?;
        outcome.documents += 1;
        outcome.names += names.len();
        progress(Progress {
            done: outcome.documents,
            total,
        });
    }
    drop(arrivals);

    let _ = fs::remove_dir_all(&temporary);
    store.set_list(RETRY_DOCUMENTS, &retry)?;
    store.set_list(RETRY_FOLDERS, &[])?;
    store.set_meta("inbox", inbox)?;
    store.set_meta("change", &snapshot.change.to_string())?;
    store.set_meta("root", &root.to_string_lossy())?;
    store.set_meta(
        ROOT_IDENTITY,
        &paperlark_platform::identity(root).map_err(local("read the sync folder"))?,
    )?;
    store.set_meta("library", library)?;
    store.set_meta("synced_at", &now().to_string())?;
    Ok(outcome)
}

type Targets = Vec<(String, Option<String>)>;

/// A document's file, from disk or downloaded, ready to be linked under its names.
async fn arrive<'a>(
    client: &Client,
    temporary: &Path,
    document: &'a SnapshotDocument,
    targets: Targets,
    existing: Option<PathBuf>,
) -> (
    &'a SnapshotDocument,
    Targets,
    Result<(PathBuf, bool), SyncError>,
) {
    let source = match existing {
        Some(path) => Ok((path, false)),
        None => fetch(client, temporary, document)
            .await
            .map(|path| (path, true)),
    };
    (document, targets, source)
}

/// Creates the library's directories, parents first, and the inbox folder; returns the
/// relative path of each server folder.
fn make_folders(
    snapshot: &Snapshot,
    root: &Path,
    library: &str,
    inbox: &str,
    store: &Store,
) -> Result<HashMap<String, String>, SyncError> {
    let mut folders: Vec<_> = snapshot
        .folders
        .iter()
        .filter(|folder| folder.library == library)
        .collect();
    folders.sort_by_key(|folder| folder.path.matches('/').count());
    for folder in &folders {
        let directory = root.join(&folder.path);
        fs::create_dir_all(&directory).map_err(local(format!("create {}", folder.path)))?;
        let identity = paperlark_platform::identity(&directory)
            .map_err(local(format!("read {}", folder.path)))?;
        store.put_folder(&folder.id, &folder.path, &identity)?;
    }
    fs::create_dir_all(root.join(inbox)).map_err(local("create the inbox folder"))?;
    Ok(folders
        .into_iter()
        .map(|folder| (folder.id.clone(), folder.path.clone()))
        .collect())
}

/// Where a document's names go: one per folder, else the inbox folder or the root.
fn targets(
    document: &SnapshotDocument,
    folders: &HashMap<String, String>,
    inbox: &str,
    taken: &mut HashSet<String>,
) -> Vec<(String, Option<String>)> {
    wanted_paths(document, folders, inbox)
        .into_iter()
        .map(|(path, folder)| (free(&path, taken), folder))
        .collect()
}

/// The paths the server gives a document's names, before making them unique on this disk.
pub(crate) fn wanted_paths(
    document: &SnapshotDocument,
    folders: &HashMap<String, String>,
    inbox: &str,
) -> Vec<(String, Option<String>)> {
    if !document.memberships.is_empty() {
        document
            .memberships
            .iter()
            .filter_map(|membership| {
                let folder = folders.get(&membership.folder_id)?;
                Some((
                    format!("{folder}/{}", membership.filename),
                    Some(membership.folder_id.clone()),
                ))
            })
            .collect()
    } else if document.inbox {
        vec![(format!("{inbox}/{}", document.filename), None)]
    } else {
        vec![(document.filename.clone(), None)]
    }
}

/// `path`, or "name (2).pdf" and so on if another document already has it here.
/// The server keeps names unique per folder and in the root, but not in the inbox.
fn free(path: &str, taken: &mut HashSet<String>) -> String {
    let mut candidate = path.to_owned();
    let mut number = 2;
    while !taken.insert(candidate.to_lowercase()) {
        candidate = numbered(path, number);
        number += 1;
    }
    candidate
}

/// "name (2).pdf" for "name.pdf".
pub(crate) fn numbered(path: &str, number: usize) -> String {
    match path.rsplit_once('.') {
        Some((stem, extension)) if !stem.ends_with('/') && !stem.is_empty() => {
            format!("{stem} ({number}).{extension}")
        }
        _ => format!("{path} ({number})"),
    }
}

/// Whether `path` already holds exactly this document: its ID, size, and content.
fn is_this_document(path: &Path, document: &SnapshotDocument) -> bool {
    let Ok(Some(id)) = paperlark_platform::document_id(path) else {
        return false;
    };
    id == document.id
        && fs::metadata(path).is_ok_and(|metadata| metadata.len() as i64 == document.size_bytes)
        && sha256_of(path).is_ok_and(|sha256| sha256 == document.sha256)
}

pub fn sha256_of(path: &Path) -> io::Result<String> {
    let mut file = fs::File::open(path)?;
    let mut hash = Sha256::new();
    let mut buffer = vec![0; 1 << 16];
    loop {
        let read = file.read(&mut buffer)?;
        if read == 0 {
            return Ok(crate::hex(&hash.finalize()));
        }
        hash.update(&buffer[..read]);
    }
}

pub(crate) fn modified(metadata: &fs::Metadata) -> i64 {
    metadata
        .modified()
        .ok()
        .and_then(|time| time.duration_since(UNIX_EPOCH).ok())
        .map_or(0, |duration| duration.as_nanos() as i64)
}

/// Seconds since 1970.
pub fn now() -> i64 {
    std::time::SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |duration| duration.as_secs() as i64)
}

/// The base of a sync folder, in the app's data directory.
pub fn store_path(data: &Path, library: &str) -> PathBuf {
    data.join("sync").join(format!("{library}.sqlite"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_taken_name_gets_a_number() {
        let mut taken = HashSet::new();
        assert_eq!(free("Eingang/Scan.pdf", &mut taken), "Eingang/Scan.pdf");
        assert_eq!(free("Eingang/scan.PDF", &mut taken), "Eingang/scan (2).PDF");
        assert_eq!(free("Eingang/Scan.pdf", &mut taken), "Eingang/Scan (3).pdf");
        assert_eq!(free("README", &mut taken), "README");
        assert_eq!(free("readme", &mut taken), "readme (2)");
    }
}
