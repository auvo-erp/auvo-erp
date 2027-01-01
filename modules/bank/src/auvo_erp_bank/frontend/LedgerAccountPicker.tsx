import { Pencil } from "lucide-react";
import { useState } from "react";

import { IconButton, Input } from "@auvo/core";

import { useLedgerAccounts } from "./api";

export type LedgerAccount = { number: string; label: string };

/**
 * Konto aus dem Modul Buchhaltung (seit 0.4): zeigt das gewählte Konto, „ändern“ öffnet die Suche nach
 * Nummer oder Bezeichnung. Für Buchungen ohne Beleg und Regeln.
 */
export function LedgerAccountPicker({
  value,
  onChange,
  name,
  error,
}: {
  value: LedgerAccount | null;
  onChange: (account: LedgerAccount | null) => void;
  /** für Screenreader, z. B. „Konto der Buchung“ */
  name: string;
  error?: string;
}) {
  const [open, setOpen] = useState(!value);
  const [q, setQ] = useState("");
  const hits = useLedgerAccounts(q.trim(), open && q.trim() !== "");

  return (
    <div className="flex flex-col gap-1">
      {!open && value && (
        <div className="flex min-h-[32px] flex-wrap items-center gap-x-2">
          <span>
            <span className="font-mono">{value.number}</span> {value.label}
          </span>
          <IconButton label={`${name} ändern`} onClick={() => setOpen(true)}>
            <Pencil size={13} aria-hidden="true" />
          </IconButton>
        </div>
      )}
      {open && (
        <div className="relative">
          <Input
            type="search"
            aria-label={`${name} suchen`}
            aria-invalid={error ? true : undefined}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape" && value) setOpen(false);
            }}
            placeholder="Kontonummer oder Bezeichnung, z. B. 4970 oder Gebühren"
          />
          {q.trim() !== "" && (
            <ul className="absolute z-10 m-0 mt-1 max-h-72 w-full list-none overflow-y-auto border border-line bg-panel p-1 shadow-lg">
              {hits.isLoading && <li className="px-3 py-2 text-muted">Sucht …</li>}
              {hits.data?.length === 0 && <li className="px-3 py-2 text-muted">Kein Konto gefunden.</li>}
              {hits.data?.map((h) => (
                <li key={h.number}>
                  <button
                    type="button"
                    onClick={() => {
                      onChange({ number: h.number, label: h.label });
                      setOpen(false);
                      setQ("");
                    }}
                    className="w-full px-3 py-1.5 text-left hover:bg-card-hover"
                  >
                    <span className="font-mono text-[12px] text-muted">{h.number}</span> {h.label}
                  </button>
                </li>
              ))}
              {value && (
                <li>
                  <button
                    type="button"
                    onClick={() => setOpen(false)}
                    className="w-full px-3 py-1.5 text-left text-muted hover:bg-card-hover"
                  >
                    Abbrechen
                  </button>
                </li>
              )}
            </ul>
          )}
        </div>
      )}
      {error && <span className="text-[12px] text-warn-text">{error}</span>}
    </div>
  );
}
