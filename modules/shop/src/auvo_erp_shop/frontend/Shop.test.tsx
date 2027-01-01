import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Category, Connection, ShopOrder, ShopProduct } from "./api";
import { CategoriesPage } from "./CategoriesPage";
import { OrdersPage } from "./OrdersPage";
import { ProductsPage } from "./ProductsPage";
import { ShopPage } from "./ShopPage";

const CATS: Category[] = [
  { id: "k1", parent_id: null, name: "Küche", position: 0, active: true, managed: true, in_shop: true, last_error: null, product_count: 1 },
  { id: "k2", parent_id: "k1", name: "Tassen", position: 0, active: true, managed: true, in_shop: false, last_error: null, product_count: 0 },
  { id: "k3", parent_id: null, name: "Neu", position: 1, active: false, managed: false, in_shop: true, last_error: null, product_count: 0 },
];

const CONN: Connection = {
  id: "c1",
  name: "Testshop",
  system: "shopware",
  base_url: "https://shop.example.com",
  client_id: "SWIAKEY",
  has_secret: true,
  enabled: true,
  sales_channel_id: "sc1",
  orders_since: "2026-12-01",
  last_sync_at: "2026-12-16T08:00:00Z",
  last_error: null,
  last_result: { orders_imported: 2, orders_review: 1, stock_pushed: 0 },
  products_linked: 12,
  products_pending: 2,
  products_unmatched: 3,
  products_failed: 0,
  orders_review: 1,
  catalog: true,
};

const ORDERS: ShopOrder[] = [
  {
    id: "s1",
    connection_id: "c1",
    connection_name: "Testshop",
    number: "10042",
    ordered_at: "2026-12-15T10:00:00Z",
    customer_name: "Muster GmbH",
    total_gross: "26.70",
    shop_state: "open",
    payment_state: "paid",
    state: "imported",
    message: null,
    order_id: "a1",
    order_number: "AT202600007",
    order_status: "confirmed",
    status_pushed_at: null,
  },
  {
    id: "s2",
    connection_id: "c1",
    connection_name: "Testshop",
    number: "10043",
    ordered_at: "2026-12-15T11:00:00Z",
    customer_name: "Ben Gast",
    total_gross: "9.90",
    shop_state: "open",
    payment_state: "open",
    state: "review",
    message: "Artikel nicht zugeordnet: Kissen (KISSEN)",
    order_id: null,
    order_number: null,
    order_status: null,
    status_pushed_at: null,
  },
];

const PRODUCTS: ShopProduct[] = [
  {
    id: "p3",
    state: "linked",
    item_id: "i2",
    item_parent_id: null,
    item_number: "TASSE",
    item_name: "Tasse",
    external_id: "sw-3",
    sku: "TASSE",
    name: "Tasse",
    is_variant: false,
    pushed_stock: "2.0000",
    last_error: null,
    category_ids: ["k1"],
  },
  {
    id: "p1",
    state: "linked",
    item_id: "v1",
    item_parent_id: "i1",
    item_number: "POLO-XL",
    item_name: "Polo (XL)",
    external_id: "sw-v1",
    sku: "POLO-XL",
    name: "Polo (XL)",
    is_variant: true,
    pushed_stock: "4.0000",
    last_error: null,
    category_ids: [],
  },
  {
    id: "p2",
    state: "unmatched",
    item_id: null,
    item_parent_id: null,
    item_number: null,
    item_name: null,
    external_id: "sw-9",
    sku: "SHIRT",
    name: "Shirt",
    is_variant: false,
    pushed_stock: null,
    last_error: null,
    category_ids: [],
  },
];

