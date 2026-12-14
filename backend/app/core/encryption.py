"""Credential encryption with AES-256-GCM (cryptography library).

Stored format: ``v1.`` + base64url(nonce(12 bytes) + ciphertext_with_tag).
The associated data binds a ciphertext to its purpose (e.g. ``b"gitlab_settings.pat"``),
so a value encrypted for one field cannot be decrypted as another.
"""

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_VERSION_PREFIX = "v1."
_NONCE_SIZE = 12
_TAG_SIZE = 16


class DecryptionError(Exception):
    """Ciphertext is malformed, tampered with, or bound to a different purpose/key."""


class CredentialCipher:
    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("AES-256-GCM key must be 32 bytes")
        self._aead = AESGCM(key)

    def encrypt(self, plaintext: str, *, purpose: bytes) -> str:
        if not purpose:
            raise ValueError("purpose is required")
        nonce = os.urandom(_NONCE_SIZE)
        ciphertext = self._aead.encrypt(nonce, plaintext.encode("utf-8"), purpose)
        return _VERSION_PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")

    def decrypt(self, token: str, *, purpose: bytes) -> str:
        if not purpose:
            raise ValueError("purpose is required")
        if not token.startswith(_VERSION_PREFIX):
            raise DecryptionError("unsupported ciphertext version")
        try:
            raw = base64.urlsafe_b64decode(token[len(_VERSION_PREFIX) :].encode("ascii"))
        except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
            raise DecryptionError("malformed ciphertext") from exc
        if len(raw) < _NONCE_SIZE + _TAG_SIZE:
            raise DecryptionError("malformed ciphertext")
        try:
            plaintext = self._aead.decrypt(raw[:_NONCE_SIZE], raw[_NONCE_SIZE:], purpose)
        except InvalidTag as exc:
            raise DecryptionError("ciphertext authentication failed") from exc
        return plaintext.decode("utf-8")
