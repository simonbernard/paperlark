import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from PIL import Image
from pypdf import PdfWriter

from paperlark.pipeline.ingest import (
    CompletedUpload,
    PipelineContext,
    extract_technical_data,
    hash_and_store_original,
    identify_and_validate,
)
from paperlark.pipeline.technical import read_preview


class TechnicalExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data_dir = Path(self.temporary.name)

    def context(self, content, filename="document.txt"):
        source = self.data_dir / str(uuid4())
        source.write_bytes(content)
        context = PipelineContext(
            source, CompletedUpload(uuid4(), source, filename, len(content)),
            data_dir=self.data_dir,
        )
        context = replace(context, validation=identify_and_validate(context))
        return replace(context, original=hash_and_store_original(context))

    def test_oriented_image_metadata_and_bounded_preview_preserve_original(self):
        buffer = io.BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        exif[36867] = "2024:06:01 12:34:56"
        with Image.new("RGB", (2400, 1200), "blue") as image:
            image.save(buffer, format="JPEG", exif=exif)
        content = buffer.getvalue()
        context = self.context(content, "photo.jpg")
        result = extract_technical_data(context)
        self.assertEqual(result.status, "succeeded")
        metadata = result.technical_data
        assert metadata is not None
        self.assertEqual((metadata["width"], metadata["height"]), (2400, 1200))
        self.assertEqual(metadata["orientation"], 6)
        self.assertEqual(metadata["captured_at_exif"], "2024:06:01 12:34:56")
        assert context.original is not None
        preview, mime = read_preview(self.data_dir, context.original, result)
        self.assertEqual(mime, "image/jpeg")
        with Image.open(io.BytesIO(preview)) as image:
            self.assertEqual(image.size, (800, 1600))
            self.assertNotIn(274, image.getexif())
        assert context.original.archive_path is not None
        self.assertEqual((self.data_dir / context.original.archive_path).read_bytes(), content)
        self.assertEqual(context.source.read_bytes(), content)

    def test_multiframe_image_reports_frames_but_previews_only_first(self):
        buffer = io.BytesIO()
        with Image.new("RGBA", (16, 8), "red") as first:
            with Image.new("RGBA", (16, 8), "blue") as second:
                first.save(buffer, format="GIF", save_all=True, append_images=[second])
        context = self.context(buffer.getvalue(), "animation.gif")
        result = extract_technical_data(context)
        assert result.technical_data is not None
        self.assertEqual(result.technical_data["frame_count"], 2)
        self.assertEqual(result.technical_data["preview_frame"], 0)
        assert context.original is not None
        preview, _ = read_preview(self.data_dir, context.original, result)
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
        result = extract_technical_data(context)
        metadata = result.technical_data
        assert metadata is not None
        self.assertEqual(metadata["page_count"], 2)
        self.assertEqual(metadata["preview_page"], 1)
        self.assertEqual(metadata["pages"], [
            {"width_points": 2000.0, "height_points": 1000.0, "rotation": 0},
            {"width_points": 300.0, "height_points": 400.0, "rotation": 90},
        ])
        embedded = metadata["embedded"]
        assert isinstance(embedded, dict)
        self.assertEqual(embedded["title"], "Sample")
        assert context.original is not None
        preview, mime = read_preview(self.data_dir, context.original, result)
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
        result = extract_technical_data(self.context(buffer.getvalue(), "document.pdf"))
        self.assertEqual(result.status, "succeeded")

    def test_invalid_pdf_geometry_fails_explicitly_without_a_preview(self):
        writer = PdfWriter()
        writer.add_blank_page(width=-100, height=200)
        buffer = io.BytesIO()
        writer.write(buffer)
        context = self.context(buffer.getvalue(), "document.pdf")
        with self.assertRaisesRegex(ValueError, "Could not read technical metadata"):
            extract_technical_data(context)
        self.assertFalse(list(self.data_dir.rglob("*.technical-preview.*")))

    def test_unicode_text_markdown_csv_and_html_use_safe_plain_text_previews(self):
        for filename, text, encoding in [
            ("note.md", "# Grüße\r\nline\nlast\r", "utf-8"),
            ("note.txt", "Grüße\n", "utf-16"),
            ("rows.csv", "a,b\n1,2", "utf-8-sig"),
            ("page.html", "<html><script>alert(1)</script></html>", "utf-8"),
            ("settings.json", '{"value": true}', "utf-8"),
        ]:
            with self.subTest(filename=filename):
                context = self.context(text.encode(encoding), filename)
                result = extract_technical_data(context)
                metadata = result.technical_data
                assert metadata is not None
                self.assertEqual(metadata["encoding"], encoding)
                self.assertEqual(metadata["character_count"], len(text))
                self.assertEqual(metadata["line_count"], len(text.splitlines()))
                self.assertEqual(metadata["extension_hint"], Path(filename).suffix)
                self.assertEqual(metadata["trailing_newline"], text.endswith(("\n", "\r")))
                if filename.endswith(".md"):
                    self.assertEqual(metadata["line_endings"], ["CRLF", "LF", "CR"])
                assert context.original is not None
                preview, mime = read_preview(self.data_dir, context.original, result)
                self.assertEqual(mime, "text/plain")
                self.assertEqual(preview.decode("utf-8"), text)

    def test_text_preview_truncates_at_character_boundary_and_rerun_is_idempotent(self):
        text = "ä" * 4001
        context = self.context(text.encode())
        result = extract_technical_data(context)
        assert result.technical_data is not None
        self.assertTrue(result.technical_data["preview_truncated"])
        assert context.original is not None
        preview, _ = read_preview(self.data_dir, context.original, result)
        self.assertEqual(preview.decode(), text[:4000])
        assert result.preview_path is not None
        path = self.data_dir / result.preview_path
        modified = path.stat().st_mtime_ns
        self.assertEqual(extract_technical_data(context), result)
        self.assertEqual(path.stat().st_mtime_ns, modified)
        self.assertEqual(list(self.data_dir.rglob("*.json")), [])

    def test_prerequisites_and_modified_or_symlinked_archive_never_succeed(self):
        context = self.context(b"original")
        for invalid in [replace(context, original=None), replace(context, validation=None)]:
            with self.subTest(context=invalid):
                with self.assertRaises(ValueError):
                    extract_technical_data(invalid)
        assert context.original is not None and context.original.archive_path is not None
        archive = self.data_dir / context.original.archive_path
        archive.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "hash and size"):
            extract_technical_data(context)
        archive.unlink()
        archive.symlink_to(context.source)
        with self.assertRaises(OSError):
            extract_technical_data(context)
        self.assertFalse(list(self.data_dir.rglob("*.technical-preview.*")))

    def test_preview_write_failure_preserves_original_and_allows_retry(self):
        context = self.context(b"unchanged")
        with patch("paperlark.pipeline.technical.write_once", side_effect=OSError("test")):
            with self.assertRaises(OSError):
                extract_technical_data(context)
        self.assertEqual(context.source.read_bytes(), b"unchanged")
        self.assertEqual(extract_technical_data(context).status, "succeeded")

    def test_preview_paths_cannot_escape_archive_or_follow_final_symlink(self):
        context = self.context(b"preview")
        result = extract_technical_data(context)
        assert context.original is not None
        with self.assertRaises(ValueError):
            read_preview(
                self.data_dir, context.original,
                replace(result, preview_path="../source"),
            )
        assert result.preview_path is not None
        path = self.data_dir / result.preview_path
        path.unlink()
        path.symlink_to(context.source)
        with self.assertRaises(OSError):
            read_preview(self.data_dir, context.original, result)

    def test_office_extraction_is_explicitly_not_supported_without_unpacking(self):
        context = self.context(b"PK\x03\x04", "document.docx")
        result = extract_technical_data(context)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_code, "technical_format_not_supported")
        self.assertIsNone(result.preview_path)

    def test_concurrent_duplicate_pdfs_share_a_preview(self):
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=200)
        buffer = io.BytesIO()
        writer.write(buffer)
        contexts = [self.context(buffer.getvalue(), "document.pdf") for _ in range(3)]
        with ThreadPoolExecutor(max_workers=3) as executor:
            results = list(executor.map(extract_technical_data, contexts))
        self.assertTrue(all(result.status == "succeeded" for result in results))
        self.assertEqual(len({result.preview_path for result in results}), 1)


if __name__ == "__main__":
    unittest.main()
