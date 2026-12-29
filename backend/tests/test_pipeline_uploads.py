import asyncio
import io
import unittest
from dataclasses import replace
from uuid import UUID, uuid4
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import OperationalError
from psycopg.types.json import Jsonb
from PIL import Image

from api_case import HEADERS, TESTER, ApiTestCase, facts_answer, photo_facts_answer
from paperlark.api.uploads import router
from paperlark.jobs.fence import StaleRun
from paperlark.jobs.handlers import JobHandlers
from paperlark.jobs.kinds import PROCESS_UPLOAD
from paperlark.jobs.queue import JobQueue
from paperlark.jobs.upkeep import sweep_incoming
from paperlark.pipeline import formats
from paperlark.pipeline.facts.answer import DocumentFactsAnswer as FactsAnswer, PhotoFactsAnswer
from paperlark import embeddings
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.facts.prompt import DOCUMENT_PROMPT_VERSION, PHOTO_PROMPT_VERSION
from paperlark.pipeline.formats.base import Extracted
from paperlark.pipeline.incoming import Incoming
from paperlark.pipeline.intake import UploadRequest, store_upload
from paperlark.pipeline.store import PipelineStore
from paperlark.pipeline.types import Page, UploadTarget
from paperlark.pipeline.vision import PhotoDescription
from paperlark.worker import process_job


