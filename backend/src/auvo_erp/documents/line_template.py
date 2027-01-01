"""Vorlagen für Belege mit Positionen (Angebot, Auftragsbestätigung, Lieferschein, Rechnung),
im Code erzeugt (keine Binärdatei im Repository). Für Module: `core_api.line_document_template`.

Aufbau: Logo oben rechts; Kopfblock als Tabelle (links Absenderzeile und Anschrift, rechts die
Angaben des Belegs, z. B. Nummer, Datum, Kundennummer); Überschrift „<Titel> Nr. …“,
Betreff, Anrede, Einleitung; Positionstabelle (Pos., Beschreibung, Menge, E-Preis, Rabatt,
Gesamt, brutto; ohne Preise nur Pos., Beschreibung, Menge); Summenblock mit Zwischensumme und
Rabatt (nur wenn vorhanden), Gesamtbetrag und enthaltener Umsatzsteuer je Satz (bei
Kleinunternehmern stattdessen der Hinweis); Schlusstext, Gruß; Fußzeile mit Firmen-, Kontakt-
und Bankdaten. Platzhalter wie in Dolibarr (Zeilen: `lines.LINE_ROWS`).
"""

import io
import struct
import zipfile
import zlib
from collections.abc import Sequence
from dataclasses import dataclass

MIMETYPE = "application/vnd.oasis.opendocument.text"

_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
    'office:version="1.3"'
)


