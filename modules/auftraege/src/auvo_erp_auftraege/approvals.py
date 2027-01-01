"""Freigabe (seit 0.85): Dateien des Auftrags dem Kunden vorlegen, seine Antwort festhalten.

Jede Vorlage ist eine Fassung mit fester Dateiliste. Gültig ist nur die neueste; ältere bleiben
mit ihrer Antwort als Nachweis. Verschickt wird über das Modul Kundenportal (optional), ohne
Portal lassen sich Antworten von Hand eintragen. Eine fehlende Freigabe warnt, sperrt aber nichts.
"""

import uuid
from datetime import timedelta
from importlib.util import find_spec

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import aliased, selectinload

from . import service
from .files import ENTITY, READ, WRITE, files_of
from .models import Order, OrderApproval, OrderApprovalFile, OrderFile
from .schemas import ApprovalAnswer, ApprovalIn, ApprovalOut, ApprovalsOut
from .settings import approval_label

KIND = "auftraege.approval"
SHOWABLE = ("application/pdf", "image/png", "image/jpeg")
CLOSED = ("done", "cancelled")
WAIT_DAYS = 3  # so lange darf der Kunde überlegen, bevor es unter „Offene Enden“ steht
WORD = {"approved": "freigegeben", "changes": "Änderung nötig"}

router = APIRouter(tags=["Aufträge"])


def portal_installed() -> bool:
    return find_spec("auvo_erp_portal") is not None


async def portal_ready(session, settings) -> bool:
    if not portal_installed():
        return False
    from auvo_erp_portal import public as portal

    return await portal.available(session, settings)


# ---------- Lesen ----------


async def of_order(session, order_id: uuid.UUID) -> list[OrderApproval]:
    """Alle Fassungen, neueste zuerst."""
    return list(
        await session.scalars(
            select(OrderApproval)
            .where(OrderApproval.order_id == order_id)
            .options(selectinload(OrderApproval.files))
            .order_by(OrderApproval.version.desc())
            .execution_options(populate_existing=True)
        )
    )


async def current_status(session, order_id: uuid.UUID) -> str | None:
    """Stand der neuesten Fassung; None ohne Freigabe oder wenn sie zurückgezogen ist."""
    status = await session.scalar(
        select(OrderApproval.status)
        .where(OrderApproval.order_id == order_id)
        .order_by(OrderApproval.version.desc())
        .limit(1)
    )
    return None if status == "withdrawn" else status


async def blocking_version(session, row: OrderFile) -> tuple[int, str] | None:
    """Fassung, wegen der eine Datei nicht gelöscht werden darf, und deren Stand."""
    rows = (
        await session.execute(
            select(OrderApproval.version, OrderApproval.status)
            .join(OrderApprovalFile, OrderApprovalFile.approval_id == OrderApproval.id)
            .where(
                OrderApprovalFile.order_file_id == row.id,
                OrderApproval.status.in_(("approved", "waiting")),
            )
            .order_by(OrderApproval.version.desc())
        )
    ).all()
    approved = next((r for r in rows if r.status == "approved"), None)
    found = approved or next(iter(rows), None)
    return (found.version, found.status) if found else None


async def forget_links(session, order_ids) -> None:
    """Links ins Portal entfernen, bevor Aufträge gelöscht werden."""
    if not portal_installed():
        return
    from auvo_erp_portal import public as portal

    ids = select(OrderApproval.id).where(OrderApproval.order_id.in_(order_ids))
    await portal.delete_links(session, KIND, list(await session.scalars(ids)))


def _latest():
    """Bedingung: Fassung ist die neueste ihres Auftrags."""
    newer = aliased(OrderApproval)
    return ~(
        select(newer.id)
        .where(newer.order_id == OrderApproval.order_id, newer.version > OrderApproval.version)
        .exists()
    )


async def _open_end(session, scope: core_api.OpenEndScope, *conditions):
    from .flow import OPEN, _docs

    wanted = select(OrderApproval.order_id).where(_latest(), *conditions)
    stmt = select(Order).where(Order.status.in_(("draft", *OPEN)), Order.id.in_(wanted))
    stmt = scope.filter(stmt, Order.id, Order.order_date)
    orders, total = await core_api.search_page(
        session, stmt.order_by(Order.order_date, Order.id), scope.limit
    )
    return await _docs(session, orders), total


async def changes_wanted(session, scope: core_api.OpenEndScope):
    """Kunde möchte eine Änderung, es gibt noch keine neue Fassung."""
    return await _open_end(session, scope, OrderApproval.status == "changes")


async def unanswered(session, scope: core_api.OpenEndScope):
    edge = service.now() - timedelta(days=WAIT_DAYS)
    return await _open_end(
        session, scope, OrderApproval.status == "waiting", OrderApproval.created_at < edge
    )


