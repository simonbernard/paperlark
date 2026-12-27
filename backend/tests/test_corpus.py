"""The real-document corpus: every file in tests/files through the whole pipeline.

Run with PAPERLARK_CORPUS_TESTS=1 and a reachable MODEL_URL:

    PAPERLARK_CORPUS_TESTS=1 scripts/test.sh -m corpus
    PAPERLARK_CORPUS_TESTS=1 scripts/test.sh -m corpus -k "D01 or P03"

Each file is uploaded once into a fresh tenant, processed by the worker's
runner with the configured models, and compared with its expectation in
corpus.py. Each file's result, with every failed check and what was found,
is printed as soon as the file is done and added to tests/files/report.json;
files not run keep their earlier results there, so model or prompt changes
can be compared over time. On a CPU the whole corpus takes hours; select
files with -k: "test_document", "test_photo", or a file name such as "D01_".
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from PIL import Image

from corpus import ANY, DOCUMENTS, MODIFIED, PHOTOS, PROFILE, PROFILE_NAMES, SERIES, Expect
from paperlark.core.config import Settings
from paperlark.core.models import OllamaClient
from paperlark.db import tenancy
from paperlark.db.migrations import migrate
from paperlark.db.pool import create_pool
from paperlark.db.tenancy import TenantPool
from paperlark.library import documents
from paperlark.pipeline.analysis import load_pages
from paperlark.pipeline.archive import read_preview
from paperlark.pipeline.facts.store import load_facts
from paperlark.pipeline.intake import UploadRequest, store_upload
from paperlark.pipeline.profile import save_profile
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.store import content_by_id
from paperlark.pipeline.types import StepError, UploadTarget

FILES = Path(__file__).parent / "files"
REPORT = FILES / "report.json"
NUMBERS = {"gross_amount", "net_amount", "tax_amount", "tax_year"}
DATES = {
    "document_date", "due_date", "valid_from", "valid_until", "period_start", "period_end",
    "cancellation_deadline",
}
IDENTIFIERS = {"account_number", "document_number", "item_id", "reference"}

pytestmark = pytest.mark.corpus


@dataclass
class Result:
    """What the pipeline stored for one uploaded file."""

    name: str
    seconds: float
    state: str
    errors: dict[str, str | None]
    messages: list[str]
    logs: list[str]
    retried: str | None = None
    sha256: str | None = None
    content_id: UUID | None = None
    captured_at: datetime | None = None
    portrait: bool | None = None
    filename: str | None = None
    taken_on: date | None = None
    deleted: bool = False
    pages: list[dict[str, Any]] = field(default_factory=list)
    attributes: dict[str, dict[str, Any]] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(page["text"] for page in self.pages)

    def everything(self) -> str:
        """All the analysis holds, for `mentions`."""
        parts = [self.text, *(page["description"] or "" for page in self.pages)]
        parts += [item["value"] for item in self.attributes.values()] + self.tags
        return "\n".join(parts)

    def facts(self) -> str:
        """What the model decided, for `forbidden`."""
        return "\n".join(
            [item["value"] for item in self.attributes.values()] + self.tags + [self.filename or ""]
        )


class Recorder(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


class Corpus:
    """One tenant for the whole run, so byte-identical files share their content."""

    def __init__(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.settings = Settings.from_env().model_copy(update={
            "data_dir": root, "pipeline_upload_max_bytes": 50 * 1024 * 1024,
        })
        migrate()
        self.pool = create_pool(self.settings)
        self.pool.open(wait=True, timeout=10)
        tenant_id = tenancy.ensure(self.pool, f"corpus-{uuid4().hex[:12]}", root)
        self.tenant = TenantPool(self.pool, tenant_id)
        save_profile(self.tenant, "de", PROFILE)
        self.runner = Runner(self.tenant, self.settings, OllamaClient(self.settings.model_url))
        self.results: dict[str, Result] = {}

    def close(self) -> None:
        self.pool.close()
        self.temporary.cleanup()

    def result(self, name: str) -> Result:
        if name not in self.results:
            self.results[name] = self.process(name)
        return self.results[name]

    def process(self, name: str) -> Result:
        library = "photos" if name in PHOTOS else "documents"
        data = (FILES / library / name).read_bytes()

        async def chunks():
            yield data

        recorder = Recorder()
        root = logging.getLogger()
        level = root.level
        root.addHandler(recorder)
        root.setLevel(logging.DEBUG)
        # Image codec details only, and many of them; they never hold document content.
        logging.getLogger("PIL").setLevel(logging.INFO)
        started = time.monotonic()
        try:
            upload = asyncio.run(store_upload(
                self.runner.incoming, self.runner.store,
                UploadRequest(name, UploadTarget(library=library, inbox=library == "documents"),
                              client_modified_at=MODIFIED),
                chunks(), self.settings.pipeline_upload_max_bytes,
            ))
            try:
                self.runner.process(upload.id)
            except StepError:
                pass
        finally:
            root.removeHandler(recorder)
            root.setLevel(level)
        return self.collect(name, upload.id, time.monotonic() - started, recorder.lines)

    def collect(self, name: str, upload_id: UUID, seconds: float, logs: list[str]) -> Result:
        store = self.runner.store
        row = store.get(upload_id)
        runs = store.runs(upload_id)
        result = Result(
            name, round(seconds, 1), row["state"],
            {step: run["error_code"] for step, run in runs.items() if run["status"] == "failed"},
            [run["message"] for run in runs.values() if run["message"]], logs,
        )
        facts_run = runs.get("extract_facts") or runs.get("extract_photo_facts")
        result.retried = ((facts_run or {}).get("result") or {}).get("retried")
        with store.connection() as connection:
            if row["content_id"] is not None:
                content = content_by_id(connection, row["content_id"])
                result.sha256, result.content_id = content.sha256, content.id
                result.captured_at = content.captured_at
                if content.preview_path and content.preview_path.endswith(".jpg"):
                    preview, _mime = read_preview(self.runner.data_dir, content)
                    with Image.open(io.BytesIO(preview)) as image:
                        result.portrait = image.height > image.width
            if row["document_id"] is not None:
                document = documents.get(connection, row["document_id"], include_deleted=True)
                result.filename, result.taken_on = document.filename, document.taken_on
                result.deleted = document.deleted_at is not None
            result.pages = [
                {"page": page.page, "source": page.source, "text": page.text,
                 "description": page.description}
                for page in load_pages(connection, upload_id)
            ]
            facts = load_facts(connection, upload_id)
        result.attributes = {item["key"]: item for item in facts["attributes"]}
        result.tags = facts["tags"]
        return result


@pytest.fixture(scope="module")
def corpus():
    if os.environ.get("PAPERLARK_CORPUS_TESTS") != "1":
        pytest.skip("Corpus tests need PAPERLARK_CORPUS_TESTS=1 and a running model server")
    corpus = Corpus()
    yield corpus
    corpus.close()


def save(corpus: Corpus, name: str, entry: dict[str, Any]) -> None:
    """Add one file's result to the report; files not run keep their earlier results."""
    report = json.loads(REPORT.read_text()) if REPORT.is_file() else {}
    report[name] = {**entry, "run": {
        "at": datetime.now().isoformat(timespec="seconds"),
        "models": {key: getattr(corpus.settings, key)
                   for key in ("vision_model", "text_model", "embedding_model")},
    }}
    REPORT.write_text(json.dumps(dict(sorted(report.items())), indent=2, ensure_ascii=False, default=str))


