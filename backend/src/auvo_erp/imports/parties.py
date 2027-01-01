"""Import von Kunden und Lieferanten: Spalten, Dubletten, mehrere Ansprechpartner."""

import re
from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from ..fields.validation import load_definitions
from ..parties.importer import ImportRejected, save_table_party
from ..parties.models import Address, Party, display_name_for
from ..tenants.numbers import continue_numbers, party_range
from .registry import ImportColumn, ImportOption
from .runner import ImportOutcome, ImportRow, ImportRun, custom_columns, custom_values
from .values import normalize

C = ImportColumn
CONTACT, SHIP = "Ansprechpartner", "Lieferanschrift"

COUNTRIES: dict[str, tuple[str, ...]] = {
    "DE": ("Deutschland", "Germany", "D", "DEU", "BRD"),
    "AT": ("Österreich", "Austria", "A", "AUT"),
    "CH": ("Schweiz", "Switzerland", "CHE"),
    "LI": ("Liechtenstein", "LIE", "FL"),
    "LU": ("Luxemburg", "Luxembourg", "LUX", "L"),
    "BE": ("Belgien", "Belgium", "BEL", "B"),
    "BG": ("Bulgarien", "Bulgaria", "BGR"),
    "CY": ("Zypern", "Cyprus", "CYP"),
    "CZ": ("Tschechien", "Tschechische Republik", "Czech Republic", "Czechia", "CZE"),
    "DK": ("Dänemark", "Denmark", "DNK"),
    "EE": ("Estland", "Estonia", "EST"),
    "ES": ("Spanien", "Spain", "ESP", "E"),
    "FI": ("Finnland", "Finland", "FIN"),
    "FR": ("Frankreich", "France", "FRA", "F"),
    "GB": ("Großbritannien", "Vereinigtes Königreich", "England", "United Kingdom", "UK", "GBR"),
    "GR": ("Griechenland", "Greece", "GRC", "EL"),
    "HR": ("Kroatien", "Croatia", "HRV"),
    "HU": ("Ungarn", "Hungary", "HUN"),
    "IE": ("Irland", "Ireland", "IRL"),
    "IT": ("Italien", "Italy", "ITA", "I"),
    "LT": ("Litauen", "Lithuania", "LTU"),
    "LV": ("Lettland", "Latvia", "LVA"),
    "MT": ("Malta", "MLT"),
    "NL": ("Niederlande", "Netherlands", "Holland", "NLD"),
    "NO": ("Norwegen", "Norway", "NOR"),
    "PL": ("Polen", "Poland", "POL"),
    "PT": ("Portugal", "PRT", "P"),
    "RO": ("Rumänien", "Romania", "ROU"),
    "SE": ("Schweden", "Sweden", "SWE", "S"),
    "SI": ("Slowenien", "Slovenia", "SVN"),
    "SK": ("Slowakei", "Slovakia", "SVK"),
    "TR": ("Türkei", "Turkey", "TUR"),
    "US": ("USA", "Vereinigte Staaten", "United States"),
    "CN": ("China", "CHN"),
}
_COUNTRY = {normalize(n): code for code, names in COUNTRIES.items() for n in (code, *names)}

KINDS = {
    "company": ("Firma", "Unternehmen", "Company", "Geschäftskunde", "juristische Person", "B2B"),
    "sole_trader": ("Einzelunternehmer", "Einzelunternehmen", "Freiberufler", "Selbstständig"),
    "person": ("Privatperson", "Privat", "Privatkunde", "Person", "natürliche Person", "B2C"),
}


def _address(prefix: str, group: str) -> list[ImportColumn]:
    """Spalten einer Anschrift; die Lieferanschrift mit Vorsatz in Überschrift und Schlüssel."""
    ship = bool(prefix)

    def names(*own: str) -> tuple[str, ...]:
        if not ship:
            return own
        starts = ("Liefer", "Lieferadresse ", "Lieferanschrift ", "Versand", "Shipping ")
        return tuple(s + n for n in own for s in starts)

    def col(key: str, label: str, *own: str, hint: str = "") -> ImportColumn:
        full = f"{SHIP}: {label}" if ship else label
        return C(prefix + key, full, "text", names(label, *own), hint=hint, group=group)

    return [
        col(
            "street",
            "Straße",
            "Strasse",
            "Straße und Hausnummer",
            "Str.",
            "Anschrift",
            "Adresse",
            "Adresse 1",
            "Street",
            "Address",
        ),
        col(
            "house_number",
            "Hausnummer",
            "Haus-Nr.",
            "Hausnr.",
            "Nr. (Haus)",
            hint="wird an die Straße angehängt",
        ),
        col("street2", "Adresszusatz", "Zusatz", "Adresse 2", "Address 2"),
        col("postal_code", "PLZ", "Postleitzahl", "Zip", "Zip Code", "Postal Code", "Postcode"),
        col("city", "Ort", "Stadt", "Wohnort", "City"),
        col(
            "country",
            "Land",
            "Country",
            "Ländercode",
            "Länderkennzeichen",
            "Staat",
            hint="leer: Deutschland",
        ),
    ]


