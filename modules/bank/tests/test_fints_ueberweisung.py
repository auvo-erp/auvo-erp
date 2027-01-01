"""Bank 0.88: Überweisen über FinTS, gegen eine nachgebildete Bank (echtes Protokoll)."""

import json
import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("auvo_erp_eingangsrechnungen")

from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app  # noqa: E402
from camtdata import KONTO  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from test_aufraeumen import _purge  # noqa: E402
from test_ausgaenge import booked, module_candidates, supplier  # noqa: E402, F401
from test_bank import TODAY, company, sql  # noqa: E402, F401
from test_fints import bank, setup  # noqa: E402, F401

from auvo_erp_bank import fints_client, fints_transfer  # noqa: E402

EI = "/api/eingangsrechnungen/transfers"
BT = "/api/bank/transfers"
IBAN = "DE75512108001245126199"


@pytest.fixture(autouse=True)
def schnell(monkeypatch):
    monkeypatch.setattr(fints_transfer.time, "sleep", lambda _s: None)


@pytest.fixture
def fall(api, bank, company):  # noqa: F811
    """Gebuchte Rechnung, vorbereitete Überweisung und Konto mit FinTS."""
    bank.init_sca = False
    p = supplier(api, bank_accounts=[{"iban": IBAN}])
    inv = booked(api, p)
    a = setup(api)
    return {"account": a, "invoice": inv, "transfer": prepare(api, inv), "party": p}


def prepare(api, inv, code=201) -> dict:
    r = api.post(EI, json={"items": [{"invoice_id": inv["id"]}]})
    assert r.status_code == code, r.text
    return r.json()


def send(api, fall, code=200, **body) -> dict:
    data = {"pin": "98765", "account_id": fall["account"]["id"]} | body
    r = api.post(f"{BT}/{fall['transfer']['id']}/start", json=data)
    assert r.status_code == code, r.text
    return r.json()


def reply(api, step, value="", code=200) -> dict:
    r = api.post(f"{BT}/sessions/{step['session']}", json={"answer": value})
    assert r.status_code == code, r.text
    return r.json()


def view(api, fall) -> dict:
    r = api.get(f"{BT}/{fall['transfer']['id']}")
    assert r.status_code == 200, r.text
    return r.json()


def note(api, fall) -> dict:
    return api.get(f"{EI}/{fall['transfer']['id']}").json()


@pytest.mark.parametrize("style", ["async", "inline"])
def test_ueberweisen_mit_freigabe(api, bank, db_url, fall, style):  # noqa: F811
    bank.vop_style, bank.vop_polls = style, 3
    state = view(api, fall)
    assert state["ready"] and state["problem"] is None and state["order"] is None
    assert [a["id"] for a in state["accounts"]] == [fall["account"]["id"]]

    step = send(api, fall)
    assert step["ask"] == "approve" and step["payee"] == {"result": "match", "name": None}
    assert step["order"]["status"] == "sending" and bank.executed == []
    assert note(api, fall)["order_state"] == "pending" and note(api, fall)["qr"] is None
    step = reply(api, step)
    assert step["waiting"] is True  # noch nicht freigegeben
    done = reply(api, step)["order"]
    assert (done["status"], done["payee"]["result"]) == ("accepted", "match")

    # genau eine Ausführung, Auftrag nach den Regeln der DK
    [xml] = bank.executed
    ns = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.09"}
    pmt = ET.fromstring(xml).find("p:CstmrCdtTrfInitn/p:PmtInf", ns)
    assert pmt.findtext("p:ReqdExctnDt/p:Dt", namespaces=ns) == "1999-01-01"
    assert pmt.findtext("p:DbtrAgt/p:FinInstnId/p:BICFI", namespaces=ns) == "GENODE23X42"
    assert pmt.findtext("p:DbtrAcct/p:Id/p:IBAN", namespaces=ns) == KONTO
    tx = pmt.find("p:CdtTrfTxInf", ns)
    assert tx.findtext("p:Amt/p:InstdAmt", namespaces=ns) == fall["transfer"]["amount"]
    assert tx.findtext("p:CdtrAcct/p:Id/p:IBAN", namespaces=ns) == IBAN
    assert tx.find("p:CdtrAgt", ns) is None and b"NOTPROVIDED" not in xml
    # HKVPA nur, wenn die Bank ihn verlangt
    assert bank.seen("HKVPA") == (1 if style == "async" else 0)
    assert bank.seen("HKVPP") == (4 if style == "async" else 1)

    # bezahlt ist die Rechnung erst mit dem Kontoauszug, der Vermerk bleibt
    assert (
        api.get(f"/api/eingangsrechnungen/invoices/{fall['invoice']['id']}").json()["status"]
        == "open"
    )
    assert note(api, fall)["order_state"] == "accepted"
    assert api.delete(f"{EI}/{fall['transfer']['id']}").status_code == 409
    # kein zweites Mal, auch nicht über einen neuen Vermerk
    assert "schon gesendet" in send(api, fall, 409)["detail"]
    fall["transfer"] = prepare(api, fall["invoice"])
    assert any("schon über FinTS" in w for w in fall["transfer"]["warnings"])
    assert "schon über FinTS überwiesen" in view(api, fall)["problem"]
    assert "schon über FinTS überwiesen" in send(api, fall, 409)["detail"]
    assert len(bank.executed) == 1

    row = str(sql(db_url, "SELECT to_json(bank_transfers)::text FROM bank_transfers"))
    log = json.dumps(api.get("/api/audit?limit=100").json())
    assert "98765" not in row + log and "von der Bank angenommen" in log


