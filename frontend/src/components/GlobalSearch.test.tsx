import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Me } from "../api/auth";
import type { MenuEntry } from "../api/client";
import type { SearchHit, SearchResult } from "../api/search";
import { mockApi, renderPage } from "../test/api";
import { GlobalSearch } from "./GlobalSearch";

const ME = {
  user: { id: "u1", email: "chef@example.com", display_name: "Chef" },
  tenant: { id: "t1", name: "Standard" },
  tenants: [],
  permissions: ["*"],
  mfa: { state: "ok", enabled: true, required: true, recovery_codes_left: 10 },
  modules: [],
} as unknown as Me;

const MENU: MenuEntry[] = [
  { label: "Rechnungen", path: "/rechnungen", module: "rechnungen", icon: "", order: 1, permission: "", group: "verkauf", group_label: "Verkauf", group_order: 400 } as MenuEntry,
];

const hit = (id: string, title: string, values: Partial<SearchHit> = {}): SearchHit => ({
  id,
  title,
  path: `/rechnungen/${id}`,
  number: null,
  subtitle: null,
  day: null,
  amount: null,
  status: null,
  exact: false,
  ...values,
});

const RESULT: SearchResult = {
  groups: [
    { key: "core.customers", label: "Kunden", list_path: "/kunden", total: 1, hits: [hit("k1", "Muster GmbH", { path: "/kunden/k1", number: "10001" })] },
    {
      key: "rechnungen.invoice",
      label: "Rechnungen",
      list_path: "/rechnungen",
      total: 8,
      hits: [hit("r1", "Muster GmbH", { number: "R202600001", day: "2026-12-01", amount: "119.00", status: "Offen" })],
    },
  ],
  failed: [],
};

function setup(result: SearchResult = RESULT) {
  const queries: string[] = [];
  mockApi({
    "GET /api/auth/me": () => [200, ME],
    "GET /api/menu": () => [200, MENU],
    "POST /api/search": (body) => {
      queries.push((body as { q: string }).q);
      return [200, result];
    },
  });
  const page = renderPage(<GlobalSearch />, { path: "/" });
  return { ...page, queries, user: userEvent.setup(), input: () => screen.getByRole("combobox", { name: "Suche" }) };
}

describe("Globale Suche", () => {
  it("zeigt Treffer gruppiert und fragt erst ab zwei Zeichen", async () => {
    const { user, input, queries } = setup();
    await user.type(input(), "m");
    await new Promise((r) => setTimeout(r, 300));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(queries).toEqual([]);

    await user.type(input(), "uster");
    const invoices = await screen.findByRole("group", { name: "Rechnungen" });
    expect(queries).toEqual(["muster"]); // nur der fertige Begriff
    expect(within(invoices).getAllByRole("option")[0]).toHaveTextContent(/Muster GmbH.*R202600001.*Offen · 01\.12\.2026 · 119,00/);
    expect(within(invoices).getByRole("option", { name: "Alle 8 anzeigen" })).toHaveAttribute("href", "/rechnungen?q=muster");
  });

  it("Pfeiltasten und Enter öffnen den Treffer, danach ist das Feld leer", async () => {
    const { user, input, router } = setup();
    await user.type(input(), "muster");
    await screen.findByRole("group", { name: "Rechnungen" });
    await waitFor(() => expect(screen.getByRole("listbox")).toHaveAttribute("aria-busy", "false"));
    await user.keyboard("{ArrowDown}");
    expect(screen.getAllByRole("option")[1]).toHaveAttribute("aria-selected", "true");
    expect(input()).toHaveAttribute("aria-activedescendant", "suche-1");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/rechnungen/r1"));
  });

  it("Enter gleich nach dem Tippen wartet auf das Ergebnis (Barcodescanner)", async () => {
    const { user, input, router } = setup();
    await user.type(input(), "muster{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/kunden/k1"));
  });

  it("findet Seiten des Menüs", async () => {
    const { user, input } = setup({ groups: [], failed: [] });
    await user.type(input(), "nummern");
    expect(await screen.findByRole("option", { name: /Nummernkreise/ })).toHaveAttribute("href", "/system/nummernkreise");
  });

  it("Strg+K springt ins Feld, Escape schließt; Meldungen ohne Treffer und bei Teilfehlern", async () => {
    const { user, input } = setup({ groups: [], failed: ["Rechnungen"] });
    await user.keyboard("{Control>}k{/Control}");
    await waitFor(() => expect(input()).toHaveFocus());
    await user.type(input(), "xyz");
    expect(await screen.findByText("Keine Treffer.")).toBeInTheDocument();
    expect(screen.getByText("Nicht durchsucht: Rechnungen")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(input()).toHaveValue("xyz");
  });
});
