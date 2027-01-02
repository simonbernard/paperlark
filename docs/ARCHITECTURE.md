# Architecture: Paperlark

> Architecture draft for an AI-assisted home archive of documents and photos.
> The section "Current state" describes what is implemented; all other
> sections describe the target or explicitly open decisions.
> [PIPELINE.md](PIPELINE.md) describes file processing step by step.

## 1. Goals and principles

Documents and photos enter background processing through web upload or a
cross-platform app (macOS, Windows, Linux) and are indexed and made
searchable. The app synchronizes a local folder and offers quick search via a
global keyboard shortcut. The folder structure belongs to the user; Paperlark
sorts what arrives through the inbox into the user's folders without imposing
a structure of its own (section 6). Photos live in a media library ordered by date. Full-text and
semantic search as well as questions with verifiable sources are planned.

- **Home first:** Docker Compose, PostgreSQL, and optionally local models; no
  mandatory external search or additional queue.
- **Preserve original bytes:** Contents stored in the hash archive are
  immutable. Incoming files are removed from the upload area only after
  successful, verified archiving. A user edit replaces the current content;
  version history is not planned.
- **Capture generically, search specifically later:** Indexing should not
  require a complete list of future questions or categories.
- **Folders are questions:** A folder's name describes what belongs in it.
  Every document lives in exactly one place, like a file on a disk. Paperlark
  sorts what arrives through the inbox into the folder that fits, suggests
  folders for the rest, and learns from where the user files and moves
  documents. Paperlark does not name
  folders and imposes no taxonomy; this also removes any need to translate
  folder names.
- **Automate, but invent nothing unchecked:** Every automatic placement has a
  reason and can be corrected by moving the document; errors and uncertainty
  are visible.
- **Reproducibility:** Derived data carries provenance and version and can be
  regenerated. Model responses and document contents are untrusted input, not
  instructions to the system.
- **Folders are not access rights.** Access control must be handled
  separately.

## 2. Current state

The current state is an authenticated local development stack, not a
production-ready application:

- Compose starts proxy, FastAPI app, PostgreSQL, and worker; an Ollama profile
  is optional. The proxy is bound to `localhost`. API and worker use the same
  backend image with different start commands.
- The API runs Alembic migrations at startup; the worker waits for the
  current schema. PostgreSQL serves as job queue with leases, limited retries,
  and resumption.
- One installation hosts several tenants, each with a separate library (for
  example one per family); PostgreSQL row-level security and separate data
  directories keep them apart (section 4.3). While no user exists, the first
  visit to the interface names the tenant and creates the first account; this
  setup is deliberately unprotected. Further tenants are created with
  `python -m paperlark.tenants create SLUG [--name NAME]`, and their first
  users with `python -m paperlark.users create SLUG EMAIL` (run in the app
  container). Each user has a password and access to their tenant's entire
  library. There are no roles: every user invites others with single-use,
  expiring links and removes them.
  Users sign in with an email address, unique across the installation: login
  finds the tenant from it. Browser cookies and device bearer tokens authenticate
  tenant-bound sessions; device tokens are revocable.
- The former inbox photo pipeline has been removed; its image analysis became
  step 4 of the new pipeline. Files now enter the system only through upload.
- The simple UI uploads files, shows the latest uploads with state and
  location, allows starting individual steps for development, and maintains
  the settings.
- `POST /api/search` searches the library with one query (section 7.1); the
  web UI searches the document library from the home page (`/search?q=…`) and
  within the inbox, the trash, the archive, or a folder in place
  (`/archive/<path>?q=…`), shows the
  plan as removable chips and suggested filters as chips to add; photos are not
  searched there. The desktop app for synchronization and quick search is
  being built (section 6.7).
- `POST /api/uploads` stores size-limited uploads durably under
  `data/tenants/<tenant-id>/uploads/<upload-id>/`, registers the receipt
  reference, and enqueues, in the same transaction, a job that the worker
  processes step by step. New uploads name their library (`library`);
  without a folder they are sorted into it automatically (inbox), with
  `folder` they go into that existing folder; uploads never create folders
  except photo date folders. Step 1 detects and validates formats with
  limited structural checks, persists the result, and moves rejected uploads
  immediately and idempotently to
  `data/tenants/<tenant-id>/failed/uploads/<upload-id>/`.
  Step 2 stores unchanged original bytes in the tenant's hash store and reuses
  verified byte-identical originals; afterwards it removes the incoming file.
  Permanently failed uploads move to `data/tenants/<tenant-id>/failed/uploads/`;
  the worker cleans up leftovers after crashes.
  Step 3 reads technical image, PDF, Office, email, e-invoice, EPUB, and text
  metadata and creates limited
  JPEG or plain-text previews next to the archived original, without OCR or
  model calls. From here on the pipelines of the two libraries diverge
  (`pipeline/steps/__init__.py`): documents read text per page in step 4 (PDF
  text layer directly, Office documents and RTF via a temporary PDF converted
  by LibreOffice, images and PDF pages without a text layer via the
  vision model, text, HTML, email, e-invoice, and EPUB decoded), determine document type, date,
  attributes (including the partner), tags, and a file name with a text model
  in step 5, are registered in a folder, the root, or the inbox in step 6,
  and, from the inbox, are sorted into the folder that fits in step 7
  (section 6).
  For photos, step 4 has the vision model describe them, step 5 determines
  attributes and tags with its own prompt, and step 6 places them in the photo
  folder or date folder. Both finally embed text chunks per page, and one
  chunk with the facts and tags, for semantic search. Each step is a class with load, processing without database, and
  save; a shared runner (`pipeline/runner.py`) executes the pipeline of a
  run's library, requires completed predecessors, locks per run and content,
  and records errors.
  Format-specific code lives in a registry under `pipeline/formats/`
  (`image.py`, `pdf.py`, `text.py`). Results live in the data model from
  section 4.3, not in JSON sidecars. Every run analyzes anew; nothing is
  shared between byte-identical uploads except the original and technical
  data. If the user moves a document to the other library, a run of that
  library's pipeline analyzes it anew. The worker executes all steps as jobs;
  folder changes trigger a matching job that gives uploads precedence. Folder,
  document, media library, snapshot, and change feed APIs exist; the sync app
  does not yet.

