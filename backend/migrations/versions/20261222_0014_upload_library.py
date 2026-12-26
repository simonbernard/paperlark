from alembic import op

revision = "20261222_0014"
down_revision = "20261222_0013"
branch_labels = None
depends_on = None

# New uploads always name their library; the folder within it stays optional.
# Older rows keep NULL, and updates of known documents name neither.
SCHEMA = """
ALTER TABLE uploads
    DROP CONSTRAINT uploads_target,
    ADD CONSTRAINT uploads_target CHECK (
        (target_folder IS NULL OR target_kind IS NOT NULL)
        AND (expected_revision IS NULL OR target_kind IS NULL)
    );
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    op.execute("""
        UPDATE uploads SET target_kind = NULL WHERE target_folder IS NULL;
        ALTER TABLE uploads
            DROP CONSTRAINT uploads_target,
            ADD CONSTRAINT uploads_target CHECK (
                (target_folder IS NULL) = (target_kind IS NULL)
                AND (target_folder IS NULL OR expected_revision IS NULL)
            );
    """)
