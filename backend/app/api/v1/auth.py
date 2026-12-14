from fastapi import APIRouter, Request, Response, status

from app.api.deps import CurrentUser, DbSession, SettingsDep, check_csrf, read_session_claims
from app.core.security import CSRF_COOKIE, SESSION_COOKIE, issue_session_token, new_csrf_token
from app.schemas.auth import LoginRequest, LoginResponse
from app.schemas.user import UserOut
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
async def login(
    body: LoginRequest, response: Response, session: DbSession, settings: SettingsDep
) -> LoginResponse:
    user = await auth_service.authenticate(session, body.username, body.password)
    csrf = new_csrf_token()
    token = issue_session_token(
        user_id=user.id,
        csrf=csrf,
        secret=settings.app_secret_key.get_secret_value(),
        ttl_seconds=settings.session_ttl_seconds,
    )
    secure = settings.is_production
    ttl = settings.session_ttl_seconds
    response.set_cookie(
        SESSION_COOKIE, token, max_age=ttl, httponly=True, path="/", samesite="lax", secure=secure
    )
    response.set_cookie(
        CSRF_COOKIE, csrf, max_age=ttl, httponly=False, path="/", samesite="lax", secure=secure
    )
    return LoginResponse(user=UserOut.model_validate(user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, settings: SettingsDep) -> Response:
    claims = read_session_claims(request, settings)
    if claims is not None:
        # A valid session can only be ended by a request that passes the CSRF check.
        check_csrf(request, claims)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    secure = settings.is_production
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="lax", secure=secure, httponly=True)
    response.delete_cookie(CSRF_COOKIE, path="/", samesite="lax", secure=secure)
    return response


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)