- Every document has exactly one place (section 6.2), in the web interface
  and in the sync folders alike.

Details on local use are in the [README](../README.md).

## 3. Services and data flow

```text
Web upload / later app via API
             |
             v
      Worker + job queue <---- PostgreSQL
        |       |                  ^
        |       +---- model(s)     |
        v                          |
      Archive                 API / frontend
```

The API provides status, archive, folders, and search. The worker handles
long-running processing, extraction, indexing, and folder matching. Expensive
model calls run outside open database transactions.

| Service | Responsibility |
|---|---|
| `proxy` | local UI and forwarding to the API |
| `app` | FastAPI, migrations, and domain interfaces |
| `worker` | source adapters, pipeline, and background jobs |
| `db` | PostgreSQL, job queue, and future domain data and search indexes |
| `ollama-cpu` | optional local model |

Web upload puts files into background processing. The cross-platform app is later to synchronize a
local folder through the API (sections 6.4 and 6.7). WebDAV is not planned. Public or
shared access requires authentication, permissions, and a suitable secure
transport.

Section 6.4 describes which local action of the app triggers which server
operation. Snapshot and change feed exist; rules for offline changes and an
idempotency contract for repeated requests remain to be designed together
with the app.

## 4. Storage and data model

### 4.1 Physical archive

```text
data/
└── tenants/
    └── <tenant-id>/           one directory per tenant
        ├── uploads/           completed uploads, until archived
        │   └── .locks/        256 shared lock files per upload ID prefix
        ├── archive/
        │   ├── ab/            first two hex characters of the content hash
        │   │   ├── ab<rest>.original.pdf
        │   │   └── ab<rest>.technical-preview.jpg
        │   └── cd/
        │       ├── cd<rest>.original.txt
        │       └── cd<rest>.technical-preview.txt
        └── failed/uploads/    rejected and permanently failed uploads
```

`ab<rest>` and `cd<rest>` stand for the respective full SHA-256 hash of the
original bytes. Photos and documents share the same store; the path contains
neither file category, date, person, company, nor a subject. The first two
hash characters yield 256 technical directories. Each tenant has its own
directory; archive paths in the database are relative to it. The archive
extension and the derived files present depend on the detected format and on
processing; not every file has a preview. Converted formats (Office, RTF)
store only their original and the preview; the PDF converted from them
exists only temporarily in the worker. The original name including
extension is stored in the metadata.

The hash is not the identity of the logical file entry. The current model
stores the hash directly on the file entry; in the future, logical entries
and content-addressed objects are to be separated. Byte-identical originals
can then use the same stored content without losing domain assignments or
receipt records. If a known local file is edited, its entry remains and, after
safe acceptance, points to the new content. Version history is not planned;
old contents may be cleaned up only once they are no longer needed or
referenced elsewhere. Collisions and differing existing contents must not be
overwritten.

Archiving and resumption must be safe against crashes, duplicate jobs, and
changes to incoming files. Sidecars preserve the metadata needed for
recovery; the exact recovery contract is to be defined before it is
implemented. The receipt date and, where known, the document or capture date
are stored as metadata and can serve search and virtual views, but do not
determine the physical path.

**Previous development data:** Photos under
`archive/photos/YYYY/YYYY-MM/` or `photos/unknown/` are not migrated and do
not appear in the new overview. They are not deleted automatically because of
this, however.

### 4.2 Folders and local projection

The user's folders and where each document lives are in the database. The hash
archive does not reflect this structure. Every document and every photo lives
in exactly one place: a folder of its library, the root, or the inbox. The
app's local folder is a projection of this: one file per document, at its
place. Section 6 describes folders, media library, and the synchronization
contract.

### 4.3 Data model

The complete schema is in a single migration
(`backend/migrations/versions/0001_initial.py`). Until the first release,
schema changes go directly there; local databases are recreated with
`scripts/reset_dev.py`. Only after that do versioned, backward-compatible
migrations apply.

Guidelines:

- **Tenants are isolated in the database.** One installation hosts several
  tenants (`tenants`), each with its own library. Every tenant-owned table
  has a `tenant_id` that defaults to `paperlark_tenant()`, the connection
  setting `paperlark.tenant_id`; PostgreSQL row-level security hides other
  tenants' rows. Connections act as role `paperlark_app`, which is subject to
  row-level security, unlike the table owner that runs migrations. Unbound
  connections see no tenant data, except `jobs`: the worker claims jobs of all
  tenants on unbound connections and runs each one bound to its tenant
  (`TenantPool`). Foreign keys between tenant-owned tables include `tenant_id`
  (composite), because foreign key checks bypass row-level security.
- **Content, analysis, and document are separate.** `contents` stands for
  unique original bytes (SHA-256) with what can be derived from them alone
  without a model: technical data and preview. Contents are deduplicated per
  tenant (unique `tenant_id`, `sha256`); the same bytes are stored separately
  for each tenant, so one tenant's archive reveals nothing about another's.
  An analysis (`analyses`) is what a run reads from them with its library's
  pipeline: text or image description, attributes (including partner), tags,
  and embeddings. Every run analyzes anew so that each library can have its
  own instructions; analyses are never shared. `documents` is the file as
  users see it: folder, file name, revision, and the current analysis. If
  someone edits a known file, the same document points to new content and its
  new analysis.
- **A run is one pipeline pass.** New files, changes to known documents
  (`target_document_id` with `expected_revision`), and moves to the other
  library (`origin = 'move'`) are runs in `uploads`; `document_id` names the
  document the run created, updated, or moved. `step_runs` holds status,
  error, and a small JSONB summary per step; domain data between steps never
  passes through it.
