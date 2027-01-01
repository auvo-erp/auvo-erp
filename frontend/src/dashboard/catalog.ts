import { type ComponentType, lazy, type LazyExoticComponent } from "react";

import { can, type Me, useMe } from "../api/auth";
import type { ConfigValue, WidgetItem } from "../api/dashboard";
import { installedModuleWidgets } from "../modules";
import type { DashboardWidget, WidgetProps } from "./types";
import { CORE_WIDGETS } from "./widgets";

/** Widget mit vollständiger ID ("core.system", "rechnungen.offen") und nachgeladener Komponente. */
export type CatalogWidget = DashboardWidget & {
  id: string;
  module: string;
  Component: LazyExoticComponent<ComponentType<WidgetProps>>;
};

export function catalogEntries(module: string, widgets: DashboardWidget[]): CatalogWidget[] {
  return widgets.map((w) => ({
    ...w,
    id: `${module}.${w.key}`,
    module,
    Component: lazy(async () => ({ default: await w.load() })),
  }));
}

let core: CatalogWidget[] | null = null;
let all: CatalogWidget[] | null = null;

/** Alle Widgets aus Kern und installierten Modulen (einmal erzeugt, damit `lazy` stabil bleibt). */
export function allWidgets(): CatalogWidget[] {
  core ??= catalogEntries("core", CORE_WIDGETS);
  all ??= [...core, ...installedModuleWidgets().flatMap((m) => catalogEntries(m.module, m.widgets))];
  return all;
}

/** Widgets, die der Benutzer nutzen darf: Kern oder aktives Modul, und mit Recht. */
export function visibleWidgets(me: Me | null | undefined, widgets: CatalogWidget[] = allWidgets()): CatalogWidget[] {
  return widgets.filter(
    (w) => (w.module === "core" || me?.modules.includes(w.module)) && (!w.permission || can(me, w.permission)),
  );
}

export function useWidgetCatalog(widgets?: CatalogWidget[]): CatalogWidget[] {
  return visibleWidgets(useMe().data, widgets);
}

/** Einstellungen mit Standardwerten ergänzt (neue Einstellungen eines Widgets greifen so sofort). */
export function withDefaults(widget: DashboardWidget, config: Record<string, ConfigValue>): Record<string, ConfigValue> {
  const out: Record<string, ConfigValue> = {};
  for (const s of widget.settings ?? []) out[s.key] = config[s.key] ?? s.default;
  return { ...config, ...out };
}

export function newItem(widget: DashboardWidget & { id: string }, items: WidgetItem[]): WidgetItem {
  const bottom = items.reduce((m, i) => Math.max(m, i.y + i.h), 0);
  return {
    id: Math.random().toString(36).slice(2, 10),
    widget: widget.id,
    x: 0,
    y: bottom,
    w: widget.size.w,
    h: widget.size.h,
    config: withDefaults(widget, {}),
  };
}

/** Bereiche je Modul aus dem Menü (`group` der Menüeinträge), z. B. rechnungen → ["verkauf"]. */
export function moduleAreas(menu: { module: string; group: string }[]): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const m of menu) if (!(out[m.module] ??= []).includes(m.group)) out[m.module].push(m.group);
  return out;
}

/** Gehört das Widget auf das Dashboard des Bereichs? (`areas` des Widgets, sonst die des Moduls) */
export function inArea(widget: CatalogWidget, area: string, byModule: Record<string, string[]>): boolean {
  return (widget.areas ?? byModule[widget.module] ?? []).includes(area);
}

/** Katalog für ein Dashboard: die Widgets des Bereichs zuerst, sonst in der bisherigen Reihenfolge. */
export function catalogFor(catalog: CatalogWidget[], area: string, byModule: Record<string, string[]>): CatalogWidget[] {
  if (area === "main") return catalog;
  return [...catalog.filter((w) => inArea(w, area, byModule)), ...catalog.filter((w) => !inArea(w, area, byModule))];
}

/**
 * Standardauswahl ohne eigenes Dashboard und ohne Vorlage. Haupt-Dashboard: Schnellzugriff und
 * neue Kunden nebeneinander, darunter für Administratoren (Recht system.modules) der
 * Systemzustand. Bereich (seit 0.40): seine Widgets in Katalogreihenfolge, zeilenweise mit ihrer
 * Standardgröße.
 */
export function defaultItems(catalog: CatalogWidget[], area = "main", byModule: Record<string, string[]> = {}): WidgetItem[] {
  if (area !== "main") return packed(catalog.filter((w) => inArea(w, area, byModule)));
  const places: [string, number, number, number, number][] = [
    ["core.quick", 0, 0, 6, 4],
    ["core.parties", 6, 0, 6, 4],
    ["core.system", 0, 4, 12, 3],
  ];
  return places.flatMap(([id, x, y, w, h]) => {
    const widget = catalog.find((c) => c.id === id);
    return widget ? [{ id: id.replace(".", "-"), widget: id, x, y, w, h, config: withDefaults(widget, {}) }] : [];
  });
}

/** Widgets nacheinander ins 12-Spalten-Raster legen: nebeneinander, solange sie passen. */
function packed(widgets: CatalogWidget[]): WidgetItem[] {
  let x = 0;
  let y = 0;
  let rowH = 0;
  return widgets.map((widget) => {
    const w = Math.min(widget.size.w, 12);
    if (x + w > 12) [x, y, rowH] = [0, y + rowH, 0];
    const item = { id: widget.id.replace(".", "-"), widget: widget.id, x, y, w, h: widget.size.h, config: withDefaults(widget, {}) };
    x += w;
    rowH = Math.max(rowH, widget.size.h);
    return item;
  });
}
