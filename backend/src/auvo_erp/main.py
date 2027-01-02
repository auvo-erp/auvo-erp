"""App-Fabrik. Start: uvicorn auvo_erp.main:create_app --factory --reload"""

import logging
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from . import __version__
from .access.api import router as access_router
from .access.deps import require
from .api.correspondence import router as correspondence_router
from .api.flow import router as flow_router
from .api.search import router as search_router
from .api.system import router as system_router
from .audit.api import router as audit_router
from .auth import router as auth_router
from .auth import users_router
from .auth.deps import csrf_guard, current_auth
from .auth.mfa import waive_mfa
from .auth.mfa_api import router as mfa_router
from .body_limit import BodyLimit
from .config import Settings, get_settings
from .dashboards.api import router as dashboards_router
from .db import make_engine, make_sessionmaker
from .documents.api import router as documents_router
from .fields import router as fields_router
from .imports.api import router as imports_router
from .imports.registry import register_core as register_core_imports
from .letters.api import router as letters_router
from .letters.api import templates_router as letter_templates_router
from .mail.api import router as mail_router
from .mail.party_api import router as party_mail_router
from .modules import ModuleContext, activate, discover, load_modules
from .modules.registry import Candidate
from .parties import router as parties_router
from .preferences.api import router as preferences_router
from .privacy import core_sources as _core_sources  # noqa: F401 – Anmeldung der Quellen
from .privacy.api import router as privacy_router
from .privacy.locks import PartyLocked, guard_party_routes
from .tenants.numbers_api import router as numbers_router

log = logging.getLogger("auvo_erp")

# Für alle API-Antworten; die Kopfzeilen der Seiten selbst setzt nginx
# (deploy/production/nginx-headers.conf)
SECURITY_HEADERS = {
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


async def party_locked(_request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=409)


def create_app(
    settings: Settings | None = None, candidates: Iterable[Candidate] | None = None
) -> FastAPI:
    settings = settings or get_settings()
    waive_mfa(settings.demo)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = make_engine(settings.database_url)
        app.state.sessionmaker = make_sessionmaker(app.state.engine)
        try:
            yield
        finally:
            await app.state.engine.dispose()

    app = FastAPI(title="AuVo ERP", version=__version__, lifespan=lifespan, debug=settings.debug)
    app.state.settings = settings
    app.add_exception_handler(PartyLocked, party_locked)
    app.middleware("http")(csrf_guard)
    app.add_middleware(BodyLimit)
    app.middleware("http")(security_headers)
    # System und Anmeldung: Schutz je Route (enthalten die öffentlichen Routen)
    app.include_router(system_router, prefix="/api")
    app.include_router(auth_router, prefix="/api")
    app.include_router(mfa_router, prefix="/api")
    # Alle übrigen Router nur für Angemeldete, unabhängig von ihren einzelnen Routen
    protected = [Depends(current_auth)]
    # Kundenakte: gesperrte Kunden nur mit eigenem Recht ansehen, nie ändern
    party_routes = [*protected, Depends(guard_party_routes)]
    app.include_router(
        users_router, prefix="/api", dependencies=[*protected, require("users.manage")]
    )
    app.include_router(access_router, prefix="/api", dependencies=protected)
    app.include_router(parties_router, prefix="/api", dependencies=party_routes)
    app.include_router(fields_router, prefix="/api", dependencies=protected)
    app.include_router(audit_router, prefix="/api", dependencies=protected)
    app.include_router(mail_router, prefix="/api", dependencies=protected)
    app.include_router(party_mail_router, prefix="/api", dependencies=party_routes)
    app.include_router(letters_router, prefix="/api", dependencies=party_routes)
    app.include_router(correspondence_router, prefix="/api", dependencies=party_routes)
    app.include_router(letter_templates_router, prefix="/api", dependencies=protected)
    app.include_router(numbers_router, prefix="/api", dependencies=protected)
    app.include_router(documents_router, prefix="/api", dependencies=protected)
    app.include_router(preferences_router, prefix="/api", dependencies=protected)
    app.include_router(dashboards_router, prefix="/api", dependencies=protected)
    app.include_router(privacy_router, prefix="/api", dependencies=protected)
    app.include_router(search_router, prefix="/api", dependencies=protected)
    app.include_router(flow_router, prefix="/api", dependencies=protected)
    app.include_router(imports_router, prefix="/api", dependencies=protected)
    register_core_imports()

    # Module beim Erzeugen der App laden, damit ihre Routen in der OpenAPI-Beschreibung stehen
    ctx = ModuleContext(app=app)
    modules = load_modules(
        candidates if candidates is not None else discover(),
        core_version=__version__,
        disabled=settings.disabled,
    )
    activate(modules, ctx)
    app.state.modules = modules
    app.state.module_context = ctx

    for m in modules:
        log.info("Modul %s: %s%s", m.key, m.status, f" ({m.reason})" if m.reason else "")

    return app
