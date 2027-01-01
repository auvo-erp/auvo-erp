import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Receipt } from "./api";
import { ReceiptPage } from "./ReceiptPage";

const DRAFT: Receipt = {
  id: "r1",
  number: null,
  status: "draft",
  party_id: "p1",
  party_name: "Textil Nord",
  receipt_date: "2026-12-05",
  delivery_note: "LS-88",
  note: null,
  invoice_id: null,
  invoice_number: null,
  file_name: null,
  booked_at: null,
  cancelled_at: null,
  cancel_reason: null,
  created_at: "2026-12-05T08:00:00Z",
  lines: [{ id: "l1", position: 1, item_id: "i1", item_number: "10001", item_name: "T-Shirt", quantity: "12.000", note: null }],
  warnings: [],
  invoice_hints: [],
  invoices_enabled: false,
};
const BOOKED: Receipt = { ...DRAFT, id: "r2", number: "WE202600003", status: "booked", booked_at: "2026-12-05T09:00:00Z" };

function show(receipt: Receipt) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    let body: unknown = [];
    if (url.pathname === "/api/auth/me") body = { permissions: ["*"], modules: ["artikel", "lager"], mfa: { state: "ok" } };
    else if (url.pathname === `/api/lager/receipts/${receipt.id}` && method === "GET") body = receipt;
    else if (url.pathname.startsWith("/api/lager/receipts/")) body = { ...receipt, status: "booked" };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(
    [
      { path: "/lager/wareneingang/:id", element: <ReceiptPage /> },
      { path: "/lager/wareneingang", element: <p>Liste</p> },
    ],
    { initialEntries: [`/lager/wareneingang/${receipt.id}`] },
  );
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

const calls = (fetch: ReturnType<typeof show>, method: string) =>
  fetch.mock.calls.filter(([, init]) => (init?.method ?? "GET") === method).map(([url]) => String(url));

afterEach(() => vi.unstubAllGlobals());

describe("ReceiptPage", () => {
  it("bucht einen Entwurf erst nach der Rückfrage", async () => {
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    const fetch = show(DRAFT);
    expect(await screen.findByRole("heading", { name: "Wareneingang von Textil Nord" })).toBeTruthy();
    expect(screen.getByText("10001 T-Shirt")).toBeTruthy();

    await userEvent.click(await screen.findByRole("button", { name: /Speichern und buchen/ }));
    expect(confirm).toHaveBeenCalledOnce();
    expect(calls(fetch, "POST")).toEqual([]);

    confirm.mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: /Speichern und buchen/ }));
    await vi.waitFor(() => expect(calls(fetch, "POST")).toContain("/api/lager/receipts/r1/book"));
    expect(calls(fetch, "PUT")).toContain("/api/lager/receipts/r1");
  });

  it("storniert einen gebuchten Wareneingang mit Grund", async () => {
    const prompt = vi.fn(() => "Falsch geliefert");
    vi.stubGlobal("prompt", prompt);
    const fetch = show(BOOKED);
    expect(await screen.findByText("WE202600003")).toBeTruthy();
    await userEvent.click(await screen.findByRole("button", { name: /Stornieren/ }));
    expect(prompt).toHaveBeenCalledOnce();
    await vi.waitFor(() => expect(calls(fetch, "POST")).toContain("/api/lager/receipts/r2/cancel"));
    const [, init] = fetch.mock.calls.find(([url]) => String(url).endsWith("/cancel"))!;
    expect(JSON.parse(String(init?.body))).toEqual({ reason: "Falsch geliefert" });
  });
});
