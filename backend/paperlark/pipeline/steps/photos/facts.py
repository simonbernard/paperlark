"""Photos, step 5: attributes and tags from the description, by a text model."""

from __future__ import annotations

from paperlark.pipeline.facts.answer import PhotoFactsAnswer, validate_photo_answer
from paperlark.pipeline.facts.prompt import PHOTO_PROMPT_VERSION, render_photo_prompt
from paperlark.pipeline.steps.facts import FactsStep


class ExtractPhotoFacts(FactsStep):
    name = "extract_photo_facts"
    library = "photos"
    prompt_version = PHOTO_PROMPT_VERSION
    answer = PhotoFactsAnswer
    render = staticmethod(render_photo_prompt)
    validate = staticmethod(validate_photo_answer)
