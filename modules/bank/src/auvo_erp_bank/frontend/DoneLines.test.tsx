import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Line } from "./api";
import { DoneLines } from "./DoneLines";

const LINE: Line = {
  id: "l1",
  account_id: "a1",
  account_name: "Geschäftskonto",
  status: "done",
  booking_date: "2026-12-01",
  value_date: null,
  amount: "-23.80",
  currency: "EUR",
  counterparty_name: "Druckerei Beispiel",
  counterparty_iban: null,
  counterparty_email: null,
  remittance: "Folie",
  info: null,
  result: "other",
  note: null,
  account: "4930",
  account_label: "Bürobedarf",
  tax_rate: "19",
  transfer: null,
  created_at: "2026-12-01T10:00:00Z",
  done_at: "2026-12-02T10:00:00Z",
  payments: [],
  suggestion: null,
};

function show(url: string) {
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const body =
      path === "/api/auth/me"
        ? { permissions: ["bank.*"], modules: ["bank", "buchhaltung"], mfa: { state: "ok" } }
        : path === "/api/bank/lines"
          ? { items: [LINE], total: 1 }
          : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/bank/erledigt", element: <DoneLines /> }], { initialEntries: [url] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  const lineCalls = () => fetch.mock.calls.map((c) => String(c[0])).filter((u) => u.startsWith("/api/bank/lines"));
  return lineCalls;
}

afterEach(() => vi.unstubAllGlobals());

describe("Erledigte Buchungen", () => {
  it("übernimmt Filter und Suche aus der Adresse (z. B. aus dem Widget)", async () => {
    const calls = show("/bank/erledigt?zeige=unassigned&q=Folie");
    expect(await screen.findByText(/Druckerei Beispiel/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Nicht kontiert" })).toHaveAttribute("aria-pressed", "true");
    expect(calls()[0]).toContain("unassigned=true");
    expect(calls()[0]).toContain("q=Folie");
  });

  it("filtert über die Chips", async () => {
    const calls = show("/bank/erledigt");
    await screen.findByText(/Druckerei Beispiel/);
    await userEvent.setup().click(screen.getByRole("button", { name: "Ausgänge" }));
    await waitFor(() => expect(calls().at(-1)).toContain("direction=out"));
  });
});
