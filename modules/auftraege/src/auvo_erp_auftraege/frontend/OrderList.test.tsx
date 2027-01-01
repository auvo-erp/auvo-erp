import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { OrderList as List } from "./api";
import { OrderList } from "./OrderList";

const LIST: List = {
  items: [
    {
      id: "o1",
      number: "AB202600003",
      status: "done",
      party_id: "p1",
      party_name: "Muster GmbH",
      order_date: "2026-12-01",
      delivery_date: "2026-12-20",
      customer_reference: "B-4711",
      subject: "Fahrzeugfolierung",
      total_gross: "119.00",
      invoiced_at: "2026-12-12T10:00:00Z",
    },
  ],
  total: 1,
  limit: 50,
  offset: 0,
};

function show(url = "/auftraege") {
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const body =
      path === "/api/auth/me"
        ? { permissions: ["auftraege.*"], modules: ["auftraege"], mfa: { state: "ok" } }
        : path === "/api/auftraege/orders"
          ? LIST
          : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/auftraege", element: <OrderList /> }], { initialEntries: [url] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Auftragsliste", () => {
  it("zeigt Aufträge mit Status und filtert über die Chips", async () => {
    const fetch = show();
    expect(await screen.findByRole("link", { name: "Muster GmbH" })).toHaveAttribute("href", "/auftraege/o1");
    expect(screen.getByText("Abgerechnet")).toBeInTheDocument();
    expect(screen.getByText(/Bestellung B-4711/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Nicht abgerechnet" }));
    await waitFor(() => expect(String(fetch.mock.calls.at(-1)?.[0])).toContain("status=uninvoiced"));
  });

  it("sortiert nach Liefertermin, wenn ein Datum gesetzt ist", async () => {
    const fetch = show("/auftraege?liefer_bis=2026-12-31&sort=delivery");
    await screen.findByRole("link", { name: "Muster GmbH" });
    const url = String(fetch.mock.calls.find((c) => String(c[0]).startsWith("/api/auftraege/orders"))?.[0]);
    expect(url).toContain("delivery_to=2026-12-31");
    expect(url).toContain("sort=delivery");
  });
});
