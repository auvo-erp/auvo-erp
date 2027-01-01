"""Ablauf der Importschritte: Kunden, Artikel, Rechnungen (in Paketen), Nummernkreis.

Jeder Datensatz läuft in einem eigenen Savepoint: Wird er abgelehnt, bleibt der Rest des Laufs
gültig. Ob am Ende übernommen (commit) oder zurückgerollt wird (Probelauf), entscheidet die
Route. Der Bericht enthält nur einfache Werte, damit er nach dem Zurückrollen lesbar bleibt.
"""

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from auvo_erp import core_api
from auvo_erp_artikel import public as artikel
from auvo_erp_rechnungen import public as rechnungen
from sqlalchemy.ext.asyncio import AsyncSession

from . import mapping as m
from .source import Source

INVOICE_BATCH = 50
PARTY_RANGE = "party"
INVOICE_RANGE = "rechnungen.rechnung"
FIELD_GROUP = "Aus Dolibarr"


@dataclass
class Entry:
    dolibarr_id: int
    ref: str
    name: str
    status: str  # created | changed | unchanged | rejected | skipped
    messages: list[str] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)


@dataclass
class Report:
    entries: list[Entry] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    total: int = 0  # Rechnungen: Anzahl aller zu übernehmenden Belege
    next_offset: int | None = None  # Rechnungen: nächstes Paket, None = fertig

    def add(self, entry: Entry) -> Entry:
        self.entries.append(entry)
        return entry

    def counts(self) -> dict[str, int]:
        result: dict[str, int] = defaultdict(int)
        for e in self.entries:
            result[e.status] += 1
        return dict(result)


async def fetch(
    source: Source, table: str, where: Mapping[str, Iterable[Any]] | None = None
) -> list[dict[str, Any]]:
    """Lesen ohne die Ereignisschleife zu blockieren (PyMySQL arbeitet synchron)."""
    return await asyncio.to_thread(source.rows, table, where)


async def lookups(source: Source) -> m.Lookups:
    return m.Lookups.build(
        await fetch(source, "c_country"),
        await fetch(source, "c_typent"),
        await fetch(source, "c_payment_term"),
        await fetch(source, "c_units"),
        await fetch(source, "c_paiement"),
    )


def _messages(exc: Exception) -> list[str]:
    if isinstance(exc, core_api.ImportRejected):
        return list(exc.messages)
    if isinstance(exc, ValueError):
        return [str(exc)]
    return [f"Unerwarteter Fehler ({type(exc).__name__})"]


# ---------- Übersicht ----------


async def overview(source: Source) -> dict[str, Any]:
    """Anzahlen und Zusatzfelder für die Startseite des Imports."""
    parties = await fetch(source, "societe")
    contacts = await fetch(source, "socpeople")
    products = await fetch(source, "product")
    combos = await fetch(source, "product_attribute_combination")
    invoices = await fetch(source, "facture")
    ribs = await fetch(source, "societe_rib")
    skipped = [r for r in invoices if m.invoice_skip_reason(r)]
    fields = m.extra_fields(await fetch(source, "extrafields"))
    numbers = m.customer_number_range(parties)
    importable = [r for r in invoices if not m.invoice_skip_reason(r)]
    mask, last, _ = await invoice_numbering(source, (str(r.get("ref")) for r in importable))
    return {
        "counts": {
            "parties": len(parties),
            "customers": sum(1 for r in parties if m.as_int(r.get("client"))),
            "suppliers": sum(1 for r in parties if m.as_int(r.get("fournisseur")) == 1),
            "contacts": len(contacts),
            "items": len(products) - len(combos),
            "variants": len(combos),
            "invoices": len(importable),
            "drafts": len(skipped),
            "bank_accounts": sum(1 for r in ribs if (m.text(r.get("type")) or "ban") == "ban"),
        },
        "extrafields": [
            {
                "id": f.id,
                "entity": f.entity,
                "label": f.label,
                "key": f.key,
                "dolibarr_type": f.dolibarr_type,
                "field_type": f.field_type,
                "note": f.note,
            }
            for f in fields
        ],
        "customer_numbers": {"last": numbers[0], "format": numbers[1]} if numbers else None,
        "invoice_numbers": {"mask": mask, "last": last} if mask else None,
        "documents": source.documents_configured(),
        "documents_denied": source.documents_denied,
    }


