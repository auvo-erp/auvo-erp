"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

from camtdata import KUNDE_IBAN, Tx, camt053
from test_bank import (  # noqa: F401 – company: Firmendaten für jeden Test
    TODAY,
    account,
    company,
    party,
    upload,
)


def plan(api, p: dict, **params) -> dict:
    r = api.get(f"/api/privacy/parties/{p['id']}/erasure", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def erase(api, p: dict, **params) -> dict:
    data = plan(api, p, **params)
    body = {"fingerprint": data["fingerprint"], "number": p["number"]} | params
    r = api.post(f"/api/privacy/parties/{p['id']}/erasure", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def items(data: dict, label: str) -> list[dict]:
    return [i for s in data["sections"] if s["label"] == label for i in s["items"]]


def access(api, p: dict, label: str) -> list[dict]:
    r = api.get(f"/api/privacy/parties/{p['id']}/access")
    assert r.status_code == 200, r.text
    return items(r.json(), label)


def test_buchungen_ueber_die_iban(api):
    p = party(api)
    assert (
        api.post(f"/api/parties/{p['id']}/bank-accounts", json={"iban": KUNDE_IBAN}).status_code
        == 201
    )
    account(api)
    txs = [
        Tx("119.00", TODAY, name="Kunde", iban=KUNDE_IBAN, text="Danke"),
        Tx("50.00", TODAY, name="Fremd", iban="DE89370400440532013000", text="Anderes"),
    ]
    upload(api, camt053(txs))
    [entry] = access(api, p, "Kontobuchungen")
    assert entry["fields"]["IBAN"] == KUNDE_IBAN and "119,00" in entry["title"]
    data = plan(api, p)
    assert data["result"] == "lock" and data["locked_until"] == f"{TODAY.year + 8}-12-31"
    assert erase(api, p)["kind"] == "locked"
    assert len(api.get("/api/bank/lines").json()["items"]) == 2
