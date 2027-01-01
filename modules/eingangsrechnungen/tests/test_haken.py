"""Eingangsrechnungen 0.8: Haken für andere Module (z. B. Lager) und gebuchte Rechnungen."""

import pytest
from test_eingangsrechnungen import BASE, booked, draft, supplier, upload

from auvo_erp_eingangsrechnungen import public


class Recorder:
    def __init__(self):
        self.calls: list[tuple] = []

    async def invoice_changed(self, session, invoice, *, event):
        self.calls.append((event, invoice.status, invoice.number, len(invoice.lines)))
        return [f"Hinweis zu {event}"]


@pytest.fixture
def recorder():
    rec = Recorder()
    public.register_invoice_hook("pruef", rec)  # Prüfmodul ist in den Tests aktiv
    yield rec
    public.unregister_invoice_hook("pruef")


def test_haken_beim_buchen_und_stornieren(api, recorder):
    p = supplier(api)
    inv = draft(api, p)
    assert api.patch(f"{BASE}/{inv['id']}", json={"notes": "x"}).status_code == 200
    assert recorder.calls == []  # Entwürfe melden nichts
    inv = booked(api, p)
    assert inv["notices"] == ["Hinweis zu booked"]
    r = api.post(f"{BASE}/{inv['id']}/cancel", json={"reason": "falsch erfasst"})
    assert r.status_code == 200 and r.json()["notices"] == ["Hinweis zu cancelled"]
    # beim nächsten Laden sind die Hinweise weg
    assert api.get(f"{BASE}/{inv['id']}").json()["notices"] == []
    lines = len(inv["lines"])
    assert recorder.calls == [
        ("booked", "open", inv["number"], lines),
        ("cancelled", "cancelled", inv["number"], lines),
    ]


def test_haken_nur_wenn_modul_aktiv(api, recorder):
    public.unregister_invoice_hook("pruef")
    public.register_invoice_hook("nicht-installiert", recorder)
    try:
        inv = booked(api, supplier(api))
        assert inv["notices"] == [] and recorder.calls == []
    finally:
        public.unregister_invoice_hook("nicht-installiert")


def test_fehler_im_haken_bricht_das_buchen_ab(api):
    class Broken:
        async def invoice_changed(self, session, invoice, *, event):
            raise RuntimeError("kaputt")

    public.register_invoice_hook("pruef", Broken())
    try:
        inv = draft(api, supplier(api))
        assert upload(api, inv).status_code == 201
        with pytest.raises(RuntimeError):
            api.post(f"{BASE}/{inv['id']}/book")
    finally:
        public.unregister_invoice_hook("pruef")
    r = api.get(f"{BASE}/{inv['id']}")
    assert r.json()["status"] == "draft" and r.json()["number"] is None


def test_gebuchte_rechnungen_eines_lieferanten(api):
    p, other = supplier(api), supplier(api, name="Andere GmbH")
    first = booked(api, p, data=b"%PDF-1.4 eins", supplier_number="A-1", invoice_date="2026-11-01")
    second = booked(api, p, data=b"%PDF-1.4 zwei", supplier_number="A-2", invoice_date="2026-11-05")
    cancelled = booked(api, p, data=b"%PDF-1.4 drei", supplier_number="A-3")
    api.post(f"{BASE}/{cancelled['id']}/cancel", json={"reason": "doppelt"})
    draft(api, p, supplier_number="A-4")
    booked(api, other, data=b"%PDF-1.4 vier", supplier_number="B-1")
    r = api.get(f"/api/pruef/booked/{p['id']}")
    assert r.status_code == 200, r.text
    assert [i["number"] for i in r.json()] == [second["number"], first["number"]]
    assert [ln[0] for ln in r.json()[0]["lines"]] == [ln["name"] for ln in second["lines"]]
