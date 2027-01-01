"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

from test_auftraege import confirmed, order, party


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


def test_auftraege(api):
    p = party(api)
    order(api, p)
    assert plan(api, p)["result"] == "delete"  # nur ein Entwurf
    o = confirmed(api, p)
    data = plan(api, p)
    assert data["blockers"] == [f"Auftrag {o['number']}: läuft noch"]
    r = api.post(f"/api/auftraege/orders/{o['id']}/status", json={"status": "done"})
    assert r.status_code == 200, r.text
    assert len(access(api, p, "Aufträge")) == 2
    assert erase(api, p)["kind"] == "locked"
    left = api.get("/api/auftraege/orders", params={"party_id": p["id"]}).json()["items"]
    assert [x["number"] for x in left] == [o["number"]]


def test_nur_entwurf_wird_ganz_geloescht(api):
    p = party(api)
    o = order(api, p)
    assert erase(api, p)["kind"] == "deleted"
    assert api.get(f"/api/auftraege/orders/{o['id']}").status_code == 404
