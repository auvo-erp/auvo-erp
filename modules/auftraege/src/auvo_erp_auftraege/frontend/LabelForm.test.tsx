import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { LabelQuote, Order, Shipment } from "./api";
import { ShippingCard } from "./ShippingCard";

const ORDER = {
  id: "o1",
  number: "AT1",
  documents: [{ id: "d1", kind: "delivery_note", number: "AT1-1", cancelled_at: null, created_at: "2026-12-29T10:00:00Z" }],
} as unknown as Order;
const METHOD = {
  id: "m1",
  name: "DHL Kleinpaket",
  carrier: "DHL",
  dimensions: "35 × 25 × 8 cm",
  max_weight: "1.000",
  price: null,
  liability: "20.00",
  tracking_url: "https://dhl.example/{nummer}",
  pickup: false,
  option_code: "dhl_de:warenpost",
  contract_id: 7,
  archived_at: null,
};
const TO = { name: "Brandt GmbH", contact: null, street: "Hafenstraße 3", extra: null, postal_code: "20457", city: "Hamburg", email: null, phone: null };
const QUOTE: LabelQuote = { purchase_id: "kauf-1", price: "4.17", price_gross: "4.96", surcharges: "0", needs: [] };

function show({ items = [], quote = QUOTE, sendcloud = true, refuse }: { items?: Partial<Shipment>[]; quote?: LabelQuote; sendcloud?: boolean; refuse?: string }) {
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("confirm", vi.fn(() => true));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://localhost").pathname;
      let [status, body]: [number, unknown] = [200, { address: [], recipient: TO, sendcloud, items }];
      if (path.endsWith("/shipping-methods")) body = [METHOD];
      if (init?.method && init.method !== "GET") {
        calls.push({ path, body: typeof init.body === "string" ? JSON.parse(init.body) : {} });
        if (path.endsWith("/quote")) body = quote;
        if (path.endsWith("/label") && refuse) [status, body] = [409, { detail: refuse }];
      }
      return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ShippingCard order={ORDER} party={undefined} contactId={null} canWrite />
    </QueryClientProvider>,
  );
  return calls;
}

async function choose(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Sendung anlegen" }));
  await screen.findByRole("option", { name: "DHL Kleinpaket" });
  await user.selectOptions(screen.getByLabelText("Versandart"), "m1");
}

afterEach(() => vi.unstubAllGlobals());

describe("Label über Sendcloud", () => {
  it("kauft erst nach Preisabfrage und Bestätigung", async () => {
    const user = userEvent.setup();
    const calls = show({});
    await choose(user);
    expect(screen.getByLabelText("Straße und Hausnummer")).toHaveValue("Hafenstraße 3");
    expect(screen.queryByLabelText("Sendungsnummer")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Label jetzt kaufen" })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Gewicht (kg)"), "0,8");
    await user.click(screen.getByRole("button", { name: "Preis abfragen" }));
    expect(await screen.findByRole("status")).toHaveTextContent(/4,17.*netto, 4,96.*mit 19 % Umsatzsteuer/);
    // geändertes Paket: der alte Preis gilt nicht mehr
    await user.type(screen.getByLabelText("Gewicht (kg)"), "5");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Preis abfragen" }));
    await user.click(await screen.findByRole("button", { name: "Label jetzt kaufen" }));
    await waitFor(() => expect(calls).toHaveLength(3));
    expect(calls[2]).toMatchObject({
      path: "/api/auftraege/orders/o1/shipments/label",
      body: { document_id: "d1", method_id: "m1", weight: "0.85", purchase_id: "kauf-1", price: "4.17", recipient: TO },
    });
  });

  it("verlangt fehlende Angaben, bevor gekauft werden kann", async () => {
    const user = userEvent.setup();
    show({ quote: { ...QUOTE, needs: ["to_email", "height"] } });
    await choose(user);
    await user.type(screen.getByLabelText("Gewicht (kg)"), "1");
    await user.click(screen.getByRole("button", { name: "Preis abfragen" }));
    expect(await screen.findByText(/verlangt noch Angaben/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Label jetzt kaufen" })).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("E-Mail"), "kim@example.com");
    await user.type(screen.getByLabelText("Höhe (cm)"), "7");
    await user.click(screen.getByRole("button", { name: "Preis abfragen" }));
    expect(await screen.findByRole("button", { name: "Label jetzt kaufen" })).toBeInTheDocument();
  });

  it("verwirft den Preis nach einer Ablehnung", async () => {
    const user = userEvent.setup();
    show({ refuse: "Der Preis ist jetzt 4,50 € netto." });
    await choose(user);
    await user.type(screen.getByLabelText("Gewicht (kg)"), "1");
    await user.click(screen.getByRole("button", { name: "Preis abfragen" }));
    await user.click(await screen.findByRole("button", { name: "Label jetzt kaufen" }));
    expect(await screen.findByText(/4,50/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Preis abfragen" })).toBeInTheDocument();
  });

  it("bleibt ohne Konto beim Eintragen von Hand", async () => {
    const user = userEvent.setup();
    show({ sendcloud: false });
    await choose(user);
    expect(screen.getByLabelText("Sendungsnummer")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Preis abfragen" })).not.toBeInTheDocument();
  });

  it("bietet nach einem Kauf ohne Antwort nur das Nachsehen an", async () => {
    const user = userEvent.setup();
    const shipment = { id: "s1", document_id: "d1", method_id: "m1", method_name: "DHL Kleinpaket", shipped_on: "2027-01-04", label_state: "pending" as const };
    const calls = show({ items: [shipment] });
    await user.click(await screen.findByRole("button", { name: "Bei Sendcloud nachsehen" }));
    expect(calls[0]!.path).toBe("/api/auftraege/shipments/s1/label/check");
    expect(screen.getByText(/nicht neu kaufen/)).toBeInTheDocument();
    for (const name of ["Entfernen", "Versandmail senden", "Label stornieren"])
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  });
});
