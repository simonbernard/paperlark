# Paperlark

> Working title. Status: local development stack with uploads, separate
> pipelines for documents and photos, a self-sorting inbox, and separate
> tenants and authentication, and search; the sync app is scaffolded
> (`desktop/`) but does not sync or search yet.

AI-assisted document and photo archive for the home, open source.
The following target picture includes features that are not implemented yet:

- Add files by web upload or, later, through a cross-platform app that syncs a local folder and offers quick search via a keyboard shortcut
- Text and OCR, descriptions, and tagging with a **model of your choice** (local or cloud, OpenAI-compatible endpoint)
- **Every photo** is described by the vision model and can then be found by text
- **Self-sorting inbox:** users create folders and name them in their own language; Paperlark sorts what arrives through the inbox into the folder that fits, suggests folders for the rest, and learns from where documents are filed and moved. Every document has one place. Photos live in a media library with a gallery view. Physically, all files are stored together by content hash
- **Separate tenants:** one installation can host several independent libraries, e.g. one per family
- Hybrid search (full text and meaning) in a web interface
- Calendar and contacts later

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): goals, current state,
  storage and data model, folders and media library, sync, open decisions.
- [docs/PIPELINE.md](docs/PIPELINE.md): what happens to an uploaded file, as
  readable pseudocode – intake, the document and photo pipelines, moving
  between libraries, folder matching, cleanup.
- [docs/SYNC.md](docs/SYNC.md): how the desktop app synchronizes its folders,
  as readable pseudocode (planned).
- [backend/AGENTS.md](backend/AGENTS.md): conventions for working on the backend.

## Quick start (development)

