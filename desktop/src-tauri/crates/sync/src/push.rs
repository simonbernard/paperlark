//! Bringing the user's new files and folders to the server (SYNC.md, sections 5 and 6, "new
//! files"): new directories become folders, new files uploads, and an upload the server made a
//! document of becomes a name in the base.

use std::collections::HashMap;
use std::path::Path;

use crate::api::{Client, UploadTarget};
use crate::first_sync::{SyncError, local, now, sha256_of};
use crate::local::{LocalChange, OnDisk, Scan};
use crate::state::{Happened, Name, Store, Upload, UploadState};

fn parent_of(path: &str) -> &str {
    path.rsplit_once('/').map_or("", |(parent, _)| parent)
}

fn name_of(path: &str) -> &str {
    path.rsplit_once('/').map_or(path, |(_, name)| name)
}

/// The server folder each directory stands for, by path.
fn folder_ids(store: &Store) -> Result<HashMap<String, String>, SyncError> {
    Ok(store
        .folders()?
        .into_iter()
        .map(|(id, path)| (path, id))
        .collect())
}

/// Where a file in `directory` goes; none where it can't go (yet): below the inbox folder, or
/// in a directory that is no server folder yet.
fn target(
    library: &str,
    directory: &str,
    inbox: &str,
    folders: &HashMap<String, String>,
) -> Option<UploadTarget> {
    let (folder, inbox) = if directory.is_empty() {
        (None, false)
    } else if directory == inbox {
        (None, true)
    } else if folders.contains_key(directory) {
        (Some(directory.to_owned()), false)
    } else {
        return None;
    };
    Some(UploadTarget::New {
        library: library.to_owned(),
        folder,
        inbox,
    })
}

/// Whether an answer of the server means the whole round has to wait for it.
fn offline(error: &crate::api::Error) -> bool {
    error.code() == "network"
}

/// Creates a server folder for each new directory of the library, parents first. Returns the
/// directories that could not become folders, with why; the next round tries again. A folder
/// the server has already (created elsewhere meanwhile) arrives with its changes and takes the
/// directory over.
pub async fn create_folders(
    client: &Client,
    library: &str,
    changes: &[LocalChange],
    scan: &Scan,
    store: &mut Store,
) -> Result<Vec<(String, String)>, SyncError> {
    let inbox = store.meta("inbox")?.unwrap_or_default();
    let mut failed = Vec::new();
    for change in changes {
        let LocalChange::NewFolder { library: of, path } = change else {
            continue;
        };
        if of != library || path == &inbox || path.starts_with(&format!("{inbox}/")) {
            continue;
        }
        let Some(identity) = scan.directories.get(path) else {
            continue;
        };
        let parent = parent_of(path);
        let folders = folder_ids(store)?;
        // A folder already, e.g. created by a call before in this round.
        if folders.contains_key(path.as_str()) {
            continue;
        }
        let parent_id = match parent {
            "" => None,
            parent => match folders.get(parent) {
                Some(id) => Some(id.as_str()),
                // Its parent could not be created; it waits for it.
                None => continue,
            },
        };
        match client
            .create_folder(name_of(path), parent_id, library)
            .await
        {
            Ok(folder) => store.put_folder(&folder.id, path, identity)?,
            Err(error) if offline(&error) => return Err(error.into()),
            Err(error) => failed.push((path.clone(), error.code().to_owned())),
        }
    }
    Ok(failed)
}

/// What the uploads of a round came to.
#[derive(Debug, Default, PartialEq, Eq)]
pub struct Pushed {
    /// Files sent this round.
    pub sent: usize,
    /// Files sent that the server has not made a document of yet.
    pub pending: usize,
    /// Files the server refused, with its reason; sent again once they change.
    pub rejected: Vec<(String, String)>,
    /// Files that could not be sent, with why; tried again next round.
    pub failed: Vec<(String, String)>,
}