function show(element: ReactElement, path: string, permissions: string[] = ["*"]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "DELETE") return new Response(null, { status: 204 });
    const url = new URL(String(input), "http://localhost");
    let body: unknown = [];
    if (url.pathname === "/api/auth/me") body = { permissions, modules: ["shop"], mfa: { state: "ok" } };
    else if (url.pathname === "/api/shop/connections") body = [CONN];
    else if (url.pathname === "/api/shop/orders") body = { total: 2, items: ORDERS };
    else if (url.pathname === "/api/shop/connections/c1/products") body = { total: 3, items: PRODUCTS };
    else if (url.pathname === "/api/shop/connections/c1/categories") body = CATS;
    else if (url.pathname.endsWith("/retry")) body = { state: "imported", message: null };
    else if (init?.method === "POST") body = {};
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: path.split("?")[0], element }], { initialEntries: [path] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

const called = (fetch: ReturnType<typeof vi.fn>, end: string, method = "POST") =>
  fetch.mock.calls.some(([u, init]) => String(u).endsWith(end) && (init as RequestInit | undefined)?.method === method);

afterEach(() => vi.unstubAllGlobals());

describe("Shop", () => {
  it("Verbindung mit Stand, Links zur Klärung und Abgleich per Knopf", async () => {
    const fetch = show(<ShopPage />, "/shop");
    expect(await screen.findByText("Testshop")).toBeTruthy();
    expect(screen.getByRole("link", { name: "1 zu klären" }).getAttribute("href")).toBe("/shop/bestellungen?status=review");
    expect(screen.getByRole("link", { name: "3 ohne Artikel im ERP" })).toBeTruthy();
    expect(screen.getByText(/2 Aufträge angelegt · 1 Bestellungen zu klären/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /Jetzt abgleichen/ }));
    await vi.waitFor(() => expect(called(fetch, "/api/shop/connections/c1/sync")).toBe(true));
  });

  it("Bestellungen: Link zum Auftrag, Klärung mit erneutem Versuch", async () => {
    const fetch = show(<OrdersPage />, "/shop/bestellungen");
    expect((await screen.findByRole("link", { name: /AT202600007/ })).getAttribute("href")).toBe("/auftraege/a1");
    expect(screen.getByText("Artikel nicht zugeordnet: Kissen (KISSEN)")).toBeTruthy();
    expect(screen.getByText("bezahlt")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Erneut versuchen" }));
    await vi.waitFor(() => expect(called(fetch, "/api/shop/orders/s2/retry")).toBe(true));
  });

  it("nur lesen: keine Knöpfe zum Klären", async () => {
    show(<OrdersPage />, "/shop/bestellungen", ["shop.read"]);
    expect(await screen.findByText("Ben Gast")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Erneut versuchen" })).toBeNull();
  });

  it("Kategorien als Baum, nur im Shop übernehmen, Unterkategorie anlegen", async () => {
    const fetch = show(<CategoriesPage />, "/shop/kategorien");
    expect(await screen.findByText("Tassen")).toBeTruthy();
    expect(screen.getByText("nur im Shop")).toBeTruthy();
    expect(screen.getByText("wird angelegt")).toBeTruthy();
    expect(screen.getByRole("link", { name: "1" }).getAttribute("href")).toBe("/shop/artikel?verbindung=c1&kategorie=k1");
    await userEvent.click(screen.getByRole("button", { name: "Übernehmen" }));
    await vi.waitFor(() => expect(called(fetch, "/api/shop/categories/k3/adopt")).toBe(true));
    vi.stubGlobal("prompt", vi.fn(() => "Becher"));
    await userEvent.click(screen.getByRole("button", { name: "Unterkategorie in Küche anlegen" }));
    await vi.waitFor(() => expect(called(fetch, "/api/shop/connections/c1/categories")).toBe(true));
    const [, init] = fetch.mock.calls.find(([u, i]) => String(u).endsWith("/categories") && i?.method === "POST")!;
    expect(JSON.parse(String(init!.body))).toEqual({ name: "Becher", parent_id: "k1" });
  });

  it("Artikel: Kategorien markierter Artikel ändern", async () => {
    const fetch = show(<ProductsPage />, "/shop/artikel");
    expect(await screen.findByRole("button", { name: "Kategorie Küche entfernen" })).toBeTruthy(); // Tasse
    expect(screen.queryByRole("checkbox", { name: "POLO-XL auswählen" })).toBeNull(); // Variante
    expect(screen.getByText("wie Grundartikel")).toBeTruthy();
    await userEvent.click(screen.getByRole("checkbox", { name: "TASSE auswählen" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kategorie für die markierten Artikel" }), "k2");
    await userEvent.click(screen.getByRole("button", { name: "Kategorie zuordnen" }));
    await vi.waitFor(() => expect(called(fetch, "/api/shop/connections/c1/product-categories")).toBe(true));
    const [, init] = fetch.mock.calls.find(([u]) => String(u).endsWith("/product-categories"))!;
    expect(JSON.parse(String(init!.body))).toEqual({ product_ids: ["p3"], add: ["k2"] });
  });

  it("Artikel: Variante verlinkt den Grundartikel, Shop-Produkt übernehmen", async () => {
    const fetch = show(<ProductsPage />, "/shop/artikel");
    expect((await screen.findByRole("link", { name: /Polo \(XL\)/ })).getAttribute("href")).toBe("/artikel/i1");
    vi.stubGlobal("confirm", vi.fn(() => true));
    vi.stubGlobal("alert", vi.fn());
    await userEvent.click(screen.getByRole("button", { name: "Übernehmen" }));
    await vi.waitFor(() => expect(called(fetch, "/api/shop/products/p2/import")).toBe(true));
  });
});
