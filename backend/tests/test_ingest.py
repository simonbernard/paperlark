import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from paperlark.core.config import Settings
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.steps import STEPS
from paperlark.pipeline.steps.receive import check_source
from paperlark.pipeline.types import Upload


class ReceiveSourceTests(unittest.TestCase):
    def test_completed_upload_is_accepted_repeatably_without_changing_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "upload"
            source.write_bytes(b"uploaded bytes")
            upload = Upload(uuid4(), source, "document.pdf", 14, "application/pdf")
            check_source(upload)
            check_source(upload)
            self.assertEqual(source.read_bytes(), b"uploaded bytes")
            self.assertEqual(list(Path(directory).iterdir()), [source])

    def test_update_requires_document_and_positive_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "upload"
            source.touch()
            document_id = uuid4()
            for target, revision in [(document_id, None), (None, 1), (document_id, 0)]:
                with self.subTest(target=target, revision=revision):
                    upload = Upload(
                        uuid4(), source, "document.pdf", 0,
                        document_id=target, expected_revision=revision,
                    )
                    with self.assertRaises(ValueError):
                        check_source(upload)
            check_source(Upload(
                uuid4(), source, "document.pdf", 0, document_id=document_id, expected_revision=1,
            ))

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
                        check_source(Upload(uuid4(), path, "document.pdf", size))

    def test_invalid_metadata_is_rejected(self):
        for name, size in [("  ", 4), ("document.pdf", -1)]:
            with self.subTest(name=name, size=size):
                with self.assertRaises(ValueError):
                    check_source(Upload(uuid4(), Path("upload"), name, size))


class RequirementTests(unittest.TestCase):
    def test_requirements_include_indirect_steps_in_nearest_first_order(self):
        runner = Runner(None, Settings(database_url="unused"))  # type: ignore[arg-type]
        by_name = {step.name: step for step in STEPS}
        self.assertEqual(runner.requirements(by_name["match_folders"]), [
            "register_document", "extract_facts", "extract_content", "extract_technical_data",
            "hash_and_store_original", "identify_and_validate",
        ])
        self.assertEqual(runner.requirements(by_name["receive_source"]), [])


if __name__ == "__main__":
    unittest.main()
