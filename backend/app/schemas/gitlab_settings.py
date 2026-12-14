from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, field_validator


class GitLabTestResult(StrEnum):
    SUCCESS = "SUCCESS"
    INVALID_TOKEN = "INVALID_TOKEN"  # noqa: S105 - result code, not a secret
    INSUFFICIENT_PERMISSION = "INSUFFICIENT_PERMISSION"
    NETWORK_ERROR = "NETWORK_ERROR"
    TIMEOUT = "TIMEOUT"
    TLS_ERROR = "TLS_ERROR"
    UNEXPECTED_RESPONSE = "UNEXPECTED_RESPONSE"


def _normalize_token(value: str) -> str:
    token = value.strip()
    if not 8 <= len(token) <= 512:
        raise ValueError("Token 长度必须为 8-512 个字符")
    if any(ch.isspace() for ch in token):
        raise ValueError("Token 不能包含空白字符")
    return token


class GitLabSettingsOut(BaseModel):
    base_url: str
    configured: bool
    token_hint: str | None
    last_test_at: datetime | None
    last_test_result: GitLabTestResult | None
    updated_by: str | None
    updated_at: datetime | None


class GitLabTokenIn(BaseModel):
    token: str

    @field_validator("token")
    @classmethod
    def _check_token(cls, v: str) -> str:
        return _normalize_token(v)


class GitLabTestIn(BaseModel):
    token: str | None = None

    @field_validator("token")
    @classmethod
    def _check_token(cls, v: str | None) -> str | None:
        return None if v is None else _normalize_token(v)


class GitLabTestOut(BaseModel):
    success: bool
    result: GitLabTestResult
    message: str
    gitlab_username: str | None
    tested_at: datetime
