import { describe, expect, it } from "vitest";

import {
  formatQty,
  invoiceLabel,
  type InvoiceStock,
  itemLink,
  type ItemStock,
  openLines,
  type ReorderRow,
  signedQty,
  sourceLink,
  stockFigures,
  stockState,
} from "./api";
import { groupBySupplier } from "./Reorder";

describe("Hilfen des Lagers", () => {
  it("Mengen mit Einheit und Vorzeichen", () => {
    expect(formatQty("12.000", "C62")).toBe("12 Stück");
    expect(formatQty("2.500", "MTR")).toBe("2,5 Meter");
    expect(formatQty("-3.000")).toBe("-3");
    expect(signedQty("5.000")).toBe("+5");
    expect(signedQty("-1.250")).toBe("−1,25");
  });

  it("Zustand des Bestands", () => {
    expect(stockState("-1", null)).toBe("negative");
    expect(stockState("3", "5")).toBe("below");
    expect(stockState("5", "5")).toBe("ok");
    expect(stockState("-1", "5", false)).toBe("ok");
    // unter Mindestbestand nach dem verfügbaren Bestand (Bestand − reserviert)
    expect(stockState("6", "5", true, "3")).toBe("below");
  });

  it("Kennzahlen für den Artikelkopf", () => {
    const base: ItemStock = {
      item_id: "i",
      kind: "single",
      unit: "C62",
      tracked: true,
      stock: "3.000",
      reserved: "2.000",
      available: "1.000",
      min_stock: "2.000",
      bin: null,
      note: null,
      variants: [],
      movements: [],
      reservations: [],
      orders_installed: true,
    };
    expect(stockFigures(base)).toEqual([
      { label: "Bestand", value: "3 Stück", tone: undefined },
      { label: "Verfügbar", value: "1 Stück", tone: "warn" },
    ]);
    // ohne Aufträge ist verfügbar = Bestand
    const plain = { ...base, orders_installed: false, reserved: "0", available: "3.000" };
    expect(stockFigures(plain)).toEqual([{ label: "Bestand", value: "3 Stück", tone: undefined }]);
    expect(stockFigures({ ...plain, stock: "1.000", available: "1.000" })[0].tone).toBe("warn");
    expect(stockFigures({ ...base, tracked: false })).toEqual([]);
    expect(stockFigures({ ...base, kind: "service" })).toEqual([]);
  });

  it("Herkunft der Bewegungen als Link", () => {
    expect(sourceLink({ source: "auftraege.order", source_id: "o1" })).toBe("/auftraege/o1");
    expect(sourceLink({ source: "lager.receipt", source_id: "r1" })).toBe("/lager/wareneingang/r1");
    expect(sourceLink({ source: "lager.correction", source_id: null })).toBeNull();
  });

  it("Rechnungen in Auswahllisten und offene Mengen", () => {
    expect(invoiceLabel({ number: "ER2026-00012", supplier_number: "RE-4711", invoice_date: "2026-12-01" })).toBe(
      "ER2026-00012 · RE-4711 vom 01.12.2026",
    );
    expect(invoiceLabel({ number: "ER2026-00013", supplier_number: null, invoice_date: null })).toBe("ER2026-00013");
    const stock: InvoiceStock = {
      invoice_id: "x",
      number: "ER2026-00012",
      party_id: "p1",
      linkable: true,
      hints: [],
      receipts: [],
      lines: [
        { item_id: "i1", item_number: "10001", item_name: "T-Shirt", invoiced: "12.000", received: "12.000", open: "0.000" },
        { item_id: "i2", item_number: "10002", item_name: "Cap", invoiced: "5.000", received: "2.500", open: "2.500" },
      ],
    };
    expect(openLines(stock)).toEqual([{ item_id: "i2", item_number: "10002", item_name: "Cap", quantity: "2.5" }]);
  });

  it("Varianten verweisen auf den Grundartikel", () => {
    expect(itemLink({ item_id: "v1", parent_id: "p1" })).toBe("/artikel/p1");
    expect(itemLink({ item_id: "a1", parent_id: null })).toBe("/artikel/a1");
  });

  it("Nachbestellen nach Lieferant, ohne Lieferant zuletzt", () => {
    const row = (number: string, party?: [string, string]): ReorderRow => ({
      item_id: number,
      number,
      name: number,
      unit: "C62",
      stock: "1",
      reserved: "0",
      available: "1",
      min_stock: "5",
      on_order: "0",
      missing: "4",
      suppliers: party
        ? [{ party_id: party[0], party_name: party[1], supplier_number: null, last_price_net: null, last_price_date: null }]
        : [],
    });
    const groups = groupBySupplier([row("1"), row("2", ["b", "Zeta GmbH"]), row("3", ["a", "Alpha KG"]), row("4", ["b", "Zeta GmbH"])]);
    expect(groups.map((g) => [g.name, g.rows.map((r) => r.number)])).toEqual([
      ["Alpha KG", ["3"]],
      ["Zeta GmbH", ["2", "4"]],
      ["Ohne Lieferant", ["1"]],
    ]);
  });
});
