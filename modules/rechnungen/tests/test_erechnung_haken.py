"""Rechnungen 0.8: Haken beim Festschreiben für andere Module (E-Rechnung), Format und
Leitweg-ID je Rechnung, Dateien zur Rechnung (nur anfügbar), Versand mit Anhängen."""

import hashlib
from dataclasses import dataclass, field

import psycopg
import pytest
from auvo_erp.modules import AuvoModule, ModuleContext, ModuleManifest
from conftest import candidates
from sqlalchemy import exc
from test_rechnungen import draft, finalized, number, party, sql

from auvo_erp_rechnungen import public


@dataclass
class FakeHook:
    """Verhält sich wie das Modul E-Rechnung: prüft, ersetzt das PDF, fügt Dateien an."""

    errors: list[str] = field(default_factory=list)
    refuse: str | None = None
    calls: list[tuple] = field(default_factory=list)

    async def check(self, session, settings, invoice, *, full):
        self.calls.append(("check", full, invoice.number, invoice.kind))
        return public.CheckResult(
            errors=tuple(self.errors),
            warnings=("Lieferdatum fehlt, Rechnungsdatum verwendet",) if full else (),
            summary="ZUGFeRD 2.5.2 (EN 16931)",
        )

    async def seal(self, session, settings, invoice, pdf):
        self.calls.append(("seal", invoice.number, invoice.kind, invoice.einvoice_format))
        if self.refuse:
            raise public.SealRefused(self.refuse)
        xml = f"<Invoice>{invoice.number}</Invoice>".encode()
        return public.SealOutcome(
            pdf=pdf + b"\n% mit XML",
            files=(
                public.SealFile(
                    "einvoice",
                    "XRechnung (XML)",
                    f"{invoice.number}.xml",
                    "application/xml",
                    xml,
                    send=True,
                ),
                public.SealFile(
                    "report",
                    "Prüfbericht",
                    f"{invoice.number}-pruefung.html",
                    "text/html",
                    b"<p>gueltig</p>",
                ),
            ),
        )


HOOK = FakeHook()


class EFakeModul(AuvoModule):
    manifest = ModuleManifest(
        id="efake", name="E-Rechnung (Test)", version="0.1.0", depends=["rechnungen"]
    )

    def register(self, ctx: ModuleContext) -> None:
        public.register_seal_hook("efake", HOOK)


@pytest.fixture
def module_candidates():
    return [*candidates(), ("efake", lambda: EFakeModul)]


@pytest.fixture(autouse=True)
def hook(api, monkeypatch):
    """Nur der Testhaken: die eigene E-Rechnung (seit 0.11, Haken „rechnungen“) ruht hier."""
    from auvo_erp_rechnungen import hooks

    monkeypatch.delitem(hooks._HOOKS, "rechnungen", raising=False)
    HOOK.errors, HOOK.refuse, HOOK.calls = [], None, []
    yield HOOK
    public.unregister_seal_hook("efake")


def test_format_und_leitweg_id_je_rechnung(api):
    p = party(api)
    inv = draft(api, p, einvoice_format="xrechnung", leitweg_id=" 991-12345-06 ")
    assert (inv["einvoice_format"], inv["leitweg_id"]) == ("xrechnung", "991-12345-06")
    url = f"/api/rechnungen/invoices/{inv['id']}"
    r = api.patch(url, json={"einvoice_format": "word"})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "einvoice_format"]
    r = api.patch(url, json={"einvoice_format": None, "leitweg_id": ""})
    assert (r.json()["einvoice_format"], r.json()["leitweg_id"]) == (None, None)
    api.patch(url, json={"einvoice_format": "pdf"})
    assert api.post(f"{url}/finalize").status_code == 200
    r = api.patch(url, json={"einvoice_format": "zugferd"})
    assert r.status_code == 409  # mit dem Festschreiben gesperrt


def test_pruefung_verhindert_festschreiben_ohne_nummer(api, hook):
    p = party(api)
    inv = draft(api, p)
    hook.errors = ["Leitweg-ID fehlt", "Anschrift des Kunden fehlt"]
    r = api.post(f"/api/rechnungen/invoices/{inv['id']}/finalize")
    assert r.status_code == 422
    assert r.json()["detail"] == "Leitweg-ID fehlt · Anschrift des Kunden fehlt"
    assert hook.calls == [("check", False, None, "invoice")]  # vor der Nummer

    hook.errors = []
    hook.refuse = "XML verletzt das Schema"
    r = api.post(f"/api/rechnungen/invoices/{inv['id']}/finalize")
    assert r.status_code == 422 and r.json()["detail"] == "XML verletzt das Schema"
    assert api.get(f"/api/rechnungen/invoices/{inv['id']}").json()["number"] is None

    hook.refuse = None
    done = api.post(f"/api/rechnungen/invoices/{inv['id']}/finalize").json()
    assert done["number"] == number(1)  # abgebrochene Versuche verbrauchen keine Nummer


