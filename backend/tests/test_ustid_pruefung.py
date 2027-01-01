"""USt-IdNr. beim Bundeszentralamt für Steuern prüfen (seit 0.98); das BZSt ist ersetzt."""

import io
import json
import urllib.error

import pytest
from conftest import CSRF, login, make_app
from fastapi.testclient import TestClient

from auvo_erp.parties import vat_check

OWN = "DE123456789"
WIEN = {
    "kind": "company",
    "company_name": "Wiener Beispiel GmbH",
    "vat_id": "ATU12345678",
    "addresses": [
        {
            "kind": "billing",
            "street": "Ring 1",
            "postal_code": "1010",
            "city": "Wien",
            "country": "AT",
        }
    ],
}


@pytest.fixture
def api(db_url, admin_id):
    with TestClient(make_app(db_url), headers=CSRF) as client:
        login(client)
        company = client.get("/api/company").json() or {}
        client.put("/api/company", json=company | {"name": "Beispiel", "vat_id": OWN})
        yield client


@pytest.fixture
def bzst(monkeypatch):
    """Antworten des BZSt; `sent` hält fest, was übertragen würde."""

    class Fake:
        answer: dict | Exception = {}
        sent: list[dict] = []

    fake = Fake()
    fake.sent = []

    def request(payload):
        fake.sent.append(payload)
        if isinstance(fake.answer, Exception):
            raise fake.answer
        return fake.answer

    monkeypatch.setattr(vat_check, "_request", request)
    return fake


def create(api, **values) -> str:
    r = api.post("/api/parties", json=WIEN | values)
    assert r.status_code == 201, r.text
    return f"/api/parties/{r.json()['id']}"


def test_pruefung_mit_anschrift(api, bzst):
    url = create(api)
    assert api.get(url).json()["vat_check"] is None
    bzst.answer = {
        "id": "abc",
        "status": "evatr-0000",
        "ergFirmenname": "A",
        "ergStrasse": "B",
        "ergPlz": "A",
        "ergOrt": "D",
    }
    r = api.post(f"{url}/vat-checks")
    assert r.status_code == 201, r.text
    assert bzst.sent == [
        {
            "anfragendeUstid": OWN,
            "angefragteUstid": "ATU12345678",
            "firmenname": "Wiener Beispiel GmbH",
            "strasse": "Ring 1",
            "plz": "1010",
            "ort": "Wien",
        }
    ]
    found = api.get(url).json()["vat_check"]
    assert found["valid"] and found["message"] == "gültig"
    assert [found[f"{k}_result"] for k in ("name", "street", "postal_code", "city")] == list("ABAD")
    # zweite Prüfung: nicht mehr gültig, die neueste zählt
    bzst.answer = {
        "status": "evatr-2006",
        "gueltigAb": "2020-01-01",
        "gueltigBis": "2025-06-30",
    }
    assert api.post(f"{url}/vat-checks").status_code == 201
    found = api.get(url).json()["vat_check"]
    assert not found["valid"]
    assert found["message"] == "nicht mehr gültig (gültig ab 01.01.2020 bis 30.06.2025)"
    # andere USt-IdNr.: noch nicht geprüft, die alten Prüfungen bleiben
    assert api.patch(url, json={"vat_id": "ATU87654321"}).json()["vat_check"] is None
    assert len(api.get(f"{url}/vat-checks").json()) == 2


def test_ohne_anschrift_nur_die_nummer(api, bzst):
    bzst.answer = {"status": "evatr-2001"}
    r = api.post(f"{create(api, addresses=[])}/vat-checks")
    assert r.json()["message"] == "nicht vergeben" and not r.json()["valid"]
    assert bzst.sent == [{"anfragendeUstid": OWN, "angefragteUstid": "ATU12345678"}]


@pytest.mark.parametrize(
    ("status", "code", "text"),
    [("evatr-2005", 422, "eigene USt-IdNr."), ("evatr-1001", 503, "später noch einmal")],
)
def test_keine_auskunft_wird_nicht_gespeichert(api, bzst, status, code, text):
    url = create(api)
    bzst.answer = {"status": status}
    r = api.post(f"{url}/vat-checks")
    assert r.status_code == code and text in r.json()["detail"]
    assert api.get(f"{url}/vat-checks").json() == []


def test_vorher_abgelehnt(api, bzst):
    for vat_id, text in ((None, "fehlt"), (OWN, "anderer EU-Länder")):
        r = api.post(f"{create(api, vat_id=vat_id)}/vat-checks")
        assert r.status_code == 422 and text in r.json()["detail"]
    url = create(api)
    company = api.get("/api/company").json()
    api.put("/api/company", json=company | {"vat_id": None})
    r = api.post(f"{url}/vat-checks")
    assert r.status_code == 422 and "Eigene USt-IdNr. fehlt" in r.json()["detail"]
    assert bzst.sent == []


def test_anfrage(monkeypatch):
    """Fehler des BZSt kommen als JSON mit HTTP-Fehler, Störungen ohne."""

    def answer(result):
        def urlopen(req, timeout):
            assert req.full_url == vat_check.URL and json.loads(req.data) == {"a": "ä"}
            raise result

        monkeypatch.setattr(vat_check.urllib.request, "urlopen", urlopen)

    def http(body: bytes):
        return urllib.error.HTTPError(vat_check.URL, 404, "x", {}, io.BytesIO(body))

    answer(http(b'{"status": "evatr-2001"}'))
    assert vat_check._request({"a": "ä"}) == {"status": "evatr-2001"}
    for problem in (http(b"<html>"), http(b"[]"), TimeoutError(), urllib.error.URLError("weg")):
        answer(problem)
        with pytest.raises(vat_check.CheckUnavailable):
            vat_check._request({"a": "ä"})
