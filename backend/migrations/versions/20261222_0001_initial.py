import json
from typing import Any

from alembic import op
from sqlalchemy import text

revision = "20261222_0001"
down_revision = None
branch_labels = None
depends_on = None


CONCEPTS = {
    "preset.para": ("PARA", "PARA"),
    "preset.thematic.filing": ("Thematischer Aktenplan", "Thematic filing plan"),
    "preset.johnny.decimal": ("Johnny.Decimal", "Johnny.Decimal"),
    "para.projects": ("Projekte", "Projects"),
    "para.areas": ("Bereiche", "Areas"),
    "para.resources": ("Ressourcen", "Resources"),
    "para.archive": ("Archiv", "Archive"),
    "project.home": ("Wohnen", "Home"),
    "project.travel": ("Reisen", "Travel"),
    "project.education": ("Bildung", "Education"),
    "project.work": ("Arbeit", "Work"),
    "project.completed": ("Abgeschlossene Projekte", "Completed projects"),
    "para.inactive": ("Inaktive Inhalte", "Inactive items"),
    "finance": ("Finanzen", "Finance"),
    "finance.banking": ("Banking", "Banking"),
    "finance.tax": ("Steuern", "Taxes"),
    "finance.insurance": ("Versicherungen", "Insurance"),
    "home": ("Wohnen", "Home"),
    "home.contracts": ("Verträge", "Contracts"),
    "home.utilities": ("Versorgung und Nebenkosten", "Utilities"),
    "home.maintenance": ("Instandhaltung", "Maintenance"),
    "home.property": ("Immobilien", "Property"),
    "health": ("Gesundheit", "Health"),
    "health.records": ("Gesundheitsunterlagen", "Health records"),
    "work": ("Arbeit und Bildung", "Work and education"),
    "work.employment": ("Beschäftigung", "Employment"),
    "work.learning": ("Weiterbildung", "Professional development"),
    "mobility": ("Mobilität", "Mobility"),
    "mobility.vehicle": ("Fahrzeuge", "Vehicles"),
    "authorities": ("Behörden", "Authorities"),
    "personal.documents": ("Persönliche Unterlagen", "Personal documents"),
    "reference.manuals": ("Anleitungen", "Manuals"),
    "learning": ("Lernen und Wissen", "Learning and knowledge"),
    "recipes": ("Rezepte", "Recipes"),
    "purchases": ("Käufe", "Purchases"),
    "purchases.warranties": ("Garantien und Belege", "Warranties and receipts"),
    "digital": ("Digitale Dienste", "Digital services"),
    "digital.accounts": ("Konten", "Accounts"),
    "digital.subscriptions": ("Abonnements", "Subscriptions"),
    "household.admin": ("Haushaltsverwaltung", "Household administration"),
    "area.household": ("Haushalt", "Household"),
    "area.finance": ("Finanzen", "Finance"),
    "area.work.learning": ("Arbeit und Bildung", "Work and learning"),
    "area.health.authorities": ("Gesundheit und Behörden", "Health and authorities"),
    "area.mobility.purchases": ("Mobilität und Käufe", "Mobility and purchases"),
}


def folder(
    key: str, children: list[dict[str, Any]] | None = None, **attributes: Any
) -> dict[str, Any]:
    result: dict[str, Any] = {"key": key}
    if children is not None:
        result["children"] = children
    result.update(attributes)
    return result


