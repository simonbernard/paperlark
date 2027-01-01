//! Renames and moves sent to the server.

use std::fs;
use std::path::Path;

use paperlark_sync::first_sync::sha256_of;
use paperlark_sync::local::{LocalChange, Scan, Side, observe, scan};
use paperlark_sync::names::{Sent, ensure_inbox, move_folders, send_library_moves, send_names};
use paperlark_sync::push::create_folders;
use paperlark_sync::state::{Happened, Name, Store};
use paperlark_sync::{Client, server_url};
use serde_json::json;
use wiremock::matchers::method;
use wiremock::{Mock, MockServer, ResponseTemplate};

const A: &str = "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21";
const B: &str = "1c8e3d2f-6a5b-4d4c-8b9f-8e7d6c5b4a32";
const HAUS: &str = "a0000000-0000-4000-8000-000000000001";
const STEUER: &str = "a0000000-0000-4000-8000-000000000002";
const FERIEN: &str = "a0000000-0000-4000-8000-000000000003";
const NEW_FOLDER: &str = "a0000000-0000-4000-8000-000000000005";

struct Library {
    root: tempfile::TempDir,
    store: Store,
}

/// Documents: Haus/a.pdf (A), Eingang/b.pdf (B), the folders Haus and Steuer. Photos: the
/// folder Ferien.
struct Synced {
    documents: Library,
    photos: Library,
    _data: tempfile::TempDir,
    client: Client,
    server: MockServer,
}

fn nanos(file: &Path) -> i64 {
    fs::metadata(file)
        .unwrap()
        .modified()
        .unwrap()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos() as i64
}

fn library(data: &Path, name: &str, folders: &[(&str, &str)]) -> Library {
    let root = tempfile::tempdir().unwrap();
    let store = Store::open(&data.join(format!("{name}.sqlite"))).unwrap();
    fs::create_dir(root.path().join("Eingang")).unwrap();
    store.set_meta("inbox", "Eingang").unwrap();
    for (id, path) in folders {
        fs::create_dir(root.path().join(path)).unwrap();
        let identity = paperlark_platform::identity(&root.path().join(path)).unwrap();
        store.put_folder(id, path, &identity).unwrap();
    }
    Library { root, store }
}

fn remember(library: &mut Library, path: &str, document: &str, folder: Option<&str>) {
    let file = library.root.path().join(path);
    fs::write(&file, format!("content of {document}")).unwrap();
    paperlark_platform::set_document_id(&file, document).unwrap();
    library
        .store
        .replace_names(
            document,
            &[Name {
                path: path.into(),
                document: document.into(),
                folder: folder.map(Into::into),
                identity: paperlark_platform::identity(&file).unwrap(),
                size: fs::metadata(&file).unwrap().len() as i64,
                modified: nanos(&file),
                sha256: sha256_of(&file).unwrap(),
                revision: 1,
            }],
        )
        .unwrap();
}

async fn synced() -> Synced {
    let server = MockServer::start().await;
    let client = Client::new(server_url(&server.uri()).unwrap()).with_token("tok");
    let data = tempfile::tempdir().unwrap();
    let mut documents = library(
        data.path(),
        "documents",
        &[(HAUS, "Haus"), (STEUER, "Steuer")],
    );
    let photos = library(data.path(), "photos", &[(FERIEN, "Ferien")]);
    remember(&mut documents, "Haus/a.pdf", A, Some(HAUS));
    remember(&mut documents, "Eingang/b.pdf", B, None);
    // Whatever is not mocked otherwise succeeds.
    Mock::given(wiremock::matchers::path_regex("^/api/folders.*"))
        .respond_with(
            ResponseTemplate::new(200)
                .set_body_json(json!({ "id": NEW_FOLDER, "library": "documents", "path": "x" })),
        )
        .with_priority(u8::MAX)
        .mount(&server)
        .await;
    Mock::given(wiremock::matchers::path_regex("^/api/documents/.*"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({})))
        .with_priority(u8::MAX)
        .mount(&server)
        .await;
    Synced {
        documents,
        photos,
        _data: data,
        client,
        server,
    }
}

impl Synced {
    fn docs(&self) -> &Path {
        self.documents.root.path()
    }

