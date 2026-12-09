from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app import __version__
from app.main import create_app
from tests.conftest import UNREACHABLE_DB_URL, UNREACHABLE_REDIS_URL, make_settings


async def _client_for(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as c:
        yield c
    await app.state.redis.aclose()
    await app.state.engine.dispose()


@pytest.fixture
async def dead_deps_client() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        make_settings(database_url=UNREACHABLE_DB_URL, redis_url=UNREACHABLE_REDIS_URL)
    )
    async for c in _client_for(app):
        yield c


@pytest.fixture
async def dead_redis_client(migrated_db: str) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(make_settings(redis_url=UNREACHABLE_REDIS_URL))
    async for c in _client_for(app):
        yield c


async def test_live_does_not_check_dependencies(dead_deps_client: httpx.AsyncClient) -> None:
    response = await dead_deps_client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-trace-id"]


async def test_health_ok_with_real_services(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "status": "ok",
        "components": {"database": "ok", "redis": "ok"},
        "version": __version__,
    }


async def test_health_degraded_when_redis_down(dead_redis_client: httpx.AsyncClient) -> None:
    response = await dead_redis_client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["components"] == {"database": "ok", "redis": "error"}


async def test_health_degraded_when_all_down(dead_deps_client: httpx.AsyncClient) -> None:
    response = await dead_deps_client.get("/api/v1/health")
    assert response.status_code == 503
    body: dict[str, Any] = response.json()
    assert body["components"] == {"database": "error", "redis": "error"}
    assert "127.0.0.1" not in response.text
