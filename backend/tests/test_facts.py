import unittest
from dataclasses import replace

from fakes import FakeModelClient
from paperlark.core.config import Settings
from paperlark.pipeline.facts.answer import (
    DocumentFactsAnswer, PhotoFactsAnswer, validate_document_answer as validate_answer,
    validate_photo_answer,
)
from paperlark.pipeline.facts.prompt import (
    MAX_TEXT_CHARACTERS, AttributeKey, FactsInput, render_document_prompt as render_prompt,
    render_photo_prompt,
)
from paperlark.pipeline.step import StepContext
from paperlark.pipeline.steps.documents.facts import ExtractFacts
from paperlark.pipeline.types import Page

SETTINGS = Settings(database_url="postgresql://unused", text_model="text-model")
KEYS = (
    AttributeKey("partner", "text", "The organization or person the document is with."),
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
        pages=(Page(1, "Rechnung Telekom 12,50 €", "plain"),),
        keys=KEYS,
        tags=("Telefon", "Hausbau"),
        extension=".pdf",
    )
    return replace(base, **changes)


def answer(**changes):
    values = {
        "document_type": "invoice",
        "document_date": "2024-12-03",
        "attributes": [
            {"key": "partner", "value": "Telekom"},
            {"key": "invoice_number", "value": "4711"},
            {"key": "amount", "value": "12.50"},
            {"key": "currency", "value": "eur"},
        ],
        "new_keys": [],
        "tags": ["telefon"],
        "filename": "2024-12-03 Telekom Rechnung 4711",
    }
    return DocumentFactsAnswer.model_validate({**values, **changes})


class PromptTests(unittest.TestCase):
    def test_prompt_lists_owner_keys_tags_and_document(self):
        prompt = render_prompt(facts_input())
        self.assertIn("## About the owner\n\nFamilie Muster", prompt)
        # The partner is an attribute like any other; there is no list of known partners.
        self.assertIn("- partner (text): The organization or person", prompt)
        self.assertNotIn("partner_id", prompt)
        self.assertNotIn("Existing partners", prompt)
        self.assertIn("- due_date (date): Payment due date.", prompt)
        self.assertIn('"Telefon", "Hausbau"', prompt)
        self.assertIn("de (German), en (English)", prompt)
        self.assertIn("in German", prompt)
        # Facts depend on the content, not on an upload's name or date.
        self.assertNotIn("uploaded", prompt)
        self.assertNotIn("Original file name", prompt)
        self.assertIn("from this list: invoice, credit_note, receipt,", prompt)
        self.assertNotIn("photo", prompt)
        self.assertIn("Rechnung Telekom 12,50 €", prompt)
        self.assertNotIn("$", prompt.replace("12,50 €", ""))

    def test_empty_registry_and_long_text_are_marked(self):
        prompt = render_prompt(facts_input(
            profile=" ", tags=(),
            pages=(Page(1, "a" * (MAX_TEXT_CHARACTERS + 1), "plain"),),
        ))
        self.assertIn("## About the owner\n\n(not provided)", prompt)
        self.assertIn("## Frequent tags\n\n(none yet)", prompt)
        self.assertIn("[... text truncated]", prompt)


class AnswerValidationTests(unittest.TestCase):
    def test_typed_values_tags_and_file_name(self):
        result = validate_answer(facts_input(), answer(
            attributes=[
                {"key": "partner", "value": " Telekom  Deutschland "},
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
        self.assertEqual(result["attributes"], [
            {"key": "document_type", "value": "invoice", "value_date": None, "value_number": None},
            {"key": "document_date", "value": "2024-12-03", "value_date": "2024-12-03", "value_number": None},
            {"key": "partner", "value": "Telekom Deutschland", "value_date": None, "value_number": None},
            {"key": "invoice_number", "value": "4711", "value_date": None, "value_number": None},
            {"key": "due_date", "value": "17.01.2025", "value_date": "2025-01-17", "value_number": None},
            {"key": "tax_year", "value": "2024", "value_date": None, "value_number": "2024"},
            {"key": "amount", "value": "12,50", "value_date": None, "value_number": "12.50"},
            {"key": "currency", "value": "EUR", "value_date": None, "value_number": None},
        ])
        self.assertEqual(result["tags"], ["Telefon", "platform rollout"])
        self.assertEqual(result["filename"], "2024-12-03 Telekom Rechnung 4711.pdf")

    def test_new_keys_need_use_and_lone_currencies_are_dropped(self):
        result = validate_answer(facts_input(), answer(
            attributes=[{"key": "meter_number", "value": "A-17"}],
            new_keys=[
                {"key": "meter_number", "value_type": "text", "description": "Meter.",
                 "labels": {"de": "Zählernummer", "en": "Meter number"}},
                {"key": "unused_key", "value_type": "text", "description": "Unused.",
                 "labels": {"de": "x", "en": "x"}},
            ],
        ))
        self.assertEqual([key["key"] for key in result["new_keys"]], ["meter_number"])
        nobody = validate_answer(facts_input(), answer(
            attributes=[{"key": "currency", "value": "EUR"}, {"key": "amount", "value": "1000000000000"}],
        ))
        self.assertEqual([item["key"] for item in nobody["attributes"]], ["document_type", "document_date"])

    def test_invalid_answers_never_become_facts(self):
        for case in [
            answer(document_date="2024-02-30"),
            answer(filename="../x"),
        ]:
            with self.subTest(answer=case):
                with self.assertRaises(ValueError):
                    validate_answer(facts_input(), case)

    def test_photos_get_attributes_and_tags_but_no_name_type_or_date(self):
        photo = facts_input(pages=(Page(1, "", "vision", "A hike in the Alps", "vision-model"),))
        prompt = render_photo_prompt(photo)
        self.assertIn("## Photo\n\n[Image description: A hike in the Alps]", prompt)
        self.assertNotIn("document_type", prompt)
        self.assertNotIn("filename", prompt)
        result = validate_photo_answer(photo, PhotoFactsAnswer.model_validate({
            "attributes": [{"key": "document_type", "value": "photo"}, {"key": "location", "value": "Allgäu"}],
            "new_keys": [{"key": "location", "value_type": "text", "description": "Place.",
                          "labels": {"de": "Ort", "en": "Location"}}],
            "tags": ["wanderung"],
        }))
        self.assertEqual(result["filename"], None)
        self.assertEqual([item["key"] for item in result["attributes"]], ["location"])
        self.assertEqual(result["tags"], ["wanderung"])


class ExtractStepTests(unittest.TestCase):
    def extract(self, *answers):
        models = FakeModelClient({DocumentFactsAnswer: list(answers)})
        context = StepContext(None, SETTINGS, models, None, None)  # type: ignore[arg-type]
        return ExtractFacts().run(context, facts_input()), models.calls

    def test_one_text_model_call_and_one_retry_with_reason(self):
        result, calls = self.extract(answer())
        self.assertEqual([call.model for call in calls], ["text-model"])
        self.assertEqual(result["filename"], "2024-12-03 Telekom Rechnung 4711.pdf")
        bad = answer(filename="../x")
        _result, calls = self.extract(bad, answer())
        self.assertIn("## Previous answer rejected", calls[1].prompt)
        with self.assertRaisesRegex(ValueError, "invalid file name"):
            self.extract(bad, bad)


if __name__ == "__main__":
    unittest.main()
