import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Dunning, DunningList } from "./api";
import { DunningDetail } from "./DunningDetail";
import { Dunnings } from "./Dunnings";

const ISSUED: Dunning = {
  id: "m1",
  number: "M202600004",
  status: "issued",
  party_id: "p1",
  party_name: "Muster GmbH",
  contact_id: null,
  level: 2,
  level_name: "2. Mahnung",
  dunning_date: "2026-12-01",
  deadline: "2026-12-11",
  intro: "Leider haben wir noch keine Zahlung erhalten.",
  closing: null,
  consumer: false,
  notes: null,
  pdf_sha256: "abc",
  issued_at: "2026-12-01T10:00:00Z",
  sent_at: null,
  cancelled_at: null,
  created_at: "2026-12-01T09:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  open_total: "119.00",
  interest_total: "0.00",
  flat_fee_total: "40.00",
  fee: "0.00",
  total: "159.00",
  items: [
    {
      invoice_id: "r1",
      invoice_number: "R202600010",
      invoice_date: "2026-10-01",
      due_date: "2026-10-15",
      amount_due: "119.00",
      paid_amount: "0.00",
      open_amount: "119.00",
      interest_from: null,
      interest_days: 0,
      interest: "0.00",
      flat_fee: "40.00",
    },
  ],
};
const LIST: DunningList = { items: [ISSUED], total: 1, limit: 50, offset: 0 };

function show(path: string, element: React.ReactNode, route: string) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const p = new URL(String(input), "http://localhost").pathname;
    let body: unknown = [];
    if (p === "/api/auth/me")
      body = { permissions: ["rechnungen.*", "audit.view"], modules: ["rechnungen"], mfa: { state: "ok" } };
    else if (p === "/api/rechnungen/dunnings/m1" && init?.method === "PATCH")
      body = { ...ISSUED, ...JSON.parse(String(init.body)), updated_at: "2026-12-02T10:00:00Z" };
    else if (p === "/api/rechnungen/dunnings/m1") body = ISSUED;
    else if (p === "/api/rechnungen/dunnings") body = LIST;
    else if (p === "/api/parties/p1") body = { id: "p1", display_name: "Muster GmbH", contacts: [] };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: route, element }], { initialEntries: [path] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Mahnungen", () => {
  it("Liste: Status als Badge, Filter über die Chips", async () => {
    const fetch = show("/rechnungen/mahnungen", <Dunnings />, "/rechnungen/mahnungen");
    expect(await screen.findByRole("link", { name: "Muster GmbH" })).toHaveAttribute("href", "/rechnungen/mahnungen/m1");
    expect(screen.getAllByText("Ausgestellt").length).toBeGreaterThan(1); // Chip und Status
    await userEvent.setup().click(screen.getByRole("button", { name: "Storniert" }));
    await waitFor(() =>
      expect(fetch.mock.calls.some((c) => String(c[0]).startsWith("/api/rechnungen/dunnings?") && String(c[0]).includes("status=cancelled"))).toBe(true),
    );
  });

  it("Seite: Kopf mit Kennzahlen, Tabs und Speichern der Notizen im Kopf", async () => {
    const fetch = show("/rechnungen/mahnungen/m1", <DunningDetail />, "/rechnungen/mahnungen/:id");
    expect(await screen.findByRole("heading", { name: /2. Mahnung an Muster GmbH/ })).toBeInTheDocument();
    expect(screen.getByText("159,00 €")).toBeInTheDocument();
    for (const tab of ["Rechnungen", "Angaben und Texte", "Verlauf"])
      expect(screen.getByRole("tab", { name: new RegExp(tab) })).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: /Angaben und Texte/ }));
    expect(screen.getByLabelText(/Einleitung/)).toBeDisabled();
    const save = screen.getByRole("button", { name: "Speichern" });
    expect(save).toBeDisabled();
    await user.type(screen.getByLabelText(/Notizen/), "angerufen");
    await user.click(save);
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(
        "/api/rechnungen/dunnings/m1",
        expect.objectContaining({ method: "PATCH", body: JSON.stringify({ notes: "angerufen" }) }),
      ),
    );
  });
});
