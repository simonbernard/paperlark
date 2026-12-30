# Backend rules

- API and worker are separate processes in the same Python package and image.
- HTTP routers and job handlers stay thin; shared domain logic belongs neither
  in the router nor in the worker loop.
- Configuration comes from environment variables and is validated centrally.
  Never log credentials, document contents, or model prompts.
- Database changes go through Alembic. The API runs migrations on startup
  before accepting requests; the worker waits for the current schema. Until
  the first release, schema changes usually go directly into
  `migrations/versions/0001_initial.py`, local data is reset with
  `scripts/reset_dev.py`, and code for old data or older workers is dropped;
  a small change that should keep local data gets its own migration instead.
  From the first release on, migrations are versioned and backward compatible.
- Tenants are separate libraries in one installation (`db/tenancy.py`).
  Every tenant-owned table has `tenant_id` (default `paperlark_tenant()`, the
  connection's `paperlark.tenant_id`) and a row-level security policy; pool
  connections act as `paperlark_app`, which the policies apply to. Tenant code
  reaches the database only through a `TenantPool` (API: `api/access.py`,
  worker: one per job's tenant), never through the plain pool, and does not
  filter by `tenant_id` by hand. References between tenant-owned tables are
  composite foreign keys including `tenant_id`, because foreign key checks
  bypass row-level security; unique constraints and `ON CONFLICT` targets
  include `tenant_id`. Only the worker reads `jobs` across tenants.
- PostgreSQL is the job queue. Claim jobs atomically with
  `FOR UPDATE SKIP LOCKED`; claims must expire and be renewable.
- Jobs may run more than once. Handlers and their external side effects must
  be idempotent; expired workers must no longer complete results or failures
  as current work.
- Originals and derived files live together under
  `data/tenants/<tenant-id>/archive/<first-two-hash-characters>/`; archive
  paths in the database are relative to the tenant's directory
  (`StepContext.data_dir`). The database is authoritative; the pipeline writes
  no JSON sidecars.
- What derives from the bytes alone (technical data, text, search index,
  embeddings) belongs to `contents` and is produced only once per hash and
  tenant; file name, library, and user decisions belong to `documents`,
  folder assignments to `memberships`. Matching changes only automatic
  memberships; manual and rejected ones are set by the user alone. Library
  rules live in `paperlark/library/`, not in the API or steps; this includes
  where an upload goes and what it is called (`library/placement.py`).
  `library/` imports nothing from `pipeline/` or `jobs/`.
- What belongs to the content may depend only on the bytes: an upload's file
  name, date, or target never flow into technical data, text, or facts. What
  depends on them is decided by registration per upload. Byte-identical
  uploads get their own `uploads` rows without storing the original again.
- Every transaction that changes folders, documents, or memberships first
  calls `library.changes.lock()` (per tenant) and logs through
  `changes.record()`, so the change feed stays gapless. Lock order everywhere:
  library lock, then job fence (steps take their locks in `Step.lock`, before
  the runner's fence).
- User decisions are memberships (`manual`, `rejected`), a document's library,
  and dismissed new folder paths. Paperlark never changes the library by
  itself; only the user moves between documents and photos
  (`pipeline/moves.py`), then the new library's pipeline analyzes the file
  again. Folders belong to one library; a photo has exactly one (manual)
  membership in a photo folder, without a choice in the date folder
  `YYYY/YYYY-MM` (a normal folder, created when needed). Photos are never
  matched. Suggestions are never cleaned up but filtered when read
  (`suggestions.visible`).
- Whether a document is matched again is decided solely by the fingerprints
  from `library/knowledge.py` (`knowledge.stale`), not timestamps. A match
  result is stored only through `matching.apply`, which discards outdated
  answers (different analysis, different folder knowledge).
- Documents and photos have separate pipelines; only validation, archiving,
  technical data, and embeddings are shared. Library-specific steps live under
  `pipeline/steps/documents/` and `pipeline/steps/photos/`, their composition
  in `pipeline/steps/__init__.py` (`PIPELINES`). A step runs only when all
  earlier steps of its pipeline are done.
- Only original bytes and technical data belong to the content (`contents`).
  Everything analyzed belongs to the run's analysis (`analyses`, ID = run ID):
  text in `analysis_pages.text` (not in JSONB), attributes including the
  partner in `analysis_attributes` and `analysis_tags`, embeddings in
  `analysis_chunks`. Every run analyzes anew; nothing is reused between
  uploads. Registration makes the analysis the document's current one
  (`documents.attach_analysis`) if the document still fits it.
- A pipeline step is a `Step` subclass. `load` reads the database and files,
  `run` works without database access, `save` writes the step's domain data
  in one transaction; `step_runs` gets only the small summary. Order, locks,
  errors, and run state are handled by `pipeline/runner.py` alone.
- Format-specific logic belongs in `pipeline/formats/<format>.py` and is
  registered in `pipeline/formats/__init__.py`; formats do not call models.
  Model calls go through the `ModelClient` from `core/models.py`.
- Remove incoming files only after archiving (written atomically, fsync) and
  commit (step 2). After exhausted attempts or permanent errors, move failed
  files to the tenant's `failed/` without overwriting; keep changed files. An
  upload's status reads only the database.
- Changes through the API and registrations request the library job
  (`jobs/library_match.request`, one coalesced job per tenant); the matcher's
  own changes do not. Upload jobs have higher priority; long jobs yield after
  each unit when a higher-priority job waits.
- Search (`paperlark/search/`) turns every query into a `SearchPlan`; only
  that validated plan becomes SQL, with values as parameters. The model never
  writes SQL, and its conditions are checked against the tenant's vocabulary.
- Long-running processing and external model calls do not belong in an open
  database transaction. Errors and retries must be visible and bounded.
- `/api/health` stays a simple liveness check; `/api/ready` checks the
  database connection. Other productive routers depend on
  `require_authenticated` and use the authenticated session's tenant;
  login and changing requests require the header `X-Paperlark-Request`.
- Error responses are `{"detail", "code", "params"}` (`api/errors.py`); the
  frontend shows its own text in the library's language for `code`, and
  `detail` is only the English fallback. Raise `ApiError` in routers; errors a
  user can meet from the domain are `UserError`s (`core/errors.py`, e.g.
  `InvalidInput`) with a stable `code`, and a new code needs a frontend text.
- Cover new features with targeted tests. Run database tests only against an
  isolated test database, never against existing user data: `scripts/test.sh`
  starts its own. Tests replace the model with the `FakeModelClient` from
  `tests/fakes.py`, not by patching module paths. A few tests marked `model`
  call the configured models (`PAPERLARK_MODEL_TESTS=1`); they run before
  changes to prompts and models.
