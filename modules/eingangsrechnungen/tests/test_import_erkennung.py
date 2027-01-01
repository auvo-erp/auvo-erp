"""Erkennung ohne Datenbank: E-Rechnung in CII und UBL, ZUGFeRD, Text-PDF."""

from datetime import date
from decimal import Decimal as D

from import_samples import IBAN, TEXT_INVOICE, cii_xml, make_pdf, ubl_xml, zugferd_pdf

from auvo_erp_eingangsrechnungen.intake import einvoice, textpdf
from auvo_erp_eingangsrechnungen.intake.extract import extract


def test_cii_xrechnung():
    ex = extract(cii_xml(), "x.xml")
    assert ex.format == "xrechnung_cii" and ex.recognized and ex.kind == "invoice"
    assert ex.number == "RE-2026-0815"
    assert ex.invoice_date == date(2026, 11, 3)
    assert ex.due_date == date(2026, 12, 3)
    assert (ex.service_date, ex.service_date_end) == (date(2026, 10, 1), date(2026, 10, 31))
    assert ex.iban == IBAN and ex.payment_reference == "RE-2026-0815"
    assert (ex.skonto_percent, ex.skonto_days) == (D("2.00"), 14)
    assert ex.supplier == {
        "name": "Papierwerk Muster GmbH",
        "street": "Musterstraße 1",
        "postal_code": "10115",
        "city": "Berlin",
        "country": "DE",
        "vat_id": "DE123456789",
        "email": "rechnung@papierwerk.example.com",
        "phone": "+49 30 1234567",
        "contact_name": "Erika Beispiel",
        "iban": IBAN,
        "bic": "BYLADEM1001",
    }
    papier, buch, rabatt = ex.lines
    assert (papier.name, papier.quantity, papier.unit_price, papier.tax_rate) == (
        "Kopierpapier A4, 500 Blatt",
        D(10),
        D("4.5000"),
        D(19),
    )
    assert papier.unit == "C62" and papier.supplier_item_number == "KP-500"
    assert papier.gtin == "4000000000017"
    assert (buch.unit_price, buch.tax_rate) == (D("20.0000"), D(7))
    assert (rabatt.name, rabatt.unit_price, rabatt.tax_rate) == ("Treuerabatt", D("-5.00"), D(19))
    assert ex.taxes == {D("19.00"): D("7.60"), D("7.00"): D("1.40")}
    assert (ex.total_net, ex.total_gross) == (D("60.00"), D("69.00"))


def test_cii_gutschrift():
    ex = extract(cii_xml(type_code="381"))
    assert ex.kind == "credit_note"


def test_ubl_rechnung_mit_basismenge():
    ex = extract(ubl_xml(), "u.xml")
    assert ex.format == "xrechnung_ubl" and ex.number == "UBL-77"
    assert ex.due_date == date(2026, 12, 20)
    assert ex.supplier["name"] == "Schrauben Schmidt KG"
    assert ex.supplier["tax_number"] == "215/123/45678"
    assert ex.supplier["vat_id"] == "DE987654321"
    assert ex.payment_reference == "Kd 4711 UBL-77"
    (line,) = ex.lines
    # 5,00 je 100 Stück
    assert (line.quantity, line.unit_price, line.supplier_item_number) == (
        D(300),
        D("0.0500"),
        "M6-20",
    )
    assert ex.total_gross == D("17.85")


def test_ubl_gutschrift():
    ex = extract(ubl_xml("GS-1", credit=True))
    assert ex.kind == "credit_note" and ex.lines[0].quantity == D(300)
    assert "Gutschrift zu Rechnung UBL-76" in ex.hints


def test_unsicheres_xml_wird_abgelehnt():
    evil = b"""<?xml version="1.0"?>
<!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100">&x;</rsm:CrossIndustryInvoice>"""
    assert einvoice.parse_einvoice(evil) is None
    assert extract(evil).format == "none"
    assert extract(b"<html>keine Rechnung</html>").format == "none"
    assert extract(b"Hallo").format == "none"


def test_zugferd_pdf():
    ex = extract(zugferd_pdf(cii_xml("ZF-1")), "z.pdf")
    assert ex.format == "zugferd" and ex.number == "ZF-1" and len(ex.lines) == 3