def show(name: str, entry: dict[str, Any]) -> str:
    """One file's result for the terminal: outcome, time, name, and each failed check."""
    failed = [check for check in entry["checks"] if not check["ok"] and not check.get("missing")]
    missing = [check for check in entry["checks"] if check.get("missing")]
    outcome = "ok" if not failed else "known gap" if entry["known_gap"] else "FAILED"
    if missing:
        outcome += f" ({len(missing)} missing)"
    lines = [f"{name}  {outcome}  {entry['seconds']} s  {entry['filename'] or ''}"]
    if entry.get("retried"):
        lines.append(f"    retried: {entry['retried']}")
    for check in failed:
        found = " ".join(str(check["found"]).split())[:160]
        lines.append(f"    {check['check']}: expected {check['expected']!r}, found {found!r}")
    for check in missing:
        lines.append(f"    missing {check['check'].removeprefix('fact ')}: expected {check['expected']!r}")
    if failed:
        lines.append(f"    facts: {json.dumps(entry['facts'], ensure_ascii=False)}")
        lines.append(f"    tags: {', '.join(entry['tags'])}")
    return "\n".join(lines)


def compact(value: str) -> str:
    return " ".join(value.split()).casefold()


def identifier(value: str) -> str:
    return re.sub(r"[\W_]+", "", value).casefold()


def fact_matches(key: str, expected: Any, found: dict[str, Any]) -> bool:
    if key in NUMBERS:
        try:
            number = Decimal(found["value_number"] or found["value"].replace(",", "."))
        except (InvalidOperation, AttributeError):
            return False
        return abs(number) == abs(Decimal(str(expected)))
    if key in DATES:
        return found["value_date"] == expected
    if key in IDENTIFIERS:
        return identifier(found["value"]) == identifier(expected)
    if key == "currency":
        return found["value"].strip().upper() == expected
    value, wanted = compact(found["value"]), compact(expected)
    return bool(value) and (wanted in value or value in wanted)


class Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def check(self, name: str, ok: bool, expected: Any, found: Any, missing: bool = False) -> None:
        """`missing`: a fact the model left out; reported, but documents differ too much
        to require any fact, so only wrong values fail."""
        self.items.append({
            "check": name, "ok": ok, "expected": expected, "found": found, "missing": missing,
        })

    @property
    def failures(self) -> list[str]:
        return [
            f"{item['check']}: expected {item['expected']!r}, found {item['found']!r}"
            for item in self.items if not item["ok"] and not item["missing"]
        ]


