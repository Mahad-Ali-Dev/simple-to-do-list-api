"""Turn every failure into one JSON shape: code, message, field.

Messages are written here, per field. They never repeat what the caller sent
and never show stack traces, file paths or SQL. The real cause of an
unexpected crash is logged on the server only.
"""

import logging
import re
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.errors import NotFoundError, RuleError

logger = logging.getLogger("app.api.errors")

FIELD_MESSAGES: dict[str, str] = {
    "title": "title must be 1 to 200 characters long",
    "due_date": "due_date must be a valid date written as YYYY-MM-DD",
    "due_before": "due_before must be a valid date written as YYYY-MM-DD",
    "done": "done must be true or false",
    "page": "page must be a whole number of 1 or more",
    "page_size": "page_size must be a whole number from 1 to 100",
    "sort": "sort must be one of the allowed sort fields",
    "id": "id must be a whole number",
}

GENERAL_MESSAGE = "request is not valid"
INVALID_JSON_MESSAGE = "request body must be valid JSON"
EXTRA_FIELD_MESSAGE = "request contains a field that is not allowed"
NOT_FOUND_MESSAGE = "the requested resource was not found"
METHOD_NOT_ALLOWED_MESSAGE = "this method is not allowed for this route"
HTTP_ERROR_MESSAGE = "the request could not be processed"
INTERNAL_MESSAGE = "something went wrong on the server"

SAFE_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


def error_body(code: str, message: str, field: str | None) -> dict[str, str | None]:
    """The one error shape every answer uses."""
    return {"code": code, "message": message, "field": field}


def error_response(
    status_code: int,
    code: str,
    message: str,
    field: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build a JSON response in the standard error shape."""
    return JSONResponse(
        status_code=status_code,
        content=error_body(code, message, field),
        headers=headers,
    )


def extract_field(loc: tuple[Any, ...] | list[Any]) -> str | None:
    """The field name is the last text part of the error location."""
    for part in reversed(loc):
        if isinstance(part, str):
            return part
    return None


def describe_validation_error(error: dict[str, Any]) -> tuple[str, str | None]:
    """Return (message, field) for one Pydantic error, without echoing input."""
    error_type = error.get("type")
    if error_type == "json_invalid":
        return INVALID_JSON_MESSAGE, "body"
    if error_type == "extra_forbidden":
        return EXTRA_FIELD_MESSAGE, None
    field = extract_field(error.get("loc", ()))
    if field is None or not SAFE_FIELD.fullmatch(field):
        return GENERAL_MESSAGE, None
    return FIELD_MESSAGES.get(field, f"{field} is not valid"), field


async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    message, field = describe_validation_error(errors[0]) if errors else (GENERAL_MESSAGE, None)
    return error_response(422, "validation_error", message, field)


async def handle_rule_error(request: Request, exc: RuleError) -> JSONResponse:
    return error_response(422, "validation_error", exc.message, exc.field)


async def handle_not_found_error(request: Request, exc: NotFoundError) -> JSONResponse:
    return error_response(404, "not_found", exc.message, exc.field)


async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    headers = dict(exc.headers) if exc.headers else None
    if exc.status_code == 404:
        return error_response(404, "not_found", NOT_FOUND_MESSAGE, headers=headers)
    if exc.status_code == 405:
        return error_response(
            405, "method_not_allowed", METHOD_NOT_ALLOWED_MESSAGE, headers=headers
        )
    return error_response(exc.status_code, "http_error", HTTP_ERROR_MESSAGE, headers=headers)


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "unhandled error on %s %s", request.method, request.url.path, exc_info=exc
    )
    return error_response(500, "internal_error", INTERNAL_MESSAGE)


def register_error_handlers(app: FastAPI) -> None:
    """Attach every handler so all failures use the standard shape."""
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(RuleError, handle_rule_error)
    app.add_exception_handler(NotFoundError, handle_not_found_error)
    app.add_exception_handler(StarletteHTTPException, handle_http_error)
    app.add_exception_handler(Exception, handle_unexpected_error)
