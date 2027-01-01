import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AccountPage } from "./AccountPage";
import type { Line, MarketDetail, Sale } from "./api";
import { MarketPage, paidWith } from "./MarketPage";
import { MarketsPage } from "./MarketsPage";

const line = (id: string, values: Partial<Line> = {}): Line => ({
  id,
  name: "Tasse",
  comment: null,
  quantity: "1.000",
  amount: "10.00",
  assignment: "open",
  item_id: null,
  item_number: null,
  item_name: null, invoice_id: null, invoice_number: null, stock_booked: false,
  same_open: 0,
  ...values,
});
const sale = (id: string, lines: Line[], values: Partial<Sale> = {}): Sale => ({
  id,
  number: 7,
  sold_at: "2026-10-03T10:00:00Z",
  day: "2026-10-03",
  amount: "10.00",
  cash: "10.00",
  card: "0.00",
  other: "0.00",
  refund: false,
  lines,
  ...values,
});
const TOTALS = { count: 2, refunds: 0, amount: "20.00", cash: "20.00", card: "0.00", other: "0.00" };
const market = (sales: Sale[], open = 0): MarketDetail => ({
  id: "m1",
  name: "Herbstmarkt",
  location: "Festplatz",
  date_from: "2026-10-02",
  date_to: "2026-10-04",
  booth_fee: null,
  note: null,
  fetched_at: null,
  totals: TOTALS,
  open_lines: open,
  days: sales.length ? [{ ...TOTALS, day: "2026-10-03" }] : [],
  sales,
});

