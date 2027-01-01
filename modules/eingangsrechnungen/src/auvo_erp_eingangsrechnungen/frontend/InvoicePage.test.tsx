import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Invoice } from "./api";
import { InvoicePage, tabOfField } from "./InvoicePage";
import { INVOICE } from "./testdata";

const DRAFT: Invoice = {
  ...INVOICE,
  number: null,
  status: "draft",
  booked_at: null,
  lines: [
    {
      position: 1,
      name: "T-Shirts",
      supplier_item_number: null,
      quantity: "10",
      unit: null,
      unit_price: "2.50",
      tax_rate: "19",
      amount: "25.00",
      gtin: null,
      item_id: null,
      no_item: false,
      item_source: null,
      item_label: null,
      account: null,
      account_source: null,
      account_label: null,
      tax_case: null,
      case_rate: null,
    },
  ],
};

type Reply = [number, unknown];

/** Belegseite mit nachgebildeter API; `patch` antwortet auf das Speichern. */
function show(invoice: Invoice, patch?: (body: unknown) => Reply) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let reply: Reply = [200, []];
    if (path === "/api/auth/me")
      reply = [
        200,
        { permissions: ["eingangsrechnungen.*", "audit.view"], modules: ["eingangsrechnungen"], mfa: { state: "ok" } },
      ];
    else if (path === `/api/eingangsrechnungen/invoices/${invoice.id}` && init?.method === "PATCH")
      reply = patch ? patch(JSON.parse(String(init.body))) : [200, invoice];
    else if (path === `/api/eingangsrechnungen/invoices/${invoice.id}`) reply = [200, invoice];
    const [status, body] = reply;
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/eingangsrechnungen/:id", element: <InvoicePage /> }], {
    initialEntries: [`/eingangsrechnungen/${invoice.id}`],
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Belegseite", () => {
  it("ordnet Fehlerfelder den Tabs zu", () => {
    expect(tabOfField("lines.0.unit_price")).toBe("lines");
    expect(tabOfField("prices_gross")).toBe("lines");
    expect(tabOfField("supplier_number")).toBe("details");
    expect(tabOfField("due_date")).toBe("details");
  });

  it("zeigt den gebuchten Beleg mit Kopf, Kennzahlen und Tabs", async () => {
    show(INVOICE);
    expect(await screen.findByRole("heading", { name: /Rechnung von Textil Großhandel Nord GmbH/ })).toBeInTheDocument();
    expect(screen.getByText("ER2026-00001")).toBeInTheDocument();
    expect(screen.getByText("Nr. RE-4711")).toBeInTheDocument();
    expect(screen.getAllByText(/29,15/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("03.12.2026").length).toBeGreaterThan(0);
    expect(screen.getByRole("tab", { name: /Zahlungen/ })).toBeInTheDocument();
    expect(await screen.findByRole("tab", { name: "Verlauf" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Stornieren/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Buchen/ })).not.toBeInTheDocument();
  });

  it("gebuchter Beleg: Fälligkeit bleibt änderbar", async () => {
    const user = userEvent.setup();
    const fetch = show(INVOICE);
    await user.click(await screen.findByRole("button", { name: "Fälligkeit ändern" }));
    const input = screen.getByLabelText("Fällig am");
    await user.clear(input);
    await user.type(input, "2027-01-15");
    await user.type(screen.getByLabelText("Grund (optional)"), "Zahlungsziel 30 Tage");
    await user.click(screen.getByRole("button", { name: "Fälligkeit speichern" }));
    await waitFor(() => {
      const call = fetch.mock.calls.find(([url, init]) => String(url).endsWith("/due-date") && init?.method === "PUT");
      expect(JSON.parse(String(call?.[1]?.body))).toEqual({ due_date: "2027-01-15", reason: "Zahlungsziel 30 Tage" });
    });
  });

  it("Entwurf: Fehler an einer Position öffnet den Tab „Positionen“", async () => {
    const user = userEvent.setup();
    show(DRAFT, () => [422, { detail: [{ loc: ["body", "lines", 0, "unit_price"], msg: "Preis fehlt", type: "value_error" }] }]);
    const number = await screen.findByLabelText("Rechnungsnummer des Lieferanten");
    await user.type(number, "-2");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: /Positionen/ })).toHaveAttribute("aria-selected", "true"));
    expect(screen.getByLabelText("Position 1: Einzelpreis")).toHaveAttribute("aria-invalid", "true");
  });

  it("Entwurf: Speichern im Kopf erst nach einer Änderung", async () => {
    const user = userEvent.setup();
    const fetch = show(DRAFT);
    const number = await screen.findByLabelText("Rechnungsnummer des Lieferanten");
    expect(screen.queryByText("Ungespeichert")).not.toBeInTheDocument();
    await user.type(number, "-2");
    expect(screen.getByText("Ungespeichert")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(fetch.mock.calls.some(([, init]) => init?.method === "PATCH")).toBe(true));
    const [, init] = fetch.mock.calls.find(([, i]) => i?.method === "PATCH")!;
    expect(JSON.parse(String(init!.body)).supplier_number).toBe("RE-4711-2");
  });

  const ZERO: Invoice = {
    ...DRAFT,
    lines: [{ ...DRAFT.lines[0], tax_rate: "0.00" }],
    tax_case_suggestion: { tax_case: "eu_service", case_rate: "19", reason: "Lieferant sitzt im Ausland (NL)" },
  };

  it("übernimmt den Vorschlag zur Steuerschuld und sendet ihn mit", async () => {
    const user = userEvent.setup();
    const fetch = show(ZERO);
    await user.click(await screen.findByRole("tab", { name: /Positionen/ }));
    await user.click(screen.getByRole("button", { name: "Vorschlag übernehmen" }));
    expect(screen.queryByRole("button", { name: "Vorschlag übernehmen" })).toBeNull();
    expect(screen.getByText(/du schuldest 4,75/)).toBeTruthy();
    await user.selectOptions(screen.getByLabelText("Position 1: deutscher Steuersatz"), "7");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(fetch.mock.calls.some(([, init]) => init?.method === "PATCH")).toBe(true));
    const call = fetch.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(JSON.parse(String(call?.[1]?.body)).lines[0]).toMatchObject({ tax_case: "eu_service", case_rate: 7 });
  });

  it("fragt nur bei 0 % nach der Steuerschuld", async () => {
    const user = userEvent.setup();
    show(ZERO);
    await user.click(await screen.findByRole("tab", { name: /Positionen/ }));
    expect(screen.getByLabelText("Position 1: Wer schuldet die Umsatzsteuer?")).toBeTruthy();
    await user.selectOptions(screen.getByLabelText("Position 1: Steuersatz"), "19");
    expect(screen.queryByLabelText("Position 1: Wer schuldet die Umsatzsteuer?")).toBeNull();
  });

  it("ändert die Steuerschuld am gebuchten Beleg sofort", async () => {
    const user = userEvent.setup();
    const fetch = show({ ...ZERO, status: "open", number: "ER1", booked_at: "2026-11-04T10:00:00Z" });
    await user.click(await screen.findByRole("tab", { name: /Positionen/ }));
    await user.click(screen.getByRole("button", { name: "Vorschlag übernehmen" }));
    await waitFor(() => expect(fetch.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(true));
    const call = fetch.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(String(call?.[0])).toContain("/tax-cases");
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({
      lines: [{ position: 1, tax_case: "eu_service", case_rate: 19 }],
    });
  });
});
