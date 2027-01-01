"""Angebote online annehmen oder ablehnen (seit 0.86), über das Modul Kundenportal (optional).

Privatpersonen sind Verbraucher: Für sie heißt der Knopf „Zahlungspflichtig bestellen“ (§ 312j BGB),
und es gibt ihn nur, wenn im Portal alle Rechtstexte hinterlegt sind. Mit der Annahme kommt der
Vertrag zustande; die Bestätigung mit Angebot und Rechtstexten geht sofort hinaus (§ 312f BGB).
"""

import uuid
from importlib.util import find_spec

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import selectinload

from . import service
from .hooks import notify
from .models import Quote, QuoteAnswer, QuoteOnline
from .schemas import AnswerOut, OnlineOut

KIND = "angebote.quote"
ENTITY = "angebote.quote"
READ = [core_api.require("angebote.read")]
WRITE = [core_api.require("angebote.write")]
WORD = {"accepted": "angenommen", "declined": "abgelehnt"}
TERMS = "Ich habe die AGB gelesen und bin damit einverstanden."

router = APIRouter(tags=["Angebote"])


def portal_installed() -> bool:
    return find_spec("auvo_erp_portal") is not None


async def _consumer(session, quote: Quote) -> bool:
    party = await core_api.get_party(session, quote.party_id)
    return party is not None and party.kind == "person"


async def readiness(session, settings, quote: Quote) -> tuple[bool, bool, list[str]]:
    """(Portal bereit, Kunde ist Verbraucher, was für Verbraucher noch fehlt)"""
    consumer = await _consumer(session, quote)
    if not portal_installed():
        return False, consumer, []
    from auvo_erp_portal import public as portal

    if not await portal.available(session, settings):
        return False, consumer, []
    return True, consumer, await portal.consumer_gaps(session, settings) if consumer else []


# ---------- ERP ----------


async def _answers(session, quote_id: uuid.UUID) -> list[QuoteAnswer]:
    return list(
        await session.scalars(
            select(QuoteAnswer)
            .where(QuoteAnswer.quote_id == quote_id)
            .order_by(QuoteAnswer.answered_at.desc())
        )
    )


async def _sent(session, quote_id: uuid.UUID) -> QuoteOnline | None:
    """Letzter Versand mit Link."""
    return await session.scalar(
        select(QuoteOnline)
        .where(QuoteOnline.quote_id == quote_id)
        .order_by(QuoteOnline.created_at.desc())
        .limit(1)
    )


async def _out(session, settings, quote: Quote) -> OnlineOut:
    ready, consumer, gaps = await readiness(session, settings, quote)
    sent = await _sent(session, quote.id)
    opened = {}
    if sent is not None and portal_installed():
        from auvo_erp_portal import public as portal

        opened = await portal.opened_at(session, KIND, [quote.id])
    return OnlineOut(
        ready=ready,
        consumer=consumer,
        gaps=gaps,
        sent_to=sent.sent_to if sent else None,
        sent_at=sent.created_at if sent else None,
        opened_at=opened.get(quote.id),
        answers=[AnswerOut.model_validate(a) for a in await _answers(session, quote.id)],
    )


async def _quote(session, quote_id: uuid.UUID) -> Quote:
    quote = await session.get(Quote, quote_id)
    if quote is None:
        raise HTTPException(404, "Angebot nicht gefunden")
    return quote


@router.get("/quotes/{quote_id}/online", response_model=OnlineOut, dependencies=READ)
async def get_online(quote_id: uuid.UUID, request: Request, session: core_api.Session) -> OnlineOut:
    quote = await _quote(session, quote_id)
    return await _out(session, request.app.state.settings, quote)


@router.post("/quotes/{quote_id}/online/withdraw", response_model=OnlineOut, dependencies=WRITE)
async def withdraw_links(
    quote_id: uuid.UUID, request: Request, session: core_api.Session
) -> OnlineOut:
    """Links in schon verschickten Mails sperren."""
    quote = await _quote(session, quote_id)
    if not portal_installed() or await _sent(session, quote.id) is None:
        raise HTTPException(409, "Zu diesem Angebot gibt es keinen Link")
    from auvo_erp_portal import public as portal

    await portal.revoke_links(session, KIND, quote.id)
    for row in await session.scalars(select(QuoteOnline).where(QuoteOnline.quote_id == quote.id)):
        await session.delete(row)
    core_api.record_event(
        session,
        action="angebote.quote.link_revoked",
        summary=f"Angebot {quote.number}: Link ins Kundenportal gesperrt",
        entity_type=ENTITY,
        entity_id=quote.id,
    )
    await session.commit()
    return await _out(session, request.app.state.settings, quote)