- **The upload does not determine the analysis.** File name, date, and target
  of an upload flow neither into technical data nor into text or facts. Name,
  location, and capture day of a photo are decided by registration
  (`library/placement.py`).
- **Features and folders are separate.** The model's features belong to the
  analysis and change with each new one. Folders, places, and file names
  belong to the user; Paperlark places only what arrives through the inbox
  (section 6.2).
- **Text does not belong in JSONB.** Page text is in `analysis_pages.text`;
  a generated `tsvector` column with a GIN index replaces a separate indexing
  step. JSONB is reserved for format-dependent technical data, attribute
  labels, and step summaries.
- Recipients and senders are not stored separately; they remain findable in
  the full text. Partner, document type, attributes, and tags serve search,
  filtering, and matching against folders.

| Table | Contents | Step |
|---|---|---|
| `tenants` | Tenants of the installation: ID, slug, name; each has its own library and data directory | Setup |
| `users`, `sessions`, `invitations` | Sign-in: email and password hash, hashed session tokens, pending single-use invitations | Setup |
| `jobs` | PostgreSQL job queue with leases | Infrastructure |
| `uploads` | One run: upload or move (`origin`), original name, size, declared MIME type, library of the pipeline, target (folder, inbox, or document with expected revision), modification time at the client, detected format, state, references to content and document | all |
| `step_runs` | Status, error, and summary per run and step | all |
| `settings` | Language of file names and description of the owner (optional, one row per tenant) | Setup |
| `builtin_attribute_keys` | Built-in attribute keys; a trigger copies them into `attribute_keys` when a tenant is created | Setup |
| `attribute_keys` | The tenant's attribute vocabulary: key, type, description, label per language; built-in keys plus keys proposed by the model within the tenant | 5 |
| `contents` | Hash, size, format, MIME type, archive path (relative to the tenant's directory), technical data, preview, capture time from the metadata | 2–3 |
| `analyses` | Analysis of a run (ID = run ID): library, name suggestion (documents only), model and prompt version of the facts, embedding model | 4–8 |
| `analysis_pages` | Text and, where applicable, image description per page, origin (`text_layer`, `vision`, `plain`, `html`), model, search vector | 4 |
| `documents` | Library (`documents`/`photos`), place (folder, none for the root), who placed it (user or Paperlark), file name (unique per place), current content and current analysis, revision, inbox state, capture day (photos), fingerprints of the last folder matching, deletion time | 6–7 |
| `folders` | The user's folders: library (`documents`/`photos`, inherited by subfolders), name, parent folder, description | User |
| `suggestions` | Suggestions of the last matching per document: existing folder or new path, reason | 7 |
| `dismissed_folder_paths` | New folder paths dismissed by the user | User |
| `rejections` | Folders the user moved a document out of: Paperlark never sorts or suggests it there again | User |
| `changes` | Gapless change feed for documents and folders | all |
| `analysis_attributes` | Attributes per analysis including document type, date on the document, amounts and currency, additionally as date or number | 5 |
| `analysis_tags` | Tags per analysis | 5 |
| `analysis_chunks` | Text chunks per page, and one without a page holding the facts and tags, with embedding (`vector(1024)`, HNSW index for cosine) and model | last |

Every transaction that changes the library first takes the tenant's shared
lock (an advisory lock per tenant), so that change feed entries become visible
in ID order. `changes` IDs increase globally; a tenant's feed skips other
tenants' IDs. Changes via the API and registrations request the library job,
one coalesced job per tenant (ID from `match_library_job_id(tenant_id)`); the
matching's own changes do not, so that it does not retrigger itself. Taking
over old photo data is not planned. The database is authoritative; sidecars
are not written for the new pipeline, and a recovery contract is yet to be
defined.

## 5. Intake and processing

The new pipeline accepts only durably completed API uploads, first from the
web and later from the app.
The upload endpoint guarantees complete, immutable delivery; the pipeline
needs neither server-side watching nor a stability wait. During later local
synchronization, offline sources and incomplete scans must not trigger
deletions.

### 5.1 Generic target pipeline

[PIPELINE.md](PIPELINE.md) describes the flow of both pipelines.
In short: accept the completed upload, detect MIME type and format, verify
the content, hash it, and secure it in the archive; then extract technical
data, previews, and text depending on the format. A model call reads features
(including the partner) and a file name suggestion from the text; then a
document from the inbox is sorted into the folder that fits, and an open one
receives folder suggestions (section 6.2). The full-text index is created
automatically from the stored text; optional embeddings run as a separate
step. Inapplicable steps are skipped with a reason.

Import, input state, step execution, and technical job have separate states.
Retries and lost leases must not take over outdated results. On an edit the
same document remains; the pipeline runs again for the new content because it
may have changed fundamentally. Name and place are kept. Identical
inputs share only the original and technical data; every run analyzes anew.
Improved OCR or a model change requires a new run; targeted reprocessing does
not exist yet.

Accepted are PDF, the common image formats (including AVIF and JPEG XL),
Office documents (DOCX, XLSX, PPTX, ODT, ODS, ODP, DOC, XLS, PPT) and RTF,
single emails (EML, MSG), XRechnung e-invoices, EPUB, and text and HTML,
with at most 50 MiB per upload, 200 pages per PDF, TIFF, or converted Office
document, and 210 megapixels per image or page. Camera RAW images (DNG and
common manufacturer formats) are accepted only in the media library and read
through their embedded JPEG preview. Formats listed here but not yet in step 1
are enabled only with a working extractor and tests ([PIPELINE.md](PIPELINE.md)
describes the target).

Office documents and RTF are converted to PDF in a temporary folder with
LibreOffice (headless, in the worker image), then read like a PDF; the PDF is
not kept. Emails become one document from their headers and mail text, with
the attachments listed by name, type, and size but not read. XRechnung XML is
turned into labelled text and analysed like any other text; a PDF with
embedded ZUGFeRD/Factur-X XML is treated as an ordinary PDF.
Parsers and converters run isolated and never execute macros, scripts,
or external references. Archive files (ZIP, 7z, RAR, …), mailboxes with
several emails, password-protected files, other XML, and Apple iWork files
go unchanged directly to `failed` after safe detection, without a
model call or exhausted retries. ZIP-based document formats (OOXML,
OpenDocument, EPUB) are told apart from archives by their content.

### 5.2 Photos

Photos go through their own pipeline. Further photo metadata, separate OCR,
location resolution, near-duplicates, and image embeddings are possible later
extensions, not part of the current description. The JPEG preview is derived;
the original remains unchanged.

The media library accepts only images. Step 4 (`describe_photo`) passes the
first image to the vision model, EXIF-corrected and at most 2048 pixels, in a
single call with a photo prompt. It returns a description (subject, scene,
place, people only by what they are doing) and visible text; both are stored
in `analysis_pages` and are searchable. Step 5 (`extract_photo_facts`)
determines attributes and tags from them with its own prompt, without
document type, date, or name suggestion. The model may miss or misrender text;
a quality check is not implemented. An image in the document library, by
contrast, is read by the document pipeline as a page.

## 6. Folders, the sorting inbox, and media library

### 6.1 Features

Paperlark does not let the model design a folder structure; with small models
that was unreliable. Instead it reads features from the document that can be
recognized reliably:

- **Partner:** the other party, not the owner, as the ordinary attribute
  `partner`. Whether customer or supplier does not matter. Differing spellings
  are not merged; folder matching and search compare via the model.
- **Document type and date** as required fields of the response (document type
  from a fixed list), stored like all other attributes. Amounts (gross, net,
  tax) and currency are ordinary attributes; a currency without an amount is
  not taken over.
- **Attributes** as key-value pairs with a controlled vocabulary: the model
  sees all keys with description and reuses them, Paperlark's standard keys
  first and those added for earlier documents only as a second choice; it creates new keys only
  with description, type, and label per language. The vocabulary is per
  tenant: each tenant starts with the built-in keys, and keys the model
  proposes stay within the tenant.
- **Tags** for topics across partners, such as a project or an event.

Features serve search, filtering, and matching against folders; they do not
determine a fixed location. `settings.language` is the tenant's language:
everything Paperlark writes is in it, so it stays consistent and searches in
it find all of it: descriptions of photos and image pages, attribute values,
tags, and file name suggestions. Text read from a document keeps its own
language. The language is fixed once the library holds a document (also one in
the trash); a later job may translate what was written to change it, without
running the vision model again. `settings.profile` freely describes whom the
archive belongs to; it helps with documents (who is the partner) but is not
given for photos, where models pinned family names on strangers. Both are set
per tenant. Proper names of partners are not translated; attribute keys have
labels per language, and the frontend translates document types.

### 6.2 Folders are questions

The folder structure belongs to the user. The user creates, names, and nests
folders, in their own language. Paperlark names no folders and knows no
predefined taxonomy.

- **Name as definition:** A folder's name, optionally supplemented by a
  description, defines what belongs in it, such as `Car`, `Taxes 2024`, or
  `Kids School`. New documents from the inbox are sorted into it.
- **One place per document:** Every document is in exactly one place: a
  folder, the root, or the inbox, like a file on a disk. A car insurance
  invoice is in `Car` or in `Insurance`, not in both; search and filters find
  it across folders by partner, type, and tags. Paperlark remembers who placed
  it: the user (uploaded into a folder, moved there, a suggestion accepted) or
  Paperlark (sorted from the inbox), which the interface shows as "Filed by
  Paperlark".
- **Paperlark sorts only the inbox:** A document arriving through the inbox is
  placed once: into the folder that fits for sure, otherwise into the root.
  After that, Paperlark never moves a document; only the user does. A new or
  renamed folder pulls in no documents; documents in the root receive it as a
  suggestion.
- **Learning from user actions:** The documents in a folder are its examples,
  whoever placed them; from them Paperlark derives a folder profile (section
  6.5). A placement the user leaves in place counts as accepted. If the user
  moves a document out of a folder, Paperlark remembers that it does not
  belong there (`rejections`): it is never sorted or suggested there again,
  and it no longer counts as an example.
- **Matching:** A model call receives the document's summary and features as
  well as all folder paths with description, profile, and some example file
  names. The model names the folder that fits for sure, if any, with a reason,
  and folders that might fit (section 6.5). Documents from the inbox are
  matched at the end of the document pipeline; after new, renamed, and moved
  folders, a job renews the suggestions for open documents (section 6.5).
  Embedding prefilters for very large archives are possible but not planned
  as long as one call sees all folders.
- **Lowest match, one best fit:** The path gives a subfolder its meaning
  (`Car/Insurance`). If the model chooses `Car` and `Car/Insurance`, the
  lowest folder wins. If folders in different branches fit for sure, the one
  the model rates the best fit wins.
- **Root as waiting area:** A document without folder lives in the root of its
  area. It is open, receives suggestions, and stays there until the user files
  it. There is no "Unsorted" folder.
- **Inbox:** The document area and the media library each have an inbox for
  users who do not want to name and sort themselves. A document in the inbox
  receives the suggested file name from step 5 and goes into the folder that
  fits, otherwise into the root. A photo from the inbox keeps its name and
  goes into its date folder. The inbox never changes the library. Until then a
  document remains in the inbox. The app creates the inbox locally and names
  it once in the user's language; the server knows only the feature "came via
  the inbox". A web upload without a folder corresponds to the inbox.
- **File name:** It belongs to the document and is unique in its place; a
  taken name gets " (2)". Paperlark keeps the name the user gave; only
  documents from the inbox receive the name suggestion from step 5; Paperlark
  puts the document date from the facts in front, or the upload day if it
  states none. Photos are never renamed.

### 6.3 Media library

The media library has its own folder tree (`folders.library = 'photos'`).
A photo lives in at most one photo folder: the one the user chose on upload
or later, or, if it came through the inbox, the date folder `YYYY/YYYY-MM/` of
its capture time, which registration creates when needed; otherwise it lies in
the root, like a document without a folder. The web interface uploads photos
through the inbox, so they are dated at once; a photo dropped into the root of
the desktop app's photos folder stays there. Date folders are normal folders
that the user can also create empty. Paperlark never sorts photos itself
beyond that. Taken out of its folder, a photo lies in the root; if its folder
is deleted, the photos go to the trash like documents and, on restore, into
the root. For the capture time these sources apply in this order: capture
date from the image metadata (EXIF, for PNG also eXIf, text, and XMP data),
otherwise the file's modification date, which the client provides on upload
in its local time (sync app and browser know it), otherwise the receipt date.
All values count as local time as with EXIF; they are not converted to UTC so
that the day does not shift. Screenshots usually only have the modification
date. Only the capture day is stored. Names are unique per folder. If the
user moves a photo into a date folder of another month (or uploads it there),
that is a correction of the capture date: the day of the month is kept,
truncated to the end of the month. The attribute `document_date` is separate
from this: it is the date shown on the content, such as on a photographed
receipt, and is absent for photos without a visible date. Photos do not take
part in folder matching. The app shows the
media library as a gallery like on a phone: timeline, thumbnails, full screen,
and search, also over the image description.

**The library belongs to the user.** Paperlark never moves anything between
the media library and the document area on its own, not even from the inbox:
an image in a document folder remains a document, a photographed receipt in
the media library remains a photo and is not matched against folders; it is
found via text and image description. If the user moves a file to the other
library (into one of its folders, into the root or the date folder), this
takes effect immediately; the name stays, folders, suggestions, and analysis
of the old library are dropped, and a run of the new pipeline analyzes the
archived bytes anew from step 4 (`pipeline/moves.py`). Until then a document
is not matched. Only images can become photos.

### 6.4 Local synchronization

The app synchronizes one selected local folder each for documents and for the
media library; it translates this into the library (`library`) at the server,
which knows no names of these main folders. The document folder is a
projection of the archive: each document is one file at its place, the
folders are directories.

During setup the app checks that the chosen folder is not inside a cloud sync
folder (Dropbox, OneDrive, iCloud, and similar) or on a network share, where
file system events are unreliable, and that it is empty or holds only files
synchronized before (with a document ID, e.g. after reinstalling); otherwise
it rejects it. The document ID is additionally stored in the file's metadata
(extended attributes or Alternate Data Stream) so that the app recognizes
documents even after moving, restoring, or recreating them. The app performs
automatic changes locally; it does not treat its own operations as user
actions again. It ignores system and temporary files (`.DS_Store`,
`Thumbs.db`, `desktop.ini`, `~$` lock files, `*.tmp`, `*.part`, names
starting with a dot).

Both folders hold a visible inbox folder named in the library's language
("Eingang", "Inbox"); it stands for the server's inbox flag, not for a folder.
In the photos folder a photo dropped there goes into its date folder; one
dropped into the root stays there, like a document. Folders are synchronized
before files, parents before children: a file is uploaded into a folder or
moved there only once the server knows the folder. Renaming a directory is
one change of the folder, not a move of each file in it, and deleting a
directory with its files is one deletion of the folder, not a deletion of
each file.

How the app implements this table is described in [SYNC.md](SYNC.md).

| User action (in any folder) | Handling |
|---|---|
| Put a new file into a folder | New document in this folder, placed by the user; if the folder is new, the app first creates it via the folder API. The pipeline runs. |
| Put a new file into the root | New document in the root; it stays there and receives folder suggestions. |
| Put a new file into the inbox | Processing, new file name, sorted into the folder that fits, otherwise into the root; photos keep their name and go into their date folder. The app moves the file there. |
| Edit and save a file | New content of the same document; the pipeline runs again, the place stays. |
| Delete a file | The document is soft-deleted and lands in the trash, for now without a time limit. If the file reappears, for example from the operating system's trash or a backup, the deletion is undone based on the document ID; a new version of a deleted document also restores it (edit wins over delete). |
| Rename a file | The document is renamed. If the name is taken in its place, it gets " (2)". |
| Move a file to another folder or the root | The document moves there, placed by the user. Moved out of a folder, Paperlark never sorts or suggests it there again. |
| Move a file into the inbox (in the web interface: Sort again) | The document goes through the inbox again: Paperlark names it and sorts it into the folder that fits, never the one it left, otherwise into the root. |
| Move a photo to another month folder of the media library | The photo moves; the capture date is corrected (same day in the target month, at most the end of the month). If the name is taken there, it gets " (2)". Moved to another photo folder, the date stays. |
| Move a file between media library and document area | The library changes, the name stays; the document goes into the chosen folder or root (a photo into a date folder with that month as capture date). The pipeline of the new library analyzes it anew. Only images can become photos; another file stays where the user put it, is listed under Status as not accepted, and stays where it was on the server. |
| Copy a file | A new, independent document; the server still stores the bytes only once. |
| Create a folder | A new, empty folder; open documents may receive it as a suggestion. |
| Rename or move a folder | The same folder with a new definition; its documents stay in it. |
| Delete a folder | The folder, its subfolders, and the documents in them go to the trash; documents moved out before stay. The app does not ask first: the server's trash keeps everything without a time limit. |
| Change the same file on two devices before syncing | The version that reached the server last wins; the other is lost because there is no version history. |
| Delete files while the app is not running | They count as deleted at the next start, as with other sync clients; the server's trash keeps them. If every file is gone but the folder is still there, the app asks first whether to delete on the server or restore. |
| Folder not reachable, or another folder in its place (e.g. restored from a backup) | The sync pauses and says so under Status; nothing is deleted. A replaced folder is synchronized again once chosen again. |
| A file the server rejects (format not supported, too large) | It stays where it is and is listed under Status as not supported; it is not uploaded again until it changes. |
| A document is deleted on the server (web interface, another device) | Its names are removed locally; it can be restored from the server's trash. |
| Events were lost (the system reported an overflow or dropped events) | The app scans the folder again; what it finds counts like any other change. |

Quick search opens via a configurable global keyboard shortcut, combines full
text, semantic search, and feature filters, and opens results directly from
the local folder. How the app is built is described in section 6.7.

### 6.5 Learning, suggestions, and new folders

Paperlark places only what arrives through the inbox and fits for sure;
everything uncertain becomes a suggestion to the user. Where the user places a
document, and from where they move it, is learning material.

- **Folder profile:** From the documents in a folder Paperlark derives what
  typically lives in it: frequent partners, document types, and tags. The
  profile is computed from the data on every matching, not stored and not
  written by the model, so it never becomes stale. Documents Paperlark sorted
  there count too: a placement the user leaves in place is accepted, one they
  correct by moving leaves the folder and its profile. The user's description
  remains unchanged and takes precedence; the app shows the profile on the
  folder.
- **Two levels in matching:** For a document from the inbox, the folder that
  fits for sure is where it goes, the best fit if several do. Folders that only might fit become
  *suggestions* with a reason, at most five per document. Suggestions follow
  the same rules: only known folders, the lowest per branch, none the user
  moved the document out of, and not its own folder.
- **New folder as suggestion:** If no folder fits for sure and the content is,
  in the model's assessment, a new topic, it additionally suggests a new
  folder: name in the user's language, optionally under an existing folder,
  with a reason. The model sees open suggestions for new folders on the next
  matching so that the same topics receive the same name. The web app groups
  documents with the same suggested path; accepting creates the folder and
  moves these documents into it. Dismissing remembers the path so that it is
  not suggested again.
- **Open documents:** Open is what nobody has put anywhere yet: a document in
  the root. Only open documents receive suggestions. The web app shows all
  open documents as "Unassigned" with their suggestions; there is still no
  "Unsorted" folder. Suggestions are not part of the local projection; the
  sync client sees only their consequences: moved files.
- **Suggestions resolve themselves:** Accepting moves the document into the
  folder; dismissing a folder suggestion remembers that the document does not
  belong there. If the user files the file locally, it is no longer open. In
  every case the suggestion disappears without being deleted; the next
  matching replaces a document's suggestions completely.
- **Current is what fits today's folder state:** Every matching remembers
  which folder state it saw, as two fingerprints: the *definitions* (paths and
  descriptions) and the *knowledge* (definitions, profiles, examples). A new
  version of the matching prompt does not automatically rematch the existing
  documents. An open document is stale if it has never been matched or was
  matched with different content, or if the definitions or the knowledge have
  changed. Filed documents are never matched again: Paperlark does not move
  them. Photos are never matched. A model response is taken over only if it
  fits the folder state at save time; otherwise the document stays stale and
  is matched again. There are no timestamp comparisons and no jobs per folder.
- **One job keeps the suggestions current:** Every change of the library by
  the user or registration triggers a coalesced job, one per tenant, that
  matches all stale open documents and then renews the folder suggestions.
  The changes it writes itself do not trigger it again. It never runs twice;
  changes during a run lead to exactly one further run. If nothing is stale,
  it calls no model. Uploads have a higher job priority: if one is waiting,
  the job ends its run after the current document and requests another, so
  that an upload waits for at most one running model call.

### 6.6 Implementation

Library, folders, places, and change feed live in
`backend/paperlark/library/` and are shared by API, pipeline steps, and
worker jobs:

- `knowledge.py`: folder knowledge (paths, descriptions, profiles, examples),
  fingerprints, and the selection of stale documents.
- `matching.py`: prompt, response schema, `choose` (branch rule, suggestions,
  new folder), and `apply` (the only place that stores matching results: the
  place of an inbox document and the suggestions, and only if analysis and
  knowledge still match).
- `placement.py`: where a new upload goes and what it is called, per library
  (`decide_document`, `decide_photo`).
- `suggestions.py`: replacing, filtered display, accepting or dismissing new
  folders.
- `documents.py`, `folders.py`, `changes.py`: documents, folders, feed; own
  errors such as `RevisionConflict`.

The library imports nothing from pipeline or jobs. Model calls with fencing,
the loop over stale documents, and requesting the job live in
`backend/paperlark/jobs/library_match.py`, leases and fencing in
`jobs/fence.py` and `jobs/queue.py`. The shared `ModelClient` lives in
`core/models.py`.

Step 6 (`register_document` or `register_photo`) creates the document and
makes the run's analysis the current one; step 7 of the document pipeline
(`match_folders`) matches it with the same logic as the job. The former
filing under "Partner/Year" has been removed; development data filed that way
was not migrated.

### 6.7 Desktop app (in progress)

One codebase in `desktop/` builds the app for macOS, Windows, and Linux with
[Tauri 2](https://tauri.app): a Rust core does synchronization, a Svelte
interface shares components, styles, and Paraglide messages with `frontend/`
(npm workspaces at the repository root; the alias `$frontend` points to
`frontend/src`; app-only texts in the message area `frontend/messages/desktop/`.
The app compiles all messages into its own `desktop/src/paraglide/` and a Vite
plugin sends the shared components' message imports there, so checks and
builds of the web interface never touch a running app). The app speaks the
library's language and remembers it in `settings.json`, so it starts in it,
also offline and on the sign-in screen after signing out. Implemented so far: signing in as a
device and out again (`crates/sync`: server address and API client;
`src/account.rs`: address and email in the app's config directory, token in
the credential store; `src/commands.rs`), the tray icon with its menu
(`src/tray.rs`; the interface sends the texts), closing to the tray and the
Dock icon only while the window is open (`src/window.rs`), a single
instance, autostart (started with `--hidden`, in the tray only), the window
with its five sections (Status, Folders, Search, Account, General; Folders and
Status wait for sync), quick search (`src/palette.rs`, `src/shortcut.rs`,
`desktop/src/lib/Palette.svelte`; until folders sync, Enter opens a result in
the web interface), choosing the two sync folders with the checks of
[SYNC.md](SYNC.md), section 2 (`crates/sync/src/setup.rs`; cloud folders,
network shares, and the document ID in a file's metadata in the `platform`
crate), the first sync from the server into the chosen folders (`first_sync.rs`,
the base in `state.rs`, started as soon as a folder is chosen), the server's later changes
every 10 seconds (`pull.rs`, with `POST /api/sync/details`), finding changes
made on this computer (`local.rs`: after file system events, every 5 minutes,
and before applying the server's changes, both sync folders are scanned
completely and compared with the base; a change counts once two scans agree;
shown on the Status page, and the server's changes leave those documents
alone), uploading new files and creating new folders, and edited files as
new versions (`push.rs`), renames, moves, and renamed or moved folders
(`names.rs`), deletions (`deletes.rs`; if every document of a sync
folder is gone, the app asks first), and CI builds for all three systems. The
palette and the web interface share the
plan chips and passages (`frontend/src/lib/search/plan.ts`); search requests
and photo thumbnails (`preview://<document id>`) go through the core, so the
token never reaches a web view. Everything else in this
section is still planned.

- `src-tauri/crates/sync`: API client (implemented); planned: local state database (SQLite per
  synchronized folder: documents, revisions, hashes, names with file
  identity, folders, last change ID, queue of pending operations), and the
  reconciler. It does not depend on Tauri and is tested with an in-memory file
  system and a fake server, one test per row of the table in section 6.4.
- `src-tauri/crates/platform`: file identity (device and inode,
  or the NTFS file index), the document ID in the file's metadata (extended
  attribute `user.paperlark.id` on Linux, `com.paperlark.id` on macOS,
  Alternate Data Stream `paperlark.id` on Windows), file system watching, and
  rejecting cloud sync folders. Its tests run on all three systems.
- `src-tauri/src`: tray, global shortcut, windows, autostart, and updater.

The app signs in with a device session (section 2) and keeps the token in the
system's credential store (Keychain, Credential Manager, Secret Service). It
loads the snapshot once and then polls the change feed. Locally a watcher plus
a full scan at start and at intervals produce the current state. The
reconciler compares three states – local, last synchronized, server – and
decides per file by the table in section 6.4; it is state-based, not a replay
of events. The app's own operations update the last synchronized state in the
same step, so their file system events compare equal and change nothing.

The app has three surfaces, all in the web interface's style (same tokens,
fonts, and components, opaque everywhere):

