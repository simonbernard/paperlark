"""Shared setup for API tests against the isolated test database."""

import os
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from paperlark.api.documents import router as documents_router
from paperlark.api.folders import router as folders_router
from paperlark.api.media import router as media_router
from paperlark.api.settings import router as settings_router
from paperlark.api.suggestions import router as suggestions_router
from paperlark.api.sync import router as sync_router
from paperlark.api.uploads import router as uploads_router
from paperlark.core.config import Settings
from paperlark.db.migrations import migrate
from paperlark.db.pool import create_pool
from paperlark.library.matching import MatchAnswer
from paperlark.pipeline.models import OllamaClient
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.steps.facts import FactsAnswer
from paperlark.pipeline.store import PipelineStore, load_pages

HEADERS = {"X-Paperlark-Request": "1", "Content-Type": "text/plain"}
TESTER = {"X-Paperlark-Request": "1"}


def fake_embed(_model, texts):
    """Deterministic 1024-dimensional vectors: texts mentioning "Rechnung" point one way."""
    return [
        [1.0, 0.0] + [0.0] * 1022 if "rechnung" in text.lower() else [0.0, 1.0] + [0.0] * 1022
        for text in texts
    ]


def facts_answer(**changes):
    values = {
        "partner_id": None,
        "new_partner_name": "Telekom",
        "document_type": "invoice",
        "document_date": "2024-12-03",
        "attributes": [
            {"key": "document_number", "value": "4711"},
            {"key": "amount", "value": "12.50"},
            {"key": "currency", "value": "EUR"},
            {"key": "meter_number", "value": "A-17"},
        ],
        "new_keys": [{
            "key": "meter_number", "value_type": "text", "description": "Utility meter number.",
            "labels": {"de": "Zählernummer", "en": "Meter number"},
        }],
        "tags": ["Telefon"],
        "filename": "2024-12-03 Telekom Rechnung 4711",
    }
    return FactsAnswer.model_validate({**values, **changes})


def match_answer(*paths, possible=(), no=(), new_folder=None):
    """Clear matches for `paths`, possible ones, rejected ones (`no`), and an optional new folder."""
    return MatchAnswer.model_validate({
        "folders": [
            {"path": path, "fit": fit, "reason": f"Fits {path}"}
            for fit, group in (("clear", paths), ("possible", possible), ("no", no))
            for path in group
        ],
        "new_folder": new_folder,
    })


class ApiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("PAPERLARK_TEST_DATABASE") != "1":
            raise RuntimeError("API tests require an isolated database and PAPERLARK_TEST_DATABASE=1")
        migrate()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data_dir = Path(self.temporary.name)
        self.pool = create_pool(Settings.from_env())
        self.pool.open(wait=True, timeout=10)
        self.addCleanup(self.pool.close)
        with self.pool.connection() as connection:
            connection.execute("DELETE FROM uploads")
            connection.execute("DELETE FROM jobs")
            connection.execute("DELETE FROM memberships")
            connection.execute("DELETE FROM folders")
            connection.execute("DELETE FROM documents")
            connection.execute("DELETE FROM contents")
            connection.execute("DELETE FROM partners")
            connection.execute("DELETE FROM attribute_keys WHERE NOT builtin")
            connection.execute("DELETE FROM settings")
            connection.execute("DELETE FROM changes")
            connection.execute("DELETE FROM dismissed_folder_paths")
        self.store = PipelineStore(self.pool)
        # Unpatched model calls would reach this unused address and fail.
        self.models = OllamaClient("http://127.0.0.1:9")
        self.app = FastAPI()
        self.app.state.pool = self.pool
        self.app.state.models = self.models
        self.app.state.settings = Settings(
            database_url="unused",
            data_dir=self.data_dir,
            dev_api_enabled=True,
            pipeline_upload_max_bytes=8,
        )
        self.runner = Runner(self.pool, self.app.state.settings, self.models)
        for router in (
            uploads_router, settings_router, folders_router, documents_router, media_router,
            sync_router, suggestions_router,
        ):
            self.app.include_router(router, prefix="/api")
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def pages(self, upload_id):
        with self.pool.connection() as connection:
            return [asdict(page) for page in load_pages(connection, UUID(upload_id))]

    def upload(self, content=b"test"):
        return self.client.post(
            "/api/uploads",
            params={"filename": "../../test.txt", "library": "documents"},
            content=content,
            headers=HEADERS,
        )

    def upload_to(
        self, content, library="documents", folder=None, filename="t.txt", inbox=False,
        modified_at=None,
    ):
        params = {"filename": filename, "library": library}
        if modified_at is not None:
            params["modified_at"] = modified_at
        if folder is not None:
            params["folder"] = folder
        if inbox:
            params["inbox"] = "true"
        response = self.client.post("/api/uploads", params=params, content=content, headers=HEADERS)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["upload_id"]

    def answers(self, facts=None, folders=(), possible=(), new_folder=None, no=()):
        """A fake model that answers each schema: facts, or the given folder paths."""
        def generate_json(model, prompt, schema, images=None):
            if schema is FactsAnswer:
                return facts or facts_answer()
            if schema is MatchAnswer:
                return match_answer(*folders, possible=possible, no=no, new_folder=new_folder)
            raise AssertionError(f"Unexpected schema {schema}")
        return generate_json

    def process(
        self, upload_id, facts=None, folders=(), vision=None, possible=(), new_folder=None, no=(),
    ):
        answers = self.answers(facts, folders, possible, new_folder, no)
        with patch.object(self.models, "generate_json", side_effect=answers), \
                patch.object(self.models, "embed", side_effect=fake_embed), \
                patch("paperlark.pipeline.vision.transcribe", return_value=vision):
            return self.runner.process(UUID(upload_id))

    def document_of(self, upload_id):
        document_id = self.store.get(UUID(upload_id))["document_id"]
        self.assertIsNotNone(document_id)
        return self.client.get(f"/api/documents/{document_id}").json()
