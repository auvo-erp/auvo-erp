"""Module je Mandant aktivieren und deaktivieren, installieren und entfernen (Kern 0.19)."""

import pytest
from beispielmodul import candidate
from conftest import (
    CSRF,
    activate_modules,
    add_tenant,
    add_user,
    assign_role,
    login,
    make_app,
)
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp.modules import install as install_mod
from auvo_erp.modules.registry import LoadedModule
from auvo_erp.modules.tenant import dependents, requirements, visible


def make_module(mid: str, depends: list[str] | None = None, core: str = ">=0.1"):
    class _Mod(AuvoModule):
        manifest = ModuleManifest(
            id=mid, name=mid.title(), version="1.0.0", core=core, depends=depends or []
        )

        def register(self, ctx: ModuleContext) -> None:
            router = APIRouter()

            @router.get("/ping")
            def ping() -> dict:
                return {"modul": mid}

            @router.get("/aktiv/{other}")
            async def aktiv(other: str, session: core_api.Session) -> dict:
                return {"aktiv": await core_api.module_active(session, other)}

            ctx.add_router(router)
            ctx.add_permission(f"{mid}.read", "Lesen")
            ctx.add_menu_item(mid.title(), f"/{mid}")
            ctx.add_number_range("beleg", f"{mid.title()}-Belege")

    return (mid, lambda: _Mod)


ARTIKEL = make_module("artikel")
ANGEBOTE = make_module("angebote", ["artikel"])
RECHNUNGEN = make_module("rechnungen", ["angebote"])


@pytest.fixture
def module_candidates():
    return [ARTIKEL, ANGEBOTE, RECHNUNGEN, make_module("alt", core=">=99")]


def modules(api) -> dict[str, dict]:
    return {m["id"]: m for m in api.get("/api/modules").json()}


def audit(api, action: str) -> list[dict]:
    return [e for e in api.get("/api/audit").json()["items"] if e["action"] == action]


def test_deaktivieren_mit_abhaengigen(api):
    assert api.get("/api/angebote/ping").status_code == 200
    m = modules(api)
    assert m["artikel"]["active"] and m["artikel"]["dependents"] == ["angebote", "rechnungen"]
    assert m["alt"]["status"] == "error" and not m["alt"]["active"]

    # ohne Bestätigung: nur die Liste der mitbetroffenen Module
    r = api.post("/api/modules/artikel/deactivate", json={})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "applied": False,
        "also": [
            {"id": "angebote", "name": "Angebote"},
            {"id": "rechnungen", "name": "Rechnungen"},
        ],
    }
    assert api.get("/api/artikel/ping").status_code == 200

    r = api.post("/api/modules/artikel/deactivate", json={"confirm": True})
    assert r.json()["applied"] is True
    for mid in ("artikel", "angebote", "rechnungen"):
        r = api.get(f"/api/{mid}/ping")
        assert r.status_code == 404 and r.json()["detail"] == (
            "Modul ist in diesem Mandanten nicht aktiv"
        )
    assert api.get("/api/menu").json() == []
    assert api.get("/api/auth/me").json()["modules"] == []
    perms = {p["key"] for p in api.get("/api/access/permissions").json()}
    assert "artikel.read" not in perms and "parties.read" in perms
    ranges = {r["key"] for r in api.get("/api/number-ranges").json()}
    assert "artikel.beleg" not in ranges and "party" in ranges
    [entry] = audit(api, "module.deactivated")
    assert entry["summary"] == "Modul „Artikel“ deaktiviert (mit Angebote, Rechnungen)"


def test_aktivieren_nimmt_abhaengigkeiten_mit(api, db_url, tenant_id):
    api.post("/api/modules/artikel/deactivate", json={"confirm": True})
    r = api.post("/api/modules/rechnungen/activate", json={})
    assert [a["id"] for a in r.json()["also"]] == ["artikel", "angebote"]
    assert r.json()["applied"] is False
    assert api.post("/api/modules/rechnungen/activate", json={"confirm": True}).json()["applied"]
    assert api.get("/api/rechnungen/ping").status_code == 200
    assert api.get("/api/auth/me").json()["modules"] == ["angebote", "artikel", "rechnungen"]
    # erneut: nichts zu tun, kein weiterer Eintrag
    assert api.post("/api/modules/rechnungen/activate", json={}).json()["applied"] is True
    assert len(audit(api, "module.activated")) == 1
    # Modul mit Fehler auf dem Server lässt sich nicht aktivieren
    r = api.post("/api/modules/alt/activate", json={"confirm": True})
    assert r.status_code == 409 and "Benötigt Kern >=99" in r.json()["detail"]
    assert api.post("/api/modules/gibtsnicht/activate", json={}).status_code == 409


