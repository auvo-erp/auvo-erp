/**
 * Belegpositionen für Module (Angebote, Aufträge, Rechnungen): Zahlen, Vorschau der Summen,
 * Zeilen des Editors. Gleiche Rechenregeln wie im Backend (`auvo_erp/documents/lines.py`).
 */

export type LineKind = "item" | "free" | "text" | "heading" | "subtotal";

// Einheiten nach UN/ECE Recommendation 20 (Codes wie in der E-Rechnung)
export const UNITS: Record<string, string> = {
  C62: "Stück",
  SET: "Set",
  PR: "Paar",
  HUR: "Stunde",
  DAY: "Tag",
  MTR: "Meter",
  MTK: "Quadratmeter",
  KGM: "Kilogramm",
  LTR: "Liter",
  LS: "Pauschale",
};
export const TAX_RATES = [19, 7, 0] as const;

/** Gespeicherte Position, wie die API eines Moduls sie liefert (Beträge als Text). */
export type DocumentLine = {
  id: string;
  position: number;
  kind: LineKind;
  item_id: string | null;
  item_number: string | null;
  name: string | null;
  description: string | null;
  quantity: string;
  unit: string | null;
  unit_price_gross: string;
  price_manual: boolean;
  discount_percent: string;
  tax_rate: string;
  total_gross: string | null;
  /** nach Kundenvorgabe angefertigt (seit 0.86, nur Angebote) */
  custom_made?: boolean;
  /** Leistung statt Ware (seit 0.96), zählt bei Belegen ohne Umsatzsteuer in EU und Drittland */
  is_service?: boolean;
};

/** Position für die API eines Moduls (Artikelpreis ohne eigene Angabe: null). */
export type LineInput = {
  kind: LineKind;
  item_id?: string | null;
  name?: string | null;
  description?: string | null;
  quantity?: string;
  unit?: string | null;
  unit_price_gross?: string | null;
  discount_percent?: string;
  tax_rate?: number | null;
  custom_made?: boolean;
  /** weglassen: laut Artikel */
  is_service?: boolean;
};

/** Artikel für die Auswahl im Positionseditor. */
export type LineItemHit = {
  id: string;
  number: string;
  name: string;
  description: string | null;
  unit: string;
  unit_label?: string;
  tax_rate: string;
  price_gross: string;
};

// ---------- Zahlen ----------

/** Betrag deutsch mit zwei Nachkommastellen ("19.9900" → "19,99 €"). */
export function formatMoney(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "–";
  return `${Number(value).toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;
}

/** Menge oder Prozent deutsch ohne überflüssige Nullen ("10.000" → "10"). */
export function formatNumber(value: string | number): string {
  return Number(value).toLocaleString("de-DE", { maximumFractionDigits: 4 });
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "–";
  const [y, m, d] = value.slice(0, 10).split("-");
  return `${d}.${m}.${y}`;
}

/** Wert aus der API für ein Eingabefeld: "19.9900" → "19,99", "10.000" → "10". */
export function toInput(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const [int, frac = ""] = value.split(".");
  const trimmed = frac.replace(/0+$/, "");
  const decimals = trimmed.length === 1 ? trimmed.padEnd(2, "0") : trimmed;
  return decimals ? `${int},${decimals}` : int;
}

/** Eingabe für die API: "1.234,5" → "1234.5". Leer → null. Ungültig → unverändert (API meldet den Fehler). */
export function fromInput(value: string): string | null {
  const t = value.trim().replace(/\s|€|%/g, "");
  if (!t) return null;
  const normalized = t.includes(",") ? t.replace(/\./g, "").replace(",", ".") : t;
  return /^-?\d+(\.\d+)?$/.test(normalized) ? normalized : t;
}

/** Kaufmännisch auf Cent runden, negativ symmetrisch wie im Backend (−0,125 → −0,13). */
function cents(value: number): number {
  const rounded = Math.round((Math.abs(value) + Number.EPSILON) * 100) / 100;
  return value < 0 ? -rounded : rounded;
}

/** Betrag mit Vorzeichen: Rabatt als „−15,00 €“, im Storno „+15,00 €“. */
export function formatSignedMoney(value: number | string): string {
  const n = Number(value);
  if (n < 0) return `−${formatMoney(-n)}`;
  return n > 0 ? `+${formatMoney(n)}` : formatMoney(n);
}

/**
 * Einzelpreis ohne Umsatzsteuer wie im Backend (`net_price`): auf Cent, bei feineren
 * Bruttopreisen auf vier Stellen. Für Belege mit Steuerfall (seit 0.96).
 */
export function netPrice(price: number, rate: number): number {
  if (!rate) return price;
  const digits = Math.abs(price * 100 - Math.round(price * 100)) < 1e-6 ? 100 : 10000;
  const net = Math.round(((Math.abs(price) * 100) / (100 + rate) + Number.EPSILON) * digits) / digits;
  return price < 0 ? -net : net;
}

/** Bruttopreis zu einem eingegebenen Nettopreis, auf vier Stellen (für die API). */
export function grossPrice(net: number, rate: number): number {
  return Math.round(((net * (100 + rate)) / 100) * 10000) / 10000;
}

const PRICED: LineKind[] = ["item", "free"];

export type DraftLine = { kind: LineKind; quantity: string; price: string; discount: string; tax: string; service?: boolean };

/**
 * Vorschau der Summen während der Eingabe, gleiche Regeln wie im Backend (calc.py):
 * Position = Menge × Preis − Rabatt (Cent), Zwischensumme seit der letzten, Gesamtrabatt je
 * Steuersatz, Steuer aus brutto herausgerechnet; `untaxed`: Beleg ohne Umsatzsteuer, Preise netto,
 * Waren und Leistungen je für sich gerundet. Verbindlich ist, was die API nach dem Speichern liefert.
 */
const num = (s: string) => Number(fromInput(s) ?? 0) || 0;

export function previewTotals(lines: DraftLine[], discount: string, smallBusiness: boolean, untaxed = false) {
  const net = untaxed && !smallBusiness;
  const lineTotals: (number | null)[] = [];
  const groups = new Map<number, number>();
  let running = 0;
  for (const l of lines) {
    if (PRICED.includes(l.kind)) {
      const price = net ? netPrice(num(l.price), num(l.tax)) : num(l.price);
      const total = cents((num(l.quantity) * price * (100 - num(l.discount))) / 100);
      lineTotals.push(total);
      running += total;
      // ohne Umsatzsteuer: 0 für Waren, -1 für Leistungen (nur zum Runden getrennt)
      const rate = net ? (l.service ? -1 : 0) : smallBusiness ? 0 : num(l.tax);
      groups.set(rate, (groups.get(rate) ?? 0) + total);
    } else if (l.kind === "subtotal") {
      lineTotals.push(cents(running));
      running = 0;
    } else lineTotals.push(null);
  }
  const d = num(discount);
  let gross = 0;
  let vat = 0;
  const vats: { rate: number; vat: number; net: number }[] = [];
  for (const rate of [...groups.keys()].toSorted((a, b) => b - a)) {
    const g = cents(((groups.get(rate) ?? 0) * (100 - d)) / 100);
    const v = rate > 0 ? cents((g * rate) / (100 + rate)) : 0;
    gross += g;
    vat += v;
    if (rate > 0) vats.push({ rate, vat: v, net: cents(g - v) });
  }
  const linesGross = cents([...groups.values()].reduce((a, b) => a + b, 0));
  return {
    lineTotals,
    linesGross,
    discountAmount: cents(linesGross - gross),
    gross: cents(gross),
    vat: cents(vat),
    vats,
  };
}

