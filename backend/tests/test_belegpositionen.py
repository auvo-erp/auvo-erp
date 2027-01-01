"""Belegpositionen: Rechenregeln, Zeilen für Vorlagen und Vorlage mit Positionen (für Module)."""

import json
import zipfile
from dataclasses import dataclass
from decimal import Decimal as D
from io import BytesIO

from conftest import CSRF, login, make_app
from fastapi.testclient import TestClient

from auvo_erp import core_api
from auvo_erp.documents import odt
from auvo_erp.documents.lines import LineInput, compute_totals, line_total


def item(qty, price, discount="0", rate="19", kind="item") -> LineInput:
    return LineInput(kind, D(qty), D(price), D(discount), D(rate))


# ---------- Rechenregeln ----------


def test_position_mit_rabatt_auf_cent_gerundet():
    assert line_total(item("3", "19.99")) == D("59.97")
    assert line_total(item("3", "19.99", "10")) == D("53.97")  # 53,973 → 53,97
    assert line_total(item("1", "0.125")) == D("0.13")  # kaufmännisch


def test_steuer_je_satz_aus_brutto_herausgerechnet():
    t = compute_totals([item("2", "59.50"), item("1", "10.70", rate="7")], small_business=False)
    assert t.total_gross == D("129.70")
    groups = {g.rate: (g.gross, g.net, g.vat) for g in t.vat_groups}
    assert groups[D(19)] == (D("119.00"), D("100.00"), D("19.00"))
    assert groups[D(7)] == (D("10.70"), D("10.00"), D("0.70"))
    assert t.total_vat == D("19.70") and t.total_net == D("110.00")
    assert t.discount_amount == 0


def test_gesamtrabatt_je_steuersatz():
    t = compute_totals([item("1", "100"), item("1", "50", rate="7")], D("10"), small_business=False)
    assert t.lines_gross == D("150.00")
    assert t.total_gross == D("135.00") and t.discount_amount == D("15.00")
    groups = {g.rate: g for g in t.vat_groups}
    assert groups[D(19)].vat == D("14.37")  # 90 × 19/119
    assert groups[D(7)].vat == D("2.94")  # 45 × 7/107


def test_texte_ueberschriften_und_zwischensummen():
    lines = [
        LineInput("heading"),
        item("1", "10"),
        item("2", "5", kind="free"),
        LineInput("subtotal"),
        LineInput("text"),
        item("1", "7"),
        LineInput("subtotal"),
    ]
    t = compute_totals(lines, small_business=False)
    assert t.line_totals == [None, D("10.00"), D("10.00"), D("20.00"), None, D("7.00"), D("7.00")]
    assert t.total_gross == D("27.00")


def test_kleinunternehmer_ohne_steuer():
    t = compute_totals([item("1", "119"), item("1", "10", rate="7")], small_business=True)
    assert t.total_gross == t.total_net == D("129.00")
    assert t.total_vat == 0 and t.vat_groups == []


def test_leerer_beleg():
    t = compute_totals([], small_business=False)
    assert t.total_gross == 0 and t.vat_groups == [] and t.line_totals == []


# ---------- Zeilen für Vorlagen ----------


@dataclass
class Line:
    """Wie eine gespeicherte Position eines Moduls."""

    kind: str
    name: str | None = None
    description: str | None = None
    item_number: str | None = None
    quantity: D = D(0)
    unit: str | None = None
    unit_price_gross: D = D(0)
    discount_percent: D = D(0)
    tax_rate: D = D(19)


LINES = [
    Line("heading", name="Textil"),
    Line("item", "T-Shirt", "Brustdruck", "10001", D(10), "C62", D("11.90"), D(10)),
    Line("free", "Druckvorstufe", None, None, D(1), "LS", D("59.50")),
    Line("subtotal"),
    Line("text", description="Lieferung frei Haus"),
]


