"""Bank 0.5: PayPal-Konten und Aktivitäten als CSV (erfundene Daten): Parser, Konten, Einlesen
mit Gebühren, rein geschäftliche Konten, Umbuchung zum Bankkonto, Regeln nach E-Mail."""

import csv
import io
from datetime import date, timedelta
from decimal import Decimal

import pytest
from camtdata import KONTO, Tx, camt053
from test_bank import account, company, invoice, open_lines, party, upload  # noqa: F401

from auvo_erp_bank import paypal

TODAY = date.today()
OWN = "shop@muster-werbetechnik.example"
HEADER = [
    "Datum", "Uhrzeit", "Zeitzone", "Name", "Typ", "Status", "Währung", "Brutto", "Gebühr",
    "Netto", "Absender E-Mail-Adresse", "Empfänger E-Mail-Adresse", "Transaktionscode",
    "Lieferadresse", "Adress-Status", "Artikelbezeichnung", "Artikelnummer",
    "Versand- und Bearbeitungsgebühr", "Versicherungsbetrag", "Umsatzsteuer", "Option 1 Name",
    "Option 1 Wert", "Option 2 Name", "Option 2 Wert", "Zugehöriger Transaktionscode",
    "Rechnungsnummer", "Zollnummer", "Anzahl", "Empfangsnummer", "Guthaben", "Adresszeile 1",
    "Adresszusatz", "Ort", "Bundesland", "PLZ", "Land", "Telefon", "Betreff", "Hinweis",
    "Ländervorwahl", "Auswirkung auf Guthaben",
]  # fmt: skip
ENGLISH = {
    "Datum": "Date", "Uhrzeit": "Time", "Typ": "Type", "Währung": "Currency", "Brutto": "Gross",
    "Gebühr": "Fee", "Netto": "Net", "Absender E-Mail-Adresse": "From Email Address",
    "Empfänger E-Mail-Adresse": "To Email Address", "Transaktionscode": "Transaction ID",
    "Rechnungsnummer": "Invoice Number", "Guthaben": "Balance", "Betreff": "Subject",
    "Hinweis": "Note", "Auswirkung auf Guthaben": "Balance Impact",
}  # fmt: skip


def row(
    code: str,
    gross: str,
    *,
    on: date = TODAY,
    fee: str = "0,00",
    balance: str = "",
    name: str = "Musterfirma GmbH",
    typ: str = "Website-Zahlung",
    status: str = "Abgeschlossen",
    currency: str = "EUR",
    sender: str = "kunde@musterfirma.example",
    recipient: str = OWN,
    invoice_no: str = "",
    subject: str = "",
    impact: str = "",
    time: str = "10:00:00",
) -> dict:
    if not impact:
        impact = "Soll" if gross.startswith("-") else "Haben"
    return {
        "Datum": on.strftime("%d.%m.%Y"),
        "Uhrzeit": time,
        "Zeitzone": "Europe/Berlin",
        "Name": name,
        "Typ": typ,
        "Status": status,
        "Währung": currency,
        "Brutto": gross,
        "Gebühr": fee,
        "Absender E-Mail-Adresse": sender,
        "Empfänger E-Mail-Adresse": recipient,
        "Transaktionscode": code,
        "Rechnungsnummer": invoice_no,
        "Guthaben": balance,
        "Betreff": subject,
        "Auswirkung auf Guthaben": impact,
    }


def csv_bytes(rows: list[dict], header: list[str] = HEADER, english: bool = False) -> bytes:
    out = io.StringIO()
    names = [ENGLISH.get(h, h) for h in header] if english else header
    w = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    w.writerow(names)
    for r in rows:
        w.writerow([r.get(h, "") for h in header])
    return ("\ufeff" + out.getvalue()).encode()  # mit BOM wie bei PayPal


def payment(code="1AB23456CD7890123", gross="119,00", fee="-2,79", **values) -> dict:
    return row(code, gross, fee=fee, **values)


def withdrawal(code="9ZY87654XW3210987", gross="-500,00", **values) -> dict:
    """Abbuchung auf das eigene Bankkonto."""
    data = {"name": "", "typ": "Allgemeine Abbuchung - Bankkonto", "sender": OWN, "recipient": ""}
    return row(code, gross, **(data | values))


# ---------- Parser ----------


