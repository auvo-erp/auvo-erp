"""Bank 0.63: Umsätze über FinTS abrufen, gegen eine nachgebildete Bank (echtes Protokoll)."""

import json
import logging
import time
from datetime import timedelta

import pytest
from camtdata import KONTO, KUNDE_IBAN, PRIVAT_IBAN, Tx, camt053
from fintsbank import BLZ, FakeBank
from test_bank import (  # noqa: F401
    TODAY,
    account,
    company,
    invoice,
    open_lines,
    party,
    sql,
    upload,
)

from auvo_erp_bank import fints_client

PRODUCT = "ABCDEF0123456789ABCDEF012"
DAY = TODAY - timedelta(days=2)
URL = "https://fints.bank.example/cgi-bin/hbciservlet"


@pytest.fixture
def bank(monkeypatch):
    fake = FakeBank(KONTO, [])
    original = fints_client.make_client

    def local(access, pin, state):
        # gespeichert wird die https-Adresse, verbunden mit der nachgebildeten Bank
        assert access.url == URL
        return original(fints_client.Access(**(vars(access) | {"url": fake.url})), pin, state)

    monkeypatch.setattr(fints_client, "make_client", local)
    yield fake
    for session in list(fints_client.SESSIONS._open.values()):
        fints_client.SESSIONS.remove(session)
    fake.close()


def setup(api, **access) -> dict:
    r = api.put("/api/modules/bank/settings", json={"values": {"fints_product_id": PRODUCT}})
    assert r.status_code == 200, r.text
    a = account(api)
    body = {"blz": BLZ, "url": URL, "user": "vrnetkey-4711"} | access
    r = api.put(f"/api/bank/accounts/{a['id']}/fints", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def start(api, a, status=200, **body) -> dict:
    r = api.post(f"/api/bank/fints/{a['id']}/start", json={"pin": "98765"} | body)
    assert r.status_code == status, r.text
    return r.json()


def answer(api, step, value="", status=200) -> dict:
    r = api.post(f"/api/bank/fints/sessions/{step['session']}", json={"answer": value})
    assert r.status_code == status, r.text
    return r.json()


def test_abruf_mit_freigabe(api, bank, db_url):
    p = party(api)
    inv = invoice(api, p)
    bank.statements = [
        camt053([Tx("119.00", DAY, text=f"Rechnung {inv['number']}")], balance=("500.00", DAY)),
        camt053([Tx("30.00", TODAY, name="Erika Privat", iban=PRIVAT_IBAN, text="Miete")]),
    ]
    a = setup(api)
    assert a["fints"] == {"blz": BLZ, "url": URL}
    state = api.get("/api/bank/fints").json()
    assert state["ready"] is True and [x["id"] for x in state["accounts"]] == [a["id"]]

    step = start(api, a)
    assert (step["ask"], step["waiting"], step["result"]) == ("approve", False, None)
    step = answer(api, step)
    assert (step["ask"], step["waiting"]) == ("approve", True)  # noch nicht freigegeben
    result = answer(api, step)["result"]
    assert (result["business"], len(result["private"]), result["entries"]) == (1, 1, 2)
    assert result["balance"] == "500.00" and result["similar"] == 0
    assert [x["amount"] for x in open_lines(api)] == ["119.00"]
    assert bank.product == PRODUCT.encode()
    # Abruf ist beendet, Sitzung weg
    answer(api, step, status=404)

    # zweiter Abruf: gespeicherte Kundensystem-ID, kein neues Kennenlernen; alles bekannt
    bank.init_sca = False
    result = start(api, a)["result"]
    assert (result["business"], result["known"]) == (0, 2)
    assert bank.seen("HKSYN") == 1

    # nichts Geheimes in Datenbank oder Audit-Log
    row = sql(db_url, "SELECT to_json(bank_accounts)::text FROM bank_accounts")[0][0]
    log = json.dumps(api.get("/api/audit?limit=100").json())
    for secret in ("vrnetkey-4711", "98765", "SYSTEM0001", PRODUCT):
        assert secret not in row and secret not in log
    assert "FinTS-Abruf" in log and "FinTS-Zugang" in log


def test_gleiche_buchung_wie_in_der_datei(api, bank):
    a = setup(api)
    api.patch(f"/api/bank/accounts/{a['id']}", json={"business_only": True})
    upload(api, camt053([Tx("50.00", DAY, text="Eins"), Tx("60.00", DAY, text="Zwei")]))
    bank.init_sca = False
    bank.statements = [
        camt053([Tx("50.00", DAY, text="Eins"), Tx("60.00", DAY, text="Zwei anders")])
    ]
    result = start(api, a)["result"]
    # anderer Verwendungszweck: neu, aber mit Hinweis
    assert (result["known"], result["business"], result["similar"]) == (1, 1, 1)


def test_verfahren_waehlen_und_tan(api, bank):
    bank.methods = ["946", "942"]
    a = setup(api)
    step = start(api, a)
    assert step["ask"] == "method"
    assert [o["label"] for o in step["options"]] == ["SecureGo plus", "mobile TAN"]
    step = answer(api, step, "942")
    assert (step["ask"], step["text"]) == ("tan", "TAN aus der SMS")
    assert answer(api, step, "123456")["result"]["entries"] == 0
    # Verfahren gemerkt, bis der Zugang neu gespeichert wird
    assert start(api, a)["ask"] == "tan"
    api.put(f"/api/bank/accounts/{a['id']}/fints", json={"blz": BLZ, "url": URL})
    assert start(api, a)["ask"] == "method"


def test_falsche_tan_und_freigabe_beim_abruf(api, bank):
    bank.methods = ["942"]
    a = setup(api)
    step = start(api, a)
    assert "TAN ungültig" in answer(api, step, "000000", 422)["detail"]
    answer(api, step, "123456", 404)

    bank.init_sca, bank.fetch_sca, bank.methods, bank.polls = False, True, ["946"], 0
    api.put(f"/api/bank/accounts/{a['id']}/fints", json={"blz": BLZ, "url": URL})
    bank.statements = [camt053([Tx("5.00", DAY)])]
    step = start(api, a)
    assert step["ask"] == "approve"
    assert answer(api, step)["result"]["entries"] == 1


def test_falsche_pin_nur_ein_versuch(api, bank, caplog):
    a = setup(api)
    with caplog.at_level(logging.DEBUG):
        r = start(api, a, 422, pin="geheim-99")
    assert "PIN ungültig" in r["detail"] and "sperrt" in r["detail"]
    assert len(bank.messages) == 1
    assert "geheim-99" not in caplog.text and "geheim-99" not in json.dumps(r)


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"camt": False}, "nicht im Format CAMT"),
        ({"fail": "9010::Auftrag abgelehnt"}, "Auftrag abgelehnt"),
        ({"iban": PRIVAT_IBAN}, "gehört nicht zu diesem Zugang"),
        ({"reference": "99", "statements": [camt053([Tx("5.00", DAY)])]}, "nicht zuordnen"),
        ({"statements": [camt053([Tx("5.00", DAY)], iban=KUNDE_IBAN)]}, "anderen Kontos"),
        ({"statements": [b"<kaputt>"]}, "nicht lesbar"),
        ({"methods": ["999"]}, "kein unterstütztes TAN-Verfahren"),
    ],
)
def test_fehler_der_bank(api, bank, change, text):
    bank.init_sca = False
    for key, value in change.items():
        setattr(bank, key, value)
    a = setup(api)
    assert text in start(api, a, 422)["detail"]
    assert open_lines(api) == []


