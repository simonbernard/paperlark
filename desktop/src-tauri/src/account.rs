//! Which server and account this computer is signed in to.
//!
//! The address and email live in `account.json` in the app's config directory; the device
//! token lives only in the system's credential store (Keychain, Credential Manager,
//! Secret Service), filed under the server address.

use std::fs;
use std::io;
use std::path::Path;
use std::sync::{Mutex, MutexGuard};

use keyring::Entry;
use serde::{Deserialize, Serialize};

const SERVICE: &str = "app.paperlark.desktop";
const FILE: &str = "account.json";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Account {
    /// As returned by `paperlark_sync::server_url`, ending in `/`.
    pub server: String,
    pub email: String,
}

/// The saved account, or none if there is none or it cannot be read.
pub fn load(dir: &Path) -> Option<Account> {
    let text = fs::read_to_string(dir.join(FILE)).ok()?;
    serde_json::from_str(&text).ok()
}

pub fn save(dir: &Path, account: &Account) -> io::Result<()> {
    fs::create_dir_all(dir)?;
    let partial = dir.join(format!("{FILE}.partial"));
    fs::write(&partial, serde_json::to_vec_pretty(account)?)?;
    fs::rename(partial, dir.join(FILE))
}

pub fn remove(dir: &Path) -> io::Result<()> {
    match fs::remove_file(dir.join(FILE)) {
        Err(error) if error.kind() != io::ErrorKind::NotFound => Err(error),
        _ => Ok(()),
    }
}

/// The token read last, per server: the credential store is asked at most once per run,
/// because macOS may ask the user for every read.
static CACHE: Mutex<Option<(String, Option<String>)>> = Mutex::new(None);

fn cache() -> MutexGuard<'static, Option<(String, Option<String>)>> {
    CACHE
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

pub fn token(server: &str) -> keyring::Result<Option<String>> {
    // Held during the read, so calls arriving together ask the store only once.
    let mut cached = cache();
    if let Some((cached_server, token)) = cached.as_ref()
        && cached_server == server
    {
        return Ok(token.clone());
    }
    let token = match Entry::new(SERVICE, server)?.get_password() {
        Ok(token) => Some(token),
        Err(keyring::Error::NoEntry) => None,
        Err(error) => return Err(error),
    };
    *cached = Some((server.to_owned(), token.clone()));
    Ok(token)
}

pub fn store_token(server: &str, token: &str) -> keyring::Result<()> {
    let mut cached = cache();
    Entry::new(SERVICE, server)?.set_password(token)?;
    *cached = Some((server.to_owned(), Some(token.to_owned())));
    Ok(())
}

pub fn forget_token(server: &str) -> keyring::Result<()> {
    let mut cached = cache();
    match Entry::new(SERVICE, server)?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => {
            *cached = Some((server.to_owned(), None));
            Ok(())
        }
        Err(error) => Err(error),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saves_loads_and_removes_the_account() {
        let dir = tempfile::tempdir().unwrap();
        let config = dir.path().join("config");
        let account = Account {
            server: "https://paperlark.example.com/".into(),
            email: "alice@example.com".into(),
        };

        assert_eq!(load(&config), None);
        save(&config, &account).unwrap();
        assert_eq!(load(&config), Some(account));
        remove(&config).unwrap();
        remove(&config).unwrap();
        assert_eq!(load(&config), None);
    }
}
