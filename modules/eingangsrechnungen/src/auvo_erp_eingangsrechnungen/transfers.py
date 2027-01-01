"""Überweisung vorbereiten (seit 0.56): GiroCode (EPC-QR) für einen oder mehrere offene Belege
eines Lieferanten, zum Scannen in der Banking-App.

- Betrag: offener Betrag der Rechnungen, abzüglich Skonto, solange die Frist läuft (je Beleg
  abschaltbar), abzüglich angehakter offener Gutschriften desselben Lieferanten.
- IBAN: Bankverbindung aus dem Lieferantenstamm; weicht die IBAN auf einem Beleg davon ab,
  gibt es eine Warnung (gefälschte Rechnungen). Ohne Stamm die IBAN laut Beleg.
- Verwendungszweck: Zahlungsreferenz bzw. Rechnungsnummer des Lieferanten, damit das Modul Bank
  den Ausgang später den Belegen zuordnet; höchstens 140 Zeichen (EPC).
- Beim Anzeigen des QR-Codes entsteht ein Vermerk (`ei_transfers`), keine Zahlung.
"""

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from auvo_erp import core_api
from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import sepa, service
from .models import PurchaseInvoice, PurchaseTransfer, PurchaseTransferItem
from .schemas import (
    BatchIn,
    BatchOut,
    OpenTransferGroup,
    OpenTransferItem,
    SepaIn,
    TransferAccount,
    TransferIn,
    TransferLine,
    TransferNote,
    TransferOut,
    TransferPreview,
)

READ = [core_api.require("eingangsrechnungen.read")]
PAY = [core_api.require("eingangsrechnungen.pay")]
MAX_TEXT = 140

router = APIRouter(tags=["Eingangsrechnungen"])


def _label(inv: PurchaseInvoice) -> str:
    return inv.supplier_number or inv.number or "Entwurf"


def _reference(inv: PurchaseInvoice) -> str:
    return inv.payment_reference or inv.supplier_number or inv.number or ""


def skonto_possible(inv: PurchaseInvoice) -> Decimal | None:
    """Möglicher Skonto-Abzug heute: Rechnung, Frist läuft, Abzug kleiner als offen."""
    if inv.kind != "invoice" or inv.status not in service.OPEN:
        return None
    until = service.skonto_until(inv)
    amount = service.skonto_amount(inv)
    if until is None or amount is None or until < service.today() or amount <= 0:
        return None
    if amount >= service.open_amount(inv):
        return None
    return amount


def reference_text(invoices: list[PurchaseInvoice], credits: list[PurchaseInvoice], skonto: bool):
    """Verwendungszweck; gekürzt auf 140 Zeichen (zweiter Wert: wurde gekürzt)."""
    refs = [_reference(i) for i in invoices]
    if len(invoices) == 1 and invoices[0].payment_reference:
        parts = [refs[0]]
    else:
        parts = [("Rechnung " if len(refs) == 1 else "Rechnungen ") + ", ".join(refs)]
    if credits:
        word = "Gutschrift " if len(credits) == 1 else "Gutschriften "
        parts.append("abzgl. " + word + ", ".join(_reference(c) for c in credits))
    if skonto:
        parts.append("abzgl. Skonto")
    text = " ".join(parts)
    if len(text) <= MAX_TEXT:
        return text, False
    return text[: MAX_TEXT - 1].rstrip(" ,") + "…", True


async def notes_for(
    session: AsyncSession, invoice_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[TransferNote]]:
    """Vermerke „Überweisung vorbereitet“ je Beleg, neueste zuerst."""
    if not invoice_ids:
        return {}
    rows = (
        await session.execute(
            select(PurchaseTransferItem, PurchaseTransfer)
            .join(PurchaseTransfer, PurchaseTransfer.id == PurchaseTransferItem.transfer_id)
            .where(PurchaseTransferItem.invoice_id.in_(invoice_ids))
            .order_by(PurchaseTransfer.created_at.desc())
        )
    ).all()
    names = await core_api.user_names(session, [t.created_by for _, t in rows if t.created_by])
    out: dict[uuid.UUID, list[TransferNote]] = defaultdict(list)
    for item, transfer in rows:
        out[item.invoice_id].append(
            TransferNote(
                transfer_id=transfer.id,
                created_at=transfer.created_at,
                created_by=names.get(transfer.created_by) if transfer.created_by else None,
                amount=item.amount,
                order_state=transfer.order_state,
            )
        )
    return out


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


