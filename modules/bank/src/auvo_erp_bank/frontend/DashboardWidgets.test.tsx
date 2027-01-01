import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DashboardLines, Line } from "./api";
import { BankLinesWidget } from "./DashboardWidgets";

function show(element: ReactNode, answer: unknown) {
  const fetch = vi.fn(
    async () => new Response(JSON.stringify(answer), { status: 200, headers: { "Content-Type": "application/json" } }),
  );
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

const LINE: Line = {
  id: "a",
  account_id: "k",
  account_name: "Geschäftskonto",
  status: "open",
  booking_date: "2026-12-10",
  value_date: null,
  amount: "119.00",
  currency: "EUR",
  counterparty_name: "Muster GmbH",
  counterparty_iban: null,
  counterparty_email: null,
  remittance: "Folierung",
  info: null,
  result: null,
  note: null,
  account: null,
  account_label: null,
  tax_rate: null,
  transfer: null,
  created_at: "2026-12-10T10:00:00Z",
  done_at: null,
  payments: [],
  suggestion: null,
};

const BASE: DashboardLines = {
  open_count: 1,
  unassigned_count: 2,
  stale: [],
  items: [
    LINE,
    {
      ...LINE,
      id: "b",
      status: "done",
      result: "invoice",
      counterparty_name: "Andere GmbH",
      payments: [{ id: "p", kind: "created", module: "rechnungen", invoice_id: "i", invoice_number: "R2026-00012", amount: "50.00", method: "transfer" }],
    },
    { ...LINE, id: "c", status: "done", result: "other", amount: "-9.90", counterparty_name: "Hausbank", account: "4970" },
  ],
};

describe("Widget Bankbuchungen", () => {
  it("Buchungen mit Zustand, Kacheln mit Links, Einstellungen in der Anfrage", async () => {
    const fetch = show(<BankLinesWidget config={{ limit: 3, only_open: false }} w={6} h={4} />, BASE);
    expect(await screen.findByText("· offen")).toHaveClass("text-warn-text");
    expect(screen.getByText("· R2026-00012")).toBeInTheDocument();
    expect(screen.getByText("· Konto 4970")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Nicht kontiert/ })).toHaveAttribute("href", "/bank/erledigt?zeige=unassigned");
    expect(screen.getByRole("list", { name: "Letzte Buchungen" })).toBeInTheDocument();
    expect(String(fetch.mock.calls[0])).toContain("limit=3");
    expect(String(fetch.mock.calls[0])).not.toContain("only_open");
  });

  it("ohne Modul Buchhaltung keine Kachel, Hinweis auf alte Auszüge", async () => {
    const data = {
      ...BASE,
      unassigned_count: null,
      stale: [
        { id: "k", name: "Geschäftskonto", last_import_at: "2026-12-01T10:00:00Z", days: 10 },
        { id: "t", name: "Tagesgeld", last_import_at: null, days: null },
      ],
    };
    const fetch = show(<BankLinesWidget config={{ only_open: true }} w={6} h={4} />, data);
    expect(await screen.findByText(/Geschäftskonto: letzter Auszug vor 10 Tagen · Tagesgeld: noch kein Auszug/)).toBeInTheDocument();
    expect(screen.queryByText("Nicht kontiert")).not.toBeInTheDocument();
    expect(String(fetch.mock.calls[0])).toContain("only_open=true");
  });

  it("ohne Buchungen ein Hinweis", async () => {
    show(<BankLinesWidget config={{}} w={6} h={4} />, { ...BASE, open_count: 0, items: [] });
    expect(await screen.findByText("Noch keine Bankbuchungen.")).toBeInTheDocument();
  });
});
