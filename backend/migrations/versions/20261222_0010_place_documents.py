from alembic import op

revision = "20261222_0010"
down_revision = "20261222_0009"
branch_labels = None
depends_on = None

# A document exists once step 7 has placed it. Its folder is stored, not
# derived, so later fact changes never move a file. The partner is a fact of
# the bytes like the attributes. Drafts created by step 6 are dropped; their
# file name proposal moves into the step result.
SCHEMA = r"""
ALTER TABLE contents ADD COLUMN partner_id uuid REFERENCES partners (id);
CREATE INDEX contents_partner_idx ON contents (partner_id);
UPDATE contents AS c SET partner_id = d.partner_id
FROM documents AS d
WHERE d.content_id = c.id AND d.partner_id IS NOT NULL;

UPDATE step_runs AS r
SET result = coalesce(r.result, '{}'::jsonb)
    || jsonb_build_object('facts', jsonb_build_object('filename', d.filename))
FROM uploads AS u JOIN documents AS d ON d.id = u.document_id
WHERE r.upload_id = u.id AND r.step = 'extract_facts' AND r.status = 'succeeded';

UPDATE uploads SET document_id = NULL
WHERE document_id IN (SELECT id FROM documents WHERE status = 'proposed');
DELETE FROM documents WHERE status = 'proposed';

-- Fails if a filed document exists; none could be created before this step.
ALTER TABLE documents
    DROP COLUMN status,
    DROP COLUMN partner_id,
    ADD COLUMN folder text NOT NULL CHECK (
        length(folder) BETWEEN 1 AND 1000
        AND folder ~ '^[^/]+(/[^/]+)*$'
        AND folder !~ '[\\[:cntrl:]]'
        AND folder !~ '(^|/)\s|\s($|/)'
        AND NOT string_to_array(folder, '/') && ARRAY['.', '..']
    );
-- Folders are relative to the root of their kind (documents or media library).
CREATE UNIQUE INDEX documents_location_unique ON documents (kind, lower(folder), lower(filename));
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    raise NotImplementedError("Placed documents cannot be turned back into drafts")
