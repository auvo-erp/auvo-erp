import { describe, expect, it } from "vitest";

import { absAmount, counterpartyId, distribute, initialMode, type Line, modesFor, type Suggestion, sumOf } from "./api";

const SUGGESTION: Suggestion = {
  party_id: null,
  party_name: null,
  by_name: false,
  shared_iban: false,
  reasons: [],
  invoices: [],
  preselected: [],
  skonto: false,
  payments: [],
  rule_id: null,
  rule_pattern: null,
  purchases: [],
  purchase_preselected: [],
  purchase_skonto: false,
  account: null,
  account_label: null,
  tax_rate: null,
  own_account: false,
  transfers: [],
};

function line(amount: string, s: Partial<Suggestion> = {}): Line {
  return {
    id: "l1",
    account_id: "a1",
    account_name: "Geschäftskonto",
    status: "open",
    booking_date: "2026-12-01",
    value_date: null,
    amount,
    currency: "EUR",
    counterparty_name: "Muster",
    counterparty_iban: null,
    counterparty_email: null,
    remittance: null,
    info: null,
    result: null,
    note: null,
    account: null,
    account_label: null,
    tax_rate: null,
    transfer: null,
    created_at: "2026-12-01T10:00:00Z",
    done_at: null,
    payments: [],
    suggestion: { ...SUGGESTION, ...s },
  };
}

const TRANSFER = {
  id: "t1",
  account_id: "a2",
  account_name: "Tagesgeld",
  booking_date: "2026-12-01",
  amount: "500.00",
  counterparty_name: null,
};

describe("Wege einer Buchung", () => {
  it("Eingang: Rechnungen, mit Eingangsrechnungen auch Gutschriften", () => {
    expect(modesFor(line("10.00"), { purchases: false })).toEqual(["invoices", "payments", "other"]);
    expect(modesFor(line("10.00"), { purchases: true })).toEqual(["invoices", "purchases", "payments", "other"]);
  });

  it("Ausgang: keine Rechnungen an Kunden, Umbuchung nur mit Gegenbuchung", () => {
    expect(modesFor(line("-10.00"), { purchases: true })).toEqual(["purchases", "payments", "other"]);
    expect(modesFor(line("-500.00", { transfers: [TRANSFER] }), { purchases: false })).toEqual([
      "payments",
      "other",
      "transfer",
    ]);
  });

  it("wählt vor, was der Vorschlag trifft", () => {
    const opt = { purchases: true };
    expect(initialMode(line("-10.00"), opt)).toBe("purchases");
    expect(initialMode(line("-10.00"), { purchases: false })).toBe("other");
    expect(initialMode(line("-10.00", { account: "4970" }), opt)).toBe("other");
    expect(initialMode(line("-500.00", { transfers: [TRANSFER] }), opt)).toBe("transfer");
    expect(initialMode(line("10.00", { preselected: ["r1"], account: "4970" }), opt)).toBe("invoices");
    expect(initialMode(line("10.00", { purchase_preselected: ["e1"] }), opt)).toBe("purchases");
  });

  it("Betrag ohne Vorzeichen", () => {
    expect(absAmount("-29.15")).toBe("29.15");
    expect(absAmount("29.15")).toBe("29.15");
  });
});

describe("distribute", () => {
  it("verteilt der Reihe nach, die letzte bekommt den Rest", () => {
    const r = distribute("100.00", [
      { id: "a", open: "59.50" },
      { id: "b", open: "40.50" },
    ]);
    expect(r.error).toBeNull();
    expect(r.allocations).toEqual([
      { invoice_id: "a", amount: "59.50", rest: "0.00" },
      { invoice_id: "b", amount: "40.50", rest: "0.00" },
    ]);
  });

  it("zeigt Rest (Skonto) und Überzahlung", () => {
    expect(distribute("116.62", [{ id: "a", open: "119.00" }]).allocations[0].rest).toBe("2.38");
    expect(distribute("120.00", [{ id: "a", open: "119.00" }]).allocations[0].rest).toBe("-1.00");
  });

  it("meldet, wenn eine Rechnung nichts bekäme", () => {
    const r = distribute("50.00", [
      { id: "a", open: "59.50" },
      { id: "b", open: "40.50" },
    ]);
    expect(r.error).toMatch(/reicht nicht/);
  });

  it("summiert in Cent", () => {
    expect(sumOf(["0.10", "0.20"])).toBe("0.30");
  });
});

describe("counterpartyId", () => {
  it("zeigt die IBAN, sonst die PayPal-Adresse", () => {
    expect(counterpartyId({ counterparty_iban: "DE89 3704 0044 0532 0130 00", counterparty_email: null })).toBe(
      "DE89 3704 0044 0532 0130 00",
    );
    expect(counterpartyId({ counterparty_iban: null, counterparty_email: "kunde@example.com" })).toBe("kunde@example.com");
    expect(counterpartyId({ counterparty_iban: null, counterparty_email: null })).toBeNull();
  });
});
