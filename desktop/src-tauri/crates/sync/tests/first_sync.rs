//! The first sync against a fake server that answers like the Paperlark API.

use std::fs;

use paperlark_sync::first_sync::{Progress, first_sync, sha256_of};
use paperlark_sync::state::Store;
use paperlark_sync::{Client, server_url};
use serde_json::json;
use wiremock::matchers::{method, path};
use wiremock::{Mock, MockServer, ResponseTemplate};

const INVOICE: &str = "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21";
const LOOSE: &str = "1c8e3d2f-6a5b-4d4c-8b9f-8e7d6c5b4a32";
const SCAN: &str = "2d7f4e3a-7b6c-4e5d-9c0a-9f8e7d6c5b43";
const PHOTO: &str = "3e6a5f4b-8c7d-4f6e-8d1b-0a9f8e7d6c54";

fn sha(bytes: &[u8]) -> String {
    let dir = tempfile::tempdir().unwrap();
    let file = dir.path().join("x");
    fs::write(&file, bytes).unwrap();
    sha256_of(&file).unwrap()
}

fn document(
    id: &str,
    filename: &str,
    library: &str,
    inbox: bool,
    bytes: &[u8],
    memberships: serde_json::Value,
) -> serde_json::Value {
    // Photos were taken on 2015-04-10.
    let taken_on = (library == "photos").then_some("2015-04-10");
    json!({
        "id": id, "filename": filename, "library": library, "revision": 1, "inbox": inbox,
        "taken_on": taken_on, "sha256": sha(bytes), "size_bytes": bytes.len(), "memberships": memberships,
    })
}

async fn server() -> MockServer {
    let server = MockServer::start().await;
    let snapshot = json!({
        "change": 42,
        "folders": [
            { "id": "f-haus", "library": "documents", "parent_id": null, "name": "Haus", "path": "Haus" },
            { "id": "f-handwerker", "library": "documents", "parent_id": "f-haus", "name": "Handwerker", "path": "Haus/Handwerker" },
            { "id": "f-steuer", "library": "documents", "parent_id": null, "name": "Steuer", "path": "Steuer" },
            { "id": "f-2025", "library": "photos", "parent_id": null, "name": "2025", "path": "2025" },
        ],
        "documents": [
            document(INVOICE, "Rechnung Müller.pdf", "documents", false, b"invoice", json!([
                { "folder_id": "f-handwerker", "filename": "Rechnung Müller.pdf", "kind": "manual" },
                { "folder_id": "f-steuer", "filename": "Rechnung Müller (2).pdf", "kind": "automatic" },
            ])),
            document(LOOSE, "Brief.pdf", "documents", false, b"letter", json!([])),
            document(SCAN, "Scan.pdf", "documents", true, b"scan", json!([])),
            document(PHOTO, "IMG_1.heic", "photos", false, b"photo", json!([
                { "folder_id": "f-2025", "filename": "IMG_1.heic", "kind": "manual" },
            ])),
        ],
    });
    Mock::given(method("GET"))
        .and(path("/api/snapshot"))
        .respond_with(ResponseTemplate::new(200).set_body_json(snapshot))
        .mount(&server)
        .await;
    for (id, bytes) in [
        (INVOICE, &b"invoice"[..]),
        (LOOSE, b"letter"),
        (SCAN, b"scan"),
        (PHOTO, b"photo"),
    ] {
        // At most once each, however often a test syncs.
        Mock::given(path(format!("/api/documents/{id}/download")))
            .respond_with(ResponseTemplate::new(200).set_body_bytes(bytes))
            .expect(0..=1)
            .mount(&server)
            .await;
    }
    server
}

