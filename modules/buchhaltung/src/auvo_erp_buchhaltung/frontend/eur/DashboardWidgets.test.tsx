import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { changePercent, type DashboardProfit } from "./api";
import { ProfitWidget } from "./DashboardWidgets";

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

const BASE: DashboardProfit = {
  year: 2026,
  date_from: "2026-01-01",
  date_to: "2026-03-15",
  profit: "1100.00",
  income: "3000.00",
  expenses: "1900.00",
  preliminary: false,
  open_checks: 0,
  previous_profit: "1000.00",
  months: [
    { month: "2026-01-01", profit: "800.00" },
    { month: "2026-02-01", profit: "-200.00" },
    { month: "2026-03-01", profit: "500.00" },
  ],
};

describe("Widget Gewinn im laufenden Jahr", () => {
  it("Gewinn mit Vorjahr, Einnahmen und Ausgaben, Monate mit Verlust", async () => {
    show(<ProfitWidget config={{ compare: true, months: true }} w={6} h={4} />, BASE);
    expect(await screen.findByText("Gewinn 2026")).toBeInTheDocument();
    expect(screen.getByText(/\+10 % · Vorjahreszeitraum 1\.000,00/)).toBeInTheDocument();
    expect(screen.getByText("Einnahmen")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Gewinn je Monat 2026" })).toBeInTheDocument();
    expect(screen.getAllByTestId("bar")[1].className).toMatch(/bg-warn/);
    expect(screen.getByText(/ohne Jahreswerte von Hand/)).toBeInTheDocument();
    expect(screen.queryByText(/Vorläufig/)).not.toBeInTheDocument();
  });

  it("vorläufig, Verlust, schmal und ohne Vergleich und Monate", async () => {
    const data = { ...BASE, profit: "-50.00", preliminary: true, open_checks: 2 };
    show(<ProfitWidget config={{ compare: false, months: false }} w={4} h={3} />, data);
    expect(await screen.findByText("Verlust 2026")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "zur EÜR" })).toHaveAttribute("href", "/buchhaltung");
    expect(screen.getByText(/2 Prüfungen offen/)).toBeInTheDocument();
    expect(screen.getByText("bis 15.03.2026")).toBeInTheDocument();
    expect(screen.queryByText("Einnahmen")).not.toBeInTheDocument();
    expect(screen.queryByTestId("bar")).not.toBeInTheDocument();
  });

  it("Veränderung nur bei Gewinn im Vorjahr", () => {
    expect(changePercent("90", "100")).toBe(-10);
    expect(changePercent("90", "-100")).toBeNull();
    expect(changePercent("90", null)).toBeNull();
  });
});
