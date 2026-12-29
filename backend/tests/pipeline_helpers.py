"""Helpers for running single steps without a database: `run` is free of database access."""

from dataclasses import replace
from uuid import uuid4

from paperlark.core.config import Settings
from paperlark.pipeline import formats
from paperlark.pipeline.archive import Original, archive_upload, read_original, read_preview
from paperlark.pipeline.step import StepContext
from paperlark.pipeline.steps.documents.content import ExtractContent
from paperlark.pipeline.steps.photos.describe import DescribePhoto
from paperlark.pipeline.types import ContentRef, Upload

SETTINGS = Settings(database_url="unused")


class Archived:
    """An upload whose original is archived, as steps after step 3 receive it."""

    def __init__(self, data_dir, content, filename, settings=SETTINGS, models=None):
        self.data_dir = data_dir
        self.source = data_dir / str(uuid4())
        self.source.write_bytes(content)
        upload = Upload(uuid4(), self.source, filename, len(content))
        identified = formats.identify(content, filename, len(content) + 1)
        format = formats.get(identified.format)
        assert format is not None and identified.mime_type is not None
        stored = archive_upload(data_dir, upload, format.archive_extension)
        self.content = ContentRef(
            uuid4(), stored.sha256, str(stored.archive_path), stored.size_bytes,
            format.name, identified.mime_type,
        )
        settings = settings.model_copy(update={"data_dir": data_dir})
        self.context = StepContext(upload, settings, models, None, None, data_dir)  # type: ignore[arg-type]

    def run(self, step, language="de"):
        """Runs a step that reads the original; the vision steps also take the tenant's language."""
        original = Original(self.content, read_original(self.data_dir, self.content))
        if isinstance(step, (ExtractContent, DescribePhoto)):
            return step.run(self.context, (original, language))
        return step.run(self.context, original)

    def preview(self, result):
        return read_preview(self.data_dir, replace(self.content, preview_path=result.preview_path))
