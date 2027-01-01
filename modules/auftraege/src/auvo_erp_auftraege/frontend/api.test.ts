import { describe, expect, it } from "vitest";

import { addressText, documentFilename, type Order, type OrderDocument } from "./api";
import { sendHint, splitAddresses } from "./SendCard";

// Rechenregeln und Positionseditor testet der Kern (src/lines in @auvo/core)

const DOC: OrderDocument = { id: "d", kind: "confirmation", revision: 1, created_at: "2026-12-05T10:00:00Z", sent_at: null, number: null, delivery_date: null, cancelled_at: null, lines: [] };

describe("Aufträge", () => {
  it("benennt Belege wie das Backend", () => {
    expect(documentFilename(DOC, "AT202600001")).toBe("Auftragsbestaetigung_AT202600001.pdf");
    expect(documentFilename({ ...DOC, kind: "delivery_note", revision: 2 }, "AT202600001")).toBe(
      "Lieferschein_AT202600001_2.pdf",
    );
  });

  it("baut die Lieferanschrift aus einer Adresse", () => {
    const a = { id: "a", kind: "shipping", street: "Lagerweg 2", street2: null, postal_code: "20457", city: "Hamburg", country: "DE", is_default: true };
    expect(addressText(a)).toBe("Lagerweg 2\n20457 Hamburg");
    expect(addressText({ ...a, street2: "Tor 3", country: "AT" })).toBe("Lagerweg 2\nTor 3\n20457 Hamburg\nAT");
  });

  it("erklärt, was beim Senden passiert", () => {
    const order = { status: "draft", changed_since_confirmation: false } as Order;
    expect(sendHint(order)).toMatch(/bestätigt/);
    expect(sendHint({ ...order, status: "confirmed", changed_since_confirmation: true })).toMatch(/Geänderte/);
    expect(sendHint({ ...order, status: "confirmed" })).toMatch(/letzte/);
  });

  it("trennt Mailadressen", () => {
    expect(splitAddresses("a@example.com; b@example.com")).toEqual(["a@example.com", "b@example.com"]);
  });
});
