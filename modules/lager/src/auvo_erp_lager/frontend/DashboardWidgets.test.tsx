import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Dashboard } from "./api";
import { StockWidget } from "./DashboardWidgets";

function show(answer: Dashboard) {
  const fetch = vi.fn(
    async (_input: RequestInfo | URL) =>
      new Response(JSON.stringify(answer), { status: 200, headers: { "Content-Type": "application/json" } }),
  );
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <StockWidget config={{ limit: 3 }} w={6} h={4} /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

const DATA: Dashboard = {
  summary: { tracked_count: 12, below_count: 1, negative_count: 0, value: "1234.50", without_price: 2 },
  below: [
    {
      item_id: "v1",
      number: "10001-M",
      name: "Polo (M)",
      parent_id: "p1",
      category_id: null,
      unit: "C62",
      archived: false,
      tracked: true,
      stock: "2.000",
      reserved: "0",
      available: "2.000",
      min_stock: "10.000",
      bin: null,
      purchase_price_net: null,
      value: null,
    },
  ],
  receipts: [{ id: "r1", number: "WE202600003", party_name: "Textil Nord GmbH", receipt_date: "2026-12-10", line_count: 2 }],
};

describe("Widget Lager", () => {
  it("Kennzahlen, Artikel unter Mindestbestand, letzte Wareneingänge", async () => {
    const fetch = show(DATA);
    expect(await screen.findByText("1.234,50 €")).toBeTruthy();
    expect(screen.getByText("2 Artikel ohne Preis")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Polo (M)" }).getAttribute("href")).toBe("/artikel/p1");
    expect(screen.getByText("2 Stück von 10")).toBeTruthy();
    expect(screen.getByText("10.12.2026 · 2 Positionen")).toBeTruthy();
    expect(String(fetch.mock.calls[0][0])).toContain("limit=3");
  });

  it("ohne Produkte ein Hinweis", async () => {
    show({ ...DATA, summary: { ...DATA.summary, tracked_count: 0 }, below: [], receipts: [] });
    expect(await screen.findByText("Noch keine Produkte im Lager.")).toBeTruthy();
  });
});
