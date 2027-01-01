"""Belegfluss eines Belegs, offene Enden über alle Belege und was davon ausgeblendet ist."""

import logging
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from .. import flow
from ..access.registry import has_permission
from ..audit.service import record
from ..auth.deps import Auth
from ..deps import Session
from ..flow import (
    GROUPS,
    KINDS,
    OPEN_ENDS,
    Flow,
    FlowDoc,
    FlowKind,
    OpenEnd,
    OpenEndScope,
    short_date,
)
from ..flow_models import HiddenOpenEnd
from ..modules.tenant import active_modules

log = logging.getLogger(__name__)
router = APIRouter(tags=["Belegfluss"])


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DocOut(_Out):
    kind: str
    id: uuid.UUID
    label: str
    path: str
    number: str | None
    subtitle: str | None
    day: date | None
    amount: Decimal | None
    net: bool
    status: str
    tone: str
    hint: str | None


class ActionOut(_Out):
    label: str
    path: str


class StepOut(BaseModel):
    key: str
    label: str
    current: bool = False
    number: str | None = None
    path: str | None = None  # leer = gibt es noch nicht
    state: str | None = None
    tone: str = "neutral"
    more: int = 0  # weitere Belege dieser Art
    action: ActionOut | None = None


class GroupOut(BaseModel):
    key: str
    label: str
    docs: list[DocOut]


class HintOut(BaseModel):
    text: str
    number: str | None
    path: str


class FlowOut(BaseModel):
    steps: list[StepOut]
    groups: list[GroupOut]
    hints: list[HintOut]


class OpenEndOut(BaseModel):
    key: str
    label: str
    total: int
    can_hide: bool
    docs: list[DocOut]


class OpenEndsOut(BaseModel):
    groups: list[OpenEndOut]
    # Regeln, die gescheitert sind; die übrigen stimmen trotzdem
    failed: list[str]
    hidden: int  # ausgeblendete Belege, auch inzwischen erledigte


class HideIn(BaseModel):
    rule: str = Field(max_length=100)
    doc_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=200)


class HiddenOut(BaseModel):
    rule: str
    label: str
    can_restore: bool
    doc: DocOut
    reason: str | None
    hidden_by: str | None
    hidden_at: datetime


def _payment_step(step: StepOut, invoices: list[FlowDoc], payments: list[FlowDoc]) -> None:
    """Stand der Zahlung aus den offenen Beträgen der Rechnungen."""
    billed = [d for d in invoices if d.open is not None]
    if not billed:
        return
    unpaid = [d for d in billed if d.open]
    target = min(unpaid, key=lambda d: d.due or date.max) if unpaid else billed[-1]
    step.path = payments[-1].path if payments and not unpaid else f"{target.path}?tab=payments"
    if not unpaid:
        step.state, step.tone = "bezahlt", "good"
        return
    today = date.today()
    step.state, step.tone = "teilweise bezahlt" if payments else "offen", "info"
    if target.due and target.due < today:
        step.state, step.tone = f"überfällig seit {short_date(target.due, today)}", "warn"
    elif target.due:
        step.state += f", fällig {short_date(target.due, today)}"


def _step(kind: FlowKind, data: Flow, permissions) -> StepOut | None:
    step = StepOut(key=kind.key, label=kind.step or "")
    if kind.pays:
        _payment_step(step, data.of(kind.pays), data.of(kind.key))
    else:
        valid = data.of(kind.key)
        docs = valid or [d for d in data.docs if d.kind == kind.key]
        if docs:
            own = next((d for d in data.docs if (d.kind, d.id) == data.start), None)
            step.current = kind.key == data.start[0]
            doc = own if step.current and own else docs[-1]
            step.number, step.path, step.tone = doc.number, doc.path, doc.tone
            step.state = doc.step_state or doc.status
            step.more = len([d for d in docs if d.id != doc.id])
        if (
            not valid
            and kind.action
            and has_permission(permissions, kind.action_permission or kind.permission)
            and (action := kind.action(data))
        ):
            step.action = ActionOut.model_validate(action)
    if step.path is None and step.action is None and kind.expected and not kind.expected(data):
        return None
    return step