/// Sends the library's new files that settled (`changes`, from `local::observe`). A copy with
/// the same name and content as its document waits: it is that document filed once more, which
/// a later version sends as such.
pub async fn upload_new_files(
    client: &Client,
    library: &str,
    changes: &[LocalChange],
    scan: &Scan,
    store: &mut Store,
) -> Result<Pushed, SyncError> {
    let inbox = store.meta("inbox")?.unwrap_or_default();
    let folders = folder_ids(store)?;
    let known: HashMap<String, Upload> = store
        .uploads()?
        .into_iter()
        .map(|upload| (upload.path.clone(), upload))
        .collect();
    let mut pushed = Pushed::default();
    for change in changes {
        let LocalChange::NewFile {
            library: of, path, ..
        } = change
        else {
            continue;
        };
        let Some(file) = scan.files.get(path).filter(|_| of == library) else {
            continue;
        };
        // Sent already, or refused while it was the same file.
        match known.get(path) {
            Some(upload) if upload.state == UploadState::Pending => continue,
            Some(upload) if same_file(upload, file) => continue,
            _ => {}
        }
        // Became a document since the comparison.
        if store.document_at(path)?.is_some() {
            continue;
        }
        let Some(target) = target(library, parent_of(path), &inbox, &folders) else {
            continue;
        };
        let mut code = None;
        let sent = client
            .upload(&file.absolute, name_of(path), &target, file.modified)
            .await;
        let (upload_id, state, sha256) = match sent {
            Ok((status, sha256)) => (Some(status.upload_id), UploadState::Pending, sha256),
            Err(error) if offline(&error) => return Err(error.into()),
            // Refused before it was even stored: too large, or nothing the library takes.
            Err(error) if refused(&error) => {
                let sha256 = sha256_of(&file.absolute).map_err(local(format!("read {path}")))?;
                code = Some(error.code().to_owned());
                (None, UploadState::Rejected, sha256)
            }
            Err(error) => {
                pushed.failed.push((path.clone(), error.code().to_owned()));
                continue;
            }
        };
        pushed.sent += usize::from(state == UploadState::Pending);
        store.put_upload(&Upload {
            path: path.clone(),
            upload_id,
            state,
            identity: file.identity.clone(),
            size: file.size,
            modified: file.modified,
            sha256,
            started: now(),
            document: None,
            code,
        })?;
    }
    Ok(pushed)
}

/// Counts the uploads waiting for the server and the files it refused into `pushed`.
pub fn tally(store: &Store, pushed: &mut Pushed) -> Result<(), SyncError> {
    pushed.pending = 0;
    pushed.rejected.clear();
    for upload in store.uploads()? {
        match upload.state {
            UploadState::Pending => pushed.pending += 1,
            UploadState::Rejected => pushed.rejected.push((
                upload.path,
                upload.code.unwrap_or_else(|| "upload_refused".to_owned()),
            )),
        }
    }
    Ok(())
}

/// Sends the new content of the library's documents the user edited and settled on, each as
/// a new version of its document (SYNC.md, section 6). If the server has a newer revision
/// meanwhile, it is sent again on top of that: the version that reaches the server last wins.
pub async fn upload_edits(
    client: &Client,
    library: &str,
    changes: &[LocalChange],
    scan: &Scan,
    store: &mut Store,
) -> Result<Pushed, SyncError> {
    let known = store.uploads()?;
    let mut pushed = Pushed::default();
    for change in changes {
        let LocalChange::Document {
            library: of,
            document,
            after,
            to_library: None,
            edited: Some(sha256),
            ..
        } = change
        else {
            continue;
        };
        if of != library
            || known
                .iter()
                .any(|upload| upload.document.as_deref() == Some(document.as_str()))
        {
            continue;
        }
        let names = store.names_of(document)?;
        let Some(base) = names.first() else {
            continue;
        };
        // The file with the new content; none if it changed again since the comparison.
        let Some((path, file)) = edited_file(&names, after, scan, sha256)? else {
            continue;
        };
        if known
            .iter()
            .any(|upload| upload.path == path && same_file(upload, file))
        {
            continue;
        }
        let mut revision = base.revision;
        let mut sent = None;
        for _ in 0..2 {
            let target = UploadTarget::Version {
                document: document.clone(),
                expected_revision: revision,
            };
            match client
                .upload(&file.absolute, name_of(&path), &target, file.modified)
                .await
            {
                Err(crate::api::Error::Api { status: 409, .. }) => {
                    match current_revision(client, document).await? {
                        Some(current) => revision = current,
                        None => break,
                    }
                }
                other => {
                    sent = Some(other);
                    break;
                }
            }
        }
        let mut code = None;
        let (upload_id, state, sent_sha256) = match sent {
            Some(Ok((status, sha256))) => (Some(status.upload_id), UploadState::Pending, sha256),
            Some(Err(error)) if offline(&error) => return Err(error.into()),
            Some(Err(error)) if refused(&error) => {
                code = Some(error.code().to_owned());
                (None, UploadState::Rejected, sha256.clone())
            }
            Some(Err(error)) => {
                pushed.failed.push((path.clone(), error.code().to_owned()));
                continue;
            }
            None => {
                pushed
                    .failed
                    .push((path.clone(), "revision_conflict".to_owned()));
                continue;
            }
        };
        pushed.sent += usize::from(state == UploadState::Pending);
        store.put_upload(&Upload {
            path: path.clone(),
            upload_id,
            state,
            identity: file.identity.clone(),
            size: file.size,
            modified: file.modified,
            sha256: sent_sha256,
            started: now(),
            document: Some(document.clone()),
            code,
        })?;
    }
    Ok(pushed)
}

