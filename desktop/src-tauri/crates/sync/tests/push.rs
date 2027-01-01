//! New files and folders sent to the server, and uploads that became documents.

use std::fs;
use std::path::Path;

use paperlark_sync::first_sync::sha256_of;
use paperlark_sync::local::{LocalChange, Side, observe, scan};
use paperlark_sync::push::{create_folders, poll_uploads, tally, upload_edits, upload_new_files};
use paperlark_sync::state::{Happened, Name, Store, UploadState};
use paperlark_sync::{Client, server_url};
use serde_json::{Value, json};
use wiremock::matchers::{method, path, path_regex};
use wiremock::{Mock, MockServer, Request, ResponseTemplate};

const DOC: &str = "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21";
const UPLOAD: &str = "5a6b7c8d-9e0f-4a1b-8c2d-3e4f5a6b7c8d";
const NEW: &str = "6b7c8d9e-0f1a-4b2c-9d3e-4f5a6b7c8d9e";

/// A documents folder synchronized before: the folder Haus with Haus/a.pdf, an inbox folder.
struct Synced {
    root: tempfile::TempDir,
    _data: tempfile::TempDir,
    store: Store,
    client: Client,
    server: MockServer,
}

async fn synced() -> Synced {
    let server = MockServer::start().await;
    let client = Client::new(server_url(&server.uri()).unwrap()).with_token("tok");
    let root = tempfile::tempdir().unwrap();
    let data = tempfile::tempdir().unwrap();
    let mut store = Store::open(&data.path().join("documents.sqlite")).unwrap();
    fs::create_dir(root.path().join("Eingang")).unwrap();
    store.set_meta("inbox", "Eingang").unwrap();
    fs::create_dir(root.path().join("Haus")).unwrap();
    let identity = paperlark_platform::identity(&root.path().join("Haus")).unwrap();
    store.put_folder("f-haus", "Haus", &identity).unwrap();
    let file = root.path().join("Haus/a.pdf");
    fs::write(&file, b"a").unwrap();
    paperlark_platform::set_document_id(&file, DOC).unwrap();
    let metadata = fs::metadata(&file).unwrap();
    store
        .replace_names(
            DOC,
            &[Name {
                path: "Haus/a.pdf".into(),
                document: DOC.into(),
                folder: Some("f-haus".into()),
                identity: paperlark_platform::identity(&file).unwrap(),
                size: 1,
                modified: metadata
                    .modified()
                    .unwrap()
                    .duration_since(std::time::UNIX_EPOCH)
                    .unwrap()
                    .as_nanos() as i64,
                sha256: sha256_of(&file).unwrap(),
                revision: 1,
            }],
        )
        .unwrap();
    Synced {
        root,
        _data: data,
        store,
        client,
        server,
    }
}

impl Synced {
    fn root(&self) -> &Path {
        self.root.path()
    }

    /// Scans, compares, creates folders, and uploads, as a round does.
    async fn push(&mut self) -> paperlark_sync::push::Pushed {
        let found = scan(self.root()).unwrap();
        let changes = observe(&[Side {
            library: "documents",
            store: &self.store,
            scan: &found,
        }])
        .unwrap()
        .changes;
        let failed = create_folders(&self.client, "documents", &changes, &found, &mut self.store)
            .await
            .unwrap();
        assert_eq!(failed, vec![]);
        let mut pushed =
            upload_new_files(&self.client, "documents", &changes, &found, &mut self.store)
                .await
                .unwrap();
        let edits = upload_edits(&self.client, "documents", &changes, &found, &mut self.store)
            .await
            .unwrap();
        pushed.sent += edits.sent;
        pushed.failed.extend(edits.failed);
        tally(&self.store, &mut pushed).unwrap();
        pushed
    }

    async fn poll(&mut self) -> bool {
        let found = scan(self.root()).unwrap();
        poll_uploads(&self.client, self.root.path(), &found, &mut self.store)
            .await
            .unwrap()
    }

