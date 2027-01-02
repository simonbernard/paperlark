//! The comparison of the sync folders with the base (SYNC.md, sections 4 to 6).

use std::fs;
use std::path::Path;

use paperlark_sync::first_sync::sha256_of;
use paperlark_sync::local::{LocalChange, Observed, Side, check_root, observe, scan, settled};
use paperlark_sync::state::{Name, Store};

const A: &str = "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21";
const B: &str = "1c8e3d2f-6a5b-4d4c-8b9f-8e7d6c5b4a32";
const P: &str = "2d9f4e3a-7b6c-4e5d-9c0a-9f8e7d6c5b43";

struct Library {
    root: tempfile::TempDir,
    store: Store,
}

/// Two synchronized libraries, as a first sync leaves them. Documents: Haus/a.pdf, b.pdf in
/// the root, an empty folder Steuer, an inbox folder. Photos: 2026/p.jpg.
struct Synced {
    documents: Library,
    photos: Library,
    _data: tempfile::TempDir,
}

fn nanos(path: &Path) -> i64 {
    let time = fs::metadata(path).unwrap().modified().unwrap();
    time.duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos() as i64
}

fn remember(library: &mut Library, path: &str, document: &str, folder: Option<&str>) {
    let file = library.root.path().join(path);
    paperlark_platform::set_document_id(&file, document).unwrap();
    let mut names = library.store.names_of(document).unwrap();
    names.push(Name {
        path: path.into(),
        document: document.into(),
        folder: folder.map(Into::into),
        identity: paperlark_platform::identity(&file).unwrap(),
        size: fs::metadata(&file).unwrap().len() as i64,
        modified: nanos(&file),
        sha256: sha256_of(&file).unwrap(),
        revision: 1,
    });
    library.store.replace_names(document, &names).unwrap();
}

fn folder(library: &Library, id: &str, path: &str) {
    let directory = library.root.path().join(path);
    fs::create_dir_all(&directory).unwrap();
    let identity = paperlark_platform::identity(&directory).unwrap();
    library.store.put_folder(id, path, &identity).unwrap();
}

fn library(data: &Path, name: &str) -> Library {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(&data.join(format!("{name}.sqlite"))).unwrap();
    fs::create_dir(root.path().join("Eingang")).unwrap();
    store.set_meta("inbox", "Eingang").unwrap();
    Library { root, store }
}

fn synced() -> Synced {
    let data = tempfile::tempdir().unwrap();
    let mut documents = library(data.path(), "documents");
    let mut photos = library(data.path(), "photos");
    folder(&documents, "f-haus", "Haus");
    folder(&documents, "f-steuer", "Steuer");
    let root = documents.root.path().to_path_buf();
    fs::write(root.join("Haus/a.pdf"), b"a").unwrap();
    fs::write(root.join("b.pdf"), b"b").unwrap();
    remember(&mut documents, "Haus/a.pdf", A, Some("f-haus"));
    remember(&mut documents, "b.pdf", B, None);
    folder(&photos, "f-2026", "2026");
    fs::write(photos.root.path().join("2026/p.jpg"), b"p").unwrap();
    remember(&mut photos, "2026/p.jpg", P, Some("f-2026"));
    Synced {
        documents,
        photos,
        _data: data,
    }
}

impl Synced {
    fn docs(&self) -> &Path {
        self.documents.root.path()
    }

    fn observe(&self) -> Observed {
        let documents = scan(self.docs()).unwrap();
        let photos = scan(self.photos.root.path()).unwrap();
        observe(&[
            Side {
                library: "documents",
                store: &self.documents.store,
                scan: &documents,
            },
            Side {
                library: "photos",
                store: &self.photos.store,
                scan: &photos,
            },
        ])
        .unwrap()
    }

    fn changes(&self) -> Vec<LocalChange> {
        self.observe().changes
    }
}

fn document(document: &str, before: &[&str], after: &[&str]) -> LocalChange {
    LocalChange::Document {
        library: "documents".into(),
        document: document.into(),
        before: before.iter().map(|path| (*path).into()).collect(),
        after: after.iter().map(|path| (*path).into()).collect(),
        to_library: None,
        edited: None,
    }
}

fn new_file(path: &str, copy_of: Option<&str>, root: &Path) -> LocalChange {
    let file = root.join(path);
    LocalChange::NewFile {
        library: "documents".into(),
        path: path.into(),
        copy_of: copy_of.map(Into::into),
        size: fs::metadata(&file).unwrap().len() as i64,
        modified: nanos(&file),
    }
}

