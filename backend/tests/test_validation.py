import io
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pypdf import PdfWriter

from paperlark.pipeline import formats


class FormatValidationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.source = Path(self.temporary.name) / "misleading.exe"

    def validate(self, data, filename=None, max_bytes=50 * 1024 * 1024):
        self.source.write_bytes(data)
        result = formats.identify(data, filename or self.source.name, max_bytes)
        self.assertEqual(self.source.read_bytes(), data)
        return result

    def container(self, entries):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, value in entries.items():
                archive.writestr(name, value)
        return buffer.getvalue()

    def test_content_not_extension_identifies_text_html_and_unicode(self):
        for data, format, mime_type in [
            (b"hello", "text", "text/plain"),
            ("Grüße".encode("utf-16"), "text", "text/plain"),
            (b"# Heading\ntext", "text", "text/plain"),
            (b"a,b\n1,2", "text", "text/plain"),
            (b"<!doctype html><html><body>Hi</body></html>", "html", "text/html"),
        ]:
            with self.subTest(format=format, data=data):
                result = self.validate(data)
                self.assertEqual("succeeded" if result.accepted else "failed", "succeeded")
                self.assertEqual(result.format, format)
                self.assertEqual(result.mime_type, mime_type)

    def test_email_and_archive_content_is_rejected_without_unpacking(self):
        for data, code in [
            (b"From: sender@example.test\r\nTo: receiver@example.test\r\nSubject: test\r\n\r\nbody", "unsupported_email"),
            (self.container({"hello.txt": "hello"}), "unsupported_archive"),
            (b"7z\xbc\xaf\x27\x1c", "unsupported_archive"),
            (b"Rar!\x1a\x07\x01\x00", "unsupported_archive"),
            (b"\x1f\x8bcompressed", "unsupported_archive"),
            (b"BZhcompressed", "unsupported_archive"),
            (b"\xfd7zXZ\x00compressed", "unsupported_archive"),
        ]:
            with self.subTest(code=code, data=data[:10]):
                result = self.validate(data)
                self.assertEqual("succeeded" if result.accepted else "failed", "failed")
                self.assertEqual(result.error_code, code)
        self.assertEqual(list(self.source.parent.iterdir()), [self.source])

    def test_office_documents_are_rejected_until_their_content_can_be_read(self):
        data = self.container({"arbitrary.txt": "not inspected"})
        for extension, format in [
            ("DOCX", "docx"), ("xlsx", "xlsx"), ("pptx", "pptx"),
            ("odt", "odt"), ("ods", "ods"), ("odp", "odp"),
        ]:
            with self.subTest(format=format):
                with patch("zipfile.ZipFile", side_effect=AssertionError("Must not open ZIP")):
                    result = self.validate(data, f"document.{extension}")
                self.assertFalse(result.accepted)
                self.assertEqual((result.error_code, result.format), ("unsupported_format", format))

    def test_a_format_later_steps_cannot_read_is_rejected(self):
        unreadable = replace(formats.FORMATS["text"], content=None)
        with patch.dict(formats.FORMATS, {"text": unreadable}):
            result = self.validate("Hallo".encode())
        self.assertFalse(result.accepted)
        self.assertEqual((result.error_code, result.format), ("unsupported_format", "text"))

    def test_zip_files_are_rejected_without_parsing_even_when_damaged_or_renamed(self):
        for filename in ["archive.zip", "renamed.pdf", "unknown", "document.doc"]:
            with self.subTest(filename=filename):
                with patch("zipfile.ZipFile", side_effect=AssertionError("Must not open ZIP")):
                    result = self.validate(b"PK\x03\x04broken", filename)
                self.assertEqual("succeeded" if result.accepted else "failed", "failed")
                self.assertEqual(result.error_code, "unsupported_archive")

    def test_pdf_structure_and_page_limit(self):
        for count, status, code in [
            (1, "succeeded", None),
            (0, "failed", "empty_document"),
            (201, "failed", "page_limit"),
        ]:
            with self.subTest(pages=count):
                writer = PdfWriter()
                for _ in range(count):
                    writer.add_blank_page(width=100, height=100)
                buffer = io.BytesIO()
                writer.write(buffer)
                result = self.validate(buffer.getvalue())
                self.assertEqual("succeeded" if result.accepted else "failed", status)
                self.assertEqual(result.error_code, code)
                self.assertEqual(result.mime_type, "application/pdf")
        self.assertEqual(self.validate(b"%PDF-1.7\nbroken").error_code, "invalid_pdf")

    def test_tiff_page_limit(self):
        for count, code in [(200, None), (201, "page_limit")]:
            with self.subTest(pages=count):
                buffer = io.BytesIO()
                pages = [Image.new("L", (2, 2)) for _ in range(count)]
                pages[0].save(buffer, format="TIFF", save_all=True, append_images=pages[1:])
                self.assertEqual(self.validate(buffer.getvalue()).error_code, code)

    def test_image_verification_and_limits(self):
        for format, mime_type in [("PNG", "image/png"), ("JPEG", "image/jpeg")]:
            with self.subTest(format=format):
                buffer = io.BytesIO()
                Image.new("RGB", (2, 2)).save(buffer, format=format)
                data = buffer.getvalue()
                result = self.validate(data)
                self.assertEqual("succeeded" if result.accepted else "failed", "succeeded")
                self.assertEqual(result.mime_type, mime_type)
                with patch("paperlark.pipeline.formats.image.MAX_IMAGE_PIXELS", 1):
                    self.assertEqual(self.validate(data).error_code, "pixel_limit")
                with patch("paperlark.pipeline.formats.image.MAX_FILE_BYTES", 1):
                    self.assertEqual(self.validate(data).error_code, "file_size_limit")

    def test_pdf_readability_not_encryption_flag_determines_acceptance(self):
        for password, status in [("", "succeeded"), ("test-password", "failed")]:
            with self.subTest(password_required=bool(password)):
                writer = PdfWriter()
                writer.add_blank_page(width=100, height=100)
                writer.encrypt(
                    user_password=password,
                    owner_password="test-owner-password",
                    algorithm="AES-256",
                )
                buffer = io.BytesIO()
                writer.write(buffer)
                result = self.validate(buffer.getvalue())
                self.assertEqual("succeeded" if result.accepted else "failed", status)
                if password:
                    self.assertEqual(result.error_code, "encrypted_file")
                    self.assertEqual(result.message, "PDF requires a password to read.")
                else:
                    self.assertIsNone(result.error_code)
                    self.assertEqual(result.mime_type, "application/pdf")

    def test_empty_binary_and_unimplemented_formats_never_succeed(self):
        for data, code in [
            (b"", "empty_file"),
            (b"\n  ", "empty_document"),
            (b"\x00binary", "unsupported_format"),
            # Not UTF-8, and not Windows-1252 either: undefined bytes, control characters.
            (b"\x81\x8dbinary", "unsupported_format"),
            (b"\xff\x01\x02binary", "unsupported_format"),
            (b"{\\rtf1 text}", "unsupported_format"),
            (b"<?xml version='1.0'?><Invoice/>", "unsupported_format"),
        ]:
            with self.subTest(data=data):
                result = self.validate(data)
                self.assertEqual("succeeded" if result.accepted else "failed", "failed")
                self.assertEqual(result.error_code, code)
        self.assertEqual(self.validate(b"long", max_bytes=3).error_code, "file_size_limit")


if __name__ == "__main__":
    unittest.main()
