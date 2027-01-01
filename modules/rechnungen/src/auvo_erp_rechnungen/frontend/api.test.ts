import { describe, expect, it } from "vitest";

import {
  partyFormatLabel,
  addDays,
  type DunningItem,
  type DunningLevel,
  invoiceRecipient,
  invoiceTitle,
  levelsPayload,
  type PartyDetail,
  openAmount,
  pdfFilename,
  type ProposalGroup,
  selectionSummary,
  sourceLabel,
  suggestsSkonto,
} from "./api";
import { dunningFilename } from "./DunningDetail";
import { customDue, skontoPayload } from "./InvoiceForm";
import { sendHint, splitAddresses } from "./SendCard";

// Rechenregeln und Positionseditor testet der Kern (src/lines in @auvo/core)

describe("Rechnungen", () => {
  it("schlägt Skonto nur in der Frist und für einen kleinen Rest vor", () => {
    const inv = { skonto_amount: "2.38", skonto_until: "2026-12-16", amount_due: "119.00", paid_amount: "0.00" };
    expect(suggestsSkonto(inv, "2026-12-16", 116.62)).toBe(true);
    expect(suggestsSkonto(inv, "2026-12-16", 116.6)).toBe(true); // Cent-Abweichung
    expect(suggestsSkonto(inv, "2026-12-17", 116.62)).toBe(false); // Frist vorbei
    expect(suggestsSkonto(inv, "2026-12-10", 100)).toBe(false); // Rest größer als Skonto
    expect(suggestsSkonto(inv, "2026-12-10", 119)).toBe(false); // voll bezahlt
    expect(suggestsSkonto({ ...inv, skonto_amount: null }, "2026-12-10", 116.62)).toBe(false);
  });

  it("sendet Skonto beim Anlegen nur, wenn eingetragen", () => {
    expect(skontoPayload({ skonto: "", skonto_days: "" }, false)).toEqual({});
    expect(skontoPayload({ skonto: "", skonto_days: "" }, true)).toEqual({ skonto_percent: null, skonto_days: null });
    expect(skontoPayload({ skonto: "2,5", skonto_days: "10" }, false)).toEqual({ skonto_percent: "2.5", skonto_days: 10 });
  });

  it("rechnet die Fälligkeit wie das Backend", () => {
    expect(addDays("2026-12-05", 14)).toBe("2026-12-19");
    expect(addDays("2026-12-20", 30)).toBe("2027-01-19");
    expect(addDays("2026-02-27", 2)).toBe("2026-03-01");
    expect(customDue({ invoice_date: "2026-12-05", payment_terms_days: 14, due_date: "2026-12-19" })).toBe(false);
    expect(customDue({ invoice_date: "2026-12-05", payment_terms_days: 14, due_date: "2026-12-31" })).toBe(true);
  });

  it("benennt Rechnungen und PDFs wie das Backend", () => {
    expect(pdfFilename({ kind: "invoice", number: "R202600001" })).toBe("Rechnung_R202600001.pdf");
    expect(pdfFilename({ kind: "cancellation", number: "R202600002" })).toBe("Stornorechnung_R202600002.pdf");
    expect(pdfFilename({ kind: "credit_note", number: "R202600003" })).toBe("Rechnungskorrektur_R202600003.pdf");
    expect(pdfFilename({ kind: "advance", number: null })).toBe("Abschlagsrechnung_Vorschau.pdf");
    expect(invoiceTitle({ kind: "final", number: null })).toBe("Schlussrechnung (Entwurf)");
  });

  it("rechnet den offenen Betrag centgenau", () => {
    expect(openAmount({ amount_due: "119.00", paid_amount: "100.10" })).toBe(18.9);
    expect(openAmount({ amount_due: "-833.00", paid_amount: "0" })).toBe(-833);
  });

  it("erklärt, was beim Senden passiert", () => {
    expect(sendHint({ status: "draft" })).toMatch(/festgeschrieben/);
    expect(sendHint({ status: "open" })).toMatch(/aufbewahrte PDF/);
    expect(splitAddresses("a@example.com; b@example.com")).toEqual(["a@example.com", "b@example.com"]);
  });
});

