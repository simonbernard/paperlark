//! Later changes of the server, applied to a folder the first sync filled.

use std::fs;
use std::path::Path;

use paperlark_sync::first_sync::{first_sync, sha256_of};
use std::collections::HashSet;

use paperlark_sync::pull::{Held, apply_remote, pull, read_remote};
use paperlark_sync::state::{Happened, Store};
use paperlark_sync::{Client, server_url};
use serde_json::{Value, json};
use wiremock::matchers::{method, path, query_param};
use wiremock::{Mock, MockServer, ResponseTemplate};

const INVOICE: &str = "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21";
const LETTER: &str = "1c8e3d2f-6a5b-4d4c-8b9f-8e7d6c5b4a32";
const SCAN: &str = "2d7f4e3a-7b6c-4e5d-9c0a-9f8e7d6c5b43";
const NEW: &str = "4f5b6a5c-9d8e-4a7f-9e2c-1b0a9f8e7d65";

fn sha(bytes: &[u8]) -> String {
    let dir = tempfile::tempdir().unwrap();
    fs::write(dir.path().join("x"), bytes).unwrap();
    sha256_of(&dir.path().join("x")).unwrap()
}

fn document(
    id: &str,
    filename: &str,
    inbox: bool,
    bytes: &[u8],
    revision: i64,
    folder: Option<&str>,
) -> Value {
    json!({
        "id": id, "filename": filename, "library": "documents", "revision": revision, "inbox": inbox,
        "taken_on": null, "sha256": sha(bytes), "size_bytes": bytes.len(), "deleted": false,
        "folder_id": folder,
    })
}

fn folder(id: &str, path: &str) -> Value {
    json!({ "id": id, "library": "documents", "parent_id": null, "name": path, "path": path })
}

fn invoice_in(folder: Option<&str>, filename: &str, bytes: &[u8], revision: i64) -> Value {
    document(INVOICE, filename, false, bytes, revision, folder)
}

/// A server that answers the snapshot (change 10) and the first downloads.
async fn server() -> MockServer {
    let server = MockServer::start().await;
    let snapshot = json!({
        "change": 10,
        "folders": [folder("f-haus", "Haus"), folder("f-steuer", "Steuer")],
        "documents": [
            invoice_in(Some("f-haus"), "Rechnung.pdf", b"v1", 1),
            document(LETTER, "Brief.pdf", false, b"letter", 1, None),
            document(SCAN, "Scan.pdf", true, b"scan", 1, None),
        ],
    });
    Mock::given(method("GET"))
        .and(path("/api/snapshot"))
        .respond_with(ResponseTemplate::new(200).set_body_json(snapshot))
        .mount(&server)
        .await;
    serve(&server, INVOICE, b"v1").await;
    serve(&server, LETTER, b"letter").await;
    serve(&server, SCAN, b"scan").await;
    server
}

async fn serve(server: &MockServer, id: &str, bytes: &[u8]) {
    Mock::given(path(format!("/api/documents/{id}/download")))
        .respond_with(ResponseTemplate::new(200).set_body_bytes(bytes.to_vec()))
        .up_to_n_times(1)
        .mount(server)
        .await;
}

/// One page of changes after change 10, naming these documents and folders, and their details.
async fn changes(server: &MockServer, documents: &[&str], folders: &[&str], details: Value) {
    let mut items = Vec::new();
    for (index, id) in documents.iter().enumerate() {
        items.push(json!({ "id": 11 + index, "kind": "x", "document_id": id, "folder_id": null }));
    }
    for (index, id) in folders.iter().enumerate() {
        items.push(json!({ "id": 100 + index, "kind": "x", "document_id": null, "folder_id": id }));
    }
    Mock::given(path("/api/changes"))
        .and(query_param("since", "10"))
        .respond_with(
            ResponseTemplate::new(200).set_body_json(json!({ "changes": items, "next": 50 })),
        )
        .mount(server)
        .await;
    Mock::given(path("/api/changes"))
        .and(query_param("since", "50"))
        .respond_with(
            ResponseTemplate::new(200).set_body_json(json!({ "changes": [], "next": 50 })),
        )
        .mount(server)
        .await;
    Mock::given(method("POST"))
        .and(path("/api/sync/details"))
        .respond_with(ResponseTemplate::new(200).set_body_json(details))
        .mount(server)
        .await;
}

struct Synced {
    client: Client,
    root: tempfile::TempDir,
    _data: tempfile::TempDir,
    store: Store,
}

