"""The complete schema.

Until Paperlark is first deployed this is the only migration: schema changes go
here, and local databases are recreated with `scripts/reset_dev.py`.
"""

import json

from alembic import op
from sqlalchemy import text

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# A relative folder path: no empty, dot, or padded segments, no control characters.
FOLDER_PATH = r"""
    length({column}) BETWEEN 1 AND 1000
    AND {column} ~ '^[^/]+(/[^/]+)*$'
    AND {column} !~ '[\\[:cntrl:]]'
    AND {column} !~ '(^|/)\s|\s($|/)'
    AND NOT string_to_array({column}, '/') && ARRAY['.', '..']
"""

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;

CREATE FUNCTION paperlark_valid_name(value text) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT value IS NOT NULL
        AND length(btrim(value)) BETWEEN 1 AND 255
        AND value !~ '[/\\\\[:cntrl:]]'
        AND value NOT IN ('.', '..')
$$;

-- Labels in every interface language, e.g. {{"de": "Betrag", "en": "Amount"}}.
CREATE FUNCTION paperlark_localized(value jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT coalesce(
        jsonb_typeof(value) = 'object'
        AND value - 'de' - 'en' = '{{}}'::jsonb
        AND jsonb_typeof(value->'de') = 'string' AND length(btrim(value->>'de')) > 0
        AND jsonb_typeof(value->'en') = 'string' AND length(btrim(value->>'en')) > 0,
        false
    )
$$;

-- Jobs ----------------------------------------------------------------------

CREATE TABLE jobs (
    id uuid PRIMARY KEY,
    kind text NOT NULL,
    payload jsonb NOT NULL,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    priority integer NOT NULL DEFAULT 0,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_token uuid,
    lease_expires_at timestamptz,
    -- A coalesced job asked to run again while it was running.
    rerun boolean NOT NULL DEFAULT false,
    result jsonb,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX jobs_claim_idx ON jobs (status, available_at, priority DESC, created_at);

-- Settings and vocabulary -----------------------------------------------------

CREATE TABLE settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    language text NOT NULL DEFAULT 'de' CHECK (language IN ('de', 'en')),
    profile text NOT NULL DEFAULT '' CHECK (length(profile) <= 4000),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE attribute_keys (
    key text PRIMARY KEY CHECK (key ~ '^[a-z][a-z0-9_]{{1,39}}$'),
    value_type text NOT NULL CHECK (value_type IN ('text', 'date', 'number')),
    description text NOT NULL CHECK (length(btrim(description)) BETWEEN 1 AND 300),
    labels jsonb NOT NULL CHECK (paperlark_localized(labels)),
    builtin boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Contents: the stored bytes, once per hash, and what is read from them alone --

CREATE TABLE contents (
    id uuid PRIMARY KEY,
    sha256 text NOT NULL UNIQUE CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    format text NOT NULL CHECK (length(format) > 0),
    mime_type text NOT NULL CHECK (length(mime_type) > 0),
    archive_path text NOT NULL UNIQUE,
    technical jsonb CHECK (technical IS NULL OR jsonb_typeof(technical) = 'object'),
    preview_path text,
    -- Capture time from the file's metadata, in the local time it states.
    captured_at timestamp,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- The library: documents, folders, memberships --------------------------------

CREATE TABLE documents (
    id uuid PRIMARY KEY,
    content_id uuid NOT NULL REFERENCES contents (id),
    filename text NOT NULL CHECK (paperlark_valid_name(filename)),
    library text NOT NULL CHECK (library IN ('documents', 'photos')),
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    inbox boolean NOT NULL DEFAULT false,
    -- The day a photo was taken; it names the photo's date folder YYYY/YYYY-MM.
    taken_on date,
    -- The current analysis of its content by its library's pipeline; none while
    -- a moved document is analyzed again.
    analysis_id uuid,
    -- Fingerprints of the folder state the latest match saw (library/knowledge.py).
    matched_definitions text,
    matched_knowledge text,
    deleted_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT documents_photo_day CHECK ((library = 'photos') = (taken_on IS NOT NULL))
);
CREATE INDEX documents_content_idx ON documents (content_id);
CREATE INDEX documents_library_idx ON documents (library, deleted_at);
CREATE INDEX documents_media_idx ON documents (taken_on DESC, created_at DESC)
    WHERE library = 'photos' AND deleted_at IS NULL;

-- Each library has its own folder tree; a subfolder belongs to its parent's library.
CREATE TABLE folders (
    id uuid PRIMARY KEY,
    library text NOT NULL CHECK (library IN ('documents', 'photos')),
    parent_id uuid REFERENCES folders (id) ON DELETE CASCADE CHECK (parent_id IS DISTINCT FROM id),
    name text NOT NULL CHECK (
        length(name) BETWEEN 1 AND 255 AND name !~ '[/\\\\[:cntrl:]]'
        AND name !~ '^\\s|\\s$' AND name NOT IN ('.', '..')
    ),
    description text CHECK (length(description) <= 1000),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX folders_name_unique
    ON folders (library, coalesce(parent_id, '00000000-0000-0000-0000-000000000000'), lower(name));

CREATE FUNCTION paperlark_folder_no_cycle() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.parent_id IS NOT NULL AND EXISTS (
        WITH RECURSIVE ancestors(id, parent_id) AS (
            SELECT id, parent_id FROM folders WHERE id = NEW.parent_id
            UNION ALL
            SELECT f.id, f.parent_id FROM folders f JOIN ancestors a ON f.id = a.parent_id
        )
        SELECT 1 FROM ancestors WHERE id = NEW.id
    ) THEN
        RAISE EXCEPTION 'folder cycle' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER folders_no_cycle BEFORE INSERT OR UPDATE OF parent_id ON folders
    FOR EACH ROW EXECUTE FUNCTION paperlark_folder_no_cycle();

CREATE TABLE memberships (
    document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    folder_id uuid NOT NULL REFERENCES folders (id) ON DELETE CASCADE,
    -- Only the matcher writes automatic memberships; manual and rejected are the user's.
    -- A photo has exactly one membership, always manual, in a folder of the photos tree.
    kind text NOT NULL CHECK (kind IN ('manual', 'automatic', 'rejected')),
    -- The name in this folder; " (2)" where the document's name is taken.
    filename text NOT NULL CHECK (paperlark_valid_name(filename)),
    reason text CHECK (length(reason) <= 1000),
    -- The document is deleted; restoring it brings the membership back.
    trashed boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, folder_id)
);
CREATE INDEX memberships_folder_idx ON memberships (folder_id, kind);
CREATE UNIQUE INDEX memberships_name_unique ON memberships (folder_id, lower(filename))
    WHERE kind <> 'rejected' AND NOT trashed;

-- What the latest match proposed for an open document: an existing folder or a new path.
CREATE TABLE suggestions (
    id uuid PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    folder_id uuid REFERENCES folders (id) ON DELETE CASCADE,
    new_path text CHECK ({FOLDER_PATH.format(column="new_path")}),
    reason text NOT NULL CHECK (length(reason) <= 1000),
    -- Order of the model's answer.
    position integer NOT NULL CHECK (position >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((folder_id IS NULL) <> (new_path IS NULL))
);
CREATE UNIQUE INDEX suggestions_folder_unique ON suggestions (document_id, folder_id)
    WHERE folder_id IS NOT NULL;
CREATE UNIQUE INDEX suggestions_new_path_unique ON suggestions (document_id, lower(new_path))
    WHERE new_path IS NOT NULL;
CREATE INDEX suggestions_new_path_idx ON suggestions (lower(new_path)) WHERE new_path IS NOT NULL;

-- New folders the user declined; they are not proposed again.
CREATE TABLE dismissed_folder_paths (
    path text NOT NULL CHECK ({FOLDER_PATH.format(column="path")}),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX dismissed_folder_paths_unique ON dismissed_folder_paths (lower(path));

-- Change feed for sync clients; every library writer takes the changes lock first.
CREATE TABLE changes (
    id bigserial PRIMARY KEY,
    kind text NOT NULL,
    document_id uuid,
    folder_id uuid,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Uploads and their pipeline runs --------------------------------------------

CREATE TABLE uploads (
    id uuid PRIMARY KEY,
    -- A received file, or a document the user moved to the other library: it
    -- runs through that library's pipeline from the analysis on.
    origin text NOT NULL DEFAULT 'upload' CHECK (origin IN ('upload', 'move')),
    original_filename text NOT NULL
        CHECK (length(original_filename) BETWEEN 1 AND 255 AND btrim(original_filename) <> ''),
    declared_mime_type text CHECK (length(declared_mime_type) <= 255),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    -- The library whose pipeline runs. A new file goes to the folder the user
    -- put it in, or to the inbox (documents are then named and filed
    -- automatically); without either, a document lies in the root and a photo
    -- in its date folder. An update runs the pipeline of its document's library.
    library text NOT NULL CHECK (library IN ('documents', 'photos')),
    folder_path text CHECK ({FOLDER_PATH.format(column="folder_path")}),
    inbox boolean NOT NULL DEFAULT false,
    -- An update replaces this document's content if it is still at the expected revision.
    target_document_id uuid REFERENCES documents (id),
    expected_revision integer CHECK (expected_revision > 0),
    -- When the client last modified the file, in its local time.
    client_modified_at timestamp,
    -- What validation identified from the bytes.
    format text CHECK (length(format) > 0),
    mime_type text CHECK (length(mime_type) > 0),
    content_id uuid REFERENCES contents (id),
    -- The document the upload created or updated, or the moved document.
    document_id uuid REFERENCES documents (id),
    state text NOT NULL DEFAULT 'received'
        CHECK (state IN ('received', 'processing', 'filed', 'failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uploads_target CHECK (
        (target_document_id IS NULL) = (expected_revision IS NULL)
        AND (folder_path IS NULL OR NOT inbox)
        AND (target_document_id IS NULL OR (folder_path IS NULL AND NOT inbox))
    ),
    CONSTRAINT uploads_move CHECK (
        origin = 'upload' OR (
            content_id IS NOT NULL AND document_id IS NOT NULL AND target_document_id IS NULL
            AND folder_path IS NULL AND NOT inbox
        )
    )
);
CREATE INDEX uploads_content_idx ON uploads (content_id);
CREATE INDEX uploads_document_idx ON uploads (document_id);
CREATE INDEX uploads_target_document_idx ON uploads (target_document_id);

CREATE TABLE step_runs (
    upload_id uuid NOT NULL REFERENCES uploads (id) ON DELETE CASCADE,
    step text NOT NULL,
    status text NOT NULL CHECK (status IN ('succeeded', 'failed', 'skipped')),
    -- A small summary only; domain data lives in its own tables.
    result jsonb CHECK (result IS NULL OR jsonb_typeof(result) = 'object'),
    error_code text,
    message text,
    finished_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (upload_id, step)
);

-- Analyses: what one pipeline run read from a content -------------------------
-- Each run (an upload, or a move to the other library) analyzes the content
-- anew with its library's pipeline; nothing is shared between documents.

CREATE TABLE analyses (
    id uuid PRIMARY KEY REFERENCES uploads (id) ON DELETE CASCADE,
    library text NOT NULL CHECK (library IN ('documents', 'photos')),
    -- Documents only: the name the facts propose for the inbox.
    proposed_filename text
        CHECK (proposed_filename IS NULL OR paperlark_valid_name(proposed_filename)),
    facts_model text CHECK (length(facts_model) > 0),
    facts_prompt_version integer CHECK (facts_prompt_version > 0),
    embedding_model text CHECK (length(embedding_model) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT analyses_facts_provenance CHECK ((facts_model IS NULL) = (facts_prompt_version IS NULL)),
    CONSTRAINT analyses_photo_name CHECK (library = 'documents' OR proposed_filename IS NULL)
);
ALTER TABLE documents ADD CONSTRAINT documents_analysis_fk
    FOREIGN KEY (analysis_id) REFERENCES analyses (id) ON DELETE SET NULL;
CREATE INDEX documents_analysis_idx ON documents (analysis_id);

CREATE TABLE analysis_pages (
    analysis_id uuid NOT NULL REFERENCES analyses (id) ON DELETE CASCADE,
    page integer NOT NULL CHECK (page > 0),
    text text NOT NULL DEFAULT '',
    description text,
    source text NOT NULL CHECK (source IN ('text_layer', 'vision', 'plain', 'html')),
    model text,
    search tsvector GENERATED ALWAYS AS (
        to_tsvector('simple', text || ' ' || coalesce(description, ''))
    ) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (analysis_id, page),
    CHECK ((source = 'vision') = (model IS NOT NULL))
);
CREATE INDEX analysis_pages_search_idx ON analysis_pages USING gin (search);

-- Must match DIMENSION in pipeline/steps/embeddings.py.
CREATE TABLE analysis_chunks (
    analysis_id uuid NOT NULL REFERENCES analyses (id) ON DELETE CASCADE,
    chunk integer NOT NULL CHECK (chunk >= 0),
    page_from integer NOT NULL CHECK (page_from > 0),
    page_to integer NOT NULL,
    text text NOT NULL,
    embedding vector(1024) NOT NULL,
    model text NOT NULL CHECK (length(model) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (analysis_id, chunk),
    CHECK (page_to >= page_from)
);
CREATE INDEX analysis_chunks_embedding_idx ON analysis_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX analysis_chunks_model_idx ON analysis_chunks (model);

CREATE TABLE analysis_attributes (
    analysis_id uuid NOT NULL REFERENCES analyses (id) ON DELETE CASCADE,
    key text NOT NULL REFERENCES attribute_keys (key),
    value text NOT NULL CHECK (length(btrim(value)) BETWEEN 1 AND 500),
    value_date date,
    value_number numeric,
    PRIMARY KEY (analysis_id, key)
);
CREATE INDEX analysis_attributes_value_idx ON analysis_attributes (key, lower(value));

CREATE TABLE analysis_tags (
    analysis_id uuid NOT NULL REFERENCES analyses (id) ON DELETE CASCADE,
    tag text NOT NULL CHECK (length(btrim(tag)) BETWEEN 1 AND 60),
    PRIMARY KEY (analysis_id, tag)
);
CREATE INDEX analysis_tags_tag_idx ON analysis_tags (lower(tag));
"""

ATTRIBUTE_KEYS = {
    "account_number": ("text", "The owner's identifier at the partner, such as a customer, contract, policy, or membership number.", "Kunden-/Vertragsnummer", "Account number"),
    "amount": ("number", "Total amount stated on the document.", "Betrag", "Amount"),
    "cancellation_deadline": ("date", "Last date to cancel or give notice.", "Kündigungsfrist", "Cancellation deadline"),
    "currency": ("text", "ISO currency code of the amount.", "Währung", "Currency"),
    "document_date": ("date", "Date the document itself states.", "Dokumentdatum", "Document date"),
    "document_number": ("text", "The document's own number, such as an invoice, order, quote, or delivery note number.", "Dokumentnummer", "Document number"),
    "document_type": ("text", "Kind of document, from the fixed list of document types.", "Dokumentart", "Document type"),
    "due_date": ("date", "Payment due date.", "Fällig am", "Due date"),
    "event": ("text", "Occasion or event, such as a trip, wedding, or conference.", "Anlass", "Event"),
    "item": ("text", "Item concerned, such as a vehicle, device, or property.", "Gegenstand", "Item"),
    "item_id": ("text", "Identifier of the item concerned, such as a license plate, serial number, or meter number.", "Objektkennung", "Item ID"),
    "location": ("text", "Place shown in or concerned by the document or photo.", "Ort", "Location"),
    "net_amount": ("number", "Amount before tax.", "Nettobetrag", "Net amount"),
    "period_end": ("date", "Last day of the period covered.", "Zeitraum bis", "Period end"),
    "period_start": ("date", "First day of the period covered.", "Zeitraum von", "Period start"),
    "partner": ("text", "The organization or person the document is with, other than the owner: usually the sender of something received, the recipient of something sent.", "Partner", "Partner"),
    "person": ("text", "Person or people concerned, comma-separated, such as a household member, employee, or patient.", "Person", "Person"),
    "project": ("text", "Project the document belongs to.", "Projekt", "Project"),
    "reference": ("text", "Number or reference of something else the document refers to, such as a file reference, case or ticket number, or a referenced order.", "Bezug", "Reference"),
    "subject": ("text", "Subject of the document or motif of the photo in a few words.", "Betreff", "Subject"),
    "summary": ("text", "One or two sentences summarizing the document or photo.", "Zusammenfassung", "Summary"),
    "tax_amount": ("number", "Tax amount, such as VAT.", "Steuerbetrag", "Tax amount"),
    "tax_year": ("number", "Tax or financial year the document concerns.", "Steuerjahr", "Tax year"),
    "valid_from": ("date", "Date from which the document or contract applies.", "Gültig ab", "Valid from"),
    "valid_until": ("date", "Date until which the document, contract, or warranty applies.", "Gültig bis", "Valid until"),
}


def upgrade() -> None:
    op.execute(SCHEMA)
    bind = op.get_bind()
    for key, (value_type, description, german, english) in ATTRIBUTE_KEYS.items():
        bind.execute(
            text(
                "INSERT INTO attribute_keys (key, value_type, description, labels, builtin) "
                "VALUES (:key, :value_type, :description, CAST(:labels AS jsonb), true)"
            ),
            {
                "key": key, "value_type": value_type, "description": description,
                "labels": json.dumps({"de": german, "en": english}, ensure_ascii=False),
            },
        )


def downgrade() -> None:
    raise NotImplementedError("Recreate the database with scripts/reset_dev.py")
