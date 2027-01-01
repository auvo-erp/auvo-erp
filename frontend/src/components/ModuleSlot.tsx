import { useQueries } from "@tanstack/react-query";
import { type ReactNode, Suspense } from "react";

import { can, useMe } from "../api/auth";
import type { ListCell } from "../module-api";
import {
  installedListColumns,
  installedSlotCards,
  installedSlotTabs,
  type ModuleListColumn,
  type ModuleSlotCard,
  type ModuleSlotTab,
} from "../modules";
import type { DetailTab } from "./DetailPage";
import { CardBoundary } from "./ModulePartyCards";
import { Card } from "./ui";

/**
 * Karten anderer Module auf der Seite eines Moduls (seit 0.34), z. B. Lager auf der Artikelseite:
 * `<ModuleSlot slot="artikel.item" id={item.id} />`. Nur aktive Module, nur mit Recht, Fehler je
 * Karte abgefangen; ohne Karten wird nichts gezeigt.
 */
export function ModuleSlot({
  slot,
  id,
  cards,
  fallback,
}: {
  slot: string;
  id: string;
  cards?: ModuleSlotCard[];
  /** während des Ladens (Standard: Karte „Lädt …“; `null` z. B. für Kennzahlen im Kopf, seit 0.35.1) */
  fallback?: ReactNode;
}) {
  const me = useMe().data;
  const shown = (cards ?? installedSlotCards(slot)).filter((c) => me?.modules.includes(c.module) && can(me, c.permission));
  if (shown.length === 0) return null;
  return (
    <>
      {shown.map(({ key, module, Component: SlotComponent }) => (
        <CardBoundary key={key} module={module}>
          <Suspense fallback={fallback === undefined ? <Card><p className="m-0 text-muted">Lädt …</p></Card> : fallback}>
            <SlotComponent id={id} />
          </Suspense>
        </CardBoundary>
      ))}
    </>
  );
}

/**
 * Tabs anderer Module für eine Detailseite (seit 0.35), z. B. „Lager“ auf der Artikelseite:
 * `const extra = useSlotTabs("artikel.item", item.id)` und an `DetailTabs` anhängen. Nur aktive
 * Module mit Recht, Fehler je Tab abgefangen.
 */
export function useSlotTabs(slot: string, id: string, tabs?: ModuleSlotTab[]): DetailTab[] {
  const me = useMe().data;
  return (tabs ?? installedSlotTabs(slot))
    .filter((t) => me?.modules.includes(t.module) && can(me, t.permission))
    .map(({ key, label, module, Component: TabComponent }) => ({
      key,
      label,
      render: () => (
        <CardBoundary module={module}>
          <Suspense fallback={<p className="m-0 text-muted">Lädt …</p>}>
            <TabComponent id={id} />
          </Suspense>
        </CardBoundary>
      ),
    }));
}

export type ShownListColumn = { key: string; label: string; align: "left" | "right" };

/**
 * Spalten anderer Module für eine Liste (seit 0.51), z. B. Bestand aus dem Lager in der
 * Artikelliste: `const extra = useListColumns("artikel.items", rows.map((r) => r.id))`, dann je
 * Spalte eine Überschrift und je Zeile `<ListCellView cell={extra.cell(col.key, row.id)} />`.
 * Nur aktive Module mit Recht; scheitert eine Abfrage, bleibt die Spalte leer.
 */
export function useListColumns(
  slot: string,
  ids: string[],
  columns?: ModuleListColumn[],
): { columns: ShownListColumn[]; cell: (column: string, id: string) => ListCell | undefined } {
  const me = useMe().data;
  const shown = (columns ?? installedListColumns(slot)).filter((c) => me?.modules.includes(c.module) && can(me, c.permission));
  const results = useQueries({
    queries: shown.map((c) => ({
      queryKey: ["listColumns", c.key, ids],
      queryFn: () => c.fetch(ids),
      enabled: ids.length > 0,
      retry: false,
    })),
  });
  const values = new Map(shown.map((c, i) => [c.key, results[i]?.data]));
  return {
    columns: shown.map((c) => ({ key: c.key, label: c.label, align: c.align ?? "left" })),
    cell: (column, id) => values.get(column)?.[id],
  };
}

/** Zelle einer Listenspalte eines anderen Moduls (Inhalt, ohne `<td>`). */
export function ListCellView({ cell }: { cell: ListCell | undefined }) {
  if (!cell) return null;
  const tone = cell.tone === "warn" ? "font-semibold text-warn-text" : cell.tone === "muted" ? "text-muted" : "";
  return (
    <span className={tone} title={cell.title}>
      {cell.text}
    </span>
  );
}
