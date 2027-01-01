"""Umwandlung der Dolibarr-Rohdaten in die Eingaben der Import-Schnittstellen.

Reine Funktionen ohne Datenbank: Eingabe sind Zeilen aus `source.Source.rows()`, Ausgabe die
Daten für `core_api.import_party`, `artikel.import_item` und `rechnungen.import_legacy`, dazu
Hinweise für den Bericht. Was sich nicht übernehmen lässt, wird nie still verworfen, sondern als
Hinweis gemeldet (oder in die Notizen geschrieben).
"""

import html
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from auvo_erp import core_api
from pydantic import EmailStr, TypeAdapter, ValidationError

from .source import php_unserialize

Row = Mapping[str, Any]

# ---------- Hilfen ----------


def text(value: Any) -> str | None:
    """Zeichenkette ohne Leerraum am Rand; leer → None."""
    if value is None:
        return None
    value = str(value).strip()
    return value or None


_TAGS = re.compile(r"<[^>]+>")
_BREAKS = re.compile(r"<\s*(br|/p|/div|/li)\s*/?\s*>", re.IGNORECASE)


def plain(value: Any) -> str | None:
    """HTML aus Dolibarr (Beschreibungen, Notizen) als Text: Umbrüche bleiben, Tags fallen weg."""
    value = text(value)
    if value is None:
        return None
    if "<" in value:
        value = _BREAKS.sub("\n", value)
        value = _TAGS.sub("", value)
    value = html.unescape(value).replace("\r\n", "\n").replace("\xa0", " ")
    lines = [line.rstrip() for line in value.split("\n")]
    return text(re.sub(r"\n{3,}", "\n\n", "\n".join(lines)))


def num(value: Any) -> Decimal:
    if value is None or value == "":
        return Decimal(0)
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return Decimal(0)


def money(value: Any, places: str = "0.01") -> Decimal:
    return num(value).quantize(Decimal(places), rounding=ROUND_HALF_UP)


def as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value[:10] and value[:4] != "0000":
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def joined(*parts: str | None) -> str | None:
    return text("\n\n".join(p for p in parts if p))


def cut(value: str | None, limit: int, label: str, hints: list[str]) -> str | None:
    if value is not None and len(value) > limit:
        hints.append(f"{label} gekürzt (höchstens {limit} Zeichen)")
        return value[:limit]
    return value


def _website(value: str | None, hints: list[str]) -> str | None:
    try:
        return core_api.web_address(value or "", 200)
    except ValueError:
        hints.append("Webseite ausgelassen (keine gültige Internetadresse)")
        return None


_EMAIL = TypeAdapter(EmailStr)


def email(value: Any, label: str, hints: list[str], notes: list[str]) -> str | None:
    value = text(value)
    if value is None:
        return None
    try:
        return _EMAIL.validate_python(value)
    except ValidationError:
        hints.append(f"{label} „{value}“ ist keine gültige Adresse, steht jetzt in den Notizen")
        notes.append(f"{label} aus Dolibarr: {value}")
        return None


def gtin_ok(value: str) -> bool:
    if not value.isdigit() or len(value) not in (8, 12, 13, 14):
        return False
    digits = [int(c) for c in value]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits[:-1])))
    return (10 - total % 10) % 10 == digits[-1]


# ---------- Nachschlagetabellen ----------

# Einheiten aus llx_c_units (Spalte code) → UN/ECE-Codes von AuVo
UNITS = {
    "P": "C62",
    "U": "C62",
    "PCE": "C62",
    "SET": "SET",
    "PR": "PR",
    "H": "HUR",
    "D": "DAY",
    "M": "MTR",
    "LM": "MTR",
    "M2": "MTK",
    "KG": "KGM",
    "L": "LTR",
}
CIVILITIES = {"MR": "Herr", "MME": "Frau", "MLE": "Frau"}
# Zahlungsarten aus llx_c_paiement (Spalte code)
PAYMENT_METHODS = {
    "VIR": "transfer",
    "PRE": "transfer",
    "LIQ": "cash",
    "CB": "card",
    "PPL": "paypal",
    "PAYPAL": "paypal",
}
INVOICE_KINDS = {0: "invoice", 1: "invoice", 2: "credit_note", 3: "advance", 5: "invoice"}
INVOICE_TYPE_LABELS = {
    0: "Rechnung",
    1: "Ersatzrechnung",
    2: "Gutschrift",
    3: "Anzahlungsrechnung",
    4: "Proforma",
    5: "Situationsrechnung",
}


