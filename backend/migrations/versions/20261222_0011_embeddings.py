from alembic import op

revision = "20261222_0011"
down_revision = "20261222_0010"
branch_labels = None
depends_on = None

# qwen3-embedding:0.6b returns 1024 dimensions; another model needs a new migration.
SCHEMA = """
DELETE FROM content_chunks;
ALTER TABLE content_chunks ALTER COLUMN embedding TYPE vector(1024);
CREATE INDEX content_chunks_embedding_idx ON content_chunks
    USING hnsw (embedding vector_cosine_ops);
CREATE INDEX content_chunks_model_idx ON content_chunks (model);
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    op.execute("""
    DROP INDEX content_chunks_model_idx;
    DROP INDEX content_chunks_embedding_idx;
    ALTER TABLE content_chunks ALTER COLUMN embedding TYPE vector;
    """)
