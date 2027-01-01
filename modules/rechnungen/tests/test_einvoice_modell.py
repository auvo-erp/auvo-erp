"""Modell und XML ohne Datenbank: Rechenwege, Belegarten, Steuerkategorien, Pflichtangaben.
Jede erzeugte Rechnung muss Schema und KoSIT (EN 16931 bzw. XRechnung 3.0.2) bestehen."""

import asyncio
import random
import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from einvoice_beispiele import COMPANY, address, deduction, inputs, invoice, line, negate, party
from lxml import etree

from auvo_erp_rechnungen.einvoice import cii, model, validate
from auvo_erp_rechnungen.einvoice.model import ItemData

D = Decimal
NS = cii.NS
LEITWEG = "04011000-1234512345-06"


def build(inp, fmt="zugferd"):
    assert model.precheck(inp, fmt) == []
    m, warnings = model.build(inp, fmt)
    xml = cii.to_cii(m)
    assert validate.check_schema(xml) == []
    return m, xml, warnings


def accepted(xml: bytes) -> validate.Report:
    report = asyncio.run(validate.kosit(xml))
    assert report.format_errors == () and report.rule_errors == (), report
    assert report.accepted
    return report


def xp(xml: bytes, path: str) -> list[str]:
    return [str(x) for x in etree.fromstring(xml).xpath(path, namespaces=NS)]


# ---------- Hilfen ----------


def test_leitweg_id_und_ust_idnr():
    assert model.leitweg_id_valid(LEITWEG)
    assert model.leitweg_id_valid("991-12345-73")
    assert not model.leitweg_id_valid("991-12345-06")  # Prüfziffer
    assert not model.leitweg_id_valid("991 12345")
    assert model.is_vat_id("DE 123 456 789") and model.is_vat_id("ATU12345678")
    assert not model.is_vat_id("12/345/67890") and not model.is_vat_id(None)


def test_format_der_rechnung_vor_dem_kunden():
    inv = invoice([line("10.00")])
    assert model.resolve_format(inv, party(invoice_format="xrechnung"), "zugferd") == "xrechnung"
    assert model.resolve_format(inv, party(invoice_format="standard"), "zugferd") == "zugferd"
    assert model.resolve_format(inv, party(invoice_format="standard"), "pdf") == "pdf"
    assert model.resolve_format(inv, party(invoice_format="pdf"), "zugferd") == "pdf"
    inv = replace(inv, einvoice_format="pdf")
    assert model.resolve_format(inv, party(invoice_format="xrechnung"), "zugferd") == "pdf"
    inv = replace(inv, einvoice_format="xrechnung")
    assert model.resolve_format(inv, party(invoice_format="standard"), "pdf") == "xrechnung"


# ---------- Rechnungen ----------


def test_zwei_steuersaetze_zugferd(kosit):
    inv = invoice([line("119.00", "2"), line("10.70", "3", "7", name="Buch", pos=2)])
    m, xml, warnings = build(inputs(inv))
    accepted(xml)
    assert warnings == []
    assert m.type_code == "380" and m.specification == model.SPEC_EN16931
    assert [(v.category, v.rate, v.basis, v.tax) for v in m.vat] == [
        ("S", D(19), D("200.00"), D("38.00")),
        ("S", D(7), D("30.00"), D("2.10")),
    ]
    assert m.totals.grand_total == inv.total_gross == D("270.10")
    assert xp(xml, "//ram:SellerTradeParty/ram:SpecifiedTaxRegistration/ram:ID/@schemeID") == [
        "VA",
        "FC",
    ]
    assert xp(xml, "//ram:SellerTradeParty/ram:SpecifiedLegalOrganization/ram:ID/text()") == [
        "Amtsgericht Musterstadt HRB 12345"
    ]
    assert xp(xml, "//ram:BuyerTradeParty/ram:URIUniversalCommunication/ram:URIID/@schemeID") == [
        "EM"
    ]
    assert xp(xml, "//ram:SpecifiedTradeSettlementPaymentMeans/ram:TypeCode/text()") == ["58"]