#[tokio::test]
async fn the_server_state_lands_on_disk_once_with_hard_links_and_ids() {
    let server = server().await;
    let client = Client::new(server_url(&server.uri()).unwrap()).with_token("tok");
    let root = tempfile::tempdir().unwrap();
    let data = tempfile::tempdir().unwrap();
    let mut store = Store::open(&data.path().join("documents.sqlite")).unwrap();
    let mut seen = Vec::new();

    let outcome = first_sync(
        &client,
        root.path(),
        "documents",
        "Eingang",
        &mut store,
        &mut |progress| seen.push(progress),
    )
    .await
    .unwrap();

    let invoice = root.path().join("Haus/Handwerker/Rechnung Müller.pdf");
    let filed_also = root.path().join("Steuer/Rechnung Müller (2).pdf");
    assert_eq!(fs::read(&invoice).unwrap(), b"invoice");
    assert_eq!(
        paperlark_platform::identity(&invoice).unwrap(),
        paperlark_platform::identity(&filed_also).unwrap(),
        "one file under two names"
    );
    assert_eq!(
        paperlark_platform::document_id(&filed_also)
            .unwrap()
            .as_deref(),
        Some(INVOICE)
    );
    assert_eq!(fs::read(root.path().join("Brief.pdf")).unwrap(), b"letter");
    assert_eq!(
        fs::read(root.path().join("Eingang/Scan.pdf")).unwrap(),
        b"scan"
    );
    assert!(
        !root.path().join("2025").exists(),
        "photos stay out of the documents folder"
    );
    assert!(!root.path().join(".paperlark-downloads").exists());

    assert_eq!((outcome.documents, outcome.names), (3, 4));
    assert_eq!(store.counts().unwrap(), (3, 4));
    assert_eq!(store.meta("change").unwrap().as_deref(), Some("42"));
    assert_eq!(
        store.names_of(INVOICE).unwrap()[0].folder.as_deref(),
        Some("f-handwerker")
    );
    assert_eq!(seen.first(), Some(&Progress { done: 0, total: 3 }));
    assert_eq!(seen.last(), Some(&Progress { done: 3, total: 3 }));

    // Again, e.g. after an interruption: nothing is downloaded twice (each download expects 1).
    let again = first_sync(
        &client,
        root.path(),
        "documents",
        "Eingang",
        &mut store,
        &mut |_| {},
    )
    .await
    .unwrap();
    assert_eq!(again.names, 4);
}

#[tokio::test]
async fn a_file_paperlark_doesnt_know_is_left_alone() {
    let server = server().await;
    let client = Client::new(server_url(&server.uri()).unwrap()).with_token("tok");
    let root = tempfile::tempdir().unwrap();
    let data = tempfile::tempdir().unwrap();
    let mut store = Store::open(&data.path().join("documents.sqlite")).unwrap();
    fs::write(root.path().join("Brief.pdf"), b"mine").unwrap();

    let outcome = first_sync(
        &client,
        root.path(),
        "documents",
        "Eingang",
        &mut store,
        &mut |_| {},
    )
    .await
    .unwrap();

    assert_eq!(fs::read(root.path().join("Brief.pdf")).unwrap(), b"mine");
    assert_eq!(outcome.skipped, vec!["Brief.pdf".to_owned()]);
}

#[tokio::test]
async fn photos_get_their_folders_and_an_inbox_folder_too() {
    let server = server().await;
    let client = Client::new(server_url(&server.uri()).unwrap()).with_token("tok");
    let root = tempfile::tempdir().unwrap();
    let data = tempfile::tempdir().unwrap();
    let mut store = Store::open(&data.path().join("photos.sqlite")).unwrap();

    let outcome = first_sync(
        &client,
        root.path(),
        "photos",
        "Eingang",
        &mut store,
        &mut |_| {},
    )
    .await
    .unwrap();

    let photo = root.path().join("2025/IMG_1.heic");
    assert_eq!(fs::read(&photo).unwrap(), b"photo");
    // Dated as taken: 2015-04-10, noon UTC.
    let modified = fs::metadata(&photo).unwrap().modified().unwrap();
    assert_eq!(
        modified
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_secs(),
        1_428_667_200
    );
    assert!(root.path().join("Eingang").is_dir());
    assert!(
        !root.path().join("Haus").exists(),
        "documents stay out of the photos folder"
    );
    assert_eq!(outcome.documents, 1);
}
