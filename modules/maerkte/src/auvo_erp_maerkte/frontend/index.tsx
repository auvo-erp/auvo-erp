// Frontend-Teil des Moduls Märkte: Liste, Markt mit Verkäufen, Verbindung zu PayPal POS.
import type { ModuleRoute } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "maerkte", load: () => import("./MarketsPage").then((m) => m.MarketsPage) },
  { path: "maerkte/verbindung", load: () => import("./AccountPage").then((m) => m.AccountPage) },
  { path: "maerkte/:id", load: () => import("./MarketPage").then((m) => m.MarketPage) },
];