/// The document's revision on the server now.
async fn current_revision(client: &Client, document: &str) -> Result<Option<i64>, SyncError> {
    match client.details(&[document.to_owned()], &[]).await {
        Ok(details) => Ok(details
            .documents
            .into_iter()
            .find(|row| row.id == document)
            .map(|row| row.revision)),
        Err(error) if offline(&error) => Err(error.into()),
        Err(_) => Ok(None),
    }
}

/// Of a document's names on disk, the file with the new content `sha256`: one that is not
/// the base's file anymore, the newest first.
fn edited_file<'a>(
    names: &[Name],
    after: &[String],
    scan: &'a Scan,
    sha256: &str,
) -> Result<Option<(String, &'a OnDisk)>, SyncError> {
    let mut candidates: Vec<(&String, &OnDisk)> = after
        .iter()
        .filter_map(|path| scan.files.get(path).map(|file| (path, file)))
        .filter(|(_, file)| {
            !names.iter().any(|name| {
                name.identity == file.identity
                    && name.size == file.size
                    && name.modified == file.modified
            })
        })
        .collect();
    candidates.sort_by_key(|(_, file)| std::cmp::Reverse(file.modified));
    for (path, file) in candidates {
        if sha256_of(&file.absolute).map_err(local(format!("read {path}")))? == sha256 {
            return Ok(Some((path.clone(), file)));
        }
    }
    Ok(None)
}

/// Whether the server refused a file for what it is, not for the moment.
fn refused(error: &crate::api::Error) -> bool {
    matches!(
        error,
        crate::api::Error::Api {
            status: 413 | 415 | 422,
            ..
        }
    )
}

fn same_file(upload: &Upload, file: &OnDisk) -> bool {
    upload.identity == file.identity && upload.size == file.size && upload.modified == file.modified
}

/// Asks the server about each file sent and not yet a document. One it made a document of
/// gets the document's ID in its metadata and becomes its name in the base, where it is now
/// (found by its identity if it moved meanwhile, recorded where it was if it is gone, which
/// the next comparison shows as deleted). One the server refused waits until it changes.
///
/// Returns whether every upload could be asked: if not, a document the server made of one may
/// be unknown to the base, and the server's new documents must wait, or it would be
/// downloaded as a second file.
pub async fn poll_uploads(
    client: &Client,
    root: &Path,
    scan: &Scan,
    store: &mut Store,
) -> Result<bool, SyncError> {
    let mut complete = true;
    for upload in store.uploads()? {
        // Refused: forgotten once the file is gone or changed, then it is new again.
        if upload.state == UploadState::Rejected {
            if scan
                .files
                .get(&upload.path)
                .is_none_or(|file| !same_file(&upload, file))
            {
                store.remove_upload(&upload.path)?;
            }
            continue;
        }
        let Some(upload_id) = upload.upload_id.as_deref() else {
            continue;
        };
        let status = match client.upload_status(upload_id).await {
            Ok(status) => status,
            Err(error) if offline(&error) => return Err(error.into()),
            // The server forgot it: the file is simply new again.
            Err(crate::api::Error::Api { status: 404, .. }) => {
                store.remove_upload(&upload.path)?;
                continue;
            }
            Err(_) => {
                complete = false;
                continue;
            }
        };
        match status.document_id {
            Some(document) => {
                let registered = match upload.document {
                    Some(_) => {
                        register_version(client, root, scan, store, &upload, &document).await?
                    }
                    None => register(client, root, scan, store, &upload, &document).await?,
                };
                complete &= registered;
            }
            None if status.state == "failed" => {
                let code = status
                    .steps
                    .iter()
                    .find_map(|step| step.error_code.clone())
                    .unwrap_or_else(|| "step_failed".to_owned());
                store.put_upload(&Upload {
                    state: UploadState::Rejected,
                    code: Some(code),
                    ..upload.clone()
                })?;
                let _ = client.dismiss_upload(upload_id).await;
            }
            None => {}
        }
    }
    Ok(complete)
}

