import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { InvoiceStock, ReceiptListItem } from "./api";
import { InvoiceCard } from "./InvoiceCard";

const ID = "33333333-3333-3333-3333-333333333333";
const STOCK: InvoiceStock = {
  invoice_id: ID,
  number: "ER2026-00012",
  party_id: "p1",
  linkable: true,
  lines: [
    { item_id: "i1", item_number: "10001", item_name: "T-Shirt", invoiced: "12.000", received: "12.000", open: "0.000" },
    { item_id: "i2", item_number: "10002", item_name: "Cap", invoiced: "5.000", received: "3.000", open: "2.000" },
  ],
  hints: ["Position 7 (Cap Karton): Einheit passt nicht zum Artikel, bitte von Hand einbuchen"],
  receipts: [{ id: "r1", number: "WE202600003", status: "booked", receipt_date: "2026-12-02", delivery_note: "LS-88" }],
};
const FREE: ReceiptListItem = {
  id: "r9",
  number: "WE202600007",
  status: "booked",
  party_id: "p1",
  party_name: "Textil Nord",
  receipt_date: "2026-12-05",
  delivery_note: null,
  invoice_id: null,
  invoice_number: null,
  line_count: 1,
  quantity: "2.000",
  has_file: false,
};

function show(data: InvoiceStock, permissions: string[] = ["*"]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    let body: unknown = [];
    if (url.pathname === "/api/auth/me") body = { permissions, modules: ["artikel", "lager", "eingangsrechnungen"], mfa: { state: "ok" } };
    else if (url.pathname === `/api/lager/invoices/${ID}`) body = data;
    else if (url.pathname === "/api/lager/receipts" && method === "GET") body = { total: 1, items: [FREE] };
    else if (url.pathname === `/api/lager/receipts/${FREE.id}/invoice`) body = { id: FREE.id };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <InvoiceCard id={ID} /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Karte Lager an der Eingangsrechnung", () => {
  it("zeigt berechnet, eingegangen, offen, Hinweise und Wareneingänge", async () => {
    show(STOCK);
    expect(await screen.findByText("Noch nicht alles eingegangen.")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Offen" })).toBeTruthy();
    expect(screen.getByText(/Einheit passt nicht/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "WE202600003" }).getAttribute("href")).toBe("/lager/wareneingang/r1");
    expect(await screen.findByRole("button", { name: "Wareneingang anlegen" })).toBeTruthy();
  });

  it("ordnet einen gebuchten Wareneingang zu", async () => {
    const fetch = show(STOCK);
    await userEvent.click(await screen.findByRole("button", { name: "Wareneingang zuordnen" }));
    expect(await screen.findByText("WE202600007")).toBeTruthy();
    const listCall = fetch.mock.calls.find(([u]) => String(u).startsWith("/api/lager/receipts?"));
    expect(String(listCall?.[0])).toContain("without_invoice=true");
    await userEvent.click(screen.getByRole("button", { name: "Zuordnen" }));
    const put = fetch.mock.calls.find(([u, init]) => String(u).endsWith(`/receipts/${FREE.id}/invoice`) && init?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({ invoice_id: ID });
  });

  it("ohne Schreibrecht und bei stornierter Rechnung keine Knöpfe", async () => {
    show({ ...STOCK, linkable: false, receipts: [] }, ["lager.read"]);
    expect(await screen.findByText(/Rechnung ist storniert/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Wareneingang anlegen" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Wareneingang zuordnen" })).toBeNull();
  });
});