describe("Mahnwesen", () => {
  const item = (id: string, open: string, interest = "0.00", flat = "0.00"): DunningItem => ({
    invoice_id: id,
    invoice_number: `R2026000${id}`,
    invoice_date: "2026-11-01",
    due_date: "2026-11-15",
    amount_due: open,
    paid_amount: "0.00",
    open_amount: open,
    interest_from: null,
    interest_days: 0,
    interest,
    flat_fee: flat,
  });
  const group = (party: string, fee: string, items: DunningItem[]): ProposalGroup => ({
    party_id: party,
    party_name: party,
    level: 2,
    level_name: "1. Mahnung",
    consumer: false,
    items,
    open_total: "0",
    interest_total: "0",
    flat_fee_total: "0",
    fee,
    total: "0",
  });

  it("zählt nur gewählte Rechnungen und Gebühren betroffener Mahnungen", () => {
    const groups = [
      group("a", "5.00", [item("1", "119.00", "0.48", "40.00"), item("2", "50.00")]),
      group("b", "5.00", [item("3", "10.00")]),
    ];
    expect(selectionSummary(groups, new Set(["1", "2", "3"]))).toEqual({ invoices: 3, dunnings: 2, total: 229.48 });
    expect(selectionSummary(groups, new Set(["2"]))).toEqual({ invoices: 1, dunnings: 1, total: 55 });
    expect(selectionSummary(groups, new Set())).toEqual({ invoices: 0, dunnings: 0, total: 0 });
  });

  it("nummeriert Stufen beim Speichern neu und lässt die ID weg", () => {
    const level: DunningLevel = {
      id: "x",
      level: 3,
      name: "Letzte Mahnung",
      days: 14,
      deadline_days: 7,
      fee: "0.00",
      interest: true,
      flat_fee: false,
      intro: null,
      closing: null,
    };
    const { id: _id, ...rest } = level;
    expect(levelsPayload([level])).toEqual([{ ...rest, level: 1 }]);
  });

  it("benennt das PDF wie das Backend", () => {
    expect(dunningFilename({ number: "M202600001" })).toBe("Mahnung_M202600001.pdf");
    expect(dunningFilename({ number: null })).toBe("Mahnung_Vorschau.pdf");
  });
});

describe("sourceLabel", () => {
  it("benennt die Herkunft einer Zahlung", () => {
    expect(sourceLabel("bank")).toBe("Kontoauszug");
    expect(sourceLabel("kasse")).toBe("kasse");
    expect(sourceLabel(null)).toBeNull();
  });
});

describe("invoiceRecipient", () => {
  const party: PartyDetail = {
    id: "p1",
    display_name: "Brandt Logistik GmbH",
    email: "info@example.com",
    payment_terms_days: 14,
    contacts: [{ id: "k1", first_name: "Eva", last_name: "Brandt", email: "eva@example.com", is_primary: true }],
  };

  it("nimmt die E-Mail für Rechnungen, sonst Ansprechpartner, sonst Kunde", () => {
    expect(invoiceRecipient({ ...party, invoice_email: "rechnung@example.com" }, "k1")).toBe("rechnung@example.com");
    expect(invoiceRecipient({ ...party, invoice_email: null }, "k1")).toBe("eva@example.com");
    expect(invoiceRecipient(party, null)).toBe("info@example.com");
    expect(invoiceRecipient(undefined, null)).toBe("");
  });
});

describe("partyFormatLabel", () => {
  it("nennt das Format, das ohne Angabe an der Rechnung gilt", () => {
    expect(partyFormatLabel("xrechnung", "zugferd")).toBe("Wie beim Kunden (XRechnung)");
    expect(partyFormatLabel("standard", "zugferd")).toBe("Wie beim Kunden (Standard: ZUGFeRD)");
    expect(partyFormatLabel("standard", undefined)).toBe("Wie beim Kunden (Standard)");
    expect(partyFormatLabel(undefined, "pdf")).toBe("Wie beim Kunden");
  });
});