def test_xrechnung_mit_leitweg_id(kosit):
    inv = invoice([line("59.50", "4")], customer_reference="Bestellung 4711")
    p = party(leitweg_id=LEITWEG, invoice_format="xrechnung")
    m, xml, _ = build(inputs(inv, p), "xrechnung")
    accepted(xml)
    assert m.specification == model.SPEC_XRECHNUNG and m.business_process == model.PEPPOL_PROCESS
    assert xp(xml, "//ram:BuyerReference/text()") == [LEITWEG]
    assert xp(xml, "//ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID/text()") == [
        "Bestellung 4711"
    ]
    assert xp(xml, "//ram:BuyerTradeParty/ram:URIUniversalCommunication/ram:URIID/@schemeID") == [
        "0204"
    ]
    assert xp(xml, "//ram:DefinedTradeContact/ram:PersonName/text()") == ["Erika Muster"]


def test_abweichende_leitweg_id_nur_im_inland(kosit):
    inv = invoice([line("10.00")], leitweg_id="991-12345-73")
    p = party(leitweg_id=LEITWEG)
    assert model.leitweg_id(inputs(inv, p)) == "991-12345-73"
    p = party(leitweg_id=LEITWEG, country="AT")
    assert model.leitweg_id(inputs(inv, p)) == ""


def test_rabatte_und_negative_position(kosit):
    lines = [
        line("19.99", "7", discount="5"),
        line("3.33", "3", "7", name="Aufkleber", pos=2),
        line("-5.00", name="Gutschein", pos=3),
    ]
    inv = invoice(lines, discount="3", customer_reference="KR-1")
    m, xml, _ = build(inputs(inv), "xrechnung")
    accepted(xml)
    reasons = [a.reason for a in m.allowances]
    assert "Gutschein" in reasons and "Rabatt 3 %" in reasons
    assert all(ln.net_amount > 0 for ln in m.lines)  # BR-27
    assert m.totals.grand_total == inv.total_gross
    assert m.totals.tax_total == inv.total_vat


def test_rundung_viele_rechnungen(kosit):
    """Zufällige Brutto-Rechnungen: Summen wie im Kern, KoSIT ohne Fehler (BR-CO-10…17)."""
    rnd = random.Random(20261208)
    rates = ["19", "7", "0"]
    for i in range(150):
        lines = []
        for pos in range(1, rnd.randint(1, 9) + 1):
            price = D(rnd.randint(1, 50000)) / 100
            qty = D(rnd.choice(["1", "2", "3", "0.5", "1.25", "7", "12", "0.333"]))
            disc = rnd.choice(["0", "0", "2.5", "10", "33"])
            lines.append(line(str(price), str(qty), rnd.choice(rates), discount=disc, pos=pos))
        inv = invoice(lines, discount=rnd.choice(["0", "0", "1.5", "5"]), number=f"T-{i}")
        if inv.total_gross <= 0:
            continue
        m, xml, _ = build(inputs(inv))
        accepted(xml)
        assert m.totals.grand_total == inv.total_gross, i
        assert m.totals.tax_total == inv.total_vat, i


def test_kleinunternehmer(kosit):
    company = replace(COMPANY, small_business=True, vat_id=None, register_number=None)
    inv = invoice([line("50.00", "2", "19")], small_business=True)
    m, xml, _ = build(inputs(inv, company=company))
    accepted(xml)
    assert [(v.category, v.rate, v.tax) for v in m.vat] == [("E", D(0), D("0.00"))]
    assert m.vat[0].exemption_reason == company.small_business_note
    # ohne USt-IdNr. und Register: Steuernummer als Kennung (BR-CO-26) und als FC
    assert xp(xml, "//ram:SellerTradeParty/ram:ID/text()") == ["12/345/67890"]
    assert xp(xml, "//ram:SellerTradeParty/ram:SpecifiedTaxRegistration/ram:ID/@schemeID") == ["FC"]