async fn synced(server: &MockServer) -> Synced {
    let client = Client::new(server_url(&server.uri()).unwrap()).with_token("tok");
    let root = tempfile::tempdir().unwrap();
    let data = tempfile::tempdir().unwrap();
    let mut store = Store::open(&data.path().join("documents.sqlite")).unwrap();
    first_sync(
        &client,
        root.path(),
        "documents",
        "Eingang",
        &mut store,
        &mut |_| {},
    )
    .await
    .unwrap();
    Synced {
        client,
        root,
        _data: data,
        store,
    }
}

fn id_of(path: &Path) -> String {
    paperlark_platform::identity(path).unwrap()
}

#[tokio::test]
async fn renamed_sorted_deleted_and_new_documents_and_a_renamed_folder() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    let invoice_before = id_of(&root.join("Haus/Rechnung.pdf"));
    let scan_before = id_of(&root.join("Eingang/Scan.pdf"));
    changes(&server, &[INVOICE, LETTER, SCAN, NEW], &["f-steuer"], json!({
        "documents": [
            // Renamed.
            invoice_in(Some("f-haus"), "Rechnung Müller.pdf", b"v1", 1),
            // Deleted.
            json!({ "id": LETTER, "filename": "Brief.pdf", "library": "documents", "revision": 1,
                    "inbox": false, "taken_on": null, "sha256": sha(b"letter"), "size_bytes": 6,
                    "deleted": true, "folder_id": null }),
            // Sorted from the inbox into the folder, which was renamed to Steuern.
            document(SCAN, "2026-12-30 Steuerbescheid.pdf", false, b"scan", 1, Some("f-steuer")),
            // New.
            document(NEW, "Neu.pdf", false, b"new", 1, None),
        ],
        "folders": [folder("f-steuer", "Steuern")],
    })).await;
    serve(&server, NEW, b"new").await;

    let pulled = pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();

    let renamed = root.join("Haus/Rechnung Müller.pdf");
    assert_eq!(
        id_of(&renamed),
        invoice_before,
        "renamed in place, not downloaded again"
    );
    assert!(!root.join("Haus/Rechnung.pdf").exists());
    assert!(!root.join("Steuer").exists());
    assert!(!root.join("Brief.pdf").exists());
    let filed = root.join("Steuern/2026-12-30 Steuerbescheid.pdf");
    assert_eq!(id_of(&filed), scan_before, "moved, not downloaded again");
    assert!(!root.join("Eingang/Scan.pdf").exists());
    assert_eq!(fs::read(root.join("Neu.pdf")).unwrap(), b"new");
    assert_eq!(pulled.documents, 4);
    assert_eq!(synced.store.names_of(LETTER).unwrap(), vec![]);
    assert_eq!(
        synced.store.names_of(SCAN).unwrap()[0].path,
        "Steuern/2026-12-30 Steuerbescheid.pdf"
    );
    assert_eq!(synced.store.meta("change").unwrap().as_deref(), Some("50"));
    let mut happened: Vec<(Happened, String)> = synced
        .store
        .activity()
        .unwrap()
        .into_iter()
        .map(|entry| (entry.kind, entry.path))
        .collect();
    happened.sort_by(|a, b| a.1.cmp(&b.1));
    assert_eq!(
        happened,
        vec![
            (Happened::Removed, "Brief.pdf".to_owned()),
            (Happened::Placed, "Haus/Rechnung Müller.pdf".to_owned()),
            (Happened::Downloaded, "Neu.pdf".to_owned()),
            (
                Happened::Placed,
                "Steuern/2026-12-30 Steuerbescheid.pdf".to_owned()
            ),
        ]
    );

    // Nothing new: a round changes nothing.
    let again = pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();
    assert_eq!(again.documents, 0);
}

#[tokio::test]
async fn a_new_version_replaces_the_file() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    changes(
        &server,
        &[INVOICE],
        &[],
        json!({
            "documents": [invoice_in(Some("f-haus"), "Rechnung.pdf", b"v2", 2)],
            "folders": [],
        }),
    )
    .await;
    serve(&server, INVOICE, b"v2").await;

    pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();

    assert_eq!(fs::read(root.join("Haus/Rechnung.pdf")).unwrap(), b"v2");
    assert_eq!(synced.store.names_of(INVOICE).unwrap()[0].revision, 2);
}