def test_text_pdf_mit_positionen():
    ex = extract(make_pdf(TEXT_INVOICE), "t.pdf")
    assert ex.format == "pdf_text" and ex.recognized, ex.hints
    assert ex.number == "RE 2026-4711"
    assert ex.invoice_date == date(2026, 11, 14) and ex.due_date == date(2026, 11, 28)
    assert (ex.total_net, ex.total_gross) == (D("136.90"), D("162.91"))
    assert ex.supplier["name"] == "Druckerei Beispiel GmbH"
    assert ex.supplier["street"] == "Hauptstraße 5" and ex.supplier["city"] == "Leipzig"
    assert ex.supplier["vat_id"] == "DE111222333" and ex.iban == IBAN
    assert [(ln.name, ln.quantity, ln.unit_price, ln.tax_rate) for ln in ex.lines] == [
        ("Flyer DIN A5, 4/4-farbig", D(2), D("45.5000"), D("19.00")),
        ("Visitenkarten 85x55 beidseitig, matt", D(500), D("0.0800"), D("19.00")),
        ("Versandkosten", D(1), D("5.9000"), D("19.00")),
    ]
    assert ex.taxes == {D("19.00"): D("26.01")} and not ex.prices_gross


def test_text_positionen_gehen_nicht_auf():
    # Nettobetrag passt nicht zur Summe der Positionen: eine Zeile aus den Summen (3a)
    text = "\n".join(TEXT_INVOICE).replace("136,90 €", "150,00 €")
    ex = textpdf.from_text(text)
    assert ex.recognized
    (line,) = ex.lines
    assert line.unit_price == D("150.00") and line.tax_rate == D("19.00")
    assert any(h.startswith("Positionen nicht erkannt") for h in ex.hints)


def test_eigene_angaben_gelten_nicht_als_lieferant():
    own = frozenset({"DE111222333", IBAN})
    ex = textpdf.from_text("\n".join(TEXT_INVOICE), own)
    assert "vat_id" not in ex.supplier and ex.iban is None


def test_pdf_ohne_rechnung():
    ex = extract(make_pdf(["Newsletter November", "Viele Grüße"]), "n.pdf")
    assert ex.format == "pdf_text" and not ex.recognized


def test_zahlen_und_betraege():
    assert textpdf.parse_amount("1.234,56") == D("1234.56")
    assert textpdf.parse_amount("625,-") == D("625.00")
    assert textpdf.parse_amount("12.50") == D("12.50")
    assert textpdf.iban_valid(IBAN) and not textpdf.iban_valid("DE02120300000000202052")


# ---------- seit 0.54: Zahlungsbedingungen, Leistungsdatum, Kopf als Tabelle ----------

WAWI_INVOICE = """\
Sportartikel Beispiel GmbH * Werkstr. 4 * 63329 Egelsbach D-63329 Egelsbach
Käufer GmbH                                       Tel.: 06103 123456
Lieferweg 2                                       Mail: info@sport-beispiel.example
12345 Musterstadt                                 Web: www.sport-beispiel.example
                                                  Auftragsnummer    45.299
Rechnung      2.607.739                           Auftragsdatum   20.11.2026
                                                  Rechnungsnummer 2.607.739
                                                  Rechnungsdatum  25.11.2026
                                                  Lieferdatum     24.11.2026
Pos.  Artikel                          Menge VK-Preis      Wert
1     Allwetterjacke Team               3 ST    20,00     60,00
2     Regenhose Team                    2 ST    20,42     40,84
                                       Netto Gesamtwert      100,84 EUR
                                       zzgl. 19,00% MwSt auf 100,84 19,16 EUR
                                       Bruttorechnungswert   120,00 EUR
Wir bitten Sie, den Rechnungsbetrag unter Angabe der Rechnungsnummer innerhalb von 10
Tagen ohne
Abzug auf unser Konto zu überweisen.
Ust.Ident.Nr. DE111222333 IBAN: DE02 1203 0000 0000 2020 51
"""


def test_warenwirtschaft_kopf_und_frist():
    ex = textpdf.from_text(WAWI_INVOICE)
    assert ex.recognized, ex.hints
    assert ex.number == "2607739"  # ohne Tausenderpunkte
    assert ex.invoice_date == date(2026, 11, 25)  # nicht das Auftragsdatum davor
    assert ex.service_date == date(2026, 11, 24) and ex.service_date_end is None
    assert ex.due_date == date(2026, 12, 5)  # 10 Tage nach Rechnungsdatum
    assert ex.skonto_percent is None
    s = ex.supplier
    assert (s["name"], s["street"], s["postal_code"], s["city"]) == (
        "Sportartikel Beispiel GmbH",
        "Werkstr. 4",
        "63329",
        "Egelsbach",  # ohne „D-63329 Egelsbach“ aus der Spalte daneben
    )
    assert len(ex.lines) == 2


