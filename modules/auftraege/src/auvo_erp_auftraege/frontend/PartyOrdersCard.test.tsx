import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { isLate, type OrderListItem, type PartyOrderSummary } from "./api";
import { partyCards, partyStats } from "./index";
import { PartyOrderStats } from "./PartyOrderStats";
import { PartyOrdersCard } from "./PartyOrdersCard";

const SUMMARY: PartyOrderSummary = {
  active_count: 2,
  active_net: "1500.00",
  late_count: 1,
  uninvoiced_count: 1,
  uninvoiced_net: "400.00",
};

const ITEM: OrderListItem = {
  id: "o1",
  number: "AU202600012",
  status: "in_progress",
  party_id: "p1",
  party_name: "Brandt Logistik GmbH",
  order_date: "2026-11-20",
  delivery_date: "2020-01-10",
  customer_reference: null,
  subject: "Fahrzeugbeschriftung Sprinter",
  total_gross: "1190.00",
  invoiced_at: null,
};

function show(permissions: string[], summary = SUMMARY, element = <PartyOrdersCard partyId="p1" />) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const body =
        path === "/api/auth/me"
          ? { permissions, modules: ["auftraege"], mfa: { state: "ok" } }
          : path === "/api/auftraege/parties/p1/summary"
            ? summary
            : {
                items: [ITEM, { ...ITEM, id: "o2", number: "AU202600011", status: "done", delivery_date: null }],
                total: 14,
                limit: 10,
                offset: 0,
              };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("Karte Aufträge in der Kundenakte", () => {
  it("ist für die Kundenakte angemeldet", () => {
    expect(partyCards.map((c) => [c.key, c.permission, c.order])).toEqual([["auftraege", "auftraege.read", 15]]);
    expect(partyStats.map((c) => [c.key, c.permission, c.order])).toEqual([["auftraege", "auftraege.read", 15]]);
  });

  it("erkennt überschrittene Liefertermine", () => {
    expect(isLate({ status: "confirmed", delivery_date: "2026-12-06" }, "2026-12-07")).toBe(true);
    expect(isLate({ status: "in_progress", delivery_date: "2026-12-07" }, "2026-12-07")).toBe(false);
    expect(isLate({ status: "done", delivery_date: "2026-12-01" }, "2026-12-07")).toBe(false);
    expect(isLate({ status: "confirmed", delivery_date: null }, "2026-12-07")).toBe(false);
  });

  it("Kennzahlen: in Arbeit mit Verspätung, nicht abgerechnet", async () => {
    show(["auftraege.read"], SUMMARY, <PartyOrderStats partyId="p1" />);
    expect(await screen.findByRole("link", { name: /Aufträge in Arbeit/ })).toHaveTextContent(
      "2 Aufträge, netto · 1 Liefertermin überschritten",
    );
    expect(screen.getByRole("link", { name: /Nicht abgerechnet/ })).toHaveAttribute(
      "href",
      "/auftraege?status=uninvoiced&kunde=p1",
    );
  });

  it("Kennzahlen ohne offene Punkte ohne Links", async () => {
    show(["auftraege.read"], { ...SUMMARY, active_count: 0, active_net: "0.00", late_count: 0, uninvoiced_count: 0, uninvoiced_net: "0.00" }, <PartyOrderStats partyId="p1" />);
    expect(await screen.findByText("alles abgerechnet")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("zeigt die letzten Aufträge, ohne Kennzahlen", async () => {
    show(["auftraege.read", "auftraege.write"]);
    expect(await screen.findByRole("link", { name: "AU202600012" })).toHaveAttribute("href", "/auftraege/o1");
    expect(screen.getByText(/\(überschritten\)/)).toBeInTheDocument();
    expect(screen.getByText("nicht abgerechnet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Alle 14 Aufträge des Kunden" })).toHaveAttribute("href", "/auftraege?kunde=p1");
    expect(await screen.findByRole("link", { name: "Neuer Auftrag" })).toHaveAttribute("href", "/auftraege/neu?kunde=p1");
  });

  it("ohne Schreibrecht kein Knopf", async () => {
    show(["auftraege.read"]);
    expect(await screen.findByRole("link", { name: "AU202600012" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Neuer Auftrag" })).not.toBeInTheDocument();
  });
});
