import { useState } from "react";

import { formatMoney, Input } from "@auvo/core";

import { type ItemHit, useItemSearch } from "./api";

/** Artikel oder Variante suchen und auswählen; mit `grouped` Varianten über ihren Grundartikel. */
export function ItemSearch({
  label,
  disabled,
  grouped,
  onSelect,
}: {
  label: string;
  disabled?: boolean;
  grouped?: boolean;
  onSelect: (hit: ItemHit) => void;
}) {
  const [q, setQ] = useState("");
  const hits = useItemSearch(q, grouped);
  return (
    <div className="relative min-w-[220px] flex-1">
      <Input
        type="search"
        aria-label={label}
        placeholder="Artikel suchen: Nummer, Bezeichnung, EAN …"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {q.trim() && (
        <ul className="absolute z-10 m-0 mt-1 w-full list-none border border-line bg-panel p-1 shadow-lg">
          {hits.isLoading && <li className="px-3 py-2 text-muted">Sucht …</li>}
          {hits.data?.length === 0 && <li className="px-3 py-2 text-muted">Kein Artikel gefunden.</li>}
          {hits.data?.map((h) => (
            <li key={h.id}>
              <button
                type="button"
                disabled={disabled}
                className="flex w-full justify-between gap-3 px-3 py-2 text-left hover:bg-card-hover"
                onClick={() => {
                  onSelect(h);
                  setQ("");
                }}
              >
                <span>
                  <span className="font-mono text-[12px] text-muted">{h.number}</span> {h.name}
                </span>
                <span className="text-muted tabular-nums">{h.has_variants ? "Varianten wählen" : formatMoney(h.price_gross)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
