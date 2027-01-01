import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Costs, InvoiceView, MatchRow, OrderChoice } from "./api";
import { CostsCard } from "./CostsCard";
import { InvoiceTab } from "./InvoiceTab";

const ROW: MatchRow = {
  line_id: "l1",
  order_id: "o1",
  order_number: "BE202600001",
  name: "Vinylfolie",
  item_number: "10001",
  unit: "C62",
  sales_order_number: null,
  ordered: "10.000",
  received: "10.000",
  charged: "10.0000",
  here: "10.0000",
  price_net: "4.0000",
  invoice_price_net: "4.5000",
  hints: [{ level: "warn", text: "Preis 4,50 € statt 4,00 €, zusammen 5,00 € mehr" }],
};
const ORDER = { id: "o1", number: "BE202600001", status: "ordered" as const, order_date: "2026-12-20", supplier_reference: "SO-1", total_net: "40.00" };
const EMPTY: InvoiceView = { linkable: true, orders: [], rows: [], rest: [], chosen: [], warnings: 0 };
const VIEW: InvoiceView = {
  ...EMPTY,
  orders: [ORDER],
  rows: [ROW],
  rest: [
    { position: 2, name: "Versand", quantity: "1", net: "6.90", extra: true, chosen: false },
    { position: 3, name: "Musterbuch", quantity: "1", net: "15.00", extra: false, chosen: false },
  ],
  warnings: 2,
};
const CHOICES: OrderChoice[] = [
  { ...ORDER, reason: "Nummer SO-1 steht auf der Rechnung" },
  { ...ORDER, id: "o2", number: "BE202600002", reason: null },
];

function show(element: React.ReactElement, answers: Record<string, unknown>) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    let body = answers[`${init?.method ?? "GET"} ${url.pathname}`] ?? {};
    if (url.pathname === "/api/auth/me") body = { user: {}, permissions: ["*"], modules: ["bestellungen", "eingangsrechnungen"], mfa: { state: "ok" } };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>{element}</MemoryRouter>
    </QueryClientProvider>,
  );
  return (method: string, end: string) => {
    const call = fetch.mock.calls.find(([url, init]) => (init?.method ?? "GET") === method && String(url).endsWith(end));
    return call && JSON.parse(String(call[1]?.body ?? "null"));
  };
}

afterEach(() => vi.unstubAllGlobals());

const URL_ = "/api/bestellungen/invoices/r1";

describe("Rechnung zur Bestellung", () => {
  it("schlägt die Bestellung mit Grund vor", async () => {
    const sent = show(<InvoiceTab id="r1" />, { [`GET ${URL_}`]: EMPTY, [`GET ${URL_}/choices`]: CHOICES });
    expect(await screen.findByText("Nummer SO-1 steht auf der Rechnung")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "BE202600001 zuordnen" }));
    await vi.waitFor(() => expect(sent("POST", "/orders")).toEqual({ order_id: "o1" }));
  });

  it("zeigt Abweichungen und ordnet eine fremde Position zu", async () => {
    const sent = show(<InvoiceTab id="r1" />, { [`GET ${URL_}`]: VIEW });
    expect(await screen.findByText("Preis 4,50 € statt 4,00 €, zusammen 5,00 € mehr")).toBeTruthy();
    expect(screen.getByText(/2 Positionen weichen ab/)).toBeTruthy();
    await userEvent.selectOptions(screen.getByLabelText("Musterbuch zuordnen"), "Nebenkosten");
    await vi.waitFor(() => expect(sent("PUT", "/lines/3")).toEqual({ order_line_id: null }));
  });
});

describe("Material am Auftrag", () => {
  it("nennt Herkunft, fehlende Preise und den Rest", async () => {
    const costs: Costs = {
      gross: true,
      value: "200.00",
      material: "47.60",
      extras: "2.40",
      total: "50.00",
      rest: "150.00",
      estimated: true,
      rows: [
        { label: "Polo", source: "invoice", order_id: "o1", order_number: "BE202600001", quantity: "10", unit: "C62", amount: "47.60" },
        { label: "Garn", source: "stock", order_id: null, order_number: null, quantity: "1", unit: "C62", amount: null },
      ],
    };
    show(<CostsCard id="s1" />, { "GET /api/bestellungen/sales-orders/s1/costs": costs });
    expect(await screen.findByText("75 % vom Auftragswert")).toBeTruthy();
    expect(screen.getByText(/Kleinunternehmer/)).toBeTruthy();
    const list = screen.getByRole("list", { name: "Material" });
    expect(within(list).getByText("Preis fehlt")).toBeTruthy();
    expect(within(list).getByText("Anteil an Versand und Nebenkosten")).toBeTruthy();
  });
});
