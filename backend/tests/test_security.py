import uuid
from datetime import UTC, datetime, timedelta

from app.core.security import (
    csrf_matches,
    decode_session_token,
    hash_password,
    issue_session_token,
    new_csrf_token,
    verify_password,
)

SECRET = "unit-test-secret-key-0123456789abcdef"


def test_password_hash_is_argon2id() -> None:
    hashed = hash_password("correct horse battery")
    assert hashed.startswith("$argon2id$")
    assert "correct horse battery" not in hashed
    assert verify_password(hashed, "correct horse battery")
    assert not verify_password(hashed, "wrong password")
    assert not verify_password("not-a-hash", "anything")
    assert hash_password("same") != hash_password("same")


def test_session_token_roundtrip() -> None:
    user_id = uuid.uuid4()
    csrf = new_csrf_token()
    token = issue_session_token(user_id=user_id, csrf=csrf, secret=SECRET, ttl_seconds=60)
    claims = decode_session_token(token, secret=SECRET)
    assert claims is not None
    assert claims.user_id == user_id
    assert claims.csrf == csrf


def test_session_token_rejects_expired_and_forged() -> None:
    user_id = uuid.uuid4()
    old = datetime.now(UTC) - timedelta(hours=2)
    expired = issue_session_token(user_id=user_id, csrf="c", secret=SECRET, ttl_seconds=60, now=old)
    assert decode_session_token(expired, secret=SECRET) is None
    token = issue_session_token(user_id=user_id, csrf="c", secret=SECRET, ttl_seconds=60)
    assert decode_session_token(token, secret="another-secret-key-0123456789abcdef") is None
    assert decode_session_token(token[:-2] + "xx", secret=SECRET) is None
    assert decode_session_token("garbage", secret=SECRET) is None


def test_csrf_matches() -> None:
    assert csrf_matches("abc", "abc", "abc")
    assert not csrf_matches(None, "abc", "abc")
    assert not csrf_matches("abc", None, "abc")
    assert not csrf_matches("abc", "abc", "xyz")
    assert not csrf_matches("xyz", "abc", "abc")
    assert not csrf_matches("", "", "")
