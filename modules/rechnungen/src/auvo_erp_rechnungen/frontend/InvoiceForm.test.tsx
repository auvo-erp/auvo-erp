import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Invoice } from "./api";
import { effectiveFormat, InvoiceForm, tabOfField } from "./InvoiceForm";
import { INVOICE } from "./testdata";

const DRAFT: Invoice = {
  ...INVOICE,
  id: "d1",
  number: null,
  status: "draft",
  finalized_at: null,
  paid_amount: "0.00",
  payments: [],
};

type Reply = [number, unknown];

/** Rechnungsseite mit nachgebildeter API; `patch` antwortet auf das Speichern. */
function show(invoice: Invoice, patch?: (body: unknown) => Reply) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let reply: Reply = [200, []];
    if (path === "/api/auth/me")
      reply = [
        200,
        { permissions: ["rechnungen.*", "audit.view"], modules: ["rechnungen"], mfa: { state: "ok" } },
      ];
    else if (path === `/api/rechnungen/invoices/${invoice.id}` && init?.method === "PATCH")
      reply = patch ? patch(JSON.parse(String(init.body))) : [200, invoice];
    else if (path === `/api/rechnungen/invoices/${invoice.id}`) reply = [200, invoice];
    else if (path === "/api/parties/p1")
      reply = [200, { id: "p1", display_name: invoice.party_name, invoice_format: "standard", contacts: [] }];
    else if (path === "/api/rechnungen/einvoice/status") reply = [200, { default_format: "zugferd" }];
    else if (path === "/api/rechnungen/settings") reply = [200, { small_business: false, has_iban: true }];
    const [status, body] = reply;
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/rechnungen/:id", element: <InvoiceForm /> }], {
    initialEntries: [`/rechnungen/${invoice.id}`],
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Hilfen der Rechnungsseite", () => {
  it("ordnet Fehlerfelder den Tabs zu", () => {
    expect(tabOfField("lines.0.quantity")).toBe("lines");
    expect(tabOfField("discount_percent")).toBe("lines");
    expect(tabOfField("advance_ids")).toBe("lines");
    expect(tabOfField("party_id")).toBe("details");
    expect(tabOfField("custom.farbe")).toBe("details");
  });

  it("nimmt das Format der Rechnung, sonst des Kunden, sonst der Einstellung", () => {
    expect(effectiveFormat("xrechnung", "zugferd", "pdf")).toBe("xrechnung");
    expect(effectiveFormat("", "pdf", "zugferd")).toBe("pdf");
    expect(effectiveFormat("", "standard", "zugferd")).toBe("zugferd");
    expect(effectiveFormat("", undefined, undefined)).toBeUndefined();
  });
});

describe("Rechnungsseite", () => {
  it("zeigt festgeschriebene Rechnungen mit Kopf, Kennzahlen und Tabs", async () => {
    show(INVOICE);
    expect(await screen.findByRole("heading", { name: /R202600001/ })).toBeInTheDocument();
    expect(await screen.findByText("ZUGFeRD")).toBeInTheDocument();
    for (const tab of ["Angaben", "Positionen", "Zahlungen", "Mahnungen", "E-Rechnung & Dateien", "Verlauf"])
      expect(screen.getByRole("tab", { name: new RegExp(tab) })).toBeInTheDocument();
    expect(screen.getByText("Offen")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Festschreiben" })).not.toBeInTheDocument();
  });

  it("speichert bei festgeschriebenen Rechnungen nur die Notizen über den Kopf", async () => {
    const fetch = show(INVOICE, (body) => [200, { ...INVOICE, notes: (body as { notes: string }).notes }]);
    const user = userEvent.setup();
    const save = await screen.findByRole("button", { name: "Speichern" });
    expect(save).toBeDisabled();
    await user.type(screen.getByLabelText("Interne Notizen"), "Kunde ruft zurück");
    expect(screen.getByText("Ungespeichert")).toBeInTheDocument();
    await user.click(save);
    const patch = fetch.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(JSON.parse(String(patch?.[1]?.body))).toEqual({ notes: "Kunde ruft zurück" });
  });

  it("zeigt Entwürfe ohne Zahlungen und fragt vor dem Festschreiben", async () => {
    const fetch = show(DRAFT);
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Festschreiben/ }));
    expect(confirm).toHaveBeenCalledOnce();
    expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/finalize"))).toBe(false);
    expect(screen.queryByRole("tab", { name: /Zahlungen/ })).not.toBeInTheDocument();
  });

  it("stellt auf „ohne Umsatzsteuer“ um und speichert den Fall", async () => {
    const fetch = show(DRAFT, (body) => [200, { ...DRAFT, ...(body as object), lines: DRAFT.lines, tax_case: "reverse" }]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: /Positionen/ }));
    await user.selectOptions(await screen.findByLabelText("Berechnung"), "reverse");
    expect(screen.getByText(/Ohne Umsatzsteuer, der Grund/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    const patch = fetch.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(JSON.parse(String(patch?.[1]?.body))).toMatchObject({ tax_case: "reverse", tax_reason: null });
  });

  it("öffnet bei Fehlern in den Positionen den Tab „Positionen“", async () => {
    show(DRAFT, () => [422, { detail: [{ loc: ["body", "lines"], msg: "Mindestens eine Position" }] }]);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Betreff"), "Folierung");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    // der Tabwechsel ist eine Navigation und folgt der Fehlermeldung
    await waitFor(() => expect(screen.getByRole("tab", { name: /Positionen/ })).toHaveAttribute("aria-selected", "true"));
    expect(screen.getAllByText("Mindestens eine Position").length).toBeGreaterThan(0);
  });
});
