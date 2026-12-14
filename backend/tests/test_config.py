import base64
from pathlib import Path

import pytest

from app.core.config import ConfigError, load_settings
from tests.conftest import TEST_ENV, make_settings

REQUIRED = list(TEST_ENV)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pytest.MonkeyPatch:
    for name in REQUIRED:
        monkeypatch.delenv(name, raising=False)
    # No .env files are reachable from here.
    work = tmp_path / "a" / "b"
    work.mkdir(parents=True)
    monkeypatch.chdir(work)
    return monkeypatch


def test_valid_settings_normalize_urls() -> None:
    s = make_settings(gitlab_base_url="https://gitlab.example.com/sub/", app_env="production")
    assert s.gitlab_base_url == "https://gitlab.example.com/sub"
    assert len(s.encryption_key_bytes) == 32
    assert s.session_ttl_seconds == 28800
    assert s.is_production


def test_missing_required_settings_are_reported(clean_env: pytest.MonkeyPatch) -> None:
    with pytest.raises(ConfigError) as info:
        load_settings()
    message = str(info.value)
    for name in (
        "DATABASE_URL",
        "REDIS_URL",
        "APP_SECRET_KEY",
        "CREDENTIAL_ENCRYPTION_KEY",
        "GITLAB_BASE_URL",
        "PUBLIC_BASE_URL",
    ):
        assert name in message


def test_invalid_values_do_not_leak_secrets(clean_env: pytest.MonkeyPatch) -> None:
    for name, value in TEST_ENV.items():
        clean_env.setenv(name, value)
    clean_env.setenv("APP_SECRET_KEY", "short-secret-xyz")
    clean_env.setenv("CREDENTIAL_ENCRYPTION_KEY", "not-a-valid-key-value-abc")
    clean_env.setenv("DATABASE_URL", "mysql://root:dbpass-qwerty@db/x")
    with pytest.raises(ConfigError) as info:
        load_settings()
    message = str(info.value)
    assert "APP_SECRET_KEY" in message
    assert "CREDENTIAL_ENCRYPTION_KEY" in message
    assert "DATABASE_URL" in message
    for secret in ("short-secret-xyz", "not-a-valid-key-value-abc", "dbpass-qwerty"):
        assert secret not in message
    assert info.value.__cause__ is None


@pytest.mark.parametrize("field", ["app_secret_key", "credential_encryption_key"])
def test_placeholder_secret_rejected(field: str) -> None:
    with pytest.raises(ValueError, match="占位符"):
        make_settings(**{field: "CHANGE_ME"})


def test_encryption_key_must_be_32_bytes() -> None:
    short = base64.urlsafe_b64encode(b"x" * 16).decode()
    with pytest.raises(ValueError, match="32"):
        make_settings(credential_encryption_key=short)
    unpadded = base64.urlsafe_b64encode(b"k" * 32).decode().rstrip("=")
    assert len(make_settings(credential_encryption_key=unpadded).encryption_key_bytes) == 32


def test_gitlab_http_only_allowed_outside_production() -> None:
    assert make_settings(app_env="development", gitlab_base_url="http://gitlab.local")
    with pytest.raises(ValueError, match="https"):
        make_settings(app_env="production", gitlab_base_url="http://gitlab.local")
    with pytest.raises(ValueError):
        make_settings(gitlab_base_url="https://user:pw@gitlab.local")
    with pytest.raises(ValueError):
        make_settings(gitlab_base_url="ftp://gitlab.local")