def test_module_active_fuer_haken(api):
    """`core_api.module_active` (seit 0.27): Haken eines Moduls greifen nur, wo es aktiv ist."""
    assert api.get("/api/artikel/aktiv/rechnungen").json() == {"aktiv": True}
    api.post("/api/modules/rechnungen/deactivate", json={"confirm": True})
    assert api.get("/api/artikel/aktiv/rechnungen").json() == {"aktiv": False}
    assert api.get("/api/artikel/aktiv/gibtsnicht").json() == {"aktiv": False}


def test_nur_im_eigenen_mandanten(api, db_url, module_candidates):
    zweiter = add_tenant(db_url, "Zweiter", "zweiter")
    add_user(db_url, zweiter, "chef@example.com", name="Chef", admin=True)
    api.post("/api/modules/artikel/deactivate", json={"confirm": True})
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as other:
        login(other, "chef@example.com")
        # make_app aktiviert in Tests alle Module in allen Mandanten: im ersten wieder aus
        api.post("/api/modules/artikel/deactivate", json={"confirm": True})
        assert other.get("/api/artikel/ping").status_code == 200
        assert api.get("/api/artikel/ping").status_code == 404


def test_recht_und_zwei_faktor(api, db_url, tenant_id, module_candidates):
    buero = add_user(db_url, tenant_id, "buero@example.com")
    assign_role(db_url, tenant_id, buero, "office")
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as c:
        login(c, "buero@example.com")
        assert c.post("/api/modules/artikel/deactivate", json={}).status_code == 403
    from auvo_erp.auth.mfa import mfa_required

    assert mfa_required(frozenset({"system.modules.manage"}))


def test_hilfen():
    mods = [
        LoadedModule("a", "active", ModuleManifest(id="aa", name="A", version="1.0")),
        LoadedModule(
            "b", "active", ModuleManifest(id="bb", name="B", version="1.0", depends=["a"])
        ),
        LoadedModule(
            "c", "active", ModuleManifest(id="cc", name="C", version="1.0", depends=["b"])
        ),
    ]
    assert requirements(mods, "c") == ["a", "b"]
    assert dependents(mods, "a") == ["b", "c"]
    assert visible("party", []) and not visible("artikel.item", []) and visible("a.x", ["a"])


# ---------- Installieren und Entfernen ----------


def test_entfernen_nur_wenn_ungenutzt(monkeypatch):
    mods = [
        LoadedModule(
            "artikel", "active", ModuleManifest(id="artikel", name="Artikel", version="1")
        ),
        LoadedModule(
            "angebote",
            "active",
            ModuleManifest(id="angebote", name="Angebote", version="1", depends=["artikel"]),
        ),
    ]
    monkeypatch.setattr(install_mod, "distributions", lambda: {"angebote": "auvo-erp-angebote"})
    with pytest.raises(install_mod.InstallError, match="brauchen „artikel“"):
        install_mod.check_uninstall(mods, "artikel", [])
    with pytest.raises(install_mod.InstallError, match="noch aktiv in: standard"):
        install_mod.check_uninstall(mods, "angebote", ["standard"])
    assert install_mod.check_uninstall(mods, "angebote", []) == "auvo-erp-angebote"
    with pytest.raises(install_mod.InstallError, match="nicht installiert"):
        install_mod.check_uninstall(mods, "lager", [])


