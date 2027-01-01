"""Geheimnisse verschlüsseln (Fernet) mit einem aus AUVO_SECRET_KEY abgeleiteten Schlüssel.

Je Zweck ein eigener abgeleiteter Schlüssel (HKDF, `info`), z. B. "mfa-secret" oder
"mail-password". Ohne AUVO_SECRET_KEY: 503 mit verständlicher Meldung.
"""

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import HTTPException, status

from .config import Settings


class SecretKeyMissing(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Nicht verfügbar: AUVO_SECRET_KEY ist nicht eingerichtet",
        )


class SecretUnreadable(HTTPException):
    def __init__(self, detail: str) -> None:
        super().__init__(status.HTTP_503_SERVICE_UNAVAILABLE, detail)


def _fernet(settings: Settings, purpose: str) -> Fernet:
    if settings.secret_key is None:
        raise SecretKeyMissing()
    key = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=f"auvo-erp/{purpose}".encode()
    ).derive(settings.secret_key.get_secret_value().encode())
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(settings: Settings, purpose: str, value: str) -> str:
    return _fernet(settings, purpose).encrypt(value.encode()).decode()


def encrypt_bytes(settings: Settings, purpose: str, data: bytes) -> bytes:
    return _fernet(settings, purpose).encrypt(data)


def decrypt_bytes(settings: Settings, purpose: str, encrypted: bytes, unreadable: str) -> bytes:
    try:
        return _fernet(settings, purpose).decrypt(encrypted)
    except InvalidToken as exc:
        raise SecretUnreadable(unreadable) from exc


def decrypt(settings: Settings, purpose: str, encrypted: str, unreadable: str) -> str:
    try:
        return _fernet(settings, purpose).decrypt(encrypted.encode()).decode()
    except InvalidToken as exc:
        raise SecretUnreadable(unreadable) from exc
