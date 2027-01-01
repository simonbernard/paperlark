//! The two sync folders the user chose, one for documents and one for photos.

use std::path::Path;

use paperlark_sync::setup::{self, Problem};
use serde::Serialize;
use serde_json::json;
use tauri::AppHandle;

use crate::commands::{CommandError, Result, config_dir};
use crate::settings::{self, Settings};

#[derive(Debug, Serialize)]
pub struct SyncFolders {
    documents: Option<String>,
    photos: Option<String>,
}

impl From<&Settings> for SyncFolders {
    fn from(saved: &Settings) -> Self {
        Self {
            documents: saved.documents_folder.clone(),
            photos: saved.photos_folder.clone(),
        }
    }
}

impl From<Problem> for CommandError {
    fn from(problem: Problem) -> Self {
        let params = match &problem {
            Problem::Cloud(service) => json!({ "service": service }),
            Problem::Unknown(count) => json!({ "count": count }),
            _ => json!({}),
        };
        CommandError::with_params(problem.code(), &problem, params)
    }
}

/// The settings field of a library's folder.
fn slot<'a>(saved: &'a mut Settings, library: &str) -> Result<&'a mut Option<String>> {
    match library {
        "documents" => Ok(&mut saved.documents_folder),
        "photos" => Ok(&mut saved.photos_folder),
        _ => Err(CommandError::new("invalid_request", "Unknown library")),
    }
}

#[tauri::command]
pub fn sync_folders(app: AppHandle) -> Result<SyncFolders> {
    Ok((&settings::load(&config_dir(&app)?)).into())
}

/// Checks `path` and makes it the library's sync folder; the folder stays as it was if not.
#[tauri::command]
pub async fn set_sync_folder(app: AppHandle, library: String, path: String) -> Result<SyncFolders> {
    let dir = config_dir(&app)?;
    let mut saved = settings::load(&dir);
    slot(&mut saved, &library)?;
    // The other library's folder, which this one must neither be inside nor contain.
    let other = if library == "documents" {
        saved.photos_folder.clone()
    } else {
        saved.documents_folder.clone()
    };
    // Walking a large folder takes a moment; the interface keeps responding meanwhile.
    let chosen = tauri::async_runtime::spawn_blocking(move || {
        setup::check(Path::new(&path), other.as_deref().map(Path::new))
    })
    .await
    .map_err(|error| CommandError::new("error", error))??;
    let chosen = chosen.to_string_lossy().into_owned();
    let changed = slot(&mut saved, &library)?.as_deref() != Some(chosen.as_str())
        || crate::sync::replaced(&app, &library, &chosen);
    *slot(&mut saved, &library)? = Some(chosen);
    settings::save(&dir, &saved)?;
    if changed {
        crate::sync::forget(&app, &library);
    }
    crate::sync::kick(&app);
    Ok((&saved).into())
}

/// Stops syncing the library's folder; its files stay where they are.
#[tauri::command]
pub fn remove_sync_folder(app: AppHandle, library: String) -> Result<SyncFolders> {
    let dir = config_dir(&app)?;
    let mut saved = settings::load(&dir);
    *slot(&mut saved, &library)? = None;
    settings::save(&dir, &saved)?;
    crate::sync::forget(&app, &library);
    Ok((&saved).into())
}