@dataclass
class Lookups:
    countries: dict[int, str] = field(default_factory=dict)
    typent: dict[int, str] = field(default_factory=dict)
    payment_terms: dict[int, tuple[int, int]] = field(default_factory=dict)  # Tage, Art
    units: dict[int, str] = field(default_factory=dict)
    payment_codes: dict[int, str] = field(default_factory=dict)

    @classmethod
    def build(
        cls,
        countries: Iterable[Row],
        typent: Iterable[Row],
        payment_terms: Iterable[Row],
        units: Iterable[Row],
        payment_codes: Iterable[Row],
    ) -> "Lookups":
        return cls(
            countries={as_int(r["rowid"]): str(r["code"]) for r in countries},
            typent={as_int(r["id"]): str(r["code"]) for r in typent},
            payment_terms={
                as_int(r["rowid"]): (as_int(r.get("nbjour")), as_int(r.get("type_cdr")))
                for r in payment_terms
            },
            units={as_int(r["rowid"]): str(r["code"]).upper() for r in units},
            payment_codes={as_int(r["id"]): str(r["code"]).upper() for r in payment_codes},
        )

    def unit(self, fk_unit: Any, hints: list[str]) -> str:
        if not fk_unit:
            return "C62"
        code = self.units.get(as_int(fk_unit))
        if code in UNITS:
            return UNITS[code]
        hints.append(f"Einheit {code or fk_unit} gibt es in AuVo nicht, Stück übernommen")
        return "C62"


# ---------- Zusatzfelder ----------

# Dolibarr-Typ → Feldtyp in AuVo
EXTRA_TYPES = {
    "varchar": "text",
    "text": "textarea",
    "html": "textarea",
    "int": "integer",
    "double": "decimal",
    "price": "currency",
    "pricecy": "currency",
    "date": "date",
    "datetime": "datetime",
    "boolean": "boolean",
    "phone": "phone",
    "mail": "email",
    "url": "url",
    "select": "select",
    "radio": "select",
    "checkbox": "multiselect",
    # Verweise auf andere Tabellen: Wert wird als Text übernommen
    "sellist": "text",
    "chkbxlst": "text",
    "link": "text",
}
EXTRA_ENTITIES = {"societe": "party", "socpeople": "contact"}
_OPTION_KEY = re.compile(r"^[A-Za-z0-9_\-]{1,50}$")


@dataclass
class ExtraField:
    element: str  # societe | socpeople
    name: str  # Spaltenname in Dolibarr
    label: str
    dolibarr_type: str
    key: str  # Schlüssel in AuVo
    field_type: str | None  # None: wird nicht übernommen
    options: list[tuple[str, str]] = field(default_factory=list)
    option_keys: dict[str, str] = field(default_factory=dict)  # Dolibarr → AuVo
    note: str | None = None

    @property
    def id(self) -> str:
        return f"{self.element}.{self.name}"

    @property
    def entity(self) -> str:
        return EXTRA_ENTITIES[self.element]


# Zusatzfelder aus den Dolibarr-Modulen von AuVo (AuvoERechnung, AuvoRechnungsimport) an Kunden:
# zwei gehen in Stammdaten von AuVo, eines wird umbenannt, eines entfällt (entschieden 6.12.2026)
MASTER_DATA_FIELDS = {
    "lfxleitwegid": "wird in die Stammdaten übernommen (Leitweg-ID)",
    "lfxeformat": "wird in die Stammdaten übernommen (Rechnungsformat)",
}
RENAMED_FIELDS = {
    "lfxsupplierno": ("lieferantennummer_beim_kunden", "Unsere Lieferantennummer beim Kunden"),
}
SKIPPED_FIELDS = {
    "auvori_customer_no": "Hilfsfeld des Dolibarr-Rechnungsimports, wird nicht übernommen",
}


