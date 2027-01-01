import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Invoice, OpenTransferGroup, Transfer, TransferPreview } from "./api";
import { IbanCheck, TransferCard } from "./Transfer";
import { TransfersPage } from "./TransfersPage";
import { INVOICE } from "./testdata";

const PREVIEW: TransferPreview = {
  party_id: INVOICE.party_id,
  recipient: "Textil Nord",
  iban: "DE89370400440532013000",
  bic: null,
  amount: "28.57",
  reference: "Rechnung RE-4711 abzgl. Skonto",
  lines: [
    {
      invoice_id: INVOICE.id,
      number: INVOICE.number,
      kind: "invoice",
      supplier_number: "RE-4711",
      reference: "RE-4711",
      open_amount: "29.15",
      skonto_until: "2099-01-10",
      skonto_possible: "0.58",
      skonto: "0.58",
      amount: "28.57",
      iban: null,
      prepared: [],
    },
  ],
  accounts: [],
  bank_account_id: null,
  iban_source: "party",
  iban_invoice_id: null,
  errors: [],
  warnings: ["Die IBAN auf RE-4711 weicht von der Bankverbindung des Lieferanten ab."],
};
const TRANSFER: Transfer = {
  id: "33333333-3333-3333-3333-333333333333",
  party_id: INVOICE.party_id,
  recipient: "Textil Nord",
  iban: "DE89370400440532013000",
  bic: null,
  amount: "28.57",
  reference: "Rechnung RE-4711 abzgl. Skonto",
  created_at: "2026-12-21T10:00:00Z",
  created_by: "Kim",
  invoices: ["RE-4711"],
  sepa_msg_id: null,
  execution_date: null,
  qr: "data:image/svg+xml;charset=utf-8,%3Csvg%3E%3C/svg%3E",
  warnings: [],
};
const GROUPS: OpenTransferGroup[] = [
  {
    party_id: INVOICE.party_id,
    supplier: "Textil Großhandel Nord GmbH",
    has_account: true,
    total: "23.20",
    invoices: [
      {
        id: INVOICE.id,
        number: "ER2026-00001",
        kind: "invoice",
        supplier_number: "RE-4711",
        invoice_date: "2026-12-01",
        due_date: "2026-12-31",
        open_amount: "29.15",
        skonto_until: null,
        skonto_possible: null,
        overdue: false,
        iban: null,
        prepared: [],
      },
      {
        id: "44444444-4444-4444-4444-444444444444",
        number: "ER2026-00002",
        kind: "credit_note",
        supplier_number: "GS-12",
        invoice_date: "2026-12-02",
        due_date: null,
        open_amount: "5.95",
        skonto_until: null,
        skonto_possible: null,
        overdue: false,
        iban: null,
        prepared: [],
      },
    ],
  },
];