async def add_link(session, settings, quote: Quote, body: str, *, to: list[str], email) -> str:
    """Link für die Mail erzeugen und in den Text setzen (ohne Commit)."""
    ready, _, gaps = await readiness(session, settings, quote)
    if not ready:
        raise HTTPException(409, "Das Kundenportal ist nicht eingerichtet")
    if gaps:
        raise HTTPException(409, "Für Privatkunden fehlt noch: " + ", ".join(gaps))
    from auvo_erp_portal import public as portal

    sent_to = ", ".join(to)
    link = await portal.create_link(
        session,
        settings,
        kind=KIND,
        target_id=quote.id,
        party_id=quote.party_id,
        sent_to=sent_to,
    )
    session.add(QuoteOnline(quote_id=quote.id, sent_to=sent_to, notify_email=email))
    return (body if "{link}" in body else f"{body}\n\n{{link}}").replace("{link}", link)


async def forget_links(session, quote_ids) -> None:
    if portal_installed():
        from auvo_erp_portal import public as portal

        await portal.delete_links(session, KIND, quote_ids)


# ---------- Kundenportal ----------


def _money(value) -> str:
    return f"{core_api.format_money(value)} €"


def _custom_positions(quote: Quote) -> tuple[list[int], int]:
    """(Nummern der individuell angefertigten Positionen, Zahl aller Positionen)"""
    priced = [ln for ln in quote.lines if ln.kind in service.PRICED]
    return [i for i, ln in enumerate(priced, 1) if ln.custom_made], len(priced)


def withdrawal_hint(quote: Quote) -> str:
    custom, count = _custom_positions(quote)
    why = "Sie werden eigens für Sie nach Ihren Vorgaben angefertigt."
    if not custom:
        return "Sie können den Vertrag widerrufen. Einzelheiten stehen in der Widerrufsbelehrung."
    if len(custom) == count:
        return f"Für die Waren in diesem Angebot besteht kein Widerrufsrecht: {why}"
    numbers = ", ".join(str(i) for i in custom)
    if len(custom) == 1:
        which, why = f"Position {numbers}", why.replace("Sie werden", "Sie wird", 1)
    else:
        which = f"die Positionen {numbers}"
    return (
        f"Für {which} besteht kein Widerrufsrecht: {why} Für alle übrigen gilt die "
        "Widerrufsbelehrung."
    )