    /// The uploads the server received: query string, and the bytes.
    async fn uploads(&self) -> Vec<(String, Vec<u8>)> {
        self.server
            .received_requests()
            .await
            .unwrap()
            .into_iter()
            .filter(|request| {
                request.method.as_str() == "POST" && request.url.path() == "/api/uploads"
            })
            .map(|request| (request.url.query().unwrap_or("").to_owned(), request.body))
            .collect()
    }
}

async fn accept_uploads(server: &MockServer) {
    Mock::given(method("POST"))
        .and(path("/api/uploads"))
        .respond_with(
            ResponseTemplate::new(201)
                .set_body_json(json!({ "upload_id": UPLOAD, "state": "received" })),
        )
        .mount(server)
        .await;
}

/// The server made the upload the document `NEW`, with this content.
async fn registered(server: &MockServer, bytes: &[u8]) {
    Mock::given(method("GET"))
        .and(path(format!("/api/uploads/{UPLOAD}")))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            json!({ "upload_id": UPLOAD, "state": "processing", "document_id": NEW }),
        ))
        .mount(server)
        .await;
    let sha256 = {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join("x"), bytes).unwrap();
        sha256_of(&dir.path().join("x")).unwrap()
    };
    Mock::given(method("POST"))
        .and(path("/api/sync/details"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({
            "documents": [{
                "id": NEW, "filename": "Scan.pdf", "library": "documents", "revision": 1,
                "inbox": true, "taken_on": null, "sha256": sha256, "size_bytes": bytes.len(),
                "deleted": false, "folder_id": null,
            }],
            "folders": [],
        })))
        .mount(server)
        .await;
}

/// An upload as the server received it: its query, without the time, and the bytes.
type Sent = (Vec<(String, String)>, Vec<u8>);

fn query(pairs: &str) -> Vec<(String, String)> {
    let mut pairs: Vec<(String, String)> = url::form_urlencoded::parse(pairs.as_bytes())
        .into_owned()
        .filter(|(key, _)| key != "modified_at")
        .collect();
    pairs.sort();
    pairs
}

fn pairs(items: &[(&str, &str)]) -> Vec<(String, String)> {
    let mut pairs: Vec<(String, String)> = items
        .iter()
        .map(|(key, value)| ((*key).into(), (*value).into()))
        .collect();
    pairs.sort();
    pairs
}