class PipelineUploadTests(ApiTestCase):
    def test_completed_upload_is_persistent_and_steps_remain_explicit(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.text)
        result = response.json()
        upload_id = str(UUID(result["upload_id"]))
        self.assertEqual(result["original_filename"], "../../test.txt")
        self.assertEqual(result["size_bytes"], 4)
        self.assertEqual(
            (self.tenant_dir / "uploads" / upload_id / "source").read_bytes(), b"test"
        )
        self.assertFalse((self.tenant_dir / "test.txt").exists())
        self.assertEqual(result["steps"][0], {"step": "identify_and_validate", "status": "pending"})
        self.assertEqual(len(result["steps"]), 8)
        stored = self.store.get(UUID(upload_id))
        self.assertEqual(stored["state"], "received")
        self.assertEqual(stored["original_filename"], "../../test.txt")
        self.assertEqual(stored["size_bytes"], 4)
        self.assertEqual(stored["declared_mime_type"], "text/plain")
        self.assertIsNone(stored["content_id"])
        self.assertEqual(self.runner.results(UUID(upload_id)), {})
        self.assertEqual(list(self.tenant_dir.rglob("*.json")), [])

        fresh_app = FastAPI()
        fresh_app.state.settings = self.app.state.settings
        fresh_app.state.pool = self.raw_pool
        fresh_app.state.tenant_id = self.tenant_id
        fresh_app.state.models = self.models
        fresh_app.dependency_overrides.update(self.app.dependency_overrides)
        fresh_app.include_router(router, prefix="/api")
        with TestClient(fresh_app) as fresh_client:
            restored = fresh_client.get(f"/api/uploads/{upload_id}")
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.json(), result)

        for item in result["steps"]:
            with self.subTest(step=item["step"]):
                rerun = self.client.post(
                    f"/api/uploads/{upload_id}/steps/{item['step']}",
                    headers=HEADERS,
                )
                self.assertEqual(rerun.status_code, 200, rerun.text)
                if item["step"] == "identify_and_validate":
                    self.assertEqual(rerun.json()["status"], "succeeded")
                    self.assertEqual(rerun.json()["mime_type"], "text/plain")
                elif item["step"] == "hash_and_store_original":
                    self.assertEqual(rerun.json()["status"], "succeeded")
                    self.assertEqual(rerun.json()["size_bytes"], 4)
                    self.assertEqual((self.tenant_dir / rerun.json()["archive_path"]).read_bytes(), b"test")
                elif item["step"] == "extract_technical_data":
                    self.assertEqual(rerun.json()["status"], "succeeded")
                    self.assertEqual(rerun.json()["technical_data"]["character_count"], 4)
                elif item["step"] == "extract_content":
                    self.assertEqual(rerun.json(), {
                        "step": "extract_content", "status": "succeeded",
                        "page_count": 1, "sources": {"plain": 1},
                    })
                elif item["step"] == "extract_facts":
                    self.assertEqual(rerun.json()["facts"]["filename"], "Telekom Rechnung 4711.txt")
                elif item["step"] == "register_document":
                    self.assertEqual(rerun.json()["location"], "root")
                elif item["step"] == "match_folders":
                    self.assertEqual(rerun.json()["folders"], [])
                elif item["step"] == "create_embeddings":
                    # The page, and the facts.
                    self.assertEqual(rerun.json()["chunk_count"], 2)
                else:
                    self.assertEqual(rerun.json(), item)
                if item["step"] not in {
                    "identify_and_validate", "hash_and_store_original",
                    "extract_technical_data", "extract_content", "extract_facts",
                    "register_document", "match_folders",
                    "create_embeddings",
                }:
                    self.assertEqual(item["status"], "not_implemented")
        restored = self.client.get(f"/api/uploads/{upload_id}").json()
        self.assertEqual(restored["state"], "filed")
        self.assertEqual(restored["steps"][0]["status"], "succeeded")
        # The archived original replaces the incoming file.
        self.assertFalse((self.tenant_dir / "uploads" / upload_id).exists())
        stored = self.store.get(UUID(upload_id))
        self.assertEqual(stored["state"], "filed")
        self.assertEqual((stored["format"], stored["mime_type"]), ("text", "text/plain"))
        steps = self.runner.results(UUID(upload_id))
        self.assertEqual(steps["identify_and_validate"], restored["steps"][0])
        self.assertEqual(steps["hash_and_store_original"], restored["steps"][1])
        self.assertEqual(steps["extract_technical_data"], restored["steps"][2])
        with self.pool.connection() as connection:
            content = connection.execute(
                """
                SELECT c.sha256, c.format, c.mime_type, c.archive_path, c.technical, c.preview_path
                FROM contents AS c JOIN uploads AS u ON u.content_id = c.id WHERE u.id = %s
                """,
                (UUID(upload_id),),
            ).fetchone()
            runs = connection.execute(
                "SELECT step, result FROM step_runs WHERE upload_id = %s", (UUID(upload_id),)
            ).fetchall()
        assert content is not None
        self.assertEqual((content["format"], content["mime_type"]), ("text", "text/plain"))
        self.assertEqual(content["archive_path"], restored["steps"][1]["archive_path"])
        self.assertEqual(content["technical"]["character_count"], 4)
        self.assertEqual(content["preview_path"], restored["steps"][2]["preview_path"])
        stored_results = {row["step"]: row["result"] or {} for row in runs}
        self.assertEqual(stored_results["hash_and_store_original"], {"reused": False})
        self.assertNotIn("technical_data", stored_results["extract_technical_data"])
        self.assertEqual(list(self.tenant_dir.rglob("*.json")), [])

    def test_unfinished_uploads_are_listed_until_filed(self):
        waiting = self.upload_to(b"Rechnung", inbox=True, filename="a.txt")
        listed = self.client.get("/api/uploads").json()
        self.assertEqual(
            [(item["upload_id"], item["state"], item["inbox"], item["folder_path"]) for item in listed],
            [(waiting, "received", True, None)],
        )
        self.process(waiting)
        self.assertEqual(self.client.get("/api/uploads").json(), [])
        self.assertEqual(
            self.client.post(f"/api/uploads/{waiting}/dismiss", headers=HEADERS).status_code, 409,
        )
        self.assertEqual(
            self.client.post(f"/api/uploads/{uuid4()}/dismiss", headers=HEADERS).status_code, 404,
        )

    def test_failed_uploads_are_listed_until_dismissed_or_forgotten(self):
        def listed():
            return [item["upload_id"] for item in self.client.get("/api/uploads").json()]

        dismissed, forgotten = (self.upload_to(b"Notiz", filename=name) for name in ("a.txt", "b.txt"))
        with self.pool.connection() as connection:
            connection.execute(
                "UPDATE uploads SET state = 'failed', updated_at = now() - interval '2 days'"
            )
        self.assertEqual(listed(), [dismissed, forgotten])
        for _ in range(2):
            response = self.client.post(f"/api/uploads/{dismissed}/dismiss", headers=HEADERS)
            self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(listed(), [forgotten])
        with self.pool.connection() as connection:
            connection.execute(
                "UPDATE uploads SET updated_at = now() - interval '31 days' WHERE id = %s", (forgotten,),
            )
        self.assertEqual(listed(), [])

    def test_hash_storage_deduplicates_distinct_uploads_and_reruns(self):
        results = []
        upload_ids = []
        for _ in range(2):
            upload_id = self.upload().json()["upload_id"]
            upload_ids.append(upload_id)
            self.client.post(
                f"/api/uploads/{upload_id}/steps/identify_and_validate", headers=HEADERS
            )
            response = self.client.post(
                f"/api/uploads/{upload_id}/steps/hash_and_store_original", headers=HEADERS
            )
            self.assertEqual(response.status_code, 200, response.text)
            results.append(response.json())
        self.assertNotEqual(upload_ids[0], upload_ids[1])
        self.assertFalse(results[0]["reused"])
        self.assertTrue(results[1]["reused"])
        self.assertEqual(results[0]["sha256"], results[1]["sha256"])
        self.assertEqual(results[0]["archive_path"], results[1]["archive_path"])
        archive = self.tenant_dir / results[0]["archive_path"]
        modified = archive.stat().st_mtime_ns
        rerun = self.client.post(
            f"/api/uploads/{upload_ids[0]}/steps/hash_and_store_original", headers=HEADERS
        )
        self.assertTrue(rerun.json()["reused"])
        self.assertEqual(archive.stat().st_mtime_ns, modified)
        self.assertEqual(len(list((self.tenant_dir / "archive").glob("*/*.original.*"))), 1)
        with self.pool.connection() as connection:
            rows = connection.execute(
                "SELECT content_id FROM uploads WHERE id = ANY(%s)",
                ([UUID(upload_id) for upload_id in upload_ids],),
            ).fetchall()
            contents = connection.execute("SELECT count(*) AS count FROM contents").fetchone()
        self.assertEqual(len({row["content_id"] for row in rows}), 1)
        self.assertIsNotNone(rows[0]["content_id"])
        assert contents is not None
        self.assertEqual(contents["count"], 1)

    def run_steps(self, upload_id, *steps):
        for step in steps:
            response = self.client.post(
                f"/api/uploads/{upload_id}/steps/{step}", headers=HEADERS
            )
            self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_every_upload_analyzes_its_content_anew(self):
        steps = (
            "identify_and_validate", "hash_and_store_original",
            "extract_technical_data", "extract_content",
        )
        first = self.upload(b"Hallo").json()["upload_id"]
        second = self.upload(b"Hallo").json()["upload_id"]
        self.assertEqual(self.pages(first), [])
        extractor = Mock(return_value=Extracted((Page(1, "Hallo", "plain"),)))
        text = replace(formats.FORMATS["text"], content=extractor)
        with patch.dict(formats.FORMATS, {"text": text}):
            for upload_id in (first, second):
                self.assertEqual(self.run_steps(upload_id, *steps), {
                    "step": "extract_content", "status": "succeeded",
                    "page_count": 1, "sources": {"plain": 1},
                })
        # The bytes are stored once, but each run reads them for its own analysis.
        self.assertEqual(extractor.call_count, 2)
        expected = [{"page": 1, "text": "Hallo", "description": None, "source": "plain", "model": None}]
        for upload_id in (first, second):
            self.assertEqual(self.pages(upload_id), expected)
        with self.pool.connection() as connection:
            row = connection.execute("SELECT count(*) AS count FROM analysis_pages").fetchone()
            stored = connection.execute(
                "SELECT result FROM step_runs WHERE step = 'extract_content' AND upload_id = %s",
                (UUID(first),),
            ).fetchone()
        assert row is not None and stored is not None
        self.assertEqual(row["count"], 2)
        self.assertNotIn("pages", stored["result"])

    def test_vision_failure_is_recorded_and_retry_stores_model_text(self):
        buffer = io.BytesIO()
        with Image.new("RGB", (20, 10), "blue") as image:
            image.save(buffer, format="PNG")
        self.app.state.settings.pipeline_upload_max_bytes = 1024 * 1024
        upload = self.client.post(
            "/api/uploads", params={"filename": "photo.png", "library": "photos"},
            content=buffer.getvalue(), headers=HEADERS,
        )
        upload_id = upload.json()["upload_id"]
        self.run_steps(
            upload_id, "identify_and_validate", "hash_and_store_original", "extract_technical_data",
        )
        url = f"/api/uploads/{upload_id}/steps/describe_photo"
        self.models.answers[PhotoDescription] = OSError("connection refused")
        with self.assertLogs("paperlark.api.uploads", level="ERROR"):
            response = self.client.post(url, headers=HEADERS)
        self.assertEqual(response.status_code, 409)
        failed = self.runner.results(UUID(upload_id))["describe_photo"]
        self.assertEqual(failed["error_code"], "photo_description_failed")
        self.assertIn("connection refused", failed["message"])
        self.assertEqual(self.store.get(UUID(upload_id))["state"], "failed")
        self.assertEqual(
            self.client.post(
                f"/api/uploads/{upload_id}/steps/extract_photo_facts", headers=HEADERS
            ).status_code,
            409,
        )
        self.models.answers[PhotoDescription] = PhotoDescription(
            description="Blue area", visible_text="",
        )
        result = self.client.post(url, headers=HEADERS).json()
        self.assertEqual(result["status"], "succeeded")
        self.assertNotIn("error_code", result)
        self.assertEqual(self.store.get(UUID(upload_id))["state"], "processing")
        page = self.pages(upload_id)[0]
        self.assertEqual(page["description"], "Blue area")
        self.assertEqual(page["model"], self.app.state.settings.vision_model)

    def test_settings_store_language_and_owner_profile(self):
        initial = self.client.get("/api/settings").json()
        self.assertFalse(initial["saved"])
        self.assertEqual(initial["settings"]["language"], "de")
        self.assertEqual(initial["languages"], ["de", "en"])
        saved = self.client.put(
            "/api/settings",
            json={"language": "en", "profile": "  Acme Corp, Kunden sind Privathaushalte.  "},
            headers=TESTER,
        ).json()
        self.assertTrue(saved["saved"])
        self.assertEqual(saved["settings"]["language"], "en")
        self.assertEqual(saved["settings"]["profile"], "Acme Corp, Kunden sind Privathaushalte.")
        for body in [{"language": "fr"}, {"language": "de", "profile": "x" * 4001}, {"profile": "x"}]:
            with self.subTest(body=body):
                response = self.client.put("/api/settings", json=body, headers=TESTER)
                self.assertEqual(response.status_code, 422)
        self.assertEqual(
            self.client.put("/api/settings", json={"language": "de"}).status_code, 422,
        )
        self.assertFalse(saved["language_locked"])

    def test_the_language_is_fixed_once_the_library_holds_a_document(self):
        self.client.put("/api/settings", json={"language": "en"}, headers=TESTER)
        self.filed_document(b"Rechnung")
        self.assertTrue(self.client.get("/api/settings").json()["language_locked"])
        response = self.client.put("/api/settings", json={"language": "de"}, headers=TESTER)
        self.assertEqual(response.status_code, 409)
        # The owner's description can still change.
        kept = self.client.put("/api/settings", json={"language": "en", "profile": "Acme"}, headers=TESTER)
        self.assertEqual(kept.status_code, 200)
        self.assertEqual(kept.json()["settings"]["profile"], "Acme")

    def prepare_document(self, content):
        upload_id = self.upload(content).json()["upload_id"]
        self.run_steps(
            upload_id, "identify_and_validate", "hash_and_store_original",
            "extract_technical_data", "extract_content",
        )
        return upload_id

    def filed_document(self, content):
        """An upload processed up to its embeddings."""
        upload_id = self.prepare_document(content)
        self.run_steps(upload_id, "extract_facts", "register_document", "match_folders")
        return upload_id

    def test_facts_are_stored_as_attributes_keys_and_tags(self):
        self.client.put(
            "/api/settings", json={"language": "de", "profile": "Familie Muster"},
            headers=TESTER,
        )
        upload_id = self.prepare_document(b"Rechnung")
        url = f"/api/uploads/{upload_id}/steps/extract_facts"
        response = self.client.post(url, headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        prompt = self.models.calls_for(FactsAnswer)[-1].prompt
        self.assertIn("## About the owner\n\nFamilie Muster", prompt)
        self.assertIn("- document_number (text): The document's own number", prompt)
        self.assertIn("- event (text): Occasion or event", prompt)
        self.assertIn("- partner (text): The organization or person", prompt)
        self.assertNotIn("- document_type (", prompt)
        facts = self.client.get(f"/api/uploads/{upload_id}").json()["steps"][4]["facts"]
        self.assertEqual(facts["filename"], "Telekom Rechnung 4711.txt")
        self.assertEqual(
            [(item["key"], item["value"]) for item in facts["attributes"]],
            [
                ("document_date", "2024-12-03"), ("document_type", "invoice"),
                ("currency", "EUR"), ("document_number", "4711"), ("gross_amount", "12.50"),
                ("meter_number", "A-17"), ("partner", "Telekom"),
            ],
        )
        self.assertEqual(facts["tags"], ["Telefon"])
        with self.pool.connection() as connection:
            key = connection.execute(
                "SELECT value_type, labels, builtin FROM attribute_keys WHERE key = 'meter_number'"
            ).fetchone()
            run = connection.execute(
                "SELECT result FROM step_runs WHERE upload_id = %s AND step = 'extract_facts'",
                (UUID(upload_id),),
            ).fetchone()
        assert key is not None and run is not None
        self.assertEqual((key["value_type"], key["builtin"]), ("text", False))
        self.assertEqual(key["labels"], {"de": "Zählernummer", "en": "Meter number"})
        self.assertEqual(run["result"], {
            "model": self.app.state.settings.text_model, "prompt_version": DOCUMENT_PROMPT_VERSION,
        })
        with self.pool.connection() as connection:
            documents = connection.execute("SELECT count(*) AS count FROM documents").fetchone()
        assert documents is not None
        self.assertEqual(documents["count"], 0)

        # The same bytes uploaded again are asked about again.
        second = self.prepare_document(b"Rechnung")
        self.models.reset()
        again = self.run_steps(second, "extract_facts")
        self.assertEqual(len(self.models.calls_for(FactsAnswer)), 1)
        self.assertEqual(again["facts"]["filename"], "Telekom Rechnung 4711.txt")

    def test_invalid_facts_are_retried_once_and_recorded(self):
        upload_id = self.prepare_document(b"Brief")
        self.script(facts=facts_answer(filename="..."))
        url = f"/api/uploads/{upload_id}/steps/extract_facts"
        with self.assertLogs("paperlark.api.uploads", level="ERROR"):
            response = self.client.post(url, headers=HEADERS)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(self.models.calls_for(FactsAnswer)), 2)
        stored = self.runner.results(UUID(upload_id))["extract_facts"]
        self.assertEqual(stored["error_code"], "facts_extraction_failed")
        self.assertIn("invalid file name", stored["message"])
        self.assertEqual(
            self.client.post(
                f"/api/uploads/{upload_id}/steps/register_document", headers=HEADERS
            ).status_code,
            409,
        )

    def test_embeddings_are_stored_with_the_analysis(self):
        first = self.filed_document(b"Rechnung")
        self.models.reset()
        result = self.run_steps(first, "create_embeddings")
        self.assertEqual(len(self.models.calls_for(None)), 1)
        self.assertEqual(result, {
            "step": "create_embeddings", "status": "succeeded",
            "model": self.app.state.settings.embedding_model, "chunk_count": 2,
        })
        with self.pool.connection() as connection:
            chunks = connection.execute(
                "SELECT chunk, page_from, text, vector_dims(embedding) AS dims FROM analysis_chunks ORDER BY chunk"
            ).fetchall()
            run = connection.execute(
                "SELECT result FROM step_runs WHERE upload_id = %s AND step = 'create_embeddings'",
                (UUID(first),),
            ).fetchone()
        self.assertEqual(
            [(row["chunk"], row["page_from"], row["text"], row["dims"]) for row in chunks],
            [
                (0, 1, "Rechnung", 1024),
                # The facts, labeled in the tenant's language; the document type is a code and left out.
                (1, None, "Partner: Telekom\nWährung: EUR\nDokumentnummer: 4711\n"
                           "Zählernummer: A-17\nSchlagwörter: Telefon", 1024),
            ],
        )
        assert run is not None
        self.assertNotIn("chunks", run["result"])

        wrong = self.filed_document(b"Notiz")
        self.models.embedding = lambda texts: [[1.0, 0.0] for _ in texts]
        with self.assertLogs("paperlark.api.uploads", level="ERROR"):
            response = self.client.post(
                f"/api/uploads/{wrong}/steps/create_embeddings", headers=HEADERS,
            )
        self.assertEqual(response.status_code, 409)
        stored = self.runner.results(UUID(wrong))["create_embeddings"]
        self.assertEqual(stored["error_code"], "embedding_failed")
        self.assertIn("1024 dimensions", stored["message"])

    def test_refresh_embeds_documents_of_another_model_again(self):
        upload_id = self.filed_document(b"Rechnung")
        self.run_steps(upload_id, "create_embeddings")
        settings = self.app.state.settings.model_copy(update={"embedding_model": "other-embedding"})
        self.assertEqual(embeddings.outdated(self.pool, settings.embedding_model), [UUID(upload_id)])
        result = embeddings.refresh(self.pool, settings, Runner(self.pool, settings, self.models))
        self.assertEqual(result, (1, 0))
        self.assertEqual(embeddings.outdated(self.pool, settings.embedding_model), [])
        with self.pool.connection() as connection:
            models = {row["model"] for row in connection.execute("SELECT model FROM analysis_chunks").fetchall()}
        self.assertEqual(models, {"other-embedding"})

    def test_content_without_text_embeds_only_its_facts(self):
        upload_id = self.filed_document(b"<body>")
        self.models.reset()
        result = self.run_steps(upload_id, "create_embeddings")
        self.assertEqual((result["status"], result["chunk_count"]), ("succeeded", 1))
        self.assertTrue(self.models.calls_for(None)[0].texts[0].startswith("Partner: Telekom"))

    def test_update_replaces_content_only_at_the_expected_revision(self):
        first = self.prepare_document(b"Rechnung")
        self.run_steps(first, "extract_facts", "register_document")
        document_id = str(self.store.get(UUID(first))["document_id"])

        def post(content, revision):
            return self.client.post(
                "/api/uploads",
                params={"filename": "neu.txt", "document_id": document_id,
                        "expected_revision": revision},
                content=content, headers=HEADERS,
            )

        def update(content, revision):
            upload_id = post(content, revision).json()["upload_id"]
            self.run_steps(
                upload_id, "identify_and_validate", "hash_and_store_original",
                "extract_technical_data", "extract_content", "extract_facts",
            )
            return upload_id

        # Both are accepted at revision 1; the first one registered wins.
        current = update(b"Neu 1", 1)
        racing = update(b"Neu 2", 1)
        registered = self.run_steps(current, "register_document")
        self.assertEqual(
            (registered["document_id"], registered["filename"], registered["kept"]),
            (document_id, "test.txt", True),
        )
        self.assertEqual(self.run_steps(current, "register_document")["document_id"], document_id)
        with self.assertLogs("paperlark.api.uploads", level="ERROR"):
            response = self.client.post(
                f"/api/uploads/{racing}/steps/register_document", headers=HEADERS,
            )
        self.assertEqual(response.status_code, 409)
        failed = self.runner.results(UUID(racing))["register_document"]
        self.assertEqual(failed["error_code"], "revision_conflict")
        with self.pool.connection() as connection:
            documents = connection.execute(
                "SELECT d.revision, d.content_id = u.content_id AS current "
                "FROM documents AS d JOIN uploads AS u ON u.id = %s",
                (UUID(current),),
            ).fetchall()
        self.assertEqual([(row["revision"], row["current"]) for row in documents], [(2, True)])
        # Known to be outdated when it arrives: refused before any work or receipt.
        existing = set((self.tenant_dir / "uploads").iterdir())
        with self.pool.connection() as connection:
            jobs = connection.execute("SELECT count(*) AS n FROM jobs").fetchone()
        stale = post(b"Neu 3", 1)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(set((self.tenant_dir / "uploads").iterdir()), existing)
        with self.pool.connection() as connection:
            self.assertEqual(connection.execute("SELECT count(*) AS n FROM jobs").fetchone(), jobs)
        self.assertEqual(self.client.post(
            "/api/uploads", params={"filename": "x.txt", "document_id": document_id},
            content=b"x", headers=HEADERS,
        ).status_code, 422)
        unknown = self.client.post(
            "/api/uploads",
            params={"filename": "x.txt", "document_id": str(uuid4()), "expected_revision": 1},
            content=b"x", headers=HEADERS,
        )
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(set((self.tenant_dir / "uploads").iterdir()), existing)

    def test_lost_claim_discards_the_result(self):
        upload_id = self.upload().json()["upload_id"]
        with self.assertRaises(StaleRun):
            self.runner.run(UUID(upload_id), "identify_and_validate", fence=lambda _connection: False)
        self.assertNotIn("identify_and_validate", self.runner.results(UUID(upload_id)))
        queue = JobQueue(self.pool, lease_seconds=60)
        job = queue.claim()
        assert job is not None and job.id == UUID(upload_id)
        result = self.runner.run(
            UUID(upload_id), "identify_and_validate",
            fence=lambda connection: queue.holds_lease(connection, job),
        )
        self.assertEqual(result["status"], "succeeded")

    def test_photos_run_their_own_pipeline_and_take_images_only(self):
        buffer = io.BytesIO()
        with Image.new("RGB", (20, 10), "green") as image:
            image.save(buffer, format="PNG")
        self.app.state.settings.pipeline_upload_max_bytes = 1024 * 1024
        response = self.client.post(
            "/api/uploads", params={"filename": "Urlaub.png", "library": "photos"},
            content=buffer.getvalue(), headers=HEADERS,
        ).json()
        self.assertEqual([step["step"] for step in response["steps"]], [
            "identify_and_validate", "hash_and_store_original", "extract_technical_data",
            "describe_photo", "extract_photo_facts", "register_photo", "create_embeddings",
        ])
        upload_id = response["upload_id"]
        self.script(photo_facts=photo_facts_answer(
            attributes=[{"key": "location", "value": "Allgäu"}], tags=["Wandern"],
        ))
        self.run_steps(
            upload_id, "identify_and_validate", "hash_and_store_original",
            "extract_technical_data", "describe_photo",
        )
        result = self.run_steps(upload_id, "extract_photo_facts")
        prompt = self.models.calls_for(PhotoFactsAnswer)[-1].prompt
        self.assertIn("Green meadow", prompt)
        self.assertNotIn("Urlaub.png", prompt)
        self.assertEqual(self.models.calls_for(FactsAnswer), [])
        self.assertEqual(result["prompt_version"], PHOTO_PROMPT_VERSION)
        facts = result["facts"]
        self.assertEqual(
            (facts["filename"], [(item["key"], item["value"]) for item in facts["attributes"]]),
            (None, [("location", "Allgäu")]),
        )
        self.assertEqual(facts["tags"], ["Wandern"])
        # Anything but an image is refused by the media library.
        text = self.client.post(
            "/api/uploads", params={"filename": "Brief.txt", "library": "photos"},
            content=b"Brief", headers=HEADERS,
        ).json()["upload_id"]
        rejected = self.run_steps(text, "identify_and_validate")
        self.assertEqual((rejected["status"], rejected["error_code"]), ("failed", "not_an_image"))

    def test_hash_storage_and_later_stages_require_their_predecessors(self):
        upload_id = self.upload().json()["upload_id"]
        prefix = f"/api/uploads/{upload_id}/steps"
        self.assertEqual(
            self.client.post(f"{prefix}/hash_and_store_original", headers=HEADERS).status_code, 409
        )
        self.client.post(f"{prefix}/identify_and_validate", headers=HEADERS)
        self.assertEqual(
            self.client.post(f"{prefix}/extract_content", headers=HEADERS).status_code, 409
        )
        self.assertFalse((self.tenant_dir / "archive").exists())

    def test_hash_storage_failure_is_recorded_and_preserves_upload_for_retry(self):
        upload_id = self.upload().json()["upload_id"]
        prefix = f"/api/uploads/{upload_id}/steps"
        self.client.post(f"{prefix}/identify_and_validate", headers=HEADERS)
        with patch("paperlark.pipeline.archive.store_original", side_effect=OSError("test")):
            with self.assertLogs("paperlark.api.uploads", level="ERROR"):
                response = self.client.post(f"{prefix}/hash_and_store_original", headers=HEADERS)
        self.assertEqual(response.status_code, 409)
        stored = self.runner.results(UUID(upload_id))["hash_and_store_original"]
        self.assertEqual(stored["status"], "failed")
        self.assertEqual(stored["error_code"], "original_storage_failed")
        self.assertTrue((self.tenant_dir / "uploads" / upload_id / "source").is_file())
        self.assertEqual(
            self.client.post(f"{prefix}/extract_content", headers=HEADERS).status_code, 409
        )
        self.assertEqual(
            self.client.post(f"{prefix}/hash_and_store_original", headers=HEADERS).json()["status"],
            "succeeded",
        )

    def test_hash_result_database_failure_can_reuse_already_stored_bytes(self):
        upload_id = self.upload().json()["upload_id"]
        prefix = f"/api/uploads/{upload_id}/steps"
        self.client.post(f"{prefix}/identify_and_validate", headers=HEADERS)
        with patch.object(PipelineStore, "save_run", side_effect=OperationalError("test")):
            with self.assertLogs("paperlark.api.uploads", level="ERROR"):
                response = self.client.post(f"{prefix}/hash_and_store_original", headers=HEADERS)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(
            "hash_and_store_original", self.runner.results(UUID(upload_id))
        )
        response = self.client.post(f"{prefix}/hash_and_store_original", headers=HEADERS)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["reused"])
        self.assertEqual(len(list((self.tenant_dir / "archive").glob("*/*.original.*"))), 1)

    def test_technical_results_and_safe_preview_survive_a_fresh_api_client(self):
        upload_id = self.upload(b"# test").json()["upload_id"]
        prefix = f"/api/uploads/{upload_id}"
        self.assertEqual(self.client.get(f"{prefix}/preview").status_code, 404)
        self.client.post(f"{prefix}/steps/identify_and_validate", headers=HEADERS)
        self.assertEqual(
            self.client.post(f"{prefix}/steps/extract_technical_data", headers=HEADERS).status_code,
            409,
        )
        self.client.post(f"{prefix}/steps/hash_and_store_original", headers=HEADERS)
        self.assertEqual(
            self.client.post(f"{prefix}/steps/extract_content", headers=HEADERS).status_code, 409
        )
        response = self.client.post(f"{prefix}/steps/extract_technical_data", headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["technical_data"]["line_count"], 1)
        self.assertEqual(
            self.runner.results(UUID(upload_id))["extract_technical_data"], result
        )
        with TestClient(self.app) as fresh_client:
            self.assertEqual(fresh_client.get(prefix).json()["steps"][2], result)
            preview = fresh_client.get(f"{prefix}/preview")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.content, b"# test")
        self.assertEqual(preview.headers["content-type"], "text/plain; charset=utf-8")
        self.assertEqual(preview.headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", preview.headers["content-security-policy"])
        cached = self.client.get(f"{prefix}/preview", headers={"If-None-Match": preview.headers["etag"]})
        self.assertEqual(cached.status_code, 304)
        self.assertEqual(list(self.tenant_dir.rglob("*.json")), [])
        self.assertEqual(self.client.get(f"/api/uploads/{uuid4()}/preview").status_code, 404)
        self.app.dependency_overrides.clear()
        self.assertEqual(self.client.get(f"{prefix}/preview").status_code, 401)

    def test_technical_failure_is_persisted_and_retry_clears_the_error(self):
        upload_id = self.upload().json()["upload_id"]
        prefix = f"/api/uploads/{upload_id}/steps"
        self.client.post(f"{prefix}/identify_and_validate", headers=HEADERS)
        self.client.post(f"{prefix}/hash_and_store_original", headers=HEADERS)
        with patch("paperlark.pipeline.archive.write_once", side_effect=OSError("test")):
            with self.assertLogs("paperlark.api.uploads", level="ERROR"):
                response = self.client.post(f"{prefix}/extract_technical_data", headers=HEADERS)
        self.assertEqual(response.status_code, 409)
        failed = self.runner.results(UUID(upload_id))["extract_technical_data"]
        self.assertEqual(failed["error_code"], "technical_extraction_failed")
        self.assertEqual(
            self.client.post(f"{prefix}/extract_content", headers=HEADERS).status_code, 409
        )
        response = self.client.post(f"{prefix}/extract_technical_data", headers=HEADERS)
        self.assertEqual(response.json()["status"], "succeeded")
        self.assertNotIn("error_code", response.json())
        self.assertEqual(
            [path.read_bytes() for path in (self.tenant_dir / "archive").glob("*/*.original.*")],
            [b"test"],
        )

    def test_technical_database_failure_reuses_preview_on_retry(self):
        upload_id = self.upload().json()["upload_id"]
        prefix = f"/api/uploads/{upload_id}/steps"
        self.client.post(f"{prefix}/identify_and_validate", headers=HEADERS)
        self.client.post(f"{prefix}/hash_and_store_original", headers=HEADERS)
        with patch.object(PipelineStore, "save_run", side_effect=OperationalError("test")):
            with self.assertLogs("paperlark.api.uploads", level="ERROR"):
                response = self.client.post(f"{prefix}/extract_technical_data", headers=HEADERS)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(
            "extract_technical_data", self.runner.results(UUID(upload_id))
        )
        previews = list(self.tenant_dir.rglob("*.technical-preview.txt"))
        self.assertEqual(len(previews), 1)
        modified = previews[0].stat().st_mtime_ns
        response = self.client.post(f"{prefix}/extract_technical_data", headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "succeeded")
        self.assertEqual(previews[0].stat().st_mtime_ns, modified)

    def test_rejected_format_moves_intact_upload_once_and_blocks_later_stages(self):
        response = self.upload(b"7z\xbc\xaf\x27\x1c")
        upload_id = response.json()["upload_id"]
        url = f"/api/uploads/{upload_id}/steps/identify_and_validate"
        result = self.client.post(url, headers=HEADERS)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["status"], "failed")
        self.assertEqual(result.json()["error_code"], "unsupported_archive")
        failed = self.tenant_dir / "failed" / "uploads" / upload_id
        self.assertEqual((failed / "source").read_bytes(), b"7z\xbc\xaf\x27\x1c")
        self.assertFalse((self.tenant_dir / "uploads" / upload_id).exists())
        self.assertEqual(self.client.post(url, headers=HEADERS).json(), result.json())
        status = self.client.get(f"/api/uploads/{upload_id}")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["state"], "failed")
        self.assertEqual(status.json()["steps"][0], result.json())
        stored = self.store.get(UUID(upload_id))
        self.assertEqual(stored["state"], "failed")
        self.assertIsNone(stored["content_id"])
        self.assertEqual(
            self.runner.results(UUID(upload_id))["identify_and_validate"], result.json()
        )
        self.assertEqual(list(self.tenant_dir.rglob("*.json")), [])
        self.assertEqual(
            self.client.post(
                f"/api/uploads/{upload_id}/steps/extract_content", headers=HEADERS
            ).status_code,
            409,
        )

    def test_office_documents_are_rejected_and_kept_unchanged(self):
        response = self.client.post(
            "/api/uploads?filename=document.DOCX&library=documents",
            content=b"PK\x03\x04",
            headers=HEADERS,
        )
        self.assertEqual(response.status_code, 201)
        upload_id = response.json()["upload_id"]
        result = self.client.post(
            f"/api/uploads/{upload_id}/steps/identify_and_validate", headers=HEADERS
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(
            (result.json()["status"], result.json()["error_code"], result.json()["format"]),
            ("failed", "unsupported_format", "docx"),
        )
        self.assertEqual(
            (self.tenant_dir / "failed" / "uploads" / upload_id / "source").read_bytes(), b"PK\x03\x04",
        )

    def test_failed_transfer_preserves_original_and_can_be_retried(self):
        upload_id = self.upload(b"7z\xbc\xaf\x27\x1c").json()["upload_id"]
        url = f"/api/uploads/{upload_id}/steps/identify_and_validate"
        with patch.object(Incoming, "quarantine", side_effect=OSError("test")):
            with self.assertLogs("paperlark.api.uploads", level="ERROR"):
                result = self.client.post(url, headers=HEADERS)
        self.assertEqual(result.status_code, 409)
        self.assertEqual(
            (self.tenant_dir / "uploads" / upload_id / "source").read_bytes(),
            b"7z\xbc\xaf\x27\x1c",
        )
        self.assertEqual(self.client.post(url, headers=HEADERS).json()["status"], "failed")
        self.assertTrue((self.tenant_dir / "failed" / "uploads" / upload_id / "source").is_file())

    def test_failed_destination_collision_preserves_both_files(self):
        upload_id = self.upload(b"7z\xbc\xaf\x27\x1c").json()["upload_id"]
        failed = self.tenant_dir / "failed" / "uploads" / upload_id
        failed.mkdir(parents=True)
        (failed / "source").write_bytes(b"existing")
        with self.assertLogs("paperlark.api.uploads", level="ERROR"):
            result = self.client.post(
                f"/api/uploads/{upload_id}/steps/identify_and_validate", headers=HEADERS
            )
        self.assertEqual(result.status_code, 409)
        self.assertEqual((failed / "source").read_bytes(), b"existing")
        self.assertEqual(
            (self.tenant_dir / "uploads" / upload_id / "source").read_bytes(),
            b"7z\xbc\xaf\x27\x1c",
        )

    def test_missing_auth_and_request_header_cannot_upload(self):
        self.assertEqual(
            self.client.post("/api/uploads?filename=test.txt", content=b"a").status_code,
            422,
        )
        self.assertFalse((self.tenant_dir / "uploads").exists())
        self.app.dependency_overrides.clear()
        self.assertEqual(self.upload().status_code, 401)
        self.assertEqual(
            self.client.get(f"/api/uploads/{uuid4()}").status_code, 401
        )
        self.assertEqual(
            self.client.post(
                f"/api/uploads/{uuid4()}/steps/identify_and_validate", headers=HEADERS
            ).status_code,
            401,
        )
        self.assertFalse((self.tenant_dir / "uploads").exists())

    def test_upload_limit_accepts_boundary_and_cleans_up_oversized_transfer(self):
        result = self.upload(b"12345678")
        self.assertEqual(result.status_code, 201)
        existing = set((self.tenant_dir / "uploads").iterdir())
        oversized = self.upload(b"123456789")
        self.assertEqual(oversized.status_code, 413)
        self.assertEqual(set((self.tenant_dir / "uploads").iterdir()), existing)

    def test_interrupted_stream_never_publishes_a_receipt(self):
        async def chunks():
            yield b"part"
            raise ConnectionError("Interrupted test stream")

        with self.assertRaises(ConnectionError):
            asyncio.run(
                store_upload(
                    Incoming(self.tenant_dir), self.store,
                    UploadRequest("test.txt", UploadTarget(library="documents")), chunks(), 8,
                )
            )
        self.assertEqual(list((self.tenant_dir / "uploads").iterdir()), [])

    def test_incomplete_upload_is_rejected_without_receipt(self):
        response = self.client.post(
            "/api/uploads?filename=test.txt&library=documents",
            content=b"a",
            headers={**HEADERS, "Content-Length": "2"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(list((self.tenant_dir / "uploads").iterdir()), [])

    def test_invalid_uploads_and_steps_are_reported(self):
        self.assertEqual(
            self.client.post(
                "/api/uploads?filename=%20&library=documents", content=b"a", headers=HEADERS
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.get("/api/uploads/not-a-uuid").status_code, 422
        )
        self.assertEqual(
            self.client.get(f"/api/uploads/{uuid4()}").status_code, 404
        )
        upload_id = self.upload().json()["upload_id"]
        self.assertEqual(
            self.client.post(
                f"/api/uploads/{upload_id}/steps/not_a_step", headers=HEADERS
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                f"/api/uploads/{uuid4()}/steps/identify_and_validate", headers=HEADERS
            ).status_code,
            404,
        )

    def test_changed_or_missing_source_fails_the_step_but_not_the_status(self):
        upload_id = self.upload().json()["upload_id"]
        url = f"/api/uploads/{upload_id}/steps/identify_and_validate"
        source = self.tenant_dir / "uploads" / upload_id / "source"
        source.write_bytes(b"changed")
        with self.assertLogs("paperlark.api.uploads", level="ERROR"):
            changed = self.client.post(url, headers=HEADERS)
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(
            self.runner.results(UUID(upload_id))["identify_and_validate"]["error_code"],
            "validation_failed",
        )
        source.unlink()
        with self.assertLogs("paperlark.api.uploads", level="ERROR"):
            missing = self.client.post(url, headers=HEADERS)
        self.assertEqual(missing.status_code, 409)
        # The status reads the database only.
        status = self.client.get(f"/api/uploads/{upload_id}")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["state"], "failed")

    def test_corrupt_step_result_is_not_misreported_as_missing(self):
        upload_id = self.upload().json()["upload_id"]
        self.run_steps(upload_id, "identify_and_validate")
        with self.pool.connection() as connection:
            connection.execute(
                "UPDATE step_runs SET result = %s WHERE upload_id = %s",
                (Jsonb({"size_bytes": "invalid"}), UUID(upload_id)),
            )
        with self.assertLogs("paperlark.api.uploads", level="ERROR"):
            response = self.client.get(f"/api/uploads/{upload_id}")
        self.assertEqual(response.status_code, 409)

    def test_missing_database_record_is_not_recreated_from_source(self):
        upload_id = self.upload().json()["upload_id"]
        with self.pool.connection() as connection:
            connection.execute("DELETE FROM uploads WHERE id = %s", (UUID(upload_id),))
        self.assertEqual(
            self.client.get(f"/api/uploads/{upload_id}").status_code, 404
        )
        self.assertTrue((self.tenant_dir / "uploads" / upload_id / "source").is_file())

    def test_database_failure_returns_error_and_removes_the_unregistered_bytes(self):
        # The client gets an error and sends the file again; nothing refers to these bytes.
        with patch.object(PipelineStore, "create_upload", side_effect=OperationalError("test")):
            with self.assertLogs("paperlark", level="ERROR"):
                response = self.upload()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(list((self.tenant_dir / "uploads").glob("*/source")), [])
        self.assertEqual(list(self.tenant_dir.rglob("*.json")), [])

    def test_validation_database_failure_does_not_move_source(self):
        upload_id = self.upload(b"7z\xbc\xaf\x27\x1c").json()["upload_id"]
        url = f"/api/uploads/{upload_id}/steps/identify_and_validate"
        with patch.object(PipelineStore, "save_run", side_effect=OperationalError("test")):
            with self.assertLogs("paperlark.api.uploads", level="ERROR"):
                response = self.client.post(url, headers=HEADERS)
        self.assertEqual(response.status_code, 503)
        self.assertTrue((self.tenant_dir / "uploads" / upload_id / "source").is_file())
        self.assertFalse((self.tenant_dir / "failed").exists())
        stored = self.store.get(UUID(upload_id))
        self.assertEqual(stored["state"], "received")
        self.assertNotIn("identify_and_validate", self.runner.results(UUID(upload_id)))
        self.assertEqual(self.client.post(url, headers=HEADERS).json()["status"], "failed")

    def test_invalid_upload_targets_are_rejected_before_storing(self):
        for params in [
            {},
            {"folder": "Telekom"},
            {"library": "documents", "folder": "../x"},
            {"library": "documents", "folder": "a//b"},
            {"library": "elsewhere", "folder": "a"},
            {"library": "documents", "document_id": str(uuid4()), "expected_revision": 1},
            {"library": "documents", "folder": "a", "inbox": "true"},
        ]:
            with self.subTest(params=params):
                response = self.client.post(
                    "/api/uploads", params={"filename": "t.txt", **params}, content=b"x",
                    headers=HEADERS,
                )
                self.assertEqual(response.status_code, 422, response.text)
        self.assertFalse((self.tenant_dir / "uploads").exists())

    def test_upload_queues_one_job_that_the_worker_runs_to_the_end(self):
        upload_id = self.upload_to(b"Rechnung")
        queue = JobQueue(self.pool, lease_seconds=60)
        job = queue.claim()
        assert job is not None
        self.assertEqual((job.id, job.kind), (UUID(upload_id), PROCESS_UPLOAD))
        process_job(queue, job, JobHandlers(self.runner))
        with self.pool.connection() as connection:
            row = connection.execute("SELECT status, result FROM jobs WHERE id = %s", (job.id,)).fetchone()
        assert row is not None
        self.assertEqual(row["status"], "succeeded")
        self.assertEqual(row["result"], {"upload_id": upload_id, "state": "filed"})
        status = self.client.get(f"/api/uploads/{upload_id}").json()
        self.assertTrue(all(step["status"] == "succeeded" for step in status["steps"]))

    def test_failing_step_retries_only_transient_errors(self):
        queue = JobQueue(self.pool, lease_seconds=60)
        upload_id = self.upload_to(b"Rechnung")
        job = queue.claim()
        assert job is not None
        self.models.answers[FactsAnswer] = OSError("model down")
        with self.assertLogs("paperlark.worker", level="ERROR"):
            process_job(queue, job, JobHandlers(self.runner))
        with self.pool.connection() as connection:
            row = connection.execute("SELECT status FROM jobs WHERE id = %s", (job.id,)).fetchone()
            connection.execute(
                "UPDATE jobs SET available_at = now() WHERE id = %s", (job.id,),
            )
        assert row is not None
        self.assertEqual(row["status"], "queued")
        job = queue.claim()
        assert job is not None
        self.script(facts=facts_answer(filename="..."))
        with self.assertLogs("paperlark.worker", level="ERROR"):
            process_job(queue, job, JobHandlers(self.runner))
        with self.pool.connection() as connection:
            row = connection.execute("SELECT status, attempts FROM jobs WHERE id = %s", (job.id,)).fetchone()
        assert row is not None
        self.assertEqual((row["status"], row["attempts"]), ("failed", 2))
        self.assertEqual(self.store.get(UUID(upload_id))["state"], "failed")


    def test_last_failed_attempt_quarantines_the_incoming_file(self):
        queue = JobQueue(self.pool, lease_seconds=60, default_max_attempts=1)
        upload_id = self.client.post(
            "/api/uploads", params={"filename": "t.txt", "library": "documents"},
            content=b"test", headers=HEADERS,
        ).json()["upload_id"]
        with self.pool.connection() as connection:
            connection.execute("UPDATE jobs SET max_attempts = 1 WHERE id = %s", (UUID(upload_id),))
        job = queue.claim()
        assert job is not None
        with patch("paperlark.pipeline.archive.store_original", side_effect=OSError("disk full")):
            with self.assertLogs("paperlark.worker", level="ERROR"):
                process_job(queue, job, JobHandlers(self.runner))
        with self.pool.connection() as connection:
            row = connection.execute("SELECT status FROM jobs WHERE id = %s", (job.id,)).fetchone()
        self.assertEqual(row, {"status": "failed"})
        self.assertFalse((self.tenant_dir / "uploads" / upload_id).exists())
        self.assertEqual(
            (self.tenant_dir / "failed" / "uploads" / upload_id / "source").read_bytes(), b"test",
        )

    def test_sweep_handles_incoming_files_no_job_will_handle(self):
        archived = self.upload_to(b"Rechnung")
        self.run_steps(archived, "identify_and_validate", "hash_and_store_original")
        # A crash between the commit and removing the incoming file leaves it behind.
        leftover = self.tenant_dir / "uploads" / archived
        leftover.mkdir()
        (leftover / "source").write_bytes(b"Rechnung")
        failed = self.upload_to(b"Brief")
        waiting = self.upload_to(b"Notiz")
        with self.pool.connection() as connection:
            connection.execute("UPDATE jobs SET status = 'failed' WHERE id = %s", (UUID(failed),))
        orphan = self.tenant_dir / "uploads" / str(uuid4())
        orphan.mkdir()
        (orphan / "source.part").write_bytes(b"half")
        # A directory with unexpected files is skipped without blocking the others.
        blocked = self.tenant_dir / "uploads" / str(uuid4())
        blocked.mkdir()
        (blocked / ".DS_Store").write_bytes(b"")
        self.assertEqual(sweep_incoming(self.runner, older_than_seconds=3600), 0)
        with self.assertLogs("paperlark.jobs.upkeep", level="ERROR"):
            self.assertEqual(sweep_incoming(self.runner, older_than_seconds=-1), 3)
        blocked.joinpath(".DS_Store").unlink()
        blocked.rmdir()
        remaining = {path.name for path in (self.tenant_dir / "uploads").iterdir()}
        self.assertEqual(remaining - {".locks"}, {waiting})
        self.assertTrue((self.tenant_dir / "failed" / "uploads" / failed / "source").is_file())


if __name__ == "__main__":
    unittest.main()
