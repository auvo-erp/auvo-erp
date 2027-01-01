"""Zählliste der Inventur: PDF über die Belegart „lager.zaehlliste“ und CSV."""

import csv
import io
import uuid

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

from .models import LagerInventory
from .service import qty_text

KIND = "lager.zaehlliste"
HEAD = [
    ("Stichtag:", "{object_date}"),
    ("Umfang:", "{object_scope}"),
    ("Positionen:", "{object_count}"),
]
COLUMNS = [
    core_api.TableColumn("Lagerplatz", "{line_bin}", "2.6cm"),
    core_api.TableColumn("Nummer", "{line_ref}", "2.4cm"),
    core_api.TableColumn("Bezeichnung", "{line_label}", "7.0cm"),
    core_api.TableColumn("Soll", "{line_expected}", "2.0cm", right=True),
    core_api.TableColumn("Gezählt", "{line_counted}", "2.5cm", right=True),
]
COUNT_VARIABLES = {
    "object_date": "Stichtag der Inventur",
    "object_scope": "Umfang (alle Artikel oder Warengruppe)",
    "object_count": "Anzahl Positionen",
    "object_note": "Notiz zur Inventur",
}
COUNT_ROWS = {
    "lines": {
        "line_bin": "Lagerplatz",
        "line_ref": "Artikelnummer",
        "line_label": "Bezeichnung",
        "line_expected": "Sollbestand beim Start (leer bei Blindzählung)",
        "line_counted": "Gezählte Menge (leer, solange nicht gezählt)",
    }
}


def count_template() -> bytes:
    """Mitgelieferte Vorlage: Tabelle zum Ausfüllen, ohne Empfänger."""
    return core_api.table_document_template(
        "Inventur-Zählliste",
        HEAD,
        COLUMNS,
        row="lines",
        recipient=(),
        after_table=("{object_note}", "Gezählt von: ____________________   Datum: ____________"),
    )


def scope(inv: LagerInventory) -> str:
    return f"Warengruppe {inv.category_name}" if inv.category_name else "alle Artikel"


def _rows(inv: LagerInventory, expected: bool) -> list[dict]:
    return [
        {
            "line_bin": line.bin or "",
            "line_ref": line.item_number,
            "line_label": line.item_name,
            "line_expected": qty_text(line.expected) if expected else "",
            "line_counted": qty_text(line.counted) if line.counted is not None else "",
        }
        for line in inv.lines
    ]


async def count_pdf(
    session: AsyncSession,
    settings,
    inv: LagerInventory,
    *,
    expected: bool,
    user_id: uuid.UUID | None,
) -> bytes:
    return await core_api.render_document(
        session,
        settings,
        kind=KIND,
        values={
            "object_date": core_api.format_date(inv.count_date),
            "object_scope": scope(inv),
            "object_count": str(len(inv.lines)),
            "object_note": inv.note or "",
        },
        rows={"lines": _rows(inv, expected)},
        user_id=user_id,
    )


def count_csv(inv: LagerInventory, *, expected: bool) -> str:
    """Zählliste als CSV (Semikolon, für Excel und LibreOffice)."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(["Lagerplatz", "Nummer", "Bezeichnung", "Soll", "Gezählt"])
    for r in _rows(inv, expected):
        texts = [core_api.csv_text(r[k]) for k in ("line_bin", "line_ref", "line_label")]
        w.writerow([*texts, r["line_expected"], r["line_counted"]])
    return out.getvalue()
