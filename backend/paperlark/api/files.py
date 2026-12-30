"""Responses that serve stored files: originals as downloads, previews inline and cacheable."""

from urllib.parse import quote

from fastapi import Request, Response

from paperlark.api.errors import ApiError
from paperlark.api.access import data_dir
from paperlark.pipeline.archive import read_original, read_preview
from paperlark.pipeline.types import ContentRef

# Stored files are user content: never sniffed, never run as a page.
SAFE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
}


def preview_response(request: Request, content: ContentRef | None) -> Response:
    """The bounded JPEG or plain-text preview; written once per content, so cached for good."""
    if content is None or content.preview_path is None:
        raise ApiError(404, "preview_not_found", "Preview is not available")
    etag = f'"{content.sha256}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304)
    try:
        data, mime_type = read_preview(data_dir(request), content)
    except (OSError, ValueError):
        raise ApiError(409, "stored_file_unavailable", "Stored preview is unavailable") from None
    return Response(data, media_type=mime_type, headers={
        **SAFE_HEADERS, "ETag": etag, "Cache-Control": "private, max-age=31536000, immutable",
    })


def download_response(request: Request, content: ContentRef, filename: str) -> Response:
    try:
        data = read_original(data_dir(request), content)
    except (OSError, ValueError):
        raise ApiError(409, "stored_file_unavailable", "Stored original is unavailable") from None
    return Response(data, media_type="application/octet-stream", headers={
        **SAFE_HEADERS,
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
    })
