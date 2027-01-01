import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { changePercent, type DashboardOpen, type DashboardRevenue } from "./api";
import { DunningProposalsWidget, OpenInvoicesWidget, RevenueWidget } from "./DashboardWidgets";

function show(element: ReactNode, answers: Record<string, unknown>) {
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), "http://localhost").pathname;
    return new Response(JSON.stringify(answers[path] ?? []), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });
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

const OPEN: DashboardOpen = {
  open_total: "338.00",
  open_count: 3,
  overdue_total: "238.00",
  overdue_count: 2,
  items: [
    { id: "a", number: "R2026-00001", party_id: "p", party_name: "Andere GmbH", due_date: "2026-10-25", rest: "119.00", days_overdue: 46 },
    { id: "b", number: "R2026-00002", party_id: "p", party_name: "Muster GmbH", due_date: "2026-12-20", rest: "100.00", days_overdue: -10 },
  ],
};

describe("Widgets Rechnungen", () => {
  it("Offene Rechnungen: Summen, Liste und Einstellungen in der Anfrage", async () => {
    const fetch = show(<OpenInvoicesWidget config={{ limit: 3, overdue_only: false }} w={6} h={4} />, {
      "/api/rechnungen/dashboard/open": OPEN,
    });
    expect(await screen.findByText("2 Rechnungen überfällig")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Überfällig/ })).toHaveAttribute("href", "/rechnungen?status=overdue");
    expect(screen.getByRole("link", { name: /R2026-00001/ })).toHaveAttribute("href", "/rechnungen/a");
    expect(screen.getByText(/46 Tage überfällig/)).toBeInTheDocument();
    expect(screen.getByText(/fällig 20\.12\.2026/)).toBeInTheDocument();
    expect(String(fetch.mock.calls[0][0])).toContain("limit=3&overdue_only=false");
  });

  it("Offene Rechnungen: Hinweis ohne offene Rechnungen", async () => {
    show(<OpenInvoicesWidget config={{}} w={6} h={4} />, {
      "/api/rechnungen/dashboard/open": { ...OPEN, open_total: "0.00", open_count: 0, overdue_total: "0.00", overdue_count: 0, items: [] },
    });
    expect(await screen.findByText("Keine offenen Rechnungen.")).toBeInTheDocument();
  });

  it("Umsatz: Summe, Vergleich zum Vorjahr und Monate", async () => {
    const data: DashboardRevenue = {
      period: "quarter",
      date_from: "2026-10-01",
      date_to: "2026-12-10",
      net: "1100.00",
      previous_from: "2025-10-01",
      previous_to: "2025-12-10",
      previous_net: "1000.00",
      months: [
        { year: 2026, month: 10, net: "0.00" },
        { year: 2026, month: 11, net: "100.00" },
        { year: 2026, month: 12, net: "1000.00" },
      ],
    };
    const fetch = show(<RevenueWidget config={{ period: "quarter" }} w={6} h={4} />, {
      "/api/rechnungen/dashboard/revenue": data,
    });
    expect(await screen.findByText("Laufendes Quartal · netto")).toBeInTheDocument();
    expect(screen.getByText(/\+10 % · Vorjahr: 1\.000,00/)).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Umsatz netto je Monat" })).toBeInTheDocument();
    expect(String(fetch.mock.calls[0][0])).toContain("period=quarter");
  });

  it("Mahnvorschläge: Summe über Kunden und Stufen", async () => {
    const group = (party_id: string, n: number, open_total: string) => ({
      party_id,
      party_name: party_id,
      level: 1,
      level_name: "Zahlungserinnerung",
      consumer: false,
      items: Array.from({ length: n }, () => ({})),
      open_total,
      interest_total: "0.00",
      flat_fee_total: "0.00",
      fee: "0.00",
      total: open_total,
    });
    show(<DunningProposalsWidget />, {
      "/api/rechnungen/dunning/proposals": [group("a", 2, "200.00"), group("b", 1, "50.50")],
    });
    expect(await screen.findByText("3 Rechnungen bei 2 Kunden · zum Mahnlauf")).toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveAttribute("href", "/rechnungen/mahnungen");
  });

  it("Veränderung zum Vorjahr", () => {
    expect(changePercent("1100", "1000")).toBe(10);
    expect(changePercent("500", "1000")).toBe(-50);
    expect(changePercent("500", "0")).toBeNull();
  });
});
