//! Bringing the user's renames and moves to the server (SYNC.md, section 6, "the user's
//! changes"): a document's place on disk compared with the base becomes one call that renames
//! it and moves it into a folder, the root, the inbox, or the other library. Once the server
//! has done it, the base takes the place from the disk; what the server makes of it (a name
//! taken gets " (2)", the inbox sorts it) arrives with its changes. Folders moved on disk are
//! moved on the server, and the inbox folder comes back if it went.

use std::collections::{BTreeSet, HashMap};
use std::path::Path;

use crate::api::{Client, DocumentChange, Error};
use crate::first_sync::{SyncError, local};
use crate::local::{LocalChange, OnDisk, Scan};
use crate::state::{Happened, Name, Store, Upload, UploadState};

fn parent_of(path: &str) -> &str {
    path.rsplit_once('/').map_or("", |(parent, _)| parent)
}

fn name_of(path: &str) -> &str {
    path.rsplit_once('/').map_or(path, |(_, name)| name)
}

/// What a directory stands for on the server.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
enum Place {
    Root,
    Inbox,
    Folder(String),
}

/// Where the names in a library's sync folder are on the server; none for a directory that is
/// no server folder yet (its folder job comes first, or failed).
struct Places {
    inbox: String,
    folders: HashMap<String, String>,
}

impl Places {
    fn of(store: &Store) -> Result<Self, SyncError> {
        Ok(Self {
            inbox: store.meta("inbox")?.unwrap_or_default(),
            folders: store
                .folders()?
                .into_iter()
                .map(|(id, path)| (path, id))
                .collect(),
        })
    }

    fn place(&self, path: &str) -> Option<Place> {
        match parent_of(path) {
            "" => Some(Place::Root),
            directory if directory == self.inbox => Some(Place::Inbox),
            directory => self.folders.get(directory).cloned().map(Place::Folder),
        }
    }

    fn all(&self, paths: &[String]) -> Option<BTreeSet<Place>> {
        paths.iter().map(|path| self.place(path)).collect()
    }
}

/// What sending names came to.
#[derive(Debug, Default, PartialEq, Eq)]
pub struct Sent {
    /// Documents whose names the server has now.
    pub documents: usize,
    /// Documents that could not be sent, with why; tried again next round.
    pub failed: Vec<(String, String)>,
}

fn offline(error: &Error) -> bool {
    error.code() == "network"
}

/// The base's names of a document after the server took the names on disk: their paths and
/// places, the file and content as in the base (an edit is sent on its own).
fn names_now(
    document: &str,
    after: &[String],
    places: &Places,
    base: &Name,
    scan: &Scan,
) -> Vec<Name> {
    after
        .iter()
        .map(|path| {
            let file: Option<&OnDisk> = scan.files.get(path);
            Name {
                path: path.clone(),
                document: document.to_owned(),
                folder: match places.place(path) {
                    Some(Place::Folder(id)) => Some(id),
                    _ => None,
                },
                identity: file.map_or_else(|| base.identity.clone(), |file| file.identity.clone()),
                size: file.map_or(base.size, |file| file.size),
                modified: file.map_or(base.modified, |file| file.modified),
                sha256: base.sha256.clone(),
                revision: base.revision,
            }
        })
        .collect()
}

/// Sends the library's settled renames and moves of documents that stay in it. A
/// document with new content waits until that is sent; one in a directory that is no server
/// folder yet waits for its folder.
pub async fn send_names(
    client: &Client,
    library: &str,
    changes: &[LocalChange],
    scan: &Scan,
    store: &mut Store,
) -> Result<Sent, SyncError> {
    let places = Places::of(store)?;
    let pending: Vec<String> = store
        .uploads()?
        .into_iter()
        .filter_map(|upload| upload.document)
        .collect();
    let mut sent = Sent::default();
    for change in changes {
        let LocalChange::Document {
            library: of,
            document,
            before,
            after,
            to_library: None,
            edited: None,
        } = change
        else {
            continue;
        };
        if of != library || after.is_empty() || pending.contains(document) {
            continue;
        }
        let (Some(was), Some(is)) = (places.all(before), places.all(after)) else {
            continue;
        };
        let names = store.names_of(document)?;
        let Some(base) = names.first() else {
            continue;
        };
        let change = change_for(&base.path, &after[0], &was, &is);
        if change == DocumentChange::default() {
            continue;
        }
        match client.update_document(document, &change).await {
            Ok(()) => {
                let now = names_now(document, after, &places, base, scan);
                store.replace_names(document, &now)?;
                store.record(Happened::Moved, &after[0], Some(document))?;
                sent.documents += 1;
            }
            Err(error) if offline(&error) => return Err(error.into()),
            Err(error) => sent
                .failed
                .push((after[0].clone(), error.code().to_owned())),
        }
    }
    Ok(sent)
}

/// What changed for the server: the file name, and the place, a folder, the root, or the
/// inbox, which sends it through the inbox again.
fn change_for(
    before: &str,
    after: &str,
    was: &BTreeSet<Place>,
    is: &BTreeSet<Place>,
) -> DocumentChange {
    let mut change = DocumentChange::default();
    if name_of(before) != name_of(after) {
        change.filename = Some(name_of(after).to_owned());
    }
    if was != is {
        match is.iter().next() {
            Some(Place::Folder(folder)) => change.folder = Some(Some(folder.clone())),
            Some(Place::Root) => change.folder = Some(None),
            Some(Place::Inbox) => change.inbox = Some(true),
            None => {}
        }
    }
    change
}

