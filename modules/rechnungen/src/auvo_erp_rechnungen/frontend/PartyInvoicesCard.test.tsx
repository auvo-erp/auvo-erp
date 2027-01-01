import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { InvoiceListItem, PartySummary } from "./api";
import { partyCards, partyStats } from "./index";
import { PartyInvoiceStats } from "./PartyInvoiceStats";
import { PartyInvoicesCard } from "./PartyInvoicesCard";

const SUMMARY: PartySummary = {
  open_total: "1409.00",
  open_count: 4,
  overdue_total: "119.00",
  overdue_count: 1,
  blocked_count: 1,
  revenue: [
    { year: 2026, net: "1200.00" },
    { year: 2025, net: "100.00" },
    { year: 2024, net: "0.00" },
    { year: 2023, net: "0.00" },
    { year: 2022, net: "0.00" },
  ],
  paid_count: 3,
  payment_days_median: 10,
  on_time_percent: 67,
  slowest_invoice: { id: "i9", number: "R202600009", days: 25 },
  last_dunning: { id: "d1", number: "M202600001", level: 1, level_name: "Zahlungserinnerung", dunning_date: "2026-12-01" },
};

const ITEM: InvoiceListItem = {
  id: "i1",
  number: "R202600001",
  kind: "invoice",
  status: "open",
  party_id: "p1",
  party_name: "Brandt Logistik GmbH",
  invoice_date: "2026-10-28",
  due_date: "2026-11-11",
  subject: null,
  customer_reference: null,
  order_number: null,
  total_gross: "119.00",
  amount_due: "119.00",
  paid_amount: "0.00",
  overdue: true,
  dunning_level: 1,
  dunning_block: "Reklamation",
  sent_at: null,
};

function show(permissions: string[], element = <PartyInvoicesCard partyId="p1" />) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const body =
        path === "/api/auth/me"
          ? { permissions, modules: ["rechnungen"], mfa: { state: "ok" } }
          : path === "/api/rechnungen/parties/p1/summary"
            ? SUMMARY
            : { items: [ITEM, { ...ITEM, id: "i2", number: null, status: "draft", overdue: false, dunning_level: 0, dunning_block: null }], total: 12, limit: 10, offset: 0, open_total: "119.00" };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("Karte Rechnungen in der Kundenakte", () => {
  it("ist für die Kundenakte angemeldet (Karte und Kennzahlen)", () => {
    expect(partyCards.map((c) => [c.key, c.permission])).toEqual([["rechnungen", "rechnungen.read"]]);
    expect(partyStats.map((c) => [c.key, c.permission])).toEqual([["rechnungen", "rechnungen.read"]]);
  });

  it("zeigt die letzten Belege mit Mahnsperre, ohne Kennzahlen", async () => {
    show(["rechnungen.read", "rechnungen.write"]);
    expect(await screen.findByRole("link", { name: "R202600001" })).toHaveAttribute("href", "/rechnungen/i1");
    expect(screen.getByRole("link", { name: "Entwurf" })).toHaveAttribute("href", "/rechnungen/i2");
    expect(screen.getByText("Mahnsperre: Reklamation")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Alle 12 Rechnungen des Kunden" })).toHaveAttribute("href", "/rechnungen?kunde=p1");
    expect(await screen.findByRole("link", { name: "Neue Rechnung" })).toHaveAttribute("href", "/rechnungen/neu?kunde=p1");
  });

  it("Kennzahlen: Umsatz, Offenes, Zahlungsverhalten, letzte Mahnung, Jahre", async () => {
    show(["rechnungen.read"], <PartyInvoiceStats partyId="p1" />);
    const pay = await screen.findByRole("link", { name: /Zahlt typischerweise nach/ });
    expect(pay).toHaveTextContent("10 Tagen");
    expect(pay).toHaveTextContent("67 % pünktlich · 3 bezahlte (24 Monate) · längste: 25 Tage (R202600009)");
    expect(pay).toHaveAttribute("href", "/rechnungen/i9");
    expect(screen.getByRole("link", { name: /Überfällig/ })).toHaveAttribute("href", "/rechnungen?kunde=p1&status=overdue");
    expect(screen.getByRole("link", { name: /Offen/ })).toHaveTextContent("4 Rechnungen · 1 mit Mahnsperre");
    expect(screen.getByRole("link", { name: /Letzte Mahnung/ })).toHaveAttribute("href", "/rechnungen/mahnungen/d1");
    const years = screen.getByRole("table", { name: "Umsatz netto je Jahr" });
    expect(Array.from(years.querySelectorAll("th")).map((th) => th.textContent)).toEqual(["2022", "2023", "2024", "2025", "2026"]);
  });

  it("ohne Schreibrecht kein Knopf „Neue Rechnung“", async () => {
    show(["rechnungen.read"]);
    expect(await screen.findByRole("link", { name: "R202600001" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Neue Rechnung" })).not.toBeInTheDocument();
  });
});
