import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router";

import { Button } from "./form";

/**
 * Bausteine für Listenseiten (seit 0.35): Suchleiste, Filter-Chips, Seitenblättern und der
 * Zustand der Liste in der Adresse (`useListParams`), damit Zurück und Links funktionieren.
 */

/** Suchfeld mit Lupe; meldet die Eingabe erst nach einer kurzen Pause (`delay` ms). */
export function SearchBar({
  value,
  onSearch,
  label,
  placeholder,
  delay = 300,
  className = "",
}: {
  /** aktueller Suchbegriff (z. B. aus der Adresse) */
  value: string;
  onSearch: (q: string) => void;
  /** Beschriftung für Screenreader, z. B. "Artikel durchsuchen" */
  label: string;
  placeholder?: string;
  delay?: number;
  className?: string;
}) {
  const [text, setText] = useState(value);
  const [synced, setSynced] = useState(value);
  // von außen geändert (z. B. Zurück im Browser): Eingabe übernehmen
  if (value !== synced) {
    setSynced(value);
    setText(value);
  }
  useEffect(() => {
    if (text === value) return;
    const t = setTimeout(() => onSearch(text), delay);
    return () => clearTimeout(t);
  }, [text, value, delay, onSearch]);
  return (
    <label
      className={`flex min-w-[240px] max-w-[380px] flex-1 items-center gap-2 border border-line bg-head px-3 py-2 text-faint focus-within:border-accent ${className}`}
    >
      <Search size={15} aria-hidden="true" />
      <input
        type="search"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={placeholder}
        aria-label={label}
        className="min-w-0 flex-1 border-0 bg-transparent text-text outline-none placeholder:text-faint"
      />
    </label>
  );
}

/** Ein Filter zum An- und Ausschalten (z. B. „Ohne Rechnung“). */
export function FilterChip({
  pressed,
  onClick,
  children,
  count,
}: {
  pressed: boolean;
  onClick: () => void;
  children: ReactNode;
  /** Anzahl hinter dem Text, z. B. offene Einträge */
  count?: number;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 border px-3 py-1.5 text-[12.5px] font-semibold ${
        pressed ? "border-accent bg-card-hover text-accent" : "border-line text-muted hover:text-text"
      }`}
    >
      {children}
      {count !== undefined && <span className="tabular-nums text-faint">{count}</span>}
    </button>
  );
}

export type FilterOption<T extends string> = { value: T | undefined; label: string; count?: number };

/** Gruppe sich ausschließender Filter (z. B. Status); `undefined` = alle. */
export function FilterChips<T extends string>({
  label,
  options,
  value,
  onChange,
  children,
}: {
  label: string;
  options: FilterOption<T>[];
  value: T | undefined;
  onChange: (v: T | undefined) => void;
  /** weitere Chips (z. B. `FilterChip`) in derselben Reihe */
  children?: ReactNode;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map((o) => (
        <FilterChip key={o.label} pressed={value === o.value} count={o.count} onClick={() => onChange(o.value)}>
          {o.label}
        </FilterChip>
      ))}
      {children}
    </div>
  );
}

/** „1–50 von 312“ mit Vor und Zurück; ohne weitere Seite nichts. */
export function Pagination({
  offset,
  limit,
  total,
  onChange,
}: {
  offset: number;
  limit: number;
  total: number;
  onChange: (offset: number) => void;
}) {
  if (total <= limit && offset === 0) return null;
  return (
    <nav aria-label="Seiten" className="flex items-center justify-end gap-2 text-muted">
      <span className="tabular-nums">
        {Math.min(offset + 1, total)}–{Math.min(offset + limit, total)} von {total}
      </span>
      <Button variant="ghost" aria-label="Vorherige Seite" disabled={offset === 0} onClick={() => onChange(Math.max(offset - limit, 0))}>
        <ChevronLeft size={16} aria-hidden="true" />
      </Button>
      <Button variant="ghost" aria-label="Nächste Seite" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
        <ChevronRight size={16} aria-hidden="true" />
      </Button>
    </nav>
  );
}

/**
 * Zustand einer Liste in der Adresse: `get("status")`, `set({ status: "open", ab: null })`
 * (null entfernt). Jede Änderung außer an `ab` (Versatz) springt auf die erste Seite.
 */
export function useListParams() {
  const [params, setParams] = useSearchParams();
  const get = useCallback((key: string) => params.get(key) ?? undefined, [params]);
  const set = useCallback(
    (changes: Record<string, string | null | undefined>) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, v] of Object.entries(changes)) {
            if (v === null || v === undefined || v === "") next.delete(k);
            else next.set(k, v);
          }
          if (!("ab" in changes)) next.delete("ab");
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  const offset = Number(params.get("ab") ?? 0) || 0;
  const setOffset = useCallback((n: number) => set({ ab: n ? String(n) : null }), [set]);
  return { get, set, offset, setOffset };
}
