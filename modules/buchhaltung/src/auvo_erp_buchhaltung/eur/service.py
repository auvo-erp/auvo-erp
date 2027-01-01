"""Ausgabe der EÜR: PDF (Belegart „eur.bericht“), CSV, Abschluss und Abweichung davon."""

import csv
import io
import uuid
from datetime import date, datetime
from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..anlagen import service as anlagen
from .compute import SOURCES, UNASSIGNED, Report, money
from .forms import SECTIONS
from .models import EurClosing

KIND = "buchhaltung.bericht"

HEAD = [
    ("Steuerjahr:", "{object_year}"),
    ("Zeitraum:", "{object_period}"),
    ("Stand:", "{object_date}"),
]
COLUMNS = [
    core_api.TableColumn("Zeile", "{line_no}", "1.2cm"),
    core_api.TableColumn("Bezeichnung", "{line_label}", "10.1cm"),
    core_api.TableColumn("Betrag", "{line_value}", "2.6cm", right=True),
    core_api.TableColumn("nicht abziehbar", "{line_nabz}", "2.6cm", right=True),
]
VARIABLES = {
    "object_year": "Steuerjahr",
    "object_period": "Zeitraum (z. B. 01.01.2026 – 31.12.2026)",
    "object_date": "Stand (Datum der Erstellung)",
    "object_profit": "Steuerpflichtiger Gewinn/Verlust",
    "object_status": "Status (vorläufig, abgeschlossen am …)",
    "object_checks": "Offene Prüfungen (mehrzeilig)",
    "object_source": "Quelle des Formulars",
}
ROWS = {
    "lines": {
        "line_no": "Zeile des Vordrucks (leer bei Überschriften)",
        "line_label": "Bezeichnung",
        "line_value": "Betrag (bei zweispaltigen Zeilen abziehbar)",
        "line_nabz": "Nicht abziehbar (nur zweispaltige Zeilen)",
    }
}


def template() -> bytes:
    """Mitgelieferte Vorlage: Tabelle der Zeilen, Gewinn, Status und offene Prüfungen."""
    return core_api.table_document_template(
        "Anlage EÜR {object_year}",
        HEAD,
        COLUMNS,
        row="lines",
        totals=[("Steuerpflichtiger Gewinn/Verlust", "{object_profit} €")],
        recipient=(),
        after_table=("{object_status}", "{object_checks}", "{object_source}"),
    )


def period(report: Report) -> str:
    return f"{core_api.format_date(report.date_from)} – {core_api.format_date(report.date_to)}"


def _rows(report: Report, assets: list[anlagen.AveuerLine]) -> list[dict[str, str]]:
    """Zeilen mit Betrag oder Summen, Überschrift je Abschnitt; danach die Anlage AVEÜR."""
    rows, section = [], None
    for ln in report.lines:
        if not (ln.total or ln.abz or ln.nabz):
            continue
        if ln.section != section:
            section = ln.section
            rows.append(
                {"line_no": "", "line_label": SECTIONS[section], "line_value": "", "line_nabz": ""}
            )
        rows.append(
            {
                "line_no": str(ln.number),
                "line_label": ln.label,
                "line_value": core_api.format_money(ln.abz),
                "line_nabz": core_api.format_money(ln.nabz) if ln.twocol and ln.nabz else "",
            }
        )
    group = None
    for av in assets:
        if not av.value:
            continue
        if av.group != group:
            group = av.group
            title = f"Anlage AVEÜR – {group}"
            rows.append({"line_no": "", "line_label": title, "line_value": "", "line_nabz": ""})
        rows.append(
            {
                "line_no": str(av.number or ""),
                "line_label": av.label,
                "line_value": core_api.format_money(av.value),
                "line_nabz": "",
            }
        )
    return rows


def status_text(report: Report, closing: EurClosing | None = None) -> str:
    if closing is not None:
        when = core_api.format_date(closing.closed_at)
        text = f"Abgeschlossen am {when}."
    elif report.preliminary:
        text = "Vorläufig: Es sind noch Prüfungen offen."
    else:
        text = "Alle Prüfungen ohne Fehler."
    if not report.full_year:
        text += " Zwischenstand ohne Jahreswerte von Hand."
    return text


