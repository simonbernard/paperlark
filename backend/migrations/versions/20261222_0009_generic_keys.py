import json

from alembic import op
from sqlalchemy import text

revision = "20261222_0009"
down_revision = "20261222_0008"
branch_labels = None
depends_on = None

# Generic attribute keys by role, covering documents as well as photos.
# key: (value type, description, German label, English label)
KEYS = {
    "document_number": ("text", "The document's own number, such as an invoice, order, quote, or delivery note number.", "Dokumentnummer", "Document number"),
    "reference": ("text", "Number or reference of something else the document refers to, such as a file reference, case or ticket number, or a referenced order.", "Bezug", "Reference"),
    "account_number": ("text", "The owner's identifier at the partner, such as a customer, contract, policy, or membership number.", "Kunden-/Vertragsnummer", "Account number"),
    "item_id": ("text", "Identifier of the item concerned, such as a license plate, serial number, or meter number.", "Objektkennung", "Item ID"),
    "subject": ("text", "Subject of the document or motif of the photo in a few words.", "Betreff", "Subject"),
    "summary": ("text", "One or two sentences summarizing the document or photo.", "Zusammenfassung", "Summary"),
    "project": ("text", "Project the document belongs to.", "Projekt", "Project"),
    "event": ("text", "Occasion or event, such as a trip, wedding, or conference.", "Anlass", "Event"),
    "person": ("text", "Person or people concerned, comma-separated, such as a household member, employee, or patient.", "Person", "Person"),
    "item": ("text", "Item concerned, such as a vehicle, device, or property.", "Gegenstand", "Item"),
    "location": ("text", "Place shown in or concerned by the document or photo.", "Ort", "Location"),
    "net_amount": ("number", "Amount before tax.", "Nettobetrag", "Net amount"),
    "tax_amount": ("number", "Tax amount, such as VAT.", "Steuerbetrag", "Tax amount"),
    "period_start": ("date", "First day of the period covered.", "Zeitraum von", "Period start"),
    "period_end": ("date", "Last day of the period covered.", "Zeitraum bis", "Period end"),
    "due_date": ("date", "Payment due date.", "Fällig am", "Due date"),
    "valid_from": ("date", "Date from which the document or contract applies.", "Gültig ab", "Valid from"),
    "valid_until": ("date", "Date until which the document, contract, or warranty applies.", "Gültig bis", "Valid until"),
    "cancellation_deadline": ("date", "Last date to cancel or give notice.", "Kündigungsfrist", "Cancellation deadline"),
    "tax_year": ("number", "Tax or financial year the document concerns.", "Steuerjahr", "Tax year"),
}
REPLACED = {
    "invoice_number": "document_number",
    "order_number": "document_number",
    "customer_number": "account_number",
    "contract_number": "account_number",
    "policy_number": "account_number",
    "license_plate": "item_id",
}


def upgrade() -> None:
    bind = op.get_bind()
    for key, (value_type, description, german, english) in KEYS.items():
        bind.execute(
            text(
                "INSERT INTO attribute_keys (key, value_type, description, labels, builtin) "
                "VALUES (:key, :value_type, :description, CAST(:labels AS jsonb), true) "
                "ON CONFLICT (key) DO UPDATE SET value_type = EXCLUDED.value_type, "
                "description = EXCLUDED.description, labels = EXCLUDED.labels, builtin = true"
            ),
            {
                "key": key, "value_type": value_type, "description": description,
                "labels": json.dumps({"de": german, "en": english}, ensure_ascii=False),
            },
        )
    for old, new in REPLACED.items():
        # The first value wins when several old keys map to the same new key.
        bind.execute(
            text(
                "INSERT INTO content_attributes (content_id, key, value, value_date, value_number, source) "
                "SELECT content_id, CAST(:new AS text), value, value_date, value_number, source "
                "FROM content_attributes WHERE key = :old ON CONFLICT (content_id, key) DO NOTHING"
            ),
            {"old": old, "new": new},
        )
        bind.execute(text("DELETE FROM content_attributes WHERE key = :old"), {"old": old})
        bind.execute(text("DELETE FROM attribute_keys WHERE key = :old"), {"old": old})


def downgrade() -> None:
    raise NotImplementedError("The generic attribute keys cannot be downgraded")
