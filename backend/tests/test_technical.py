import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from PIL import ExifTags, Image
from pypdf import PdfWriter

from paperlark.pipeline.steps.technical import ExtractTechnicalData
from pipeline_helpers import Archived


class Technical(Archived):
    def extract(self):
        return self.run(ExtractTechnicalData())


class TechnicalExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data_dir = Path(self.temporary.name)

    def context(self, content, filename="document.txt"):
        return Technical(self.data_dir, content, filename)

    def test_gps_position_is_read_in_degrees_and_invalid_ones_are_left_out(self):
        for latitude, expected in [((43.0, 28.0, 1.764), {"latitude": -43.46716, "longitude": -11.88539}),
                                   ((95.0, 0.0, 0.0), None)]:
            with self.subTest(latitude=latitude):
                exif = Image.Exif()
                exif[ExifTags.IFD.GPSInfo] = {1: "S", 2: latitude, 3: "W", 4: (11.0, 53.0, 7.422)}
                buffer = io.BytesIO()
                Image.new("RGB", (8, 8)).save(buffer, format="JPEG", exif=exif)
                metadata = self.context(buffer.getvalue(), "photo.jpg").extract().technical.metadata
                self.assertEqual(metadata.get("gps"), expected)

    def test_oriented_image_metadata_and_bounded_preview_preserve_original(self):
        buffer = io.BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        exif[36867] = "2024:06:01 12:34:56"
        with Image.new("RGB", (2400, 1200), "blue") as image:
            image.save(buffer, format="JPEG", exif=exif)
        content = buffer.getvalue()
        context = self.context(content, "photo.jpg")
        result = context.extract()
        metadata = result.technical.metadata
        self.assertEqual((metadata["width"], metadata["height"]), (2400, 1200))
        self.assertEqual(metadata["orientation"], 6)
        self.assertEqual(metadata["captured_at_exif"], "2024:06:01 12:34:56")
        preview, mime = context.preview(result)
        self.assertEqual(mime, "image/jpeg")
        with Image.open(io.BytesIO(preview)) as image:
            self.assertEqual(image.size, (800, 1600))
            self.assertNotIn(274, image.getexif())
        self.assertEqual((self.data_dir / context.content.archive_path).read_bytes(), content)
        self.assertEqual(context.source.read_bytes(), content)

    def test_multiframe_image_reports_frames_but_previews_only_first(self):
        buffer = io.BytesIO()
        with Image.new("RGBA", (16, 8), "red") as first:
            with Image.new("RGBA", (16, 8), "blue") as second:
                first.save(buffer, format="GIF", save_all=True, append_images=[second])
        context = self.context(buffer.getvalue(), "animation.gif")
        result = context.extract()
        self.assertEqual(result.technical.metadata["frame_count"], 2)
        self.assertEqual(result.technical.metadata["preview_frame"], 0)
        preview, _ = context.preview(result)
        with Image.open(io.BytesIO(preview)) as image:
            red, _, blue = image.getpixel((0, 0))
            self.assertGreater(red, blue)

    def test_pdf_metadata_and_first_page_preview_without_text_extraction(self):
        writer = PdfWriter()
        writer.add_blank_page(width=2000, height=1000)
        writer.add_blank_page(width=300, height=400).rotate(90)
        writer.add_metadata({"/Title": "Sample", "/Author": "Example"})
        buffer = io.BytesIO()
        writer.write(buffer)
        context = self.context(buffer.getvalue(), "document.pdf")
        result = context.extract()
        metadata = result.technical.metadata
        self.assertEqual(metadata["page_count"], 2)
        self.assertEqual(metadata["preview_page"], 1)
        self.assertEqual(metadata["pages"], [
            {"width_points": 2000.0, "height_points": 1000.0, "rotation": 0},
            {"width_points": 300.0, "height_points": 400.0, "rotation": 90},
        ])
        embedded = metadata["embedded"]
        assert isinstance(embedded, dict)
        self.assertEqual(embedded["title"], "Sample")
        preview, mime = context.preview(result)
        self.assertEqual(mime, "image/jpeg")
        with Image.open(io.BytesIO(preview)) as image:
            self.assertEqual(image.size, (1600, 800))
        self.assertNotIn("text", metadata)

    def test_readable_pdf_with_encryption_metadata_renders_normally(self):
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=200)
        writer.encrypt(user_password="", owner_password="test-owner", algorithm="AES-256")
        buffer = io.BytesIO()
        writer.write(buffer)
        result = self.context(buffer.getvalue(), "document.pdf").extract()
        self.assertEqual(result.technical.metadata["page_count"], 1)

    def test_invalid_pdf_geometry_fails_explicitly_without_a_preview(self):
        writer = PdfWriter()
        writer.add_blank_page(width=-100, height=200)
        buffer = io.BytesIO()
        writer.write(buffer)
        context = self.context(buffer.getvalue(), "document.pdf")
        with self.assertRaisesRegex(ValueError, "Could not read technical metadata"):
            context.extract()
        self.assertFalse(list(self.data_dir.rglob("*.technical-preview.*")))

    def test_unicode_text_markdown_csv_and_html_use_safe_plain_text_previews(self):
        for filename, text, encoding in [
            ("note.md", "# Grüße\r\nline\nlast\r", "utf-8"),
            ("note.txt", "Grüße\n", "utf-16"),
            ("note.txt", "Grüße\n", "utf-16-le"),
            ("note.txt", "Grüße\n", "utf-16-be"),
            ("export.csv", "Empfänger;Betrag €\n", "cp1252"),
            ("rows.csv", "a,b\n1,2", "utf-8-sig"),
            ("page.html", "<html><script>alert(1)</script></html>", "utf-8"),
            ("settings.json", '{"value": true}', "utf-8"),
        ]:
            with self.subTest(filename=filename):
                context = self.context(text.encode(encoding), filename)
                result = context.extract()
                metadata = result.technical.metadata
                self.assertEqual(metadata["encoding"], encoding)
                self.assertEqual(metadata["character_count"], len(text))
                self.assertEqual(metadata["line_count"], len(text.splitlines()))
                # Technical data belongs to the bytes, never to one upload's name.
                self.assertNotIn("extension_hint", metadata)
                self.assertEqual(metadata["trailing_newline"], text.endswith(("\n", "\r")))
                if filename.endswith(".md"):
                    self.assertEqual(metadata["line_endings"], ["CRLF", "LF", "CR"])
                preview, mime = context.preview(result)
                self.assertEqual(mime, "text/plain")
                self.assertEqual(preview.decode("utf-8"), text)

    def test_text_preview_truncates_at_character_boundary_and_rerun_is_idempotent(self):
        text = "ä" * 4001
        context = self.context(text.encode())
        result = context.extract()
        self.assertTrue(result.technical.metadata["preview_truncated"])
        preview, _ = context.preview(result)
        self.assertEqual(preview.decode(), text[:4000])
        path = self.data_dir / result.preview_path
        modified = path.stat().st_mtime_ns
        self.assertEqual(context.extract(), result)
        self.assertEqual(path.stat().st_mtime_ns, modified)
        self.assertEqual(list(self.data_dir.rglob("*.json")), [])

    def test_modified_or_symlinked_archive_never_succeeds(self):
        context = self.context(b"original")
        archive = self.data_dir / context.content.archive_path
        archive.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "hash and size"):
            context.extract()
        archive.unlink()
        archive.symlink_to(context.source)
        with self.assertRaises(OSError):
            context.extract()
        self.assertFalse(list(self.data_dir.rglob("*.technical-preview.*")))

    def test_preview_write_failure_preserves_original_and_allows_retry(self):
        context = self.context(b"unchanged")
        with patch("paperlark.pipeline.archive.write_once", side_effect=OSError("test")):
            with self.assertRaises(OSError):
                context.extract()
        self.assertEqual(context.source.read_bytes(), b"unchanged")
        self.assertTrue(context.extract().preview_path.endswith(".technical-preview.txt"))

    def test_preview_paths_cannot_escape_archive_or_follow_final_symlink(self):
        context = self.context(b"preview")
        result = context.extract()
        with self.assertRaises(ValueError):
            context.preview(replace(result, preview_path="../source"))
        path = self.data_dir / result.preview_path
        path.unlink()
        path.symlink_to(context.source)
        with self.assertRaises(OSError):
            context.preview(result)

    def test_concurrent_duplicate_pdfs_share_a_preview(self):
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=200)
        buffer = io.BytesIO()
        writer.write(buffer)
        contexts = [self.context(buffer.getvalue(), "document.pdf") for _ in range(3)]
        with ThreadPoolExecutor(max_workers=3) as executor:
            results = list(executor.map(lambda context: context.extract(), contexts))
        self.assertEqual(len({result.preview_path for result in results}), 1)


if __name__ == "__main__":
    unittest.main()
