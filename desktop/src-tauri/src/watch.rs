//! Watches the sync folders, so a round scans soon after the user changed something (SYNC.md,
//! section 3). An event only says "something changed"; what changed, the round finds out by
//! scanning the whole folder. Lost or merged events can delay a change, never falsify it.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use notify::{Event, RecommendedWatcher, RecursiveMode, Watcher};
use tauri::{AppHandle, Manager};

/// How long the folders must be quiet before a round looks: saving a file or copying many is
/// a burst of events.
pub const QUIET: Duration = Duration::from_secs(2);
/// How often the folders are scanned anyway, for missed events and where watching fails.
const SAFETY_SCAN: Duration = Duration::from_secs(5 * 60);

struct Pending {
    /// Something happened since the last scan.
    dirty: bool,
    last_scan: Option<Instant>,
    /// Counts events, so a pause only kicks a round after the last one.
    generation: u64,
}

struct Watch {
    folder: String,
    pending: Arc<Mutex<Pending>>,
    /// None if the system refused; then only the regular scans find changes.
    _watcher: Option<RecommendedWatcher>,
}

#[derive(Default)]
pub struct Watching {
    watches: Mutex<HashMap<&'static str, Watch>>,
}

fn lock<T>(mutex: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(|p| p.into_inner())
}

/// Watches `folder` for the library, or stops watching with none; a watch of another folder
/// is replaced, and the new one starts with a scan.
pub fn ensure(app: &AppHandle, library: &'static str, folder: Option<&str>) {
    let watching = app.state::<Watching>();
    let mut watches = lock(&watching.watches);
    let Some(folder) = folder else {
        watches.remove(library);
        return;
    };
    if watches
        .get(library)
        .is_some_and(|watch| watch.folder == folder)
    {
        return;
    }
    watches.remove(library);
    let pending = Arc::new(Mutex::new(Pending {
        dirty: true,
        last_scan: None,
        generation: 0,
    }));
    let root = PathBuf::from(folder);
    let handler = {
        let pending = Arc::clone(&pending);
        let app = app.clone();
        move |event: notify::Result<Event>| noticed(&app, &pending, event)
    };
    let watcher = notify::recommended_watcher(handler)
        .and_then(|mut watcher| {
            watcher.watch(&root, RecursiveMode::Recursive)?;
            Ok(watcher)
        })
        .inspect_err(|error| eprintln!("cannot watch {folder}: {error}"))
        .ok();
    watches.insert(
        library,
        Watch {
            folder: folder.to_owned(),
            pending,
            _watcher: watcher,
        },
    );
}

fn noticed(app: &AppHandle, pending: &Arc<Mutex<Pending>>, _event: notify::Result<Event>) {
    let generation = {
        let mut pending = lock(pending);
        pending.dirty = true;
        pending.generation += 1;
        pending.generation
    };
    let app = app.clone();
    let pending = Arc::clone(pending);
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(QUIET).await;
        if lock(&pending).generation == generation {
            crate::sync::kick(&app);
        }
    });
}

/// Whether the library's folder should be scanned this round: something happened, or the
/// last scan is a while ago. Counts as scanned from now on.
pub fn take(app: &AppHandle, library: &'static str) -> bool {
    let watching = app.state::<Watching>();
    let watches = lock(&watching.watches);
    let Some(watch) = watches.get(library) else {
        return false;
    };
    let mut pending = lock(&watch.pending);
    let due = pending.dirty
        || pending
            .last_scan
            .is_none_or(|last| last.elapsed() >= SAFETY_SCAN);
    if due {
        pending.dirty = false;
        pending.last_scan = Some(Instant::now());
    }
    due
}

/// Scans again next round, e.g. after a scan failed.
pub fn again(app: &AppHandle, library: &'static str) {
    let watching = app.state::<Watching>();
    if let Some(watch) = lock(&watching.watches).get(library) {
        lock(&watch.pending).dirty = true;
    }
}
