"""Globale Suche: Kundenstamm, Rechte, Module, Fehler einer Gruppe, Beträge und Telefonnummern."""

import logging
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from auvo_erp import core_api, search
from auvo_erp.testing import add_user, login


def find(client, q: str, **values) -> dict[str, dict]:
    r = client.post("/api/search", json={"q": q} | values)
    assert r.status_code == 200, r.text
    return {g["key"]: g for g in r.json()["groups"]}


def firma(api, name: str, **values) -> dict:
    r = api.post("/api/parties", json={"kind": "company", "company_name": name} | values)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def extra_search():
    """Gruppen für einen Test anmelden und danach wieder entfernen."""
    before = dict(search.SEARCHES)
    yield lambda *args, **kw: search.register_search(search.SearchDef(*args, **kw))
    search.SEARCHES.clear()
    search.SEARCHES.update(before)


@pytest.mark.parametrize(
    ("eingabe", "amount"),
    [
        ("142,50", "142.50"),
        ("142,5", "142.50"),
        ("142.50", "142.50"),
        ("1.234,56 €", "1234.56"),
        ("1.234", "1234"),
        ("-12,00", "12"),
        ("142", "142"),
        ("R202600001", None),
        ("1.23.4", None),
        ("12,345", None),
        ("", None),
    ],
)
def test_betrag_im_suchbegriff(eingabe, amount):
    assert core_api.search_amount(eingabe) == (Decimal(amount) if amount else None)


@pytest.mark.parametrize(
    "nummer", ["+49 611 1234", "0049 611 1234", "0611/1234", "+49 (0)611-1234"]
)
def test_telefonnummer_im_suchbegriff(nummer):
    assert search.search_phone(nummer) == "6111234"


def test_keine_telefonnummer():
    assert search.search_phone("Müller 4711") is None
    assert search.search_phone("012") is None


def test_kunden_und_lieferanten(api):
    kunde = firma(
        api,
        "Muster Werbung",
        phone="+49 (0)611 / 12 34-5",
        contacts=[{"first_name": "Eva", "last_name": "Beispiel", "mobile": "0170 5556667"}],
        addresses=[
            {"kind": "shipping", "street": "Weg 2", "postal_code": "20095", "city": "Hamburg"},
            {"kind": "billing", "street": "Weg 1", "postal_code": "50667", "city": "Köln"},
        ],
    )
    firma(api, "Muster Textil", is_customer=False, is_supplier=True)
    groups = find(api, "muster")
    assert list(groups) == ["core.customers", "core.suppliers"]
    hit = groups["core.customers"]["hits"][0]
    assert hit["title"] == "Muster Werbung" and hit["subtitle"] == "Köln"
    assert hit["path"] == f"/kunden/{kunde['id']}" and hit["exact"] is False
    assert [h["title"] for h in groups["core.suppliers"]["hits"]] == ["Muster Textil"]

    for q in ("0611 12345", "+49 611 12345", "0170/5556667", "eva beispiel", "köln"):
        assert [h["id"] for h in find(api, q)["core.customers"]["hits"]] == [kunde["id"]], q
        # die Liste hinter „Alle anzeigen“ findet dasselbe
        r = api.get("/api/parties", params={"q": q, "no_pure_suppliers": True})
        assert r.json()["total"] == 1, q
    assert find(api, kunde["number"])["core.customers"]["hits"][0]["exact"] is True


def test_grenzen_und_sonderzeichen(api):
    for i in range(7):
        firma(api, f"Reihe {i}")
    firma(api, "Rabatt 50% GmbH")
    group = find(api, "reihe")["core.customers"]
    assert group["total"] == 7 and len(group["hits"]) == 5
    assert group["list_path"] == "/kunden"
    assert len(find(api, "reihe", limit=2)["core.customers"]["hits"]) == 2
    assert [h["title"] for h in find(api, "0%")["core.customers"]["hits"]] == ["Rabatt 50% GmbH"]
    assert find(api, "__") == {} and find(api, "r") == {} and find(api, "  ") == {}
    assert find(api, "a\x00b") == {}
    assert api.post("/api/search", json={"q": "x" * 101}).status_code == 422

    # archivierte fehlen wie in der Liste
    party = firma(api, "Altkunde")
    assert api.patch(f"/api/parties/{party['id']}", json={"archived": True}).status_code == 200
    assert find(api, "altkunde") == {}


def test_nur_mit_anmeldung_und_recht(api, anon, db_url, tenant_id, extra_search):
    assert anon.post("/api/search", json={"q": "muster"}).status_code == 401
    firma(api, "Muster Werbung")

    async def hits(session, q, limit):
        return [core_api.SearchHit(id=uuid.uuid4(), title="Geheim", path="/x")], 1

    extra_search("demo.a", None, "Protokoll", "audit.view", hits)
    extra_search("demo.b", "nicht-aktiv", "Fremdes Modul", "parties.read", hits)
    assert set(find(api, "muster")) == {"core.customers", "demo.a"}

    # Benutzer ohne jede Rolle: keine Treffer
    add_user(db_url, tenant_id, "ohne@example.com")
    login(anon, "ohne@example.com")
    assert find(anon, "muster") == {}


def test_nummer_zuerst_und_fehler_einer_gruppe(api, extra_search, caplog):
    firma(api, "X-100 Handel")

    async def broken(session, q, limit):
        await session.execute(text("SELECT 1/0 WHERE :q <> ''"), {"q": q})

    async def exact(session, q, limit):
        return [core_api.SearchHit(id=uuid.uuid4(), title="Teil", path="/x", keys=("x-100",))], 1

    extra_search("demo.kaputt", None, "Kaputt", "parties.read", broken, order=1)
    extra_search("demo.genau", None, "Genau", "parties.read", exact, order=500)
    with caplog.at_level(logging.ERROR):
        r = api.post("/api/search", json={"q": "X-100"}).json()
    assert [g["key"] for g in r["groups"]] == ["demo.genau", "core.customers"]
    assert r["failed"] == ["Kaputt"]
    assert "Suche demo.kaputt fehlgeschlagen" in caplog.text and "X-100" not in caplog.text