COLUMNS: list[ImportColumn] = [
    C("number", "Nummer", aliases=("Kundennummer", "Kunden-Nr.", "Kundennr.", "KdNr", "Kd.-Nr.",
      "Lieferantennummer", "Lieferanten-Nr.", "Lieferantennr.", "Customer Number", "Kunden-ID"),
      hint="leer: nächste freie Nummer"),
    C("kind", "Art", "choice", ("Kundenart", "Kundentyp", "Typ"), KINDS,
      "leer: mit Firmenname Firma, sonst Privatperson"),
    C("company_name", "Firma", aliases=("Firmenname", "Unternehmen", "Company", "Name 1",
      "Organisation", "Firmenbezeichnung")),
    C("salutation", "Anrede", aliases=("Salutation",)),
    C("first_name", "Vorname", aliases=("First Name",)),
    C("last_name", "Nachname", aliases=("Familienname", "Zuname", "Last Name", "Surname"),
      hint="bei Firmen wird daraus der Ansprechpartner"),
    C("full_name", "Vor- und Nachname in einer Spalte", aliases=("Vollständiger Name",
      "Full Name", "Kundenname"), hint="wird am letzten Leerzeichen getrennt"),
    C("is_customer", "Kunde", "boolean", ("Ist Kunde",), hint="Ja oder Nein"),
    C("is_supplier", "Lieferant", "boolean", ("Ist Lieferant",), hint="Ja oder Nein"),
    C("is_prospect", "Interessent", "boolean", ("Ist Interessent",), hint="Ja oder Nein"),
    C("tags", "Schlagwörter", "list", ("Schlagworte", "Tags", "Kundengruppe", "Kategorie",
      "Gruppe"), hint="mehrere mit Komma getrennt"),
    C("notes", "Notizen", "longtext", ("Notiz", "Bemerkung", "Bemerkungen", "Kommentar",
      "Info", "Notes")),
    C("no_marketing", "Werbesperre", "boolean", ("Keine Werbung",), hint="Ja oder Nein"),
    C("email", "E-Mail", aliases=("Mail", "E-Mail-Adresse", "Mailadresse", "Email Address"),
      group="Kontakt"),
    C("phone", "Telefon", aliases=("Tel.", "Telefonnummer", "Telefon 1", "Festnetz", "Phone",
      "Telefon geschäftlich"), group="Kontakt"),
    C("website", "Website", aliases=("Webseite", "Homepage", "Internet", "Web", "URL"),
      group="Kontakt"),
    *_address("", "Rechnungsanschrift"),
    *_address("shipping_", SHIP),
    C("vat_id", "USt-IdNr.", aliases=("UStID", "USt-ID", "Umsatzsteuer-ID", "VAT ID",
      "VAT Number", "Umsatzsteuer-Identifikationsnummer"), group="Zahlung und Steuer"),
    C("tax_number", "Steuernummer", aliases=("Steuer-Nr.", "St.-Nr."), group="Zahlung und Steuer"),
    C("payment_terms_days", "Zahlungsziel", "integer", ("Zahlungsziel (Tage)",
      "Zahlungsziel in Tagen", "Zahlungsfrist"), hint="in Tagen", group="Zahlung und Steuer"),
    C("skonto_percent", "Skonto (%)", "decimal", ("Skonto", "Skontosatz", "Skonto Prozent"),
      group="Zahlung und Steuer"),
    C("skonto_days", "Skontofrist", "integer", ("Skontotage", "Skonto Tage"), hint="in Tagen",
      group="Zahlung und Steuer"),
    C("invoice_email", "E-Mail für Rechnungen", aliases=("Rechnungsmail", "Rechnungs-E-Mail"),
      group="Zahlung und Steuer"),
    C("leitweg_id", "Leitweg-ID", group="Zahlung und Steuer"),
    C("iban", "IBAN", group="Zahlung und Steuer"),
    C("bic", "BIC", aliases=("SWIFT", "BIC/SWIFT"), group="Zahlung und Steuer"),
    C("contact_salutation", f"{CONTACT}: Anrede", group=CONTACT),
    C("contact_first_name", f"{CONTACT}: Vorname", group=CONTACT),
    C("contact_last_name", f"{CONTACT}: Nachname", group=CONTACT),
    C("contact_full_name", f"{CONTACT}: Name in einer Spalte",
      aliases=(CONTACT, "Kontaktperson", "Kontakt", "Contact", "Ansprechpartner Name"),
      hint="wird am letzten Leerzeichen getrennt", group=CONTACT),
    C("contact_position", f"{CONTACT}: Position", aliases=("Position", "Funktion"),
      group=CONTACT),
    C("contact_department", f"{CONTACT}: Abteilung", aliases=("Abteilung",), group=CONTACT),
    C("contact_email", f"{CONTACT}: E-Mail", group=CONTACT),
    C("contact_phone", f"{CONTACT}: Telefon", group=CONTACT),
    C("contact_mobile", f"{CONTACT}: Mobil", aliases=("Mobil", "Mobiltelefon", "Handy",
      "Mobile"), group=CONTACT),
]  # fmt: skip

