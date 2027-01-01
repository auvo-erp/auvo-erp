"""Datenschutz: was das Modul für Auskunft und Löschung meldet."""

from conftest import ok, order, place, supplier


def test_auskunft_und_loeschung(api):
    s = supplier(api, "Einzelhandel Muster")
    draft = order(api, s, [{"name": "Folie", "quantity": 1}], notes="Frau Muster anrufen")
    data = ok(api.get(f"/api/privacy/parties/{s}/access"))
    [entry] = [i for x in data["sections"] if x["label"] == "Bestellungen" for i in x["items"]]
    assert entry["fields"]["Notizen"] == "Frau Muster anrufen"
    o = place(api, order(api, s, [{"name": "Folie", "quantity": 1}]))
    plan = ok(api.get(f"/api/privacy/parties/{s}/erasure"))
    assert "Lieferung ist noch offen" in str(plan)
    ok(api.post(f"/api/bestellungen/orders/{o['id']}/cancel", json={}))
    number = ok(api.get(f"/api/parties/{s}"))["number"]
    plan = ok(api.get(f"/api/privacy/parties/{s}/erasure"))
    body = {"fingerprint": plan["fingerprint"], "number": number}
    # bestellt ist ein Geschäftsbrief (6 Jahre), der Entwurf verschwindet sofort
    assert ok(api.post(f"/api/privacy/parties/{s}/erasure", json=body))["kind"] == "locked"
    assert api.get(f"/api/bestellungen/orders/{draft['id']}").status_code == 404
    assert api.get(f"/api/bestellungen/orders/{o['id']}").status_code == 200
