// Frontend-Teil des Moduls Bestellungen: Seiten unter /bestellungen, Tab „Einkauf“ am Auftrag, Karte beim Lieferanten, Widget.
import type { DashboardWidget, ModuleRoute, PartyCard, SlotTab } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "bestellungen", load: () => import("./OrderList").then((m) => m.OrderList) },
  { path: "bestellungen/bedarf", load: () => import("./NeedsPage").then((m) => m.NeedsPage) },
  { path: "bestellungen/neu", load: () => import("./OrderPage").then((m) => m.OrderPage) },
  { path: "bestellungen/:id", load: () => import("./OrderPage").then((m) => m.OrderPage) },
];

const invoiceTab: SlotTab = {
  key: "bestellung",
  label: "Bestellung",
  permission: "bestellungen.read",
  order: 5,
  load: () => import("./InvoiceTab").then((m) => m.InvoiceTab),
};

export const slotTabs: Record<string, SlotTab[]> = {
  // Plätze des Moduls Eingangsrechnungen, id = Beleg; Abgleich schon vor dem Buchen
  "eingangsrechnungen.invoice": [invoiceTab],
  "eingangsrechnungen.draft": [invoiceTab],
  // Platz des Moduls Aufträge, id = Auftrag
  "auftraege.order": [
    {
      key: "einkauf",
      label: "Einkauf",
      permission: "bestellungen.read",
      order: 20,
      load: () => import("./SalesOrderTab").then((m) => m.SalesOrderTab),
    },
  ],
};

export const partyCards: PartyCard[] = [
  {
    key: "bestellungen",
    permission: "bestellungen.read",
    order: 40,
    load: () => import("./PartyOrdersCard").then((m) => m.PartyOrdersCard),
  },
];

export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "bestellungen",
    title: "Bestellungen",
    description: "Offene Lieferungen von Lieferanten, überfällige zuerst.",
    permission: "bestellungen.read",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    settings: [{ key: "limit", label: "Anzahl Bestellungen", type: "number", min: 1, max: 20, default: 5 }],
    load: () => import("./Widget").then((m) => m.OrdersWidget),
  },
];
