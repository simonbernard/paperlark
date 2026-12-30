//! The app's own settings, in `settings.json` next to the account.

use std::fs;
use std::io;
use std::path::Path;

use serde::{Deserialize, Serialize};

const FILE: &str = "settings.json";
/// Opens quick search unless the user chose another shortcut (ARCHITECTURE.md, section 6.7).
pub const DEFAULT_SHORTCUT: &str = "Alt+Space";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    /// As the global-shortcut plugin reads it, e.g. "Alt+Space" or "CommandOrControl+Shift+K".
    pub shortcut: String,
    /// The library's language as last heard from the server: the app starts in it, also
    /// offline and on the sign-in screen after signing out.
    pub language: Option<String>,
    /// The sync folders, as canonical paths; none until the user chose one.
    pub documents_folder: Option<String>,
    pub photos_folder: Option<String>,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            shortcut: DEFAULT_SHORTCUT.into(),
            language: None,
            documents_folder: None,
            photos_folder: None,
        }
    }
}

/// The saved settings; the defaults for anything missing or unreadable.
pub fn load(dir: &Path) -> Settings {
    fs::read_to_string(dir.join(FILE))
        .ok()
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_default()
}

pub fn save(dir: &Path, settings: &Settings) -> io::Result<()> {
    fs::create_dir_all(dir)?;
    let partial = dir.join(format!("{FILE}.partial"));
    fs::write(&partial, serde_json::to_vec_pretty(settings)?)?;
    fs::rename(partial, dir.join(FILE))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_or_partial_settings_fall_back_to_the_defaults() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(load(dir.path()), Settings::default());

        fs::write(dir.path().join(FILE), "{}").unwrap();
        assert_eq!(load(dir.path()).shortcut, DEFAULT_SHORTCUT);

        let chosen = Settings {
            shortcut: "CommandOrControl+Shift+K".into(),
            language: Some("de".into()),
            documents_folder: Some("/Users/alice/Paperlark".into()),
            photos_folder: None,
        };
        save(dir.path(), &chosen).unwrap();
        assert_eq!(load(dir.path()), chosen);
    }
}
