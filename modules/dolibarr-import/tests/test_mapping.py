"""Umwandlung der Dolibarr-Rohdaten, ohne Datenbank."""

from decimal import Decimal as D

import pytest
from conftest import dolibarr_tables

from auvo_erp_dolibarr_import import mapping as m
from auvo_erp_dolibarr_import.source import MemorySource, SourceError, php_unserialize


def lookups(t) -> m.Lookups:
    return m.Lookups.build(
        t["c_country"], t["c_typent"], t["c_payment_term"], t["c_units"], t["c_paiement"]
    )


def test_php_unserialize_und_html():
    assert php_unserialize('a:1:{s:7:"options";a:1:{i:3;s:5:"Grün";}}') == {"options": {3: "Grün"}}
    assert php_unserialize("b:1;") is True and php_unserialize("N;") is None
    with pytest.raises(ValueError):
        php_unserialize('s:5:"abc";')
    assert m.plain("<p>Zeile&nbsp;1</p><p>Zeile 2<br/>Zeile 3</p>") == "Zeile 1\nZeile 2\nZeile 3"
    assert m.plain("  ") is None


def test_nummernmasken():
    assert m.last_counter(["R202600195", "R202500100", "FA-1"], "R{yyyy}{00000}") == 195
    assert m.last_counter(["FA2501-0007", "FA2412-0099"], "FA{yy}{mm}-{0000}") == 99
    assert m.mask_regex("R{cccc}{0000}") is None  # Kundencode: nicht auswertbar
    assert m.last_counter(["R1"], None) is None
    # Versatz und Rücksetzmonat in der Maske
    assert m.last_counter(["R202600196"], "R{yyyy}{00000+100}") == 196
    assert m.last_counter(["R202600196"], "R{yyyy}{00000@1}") == 196
    # Maske aus den Nummern: häufigste Form gewinnt, Barverkäufe (BV) zählen nicht mit
    refs = ["R202200119", "R202600196", "R202500180", "BV202500001", "000001"]
    assert m.infer_mask(refs) == ("R{yyyy}{00000}", 196)
    assert m.infer_mask(["000001", "X"]) is None
    rows = dolibarr_tables()["societe"]
    assert m.customer_number_range(rows) == (100001, "{nr:06}")
    assert m.customer_number_range(rows, skip=["100001"]) == (75, "{nr:06}")
    assert m.customer_number_range([{"client": 1, "code_client": "CU-1"}]) is None


def test_zusatzfelder():
    t = dolibarr_tables()
    fields = m.extra_fields(t["extrafields"])
    assert [(f.id, f.field_type) for f in fields] == [
        ("societe.branche", "select"),
        ("societe.kundenseit", "date"),
        ("societe.trenner", None),
        ("societe.lfxleitwegid", None),  # in die Stammdaten
        ("societe.lfxeformat", None),
        ("societe.lfxsupplierno", "text"),
        ("societe.auvori_customer_no", None),
        ("socpeople.newsletter", "boolean"),
    ]
    branche, seit, trenner, _, _, supplier_no, _, news = fields
    assert (supplier_no.key, supplier_no.label) == (
        "lieferantennummer_beim_kunden",
        "Unsere Lieferantennummer beim Kunden",
    )
    assert branche.field_type == "select" and branche.options == [
        ("1", "Gastro"),
        ("2", "Handwerk"),
    ]
    assert trenner.field_type is None and "separate" in trenner.note
    hints: list[str] = []
    assert m.extra_values(fields, t["societe_extrafields"][0], hints) == {
        "branche": "2",
        "kundenseit": "2019-05-01",
        "lieferantennummer_beim_kunden": "K-4711",
    }
    assert m.extra_value(branche, "9", hints) is None and "keine Option" in hints[0]
    assert m.extra_value(news, "1", hints) is True
    assert m.field_key("2. Telefon") == "f_2_telefon"


def test_rechnungsformat_aus_auvoerechnung():
    hints: list[str] = []
    assert m.invoice_format("0", "04011000-1", hints) == "xrechnung"
    assert m.invoice_format(None, None, hints) == "zugferd"
    assert m.invoice_format("auto", None, hints) == "zugferd"
    assert m.invoice_format("zugferd", "04011000-1", hints) == "zugferd"
    assert m.invoice_format("xrechnung_cii", None, hints) == "xrechnung"
    assert hints == []
    assert m.invoice_format("xrechnung_ubl", None, hints) == "xrechnung" and "UBL" in hints[0]
    assert m.invoice_format("fax", None, hints) == "pdf"