If you already have a development database from before authentication, the
initial schema has changed and it must be reset before starting this version.
The [reset](#resetting-local-development-data) deletes all library data and
original files; back up anything you need first.

```bash
cp .env.example .env
# In .env, set POSTGRES_PASSWORD to a random hex value,
# e.g. generated with: openssl rand -hex 32
docker compose up -d --build
# Create the schema, then open http://localhost:8080: the first visit asks for the
# name of your household, team, or organization and creates the first account.
```

**The first-visit setup is unprotected:** while the installation has no user,
anyone who can reach it can claim it. Complete the setup before making it
reachable by others.

Docker and the Compose plugin must be installed and running.
`/api/health` checks that the API is running, `/api/ready` also checks the
database. `docker compose down` stops the stack; the database and model
volumes and `./data` are kept. Do not change the database password after the
first start without adapting the existing database.

Sign in with your email address and password; Paperlark finds your tenant from
the email. The stack is still
intended for local development: it binds to localhost and is not ready for
public exposure. Remote access requires HTTPS and additional security measures.

### Development with automatic reload

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build --watch
```

Changes to the Python package restart the API and worker, changes to the
migrations rebuild them (then reset local data), changes to the
frontend rebuild the proxy. With `--profile local-ai-cpu` before `up`, Ollama
starts as well. PostgreSQL is then reachable at `127.0.0.1:5435`
(`POSTGRES_PORT` in `.env`).

The API runs migrations on startup; the worker waits for the current schema.
Until the first release there is only the initial migration
`backend/migrations/versions/0001_initial.py`: schema changes go directly
there, after which local data must be reset.

### Tenants

Each tenant has its own library: documents, photos, folders, settings,
attribute vocabulary, and files under `data/tenants/<tenant-id>/`. PostgreSQL
row-level security keeps tenants apart; identical files are deduplicated only
within a tenant. The first-visit setup creates the first tenant and its first
user; add further tenants and their first users on the command line:

```bash
docker compose exec app python -m paperlark.tenants create smith --name "Smith family"
docker compose exec app python -m paperlark.tenants list
docker compose exec app python -m paperlark.users create smith alice@example.com
docker compose exec app python -m paperlark.users create smith bob@example.com
```

Each user has a separate password and can access their tenant's entire library;
there are no roles, so every user can also manage the users. In **Workspace**,
invite someone by email address: Paperlark sends no email, but gives you a link
to copy and share privately. It works once, for 7 days, and the recipient chooses their own
password. A new link replaces the previous one; pending invitations can be
revoked. Removing a user ends their sessions and withdraws the invitations they
created; nobody can remove themselves.

Users sign in with their email address, which is stored lowercase and must be
unique across the installation, because login finds the tenant from it.
Passwords must be at least 12 characters. The worker processes jobs of all
tenants. If someone forgets their password, the operator can set a new one,
which also signs them out everywhere:

```bash
docker compose exec app python -m paperlark.users reset-password alice@example.com
```

Browser sessions expire after 30 days. The **Account** page changes your
password, which ends your other sessions, lists and revokes your sessions, and
signs you out. Five failed login attempts temporarily lock that account for
15 minutes. The desktop app (and any other sync client) requests a device session by posting
`{"email":"alice@example.com","password":"...","kind":"device","label":"Laptop"}`
to `/api/auth/login` with `X-Paperlark-Request: 1`. It must store the returned
token in the OS credential store and send it as `Authorization: Bearer <token>`;
device sessions remain valid until revoked. Never send credentials over an
unencrypted remote connection.

### Resetting local development data

```bash
python3 scripts/reset_dev.py
```

**Warning:** after you type `RESET`, the script drops the entire database
schema with all data as well as `data/tenants` – including the original
files. `.env`, other contents of `data`, and the model volume are kept. API
and worker must be stopped first (`docker compose stop app worker`), otherwise
the script refuses. It starts the database container itself if it isn't
running and stops it again afterwards; the app recreates the schema when it
next starts.

### Backups

The `db-backup` service dumps the database when it starts and then daily into
`data/backups/` (`BACKUP_INTERVAL` in seconds, the newest `BACKUP_KEEP` dumps
are kept; see `.env.example`). The database is the only record of folders,
names, and metadata, and the files under `data/tenants/` are useless without
it, so back up the whole `data` directory off the machine, e.g. with restic or
borg. Copy `data/backups` before `data/tenants`: a dump older than the files
only leaves a few unreferenced files, the reverse loses files the database
refers to. Do not copy the database volume while PostgreSQL is running.

To restore a dump, stop the API and worker, restore, and start them again:

```bash
docker compose stop app worker
docker compose exec db-backup sh -c 'psql -v ON_ERROR_STOP=1 -c "
  DO \$\$ BEGIN CREATE ROLE paperlark_app NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END \$\$;
  GRANT paperlark_app TO CURRENT_USER;"'
docker compose exec db-backup sh -c 'pg_restore --clean --if-exists --single-transaction \
  --exit-on-error -d "$PGDATABASE" /backups/paperlark-YYYYMMDD-HHMMSS.dump'
docker compose start app worker
```

Roles are not part of a dump, so the first command creates the app's role in
a new installation. Restore `data/tenants` from the same backup as the dump.

## Interface and API

The interface has four areas: **Documents** (folder tree, inbox, unfiled
documents, trash, details), **Media library** (gallery by month), **Uploads**
(uploading and the result of each step, which can be rerun individually), and
**Settings**, split into **Account** (password, signed-in devices, sign out) and
**Workspace** (name, language and description of the owner, users).

### Languages

The interface speaks the library's language (German or English, chosen at
setup and in the workspace settings), which is also the language Paperlark
writes descriptions, tags, and file names in; before signing in, it follows the
browser. Texts live in `frontend/messages/<area>/{en,de}.json` (the desktop
app's in the area `desktop`) and are compiled
by [Paraglide JS](https://paraglidejs.com) into `frontend/src/paraglide/`
(generated, not committed). The API answers errors with a stable `code` the
interface translates (`frontend/src/lib/errors.ts`); its `detail` is English
only. `npm run check` in `frontend/` compiles the messages and type-checks;
`npm run i18n:lint` reports missing and unused translations.

How files are received, analyzed, filed, and moved is described in
[PIPELINE.md](docs/PIPELINE.md). The endpoints at a glance:

| Endpoint | Purpose |
|---|---|
| `POST /api/auth/login`, `GET /api/auth/me`, `GET /api/auth/sessions`, `DELETE /api/auth/sessions/{id}` | Sign in and manage your sessions |
| `POST /api/uploads?filename=…&library=documents\|photos` | Upload a file; optionally `folder`, `inbox`, `modified_at`. A new version names `document_id` and `expected_revision` instead. |
| `GET /api/uploads/{id}`, `…/preview`, `POST …/steps/{step}` | State and result of each step, preview, run a single step (development) |
| `GET`/`POST /api/folders`, `PATCH`/`DELETE /api/folders/{id}`, `GET …/documents` | Create, change, delete folders of both libraries (`?library=` filters), read their contents |
| `GET /api/documents?open=true\|inbox=true\|trash=true` | Unfiled documents with suggestions, inbox, trash |
| `GET`/`PATCH`/`DELETE /api/documents/{id}`, `POST …/restore`, `…/download`, `…/preview` | View, rename, move to the other library (`{"library": …}`), delete, restore |
| `PUT`/`DELETE /api/documents/{id}/folders/{folder_id}` | Put into or take out of a folder (a folder of the other library: move) |
| `GET /api/suggestions/new-folders`, `POST …/accept`, `POST …/dismiss` | Accept or dismiss suggested new folders |
| `GET /api/media?after=…`, `GET /api/media/months` | Photos newest first, months of the timeline |
| `POST /api/search` | Search with one query (`{"q": …}`); returns the plan it was read into (filters, words, meaning) with results and passages. `mode`: `auto` (model for natural language), `rules` (at once without the model; `refine` says whether `auto` would differ), `plan` (run an edited `plan`); optionally `library`, `folder_id`, `inbox`, `deleted` (search the trash), `limit`, `offset` |
| `GET /api/snapshot`, `GET /api/changes?since=…`, `POST /api/sync/details` | Initial state, change feed, and the current rows of what a page of changes named, for the desktop app |
| `GET`/`PUT /api/settings` | Tenant name, language, and description of the owner |
| `GET`/`POST /api/auth/setup` | Whether the first-visit setup is open; create the first user |
| `POST /api/auth/invitations/lookup`, `…/accept` | Read and accept an invitation |
| `PUT /api/auth/password` | Change your password |
| `GET /api/users`, `DELETE /api/users/{id}`, `GET`/`POST /api/users/invitations`, `DELETE …/{id}` | Manage users and invitations |

Login and changing requests need the header `X-Paperlark-Request: 1` (protection
against browser cross-site requests). Browser cookies are HttpOnly, SameSite
Strict and Secure; use HTTPS for remote access (localhost is treated as secure
by browsers). Health and readiness checks remain unauthenticated.

## Tests

```bash
scripts/test.sh                      # all tests without a model
scripts/test.sh tests/test_library.py -k inbox
PAPERLARK_MODEL_TESTS=1 scripts/test.sh -m model   # against the configured models
PAPERLARK_CORPUS_TESTS=1 scripts/test.sh -m corpus -k test_document  # real documents
PAPERLARK_CORPUS_TESTS=1 scripts/test.sh -m corpus -k test_photo     # real photos
PAPERLARK_CORPUS_TESTS=1 scripts/test.sh -m corpus -k "D01_ or P03_" # single files
```

The corpus tests run every file in `backend/tests/files` through the whole
pipeline with the configured models and compare the result with
`backend/tests/corpus.py`, which says what each file tests and what is
expected. Every comparison is also written to `backend/tests/files/report.json`
(not committed), merged across runs, so model or prompt changes can be
compared. The full corpus takes hours on a CPU; select files with `-k`.

The script starts its own PostgreSQL instance with pgvector
(`paperlark-test-db`) and runs `pytest` in a container; development data is
left untouched. Most tests replace the model with `tests/fakes.py`
(`FakeModelClient`). Run the tests marked `model` before changing prompts or
model settings. Model and corpus tests use the Ollama app on this machine if it
runs (see [Local model](#local-model)); otherwise the script starts Ollama from
the `local-ai-cpu` profile and stops it again afterwards. Missing models are
pulled either way; a `MODEL_URL` in the shell overrides both.

GitHub Actions ([`ci.yml`](.github/workflows/ci.yml)) runs the tests without a
model on every push and pull request, builds and type-checks the frontend,
checks its messages, and builds the Compose images; the desktop app has its own
workflow (see [Desktop app](#desktop-app)).

## Desktop app

The app for macOS, Windows, and Linux lives in `desktop/` (Tauri 2: Rust core
in `desktop/src-tauri/`, Svelte interface sharing components, styles, and
messages with `frontend/`; design in [ARCHITECTURE.md](docs/ARCHITECTURE.md),
section 6.7). So far it signs in to a server as a device (it then appears on
the Account page; signing out there or in the app ends the session), keeps
the token in the system's credential store, and lives in the menu bar or tray:
closing the window keeps it running, Quit in the tray menu ends it, and it can
start when you sign in to the computer. Quick search opens with Alt+Space
(changeable under Search) or `paperlark --search`; Tab switches between
documents and photos, Enter opens the result in the web interface until
folders sync. Under Folders you choose a local folder each for documents and
photos; the app then brings the library into them right away (one file per
document in its folder, progress under Status), and from then on applies the
server's changes every 10 seconds and sends yours: new files, edits, renames,
moves, and deletions. Files the sync can't handle on its own are listed under
Needs you (with a notification), what it did under Activity. Plain `http://` is accepted only for this computer, e.g.
`http://localhost:8080` for the development stack. On macOS, every rebuild
during development is a new program to the Keychain, which may ask once to
allow access to the saved sign-in. It needs Node 22+ and Rust
([rustup](https://rustup.rs)); on Linux also the WebKitGTK libraries listed in
[`.github/workflows/desktop.yml`](.github/workflows/desktop.yml).

```bash
npm install                        # once, at the repository root (npm workspaces)
cd desktop
npm run tauri dev                  # app window with automatic reload
npm run tauri build                # installer for this system under src-tauri/target/release/bundle/
npm run check                      # type-check the interface
cd src-tauri && cargo test --workspace && cargo clippy --workspace --all-targets
```

GitHub Actions runs the Rust checks and builds the `.dmg`, the Windows
installer, the AppImage, and the `.deb` for every change to `desktop/`,
`frontend/`, or the lockfile. The builds are not signed yet: on macOS open the
app once with right-click → Open, on Windows choose "More info → Run anyway".

## Local model

Paperlark needs an Ollama endpoint for its vision, text, and embedding models.
`MODEL_URL` sets it, `VISION_MODEL` the model for pages and photos, `TEXT_MODEL`
the one for facts and folder matching, `SEARCH_MODEL` the one that reads search
queries while you wait (defaults to `TEXT_MODEL`; a smaller one answers faster),
`EMBEDDING_MODEL` the one for semantic search (`qwen3-embedding:4b`; longer
vectors are cut to the 1024 values the database holds, which Qwen3 embeddings
are trained for). After changing `EMBEDDING_MODEL`, embed existing documents
again; until then they are found by words only:

```bash
docker compose exec app python -m paperlark.embeddings refresh
```

**On a Mac (recommended): Ollama as an app.** It uses the Mac's GPU and is many
times faster than the container. Install or copy `Ollama.app` (it runs without
admin rights; the command-line tool it offers to install is not needed), start
it, pull the models, and point Paperlark to it in `.env`:

```bash
~/Applications/Ollama.app/Contents/Resources/ollama pull qwen3.5:9b
~/Applications/Ollama.app/Contents/Resources/ollama pull qwen3-embedding:4b
echo "MODEL_URL=http://host.docker.internal:11434" >> .env
docker compose up -d
```

`scripts/test.sh` uses this Ollama automatically when it runs.

**Elsewhere: Ollama in a container** (Compose profile `local-ai-cpu`):

```bash
docker compose --profile local-ai-cpu up -d
docker compose logs -f ollama-pull
```

`ollama-pull` downloads the configured models into the Docker volume `models`;
`MODEL_URL` keeps its default `http://ollama-cpu:11434`. The container runs on
the CPU, so image processing is slow; on a Mac it also takes every CPU core
Docker is allowed, which can leave macOS unresponsive during long runs.

## Layout

```
backend/    FastAPI app and worker (pipelines, library, jobs), Python
frontend/   Svelte 5, Vite, TypeScript
desktop/    Sync and quick search app (Tauri 2, Rust, Svelte), scaffold
deploy/     Proxy configuration
docs/       Architecture and pipeline
scripts/    Tests and resetting development data
```

## License

Still open (AGPL-3.0 or Apache-2.0, see architecture, open points).
