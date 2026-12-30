//! Runs the sync of the chosen folders in the background and tells the interface how it goes:
//! the first sync when the user starts it, then a round every 10 seconds for the server's
//! later changes.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::Duration;

use paperlark_sync::first_sync::{Progress, SyncError, first_sync, store_path};
use paperlark_sync::pull::pull;
use paperlark_sync::state::Store;
use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager};

use crate::account;
use crate::commands::{CommandError, Result, client, config_dir};
use crate::settings::{self, Settings};

const LIBRARIES: [&str; 2] = ["documents", "photos"];
/// How often the server is asked for changes.
const INTERVAL: Duration = Duration::from_secs(10);
/// While the server can't be reached, the wait doubles up to this.
const OFFLINE_INTERVAL: Duration = Duration::from_secs(60);

/// What a library's sync is doing, as the Status page shows it.
#[derive(Debug, Clone, Serialize, Default)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum LibraryStatus {
    /// No folder chosen.
    #[default]
    Off,
    /// A folder is chosen; it was never synchronized.
    Ready,
    Running {
        done: usize,
        total: usize,
    },
    Synced {
        documents: i64,
        /// When the server was last asked for changes, in seconds since 1970.
        checked_at: i64,
        /// The last attempt could not reach the server.
        offline: bool,
        /// Paths holding a file Paperlark doesn't know, left untouched; tried again.
        skipped: Vec<String>,
        /// Documents that could not be put in place; tried again.
        failed: Vec<String>,
    },
    Failed {
        code: String,
        detail: String,
    },
}

#[derive(Default)]
pub struct Syncing {
    status: Mutex<HashMap<&'static str, LibraryStatus>>,
    /// Held by whatever writes into the sync folders, so a first sync and a round never overlap.
    busy: tauri::async_runtime::Mutex<()>,
}

fn data_dir(app: &AppHandle) -> Result<PathBuf> {
    app.path()
        .app_data_dir()
        .map_err(|error| CommandError::new("storage_failed", error))
}

fn open_store(app: &AppHandle, library: &str) -> Result<Store> {
    let file = store_path(&data_dir(app)?, library);
    if let Some(parent) = file.parent() {
        std::fs::create_dir_all(parent)?;
    }
    Store::open(&file).map_err(|error| CommandError::new("storage_failed", error))
}

fn folder_of(saved: &Settings, library: &str) -> Option<String> {
    match library {
        "documents" => saved.documents_folder.clone(),
        _ => saved.photos_folder.clone(),
    }
}

/// The inbox folder is named in the library's language.
fn inbox_name(saved: &Settings) -> &'static str {
    match saved.language.as_deref() {
        Some("de") => "Eingang",
        _ => "Inbox",
    }
}

/// Who the bases belong to: the server and the signed-in account (emails are unique on a
/// server, so this also names the tenant). None while signed out.
fn account_key(app: &AppHandle) -> Option<String> {
    let saved = account::load(&config_dir(app).ok()?)?;
    Some(format!("{}|{}", saved.server, saved.email.to_lowercase()))
}

/// Whether the base holds a finished first sync of exactly this folder, for this account.
/// A base of another server or account would compare the wrong library with the disk.
fn synced_into(store: &Store, folder: &str, account: Option<&str>) -> bool {
    store.meta("root").ok().flatten().as_deref() == Some(folder)
        && store.meta("synced_at").ok().flatten().is_some()
        && account.is_some()
        && store.meta("account").ok().flatten().as_deref() == account
}

/// Forgets what was synchronized into a library's folder, e.g. after choosing another one.
pub fn forget(app: &AppHandle, library: &str) {
    if let Ok(store) = open_store(app, library) {
        let _ = store.clear();
    }
    if let Some(syncing) = app.try_state::<Syncing>() {
        syncing
            .status
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .remove(library);
    }
}

/// The status of a library nothing is reported for yet: from its folder and its base.
fn resting(app: &AppHandle, library: &str, folder: &str) -> LibraryStatus {
    let Ok(store) = open_store(app, library) else {
        return LibraryStatus::Ready;
    };
    if !synced_into(&store, folder, account_key(app).as_deref()) {
        return LibraryStatus::Ready;
    }
    let time = |key| {
        store
            .meta(key)
            .ok()
            .flatten()
            .and_then(|value| value.parse().ok())
    };
    LibraryStatus::Synced {
        documents: store.counts().map(|(documents, _)| documents).unwrap_or(0),
        checked_at: time("checked_at").or(time("synced_at")).unwrap_or(0),
        offline: false,
        skipped: Vec::new(),
        failed: Vec::new(),
    }
}

fn statuses(app: &AppHandle) -> Result<HashMap<&'static str, LibraryStatus>> {
    let saved = settings::load(&config_dir(app)?);
    let current = app
        .state::<Syncing>()
        .status
        .lock()
        .unwrap_or_else(|p| p.into_inner())
        .clone();
    Ok(LIBRARIES
        .into_iter()
        .map(|library| {
            let status = match (folder_of(&saved, library), current.get(library)) {
                (None, _) => LibraryStatus::Off,
                (Some(_), Some(status)) => status.clone(),
                (Some(folder), None) => resting(app, library, &folder),
            };
            (library, status)
        })
        .collect())
}