#[test]
fn nothing_changed_nothing_found_ignored_files_included() {
    let synced = synced();
    fs::write(synced.docs().join(".DS_Store"), b"").unwrap();
    fs::write(synced.docs().join("Haus/~$a.docx"), b"").unwrap();
    let observed = synced.observe();
    assert_eq!(observed.changes, vec![]);
    assert!(observed.held_documents.is_empty());
}

#[test]
fn renaming_and_moving_are_one_change_of_the_name() {
    let synced = synced();
    let root = synced.docs();
    fs::rename(root.join("b.pdf"), root.join("Haus/b.pdf")).unwrap();
    fs::rename(root.join("Haus/a.pdf"), root.join("Steuer/Rechnung.pdf")).unwrap();

    let observed = synced.observe();
    assert_eq!(
        observed.changes,
        vec![
            document(A, &["Haus/a.pdf"], &["Steuer/Rechnung.pdf"]),
            document(B, &["b.pdf"], &["Haus/b.pdf"]),
        ]
    );
    // The server's changes leave them alone until they are sent.
    assert!(observed.held_documents.contains(A) && observed.held_documents.contains(B));
}

#[test]
fn a_second_name_of_the_file_is_a_copy_the_document_stays_at_its_place() {
    let synced = synced();
    let root = synced.docs();
    fs::hard_link(root.join("Haus/a.pdf"), root.join("a.pdf")).unwrap();
    assert_eq!(synced.changes(), vec![new_file("a.pdf", Some(A), root)]);
}

#[test]
fn deleting_a_document() {
    let synced = synced();
    let root = synced.docs();
    fs::remove_file(root.join("b.pdf")).unwrap();
    assert_eq!(synced.changes(), vec![document(B, &["b.pdf"], &[])]);
}

#[test]
fn edits_in_place_and_by_replacing_the_file_with_or_without_the_id() {
    let synced = synced();
    let root = synced.docs();
    // In place.
    fs::write(root.join("b.pdf"), b"b, edited").unwrap();
    // A program writes a new file and puts it in place of the old one, copying the ID along.
    fs::write(root.join("Haus/new"), b"a, edited").unwrap();
    paperlark_platform::set_document_id(&root.join("Haus/new"), A).unwrap();
    fs::rename(root.join("Haus/new"), root.join("Haus/a.pdf")).unwrap();

    let mut changes = synced.changes();
    let edited = |id: &str, path: &str, before: &[&str], after: &[&str]| {
        let mut change = document(id, before, after);
        if let LocalChange::Document { edited, .. } = &mut change {
            *edited = Some(sha256_of(&root.join(path)).unwrap());
        }
        change
    };
    changes.sort_by_key(|change| format!("{change:?}"));
    assert_eq!(
        changes,
        vec![
            edited(A, "Haus/a.pdf", &["Haus/a.pdf"], &["Haus/a.pdf"]),
            edited(B, "b.pdf", &["b.pdf"], &["b.pdf"]),
        ]
    );

    // Without the ID, at the place of a name whose file is nowhere anymore.
    let synced = self::synced();
    let root = synced.docs();
    fs::write(root.join("new"), b"b, saved").unwrap();
    fs::rename(root.join("new"), root.join("b.pdf")).unwrap();
    let changes = synced.changes();
    assert!(
        matches!(&changes[..], [LocalChange::Document { document, edited: Some(_), .. }] if document == B),
        "{changes:?}"
    );
}

#[test]
fn a_copy_keeps_the_id_but_is_a_new_file_while_the_original_is_there() {
    let synced = synced();
    let root = synced.docs();
    fs::copy(root.join("b.pdf"), root.join("Haus/b Kopie.pdf")).unwrap();
    paperlark_platform::set_document_id(&root.join("Haus/b Kopie.pdf"), B).unwrap();
    assert_eq!(
        synced.changes(),
        vec![new_file("Haus/b Kopie.pdf", Some(B), root)]
    );
}

#[test]
fn an_identity_alone_never_matches() {
    let synced = synced();
    let root = synced.docs();
    // The file system handed b.pdf's identity to a new file: as if, with another size.
    fs::write(root.join("c.pdf"), b"something else").unwrap();
    fs::remove_file(root.join("b.pdf")).unwrap();
    let mut names = synced.documents.store.names_of(B).unwrap();
    names[0].identity = paperlark_platform::identity(&root.join("c.pdf")).unwrap();
    let mut store = Store::open(&synced._data.path().join("documents.sqlite")).unwrap();
    store.replace_names(B, &names).unwrap();

    assert_eq!(
        synced.changes(),
        vec![new_file("c.pdf", None, root), document(B, &["b.pdf"], &[])]
    );
}