async def render_pdf(
    session: AsyncSession,
    settings,
    report: Report,
    *,
    user_id: uuid.UUID | None = None,
    closing: EurClosing | None = None,
) -> bytes:
    failed = [c for c in report.checks if not c.ok]
    checks = "\n".join(
        f"{'Fehler' if c.level == 'error' else 'Hinweis'} {c.id}: {c.title}" for c in failed
    )
    assets = (
        anlagen.aveuer(report.form, await anlagen.values(session, report.year))
        if report.full_year
        else []
    )
    return await core_api.render_document(
        session,
        settings,
        kind=KIND,
        values={
            "object_year": str(report.year),
            "object_period": period(report),
            "object_date": core_api.format_date(closing.closed_at if closing else date.today()),
            "object_profit": core_api.format_money(report.profit),
            "object_status": status_text(report, closing),
            "object_checks": checks,
            "object_source": f"Formular: {report.form.source}",
        },
        rows={"lines": _rows(report, assets)},
        user_id=user_id,
    )


def _num(v: Decimal) -> str:
    return str(v).replace(".", ",")


def lines_csv(report: Report) -> str:
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(["Zeile", "Bezeichnung", "Betrag", "nicht abziehbar", "Summe"])
    for ln in report.lines:
        w.writerow([ln.number, ln.label, _num(ln.abz), _num(ln.nabz), "ja" if ln.total else ""])
    return out.getvalue()


def flows_csv(report: Report, labels: dict[str, str]) -> str:
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(
        ["Datum", "Zeile", "Code", "Bezeichnung", "Betrag", "Quelle", "Beleg", "Konto", "Text"]
    )
    for f in report.flows:
        c = report.form.codes.get(f.code)
        w.writerow(
            [
                core_api.format_date(f.date) if f.date else "",
                c.line if c and c.line else "",
                f.code,
                labels.get(f.code) or UNASSIGNED.get(f.code, f.code),
                _num(f.amount),
                SOURCES[f.source],
                core_api.csv_text(f.ref),
                f.account or "",
                core_api.csv_text(" – ".join(x for x in (f.text, f.note) if x)),
            ]
        )
    return out.getvalue()


# ---------- Abschluss ----------


async def latest_closing(session: AsyncSession, year: int) -> EurClosing | None:
    return await session.scalar(
        select(EurClosing)
        .where(EurClosing.year == year)
        .order_by(EurClosing.closed_at.desc())
        .limit(1)
    )


def deviations(report: Report, closing: EurClosing) -> list[str]:
    """Zeilen, die heute anders sind als beim Abschluss."""
    now = report.snapshot()
    out = []
    for number in sorted({*now, *closing.lines}, key=int):
        old = closing.lines.get(number, ["0.00", "0.00"])
        new = now.get(number, ["0.00", "0.00"])
        if [Decimal(x) for x in old] != [Decimal(x) for x in new]:
            out.append(
                f"Zeile {number}: abgeschlossen {money(Decimal(old[0]))}, "
                f"heute {money(Decimal(new[0]))}"
                + (
                    f" (nicht abziehbar {money(Decimal(old[1]))} → {money(Decimal(new[1]))})"
                    if old[1] != new[1]
                    else ""
                )
            )
    return out


async def close(
    session: AsyncSession,
    settings,
    report: Report,
    *,
    user_id: uuid.UUID | None,
    note: str | None,
) -> EurClosing:
    """Abschluss anlegen: PDF mit Datum in der Dateiablage, Zeilen als Stand."""
    closing = EurClosing(
        id=uuid.uuid4(),
        year=report.year,
        form_year=report.form.year,
        lines=report.snapshot(),
        profit=report.profit,
        preliminary=report.preliminary,
        note=note,
        closed_by=user_id,
        closed_at=datetime.now().astimezone(),
    )
    pdf = await render_pdf(session, settings, report, user_id=user_id, closing=closing)
    stamp = closing.closed_at.strftime("%Y-%m-%d")
    info = await core_api.save_file(
        session,
        settings,
        filename=f"EUeR-{report.year}-abgeschlossen-{stamp}.pdf",
        data=pdf,
        content_type="application/pdf",
        created_by=user_id,
    )
    closing.file_id = info.id
    session.add(closing)
    await session.flush()
    return closing
