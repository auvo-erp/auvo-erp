import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Detail, EcDetail, EcPeriod, Line, Overview, Period } from "./api";
import { DueWidget } from "./DueWidget";
import { VatPage } from "./VatPage";

const PERIOD: Period = { number: 41, label: "I. Quartal 2027", due: "2027-04-12", payment: "154.30", state: "open", preliminary: false, filed_on: null };
const OVERVIEW: Overview = {
  year: 2027,
  small_business: false,
  config: { method: "ist", interval: "quarter", extension: false, special_prepayment: null, inherited: false },
  suggested_prepayment: null,
  periods: [PERIOD],
};
const LINE: Line = { number: 13, label: "Umsätze zum Steuersatz von 19 %", section: "A", base_kz: "81", base: "1000", tax_kz: null, tax: "190.00", computed: true, total: false };
const DETAIL: Detail = {
  period: PERIOD,
  form_source: "BMF",
  sections: { A: "Steuerpflichtige Lieferungen", D: "§ 13b", F: "Vorsteuer", H: "Vorauszahlung" },
  lines: [
    LINE,
    { ...LINE, number: 14, label: "Umsätze zum Steuersatz von 7 %", base_kz: "86", base: "0", tax: "0.00" },
    { ...LINE, number: 30, label: "Leistungen aus der EU", section: "D", base_kz: "46", base: "0", tax_kz: "47", tax: "0.00", computed: false },
    { ...LINE, number: 38, label: "Vorsteuer aus Rechnungen", section: "F", base_kz: null, base: null, tax_kz: "66", tax: "35.70", computed: false },
    { ...LINE, number: 50, label: "Verbleibende Umsatzsteuer-Vorauszahlung", section: "H", base_kz: null, base: null, tax_kz: "83", tax: "154.30", total: true },
  ],
  checks: [],
  entries: [],
  filings: [],
  deviations: [],
};

const REPORT: EcDetail = {
  period: { number: 41, label: "I. Quartal 2027", due: "2027-04-26", state: "open", total: 1500, filed_on: null },
  rows: [
    {
      vat_id: "ATU12345678",
      kind: "L",
      amount: 1500,
      party_name: "Wiener Beispiel GmbH",
      items: [{ day: "2027-02-03", net: "1500.00", ref: "R7", invoice_id: "7" }],
    },
  ],
  checks: [],
  filings: [],
  deviations: [],
};

