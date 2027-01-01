"""REST-API Mahnwesen: /api/rechnungen/dunning…, Mahnstufen, Basiszinssatz, Mahnsperre."""

import hashlib
import uuid
from datetime import date
from typing import Annotated, Literal

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from . import dunning, service
from .api import _pdf_response
from .models import BaseRate, Dunning, DunningItem, DunningLevel, Invoice
from .schemas import (
    BaseRateIn,
    BaseRateOut,
    DunningBlockIn,
    DunningCreate,
    DunningItemOut,
    DunningLevelIn,
    DunningLevelOut,
    DunningList,
    DunningListItem,
    DunningOut,
    DunningPatch,
    InvoiceOut,
    ProposalGroup,
    SendIn,
)
from .search import dunning_matches

READ = [core_api.require("rechnungen.read")]
DUNNING = [core_api.require("rechnungen.dunning")]

router = APIRouter(tags=["Mahnwesen"])

StatusFilter = Literal["draft", "issued", "cancelled"]


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, message)


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        text = str(exc.orig)
        if "uq_rechnungen_dunnings_number" in text:
            raise _conflict(
                "Mahnungsnummer ist bereits vergeben (Startwert unter System → Nummernkreise "
                "prüfen)"
            ) from exc
        if "uq_rechnungen_base_rates_valid_from" in text:
            raise _conflict("Für dieses Datum gibt es schon einen Basiszinssatz") from exc
        raise _conflict("Datenkonflikt beim Speichern") from exc


async def _load(session, dunning_id: uuid.UUID) -> Dunning:
    d = await session.scalar(
        select(Dunning)
        .where(Dunning.id == dunning_id)
        .options(selectinload(Dunning.items))
        .execution_options(populate_existing=True)
    )
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mahnung nicht gefunden")
    return d


async def _party_name(session, party_id: uuid.UUID, cache: dict | None = None) -> str:
    if cache is not None and party_id in cache:
        return cache[party_id]
    party = await core_api.get_party(session, party_id)
    name = party.display_name if party else ""
    if cache is not None:
        cache[party_id] = name
    return name


async def _out(session, dunning_id: uuid.UUID) -> DunningOut:
    d = await _load(session, dunning_id)
    out = DunningOut.model_validate(d)
    out.party_name = await _party_name(session, d.party_id)
    return out


def _draft(d: Dunning) -> None:
    if d.status != "draft":
        raise _conflict("Ausgestellte Mahnungen sind unveränderbar; ggf. stornieren")


# ---------- Mahnlauf ----------


@router.get("/dunning/proposals", response_model=list[ProposalGroup], dependencies=DUNNING)
async def proposals(session: core_api.Session, on: date | None = None) -> list[ProposalGroup]:
    """Mahnlauf: fällige Rechnungen je Kunde und Stufe mit Vorschau der Beträge."""
    on = on or service.today()
    groups: dict[tuple[uuid.UUID, int], list[dunning.Candidate]] = {}
    for c in await dunning.candidates(session, on):
        groups.setdefault((c.invoice.party_id, c.level.level), []).append(c)
    names: dict = {}
    result = []
    for (party_id, _), found in groups.items():
        level = found[0].level
        d = await dunning.new_dunning(
            session, party_id, level, [c.invoice for c in found], on, None
        )
        result.append(
            ProposalGroup(
                party_id=party_id,
                party_name=await _party_name(session, party_id, names),
                level=level.level,
                level_name=level.name,
                consumer=d.consumer,
                items=[DunningItemOut.model_validate(i) for i in d.items],
                open_total=d.open_total,
                interest_total=d.interest_total,
                flat_fee_total=d.flat_fee_total,
                fee=d.fee,
                total=d.total,
            )
        )
    result.sort(key=lambda g: (g.party_name.lower(), g.level))
    await _commit(session)  # Standardstufen und Basiszinssätze beim ersten Aufruf
    return result


