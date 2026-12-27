"""Fencing: work stores its result only while its claim (e.g. a job lease) still holds."""

from collections.abc import Callable
from typing import Any

from psycopg import Connection

# Called inside the storing transaction; False means the caller lost its claim.
Fence = Callable[[Connection[dict[str, Any]]], bool]


class StaleRun(RuntimeError):
    """The caller lost its claim on the work; its result must not be stored."""


def check(fence: Fence | None, connection: Connection[dict[str, Any]]) -> None:
    if fence is not None and not fence(connection):
        raise StaleRun("The claim on this work was lost; the result is discarded")
