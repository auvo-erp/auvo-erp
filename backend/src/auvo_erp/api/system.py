"""System-Endpunkte des Kerns: Zustand und Modulübersicht."""

import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from .. import __version__, demo
from ..access.deps import require
from ..access.registry import has_permission
from ..auth.deps import Auth
from ..deps import Session
from ..modules import settings as module_settings
from ..modules.base import MENU_GROUPS, MenuItem
from ..modules.jobs import JOBS
from ..modules.models import ModuleJob
from ..modules.tenant import (
    ModuleChangeError,
    active_modules,
    dependents,
    name_of,
    set_module_active,
)
from ..privacy.service import due_count as privacy_due_count

log = logging.getLogger(__name__)
router = APIRouter(tags=["System"])


class DemoLogin(BaseModel):
    email: str = demo.EMAIL
    password: str = demo.PASSWORD


class Health(BaseModel):
    status: str
    version: str
    database: str
    # Zugang zu den Beispieldaten (seit 0.103), sonst null; die Oberfläche zeigt dann den Hinweis
    demo: DemoLogin | None = None


class ModuleInfo(BaseModel):
    id: str
    name: str | None
    version: str | None
    # Zustand auf dem Server: active (geladen), disabled (abgeschaltet/Abhängigkeit), error
    status: str
    reason: str | None
    depends: list[str]
    # Module, die dieses brauchen (direkt oder indirekt)
    dependents: list[str] = []
    description: str = ""
    author: str = ""
    license: str = ""
    # im Mandanten des Benutzers aktiv
    active: bool = False
    # hat Einstellungen (Formular unter System → Module), ggf. eigene Seite des Moduls
    settings: bool = False
    settings_page: str | None = None
    # hat Hintergrundaufgaben (Anzeige unter System → Module, seit 0.29)
    jobs: bool = False


class JobOut(BaseModel):
    key: str
    label: str
    every_seconds: int
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: int | None = None
    error: str | None = None
    last_success_at: datetime | None = None
    running: bool = False


class SettingOption(BaseModel):
    value: str
    label: str


class SettingFieldOut(BaseModel):
    key: str
    label: str
    description: str
    type: str  # text, textarea, integer, decimal, boolean, select, secret
    nullable: bool
    default: Any
    options: list[SettingOption]


class ModuleSettingsOut(BaseModel):
    module: str
    name: str
    page: str | None
    fields: list[SettingFieldOut]
    values: dict[str, Any]
    # Geheimnisse, die gesetzt sind (Werte werden nie ausgegeben)
    secrets_set: list[str]


class ModuleSettingsIn(BaseModel):
    # nur geänderte Einstellungen; null oder "" = zurück auf den Standard bzw. entfernen
    values: dict[str, Any] = Field(max_length=200)


class ModuleChangeIn(BaseModel):
    # weitere betroffene Module (Abhängigkeiten) bestätigt
    confirm: bool = False


class ModuleRef(BaseModel):
    id: str
    name: str


class ModuleChangeOut(BaseModel):
    # False: nichts geändert, weil weitere Module betroffen wären (siehe `also`)
    applied: bool
    also: list[ModuleRef]


class MenuEntry(BaseModel):
    label: str
    path: str
    module: str
    icon: str
    order: int
    permission: str
    group: str
    group_label: str
    group_order: int
    parent: str | None = None


@router.get("/health", response_model=Health)
async def health(request: Request) -> Health:
    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db = "ok"
    except Exception as exc:  # noqa: BLE001
        # Ursache ins Server-Log, nicht in die Antwort (keine internen Details nach außen)
        log.warning("Datenbank nicht erreichbar: %s: %s", type(exc).__name__, exc)
        db = "nicht erreichbar"
    return Health(
        status="ok" if db == "ok" else "eingeschränkt",
        version=__version__,
        database=db,
        demo=DemoLogin() if request.app.state.settings.demo else None,
    )


@router.get("/modules", response_model=list[ModuleInfo], dependencies=[require("system.modules")])
async def modules(request: Request, session: Session) -> list[ModuleInfo]:
    """Installierte Module mit Zustand auf dem Server und im eigenen Mandanten."""
    loaded = request.app.state.modules
    active = await active_modules(session)
    return [
        ModuleInfo(
            id=m.key,
            name=m.manifest.name if m.manifest else None,
            version=m.manifest.version if m.manifest else None,
            status=m.status,
            reason=m.reason,
            depends=m.manifest.depends if m.manifest else [],
            dependents=dependents(loaded, m.key),
            description=m.manifest.description if m.manifest else "",
            author=m.manifest.author if m.manifest else "",
            license=m.manifest.license if m.manifest else "",
            active=m.status == "active" and m.key in active,
            settings=m.key in module_settings.SETTINGS,
            settings_page=(
                module_settings.SETTINGS[m.key].page if m.key in module_settings.SETTINGS else None
            ),
            jobs=any(j.module == m.key for j in JOBS.values()),
        )
        for m in loaded  # Aktivierungsreihenfolge; die Oberfläche sortiert selbst
    ]


async def _change(
    request: Request, session: Session, auth: Auth, module_id: str, body: ModuleChangeIn, on: bool
) -> ModuleChangeOut:
    loaded = request.app.state.modules
    try:
        result = await set_module_active(
            session, loaded, module_id, on, confirm=body.confirm, user_id=auth.user_id
        )
    except ModuleChangeError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    if result.applied:
        await session.commit()
    return ModuleChangeOut(
        applied=result.applied,
        also=[ModuleRef(id=k, name=name_of(loaded, k)) for k in result.also],
    )


