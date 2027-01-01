"""Import aus Dateien (0.92): Tabellen lesen und Zelltexte umwandeln, ohne Datenbank."""

import io
import zipfile
from datetime import date, datetime
from decimal import Decimal

import pytest
from openpyxl import Workbook

from auvo_erp.imports import table, values
from auvo_erp.imports.registry import ImportColumn
from auvo_erp.imports.runner import build_rows, suggest
from auvo_erp.imports.table import TableError, read_rows, read_table


def xlsx(rows, change=None) -> bytes:
    book = Workbook()
    for row in rows:
        book.active.append(row)
    if change:
        change(book)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
@pytest.mark.parametrize("delimiter", [";", ",", "\t", "|"])
def test_zeichensatz_und_trennzeichen(encoding, delimiter):
    text = "\r\n".join(delimiter.join(z) for z in [("Firma", "Ort"), ("Müller", "Köln")])
    t = read_table(text.encode(encoding))
    assert t.headers == ["Firma", "Ort"]
    assert t.rows == [(2, ["Müller", "Köln"])]


def test_csv_besonderheiten():
    t = read_table(
        b'sep=;\r\n\r\nName;;Notiz\r\n"A; B";x;"eins\r\nzwei"\r\n;;\r\n\'+49 1;;a\x00b;zuviel\r\n'
    )
    assert t.headers == ["Name", "Spalte 2", "Notiz", "Spalte 4"]
    # Zeilennummern wie in der Tabellenkalkulation (Umbruch in der Zelle zählt nicht)
    assert t.rows == [(4, ["A; B", "x", "eins\nzwei", ""]), (6, ["+49 1", "", "ab", "zuviel"])]


def test_excel_werte():
    def change(book):
        sheet = book.active
        sheet["B2"].number_format = "00000"
        sheet["C2"].number_format = "0%"
        book.create_sheet("Zweites")

    t = read_table(
        xlsx(
            [
                ["Name", "PLZ", "Satz", "Preis", "Datum", "Zeit", "Ja", "Formel", "Fehler"],
                ["A", 1067, 0.19, 1234.5, date(2026, 5, 1), datetime(2026, 5, 1, 9, 30), True,
                 "=1+1", "#N/A"],
                [],
                ["B", 10, 1, 12.0, None, None, False, None, None],
            ],
            change,
        )
    )  # fmt: skip
    assert t.rows == [
        (2, ["A", "01067", "19", "1234,5", "2026-05-01", "2026-05-01 09:30", "ja", "", ""]),
        (4, ["B", "10", "1", "12", "", "", "nein", "", ""]),
    ]
    assert t.notes == ["Gelesen wird nur das erste Tabellenblatt „Sheet“"]


def _zip(files) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    return out.getvalue()


@pytest.mark.parametrize(
    ("content", "part"),
    [
        (b"", "leer"),
        (b" \r\n ", "leer"),
        (b";;\r\n;", "leer"),
        (b"Name;Ort\r\n", "keine Daten"),
        (b"\xd0\xcf\x11\xe0rest", ".xls"),
        (b"%PDF-1.7", "Keine Tabelle"),
        (b"PK\x03\x04kaputt", "beschädigt"),
        (xlsx([["a"], ["b"]])[:-400], "beschädigt"),
        (_zip({"content.xml": "<a/>"}), "Keine Excel-Datei"),
        (_zip({"xl/workbook.xml": '<!DOCTYPE a [<!ENTITY b "c">]><a/>'}), "unerlaubte"),
        (_zip({"xl/workbook.xml": "<a/>"}), "beschädigt"),
        (("a;" * 250 + "\r\n1").encode(), "Spalten"),
    ],
)
def test_unlesbare_dateien(content, part):
    with pytest.raises(TableError, match=part):
        read_table(content)


def test_zeilen_ohne_ueberschriften_oben():
    """Umsatzlisten: Text über der Tabelle, auch mit anderem Trennzeichen (seit 0.99)."""
    text = (
        "Umsatzanzeige, erstellt am 01.12.2026\n\nKonto;DE00\n"
        + "Datum;Betrag;Zweck\n1;2;a, b\n" * 2
    )
    t = read_rows(text.encode())
    assert t.rows[0] == (1, ["Umsatzanzeige, erstellt am 01.12.2026"])
    assert t.rows[2:4] == [(4, ["Datum", "Betrag", "Zweck"]), (5, ["1", "2", "a, b"])]
    assert read_rows(xlsx([["Konto"], ["a", "b"]])).rows == [(1, ["Konto"]), (2, ["a", "b"])]
    for content, part in ((b"", "leer"), (b"a;b\n" * 5002, "5000"), (b"%PDF-1.7", "Keine Tabelle")):
        with pytest.raises(TableError, match=part):
            read_rows(content)


