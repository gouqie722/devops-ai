"""Application settings loaded from environment variables and optional .env files."""

import base64
import binascii
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["development", "test", "production"]

_PLACEHOLDER = "CHANGE_ME"


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid. Never contains secret values."""


def _decode_key(raw: str) -> bytes:
    value = raw.strip()
    padded = value + "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise ValueError("必须是 URL-safe Base64 编码的 32 字节密钥") from exc


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: AppEnv = "production"
    database_url: SecretStr
    redis_url: SecretStr
    app_secret_key: SecretStr
    credential_encryption_key: SecretStr
    gitlab_base_url: str
    public_base_url: str

    artifact_root: str = "/data/artifacts"
    log_root: str = "/data/logs"
    build_concurrency: int = Field(default=2, ge=1)
    deploy_concurrency: int = Field(default=1, ge=1)
    build_docker_network: str = Field(default="bridge", pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    control_concurrency: int = Field(default=1, ge=1)
    default_build_timeout_seconds: int = Field(default=1800, ge=1)
    agent_max_model_rounds: int = Field(default=8, ge=1)
    agent_max_tool_calls: int = Field(default=16, ge=1)
    session_ttl_seconds: int = Field(default=28800, ge=60, le=7 * 24 * 3600)

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, v: SecretStr) -> SecretStr:
        if not v.get_secret_value().startswith("mysql+asyncmy://"):
            raise ValueError("必须以 mysql+asyncmy:// 开头")
        return v

    @field_validator("redis_url")
    @classmethod
    def _check_redis_url(cls, v: SecretStr) -> SecretStr:
        if not v.get_secret_value().startswith(("redis://", "rediss://")):
            raise ValueError("必须以 redis:// 或 rediss:// 开头")
        return v

    @field_validator("app_secret_key")
    @classmethod
    def _check_secret_key(cls, v: SecretStr) -> SecretStr:
        raw = v.get_secret_value()
        if _PLACEHOLDER in raw:
            raise ValueError("不能使用占位符，请生成随机密钥")
        if len(raw) < 32:
            raise ValueError("长度至少 32 个字符")
        return v

    @field_validator("credential_encryption_key")
    @classmethod
    def _check_encryption_key(cls, v: SecretStr) -> SecretStr:
        raw = v.get_secret_value()
        if _PLACEHOLDER in raw:
            raise ValueError("不能使用占位符，请生成随机密钥")
        if len(_decode_key(raw)) != 32:
            raise ValueError("必须是 URL-safe Base64 编码的 32 字节密钥")
        return v

    @field_validator("public_base_url")
    @classmethod
    def _check_public_url(cls, v: str) -> str:
        parts = urlsplit(v.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("必须是 http(s) 绝对地址")
        return v.strip().rstrip("/")

    @model_validator(mode="after")
    def _check_gitlab_url(self) -> Settings:
        raw = self.gitlab_base_url.strip().rstrip("/")
        try:
            parts = urlsplit(raw)
            _ = parts.port
        except ValueError as exc:
            raise ValueError("GITLAB_BASE_URL 格式非法") from exc
        allowed = ("https", "http") if self.app_env in ("development", "test") else ("https",)
        if parts.scheme not in allowed:
            raise ValueError("GITLAB_BASE_URL 必须使用 https（仅 development/test 环境允许 http）")
        if not parts.hostname:
            raise ValueError("GITLAB_BASE_URL 缺少主机名")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("GITLAB_BASE_URL 不能包含用户信息、查询参数或片段")
        self.gitlab_base_url = raw
        return self

    @property
    def encryption_key_bytes(self) -> bytes:
        return _decode_key(self.credential_encryption_key.get_secret_value())

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


def format_validation_error(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors(include_url=False, include_input=False, include_context=False):
        field = ".".join(str(p) for p in err["loc"]).upper() or "SETTINGS"
        lines.append(f"  {field}: {err['msg']}")
    return "配置缺失或非法：\n" + "\n".join(lines)


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        raise ConfigError(format_validation_error(exc)) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
