import { useState } from "react";

import { ApiError, Button, ErrorBox, fromInput, Input, Link, PartyPicker, Select, toInput } from "@auvo/core";

import { type Collected, collectNeeds, formatQty, type Supplier, useOrderMutation } from "./api";

export type NeedLine = {
  item_id: string;
  number: string;
  name: string;
  unit: string;
  missing: string;
  suppliers: Supplier[];
  /** Erklärung unter dem Namen, z. B. Bestand und Grund */
  detail: React.ReactNode;
};

type Choice = { checked: boolean; quantity: string; party: { id: string; display_name: string } | null };

/** Fehlende Artikel ankreuzen, Menge und Lieferant prüfen und in Bestellungen übernehmen. */
export function NeedsTable({ rows, salesOrderId, canWrite }: { rows: NeedLine[]; salesOrderId?: string; canWrite: boolean }) {
  const [edits, setEdits] = useState<Record<string, Partial<Choice>>>({});
  const [done, setDone] = useState<Collected[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const collect = useOrderMutation(collectNeeds);

  function choice(r: NeedLine): Choice {
    const s = r.suppliers[0];
    return {
      checked: Number(r.missing) > 0 && !!s,
      quantity: toInput(r.missing),
      party: s ? { id: s.party_id, display_name: s.party_name } : null,
      ...edits[r.item_id],
    };
  }
  const change = (id: string, values: Partial<Choice>) => setEdits((e) => ({ ...e, [id]: { ...e[id], ...values } }));
  const picked = rows.map((r) => ({ row: r, ...choice(r) })).filter((r) => r.checked);
  const noSupplier = picked.filter((p) => !p.party).length;
  const wrong = picked.filter((p) => !(Number(fromInput(p.quantity)) > 0)).length;

  async function submit() {
    setError(null);
    setDone(null);
    try {
      const result = await collect.mutateAsync(
        picked.map((p) => ({
          party_id: p.party!.id,
          item_id: p.row.item_id,
          quantity: fromInput(p.quantity)!,
          ...(salesOrderId ? { sales_order_id: salesOrderId } : {}),
        })),
      );
      setDone(result);
      setEdits({});
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(Object.values(err.fields)[0] ?? err.message);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <ul className="m-0 flex list-none flex-col p-0">
        {rows.map((r) => {
          const c = choice(r);
          return (
            <li key={r.item_id} className="flex flex-wrap items-start gap-x-4 gap-y-2 border-t border-line-soft py-3 first:border-0">
              <div className="flex min-w-[240px] flex-1 items-start gap-3">
                {canWrite && (
                  <input
                    type="checkbox"
                    className="mt-1 size-4 accent-accent"
                    aria-label={`${r.name} bestellen`}
                    checked={c.checked}
                    onChange={(e) => change(r.item_id, { checked: e.target.checked })}
                  />
                )}
                <div className="min-w-0">
                  <Link to={`/artikel/${r.item_id}`}>
                    <span className="font-mono text-[12px] text-muted">{r.number}</span> {r.name}
                  </Link>
                  <div className="text-[12px] text-muted">{r.detail}</div>
                </div>
              </div>
              {canWrite && c.checked ? (
                <div className="flex flex-wrap items-start gap-3">
                  <div className="w-[96px]">
                    <Input
                      aria-label={`Menge ${r.name}`}
                      inputMode="decimal"
                      value={c.quantity}
                      onChange={(e) => change(r.item_id, { quantity: e.target.value })}
                    />
                  </div>
                  <div className="w-[230px]">
                    <SupplierSelect row={r} value={c.party} onChange={(party) => change(r.item_id, { party })} />
                  </div>
                </div>
              ) : (
                <span className="text-[13px] tabular-nums">
                  {Number(r.missing) > 0 ? <strong>{formatQty(r.missing, r.unit)} fehlen</strong> : <span className="text-good-text">gedeckt</span>}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {done && (
        <div role="status" className="flex flex-col gap-1 border border-line bg-card-hover p-3 text-[13px]">
          {done.map((d) => (
            <span key={d.id}>
              {d.lines === 1 ? "1 Artikel" : `${d.lines} Artikel`} in <Link to={`/bestellungen/${d.id}`}>Bestellung bei {d.party_name}</Link>{" "}
              übernommen (Entwurf).
            </span>
          ))}
        </div>
      )}
      <ErrorBox message={error} />
      {canWrite && rows.length > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" variant="primary" disabled={picked.length === 0 || noSupplier > 0 || wrong > 0 || collect.isPending} onClick={() => void submit()}>
            {picked.length ? `In Bestellungen übernehmen (${picked.length})` : "In Bestellungen übernehmen"}
          </Button>
          <span className="text-[12.5px] text-muted">
            {noSupplier > 0
              ? "Bei angekreuzten Artikeln fehlt der Lieferant."
              : wrong > 0
                ? "Bitte die Mengen prüfen."
                : "Je Lieferant ein Entwurf; bestellt wird noch nichts."}
          </span>
        </div>
      )}
    </div>
  );
}

function SupplierSelect({ row, value, onChange }: { row: NeedLine; value: Choice["party"]; onChange: (p: Choice["party"]) => void }) {
  const known = row.suppliers;
  const [other, setOther] = useState(known.length === 0);
  if (other)
    return (
      <PartyPicker
        label={`Lieferant für ${row.name}`}
        only="supplier"
        value={value}
        onChange={(p) => onChange(p ? { id: p.id, display_name: p.display_name } : null)}
      />
    );
  return (
    <Select
      aria-label={`Lieferant für ${row.name}`}
      value={value?.id ?? ""}
      onChange={(e) => {
        if (e.target.value === "other") {
          setOther(true);
          onChange(null);
          return;
        }
        const s = known.find((x) => x.party_id === e.target.value);
        onChange(s ? { id: s.party_id, display_name: s.party_name } : null);
      }}
    >
      {known.map((s) => (
        <option key={s.party_id} value={s.party_id}>
          {s.party_name}
        </option>
      ))}
      <option value="other">anderer Lieferant …</option>
    </Select>
  );
}
