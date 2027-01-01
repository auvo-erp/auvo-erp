// Frontend-Teil des Moduls Angebote: Seiten unter /angebote, werden nachgeladen.
import type { DashboardWidget, ModuleRoute, PartyCard, PartyStats } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "angebote", load: () => import("./QuoteList").then((m) => m.QuoteList) },
  { path: "angebote/neu", load: () => import("./QuoteForm").then((m) => m.QuoteForm) },
  { path: "angebote/textbausteine", load: () => import("./Texts").then((m) => m.Texts) },
  { path: "angebote/:id", load: () => import("./QuoteForm").then((m) => m.QuoteForm) },
];

// Karte in der Kundenakte (Kern ab 0.22)
export const partyCards: PartyCard[] = [
  {
    key: "angebote",
    permission: "angebote.read",
    order: 20,
    load: () => import("./PartyQuotesCard").then((m) => m.PartyQuotesCard),
  },
];

/** Kennzahlen in der Übersicht der Kundenakte (Kern 0.26). */
export const partyStats: PartyStats[] = [
  {
    key: "angebote",
    permission: "angebote.read",
    order: 20,
    load: () => import("./PartyQuoteStats").then((m) => m.PartyQuoteStats),
  },
];

/** Widgets für das Dashboard (Kern 0.32). */
export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "offen",
    title: "Offene Angebote",
    description: "Offene und abgelaufene Angebote, Annahmequote und was zuerst abläuft.",
    permission: "angebote.read",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    settings: [
      { key: "limit", label: "Anzahl Angebote", type: "number", min: 1, max: 20, default: 5 },
      { key: "include_expired", label: "Abgelaufene auflisten", type: "boolean", default: true },
    ],
    load: () => import("./DashboardWidgets").then((m) => m.OpenQuotesWidget),
  },
];
