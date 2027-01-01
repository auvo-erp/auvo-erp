"""PDF-Rechnungen mit Textebene auswerten (keine OCR), nach der Heuristik des Dolibarr-Moduls
AuVo Rechnungsimport (`auvorechnungsimport_parse_fields`, `…_parse_text_lines`).

Kopfangaben stehen neben erkennbaren Bezeichnungen (Rechnungsnr., USt-IdNr. …). Eine Zeile
ist eine Position, wenn ihre Zahlen aufgehen: Menge × Preis = Betrag (auf den Cent, ggf. mit
Rabatt in %). Die Positionen werden nur übernommen, wenn ihre Summe zum Netto (oder Brutto) der
Rechnung passt; sonst eine Zeile je Steuersatz aus den Summen.
"""

import re
from calendar import monthrange
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .. import taxcase
from .extract import CENT, Extracted, ExtractedLine

_SPACES = re.compile(r"[   -   　]")
VAT_LABELS = (
    r"USt[.\s-]*Ident(?:ifikations)?[.\s-]*Nr\.?|USt-?IdNr\.?|UStIdNr\.?"
    r"|Umsatzsteuer-?Identifikationsnummer|Umsatzsteuer-?ID(?:Nr\.?)?|Id[.\s]*-?Nr\.?|UID"
    r"|VAT[ -]?(?:ID|No\.?|Reg(?:istration)?\.?\s*No\.?)?"
)
TAX_LABELS = r"Steuernummer|Steuer-?Nr\.?"
AMOUNT = r"[0-9]{1,3}(?:[.\s][0-9]{3})*(?:[,.][0-9]{2}|[,.]\s*[-–—]{1,2})"
GROSS_LABELS = (
    r"Gesamtbetrag|Gesamtpreis|Gesamtsumme|Bruttosumme|Summe\s*brutto|Rechnungsbetrag"
    r"|Rechnungswert|Rechnungsendbetrag|Bruttorechnungswert|Endbetrag|Endsumme|Zahlbetrag"
    r"|Betrag\s+von|Zu\s*zahlen(?:der\s*Betrag)?|Total\s*due"
)
NET_LABELS = (
    r"Netto[- ]?(?:Gesamtwert|Gesamtbetrag|betrag|summe|wert|Warenwert)|Nettosumme|Summe\s*netto"
    r"|Gesamt\s*netto|Zwischensumme\s*\(\s*netto\s*\)|Warenwert(?!\s*\(\s*brutto\s*\))(?:\s*netto)?"
    r"|Net\s*(?:amount|total)|Subtotal|Netto(?=\s*:)"
)
LEGAL_FORM = re.compile(
    r"\b(?:GmbH\s*&\s*Co\.?\s*KG|GmbH|AG|KGaA|KG|OHG|e\.?K\.?|UG(?:\s*\(haftungsbeschränkt\))?"
    r"|SARL|SAS|SA|Ltd\.?|Inc\.?|LLC)\b",
    re.I,
)
SKIP_ROW = re.compile(
    r"\b(?:summe|nettosumme|zwischensumme|gesamtsumme|gesamtbetrag|gesamtwert|gesamtmenge|netto"
    r"|brutto|bruttorechnungswert|übertrag|uebertrag|mwst|ust|umsatzsteuer|mehrwertsteuer|skonto"
    r"|zahlbetrag|rechnungsbetrag|endbetrag|zahlungsbedingung|zahlbar|iban|bic|total|subtotal"
    r"|vat|rabatt\s+von)\b",
    re.I,
)
FEE = re.compile(
    r"\b(?:versand\w*|fracht\w*|porto|verpackung\w*|mindermengen\w*|transport\w*|lieferkosten"
    r"|zustellung|shipping|delivery)\b",
    re.I,
)
UNIT_WORD = re.compile(
    r"^(?:st|stk|stck|stück|stueck|pcs|pc|pce|x|m|lfm|meter|kg|g|l|h|std|pkt|paket|pck|set|paar"
    r"|rolle|einheit|pauschal)\.?$",
    re.I,
)
COMMON_RATES = {Decimal(r) for r in ("0", "5", "7", "10", "16", "19", "20", "21")}