def test_bank_nicht_erreichbar(api, bank):
    a = setup(api)
    bank.server.server_close()
    bank.server.shutdown()
    assert "nicht erreichbar" in start(api, a, 422)["detail"]


def test_sitzung_nur_fuer_den_eigenen_benutzer_und_befristet(api, bank, monkeypatch):
    a = setup(api)
    step = start(api, a)
    running = fints_client.SESSIONS._open[step["session"]]
    owner = running.user_id
    running.user_id = running.account_id  # jemand anderes
    answer(api, step, status=404)
    running.user_id = owner
    # neuer Abruf ersetzt den alten und vergisst dessen PIN
    second = start(api, a)
    answer(api, step, status=404)
    for _ in range(50):
        if running.client is None:
            break
        time.sleep(0.05)
    assert running.client is None
    fints_client.SESSIONS._open[second["session"]].expires = 0
    answer(api, second, status=404)
    fints_client.SESSIONS._expire(second["session"])
    assert second["session"] not in fints_client.SESSIONS._open

    third = start(api, a)
    assert api.delete(f"/api/bank/fints/sessions/{third['session']}").status_code == 204
    answer(api, third, status=404)


def test_zugang_pruefen(api, bank):
    a = account(api)
    path = f"/api/bank/accounts/{a['id']}/fints"
    assert start(api, a, 404)["detail"].startswith("Für dieses Konto")
    body = {"blz": BLZ, "url": URL, "user": "x"}
    for url in (
        "http://fints.bank.example/",
        "https://192.168.178.1/",
        "https://localhost/",
        "https://router.fritz.box/",
        "https://bank.example:8443/",
        "https://a@bank.example/",
        "ftp://bank.example",
    ):
        assert api.put(path, json=body | {"url": url}).status_code == 422, url
    assert api.put(path, json=body | {"blz": "123"}).status_code == 422
    assert api.put(path, json={"blz": BLZ, "url": URL}).status_code == 422  # Kennung fehlt
    assert api.put(path, json=body).status_code == 200
    # ohne Registrierungsnummer
    assert api.get("/api/bank/fints").json()["ready"] is False
    assert "Registrierungsnummer" in start(api, a, 422)["detail"]
    assert start(api, a, 422, since=str(TODAY + timedelta(days=1)))
    # Karte: Zugang fällt weg; Entfernen
    r = api.patch(f"/api/bank/accounts/{a['id']}", json={"kind": "card"})
    assert r.status_code == 200 and r.json()["fints"] is None
    assert api.put(path, json=body).status_code == 422
    api.patch(f"/api/bank/accounts/{a['id']}", json={"kind": "bank"})
    assert api.put(path, json=body).json()["fints"]
    assert api.delete(path).json()["fints"] is None
