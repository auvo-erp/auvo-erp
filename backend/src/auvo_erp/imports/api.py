"""Import aus CSV und Excel: /api/imports. Die Datei wird nie gespeichert, der Browser schickt sie
bei jedem Schritt erneut."""

import asyncio
import csv
import io
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..access.deps import check, require
from ..access.registry import has_permission
from ..audit.service import record
from ..auth.deps import Auth, AuthContext
from ..deps import Session
from ..modules.tenant import active_modules
from .models import ImportMapping
from .registry import IMPORTS, ImportColumn, ImportDef
from .runner import STATUSES, ImportRun, build_rows, suggest
from .table import MAX_BYTES, MAX_ROWS, Table, TableError, read_table
from .values import normalize

router = APIRouter(tags=["Import"], prefix="/imports", dependencies=[require("system.import")])

SAMPLES = 3
STATUS_WORDS = {"created": "neu", "changed": "geändert", "rejected": "abgelehnt"}


class OptionOut(BaseModel):
    key: str
    label: str
    hint: str
    default: str
    choices: list[dict[str, str]]


class ImportKindOut(BaseModel):
    key: str
    label: str
    description: str
    options: list[OptionOut]
    max_rows: int = MAX_ROWS
    max_bytes: int = MAX_BYTES


class ColumnOut(BaseModel):
    key: str
    label: str
    group: str
    hint: str
    repeat: bool


class FileColumnOut(BaseModel):
    index: int
    header: str
    samples: list[str]
    target: str | None


class PreviewOut(BaseModel):
    rows: int
    notes: list[str]
    columns: list[ColumnOut]
    file_columns: list[FileColumnOut]
    options: dict[str, str]


class RunIn(BaseModel):
    # Spalte der Datei (ab 0) → Angabe
    mapping: dict[int, str]
    options: dict[str, str] = Field(default_factory=dict)
    update: bool = False
    release: list[int] = Field(default_factory=list, max_length=MAX_ROWS)
    apply: bool = False


class EntryOut(BaseModel):
    model_config = {"from_attributes": True}
    line: int
    lines: int
    ref: str
    name: str
    status: str
    messages: list[str]
    changes: list[str]
    release: bool


class ReportOut(BaseModel):
    applied: bool
    counts: dict[str, int]
    notes: list[str]
    entries: list[EntryOut]


async def _definition(session: AsyncSession, auth: AuthContext, key: str) -> ImportDef:
    definition = IMPORTS.get(key)
    if definition is None or (
        definition.module is not None and definition.module not in await active_modules(session)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Importart nicht gefunden")
    check(auth, definition.permission)
    return definition


async def _table(file: UploadFile) -> Table:
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"Datei ist zu groß (höchstens {MAX_BYTES // 1024 // 1024} MB)",
        )
    try:
        return await asyncio.to_thread(read_table, content)
    except TableError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def _options(definition: ImportDef, given: dict[str, Any]) -> dict[str, str]:
    """Bekannte Einstellungen mit gültigem Wert, sonst Vorgabe."""
    return {
        o.key: given[o.key] if given.get(o.key) in o.choices else o.default
        for o in definition.options
    }


@router.get("", response_model=list[ImportKindOut])
async def list_imports(session: Session, auth: Auth) -> list[ImportKindOut]:
    active = await active_modules(session)
    return [
        ImportKindOut(
            key=d.key,
            label=d.label,
            description=d.description,
            options=[
                OptionOut(
                    key=o.key,
                    label=o.label,
                    hint=o.hint,
                    default=o.default,
                    choices=[{"value": k, "label": v} for k, v in o.choices.items()],
                )
                for o in d.options
            ],
        )
        for d in sorted(IMPORTS.values(), key=lambda d: (d.order, d.label))
        if (d.module is None or d.module in active)
        and has_permission(auth.permissions, d.permission)
    ]


@router.get("/{key}/template")
async def template(key: str, session: Session, auth: Auth) -> Response:
    """Leere Mustertabelle (CSV) mit allen Überschriften."""
    definition = await _definition(session, auth, key)
    out = io.StringIO()
    headers: list[str] = []
    for c in await definition.columns(session):
        headers += c.aliases if c.repeat else [c.label]
    csv.writer(out, delimiter=";").writerow(headers)
    return Response(
        out.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="import-muster.csv"'},
    )


