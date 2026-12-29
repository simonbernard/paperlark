"""Whole-word search in file names and attribute values through an index.

`paperlark_words` splits a text into words the way search splits a query, so
"Detail.pdf" holds "detail" and "Versicherungs-AG" holds "ag"; GIN indexes on
it let search match whole words without scanning every value.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        r"""
        CREATE FUNCTION paperlark_words(value text) RETURNS tsvector
        LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
            SELECT to_tsvector('simple', regexp_replace(value, '[^[:alnum:]]+', ' ', 'g'))
        $$
        """
    )
    op.execute("CREATE INDEX documents_filename_words_idx ON documents USING gin (paperlark_words(filename))")
    op.execute(
        "CREATE INDEX analysis_attributes_words_idx ON analysis_attributes USING gin (paperlark_words(value))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX analysis_attributes_words_idx")
    op.execute("DROP INDEX documents_filename_words_idx")
    op.execute("DROP FUNCTION paperlark_words(text)")
