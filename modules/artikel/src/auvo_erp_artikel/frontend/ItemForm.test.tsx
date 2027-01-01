import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Item } from "./api";
import { ItemForm } from "./ItemForm";

const ID = "11111111-1111-1111-1111-111111111111";
const ITEM: Item = {
  id: ID,
  number: "10023",
  kind: "product",
  name: "T-Shirt Basic",
  description: null,
  unit: "C62",
  tax_rate: "19.00",
  price_gross: "12.0000",
  purchase_price_net: "4.5000",
  purchase_price_date: "2026-11-10",
  purchase_account: null,
  is_raw_material: false,
  is_finished_product: false,
  can_order: true,
  can_produce: false,
  can_sell: true,
  can_process: true,
  category_id: null,
  ean: null,
  notes: null,
  manufacturer_id: null,
  msrp_gross: null,
  material: null,
  print_details: null,
  custom: {},
  dolibarr_id: null,
  archived_at: null,
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-01T10:00:00Z",
  parent_id: null,
  parent_number: null,
  variant_label: null,
  variant_value_ids: null,
  price_manual: false,
  tiers: [],
  options: [],
  images: [],
  variants: [],
};

const FOTL = "22222222-2222-2222-2222-222222222222";
const OLD = "33333333-3333-3333-3333-333333333333";
const MANUFACTURERS = [
  { id: FOTL, name: "Fruit of the Loom", archived_at: null },
  { id: OLD, name: "Alt GmbH", archived_at: "2026-12-01T10:00:00Z" },
];

function show(patch: (body: Record<string, unknown>) => [number, unknown], url = `/artikel/${ID}`, item: Item = ITEM) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const method = init?.method ?? "GET";
    let status = 200;
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions: ["*"], modules: ["artikel"], mfa: { state: "ok" } };
    else if (path === `/api/artikel/items/${ID}` && method === "GET") body = item;
    else if (path === "/api/artikel/manufacturers") body = MANUFACTURERS;
    else if (path === `/api/artikel/items/${ID}` && method === "PATCH") [status, body] = patch(JSON.parse(String(init?.body)));
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/artikel/:id", element: <ItemForm /> }], { initialEntries: [url] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { fetch, router };
}

afterEach(() => vi.unstubAllGlobals());

describe("Artikelseite", () => {
  it("Kopf mit Kennzahl, Tabs, Speichern im Kopf", async () => {
    const sent: Record<string, unknown>[] = [];
    show((body) => {
      sent.push(body);
      return [200, { ...ITEM, name: String(body.name) }];
    });
    expect(await screen.findByRole("heading", { name: "10023 T-Shirt Basic" })).toBeInTheDocument();
    expect(screen.getByText("VK brutto").nextSibling).toHaveTextContent("12,00");
    expect(screen.getByRole("tab", { name: "Varianten 0" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Verlauf" })).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Speichern" });
    expect(save).toBeDisabled();

    const user = userEvent.setup();
    const name = screen.getByLabelText("Bezeichnung");
    await user.clear(name);
    await user.type(name, "T-Shirt Premium");
    expect(screen.getByText("Ungespeichert")).toBeInTheDocument();
    await user.click(save);
    expect(sent.at(-1)).toMatchObject({ name: "T-Shirt Premium" });
    await vi.waitFor(() => expect(screen.queryByText("Ungespeichert")).not.toBeInTheDocument());
  });

  it("Fehler an einem Preis öffnet den Tab „Preise & Einkauf“", async () => {
    const { router } = show(() => [422, { detail: [{ loc: ["body", "price_gross"], msg: "Preis darf nicht negativ sein", type: "x" }] }]);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Interne Notizen"), "neu");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    // Meldung steht am Feld und je nach Zeitpunkt auch in der Fehlerbox; der Tab wechselt danach
    expect((await screen.findAllByText("Preis darf nicht negativ sein")).length).toBeGreaterThan(0);
    await vi.waitFor(() =>
      expect(screen.getByRole("tab", { name: "Preise & Einkauf" })).toHaveAttribute("aria-selected", "true"),
    );
    expect(router.state.location.search).toBe("?tab=prices");
  });
  it("Produktionseigenschaften werden gespeichert", async () => {
    const sent: Record<string, unknown>[] = [];
    show((body) => {
      sent.push(body);
      return [200, { ...ITEM, ...body }];
    });
    const user = userEvent.setup();
    await user.click(await screen.findByLabelText("Produzierbar"));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await vi.waitFor(() => expect(sent.at(-1)).toMatchObject({ can_produce: true }));
  });

  it("Hersteller, UVP, Material und Druckdetails werden gespeichert", async () => {
    const sent: Record<string, unknown>[] = [];
    show((body) => {
      sent.push(body);
      return [200, { ...ITEM, ...body }];
    });
    const user = userEvent.setup();
    const select = await screen.findByLabelText("Hersteller");
    // archivierte Hersteller nur, wenn schon gewählt
    expect(await screen.findByRole("option", { name: "Fruit of the Loom" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Alt GmbH/ })).not.toBeInTheDocument();
    await user.selectOptions(select, FOTL);
    await user.type(screen.getByLabelText("UVP brutto (€)"), "9,99");
    await user.type(screen.getByLabelText("Materialeigenschaften"), "100 % Baumwolle");
    await user.type(screen.getByLabelText("Druckdetails"), "DTF");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await vi.waitFor(() =>
      expect(sent.at(-1)).toMatchObject({
        manufacturer_id: FOTL,
        msrp_gross: "9.99",
        material: "100 % Baumwolle",
        print_details: "DTF",
      }),
    );
  });

  it("Variante zeigt Herstellerangaben des Grundartikels nur an", async () => {
    const variant: Item = {
      ...ITEM,
      parent_id: "44444444-4444-4444-4444-444444444444",
      parent_number: "10022",
      variant_label: "M",
      manufacturer_id: OLD,
      material: "Baumwolle",
    };
    show(() => [200, variant], `/artikel/${ID}`, variant);
    expect(await screen.findByText("Kommt vom Grundartikel.")).toBeInTheDocument();
    expect(screen.getByLabelText("Materialeigenschaften")).toBeDisabled();
    // archivierter, aber gewählter Hersteller bleibt sichtbar
    expect(await screen.findByRole("option", { name: "Alt GmbH (archiviert)" })).toBeInTheDocument();
  });

  it("Leistungen haben keine Herstellerangaben", async () => {
    show(() => [200, ITEM], `/artikel/${ID}`, { ...ITEM, kind: "service" });
    expect(await screen.findByLabelText("Bezeichnung")).toBeInTheDocument();
    expect(screen.queryByLabelText("Hersteller")).not.toBeInTheDocument();
  });
});
