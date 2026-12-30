//! The global shortcut that opens quick search; the user may choose another.

use std::str::FromStr;
use std::sync::Mutex;

use serde::Serialize;
use tauri::plugin::TauriPlugin;
use tauri::{AppHandle, Manager, State, Wry};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};

use crate::commands::{CommandError, Result, config_dir};
use crate::{palette, settings};

/// The chosen shortcut and whether the system gave it to the app.
#[derive(Debug, Clone, Serialize)]
pub struct Current {
    shortcut: String,
    /// False if another app holds it or the system has no global shortcuts (e.g. Wayland).
    registered: bool,
}

pub struct Registration(Mutex<Current>);

pub fn plugin() -> TauriPlugin<Wry> {
    tauri_plugin_global_shortcut::Builder::new()
        .with_handler(|app, _shortcut, event| {
            if event.state() == ShortcutState::Pressed {
                palette::toggle(app);
            }
        })
        .build()
}

fn parse(text: &str) -> Result<Shortcut> {
    Shortcut::from_str(text).map_err(|error| CommandError::new("invalid_shortcut", error))
}

fn register(app: &AppHandle, text: &str) -> Result<()> {
    app.global_shortcut()
        .register(parse(text)?)
        .map_err(|error| CommandError::new("shortcut_unavailable", error))
}

/// Registers the saved shortcut at start; a failure shows on the Search page.
pub fn register_saved(app: &AppHandle) {
    let shortcut = config_dir(app)
        .map(|dir| settings::load(&dir).shortcut)
        .unwrap_or_else(|_| settings::DEFAULT_SHORTCUT.into());
    let registered = register(app, &shortcut).is_ok();
    app.manage(Registration(Mutex::new(Current {
        shortcut,
        registered,
    })));
}

/// The shortcut as the tray menu shows it, if it works.
pub fn active(app: &AppHandle) -> Option<String> {
    let current = app.state::<Registration>().0.lock().ok()?.clone();
    current.registered.then_some(current.shortcut)
}

#[tauri::command]
pub fn shortcut(state: State<'_, Registration>) -> Current {
    state
        .0
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .clone()
}

/// Switches to `shortcut`; on failure the previous one stays.
#[tauri::command]
pub fn set_shortcut(
    app: AppHandle,
    state: State<'_, Registration>,
    shortcut: String,
) -> Result<Current> {
    parse(&shortcut)?;
    let mut current = state
        .0
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    let _ = app.global_shortcut().unregister_all();
    if let Err(error) = register(&app, &shortcut) {
        current.registered = register(&app, &current.shortcut).is_ok();
        return Err(error);
    }
    let dir = config_dir(&app)?;
    let mut saved = settings::load(&dir);
    saved.shortcut = shortcut.clone();
    settings::save(&dir, &saved)?;
    *current = Current {
        shortcut,
        registered: true,
    };
    Ok(current.clone())
}
