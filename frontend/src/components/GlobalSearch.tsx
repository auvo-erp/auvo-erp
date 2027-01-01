import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { Fragment, type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Link, useNavigate } from "react-router";

import { MIN_SEARCH, searchOptions, type SearchResult } from "../api/search";
import { formatDate, formatMoney } from "../lines/calc";
import { type NavArea, useNavEntries } from "./navEntries";

type Option = {
  key: string;
  to: string;
  title: string;
  number?: string | null;
  subtitle?: string | null;
  meta?: string;
  /** „Alle anzeigen“ unter einer Gruppe */
  more?: boolean;
};
type Group = { key: string; label: string; options: Option[] };

/** Seiten des Menüs, deren Name zum Suchbegriff passt; Anfang des Namens zuerst. */
export function matchPages(areas: NavArea[], q: string): Option[] {
  const wanted = q.toLowerCase();
  const pages = new Map<string, Option>();
  const add = (to: string, title: string, subtitle: string) => {
    if (title.toLowerCase().includes(wanted) && !pages.has(to)) pages.set(to, { key: `page:${to}`, to, title, subtitle });
  };
  for (const a of areas) {
    for (const e of a.entries) {
      for (const t of e.tabs ?? []) add(t.to, t.label, a.label);
      add(e.to, e.label, a.label);
      for (const c of e.children ?? []) add(c.to, c.label, `${a.label} › ${e.label}`);
    }
  }
  const late = (o: Option) => (o.title.toLowerCase().startsWith(wanted) ? 0 : 1);
  return [...pages.values()].toSorted((a, b) => late(a) - late(b)).slice(0, 5);
}

/**
 * Gruppen in der Reihenfolge der Anzeige: genau eingegebene Nummern zuerst (sortiert der Server),
 * dann Seiten, deren Name so beginnt, dann die übrigen Treffer und Seiten.
 */
export function buildGroups(result: SearchResult | undefined, pages: Option[], q: string): Group[] {
  const groups = (result?.groups ?? []).map((g) => {
    const options: Option[] = g.hits.map((h) => ({
      key: `${g.key}:${h.id}`,
      to: h.path,
      title: h.title,
      number: h.number,
      subtitle: h.subtitle,
      meta: [h.status, h.day && formatDate(h.day), h.amount !== null && formatMoney(h.amount)].filter(Boolean).join(" · "),
    }));
    if (g.list_path && g.total > g.hits.length) {
      const to = `${g.list_path}?${new URLSearchParams({ q })}`;
      options.push({ key: `${g.key}:alle`, to, title: `Alle ${g.total} anzeigen`, more: true });
    }
    return { key: g.key, label: g.label, options, exact: g.hits.some((h) => h.exact) };
  });
  if (pages.length === 0) return groups;
  const page = { key: "pages", label: "Seiten", options: pages };
  if (!pages[0].title.toLowerCase().startsWith(q.toLowerCase())) return [...groups, page];
  return [...groups.filter((g) => g.exact), page, ...groups.filter((g) => !g.exact)];
}

/**
 * Suchfeld der Kopfzeile (seit 0.65): Treffer aus Kern und Modulen beim Tippen, Strg+K springt
 * hinein, Pfeiltasten und Enter wählen aus. Auf schmalen Bildschirmen öffnet eine Lupe das Feld
 * über der Kopfzeile.
 */
