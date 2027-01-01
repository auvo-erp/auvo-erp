import {
  Contact,
  Factory,
  Landmark,
  LayoutGrid,
  type LucideIcon,
  Package,
  Puzzle,
  Settings,
  ShoppingCart,
  Store,
  Truck,
  Users,
} from "lucide-react";

import { can, useMe } from "../api/auth";
import { useMenu, useMenuCounts } from "../api/client";
import { iconFor } from "./icons";
import { inTabs, SYSTEM_SECTIONS, type Tab } from "./sections";

/** Ein Eintrag der Navigation (Seite des Kerns, Seite eines Moduls oder Bereich unter Einstellungen). */
export type NavEntry = {
  to: string;
  label: string;
  icon: LucideIcon;
  end?: boolean;
  tabs?: Tab[];
  /** Unterpunkte (seit 0.39), eingerückt unter diesem Eintrag */
  children?: NavEntry[];
  /** Name außerhalb des Bereichs, z. B. in den Favoriten („Dashboard Verkauf“) */
  longLabel?: string;
  /** Zahl neben dem Eintrag, z. B. fällige Aufgaben (seit 0.68) */
  count?: number;
};

/**
 * Hauptbereich in der Symbolleiste ganz links (seit 0.59, vorher Kopfzeile); sein Dashboard
 * (seit 0.40) und seine Seiten stehen im Untermenü daneben.
 */
export type NavArea = {
  key: string;
  label: string;
  icon: LucideIcon;
  order: number;
  dashboard: NavEntry;
  entries: NavEntry[];
};

/** Symbole und Reihenfolge der Hauptbereiche (Schlüssel wie `MENU_GROUPS` im Backend). */
const AREAS: Record<string, { icon: LucideIcon; order: number; label: string }> = {
  stammdaten: { icon: Contact, order: 50, label: "Stammdaten" },
  einkauf: { icon: ShoppingCart, order: 100, label: "Einkauf" },
  produktion: { icon: Factory, order: 200, label: "Produktion" },
  warenwirtschaft: { icon: Package, order: 300, label: "Warenwirtschaft" },
  verkauf: { icon: Store, order: 400, label: "Verkauf" },
  finanzen: { icon: Landmark, order: 500, label: "Finanzen" },
  weitere: { icon: Puzzle, order: 800, label: "Weitere" },
  system: { icon: Settings, order: 900, label: "Einstellungen" },
};

/** Haupt-Dashboard, oben in der Symbolleiste (seit 0.40) */
export const HOME: NavEntry = { to: "/", label: "Dashboard", icon: LayoutGrid, end: true };

/** Dashboard eines Bereichs (seit 0.40): `/dashboard/<bereich>`, oben in der Sidebar. */
export function areaDashboard(key: string, label: string): NavEntry {
  return { to: `/dashboard/${key}`, label: "Dashboard", longLabel: `Dashboard ${label}`, icon: LayoutGrid, end: true };
}

/** Bezeichnung eines Bereichs (auch ohne geladenes Menü), z. B. für die Überschrift. */
export function areaLabel(key: string): string | undefined {
  return AREAS[key]?.label;
}

/**
 * Hauptbereiche mit den Seiten, die der Benutzer sehen darf: Stammdaten (Kunden, Lieferanten
 * aus dem Kern), die Bereiche der Module aus /api/menu und Einstellungen (Bereiche des Kerns,
 * dann Einträge der Module mit `group="system"`). Bereiche ohne Seiten fehlen. Auch für den
 * Schnellzugriff auf dem Dashboard.
 */
