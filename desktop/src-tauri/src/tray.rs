//! The tray (menu bar) icon and its menu; the interface supplies the texts in its language.

use serde::Deserialize;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{TrayIcon, TrayIconBuilder};
use tauri::{AppHandle, Manager};
use tauri_plugin_opener::OpenerExt;

use crate::{account, palette, shortcut, window};

const TRAY: &str = "main";

/// The menu's texts, from the interface's messages.
#[derive(Debug, Deserialize)]
pub struct Labels {
    /// E.g. "Signed in as alice@example.com"; not clickable.
    status: String,
    open: String,
    /// Only while signed in.
    search: Option<String>,
    /// Only while signed in.
    browser: Option<String>,
    quit: String,
}

pub fn create(app: &AppHandle) -> tauri::Result<TrayIcon> {
    let builder = TrayIconBuilder::with_id(TRAY)
        .tooltip("Paperlark")
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => window::show(app),
            "search" => palette::show(app),
            "browser" => open_in_browser(app),
            "quit" => app.exit(0),
            _ => {}
        });
    // macOS: a monochrome template the menu bar tints; elsewhere the app icon.
    #[cfg(target_os = "macos")]
    let builder = builder.icon_templated(tauri::image::Image::from_bytes(include_bytes!(
        "../icons/tray.png"
    ))?);
    // Windows and Linux open the window on a click, the menu on a right click.
    #[cfg(not(target_os = "macos"))]
    let builder = builder
        .icon(
            app.default_window_icon()
                .cloned()
                .expect("the app has an icon"),
        )
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|tray, event| {
            if let tauri::tray::TrayIconEvent::Click {
                button: tauri::tray::MouseButton::Left,
                button_state: tauri::tray::MouseButtonState::Up,
                ..
            } = event
            {
                window::show(tray.app_handle());
            }
        });
    builder.build(app)
}

fn open_in_browser(app: &AppHandle) {
    let Ok(dir) = app.path().app_config_dir() else {
        return;
    };
    if let Some(saved) = account::load(&dir) {
        let _ = app.opener().open_url(saved.server, None::<&str>);
    }
}

#[tauri::command]
pub fn set_tray_menu(app: AppHandle, labels: Labels) -> Result<(), String> {
    let build = || -> tauri::Result<Menu<_>> {
        let menu = Menu::new(&app)?;
        menu.append(&MenuItem::with_id(
            &app,
            "status",
            &labels.status,
            false,
            None::<&str>,
        )?)?;
        menu.append(&PredefinedMenuItem::separator(&app)?)?;
        if let Some(search) = &labels.search {
            // Shows the shortcut beside the item; an accelerator the menu can't read is left out.
            let accelerator = shortcut::active(&app);
            let item = MenuItem::with_id(&app, "search", search, true, accelerator.as_deref())
                .or_else(|_| MenuItem::with_id(&app, "search", search, true, None::<&str>))?;
            menu.append(&item)?;
        }
        menu.append(&MenuItem::with_id(
            &app,
            "open",
            &labels.open,
            true,
            None::<&str>,
        )?)?;
        if let Some(browser) = &labels.browser {
            menu.append(&MenuItem::with_id(
                &app,
                "browser",
                browser,
                true,
                None::<&str>,
            )?)?;
        }
        menu.append(&PredefinedMenuItem::separator(&app)?)?;
        menu.append(&MenuItem::with_id(
            &app,
            "quit",
            &labels.quit,
            true,
            None::<&str>,
        )?)?;
        Ok(menu)
    };
    let menu = build().map_err(|error| error.to_string())?;
    if let Some(tray) = app.tray_by_id(TRAY) {
        tray.set_menu(Some(menu))
            .map_err(|error| error.to_string())?;
    }
    Ok(())
}
