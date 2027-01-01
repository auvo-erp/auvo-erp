"""Ablauf über die API: Status, Probelauf, Übernahme, Wiederholung, Rechte."""

from auvo_erp.testing import CSRF, add_user, assign_role, login, make_app
from fastapi.testclient import TestClient

BASE = "/api/dolibarr"


def by_ref(report: dict) -> dict[str, dict]:
    return {e["ref"]: e for e in report["entries"]}


def parties(api) -> dict[str, dict]:
    found = {}
    for archived in (False, True):
        r = api.get("/api/parties", params={"archived": archived, "limit": 200})
        assert r.status_code == 200, r.text
        for p in r.json()["items"]:
            found[p["display_name"]] = p
    return found


def invoices(api) -> dict[str, dict]:
    r = api.get("/api/rechnungen/invoices", params={"limit": 200})
    assert r.status_code == 200, r.text
    return {
        i["number"]: api.get(f"/api/rechnungen/invoices/{i['id']}").json()
        for i in r.json()["items"]
    }


def test_status_ohne_einrichtung(api, monkeypatch):
    from auvo_erp_dolibarr_import import api as import_api
    from auvo_erp_dolibarr_import.config import DolibarrSettings

    monkeypatch.setattr(import_api, "load_settings", lambda: DolibarrSettings(url=None))
    r = api.get(f"{BASE}/status")
    assert r.status_code == 200 and r.json()["configured"] is False
    r = api.post(f"{BASE}/customers", json={})
    assert r.status_code == 409 and "AUVO_DOLIBARR_URL" in r.json()["detail"]


def test_status_mit_anzahlen(api, dolibarr):
    s = api.get(f"{BASE}/status").json()
    assert s["connected"] and s["error"] is None
    assert s["counts"] | {} == {
        "parties": 6,
        "customers": 5,
        "suppliers": 2,
        "contacts": 2,
        "items": 3,
        "variants": 2,
        "invoices": 5,
        "drafts": 1,
        "bank_accounts": 0,
    }
    assert s["customer_numbers"] == {"last": 100001, "format": "{nr:06}"}
    assert s["invoice_numbers"] == {"mask": "R{yyyy}{00000}", "last": 196}
    assert [f["id"] for f in s["extrafields"] if f["field_type"]] == [
        "societe.branche",
        "societe.kundenseit",
        "societe.lfxsupplierno",
        "socpeople.newsletter",
    ]
    assert "geheim" not in str(s)


def test_kunden_probelauf_und_uebernahme(api, dolibarr):
    skip = ["100001", "999999"]
    dry = api.post(f"{BASE}/customers", json={"apply": False, "skip": skip})
    assert dry.status_code == 200, dry.text
    report = dry.json()
    assert report["applied"] is False and report["counts"] == {"created": 5, "skipped": 1}
    assert "Kundennummer 999999 gibt es in Dolibarr nicht" in report["notes"]
    assert any("neue ab 000076" in n for n in report["notes"])
    assert parties(api) == {}  # Probelauf ändert nichts

    fields = ["societe.branche", "societe.lfxsupplierno"]
    r = api.post(f"{BASE}/customers", json={"apply": True, "fields": fields, "skip": skip})
    assert r.status_code == 200, r.text
    found = parties(api)
    assert {name: p["number"] for name, p in found.items()} == {
        "Muster Werbetechnik GmbH": "000001",
        "Erika Beispiel": "000002",
        "Alte Firma KG": "000075",
        "Folien Lieferant AG": "100001",
        "Werbe Partner GmbH": "100002",  # Kunde und Lieferant: Lieferantennummer
    }
    partner = api.get(f"/api/parties/{found['Werbe Partner GmbH']['id']}").json()
    assert "Kundennummer in Dolibarr: 000010" in partner["notes"]
    muster = api.get(f"/api/parties/{found['Muster Werbetechnik GmbH']['id']}").json()
    # nur die ausgewählten Felder; Leitweg-ID und Format in den Stammdaten
    assert muster["custom"] == {"branche": "2", "lieferantennummer_beim_kunden": "K-4711"}
    assert muster["leitweg_id"] == "04011000-12345-67" and muster["invoice_format"] == "xrechnung"
    alt = api.get(f"/api/parties/{found['Alte Firma KG']['id']}").json()
    assert alt["invoice_format"] == "zugferd" and alt["leitweg_id"] is None
    assert {c["last_name"]: c["is_primary"] for c in muster["contacts"]} == {
        "Muster": True,
        "Alt": False,
    }
    supplier = api.get(f"/api/parties/{found['Folien Lieferant AG']['id']}").json()
    assert supplier["custom"] == {"lieferantennummer": "SU00001"}
    assert found["Alte Firma KG"]["archived"] is True

    # Wiederholung: nichts doppelt; Änderung in Dolibarr wird übernommen
    dolibarr.tables["societe"][0]["phone"] = "030 123456"
    again = api.post(f"{BASE}/customers", json={"apply": True, "skip": skip}).json()
    entries = by_ref(again)
    assert entries["000001"]["status"] == "changed" and "Telefon" in entries["000001"]["changes"]
    assert entries["000002"]["status"] == "unchanged"
    assert len(parties(api)) == 5