fn set(app: &AppHandle, library: &'static str, status: LibraryStatus) {
    app.state::<Syncing>()
        .status
        .lock()
        .unwrap_or_else(|p| p.into_inner())
        .insert(library, status);
    if let Ok(all) = statuses(app) {
        let _ = app.emit("sync-status", all);
    }
}

fn failed(error: CommandError) -> LibraryStatus {
    LibraryStatus::Failed {
        code: error.code().into(),
        detail: error.detail().into(),
    }
}

fn sync_failed(error: &SyncError) -> LibraryStatus {
    LibraryStatus::Failed {
        code: error.code().into(),
        detail: error.to_string(),
    }
}

#[tauri::command]
pub fn sync_status(app: AppHandle) -> Result<HashMap<&'static str, LibraryStatus>> {
    statuses(&app)
}

/// Runs a round now instead of in up to 10 seconds, e.g. after a folder was chosen; one
/// running already is not interrupted.
pub fn kick(app: &AppHandle) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        round(&app).await;
    });
}

async fn first(app: &AppHandle, library: &'static str, root: &Path, inbox: &str) -> LibraryStatus {
    let (client, _) = match client(app) {
        Ok(signed_in) => signed_in,
        Err(error) => return failed(error),
    };
    let mut store = match open_store(app, library) {
        Ok(store) => store,
        Err(error) => return failed(error),
    };
    // A base made for another folder, server, or account is of no use here.
    let account = account_key(app);
    if store.meta("root").ok().flatten().as_deref() != Some(&*root.to_string_lossy())
        || store.meta("account").ok().flatten() != account
    {
        let _ = store.clear();
    }
    let handle = app.clone();
    let mut progress = move |progress: Progress| {
        set(
            &handle,
            library,
            LibraryStatus::Running {
                done: progress.done,
                total: progress.total,
            },
        );
    };
    match first_sync(&client, root, library, inbox, &mut store, &mut progress).await {
        Ok(outcome) => {
            if let Some(account) = &account
                && let Err(error) = store.set_meta("account", account)
            {
                return sync_failed(&error.into());
            }
            LibraryStatus::Synced {
                documents: outcome.documents as i64,
                checked_at: paperlark_sync::first_sync::now(),
                offline: false,
                skipped: outcome.skipped,
                failed: Vec::new(),
            }
        }
        Err(error) => sync_failed(&error),
    }
}

/// Asks the server for changes every 10 seconds, for as long as the app runs.
pub fn start_polling(app: AppHandle) {
    tauri::async_runtime::spawn(async move {
        let mut wait = INTERVAL;
        loop {
            tokio::time::sleep(wait).await;
            let offline = round(&app).await;
            wait = if offline {
                (wait * 2).min(OFFLINE_INTERVAL)
            } else {
                INTERVAL
            };
        }
    });
}

/// One round over all chosen folders: the first sync where none happened yet, the server's
/// changes everywhere else; returns whether the server could not be reached.
async fn round(app: &AppHandle) -> bool {
    let syncing = app.state::<Syncing>();
    // Another round is running; this one would only get in its way.
    let Ok(_busy) = syncing.busy.try_lock() else {
        return false;
    };
    let Ok(dir) = config_dir(app) else {
        return false;
    };
    let saved = settings::load(&dir);
    let Ok((client, _)) = client(app) else {
        return false;
    };
    let account = account_key(app);
    let mut offline = false;
    for library in LIBRARIES {
        let Some(folder) = folder_of(&saved, library) else {
            continue;
        };
        let Ok(mut store) = open_store(app, library) else {
            continue;
        };
        // Chosen but not synchronized for this account yet: the first sync, then rounds.
        if !synced_into(&store, &folder, account.as_deref()) {
            drop(store);
            set(app, library, LibraryStatus::Running { done: 0, total: 0 });
            let status = first(app, library, Path::new(&folder), inbox_name(&saved)).await;
            offline |= matches!(&status, LibraryStatus::Failed { code, .. } if code == "network");
            set(app, library, status);
            continue;
        }
        let status = match pull(
            &client,
            Path::new(&folder),
            library,
            inbox_name(&saved),
            &mut store,
        )
        .await
        {
            Ok(pulled) => LibraryStatus::Synced {
                documents: store.counts().map(|(documents, _)| documents).unwrap_or(0),
                checked_at: paperlark_sync::first_sync::now(),
                offline: false,
                skipped: pulled.skipped,
                failed: pulled.failed.into_iter().map(|(name, _)| name).collect(),
            },
            Err(error) if error.is_offline() => {
                offline = true;
                // Keep what the last round found, and say the server is away.
                let last = app
                    .state::<Syncing>()
                    .status
                    .lock()
                    .unwrap_or_else(|p| p.into_inner())
                    .get(library)
                    .cloned();
                match last.unwrap_or_else(|| resting(app, library, &folder)) {
                    LibraryStatus::Synced {
                        documents,
                        checked_at,
                        skipped,
                        failed,
                        ..
                    } => LibraryStatus::Synced {
                        documents,
                        checked_at,
                        offline: true,
                        skipped,
                        failed,
                    },
                    other => other,
                }
            }
            Err(error) => sync_failed(&error),
        };
        set(app, library, status);
    }
    offline
}
