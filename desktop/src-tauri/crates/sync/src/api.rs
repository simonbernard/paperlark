//! Requests against the Paperlark API on behalf of a device session (README, section Tenants).

use std::time::Duration;

use reqwest::{Method, RequestBuilder, Response, StatusCode};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use url::Url;

/// The server refuses changing requests without it (protection against cross-site requests).
const CSRF_HEADER: (&str, &str) = ("X-Paperlark-Request", "1");
const TIMEOUT: Duration = Duration::from_secs(20);

#[derive(Debug, thiserror::Error)]
pub enum Error {
    /// An error the API named, e.g. `invalid_credentials` (backend/paperlark/api/errors.py).
    #[error("{status}: {detail}")]
    Api {
        status: u16,
        code: String,
        detail: String,
        params: Value,
    },
    #[error("server unreachable: {0}")]
    Unreachable(String),
    /// Something answered, but not the Paperlark API, e.g. a different web server.
    #[error("not a Paperlark server ({0})")]
    NotPaperlark(String),
    /// Writing on this computer failed, e.g. a full disk.
    #[error("local file error: {0}")]
    Local(String),
}

impl Error {
    /// The stable name the interface shows its own text for.
    pub fn code(&self) -> &str {
        match self {
            Error::Api { code, .. } => code,
            Error::Unreachable(_) => "network",
            Error::NotPaperlark(_) => "not_paperlark",
            Error::Local(_) => "local_file_failed",
        }
    }

    /// Whether the session is no longer valid, e.g. revoked on the Account page.
    pub fn is_unauthorized(&self) -> bool {
        matches!(self, Error::Api { status: 401, .. })
    }
}

pub type Result<T> = std::result::Result<T, Error>;

/// Whether `id` looks like a document's UUID, and so is safe in a URL path.
pub fn is_document_id(id: &str) -> bool {
    id.len() == 36 && id.chars().all(|c| c.is_ascii_hexdigit() || c == '-')
}

