// No console window next to the app in Windows release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod account;
mod commands;
mod folders;
mod palette;
mod settings;
mod shortcut;
mod sync;
mod tray;
mod watch;
mod window;

use tauri::{Manager, WindowEvent};
use tauri_plugin_autostart::MacosLauncher;

fn main() {
    let app = tauri::Builder::default()
        // First, so a second start only reaches the running app: `--search` opens the
        // palette, anything else the window.
        .plugin(tauri_plugin_single_instance::init(|app, args, _cwd| {
            if args.iter().any(|arg| arg == palette::SEARCH_ARG) {
                palette::show(app);
            } else {
                window::show(app);
            }
        }))
        .plugin(tauri_plugin_autostart::init(
            MacosLauncher::LaunchAgent,
            Some(vec![window::HIDDEN_ARG]),
        ))
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(shortcut::plugin())
        .register_asynchronous_uri_scheme_protocol("preview", |context, request, responder| {
            let app = context.app_handle().clone();
            let id = request.uri().path().trim_start_matches('/').to_owned();
            tauri::async_runtime::spawn(async move {
                responder.respond(commands::preview(&app, &id).await);
            });
        })
        .manage(sync::Syncing::default())
        .manage(watch::Watching::default())
        .setup(|app| {
            tray::create(app.handle())?;
            shortcut::register_saved(app.handle());
            sync::start_polling(app.handle().clone());
            let args: Vec<String> = std::env::args().collect();
            if window::started_hidden() || args.iter().any(|arg| arg == palette::SEARCH_ARG) {
                window::hide(app.handle());
            } else {
                window::show(app.handle());
            }
            if args.iter().any(|arg| arg == palette::SEARCH_ARG) {
                palette::show(app.handle());
            }
            Ok(())
        })
        .on_window_event(|window, event| match (window.label(), event) {
            // Closing hides the window; the app keeps running in the tray until Quit.
            (window::MAIN, WindowEvent::CloseRequested { api, .. }) => {
                api.prevent_close();
                window::hide(window.app_handle());
            }
            (palette::LABEL, WindowEvent::CloseRequested { api, .. }) => {
                api.prevent_close();
                palette::hide(window.app_handle());
            }
            // Like Spotlight, the palette goes away when another window gets the focus.
            (palette::LABEL, WindowEvent::Focused(false)) => palette::hide(window.app_handle()),
            _ => {}
        })
        .invoke_handler(tauri::generate_handler![
            commands::account,
            commands::saved_language,
            commands::sign_in,
            commands::sign_out,
            commands::search,
            commands::document,
            commands::open_result,
            palette::hide_palette,
            palette::resize_palette,
            window::show_window,
            shortcut::shortcut,
            shortcut::set_shortcut,
            tray::set_tray_menu,
            folders::sync_folders,
            folders::set_sync_folder,
            folders::remove_sync_folder,
            sync::sync_status,
            sync::answer_deletion,
            sync::activity,
            sync::reveal,
            sync::trash_refused,
            sync::sync_now,
        ])
        .build(tauri::generate_context!())
        .expect("Paperlark could not start");

    app.run(|app, event| {
        // macOS: clicking the Dock icon while the window is hidden.
        #[cfg(target_os = "macos")]
        if let tauri::RunEvent::Reopen { .. } = event {
            window::show(app);
        }
        #[cfg(not(target_os = "macos"))]
        let _ = (app, event);
    });
}
