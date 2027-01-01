import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Order } from "./api";
import { OrderForm, tabOfField } from "./OrderForm";

const CONFIRMED: Order = {
  id: "o1",
  number: "AB202600003",
  status: "confirmed",
  party_id: "p1",
  party_name: "Muster GmbH",
  contact_id: null,
  delivery_address: null,
  order_date: "2026-12-01",
  delivery_date: "2026-12-20",
  customer_reference: "B-4711",
  subject: "Fahrzeugfolierung",
  intro: null,
  closing: null,
  discount_percent: "0",
  lines_gross: "119.00",
  discount_amount: "0.00",
  total_gross: "119.00",
  total_net: "100.00",
  total_vat: "19.00",
  vat_groups: [],
  small_business: false,
  tax_case: null,
  tax_reason: null,
  notes: null,
  folder: null,
  custom: {},
  quote_id: "q1",
  quote_number: "A202600007",
  invoiced_at: null,
  confirmed_at: "2026-12-01T10:00:00Z",
  done_at: null,
  cancelled_at: null,
  sent_at: null,
  created_at: "2026-12-01T09:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  lines: [],
  documents: [],
  changed_since_confirmation: false,
  delivery_state: "none",
  rest: null,
};
const DONE: Order = { ...CONFIRMED, status: "done", done_at: "2026-12-10T10:00:00Z" };

type Reply = [number, unknown];

function show(order: Order, post?: (path: string, body: unknown) => Reply) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let reply: Reply = [200, []];
    if (path === "/api/auth/me")
      reply = [200, { permissions: ["auftraege.*", "audit.view"], modules: ["auftraege"], mfa: { state: "ok" } }];
    else if (init?.method === "POST" && post) reply = post(path, init.body ? JSON.parse(String(init.body)) : null);
    else if (path === `/api/auftraege/orders/${order.id}` && init?.method === "PATCH")
      reply = [200, { ...order, ...JSON.parse(String(init.body)) }];
    else if (path === `/api/auftraege/orders/${order.id}`) reply = [200, order];
    else if (path === "/api/parties/p1")
      reply = [200, { id: "p1", display_name: order.party_name, email: null, contacts: [], addresses: [] }];
    else if (path === "/api/auftraege/settings") reply = [200, { small_business: false }];
    const [status, body] = reply;
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/auftraege/:id", element: <OrderForm /> }], {
    initialEntries: [`/auftraege/${order.id}`],
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Hilfen der Auftragsseite", () => {
  it("ordnet Fehlerfelder den Tabs zu", () => {
    expect(tabOfField("lines.2.price")).toBe("lines");
    expect(tabOfField("discount_percent")).toBe("lines");
    expect(tabOfField("delivery_date")).toBe("details");
  });
});

describe("Auftragsseite", () => {
  it("zeigt Kopf mit Status, Bestellnummer, Herkunft und Tabs", async () => {
    show(CONFIRMED);
    expect(await screen.findByRole("heading", { name: /Auftrag von Muster GmbH/ })).toBeInTheDocument();
    expect(screen.getByText("Bestätigt")).toBeInTheDocument();
    expect(screen.getByText("Bestellung B-4711")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "A202600007" })).toHaveAttribute("href", "/angebote/q1");
    expect(screen.getByText("20.12.2026")).toBeInTheDocument();
    for (const tab of ["Angaben", "Positionen", "Belege", "Dateien", "Verlauf"])
      expect(screen.getByRole("tab", { name: new RegExp(tab) })).toBeInTheDocument();
  });

  it("storniert erst nach Rückfrage", async () => {
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    const post = vi.fn((): Reply => [200, { ...CONFIRMED, status: "cancelled" }]);
    show(CONFIRMED, post);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Stornieren/ }));
    expect(confirm).toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    await user.click(screen.getByRole("button", { name: /Stornieren/ }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/auftraege/orders/o1/status", { status: "cancelled" }));
  });

  it("speichert bei erledigten Aufträgen nur die Notizen über den Kopf", async () => {
    const fetch = show(DONE);
    const user = userEvent.setup();
    const save = await screen.findByRole("button", { name: "Speichern" });
    expect(save).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Stornieren/ })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText(/Interne Notizen/), "Abholung");
    await user.click(save);
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(
        "/api/auftraege/orders/o1",
        expect.objectContaining({ method: "PATCH", body: JSON.stringify({ notes: "Abholung" }) }),
      ),
    );
  });

  it("behält die Positionen beim Speichern und fragt bei „Erledigt“ nach dem Rest", async () => {
    const line = { id: "l1", position: 1, kind: "free", item_id: null, item_number: null, name: "Folierung", description: null, quantity: "5.000", unit: "C62", unit_price_gross: "10.0000", price_manual: true, discount_percent: "0.00", tax_rate: "19.00", total_gross: "50.00", delivered: "2.000" } as const;
    const partial: Order = { ...CONFIRMED, lines: [line], delivery_state: "partial" };
    const post = vi.fn((_path: string, _body: unknown): Reply => [200, { ...partial, status: "done", rest: "delivered" }]);
    const fetch = show(partial, post);
    const user = userEvent.setup();
    expect(await screen.findByText("Teilweise geliefert")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/Betreff/), "!");
    await user.click(screen.getByRole("button", { name: "Erledigt" }));
    await user.click(await screen.findByRole("button", { name: "Ist auch geliefert" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/api/auftraege/orders/o1/status", { status: "done", rest: "delivered" }));
    const patch = fetch.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(JSON.parse(String(patch?.[1]?.body)).lines[0].id).toBe("l1");
  });
});
