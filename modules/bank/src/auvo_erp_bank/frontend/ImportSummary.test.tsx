import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ImportResult, PrivateEntry } from "./api";
import { ImportSummary } from "./ImportCard";

const ENTRY: PrivateEntry = {
  entry_hash: "h1",
  booking_date: "2026-12-01",
  value_date: "2026-12-01",
  amount: "-29.15",
  currency: "EUR",
  counterparty_name: "Textil Großhandel Nord",
  counterparty_iban: "DE12500105170648489890",
  counterparty_email: "",
  remittance: "RE-4711",
  info: "",
  end_to_end: "",
  mandate_id: "",
  signature: "s",
};
const RESULT: ImportResult = {
  account_id: "a1",
  account_name: "Geschäftskonto",
  entries: 3,
  business: 0,
  known: 0,
  outgoing: 0,
  pending: 0,
  other: 0,
  fees: 0,
  private_rule: 1,
  private: [
    { ...ENTRY, recognized: true },
    { ...ENTRY, entry_hash: "h2", amount: "12.00", counterparty_name: "Privatperson", recognized: false },
  ],
  balance: null,
  balance_date: null,
};

function show() {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } })));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ImportSummary result={RESULT} onClose={() => {}} />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("Zusammenfassung nach dem Einlesen", () => {
  it("hakt früher private, jetzt erkannte Buchungen schon an", () => {
    show();
    expect(screen.getByText(/1 privat ausgeblendet · 1 früher privat, jetzt als geschäftlich erkannt · 1 privat durch Regel/)).toBeInTheDocument();
    const boxes = screen.getAllByRole("checkbox", { name: /übernehmen$/ });
    expect(boxes[0]).toBeChecked();
    expect(boxes[1]).not.toBeChecked();
    expect(screen.getByText("Früher privat, jetzt als geschäftlich erkannt")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Als geschäftlich übernehmen" })).toBeEnabled();
  });
});
