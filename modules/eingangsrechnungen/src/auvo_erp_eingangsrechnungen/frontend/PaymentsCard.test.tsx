import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Invoice } from "./api";
import { PaymentsCard } from "./PaymentsCard";
import { INVOICE } from "./testdata";

function show(invoice: Invoice, permissions: string[]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const body =
      path === "/api/auth/me"
        ? { permissions, modules: ["eingangsrechnungen"], mfa: { state: "ok" } }
        : init?.method === "POST"
          ? { ...invoice, status: "paid", paid_amount: invoice.total_gross }
          : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <PaymentsCard invoice={invoice} /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Zahlungen einer Eingangsrechnung", () => {
  it("schlägt den offenen Betrag vor und erfasst die Zahlung", async () => {
    const fetch = show(INVOICE, ["eingangsrechnungen.read", "eingangsrechnungen.pay"]);
    const user = userEvent.setup();
    const amount = await screen.findByLabelText("Betrag");
    expect(amount).toHaveValue("29,15");
    await user.click(screen.getByRole("button", { name: "Erfassen" }));
    const post = fetch.mock.calls.find(([url, init]) => String(url).endsWith("/payments") && init?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toMatchObject({ amount: "29.15", method: "transfer", note: null });
  });

  it("zeigt ohne Recht kein Formular", async () => {
    show(INVOICE, ["eingangsrechnungen.read"]);
    expect(await screen.findByText("offen 29,15 €")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Zahlung erfassen" })).not.toBeInTheDocument();
  });
});
