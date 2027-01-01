//! The base: how a sync folder and the server looked at the end of the last sync
//! (SYNC.md, section 1). The app's memory, never the truth; it can be rebuilt.

use std::path::Path;

use rusqlite::{Connection, OptionalExtension, params};

/// Raised whenever the tables change; an older database is rebuilt by a first sync.
const VERSION: i64 = 5;

const SCHEMA: &str = "
CREATE TABLE names (
    path      TEXT PRIMARY KEY,
    document  TEXT NOT NULL,
    folder    TEXT,
    identity  TEXT NOT NULL,
    size      INTEGER NOT NULL,
    modified  INTEGER NOT NULL,
    sha256    TEXT NOT NULL,
    revision  INTEGER NOT NULL
);
CREATE INDEX names_document ON names (document);
CREATE INDEX names_identity ON names (identity);
CREATE TABLE folders (
    id        TEXT PRIMARY KEY,
    path      TEXT NOT NULL UNIQUE,
    identity  TEXT NOT NULL
);
CREATE TABLE uploads (
    path      TEXT PRIMARY KEY,
    upload_id TEXT,
    state     TEXT NOT NULL,
    identity  TEXT NOT NULL,
    size      INTEGER NOT NULL,
    modified  INTEGER NOT NULL,
    sha256    TEXT NOT NULL,
    started   INTEGER NOT NULL,
    document  TEXT,
    code      TEXT
);
CREATE TABLE activity (
    id        INTEGER PRIMARY KEY,
    at        INTEGER NOT NULL,
    kind      TEXT NOT NULL,
    path      TEXT NOT NULL,
    document  TEXT
);
CREATE TABLE journal (
    id              INTEGER PRIMARY KEY,
    kind            TEXT NOT NULL,
    payload         TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created         INTEGER NOT NULL
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
";

/// One file name as the last sync left it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Name {
    /// Relative to the sync folder, with "/" between parts on every system.
    pub path: String,
    pub document: String,
    /// The server folder it stands for; none for the root and the inbox folder.
    pub folder: Option<String>,
    pub identity: String,
    pub size: i64,
    /// Nanoseconds since 1970: an edit within the same second still shows.
    pub modified: i64,
    pub sha256: String,
    pub revision: i64,
}

/// A new file sent to the server, until it is a document; or one the server refused, until
/// it changes.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Upload {
    /// Where the file was when it was sent, relative to the sync folder.
    pub path: String,
    pub upload_id: Option<String>,
    pub state: UploadState,
    pub identity: String,
    pub size: i64,
    /// Nanoseconds since 1970.
    pub modified: i64,
    /// Of the bytes sent.
    pub sha256: String,
    /// Seconds since 1970.
    pub started: i64,
    /// The document it is a new version of; none for a new file.
    pub document: Option<String>,
    /// Why the server refused it: its error code.
    pub code: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UploadState {
    /// Sent; the server is making a document of it.
    Pending,
    /// The server refused it, e.g. a format it doesn't support; sent again once it changes.
    Rejected,
}

impl UploadState {
    fn name(self) -> &'static str {
        match self {
            UploadState::Pending => "pending",
            UploadState::Rejected => "rejected",
        }
    }
}

/// What the sync did, as the Activity page lists it (SYNC.md, section 10).
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Happened {
    /// A new file became a document.
    Uploaded,
    /// The new content of a document was sent.
    Sent,
    /// Renamed or moved by the user, sent.
    Moved,
    /// Deleted by the user, sent.
    Deleted,
    /// A new document came from the server.
    Downloaded,
    /// New content came from the server.
    Updated,
    /// Renamed or moved on the server, e.g. sorted from the inbox.
    Placed,
    /// Deleted on the server.
    Removed,
}

impl Happened {
    fn name(self) -> &'static str {
        match self {
            Happened::Uploaded => "uploaded",
            Happened::Sent => "sent",
            Happened::Moved => "moved",
            Happened::Deleted => "deleted",
            Happened::Downloaded => "downloaded",
            Happened::Updated => "updated",
            Happened::Placed => "placed",
            Happened::Removed => "removed",
        }
    }

    fn from_name(name: &str) -> Option<Self> {
        [
            Happened::Uploaded,
            Happened::Sent,
            Happened::Moved,
            Happened::Deleted,
            Happened::Downloaded,
            Happened::Updated,
            Happened::Placed,
            Happened::Removed,
        ]
        .into_iter()
        .find(|kind| kind.name() == name)
    }
}

/// One entry of the activity.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
pub struct Activity {
    /// Seconds since 1970.
    pub at: i64,
    pub kind: Happened,
    /// Relative to the sync folder.
    pub path: String,
    pub document: Option<String>,
}

