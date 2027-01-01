import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { OrderStock } from "./api";
import { OrderCard } from "./OrderCard";

const ID = "22222222-2222-2222-2222-222222222222";
const RESERVED: OrderStock = {
  order_id: ID,
  state: "reserved",
  issued_at: null,
  lines: [
    { item_id: "i1", number: "10001", name: "T-Shirt", unit: "C62", quantity: "5.000", tracked: true, stock: "6.000", available: "3.000", issued: "0" },
    { item_id: "i2", number: "10002", name: "Cap", unit: "C62", quantity: "2.000", tracked: false, stock: "0", available: "0", issued: "0" },
  ],
};

function show(data: OrderStock) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_input: RequestInfo | URL) => new Response(JSON.stringify(data), { status: 200, headers: { "Content-Type": "application/json" } })),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <OrderCard id={ID} /> }]);
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("Karte Lager auf der Auftragsseite", () => {
  it("reserviert: verfügbar und Warnung, wenn es nicht reicht", async () => {
    show(RESERVED);
    expect(await screen.findByText(/Ausgebucht wird mit jedem Lieferschein/)).toBeTruthy();
    expect(screen.getByText("reicht nicht: es fehlen 2 Stück")).toBeTruthy();
    expect(screen.getByText("Bestand nicht geführt")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Verfügbar" })).toBeTruthy();
  });

  it("ausgebucht: Menge und Datum, keine Spalte verfügbar", async () => {
    show({ ...RESERVED, state: "issued", issued_at: "2026-12-11T09:00:00Z", lines: [{ ...RESERVED.lines[0], issued: "5.000" }] });
    expect(await screen.findByText(/Ausgebucht am 11.12.2026/)).toBeTruthy();
    expect(screen.queryByRole("columnheader", { name: "Verfügbar" })).toBeNull();
    expect(screen.queryByText(/reicht nicht/)).toBeNull();
  });
});