OPTIONS = (
    ImportOption(
        "role",
        "Einträge in der Datei sind",
        {
            "customer": "Kunden",
            "supplier": "Lieferanten",
            "prospect": "Interessenten",
        },
        "customer",
        "gilt für neue Einträge, bei denen die Spalten Kunde, Lieferant und Interessent fehlen "
        "oder leer sind",
    ),
)

# Angaben, die unverändert in den Kundenstamm gehen
_PLAIN = (
    "email", "phone", "website", "vat_id", "tax_number", "payment_terms_days", "skonto_percent",
    "skonto_days", "invoice_email", "leitweg_id", "tags", "notes", "no_marketing",
)  # fmt: skip
_ROLES = ("is_customer", "is_supplier", "is_prospect")
_LOADED = (
    selectinload(Party.contacts),
    selectinload(Party.addresses),
    selectinload(Party.bank_accounts),
)


async def party_columns(session) -> list[ImportColumn]:
    return [
        *COLUMNS,
        *await custom_columns(session, "party"),
        *await custom_columns(
            session, "contact", prefix="contact_custom.", label=f"{CONTACT}, eigenes Feld"
        ),
    ]


def split_name(name: str) -> dict[str, str]:
    """„Herr Max Muster“ oder „Muster, Max“ in Anrede, Vor- und Nachname zerlegen."""
    result = {}
    if m := re.match(r"(Herrn?|Frau)\s+(.+)", name):
        result["salutation"], name = "Frau" if m[1] == "Frau" else "Herr", m[2]
    if "," in name:
        last, first = (p.strip() for p in name.split(",", 1))
    else:
        first, _, last = name.rpartition(" ")
    if first:
        result["first_name"] = first.strip()
    return {**result, "last_name": last.strip()}


def _names(v: Mapping[str, Any], prefix: str = "") -> dict[str, str]:
    result = split_name(v[f"{prefix}full_name"]) if v.get(f"{prefix}full_name") else {}
    for key in ("salutation", "first_name", "last_name"):
        if v.get(prefix + key):
            result[key] = v[prefix + key]
    return result


def _country(text: str | None) -> str | None:
    if text is None:
        return None
    if code := _COUNTRY.get(normalize(text)):
        return code
    if re.fullmatch(r"[A-Za-z]{2}", text):
        return text.upper()
    raise ImportRejected([f"Land: „{text}“ ist unbekannt (Kürzel mit zwei Buchstaben, z. B. DE)"])


def _read_address(
    v: Mapping[str, Any], prefix: str, kind: str, old: Address | None, messages: list[str]
) -> dict[str, Any] | None:
    data = {
        k: v[prefix + k] for k in ("street", "street2", "postal_code", "city") if v.get(prefix + k)
    }
    if number := v.get(f"{prefix}house_number"):
        street = data.get("street")
        if street:
            data["street"] = f"{street} {number}"
    country = _country(v.get(f"{prefix}country"))
    if country:
        data["country"] = country
    if not data or (old is None and data.keys() == {"country"}):
        return None
    code = data.get("postal_code", "")
    if (country or (old.country if old else "DE")) == "DE":
        code = re.sub(r"^D-?\s*(?=\d{5}$)", "", code)
        if re.fullmatch(r"\d{4}", code):  # Tabellenkalkulationen schneiden die Null vorn ab
            messages.append(f"PLZ {code} zu 0{code} ergänzt")
            code = f"0{code}"
        if code:
            data["postal_code"] = code
    if old is None and (
        missing := [
            label
            for key, label in (("street", "Straße"), ("postal_code", "PLZ"), ("city", "Ort"))
            if key not in data
        ]
    ):
        what = SHIP if prefix else "Rechnungsanschrift"
        messages.append(f"{what} ausgelassen, es fehlt: {', '.join(missing)}")
        return None
    return {**data, "kind": kind}


