"""Dolibarr-Import 0.2: Bankverbindungen aus llx_societe_rib (erfundene Daten)."""

from test_import import BASE, by_ref, parties

from auvo_erp_dolibarr_import import mapping as m

IBAN_A = "DE89370400440532013000"
IBAN_B = "DE02120300000000202051"
IBAN_C = "DE02500105170137075030"

RIBS = [
    # Muster Werbetechnik: zwei Konten, Standard zuerst
    {"rowid": 1, "fk_soc": 1, "type": "ban", "label": "Nebenkonto", "iban_prefix": IBAN_B,
     "bic": "", "proprio": "", "bank": "", "default_rib": 0},
    {"rowid": 2, "fk_soc": 1, "type": "ban", "label": "Hauptkonto",
     "iban_prefix": "DE89 3704 0044 0532 0130 00", "bic": "COBADEFFXXX",
     "proprio": "Muster Werbetechnik GmbH", "bank": "Commerzbank", "default_rib": 1},
    # Erika: Karte (nicht übernommen) und altes Konto ohne IBAN
    {"rowid": 3, "fk_soc": 2, "type": "card", "label": "Visa", "default_rib": 0},
    {"rowid": 4, "fk_soc": 2, "type": "ban", "label": "Alt", "iban_prefix": "",
     "number": "1234567", "code_banque": "10010010", "default_rib": 0},
    # Lieferant: ungültige IBAN, BIC kaputt
    {"rowid": 5, "fk_soc": 3, "type": "ban", "label": "", "iban_prefix": "DE00123456789012345678",
     "bic": "XX", "default_rib": 1},
    # Test Kunde (nicht übernommen)
    {"rowid": 6, "fk_soc": 5, "type": "ban", "iban_prefix": IBAN_C, "default_rib": 1},
]  # fmt: skip


def test_umwandlung():
    hints: list[str] = []
    assert m.bank_account(RIBS[1], hints) == {
        "iban": IBAN_A,
        "bic": "COBADEFFXXX",
        "holder": "Muster Werbetechnik GmbH",
        "note": "Hauptkonto · Commerzbank",
    }
    assert m.bank_account(RIBS[2], hints) is None and hints == []  # Karte: still
    assert m.bank_account(RIBS[3], hints) is None
    assert hints == ["Bankverbindung Alt: nur Kontonummer/BLZ, keine IBAN – nicht übernommen"]
    hints.clear()
    assert m.bank_account(RIBS[4], hints)["bic"] is None
    assert "BIC XX ungültig" in hints[0]
    # ohne Spalte type (alte Dolibarr-Versionen): Bankkonto
    assert m.bank_account({"iban_prefix": IBAN_C}, [])["iban"] == IBAN_C
    grouped = m.bank_accounts_by_party(RIBS)
    assert [r["rowid"] for r in grouped[1]] == [2, 1]


def test_eigener_schritt_ergaenzt_nur_bankverbindungen(api, dolibarr):
    skip = ["100001"]
    assert api.post(f"{BASE}/customers", json={"apply": True, "skip": skip}).status_code == 200
    found = parties(api)
    muster_id = found["Muster Werbetechnik GmbH"]["id"]
    # in AuVo geändert: darf der Schritt nicht überschreiben
    assert api.patch(f"/api/parties/{muster_id}", json={"phone": "040 999"}).status_code == 200
    dolibarr.tables["societe"][0]["phone"] = "030 123456"
    dolibarr.tables["societe_rib"] = RIBS

    assert api.get(f"{BASE}/status").json()["counts"]["bank_accounts"] == 5
    dry = api.post(f"{BASE}/bank-accounts", json={"apply": False}).json()
    assert dry["applied"] is False
    assert api.get(f"/api/parties/{muster_id}").json()["bank_accounts"] == []

    r = api.post(f"{BASE}/bank-accounts", json={"apply": True})
    assert r.status_code == 200, r.text
    entries = by_ref(r.json())
    assert entries["000001"]["status"] == "created"
    assert entries["000001"]["changes"] == [
        "DE89 3704 0044 0532 0130 00",
        "DE02 1203 0000 0000 2020 51",
    ]
    assert entries["000002"]["status"] == "unchanged"
    assert "keine IBAN" in entries["000002"]["messages"][0]
    assert entries["SU00001"]["status"] == "rejected"
    assert entries["100001"]["status"] == "skipped"
    assert "noch nicht übernommen" in entries["100001"]["messages"][0]

    muster = api.get(f"/api/parties/{muster_id}").json()
    assert muster["phone"] == "040 999"  # Stammdaten unberührt
    assert {(b["iban"], b["bic"], b["holder"], b["note"]) for b in muster["bank_accounts"]} == {
        (IBAN_A, "COBADEFFXXX", "Muster Werbetechnik GmbH", "Hauptkonto · Commerzbank"),
        (IBAN_B, None, None, "Nebenkonto"),
    }
    # Wiederholung: nichts doppelt
    again = by_ref(api.post(f"{BASE}/bank-accounts", json={"apply": True}).json())
    assert again["000001"]["status"] == "unchanged"
    assert len(api.get(f"/api/parties/{muster_id}").json()["bank_accounts"]) == 2
    events = [e["action"] for e in api.get("/api/audit").json()["items"]]
    assert "dolibarr.import.bank_accounts" in events


def test_schritt_kunden_bringt_bankverbindungen_mit(api, dolibarr):
    dolibarr.tables["societe_rib"] = RIBS
    r = api.post(f"{BASE}/customers", json={"apply": True})
    assert r.status_code == 200, r.text
    entries = {e["name"]: e for e in r.json()["entries"]}
    lieferant = entries["Folien Lieferant AG"]["messages"]
    assert any("ausgelassen" in x for x in lieferant)  # ungültige IBAN
    found = parties(api)
    muster = api.get(f"/api/parties/{found['Muster Werbetechnik GmbH']['id']}").json()
    assert len(muster["bank_accounts"]) == 2
    erika = api.get(f"/api/parties/{found['Erika Beispiel']['id']}").json()
    assert erika["bank_accounts"] == []  # nur Karte und Konto ohne IBAN