def test_installieren_entfernt_unpassendes_modul(monkeypatch):
    calls: list[list[str]] = []
    neu = LoadedModule(
        "lager",
        "error",
        ModuleManifest(id="lager", name="Lager", version="1"),
        reason="Benötigt Kern >=99",
    )
    states = iter([[], [neu]])
    monkeypatch.setattr(install_mod, "loaded_modules", lambda disabled=None: next(states))
    monkeypatch.setattr(install_mod, "run_pip", calls.append)
    monkeypatch.setattr(install_mod, "distributions", lambda: {"lager": "auvo-erp-lager"})
    with pytest.raises(install_mod.InstallError, match="wieder entfernt.*Kern >=99"):
        install_mod.install("../auvo-erp-lager")
    assert calls == [["install", "../auvo-erp-lager"], ["uninstall", "auvo-erp-lager"]]


# ---------- Migrationen ----------


@pytest.fixture
def schema(db_url):
    """Eigenes Schema, damit die Prüfung die übrige Testdatenbank nicht berührt."""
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


def test_migrate_bestand_aktiv_entfernen_und_zurueck(schema):
    from alembic import command

    from auvo_erp.migrations import alembic_config, upgrade

    # Stand vor 0.19 mit einem Mandanten und dem Beispielmodul
    command.upgrade(alembic_config([candidate()], connection=schema), "0018_import_dolibarr_id")
    command.upgrade(alembic_config([candidate()], connection=schema), "beispiel@head")
    schema.execute(
        text("INSERT INTO tenants (id, name, slug) VALUES (gen_random_uuid(), 'A', 'a')")
    )
    upgrade([candidate()], connection=schema)

    tid = schema.execute(text("SELECT id FROM tenants WHERE slug = 'a'")).scalar_one()
    schema.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
    rows = schema.execute(text("SELECT module_id, active FROM tenant_modules")).all()
    assert rows == [("beispiel", True)]  # was lief, bleibt aktiv
    inst = schema.execute(text("SELECT version, revisions FROM module_installs")).one()
    assert inst.revisions == ["b001_notizen"]

    # Paket entfernt: Migrationsstand beiseite, migrate läuft weiter
    upgrade([], connection=schema)
    heads = schema.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
    [core_head] = heads
    assert not core_head.startswith("b")  # nur noch der Kern
    assert schema.execute(text("SELECT removed_at IS NOT NULL FROM module_installs")).scalar()
    assert schema.execute(text("SELECT to_regclass('beispiel_notes')")).scalar()  # Daten bleiben

    # wieder installiert: dort weiter, ohne die Tabellen neu anzulegen
    upgrade([candidate()], connection=schema)
    heads = schema.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
    assert sorted(heads) == [core_head, "b001_notizen"]
    assert schema.execute(text("SELECT removed_at FROM module_installs")).scalar() is None


def test_neue_module_nicht_aktiv(db_url, tenant_id, module_candidates):
    """Ein neu installiertes Modul ist in keinem Mandanten aktiv (Tests aktivieren selbst)."""
    activate_modules(db_url, [], tenant_id)
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        assert conn.execute(text("SELECT count(*) FROM tenant_modules")).scalar_one() == 0
    engine.dispose()


def test_rechnungsformat_pdf_wird_standard(schema):
    """0028: Bisherige „pdf“ (alter Standardwert) werden „standard“, andere bleiben."""
    from alembic import command

    from auvo_erp.migrations import alembic_config

    command.upgrade(alembic_config([], connection=schema), "0027_modul_ersetzt")
    tid = schema.execute(
        text(
            "INSERT INTO tenants (id, name, slug) VALUES (gen_random_uuid(), 'A', 'a') RETURNING id"
        )
    ).scalar_one()
    schema.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
    for number, fmt in (("1", "pdf"), ("2", "zugferd"), ("3", "xrechnung")):
        schema.execute(
            text(
                "INSERT INTO parties (id, number, kind, display_name, company_name, invoice_format)"
                " VALUES (gen_random_uuid(), :n, 'company', 'Firma', 'Firma', :f)"
            ),
            {"n": number, "f": fmt},
        )
    command.upgrade(alembic_config([], connection=schema), "0028_rechnungsformat_standard")

    schema.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
    rows = schema.execute(text("SELECT number, invoice_format FROM parties ORDER BY number"))
    assert rows.all() == [("1", "standard"), ("2", "zugferd"), ("3", "xrechnung")]
