"""Bank 0.6: Widget „Bankbuchungen“ (letzte Buchungen der Firma, offene, veraltete Konten)."""

from camtdata import PRIVAT_IBAN, Tx, camt053
from test_bank import TODAY, account, open_lines, party, sql, upload

ZWEITKONTO = "DE02100100109307118603"


def test_letzte_buchungen_ohne_private(api, db_url):
    party(api)  # Name wie der Kunde: Eingänge gelten als geschäftlich
    a = account(api)
    upload(
        api,
        camt053(
            [
                Tx("20.00", TODAY, text="Anzahlung"),
                Tx("50.00", TODAY, name="Oma Erna", iban=PRIVAT_IBAN, text="Geburtstag"),
                Tx("119.00", TODAY, text="Folierung"),
            ]
        ),
    )
    lines = {x["remittance"]: x for x in open_lines(api)}
    r = api.post(f"/api/bank/lines/{lines['Anzahlung']['id']}/other", json={"note": "Vorkasse"})
    assert r.status_code == 200, r.text

    r = api.get("/api/bank/dashboard")
    assert r.status_code == 200, r.text
    d = r.json()
    # private Buchung fehlt, ohne Modul Buchhaltung keine Zahl „nicht kontiert“
    assert (d["open_count"], d["unassigned_count"], d["stale"]) == (1, None, [])
    assert sorted((x["remittance"], x["status"], x["result"]) for x in d["items"]) == [
        ("Anzahlung", "done", "other"),
        ("Folierung", "open", None),
    ]
    assert {x["account_name"] for x in d["items"]} == {"Geschäftskonto"}

    d = api.get("/api/bank/dashboard", params={"only_open": True, "limit": 1}).json()
    assert [x["remittance"] for x in d["items"]] == ["Folierung"]

    # veraltet: Auszug vor 10 Tagen, zweites Konto nie eingelesen
    sql(
        db_url,
        "UPDATE bank_accounts SET last_import_at = now() - interval '10 days' WHERE id = :id",
        {"id": a["id"]},
    )
    r = api.post("/api/bank/accounts", json={"name": "Tagesgeld", "iban": ZWEITKONTO})
    assert r.status_code == 201, r.text
    stale = api.get("/api/bank/dashboard").json()["stale"]
    assert [(x["name"], x["days"]) for x in stale] == [("Geschäftskonto", 10), ("Tagesgeld", None)]
    assert api.get("/api/bank/dashboard", params={"stale_days": 14}).json()["stale"] == [
        {"id": stale[1]["id"], "name": "Tagesgeld", "last_import_at": None, "days": None}
    ]
