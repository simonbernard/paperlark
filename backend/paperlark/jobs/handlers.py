from typing import Any


def handle_job(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    if kind == "system.echo":
        return payload
    raise ValueError(f"Unknown job kind: {kind}")