@router.post("/dunnings", response_model=list[DunningOut], status_code=201, dependencies=DUNNING)
async def create_dunnings(
    data: DunningCreate, session: core_api.Session, auth: core_api.Auth
) -> list[DunningOut]:
    """Entwürfe aus dem Mahnlauf: je Kunde und nächster Stufe eine Mahnung."""
    on = data.dunning_date or service.today()
    by_level = {lv.level: lv for lv in await dunning.levels(session)}
    drafts = await dunning._in_drafts(session)
    groups: dict[tuple[uuid.UUID, int], list[Invoice]] = {}
    for invoice_id in dict.fromkeys(data.invoice_ids):
        inv = await session.get(Invoice, invoice_id)
        if inv is None:
            raise _unprocessable("Rechnung nicht gefunden")
        level = by_level.get(inv.dunning_level + 1)
        if level is None:
            raise _unprocessable(f"Rechnung {inv.number} hat schon die letzte Mahnstufe")
        party = await core_api.get_party(session, inv.party_id)
        if reason := dunning.problem(inv, level.level, dunning.party_blocked(party)):
            raise _unprocessable(reason)
        if inv.id in drafts:
            raise _conflict(f"Rechnung {inv.number} steht schon in einem Mahnentwurf")
        groups.setdefault((inv.party_id, level.level), []).append(inv)
    ids = []
    for (party_id, level_no), invoices in groups.items():
        d = await dunning.new_dunning(
            session, party_id, by_level[level_no], invoices, on, auth.user_id
        )
        session.add(d)
        ids.append(d.id)
    await _commit(session)
    return [await _out(session, i) for i in ids]


# ---------- Liste und Einzelne ----------


