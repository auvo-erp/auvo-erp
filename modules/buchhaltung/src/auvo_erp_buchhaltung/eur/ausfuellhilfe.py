"""Ausfüllhilfe für Mein ELSTER (seit 0.64): die Zeilen der Anlagen EÜR und AVEÜR in der
Reihenfolge des Vordrucks, zum Abschreiben. Übertragen wird nichts.

Hinweise nach der Anleitung zur Anlage EÜR 2026 (BMF, 01.09.2026).
"""

from decimal import Decimal

from auvo_erp import core_api
from sqlalchemy.ext.asyncio import AsyncSession

from ..anlagen import service as anlagen
from .compute import Report
from .forms import SECTIONS
from .schemas import HelpLine, HelpOut, HelpSection


def plain(value: Decimal) -> str:
    """Betrag zum Einfügen: Komma, ohne Tausenderpunkt und Währung."""
    return str(value).replace(".", ",")


async def build(session: AsyncSession, report: Report) -> HelpOut:
    company = await core_api.company(session)
    general = [
        HelpLine(
            number=3,
            label="(Betriebs-)Steuernummer",
            value=(company.tax_number if company else None) or None,
            hint=None if company and company.tax_number else "Fehlt unter System → Firmendaten",
        ),
        HelpLine(number=5, label="Wirtschafts-Identifikationsnummer", hint="Falls zugeteilt"),
        HelpLine(number=6, label="Art des Betriebs", hint="Schwerpunkt, z. B. „Tischlerei“"),
        HelpLine(number=7, label="Rechtsform des Betriebs", hint="z. B. Einzelgewerbetreibender"),
        HelpLine(
            number=8,
            label="Einkunftsart",
            value="2",
            hint="2 = Gewerbebetrieb, 3 = selbständige Arbeit (freie Berufe)",
        ),
        HelpLine(number=9, label="Betriebsinhaber", value="1", hint="1 = steuerpflichtige Person"),
        HelpLine(
            number=11,
            label="Grundstücke entnommen oder veräußert?",
            value="2",
            hint="2 = Nein. Pflichtangabe",
        ),
    ]
    sections = [HelpSection(form="EÜR", title="Allgemeine Angaben", lines=general)]
    titles: dict[str, HelpSection] = {}
    for ln in report.lines:
        private = ln.section == "P"
        if not (ln.abz or ln.nabz or private or ln.number in (23, 76, 98)):
            continue
        if ln.section not in titles:
            titles[ln.section] = HelpSection(form="EÜR", title=SECTIONS[ln.section], lines=[])
            sections.append(titles[ln.section])
        titles[ln.section].lines.append(
            HelpLine(
                number=ln.number,
                label=ln.label,
                value=plain(ln.abz) if ln.abz or not ln.twocol else None,
                nabz=plain(ln.nabz) if ln.nabz else None,
                computed=ln.total,
                hint=(
                    "Hier zählt nur, was in AuVo auf Privatkonten gebucht ist. Ohne eigenes "
                    "Geschäftskonto gelten laut Anleitung alle "
                    + (
                        "Betriebseinnahmen auch als Entnahmen."
                        if ln.number == 107
                        else "Betriebsausgaben auch als Einlagen."
                    )
                    if private
                    else None
                ),
            )
        )
    group: HelpSection | None = None
    for av in anlagen.aveuer(report.form, await anlagen.values(session, report.year)):
        if group is None or group.title != av.group:
            group = HelpSection(form="AVEÜR", title=av.group, lines=[])
            sections.append(group)
        if av.value:
            group.lines.append(
                HelpLine(
                    number=av.number,
                    label=av.label,
                    value=plain(av.value),
                    computed=av.label.startswith("Summe Buchwerte am Ende")
                    or av.group.startswith("Summe"),
                )
            )
        if av.group.endswith("Kfz") and av.label.startswith("Summe Buchwerte am Ende"):
            group.lines.append(
                HelpLine(
                    number=47,
                    label="Elektro- oder extern aufladbares Hybridfahrzeug vorhanden?",
                    hint="1 = Ja, 2 = Nein",
                )
            )
    return HelpOut(
        year=report.year,
        form_year=report.form.year,
        form_source=report.form.source,
        small_business=report.small_business,
        preliminary=report.preliminary,
        open_checks=[c.title for c in report.checks if not c.ok],
        sections=[s for s in sections if s.lines],
    )
