"""Tests mit dem Plugin des Kerns (echte Testdatenbank, angemeldeter Admin).

Dolibarr wird mit `MemorySource` nachgebildet (Tabellen als Listen von Zeilen, erfundene
Beispieldaten); eine MariaDB braucht weder die Entwicklung noch die CI.
"""

from datetime import date, datetime
from decimal import Decimal as D

import pytest
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from auvo_erp_rechnungen import RechnungenModul

from auvo_erp_dolibarr_import import DolibarrImportModul
from auvo_erp_dolibarr_import import api as import_api
from auvo_erp_dolibarr_import.config import DolibarrSettings
from auvo_erp_dolibarr_import.source import MemorySource

pytest_plugins = ["auvo_erp.testing"]


@pytest.fixture
def module_candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("rechnungen", lambda: RechnungenModul),
        ("dolibarr", lambda: DolibarrImportModul),
    ]


EFORMAT = (
    'a:1:{s:7:"options";a:3:{s:4:"auto";s:11:"Automatisch";s:7:"zugferd";s:7:"ZUGFeRD";'
    's:9:"xrechnung";s:9:"XRechnung";}}'
)
OPTIONS = 'a:1:{s:7:"options";a:2:{s:1:"1";s:6:"Gastro";s:1:"2";s:8:"Handwerk";}}'


def line(rowid, invoice, qty, subprice, tax=19, **extra):
    return {
        "rowid": rowid,
        "fk_facture": invoice,
        "qty": D(qty),
        "subprice": D(subprice),
        "tva_tx": D(tax),
        "remise_percent": D(0),
        "rang": rowid,
        "product_type": 0,
    } | extra


def invoice(rowid, ref, soc, day, total, status=2, kind=0, **extra):
    total = D(total)
    net = (total / D("1.19")).quantize(D("0.01"))
    return {
        "rowid": rowid,
        "ref": ref,
        "type": kind,
        "fk_soc": soc,
        "datef": day,
        "date_lim_reglement": day,
        "fk_statut": status,
        "total_ttc": total,
        "total_ht": net,
        "total_tva": total - net,
        "remise_percent": D(0),
    } | extra