async def _hidden(session) -> dict[str, list[HiddenOpenEnd]]:
    out: dict[str, list[HiddenOpenEnd]] = {}
    for h in await session.scalars(select(HiddenOpenEnd)):
        out.setdefault(h.rule, []).append(h)
    return out


async def _rules(session, auth) -> list[OpenEnd]:
    """Regeln der aktiven Module, die der Benutzer lesen darf."""
    active = await active_modules(session)
    return [
        r
        for r in sorted(OPEN_ENDS.values(), key=lambda r: r.order)
        if r.module in active and has_permission(auth.permissions, r.permission)
    ]


async def _writable(session, auth, key: str) -> OpenEnd:
    rule = next((r for r in await _rules(session, auth) if r.key == key), None)
    if rule is None:
        raise HTTPException(404, "Punkt nicht gefunden")
    if not has_permission(auth.permissions, rule.write):
        raise HTTPException(403, f"Keine Berechtigung ({rule.write})")
    return rule


def _log(session, auth, rule: OpenEnd, doc: FlowDoc, action, verb, reason=None) -> None:
    name = f"{doc.label} {doc.number or ''}".strip()
    record(
        session,
        tenant_id=auth.tenant_id,
        category="data",
        action=f"open_end.{action}",
        summary=f"Offenes Ende {verb}: {name} („{rule.label}“)" + (f", {reason}" if reason else ""),
        entity_type=doc.kind,
        entity_id=doc.id,
    )


@router.get("/flow/open-ends", response_model=OpenEndsOut)
async def open_ends(
    since: date, session: Session, auth: Auth, limit: Annotated[int, Query(ge=1, le=50)] = 5
) -> OpenEndsOut:
    """Was liegen geblieben ist, je Regel die ältesten Belege ab einem Tag."""
    groups, failed, hidden_count = [], [], 0
    hidden = await _hidden(session)
    for rule in await _rules(session, auth):
        skip = [h.doc_id for h in hidden.get(rule.key, ())]
        hidden_count += len(skip)
        try:
            async with session.begin_nested():  # ein Fehler darf die übrigen nicht stören
                docs, total = await rule.fn(
                    session, OpenEndScope(since=since, limit=limit, skip=skip)
                )
        except Exception:
            log.exception("Offene Enden: %s fehlgeschlagen", rule.key)
            failed.append(rule.label)
            continue
        if total:
            groups.append(
                OpenEndOut(
                    key=rule.key,
                    label=rule.label,
                    total=total,
                    can_hide=has_permission(auth.permissions, rule.write),
                    docs=[DocOut.model_validate(d) for d in docs],
                )
            )
    return OpenEndsOut(groups=groups, failed=failed, hidden=hidden_count)


@router.get("/flow/open-ends/hidden", response_model=list[HiddenOut])
async def hidden_open_ends(session: Session, auth: Auth) -> list[HiddenOut]:
    """Ausgeblendete Belege, zuletzt ausgeblendete zuerst. Hat sich einer inzwischen erledigt,
    fehlt er."""
    from ..core_api import user_names  # core_api lädt diese Schicht mit

    hidden = await _hidden(session)
    names = await user_names(session, [h.created_by for rows in hidden.values() for h in rows])
    out = []
    for rule in await _rules(session, auth):
        rows = {h.doc_id: h for h in hidden.get(rule.key, ())}
        if not rows:
            continue
        docs, _ = await rule.fn(session, OpenEndScope(ids=list(rows), limit=len(rows)))
        out += [
            HiddenOut(
                rule=rule.key,
                label=rule.label,
                can_restore=has_permission(auth.permissions, rule.write),
                doc=DocOut.model_validate(d),
                reason=rows[d.id].reason,
                hidden_by=names.get(rows[d.id].created_by),
                hidden_at=rows[d.id].created_at,
            )
            for d in docs
        ]
    return sorted(out, key=lambda h: h.hidden_at, reverse=True)


