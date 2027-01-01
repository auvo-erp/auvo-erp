// Frontend-Teil des Moduls Aufgaben: Seite unter /aufgaben, Kundenakte, Belege, Mails, Dashboard.
import type { DashboardWidget, ModuleRoute, PartyAction, PartyCard, SlotCard, SlotTab } from "@auvo/core";

export const routes: ModuleRoute[] = [{ path: "aufgaben", load: () => import("./TasksPage").then((m) => m.TasksPage) }];

export const partyActions: PartyAction[] = [
  {
    key: "neue-aufgabe",
    permission: "aufgaben.write",
    order: 20,
    load: () => import("./TasksCard").then((m) => m.PartyTaskButton),
  },
];

export const partyCards: PartyCard[] = [
  {
    key: "aufgaben",
    permission: "aufgaben.read",
    order: 5,
    load: () => import("./TasksCard").then((m) => m.PartyTasks),
  },
];

const tab = (refType: string): SlotTab[] => [
  {
    key: "aufgaben",
    label: "Aufgaben",
    permission: "aufgaben.read",
    order: 90,
    load: () => import("./TasksCard").then((m) => m.refTasks(refType)),
  },
];

export const slotTabs: Record<string, SlotTab[]> = {
  "angebote.quote": tab("angebote.quote"),
  "auftraege.order": tab("auftraege.order"),
  "rechnungen.invoice": tab("rechnungen.invoice"),
};

export const slotCards: Record<string, SlotCard[]> = {
  "posteingang.message": [
    {
      key: "aufgaben",
      permission: "aufgaben.read",
      load: () => import("./TasksCard").then((m) => m.refTasks("posteingang.message")),
    },
  ],
};

export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "faellig",
    title: "Fällige Aufgaben",
    description: "Heute fällige und überfällige Aufgaben, direkt zum Abhaken.",
    permission: "aufgaben.read",
    size: { w: 6, h: 4, minW: 3, minH: 3 },
    load: () => import("./Widget").then((m) => m.DueWidget),
  },
];