async def _invoices(session: AsyncSession, data: TransferIn) -> list[PurchaseInvoice]:
    ids = [i.invoice_id for i in data.items]
    if len(set(ids)) != len(ids):
        raise _conflict("Ein Beleg ist doppelt ausgewählt")
    rows = (
        (await session.execute(select(PurchaseInvoice).where(PurchaseInvoice.id.in_(ids))))
        .scalars()
        .all()
    )
    by_id = {r.id: r for r in rows}
    invoices = []
    for i in ids:
        inv = by_id.get(i)
        if inv is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Beleg nicht gefunden")
        if inv.status not in service.OPEN:
            raise _conflict(f"Beleg {_label(inv)} ist nicht offen")
        if inv.paid_with is not None:
            raise _conflict(f"Beleg {_label(inv)} ist ein Kleinbeleg und schon bezahlt")
        invoices.append(inv)
    first = invoices[0]
    if first.party_id is None:
        if len(invoices) > 1:
            raise _conflict(
                "Sammelüberweisung nur an Lieferanten aus dem Stamm: Lieferant am Beleg zuordnen"
            )
    elif any(inv.party_id != first.party_id for inv in invoices):
        raise _conflict("Eine Sammelüberweisung geht nur an einen Lieferanten")
    return invoices


async def preview(session: AsyncSession, data: TransferIn) -> TransferPreview:
    invoices = await _invoices(session, data)
    skonto_wanted = {i.invoice_id: i.skonto for i in data.items}
    first = invoices[0]
    party = await core_api.get_party(session, first.party_id) if first.party_id else None
    notes = await notes_for(session, [inv.id for inv in invoices])
    errors: list[str] = []
    warnings: list[str] = []

    lines: list[TransferLine] = []
    with_skonto = False
    for inv in invoices:
        open_amount = service.open_amount(inv)
        possible = skonto_possible(inv)
        skonto = possible if possible is not None and skonto_wanted[inv.id] else Decimal(0)
        with_skonto = with_skonto or skonto > 0
        amount = -open_amount if inv.kind == "credit_note" else open_amount - skonto
        lines.append(
            TransferLine(
                invoice_id=inv.id,
                number=inv.number,
                kind=inv.kind,
                supplier_number=inv.supplier_number,
                reference=_reference(inv),
                open_amount=open_amount,
                skonto_until=service.skonto_until(inv) if inv.skonto_percent else None,
                skonto_possible=possible,
                skonto=skonto,
                amount=amount,
                iban=inv.iban,
                prepared=notes.get(inv.id, []),
            )
        )
        sent = {n.order_state for n in notes.get(inv.id, [])}
        if "pending" in sent:
            errors.append(
                f"Eine Überweisung für {_label(inv)} liegt schon bei der Bank oder ist unklar: "
                "erst unter „Zuletzt vorbereitet“ klären"
            )
        elif "accepted" in sent:
            warnings.append(
                f"{_label(inv)} wurde schon über FinTS überwiesen. Vor einer zweiten Überweisung "
                "den Kontoauszug prüfen"
            )
        for note in notes.get(inv.id, []):
            who = f" von {note.created_by}" if note.created_by else ""
            day = core_api.format_date(note.created_at.astimezone().date())
            warnings.append(
                f"Für {_label(inv)} wurde am {day}{who} schon eine Überweisung vorbereitet"
            )
            break

    total = sum((ln.amount for ln in lines), Decimal(0))
    bills = [inv for inv in invoices if inv.kind == "invoice"]
    credits = [inv for inv in invoices if inv.kind == "credit_note"]
    if not bills:
        errors.append(
            "Mindestens eine Rechnung auswählen (Gutschriften allein überweist man nicht)"
        )
    elif total <= 0:
        errors.append("Die Gutschriften sind höher als die Rechnungen")
    if credits:
        warnings.append(
            "Nach dem Überweisen die Gutschrift mit einer Rechnung verrechnen, damit die Beträge "
            "aufgehen (Rechnung → Zahlungen → Verrechnen)"
        )

    # Bankverbindung: Stamm vor Beleg
    accounts = [
        TransferAccount(id=a.id, iban=a.iban, bic=a.bic, holder=a.holder)
        for a in (party.bank_accounts if party else ())
    ]
    account = None
    if accounts:
        account = next((a for a in accounts if a.id == data.bank_account_id), accounts[0])
        if data.bank_account_id is not None and account.id != data.bank_account_id:
            raise _conflict("Bankverbindung gehört nicht zum Lieferanten")
    iban = account.iban if account else None
    bic = account.bic if account else None
    doc_ibans = {core_api.normalize_iban(inv.iban): inv for inv in invoices if inv.iban}
    iban_source = "party" if iban else None
    iban_invoice = None
    if iban is None:
        if len(doc_ibans) > 1:
            errors.append(
                "Die Belege nennen verschiedene IBANs: einzeln überweisen oder die "
                "Bankverbindung beim Lieferanten eintragen"
            )
        elif doc_ibans:
            iban, iban_invoice = next(iter(doc_ibans.items()))
            iban_source = "invoice"
            if party is not None:
                warnings.append(
                    "IBAN nur laut Beleg, beim Lieferanten ist keine Bankverbindung hinterlegt"
                )
        else:
            errors.append(
                "Keine IBAN: Bankverbindung beim Lieferanten oder IBAN am Beleg eintragen"
            )
    else:
        for doc_iban, inv in doc_ibans.items():
            if doc_iban != iban:
                warnings.append(
                    f"Die IBAN auf {_label(inv)} ({core_api.format_iban(doc_iban)}) weicht von "
                    "der Bankverbindung des Lieferanten ab. Vor dem Überweisen beim Lieferanten "
                    "nachfragen (Vorsicht vor gefälschten Rechnungen)"
                )
    if iban is not None and not core_api.iban_valid(iban):
        errors.append(f"IBAN {core_api.format_iban(iban)} ist ungültig")

    text, shortened = reference_text(bills, credits, with_skonto)
    if shortened:
        warnings.append(
            "Der Verwendungszweck war länger als 140 Zeichen und ist gekürzt: weniger Belege "
            "auf einmal überweisen, damit die Bank alle zuordnen kann"
        )
    recipient = (account.holder if account and account.holder else None) or (
        party.display_name if party else first.supplier_name or ""
    )
    return TransferPreview(
        party_id=first.party_id,
        recipient=recipient[:70],
        iban=iban,
        bic=bic,
        amount=total,
        reference=text,
        lines=lines,
        accounts=accounts,
        bank_account_id=account.id if account else None,
        iban_source=iban_source,
        iban_invoice_id=iban_invoice.id if iban_invoice else None,
        errors=errors,
        warnings=warnings,
    )