@router.post("/flow/open-ends/hidden", status_code=204)
async def hide_open_end(data: HideIn, session: Session, auth: Auth) -> None:
    """„Passt so“: Der Beleg erscheint bei dieser Regel nicht mehr, für alle Benutzer."""
    rule = await _writable(session, auth, data.rule)
    docs, _ = await rule.fn(session, OpenEndScope(ids=[data.doc_id], limit=1))
    if not docs:
        raise HTTPException(404, "Hier ist nichts mehr offen")
    reason = (data.reason or "").strip() or None
    added = await session.scalar(
        insert(HiddenOpenEnd)
        .values(
            id=uuid.uuid4(),
            tenant_id=auth.tenant_id,
            rule=rule.key,
            doc_id=data.doc_id,
            reason=reason,
            created_by=auth.user_id,
        )
        .on_conflict_do_nothing(constraint="uq_hidden_open_ends")
        .returning(HiddenOpenEnd.id)
    )
    if added:
        _log(session, auth, rule, docs[0], "hidden", "ausgeblendet", reason)
    await session.commit()


@router.delete("/flow/open-ends/hidden/{rule}/{doc_id}", status_code=204)
async def restore_open_end(rule: str, doc_id: uuid.UUID, session: Session, auth: Auth) -> None:
    """Ausgeblendeten Beleg wieder anzeigen."""
    found = await _writable(session, auth, rule)
    row = await session.scalar(
        select(HiddenOpenEnd).where(HiddenOpenEnd.rule == rule, HiddenOpenEnd.doc_id == doc_id)
    )
    if row is None:
        raise HTTPException(404, "Nicht ausgeblendet")
    docs, _ = await found.fn(session, OpenEndScope(ids=[doc_id], limit=1))
    await session.delete(row)
    if docs:
        _log(session, auth, found, docs[0], "restored", "wieder angezeigt")
    await session.commit()


@router.get("/flow/{kind}/{id}", response_model=FlowOut)
async def document_flow(kind: str, id: uuid.UUID, session: Session, auth: Auth) -> FlowOut:
    """Leiste, zusammengehörige Belege und Hinweise zu einem Beleg. Belege ohne Leserecht
    fehlen."""
    active = await active_modules(session)
    start = KINDS.get(kind)
    if start is None or start.module not in active:
        raise HTTPException(404, "Belegart nicht gefunden")

    def allowed(permission: str) -> bool:
        return has_permission(auth.permissions, permission)

    if not allowed(start.permission):
        raise HTTPException(403, "Keine Berechtigung")
    if not list(await start.load(session, {id})):
        raise HTTPException(404, "Beleg nicht gefunden")
    data = Flow((kind, id))
    data.docs = await flow.load(session, await flow.walk(session, data.start, active), allowed)

    steps = [
        step
        for k in sorted(KINDS.values(), key=lambda k: k.order)
        if k.step and k.group == start.group and k.module in active and allowed(k.permission)
        if (step := _step(k, data, auth.permissions))
    ]
    groups = [
        GroupOut(key=key, label=label, docs=[DocOut.model_validate(d) for d in docs])
        for key, label in GROUPS.items()
        if (docs := [d for d in data.docs if KINDS[d.kind].group == key])
    ]
    hints = []
    hidden = await _hidden(session)
    for rule in sorted(OPEN_ENDS.values(), key=lambda r: r.order):
        ids = {d.id for d in data.docs if d.kind == rule.kind}
        if not ids or rule.module not in active or not allowed(rule.permission):
            continue
        skip = [h.doc_id for h in hidden.get(rule.key, ())]
        found, _ = await rule.fn(session, OpenEndScope(ids=ids, limit=20, skip=skip))
        hints += [HintOut(text=rule.label, number=d.number, path=d.path) for d in found]
    return FlowOut(steps=steps, groups=groups, hints=hints)
