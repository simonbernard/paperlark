//! Runs the sync of the chosen folders in the background and tells the interface how it goes:
//! the first sync when the user starts it, then a round every 10 seconds for the server's
//! later changes, and soon after the user changed something in a folder (SYNC.md, section 3).

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use paperlark_sync::deletes::{everything_gone, send_deletions};
use paperlark_sync::first_sync::{Progress, SyncError, first_sync, store_path};
use paperlark_sync::local::{
    LocalChange, Observed, Scan, Side, check_root, observe, scan, settled,
};
use paperlark_sync::names::{ensure_inbox, move_folders, send_library_moves, send_names};
use paperlark_sync::pull::{Held, apply_remote, read_remote};
use paperlark_sync::push::{
    Pushed, create_folders, poll_uploads, tally, upload_edits, upload_new_files,
};
use paperlark_sync::state::Store;
use paperlark_sync::state::UploadState;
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

/// A file the sync can't handle on its own, and why: an error code (SYNC.md, section 10).
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Problem {
    /// Relative to the sync folder; empty if the problem has no file.
    pub path: String,
    pub code: String,
    /// The document the file is, for a refused move; none for a new file.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub document: Option<String>,
}

fn problems(items: Vec<(String, String)>) -> impl Iterator<Item = Problem> {
    items.into_iter().map(|(path, code)| Problem {
        path,
        code,
        document: None,
    })
}

