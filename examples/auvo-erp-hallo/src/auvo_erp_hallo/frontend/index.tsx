// Frontend-Teil des Moduls: Routen unter /hallo, Seiten werden nachgeladen.
import type { DashboardWidget, ModuleRoute } from "@auvo/core";

export const routes: ModuleRoute[] = [{ path: "hallo", load: () => import("./Gruss").then((m) => m.Gruss) }];

// Widget für das Dashboard (gespeichert als "hallo.gruss"), mit einer Einstellung
export const dashboardWidgets: DashboardWidget[] = [
  {
    key: "gruss",
    title: "Hallo",
    description: "Ein Gruß als Beispiel für Widgets aus Modulen.",
    permission: "",
    size: { w: 4, h: 2, minW: 2, minH: 2 },
    settings: [{ key: "name", label: "Wen grüßen?", type: "text", default: "Welt" }],
    load: () => import("./GrussWidget").then((m) => m.GrussWidget),
  },
];
