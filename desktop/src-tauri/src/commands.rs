//! What the interface may ask of the core. The token never leaves Rust.

use std::path::PathBuf;

use paperlark_sync::{Client, Error, ServerUrlError, is_document_id, server_url};
use serde::Serialize;
use serde_json::{Value, json};
use tauri::{AppHandle, Manager};
use tauri_plugin_opener::OpenerExt;

use crate::account::{self, Account};
use crate::settings;

/// The signed-in account as the interface shows it.
#[derive(Debug, Serialize)]
pub struct AccountView {
    server: String,
    email: String,
    /// The library's language; the last one heard while the server cannot be reached.
    language: Option<String>,
    online: bool,
}

/// Shaped like the API's errors, so the interface can show its texts for `code`.
#[derive(Debug, Serialize)]
pub struct CommandError {
    code: String,
    detail: String,
    params: Value,
}

impl CommandError {
    pub(crate) fn new(code: &str, detail: impl ToString) -> Self {
        Self::with_params(code, detail, json!({}))
    }

    pub(crate) fn code(&self) -> &str {
        &self.code
    }

    pub(crate) fn detail(&self) -> &str {
        &self.detail
    }

    /// With values for the interface's text, e.g. `{ "count": 3 }`.
    pub(crate) fn with_params(code: &str, detail: impl ToString, params: Value) -> Self {
        Self {
            code: code.into(),
            detail: detail.to_string(),
            params,
        }
    }
}

impl From<Error> for CommandError {
    fn from(error: Error) -> Self {
        let params = match &error {
            Error::Api { params, .. } => params.clone(),
            _ => json!({}),
        };
        Self {
            params,
            ..Self::new(error.code(), &error)
        }
    }
}

impl From<ServerUrlError> for CommandError {
    fn from(error: ServerUrlError) -> Self {
        match error {
            ServerUrlError::Invalid => Self::new("invalid_server_url", error),
            ServerUrlError::Insecure => Self::new("insecure_server_url", error),
        }
    }
}

impl From<keyring::Error> for CommandError {
    fn from(error: keyring::Error) -> Self {
        Self::new("keychain_failed", error)
    }
}

impl From<std::io::Error> for CommandError {
    fn from(error: std::io::Error) -> Self {
        Self::new("storage_failed", error)
    }
}

pub(crate) type Result<T> = std::result::Result<T, CommandError>;

pub(crate) fn config_dir(app: &AppHandle) -> Result<PathBuf> {
    app.path()
        .app_config_dir()
        .map_err(|error| CommandError::new("storage_failed", error))
}

/// Names this computer in the list of signed-in devices, e.g. "Simons-MacBook-Pro".
fn device_label() -> String {
    let name = gethostname::gethostname().to_string_lossy().into_owned();
    let name = name.trim().trim_end_matches(".local");
    if name.is_empty() {
        "Paperlark Desktop".into()
    } else {
        name.chars().take(100).collect()
    }
}

fn forget(dir: &std::path::Path, account: &Account) -> Result<()> {
    account::forget_token(&account.server)?;
    account::remove(dir)?;
    Ok(())
}

/// The library's language from the server, remembered for the next start; the remembered
/// one if the server doesn't answer.
async fn current_language(dir: &std::path::Path, client: &Client) -> Option<String> {
    let mut saved = settings::load(dir);
    match client.language().await {
        Ok(language) => {
            if saved.language.as_deref() != Some(&language) {
                saved.language = Some(language.clone());
                let _ = settings::save(dir, &saved);
            }
            Some(language)
        }
        Err(_) => saved.language,
    }
}

/// The remembered language, at once and without the network, so the app starts in it.
#[tauri::command]
pub fn saved_language(app: AppHandle) -> Option<String> {
    config_dir(&app)
        .ok()
        .and_then(|dir| settings::load(&dir).language)
}

/// The signed-in account, checked with the server; none if signed out or revoked there.
#[tauri::command]
pub async fn account(app: AppHandle) -> Result<Option<AccountView>> {
    let dir = config_dir(&app)?;
    let Some(saved) = account::load(&dir) else {
        return Ok(None);
    };
    let Some(token) = account::token(&saved.server)? else {
        account::remove(&dir)?;
        return Ok(None);
    };
    let client = Client::new(server_url(&saved.server)?).with_token(token);
    match client.me().await {
        Ok(user) => Ok(Some(AccountView {
            server: saved.server,
            email: user.email,
            language: current_language(&dir, &client).await,
            online: true,
        })),
        Err(error) if error.is_unauthorized() => {
            forget(&dir, &saved)?;
            Ok(None)
        }
        Err(Error::Unreachable(_)) => Ok(Some(AccountView {
            server: saved.server,
            email: saved.email,
            language: settings::load(&dir).language,
            online: false,
        })),
        Err(error) => Err(error.into()),
    }
}

