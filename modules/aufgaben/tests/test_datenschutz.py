"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

from test_aufgaben import add, party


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


def test_aufgaben(api):
    p = party(api)
    add(api, "Brandt anrufen", party_id=p["id"], note="wegen Banner")
    add(api, "Lager aufräumen")
    [entry] = access(api, p, "Aufgaben")
    assert entry["fields"] == {"Notiz": "wegen Banner", "Stand": "offen"}
    assert erase(api, p)["kind"] == "deleted"
    assert [t["title"] for t in api.get("/api/aufgaben/tasks").json()["tasks"]] == [
        "Lager aufräumen"
    ]
    log = api.get("/api/audit", params={"limit": 200}).json()["items"]
    assert not any("anrufen" in e["summary"] for e in log)