def test_storno_wird_gutschrift(kosit):
    original = invoice([line("100.00", "3"), line("12.34", "1", "7", pos=2)])
    storno = negate(original)
    m, xml, _ = build(inputs(storno, corrected=("R2026-00042", date(2026, 12, 8))))
    accepted(xml)
    assert m.type_code == "381"
    assert m.totals.grand_total == -storno.total_gross > 0
    assert xp(xml, "//ram:InvoiceReferencedDocument/ram:IssuerAssignedID/text()") == ["R2026-00042"]
    assert m.payment_terms == ""  # kein Skonto auf Gutschriften


def test_storno_ohne_bezug_ist_ein_fehler():
    storno = negate(invoice([line("10.00")]))
    assert "Bezug auf die ursprüngliche Rechnung fehlt" in model.precheck(inputs(storno), "zugferd")


def test_abschlag(kosit):
    inv = invoice([line("1190.00", name="Abschlag 30 %")], kind="advance", customer_reference="A")
    m, xml, _ = build(inputs(inv))
    accepted(xml)
    assert m.type_code == "386"
    m, xml, _ = build(inputs(inv), "xrechnung")
    accepted(xml)
    assert m.type_code == "326"  # BR-DE-17


def test_schlussrechnung_mit_abschlaegen(kosit):
    lines = [line("2380.00"), line("107.00", "1", "7", pos=2)]
    deds = (
        deduction("595.00", "500.00", "95.00", "R2026-00010"),
        deduction("238.00", "200.00", "38.00", "R2026-00011"),
    )
    inv = invoice(lines, kind="final", deductions=deds)
    m, xml, _ = build(inputs(inv))
    accepted(xml)
    t = m.totals
    assert (t.grand_total, t.prepaid, t.due_payable) == (D("2487.00"), D("833.00"), D("1654.00"))
    assert t.due_payable == inv.amount_due
    note = dict(m.notes)["AAI"]
    assert "R2026-00010 vom 03.11.2026: netto 500,00 €, USt 19 % 95,00 €" in note
    assert "R2026-00011 vom 03.11.2026" in note
    # CII D16B: nur ein Verweis; mehrere Abschläge stehen in BT-22
    assert xp(xml, "//ram:InvoiceReferencedDocument") == []
    m, xml, _ = build(inputs(invoice(lines, kind="final", deductions=deds[:1])))
    accepted(xml)
    assert xp(xml, "//ram:InvoiceReferencedDocument/ram:IssuerAssignedID/text()") == ["R2026-00010"]
    # Storno der Schlussrechnung: Gutschrift mit gespiegelten Abzügen
    storno = negate(inv)
    m, xml, _ = build(inputs(storno, corrected=("R2026-00042", date(2026, 12, 8))))
    accepted(xml)
    assert (m.totals.prepaid, m.totals.due_payable) == (D("833.00"), D("1654.00"))


def test_skonto_und_leistungszeitraum(kosit):
    inv = invoice(
        [line("238.00")],
        skonto_percent=D("2"),
        skonto_days=7,
        service_date_end=date(2026, 12, 5),
        customer_reference="X",
    )
    m, xml, _ = build(inputs(inv), "xrechnung")
    accepted(xml)
    assert m.payment_terms.endswith("#SKONTO#TAGE=7#PROZENT=2.00#\n")
    assert m.period == (date(2026, 12, 1), date(2026, 12, 5))