def _qr(t: PurchaseTransfer) -> str:
    return core_api.girocode_svg(
        name=t.recipient, iban=t.iban, amount=t.amount, text=t.reference, bic=t.bic
    )


async def _transfer_out(
    session: AsyncSession, transfers: list[PurchaseTransfer], with_qr: bool = False
) -> list[TransferOut]:
    names = await core_api.user_names(session, [t.created_by for t in transfers if t.created_by])
    invoice_ids = {i.invoice_id for t in transfers for i in t.items}
    numbers: dict[uuid.UUID, str] = {}
    if invoice_ids:
        rows = await session.execute(
            select(PurchaseInvoice).where(PurchaseInvoice.id.in_(invoice_ids))
        )
        numbers = {inv.id: _label(inv) for inv in rows.scalars()}
    return [
        TransferOut(
            id=t.id,
            party_id=t.party_id,
            recipient=t.recipient,
            iban=t.iban,
            bic=t.bic,
            amount=t.amount,
            reference=t.reference,
            created_at=t.created_at,
            created_by=names.get(t.created_by) if t.created_by else None,
            invoices=[numbers.get(i.invoice_id, "") for i in t.items],
            sepa_msg_id=t.sepa_msg_id,
            execution_date=t.execution_date,
            batch_id=t.batch_id,
            order_state=t.order_state,
            qr=_qr(t) if with_qr and t.order_state is None else None,
        )
        for t in transfers
    ]