def test_zeilen_und_summen_fuer_die_vorlage():
    values, rows = core_api.line_values(LINES, D(5), small_business=False)
    lines = rows["lines"]
    assert [r["line_pos"] for r in lines] == ["", "1", "2", "", ""]
    shirt = lines[1]
    assert shirt["line_fulldesc"] == "T-Shirt\nBrustdruck" and shirt["line_ref"] == "10001"
    assert shirt["line_qty"] == "10" and shirt["line_unit"] == "Stück"
    assert shirt["line_up_ttc_locale"] == "11,90" and shirt["line_up_locale"] == "10,00"
    assert shirt["line_discount_percent"] == "10 %" and shirt["line_price_ttc_locale"] == "107,10"
    assert lines[3]["line_product_label"] == "Zwischensumme"
    assert lines[3]["line_price_ttc_locale"] == "166,60"
    assert lines[4]["line_price_ttc_locale"] == "" and lines[4]["line_qty"] == ""
    assert [s["sum_label"] for s in rows["summary"]] == ["Summe Positionen", "Rabatt 5 %"]
    assert values["object_total_ttc_locale"] == "158,27"  # 166,60 − 5 %
    assert rows["vats"] == [
        {"vat_rate": "19", "vat_net_locale": "133,00", "vat_amount_locale": "25,27"}
    ]
    # ohne Gesamtrabatt keine Zeilen im Summenblock; Kleinunternehmer ohne Steuerzeilen
    values, rows = core_api.line_values(LINES, D(0), small_business=True)
    assert rows["summary"] == [] and rows["vats"] == []
    assert values["object_total_vat_locale"] == "0,00"


# ---------- Vorlage mit Positionen ----------

HEAD = [("Angebot Nr.:", "{object_ref}"), ("Datum:", "{object_date}")]


def content(odt_bytes: bytes) -> str:
    with zipfile.ZipFile(BytesIO(odt_bytes)) as zf:
        return zf.read("content.xml").decode()


def test_vorlage_mit_und_ohne_preise_fuellen():
    values, rows = core_api.line_values(LINES, D(5), small_business=False)
    values |= {"object_ref": "A202600001", "object_date": "05.12.2026"}
    filled = content(odt.render(core_api.line_document_template("Angebot", HEAD), values, rows))
    assert "Angebot Nr. A202600001" in filled and "05.12.2026" in filled
    assert "107,10" in filled and "Rabatt 5 %" in filled and "25,27" in filled
    assert "[!--" not in filled

    plain = core_api.line_document_template("Lieferschein", HEAD, prices=False)
    filled = content(odt.render(plain, values, rows))
    assert "Lieferschein Nr. A202600001" in filled and "T-Shirt" in filled
    assert "107,10" not in filled and "Gesamtbetrag" not in filled
    assert "{line_up_ttc_locale}" not in content(plain)

    # eigene Anschrift (Lieferschein an eine Lieferadresse)
    delivery = core_api.line_document_template(
        "Lieferschein", HEAD, prices=False, recipient=("{company_name}", "{object_delivery}")
    )
    filled = content(odt.render(delivery, values | {"object_delivery": "Lagerweg 2"}, rows))
    assert "Lagerweg 2" in filled

    # Rechnung: Absätze nach den Summen und GiroCode (ohne Bild entfernt)
    invoice = core_api.line_document_template(
        "Rechnung", HEAD, after_sums=("{object_payment_note}",), girocode=True
    )
    assert 'draw:name="girocode"' in content(invoice)
    note = {"object_payment_note": "Bitte zahlen bis 19.12.2026"}
    filled = content(odt.render(invoice, values | note, rows, {"girocode": None}))
    assert "Bitte zahlen bis 19.12.2026" in filled and "girocode" not in filled


