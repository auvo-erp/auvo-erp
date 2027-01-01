import { ArrowDown, ArrowUp, Heading, Plus, Sigma, Text, Trash2 } from "lucide-react";
import { useState } from "react";

import { useQuery } from "@tanstack/react-query";

import { Card, CardTitle } from "../components/ui";
import { Button, Checkbox, Field, Input, Select, Textarea } from "../components/form";
import {
  type DocumentLine,
  formatMoney,
  formatSignedMoney,
  formatNumber,
  fromInput,
  grossPrice,
  type LineInput,
  type LineItemHit,
  type LineKind,
  netPrice,
  TAX_RATES,
  toInput,
  UNITS,
} from "./calc";

/** Textbaustein, der als Textposition eingefügt werden kann. */
export type LineText = { id: string; name: string; text: string };

/** Zeile im Editor (Eingaben als Text). */
export type LineRow = {
  key: number;
  /** gespeicherte Position; neue Zeilen haben keine (seit 0.84) */
  id?: string;
  kind: LineKind;
  item_id: string | null;
  item_number: string | null;
  name: string;
  description: string;
  quantity: string;
  unit: string;
  price: string;
  // false: Preis aus dem Artikel (Staffel), wird beim Speichern ermittelt
  manual: boolean;
  discount: string;
  tax: string;
  /** nach Kundenvorgabe angefertigt (seit 0.86) */
  customMade?: boolean;
  /** Leistung statt Ware (seit 0.96); leer: laut Artikel */
  service?: boolean;
  /** Eingabe des Nettopreises bei Belegen ohne Umsatzsteuer; `price` bleibt brutto */
  netInput?: string;
};

let nextKey = 0;

export function newLineRow(kind: LineKind, values: Partial<LineRow> = {}): LineRow {
  return {
    key: nextKey++,
    kind,
    item_id: null,
    item_number: null,
    name: "",
    description: "",
    quantity: "1",
    unit: "C62",
    price: "",
    manual: true,
    discount: "",
    tax: "19",
    ...values,
  };
}

export function lineRowFromLine(l: DocumentLine): LineRow {
  return newLineRow(l.kind, {
    id: l.id,
    item_id: l.item_id,
    item_number: l.item_number,
    name: l.name ?? "",
    description: l.description ?? "",
    quantity: toInput(l.quantity),
    unit: l.unit ?? "C62",
    price: toInput(l.unit_price_gross),
    manual: l.price_manual,
    discount: Number(l.discount_percent) ? toInput(l.discount_percent) : "",
    tax: String(Number(l.tax_rate)),
    customMade: l.custom_made,
    service: l.is_service,
  });
}

export function lineRowFromItem(i: LineItemHit): LineRow {
  return newLineRow("item", {
    item_id: i.id,
    item_number: i.number,
    name: i.name,
    // die Artikelbeschreibung gehört nicht auf Belege; eigener Positionstext bleibt möglich
    unit: i.unit,
    price: toInput(i.price_gross),
    manual: false,
    tax: String(Number(i.tax_rate)),
  });
}

/** Zeilen für die API; Artikelpreise ohne eigene Angabe ermittelt das Backend (Staffel). */
const text = (v: string) => v.trim() || null;

/** Positionsnummer je Zeile (nur Zeilen mit Preis werden gezählt, sonst 0). */
export function positionNumbers(rows: { kind: LineKind }[]): number[] {
  let pos = 0;
  return rows.map((r) => (r.kind === "item" || r.kind === "free" ? ++pos : 0));
}

export function linesPayload(rows: LineRow[]): LineInput[] {
  return rows.map((r) => {
    if (r.kind === "subtotal") return { kind: r.kind };
    if (r.kind === "text" || r.kind === "heading") {
      return { kind: r.kind, name: text(r.name), description: text(r.description) };
    }
    return {
      kind: r.kind,
      item_id: r.kind === "item" ? r.item_id : null,
      name: text(r.name),
      description: text(r.description),
      quantity: fromInput(r.quantity) ?? "0",
      unit: r.unit,
      unit_price_gross: r.kind === "item" && !r.manual ? null : (fromInput(r.price) ?? "0"),
      discount_percent: fromInput(r.discount) ?? "0",
      tax_rate: Number(r.tax),
      ...(r.customMade === undefined ? {} : { custom_made: r.customMade }),
      ...(r.service === undefined ? {} : { is_service: r.service }),
    };
  });
}