async def invoice_numbering(
    source: Source, refs: Iterable[str]
) -> tuple[str | None, int | None, list[str]]:
    """Maske und höchster Zählerstand der alten Rechnungsnummern, dazu Hinweise.

    Vorrang hat die Maske des Dolibarr-Moduls „Mercure“; ist sie nicht da oder nicht
    auswertbar, wird sie aus den Nummern selbst erkannt (z. B. R202600196)."""
    refs = list(refs)
    rows = await fetch(source, "const", {"name": ["FACTURE_ADDON", "FACTURE_MERCURE_MASK_INVOICE"]})
    values: dict[str, str | None] = {}
    for r in sorted(rows, key=lambda r: m.as_int(r.get("entity"))):  # Mandant vor global
        values[r["name"]] = m.text(r.get("value"))
    addon = values.get("FACTURE_ADDON")
    mask = values.get("FACTURE_MERCURE_MASK_INVOICE")
    notes: list[str] = []
    if addon and addon.endswith("mercure") and mask:
        last = m.last_counter(refs, mask)
        if last is not None:
            return mask, last, notes
        notes.append(f"Maske „{mask}“ aus Dolibarr passt zu keiner Rechnungsnummer")
    else:
        notes.append(
            f"Nummernmodul in Dolibarr: {addon or 'nicht gefunden'}"
            f"{'' if mask else ', keine Maske „Mercure“'}"
        )
    inferred = m.infer_mask(refs)
    if inferred is None:
        return None, None, notes
    notes.append(f"Maske aus den Rechnungsnummern erkannt: {inferred[0]}")
    return inferred[0], inferred[1], notes


# ---------- Kunden ----------


def _by(rows: Iterable[Mapping[str, Any]], key: str) -> dict[int, Mapping[str, Any]]:
    return {m.as_int(r.get(key)): r for r in rows}


