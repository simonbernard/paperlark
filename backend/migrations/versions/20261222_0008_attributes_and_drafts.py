import json

from alembic import op
from sqlalchemy import text

revision = "20261222_0008"
down_revision = "20261222_0007"
branch_labels = None
depends_on = None

# Descriptive facts become ordinary built-in attributes; partner and file name
# belong to the document, which step 6 creates as a draft.
CORE_KEYS = {
    "document_type": ("text", "Kind of document, from the fixed list of document types.", "Dokumentart", "Document type"),
    "document_date": ("date", "Date the document itself states.", "Dokumentdatum", "Document date"),
    "amount": ("number", "Total amount stated on the document.", "Betrag", "Amount"),
    "currency": ("text", "ISO currency code of the amount.", "Währung", "Currency"),
}

SCHEMA = """
DROP TABLE content_facts;

ALTER TABLE content_attributes
    ADD COLUMN source text NOT NULL DEFAULT 'model' CHECK (source IN ('model', 'user'));

ALTER TABLE documents
    DROP COLUMN document_type,
    DROP COLUMN document_date,
    DROP COLUMN taken_at,
    ADD COLUMN status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'filed'));
"""


def upgrade() -> None:
    op.execute(SCHEMA)
    bind = op.get_bind()
    for key, (value_type, description, german, english) in CORE_KEYS.items():
        bind.execute(
            text(
                "INSERT INTO attribute_keys (key, value_type, description, labels, builtin) "
                "VALUES (:key, :value_type, :description, CAST(:labels AS jsonb), true) "
                "ON CONFLICT (key) DO UPDATE SET builtin = true"
            ),
            {
                "key": key, "value_type": value_type, "description": description,
                "labels": json.dumps({"de": german, "en": english}, ensure_ascii=False),
            },
        )


def downgrade() -> None:
    raise NotImplementedError("Moving facts into attributes cannot be downgraded")
