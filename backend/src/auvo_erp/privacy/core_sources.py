"""Kundendaten des Kerns: Stammdaten, gesendete Mails und Briefe."""

import uuid
from collections.abc import Sequence

from sqlalchemy import Text, and_, cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..documents.service import format_date
from ..files.models import StoredFile
from ..letters.models import Letter
from ..mail.models import MailAttachment, OutboxMail
from ..parties.models import Party
from .sources import PrivacyFile, PrivacyItem, PrivacySource, register_source

_KINDS = {"company": "Firma", "sole_trader": "Einzelunternehmen", "person": "Privatperson"}
_ADDRESSES = {"billing": "Rechnungsadresse", "shipping": "Lieferadresse", "postal": "Postanschrift"}


def filled(**values) -> dict[str, str]:
    """Nur belegte Angaben; Unterstrich im Namen steht für ein Leerzeichen."""
    return {k.replace("_", " "): str(v) for k, v in values.items() if v not in (None, "", [], {})}


async def load_party(session: AsyncSession, party_id: uuid.UUID) -> Party | None:
    return await session.scalar(
        select(Party)
        .where(Party.id == party_id)
        .options(
            selectinload(Party.contacts),
            selectinload(Party.addresses),
            selectinload(Party.bank_accounts),
            selectinload(Party.vat_checks),
        )
        .execution_options(populate_existing=True)
    )


def emails_of(party: Party) -> set[str]:
    found = [party.email, party.invoice_email, *(c.email for c in party.contacts)]
    return {e.strip().lower() for e in found if e}


def _custom(values: dict) -> dict[str, str]:
    return {k: str(v) for k, v in (values or {}).items() if v not in (None, "", [], {})}


async def _master_data(session: AsyncSession, party_id: uuid.UUID) -> list[PrivacyItem]:
    """Löschen übernimmt `service.erase`: Bei einer Sperre bleiben Name, Anschrift und
    Steuernummern, alles andere geht (`REDUCED`)."""
    p = await load_party(session, party_id)
    if p is None:
        return []
    items = [
        PrivacyItem(
            p.id,
            f"Stammdaten {p.number}",
            retention="attached",
            fields=filled(
                Name=p.display_name,
                Art=_KINDS.get(p.kind, p.kind),
                Rechtsform=p.legal_form,
                Anrede=p.salutation,
                Vorname=p.first_name,
                Nachname=p.last_name,
                Kundennummer=p.number,
                **{"USt-IdNr.": p.vat_id},
                Steuernummer=p.tax_number,
                **{"Leitweg-ID": p.leitweg_id},
                Zahlungsziel=f"{p.payment_terms_days} Tage",
                **{"angelegt am": format_date(p.created_at)},
            ),
        )
    ]
    items += [
        PrivacyItem(
            a.id,
            _ADDRESSES.get(a.kind, "Adresse"),
            retention="attached",
            fields=filled(
                Straße=a.street, Zusatz=a.street2, Ort=f"{a.postal_code} {a.city}", Land=a.country
            ),
        )
        for a in p.addresses
    ]
    items += [
        PrivacyItem(
            v.id,
            f"Prüfung der USt-IdNr. {v.vat_id}",
            retention="attached",
            fields=filled(
                **{"geprüft am": format_date(v.checked_at)},
                Ergebnis=v.message,
                Name=v.company_name,
                Anschrift=", ".join(x for x in (v.street, v.postal_code, v.city) if x),
            ),
        )
        for v in p.vat_checks
    ]
    extra = filled(
        **{"E-Mail": p.email},
        Telefon=p.phone,
        Website=p.website,
        **{"E-Mail für Rechnungen": p.invoice_email},
        Schlagworte=", ".join(p.tags or []),
        Notizen=p.notes,
    ) | _custom(p.custom)
    if extra:
        items.append(
            PrivacyItem(
                uuid.uuid5(p.id, "kontakt"), "Kontaktdaten, Notizen und eigene Felder", fields=extra
            )
        )
    items += [
        PrivacyItem(
            c.id,
            "Ansprechpartner "
            + " ".join(x for x in (c.salutation, c.first_name, c.last_name) if x),
            fields=filled(
                Name=" ".join(x for x in (c.salutation, c.first_name, c.last_name) if x),
                Funktion=c.position,
                Abteilung=c.department,
                **{"E-Mail": c.email},
                Telefon=c.phone,
                Mobil=c.mobile,
                Notizen=c.notes,
            )
            | _custom(c.custom),
        )
        for c in p.contacts
    ]
    items += [
        PrivacyItem(
            b.id,
            "Bankverbindung",
            fields=filled(IBAN=b.iban, BIC=b.bic, Inhaber=b.holder, Notiz=b.note),
        )
        for b in p.bank_accounts
    ]
    return items


