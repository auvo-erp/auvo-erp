import { Pencil } from "lucide-react";
import { useState } from "react";

import { IconButton, Input } from "@auvo/core";

import { ACCOUNT_SOURCE_LABEL, type AccountSource, useAccountSearch } from "./api";

export type AccountChange = { account: string; account_source: AccountSource; account_label: string };

/**
 * Konto einer Position (Modul Buchhaltung): zeigt Konto und Herkunft der Vorbelegung, „ändern“ öffnet
 * die Suche. Im Entwurf und an gebuchten Belegen (die Kontierung bleibt änderbar).
 */
export function AccountPicker({
  account,
  label,
  source,
  index,
  error,
  readOnly,
  onChange,
}: {
  account: string | null | undefined;
  label: string | null | undefined;
  source: AccountSource | null | undefined;
  index: number;
  error?: string;
  readOnly?: boolean;
  onChange: (change: AccountChange) => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const hits = useAccountSearch(q, open);
  const sourceLabel = source ? ACCOUNT_SOURCE_LABEL[source] : null;

  return (
    <div className="flex flex-col gap-1 text-[12.5px]">
      <div className="flex min-h-[32px] flex-wrap items-center gap-x-2">
        <span className="text-muted">Konto:</span>
        {account ? (
          <span>
            <span className="font-mono">{account}</span> {label}
          </span>
        ) : (
          <span className="text-warn-text">fehlt</span>
        )}
        {account && sourceLabel && <span className="text-muted">({sourceLabel})</span>}
        {!readOnly && !open && (
          <IconButton label={`Position ${index + 1}: Konto ändern`} onClick={() => setOpen(true)}>
            <Pencil size={13} aria-hidden="true" />
          </IconButton>
        )}
      </div>
      {open && (
        <div className="relative">
          <Input
            type="search"
            aria-label={`Position ${index + 1}: Konto suchen`}
            aria-invalid={error ? true : undefined}
            value={q}
            autoFocus
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setOpen(false);
            }}
            placeholder="Kontonummer oder Bezeichnung, z. B. 4910 oder Porto"
          />
          <ul className="absolute z-10 m-0 mt-1 max-h-72 w-full list-none overflow-y-auto border border-line bg-panel p-1 shadow-lg">
            {hits.isLoading && <li className="px-3 py-2 text-muted">Sucht …</li>}
            {hits.data?.length === 0 && <li className="px-3 py-2 text-muted">Kein Konto gefunden.</li>}
            {hits.data?.map((h) => (
              <li key={h.number}>
                <button
                  type="button"
                  onClick={() => {
                    onChange({ account: h.number, account_source: "manual", account_label: h.label });
                    setOpen(false);
                    setQ("");
                  }}
                  className="w-full px-3 py-1.5 text-left hover:bg-card-hover"
                >
                  <span className="font-mono text-[12px] text-muted">{h.number}</span> {h.label}
                </button>
              </li>
            ))}
            <li>
              <button type="button" onClick={() => setOpen(false)} className="w-full px-3 py-1.5 text-left text-muted hover:bg-card-hover">
                Abbrechen
              </button>
            </li>
          </ul>
        </div>
      )}
      {error && <span className="text-[12px] text-warn-text">{error}</span>}
    </div>
  );
}