function ItemPicker({ search, onPick }: { search: ItemSearch; onPick: (item: LineItemHit) => void }) {
  const [q, setQ] = useState("");
  const hits = useQuery({
    queryKey: ["line-items", search.key, q],
    queryFn: () => search.fn(q),
    enabled: q.trim().length > 0,
  });
  return (
    <div className="relative max-w-[480px] flex-1">
      <Input
        type="search"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Artikel suchen: Nummer, Bezeichnung, EAN …"
        aria-label="Artikel suchen und hinzufügen"
      />
      {q.trim() && (
        <ul className="absolute z-10 m-0 mt-1 w-full list-none border border-line bg-panel p-1 shadow-lg">
          {hits.isLoading && <li className="px-3 py-2 text-muted">Sucht …</li>}
          {hits.data?.length === 0 && <li className="px-3 py-2 text-muted">Kein Artikel gefunden.</li>}
          {hits.data?.map((i) => (
            <li key={i.id}>
              <button
                type="button"
                onClick={() => {
                  onPick(i);
                  setQ("");
                }}
                className="flex w-full items-baseline justify-between gap-3 px-3 py-2 text-left hover:bg-card-hover"
              >
                <span>
                  <span className="font-mono text-[12px] text-muted">{i.number}</span> {i.name}
                </span>
                <span className="text-muted tabular-nums">
                  {formatMoney(i.price_gross)} / {i.unit_label ?? UNITS[i.unit] ?? i.unit}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Artikelsuche des Moduls, z. B. { key: "angebote", fn: (q) => http.get(`/api/angebote/items?q=…`) }. */
export type ItemSearch = { key: string; fn: (q: string) => Promise<LineItemHit[]> };

type Props = {
  rows: LineRow[];
  onChange: (rows: LineRow[]) => void;
  /** Summe je Zeile (Vorschau aus previewTotals oder gespeicherte Werte) */
  totals: (number | null)[];
  /** Fehler der API, Schlüssel "lines.<index>.<feld>" */
  errors: Record<string, string>;
  itemSearch: ItemSearch;
  /** Textbausteine für Textpositionen */
  texts?: LineText[];
  readOnly: boolean;
  /** Häkchen „individuell angefertigt“ je Position zeigen (seit 0.86) */
  customMade?: boolean;
  /** Beleg ohne Umsatzsteuer (seit 0.96): Preise netto; „supply“: Ware oder Leistung je Position */
  untaxed?: "plain" | "supply" | null;
};

/** Nettopreis einer Zeile für die Anzeige. */
function shownNet(r: LineRow): string {
  if (r.netInput !== undefined) return r.netInput;
  const price = fromInput(r.price);
  if (price === null || Number.isNaN(Number(price))) return r.price;
  return toInput(String(netPrice(Number(price), Number(r.tax))));
}

function netChange(r: LineRow, value: string): Partial<LineRow> {
  const net = fromInput(value);
  const valid = net !== null && !Number.isNaN(Number(net));
  return {
    netInput: value,
    price: valid ? toInput(String(grossPrice(Number(net), Number(r.tax)))) : value,
    manual: true,
  };
}

/**
 * Positionen eines Belegs bearbeiten: Artikel suchen, freie Positionen, Überschriften, Texte,
 * Zwischensummen, Reihenfolge. Die Summen rechnet die Seite (previewTotals).
 */
export function LinesEditor({ rows, onChange, totals, errors, itemSearch, texts = [], readOnly, customMade = false, untaxed = null }: Props) {
  const update = (key: number, changes: Partial<LineRow>) =>
    onChange(rows.map((r) => (r.key === key ? { ...r, ...changes } : r)));
  const move = (index: number, by: number) => {
    const next = [...rows];
    const [r] = next.splice(index, 1);
    next.splice(index + by, 0, r);
    onChange(next);
  };
  const add = (row: LineRow) => onChange([...rows, row]);
  const err = (index: number, field: string) => errors[`lines.${index}.${field}`];
  const positions = positionNumbers(rows);

  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Positionen" sub={`Preise ${untaxed ? "netto, ohne Umsatzsteuer" : "brutto"}. Artikelpreise mit Staffel werden beim Speichern ermittelt.`} />
      {rows.length === 0 && <p className="m-0 text-muted">Noch keine Positionen.</p>}
      <ol className="m-0 flex list-none flex-col gap-2 p-0">
        {rows.map((r, i) => {
          const priced = r.kind === "item" || r.kind === "free";
          const pos = positions[i];
          const label = priced ? `Position ${pos}` : r.kind === "subtotal" ? "Zwischensumme" : r.kind === "heading" ? "Überschrift" : "Text";
          return (
            <li key={r.key} className="border border-line-soft bg-head p-3" aria-label={label}>
              <div className="flex items-start gap-3">
                <span className="w-7 pt-2 text-right font-mono text-[12px] text-muted">{priced ? pos : ""}</span>
                <div className="flex min-w-0 flex-1 flex-col gap-2">
                  {r.kind === "subtotal" && (
                    <div className="flex justify-between pt-2 font-semibold">
                      <span>Zwischensumme</span>
                      <span className="tabular-nums">{formatMoney(totals[i])}</span>
                    </div>
                  )}
                  {r.kind === "heading" && (
                    <Field label="Überschrift" error={err(i, "name")}>
                      {(id) => <Input id={id} value={r.name} maxLength={200} onChange={(e) => update(r.key, { name: e.target.value })} />}
                    </Field>
                  )}
                  {r.kind === "text" && (
                    <Field label="Text" error={err(i, "name") ?? err(i, "description")}>
                      {(id) => (
                        <Textarea id={id} rows={2} value={r.description} onChange={(e) => update(r.key, { description: e.target.value })} />
                      )}
                    </Field>
                  )}
                  {priced && (
                    <>
                      <div
                        className={`grid items-start gap-2 ${
                          untaxed === "supply"
                            ? "md:grid-cols-[1fr_80px_110px_100px_80px_130px_110px]"
                            : "md:grid-cols-[1fr_90px_120px_110px_80px_90px_110px]"
                        }`}
                      >
                        <Field
                          label={r.kind === "item" ? `Artikel ${r.item_number ?? ""}` : "Bezeichnung"}
                          error={err(i, "name") ?? err(i, "item_id")}
                        >
                          {(id) => <Input id={id} value={r.name} maxLength={200} onChange={(e) => update(r.key, { name: e.target.value })} />}
                        </Field>
                        <Field label="Menge" error={err(i, "quantity")}>
                          {(id) => (
                            <Input id={id} inputMode="decimal" value={r.quantity} onChange={(e) => update(r.key, { quantity: e.target.value })} />
                          )}
                        </Field>
                        <Field label="Einheit" error={err(i, "unit")}>
                          {(id) => (
                            <Select id={id} value={r.unit} onChange={(e) => update(r.key, { unit: e.target.value })}>
                              {Object.entries(UNITS).map(([code, l]) => (
                                <option key={code} value={code}>
                                  {l}
                                </option>
                              ))}
                            </Select>
                          )}
                        </Field>
                        <Field
                          label={untaxed ? "Preis netto €" : "Preis €"}
                          error={err(i, "unit_price_gross")}
                          hint={r.kind === "item" ? (r.manual ? "eigener Preis" : "aus Artikel") : undefined}
                        >
                          {(id) => (
                            <Input
                              id={id}
                              inputMode="decimal"
                              value={untaxed ? shownNet(r) : r.price}
                              onChange={(e) =>
                                update(
                                  r.key,
                                  untaxed
                                    ? netChange(r, e.target.value)
                                    : { price: e.target.value, manual: true, netInput: undefined },
                                )
                              }
                            />
                          )}
                        </Field>
                        <Field label="Rabatt %" error={err(i, "discount_percent")}>
                          {(id) => (
                            <Input id={id} inputMode="decimal" value={r.discount} onChange={(e) => update(r.key, { discount: e.target.value })} />
                          )}
                        </Field>
                        {untaxed === "supply" ? (
                          <Field label="Art" error={err(i, "is_service")}>
                            {(id) => (
                              <Select
                                id={id}
                                value={r.service === undefined ? "" : r.service ? "service" : "product"}
                                onChange={(e) =>
                                  update(r.key, { service: e.target.value === "" ? undefined : e.target.value === "service" })
                                }
                              >
                                {(r.service === undefined || r.kind === "item") && (
                                  <option value="">{r.kind === "item" ? "laut Artikel" : "Ware"}</option>
                                )}
                                {(r.service !== undefined || r.kind === "item") && <option value="product">Ware</option>}
                                <option value="service">Leistung</option>
                              </Select>
                            )}
                          </Field>
                        ) : untaxed ? (
                          <div className="flex flex-col gap-1.5">
                            <span className="text-[12.5px] text-muted">USt.</span>
                            <span className="py-2">ohne</span>
                          </div>
                        ) : (
                          <Field label="USt." error={err(i, "tax_rate")}>
                            {(id) => (
                              <Select id={id} value={r.tax} onChange={(e) => update(r.key, { tax: e.target.value })}>
                                {TAX_RATES.map((t) => (
                                  <option key={t} value={String(t)}>
                                    {t} %
                                  </option>
                                ))}
                              </Select>
                            )}
                          </Field>
                        )}
                        <div className="flex flex-col gap-1.5">
                          <span className="text-[12.5px] text-muted">Gesamt</span>
                          <span className="py-2 text-right font-semibold tabular-nums">{formatMoney(totals[i])}</span>
                        </div>
                      </div>
                      <Field label="Beschreibung" error={err(i, "description")}>
                        {(id) => (
                          <Textarea id={id} rows={2} value={r.description} onChange={(e) => update(r.key, { description: e.target.value })} />
                        )}
                      </Field>
                      {customMade && (
                        <Checkbox
                          label="Individuell angefertigt (kein Widerrufsrecht)"
                          checked={r.customMade ?? false}
                          onChange={(e) => update(r.key, { customMade: e.target.checked })}
                        />
                      )}
                      {r.kind === "item" && r.manual && (
                        <div>
                          <Button variant="ghost" onClick={() => update(r.key, { manual: false, netInput: undefined })}>
                            Preis wieder aus dem Artikel
                          </Button>
                        </div>
                      )}
                    </>
                  )}
                </div>
                {!readOnly && (
                  <div className="flex flex-col gap-1">
                    <Button variant="ghost" className="px-2" aria-label={`${label} nach oben`} disabled={i === 0} onClick={() => move(i, -1)}>
                      <ArrowUp size={14} aria-hidden="true" />
                    </Button>
                    <Button
                      variant="ghost"
                      className="px-2"
                      aria-label={`${label} nach unten`}
                      disabled={i === rows.length - 1}
                      onClick={() => move(i, 1)}
                    >
                      <ArrowDown size={14} aria-hidden="true" />
                    </Button>
                    <Button
                      variant="ghost"
                      className="px-2"
                      aria-label={`${label} entfernen`}
                      onClick={() => onChange(rows.filter((x) => x.key !== r.key))}
                    >
                      <Trash2 size={14} aria-hidden="true" />
                    </Button>
                  </div>
                )}
              </div>
            </li>
          );
        })}
      </ol>
      {!readOnly && (
        <div className="flex flex-wrap items-start gap-2">
          <ItemPicker search={itemSearch} onPick={(item) => add(lineRowFromItem(item))} />
          <Button onClick={() => add(newLineRow("free"))}>
            <Plus size={15} aria-hidden="true" /> Freie Position
          </Button>
          <Button variant="ghost" onClick={() => add(newLineRow("heading"))}>
            <Heading size={15} aria-hidden="true" /> Überschrift
          </Button>
          <Button variant="ghost" onClick={() => add(newLineRow("text"))}>
            <Text size={15} aria-hidden="true" /> Text
          </Button>
          <Button variant="ghost" onClick={() => add(newLineRow("subtotal"))}>
            <Sigma size={15} aria-hidden="true" /> Zwischensumme
          </Button>
          {texts.length > 0 && (
            <div className="w-56">
              <Select
                aria-label="Textbaustein als Position einfügen"
                value=""
                onChange={(e) => {
                  const t = texts.find((x) => x.id === e.target.value);
                  if (t) add(newLineRow("text", { description: t.text }));
                }}
              >
                <option value="">Textbaustein einfügen …</option>
                {texts.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </Select>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

type TotalsProps = {
  linesGross: number | string;
  discountAmount: number | string;
  gross: number | string;
  vats: { rate: number | string; net: number | string; vat: number | string }[];
  smallBusiness: boolean;
  /** Beleg ohne Umsatzsteuer (seit 0.96) */
  untaxed?: boolean;
};

/** Summenblock eines Belegs: Summe und Rabatt (nur mit Rabatt), Gesamtbetrag, Steuer je Satz. */
export function LineTotals({ linesGross, discountAmount, gross, vats, smallBusiness, untaxed = false }: TotalsProps) {
  return (
    <dl className="m-0 grid grid-cols-[1fr_auto] gap-x-6 gap-y-1 text-right tabular-nums">
      {Number(discountAmount) !== 0 && (
        <>
          <dt className="text-muted">Summe Positionen</dt>
          <dd className="m-0">{formatMoney(linesGross)}</dd>
          <dt className="text-muted">Rabatt</dt>
          <dd className="m-0">{formatSignedMoney(-Number(discountAmount))}</dd>
        </>
      )}
      <dt className="font-semibold">Gesamtbetrag</dt>
      <dd className="m-0 font-semibold">{formatMoney(gross)}</dd>
      {vats
        .filter((v) => Number(v.rate))
        .map((v) => (
          <div key={String(v.rate)} className="contents">
            <dt className="text-[12.5px] text-muted">
              enthaltene USt. {formatNumber(v.rate)} % auf {formatMoney(v.net)}
            </dt>
            <dd className="m-0 text-[12.5px] text-muted">{formatMoney(v.vat)}</dd>
          </div>
        ))}
      {smallBusiness && (
        <dd className="col-span-2 m-0 text-[12.5px] text-muted">Kleinunternehmer: keine Umsatzsteuer ausgewiesen</dd>
      )}
      {untaxed && !smallBusiness && (
        <dd className="col-span-2 m-0 text-[12.5px] text-muted">Ohne Umsatzsteuer, der Grund steht auf dem Beleg</dd>
      )}
    </dl>
  );
}
