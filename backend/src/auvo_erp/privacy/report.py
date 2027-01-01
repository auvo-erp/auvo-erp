"""Auskunft nach Art. 15 DSGVO: Schreiben als PDF und alles zusammen als ZIP."""

import io
import json
import re
import uuid
import zipfile
from collections.abc import Collection, Sequence
from datetime import UTC, date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..documents.line_template import TableColumn, table_document_template
from ..documents.service import format_date, render_document
from ..files.models import StoredFile
from ..files.service import read_file, safe_filename
from ..parties.models import Party
from .models import PrivacySettings
from .service import Section, Years, years_of

KIND = "privacy_access"

PURPOSES = (
    "Zwecke und Rechtsgrundlagen: Angebote, Aufträge, Lieferungen und Rechnungen verarbeiten wir "
    "zur Erfüllung des Vertrags und für vorvertragliche Schritte (Art. 6 Abs. 1 Buchst. b DSGVO). "
    "Belege und Geschäftsbriefe bewahren wir auf, weil wir dazu gesetzlich verpflichtet sind "
    "(Buchst. c, § 147 AO, § 257 HGB). Schriftwechsel, Notizen und Aufgaben dienen der Betreuung "
    "der Geschäftsbeziehung (Buchst. f, berechtigtes Interesse)."
)
ORIGIN = (
    "Herkunft: Die Daten stammen von Ihnen selbst, aus dem Schriftwechsel, aus Bestellungen und "
    "aus Zahlungen auf unseren Konten. Automatisierte Entscheidungen einschließlich Profiling "
    "finden nicht statt."
)
RIGHTS = (
    "Ihre Rechte: Sie können die Berichtigung, Löschung oder Einschränkung der Verarbeitung "
    "verlangen, der Verarbeitung widersprechen und Ihre Daten in einem maschinenlesbaren Format "
    "erhalten (Art. 16 bis 21 DSGVO). Sie können sich außerdem bei einer Aufsichtsbehörde "
    "beschweren, zum Beispiel: {authority}."
)


def template() -> bytes:
    return table_document_template(
        "Auskunft über gespeicherte Daten",
        [("Kundennummer:", "{object_ref}"), ("Stand:", "{object_date}")],
        [
            TableColumn("Datum", "{entry_day}", "2.2cm"),
            TableColumn("Vorgang", "{entry_title}", "5.3cm"),
            TableColumn("Gespeicherte Angaben", "{entry_text}", "9cm"),
        ],
        row="entries",
        after_table=(
            "{object_purposes}",
            "{object_recipients}",
            "{object_retention}",
            "{object_origin}",
            "{object_rights}",
        ),
    )


def retention_text(limits: Years) -> str:
    return (
        f"Speicherdauer: Rechnungen und andere Buchungsbelege {limits.document} Jahre, "
        f"Geschäftsbriefe {limits.letter} Jahre, jeweils ab dem Ende des Kalenderjahres. "
        "Alles andere löschen wir, sobald es für die Geschäftsbeziehung nicht mehr gebraucht wird."
    )


def without(sections: Sequence[Section], excluded: Collection[str]) -> list[Section]:
    """Abgewählte Einträge („quelle:id“) weglassen."""
    result = []
    for source, items in sections:
        kept = [i for i in items if f"{source.key}:{i.id}" not in excluded]
        if kept:
            result.append((source, kept))
    return result


async def pdf(
    session: AsyncSession,
    settings: Settings,
    party: Party,
    sections: Sequence[Section],
    conf: PrivacySettings,
) -> bytes:
    entries = []
    for source, items in sections:
        entries.append({"entry_day": "", "entry_title": source.label.upper(), "entry_text": ""})
        entries += [
            {
                "entry_day": format_date(i.day) if i.day else "",
                "entry_title": i.title,
                "entry_text": "\n".join(f"{k}: {v}" for k, v in i.fields.items())
                + ("\n(Inhalt in der Datendatei)" if i.content else ""),
            }
            for i in items
        ]
    return await render_document(
        session,
        settings,
        kind=KIND,
        party_id=party.id,
        values={
            "object_date": format_date(date.today()),
            "object_ref": party.number,
            "object_purposes": PURPOSES,
            "object_recipients": f"Empfänger: {conf.recipients}",
            "object_retention": retention_text(await years_of(session, settings)),
            "object_origin": ORIGIN,
            "object_rights": RIGHTS.format(authority=conf.authority.rstrip(". ")),
        },
        rows={"entries": entries},
    )


def _folder(label: str) -> str:
    return re.sub(r"[^\w\- äöüÄÖÜß]", "", label).strip() or "Dateien"


async def archive(
    session: AsyncSession,
    settings: Settings,
    party: Party,
    sections: Sequence[Section],
    letter: bytes,
) -> bytes:
    """ZIP: Schreiben, alle Angaben als JSON und die Dateien (Belege, Anhänge)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Auskunft.pdf", letter)
        data = []
        names: set[str] = set()
        paths: dict[uuid.UUID, str] = {}
        for source, items in sections:
            out = []
            for i in items:
                files = []
                for f in i.files:
                    if f.id not in paths:
                        stored = await session.get(StoredFile, f.id)
                        if stored is None:
                            continue
                        path = f"Dateien/{_folder(source.label)}/{safe_filename(f.filename)}"
                        if path in names:
                            stem, dot, ext = path.rpartition(".")
                            path = f"{stem or ext} ({str(f.id)[:8]}){dot and stem and '.' + ext}"
                        names.add(path)
                        paths[f.id] = path
                        z.writestr(path, await read_file(session, settings, stored))
                    files.append(paths[f.id])
                out.append(
                    {
                        "titel": i.title,
                        "datum": i.day.isoformat() if i.day else None,
                        "angaben": i.fields,
                        "inhalt": i.content,
                        "dateien": files,
                    }
                )
            data.append({"bereich": source.label, "eintraege": out})
        z.writestr(
            "daten.json",
            json.dumps(
                {
                    "kundennummer": party.number,
                    "stand": datetime.now(UTC).isoformat(timespec="seconds"),
                    "bereiche": data,
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
    return buffer.getvalue()