def extract_text(raw: str, own: frozenset[str] = frozenset()) -> Extracted:
    """Angaben aus dem Text aller Seiten (gelesen in `pdf.py`)."""
    text = _SPACES.sub(" ", raw)
    if not text.strip():
        return Extracted(hints=["PDF ohne Textebene (Scan?): nicht erkannt, keine OCR"])
    return from_text(text, own)


def from_text(text: str, own: frozenset[str] = frozenset()) -> Extracted:
    """Angaben aus dem Text einer Rechnung. `own`: eigene USt-IdNr., Steuernummer (nur
    Ziffern) und IBAN, die nicht als Lieferant gelten (stehen z. B. beim Empfänger)."""
    out = Extracted(format="pdf_text")
    fields = parse_fields(text, own)
    out.number = fields["number"]
    out.invoice_date = fields["invoice_date"]
    out.due_date = fields["due_date"]
    out.total_gross = fields["gross"]
    out.total_net = fields["net"]
    out.iban = fields["iban"]
    terms(text, out)
    out.supplier = {
        k: v
        for k, v in {
            "name": fields["name"],
            "street": fields["street"],
            "postal_code": fields["postal_code"],
            "city": fields["city"],
            "vat_id": fields["vat_id"],
            "tax_number": fields["tax_number"],
            "iban": fields["iban"],
            "bic": fields["bic"],
            "email": fields["email"],
            "phone": fields["phone"],
        }.items()
        if v
    }
    if re.search(r"^\s*Gutschrift\b", text, re.I | re.M) and not re.search(
        r"^\s*Rechnung\b", text, re.I | re.M
    ):
        out.kind = "credit_note"
    out.recognized = bool(out.number or out.total_gross is not None) and bool(
        out.number or out.invoice_date
    )
    if not out.recognized:
        out.hints.append("Keine Rechnungsnummer und kein Rechnungsbetrag gefunden")
        return out

    rates = vat_rates(text)
    lines = parse_lines(text)
    country = taxcase.vat_country(fields["vat_id"]) or ("DE" if fields["tax_number"] else None)
    case = taxcase.from_text(text, country)
    if case and not rates:  # keine Umsatzsteuer auf dem Beleg
        rates = [Decimal(0)]
    if len(rates) == 1:
        for ln in lines:
            if ln.tax_rate is None:
                ln.tax_rate = rates[0]
    lines, check = finish_lines(lines, out.total_net, out.total_gross, text)
    if check == "ok" and all(ln.tax_rate is not None for ln in lines):
        out.lines = lines
        out.prices_gross = getattr(lines[0], "_gross", False)
    else:
        out.hints.append(
            "Positionen nicht erkannt: eine Zeile je Steuersatz aus den Summen, bitte prüfen"
            if lines or out.total_net is not None or out.total_gross is not None
            else "Positionen und Summen nicht erkannt"
        )
        out.lines = summary_lines(out, rates)
    out.taxes = vat_amounts(text)
    for ln in out.lines:
        if ln.tax_rate == 0:
            ln.tax_case = case
    return out


# ---------- Kopfangaben ----------


def parse_amount(raw: str | None) -> Decimal | None:
    if not raw:
        return None
    raw = raw.strip()
    if re.search(r"[,.]\s*[-–—]{1,2}$", raw):
        raw = re.sub(r"[,.]\s*[-–—]{1,2}$", "", raw).replace(".", "").replace(",", "")
        raw = raw.replace(" ", "")
    elif re.search(r",\d{2}$", raw):
        raw = raw.replace(".", "").replace(" ", "").replace(",", ".")
    else:
        raw = raw.replace(",", "").replace(" ", "")
    try:
        return Decimal(raw).quantize(CENT)
    except InvalidOperation:
        return None


def _date(d: str, m: str, y: str) -> date | None:
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def normalize_vat(value: str) -> str:
    return re.sub(r"[\s./-]", "", value).upper()


def iban_valid(iban: str) -> bool:
    iban = iban.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", iban):
        return False
    digits = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
    return int(digits) % 97 == 1


# Länge der IBAN je Land (häufige Länder); sonst gilt die gelesene Länge
IBAN_LENGTHS = {
    "DE": 22, "AT": 20, "CH": 21, "LI": 21, "NL": 18, "BE": 16, "LU": 20, "FR": 27, "IT": 27,
    "ES": 24, "PL": 28, "CZ": 24, "DK": 18, "GB": 22, "IE": 22, "SE": 24, "FI": 18, "PT": 25,
}  # fmt: skip


