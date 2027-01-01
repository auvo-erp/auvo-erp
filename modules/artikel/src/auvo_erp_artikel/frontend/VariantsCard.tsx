import { useState } from "react";

import { ApiError, Button, Card, CardTitle, Checkbox, ErrorBox, http, Input, Link, Select } from "@auvo/core";

import {
  type Attribute,
  formatMoney,
  fromInput,
  type Item,
  type Option,
  type SurchargeKind,
  toInput,
  useArtikelMutation,
  useAttributes,
} from "./api";

type Choice = { kind: SurchargeKind; amount: string };
type Choices = Record<string, Choice>;

function fromOptions(options: Option[]): Choices {
  return Object.fromEntries(options.map((o) => [o.value_id, { kind: o.surcharge_kind, amount: toInput(o.surcharge) }]));
}

/** Anzahl der Kombinationen: Produkt der gewählten Ausprägungen je Merkmal. */
export function combinationCount(attributes: Attribute[], chosen: Iterable<string>): number {
  const ids = new Set(chosen);
  const counts = attributes.map((a) => a.values.filter((v) => ids.has(v.id)).length).filter((n) => n > 0);
  return counts.length ? counts.reduce((a, b) => a * b, 1) : 0;
}

/** Varianten: Ausprägungen mit Aufpreis wählen, fehlende Kombinationen erzeugen, einzelne abschalten. */
export function VariantsCard({ item, readOnly }: { item: Item; readOnly: boolean }) {
  const attributes = useAttributes(item.kind);
  const [choices, setChoices] = useState<Choices>(() => fromOptions(item.options));
  const [message, setMessage] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  const saveOptions = useArtikelMutation((body: Option[]) => http.put<Item>(`/api/artikel/items/${item.id}/options`, body));
  const generate = useArtikelMutation(() =>
    http.post<{ created: number; existing: number }>(`/api/artikel/items/${item.id}/variants/generate`),
  );
  const toggle = useArtikelMutation(({ id, archived }: { id: string; archived: boolean }) =>
    http.patch<Item>(`/api/artikel/items/${id}`, { archived }),
  );

  const labels = new Map(
    (attributes.data ?? []).flatMap((a) => a.values.map((v) => [v.id, `${a.name}: ${v.label}`] as const)),
  );
  const count = combinationCount(attributes.data ?? [], Object.keys(choices));
  const update = (valueId: string, choice: Choice | null) => {
    setChoices((c) => {
      const next = { ...c };
      if (choice) next[valueId] = choice;
      else delete next[valueId];
      return next;
    });
    setStatus(null);
  };

  async function run() {
    setMessage(null);
    setStatus(null);
    try {
      await saveOptions.mutateAsync(
        Object.entries(choices).map(([value_id, c]) => ({
          value_id,
          surcharge_kind: c.kind,
          surcharge: fromInput(c.amount) ?? "0",
        })),
      );
      if (count === 0) {
        setStatus("Gespeichert");
        return;
      }
      const r = await generate.mutateAsync(undefined);
      setStatus(
        r.created === 0
          ? "Gespeichert, alle Varianten waren schon da"
          : `Gespeichert, ${r.created} ${r.created === 1 ? "Variante" : "Varianten"} neu angelegt`,
      );
    } catch (err) {
      if (err instanceof ApiError) setMessage(err.message);
      else throw err;
    }
  }

  const busy = saveOptions.isPending || generate.isPending;

  return (
    <Card className="flex flex-col gap-4">
      <CardTitle
        title="Varianten"
        sub="Ausprägungen wählen, Aufpreis in Euro oder Prozent vom Grundpreis. Fehlende Kombinationen werden angelegt, vorhandene bleiben."
      />
      {attributes.isError && <ErrorBox message={attributes.error.message} />}
      {attributes.data?.length === 0 && (
        <p className="m-0 text-muted">
          Noch keine Merkmale. Lege sie unter{" "}
          <Link to="/artikel/merkmale" className="text-accent">
            Merkmale
          </Link>{" "}
          an (z. B. Größe, Farbe).
        </p>
      )}
      {attributes.data?.map((a) => (
        <fieldset key={a.id} disabled={readOnly} className="m-0 flex flex-col gap-2 border border-line-soft p-3">
          <legend className="px-1 text-[12.5px] font-semibold text-muted">{a.name}</legend>
          {a.values.length === 0 && <p className="m-0 text-faint">Keine Ausprägungen.</p>}
          {a.values
            .filter((v) => !v.archived_at || v.id in choices)
            .map((v) => {
              const c = choices[v.id];
              return (
                <div key={v.id} className="flex flex-wrap items-center gap-3">
                  <div className="w-40">
                    <Checkbox
                      label={`${v.label} (${v.code})`}
                      checked={!!c}
                      onChange={(e) => update(v.id, e.target.checked ? { kind: "amount", amount: "" } : null)}
                    />
                  </div>
                  {c && (
                    <>
                      <div className="w-28">
                        <Input
                          aria-label={`Aufpreis ${a.name} ${v.label}`}
                          placeholder="0"
                          value={c.amount}
                          onChange={(e) => update(v.id, { ...c, amount: e.target.value })}
                          inputMode="decimal"
                        />
                      </div>
                      <div className="w-24">
                        <Select
                          aria-label={`Aufpreisart ${a.name} ${v.label}`}
                          value={c.kind}
                          onChange={(e) => update(v.id, { ...c, kind: e.target.value as SurchargeKind })}
                        >
                          <option value="amount">€</option>
                          <option value="percent">%</option>
                        </Select>
                      </div>
                    </>
                  )}
                </div>
              );
            })}
        </fieldset>
      ))}
      <ErrorBox message={message} />
      {!readOnly && (attributes.data?.length ?? 0) > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" onClick={run} disabled={busy}>
            {count > 0 ? `Speichern und Varianten erzeugen (${count} Kombinationen)` : "Speichern"}
          </Button>
          {status && (
            <span role="status" className="text-good-text">
              {status}
            </span>
          )}
        </div>
      )}

      {item.variants.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] border-collapse text-[13px]">
            <thead>
              <tr className="bg-head text-left text-[11px] tracking-[0.08em] text-muted">
                <th className="px-3 py-2 font-semibold">NR.</th>
                <th className="px-3 py-2 font-semibold">VARIANTE</th>
                <th className="px-3 py-2 text-right font-semibold">PREIS BRUTTO</th>
                <th className="px-3 py-2 font-semibold">STATUS</th>
                <th className="px-3 py-2">
                  <span className="sr-only">Aktion</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {item.variants.map((v) => (
                <tr key={v.id} className={`border-t border-line-soft ${v.archived_at ? "opacity-60" : ""}`}>
                  <td className="px-3 py-2 font-mono text-[12.5px]">
                    <Link to={`/artikel/${v.id}`} className="text-text no-underline hover:text-accent">
                      {v.number}
                    </Link>
                  </td>
                  <td className="px-3 py-2" title={v.variant_value_ids.map((id) => labels.get(id) ?? "").join(", ")}>
                    {v.variant_label}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {formatMoney(v.price_gross)}
                    {v.price_manual && <span className="ml-1.5 text-[11px] text-faint">von Hand</span>}
                  </td>
                  <td className="px-3 py-2 text-muted">{v.archived_at ? "abgeschaltet" : "aktiv"}</td>
                  <td className="px-3 py-2 text-right">
                    {!readOnly && (
                      <Button
                        variant="ghost"
                        disabled={toggle.isPending}
                        onClick={() => toggle.mutate({ id: v.id, archived: !v.archived_at })}
                      >
                        {v.archived_at ? "Einschalten" : "Abschalten"}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