# ---------- API ----------


@router.get("/transfers/open", response_model=list[OpenTransferGroup], dependencies=READ)
async def open_transfers(session: core_api.Session) -> list[OpenTransferGroup]:
    """Offene Rechnungen und Gutschriften, gruppiert nach Lieferant, dringendste zuerst."""
    rows = (
        (
            await session.execute(
                select(PurchaseInvoice).where(
                    PurchaseInvoice.status.in_(service.OPEN), PurchaseInvoice.paid_with.is_(None)
                )
            )
        )
        .scalars()
        .all()
    )
    notes = await notes_for(session, [r.id for r in rows])
    groups: dict[object, list[PurchaseInvoice]] = defaultdict(list)
    for inv in rows:
        groups[inv.party_id or inv.id].append(inv)
    out: list[OpenTransferGroup] = []
    for invoices in groups.values():
        party = None
        if invoices[0].party_id is not None:
            party = await core_api.get_party(session, invoices[0].party_id)
        invoices.sort(key=lambda i: (i.kind != "invoice", i.due_date or i.invoice_date or date.max))
        total = sum(
            (
                -service.open_amount(i) if i.kind == "credit_note" else service.open_amount(i)
                for i in invoices
            ),
            Decimal(0),
        )
        out.append(
            OpenTransferGroup(
                party_id=invoices[0].party_id,
                supplier=party.display_name if party else invoices[0].supplier_name or "",
                has_account=bool(party and party.bank_accounts),
                total=total,
                invoices=[
                    OpenTransferItem(
                        id=i.id,
                        number=i.number,
                        kind=i.kind,
                        supplier_number=i.supplier_number,
                        invoice_date=i.invoice_date,
                        due_date=i.due_date,
                        open_amount=service.open_amount(i),
                        skonto_until=service.skonto_until(i) if i.skonto_percent else None,
                        skonto_possible=skonto_possible(i),
                        overdue=service.is_overdue(i),
                        iban=i.iban,
                        prepared=notes.get(i.id, []),
                    )
                    for i in invoices
                ],
            )
        )

    def urgency(g: OpenTransferGroup):
        dates = [
            d
            for i in g.invoices
            if i.kind == "invoice"
            for d in (i.skonto_until if i.skonto_possible else None, i.due_date)
            if d is not None
        ]
        return (min(dates) if dates else date.max, g.supplier.lower())

    out.sort(key=urgency)
    return out


@router.post("/transfers/preview", response_model=TransferPreview, dependencies=READ)
async def transfer_preview(data: TransferIn, session: core_api.Session) -> TransferPreview:
    """Was überwiesen würde: Betrag, Empfänger, Verwendungszweck, Hinweise (ohne Vermerk)."""
    return await preview(session, data)


def _build(p: TransferPreview, user_id: uuid.UUID | None, **extra) -> PurchaseTransfer:
    assert p.iban is not None
    return PurchaseTransfer(
        id=uuid.uuid4(),
        party_id=p.party_id,
        recipient=p.recipient,
        iban=p.iban,
        bic=p.bic,
        amount=p.amount,
        reference=p.reference,
        created_by=user_id,
        items=[
            PurchaseTransferItem(invoice_id=ln.invoice_id, amount=ln.amount, skonto=ln.skonto)
            for ln in p.lines
        ],
        **extra,
    )


