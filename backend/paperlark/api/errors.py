"""Error responses: `{"detail": message, "code": code, "params": {...}}`.

`code` is stable and names what went wrong; the frontend shows its own text for
it. `detail` stays the English message (a list for request validation errors).
"""

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from paperlark.core.errors import code_of, params_of

# For errors raised without a code, such as the framework's 404 and 405.
STATUS_CODES = {
    400: "bad_request",
    401: "authentication_required",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "upload_too_large",
    422: "invalid_request",
    503: "service_unavailable",
}


class ApiError(HTTPException):
    def __init__(
        self, status_code: int, code: str, message: str,
        headers: dict[str, str] | None = None, **params: Any,
    ) -> None:
        super().__init__(status_code=status_code, detail=message, headers=headers)
        self.code = code
        self.params = params


def from_exception(status_code: int, exc: BaseException, fallback: str) -> ApiError:
    """The exception's own code and message, or `fallback` for one without a code."""
    return ApiError(status_code, code_of(exc, fallback), str(exc), **params_of(exc))


async def http_error(_request: Request, exc: Exception) -> Response:
    assert isinstance(exc, StarletteHTTPException)
    headers = getattr(exc, "headers", None)
    if exc.status_code in (204, 304) or exc.status_code < 200:
        return Response(status_code=exc.status_code, headers=headers)
    return JSONResponse(
        {
            "detail": exc.detail,
            "code": getattr(exc, "code", None) or STATUS_CODES.get(exc.status_code, "error"),
            "params": getattr(exc, "params", {}),
        },
        status_code=exc.status_code, headers=headers,
    )


async def validation_error(_request: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    errors = jsonable_encoder(exc.errors())
    # Field names without the location ("body", "query"), e.g. "password".
    fields = sorted({
        ".".join(str(part) for part in error["loc"][1:])
        for error in errors if len(error.get("loc", ())) > 1
    })
    return JSONResponse(
        {"detail": errors, "code": "invalid_request", "params": {"fields": fields}},
        status_code=422,
    )


def install(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
