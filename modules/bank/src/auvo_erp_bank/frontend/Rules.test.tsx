import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { migratableRules, type Rule } from "./api";
import { Rules } from "./Rules";

const BASE: Rule = {
  id: "r1",
  kind: "iban",
  pattern: "DE02 1203 0000 0000 2020 51",
  classification: "business",
  party_id: "p1",
  party_name: "Brandt Logistik GmbH",
  account: null,
  account_label: null,
  tax_rate: null,
  note: null,
  created_at: "2026-11-02T10:00:00Z",
};
const RULES: Rule[] = [
  BASE,
  { ...BASE, id: "r2", party_id: null, party_name: null },
  { ...BASE, id: "r3", classification: "private", party_id: null, party_name: null },
  { ...BASE, id: "r4", kind: "text", pattern: "Folie" },
];

function show(permissions: string[]) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://localhost").pathname;
      calls.push(`${init?.method ?? "GET"} ${path}`);
      const body =
        path === "/api/auth/me"
          ? { permissions, modules: ["bank"], mfa: { state: "ok" } }
          : path === "/api/bank/rules/migrate"
            ? { moved: 1, failed: [] }
            : RULES;
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <Rules /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("Regeln: Übernahme in den Kundenstamm", () => {
  it("zählt nur geschäftliche IBAN-Regeln mit Kunde", () => {
    expect(migratableRules(RULES).map((r) => r.id)).toEqual(["r1"]);
  });

  it("übernimmt per Knopf", async () => {
    const calls = show(["bank.manage", "bank.read", "parties.write"]);
    expect(await screen.findByText(/1 Regel mit Kunde kann/)).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Übernehmen" }));
    expect(await screen.findByText("1 Bankverbindung übernommen.")).toBeInTheDocument();
    expect(calls).toContain("POST /api/bank/rules/migrate");
  });

  it("ohne Recht auf Kunden kein Knopf", async () => {
    show(["bank.manage", "bank.read"]);
    expect(await screen.findByText("Dafür fehlt das Recht, Kunden zu bearbeiten.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Übernehmen" })).not.toBeInTheDocument();
  });
});
