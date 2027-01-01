"""Anlagenverzeichnis: Werte eines Jahres, Anlage AVEÜR, Vorschläge aus Eingangsrechnungen."""

import csv
import io
import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import public as konten
from ..eur import links
from ..eur.forms import ASSET_FIELDS, ASSET_GROUPS, Form
from .calc import ZERO, YearValue, year_value
from .models import FixedAsset

METHODS = {"linear": "linear", "degressive": "degressiv", "full": "ganz im ersten Jahr"}


async def assets(session: AsyncSession) -> list[FixedAsset]:
    return list(
        await session.scalars(
            select(FixedAsset).order_by(FixedAsset.acquired_on, FixedAsset.created_at)
        )
    )


async def values(session: AsyncSession, year: int) -> list[tuple[FixedAsset, YearValue]]:
    """Anlagegüter, die im Jahr zum Betriebsvermögen gehören, mit ihren Werten."""
    out = []
    for a in await assets(session):
        if (v := year_value(a.calc(), year)) is not None:
            out.append((a, v))
    return out


@dataclass(frozen=True)
class AveuerLine:
    number: int | None  # None: der Vordruck des Jahres liegt nicht vor
    group: str
    label: str
    value: Decimal


def aveuer(form: Form, rows: list[tuple[FixedAsset, YearValue]]) -> list[AveuerLine]:
    """Zeilen der Anlage AVEÜR je Gruppe mit Bestand, danach die Summen der beweglichen Güter."""
    sums: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for a, v in rows:
        s = sums[a.group]
        if a.acquired_on.year < v.year:
            s["cost"] += a.cost
        for key in ("start", "added", "special", "afa", "disposed", "end"):
            s[key] += getattr(v, key)
    out = []
    for group, title in ASSET_GROUPS.items():
        if group not in sums:
            continue
        for key, label in ASSET_FIELDS.items():
            number = form.asset_lines.get(group, {}).get(key)
            if number is not None:
                out.append(AveuerLine(number, title, label, sums[group][key]))
    movable = [s for g, s in sums.items() if g != "immateriell"]
    if movable:
        title = "Summe bewegliche Wirtschaftsgüter"
        for key, label in (
            ("special", "Summe Sonderabschreibungen nach § 7g Abs. 5 und 6 EStG"),
            ("afa", "Summe AfA"),
        ):
            total = sum((s[key] for s in movable), ZERO)
            out.append(AveuerLine(form.asset_totals[key], title, label, total))
    return out


@dataclass(frozen=True)
class Candidate:
    """Position einer gebuchten Eingangsrechnung auf einem Anlagekonto, die noch fehlt."""

    invoice_id: uuid.UUID
    invoice_ref: str
    name: str
    supplier: str | None
    acquired_on: object
    cost: Decimal
    group: str


def _group(account: str) -> str:
    if account == "0027":
        return "immateriell"
    if account in ("0320", "0350"):
        return "kfz"
    return "buero" if account in ("0410", "0420") else "andere"


async def candidates(session: AsyncSession) -> list[Candidate]:
    api = await links.purchases(session)
    if api is None or not hasattr(api, "invoices_by_accounts"):
        return []
    numbers = {a.number for a in await konten.accounts(session, include_hidden=True)
               if a.eur_code == "N_AV_KAUF"}  # fmt: skip
    linked = set(
        await session.scalars(
            select(FixedAsset.invoice_id).where(FixedAsset.invoice_id.is_not(None))
        )
    )
    st = await konten.settings(session)
    out = []
    for inv in await api.invoices_by_accounts(session, numbers):
        if inv.id in linked:
            continue
        on = inv.service_date or inv.invoice_date
        for ln in inv.lines:
            if ln.account not in numbers or on is None:
                continue
            factor = 1 + ln.tax_rate / 100
            net = ln.amount / factor if inv.prices_gross else ln.amount
            cost = net * factor if st.small_business(on.year) else net
            out.append(
                Candidate(
                    invoice_id=inv.id,
                    invoice_ref=inv.number or inv.supplier_number or "Eingangsrechnung",
                    name=ln.name[:200],
                    supplier=inv.supplier_name,
                    acquired_on=on,
                    cost=cost.quantize(Decimal("0.01")),
                    group=_group(ln.account),
                )
            )
    return out


def _num(v: Decimal | None) -> str:
    return "" if v is None else str(v).replace(".", ",")


def assets_csv(rows: list[tuple[FixedAsset, YearValue]]) -> str:
    """Verzeichnis eines Jahres für die Unterlagen oder die Steuerberatung."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(
        ["Bezeichnung", "Gruppe", "Angeschafft am", "Anschaffungskosten", "Abschreibung",
         "Nutzungsdauer (Jahre)", "Buchwert 1.1.", "Zugang", "Sonderabschreibung", "AfA",
         "Abgang", "Buchwert 31.12.", "Abgang am", "Lieferant", "Seriennummer", "Notiz"]
    )  # fmt: skip
    for a, v in rows:
        text = (a.name, a.supplier, a.serial_number, a.note)
        name, supplier, serial, note = map(core_api.csv_text, text)
        w.writerow(
            [name, ASSET_GROUPS[a.group], core_api.format_date(a.acquired_on), _num(a.cost),
             METHODS[a.method], a.life_years or "", _num(v.start), _num(v.added),
             _num(v.special), _num(v.afa), _num(v.disposed), _num(v.end),
             core_api.format_date(a.disposed_on) if a.disposed_on else "", supplier, serial, note]
        )  # fmt: skip
    return out.getvalue()