async def _build_all(
    session: AsyncSession,
    items: list[TransferIn],
    user_id: uuid.UUID | None,
    now: datetime,
    **extra,
) -> tuple[list[PurchaseTransfer], list[list[str]]]:
    """Vermerke für mehrere Lieferanten mit ihren Hinweisen; ein Fehler verwirft alle. Je
    Überweisung eine Mikrosekunde später: Die Reihenfolge bleibt damit fest."""
    ids = [i.invoice_id for t in items for i in t.items]
    if len(set(ids)) != len(ids):
        raise _conflict("Ein Beleg steht in mehreren Überweisungen")
    transfers, warnings = [], []
    for n, item in enumerate(items):
        p = await preview(session, item)
        if p.errors:
            raise _conflict(f"{p.recipient or 'Überweisung'}: {p.errors[0]}")
        transfers.append(
            _build(p, user_id, created_at=now + timedelta(microseconds=n), **extra),
        )
        warnings.append(p.warnings)
    return transfers, warnings


async def _debtor(session: AsyncSession) -> tuple[str, str, str | None]:
    """Auftraggeber aus den Firmendaten: Name, IBAN, BIC."""
    company = await core_api.company(session)
    if company is None or not company.iban:
        raise _conflict("Für die SEPA-Datei fehlt die eigene IBAN (System → Firmendaten)")
    if not core_api.iban_valid(company.iban):
        raise _conflict("Die eigene IBAN in den Firmendaten ist ungültig")
    return company.bank_holder or company.name, company.iban, company.bic


def _xml_response(content: bytes, msg_id: str) -> Response:
    return Response(
        content,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{msg_id}.xml"'},
    )


@router.post("/transfers/sepa", dependencies=PAY)
async def create_sepa(data: SepaIn, session: core_api.Session, auth: core_api.Auth) -> Response:
    """Überweisungen an mehrere Lieferanten vermerken und als SEPA-Datei (pain.001) liefern."""
    execution_date = data.execution_date or service.today()
    if execution_date < service.today():
        core_api.raise_errors(
            [(("body", "execution_date"), "Das Ausführungsdatum liegt in der Vergangenheit")]
        )
    name, iban, bic = await _debtor(session)
    msg_id = sepa.new_msg_id()
    now = datetime.now(UTC).replace(microsecond=0)
    transfers, _ = await _build_all(
        session,
        data.transfers,
        auth.user_id,
        now,
        sepa_msg_id=msg_id,
        execution_date=execution_date,
    )
    content = sepa.pain001(
        transfers,
        msg_id=msg_id,
        execution_date=execution_date,
        debtor_name=name,
        debtor_iban=iban,
        debtor_bic=bic,
        created_at=now,
    )
    session.add_all(transfers)
    await session.commit()
    return _xml_response(content, msg_id)


@router.get("/transfers/sepa/{msg_id}", dependencies=READ)
async def get_sepa(msg_id: str, session: core_api.Session) -> Response:
    """SEPA-Datei erneut herunterladen (gleiche Nachrichten-ID; die Bank erkennt Doppelte)."""
    rows = list(
        (
            await session.execute(
                select(PurchaseTransfer)
                .where(PurchaseTransfer.sepa_msg_id == msg_id)
                .order_by(PurchaseTransfer.created_at)
            )
        ).scalars()
    )
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "SEPA-Datei nicht gefunden")
    name, iban, bic = await _debtor(session)
    content = sepa.pain001(
        rows,
        msg_id=msg_id,
        execution_date=rows[0].execution_date or service.today(),
        debtor_name=name,
        debtor_iban=iban,
        debtor_bic=bic,
        created_at=rows[0].created_at,
    )
    return _xml_response(content, msg_id)


async def batch_transfers(session: AsyncSession, batch_id: uuid.UUID) -> list[PurchaseTransfer]:
    """Überweisungen eines Sammelauftrags in fester Reihenfolge."""
    return list(
        await session.scalars(
            select(PurchaseTransfer)
            .where(PurchaseTransfer.batch_id == batch_id)
            .order_by(PurchaseTransfer.created_at, PurchaseTransfer.id)
        )
    )


