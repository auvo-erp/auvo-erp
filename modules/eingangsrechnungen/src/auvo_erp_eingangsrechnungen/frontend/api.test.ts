import { describe, expect, it } from "vitest";

import { cents, lineAmount, openAmount, taxPreview } from "./api";

describe("Vorschau der Summen (wie service.tax_rows im Backend)", () => {
  it("rechnet netto je Steuersatz", () => {
    const rows = taxPreview(
      [
        { name: "T-Shirt", quantity: "2", unit_price: "10,00", tax_rate: "19" },
        { name: "Buch", quantity: "1", unit_price: "5", tax_rate: "7" },
      ],
      false,
      {},
    );
    expect(rows).toEqual([
      { rate: 19, net: 20, vat: 3.8, computed: 3.8 },
      { rate: 7, net: 5, vat: 0.35, computed: 0.35 },
    ]);
  });

  it("zieht beim Kassenbon die Steuer aus dem Bruttobetrag", () => {
    const line = { name: "Super E10", quantity: "40,12", unit_price: "1,799", tax_rate: "19" };
    expect(lineAmount(line)).toBe(72.18);
    expect(taxPreview([line], true, {})).toEqual([{ rate: 19, net: 60.66, vat: 11.52, computed: 11.52 }]);
  });

  it("nimmt die Steuer laut Beleg, wenn angegeben", () => {
    const rows = taxPreview([{ name: "x", quantity: "2", unit_price: "10", tax_rate: "19" }], false, { "19": 3.81 });
    expect(rows[0]).toEqual({ rate: 19, net: 20, vat: 3.81, computed: 3.8 });
  });

  it("rundet kaufmännisch und kennt offene Beträge nur bei offenen Belegen", () => {
    expect(cents(0.125)).toBe(0.13);
    expect(cents(-0.125)).toBe(-0.13);
    expect(openAmount({ status: "partial", total_gross: "29.15", paid_amount: "20" })).toBe(9.15);
    expect(openAmount({ status: "draft", total_gross: "29.15", paid_amount: "0" })).toBe(0);
  });
});
