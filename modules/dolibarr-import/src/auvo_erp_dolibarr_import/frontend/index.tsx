// Frontend-Teil des Moduls Dolibarr-Import: eine Seite unter /dolibarr.
import type { ModuleRoute } from "@auvo/core";

export const routes: ModuleRoute[] = [
  { path: "dolibarr", load: () => import("./DolibarrImport").then((m) => m.DolibarrImport) },
];