function show(route: string, answers: { overview?: Partial<Overview>; detail?: Partial<Detail>; due?: unknown; reports?: EcPeriod[]; report?: Partial<EcDetail> } = {}, page = <VatPage />) {
  const calls: { path: string; method: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const method = init?.method ?? "GET";
      if (method !== "GET") calls.push({ path, method, body: JSON.parse(String(init?.body ?? "{}")) });
      let body: unknown = {};
      if (path === "/api/auth/me") body = { permissions: ["buchhaltung.ustva.read", "buchhaltung.ustva.manage"], modules: ["buchhaltung"] };
      else if (path.endsWith("/items")) body = [{ day: "2027-02-03", net: "1000.00", vat: "190.00", source_label: "Rechnungen", ref: "R1", text: "Zahlung", link: "/rechnungen/1" }];
      else if (path.endsWith("/due")) body = answers.due;
      else if (path.includes("/ec/years/")) body = answers.reports ?? [];
      else if (path.includes("/ec/periods/")) body = { ...REPORT, ...answers.report };
      else if (path.includes("/periods/")) body = { ...DETAIL, ...answers.detail };
      else if (path.includes("/years/")) body = { ...OVERVIEW, ...answers.overview };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={createMemoryRouter([{ path: "*", element: page }], { initialEntries: [route] })} />
    </QueryClientProvider>,
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("Voranmeldung", () => {
  it("verlangt Versteuerung und Zeitraum ohne Vorgabe", async () => {
    const calls = show("/?jahr=2027", { overview: { config: null, periods: [] } });
    const save = await screen.findByRole("button", { name: "Speichern" });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Versteuerung"), "soll");
    await userEvent.selectOptions(screen.getByLabelText("Abgabe"), "month");
    await userEvent.click(screen.getByLabelText(/Dauerfristverlängerung/));
    await userEvent.type(screen.getByLabelText(/Sondervorauszahlung 2027/), "1.100,00");
    await userEvent.click(save);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]).toMatchObject({ path: "/api/buchhaltung/ustva/years/2027", method: "PUT" });
    expect(calls[0].body).toEqual({ method: "soll", interval: "month", extension: true, special_prepayment: "1100.00" });
  });

  it("zeigt nur Zeilen mit Wert und die Belege dahinter", async () => {
    show("/?jahr=2027&zeitraum=41");
    await userEvent.click(await screen.findByRole("button", { name: "Umsätze zum Steuersatz von 19 %" }));
    expect(await screen.findByRole("link", { name: "R1" })).toHaveAttribute("href", "/rechnungen/1");
    expect(screen.queryByText("Umsätze zum Steuersatz von 7 %")).not.toBeInTheDocument();
    // Steuer aus Kennzahl 81 rechnet ELSTER, deshalb nichts zum Kopieren
    expect(screen.getAllByRole("button", { name: /kopieren/ }).map((b) => b.getAttribute("aria-label"))).toEqual([
      "Kennzahl 81 kopieren",
      "Kennzahl 66 kopieren",
    ]);
  });

  it("rechnet die Steuer für Rechnungen aus dem Ausland aus", async () => {
    const calls = show("/?jahr=2027&zeitraum=41");
    await userEvent.click(await screen.findByRole("button", { name: "Eintrag" }));
    await userEvent.selectOptions(screen.getByLabelText("Zeile"), "30");
    await userEvent.type(screen.getByLabelText(/Betrag ohne Steuer/), "50,50");
    await userEvent.click(screen.getByRole("button", { name: "19 % Steuer ausrechnen" }));
    await userEvent.type(screen.getByLabelText("Notiz"), "Versand");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toEqual({ year: 2027, period: 41, line: 30, base: "50.50", tax: "9.60", note: "Versand" });
  });

  it("hält vorläufige Werte nur mit Bestätigung fest", async () => {
    const calls = show("/?jahr=2027&zeitraum=41", { detail: { period: { ...PERIOD, preliminary: true } } });
    await userEvent.click(await screen.findByRole("button", { name: "Als abgegeben festhalten" }));
    const save = screen.getByRole("button", { name: "Festhalten" });
    expect(save).toBeDisabled();
    await userEvent.click(screen.getByLabelText("Trotz offener Prüfungen festhalten"));
    await userEvent.click(save);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].body).toMatchObject({ year: 2027, period: 41, confirm_preliminary: true });
  });

  it("Widget nennt Fälliges mit Link", async () => {
    show("/", { due: { configured: true, small_business: false, periods: [PERIOD], year_of: { [PERIOD.label]: 2027 }, ec: [{ ...REPORT.period, year: 2027 }] } }, <DueWidget />);
    expect(await screen.findByRole("link", { name: "Zusammenfassende Meldung I. Quartal 2027" })).toHaveAttribute(
      "href",
      "/buchhaltung/voranmeldung?jahr=2027&zm=41",
    );
    const link = await screen.findByRole("link", { name: "I. Quartal 2027" });
    expect(link).toHaveAttribute("href", "/buchhaltung/voranmeldung?jahr=2027&zeitraum=41");
    expect(within(link.closest("li")!).getByText("abzugeben")).toBeInTheDocument();
  });
});

describe("Zusammenfassende Meldung", () => {
  it("fehlt ohne Umsätze in der EU", async () => {
    show("/?jahr=2027");
    await screen.findByText("I. Quartal 2027");
    expect(screen.queryByText("Zusammenfassende Meldung")).not.toBeInTheDocument();
  });

  it("zeigt Zeilen mit Belegen und hält die Abgabe fest", async () => {
    const calls = show("/?jahr=2027", { reports: [REPORT.period] });
    const user = userEvent.setup();
    await screen.findByText("Zusammenfassende Meldung");
    await user.click(screen.getByRole("button", { name: /1\.500,00/ }));
    expect(await screen.findByText("ATU12345678")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Wiener Beispiel GmbH" }));
    expect(screen.getByRole("link", { name: "R7" })).toHaveAttribute("href", "/rechnungen/7");
    await user.click(await screen.findByRole("button", { name: "Als abgegeben festhalten" }));
    await user.click(screen.getByRole("button", { name: "Festhalten" }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]).toMatchObject({ path: "/api/buchhaltung/ustva/ec/filings", body: { year: 2027, period: 41, note: null } });
  });
});
