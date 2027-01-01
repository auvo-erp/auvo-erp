// Frontend-Teil des Moduls Posteingang: Seiten unter /posteingang, Konto-Karte, Kundenakte, Auftrag.
import type { AccountCard, DashboardWidget, ModuleRoute, PartyAction, SlotCard } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "posteingang", load: () => import("./InboxPage").then((m) => m.InboxPage) },
  { path: "posteingang/neu", load: () => import("./ComposePage").then((m) => m.ComposePage) },
  { path: "posteingang/:id", load: () => import("./MessagePage").then((m) => m.MessagePage) },
];

export const accountCards: AccountCard[] = [
  {
    key: "postfach",
    load: () => import("./AccountCard").then((m) => m.AccountCard),
  },
];

export const partyActions: PartyAction[] = [
  {
    key: "neue-mail",
    permission: "posteingang.write",
    order: 10,
    load: () => import("./PartyAction").then((m) => m.PartyNewMailButton),
  },
];

export const slotCards: Record<string, SlotCard[]> = {
  "auftraege.order": [
    {
      key: "mails",
      permission: "posteingang.read",
      load: () => import("./OrderLink").then((m) => m.OrderMails),
    },
  ],
};

export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "ungelesen",
    title: "Neue Mails",
    description: "Ungelesene Mails im eigenen Postfach.",
    permission: "posteingang.read",
    size: { w: 4, h: 3, minW: 3, minH: 2 },
    load: () => import("./Widget").then((m) => m.UnreadWidget),
  },
];