@pytest.mark.parametrize("style", ["async", "inline"])
def test_aehnlicher_name_braucht_bestaetigung(api, bank, fall, style):  # noqa: F811
    bank.vop, bank.vop_style, bank.polls = "RVMC", style, 0
    step = send(api, fall)
    assert step["ask"] == "payee" and step["text"] == "Bitte Empfaenger pruefen"
    assert step["payee"]["result"] == "close" and step["payee"]["name"] == bank.vop_name
    assert step["order"]["status"] == "check"  # noch nichts bei der Bank, was Geld bewegt
    assert note(api, fall)["order_state"] is None

    # ohne ausdrückliche Bestätigung geht nichts hinaus
    order = reply(api, step, "ja")["order"]
    assert order["status"] == "rejected" and bank.seen("HKVPA") == 0
    step = reply(api, send(api, fall), "ok")
    assert step["ask"] == "approve" and bank.executed == []
    assert reply(api, step)["order"]["status"] == "accepted"
    assert len(bank.executed) == 1


def test_nicht_pruefbar_und_bank_ohne_pruefung(api, bank, fall):  # noqa: F811
    bank.vop, bank.polls = "RVNA", 0
    step = send(api, fall)
    assert (step["ask"], step["payee"]["result"]) == ("payee", "unknown")
    r = api.delete(f"{BT}/sessions/{step['session']}")
    assert r.json()["status"] == "rejected"
    bank.vop = None
    api.put(
        f"/api/bank/accounts/{fall['account']['id']}/fints",
        json={"blz": fall["account"]["fints"]["blz"], "url": fall["account"]["fints"]["url"]},
    )
    step = send(api, fall)
    assert step["ask"] == "approve" and step["payee"] is None
    assert reply(api, step)["order"]["status"] == "accepted"


@pytest.mark.parametrize("style", ["async", "inline"])
def test_falscher_name_sperrt(api, bank, fall, style):  # noqa: F811
    bank.vop, bank.vop_style = "RVNM", style
    order = send(api, fall)["order"]
    assert order["status"] == "rejected" and "passt laut Bank nicht" in order["message"]
    assert order["payee"]["result"] == "none"
    assert bank.executed == [] and bank.seen("HKVPA") == 0 and bank.seen("HKCCS") == 1
    assert note(api, fall)["qr"]  # weiter über die Banking-App möglich


def test_mit_tan(api, bank, fall):  # noqa: F811
    bank.methods = ["942"]
    step = send(api, fall)
    assert step["ask"] == "tan" and step["order"]["status"] == "check"
    order = reply(api, step, "000000")["order"]
    assert order["status"] == "rejected" and "TAN ungültig" in order["message"]
    step = send(api, fall)
    assert reply(api, step, "123456")["order"]["status"] == "accepted"
    assert len(bank.executed) == 1


