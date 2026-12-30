//! The quick search palette: a frameless window that comes and goes like Spotlight.

use tauri::{AppHandle, Emitter, Manager};

pub const LABEL: &str = "search";
/// Given on the command line, e.g. bound to a system shortcut where global ones don't work.
pub const SEARCH_ARG: &str = "--search";

/// Where Spotlight sits: centred, with its top at this share of the screen's height, so it
/// grows downwards as results arrive.
const TOP: f64 = 0.22;

/// Places the palette on the screen with the mouse pointer.
fn place(app: &AppHandle, palette: &tauri::WebviewWindow) {
    let monitor = app
        .cursor_position()
        .ok()
        .and_then(|point| app.monitor_from_point(point.x, point.y).ok().flatten())
        .or_else(|| palette.current_monitor().ok().flatten());
    let (Some(monitor), Ok(size)) = (monitor, palette.outer_size()) else {
        let _ = palette.center();
        return;
    };
    let area = monitor.work_area();
    let x = area.position.x + (area.size.width as i32 - size.width as i32) / 2;
    let y = area.position.y + (area.size.height as f64 * TOP) as i32;
    let _ = palette.set_position(tauri::PhysicalPosition::new(x, y));
}

pub fn show(app: &AppHandle) {
    if let Some(palette) = app.get_webview_window(LABEL) {
        place(app, &palette);
        let _ = palette.show();
        let _ = palette.set_focus();
        // The palette selects its query, so typing replaces it.
        let _ = app.emit_to(LABEL, "palette-shown", ());
    }
}

pub fn hide(app: &AppHandle) {
    let Some(palette) = app.get_webview_window(LABEL) else {
        return;
    };
    if !palette.is_visible().unwrap_or(false) {
        return;
    }
    let _ = palette.hide();
    // macOS: give the focus back to the app used before, unless the main window is open.
    #[cfg(target_os = "macos")]
    {
        let main_open = app
            .get_webview_window(crate::window::MAIN)
            .and_then(|window| window.is_visible().ok())
            .unwrap_or(false);
        if !main_open {
            let _ = app.hide();
        }
    }
}

pub fn toggle(app: &AppHandle) {
    let visible = app
        .get_webview_window(LABEL)
        .and_then(|palette| palette.is_visible().ok())
        .unwrap_or(false);
    if visible { hide(app) } else { show(app) }
}

#[tauri::command]
pub fn hide_palette(app: AppHandle) {
    hide(&app);
}

/// Fits the palette to its content; it stays centred where it is, so growing wider for the
/// preview does not push it to the right.
#[tauri::command]
pub fn resize_palette(app: AppHandle, width: f64, height: f64) {
    let Some(palette) = app.get_webview_window(LABEL) else {
        return;
    };
    let scale = palette.scale_factor().unwrap_or(1.0);
    if let (Ok(position), Ok(size)) = (palette.outer_position(), palette.outer_size()) {
        let new_width = (width * scale).round() as i32;
        if new_width != size.width as i32 {
            let x = position.x + (size.width as i32 - new_width) / 2;
            let _ = palette.set_position(tauri::PhysicalPosition::new(x, position.y));
        }
    }
    let _ = palette.set_size(tauri::LogicalSize::new(width, height));
}
