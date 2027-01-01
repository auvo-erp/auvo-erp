"""Tests mit dem Plugin des Kerns: echte Testdatenbank, Mandant, angemeldeter Admin, für die
E-Rechnung ein eigener KoSIT-Validator (unten).
Geladen werden Artikel, Angebote und Aufträge (Abhängigkeiten) und Rechnungen, dazu ein
kleines Prüfmodul, das `auvo_erp_rechnungen.public` über Routen erreichbar macht (wie
E-Rechnung, Mahnwesen oder der Dolibarr-Import)."""

import os
import shutil
import socket
import subprocess
import time
import urllib.request
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from auvo_erp import core_api
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from auvo_erp.testing import reset_tenants
from auvo_erp_angebote import AngeboteModul
from auvo_erp_artikel import ArtikelModul
from auvo_erp_auftraege import AuftraegeModul
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import create_engine, text

from auvo_erp_rechnungen import RechnungenModul, public

pytest_plugins = ["auvo_erp.testing"]

MODULE_DIR = Path(__file__).resolve().parent.parent

router = APIRouter(dependencies=[core_api.require("rechnungen.read")])


class LegacyIn(BaseModel):
    number: str
    party_id: uuid.UUID
    invoice_date: date
    gross: Decimal
    paid: Decimal = Decimal(0)
    dolibarr_id: int | None = None


@router.post("/legacy")
async def legacy(data: LegacyIn, request: Request, session: core_api.Session) -> dict:
    try:
        invoice_id = await public.import_legacy(
            session,
            request.app.state.settings,
            number=data.number,
            party_id=data.party_id,
            invoice_date=data.invoice_date,
            lines=[public.LegacyLine("Altposition", Decimal(1), data.gross, Decimal(19))],
            pdf=b"%PDF-1.4 Altbeleg " + data.number.encode(),
            paid_amount=data.paid,
            dolibarr_id=data.dolibarr_id,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    info = await public.get_invoice(session, invoice_id)
    assert info is not None
    pdf = await public.read_pdf(session, request.app.state.settings, invoice_id)
    return {"id": str(info.id), "status": info.status, "lines": len(info.lines), "pdf": len(pdf)}


@router.get("/party/{party_id}")
async def for_party(party_id: uuid.UUID, session: core_api.Session, only_open: bool = False):
    found = await public.invoices_for_party(session, party_id, only_open=only_open)
    return [i.number for i in found]


@router.get("/order/{order_id}")
async def for_order(order_id: uuid.UUID, session: core_api.Session):
    found = await public.invoices_for_order(session, order_id)
    return [[i.kind, i.status, i.number] for i in found]


class PruefModul(AuvoModule):
    manifest = ModuleManifest(id="pruef", name="Prüfung", version="0.1.0", depends=["rechnungen"])

    def register(self, ctx: ModuleContext) -> None:
        ctx.add_router(router)


def candidates():
    return [
        ("artikel", lambda: ArtikelModul),
        ("angebote", lambda: AngeboteModul),
        ("auftraege", lambda: AuftraegeModul),
        ("rechnungen", lambda: RechnungenModul),
    ]


@pytest.fixture
def module_candidates():
    return [*candidates(), ("pruef", lambda: PruefModul)]


def only_pdf(db_url: str, tenant: str) -> None:
    """Rechnungen ohne E-Rechnung (Format „Nur PDF“) im Mandanten: Die meisten Tests brauchen
    weder Firmendaten für die E-Rechnung noch den KoSIT-Validator. Die Tests der E-Rechnung
    (`test_einvoice_*`) stellen das Format selbst ein."""
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        conn.execute(
            text(
                "INSERT INTO module_settings (module_id, values) "
                "VALUES ('rechnungen', '{\"einvoice_default\": \"pdf\"}') "
                "ON CONFLICT (tenant_id, module_id) DO UPDATE SET values = "
                'module_settings.values || \'{"einvoice_default": "pdf"}\''
            )
        )
    engine.dispose()


@pytest.fixture
def tenant_id(db_url) -> str:
    """Wie im Plugin, dazu Rechnungen standardmäßig als „Nur PDF“ (siehe `only_pdf`)."""
    tenant = reset_tenants(db_url)
    only_pdf(db_url, tenant)
    return tenant


# ---------- E-Rechnung: KoSIT-Validator ----------
# Ordner aus `AUVO_ERECHNUNG_KOSIT_DIR`, sonst `~/.local/share/auvo-erp/kosit`, sonst `.kosit`
# im Modul (`scripts/kosit-install.sh .kosit`). Die Fixture `kosit` startet den Validator
# einmal je Lauf auf einem freien Port (nur 127.0.0.1). Fehlt er, werden diese Tests
# übersprungen, außer `AUVO_ERECHNUNG_REQUIRE_KOSIT=1` (CI): dann schlagen sie fehl.


def _kosit_dir() -> Path | None:
    for d in (
        os.environ.get("AUVO_ERECHNUNG_KOSIT_DIR"),
        str(Path.home() / ".local/share/auvo-erp/kosit"),
        str(MODULE_DIR / ".kosit"),
    ):
        if (
            d
            and (Path(d) / "validator.jar").exists()
            and (Path(d) / "config/scenarios.xml").exists()
        ):
            return Path(d)
    return None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def kosit_url():
    """Adresse eines laufenden KoSIT-Validators für diesen Testlauf."""
    folder = _kosit_dir()
    java = shutil.which("java")
    if folder is None or java is None:
        reason = "KoSIT-Validator oder Java fehlt (scripts/kosit-install.sh .kosit)"
        if os.environ.get("AUVO_ERECHNUNG_REQUIRE_KOSIT") == "1":
            pytest.fail(reason)
        pytest.skip(reason)
    port = _free_port()
    proc = subprocess.Popen(
        [java, "-Xmx768m", "-jar", "validator.jar", "-s", "config/scenarios.xml", "-r", "config",
         "-D", "-G", "-H", "127.0.0.1", "-P", str(port)],
        cwd=folder,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )  # fmt: skip
    url = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(120):
            try:
                with urllib.request.urlopen(url + "server/health", timeout=2):
                    break
            except OSError:
                if proc.poll() is not None:
                    pytest.fail("KoSIT-Validator ist beim Start beendet")
                time.sleep(0.5)
        else:
            pytest.fail("KoSIT-Validator startet nicht")
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=20)


@pytest.fixture
def kosit(kosit_url, monkeypatch):
    """Modul prüft gegen den Validator dieses Testlaufs."""
    monkeypatch.setenv("AUVO_ERECHNUNG_KOSIT_URL", kosit_url)
    return kosit_url
