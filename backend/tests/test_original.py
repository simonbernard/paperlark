import hashlib
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from paperlark.core.storage import store_original
from paperlark.pipeline.archive import archive_upload
from paperlark.pipeline.types import Upload


class OriginalStorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data_dir = Path(self.temporary.name)
        source = self.data_dir / "source"
        source.write_bytes(b"original")
        self.upload = Upload(uuid4(), source, "file.txt", 8)

    def archive(self):
        return archive_upload(self.data_dir, self.upload, ".txt")

    def test_hash_layout_original_bytes_and_repeatability(self):
        result = self.archive()
        digest = hashlib.sha256(b"original").hexdigest()
        self.assertEqual(result.sha256, digest)
        self.assertEqual(str(result.archive_path), f"archive/{digest[:2]}/{digest}.original.txt")
        self.assertEqual(result.size_bytes, 8)
        self.assertFalse(result.reused)
        assert result.archive_path is not None
        archive = self.data_dir / result.archive_path
        modified = archive.stat().st_mtime_ns
        repeated = self.archive()
        self.assertEqual(repeated.sha256, digest)
        self.assertTrue(repeated.reused)
        self.assertEqual(archive.read_bytes(), b"original")
        self.assertEqual(archive.stat().st_mtime_ns, modified)
        self.assertEqual(self.upload.source.read_bytes(), b"original")
        self.assertEqual(list(self.data_dir.rglob("*.json")), [])

    def test_source_size_changes_are_rejected(self):
        self.upload.source.write_bytes(b"changed size")
        with self.assertRaises(ValueError):
            self.archive()
        self.assertFalse((self.data_dir / "archive").exists())

    def test_concurrent_uploads_with_different_extensions_share_one_original(self):
        def store(extension):
            return store_original(self.data_dir, b"original", extension)

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(store, [".docx", ".odt", ".txt", ".pdf"]))
        self.assertEqual(len({result.archive_path for result in results}), 1)
        self.assertEqual(sum(not result.reused for result in results), 1)
        self.assertEqual(len(list((self.data_dir / "archive").glob("*/*.original.*"))), 1)

    def test_corrupted_existing_original_is_never_overwritten(self):
        result = self.archive()
        assert result.archive_path is not None
        archive = self.data_dir / result.archive_path
        archive.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "different bytes"):
            self.archive()
        self.assertEqual(archive.read_bytes(), b"tampered")
        self.assertEqual(self.upload.source.read_bytes(), b"original")

    def test_existing_original_symlink_is_not_followed(self):
        digest = hashlib.sha256(b"original").hexdigest()
        folder = self.data_dir / "archive" / digest[:2]
        folder.mkdir(parents=True)
        (folder / f"{digest}.original.txt").symlink_to(self.upload.source)
        with self.assertRaises(OSError):
            self.archive()
        self.assertEqual(self.upload.source.read_bytes(), b"original")

    def test_failed_publication_cleans_temporary_file_and_can_be_retried(self):
        with patch("paperlark.core.storage.os.link", side_effect=OSError("test")):
            with self.assertRaises(OSError):
                self.archive()
        self.assertFalse(list((self.data_dir / "archive").glob("*/*.original.*")))
        files = [path for path in (self.data_dir / "archive").rglob("*") if path.is_file()]
        self.assertTrue(all(path.name.endswith(".lock") for path in files))
        self.assertFalse(self.archive().reused)

    def test_source_change_during_storage_does_not_report_success(self):
        def store_and_change(data_dir, content, extension):
            result = store_original(data_dir, content, extension)
            self.upload.source.write_bytes(b"modified")
            return result

        with patch("paperlark.pipeline.archive.store_original", side_effect=store_and_change):
            with self.assertRaisesRegex(ValueError, "changed while archiving"):
                self.archive()

    def test_existing_photo_layout_is_reused_without_changing_extension(self):
        previous = store_original(self.data_dir, b"original", ".jpg")
        result = self.archive()
        self.assertEqual(result.archive_path, previous.archive_path)
        self.assertTrue(result.reused)


if __name__ == "__main__":
    unittest.main()