def dolibarr_tables() -> dict[str, list[dict]]:
    return {
        "const": [
            {"name": "FACTURE_ADDON", "value": "mod_facture_mercure"},
            {"name": "FACTURE_MERCURE_MASK_INVOICE", "value": "R{yyyy}{00000}"},
        ],
        "c_country": [{"rowid": 1, "code": "DE"}, {"rowid": 2, "code": "AT"}],
        "c_typent": [{"id": 2, "code": "TE_SMALL"}, {"id": 8, "code": "TE_PRIVATE"}],
        "c_payment_term": [{"rowid": 1, "code": "30D", "nbjour": 30, "type_cdr": 0}],
        "c_units": [{"rowid": 1, "code": "P"}, {"rowid": 2, "code": "H"}],
        "c_paiement": [{"id": 2, "code": "VIR"}, {"id": 4, "code": "LIQ"}],
        "extrafields": [
            {
                "name": "branche",
                "label": "Branche",
                "type": "select",
                "elementtype": "societe",
                "param": OPTIONS,
                "pos": 1,
            },
            {
                "name": "kundenseit",
                "label": "Kunde seit",
                "type": "date",
                "elementtype": "societe",
                "param": "",
                "pos": 2,
            },
            {
                "name": "trenner",
                "label": "Abschnitt",
                "type": "separate",
                "elementtype": "societe",
                "param": "",
                "pos": 3,
            },
            {
                "name": "lfxleitwegid",
                "label": "AuvoERechnungEfLeitwegId",
                "type": "varchar",
                "elementtype": "societe",
                "param": "",
                "pos": 4,
            },
            {
                "name": "lfxeformat",
                "label": "AuvoERechnungEfEFormat",
                "type": "select",
                "elementtype": "societe",
                "param": EFORMAT,
                "pos": 5,
            },
            {
                "name": "lfxsupplierno",
                "label": "AuvoERechnungEfSupplierNo",
                "type": "varchar",
                "elementtype": "societe",
                "param": "",
                "pos": 6,
            },
            {
                "name": "auvori_customer_no",
                "label": "AuvoRechnungsimportEfCustomerNo",
                "type": "varchar",
                "elementtype": "societe",
                "param": "",
                "pos": 7,
            },
            {
                "name": "newsletter",
                "label": "Newsletter",
                "type": "boolean",
                "elementtype": "socpeople",
                "param": "",
                "pos": 1,
            },
            {
                "name": "farbe",
                "label": "Farbe",
                "type": "varchar",
                "elementtype": "product",
                "param": "",
                "pos": 1,
            },
        ],
        "societe": [
            {
                "rowid": 1,
                "nom": "Muster Werbetechnik GmbH",
                "client": 1,
                "fournisseur": 0,
                "code_client": "000001",
                "address": "Hauptstraße 1\nHinterhaus",
                "zip": "10115",
                "town": "Berlin",
                "fk_pays": 1,
                "email": "info@example.com",
                "fk_typent": 2,
                "cond_reglement": 1,
                "status": 1,
                "note_private": "<p>Guter Kunde</p>",
            },
            {
                "rowid": 2,
                "nom": "Erika Beispiel",
                "client": 3,
                "fournisseur": 0,
                "code_client": "000002",
                "address": "Weg 2",
                "zip": "1234",
                "town": "Ort",
                "fk_pays": 1,
                "email": "erika(at)example",
                "fk_typent": 8,
                "status": 1,
            },
            {
                "rowid": 3,
                "nom": "Folien Lieferant AG",
                "client": 0,
                "fournisseur": 1,
                "code_fournisseur": "SU00001",
                "status": 1,
            },
            {
                "rowid": 4,
                "nom": "Alte Firma KG",
                "client": 1,
                "fournisseur": 0,
                "code_client": "000075",
                "status": 0,
            },
            {
                "rowid": 6,
                "nom": "Werbe Partner GmbH",
                "client": 1,
                "fournisseur": 1,
                "code_client": "000010",
                "code_fournisseur": "SU00002",
                "status": 1,
            },
            {
                "rowid": 5,
                "nom": "Test Kunde",
                "client": 1,
                "fournisseur": 0,
                "code_client": "100001",
                "status": 1,
            },
        ],
        "societe_extrafields": [
            {
                "fk_object": 1,
                "branche": "2",
                "kundenseit": date(2019, 5, 1),
                "lfxleitwegid": "04011000-12345-67",
                "lfxeformat": "0",
                "lfxsupplierno": "K-4711",
                "auvori_customer_no": "17",
            },
            {"fk_object": 4, "lfxleitwegid": None, "lfxeformat": "zugferd"},
        ],
        "socpeople": [
            {
                "rowid": 10,
                "fk_soc": 1,
                "civility": "MR",
                "firstname": "Max",
                "lastname": "Muster",
                "email": "max@example.com",
                "statut": 1,
            },
            {
                "rowid": 11,
                "fk_soc": 1,
                "civility": "MME",
                "firstname": None,
                "lastname": "Alt",
                "statut": 0,
            },
        ],
        "socpeople_extrafields": [{"fk_object": 10, "newsletter": "1"}],
        "product": [
            {
                "rowid": 100,
                "ref": "SHIRT",
                "label": "T-Shirt",
                "fk_product_type": 0,
                "price_ttc": D("19.99"),
                "tva_tx": D("19.000"),
                "fk_unit": 1,
                "tosell": 0,  # wie in Dolibarr üblich: nur Varianten verkäuflich
                "tobuy": 0,
                "barcode": "4006381333931",
                "description": "Baumwolle<br>160 g",
            },
            {
                "rowid": 101,
                "ref": "SHIRT-S",
                "barcode": "020000000035",
                "label": "T-Shirt S",
                "fk_product_type": 0,
                "price_ttc": D("19.99"),
                "tva_tx": D(19),
                "tosell": 1,
                "tobuy": 1,
            },
            {
                "rowid": 102,
                "ref": "SHIRT-XL",
                "label": "T-Shirt XL",
                "fk_product_type": 0,
                "price_ttc": D("21.99"),
                "tva_tx": D(19),
                "tosell": 0,
                "tobuy": 0,
            },
            {
                "rowid": 103,
                "ref": "MONTAGE",
                "label": "Montage",
                "fk_product_type": 1,
                "price_ttc": D("59.50"),
                "tva_tx": D(19),
                "fk_unit": 2,
                "tosell": 1,
                "tobuy": 0,
                "barcode": "123",
            },
            {
                "rowid": 104,
                "ref": "ALT",
                "label": "Altartikel",
                "fk_product_type": 0,
                "price_ttc": D("10.55"),
                "tva_tx": D("5.5"),
                "tosell": 0,
                "tobuy": 0,
            },
        ],
        "categorie": [{"rowid": 1, "label": "Textil", "type": 0}],
        "categorie_product": [{"fk_categorie": 1, "fk_product": 100}],
        "product_attribute": [{"rowid": 1, "ref": "SIZE", "label": "Größe"}],
        "product_attribute_value": [
            {"rowid": 1, "fk_product_attribute": 1, "ref": "S", "value": "S"},
            {"rowid": 2, "fk_product_attribute": 1, "ref": "XL", "value": "XL"},
        ],
        "product_attribute_combination": [
            {"rowid": 1, "fk_product_parent": 100, "fk_product_child": 101},
            {"rowid": 2, "fk_product_parent": 100, "fk_product_child": 102},
        ],
        "product_attribute_combination2val": [
            {"fk_prod_combination": 1, "fk_prod_attr": 1, "fk_prod_attr_val": 1},
            {"fk_prod_combination": 2, "fk_prod_attr": 1, "fk_prod_attr_val": 2},
        ],
        "facture": [
            invoice(200, "R202500001", 1, date(2025, 1, 10), "297.50"),
            invoice(
                201, "R202500002", 1, date(2025, 1, 25), "-59.50", kind=2, fk_facture_source=200
            ),
            invoice(205, "R202500003", 1, date(2025, 2, 1), "119.00", status=3),
            invoice(202, "R202600195", 2, date(2026, 3, 1), "119.00", status=1),
            invoice(203, "R202600196", 2, date(2026, 3, 2), "119.00", status=1),
            invoice(204, "(PROV204)", 1, date(2026, 3, 3), "119.00", status=0),
        ],
        "facturedet": [
            line(1, 200, 2, 50, fk_product=103, description="<p>Vor Ort</p>"),
            line(2, 200, 1, 150, label="Folierung"),
            line(3, 201, 1, -50, label="Gutschrift Montage"),
            line(4, 205, 1, 100, label="Beschriftung"),
            line(5, 202, 1, 100, fk_product=102),
            line(6, 203, 1, 100, label="Schild"),
            line(7, 204, 1, 100, label="Entwurf"),
        ],
        "paiement": [
            {
                "rowid": 1,
                "ref": "PAY2501-0001",
                "datep": datetime(2025, 1, 20, 10, 0),
                "fk_paiement": 2,
                "amount": D(200),
                "num_paiement": "Kontoauszug 3",
            },
            {
                "rowid": 2,
                "ref": "PAY2501-0002",
                "datep": datetime(2025, 1, 28, 9, 0),
                "fk_paiement": 4,
                "amount": D(38),
            },
        ],
        "paiement_facture": [
            {"fk_paiement": 1, "fk_facture": 200, "amount": D(200)},
            {"fk_paiement": 2, "fk_facture": 200, "amount": D(38)},
        ],
        "societe_remise_except": [
            {
                "rowid": 1,
                "fk_facture_source": 201,
                "fk_facture": 200,
                "fk_facture_line": None,
                "amount_ttc": D("59.50"),
                "datec": datetime(2025, 1, 26, 8, 0),
            },
        ],
    }


PDFS = {
    ref: b"%PDF-1.4 " + ref.encode()
    for ref in ("R202500001", "R202500002", "R202500003", "R202600195")
}


@pytest.fixture
def dolibarr(monkeypatch):
    """Nachgebildetes Dolibarr; Tests können `source.tables` vor dem Aufruf ändern."""
    source = MemorySource(dolibarr_tables(), PDFS)
    monkeypatch.setattr(import_api, "_open", lambda: source)
    monkeypatch.setattr(
        import_api,
        "load_settings",
        lambda: DolibarrSettings(url="mysql://leser:geheim@dolibarr.invalid/dolibarr"),
    )
    return source
