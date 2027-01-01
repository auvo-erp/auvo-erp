"""Rechtekatalog: Rechte des Kerns und der aktiven Module, Prüfung mit Platzhaltern.

Rechte sind Schlüssel im Code (`<bereich>.<aktion>`), Rollen sind Daten. Eine Rolle kann
neben einzelnen Rechten auch Muster enthalten:
  "*"          alle Rechte (Administrator)
  "<bereich>.*" alle Rechte eines Bereichs bzw. Moduls, auch künftige
  "*.read"     alle Leserechte, auch künftiger Module
"""

from collections.abc import Iterable
from dataclasses import dataclass

ALL = "*"
ALL_READ = "*.read"

# Modul-IDs, die als Rechte-Präfix dem Kern vorbehalten sind
RESERVED_PREFIXES = frozenset(
    {
        "access",
        "audit",
        "auth",
        "core",
        "fields",
        "mail",
        "parties",
        "privacy",
        "roles",
        "settings",
        "system",
        "tenants",
        "users",
    }
)


@dataclass(frozen=True)
class PermissionDef:
    key: str
    label: str
    group: str  # Überschrift im Rollen-Editor
    module: str = "core"
    description: str = ""


CORE_PERMISSIONS: tuple[PermissionDef, ...] = (
    PermissionDef("parties.read", "Kunden und Lieferanten ansehen", "Kunden & Lieferanten"),
    PermissionDef(
        "parties.write",
        "Kunden anlegen und bearbeiten",
        "Kunden & Lieferanten",
        description="inklusive Ansprechpartner, Adressen und eigener Felder",
    ),
    PermissionDef(
        "parties.mail",
        "Mails an Kunden senden",
        "Kunden & Lieferanten",
        description="aus der Kundenakte, mit Anhängen; lesen dürfen alle mit Leserecht",
    ),
    PermissionDef(
        "parties.letter",
        "Briefe an Kunden schreiben",
        "Kunden & Lieferanten",
        description="aus der Kundenakte als PDF ablegen; lesen dürfen alle mit Leserecht",
    ),
    PermissionDef(
        "parties.archive", "Kunden archivieren und wiederherstellen", "Kunden & Lieferanten"
    ),
    PermissionDef("fields.manage", "Eigene Felder verwalten", "System"),
    PermissionDef("users.manage", "Benutzer einladen, sperren und Rollen zuweisen", "System"),
    PermissionDef("roles.manage", "Rollen und Gruppen verwalten", "System"),
    PermissionDef("system.modules", "Module ansehen", "System"),
    PermissionDef(
        "system.modules.manage",
        "Module aktivieren und deaktivieren",
        "System",
        description="je Mandant, samt abhängiger Module; Einstellungen der Module",
    ),
    PermissionDef(
        "system.import",
        "Daten importieren",
        "System",
        description="Kunden, Lieferanten, Artikel aus CSV und Excel; braucht zusätzlich das "
        "Schreibrecht des Bereichs",
    ),
    PermissionDef(
        "settings.manage",
        "Firmendaten und Nummernkreise verwalten",
        "System",
        description="Nummernformate und Startwerte, Firmendaten, Dokument- und Briefvorlagen",
    ),
    PermissionDef(
        "mail.manage",
        "E-Mail-Konten und Vorlagen verwalten",
        "System",
        description="inklusive Postausgang mit Inhalt aller gesendeten Mails",
    ),
    # Bewusst nicht ".read": „Alle Leserechte“ soll das Protokoll nicht einschließen
    PermissionDef(
        "audit.view",
        "Protokoll ansehen",
        "System",
        description="Anmeldungen und Änderungen aller Benutzer (personenbezogen)",
    ),
    PermissionDef(
        "privacy.manage",
        "Auskunft geben, Kunden löschen und sperren",
        "System",
        description="sieht dabei alle gespeicherten Daten eines Kunden, auch aus Modulen ohne "
        "eigenes Leserecht",
    ),
    PermissionDef(
        "privacy.locked",
        "Gesperrte Kunden ansehen",
        "System",
        description="Kunden, die nur noch wegen einer Aufbewahrungspflicht gespeichert sind",
    ),
)


def matches(grant: str, permission: str) -> bool:
    if grant == ALL or grant == permission:
        return True
    if grant.endswith(".*"):
        return permission.startswith(grant[:-1])
    if grant.startswith("*."):
        return permission.endswith(grant[1:])
    return False


def has_permission(grants: Iterable[str], permission: str) -> bool:
    return any(matches(g, permission) for g in grants)


def may_grant(own: Iterable[str], grant: str) -> bool:
    """Ist `grant` durch die eigenen Rechte gedeckt? Muster nur, wenn man sie selbst hat."""
    own = set(own)
    if ALL in own or grant in own:
        return True
    return not is_pattern(grant) and has_permission(own, grant)


def is_pattern(grant: str) -> bool:
    return "*" in grant


def valid_grant(grant: str, known: Iterable[str]) -> bool:
    """Gültig sind bekannte Rechte und Muster, die zu einem Bereich passen."""
    known = set(known)
    if grant in (ALL, ALL_READ) or grant in known:
        return True
    if grant.endswith(".*"):
        prefix = grant[:-1]
        return any(k.startswith(prefix) for k in known)
    return False
