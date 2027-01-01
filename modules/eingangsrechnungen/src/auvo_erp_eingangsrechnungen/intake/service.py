"""Importablauf: Datei ablegen, auswerten, Dubletten prüfen, Entwurf in den Eingangsrechnungen
anlegen.

Regeln:
- Gleiche Datei schon an einem Beleg oder gleiche Rechnungsnummer mit gleichem Betrag beim
  selben Lieferanten: kein Entwurf, Status „Dublette“; bei gleicher Nummer lässt er sich
  trotzdem übernehmen (gleiche Datei nicht: die gehört schon zum Beleg).
- Text-PDF, dessen Positionen nicht aufgehen: Entwurf mit einer Zeile je Steuersatz aus den
  Summen und dem Hinweis „Positionen nicht erkannt“ (in `textpdf.py`).
- Keine Rechnung erkannt: Status „nicht erkannt“, lässt sich als leerer Entwurf übernehmen.
"""

import asyncio
import hashlib
import logging
import re
import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import public as purchases
from ..models import PurchaseInvoice
from . import extract as ex_mod
from .extract import FORMATS, Extracted
from .models import PurchaseImport

log = logging.getLogger("auvo_erp.eingangsrechnungen.import")

MAX_FILE_SIZE = 20 * 1024 * 1024
# Herkunft an den Entwürfen; Wert aus der Zeit als eigenes Modul (Bestandsdaten)
SOURCE = "rechnungsimport"


class Invalid(ValueError):
    """Datei passt nicht (Format, Größe)."""


class Conflict(ValueError):
    """Datei gibt es schon."""


def sniff(data: bytes) -> str | None:
    if data.startswith(b"%PDF"):
        return "pdf"
    if ex_mod.einvoice.looks_like_xml(data):
        return "xml"
    return None


def check_file(data: bytes) -> str:
    if not data:
        raise Invalid("Die Datei ist leer")
    if len(data) > MAX_FILE_SIZE:
        raise Invalid("Die Datei ist größer als 20 MB")
    kind = sniff(data)
    if kind is None:
        raise Invalid("Nur PDF oder XML (E-Rechnung)")
    return kind


async def by_sha(session: AsyncSession, sha: str) -> PurchaseImport | None:
    return await session.scalar(select(PurchaseImport).where(PurchaseImport.sha256 == sha))


async def add_import(
    session: AsyncSession,
    settings,
    *,
    filename: str,
    data: bytes,
    source: str = "upload",
    user_id: uuid.UUID | None = None,
    mail: dict | None = None,
    attachments: Sequence[tuple[str, bytes]] = (),
) -> PurchaseImport:
    """Datei ablegen (noch nicht auswerten). `attachments`: weitere Dateien derselben Mail, die
    mit an den Beleg gehören (z. B. das PDF zur XRechnung)."""
    check_file(data)
    sha = hashlib.sha256(data).hexdigest()
    existing = await by_sha(session, sha)
    if existing is not None:
        # Entwurf in den Eingangsrechnungen gelöscht oder Beleg storniert: unsere Kopie ist seit
        # der Übernahme weg, also den alten Eintrag ersetzen und neu einlesen
        if existing.file_id is None and await invoice_state(session, existing) in (
            "deleted",
            "cancelled",
        ):
            await remove(session, existing)
        else:
            raise Conflict(
                f"Diese Datei wurde schon eingelesen (am {existing.created_at:%d.%m.%Y})"
            )
    name = (filename or "rechnung").strip()[-200:] or "rechnung"
    stored = await core_api.save_file(
        session, settings, filename=name, data=data, created_by=user_id
    )
    extra = []
    for att_name, att_data in attachments:
        att_name = (att_name or "anlage").strip()[-200:] or "anlage"
        f = await core_api.save_file(
            session, settings, filename=att_name, data=att_data, created_by=user_id
        )
        extra.append(
            {
                "file_id": str(f.id),
                "filename": att_name,
                "sha256": hashlib.sha256(att_data).hexdigest(),
            }
        )
    mail = mail or {}
    imp = PurchaseImport(
        source=source,
        filename=name,
        sha256=sha,
        size=len(data),
        file_id=stored.id,
        attachments=extra,
        status="pending",
        created_by=user_id,
        mail_from=_cut(mail.get("from"), 300),
        mail_subject=_cut(mail.get("subject"), 300),
        message_id=_cut(mail.get("message_id"), 300),
        received_at=mail.get("received_at"),
        inbox_message_id=mail.get("inbox_id"),
    )
    session.add(imp)
    await session.flush()
    return imp


async def invoice_link(session: AsyncSession, imp: PurchaseImport) -> tuple[str | None, str | None]:
    """Stand und Belegnummer des verknüpften Belegs. Stand: draft (Entwurf), booked (gebucht,
    auch teilweise oder ganz bezahlt), cancelled (storniert), deleted (Entwurf gelöscht); None
    ohne Beleg."""
    if imp.invoice_id is None:
        return None, None
    inv = await session.get(PurchaseInvoice, imp.invoice_id)
    if inv is None:
        return "deleted", None
    if inv.status in ("draft", "cancelled"):
        return inv.status, inv.number
    return "booked", inv.number