async def _batch_out(session: AsyncSession, batch_id: uuid.UUID) -> BatchOut:
    transfers = await batch_transfers(session, batch_id)
    if not transfers:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sammelauftrag nicht gefunden")
    return BatchOut(
        id=batch_id,
        amount=sum((t.amount for t in transfers), Decimal(0)),
        transfers=await _transfer_out(session, transfers),
    )


@router.post("/transfers/batches", response_model=BatchOut, status_code=201, dependencies=PAY)
async def create_batch(data: BatchIn, session: core_api.Session, auth: core_api.Auth) -> BatchOut:
    """Überweisungen an mehrere Lieferanten für einen gemeinsamen Auftrag über FinTS vermerken
    (seit 0.95). Gesendet wird im Modul Bank."""
    batch_id = uuid.uuid4()
    transfers, warnings = await _build_all(
        session, data.transfers, auth.user_id, datetime.now(UTC), batch_id=batch_id
    )
    session.add_all(transfers)
    await session.commit()
    out = await _batch_out(session, batch_id)
    for t, notes in zip(out.transfers, warnings, strict=True):
        t.warnings = notes
    return out


@router.get("/transfers/batches/{batch_id}", response_model=BatchOut, dependencies=READ)
async def get_batch(batch_id: uuid.UUID, session: core_api.Session) -> BatchOut:
    return await _batch_out(session, batch_id)


@router.delete("/transfers/batches/{batch_id}", status_code=204, dependencies=PAY)
async def delete_batch(batch_id: uuid.UUID, session: core_api.Session) -> None:
    """Alle Vermerke eines Sammelauftrags entfernen, der nicht gesendet wurde."""
    rows = list(
        await session.scalars(
            select(PurchaseTransfer)
            .where(PurchaseTransfer.batch_id == batch_id)
            .order_by(PurchaseTransfer.id)
            .with_for_update()
        )
    )
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sammelauftrag nicht gefunden")
    if any(t.order_state is not None for t in rows):
        raise _conflict("Überweisungen daraus wurden über FinTS gesendet, die Vermerke bleiben")
    for t in rows:
        await session.delete(t)
    await session.commit()


@router.post("/transfers", response_model=TransferOut, status_code=201, dependencies=PAY)
async def create_transfer(
    data: TransferIn, session: core_api.Session, auth: core_api.Auth
) -> TransferOut:
    """GiroCode erzeugen und als „vorbereitet“ vermerken."""
    p = await preview(session, data)
    if p.errors:
        raise _conflict(p.errors[0])
    transfer = _build(p, auth.user_id)
    session.add(transfer)
    await session.commit()
    await session.refresh(transfer)
    (out,) = await _transfer_out(session, [transfer], with_qr=True)
    out.warnings = p.warnings
    return out


@router.get("/transfers", response_model=list[TransferOut], dependencies=READ)
async def list_transfers(
    session: core_api.Session,
    party_id: uuid.UUID | None = None,
    limit: int = Query(20, ge=1, le=200),
) -> list[TransferOut]:
    """Zuletzt vorbereitete Überweisungen."""
    query = select(PurchaseTransfer).order_by(PurchaseTransfer.created_at.desc()).limit(limit)
    if party_id is not None:
        query = query.where(PurchaseTransfer.party_id == party_id)
    rows = list((await session.execute(query)).scalars())
    return await _transfer_out(session, rows)


async def _get(session: AsyncSession, transfer_id: uuid.UUID) -> PurchaseTransfer:
    transfer = await session.get(PurchaseTransfer, transfer_id)
    if transfer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Überweisung nicht gefunden")
    return transfer


@router.get("/transfers/{transfer_id}", response_model=TransferOut, dependencies=READ)
async def get_transfer(transfer_id: uuid.UUID, session: core_api.Session) -> TransferOut:
    """Vorbereitete Überweisung mit GiroCode (erneut anzeigen)."""
    (out,) = await _transfer_out(session, [await _get(session, transfer_id)], with_qr=True)
    return out


