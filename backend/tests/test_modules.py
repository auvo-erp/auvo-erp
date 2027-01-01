"""Tests für Laden, Abhängigkeiten und Aktivierung von Modulen."""

import uuid
from types import SimpleNamespace

from fastapi import APIRouter
from fastapi.testclient import TestClient

from auvo_erp.auth.deps import AuthContext, current_auth
from auvo_erp.config import Settings
from auvo_erp.deps import get_session
from auvo_erp.main import create_app
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest

# Die Tests brauchen keine laufende Datenbank: der Health-Check meldet sie nur als nicht erreichbar.
SETTINGS = Settings(database_url="postgresql+psycopg://test:test@127.0.0.1:1/test")


def make_module(
    mid: str, depends: list[str] | None = None, core: str = ">=0.1", fail: bool = False
):
    class _Mod(AuvoModule):
        manifest = ModuleManifest(
            id=mid, name=mid.title(), version="1.0.0", core=core, depends=depends or []
        )

        def register(self, ctx: ModuleContext) -> None:
            if fail:
                raise RuntimeError("absichtlicher Fehler")
            router = APIRouter()

            @router.get("/ping")
            def ping() -> dict:
                return {"modul": mid}

            ctx.add_router(router)
            ctx.add_permission(f"{mid}.lesen", "Lesen")
            ctx.add_menu_item(mid.title(), f"/{mid}", permission=f"{mid}.lesen")

    return (mid, lambda: _Mod)


def fake_auth(permissions: frozenset[str] = frozenset({"*"})) -> AuthContext:
    """Angemeldeter Test-Benutzer ohne Datenbank."""
    return AuthContext(
        user_id=uuid.uuid4(),
        email="test@example.com",
        display_name="Test",
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        mfa_state="ok",
        permissions=permissions,
    )


def without_db(app, active: set[str] | None = None) -> None:
    """Sitzung ohne Datenbank: im Mandanten aktiv sind `active` (Standard: alle geladenen)."""
    ids = active if active is not None else {m.key for m in app.state.modules}

    async def session():
        yield SimpleNamespace(info={"auvo_active_modules": frozenset(ids)})

    app.dependency_overrides[get_session] = session


def client(*candidates, settings: Settings = SETTINGS, logged_in: bool = True) -> TestClient:
    app = create_app(settings=settings, candidates=list(candidates))
    if logged_in:
        app.dependency_overrides[current_auth] = fake_auth
        without_db(app)
    return TestClient(app)


def status(c: TestClient) -> dict[str, dict]:
    return {m["id"]: m for m in c.get("/api/modules").json()}


def test_aktives_modul_registriert_route_und_menue():
    with client(make_module("rechnungen")) as c:
        assert c.get("/api/rechnungen/ping").json() == {"modul": "rechnungen"}
        assert status(c)["rechnungen"]["status"] == "active"
        assert [m["path"] for m in c.get("/api/menu").json()] == ["/rechnungen"]


def test_modulrouten_nur_mit_anmeldung():
    with client(make_module("rechnungen"), logged_in=False) as c:
        assert c.get("/api/rechnungen/ping").status_code == 401
        assert c.get("/api/modules").status_code == 401
        assert c.get("/api/menu").status_code == 401


def test_abhaengigkeit_wird_vorher_aktiviert():
    with client(make_module("erechnung", depends=["rechnungen"]), make_module("rechnungen")) as c:
        ids = [m["id"] for m in c.get("/api/modules").json()]
        assert ids.index("rechnungen") < ids.index("erechnung")
        assert c.get("/api/erechnung/ping").status_code == 200


def test_fehlende_abhaengigkeit_deaktiviert_modul():
    with client(make_module("erechnung", depends=["rechnungen"])) as c:
        s = status(c)["erechnung"]
        assert s["status"] == "disabled"
        assert "rechnungen" in s["reason"]
        assert c.get("/api/erechnung/ping").status_code == 404


def test_abgeschaltetes_modul_reisst_abhaengige_mit():
    settings = Settings(database_url=SETTINGS.database_url, disabled_modules="rechnungen")
    with client(
        make_module("rechnungen"),
        make_module("erechnung", depends=["rechnungen"]),
        settings=settings,
    ) as c:
        s = status(c)
        assert s["rechnungen"]["status"] == "disabled"
        assert s["erechnung"]["status"] == "disabled"


def test_inkompatible_kernversion():
    with client(make_module("alt", core="<0.1")) as c:
        s = status(c)["alt"]
        assert s["status"] == "error"
        assert "Kern" in s["reason"]


def test_fehler_beim_aktivieren_betrifft_nur_ein_modul():
    with client(make_module("kaputt", fail=True), make_module("lager")) as c:
        s = status(c)
        assert s["kaputt"]["status"] == "error"
        assert s["lager"]["status"] == "active"
        assert c.get("/api/health").status_code == 200


def test_ladefehler_wird_gemeldet():
    def broken():
        raise ImportError("Paket fehlt")

    with client(("defekt", broken), make_module("lager")) as c:
        s = status(c)
        assert s["defekt"]["status"] == "error"
        assert s["lager"]["status"] == "active"


