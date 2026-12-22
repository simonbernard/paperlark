import unittest
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

from paperlark.core.config import Settings
from paperlark.pipeline.facts import (
    MAX_TEXT_CHARACTERS,
    PROMPT_VERSION,
    AttributeKey,
    FactsAnswer,
    FactsInput,
    Partner,
    render_prompt,
    validate_answer,
)
from paperlark.pipeline.ingest import PipelineContext, extract_facts

SETTINGS = Settings(database_url="postgresql://unused", text_model="text-model")
TELEKOM = Partner(uuid4(), "Telekom", ("Telekom Deutschland GmbH",))
UPLOADED = datetime(2024, 12, 20, 9, 30, tzinfo=timezone.utc)
KEYS = (
    AttributeKey("invoice_number", "text", "Invoice number assigned by the issuer."),
    AttributeKey("due_date", "date", "Payment due date."),
    AttributeKey("tax_year", "number", "Tax year the document refers to."),
    AttributeKey("amount", "number", "Total amount stated on the document."),
    AttributeKey("currency", "text", "ISO currency code of the amount."),
)


def facts_input(**changes):
    base = FactsInput(
        language="de",
        profile="Familie Muster",
        kind="document",
        pages=({"page": 1, "text": "Rechnung Telekom 12,50 €", "description": None},),
        partners=(TELEKOM,),
        keys=KEYS,
        tags=("Telefon", "Hausbau"),
        original_filename="scan.pdf",
        uploaded_at=UPLOADED,
        extension=".pdf",
    )
    return replace(base, **changes)


def answer(**changes):
    values = {
        "partner_id": str(TELEKOM.id),
        "new_partner_name": None,
        "document_type": "invoice",
        "document_date": "2024-12-03",
        "attributes": [
            {"key": "invoice_number", "value": "4711"},
            {"key": "amount", "value": "12.50"},
            {"key": "currency", "value": "eur"},
        ],
        "new_keys": [],
        "tags": ["telefon"],
        "filename": "2024-12-03 Telekom Rechnung 4711",
    }
    return FactsAnswer.model_validate({**values, **changes})


class PromptTests(unittest.TestCase):
    def test_prompt_lists_owner_partners_keys_tags_and_document(self):
        prompt = render_prompt(facts_input())
        self.assertIn("## About the owner\n\nFamilie Muster", prompt)
        self.assertIn(f'- id {TELEKOM.id} | "Telekom" | also: "Telekom Deutschland GmbH"', prompt)
        self.assertIn("- due_date (date): Payment due date.", prompt)
        self.assertIn('"Telefon", "Hausbau"', prompt)
        self.assertIn("de (German), en (English)", prompt)
        self.assertIn("in German", prompt)
        self.assertIn("uploaded on 2024-12-20", prompt)
        self.assertIn("Kind: document", prompt)
        self.assertIn("from this list: invoice, credit_note, receipt,", prompt)
        self.assertIn("Rechnung Telekom 12,50 €", prompt)
        self.assertNotIn("$", prompt.replace("12,50 €", ""))

    def test_empty_registry_and_long_text_are_marked(self):
        prompt = render_prompt(facts_input(
            profile=" ", partners=(), tags=(),
            pages=({"page": 1, "text": "a" * (MAX_TEXT_CHARACTERS + 1), "description": None},),
        ))
        self.assertIn("## About the owner\n\n(not provided)", prompt)
        self.assertIn("## Existing partners\n\n(none yet)", prompt)
        self.assertIn("## Frequent tags\n\n(none yet)", prompt)
        self.assertIn("[... text truncated]", prompt)