/// How many entries the activity keeps.
const ACTIVITY: i64 = 200;

pub struct Store {
    db: Connection,
}

impl Store {
    /// Opens the base at `file`, creating it, or rebuilding it if it was made by another version.
    pub fn open(file: &Path) -> rusqlite::Result<Self> {
        let db = Connection::open(file)?;
        db.pragma_update(None, "journal_mode", "WAL")?;
        db.pragma_update(None, "synchronous", "NORMAL")?;
        let version: i64 = db.pragma_query_value(None, "user_version", |row| row.get(0))?;
        // Version 3 lacked the document of an upload that is a new version, version 4 the
        // reason of a refused one and the activity.
        if version == 3 || version == 4 {
            if version == 3 {
                db.execute_batch("ALTER TABLE uploads ADD COLUMN document TEXT")?;
            }
            db.execute_batch(
                "ALTER TABLE uploads ADD COLUMN code TEXT;
                 CREATE TABLE activity (id INTEGER PRIMARY KEY, at INTEGER NOT NULL,
                     kind TEXT NOT NULL, path TEXT NOT NULL, document TEXT);",
            )?;
            db.pragma_update(None, "user_version", VERSION)?;
        } else if version != VERSION {
            db.execute_batch(
                "DROP TABLE IF EXISTS names; DROP TABLE IF EXISTS folders;
                 DROP TABLE IF EXISTS uploads; DROP TABLE IF EXISTS journal;
                 DROP TABLE IF EXISTS meta; DROP TABLE IF EXISTS activity;",
            )?;
            db.execute_batch(SCHEMA)?;
            db.pragma_update(None, "user_version", VERSION)?;
        }
        Ok(Self { db })
    }

    pub fn meta(&self, key: &str) -> rusqlite::Result<Option<String>> {
        self.db
            .query_row("SELECT value FROM meta WHERE key = ?1", [key], |row| {
                row.get(0)
            })
            .optional()
    }

    pub fn set_meta(&self, key: &str, value: &str) -> rusqlite::Result<()> {
        self.db.execute(
            "INSERT INTO meta (key, value) VALUES (?1, ?2)
             ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            [key, value],
        )?;
        Ok(())
    }

    pub fn remove_meta(&self, key: &str) -> rusqlite::Result<()> {
        self.db.execute("DELETE FROM meta WHERE key = ?1", [key])?;
        Ok(())
    }

    /// A list kept in meta, e.g. the documents a round should try again; empty if unset.
    pub fn list(&self, key: &str) -> rusqlite::Result<Vec<String>> {
        Ok(self
            .meta(key)?
            .and_then(|value| serde_json::from_str(&value).ok())
            .unwrap_or_default())
    }

    pub fn set_list(&self, key: &str, items: &[String]) -> rusqlite::Result<()> {
        self.set_meta(
            key,
            &serde_json::to_string(items).expect("strings serialize"),
        )
    }

    /// Forgets everything; the next sync starts over as a first sync.
    pub fn clear(&self) -> rusqlite::Result<()> {
        self.db.execute_batch(
            "DELETE FROM names; DELETE FROM folders; DELETE FROM uploads;
             DELETE FROM journal; DELETE FROM meta; DELETE FROM activity;",
        )
    }

    pub fn put_folder(&self, id: &str, path: &str, identity: &str) -> rusqlite::Result<()> {
        self.db.execute(
            "INSERT INTO folders (id, path, identity) VALUES (?1, ?2, ?3)
             ON CONFLICT (id) DO UPDATE SET path = excluded.path, identity = excluded.identity",
            [id, path, identity],
        )?;
        Ok(())
    }

    /// Records a document's names together, so the base never holds only some of them.
    pub fn put_names(&mut self, names: &[Name]) -> rusqlite::Result<()> {
        let transaction = self.db.transaction()?;
        for name in names {
            transaction.execute(
                "INSERT INTO names (path, document, folder, identity, size, modified, sha256, revision)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)
                 ON CONFLICT (path) DO UPDATE SET document = excluded.document,
                     folder = excluded.folder, identity = excluded.identity, size = excluded.size,
                     modified = excluded.modified, sha256 = excluded.sha256,
                     revision = excluded.revision",
                params![
                    name.path, name.document, name.folder, name.identity, name.size,
                    name.modified, name.sha256, name.revision
                ],
            )?;
        }
        transaction.commit()
    }

    pub fn names_of(&self, document: &str) -> rusqlite::Result<Vec<Name>> {
        let mut statement = self.db.prepare(
            "SELECT path, document, folder, identity, size, modified, sha256, revision
             FROM names WHERE document = ?1 ORDER BY path",
        )?;
        let rows = statement.query_map([document], |row| {
            Ok(Name {
                path: row.get(0)?,
                document: row.get(1)?,
                folder: row.get(2)?,
                identity: row.get(3)?,
                size: row.get(4)?,
                modified: row.get(5)?,
                sha256: row.get(6)?,
                revision: row.get(7)?,
            })
        })?;
        rows.collect()
    }

