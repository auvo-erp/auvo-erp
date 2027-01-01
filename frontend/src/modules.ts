import { type ComponentType, lazy, type LazyExoticComponent } from "react";
import type { RouteObject } from "react-router";

import { gatedPage } from "./components/ModuleGate";
import type { DashboardWidget } from "./dashboard/types";
import type {
  AccountCard,
  ListColumn,
  ModuleRoute,
  PartyAction,
  PartyCard,
  SlotCard,
  SlotTab,
} from "./module-api";

type ModuleIndex = {
  routes?: ModuleRoute[];
  accountCards?: AccountCard[];
  partyActions?: PartyAction[];
  partyCards?: PartyCard[];
  partyStats?: PartyCard[];
  dashboardWidgets?: DashboardWidget[];
  slotCards?: Record<string, SlotCard[]>;
  slotTabs?: Record<string, SlotTab[]>;
  listColumns?: Record<string, ListColumn[]>;
};

function moduleId(file: string): string | undefined {
  return /modules\/([^/]+)\/index\.tsx$/.exec(file)?.[1];
}

/**
 * Routen aus den Frontend-Teilen der Module (Schlüssel: Pfad der index.tsx). Ein Modul darf
 * nur Pfade unter seiner eigenen ID anlegen, damit es keine Kern-Seiten überdeckt.
 */
export function moduleRoutes(found: Record<string, ModuleIndex>): RouteObject[] {
  const routes: RouteObject[] = [];
  for (const [file, mod] of Object.entries(found)) {
    const id = moduleId(file);
    if (!id) continue;
    for (const route of mod.routes ?? []) {
      if (route.path !== id && !route.path.startsWith(`${id}/`)) {
        console.error(`Modul ${id}: Pfad „${route.path}“ liegt nicht unter /${id} und wird ignoriert`);
        continue;
      }
      routes.push({
        path: route.path,
        lazy: async () => {
          const Page = await route.load();
          // nur, wenn das Modul im Mandanten aktiv ist
          return { Component: gatedPage(id, Page) };
        },
      });
    }
  }
  return routes;
}

export type ModulePartyCard = {
  module: string;
  key: string;
  permission: string;
  order: number;
  Component: LazyExoticComponent<ComponentType<{ partyId: string }>>;
};

/** Karten (bzw. Kennzahlen) der Module für die Kundenakte, sortiert nach `order` und Modul. */
export function modulePartyCards(
  found: Record<string, ModuleIndex>,
  kind: "partyCards" | "partyStats" = "partyCards",
): ModulePartyCard[] {
  const cards: ModulePartyCard[] = [];
  for (const [file, mod] of Object.entries(found)) {
    const id = moduleId(file);
    if (!id) continue;
    for (const card of mod[kind] ?? []) {
      cards.push({
        module: id,
        key: `${id}.${card.key}`,
        permission: card.permission,
        order: card.order ?? 100,
        Component: lazy(async () => ({ default: await card.load() })),
      });
    }
  }
  return cards.toSorted((a, b) => a.order - b.order || a.key.localeCompare(b.key));
}

export type ModuleSlotCard = {
  module: string;
  key: string;
  permission: string;
  order: number;
  Component: LazyExoticComponent<ComponentType<{ id: string }>>;
};

/** Karten der Module für einen Platz auf der Seite eines Moduls (seit 0.34), sortiert. Ein
 *  Modul darf seine Karten nicht auf eigene Plätze legen (die zeigt es selbst). */
export function moduleSlotCards(found: Record<string, ModuleIndex>, slot: string): ModuleSlotCard[] {
  const owner = slot.split(".")[0];
  const cards: ModuleSlotCard[] = [];
  for (const [file, mod] of Object.entries(found)) {
    const id = moduleId(file);
    if (!id || id === owner) continue;
    for (const card of mod.slotCards?.[slot] ?? []) {
      cards.push({
        module: id,
        key: `${id}.${card.key}`,
        permission: card.permission,
        order: card.order ?? 100,
        Component: lazy(async () => ({ default: await card.load() })),
      });
    }
  }
  return cards.toSorted((a, b) => a.order - b.order || a.key.localeCompare(b.key));
}

const installed = () => import.meta.glob<ModuleIndex>("./modules/*/index.tsx", { eager: true });

/** Von `auvo-erp modules frontend` kopierte Module (Ordner src/modules, nicht versioniert). */
export function installedModuleRoutes(): RouteObject[] {
  return moduleRoutes(installed());
}

let partyCards: ModulePartyCard[] | null = null;

/** Karten der installierten Module für die Kundenakte (einmal erzeugt, damit `lazy` stabil bleibt). */
export function installedPartyCards(): ModulePartyCard[] {
  partyCards ??= modulePartyCards(installed());
  return partyCards;
}

let partyStats: ModulePartyCard[] | null = null;

/** Kennzahlen der installierten Module für die Übersicht der Kundenakte (seit 0.26). */
export function installedPartyStats(): ModulePartyCard[] {
  partyStats ??= modulePartyCards(installed(), "partyStats");
  return partyStats;
}

/** Widgets der Module für das Dashboard (seit 0.32), je Modul; Schlüssel ohne Punkt. */
export function moduleWidgets(found: Record<string, ModuleIndex>): { module: string; widgets: DashboardWidget[] }[] {
  const out: { module: string; widgets: DashboardWidget[] }[] = [];
  for (const [file, mod] of Object.entries(found)) {
    const id = moduleId(file);
    if (!id || !mod.dashboardWidgets?.length) continue;
    const widgets = mod.dashboardWidgets.filter((w) => {
      const ok = /^[a-z0-9_-]+$/.test(w.key);
      if (!ok) console.error(`Modul ${id}: Widget-Schlüssel „${w.key}“ ungültig, wird ignoriert`);
      return ok;
    });
    out.push({ module: id, widgets });
  }
  return out;
}

