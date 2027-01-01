// Frontend-Teil des Moduls Artikel: Seiten unter /artikel, werden nachgeladen.
import type { ModuleRoute } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "artikel", load: () => import("./ItemList").then((m) => m.ItemList) },
  { path: "artikel/leistungen", load: () => import("./ItemList").then((m) => m.ServiceList) },
  { path: "artikel/leistungen/gruppen", load: () => import("./Categories").then((m) => m.ServiceCategories) },
  { path: "artikel/leistungen/merkmale", load: () => import("./Attributes").then((m) => m.ServiceAttributes) },
  { path: "artikel/neu", load: () => import("./ItemForm").then((m) => m.ItemForm) },
  { path: "artikel/warengruppen", load: () => import("./Categories").then((m) => m.Categories) },
  { path: "artikel/hersteller", load: () => import("./Categories").then((m) => m.Manufacturers) },
  { path: "artikel/merkmale", load: () => import("./Attributes").then((m) => m.Attributes) },
  { path: "artikel/leistungen/:id", load: () => import("./ItemForm").then((m) => m.ItemForm) },
  { path: "artikel/:id", load: () => import("./ItemForm").then((m) => m.ItemForm) },
];