/// Sends the settled moves of documents from this library into the other one: filed into a
/// folder there, or into its root (the photos' root too, not the date folder the server
/// would choose). The base of `from` forgets them, the base of `to` gets their names.
///
/// One the server refuses there (the photos take images only) stays where the user put it,
/// and is the document where it was on the server: it is recorded like a refused upload in
/// `to`, shown as not accepted, and sent again only once it moves or changes.
pub async fn send_library_moves(
    client: &Client,
    from: (&str, &mut Store),
    to: (&str, &mut Store, &Scan),
    changes: &[LocalChange],
) -> Result<Sent, SyncError> {
    let (from_library, from_store) = from;
    let (to_library, to_store, to_scan) = to;
    let places = Places::of(to_store)?;
    let mut sent = Sent::default();
    for change in changes {
        let LocalChange::Document {
            library: of,
            document,
            after,
            to_library: Some(target),
            edited: None,
            ..
        } = change
        else {
            continue;
        };
        if of != from_library || target != to_library || after.is_empty() {
            continue;
        }
        let Some(is) = places.all(after) else {
            continue;
        };
        let names = from_store.names_of(document)?;
        let Some(base) = names.first().cloned() else {
            continue;
        };
        let files: Vec<(&String, &OnDisk)> = after
            .iter()
            .filter_map(|path| to_scan.files.get(path).map(|file| (path, file)))
            .collect();
        let refused_before = to_store.uploads()?.iter().any(|upload| {
            upload.state == UploadState::Rejected
                && files.iter().any(|(path, file)| {
                    upload.path == **path
                        && upload.identity == file.identity
                        && upload.size == file.size
                        && upload.modified == file.modified
                })
        });
        if refused_before {
            continue;
        }
        match move_one(client, document, to_library, &is).await {
            Ok(()) => {
                from_store.replace_names(document, &[])?;
                let now = names_now(document, after, &places, &base, to_scan);
                to_store.replace_names(document, &now)?;
                to_store.record(Happened::Moved, &after[0], Some(document))?;
                sent.documents += 1;
            }
            Err(error) if offline(&error) => return Err(error.into()),
            Err(Error::Api {
                status: 422, code, ..
            }) => {
                for (path, file) in &files {
                    to_store.put_upload(&Upload {
                        path: (*path).clone(),
                        upload_id: None,
                        state: UploadState::Rejected,
                        identity: file.identity.clone(),
                        size: file.size,
                        modified: file.modified,
                        sha256: base.sha256.clone(),
                        started: crate::first_sync::now(),
                        document: Some(document.clone()),
                        code: Some(code.clone()),
                    })?;
                }
            }
            Err(error) => sent
                .failed
                .push((after[0].clone(), error.code().to_owned())),
        }
    }
    Ok(sent)
}

async fn move_one(
    client: &Client,
    document: &str,
    library: &str,
    is: &BTreeSet<Place>,
) -> Result<(), Error> {
    // Into a folder there, or its root (also for its inbox folder): where the user put it.
    let folder = is.iter().find_map(|place| match place {
        Place::Folder(folder) => Some(folder.clone()),
        _ => None,
    });
    let change = DocumentChange {
        library: Some(library.to_owned()),
        folder: Some(folder),
        ..DocumentChange::default()
    };
    client.update_document(document, &change).await
}

/// Sends the library's settled renames and moves of directories, parents first: each is one
/// change of its folder, whose documents keep their names (SYNC.md, section 5). One whose new
/// parent is no server folder yet waits for it.
pub async fn move_folders(
    client: &Client,
    library: &str,
    changes: &[LocalChange],
    store: &mut Store,
) -> Result<Sent, SyncError> {
    let mut sent = Sent::default();
    for change in changes {
        let LocalChange::FolderMoved {
            library: of,
            folder,
            to,
            ..
        } = change
        else {
            continue;
        };
        if of != library {
            continue;
        }
        // Where it is in the base now: a parent moved before in this round took it along.
        let Some(now) = store.folders()?.remove(folder) else {
            continue;
        };
        if &now == to {
            continue;
        }
        let places = Places::of(store)?;
        let parent = match parent_of(to) {
            "" => None,
            directory => match places.folders.get(directory) {
                Some(id) => Some(id.clone()),
                None => continue,
            },
        };
        match client
            .move_folder(folder, name_of(to), parent.as_deref())
            .await
        {
            Ok(_) => {
                store.move_prefix(&now, to)?;
                store.record(Happened::Moved, to, None)?;
                sent.documents += 1;
            }
            Err(error) if offline(&error) => return Err(error.into()),
            Err(error) => sent.failed.push((to.clone(), error.code().to_owned())),
        }
    }
    Ok(sent)
}

/// Creates the inbox folder again if the user deleted or renamed it: it stands for the
/// server's inbox, which is always there. Returns whether it was missing.
pub fn ensure_inbox(root: &Path, store: &Store) -> Result<bool, SyncError> {
    let Some(inbox) = store.meta("inbox")?.filter(|name| !name.is_empty()) else {
        return Ok(false);
    };
    let directory = root.join(&inbox);
    if directory.is_dir() {
        return Ok(false);
    }
    std::fs::create_dir(&directory).map_err(local(format!("create {inbox}")))?;
    Ok(true)
}
