"""Modulplattform: Migrationen je Modul, Nummernkreise mit Format, Kern-Schnittstelle."""

import pytest
from beispielmodul import candidate
from conftest import activate_modules, make_app
from sqlalchemy import create_engine, text

from auvo_erp.migrations import module_migration_dirs, upgrade
from auvo_erp.modules import AuvoModule, ModuleManifest

# ---------- Migrationen je Modul ----------


def test_migrationsordner_der_module():
    class OhneTabellen(AuvoModule):
        manifest = ModuleManifest(id="ohne", name="Ohne", version="0.1.0")

    def kaputt():
        raise ImportError("kaputt")

    dirs = module_migration_dirs([candidate(), ("ohne", lambda: OhneTabellen), ("x", kaputt)])
    assert list(dirs) == ["beispiel"]


@pytest.fixture
def schema(db_url):
    """Eigenes Schema, damit die Modultabelle die übrige Testdatenbank nicht berührt."""
    engine = create_engine(db_url)
    with engine.connect() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS modtest CASCADE"))
        conn.execute(text("CREATE SCHEMA modtest"))
        conn.execute(text("SET search_path TO modtest"))
        conn.commit()
        try:
            yield conn
        finally:
            conn.rollback()
            conn.execute(text("SET search_path TO public"))
            conn.execute(text("DROP SCHEMA modtest CASCADE"))
            conn.commit()
    engine.dispose()


def test_modul_migriert_eigenen_zweig(schema):
    upgrade([candidate()], connection=schema)
    schema.commit()

    heads = schema.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
    assert "b001_notizen" in heads and len(heads) == 2  # Kern und Modul
    rls = schema.execute(
        text(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE oid = 'modtest.beispiel_notes'::regclass"
        )
    ).scalar_one()
    assert rls
    # erneut ausführen ändert nichts
    upgrade([candidate()], connection=schema)
    assert len(schema.execute(text("SELECT version_num FROM alembic_version")).all()) == 2


# ---------- Nummernkreise mit Format ----------


@pytest.mark.parametrize(
    ("fmt", "value", "expected"),
    [
        ("R{jahr}{nr:05}", 195, "R202600195"),
        ("AT{jahr}{nr:05}", 7, "AT202600007"),
        ("{nr}", 10001, "10001"),
        ("RE-{jahr}-{monat}-{nr:04}", 42, "RE-2026-12-0042"),
        ("R{jahr}{nr:05}", 123456, "R2026123456"),  # mehr Stellen als vorgesehen: kein Abschneiden
    ],
)
def test_format(fmt, value, expected):
    from datetime import datetime

    from auvo_erp.tenants.numbers import TZ, format_number, validate_format

    assert format_number(validate_format(fmt), value, datetime(2026, 12, 4, tzinfo=TZ)) == expected


@pytest.mark.parametrize(
    "fmt",
    ["R{jahr}", "{nr}{nr}", "{kunde}{nr}", "{nr:5}", "{nr:x}", "{jahr:04}{nr}", "{nr!r}", "{", ""],
)
def test_format_ungueltig(fmt):
    from auvo_erp.tenants.numbers import validate_format

    with pytest.raises(ValueError):
        validate_format(fmt)


def test_jahreswechsel_zaehler_laeuft_weiter():
    from datetime import datetime

    from auvo_erp.tenants.numbers import TZ, format_number

    silvester = datetime(2026, 12, 31, 23, 59, tzinfo=TZ)
    neujahr = datetime(2027, 1, 1, 0, 1, tzinfo=TZ)
    assert format_number("R{jahr}{nr:05}", 195, silvester) == "R202600195"
    assert format_number("R{jahr}{nr:05}", 196, neujahr) == "R202700196"


def test_nummernkreis_eines_moduls(api, db_url, tenant_id):
    import asyncio

    from auvo_erp.db import make_engine, make_sessionmaker
    from auvo_erp.tenants import set_tenant_now
    from auvo_erp.tenants.numbers import NumberRangeDef, issue, register

    register(NumberRangeDef("beispiel.beleg", "Beispielbelege", "B{nr:03}", 5))

    async def go() -> list[str]:
        engine = make_engine(db_url)
        try:
            async with make_sessionmaker(engine)() as session:
                await set_tenant_now(session, tenant_id)
                numbers = [await issue(session, "beispiel.beleg") for _ in range(2)]
                await session.commit()
                await set_tenant_now(session, tenant_id)
                await issue(session, "beispiel.beleg")
                await session.rollback()  # Rollback gibt die Nummer zurück
                await set_tenant_now(session, tenant_id)
                numbers.append(await issue(session, "beispiel.beleg"))
                await session.commit()
                return numbers
        finally:
            await engine.dispose()

    assert asyncio.run(go()) == ["B005", "B006", "B007"]

    # Kreise eines Moduls zeigt die Liste nur, wenn das Modul im Mandanten aktiv ist
    assert "beispiel.beleg" not in {r["key"] for r in api.get("/api/number-ranges").json()}
    activate_modules(db_url, ["beispiel"], tenant_id)
    ranges = {r["key"]: r for r in api.get("/api/number-ranges").json()}
    assert ranges["beispiel.beleg"] == {
        "key": "beispiel.beleg",
        "label": "Beispielbelege",
        "format": "B{nr:03}",
        "next_value": 8,
        "preview": "B008",
        "used": True,
    }
    assert ranges["party"]["used"] is False and ranges["party"]["preview"] == "10001"


