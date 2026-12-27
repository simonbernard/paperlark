"""Documents, step 5: type, date, attributes, tags, and a file name, by a text model."""

from __future__ import annotations

from paperlark.pipeline.facts.answer import DocumentFactsAnswer, validate_document_answer
from paperlark.pipeline.facts.prompt import DOCUMENT_PROMPT_VERSION, render_document_prompt
from paperlark.pipeline.steps.facts import FactsStep


class ExtractFacts(FactsStep):
    name = "extract_facts"
    library = "documents"
    prompt_version = DOCUMENT_PROMPT_VERSION
    answer = DocumentFactsAnswer
    render = staticmethod(render_document_prompt)
    validate = staticmethod(validate_document_answer)
