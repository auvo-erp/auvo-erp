"""Mail-Vorlagen: mitgelieferte Standardtexte, Platzhalter, sicheres Rendern.

Vorlagen sind Jinja2 in einer Sandbox (kein Zugriff auf Python-Interna) mit strengen
Platzhaltern: ein unbekannter Platzhalter ist ein Fehler, kein leerer Text.
Aus dem Text wird ein einfaches HTML erzeugt (ohne externe Bilder, ohne Tracking).
"""

import html
import re
from dataclasses import dataclass, field

from jinja2 import StrictUndefined, TemplateError
from jinja2.sandbox import SandboxedEnvironment

_env = SandboxedEnvironment(
    undefined=StrictUndefined, autoescape=False, keep_trailing_newline=False
)

# Platzhalter, die jede Vorlage kennt
COMMON_VARS = {
    "tenant_name": "Name des Mandanten (Firma)",
    "public_url": "Adresse von AuVo ERP",
}


@dataclass(frozen=True)
class TemplateDef:
    key: str
    label: str
    description: str
    purpose: str  # Mailkonto: system, general, invoice …
    kind: str  # internal | external
    subject: str
    body: str
    variables: dict[str, str] = field(default_factory=dict)
    # Beispielwerte für Vorschau und Prüfung beim Speichern
    sample: dict[str, str] = field(default_factory=dict)


TEMPLATES: dict[str, TemplateDef] = {}


def register_template(t: TemplateDef) -> None:
    """Vorlage anmelden (Kern; Module später über ModuleContext)."""
    TEMPLATES[t.key] = t


register_template(
    TemplateDef(
        key="user_invite",
        label="Einladung",
        description="Neuer Benutzer bekommt einen Link, um seinen Zugang einzurichten.",
        purpose="system",
        kind="internal",
        subject="Einladung zu AuVo ERP – {{ tenant_name }}",
        body=(
            "Hallo {{ user_name }},\n\n"
            "{{ inviter_name }} hat dich zu AuVo ERP von {{ tenant_name }} eingeladen.\n\n"
            "Über diesen Link legst du dein Passwort fest:\n{{ link }}\n\n"
            "Der Link gilt bis {{ valid_until }} und nur einmal. Falls du diese Einladung "
            "nicht erwartet hast, kannst du diese Mail ignorieren."
        ),
        variables={
            "user_name": "Name des eingeladenen Benutzers",
            "inviter_name": "Wer eingeladen hat",
            "link": "Einmal-Link zum Einrichten",
            "valid_until": "Gültig bis (Datum und Uhrzeit)",
        },
        sample={
            "user_name": "Max Muster",
            "inviter_name": "Erika Beispiel",
            "link": "https://erp.example.com/aktivieren#beispiel",
            "valid_until": "11.12.2026, 10:00",
        },
    )
)
register_template(
    TemplateDef(
        key="tenant_invite",
        label="Einladung (bestehendes Konto)",
        description=(
            "Ein bestehendes Konto wird zu einem weiteren Mandanten eingeladen und muss "
            "die Einladung nach der Anmeldung annehmen."
        ),
        purpose="system",
        kind="internal",
        subject="Einladung zu {{ tenant_name }} in AuVo ERP",
        body=(
            "Hallo {{ user_name }},\n\n"
            "{{ inviter_name }} hat dich eingeladen, auch bei {{ tenant_name }} in AuVo ERP "
            "mitzuarbeiten.\n\n"
            "Melde dich wie gewohnt an und nimm die Einladung unter „Mein Konto“ an:\n"
            "{{ link }}\n\n"
            "Die Einladung gilt bis {{ valid_until }}. Erwartest du sie nicht, lehne sie dort "
            "ab oder ignoriere diese Mail."
        ),
        variables={
            "user_name": "Name des Benutzers",
            "inviter_name": "Wer eingeladen hat",
            "link": "Adresse von „Mein Konto“",
            "valid_until": "Gültig bis (Datum und Uhrzeit)",
        },
        sample={
            "user_name": "Max Muster",
            "inviter_name": "Erika Beispiel",
            "link": "https://erp.example.com/konto",
            "valid_until": "18.12.2026, 10:00",
        },
    )
)
register_template(
    TemplateDef(
        key="password_reset",
        label="Neues Passwort",
        description="Link zum Festlegen eines neuen Passworts („Passwort vergessen“).",
        purpose="system",
        kind="internal",
        subject="Neues Passwort für AuVo ERP",
        body=(
            "Hallo {{ user_name }},\n\n"
            "für dein Konto bei AuVo ERP wurde ein neues Passwort angefordert.\n\n"
            "Über diesen Link legst du es fest:\n{{ link }}\n\n"
            "Der Link gilt bis {{ valid_until }} und nur einmal. Hast du das nicht "
            "angefordert, ignoriere diese Mail; dein bisheriges Passwort bleibt gültig."
        ),
        variables={
            "user_name": "Name des Benutzers",
            "link": "Einmal-Link",
            "valid_until": "Gültig bis (Datum und Uhrzeit)",
        },
        sample={
            "user_name": "Max Muster",
            "link": "https://erp.example.com/aktivieren#beispiel",
            "valid_until": "11.12.2026, 10:00",
        },
    )
)
register_template(
    TemplateDef(
        key="notice_security",
        label="Sicherheitshinweis",
        description=(
            "Hinweis an den Benutzer bei Änderungen an seinem Zugang: Passwort geändert, "
            "Zwei-Faktor geändert, Rollen geändert."
        ),
        purpose="system",
        kind="internal",
        subject="AuVo ERP: {{ change }}",
        body=(
            "Hallo {{ user_name }},\n\n"
            "an deinem Zugang zu AuVo ERP ({{ tenant_name }}) wurde etwas geändert:\n\n"
            "{{ change }}\n{{ details }}\n\n"
            "Zeitpunkt: {{ time }}\n\n"
            "Warst du das nicht oder hast du das nicht erwartet, melde dich bitte sofort "
            "bei der Verwaltung."
        ),
        variables={
            "user_name": "Name des Benutzers",
            "change": "Was geändert wurde",
            "details": "Einzelheiten (kann leer sein)",
            "time": "Zeitpunkt",
        },
        sample={
            "user_name": "Max Muster",
            "change": "Passwort geändert",
            "details": "Andere Geräte wurden abgemeldet.",
            "time": "04.12.2026, 10:00",
        },
    )
)


