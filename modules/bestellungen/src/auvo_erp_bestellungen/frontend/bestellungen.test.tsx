import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { type Line, type Need, type Order, plainQty, shopList, type Variants } from "./api";
import { NeedsPage } from "./NeedsPage";
import { OrderPage } from "./OrderPage";

const LINE: Line = {
  id: "l1",
  position: 1,
  item_id: "i1",
  item_number: "10001",
  name: "Vinylfolie weiß",
  supplier_number: "V-100",
  quantity: "1200.000",
  unit: "C62",
  price_net: "2.5000",
  total_net: "3000.00",
  note: null,
  sales_order_id: null,
  sales_order_number: null,
  received: "0.000",
  open: "1200.000",
  via_stock: true,
  number_inherited: false,
};
const DRAFT: Order = {
  id: "o1",
  number: null,
  status: "draft",
  party_id: "p1",
  party_name: "Textil Nord",
  contact_id: null,
  order_date: "2026-12-27",
  channel: null,
  usual_channel: "webshop",
  supplier_reference: null,
  expected_date: null,
  overdue: false,
  show_prices: true,
  message: null,
  notes: null,
  total_net: "3000.00",
  revision: 1,
  has_pdf: false,
  ordered_at: null,
  sent_at: null,
  closed_at: null,
  cancelled_at: null,
  reason: null,
  created_at: "2026-12-27T08:00:00Z",
  lines: [LINE],
  receipts: [],
  stock_enabled: true,
};
const GRID: Variants = {
  id: "b1",
  name: "Polo",
  axes: ["Farbe", "Größe"],
  values: [
    ["Weiß", "Rot"],
    ["S", "XL"],
  ],
  items: [
    ["Weiß", "S"],
    ["Rot", "S"],
    ["Rot", "XL"],
  ].map((options, i) => ({
    id: `v${i}`,
    number: `1000-${i}`,
    name: `Polo (${options.join(" / ")})`,
    unit: "C62",
    options,
    supplier_number: null,
    number_inherited: false,
    price_net: "4.0000",
    available: "3.000",
  })),
};
const NEED: Need = {
  item_id: "i1",
  number: "10001",
  name: "Vinylfolie weiß",
  unit: "C62",
  stock: "2.000",
  reserved: "0",
  min_stock: "10.000",
  ordered: "0",
  draft: "0",
  missing: "8.000",
  reasons: [],
  suppliers: [{ party_id: "p1", party_name: "Textil Nord", supplier_number: "V-100", last_price_net: "2.5000" }],
};

function show(path: string, answers: Record<string, unknown>) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const key = `${init?.method ?? "GET"} ${url.pathname}`;
    let body: unknown = answers[key] ?? [];
    if (url.pathname === "/api/auth/me")
      body = { user: { display_name: "Test" }, permissions: ["*"], modules: ["artikel", "lager", "bestellungen", "eingangsrechnungen"], mfa: { state: "ok" } };
    if (url.pathname.endsWith("/orders/o1/invoices")) body = { invoices: [], rows: [] };
    if (url.pathname === "/api/audit") body = { items: [], total: 0, limit: 10, offset: 0 };
    if (url.pathname === "/api/parties/p1")
      body = { id: "p1", display_name: "Textil Nord", email: "b@textil.example.com", is_supplier: true, contacts: [] };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(
    [
      { path: "/bestellungen/bedarf", element: <NeedsPage /> },
      { path: "/bestellungen/:id", element: <OrderPage /> },
      { path: "/lager/wareneingang/:id", element: <p>Wareneingang offen</p> },
    ],
    { initialEntries: [path] },
  );
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  const sent = (method: string, end: string) => {
    const call = fetch.mock.calls.find(([url, init]) => (init?.method ?? "GET") === method && String(url).endsWith(end));
    return call && JSON.parse(String(call[1]?.body ?? "null"));
  };
  return { sent };
}

afterEach(() => vi.unstubAllGlobals());

describe("Liste für den Webshop", () => {
  it("hat keinen Tausenderpunkt und lässt Positionen ohne Nummer weg", () => {
    expect(plainQty("1200.000")).toBe("1200");
    expect(plainQty("1.500")).toBe("1,5");
    expect(shopList([LINE, { supplier_number: null, quantity: "2" }])).toBe("V-100\t1200");
  });
});

