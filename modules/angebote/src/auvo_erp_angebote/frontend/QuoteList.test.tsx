import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { QuoteList as List } from "./api";
import { QuoteList } from "./QuoteList";

const LIST: List = {
  items: [
    {
      id: "q1",
      number: "A202600007",
      status: "open",
      expired: true,
      version: 1,
      party_id: "p1",
      party_name: "Muster GmbH",
      quote_date: "2026-11-01",
      valid_until: "2026-12-01",
      subject: "Fahrzeugfolierung",
      total_gross: "119.00",
      sent_at: null,
    },
  ],
  total: 1,
  limit: 50,
  offset: 0,
};

function show(url = "/angebote") {
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const body =
      path === "/api/auth/me"
        ? { permissions: ["angebote.*"], modules: ["angebote"], mfa: { state: "ok" } }
        : path === "/api/angebote/quotes"
          ? LIST
          : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/angebote", element: <QuoteList /> }], { initialEntries: [url] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Angebotsliste", () => {
  it("zeigt Angebote mit Status und filtert über die Chips", async () => {
    const fetch = show();
    expect(await screen.findByRole("link", { name: "Muster GmbH" })).toHaveAttribute("href", "/angebote/q1");
    expect(screen.getAllByText("Abgelaufen").length).toBeGreaterThan(1); // Chip und Status
    await userEvent.setup().click(screen.getByRole("button", { name: "Entwürfe" }));
    await waitFor(() => expect(String(fetch.mock.calls.at(-1)?.[0])).toContain("status=draft"));
  });

  it("übernimmt Suche und Kunde aus der Adresse", async () => {
    const fetch = show("/angebote?q=Folie&kunde=p1");
    expect(await screen.findByRole("button", { name: "Filter Kunde entfernen" })).toBeInTheDocument();
    const url = String(fetch.mock.calls.find((c) => String(c[0]).startsWith("/api/angebote/quotes"))?.[0]);
    expect(url).toContain("q=Folie");
    expect(url).toContain("party_id=p1");
  });
});
