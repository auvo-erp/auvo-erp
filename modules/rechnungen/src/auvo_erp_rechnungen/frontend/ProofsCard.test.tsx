import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Invoice } from "./api";
import { ProofsCard } from "./ProofsCard";
import { INVOICE } from "./testdata";

function show(changes: Partial<Invoice>) {
  const fetch = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
    const body = String(input).endsWith("/auth/me") ? { permissions: ["rechnungen.write"], modules: ["rechnungen"] } : {};
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const router = createMemoryRouter([{ path: "/", element: <ProofsCard invoice={{ ...INVOICE, ...changes }} /> }]);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Nachweis der steuerfreien Lieferung", () => {
  it("erscheint nur, wenn er nötig ist", () => {
    show({});
    expect(screen.queryByText("Nachweis der steuerfreien Lieferung")).not.toBeInTheDocument();
  });

  it("lädt die Datei mit der passenden Art hoch", async () => {
    const fetch = show({ proof_needed: true, tax_case: "export" });
    expect(screen.getByText("Fehlt noch")).toBeInTheDocument();
    expect(await screen.findByLabelText("Art des Nachweises")).toHaveValue("export");
    await userEvent.setup().upload(screen.getByLabelText("Datei wählen"), new File(["x"], "zoll.pdf"));
    await waitFor(() => expect(fetch.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true));
    const [url, init] = fetch.mock.calls.find(([, i]) => i?.method === "POST")!;
    expect(String(url)).toBe(`/api/rechnungen/invoices/${INVOICE.id}/proofs`);
    expect((init!.body as FormData).get("kind")).toBe("export");
  });

  it("zeigt vorhandene Nachweise", () => {
    show({ proof_needed: true, tax_case: "eu", proofs: [{ id: "n1", kind: "entry", filename: "bestätigung.pdf", size: 10, created_at: "2027-01-05T10:00:00Z" }] });
    expect(screen.getByText("bestätigung.pdf")).toBeInTheDocument();
    expect(screen.queryByText("Fehlt noch")).not.toBeInTheDocument();
  });
});