PRESETS = {
    "para": {
        "name_key": "preset.para",
        "rules": {
            "max_depth": 3,
            "new_folder_requires_approval": True,
            "new_concept_requires_review": True,
            "personal_data_required": False,
            "allow_unsorted": False,
        },
        "folders": [
            folder(
                "para.projects",
                [
                    folder("project.home"),
                    folder("project.travel"),
                    folder("project.education"),
                    folder("project.work"),
                    folder("project.completed"),
                ],
            ),
            folder(
                "para.areas",
                [
                    folder("finance"),
                    folder("home"),
                    folder("health"),
                    folder("work"),
                    folder("mobility"),
                    folder("authorities"),
                ],
            ),
            folder(
                "para.resources",
                [folder("reference.manuals"), folder("learning"), folder("recipes")],
            ),
            folder("para.archive", [folder("para.inactive")]),
        ],
    },
    "thematic_filing": {
        "name_key": "preset.thematic.filing",
        "rules": {
            "max_depth": 3,
            "new_folder_requires_approval": True,
            "new_concept_requires_review": True,
            "personal_data_required": False,
            "allow_unsorted": False,
        },
        "folders": [
            folder("personal.documents"),
            folder("authorities"),
            folder(
                "finance",
                [folder("finance.banking"), folder("finance.tax"), folder("finance.insurance")],
            ),
            folder(
                "home",
                [
                    folder("home.contracts"),
                    folder("home.utilities"),
                    folder("home.maintenance"),
                    folder("home.property"),
                ],
            ),
            folder("health", [folder("health.records")]),
            folder("work", [folder("work.employment"), folder("work.learning")]),
            folder("mobility", [folder("mobility.vehicle")]),
            folder("purchases", [folder("purchases.warranties")]),
            folder("digital", [folder("digital.accounts"), folder("digital.subscriptions")]),
        ],
    },
    "johnny_decimal": {
        "name_key": "preset.johnny.decimal",
        "rules": {
            "max_depth": 3,
            "new_folder_requires_approval": True,
            "new_concept_requires_review": True,
            "personal_data_required": False,
            "allow_unsorted": False,
            "numbering": {
                "area_ranges": [[10, 19], [20, 29], [30, 39], [40, 49], [50, 59]],
                "category_numbers": "unique two-digit numbers within their area range",
                "category_number_starts_after_area_range_start": True,
                "id_format": "NN.NN",
                "id_suffix_range": [1, 99],
                "model_may_propose_numbers": True,
                "validate_range_and_availability_before_create": True,
                "max_categories_per_area": 9,
            },
        },
        "folders": [
            folder(
                "area.household",
                [
                    folder("household.admin", number="11"),
                    folder("home", number="12"),
                    folder("personal.documents", number="13"),
                ],
                number_range=[10, 19],
            ),
            folder(
                "area.finance",
                [
                    folder("finance.banking", number="21"),
                    folder("finance.tax", number="22"),
                    folder("finance.insurance", number="23"),
                ],
                number_range=[20, 29],
            ),
            folder(
                "area.work.learning",
                [
                    folder("work.employment", number="31"),
                    folder("work.learning", number="32"),
                    folder("learning", number="33"),
                ],
                number_range=[30, 39],
            ),
            folder(
                "area.health.authorities",
                [folder("health.records", number="41"), folder("authorities", number="42")],
                number_range=[40, 49],
            ),
            folder(
                "area.mobility.purchases",
                [
                    folder("mobility.vehicle", number="51"),
                    folder("project.travel", number="52"),
                    folder("purchases.warranties", number="53"),
                ],
                number_range=[50, 59],
            ),
        ],
    },
}


FILENAME_CHECK = (
    "length(btrim({column})) BETWEEN 1 AND 255 "
    "AND {column} !~ '[/\\\\[:cntrl:]]' AND {column} NOT IN ('.', '..')"
)

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;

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
    result jsonb,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX jobs_claim_idx ON jobs (status, available_at, priority DESC, created_at);

CREATE TABLE folder_concepts (
    key text PRIMARY KEY CHECK (key ~ '^[a-z][a-z0-9]*([.][a-z0-9]+)*$'),
    labels jsonb NOT NULL CHECK (
        jsonb_typeof(labels) = 'object'
        AND labels ?& ARRAY['de', 'en']
        AND jsonb_typeof(labels->'de') = 'string'
        AND length(btrim(labels->>'de')) > 0
        AND jsonb_typeof(labels->'en') = 'string'
        AND length(btrim(labels->>'en')) > 0
    ),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE folder_presets (
    id text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    definition jsonb NOT NULL CHECK (
        jsonb_typeof(definition) = 'object'
        AND definition ?& ARRAY['folders', 'rules']
        AND jsonb_typeof(definition->'folders') = 'array'
        AND jsonb_typeof(definition->'rules') = 'object'
    ),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, version)
);

-- Single row for the household; absent until a preset is chosen.
CREATE TABLE settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    preset_id text,
    preset_version integer,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((preset_id IS NULL) = (preset_version IS NULL)),
    FOREIGN KEY (preset_id, preset_version) REFERENCES folder_presets (id, version)
);

