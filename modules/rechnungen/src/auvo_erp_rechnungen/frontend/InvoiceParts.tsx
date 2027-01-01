// Teile der Rechnungsseite: Rechnung aus Auftrag, offene Aufträge, Textbausteine, Abschläge.
import { type FormEvent, useEffect, useState } from "react";

import {
  ApiError,
  Button,
  Card,
  CardTitle,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  formatNumber,
  fromInput,
  http,
  Input,
  Select,
  toInput,
  UNITS,
  useCan,
  useNavigate,
} from "@auvo/core";

import {
  type AdvanceHit,
  type Deduction,
  type Invoice,
  type Kind,
  type PartialLine,
  type TextBlock,
  type TextKind,
  useAdvancesOfParty,
  useOrdersOfParty,
  usePartialState,
  useRechnungenMutation,
} from "./api";

type Choice = Kind | "partial";
const CHOICES: [Choice, string][] = [
  ["invoice", "Rechnung über den ganzen Auftrag (alle Positionen, vereinbarte Preise)"],
  ["partial", "Teilrechnung über einen Teil der Mengen, z. B. eine Lieferung"],
  ["advance", "Abschlagsrechnung über einen Anteil der Auftragssumme"],
  ["final", "Schlussrechnung: alle Positionen, festgeschriebene Abschläge werden abgezogen"],
];

