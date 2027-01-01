import { X } from "lucide-react";
import { useState } from "react";

import { Button, IconButton, Input, Link } from "@auvo/core";

import { ITEM_SOURCE_LABEL, type LineDraft, useItemSearch } from "./api";

type Changes = Pick<LineDraft, "item_id" | "no_item" | "item_source" | "item_label">;
const CLEAR: Changes = { item_id: null, no_item: false, item_source: null, item_label: null };

/**
 * Artikel einer Position im Entwurf: zugeordnet (mit Herkunft der Zuordnung), ausdrücklich
 * „kein Artikel“ (Versand, Porto) oder offen mit Suche. Beim Buchen lernt das System daraus.
 */
export function ItemPicker({
  line,
  index,
  error,
  onChange,
}: {
  line: LineDraft;
  index: number;
  error?: string;
  onChange: (changes: Changes) => void;
}) {
  const [q, setQ] = useState("");
  const hits = useItemSearch(q);
  const source = line.item_source ? ITEM_SOURCE_LABEL[line.item_source] : null;
  const hint = line.supplier_item_number ? `Art.-Nr. ${line.supplier_item_number}` : null;

  if (line.item_id || line.no_item)
    return (
      <div className="flex min-h-[32px] flex-wrap items-center gap-x-2 text-[12.5px]">
        <span className="text-muted">Artikel:</span>
        {line.item_id ? (
          <Link to={`/artikel/${line.item_id}`}>{line.item_label ?? "Artikel"}</Link>
        ) : (
          <span>kein Artikel</span>
        )}
        {source && <span className="text-muted">({source})</span>}
        {hint && <span className="text-muted">· {hint}</span>}
        <IconButton label={`Position ${index + 1}: Artikelzuordnung lösen`} onClick={() => onChange(CLEAR)}>
          <X size={14} aria-hidden="true" />
        </IconButton>
      </div>
    );

  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-start gap-2">
        <div className="relative min-w-0 flex-1">
          <Input
            type="search"
            aria-label={`Position ${index + 1}: Artikel suchen`}
            aria-invalid={error ? true : undefined}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={hint ? `Artikel suchen (${hint})` : "Artikel suchen: Nummer, Bezeichnung, EAN …"}
          />
          {q.trim() && (
            <ul className="absolute z-10 m-0 mt-1 w-full list-none border border-line bg-panel p-1 shadow-lg">
              {hits.isLoading && <li className="px-3 py-2 text-muted">Sucht …</li>}
              {hits.data?.length === 0 && <li className="px-3 py-2 text-muted">Kein Artikel gefunden.</li>}
              {hits.data?.map((h) => (
                <li key={h.id}>
                  <button
                    type="button"
                    onClick={() => {
                      onChange({ item_id: h.id, no_item: false, item_source: "manual", item_label: `${h.number} ${h.name}` });
                      setQ("");
                    }}
                    className="w-full px-3 py-2 text-left hover:bg-card-hover"
                  >
                    <span className="font-mono text-[12px] text-muted">{h.number}</span> {h.name}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <Button
          type="button"
          variant="ghost"
          onClick={() => onChange({ item_id: null, no_item: true, item_source: "manual", item_label: null })}
        >
          Kein Artikel
        </Button>
      </div>
      {error && <span className="text-[12px] text-warn-text">{error}</span>}
    </div>
  );
}