@router.post(
    "/modules/{module_id}/activate",
    response_model=ModuleChangeOut,
    dependencies=[require("system.modules.manage")],
)
async def activate_module(
    module_id: str, body: ModuleChangeIn, request: Request, session: Session, auth: Auth
) -> ModuleChangeOut:
    """Im eigenen Mandanten einschalten, fehlende Abhängigkeiten mit (nach Bestätigung)."""
    return await _change(request, session, auth, module_id, body, True)


@router.post(
    "/modules/{module_id}/deactivate",
    response_model=ModuleChangeOut,
    dependencies=[require("system.modules.manage")],
)
async def deactivate_module(
    module_id: str, body: ModuleChangeIn, request: Request, session: Session, auth: Auth
) -> ModuleChangeOut:
    """Im eigenen Mandanten ausschalten, abhängige Module mit (nach Bestätigung). Daten bleiben."""
    return await _change(request, session, auth, module_id, body, False)


async def _settings_def(request: Request, session, module_id: str):
    d = module_settings.SETTINGS.get(module_id)
    if d is None or module_id not in await active_modules(session):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Modul ohne Einstellungen oder in diesem Mandanten nicht aktiv",
        )
    return d


async def _settings_out(request: Request, session, d) -> ModuleSettingsOut:
    values, secrets_set = await module_settings.public_values(session, d)
    return ModuleSettingsOut(
        module=d.module,
        name=name_of(request.app.state.modules, d.module),
        page=d.page,
        fields=[
            SettingFieldOut(
                key=f.key,
                label=f.label,
                description=f.description,
                type=f.type,
                nullable=f.nullable,
                default=f.default,
                options=[SettingOption(value=v, label=label) for v, label in f.options],
            )
            for f in d.fields
        ],
        values=values,
        secrets_set=secrets_set,
    )


@router.get(
    "/modules/{module_id}/settings",
    response_model=ModuleSettingsOut,
    dependencies=[require("system.modules.manage")],
)
async def get_module_settings(
    module_id: str, request: Request, session: Session
) -> ModuleSettingsOut:
    return await _settings_out(request, session, await _settings_def(request, session, module_id))


@router.put(
    "/modules/{module_id}/settings",
    response_model=ModuleSettingsOut,
    dependencies=[require("system.modules.manage")],
)
async def put_module_settings(
    module_id: str, body: ModuleSettingsIn, request: Request, session: Session, auth: Auth
) -> ModuleSettingsOut:
    """Geänderte Einstellungen speichern; Fehler je Feld an `values.<schlüssel>`."""
    d = await _settings_def(request, session, module_id)
    await module_settings.save(
        session,
        request.app.state.settings,
        d,
        body.values,
        name=name_of(request.app.state.modules, module_id),
        user_id=auth.user_id,
    )
    await session.commit()
    return await _settings_out(request, session, d)


@router.get(
    "/modules/{module_id}/jobs",
    response_model=list[JobOut],
    dependencies=[require("system.modules.manage")],
)
async def module_jobs(module_id: str, session: Session) -> list[JobOut]:
    """Hintergrundaufgaben des Moduls mit dem letzten Lauf im eigenen Mandanten."""
    jobs = sorted((j for j in JOBS.values() if j.module == module_id), key=lambda j: j.key)
    if not jobs or module_id not in await active_modules(session):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Modul ohne Hintergrundaufgaben oder in diesem Mandanten nicht aktiv",
        )
    rows = {
        r.job_key: r
        for r in await session.scalars(
            select(ModuleJob).where(ModuleJob.job_key.in_([j.key for j in jobs]))
        )
    }
    out = []
    for j in jobs:
        r = rows.get(j.key)
        out.append(
            JobOut(
                key=j.key,
                label=j.label,
                every_seconds=int(j.every.total_seconds()),
                started_at=r.started_at if r else None,
                finished_at=r.finished_at if r else None,
                result=r.result if r else None,
                error=r.error if r else None,
                last_success_at=r.last_success_at if r else None,
                running=bool(r and r.finished_at is None),
            )
        )
    return out


async def _visible_menu(request: Request, auth: Auth, session: Session) -> list[MenuItem]:
    active = await active_modules(session)
    return [
        i
        for i in request.app.state.module_context.menu
        if i.module in active
        and (not i.permission or has_permission(auth.permissions, i.permission))
    ]


@router.get("/menu", response_model=list[MenuEntry])
async def menu(request: Request, auth: Auth, session: Session) -> list[MenuEntry]:
    """Menüeinträge der im Mandanten aktiven Module, nur die mit passendem Recht."""
    items = sorted(
        await _visible_menu(request, auth, session),
        key=lambda i: (MENU_GROUPS[i.group][1], i.order, i.label),
    )
    return [
        MenuEntry(
            **vars(i), group_label=MENU_GROUPS[i.group][0], group_order=MENU_GROUPS[i.group][1]
        )
        for i in items
    ]


@router.get("/menu/counts", response_model=dict[str, int])
async def menu_counts(request: Request, auth: Auth, session: Session) -> dict[str, int]:
    """Zahlen neben den Menüeinträgen (seit 0.68): Pfad → Anzahl, nur Einträge mit Zahl."""
    counts = {}
    for item in await _visible_menu(request, auth, session):
        if item.count is None:
            continue
        try:
            async with session.begin_nested():  # ein Fehler darf die übrigen nicht stören
                counts[item.path] = await item.count(session)
        except Exception:  # noqa: BLE001
            log.exception("Zahl für den Menüeintrag %s fehlgeschlagen", item.path)
    if has_permission(auth.permissions, "privacy.manage"):  # offene Anfragen (seit 0.70)
        counts["/system/datenschutz"] = await privacy_due_count(session)
    return counts
