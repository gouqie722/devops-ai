"""Business error types and the unified ``{"code","message","trace_id"}`` error responses."""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.trace import TRACE_HEADER, trace_id_from_scope

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class AuthRequired(AppError):
    def __init__(self, message: str = "未登录或会话已过期") -> None:
        super().__init__(401, "AUTH_REQUIRED", message)


class InvalidCredentials(AppError):
    def __init__(self) -> None:
        super().__init__(401, "INVALID_CREDENTIALS", "用户名或密码错误")


class Forbidden(AppError):
    def __init__(self, message: str = "没有权限执行该操作") -> None:
        super().__init__(403, "FORBIDDEN", message)


class CsrfFailed(AppError):
    def __init__(self) -> None:
        super().__init__(403, "CSRF_FAILED", "CSRF 校验失败")


class NotFound(AppError):
    def __init__(self, message: str = "资源不存在") -> None:
        super().__init__(404, "NOT_FOUND", message)


class Conflict(AppError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(409, code, message)


_HTTP_CODES = {
    400: "BAD_REQUEST",
    401: "AUTH_REQUIRED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
}


def _error_response(
    request: Request, status_code: int, code: str, message: str, **extra: Any
) -> JSONResponse:
    trace_id = trace_id_from_scope(request.scope)
    body: dict[str, Any] = {"code": code, "message": message, "trace_id": trace_id, **extra}
    return JSONResponse(body, status_code=status_code, headers={TRACE_HEADER: trace_id})


async def _app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101
    return _error_response(request, exc.status_code, exc.code, exc.message)


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # Only loc/msg are returned: the raw input may contain passwords or tokens.
    details = [
        {"loc": list(err.get("loc", ())), "msg": str(err.get("msg", ""))} for err in exc.errors()
    ]
    return _error_response(request, 422, "VALIDATION_ERROR", "请求参数校验失败", details=details)


async def _http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    code = _HTTP_CODES.get(exc.status_code, "HTTP_ERROR")
    message = "资源不存在" if exc.status_code == 404 else "请求无法处理"
    return _error_response(request, exc.status_code, code, message)


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "unhandled error trace_id=%s path=%s",
        trace_id_from_scope(request.scope),
        request.url.path,
        exc_info=exc,
    )
    return _error_response(request, 500, "INTERNAL_ERROR", "服务器内部错误")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)
