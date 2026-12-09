from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI

from app.main import create_app
from tests.conftest import UNREACHABLE_DB_URL, UNREACHABLE_REDIS_URL, make_settings


@pytest.fixture
async def app_with_failing_route() -> AsyncIterator[FastAPI]:
    app = create_app(
        make_settings(database_url=UNREACHABLE_DB_URL, redis_url=UNREACHABLE_REDIS_URL)
    )

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("internal detail postgresql://user:pw@db")

    yield app
    await app.state.redis.aclose()
    await app.state.engine.dispose()


async def test_trace_id_is_echoed_or_generated(app_with_failing_route: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app_with_failing_route)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/v1/health/live", headers={"X-Trace-Id": "abc-123"})
        assert response.headers["x-trace-id"] == "abc-123"

        response = await client.get("/api/v1/health/live", headers={"X-Trace-Id": "bad id!"})
        generated = response.headers["x-trace-id"]
        assert generated != "bad id!"
        assert len(generated) == 32

        response = await client.get("/api/v1/nope", headers={"X-Trace-Id": "t-404"})
        assert response.status_code == 404
        assert response.json() == {
            "code": "NOT_FOUND",
            "message": "资源不存在",
            "trace_id": "t-404",
        }


async def test_unhandled_error_is_generic(app_with_failing_route: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app_with_failing_route, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/boom", headers={"X-Trace-Id": "t-500"})
    assert response.status_code == 500
    assert response.json() == {
        "code": "INTERNAL_ERROR",
        "message": "服务器内部错误",
        "trace_id": "t-500",
    }
    assert response.headers["x-trace-id"] == "t-500"
    assert "postgresql" not in response.text
