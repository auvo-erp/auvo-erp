"""/api/me/preferences: persönliche Einstellungen des angemeldeten Benutzers im Mandanten.

Nur bekannte Schlüssel mit geprüfter Form, damit die Tabelle kein freier Speicher wird. Jeder
Angemeldete darf seine eigenen lesen und schreiben (`AUTH_ONLY_ROUTES`).
"""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, StringConstraints, TypeAdapter, ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from ..auth.deps import Auth
from ..deps import Session
from ..fields.validation import raise_errors
from .models import UserPreference

router = APIRouter(prefix="/me/preferences", tags=["Persönliche Einstellungen"])

NavPath = Annotated[str, StringConstraints(pattern=r"^/[^\s]*$", max_length=200)]

# Schlüssel → Form des Werts und Standardwert
PREFERENCES: dict[str, tuple[TypeAdapter[Any], Any]] = {
    # angeheftete Seiten der Sidebar, in dieser Reihenfolge
    "nav.favorites": (
        TypeAdapter(Annotated[list[NavPath], Field(max_length=20)]),
        [],
    ),
    # Ansicht (seit 0.60): hell, dunkel oder wie das Gerät
    "ui.theme": (TypeAdapter(Literal["system", "light", "dark"]), "system"),
}


INVALID = "Ungültiger Wert für diese Einstellung"


class PreferenceIn(BaseModel):
    value: Any


class PreferenceOut(BaseModel):
    key: str
    value: Any


def _known(key: str) -> tuple[TypeAdapter[Any], Any]:
    if key not in PREFERENCES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unbekannte Einstellung")
    return PREFERENCES[key]


@router.get("/{key}", response_model=PreferenceOut)
async def get_preference(key: str, auth: Auth, session: Session) -> PreferenceOut:
    """Eigener Wert oder der Standard."""
    _, default = _known(key)
    value = await session.scalar(
        select(UserPreference.value).where(
            UserPreference.user_id == auth.user_id, UserPreference.key == key
        )
    )
    return PreferenceOut(key=key, value=default if value is None else value)


@router.put("/{key}", response_model=PreferenceOut)
async def put_preference(
    key: str, body: PreferenceIn, auth: Auth, session: Session
) -> PreferenceOut:
    adapter, _ = _known(key)
    try:
        value = adapter.validate_python(body.value)
    except ValidationError as exc:
        raise_errors(
            [
                (("body", "value", *e["loc"]), "Ungültiger Wert für diese Einstellung")
                for e in exc.errors()
            ]
        )
    stmt = insert(UserPreference).values(user_id=auth.user_id, key=key, value=value)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["tenant_id", "user_id", "key"],
            set_={"value": stmt.excluded.value, "updated_at": func.now()},
        )
    )
    await session.commit()
    return PreferenceOut(key=key, value=value)