    fn scans(&self) -> (Scan, Scan) {
        (
            scan(self.docs()).unwrap(),
            scan(self.photos.root.path()).unwrap(),
        )
    }

    fn changes(&self) -> Vec<LocalChange> {
        let (documents, photos) = self.scans();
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
        .changes
    }

    async fn send(&mut self) -> Sent {
        let changes = self.changes();
        let (documents, _) = self.scans();
        send_names(
            &self.client,
            "documents",
            &changes,
            &documents,
            &mut self.documents.store,
        )
        .await
        .unwrap()
    }

    /// The changing requests the server received: method, path and query, body.
    async fn calls(&self) -> Vec<(String, String, String)> {
        self.server
            .received_requests()
            .await
            .unwrap()
            .into_iter()
            .filter(|request| request.method.as_str() != "GET")
            .map(|request| {
                let target = match request.url.query() {
                    Some(query) => format!("{}?{query}", request.url.path()),
                    None => request.url.path().to_owned(),
                };
                (
                    request.method.to_string(),
                    target,
                    String::from_utf8_lossy(&request.body).into_owned(),
                )
            })
            .collect()
    }
}

fn call(method: &str, target: &str, body: &str) -> (String, String, String) {
    (method.into(), target.into(), body.into())
}

#[tokio::test]
async fn a_rename_renames_the_document_and_the_base_follows() {
    let mut synced = synced().await;
    fs::rename(
        synced.docs().join("Haus/a.pdf"),
        synced.docs().join("Haus/Rechnung.pdf"),
    )
    .unwrap();

    let sent = synced.send().await;

    assert_eq!(sent.documents, 1);
    assert_eq!(
        synced.calls().await,
        vec![call(
            "PATCH",
            &format!("/api/documents/{A}"),
            r#"{"filename":"Rechnung.pdf"}"#
        )]
    );
    let activity = synced.documents.store.activity().unwrap();
    assert_eq!(
        (activity[0].kind, activity[0].path.as_str()),
        (Happened::Moved, "Haus/Rechnung.pdf")
    );
    assert_eq!(synced.changes(), vec![]);
}

