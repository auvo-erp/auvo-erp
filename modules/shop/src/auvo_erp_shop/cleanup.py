"""Testbestellungen wieder entfernen (seit 0.52): `auvo-erp shop remove-test-order <nummer>`.

Entfernt eine Shop-Bestellung mit allem, was das ERP daraus gemacht hat:

1. den Auftrag samt Positionen, Auftragsbestätigungen, Lieferscheinen und Lagerbewegungen
   (Reservierung und Abgang; der Bestand ist danach wie vorher), auch wenn er bestätigt ist;
2. den Kunden mit Shop-Zuordnung, aber nur, wenn er mit dieser Bestellung neu angelegt wurde
   und sonst nichts auf ihn verweist (sonst bleibt er, mit Grund);
3. den Eintrag der Bestellung im Shop-Modul.

Abbruch, wenn zum Auftrag eine Rechnung besteht (auch Entwurf oder Abschlag): Rechnungen
werden nie gelöscht. Die Auftragsnummer bleibt verbraucht, das Audit-Log bleibt stehen und
vermerkt das Entfernen. Läuft als Tabelleneigentümerin (Lagerbewegungen sind für die App
gesperrt); `--dry-run` zeigt nur, was entfernt würde.
"""

import argparse

from auvo_erp import core_api
from auvo_erp_auftraege import public as auftraege
from sqlalchemy import delete, or_, select

from .models import ShopConnection, ShopCustomer, ShopOrder

try:
    from auvo_erp_rechnungen import public as rechnungen
except ImportError:  # Modul Rechnungen nicht installiert
    rechnungen = None


def configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("number", help="Bestellnummer im Shop (oder ID der Bestellung)")
    parser.add_argument("--connection", help="Name der Shop-Verbindung (bei mehreren Treffern)")
    parser.add_argument("--dry-run", action="store_true", help="nur anzeigen, nichts löschen")


async def _find(session, number: str, connection: str | None) -> ShopOrder:
    stmt = select(ShopOrder).where(or_(ShopOrder.number == number, ShopOrder.external_id == number))
    if connection:
        stmt = stmt.join(ShopConnection, ShopConnection.id == ShopOrder.connection_id).where(
            ShopConnection.name == connection
        )
    rows = list(await session.scalars(stmt))
    if not rows:
        raise core_api.CommandError(f"Bestellung {number} nicht gefunden")
    if len(rows) > 1:
        raise core_api.CommandError(
            f"Bestellung {number} gibt es in mehreren Shops, bitte --connection angeben"
        )
    return rows[0]


async def remove_test_order(session, number: str, connection: str | None = None) -> list[str]:
    """Bestellung mit Auftrag und (neuem, sonst unbenutztem) Kunden entfernen. Rückgabe:
    Bericht Zeile für Zeile. CommandError, wenn das nicht geht. Ohne Commit."""
    row = await _find(session, number, connection)
    label = row.number or row.external_id
    report: list[str] = []
    party_id = None
    if row.order_id is not None:
        if rechnungen is not None:
            invoices = await rechnungen.invoices_for_order(session, row.order_id)
            if invoices:
                names = ", ".join(i.number or "Entwurf" for i in invoices)
                raise core_api.CommandError(
                    f"Zum Auftrag gibt es Rechnungen ({names}); Rechnungen werden nie gelöscht"
                )
        order = await auftraege.get_order(session, row.order_id)
        if order is None:
            report.append("Auftrag: war schon gelöscht")
        else:
            party_id = order.party_id
            try:
                removed = await auftraege.remove_order(session, row.order_id)
            except ValueError as exc:
                raise core_api.CommandError(str(exc)) from exc
            report.append(f"Auftrag {removed} entfernt (mit Belegen und Lagerbewegungen)")
    else:
        report.append("Auftrag: keiner angelegt")
    if party_id is not None:
        party = await core_api.get_party(session, party_id)
        name = f"{party.number} {party.display_name}" if party else str(party_id)
        try:
            async with session.begin_nested():
                await session.execute(delete(ShopCustomer).where(ShopCustomer.party_id == party_id))
                reasons = await core_api.delete_unused_party(
                    session, party_id, created_since=row.created_at
                )
                if reasons:
                    raise _Keep(reasons)
            report.append(f"Kunde {name} entfernt")
        except _Keep as keep:
            report.append(f"Kunde {name} bleibt: " + "; ".join(keep.reasons))
    await session.delete(row)
    await session.flush()
    core_api.record_event(
        session,
        action="shop.order.removed",
        summary=f"Testbestellung {label} entfernt",
        entity_type="shop.order",
        entity_id=row.id,
    )
    report.append(f"Bestellung {label} aus dem Shop-Modul entfernt")
    return report


class _Keep(Exception):
    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons


async def command(session, settings, args) -> None:
    """`auvo-erp shop remove-test-order`."""
    report = await remove_test_order(session, args.number, args.connection)
    if args.dry_run:
        print("Probelauf, es wird nichts gelöscht:")
    for line in report:
        print(("  würde: " if args.dry_run else "") + line)
    if not args.dry_run:
        print(
            "Tipp: Die Bestellung auch in Shopware löschen, sonst holt der Abgleich sie wieder, "
            "sobald sie sich dort ändert."
        )
