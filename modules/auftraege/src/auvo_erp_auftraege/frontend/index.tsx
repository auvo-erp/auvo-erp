// Frontend-Teil des Moduls Aufträge: Seiten unter /auftraege, werden nachgeladen.
import type { DashboardWidget, ModuleRoute, PartyCard, PartyStats, SlotCard } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "auftraege", load: () => import("./OrderList").then((m) => m.OrderList) },
  { path: "auftraege/neu", load: () => import("./OrderForm").then((m) => m.OrderForm) },
  { path: "auftraege/textbausteine", load: () => import("./Texts").then((m) => m.Texts) },
  { path: "auftraege/versand", load: () => import("./ShipmentList").then((m) => m.ShipmentList) },
  { path: "auftraege/sendcloud", load: () => import("./Sendcloud").then((m) => m.Sendcloud) },
  { path: "auftraege/versandarten", load: () => import("./ShippingMethods").then((m) => m.ShippingMethods) },
  { path: "auftraege/:id", load: () => import("./OrderForm").then((m) => m.OrderForm) },
];

// Karte in der Kundenakte (Kern ab 0.22), zwischen Rechnungen (10) und Angeboten (20)
export const partyCards: PartyCard[] = [
  {
    key: "auftraege",
    permission: "auftraege.read",
    order: 15,
    load: () => import("./PartyOrdersCard").then((m) => m.PartyOrdersCard),
  },
];

/** Anhänge einer Mail an einen Auftrag des Kunden hängen (seit 0.83). */
export const slotCards: Record<string, SlotCard[]> = {
  "posteingang.message": [
    {
      key: "auftragsdateien",
      permission: "auftraege.write",
      order: 20,
      load: () => import("./InboxFilesCard").then((m) => m.InboxFilesCard),
    },
  ],
};

/** Kennzahlen in der Übersicht der Kundenakte (Kern 0.26). */
export const partyStats: PartyStats[] = [
  {
    key: "auftraege",
    permission: "auftraege.read",
    order: 15,
    load: () => import("./PartyOrderStats").then((m) => m.PartyOrderStats),
  },
];

/** Widgets für das Dashboard (Kern 0.32). */
export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "uebersicht",
    title: "Aufträge",
    description: "In Arbeit, verspätet und nicht abgerechnet, dazu wahlweise die nächsten Liefertermine.",
    permission: "auftraege.read",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    settings: [
      { key: "limit", label: "Anzahl Aufträge", type: "number", min: 1, max: 20, default: 5 },
      {
        key: "list",
        label: "Liste",
        type: "select",
        options: [
          { value: "uninvoiced", label: "Nicht abgerechnet" },
          { value: "delivery", label: "Nächste Liefertermine" },
        ],
        default: "uninvoiced",
      },
    ],
    load: () => import("./DashboardWidgets").then((m) => m.OrdersWidget),
  },
];