#[test]
fn a_renamed_folder_is_one_change_its_documents_have_none() {
    let synced = synced();
    let root = synced.docs();
    fs::rename(root.join("Haus"), root.join("Wohnung")).unwrap();
    fs::create_dir_all(root.join("Auto/Werkstatt")).unwrap();

    let observed = synced.observe();
    assert_eq!(
        observed.changes,
        vec![
            LocalChange::FolderMoved {
                library: "documents".into(),
                folder: "f-haus".into(),
                from: "Haus".into(),
                to: "Wohnung".into(),
            },
            LocalChange::NewFolder {
                library: "documents".into(),
                path: "Auto".into(),
            },
            LocalChange::NewFolder {
                library: "documents".into(),
                path: "Auto/Werkstatt".into(),
            },
        ]
    );
    // Its documents wait for the folder's job.
    assert!(observed.held_documents.contains(A));
    assert!(observed.held_folders.contains("f-haus"));
}

#[test]
fn a_deleted_folder_takes_its_documents_along() {
    let synced = synced();
    let root = synced.docs();
    fs::rename(root.join("Haus/a.pdf"), root.join("a.pdf")).unwrap();
    fs::remove_dir_all(root.join("Haus")).unwrap();
    fs::remove_dir_all(root.join("Steuer")).unwrap();

    assert_eq!(
        synced.changes(),
        vec![
            LocalChange::FolderDeleted {
                library: "documents".into(),
                folder: "f-haus".into(),
                path: "Haus".into(),
            },
            LocalChange::FolderDeleted {
                library: "documents".into(),
                folder: "f-steuer".into(),
                path: "Steuer".into(),
            },
            // Taken out of the folder before it was deleted: still there, now in the root.
            document(A, &[], &["a.pdf"]),
        ]
    );
}

#[test]
fn a_directory_with_a_deleted_folders_identity_but_none_of_its_documents_is_new() {
    let synced = synced();
    let root = synced.docs();
    fs::remove_dir_all(root.join("Haus")).unwrap();
    fs::remove_dir_all(root.join("Steuer")).unwrap();
    fs::create_dir(root.join("Neu")).unwrap();
    let identity = paperlark_platform::identity(&root.join("Neu")).unwrap();
    synced
        .documents
        .store
        .put_folder("f-haus", "Haus", &identity)
        .unwrap();
    // Steuer is empty: with its identity (ext4 hands it on at once) Neu would be Steuer renamed.
    synced
        .documents
        .store
        .put_folder("f-steuer", "Steuer", "none")
        .unwrap();

    let changes = synced.changes();
    assert!(changes.contains(&LocalChange::NewFolder {
        library: "documents".into(),
        path: "Neu".into(),
    }));
    assert!(
        !changes
            .iter()
            .any(|change| matches!(change, LocalChange::FolderMoved { .. }))
    );
}

#[cfg(unix)]
#[test]
fn what_cant_be_read_is_never_gone() {
    use std::os::unix::fs::PermissionsExt;
    let synced = synced();
    let root = synced.docs();
    fs::set_permissions(root.join("Haus"), fs::Permissions::from_mode(0o000)).unwrap();
    let observed = synced.observe();
    fs::set_permissions(root.join("Haus"), fs::Permissions::from_mode(0o755)).unwrap();

    assert_eq!(observed.changes, vec![]);
    assert!(observed.held_documents.contains(A));
}

#[test]
fn a_document_moved_into_the_other_sync_folder_changes_its_library() {
    let synced = synced();
    fs::rename(
        synced.photos.root.path().join("2026/p.jpg"),
        synced.docs().join("p.jpg"),
    )
    .unwrap();
    assert_eq!(
        synced.changes(),
        vec![LocalChange::Document {
            library: "photos".into(),
            document: P.into(),
            before: vec!["2026/p.jpg".into()],
            after: vec!["p.jpg".into()],
            to_library: Some("documents".into()),
            edited: None,
        }]
    );
}

#[test]
fn names_are_compared_in_one_unicode_form() {
    let synced = synced();
    let root = synced.docs();
    // Precomposed in the base, as the server has it; decomposed on disk.
    fs::rename(root.join("b.pdf"), root.join("Ko\u{308}ln.pdf")).unwrap();
    let mut names = synced.documents.store.names_of(B).unwrap();
    names[0].path = "K\u{f6}ln.pdf".into();
    let mut store = Store::open(&synced._data.path().join("documents.sqlite")).unwrap();
    store.replace_names(B, &names).unwrap();
    assert_eq!(synced.changes(), vec![]);
}

