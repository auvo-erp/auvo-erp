import { Grid3x3, X } from "lucide-react";
import { useState } from "react";

import { Button, ErrorBox, Field, formatMoney, formatNumber, fromInput, IconButton, Input } from "@auvo/core";

import { type ItemHit, useItemSearch, useVariants, type VariantCell } from "./api";

export type Picked = { item: Omit<ItemHit, "variants">; quantity: string };

/** Artikel suchen und hinzufügen; Artikel mit Varianten öffnen ein Raster (Farbe × Größe). */
export function ItemAdd({ partyId, onAdd }: { partyId: string | null; onAdd: (picked: Picked[]) => void }) {
  const [q, setQ] = useState("");
  const [base, setBase] = useState<string | null>(null);
  const hits = useItemSearch(q, partyId);
  if (base)
    return (
      <VariantGrid
        itemId={base}
        partyId={partyId}
        onClose={() => setBase(null)}
        onAdd={(picked) => {
          onAdd(picked);
          setBase(null);
          setQ("");
        }}
      />
    );
  const open = q.trim().length > 1;
  return (
    <div className="border-t border-line-soft pt-3">
      <Field label="Artikel hinzufügen" hint="Nummer, Bezeichnung, EAN oder Nummer beim Lieferanten">
        {(id) => <Input id={id} type="search" value={q} autoComplete="off" onChange={(e) => setQ(e.target.value)} />}
      </Field>
      {open && hits.error && <ErrorBox message={hits.error.message} />}
      {open && hits.data?.length === 0 && <p className="mt-2 mb-0 text-muted">Kein bestellbarer Artikel gefunden.</p>}
      {open && !!hits.data?.length && (
        <ul className="mt-2 mb-0 flex list-none flex-col border border-line p-0" aria-label="Gefundene Artikel">
          {hits.data.map((h) => (
            <li key={h.id} className="border-b border-line-soft last:border-0">
              <button
                type="button"
                className="flex w-full flex-wrap items-baseline gap-x-3 border-0 bg-transparent px-3 py-2 text-left text-text hover:bg-card-hover"
                onClick={() => {
                  if (h.variants > 0) {
                    setBase(h.id);
                    return;
                  }
                  onAdd([{ item: h, quantity: "1" }]);
                  setQ("");
                }}
              >
                <span className="font-mono text-[12px] text-muted">{h.number}</span>
                <span className="min-w-0 flex-1">{h.name}</span>
                <span className="text-[12px] text-muted">
                  {h.variants > 0 ? (
                    <span className="inline-flex items-center gap-1">
                      <Grid3x3 size={13} aria-hidden="true" /> {h.variants} Varianten
                    </span>
                  ) : (
                    [h.supplier_number, h.price_net && formatMoney(h.price_net)].filter(Boolean).join(" · ")
                  )}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Mengen für mehrere Varianten auf einmal: Zeilen = erstes Merkmal, Spalten = zweites. */
function VariantGrid({
  itemId,
  partyId,
  onAdd,
  onClose,
}: {
  itemId: string;
  partyId: string | null;
  onAdd: (picked: Picked[]) => void;
  onClose: () => void;
}) {
  const q = useVariants(itemId, partyId);
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  if (q.isLoading) return <p className="text-muted">Lädt …</p>;
  if (q.error || !q.data) return <ErrorBox message={q.error?.message ?? "Artikel nicht gefunden"} />;
  const { name, axes, values, items } = q.data;
  const picked = items.flatMap((item) => {
    const quantity = fromInput(amounts[item.id] ?? "");
    return quantity && Number(quantity) > 0 ? [{ item, quantity }] : [];
  });
  const sum = picked.reduce((n, p) => n + Number(p.quantity), 0);

  function cell(item: VariantCell | undefined, label: string) {
    if (!item) return <span className="text-faint">–</span>;
    return (
      <>
        <Input
          aria-label={`Menge ${label}`}
          inputMode="decimal"
          className="w-[68px]"
          value={amounts[item.id] ?? ""}
          onChange={(e) => setAmounts((a) => ({ ...a, [item.id]: e.target.value }))}
        />
        {item.available !== null && <div className="mt-0.5 text-[11px] text-faint">frei {formatNumber(item.available)}</div>}
      </>
    );
  }

  return (
    <section aria-label={`Varianten von ${name}`} className="flex flex-col gap-3 border border-line p-3">
      <div className="flex items-center justify-between gap-3">
        <h3 className="m-0 text-[14px] font-semibold">{name}: Mengen je Variante</h3>
        <IconButton label="Raster schließen" onClick={onClose}>
          <X size={15} aria-hidden="true" />
        </IconButton>
      </div>
      <div className="overflow-x-auto">
        {axes.length === 2 ? (
          <table className="border-collapse text-[13px]">
            <thead>
              <tr className="text-left text-[12px] text-muted">
                <th className="sticky left-0 bg-card pr-3 pb-1 font-medium">{axes[0]}</th>
                {values[1].map((v) => (
                  <th key={v} className="pr-2 pb-1 font-medium">
                    {v}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {values[0].map((row) => (
                <tr key={row} className="border-t border-line-soft">
                  <th scope="row" className="sticky left-0 bg-card py-1.5 pr-3 text-left font-medium">
                    {row}
                  </th>
                  {values[1].map((col) => (
                    <td key={col} className="py-1.5 pr-2 align-top">
                      {cell(
                        items.find((i) => i.options[0] === row && i.options[1] === col),
                        `${row} ${col}`,
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <ul className="m-0 flex list-none flex-wrap gap-3 p-0">
            {items.map((i) => {
              const label = i.options.filter(Boolean).join(" / ") || i.number;
              return (
                <li key={i.id}>
                  <div className="mb-1 text-[12px] text-muted">{label}</div>
                  {cell(i, label)}
                </li>
              );
            })}
          </ul>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" variant="primary" disabled={picked.length === 0} onClick={() => onAdd(picked)}>
          {picked.length === 0 ? "Übernehmen" : `${formatNumber(sum)} Stück übernehmen`}
        </Button>
      </div>
    </section>
  );
}