def test_ohne_freigabe_der_bank(api, bank, fall):  # noqa: F811
    """Kleinbetrag: Die Bank führt ohne Freigabe aus und meldet nur „entgegengenommen“."""
    bank.waive = True
    assert send(api, fall)["order"]["status"] == "accepted"
    assert len(bank.executed) == 1


@pytest.mark.parametrize(
    ("step_name", "style"), [("order", "inline"), ("confirm", "async"), ("release", "async")]
)
def test_abbruch_nach_dem_senden_ist_unklar(api, bank, fall, step_name, style):  # noqa: F811
    bank.drop, bank.vop_style, bank.polls = step_name, style, 0
    result = send(api, fall)
    if step_name == "release":
        result = reply(api, result)
    assert result["order"]["status"] == "unclear"
    sent = bank.seen("HKCCS")
    bank.drop = None
    # nicht noch einmal senden, auch nicht über einen neuen Vermerk; QR-Code und Entfernen gesperrt
    assert "schon gesendet" in send(api, fall, 409)["detail"]
    assert "unklar" in prepare(api, fall["invoice"], 409)["detail"]
    assert note(api, fall)["qr"] is None
    assert api.delete(f"{EI}/{fall['transfer']['id']}").status_code == 409
    assert bank.seen("HKCCS") == sent

    path = f"{BT}/{fall['transfer']['id']}/resolve"
    if step_name == "release":
        r = api.post(path, json={"executed": True})
        assert r.json()["status"] == "accepted" and r.json()["resolved"]
        assert note(api, fall)["order_state"] == "accepted"
    else:
        r = api.post(path, json={"executed": False})
        assert r.json()["status"] == "rejected"
        assert reply(api, send(api, fall))["order"]["status"] == "accepted"
        assert len(bank.executed) == 1
    assert api.post(path, json={"executed": True}).status_code == 409


def test_abbrechen_waehrend_der_freigabe(api, bank, fall):  # noqa: F811
    step = send(api, fall)
    # ein Umsatzabruf auf demselben Konto beendet die Überweisung nicht
    r = api.post(f"/api/bank/fints/{fall['account']['id']}/start", json={"pin": "98765"})
    assert r.status_code == 422 and "läuft gerade eine Überweisung" in r.json()["detail"]
    # und die Sitzung lässt sich nicht über den Abruf bedienen
    path = f"/api/bank/fints/sessions/{step['session']}"
    assert api.post(path, json={"answer": ""}).status_code == 404
    api.delete(path)
    r = api.delete(f"{BT}/sessions/{step['session']}")
    assert r.json()["status"] == "unclear"  # vielleicht schon in der App freigegeben


def test_abgelaufene_sitzung_ist_unklar(api, bank, fall):  # noqa: F811
    step = send(api, fall)
    running = fints_client.SESSIONS._open[step["session"]]
    running.expires = 0
    assert view(api, fall)["order"]["status"] == "unclear"
    reply(api, step, code=404)
    r = api.post(f"{BT}/{fall['transfer']['id']}/resolve", json={"executed": False})
    assert r.json()["status"] == "rejected"


@pytest.mark.parametrize(
    ("change", "status", "text"),
    [
        ({"fail": "9210::Auftrag abgelehnt"}, "rejected", "Auftrag abgelehnt"),
        ({"fail": "9210::Auftrag wurde bereits ausgeführt"}, "unclear", "bereits"),
        ({"fail": "9000::Status indifferent"}, "unclear", "indifferent"),
        ({"release": "9210::Datum nicht zugelassen"}, "rejected", "Datum"),
        ({"transfers": False}, "rejected", "bietet Überweisungen"),
        ({"formats": ["pain.001.003.03"]}, "rejected", "Formate"),
        ({"pin": "anders"}, "rejected", "PIN ungültig"),
    ],
)
def test_fehler_der_bank(api, bank, fall, change, status, text):  # noqa: F811
    bank.polls = 0
    for key, value in change.items():
        setattr(bank, key, value)
    result = send(api, fall)
    if "release" in change:
        result = reply(api, result)
    assert result["order"]["status"] == status and text in result["order"]["message"]
    assert bank.executed == []


