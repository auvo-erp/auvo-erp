"""Einstellungen der Module je Mandant (Kern 0.20)."""

from decimal import Decimal
from typing import Literal

import pytest
from conftest import CSRF, add_tenant, add_user, login, make_app
from fastapi import APIRouter, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, SecretStr, model_validator

from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp.modules.settings import register_settings


class LagerEinstellungen(BaseModel):
    name: str = Field("Hauptlager", title="Name des Lagers", max_length=50)
    hinweis: str | None = Field(None, title="Hinweis", json_schema_extra={"multiline": True})
    plaetze: int = Field(10, title="Lagerplätze", ge=1)
    aufschlag: Decimal = Field(Decimal("1.5"), title="Aufschlag (%)")
    warnen: bool = Field(True, title="Bei Mindestbestand warnen")
    modus: Literal["fifo", "lifo"] = Field(
        "fifo",
        title="Verfahren",
        json_schema_extra={"labels": {"fifo": "Zuerst rein, zuerst raus"}},
    )
    passwort: SecretStr | None = Field(None, title="Passwort des Lieferportals")

    @model_validator(mode="after")
    def _hinweis_bei_lifo(self):
        if self.modus == "lifo" and not self.hinweis:
            raise ValueError("Bei LIFO bitte einen Hinweis eintragen")
        return self


router = APIRouter()


@router.get("/stand")
async def stand(request: Request, session: core_api.Session) -> dict:
    s = await core_api.module_settings(session, request.app.state.settings, LagerEinstellungen)
    return {
        "name": s.name,
        "plaetze": s.plaetze,
        "aufschlag": str(s.aufschlag),
        "passwort": s.passwort.get_secret_value() if s.passwort else None,
    }


class LagerModul(AuvoModule):
    manifest = ModuleManifest(id="lager", name="Lager", version="1.0.0")

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)
        ctx.add_settings(LagerEinstellungen, page="lager/einstellungen")


@pytest.fixture
def module_candidates():
    return [("lager", lambda: LagerModul)]


def test_formular_beschreibung_und_standardwerte(api):
    m = {x["id"]: x for x in api.get("/api/modules").json()}["lager"]
    assert m["settings"] is True and m["settings_page"] == "lager/einstellungen"
    r = api.get("/api/modules/lager/settings")
    assert r.status_code == 200, r.text
    body = r.json()
    fields = {f["key"]: f for f in body["fields"]}
    assert [f["type"] for f in body["fields"]] == [
        "text",
        "textarea",
        "integer",
        "decimal",
        "boolean",
        "select",
        "secret",
    ]
    assert fields["modus"]["options"] == [
        {"value": "fifo", "label": "Zuerst rein, zuerst raus"},
        {"value": "lifo", "label": "lifo"},
    ]
    assert fields["hinweis"]["nullable"] and not fields["name"]["nullable"]
    assert body["values"]["aufschlag"] == "1.5" and body["secrets_set"] == []
    assert api.get("/api/lager/stand").json() == {
        "name": "Hauptlager",
        "plaetze": 10,
        "aufschlag": "1.5",
        "passwort": None,
    }


def test_speichern_pruefen_geheimnis(api):
    r = api.put("/api/modules/lager/settings", json={"values": {"plaetze": 0, "modus": "x"}})
    assert r.status_code == 422
    errors = {".".join(map(str, e["loc"])): e["msg"] for e in r.json()["detail"]}
    assert errors["body.values.plaetze"] == "muss mindestens 1 sein"
    assert errors["body.values.modus"].startswith("unbekannter Wert (erlaubt: Zuerst rein")
    r = api.put("/api/modules/lager/settings", json={"values": {"gibtsnicht": 1}})
    assert r.status_code == 422
    # Prüfung über mehrere Felder: Fehler für das ganze Formular
    r = api.put("/api/modules/lager/settings", json={"values": {"modus": "lifo"}})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "values"]
    assert r.json()["detail"][0]["msg"] == "Bei LIFO bitte einen Hinweis eintragen"

    r = api.put(
        "/api/modules/lager/settings",
        json={
            "values": {"plaetze": "25", "aufschlag": "2,5".replace(",", "."), "passwort": "geheim"}
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["values"]["plaetze"] == 25 and r.json()["values"]["passwort"] is None
    assert r.json()["secrets_set"] == ["passwort"]
    assert api.get("/api/lager/stand").json()["passwort"] == "geheim"

    # Geheimnis bleibt, wenn es nicht mitgeschickt wird; "" setzt auf den Standard zurück
    api.put("/api/modules/lager/settings", json={"values": {"name": "Halle 2", "plaetze": ""}})
    assert api.get("/api/lager/stand").json() == {
        "name": "Halle 2",
        "plaetze": 10,
        "aufschlag": "2.5",
        "passwort": "geheim",
    }
    api.put("/api/modules/lager/settings", json={"values": {"passwort": None}})
    assert api.get("/api/modules/lager/settings").json()["secrets_set"] == []

    entries = [
        e for e in api.get("/api/audit").json()["items"] if e["action"] == "module.settings_changed"
    ]
    assert entries[-1]["summary"] == "Einstellungen von „Lager“ geändert"
    first = entries[-1]["changes"]
    assert first["Passwort des Lieferportals"] == ["nicht gesetzt", "gesetzt"]  # nie im Klartext
    assert first["Lagerplätze"] == [10, 25]


def test_je_mandant_und_nur_wenn_aktiv(api, db_url, module_candidates):
    api.put("/api/modules/lager/settings", json={"values": {"name": "Halle 2"}})
    zweiter = add_tenant(db_url, "Zweiter", "zweiter")
    add_user(db_url, zweiter, "chef@example.com", name="Chef", admin=True)
    with TestClient(make_app(db_url, module_candidates), headers=CSRF) as other:
        login(other, "chef@example.com")
        assert other.get("/api/lager/stand").json()["name"] == "Hauptlager"
    api.post("/api/modules/lager/deactivate", json={"confirm": True})
    assert api.get("/api/modules/lager/settings").status_code == 404


def test_anmeldung_prueft_das_modell():
    class OhneStandard(BaseModel):
        wert: int

    class Liste(BaseModel):
        werte: list[int] = []

    with pytest.raises(ValueError, match="braucht einen Standardwert"):
        register_settings("x1", OhneStandard)
    with pytest.raises(ValueError, match="nicht unterstützten Typ"):
        register_settings("x2", Liste)
