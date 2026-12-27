# Paperlark

> Working title. Status: local development stack with uploads, separate
> pipelines for documents and photos, self-filling folders, and separate
> tenants; search, authentication, and the sync app are still planned.

AI-assisted document and photo archive for the home, open source.
The following target picture includes features that are not implemented yet:

- Add files by web upload or, later, through a cross-platform app that syncs a local folder and offers quick search via a keyboard shortcut
- Text and OCR, descriptions, and tagging with a **model of your choice** (local or cloud, OpenAI-compatible endpoint)
- **Every photo** is described by the vision model and can then be found by text
- **Self-filling folders:** users create folders and name them in their own language; Paperlark files matching documents automatically, also into several folders, and learns from corrections. Photos live in a media library with a gallery view. Physically, all files are stored together by content hash
- **Separate tenants:** one installation can host several independent libraries, e.g. one per family
- Hybrid search (full text and meaning) in a web interface
- Calendar and contacts later

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): goals, current state,
  storage and data model, folders and media library, sync, open decisions.
- [docs/PIPELINE.md](docs/PIPELINE.md): what happens to an uploaded file, as
  readable pseudocode – intake, the document and photo pipelines, moving
  between libraries, folder matching, cleanup.
- [backend/AGENTS.md](backend/AGENTS.md): conventions for working on the backend.

## Quick start (development)

```bash
cp .env.example .env
# In .env, set POSTGRES_PASSWORD to a random hex value,
# e.g. generated with: openssl rand -hex 32
docker compose up -d --build
# Interface: http://localhost:8080
```

Docker and the Compose plugin must be installed and running.
`/api/health` checks that the API is running, `/api/ready` also checks the
database. `docker compose down` stops the stack; the database and model
volumes and `./data` are kept. Do not change the database password after the
first start without adapting the existing database.

There is no authentication yet: the stack is meant for local development only,
and the port is reachable via localhost only. Do not expose it publicly.

### Development with automatic reload

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build --watch
```

Changes to the Python package restart the API and worker, changes to the
frontend rebuild the proxy. With `--profile local-ai-cpu` before `up`, Ollama
starts as well. PostgreSQL is then reachable at `127.0.0.1:5435`
(`POSTGRES_PORT` in `.env`). The development Compose file enables the API
(`DEV_API_ENABLED`), which is otherwise disabled without authentication.

The API runs migrations on startup; the worker waits for the current schema.
Until the first release there is only the initial migration
`backend/migrations/versions/0001_initial.py`: schema changes go directly
there, after which local data must be reset.

### Tenants

Each tenant has its own library: documents, photos, folders, settings,
attribute vocabulary, and files under `data/tenants/<tenant-id>/`. PostgreSQL
row-level security keeps tenants apart; identical files are deduplicated only
within a tenant. Until authentication exists, the development API serves one
tenant, `DEV_TENANT` (default `default`), which it creates on startup. More
tenants are created with:

```bash
docker compose exec app python -m paperlark.tenants create smith --name "Smith family"
docker compose exec app python -m paperlark.tenants list
```

To use another tenant in the interface, set `DEV_TENANT` to its slug and
restart the app. The worker processes jobs of all tenants.

### Resetting local development data

```bash
python3 scripts/reset_dev.py
```

**Warning:** after you type `RESET`, the script drops the entire database
schema with all data as well as `data/tenants` – including the original
files. `.env`, other contents of `data`, and the model volume are kept. The
Compose database must be running; the script stops running API and worker
containers and starts them again afterwards.

## Interface and API

The interface has four areas: **Documents** (folder tree, inbox, unfiled
documents, trash, details), **Media library** (gallery by month), **Uploads**
(uploading and the result of each step, which can be rerun individually), and
**Settings** (language and description of the owner).

How files are received, analyzed, filed, and moved is described in
[PIPELINE.md](docs/PIPELINE.md). The endpoints at a glance:

| Endpoint | Purpose |
|---|---|
| `POST /api/uploads?filename=…&library=documents\|photos` | Upload a file; optionally `folder`, `inbox`, `modified_at`. A new version names `document_id` and `expected_revision` instead. |
| `GET /api/uploads/{id}`, `…/preview`, `POST …/steps/{step}` | State and result of each step, preview, run a single step (development) |
| `GET`/`POST /api/folders`, `PATCH`/`DELETE /api/folders/{id}`, `GET …/documents` | Create, change, delete folders of both libraries (`?library=` filters), read their contents |
| `GET /api/documents?open=true\|inbox=true\|trash=true` | Unfiled documents with suggestions, inbox, trash |
| `GET`/`PATCH`/`DELETE /api/documents/{id}`, `POST …/restore`, `…/download`, `…/preview` | View, rename, move to the other library (`{"library": …}`), delete, restore |
| `PUT`/`DELETE /api/documents/{id}/folders/{folder_id}` | Put into or take out of a folder (a folder of the other library: move) |
| `GET /api/suggestions/new-folders`, `POST …/accept`, `POST …/dismiss` | Accept or dismiss suggested new folders |
| `GET /api/media?after=…`, `GET /api/media/months` | Photos newest first, months of the timeline |
| `GET /api/snapshot`, `GET /api/changes?since=…` | Initial state and change feed for a future sync client |
| `GET`/`PUT /api/settings` | Language and description of the owner |

Changing requests need the header `X-Paperlark-Request: 1` (protection against
cross-site requests to localhost).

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

## Local model

Paperlark needs an Ollama endpoint for its vision, text, and embedding models.
`MODEL_URL` sets it, `VISION_MODEL` the model for pages and photos, `TEXT_MODEL`
the one for facts and folder matching, `EMBEDDING_MODEL` the one for semantic
search.

**On a Mac (recommended): Ollama as an app.** It uses the Mac's GPU and is many
times faster than the container. Install or copy `Ollama.app` (it runs without
admin rights; the command-line tool it offers to install is not needed), start
it, pull the models, and point Paperlark to it in `.env`:

```bash
~/Applications/Ollama.app/Contents/Resources/ollama pull qwen3.5:9b
~/Applications/Ollama.app/Contents/Resources/ollama pull qwen3-embedding:0.6b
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
deploy/     Proxy configuration
docs/       Architecture and pipeline
scripts/    Tests and resetting development data
```

## License

Still open (AGPL-3.0 or Apache-2.0, see architecture, open points).