/// The files the server refused, as the base remembers them.
fn refused(store: &Store) -> Vec<Problem> {
    store
        .uploads()
        .unwrap_or_default()
        .into_iter()
        .filter(|upload| upload.state == UploadState::Rejected)
        .map(|upload| Problem {
            path: upload.path,
            code: upload.code.unwrap_or_else(|| "upload_refused".to_owned()),
            document: upload.document,
        })
        .collect()
}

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
        /// Changes that could not be applied or sent; tried again.
        failed: Vec<Problem>,
        /// New files sent that the server has not made documents of yet.
        uploading: usize,
        /// New files the server refused, e.g. a format it doesn't support; sent again once
        /// they change.
        rejected: Vec<Problem>,
        /// Every document is gone from the folder: nothing is deleted until the user answers.
        question: bool,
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
    /// Something to send is left for the next round: it scans even if nothing happened.
    push_again: bool,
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
        uploading: 0,
        rejected: Vec::new(),
        question: false,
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
                uploading: 0,
                rejected: Vec::new(),
                question: false,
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
        local.current.is_none() || local.unsettled() || local.push_again
    };
    // Uploads waiting for the server need the disk to find their files.
    for side in &ready {
        wanted |= side.store.uploads().is_ok_and(|uploads| {
            uploads
                .iter()
                .any(|upload| upload.state == UploadState::Pending)
        });
    }
    let mut scans = None;
    if wanted {
        let Some((compared, scanned)) = compare(app, ready).await else {
            return offline;
        };
        ready = compared;
        scans = scanned;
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

    // Uploads the server made documents of become names in the base, before the server's
    // changes are applied: those may name the documents already.
    let mut asked = true;
    if let Some(scans) = &scans {
        for (side, scan) in ready.iter_mut().zip(scans) {
            match poll_uploads(&client, Path::new(&side.folder), scan, &mut side.store).await {
                Ok(complete) => asked &= complete,
                Err(error) => {
                    offline |= error.is_offline();
                    asked = false;
                }
            }
        }
    }

    // 6–8. APPLY the server's changes, leaving alone what the user changed.
    let mut statuses = Vec::new();
    for (side, remote) in ready.iter_mut().zip(remotes) {
        let Some(remote) = remote else {
            statuses.push(None);
            continue;
        };
        let holds = Held {
            documents: Some(&held.held_documents),
            folders: Some(&held.held_folders),
            new_documents: !asked,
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
                failed: problems(pulled.failed).collect(),
                uploading: 0,
                rejected: Vec::new(),
                question: false,
            },
            Err(error) if error.is_offline() => {
                offline = true;
                away(app, side.library, &side.folder)
            }
            Err(error) => sync_failed(&error),
        };
        statuses.push(Some(status));
    }

    // New folders and files the user settled on go to the server; not without the server,
    // and only with this round's scan to read them from.
    let settled = syncing
        .local
        .lock()
        .unwrap_or_else(|p| p.into_inner())
        .settled
        .clone();
    // Whether something to send is left; unknown in a round without a scan, which sends
    // nothing and keeps what the last one found.
    let mut push_again: Option<bool> = None;
    for ((side, status), scan) in ready.iter_mut().zip(&mut statuses).zip(
        scans
            .iter()
            .flatten()
            .map(Some)
            .chain(std::iter::repeat(None)),
    ) {
        let Some(LibraryStatus::Synced {
            failed,
            uploading,
            rejected,
            ..
        }) = status
        else {
            continue;
        };
        let pushed = match scan {
            Some(scan) if !offline => push(&client, side, &settled, scan).await,
            Some(_) => {
                push_again = Some(true);
                continue;
            }
            None => continue,
        };
        match pushed {
            Ok(pushed) => {
                let left = !pushed.failed.is_empty() || pushed.pending > 0;
                push_again = Some(push_again.unwrap_or(false) || left);
                failed.extend(problems(pushed.failed));
                *uploading = pushed.pending;
                *rejected = refused(&side.store);
                if pushed.sent > 0 {
                    watch::again(app, side.library);
                }
            }
            Err(error) if error.is_offline() => {
                offline = true;
                push_again = Some(true);
            }
            Err(error) => {
                push_again = Some(true);
                *status = Some(sync_failed(&error));
            }
        }
    }
    // Moves between the two libraries need both bases.
    if let Some(scans) = scans.as_deref().filter(|_| !offline) {
        match push_library_moves(&client, &mut ready, scans, &settled).await {
            Ok((sent, not_sent)) => {
                if !not_sent.is_empty() {
                    push_again = Some(true);
                }
                for (library, problem) in not_sent {
                    let status = ready
                        .iter()
                        .zip(&mut statuses)
                        .find(|(side, _)| side.library == library)
                        .and_then(|(_, status)| status.as_mut());
                    if let Some(LibraryStatus::Synced { failed, .. }) = status {
                        failed.push(problem);
                    }
                }
                if sent > 0 {
                    for side in &ready {
                        watch::again(app, side.library);
                    }
                }
            }
            Err(error) => {
                offline |= error.is_offline();
                push_again = Some(true);
            }
        }
    }

    // Last, deletions: documents moved out of a deleted directory have left its folder by now.
    if scans.is_some() && !offline {
        for (side, status) in ready.iter_mut().zip(&mut statuses) {
            let Some(LibraryStatus::Synced {
                failed,
                uploading,
                rejected,
                question,
                ..
            }) = status
            else {
                continue;
            };
            match delete(&client, side, &settled).await {
                Ok(Deletion::Asked) => *question = true,
                Ok(Deletion::Sent(deleted)) => {
                    if !deleted.failed.is_empty() {
                        push_again = Some(true);
                    }
                    failed.extend(problems(deleted.failed));
                }
                Err(error) if error.is_offline() => {
                    offline = true;
                    push_again = Some(true);
                }
                Err(error) => {
                    push_again = Some(true);
                    failed.push(Problem {
                        path: String::new(),
                        code: error.code().to_owned(),
                        document: None,
                    });
                }
            }
            // Moves the other library refused count as not accepted, like refused uploads.
            let mut counted = Pushed::default();
            if tally(&side.store, &mut counted).is_ok() {
                *uploading = counted.pending;
                *rejected = refused(&side.store);
            }
        }
    }
    if let Some(push_again) = push_again {
        syncing
            .local
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .push_again = push_again;
    }
    for (side, status) in ready.iter().zip(statuses) {
        if let Some(status) = status {
            set(app, side.library, status);
        }
    }
    offline
}

