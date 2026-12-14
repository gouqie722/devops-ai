from fastapi import APIRouter

from app.api.v1 import auth, delivery, health, projects, settings_gitlab, users

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(settings_gitlab.router)
api_router.include_router(projects.router)
api_router.include_router(delivery.router)