async def invoice_state(session: AsyncSession, imp: PurchaseImport) -> str | None:
    """Stand des verknüpften Belegs (siehe `invoice_link`)."""
    return (await invoice_link(session, imp))[0]


def _cut(value: str | None, n: int) -> str | None:
    return value[:n] if value else None


async def own_identifiers(session: AsyncSession) -> frozenset[str]:
    """Eigene USt-IdNr., Steuernummer (Ziffern), IBAN und (seit 0.54) Mail-Domains als
    „@domain“ (aus E-Mail und Website der Firmendaten): stehen auf Rechnungen beim Empfänger."""
    c = await core_api.company(session)
    if c is None:
        return frozenset()
    own = set()
    if c.vat_id:
        own.add(re.sub(r"[\s./-]", "", c.vat_id).upper())
    if c.tax_number:
        own.add(re.sub(r"\D", "", c.tax_number))
    if c.iban:
        own.add(c.iban.replace(" ", "").upper())
    if domain := core_api.mail_domain(c.email):
        own.add("@" + domain)
    if c.website and (
        m := re.search(r"^(?:https?://)?(?:www\.)?([^/:\s]+)", c.website.strip(), re.I)
    ):
        own.add("@" + m[1].lower())
    return frozenset(own)


def sender_address(mail_from: str | None, own: frozenset[str]) -> str | None:
    """Absender der Mail ohne Namen, wenn er nicht aus der eigenen Firma kommt (z. B.
    weitergeleitet). Freemailer zählen mit: die Adresse taugt als E-Mail des Lieferanten."""
    m = re.search(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", mail_from or "", re.I)
    if not m:
        return None
    address = m[0]
    return None if "@" + address.split("@")[1].lower() in own else address


async def _supplier_party(session: AsyncSession, ex: Extracted) -> uuid.UUID | None:
    s = ex.supplier
    if not s:
        return None
    matches = await core_api.find_parties(
        session,
        vat_id=s.get("vat_id"),
        tax_number=s.get("tax_number"),
        iban=s.get("iban"),
        name=s.get("name"),
        emails=[s["email"]] if s.get("email") else [],
    )
    return matches[0].party.id if len(matches) == 1 else None


def _name_key(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


async def number_duplicates(session: AsyncSession, ex: Extracted) -> list:
    """Belege mit gleicher Rechnungsnummer und gleichem Bruttobetrag beim selben Lieferanten."""
    if not ex.number or ex.total_gross is None:
        return []
    party_id = await _supplier_party(session, ex)
    found = await purchases.find_invoices(
        session,
        supplier_number=ex.number,
        total_gross=ex.total_gross,
        party_id=party_id,
        kind=ex.kind,
    )
    key = _name_key(ex.supplier.get("name"))
    return [
        inv
        for inv in found
        if (party_id is not None and inv.party_id == party_id)
        or (key and _name_key(inv.supplier_name) == key)
    ]


async def _read(session: AsyncSession, settings, file_id: uuid.UUID) -> bytes:
    _meta, data = await core_api.read_file(session, settings, file_id)
    return data


def postpone(imp: PurchaseImport) -> None:
    """Datei einer Mail, deren Auswertung schon zu lange dauert: von Hand weiter."""
    _set(imp, "error", "Nicht ausgewertet: Die Dateien dieser Mail brauchen zu lange")


async def process(
    session: AsyncSession,
    settings,
    imp: PurchaseImport,
    *,
    force: bool = False,
    user_id: uuid.UUID | None = None,
) -> PurchaseImport:
    """Datei auswerten und, wenn nichts dagegen spricht (oder `force`), den Entwurf anlegen."""
    if imp.status == "imported":
        return imp
    if imp.file_id is None:
        _set(imp, "error", "Die Datei ist nicht mehr vorhanden (nach Frist gelöscht)")
        return imp
    data = await _read(session, settings, imp.file_id)
    own = await own_identifiers(session)
    ex = await asyncio.to_thread(ex_mod.extract, data, imp.filename, own)
    # ohne Mailadresse im Beleg: Absender der Mail (Zuordnung über die Domain, seit 0.54)
    if ex.supplier.get("name") and not ex.supplier.get("email"):
        if sender := sender_address(imp.mail_from, own):
            ex.supplier["email"] = sender
    imp.format = ex.format
    imp.supplier_name = _cut(ex.supplier.get("name"), 200)
    imp.invoice_number = _cut(ex.number, 60)
    imp.total_gross = ex.total_gross

    owner = await purchases.invoice_by_file(session, imp.sha256)
    if owner is not None:
        where = f"Beleg {owner.number}" if owner.number else "einem Entwurf"
        _set(imp, "duplicate", f"Diese Datei gehört schon zu {where}", reason="file")
        imp.invoice_id = owner.id
        return imp
    if not force:
        if not ex.recognized:
            _set(imp, "unrecognized", "; ".join(ex.hints) or "Keine Rechnung erkannt")
            return imp
        dups = await number_duplicates(session, ex)
        if dups:
            d = dups[0]
            where = f"Beleg {d.number}" if d.number else "ein Entwurf"
            _set(
                imp,
                "duplicate",
                f"Rechnung {ex.number} über {_money(ex.total_gross)} € gibt es schon: {where}",
                reason="number",
            )
            imp.invoice_id = d.id
            return imp

    files = [(imp.filename, data)]
    for att in imp.attachments or []:
        files.append((att["filename"], await _read(session, settings, uuid.UUID(att["file_id"]))))
    try:
        async with session.begin_nested():
            info = await purchases.create_draft(
                session, settings, **draft_args(ex, imp), files=files, user_id=user_id
            )
    except ValueError as exc:
        _set(imp, "error", str(exc))
        return imp
    hint = "; ".join(h for h in ex.hints if h.startswith("Positionen"))
    _set(imp, "imported", hint or None)
    imp.invoice_id = info.id
    # die Dateien gehören jetzt zum Beleg (eigene Kopie dort); unsere werden nicht mehr gebraucht
    await _drop_files(session, imp)
    return imp


def _set(imp: PurchaseImport, status: str, message: str | None, reason: str | None = None):
    imp.status = status
    imp.duplicate_reason = reason
    imp.message = message
    if status != "duplicate":
        imp.invoice_id = None


async def _drop_files(session: AsyncSession, imp: PurchaseImport) -> None:
    ids = [imp.file_id] if imp.file_id else []
    ids += [uuid.UUID(a["file_id"]) for a in imp.attachments or []]
    imp.file_id = None
    imp.attachments = []
    await session.flush()
    for fid in ids:
        await core_api.delete_file(session, fid)


async def remove(session: AsyncSession, imp: PurchaseImport) -> None:
    await _drop_files(session, imp)
    await session.delete(imp)
    await session.flush()


def _money(value: Decimal | None) -> str:
    if value is None:
        return "?"
    return f"{value:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def draft_args(ex: Extracted, imp: PurchaseImport) -> dict:
    """Angaben für `create_draft` der Eingangsrechnungen."""
    supplier = None
    s = {k: v for k, v in ex.supplier.items() if v}
    if s.get("name"):
        s["name"] = s["name"][:200]
        supplier = purchases.SupplierData(**s)
    iban = ex.iban if ex.iban and core_api.iban_valid(ex.iban) else None
    notes = []
    if imp.source in ("mail", "inbox"):
        notes.append(f"Aus Mail von {imp.mail_from or '?'}: {imp.mail_subject or '(ohne Betreff)'}")
    notes.append(f"Erkannt: {FORMATS.get(ex.format, ex.format)}")
    notes.extend(ex.hints)
    skonto_ok = ex.skonto_percent is not None and ex.skonto_days is not None
    return dict(
        kind=ex.kind,
        supplier_number=_cut(ex.number, 60),
        invoice_date=ex.invoice_date,
        service_date=ex.service_date,
        service_date_end=ex.service_date_end if ex.service_date else None,
        due_date=ex.due_date,
        prices_gross=ex.prices_gross,
        iban=iban,
        payment_reference=_cut(ex.payment_reference, 140),
        skonto_percent=ex.skonto_percent if skonto_ok else None,
        skonto_days=ex.skonto_days if skonto_ok else None,
        notes="\n".join(notes),
        lines=[
            purchases.DraftLine(
                name=ln.name[:300],
                unit_price=ln.unit_price,
                tax_rate=ln.tax_rate if ln.tax_rate is not None else Decimal(0),
                quantity=ln.quantity.quantize(Decimal("0.0001")),
                unit=ln.unit,
                supplier_item_number=ln.supplier_item_number,
                gtin=ln.gtin,
                tax_case=ln.tax_case,
            )
            for ln in ex.lines
        ],
        taxes=[purchases.DraftTax(rate, vat) for rate, vat in ex.taxes.items() if vat >= 0],
        source=SOURCE,
        source_ref=_cut(imp.message_id or f"upload:{imp.sha256}", 300),
        supplier=supplier,
    )


async def purge(session: AsyncSession, settings) -> int:
    """Einträge (und nicht übernommene Dateien) nach der eingestellten Frist löschen."""
    from ..settings import PurchaseSettings

    conf = await core_api.module_settings(session, settings, PurchaseSettings)
    now = datetime.now().astimezone()
    month = now.month - conf.import_retention_months
    year = now.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    cutoff = now.replace(year=year, month=month, day=min(now.day, 28))
    rows = (
        await session.scalars(select(PurchaseImport).where(PurchaseImport.created_at < cutoff))
    ).all()
    for imp in rows:
        await remove(session, imp)
    return len(rows)