#[test]
fn a_change_counts_once_two_comparisons_saw_it_the_same() {
    let synced = synced();
    let root = synced.docs();
    fs::write(root.join("neu.pdf"), b"half").unwrap();
    let first = synced.changes();
    assert_eq!(settled(&[], &first), vec![]);
    // Still being written.
    fs::write(root.join("neu.pdf"), b"half and more").unwrap();
    let second = synced.changes();
    assert_eq!(settled(&first, &second), vec![]);
    let third = synced.changes();
    assert_eq!(settled(&second, &third), third);
}

#[test]
fn a_sync_folder_gone_or_replaced_stops_everything() {
    let synced = synced();
    let root = synced.docs().to_path_buf();
    let store = &synced.documents.store;
    check_root(&root, store).unwrap();

    let error = check_root(&root.join("ejected"), store).unwrap_err();
    assert_eq!(error.code(), "sync_folder_missing");

    // Restored from a backup: same path, another directory.
    let old = root.with_extension("old");
    fs::rename(&root, &old).unwrap();
    fs::create_dir(&root).unwrap();
    let error = check_root(&root, store).unwrap_err();
    assert_eq!(error.code(), "sync_folder_replaced");
    fs::remove_dir_all(&old).unwrap();
}

#[test]
fn replacing_the_file_without_the_id_is_an_edit_not_a_new_file() {
    let synced = synced();
    let root = synced.docs();
    // A program replaces Haus/a.pdf and drops the ID.
    fs::write(root.join("Haus/new"), b"a, saved").unwrap();
    fs::rename(root.join("Haus/new"), root.join("Haus/a.pdf")).unwrap();

    let changes = synced.changes();
    assert!(
        matches!(&changes[..], [LocalChange::Document { document, before, after, edited: Some(_), .. }]
            if document == A && before == after),
        "{changes:?}"
    );
}

mod random {
    //! Random sequences of what users do, each followed by a comparison that must account for
    //! every file on disk, never take a document that is still there for deleted, and never
    //! take a file for another document than the one it is.

    use std::collections::{BTreeMap, HashMap, HashSet};

    use super::*;

    /// What a file on disk is, as the user sees it.
    #[derive(Debug, Clone, PartialEq)]
    enum Truth {
        /// Renamed, moved, or edited in place: certainly this document.
        Is(String),
        /// Saved by replacing, copied or linked with its ID, or moved to the other library:
        /// this document, a copy of it, or a new file, depending on what else is on disk.
        Maybe(String),
        /// Created by the user.
        New,
    }

    struct Rng(u64);

    impl Rng {
        fn next(&mut self) -> usize {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            (self.0 >> 11) as usize
        }

