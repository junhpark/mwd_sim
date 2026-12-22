"""One shape for every error of the API (docs/PHASE4.md, design 3):
``{"detail": {"code": ..., "message": ..., "errors": [...]}}``."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from mwd_sim.report.view import NotFound
from mwd_sim.store import NotInStore, StoreError


class ApiError(Exception):
    """An error with its HTTP status, a code for the UI and a message for the user."""

    def __init__(
        self, status: int, code: str, message: str, errors: list[dict[str, Any]] | None = None
    ) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.errors = status, code, message, errors or []


def field_errors(error: ValidationError) -> list[dict[str, Any]]:
    """Errors of a pydantic model with the field path of pydantic (``a.0.b``)."""
    return [
        {
            "loc": ".".join(str(part) for part in item["loc"]),
            "msg": item["msg"],
            "type": item["type"],
        }
        for item in error.errors()
    ]


def body(code: str, message: str, errors: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"detail": {"code": code, "message": message, "errors": errors or []}}


def install(app: FastAPI) -> None:
    """Handlers that turn every failure into the one error shape."""

    @app.exception_handler(ApiError)
    async def _api(_: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(body(error.code, error.message, error.errors), error.status)

    @app.exception_handler(NotFound)
    @app.exception_handler(NotInStore)
    async def _missing(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse(body("not_found", str(error)), 404)

    @app.exception_handler(StoreError)
    async def _name(_: Request, error: StoreError) -> JSONResponse:
        return JSONResponse(body("bad_name", str(error)), 400)

    @app.exception_handler(RequestValidationError)
    async def _request(_: Request, error: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "loc": ".".join(str(part) for part in item["loc"]),
                "msg": item["msg"],
                "type": item["type"],
            }
            for item in error.errors()
        ]
        return JSONResponse(body("invalid_request", "the request is not valid", errors), 422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, error: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(error.status_code, "error")
        return JSONResponse(body(code, str(error.detail)), error.status_code)