describe("Bestellung", () => {
  it("vermerkt eine Bestellung im Webshop mit Nummer", async () => {
    const { sent } = show("/bestellungen/o1", { "GET /api/bestellungen/orders/o1": DRAFT, "POST /api/bestellungen/orders/o1/place": DRAFT });
    await userEvent.click(await screen.findByRole("button", { name: /Im Webshop bestellen/ }));
    await userEvent.type(await screen.findByLabelText("Bestellnummer aus dem Webshop"), "SO-77");
    await userEvent.click(screen.getByRole("button", { name: "Als bestellt vermerken" }));
    await vi.waitFor(() =>
      expect(sent("POST", "/place")).toEqual({ channel: "webshop", supplier_reference: "SO-77", expected_date: null }),
    );
  });

  it("speichert Änderungen, bevor die Webshop-Liste aufgeht", async () => {
    const { sent } = show("/bestellungen/o1", { "GET /api/bestellungen/orders/o1": DRAFT, "PATCH /api/bestellungen/orders/o1": DRAFT });
    const amount = await screen.findByLabelText("Position 1: Menge");
    await userEvent.clear(amount);
    await userEvent.type(amount, "7");
    await userEvent.click(await screen.findByRole("button", { name: /Im Webshop bestellen/ }));
    await screen.findByRole("button", { name: "Als bestellt vermerken" });
    expect(sent("PATCH", "/orders/o1").lines[0]).toMatchObject({ item_id: "i1", quantity: "7", supplier_number: "V-100" });
  });

  it("übernimmt Mengen aus dem Raster", async () => {
    show("/bestellungen/o1", {
      "GET /api/bestellungen/orders/o1": DRAFT,
      "GET /api/bestellungen/items": [{ id: "b1", number: "1000", name: "Polo", unit: "C62", variants: 3, supplier_number: null, number_inherited: false, price_net: null }],
      "GET /api/bestellungen/items/b1/variants": GRID,
    });
    await userEvent.type(await screen.findByLabelText("Artikel hinzufügen"), "Polo");
    await userEvent.click(await screen.findByRole("button", { name: /Polo/ }));
    const grid = await screen.findByRole("region", { name: "Varianten von Polo" });
    expect(within(grid).queryByLabelText("Menge Weiß XL")).toBeNull(); // gibt es nicht
    await userEvent.type(within(grid).getByLabelText("Menge Rot S"), "2");
    await userEvent.type(within(grid).getByLabelText("Menge Rot XL"), "3");
    await userEvent.click(within(grid).getByRole("button", { name: "5 Stück übernehmen" }));
    expect(screen.getByText("Polo (Rot / XL)")).toBeTruthy();
    expect((screen.getByLabelText("Position 3: Menge") as HTMLInputElement).value).toBe("3");
  });

  it("legt den Wareneingang an, wenn die Ware da ist", async () => {
    show("/bestellungen/o1", {
      "GET /api/bestellungen/orders/o1": { ...DRAFT, status: "ordered", number: "BE202600001", channel: "webshop" },
      "POST /api/bestellungen/orders/o1/receipt": { receipt_id: "r1" },
    });
    await userEvent.click(await screen.findByRole("button", { name: /Ware ist da/ }));
    expect(await screen.findByText("Wareneingang offen")).toBeTruthy();
  });
});

describe("Bedarf", () => {
  it("übernimmt die Fehlmenge beim letzten Lieferanten", async () => {
    const { sent } = show("/bestellungen/bedarf", {
      "GET /api/bestellungen/needs": [NEED, { ...NEED, item_id: "i2", name: "Ohne Lieferant", suppliers: [] }],
      "POST /api/bestellungen/collect": [{ id: "o1", number: null, party_name: "Textil Nord", lines: 1 }],
    });
    // ohne Lieferant ist nichts vorausgewählt
    await userEvent.click(await screen.findByRole("button", { name: "In Bestellungen übernehmen (1)" }));
    expect(await screen.findByRole("link", { name: "Bestellung bei Textil Nord" })).toBeTruthy();
    expect(sent("POST", "/collect")).toEqual({ lines: [{ party_id: "p1", item_id: "i1", quantity: "8" }] });
  });
});