async def _mails(session: AsyncSession, party_id: uuid.UUID) -> list[PrivacyItem]:
    """Mails mit Bezug zum Kunden und solche ohne Zuordnung an eine seiner Adressen."""
    party = await load_party(session, party_id)
    addresses = sorted(emails_of(party)) if party else []
    mails = (
        await session.scalars(
            select(OutboxMail)
            .where(
                OutboxMail.kind == "external",
                or_(
                    OutboxMail.party_id == party_id,
                    and_(
                        OutboxMail.party_id.is_(None),
                        cast(
                            func.string_to_array(
                                func.lower(func.array_to_string(OutboxMail.to_addrs, "\n")), "\n"
                            ),
                            ARRAY(Text),
                        ).overlap(cast(addresses, ARRAY(Text))),
                    ),
                ),
            )
            .order_by(OutboxMail.created_at)
        )
    ).all()
    files: dict[uuid.UUID, list[PrivacyFile]] = {}
    for mail_id, file_id, name in await session.execute(
        select(MailAttachment.mail_id, StoredFile.id, StoredFile.filename)
        .join(StoredFile, StoredFile.id == MailAttachment.file_id)
        .where(MailAttachment.mail_id.in_([m.id for m in mails]))
        .order_by(MailAttachment.position)
    ):
        files.setdefault(mail_id, []).append(PrivacyFile(file_id, name))
    return [
        PrivacyItem(
            m.id,
            f"E-Mail „{m.subject}“",
            m.created_at.astimezone().date(),
            "correspondence",
            filled(
                Von=m.from_address,
                An=", ".join(m.to_addrs),
                Kopie=", ".join([*m.cc_addrs, *m.bcc_addrs]),
                Betreff=m.subject,
                Anhänge=", ".join(f.filename for f in files.get(m.id, [])),
            ),
            content=m.body_text,
            files=tuple(files.get(m.id, [])),
            blocker="wird gerade gesendet" if m.status in ("queued", "sending") else None,
        )
        for m in mails
    ]


async def _erase_mails(session: AsyncSession, _party_id, items: Sequence[PrivacyItem]) -> None:
    await session.execute(delete(OutboxMail).where(OutboxMail.id.in_([i.id for i in items])))
    # nur Dateien, die allein zur Mail gehörten (angehängte Belege bleiben beim Beleg)
    await session.execute(
        delete(StoredFile).where(
            StoredFile.id.in_([f.id for i in items for f in i.files]),
            StoredFile.purpose == "mail_attachment",
            ~select(MailAttachment.id).where(MailAttachment.file_id == StoredFile.id).exists(),
        )
    )


async def _letters(session: AsyncSession, party_id: uuid.UUID) -> list[PrivacyItem]:
    rows = await session.execute(
        select(Letter, StoredFile.filename)
        .join(StoredFile, StoredFile.id == Letter.file_id)
        .where(Letter.party_id == party_id)
        .order_by(Letter.letter_date)
    )
    return [
        PrivacyItem(
            x.id,
            f"Brief „{x.subject}“",
            x.letter_date,
            "correspondence",
            {"Betreff": x.subject},
            content=x.body,
            files=(PrivacyFile(x.file_id, name),),
        )
        for x, name in rows.all()
    ]


async def _erase_letters(session: AsyncSession, _party_id, items: Sequence[PrivacyItem]) -> None:
    await session.execute(delete(Letter).where(Letter.id.in_([i.id for i in items])))
    await session.execute(
        delete(StoredFile).where(
            StoredFile.id.in_([f.id for i in items for f in i.files]),
            StoredFile.purpose == "letter",
        )
    )


register_source(PrivacySource("core.party", "Stammdaten", _master_data, order=0))
register_source(
    PrivacySource(
        "core.mails",
        "Gesendete E-Mails",
        _mails,
        _erase_mails,
        order=80,
        activity=(OutboxMail.party_id, OutboxMail.created_at),
    )
)
register_source(
    PrivacySource(
        "core.letters",
        "Briefe",
        _letters,
        _erase_letters,
        order=85,
        activity=(Letter.party_id, Letter.letter_date),
    )
)