#[tokio::test]
async fn where_a_new_file_lies_decides_where_it_goes_new_folders_first() {
    let mut synced = synced().await;
    accept_uploads(&synced.server).await;
    Mock::given(method("POST"))
        .and(path("/api/folders"))
        .respond_with(|request: &Request| {
            let body: Value = serde_json::from_slice(&request.body).unwrap();
            let (id, path) = match body["name"].as_str().unwrap() {
                "Auto" => ("f-auto", "Auto".to_owned()),
                name => ("f-werkstatt", format!("Auto/{name}")),
            };
            ResponseTemplate::new(201)
                .set_body_json(json!({ "id": id, "library": "documents", "path": path }))
        })
        .mount(&synced.server)
        .await;
    let root = synced.root().to_path_buf();
    fs::write(root.join("Brief.pdf"), b"root").unwrap();
    fs::write(root.join("Eingang/Scan.pdf"), b"inbox").unwrap();
    fs::write(root.join("Haus/Angebot.pdf"), b"folder").unwrap();
    fs::create_dir_all(root.join("Auto/Werkstatt")).unwrap();
    fs::write(root.join("Auto/Werkstatt/Rechnung.pdf"), b"new folder").unwrap();
    fs::create_dir(root.join("Eingang/Stapel")).unwrap();
    fs::write(root.join("Eingang/Stapel/x.pdf"), b"below the inbox").unwrap();

    let pushed = synced.push().await;

    let folders: Vec<Value> = synced
        .server
        .received_requests()
        .await
        .unwrap()
        .into_iter()
        .filter(|request| request.url.path() == "/api/folders")
        .map(|request| serde_json::from_slice(&request.body).unwrap())
        .collect();
    assert_eq!(
        folders,
        vec![
            json!({ "name": "Auto", "library": "documents" }),
            json!({ "name": "Werkstatt", "parent_id": "f-auto" }),
        ]
    );
    assert_eq!(
        synced
            .store
            .folders()
            .unwrap()
            .get("f-werkstatt")
            .map(String::as_str),
        Some("Auto/Werkstatt")
    );
    let mut uploads: Vec<Sent> = synced
        .uploads()
        .await
        .into_iter()
        .map(|(pairs, body)| (query(&pairs), body))
        .collect();
    uploads.sort();
    let mut expected = vec![
        (
            pairs(&[
                ("filename", "Rechnung.pdf"),
                ("library", "documents"),
                ("folder", "Auto/Werkstatt"),
            ]),
            b"new folder".to_vec(),
        ),
        (
            pairs(&[("filename", "Brief.pdf"), ("library", "documents")]),
            b"root".to_vec(),
        ),
        (
            pairs(&[
                ("filename", "Scan.pdf"),
                ("library", "documents"),
                ("inbox", "true"),
            ]),
            b"inbox".to_vec(),
        ),
        (
            pairs(&[
                ("filename", "Angebot.pdf"),
                ("library", "documents"),
                ("folder", "Haus"),
            ]),
            b"folder".to_vec(),
        ),
    ];
    expected.sort();
    assert_eq!(uploads, expected);
    // Below the inbox folder is nowhere on the server: left alone.
    assert_eq!((pushed.sent, pushed.pending), (4, 4));

    // Sent already: the next round waits for the server instead of sending again, also after
    // a restart, since the base remembers.
    let path = synced._data.path().join("documents.sqlite");
    synced.store = Store::open(&path).unwrap();
    let again = synced.push().await;
    assert_eq!((again.sent, again.pending), (0, 4));
    assert_eq!(synced.uploads().await.len(), 4);
}

#[tokio::test]
async fn an_upload_that_became_a_document_is_its_name_where_the_file_is_now() {
    let mut synced = synced().await;
    accept_uploads(&synced.server).await;
    let root = synced.root().to_path_buf();
    fs::write(root.join("Eingang/Scan.pdf"), b"scan").unwrap();
    synced.push().await;
    // Still processing, no document yet.
    Mock::given(method("GET"))
        .and(path(format!("/api/uploads/{UPLOAD}")))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            json!({ "upload_id": UPLOAD, "state": "processing", "document_id": null }),
        ))
        .up_to_n_times(1)
        .mount(&synced.server)
        .await;
    assert!(synced.poll().await);
    assert_eq!(synced.store.names_of(NEW).unwrap(), vec![]);

    // Meanwhile the user moved it; then the server registered it.
    fs::rename(root.join("Eingang/Scan.pdf"), root.join("Haus/Scan.pdf")).unwrap();
    registered(&synced.server, b"scan").await;
    assert!(synced.poll().await);

    let names = synced.store.names_of(NEW).unwrap();
    assert_eq!(names.len(), 1);
    assert_eq!(names[0].path, "Haus/Scan.pdf");
    assert_eq!(names[0].folder.as_deref(), Some("f-haus"));
    assert_eq!(
        paperlark_platform::document_id(&root.join("Haus/Scan.pdf"))
            .unwrap()
            .as_deref(),
        Some(NEW)
    );
    assert_eq!(synced.store.uploads().unwrap(), vec![]);
    let activity = synced.store.activity().unwrap();
    assert_eq!(
        (
            activity[0].kind,
            activity[0].path.as_str(),
            activity[0].document.as_deref()
        ),
        (Happened::Uploaded, "Haus/Scan.pdf", Some(NEW))
    );
    // Nothing left to tell the server.
    let found = scan(&root).unwrap();
    let changes = observe(&[Side {
        library: "documents",
        store: &synced.store,
        scan: &found,
    }])
    .unwrap()
    .changes;
    assert_eq!(changes, vec![]);
}

