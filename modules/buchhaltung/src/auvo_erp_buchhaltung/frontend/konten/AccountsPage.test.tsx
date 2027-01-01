import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Account, EurCode } from "./api";
import { AccountsPage } from "./AccountsPage";

const CODES: EurCode[] = [
  { code: "A_WAREN", label: "Waren, Rohstoffe und Hilfsstoffe", group: "expense", group_label: "Betriebsausgaben" },
  { code: "A_ARBEITSM", label: "Arbeitsmittel", group: "expense", group_label: "Betriebsausgaben" },
];
const ACC: Account = {
  number: "4980",
  label: "Sonstiger Betriebsbedarf",
  eur_code: "A_UEBRIGE",
  eur_label: "Übrige Betriebsausgaben",
  group: "expense",
  own: false,
  changed: false,
  hidden: false,
  standard_label: "Sonstiger Betriebsbedarf",
  standard_eur_code: "A_UEBRIGE",
};

function show(permissions: string[]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const method = init?.method ?? "GET";
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions, modules: ["buchhaltung"] };
    else if (path === "/api/buchhaltung/konten/eur-codes") body = CODES;
    else if (path === "/api/buchhaltung/konten/accounts" && method === "GET") body = [ACC];
    else if (method !== "GET") body = ACC;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <AccountsPage /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Konten", () => {
  it("zeigt Konten mit EÜR-Zuordnung und passt ein Konto an", async () => {
    const fetch = show(["buchhaltung.konten.read", "buchhaltung.konten.manage"]);
    expect(await screen.findByText("Sonstiger Betriebsbedarf")).toBeTruthy();
    expect(screen.getByText("Übrige Betriebsausgaben")).toBeTruthy();
    await userEvent.click(await screen.findByRole("button", { name: "Konto 4980 bearbeiten" }));
    const label = screen.getByLabelText("Bezeichnung");
    await userEvent.clear(label);
    await userEvent.type(label, "Druckerzubehör");
    await userEvent.selectOptions(screen.getByLabelText("EÜR-Zuordnung"), "A_ARBEITSM");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    const patch = fetch.mock.calls.find(([, init]) => init?.method === "PATCH");
    expect(String(patch?.[0])).toContain("/api/buchhaltung/konten/accounts/4980");
    expect(JSON.parse(String(patch?.[1]?.body))).toEqual({ label: "Druckerzubehör", eur_code: "A_ARBEITSM", hidden: false });
  });

  it("legt ein eigenes Konto an", async () => {
    const fetch = show(["buchhaltung.konten.read", "buchhaltung.konten.manage"]);
    await userEvent.click(await screen.findByRole("button", { name: /Eigenes Konto/ }));
    await userEvent.type(screen.getByLabelText("Kontonummer"), "4981");
    await userEvent.type(screen.getByLabelText("Bezeichnung"), "Folien");
    await userEvent.selectOptions(screen.getByLabelText("EÜR-Zuordnung"), "A_WAREN");
    await userEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    const post = fetch.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ number: "4981", label: "Folien", eur_code: "A_WAREN" });
  });

  it("nur lesen: keine Aktionen", async () => {
    show(["buchhaltung.konten.read"]);
    expect(await screen.findByText("Sonstiger Betriebsbedarf")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /bearbeiten/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Eigenes Konto/ })).toBeNull();
  });
});
