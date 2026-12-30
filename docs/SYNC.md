# How the desktop app synchronizes

The sync of the desktop app in pseudocode, readable without programming
knowledge. It is the design for `desktop/src-tauri/crates/sync`. Implemented
so far: the base of section 1 (`state.rs`), the checks and the first sync of
section 2 (`setup.rs`, `first_sync.rs`, `crates/platform`), and the server's
changes of sections 4 to 6 (`pull.rs`); the rest describes the plan, not the
code. Which user action has which
effect is decided in [ARCHITECTURE.md](ARCHITECTURE.md), section 6.4; this
document describes how the app gets there.

Terms used below:

- **Sync folder**: one of the two local folders the user chose, one for
  documents and one for photos. Each is synchronized on its own.
- **Name**: one file name in the sync folder. A document has one name per
  folder it is filed in; all its names are hard links to the same file.
- **Base**: how a sync folder and the server looked at the end of the last
  successful sync, kept in a small database per sync folder. It is the app's
  memory, never the truth: the truth is the disk and the server.
- **Round**: one pass that compares disk, base, and server, and makes them
  agree.
- **Job**: one change the round decided on, either *up* (tell the server
  about something the user did) or *down* (bring a change of the server onto
  the disk).

---

## 1. What the app remembers

```text
One SQLite database per sync folder, in the app's data directory –
never inside the sync folder, where it could be copied, backed up, or deleted
with it.

names       one row per file name, as at the end of the last sync:
                path            relative to the sync folder
                document        the document's ID
                folder          the server folder it stands for
                                (none: the root or the inbox folder)
                file identity   device and inode (Windows: the NTFS file index);
                                names of one document share it (hard links),
                                and it survives renaming and moving
                size, modification time, SHA-256
                revision        the document's revision on the server

folders     one row per directory, as at the end of the last sync:
                server folder ID, path, directory identity

uploads     files sent to the server that have no document yet:
                upload ID, path, SHA-256, when it started

journal     jobs begun but not yet finished (section 7)

meta        where the server's change feed continues; the server and
                account the base belongs to; the inbox folder's name (kept
                when the library's language changes); the documents and
                folders a round should try again; the last file system
                event ID (macOS)
```

The database is disposable. If it is lost or does not match the disk, the app
rebuilds it from the server and the files: every file also carries its
document ID in its metadata (extended attribute `com.paperlark.id` on macOS,
`user.paperlark.id` on Linux, Alternate Data Stream `paperlark.id` on
Windows), which names the document; the server supplies the rest.

## 2. Setting up a sync folder

```text
WHEN the user chooses a folder for documents or for photos:

    REJECT it, with the reason, if
        - hard links do not work there
        - it is inside a cloud sync folder (Dropbox, OneDrive, iCloud Drive,
          Google Drive, …) or on a network share (events are unreliable there)
        - it holds files without a Paperlark document ID
          (it must be empty, or hold files synchronized before, e.g. after
           reinstalling the app or moving to a new computer)
        - it is inside the other sync folder, or the other one is inside it

    FIRST SYNC, at once after the folder is chosen or the user signs in, and
    in every round for a chosen folder not synchronized for this account yet
    (a failed one is simply tried again):
        files with a document ID   → taken over as that document
                                     (no upload; checked like any name, section 6)
        GET /api/snapshot          → create every directory, then download every
                                     document once (four at a time) and link its
                                     other names; a photo gets the day it was
                                     taken as its modification time
        both folders:              → create the inbox folder, named in the
                                     library's language ("Eingang", "Inbox")
        base = what is now on disk; remember where the change feed continues
```

## 3. When a round runs

The app never takes an event literally. "File X was renamed" only means
"look at X": the round reads the disk as it is now. Merged, repeated, or
reordered events are therefore harmless; only events that are missing
entirely need care.

```text
A round runs for the paths and documents that may have changed:

    file system event          → that path (after 1–2 s of quiet, so a program
                                 that is still saving has finished)
    server change              → the documents and folders the change feed names
                                 (the app asks the feed every 10 seconds; while
                                  the server can't be reached, the wait doubles
                                  up to a minute)

A round runs for a whole subtree or sync folder, the SCAN:

    at start                   macOS: ask for all events since the saved event ID;
                               only if the system can no longer tell, scan all.
                               Windows, Linux: scan all.
    the system lost events     macOS: an event flagged MustScanSubDirs
                                      → scan that subtree
                               Linux: IN_Q_OVERFLOW → scan all
                               Windows: the change buffer overflowed → scan all
    a new directory appeared   → scan it once watching it has begun
                                 (files may have arrived before the watch)
    after sleep, or when the folder's volume comes back
                               → scan all
    every hour                 → scan all, as a safety net
    watching fails             (e.g. Linux's limit of watched directories)
                               → scan all every few minutes instead, and say so

    The sync folder is gone or unreachable, or the root was moved (macOS:
    RootChanged) → PAUSE, show it under Status; nothing is changed or deleted
    until it is back.
```