def test_grenzen(monkeypatch):
    with pytest.raises(TableError, match="5000"):
        read_table(b"a\n" + b"1\n" * 5001)
    assert len(read_table(b"a\n" + b"1\n" * 5000).rows) == 5000
    monkeypatch.setattr(table, "MAX_UNPACKED", 1000)
    with pytest.raises(TableError, match="entpackt"):
        read_table(xlsx([["a"], ["b"]]))
    monkeypatch.setattr(table, "MAX_BYTES", 10)
    with pytest.raises(TableError, match="zu groß"):
        read_table(b"a\n" * 10)


@pytest.mark.parametrize(
    ("text", "point", "expected"),
    [
        ("12,50", None, "12.50"),
        ("12.50", None, "12.50"),
        ("1.234,56 €", None, "1234.56"),
        ("1,234.56", None, "1234.56"),
        ("1.234.567", None, "1234567"),
        ("1.234", False, "1234"),
        ("1.234", True, "1.234"),
        ("0.500", None, "0.500"),
        ("19 %", None, "19"),
        ("-3", None, "-3"),
        ("EUR 5", None, "5"),
        ("1 234,5", None, "1234.5"),
    ],
)
def test_zahlen(text, point, expected):
    assert values.decimal(text, point) == Decimal(expected)


@pytest.mark.parametrize("text", ["abc", "1.234", "1,2,3", "1.23.4", "", "12a", "1e5"])
def test_keine_zahl(text):
    with pytest.raises(ValueError, match="„"):
        values.decimal(text)


def test_punkt_je_spalte():
    assert values.point_is_decimal(["5", "1.234", "9.99"]) is True
    assert values.point_is_decimal(["1.234", "9,99"]) is False
    assert values.point_is_decimal(["1.234", "7"]) is None


def test_weitere_werte():
    assert values.integer("30 Tage") == 30 and values.integer("14,00") == 14
    assert values.boolean("X") and not values.boolean("Nein") and not values.boolean("-")
    assert values.day("31.12.2026") == values.day("2026-12-31") == date(2026, 12, 31)
    assert values.moment("31.12.2026 08:15") == datetime(2026, 12, 31, 8, 15)
    assert values.many("a, b;a") == ["a", "b"]
    for fn, text in [
        (values.integer, "1,5"),
        (values.boolean, "vielleicht"),
        (values.day, "31.02.2026"),
        (values.day, "01.01.0026"),
    ]:
        with pytest.raises(ValueError, match="„"):
            fn(text)


COLUMNS = [
    ImportColumn("name", "Name", aliases=("Firma",)),
    ImportColumn("street", "Straße"),
    ImportColumn("price", "Preis", "decimal"),
    ImportColumn("unit", "Einheit", "choice", choices={"m2": ("Quadratmeter", "m²", "qm")}),
]


def test_zuordnung_vorschlagen():
    headers = ["FIRMA", "Strasse", "Name", "Sonstiges", "VK"]
    assert suggest(headers, COLUMNS, {}) == {0: "name", 1: "street"}
    # gemerkt geht vor, „“ heißt nicht übernehmen, unbekannte Angaben zählen nicht
    remembered = {"firma": "", "vk": "price", "sonstiges": "weg", "name": "name"}
    assert suggest(headers, COLUMNS, remembered) == {1: "street", 2: "name", 4: "price"}


def test_zeilen_umwandeln():
    t = read_table(b"N;P;E\nA;1.234;qm\nB;2,5;Meter\n;;\nC;;")
    rows = build_rows(t, {0: "name", 1: "price", 2: "unit"}, COLUMNS)
    assert rows[0].values == {"name": "A", "price": Decimal("1234"), "unit": "m2"}
    assert rows[1].errors == ["Einheit: „Meter“ ist unbekannt (erlaubt: Quadratmeter)"]
    assert (rows[2].line, rows[2].values) == (5, {"name": "C"})
