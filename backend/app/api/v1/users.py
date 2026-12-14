import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import AdminUser, DbSession
from app.schemas.common import Page, PageParams
from app.schemas.user import UserCreate, UserOut, UserUpdate
from app.services import user as user_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=Page[UserOut])
async def list_users(
    session: DbSession, _admin: AdminUser, params: Annotated[PageParams, Query()]
) -> Page[UserOut]:
    users, total = await user_service.list_users(session, params)
    return Page[UserOut](
        items=[UserOut.model_validate(u) for u in users],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, session: DbSession, admin: AdminUser) -> UserOut:
    user = await user_service.create_user(session, body, actor=admin)
    return UserOut.model_validate(user)


@router.put("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, session: DbSession, admin: AdminUser
) -> UserOut:
    user = await user_service.update_user(session, user_id, body, actor=admin)
    return UserOut.model_validate(user)