def test_haken_ersetzt_pdf_und_fuegt_dateien_an(api, db_url, hook):
    p = party(api)
    inv = finalized(api, p, einvoice_format="zugferd")
    assert hook.calls[-1] == ("seal", number(1), "invoice", "zugferd")
    url = f"/api/rechnungen/invoices/{inv['id']}"

    pdf = api.get(f"{url}/pdf")
    assert pdf.status_code == 200 and pdf.content.endswith(b"\n% mit XML")
    assert inv["pdf_sha256"] == hashlib.sha256(pdf.content).hexdigest()

    files = {f["role"]: f for f in inv["files"]}
    assert files["einvoice"]["label"] == "XRechnung (XML)" and files["einvoice"]["send"]
    assert files["einvoice"]["source"] == "efake" and not files["report"]["send"]
    r = api.get(f"{url}/files/{files['einvoice']['id']}")
    assert r.status_code == 200 and r.content == f"<Invoice>{number(1)}</Invoice>".encode()
    assert r.headers["content-type"] == "application/octet-stream"
    assert f"{number(1)}.xml" in r.headers["content-disposition"]
    assert api.get(f"{url}/files/{inv['id']}").status_code == 404

    # nur anfügbar, auch an der API vorbei
    with pytest.raises(exc.DBAPIError) as err:
        sql(db_url, "UPDATE rechnungen_invoice_files SET label = 'x'")
    assert isinstance(err.value.orig, psycopg.errors.RaiseException)
    with pytest.raises(exc.DBAPIError):
        sql(db_url, "DELETE FROM rechnungen_invoice_files")

    # Storno läuft ebenfalls durch den Haken
    storno = api.post(f"{url}/cancel").json()
    assert hook.calls[-1] == ("seal", number(2), "cancellation", None)
    assert [f["role"] for f in storno["files"]] == ["einvoice", "report"]


def test_entwurf_pruefen(api, hook):
    p = party(api)
    inv = draft(api, p)
    r = api.post(f"/api/rechnungen/invoices/{inv['id']}/einvoice-check")
    assert r.status_code == 200, r.text
    assert r.json() == [
        {
            "errors": [],
            "warnings": ["Lieferdatum fehlt, Rechnungsdatum verwendet"],
            "summary": "ZUGFeRD 2.5.2 (EN 16931)",
        }
    ]
    assert hook.calls == [("check", True, None, "invoice")]
    final = finalized(api, p)
    r = api.post(f"/api/rechnungen/invoices/{final['id']}/einvoice-check")
    assert r.status_code == 409


def test_versand_haengt_dateien_an(api, db_url):
    p = party(api)
    inv = draft(api, p)
    r = api.post(
        "/api/mail/accounts",
        json={
            "purpose": "invoice",
            "host": "127.0.0.1",
            "port": 2525,
            "security": "starttls",
            "username": "test",
            "password": "geheim-genug-123",
            "from_name": "Buchhaltung",
            "from_address": "rechnung@example.com",
        },
    )
    assert r.status_code == 201, r.text
    body = {"to": ["jana@brandt.example.com"], "subject": "Ihre Rechnung", "body": "Hallo"}
    sent = api.post(f"/api/rechnungen/invoices/{inv['id']}/send", json=body)
    assert sent.status_code == 200, sent.text
    rows = sql(
        db_url,
        "SELECT f.filename FROM mail_attachments a JOIN files f ON f.id = a.file_id "
        "ORDER BY f.filename",
    )
    assert [r[0] for r in rows] == [f"{number(1)}.xml", f"Rechnung_{number(1)}.pdf"]


def test_haken_nur_wo_modul_aktiv(api, hook):
    r = api.post("/api/modules/efake/deactivate", json={"confirm": True})
    assert r.json()["applied"] is True
    p = party(api)
    inv = finalized(api, p)
    assert hook.calls == [] and inv["files"] == []
    r = api.post(f"/api/rechnungen/invoices/{draft(api, p)['id']}/einvoice-check")
    assert r.json() == []