SHOP_INVOICE = """\
Textil Beispiel GmbH - Otto-Hahn-Straße 27 - 59423 Unna Internet: www.textil.example
Käufer GmbH
Rechnung
Beleg-Nr.  115-IN0001          Datum:     14.04.2026
Pos. Menge Bezeichnung                         Einzel            Gesamt
1      2 T-Shirt Kids 140                        1,97              3,94
2      1 Versandkosten Paketdienst               6,90              6,90
Nettosumme                       EUR                              10,84
Zzgl.      19,00 % MwSt          EUR                               2,06
Gesamtsumme                      EUR                              12,90
Zeitpunkt der Lieferung: 04.2026
8 Tage 2% Skonto 30 Tage netto
Zahlungsbedingung: 8 Tag(e) 2% Skonto bis zum 22.04.2026 12,64 EUR
30 Tag(e) ohne Abzug bis zum 14.05.2026 12,90 EUR
Bestellt von: einkauf@kaeufer.example
Verwendungszweck: 115-IN0001 / 4711
"""


def test_skonto_leistungsmonat_und_netto_mit_abstand():
    ex = textpdf.from_text(SHOP_INVOICE, frozenset({"@kaeufer.example"}))
    assert ex.recognized and ex.number == "115-IN0001"
    assert (ex.total_net, ex.total_gross) == (D("10.84"), D("12.90"))
    assert len(ex.lines) == 2  # Netto gefunden, Positionen gehen auf
    assert (ex.skonto_percent, ex.skonto_days) == (D("2.00"), 8)
    assert ex.due_date == date(2026, 5, 14)
    assert (ex.service_date, ex.service_date_end) == (date(2026, 4, 1), date(2026, 4, 30))
    assert ex.payment_reference == "115-IN0001 / 4711"
    assert ex.supplier["city"] == "Unna"
    assert "email" not in ex.supplier  # eigene Adresse (Besteller) zählt nicht


TABLE_INVOICE = """\
Kundenservice Adresse:
Werbemittel Beispiel, Postfach 81 62                    RECHNUNG
25381 Elmshorn
Rechnungsnummer RG-Datum / Lieferdatum Bestell-ID / Referenznummer Versandart
13138280        24-09-2026             ONOQ4CE-59G77-8G1/ 60053841
Menge      Bezeichnung                       Einzelpreis    Gesamtpreis
100        Kugelschreiber mit Gravur               1.45          145.00
1          Standard Shipping                      19.99           19.99
                                                 Netto €         164.99
                                                 MwSt 19%    €    31.35
                                                 Total      €    196.34
Leistungsdatum entspricht Rechnungsdatum. 2 % Skonto bei Zahlung innerhalb von 7 Tagen.
"""


def test_kopf_als_tabelle_und_total():
    ex = textpdf.from_text(TABLE_INVOICE)
    assert ex.recognized, ex.hints
    assert ex.number == "13138280" and ex.invoice_date == date(2026, 9, 24)
    assert (ex.total_net, ex.total_gross) == (D("164.99"), D("196.34"))
    assert ex.service_date == date(2026, 9, 24)
    assert (ex.skonto_percent, ex.skonto_days) == (D("2.00"), 7)
    assert len(ex.lines) == 2


def test_zahlungsbedingungen_grenzen():
    out = textpdf.Extracted(invoice_date=date(2026, 3, 1))
    # unplausibles Skonto und Fälligkeit vor dem Rechnungsdatum werden ignoriert
    textpdf.terms("40 % Skonto innerhalb 8 Tagen. Ohne Abzug bis zum 01.02.2026", out)
    assert out.skonto_percent is None and out.due_date is None
    out = textpdf.Extracted(invoice_date=date(2026, 3, 1))
    textpdf.terms("Leistungszeitraum: 01.02.2026 - 28.02.2026. Zahlbar 14 Tage netto", out)
    assert (out.service_date, out.service_date_end) == (date(2026, 2, 1), date(2026, 2, 28))
    assert out.due_date == date(2026, 3, 15)
    # ohne Rechnungsdatum keine Frist
    out = textpdf.Extracted()
    textpdf.terms("innerhalb von 10 Tagen ohne Abzug", out)
    assert out.due_date is None