def _png_placeholder() -> bytes:
    """1×1 Pixel, transparent: Platzhalter für das Logo."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        return struct.pack(">I", len(data)) + kind + data + crc

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _p(style: str, content: str) -> str:
    return f'<text:p text:style-name="{style}">{content}</text:p>'


def _cell(content: str, style: str = "Zelle") -> str:
    return (
        f'<table:table-cell table:style-name="{style}" office:value-type="string">'
        f"{content}</table:table-cell>"
    )


def _columns(table: str, widths: list[str]) -> str:
    return "".join(
        f'<table:table-column table:style-name="{table}.{i}"/>' for i in range(len(widths))
    )


def _column_styles(table: str, total: str, widths: list[str]) -> str:
    styles = (
        f'<style:style style:name="{table}" style:family="table">'
        f'<style:table-properties style:width="{total}" table:align="left"/></style:style>'
    )
    for i, w in enumerate(widths):
        styles += (
            f'<style:style style:name="{table}.{i}" style:family="table-column">'
            f'<style:table-column-properties style:column-width="{w}"/></style:style>'
        )
    return styles


HEAD_WIDTHS = ["9.5cm", "3.5cm", "3.5cm"]
LINE_WIDTHS = ["1.1cm", "7.4cm", "1.8cm", "2.2cm", "1.6cm", "2.4cm"]
PLAIN_WIDTHS = ["1.1cm", "12.4cm", "3cm"]
SUM_WIDTHS = ["12.1cm", "4.4cm"]


def _automatic_styles() -> str:
    cell = (
        '<style:style style:name="Zelle" style:family="table-cell">'
        '<style:table-cell-properties fo:padding="0.08cm" fo:border="none"/></style:style>'
        '<style:style style:name="Kopf" style:family="table-cell">'
        '<style:table-cell-properties fo:padding="0.08cm" fo:background-color="#e8edf2"'
        ' fo:border-bottom="0.5pt solid #8a96a3"/></style:style>'
        '<style:style style:name="Linie" style:family="table-cell">'
        '<style:table-cell-properties fo:padding="0.08cm"'
        ' fo:border-bottom="0.5pt solid #d0d6dc"/></style:style>'
        '<style:style style:name="Summe" style:family="table-cell">'
        '<style:table-cell-properties fo:padding="0.08cm"'
        ' fo:border-top="0.8pt solid #333333"/></style:style>'
    )
    return (
        cell
        + _column_styles("KopfTabelle", "16.5cm", HEAD_WIDTHS)
        + _column_styles("Positionen", "16.5cm", LINE_WIDTHS)
        + _column_styles("PositionenOhnePreis", "16.5cm", PLAIN_WIDTHS)
        + _column_styles("Summen", "16.5cm", SUM_WIDTHS)
    )


def _styles() -> str:
    para = [
        ("Standard", "", ""),
        (
            "Absender",
            'fo:margin-bottom="0.2cm"',
            'fo:font-size="7pt" style:text-underline-style'
            '="solid" style:text-underline-width="auto" style:text-underline-color="font-color"',
        ),
        ("Info", "", 'fo:font-size="9pt"'),
        (
            "Titel",
            'fo:margin-top="1cm" fo:margin-bottom="0.15cm"',
            'fo:font-size="14pt" fo:font-weight="bold"',
        ),
        ("Betreff", 'fo:margin-bottom="0.5cm"', 'fo:font-weight="bold"'),
        ("Text", 'fo:margin-bottom="0.4cm" fo:line-height="125%"', ""),
        ("TabKopf", "", 'fo:font-size="9pt" fo:font-weight="bold"'),
        ("TabKopfRechts", 'fo:text-align="end"', 'fo:font-size="9pt" fo:font-weight="bold"'),
        ("Tab", "", 'fo:font-size="9.5pt"'),
        ("TabRechts", 'fo:text-align="end"', 'fo:font-size="9.5pt"'),
        ("SummeRechts", 'fo:text-align="end"', 'fo:font-size="10pt"'),
        ("GesamtRechts", 'fo:text-align="end"', 'fo:font-size="11pt" fo:font-weight="bold"'),
        ("Hinweis", 'fo:margin-top="0.3cm"', 'fo:font-size="9pt"'),
        ("Fuss", "", 'fo:font-size="7.5pt" fo:color="#555555"'),
    ]
    paragraph_styles = "".join(
        f'<style:style style:name="{name}" style:family="paragraph">'
        + (f"<style:paragraph-properties {pp}/>" if pp else "")
        + (f"<style:text-properties {tp}/>" if tp else "")
        + "</style:style>"
        for name, pp, tp in para
    )
    footer_cols = [
        [
            "{mycompany_name}",
            "{mycompany_address}",
            "{mycompany_zip} {mycompany_town}",
            "Inhaber: {mycompany_managers}",
        ],
        [
            "Tel. {mycompany_phone}",
            "{mycompany_email}",
            "{mycompany_web}",
            "St.-Nr. {mycompany_idprof1}",
        ],
        [
            "{object_bank_label}",
            "IBAN {object_bank_iban}",
            "BIC {object_bank_bic}",
            "USt-IdNr. {mycompany_vatnumber}",
        ],
    ]
    footer = (
        '<table:table table:name="Fuss" table:style-name="FussTabelle">'
        '<table:table-column table:number-columns-repeated="3"/><table:table-row>'
        + "".join(
            '<table:table-cell office:value-type="string">'
            + "".join(_p("Fuss", line) for line in col)
            + "</table:table-cell>"
            for col in footer_cols
        )
        + "</table:table-row></table:table>"
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-styles {_NS}>'
        "<office:font-face-decls>"
        '<style:font-face style:name="Liberation Sans"'
        ' svg:font-family="&apos;Liberation Sans&apos;" style:font-family-generic="swiss"/>'
        "</office:font-face-decls><office:styles>"
        '<style:default-style style:family="paragraph">'
        '<style:paragraph-properties fo:margin-top="0cm" fo:margin-bottom="0cm"/>'
        '<style:text-properties style:font-name="Liberation Sans" fo:font-size="10.5pt"'
        ' fo:language="de" fo:country="DE"/></style:default-style>'
        f"{paragraph_styles}</office:styles>"
        "<office:automatic-styles>"
        '<style:page-layout style:name="A4">'
        '<style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm"'
        ' fo:margin-top="1.5cm" fo:margin-bottom="1cm" fo:margin-left="2.5cm"'
        ' fo:margin-right="2cm"/>'
        '<style:footer-style><style:header-footer-properties fo:min-height="1.6cm"'
        ' fo:margin-top="0.5cm"/></style:footer-style></style:page-layout>'
        '<style:style style:name="FussTabelle" style:family="table">'
        '<style:table-properties style:width="16.5cm" table:align="left"/></style:style>'
        "</office:automatic-styles><office:master-styles>"
        '<style:master-page style:name="Standard" style:page-layout-name="A4">'
        f"<style:footer>{footer}</style:footer></style:master-page>"
        "</office:master-styles></office:document-styles>"
    )


# Anschrift links im Kopf: Rechnungsadresse des Kunden aus dem Kern
RECIPIENT = (
    "{company_name}",
    "{contact_fullname}",
    "{company_address}",
    "{company_zip} {company_town}",
    "{company_country}",  # nur bei Kunden im Ausland
)


def _head(head: Sequence[tuple[str, str]], recipient: Sequence[str]) -> str:
    sender = "{mycompany_name} · {mycompany_address} · {mycompany_zip} {mycompany_town}"
    left = _p("Absender", sender) + "".join(_p("Standard", line) for line in recipient)
    return (
        '<table:table table:name="KopfTabelle" table:style-name="KopfTabelle">'
        + _columns("KopfTabelle", HEAD_WIDTHS)
        + "<table:table-row>"
        + _cell(left)
        + _cell("".join(_p("Info", label) for label, _ in head))
        + _cell("".join(_p("Info", value) for _, value in head))
        + "</table:table-row></table:table>"
    )


def _lines(prices: bool) -> str:
    head = ["Pos.", "Beschreibung", "Menge", "E-Preis", "Rabatt", "Gesamt"]
    if not prices:
        head = head[:3]
    right = {2, 3, 4, 5}
    header = "".join(
        _cell(_p("TabKopfRechts" if i in right else "TabKopf", h), "Kopf")
        for i, h in enumerate(head)
    )
    if prices:
        row = [
            _p("Tab", "[!-- BEGIN row.lines --]{line_pos}"),
            _p("Tab", "{line_fulldesc}"),
            _p("TabRechts", "{line_qty} {line_unit}"),
            _p("TabRechts", "{line_up_ttc_locale}"),
            _p("TabRechts", "{line_discount_percent}"),
            _p("TabRechts", "{line_price_ttc_locale}[!-- END row.lines --]"),
        ]
    else:
        row = [
            _p("Tab", "[!-- BEGIN row.lines --]{line_pos}"),
            _p("Tab", "{line_fulldesc}"),
            _p("TabRechts", "{line_qty} {line_unit}[!-- END row.lines --]"),
        ]
    table = "Positionen" if prices else "PositionenOhnePreis"
    return (
        f'<table:table table:name="Positionen" table:style-name="{table}">'
        + _columns(table, LINE_WIDTHS if prices else PLAIN_WIDTHS)
        + f"<table:table-header-rows><table:table-row>{header}</table:table-row>"
        + "</table:table-header-rows>"
        + "<table:table-row>"
        + "".join(_cell(c, "Linie") for c in row)
        + "</table:table-row></table:table>"
    )


def _sums() -> str:
    def row(label: str, value: str, style: str = "SummeRechts", cell: str = "Zelle") -> str:
        return (
            "<table:table-row>"
            + _cell(_p(style, label), cell)
            + _cell(_p(style, value), cell)
            + "</table:table-row>"
        )

    return (
        '<table:table table:name="Summen" table:style-name="Summen">'
        + _columns("Summen", SUM_WIDTHS)
        + row("[!-- BEGIN row.summary --]{sum_label}", "{sum_value}[!-- END row.summary --]")
        + row("Gesamtbetrag", "{object_total_ttc_locale} €", "GesamtRechts", "Summe")
        + row(
            "[!-- BEGIN row.vats --]enthaltene Umsatzsteuer {vat_rate} % auf {vat_net_locale} €",
            "{vat_amount_locale} €[!-- END row.vats --]",
        )
        + "</table:table>"
    )


def _sums_block() -> list[str]:
    return [_p("Standard", ""), _sums(), _p("Hinweis", "{mycompany_vat_note}")]


def _girocode() -> str:
    """Rahmen für den GiroCode; ohne Bankverbindung oder Betrag entfernt ihn der Kern."""
    return (
        '<text:p text:style-name="Standard">'
        '<draw:frame draw:name="girocode" text:anchor-type="as-char"'
        ' svg:width="3cm" svg:height="3cm" draw:z-index="1">'
        '<draw:image xlink:href="Pictures/logo.png" xlink:type="simple" xlink:show="embed"'
        ' xlink:actuate="onLoad"/></draw:frame></text:p>'
    )


def line_document_template(
    title: str,
    head: Sequence[tuple[str, str]],
    *,
    prices: bool = True,
    recipient: Sequence[str] = RECIPIENT,
    after_sums: Sequence[str] = (),
    girocode: bool = False,
) -> bytes:
    """Vorlage als .odt. title: z. B. "Angebot" (Überschrift „Angebot Nr. {object_ref}“);
    head: Angaben rechts im Kopf als (Beschriftung, Platzhalter), z. B.
    [("Angebot Nr.:", "{object_ref}"), ("Datum:", "{object_date}")]; prices=False für
    Belege ohne Preise (Lieferschein): ohne Preisspalten und Summen; recipient: Zeilen der
    Anschrift links (Standard: Kunde mit Rechnungsadresse), z. B. für eine Lieferanschrift
    ("{company_name}", "{contact_fullname}", "{object_delivery_address}"); after_sums: Absätze
    nach den Summen, z. B. ("{object_deductions}", "{object_payment_note}") für Rechnungen;
    girocode: Bild `girocode` (EPC-QR, `render_document(payment=…)`) nach diesen Absätzen."""
    body = [
        _head(head, recipient),
        _p("Titel", f"{title} Nr. {{object_ref}}"),
        _p("Betreff", "{object_subject}"),
        _p("Text", "{contact_salutation},"),
        _p("Text", "{object_text_intro}"),
        _lines(prices),
        *(_sums_block() if prices else []),
        *(_p("Text", text) for text in after_sums),
        *([_girocode()] if girocode else []),
    ]
    return _package(body)


def _logo() -> str:
    return (
        '<text:p text:style-name="Standard">'
        '<draw:frame draw:name="logo" text:anchor-type="paragraph" svg:x="11.5cm" svg:y="0cm"'
        ' svg:width="5cm" svg:height="2cm" draw:z-index="0">'
        '<draw:image xlink:href="Pictures/logo.png" xlink:type="simple" xlink:show="embed"'
        ' xlink:actuate="onLoad"/></draw:frame></text:p>'
    )


def _package(parts: Sequence[str], extra_styles: str = "", *, closing: bool = True) -> bytes:
    """Logo, Leerzeilen, die Teile des Belegs, Schlusstext und Gruß als .odt-Datei."""
    end = [
        _p("Text", ""),
        _p("Text", "{object_text_closing}"),
        _p("Text", "Mit freundlichen Grüßen"),
        _p("Standard", "{myuser_fullname}"),
        _p("Standard", "{mycompany_name}"),
    ]
    body = "".join(
        [
            _logo(),
            _p("Text", ""),
            _p("Text", ""),
            *parts,
            *(end if closing else []),
        ]
    )
    content = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {_NS}>'
        f"<office:automatic-styles>{_automatic_styles()}{extra_styles}"
        "</office:automatic-styles>"
        f"<office:body><office:text>{body}</office:text></office:body>"
        "</office:document-content>"
    )
    manifest = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"'
        ' manifest:version="1.3">\n'
        f' <manifest:file-entry manifest:full-path="/" manifest:media-type="{MIMETYPE}"/>\n'
        ' <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>\n'
        ' <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>\n'
        ' <manifest:file-entry manifest:full-path="Pictures/logo.png"'
        ' manifest:media-type="image/png"/>\n'
        "</manifest:manifest>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, zipfile.ZIP_STORED)
        zf.writestr("content.xml", content, zipfile.ZIP_DEFLATED)
        zf.writestr("styles.xml", _styles(), zipfile.ZIP_DEFLATED)
        zf.writestr("Pictures/logo.png", _png_placeholder(), zipfile.ZIP_DEFLATED)
        zf.writestr("META-INF/manifest.xml", manifest, zipfile.ZIP_DEFLATED)
    return out.getvalue()


@dataclass(frozen=True)
class TableColumn:
    """Spalte einer Tabellenvorlage: Überschrift, Platzhalter der Zeile, Breite, rechtsbündig."""

    label: str
    value: str  # z. B. "{item_ref}"
    width: str = "3cm"
    right: bool = False


def table_document_template(
    heading: str,
    head: Sequence[tuple[str, str]],
    columns: Sequence[TableColumn],
    *,
    row: str = "items",
    totals: Sequence[tuple[str, str]] = (),
    recipient: Sequence[str] = RECIPIENT,
    after_table: Sequence[str] = (),
    girocode: bool = False,
    letter: bool = True,
) -> bytes:
    """Brief mit einer Tabelle (z. B. Mahnung mit den offenen Rechnungen) als .odt.

    heading: Überschrift, z. B. "{object_title} Nr. {object_ref}"; head: Angaben rechts im
    Kopf wie bei `line_document_template`; columns: Spalten (zusammen höchstens 16,5 cm), die
    Zeilen kommen aus der Zeilenschleife `row` (`[!-- BEGIN row.<row> --]`); totals: Zeilen
    unter der Tabelle als (Beschriftung, Platzhalter), die letzte fett (z. B. Gesamtbetrag);
    after_table: Absätze danach (z. B. Zahlungsaufforderung); girocode: Bild `girocode`;
    letter: mit Anrede und Gruß, sonst nur das Dokument (seit 0.71)."""
    widths = [c.width for c in columns]
    header = "".join(
        _cell(_p("TabKopfRechts" if c.right else "TabKopf", c.label), "Kopf") for c in columns
    )
    cells = []
    for i, c in enumerate(columns):
        value = c.value
        if i == 0:
            value = f"[!-- BEGIN row.{row} --]{value}"
        if i == len(columns) - 1:
            value = f"{value}[!-- END row.{row} --]"
        cells.append(_cell(_p("TabRechts" if c.right else "Tab", value), "Linie"))
    table = (
        '<table:table table:name="Tabelle" table:style-name="Tabelle">'
        + _columns("Tabelle", widths)
        + f"<table:table-header-rows><table:table-row>{header}</table:table-row>"
        + "</table:table-header-rows>"
        + f"<table:table-row>{''.join(cells)}</table:table-row></table:table>"
    )
    sums = ""
    if totals:
        rows = []
        for i, (label, value) in enumerate(totals):
            last = i == len(totals) - 1
            style, cell = ("GesamtRechts", "Summe") if last else ("SummeRechts", "Zelle")
            rows.append(
                "<table:table-row>"
                + _cell(_p(style, label), cell)
                + _cell(_p(style, value), cell)
                + "</table:table-row>"
            )
        sums = (
            '<table:table table:name="Summen" table:style-name="Summen">'
            + _columns("Summen", SUM_WIDTHS)
            + "".join(rows)
            + "</table:table>"
        )
    parts = [
        _head(head, recipient),
        _p("Titel", heading),
        _p("Betreff", "{object_subject}"),
        *(
            [_p("Text", "{contact_salutation},"), _p("Text", "{object_text_intro}")]
            if letter
            else []
        ),
        table,
        *([_p("Standard", ""), sums] if sums else []),
        *(_p("Text", text) for text in after_table),
        *([_girocode()] if girocode else []),
    ]
    return _package(parts, _column_styles("Tabelle", "16.5cm", widths), closing=letter)
