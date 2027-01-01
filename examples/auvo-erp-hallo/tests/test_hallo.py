def test_gruss(api):
    r = api.get("/api/hallo/gruss", params={"name": "Kim"})
    assert r.status_code == 200
    assert r.json() == {"text": "Hallo Kim, hier spricht das Modul 'hallo'."}


def test_gruss_nur_angemeldet(anon):
    assert anon.get("/api/hallo/gruss").status_code == 401


def test_modul_aktiv_mit_menue_und_recht(api):
    modules = {m["id"]: m for m in api.get("/api/modules").json()}
    assert modules["hallo"]["status"] == "active"
    assert {"module": "hallo", "path": "/hallo"}.items() <= api.get("/api/menu").json()[0].items()
    keys = {p["key"] for p in api.get("/api/access/permissions").json()}
    assert "hallo.lesen" in keys


def test_einstellungen(api):
    r = api.put(
        "/api/modules/hallo/settings", json={"values": {"gruss": "Moin", "ausrufezeichen": True}}
    )
    assert r.status_code == 200, r.text
    text = api.get("/api/hallo/gruss", params={"name": "Kim"}).json()["text"]
    assert text == "Moin Kim, hier spricht das Modul 'hallo'!"
    r = api.put("/api/modules/hallo/settings", json={"values": {"gruss": "x" * 31}})
    assert r.status_code == 422