    /// Replaces a document's names with `names` (none: it is gone), in one transaction.
    pub fn replace_names(&mut self, document: &str, names: &[Name]) -> rusqlite::Result<()> {
        let transaction = self.db.transaction()?;
        transaction.execute("DELETE FROM names WHERE document = ?1", [document])?;
        for name in names {
            transaction.execute(
                "INSERT INTO names (path, document, folder, identity, size, modified, sha256, revision)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
                params![
                    name.path, name.document, name.folder, name.identity, name.size,
                    name.modified, name.sha256, name.revision
                ],
            )?;
        }
        transaction.commit()
    }

    /// The document whose name `path` is, compared as the case-insensitive file systems of
    /// macOS and Windows do.
    pub fn document_at(&self, path: &str) -> rusqlite::Result<Option<String>> {
        self.db
            .query_row(
                "SELECT document FROM names WHERE lower(path) = lower(?1)",
                [path],
                |row| row.get(0),
            )
            .optional()
    }

    /// Every name, e.g. to compare the whole disk with the base.
    pub fn all_names(&self) -> rusqlite::Result<Vec<Name>> {
        let mut statement = self.db.prepare(
            "SELECT path, document, folder, identity, size, modified, sha256, revision FROM names",
        )?;
        let rows = statement.query_map([], |row| {
            Ok(Name {
                path: row.get(0)?,
                document: row.get(1)?,
                folder: row.get(2)?,
                identity: row.get(3)?,
                size: row.get(4)?,
                modified: row.get(5)?,
                sha256: row.get(6)?,
                revision: row.get(7)?,
            })
        })?;
        rows.collect()
    }