def find_iban(text: str, own: frozenset[str] = frozenset()) -> str | None:
    """Erste gültige IBAN (Prüfziffer), auch in Vierergruppen; gelesen wird nur so weit, wie
    IBANs des Landes lang sind, damit ein folgendes Wort („BIC“) nicht dazugehört."""
    for m in re.finditer(r"\b[A-Z]{2}[ \t]?\d{2}(?:[ \t]?[A-Z0-9]){11,30}", text):
        compact = re.sub(r"[ \t]", "", m[0]).upper()
        length = IBAN_LENGTHS.get(compact[:2], len(compact))
        candidate = compact[:length]
        if iban_valid(candidate) and candidate not in own:
            return candidate
    return None


DATE = r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b"


def below(text: str, label: str) -> str | None:
    """Wert unter einer Spaltenüberschrift (Kopf als Tabelle, z. B. „Rechnungsnummer RG-Datum“
    und darunter „13138280   24-09-2026“): das Feld der nächsten Zeile, das dort beginnt, wo
    die Überschrift steht (Text mit Layout, gleiche Spalten)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.search(rf"(?<![\w-])(?:{label})(?!\w)", line, re.I)
        if not m:
            continue
        nxt = next((x for x in lines[i + 1 : i + 3] if x.strip()), None)
        if nxt is None:
            continue
        for cell in re.finditer(r"\S+(?: \S+)*", nxt):
            if abs(cell.start() - m.start()) <= 3 or m.start() <= cell.start() < m.end():
                return cell[0].split()[0]
    return None


# Datum, das nicht das Rechnungsdatum ist
OTHER_DATES = r"(?:Auftrags|Bestell|Liefer|Leistungs|Versand|Fälligkeits|Lieferschein|Druck)"


def invoice_date(text: str) -> date | None:
    """Rechnungsdatum: eindeutige Bezeichnung, dann „Datum“ allein (nicht „Auftragsdatum“),
    „Beleg-Nr. … vom …“, Spalte „RG-Datum“, sonst das erste Datum, vor dem keine andere
    Bezeichnung steht."""
    found = (
        re.search(
            rf"(?:Rechnungsdatum|Belegdatum|RG-?Datum|Invoice\s*date)[ \t]*[:.]?[ \t]*{DATE}",
            text,
            re.I,
        )
        or re.search(rf"(?<![\w-])Datum[ \t]*[:.]?[ \t]*{DATE}", text, re.I)
        or re.search(rf"(?:Rechnung|Beleg)\S*\s.{{0,40}}?\bvom[ \t]+{DATE}", text, re.I)
    )
    if found:
        return _date(found[1], found[2], found[3])
    if (cell := below(text, r"Rechnungsdatum|RG-?Datum|Datum")) and (m := re.fullmatch(DATE, cell)):
        return _date(m[1], m[2], m[3])
    for m in re.finditer(DATE, text):
        before = text[max(0, m.start() - 40) : m.start()]
        if not re.search(rf"{OTHER_DATES}\w*[ \t:.]*$", before, re.I):
            return _date(m[1], m[2], m[3])
    return None


def _num(raw: str) -> Decimal:
    return Decimal(raw.replace(",", "."))


def terms(text: str, out: Extracted) -> None:
    """Zahlungsbedingungen und Leistungsdatum aus dem Text (seit 0.54): Skonto, Fälligkeit aus
    „innerhalb von 14 Tagen“, Leistungsdatum oder -zeitraum, Verwendungszweck."""
    flat = " ".join(text.split())
    inv = out.invoice_date
    # Skonto: „8 Tage 2% Skonto“, „8 Tag(e) 2% Skonto“, „2 % Skonto bei Zahlung innerhalb 10 Tagen“
    m = re.search(
        r"\b(\d{1,3})\s*Tag(?:e|en|\(e\))?\s*(\d{1,2}(?:[,.]\d{1,2})?)\s*%\s*Skonto", flat, re.I
    )
    if m:
        days, pct = int(m[1]), _num(m[2])
    elif m := re.search(
        r"(\d{1,2}(?:[,.]\d{1,2})?)\s*%\s*Skonto\b[^.%]{0,40}?(?:innerhalb|binnen)\s*(?:von\s*)?(\d{1,3})\s*Tag",
        flat,
        re.I,
    ):
        days, pct = int(m[2]), _num(m[1])
    else:
        days = pct = None
    if days and pct and 0 < pct <= 10 and 1 <= days <= 90:
        out.skonto_percent, out.skonto_days = pct.quantize(CENT), days

    # Fälligkeit aus der Frist, wenn kein Datum dasteht
    if out.due_date is None:
        m = re.search(r"ohne\s+Abzug\s+bis\s+(?:zum\s+)?" + DATE, flat, re.I)
        if m and (d := _date(m[1], m[2], m[3])) and (inv is None or d >= inv):
            out.due_date = d
    if out.due_date is None and inv is not None:
        m = re.search(
            r"(?:innerhalb|binnen)\s+(?:von\s+)?(\d{1,3})\s+Tag(?:e|en)\s+(?:nach\s+\w+\s+)?"
            r"(?:netto|ohne\s+Abzug|rein\s+netto)"
            r"|\b(\d{1,3})\s+Tag(?:e|en|\(e\))?\s+(?:netto|ohne\s+Abzug)",
            flat,
            re.I,
        )
        if m and 0 < (n := int(m[1] or m[2])) <= 120:
            out.due_date = inv + timedelta(days=n)

    # Leistungsdatum
    m = re.search(
        rf"(?:Leistungszeitraum|Abrechnungszeitraum)[ \t]*:?[ \t]*{DATE}\s*(?:-|–|bis)\s*{DATE}",
        flat,
        re.I,
    )
    if m:
        out.service_date = _date(m[1], m[2], m[3])
        out.service_date_end = _date(m[4], m[5], m[6])
    elif m := re.search(
        rf"(?<![\w-])(?:Lieferdatum|Leistungsdatum)[ \t]*:?[ \t]*{DATE}", flat, re.I
    ):
        out.service_date = _date(m[1], m[2], m[3])
    elif m := re.search(
        r"Zeitpunkt\s+der\s+(?:Lieferung|Leistung)\s*:?\s*(\d{1,2})[./](\d{4})\b", flat, re.I
    ):
        month, year = int(m[1]), int(m[2])
        if 1 <= month <= 12:
            out.service_date = date(year, month, 1)
            out.service_date_end = date(year, month, monthrange(year, month)[1])
    elif inv is not None and re.search(
        r"(?:Leistungsdatum|Lieferdatum)\s+entspricht\s+(?:dem\s+)?Rechnungsdatum"
        r"|Rechnungsdatum\s+entspricht\s+(?:dem\s+)?(?:Liefer|Leistungs)datum",
        flat,
        re.I,
    ):
        out.service_date = inv
    if out.service_date_end is not None and (
        out.service_date is None or out.service_date_end < out.service_date
    ):
        out.service_date_end = None

    m = re.search(r"Verwendungszweck\s*:\s*(\S[^\n]{0,139})", text, re.I)
    if m:
        out.payment_reference = re.split(r"\s{3,}", m[1].strip())[0]


# USt-IdNrn. mit Buchstaben nach dem Länderkürzel (Österreich, Niederlande, Irland, Frankreich,
# Spanien); alle anderen bestehen aus Ziffern
_VAT_EU = (
    r"ATU[ \t]?\d{8}\b|NL[ \t]?\d{9}[ \t]?B[ \t]?\d{2}\b|IE[ \t]?\d{7}[A-Z]{1,2}\b|"
    r"FR[ \t]?[A-Z0-9]{2}[ \t]?\d{9}\b|ES[ \t]?[A-Z]\d{7}[A-Z0-9]\b"
)


def parse_fields(text: str, own: frozenset[str] = frozenset()) -> dict:
    r: dict = dict.fromkeys(
        (
            "name",
            "street",
            "postal_code",
            "city",
            "vat_id",
            "tax_number",
            "iban",
            "bic",
            "email",
            "phone",
            "number",
            "invoice_date",
            "due_date",
            "gross",
            "net",
        )
    )
    for m in re.finditer(
        rf"(?:{VAT_LABELS})[ \t]*[:.]?[ \t]*({_VAT_EU}|[A-Z]{{2}}[ \t]?[0-9][0-9 \t]{{3,18}})",
        text,
        re.I,
    ):
        candidate = normalize_vat(m[1])
        if re.search(r"\d{5,}", candidate) and candidate not in own:
            r["vat_id"] = candidate
            break
    for m in re.finditer(
        rf"(?:{TAX_LABELS})[ \t]*[:.]?[ \t]*([0-9][0-9 \t/]{{3,18}}[0-9])", text, re.I
    ):
        candidate = " ".join(m[1].split())
        if re.search(r"\d{5,}", candidate) and re.sub(r"\D", "", candidate) not in own:
            r["tax_number"] = candidate
            break
    for email in re.finditer(r"(?<![\w.%+-])[\w.%+-]+@[\w.-]+\.[a-z]{2,}(?![\w.-])", text, re.I):
        # eigene Adresse (z. B. Besteller im Shop) gilt nicht als Lieferant
        if "@" + email[0].split("@")[1].lower() not in own:
            r["email"] = email[0]
            break
    phone = re.search(
        r"(?:Tel(?:efon)?\.?|Telefonnummer|Phone)\s*[:.]?\s*(\+?\d[\d\s()./-]{5,}\d)", text, re.I
    )
    if phone and len(re.findall(r"\d", phone[1])) >= 7:
        r["phone"] = " ".join(phone[1].split())

    m = re.search(
        r"(?:Rechnung(?:s)?[ \t]*-?Nr\.?|Rechnungsnummer|Gutschrift(?:s)?[ \t]*-?Nr\.?"
        r"|Gutschriftsnummer|Beleg(?:s)?[ \t]*-?Nr\.?|Belegnummer|Invoice\s*No\.?)[ \t]*[:.]?[ \t]*"
        r"((?:(?!(?:vom|von|der|des|dem|am|und|zur|date)\b)[A-Za-z]{1,5}[ \t]+)?"
        r"[A-Za-z0-9][A-Za-z0-9.\-/]*[0-9][A-Za-z0-9.\-/]*(?:[ \t]+[0-9]{2,}(?![./]\d)){0,4})",
        text,
        re.I,
    )
    if m:
        r["number"] = m[1].strip()[:60]
    elif number := below(text, r"Rechnungsnummer|Rechnungs-?Nr\.?|Rechn\.-?Nr\.?|Invoice\s*No\.?"):
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-/]*[0-9][A-Za-z0-9.\-/]*", number):
            r["number"] = number[:60]
    else:
        m = re.search(
            r"^[ \t]*(?:Rechnung|Gutschrift|Invoice)[ \t]+([A-Za-z0-9][A-Za-z0-9.\-/]*[0-9]"
            r"[A-Za-z0-9.\-/]*)[ \t]*$",
            text,
            re.I | re.M,
        )
        if m and len(m[1]) >= 4 and not re.fullmatch(r"(?:19|20)\d{2}", m[1]):
            r["number"] = m[1]
    # „2.607.739“: Tausenderpunkte der Warenwirtschaft gehören nicht zur Nummer
    if r["number"] and re.fullmatch(r"\d{1,3}(?:\.\d{3})+", r["number"]):
        r["number"] = r["number"].replace(".", "")

    r["invoice_date"] = invoice_date(text)
    due = re.search(
        r"(?:Fälligkeitsdatum|Fälligkeit|Fällig\s+am|Fällig\s+bis|Zahlbar\s+bis|Zahlungsziel\s+bis"
        r"|Zahlung\s+bis|Due\s+date)(?:[ \t]+(?:zum|spätestens|am))?[ \t]*[:.]?[ \t]*"
        r"(\d{1,2})[./](\d{1,2})[./](\d{4})\b",
        text,
        re.I,
    )
    if due:
        d = _date(due[1], due[2], due[3])
        if d and (r["invoice_date"] is None or d >= r["invoice_date"]):
            r["due_date"] = d

    # Spaltenabstände zählen als ein Leerzeichen: „Nettosumme      EUR      30,54“
    flat = re.sub(r"[ \t]+", " ", text)
    m = re.search(rf"(?:{GROSS_LABELS})[^\d\n]{{0,40}}({AMOUNT})", flat, re.I) or re.search(
        rf"^.*\bTotal\b[ \t]*(?:€|EUR)?[ \t]*({AMOUNT})[ \t]*$", flat, re.I | re.M
    )
    if m:
        r["gross"] = parse_amount(m[1])
    m = re.search(rf"(?:{NET_LABELS})[^\d\n]{{0,40}}?({AMOUNT})", flat, re.I) or re.search(
        rf"\bNetto[ \t]*(?:€|EUR)[ \t]*({AMOUNT})", flat, re.I
    )
    if m:
        r["net"] = parse_amount(m[1])

    r["iban"] = find_iban(text, own)
    m = re.search(r"\bBIC(?:\s*/\s*SWIFT)?\s*[:.]?\s*([A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b", text)
    if m:
        r["bic"] = m[1]

    _sender(text, r)
    return r


def _sender(text: str, r: dict) -> None:
    """Name und Anschrift des Absenders: Absenderzeile „Name · Straße 1 · 12345 Ort“ oder die
    erste Zeile mit Rechtsform, sonst die erste Textzeile."""
    candidates = []
    for line in text.splitlines():
        line = line.strip()
        if not line or len(line) > 180 or not re.search(r"[^\W\d_]{2}", line):
            continue
        if re.match(r"^-?\s*(Seite|Page)\b", line, re.I):
            continue
        candidates.append(line)
    sep = r"(?:\s+-\s+|\s*[–•●·|,*]\s*)"
    street = r"(?:Postfach\s+[\w][\w /-]*|.+?\s+\d+\s*[a-zA-Z]?(?:\s*[-/]\s*\d+\s*[a-zA-Z]?)?)"
    sender = re.compile(
        rf"^\s*(?P<name>.+?){sep}(?P<street>{street}){sep}(?P<pc>\d{{5}})\s+(?P<city>.+?)\s*$"
    )
    for line in candidates:
        m = sender.match(line)
        if m:
            r["name"] = m["name"].strip()
            r["street"] = m["street"].strip()
            r["postal_code"] = m["pc"]
            r["city"] = _city(m["city"])
            break
    legal = None
    for line in candidates:
        lm = LEGAL_FORM.search(line)
        if lm:
            legal = line[: lm.end()].strip()
            # zweispaltige Briefköpfe: nur den Teil links eines großen Abstands
            legal = re.split(r"\s{3,}", legal)[-1]
            break
    if legal and (not r["name"] or len(legal) > len(r["name"])):
        if not r["name"] or _key(legal).startswith(_key(r["name"])):
            r["name"] = legal
    if not r["name"] and candidates:
        r["name"] = re.split(r"\s{3,}", candidates[0])[0]
    if r["name"]:
        r["name"] = r["name"][:200]


def _city(raw: str) -> str:
    """Ort aus der Absenderzeile ohne das, was rechts daneben steht (zweite Spalte):
    „Unna Internet: www…“, „Egelsbach D-63329 Egelsbach“, „Ort Rechnungsnr.: …“."""
    cut = re.search(
        r"\s{2,}|\s+\S*:|\s+(?:[A-Z]{1,2}-)?\d{4,5}\b|\s+(?:www\.|https?://)|\s+\S+@", raw
    )
    return (raw[: cut.start()] if cut else raw).strip()


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


# ---------- Positionen ----------


def _number(token: str) -> tuple[Decimal, bool, bool] | None:
    """Zahl in deutscher oder englischer Schreibweise: (Wert, mit Nachkommastellen, Prozent)."""
    token = token.strip()
    percent = token.endswith("%")
    token = token.rstrip("%€")
    whole = re.fullmatch(r"-?(?:\d{1,3}(?:\.\d{3})+|\d+)[,.][ \t]*[-–—]{1,2}", token)
    if whole:
        token = re.sub(r"[,.][ \t]*[-–—]{1,2}$", "", token)
    m = re.fullmatch(
        r"(-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,4})?|-?\d+\.\d{2,4})(?:EUR|ST|Stk\.?|x)?",
        token,
        re.I,
    )
    if not m:
        return None
    num = m[1]
    if whole:
        decimals, num = True, num.replace(".", "")
    elif "," in num:
        decimals = bool(re.search(r",\d{2,4}$", num))
        num = num.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d+\.\d{2,4}", num):
        decimals = True
    else:
        decimals, num = False, num.replace(".", "")
    try:
        return Decimal(num), decimals, percent
    except InvalidOperation:
        return None


def parse_lines(text: str) -> list[ExtractedLine]:
    lines: list[ExtractedLine] = []
    last: ExtractedLine | None = None
    last_indent = 0
    for row in text.splitlines():
        if not row.strip():
            continue
        tokens = row.split()
        nums = {i: n for i, t in enumerate(tokens) if (n := _number(t)) is not None}
        amounts = [i for i, n in nums.items() if n[1] and not n[2]]
        match = None
        skip = SKIP_ROW.search(row)
        if len(amounts) >= 2 and not skip:
            match = _match_row(nums, amounts)
        elif (
            len(amounts) == 1
            and not skip
            and (FEE.search(row) or re.match(r"^\s*\d{1,3}\.\s+\S", row))
        ):
            ti = amounts[0]
            match = (None, Decimal(1), ti, ti, Decimal(0))
        if match is None:
            indent = len(row) - len(row.lstrip())
            if (
                last is not None
                and indent > last_indent
                and not amounts
                and ":" not in row
                and len(row.strip()) <= 60
                and re.search(r"[^\W\d_]{2}", row)
                and not skip
            ):
                last.name = f"{last.name} {row.strip()}"[:300]
            else:
                last = None
            continue

        qi, qty, pi, ti, discount = match
        first_text = next(
            (
                i
                for i, t in enumerate(tokens)
                if i not in nums and not re.fullmatch(r"\d+(?:\.\d+)+", t)
            ),
            None,
        )
        end = qi if qi is not None and first_text is not None and first_text < qi < pi else pi
        skip_idx: set[int] = set()
        if qi is not None:
            skip_idx.add(qi)
            if qi + 1 < len(tokens) and UNIT_WORD.match(tokens[qi + 1]):
                skip_idx.add(qi + 1)
        leading = [
            i for i in range(first_text or 0) if i not in skip_idx and i in nums and not nums[i][1]
        ]
        if leading:
            f = leading[0]
            if len(leading) >= 2 or nums[f][0] == len(lines) + 1 or len(tokens[f]) <= 3:
                skip_idx.add(f)
        for i, t in enumerate(tokens):
            if i < pi and re.fullmatch(r"\d+(?:\.\d+)+", t):
                skip_idx.add(i)
        label = [
            tokens[i]
            for i in range(end)
            if i not in skip_idx and not re.fullmatch(r"\d{1,3}\.|[-–*]|\[\s*-\s*\]", tokens[i])
        ]
        ref = None
        if len(label) >= 2 and re.fullmatch(r"(?=.*\d)[\w][\w.\-/]{2,29}", label[0]):
            ref = label.pop(0)
        name = " ".join(label).strip() or ref
        if not name:
            continue
        vat = None
        for i, n in nums.items():
            if i > ti and Decimal(0) <= n[0] <= 27 and (n[2] or n[0] in COMMON_RATES):
                vat = n[0].quantize(CENT)
                break
        price = nums[pi][0]
        total = nums[ti][0]
        if discount:
            price = total / qty
        line = ExtractedLine(
            name=name[:300],
            unit_price=price.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
            tax_rate=vat,  # type: ignore[arg-type]  # fehlt ggf., wird ergänzt
            quantity=qty,
            supplier_item_number=ref[:60] if ref else None,
            amount=total.quantize(CENT),
        )
        lines.append(line)
        last = line
        last_indent = len(row) - len(row.lstrip())
    return lines


def _match_row(nums: dict, amounts: list[int]):
    """(Mengen-Index, Menge, Preis-Index, Betrag-Index, Rabatt %) oder None."""
    for ti in reversed(amounts[-3:]):
        t = nums[ti][0]
        for pi in reversed([i for i in amounts if i < ti]):
            p = nums[pi][0]
            discount = Decimal(0)
            for i, n in nums.items():
                if pi < i < ti and n[2]:
                    discount = n[0]
            candidates = list(range(pi - 1, -1, -1)) + list(range(pi + 1, ti))
            for qi in candidates:
                n = nums.get(qi)
                if n is None or n[2] or n[0] == 0:
                    continue
                q = n[0]
                if abs(q * p * (1 - discount / 100) - t) <= Decimal("0.011"):
                    return qi, q, pi, ti, discount
    # ohne Mengen-Spalte: Betrag / Preis ist eine ganze Zahl
    for pos in range(len(amounts) - 1, 0, -1):
        if pos < len(amounts) - 3:
            break
        ti, pi = amounts[pos], amounts[pos - 1]
        p, t = nums[pi][0], nums[ti][0]
        if p > 0:
            q = (t / p).quantize(Decimal(1), rounding=ROUND_HALF_UP)
            if 1 <= q <= 10000 and abs(q * p - t) <= Decimal("0.011"):
                return None, q, pi, ti, Decimal(0)
    return None


def vat_rates(text: str) -> list[Decimal]:
    rates: list[Decimal] = []
    for line in text.splitlines():
        if not re.search(r"\b(?:MwSt|USt|Mehrwertsteuer|Umsatzsteuer|VAT)\b", line, re.I):
            continue
        for raw in re.findall(r"(\d{1,2}(?:[,.]\d{1,2})?)\s*%", line):
            value = Decimal(raw.replace(",", ".")).quantize(CENT)
            if 0 <= value <= 27 and value not in rates:
                rates.append(value)
    return rates


def vat_amounts(text: str) -> dict[Decimal, Decimal]:
    """Steuer je Satz aus Zeilen wie „19 % MwSt  12,35“ (letzter Betrag der Zeile)."""
    out: dict[Decimal, Decimal] = {}
    for line in text.splitlines():
        if not re.search(r"\b(?:MwSt|USt|Mehrwertsteuer|Umsatzsteuer|VAT)\b", line, re.I):
            continue
        if re.search(r"\bId\b|IdNr|Nr\b|Nummer", line, re.I):
            continue
        rate = re.search(r"(\d{1,2}(?:[,.]\d{1,2})?)\s*%", line)
        amounts = re.findall(AMOUNT, line[rate.end() :] if rate else "")
        if rate and amounts:
            value = parse_amount(amounts[-1])
            r = Decimal(rate[1].replace(",", ".")).quantize(CENT)
            if value is not None and r not in out:
                out[r] = value
    return out


def finish_lines(
    lines: list[ExtractedLine], net: Decimal | None, gross: Decimal | None, text: str
) -> tuple[list[ExtractedLine], str]:
    """Prüft die Summe der Positionen gegen Netto bzw. Brutto: ok | mismatch | unknown."""
    if not lines:
        return lines, "unknown"
    total = sum((ln.amount or Decimal(0)) for ln in lines)
    tolerance = max(Decimal("0.05"), abs(total) * Decimal("0.001"))
    gross_columns = len(re.findall(r"\(\s*(?:brutto|gross)\s*\)", text, re.I)) >= 2
    if net is not None and abs(total - net) <= tolerance and not gross_columns:
        return lines, "ok"
    if (
        gross is not None
        and abs(total - gross) <= tolerance
        and (net is None or abs(net - gross) > tolerance)
    ):
        for ln in lines:
            ln._gross = True  # type: ignore[attr-defined]
        return lines, "ok"
    return lines, "unknown" if net is None and gross is None else "mismatch"


def summary_lines(out: Extracted, rates: list[Decimal]) -> list[ExtractedLine]:
    """Eine Zeile je Steuersatz aus den Summen, wenn die Positionen nicht aufgehen."""
    label = "Rechnungsbetrag laut Beleg (Positionen nicht erkannt)"
    if out.total_net is not None and len(rates) <= 1:
        rate = rates[0] if rates else Decimal(0)
        return [ExtractedLine(name=label, unit_price=out.total_net, tax_rate=rate)]
    if out.total_gross is not None:
        out.prices_gross = True
        rate = rates[0] if len(rates) == 1 else Decimal(0)
        hint = label if len(rates) <= 1 else f"{label}, mehrere Steuersätze: bitte aufteilen"
        return [ExtractedLine(name=hint, unit_price=out.total_gross, tax_rate=rate)]
    return []
