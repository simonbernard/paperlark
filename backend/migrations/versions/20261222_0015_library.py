from alembic import op

revision = "20261222_0015"
down_revision = "20261222_0014"
branch_labels = None
depends_on = None

SEGMENT = r"""
    length({column}) BETWEEN 1 AND 255
    AND {column} !~ '[/\\[:cntrl:]]'
    AND {column} !~ '^\s|\s$'
    AND {column} NOT IN ('.', '..')
"""
FILENAME = r"""
    length(btrim({column})) BETWEEN 1 AND 255
    AND {column} !~ '[/\\[:cntrl:]]'
    AND {column} NOT IN ('.', '..')
"""
FOLDER_PATH = r"""
    length({column}) BETWEEN 1 AND 1000
    AND {column} ~ '^[^/]+(/[^/]+)*$'
    AND {column} !~ '[\\[:cntrl:]]'
    AND {column} !~ '(^|/)\s|\s($|/)'
    AND NOT string_to_array({column}, '/') && ARRAY['.', '..']
"""

# Folders belong to the user; Paperlark fills them (memberships). A document
# without an active membership lies in the root of the documents library.
# Photos live in the media library by date. Earlier placements by
# "partner/year" are dropped; their uploads can be registered again.
SCHEMA = f"""
CREATE TABLE folders (
    id uuid PRIMARY KEY,
    parent_id uuid REFERENCES folders (id) ON DELETE CASCADE,
    name text NOT NULL CHECK ({SEGMENT.format(column="name")}),
    description text CHECK (length(description) <= 1000),
    definition_version integer NOT NULL DEFAULT 1 CHECK (definition_version > 0),
    definition_changed_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (parent_id IS DISTINCT FROM id)
);
CREATE UNIQUE INDEX folders_name_unique
    ON folders (coalesce(parent_id, '00000000-0000-0000-0000-000000000000'), lower(name));

-- A folder must not become its own ancestor.
CREATE FUNCTION paperlark_folder_no_cycle() RETURNS trigger AS $$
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
END $$ LANGUAGE plpgsql;
CREATE TRIGGER folders_no_cycle BEFORE INSERT OR UPDATE OF parent_id ON folders
    FOR EACH ROW EXECUTE FUNCTION paperlark_folder_no_cycle();

UPDATE uploads SET document_id = NULL, expected_revision = NULL
WHERE document_id IS NOT NULL;
DELETE FROM step_runs WHERE step = 'place_document';
DELETE FROM documents;

ALTER TABLE documents
    DROP COLUMN folder,
    DROP COLUMN kind,
    ADD COLUMN library text NOT NULL CHECK (library IN ('documents', 'photos')),
    -- Waiting to be filed from the inbox; not yet in the root or any folder.
    ADD COLUMN inbox boolean NOT NULL DEFAULT false,
    -- Day that places a photo in the media library (capture or upload date).
    ADD COLUMN taken_on date,
    -- When the folder list was read for the latest folder match.
    ADD COLUMN matched_at timestamptz,
    ADD COLUMN deleted_at timestamptz,
    ADD CONSTRAINT documents_photo_day CHECK ((library = 'photos') = (taken_on IS NOT NULL));
CREATE INDEX documents_library_idx ON documents (library, deleted_at);
CREATE INDEX documents_media_idx ON documents (taken_on DESC, created_at DESC)
    WHERE library = 'photos' AND deleted_at IS NULL;

CREATE TABLE memberships (
    document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    folder_id uuid NOT NULL REFERENCES folders (id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('manual', 'automatic', 'rejected')),
    -- The document's name in this folder; differs only after a name collision.
    filename text NOT NULL CHECK ({FILENAME.format(column="filename")}),
    reason text CHECK (length(reason) <= 1000),
    -- Memberships of deleted documents are kept for restoring.
    trashed boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, folder_id)
);
CREATE UNIQUE INDEX memberships_name_unique ON memberships (folder_id, lower(filename))
    WHERE kind <> 'rejected' AND NOT trashed;
CREATE INDEX memberships_folder_idx ON memberships (folder_id, kind);

CREATE TABLE changes (
    id bigserial PRIMARY KEY,
    kind text NOT NULL,
    document_id uuid,
    folder_id uuid,
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE uploads
    DROP CONSTRAINT uploads_target,
    DROP COLUMN target_kind,
    DROP COLUMN target_folder,
    ADD COLUMN library text CHECK (library IN ('documents', 'photos')),
    ADD COLUMN folder_path text CHECK ({FOLDER_PATH.format(column="folder_path")}),
    ADD COLUMN inbox boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT uploads_target CHECK (
        (folder_path IS NULL OR (library = 'documents' AND NOT inbox))
        AND (expected_revision IS NULL OR (library IS NULL AND NOT inbox))
    );
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    raise NotImplementedError("Folder memberships cannot be turned back into fixed placements")
