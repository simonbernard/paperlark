from alembic import op

revision = "20261226_0016"
down_revision = "20261222_0015"
branch_labels = None
depends_on = None

FOLDER_PATH = r"""
    length({column}) BETWEEN 1 AND 1000
    AND {column} ~ '^[^/]+(/[^/]+)*$'
    AND {column} !~ '[\\[:cntrl:]]'
    AND {column} !~ '(^|/)\s|\s($|/)'
    AND NOT string_to_array({column}, '/') && ARRAY['.', '..']
"""

# A match remembers the folder state it saw as two fingerprints instead of a
# time: definitions (paths, descriptions) and knowledge (plus profiles and
# examples). Comparing fingerprints is exact regardless of commit order.
SCHEMA = f"""
ALTER TABLE documents
    DROP COLUMN matched_at,
    ADD COLUMN matched_definitions text,
    ADD COLUMN matched_knowledge text,
    -- The user decided the library ("keep as photo", or moved it themselves).
    ADD COLUMN library_confirmed boolean NOT NULL DEFAULT false;

ALTER TABLE folders
    DROP COLUMN definition_version,
    DROP COLUMN definition_changed_at;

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

-- When the file was last modified, in the client's local time (no time zone),
-- like EXIF dates: it dates photos without a date in their bytes.
ALTER TABLE uploads ADD COLUMN client_modified_at timestamp;

-- A coalesced job asked to run again while it was running.
ALTER TABLE jobs ADD COLUMN rerun boolean NOT NULL DEFAULT false;
DELETE FROM jobs WHERE kind = 'library.match_folders';
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    raise NotImplementedError("Match fingerprints cannot be turned back into match times")