A scan is cheap: it reads directories and compares size, modification time,
and identity of each file with the base; it computes SHA-256 only where these
differ.

## 4. A round

```text
   The base belongs to one server and account. After signing in elsewhere,
   or signing out, the app does not compare: the folder waits for a new
   first sync (its files stay).

1. READ THE SERVER
       changes = GET /api/changes?since=<saved position>, page by page,
       and the documents and folders to try again (below)
       details of all of them: POST /api/sync/details, in pages of 500
       (documents: names per folder, revision, SHA-256, library, inbox flag,
        capture day; folders: path, library)

2. READ THE DISK, for the paths of this round
       skip ignored names: .DS_Store, Thumbs.db, desktop.ini, ~$ lock files,
           *.tmp, *.part, and names starting with a dot
       for each directory: identity, path
       for each file: identity, size, modification time, document ID from its
           metadata; SHA-256 if size or time differ from the base
       a path in the base but not on disk: GONE – a deletion only if this round
           comes from an event for that path (section 6)

3. MATCH every file to a document
       document ID in its metadata          → that document
       otherwise identity known in the base → that document
                                              (a program dropped the ID)
       otherwise a base name at the same path whose file is gone
                                            → that document
                                              (a program saved by replacing the file)
       otherwise                            → a NEW FILE

4. DECIDE, folders first (section 5), then documents (section 6)

5. ORDER the jobs
       folder jobs before document jobs
       new folders parents first, deleted folders children first
       a job that needs a folder the server does not know yet waits for the
           job creating it, and then uses its ID
       up before down, so the user's change reaches the server before the
           server's view of the same thing is applied

6. EXECUTE them one by one (section 7); downloads run four at a time first
       the server can't be reached → stop; the next round does it all again
       another error (damaged download, full disk, a locked file) → only this
           document waits; it is tried again next round, the others go on
       then save where the change feed continues, and what to try again:
           documents that failed, documents and folders whose place is taken
           by something Paperlark doesn't know (see sections 5 and 6)
```

## 5. Folders

```text
FOR each directory and server folder of this round:

    directory new (identity unknown), server does not know it:
        POST /api/folders (name, parent, library of this sync folder)
        – the server's folder matching then files documents into it; they
          arrive in a later round as changes of the server

    directory with a known identity at another path (renamed or moved):
        PATCH /api/folders/{id} (name, parent)
        – ONE change of the folder; the files inside it keep their names and
          are not moved one by one

    directory gone, and an event reported it:
        DELETE /api/folders/{id}
        – ONE deletion of the folder; no file inside it is deleted on its own:
          the server drops the folder's memberships and puts documents without
          another folder into its trash
        – the app does not ask: the server's trash keeps everything

    directory gone without an event:
        create it again; its files follow as missing names (section 6)

    server folder new          → create the directory
    server folder renamed or moved
                               → rename or move the directory, so the hard links
                                 inside stay as they are; if a directory
                                 Paperlark doesn't know has the new name, the
                                 folder and its subfolders stay where they are
                                 until the name is free
    server folder deleted      → its documents arrive as changes of their own;
                                 remove the directory once it is empty
                                 (ignored files such as .DS_Store do not count)

    The inbox folder is not a server folder: it stands for the inbox flag.
    If the user deletes or renames it, the app creates it again.
```

## 6. Documents

