"""Trace ID propagation: reads/validates ``X-Trace-Id`` and echoes it on every response."""

import re
import uuid
from contextvars import ContextVar

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TRACE_HEADER = "X-Trace-Id"
_TRACE_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")

_trace_id: ContextVar[str | None] = ContextVar("trace_id", default=None)


def get_trace_id() -> str | None:
    return _trace_id.get()


def new_trace_id() -> str:
    return uuid.uuid4().hex


def trace_id_from_scope(scope: Scope) -> str:
    state = scope.get("state") or {}
    value = state.get("trace_id")
    return value if isinstance(value, str) else new_trace_id()


class TraceIdMiddleware:
    """Pure ASGI middleware. The trace id is stored in ``scope["state"]`` so that error
    handlers running outside this middleware (500 handler) can still read it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = None
        for name, value in scope.get("headers", []):
            if name == b"x-trace-id":
                incoming = value.decode("latin-1")
                break
        trace_id = incoming if incoming and _TRACE_RE.fullmatch(incoming) else new_trace_id()
        scope.setdefault("state", {})["trace_id"] = trace_id

        async def send_with_trace(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers[TRACE_HEADER] = trace_id
            await send(message)

        token = _trace_id.set(trace_id)
        try:
            await self.app(scope, receive, send_with_trace)
        finally:
            _trace_id.reset(token)
