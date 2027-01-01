"""Lesen aus Dolibarr: Tabellen als Listen von Zeilen (dict), Original-PDFs aus dem Dokumentordner.

Die Quelle liefert Rohdaten mit den Spaltennamen von Dolibarr; die Umwandlung steht in
`mapping.py`. So lässt sich die Quelle in Tests mit `MemorySource` nachbilden, ohne MariaDB.

Zugriff nur lesend: eigener Datenbankbenutzer mit SELECT-Rechten, dazu
`SET SESSION TRANSACTION READ ONLY`. Die Adresse enthält ein Passwort und erscheint nie in
Meldungen (`SourceError` nennt nur, was schiefging).
"""

import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import unquote, urlsplit

# Tabellen, die gelesen werden (ohne Präfix); nur diese sind erlaubt
TABLES = (
    "const",
    "c_country",
    "c_typent",
    "c_payment_term",
    "c_paiement",
    "c_units",
    "societe",
    "societe_extrafields",
    "societe_rib",
    "socpeople",
    "socpeople_extrafields",
    "extrafields",
    "product",
    "categorie",
    "categorie_product",
    "product_attribute",
    "product_attribute_value",
    "product_attribute_combination",
    "product_attribute_combination2val",
    "facture",
    "facturedet",
    "paiement",
    "paiement_facture",
    "societe_remise_except",
)
# Tabellen mit Spalte `entity` (Dolibarr-Mandant)
WITH_ENTITY = {
    "const",
    "societe",
    "socpeople",
    "extrafields",
    "product",
    "categorie",
    "product_attribute",
    "product_attribute_combination",
    "facture",
    "paiement",
    "societe_remise_except",
}
_NAME = re.compile(r"^[A-Za-z0-9_]*$")
_COLUMN = re.compile(r"^[a-z_][a-z0-9_]*$")
# Ordnernamen von Belegen: Dolibarr verwendet die Belegnummer (ohne Schrägstriche)
_SAFE_REF = re.compile(r"^[A-Za-z0-9_\-()]+$")


class SourceError(Exception):
    """Dolibarr nicht erreichbar oder nicht lesbar; Meldung auf Deutsch, ohne Zugangsdaten."""


class Source(Protocol):
    def rows(
        self, table: str, where: Mapping[str, Iterable[Any]] | None = None
    ) -> list[dict[str, Any]]:
        """Alle Zeilen einer Tabelle, optional gefiltert (Spalte IN Werte)."""
        ...

    def pdf(self, ref: str) -> bytes | None:
        """Original-PDF eines Kundenbelegs (documents/facture/<ref>/<ref>.pdf) oder None."""
        ...

    documents_denied: bool

    def documents_configured(self) -> bool: ...

    def close(self) -> None: ...


def _check(table: str, where: Mapping[str, Iterable[Any]] | None) -> None:
    if table not in TABLES:
        raise SourceError(f"Tabelle {table} wird nicht gelesen")
    for col in where or {}:
        if not _COLUMN.match(col):
            raise SourceError(f"Ungültige Spalte {col}")


class _PdfFolder:
    def __init__(self, documents: Path | None):
        # Angegeben werden darf der Ordner „documents“ oder gleich „documents/facture“
        self.folder: Path | None = None
        # Ordner angegeben, aber für den Dienst gesperrt (im Betrieb z. B. alles unter /home)
        self.documents_denied = False
        if documents is not None:
            try:
                documents = documents.expanduser()
                facture = documents / "facture"
                self.folder = facture if facture.is_dir() else documents
                if self.folder.is_dir():
                    next(self.folder.iterdir(), None)
            except (OSError, RuntimeError):
                self.folder = None
                self.documents_denied = True

    def documents_configured(self) -> bool:
        return self.folder is not None and self.folder.is_dir()

    def pdf(self, ref: str) -> bytes | None:
        if self.folder is None or not _SAFE_REF.match(ref):
            return None
        path = self.folder / ref / f"{ref}.pdf"
        try:
            return path.read_bytes() if path.is_file() else None
        except OSError:
            raise SourceError(f"PDF zu {ref} ist für den Dienst nicht lesbar") from None


