"""The pipeline: its steps in order. Add a step by writing a Step subclass and listing it here."""

from __future__ import annotations

from paperlark.pipeline.step import Step
from paperlark.pipeline.steps.archive import HashAndStoreOriginal
from paperlark.pipeline.steps.content import ExtractContent
from paperlark.pipeline.steps.embeddings import CreateEmbeddings
from paperlark.pipeline.steps.facts import ExtractFacts
from paperlark.pipeline.steps.match import MatchFolders
from paperlark.pipeline.steps.receive import ReceiveSource
from paperlark.pipeline.steps.register import RegisterDocument
from paperlark.pipeline.steps.technical import ExtractTechnicalData
from paperlark.pipeline.steps.validate import IdentifyAndValidate

STEPS: tuple[Step, ...] = (
    ReceiveSource(),
    IdentifyAndValidate(),
    HashAndStoreOriginal(),
    ExtractTechnicalData(),
    ExtractContent(),
    ExtractFacts(),
    RegisterDocument(),
    MatchFolders(),
    CreateEmbeddings(),
)
# A rejection here fails the upload; completing this step files it.
GATE = IdentifyAndValidate.name
FILING = MatchFolders.name
