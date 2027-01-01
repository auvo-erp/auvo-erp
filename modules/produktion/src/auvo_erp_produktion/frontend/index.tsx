// Frontend-Teil des Moduls Produktion: Seiten unter /produktion, Widgets fürs Dashboard.
import type { DashboardWidget, ModuleRoute } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "produktion", load: () => import("./OrdersPage").then((m) => m.OrdersPage) },
  { path: "produktion/stuecklisten", load: () => import("./RecipesPage").then((m) => m.RecipesPage) },
  { path: "produktion/mangel", load: () => import("./ShortagesPage").then((m) => m.ShortagesPage) },
  { path: "produktion/:id", load: () => import("./OrderDetailPage").then((m) => m.OrderDetailPage) },
];

export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "laufend",
    title: "Produktionsaufträge",
    description: "Offene Produktionsaufträge (geplant und laufend).",
    permission: "produktion.read",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    areas: ["produktion"],
    load: () => import("./Widgets").then((m) => m.OpenOrdersWidget),
  },
  {
    key: "mangel",
    title: "Materialmangel",
    description: "Rohmaterialien, bei denen für offene Aufträge zu wenig Bestand da ist.",
    permission: "produktion.read",
    size: { w: 6, h: 4, minW: 3, minH: 2 },
    areas: ["produktion"],
    load: () => import("./Widgets").then((m) => m.ShortagesWidget),
  },
];
