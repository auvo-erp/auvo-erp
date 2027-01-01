// Frontend-Teil des Moduls Shop: Verbindungen, Bestellungen, Artikel im Shop, Kategorien.
import type { ModuleRoute } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "shop", load: () => import("./ShopPage").then((m) => m.ShopPage) },
  { path: "shop/bestellungen", load: () => import("./OrdersPage").then((m) => m.OrdersPage) },
  { path: "shop/artikel", load: () => import("./ProductsPage").then((m) => m.ProductsPage) },
  { path: "shop/kategorien", load: () => import("./CategoriesPage").then((m) => m.CategoriesPage) },
];