/// Creates the server folders for new directories and moves those of moved ones, sends
/// renames and moves, then the new files and the new content of edited documents
/// (SYNC.md, sections 5 and 6).
async fn push(
    client: &paperlark_sync::Client,
    side: &mut Ready,
    settled: &[LocalChange],
    scan: &Scan,
) -> std::result::Result<Pushed, SyncError> {
    let mine: Vec<LocalChange> = settled
        .iter()
        .filter(|change| change.library() == side.library)
        .cloned()
        .collect();
    let root = Path::new(&side.folder);
    ensure_inbox(root, &side.store)?;
    // New directories, then moved ones, then new ones inside those.
    create_folders(client, side.library, &mine, scan, &mut side.store).await?;
    let folders = move_folders(client, side.library, &mine, &mut side.store).await?;
    let mut not_created =
        create_folders(client, side.library, &mine, scan, &mut side.store).await?;
    let names = send_names(client, side.library, &mine, scan, &mut side.store).await?;
    let mut pushed = upload_new_files(client, side.library, &mine, scan, &mut side.store).await?;
    let edits = upload_edits(client, side.library, &mine, scan, &mut side.store).await?;
    pushed.sent += edits.sent + names.documents + folders.documents;
    pushed.failed.extend(folders.failed);
    pushed.failed.extend(edits.failed);
    pushed.failed.extend(names.failed);
    pushed.failed.append(&mut not_created);
    tally(&side.store, &mut pushed)?;
    Ok(pushed)
}

/// Sends the documents moved from one library's sync folder into the other's, once both were
/// scanned this round; returns how many were sent and those that could not be, by the
/// library they are in now.
async fn push_library_moves(
    client: &paperlark_sync::Client,
    ready: &mut [Ready],
    scans: &[Scan],
    settled: &[LocalChange],
) -> std::result::Result<(usize, Vec<(&'static str, Problem)>), SyncError> {
    let [first, second] = ready else {
        return Ok((0, Vec::new()));
    };
    let mut sent_count = 0;
    let mut failed = Vec::new();
    for forward in [true, false] {
        let (from, to, scan) = if forward {
            (&mut *first, &mut *second, &scans[1])
        } else {
            (&mut *second, &mut *first, &scans[0])
        };
        let sent = send_library_moves(
            client,
            (from.library, &mut from.store),
            (to.library, &mut to.store, scan),
            settled,
        )
        .await?;
        sent_count += sent.documents;
        failed.extend(problems(sent.failed).map(|problem| (to.library, problem)));
    }
    Ok((sent_count, failed))
}

/// What a round did about the user's deletions.
enum Deletion {
    /// Every document of the folder is gone: the user decides first.
    Asked,
    Sent(paperlark_sync::deletes::Deleted),
}

/// The meta key the user's answer "delete them on the server too" is kept under, until sent.
const DELETE_EVERYTHING: &str = "delete_everything";

/// Sends the library's deletions, unless every document is gone and the user has not said yet
/// that this is meant (SYNC.md, section 6).
async fn delete(
    client: &paperlark_sync::Client,
    side: &mut Ready,
    settled: &[LocalChange],
) -> std::result::Result<Deletion, SyncError> {
    let mine: Vec<LocalChange> = settled
        .iter()
        .filter(|change| change.library() == side.library)
        .cloned()
        .collect();
    let confirmed = side.store.meta(DELETE_EVERYTHING)?.is_some();
    if everything_gone(side.library, &mine, &side.store)? {
        if !confirmed {
            return Ok(Deletion::Asked);
        }
    } else if confirmed {
        // Not everything is gone anymore: the answer was for another situation.
        side.store.remove_meta(DELETE_EVERYTHING)?;
    }
    let deleted = send_deletions(client, side.library, &mine, &mut side.store).await?;
    if confirmed && deleted.failed.is_empty() {
        side.store.remove_meta(DELETE_EVERYTHING)?;
    }
    Ok(Deletion::Sent(deleted))
}

/// The user's answer when every document of a sync folder is gone: delete them on the server
/// too, or bring them back from it (a first sync into the now empty folder).
#[tauri::command]
pub fn answer_deletion(app: AppHandle, library: String, delete: bool) -> Result<()> {
    let Some(library) = LIBRARIES.into_iter().find(|known| *known == library) else {
        return Err(CommandError::new("error", "unknown library"));
    };
    if delete {
        open_store(&app, library)?
            .set_meta(DELETE_EVERYTHING, "yes")
            .map_err(|error| CommandError::new("storage_failed", error))?;
    } else {
        forget(&app, library);
    }
    kick(&app);
    Ok(())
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
            uploading,
            rejected,
            question,
            ..
        } => LibraryStatus::Synced {
            documents,
            checked_at,
            offline: true,
            skipped,
            failed,
            uploading,
            rejected,
            question,
        },
        other => other,
    }
}

