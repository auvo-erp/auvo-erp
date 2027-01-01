"""Drucksachen für den Stand: Packliste, Preisschilder, Bestellzettel, Notbelege.

Die Vorlagen entstehen im Code (.odt) und lassen sich wie jede Belegvorlage unter System
ersetzen. Bestellzettel und Notbelege sind zum Ausfüllen von Hand.
"""

import io
import zipfile
from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

from auvo_erp import core_api
from auvo_erp.modules import ModuleContext
from sqlalchemy.ext.asyncio import AsyncSession

from . import assortment, service
from .models import Closing, Market
from .settings import MaerkteSettings

Kind = Literal["packliste", "preisschilder", "bestellzettel", "notbelege"]
MIMETYPE = "application/vnd.oasis.opendocument.text"
_NS = " ".join(
    f'xmlns:{prefix}="urn:oasis:names:tc:opendocument:xmlns:{name}:1.0"'
    for prefix, name in (
        ("office", "office"),
        ("style", "style"),
        ("text", "text"),
        ("table", "table"),
        ("draw", "drawing"),
        ("fo", "xsl-fo-compatible"),
        ("svg", "svg-compatible"),
        ("manifest", "manifest"),
    )
)
# Name, Absatz, Schrift
_PARAGRAPHS = (
    ("Name", 'fo:text-align="center" fo:margin-top="0.5cm"', 'fo:font-size="20pt"'),
    (
        "Preis",
        'fo:text-align="center" fo:margin-top="0.2cm" fo:margin-bottom="0.2cm"',
        'fo:font-size="40pt" fo:font-weight="bold"',
    ),
    ("Klein", 'fo:text-align="center"', 'fo:font-size="9pt" fo:color="#555555"'),
    ("Titel", 'fo:margin-bottom="0.15cm"', 'fo:font-size="13pt" fo:font-weight="bold"'),
    ("Feld", 'fo:margin-top="0.48cm"', 'fo:font-size="10pt"'),
    ("Hinweis", 'fo:margin-top="0.25cm"', 'fo:font-size="8pt" fo:color="#555555"'),
)
Paragraph = tuple[str, str]  # Absatzvorlage, Text


def _cell(paragraphs: Sequence[Paragraph]) -> str:
    body = "".join(f'<text:p text:style-name="{s}">{t}</text:p>' for s, t in paragraphs)
    return (
        '<table:table-cell table:style-name="Karte" office:value-type="string">'
        f"{body}</table:table-cell>"
    )


