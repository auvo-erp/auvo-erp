import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DashboardDue, DueInvoice } from "./api";
import { DueInvoicesWidget } from "./DashboardWidgets";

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

const ITEM: DueInvoice = {
  id: "a",
  number: "ER2026-0001",
  supplier: "Textil Nord GmbH",
  supplier_number: "RE-1",
  open_amount: "29.15",
  due_date: "2026-12-08",
  skonto_until: null,
  skonto_amount: null,
  deadline: "2026-12-08",
  days_left: -3,
};

const BASE: DashboardDue = {
  open_count: 3,
  open_total: "87.45",
  overdue_count: 1,
  overdue_total: "29.15",
  skonto_count: 1,
  skonto_total: "0.58",
  credit_count: 0,
  credit_total: "0",
  items: [
    ITEM,
    { ...ITEM, id: "b", supplier_number: "RE-2", due_date: "2026-12-31", skonto_until: "2026-12-14", skonto_amount: "0.58", deadline: "2026-12-14", days_left: 3 },
    { ...ITEM, id: "c", supplier_number: "RE-3", due_date: "2026-12-16", deadline: "2026-12-16", days_left: 5 },
  ],
};

describe("Widget Fällige Eingangsrechnungen", () => {
  it("Fristen, Kacheln mit Links, Einstellungen in der Anfrage", async () => {
    const fetch = show(<DueInvoicesWidget config={{ limit: 3, days: 30 }} w={6} h={4} />, BASE);
    expect(await screen.findByText("· 3 Tage überfällig")).toHaveClass("text-warn-text");
    expect(screen.getByText(/Skonto bis 14\.12\.2026 \(−0,58/)).toBeInTheDocument();
    expect(screen.getByText("· fällig in 5 Tagen")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Überfällig/ })).toHaveAttribute("href", "/eingangsrechnungen?status=overdue");
    expect(screen.getByRole("link", { name: /Skonto möglich/ })).toHaveAttribute("href", "/eingangsrechnungen?status=skonto");
    expect(screen.queryByText(/Gutschrift/)).not.toBeInTheDocument();
    expect(String(fetch.mock.calls[0])).toContain("limit=3&days=30");
  });

  it("offene Gutschriften als eigene Zeile, nichts fällig", async () => {
    show(<DueInvoicesWidget config={{}} w={6} h={4} />, { ...BASE, credit_count: 1, credit_total: "5.95", items: [] });
    expect(await screen.findByRole("link", { name: "1 offene Gutschrift" })).toHaveAttribute(
      "href",
      "/eingangsrechnungen?status=open&art=credit_note",
    );
    expect(screen.getByText("In den nächsten 14 Tagen ist nichts fällig.")).toBeInTheDocument();
  });

  it("ohne offene Belege ein Hinweis", async () => {
    show(<DueInvoicesWidget config={{}} w={6} h={4} />, { ...BASE, open_count: 0, credit_count: 0, items: [] });
    expect(await screen.findByText("Keine offenen Eingangsrechnungen.")).toBeInTheDocument();
  });
});
