import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import __version__
from app.api.deps import get_engine, get_redis
from app.schemas.health import ComponentStatus, HealthOut, LiveOut

router = APIRouter(prefix="/health", tags=["health"])
logger = logging.getLogger(__name__)

_CHECK_TIMEOUT_SECONDS = 3.0


async def _check_database(engine: AsyncEngine) -> ComponentStatus:
    try:
        async with asyncio.timeout(_CHECK_TIMEOUT_SECONDS), engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # any failure means unhealthy
        logger.warning("health: database check failed: %s", type(exc).__name__)
        return "error"
    return "ok"


async def _check_redis(redis: Redis) -> ComponentStatus:
    try:
        async with asyncio.timeout(_CHECK_TIMEOUT_SECONDS):
            await redis.ping()
    except Exception as exc:  # any failure means unhealthy
        logger.warning("health: redis check failed: %s", type(exc).__name__)
        return "error"
    return "ok"


@router.get("/live", response_model=LiveOut)
async def live() -> LiveOut:
    return LiveOut(status="ok")


@router.get("", response_model=HealthOut, responses={503: {"model": HealthOut}})
async def health(
    engine: Annotated[AsyncEngine, Depends(get_engine)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> JSONResponse:
    database, redis_status = await asyncio.gather(_check_database(engine), _check_redis(redis))
    ok = database == "ok" and redis_status == "ok"
    body = HealthOut(
        status="ok" if ok else "degraded",
        components={"database": database, "redis": redis_status},
        version=__version__,
    )
    return JSONResponse(body.model_dump(), status_code=200 if ok else 503)