def test_artikel(api, dolibarr):
    r = api.post(f"{BASE}/items", json={"apply": True})
    assert r.status_code == 200, r.text
    entries = by_ref(r.json())
    assert entries["SHIRT"]["status"] == "created", entries["SHIRT"]["messages"]
    assert "2 Varianten" in " ".join(entries["SHIRT"]["messages"])
    assert entries["ALT"]["status"] == "rejected"
    assert (
        "1 interne Barcodes aus Dolibarr (12 Ziffern, Präfix 02, keine EAN) nicht übernommen"
        in (r.json()["notes"])
    )
    assert any("Barcode" in m for m in entries["MONTAGE"]["messages"])
    items = api.get("/api/artikel/items", params={"variants": True}).json()["items"]
    # SHIRT ist in Dolibarr nicht verkäuflich, aber SHIRT-S: aktiv; SHIRT-XL archiviert
    assert sorted(i["number"] for i in items) == ["MONTAGE", "SHIRT", "SHIRT-S"]
    assert (
        "1 Varianten archiviert (in Dolibarr weder Ver- noch Einkauf)"
        in (entries["SHIRT"]["messages"])
    )
    again = api.post(f"{BASE}/items", json={"apply": True}).json()
    assert by_ref(again)["SHIRT"]["status"] == "unchanged"