```text
FOR each NEW FILE (no document matched):

    a document elsewhere has the same name and the same content (a copy):
        replace the file by a hard link to that document's file
        PUT /api/documents/{id}/folders/{folder}            (filed by hand)

    OTHERWISE upload it:
        where it lies decides the target:
            documents folder: a folder → that folder
                              the inbox folder → the inbox (Paperlark names
                                  and files it)
                              the root → no folder
            photos folder:    a folder → that folder (a date folder YYYY/YYYY-MM
                                  sets the capture month)
                              the inbox folder → the inbox (the server puts it
                                  into its date folder by the capture day; it
                                  keeps its name)
                              the root → no folder
        the server already has this content (by SHA-256) → register it without
            sending the bytes                               (server addition)
        otherwise POST /api/uploads?filename=…&library=…&folder=…|inbox=true
                      &modified_at=<the file's modification time>
        remember it in uploads, so the next round does not send it again
        GET /api/uploads/{id} until it has a document or failed:
            a document  → write its ID to the file; the base gets the name;
                          the server's renaming and filing arrive as changes
            failed      → leave the file where it is; list it under Status as
                          not supported; upload it again only once it changes

FOR each KNOWN DOCUMENT, compare its names on disk (DISK), in the base (BASE),
and on the server (SERVER):

  ─── the user changed something (DISK differs from BASE) ───

    content changed (SHA-256 differs from the base, or its names no longer
    share one file because a program saved by replacing it):
        POST /api/uploads?document_id=…&expected_revision=<base revision>
        link all its other names to the new file
        the server reports another revision: upload anyway – the version that
            reaches the server last wins (section 6.4), and that is this one

    a name gone, and an event reported it:
        other names left → DELETE /api/documents/{id}/folders/{folder}
                           (the membership becomes rejected)
        it was the last  → DELETE /api/documents/{id}  (into the server's trash)

    a name gone without an event (the app was not running, events were lost,
    the folder was unreachable):
        NOT a deletion: create it again (as a change of the server below)

    a name new, while one in the same directory is gone, same file:
        RENAMED      → PATCH /api/documents/{id} {filename}
                       (it is renamed in all folders; a taken name gets " (2)")
    a name new in another directory, while the old one is gone:
        MOVED        → DELETE …/folders/{old}  (rejected there)
                       PUT    …/folders/{new}  (filed by hand there)
    a name new in another directory, the old one still there:
        FILED ALSO   → PUT …/folders/{new}
    a name new on the other side (documents ↔ photos):
        not an image but moved to photos → put it back; say why
        otherwise    → PATCH /api/documents/{id} {library}, then file it there
    a photo moved into a date folder of another month:
        PUT …/folders/{new} – the server corrects the capture day itself
    a name new in the inbox folder:
        nothing; the inbox is for new files only
    the directory is new → its folder job comes first (section 4, step 5)

  ─── the server changed something (SERVER differs from BASE) ───

    new content     → download into the app's temporary folder, then replace
                      every name with a hard link to it (new link first, old
                      name after: never a moment without the file)
    a name's place is taken by a file Paperlark doesn't know
                    → leave it; no download while every place is taken; try
                      again each round, shown under Status
    a name renamed  → rename the file (it keeps its identity and links)
    a name new      → create a hard link to the document's file
    a name gone     → remove that name
    deleted         → remove all its names
    restored        → create its names again
    every name the app creates gets the document ID in its metadata

  ─── both changed ───

    deleted locally, new content on the server  → the edit wins: create it again
    new content locally, deleted on the server  → the edit wins: uploading the
                                                  new version restores it
    new content on both                         → upload: this one arrives last
    renamed on both                             → the local name: it arrives last
    a name the server takes is in use           → the server adds " (2)";
                                                  the app renames the file to match
```

## 7. Executing safely

```text
FOR each job:
    1. write it to the journal, with an idempotency key
    2. do it – on the server, or on the disk
    3. in ONE transaction: update the base, remove the job from the journal

    The app's own changes on disk raise file system events too. Since step 3
    already wrote the new state into the base, the round they trigger finds
    disk and base equal and does nothing.

    Downloads go into a temporary folder of the app on the same volume first
    and are only then linked into place, so no half-written file ever
    appears under a document's name.

Changes of the server need no journal: a round compares what the server
wants with the base and the disk, and the position in the change feed moves
on only after the round; a round cut off is simply done again.

AT START, for each job still in the journal:
    up   → send it again with the same idempotency key; the server does it at
           most once
    down → look at the disk; finish the missing steps
```

## 8. What the server still needs

- **Registering an upload by its SHA-256** when the server already has the
  content, so copies and reinstalls do not send the bytes again.
- **An `Idempotency-Key` header** for changing requests, stored per device
  session, so a job repeated after a crash takes effect only once.

Already there: `POST /api/sync/details` returns the rows of the documents
(deleted ones with `deleted: true`) and folders a page of changes named, in
the shape of the snapshot's rows; `GET /api/uploads/{id}` names the document
once the pipeline has created it; filing a photo into a date folder of
another month corrects its capture day.

## 9. Not covered yet

- Conflicts are resolved by the rules above, without asking; there is no
  version history (section 6.4).
- Selective sync (only some folders on this computer) and placeholders that
  download on demand are not planned.
