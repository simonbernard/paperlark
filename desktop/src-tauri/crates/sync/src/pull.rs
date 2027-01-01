//! Bringing the server's later changes onto the disk (SYNC.md, sections 4 to 6, "the
//! server changed something"). Each round compares what the server wants with the base and
//! the disk, so a round that was cut off is simply done again by the next one.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};

use futures_util::{StreamExt, stream};

use crate::api::{Client, SnapshotDocument, SnapshotFolder};
use crate::first_sync::{
    RETRY_DOCUMENTS, RETRY_FOLDERS, SyncError, TEMPORARY, local, now, numbered, wanted_paths,
};
use crate::ignore::is_ignored;
use crate::place::{DOWNLOADS, date, fetch, is_ours, put};
use crate::state::{Happened, Name, Store};

/// Changes per request; the details of one page fit into one request too.
const PAGE: usize = 500;

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Pulled {
    /// Documents whose names or content changed on disk.
    pub documents: usize,
    /// Paths where a file or folder Paperlark doesn't know is in the way; tried again each round.
    pub skipped: Vec<String>,
    /// Documents that could not be put in place, with why; tried again each round.
    pub failed: Vec<(String, String)>,
}

/// What a round did with the folders: the paths of deleted ones, removed once their
/// documents are gone, and the folders (ID and new path) whose new path is taken.
struct FolderOutcome {
    gone: Vec<String>,
    conflicts: Vec<(String, String)>,
}

/// What a round does with one document.
enum Plan<'a> {
    /// Deleted, or moved to the other library: its names go.
    Remove { id: String, base: Vec<Name> },
    Place {
        document: &'a SnapshotDocument,
        targets: Vec<(String, Option<String>)>,
        base: Vec<Name>,
        /// Its unchanged file on disk; none if it has to be downloaded.
        on_disk: Option<PathBuf>,
    },
}

/// The server's changes since the last round, with the details of everything they name and
/// of what a round before left to try again (SYNC.md, section 4, step 3).
#[derive(Debug, Default)]
pub struct Remote {
    /// Where the change feed continues after these.
    since: i64,
    documents: Vec<String>,
    folders: Vec<String>,
    details: HashMap<String, SnapshotDocument>,
    folder_details: Vec<SnapshotFolder>,
}

impl Remote {
    /// Whether the server has anything for this round.
    pub fn is_empty(&self) -> bool {
        self.documents.is_empty() && self.folders.is_empty()
    }
}

/// Reads the server's changes since the base's position in the change feed.
/// Takes the base mutably only so the future stays sendable between threads.
pub async fn read_remote(client: &Client, store: &mut Store) -> Result<Remote, SyncError> {
    let mut since: i64 = store
        .meta("change")?
        .and_then(|value| value.parse().ok())
        .unwrap_or(0);
    let mut documents: BTreeSet<String> = store.list(RETRY_DOCUMENTS)?.into_iter().collect();
    let mut folders: BTreeSet<String> = store.list(RETRY_FOLDERS)?.into_iter().collect();
    loop {
        let page = client.changes(since, PAGE).await?;
        for change in &page.changes {
            documents.extend(change.document_id.clone());
            folders.extend(change.folder_id.clone());
        }
        since = page.next;
        if page.changes.len() < PAGE {
            break;
        }
    }
    let mut remote = Remote {
        since,
        documents: documents.into_iter().collect(),
        folders: folders.into_iter().collect(),
        ..Remote::default()
    };
    for chunk in 0..remote
        .documents
        .len()
        .max(remote.folders.len())
        .div_ceil(PAGE)
    {
        let slice = |items: &[String]| -> Vec<String> {
            items
                .iter()
                .skip(chunk * PAGE)
                .take(PAGE)
                .cloned()
                .collect()
        };
        let details = client
            .details(&slice(&remote.documents), &slice(&remote.folders))
            .await?;
        for document in details.documents {
            remote.details.insert(document.id.clone(), document);
        }
        remote.folder_details.extend(details.folders);
    }
    Ok(remote)
}

/// Reads the server's changes since the last round and applies them to `root`, synchronized
/// before by `first_sync`. `inbox` names the inbox folder if the first sync didn't record it.
pub async fn pull(
    client: &Client,
    root: &Path,
    library: &str,
    inbox: &str,
    store: &mut Store,
) -> Result<Pulled, SyncError> {
    let remote = read_remote(client, store).await?;
    apply_remote(
        client,
        root,
        library,
        inbox,
        store,
        remote,
        &Held::default(),
    )
    .await
}

