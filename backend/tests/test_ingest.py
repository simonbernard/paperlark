import tempfile
import unittest
from pathlib import Path
from unittest.mock import DEFAULT, patch
from uuid import uuid4

from paperlark.pipeline import ingest


class ReceiveSourceTests(unittest.TestCase):
    def test_completed_upload_is_accepted_repeatably_without_changing_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "upload"
            source.write_bytes(b"uploaded bytes")
            upload = ingest.CompletedUpload(
                upload_id=uuid4(),
                source=source,
                original_filename="document.pdf",
                size_bytes=14,
                declared_mime_type="application/pdf",
            )
            context = ingest.PipelineContext(source=source, upload=upload)

            first = ingest.receive_source(context)
            self.assertEqual(first.status, "succeeded")
            self.assertEqual(ingest.receive_source(context), first)
            self.assertEqual(source.read_bytes(), b"uploaded bytes")
            self.assertEqual(list(Path(directory).iterdir()), [source])

    def test_source_without_completed_upload_receipt_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "completed upload receipt"):
            ingest.receive_source(ingest.PipelineContext(source=Path("partial")))

    def test_update_requires_file_identity_and_positive_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "upload"
            source.touch()
            file_id = uuid4()
            for target, revision in [(file_id, None), (None, 1), (file_id, 0)]:
                with self.subTest(target=target, revision=revision):
                    upload = ingest.CompletedUpload(
                        uuid4(), source, "document.pdf", 0,
                        file_id=target, expected_revision=revision,
                    )
                    with self.assertRaises(ValueError):
                        ingest.receive_source(ingest.PipelineContext(source, upload))

            upload = ingest.CompletedUpload(
                uuid4(), source, "document.pdf", 0,
                file_id=file_id, expected_revision=1,
            )
            self.assertEqual(
                ingest.receive_source(ingest.PipelineContext(source, upload)).status,
                "succeeded",
            )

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
                    upload = ingest.CompletedUpload(uuid4(), path, "document.pdf", size)
                    with self.assertRaises(error):
                        ingest.receive_source(ingest.PipelineContext(path, upload))

    def test_mismatched_source_and_invalid_metadata_are_rejected(self):
        source = Path("upload")
        for path, name, size in [
            (Path("different-upload"), "document.pdf", 4),
            (source, "  ", 4),
            (source, "document.pdf", -1),
        ]:
            with self.subTest(path=path, name=name, size=size):
                upload = ingest.CompletedUpload(uuid4(), path, name, size)
                with self.assertRaises(ValueError):
                    ingest.receive_source(ingest.PipelineContext(source, upload))


class PipelineSimulationTests(unittest.TestCase):
    def test_simulation_visits_each_planned_stage_without_processing_the_file(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "document.pdf"
            source.write_bytes(b"unchanged")

            result = ingest.simulate_pipeline(source)

            self.assertEqual(result.source, source)
            self.assertEqual(
                [step.step for step in result.steps],
                [
                    "receive_source",
                    "identify_and_validate",
                    "hash_and_store_original",
                    "extract_technical_data",
                    "extract_content",
                    "extract_facts",
                    "place_document",
                    "create_embeddings",
                ],
            )
            self.assertTrue(all(step.status == "not_implemented" for step in result.steps))
            self.assertEqual(source.read_bytes(), b"unchanged")
            self.assertEqual(list(Path(directory).iterdir()), [source])

    def test_same_context_is_passed_to_each_stage(self):
        source = Path("not-read.pdf")
        stage_names = [
            "receive_source",
            "identify_and_validate",
            "hash_and_store_original",
            "extract_technical_data",
            "extract_content",
            "extract_facts",
            "place_document",
            "create_embeddings",
        ]
        with patch.multiple(
            ingest,
            **{name: DEFAULT for name in stage_names},
        ) as stages:
            ingest.simulate_pipeline(source)

        contexts = [stages[name].call_args.args[0] for name in stage_names]
        self.assertTrue(all(context is contexts[0] for context in contexts))
        self.assertEqual(contexts[0].source, source)
        self.assertTrue(all(stages[name].call_count == 1 for name in stage_names))


if __name__ == "__main__":
    unittest.main()
