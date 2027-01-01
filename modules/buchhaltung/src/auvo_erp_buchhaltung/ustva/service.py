"""Übersicht, Abgabe, Abweichungen und PDF der Voranmeldung."""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..eur.compute import money
from . import compute, ec
from .compute import LineValue, YearData
from .forms import SECTIONS
from .models import VatFiling
from .periods import Period

KIND = "buchhaltung.voranmeldung"
HEAD = [
    ("Zeitraum:", "{object_period}"),
    ("Steuernummer:", "{object_tax_number}"),
    ("Abgegeben am:", "{object_date}"),
]
COLUMNS = [
    core_api.TableColumn("Zeile", "{line_no}", "1.2cm"),
    core_api.TableColumn("Bezeichnung", "{line_label}", "8.7cm"),
    core_api.TableColumn("Kz", "{line_kz}", "1.4cm"),
    core_api.TableColumn("Grundlage", "{line_base}", "2.5cm", right=True),
    core_api.TableColumn("Steuer", "{line_tax}", "2.7cm", right=True),
]
VARIABLES = {
    "object_period": "Zeitraum (z. B. Januar 2027)",
    "object_tax_number": "Steuernummer aus den Firmendaten",
    "object_date": "Tag der Abgabe",
    "object_payment": "Verbleibende Vorauszahlung (Überschuss mit Minus)",
    "object_status": "Hinweise (berichtigt, vorläufig)",
    "object_source": "Quelle des Vordrucks",
}
ROWS = {
    "lines": {
        "line_no": "Zeile des Vordrucks (leer bei Überschriften)",
        "line_label": "Bezeichnung",
        "line_kz": "Kennzahlen",
        "line_base": "Bemessungsgrundlage in vollen Euro",
        "line_tax": "Steuer",
    }
}


def template() -> bytes:
    return core_api.table_document_template(
        "Umsatzsteuer-Voranmeldung {object_period}",
        HEAD,
        COLUMNS,
        row="lines",
        totals=[("Verbleibende Vorauszahlung", "{object_payment} €")],
        recipient=(),
        after_table=("{object_status}", "{object_source}"),
        letter=False,
    )


@dataclass(frozen=True)
class PeriodState:
    period: Period
    due: date
    payment: Decimal
    state: str
    preliminary: bool
    filed_on: date | None

    def out(self) -> dict:
        return {
            "number": self.period.number,
            "label": self.period.label,
            "due": self.due,
            "payment": self.payment,
            "state": self.state,
            "preliminary": self.preliminary,
            "filed_on": self.filed_on,
        }


async def filings(session: AsyncSession, year: int) -> dict[int, list[VatFiling]]:
    """Abgaben je Zeitraum, neueste zuerst."""
    out: dict[int, list[VatFiling]] = {}
    for f in await session.scalars(
        select(VatFiling).where(VatFiling.year == year).order_by(VatFiling.created_at.desc())
    ):
        out.setdefault(f.period, []).append(f)
    return out


def deviations(lines: list[LineValue], filing: VatFiling) -> list[str]:
    """Kennzahlen, die heute anders sind als bei der letzten Abgabe."""
    now = compute.snapshot(lines)
    out = []
    for kz in sorted({*now, *filing.values}, key=int):
        old, new = Decimal(filing.values.get(kz, "0")), Decimal(now.get(kz, "0"))
        if old != new:
            out.append(f"Kennzahl {kz}: abgegeben {money(old)}, heute {money(new)}")
    return out


def state_of(data: YearData, p: Period, filed: list[VatFiling], today: date) -> PeriodState:
    lines = compute.build_lines(data, p)
    due = p.due(data.config.extension)
    checks = compute.quick_checks(data, p)
    if filed:
        state = "changed" if deviations(lines, filed[0]) else "filed"
    elif (
        data.small_business
        and not data.entries_of(p)
        and not checks
        and not any(i.kz in compute.OWED_KZ for i in data.of(p))  # geschuldete Steuer melden
    ):
        state = "none"
    elif today <= p.end:
        state = "running"
    else:
        state = "overdue" if today > due else "open"
    return PeriodState(
        period=p,
        due=due,
        payment=compute.payment(data, lines),
        state=state,
        preliminary=any(c.level == "error" for c in checks),
        filed_on=filed[0].filed_on if filed else None,
    )


async def states(session: AsyncSession, data: YearData, today: date) -> list[PeriodState]:
    filed = await filings(session, data.year)
    return [state_of(data, p, filed.get(p.number, []), today) for p in data.periods]