function show(url: string, answers: Record<string, unknown>, permissions = ["*"]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const key = `${init?.method ?? "GET"} ${path.replace("/api/maerkte", "")}`;
    const body = path === "/api/auth/me" ? { permissions, modules: ["maerkte", "rechnungen"], mfa: { state: "ok" } } : (answers[key] ?? []);
    const failed = !!body && typeof body === "object" && "detail" in body;
    return new Response(JSON.stringify(body), { status: failed ? 409 : 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const router = createMemoryRouter(
    [
      { path: "/maerkte", element: <MarketsPage /> },
      { path: "/maerkte/verbindung", element: <AccountPage /> },
      { path: "/maerkte/:id", element: <MarketPage /> },
    ],
    { initialEntries: [url] },
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return () =>
    fetch.mock.calls
      .filter(([, i]) => i?.method && i.method !== "GET")
      .map(([u, i]) => [i?.method, String(u).replace("/api/maerkte", ""), i?.body ? JSON.parse(String(i.body)) : null]);
}

afterEach(() => vi.restoreAllMocks());

describe("Märkte", () => {
  it("legt einen Markt an und öffnet ihn", async () => {
    const sent = show("/maerkte", { "GET /account": { connected: false }, "POST /markets": market([]), "GET /markets/m1": market([]) });
    expect(await screen.findByRole("link", { name: "Jetzt verbinden" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Neuer Markt" }));
    await userEvent.type(screen.getByLabelText("Standgebühr (€, brutto)"), "viel");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(screen.getByText("Bitte einen Namen eingeben")).toBeInTheDocument();
    expect(screen.getByText(/z\. B\. 120,00/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Name"), "Herbstmarkt");
    await userEvent.type(screen.getByLabelText("Erster Tag"), "2026-10-02");
    await userEvent.clear(screen.getByLabelText("Standgebühr (€, brutto)"));
    await userEvent.type(screen.getByLabelText("Standgebühr (€, brutto)"), "120,5");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Noch keine Artikel ausgewählt.")).toBeInTheDocument();
    expect(sent()[0]).toEqual([
      "POST",
      "/markets",
      { name: "Herbstmarkt", location: null, date_from: "2026-10-02", date_to: "2026-10-02", booth_fee: "120.5", note: null },
    ]);
  });

  it("holt Verkäufe und zeigt Fehler", async () => {
    show("/maerkte/m1", { "GET /markets/m1": market([]), "POST /markets/m1/fetch": { added: 1 } });
    await userEvent.click(await screen.findByRole("button", { name: "Verkäufe holen" }));
    expect(await screen.findByText("1 neuer Verkauf übernommen.")).toBeInTheDocument();
    vi.unstubAllGlobals();
    document.body.innerHTML = "";
    show("/maerkte/m1", { "GET /markets/m1": market([]), "POST /markets/m1/fetch": { detail: "PayPal POS ist noch nicht verbunden" } });
    await userEvent.click(await screen.findByRole("button", { name: "Verkäufe holen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("noch nicht verbunden");
  });

  it("ordnet gleiche Zeilen gemeinsam zu, freie mit Beschreibung einzeln", async () => {
    const sales = [
      sale("s1", [line("a", { same_open: 1 })]),
      sale("s2", [line("b", { same_open: 1 })]),
      sale("s3", [line("c", { name: "Sonstiges", comment: "Aufkleber", same_open: 1 }), line("d", { name: "Sonstiges", comment: "Schild", same_open: 1 })]),
    ];
    const sent = show("/maerkte/m1?tab=verkaeufe", {
      "GET /markets/m1": market(sales, 4),
      "GET /items": [{ id: "i1", number: "T-1", name: "Tasse weiß", price_gross: "10.00" }],
      "PUT /lines/a/assignment": { changed: 2 },
      "PUT /lines/c/assignment": { changed: 1 },
    });
    expect(await screen.findAllByLabelText("Artikel für Tasse suchen")).toHaveLength(1);
    await userEvent.type(screen.getByLabelText("Artikel für Tasse suchen"), "Tas");
    await userEvent.click(await screen.findByRole("button", { name: /T-1 Tasse weiß/ }));
    await waitFor(() => expect(sent()).toEqual([["PUT", "/lines/a/assignment", { assignment: "item", item_id: "i1", same: true }]]));
    const [, second] = screen.getAllByRole("button", { name: "Ohne Artikel" });
    await userEvent.click(second);
    // jede Beschreibung steht für etwas anderes: nicht gemeinsam zuordnen
    await waitFor(() => expect(sent()[1]).toEqual(["PUT", "/lines/c/assignment", { assignment: "none", item_id: null, same: false }]));
  });

  it("zeigt ohne Schreibrecht nur an", async () => {
    show("/maerkte/m1?tab=verkaeufe", { "GET /markets/m1": market([sale("s1", [line("a")])], 1) }, ["maerkte.read"]);
    expect(await screen.findByText("Verkäufe", { selector: "h2, h3" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Verkäufe holen" })).toBeNull();
    expect(screen.queryByText("Artikel zuordnen")).toBeNull();
  });

  it("nennt die Zahlungsart", () => {
    expect(paidWith(sale("s", []))).toBe("bar");
    expect(paidWith(sale("s", [], { cash: "4.00", card: "6.00" }))).toBe("bar 4,00 €, Karte 6,00 €");
    expect(paidWith(sale("s", [], { cash: "0.00" }))).toBe("–");
  });
});

describe("Vorbereitung", () => {
  const row = {
    item_id: "i1",
    number: "T-1",
    name: "Tasse",
    unit: "Stück",
    quantity: "5.000",
    price: null,
    item_price: "10.00",
    packed: false,
    archived: false,
    stock: "3.000",
    sold: "0",
    app: "missing",
    parent_id: null,
    parent_name: null,
    variant_label: null,
    single: null,
  };
  const variant = (id: string, label: string, values = {}) => ({
    ...row,
    item_id: id,
    number: `S-${label}`,
    name: `Shirt (${label})`,
    parent_id: "p1",
    parent_name: "Shirt",
    variant_label: label,
    ...values,
  });
  const hits = ["S", "M", "L"].map((label) => ({ id: `v${label}`, number: `S-${label}`, label, price_gross: "20.00", stock: "4.000" }));

  it("trägt die Mengen aller Varianten auf einmal ein", async () => {
    const sent = show("/maerkte/m1", {
      "GET /markets/m1": market([]),
      "GET /markets/m1/assortment": [variant("vS", "S"), variant("vM", "M")],
      "GET /items": [{ id: "p1", number: "S", name: "Shirt", price_gross: "20.00", has_variants: true }],
      "GET /items/p1/variants": hits,
      "PUT /markets/m1/assortment": {},
    });
    expect(await screen.findAllByRole("link", { name: "Shirt" })).toHaveLength(1); // eine Überschrift
    await userEvent.type(screen.getByLabelText("Artikel zum Sortiment hinzufügen"), "Shi");
    await userEvent.click(await screen.findByRole("button", { name: /S Shirt/ }));
    expect(await screen.findByLabelText("Menge S")).toHaveValue("5");
    await userEvent.clear(screen.getByLabelText("Menge S"));
    await userEvent.type(screen.getByLabelText("Menge L"), "0");
    await userEvent.click(screen.getByRole("button", { name: "Mengen speichern" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Shirt, L: Bitte eine Menge über 0");
    await userEvent.type(screen.getByLabelText("Menge L"), "7");
    await userEvent.click(screen.getByRole("button", { name: "Mengen speichern" }));
    await waitFor(() => expect(screen.queryByLabelText("Menge L")).toBeNull());
    expect(sent()).toEqual([
      [
        "PUT",
        "/markets/m1/assortment",
        {
          items: [
            { item_id: "vS", quantity: null },
            { item_id: "vM", quantity: "5" },
            { item_id: "vL", quantity: "07" },
          ],
        },
      ],
    ]);
  });

  it("nennt doppelte Einzelprodukte und warum Varianten einzeln bleiben", async () => {
    const sent = show("/maerkte/m1", {
      "GET /markets/m1": market([]),
      "GET /markets/m1/assortment": [variant("vS", "S", { single: "Die App erlaubt höchstens 3 Merkmale" })],
      "GET /leftovers": [{ number: "S-S", name: "Shirt (S)" }],
      "DELETE /leftovers": {},
    });
    expect(await screen.findByText(/höchstens 3 Merkmale, deshalb/)).toBeInTheDocument();
    expect(await screen.findByText(/zusätzlich als einzelne Produkte/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "In der App gelöscht" }));
    await waitFor(() => expect(sent()).toEqual([["DELETE", "/leftovers", null]]));
  });

  it("ändert Menge und Preis und überträgt in die App", async () => {
    const sent = show("/maerkte/m1", {
      "GET /markets/m1": market([]),
      "GET /markets/m1/assortment": [row],
      "PUT /markets/m1/assortment/i1": {},
      "POST /markets/m1/push": { created: 3, updated: 0, unchanged: 0 },
    });
    const price = await screen.findByLabelText("Marktpreis Tasse");
    expect(screen.getByText("Bestand 3")).toHaveClass("text-warn-text");
    await userEvent.click(price);
    await userEvent.tab(); // nichts geändert: nichts gespeichert
    await userEvent.type(price, "abc");
    await userEvent.tab();
    expect(await screen.findByRole("alert")).toHaveTextContent("Tasse: Bitte Menge und Preis");
    await userEvent.clear(price);
    await userEvent.type(price, "8,5");
    await userEvent.tab();
    await userEvent.click(screen.getByRole("button", { name: "In die App übertragen (1)" }));
    expect(await screen.findByText("In die App übertragen: 3 neu, 0 geändert, 0 unverändert.")).toBeInTheDocument();
    expect(sent()).toEqual([
      ["PUT", "/markets/m1/assortment/i1", { quantity: "5", price: "8.5", packed: false }],
      ["POST", "/markets/m1/push", {}],
    ]);
  });

  it("druckt nur Zettel, solange das Sortiment leer ist", async () => {
    show("/maerkte/m1", { "GET /markets/m1": market([]) });
    expect(await screen.findByRole("button", { name: "Packliste drucken" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Bestellzettel drucken" })).toBeEnabled();
  });
});

describe("Abschluss", () => {
  const day = { day: "2026-10-02", cash_sales: "150.00", saved: null };
  const closing = (values = {}) => ({
    days: [day],
    stock: { active: true, pending: 2, booked: 0 },
    result: {
      small_business: true,
      revenue: "200.00",
      deposits: "50.00",
      goods: "60.00",
      fees: "1.39",
      booth_fee: "40.00",
      profit: "98.61",
      fees_missing: 0,
      without_item: 1,
      without_price: 0,
    },
    ...values,
  });

  it("rechnet die Kasse vor und speichert sie, bucht vom Lager ab", async () => {
    const sent = show("/maerkte/m1?tab=abschluss", {
      "GET /markets/m1": market([]),
      "GET /markets/m1/closing": closing(),
      "PUT /markets/m1/closings/2026-10-02": {},
      "POST /markets/m1/stock": {},
    });
    await userEvent.click(await screen.findByRole("button", { name: "Kasse zählen" }));
    await userEvent.type(screen.getByLabelText("Wechselgeld am Anfang (€)"), "100");
    await userEvent.type(screen.getByLabelText("Herausgenommen (€)"), "50,50");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("mindestens das gezählte Geld");
    await userEvent.type(screen.getByLabelText("Gezählt am Abend (€)"), "199");
    expect(screen.getByText(/In der Kasse müssten 199,50/)).toHaveTextContent("Differenz -0,50");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await userEvent.click(await screen.findByRole("button", { name: "Vom Lager abbuchen" }));
    expect(sent()).toEqual([
      ["PUT", "/markets/m1/closings/2026-10-02", { opening: "100", paid_in: "0", paid_out: "50.50", counted: "199", note: null }],
      ["POST", "/markets/m1/stock", {}],
    ]);
  });
});

describe("Anzahlung", () => {
  it("trägt den Betrag bei der gewählten Rechnung ein", async () => {
    const invoice = { id: "r1", number: "RE-1", kind: "advance", party_name: "Verein", order_number: "AU-1", open_amount: "10.00" };
    const sent = show("/maerkte/m1?tab=verkaeufe", {
      "GET /markets/m1": market([sale("s1", [line("a", { name: "Anzahlung", comment: "B7" })])], 1),
      "GET /invoices": [invoice],
      "PUT /lines/a/assignment": { changed: 1 },
    });
    await userEvent.click(await screen.findByRole("button", { name: /RE-1 Verein/ }));
    expect(sent()).toEqual([["PUT", "/lines/a/assignment", { assignment: "deposit", item_id: null, invoice_id: "r1", same: false }]]);
  });

  it("sagt, wenn die Zahlung in der Rechnung entfernt wurde", async () => {
    const paid = line("a", { assignment: "deposit", invoice_id: "r1" });
    show("/maerkte/m1?tab=verkaeufe", { "GET /markets/m1": market([sale("s1", [paid])]) });
    expect(await screen.findByRole("link", { name: /Zahlung in der Rechnung entfernt/ })).toHaveAttribute("href", "/rechnungen/r1");
  });
});

describe("Verbindung", () => {
  it("speichert den Schlüssel und nennt fehlende Rechte", async () => {
    const sent = show("/maerkte/verbindung", {
      "GET /account": { connected: false, client_id: null, missing: null },
      "PUT /account": { connected: true, client_id: "k1", missing: ["READ:FINANCE"] },
    });
    await userEvent.type(await screen.findByLabelText("Client-ID"), "k1");
    await userEvent.type(screen.getByLabelText("API-Schlüssel"), "geheim");
    await userEvent.click(screen.getByRole("button", { name: "Prüfen und speichern" }));
    expect(await screen.findByText(/dem Schlüssel fehlt: READ:FINANCE/)).toBeInTheDocument();
    expect(sent()).toEqual([["PUT", "/account", { client_id: "k1", key: "geheim" }]]);
    expect(screen.queryByDisplayValue("geheim")).toBeNull();
  });
});
