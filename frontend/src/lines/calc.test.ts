import { describe, expect, it } from "vitest";

import {
  formatDate,
  formatMoney,
  formatSignedMoney,
  fromInput,
  grossPrice,
  netPrice,
  previewTotals,
  toInput,
} from "./calc";
import { linesPayload, newLineRow } from "./LinesEditor";

const line = (kind: "item" | "free" | "text" | "heading" | "subtotal", quantity = "1", price = "0", discount = "", tax = "19") => ({
  kind,
  quantity,
  price,
  discount,
  tax,
});

describe("Zahlen", () => {
  it("zeigt Beträge und Daten deutsch", () => {
    expect(formatMoney("1234.5")).toBe("1.234,50 €");
    expect(formatMoney(null)).toBe("–");
    expect(formatDate("2026-12-05")).toBe("05.12.2026");
  });

  it("wandelt API-Werte in Eingaben und zurück", () => {
    expect(toInput("15.0000")).toBe("15");
    expect(toInput("10.5000")).toBe("10,50");
    expect(toInput("0.1250")).toBe("0,125");
    expect(fromInput("1.234,5 €")).toBe("1234.5");
    expect(fromInput("10 %")).toBe("10");
    expect(fromInput(" ")).toBeNull();
    expect(fromInput("abc")).toBe("abc"); // die API meldet den Fehler am Feld
  });
});

describe("Summen (Vorschau wie im Backend)", () => {
  it("rechnet Positionen, Zwischensummen, Gesamtrabatt und Steuer je Satz", () => {
    const t = previewTotals(
      [line("heading"), line("item", "1", "100"), line("free", "1", "50", "", "7"), line("subtotal"), line("text")],
      "10",
      false,
    );
    expect(t.lineTotals).toEqual([null, 100, 50, 150, null]);
    expect(t.linesGross).toBe(150);
    expect(t.gross).toBe(135);
    expect(t.discountAmount).toBe(15);
    expect(t.vats).toEqual([
      { rate: 19, vat: 14.37, net: 75.63 },
      { rate: 7, vat: 2.94, net: 42.06 },
    ]);
  });

  it("rundet je Position auf Cent und rechnet Kleinunternehmer ohne Steuer", () => {
    expect(previewTotals([line("item", "3", "19,99", "10")], "", false).lineTotals).toEqual([53.97]);
    const t = previewTotals([line("item", "1", "119")], "", true);
    expect(t.gross).toBe(119);
    expect(t.vat).toBe(0);
    expect(t.vats).toEqual([]);
  });
});

describe("Belege ohne Umsatzsteuer", () => {
  it("rechnet netto wie das Backend", () => {
    expect(netPrice(119, 19)).toBe(100);
    expect(netPrice(23.79, 19)).toBe(19.99);
    expect(netPrice(-119, 19)).toBe(-100);
    expect(netPrice(0.119, 19)).toBe(0.1);
    expect(netPrice(grossPrice(33.33, 19), 19)).toBe(33.33);
    const t = previewTotals([line("item", "2", "119"), { ...line("free", "1", "59,50"), service: true }], "10", false, true);
    expect(t.lineTotals).toEqual([200, 50]);
    expect([t.gross, t.vat, t.vats]).toEqual([225, 0, []]);
    // Kleinunternehmer rechnen ihre Preise unverändert
    expect(previewTotals([line("item", "1", "119")], "", true, true).gross).toBe(119);
  });
});

describe("Negative Beträge (Storno, Gutschrift)", () => {
  it("rechnet gespiegelt und rundet symmetrisch wie das Backend", () => {
    const t = previewTotals([line("item", "-1", "100"), line("free", "-1", "50", "", "7")], "10", false);
    expect(t.gross).toBe(-135);
    expect(t.discountAmount).toBe(-15);
    expect(t.vats).toEqual([
      { rate: 19, vat: -14.37, net: -75.63 },
      { rate: 7, vat: -2.94, net: -42.06 },
    ]);
    expect(previewTotals([line("item", "-1", "0,125")], "", false).lineTotals).toEqual([-0.13]);
  });

  it("zeigt Rabatte mit Vorzeichen", () => {
    expect(formatSignedMoney(-15)).toBe("−15,00 €");
    expect(formatSignedMoney(15)).toBe("+15,00 €");
  });
});

describe("Positionen für die API", () => {
  it("lässt Artikelpreise ohne eigene Angabe leer (Staffel im Backend)", () => {
    const rows = [
      newLineRow("item", { item_id: "a", name: "Shirt", quantity: "10", price: "20", manual: false }),
      newLineRow("item", { item_id: "b", name: "Tasse", price: "9,50", manual: true, discount: "5" }),
      newLineRow("text", { description: " Hinweis " }),
      newLineRow("subtotal"),
    ];
    expect(linesPayload(rows)).toEqual([
      {
        kind: "item",
        item_id: "a",
        name: "Shirt",
        description: null,
        quantity: "10",
        unit: "C62",
        unit_price_gross: null,
        discount_percent: "0",
        tax_rate: 19,
      },
      {
        kind: "item",
        item_id: "b",
        name: "Tasse",
        description: null,
        quantity: "1",
        unit: "C62",
        unit_price_gross: "9.50",
        discount_percent: "5",
        tax_rate: 19,
      },
      { kind: "text", name: null, description: "Hinweis" },
      { kind: "subtotal" },
    ]);
  });
});
