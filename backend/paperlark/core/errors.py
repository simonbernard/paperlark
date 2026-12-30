"""Errors a user gets to see.

The API sends `code` and `params`, which the frontend turns into text in the
library's language; the English message is a fallback and for logs.
"""

from typing import Any


class UserError(Exception):
    code = "invalid_request"

    def __init__(self, message: str, code: str | None = None, **params: Any) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.params = params


class InvalidInput(UserError, ValueError):
    """Input the user can correct; still a ValueError for callers that catch those."""


def code_of(exc: BaseException, fallback: str) -> str:
    return exc.code if isinstance(exc, UserError) else fallback


def params_of(exc: BaseException) -> dict[str, Any]:
    return exc.params if isinstance(exc, UserError) else {}
