import type { ComponentType } from "react";

import type { ConfigValue } from "../api/dashboard";

export type { ConfigValue };

/** Einstellung eines Widgets; das Zahnrad im Bearbeitungsmodus zeigt daraus ein Formular. */
export type WidgetSetting =
  | { key: string; label: string; type: "select"; options: { value: string; label: string }[]; default: string }
  | { key: string; label: string; type: "number"; min?: number; max?: number; default: number }
  | { key: string; label: string; type: "text"; default: string }
  /** Datum als "2026-01-31" (seit 0.75) */
  | { key: string; label: string; type: "date"; default: string }
  | { key: string; label: string; type: "boolean"; default: boolean };

/** Was die Komponente eines Widgets bekommt: Einstellungen (mit Standardwerten) und Größe im Raster. */
export type WidgetProps = { config: Record<string, ConfigValue>; w: number; h: number };

/**
 * Widget für das Dashboard (seit 0.32): `export const dashboardWidgets: DashboardWidget[]` in der
 * `index.tsx` eines Moduls. Erscheint im Katalog nur, wenn das Modul aktiv ist und der Benutzer
 * das Recht hat; ein Fehler im Widget zeigt nur dort eine Meldung.
 */
export type DashboardWidget = {
  /** eindeutig im Modul; gespeichert wird "<modul>.<key>" */
  key: string;
  /** Überschrift im Widget und im Katalog */
  title: string;
  /** kurze Beschreibung für den Katalog */
  description: string;
  /** ohne dieses Recht fehlt das Widget, z. B. "rechnungen.read" ("" = alle Angemeldeten) */
  permission: string;
  /** Größe in Rasterzellen: 12 Spalten, eine Zeile etwa 80 px */
  size: { w: number; h: number; minW?: number; minH?: number; maxW?: number; maxH?: number };
  settings?: WidgetSetting[];
  /**
   * Bereichs-Dashboards, auf denen das Widget in der Standardauswahl steht (seit 0.40), z. B.
   * `["verkauf"]`; ohne Angabe die Bereiche, in denen das Modul Menüeinträge hat. Im Katalog
   * steht jedes Widget auf jedem Dashboard zur Wahl, die passenden zuerst.
   */
  areas?: string[];
  /** Komponente nachladen, z. B. `() => import("./Offen").then((m) => m.Offen)` */
  load: () => Promise<ComponentType<WidgetProps>>;
};
