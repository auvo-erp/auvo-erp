// Frontend-Teil des Moduls Buchhaltung: EÜR unter /buchhaltung, Anlagenverzeichnis, Ausfüllhilfe, Voranmeldung, Konten unter /buchhaltung/konten.
import type { DashboardWidget, ModuleRoute } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "buchhaltung", load: () => import("./eur/EurPage").then((m) => m.EurPage) },
  { path: "buchhaltung/anlagen", load: () => import("./anlagen/AssetsPage").then((m) => m.AssetsPage) },
  { path: "buchhaltung/fahrten", load: () => import("./fahrten/TripsPage").then((m) => m.TripsPage) },
  { path: "buchhaltung/jahresabschluss", load: () => import("./jahr/YearPage").then((m) => m.YearPage) },
  { path: "buchhaltung/ausfuellhilfe", load: () => import("./anlagen/HelpPage").then((m) => m.HelpPage) },
  { path: "buchhaltung/voranmeldung", load: () => import("./ustva/VatPage").then((m) => m.VatPage) },
  { path: "buchhaltung/konten", load: () => import("./konten/AccountsPage").then((m) => m.AccountsPage) },
];

export const dashboardWidgets: DashboardWidget[] = [
  {
    // Schlüssel buchhaltung.gewinn (vorher eur.gewinn, zieht beim Umzug mit)
    key: "gewinn",
    title: "Gewinn im laufenden Jahr",
    description: "Zwischenstand der EÜR bis heute mit Einnahmen, Ausgaben, Vorjahresvergleich und Gewinn je Monat.",
    permission: "buchhaltung.eur.read",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    settings: [
      { key: "compare", label: "Mit Vorjahreszeitraum vergleichen", type: "boolean", default: true },
      { key: "months", label: "Gewinn je Monat zeigen", type: "boolean", default: true },
    ],
    load: () => import("./eur/DashboardWidgets").then((m) => m.ProfitWidget),
  },
  {
    key: "voranmeldung",
    title: "Umsatzsteuer-Voranmeldung",
    description: "Was an das Finanzamt abzugeben ist, mit Frist und Betrag, dazu der laufende Zeitraum.",
    permission: "buchhaltung.ustva.read",
    size: { w: 6, h: 2, minW: 3, minH: 1 },
    load: () => import("./ustva/DueWidget").then((m) => m.DueWidget),
  },
];
