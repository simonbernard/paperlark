//! What the user changed on disk (SYNC.md, sections 3 to 6): the whole sync folders, scanned,
//! compared with the base. Nothing here writes to the disk; it only describes the changes,
//! which later steps send to the server, and what a round must leave alone meanwhile.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};

use serde::Serialize;
use unicode_normalization::UnicodeNormalization;
use walkdir::WalkDir;

use crate::first_sync::{ROOT_IDENTITY, SyncError, local, modified, sha256_of};
use crate::ignore::is_ignored;
use crate::state::{Name, Store};

/// One change the user made, with paths relative to the library's sync folder.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum LocalChange {
    /// A file no document matched; `copy_of` if it carries the ID of a document whose file is
    /// still elsewhere, as a copy in the Finder or Explorer does.
    NewFile {
        library: String,
        path: String,
        copy_of: Option<String>,
        size: i64,
        modified: i64,
    },
    /// A known document whose names, content, or library differ from the base. Folders that
    /// moved are already accounted for in `before`: their documents show no change of their own.
    Document {
        library: String,
        document: String,
        before: Vec<String>,
        /// Empty: no name left anywhere, the document was deleted.
        after: Vec<String>,
        /// The other library, if all its names are now in that sync folder.
        to_library: Option<String>,
        /// The new content's SHA-256, if it changed.
        edited: Option<String>,
    },
    NewFolder {
        library: String,
        path: String,
    },
    /// A directory renamed or moved; everything inside it moved along.
    FolderMoved {
        library: String,
        folder: String,
        from: String,
        to: String,
    },
    /// A directory gone with everything inside it.
    FolderDeleted {
        library: String,
        folder: String,
        path: String,
    },
}

impl LocalChange {
    pub fn library(&self) -> &str {
        match self {
            LocalChange::NewFile { library, .. }
            | LocalChange::Document { library, .. }
            | LocalChange::NewFolder { library, .. }
            | LocalChange::FolderMoved { library, .. }
            | LocalChange::FolderDeleted { library, .. } => library,
        }
    }
}

/// What a comparison found: the changes, and the documents and folders a round must not touch
/// from the server's side, because the user changed them, or they lie where the disk could not
/// be read.
#[derive(Debug, Default, Clone)]
pub struct Observed {
    pub changes: Vec<LocalChange>,
    pub held_documents: HashSet<String>,
    pub held_folders: HashSet<String>,
}

/// The changes two comparisons in a row found the same: the user has finished with them.
/// Anything else may still be in the middle of being saved, copied, or renamed.
pub fn settled(previous: &[LocalChange], current: &[LocalChange]) -> Vec<LocalChange> {
    current
        .iter()
        .filter(|change| previous.contains(change))
        .cloned()
        .collect()
}

/// A file as the scan found it.
#[derive(Debug, Clone)]
pub struct OnDisk {
    pub identity: String,
    pub size: i64,
    /// Nanoseconds since 1970.
    pub modified: i64,
    pub absolute: PathBuf,
}

/// A whole sync folder as it is now. Paths are relative, with "/" between parts, in Unicode
/// NFC as the server has them.
#[derive(Debug, Default)]
pub struct Scan {
    pub files: HashMap<String, OnDisk>,
    /// Path and identity of each directory.
    pub directories: HashMap<String, String>,
    /// What could not be read: nothing at or below these paths may count as gone.
    pub unknown: Vec<String>,
}

impl Scan {
    fn is_unknown(&self, path: &str) -> bool {
        self.unknown.iter().any(|unknown| under(path, unknown))
    }
}

/// `path` is `prefix` or lies inside it; everything lies inside the root, "".
fn under(path: &str, prefix: &str) -> bool {
    prefix.is_empty()
        || path == prefix
        || (path.starts_with(prefix) && path.as_bytes().get(prefix.len()) == Some(&b'/'))
}

fn parent_of(path: &str) -> &str {
    path.rsplit_once('/').map_or("", |(parent, _)| parent)
}

fn relative(root: &Path, path: &Path) -> Option<String> {
    let inside = path.strip_prefix(root).ok()?;
    let parts: Vec<String> = inside
        .components()
        .map(|part| part.as_os_str().to_string_lossy().nfc().collect())
        .collect();
    Some(parts.join("/"))
}