def _contact(v: Mapping[str, Any], kind: str, messages: list[str]) -> dict[str, Any] | None:
    data: dict[str, Any] = _names(v, "contact_")
    if kind == "company" and not data.get("last_name") and not data.get("first_name"):
        data = {**_names(v), **data}  # Vor- und Nachname neben der Firma
    for key in ("position", "department", "email", "phone", "mobile"):
        if v.get(f"contact_{key}"):
            data[key] = v[f"contact_{key}"]
    custom = custom_values(v, "contact_custom.")
    if not data and not custom:
        return None
    if not data.get("last_name"):
        if not data.get("first_name"):
            messages.append("Ansprechpartner ausgelassen, es fehlt der Name")
            return None
        data["last_name"] = data.pop("first_name")
    return {**data, "custom": custom}


def _kind(v: Mapping[str, Any]) -> str:
    return v.get("kind") or ("company" if v.get("company_name") else "person")


class _Known:
    """Vorhandene Partner für die Dublettenprüfung, wächst mit den neu angelegten."""

    def __init__(self) -> None:
        self.mails: dict[str, str] = {}
        self.names: dict[tuple[str, str], str] = {}

    @classmethod
    async def load(cls, session) -> "_Known":
        known = cls()
        zips = (
            select(Address.party_id, func.min(Address.postal_code).label("zip"))
            .where(Address.kind == "billing")
            .group_by(Address.party_id)
            .subquery()
        )
        rows = await session.execute(
            select(Party.display_name, Party.number, Party.email, Party.locked_at, zips.c.zip)
            .outerjoin(zips, zips.c.party_id == Party.id)
            .order_by(Party.number)
        )
        for name, number, email, locked, code in rows.all():
            shown = f"{name} ({number})" if locked is None else "einem gesperrten Eintrag"
            known.add(name, email, code, shown)
        return known

    def add(self, name: str, email: str | None, code: str | None, shown: str) -> None:
        if email:
            self.mails.setdefault(email.casefold(), shown)
        self.names.setdefault((name.casefold(), code or ""), shown)

    def find(self, name: str, email: str | None, code: str | None) -> str | None:
        if email and (hit := self.mails.get(email.casefold())):
            return f"gleiche E-Mail wie {hit}"
        if hit := self.names.get((name.casefold(), code or "")):
            return f"gleicher Name{' und gleiche PLZ' if code else ''} wie {hit}"
        return None


def _group(run: ImportRun) -> tuple[list[tuple[ImportRow, list[ImportRow]]], list[ImportRow]]:
    """Zeilen mit derselben Nummer zusammenfassen: (mit Nummer samt Folgezeilen, ohne Nummer)."""
    numbered: dict[str, tuple[ImportRow, list[ImportRow]]] = {}
    single: list[ImportRow] = []
    for row in run.rows:
        number = row.values.get("number")
        if not number:
            single.append(row)
        elif number not in numbered:
            numbered[number] = (row, [])
        else:
            numbered[number][1].append(row)
    return list(numbered.values()), single


def _extra_contact(first: ImportRow, row: ImportRow) -> dict[str, Any]:
    """Ansprechpartner aus einer weiteren Zeile derselben Nummer."""
    if row.errors:
        raise ImportRejected(row.errors)
    where = f"Nummer kommt schon in Zeile {first.line} vor"
    a, b = first.values, row.values
    if normalize(a.get("company_name", "")) != normalize(
        b.get("company_name", a.get("company_name", ""))
    ):
        raise ImportRejected([f"{where}, dort mit anderem Firmennamen"])
    messages: list[str] = []
    contact = _contact(b, _kind(a), messages)
    if contact is None:
        raise ImportRejected([f"{where}, hier steht kein weiterer Ansprechpartner", *messages])
    return contact