def test_parser_zahlung_gebuehr_und_uebersprungene_zeilen():
    data = csv_bytes(
        [
            payment(balance="116,21", invoice_no="R2026-00001", subject="Bestellung 1001"),
            row(
                "2",
                "-1.234,56",
                name="Druckerei Süd",
                sender=OWN,
                recipient="rechnung@druckerei.example",
                balance="-1.118,35",
                time="11:00:00",
            ),  # fmt: skip
            row("3", "50,00", status="Ausstehend"),
            row("4", "-20,00", currency="USD", typ="Allgemeine Währungsumrechnung"),
            row("5", "-30,00", typ="Zahlung zurückbehalten"),
            row("6", "10,00", impact="Memo"),
            withdrawal(code="7", gross="-100,00", time="12:00:00", balance="-1.218,35"),
        ]
    )
    report = paypal.parse(data, OWN)
    assert (report.pending, report.other) == (1, 3)
    pay, fee, out, bank = report.rows
    assert pay.entry.amount == Decimal("119.00") and pay.ref == "1AB23456CD7890123"
    assert pay.counterparty_email == "kunde@musterfirma.example"
    assert pay.entry.remittance == "Bestellung 1001 Rechnungsnummer R2026-00001"
    assert pay.entry.info == "Website-Zahlung"
    assert fee.fee and fee.entry.amount == Decimal("-2.79") and fee.ref.endswith(":fee")
    assert out.entry.amount == Decimal("-1234.56")
    assert out.counterparty_email == "rechnung@druckerei.example"
    assert bank.counterparty_email == "" and bank.entry.counterparty_name.startswith("PayPal")
    assert report.closing_balance == (Decimal("-1218.35"), TODAY)


def test_parser_englisch_mit_dezimalpunkt_und_fehler():
    r = payment(gross="1,190.00", fee="-2.79", balance="1,187.21")
    r["Datum"] = TODAY.strftime("%d/%m/%Y")
    r["Status"] = "Completed"
    r["Auswirkung auf Guthaben"] = "Credit"
    report = paypal.parse(csv_bytes([r], english=True))
    assert [x.entry.amount for x in report.rows] == [Decimal("1190.00"), Decimal("-2.79")]
    assert report.closing_balance == (Decimal("1187.21"), TODAY)

    assert paypal.looks_like(b'\xef\xbb\xbf"Datum"') and not paypal.looks_like(b" <?xml")
    for bad in (b"", b'"Spalte A","Spalte B"\r\n"1","2"'):
        with pytest.raises(paypal.PaypalError):
            paypal.parse(bad)


# ---------- Konten ----------


def paypal_account(api, email=OWN, **values) -> dict:
    data = {"name": "PayPal", "kind": "paypal", "email": email} | values
    r = api.post("/api/bank/accounts", json=data)
    assert r.status_code == 201, r.text
    return r.json()


def upload_csv(api, data: bytes, status: int = 201, account_id: str | None = None) -> dict:
    form = {"account_id": account_id} if account_id else {}
    r = api.post("/api/bank/imports", files={"file": ("Download.CSV", data, "text/csv")}, data=form)
    assert r.status_code == status, r.text
    return r.json()


def test_paypal_konto_anlegen_und_pruefen(api):
    r = api.post("/api/bank/accounts", json={"name": "PayPal", "kind": "paypal"})
    assert r.status_code == 422 and "email" in r.text
    r = api.post("/api/bank/accounts", json={"name": "Giro"})
    assert r.status_code == 422 and "IBAN fehlt" in r.text
    a = paypal_account(api, email="Shop@Muster-Werbetechnik.example", business_only=True)
    assert (a["kind"], a["iban"], a["email"], a["business_only"]) == (
        "paypal", None, OWN, True,
    )  # fmt: skip
    r = api.post("/api/bank/accounts", json={"name": "PayPal 2", "kind": "paypal", "email": OWN})
    assert r.status_code == 409
    r = api.patch(f"/api/bank/accounts/{a['id']}", json={"business_only": False})
    assert r.status_code == 200 and r.json()["business_only"] is False

    # CSV ohne PayPal-Konto bzw. an ein Bankkonto
    giro = account(api)
    upload_csv(api, csv_bytes([payment()]), 201)
    r = upload_csv(api, csv_bytes([payment()]), 422, account_id=giro["id"])
    assert "PayPal-Konto" in r["detail"]
    paypal_account(api, email="zweites@muster-werbetechnik.example", name="PayPal 2")
    r = upload_csv(api, csv_bytes([payment()]), 422)
    assert "PayPal-Konto wählen" in r["detail"]


# ---------- Einlesen ----------