- **Tray / menu bar icon:** sync state (up to date, uploading n files,
  offline, error), Search, Open Paperlark, Open in browser, Pause sync, Quit.
  On macOS the app shows a Dock icon only while its window is open. GNOME
  shows no tray without an extension, so starting the app again opens the
  window.
- **App window:** status and settings only – sync state, files that need
  the user, recent activity, the two folders (change, pause), the search
  shortcut, account (server, email, sign out), autostart, language, updates.
  Creating folders, moving documents, and suggestions stay in the web
  interface and the file manager. Status shows each library in a few lines
  with counts; every file the sync can't handle on its own is listed on its
  own page with the reason and what to do, and what the sync did on another
  (SYNC.md, section 10).
- **Quick search palette** (below).

Onboarding: sign in, choose the documents folder (checked for cloud sync
folders and network shares), choose the photos folder or skip it, see how much will
be downloaded, and learn the shortcut. The app suggests no locations; the
user picks both folders.

The quick search palette is a frameless window that opens via the global
shortcut (default Alt+Space, configurable) or the tray and closes on Escape or losing
focus. A selector chooses documents or photos (`library`), Tab switches. While typing it
searches with `mode=rules`; Enter, or a response with `refine`, runs `auto`.
The plan appears as chips as in the web interface. Results are a list with
file name, folders, and the matching passage; photos appear as a grid of
thumbnails from `/preview`. Enter opens a result from
the local folder, Cmd/Ctrl+Enter reveals it there. Search runs only on the server: without a
connection the palette says so, there is no local index. On Linux under
Wayland, global shortcuts need the desktop portal (KDE, GNOME 48 and later);
elsewhere the user binds a system shortcut to `paperlark --search`.

