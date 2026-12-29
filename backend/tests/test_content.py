import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, TextStringObject,
)

from fakes import FakeModelClient
from paperlark.core.models import OllamaClient, TruncatedAnswer
from paperlark.pipeline.steps.documents.content import ExtractContent
from paperlark.pipeline.steps.photos.describe import DescribePhoto
from paperlark.pipeline.types import Page
from paperlark.pipeline.vision import CutOffReading, PageReading, PhotoDescription, read_page
from pipeline_helpers import SETTINGS, Archived

CLIENT = OllamaClient(SETTINGS.model_url)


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
        self.models = FakeModelClient()

    def extract(self, content, filename, step=None):
        archived = Archived(self.data_dir, content, filename, models=self.models)
        return archived.run(step or ExtractContent())

    def images(self, schema=PageReading):
        """Sizes of the images sent to the vision model."""
        sizes = []
        for call in self.models.calls_for(schema):
            with Image.open(io.BytesIO(call.images[0])) as image:
                sizes.append((image.format, image.size))
        return sizes

    def test_plain_text_and_markdown_are_stored_without_model(self):
        for filename in ["note.txt", "note.md", "rows.csv"]:
            with self.subTest(filename=filename):
                result = self.extract("# Grüße\r\nZeile 2".encode(), filename)
                self.assertEqual(self.models.calls, [])
                self.assertEqual(result, (Page(1, "# Grüße\nZeile 2", "plain"),))

    def test_html_keeps_visible_text_and_drops_scripts(self):
        html = (
            "<!doctype html><html><head><title>Rechnung</title><style>p{}</style></head>"
            "<body><script>alert('x')</script><p>Betrag:&nbsp;12 &euro;</p><ul><li>A</li>"
            "<li>B</li></ul></body></html>"
        )
        result = self.extract(html.encode(), "page.html")
        self.assertEqual(result, (Page(1, "Rechnung\n\nBetrag: 12 €\n\nA\n\nB", "html"),))

    def test_pdf_uses_text_layer_and_sends_only_blank_pages_to_vision(self):
        self.models.answers[PageReading] = PageReading(visible_text="Scanned text", description="Stamp")
        content = pdf_with_pages("First page", None, "Third page")
        result = self.extract(content, "mixed.pdf")
        self.assertEqual(self.images(), [("JPEG", (1200, 1600))])
        self.assertEqual(
            [(page.page, page.source) for page in result],
            [(1, "text_layer"), (2, "vision"), (3, "text_layer")],
        )
        self.assertIn("First page", result[0].text)
        self.assertEqual(
            result[1], Page(2, "Scanned text", "vision", "Stamp", SETTINGS.vision_model),
        )

    def test_filled_form_fields_are_added_to_the_text_layer(self):
        writer = PdfWriter()
        writer.append(io.BytesIO(pdf_with_pages("Application")))
        page = writer.pages[0]

        def widget(kind, name, value, label=None):
            field = {
                NameObject("/Type"): NameObject("/Annot"),
                NameObject("/Subtype"): NameObject("/Widget"),
                NameObject("/FT"): NameObject(kind),
                NameObject("/T"): TextStringObject(name),
                NameObject("/Rect"): ArrayObject(),
            }
            if value is not None:
                field[NameObject("/V")] = (
                    NameObject(value) if kind == "/Btn" else TextStringObject(value)
                )
            if label:
                field[NameObject("/TU")] = TextStringObject(label)
            return writer._add_object(DictionaryObject(field))

        page[NameObject("/Annots")] = ArrayObject([
            widget("/Tx", "name", "Alice", "First name"),
            widget("/Tx", "empty", ""),
            widget("/Btn", "family", "/Yes", "Family card"),
            widget("/Btn", "newsletter", "/Off"),
            widget("/Tx", "unset", None),
        ])
        buffer = io.BytesIO()
        writer.write(buffer)
        result = self.extract(buffer.getvalue(), "form.pdf")
        self.assertEqual(self.models.calls, [])
        self.assertTrue(result[0].text.startswith("Application"))
        self.assertTrue(result[0].text.endswith("\n\nFirst name: Alice\nFamily card: Yes"))

    def test_an_image_is_read_as_a_page_or_described_as_a_photo_in_one_oriented_call(self):
        buffer = io.BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        with Image.new("RGB", (3000, 1500), "white") as image:
            image.save(buffer, format="JPEG", exif=exif)
        self.models.answers[PageReading] = PageReading(visible_text="Kassenbon", description="")
        self.models.answers[PhotoDescription] = PhotoDescription(
            description="A white wall", visible_text="",
        )
        page = self.extract(buffer.getvalue(), "scan.jpg")
        photo = self.extract(buffer.getvalue(), "photo.jpg", DescribePhoto())
        self.assertEqual(
            (self.images(), self.images(PhotoDescription)),
            ([("JPEG", (1024, 2048))], [("JPEG", (1024, 2048))]),
        )
        self.assertEqual(page, (Page(1, "Kassenbon", "vision", None, SETTINGS.vision_model),))
        self.assertEqual(photo, Page(1, "", "vision", "A white wall", SETTINGS.vision_model))


    def test_a_page_cut_off_at_the_limit_is_kept_and_marked(self):
        self.models.answers[PageReading] = TruncatedAnswer('{"visible_text": "Text so far')
        pages = self.extract(pdf_with_pages(None), "scan.pdf")
        self.assertEqual(pages[0].text, "Text so far")
        self.assertIn("stopped at the length limit", pages[0].description)

    def test_tiff_pages_are_read_but_other_frames_are_not_pages(self):
        def frames(format, count):
            buffer = io.BytesIO()
            pages = [Image.new("RGB", (40, 60), (index * 40, 0, 0)) for index in range(count)]
            pages[0].save(buffer, format=format, save_all=True, append_images=pages[1:])
            return buffer.getvalue()

        self.models.answers[PageReading] = PageReading(visible_text="Fax", description="")
        self.models.answers[PhotoDescription] = PhotoDescription(description="Red", visible_text="")
        tiff = frames("TIFF", 3)
        pages = self.extract(tiff, "fax.tiff")
        self.assertEqual([(page.page, page.source) for page in pages], [(1, "vision"), (2, "vision"), (3, "vision")])
        self.extract(frames("GIF", 3), "animation.gif")
        self.assertEqual(len(self.models.calls_for(PageReading)), 4)
        # A photo is described from its first page only.
        self.extract(tiff, "photo.tiff", DescribePhoto())
        self.assertEqual(len(self.models.calls_for(PhotoDescription)), 1)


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
            # A page that makes the model loop ends at the token limit, not after minutes.
            self.assertEqual(body["options"], {"temperature": 0, "num_predict": 4096})
            self.assertEqual(set(body["format"]["required"]), {"visible_text", "description"})
            self.assertIn("original language", body["prompt"])
            # The description is written in the tenant's language, the text kept as it is.
            self.assertIn("describe in German", body["prompt"])
            return self.respond({"response": json.dumps(
                {"visible_text": "Rechnung\n12,50 €", "description": "Logo"}
            )})

        with patch("paperlark.core.models.urllib.request.urlopen", side_effect=fake_urlopen):
            result = read_page(CLIENT, SETTINGS.vision_model, b"jpeg", "de")
        self.assertEqual(result, PageReading(visible_text="Rechnung\n12,50 €", description="Logo"))

    def test_a_reading_stopped_at_the_limit_keeps_its_text_so_far(self):
        partial = '{"visible_text": "Seite 1\\nimmer weiter \\u00'
        with patch(
            "paperlark.core.models.urllib.request.urlopen",
            return_value=self.respond({"response": partial, "done_reason": "length"}),
        ):
            result = read_page(CLIENT, SETTINGS.vision_model, b"jpeg", "de")
        self.assertIsInstance(result, CutOffReading)
        self.assertEqual((result.visible_text, result.description), ("Seite 1\nimmer weiter ", ""))

    def test_invalid_responses_are_rejected_without_exposing_content(self):
        for response in [
            {"response": json.dumps({"description": "x"})},
            {"response": json.dumps({"visible_text": None, "description": "x"})},
            {"response": json.dumps({"visible_text": "x", "description": "x", "tags": []})},
            {"response": "private text, not JSON"},
            {"unexpected": True},
        ]:
            with self.subTest(response=response):
                with patch(
                    "paperlark.core.models.urllib.request.urlopen",
                    return_value=self.respond(response),
                ):
                    with self.assertRaisesRegex(ValueError, "invalid response") as error:
                        read_page(CLIENT, SETTINGS.vision_model, b"jpeg", "de")
                self.assertNotIn("private text", str(error.exception))


if __name__ == "__main__":
    unittest.main()
