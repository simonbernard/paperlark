//! Runs the sync of the chosen folders in the background and tells the interface how it goes:
//! the first sync when the user starts it, then a round every 10 seconds for the server's
//! later changes, and soon after the user changed something in a folder (SYNC.md, section 3).

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use paperlark_sync::first_sync::{Progress, SyncError, first_sync, store_path};
use paperlark_sync::local::{LocalChange, Observed, Side, check_root, observe, scan, settled};
use paperlark_sync::pull::{Held, apply_remote, read_remote};
use paperlark_sync::state::Store;
use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager};

use crate::account;
use crate::commands::{CommandError, Result, client, config_dir};
use crate::settings::{self, Settings};
use crate::watch;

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
        /// What the user changed in the folder, not yet sent to the server.
        changes: Vec<LocalChange>,
    },
    Failed {
        code: String,
        detail: String,
    },
}

/// What the comparisons of the sync folders found, across rounds.
#[derive(Default)]
struct Local {
    /// The comparison changes are settled against: when, and what it found.
    previous: Option<(Instant, Vec<LocalChange>)>,
    /// The latest comparison; what it holds, the server's changes leave alone.
    current: Option<Observed>,
    /// The changes two comparisons in a row found the same.
    settled: Vec<LocalChange>,
}

impl Local {
    fn update(&mut self, observed: Observed) {
        let now = Instant::now();
        match &self.previous {
            Some((when, previous)) if now.duration_since(*when) >= watch::QUIET => {
                self.settled = settled(previous, &observed.changes);
                self.previous = Some((now, observed.changes.clone()));
            }
            // Too soon after the last one to tell; what is gone since is not settled anymore.
            Some(_) => self
                .settled
                .retain(|change| observed.changes.contains(change)),
            None => self.previous = Some((now, observed.changes.clone())),
        }
        self.current = Some(observed);
    }

    /// Whether the latest comparison found a change not settled yet.
    fn unsettled(&self) -> bool {
        self.current.as_ref().is_some_and(|current| {
            current
                .changes
                .iter()
                .any(|change| !self.settled.contains(change))
        })
    }
}

#[derive(Default)]
pub struct Syncing {
    status: Mutex<HashMap<&'static str, LibraryStatus>>,
    /// What the user changed in the folders, as the comparisons found it.
    local: Mutex<Local>,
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

/// Whether another directory now stands where the library's folder was synchronized into;
/// choosing it again starts over with a first sync.
pub fn replaced(app: &AppHandle, library: &str, folder: &str) -> bool {
    open_store(app, library).is_ok_and(|store| {
        matches!(
            check_root(Path::new(folder), &store),
            Err(SyncError::RootReplaced)
        )
    })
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
        // Compared anew, both folders: the base it was compared with is gone.
        *syncing.local.lock().unwrap_or_else(|p| p.into_inner()) = Local::default();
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
        changes: Vec::new(),
    }
}