async def import_customers(
    session: AsyncSession,
    source: Source,
    *,
    fields: set[str] | None,
    skip: set[str] = frozenset(),
) -> Report:
    """Kunden, Lieferanten und Interessenten mit Ansprechpartnern und Zusatzfeldern.

    fields: ausgewählte Zusatzfelder (`societe.<name>`, `socpeople.<name>`); None = alle.
    skip: Kundennummern, die nicht übernommen werden (zählen auch nicht für den Nummernkreis).
    """
    report = Report()
    lk = await lookups(source)
    parties = await fetch(source, "societe")
    contacts = await fetch(source, "socpeople")
    all_fields = [
        f
        for f in m.extra_fields(await fetch(source, "extrafields"))
        if f.field_type and (fields is None or f.id in fields)
    ]
    party_fields = [f for f in all_fields if f.element == "societe"]
    contact_fields = [f for f in all_fields if f.element == "socpeople"]
    # immer laden: Leitweg-ID und Rechnungsformat stehen dort (Stammdaten, kein eigenes Feld)
    party_ex = _by(await fetch(source, "societe_extrafields"), "fk_object")
    ribs = m.bank_accounts_by_party(await fetch(source, "societe_rib"))
    contact_ex = (
        _by(await fetch(source, "socpeople_extrafields"), "fk_object") if contact_fields else {}
    )

    # Eigene Felder anlegen (vorhandene bleiben, Auswahlfelder bekommen fehlende Optionen)
    for f in all_fields:
        created = await core_api.ensure_field_definition(
            session,
            entity=f.entity,
            key=f.key,
            label=f.label[:100],
            field_type=f.field_type or "text",
            options=f.options,
            group_name=FIELD_GROUP,
        )
        if created:
            target = "Kunden" if f.entity == "party" else "Ansprechpartner"
            report.notes.append(f"Eigenes Feld „{f.label}“ ({f.key}) für {target} angelegt")
    supplier_field = any(m.text(r.get("code_fournisseur")) for r in parties)
    if supplier_field:
        key, label = m.SUPPLIER_NUMBER_FIELD
        if await core_api.ensure_field_definition(
            session, entity="party", key=key, label=label, field_type="text", group_name=FIELD_GROUP
        ):
            report.notes.append(f"Eigenes Feld „{label}“ für Kunden angelegt")

    # Nummernkreis hinter die alten Kundennummern legen, bevor neue vergeben werden
    skipped = [r for r in parties if (m.text(r.get("code_client")) or "") in skip]
    parties = [r for r in parties if r not in skipped]
    for r in skipped:
        report.add(
            Entry(
                m.as_int(r["rowid"]),
                m.text(r.get("code_client")) or "",
                m.text(r.get("nom")) or "",
                "skipped",
                ["auf Wunsch nicht übernommen"],
            )
        )
    for code in sorted(skip - {m.text(r.get("code_client")) for r in skipped}):
        report.notes.append(f"Kundennummer {code} gibt es in Dolibarr nicht")
    numbers = m.customer_number_range(parties)
    if numbers:
        last, fmt = numbers
        try:
            await core_api.reserve_numbers(session, PARTY_RANGE, last, number_format=fmt)
            report.notes.append(
                f"Kundennummern: alte Nummern bis {fmt.format(nr=last)}, "
                f"neue ab {fmt.format(nr=last + 1)}"
            )
        except core_api.ImportRejected as exc:
            report.notes.extend(exc.messages)
    else:
        report.notes.append(
            "Kundennummern sind nicht rein numerisch: Nummernkreis bitte unter "
            "System → Nummernkreise selbst einstellen"
        )

    if any(m.as_int(r.get("fournisseur")) == 1 for r in parties):
        report.notes.append(
            "Lieferanten (auch zugleich Kunden) bekommen Nummern aus dem Kreis "
            "„Lieferantennummern“ (System → Nummernkreise, Standard ab 100001)"
        )
    contacts_by_party: dict[int, list] = defaultdict(list)
    for c in sorted(contacts, key=lambda c: m.as_int(c["rowid"])):
        contacts_by_party[m.as_int(c.get("fk_soc"))].append(
            (c, contact_ex.get(m.as_int(c["rowid"])))
        )
    for r in sorted(parties, key=lambda r: m.as_int(r["rowid"])):
        rowid = m.as_int(r["rowid"])
        p = m.map_party(
            r,
            lk,
            party_fields,
            party_ex.get(rowid),
            contacts_by_party.get(rowid, []),
            contact_fields,
            supplier_field,
        )
        entry = report.add(Entry(rowid, p.number or "", p.name, "unchanged", list(p.hints)))
        accounts = [
            a for a in (m.bank_account(b, entry.messages) for b in ribs.get(rowid, [])) if a
        ]
        try:
            async with session.begin_nested():
                result = await core_api.import_party(
                    session,
                    dolibarr_id=rowid,
                    data=p.data,
                    contacts=p.contacts,
                    archived=p.archived,
                    bank_accounts=accounts,
                )
        except Exception as exc:  # noqa: BLE001 – im Bericht gemeldet, Lauf geht weiter
            entry.status = "rejected"
            entry.messages = _messages(exc) + entry.messages
            continue
        if result.created:
            entry.status = "created"
        elif result.changed:
            entry.status = "changed"
            entry.changes = list(result.changed)
        entry.messages.extend(result.warnings)
        if p.archived:
            entry.messages.append("archiviert (in Dolibarr inaktiv)")
    return report


# ---------- Bankverbindungen (seit 0.2) ----------


async def import_bank_accounts(session: AsyncSession, source: Source) -> Report:
    """Bankverbindungen bei schon übernommenen Kunden ergänzen; ändert sonst nichts am Kunden.

    Vorhandene IBANs bleiben, wie sie sind (auch BIC und Inhaber); gelöscht wird nichts.
    """
    report = Report()
    ribs = m.bank_accounts_by_party(await fetch(source, "societe_rib"))
    ids = await core_api.dolibarr_party_ids(session)
    names = {
        m.as_int(r["rowid"]): r
        for r in (await fetch(source, "societe", {"rowid": set(ribs)}) if ribs else [])
    }
    for soc in sorted(ribs):
        row = names.get(soc, {})
        entry = report.add(
            Entry(
                soc,
                m.text(row.get("code_client")) or m.text(row.get("code_fournisseur")) or "",
                m.text(row.get("nom")) or "",
                "unchanged",
            )
        )
        accounts = [a for a in (m.bank_account(r, entry.messages) for r in ribs[soc]) if a]
        if not accounts:
            if not entry.messages:
                entry.status = "skipped"
                entry.messages.append("keine Bankkonten (nur Karten oder Zahlungsdienste)")
            continue
        party_id = ids.get(soc)
        if party_id is None:
            entry.status = "skipped"
            entry.messages.append("Kunde noch nicht übernommen (erst Schritt Kunden)")
            continue
        failed = False
        for account in accounts:
            try:
                async with session.begin_nested():
                    _, created = await core_api.add_party_bank_account(session, party_id, **account)
            except ValueError as exc:
                entry.messages.append(f"{account['iban']}: {exc}")
                failed = True
                continue
            if created:
                entry.status = "created"
                entry.changes.append(core_api.format_iban(account["iban"]))
        if failed and entry.status == "unchanged":
            entry.status = "rejected"
    return report


