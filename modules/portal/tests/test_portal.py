"""Kundenportal: Links, Zugang nur zu einem Vorgang, Trennung vom ERP."""

import asyncio
import uuid

import pytest
from auvo_erp.db import make_engine, make_sessionmaker
from auvo_erp.tenants.service import set_tenant_now
from auvo_erp.testing import activate_modules, add_tenant
from conftest import ANSWERS, GONE, HTML, PDF, URL
from sqlalchemy import create_engine, text

from auvo_erp_portal import links
from auvo_erp_portal.api import FAILURES

OPEN = "/api/portal/open"


def sql(db_url: str, tenant_id: str, query: str, **params):
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        result = conn.execute(text(query), params)
        rows = result.all() if result.returns_rows else []
    engine.dispose()
    return rows


def link(api) -> tuple[str, str]:
    """(Token, Vorgang) eines neuen Links an einen neuen Kunden."""
    r = api.post("/api/parties", json={"kind": "company", "company_name": "Brandt GmbH"})
    assert r.status_code == 201, r.text
    r = api.post(f"/api/vorgang/link/{r.json()['id']}")
    assert r.status_code == 200, r.text
    base, _, token = r.json()["url"].partition("/#")
    assert base == URL
    return token, r.json()["target"]


def opened(portal, token: str) -> dict:
    r = portal.post(OPEN, json={"token": token})
    assert r.status_code == 200, r.text
    return r.json()


def test_ansehen_und_antworten(api, portal, db_url, tenant_id):
    token, target = link(api)
    # in der Datenbank steht nur die Prüfsumme
    row = sql(db_url, tenant_id, "SELECT token_hash, first_opened_at FROM portal_links")[0]
    assert token not in row.token_hash and row.first_opened_at is None

    view = opened(portal, token)
    assert (view["title"], view["reference"]) == ("Prüfung", "Vorgang 1")
    assert [a["key"] for a in view["actions"]] == ["ja", "nein"]
    base = view["base"]
    r = portal.get(f"{base}/files/{PDF.id}")
    assert r.content == b"%PDF-1.7"
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    assert r.headers["cache-control"] == "private, no-store"
    # nie etwas ausliefern, das im Browser Skripte ausführen könnte
    assert portal.get(f"{base}/files/{HTML.id}").status_code == 404
    assert portal.get(f"{base}/files/{uuid.uuid4()}").status_code == 404

    def answer(**data):
        return portal.post(f"{base}/answer", json=data)

    assert answer(action="ja", name=" ").status_code == 422
    assert answer(action="nein", name="Kim Brandt").status_code == 422  # Kommentar fehlt
    assert answer(action="loeschen", name="Kim Brandt").status_code == 409
    r = answer(action="ja", name="Zu spät")
    assert (r.status_code, r.json()["detail"]) == (409, "Leider schon beantwortet")
    r = answer(action="ja", name=" Kim Brandt ", comment=" ")
    assert r.status_code == 200, r.text
    assert (r.json()["result"]["name"], r.json()["result"]["comment"]) == ("Kim Brandt", None)
    assert r.json()["actions"] == []
    assert answer(action="nein", name="Kim Brandt", comment="doch nicht").status_code == 409
    assert ANSWERS[uuid.UUID(target)].good
    row = sql(db_url, tenant_id, "SELECT first_opened_at FROM portal_links")[0]
    assert row.first_opened_at is not None


def test_cookie_gilt_nur_fuer_einen_vorgang(api, portal):
    first, second = (opened(portal, link(api)[0]) for _ in range(2))
    for view in (first, second):  # beide bleiben nebeneinander offen
        r = portal.get(f"{view['base']}/files/{PDF.id}")
        assert r.status_code == 200
    names = {c.name: c for c in portal.cookies.jar}
    assert len(names) == 2
    cookie = names[f"auvo_portal_{uuid.UUID(first['base'].split('/')[-1]).hex}"]
    assert cookie.path == first["base"]
    assert cookie.has_nonstandard_attr("HttpOnly")
    portal.cookies.clear()
    r = portal.get(f"{first['base']}/files/{PDF.id}")
    assert r.status_code == 404
    # Cookie eines anderen Vorgangs untergeschoben: Die Adresse bestimmt nur den Namen des Cookies
    r = portal.post(f"{first['base']}/answer", json={"action": "ja", "name": "Kim"})
    assert r.status_code == 404