/// Scans the folders and compares them with their bases (SYNC.md, section 4, steps 2 and 4
/// to 6), off the async threads: a large folder takes a moment. Then settles: a change counts
/// once two comparisons at least `QUIET` apart found it the same. Returns the scans, one per
/// library, none if the comparison failed; the next round scans again. None at all if the
/// comparison could not run.
async fn compare(app: &AppHandle, ready: Vec<Ready>) -> Option<(Vec<Ready>, Option<Vec<Scan>>)> {
    let (ready, compared) = tauri::async_runtime::spawn_blocking(move || {
        let compared = ready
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
                let observed = observe(&sides)?;
                Ok((scans, observed))
            });
        (ready, compared)
    })
    .await
    .ok()?;
    let (scans, observed) = match compared {
        Ok(compared) => compared,
        Err(error) => {
            eprintln!("cannot compare the sync folders: {error}");
            for side in &ready {
                watch::again(app, side.library);
            }
            return Some((ready, None));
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
    Some((ready, Some(scans)))
}

/// One entry of the Activity page, with its library.
#[derive(Debug, Clone, Serialize)]
pub struct ActivityEntry {
    library: &'static str,
    #[serde(flatten)]
    entry: paperlark_sync::state::Activity,
}

/// What the sync did in both libraries, newest first (SYNC.md, section 10).
#[tauri::command]
pub fn activity(app: AppHandle) -> Result<Vec<ActivityEntry>> {
    let saved = settings::load(&config_dir(&app)?);
    let mut entries = Vec::new();
    for library in LIBRARIES {
        if folder_of(&saved, library).is_none() {
            continue;
        }
        let store = open_store(&app, library)?;
        let found = store
            .activity()
            .map_err(|error| CommandError::new("storage_failed", error))?;
        entries.extend(
            found
                .into_iter()
                .map(|entry| ActivityEntry { library, entry }),
        );
    }
    // Stable: within the same second, each library's newest stays first.
    entries.sort_by_key(|entry| std::cmp::Reverse(entry.entry.at));
    entries.truncate(200);
    Ok(entries)
}

/// The file at `path` in the library's sync folder; only plain names below the folder.
fn file_in(app: &AppHandle, library: &str, path: &str) -> Result<(&'static str, PathBuf)> {
    let Some(library) = LIBRARIES.into_iter().find(|known| *known == library) else {
        return Err(CommandError::new("error", "unknown library"));
    };
    let saved = settings::load(&config_dir(app)?);
    let Some(folder) = folder_of(&saved, library) else {
        return Err(CommandError::new("sync_folder_missing", "no folder chosen"));
    };
    let relative = Path::new(path);
    let plain = relative
        .components()
        .all(|part| matches!(part, std::path::Component::Normal(_)));
    if !plain {
        return Err(CommandError::new("error", "not a path in the sync folder"));
    }
    Ok((library, Path::new(&folder).join(relative)))
}

/// Shows the file in Finder or Explorer; if it is gone, the nearest folder above it.
#[tauri::command]
pub fn reveal(app: AppHandle, library: String, path: String) -> Result<()> {
    use tauri_plugin_opener::OpenerExt;
    let (_, file) = file_in(&app, &library, &path)?;
    let shown = file
        .ancestors()
        .find(|candidate| candidate.exists())
        .unwrap_or(&file)
        .to_path_buf();
    app.opener()
        .reveal_item_in_dir(shown)
        .map_err(|error| CommandError::new("open_failed", error))
}

/// Moves a new file the server refused into the system's trash; the refusal is forgotten.
#[tauri::command]
pub fn trash_refused(app: AppHandle, library: String, path: String) -> Result<()> {
    let (library, file) = file_in(&app, &library, &path)?;
    let store = open_store(&app, library)?;
    let refused = store
        .uploads()
        .map_err(|error| CommandError::new("storage_failed", error))?
        .into_iter()
        .any(|upload| {
            upload.path == path
                && upload.state == UploadState::Rejected
                && upload.document.is_none()
        });
    // A refused move is a document: deleting its file would delete the document.
    if !refused {
        return Err(CommandError::new("error", "not a refused new file"));
    }
    if file.exists() {
        trash::delete(&file).map_err(|error| CommandError::new("local_file_failed", error))?;
    }
    store
        .remove_upload(&path)
        .map_err(|error| CommandError::new("storage_failed", error))?;
    kick(&app);
    Ok(())
}

/// Tries everything left at once instead of in up to 10 seconds.
#[tauri::command]
pub fn sync_now(app: AppHandle) {
    kick(&app);
}