/** Rechnung aus einem Auftrag: ganze Rechnung, Teilrechnung, Abschlag in Prozent oder Schlussrechnung. */
export function FromOrder({ orderId }: { orderId: string }) {
  const navigate = useNavigate();
  const [picked, setKind] = useState<Choice | null>(null);
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const partial = usePartialState(orderId);
  const state = partial.data;
  // läuft der Auftrag schon in Teilen, geht nur noch das
  const kind: Choice = state?.started ? "partial" : (picked ?? "invoice");
  const choices = CHOICES.filter(([c]) => (state?.started ? c === "partial" : c !== "partial" || (state?.allowed && !state.problem)));
  const [percent, setPercent] = useState("30");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const create = useRechnungenMutation((body: unknown) =>
    http.post<Invoice>(`/api/rechnungen/invoices/from-order/${orderId}`, body),
  );
  const open = (state?.lines ?? []).filter((l) => Number(l.open) !== 0);
  useEffect(() => {
    if (state) setAmounts(Object.fromEntries(state.lines.map((l) => [l.line_id, Number(l.suggested) ? toInput(l.suggested) : ""])));
  }, [state]);
  const blocked = kind === "partial" ? state?.problem : null;

  async function run(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      const inv = await create.mutateAsync({
        kind,
        advance_percent: kind === "advance" ? fromInput(percent) : null,
        ...(kind === "partial" && state
          ? { lines: open.map((l) => ({ line_id: l.line_id, quantity: fromInput(amounts[l.line_id] ?? "") ?? "0" })) }
          : {}),
      });
      navigate(`/rechnungen/${inv.id}`, { replace: true });
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <h1 className="m-0 text-xl font-semibold tracking-tight">Rechnung aus Auftrag</h1>
      <Card className="flex flex-col gap-3">
        <form onSubmit={run} className="flex flex-col gap-3" noValidate>
          <div role="radiogroup" aria-label="Art der Rechnung" className="flex flex-col gap-2">
            {choices.map(([value, label]) => (
              <label key={value} className="flex items-center gap-2">
                <input type="radio" name="kind" value={value} checked={kind === value} onChange={() => setKind(value)} />
                {label}
              </label>
            ))}
          </div>
          {kind === "advance" && (
            <div className="w-[180px]">
              <Field label="Anteil %" error={errors.advance_percent}>
                {(id) => <Input id={id} inputMode="decimal" value={percent} onChange={(e) => setPercent(e.target.value)} />}
              </Field>
            </div>
          )}
          {kind === "partial" && state && !blocked && (
            <PartialLines lines={state.lines} open={open} amounts={amounts} errors={errors} onChange={(id, v) => setAmounts((a) => ({ ...a, [id]: v }))} />
          )}
          {blocked && <p className="m-0 text-warn-text">{blocked}</p>}
          <p className="m-0 text-[12.5px] text-muted">
            {kind === "partial"
              ? "Die Rechnung beginnt als Entwurf; das Leistungsdatum kommt aus den Lieferscheinen, ohne Lieferschein aus dem Liefertermin."
              : "Die Rechnung beginnt als Entwurf; Leistungsdatum ist der Liefertermin des Auftrags."}
          </p>
          <ErrorBox message={message} />
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={create.isPending || partial.isLoading || !!blocked}>
              Entwurf anlegen
            </Button>
            <Button variant="ghost" onClick={() => navigate(-1)}>
              Abbrechen
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}

/** Mengen der Teilrechnung: bestellt, geliefert, schon berechnet, jetzt berechnen. */
function PartialLines({
  lines,
  open,
  amounts,
  errors,
  onChange,
}: {
  lines: PartialLine[];
  open: PartialLine[];
  amounts: Record<string, string>;
  errors: Record<string, string>;
  onChange: (id: string, value: string) => void;
}) {
  // mehr berechnet als geliefert ist erlaubt (z. B. Dienstleistungen), aber einen Hinweis wert
  const ahead = open.filter((l) => {
    const now = Number(fromInput(amounts[l.line_id] ?? "") ?? 0);
    return now > 0 && now + Number(l.billed) > Number(l.delivered);
  });
  const cell = "py-1.5 pl-3 text-right tabular-nums";
  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[13px]">
          <thead className="text-[12px] text-muted">
            <tr>
              <th className="pb-1 font-medium">Position</th>
              <th className="hidden pb-1 pl-3 text-right font-medium sm:table-cell">Bestellt</th>
              <th className="hidden pb-1 pl-3 text-right font-medium sm:table-cell">Geliefert</th>
              <th className="hidden pb-1 pl-3 text-right font-medium sm:table-cell">Berechnet</th>
              <th className="pb-1 pl-3 text-right font-medium">Jetzt berechnen</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => {
              const index = open.indexOf(l);
              const error = errors[`lines.${index}.quantity`];
              return (
                <tr key={l.line_id} className="border-t border-line-soft">
                  <td className="py-1.5 break-words">
                    {l.name} <span className="text-[12px] whitespace-nowrap text-muted">{UNITS[l.unit ?? ""] ?? ""}</span>
                    <span className="block text-[12px] text-muted sm:hidden">
                      {formatNumber(l.ordered)} bestellt · {formatNumber(l.delivered)} geliefert · {formatNumber(l.billed)} berechnet
                    </span>
                  </td>
                  <td className={`hidden sm:table-cell ${cell}`}>{formatNumber(l.ordered)}</td>
                  <td className={`hidden sm:table-cell ${cell}`}>{Number(l.delivered) ? formatNumber(l.delivered) : "–"}</td>
                  <td className={`hidden sm:table-cell ${cell}`}>{Number(l.billed) ? formatNumber(l.billed) : "–"}</td>
                  <td className={cell}>
                    {index < 0 ? (
                      "–"
                    ) : (
                      <>
                        <Input
                          aria-label={`Jetzt berechnen: ${l.name}`}
                          aria-invalid={error ? true : undefined}
                          inputMode="decimal"
                          className="ml-auto w-20! text-right"
                          value={amounts[l.line_id] ?? ""}
                          onChange={(e) => onChange(l.line_id, e.target.value)}
                        />
                        {error && <span className="block text-[12px] text-warn-text">{error}</span>}
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {errors.lines && <p className="m-0 text-warn-text">{errors.lines}</p>}
      {ahead.length > 0 && (
        <p className="m-0 text-[12.5px] text-warn-text">
          Mehr als laut Lieferschein geliefert: {ahead.map((l) => l.name).join(", ")}. Bitte nur berechnen, was schon geleistet ist,
          und das Leistungsdatum im Entwurf prüfen.
        </p>
      )}
    </>
  );
}

/** Bestätigte, noch nicht abgerechnete Aufträge des gewählten Kunden. */
export function OrdersOfParty({ partyId }: { partyId: string }) {
  const navigate = useNavigate();
  const orders = useOrdersOfParty(partyId, useCan("auftraege.read"));
  const open = (orders.data ?? []).filter((o) => !o.invoiced);
  if (open.length === 0) return null;
  return (
    <Card className="flex flex-col gap-2">
      <CardTitle title="Auftrag abrechnen" sub="Bestätigte Aufträge dieses Kunden, die noch nicht ganz abgerechnet sind." />
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
        {open.map((o) => (
          <li key={o.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line-soft pt-1.5">
            <span>
              <span className="font-mono text-[12.5px] text-muted">{o.number}</span> {o.subject ?? ""}
              <span className="text-[12.5px] text-muted">
                {" "}
                · {formatDate(o.order_date)} · {formatMoney(o.total_gross)}
              </span>
            </span>
            <Button variant="ghost" onClick={() => navigate(`/rechnungen/neu?auftrag=${o.id}`)}>
              Abrechnen …
            </Button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function TextPicker({ texts, kind, onPick }: { texts: TextBlock[]; kind: TextKind; onPick: (text: string) => void }) {
  const options = texts.filter((t) => t.kind === kind);
  if (options.length === 0) return null;
  return (
    <Select
      aria-label="Textbaustein übernehmen"
      value=""
      onChange={(e) => {
        const t = options.find((x) => x.id === e.target.value);
        if (t) onPick(t.text);
      }}
    >
      <option value="">Textbaustein …</option>
      {options.map((t) => (
        <option key={t.id} value={t.id}>
          {t.name}
        </option>
      ))}
    </Select>
  );
}

type DeductionRow = Pick<Deduction, "advance_id" | "advance_number" | "advance_date" | "gross" | "net" | "vat">;

/** Abschläge einer Schlussrechnung: gewählte und weitere offene Abschläge des Kunden. */
export function DeductionsCard({
  partyId,
  selected,
  current,
  readOnly,
  gross,
  onChange,
  error,
}: {
  partyId: string;
  selected: string[];
  current: DeductionRow[];
  readOnly: boolean;
  gross: number;
  onChange: (ids: string[]) => void;
  error?: string;
}) {
  const advances = useAdvancesOfParty(partyId, !readOnly);
  const rows: DeductionRow[] = [...current];
  for (const a of advances.data ?? ([] as AdvanceHit[])) {
    if (!rows.some((r) => r.advance_id === a.id)) {
      rows.push({ advance_id: a.id, advance_number: a.number, advance_date: a.invoice_date, gross: a.total_gross, net: a.total_net, vat: a.total_vat });
    }
  }
  const chosen = rows.filter((r) => selected.includes(r.advance_id));
  const deducted = chosen.reduce((sum, r) => sum + Number(r.gross), 0);
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Abschläge" sub="Abgezogen werden Brutto, Netto und Umsatzsteuer der Abschlagsrechnungen." />
      {rows.length === 0 && <p className="m-0 text-muted">Keine festgeschriebenen Abschläge für diesen Kunden.</p>}
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
        {rows.map((r) => (
          <li key={r.advance_id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line-soft pt-1.5">
            {readOnly ? (
              <span>
                {r.advance_number} vom {formatDate(r.advance_date)}
              </span>
            ) : (
              <Checkbox
                label={`${r.advance_number} vom ${formatDate(r.advance_date)}`}
                checked={selected.includes(r.advance_id)}
                onChange={(e) =>
                  onChange(e.target.checked ? [...selected, r.advance_id] : selected.filter((x) => x !== r.advance_id))
                }
              />
            )}
            <span className="text-[12.5px] text-muted tabular-nums">
              {formatMoney(r.gross)} (netto {formatMoney(r.net)}, USt {formatMoney(r.vat)})
            </span>
          </li>
        ))}
      </ul>
      {error && <p className="m-0 text-warn-text">{error}</p>}
      <div className="flex justify-end gap-6 border-t border-line pt-2 font-semibold tabular-nums">
        <span>abzüglich {formatMoney(-deducted)}</span>
        <span>Noch zu zahlen {formatMoney(gross - deducted)}</span>
      </div>
    </Card>
  );
}