# ---------- Schreiben ----------


async def _locked(session, order_id: uuid.UUID) -> Order:
    """Auftrag sperren: Fassung, Antwort und Löschen einer Datei dürfen sich nicht überholen."""
    order = await session.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if order is None:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return order


def _name(order: Order) -> str:
    return f"Auftrag {order.number or 'Entwurf'}"


def _record(session, order: Order, what: str, text: str, changes: dict | None = None) -> None:
    core_api.record_event(
        session,
        action=f"auftraege.approval.{what}",
        summary=f"{_name(order)}: {text}",
        entity_type=ENTITY,
        entity_id=order.id,
        changes=changes,
    )


async def _revoke(session, approval: OrderApproval) -> None:
    if approval.sent_to and portal_installed():
        from auvo_erp_portal import public as portal

        await portal.revoke_links(session, KIND, approval.id)


def _answer(session, order, approval, status, name, comment, *, via_portal: bool) -> None:
    approval.status = status
    approval.answered_at = service.now()
    approval.answered_name = name
    approval.comment = comment
    approval.via_portal = via_portal
    how = "im Kundenportal" if via_portal else "von Hand eingetragen"
    _record(
        session,
        order,
        status,
        f"Freigabe Fassung {approval.version}: {WORD[status]} ({name}, {how})",
    )


async def _out(session, settings, order_id: uuid.UUID) -> ApprovalsOut:
    rows = await of_order(session, order_id)
    opened = {}
    if portal_installed():
        from auvo_erp_portal import public as portal

        opened = await portal.opened_at(session, KIND, [r.id for r in rows])
    items = [ApprovalOut.model_validate(r) for r in rows]
    for item in items:
        item.opened_at = opened.get(item.id)
    return ApprovalsOut(
        label=await approval_label(session),
        portal=await portal_ready(session, settings),
        items=items,
    )


@router.get("/orders/{order_id}/approvals", response_model=ApprovalsOut, dependencies=READ)
async def list_approvals(
    order_id: uuid.UUID, request: Request, session: core_api.Session
) -> ApprovalsOut:
    if await session.get(Order, order_id) is None:
        raise HTTPException(404, "Auftrag nicht gefunden")
    return await _out(session, request.app.state.settings, order_id)