#[tokio::test]
async fn a_move_is_one_change_of_its_folder() {
    let mut synced = synced().await;
    fs::rename(
        synced.docs().join("Haus/a.pdf"),
        synced.docs().join("Steuer/a.pdf"),
    )
    .unwrap();

    synced.send().await;

    assert_eq!(
        synced.calls().await,
        vec![call(
            "PATCH",
            &format!("/api/documents/{A}"),
            &format!(r#"{{"folder_id":"{STEUER}"}}"#)
        )]
    );
    assert_eq!(
        synced.documents.store.names_of(A).unwrap()[0]
            .folder
            .as_deref(),
        Some(STEUER)
    );
    assert_eq!(synced.changes(), vec![]);
}

#[tokio::test]
async fn a_second_name_of_a_document_is_a_new_file_not_a_move() {
    let mut synced = synced().await;
    let root = synced.docs().to_path_buf();
    fs::hard_link(root.join("Haus/a.pdf"), root.join("Steuer/a.pdf")).unwrap();

    let sent = synced.send().await;

    assert_eq!(sent, Sent::default());
    assert_eq!(synced.calls().await, vec![]);
    assert!(synced.changes().iter().any(|change| matches!(
        change,
        LocalChange::NewFile { path, copy_of: Some(of), .. } if path == "Steuer/a.pdf" && of == A
    )));
}

#[tokio::test]
async fn out_of_the_inbox_into_the_root_or_into_a_folder() {
    let mut synced = synced().await;
    fs::rename(
        synced.docs().join("Eingang/b.pdf"),
        synced.docs().join("b.pdf"),
    )
    .unwrap();
    synced.send().await;
    assert_eq!(
        synced.calls().await,
        vec![call(
            "PATCH",
            &format!("/api/documents/{B}"),
            r#"{"folder_id":null}"#
        )]
    );

    let mut synced = self::synced().await;
    fs::rename(
        synced.docs().join("Eingang/b.pdf"),
        synced.docs().join("Steuer/b.pdf"),
    )
    .unwrap();
    synced.send().await;
    assert_eq!(
        synced.calls().await,
        vec![call(
            "PATCH",
            &format!("/api/documents/{B}"),
            &format!(r#"{{"folder_id":"{STEUER}"}}"#)
        )]
    );
}

#[tokio::test]
async fn an_edited_document_or_one_in_a_directory_without_folder_waits() {
    let mut synced = synced().await;
    let root = synced.docs().to_path_buf();
    fs::rename(root.join("Haus/a.pdf"), root.join("Haus/Rechnung.pdf")).unwrap();
    fs::write(root.join("Haus/Rechnung.pdf"), b"edited").unwrap();
    fs::create_dir(root.join("Neu")).unwrap();
    fs::rename(root.join("Eingang/b.pdf"), root.join("Neu/b.pdf")).unwrap();

    let sent = synced.send().await;

    assert_eq!(sent, Sent::default());
    assert_eq!(synced.calls().await, vec![]);
}

#[tokio::test]
async fn a_refusal_leaves_the_base_as_it_was() {
    let mut synced = synced().await;
    Mock::given(method("PATCH"))
        .respond_with(
            ResponseTemplate::new(404).set_body_json(
                json!({ "code": "folder_not_found", "detail": "gone", "params": {} }),
            ),
        )
        .mount(&synced.server)
        .await;
    fs::rename(
        synced.docs().join("Haus/a.pdf"),
        synced.docs().join("Steuer/a.pdf"),
    )
    .unwrap();

    let sent = synced.send().await;

    assert_eq!(
        sent.failed,
        vec![("Steuer/a.pdf".to_owned(), "folder_not_found".to_owned())]
    );
    assert_eq!(
        synced.documents.store.names_of(A).unwrap()[0].path,
        "Haus/a.pdf"
    );
}

#[tokio::test]
async fn into_the_other_library_into_a_folder_or_its_root() {
    let mut synced = synced().await;
    let photos = synced.photos.root.path().to_path_buf();
    fs::rename(
        synced.docs().join("Haus/a.pdf"),
        photos.join("Ferien/a.pdf"),
    )
    .unwrap();
    fs::rename(synced.docs().join("Eingang/b.pdf"), photos.join("b.pdf")).unwrap();

    let changes = synced.changes();
    let (_, photo_scan) = synced.scans();
    let sent = send_library_moves(
        &synced.client,
        ("documents", &mut synced.documents.store),
        ("photos", &mut synced.photos.store, &photo_scan),
        &changes,
    )
    .await
    .unwrap();

    assert_eq!(sent.documents, 2);
    assert_eq!(
        synced.calls().await,
        vec![
            call(
                "PATCH",
                &format!("/api/documents/{A}"),
                &format!(r#"{{"folder_id":"{FERIEN}","library":"photos"}}"#)
            ),
            // Into the photos' root, not the date folder the server would choose.
            call(
                "PATCH",
                &format!("/api/documents/{B}"),
                r#"{"folder_id":null,"library":"photos"}"#
            ),
        ]
    );
    assert_eq!(synced.documents.store.names_of(A).unwrap(), vec![]);
    assert_eq!(
        synced.photos.store.names_of(A).unwrap()[0]
            .folder
            .as_deref(),
        Some(FERIEN)
    );
    assert_eq!(synced.changes(), vec![]);
}

impl Synced {
    /// Creates new folders, then sends folder moves, as a round does.
    async fn send_folders(&mut self) -> Sent {
        let changes = self.changes();
        let (documents, _) = self.scans();
        let failed = create_folders(
            &self.client,
            "documents",
            &changes,
            &documents,
            &mut self.documents.store,
        )
        .await
        .unwrap();
        assert_eq!(failed, vec![]);
        move_folders(
            &self.client,
            "documents",
            &changes,
            &mut self.documents.store,
        )
        .await
        .unwrap()
    }
}

#[tokio::test]
async fn a_renamed_folder_is_one_change_its_documents_keep_their_names() {
    let mut synced = synced().await;
    fs::rename(synced.docs().join("Haus"), synced.docs().join("Wohnung")).unwrap();

    let sent = synced.send_folders().await;

    assert_eq!(sent.documents, 1);
    assert_eq!(
        synced.calls().await,
        vec![call(
            "PATCH",
            &format!("/api/folders/{HAUS}"),
            r#"{"name":"Wohnung","parent_id":null}"#
        )]
    );
    assert_eq!(
        synced.documents.store.names_of(A).unwrap()[0].path,
        "Wohnung/a.pdf"
    );
    assert_eq!(synced.changes(), vec![]);
}

#[tokio::test]
async fn a_folder_moved_into_another_or_into_a_new_one() {
    let mut synced = synced().await;
    let root = synced.docs().to_path_buf();
    fs::rename(root.join("Steuer"), root.join("Haus/Steuer")).unwrap();
    synced.send_folders().await;
    assert_eq!(
        synced.calls().await,
        vec![call(
            "PATCH",
            &format!("/api/folders/{STEUER}"),
            &format!(r#"{{"name":"Steuer","parent_id":"{HAUS}"}}"#)
        )]
    );
    assert_eq!(synced.changes(), vec![]);

    // Into a directory that is no folder yet: it is created first, in the same round.
    fs::create_dir(root.join("Archiv")).unwrap();
    fs::rename(root.join("Haus"), root.join("Archiv/Haus")).unwrap();
    synced.send_folders().await;
    assert_eq!(
        synced.calls().await[1..],
        [
            call(
                "POST",
                "/api/folders",
                r#"{"library":"documents","name":"Archiv"}"#
            ),
            call(
                "PATCH",
                &format!("/api/folders/{HAUS}"),
                &format!(r#"{{"name":"Haus","parent_id":"{NEW_FOLDER}"}}"#)
            ),
        ]
    );
    assert_eq!(
        synced
            .documents
            .store
            .folders()
            .unwrap()
            .get(STEUER)
            .map(String::as_str),
        Some("Archiv/Haus/Steuer")
    );
    assert_eq!(synced.changes(), vec![]);
}

#[tokio::test]
async fn the_inbox_folder_comes_back_a_renamed_one_is_a_new_folder() {
    let synced = synced().await;
    let root = synced.docs().to_path_buf();
    fs::rename(root.join("Eingang"), root.join("Scans")).unwrap();

    assert!(ensure_inbox(&root, &synced.documents.store).unwrap());
    assert!(root.join("Eingang").is_dir());
    assert!(!ensure_inbox(&root, &synced.documents.store).unwrap());
    let changes = synced.changes();
    assert!(changes.contains(&LocalChange::NewFolder {
        library: "documents".into(),
        path: "Scans".into(),
    }));
}

#[tokio::test]
async fn a_document_the_photos_refuse_stays_where_it_is_and_is_not_sent_again() {
    let mut synced = synced().await;
    Mock::given(method("PATCH"))
        .respond_with(ResponseTemplate::new(422).set_body_json(
            json!({ "code": "not_an_image", "detail": "images only", "params": {} }),
        ))
        .mount(&synced.server)
        .await;
    let photos = synced.photos.root.path().to_path_buf();
    fs::rename(
        synced.docs().join("Haus/a.pdf"),
        photos.join("Ferien/a.pdf"),
    )
    .unwrap();

    for _ in 0..2 {
        let changes = synced.changes();
        let (_, photo_scan) = synced.scans();
        let sent = send_library_moves(
            &synced.client,
            ("documents", &mut synced.documents.store),
            ("photos", &mut synced.photos.store, &photo_scan),
            &changes,
        )
        .await
        .unwrap();
        assert_eq!(sent, Sent::default());
    }

    assert_eq!(synced.calls().await.len(), 1, "asked once, not every round");
    assert!(photos.join("Ferien/a.pdf").exists());
    assert_eq!(
        synced.documents.store.names_of(A).unwrap()[0].path,
        "Haus/a.pdf"
    );
    let mut pushed = paperlark_sync::push::Pushed::default();
    paperlark_sync::push::tally(&synced.photos.store, &mut pushed).unwrap();
    assert_eq!(
        pushed.rejected,
        vec![("Ferien/a.pdf".to_owned(), "not_an_image".to_owned())]
    );
}
