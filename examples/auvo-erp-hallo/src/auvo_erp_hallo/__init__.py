"""Beispielmodul: zeigt Manifest, eigene Route, Recht, Menüeintrag, Einstellungen und eine
eigene Seite."""

from pathlib import Path

from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

router = APIRouter(tags=["Hallo"])


class HalloEinstellungen(BaseModel):
    """Einstellungen je Mandant; Formular unter System → Module."""

    gruss: str = Field("Hallo", title="Grußwort", max_length=30, min_length=1)
    ausrufezeichen: bool = Field(False, title="Mit Ausrufezeichen")


@router.get("/gruss")
async def gruss(request: Request, session: core_api.Session, name: str = "Welt") -> dict:
    s = await core_api.module_settings(session, request.app.state.settings, HalloEinstellungen)
    ende = "!" if s.ausrufezeichen else "."
    return {"text": f"{s.gruss} {name}, hier spricht das Modul 'hallo'{ende}"}


class HalloModul(AuvoModule):
    manifest = ModuleManifest(
        id="hallo",
        name="Hallo (Beispiel)",
        version="0.1.0",
        core=">=0.31,<1.0",
        author="AuVo ERP",
        description="Vorlage für eigene Module",
    )
    # Seite unter /hallo; einspielen mit `auvo-erp modules frontend`
    frontend = Path(__file__).parent / "frontend"

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)  # erreichbar unter /api/hallo/gruss
        ctx.add_permission("hallo.lesen", "Grüße lesen")
        ctx.add_menu_item("Hallo", "/hallo", icon="hand", order=900, group="weitere")
        ctx.add_settings(HalloEinstellungen)
