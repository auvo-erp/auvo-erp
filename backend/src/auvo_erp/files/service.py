"""Dateien speichern und lesen. Einzige Stelle, die den Speicherort kennt.

Heute: verschlüsselt in der Tabelle `files` (gesichert mit pg_dump, Mandantentrennung per
RLS). Ein späterer S3-Speicher ersetzt nur diese Funktionen.
"""

import hashlib
import re
import unicodedata
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..crypto import decrypt_bytes, encrypt_bytes
from .models import StoredFile

_PURPOSE = "file-content"


def safe_filename(name: str | None) -> str:
    """Dateiname ohne Pfad und Steuerzeichen, höchstens 200 Zeichen."""
    name = unicodedata.normalize("NFC", (name or "").replace("\\", "/").rsplit("/", 1)[-1])
    name = re.sub(r"[\x00-\x1f\x7f\"<>|:*?]", "_", name).strip(" .")
    if not name:
        return "datei"
    stem, dot, ext = name.rpartition(".")
    if dot and len(name) > 200:
        return stem[: 199 - len(ext)] + "." + ext[:20]
    return name[:200]


async def save_file(
    session: AsyncSession,
    settings: Settings,
    *,
    purpose: str,
    filename: str,
    content_type: str | None,
    data: bytes,
    created_by: uuid.UUID | None,
) -> StoredFile:
    """Datei verschlüsselt ablegen (ohne Commit)."""
    stored = StoredFile(
        purpose=purpose,
        filename=safe_filename(filename),
        content_type=(content_type or "application/octet-stream")[:127],
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        content_encrypted=encrypt_bytes(settings, _PURPOSE, data),
        created_by=created_by,
    )
    session.add(stored)
    await session.flush()
    return stored


async def read_file(session: AsyncSession, settings: Settings, stored: StoredFile) -> bytes:
    await session.refresh(stored, ["content_encrypted"])
    data = decrypt_bytes(
        settings,
        _PURPOSE,
        stored.content_encrypted,
        "Datei nicht lesbar (Schlüssel AUVO_SECRET_KEY geändert?)",
    )
    if hashlib.sha256(data).hexdigest() != stored.sha256:
        raise ValueError(f"Prüfsumme von Datei {stored.id} stimmt nicht")
    return data
