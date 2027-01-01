import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ItemStock } from "./api";
import { ItemCard } from "./ItemCard";

const ID = "11111111-1111-1111-1111-111111111111";
const SINGLE: ItemStock = {
  item_id: ID,
  kind: "single",
  unit: "C62",
  tracked: true,
  stock: "3.000",
  reserved: "0",
  available: "3.000",
  min_stock: "5.000",
  bin: "A-01",
  note: null,
  variants: [],
  reservations: [],
  orders_installed: false,
  movements: [
    {
      id: "m1",
      item_id: ID,
      quantity: "3.000",
      kind: "receipt",
      movement_date: "2026-12-01",
      reason: null,
      source: "lager.receipt",
      source_id: "r1",
      source_label: "WE202600001",
      created_at: "2026-12-01T10:00:00Z",
    },
  ],
};

function show(data: ItemStock, permissions: string[] = ["*"]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions, modules: ["artikel", "lager"], mfa: { state: "ok" } };
    else if (path === `/api/lager/items/${ID}` && (init?.method ?? "GET") === "GET") body = data;
    else if (path.endsWith("/corrections"))
      body = { movement: SINGLE.movements[0], stock: "-1.000", warnings: ["10001 Shirt: Bestand jetzt -1 (negativ)"] };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <ItemCard id={ID} /> }]);
  const view = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { fetch, view };
}

afterEach(() => vi.unstubAllGlobals());

describe("Karte Lager auf der Artikelseite", () => {
  it("zeigt Bestand, Mindestbestand und Bewegungen; Umbuchung mit Grund und Warnung", async () => {
    const { fetch } = show(SINGLE);
    expect(await screen.findByText("3 Stück")).toBeTruthy();
    expect(screen.getByText("unter Mindestbestand")).toBeTruthy();
    expect(screen.getByText("A-01")).toBeTruthy();
    expect(screen.getByRole("link", { name: "WE202600001" }).getAttribute("href")).toBe("/lager/wareneingang/r1");

    await userEvent.click(await screen.findByRole("button", { name: "Umbuchen" }));
    await userEvent.type(screen.getByLabelText("Menge"), "4");
    expect(screen.getByText("Bestand danach: -1 Stück")).toBeTruthy();
    await userEvent.selectOptions(screen.getByLabelText("Grund"), "own_use");
    await userEvent.type(screen.getByLabelText("Notiz"), "Messe");
    await userEvent.click(screen.getByRole("button", { name: "Buchen" }));
    expect(await screen.findByText("10001 Shirt: Bestand jetzt -1 (negativ)")).toBeTruthy();
    const post = fetch.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toMatchObject({ item_id: ID, quantity: "-4", reason_kind: "own_use", reason: "Messe" });
  });

  it("nur lesen: keine Knöpfe", async () => {
    show(SINGLE, ["lager.read"]);
    expect(await screen.findByText("3 Stück")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Umbuchen" })).toBeNull();
  });

  it("Varianten: Tabelle mit Summe", async () => {
    show({
      ...SINGLE,
      kind: "variants",
      stock: "7.000",
      min_stock: null,
      bin: null,
      variants: [
        { item_id: "v1", number: "10001-M", name: "Polo (M)", variant_label: "M", tracked: true, stock: "2.000", reserved: "0", available: "2.000", min_stock: null, bin: null },
        { item_id: "v2", number: "10001-XL", name: "Polo (XL)", variant_label: "XL", tracked: true, stock: "5.000", reserved: "0", available: "5.000", min_stock: null, bin: "B-2" },
      ],
    });
    expect(await screen.findByText("Der Bestand wird je Variante geführt.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "XL" }).getAttribute("href")).toBe("/artikel/v2");
    expect(screen.getByText("7 Stück")).toBeTruthy();
  });

  it("mit Aufträgen: verfügbar, Reservierungen und Abgang aus dem Auftrag", async () => {
    show({
      ...SINGLE,
      stock: "10.000",
      reserved: "3.000",
      available: "7.000",
      orders_installed: true,
      reservations: [{ order_id: "o1", number: "AT202600001", delivery_date: "2026-12-20", item_id: ID, quantity: "3.000" }],
      movements: [
        {
          ...SINGLE.movements[0],
          id: "m2",
          kind: "issue",
          quantity: "-2.000",
          reason: "Lieferschein",
          source: "auftraege.order",
          source_id: "o2",
          source_label: "AT202600002",
        },
      ],
    });
    expect(await screen.findByText("7 Stück")).toBeTruthy();
    expect(screen.getByText("3 reserviert")).toBeTruthy();
    expect(screen.getByRole("link", { name: "AT202600001" }).getAttribute("href")).toBe("/auftraege/o1");
    expect(screen.getByText("· Liefertermin 20.12.2026")).toBeTruthy();
    expect(screen.getByRole("link", { name: "AT202600002" }).getAttribute("href")).toBe("/auftraege/o2");
  });

  it("Leistungen: Hinweis statt Bestand", async () => {
    show({ ...SINGLE, kind: "service" });
    expect(await screen.findByText("Leistungen werden nicht gelagert.")).toBeInTheDocument();
  });
});
