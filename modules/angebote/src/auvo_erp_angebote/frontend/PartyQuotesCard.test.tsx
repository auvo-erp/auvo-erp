import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { acceptanceRate, type PartyQuoteSummary, type QuoteListItem } from "./api";
import { partyCards, partyStats } from "./index";
import { PartyQuoteStats } from "./PartyQuoteStats";
import { PartyQuotesCard } from "./PartyQuotesCard";

const SUMMARY: PartyQuoteSummary = {
  open_count: 2,
  open_net: "150.00",
  expired_count: 1,
  since: "2025-12-07",
  accepted_count: 3,
  accepted_net: "900.00",
  declined_count: 1,
};

const ITEM: QuoteListItem = {
  id: "q1",
  number: "A202600007",
  status: "open",
  expired: false,
  version: 2,
  party_id: "p1",
  party_name: "Brandt Logistik GmbH",
  quote_date: "2026-12-01",
  valid_until: "2026-12-31",
  subject: "Fahrzeugbeschriftung",
  total_gross: "1190.00",
  sent_at: null,
};

function show(permissions: string[], summary = SUMMARY, element = <PartyQuotesCard partyId="p1" />) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const body =
        path === "/api/auth/me"
          ? { permissions, modules: ["angebote"], mfa: { state: "ok" } }
          : path === "/api/angebote/parties/p1/summary"
            ? summary
            : { items: [ITEM, { ...ITEM, id: "q2", number: null, status: "draft", version: 1 }], total: 2, limit: 10, offset: 0 };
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

describe("Karte Angebote in der Kundenakte", () => {
  it("ist für die Kundenakte angemeldet", () => {
    expect(partyCards.map((c) => [c.key, c.permission])).toEqual([["angebote", "angebote.read"]]);
    expect(partyStats.map((c) => [c.key, c.permission])).toEqual([["angebote", "angebote.read"]]);
  });

  it("berechnet die Annahmequote", () => {
    expect(acceptanceRate({ accepted_count: 3, declined_count: 1 })).toBe(75);
    expect(acceptanceRate({ accepted_count: 0, declined_count: 0 })).toBeNull();
  });

  it("Kennzahlen: offene mit abgelaufenen, Annahmequote", async () => {
    show(["angebote.read"], SUMMARY, <PartyQuoteStats partyId="p1" />);
    expect(await screen.findByText("75 %")).toBeInTheDocument();
    expect(screen.getByText(/3 von 4 angenommen/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Offene Angebote/ })).toHaveTextContent("2 Angebote, netto · 1 abgelaufen");
    expect(screen.getByRole("link", { name: /Offene Angebote/ })).toHaveAttribute("href", "/angebote?kunde=p1&status=open");
  });

  it("Kennzahlen ohne Entscheidung: keine Quote", async () => {
    show(["angebote.read"], { ...SUMMARY, accepted_count: 0, declined_count: 0 }, <PartyQuoteStats partyId="p1" />);
    expect(await screen.findByText("seit 07.12.2025 nichts entschieden")).toBeInTheDocument();
    expect(screen.getByText("–")).toBeInTheDocument();
  });

  it("zeigt die letzten Angebote, ohne Kennzahlen", async () => {
    show(["angebote.read", "angebote.write"]);
    expect(await screen.findByRole("link", { name: "A202600007" })).toHaveAttribute("href", "/angebote/q1");
    expect(screen.getByRole("link", { name: "Entwurf" })).toHaveAttribute("href", "/angebote/q2");
    expect(screen.getByText(/Version 2/)).toBeInTheDocument();
    expect(screen.queryByText("Annahmequote 12 Monate")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "In der Angebotsliste öffnen" })).toHaveAttribute("href", "/angebote?kunde=p1");
    expect(await screen.findByRole("link", { name: "Neues Angebot" })).toHaveAttribute("href", "/angebote/neu?kunde=p1");
  });

  it("ohne Schreibrecht kein Knopf", async () => {
    show(["angebote.read"]);
    expect(await screen.findByRole("link", { name: "A202600007" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Neues Angebot" })).not.toBeInTheDocument();
  });
});