def test_pruefung_dauert_zu_lange(api, bank, fall, monkeypatch):  # noqa: F811
    bank.vop_polls = 99
    monkeypatch.setattr(fints_transfer, "POLL_SECONDS", 1)
    order = send(api, fall)["order"]
    assert order["status"] == "rejected" and "dauert zu lange" in order["message"]


def test_altes_format(api, bank, fall):  # noqa: F811
    bank.formats, bank.waive = ["pain.001.001.03"], True
    assert send(api, fall)["order"]["status"] == "accepted"
    ns = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.03"}
    pmt = ET.fromstring(bank.executed[0]).find("p:CstmrCdtTrfInitn/p:PmtInf", ns)
    assert pmt.findtext("p:ReqdExctnDt", namespaces=ns) == "1999-01-01"
    assert pmt.findtext("p:DbtrAgt/p:FinInstnId/p:BIC", namespaces=ns) == "GENODE23X42"


def test_hindernisse(api, bank, fall):  # noqa: F811
    path = "/api/modules/bank/settings"
    for limit, text in (("5", "über dem Höchstbetrag"), ("0", "abgeschaltet")):
        api.put(path, json={"values": {"fints_transfer_limit": limit}})
        assert text in view(api, fall)["problem"]
        assert text in send(api, fall, 422)["detail"]
    api.put(path, json={"values": {"fints_transfer_limit": "1000"}})
    # Bankverbindung des Lieferanten nach dem Vorbereiten geändert
    base = f"/api/parties/{fall['party']['id']}/bank-accounts"
    account = fall["party"]["bank_accounts"][0]
    api.patch(f"{base}/{account['id']}", json={"iban": "DE12500105170648489890"})
    assert "Bankverbindung" in view(api, fall)["problem"]
    api.patch(f"{base}/{account['id']}", json={"iban": IBAN})
    assert view(api, fall)["problem"] is None
    # inzwischen bezahlt
    r = api.post(
        f"/api/eingangsrechnungen/invoices/{fall['invoice']['id']}/payments",
        json={"amount": "1.00", "paid_on": str(TODAY), "method": "transfer"},
    )
    assert r.status_code in (200, 201), r.text
    assert "hat sich geändert" in send(api, fall, 409)["detail"]
    assert bank.messages == []


def test_sepa_datei_nicht_zusaetzlich_senden(api, bank, fall):  # noqa: F811
    api.delete(f"{EI}/{fall['transfer']['id']}")
    data = api.get("/api/company").json()
    assert api.put("/api/company", json=data | {"iban": IBAN}).status_code == 200
    r = api.post(
        f"{EI}/sepa", json={"transfers": [{"items": [{"invoice_id": fall["invoice"]["id"]}]}]}
    )
    assert r.status_code == 200, r.text
    fall["transfer"] = api.get(EI).json()[0]
    assert "SEPA-Datei" in send(api, fall, 409)["detail"]


def test_rechte(api, bank, fall, db_url, tenant_id, module_candidates):  # noqa: F811
    user = add_user(db_url, tenant_id, "lesen@example.com")
    assign_role(db_url, tenant_id, user, "readonly")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as reader:
        login(reader, "lesen@example.com")
        assert reader.get(f"{BT}/{fall['transfer']['id']}").status_code == 403
        r = reader.post(
            f"{BT}/{fall['transfer']['id']}/start",
            json={"pin": "98765", "account_id": fall["account"]["id"]},
        )
        assert r.status_code == 403


def test_auskunft_und_frist(api, bank, fall, db_url):  # noqa: F811
    bank.waive = True
    assert send(api, fall)["order"]["status"] == "accepted"
    r = api.get(f"/api/privacy/parties/{fall['party']['id']}/access")
    assert r.status_code == 200 and "Überweisung über FinTS" in r.text
    assert _purge(db_url) == 0
    sql(db_url, "UPDATE bank_transfers SET created_at = now() - interval '12 years'")
    assert _purge(db_url) == 1
    assert view(api, fall)["order"] is None