#[tauri::command]
pub async fn sign_in(
    app: AppHandle,
    server: String,
    email: String,
    password: String,
) -> Result<AccountView> {
    let dir = config_dir(&app)?;
    let base = server_url(&server)?;
    let login = Client::new(base.clone())
        .login(email.trim(), &password, &device_label())
        .await?;
    let client = Client::new(base.clone()).with_token(&login.token);
    let saved = Account {
        server: base.to_string(),
        email: login.email,
    };
    // Without a stored token the new session would be unusable; end it rather than leave it behind.
    if let Err(error) = account::store_token(&saved.server, &login.token) {
        let _ = client.sign_out().await;
        return Err(error.into());
    }
    if let Err(error) = account::save(&dir, &saved) {
        let _ = client.sign_out().await;
        let _ = account::forget_token(&saved.server);
        return Err(error.into());
    }
    // The chosen folders start syncing for this account right away.
    crate::sync::kick(&app);
    Ok(AccountView {
        language: current_language(&dir, &client).await,
        server: saved.server,
        email: saved.email,
        online: true,
    })
}

/// Ends this computer's session and forgets it; false if the server could not be told.
#[tauri::command]
pub async fn sign_out(app: AppHandle) -> Result<bool> {
    let dir = config_dir(&app)?;
    let Some(saved) = account::load(&dir) else {
        return Ok(true);
    };
    let revoked = match account::token(&saved.server)? {
        Some(token) => match Client::new(server_url(&saved.server)?)
            .with_token(token)
            .sign_out()
            .await
        {
            Ok(()) => true,
            Err(error) => error.is_unauthorized(),
        },
        None => true,
    };
    forget(&dir, &saved)?;
    // The bases belong to this account; the files stay where they are.
    for library in ["documents", "photos"] {
        crate::sync::forget(&app, library);
    }
    Ok(revoked)
}

/// A client for the signed-in account; `authentication_required` if there is none.
pub(crate) fn client(app: &AppHandle) -> Result<(Client, Account)> {
    let dir = config_dir(app)?;
    let signed_out = || CommandError::new("authentication_required", "Not signed in");
    let saved = account::load(&dir).ok_or_else(signed_out)?;
    let token = account::token(&saved.server)?.ok_or_else(signed_out)?;
    Ok((
        Client::new(server_url(&saved.server)?).with_token(token),
        saved,
    ))
}

/// `POST /api/search` for the palette; the body as the web interface sends it.
#[tauri::command]
pub async fn search(app: AppHandle, body: Value) -> Result<Value> {
    let (client, _) = client(&app)?;
    Ok(client.search(&body).await?)
}

/// A result's details: facts, tags, date, folders.
#[tauri::command]
pub async fn document(app: AppHandle, id: String) -> Result<Value> {
    let (client, _) = client(&app)?;
    Ok(client.document(&id).await?)
}

/// Opens a result in the web interface; with synced folders this will open the local file.
#[tauri::command]
pub async fn open_result(app: AppHandle, id: String, library: String) -> Result<()> {
    if !is_document_id(&id) {
        return Err(CommandError::new("document_not_found", "Not a document ID"));
    }
    let (_, saved) = client(&app)?;
    let path = match library.as_str() {
        "photos" => format!("photos?photo={id}"),
        _ => format!("?document={id}"),
    };
    let url = server_url(&saved.server)?
        .join(&path)
        .map_err(|error| CommandError::new("invalid_server_url", error))?;
    app.opener()
        .open_url(url.as_str(), None::<&str>)
        .map_err(|error| CommandError::new("open_failed", error))?;
    crate::palette::hide(&app);
    Ok(())
}

/// Answers `preview://…/<document id>` for the palette's photo thumbnails, with the token
/// the web view never sees.
pub(crate) async fn preview(app: &AppHandle, id: &str) -> tauri::http::Response<Vec<u8>> {
    use tauri::http::{Response, StatusCode, header};
    let answer = match client(app) {
        Ok((client, _)) => client.preview(id).await.map_err(CommandError::from),
        Err(error) => Err(error),
    };
    // The page's origin (tauri://localhost) differs from this protocol's, so fetch() needs
    // CORS; the token never leaves the core, so any origin may read the bytes.
    let response = Response::builder().header(header::ACCESS_CONTROL_ALLOW_ORIGIN, "*");
    match answer {
        Ok((bytes, content_type)) => response
            .header(header::CONTENT_TYPE, content_type)
            .header(header::CACHE_CONTROL, "private, max-age=3600")
            .body(bytes),
        Err(_) => response.status(StatusCode::NOT_FOUND).body(Vec::new()),
    }
    .expect("the preview response is well-formed")
}