def test_einlesen_gebuehr_rechnung_und_erneut(api, db_url):
    p = party(api)
    inv = invoice(api, p)
    paypal_account(api, business_only=True)
    data = csv_bytes(
        [
            payment(invoice_no=inv["number"], balance="116,21"),
            # ohne jeden Hinweis: auf einem rein geschäftlichen Konto trotzdem offen
            row(
                "5XY",
                "-12,00",
                name="Bürobedarf Online",
                sender=OWN,
                recipient="verkauf@buero.example",
                time="11:00:00",
                balance="104,21",
            ),  # fmt: skip
        ]
    )
    result = upload_csv(api, data)
    assert (result["business"], result["fees"], result["outgoing"], result["private"]) == (
        2, 1, 1, [],
    )  # fmt: skip
    assert result["balance"] == "104.21"

    lines = {x["amount"]: x for x in open_lines(api)}
    assert set(lines) == {"119.00", "-12.00"}
    pay = lines["119.00"]
    assert pay["counterparty_email"] == "kunde@musterfirma.example"
    assert pay["counterparty_iban"] is None
    assert pay["suggestion"]["preselected"] == [inv["id"]]

    # Gebühr gleich erledigt; ohne Modul Buchhaltung nur mit Notiz
    r = api.get("/api/bank/lines", params={"status": "done"})
    [fee] = r.json()["items"]
    assert (fee["amount"], fee["result"], fee["account"], fee["note"]) == (
        "-2.79", "other", None, "PayPal-Gebühr",
    )  # fmt: skip

    r = api.post(
        f"/api/bank/lines/{pay['id']}/invoices",
        json={"allocations": [{"invoice_id": inv["id"], "amount": "119.00"}], "learn": True},
    )
    assert r.status_code == 200, r.text
    # E-Mail des Kunden als Regel mit Kunde gelernt
    rules = api.get("/api/bank/rules").json()
    assert [(x["kind"], x["pattern"], x["party_id"]) for x in rules] == [
        ("email", "kunde@musterfirma.example", p["id"])
    ]

    # erneut einlesen: nichts doppelt (auch die Gebühr nicht)
    again = upload_csv(api, data)
    assert (again["business"], again["fees"], again["known"]) == (0, 0, 3)


def test_nicht_rein_geschaeftlich_und_regel_nach_email(api):
    paypal_account(api)
    data = csv_bytes(
        [row("P1", "-25,00", name="Streamingdienst", sender=OWN, recipient="abo@stream.example")]
    )
    result = upload_csv(api, data)
    [hidden] = result["private"]
    assert hidden["counterparty_email"] == "abo@stream.example"

    # als geschäftlich übernehmen und die E-Mail merken
    r = api.post(
        "/api/bank/imports/promote",
        json={"account_id": result["account_id"], "items": [hidden], "rule": True},
    )
    assert r.status_code == 200 and r.json() == {"promoted": 1}
    [line] = open_lines(api)
    assert line["counterparty_email"] == "abo@stream.example"
    rules = api.get("/api/bank/rules").json()
    assert [(x["kind"], x["classification"]) for x in rules] == [("email", "business")]

    r = api.post(
        "/api/bank/rules",
        json={"kind": "email", "pattern": "keine-adresse", "classification": "private"},
    )
    assert r.status_code == 422
    r = api.post(
        "/api/bank/rules",
        json={"kind": "email", "pattern": "Privat@Shop.example", "classification": "private"},
    )
    assert r.status_code == 201 and r.json()["pattern"] == "privat@shop.example"


def test_umbuchung_paypal_und_bankkonto(api):
    giro = account(api)
    pp = paypal_account(api, business_only=True)
    upload_csv(api, csv_bytes([withdrawal()]))
    # Gutschrift von PayPal auf dem Girokonto: geschäftlich, Gegenbuchung erkannt
    result = upload(
        api,
        camt053(
            [
                Tx(
                    "500.00",
                    TODAY + timedelta(days=2),
                    name="PayPal Europe S.a.r.l. et Cie S.C.A",
                    iban="LU89751000135104200E",
                    text="PP.1234.PP ABBUCHUNG VOM PAYPAL-KONTO",
                )
            ],  # fmt: skip
            iban=KONTO,
        ),
    )
    assert result["business"] == 1
    lines = {x["account_id"]: x for x in open_lines(api)}
    bank_line, pp_line = lines[giro["id"]], lines[pp["id"]]
    assert "paypal" in bank_line["suggestion"]["reasons"]
    [candidate] = bank_line["suggestion"]["transfers"]
    assert candidate["id"] == pp_line["id"]
    [candidate] = pp_line["suggestion"]["transfers"]
    assert candidate["id"] == bank_line["id"]

    r = api.post(f"/api/bank/lines/{pp_line['id']}/transfer", json={"line_id": bank_line["id"]})
    assert r.status_code == 200, r.text
    assert open_lines(api) == []
