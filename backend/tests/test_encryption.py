import base64
import os

import pytest

from app.core.encryption import CredentialCipher, DecryptionError

PURPOSE = b"gitlab_settings.pat"
SECRET = "fake-pat-fixture-encrypt-1234"


@pytest.fixture
def cipher() -> CredentialCipher:
    return CredentialCipher(os.urandom(32))


def test_roundtrip_and_format(cipher: CredentialCipher) -> None:
    token = cipher.encrypt(SECRET, purpose=PURPOSE)
    assert token.startswith("v1.")
    assert SECRET not in token
    raw = base64.urlsafe_b64decode(token[3:])
    assert len(raw) == 12 + len(SECRET.encode()) + 16
    assert cipher.decrypt(token, purpose=PURPOSE) == SECRET


def test_nonce_is_random(cipher: CredentialCipher) -> None:
    assert cipher.encrypt(SECRET, purpose=PURPOSE) != cipher.encrypt(SECRET, purpose=PURPOSE)


def test_wrong_purpose_fails(cipher: CredentialCipher) -> None:
    token = cipher.encrypt(SECRET, purpose=PURPOSE)
    with pytest.raises(DecryptionError):
        cipher.decrypt(token, purpose=b"servers.private_key")


def test_tampered_ciphertext_fails(cipher: CredentialCipher) -> None:
    token = cipher.encrypt(SECRET, purpose=PURPOSE)
    raw = bytearray(base64.urlsafe_b64decode(token[3:]))
    raw[-1] ^= 0x01
    tampered = "v1." + base64.urlsafe_b64encode(bytes(raw)).decode()
    with pytest.raises(DecryptionError):
        cipher.decrypt(tampered, purpose=PURPOSE)


def test_wrong_key_fails(cipher: CredentialCipher) -> None:
    token = cipher.encrypt(SECRET, purpose=PURPOSE)
    with pytest.raises(DecryptionError):
        CredentialCipher(os.urandom(32)).decrypt(token, purpose=PURPOSE)


@pytest.mark.parametrize(
    "bad", ["", "v2.abcd", "v1.!!!!", "v1." + base64.urlsafe_b64encode(b"short").decode()]
)
def test_malformed_input_fails(cipher: CredentialCipher, bad: str) -> None:
    with pytest.raises(DecryptionError):
        cipher.decrypt(bad, purpose=PURPOSE)


def test_key_and_purpose_validation() -> None:
    with pytest.raises(ValueError):
        CredentialCipher(b"too-short")
    with pytest.raises(ValueError):
        CredentialCipher(os.urandom(32)).encrypt(SECRET, purpose=b"")
