//! Bringing the user's deletions to the server (SYNC.md, sections 5 and 6): a document with no
//! name left anywhere goes to the server's trash, a deleted directory deletes its folder. Runs
//! after every other job of a round, so a document moved out of a deleted directory has left
//! its folder on the server before the folder goes.

use std::collections::HashSet;

use crate::api::{Client, Error};
use crate::first_sync::{RETRY_DOCUMENTS, SyncError};
use crate::local::LocalChange;
use crate::state::{Happened, Store};

fn offline(error: &Error) -> bool {
    error.code() == "network"
}

fn under(path: &str, folder: &str) -> bool {
    path.starts_with(folder) && path.as_bytes().get(folder.len()) == Some(&b'/')
}

/// What sending deletions came to.
#[derive(Debug, Default, PartialEq, Eq)]
pub struct Deleted {
    /// Documents now in the server's trash.
    pub documents: usize,
    pub folders: usize,
    /// Deleted documents the server changed meanwhile: the edit wins, they are downloaded again.
    pub restored: usize,
    /// What could not be deleted, with why; tried again next round.
    pub failed: Vec<(String, String)>,
}

/// The documents the comparison found gone from the library's sync folder: deleted on their
/// own, or with a deleted directory.
fn gone(
    library: &str,
    changes: &[LocalChange],
    store: &Store,
) -> Result<HashSet<String>, SyncError> {
    let mut gone = HashSet::new();
    let mut changed = HashSet::new();
    let mut folders = Vec::new();
    for change in changes {
        match change {
            LocalChange::Document {
                library: of,
                document,
                after,
                ..
            } if of == library => {
                changed.insert(document.clone());
                if after.is_empty() {
                    gone.insert(document.clone());
                }
            }
            LocalChange::FolderDeleted {
                library: of, path, ..
            } if of == library => folders.push(path.clone()),
            _ => {}
        }
    }
    // A document without a change of its own whose names were all in deleted directories.
    let mut names: std::collections::HashMap<String, Vec<String>> = Default::default();
    for name in store.all_names()? {
        names.entry(name.document).or_default().push(name.path);
    }
    for (document, paths) in names {
        if !changed.contains(&document)
            && paths
                .iter()
                .all(|path| folders.iter().any(|folder| under(path, folder)))
        {
            gone.insert(document);
        }
    }
    Ok(gone)
}

/// Whether every document of the library is gone from its sync folder, the folder itself still
/// there: rather a mistake (a folder emptied by another program, a backup restored wrongly)
/// than what the user wants on the server. The round asks before it sends such deletions.
/// A library with a single document is not asked about: deleting it is ordinary.
pub fn everything_gone(
    library: &str,
    changes: &[LocalChange],
    store: &Store,
) -> Result<bool, SyncError> {
    let (documents, _) = store.counts()?;
    Ok(documents > 1 && gone(library, changes, store)?.len() as i64 == documents)
}

/// Sends the library's settled deletions: documents with no name left anywhere to the trash,
/// then deleted directories' folders. A document the server changed since the base's revision
/// is not deleted: the edit wins, and it is downloaded again (SYNC.md, section 6, "both
/// changed"). A folder waits while a document of it that still exists somewhere has not left
/// it on the server yet (its move was refused, or waits): deleting it would trash that
/// document.
pub async fn send_deletions(
    client: &Client,
    library: &str,
    changes: &[LocalChange],
    store: &mut Store,
) -> Result<Deleted, SyncError> {
    let mut deleted = Deleted::default();
    let pending: HashSet<String> = store
        .uploads()?
        .into_iter()
        .filter_map(|upload| upload.document)
        .collect();
    let mut restore = store.list(RETRY_DOCUMENTS)?;
    for change in changes {
        let LocalChange::Document {
            library: of,
            document,
            before,
            after,
            ..
        } = change
        else {
            continue;
        };
        if of != library || !after.is_empty() || pending.contains(document) {
            continue;
        }
        let names = store.names_of(document)?;
        let Some(base) = names.first() else {
            continue;
        };
        let current = match client.details(std::slice::from_ref(document), &[]).await {
            Ok(details) => details
                .documents
                .into_iter()
                .find(|row| &row.id == document),
            Err(error) if offline(&error) => return Err(error.into()),
            Err(error) => {
                deleted.failed.push((
                    before.first().cloned().unwrap_or_default(),
                    error.code().to_owned(),
                ));
                continue;
            }
        };
        match current {
            // In the trash already, or unknown to the server: nothing to send.
            None => {}
            Some(row) if row.deleted => {}
            Some(row) if row.revision != base.revision => {
                restore.push(document.clone());
                deleted.restored += 1;
            }
            Some(_) => match client.delete_document(document).await {
                Ok(()) => {
                    deleted.documents += 1;
                    store.record(Happened::Deleted, &base.path, Some(document))?;
                }
                Err(error) if offline(&error) => return Err(error.into()),
                Err(error) => {
                    deleted.failed.push((
                        before.first().cloned().unwrap_or_default(),
                        error.code().to_owned(),
                    ));
                    continue;
                }
            },
        }
        store.replace_names(document, &[])?;
    }
    store.set_list(RETRY_DOCUMENTS, &restore)?;

    // Documents with a change not sent: still existing somewhere, maybe still in a deleted
    // directory's folder on the server.
    let unsent: HashSet<&String> = changes
        .iter()
        .filter_map(|change| match change {
            LocalChange::Document {
                document, after, ..
            } if !after.is_empty() => Some(document),
            _ => None,
        })
        .collect();
    for change in changes {
        let LocalChange::FolderDeleted {
            library: of,
            folder,
            path,
        } = change
        else {
            continue;
        };
        if of != library {
            continue;
        }
        let names = store.all_names()?;
        let waiting = names
            .iter()
            .any(|name| under(&name.path, path) && unsent.contains(&name.document));
        if waiting {
            continue;
        }
        match client.delete_folder(folder).await {
            Ok(()) | Err(Error::Api { status: 404, .. }) => {}
            Err(error) if offline(&error) => return Err(error.into()),
            Err(error) => {
                deleted.failed.push((path.clone(), error.code().to_owned()));
                continue;
            }
        }
        // The base forgets the folder, its subfolders, and the names in them.
        for (id, folder_path) in store.folders()? {
            if folder_path == *path || under(&folder_path, path) {
                store.remove_folder(&id)?;
            }
        }
        let mut documents: std::collections::HashMap<String, Vec<crate::state::Name>> =
            Default::default();
        for name in names {
            documents
                .entry(name.document.clone())
                .or_default()
                .push(name);
        }
        for (document, names) in documents {
            if names.iter().any(|name| under(&name.path, path)) {
                let rest: Vec<_> = names
                    .into_iter()
                    .filter(|name| !under(&name.path, path))
                    .collect();
                store.replace_names(&document, &rest)?;
            }
        }
        deleted.folders += 1;
    }
    Ok(deleted)
}
