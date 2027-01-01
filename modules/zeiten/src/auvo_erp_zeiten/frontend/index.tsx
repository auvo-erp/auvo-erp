// Frontend-Teil des Moduls Zeiten: Seiten unter /zeiten, laufende Uhr in der Kopfzeile, Tab am Auftrag, Kundenakte, Widget.
import type { DashboardWidget, ModuleRoute, PartyCard, SlotCard, SlotTab } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "zeiten", load: () => import("./TimesPage").then((m) => m.TimesPage) },
  { path: "zeiten/auswertung", load: () => import("./ReportPage").then((m) => m.ReportPage) },
  { path: "zeiten/taetigkeiten", load: () => import("./ActivitiesPage").then((m) => m.ActivitiesPage) },
];

export const slotTabs: Record<string, SlotTab[]> = {
  // Platz des Moduls Aufträge, id = Auftrag
  "auftraege.order": [
    {
      key: "zeiten",
      label: "Zeiten",
      permission: "zeiten.read",
      order: 30,
      load: () => import("./OrderTab").then((m) => m.OrderTab),
    },
  ],
};

export const slotCards: Record<string, SlotCard[]> = {
  // Kopfzeile des Kerns, auf jeder Seite
  "core.header": [{ key: "uhr", permission: "zeiten.write", load: () => import("./HeaderTimer").then((m) => m.HeaderTimer) }],
  // unter dem Material im Tab „Einkauf“, id = Auftrag
  "bestellungen.costs": [
    { key: "ergebnis", permission: "zeiten.read", load: () => import("./ResultCard").then((m) => m.ResultCard) },
  ],
};

export const partyCards: PartyCard[] = [
  { key: "zeiten", permission: "zeiten.read", order: 60, load: () => import("./PartyTimes").then((m) => m.PartyTimes) },
];

export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "uhr",
    title: "Zeiten",
    description: "Stoppuhr starten und anhalten, Stunden heute und diese Woche.",
    permission: "zeiten.read",
    size: { w: 4, h: 3, minW: 3, minH: 2 },
    load: () => import("./Widget").then((m) => m.TimerWidget),
  },
];