class AnswerValidationTests(unittest.TestCase):
    def test_existing_partner_typed_values_tags_and_file_name(self):
        result = validate_answer(facts_input(), answer(
            attributes=[
                {"key": "document_type", "value": "letter"},
                {"key": "invoice_number", "value": " 4711 "},
                {"key": "invoice_number", "value": "duplicate"},
                {"key": "due_date", "value": "17.01.2025"},
                {"key": "tax_year", "value": "2024"},
                {"key": "amount", "value": "12,50"},
                {"key": "currency", "value": "eur"},
                {"key": "undescribed_key", "value": "x"},
            ],
            filename="2024-12-03 Telekom  Rechnung 4711.PDF",
            tags=["telefon", "platform_rollout", "Platform rollout"],
        ))
        self.assertEqual((result["partner_id"], result["partner_name"]), (str(TELEKOM.id), "Telekom"))
        self.assertEqual(result["attributes"], [
            {"key": "document_type", "value": "invoice", "value_date": None, "value_number": None},
            {"key": "document_date", "value": "2024-12-03", "value_date": "2024-12-03", "value_number": None},
            {"key": "invoice_number", "value": "4711", "value_date": None, "value_number": None},
            {"key": "due_date", "value": "17.01.2025", "value_date": "2025-01-17", "value_number": None},
            {"key": "tax_year", "value": "2024", "value_date": None, "value_number": "2024"},
            {"key": "amount", "value": "12,50", "value_date": None, "value_number": "12.50"},
            {"key": "currency", "value": "EUR", "value_date": None, "value_number": None},
        ])
        self.assertEqual(result["tags"], ["Telefon", "platform rollout"])
        self.assertEqual(result["filename"], "2024-12-03 Telekom Rechnung 4711.pdf")

    def test_new_partner_matching_an_alias_is_reused_and_new_keys_need_use(self):
        result = validate_answer(facts_input(), answer(
            partner_id=None, new_partner_name="telekom deutschland gmbh",
            attributes=[{"key": "meter_number", "value": "A-17"}],
            new_keys=[
                {"key": "meter_number", "value_type": "text", "description": "Meter.",
                 "labels": {"de": "Zählernummer", "en": "Meter number"}},
                {"key": "unused_key", "value_type": "text", "description": "Unused.",
                 "labels": {"de": "x", "en": "x"}},
            ],
        ))
        self.assertEqual(result["partner_id"], str(TELEKOM.id))
        self.assertIsNone(result["new_partner_name"])
        self.assertEqual([key["key"] for key in result["new_keys"]], ["meter_number"])
        created = validate_answer(facts_input(), answer(partner_id=None, new_partner_name="  ING  Bank "))
        self.assertEqual((created["partner_id"], created["new_partner_name"]), (None, "ING Bank"))
        nobody = validate_answer(facts_input(), answer(
            partner_id=None,
            attributes=[{"key": "currency", "value": "EUR"}, {"key": "amount", "value": "1000000000000"}],
        ))
        self.assertIsNone(nobody["partner_name"])
        self.assertEqual([item["key"] for item in nobody["attributes"]], ["document_type", "document_date"])

    def test_invalid_answers_never_become_facts(self):
        for case in [
            answer(partner_id=str(uuid4())),
            answer(partner_id="not-an-id"),
            answer(partner_id=None, new_partner_name="a/b"),
            answer(document_date="2024-02-30"),
            answer(filename="../x"),
        ]:
            with self.subTest(answer=case):
                with self.assertRaises(ValueError):
                    validate_answer(facts_input(), case)

    def test_photos_keep_their_name_and_capture_date(self):
        result = validate_answer(
            facts_input(kind="photo", captured_at="2024:06:01 12:34:56", original_filename="../IMG_1.JPG"),
            answer(partner_id=None, document_type="other", document_date=None, filename="ignored"),
        )
        values = {item["key"]: item["value"] for item in result["attributes"]}
        self.assertEqual((values["document_type"], values["document_date"]), ("photo", "2024-06-01"))
        self.assertEqual(result["filename"], "IMG_1.JPG")
        document = validate_answer(facts_input(), answer(document_type="photo"))
        self.assertEqual(document["attributes"][0]["value"], "other")


class ExtractStepTests(unittest.TestCase):
    def context(self, facts):
        return PipelineContext(source=None, settings=SETTINGS, facts_input=facts)  # type: ignore[arg-type]

    def test_one_text_model_call_and_one_retry_with_reason(self):
        with patch("paperlark.pipeline.facts.generate_json", return_value=answer()) as model:
            result = extract_facts(self.context(facts_input()))
        self.assertEqual(model.call_count, 1)
        self.assertEqual(model.call_args.args[:2], (SETTINGS, "text-model"))
        assert result.facts is not None
        self.assertEqual((result.status, result.kind), ("succeeded", "document"))
        self.assertEqual((result.model, result.prompt_version), ("text-model", PROMPT_VERSION))
        bad = answer(partner_id=str(uuid4()))
        with patch("paperlark.pipeline.facts.generate_json", side_effect=[bad, answer()]) as model:
            extract_facts(self.context(facts_input()))
        self.assertIn("## Previous answer rejected", model.call_args_list[1].args[2])
        with patch("paperlark.pipeline.facts.generate_json", side_effect=[bad, bad]):
            with self.assertRaisesRegex(ValueError, "does not exist"):
                extract_facts(self.context(facts_input()))


if __name__ == "__main__":
    unittest.main()