# ---------- Artikel ----------


async def import_items(session: AsyncSession, source: Source) -> Report:
    report = Report()
    lk = await lookups(source)
    inputs = m.items(
        await fetch(source, "product"),
        lk,
        await fetch(source, "categorie"),
        await fetch(source, "categorie_product"),
        await fetch(source, "product_attribute"),
        await fetch(source, "product_attribute_value"),
        await fetch(source, "product_attribute_combination"),
        await fetch(source, "product_attribute_combination2val"),
    )
    internal = sum(i.internal_barcodes for i in inputs)
    if internal:
        report.notes.append(
            f"{internal} interne Barcodes aus Dolibarr (12 Ziffern, Präfix 02, keine EAN) "
            "nicht übernommen"
        )
    for item in inputs:
        entry = report.add(
            Entry(item.dolibarr_id, item.number, item.name, "unchanged", list(item.hints))
        )
        variants = [
            artikel.ImportVariant(
                dolibarr_id=v.dolibarr_id,
                number=v.number,
                values=[artikel.VariantValue(a, label, code) for a, label, code in v.values],
                price_gross=v.price_gross,
                ean=v.ean,
                purchase_price_net=v.purchase_price_net,
                archived=v.archived,
            )
            for v in item.variants
        ]
        try:
            async with session.begin_nested():
                result = await artikel.import_item(
                    session,
                    dolibarr_id=item.dolibarr_id,
                    data=item.data,
                    category=item.category,
                    archived=item.archived,
                    variants=variants,
                )
        except Exception as exc:  # noqa: BLE001
            entry.status = "rejected"
            entry.messages = _messages(exc) + entry.messages
            continue
        if result.created:
            entry.status = "created"
        elif result.changed or result.variants_created or result.variants_changed:
            entry.status = "changed"
            entry.changes = list(result.changed)
        if variants:
            entry.messages.append(
                f"{len(variants)} Varianten ({result.variants_created} neu, "
                f"{result.variants_changed} geändert)"
            )
        if item.archived:
            entry.messages.append("archiviert (in Dolibarr weder Ver- noch Einkauf)")
        elif archived_variants := sum(v.archived for v in item.variants):
            entry.messages.append(
                f"{archived_variants} Varianten archiviert (in Dolibarr weder Ver- noch Einkauf)"
            )
    return report


# ---------- Rechnungen ----------