def field_key(name: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not key or not key[0].isalpha():
        key = f"f_{key}"
    return key[:50]


def extra_fields(rows: Iterable[Row]) -> list[ExtraField]:
    """Definitionen aus llx_extrafields für Kunden (societe) und Kontakte (socpeople)."""
    result: list[ExtraField] = []
    for r in sorted(rows, key=lambda r: (str(r.get("elementtype")), as_int(r.get("pos")))):
        element = str(r.get("elementtype") or "")
        if element not in EXTRA_ENTITIES:
            continue
        name = str(r["name"])
        dtype = str(r.get("type") or "")
        f = ExtraField(
            element=element,
            name=name,
            label=text(r.get("label")) or name,
            dolibarr_type=dtype,
            key=field_key(name),
            field_type=EXTRA_TYPES.get(dtype),
        )
        if element == "societe" and name in MASTER_DATA_FIELDS | SKIPPED_FIELDS:
            f.field_type = None
            f.note = (MASTER_DATA_FIELDS | SKIPPED_FIELDS)[name]
            result.append(f)
            continue
        if element == "societe" and name in RENAMED_FIELDS:
            f.key, f.label = RENAMED_FIELDS[name]
        if f.field_type is None:
            f.note = f"Typ {dtype} wird nicht übernommen"
        elif dtype in ("sellist", "chkbxlst", "link"):
            f.note = (
                "Verweis auf eine Dolibarr-Tabelle: der gespeicherte Wert wird als Text übernommen"
            )
        if f.field_type in ("select", "multiselect"):
            try:
                options = (php_unserialize(str(r.get("param") or "")) or {}).get("options") or {}
            except (ValueError, AttributeError):
                options = {}
            used: set[str] = set()
            for raw_key, label in options.items():
                raw_key = str(raw_key)
                key = raw_key if _OPTION_KEY.match(raw_key) else field_key(raw_key)[:50]
                while key in used:
                    key = f"{key[:45]}_{len(used)}"
                used.add(key)
                f.option_keys[raw_key] = key
                f.options.append((key, text(label) or raw_key))
            if not f.options:
                f.field_type = None
                f.note = "Auswahlfeld ohne lesbare Optionen, wird nicht übernommen"
        result.append(f)
    return result


def extra_value(f: ExtraField, raw: Any, hints: list[str]) -> Any:
    """Wert aus der Tabelle *_extrafields im Format der eigenen Felder von AuVo; None = leer."""
    if raw is None or raw == "" or f.field_type is None:
        return None
    t = f.field_type
    if t == "boolean":
        return str(raw).strip() not in ("0", "", "false")
    if t == "integer":
        return as_int(raw)
    if t in ("decimal", "currency"):
        return str(money(raw))
    if t == "date":
        d = as_date(raw)
        return d.isoformat() if d else None
    if t == "datetime":
        if isinstance(raw, datetime):
            return raw.isoformat(timespec="minutes")
        d = as_date(raw)
        return f"{d.isoformat()}T00:00" if d else None
    if t == "select":
        key = f.option_keys.get(str(raw))
        if key is None:
            hints.append(f"{f.label}: Wert „{raw}“ ist keine Option, nicht übernommen")
        return key
    if t == "multiselect":
        keys = []
        for part in str(raw).split(","):
            part = part.strip()
            if part and part in f.option_keys:
                keys.append(f.option_keys[part])
            elif part:
                hints.append(f"{f.label}: Wert „{part}“ ist keine Option, nicht übernommen")
        return keys or None
    value = plain(raw) if t == "textarea" else text(raw)
    if t == "text" and value and "\n" in value:
        value = " ".join(value.split())
    return value


def extra_values(fields: Iterable[ExtraField], row: Row | None, hints: list[str]) -> dict[str, Any]:
    if not row:
        return {}
    custom: dict[str, Any] = {}
    for f in fields:
        value = extra_value(f, row.get(f.name), hints)
        if value is not None:
            custom[f.key] = value
    return custom


# ---------- Kunden und Lieferanten ----------

SUPPLIER_NUMBER_FIELD = ("lieferantennummer", "Lieferantennummer")


@dataclass
class PartyInput:
    dolibarr_id: int
    number: str | None
    name: str
    data: dict[str, Any]
    contacts: list[dict[str, Any]]
    archived: bool
    hints: list[str]


def split_name(name: str) -> tuple[str | None, str]:
    parts = name.rsplit(" ", 1)
    return (parts[0], parts[1]) if len(parts) == 2 else (None, name)


def _address(r: Row, lk: Lookups, hints: list[str]) -> dict[str, Any] | None:
    lines = [ln.strip() for ln in str(r.get("address") or "").splitlines() if ln.strip()]
    postal, city = text(r.get("zip")), text(r.get("town"))
    if not lines and not postal and not city:
        return None
    country = lk.countries.get(as_int(r.get("fk_pays")), "DE") if r.get("fk_pays") else "DE"
    if not lines or not postal or not city:
        hints.append("Anschrift unvollständig (Straße, PLZ und Ort nötig), nicht übernommen")
        return None
    if country == "DE" and not re.fullmatch(r"\d{5}", postal):
        hints.append(f"Postleitzahl „{postal}“ ist nicht fünfstellig, Anschrift nicht übernommen")
        return None
    return {
        "kind": "billing",
        "street": lines[0][:200],
        "street2": ", ".join(lines[1:])[:200] or None,
        "postal_code": postal[:20],
        "city": city[:100],
        "country": country if re.fullmatch(r"[A-Z]{2}", country) else "DE",
        "is_default": True,
    }


def _payment_days(r: Row, lk: Lookups, hints: list[str]) -> int:
    term = lk.payment_terms.get(as_int(r.get("cond_reglement")))
    if term is None:
        return 14
    days, kind = term
    if kind:
        hints.append(f"Zahlungsbedingung „Monatsende“ als {days} Tage übernommen")
    return max(0, min(days, 365))


def map_contact(r: Row, fields: list[ExtraField], ex: Row | None) -> tuple[dict, list[str]]:
    hints: list[str] = []
    notes: list[str] = []
    last = text(r.get("lastname"))
    first = text(r.get("firstname"))
    if last is None:
        last, first = first, None
    if last is None:
        last = "(ohne Namen)"
        hints.append("Ansprechpartner ohne Namen")
    label = f"Ansprechpartner {' '.join(p for p in (first, last) if p)}"
    data = {
        "dolibarr_id": as_int(r["rowid"]),
        "salutation": CIVILITIES.get(str(r.get("civility") or "").upper()),
        "first_name": cut(first, 100, f"{label}: Vorname", hints),
        "last_name": cut(last, 100, f"{label}: Nachname", hints),
        "position": cut(text(r.get("poste")), 100, f"{label}: Funktion", hints),
        "email": email(r.get("email"), f"{label}: E-Mail", hints, notes),
        "phone": cut(text(r.get("phone") or r.get("phone_perso")), 50, f"{label}: Telefon", hints),
        "mobile": cut(text(r.get("phone_mobile")), 50, f"{label}: Mobil", hints),
        "custom": extra_values(fields, ex, hints),
    }
    if as_int(r.get("statut", 1)) == 0:
        notes.append("In Dolibarr inaktiv")
    data["notes"] = joined(plain(r.get("note_private")), plain(r.get("note_public")), *notes)
    return data, hints


def invoice_format(raw: Any, leitweg_id: str | None, hints: list[str]) -> str:
    """Rechnungsformat aus dem Dolibarr-Modul AuvoERechnung (Feld lfxeformat).

    Leer/0/auto: XRechnung mit Leitweg-ID, sonst ZUGFeRD (in AuVo als feste Angabe; trägt man
    später eine Leitweg-ID nach, wechselt das Format nicht von selbst).
    """
    value = (text(raw) or "auto").lower()
    if value in ("0", "auto"):
        return "xrechnung" if leitweg_id else "zugferd"
    if value == "zugferd":
        return "zugferd"
    if value in ("xrechnung", "xrechnung_cii", "xrechnung_ubl"):
        if value == "xrechnung_ubl":
            hints.append("XRechnung im Format UBL: AuVo kennt die Syntax noch nicht, bitte merken")
        return "xrechnung"
    hints.append(f"Unbekanntes Rechnungsformat „{value}“, PDF übernommen")
    return "pdf"


def map_party(
    r: Row,
    lk: Lookups,
    fields: list[ExtraField],
    ex: Row | None,
    contacts: list[tuple[Row, Row | None]],
    contact_fields: list[ExtraField],
    supplier_field: bool,
) -> PartyInput:
    hints: list[str] = []
    notes: list[str] = []
    name = text(r.get("nom")) or "(ohne Namen)"
    client = as_int(r.get("client"))
    supplier = as_int(r.get("fournisseur")) == 1
    number = text(r.get("code_client"))
    if supplier:
        # Lieferanten (auch zugleich Kunden) bekommen eine Nummer aus dem Kreis „supplier“
        # (Kern ≥ 0.18, ab 100001); eine alte Kundennummer bleibt nur in den Notizen
        if number and client:
            notes.append(f"Kundennummer in Dolibarr: {number}")
            hints.append(f"Lieferant: bekommt eine Lieferantennummer statt {number}")
        number = None
    elif client == 0:
        number = None
    typent = lk.typent.get(as_int(r.get("fk_typent")), "")
    data: dict[str, Any] = {
        "number": number,
        "is_customer": client in (1, 3),
        "is_prospect": client in (2, 3),
        "is_supplier": supplier,
        "phone": cut(text(r.get("phone")), 50, "Telefon", hints),
        "website": _website(text(r.get("url")), hints),
        "vat_id": text(r.get("tva_intra")),
        "payment_terms_days": _payment_days(r, lk, hints),
    }
    if typent == "TE_PRIVATE":
        first, last = split_name(name)
        data |= {"kind": "person", "first_name": first, "last_name": last[:100]}
    else:
        data |= {"kind": "company", "company_name": cut(name, 200, "Firmenname", hints)}
    data["email"] = email(r.get("email"), "E-Mail", hints, notes)
    alias = text(r.get("name_alias"))
    if alias:
        notes.append(f"Auch bekannt als: {alias}")
    address = _address(r, lk, hints)
    data["addresses"] = [address] if address else []
    if ex and "lfxleitwegid" in ex:
        leitweg = cut(text(ex.get("lfxleitwegid")), 50, "Leitweg-ID", hints)
        if leitweg:
            data["leitweg_id"] = leitweg
    if ex and "lfxeformat" in ex:
        data["invoice_format"] = invoice_format(ex.get("lfxeformat"), data.get("leitweg_id"), hints)
    custom = extra_values(fields, ex, hints)
    if supplier_field and text(r.get("code_fournisseur")):
        custom[SUPPLIER_NUMBER_FIELD[0]] = text(r.get("code_fournisseur"))
    data["custom"] = custom
    data["notes"] = joined(plain(r.get("note_private")), plain(r.get("note_public")), *notes)
    mapped_contacts = []
    for c, cex in contacts:
        cdata, chints = map_contact(c, contact_fields, cex)
        mapped_contacts.append(cdata)
        hints.extend(chints)
    return PartyInput(
        dolibarr_id=as_int(r["rowid"]),
        number=number,
        name=name,
        data=data,
        contacts=mapped_contacts,
        archived=as_int(r.get("status", 1)) == 0,
        hints=hints,
    )


# ---------- Bankverbindungen (llx_societe_rib, seit 0.2) ----------

_BIC = re.compile(r"^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$")


def bank_account(r: Row, hints: list[str]) -> dict[str, Any] | None:
    """Eine Bankverbindung für `import_party`/`add_party_bank_account` oder None.

    Nur Art „Bankkonto“ (`type = 'ban'`; Karten und Zahlungsdienste nicht). IBAN steht in
    Dolibarr in `iban_prefix`. Konten nur mit Kontonummer/BLZ und ungültige BIC werden gemeldet;
    die IBAN-Prüfung macht der Kern (ungültige landen dort als Warnung). SEPA-Mandate nicht.
    """
    kind = text(r.get("type"))
    if kind and kind != "ban":
        return None
    label = text(r.get("label"))
    iban = re.sub(r"\s+", "", text(r.get("iban_prefix")) or "").upper()
    if not iban:
        if text(r.get("number")):
            hints.append(
                f"Bankverbindung {label or 'ohne Bezeichnung'}: nur Kontonummer/BLZ, "
                "keine IBAN – nicht übernommen"
            )
        return None
    bic = re.sub(r"\s+", "", text(r.get("bic")) or "").upper() or None
    if bic and not _BIC.match(bic):
        hints.append(
            f"Bankverbindung {label or iban[:4] + '…'}: BIC {bic} ungültig, ohne BIC übernommen"
        )
        bic = None
    note = " · ".join(p for p in (label, text(r.get("bank"))) if p) or None
    return {
        "iban": iban,
        "bic": bic,
        "holder": cut(text(r.get("proprio")), 140, "Kontoinhaber", hints),
        "note": cut(note, 200, "Notiz der Bankverbindung", hints),
    }


def bank_accounts_by_party(rows: Iterable[Row]) -> dict[int, list[Row]]:
    """Zeilen aus `societe_rib` je Dolibarr-Kunde (`fk_soc`), Standardkonto zuerst."""
    result: dict[int, list[Row]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (-as_int(r.get("default_rib")), as_int(r.get("rowid")))):
        result[as_int(r.get("fk_soc"))].append(r)
    return dict(result)


def customer_number_range(rows: Iterable[Row], skip: Iterable[str] = ()) -> tuple[int, str] | None:
    """Letzte Kundennummer und Format, wenn alle Kundennummern nur aus Ziffern bestehen.

    000001 … 000075 → (75, "{nr:06}"): AuVo vergibt danach 000076.
    """
    codes = [
        str(r["code_client"]).strip()
        for r in rows
        if as_int(r.get("client"))
        and as_int(r.get("fournisseur")) != 1  # Lieferanten nummeriert der Kreis „supplier“
        and text(r.get("code_client"))
        and str(r["code_client"]).strip() not in set(skip)
    ]
    if not codes or not all(c.isdigit() for c in codes):
        return None
    width = max(len(c) for c in codes)
    return max(int(c) for c in codes), f"{{nr:0{width}}}"


# ---------- Artikel ----------


@dataclass
class VariantInput:
    dolibarr_id: int
    number: str
    values: list[tuple[str, str, str | None]]  # Merkmal, Ausprägung, Kürzel
    price_gross: Decimal
    ean: str | None
    purchase_price_net: Decimal | None
    archived: bool


@dataclass
class ItemInput:
    dolibarr_id: int
    number: str
    name: str
    data: dict[str, Any]
    category: str | None
    archived: bool
    variants: list[VariantInput]
    hints: list[str]
    internal_barcodes: int = 0  # weggelassene interne Dolibarr-Barcodes (Artikel und Varianten)


def internal_barcode(value: str) -> bool:
    """Von Dolibarr selbst vergebener Barcode (Maske wie 020{000000000}): 12 Ziffern mit Präfix 02.
    Auch mit zufällig passender Prüfziffer nur intern (UPC-Präfix 2), wird weggelassen
    (entschieden 6.12.2026)."""
    return len(value) == 12 and value.isdigit() and value.startswith("02")


def _ean(value: Any, label: str, hints: list[str], internal: list[str]) -> str | None:
    value = text(value)
    if value is None:
        return None
    value = value.replace(" ", "")
    if internal_barcode(value):
        internal.append(value)
        return None
    if gtin_ok(value):
        return value
    hints.append(f"{label}: Barcode „{value}“ ist keine gültige EAN, nicht übernommen")
    return None


def _archived(r: Row) -> bool:
    return as_int(r.get("tosell")) == 0 and as_int(r.get("tobuy")) == 0


def _code(value: Any) -> str | None:
    code = re.sub(r"[^A-Za-z0-9]", "", str(value or "")).upper()[:10]
    return code or None


def items(
    products: Iterable[Row],
    lk: Lookups,
    categories: Iterable[Row],
    category_links: Iterable[Row],
    attributes: Iterable[Row],
    values: Iterable[Row],
    combinations: Iterable[Row],
    combination_values: Iterable[Row],
) -> list[ItemInput]:
    """Grundartikel mit ihren Varianten; Varianten erscheinen nicht als eigene Artikel."""
    products = list(products)
    by_id = {as_int(p["rowid"]): p for p in products}
    cat_labels = {
        as_int(c["rowid"]): text(c.get("label")) for c in categories if as_int(c.get("type")) == 0
    }
    product_cats: dict[int, list[str]] = defaultdict(list)
    for link in sorted(category_links, key=lambda x: as_int(x.get("fk_categorie"))):
        label = cat_labels.get(as_int(link.get("fk_categorie")))
        if label:
            product_cats[as_int(link["fk_product"])].append(label)
    attr_labels = {
        as_int(a["rowid"]): text(a.get("label")) or text(a.get("ref")) or "Merkmal"
        for a in attributes
    }
    value_rows = {as_int(v["rowid"]): v for v in values}
    combo_values: dict[int, list[tuple[str, str, str | None]]] = defaultdict(list)
    for cv in combination_values:
        v = value_rows.get(as_int(cv.get("fk_prod_attr_val")))
        if v is None:
            continue
        combo_values[as_int(cv["fk_prod_combination"])].append(
            (
                attr_labels.get(as_int(cv.get("fk_prod_attr")), "Merkmal"),
                text(v.get("value")) or text(v.get("ref")) or "?",
                _code(v.get("ref")),
            )
        )
    children: dict[int, list[tuple[Row, int]]] = defaultdict(list)
    child_ids: set[int] = set()
    for c in combinations:
        parent, child = as_int(c.get("fk_product_parent")), as_int(c.get("fk_product_child"))
        child_ids.add(child)
        if parent in by_id and child in by_id:
            children[parent].append((by_id[child], as_int(c["rowid"])))

    result: list[ItemInput] = []
    for p in products:
        pid = as_int(p["rowid"])
        if pid in child_ids:
            continue
        hints: list[str] = []
        internal: list[str] = []
        name = text(p.get("label")) or text(p.get("ref")) or "(ohne Bezeichnung)"
        tax = num(p.get("tva_tx")).normalize()
        cost = money(p.get("cost_price"), "0.0001")
        data = {
            "number": text(p.get("ref")),
            "kind": "service" if as_int(p.get("fk_product_type")) == 1 else "product",
            "name": cut(name, 200, "Bezeichnung", hints),
            "description": plain(p.get("description")),
            "unit": lk.unit(p.get("fk_unit"), hints),
            "tax_rate": int(tax) if tax == tax.to_integral_value() else tax,
            "price_gross": money(p.get("price_ttc"), "0.0001"),
            "purchase_price_net": cost if cost > 0 else None,
            "ean": _ean(p.get("barcode"), "Artikel", hints, internal),
            "notes": plain(p.get("note")),
        }
        # Leere Angaben weglassen statt null senden (Artikel < 0.2.1 lehnt null bei Freitext ab)
        data = {k: v for k, v in data.items() if v is not None}
        cats = product_cats.get(pid, [])
        if len(cats) > 1:
            hints.append(
                f"Mehrere Kategorien, übernommen: {cats[0]} (weitere: {', '.join(cats[1:])})"
            )
        variants: list[VariantInput] = []
        for child, combo_id in sorted(children.get(pid, []), key=lambda x: str(x[0].get("ref"))):
            vals = combo_values.get(combo_id, [])
            ref = text(child.get("ref")) or f"{data.get('number')}-{combo_id}"
            if not vals:
                hints.append(f"Variante {ref} ohne Merkmale, nicht übernommen")
                continue
            vcost = money(child.get("cost_price"), "0.0001")
            variants.append(
                VariantInput(
                    dolibarr_id=as_int(child["rowid"]),
                    number=ref,
                    values=vals,
                    price_gross=money(child.get("price_ttc"), "0.0001"),
                    ean=_ean(child.get("barcode"), f"Variante {ref}", hints, internal),
                    purchase_price_net=vcost if vcost > 0 else None,
                    archived=_archived(child),
                )
            )
        result.append(
            ItemInput(
                dolibarr_id=pid,
                number=data.get("number") or "",
                name=name,
                data=data,
                category=cats[0] if cats else None,
                # Grundartikel mit Varianten sind in Dolibarr oft selbst „nicht verkäuflich“,
                # verkauft werden die Varianten: aktiv, solange eine Variante aktiv ist
                # (entschieden 6.12.2026)
                archived=_archived(p) and all(v.archived for v in variants),
                variants=variants,
                hints=hints,
                internal_barcodes=len(internal),
            )
        )
    return result


# ---------- Rechnungen ----------


@dataclass
class LineInput:
    kind: str
    name: str | None
    description: str | None
    quantity: Decimal
    unit_price_gross: Decimal
    tax_rate: Decimal
    discount_percent: Decimal
    unit: str | None
    product_id: int | None
    product_ref: str | None


@dataclass
class PaymentInput:
    paid_on: date
    amount: Decimal
    method: str
    note: str


@dataclass
class InvoiceInput:
    dolibarr_id: int
    ref: str
    kind: str
    party_dolibarr_id: int
    invoice_date: date
    due_date: date | None
    customer_reference: str | None
    discount_percent: Decimal
    totals: tuple[Decimal, Decimal, Decimal]
    cancelled: bool
    corrects_dolibarr_id: int | None
    lines: list[LineInput]
    payments: list[PaymentInput]
    hints: list[str]


def invoice_skip_reason(r: Row) -> str | None:
    """Grund, warum ein Beleg nicht übernommen wird (Entwurf, Proforma), sonst None."""
    if as_int(r.get("fk_statut")) == 0:
        return "Entwurf, wird nicht übernommen (in Dolibarr festschreiben oder in AuVo neu anlegen)"
    if as_int(r.get("type")) == 4:
        return "Proforma-Rechnung, wird nicht übernommen"
    if as_int(r.get("type")) not in INVOICE_KINDS:
        return f"Unbekannte Belegart {r.get('type')}, wird nicht übernommen"
    return None


def invoice_order(rows: Iterable[Row]) -> list[Row]:
    """Übernahmereihenfolge: erst Rechnungen, dann Gutschriften (die sich auf sie beziehen)."""

    def key(r: Row) -> tuple:
        return (
            as_int(r.get("type")) == 2,
            as_date(r.get("datef")) or date.min,
            as_int(r["rowid"]),
        )

    return sorted(rows, key=key)


def _line(r: Row, lk: Lookups, products: Mapping[int, Row], hints: list[str]) -> LineInput:
    product = products.get(as_int(r.get("fk_product"))) if r.get("fk_product") else None
    desc = plain(r.get("description"))
    name = text(r.get("label")) or (text(product.get("label")) if product else None)
    if name is None and desc:
        first, _, rest = desc.partition("\n")
        name, desc = first, text(rest)
    if as_int(r.get("product_type")) == 9:  # Titel/Zwischensumme aus Zusatzmodulen
        return LineInput(
            "text",
            name or desc,
            None,
            Decimal(0),
            Decimal(0),
            Decimal(0),
            Decimal(0),
            None,
            None,
            None,
        )
    tax = num(r.get("tva_tx"))
    gross = (num(r.get("subprice")) * (1 + tax / 100)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    return LineInput(
        kind="free",
        name=(name or "(ohne Bezeichnung)")[:200],
        description=desc if desc != name else None,
        quantity=num(r.get("qty")),
        unit_price_gross=gross,
        tax_rate=tax.normalize() if tax else Decimal(0),
        discount_percent=num(r.get("remise_percent")),
        unit=lk.unit(r.get("fk_unit"), hints) if r.get("fk_unit") else "C62",
        product_id=as_int(r.get("fk_product")) or None,
        product_ref=text(product.get("ref")) if product else None,
    )


def payment_method(code: str | None) -> str:
    return PAYMENT_METHODS.get((code or "").upper(), "other")


def map_invoice(
    r: Row,
    lk: Lookups,
    lines: Iterable[Row],
    products: Mapping[int, Row],
    payments: Iterable[tuple[Row, Row]],  # (paiement_facture, paiement)
    used_as_line: Iterable[tuple[Row, str]],  # (Rabatt, Nummer der Rechnung mit der Zeile)
) -> InvoiceInput:
    hints: list[str] = []
    dtype = as_int(r.get("type"))
    if dtype in (1, 5):
        hints.append(f"{INVOICE_TYPE_LABELS[dtype]} als normale Rechnung übernommen")
    mapped_lines = [
        _line(ln, lk, products, hints)
        for ln in sorted(lines, key=lambda x: (as_int(x.get("rang")), as_int(x["rowid"])))
    ]
    mapped_payments: list[PaymentInput] = []
    for pf, p in sorted(payments, key=lambda x: (str(x[1].get("datep")), as_int(x[1]["rowid"]))):
        code = lk.payment_codes.get(as_int(p.get("fk_paiement")))
        method = payment_method(code)
        ref = text(p.get("ref")) or str(p.get("rowid"))
        note = f"aus Dolibarr übernommen (Zahlung {ref}"
        if method == "other" and code:
            note += f", Zahlungsart {code}"
        num_paiement = text(p.get("num_paiement"))
        note += f", {num_paiement})" if num_paiement else ")"
        mapped_payments.append(
            PaymentInput(
                paid_on=as_date(p.get("datep")) or as_date(r.get("datef")) or date.today(),
                amount=money(pf.get("amount")),
                method=method,
                note=note[:500],
            )
        )
    for discount, used_in in used_as_line:
        # Gutschrift als Abzugszeile in einer anderen Rechnung verbraucht: hier ausgeglichen
        mapped_payments.append(
            PaymentInput(
                paid_on=as_date(discount.get("datec")) or as_date(r.get("datef")) or date.today(),
                amount=-money(discount.get("amount_ttc")),
                method="other",
                note=f"als Abzug in Rechnung {used_in} verrechnet (aus Dolibarr)",
            )
        )
    return InvoiceInput(
        dolibarr_id=as_int(r["rowid"]),
        ref=str(r.get("ref") or ""),
        kind=INVOICE_KINDS[dtype],
        party_dolibarr_id=as_int(r.get("fk_soc")),
        invoice_date=as_date(r.get("datef")) or date.today(),
        due_date=as_date(r.get("date_lim_reglement")),
        customer_reference=text(r.get("ref_client")),
        discount_percent=num(r.get("remise_percent")),
        totals=(money(r.get("total_ttc")), money(r.get("total_ht")), money(r.get("total_tva"))),
        cancelled=as_int(r.get("fk_statut")) == 3,
        corrects_dolibarr_id=as_int(r.get("fk_facture_source")) or None if dtype == 2 else None,
        lines=mapped_lines,
        payments=mapped_payments,
        hints=hints,
    )


# ---------- Nummernkreis der Rechnungen ----------


def mask_regex(mask: str) -> re.Pattern[str] | None:
    """Maske des Dolibarr-Moduls „Mercure“ (z. B. R{yyyy}{00000}) als Muster; Zähler = Gruppe 1."""
    pattern = ""
    counter = False
    for token in re.split(r"(\{[^}]*\})", mask):
        if not token:
            continue
        if not token.startswith("{"):
            pattern += re.escape(token)
            continue
        inner = token[1:-1]
        # Zähler, auch mit Versatz (+100) oder Rücksetzmonat (@1)
        if re.fullmatch(r"0+(\+\d+)?(@\d+)?", inner) and not counter:
            pattern += f"(\\d{{{len(re.match(r'0+', inner).group())},}})"
            counter = True
        elif inner in ("yyyy",):
            pattern += r"\d{4}"
        elif inner in ("yy", "mm", "dd"):
            pattern += r"\d{2}"
        elif inner == "y":
            pattern += r"\d"
        else:
            return None  # Kundencode, Typ o. Ä.: nicht sicher auswertbar
    return re.compile(f"^{pattern}$") if counter else None


def infer_mask(refs: Iterable[str]) -> tuple[str, int] | None:
    """Maske aus den Nummern selbst, wenn Dolibarr keine auswertbare liefert: häufigste Form
    <Präfix><Jahr><Zähler>, z. B. R202600196 → R{yyyy}{00000}, Zählerstand 196."""
    groups: dict[tuple[str, int], list[int]] = defaultdict(list)
    for ref in refs:
        found = re.fullmatch(r"([A-Za-z]*[-/]?)((?:19|20)\d\d)(\d{3,})", ref.strip())
        if found:
            groups[(found.group(1), len(found.group(3)))].append(int(found.group(3)))
    if not groups:
        return None
    (prefix, width), counters = max(groups.items(), key=lambda g: len(g[1]))
    return f"{prefix}{{yyyy}}{{{'0' * width}}}", max(counters)


def last_counter(refs: Iterable[str], mask: str | None) -> int | None:
    """Höchster Zählerstand der alten Rechnungsnummern nach der Dolibarr-Maske."""
    if not mask:
        return None
    rx = mask_regex(mask)
    if rx is None:
        return None
    found = [int(m.group(1)) for ref in refs if (m := rx.match(ref))]
    return max(found) if found else None
