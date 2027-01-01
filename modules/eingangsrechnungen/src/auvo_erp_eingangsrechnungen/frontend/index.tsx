// Frontend-Teil des Moduls Eingangsrechnungen: Seiten unter /eingangsrechnungen, werden nachgeladen.
import type { DashboardWidget, ModuleRoute, PartyCard, PartyStats, SlotCard } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "eingangsrechnungen", load: () => import("./InvoiceList").then((m) => m.InvoiceList) },
  { path: "eingangsrechnungen/import", load: () => import("./ImportPage").then((m) => m.ImportPage) },
  // Finanzen → Überweisungen (seit 0.56)
  { path: "eingangsrechnungen/ueberweisungen", load: () => import("./TransfersPage").then((m) => m.TransfersPage) },
  // Kassenbons mit Foto (seit 0.66)
  { path: "eingangsrechnungen/kleinbelege", load: () => import("./ReceiptsPage").then((m) => m.ReceiptsPage) },
  { path: "eingangsrechnungen/neu", load: () => import("./InvoicePage").then((m) => m.InvoicePage) },
  { path: "eingangsrechnungen/:id", load: () => import("./InvoicePage").then((m) => m.InvoicePage) },
];

// Karte im Tab „Belege“ der Kundenakte (nur bei Lieferanten mit Belegen sinnvoll)
export const partyCards: PartyCard[] = [
  {
    key: "eingangsrechnungen",
    permission: "eingangsrechnungen.read",
    order: 40,
    load: () => import("./PartyCard").then((m) => m.PartyCard),
  },
];

/** Rechnung aus einer Mail übernehmen (seit 0.77). */
export const slotCards: Record<string, SlotCard[]> = {
  "posteingang.message": [
    {
      key: "eingangsrechnung",
      permission: "eingangsrechnungen.import.read",
      order: 10,
      load: () => import("./InboxCard").then((m) => m.InboxCard),
    },
  ],
};

/** Kennzahlen „Einkauf“ in der Übersicht der Kundenakte. */
export const partyStats: PartyStats[] = [
  {
    key: "eingangsrechnungen",
    permission: "eingangsrechnungen.read",
    order: 40,
    load: () => import("./PartyStats").then((m) => m.PartyStats),
  },
];

export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "faellig",
    title: "Fällige Eingangsrechnungen",
    description: "Zu zahlen, überfällig, Skonto möglich und die Rechnungen mit der nächsten Frist.",
    permission: "eingangsrechnungen.read",
    size: { w: 6, h: 4, minW: 4, minH: 2 },
    settings: [
      { key: "limit", label: "Anzahl Rechnungen", type: "number", min: 1, max: 20, default: 5 },
      { key: "days", label: "Fällig in den nächsten … Tagen", type: "number", min: 0, max: 365, default: 14 },
    ],
    load: () => import("./DashboardWidgets").then((m) => m.DueInvoicesWidget),
  },
];