@pytest.mark.parametrize("why", ["revoked", "expired", "gone", "off", "module", "locked"])
def test_link_gilt_nicht_mehr(api, portal, db_url, tenant_id, why):
    token, target = link(api)
    view = opened(portal, token)
    if why == "revoked":
        assert api.post(f"/api/vorgang/revoke/{target}").status_code == 200
    elif why == "expired":
        sql(db_url, tenant_id, "UPDATE portal_links SET expires_at = now()")
    elif why == "gone":
        GONE.add(uuid.UUID(target))
    elif why == "locked":
        sql(db_url, tenant_id, "UPDATE parties SET locked_at = now()")
    else:
        module = "portal" if why == "off" else "vorgang"
        sql(
            db_url,
            tenant_id,
            "UPDATE tenant_modules SET active = false WHERE module_id = :m",
            m=module,
        )
    r = portal.post(OPEN, json={"token": token})
    assert (r.status_code, "ungültig oder abgelaufen" in r.json()["detail"]) == (404, True)
    base = view["base"]
    assert portal.post(f"{base}/answer", json={"action": "ja", "name": "Kim"}).status_code == 404
    assert not ANSWERS


def test_falsche_token(api, portal, db_url, tenant_id):
    token, _ = link(api)
    other = add_tenant(db_url, "Anderer Betrieb", "anderer")
    activate_modules(db_url, ["portal", "vorgang"], other)
    # echtes Geheimnis, aber falscher Mandant: findet nichts
    raw = links.urlsafe_b64decode(token)
    foreign = links.urlsafe_b64encode(uuid.UUID(other).bytes + raw[16:]).decode()
    unknown = links.new_token(uuid.uuid4())
    for wrong in (
        "",
        "x",
        "ä" * 64,
        token[:-4],
        foreign,
        unknown,
        links.new_token(uuid.UUID(tenant_id)),
    ):
        assert portal.post(OPEN, json={"token": wrong}).status_code == 404, wrong
    opened(portal, token)
    for _ in range(FAILURES.limit):
        FAILURES.hit("testclient")
    assert portal.post(OPEN, json={"token": token}).status_code == 429


def test_getrennt_vom_erp(api, portal):
    """Im Portal gibt es keine Route des ERP, im ERP keine des Portals."""
    assert set(portal.app.openapi()["paths"]) == {
        "/api/health",
        "/api/portal/open",
        "/api/portal/links/{link_id}/files/{file_id}",
        "/api/portal/links/{link_id}/answer",
        "/api/portal/info",
        "/api/portal/withdraw",
        "/api/portal/account",
        "/api/portal/account/code",
        "/api/portal/account/login",
        "/api/portal/account/logout",
        "/api/portal/account/{kind}/{target_id}",
        "/api/portal/account/{kind}/{target_id}/files/{file_id}",
        "/api/portal/account/{kind}/{target_id}/answer",
    }
    for path in ("/api/auth/me", "/api/parties", "/openapi.json", "/docs"):
        assert portal.get(path).status_code == 404
    assert portal.post("/api/auth/login", json={}).status_code == 404
    assert api.post(OPEN, json={"token": "x"}).status_code in (404, 405)
    assert portal.get("/api/health").json()["status"] == "ok"
    # fremde Seiten können keine Antwort auslösen
    r = portal.post(OPEN, json={"token": "x"}, headers={"X-Requested-With": ""})
    assert r.status_code == 403
    assert portal.post(OPEN, json={"token": "x" * 70_000}).status_code == 413


def test_datenschutz_und_aufraeumen(api, db_url, tenant_id):
    link(api)
    party = str(sql(db_url, tenant_id, "SELECT party_id FROM portal_links")[0].party_id)
    base = f"/api/privacy/parties/{party}"
    r = api.get(f"{base}/access")
    found = [
        i
        for s in r.json()["sections"]
        if s["label"] == "Links ins Kundenportal"
        for i in s["items"]
    ]
    assert found[0]["fields"]["Gesendet an"] == "kunde@example.com"

    async def purge() -> int:
        engine = make_engine(db_url)
        async with make_sessionmaker(engine)() as session:
            await set_tenant_now(session, uuid.UUID(tenant_id))
            count = await links.purge(session, None)
            await session.commit()
        await engine.dispose()
        return count

    assert asyncio.run(purge()) == 0
    sql(db_url, tenant_id, "UPDATE portal_links SET expires_at = now() - interval '91 days'")
    assert asyncio.run(purge()) == 1


def test_ohne_adresse_kein_versand(db_url, api):
    api.app.state.settings.portal_url = None
    r = api.post("/api/parties", json={"kind": "company", "company_name": "Brandt GmbH"})
    with pytest.raises(ValueError, match="nicht eingerichtet"):
        api.post(f"/api/vorgang/link/{r.json()['id']}")
