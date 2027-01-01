// Frontend-Teil des Moduls Rechnungen: Seiten unter /rechnungen, werden nachgeladen.
import type { DashboardWidget, ModuleRoute, PartyCard, PartyStats } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "rechnungen", load: () => import("./InvoiceList").then((m) => m.InvoiceList) },
  { path: "rechnungen/neu", load: () => import("./InvoiceForm").then((m) => m.InvoiceForm) },
  { path: "rechnungen/textbausteine", load: () => import("./Texts").then((m) => m.Texts) },
  { path: "rechnungen/mahnungen", load: () => import("./Dunnings").then((m) => m.Dunnings) },
  { path: "rechnungen/mahnungen/:id", load: () => import("./DunningDetail").then((m) => m.DunningDetail) },
  { path: "rechnungen/erechnung", load: () => import("./EInvoiceOverview").then((m) => m.EInvoiceOverview) },
  { path: "rechnungen/mahnstufen", load: () => import("./DunningLevels").then((m) => m.DunningLevels) },
  { path: "rechnungen/:id", load: () => import("./InvoiceForm").then((m) => m.InvoiceForm) },
];

// Karte in der Kundenakte (Kern ab 0.22)
export const partyCards: PartyCard[] = [
  {
    key: "rechnungen",
    permission: "rechnungen.read",
    order: 10,
    load: () => import("./PartyInvoicesCard").then((m) => m.PartyInvoicesCard),
  },
];

/** Kennzahlen in der Übersicht der Kundenakte (Kern 0.26). */
export const partyStats: PartyStats[] = [
  {
    key: "rechnungen",
    permission: "rechnungen.read",
    order: 10,
    load: () => import("./PartyInvoiceStats").then((m) => m.PartyInvoiceStats),
  },
];

/** Widgets für das Dashboard (Kern 0.32). */
export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "offen",
    title: "Offene Rechnungen",
    description: "Offene und überfällige Beträge, dazu die am längsten fälligen Rechnungen.",
    permission: "rechnungen.read",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    settings: [
      { key: "limit", label: "Anzahl Rechnungen", type: "number", min: 1, max: 20, default: 5 },
      { key: "overdue_only", label: "Nur überfällige auflisten", type: "boolean", default: true },
    ],
    load: () => import("./DashboardWidgets").then((m) => m.OpenInvoicesWidget),
  },
  {
    key: "umsatz",
    title: "Umsatz",
    description: "Umsatz netto nach Rechnungsdatum mit Vergleich zum Vorjahr und Monatswerten.",
    permission: "rechnungen.read",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    settings: [
      {
        key: "period",
        label: "Zeitraum",
        type: "select",
        options: [
          { value: "month", label: "Laufender Monat" },
          { value: "quarter", label: "Laufendes Quartal" },
          { value: "year", label: "Laufendes Jahr" },
          { value: "12m", label: "Letzte 12 Monate" },
        ],
        default: "year",
      },
    ],
    load: () => import("./DashboardWidgets").then((m) => m.RevenueWidget),
  },
  {
    key: "mahnungen",
    title: "Mahnvorschläge",
    description: "Was der Mahnlauf heute vorschlägt, mit Link dorthin.",
    permission: "rechnungen.dunning",
    size: { w: 4, h: 2, minW: 3, minH: 2 },
    load: () => import("./DashboardWidgets").then((m) => m.DunningProposalsWidget),
  },
];
