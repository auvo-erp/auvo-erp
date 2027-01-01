import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { methodHint, type Order, type PartyDetail, type Shipment, type ShippingMethod } from "./api";
import { mailText } from "./ShipmentMail";
import { ShippingCard } from "./ShippingCard";

const note = (id: string, cancelled_at: string | null = null) => ({ id, kind: "delivery_note", number: `AT1-${id}`, cancelled_at, created_at: "2026-12-29T10:00:00Z" });
const ORDER = { id: "o1", number: "AT1", documents: [note("1", "2026-12-29"), note("2")] } as unknown as Order;
const PARTY = { id: "p1", email: "info@example.com", contacts: [{ id: "c1", email: "kim@example.com" }] } as unknown as PartyDetail;
const METHOD: ShippingMethod = {
  id: "m1",
  name: "Päckchen M",
  carrier: "DHL",
  dimensions: "60 × 30 × 15 cm",
  max_weight: "1.000",
  price: "5.19",
  liability: "20.00",
  tracking_url: "https://dhl.example/{nummer}",
  pickup: false,
  option_code: null,
  contract_id: null,
  archived_at: null,
};
const PICKUP: ShippingMethod = { ...METHOD, id: "m2", name: "Abholung", carrier: null, price: null, pickup: true };
const SHIPMENT: Shipment = {
  id: "s1",
  document_id: "2",
  document_number: "AT1-2",
  document_cancelled: false,
  method_id: "m1",
  method_name: "Päckchen M",
  carrier: "DHL",
  pickup: false,
  shipped_on: "2027-01-04",
  tracking_number: "0034",
  tracking_url: "https://dhl.example/0034",
  weight: "0.800",
  cost: "5.19",
  note: null,
  has_label: false,
  label_state: null,
  sent_at: null,
};

type Call = { path: string; method: string; body: unknown };
function show(items: Shipment[], canWrite = true, reject?: string) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const method = init?.method ?? "GET";
      let body: unknown = { address: ["Brandt GmbH", "Hafenstraße 3"], recipient: null, sendcloud: false, items };
      let status = 200;
      if (path.endsWith("/shipping-methods")) body = [METHOD, PICKUP];
      else if (path === "/api/auth/me") body = { user: { display_name: "Kim" }, permissions: [], modules: [] };
      if (method !== "GET") {
        calls.push({ path, method, body: typeof init?.body === "string" ? JSON.parse(init.body) : init?.body });
        if (path.endsWith("/shipments")) body = { address: [], items: [...items, { ...SHIPMENT, id: "neu" }] };
        if (reject && path.endsWith("/label")) [status, body] = [422, { detail: reject }];
      }
      return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ShippingCard order={ORDER} party={PARTY} contactId="c1" canWrite={canWrite} />
    </QueryClientProvider>,
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("Versand am Auftrag", () => {
  it("legt eine Sendung an: Porto vorbelegt, Hinweis bei zu viel Gewicht, Label dazu", async () => {
    const user = userEvent.setup();
    const calls = show([], true, "Bitte das Label als PDF hochladen");
    await user.click(await screen.findByRole("button", { name: "Sendung anlegen" }));
    expect(screen.queryByLabelText("Lieferschein")).not.toBeInTheDocument(); // nur einer gültig
    await screen.findByRole("option", { name: "Päckchen M" });
    await user.selectOptions(screen.getByLabelText("Versandart"), "m1");
    expect(screen.getByText(methodHint(METHOD))).toBeInTheDocument();
    expect(screen.getByLabelText(/Porto/)).toHaveValue("5,19");
    await user.type(screen.getByLabelText(/Gewicht/), "1,2");
    expect(screen.getByText(/Mehr als 1 kg/)).toBeInTheDocument();
    await user.clear(screen.getByLabelText(/Gewicht/));
    await user.type(screen.getByLabelText(/Gewicht/), "0,8");
    await user.type(screen.getByLabelText("Sendungsnummer"), "0034 04");
    await user.upload(screen.getByLabelText("Label (PDF)"), new File(["%PDF-"], "label.pdf", { type: "application/pdf" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText(/nur das Label fehlt/)).toBeInTheDocument();
    expect(calls[0]!.path).toBe("/api/auftraege/orders/o1/shipments");
    expect(calls[0]!.body).toMatchObject({ document_id: "2", method_id: "m1", tracking_number: "0034 04", weight: "0.8", cost: "5.19" });
    expect(calls[1]).toMatchObject({ path: "/api/auftraege/shipments/neu/label", method: "PUT" });
    // zweiter Versuch legt keine zweite Sendung an
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(calls).toHaveLength(3));
    expect(calls[2]!.path).toBe("/api/auftraege/shipments/neu/label");
  });

  it("fragt bei Abholung weder Sendungsnummer noch Porto ab", async () => {
    const user = userEvent.setup();
    show([]);
    await user.click(await screen.findByRole("button", { name: "Sendung anlegen" }));
    await screen.findByRole("option", { name: "Abholung" });
    await user.selectOptions(screen.getByLabelText("Versandart"), "m2");
    expect(screen.getByLabelText("Abholdatum")).toBeInTheDocument();
    expect(screen.queryByLabelText("Sendungsnummer")).not.toBeInTheDocument();
  });

  it("schickt die Versandmail an den Ansprechpartner, mit allen Paketen des Lieferscheins", async () => {
    const user = userEvent.setup();
    const calls = show([SHIPMENT, { ...SHIPMENT, id: "s2", tracking_number: "0035", tracking_url: null }]);
    await user.click((await screen.findAllByRole("button", { name: "Versandmail senden" }))[0]!);
    expect(screen.getByLabelText("An")).toHaveValue("kim@example.com");
    await user.click(screen.getByRole("button", { name: "Senden" }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]!.body).toMatchObject({ to: ["kim@example.com"], shipment_ids: ["s1", "s2"], attach_delivery_note: false });
    expect(String((calls[0]!.body as { body: string }).body)).toContain("Verfolgen: https://dhl.example/0034");
  });

  it("zeigt ohne Schreibrecht nur an", async () => {
    show([{ ...SHIPMENT, has_label: true }], false);
    expect(await screen.findByRole("link", { name: "Verfolgen" })).toHaveAttribute("href", "https://dhl.example/0034");
    expect(screen.getByRole("button", { name: "Label" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /anlegen|Ändern|Entfernen|senden/ })).not.toBeInTheDocument();
  });

  it("schreibt bei Abholung einen anderen Text", () => {
    expect(mailText(ORDER, [{ ...SHIPMENT, pickup: true }], "Kim").subject).toBe("Auftrag AT1: liegt zur Abholung bereit");
    expect(mailText(ORDER, [SHIPMENT], "Kim").body).toContain("DHL Päckchen M, verschickt am 04.01.2027");
  });
});
