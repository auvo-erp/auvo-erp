"""Prüfung des XML: Schema (factur-x, ohne Netz) und KoSIT-Validator (Geschäftsregeln).

Der KoSIT-Validator läuft als Dienst auf diesem Server (`deploy/auvo-erp-kosit.service`, nur
127.0.0.1). Die Adresse ist Serverkonfiguration (`AUVO_ERECHNUNG_KOSIT_URL`), nicht je Mandant:
Mandanten dürfen keine Anfragen an beliebige Adressen auslösen.

Fehlerklassen (drittes BMF-Schreiben vom 15.10.2026): Ein Formatfehler (Schema, kein Szenario)
macht die Datei zu keiner E-Rechnung und verhindert immer das Festschreiben; ein Verstoß gegen
Geschäftsregeln (Schematron) nur im strengen Modus.
"""

import asyncio
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

import facturx
from lxml import etree

DEFAULT_URL = "http://127.0.0.1:8081/"
TIMEOUT = 30
REP = "http://www.xoev.de/de/validator/varl/1"


def kosit_url() -> str:
    return os.environ.get("AUVO_ERECHNUNG_KOSIT_URL", DEFAULT_URL)


def check_schema(xml: bytes) -> list[str]:
    """Schema des Profils EN 16931 (aus factur-x); leer = in Ordnung."""
    try:
        facturx.xml_check_xsd(xml, flavor="factur-x", level="en16931")
    except Exception as exc:  # factur-x wirft allgemeine Ausnahmen mit dem Grund
        return [f"Formatfehler (Schema): {exc}"]
    return []


class KositUnavailable(RuntimeError):
    """Prüfdienst nicht erreichbar oder antwortet unerwartet."""


@dataclass(frozen=True)
class Report:
    accepted: bool
    format_errors: tuple[str, ...]
    rule_errors: tuple[str, ...]
    warnings: tuple[str, ...]
    engine: str
    raw: bytes


def _parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)


def parse_report(raw: bytes, accepted: bool) -> Report:
    root = etree.fromstring(raw, _parser())
    ns = {"rep": REP}
    format_errors: list[str] = []
    rule_errors: list[str] = []
    warnings: list[str] = []
    if root.find("rep:scenarioMismatch", ns) is not None:
        format_errors.append("Formatfehler: Das XML passt zu keinem Prüfszenario (EN 16931)")
    for msg in root.iterfind(".//rep:message", ns):
        text = " ".join((msg.text or "").split())
        level = msg.get("level", "error")
        step = msg.get("id", "")
        if step.startswith("val-xsd") or step.startswith("val-xml"):
            if level == "error":
                format_errors.append(f"Formatfehler: {text}")
            continue
        if level == "error":
            rule_errors.append(text)
        elif level == "warning":
            warnings.append(text)
    engine = root.findtext("rep:engine/rep:name", default="KoSIT Validator", namespaces=ns)
    return Report(
        accepted=accepted and not format_errors and not rule_errors,
        format_errors=tuple(format_errors),
        rule_errors=tuple(rule_errors),
        warnings=tuple(warnings),
        engine=engine,
        raw=raw,
    )


def _post(url: str, xml: bytes) -> tuple[int, bytes]:
    req = urllib.request.Request(
        url, data=xml, method="POST", headers={"Content-Type": "application/xml"}
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 – feste Adresse
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (urllib.error.URLError, OSError) as exc:
        raise KositUnavailable(f"Prüfdienst nicht erreichbar ({exc})") from exc


async def kosit(xml: bytes) -> Report:
    """XML vom KoSIT-Validator prüfen lassen. KositUnavailable, wenn der Dienst fehlt."""
    status, body = await asyncio.to_thread(_post, kosit_url(), xml)
    if status not in (200, 406) or not body.lstrip().startswith(b"<"):
        raise KositUnavailable(f"Prüfdienst antwortet unerwartet (HTTP {status})")
    try:
        return parse_report(body, accepted=status == 200)
    except etree.XMLSyntaxError as exc:
        raise KositUnavailable("Prüfbericht nicht lesbar") from exc


async def kosit_health() -> str | None:
    """Name und Version des Prüfdienstes, None wenn nicht erreichbar."""

    def get() -> str | None:
        url = kosit_url().rstrip("/") + "/server/health"
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310
                root = etree.fromstring(resp.read(), _parser())
        except (OSError, etree.XMLSyntaxError):
            return None
        texts = {etree.QName(el).localname: (el.text or "") for el in root.iter()}
        return f"KoSIT Validator {texts.get('version', '')}".strip()

    return await asyncio.to_thread(get)
