import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";

import { http, query } from "../api/http";
import type { PartyList, PartyListItem, Role } from "../api/parties";
import { Field, Input } from "./form";
import { IconButton } from "./ui";

export type PartyChoice = Pick<PartyListItem, "id" | "number" | "display_name"> & Partial<PartyListItem>;

/**
 * Kunde oder Lieferant aus dem Stamm wählen (seit 0.35): Suche nach Name, Nummer, Ort; mit
 * Pfeiltasten und Enter bedienbar. Gewählt: Link zur Akte und „anderen wählen“.
 *
 *   <PartyPicker label="Lieferant" only="supplier" value={party} onChange={setParty} />
 */
export function PartyPicker({
  label,
  value,
  onChange,
  only,
  hint,
  error,
  disabled = false,
  placeholder,
}: {
  label: string;
  value: { id: string; display_name: string; number?: string } | null;
  onChange: (party: PartyChoice | null) => void;
  /** nur Kunden, Lieferanten oder Interessenten */
  only?: Role;
  hint?: string;
  error?: string;
  disabled?: boolean;
  placeholder?: string;
}) {
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const listId = useId();
  const term = q.trim();
  const hits = useQuery({
    queryKey: ["parties", "picker", only, term],
    queryFn: () => http.get<PartyList>(`/api/parties${query({ q: term, role: only, limit: 8, offset: 0 })}`),
    enabled: term.length > 0,
  });
  const items = hits.data?.items ?? [];

  if (value)
    return (
      <Field label={label} hint={hint} error={error}>
        {() => (
          <div className="flex min-h-[38px] items-center gap-2">
            <Link to={`/kunden/${value.id}`} className="font-semibold">
              {value.number && <span className="font-mono text-[12px] font-normal text-muted">{value.number} </span>}
              {value.display_name}
            </Link>
            {!disabled && (
              <IconButton label={`Auswahl ändern: ${label}`} onClick={() => onChange(null)}>
                <X size={15} aria-hidden="true" />
              </IconButton>
            )}
          </div>
        )}
      </Field>
    );

  function pick(p: PartyListItem) {
    onChange(p);
    setQ("");
    setActive(0);
  }

  return (
    <Field label={label} hint={hint} error={error}>
      {(fid) => (
        <div className="relative">
          <Input
            id={fid}
            type="search"
            role="combobox"
            aria-expanded={term.length > 0}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={items[active] ? `${listId}-${items[active].id}` : undefined}
            value={q}
            disabled={disabled}
            placeholder={placeholder ?? `${label} suchen …`}
            onChange={(e) => {
              setQ(e.target.value);
              setActive(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setActive((i) => Math.min(i + 1, items.length - 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActive((i) => Math.max(i - 1, 0));
              } else if (e.key === "Enter" && items[active]) {
                e.preventDefault();
                pick(items[active]);
              } else if (e.key === "Escape") setQ("");
            }}
          />
          {term && (
            <div
              id={listId}
              role="listbox"
              aria-label={`Treffer für ${label}`}
              className="absolute z-20 mt-1 w-full border border-line bg-panel p-1 shadow-lg"
            >
              {hits.isLoading && <p className="m-0 px-3 py-2 text-muted">Sucht …</p>}
              {hits.data && items.length === 0 && <p className="m-0 px-3 py-2 text-muted">Nichts gefunden.</p>}
              {items.map((p, i) => (
                <div
                  key={p.id}
                  id={`${listId}-${p.id}`}
                  role="option"
                  tabIndex={-1}
                  aria-selected={i === active}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => pick(p)}
                  onKeyDown={(e) => e.key === "Enter" && pick(p)}
                  className={`flex cursor-pointer justify-between gap-3 px-3 py-2 ${i === active ? "bg-card-hover" : ""}`}
                >
                  <span>
                    <span className="font-mono text-[12px] text-muted">{p.number}</span> {p.display_name}
                  </span>
                  <span className="text-muted">{p.city ?? ""}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </Field>
  );
}
