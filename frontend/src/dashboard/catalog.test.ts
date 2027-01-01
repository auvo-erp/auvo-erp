import { describe, expect, it } from "vitest";

import { type CatalogWidget, catalogEntries, catalogFor, defaultItems, moduleAreas } from "./catalog";
import type { DashboardWidget } from "./types";

const widget = (key: string, w: number, h = 3, areas?: string[]): DashboardWidget => ({
  key,
  title: key,
  description: "",
  permission: "",
  size: { w, h },
  ...(areas && { areas }),
  load: async () => () => null,
});

const CATALOG: CatalogWidget[] = [
  ...catalogEntries("core", [widget("system", 12, 3, ["system"])]),
  ...catalogEntries("rechnungen", [widget("offen", 6, 4), widget("umsatz", 6, 3)]),
  ...catalogEntries("angebote", [widget("offen", 8)]),
  ...catalogEntries("bank", [widget("buchungen", 6, 3, ["finanzen", "verkauf"])]),
];
const BY_MODULE = moduleAreas([
  { module: "rechnungen", group: "verkauf" },
  { module: "angebote", group: "verkauf" },
  { module: "angebote", group: "verkauf" },
  { module: "bank", group: "finanzen" },
]);

describe("Dashboards je Bereich", () => {
  it("Bereiche je Modul aus dem Menü", () => {
    expect(BY_MODULE).toEqual({ rechnungen: ["verkauf"], angebote: ["verkauf"], bank: ["finanzen"] });
  });

  it("Standardauswahl: Widgets des Bereichs zeilenweise", () => {
    const items = defaultItems(CATALOG, "verkauf", BY_MODULE);
    expect(items.map((i) => [i.widget, i.x, i.y, i.w])).toEqual([
      ["rechnungen.offen", 0, 0, 6],
      ["rechnungen.umsatz", 6, 0, 6],
      ["angebote.offen", 0, 4, 8], // neue Zeile unter dem höchsten Widget
      ["bank.buchungen", 0, 7, 6], // `areas` am Widget gilt vor dem Bereich des Moduls
    ]);
    expect(defaultItems(CATALOG, "system", BY_MODULE).map((i) => i.widget)).toEqual(["core.system"]);
    expect(defaultItems(CATALOG, "einkauf", BY_MODULE)).toEqual([]);
  });

  it("Katalog: Widgets des Bereichs zuerst", () => {
    expect(catalogFor(CATALOG, "finanzen", BY_MODULE).map((w) => w.id)[0]).toBe("bank.buchungen");
    expect(catalogFor(CATALOG, "main", BY_MODULE)).toBe(CATALOG);
  });
});
