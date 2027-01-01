import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Invoice } from "./api";
import { PaymentsCard } from "./PaymentsCard";
import { INVOICE } from "./testdata";

function show(invoice: Invoice) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const body =
      path === "/api/auth/me"
        ? { permissions: ["rechnungen.read", "rechnungen.payments"], modules: ["rechnungen"], mfa: { state: "ok" } }
        : init?.method === "POST"
          ? invoice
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

describe("Zahlungen einer Rechnung", () => {
  it("zeigt bei bezahlten Rechnungen kein Formular mit dem heutigen Datum, nur auf Wunsch", async () => {
    show(INVOICE);
    const user = userEvent.setup();
    expect(screen.getByText("11.11.2026")).toBeInTheDocument();
    const more = await screen.findByRole("button", { name: "Weitere Zahlung erfassen (z. B. Erstattung)" });
    expect(screen.queryByLabelText("Datum der neuen Zahlung")).not.toBeInTheDocument();
    await user.click(more);
    expect(screen.getByLabelText("Datum der neuen Zahlung")).toBeInTheDocument();
  });

  it("bucht einen Rest mit dem Datum der letzten Zahlung aus", async () => {
    const fetch = show({ ...INVOICE, status: "partial", paid_amount: "118.50" });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Rest ausbuchen …" }));
    const form = screen.getByRole("form", { name: "Rest ausbuchen" });
    expect(within(form).getByLabelText("Datum")).toHaveValue("2026-11-11");
    await user.click(within(form).getByRole("button", { name: "Ausbuchen" }));
    const post = fetch.mock.calls.find(([url, init]) => String(url).endsWith("/write-off") && init?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ reason: "skonto", note: null, booked_on: "2026-11-11" });
  });
});