async def suggested_prepayment(session: AsyncSession, year: int) -> Decimal | None:
    """Ein Elftel der Vorauszahlungen des Vorjahres zuzüglich dessen Sondervorauszahlung (§ 47
    UStDV), in vollen Euro; nur, wenn alle Zeiträume des Vorjahres festgehalten sind."""
    rows = await compute.configs(session)
    before = compute.config_for(rows, year - 1, False)
    filed = await filings(session, year - 1)
    wanted = compute.periods(year - 1, before.interval) if before else []
    if not wanted or any(p.number not in filed for p in wanted):
        return None
    total = sum((filed[p.number][0].payment for p in wanted), Decimal(0))
    total += before.special_prepayment or 0
    return max(total / 11, Decimal(0)).quantize(Decimal(1), ROUND_DOWN)


async def due(session: AsyncSession, today: date) -> tuple[YearData, list[tuple[int, PeriodState]]]:
    """Fälliges aus diesem und dem letzten Jahr, dazu der laufende Zeitraum."""
    out: list[tuple[int, PeriodState]] = []
    for year in (today.year - 1, today.year):
        data = await compute.load(session, year)
        for s in await states(session, data, today):
            current = s.state == "running" and s.period.start <= today
            # Was vor der ersten Nutzung lag, gilt nicht als vergessen. Bei Kleinunternehmern ist
            # nur offen, was sie wirklich melden müssen.
            known = not data.config.inherited or year == today.year or data.small_business
            if s.state in ("open", "overdue", "changed") and known or current:
                out.append((year, s))
    return data, out


async def ec_due(session: AsyncSession, today: date) -> list[tuple[int, ec.PeriodState]]:
    """Offene Zusammenfassende Meldungen dieses und des letzten Jahres. Was im letzten Jahr vor
    der ersten festgehaltenen Meldung lag, gilt nicht als vergessen, nur das letzte Quartal."""
    out = []
    for year in (today.year - 1, today.year):
        data = await ec.load(session, year)
        for s in ec.states(data, today):
            known = year == today.year or data.filings or s.period.months[1] == 12
            if s.state in ("open", "overdue", "changed") and known:
                out.append((year, s))
    return out


# ---------- PDF und Abgabe ----------


def _rows(lines: list[LineValue]) -> list[dict[str, str]]:
    rows, section = [], None
    for ln in lines:
        if not (ln.base or ln.tax or ln.tax_kz == "83"):
            continue
        if ln.section != section:
            section = ln.section
            title = f"{section}. {SECTIONS[section]}"
            rows.append(dict.fromkeys(ROWS["lines"], "") | {"line_label": title})
        rows.append(
            {
                "line_no": str(ln.number),
                "line_label": ln.label,
                "line_kz": "/".join(x for x in (ln.base_kz, ln.tax_kz) if x),
                "line_base": f"{ln.base:,}".replace(",", ".") if ln.base else "",
                "line_tax": core_api.format_money(ln.tax) if ln.tax is not None else "",
            }
        )
    return rows


async def render_pdf(
    session: AsyncSession, settings, data: YearData, lines: list[LineValue], filing: VatFiling
) -> bytes:
    company = await core_api.company(session)
    status = []
    if filing.corrected:
        status.append("Berichtigte Voranmeldung (Kennzahl 10 = 1).")
    if filing.preliminary:
        status.append("Bei der Abgabe waren noch Prüfungen offen.")
    if filing.note:
        status.append(filing.note)
    return await core_api.render_document(
        session,
        settings,
        kind=KIND,
        values={
            "object_period": Period(filing.year, filing.period).label,
            "object_tax_number": (company.tax_number if company else None) or "",
            "object_date": core_api.format_date(filing.filed_on),
            "object_payment": core_api.format_money(filing.payment),
            "object_status": " ".join(status),
            "object_source": f"Vordruck: {data.form.source}",
        },
        rows={"lines": _rows(lines)},
        user_id=filing.created_by,
    )


async def file(
    session: AsyncSession,
    settings,
    data: YearData,
    p: Period,
    *,
    filed_on: date,
    note: str | None,
    corrected: bool,
    preliminary: bool,
    user_id: uuid.UUID | None,
) -> VatFiling:
    """Abgabe festhalten: Kennzahlen als Stand und PDF in der Dateiablage."""
    lines = compute.build_lines(data, p)
    filing = VatFiling(
        id=uuid.uuid4(),
        year=p.year,
        period=p.number,
        corrected=corrected,
        values=compute.snapshot(lines),
        payment=compute.payment(data, lines),
        preliminary=preliminary,
        filed_on=filed_on,
        note=note,
        created_by=user_id,
    )
    pdf = await render_pdf(session, settings, data, lines, filing)
    info = await core_api.save_file(
        session,
        settings,
        filename=f"UStVA-{p.year}-{p.number:02}{'-berichtigt' if corrected else ''}.pdf",
        data=pdf,
        content_type="application/pdf",
        created_by=user_id,
    )
    filing.file_id = info.id
    session.add(filing)
    await session.flush()
    return filing
