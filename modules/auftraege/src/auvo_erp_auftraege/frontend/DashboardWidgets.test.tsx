import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DashboardOrders } from "./api";
import { OrdersWidget } from "./DashboardWidgets";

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

const BASE: DashboardOrders = {
  active_count: 3,
  active_net: "300.00",
  late_count: 1,
  uninvoiced_count: 2,
  uninvoiced_net: "200.00",
  list: "delivery",
  items: [
    { id: "a", number: "AB2026-0001", status: "in_progress", party_id: "p", party_name: "Andere GmbH", subject: "Folierung", total_net: "100.00", delivery_date: "2026-12-08", days_to_delivery: -2, done_on: null },
    { id: "b", number: "AB2026-0002", status: "confirmed", party_id: "p", party_name: "Muster GmbH", subject: null, total_net: "100.00", delivery_date: "2026-12-15", days_to_delivery: 5, done_on: null },
    { id: "c", number: "AB2026-0003", status: "confirmed", party_id: "p", party_name: "Muster GmbH", subject: null, total_net: "100.00", delivery_date: null, days_to_delivery: null, done_on: null },
  ],
};

describe("Widget Aufträge", () => {
  it("Liefertermine: verspätete markiert, Einstellungen in der Anfrage", async () => {
    const fetch = show(<OrdersWidget config={{ limit: 3, list: "delivery" }} w={6} h={4} />, BASE);
    expect(await screen.findByText("3 Aufträge · 1 verspätet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Nicht abgerechnet/ })).toHaveAttribute("href", "/auftraege?status=uninvoiced");
    expect(screen.getByText(/2 Tage verspätet/)).toHaveClass("text-warn-text");
    expect(screen.getByText(/Liefertermin 15\.12\.2026/)).toBeInTheDocument();
    expect(screen.getByText(/ohne Liefertermin/)).toBeInTheDocument();
    expect(String(fetch.mock.calls[0])).toContain("limit=3&list=delivery");
  });

  it("Nicht abgerechnet mit Erledigt-Datum", async () => {
    const data = { ...BASE, list: "uninvoiced" as const, items: [{ ...BASE.items[0], status: "done" as const, done_on: "2026-11-30" }] };
    show(<OrdersWidget config={{}} w={6} h={4} />, data);
    expect(await screen.findByText(/erledigt 30\.11\.2026/)).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Nicht abgerechnet" })).toBeInTheDocument();
  });

  it("ohne Aufträge ein Hinweis", async () => {
    show(<OrdersWidget config={{}} w={6} h={4} />, { ...BASE, active_count: 0, uninvoiced_count: 0, late_count: 0, items: [] });
    expect(await screen.findByText("Keine laufenden oder offenen Aufträge.")).toBeInTheDocument();
  });
});