/// Whether the sync folder is still the one the base describes. One that is gone (its drive
/// ejected, say) or another directory in its place (one restored from a backup, say) must not
/// be read as a deletion of everything, nor written into: the sync stops until it is back or
/// chosen again.
pub fn check_root(root: &Path, store: &Store) -> Result<(), SyncError> {
    if !root.is_dir() {
        return Err(SyncError::RootMissing);
    }
    let identity = paperlark_platform::identity(root).map_err(local("read the sync folder"))?;
    match store.meta(ROOT_IDENTITY)? {
        Some(known) if known != identity => Err(SyncError::RootReplaced),
        Some(_) => Ok(()),
        // A base from before the app remembered it.
        None => Ok(store.set_meta(ROOT_IDENTITY, &identity)?),
    }
}

/// Reads the whole sync folder, leaving out ignored names and what is inside them. What can't
/// be read, an unreadable directory or a file gone between listing and reading, is unknown.
pub fn scan(root: &Path) -> Result<Scan, SyncError> {
    let mut scan = Scan::default();
    let walk = WalkDir::new(root)
        .min_depth(1)
        .into_iter()
        .filter_entry(|entry| !is_ignored(entry.file_name()));
    for entry in walk {
        let entry = match entry {
            Ok(entry) => entry,
            Err(error) => {
                match error.path().and_then(|path| relative(root, path)) {
                    Some(path) if !path.is_empty() => scan.unknown.push(path),
                    // The sync folder itself can't be read.
                    _ => {
                        return Err(SyncError::Local(
                            "read the sync folder".into(),
                            error.into(),
                        ));
                    }
                }
                continue;
            }
        };
        let Some(path) = relative(root, entry.path()) else {
            continue;
        };
        let read = paperlark_platform::identity(entry.path())
            .and_then(|identity| Ok((identity, fs::metadata(entry.path())?)));
        let Ok((identity, metadata)) = read else {
            scan.unknown.push(path);
            continue;
        };
        if metadata.is_dir() {
            scan.directories.insert(path, identity);
        } else if metadata.is_file() {
            scan.files.insert(
                path,
                OnDisk {
                    identity,
                    size: metadata.len() as i64,
                    modified: modified(&metadata),
                    absolute: entry.path().to_path_buf(),
                },
            );
        }
    }
    Ok(scan)
}

/// One synchronized library for `observe`: its base and its scan.
pub struct Side<'a> {
    pub library: &'a str,
    pub store: &'a Store,
    pub scan: &'a Scan,
}

/// What the folder comparison of one side found, for the documents after it.
struct Folders {
    /// Directory renames, parents first: applied in order, they turn a base path into where
    /// it is now.
    moves: Vec<(String, String)>,
    /// Base paths of deleted folders.
    deleted: Vec<String>,
    /// Base paths of folders moved or deleted: documents inside wait for the folder's job.
    changed: Vec<String>,
}

impl Folders {
    fn now(&self, path: &str) -> String {
        let mut path = path.to_owned();
        for (from, to) in &self.moves {
            if under(&path, from) {
                path = format!("{to}{}", &path[from.len()..]);
            }
        }
        path
    }

    fn in_deleted(&self, path: &str) -> bool {
        self.deleted
            .iter()
            .any(|folder| path.starts_with(&format!("{folder}/")))
    }
}