/// Only an ID, never a path: it becomes part of the URL.
fn checked_id(id: &str) -> Result<&str> {
    if is_document_id(id) {
        Ok(id)
    } else {
        Err(Error::Api {
            status: 404,
            code: "document_not_found".into(),
            detail: "Not a document ID".into(),
            params: json!({}),
        })
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct User {
    pub email: String,
    pub tenant_id: String,
}

/// A new device session; `token` is sent as `Authorization: Bearer` from then on.
#[derive(Debug, Clone, Deserialize)]
pub struct Login {
    pub email: String,
    pub tenant_id: String,
    pub token: String,
}

#[derive(Debug, Deserialize)]
struct Session {
    id: String,
    current: bool,
}

#[derive(Debug, Deserialize)]
struct ErrorBody {
    code: String,
    #[serde(default)]
    detail: Value,
    #[serde(default)]
    params: Value,
}

#[derive(Debug, Clone)]
pub struct Client {
    http: reqwest::Client,
    base: Url,
    token: Option<String>,
}

impl Client {
    /// A client for the server at `base`, as returned by [`crate::server_url`].
    pub fn new(base: Url) -> Self {
        let http = reqwest::Client::builder()
            .timeout(TIMEOUT)
            .user_agent(concat!("Paperlark-Desktop/", env!("CARGO_PKG_VERSION")))
            .build()
            .expect("the HTTP client's settings are valid");
        Self {
            http,
            base,
            token: None,
        }
    }

    pub fn with_token(mut self, token: impl Into<String>) -> Self {
        self.token = Some(token.into());
        self
    }

    /// Signs in as a device; `label` names this computer in the list of sessions.
    pub async fn login(&self, email: &str, password: &str, label: &str) -> Result<Login> {
        let body =
            json!({ "email": email, "password": password, "kind": "device", "label": label });
        self.send(self.request(Method::POST, "api/auth/login").json(&body))
            .await
    }

    pub async fn me(&self) -> Result<User> {
        self.send(self.request(Method::GET, "api/auth/me")).await
    }

    /// The library's language, which the interface speaks too.
    pub async fn language(&self) -> Result<String> {
        #[derive(Deserialize)]
        struct Settings {
            language: String,
        }
        #[derive(Deserialize)]
        struct Body {
            settings: Settings,
        }
        let body: Body = self.send(self.request(Method::GET, "api/settings")).await?;
        Ok(body.settings.language)
    }

    /// Ends this device's session; other devices and browsers stay signed in.
    pub async fn sign_out(&self) -> Result<()> {
        let sessions: Vec<Session> = self
            .send(self.request(Method::GET, "api/auth/sessions"))
            .await?;
        if let Some(current) = sessions.into_iter().find(|session| session.current) {
            let path = format!("api/auth/sessions/{}", current.id);
            let _: Value = self.send(self.request(Method::DELETE, &path)).await?;
        }
        Ok(())
    }

    /// `POST /api/search` with `body` as the web interface sends it; the answer as is.
    pub async fn search(&self, body: &Value) -> Result<Value> {
        self.send(self.request(Method::POST, "api/search").json(body))
            .await
    }

    /// A document's details as `GET /api/documents/{id}` returns them.
    pub async fn document(&self, document_id: &str) -> Result<Value> {
        let path = format!("api/documents/{}", checked_id(document_id)?);
        self.send(self.request(Method::GET, &path)).await
    }

    /// A document's preview image or text, with its content type.
    pub async fn preview(&self, document_id: &str) -> Result<(Vec<u8>, String)> {
        let path = format!("api/documents/{}/preview", checked_id(document_id)?);
        let response = self.response(self.request(Method::GET, &path)).await?;
        let content_type = response
            .headers()
            .get(reqwest::header::CONTENT_TYPE)
            .and_then(|value| value.to_str().ok())
            .unwrap_or("application/octet-stream")
            .to_owned();
        let bytes = response
            .bytes()
            .await
            .map_err(|error| Error::Unreachable(error.to_string()))?;
        Ok((bytes.to_vec(), content_type))
    }

    fn request(&self, method: Method, path: &str) -> RequestBuilder {
        let url = self.base.join(path).expect("API paths are relative");
        let request = self
            .http
            .request(method, url)
            .header(CSRF_HEADER.0, CSRF_HEADER.1);
        match &self.token {
            Some(token) => request.bearer_auth(token),
            None => request,
        }
    }

    /// The response if it succeeded, else the error it names.
    async fn response(&self, request: RequestBuilder) -> Result<Response> {
        let response = request
            .send()
            .await
            .map_err(|error| Error::Unreachable(error.to_string()))?;
        if !response.status().is_success() {
            return Err(failure(response).await);
        }
        Ok(response)
    }

    async fn send<T: DeserializeOwned>(&self, request: RequestBuilder) -> Result<T> {
        let response = self.response(request).await?;
        let status = response.status();
        response
            .json()
            .await
            .map_err(|error| Error::NotPaperlark(format!("{status}: {error}")))
    }
}

async fn failure(response: Response) -> Error {
    let status = response.status();
    match response.json::<ErrorBody>().await {
        Ok(body) => Error::Api {
            status: status.as_u16(),
            code: body.code,
            detail: match body.detail {
                Value::String(text) => text,
                other => other.to_string(),
            },
            params: body.params,
        },
        // A proxy in front of a stopped API answers 502 or 504 without a Paperlark body.
        Err(_)
            if matches!(
                status,
                StatusCode::BAD_GATEWAY
                    | StatusCode::SERVICE_UNAVAILABLE
                    | StatusCode::GATEWAY_TIMEOUT
            ) =>
        {
            Error::Unreachable(status.to_string())
        }
        Err(_) => Error::NotPaperlark(status.to_string()),
    }
}

/// The library as one consistent state (`GET /api/snapshot`); the change feed continues
/// from `change`.
#[derive(Debug, Clone, Deserialize)]
pub struct Snapshot {
    pub change: i64,
    pub folders: Vec<SnapshotFolder>,
    pub documents: Vec<SnapshotDocument>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct SnapshotFolder {
    pub id: String,
    pub library: String,
    /// Like "Haus/Handwerker"; date folders like "2025/2025-07".
    pub path: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct SnapshotDocument {
    pub id: String,
    pub filename: String,
    pub library: String,
    pub revision: i64,
    pub inbox: bool,
    /// Photos: the day they were taken, as YYYY-MM-DD.
    #[serde(default)]
    pub taken_on: Option<String>,
    pub sha256: String,
    pub size_bytes: i64,
    /// In the trash; only details name deleted documents, the snapshot leaves them out.
    #[serde(default)]
    pub deleted: bool,
    /// Its one place: a folder, or none for the root (or the inbox).
    #[serde(default)]
    pub folder_id: Option<String>,
}

impl Client {
    pub async fn snapshot(&self) -> Result<Snapshot> {
        self.send(self.request(Method::GET, "api/snapshot")).await
    }

    /// Writes a document's original bytes to `file` and returns their SHA-256.
    pub async fn download(&self, document_id: &str, file: &std::path::Path) -> Result<String> {
        use sha2::{Digest, Sha256};
        use std::io::Write;
        let path = format!("api/documents/{}/download", checked_id(document_id)?);
        let mut response = self.response(self.request(Method::GET, &path)).await?;
        let failed = |error: std::io::Error| Error::Local(error.to_string());
        let mut out = std::fs::File::create(file).map_err(failed)?;
        let mut hash = Sha256::new();
        while let Some(chunk) = response
            .chunk()
            .await
            .map_err(|error| Error::Unreachable(error.to_string()))?
        {
            hash.update(&chunk);
            out.write_all(&chunk).map_err(failed)?;
        }
        out.sync_all().map_err(failed)?;
        Ok(crate::hex(&hash.finalize()))
    }
}

/// One entry of the change feed: something about this document or folder changed.
#[derive(Debug, Clone, Deserialize)]
pub struct Change {
    pub id: i64,
    pub document_id: Option<String>,
    pub folder_id: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Changes {
    pub changes: Vec<Change>,
    /// Where the feed continues.
    pub next: i64,
}

/// The current rows of what a page of changes named; a folder not among them was deleted.
#[derive(Debug, Clone, Deserialize)]
pub struct Details {
    pub documents: Vec<SnapshotDocument>,
    pub folders: Vec<SnapshotFolder>,
}

impl Client {
    pub async fn changes(&self, since: i64, limit: usize) -> Result<Changes> {
        let path = format!("api/changes?since={since}&limit={limit}");
        self.send(self.request(Method::GET, &path)).await
    }

    pub async fn details(&self, documents: &[String], folders: &[String]) -> Result<Details> {
        let body = json!({ "document_ids": documents, "folder_ids": folders });
        self.send(self.request(Method::POST, "api/sync/details").json(&body))
            .await
    }
}

/// How long sending one file may take; the usual timeout would end large uploads.
const UPLOAD_TIMEOUT: Duration = Duration::from_secs(60 * 60);

/// Where a file goes: a new document of a library, in a folder (its path), the inbox, or the
/// root; or a new version of a document, whose name and folders stay.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UploadTarget {
    New {
        library: String,
        folder: Option<String>,
        inbox: bool,
    },
    Version {
        document: String,
        /// The revision the new version is based on; the server refuses it if the document
        /// changed since (409 `revision_conflict`).
        expected_revision: i64,
    },
}

/// An upload the server received, as `GET /api/uploads/{id}` describes it.
#[derive(Debug, Clone, Deserialize)]
pub struct UploadStatus {
    pub upload_id: String,
    /// received, processing, filed, or failed.
    pub state: String,
    /// The document it became, once the server registered it.
    #[serde(default)]
    pub document_id: Option<String>,
    #[serde(default)]
    pub steps: Vec<StepStatus>,
}

/// One step of processing an upload; a failed one names why.
#[derive(Debug, Clone, Deserialize)]
pub struct StepStatus {
    #[serde(default)]
    pub error_code: Option<String>,
}

impl Client {
    /// Creates a folder; `library` only for one without a parent.
    pub async fn create_folder(
        &self,
        name: &str,
        parent: Option<&str>,
        library: &str,
    ) -> Result<SnapshotFolder> {
        let body = match parent {
            Some(parent) => json!({ "name": name, "parent_id": parent }),
            None => json!({ "name": name, "library": library }),
        };
        self.send(self.request(Method::POST, "api/folders").json(&body))
            .await
    }

    /// Sends a new file, read as it goes; returns the upload and the SHA-256 of the bytes sent.
    /// `modified` is when the file last changed, in nanoseconds since 1970.
    pub async fn upload(
        &self,
        file: &std::path::Path,
        filename: &str,
        target: &UploadTarget,
        modified: i64,
    ) -> Result<(UploadStatus, String)> {
        use futures_util::TryStreamExt;
        use sha2::{Digest, Sha256};
        use std::sync::{Arc, Mutex};

        let opened = tokio::fs::File::open(file)
            .await
            .map_err(|error| Error::Local(error.to_string()))?;
        let size = opened
            .metadata()
            .await
            .map_err(|error| Error::Local(error.to_string()))?
            .len();
        let hash = Arc::new(Mutex::new(Sha256::new()));
        let hashing = Arc::clone(&hash);
        let stream = tokio_util::io::ReaderStream::new(opened).inspect_ok(move |chunk| {
            hashing.lock().expect("not poisoned").update(chunk);
        });

        let mut url = self
            .base
            .join("api/uploads")
            .expect("API paths are relative");
        {
            let mut query = url.query_pairs_mut();
            query.append_pair("filename", filename);
            match target {
                UploadTarget::New {
                    library,
                    folder,
                    inbox,
                } => {
                    query.append_pair("library", library);
                    if let Some(folder) = folder {
                        query.append_pair("folder", folder);
                    }
                    if *inbox {
                        query.append_pair("inbox", "true");
                    }
                }
                UploadTarget::Version {
                    document,
                    expected_revision,
                } => {
                    query.append_pair("document_id", checked_id(document)?);
                    query.append_pair("expected_revision", &expected_revision.to_string());
                }
            }
            query.append_pair("modified_at", &local_time(modified));
        }
        let mime = mime_guess::from_path(filename).first_or_octet_stream();
        let mut request = self
            .http
            .post(url)
            .header(CSRF_HEADER.0, CSRF_HEADER.1)
            .header(reqwest::header::CONTENT_TYPE, mime.essence_str())
            .header(reqwest::header::CONTENT_LENGTH, size)
            .timeout(UPLOAD_TIMEOUT)
            .body(reqwest::Body::wrap_stream(stream));
        if let Some(token) = &self.token {
            request = request.bearer_auth(token);
        }
        let status: UploadStatus = self.send(request).await?;
        let sha256 = crate::hex(&hash.lock().expect("not poisoned").clone().finalize());
        Ok((status, sha256))
    }

    pub async fn upload_status(&self, upload_id: &str) -> Result<UploadStatus> {
        let path = format!("api/uploads/{}", checked_id(upload_id)?);
        self.send(self.request(Method::GET, &path)).await
    }

    /// Hides a failed upload from the web interface's list of unfinished ones.
    pub async fn dismiss_upload(&self, upload_id: &str) -> Result<()> {
        let path = format!("api/uploads/{}/dismiss", checked_id(upload_id)?);
        self.response(self.request(Method::POST, &path)).await?;
        Ok(())
    }
}

/// A time in nanoseconds since 1970 as the local date and time, as the server takes it.
fn local_time(nanos: i64) -> String {
    let time = std::time::UNIX_EPOCH + Duration::from_nanos(nanos.max(0) as u64);
    chrono::DateTime::<chrono::Local>::from(time)
        .format("%Y-%m-%dT%H:%M:%S")
        .to_string()
}

/// A change of a document's place and name, sent as one `PATCH /api/documents/{id}`.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct DocumentChange {
    pub filename: Option<String>,
    /// Some(None): into the root.
    pub folder: Option<Option<String>>,
    /// Into the other library; with `folder` there, else its root.
    pub library: Option<String>,
    /// True: through the inbox again.
    pub inbox: Option<bool>,
}

impl Client {
    /// Moves and renames a document in one call; a name taken in its new place gets " (2)".
    pub async fn update_document(&self, document: &str, change: &DocumentChange) -> Result<()> {
        let path = format!("api/documents/{}", checked_id(document)?);
        let mut body = serde_json::Map::new();
        if let Some(filename) = &change.filename {
            body.insert("filename".into(), json!(filename));
        }
        if let Some(folder) = &change.folder {
            if let Some(folder) = folder {
                checked_id(folder)?;
            }
            body.insert("folder_id".into(), json!(folder));
        }
        if let Some(library) = &change.library {
            body.insert("library".into(), json!(library));
            // Without a folder, the root, not the date folder the web interface would choose.
            body.entry("folder_id").or_insert(Value::Null);
        }
        if let Some(inbox) = change.inbox {
            body.insert("inbox".into(), json!(inbox));
        }
        self.response(
            self.request(Method::PATCH, &path)
                .json(&Value::Object(body)),
        )
        .await?;
        Ok(())
    }

    /// Moves a document to the trash.
    pub async fn delete_document(&self, document: &str) -> Result<()> {
        let path = format!("api/documents/{}", checked_id(document)?);
        self.response(self.request(Method::DELETE, &path)).await?;
        Ok(())
    }

    /// Deletes a folder with its subfolders and the documents in them, which go to the trash.
    pub async fn delete_folder(&self, folder: &str) -> Result<()> {
        let path = format!("api/folders/{}?confirm=true", checked_id(folder)?);
        self.response(self.request(Method::DELETE, &path)).await?;
        Ok(())
    }

    /// Renames a folder and puts it into `parent`, none for the top level of its library.
    pub async fn move_folder(
        &self,
        folder: &str,
        name: &str,
        parent: Option<&str>,
    ) -> Result<SnapshotFolder> {
        let path = format!("api/folders/{}", checked_id(folder)?);
        self.send(
            self.request(Method::PATCH, &path)
                .json(&json!({ "name": name, "parent_id": parent })),
        )
        .await
    }
}