def cards(loop: str, height: str, *cells: Sequence[Paragraph]) -> bytes:
    """A4-Bogen mit zwei Karten nebeneinander, eine Tabellenzeile je Eintrag der Schleife."""
    first, second = (list(c) for c in cells)
    first[0] = (first[0][0], f"[!-- BEGIN row.{loop} --]{first[0][1]}")
    second[-1] = (second[-1][0], f"{second[-1][1]}[!-- END row.{loop} --]")
    content = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {_NS} '
        'office:version="1.3"><office:automatic-styles>'
        '<style:style style:name="Bogen" style:family="table">'
        '<style:table-properties style:width="19cm" table:align="left"/></style:style>'
        '<style:style style:name="Bogen.A" style:family="table-column">'
        '<style:table-column-properties style:column-width="9.5cm"/></style:style>'
        '<style:style style:name="Zeile" style:family="table-row">'
        f'<style:table-row-properties style:min-row-height="{height}" '
        'fo:keep-together="always"/></style:style>'
        '<style:style style:name="Karte" style:family="table-cell">'
        '<style:table-cell-properties fo:padding="0.4cm" fo:border="0.5pt dashed #8a96a3"/>'
        "</style:style></office:automatic-styles><office:body><office:text>"
        '<table:table table:name="Bogen" table:style-name="Bogen">'
        '<table:table-column table:style-name="Bogen.A" table:number-columns-repeated="2"/>'
        f'<table:table-row table:style-name="Zeile">{_cell(first)}{_cell(second)}'
        "</table:table-row></table:table></office:text></office:body></office:document-content>"
    )
    paragraphs = "".join(
        f'<style:style style:name="{name}" style:family="paragraph">'
        f"<style:paragraph-properties {p}/><style:text-properties {t}/></style:style>"
        for name, p, t in _PARAGRAPHS
    )
    styles = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-styles {_NS} '
        'office:version="1.3"><office:font-face-decls><style:font-face '
        'style:name="Liberation Sans" svg:font-family="&apos;Liberation Sans&apos;"/>'
        "</office:font-face-decls><office:styles>"
        '<style:default-style style:family="paragraph"><style:text-properties '
        'style:font-name="Liberation Sans" fo:font-size="10pt" fo:language="de" '
        f'fo:country="DE"/></style:default-style>{paragraphs}</office:styles>'
        '<office:automatic-styles><style:page-layout style:name="A4">'
        '<style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm" '
        'fo:margin="1cm"/></style:page-layout></office:automatic-styles>'
        '<office:master-styles><style:master-page style:name="Standard" '
        'style:page-layout-name="A4"/></office:master-styles></office:document-styles>'
    )
    manifest = (
        f'<?xml version="1.0" encoding="UTF-8"?><manifest:manifest {_NS} manifest:version="1.3">'
        f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{MIMETYPE}"/>'
        '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
        '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
        "</manifest:manifest>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, zipfile.ZIP_STORED)
        zf.writestr("content.xml", content, zipfile.ZIP_DEFLATED)
        zf.writestr("styles.xml", styles, zipfile.ZIP_DEFLATED)
        zf.writestr("META-INF/manifest.xml", manifest, zipfile.ZIP_DEFLATED)
    return out.getvalue()


def packing_template() -> bytes:
    return core_api.table_document_template(
        "Packliste",
        [
            ("Von:", "{object_date_from}"),
            ("Bis:", "{object_date_to}"),
            ("Ort:", "{object_location}"),
        ],
        [
            core_api.TableColumn("Gepackt", "{line_packed}", "1.8cm"),
            core_api.TableColumn("Menge", "{line_qty} {line_unit}", "2.6cm", right=True),
            core_api.TableColumn("Nummer", "{line_ref}", "3.0cm"),
            core_api.TableColumn("Artikel", "{line_label}", "6.8cm"),
            core_api.TableColumn("Preis", "{line_price}", "2.3cm", right=True),
        ],
        recipient=(),
        letter=False,
    )


def label_template() -> bytes:
    def card(side: str) -> list[Paragraph]:
        return [
            ("Name", f"{{{side}_name}}"),
            ("Preis", f"{{{side}_price}}"),
            ("Klein", f"{{{side}_note}}"),
        ]

    return cards("labels", "5.4cm", card("left"), card("right"))


def _line(label: str, length: int) -> str:
    return f"{label} " + "_" * length


def slip_template() -> bytes:
    def card(copy: str) -> list[Paragraph]:
        return [
            ("Titel", "Bestellung {slip_number}"),
            ("Klein", f"{{mycompany_name}} · {{object_subject}} · {copy}"),
            ("Feld", _line("Name:", 34)),
            ("Feld", _line("Telefon:", 32)),
            ("Feld", _line("E-Mail:", 33)),
            ("Feld", "{slip_item}"),
            ("Feld", "_" * 41),
            ("Feld", "{slip_note}"),
            ("Feld", "_" * 41),
            ("Feld", _line("Menge:", 8) + "  " + _line("Preis €:", 12)),
            ("Feld", _line("Anzahlung €:", 8) + "  ☐ bar  ☐ Karte"),
            ("Feld", "☐ Abholung  ☐ Versand  " + _line("bis", 12)),
            ("Feld", _line("Datum, Unterschrift:", 21)),
            ("Hinweis", "Die Angaben dienen nur dazu, die Bestellung auszuführen."),
        ]

    return cards("slips", "13.3cm", card("für uns"), card("für Kunden"))


def receipt_template() -> bytes:
    def card(copy: str) -> list[Paragraph]:
        return [
            ("Titel", "Beleg {slip_number}"),
            ("Klein", "{mycompany_name}, {mycompany_address}, {mycompany_zip} {mycompany_town}"),
            ("Klein", f"{copy} · Kasse ausgefallen"),
            ("Feld", _line("Datum:", 14) + "  " + _line("Uhrzeit:", 9)),
            ("Feld", "Menge, Artikel, Betrag:"),
            *[("Feld", "_" * 41)] * 3,
            ("Feld", _line("Summe €:", 14) + "  bar bezahlt"),
            ("Hinweis", "{object_note}"),
        ]

    return cards("slips", "8.9cm", card("für uns"), card("für Kunden"))


def cash_report_template() -> bytes:
    return core_api.table_document_template(
        "Kassenbericht {object_date}",
        [("Markt:", "{object_subject}"), ("Ort:", "{object_location}")],
        [
            core_api.TableColumn("Posten", "{line_label}", "12.5cm"),
            core_api.TableColumn("Betrag", "{line_amount} €", "4.0cm", right=True),
        ],
        totals=[
            ("Kassenbestand laut Rechnung", "{object_expected} €"),
            ("Kassenbestand gezählt", "{object_counted} €"),
            ("Differenz", "{object_difference} €"),
        ],
        recipient=(),
        after_table=("{object_note}", "Gezählt von: ____________________   Datum: ____________"),
        letter=False,
    )


async def cash_report(
    session: AsyncSession, settings, market: Market, row: Closing, expected: Decimal
) -> bytes:
    money = core_api.format_money
    values = {
        "object_subject": market.name,
        "object_location": market.location or "",
        "object_date": core_api.format_date(row.day),
        "object_expected": money(expected),
        "object_counted": money(row.counted),
        "object_difference": money(row.counted - expected),
        "object_note": row.note or "",
    }
    items = [
        ("Wechselgeld am Anfang", row.opening),
        ("Barverkäufe laut PayPal POS", row.cash_sales),
        ("Einlagen", row.paid_in),
        ("Entnahmen und Ausgaben", -row.paid_out),
    ]
    return await core_api.render_document(
        session,
        settings,
        kind="maerkte.kassenbericht",
        values=values,
        rows={"items": [{"line_label": a, "line_amount": money(v)} for a, v in items]},
    )


def register(ctx: ModuleContext) -> None:
    subject = {"object_subject": "Name des Markts"}
    slips = {"slips": {"slip_number": "Laufende Nummer"}}
    ctx.add_document_kind(
        "packliste",
        "Packliste für einen Markt",
        variables=subject
        | {
            "object_date_from": "Erster Tag",
            "object_date_to": "Letzter Tag",
            "object_location": "Ort",
        },
        rows={
            "items": {
                "line_packed": "Kästchen, abgehakt oder leer",
                "line_qty": "Menge",
                "line_unit": "Einheit",
                "line_ref": "Artikelnummer",
                "line_label": "Bezeichnung",
                "line_price": "Marktpreis",
            }
        },
        default_template=packing_template,
    )
    ctx.add_document_kind(
        "preisschilder",
        "Preisschilder für einen Markt",
        rows={
            "labels": {
                f"{side}_{name}": f"{text} ({where})"
                for side, where in (("left", "linkes Schild"), ("right", "rechtes Schild"))
                for name, text in (("name", "Artikel"), ("price", "Preis"), ("note", "Zusatz"))
            }
        },
        default_template=label_template,
    )
    ctx.add_document_kind(
        "bestellzettel",
        "Bestellzettel für einen Markt",
        variables=subject,
        rows={
            "slips": slips["slips"]
            | {
                "slip_item": "Feld für den Artikel mit Linie (Einstellungen)",
                "slip_note": "Feld für Wünsche mit Linie (Einstellungen)",
            }
        },
        default_template=slip_template,
    )
    ctx.add_document_kind(
        "kassenbericht",
        "Kassenbericht eines Markttags",
        variables=subject
        | {
            "object_date": "Tag",
            "object_location": "Ort",
            "object_expected": "Kassenbestand laut Rechnung",
            "object_counted": "Kassenbestand gezählt",
            "object_difference": "Differenz",
            "object_note": "Notiz",
        },
        rows={"items": {"line_label": "Posten", "line_amount": "Betrag"}},
        default_template=cash_report_template,
    )
    ctx.add_document_kind(
        "notbelege",
        "Belege für den Ausfall der Kasse",
        variables=subject | {"object_note": "Hinweis für Kleinunternehmer"},
        rows=slips,
        default_template=receipt_template,
    )


def _labels(found) -> list[dict[str, str]]:
    """Ein Schild je Artikel; Varianten mit gleichem Preis teilen sich eines."""
    groups: dict[tuple, list] = {}
    for row, item in found:
        key = (item.parent_id or item.id, assortment.price_of(row, item))
        groups.setdefault(key, []).append(item)
    labels = []
    for (_, price), items in groups.items():
        single = items[0].variant_label if len(items) == 1 else None
        labels.append((items[0].name, core_api.format_money(price) + " €", single or ""))
    if len(labels) % 2:
        labels.append(("", "", ""))
    keys = ("name", "price", "note")
    return [
        {f"left_{k}": v for k, v in zip(keys, left, strict=True)}
        | {f"right_{k}": v for k, v in zip(keys, right, strict=True)}
        for left, right in zip(labels[::2], labels[1::2], strict=True)
    ]


async def render(session: AsyncSession, settings, market: Market, kind: Kind, count: int) -> bytes:
    values = {"object_subject": market.name}
    if kind in ("packliste", "preisschilder"):
        found = await assortment.entries(session, market.id)
        if not found:
            raise service.MarketError("Das Sortiment ist noch leer")
        if kind == "preisschilder":
            rows = {"labels": _labels(found)}
        else:
            values["object_date_from"] = core_api.format_date(market.date_from)
            values["object_date_to"] = core_api.format_date(market.date_to)
            values["object_location"] = market.location or ""
            rows = {
                "items": [
                    {
                        "line_packed": "☑" if row.packed else "☐",
                        "line_qty": core_api.format_number(row.quantity),
                        "line_unit": item.unit_label,
                        "line_ref": item.number,
                        "line_label": item.display_name,
                        "line_price": core_api.format_money(assortment.price_of(row, item)) + " €",
                    }
                    for row, item in found
                ]
            }
    else:
        company = await core_api.company(session)
        if company and company.small_business:
            values["object_note"] = company.small_business_note
        letter = "B" if kind == "bestellzettel" else "N"
        fields = {}
        if kind == "bestellzettel":
            conf = await core_api.module_settings(session, settings, MaerkteSettings)
            for key, label in (
                ("slip_item", conf.slip_item_label),
                ("slip_note", conf.slip_note_label),
            ):
                fields[key] = _line(f"{label}:", 40 - len(label))
        rows = {"slips": [{"slip_number": f"{letter}{n}"} | fields for n in range(1, count + 1)]}
    return await core_api.render_document(
        session, settings, kind=f"maerkte.{kind}", values=values, rows=rows
    )