/// Compares the scans of all synchronized libraries with their bases (SYNC.md, section 4,
/// steps 4 to 6). The libraries are compared together, so a document moved from one sync
/// folder into the other is found there, not taken for deleted.
pub fn observe(sides: &[Side]) -> Result<Observed, SyncError> {
    let mut observed = Observed::default();
    let mut bases: Vec<Vec<Name>> = Vec::new();
    let mut folders: Vec<Folders> = Vec::new();
    for side in sides {
        let names = side.store.all_names()?;
        folders.push(compare_folders(side, &names, &mut observed)?);
        bases.push(names);
    }

    // Per document: its side, and its base names.
    let mut documents: HashMap<&str, (usize, Vec<&Name>)> = HashMap::new();
    for (index, names) in bases.iter().enumerate() {
        for name in names {
            documents
                .entry(&name.document)
                .or_insert((index, Vec::new()))
                .1
                .push(name);
        }
    }
    // Per side: where each base name is now that folders may have moved.
    let at: Vec<HashMap<String, &Name>> = bases
        .iter()
        .zip(&folders)
        .map(|(names, folders)| {
            names
                .iter()
                .map(|name| (folders.now(&name.path), name))
                .collect()
        })
        .collect();

    let by_identity: HashMap<&str, Vec<&Name>> =
        bases
            .iter()
            .flatten()
            .fold(HashMap::new(), |mut index, name| {
                index.entry(name.identity.as_str()).or_default().push(name);
                index
            });

    // MATCH every file to a document, the first rule that applies (SYNC.md, section 4).
    let mut found: HashMap<&str, Vec<(usize, &str, &OnDisk)>> = HashMap::new();
    // Files decided once all others are matched: carrying a document's ID elsewhere, or
    // matched by no rule.
    let mut open: Vec<(Option<&str>, usize, &str, &OnDisk)> = Vec::new();
    for (index, side) in sides.iter().enumerate() {
        let mut paths: Vec<&String> = side.scan.files.keys().collect();
        paths.sort();
        for path in paths {
            let file = &side.scan.files[path];
            let here = at[index].get(path.as_str());
            // The same file at the same place: by far the most common case.
            if let Some(name) = here.filter(|name| name.identity == file.identity) {
                found
                    .entry(&name.document)
                    .or_default()
                    .push((index, path, file));
                continue;
            }
            let id = paperlark_platform::document_id(&file.absolute)
                .ok()
                .flatten()
                .and_then(|id| documents.get_key_value(id.as_str()).map(|(id, _)| *id));
            if let Some(id) = id {
                let names = &documents[id].1;
                // a. Its ID names a document, and it is that document's file: one of its
                //    identities, or at one of its places.
                if names.iter().any(|name| name.identity == file.identity)
                    || here.is_some_and(|name| name.document == id)
                {
                    found.entry(id).or_default().push((index, path, file));
                } else {
                    open.push((Some(id), index, path, file));
                }
                continue;
            }
            let matched = by_identity
                // c. Its identity, size, and modification time are a base name's.
                .get(file.identity.as_str())
                .and_then(|names| {
                    names
                        .iter()
                        .find(|name| name.size == file.size && name.modified == file.modified)
                })
                // d. At the place of a base name: a program saved it by replacing the file.
                .or(here)
                .map(|name| name.document.as_str());
            match matched {
                Some(id) => found.entry(id).or_default().push((index, path, file)),
                None => open.push((None, index, path, file)),
            }
        }
    }
    // The same file as one matched already, another name of it (a hard link): that document.
    let mut same: HashMap<&str, &str> = found
        .iter()
        .flat_map(|(id, files)| {
            files
                .iter()
                .map(move |(_, _, file)| (file.identity.as_str(), *id))
        })
        .collect();
    for (carried, index, path, file) in open {
        let id = match same.get(file.identity.as_str()) {
            Some(id) => Some(*id),
            // b. Carrying the ID of a document another file is: a copy. Of a document no file
            //    is: that document, its file given a new identity (e.g. moved to another volume
            //    and back).
            None => match carried {
                Some(id) if found.contains_key(id) => {
                    observed
                        .changes
                        .push(new_file(&sides[index], path, file, Some(id.to_owned())));
                    continue;
                }
                other => other,
            },
        };
        match id {
            Some(id) => {
                found.entry(id).or_default().push((index, path, file));
                same.insert(file.identity.as_str(), id);
            }
            // e. A new file.
            None => observed
                .changes
                .push(new_file(&sides[index], path, file, None)),
        }
    }

    // COMPARE each known document as a set of names.
    let mut ids: Vec<&&str> = documents.keys().collect();
    ids.sort();
    for id in ids {
        let (index, names) = &documents[*id];
        let (side, folders) = (&sides[*index], &folders[*index]);
        let before: BTreeSet<String> = names
            .iter()
            .filter(|name| !folders.in_deleted(&name.path))
            .map(|name| folders.now(&name.path))
            .collect();
        let waits_for_folder = names.iter().any(|name| {
            folders
                .changed
                .iter()
                .any(|folder| name.path.starts_with(&format!("{folder}/")))
        });
        if waits_for_folder {
            observed.held_documents.insert((*id).to_owned());
        }
        if before.iter().any(|path| side.scan.is_unknown(path)) {
            observed.held_documents.insert((*id).to_owned());
            continue;
        }
        let files = found.remove(*id).unwrap_or_default();
        // Names in both sync folders: the ones on the other side are copies.
        let own = files.iter().any(|(at, ..)| at == index);
        let mut kept = Vec::new();
        for (at, path, file) in files {
            if own && at != *index {
                observed
                    .changes
                    .push(new_file(&sides[at], path, file, Some((*id).to_owned())));
            } else {
                kept.push((at, path, file));
            }
        }
        let to_library = kept
            .first()
            .filter(|(at, ..)| at != index)
            .map(|(at, ..)| sides[*at].library.to_owned());
        let after: BTreeSet<String> = kept.iter().map(|(_, path, _)| (*path).to_owned()).collect();
        let edited = edited(names, &kept)?;
        if before.is_empty() && after.is_empty() {
            // Only in deleted folders: gone with them.
            continue;
        }
        if before != after || to_library.is_some() || edited.is_some() {
            observed.held_documents.insert((*id).to_owned());
            observed.changes.push(LocalChange::Document {
                library: side.library.to_owned(),
                document: (*id).to_owned(),
                before: before.into_iter().collect(),
                after: after.into_iter().collect(),
                to_library,
                edited,
            });
        }
    }
    Ok(observed)
}