@router.delete("/transfers/{transfer_id}", status_code=204, dependencies=PAY)
async def delete_transfer(transfer_id: uuid.UUID, session: core_api.Session) -> None:
    """Vermerk entfernen, z. B. wenn die Überweisung nicht ausgeführt wurde."""
    transfer = await session.get(PurchaseTransfer, transfer_id, with_for_update=True)
    if transfer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Überweisung nicht gefunden")
    if transfer.order_state is not None:
        raise _conflict("Die Überweisung wurde über FinTS gesendet, der Vermerk bleibt")
    await session.delete(transfer)
    await session.commit()


# ---------- Senden über FinTS (Modul Bank, seit 0.88) ----------


class TransferError(ValueError):
    """Überweisung lässt sich nicht senden; Text auf Deutsch für die Oberfläche."""


async def orders_for_sending(
    session: AsyncSession, transfer_ids: list[uuid.UUID]
) -> list[PurchaseTransfer]:
    """Vermerke sperren und prüfen, ob sie noch zu den Belegen und zum Lieferanten passen. Beim
    Sammelauftrag (seit 0.95) alle oder keiner."""
    # erst die Belege sperren: Zwei Vermerke über denselben Beleg warten so aufeinander
    ids = (
        await session.scalars(
            select(PurchaseTransferItem.invoice_id).where(
                PurchaseTransferItem.transfer_id.in_(transfer_ids)
            )
        )
    ).all()
    if len(set(ids)) != len(ids):
        raise TransferError("Ein Beleg steht in mehreren Überweisungen")
    invoices = {
        i.id: i
        for i in await session.scalars(
            select(PurchaseInvoice)
            .where(PurchaseInvoice.id.in_(ids))
            .order_by(PurchaseInvoice.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    found = {
        t.id: t
        for t in await session.scalars(
            select(PurchaseTransfer)
            .where(PurchaseTransfer.id.in_(transfer_ids))
            .order_by(PurchaseTransfer.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    if len(found) != len(set(transfer_ids)):
        raise LookupError("Überweisung nicht gefunden")
    notes = await notes_for(session, list(ids))
    transfers = [found[i] for i in transfer_ids]
    for transfer in transfers:
        try:
            await _check_order(session, transfer, invoices, notes)
        except TransferError as exc:
            if len(transfers) == 1:
                raise
            raise TransferError(f"{transfer.recipient}: {exc}") from exc
    return transfers


async def _check_order(
    session: AsyncSession,
    transfer: PurchaseTransfer,
    invoices: dict[uuid.UUID, PurchaseInvoice],
    notes: dict[uuid.UUID, list[TransferNote]],
) -> None:
    if transfer.order_state is not None:
        raise TransferError("Diese Überweisung wurde schon gesendet")
    if transfer.sepa_msg_id is not None:
        raise TransferError("Diese Überweisung steht in einer SEPA-Datei: sonst doppelt überwiesen")
    for item in transfer.items:
        inv = invoices[item.invoice_id]
        states = {n.order_state for n in notes.get(inv.id, [])}
        # angenommen und noch ganz offen: der Kontoauszug fehlt noch
        if "pending" in states or ("accepted" in states and inv.status == "open"):
            raise TransferError(f"{_label(inv)} wurde schon über FinTS überwiesen")
        expected = -item.amount if inv.kind == "credit_note" else item.amount + item.skonto
        if inv.status not in service.OPEN or service.open_amount(inv) != expected:
            raise TransferError(f"{_label(inv)} hat sich geändert, bitte neu vorbereiten")
        if item.skonto and skonto_possible(inv) != item.skonto:
            raise TransferError(f"Skonto für {_label(inv)} gilt nicht mehr, bitte neu vorbereiten")
    if transfer.party_id is not None:
        party = await core_api.get_party(session, transfer.party_id)
        ibans = [a.iban for a in party.bank_accounts] if party else []
        if ibans and transfer.iban not in ibans:
            raise TransferError(
                "Die Bankverbindung des Lieferanten hat sich geändert, bitte neu vorbereiten"
            )