#[tokio::test]
async fn a_file_edited_while_the_server_processed_it_shows_as_edited() {
    let mut synced = synced().await;
    accept_uploads(&synced.server).await;
    let root = synced.root().to_path_buf();
    fs::write(root.join("Scan.pdf"), b"scan").unwrap();
    synced.push().await;
    fs::write(root.join("Scan.pdf"), b"scan, edited").unwrap();
    registered(&synced.server, b"scan").await;
    assert!(synced.poll().await);

    let found = scan(&root).unwrap();
    let changes = observe(&[Side {
        library: "documents",
        store: &synced.store,
        scan: &found,
    }])
    .unwrap()
    .changes;
    assert!(
        matches!(&changes[..], [LocalChange::Document { document, edited: Some(_), .. }] if document == NEW),
        "{changes:?}"
    );
}

#[tokio::test]
async fn a_refused_file_waits_until_it_changes() {
    let mut synced = synced().await;
    accept_uploads(&synced.server).await;
    Mock::given(method("GET"))
        .and(path(format!("/api/uploads/{UPLOAD}")))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            json!({ "upload_id": UPLOAD, "state": "failed", "document_id": null, "steps": [
                    { "step": "check", "status": "failed", "error_code": "unsupported_format" },
                ] }),
        ))
        .mount(&synced.server)
        .await;
    Mock::given(method("POST"))
        .and(path_regex("^/api/uploads/.*/dismiss$"))
        .respond_with(ResponseTemplate::new(204))
        .mount(&synced.server)
        .await;
    let root = synced.root().to_path_buf();
    fs::write(root.join("Notizen.xyz"), b"unknown format").unwrap();
    synced.push().await;
    assert!(synced.poll().await);
    let uploads = synced.store.uploads().unwrap();
    assert_eq!(uploads[0].state, UploadState::Rejected);
    let dismissed = synced
        .server
        .received_requests()
        .await
        .unwrap()
        .iter()
        .any(|request| request.url.path().ends_with("/dismiss"));
    assert!(
        dismissed,
        "hidden from the web interface's unfinished uploads"
    );

    let unchanged = synced.push().await;
    assert_eq!(
        unchanged.rejected,
        vec![("Notizen.xyz".to_owned(), "unsupported_format".to_owned())]
    );
    assert_eq!(synced.uploads().await.len(), 1);

    fs::write(root.join("Notizen.xyz"), b"another try").unwrap();
    synced.poll().await;
    synced.push().await;
    assert_eq!(synced.uploads().await.len(), 2);
}

#[tokio::test]
async fn a_file_refused_when_sent_is_rejected_at_once() {
    let mut synced = synced().await;
    Mock::given(method("POST"))
        .and(path("/api/uploads"))
        .respond_with(ResponseTemplate::new(413).set_body_json(
            json!({ "code": "upload_too_large", "detail": "too large", "params": {} }),
        ))
        .mount(&synced.server)
        .await;
    fs::write(synced.root().join("Film.mov"), b"large").unwrap();
    let pushed = synced.push().await;
    assert_eq!(
        pushed.rejected,
        vec![("Film.mov".to_owned(), "upload_too_large".to_owned())]
    );
    assert_eq!(pushed.sent, 0);
}

#[tokio::test]
async fn copies_of_a_document_are_new_documents_even_with_its_name_and_content() {
    let mut synced = synced().await;
    accept_uploads(&synced.server).await;
    let root = synced.root().to_path_buf();
    fs::create_dir(root.join("Steuer")).unwrap();
    let identity = paperlark_platform::identity(&root.join("Steuer")).unwrap();
    synced
        .store
        .put_folder("f-steuer", "Steuer", &identity)
        .unwrap();
    for to in ["Steuer/a.pdf", "Steuer/a Kopie.pdf"] {
        fs::copy(root.join("Haus/a.pdf"), root.join(to)).unwrap();
        paperlark_platform::set_document_id(&root.join(to), DOC).unwrap();
    }

    synced.push().await;

    let uploads = synced.uploads().await;
    assert_eq!(uploads.len(), 2, "{uploads:?}");
    assert!(
        uploads
            .iter()
            .all(|(target, _)| !target.contains("document_id"))
    );
}

