# How the desktop app synchronizes

The sync of the desktop app in pseudocode, readable without programming
knowledge. It is the design for `desktop/src-tauri/crates/sync`. Implemented
so far: the base of section 1 (`state.rs`), the checks and the first sync of
section 2 (`setup.rs`, `first_sync.rs`, `crates/platform`), the rounds of
section 3 (the app's `src/sync.rs` and `src/watch.rs`), and of section 4 the
check, the scan, matching, settling, and the comparison of sections 5 and 6
(`local.rs`) as well as the server's changes (`pull.rs`), which leave alone
what the user changed. The user's changes are shown under Status, not sent to
the server yet; the rest describes the plan, not the code. Which user action has which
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
- **Round**: one pass that scans the disk, reads the server's changes,
  compares both with the base, and makes them agree.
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
                folders a round should try again; the sync folder's own
                identity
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

File system events carry no meaning. An event only says "something changed,
look soon"; it never says what changed or where. What changed, a round finds
out by scanning the whole sync folder and comparing. Lost, merged, repeated,
or reordered events can therefore never cause a wrong result, at most a later
one.

```text
A round runs
    every 10 seconds           for the server's changes (while the server can't
                               be reached, the wait doubles up to a minute)
    after a file system event  once the folders were quiet for 2 seconds
    every 5 minutes            as the safety net for missed events and for
                               systems where watching fails
    at start, after signing in, after a folder was chosen

A round scans the sync folders after a file system event, every 5 minutes, at
start, while a change has not settled, and whenever the server has changes:
those must not overwrite what the user just did. A round with nothing new on
either side scans nothing.

Rounds never overlap; one wanted while another runs is skipped, and the next
round, at most 10 seconds later, picks up what it was for.
```

A full scan reads each directory and each file's identity, size, and
modification time; it reads a file's document ID from its metadata and
computes its SHA-256 only where these differ from the base. Measured on a
Mac with an SSD: about 0.4 seconds for 100,000 files. That is why the app
scans everything after activity, but not every 10 seconds.

## 4. A round

The round compares three states of every document and folder:

- **BASE**: what disk and server agreed on after the last round.
- **LOCAL**: what the disk holds now, from a full scan of both sync folders.
- **REMOTE**: what the server holds now, from its change feed.

LOCAL differs from BASE: the user changed something. REMOTE differs from
BASE: the server changed something. Both: a conflict, decided by one table
(section 6). Nothing else decides; there are no special cases for how a
change came about.

```text
1. CHECK each sync folder
       signed in elsewhere, or signed out → this folder waits for a new
           first sync (its files stay)
       the folder is gone or unreachable, or another directory stands in its
           place (its identity differs from the one remembered at the first
           sync, e.g. restored from a backup)
           → PAUSE this folder, say so under Status; nothing is read, written,
             or deleted. Choosing a replaced folder again starts a first sync.

2. SCAN both sync folders completely → LOCAL
       skip ignored names: .DS_Store, Thumbs.db, desktop.ini, ~$ lock files,
           *.tmp, *.part, and names starting with a dot
       paths in one Unicode form (NFC), as the server has them;
       modification times in nanoseconds
       a directory that can't be read → UNKNOWN, with everything inside

3. READ THE SERVER → REMOTE
       changes = GET /api/changes?since=<saved position>, page by page,
       and the documents and folders to try again (below)
       details of all of them: POST /api/sync/details, in pages of 500

4. MATCH every file to a document, the first rule that applies:
       a. its document ID in its metadata names a document, and it is that
          document's file (its identity is one of the document's in the base,
          or it lies at one of the document's places)
                                                    → that document
       b. its document ID names a document, but it is another file elsewhere:
          decided last (below)
       c. no ID, but identity, size, and modification time equal a base name's
                                                    → that document
                                                      (a program dropped the ID)
       d. at the path of a base name                → that document, new content
                                                      (a program saved by replacing the
                                                       file, with or without the ID;
                                                       as with other sync clients, the
                                                       same place is the same file)
       e. otherwise: decided last
       Last, for the files b and e left:
          the same file (identity) as one matched to a document, i.e. another
          name of it                                → that document
          carrying the ID of a document another file is
                                                    → a COPY: a new file
          carrying the ID of a document no file is  → that document (its file
                                                      got a new identity, e.g.
                                                      moved to another volume
                                                      and back)
          otherwise                                 → a NEW FILE
   Identity alone never matches: a file system may give a deleted file's
   identity to a new one.
   Both sync folders are matched together, so a document moved from the
   documents folder into the photos folder is found there, not taken for
   deleted.

5. SETTLE: a local change counts only once two scans in a row, at least 2
   seconds apart, saw it the same. A change seen for the first time, or
   different from the last scan, makes the document UNKNOWN for this round,
   and the next round follows in 2 seconds.
       This is what keeps a program in the middle of saving, a download still
       being written, or a file renamed between reading the directory and
       reading the file from being taken for a deletion or a new document.
       A file that never stops changing (a growing log) simply waits.

6. DECIDE per folder (section 5), then per document (section 6)
       UNKNOWN is never absent: a document or folder that is UNKNOWN, or has
       a name in an UNKNOWN directory, is left out of this round in BOTH
       directions; nothing about it is uploaded, downloaded, or deleted.

7. ORDER the jobs
       folder jobs before document jobs
       new folders parents first, deleted folders children first
       a job that needs a folder the server does not know yet waits for the
           job creating it, and then uses its ID

8. EXECUTE them (section 7); downloads run four at a time
       the server can't be reached → stop; the next round does it all again
       another error (damaged download, full disk, a locked file) → only this
           document waits; it is tried again next round, the others go on
       then save where the change feed continues, and what to try again
```

## 5. Folders

A folder is compared like a document, by its path in BASE, LOCAL, and REMOTE.
A directory in LOCAL is the base folder whose identity it has, if that
folder's path is gone from the disk and the directory holds at least one of
the folder's documents, or both are empty (identity alone never matches).

```text
                          LOCAL vs BASE        REMOTE vs BASE      → job
    new                   directory new         –                   POST /api/folders
                                                                    (name, parent, library)
    renamed or moved      other path            –                   PATCH /api/folders/{id}
    deleted               gone                  –                   DELETE /api/folders/{id}
    new on the server     –                     new                 create the directory
    renamed on the server –                     other path          rename the directory
    deleted on the server –                     gone                its documents arrive as
                                                                    changes; remove the
                                                                    directory once empty
    both renamed          other path            other path          the local path: it
                                                                    reaches the server last
    renamed locally,      other path            gone                create it again under
      deleted on server                                             the local path
    deleted locally,      gone                  other path          delete it
      renamed on server

Renaming or deleting a directory is ONE folder job: the files inside keep their
names and are not moved or deleted one by one. The server drops a deleted
folder's memberships and puts documents without another folder into its trash;
the app does not ask, the trash keeps everything.

A directory Paperlark doesn't know at the place of a server folder: the folder
and its subfolders stay where they are until the place is free, tried again
each round and shown under Status.

The inbox folder is not a server folder: it stands for the inbox flag. If the
user deletes or renames it, the app creates it again.
```

## 6. Documents

A document's state is the same on all three sides:

```text
    exists          yes or no
    content         SHA-256; locally, if a program saved one name by replacing
                    its file so the names no longer share one, the content
                    that differs from the base
    names           the set of its paths, e.g. {Haus/a.pdf, Steuer/a.pdf};
                    each path stands for a folder (the directory) and the
                    filename (the last part); a document has one filename in
                    all its folders
    library         documents or photos (which sync folder its names are in)
```

Comparing **sets of names** replaces any guessing which name moved where: a
rename, a move, filing also, and removing one name all show up as names
added and names removed.

```text
THE USER'S CHANGES (LOCAL differs from BASE, REMOTE equals BASE):

    no name left anywhere              → DELETE /api/documents/{id}
                                         (into the server's trash)
    ALL documents of a sync folder gone, the folder itself still there
                                       → ask first: "Delete on the server" or
                                         "Restore"; the only question the
                                         sync asks
    content differs                    → POST /api/uploads?document_id=…
                                         &expected_revision=<base revision>;
                                         then link all its names to the new file
    filename differs                   → PATCH /api/documents/{id} {filename}
                                         (a taken name gets " (2)")
    a folder removed from its names    → DELETE …/folders/{folder}  (rejected)
    a folder added to its names        → PUT …/folders/{folder}  (filed by hand)
                                         – the inbox folder: nothing; the inbox
                                           is for new files only
                                         – a date folder of another month:
                                           the server corrects the capture day
    names now in the other sync folder → PATCH /api/documents/{id} {library},
                                         then file it there; not an image but
                                         moved to photos → put it back, say why

THE SERVER'S CHANGES (REMOTE differs from BASE, LOCAL equals BASE):

    deleted                            → remove all its names
    restored or new                    → download, create its names
    content differs                    → download into the app's temporary
                                         folder, then replace every name with
                                         a hard link to it (new link first, old
                                         name after: never a moment without
                                         the file)
    names differ                       → rename, link, or remove names to match
    a place is taken by a file Paperlark doesn't know
                                       → leave it; try again each round, shown
                                         under Status
    every name the app creates gets the document ID in its metadata

BOTH CHANGED, one table:

    content: local edit, server edit   → upload: this one reaches the server
                                         last and wins (ARCHITECTURE.md, 6.4)
    content: local edit, server delete → upload: the edit wins and restores it
    content: local delete, server edit → download: the edit wins
    names: merged name by name – a name added on either side is added, a
           name removed on either side is removed; the filename changed on
           both → the local one, it reaches the server last

NEW FILES (no document matched in step 4):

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
