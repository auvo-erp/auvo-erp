import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DashboardQuotes } from "./api";
import { OpenQuotesWidget } from "./DashboardWidgets";

function show(element: ReactNode, answer: unknown) {
  const fetch = vi.fn(
    async () => new Response(JSON.stringify(answer), { status: 200, headers: { "Content-Type": "application/json" } }),
  );
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

const DATA: DashboardQuotes = {
  open_count: 2,
  open_net: "300.00",
  expired_count: 1,
  since: "2025-12-10",
  accepted_count: 1,
  accepted_net: "400.00",
  declined_count: 1,
  items: [
    { id: "a", number: "A2026-0001", party_id: "p", party_name: "Muster GmbH", subject: "Folierung", total_net: "300.00", valid_until: "2026-11-10", days_left: -30 },
    { id: "b", number: "A2026-0002", party_id: "p", party_name: "Andere GmbH", subject: null, total_net: "100.00", valid_until: "2026-12-13", days_left: 3 },
  ],
};

describe("Widget Offene Angebote", () => {
  it("zeigt Summen, Annahmequote und Liste", async () => {
    const fetch = show(<OpenQuotesWidget config={{ limit: 3, include_expired: false }} w={6} h={4} />, DATA);
    expect(await screen.findByText("2 Angebote, netto")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Abgelaufen/ })).toHaveAttribute("href", "/angebote?status=expired");
    expect(screen.getByText("50 %")).toBeInTheDocument();
    expect(screen.getByText(/abgelaufen seit 30 Tagen/)).toBeInTheDocument();
    expect(screen.getByText(/gültig bis 13\.12\.2026/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /A2026-0001/ })).toHaveAttribute("href", "/angebote/a");
    expect(String(fetch.mock.calls[0])).toContain("limit=3&include_expired=false");
  });

  it("schmal ohne Annahmequote, ohne Angebote ein Hinweis", async () => {
    show(<OpenQuotesWidget config={{}} w={4} h={4} />, { ...DATA, open_count: 0, expired_count: 0, items: [] });
    expect(await screen.findByText(/Keine offenen Angebote\. Annahmequote 12 Monate: 50 %\./)).toBeInTheDocument();
  });
});