function stub(permissions: string[]) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions, modules: ["eingangsrechnungen"], mfa: { state: "ok" } };
    else if (path.endsWith("/transfers/preview")) body = PREVIEW;
    else if (path.endsWith("/iban-to-supplier")) body = { ...INVOICE, iban: "DE89370400440532013000", iban_check: "match" };
    else if (path.endsWith("/transfers/open")) body = GROUPS;
    else if (path.endsWith("/transfers") && init?.method === "POST") body = TRANSFER;
    else if (path.endsWith(`/transfers/${TRANSFER.id}`)) body = TRANSFER;
    else if (path.endsWith("/transfers/batches"))
      body = { id: "b1", amount: "57.14", transfers: [{ ...TRANSFER, batch_id: "b1", warnings: ["IBAN weicht ab"] }, TRANSFER] };
    else if (path.endsWith("/transfers/batches/b1")) body = { id: "b1", amount: "57.14", transfers: [TRANSFER, TRANSFER] };
    else if (path.endsWith("/transfers/sepa")) return new Response("<Document/>", { status: 200, headers: { "Content-Type": "application/xml" } });
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function renderWith(element: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([{ path: "/", element }]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

function Card({ invoice }: { invoice: Invoice }) {
  const [open, setOpen] = useState(false);
  return <TransferCard invoice={invoice} open={open} onOpen={setOpen} />;
}

function bodies(fetch: ReturnType<typeof stub>, suffix: string) {
  return fetch.mock.calls
    .filter(([url, init]) => String(url).endsWith(suffix) && init?.method === "POST")
    .map(([, init]) => JSON.parse(String(init?.body)));
}

afterEach(() => vi.unstubAllGlobals());

describe("Überweisung vorbereiten", () => {
  it("zeigt Vorschau mit Skonto und Warnung, erzeugt den GiroCode", async () => {
    const fetch = stub(["eingangsrechnungen.read", "eingangsrechnungen.pay"]);
    const user = userEvent.setup();
    renderWith(<Card invoice={INVOICE} />);
    await user.click(await screen.findByRole("button", { name: /Überweisung vorbereiten/ }));
    expect(await screen.findByText("Rechnung RE-4711 abzgl. Skonto")).toBeInTheDocument();
    expect(screen.getByText(/weicht von der Bankverbindung/)).toBeInTheDocument();

    // Skonto abwählen: neue Vorschau ohne Abzug
    await user.click(screen.getByRole("checkbox", { name: /0,58 €/ }));
    expect(bodies(fetch, "/transfers/preview").at(-1)).toEqual({
      items: [{ invoice_id: INVOICE.id, skonto: false }],
      bank_account_id: null,
    });

    await user.click(screen.getByRole("button", { name: /Überweisung vorbereiten/ }));
    expect(await screen.findByRole("img", { name: /GiroCode: 28,57 € an Textil Nord/ })).toBeInTheDocument();
    expect(screen.getByText("DE89 3704 0044 0532 0130 00")).toBeInTheDocument();
    expect(bodies(fetch, "/transfers")).toHaveLength(1);
  });

  it("ohne Recht zum Zahlen kein Knopf", async () => {
    stub(["eingangsrechnungen.read"]);
    renderWith(<Card invoice={INVOICE} />);
    expect(await screen.findByText("GiroCode für die Banking-App")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Überweisung vorbereiten/ })).not.toBeInTheDocument();
  });

  it("Sammelüberweisung: Belege eines Lieferanten auswählen", async () => {
    const fetch = stub(["eingangsrechnungen.read", "eingangsrechnungen.pay"]);
    const user = userEvent.setup();
    renderWith(<TransfersPage />);
    const card = (await screen.findByText("Textil Großhandel Nord GmbH")).closest("section") as HTMLElement;
    await user.click(within(card).getByRole("button", { name: "Alle auswählen" }));
    expect(within(card).getByRole("checkbox", { name: "RE-4711 auswählen" })).toBeChecked();
    expect(within(card).getByRole("checkbox", { name: "Gutschrift GS-12 auswählen" })).toBeChecked();
    expect(await within(card).findByRole("button", { name: /Überweisung vorbereiten/ })).toBeInTheDocument();
    expect(bodies(fetch, "/transfers/preview").at(-1).items.map((i: { invoice_id: string }) => i.invoice_id)).toEqual([
      INVOICE.id,
      "44444444-4444-4444-4444-444444444444",
    ]);
  });

  it("SEPA-Datei für mehrere Lieferanten", async () => {
    GROUPS.push({
      party_id: "55555555-5555-5555-5555-555555555555",
      supplier: "Druckfarben Süd GmbH",
      has_account: true,
      total: "10.00",
      invoices: [{ ...GROUPS[0].invoices[0], id: "66666666-6666-6666-6666-666666666666", supplier_number: "DS-1" }],
    });
    const fetch = stub(["eingangsrechnungen.read", "eingangsrechnungen.pay"]);
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() }));
    const user = userEvent.setup();
    renderWith(<TransfersPage />);
    await user.click(await screen.findByRole("checkbox", { name: "RE-4711 auswählen" }));
    await user.click(screen.getByRole("checkbox", { name: "DS-1 auswählen" }));
    expect(await screen.findByText("2 Überweisungen ausgewählt")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /SEPA-Datei erstellen/ }));
    const body = bodies(fetch, "/transfers/sepa")[0];
    expect(body.transfers).toEqual([
      { items: [{ invoice_id: INVOICE.id, skonto: true }], bank_account_id: null },
      { items: [{ invoice_id: "66666666-6666-6666-6666-666666666666", skonto: true }], bank_account_id: null },
    ]);
    expect(body.execution_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    await vi.waitFor(() => expect(screen.queryByText("2 Überweisungen ausgewählt")).not.toBeInTheDocument());
  });

  it("Sammelauftrag über FinTS für mehrere Lieferanten", async () => {
    const fetch = stub(["eingangsrechnungen.read", "eingangsrechnungen.pay", "bank.pay"]);
    const user = userEvent.setup();
    renderWith(<TransfersPage />);
    await user.click(await screen.findByRole("checkbox", { name: "RE-4711 auswählen" }));
    // ein Lieferant allein geht einzeln
    expect(screen.queryByRole("button", { name: /Über FinTS senden/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "DS-1 auswählen" }));
    await user.click(screen.getByRole("button", { name: /Über FinTS senden/ }));
    expect(await screen.findByText("2 Überweisungen, zusammen 57,14 €")).toBeInTheDocument();
    expect(screen.getByText("Textil Nord: IBAN weicht ab")).toBeInTheDocument();
    expect(bodies(fetch, "/transfers/batches")[0].transfers).toHaveLength(2);
    expect(screen.queryByText("2 Überweisungen ausgewählt")).not.toBeInTheDocument();
  });

  it("IBAN laut Beleg: Abgleich und beim Lieferanten speichern", async () => {
    const fetch = stub(["eingangsrechnungen.read", "parties.write"]);
    const user = userEvent.setup();
    renderWith(<IbanCheck invoice={{ ...INVOICE, iban: "DE89370400440532013000", iban_check: "missing" }} />);
    expect(screen.getByText("nicht im Lieferantenstamm")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Beim Lieferanten speichern" }));
    expect(bodies(fetch, "/iban-to-supplier")).toHaveLength(1);
  });

  it("IBAN laut Beleg ohne Recht: nur Hinweis", async () => {
    stub(["eingangsrechnungen.read"]);
    renderWith(<IbanCheck invoice={{ ...INVOICE, iban: "DE89370400440532013000", iban_check: "differs" }} />);
    expect(await screen.findByText("weicht vom Lieferantenstamm ab")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Beim Lieferanten speichern" })).not.toBeInTheDocument();
  });
});