fn statuses(app: &AppHandle) -> Result<HashMap<&'static str, LibraryStatus>> {
    let saved = settings::load(&config_dir(app)?);
    let syncing = app.state::<Syncing>();
    let current = syncing
        .status
        .lock()
        .unwrap_or_else(|p| p.into_inner())
        .clone();
    let found = syncing
        .local
        .lock()
        .unwrap_or_else(|p| p.into_inner())
        .settled
        .clone();
    Ok(LIBRARIES
        .into_iter()
        .map(|library| {
            let mut status = match (folder_of(&saved, library), current.get(library)) {
                (None, _) => LibraryStatus::Off,
                (Some(_), Some(status)) => status.clone(),
                (Some(folder), None) => resting(app, library, &folder),
            };
            if let LibraryStatus::Synced { changes, .. } = &mut status {
                *changes = found
                    .iter()
                    .filter(|change| change.library() == library)
                    .cloned()
                    .collect();
            }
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
                changes: Vec::new(),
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

/// One round over all chosen folders (SYNC.md, section 4): the first sync where none happened
/// yet; elsewhere read the server, scan the folders if anything may have changed, and apply
/// the server's changes to all the user didn't change. Returns whether the server could not
/// be reached.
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

    // 1. CHECK each sync folder.
    let mut ready: Vec<Ready> = Vec::new();
    for library in LIBRARIES {
        let folder = folder_of(&saved, library);
        watch::ensure(app, library, folder.as_deref());
        let Some(folder) = folder else {
            continue;
        };
        let Ok(store) = open_store(app, library) else {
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
        // Not the folder the base describes: nothing is read from it or written into it.
        if let Err(error) = check_root(Path::new(&folder), &store) {
            set(app, library, sync_failed(&error));
            continue;
        }
        ready.push(Ready {
            library,
            folder,
            store,
        });
    }
    if ready.is_empty() {
        return offline;
    }

    // 3. READ THE SERVER.
    let mut remotes = Vec::new();
    for side in &mut ready {
        match read_remote(&client, &mut side.store).await {
            Ok(remote) => remotes.push(Some(remote)),
            Err(error) if error.is_offline() => {
                offline = true;
                set(app, side.library, away(app, side.library, &side.folder));
                remotes.push(None);
            }
            Err(error) => {
                set(app, side.library, sync_failed(&error));
                remotes.push(None);
            }
        }
    }

    // 2. SCAN and compare, if anything may have changed: the user (events, or the regular
    // scan), the server (whose changes must not overwrite the user's), or a change not
    // settled yet.
    let mut wanted = false;
    for side in &ready {
        wanted |= watch::take(app, side.library);
    }
    wanted |= remotes.iter().flatten().any(|remote| !remote.is_empty());
    wanted |= {
        let local = syncing.local.lock().unwrap_or_else(|p| p.into_inner());
        local.current.is_none() || local.unsettled()
    };
    if wanted {
        let Some(compared) = compare(app, ready).await else {
            return offline;
        };
        ready = compared;
    }
    let held = syncing
        .local
        .lock()
        .unwrap_or_else(|p| p.into_inner())
        .current
        .clone();
    // Without a comparison, nothing of the server's can safely be applied.
    let Some(held) = held else {
        return offline;
    };

    // 6–8. APPLY the server's changes, leaving alone what the user changed.
    for (side, remote) in ready.iter_mut().zip(remotes) {
        let Some(remote) = remote else {
            continue;
        };
        let holds = Held {
            documents: Some(&held.held_documents),
            folders: Some(&held.held_folders),
        };
        let applied = apply_remote(
            &client,
            Path::new(&side.folder),
            side.library,
            inbox_name(&saved),
            &mut side.store,
            remote,
            &holds,
        )
        .await;
        let status = match applied {
            Ok(pulled) => LibraryStatus::Synced {
                documents: side
                    .store
                    .counts()
                    .map(|(documents, _)| documents)
                    .unwrap_or(0),
                checked_at: paperlark_sync::first_sync::now(),
                offline: false,
                skipped: pulled.skipped,
                failed: pulled.failed.into_iter().map(|(name, _)| name).collect(),
                changes: Vec::new(),
            },
            Err(error) if error.is_offline() => {
                offline = true;
                away(app, side.library, &side.folder)
            }
            Err(error) => sync_failed(&error),
        };
        set(app, side.library, status);
    }
    offline
}

/// A synchronized library whose folder passed the checks.
struct Ready {
    library: &'static str,
    folder: String,
    store: Store,
}

/// The last status, saying the server is away.
fn away(app: &AppHandle, library: &'static str, folder: &str) -> LibraryStatus {
    let last = app
        .state::<Syncing>()
        .status
        .lock()
        .unwrap_or_else(|p| p.into_inner())
        .get(library)
        .cloned();
    match last.unwrap_or_else(|| resting(app, library, folder)) {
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
            changes: Vec::new(),
        },
        other => other,
    }
}

/// Scans the folders and compares them with their bases (SYNC.md, section 4, steps 2 and 4
/// to 6), off the async threads: a large folder takes a moment. Then settles: a change counts
/// once two comparisons at least `QUIET` apart found it the same. None if it failed; the next
/// round scans again.
async fn compare(app: &AppHandle, ready: Vec<Ready>) -> Option<Vec<Ready>> {
    let (ready, observed) = tauri::async_runtime::spawn_blocking(move || {
        let observed = ready
            .iter()
            .map(|side| scan(Path::new(&side.folder)))
            .collect::<std::result::Result<Vec<_>, _>>()
            .and_then(|scans| {
                let sides: Vec<Side> = ready
                    .iter()
                    .zip(&scans)
                    .map(|(side, scan)| Side {
                        library: side.library,
                        store: &side.store,
                        scan,
                    })
                    .collect();
                observe(&sides)
            });
        (ready, observed)
    })
    .await
    .ok()?;
    let observed = match observed {
        Ok(observed) => observed,
        Err(error) => {
            eprintln!("cannot compare the sync folders: {error}");
            for side in &ready {
                watch::again(app, side.library);
            }
            return Some(ready);
        }
    };
    let syncing = app.state::<Syncing>();
    let unsettled = {
        let mut local = syncing.local.lock().unwrap_or_else(|p| p.into_inner());
        local.update(observed);
        local.unsettled()
    };
    if unsettled {
        for side in &ready {
            watch::again(app, side.library);
        }
        let app = app.clone();
        tauri::async_runtime::spawn(async move {
            tokio::time::sleep(watch::QUIET).await;
            kick(&app);
        });
    }
    Some(ready)
}