-- Preset folders carry a concept key (labels are translated in the frontend);
-- custom or model-created folders carry a plain name.
CREATE TABLE folders (
    id uuid PRIMARY KEY,
    parent_id uuid REFERENCES folders (id),
    concept_key text REFERENCES folder_concepts (key),
    name text CHECK (name IS NULL OR ({FILENAME_CHECK.format(column="name")})),
    number text CHECK (number IS NULL OR number ~ '^[0-9]+([.][0-9]+)*$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((concept_key IS NULL) <> (name IS NULL)),
    CHECK (parent_id IS DISTINCT FROM id)
);
CREATE UNIQUE INDEX folders_concept_unique ON folders (parent_id, concept_key)
    NULLS NOT DISTINCT WHERE concept_key IS NOT NULL;
CREATE UNIQUE INDEX folders_name_unique ON folders (parent_id, lower(name))
    NULLS NOT DISTINCT WHERE name IS NOT NULL;

-- Unique original bytes and everything derived only from them.
CREATE TABLE contents (
    id uuid PRIMARY KEY,
    sha256 text NOT NULL UNIQUE CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    format text NOT NULL CHECK (length(format) > 0),
    mime_type text NOT NULL CHECK (length(mime_type) > 0),
    archive_path text NOT NULL UNIQUE,
    technical jsonb CHECK (technical IS NULL OR jsonb_typeof(technical) = 'object'),
    preview_path text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE content_pages (
    content_id uuid NOT NULL REFERENCES contents (id) ON DELETE CASCADE,
    page integer NOT NULL CHECK (page > 0),
    text text NOT NULL DEFAULT '',
    description text,
    source text NOT NULL CHECK (source IN ('text_layer', 'vision', 'plain', 'html')),
    model text,
    search tsvector GENERATED ALWAYS AS (
        to_tsvector('simple'::regconfig, text || ' ' || coalesce(description, ''))
    ) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (content_id, page),
    CHECK ((source = 'vision') = (model IS NOT NULL))
);
CREATE INDEX content_pages_search_idx ON content_pages USING gin (search);

-- The vector dimension is fixed once an embedding model is chosen.
CREATE TABLE content_chunks (
    content_id uuid NOT NULL REFERENCES contents (id) ON DELETE CASCADE,
    chunk integer NOT NULL CHECK (chunk >= 0),
    page_from integer NOT NULL CHECK (page_from > 0),
    page_to integer NOT NULL,
    text text NOT NULL,
    embedding vector NOT NULL,
    model text NOT NULL CHECK (length(model) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (content_id, chunk),
    CHECK (page_to >= page_from)
);

-- Files as the user sees them; an edit switches content_id and bumps revision.
CREATE TABLE documents (
    id uuid PRIMARY KEY,
    content_id uuid NOT NULL REFERENCES contents (id),
    folder_id uuid NOT NULL REFERENCES folders (id),
    filename text NOT NULL CHECK ({FILENAME_CHECK.format(column="filename")}),
    document_date date,
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX documents_filename_unique ON documents (folder_id, lower(filename));
CREATE INDEX documents_content_idx ON documents (content_id);

-- One upload is one pipeline run, for new files and edits of known documents.
CREATE TABLE uploads (
    id uuid PRIMARY KEY,
    original_filename text NOT NULL
        CHECK (length(original_filename) BETWEEN 1 AND 255 AND btrim(original_filename) <> ''),
    declared_mime_type text CHECK (length(declared_mime_type) <= 255),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    source_path text,
    document_id uuid REFERENCES documents (id),
    expected_revision integer CHECK (expected_revision > 0),
    content_id uuid REFERENCES contents (id),
    state text NOT NULL DEFAULT 'received'
        CHECK (state IN ('received', 'processing', 'waiting', 'filed', 'failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (expected_revision IS NULL OR document_id IS NOT NULL)
);
CREATE INDEX uploads_content_idx ON uploads (content_id);
CREATE INDEX uploads_document_idx ON uploads (document_id);

CREATE TABLE step_runs (
    upload_id uuid NOT NULL REFERENCES uploads (id) ON DELETE CASCADE,
    step text NOT NULL,
    status text NOT NULL
        CHECK (status IN ('pending', 'running', 'succeeded', 'failed', 'skipped', 'waiting')),
    result jsonb CHECK (result IS NULL OR jsonb_typeof(result) = 'object'),
    error_code text,
    message text,
    job_id uuid REFERENCES jobs (id) ON DELETE SET NULL,
    started_at timestamptz,
    finished_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (upload_id, step)
);

-- Model output stays here; only approved values are copied to documents.
CREATE TABLE destination_proposals (
    upload_id uuid PRIMARY KEY REFERENCES uploads (id) ON DELETE CASCADE,
    parent_folder_id uuid REFERENCES folders (id),
    new_folders text[] NOT NULL DEFAULT '{{}}',
    filename text NOT NULL CHECK ({FILENAME_CHECK.format(column="filename")}),
    document_date date,
    reason text NOT NULL,
    model text NOT NULL CHECK (length(model) > 0),
    prompt_version integer NOT NULL CHECK (prompt_version > 0),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    CHECK ((status = 'pending') = (decided_at IS NULL)),
    CHECK (parent_folder_id IS NOT NULL OR cardinality(new_folders) > 0)
);
"""


def upgrade() -> None:
    op.execute(SCHEMA)
    bind = op.get_bind()
    for key, (german, english) in CONCEPTS.items():
        labels = json.dumps({"de": german, "en": english}, ensure_ascii=False)
        bind.execute(
            text("INSERT INTO folder_concepts (key, labels) VALUES (:key, CAST(:labels AS jsonb))"),
            {"key": key, "labels": labels},
        )
    for preset_id, definition in PRESETS.items():
        bind.execute(
            text(
                "INSERT INTO folder_presets (id, version, definition) "
                "VALUES (:id, 1, CAST(:definition AS jsonb))"
            ),
            {"id": preset_id, "definition": json.dumps(definition, ensure_ascii=False)},
        )


def downgrade() -> None:
    raise NotImplementedError("The initial schema cannot be downgraded")