fn new_file(side: &Side, path: &str, file: &OnDisk, copy_of: Option<String>) -> LocalChange {
    LocalChange::NewFile {
        library: side.library.to_owned(),
        path: path.to_owned(),
        copy_of,
        size: file.size,
        modified: file.modified,
    }
}

/// The new content's SHA-256, if a file of the document differs from the base. Hashes only
/// files whose identity, size, or modification time differ; the newest one wins.
fn edited(names: &[&Name], files: &[(usize, &str, &OnDisk)]) -> Result<Option<String>, SyncError> {
    let Some(sha256) = names.first().map(|name| &name.sha256) else {
        return Ok(None);
    };
    let mut candidates: Vec<&OnDisk> = files
        .iter()
        .map(|(_, _, file)| *file)
        .filter(|file| {
            !names.iter().any(|name| {
                name.identity == file.identity
                    && name.size == file.size
                    && name.modified == file.modified
            })
        })
        .collect();
    candidates.sort_by_key(|file| std::cmp::Reverse(file.modified));
    for file in candidates {
        let hash = sha256_of(&file.absolute)
            .map_err(local(format!("read {}", file.absolute.display())))?;
        if &hash != sha256 {
            return Ok(Some(hash));
        }
    }
    Ok(None)
}

/// Compares the side's folders with the base (SYNC.md, section 5), parents first.
fn compare_folders(
    side: &Side,
    names: &[Name],
    observed: &mut Observed,
) -> Result<Folders, SyncError> {
    let library = side.library;
    let scan = side.scan;
    let inbox = side.store.meta("inbox")?.unwrap_or_default();
    let mut rows = side.store.folder_rows()?;
    rows.sort_by_key(|(_, path, _)| path.matches('/').count());
    let base_paths: HashSet<&str> = rows.iter().map(|(_, path, _)| path.as_str()).collect();
    let mut folders = Folders {
        moves: Vec::new(),
        deleted: Vec::new(),
        changed: Vec::new(),
    };
    let mut known: HashSet<String> = HashSet::new();
    for (id, path, identity) in &rows {
        if folders.in_deleted(path) {
            continue;
        }
        let now = folders.now(path);
        if scan.directories.contains_key(&now) {
            known.insert(now);
            continue;
        }
        if scan.is_unknown(&now) {
            observed.held_folders.insert(id.clone());
            known.insert(now);
            continue;
        }
        // Its identity at another path counts only if something of it came along: identities
        // are handed out again once a directory is deleted.
        let members: HashSet<&str> = names
            .iter()
            .filter(|name| name.folder.as_deref() == Some(id.as_str()))
            .map(|name| name.identity.as_str())
            .collect();
        let moved_to = scan.directories.iter().find(|(other, found)| {
            *found == identity
                && !base_paths.contains(other.as_str())
                && !known.contains(*other)
                && {
                    let inside: Vec<&OnDisk> = scan
                        .files
                        .iter()
                        .filter(|(file, _)| parent_of(file) == other.as_str())
                        .map(|(_, file)| file)
                        .collect();
                    if members.is_empty() {
                        inside.is_empty()
                    } else {
                        inside
                            .iter()
                            .any(|file| members.contains(file.identity.as_str()))
                    }
                }
        });
        folders.changed.push(path.clone());
        observed.held_folders.insert(id.clone());
        match moved_to {
            Some((to, _)) => {
                observed.changes.push(LocalChange::FolderMoved {
                    library: library.to_owned(),
                    folder: id.clone(),
                    from: path.clone(),
                    to: to.clone(),
                });
                folders.moves.push((now, to.clone()));
                known.insert(to.clone());
            }
            None => {
                observed.changes.push(LocalChange::FolderDeleted {
                    library: library.to_owned(),
                    folder: id.clone(),
                    path: path.clone(),
                });
                folders.deleted.push(path.clone());
            }
        }
    }
    let mut new: Vec<&String> = scan
        .directories
        .keys()
        .filter(|path| !known.contains(*path) && **path != inbox)
        .collect();
    new.sort_by_key(|path| (path.matches('/').count(), (*path).clone()));
    for path in new {
        observed.changes.push(LocalChange::NewFolder {
            library: library.to_owned(),
            path: path.clone(),
        });
    }
    Ok(folders)
}