How a round of the sync compares disk, base, and server, in which order it
changes folders and files, and how it notices lost file system events is
described in [SYNC.md](SYNC.md). The server still needs for it: registering
an upload by its SHA-256 so copies do not transfer bytes again, and an
`Idempotency-Key` for repeated changing requests (section 3).

GitHub Actions builds the app on every change for all three systems
(macOS universal `.dmg`, Windows installer, Linux AppImage and `.deb`). Builds
are not yet signed by Apple or Microsoft, so Gatekeeper and SmartScreen warn
on first start; this changes once people outside the operator's household
install the app. Updates come through the Tauri updater with its own signing
key from GitHub Releases.

## 7. Search and later questions

Indexing and search have separate tasks:

- **On import:** Preserve the original and the most complete extracted text
  possible with source reference, store general metadata, and prepare text
  chunks for full-text and semantic search. Keywords and summaries are
  additions, not a replacement for the full text.
- **On a query:** Interpret the query, determine candidates via full-text and
  semantic search, merge results, and if needed have a model assess them based
  on the matched passages. A system prompt alone does not make unseen
  documents findable.
- **Presentation:** Link document and relevant page/passage as the source;
  show uncertain assignments and recognizable extraction gaps. Additional
  filters can use date, type, sender, recipient, and folder.

