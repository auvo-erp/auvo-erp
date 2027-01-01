import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EInvoiceOverview } from "./EInvoiceOverview";
import type { SampleResult, Status } from "./einvoiceApi";
import { xmlBlob } from "./einvoiceApi";

const STATUS: Status = {
  validator: "KoSIT Validator 1.6.3",
  strict: true,
  default_format: "zugferd",
  formats: { zugferd: "ZUGFeRD 2.5 (Profil EN 16931)", xrechnung: "XRechnung 3.0.2 (CII)" },
};

function show(status: Status, sample: SampleResult) {
  const fetch = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const body =
      path === "/api/auth/me"
        ? { permissions: ["rechnungen.read", "rechnungen.erechnung.read"], modules: ["rechnungen"], mfa: { state: "ok" } }
        : path.endsWith("/sample")
          ? sample
          : status;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <EInvoiceOverview /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Seite E-Rechnung", () => {
  it("zeigt den Prüfdienst und prüft eine Beispielrechnung", async () => {
    const fetch = show(STATUS, {
      errors: ["XRechnung: Ansprechpartner fehlt"],
      warnings: [],
      summary: "XRechnung 3.0.2 (CII)",
      xml_base64: null,
      filename: "beispiel_xrechnung.xml",
    });
    expect(await screen.findByText("KoSIT Validator 1.6.3")).toBeTruthy();
    expect(screen.getByText(/ZUGFeRD \(für Kunden mit „Standard“\)/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "XRechnung prüfen" }));
    expect(await screen.findByText("XRechnung: Ansprechpartner fehlt")).toBeTruthy();
    expect(screen.getByText(/Fehler gefunden/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /XML herunterladen/ })).toBeNull();
    const [, init] = fetch.mock.calls.at(-1)!;
    expect(JSON.parse(String(init?.body))).toEqual({ format: "xrechnung" });
  });

  it("meldet einen fehlenden Prüfdienst und bietet das XML an", async () => {
    show(
      { ...STATUS, validator: null, strict: false },
      { errors: [], warnings: ["Prüfdienst nicht erreichbar"], summary: "ZUGFeRD", xml_base64: "PGE+w6Q8L2E+", filename: "b.xml" },
    );
    expect(await screen.findByText("nicht erreichbar")).toBeTruthy();
    expect(screen.getByText(/aus: Regelverstöße nur als Hinweis/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "ZUGFeRD prüfen" }));
    expect(await screen.findByText(/keine Fehler gefunden/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /XML herunterladen/ })).toBeTruthy();
  });

  it("wandelt Base64 ohne Zeichensatzverlust in Bytes", async () => {
    const blob = xmlBlob("PGE+w6Q8L2E+");
    expect(new Uint8Array(await blob.arrayBuffer())).toEqual(new Uint8Array([60, 97, 62, 0xc3, 0xa4, 60, 47, 97, 62]));
  });
});
