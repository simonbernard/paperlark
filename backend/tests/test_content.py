import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from paperlark.core.config import Settings
from paperlark.pipeline.ingest import (
    CompletedUpload,
    PipelineContext,
    extract_content,
    hash_and_store_original,
    identify_and_validate,
)
from paperlark.pipeline.vision import VisionResult, transcribe

SETTINGS = Settings(database_url="postgresql://unused")


def pdf_with_pages(*texts: str | None) -> bytes:
    """Build a PDF whose pages have the given text layer; None makes a blank page."""
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    }))
    for text in texts:
        page = writer.add_blank_page(width=300, height=400)
        if text is not None:
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
            })
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 20 300 Td ({text}) Tj ET".encode("latin-1"))
            page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class ContentExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data_dir = Path(self.temporary.name)

    def context(self, content, filename, settings=SETTINGS):
        source = self.data_dir / str(uuid4())
        source.write_bytes(content)
        context = PipelineContext(
            source, CompletedUpload(uuid4(), source, filename, len(content)),
            data_dir=self.data_dir, settings=settings,
        )
        context = replace(context, validation=identify_and_validate(context))
        return replace(context, original=hash_and_store_original(context))

    def test_plain_text_and_markdown_are_stored_without_model(self):
        for filename in ["note.txt", "note.md", "rows.csv"]:
            with self.subTest(filename=filename):
                with patch("paperlark.pipeline.vision.transcribe") as vision:
                    result = extract_content(self.context("# Grüße\r\nZeile 2".encode(), filename))
                vision.assert_not_called()
                self.assertEqual(result.status, "succeeded")
                self.assertEqual(result.sources, {"plain": 1})
                self.assertEqual(result.kind, "document")
                self.assertEqual(result.pages, [{"page": 1, "text": "# Grüße\nZeile 2", "source": "plain"}])

    def test_html_keeps_visible_text_and_drops_scripts(self):
        html = (
            "<!doctype html><html><head><title>Rechnung</title><style>p{}</style></head>"
            "<body><script>alert('x')</script><p>Betrag:&nbsp;12 &euro;</p><ul><li>A</li>"
            "<li>B</li></ul></body></html>"
        )
        result = extract_content(self.context(html.encode(), "page.html"))
        assert result.pages is not None
        self.assertEqual(result.pages[0]["source"], "html")
        self.assertEqual(result.pages[0]["text"], "Rechnung\n\nBetrag: 12 €\n\nA\n\nB")

    def test_pdf_uses_text_layer_and_sends_only_blank_pages_to_vision(self):
        calls = []

        def fake_transcribe(settings, jpeg):
            with Image.open(io.BytesIO(jpeg)) as image:
                calls.append((image.format, image.size))
            return VisionResult(visible_text="Scanned text", description="Stamp", kind="photo")

        content = pdf_with_pages("First page", None, "Third page")
        with patch("paperlark.pipeline.vision.transcribe", side_effect=fake_transcribe):
            result = extract_content(self.context(content, "mixed.pdf"))
        self.assertEqual(calls, [("JPEG", (1200, 1600))])
        self.assertEqual(result.page_count, 3)
        self.assertEqual(result.sources, {"text_layer": 2, "vision": 1})
        self.assertEqual(result.kind, "document")
        assert result.pages is not None
        self.assertEqual([page["page"] for page in result.pages], [1, 2, 3])
        self.assertIn("First page", str(result.pages[0]["text"]))
        self.assertEqual(result.pages[1], {
            "page": 2, "text": "Scanned text", "description": "Stamp",
            "source": "vision", "model": SETTINGS.vision_model,
        })

    def test_pdf_pages_without_text_require_a_vision_model(self):
        with self.assertRaisesRegex(ValueError, "vision model"):
            extract_content(self.context(pdf_with_pages(None), "scan.pdf", settings=None))
        with patch("paperlark.pipeline.vision.transcribe") as vision:
            result = extract_content(self.context(pdf_with_pages("Text"), "text.pdf", settings=None))
        vision.assert_not_called()
        self.assertEqual(result.sources, {"text_layer": 1})

    def test_image_uses_one_oriented_vision_call(self):
        buffer = io.BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        with Image.new("RGB", (3000, 1500), "white") as image:
            image.save(buffer, format="JPEG", exif=exif)
        calls = []

        def fake_transcribe(settings, jpeg):
            with Image.open(io.BytesIO(jpeg)) as image:
                calls.append(image.size)
            return VisionResult(visible_text="", description="A white wall", kind="photo")

        with patch("paperlark.pipeline.vision.transcribe", side_effect=fake_transcribe):
            result = extract_content(self.context(buffer.getvalue(), "photo.jpg"))
        self.assertEqual(calls, [(1024, 2048)])
        self.assertEqual(result.kind, "photo")
        self.assertEqual(result.pages, [{
            "page": 1, "text": "", "description": "A white wall",
            "source": "vision", "model": SETTINGS.vision_model,
        }])

    def test_unsupported_and_missing_prerequisites_never_succeed(self):
        docx = extract_content(self.context(b"PK\x03\x04", "document.docx"))
        self.assertEqual(docx.status, "failed")
        self.assertEqual(docx.error_code, "content_format_not_supported")
        context = self.context(b"text", "a.txt")
        with self.assertRaises(ValueError):
            extract_content(replace(context, original=None))


class VisionClientTests(unittest.TestCase):
    def respond(self, payload):
        return io.BytesIO(json.dumps(payload).encode())

    def test_request_uses_configured_model_schema_and_exact_transcription_prompt(self):
        def fake_urlopen(request, timeout):
            body = json.loads(request.data)
            self.assertTrue(request.full_url.endswith("/api/generate"))
            self.assertEqual(body["model"], SETTINGS.vision_model)
            self.assertEqual(body["images"], ["anBlZw=="])
            self.assertIs(body["think"], False)
            self.assertEqual(body["options"], {"temperature": 0})
            self.assertEqual(
                set(body["format"]["required"]), {"visible_text", "description", "kind"}
            )
            self.assertIn("original language", body["prompt"])
            return self.respond({"response": json.dumps(
                {"visible_text": "Rechnung\n12,50 €", "description": "Logo", "kind": "document"}
            )})

        with patch("paperlark.pipeline.llm.urllib.request.urlopen", side_effect=fake_urlopen):
            result = transcribe(SETTINGS, b"jpeg")
        self.assertEqual(result, VisionResult(
            visible_text="Rechnung\n12,50 €", description="Logo", kind="document",
        ))

    def test_invalid_responses_are_rejected_without_exposing_content(self):
        for response in [
            {"response": json.dumps({"description": "x"})},
            {"response": json.dumps({"visible_text": None, "description": "x"})},
            {"response": json.dumps({"visible_text": "x", "description": "x", "kind": "x"})},
            {"response": json.dumps(
                {"visible_text": "x", "description": "x", "kind": "photo", "tags": []}
            )},
            {"response": "private text, not JSON"},
            {"unexpected": True},
        ]:
            with self.subTest(response=response):
                with patch(
                    "paperlark.pipeline.llm.urllib.request.urlopen",
                    return_value=self.respond(response),
                ):
                    with self.assertRaisesRegex(ValueError, "invalid response") as error:
                        transcribe(SETTINGS, b"jpeg")
                self.assertNotIn("private text", str(error.exception))


if __name__ == "__main__":
    unittest.main()
