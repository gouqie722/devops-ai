"""ASGI application entry point: ``uvicorn app.main:app``."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.core.encryption import CredentialCipher
from app.core.errors import register_error_handlers
from app.core.redis import create_redis
from app.core.trace import TraceIdMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = create_engine(settings)
    redis = create_redis(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await redis.aclose()
            await engine.dispose()

    docs = not settings.is_production
    app = FastAPI(
        title="DevOps AI",
        version=__version__,
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json" if docs else None,
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
    )
    # Connections are opened lazily; creating clients here keeps the app usable without
    # running the lifespan (e.g. in-process ASGI tests).
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = create_sessionmaker(engine)
    app.state.redis = redis
    app.state.cipher = CredentialCipher(settings.encryption_key_bytes)

    register_error_handlers(app)
    app.add_middleware(TraceIdMiddleware)
    app.include_router(api_router)
    return app


app = create_app()