/// What the server's changes must not touch this round: what the user changed and has not
/// sent yet, or what lies where the disk could not be read. It is tried again next round.
#[derive(Debug, Default)]
pub struct Held<'a> {
    pub documents: Option<&'a HashSet<String>>,
    pub folders: Option<&'a HashSet<String>>,
    /// Documents the base doesn't know yet: one may be a file the user uploaded whose
    /// upload could not be asked about, which would otherwise arrive a second time.
    pub new_documents: bool,
}

/// Applies the server's changes read by `read_remote` to `root`, except what is held.
pub async fn apply_remote(
    client: &Client,
    root: &Path,
    library: &str,
    inbox: &str,
    store: &mut Store,
    remote: Remote,
    held: &Held<'_>,
) -> Result<Pulled, SyncError> {
    let inbox = store.meta("inbox")?.unwrap_or_else(|| inbox.to_owned());
    let is_held = |set: Option<&HashSet<String>>, id: &str| set.is_some_and(|set| set.contains(id));
    let mut pulled = Pulled::default();
    let mut retry_documents: Vec<String> = Vec::new();
    let mut retry_folders: Vec<String> = Vec::new();
    let Remote {
        since,
        documents,
        folders,
        details: wanted_documents,
        folder_details,
    } = remote;
    let mut unknown = HashSet::new();
    if held.new_documents {
        for id in &documents {
            if store.names_of(id)?.is_empty() {
                unknown.insert(id.clone());
            }
        }
    }
    let (documents, held_documents): (Vec<String>, Vec<String>) = documents
        .into_iter()
        .partition(|id| !is_held(held.documents, id) && !unknown.contains(id));
    let (folders, held_folders): (Vec<String>, Vec<String>) = folders
        .into_iter()
        .partition(|id| !is_held(held.folders, id));
    retry_documents.extend(held_documents);
    retry_folders.extend(held_folders);
    let wanted_folders: Vec<SnapshotFolder> = folder_details
        .into_iter()
        .filter(|folder| !is_held(held.folders, &folder.id))
        .collect();
    if !documents.is_empty() || !folders.is_empty() {
        let FolderOutcome { gone, conflicts } =
            apply_folders(root, library, store, &folders, &wanted_folders)?;
        for (id, path) in conflicts {
            pulled.skipped.push(path);
            retry_folders.push(id);
        }

        let folder_paths = store.folders()?;
        let mut plans = Vec::new();
        for id in &documents {
            let base = store.names_of(id)?;
            let wanted = wanted_documents
                .get(id)
                .filter(|document| !document.deleted && document.library == library);
            let Some(document) = wanted else {
                plans.push(Plan::Remove {
                    id: id.clone(),
                    base,
                });
                continue;
            };
            let targets = targets(document, &folder_paths, &inbox, store)?;
            let on_disk = on_disk(root, document, &base);
            // Every name blocked by a file Paperlark doesn't know: nothing to download for,
            // which would happen again every round until the file is gone.
            let blocked = on_disk.is_none()
                && !targets.is_empty()
                && targets.iter().all(|(path, _)| {
                    let target = root.join(path);
                    target.exists() && !is_ours(&target, &document.id)
                });
            if blocked {
                pulled
                    .skipped
                    .extend(targets.into_iter().map(|(path, _)| path));
                retry_documents.push(document.id.clone());
                continue;
            }
            plans.push(Plan::Place {
                document,
                targets,
                base,
                on_disk,
            });
        }

        let temporary = root.join(TEMPORARY);
        fs::create_dir_all(&temporary).map_err(local("create the download folder"))?;
        let needed: Vec<&SnapshotDocument> = plans
            .iter()
            .filter_map(|plan| match plan {
                Plan::Place {
                    document,
                    on_disk: None,
                    ..
                } => Some(*document),
                _ => None,
            })
            .collect();
        let mut fetched: HashMap<String, Result<PathBuf, SyncError>> = stream::iter(
            needed
                .into_iter()
                .map(|document| fetch_one(client, &temporary, document))
                .collect::<Vec<_>>(),
        )
        .buffer_unordered(DOWNLOADS)
        .collect()
        .await;
        // Without the server the round waits as a whole; nothing is given up on.
        let offline = fetched
            .iter()
            .find(|(_, result)| matches!(result, Err(error) if error.is_offline()))
            .map(|(id, _)| id.clone());
        if let Some(Some(Err(error))) = offline.map(|id| fetched.remove(&id)) {
            let _ = fs::remove_dir_all(&temporary);
            return Err(error);
        }

        for plan in plans {
            let (id, filename) = match &plan {
                Plan::Remove { id, .. } => (id.clone(), id.clone()),
                Plan::Place { document, .. } => (document.id.clone(), document.filename.clone()),
            };
            let skipped_before = pulled.skipped.len();
            match apply(root, store, plan, &mut fetched, &mut pulled.skipped) {
                Ok(changed) => pulled.documents += usize::from(changed),
                Err(error) if error.is_offline() => return Err(error),
                Err(error) => {
                    pulled.failed.push((filename, error.code().to_owned()));
                    retry_documents.push(id.clone());
                }
            }
            if pulled.skipped.len() > skipped_before {
                retry_documents.push(id);
            }
        }
        let _ = fs::remove_dir_all(&temporary);
        remove_empty(root, gone);
    }
    store.set_list(RETRY_DOCUMENTS, &retry_documents)?;
    store.set_list(RETRY_FOLDERS, &retry_folders)?;
    store.set_meta("change", &since.to_string())?;
    store.set_meta("checked_at", &now().to_string())?;
    Ok(pulled)
}