@pytest.mark.parametrize(
    ("country", "vat_id", "kind", "expected"),
    [
        ("AT", "ATU12345678", "product", ("K", "VATEX-EU-IC")),
        ("AT", "ATU12345678", "service", ("AE", "VATEX-EU-AE")),
        ("CH", None, "product", ("G", "VATEX-EU-G")),
        ("DE", None, "product", ("E", "")),
    ],
)
def test_steuerkategorien_bei_null_prozent(kosit, country, vat_id, kind, expected):
    item = uuid.uuid4()
    inv = invoice([line("100.00", rate="0", item_id=item)])
    p = party(country=country, vat_id=vat_id)
    m, xml, _ = build(inputs(inv, p, items={item: ItemData(kind=kind, ean="4006381333931")}))
    accepted(xml)
    assert (m.vat[0].category, m.vat[0].exemption_code) == expected
    assert m.vat[0].exemption_reason
    assert m.ship_to_country == ("AT" if expected[0] == "K" else "")
    assert xp(xml, "//ram:SpecifiedTradeProduct/ram:GlobalID/text()") == ["4006381333931"]


@pytest.mark.parametrize(
    ("case", "service", "country", "vat_id", "expected"),
    [
        ("eu", False, "AT", "ATU12345678", ("K", "VATEX-EU-IC")),
        ("eu", True, "AT", "ATU12345678", ("AE", "VATEX-EU-AE")),
        ("export", False, "CH", None, ("G", "VATEX-EU-G")),
        ("export", True, "CH", None, ("O", "VATEX-EU-O")),
        ("reverse", True, "DE", "DE987654321", ("AE", "VATEX-EU-AE")),
        ("exempt", True, "DE", None, ("E", "")),
    ],
)
@pytest.mark.parametrize("fmt", ["zugferd", "xrechnung"])
def test_steuerfall(kosit, fmt, case, service, country, vat_id, expected):
    """Beleg ohne Umsatzsteuer (seit 0.96): Kategorie aus dem Steuerfall, Preise netto, auch mit
    Rabatt und als Storno."""
    reason = "Steuerfrei nach § 4 Nr. 21 UStG" if case == "exempt" else None
    inv = invoice(
        [
            line("23.79", "3", net=True, service=service),
            line("-11.90", net=True, service=service, name="Nachlass", pos=2),
        ],
        discount="10",
        tax_case=case,
        tax_reason=reason,
        customer_reference="Bestellung 7",
    )
    assert inv.total_vat == 0 and inv.total_gross == inv.total_net == Decimal("44.97")
    p = party(country=country, vat_id=vat_id)
    for doc in (inv, negate(inv)):
        corrected = ("R2026-00042", date(2026, 12, 8)) if doc.cancels_id else None
        doc = replace(doc, customer_reference="Bestellung 7")
        inp = inputs(doc, p, corrected=corrected)
        assert model.precheck(inp, fmt) == []
        m, xml, _ = build(inp, fmt)
        accepted(xml)
        assert [(v.category, v.exemption_code) for v in m.vat] == [expected]
        assert xp(xml, "//ram:NetPriceProductTradePrice/ram:ChargeAmount/text()") == ["19.99"]
        if reason:
            assert m.vat[0].exemption_reason == reason


def test_eu_mit_waren_und_leistungen(kosit):
    lines = [line("119.00", net=True), line("59.50", net=True, service=True, pos=2)]
    p = party(country="AT", vat_id="ATU12345678")
    m, xml, _ = build(inputs(invoice(lines, tax_case="eu"), p), "zugferd")
    accepted(xml)
    assert {v.category: v.basis for v in m.vat} == {"K": Decimal(100), "AE": Decimal(50)}
    # abweichende Lieferanschrift im Ausland
    warehouse = address("SK", kind="shipping", postal_code="81101", city="Bratislava")
    p = replace(p, addresses=(*p.addresses, warehouse))
    m, xml, _ = build(inputs(invoice(lines, tax_case="eu"), p), "zugferd")
    accepted(xml)
    assert (m.ship_to_country, m.ship_to_city) == ("SK", "Bratislava")
    # Drittland: nicht steuerbare Leistungen dürfen mit nichts zusammenstehen (BR-O-11)
    with pytest.raises(model.BuildError, match="getrennte Rechnungen"):
        model.build(inputs(invoice(lines, tax_case="export"), party(country="CH")), "zugferd")


