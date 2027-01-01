import type { DashboardWidget } from "./types";

/** Widgets des Kerns (IDs "core.<key>"). Komponenten in CoreWidgets.tsx, nachgeladen. */
export const CORE_WIDGETS: DashboardWidget[] = [
  {
    key: "quick",
    title: "Schnellzugriff",
    description: "Deine Favoriten aus der Navigation als Kacheln.",
    permission: "",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    areas: [],
    load: () => import("./CoreWidgets").then((m) => m.QuickWidget),
  },
  {
    key: "parties",
    title: "Neue Kunden & Lieferanten",
    description: "Die zuletzt angelegten Partner.",
    permission: "parties.read",
    size: { w: 6, h: 4, minW: 3, minH: 3 },
    areas: ["stammdaten"],
    settings: [
      { key: "count", label: "Anzahl", type: "number", min: 1, max: 20, default: 5 },
      {
        key: "role",
        label: "Rolle",
        type: "select",
        options: [
          { value: "", label: "Alle" },
          { value: "customer", label: "Kunden" },
          { value: "supplier", label: "Lieferanten" },
          { value: "prospect", label: "Interessenten" },
        ],
        default: "",
      },
    ],
    load: () => import("./CoreWidgets").then((m) => m.NewPartiesWidget),
  },
  {
    key: "open-ends",
    title: "Offene Enden",
    description: "Was liegen geblieben ist, z. B. erledigte Aufträge ohne Rechnung, abgelaufene Angebote oder alte Entwürfe. Mit „Passt so“ zum Ausblenden.",
    permission: "",
    size: { w: 6, h: 5, minW: 3, minH: 3 },
    areas: ["verkauf", "einkauf"],
    settings: [
      { key: "since", label: "Belege ab", type: "date", default: "2026-01-01" },
      { key: "count", label: "Anzahl je Punkt", type: "number", min: 1, max: 20, default: 5 },
    ],
    load: () => import("./OpenEnds").then((m) => m.OpenEndsWidget),
  },
  {
    key: "system",
    title: "Systemzustand",
    description: "API, Datenbank, Kern-Version und Module.",
    permission: "system.modules",
    size: { w: 12, h: 3, minW: 4, minH: 2 },
    areas: ["system"],
    load: () => import("./CoreWidgets").then((m) => m.SystemWidget),
  },
];