        fn pick<'a, T>(&mut self, items: &'a [T]) -> Option<&'a T> {
            (!items.is_empty()).then(|| &items[self.next() % items.len()])
        }
    }

    struct World {
        libraries: [Library; 2],
        _data: tempfile::TempDir,
        /// Every file on disk: library, path.
        files: BTreeMap<(usize, String), Truth>,
        /// Every directory the user may change, inbox and roots left out.
        directories: Vec<(usize, String)>,
        /// Base names per document, and the library they are in.
        base: HashMap<String, (usize, Vec<Name>)>,
        /// Base names still at their place: nothing moved them or the directories above.
        /// Names are never used twice, so a place stays one as long as a file is there.
        places: HashSet<(usize, String)>,
        /// Documents something happened to; only they may show a change.
        touched: HashSet<String>,
        counter: usize,
        log: Vec<String>,
    }

    const LIBRARIES: [&str; 2] = ["documents", "photos"];

    fn id(number: usize) -> String {
        format!("00000000-0000-4000-8000-{number:012}")
    }

    fn world() -> World {
        let data = tempfile::tempdir().unwrap();
        let mut documents = library(data.path(), "documents");
        let mut photos = library(data.path(), "photos");
        for (id, path) in [
            ("f-haus", "Haus"),
            ("f-steuer", "Steuer"),
            ("f-alt", "Haus/Alt"),
        ] {
            folder(&documents, id, path);
        }
        folder(&photos, "f-2026", "2026");
        let mut files = BTreeMap::new();
        let mut add = |library: &mut Library,
                       index: usize,
                       path: &str,
                       number: usize,
                       folder: Option<&str>| {
            let file = library.root.path().join(path);
            if !file.exists() {
                fs::write(&file, format!("content {number}")).unwrap();
            }
            remember(library, path, &id(number), folder);
            files.insert((index, path.to_owned()), Truth::Is(id(number)));
        };
        add(&mut documents, 0, "Haus/a.pdf", 1, Some("f-haus"));
        add(&mut documents, 0, "b.pdf", 2, None);
        add(&mut documents, 0, "Haus/Alt/c.pdf", 3, Some("f-alt"));
        add(&mut documents, 0, "Eingang/d.pdf", 4, None);
        add(&mut documents, 0, "Steuer/e.pdf", 5, Some("f-steuer"));
        add(&mut photos, 1, "2026/p.jpg", 6, Some("f-2026"));
        add(&mut photos, 1, "q.jpg", 7, None);
        let mut base = HashMap::new();
        for (index, library) in [&documents, &photos].into_iter().enumerate() {
            for name in library.store.all_names().unwrap() {
                base.entry(name.document.clone())
                    .or_insert((index, Vec::new()))
                    .1
                    .push(name);
            }
        }
        World {
            places: files.keys().cloned().collect(),
            libraries: [documents, photos],
            _data: data,
            files,
            directories: vec![
                (0, "Haus".into()),
                (0, "Steuer".into()),
                (0, "Haus/Alt".into()),
                (1, "2026".into()),
            ],
            base,
            touched: HashSet::new(),
            counter: 100,
            log: Vec::new(),
        }
    }

    impl World {
        fn path(&self, library: usize, path: &str) -> std::path::PathBuf {
            self.libraries[library].root.path().join(path)
        }

        fn fresh(&mut self, extension: &str) -> String {
            self.counter += 1;
            format!("n{}.{extension}", self.counter)
        }

        /// A directory to put something into: a root, the inbox, or one of the directories.
        fn place(&self, rng: &mut Rng, library: usize) -> String {
            let mut places = vec![String::new(), "Eingang".to_owned()];
            places.extend(
                self.directories
                    .iter()
                    .filter(|(at, _)| *at == library)
                    .map(|(_, path)| path.clone()),
            );
            rng.pick(&places).unwrap().clone()
        }

        fn join(directory: &str, name: &str) -> String {
            if directory.is_empty() {
                name.to_owned()
            } else {
                format!("{directory}/{name}")
            }
        }

        /// Marks the document a file is, and every document sharing its file, as touched.
        fn touch(&mut self, key: &(usize, String)) {
            if let Some(Truth::Is(id) | Truth::Maybe(id)) = self.files.get(key) {
                self.touched.insert(id.clone());
            }
            if let Ok(identity) = paperlark_platform::identity(&self.path(key.0, &key.1)) {
                for (_, names) in self.base.values() {
                    if names.iter().any(|name| name.identity == identity) {
                        self.touched.insert(names[0].document.clone());
                    }
                }
            }
        }

        fn touch_under(&mut self, library: usize, directory: &str) {
            let keys: Vec<(usize, String)> = self
                .files
                .keys()
                .filter(|(at, path)| *at == library && under(path, directory))
                .cloned()
                .collect();
            for key in keys {
                self.touch(&key);
            }
        }

        /// Whether the file at `path` is still the base's file of the document it is: its
        /// identity and its ID. An identity alone doesn't tell, as for the sync: file systems
        /// hand on those of deleted files (ext4 at once), also to a file without the ID.
        fn in_base(&self, library: usize, path: &str, truth: &Truth) -> bool {
            let (Truth::Is(document) | Truth::Maybe(document)) = truth else {
                return false;
            };
            let file = self.path(library, path);
            let Ok(identity) = paperlark_platform::identity(&file) else {
                return false;
            };
            let marked = matches!(
                paperlark_platform::document_id(&file),
                Ok(Some(found)) if &found == document
            );
            marked
                && self
                    .base
                    .get(document)
                    .is_some_and(|(_, names)| names.iter().any(|name| name.identity == identity))
        }

        /// Loosens every name of the file with this identity (its hard links) but `except`.
        fn loosen_file(&mut self, identity: &str, except: Option<&(usize, String)>) {
            let keys: Vec<(usize, String)> = self.files.keys().cloned().collect();
            for key in keys {
                let same = paperlark_platform::identity(&self.path(key.0, &key.1))
                    .is_ok_and(|other| other == identity);
                if same && Some(&key) != except {
                    let loose = Self::loosen(&self.files[&key]);
                    self.files.insert(key, loose);
                }
            }
        }

        /// A file that is no longer the base's file (a program replaced it), moved away from
        /// its place: on disk the same as a copy that was edited, so either is right, for all
        /// its names alike.
        fn moved(&mut self, library: usize, path: &str, truth: Truth) -> Truth {
            let identity = paperlark_platform::identity(&self.path(library, path)).unwrap();
            if self.in_base(library, path, &truth) {
                return truth;
            }
            self.loosen_file(&identity, None);
            Self::loosen(&truth)
        }

        fn loosen(truth: &Truth) -> Truth {
            match truth {
                Truth::Is(id) | Truth::Maybe(id) => Truth::Maybe(id.clone()),
                Truth::New => Truth::New,
            }
        }

        /// One thing a user does, picked at random; false if it found nothing to do it with.
        fn act(&mut self, rng: &mut Rng) -> bool {
            let keys: Vec<(usize, String)> = self.files.keys().cloned().collect();
            let file = rng.pick(&keys).cloned();
            let kind = rng.next() % 12;
            if let Some(key) = file.as_ref().filter(|_| !matches!(kind, 7 | 9 | 10 | 11)) {
                self.touch(key);
            }
            match (kind, file) {
                (0, Some((library, path))) => {
                    let to = Self::join(parent(&path), &self.fresh("pdf"));
                    fs::rename(self.path(library, &path), self.path(library, &to)).unwrap();
                    self.log.push(format!("rename {path} → {to}"));
                    let truth = self.files.remove(&(library, path)).unwrap();
                    let truth = self.moved(library, &to, truth);
                    self.files.insert((library, to), truth);
                }
                (1, Some((library, path))) => {
                    let other = if rng.next() % 5 == 0 {
                        1 - library
                    } else {
                        library
                    };
                    let to = Self::join(&self.place(rng, other), &self.fresh("pdf"));
                    fs::rename(self.path(library, &path), self.path(other, &to)).unwrap();
                    self.log
                        .push(format!("move {library}:{path} → {other}:{to}"));
                    let truth = self.files.remove(&(library, path)).unwrap();
                    let truth = if other == library {
                        self.moved(other, &to, truth)
                    } else {
                        Self::loosen(&truth)
                    };
                    self.files.insert((other, to), truth);
                }
                (2, Some((library, path))) => {
                    let to = Self::join(&self.place(rng, library), &self.fresh("pdf"));
                    fs::hard_link(self.path(library, &path), self.path(library, &to)).unwrap();
                    self.log.push(format!("link {path} → {to}"));
                    // One name stays the document, the other is a copy; which one depends on
                    // where they are.
                    let truth = Self::loosen(&self.files[&(library, path.clone())]);
                    self.files.insert((library, path), truth.clone());
                    self.files.insert((library, to), truth);
                }
                (3, Some((library, path))) => {
                    fs::remove_file(self.path(library, &path)).unwrap();
                    self.log.push(format!("delete {library}:{path}"));
                    self.files.remove(&(library, path));
                }
                (4, Some((library, path))) => {
                    let mut file = fs::OpenOptions::new()
                        .append(true)
                        .open(self.path(library, &path))
                        .unwrap();
                    std::io::Write::write_all(&mut file, b" edited").unwrap();
                    self.log.push(format!("edit {library}:{path}"));
                }
                (5 | 6, Some((library, path))) => {
                    // A program writes a new file and puts it in place of the old one; with
                    // kind 6 it copies the ID along.
                    let target = self.path(library, &path);
                    // Its other names keep the file it had: if that is not the base's, nothing
                    // on disk ties them to the document anymore (the sync would have).
                    let old = paperlark_platform::identity(&target).unwrap();
                    if !self.in_base(library, &path, &self.files[&(library, path.clone())]) {
                        self.loosen_file(&old, Some(&(library, path.clone())));
                    }
                    let temporary = target.with_extension("tmp");
                    let mut content = fs::read(&target).unwrap();
                    content.extend_from_slice(b" saved");
                    fs::write(&temporary, content).unwrap();
                    if kind == 6
                        && let Some(id) = paperlark_platform::document_id(&target).unwrap()
                    {
                        paperlark_platform::set_document_id(&temporary, &id).unwrap();
                    }
                    fs::rename(&temporary, &target).unwrap();
                    self.log
                        .push(format!("replace {library}:{path} (id kept: {})", kind == 6));
                    // At its place it certainly is the document (rules a and d); elsewhere it
                    // may have lost what tells.
                    let key = (library, path);
                    let truth = if self.places.contains(&key) {
                        self.files[&key].clone()
                    } else {
                        Self::loosen(&self.files[&key])
                    };
                    self.files.insert(key, truth);
                }
                (7, _) => {
                    let library = rng.next() % 2;
                    let path = Self::join(&self.place(rng, library), &self.fresh("pdf"));
                    fs::write(self.path(library, &path), format!("new {path}")).unwrap();
                    self.log.push(format!("new {library}:{path}"));
                    self.files.insert((library, path), Truth::New);
                }
                (8, Some((library, path))) => {
                    let to = Self::join(&self.place(rng, library), &self.fresh("pdf"));
                    fs::copy(self.path(library, &path), self.path(library, &to)).unwrap();
                    if let Some(id) =
                        paperlark_platform::document_id(&self.path(library, &path)).unwrap()
                    {
                        paperlark_platform::set_document_id(&self.path(library, &to), &id).unwrap();
                    }
                    self.log.push(format!("copy {library}:{path} → {to}"));
                    let truth = Self::loosen(&self.files[&(library, path)]);
                    self.files.insert((library, to), truth);
                }
                (9, _) => {
                    let Some((library, path)) = rng.pick(&self.directories).cloned() else {
                        return false;
                    };
                    let to = Self::join(parent(&path), &self.fresh("dir"));
                    self.touch_under(library, &path);
                    fs::rename(self.path(library, &path), self.path(library, &to)).unwrap();
                    self.log
                        .push(format!("rename directory {library}:{path} → {to}"));
                    let moved = |old: &str| -> Option<String> {
                        under(old, &path).then(|| format!("{to}{}", &old[path.len()..]))
                    };
                    for entry in &mut self.directories {
                        if entry.0 == library
                            && let Some(new) = moved(&entry.1)
                        {
                            entry.1 = new;
                        }
                    }
                    let files = std::mem::take(&mut self.files);
                    let mut renamed = Vec::new();
                    for ((at, old), truth) in files {
                        let new = if at == library { moved(&old) } else { None };
                        if let Some(new) = &new {
                            renamed.push((at, new.clone()));
                        }
                        self.files.insert((at, new.unwrap_or(old)), truth);
                    }
                    for key in renamed {
                        let truth = self.files[&key].clone();
                        let truth = self.moved(key.0, &key.1, truth);
                        self.files.insert(key, truth);
                    }
                }
                (10, _) => {
                    let Some((library, path)) = rng.pick(&self.directories).cloned() else {
                        return false;
                    };
                    self.touch_under(library, &path);
                    fs::remove_dir_all(self.path(library, &path)).unwrap();
                    self.log.push(format!("delete directory {library}:{path}"));
                    self.directories
                        .retain(|(at, old)| !(*at == library && under(old, &path)));
                    self.files
                        .retain(|(at, old), _| !(*at == library && under(old, &path)));
                }
                (11, _) => {
                    let library = rng.next() % 2;
                    let mut parents = vec![String::new()];
                    parents.extend(
                        self.directories
                            .iter()
                            .filter(|(at, _)| *at == library)
                            .map(|(_, path)| path.clone()),
                    );
                    let path = Self::join(rng.pick(&parents).unwrap(), &self.fresh("dir"));
                    fs::create_dir(self.path(library, &path)).unwrap();
                    self.log.push(format!("new directory {library}:{path}"));
                    self.directories.push((library, path));
                }
                _ => return false,
            }
            let files = &self.files;
            self.places.retain(|key| files.contains_key(key));
            true
        }

        fn observe(&self) -> Observed {
            let scans: Vec<_> = self
                .libraries
                .iter()
                .map(|library| scan(library.root.path()).unwrap())
                .collect();
            let sides: Vec<Side> = self
                .libraries
                .iter()
                .zip(&scans)
                .zip(LIBRARIES)
                .map(|((library, scan), name)| Side {
                    library: name,
                    store: &library.store,
                    scan,
                })
                .collect();
            observe(&sides).unwrap()
        }

        /// What the comparison says each file on disk is.
        fn claimed(&self, observed: &Observed) -> Result<HashMap<(usize, String), Truth>, String> {
            let index = |name: &str| {
                LIBRARIES
                    .iter()
                    .position(|library| *library == name)
                    .unwrap()
            };
            let mut claimed: HashMap<(usize, String), Truth> = HashMap::new();
            let mut claim = |key: (usize, String), truth: Truth| -> Result<(), String> {
                match claimed.insert(key.clone(), truth) {
                    Some(_) => Err(format!("{key:?} claimed twice")),
                    None => Ok(()),
                }
            };
            let mut changed = HashSet::new();
            let mut moves: Vec<Vec<(String, String)>> = vec![Vec::new(), Vec::new()];
            let mut deleted: Vec<Vec<String>> = vec![Vec::new(), Vec::new()];
            for change in &observed.changes {
                match change {
                    LocalChange::NewFile {
                        library,
                        path,
                        copy_of,
                        ..
                    } => claim(
                        (index(library), path.clone()),
                        copy_of.clone().map_or(Truth::New, Truth::Maybe),
                    )?,
                    LocalChange::Document {
                        library,
                        document,
                        after,
                        to_library,
                        ..
                    } => {
                        changed.insert(document.clone());
                        let at = index(to_library.as_deref().unwrap_or(library));
                        for path in after {
                            claim((at, path.clone()), Truth::Is(document.clone()))?;
                        }
                    }
                    LocalChange::FolderMoved {
                        library, from, to, ..
                    } => {
                        let at = index(library);
                        let from = now(&moves[at], from);
                        moves[at].push((from, to.clone()));
                    }
                    LocalChange::FolderDeleted { library, path, .. } => {
                        deleted[index(library)].push(path.clone());
                    }
                    LocalChange::NewFolder { .. } => {}
                }
            }
            // Documents without a change: every base name where it is now.
            for (document, (at, names)) in &self.base {
                if changed.contains(document) {
                    continue;
                }
                for name in names {
                    if deleted[*at]
                        .iter()
                        .any(|folder| name.path.starts_with(&format!("{folder}/")))
                    {
                        continue;
                    }
                    claim(
                        (*at, now(&moves[*at], &name.path)),
                        Truth::Is(document.clone()),
                    )?;
                }
            }
            Ok(claimed)
        }

        fn check(&self) -> Result<(), String> {
            let observed = self.observe();
            let claimed = self.claimed(&observed)?;
            // Every file on disk accounted for exactly once, and nothing else.
            let on_disk: HashSet<&(usize, String)> = self.files.keys().collect();
            for key in claimed.keys() {
                if !on_disk.contains(key) {
                    return Err(format!("{key:?} claimed but not on disk"));
                }
            }
            for (key, truth) in &self.files {
                let Some(said) = claimed.get(key) else {
                    return Err(format!("{key:?} not accounted for"));
                };
                let fine = match (truth, said) {
                    (Truth::Is(id), Truth::Is(other)) => id == other,
                    (Truth::Maybe(id), Truth::Is(other) | Truth::Maybe(other)) => id == other,
                    (Truth::Maybe(_), Truth::New) => true,
                    (Truth::New, Truth::New) => true,
                    _ => false,
                };
                if !fine {
                    return Err(format!("{key:?} is {truth:?}, taken for {said:?}"));
                }
            }
            for change in &observed.changes {
                if let LocalChange::Document {
                    document,
                    after,
                    edited,
                    ..
                } = change
                {
                    if !self.touched.contains(document) {
                        return Err(format!("{document} changed though nothing happened to it"));
                    }
                    // Never deleted while it is certainly still there.
                    if after.is_empty()
                        && self
                            .files
                            .values()
                            .any(|truth| *truth == Truth::Is(document.clone()))
                    {
                        return Err(format!("{document} taken for deleted"));
                    }
                    // Edited exactly when a file of it has other content than the base.
                    let base = &self.base[document].1[0].sha256;
                    let differs = self.files.iter().any(|((at, path), _)| {
                        claimed.get(&(*at, path.clone())) == Some(&Truth::Is(document.clone()))
                            && sha256_of(&self.path(*at, path)).unwrap() != *base
                    });
                    if differs != edited.is_some() {
                        return Err(format!(
                            "{document}: content differs {differs}, edited {edited:?}"
                        ));
                    }
                }
            }
            // The same disk, the same answer: a change settles.
            if self.observe().changes != observed.changes {
                return Err("two comparisons of the same disk differ".into());
            }
            Ok(())
        }
    }

    fn parent(path: &str) -> &str {
        path.rsplit_once('/').map_or("", |(parent, _)| parent)
    }

    fn under(path: &str, prefix: &str) -> bool {
        path == prefix || path.starts_with(&format!("{prefix}/"))
    }

    /// Where a base path is now, after the folder moves so far.
    fn now(moves: &[(String, String)], path: &str) -> String {
        let mut path = path.to_owned();
        for (from, to) in moves {
            if under(&path, from) {
                path = format!("{to}{}", &path[from.len()..]);
            }
        }
        path
    }

    #[test]
    fn random_user_actions_are_always_accounted_for() {
        for seed in 1..=300u64 {
            let mut world = world();
            let mut rng = Rng(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1);
            for _ in 0..20 {
                if !world.act(&mut rng) {
                    continue;
                }
                if let Err(problem) = world.check() {
                    panic!(
                        "seed {seed}: {problem}\n  after: {}",
                        world.log.join("\n         ")
                    );
                }
            }
        }
    }
}