Example "everything tax-relevant": a tradesperson's invoice can be relevant
even without the word "tax"; the assessment partly depends on personal
context. Therefore search broadly for candidates, justify results, and make
uncertainty visible. Neither OCR nor ranking nor model guarantees
completeness. A normal top-k search must not be presented as proof of having
found really *all* matches; a more thorough check may be more extensive and
slower.

Multilinguality and exact search for names and invoice numbers must be taken
into account. Thresholds and quality are to be tuned with the test corpus.

### 7.1 One query, a visible plan

The user types any text into one box; the server decides which of hard
filters, full-text, and semantic search to use. Neither the model nor the
client writes SQL: every query becomes a typed **search plan**
(`search/plan.py`), and only that plan is turned into parameterized SQL under
row-level security. The response returns the plan with the results, so the
client shows it, for example as removable chips, and sends an edited plan back
(`mode: "plan"`) without asking the model again.

A plan consists of:

- **Filters** that must all hold: text attributes (containing the value or
  spelled similarly, via trigrams), date and number attributes within a range,
  document types, tags, folder with subfolders, library, and the document's
  date (the date it states, else the day a photo was taken, else the day it
  arrived).
- **Exact phrases** that must occur in the text, the file name, or an
  attribute value, such as an invoice number.
- **Words** that rank by full text and by file name and attribute values,
  each only as a whole word ("men" does not find "Menge"); search by meaning
  finds the variants.
