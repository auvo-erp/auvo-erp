import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Accounts } from "./Accounts";
import type { Account } from "./api";
import { isC24Header } from "./ImportCard";

const GIRO: Account = {
  id: "a1",
  name: "Geschäftskonto",
  kind: "bank",
  iban: "DE89 3704 0044 0532 0130 00",
  email: null,
  business_only: false,
  bic: null,
  balance: null,
  balance_date: null,
  last_import_at: "2026-12-01T10:00:00Z",
  archived: false,
  open_count: 0,
};
const CARD: Account = { ...GIRO, id: "a2", name: "Neue Karte", iban: "DE09 1001 0010 1234 5678 90", last_import_at: null };

function show() {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const body =
      path === "/api/auth/me"
        ? { permissions: ["bank.*"], modules: ["bank"], mfa: { state: "ok" } }
        : init?.method === "PATCH"
          ? { ...CARD, ...JSON.parse(String(init.body)) }
          : [GIRO, CARD];
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <Accounts /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Konten", () => {
  it("erkennt die C24-Umsatzliste am Kopf", () => {
    expect(isC24Header("﻿Transaktionstyp,Buchungsdatum,Karteneinsatz,Betrag,Kontonummer\nKartenzahlung,…")).toBe(true);
    expect(isC24Header('"Datum","Uhrzeit","Name","Typ","Status","Währung","Brutto"')).toBe(false);
  });

  it("bearbeitet ein Konto: Art Karte, IBAN nur vor dem ersten Einlesen", async () => {
    const user = userEvent.setup();
    const fetch = show();
    await user.click(await screen.findByRole("button", { name: "Geschäftskonto bearbeiten" }));
    // schon eingelesen: IBAN gesperrt, Art nur Bankkonto oder Karte
    expect(screen.getByLabelText("IBAN")).toBeDisabled();
    expect(screen.getByRole("option", { name: "Karte" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "PayPal" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));

    await user.click(screen.getByRole("button", { name: "Neue Karte bearbeiten" }));
    expect(screen.getByLabelText("IBAN")).toBeEnabled();
    await user.selectOptions(screen.getByLabelText("Art"), "card");
    const name = screen.getByLabelText("Name");
    await user.clear(name);
    await user.type(name, "C24 Mastercard");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => {
      const call = fetch.mock.calls.find(([, init]) => init?.method === "PATCH");
      expect(String(call?.[0])).toContain("/api/bank/accounts/a2");
      expect(JSON.parse(String(call?.[1]?.body))).toEqual({
        name: "C24 Mastercard",
        kind: "card",
        iban: "DE09 1001 0010 1234 5678 90",
        bic: null,
        business_only: false,
      });
    });
  });
});
