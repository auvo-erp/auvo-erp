import { describe, expect, it } from "vitest";

import { formatMoney, formatNumber, fromInput, toInput } from "./api";
import { combinationCount } from "./VariantsCard";

describe("Beträge", () => {
  it("zeigt Preise deutsch mit zwei bis vier Nachkommastellen", () => {
    expect(formatMoney("19.9900")).toBe("19,99 €");
    expect(formatMoney("1234.5678")).toBe("1.234,5678 €");
    expect(formatMoney(null)).toBe("–");
    expect(formatNumber("10.000")).toBe("10");
  });

  it("wandelt API-Werte in Eingaben und zurück", () => {
    expect(toInput("19.9900")).toBe("19,99");
    expect(toInput("19.5000")).toBe("19,50");
    expect(toInput("20.0000")).toBe("20");
    expect(toInput("0.1250")).toBe("0,125");
    expect(toInput(null)).toBe("");
    expect(fromInput("1.234,50")).toBe("1234.50");
    expect(fromInput("19,99 €")).toBe("19.99");
    expect(fromInput("10 %")).toBe("10");
    expect(fromInput("2.5")).toBe("2.5");
    expect(fromInput(" ")).toBeNull();
    expect(fromInput("abc")).toBe("abc"); // die API meldet den Fehler am Feld
  });
});

describe("Varianten", () => {
  const value = (id: string) => ({ id, attribute_id: "", label: id, code: id, position: 0, archived_at: null });
  const attributes = [
    { id: "g", kind: "product" as const, name: "Größe", position: 0, archived_at: null, values: [value("S"), value("M"), value("L")] },
    { id: "f", kind: "product" as const, name: "Farbe", position: 1, archived_at: null, values: [value("RT"), value("BL")] },
  ];

  it("zählt die Kombinationen der gewählten Ausprägungen", () => {
    expect(combinationCount(attributes, [])).toBe(0);
    expect(combinationCount(attributes, ["S", "M"])).toBe(2);
    expect(combinationCount(attributes, ["S", "M", "L", "RT", "BL"])).toBe(6);
  });
});