async def run_parties(run: ImportRun) -> None:
    session = run.session
    numbered, single = _group(run)
    known = await _Known.load(session)
    definitions = (
        await load_definitions(session, "party"),
        await load_definitions(session, "contact"),
    )
    added: dict[str, list[str]] = {"party": [], "supplier": []}

    async def save(row: ImportRow, extra: list[ImportRow]) -> None:
        v = row.values
        number = v.get("number")
        person = _names(v)
        name = display_name_for(
            _kind(v), v.get("company_name"), person.get("first_name"), person.get("last_name")
        )
        contacts = []
        for other in extra if not row.errors else ():
            try:
                contacts.append((other, _extra_contact(row, other)))
            except ImportRejected as exc:
                other.errors = exc.messages
        good = [o for o, _ in contacts]
        state: dict[str, Any] = {}

        async def work() -> ImportOutcome:
            party = None
            if number:
                party = await session.scalar(
                    select(Party).where(Party.number == number).options(*_LOADED)
                )
            if party is not None:
                if party.locked_at is not None:
                    raise ImportRejected(["Eintrag ist gesperrt (Datenschutz), bleibt unverändert"])
                if not run.update:
                    return ImportOutcome(
                        "skipped", messages=[f"Nummer gibt es schon: {party.display_name}"]
                    )
            messages: list[str] = []
            data = _party_data(v, person, party, run.options)
            addresses = []
            for prefix, kind in (("", "billing"), ("shipping_", "shipping")):
                old = next((a for a in (party.addresses if party else ()) if a.kind == kind), None)
                if address := _read_address(v, prefix, kind, old, messages):
                    addresses.append(address)
            code = addresses[0].get("postal_code") if addresses else None
            if party is None and not number and row.line not in run.released:
                if hit := known.find(name, v.get("email"), code):
                    return ImportOutcome(
                        "skipped", messages=[f"Mögliche Dublette: {hit}"], release=True
                    )
            own = _contact(v, data["kind"], messages)
            bank = []
            if v.get("iban"):
                bank = [{"iban": v["iban"], "bic": v.get("bic")}]
            elif v.get("bic"):
                messages.append("BIC ohne IBAN ausgelassen")
            result = await save_table_party(
                session,
                party,
                data=data,
                addresses=addresses,
                contacts=[c for c in (own, *(c for _, c in contacts)) if c],
                bank_accounts=bank,
                definitions=definitions,
            )
            messages += result.warnings
            if party is None:
                party = await session.get(Party, result.party_id)
            state.update(party=party, supplier=party.is_supplier, code=code)
            status = "created" if result.created else "changed" if result.changed else "unchanged"
            return ImportOutcome(status, result.changed, messages, party.number)

        outcome = await run.save(row, work, ref=number or "", name=name, lines=1 + len(good))
        if outcome.status == "created":
            known.add(name, v.get("email"), state["code"], f"{name} (Zeile {row.line})")
            if number:
                added[party_range(state["supplier"])].append(number)
        for other in extra:
            if other in good:
                continue
            if not other.errors:
                other.errors = [f"Zeile {row.line} mit derselben Nummer wurde abgelehnt"]
            await run.save(other, work, ref=number or "", name=name)

    for row, extra in numbered:
        await save(row, extra)
    # erst danach vergibt der Nummernkreis Nummern, sonst träfe er übernommene
    for key, numbers in added.items():
        if numbers:
            existing = await session.scalars(
                select(Party.number).where(Party.is_supplier.is_(key == "supplier"))
            )
            if note := await continue_numbers(session, key, numbers, existing):
                run.notes.append(note)
    for row in single:
        await save(row, [])


def _party_data(
    v: Mapping[str, Any], person: Mapping[str, str], party: Party | None, options: Mapping[str, str]
) -> dict[str, Any]:
    data: dict[str, Any] = {k: v[k] for k in _PLAIN if k in v}
    if custom := custom_values(v):
        data["custom"] = custom
    data["kind"] = v.get("kind") or (party.kind if party else _kind(v))
    if v.get("company_name"):
        data["company_name"] = v["company_name"]
    if data["kind"] != "company":  # bei Firmen gehört der Name zum Ansprechpartner
        data.update(person)
    roles = {k: v[k] for k in _ROLES if k in v}
    if party is None:
        if not any(roles.values()):
            roles = {f"is_{options['role']}": True}
        data.update({k: roles.get(k, False) for k in _ROLES})
        if v.get("number"):
            data["number"] = v["number"]
    else:
        data.update(roles)
    return data