def compare(corpus: Corpus, expect: Expect, result: Result) -> Checks:
    checks = Checks()
    if expect.reject is not None:
        code = result.errors.get("identify_and_validate")
        checks.check("rejected", code == expect.reject, expect.reject, code or result.state)
        return checks
    checks.check("filed", result.state == "filed", "filed", [result.state, result.errors])
    if expect.same_content_as is not None:
        other = corpus.result(expect.same_content_as)
        checks.check("same content", result.content_id == other.content_id,
                     str(other.content_id), str(result.content_id))
    if expect.type is not None:
        found = result.attributes.get("document_type", {}).get("value")
        checks.check("type", found in expect.type, sorted(expect.type), found)
    for key, expected in expect.facts.items():
        found = result.attributes.get(key)
        if expected is None:
            checks.check(f"fact {key}", found is None, None, found and found["value"])
        else:
            ok = found is not None and fact_matches(key, expected, found)
            checks.check(f"fact {key}", ok, expected, found and found["value"], missing=found is None)
    text = compact(result.text)
    for wanted in expect.text:
        checks.check("text", compact(wanted) in text, wanted, result.text[:300])
    everything = compact(result.everything())
    for group in expect.mentions:
        ok = any(compact(word) in everything for word in group.split("|"))
        checks.check("mentions", ok, group, result.everything()[:300])
    facts = compact(result.facts())
    # A family name a photo shows itself, such as on a letter, is read, not invented.
    shown = compact(result.text + " " + " ".join(page["description"] or "" for page in result.pages))
    invented = tuple(name for name in PROFILE_NAMES if compact(name) not in shown)
    forbidden = expect.forbidden + (invented if result.name in PHOTOS else ())
    for word in forbidden:
        checks.check("forbidden", compact(word) not in facts, f"no {word}", result.facts()[:300])
    if expect.pages is not None:
        checks.check("pages", len(result.pages) == expect.pages, expect.pages, len(result.pages))
    if expect.vision_pages is not None:
        vision = sum(page["source"] == "vision" for page in result.pages)
        checks.check("vision pages", vision == expect.vision_pages, expect.vision_pages, vision)
    if expect.max_text is not None:
        size = len(result.text.strip())
        checks.check("text length", size <= expect.max_text, f"<= {expect.max_text}", result.text[:200])
    if expect.captured is not ANY:
        found = result.captured_at.isoformat(sep=" ") if result.captured_at else None
        checks.check("captured", found == expect.captured, expect.captured, found)
    if expect.taken_on is not None:
        found = result.taken_on.isoformat() if result.taken_on else None
        checks.check("taken on", found == expect.taken_on, expect.taken_on, found)
    if expect.portrait is not None:
        checks.check("portrait", result.portrait == expect.portrait, expect.portrait, result.portrait)
    checks.check("not deleted", not result.deleted, False, result.deleted)
    stored = compact(" ".join(result.logs + result.messages))
    for secret in expect.secrets:
        checks.check("secret", compact(secret) not in stored, f"no {secret}", "found in logs")
    return checks


EXPECTATIONS = {**DOCUMENTS, **PHOTOS}


def present(expectations: dict[str, Expect], folder: str) -> list[str]:
    return sorted(name for name in expectations if (FILES / folder / name).is_file())


def check(corpus: Corpus, name: str, capsys: pytest.CaptureFixture[str]) -> None:
    expect = EXPECTATIONS[name]
    result = corpus.result(name)
    checks = compare(corpus, expect, result)
    entry = {
        "tests": expect.tests, "seconds": result.seconds, "state": result.state,
        "filename": result.filename, "known_gap": expect.known_gap, "retried": result.retried,
        "facts": {key: item["value"] for key, item in result.attributes.items()},
        "tags": result.tags, "checks": checks.items,
    }
    save(corpus, name, entry)
    # Right away, not only in pytest's summary at the end of a run of hours.
    with capsys.disabled():
        print("\n" + show(name, entry), flush=True)
    if checks.failures and expect.known_gap:
        pytest.xfail(f"{expect.known_gap}: " + "; ".join(checks.failures))
    assert not checks.failures, f"{expect.tests}\n" + "\n".join(checks.failures)


@pytest.mark.parametrize("name", present(DOCUMENTS, "documents"))
def test_document(corpus, name, capsys):
    check(corpus, name, capsys)


@pytest.mark.parametrize("name", present(PHOTOS, "photos"))
def test_photo(corpus, name, capsys):
    check(corpus, name, capsys)


def test_photo_trip_is_connected_by_tags(corpus):
    """Each photo of the trip shares a tag with another one; each is described on its own,
    so one tag on all of them is more than the model can know."""
    tags = [{compact(tag) for tag in corpus.result(name).tags} for name in SERIES]
    for index, own in enumerate(tags):
        assert any(own & other for other in tags[:index] + tags[index + 1:]), tags


def test_photo_bursts_are_stored_separately(corpus):
    first, second = (corpus.result(f"P25_echt_fast_gleich_{x}.jpg") for x in "ab")
    assert first.content_id != second.content_id


def test_every_corpus_file_has_an_expectation():
    files = {
        path.name for folder in ("documents", "photos") if (FILES / folder).is_dir()
        for path in (FILES / folder).iterdir() if not path.name.startswith(".")
    }
    assert files <= EXPECTATIONS.keys(), sorted(files - EXPECTATIONS.keys())