class QuoteHandler:
    """Angebot im Kundenportal (`auvo_erp_portal.public.PortalHandler`)."""

    async def _get(self, session, target_id, *, lock: bool = False) -> Quote | None:
        stmt = select(Quote).where(Quote.id == target_id).options(selectinload(Quote.lines))
        if lock:
            stmt = stmt.with_for_update(of=Quote)
        return await session.scalar(stmt.execution_options(populate_existing=True))

    async def find(self, session, reference: str) -> uuid.UUID | None:
        """Angebot nach seiner Nummer, auch „Angebot A2026…“."""
        words = reference.replace(",", " ").split()
        return await session.scalar(
            select(Quote.id).where(Quote.number.in_(words), Quote.status == "accepted").limit(1)
        )

    async def overview(self, session, party_ids, *, target_id=None):
        """Verschickte oder entschiedene Angebote, ohne ersetzte. Freigegebene, aber noch nicht
        gesendete kennt der Kunde noch nicht."""
        from auvo_erp_portal import public as portal

        stmt = select(Quote).where(
            Quote.party_id.in_(party_ids),
            Quote.pdf_file_id.is_not(None),
            or_(
                and_(Quote.status == "open", Quote.sent_at.is_not(None)),
                Quote.status.in_(tuple(WORD)),
            ),
        )
        if target_id is not None:
            stmt = stmt.where(Quote.id == target_id)
        stmt = stmt.order_by(Quote.quote_date.desc(), Quote.number.desc())
        out = []
        for q in await session.scalars(stmt.limit(portal.OVERVIEW_LIMIT)):
            todo = q.status == "open" and not service.expired(q)
            if todo:
                status = f"Offen bis {core_api.format_date(q.valid_until)}"
            else:
                status = WORD[q.status].capitalize() if q.status in WORD else "Abgelaufen"
            tone = "good" if q.status == "accepted" else "warn" if todo else "neutral"
            out.append(
                portal.PortalEntry(
                    id=q.id,
                    party_id=q.party_id,
                    group="Angebote",
                    title=f"Angebot {q.number}",
                    text=q.subject,
                    day=q.quote_date,
                    amount=_money(q.total_gross),
                    status=status,
                    tone=tone,
                    todo=todo,
                )
            )
        return out

    async def load(self, session, target_id):
        from auvo_erp_portal import public as portal

        quote = await self._get(session, target_id)
        if quote is None or quote.pdf_file_id is None:
            return None
        consumer = await _consumer(session, quote)
        kinds = {d.kind for d in await portal.legal_documents(session)}
        answer = next(iter(await _answers(session, quote.id)), None)
        if answer is not None and answer.status != quote.status:
            answer = None  # Entscheidung im ERP zurückgenommen oder geändert
        notice = None
        if quote.status == "replaced":
            notice = "Dieses Angebot ist überholt. Es gibt inzwischen ein neueres."
        elif service.expired(quote):
            day = core_api.format_date(quote.valid_until)
            notice = f"Dieses Angebot galt bis {day}. Bitte fragen Sie bei Interesse neu an."
        elif quote.status != "open" and answer is None:
            notice = f"Dieses Angebot ist bereits {WORD.get(quote.status, 'geschlossen')}."
        actions = []
        if notice is None and quote.status == "open":
            actions.append(self._accept(portal, consumer, "terms" in kinds))
            actions.append(portal.PortalAction("declined", "Ablehnen"))
        return self._item(
            portal, quote, consumer, kinds, actions, answer, notice, await _sent(session, quote.id)
        )

    def _accept(self, portal, consumer: bool, terms: bool):
        checks = (("terms", TERMS),) if terms else ()
        if not consumer:
            return portal.PortalAction("accepted", "Angebot annehmen", primary=True, checks=checks)
        return portal.PortalAction(
            "accepted",
            "Zahlungspflichtig bestellen",
            primary=True,
            open_label="Weiter zur Bestellung",
            summary=True,
            checks=checks,
        )

    def _item(self, portal, quote, consumer, kinds, actions, answer, notice, sent):
        _, rows = service.document_values(quote)
        lines = [
            portal.PortalLine(
                title=f"{r['line_pos']}. {r['line_product_label']}"
                if r["line_pos"]
                else r["line_product_label"],
                text=r["line_desc"] or None,
                quantity=f"{r['line_qty']} {r['line_unit']}".strip(),
                total=f"{r['line_price_ttc_locale']} €" if r["line_price_ttc_locale"] else "",
                note="individuell angefertigt" if consumer and ln.custom_made else None,
            )
            for ln, r in zip(quote.lines, rows["lines"], strict=True)
        ]
        if quote.discount_percent:
            totals = service.totals_of(quote)
            lines.append(
                portal.PortalLine(
                    title=f"Rabatt {core_api.format_number(quote.discount_percent)} %",
                    total=f"-{_money(abs(totals.discount_amount))}",
                )
            )
        ordered = consumer and answer is not None and answer.status == "accepted"
        result = None
        if answer is not None:
            word = "Bestellt" if ordered else WORD[answer.status].capitalize()
            result = portal.PortalResult(
                word, answer.status == "accepted", answer.name, answer.answered_at, answer.comment
            )
        return portal.PortalItem(
            title="Angebot",
            reference=" · ".join(
                x
                for x in (
                    quote.number,
                    quote.subject,
                    f"gültig bis {core_api.format_date(quote.valid_until)}",
                )
                if x
            ),
            message=quote.intro,
            files=[
                portal.PortalFile(quote.id, f"Angebot_{quote.number}.pdf", "application/pdf", 0)
            ],
            actions=actions,
            result=result,
            notice=notice,
            lines=lines,
            total=_money(quote.total_gross),
            total_note="Kein Ausweis der Umsatzsteuer (Kleinunternehmer, § 19 UStG)"
            if quote.small_business
            else "ohne Umsatzsteuer"
            if quote.tax_case
            else f"inkl. {_money(quote.total_vat)} Umsatzsteuer",
            hints=[withdrawal_hint(quote)] if consumer and (actions or ordered) else [],
            legal=("terms", "withdrawal", "warranty") if consumer else ("terms",),
            order_info=consumer,
            contract=portal.PortalContract(
                reference=f"Angebot {quote.number}",
                path=f"/angebote/{quote.id}",
                party_id=quote.party_id,
                notify_email=sent.notify_email if sent else None,
            )
            if ordered
            else None,
        )

    async def read_file(self, session, settings, target_id, file_id):
        from auvo_erp_portal import public as portal

        quote = await self._get(session, target_id)
        if quote is None or quote.pdf_file_id is None or file_id != quote.id:
            return None
        info, data = await core_api.read_file(session, settings, quote.pdf_file_id)
        return portal.PortalFile(quote.id, info.filename, "application/pdf", len(data)), data

    async def answer(
        self, session, settings, target_id, *, action, name, comment, email=None
    ) -> None:
        from auvo_erp_portal import public as portal

        quote = await self._get(session, target_id, lock=True)
        if quote is None or quote.status != "open" or service.expired(quote):
            raise ValueError("Das ist nicht mehr möglich. Bitte laden Sie die Seite neu.")
        consumer = await _consumer(session, quote)
        documents = []
        if action == "accepted":
            if consumer and await portal.consumer_gaps(session, settings):
                raise ValueError("Online ist die Annahme gerade nicht möglich.")
            documents = [
                d for d in await portal.legal_documents(session) if consumer or d.kind == "terms"
            ]
        quote.status = action
        quote.decided_at = service.now()
        answer = QuoteAnswer(
            quote_id=quote.id,
            status=action,
            name=name,
            comment=comment,
            consumer=consumer,
            total_gross=quote.total_gross,
            documents=[
                {"kind": d.kind, "filename": d.filename, "sha256": d.sha256} for d in documents
            ],
            answered_at=quote.decided_at,
        )
        session.add(answer)
        core_api.record_event(
            session,
            action=f"angebote.quote.online_{action}",
            summary=f"Angebot {quote.number} im Kundenportal {WORD[action]} von {name}",
            entity_type=ENTITY,
            entity_id=quote.id,
        )
        await notify(session, settings, quote, action)
        sent = await _sent(session, quote.id)
        try:
            # angemeldet kann der Kunde auch annehmen, wenn die Mail keinen Link hatte
            to = {x.strip() for x in sent.sent_to.split(",")} if sent else set()
            if email and email.lower() not in {x.lower() for x in to}:
                to.add(email)
            if action == "accepted" and to:
                await self._confirm(session, quote, answer, sorted(to), documents)
            await self._report(session, settings, quote, answer, sent)
        except core_api.MailNotConfigured as exc:
            # ohne Bestätigung kein Vertrag: Verbraucher müssen sie bekommen
            raise ValueError("Das hat nicht geklappt. Bitte melden Sie sich bei uns.") from exc

    async def _confirm(self, session, quote, answer, to, documents) -> None:
        company = await core_api.company(session)
        lines = [
            "Guten Tag,",
            "",
            f"vielen Dank. {answer.name} hat unser Angebot {quote.number} über "
            f"{_money(quote.total_gross)} angenommen. Damit ist der Vertrag geschlossen.",
            "",
            "Das Angebot liegt als PDF bei"
            + (", ebenso die übrigen Vertragsunterlagen." if documents else "."),
        ]
        if answer.consumer:
            lines += ["", withdrawal_hint(quote)]
        lines += ["", "Mit freundlichen Grüßen", company.name if company else ""]
        await core_api.enqueue_mail(
            session,
            purpose="offer",
            to=to,
            subject=f"Bestätigung zu Angebot {quote.number}",
            body="\n".join(lines),
            party_id=quote.party_id,
            attachments=[quote.pdf_file_id, *(d.file_id for d in documents)],
        )

    async def _report(self, session, settings, quote, answer, sent) -> None:
        notify_email = sent.notify_email if sent else None
        if not notify_email:
            company = await core_api.company(session)
            notify_email = company.email if company else None
        if not notify_email:
            return
        party = await core_api.get_party(session, quote.party_id)
        lines = [
            f"{answer.name} hat das Angebot {quote.number} {WORD[answer.status]}.",
            "",
            f"Kunde: {party.display_name if party else ''}",
            f"Betrag: {_money(quote.total_gross)}",
        ]
        if answer.comment:
            lines += ["", answer.comment]
        lines += ["", f"{settings.public_url.rstrip('/')}/angebote/{quote.id}"]
        await core_api.enqueue_mail(
            session,
            purpose="offer",
            kind="internal",
            to=[notify_email],
            subject=f"Angebot {quote.number} {WORD[answer.status]}",
            body="\n".join(lines),
        )