export function useNavEntries() {
  const menu = useMenu();
  const counts = useMenuCounts();
  const me = useMe().data;

  const areas: NavArea[] = [];
  const area = (key: string, label?: string, order?: number) => {
    let a = areas.find((x) => x.key === key);
    if (!a) {
      const def = AREAS[key];
      const name = def?.label ?? label ?? key;
      a = { key, label: name, icon: def?.icon ?? Puzzle, order: def?.order ?? order ?? 800, dashboard: areaDashboard(key, name), entries: [] };
      areas.push(a);
    }
    return a;
  };

  if (can(me, "parties.read")) {
    area("stammdaten").entries.push(
      { to: "/kunden", label: "Kunden", icon: Users },
      { to: "/lieferanten", label: "Lieferanten", icon: Truck },
    );
  }
  const items = menu.data ?? [];
  const paths = new Set(items.map((i) => i.path));
  // Unterpunkte nur, wenn ihr Hauptpunkt sichtbar ist; sonst als normaler Eintrag
  const isChild = (i: (typeof items)[number]) => !!i.parent && i.parent !== i.path && paths.has(i.parent);
  const withCount = (path: string) => (counts[path] > 0 ? { count: counts[path] } : {});
  const toEntry = (i: (typeof items)[number]): NavEntry => {
    const children = items.filter((c) => isChild(c) && c.parent === i.path).map((c) => ({ to: c.path, label: c.label, icon: iconFor(c.icon), ...withCount(c.path) }));
    return { to: i.path, label: i.label, icon: iconFor(i.icon), ...withCount(i.path), ...(children.length > 0 && { children }) };
  };
  for (const item of items) {
    if (item.group === "system" || isChild(item)) continue;
    area(item.group, item.group_label, item.group_order).entries.push(toEntry(item));
  }
  const sections: NavEntry[] = SYSTEM_SECTIONS.map((s) => ({ ...s, tabs: s.tabs.filter((t) => can(me, t.permission)) }))
    .filter((s) => s.tabs.length > 0)
    .map((s) => ({ to: s.tabs[0].to, label: s.label, icon: s.icon as LucideIcon, tabs: s.tabs, ...withCount(s.tabs[0].to) }));
  const moduleSystem = items.filter((i) => i.group === "system" && !isChild(i)).map(toEntry);
  if (sections.length + moduleSystem.length > 0) area("system").entries.push(...sections, ...moduleSystem);

  areas.sort((a, b) => a.order - b.order);
  const all = [HOME, ...areas.flatMap((a) => [a.dashboard, ...flatten(a.entries)])];
  return { menu, areas, all };
}

/** Einträge samt Unterpunkten in einer Liste. */
export function flatten(entries: NavEntry[]): NavEntry[] {
  return entries.flatMap((e) => [e, ...(e.children ?? [])]);
}

/** Wie weit passt die Adresse zu einem Eintrag? 0 = gar nicht, sonst Länge des passenden Pfads. */
function matchLength(e: NavEntry, pathname: string): number {
  const fits = (to: string) => pathname === to || (to !== "/" && pathname.startsWith(`${to}/`));
  if (e.tabs) return inTabs(pathname, e.tabs) ? Math.max(...e.tabs.filter((t) => fits(t.to)).map((t) => t.to.length)) : 0;
  if (e.end) return pathname === e.to ? e.to.length : 0;
  return fits(e.to) ? e.to.length : 0;
}

/**
 * Der Eintrag, zu dem die Adresse gehört: der mit dem längsten passenden Pfad, damit z. B.
 * `/artikel/leistungen` nur „Dienstleistungen“ markiert und nicht auch „Artikel“.
 */
export function activeEntry(entries: NavEntry[], pathname: string): NavEntry | undefined {
  let best: NavEntry | undefined;
  let bestLen = 0;
  for (const e of entries) {
    const len = matchLength(e, pathname);
    if (len > bestLen) [best, bestLen] = [e, len];
  }
  return best;
}

/** Bereich, zu dem die Adresse gehört (keiner auf dem Haupt-Dashboard oder unbekannten Seiten). */
export function activeArea(areas: NavArea[], pathname: string): NavArea | undefined {
  const inArea = (a: NavArea) => [a.dashboard, ...flatten(a.entries)];
  const entry = activeEntry(areas.flatMap(inArea), pathname);
  return entry && areas.find((a) => inArea(a).includes(entry));
}

/**
 * Favoriten (Pfade) zu Einträgen; nicht (mehr) sichtbare werden übersprungen. Außerhalb ihres
 * Bereichs tragen Einträge ihren langen Namen („Dashboard Verkauf“).
 */
export function resolveFavorites(paths: string[], all: NavEntry[]): NavEntry[] {
  return paths
    .map((p) => all.find((e) => e.to === p))
    .filter((e): e is NavEntry => !!e)
    .map((e) => (e.longLabel ? { ...e, label: e.longLabel } : e));
}