def test_steuerfall_pflichtangaben():
    lines = [line("119.00", net=True, service=True)]
    reverse = model.precheck(inputs(invoice(lines, tax_case="reverse"), party()), "zugferd")
    assert any("Kunde 10001: USt-IdNr. fehlt" in e for e in reverse)
    company = replace(COMPANY, tax_number=None)
    export = inputs(invoice(lines, tax_case="export"), party(country="CH"), company=company)
    assert any("Steuernummer fehlt" in e for e in model.precheck(export, "zugferd"))
    goods = invoice([line("119.00", net=True)], tax_case="export")
    company = replace(COMPANY, vat_id=None)
    errors = model.precheck(inputs(goods, party(country="CH"), company=company), "zugferd")
    assert any("USt-IdNr. fehlt (Pflicht in E-Rechnungen für EU" in e for e in errors)


# ---------- Pflichtangaben und Grenzen ----------


def test_pflichtangaben_xrechnung():
    inv = invoice([line("10.00")])
    p = party(email=None, addresses=(address(street="", city=""),), leitweg_id="991-12345-06")
    company = replace(COMPANY, email=None, iban=None)
    inp = inputs(inv, p, company=company, contact=model.SellerContact())
    errors = model.precheck(inp, "xrechnung")
    assert any("Leitweg-ID „991-12345-06“ ist ungültig" in e for e in errors)
    assert any("Ansprechpartner fehlt" in e for e in errors)
    assert any("E-Mail-Adresse in den Firmendaten fehlt" in e for e in errors)
    assert any("IBAN" in e for e in errors)
    assert any("Rechnungsanschrift ohne Straße, Ort" in e for e in errors)
    # ZUGFeRD verlangt weniger
    assert model.precheck(inp, "zugferd") == ["Kunde 10001: Rechnungsanschrift ohne Straße, Ort"]


def test_firmendaten_ohne_steuernummer():
    company = replace(COMPANY, vat_id="12/345", tax_number=None)
    errors = model.precheck(inputs(invoice([line("10.00")]), company=company), "zugferd")
    assert "Firmendaten: Steuernummer oder USt-IdNr. fehlt" in errors
    assert any("ohne Länderkennung" in e for e in errors)


def test_nur_negative_positionen():
    inv = invoice([line("10.00"), line("-10.00", pos=2)])
    with pytest.raises(model.BuildError):
        model.build(inputs(inv), "zugferd")
    inv = invoice([line("-10.00")])
    with pytest.raises(model.BuildError, match="Gutschrift"):
        model.build(inputs(inv), "zugferd")


# ---------- Prüfbericht ----------


def test_formatfehler_und_regelverstoss_unterschieden(kosit):
    inv = invoice([line("10.00")], customer_reference="X")
    _, xml, _ = build(inputs(inv), "xrechnung")
    broken = xml.replace(b"<ram:BuyerReference>X</ram:BuyerReference>", b"")
    report = asyncio.run(validate.kosit(broken))
    assert not report.accepted and report.format_errors == ()
    assert any("BR-DE-15" in e for e in report.rule_errors)

    broken = xml.replace(b"<ram:TypeCode>380</ram:TypeCode>", b"<ram:Foo>x</ram:Foo>", 1)
    assert validate.check_schema(broken)[0].startswith("Formatfehler (Schema)")
    report = asyncio.run(validate.kosit(broken))
    assert report.format_errors and not report.accepted


def test_pruefdienst_nicht_erreichbar(monkeypatch):
    monkeypatch.setenv("AUVO_ERECHNUNG_KOSIT_URL", "http://127.0.0.1:9/")
    with pytest.raises(validate.KositUnavailable):
        asyncio.run(validate.kosit(b"<a/>"))
    assert asyncio.run(validate.kosit_health()) is None


def test_pruefdienst_stand(kosit):
    assert asyncio.run(validate.kosit_health()) == "KoSIT Validator 1.6.3"