- **Meaning**, a phrase in the tenant's language that ranks text chunks,
  including the facts chunk, by embedding similarity; the model also adds
  words in the tenant's language to a query written in another one.
- A sort order: relevance, newest, or oldest.
- **Suggested filters** that are offered, not applied. The response lists
  those that would keep some but not all results, with how many each keeps
  (`suggestions`); the client applies one by moving it into the filters, and a
  removed filter returns to the suggestions.

Interpretation (`search/rules.py`, `search/planner.py`):

- **Rules** read `"exact phrases"` (also in typographic quotes), which always
  hold, and tokens with digits such as invoice numbers as exact phrases,
  except dates and amounts followed by a currency. A query with at most one
  other word and no date needs no model. There is no field syntax; the model
  reads dates (also relative ones and in any language), partners, types, and
  amounts from plain language.
- **The search model** (`SEARCH_MODEL`, by default the text model) reads
  what remains if it has two or more words: it receives today's date,
  document types, attribute keys, folders, frequent tags and partners, and
  answers in a flat schema. Conditions are only what the query states in so
  many words; what its topic hints at, such as a fitting partner, tag, or
  type, becomes a suggestion. Conditions that name nothing known are dropped
  and reported (`dropped`). A tag, and a partner or folder the query does not
  mention, becomes a suggestion: small models otherwise take
  them from the lists when the query only touches the topic, and as filters
  they would hide what the user is looking for. If the model or the
  embedding fails, search continues without it and reports this in
  `notices`. A request scoped to one library silently leaves out library conditions.

