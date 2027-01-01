import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PaypalStatus } from "./api";
import { PaypalFetch } from "./ImportCard";

const STATUS: PaypalStatus = {
  enabled: true,
  problem: null,
  account_id: "a1",
  account_name: "PayPal Geschäft",
  automatic: true,
  last_import_at: "2026-12-13T09:00:00Z",
  last_run_at: "2026-12-13T09:00:00Z",
  error: null,
};

function show(status: PaypalStatus, fetchReply: [number, unknown] = [200, { account_id: "a1", entries: 2 }]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const [code, body] = path === "/api/bank/paypal/fetch" && init?.method === "POST" ? fetchReply : [200, status];
    return new Response(JSON.stringify(body), { status: code, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const onResult = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <PaypalFetch onResult={onResult} />
    </QueryClientProvider>,
  );
  return { fetch, onResult, view };
}

afterEach(() => vi.unstubAllGlobals());

describe("PayPal-Abruf", () => {
  it("zeigt nichts, wenn nicht eingerichtet", async () => {
    const { fetch, view } = show({ ...STATUS, enabled: false });
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(view.container).toBeEmptyDOMElement();
  });

  it("ruft ab und gibt das Ergebnis weiter", async () => {
    const user = userEvent.setup();
    const { onResult } = show(STATUS);
    expect(await screen.findByText(/stündlich automatisch/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "PayPal abrufen" }));
    await waitFor(() => expect(onResult).toHaveBeenCalledWith({ account_id: "a1", entries: 2 }));
  });

  it("zeigt Fehler und gemischte Konten", async () => {
    const user = userEvent.setup();
    show({ ...STATUS, automatic: false }, [422, { detail: "PayPal lehnt die Anmeldung ab: Client-ID oder Secret prüfen" }]);
    expect(await screen.findByText(/nur von Hand/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "PayPal abrufen" }));
    expect(await screen.findByText(/Client-ID oder Secret prüfen/)).toBeInTheDocument();
  });

  it("nennt ein fehlendes Konto ohne Knopf", async () => {
    show({ ...STATUS, problem: "Kein PayPal-Konto mit der E-Mail x@y.example angelegt", account_name: null });
    expect(await screen.findByText(/Kein PayPal-Konto/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "PayPal abrufen" })).not.toBeInTheDocument();
  });
});
