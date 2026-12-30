//! The main window: hidden instead of closed, so the app lives on in the tray.

use tauri::{AppHandle, Manager};

pub const MAIN: &str = "main";
/// Given by autostart: start in the tray without opening the window.
pub const HIDDEN_ARG: &str = "--hidden";

pub fn started_hidden() -> bool {
    std::env::args().any(|arg| arg == HIDDEN_ARG)
}

pub fn show(app: &AppHandle) {
    // A Dock icon only while the window is open.
    #[cfg(target_os = "macos")]
    let _ = app.set_activation_policy(tauri::ActivationPolicy::Regular);
    if let Some(window) = app.get_webview_window(MAIN) {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

pub fn hide(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(MAIN) {
        let _ = window.hide();
    }
    #[cfg(target_os = "macos")]
    let _ = app.set_activation_policy(tauri::ActivationPolicy::Accessory);
}

#[tauri::command]
pub fn show_window(app: AppHandle) {
    show(&app);
}
