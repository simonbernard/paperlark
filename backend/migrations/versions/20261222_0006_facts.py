import json

from alembic import op
from sqlalchemy import text

revision = "20261222_0006"
down_revision = "20261222_0005"
branch_labels = None
depends_on = None

# Files are no longer sorted into a designed folder tree. Each content gets facts
# (partner, type, date, amount), attributes from a shared key registry, and tags;
# views such as "partner/year" are derived from them.
DOCUMENT_TYPES = (
    "invoice", "credit_note", "receipt", "order", "order_confirmation", "quote",
    "delivery_note", "contract", "statement", "payslip", "notice", "letter",
    "certificate", "application", "manual", "report", "photo", "other",
)

# key: (value type, description, German label, English label)
ATTRIBUTE_KEYS = {
    "invoice_number": ("text", "Invoice number assigned by the issuer.", "Rechnungsnummer", "Invoice number"),
    "order_number": ("text", "Order or purchase order number.", "Bestellnummer", "Order number"),
    "customer_number": ("text", "Customer number the issuer assigned to the recipient.", "Kundennummer", "Customer number"),
    "contract_number": ("text", "Contract or agreement number.", "Vertragsnummer", "Contract number"),
    "policy_number": ("text", "Insurance policy number.", "Versicherungsnummer", "Policy number"),
    "reference": ("text", "File reference, case number, or ticket number.", "Aktenzeichen", "Reference"),
    "subject": ("text", "Short subject of the document in a few words.", "Betreff", "Subject"),
    "project": ("text", "Project the document belongs to.", "Projekt", "Project"),
    "license_plate": ("text", "Vehicle license plate.", "Kennzeichen", "License plate"),
    "location": ("text", "Place shown in or concerned by the document or photo.", "Ort", "Location"),
    "tax_year": ("number", "Tax year the document refers to.", "Steuerjahr", "Tax year"),
    "period_start": ("date", "First day of the period covered.", "Zeitraum von", "Period start"),
    "period_end": ("date", "Last day of the period covered.", "Zeitraum bis", "Period end"),
    "due_date": ("date", "Payment due date.", "Fälligkeit", "Due date"),
    "valid_until": ("date", "Date until which the document or contract is valid.", "Gültig bis", "Valid until"),
}

SCHEMA = f"""
DROP TABLE destination_proposals;
DROP TABLE settings;
DROP TABLE folder_presets;
-- Also drops the folder-based constraints and the filename index of documents.
ALTER TABLE documents DROP COLUMN folder_id;
DROP TABLE folders;
DROP FUNCTION paperlark_valid_name_list(jsonb);
DROP FUNCTION paperlark_valid_names(jsonb);

-- Single row, optional; language selects file names, profile describes the owner.
CREATE TABLE settings (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    language text NOT NULL DEFAULT 'de' CHECK (language IN ('de', 'en')),
    profile text NOT NULL DEFAULT '' CHECK (length(profile) <= 4000),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- The other party of a document: a company, authority, or person.
CREATE TABLE partners (
    id uuid PRIMARY KEY,
    name text NOT NULL CHECK (paperlark_valid_name(name)),
    aliases text[] NOT NULL DEFAULT '{{}}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX partners_name_unique ON partners (lower(name));

CREATE TABLE attribute_keys (
    key text PRIMARY KEY CHECK (key ~ '^[a-z][a-z0-9_]{{1,39}}$'),
    value_type text NOT NULL CHECK (value_type IN ('text', 'date', 'number')),
    description text NOT NULL CHECK (length(btrim(description)) BETWEEN 1 AND 300),
    labels jsonb NOT NULL CHECK (paperlark_localized(labels)),
    builtin boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Model-extracted facts belong to the bytes, like their text.
CREATE TABLE content_facts (
    content_id uuid PRIMARY KEY REFERENCES contents (id) ON DELETE CASCADE,
    partner_id uuid REFERENCES partners (id),
    document_type text NOT NULL CHECK (document_type IN ({", ".join(f"'{item}'" for item in DOCUMENT_TYPES)})),
    document_date date,
    amount numeric(14, 2),
    currency text CHECK (currency ~ '^[A-Z]{{3}}$'),
    filename text NOT NULL CHECK (paperlark_valid_name(filename)),
    model text NOT NULL CHECK (length(model) > 0),
    prompt_version integer NOT NULL CHECK (prompt_version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((amount IS NULL) = (currency IS NULL))
);
CREATE INDEX content_facts_partner_idx ON content_facts (partner_id);

CREATE TABLE content_attributes (
    content_id uuid NOT NULL REFERENCES contents (id) ON DELETE CASCADE,
    key text NOT NULL REFERENCES attribute_keys (key),
    value text NOT NULL CHECK (length(btrim(value)) BETWEEN 1 AND 500),
    value_date date,
    value_number numeric,
    PRIMARY KEY (content_id, key)
);
CREATE INDEX content_attributes_value_idx ON content_attributes (key, lower(value));

CREATE TABLE content_tags (
    content_id uuid NOT NULL REFERENCES contents (id) ON DELETE CASCADE,
    tag text NOT NULL CHECK (length(btrim(tag)) BETWEEN 1 AND 60),
    PRIMARY KEY (content_id, tag)
);
CREATE INDEX content_tags_tag_idx ON content_tags (lower(tag));

-- Confirmed values of a filed document; its folder is derived from them.
ALTER TABLE documents
    ADD COLUMN partner_id uuid REFERENCES partners (id),
    ADD COLUMN document_type text;
"""


def upgrade() -> None:
    op.execute(SCHEMA)
    bind = op.get_bind()
    for key, (value_type, description, german, english) in ATTRIBUTE_KEYS.items():
        bind.execute(
            text(
                "INSERT INTO attribute_keys (key, value_type, description, labels, builtin) "
                "VALUES (:key, :value_type, :description, CAST(:labels AS jsonb), true)"
            ),
            {
                "key": key, "value_type": value_type, "description": description,
                "labels": json.dumps({"de": german, "en": english}, ensure_ascii=False),
            },
        )


def downgrade() -> None:
    raise NotImplementedError("The facts model cannot be downgraded")
