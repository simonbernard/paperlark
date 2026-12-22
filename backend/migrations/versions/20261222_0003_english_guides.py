from alembic import op

revision = "20261222_0003"
down_revision = "20261222_0002"
branch_labels = None
depends_on = None

# One English guide per preset; preset display names live in the frontend.
SCHEMA = """
DROP TABLE settings;
DROP TABLE folder_presets;

-- Texts are synchronized from paperlark/presets on startup.
CREATE TABLE folder_presets (
    id text NOT NULL CHECK (id ~ '^[a-z][a-z0-9_]*$'),
    version integer NOT NULL CHECK (version > 0),
    guide text NOT NULL CHECK (length(btrim(guide)) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, version)
);

-- Single row, created when a preset is chosen. language selects file names and
-- the default UI language; guide is an editable copy in any language.
CREATE TABLE settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    preset_id text NOT NULL,
    preset_version integer NOT NULL,
    language text NOT NULL CHECK (language IN ('de', 'en')),
    guide text NOT NULL CHECK (length(btrim(guide)) > 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (preset_id, preset_version) REFERENCES folder_presets (id, version)
);
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    raise NotImplementedError("The guide simplification cannot be downgraded")
