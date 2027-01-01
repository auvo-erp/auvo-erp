import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { type Asset, type Candidate, type Help, toDecimal } from "./api";
import { AssetsPage } from "./AssetsPage";
import { HelpPage } from "./HelpPage";

const VALUE = { year: 2026, start: "0.00", added: "1200.00", special: "0.00", afa: "400.00", disposed: "0.00", end: "800.00" };
const ASSET: Asset = {
  id: "a1",
  name: "Laminator",
  group: "andere",
  acquired_on: "2026-01-10",
  contributed: false,
  cost: "1200.00",
  method: "linear",
  life_years: 3,
  opening_year: null,
  opening_value: null,
  special: {},
  disposed_on: null,
  disposal: null,
  invoice_id: null,
  supplier: null,
  serial_number: null,
  note: null,
  value: VALUE,
  schedule: [VALUE],
};
const CANDIDATE: Candidate = {
  invoice_id: "i1",
  invoice_ref: "ER202600007",
  name: "Schneidemaschine",
  supplier: "Technik GmbH",
  acquired_on: "2026-12-20",
  cost: "3456.70",
  group: "andere",
};
const HELP: Help = {
  year: 2026,
  form_year: 2026,
  form_source: "BMF",
  small_business: true,
  preliminary: true,
  open_checks: ["Bankbuchungen ohne Zahlungsbeleg"],
  sections: [
    {
      form: "EÜR",
      title: "2. Betriebsausgaben",
      lines: [
        { number: 29, label: "Waren", value: "1234,50", nabz: null, computed: false, hint: null },
        { number: 76, label: "Summe Betriebsausgaben", value: "1234,50", nabz: null, computed: true, hint: null },
      ],
    },
  ],
};

function show(page: ReactNode, extra: { assets?: Asset[]; candidates?: Candidate[]; help?: Help; manage?: boolean } = {}) {
  const calls: { path: string; method: string; body: Record<string, unknown> | null }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://localhost").pathname;
      const method = init?.method ?? "GET";
      if (method !== "GET") calls.push({ path, method, body: init?.body ? JSON.parse(String(init.body)) : null });
      let body: unknown = [];
      if (path === "/api/auth/me")
        body = { permissions: ["buchhaltung.eur.read", ...(extra.manage === false ? [] : ["buchhaltung.eur.manage"])], modules: ["buchhaltung"] };
      else if (path.endsWith("/eur/years")) body = { years: [2026], current: 2026 };
      else if (path.endsWith("/candidates")) body = extra.candidates ?? [];
      else if (path.endsWith("/ausfuellhilfe")) body = extra.help ?? HELP;
      else if (method !== "GET") body = ASSET;
      else if (path.endsWith("/anlagen")) body = { year: 2026, form_year: 2026, small_business: true, assets: extra.assets ?? [], lines: [] };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "*", element: page }]);
  const view = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { calls, view };
}

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("Anlagenverzeichnis", () => {
  it("nimmt einen Kauf aus einer Eingangsrechnung auf", async () => {
    const user = userEvent.setup();
    const { calls } = show(<AssetsPage />, { candidates: [CANDIDATE] });
    await user.click(await screen.findByRole("button", { name: "Aufnehmen" }));
    expect(screen.getByLabelText("Bezeichnung")).toHaveValue("Schneidemaschine");
    expect(screen.getByLabelText("Kaufpreis (€)")).toHaveValue("3456,70");
    await user.type(screen.getByLabelText("Nutzungsdauer (Jahre)"), "5");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]).toMatchObject({
      path: "/api/buchhaltung/anlagen",
      method: "POST",
      body: { name: "Schneidemaschine", cost: "3456.70", life_years: 5, method: "linear", invoice_id: "i1", opening_year: null, special: {} },
    });
  });

  it("weist auf geringwertige Güter hin und fragt bei alten Käufen den Buchwert ab", async () => {
    const user = userEvent.setup();
    show(<AssetsPage />);
    await screen.findByText("Noch keine Anlagegüter.");
    await user.click(screen.getByRole("button", { name: "Anlagegut" }));
    await user.type(screen.getByLabelText("Kaufpreis (€)"), "952,00");
    expect(screen.getByText(/Konto 4855/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Kaufpreis (€)"), "{Backspace}{Backspace}{Backspace}{Backspace}5");
    expect(screen.queryByText(/Konto 4855/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Buchwert an diesem Tag (€)")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Angeschafft am"), "2018-06-01");
    expect(screen.getByLabelText("Buchwert an diesem Tag (€)")).toBeInTheDocument();
  });

  it("zeigt den Verlauf und ohne Recht keine Knöpfe", async () => {
    const user = userEvent.setup();
    show(<AssetsPage />, { assets: [ASSET], manage: false });
    await user.click(await screen.findByRole("button", { name: "Laminator" }));
    expect(screen.getByText("BUCHWERT 1.1.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Laminator bearbeiten" })).not.toBeInTheDocument();
  });

  it("liest deutsche Beträge", () => {
    expect([toDecimal("3.456,70"), toDecimal("12,5"), toDecimal("3456.70")]).toEqual(["3456.70", "12.5", "3456.70"]);
  });
});

describe("Ausfüllhilfe", () => {
  it("merkt sich abgehakte Zeilen und meldet geänderte Werte", async () => {
    const user = userEvent.setup();
    const { view } = show(<HelpPage />);
    expect(await screen.findByText(/Zahlen sind vorläufig/)).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Zeile 29 übertragen" }));
    expect(screen.queryByRole("checkbox", { name: "Zeile 76 übertragen" })).not.toBeInTheDocument();
    view.unmount();

    const [section] = HELP.sections;
    const changed: Help = { ...HELP, sections: [{ ...section, lines: [{ ...section.lines[0], value: "1300,00" }] }] };
    show(<HelpPage />, { help: changed });
    expect(await screen.findByText(/seit dem Abhaken geändert/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Zeile 29 übertragen" })).not.toBeChecked();
  });
});
