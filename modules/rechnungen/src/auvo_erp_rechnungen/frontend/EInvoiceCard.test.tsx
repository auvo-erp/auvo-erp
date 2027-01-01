import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { EInvoiceCheck, Invoice } from "./api";
import { EInvoiceCard } from "./EInvoiceCard";
import { INVOICE } from "./testdata";

const DRAFT: Invoice = { ...INVOICE, status: "draft", number: null, finalized_at: null, payments: [] };

function show(invoice: Invoice, check: EInvoiceCheck[] = [], beforeCheck = async () => true) {
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const body = path.endsWith("/einvoice-check") ? check : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const element = <EInvoiceCard invoice={invoice} beforeCheck={beforeCheck} />;
  const router = createMemoryRouter([{ path: "/", element }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("E-Rechnung an der Rechnung", () => {
  it("prüft einen Entwurf nach dem Speichern und zeigt Fehler und Hinweise", async () => {
    const saved = vi.fn(async () => true);
    show(
      DRAFT,
      [{ errors: ["Leitweg-ID fehlt"], warnings: ["Lieferdatum fehlt"], summary: "XRechnung 3.0.2 (CII)" }],
      saved,
    );
    await userEvent.setup().click(await screen.findByRole("button", { name: "E-Rechnung prüfen" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Fehler gefunden, Festschreiben nicht möglich");
    expect(saved).toHaveBeenCalledOnce();
    expect(screen.getByRole("list", { name: "Fehler" })).toHaveTextContent("Leitweg-ID fehlt");
    expect(screen.getByRole("list", { name: "Hinweise" })).toHaveTextContent("Lieferdatum fehlt");
    expect(screen.getByText("XRechnung 3.0.2 (CII)")).toBeInTheDocument();
  });

  it("prüft nicht, wenn das Speichern scheitert", async () => {
    const fetch = show(DRAFT, [], async () => false);
    await userEvent.setup().click(await screen.findByRole("button", { name: "E-Rechnung prüfen" }));
    expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/einvoice-check"))).toBe(false);
  });

  it("bietet die aufbewahrten Dateien zum Herunterladen an", async () => {
    show({
      ...INVOICE,
      files: [
        {
          id: "f1",
          source: "erechnung",
          role: "einvoice",
          label: "XRechnung (XML)",
          filename: "R202600001.xml",
          send: true,
          created_at: "2026-11-02T10:00:00Z",
        },
      ],
    });
    expect(await screen.findByRole("button", { name: "XRechnung (XML)" })).toBeInTheDocument();
    expect(screen.getByText("wird beim Versand angehängt")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "E-Rechnung prüfen" })).not.toBeInTheDocument();
  });
});