@router.get("/dunnings", response_model=DunningList, dependencies=READ)
async def list_dunnings(
    session: core_api.Session,
    status_: Annotated[StatusFilter | None, Query(alias="status")] = None,
    party_id: uuid.UUID | None = None,
    invoice_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DunningList:
    stmt = select(Dunning)
    if status_:
        stmt = stmt.where(Dunning.status == status_)
    if party_id:
        stmt = stmt.where(Dunning.party_id == party_id)
    if invoice_id:
        stmt = stmt.where(
            Dunning.id.in_(
                select(DunningItem.dunning_id).where(DunningItem.invoice_id == invoice_id)
            )
        )
    if q and q.strip():
        stmt = stmt.where(await dunning_matches(session, q))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = await session.scalars(
        stmt.order_by(Dunning.dunning_date.desc(), Dunning.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    names: dict = {}
    items = []
    for d in rows:
        item = DunningListItem.model_validate(d)
        item.party_name = await _party_name(session, d.party_id, names)
        items.append(item)
    return DunningList(items=items, total=total, limit=limit, offset=offset)


@router.get("/dunnings/{dunning_id}", response_model=DunningOut, dependencies=READ)
async def get_dunning(dunning_id: uuid.UUID, session: core_api.Session) -> DunningOut:
    return await _out(session, dunning_id)


@router.patch("/dunnings/{dunning_id}", response_model=DunningOut, dependencies=DUNNING)
async def update_dunning(
    dunning_id: uuid.UUID, data: DunningPatch, session: core_api.Session
) -> DunningOut:
    """Entwurf ändern (Ansprechpartner, Frist, Gebühr, Texte, Rechnungen); Notizen immer."""
    d = await _load(session, dunning_id)
    fields = data.model_fields_set
    if fields - {"notes"}:
        _draft(d)
    if "contact_id" in fields:
        party = await core_api.get_party(session, d.party_id)
        if data.contact_id and (
            party is None or data.contact_id not in {c.id for c in party.contacts}
        ):
            raise _unprocessable("Ansprechpartner gehört nicht zu diesem Kunden")
        d.contact_id = data.contact_id
    if "deadline" in fields:
        if data.deadline is None or data.deadline < d.dunning_date:
            raise _unprocessable("Frist darf nicht vor dem Mahndatum liegen")
        d.deadline = data.deadline
    for name in ("intro", "closing", "notes"):
        if name in fields:
            setattr(d, name, getattr(data, name))
    if "fee" in fields and data.fee is not None:
        d.fee = data.fee
    if "invoice_ids" in fields and data.invoice_ids is not None:
        try:
            await dunning.refresh(session, d, data.invoice_ids)
        except service.Invalid as exc:
            await session.rollback()
            raise _unprocessable(str(exc)) from exc
    dunning.totals(d)
    await _commit(session)
    return await _out(session, dunning_id)


@router.delete("/dunnings/{dunning_id}", status_code=204, dependencies=DUNNING)
async def delete_dunning(dunning_id: uuid.UUID, session: core_api.Session) -> Response:
    d = await _load(session, dunning_id)
    if d.status != "draft":
        raise _conflict("Nur Entwürfe lassen sich löschen; ausgestellte Mahnungen stornieren")
    await session.delete(d)
    await _commit(session)
    return Response(status_code=204)


# ---------- Ausstellen, Belege, Versand ----------


async def _issue(session, request: Request, d: Dunning, user_id: uuid.UUID) -> None:
    try:
        await dunning.issue(session, request.app.state.settings, d, user_id)
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    except (service.Invalid, core_api.DocumentError, core_api.PdfError) as exc:
        await session.rollback()  # gibt auch eine eben vergebene Nummer zurück
        raise _unprocessable(str(exc)) from exc


@router.post("/dunnings/{dunning_id}/issue", response_model=DunningOut, dependencies=DUNNING)
async def issue_dunning(
    dunning_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> DunningOut:
    """Ausstellen (z. B. zum Drucken): Nummer, PDF mit Prüfsumme, Mahnstufe der Rechnungen."""
    d = await _load(session, dunning_id)
    await _issue(session, request, d, auth.user_id)
    await _commit(session)
    return await _out(session, dunning_id)


@router.get("/dunnings/{dunning_id}/pdf", dependencies=READ)
async def get_pdf(dunning_id: uuid.UUID, request: Request, session: core_api.Session) -> Response:
    d = await _load(session, dunning_id)
    if d.pdf_file_id is None:
        raise _conflict("Entwürfe haben noch kein PDF; Vorschau nutzen")
    info, data = await core_api.read_file(session, request.app.state.settings, d.pdf_file_id)
    if hashlib.sha256(data).hexdigest() != d.pdf_sha256:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Prüfsumme des aufbewahrten PDFs stimmt nicht; bitte die Verwaltung informieren",
        )
    return _pdf_response(data, info.filename)


@router.get("/dunnings/{dunning_id}/preview", dependencies=READ)
async def preview(
    dunning_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> Response:
    """Vorschau eines Entwurfs mit aktuellen Beträgen, ohne etwas aufzubewahren."""
    d = await _load(session, dunning_id)
    if d.status != "draft":
        raise _conflict("Ausgestellte Mahnungen: aufbewahrtes PDF herunterladen")
    try:
        await dunning.refresh(session, d, [i.invoice_id for i in d.items])
        data = await dunning.render_pdf(session, request.app.state.settings, d, auth.user_id, None)
    except service.Invalid as exc:
        raise _unprocessable(str(exc)) from exc
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise _unprocessable(str(exc)) from exc
    finally:
        await session.rollback()  # Vorschau ändert nichts
    return _pdf_response(data, "Mahnung_Vorschau.pdf")


@router.post("/dunnings/{dunning_id}/send", response_model=DunningOut, dependencies=DUNNING)
async def send_dunning(
    dunning_id: uuid.UUID,
    data: SendIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> DunningOut:
    """Per Mail (Konto „Rechnungen“) mit dem PDF der Mahnung und den PDFs der Rechnungen. Ein
    Entwurf wird dabei ausgestellt."""
    d = await _load(session, dunning_id)
    if d.status == "cancelled":
        raise _conflict("Stornierte Mahnungen lassen sich nicht senden")
    if d.status == "draft":
        await _issue(session, request, d, auth.user_id)
    assert d.pdf_file_id is not None
    attachments = [d.pdf_file_id]
    for item in d.items:
        inv = await session.get(Invoice, item.invoice_id)
        if inv is not None and inv.pdf_file_id is not None:
            attachments.append(inv.pdf_file_id)
    number, label = d.number, d.level_name
    try:
        await core_api.enqueue_mail(
            session,
            purpose="invoice",
            to=[str(x) for x in data.to],
            cc=[str(x) for x in data.cc],
            bcc=[auth.email] if data.bcc_me else [],
            subject=data.subject,
            body=data.body,
            party_id=d.party_id,
            created_by=auth.user_id,
            attachments=attachments,
        )
    except core_api.MailNotConfigured as exc:
        await session.rollback()
        raise _unprocessable(
            "Kein Mailkonto eingerichtet (System → E-Mail, Zweck „Rechnungen“ oder „Allgemein“)"
        ) from exc
    d.sent_at = service.now()
    core_api.record_event(
        session,
        action="rechnungen.dunning.sent",
        summary=f"{label} {number} an {', '.join(str(x) for x in data.to)} gesendet",
        entity_type=dunning.ENTITY,
        entity_id=d.id,
    )
    await _commit(session)
    return await _out(session, dunning_id)


@router.post("/dunnings/{dunning_id}/cancel", response_model=DunningOut, dependencies=DUNNING)
async def cancel_dunning(dunning_id: uuid.UUID, session: core_api.Session) -> DunningOut:
    """Ausgestellte Mahnung stornieren; die Rechnungen fallen auf die vorige Stufe zurück."""
    d = await _load(session, dunning_id)
    try:
        await dunning.cancel(session, d)
    except service.Conflict as exc:
        await session.rollback()
        raise _conflict(str(exc)) from exc
    await _commit(session)
    return await _out(session, dunning_id)


# ---------- Mahnsperre an der Rechnung ----------


@router.put("/invoices/{invoice_id}/dunning-block", response_model=InvoiceOut, dependencies=DUNNING)
async def set_dunning_block(
    invoice_id: uuid.UUID, data: DunningBlockIn, session: core_api.Session
) -> InvoiceOut:
    """Mahnsperre mit Grund setzen oder (ohne Grund) aufheben."""
    inv = await session.get(Invoice, invoice_id)
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rechnung nicht gefunden")
    if inv.finalized_at is None:
        raise _conflict("Entwürfe werden nicht gemahnt")
    inv.dunning_block = data.reason
    await _commit(session)
    from .api import _out as invoice_out

    return await invoice_out(session, invoice_id)


# ---------- Mahnstufen und Basiszinssatz ----------


@router.get("/dunning-levels", response_model=list[DunningLevelOut], dependencies=READ)
async def get_levels(session: core_api.Session) -> list[DunningLevel]:
    found = await dunning.levels(session)
    await _commit(session)
    return found


@router.put("/dunning-levels", response_model=list[DunningLevelOut], dependencies=DUNNING)
async def put_levels(data: list[DunningLevelIn], session: core_api.Session) -> list[DunningLevel]:
    """Alle Stufen auf einmal speichern: Stufen 1 … n ohne Lücke; fehlende werden entfernt."""
    if not data:
        raise _unprocessable("Mindestens eine Mahnstufe")
    numbers = sorted(x.level for x in data)
    if numbers != list(range(1, len(data) + 1)):
        raise _unprocessable("Stufen müssen lückenlos bei 1 beginnen")
    highest = await session.scalar(
        select(func.max(Invoice.dunning_level)).where(Invoice.status.in_(service.OPEN))
    )
    if highest and highest > len(data):
        raise _unprocessable(
            f"Offene Rechnungen stehen auf Stufe {highest}; so viele Stufen müssen bleiben"
        )
    existing = {lv.level: lv for lv in await dunning.levels(session)}
    for x in data:
        lv = existing.pop(x.level, None)
        if lv is None:
            lv = DunningLevel(level=x.level)
            session.add(lv)
        for name, value in x.model_dump(exclude={"level"}).items():
            setattr(lv, name, value)
    for lv in existing.values():
        await session.delete(lv)
    await _commit(session)
    return list(await session.scalars(select(DunningLevel).order_by(DunningLevel.level)))


@router.get("/base-rates", response_model=list[BaseRateOut], dependencies=READ)
async def get_base_rates(session: core_api.Session) -> list[BaseRate]:
    found = await dunning.base_rates(session)
    await _commit(session)
    return found


@router.post("/base-rates", response_model=BaseRateOut, status_code=201, dependencies=DUNNING)
async def add_base_rate(data: BaseRateIn, session: core_api.Session) -> BaseRate:
    """Neuer Basiszinssatz ab einem Datum (Bundesbank gibt ihn zum 1.1. und 1.7. bekannt)."""
    await dunning.base_rates(session)
    rate = BaseRate(valid_from=data.valid_from, rate=data.rate)
    session.add(rate)
    await _commit(session)
    return rate


@router.delete("/base-rates/{rate_id}", status_code=204, dependencies=DUNNING)
async def delete_base_rate(rate_id: uuid.UUID, session: core_api.Session) -> Response:
    """Satz löschen (z. B. Tippfehler); ausgestellte Mahnungen behalten ihre Zinsen."""
    rate = await session.get(BaseRate, rate_id)
    if rate is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Basiszinssatz nicht gefunden")
    await session.delete(rate)
    await _commit(session)
    return Response(status_code=204)
