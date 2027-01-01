"""Passwörter: Argon2id-Hashes und Mindestregeln."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()  # Argon2id mit den empfohlenen Standardwerten der Bibliothek
# Für unbekannte E-Mails wird trotzdem ein Hash geprüft, damit die Antwortzeit nichts verrät
_DUMMY_HASH = _hasher.hash("auvo-erp-dummy-passwort")

MIN_LENGTH = 12
MAX_LENGTH = 256


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def password_problem(password: str, email: str | None = None) -> str | None:
    """Liefert einen Fehlertext, wenn das Passwort die Mindestregeln nicht erfüllt."""
    if len(password) < MIN_LENGTH:
        return f"Passwort muss mindestens {MIN_LENGTH} Zeichen lang sein"
    if len(password) > MAX_LENGTH:
        return f"Passwort darf höchstens {MAX_LENGTH} Zeichen lang sein"
    if len(set(password)) < 5:
        return "Passwort ist zu einfach"
    local = (email or "").split("@")[0].lower()
    if len(local) >= 4 and local in password.lower():
        return "Passwort darf die E-Mail-Adresse nicht enthalten"
    return None