def test_vorlage_hat_nur_bekannte_platzhalter(db_url, admin_id):
    from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

    own = {
        "object_ref": "Nummer",
        "object_date": "Datum",
        "object_subject": "Betreff",
        "object_text_intro": "Einleitung",
        "object_text_closing": "Schluss",
    }

    class Modul(AuvoModule):
        manifest = ModuleManifest(id="beispiel", name="Beispiel", version="0.1.0")

        def register(self, ctx: ModuleContext) -> None:
            for name, prices in (("angebot", True), ("lieferschein", False)):
                ctx.add_document_kind(
                    name,
                    name.title(),
                    variables=own | core_api.LINE_VARIABLES,
                    rows=core_api.LINE_ROWS,
                    default_template=lambda p=prices: core_api.line_document_template(
                        "Beleg", HEAD, prices=p
                    ),
                )

    app = make_app(db_url, [("beispiel", lambda: Modul)])
    with TestClient(app, headers=CSRF) as c:
        login(c)
        for kind in ("beispiel.angebot", "beispiel.lieferschein"):
            built = c.get(f"/api/document-kinds/{kind}/builtin-template").content
            r = c.post(
                "/api/document-templates",
                data={"data": json.dumps({"kind": kind, "name": "Test"})},
                files={"file": ("beleg.odt", built, odt.MIMETYPE)},
            )
            assert r.status_code == 201, r.text
            check = r.json()["check"]
            assert check["unknown"] == [] and check["unknown_blocks"] == [], kind


# ---------- Negative Beträge (Storno, Gutschrift) ----------


def test_storno_rechnet_gespiegelt():
    lines = [item("1", "100"), item("1", "50", rate="7")]
    original = compute_totals(lines, D("10"), small_business=False)
    negated = [
        LineInput(x.kind, -x.quantity, x.unit_price_gross, x.discount_percent, x.tax_rate)
        for x in lines
    ]
    storno = compute_totals(negated, D("10"), small_business=False)
    assert storno.total_gross == -original.total_gross == D("-135.00")
    assert storno.total_vat == -original.total_vat
    assert storno.discount_amount == D("-15.00")
    assert line_total(item("-1", "0.125")) == D("-0.13")  # symmetrisch gerundet


def test_storno_rabattzeile_mit_vorzeichen():
    lines = [Line("free", "Folierung", quantity=D(-1), unit_price_gross=D(100))]
    _, rows = core_api.line_values(lines, D(10), small_business=False)
    assert [s["sum_value"] for s in rows["summary"]] == ["-100,00 €", "+10,00 €"]
    _, rows = core_api.line_values(
        [Line("free", "x", quantity=D(1), unit_price_gross=D(100))], D(10), small_business=False
    )
    assert rows["summary"][1]["sum_value"] == "−10,00 €"


def test_tabellenvorlage_fuer_module():
    """Brief mit freier Tabelle (z. B. Mahnung): Zeilenschleife, Summen, Absätze danach."""
    columns = [
        core_api.TableColumn("Rechnung", "{item_ref}", "4cm"),
        core_api.TableColumn("Datum", "{item_date}", "3cm"),
        core_api.TableColumn("Offen", "{item_open}", "3cm", right=True),
    ]
    template = core_api.table_document_template(
        "{object_title} Nr. {object_ref}",
        [("Datum:", "{object_date}")],
        columns,
        totals=[("Zinsen", "{object_interest}"), ("Gesamt", "{object_total}")],
        after_table=("{object_payment_term}",),
        girocode=True,
    )
    values = {
        "object_title": "1. Mahnung",
        "object_ref": "M202600001",
        "object_date": "05.12.2026",
        "object_interest": "1,23 €",
        "object_total": "120,23 €",
        "object_payment_term": "Bitte zahlen Sie bis 15.12.2026.",
    }
    rows = {
        "items": [
            {"item_ref": "R202600001", "item_date": "01.11.2026", "item_open": "100,00 €"},
            {"item_ref": "R202600002", "item_date": "02.11.2026", "item_open": "19,00 €"},
        ]
    }
    filled = content(odt.render(template, values, rows, {"girocode": None}))
    for text in ("1. Mahnung Nr. M202600001", "R202600001", "R202600002", "19,00 €"):
        assert text in filled
    assert "120,23 €" in filled and "Bitte zahlen Sie bis 15.12.2026." in filled
    assert "row.items" not in filled and "girocode" not in filled