async fn fetch_one(
    client: &Client,
    temporary: &Path,
    document: &SnapshotDocument,
) -> (String, Result<PathBuf, SyncError>) {
    (
        document.id.clone(),
        fetch(client, temporary, document).await,
    )
}

/// The document's unchanged file on disk, if it has one: same content as before, and a
/// name of it still there.
fn on_disk(root: &Path, document: &SnapshotDocument, base: &[Name]) -> Option<PathBuf> {
    let unchanged = base
        .first()
        .is_some_and(|name| name.sha256 == document.sha256);
    if !unchanged {
        return None;
    }
    base.iter()
        .map(|name| (root.join(&name.path), name))
        .find(|(path, name)| {
            paperlark_platform::identity(path).is_ok_and(|identity| identity == name.identity)
        })
        .map(|(path, _)| path)
}

/// Carries out one plan; returns whether anything changed on disk.
fn apply(
    root: &Path,
    store: &mut Store,
    plan: Plan,
    fetched: &mut HashMap<String, Result<PathBuf, SyncError>>,
    skipped: &mut Vec<String>,
) -> Result<bool, SyncError> {
    match plan {
        Plan::Remove { id, base } => {
            for name in &base {
                remove_name(root, name, &id);
            }
            store.replace_names(&id, &[])?;
            if let Some(name) = base.first() {
                store.record(Happened::Removed, &name.path, Some(&id))?;
            }
            Ok(!base.is_empty())
        }
        Plan::Place {
            document,
            targets,
            base,
            on_disk,
        } => {
            let (source, downloaded) = match on_disk {
                Some(path) => {
                    // The capture day may have changed, e.g. moved to another month.
                    date(&path, document).map_err(local(format!("date {}", document.filename)))?;
                    (path, false)
                }
                None => match fetched.remove(&document.id) {
                    Some(result) => (result?, true),
                    None => return Ok(false),
                },
            };
            let names = put(root, document, &targets, &source, &base, skipped);
            if downloaded {
                let _ = fs::remove_file(&source);
            }
            let names = names?;
            let wanted: HashSet<&str> = targets.iter().map(|(path, _)| path.as_str()).collect();
            for name in &base {
                if !wanted.contains(name.path.as_str()) {
                    remove_name(root, name, &document.id);
                }
            }
            let changed = downloaded
                || base.len() != names.len()
                || base
                    .iter()
                    .zip(&names)
                    .any(|(old, new)| old.path != new.path);
            store.replace_names(&document.id, &names)?;
            let happened = match (downloaded, base.is_empty()) {
                (true, true) => Some(Happened::Downloaded),
                (true, false) => Some(Happened::Updated),
                (false, _) if changed => Some(Happened::Placed),
                (false, _) => None,
            };
            if let (Some(happened), Some(name)) = (happened, names.first()) {
                store.record(happened, &name.path, Some(&document.id))?;
            }
            Ok(changed)
        }
    }
}

