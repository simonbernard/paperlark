//! Deletions sent to the server.

use std::fs;
use std::path::Path;

use paperlark_sync::deletes::{everything_gone, send_deletions};
use paperlark_sync::first_sync::sha256_of;
use paperlark_sync::local::{LocalChange, Side, observe, scan};
use paperlark_sync::state::{Name, Store};
use paperlark_sync::{Client, server_url};
use serde_json::{Value, json};
use wiremock::matchers::{method, path};
use wiremock::{Mock, MockServer, ResponseTemplate};

const A: &str = "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21";
const B: &str = "1c8e3d2f-6a5b-4d4c-8b9f-8e7d6c5b4a32";
const HAUS: &str = "a0000000-0000-4000-8000-000000000001";

/// Haus/a.pdf (A) and b.pdf (B), both at revision 1.
struct Synced {
    root: tempfile::TempDir,
    _data: tempfile::TempDir,
    store: Store,
    client: Client,
    server: MockServer,
}

fn remember(root: &Path, store: &mut Store, path: &str, document: &str, folder: Option<&str>) {
    let file = root.join(path);
    fs::write(&file, format!("content of {document}")).unwrap();
    paperlark_platform::set_document_id(&file, document).unwrap();
    let modified = fs::metadata(&file)
        .unwrap()
        .modified()
        .unwrap()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos() as i64;
    store
        .replace_names(
            document,
            &[Name {
                path: path.into(),
                document: document.into(),
                folder: folder.map(Into::into),
                identity: paperlark_platform::identity(&file).unwrap(),
                size: fs::metadata(&file).unwrap().len() as i64,
                modified,
                sha256: sha256_of(&file).unwrap(),
                revision: 1,
            }],
        )
        .unwrap();
}

/// The server's row of a document at this revision.
fn row(id: &str, revision: i64) -> Value {
    json!({
        "id": id, "filename": "x.pdf", "library": "documents", "revision": revision,
        "inbox": false, "taken_on": null, "sha256": "ab", "size_bytes": 1, "deleted": false,
        "folder_id": null,
    })
}

async fn synced(revision_of_a: i64) -> Synced {
    let server = MockServer::start().await;
    let client = Client::new(server_url(&server.uri()).unwrap()).with_token("tok");
    let root = tempfile::tempdir().unwrap();
    let data = tempfile::tempdir().unwrap();
    let mut store = Store::open(&data.path().join("documents.sqlite")).unwrap();
    fs::create_dir(root.path().join("Haus")).unwrap();
    let identity = paperlark_platform::identity(&root.path().join("Haus")).unwrap();
    store.put_folder(HAUS, "Haus", &identity).unwrap();
    remember(root.path(), &mut store, "Haus/a.pdf", A, Some(HAUS));
    remember(root.path(), &mut store, "b.pdf", B, None);
    Mock::given(method("POST"))
        .and(path("/api/sync/details"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({
            "documents": [row(A, revision_of_a), row(B, 1)], "folders": [],
        })))
        .mount(&server)
        .await;
    Mock::given(method("DELETE"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({})))
        .mount(&server)
        .await;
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

    async fn deletes(&self) -> Vec<String> {
        self.server
            .received_requests()
            .await
            .unwrap()
            .into_iter()
            .filter(|request| request.method.as_str() == "DELETE")
            .map(|request| request.url.path().to_owned())
            .collect()
    }
}

#[tokio::test]
async fn a_deleted_document_goes_to_the_trash() {
    let mut synced = synced(1).await;
    fs::remove_file(synced.root().join("b.pdf")).unwrap();
    let changes = synced.changes();

    let deleted = send_deletions(&synced.client, "documents", &changes, &mut synced.store)
        .await
        .unwrap();

    assert_eq!(deleted.documents, 1);
    assert_eq!(synced.deletes().await, vec![format!("/api/documents/{B}")]);
    assert_eq!(synced.store.names_of(B).unwrap(), vec![]);
    assert_eq!(synced.changes(), vec![]);
}

#[tokio::test]
async fn a_document_the_server_changed_meanwhile_is_not_deleted_but_comes_back() {
    let mut synced = synced(2).await;
    fs::remove_file(synced.root().join("Haus/a.pdf")).unwrap();
    let changes = synced.changes();

    let deleted = send_deletions(&synced.client, "documents", &changes, &mut synced.store)
        .await
        .unwrap();

    assert_eq!((deleted.documents, deleted.restored), (0, 1));
    assert_eq!(synced.deletes().await, Vec::<String>::new());
    // Forgotten by the base and tried again: the next round downloads the server's version.
    assert_eq!(synced.store.names_of(A).unwrap(), vec![]);
    assert_eq!(
        synced.store.list("retry_documents").unwrap(),
        vec![A.to_owned()]
    );
}

#[tokio::test]
async fn a_deleted_directory_deletes_its_folder_and_takes_its_documents_along() {
    let mut synced = synced(1).await;
    fs::remove_dir_all(synced.root().join("Haus")).unwrap();
    let changes = synced.changes();

    let deleted = send_deletions(&synced.client, "documents", &changes, &mut synced.store)
        .await
        .unwrap();

    assert_eq!((deleted.documents, deleted.folders), (0, 1));
    assert_eq!(synced.deletes().await, vec![format!("/api/folders/{HAUS}")]);
    assert_eq!(synced.store.folders().unwrap().len(), 0);
    assert_eq!(synced.store.names_of(A).unwrap(), vec![]);
    assert_eq!(synced.changes(), vec![]);
}

#[tokio::test]
async fn a_folder_waits_while_a_document_moved_out_of_it_has_not_left_it_on_the_server() {
    let mut synced = synced(1).await;
    let root = synced.root().to_path_buf();
    fs::rename(root.join("Haus/a.pdf"), root.join("a.pdf")).unwrap();
    fs::remove_dir_all(root.join("Haus")).unwrap();
    let changes = synced.changes();

    let deleted = send_deletions(&synced.client, "documents", &changes, &mut synced.store)
        .await
        .unwrap();

    assert_eq!(deleted.folders, 0);
    assert_eq!(synced.deletes().await, Vec::<String>::new());
}

#[tokio::test]
async fn everything_gone_is_asked_about_one_of_several_is_not() {
    let synced = synced(1).await;
    let root = synced.root().to_path_buf();
    fs::remove_file(root.join("b.pdf")).unwrap();
    assert!(!everything_gone("documents", &synced.changes(), &synced.store).unwrap());
    fs::remove_dir_all(root.join("Haus")).unwrap();
    assert!(everything_gone("documents", &synced.changes(), &synced.store).unwrap());
}