def _context(t: TemplateDef, values: dict) -> dict:
    return {**{k: "" for k in t.variables}, **values}


def render(subject: str, body: str, values: dict) -> tuple[str, str]:
    """Betreff und Text rendern. Wirft TemplateError bei Fehlern in der Vorlage."""
    rendered_subject = " ".join(_env.from_string(subject).render(values).split())
    rendered_body = _env.from_string(body).render(values).strip()
    return rendered_subject, rendered_body


def check(t: TemplateDef, subject: str, body: str) -> dict[str, str]:
    """Vorlage mit Beispielwerten prüfen. Liefert Fehler je Feld (leer = in Ordnung)."""
    values = {"tenant_name": "Muster GmbH", "public_url": "https://erp.example.com"}
    values |= _context(t, t.sample)
    errors: dict[str, str] = {}
    for name, source in (("subject", subject), ("body", body)):
        try:
            _env.from_string(source).render(values)
        except TemplateError as exc:
            errors[name] = f"Fehler in der Vorlage: {exc.message or exc}"
    return errors


_URL = re.compile(r"https?://[^\s<>\"]+")


def text_to_html(text: str) -> str:
    """Einfaches HTML aus Text: Absätze, Zeilenumbrüche, anklickbare Links."""

    def para(block: str) -> str:
        escaped = html.escape(block)
        linked = _URL.sub(lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>', escaped)
        return "<p>" + linked.replace("\n", "<br>\n") + "</p>"

    blocks = [b for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]
    body = "\n".join(para(b) for b in blocks)
    return (
        '<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"></head>'
        '<body style="font-family: Arial, Helvetica, sans-serif; font-size: 14px; '
        f'line-height: 1.5; color: #222;">\n{body}\n</body></html>'
    )


def with_signature(text: str, signature: str | None) -> str:
    if signature and signature.strip():
        return f"{text.rstrip()}\n\n-- \n{signature.strip()}"
    return text
