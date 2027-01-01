"""REST-API für Felddefinitionen: /api/fields"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..access.deps import require
from ..deps import Session
from .models import FieldDefinition
from .schemas import (
    ENTITIES,
    EntityOut,
    FieldDefinitionCreate,
    FieldDefinitionOut,
    FieldDefinitionPatch,
    check_definition,
)
from .validation import raise_errors

router = APIRouter(prefix="/fields", tags=["Eigene Felder"])

IMMUTABLE = ("entity", "key", "field_type")


def _raise(errors: list[tuple[tuple, str]]) -> None:
    raise_errors([(("body", *loc), msg) for loc, msg in errors])


async def _get(session, field_id: uuid.UUID) -> FieldDefinition:
    definition = await session.get(FieldDefinition, field_id)
    if definition is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Feld nicht gefunden")
    return definition


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if "uq_field_definitions_tenant_entity_key" in str(exc.orig):
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Schlüssel ist für dieses Objekt bereits vergeben"
            ) from exc
        raise HTTPException(status.HTTP_409_CONFLICT, "Datenkonflikt beim Speichern") from exc


@router.get("/entities", response_model=list[EntityOut])
async def list_entities(session: Session) -> list[EntityOut]:
    from ..modules.tenant import active_modules, visible

    active = await active_modules(session)
    return [EntityOut(key=k, label=v) for k, v in ENTITIES.items() if visible(k, active)]


@router.get("", response_model=list[FieldDefinitionOut])
async def list_fields(
    session: Session,
    entity: str | None = Query(None, description="z. B. party oder contact"),
    include_archived: bool = False,
) -> list[FieldDefinition]:
    stmt = select(FieldDefinition)
    if entity:
        stmt = stmt.where(FieldDefinition.entity == entity)
    if not include_archived:
        stmt = stmt.where(FieldDefinition.archived_at.is_(None))
    stmt = stmt.order_by(
        FieldDefinition.entity,
        FieldDefinition.group_name.asc().nulls_first(),
        FieldDefinition.position,
        FieldDefinition.label,
    )
    return list(await session.scalars(stmt))


@router.post(
    "",
    response_model=FieldDefinitionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[require("fields.manage")],
)
async def create_field(data: FieldDefinitionCreate, session: Session) -> FieldDefinition:
    errors, values = check_definition(data)
    _raise(errors)
    definition = FieldDefinition(**values)
    session.add(definition)
    await _commit(session)
    await session.refresh(definition)
    return definition


@router.get("/{field_id}", response_model=FieldDefinitionOut)
async def get_field(field_id: uuid.UUID, session: Session) -> FieldDefinition:
    return await _get(session, field_id)


@router.patch(
    "/{field_id}", response_model=FieldDefinitionOut, dependencies=[require("fields.manage")]
)
async def update_field(
    field_id: uuid.UUID, data: FieldDefinitionPatch, session: Session
) -> FieldDefinition:
    definition = await _get(session, field_id)
    changes = data.model_dump(exclude_unset=True)

    errors: list[tuple[tuple, str]] = []
    for name in IMMUTABLE:
        if name in changes and changes.pop(name) != getattr(definition, name):
            errors.append(((name,), "Kann nach dem Anlegen nicht mehr geändert werden"))
    _raise(errors)

    archived = changes.pop("archived", None)

    # Geänderte Definition vollständig neu prüfen
    merged = {
        name: getattr(definition, name)
        for name in FieldDefinitionCreate.model_fields
        if name != "config"
    }
    merged["config"] = definition.config
    merged.update(changes)
    try:
        full = FieldDefinitionCreate.model_validate(merged)
    except ValidationError as exc:
        raise RequestValidationError(
            [{**e, "loc": ("body", *e["loc"])} for e in exc.errors(include_url=False)]
        ) from exc
    errors, values = check_definition(full, existing=definition)
    _raise(errors)

    for name, value in values.items():
        if name not in IMMUTABLE:
            setattr(definition, name, value)
    if archived is not None:
        definition.archived_at = datetime.now(UTC) if archived else None

    await _commit(session)
    await session.refresh(definition)
    return definition
