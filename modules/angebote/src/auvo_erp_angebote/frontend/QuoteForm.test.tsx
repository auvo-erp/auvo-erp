import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Quote } from "./api";
import { QuoteForm, tabOfField } from "./QuoteForm";

const OPEN: Quote = {
  id: "q1",
  number: "A202600007",
  status: "open",
  expired: false,
  version: 2,
  replaces_id: "q0",
  replaced_by_id: null,
  party_id: "p1",
  party_name: "Muster GmbH",
  contact_id: null,
  quote_date: "2026-12-01",
  valid_until: "2026-12-31",
  subject: "Fahrzeugfolierung",
  intro: null,
  closing: null,
  discount_percent: "0",
  lines_gross: "119.00",
  discount_amount: "0.00",
  total_gross: "119.00",
  total_net: "100.00",
  total_vat: "19.00",
  vat_groups: [],
  small_business: false,
  tax_case: null,
  tax_reason: null,
  notes: null,
  custom: {},
  has_pdf: true,
  finalized_at: "2026-12-01T10:00:00Z",
  sent_at: null,
  decided_at: null,
  created_at: "2026-12-01T09:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  lines: [],
};
const DRAFT: Quote = { ...OPEN, id: "d1", number: null, status: "draft", version: 1, replaces_id: null, finalized_at: null };

type Reply = [number, unknown];

/** Angebotsseite mit nachgebildeter API; `patch` antwortet auf das Speichern. */
function show(quote: Quote, patch?: (body: unknown) => Reply) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let reply: Reply = [200, []];
    if (path === "/api/auth/me")
      reply = [200, { permissions: ["angebote.*", "audit.view"], modules: ["angebote"], mfa: { state: "ok" } }];
    else if (path === `/api/angebote/quotes/${quote.id}` && init?.method === "PATCH")
      reply = patch ? patch(JSON.parse(String(init.body))) : [200, quote];
    else if (path === `/api/angebote/quotes/${quote.id}` && init?.method === "DELETE") reply = [204, null];
    else if (path === `/api/angebote/quotes/${quote.id}`) reply = [200, quote];
    else if (path === "/api/parties/p1") reply = [200, { id: "p1", display_name: quote.party_name, email: null, contacts: [] }];
    else if (path === "/api/angebote/settings") reply = [200, { validity_days: 30, small_business: false }];
    const [status, body] = reply;
    return status === 204
      ? new Response(null, { status })
      : new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(
    [
      { path: "/angebote/:id", element: <QuoteForm /> },
      { path: "/angebote", element: <p>Liste</p> },
    ],
    { initialEntries: [`/angebote/${quote.id}`] },
  );
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Hilfen der Angebotsseite", () => {
  it("ordnet Fehlerfelder den Tabs zu", () => {
    expect(tabOfField("lines.0.quantity")).toBe("lines");
    expect(tabOfField("discount_percent")).toBe("lines");
    expect(tabOfField("party_id")).toBe("details");
    expect(tabOfField("custom.farbe")).toBe("details");
  });
});

describe("Angebotsseite", () => {
  it("zeigt freigegebene Angebote mit Kopf, Kennzahlen und Tabs", async () => {
    show(OPEN);
    expect(await screen.findByRole("heading", { name: /Angebot an Muster GmbH/ })).toBeInTheDocument();
    expect(screen.getByText("A202600007")).toBeInTheDocument();
    expect(screen.getByText("Version 2")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "vorige Version" })).toHaveAttribute("href", "/angebote/q0");
    expect(screen.getByText("31.12.2026")).toBeInTheDocument();
    for (const tab of ["Angaben", "Positionen", "Verlauf"])
      expect(screen.getByRole("tab", { name: new RegExp(tab) })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Angenommen/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Freigeben/ })).not.toBeInTheDocument();
  });

  it("speichert bei freigegebenen Angeboten nur die Notizen über den Kopf", async () => {
    const fetch = show(OPEN, (body) => [200, { ...OPEN, notes: (body as { notes: string }).notes }]);
    const user = userEvent.setup();
    const save = await screen.findByRole("button", { name: "Speichern" });
    expect(save).toBeDisabled();
    await user.type(screen.getByLabelText(/Interne Notizen/), "Rückruf");
    await user.click(save);
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(
        "/api/angebote/quotes/q1",
        expect.objectContaining({ method: "PATCH", body: JSON.stringify({ notes: "Rückruf" }) }),
      ),
    );
  });

  it("löscht einen Entwurf erst nach Rückfrage", async () => {
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    const fetch = show(DRAFT);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Löschen/ }));
    expect(confirm).toHaveBeenCalled();
    expect(fetch).not.toHaveBeenCalledWith("/api/angebote/quotes/d1", expect.objectContaining({ method: "DELETE" }));
    confirm.mockReturnValue(true);
    await user.click(screen.getByRole("button", { name: /Löschen/ }));
    expect(await screen.findByText("Liste")).toBeInTheDocument();
  });
});
