"""Shared setup for API tests against the isolated test database."""

import os
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI
from fastapi import Request
from fastapi.testclient import TestClient

from paperlark.api import errors
from paperlark.api.documents import router as documents_router
from paperlark.api.access import require_authenticated
from paperlark.api.folders import router as folders_router
from paperlark.api.media import router as media_router
from paperlark.api.search import router as search_router
from paperlark.api.settings import router as settings_router
from paperlark.api.suggestions import router as suggestions_router
from paperlark.api.sync import router as sync_router
from paperlark.api.uploads import router as uploads_router
from paperlark.core.config import Settings
from paperlark.auth import Principal
from paperlark.db import tenancy
from paperlark.db.migrations import migrate
from paperlark.db.pool import create_pool
from paperlark.db.tenancy import TenantPool
from fakes import FakeModelClient
from paperlark.library.matching import MatchAnswer
from paperlark.pipeline.analysis import load_pages
from paperlark.pipeline.facts.answer import DocumentFactsAnswer, PhotoFactsAnswer
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.store import PipelineStore
from paperlark.pipeline.vision import PageReading, PhotoDescription

HEADERS = {"X-Paperlark-Request": "1", "Content-Type": "text/plain"}
TESTER = {"X-Paperlark-Request": "1"}


def facts_answer(**changes):
    values = {
        "document_type": "invoice",
        "document_date": "2024-12-03",
        "attributes": [
            {"key": "partner", "value": "Telekom"},
            {"key": "document_number", "value": "4711"},
            {"key": "gross_amount", "value": "12.50"},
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
    return DocumentFactsAnswer.model_validate({**values, **changes})


def photo_facts_answer(**changes):
    values = {
        "attributes": [{"key": "subject", "value": "Wiese"}],
        "new_keys": [],
        "tags": ["Natur"],
    }
    return PhotoFactsAnswer.model_validate({**values, **changes})


MEADOW = PhotoDescription(description="Green meadow", visible_text="")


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
        self.raw_pool = create_pool(Settings.from_env())
        self.raw_pool.open(wait=True, timeout=10)
        self.addCleanup(self.raw_pool.close)
        self.tenant_id = tenancy.ensure(self.raw_pool, "test", self.data_dir)
        self.tenant_dir = tenancy.data_dir(self.data_dir, self.tenant_id)
        self.pool = TenantPool(self.raw_pool, self.tenant_id)
        with self.pool.connection() as connection:
            connection.execute("DELETE FROM uploads")
            connection.execute("DELETE FROM jobs")
            connection.execute("DELETE FROM memberships")
            connection.execute("DELETE FROM folders")
            connection.execute("DELETE FROM documents")
            connection.execute("DELETE FROM contents")
            connection.execute("DELETE FROM attribute_keys WHERE NOT builtin")
            connection.execute("DELETE FROM settings")
            connection.execute("DELETE FROM changes")
            connection.execute("DELETE FROM dismissed_folder_paths")
        self.store = PipelineStore(self.pool)
        self.models = FakeModelClient()
        self.script()
        self.app = FastAPI()
        errors.install(self.app)
        self.app.state.pool = self.raw_pool
        self.app.state.tenant_id = self.tenant_id
        self.app.state.models = self.models
        self.app.state.settings = Settings(
            database_url="unused",
            data_dir=self.data_dir,
            pipeline_upload_max_bytes=8,
        )
        def test_auth(request: Request):
            request.state.principal = Principal(self.tenant_id, UUID(int=1), UUID(int=2), "test")
        self.app.dependency_overrides[require_authenticated] = test_auth
        self.runner = Runner(self.pool, self.app.state.settings, self.models)
        for router in (
            uploads_router, settings_router, folders_router, documents_router, media_router,
            sync_router, suggestions_router, search_router,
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

    def script(
        self, facts=None, folders=(), possible=(), new_folder=None, no=(), vision=None,
        photo=None, photo_facts=None,
    ):
        """Set the fake model's answers: facts and folder matches of documents, what a
        document image reads (`vision`), and a photo's description and facts."""
        self.models.answers[DocumentFactsAnswer] = facts or facts_answer()
        self.models.answers[MatchAnswer] = match_answer(
            *folders, possible=possible, no=no, new_folder=new_folder,
        )
        if vision is not None:
            self.models.answers[PageReading] = vision
        else:
            self.models.answers.pop(PageReading, None)
        self.models.answers[PhotoDescription] = photo or MEADOW
        self.models.answers[PhotoFactsAnswer] = photo_facts or photo_facts_answer()

    def process(self, upload_id, **answers):
        self.script(**answers)
        return self.runner.process(UUID(upload_id))

    def document_of(self, upload_id):
        document_id = self.store.get(UUID(upload_id))["document_id"]
        self.assertIsNotNone(document_id)
        return self.client.get(f"/api/documents/{document_id}").json()
