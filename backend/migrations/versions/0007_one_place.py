"""Every document has one place: a folder, the root, or the inbox (ARCHITECTURE.md, section 6.2).

Memberships give way to the document's folder_id. Each document keeps one of its folders: one
the user chose before one Paperlark chose, then the oldest; a document in the inbox keeps none.
It takes that folder's name; names still taken twice in one place get " (2)". Rejected
memberships become rejections.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

UPGRADE = """
ALTER TABLE documents
    -- Its one place: a folder of its library, or none for the root (or the inbox).
    ADD COLUMN folder_id uuid,
    -- Who put it there: the user, or Paperlark sorting it from the inbox, with why.
    ADD COLUMN placed_by text NOT NULL DEFAULT 'user' CHECK (placed_by IN ('user', 'paperlark')),
    ADD COLUMN reason text CHECK (length(reason) <= 1000),
    ADD COLUMN placed_at timestamptz NOT NULL DEFAULT now();

UPDATE documents d
SET folder_id = m.folder_id,
    filename = m.filename,
    placed_by = CASE m.kind WHEN 'automatic' THEN 'paperlark' ELSE 'user' END,
    reason = m.reason,
    placed_at = m.created_at
FROM (
    SELECT DISTINCT ON (document_id) document_id, folder_id, filename, kind, reason, created_at
    FROM memberships
    WHERE kind <> 'rejected'
    ORDER BY document_id, trashed, kind = 'automatic', created_at, folder_id
) m
WHERE m.document_id = d.id AND NOT d.inbox;

UPDATE documents SET placed_at = created_at WHERE folder_id IS NULL;

DO $$
DECLARE
    renamed integer;
BEGIN
    LOOP
        WITH taken AS (
            SELECT id, row_number() OVER (
                PARTITION BY tenant_id, library,
                    coalesce(folder_id, '00000000-0000-0000-0000-000000000000'), lower(filename)
                ORDER BY created_at, id
            ) AS n
            FROM documents
            WHERE deleted_at IS NULL AND NOT inbox
        )
        UPDATE documents d
        SET filename = regexp_replace(d.filename, '(\\.[^./]*)?$', ' (' || taken.n || ')\\1')
        FROM taken
        WHERE taken.id = d.id AND taken.n > 1;
        GET DIAGNOSTICS renamed = ROW_COUNT;
        EXIT WHEN renamed = 0;
    END LOOP;
END $$;

-- A document's place: a deleted folder leaves it in the root (it is in the trash by then).
ALTER TABLE documents ADD FOREIGN KEY (tenant_id, folder_id)
    REFERENCES folders (tenant_id, id) ON DELETE SET NULL (folder_id);
CREATE INDEX documents_folder_idx ON documents (folder_id) WHERE deleted_at IS NULL;
-- Names are unique in their place; the inbox holds any names until Paperlark sorts them.
CREATE UNIQUE INDEX documents_name_unique ON documents (
    tenant_id, library, coalesce(folder_id, '00000000-0000-0000-0000-000000000000'), lower(filename)
) WHERE deleted_at IS NULL AND NOT inbox;

-- Folders the user moved a document out of: Paperlark never sorts or suggests it there again.
CREATE TABLE rejections (
    tenant_id uuid NOT NULL DEFAULT paperlark_tenant() REFERENCES tenants (id) ON DELETE CASCADE,
    document_id uuid NOT NULL,
    folder_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, folder_id),
    FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, folder_id) REFERENCES folders (tenant_id, id) ON DELETE CASCADE
);
INSERT INTO rejections (tenant_id, document_id, folder_id, created_at)
SELECT tenant_id, document_id, folder_id, created_at FROM memberships WHERE kind = 'rejected';
ALTER TABLE rejections ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_rows ON rejections
    USING (tenant_id = paperlark_tenant()) WITH CHECK (tenant_id = paperlark_tenant());
GRANT SELECT, INSERT, UPDATE, DELETE ON rejections TO paperlark_app;

DROP TABLE memberships;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    raise NotImplementedError("Documents in several folders can't be restored from one place")