Execution: `search/conditions.py` turns scope, filters, and exact phrases
into SQL conditions that select the candidates; `search/execute.py` ranks
them. Among the candidates, three lists of at most 100 documents each are
fused with Reciprocal Rank Fusion (k = 60): pages by full text (`simple`
configuration, any word), file names and attribute values containing the
words (`paperlark_words`, a GIN-indexed split into whole words, so
"Versicherungs-AG" holds "ag"), and text chunks by cosine similarity of the
current embedding model (HNSW with iterative scan, a minimum similarity per
model: 0.47 for `qwen3-embedding:4b`, measured on a small sample in
`tests/test_embedding_models_live.py`). A plan
without words or meaning lists all matching documents by date. A plan with
filters but without words lists every match too; its meaning only orders
them, so a meaning that merely restates the filters ("alle Bestellungen aus
2026") hides nothing. Such lists are paged in SQL. Newest or oldest first
applies only where the query asks for it ("letzte", "neueste", "latest"; not
"letztes Jahr"). Suggested filters are counted in one query. A result
(`search/results.py`) carries its name, folders, and one passage with
highlight ranges: the best full-text page, else the most similar chunk.

The web UI asks with mode `rules` first and shows those results at once; if
the response says the model would read the query (`refine`), it asks again
with mode `auto` and replaces them with the model's plan and results.

Open: a thorough mode that has the model assess candidates, relaxing a model
plan that finds nothing, and caching plans.

## 8. Models and security

In the long term, text, vision, and embedding models can be configured
separately. Today one Ollama endpoint is configured for the vision model.
Interfaces for other providers and possibly OpenAI-compatible endpoints are
yet to be implemented. Per result, model, prompt/extraction version, and
provenance should be traceable. The embedding model is `qwen3-embedding:4b`,
its vectors cut to the 1024 values the column holds (it separated as well as at
its full 2560 and clearly better than the 0.6b model and bge-m3 in the
comparison test). After a change of the embedding model,
`python -m paperlark.embeddings refresh` embeds existing documents again;
search uses only chunks of the configured model.

Documents and model responses are untrusted: validate structured outputs, do
not execute document instructions, and give processing resource limits. Do
not log credentials, model prompts, or document contents. Cloud use requires a
deliberate privacy decision. Authentication and tenant isolation are present,
but further security hardening, backups, recovery, and secure remote access are
required before production release; a folder structure does not replace these
measures.

## 9. Later stages and open decisions

Web upload and server functions are planned first; the cross-platform app for
synchronization and search follows later. Further possible stages are
additional document formats and views by features,
photo location search and image embeddings, as well as calendar and contact
integration. Timing and scope are not fixed.

To be clarified before the respective implementations:

- Method, thresholds, and model for folder matching, as well as suggestions
  for first folders in an empty archive;
- A later time limit for the trash and cleanup of contents no longer needed
  (unlimited for now);
- Sidecar/DB recovery and handling of multiple receipts;
- OCR engine, supported formats, and quality thresholds;
- Model providers, search models, evaluation methods, and limits of thorough
  searches;
- Fine-grained permissions within a tenant;
- License and scope of optional integrations.