export function GlobalSearch() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { areas } = useNavEntries();
  const inputRef = useRef<HTMLInputElement>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState(false); // schmaler Bildschirm: Feld eingeblendet
  const [active, setActive] = useState(0);

  // Auf schmalen Bildschirmen ist das Feld erst nach dem Zeichnen sichtbar; sofort zeichnen, damit
  // kein Tastendruck verloren geht und Handys die Tastatur öffnen (nur direkt beim Antippen).
  const focusInput = useCallback(() => {
    flushSync(() => {
      setExpanded(true);
      setOpen(true);
    });
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  const term = text.trim();
  useEffect(() => {
    if (term === q) return;
    const t = setTimeout(() => setQ(term), 200);
    return () => clearTimeout(t);
  }, [term, q]);

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        focusInput();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [focusInput]);

  // Klick oder Fokus außerhalb schließt
  useEffect(() => {
    if (!open) return;
    const onOutside = (e: Event) => {
      if (rootRef.current?.contains(e.target as Node)) return;
      setOpen(false);
      setExpanded(false);
    };
    document.addEventListener("pointerdown", onOutside);
    document.addEventListener("focusin", onOutside);
    return () => {
      document.removeEventListener("pointerdown", onOutside);
      document.removeEventListener("focusin", onOutside);
    };
  }, [open]);

  const search = useQuery({ ...searchOptions(q), placeholderData: keepPreviousData });
  const ready = term.length >= MIN_SEARCH;
  // Ergebnis gehört noch zu einem früheren Suchbegriff
  const stale = term !== q || search.isPlaceholderData || search.isLoading;
  const groups = ready ? buildGroups(search.data, matchPages(areas, term), term) : [];
  const options = groups.flatMap((g) => g.options);
  const current = Math.min(active, options.length - 1);
  const show = open && ready;

  const close = () => {
    setOpen(false);
    setExpanded(false);
  };
  const reset = () => {
    setText("");
    setQ("");
    setActive(0);
    close();
    inputRef.current?.blur();
  };
  const move = (to: number) => {
    if (options.length === 0) return;
    const next = (to + options.length) % options.length;
    setActive(next);
    listRef.current?.querySelector(`#suche-${next}`)?.scrollIntoView?.({ block: "nearest" });
  };

  /** Enter; war das Ergebnis noch unterwegs (schnelles Tippen, Barcodescanner), darauf warten. */
  const submit = async () => {
    if (!ready) return;
    if (!stale) {
      const option = options[current];
      if (!option) return;
      reset();
      void navigate(option.to);
      return;
    }
    const result = await qc.fetchQuery(searchOptions(term)).catch(() => undefined);
    if (!result || inputRef.current?.value.trim() !== term) return;
    const first = buildGroups(result, matchPages(areas, term), term)[0]?.options[0];
    if (!first) return;
    reset();
    void navigate(first.to);
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!show) setOpen(true);
      else move(current + (e.key === "ArrowDown" ? 1 : -1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      void submit();
    } else if (e.key === "Escape") {
      e.preventDefault();
      if (show) close();
      else reset();
    }
  };

  return (
    <>
      <button
        type="button"
        aria-label="Suche öffnen"
        onClick={focusInput}
        className="inline-flex size-10 items-center justify-center text-muted hover:bg-card-hover hover:text-text lg:hidden"
      >
        <Search size={19} aria-hidden="true" />
      </button>
      <div
        ref={rootRef}
        role="search"
        className={`${
          expanded ? "absolute inset-x-0 top-0 z-50 flex h-[60px] items-center bg-panel px-3" : "hidden"
        } lg:relative lg:inset-auto lg:z-auto lg:block lg:h-auto lg:bg-transparent lg:px-0`}
      >
        <label className="flex h-10 w-full items-center gap-2.5 border border-line bg-head px-3.5 text-faint focus-within:border-accent lg:w-[300px] 2xl:w-[360px]">
          <Search size={16} aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            role="combobox"
            aria-label="Suche"
            aria-expanded={show}
            aria-controls="suche-treffer"
            aria-autocomplete="list"
            aria-activedescendant={show && options.length > 0 ? `suche-${current}` : undefined}
            autoComplete="off"
            spellCheck={false}
            maxLength={100}
            placeholder="Kunde, Beleg oder Artikel suchen …"
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setActive(0);
              setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            onKeyDown={onKeyDown}
            className="min-w-0 flex-1 border-0 bg-transparent text-text outline-none! placeholder:text-faint"
          />
          {text ? (
            <button
              type="button"
              aria-label="Suche leeren"
              onClick={() => {
                setText("");
                setQ("");
                inputRef.current?.focus();
              }}
              className="text-faint hover:text-text"
            >
              <X size={16} aria-hidden="true" />
            </button>
          ) : (
            <kbd aria-hidden="true" className="hidden border border-line px-1.5 text-[11px] text-faint lg:inline">
              Strg K
            </kbd>
          )}
        </label>
        {show && (
          <div className="absolute inset-x-0 top-full z-50 max-h-[min(70vh,640px)] overflow-y-auto border border-line bg-card shadow-lg lg:left-auto lg:mt-1 lg:w-[560px]">
            <div id="suche-treffer" ref={listRef} role="listbox" aria-label="Suchtreffer" aria-busy={stale}>
              {groups.map((g) => (
                <div key={g.key} role="group" aria-label={g.label} className={`pb-1.5 ${stale ? "opacity-70" : ""}`}>
                  <div aria-hidden="true" className="px-4 pt-3 pb-1 text-[12px] font-semibold text-faint">
                    {g.label}
                  </div>
                  {g.options.map((o) => {
                    const i = options.indexOf(o);
                    return (
                      <Link
                        key={o.key}
                        id={`suche-${i}`}
                        role="option"
                        aria-selected={i === current}
                        tabIndex={-1}
                        to={o.to}
                        onClick={reset}
                        onMouseMove={() => i !== current && setActive(i)}
                        className={`flex flex-col px-4 py-2 no-underline sm:flex-row sm:items-center sm:justify-between sm:gap-4 ${i === current ? "bg-card-hover" : ""}`}
                      >
                        <OptionText option={o} />
                      </Link>
                    );
                  })}
                </div>
              ))}
            </div>
            <div role="status" className="px-4 empty:hidden">
              {options.length === 0 && !search.isError && <p className="my-4 text-muted">{stale ? "Sucht …" : "Keine Treffer."}</p>}
              {search.isError && <p className="my-4 text-warn-text">Suche nicht möglich: {search.error.message}</p>}
              {!!search.data?.failed.length && !stale && (
                <p className="my-3 text-warn-text">Nicht durchsucht: {search.data.failed.join(", ")}</p>
              )}
            </div>
          </div>
        )}
      </div>
    </>
  );
}

function OptionText({ option: o }: { option: Option }) {
  if (o.more) return <span className="text-[13px] text-accent">{o.title}</span>;
  const second = [o.number, o.subtitle].filter(Boolean);
  return (
    <>
      <span className="max-w-full min-w-0">
        <span className="block truncate font-semibold text-text">{o.title}</span>
        {second.length > 0 && (
          <span className="block truncate text-[12.5px] text-muted">
            {second.map((t, i) => (
              <Fragment key={i}>
                {i > 0 && " · "}
                {t}
              </Fragment>
            ))}
          </span>
        )}
      </span>
      {o.meta && <span className="shrink-0 text-[12.5px] sm:text-right text-muted tabular-nums">{o.meta}</span>}
    </>
  );
}
