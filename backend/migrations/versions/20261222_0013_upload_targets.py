from alembic import op

revision = "20261222_0013"
down_revision = "20261222_0012"
branch_labels = None
depends_on = None

# A new upload may name the library and folder the user already chose for it,
# e.g. where a sync client found it. Without a folder the upload is filed
# automatically. Updates of known documents keep their place and name none.
SCHEMA = r"""
ALTER TABLE uploads
    ADD COLUMN target_kind text CHECK (target_kind IN ('document', 'photo')),
    ADD COLUMN target_folder text CHECK (
        length(target_folder) BETWEEN 1 AND 1000
        AND target_folder ~ '^[^/]+(/[^/]+)*$'
        AND target_folder !~ '[\\[:cntrl:]]'
        AND target_folder !~ '(^|/)\s|\s($|/)'
        AND NOT string_to_array(target_folder, '/') && ARRAY['.', '..']
    ),
    ADD CONSTRAINT uploads_target CHECK (
        (target_folder IS NULL) = (target_kind IS NULL)
        AND (target_folder IS NULL OR expected_revision IS NULL)
    );
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    op.execute(
        "ALTER TABLE uploads DROP CONSTRAINT uploads_target, "
        "DROP COLUMN target_folder, DROP COLUMN target_kind"
    )
