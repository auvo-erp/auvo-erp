"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

from test_angebote import party, quote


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


def test_angebot_ohne_auftrag_nach_wahl(api):
    p = party(api)
    quote(api, p)
    q = quote(api, p, subject="Schild")
    r = api.post(f"/api/angebote/quotes/{q['id']}/finalize")
    assert r.status_code == 200, r.text
    data = plan(api, p)
    assert data["has_offers"] and data["result"] == "lock"
    assert sorted(i["keep"] for i in items(data, "Angebote")) == [False, True]
    assert {e["fields"].get("Betreff") for e in access(api, p, "Angebote")} == {None, "Schild"}

    assert erase(api, p, keep_offers=False)["kind"] == "deleted"
    assert api.get(f"/api/angebote/quotes/{q['id']}").status_code == 404
    log = api.get("/api/audit", params={"entity_type": "angebote.quote", "limit": 200}).json()
    assert {e["summary"] for e in log["items"]} == {"Personenbezogene Daten entfernt (Datenschutz)"}


def test_angenommenes_angebot_bleibt(api):
    p = party(api)
    q = quote(api, p)
    api.post(f"/api/angebote/quotes/{q['id']}/finalize")
    api.post(f"/api/angebote/quotes/{q['id']}/status", json={"status": "accepted"})
    data = plan(api, p, keep_offers=False)
    assert data["result"] == "lock" and not data["has_offers"]
