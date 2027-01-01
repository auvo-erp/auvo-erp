"""Datenschutz (0.70): was das Modul für Auskunft und Löschung meldet."""

from test_posteingang import FakeJmap, jmap_mail, party, setup_account

from auvo_erp_posteingang import service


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


def test_empfangene_mails(api, monkeypatch):
    p = party(api)
    setup_account(api)
    monkeypatch.setattr(service, "JmapClient", FakeJmap)
    FakeJmap.emails = [jmap_mail()]
    assert api.post("/api/posteingang/account/fetch").status_code == 200
    [entry] = access(api, p, "Empfangene E-Mails")
    assert entry["files"] == ["scan.pdf"] and "Rückruf" in entry["content"]
    # ohne Belege ist der Schriftwechsel frei
    assert erase(api, p)["kind"] == "deleted"
    assert api.get("/api/posteingang/messages").json()["total"] == 0
