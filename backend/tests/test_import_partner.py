"""Import von Kunden und Lieferanten aus CSV (0.92) über /api/imports."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp.testing import CSRF, add_tenant, add_user, assign_role, login, make_app

URL = "/api/imports/core.parties"


def send(api, content: str, **params):
    """Datei prüfen und mit der vorgeschlagenen Zuordnung laufen lassen."""
    file = {"file": ("kunden.csv", content.encode(), "text/csv")}
    p = api.post(f"{URL}/preview", files=file)
    assert p.status_code == 200, p.text
    mapping = {c["index"]: c["target"] for c in p.json()["file_columns"] if c["target"]}
    data = {"mapping": mapping, "options": p.json()["options"], **params}
    r = api.post(f"{URL}/run", files=file, data={"data": json.dumps(data)})
    assert r.status_code == 200, r.text
    return r.json()


def parties(api, **params) -> list[dict]:
    items = api.get("/api/parties", params={"limit": 200, **params}).json()["items"]
    return sorted(items, key=lambda p: p["number"])


def detail(api, number: str) -> dict:
    found = next(p for p in parties(api) if p["number"] == number)
    return api.get(f"/api/parties/{found['id']}").json()


FULL = "\n".join(
    [
        "Kundennummer;Firma;Vorname;Nachname;Straße;Hausnummer;PLZ;Ort;Land;E-Mail;"
        "Zahlungsziel;Skonto;Skontofrist;IBAN;Tags;"
        "Lieferadresse Straße;Lieferadresse PLZ;Lieferadresse Ort",
        "000120;Muster GmbH;Erika;Muster;Hauptstr.;5;1067;Dresden;Deutschland;info@example.com;"
        "30 Tage;2,5;10;DE89 3704 0044 0532 0130 00;A,B;"
        "Lagerweg 1;12345;Halle",
        ";;Max;Beispiel;Weg 1;;1010;Wien;Österreich;max@example.com;;;;;;;;",
    ]
)


def test_probelauf_aendert_nichts_und_uebernahme(api):
    dry = send(api, FULL)
    assert not dry["applied"] and dry["counts"]["created"] == 2
    assert parties(api) == []

    done = send(api, FULL, apply=True)
    assert done["applied"] and done["counts"]["created"] == 2
    assert done["entries"][0]["messages"] == ["PLZ 1067 zu 01067 ergänzt"]
    # der Kreis zählt hinter der übernommenen Nummer weiter, mit gleicher Stellenzahl
    assert [p["number"] for p in parties(api)] == ["000120", "000121"]
    assert done["notes"] == ["Kundennummern: Neue Nummern beginnen bei 000121"]

    firma = detail(api, "000120")
    assert (firma["kind"], firma["is_customer"], firma["is_supplier"]) == ("company", True, False)
    assert firma["last_name"] is None  # Name neben der Firma = Ansprechpartner
    assert [(c["first_name"], c["last_name"]) for c in firma["contacts"]] == [("Erika", "Muster")]
    assert firma["payment_terms_days"] == 30 and firma["skonto_days"] == 10
    assert firma["tags"] == ["A", "B"]
    assert firma["bank_accounts"][0]["iban"] == "DE89370400440532013000"
    address = {a["kind"]: (a["street"], a["postal_code"], a["city"]) for a in firma["addresses"]}
    assert address == {
        "billing": ("Hauptstr. 5", "01067", "Dresden"),
        "shipping": ("Lagerweg 1", "12345", "Halle"),
    }
    person = detail(api, "000121")
    assert person["kind"] == "person" and person["display_name"] == "Max Beispiel"
    assert person["addresses"][0]["country"] == "AT"

    log = api.get("/api/audit", params={"limit": 200}).json()["items"]
    assert any(e["summary"].startswith("Import Kunden und Lieferanten: 2 neu") for e in log)


def test_mehrere_ansprechpartner(api):
    r = send(
        api,
        "Kundennummer;Firma;Ansprechpartner;Ansprechpartner: E-Mail\n"
        "K1;Muster GmbH;Frau Erika Muster;e@example.com\n"
        "K1;;Beispiel, Max;\n"
        "K1;Andere GmbH;Eva Klein;\n"
        "K1;Muster GmbH;;\n",
        apply=True,
    )
    assert [(e["line"], e["status"], e["lines"]) for e in r["entries"]] == [
        (2, "created", 2),
        (4, "rejected", 1),
        (5, "rejected", 1),
    ]
    contacts = detail(api, "K1")["contacts"]
    assert [(c["salutation"], c["first_name"], c["last_name"]) for c in contacts] == [
        ("Frau", "Erika", "Muster"),
        (None, "Max", "Beispiel"),
    ]
    assert contacts[0]["is_primary"]
    assert "Nummernkreise" in r["notes"][0]  # „K1“ passt nicht zum Format


def test_fehlerhafte_zeilen_bleiben_draussen(api):
    r = send(
        api,
        "Nummer;Firma;Mail;Zahlungsziel;USt-IdNr.;Skonto;Skontofrist;PLZ;Ort;Straße;Land\n"
        "1;Gut GmbH;;;;;;;;;\n"
        "2;Mail GmbH;keine-mail;;;;;;;;\n"
        "3;Ziel GmbH;;bald;;;;;;;\n"
        "4;USt GmbH;;;DE12;;;;;;\n"
        "5;Skonto GmbH;;;;2;;;;;\n"
        "6;;;;;;;;;;\n"
        "7;Ort GmbH;;;;;;12345;Ort;;\n"
        "8;Land GmbH;;;;;;1;A;B;Absurdistan\n"
        "9;PLZ GmbH;;;;;;1;A;B;\n",
        apply=True,
    )
    status = {e["ref"]: (e["status"], e["messages"]) for e in r["entries"]}
    assert status["1"] == ("created", [])
    assert status["2"][1] == ["E-Mail: keine gültige E-Mail-Adresse"]
    assert status["3"][1] == ["Zahlungsziel: „bald“ ist keine ganze Zahl"]
    assert "USt-IdNr." in status["4"][1][0] and "Skontofrist fehlt" in status["5"][1][0]
    assert "Nachname ist Pflicht" in status["6"][1][0]
    assert status["7"] == ("created", ["Rechnungsanschrift ausgelassen, es fehlt: Straße"])
    assert "Absurdistan" in status["8"][1][0] and "fünfstellig" in status["9"][1][0]
    assert [p["number"] for p in parties(api)] == ["1", "7"]


def test_vorhandene_ueberspringen_oder_aktualisieren(api):
    send(api, FULL, apply=True)
    before = detail(api, "000120")
    table = (
        "Nummer;Firma;Telefon;Ort;Nachname;Vorname;Mobil;Notizen\n"
        "000120;Muster AG;0611 1;Leipzig;Muster;Erika;0170 1;\n"
    )
    r = send(api, table, apply=True)
    assert r["counts"]["skipped"] == 1 and not r["entries"][0]["release"]
    assert detail(api, "000120") == before

    r = send(api, table, apply=True, update=True)
    assert r["entries"][0]["status"] == "changed"
    after = detail(api, "000120")
    assert (after["company_name"], after["phone"]) == ("Muster AG", "0611 1")
    # nicht zugeordnete oder leere Angaben bleiben
    for key in ("email", "payment_terms_days", "skonto_percent", "tags", "bank_accounts"):
        assert after[key] == before[key]
    billing = next(a for a in after["addresses"] if a["kind"] == "billing")
    assert (billing["street"], billing["city"]) == ("Hauptstr. 5", "Leipzig")
    assert len(after["addresses"]) == 2
    assert [(c["last_name"], c["mobile"]) for c in after["contacts"]] == [("Muster", "0170 1")]
    assert send(api, table, update=True)["counts"]["unchanged"] == 1


def test_archivierte_bleiben_archiviert(api):
    send(api, "Nummer;Firma\n1;Alt GmbH\n", apply=True)
    party = parties(api)[0]
    api.patch(f"/api/parties/{party['id']}", json={"archived": True})
    r = send(api, "Nummer;Firma;Telefon\n1;Alt GmbH;0611 1\n", apply=True, update=True)
    assert r["entries"][0]["changes"] == ["Telefon"]
    assert api.get(f"/api/parties/{party['id']}").json()["archived_at"]


def test_moegliche_dubletten_freigeben(api):
    send(api, FULL, apply=True)
    table = (
        "Firma;Mail;Straße;PLZ;Ort\n"
        "Andere GmbH;INFO@example.com;;;\n"
        "muster gmbh;;Weg 1;01067;Dresden\n"
        "Muster GmbH;;Weg 1;12345;Ort\n"
        "Muster GmbH;neu@example.com;Weg 1;12345;Ort\n"
    )
    r = send(api, table)
    assert [(e["status"], e["release"]) for e in r["entries"]] == [
        ("skipped", True),
        ("skipped", True),
        ("created", False),
        ("skipped", True),  # Dublette innerhalb der Datei
    ]
    assert "gleiche E-Mail wie Muster GmbH (000120)" in r["entries"][0]["messages"][0]
    assert "Zeile 4" in r["entries"][3]["messages"][0]
    r = send(api, table, release=[2, 5], apply=True)
    assert [e["status"] for e in r["entries"]] == ["created", "skipped", "created", "created"]


def test_rollen(api):
    r = send(api, "Firma;Lieferant\nA GmbH;ja\nB GmbH;nein\nC GmbH;\n", apply=True)
    assert r["counts"]["created"] == 3
    roles = {
        p["display_name"]: (p["is_customer"], p["is_supplier"], p["number"]) for p in parties(api)
    }
    assert roles["A GmbH"] == (False, True, "100001")
    assert roles["B GmbH"][:2] == roles["C GmbH"][:2] == (True, False)
    send(api, "Firma;Ort\nD GmbH;\n", options={"role": "supplier"}, apply=True)
    assert next(p for p in parties(api) if p["display_name"] == "D GmbH")["number"] == "100002"


def test_nummernkreis_laeuft_nur_vorwaerts(api):
    send(api, "Firma\nErste GmbH\n", apply=True)  # 10001 aus dem Kreis
    send(api, "Nummer;Firma\n500;Alt GmbH\n", apply=True)
    r = send(api, "Nummer;Firma\n;Neu GmbH\n10002;Hoch GmbH\n", apply=True)
    assert r["counts"]["created"] == 2
    assert next(e for e in r["entries"] if e["line"] == 2)["ref"] == "10003"


def test_eigene_felder(api):
    for field in (
        {"key": "seit", "label": "Kunde seit", "field_type": "date"},
        {"key": "netto", "label": "Rabatt", "field_type": "percent"},
        {
            "key": "stufe",
            "label": "Stufe",
            "field_type": "select",
            "config": {"options": [{"key": "a", "label": "Gold"}, {"key": "b", "label": "Silber"}]},
        },
    ):
        r = api.post("/api/fields", json={"entity": "party", **field})
        assert r.status_code == 201, r.text
    r = send(
        api,
        "Nummer;Firma;Kunde seit;Rabatt;Stufe\n1;A GmbH;01.05.2020;7,5;gold\n2;B GmbH;;;Bronze\n",
        apply=True,
    )
    assert detail(api, "1")["custom"] == {"seit": "2020-05-01", "netto": "7.50", "stufe": "a"}
    assert "erlaubt: Gold, Silber" in r["entries"][1]["messages"][0]


def test_gesperrte_kunden_bleiben(api, db_url, tenant_id):
    send(api, "Nummer;Firma\n1;Geheim GmbH\n", apply=True)
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        conn.execute(text("UPDATE parties SET locked_at = now(), locked_until = now()"))
    engine.dispose()
    r = send(api, "Nummer;Firma\n1;Geheim GmbH\n;Geheim GmbH\n", update=True)
    assert [e["status"] for e in r["entries"]] == ["rejected", "skipped"]
    assert r["entries"][1]["messages"] == ["Mögliche Dublette: gleicher Name wie einem gesperrten"
                                           " Eintrag"]  # fmt: skip


def test_zuordnung_wird_gemerkt(api):
    file = {"file": ("k.csv", b"Bez;Ort;Stadtteil\nA GmbH;Ort;x\n", "text/csv")}
    p = api.post(f"{URL}/preview", files=file).json()
    assert [c["target"] for c in p["file_columns"]] == [None, "city", None]
    data = {"mapping": {"0": "company_name"}, "options": {"role": "supplier"}, "apply": True}
    r = api.post(f"{URL}/run", files=file, data={"data": json.dumps(data)})
    assert r.json()["counts"]["created"] == 1
    p = api.post(f"{URL}/preview", files=file).json()
    assert [c["target"] for c in p["file_columns"]] == ["company_name", None, None]
    assert p["options"] == {"role": "supplier"}


@pytest.mark.parametrize(
    "mapping", [{}, {"9": "email"}, {"0": "gibtsnicht"}, {"0": "email", "1": "email"}, {"0": ""}]
)
def test_falsche_zuordnung(api, mapping):
    file = {"file": ("k.csv", b"a;b\n1;2\n", "text/csv")}
    r = api.post(f"{URL}/run", files=file, data={"data": json.dumps({"mapping": mapping})})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_muster_wird_vollstaendig_erkannt(api):
    r = api.get(f"{URL}/template")
    header = r.content.decode("utf-8-sig").strip()
    file = {"file": ("m.csv", f"{header}\nx\n".encode(), "text/csv")}
    p = api.post(f"{URL}/preview", files=file).json()
    assert all(c["target"] for c in p["file_columns"])
    assert len(p["file_columns"]) == len(p["columns"])


def test_defekte_und_zu_grosse_datei(api):
    r = api.post(f"{URL}/preview", files={"file": ("k.xlsx", b"PK\x03\x04", "x/y")})
    assert r.status_code == 422 and "beschädigt" in r.json()["detail"]
    big = b"a\n" + b"1" * (10 * 1024 * 1024)
    r = api.post(f"{URL}/preview", files={"file": ("k.csv", big, "text/csv")})
    assert r.status_code == 413
    assert api.get("/api/imports/gibt.esnicht/template").status_code == 404


def test_rechte_und_mandanten(api, db_url, tenant_id):
    send(api, "Nummer;Firma\n1;A GmbH\n", apply=True)
    file = {"file": ("k.csv", b"Nummer;Firma\n1;B GmbH\n", "text/csv")}
    data = {"data": json.dumps({"mapping": {"0": "number", "1": "company_name"}, "apply": True})}

    other = add_tenant(db_url, "Zweiter", "zweiter")
    uid = add_user(db_url, tenant_id, "ohne@example.com")
    assign_role(db_url, tenant_id, uid, "employee")
    add_user(db_url, other, "zwei@example.com", admin=True)
    with TestClient(make_app(db_url), headers=CSRF) as client:
        login(client, "ohne@example.com")
        assert client.get("/api/imports").status_code == 403
        assert client.post(f"{URL}/run", files=file, data=data).status_code == 403
        # Recht zum Importieren allein genügt nicht
        grant(db_url, tenant_id, uid, "system.import")
        assert client.get("/api/imports").json() == []
        assert client.post(f"{URL}/run", files=file, data=data).status_code == 403
    with TestClient(make_app(db_url), headers=CSRF) as client:
        login(client, "zwei@example.com")
        r = client.post(f"{URL}/run", files=file, data=data)
        assert r.json()["counts"]["created"] == 1  # Nummer 1 gibt es in diesem Mandanten nicht
        assert [p["display_name"] for p in parties(client)] == ["B GmbH"]
    assert [p["display_name"] for p in parties(api)] == ["A GmbH"]


def grant(db_url: str, tenant_id: str, user_id: str, permission: str) -> None:
    """Dem Benutzer genau dieses Recht geben (statt seiner bisherigen Rollen)."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        role = conn.execute(
            text(
                "INSERT INTO roles (id, key, name) "
                "VALUES (gen_random_uuid(), 'imp', 'Import') RETURNING id"
            )
        ).scalar_one()
        conn.execute(
            text("INSERT INTO role_permissions (role_id, permission) VALUES (:r, :p)"),
            {"r": role, "p": permission},
        )
        conn.execute(text("DELETE FROM role_assignments WHERE user_id = :u"), {"u": user_id})
        conn.execute(
            text(
                "INSERT INTO role_assignments (id, role_id, user_id) "
                "VALUES (gen_random_uuid(), :r, :u)"
            ),
            {"r": role, "u": user_id},
        )
    engine.dispose()