    /// Every server folder: ID, relative path, and the identity of its directory.
    pub fn folder_rows(&self) -> rusqlite::Result<Vec<(String, String, String)>> {
        let mut statement = self.db.prepare("SELECT id, path, identity FROM folders")?;
        let rows = statement.query_map([], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))?;
        rows.collect()
    }

    /// The server folders with their relative paths.
    pub fn folders(&self) -> rusqlite::Result<std::collections::HashMap<String, String>> {
        let mut statement = self.db.prepare("SELECT id, path FROM folders")?;
        let rows = statement.query_map([], |row| Ok((row.get(0)?, row.get(1)?)))?;
        rows.collect()
    }

    pub fn remove_folder(&self, id: &str) -> rusqlite::Result<()> {
        self.db.execute("DELETE FROM folders WHERE id = ?1", [id])?;
        Ok(())
    }

    /// A directory was renamed: every folder and name below `old` now lies below `new`.
    pub fn move_prefix(&mut self, old: &str, new: &str) -> rusqlite::Result<()> {
        let transaction = self.db.transaction()?;
        for table in ["folders", "names"] {
            transaction.execute(
                &format!(
                    "UPDATE {table} SET path = ?2 || substr(path, length(?1) + 1)
                     WHERE path = ?1 OR substr(path, 1, length(?1) + 1) = ?1 || '/'"
                ),
                [old, new],
            )?;
        }
        transaction.commit()
    }

    pub fn put_upload(&self, upload: &Upload) -> rusqlite::Result<()> {
        self.db.execute(
            "INSERT INTO uploads (path, upload_id, state, identity, size, modified, sha256, started,
                                  document, code)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)
             ON CONFLICT (path) DO UPDATE SET upload_id = excluded.upload_id,
                 state = excluded.state, identity = excluded.identity, size = excluded.size,
                 modified = excluded.modified, sha256 = excluded.sha256,
                 started = excluded.started, document = excluded.document, code = excluded.code",
            params![
                upload.path, upload.upload_id, upload.state.name(), upload.identity, upload.size,
                upload.modified, upload.sha256, upload.started, upload.document, upload.code
            ],
        )?;
        Ok(())
    }

    pub fn uploads(&self) -> rusqlite::Result<Vec<Upload>> {
        let mut statement = self.db.prepare(
            "SELECT path, upload_id, state, identity, size, modified, sha256, started, document,
                    code
             FROM uploads ORDER BY path",
        )?;
        let rows = statement.query_map([], |row| {
            let state: String = row.get(2)?;
            Ok(Upload {
                path: row.get(0)?,
                upload_id: row.get(1)?,
                state: if state == "rejected" {
                    UploadState::Rejected
                } else {
                    UploadState::Pending
                },
                identity: row.get(3)?,
                size: row.get(4)?,
                modified: row.get(5)?,
                sha256: row.get(6)?,
                started: row.get(7)?,
                document: row.get(8)?,
                code: row.get(9)?,
            })
        })?;
        rows.collect()
    }

    pub fn remove_upload(&self, path: &str) -> rusqlite::Result<()> {
        self.db
            .execute("DELETE FROM uploads WHERE path = ?1", [path])?;
        Ok(())
    }

    /// Adds an entry to the activity; the oldest beyond the last 200 go.
    pub fn record(
        &self,
        kind: Happened,
        path: &str,
        document: Option<&str>,
    ) -> rusqlite::Result<()> {
        self.db.execute(
            "INSERT INTO activity (at, kind, path, document) VALUES (?1, ?2, ?3, ?4)",
            params![crate::first_sync::now(), kind.name(), path, document],
        )?;
        self.db.execute(
            "DELETE FROM activity WHERE id <= (SELECT id FROM activity ORDER BY id DESC
                                               LIMIT 1 OFFSET ?1)",
            [ACTIVITY],
        )?;
        Ok(())
    }

    /// The activity, newest first.
    pub fn activity(&self) -> rusqlite::Result<Vec<Activity>> {
        let mut statement = self
            .db
            .prepare("SELECT at, kind, path, document FROM activity ORDER BY id DESC")?;
        let rows = statement.query_map([], |row| {
            let kind: String = row.get(1)?;
            Ok((row.get(0)?, kind, row.get(2)?, row.get(3)?))
        })?;
        let mut entries = Vec::new();
        for row in rows {
            let (at, kind, path, document) = row?;
            if let Some(kind) = Happened::from_name(&kind) {
                entries.push(Activity {
                    at,
                    kind,
                    path,
                    document,
                });
            }
        }
        Ok(entries)
    }

    /// How many documents and names the base holds.
    pub fn counts(&self) -> rusqlite::Result<(i64, i64)> {
        self.db.query_row(
            "SELECT count(DISTINCT document), count(*) FROM names",
            [],
            |row| Ok((row.get(0)?, row.get(1)?)),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn name(path: &str, document: &str) -> Name {
        Name {
            path: path.into(),
            document: document.into(),
            folder: None,
            identity: "1:2".into(),
            size: 3,
            modified: 4,
            sha256: "ab".into(),
            revision: 1,
        }
    }

    #[test]
    fn keeps_names_and_meta_across_opening_again() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("documents.sqlite");
        {
            let mut store = Store::open(&file).unwrap();
            store
                .put_names(&[
                    name("Haus/a.pdf", "d1"),
                    name("Steuer/a.pdf", "d1"),
                    name("b.pdf", "d2"),
                ])
                .unwrap();
            store.set_meta("change", "42").unwrap();
        }
        let store = Store::open(&file).unwrap();
        assert_eq!(store.counts().unwrap(), (2, 3));
        assert_eq!(store.names_of("d1").unwrap().len(), 2);
        assert_eq!(store.meta("change").unwrap().as_deref(), Some("42"));

        store.clear().unwrap();
        assert_eq!(store.counts().unwrap(), (0, 0));
        assert_eq!(store.meta("change").unwrap(), None);
    }

    #[test]
    fn a_base_of_version_3_or_4_is_kept() {
        for (version, drop) in [(3, "ALTER TABLE uploads DROP COLUMN document;"), (4, "")] {
            let dir = tempfile::tempdir().unwrap();
            let file = dir.path().join("documents.sqlite");
            {
                let mut store = Store::open(&file).unwrap();
                store.put_names(&[name("b.pdf", "d2")]).unwrap();
                store
                    .db
                    .execute_batch(&format!(
                        "DROP TABLE activity; ALTER TABLE uploads DROP COLUMN code; {drop}
                         PRAGMA user_version = {version};"
                    ))
                    .unwrap();
            }
            let store = Store::open(&file).unwrap();
            assert_eq!(store.counts().unwrap(), (1, 1));
            assert_eq!(store.uploads().unwrap(), vec![]);
            store.record(Happened::Moved, "b.pdf", Some("d2")).unwrap();
            assert_eq!(store.activity().unwrap().len(), 1);
        }
    }

    #[test]
    fn the_activity_keeps_the_newest_200() {
        let dir = tempfile::tempdir().unwrap();
        let store = Store::open(&dir.path().join("documents.sqlite")).unwrap();
        for index in 0..205 {
            store
                .record(Happened::Uploaded, &format!("{index}.pdf"), None)
                .unwrap();
        }
        let activity = store.activity().unwrap();
        assert_eq!(activity.len(), 200);
        assert_eq!(activity[0].path, "204.pdf");
        assert_eq!(activity[199].path, "5.pdf");
    }
}
