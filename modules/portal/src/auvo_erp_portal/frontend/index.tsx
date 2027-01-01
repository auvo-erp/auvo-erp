// Frontend-Teil des Moduls Kundenportal im ERP: Seite unter /portal, Zugänge in der Kundenakte.
import type { ModuleRoute, PartyCard } from "@auvo/core";

export const routes: ModuleRoute[] = [{ path: "portal", load: () => import("./PortalPage").then((m) => m.PortalPage) }];

export const partyCards: PartyCard[] = [
  {
    key: "zugang",
    permission: "portal.read",
    order: 90,
    load: () => import("./AccessCard").then((m) => m.AccessCard),
  },
];