#[tokio::test]
async fn a_deleted_folder_goes_but_a_file_paperlark_doesnt_know_stays() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    fs::write(root.join("Haus/.DS_Store"), b"").unwrap();
    fs::write(root.join("Steuer/Notiz.txt"), b"mine").unwrap();
    changes(
        &server,
        &[INVOICE],
        &["f-haus", "f-steuer"],
        json!({
            // Both folders deleted; the invoice now lies in the root.
            "documents": [invoice_in(None, "Rechnung.pdf", b"v1", 1)],
            "folders": [],
        }),
    )
    .await;

    pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();

    assert_eq!(fs::read(root.join("Rechnung.pdf")).unwrap(), b"v1");
    assert!(
        !root.join("Haus").exists(),
        "empty but for an ignored file: removed"
    );
    assert_eq!(fs::read(root.join("Steuer/Notiz.txt")).unwrap(), b"mine");
    assert!(synced.store.folders().unwrap().is_empty());
}

#[tokio::test]
async fn only_the_letter_case_changes() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    let before = id_of(&root.join("Brief.pdf"));
    changes(
        &server,
        &[LETTER],
        &[],
        json!({
            "documents": [document(LETTER, "BRIEF.pdf", false, b"letter", 1, None)],
            "folders": [],
        }),
    )
    .await;

    pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();

    let names: Vec<String> = fs::read_dir(root)
        .unwrap()
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .filter(|name| name.ends_with(".pdf"))
        .collect();
    assert_eq!(names, vec!["BRIEF.pdf".to_owned()]);
    assert_eq!(id_of(&root.join("BRIEF.pdf")), before);
}

#[tokio::test]
async fn a_new_version_under_a_name_in_other_letter_case() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    changes(
        &server,
        &[LETTER],
        &[],
        json!({
            "documents": [document(LETTER, "BRIEF.pdf", false, b"letter v2", 2, None)],
            "folders": [],
        }),
    )
    .await;
    serve(&server, LETTER, b"letter v2").await;

    pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();

    let names: Vec<String> = fs::read_dir(root)
        .unwrap()
        .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
        .filter(|name| name.ends_with(".pdf"))
        .collect();
    assert_eq!(names, vec!["BRIEF.pdf".to_owned()]);
    assert_eq!(fs::read(root.join("BRIEF.pdf")).unwrap(), b"letter v2");
}

#[tokio::test]
async fn a_failing_document_does_not_hold_up_the_others_and_is_tried_again() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    changes(
        &server,
        &[LETTER, NEW],
        &[],
        json!({
            "documents": [
                document(LETTER, "Brief neu.pdf", false, b"letter", 1, None),
                document(NEW, "Neu.pdf", false, b"new", 1, None),
            ],
            "folders": [],
        }),
    )
    .await;
    // The first download of the new document arrives damaged, the next one whole.
    Mock::given(path(format!("/api/documents/{NEW}/download")))
        .respond_with(ResponseTemplate::new(200).set_body_bytes(b"broken".to_vec()))
        .up_to_n_times(1)
        .mount(&server)
        .await;
    serve(&server, NEW, b"new").await;

    let first = pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();

    assert!(
        root.join("Brief neu.pdf").exists(),
        "the other change went through"
    );
    assert!(!root.join("Neu.pdf").exists());
    assert_eq!(
        first.failed,
        vec![("Neu.pdf".to_owned(), "download_damaged".to_owned())]
    );
    assert_eq!(
        synced.store.meta("change").unwrap().as_deref(),
        Some("50"),
        "the feed moved on"
    );

    let second = pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();

    assert_eq!(fs::read(root.join("Neu.pdf")).unwrap(), b"new");
    assert!(second.failed.is_empty());
}

#[tokio::test]
async fn a_file_in_the_way_is_skipped_until_it_is_gone() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    fs::write(root.join("Neu.pdf"), b"mine").unwrap();
    changes(
        &server,
        &[NEW],
        &[],
        json!({
            "documents": [document(NEW, "Neu.pdf", false, b"new", 1, None)],
            "folders": [],
        }),
    )
    .await;
    // Downloaded once, after the file is gone; blocked rounds download nothing.
    serve(&server, NEW, b"new").await;

    let first = pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();
    assert_eq!(first.skipped, vec!["Neu.pdf".to_owned()]);
    assert_eq!(fs::read(root.join("Neu.pdf")).unwrap(), b"mine");
    // Still in the way: still reported.
    let again = pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();
    assert_eq!(again.skipped, vec!["Neu.pdf".to_owned()]);

    fs::remove_file(root.join("Neu.pdf")).unwrap();
    let last = pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();
    assert!(last.skipped.is_empty());
    assert_eq!(fs::read(root.join("Neu.pdf")).unwrap(), b"new");
}

