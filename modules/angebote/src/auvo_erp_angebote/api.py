"""REST-API für Angebote: /api/angebote/…"""

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote as url_quote

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from . import online, service
from .hooks import notify
from .models import Quote, QuoteLine, QuoteTextBlock
from .schemas import (
    CopyIn,
    DashboardQuotes,
    ItemHit,
    OpenQuote,
    PartyQuoteSummary,
    QuoteCreate,
    QuoteList,
    QuoteListItem,
    QuoteOut,
    QuotePatch,
    SendIn,
    SettingsOut,
    StatusIn,
    TextIn,
    TextOut,
    TextPatch,
)
from .search import matches

ENTITY = "angebote.quote"
CENT = Decimal("0.01")
READ = [core_api.require("angebote.read")]
WRITE = [core_api.require("angebote.write")]

router = APIRouter(tags=["Angebote"])
router.include_router(online.router)

StatusFilter = Literal["draft", "open", "expired", "accepted", "declined", "replaced"]
Sort = Literal["date", "-date", "number", "-number", "total", "-total"]


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


async def _commit(session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        text = str(exc.orig)
        if "uq_angebote_quotes_number" in text:
            raise _conflict("Angebotsnummer ist bereits vergeben") from exc
        if "uq_angebote_texts_name" in text:
            raise _conflict("Textbaustein mit diesem Namen gibt es schon") from exc
        raise _conflict("Datenkonflikt beim Speichern") from exc


async def _load(session, quote_id: uuid.UUID, *, lock: bool = False) -> Quote:
    """lock: Der Kunde kann im Portal gleichzeitig antworten."""
    stmt = select(Quote).where(Quote.id == quote_id).options(selectinload(Quote.lines))
    if lock:
        stmt = stmt.with_for_update(of=Quote)
    quote = await session.scalar(stmt.execution_options(populate_existing=True))
    if quote is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Angebot nicht gefunden")
    return quote


def _draft_only(quote: Quote) -> None:
    if quote.status != "draft":
        raise _conflict("Freigegebene Angebote sind gesperrt; für Änderungen eine neue Version")


# ---------- Liste ----------


@router.get("/quotes", response_model=QuoteList, dependencies=READ)
async def list_quotes(
    session: core_api.Session,
    q: Annotated[str | None, Query(description="Nummer, Betreff oder Kunde")] = None,
    status_: Annotated[StatusFilter | None, Query(alias="status")] = None,
    party_id: uuid.UUID | None = None,
    sort: Sort = "-date",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> QuoteList:
    conditions = []
    today = service.today()
    if status_ == "expired":
        conditions += [Quote.status == "open", Quote.valid_until < today]
    elif status_ == "open":
        conditions += [Quote.status == "open", Quote.valid_until >= today]
    elif status_:
        conditions.append(Quote.status == status_)
    else:
        conditions.append(Quote.status != "replaced")
    if party_id:
        conditions.append(Quote.party_id == party_id)
    if q and q.strip():
        conditions.append(await matches(session, q))
    total = await session.scalar(select(func.count()).select_from(Quote).where(*conditions))
    order = {
        "date": (Quote.quote_date.asc(), Quote.created_at.asc()),
        "-date": (Quote.quote_date.desc(), Quote.created_at.desc()),
        "number": (Quote.number.asc().nulls_first(),),
        "-number": (Quote.number.desc().nulls_last(),),
        "total": (Quote.total_gross.asc(),),
        "-total": (Quote.total_gross.desc(),),
    }[sort]
    quotes = list(
        await session.scalars(
            select(Quote).where(*conditions).order_by(*order, Quote.id).limit(limit).offset(offset)
        )
    )
    names: dict[uuid.UUID, str] = {}
    for pid in {x.party_id for x in quotes}:
        party = await core_api.get_party(session, pid)
        names[pid] = party.display_name if party else ""
    items = []
    for x in quotes:
        item = QuoteListItem.model_validate(x)
        item.party_name, item.expired = names[x.party_id], service.expired(x)
        items.append(item)
    return QuoteList(items=items, total=total or 0, limit=limit, offset=offset)


async def _summary(session, *base) -> PartyQuoteSummary:
    """Offene und abgelaufene Angebote, Annahmen der letzten 12 Monate; `base` schränkt ein
    (z. B. auf einen Kunden)."""
    today = service.today()
    since = today - timedelta(days=365)
    # entschieden am (ohne Datum, z. B. übernommen: Angebotsdatum)
    decided = func.coalesce(func.date(Quote.decided_at), Quote.quote_date) >= since

    async def sums(*conditions) -> tuple[int, Decimal]:
        count, net = (
            await session.execute(
                select(func.count(), func.coalesce(func.sum(Quote.total_net), 0)).where(
                    *base, *conditions
                )
            )
        ).one()
        return count, Decimal(net).quantize(CENT)

    open_count, open_net = await sums(Quote.status == "open", Quote.valid_until >= today)
    expired_count, _ = await sums(Quote.status == "open", Quote.valid_until < today)
    accepted_count, accepted_net = await sums(Quote.status == "accepted", decided)
    declined_count, _ = await sums(Quote.status == "declined", decided)
    return PartyQuoteSummary(
        open_count=open_count,
        open_net=open_net,
        expired_count=expired_count,
        since=since,
        accepted_count=accepted_count,
        accepted_net=accepted_net,
        declined_count=declined_count,
    )


@router.get("/parties/{party_id}/summary", response_model=PartyQuoteSummary, dependencies=READ)
async def party_summary(party_id: uuid.UUID, session: core_api.Session) -> PartyQuoteSummary:
    """Offene und abgelaufene Angebote, Annahmen der letzten 12 Monate (Kundenakte)."""
    if await core_api.get_party(session, party_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kunde nicht gefunden")
    return await _summary(session, Quote.party_id == party_id)


@router.get("/dashboard", response_model=DashboardQuotes, dependencies=READ)
async def dashboard(
    session: core_api.Session,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
    include_expired: bool = True,
) -> DashboardQuotes:
    """Widget „Offene Angebote“ (seit 0.5): Summen wie in der Kundenakte über alle Kunden,
    dazu offene Angebote, die zuerst ablaufen (abgelaufene davor)."""
    today = service.today()
    conditions = [Quote.status == "open"]
    if not include_expired:
        conditions.append(Quote.valid_until >= today)
    quotes = list(
        await session.scalars(
            select(Quote)
            .where(*conditions)
            .order_by(Quote.valid_until, Quote.number.nulls_last(), Quote.id)
            .limit(limit)
        )
    )
    names: dict[uuid.UUID, str] = {}
    for pid in {x.party_id for x in quotes}:
        party = await core_api.get_party(session, pid)
        names[pid] = party.display_name if party else ""
    return DashboardQuotes(
        **(await _summary(session)).model_dump(),
        items=[
            OpenQuote(
                id=x.id,
                number=x.number,
                party_id=x.party_id,
                party_name=names[x.party_id],
                subject=x.subject,
                total_net=x.total_net,
                valid_until=x.valid_until,
                days_left=(x.valid_until - today).days,
            )
            for x in quotes
        ],
    )


# ---------- Anlegen und Bearbeiten (Entwürfe) ----------


@router.post("/quotes", response_model=QuoteOut, status_code=201, dependencies=WRITE)
async def create_quote(
    data: QuoteCreate, request: Request, session: core_api.Session, auth: core_api.Auth
) -> QuoteOut:
    party = await service.check_party(session, data.party_id, data.contact_id)
    custom = await core_api.check_custom_fields(session, ENTITY, data.custom, creating=True)
    settings = await service.get_settings(session, request.app.state.settings)
    quote_date = data.quote_date or service.today()
    quote = Quote(
        party_id=data.party_id,
        contact_id=data.contact_id,
        quote_date=quote_date,
        valid_until=data.valid_until
        or service.default_valid_until(quote_date, settings.validity_days),
        subject=data.subject,
        intro=data.intro,
        closing=data.closing,
        discount_percent=data.discount_percent,
        tax_case=data.tax_case,
        tax_reason=data.tax_reason,
        notes=data.notes,
        custom=custom,
        created_by=auth.user_id,
        status="draft",
        version=1,
    )
    if "tax_case" not in data.model_fields_set and party.reverse_charge:
        quote.tax_case = "reverse"
    quote.lines = await service.build_lines(session, data.lines)
    _check_dates(quote)
    await service.recalc(session, quote)
    session.add(quote)
    await _commit(session)
    return await service.quote_out(session, await _load(session, quote.id))


def _check_dates(quote: Quote) -> None:
    if quote.valid_until < quote.quote_date:
        core_api.raise_errors([(("body", "valid_until"), "Liegt vor dem Angebotsdatum")])


@router.get("/quotes/{quote_id}", response_model=QuoteOut, dependencies=READ)
async def get_quote(quote_id: uuid.UUID, session: core_api.Session) -> QuoteOut:
    return await service.quote_out(session, await _load(session, quote_id))


@router.patch("/quotes/{quote_id}", response_model=QuoteOut, dependencies=WRITE)
async def update_quote(
    quote_id: uuid.UUID, data: QuotePatch, session: core_api.Session
) -> QuoteOut:
    quote = await _load(session, quote_id)
    changes = data.model_dump(exclude_unset=True)
    if set(changes) - {"notes"}:
        _draft_only(quote)  # Notizen bleiben auch nach der Freigabe änderbar
    for key in ("party_id", "quote_date", "valid_until", "discount_percent"):
        if key in changes and changes[key] is None:
            core_api.raise_errors([(("body", key), "Darf nicht leer sein")])
    if "party_id" in changes or "contact_id" in changes:
        party_id = changes.get("party_id", quote.party_id)
        contact_id = changes["contact_id"] if "contact_id" in changes else quote.contact_id
        if "party_id" in changes and "contact_id" not in changes and party_id != quote.party_id:
            contact_id = changes["contact_id"] = None
        await service.check_party(session, party_id, contact_id)
    if (custom := changes.pop("custom", None)) is not None:
        quote.custom = await core_api.check_custom_fields(
            session, ENTITY, custom, quote.custom, creating=False
        )
    if changes.pop("lines", None) is not None:
        quote.lines = await service.build_lines(session, data.lines or [])
    for key, value in changes.items():
        setattr(quote, key, value)
    _check_dates(quote)
    if quote.status == "draft":
        await service.recalc(session, quote)
    await _commit(session)
    return await service.quote_out(session, await _load(session, quote_id))


@router.delete("/quotes/{quote_id}", status_code=204, dependencies=WRITE)
async def delete_quote(quote_id: uuid.UUID, session: core_api.Session) -> Response:
    """Nur Entwürfe (sie haben noch keine Nummer)."""
    quote = await _load(session, quote_id)
    _draft_only(quote)
    await session.delete(quote)
    await _commit(session)
    return Response(status_code=204)


# ---------- Freigabe, Status, Versionen ----------


async def _finalize(session, request: Request, quote: Quote, user_id: uuid.UUID) -> None:
    """Nummer vergeben, PDF erzeugen und speichern, sperren; Vorgänger gilt als ersetzt."""
    _draft_only(quote)
    if not any(line.kind in ("item", "free") for line in quote.lines):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Angebot ohne Positionen")
    await service.recalc(session, quote)
    quote.number = await service.next_number(session, quote)
    try:
        pdf = await service.render_pdf(session, request.app.state.settings, quote, user_id)
    except (core_api.DocumentError, core_api.PdfError) as exc:
        await session.rollback()  # gibt die Nummer zurück
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    stored = await core_api.save_file(
        session,
        request.app.state.settings,
        filename=f"Angebot_{quote.number}.pdf",
        data=pdf,
        content_type="application/pdf",
        created_by=user_id,
    )
    quote.pdf_file_id = stored.id
    quote.status = "open"
    quote.finalized_at = service.now()
    if quote.replaces_id is not None:
        previous = await session.get(
            Quote, quote.replaces_id, with_for_update=True, populate_existing=True
        )
        if previous is not None and previous.status == "accepted":
            await session.rollback()
            raise _conflict("Der Kunde hat die vorige Version inzwischen angenommen")
        if previous is not None and previous.status in ("open", "declined"):
            previous.status = "replaced"
            await notify(session, request.app.state.settings, previous, "replaced")
    core_api.record_event(
        session,
        action="angebote.quote.finalized",
        summary=f"Angebot {quote.number} freigegeben",
        entity_type=ENTITY,
        entity_id=quote.id,
    )


@router.post("/quotes/{quote_id}/finalize", response_model=QuoteOut, dependencies=WRITE)
async def finalize_quote(
    quote_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> QuoteOut:
    quote = await _load(session, quote_id)
    await _finalize(session, request, quote, auth.user_id)
    await _commit(session)
    return await service.quote_out(session, await _load(session, quote_id))


@router.post("/quotes/{quote_id}/status", response_model=QuoteOut, dependencies=WRITE)
async def set_status(
    quote_id: uuid.UUID, data: StatusIn, request: Request, session: core_api.Session
) -> QuoteOut:
    """Angenommen oder abgelehnt (auch nach Ablauf); „open“ nimmt die Entscheidung zurück."""
    quote = await _load(session, quote_id, lock=True)
    allowed = {"accepted": {"open", "declined"}, "declined": {"open", "accepted"}}
    allowed["open"] = {"accepted", "declined"}
    if quote.status not in allowed[data.status]:
        raise _conflict("Status lässt sich so nicht ändern")
    quote.status = data.status
    quote.decided_at = None if data.status == "open" else service.now()
    event = "reopened" if data.status == "open" else data.status
    await notify(session, request.app.state.settings, quote, event)
    await _commit(session)
    return await service.quote_out(session, await _load(session, quote_id))


def _copy(quote: Quote, **overrides) -> Quote:
    fields = {
        k: getattr(quote, k)
        for k in (
            "party_id",
            "contact_id",
            "subject",
            "intro",
            "closing",
            "discount_percent",
            "tax_case",
            "tax_reason",
            "notes",
            "custom",
        )
    }
    copy = Quote(**(fields | overrides), status="draft")
    copy.lines = [
        QuoteLine(
            **{
                k: getattr(line, k)
                for k in (
                    "position",
                    "kind",
                    "item_id",
                    "item_number",
                    "name",
                    "description",
                    "quantity",
                    "unit",
                    "unit_price_gross",
                    "price_manual",
                    "discount_percent",
                    "tax_rate",
                    "is_service",
                    "custom_made",
                    "total_gross",
                )
            }
        )
        for line in quote.lines
    ]
    return copy


async def _dates(session, request: Request) -> dict:
    settings = await service.get_settings(session, request.app.state.settings)
    today = service.today()
    return {
        "quote_date": today,
        "valid_until": service.default_valid_until(today, settings.validity_days),
    }


@router.post(
    "/quotes/{quote_id}/new-version", response_model=QuoteOut, status_code=201, dependencies=WRITE
)
async def new_version(
    quote_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> QuoteOut:
    """Änderbare Kopie eines freigegebenen Angebots; bei Freigabe ersetzt sie das alte."""
    quote = await _load(session, quote_id)
    if quote.status not in ("open", "declined"):
        raise _conflict("Neue Version nur von freigegebenen oder abgelehnten Angeboten")
    if await session.scalar(select(Quote.id).where(Quote.replaces_id == quote.id)):
        raise _conflict("Zu diesem Angebot gibt es schon eine neue Version")
    copy = _copy(
        quote,
        replaces_id=quote.id,
        version=quote.version + 1,
        created_by=auth.user_id,
        **await _dates(session, request),
    )
    await service.recalc(session, copy)
    session.add(copy)
    await _commit(session)
    return await service.quote_out(session, await _load(session, copy.id))


@router.post(
    "/quotes/{quote_id}/copy", response_model=QuoteOut, status_code=201, dependencies=WRITE
)
async def copy_quote(
    quote_id: uuid.UUID,
    data: CopyIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> QuoteOut:
    """Als neues Angebot kopieren (Entwurf, Version 1), wahlweise für einen anderen Kunden.
    Preise aus Artikeln werden neu ermittelt."""
    quote = await _load(session, quote_id)
    overrides: dict = {"version": 1, "created_by": auth.user_id, **await _dates(session, request)}
    if data.party_id and data.party_id != quote.party_id:
        party = await service.check_party(session, data.party_id, None)
        overrides |= {
            "party_id": data.party_id,
            "contact_id": None,
            "tax_case": "reverse" if party.reverse_charge else None,
            "tax_reason": None,
        }
    copy = _copy(quote, **overrides)
    auto = [(line, line.item_id) for line in copy.lines if not line.price_manual and line.item_id]
    if auto:
        try:
            prices = await artikel.line_prices(session, [(i, ln.quantity) for ln, i in auto])
        except LookupError:
            prices = [ln.unit_price_gross for ln, _ in auto]  # Artikel gelöscht: alter Preis
        for (line, _), price in zip(auto, prices, strict=True):
            line.unit_price_gross = price
    await service.recalc(session, copy)
    session.add(copy)
    await _commit(session)
    return await service.quote_out(session, await _load(session, copy.id))


# ---------- PDF und Versand ----------


def _pdf_response(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{url_quote(filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/quotes/{quote_id}/pdf", dependencies=READ)
async def get_pdf(
    quote_id: uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
) -> Response:
    """Freigegeben: das gespeicherte PDF; Entwurf: Vorschau mit „Entwurf“ als Nummer."""
    quote = await _load(session, quote_id)
    if quote.pdf_file_id is not None:
        info, data = await core_api.read_file(
            session, request.app.state.settings, quote.pdf_file_id
        )
        return _pdf_response(data, info.filename)
    await service.recalc(session, quote)
    try:
        data = await service.render_pdf(session, request.app.state.settings, quote, auth.user_id)
    except (core_api.DocumentError, core_api.PdfError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    finally:
        await session.rollback()  # Vorschau ändert nichts
    return _pdf_response(data, "Angebot_Entwurf.pdf")


@router.post("/quotes/{quote_id}/send", response_model=QuoteOut, dependencies=WRITE)
async def send_quote(
    quote_id: uuid.UUID,
    data: SendIn,
    request: Request,
    session: core_api.Session,
    auth: core_api.Auth,
) -> QuoteOut:
    """Per Mail (Konto „Angebote“) mit dem PDF als Anhang; ein Entwurf wird dabei freigegeben."""
    quote = await _load(session, quote_id)
    if quote.status == "draft":
        await _finalize(session, request, quote, auth.user_id)
    elif quote.status not in ("open", "accepted"):
        raise _conflict("Nur freigegebene Angebote können versendet werden")
    assert quote.pdf_file_id is not None
    body = data.body
    if data.online:
        to = [str(x) for x in data.to]
        body = await online.add_link(
            session, request.app.state.settings, quote, body, to=to, email=auth.email
        )
    try:
        await core_api.enqueue_mail(
            session,
            purpose="offer",
            to=[str(x) for x in data.to],
            cc=[str(x) for x in data.cc],
            bcc=[auth.email] if data.bcc_me else [],
            subject=data.subject,
            body=body,
            party_id=quote.party_id,
            created_by=auth.user_id,
            attachments=[quote.pdf_file_id],
        )
    except core_api.MailNotConfigured as exc:
        await session.rollback()
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Kein Mailkonto eingerichtet (System → E-Mail, Zweck „Angebote“ oder „Allgemein“)",
        ) from exc
    quote.sent_at = service.now()
    await notify(session, request.app.state.settings, quote, "sent")
    core_api.record_event(
        session,
        action="angebote.quote.sent",
        summary=f"Angebot {quote.number} an {', '.join(str(x) for x in data.to)} gesendet",
        entity_type=ENTITY,
        entity_id=quote.id,
    )
    await _commit(session)
    return await service.quote_out(session, await _load(session, quote_id))


# ---------- Artikelauswahl ----------


@router.get("/items", response_model=list[ItemHit], dependencies=READ)
async def search_items(
    session: core_api.Session, q: str = "", limit: Annotated[int, Query(ge=1, le=50)] = 20
) -> list[ItemHit]:
    """Artikel und Varianten für Positionen (ohne Grundartikel mit Varianten, ohne archivierte)."""
    return [
        ItemHit(
            id=i.id,
            number=i.number,
            name=i.display_name,
            description=i.description,
            unit=i.unit,
            unit_label=i.unit_label,
            tax_rate=i.tax_rate,
            price_gross=i.price_gross,
        )
        for i in await artikel.search_items(session, q, limit=limit)
    ]


# ---------- Textbausteine ----------


@router.get("/texts", response_model=list[TextOut], dependencies=READ)
async def list_texts(session: core_api.Session, archived: bool = False) -> list[QuoteTextBlock]:
    stmt = select(QuoteTextBlock).order_by(QuoteTextBlock.kind, QuoteTextBlock.name)
    if not archived:
        stmt = stmt.where(QuoteTextBlock.archived_at.is_(None))
    return list(await session.scalars(stmt))


@router.post("/texts", response_model=TextOut, status_code=201, dependencies=WRITE)
async def create_text(data: TextIn, session: core_api.Session) -> QuoteTextBlock:
    block = QuoteTextBlock(**data.model_dump())
    session.add(block)
    await _commit(session)
    return block


@router.patch("/texts/{text_id}", response_model=TextOut, dependencies=WRITE)
async def update_text(
    text_id: uuid.UUID, data: TextPatch, session: core_api.Session
) -> QuoteTextBlock:
    block = await session.get(QuoteTextBlock, text_id)
    if block is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Textbaustein nicht gefunden")
    changes = data.model_dump(exclude_unset=True)
    if (archived := changes.pop("archived", None)) is not None:
        block.archived_at = service.now() if archived else None
    for key, value in changes.items():
        if value is not None:
            setattr(block, key, value)
    await _commit(session)
    await session.refresh(block)
    return block


# ---------- Einstellungen ----------


@router.get("/settings", response_model=SettingsOut, dependencies=READ)
async def get_settings(request: Request, session: core_api.Session) -> SettingsOut:
    """Werte für das Formular; ändern unter Einstellungen → Module → Angebote (seit 0.6)."""
    settings = await service.get_settings(session, request.app.state.settings)
    return SettingsOut(
        validity_days=settings.validity_days,
        small_business=await service.is_small_business(session),
    )