def test_kunden_firma_person_lieferant():
    t = dolibarr_tables()
    lk = lookups(t)
    firm, person, supplier, old, partner, _ = t["societe"]
    ex = t["societe_extrafields"][0]
    p = m.map_party(firm, lk, [], ex, [(t["socpeople"][1], None)], [], True)
    assert p.data["leitweg_id"] == "04011000-12345-67" and p.data["invoice_format"] == "xrechnung"
    assert p.number == "000001" and p.data["kind"] == "company"
    assert p.data["payment_terms_days"] == 30 and p.data["notes"] == "Guter Kunde"
    assert p.data["addresses"][0] | {} == {
        "kind": "billing",
        "street": "Hauptstraße 1",
        "street2": "Hinterhaus",
        "postal_code": "10115",
        "city": "Berlin",
        "country": "DE",
        "is_default": True,
    }
    contact = p.contacts[0]
    assert contact["salutation"] == "Frau" and contact["notes"] == "In Dolibarr inaktiv"

    p = m.map_party(person, lk, [], None, [], [], True)
    assert p.data["kind"] == "person" and (p.data["first_name"], p.data["last_name"]) == (
        "Erika",
        "Beispiel",
    )
    assert p.data["is_customer"] and p.data["is_prospect"] and p.data["email"] is None
    assert p.data["addresses"] == [] and "erika(at)example" in p.data["notes"]
    assert any("Postleitzahl" in h for h in p.hints) and any("E-Mail" in h for h in p.hints)

    p = m.map_party(supplier, lk, [], None, [], [], True)
    assert p.number is None and p.data["is_supplier"] and not p.data["is_customer"]
    assert p.data["custom"] == {"lieferantennummer": "SU00001"}
    assert m.map_party(old, lk, [], None, [], [], True).archived
    p = m.map_party(partner, lk, [], None, [], [], True)
    assert p.number is None and p.data["is_customer"] and p.data["is_supplier"]
    assert "Kundennummer in Dolibarr: 000010" in p.data["notes"]


def test_artikel_mit_varianten():
    t = dolibarr_tables()
    found = m.items(
        t["product"],
        lookups(t),
        t["categorie"],
        t["categorie_product"],
        t["product_attribute"],
        t["product_attribute_value"],
        t["product_attribute_combination"],
        t["product_attribute_combination2val"],
    )
    assert [i.number for i in found] == ["SHIRT", "MONTAGE", "ALT"]
    shirt, montage, alt = found
    assert shirt.category == "Textil" and shirt.data["tax_rate"] == 19
    # interner Dolibarr-Barcode der Variante: still weggelassen, nur gezählt
    # Grundartikel nicht verkäuflich, aber eine Variante: aktiv; Variante XL archiviert
    assert not shirt.archived
    assert [v.archived for v in shirt.variants] == [False, True]
    assert shirt.internal_barcodes == 1 and shirt.variants[0].ean is None
    assert not any("020000000035" in h for h in shirt.hints)
    assert m.internal_barcode("020000000089") and not m.internal_barcode("4006381333931")
    assert m.gtin_ok("020000000091") and m.internal_barcode(
        "020000000091"
    )  # Prüfziffer zufällig ok
    assert shirt.data["description"] == "Baumwolle\n160 g" and shirt.data["unit"] == "C62"
    assert [(v.number, v.values, v.price_gross) for v in shirt.variants] == [
        ("SHIRT-S", [("Größe", "S", "S")], D("19.9900")),
        ("SHIRT-XL", [("Größe", "XL", "XL")], D("21.9900")),
    ]
    assert montage.data["kind"] == "service" and montage.data["unit"] == "HUR"
    assert "ean" not in montage.data and "Barcode" in montage.hints[0]
    assert alt.archived and alt.data["tax_rate"] == D("5.5")


def test_rechnung_brutto_aus_netto():
    t = dolibarr_tables()
    lk = lookups(t)
    products = {p["rowid"]: p for p in t["product"]}
    lines = [ln for ln in t["facturedet"] if ln["fk_facture"] == 200]
    pays = [(pf, t["paiement"][pf["fk_paiement"] - 1]) for pf in t["paiement_facture"]]
    inv = m.map_invoice(t["facture"][0], lk, lines, products, pays, [])
    first, second = inv.lines
    assert (first.name, first.description, first.unit_price_gross) == (
        "Montage",
        "Vor Ort",
        D("59.5000"),
    )
    assert first.product_ref == "MONTAGE" and second.unit_price_gross == D("178.5000")
    assert inv.totals == (D("297.50"), D("250.00"), D("47.50"))
    assert [(p.method, p.amount) for p in inv.payments] == [
        ("transfer", D("200.00")),
        ("cash", D("38.00")),
    ]
    assert "Kontoauszug 3" in inv.payments[0].note
    credit = m.map_invoice(t["facture"][1], lk, [], products, [], [])
    assert credit.kind == "credit_note" and credit.corrects_dolibarr_id == 200
    assert m.invoice_skip_reason(t["facture"][5]).startswith("Entwurf")
    order = [r["rowid"] for r in m.invoice_order(t["facture"])]
    assert order[-1] == 201  # Gutschriften nach den Rechnungen


def test_quelle_liest_nur_bekannte_tabellen():
    source = MemorySource({"societe": [{"rowid": 1}, {"rowid": 2}]})
    assert source.rows("societe", {"rowid": [2]}) == [{"rowid": 2}]
    with pytest.raises(SourceError):
        source.rows("user")
    with pytest.raises(SourceError):
        source.rows("societe", {"rowid; DROP": [1]})
