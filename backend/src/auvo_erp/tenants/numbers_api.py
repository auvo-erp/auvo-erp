"""/api/number-ranges: Nummernkreise des Mandanten ansehen und einstellen."""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from ..access.deps import require
from ..audit.service import record
from ..auth.deps import Auth
from ..deps import Session
from .models import NumberRange
from .numbers import RANGES, format_number, get_range, validate_format

router = APIRouter(prefix="/number-ranges", tags=["Nummernkreise"])


class NumberRangeOut(BaseModel):
    key: str
    label: str
    format: str
    next_value: int
    # So sähe die nächste Nummer aus
    preview: str
    # Schon Nummern vergeben: Startwert nicht mehr änderbar
    used: bool


class NumberRangeIn(BaseModel):
    format: str | None = None
    next_value: int | None = Field(None, ge=1, le=10**12)

    @field_validator("format")
    @classmethod
    def _format(cls, v: str | None) -> str | None:
        return None if v is None else validate_format(v.strip())


def _out(key: str, row: NumberRange | None) -> NumberRangeOut:
    d = RANGES[key]
    fmt = row.format if row else d.default_format
    value = row.next_value if row else d.start
    return NumberRangeOut(
        key=key,
        label=d.label,
        format=fmt,
        next_value=value,
        preview=format_number(fmt, value),
        used=bool(row and row.last_issued_at),
    )


@router.get("", response_model=list[NumberRangeOut], dependencies=[require("settings.manage")])
async def list_ranges(session: Session) -> list[NumberRangeOut]:
    from ..modules.tenant import active_modules, visible

    active = await active_modules(session)
    rows = {r.key: r for r in (await session.scalars(select(NumberRange))).all()}
    return [_out(k, rows.get(k)) for k in sorted(RANGES) if visible(k, active)]


@router.patch("/{key}", response_model=NumberRangeOut, dependencies=[require("settings.manage")])
async def update_range(
    key: str, data: NumberRangeIn, session: Session, auth: Auth
) -> NumberRangeOut:
    if key not in RANGES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nummernkreis nicht gefunden")
    row = await get_range(session, key)
    changes: dict = {}
    if data.next_value is not None and data.next_value != row.next_value:
        if row.last_issued_at is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Aus diesem Nummernkreis wurden schon Nummern vergeben; der Zähler läuft "
                "lückenlos weiter und lässt sich nicht mehr ändern",
            )
        changes["next_value"] = [row.next_value, data.next_value]
        row.next_value = data.next_value
    if data.format is not None and data.format != row.format:
        changes["format"] = [row.format, data.format]
        row.format = data.format
    if changes:
        record(
            session,
            tenant_id=auth.tenant_id,
            category="data",
            action="number_range.updated",
            summary=f"Nummernkreis „{RANGES[key].label}“ geändert",
            entity_type="number_range",
            entity_id=key,
            changes=changes,
        )
    await session.commit()
    return _out(key, row)