@router.post(
    "/orders/{order_id}/approvals",
    response_model=ApprovalsOut,
    status_code=201,
    dependencies=WRITE,
)
async def create_approval(
    order_id: uuid.UUID,
    data: ApprovalIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> ApprovalsOut:
    """Neue Fassung: per Mail mit Link ins Kundenportal oder mit schon bekannter Antwort. Eine
    noch offene ältere Fassung ist damit überholt."""
    settings = request.app.state.settings
    if (data.mail is None) == (data.answer is None):
        core_api.raise_errors([(("body", "mail"), "Entweder senden oder Antwort eintragen")])
    order = await _locked(session, order_id)
    if order.status in CLOSED:
        raise HTTPException(409, "Der Auftrag ist abgeschlossen")
    known = {f.id: f for f in await files_of(session, order.id)}
    chosen = []
    for i, file_id in enumerate(dict.fromkeys(data.file_ids)):
        file = known.get(file_id)
        if file is None:
            core_api.raise_errors([(("body", "file_ids", i), "Datei nicht gefunden")])
        if data.mail is not None and file.content_type not in SHOWABLE:
            core_api.raise_errors(
                [
                    (
                        ("body", "file_ids", i),
                        f"{file.filename}: Im Portal gehen nur PDF, PNG und JPEG",
                    )
                ]
            )
        chosen.append(file)

    earlier = await of_order(session, order.id)
    for old in earlier:
        if old.status == "waiting":
            old.status = "withdrawn"  # der alte Link zeigt „neuere Fassung“, solange er gilt
    approval = OrderApproval(
        order_id=order.id,
        version=earlier[0].version + 1 if earlier else 1,
        status="waiting",
        message=data.message,
        created_by=auth.user_id,
        files=[
            OrderApprovalFile(order_file_id=f.id, position=i, filename=f.filename, sha256=f.sha256)
            for i, f in enumerate(chosen)
        ],
    )
    session.add(approval)
    await session.flush()
    if data.answer is not None:
        a = data.answer
        _answer(session, order, approval, a.status, a.name, a.comment, via_portal=False)
    else:
        await _send(session, settings, order, approval, data.mail, auth)
    await session.commit()
    return await _out(session, settings, order_id)


async def _send(session, settings, order: Order, approval: OrderApproval, mail, auth) -> None:
    if not await portal_ready(session, settings):
        raise HTTPException(409, "Das Kundenportal ist nicht eingerichtet")
    from auvo_erp_portal import public as portal

    to = [str(x) for x in mail.to]
    approval.sent_to = ", ".join([*to, *(str(x) for x in mail.cc)])
    approval.notify_email = auth.email
    link = await portal.create_link(
        session,
        settings,
        kind=KIND,
        target_id=approval.id,
        party_id=order.party_id,
        sent_to=approval.sent_to,
    )
    body = mail.body if "{link}" in mail.body else f"{mail.body}\n\n{{link}}"
    try:
        await core_api.enqueue_mail(
            session,
            purpose="offer",
            to=to,
            cc=[str(x) for x in mail.cc],
            bcc=[auth.email] if mail.bcc_me else [],
            subject=mail.subject,
            body=body.replace("{link}", link),
            party_id=order.party_id,
            created_by=auth.user_id,
        )
    except core_api.MailNotConfigured as exc:
        await session.rollback()
        raise HTTPException(
            422, "Kein Mailkonto eingerichtet (System → E-Mail, Zweck „Angebote“ oder „Allgemein“)"
        ) from exc
    _record(
        session,
        order,
        "sent",
        f"Freigabe Fassung {approval.version} an {approval.sent_to} gesendet",
    )


async def _waiting(session, approval_id: uuid.UUID) -> tuple[Order, OrderApproval]:
    approval = await session.get(OrderApproval, approval_id)
    if approval is None:
        raise HTTPException(404, "Freigabe nicht gefunden")
    order = await _locked(session, approval.order_id)
    await session.refresh(approval)
    if approval.status != "waiting":
        raise HTTPException(409, "Diese Fassung wartet nicht mehr auf eine Antwort")
    return order, approval


@router.post("/approvals/{approval_id}/answer", response_model=ApprovalsOut, dependencies=WRITE)
async def enter_answer(
    approval_id: uuid.UUID, data: ApprovalAnswer, request: Request, session: core_api.Session
) -> ApprovalsOut:
    """Antwort des Kunden von Hand eintragen (Telefon, Mail, Laden)."""
    order, approval = await _waiting(session, approval_id)
    _answer(session, order, approval, data.status, data.name, data.comment, via_portal=False)
    await session.commit()
    return await _out(session, request.app.state.settings, order.id)


@router.post("/approvals/{approval_id}/withdraw", response_model=ApprovalsOut, dependencies=WRITE)
async def withdraw(
    approval_id: uuid.UUID, request: Request, session: core_api.Session
) -> ApprovalsOut:
    """Freigabe zurückziehen: Der Link öffnet nichts mehr."""
    order, approval = await _waiting(session, approval_id)
    approval.status = "withdrawn"
    await _revoke(session, approval)
    _record(session, order, "withdrawn", f"Freigabe Fassung {approval.version} zurückgezogen")
    await session.commit()
    return await _out(session, request.app.state.settings, order.id)


# ---------- Kundenportal ----------


class ApprovalHandler:
    """Freigabe im Kundenportal (`auvo_erp_portal.public.PortalHandler`)."""

    async def _get(self, session, target_id) -> tuple[OrderApproval, Order] | None:
        approval = await session.scalar(
            select(OrderApproval)
            .where(OrderApproval.id == target_id)
            .options(selectinload(OrderApproval.files))
            .execution_options(populate_existing=True)
        )
        if approval is None:
            return None
        order = await session.get(Order, approval.order_id, populate_existing=True)
        return approval, order

    async def _newest(self, session, order: Order) -> int:
        return await session.scalar(
            select(func.max(OrderApproval.version)).where(OrderApproval.order_id == order.id)
        )

    async def _files(self, session, approval: OrderApproval) -> list[OrderFile]:
        """Dateien der Fassung in ihrer Reihenfolge; gelöschte fehlen."""
        ids = [f.order_file_id for f in approval.files if f.order_file_id]
        rows = {
            f.id: f for f in await session.scalars(select(OrderFile).where(OrderFile.id.in_(ids)))
        }
        return [rows[i] for i in ids if i in rows and rows[i].content_type in SHOWABLE]

    async def overview(self, session, party_ids, *, target_id=None):
        """Neueste Fassung je laufendem Auftrag, wenn sie über das Portal verschickt wurde."""
        from auvo_erp_portal import public as portal

        newer = aliased(OrderApproval)
        stmt = (
            select(OrderApproval, Order)
            .join(Order, Order.id == OrderApproval.order_id)
            .where(
                Order.party_id.in_(party_ids),
                Order.status.not_in(CLOSED),
                OrderApproval.sent_to.is_not(None),
                OrderApproval.status != "withdrawn",
                ~select(newer.id)
                .where(
                    newer.order_id == OrderApproval.order_id,
                    newer.version > OrderApproval.version,
                )
                .exists(),
            )
            .order_by(OrderApproval.created_at.desc())
            .limit(portal.OVERVIEW_LIMIT)
        )
        if target_id is not None:
            stmt = stmt.where(OrderApproval.id == target_id)
        status = {
            "waiting": ("Wartet auf Ihre Antwort", "warn"),
            "approved": ("Freigegeben", "good"),
            "changes": ("Änderung gewünscht", "neutral"),
        }
        label = await approval_label(session)
        return [
            portal.PortalEntry(
                id=a.id,
                party_id=o.party_id,
                group="Freigaben",
                title=f"{label} {o.number}" if o.number else label,
                text=" · ".join(x for x in (o.subject, f"Fassung {a.version}") if x),
                day=a.created_at.astimezone().date(),
                status=status[a.status][0],
                tone=status[a.status][1],
                todo=a.status == "waiting",
            )
            for a, o in (await session.execute(stmt)).all()
        ]

    async def load(self, session, target_id):
        from auvo_erp_portal import public as portal

        found = await self._get(session, target_id)
        if found is None:
            return None
        approval, order = found
        notice = None
        if approval.version != await self._newest(session, order):
            notice = "Diese Fassung ist überholt. Es gibt inzwischen eine neuere."
        elif order.status in CLOSED:
            notice = "Dieser Auftrag ist abgeschlossen."
        elif approval.status == "withdrawn":
            notice = "Diese Freigabe wurde zurückgezogen."
        result = None
        if approval.answered_at is not None:
            result = portal.PortalResult(
                label="Freigegeben" if approval.status == "approved" else "Änderung gewünscht",
                good=approval.status == "approved",
                name=approval.answered_name or "",
                at=approval.answered_at,
                comment=approval.comment,
            )
        actions = ()
        if notice is None and approval.status == "waiting":
            actions = (
                portal.PortalAction("approved", "Freigeben", primary=True),
                portal.PortalAction("changes", "Änderung nötig", comment="required"),
            )
        reference = f"Auftrag {order.number}" if order.number else "Ihr Auftrag"
        return portal.PortalItem(
            title=await approval_label(session),
            reference=" · ".join(
                x for x in (reference, order.subject, f"Fassung {approval.version}") if x
            ),
            message=approval.message,
            files=[
                portal.PortalFile(f.id, f.filename, f.content_type, f.size)
                for f in await self._files(session, approval)
            ],
            actions=actions,
            result=result,
            notice=notice,
        )

    async def read_file(self, session, settings, target_id, file_id):
        from auvo_erp_portal import public as portal

        found = await self._get(session, target_id)
        files = await self._files(session, found[0]) if found else []
        file = next((f for f in files if f.id == file_id), None)
        if file is None:
            return None
        _, data = await core_api.read_file(session, settings, file.file_id)
        return portal.PortalFile(file.id, file.filename, file.content_type, file.size), data

    async def answer(
        self, session, settings, target_id, *, action, name, comment, email=None
    ) -> None:
        found = await self._get(session, target_id)
        if found is None:
            raise ValueError("Diese Freigabe gibt es nicht mehr.")
        order = await _locked(session, found[1].id)
        approval, _ = await self._get(session, target_id)  # nach dem Sperren neu lesen
        if approval.status != "waiting" or order.status in CLOSED:
            raise ValueError("Das ist nicht mehr möglich. Bitte laden Sie die Seite neu.")
        _answer(session, order, approval, action, name, comment, via_portal=True)
        await self._notify(session, settings, order, approval)

    async def _notify(self, session, settings, order: Order, approval: OrderApproval) -> None:
        if not approval.notify_email:
            return
        party = await core_api.get_party(session, order.party_id)
        label = await approval_label(session)
        lines = [
            f"{approval.answered_name} hat geantwortet. {label}: {WORD[approval.status]}.",
            "",
            f"Kunde: {party.display_name if party else ''}",
            f"{_name(order)}, Fassung {approval.version}",
        ]
        if approval.comment:
            lines += ["", approval.comment]
        lines += ["", f"{settings.public_url.rstrip('/')}/auftraege/{order.id}?tab=files"]
        try:
            async with session.begin_nested():
                await core_api.enqueue_mail(
                    session,
                    purpose="offer",
                    kind="internal",
                    to=[approval.notify_email],
                    subject=f"{label} {_name(order)}: {WORD[approval.status]}",
                    body="\n".join(lines),
                    # ohne Kunde: interne Mails sind kein Schriftverkehr und nach kurzer Frist weg
                )
        except core_api.MailNotConfigured:
            pass  # die Antwort zählt trotzdem, sie steht am Auftrag