def test_rechnungen_in_paketen(api, dolibarr):
    api.post(f"{BASE}/customers", json={"apply": True})
    api.post(f"{BASE}/items", json={"apply": True})

    # Probelauf in Paketen zu 2: Gutschrift im letzten Paket, ihre Rechnung entsteht erst
    seen: dict[str, dict] = {}
    offset = 0
    while offset is not None:
        r = api.post(f"{BASE}/invoices", json={"offset": offset, "limit": 2})
        assert r.status_code == 200, r.text
        seen |= by_ref(r.json())
        assert r.json()["total"] == 5
        offset = r.json()["next_offset"]
    assert seen["(PROV204)"]["status"] == "skipped"
    assert seen["R202600196"]["status"] == "rejected"
    assert "Original-PDF fehlt" in seen["R202600196"]["messages"][0]
    credit = seen["R202500002"]
    assert credit["status"] == "created"
    assert "Bezug auf R202500001 entsteht bei der Übernahme" in credit["messages"]
    assert invoices(api) == {}

    # Übernahme in einem Paket
    r = api.post(f"{BASE}/invoices", json={"apply": True, "offset": 0})
    assert r.status_code == 200, r.text
    assert r.json()["counts"] == {"created": 4, "rejected": 1, "skipped": 1}
    found = invoices(api)
    assert sorted(found) == ["R202500001", "R202500002", "R202500003", "R202600195"]
    first = found["R202500001"]
    assert first["status"] == "paid" and first["legacy"]
    assert [p["method"] for p in first["payments"]] == ["transfer", "offset", "cash"]  # nach Datum
    assert first["lines"][0]["item_id"] is not None  # Montage aus dem Artikelstamm
    assert first["total_gross"] == "297.50"
    credit = found["R202500002"]
    assert credit["kind"] == "credit_note" and credit["cancels_number"] == "R202500001"
    assert credit["status"] == "paid"
    assert found["R202500003"]["status"] == "cancelled"
    assert found["R202600195"]["status"] == "open"
    pdf = api.get(f"/api/rechnungen/invoices/{first['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content == b"%PDF-1.4 R202500001"

    # Wiederholung: Altbelege bleiben unverändert
    again = api.post(f"{BASE}/invoices", json={"apply": True}).json()
    assert by_ref(again)["R202500001"]["status"] == "unchanged"

    # Nummernkreis: höchster alter Zählerstand 196 (auch der abgelehnte Beleg zählt)
    r = api.post(f"{BASE}/invoices/finish", json={"apply": True})
    assert r.status_code == 200 and "ab 197" in r.json()["notes"][0]
    ranges = {x["key"]: x for x in api.get("/api/number-ranges").json()}
    assert ranges["rechnungen.rechnung"]["next_value"] == 197


def test_rechnungen_auslassen(api, dolibarr):
    api.post(f"{BASE}/customers", json={"apply": True})
    api.post(f"{BASE}/items", json={"apply": True})
    skip = ["R202600196", " ", "X-1"]
    r = api.post(f"{BASE}/invoices", json={"apply": True, "skip": skip})
    assert r.status_code == 200, r.text
    entries = by_ref(r.json())
    assert entries["R202600196"]["status"] == "skipped"
    assert entries["R202600196"]["messages"] == ["auf Wunsch nicht übernommen"]
    assert r.json()["counts"] == {"created": 4, "skipped": 2}
    assert "Nicht in Dolibarr gefunden: X-1" in r.json()["notes"]
    # ausgelassene Belege zählen nicht für den Nummernkreis
    r = api.post(f"{BASE}/invoices/finish", json={"apply": True, "skip": skip})
    assert "ab 196" in r.json()["notes"][0]


def test_rechnungsmaske_global_oder_erkannt(api, dolibarr):
    tables = dolibarr.tables
    # Einstellung global (entity 0) und Mandant 1: die des Mandanten gilt
    tables["const"] = [
        {"name": "FACTURE_ADDON", "value": "mod_facture_terre", "entity": 0},
        {"name": "FACTURE_ADDON", "value": "mod_facture_mercure", "entity": 1},
        {"name": "FACTURE_MERCURE_MASK_INVOICE", "value": "R{yyyy}{00000}", "entity": 0},
    ]
    assert api.get(f"{BASE}/status").json()["invoice_numbers"]["last"] == 196
    # ohne Mercure: Maske aus den Nummern erkannt
    tables["const"] = [{"name": "FACTURE_ADDON", "value": "mod_facture_terre"}]
    r = api.post(f"{BASE}/invoices/finish", json={"apply": True})
    notes = r.json()["notes"]
    assert "Nummernmodul in Dolibarr: mod_facture_terre, keine Maske „Mercure“" in notes
    assert "Maske aus den Rechnungsnummern erkannt: R{yyyy}{00000}" in notes
    assert any("AuVo vergibt ab 197" in n for n in notes)


def test_nur_mit_recht(anon, db_url, tenant_id, module_candidates, dolibarr):
    assert anon.get(f"{BASE}/status").status_code == 401
    buero = add_user(db_url, tenant_id, "buero@example.com")
    assign_role(db_url, tenant_id, buero, "office")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "buero@example.com")
        assert c.get(f"{BASE}/status").status_code == 403
        assert c.post(f"{BASE}/customers", json={"apply": True}).status_code == 403


def test_status_bei_gesperrtem_ordner(api, dolibarr, tmp_path):
    """Im Betrieb ist /home für den Dienst gesperrt: Hinweis statt Fehler 500."""
    from auvo_erp_dolibarr_import.source import _PdfFolder

    locked = tmp_path / "zu"
    (locked / "documents").mkdir(parents=True)
    locked.chmod(0)
    try:
        folder = _PdfFolder(locked / "documents")
    finally:
        locked.chmod(0o755)
    assert folder.documents_denied and not folder.documents_configured()
    assert folder.pdf("R202500001") is None
    dolibarr.documents_denied = True
    s = api.get(f"{BASE}/status").json()
    assert s["connected"] and s["documents_denied"] is True

    missing = _PdfFolder(tmp_path / "fehlt")
    assert not missing.documents_denied and not missing.documents_configured()


def test_status_bei_ungueltiger_einstellung(api, monkeypatch):
    for url in ("mysql://leser:geheim@host:abc/db", "mysql://leser:geheim@[x/db"):
        monkeypatch.setenv("AUVO_DOLIBARR_URL", url)
        s = api.get(f"{BASE}/status").json()
        assert s["connected"] is False and "AUVO_DOLIBARR_URL" in s["error"]
        assert "geheim" not in s["error"]
        assert api.post(f"{BASE}/customers", json={}).status_code == 409
    monkeypatch.setenv("AUVO_DOLIBARR_ENTITY", "abc")
    s = api.get(f"{BASE}/status").json()
    assert "AUVO_DOLIBARR_ENTITY" in s["error"]