/// The server made the upload a new version of `DOC`, revision `revision`, with this content.
async fn new_version(server: &MockServer, bytes: &[u8], revision: i64) {
    Mock::given(method("GET"))
        .and(path(format!("/api/uploads/{UPLOAD}")))
        .respond_with(ResponseTemplate::new(200).set_body_json(
            json!({ "upload_id": UPLOAD, "state": "processing", "document_id": DOC }),
        ))
        .mount(server)
        .await;
    let sha256 = {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join("x"), bytes).unwrap();
        sha256_of(&dir.path().join("x")).unwrap()
    };
    Mock::given(method("POST"))
        .and(path("/api/sync/details"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({
            "documents": [{
                "id": DOC, "filename": "a.pdf", "library": "documents", "revision": revision,
                "inbox": false, "taken_on": null, "sha256": sha256, "size_bytes": bytes.len(),
                "deleted": false,
                "folder_id": "f-haus",
            }],
            "folders": [],
        })))
        .mount(server)
        .await;
}

impl Synced {
    fn changes(&self) -> Vec<LocalChange> {
        let found = scan(self.root()).unwrap();
        observe(&[Side {
            library: "documents",
            store: &self.store,
            scan: &found,
        }])
        .unwrap()
        .changes
    }
}

#[tokio::test]
async fn an_edit_is_a_new_version_of_the_document() {
    let mut synced = synced().await;
    accept_uploads(&synced.server).await;
    let root = synced.root().to_path_buf();
    fs::write(root.join("Haus/a.pdf"), b"a, edited").unwrap();

    let pushed = synced.push().await;
    assert_eq!((pushed.sent, pushed.pending), (1, 1));
    let uploads = synced.uploads().await;
    assert_eq!(
        query(&uploads[0].0),
        pairs(&[
            ("filename", "a.pdf"),
            ("document_id", DOC),
            ("expected_revision", "1")
        ])
    );
    assert_eq!(uploads[0].1, b"a, edited");
    // Sent once; the next round waits for the server.
    assert_eq!(synced.push().await.sent, 0);

    new_version(&synced.server, b"a, edited", 2).await;
    assert!(synced.poll().await);
    let names = synced.store.names_of(DOC).unwrap();
    assert_eq!(
        (names[0].revision, names[0].sha256.clone()),
        (2, sha256_of(&root.join("Haus/a.pdf")).unwrap())
    );
    assert_eq!(synced.changes(), vec![]);
}

#[tokio::test]
async fn a_newer_revision_on_the_server_is_overwritten_the_last_upload_wins() {
    let mut synced = synced().await;
    Mock::given(method("POST"))
        .and(path("/api/uploads"))
        .and(wiremock::matchers::query_param("expected_revision", "1"))
        .respond_with(ResponseTemplate::new(409).set_body_json(
            json!({ "code": "revision_conflict", "detail": "changed", "params": {} }),
        ))
        .mount(&synced.server)
        .await;
    Mock::given(method("POST"))
        .and(path("/api/uploads"))
        .and(wiremock::matchers::query_param("expected_revision", "3"))
        .respond_with(
            ResponseTemplate::new(201)
                .set_body_json(json!({ "upload_id": UPLOAD, "state": "received" })),
        )
        .mount(&synced.server)
        .await;
    new_version(&synced.server, b"changed on the web", 3).await;
    fs::write(synced.root().join("Haus/a.pdf"), b"a, edited").unwrap();

    let pushed = synced.push().await;

    assert_eq!((pushed.sent, pushed.failed.len()), (1, 0));
    assert_eq!(synced.uploads().await.len(), 2);
}