#[tokio::test]
async fn a_folder_whose_new_name_is_taken_stays_until_the_name_is_free() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    fs::create_dir(root.join("Archiv")).unwrap();
    fs::write(root.join("Archiv/Notiz.txt"), b"mine").unwrap();
    changes(
        &server,
        &[],
        &["f-steuer"],
        json!({
            "documents": [],
            "folders": [folder("f-steuer", "Archiv")],
        }),
    )
    .await;

    let first = pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();
    assert_eq!(first.skipped, vec!["Archiv".to_owned()]);
    assert!(root.join("Steuer").is_dir());
    assert_eq!(synced.store.folders().unwrap()["f-steuer"], "Steuer");

    fs::remove_dir_all(root.join("Archiv")).unwrap();
    pull(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
    )
    .await
    .unwrap();
    assert!(root.join("Archiv").is_dir() && !root.join("Archiv/Notiz.txt").exists());
    assert!(!root.join("Steuer").exists());
}

#[tokio::test]
async fn the_inbox_folder_keeps_its_name_when_the_language_changes() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    changes(
        &server,
        &[NEW],
        &[],
        json!({
            "documents": [document(NEW, "Neu.pdf", true, b"new", 1, None)],
            "folders": [],
        }),
    )
    .await;
    serve(&server, NEW, b"new").await;

    pull(
        &synced.client,
        root,
        "documents",
        "Inbox",
        &mut synced.store,
    )
    .await
    .unwrap();

    assert!(root.join("Eingang/Neu.pdf").exists());
    assert!(!root.join("Inbox").exists());
}

#[tokio::test]
async fn what_the_user_changed_is_left_alone_and_tried_again_later() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    // The user edited the invoice and renamed the folder Steuer; the server has a new version
    // of it and renamed the folder too.
    fs::write(root.join("Haus/Rechnung.pdf"), b"local edit").unwrap();
    changes(
        &server,
        &[INVOICE],
        &["f-steuer"],
        json!({
            "documents": [invoice_in(Some("f-haus"), "Rechnung.pdf", b"v2", 2)],
            "folders": [folder("f-steuer", "Steuern")],
        }),
    )
    .await;
    serve(&server, INVOICE, b"v2").await;

    let documents: HashSet<String> = [INVOICE.to_owned()].into();
    let folders: HashSet<String> = ["f-steuer".to_owned()].into();
    let held = Held {
        documents: Some(&documents),
        folders: Some(&folders),
        new_documents: false,
    };
    let remote = read_remote(&synced.client, &mut synced.store)
        .await
        .unwrap();
    assert!(!remote.is_empty());
    let pulled = apply_remote(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
        remote,
        &held,
    )
    .await
    .unwrap();

    assert_eq!(pulled.documents, 0);
    assert_eq!(
        fs::read(root.join("Haus/Rechnung.pdf")).unwrap(),
        b"local edit"
    );
    assert!(root.join("Steuer").is_dir() && !root.join("Steuern").exists());
    // Both come again next round, once they are no longer held.
    let again = read_remote(&synced.client, &mut synced.store)
        .await
        .unwrap();
    assert!(!again.is_empty());
}

#[tokio::test]
async fn new_documents_wait_while_an_upload_could_not_be_asked_about() {
    let server = server().await;
    let mut synced = synced(&server).await;
    let root = synced.root.path();
    // A new document, maybe what became of a file the user uploaded from here.
    changes(
        &server,
        &[NEW],
        &[],
        json!({
            "documents": [document(NEW, "Neu.pdf", false, b"new", 1, None)],
            "folders": [],
        }),
    )
    .await;
    serve(&server, NEW, b"new").await;

    let remote = read_remote(&synced.client, &mut synced.store)
        .await
        .unwrap();
    let held = Held {
        new_documents: true,
        ..Held::default()
    };
    apply_remote(
        &synced.client,
        root,
        "documents",
        "Eingang",
        &mut synced.store,
        remote,
        &held,
    )
    .await
    .unwrap();

    assert!(!root.join("Neu.pdf").exists());
    let again = read_remote(&synced.client, &mut synced.store)
        .await
        .unwrap();
    assert!(!again.is_empty(), "tried again next round");
}
