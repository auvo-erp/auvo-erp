"""Tests für eigene Felder: Definitionen, Prüfung der Werte, Kundenstamm."""

import pytest

PERSONAL = {
    "is_personal": True,
    "purpose": "Kontaktaufnahme zur Auftragsabwicklung",
    "legal_basis": "contract",
    "retention_rule": "Mit dem Kunden löschen",
}


def field(api, key, field_type, entity="party", **extra):
    body = {"entity": entity, "key": key, "label": key.title(), "field_type": field_type, **extra}
    r = api.post("/api/fields", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def party(api, **extra):
    return api.post(
        "/api/parties", json={"kind": "company", "company_name": "Muster GmbH", **extra}
    )


def errors(r) -> dict[str, str]:
    """422-Antwort → {"custom.schlüssel": "Text"} wie im Frontend."""
    assert r.status_code == 422, r.text
    return {
        ".".join(str(p) for p in e["loc"] if p != "body"): e["msg"].removeprefix("Value error, ")
        for e in r.json()["detail"]
    }


# ---------- Definitionen ----------


def test_definition_anlegen_und_liste(api):
    f = field(api, "kennzeichen", "text", group_name="Fahrzeug", searchable=True)
    assert f["config"] == {} and f["archived_at"] is None
    field(api, "abteilung_intern", "text", entity="contact")

    r = api.get("/api/fields", params={"entity": "party"})
    assert [x["key"] for x in r.json()] == ["kennzeichen"]
    assert api.get(f"/api/fields/{f['id']}").json()["label"] == "Kennzeichen"
    assert {e["key"] for e in api.get("/api/fields/entities").json()} == {"party", "contact"}


def test_definition_schluessel_eindeutig_und_gueltig(api):
    field(api, "kennzeichen", "text")
    r = api.post(
        "/api/fields",
        json={"entity": "party", "key": "kennzeichen", "label": "X", "field_type": "text"},
    )
    assert r.status_code == 409
    assert "bereits vergeben" in r.json()["detail"]
    # gleicher Schlüssel bei einem anderen Objekt ist erlaubt
    field(api, "kennzeichen", "text", entity="contact")

    r = api.post(
        "/api/fields",
        json={"entity": "party", "key": "Kenn-Zeichen", "label": "X", "field_type": "text"},
    )
    assert "key" in errors(r)
    r = api.post(
        "/api/fields", json={"entity": "rechnung", "key": "x", "label": "X", "field_type": "text"}
    )
    assert errors(r) == {"entity": "Unbekanntes Objekt"}


def test_schluessel_und_typ_unveraenderlich(api):
    f = field(api, "kennzeichen", "text")
    r = api.patch(f"/api/fields/{f['id']}", json={"key": "anders", "field_type": "integer"})
    assert set(errors(r)) == {"key", "field_type"}
    # gleiche Werte mitschicken ist erlaubt
    r = api.patch(f"/api/fields/{f['id']}", json={"key": "kennzeichen", "label": "Kfz-Kennzeichen"})
    assert r.status_code == 200 and r.json()["label"] == "Kfz-Kennzeichen"


def test_datenschutz_angaben(api):
    r = api.post(
        "/api/fields",
        json={
            "entity": "contact",
            "key": "geburtstag",
            "label": "Geburtstag",
            "field_type": "date",
            "is_personal": True,
        },
    )
    assert set(errors(r)) == {"purpose", "legal_basis", "retention_rule"}

    f = field(api, "geburtstag", "date", entity="contact", **PERSONAL)
    r = api.patch(f"/api/fields/{f['id']}", json={"purpose": None})
    assert set(errors(r)) == {"purpose"}

    r = api.post(
        "/api/fields",
        json={
            "entity": "contact",
            "key": "allergien",
            "label": "Allergien",
            "field_type": "text",
            "special_category": True,
            **PERSONAL,
        },
    )
    assert "Art. 9" in errors(r)["special_category"]


def test_regeln_passen_zum_typ(api):
    def bad(field_type, config, **extra):
        r = api.post(
            "/api/fields",
            json={
                "entity": "party",
                "key": "f",
                "label": "F",
                "field_type": field_type,
                "config": config,
                **extra,
            },
        )
        return errors(r)

    assert bad("select", {}) == {"config.options": "Mindestens eine Option angeben"}
    assert (
        "doppelt"
        in bad("select", {"options": [{"key": "a", "label": "A"}, {"key": "a", "label": "B"}]})[
            "config.options"
        ]
    )
    assert bad("boolean", {"max_length": 5}) == {"config.max_length": "Passt nicht zum Feldtyp"}
    assert bad("text", {"pattern": "(["}) == {"config.pattern": "Kein gültiger regulärer Ausdruck"}
    assert bad("integer", {"min": 10, "max": 1}) == {
        "config.max": "Maximum ist kleiner als Minimum"
    }
    assert "Unbekannte Regel" in bad("text", {"farbe": "rot"})["config"]
    assert "searchable" in bad("integer", {}, searchable=True)
    assert bad("integer", {"max": 5}, default_value=9) == {
        "default_value": "Wert darf höchstens 5 sein"
    }


def test_optionen_nur_archivieren(api):
    f = field(
        api,
        "farbe",
        "select",
        config={"options": [{"key": "rot", "label": "Rot"}, {"key": "blau", "label": "Blau"}]},
    )
    r = api.patch(
        f"/api/fields/{f['id']}", json={"config": {"options": [{"key": "rot", "label": "Rot"}]}}
    )
    assert "nur archivieren: blau" in errors(r)["config.options"]

    r = api.patch(
        f"/api/fields/{f['id']}",
        json={
            "config": {
                "options": [
                    {"key": "rot", "label": "Signalrot"},
                    {"key": "blau", "label": "Blau", "archived": True},
                ]
            }
        },
    )
    assert r.status_code == 200
    assert r.json()["config"]["options"][0]["label"] == "Signalrot"


def test_definition_archivieren(api):
    f = field(api, "alt", "text")
    r = api.patch(f"/api/fields/{f['id']}", json={"archived": True})
    assert r.json()["archived_at"] is not None
    assert api.get("/api/fields", params={"entity": "party"}).json() == []
    alle = api.get("/api/fields", params={"entity": "party", "include_archived": True}).json()
    assert [x["key"] for x in alle] == ["alt"]
    assert (
        api.patch(f"/api/fields/{f['id']}", json={"archived": False}).json()["archived_at"] is None
    )


def test_unbekannte_definition(api):
    r = api.get("/api/fields/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404


# ---------- Werte je Feldtyp ----------


@pytest.mark.parametrize(
    ("field_type", "config", "value", "stored"),
    [
        ("text", {}, "  HH-AB 123 ", "HH-AB 123"),
        ("textarea", {}, "Zeile 1\nZeile 2", "Zeile 1\nZeile 2"),
        ("integer", {"min": 0}, 3, 3),
        ("integer", {}, "12", 12),
        ("decimal", {"decimals": 3}, "1,5", "1.500"),
        ("currency", {}, "1.234,50", "1234.50"),
        ("currency", {}, 99, "99.00"),
        ("percent", {"min": 0, "max": 100}, 19.5, "19.50"),
        ("date", {}, "2027-03-01", "2027-03-01"),
        ("datetime", {}, "2027-03-01T09:30", "2027-03-01T09:30+01:00"),
        ("datetime", {}, "2027-07-01T09:30:00Z", "2027-07-01T09:30+00:00"),
        ("boolean", {}, False, False),
        ("select", {"options": [{"key": "rot", "label": "Rot"}]}, "rot", "rot"),
        (
            "multiselect",
            {"options": [{"key": "a", "label": "A"}, {"key": "b", "label": "B"}]},
            ["b", "a", "b"],
            ["b", "a"],
        ),
        ("email", {}, "Rechnung@Example.DE", "Rechnung@example.de"),
        ("phone", {}, "+49  40 123456", "+49 40 123456"),
        ("url", {}, "www.example.de", "https://www.example.de"),
    ],
)
def test_gueltige_werte(api, field_type, config, value, stored):
    field(api, "wert", field_type, config=config)
    r = party(api, custom={"wert": value})
    assert r.status_code == 201, r.text
    assert r.json()["custom"] == {"wert": stored}


@pytest.mark.parametrize(
    ("field_type", "config", "value", "message"),
    [
        ("text", {"max_length": 3}, "abcd", "Höchstens 3 Zeichen"),
        ("text", {}, "a\nb", "Nur eine Zeile erlaubt"),
        (
            "text",
            {"pattern": r"[A-Z]{1,3}-\d+", "pattern_hint": "z. B. HH-123"},
            "x",
            "z. B. HH-123",
        ),
        ("text", {}, 5, "Text erwartet"),
        ("integer", {}, 1.5, "Ganze Zahl erwartet"),
        ("integer", {}, True, "Ganze Zahl erwartet"),
        ("integer", {"min": 1}, 0, "Wert muss mindestens 1 sein"),
        ("decimal", {"decimals": 0}, "1,5", "Keine Nachkommastellen erlaubt"),
        ("currency", {}, "1.005", "Höchstens 2 Nachkommastellen"),
        ("currency", {}, "zehn", "Zahl erwartet"),
        ("percent", {"max": 100}, 101, "Wert darf höchstens 100 sein"),
        ("date", {}, "01.03.2027", "Datum erwartet (JJJJ-MM-TT)"),
        ("datetime", {}, "morgen", "Datum mit Uhrzeit erwartet"),
        ("boolean", {}, "ja", "Ja oder Nein erwartet"),
        ("select", {"options": [{"key": "rot", "label": "Rot"}]}, "gruen", "Ungültige Auswahl"),
        (
            "multiselect",
            {"options": [{"key": "a", "label": "A"}]},
            "a",
            "Liste von Optionen erwartet",
        ),
        ("email", {}, "keine-mail", "Keine gültige E-Mail-Adresse"),
        ("phone", {}, "abc", "Keine gültige Telefonnummer"),
        ("url", {}, "ftp://example.de", "Keine gültige Internetadresse (http:// oder https://)"),
    ],
)
def test_ungueltige_werte(api, field_type, config, value, message):
    field(api, "wert", field_type, config=config)
    assert errors(party(api, custom={"wert": value})) == {"custom.wert": message}


def test_archivierte_option_bleibt_gueltig(api):
    opts = [{"key": "rot", "label": "Rot"}, {"key": "blau", "label": "Blau"}]
    f = field(api, "farbe", "select", config={"options": opts})
    p = party(api, custom={"farbe": "blau"}).json()

    opts[1]["archived"] = True
    api.patch(f"/api/fields/{f['id']}", json={"config": {"options": opts}})

    # gespeicherter Wert bleibt gültig, neu wählen lässt sich die Option nicht mehr
    r = api.patch(f"/api/parties/{p['id']}", json={"custom": {"farbe": "blau"}})
    assert r.status_code == 200
    assert errors(party(api, custom={"farbe": "blau"})) == {"custom.farbe": "Ungültige Auswahl"}


# ---------- Kundenstamm ----------


def test_pflichtfeld_und_standardwert(api):
    field(api, "kennzeichen", "text", required=True)
    field(api, "rahmenvertrag", "boolean", required=True, default_value=False)

    assert errors(party(api)) == {"custom.kennzeichen": "Pflichtfeld"}
    r = party(api, custom={"kennzeichen": "HH-AB 1"})
    assert r.status_code == 201
    p = r.json()
    assert p["custom"] == {"kennzeichen": "HH-AB 1", "rahmenvertrag": False}

    # Pflichtfeld lässt sich nicht leeren
    r = api.patch(f"/api/parties/{p['id']}", json={"custom": {"kennzeichen": ""}})
    assert errors(r) == {"custom.kennzeichen": "Pflichtfeld"}


def test_neues_pflichtfeld_blockiert_bestand_nicht(api):
    p = party(api).json()
    field(api, "kennzeichen", "text", required=True)
    r = api.patch(f"/api/parties/{p['id']}", json={"notes": "Bestand ohne Kennzeichen"})
    assert r.status_code == 200
    assert r.json()["custom"] == {}


def test_patch_je_schluessel(api):
    field(api, "a", "text")
    field(api, "b", "integer")
    p = party(api, custom={"a": "x", "b": 1}).json()

    r = api.patch(f"/api/parties/{p['id']}", json={"custom": {"b": 2}})
    assert r.json()["custom"] == {"a": "x", "b": 2}
    r = api.patch(f"/api/parties/{p['id']}", json={"custom": {"a": None}})
    assert r.json()["custom"] == {"b": 2}
    # ohne custom bleibt alles, wie es ist
    r = api.patch(f"/api/parties/{p['id']}", json={"notes": "x"})
    assert r.json()["custom"] == {"b": 2}


def test_unbekannte_und_archivierte_felder(api):
    f = field(api, "alt", "text")
    p = party(api, custom={"alt": "Wert"}).json()
    api.patch(f"/api/fields/{f['id']}", json={"archived": True})

    assert errors(party(api, custom={"gibtsnicht": 1})) == {"custom.gibtsnicht": "Unbekanntes Feld"}
    r = api.patch(f"/api/parties/{p['id']}", json={"custom": {"alt": "neu"}})
    assert errors(r) == {"custom.alt": "Feld ist archiviert"}

    # Daten des archivierten Felds bleiben erhalten
    r = api.patch(f"/api/parties/{p['id']}", json={"notes": "x"})
    assert r.json()["custom"] == {"alt": "Wert"}


def test_fehler_gesammelt_mit_pfad(api):
    field(api, "anzahl", "integer")
    field(api, "kennzeichen", "text", entity="contact", required=True)
    r = party(
        api,
        custom={"anzahl": "viele"},
        contacts=[{"last_name": "Peters"}],
    )
    assert errors(r) == {
        "custom.anzahl": "Ganze Zahl erwartet",
        "contacts.0.custom.kennzeichen": "Pflichtfeld",
    }


def test_eigene_felder_bei_ansprechpartnern(api):
    field(api, "durchwahl", "phone", entity="contact")
    p = party(api, contacts=[{"last_name": "Peters", "custom": {"durchwahl": "-123"}}]).json()
    contact = p["contacts"][0]
    assert contact["custom"] == {"durchwahl": "-123"}

    base = f"/api/parties/{p['id']}/contacts"
    r = api.post(base, json={"last_name": "Brandt", "custom": {"durchwahl": "x"}})
    assert errors(r) == {"custom.durchwahl": "Keine gültige Telefonnummer"}
    r = api.patch(f"{base}/{contact['id']}", json={"custom": {"durchwahl": "+49 40 1"}})
    assert r.status_code == 200 and r.json()["custom"] == {"durchwahl": "+49 40 1"}


def test_suche_ueber_eigene_felder(api):
    field(api, "kennzeichen", "text", searchable=True)
    field(api, "intern", "text")
    field(api, "kuerzel", "text", entity="contact", searchable=True)
    party(api, company_name="Folien Nord", custom={"kennzeichen": "HH-XY 42", "intern": "geheim"})
    party(
        api,
        company_name="Textil Süd",
        contacts=[{"last_name": "Peters", "custom": {"kuerzel": "PTR"}}],
    )

    def names(q):
        return [i["display_name"] for i in api.get("/api/parties", params={"q": q}).json()["items"]]

    assert names("xy 42") == ["Folien Nord"]
    assert names("geheim") == []  # nicht durchsuchbar
    assert names("ptr") == ["Textil Süd"]
