"""Kundenportal als eigener Prozess (seit 0.85). Start: uvicorn auvo_erp.portal:create_app --factory

Steht offen im Internet, deshalb getrennt vom ERP: eigene Adresse, eigener Dienst. Enthalten sind
nur die Routen, die Module mit `ctx.add_portal_router` anmelden. Anmeldung, Schnittstelle und
Oberfläche des ERP gibt es hier nicht; umgekehrt kennt die API des ERP die Portalrouten nicht.
"""

from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api.system import health
from .auth.deps import csrf_guard
from .body_limit import BodyLimit
from .config import Settings, get_settings
from .db import make_engine, make_sessionmaker
from .main import party_locked, security_headers
from .modules import ModuleContext, activate, discover, load_modules
from .modules.registry import Candidate
from .privacy.locks import PartyLocked


def create_app(
    settings: Settings | None = None, candidates: Iterable[Candidate] | None = None
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = make_engine(settings.database_url)
        app.state.sessionmaker = make_sessionmaker(app.state.engine)
        try:
            yield
        finally:
            await app.state.engine.dispose()

    # keine Beschreibung der Schnittstelle ausliefern
    app = FastAPI(
        title="AuVo ERP Kundenportal",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.add_exception_handler(PartyLocked, party_locked)
    app.middleware("http")(csrf_guard)
    app.add_middleware(BodyLimit)  # hier hat niemand eine Sitzung des ERP: höchstens 64 KB
    app.middleware("http")(security_headers)
    app.add_api_route("/api/health", health, methods=["GET"])

    # Die Module melden sich wie im ERP an (Einstellungen, Nummern, Haken untereinander). Ihre
    # Routen für Angemeldete landen dabei in einer App, die niemand ausliefert.
    ctx = ModuleContext(app=FastAPI())
    modules = load_modules(
        candidates if candidates is not None else discover(),
        core_version=__version__,
        disabled=settings.disabled,
    )
    activate(modules, ctx)
    app.state.modules = modules
    ready = {m.key for m in modules if m.status == "active"}
    for module, router in ctx.portal_routers:
        if module in ready:
            app.include_router(router, prefix=f"/api/{module}")

    if settings.portal_dist is not None:
        app.mount("/", StaticFiles(directory=settings.portal_dist, html=True))
    return app
