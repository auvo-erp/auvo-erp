"""Verarbeitungsverzeichnis nach Art. 30 DSGVO als Entwurf und Übersicht der Fristen (seit 0.71).

Der Kern und jedes aktive Modul melden ihre Tätigkeiten an (`ctx.add_processing`). Was das ERP
nicht wissen kann, steht als „bitte ergänzen“ im Entwurf."""

import re
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..documents.line_template import TableColumn, table_document_template
from ..documents.service import format_date, get_company, render_document
from ..modules.settings import SETTINGS
from ..modules.tenant import active_modules
from .service import Years, settings_of, years_of
from .sources import PROCESSINGS, Processing

KIND = "privacy_register"

CONTRACT = "Vertrag und vorvertragliche Schritte (Art. 6 Abs. 1 Buchst. b DSGVO)"
DUTY = "gesetzliche Pflicht (Art. 6 Abs. 1 Buchst. c DSGVO)"
INTEREST = "berechtigtes Interesse (Art. 6 Abs. 1 Buchst. f DSGVO)"

MEASURES = (
    "Technische und organisatorische Maßnahmen im ERP: persönliche Konten mit Rollen und Rechten, "
    "Zwei-Faktor-Anmeldung für heikle Rechte, Passwörter nur als Hash, Zugangsdaten zu Diensten "
    "verschlüsselt gespeichert, Trennung der Mandanten in der Datenbank, unveränderbares "
    "Protokoll über Änderungen, Aufräumen nach Fristen, Sperre statt Löschung bei "
    "Aufbewahrungspflicht. Bitte ergänzen: Verschlüsselung der Übertragung und der Datenträger, "
    "Datensicherung, Zutritt zu Büro und Server."
)

for _p in (
    Processing(
        "core.customers",
        "Kunden, Interessenten und Lieferanten verwalten",
        purpose="Geschäftsbeziehungen anbahnen und pflegen",
        persons="Kunden, Interessenten, Lieferanten und ihre Ansprechpartner",
        data="Name, Anschrift, Kontaktdaten, Steuernummern, Bankverbindung, Notizen",
        legal=f"{CONTRACT}; {INTEREST}",
        recipients="keine regelmäßigen",
        retention="Kontakte ohne Auftrag {contact} Jahre nach dem letzten Kontakt; sonst bis zum "
        "Ende der Aufbewahrung der Belege",
        order=0,
    ),
    Processing(
        "core.letters",
        "Briefe und E-Mails versenden",
        purpose="Schriftwechsel zu Angeboten, Aufträgen und Rechnungen",
        persons="Kunden, Interessenten, Lieferanten und ihre Ansprechpartner",
        data="Name, Anschrift, E-Mail-Adresse, Inhalt und Anhänge",
        legal=f"{CONTRACT}; {DUTY}",
        recipients="Mailanbieter, Postdienst",
        retention="{letter} Jahre ab Ende des Kalenderjahres",
        order=80,
    ),
    Processing(
        "core.users",
        "Benutzerkonten und Protokoll",
        purpose="Zugriff steuern, Änderungen nachvollziehen, Missbrauch erkennen",
        persons="Benutzer des ERP",
        data="Name, E-Mail-Adresse, Rechte, Anmeldungen mit IP-Adresse, Änderungen",
        legal=f"{INTEREST}; {DUTY}",
        recipients="keine",
        retention="Anmeldungen {login} Monate, Änderungen {change} Jahre",
        order=90,
    ),
):
    PROCESSINGS[_p.key] = _p


def template() -> bytes:
    return table_document_template(
        "Verzeichnis von Verarbeitungstätigkeiten (Entwurf)",
        [("Stand:", "{object_date}")],
        [
            TableColumn("Angabe", "{entry_label}", "4cm"),
            TableColumn("Inhalt", "{entry_text}", "12.5cm"),
        ],
        row="entries",
        recipient=("Verzeichnis nach Art. 30 Abs. 1 DSGVO",),
        letter=False,
        after_table=(
            "{object_responsible}",
            "{object_measures}",
            "{object_transfer}",
            "{object_notes}",
        ),
    )


def _singular(text: str) -> str:
    return re.sub(r"\b1 (Jahr|Monat)e\b", r"1 \1", text)


def _names(settings: Settings, limits: Years) -> dict[str, int]:
    return {
        "document": limits.document,
        "letter": limits.letter,
        "contact": limits.contact,
        "login": settings.audit_login_months,
        "change": settings.audit_change_years,
    }


async def activities(session: AsyncSession) -> list[Processing]:
    active = await active_modules(session)
    return sorted(
        (p for p in PROCESSINGS.values() if p.module is None or p.module in active),
        key=lambda p: (p.order, p.key),
    )


async def document(session: AsyncSession, settings: Settings, *, pdf: bool) -> bytes:
    conf, _ = await settings_of(session)
    names = _names(settings, await years_of(session, settings))
    entries = []
    for n, p in enumerate(await activities(session), 1):
        entries.append({"entry_label": f"TÄTIGKEIT {n}", "entry_text": p.title.upper()})
        entries += [
            {"entry_label": label, "entry_text": text}
            for label, text in (
                ("Zweck", p.purpose),
                ("Betroffene", p.persons),
                ("Daten", p.data),
                ("Rechtsgrundlage", p.legal),
                ("Empfänger", p.recipients),
                ("Löschfrist", _singular(p.retention.format(**names))),
            )
        ]
    c = await get_company(session)
    parts = (
        [c.company_name, c.managers, c.street, f"{c.postal_code or ''} {c.city or ''}".strip()]
        + [c.phone, c.email]
        if c
        else []
    )
    who = ", ".join(x for x in parts if x) or "bitte ergänzen"
    return await render_document(
        session,
        settings,
        kind=KIND,
        pdf=pdf,
        values={
            "object_date": format_date(date.today()),
            "object_responsible": f"Verantwortlich: {who}. Datenschutzbeauftragte Person: bitte "
            "ergänzen oder „keine, nicht erforderlich“.",
            "object_measures": MEASURES,
            "object_transfer": f"Empfänger insgesamt: {conf.recipients} Übermittlung in Länder "
            "außerhalb der EU: bitte ergänzen oder „keine“.",
            "object_notes": f"Ergänzungen: {conf.register_notes}" if conf.register_notes else "",
        },
        rows={"entries": entries},
    )


async def automatic(session: AsyncSession, settings: Settings) -> list[tuple[str, str]]:
    """Fristen, die das tägliche Aufräumen ohne Freigabe einhält."""
    from ..core_api import module_settings

    limits = await years_of(session, settings)
    rows = [
        ("Gesendete E-Mails und Briefe", f"{limits.letter} Jahre"),
        ("E-Mails an Benutzer", f"{settings.mail_internal_months} Monate"),
        ("Protokoll: Anmeldungen", f"{settings.audit_login_months} Monate"),
        ("Protokoll: Änderungen", f"{settings.audit_change_years} Jahre"),
    ]
    active = await active_modules(session)
    for module, definition in sorted(SETTINGS.items()):
        if module not in active:
            continue
        fields = [k for k in definition.model.model_fields if k.startswith("retention_years")]
        if not fields:
            continue
        values = await module_settings(session, settings, definition.model)
        label = module.capitalize()
        for key in fields:
            title = (definition.model.model_fields[key].title or key).replace(" (Jahre)", "")
            rows.append((f"{label}: {title}", f"{getattr(values, key)} Jahre"))
    return [(label, _singular(text)) for label, text in rows]
