import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from paperlark.pipeline.incoming import Incoming
from paperlark.pipeline.intake import UploadRequest
from paperlark.pipeline.types import Upload, UploadTarget


class UploadTargetTests(unittest.TestCase):
    def test_new_files_need_a_library_and_updates_a_document_and_revision(self):
        document_id = uuid4()
        for target in [
            UploadTarget(),
            UploadTarget(document_id=document_id),
            UploadTarget(expected_revision=1, library="documents"),
            UploadTarget(document_id=document_id, expected_revision=0),
            UploadTarget(document_id=document_id, expected_revision=1, library="documents"),
            UploadTarget(document_id=document_id, expected_revision=1, inbox=True),
            UploadTarget(library="documents", folder_path="Auto", inbox=True),
            UploadTarget(library="documents", folder_path="../x"),
        ]:
            with self.subTest(target=target):
                with self.assertRaises(ValueError):
                    target.validate()
        for target in [
            UploadTarget(library="photos", inbox=True),
            UploadTarget(library="documents", folder_path="Auto/Versicherung"),
            UploadTarget(library="photos", folder_path="Urlaub"),
            UploadTarget(document_id=document_id, expected_revision=1),
        ]:
            with self.subTest(target=target):
                target.validate()

    def test_blank_names_and_long_content_types_are_rejected(self):
        target = UploadTarget(library="documents")
        for request in [
            UploadRequest("  ", target), UploadRequest("x" * 256, target),
            UploadRequest("a.txt", target, mime_type="x" * 256),
        ]:
            with self.subTest(request=request.filename[:5]):
                with self.assertRaises(ValueError):
                    request.validate()


class IncomingFileTests(unittest.TestCase):
    def test_completed_upload_is_verified_repeatably_without_changing_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "upload"
            source.write_bytes(b"uploaded bytes")
            upload = Upload(uuid4(), source, "document.pdf", 14, "application/pdf")
            incoming = Incoming(Path(directory))
            incoming.verify(upload)
            incoming.verify(upload)
            self.assertEqual(source.read_bytes(), b"uploaded bytes")
            self.assertEqual(list(Path(directory).iterdir()), [source])

    def test_missing_truncated_directory_and_symlink_uploads_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "upload"
            source.write_bytes(b"data")
            link = root / "link"
            link.symlink_to(source)
            for path, size, error in [
                (root / "missing", 0, FileNotFoundError),
                (source, 5, ValueError),
                (root, 0, ValueError),
                (link, 4, OSError),
            ]:
                with self.subTest(path=path):
                    with self.assertRaises(error):
                        Incoming(root).verify(Upload(uuid4(), path, "document.pdf", size))

    def test_locks_are_shared_by_a_bounded_number_of_files(self):
        with tempfile.TemporaryDirectory() as directory:
            incoming = Incoming(Path(directory))
            for _ in range(50):
                with incoming.lock(uuid4()):
                    pass
            locks = list((incoming.root / ".locks").iterdir())
            self.assertLessEqual(len(locks), 16 * 16)
            self.assertTrue(all(len(lock.stem) == 2 for lock in locks))


if __name__ == "__main__":
    unittest.main()