/// Makes the file of a finished upload the document's name in the base. False if the server
/// could not say what the document is.
async fn register(
    client: &Client,
    root: &Path,
    scan: &Scan,
    store: &mut Store,
    upload: &Upload,
    document: &str,
) -> Result<bool, SyncError> {
    let details = match client.details(&[document.to_owned()], &[]).await {
        Ok(details) => details,
        Err(error) if offline(&error) => return Err(error.into()),
        Err(_) => return Ok(false),
    };
    let Some(row) = details.documents.into_iter().find(|row| row.id == document) else {
        return Ok(false);
    };
    let found = find(scan, upload);
    // Size and time as sent: if the file changed since, the next comparison sees an edit.
    let path = match found {
        Some((path, _)) => {
            paperlark_platform::set_document_id(&root.join(&path), document)
                .map_err(local(format!("mark {path}")))?;
            path
        }
        None => upload.path.clone(),
    };
    let folder = folder_ids(store)?.get(parent_of(&path)).cloned();
    store.record(Happened::Uploaded, &path, Some(document))?;
    store.replace_names(
        document,
        &[Name {
            path,
            document: document.to_owned(),
            folder,
            identity: upload.identity.clone(),
            size: upload.size,
            modified: upload.modified,
            sha256: row.sha256,
            revision: row.revision,
        }],
    )?;
    store.remove_upload(&upload.path)?;
    Ok(true)
}

/// Where the file of an upload is now: at its path, or moved, found by its identity.
fn find<'a>(scan: &'a Scan, upload: &Upload) -> Option<(String, &'a OnDisk)> {
    scan.files
        .get(&upload.path)
        .filter(|file| file.identity == upload.identity)
        .map(|file| (upload.path.clone(), file))
        .or_else(|| {
            scan.files
                .iter()
                .find(|(_, file)| file.identity == upload.identity)
                .map(|(path, file)| (path.clone(), file))
        })
}

/// Makes the file of a finished new version the document's file: the base takes its place,
/// content, and revision. If the file is gone meanwhile, the base stays as it was, and the
/// server's new version arrives as a change of its own.
async fn register_version(
    client: &Client,
    root: &Path,
    scan: &Scan,
    store: &mut Store,
    upload: &Upload,
    document: &str,
) -> Result<bool, SyncError> {
    let Some(row) = ({
        let details = match client.details(&[document.to_owned()], &[]).await {
            Ok(details) => details,
            Err(error) if offline(&error) => return Err(error.into()),
            Err(_) => return Ok(false),
        };
        details.documents.into_iter().find(|row| row.id == document)
    }) else {
        return Ok(false);
    };
    let Some((path, _)) = find(scan, upload) else {
        store.remove_upload(&upload.path)?;
        return Ok(true);
    };
    paperlark_platform::set_document_id(&root.join(&path), document)
        .map_err(local(format!("mark {path}")))?;
    let mut names = store.names_of(document)?;
    for name in &mut names {
        name.identity = upload.identity.clone();
        name.size = upload.size;
        name.modified = upload.modified;
        name.sha256 = row.sha256.clone();
        name.revision = row.revision;
    }
    store.replace_names(document, &names)?;
    store.remove_upload(&upload.path)?;
    store.record(Happened::Sent, &path, Some(document))?;
    Ok(true)
}
