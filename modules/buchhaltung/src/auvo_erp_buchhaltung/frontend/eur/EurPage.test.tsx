import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Code, Flow, Line, ManualValue, Report } from "./api";
import { EurPage } from "./EurPage";

const line = (number: number, label: string, section: string, abz: string, extra: Partial<Line> = {}): Line => ({
  number,
  label,
  section,
  abz,
  nabz: "0.00",
  manual: false,
  twocol: false,
  total: false,
  codes: [],
  ...extra,
});

const REPORT: Report = {
  year: 2026,
  date_from: "2026-01-01",
  date_to: "2026-12-31",
  full_year: true,
  form_year: 2026,
  form_source: "BMF, Anlage EÜR 2026",
  small_business: false,
  preliminary: true,
  profit: "89.85",
  sections: { E: "1. Betriebseinnahmen", A: "2. Betriebsausgaben", G: "3. Ermittlung des Gewinns" },
  lines: [
    line(15, "Umsatzsteuerpflichtige Betriebseinnahmen", "E", "100.00"),
    line(16, "Umsatzsteuerfreie Betriebseinnahmen", "E", "0.00"),
    line(23, "Summe Betriebseinnahmen", "E", "100.00", { total: true }),
    line(29, "Waren, Rohstoffe und Hilfsstoffe", "A", "10.15"),
    line(76, "Summe Betriebsausgaben", "A", "10.15", { total: true }),
    line(98, "Steuerpflichtiger Gewinn/Verlust", "G", "89.85", { total: true }),
  ],
  checks: [
    { id: "C2", ok: false, level: "error", title: "Nicht zugeordnete Beträge (Einnahmen 0,00 €, Ausgaben 10,00 €)", items: ["01.03.2026 Bank Hausbank: 10,00 € – Position ohne Konto"] },
    { id: "C6", ok: true, level: "warning", title: "Geringwertige Wirtschaftsgüter", items: [] },
  ],
  closing: null,
  deviations: [],
};
const FLOWS: Flow[] = [
  {
    code: "E_UMS_STPFL",
    code_label: "Umsatzsteuerpflichtige Betriebseinnahmen (netto)",
    amount: "100.00",
    source: "rechnungen",
    source_label: "Rechnungen",
    date: "2026-03-02",
    ref: "R202600001",
    text: "Brandt Logistik GmbH",
    link: "/rechnungen/1",
    account: "8400",
    note: null,
  },
];
const CODES: Code[] = [{ code: "A_AFA_BEW", label: "AfA auf bewegliche Wirtschaftsgüter", line: 34, line_label: "AfA", manual_only: true }];
const MANUAL: ManualValue = {
  id: "m1",
  year: 2026,
  code: "A_AFA_BEW",
  code_label: "AfA auf bewegliche Wirtschaftsgüter",
  line: 34,
  amount: "333.33",
  note: "Plotter",
  updated_at: "2026-12-10T10:00:00Z",
};

function show(permissions: string[], manual: ManualValue[] = []) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const method = init?.method ?? "GET";
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions, modules: ["buchhaltung", "konten"] };
    else if (path === "/api/buchhaltung/eur/years") body = { years: [2026], current: 2026 };
    else if (path === "/api/buchhaltung/eur/report") body = REPORT;
    else if (path === "/api/buchhaltung/eur/flows") body = FLOWS;
    else if (path === "/api/buchhaltung/eur/codes") body = CODES;
    else if (path === "/api/buchhaltung/eur/manual" && method === "GET") body = manual;
    else if (method !== "GET") body = MANUAL;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element: <EurPage /> }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("EÜR", () => {
  it("zeigt Gewinn, offene Prüfungen und Zeilen mit Einzelposten", async () => {
    show(["buchhaltung.eur.read"]);
    expect(await screen.findByText("89,85 €", { selector: "div" })).toBeTruthy();
    expect(screen.getByText("Vorläufig")).toBeTruthy();
    expect(screen.getByText(/Nicht zugeordnete Beträge/)).toBeTruthy();
    expect(screen.getByText("01.03.2026 Bank Hausbank: 10,00 € – Position ohne Konto")).toBeTruthy();
    expect(screen.queryByText("Umsatzsteuerfreie Betriebseinnahmen")).toBeNull(); // ohne Betrag
    await userEvent.click(screen.getByRole("button", { name: "Umsatzsteuerpflichtige Betriebseinnahmen" }));
    const ref = await screen.findByRole("link", { name: "R202600001" });
    expect(ref.getAttribute("href")).toBe("/rechnungen/1");
    // nur lesen: keine Aktionen
    expect(screen.queryByRole("button", { name: /Jahreswert/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Jahr abschließen/ })).toBeNull();
  });

  it("erfasst einen Jahreswert", async () => {
    const fetch = show(["buchhaltung.eur.read", "buchhaltung.eur.manage"]);
    await userEvent.click(await screen.findByRole("button", { name: /Jahreswert/ }));
    await userEvent.selectOptions(screen.getByLabelText("Zeile"), "A_AFA_BEW");
    await userEvent.type(screen.getByLabelText("Betrag (€)"), "1.333,33");
    await userEvent.type(screen.getByLabelText("Notiz"), "Plotter");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    const post = fetch.mock.calls.find(([, init]) => init?.method === "POST");
    expect(String(post?.[0])).toContain("/api/buchhaltung/eur/manual");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ year: 2026, code: "A_AFA_BEW", amount: "1333.33", note: "Plotter" });
  });

  it("schließt ein vorläufiges Jahr nur mit Bestätigung ab", async () => {
    const fetch = show(["buchhaltung.eur.read", "buchhaltung.eur.manage"], [MANUAL]);
    expect(await screen.findByText("Plotter")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /Jahr abschließen/ }));
    const submit = screen.getByRole("button", { name: "Abschließen" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    await userEvent.click(screen.getByLabelText("Trotz offener Prüfungen (vorläufig) abschließen"));
    await userEvent.click(submit);
    const post = fetch.mock.calls.find(([, init]) => init?.method === "POST");
    expect(String(post?.[0])).toContain("/api/buchhaltung/eur/closings");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ year: 2026, note: null, confirm_preliminary: true });
  });
});
