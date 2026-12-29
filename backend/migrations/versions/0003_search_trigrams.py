"""Trigram indexes for search: partner names, numbers, and file names that are spelled
differently or only partly typed."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        "CREATE INDEX analysis_attributes_trgm_idx ON analysis_attributes USING gin (value gin_trgm_ops)"
    )
    op.execute("CREATE INDEX analysis_tags_trgm_idx ON analysis_tags USING gin (tag gin_trgm_ops)")
    op.execute("CREATE INDEX documents_filename_trgm_idx ON documents USING gin (filename gin_trgm_ops)")


def downgrade() -> None:
    op.execute("DROP INDEX documents_filename_trgm_idx")
    op.execute("DROP INDEX analysis_tags_trgm_idx")
    op.execute("DROP INDEX analysis_attributes_trgm_idx")
