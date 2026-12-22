from alembic import op

revision = "20261222_0004"
down_revision = "20261222_0003"
branch_labels = None
depends_on = None

# Photos go to a media library ordered by capture time instead of a folder.
SCHEMA = """
-- Set by content extraction; NULL until then.
ALTER TABLE contents ADD COLUMN kind text CHECK (kind IN ('document', 'photo'));

ALTER TABLE documents
    ADD COLUMN kind text NOT NULL DEFAULT 'document' CHECK (kind IN ('document', 'photo')),
    ADD COLUMN taken_at timestamptz,
    ALTER COLUMN folder_id DROP NOT NULL,
    ADD CONSTRAINT documents_kind_folder_check CHECK ((kind = 'photo') = (folder_id IS NULL));

DROP TABLE destination_proposals;
CREATE TABLE destination_proposals (
    upload_id uuid PRIMARY KEY REFERENCES uploads (id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('document', 'photo')),
    parent_folder_id uuid REFERENCES folders (id),
    new_folders jsonb NOT NULL DEFAULT '[]' CHECK (paperlark_valid_name_list(new_folders)),
    filename text NOT NULL CHECK (paperlark_valid_name(filename)),
    document_date date,
    taken_at timestamptz,
    reason text NOT NULL,
    model text CHECK (model IS NULL OR length(model) > 0),
    prompt_version integer CHECK (prompt_version > 0),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    CHECK ((status = 'pending') = (decided_at IS NULL)),
    CHECK (CASE WHEN kind = 'photo'
        THEN parent_folder_id IS NULL AND new_folders = '[]'::jsonb AND taken_at IS NOT NULL
        ELSE (parent_folder_id IS NOT NULL OR jsonb_array_length(new_folders) > 0)
            AND model IS NOT NULL AND prompt_version IS NOT NULL
    END)
);
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    raise NotImplementedError("The media library change cannot be downgraded")
