from alembic import op

revision = "20261222_0002"
down_revision = "20261222_0001"
branch_labels = None
depends_on = None

# Presets become plain-text filing guides; folder names are stored per language.
# The language list must match paperlark.core.languages.LANGUAGES.
SCHEMA = """
CREATE FUNCTION paperlark_valid_name(value text) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT value IS NOT NULL
        AND length(btrim(value)) BETWEEN 1 AND 255
        AND value !~ '[/\\\\[:cntrl:]]'
        AND value NOT IN ('.', '..')
$$;

CREATE FUNCTION paperlark_localized(value jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_typeof(value) = 'object'
        AND value - 'de' - 'en' = '{}'::jsonb
        AND jsonb_typeof(value->'de') = 'string' AND length(btrim(value->>'de')) > 0
        AND jsonb_typeof(value->'en') = 'string' AND length(btrim(value->>'en')) > 0
$$;

CREATE FUNCTION paperlark_valid_names(value jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT paperlark_localized(value)
        AND paperlark_valid_name(value->>'de')
        AND paperlark_valid_name(value->>'en')
$$;

CREATE FUNCTION paperlark_valid_name_list(value jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT jsonb_typeof(value) = 'array'
        AND coalesce(
            (SELECT bool_and(paperlark_valid_names(item)) FROM jsonb_array_elements(value) AS item),
            true
        )
$$;

DROP TABLE destination_proposals;
DROP TABLE settings;

ALTER TABLE folders
    DROP COLUMN concept_key,
    DROP COLUMN name,
    DROP COLUMN number,
    ADD COLUMN names jsonb NOT NULL CHECK (paperlark_valid_names(names));
CREATE UNIQUE INDEX folders_name_de_unique ON folders (parent_id, lower(names->>'de'))
    NULLS NOT DISTINCT;
CREATE UNIQUE INDEX folders_name_en_unique ON folders (parent_id, lower(names->>'en'))
    NULLS NOT DISTINCT;

DROP TABLE folder_concepts;
DROP TABLE folder_presets;

-- Texts are synchronized from paperlark/presets on startup.
CREATE TABLE folder_presets (
    id text NOT NULL CHECK (id ~ '^[a-z][a-z0-9_]*$'),
    version integer NOT NULL CHECK (version > 0),
    names jsonb NOT NULL CHECK (paperlark_localized(names)),
    guides jsonb NOT NULL CHECK (paperlark_localized(guides)),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, version)
);

-- Single row, created when the household chooses a preset; guide is an editable copy.
CREATE TABLE settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    preset_id text NOT NULL,
    preset_version integer NOT NULL,
    language text NOT NULL CHECK (language IN ('de', 'en')),
    guide text NOT NULL CHECK (length(btrim(guide)) > 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (preset_id, preset_version) REFERENCES folder_presets (id, version)
);

CREATE TABLE destination_proposals (
    upload_id uuid PRIMARY KEY REFERENCES uploads (id) ON DELETE CASCADE,
    parent_folder_id uuid REFERENCES folders (id),
    new_folders jsonb NOT NULL DEFAULT '[]' CHECK (paperlark_valid_name_list(new_folders)),
    filename text NOT NULL CHECK (paperlark_valid_name(filename)),
    document_date date,
    reason text NOT NULL,
    model text NOT NULL CHECK (length(model) > 0),
    prompt_version integer NOT NULL CHECK (prompt_version > 0),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    CHECK ((status = 'pending') = (decided_at IS NULL)),
    CHECK (parent_folder_id IS NOT NULL OR jsonb_array_length(new_folders) > 0)
);
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    raise NotImplementedError("The preset rework cannot be downgraded")
