"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

from datetime import date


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


def test_wareneingang(api):
    body = {"kind": "company", "company_name": "Nord GmbH", "is_supplier": True}
    p = api.post("/api/parties", json=body).json()
    r = api.post(
        "/api/lager/receipts",
        json={
            "party_id": p["id"],
            "receipt_date": str(date.today()),
            "delivery_note": "LS-1",
            "lines": [],
        },
    )
    assert r.status_code == 201, r.text
    [entry] = access(api, p, "Wareneingänge")
    assert entry["fields"] == {"Lieferschein": "LS-1"}
    assert erase(api, p)["kind"] == "deleted"  # Entwurf
    assert api.get("/api/lager/receipts").json()["total"] == 0
