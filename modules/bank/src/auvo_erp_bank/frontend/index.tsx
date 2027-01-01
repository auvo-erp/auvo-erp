// Frontend-Teil des Moduls Bank: Seiten unter /bank, werden nachgeladen.
import type { DashboardWidget, ModuleRoute, SlotCard } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "bank", load: () => import("./BankLines").then((m) => m.BankLines) },
  { path: "bank/erledigt", load: () => import("./DoneLines").then((m) => m.DoneLines) },
  { path: "bank/konten", load: () => import("./Accounts").then((m) => m.Accounts) },
  { path: "bank/regeln", load: () => import("./Rules").then((m) => m.Rules) },
];

/** Vorbereitete Überweisung über FinTS senden (seit 0.88); `id` ist der Vermerk der Eingangsrechnungen. */
export const slotCards: Record<string, SlotCard[]> = {
  "eingangsrechnungen.transfer": [
    { key: "fints", permission: "bank.pay", load: () => import("./TransferSend").then((m) => m.TransferSend) },
  ],
  // `id` ist die Kennung des Sammelauftrags (seit 0.95)
  "eingangsrechnungen.batch": [
    { key: "fints", permission: "bank.pay", load: () => import("./BatchSend").then((m) => m.BatchSend) },
  ],
};

export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "buchungen",
    title: "Bankbuchungen",
    description: "Letzte Buchungen der Firma (ohne private), offene und nicht kontierte, Hinweis auf alte Auszüge.",
    permission: "bank.read",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    settings: [
      { key: "limit", label: "Anzahl Buchungen", type: "number", min: 1, max: 20, default: 5 },
      { key: "only_open", label: "Nur offene Buchungen", type: "boolean", default: false },
    ],
    load: () => import("./DashboardWidgets").then((m) => m.BankLinesWidget),
  },
];
