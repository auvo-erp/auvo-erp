"""USt-IdNr. beim Bundeszentralamt für Steuern prüfen (eVatR, § 18e UStG, seit 0.98).

Nur auf Knopfdruck: Die Anfrage überträgt die eigene und die fremde USt-IdNr., Name und Anschrift.
Schnittstelle: https://api.evatr.vies.bzst.de/api-docs. Gespeichert wird nur eine Auskunft zur
USt-IdNr.; Störungen beim BZSt oder im anderen Land melden wir, ohne etwas festzuhalten.
"""

import asyncio
import json
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ..documents.service import get_company
from ..documents.tax_case import eu_vat_id
from .models import Party, PartyVatCheck

URL = "https://api.evatr.vies.bzst.de/app/v1/abfrage"
TIMEOUT = 20
MAX_BYTES = 100_000
VALID = {
    "evatr-0000": "gültig",
    "evatr-2008": "gültig, für den Abgleich der Anschrift beim BZSt nachfragen",
}
INVALID = {
    "evatr-0005": "Aufbau der Nummer ist falsch",
    "evatr-0012": "Aufbau der Nummer passt nicht zum Land",
    "evatr-2001": "nicht vergeben",
    "evatr-2002": "noch nicht gültig",
    "evatr-2003": "Länderkennzeichen ist nicht gültig",
    "evatr-2006": "nicht mehr gültig",
}
OWN = {"evatr-0004", "evatr-0006", "evatr-2005"}


class CheckRefused(ValueError):
    """Anfrage so nicht möglich; der Text ist für die Oberfläche."""


class CheckUnavailable(Exception):
    """BZSt oder das andere Land antwortet nicht."""


def _request(payload: dict) -> dict:
    """Anfrage senden; auch Fehler des BZSt kommen als JSON mit `status`."""
    req = urllib.request.Request(
        URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 (feste Adresse)
            body = resp.read(MAX_BYTES)
    except urllib.error.HTTPError as exc:
        body = exc.read(MAX_BYTES)
    except OSError as exc:
        raise CheckUnavailable("Das Bundeszentralamt für Steuern ist nicht erreichbar") from exc
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("status"), str | int):
        raise CheckUnavailable("Das Bundeszentralamt für Steuern antwortet nicht verständlich")
    return data


def _period(data: dict) -> str:
    parts = []
    for word, key in (("ab", "gueltigAb"), ("bis", "gueltigBis")):
        value = str(data.get(key) or "")[:10]
        try:
            parts.append(f"{word} {datetime.strptime(value, '%Y-%m-%d'):%d.%m.%Y}")
        except ValueError:
            if value:
                parts.append(f"{word} {value}")
    return f" (gültig {' '.join(parts)})" if parts else ""


def _payload(party: Party, own: str) -> dict:
    payload = {"anfragendeUstid": own, "angefragteUstid": party.vat_id}
    billing = [a for a in party.addresses if a.kind == "billing"]
    address = next((a for a in billing if a.is_default), billing[0] if billing else None)
    if address is not None and address.city:
        payload |= {
            "firmenname": party.company_name or party.display_name,
            "strasse": address.street,
            "plz": address.postal_code,
            "ort": address.city,
        }
    return {k: v for k, v in payload.items() if v}


async def check(session: AsyncSession, party: Party, user_id: uuid.UUID | None) -> PartyVatCheck:
    """USt-IdNr. des Kunden prüfen und das Ergebnis festhalten (ohne Commit)."""
    company = await get_company(session)
    own = (company.vat_id if company else None) or ""
    if party.locked_at is not None:
        raise CheckRefused("Der Kunde ist nach Datenschutzrecht gesperrt")
    if not own:
        raise CheckRefused("Eigene USt-IdNr. fehlt (System → Firmendaten)")
    if not party.vat_id:
        raise CheckRefused("Beim Kunden fehlt die USt-IdNr.")
    if not eu_vat_id(party.vat_id):
        raise CheckRefused(
            "Das BZSt prüft nur USt-IdNrn. anderer EU-Länder"
            if party.vat_id.startswith("DE")
            else f"{party.vat_id} ist keine USt-IdNr. eines anderen EU-Landes"
        )
    payload = _payload(party, own)
    data = await asyncio.to_thread(_request, payload)
    status = str(data["status"])
    if status in OWN:
        raise CheckRefused(
            f"Das BZSt lehnt die eigene USt-IdNr. {own} ab: Firmendaten prüfen ({status})"
        )
    if status not in VALID and status not in INVALID:
        raise CheckUnavailable(
            "Das BZSt oder das andere EU-Land kann gerade nicht antworten, bitte später noch "
            f"einmal versuchen ({status})"
        )

    def result(key: str) -> str | None:
        value = data.get(key)
        return value if value in ("A", "B", "C", "D") else None

    row = PartyVatCheck(
        party_id=party.id,
        vat_id=party.vat_id,
        own_vat_id=own,
        valid=status in VALID,
        status=status,
        message=(VALID.get(status) or INVALID[status]) + _period(data),
        company_name=(payload.get("firmenname") or "")[:200] or None,
        street=payload.get("strasse"),
        postal_code=payload.get("plz"),
        city=payload.get("ort"),
        name_result=result("ergFirmenname"),
        street_result=result("ergStrasse"),
        postal_code_result=result("ergPlz"),
        city_result=result("ergOrt"),
        reference=str(data.get("id") or "")[:100] or None,
        created_by=user_id,
        checked_at=datetime.now(UTC),
    )
    session.add(row)
    return row
