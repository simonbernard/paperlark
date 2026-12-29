"""Text chunks without a page: an analysis' generated facts and tags, embedded on their own.

Facts, tags, and descriptions are written in the tenant's language; embedding
the facts lets a search in that language find a document whose own text is in
another one. Such a chunk belongs to no page, so it has none.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE analysis_chunks ALTER COLUMN page_from DROP NOT NULL")
    op.execute("ALTER TABLE analysis_chunks ALTER COLUMN page_to DROP NOT NULL")
    op.execute(
        "ALTER TABLE analysis_chunks ADD CONSTRAINT analysis_chunks_pages "
        "CHECK ((page_from IS NULL) = (page_to IS NULL))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM analysis_chunks WHERE page_from IS NULL")
    op.execute("ALTER TABLE analysis_chunks DROP CONSTRAINT analysis_chunks_pages")
    op.execute("ALTER TABLE analysis_chunks ALTER COLUMN page_to SET NOT NULL")
    op.execute("ALTER TABLE analysis_chunks ALTER COLUMN page_from SET NOT NULL")