async def import_invoices(
    session: AsyncSession,
    source: Source,
    settings: Any,
    *,
    offset: int,
    limit: int = INVOICE_BATCH,
    dry_run: bool,
    user_id: uuid.UUID | None,
    skip: frozenset[str] = frozenset(),
) -> Report:
    """Ein Paket Kundenrechnungen (in Übernahmereihenfolge ab `offset`).

    Probelauf: Pakete werden einzeln zurückgerollt. Bezieht sich eine Gutschrift auf eine
    Rechnung, die erst bei der Übernahme entsteht, wird das gemeldet statt abgelehnt.
    """
    report = Report()
    lk = await lookups(source)
    all_rows = await fetch(source, "facture")

    def skip_reason(r) -> str | None:
        if str(r.get("ref") or "").strip() in skip:
            return "auf Wunsch nicht übernommen"
        return m.invoice_skip_reason(r)

    if offset == 0:
        for r in all_rows:
            reason = skip_reason(r)
            if reason:
                report.add(
                    Entry(m.as_int(r["rowid"]), str(r.get("ref") or ""), "", "skipped", [reason])
                )
        unknown = sorted(skip - {str(r.get("ref") or "").strip() for r in all_rows})
        if unknown:
            report.notes.append(f"Nicht in Dolibarr gefunden: {', '.join(unknown)}")
    importable = m.invoice_order(r for r in all_rows if not skip_reason(r))
    importable_ids = {m.as_int(r["rowid"]) for r in importable}
    refs = {m.as_int(r["rowid"]): str(r.get("ref") or "") for r in all_rows}
    report.total = len(importable)
    batch = importable[offset : offset + limit]
    report.next_offset = offset + limit if offset + limit < len(importable) else None
    if not batch:
        return report

    ids = [m.as_int(r["rowid"]) for r in batch]
    lines = await fetch(source, "facturedet", {"fk_facture": ids})
    product_ids = {m.as_int(ln["fk_product"]) for ln in lines if ln.get("fk_product")}
    products = _by(await fetch(source, "product", {"rowid": product_ids}), "rowid")
    links = await fetch(source, "paiement_facture", {"fk_facture": ids})
    pays = _by(
        await fetch(source, "paiement", {"rowid": {m.as_int(x["fk_paiement"]) for x in links}}),
        "rowid",
    )
    credit_ids = [m.as_int(r["rowid"]) for r in batch if m.as_int(r.get("type")) == 2]
    discounts = await fetch(source, "societe_remise_except", {"fk_facture_source": credit_ids})
    discount_lines = {m.as_int(d["fk_facture_line"]) for d in discounts if d.get("fk_facture_line")}
    line_owner = {
        m.as_int(ln["rowid"]): m.as_int(ln["fk_facture"])
        for ln in await fetch(source, "facturedet", {"rowid": discount_lines})
    }
    names = {
        m.as_int(r["rowid"]): m.text(r.get("nom")) or ""
        for r in await fetch(source, "societe", {"rowid": {m.as_int(r["fk_soc"]) for r in batch}})
    }

    lines_by: dict[int, list] = defaultdict(list)
    for ln in lines:
        lines_by[m.as_int(ln["fk_facture"])].append(ln)
    pays_by: dict[int, list] = defaultdict(list)
    for x in links:
        p = pays.get(m.as_int(x["fk_paiement"]))
        if p is not None:
            pays_by[m.as_int(x["fk_facture"])].append((x, p))
    used_by: dict[int, list] = defaultdict(list)
    offsets_by: dict[int, list] = defaultdict(list)
    for d in discounts:
        source_id = m.as_int(d["fk_facture_source"])
        if d.get("fk_facture"):
            offsets_by[source_id].append(d)
        elif d.get("fk_facture_line"):
            owner = line_owner.get(m.as_int(d["fk_facture_line"]))
            used_by[source_id].append((d, refs.get(owner or 0, "?")))

    parties = await core_api.dolibarr_party_ids(session)
    item_ids = await artikel.dolibarr_item_ids(session)
    invoices = await rechnungen.dolibarr_invoice_ids(session)
    for r in batch:
        inv = m.map_invoice(
            r,
            lk,
            lines_by.get(m.as_int(r["rowid"]), []),
            products,
            pays_by.get(m.as_int(r["rowid"]), []),
            used_by.get(m.as_int(r["rowid"]), []),
        )
        party_name = names.get(inv.party_dolibarr_id, "")
        entry = report.add(Entry(inv.dolibarr_id, inv.ref, party_name, "created", list(inv.hints)))
        if inv.dolibarr_id in invoices:
            entry.status = "unchanged"
            entry.messages.append("schon übernommen (Altbelege bleiben unverändert)")
            continue
        problems: list[str] = []
        party_id = parties.get(inv.party_dolibarr_id)
        if party_id is None:
            problems.append(f"Kunde „{party_name}“ wurde nicht übernommen (erst Kunden übernehmen)")
        pdf = await asyncio.to_thread(source.pdf, inv.ref)
        if pdf is None:
            problems.append(f"Original-PDF fehlt (facture/{inv.ref}/{inv.ref}.pdf)")
        corrects_id = None
        if inv.corrects_dolibarr_id:
            corrects_id = invoices.get(inv.corrects_dolibarr_id)
            original = refs.get(inv.corrects_dolibarr_id, str(inv.corrects_dolibarr_id))
            if corrects_id is None:
                if dry_run and inv.corrects_dolibarr_id in importable_ids:
                    entry.messages.append(f"Bezug auf {original} entsteht bei der Übernahme")
                else:
                    entry.messages.append(f"Korrigierte Rechnung {original} fehlt, ohne Bezug")
        if problems or party_id is None or pdf is None:
            entry.status = "rejected"
            entry.messages = problems + entry.messages
            continue
        legacy_lines = [
            rechnungen.LegacyLine(
                name=ln.name,
                quantity=ln.quantity,
                unit_price_gross=ln.unit_price_gross,
                tax_rate=ln.tax_rate,
                kind=ln.kind,
                description=ln.description,
                unit=ln.unit,
                discount_percent=ln.discount_percent,
                item_number=ln.product_ref,
                item_id=item_ids.get(ln.product_id) if ln.product_id else None,
            )
            for ln in inv.lines
        ]
        legacy_payments = [
            rechnungen.LegacyPayment(p.paid_on, p.amount, p.method, p.note) for p in inv.payments
        ]
        try:
            async with session.begin_nested():
                invoice_id = await rechnungen.import_legacy(
                    session,
                    settings,
                    number=inv.ref,
                    party_id=party_id,
                    invoice_date=inv.invoice_date,
                    due_date=inv.due_date,
                    kind=inv.kind,
                    lines=legacy_lines,
                    pdf=pdf,
                    customer_reference=inv.customer_reference,
                    discount_percent=inv.discount_percent,
                    totals=inv.totals,
                    cancelled=inv.cancelled,
                    dolibarr_id=inv.dolibarr_id,
                    created_by=user_id,
                    corrects_id=corrects_id,
                    payments=legacy_payments,
                )
                invoices[inv.dolibarr_id] = invoice_id
                for d in offsets_by.get(inv.dolibarr_id, []):
                    target = invoices.get(m.as_int(d["fk_facture"]))
                    target_ref = refs.get(m.as_int(d["fk_facture"]), "?")
                    if target is None:
                        later = dry_run and m.as_int(d["fk_facture"]) in importable_ids
                        entry.messages.append(
                            f"Verrechnung mit {target_ref} entsteht bei der Übernahme"
                            if later
                            else f"Verrechnung mit {target_ref} fehlt (Rechnung nicht übernommen)"
                        )
                        continue
                    await rechnungen.import_offset(
                        session,
                        credit_id=invoice_id,
                        invoice_id=target,
                        amount=m.money(d.get("amount_ttc")),
                        paid_on=m.as_date(d.get("datec")) or inv.invoice_date,
                        created_by=user_id,
                    )
                    entry.messages.append(
                        f"mit {target_ref} verrechnet ({m.money(d.get('amount_ttc'))} €)"
                    )
        except Exception as exc:  # noqa: BLE001
            entry.status = "rejected"
            entry.messages = _messages(exc) + entry.messages
            invoices.pop(inv.dolibarr_id, None)
            continue
        if inv.cancelled:
            entry.messages.append("in Dolibarr aufgegeben: als storniert übernommen")
        if inv.payments:
            entry.messages.append(f"{len(inv.payments)} Zahlungen")
    return report


async def finish_invoices(
    session: AsyncSession, source: Source, skip: frozenset[str] = frozenset()
) -> Report:
    """Nach der Übernahme: Rechnungsnummern von AuVo hinter die alten legen."""
    report = Report()
    rows = [
        r
        for r in await fetch(source, "facture")
        if not m.invoice_skip_reason(r) and str(r.get("ref") or "").strip() not in skip
    ]
    mask, last, notes = await invoice_numbering(source, (str(r.get("ref")) for r in rows))
    report.notes.extend(notes)
    if last is None:
        report.notes.append(
            "Rechnungsnummern aus Dolibarr nicht auswertbar: "
            "Nummernkreis bitte unter System → Nummernkreise prüfen"
        )
        return report
    try:
        await core_api.reserve_numbers(session, INVOICE_RANGE, last)
        report.notes.append(
            f"Rechnungen: höchster alter Zählerstand {last} (Maske {mask}), "
            f"AuVo vergibt ab {last + 1}"
        )
    except core_api.ImportRejected as exc:
        report.notes.extend(exc.messages)
    return report