def test_zyklische_abhaengigkeit():
    with client(
        make_module("modul_a", depends=["modul_b"]),
        make_module("modul_b", depends=["modul_a"]),
        make_module("modul_c"),
    ) as c:
        s = status(c)
        assert s["modul_a"]["status"] == "error" and s["modul_b"]["status"] == "error"
        assert "Zyklische" in s["modul_a"]["reason"]
        assert s["modul_c"]["status"] == "active"


def test_health_ohne_datenbank():
    with client() as c:
        body = c.get("/api/health").json()
        assert body["database"] == "nicht erreichbar"
        assert body["status"] == "eingeschränkt"


def test_menue_nur_mit_recht():
    app = create_app(
        settings=SETTINGS, candidates=[make_module("rechnungen"), make_module("lager")]
    )
    app.dependency_overrides[current_auth] = lambda: fake_auth(frozenset({"rechnungen.*"}))
    without_db(app)
    with TestClient(app) as c:
        assert [m["path"] for m in c.get("/api/menu").json()] == ["/rechnungen"]


def test_modulrechte_im_katalog():
    with client(make_module("rechnungen")) as c:
        perms = {p["key"]: p for p in c.get("/api/access/permissions").json()}
        assert perms["rechnungen.lesen"]["group"] == "Rechnungen"
        assert perms["rechnungen.lesen"]["module"] == "rechnungen"
        assert "parties.read" in perms


def test_kern_ids_vorbehalten():
    with client(make_module("parties")) as c:
        mod = status(c)["parties"]
        assert mod["status"] == "error" and "vorbehalten" in mod["reason"]


def test_gleiche_modellklassen_werden_gemeldet():
    from auvo_erp.modules.registry import duplicate_model_classes

    def cls(name: str, owner: str | None) -> type:
        return type(name, (), {"owner": owner})

    classes = [
        cls("Party", "Kern"),
        cls("Invoice", "rechnungen"),
        cls("InvoiceLine", "rechnungen"),
        cls("Invoice", "einkauf"),
        cls("InvoiceLine", "einkauf"),
        cls("Party", "einkauf"),
        cls("Offer", "angebote"),
        cls("Offer", None),  # Modul gerade nicht geladen: zählt nicht
    ]
    found = duplicate_model_classes(
        classes, lambda c: c.owner, ["Kern", "rechnungen", "angebote", "einkauf"]
    )
    assert list(found) == ["einkauf"]
    assert found["einkauf"].startswith(
        "Modellklasse gibt es schon: „Invoice“ (schon in rechnungen), "
        "„InvoiceLine“ (schon in rechnungen), „Party“ (schon in Kern)."
    )


def test_installierte_module_mit_eindeutigen_modellklassen():
    """Alle in dieser Umgebung installierten Module zusammen (in der CI des Kerns keine)."""
    from auvo_erp.modules import discover

    app = create_app(SETTINGS, candidates=discover())
    clashes = {m.key: m.reason for m in app.state.modules if "Modellklasse" in (m.reason or "")}
    assert clashes == {}


def test_menue_mit_bereichen():
    """Bereiche aus MENU_GROUPS, sortiert nach Bereich, dann order; Unbekanntes unter „Weitere“."""

    def mod(mid, entries):
        class _Mod(AuvoModule):
            manifest = ModuleManifest(id=mid, name=mid.title(), version="1.0.0")

            def register(self, ctx):
                for label, group, order in entries:
                    ctx.add_menu_item(label, f"/{label.lower()}", group=group, order=order)

        return (mid, lambda: _Mod)

    with client(
        mod("aa", [("Bank", "finanzen", 10), ("Neu", "gibtsnicht", 1)]),
        mod("bb", [("Rechnungen", "verkauf", 20), ("Angebote", "verkauf", 10)]),
        mod("cc", [("Import", "system", 1), ("Ohne", "weitere", 5)]),
        mod("dd", [("Lager", "lager", 10), ("Artikel", "warenwirtschaft", 5)]),
    ) as c:
        got = [(m["label"], m["group"], m["group_label"]) for m in c.get("/api/menu").json()]
    assert got == [
        ("Artikel", "warenwirtschaft", "Warenwirtschaft"),
        ("Lager", "warenwirtschaft", "Warenwirtschaft"),  # alter Schlüssel „lager“
        ("Angebote", "verkauf", "Verkauf"),
        ("Rechnungen", "verkauf", "Verkauf"),
        ("Bank", "finanzen", "Finanzen"),
        ("Neu", "weitere", "Weitere"),
        ("Ohne", "weitere", "Weitere"),
        ("Import", "system", "Einstellungen"),
    ]


def test_menue_mit_unterpunkten():
    """Unterpunkte nennen den Pfad ihres Hauptpunkts (seit 0.39)."""

    class _Mod(AuvoModule):
        manifest = ModuleManifest(id="ware", name="Ware", version="1.0.0")

        def register(self, ctx):
            ctx.add_menu_item("Artikel", "/ware", group="warenwirtschaft", order=1)
            ctx.add_menu_item(
                "Gruppen", "/ware/gruppen", group="warenwirtschaft", order=2, parent="/ware"
            )

    with client(("ware", lambda: _Mod)) as c:
        got = [(m["label"], m["parent"]) for m in c.get("/api/menu").json()]
    assert got == [("Artikel", None), ("Gruppen", "/ware")]
