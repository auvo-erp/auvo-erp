import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Item, SupplierItem } from "./api";
import { SuppliersCard } from "./SuppliersCard";

const ITEM = { id: "11111111-1111-1111-1111-111111111111" } as Item;
const ROW: SupplierItem = {
  id: "22222222-2222-2222-2222-222222222222",
  party_id: "33333333-3333-3333-3333-333333333333",
  party_number: "100001",
  party_name: "Textil Großhandel Nord GmbH",
  supplier_number: "TS-100",
  last_price_net: "4.5000",
  last_price_date: "2026-11-10",
};

function show(readOnly: boolean) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const method = init?.method ?? "GET";
    let body: unknown = [];
    if (path === `/api/artikel/items/${ITEM.id}/suppliers` && method === "GET") body = [ROW];
    else if (path === "/api/parties") body = { items: [{ id: "p2", number: "100002", display_name: "Andere GmbH", city: null }] };
    else if (method !== "GET") body = ROW;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <SuppliersCard item={ITEM} readOnly={readOnly} /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Lieferanten am Artikel", () => {
  it("zeigt Nummer und letzten Preis, legt einen Lieferanten an", async () => {
    const fetch = show(false);
    expect(await screen.findByText("Textil Großhandel Nord GmbH")).toBeTruthy();
    expect(screen.getByDisplayValue("TS-100")).toBeTruthy();
    expect(screen.getByText("10.11.2026")).toBeTruthy();

    await userEvent.type(screen.getByLabelText("Lieferant hinzufügen"), "Andere");
    await userEvent.click(await screen.findByRole("button", { name: /Andere GmbH/ }));
    await userEvent.type(screen.getByLabelText("Artikelnummer beim Lieferanten"), "A-7");
    await userEvent.click(screen.getByRole("button", { name: "Hinzufügen" }));
    const post = fetch.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ party_id: "p2", supplier_number: "A-7" });
  });

  it("nur lesen: keine Eingaben", async () => {
    show(true);
    expect(await screen.findByText("TS-100")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Hinzufügen" })).toBeNull();
  });
});
