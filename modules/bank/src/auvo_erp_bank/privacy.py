"""Auskunft und Löschung: Kontobuchungen von und an einen Kunden und Regeln zu ihm (seit 0.70).

Buchungen haben keinen Fremdschlüssel auf den Kunden; gefunden werden sie über seine IBAN und
bei PayPal über die E-Mail. Private Buchungen speichert das Modul ohne Inhalt.
"""

import uuid
from collections.abc import Sequence

from auvo_erp import core_api
from sqlalchemy import delete, func, or_, select

from .models import BankLine, BankRule, BankTransfer


async def collect(session, party_id: uuid.UUID) -> list[core_api.PrivacyItem]:
    party = await core_api.get_party(session, party_id)
    if party is None:
        return []
    emails = {
        e.lower()
        for e in (party.email, party.invoice_email, *(c.email for c in party.contacts))
        if e
    }
    lines = await session.scalars(
        select(BankLine)
        .where(
            BankLine.status != "private",
            or_(
                BankLine.counterparty_iban.in_([b.iban for b in party.bank_accounts]),
                func.lower(BankLine.counterparty_email).in_(emails),
            ),
        )
        .order_by(BankLine.booking_date)
    )
    items = [
        core_api.PrivacyItem(
            x.id,
            f"Buchung über {core_api.format_money(x.amount)} €",
            x.booking_date,
            "document",
            {
                "Name": x.counterparty_name,
                "IBAN": x.counterparty_iban,
                "E-Mail": x.counterparty_email,
                "Verwendungszweck": x.remittance,
                "Notiz": x.note,
            },
            entity_type="bank.line",
        )
        for x in lines
    ]
    transfers = await session.scalars(
        select(BankTransfer)
        .where(BankTransfer.iban.in_([b.iban for b in party.bank_accounts]))
        .order_by(BankTransfer.created_at)
    )
    items += [
        core_api.PrivacyItem(
            t.id,
            f"Überweisung über FinTS, {core_api.format_money(t.amount)} €",
            t.created_at.astimezone().date(),
            "document",
            {
                "Empfänger": t.recipient,
                "IBAN": t.iban,
                "Verwendungszweck": t.reference,
                "Name laut Empfängerprüfung": t.payee_name,
            },
            entity_type="bank.transfer",
        )
        for t in transfers
    ]
    rules = await session.scalars(select(BankRule).where(BankRule.party_id == party_id))
    items += [
        core_api.PrivacyItem(
            r.id,
            "Regel für Kontobuchungen",
            fields={"Erkannt an": r.pattern, "Notiz": r.note},
            entity_type="bank.rule",
        )
        for r in rules
    ]
    return items


async def erase(session, _party_id, items: Sequence[core_api.PrivacyItem]) -> None:
    """Regeln und Buchungen, deren Frist abgelaufen ist."""
    ids = [i.id for i in items]
    await session.execute(delete(BankRule).where(BankRule.id.in_(ids)))
    await session.execute(delete(BankLine).where(BankLine.id.in_(ids)))
    await session.execute(delete(BankTransfer).where(BankTransfer.id.in_(ids)))
