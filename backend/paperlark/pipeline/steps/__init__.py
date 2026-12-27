"""The two pipelines, one per library, built from steps.

Both start with the same intake: validate, archive, and read technical data
of the bytes. From then on each library analyzes, registers, and (documents
only) files in its own way. A document moved to the other library runs that
library's pipeline from its analysis on. Add a step by writing a Step
subclass and listing it here.
"""

from __future__ import annotations

from dataclasses import dataclass

from paperlark.pipeline.step import Step
from paperlark.pipeline.steps.archive import HashAndStoreOriginal
from paperlark.pipeline.steps.documents.content import ExtractContent
from paperlark.pipeline.steps.documents.facts import ExtractFacts
from paperlark.pipeline.steps.documents.match import MatchFolders
from paperlark.pipeline.steps.documents.register import RegisterDocument
from paperlark.pipeline.steps.embeddings import CreateEmbeddings
from paperlark.pipeline.steps.photos.describe import DescribePhoto
from paperlark.pipeline.steps.photos.facts import ExtractPhotoFacts
from paperlark.pipeline.steps.photos.register import RegisterPhoto
from paperlark.pipeline.steps.technical import ExtractTechnicalData
from paperlark.pipeline.steps.validate import IdentifyAndValidate
from paperlark.pipeline.types import Library, Origin


@dataclass(frozen=True)
class Pipeline:
    intake: tuple[Step, ...]
    analysis: tuple[Step, ...]
    # Completing this step files the run; a later step may still fail.
    filing: str

    def steps(self, origin: Origin) -> tuple[Step, ...]:
        """A received file runs everything; a moved document is already stored."""
        return self.intake + self.analysis if origin == "upload" else self.analysis


INTAKE: tuple[Step, ...] = (IdentifyAndValidate(), HashAndStoreOriginal(), ExtractTechnicalData())
PIPELINES: dict[Library, Pipeline] = {
    "documents": Pipeline(
        INTAKE,
        (ExtractContent(), ExtractFacts(), RegisterDocument(), MatchFolders(), CreateEmbeddings()),
        MatchFolders.name,
    ),
    "photos": Pipeline(
        INTAKE, (DescribePhoto(), ExtractPhotoFacts(), RegisterPhoto(), CreateEmbeddings()),
        RegisterPhoto.name,
    ),
}
