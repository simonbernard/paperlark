"""Photos, step 6: register the run as a photo in its folder or its date folder."""

from __future__ import annotations

from paperlark.library import placement
from paperlark.pipeline.steps.register import RegisterStep


class RegisterPhoto(RegisterStep):
    name = "register_photo"
    library = "photos"
    decide = staticmethod(placement.decide_photo)