export function installedModuleWidgets(): { module: string; widgets: DashboardWidget[] }[] {
  return moduleWidgets(installed());
}

const slotCards = new Map<string, ModuleSlotCard[]>();

/** Karten der installierten Module für einen Platz (einmal je Platz erzeugt, `lazy` bleibt stabil). */
export function installedSlotCards(slot: string): ModuleSlotCard[] {
  let cards = slotCards.get(slot);
  if (!cards) {
    cards = moduleSlotCards(installed(), slot);
    slotCards.set(slot, cards);
  }
  return cards;
}

export type ModulePartyAction = {
  module: string;
  key: string;
  permission?: string;
  order: number;
  Component: LazyExoticComponent<ComponentType<{ partyId: string }>>;
};

/** Aktionen der Module für die Kopfzeile der Kundenakte (seit 0.46), sortiert wie die Parteikarten. */
export function modulePartyActions(found: Record<string, ModuleIndex>): ModulePartyAction[] {
  const actions: ModulePartyAction[] = [];
  for (const [file, mod] of Object.entries(found)) {
    const id = moduleId(file);
    if (!id) continue;
    for (const action of mod.partyActions ?? []) {
      actions.push({
        module: id,
        key: `${id}.${action.key}`,
        permission: action.permission,
        order: action.order ?? 100,
        Component: lazy(async () => ({ default: await action.load() })),
      });
    }
  }
  return actions.toSorted((a, b) => a.order - b.order || a.key.localeCompare(b.key));
}

let partyActions: ModulePartyAction[] | null = null;

/** Aktionen der installierten Module für die Kundenakte (einmal erzeugt, damit `lazy` stabil bleibt). */
export function installedPartyActions(): ModulePartyAction[] {
  partyActions ??= modulePartyActions(installed());
  return partyActions;
}

export type ModuleAccountCard = {
  module: string;
  key: string;
  permission?: string;
  order: number;
  Component: LazyExoticComponent<ComponentType>;
};

/** Karten der Module für die Seite „Mein Konto“ (seit 0.46), sortiert wie die Parteikarten. */
export function moduleAccountCards(found: Record<string, ModuleIndex>): ModuleAccountCard[] {
  const cards: ModuleAccountCard[] = [];
  for (const [file, mod] of Object.entries(found)) {
    const id = moduleId(file);
    if (!id) continue;
    for (const card of mod.accountCards ?? []) {
      cards.push({
        module: id,
        key: `${id}.${card.key}`,
        permission: card.permission,
        order: card.order ?? 100,
        Component: lazy(async () => ({ default: await card.load() })),
      });
    }
  }
  return cards.toSorted((a, b) => a.order - b.order || a.key.localeCompare(b.key));
}

let accountCards: ModuleAccountCard[] | null = null;

/** Karten der installierten Module für „Mein Konto“ (einmal erzeugt, damit `lazy` stabil bleibt). */
export function installedAccountCards(): ModuleAccountCard[] {
  accountCards ??= moduleAccountCards(installed());
  return accountCards;
}

export type ModuleSlotTab = ModuleSlotCard & { label: string };

/** Tabs der Module für einen Platz auf der Seite eines Moduls (seit 0.35), sortiert; wie Karten
 *  nicht auf eigene Plätze. */
export function moduleSlotTabs(found: Record<string, ModuleIndex>, slot: string): ModuleSlotTab[] {
  const owner = slot.split(".")[0];
  const tabs: ModuleSlotTab[] = [];
  for (const [file, mod] of Object.entries(found)) {
    const id = moduleId(file);
    if (!id || id === owner) continue;
    for (const tab of mod.slotTabs?.[slot] ?? []) {
      tabs.push({
        module: id,
        key: `${id}.${tab.key}`,
        label: tab.label,
        permission: tab.permission,
        order: tab.order ?? 100,
        Component: lazy(async () => ({ default: await tab.load() })),
      });
    }
  }
  return tabs.toSorted((a, b) => a.order - b.order || a.key.localeCompare(b.key));
}

const slotTabs = new Map<string, ModuleSlotTab[]>();

export function installedSlotTabs(slot: string): ModuleSlotTab[] {
  let tabs = slotTabs.get(slot);
  if (!tabs) {
    tabs = moduleSlotTabs(installed(), slot);
    slotTabs.set(slot, tabs);
  }
  return tabs;
}

export type ModuleListColumn = Omit<ListColumn, "key" | "order"> & { module: string; key: string; order: number };

/** Spalten der Module für die Liste eines Moduls (seit 0.51), sortiert; wie Karten nicht auf
 *  eigene Plätze. */
export function moduleListColumns(found: Record<string, ModuleIndex>, slot: string): ModuleListColumn[] {
  const owner = slot.split(".")[0];
  const columns: ModuleListColumn[] = [];
  for (const [file, mod] of Object.entries(found)) {
    const id = moduleId(file);
    if (!id || id === owner) continue;
    for (const column of mod.listColumns?.[slot] ?? []) {
      columns.push({ ...column, module: id, key: `${id}.${column.key}`, order: column.order ?? 100 });
    }
  }
  return columns.toSorted((a, b) => a.order - b.order || a.key.localeCompare(b.key));
}

const listColumns = new Map<string, ModuleListColumn[]>();

export function installedListColumns(slot: string): ModuleListColumn[] {
  let columns = listColumns.get(slot);
  if (!columns) {
    columns = moduleListColumns(installed(), slot);
    listColumns.set(slot, columns);
  }
  return columns;
}