def test_nummernkreis_einstellen(api):
    # Startwert für die Übernahme aus Dolibarr, solange nichts vergeben ist
    r = api.patch("/api/number-ranges/party", json={"next_value": 45, "format": "K{nr:06}"})
    assert r.status_code == 200, r.text
    assert r.json()["preview"] == "K000045"
    assert (
        api.post("/api/parties", json={"kind": "company", "company_name": "A"}).json()["number"]
        == "K000045"
    )

    r = api.patch("/api/number-ranges/party", json={"next_value": 100})
    assert r.status_code == 409 and "lückenlos" in r.json()["detail"]
    # Format darf sich ändern, der Zähler läuft weiter
    r = api.patch("/api/number-ranges/party", json={"format": "{nr}"})
    assert r.json()["preview"] == "46"

    r = api.patch("/api/number-ranges/party", json={"format": "K{kunde}"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "format"]
    assert api.patch("/api/number-ranges/gibtsnicht", json={}).status_code == 404

    log = api.get("/api/audit", params={"entity_type": "number_range"}).json()["items"]
    assert [e["action"] for e in log] == ["number_range.updated", "number_range.updated"]


def test_nummernkreise_nur_mit_recht(api, db_url, tenant_id):
    from conftest import CSRF, add_user, assign_role, login, make_app
    from fastapi.testclient import TestClient

    uid = add_user(db_url, tenant_id, "buero@example.com", password="Ein-sicheres-Passwort-42")
    assign_role(db_url, tenant_id, uid, "office")
    with TestClient(make_app(db_url), headers=CSRF) as c:
        login(c, "buero@example.com", "Ein-sicheres-Passwort-42")
        assert c.get("/api/number-ranges").status_code == 403
        assert c.patch("/api/number-ranges/party", json={"next_value": 5}).status_code == 403


# ---------- Kern-Schnittstelle für Module ----------


def _core_api_app(db_url):
    """App mit einem Modul, das nur über auvo_erp.core_api arbeitet."""
    import uuid as _uuid

    from fastapi import APIRouter, Request

    from auvo_erp import core_api
    from auvo_erp.modules import ModuleContext

    router = APIRouter()

    @router.post("/beleg/{party_id}", dependencies=[core_api.require("beispiel.write")])
    async def beleg(
        party_id: _uuid.UUID, request: Request, session: core_api.Session, auth: core_api.Auth
    ):
        party = await core_api.get_party(session, party_id)
        if party is None:
            return {"party": None}
        number = await core_api.issue_number(session, "beispiel.beleg2")
        settings = request.app.state.settings
        f = await core_api.save_file(
            session,
            settings,
            filename=f"{number}.pdf",
            data=b"%PDF-1.7 test",
            created_by=auth.user_id,
        )
        info, data = await core_api.read_file(session, settings, f.id)
        try:
            await core_api.enqueue_mail(
                session,
                purpose="invoice",
                to=[party.email],
                subject=number,
                body="Hallo",
                attachments=[f.id],
                party_id=party.id,
            )
            mail = True
        except core_api.MailNotConfigured:
            mail = False
        core_api.record_event(
            session,
            action="beispiel.erstellt",
            summary=f"Beleg {number}",
            entity_type="party",
            entity_id=party.id,
        )
        await session.commit()
        found = await core_api.search_parties(session, party.number[:3], role="customer")
        return {
            "number": number,
            "party": party.display_name,
            "city": party.address().city if party.address() else None,
            "contact": party.primary_contact.last_name if party.primary_contact else None,
            "file": [info.filename, info.size, data.decode()],
            "mail": mail,
            "found": [p.display_name for p in found],
            "invoice": [
                party.payment_terms_days,
                party.invoice_format,
                party.leitweg_id,
                str(party.skonto_percent),
                party.skonto_days,
            ],
        }

    class Modul(AuvoModule):
        manifest = ModuleManifest(id="beispiel", name="Beispiel", version="0.1.0")

        def register(self, ctx: ModuleContext) -> None:
            ctx.add_permission("beispiel.write", "Belege schreiben")
            ctx.add_number_range("beleg2", "Belege", "B{jahr}-{nr:04}")
            ctx.add_router(router)

    return make_app(db_url, [("beispiel", lambda: Modul)])


def test_core_api_fuer_module(db_url, admin_id):
    from datetime import datetime

    from conftest import CSRF, login
    from fastapi.testclient import TestClient

    with TestClient(_core_api_app(db_url), headers=CSRF) as c:
        login(c)
        party = c.post(
            "/api/parties",
            json={
                "kind": "company",
                "company_name": "Muster GmbH",
                "email": "info@example.com",
                "addresses": [
                    {"kind": "billing", "street": "Weg 1", "postal_code": "12345", "city": "Berlin"}
                ],
                "contacts": [{"last_name": "Meier", "is_primary": True}],
                "payment_terms_days": 30,
                "invoice_format": "xrechnung",
                "leitweg_id": "991-12345-67",
                "skonto_percent": "2",
                "skonto_days": 10,
            },
        ).json()
        r = c.post(f"/api/beispiel/beleg/{party['id']}")
        assert r.status_code == 200, r.text
        year = datetime.now().year
        assert r.json() == {
            "number": f"B{year}-0001",
            "party": "Muster GmbH",
            "city": "Berlin",
            "contact": "Meier",
            "file": [f"B{year}-0001.pdf", 13, "%PDF-1.7 test"],
            "mail": False,  # kein Mailkonto eingerichtet
            "found": ["Muster GmbH"],
            "invoice": [30, "xrechnung", "991-12345-67", "2.00", 10],
        }
        assert c.post("/api/beispiel/beleg/00000000-0000-0000-0000-000000000000").json() == {
            "party": None
        }

        log = c.get("/api/audit", params={"entity_type": "party", "entity_id": party["id"]}).json()[
            "items"
        ]
        assert "beispiel.erstellt" in [e["action"] for e in log]
        ranges = {x["key"]: x for x in c.get("/api/number-ranges").json()}
        assert ranges["beispiel.beleg2"]["label"] == "Belege"


def test_core_api_mail_mit_anhang(db_url, admin_id):
    from conftest import CSRF, login
    from fastapi.testclient import TestClient
    from test_mail import account_payload

    with TestClient(_core_api_app(db_url), headers=CSRF) as c:
        login(c)
        assert (
            c.post("/api/mail/accounts", json=account_payload(2525, purpose="general")).status_code
            == 201
        )
        party = c.post(
            "/api/parties",
            json={"kind": "company", "company_name": "Muster GmbH", "email": "info@example.com"},
        ).json()
        assert c.post(f"/api/beispiel/beleg/{party['id']}").json()["mail"] is True
        mails = c.get(f"/api/parties/{party['id']}/mails").json()
        assert [(m["to_addrs"], m["attachments"]) for m in mails] == [(["info@example.com"], 1)]
        detail = c.get(f"/api/parties/{party['id']}/mails/{mails[0]['id']}").json()
        assert [f["filename"] for f in detail["files"]] == [f"{mails[0]['subject']}.pdf"]


# ---------- Frontend-Teile der Module ----------


def test_frontend_der_module_einspielen(tmp_path):
    from auvo_erp.modules.frontend import sync_frontends

    source = tmp_path / "quelle"
    (source / "__pycache__").mkdir(parents=True)
    (source / "index.tsx").write_text("export const routes = [];")
    (source / "Seite.tsx").write_text("export function Seite() { return null; }")

    class MitFrontend(AuvoModule):
        manifest = ModuleManifest(id="mitfe", name="Mit", version="0.1.0")
        frontend = source

    class OhneIndex(AuvoModule):
        manifest = ModuleManifest(id="ohneindex", name="Ohne", version="0.1.0")
        frontend = tmp_path / "leer"

    target = tmp_path / "modules"
    (target / "alt").mkdir(parents=True)  # Modul, das nicht mehr installiert ist
    (target / "README.md").write_text("bleibt")

    found = sync_frontends(target, [("mitfe", lambda: MitFrontend), ("x", lambda: OhneIndex)])
    assert list(found) == ["mitfe"]
    assert sorted(p.name for p in target.iterdir()) == ["README.md", "mitfe"]
    assert sorted(p.name for p in (target / "mitfe").iterdir()) == ["Seite.tsx", "index.tsx"]

    # erneut: ersetzt den Ordner (gelöschte Dateien verschwinden)
    (source / "Seite.tsx").unlink()
    sync_frontends(target, [("mitfe", lambda: MitFrontend)])
    assert [p.name for p in (target / "mitfe").iterdir()] == ["index.tsx"]

    with pytest.raises(FileNotFoundError):
        sync_frontends(tmp_path / "gibtsnicht", [])


# ---------- Eigene Felder und Bilder für Module ----------


def test_eigene_felder_und_bilder_fuer_module(db_url, admin_id):
    import uuid as _uuid

    from conftest import CSRF, login
    from fastapi import APIRouter, Request
    from fastapi.testclient import TestClient
    from pydantic import BaseModel

    from auvo_erp import core_api
    from auvo_erp.modules import ModuleContext

    router = APIRouter()
    PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20

    class Thing(BaseModel):
        custom: dict | None = None
        current: dict | None = None

    @router.post("/ding")
    async def ding(data: Thing, session: core_api.Session):
        custom = await core_api.check_custom_fields(
            session, "beispiel.ding", data.custom, data.current, creating=data.current is None
        )
        return {
            "custom": custom,
            "search": await core_api.searchable_custom_fields(session, "beispiel.ding"),
        }

    @router.post("/bild")
    async def bild(request: Request, session: core_api.Session):
        assert core_api.image_type(PNG) == "image/png" and core_api.image_type(b"GIF89a") is None
        f = await core_api.save_file(
            session, request.app.state.settings, filename="a.png", data=PNG, purpose="image"
        )
        await session.commit()
        await core_api.delete_file(session, f.id)
        await core_api.delete_file(session, _uuid.uuid4())  # unbekannt: still
        await session.commit()
        try:
            await core_api.read_file(session, request.app.state.settings, f.id)
        except LookupError:
            return {"deleted": True}
        return {"deleted": False}

    class Modul(AuvoModule):
        manifest = ModuleManifest(id="beispiel", name="Beispiel", version="0.1.0")

        def register(self, ctx: ModuleContext) -> None:
            ctx.add_field_entity("ding", "Dinge")
            ctx.add_router(router)

    app = make_app(db_url, [("beispiel", lambda: Modul)])
    with TestClient(app, headers=CSRF) as c:
        login(c)
        entities = {e["key"]: e["label"] for e in c.get("/api/fields/entities").json()}
        assert entities["beispiel.ding"] == "Dinge"
        r = c.post(
            "/api/fields",
            json={
                "entity": "beispiel.ding",
                "key": "farbe",
                "label": "Farbe",
                "field_type": "text",
                "required": True,
                "searchable": True,
            },
        )
        assert r.status_code == 201, r.text

        r = c.post("/api/beispiel/ding", json={"custom": {}})
        assert r.status_code == 422
        assert r.json()["detail"][0]["loc"] == ["body", "custom", "farbe"]
        r = c.post("/api/beispiel/ding", json={"custom": {"farbe": " rot "}})
        assert r.json() == {"custom": {"farbe": "rot"}, "search": ["farbe"]}
        r = c.post("/api/beispiel/ding", json={"custom": {"x": 1}, "current": {"farbe": "rot"}})
        assert r.json()["detail"][0]["msg"] == "Unbekanntes Feld"

        assert c.post("/api/beispiel/bild").json() == {"deleted": True}


def test_modulrecht_mit_zwei_faktor_pflicht(db_url, admin_id):
    from conftest import CSRF, login, settings_for
    from fastapi.testclient import TestClient

    from auvo_erp.auth.mfa import mfa_required
    from auvo_erp.main import create_app
    from auvo_erp.modules import ModuleContext

    class Modul(AuvoModule):
        manifest = ModuleManifest(id="beispiel", name="Beispiel", version="0.1.0")

        def register(self, ctx: ModuleContext) -> None:
            ctx.add_permission("beispiel.read", "Lesen")
            ctx.add_permission("beispiel.cancel", "Stornieren", mfa=True)

    app = make_app(db_url, [("beispiel", lambda: Modul)])
    assert mfa_required(frozenset({"beispiel.cancel"}))
    assert mfa_required(frozenset({"beispiel.*"}))
    assert not mfa_required(frozenset({"beispiel.read"}))
    with TestClient(app, headers=CSRF) as c:
        login(c)
        perms = {p["key"]: p for p in c.get("/api/access/permissions").json()}
        assert "Zwei-Faktor-Pflicht" in perms["beispiel.cancel"]["description"]
    # neue App ohne das Modul: Pflicht entfällt
    create_app(settings=settings_for(db_url), candidates=[])
    assert not mfa_required(frozenset({"beispiel.cancel"}))