/// Creates new folders and renames moved ones, parents first. Returns the paths of deleted
/// ones, removed once their documents are gone, and the folders whose new path is taken by a
/// directory Paperlark doesn't know: they stay where they are (with their subfolders) and are
/// tried again next round.
fn apply_folders(
    root: &Path,
    library: &str,
    store: &mut Store,
    named: &[String],
    details: &[SnapshotFolder],
) -> Result<FolderOutcome, SyncError> {
    let wanted: HashMap<&str, &str> = details
        .iter()
        .filter(|folder| folder.library == library)
        .map(|folder| (folder.id.as_str(), folder.path.as_str()))
        .collect();
    let mut present: Vec<(&str, &str)> = wanted.iter().map(|(id, path)| (*id, *path)).collect();
    present.sort_by_key(|(_, path)| path.matches('/').count());
    let mut conflicts: Vec<(String, String)> = Vec::new();
    for (id, path) in present {
        let below_conflict = conflicts
            .iter()
            .any(|(_, taken)| path.starts_with(&format!("{taken}/")));
        if below_conflict {
            conflicts.push((id.to_owned(), path.to_owned()));
            continue;
        }
        // Read again each time: renaming a parent moved its children's paths along.
        let old = store.folders()?.remove(id);
        let target = root.join(path);
        match old {
            Some(old) if old != path => {
                let renamed = rename_directory(&root.join(&old), &target)
                    .map_err(local(format!("rename {old} to {path}")))?;
                if !renamed {
                    conflicts.push((id.to_owned(), path.to_owned()));
                    continue;
                }
                store.move_prefix(&old, path)?;
            }
            _ => fs::create_dir_all(&target).map_err(local(format!("create {path}")))?,
        }
        let identity =
            paperlark_platform::identity(&target).map_err(local(format!("read {path}")))?;
        store.put_folder(id, path, &identity)?;
    }
    let known = store.folders()?;
    let mut gone = Vec::new();
    for id in named {
        if !wanted.contains_key(id.as_str())
            && let Some(path) = known.get(id)
        {
            gone.push(path.clone());
            store.remove_folder(id)?;
        }
    }
    Ok(FolderOutcome { gone, conflicts })
}

/// Renames a directory, also when only its letter case changes (one directory to macOS and
/// Windows), and creates it if the old one is not there. False if another directory already
/// has the new name.
fn rename_directory(from: &Path, to: &Path) -> std::io::Result<bool> {
    if !from.is_dir() {
        fs::create_dir_all(to)?;
        return Ok(true);
    }
    if let Some(parent) = to.parent() {
        fs::create_dir_all(parent)?;
    }
    let same_but_case =
        from.to_string_lossy().to_lowercase() == to.to_string_lossy().to_lowercase();
    if same_but_case {
        let between = from.with_extension("paperlark-rename");
        fs::rename(from, &between)?;
        fs::rename(between, to)?;
        return Ok(true);
    }
    if to.exists() {
        return Ok(false);
    }
    fs::rename(from, to)?;
    Ok(true)
}

/// Where a document's names go, as in the first sync; a name another document has here
/// gets " (2)" (only the inbox has no unique names on the server).
fn targets(
    document: &SnapshotDocument,
    folders: &HashMap<String, String>,
    inbox: &str,
    store: &Store,
) -> Result<Vec<(String, Option<String>)>, SyncError> {
    let mut result = Vec::new();
    for (path, folder) in wanted_paths(document, folders, inbox) {
        let mut candidate = path.clone();
        let mut number = 2;
        while store
            .document_at(&candidate)?
            .is_some_and(|other| other != document.id)
        {
            candidate = numbered(&path, number);
            number += 1;
        }
        result.push((candidate, folder));
    }
    Ok(result)
}

/// Removes a name if the file there still is this document's; anything else stays.
fn remove_name(root: &Path, name: &Name, id: &str) {
    let path = root.join(&name.path);
    // On macOS and Windows "a.pdf" also reaches "A.pdf"; only an entry of exactly this name
    // is the old one, not a new name that differs in letter case.
    if !entry_exists(&path) {
        return;
    }
    let ours = paperlark_platform::identity(&path).is_ok_and(|found| found == name.identity)
        || is_ours(&path, id);
    if ours {
        let _ = fs::remove_file(path);
    }
}

/// Whether the directory holds an entry of exactly this name, letter case included.
fn entry_exists(path: &Path) -> bool {
    let (Some(parent), Some(name)) = (path.parent(), path.file_name()) else {
        return false;
    };
    fs::read_dir(parent)
        .map(|entries| {
            entries
                .filter_map(Result::ok)
                .any(|entry| entry.file_name() == name)
        })
        .unwrap_or(false)
}

/// Removes the directories of deleted folders, deepest first, if nothing but ignored files
/// is left in them.
fn remove_empty(root: &Path, mut gone: Vec<String>) {
    gone.sort_by_key(|path| std::cmp::Reverse(path.matches('/').count()));
    for path in gone {
        let directory = root.join(&path);
        let Ok(entries) = fs::read_dir(&directory) else {
            continue;
        };
        let entries: Vec<_> = entries.filter_map(Result::ok).collect();
        if entries
            .iter()
            .all(|entry| is_ignored(&entry.file_name()) && entry.path().is_file())
        {
            for entry in entries {
                let _ = fs::remove_file(entry.path());
            }
            let _ = fs::remove_dir(&directory);
        }
    }
}