@router.post("/{key}/preview", response_model=PreviewOut)
async def preview(
    key: str, session: Session, auth: Auth, file: Annotated[UploadFile, File()]
) -> PreviewOut:
    """Überschriften mit Beispielwerten und vorgeschlagener Zuordnung."""
    definition = await _definition(session, auth, key)
    table = await _table(file)
    columns = await definition.columns(session)
    remembered = await session.get(ImportMapping, (auth.tenant_id, key))
    targets = suggest(table.headers, columns, remembered.columns if remembered else {})
    file_columns = []
    for i, header in enumerate(table.headers):
        samples = dict.fromkeys(" ".join(c[i].split())[:80] for _, c in table.rows if c[i])
        file_columns.append(
            FileColumnOut(
                index=i, header=header, samples=list(samples)[:SAMPLES], target=targets.get(i)
            )
        )
    return PreviewOut(
        rows=len(table.rows),
        notes=table.notes,
        columns=[
            ColumnOut(key=c.key, label=c.label, group=c.group, hint=c.hint, repeat=c.repeat)
            for c in columns
        ],
        file_columns=file_columns,
        options=_options(definition, remembered.options if remembered else {}),
    )


def _check_mapping(
    mapping: dict[int, str], table: Table, columns: list[ImportColumn]
) -> dict[int, str]:
    keys = {c.key for c in columns}
    repeat = {c.key for c in columns if c.repeat}
    mapping = {i: key for i, key in mapping.items() if key}
    problem = None
    if not mapping:
        problem = "Bitte mindestens eine Spalte zuordnen"
    elif any(not 0 <= i < len(table.headers) or key not in keys for i, key in mapping.items()):
        problem = "Die Zuordnung passt nicht zur Datei: bitte die Datei neu wählen"
    elif len(set(single := [k for k in mapping.values() if k not in repeat])) < len(single):
        problem = "Jede Angabe lässt sich nur einer Spalte zuordnen"
    if problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    return mapping


async def _remember(
    session: AsyncSession, key: str, table: Table, mapping: dict[int, str], options: dict[str, str]
) -> None:
    new = {normalize(h): mapping.get(i, "") for i, h in enumerate(table.headers) if normalize(h)}
    stmt = insert(ImportMapping).values(key=key, columns=new, options=options)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["tenant_id", "key"],
            set_={
                "columns": ImportMapping.columns.op("||")(stmt.excluded.columns),
                "options": stmt.excluded.options,
            },
        )
    )


@router.post("/{key}/run", response_model=ReportOut)
async def run_import(
    key: str,
    session: Session,
    auth: Auth,
    file: Annotated[UploadFile, File()],
    data: Annotated[str, Form(max_length=500_000)],
) -> ReportOut:
    """Probelauf (`apply` false: alles wird zurückgerollt) oder Übernahme."""
    definition = await _definition(session, auth, key)
    try:
        params = RunIn.model_validate_json(data)
    except ValidationError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Angaben zum Import sind ungültig"
        ) from exc
    table = await _table(file)
    columns = await definition.columns(session)
    mapping = _check_mapping(params.mapping, table, columns)
    options = _options(definition, params.options)
    run = ImportRun(
        session,
        build_rows(table, mapping, columns),
        options,
        update=params.update,
        released=frozenset(params.release),
    )
    await definition.run(run)
    counts = run.counts()
    if params.apply:
        await _remember(session, key, table, mapping, options)
        done = ", ".join(f"{counts[s]} {word}" for s, word in STATUS_WORDS.items())
        record(
            session,
            tenant_id=auth.tenant_id,
            category="data",
            action="import.applied",
            summary=f"Import {definition.label}: {done}",
            changes={s: [None, counts[s]] for s in STATUSES if counts[s]},
        )
        await session.commit()
    else:
        await session.rollback()
    entries = sorted(run.entries, key=lambda e: e.line)
    return ReportOut(
        applied=params.apply,
        counts=counts,
        notes=run.notes,
        entries=[EntryOut.model_validate(e) for e in entries],
    )
