"""Fahrtenliste: Fahrten eines Zeitraums, bekannte Ziele, CSV und PDF."""

import csv
import io
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import extract, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import RATE, Trip

KIND = "buchhaltung.fahrten"
VARIABLES = {
    "object_year": "Steuerjahr",
    "object_date": "Stand (Datum der Erstellung)",
    "object_km": "Gefahrene Kilometer zusammen",
    "object_amount": "Betrag zusammen",
    "object_rate": "Pauschale je Kilometer",
}
ROWS = {
    "trips": {
        "trip_day": "Datum",
        "trip_destination": "Ziel, dahinter der Kunde",
        "trip_purpose": "Zweck",
        "trip_km": "Gefahrene Kilometer",
        "trip_amount": "Betrag",
    }
}


def template() -> bytes:
    column = core_api.TableColumn
    return core_api.table_document_template(
        "Fahrtenliste {object_year}",
        [("Steuerjahr:", "{object_year}"), ("Stand:", "{object_date}")],
        [
            column("Datum", "{trip_day}", "2.2cm"),
            column("Ziel", "{trip_destination}", "5.4cm"),
            column("Zweck", "{trip_purpose}", "4.9cm"),
            column("km", "{trip_km}", "1.7cm", right=True),
            column("Betrag", "{trip_amount}", "2.3cm", right=True),
        ],
        row="trips",
        totals=[("Gefahrene Kilometer", "{object_km}"), ("Betrag", "{object_amount} €")],
        recipient=(),
        after_table=(
            "Betriebliche Fahrten mit dem privaten Pkw, angesetzt mit {object_rate} € je "
            "gefahrenem Kilometer.",
        ),
    )


async def trips(session: AsyncSession, start: date, end: date) -> list[Trip]:
    """Fahrten im Zeitraum, älteste zuerst."""
    return list(
        await session.scalars(
            select(Trip)
            .where(Trip.day >= start, Trip.day <= end)
            .order_by(Trip.day, Trip.created_at)
        )
    )


async def trips_of(session: AsyncSession, year: int) -> list[Trip]:
    return await trips(session, date(year, 1, 1), date(year, 12, 31))


async def years(session: AsyncSession) -> set[int]:
    return {int(y) for y in await session.scalars(select(extract("year", Trip.day)).distinct())}


@dataclass(frozen=True)
class Place:
    """Bekanntes Ziel mit den Angaben der letzten Fahrt dorthin."""

    destination: str
    purpose: str
    distance: Decimal
    round_trip: bool
    party_id: uuid.UUID | None
    count: int


async def places(session: AsyncSession) -> list[Place]:
    """Ziele der letzten 1000 Fahrten, häufigste zuerst."""
    rows = list(
        await session.scalars(
            select(Trip).order_by(Trip.day.desc(), Trip.created_at.desc()).limit(1000)
        )
    )
    counts = Counter(t.destination.lower() for t in rows)
    latest: dict[str, Trip] = {}
    for t in rows:
        latest.setdefault(t.destination.lower(), t)
    out = [
        Place(t.destination, t.purpose, t.distance, t.round_trip, t.party_id, counts[key])
        for key, t in latest.items()
    ]
    return sorted(out, key=lambda p: -p.count)[:100]


def number(v: Decimal) -> str:
    return str(v).replace(".", ",")


def place_text(destination: str, party: str | None) -> str:
    return destination if not party or party in destination else f"{destination} ({party})"


def trips_csv(rows: list[Trip], names: dict[uuid.UUID, str]) -> str:
    text = core_api.csv_text
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(
        ["Datum", "Ziel", "Kunde/Lieferant", "Zweck", "Kilometer", "Hin und zurück",
         "Gefahrene Kilometer", "Betrag"]
    )  # fmt: skip
    for t in rows:
        w.writerow(
            [core_api.format_date(t.day), text(t.destination), text(names.get(t.party_id)),
             text(t.purpose), number(t.distance), "ja" if t.round_trip else "nein",
             number(t.km), number(t.amount)]
        )  # fmt: skip
    return out.getvalue()


async def render_pdf(
    session: AsyncSession, settings, year: int, *, user_id: uuid.UUID | None = None
) -> bytes:
    rows = await trips_of(session, year)
    names = await core_api.party_names(session, [t.party_id for t in rows])
    return await core_api.render_document(
        session,
        settings,
        kind=KIND,
        values={
            "object_year": str(year),
            "object_date": core_api.format_date(date.today()),
            "object_km": number(sum((t.km for t in rows), Decimal("0.0"))),
            "object_amount": core_api.format_money(sum((t.amount for t in rows), Decimal(0))),
            "object_rate": core_api.format_money(RATE),
        },
        rows={
            "trips": [
                {
                    "trip_day": core_api.format_date(t.day),
                    "trip_destination": place_text(t.destination, names.get(t.party_id)),
                    "trip_purpose": t.purpose,
                    "trip_km": number(t.km),
                    "trip_amount": core_api.format_money(t.amount),
                }
                for t in rows
            ]
        },
        user_id=user_id,
    )