class MariaDbSource(_PdfFolder):
    """Verbindung zur Dolibarr-Datenbank (MariaDB/MySQL) über PyMySQL."""

    def __init__(self, url: str, *, documents: Path | None, prefix: str, entity: int):
        super().__init__(documents)
        if not _NAME.match(prefix):
            raise SourceError("Ungültiges Tabellenpräfix (AUVO_DOLIBARR_PREFIX)")
        self.prefix = prefix
        self.entity = entity
        try:
            parts = urlsplit(url)
            port = parts.port or 3306
        except ValueError:  # Text der Ausnahme kann Teile der Adresse enthalten
            raise SourceError("AUVO_DOLIBARR_URL ist keine gültige Adresse") from None
        if parts.scheme not in ("mysql", "mariadb", "mysql+pymysql") or not parts.hostname:
            raise SourceError(
                "AUVO_DOLIBARR_URL muss die Form "
                "mysql://benutzer:passwort@host:3306/datenbank haben"
            )
        database = parts.path.lstrip("/")
        if not database:
            raise SourceError("AUVO_DOLIBARR_URL: Name der Datenbank fehlt")
        import pymysql
        import pymysql.cursors

        try:
            self.conn = pymysql.connect(
                host=parts.hostname,
                port=port,
                user=unquote(parts.username or ""),
                password=unquote(parts.password or ""),
                database=unquote(database),
                charset="utf8mb4",
                cursorclass=pymysql.cursors.DictCursor,
                connect_timeout=10,
                read_timeout=120,
            )
            with self.conn.cursor() as cur:
                cur.execute("SET SESSION TRANSACTION READ ONLY")
        except pymysql.MySQLError as exc:
            raise SourceError(f"Keine Verbindung zu Dolibarr ({_describe(exc)})") from None

    def rows(
        self, table: str, where: Mapping[str, Iterable[Any]] | None = None
    ) -> list[dict[str, Any]]:
        import pymysql

        _check(table, where)
        sql = f"SELECT * FROM `{self.prefix}{table}`"
        conditions: list[str] = []
        params: list[Any] = []
        if table == "const":
            # Einstellungen gelten auch global (entity 0); die des Mandanten gehen vor
            conditions.append("entity IN (0, %s)")
            params.append(self.entity)
        elif table in WITH_ENTITY:
            conditions.append("entity = %s")
            params.append(self.entity)
        for col, values in (where or {}).items():
            values = list(values)
            if not values:
                return []
            conditions.append(f"`{col}` IN ({', '.join(['%s'] * len(values))})")
            params.extend(values)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        try:
            with self.conn.cursor() as cur:
                cur.execute(sql, params)
                return list(cur.fetchall())
        except pymysql.MySQLError as exc:
            raise SourceError(f"Lesen von {table} fehlgeschlagen ({_describe(exc)})") from None

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001 – schon geschlossen
            pass


def _describe(exc: Exception) -> str:
    """Fehler von PyMySQL ohne Zugangsdaten: Code und Text (enthält Benutzer, nie Passwort)."""
    args = getattr(exc, "args", ())
    if len(args) >= 2 and isinstance(args[0], int):
        return f"Fehler {args[0]}: {str(args[1])[:200]}"
    return type(exc).__name__


class MemorySource(_PdfFolder):
    """Quelle aus Daten im Speicher (Tests, Probeläufe ohne Datenbank)."""

    def __init__(
        self,
        tables: Mapping[str, list[dict[str, Any]]],
        pdfs: Mapping[str, bytes] | None = None,
    ):
        super().__init__(None)
        self.tables = {k: [dict(r) for r in v] for k, v in tables.items()}
        self.pdfs = dict(pdfs or {})

    def rows(
        self, table: str, where: Mapping[str, Iterable[Any]] | None = None
    ) -> list[dict[str, Any]]:
        _check(table, where)
        result = self.tables.get(table, [])
        for col, values in (where or {}).items():
            wanted = set(values)
            result = [r for r in result if r.get(col) in wanted]
        return [dict(r) for r in result]

    def documents_configured(self) -> bool:
        return True

    def pdf(self, ref: str) -> bytes | None:
        return self.pdfs.get(ref)

    def close(self) -> None:
        pass


# ---------- PHP-Serialisierung (Optionen von Zusatzfeldern in llx_extrafields.param) ----------


def php_unserialize(text: str) -> Any:
    """Teilmenge von PHPs unserialize(): Arrays, Zeichenketten, Zahlen, bool, null.

    Dolibarr speichert die Optionen von Auswahlfeldern so, z. B.
    a:1:{s:7:"options";a:2:{s:1:"1";s:4:"Rot";s:1:"2";s:4:"Blau";}}
    Längen zählen Bytes (UTF-8). ValueError bei allem anderen.
    """
    data = text.encode("utf-8")
    value, pos = _php_value(data, 0)
    if pos != len(data):
        raise ValueError("Unerwartete Zeichen am Ende")
    return value


def _php_value(data: bytes, pos: int) -> tuple[Any, int]:
    kind = data[pos : pos + 1]
    if kind == b"N":
        return None, _expect(data, pos + 1, b";")
    if kind in (b"i", b"b", b"d"):
        end = data.index(b";", pos)
        raw = data[pos + 2 : end].decode()
        if kind == b"i":
            return int(raw), end + 1
        if kind == b"b":
            return raw == "1", end + 1
        return float(raw), end + 1
    if kind == b"s":
        colon = data.index(b":", pos + 2)
        length = int(data[pos + 2 : colon])
        start = _expect(data, colon + 1, b'"')
        value = data[start : start + length].decode("utf-8")
        end = _expect(data, start + length, b'"')
        return value, _expect(data, end, b";")
    if kind == b"a":
        colon = data.index(b":", pos + 2)
        count = int(data[pos + 2 : colon])
        pos = _expect(data, colon + 1, b"{")
        result: dict[Any, Any] = {}
        for _ in range(count):
            key, pos = _php_value(data, pos)
            result[key], pos = _php_value(data, pos)
        return result, _expect(data, pos, b"}")
    raise ValueError(f"Unbekannter Typ an Stelle {pos}")


def _expect(data: bytes, pos: int, token: bytes) -> int:
    if data[pos : pos + len(token)] != token:
        raise ValueError(f"{token.decode()} erwartet an Stelle {pos}")
    return pos + len(token)
