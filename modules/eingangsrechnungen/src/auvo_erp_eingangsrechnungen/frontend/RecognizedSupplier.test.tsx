import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Invoice } from "./api";
import { RecognizedSupplier } from "./InvoiceParts";
import { INVOICE } from "./testdata";

const PARTY_ID = "33333333-3333-3333-3333-333333333333";
const DRAFT: Invoice = {
  ...INVOICE,
  number: null,
  status: "draft",
  party_id: null,
  supplier: "Folien Meyer KG",
  supplier_name: "Folien Meyer KG",
  booked_at: null,
  source: "rechnungsimport",
  source_ref: "<mail-1@example.com>",
  supplier_data: {
    name: "Folien Meyer KG",
    street: "Hafenstr. 7",
    postal_code: "20457",
    city: "Hamburg",
    country: "DE",
    vat_id: "DE123456789",
    tax_number: null,
    iban: "DE02120300000000202051",
    bic: null,
    email: null,
    phone: null,
    contact_name: "Anna Meyer",
  },
  supplier_matches: [],
};

type Post = (body: Record<string, unknown>) => [number, unknown];

function show(invoice: Invoice, permissions: string[], post?: Post) {
  const onAssign = vi.fn();
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let status = 200;
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions, modules: ["eingangsrechnungen"], mfa: { state: "ok" } };
    else if (init?.method === "POST")
      [status, body] = post ? post(JSON.parse(String(init.body))) : [200, { ...invoice, party_id: PARTY_ID }];
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter([
    { path: "/", element: <RecognizedSupplier invoice={invoice} onAssign={onAssign} /> },
  ]);
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { fetch, onAssign };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const posted = (fetch: ReturnType<typeof vi.fn>) =>
  fetch.mock.calls
    .filter(([url]) => String(url).endsWith("/create-supplier"))
    .map(([, init]) => JSON.parse(String((init as RequestInit).body)));

describe("Lieferant laut Beleg", () => {
  it("legt den erkannten Lieferanten an und übernimmt ihn", async () => {
    const { fetch, onAssign } = show(DRAFT, ["eingangsrechnungen.*", "parties.write"]);
    const user = userEvent.setup();
    expect(screen.getByText("Hafenstr. 7, 20457 Hamburg")).toBeInTheDocument();
    expect(screen.getByText("DE123456789")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Als Lieferant anlegen" }));
    const post = fetch.mock.calls.find(([url]) => String(url).endsWith("/create-supplier"));
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ force: false });
    expect(onAssign).toHaveBeenCalledWith(PARTY_ID, "Folien Meyer KG");
  });

  it("schlägt passende Partner zum Zuordnen vor", async () => {
    const invoice = { ...DRAFT, supplier_matches: [{ id: PARTY_ID, number: "100007", display_name: "Folien Meyer", by: "iban" as const }] };
    const { onAssign } = show(invoice, ["eingangsrechnungen.*"]);
    const user = userEvent.setup();
    expect(screen.getByText("100007 · gleiche IBAN")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Zuordnen" }));
    expect(onAssign).toHaveBeenCalledWith(PARTY_ID, "Folien Meyer");
    // ohne Recht für Kunden kein Anlegen
    expect(screen.queryByRole("button", { name: "Als Lieferant anlegen" })).not.toBeInTheDocument();
  });

  it("legt mit bearbeiteten Angaben an", async () => {
    const { fetch, onAssign } = show(DRAFT, ["eingangsrechnungen.*", "parties.write"]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Bearbeiten und anlegen …" }));
    const form = screen.getByRole("group", { name: "Lieferant bearbeiten und anlegen" });
    expect(screen.getByLabelText("Straße und Hausnummer")).toHaveValue("Hafenstr. 7");
    await user.clear(screen.getByLabelText("Ort"));
    await user.type(screen.getByLabelText("Ort"), "Hamburg-Altona");
    await user.clear(screen.getByLabelText("Ansprechpartner"));
    await user.click(screen.getByRole("button", { name: "Lieferant anlegen" }));
    expect(posted(fetch)).toEqual([
      {
        force: false,
        supplier: {
          name: "Folien Meyer KG",
          street: "Hafenstr. 7",
          postal_code: "20457",
          city: "Hamburg-Altona",
          country: "DE",
          contact_name: null,
          vat_id: "DE123456789",
          tax_number: null,
          iban: "DE02120300000000202051",
          bic: null,
          email: null,
          phone: null,
        },
      },
    ]);
    expect(onAssign).toHaveBeenCalledWith(PARTY_ID, "Folien Meyer KG");
    expect(form).toBeInTheDocument();
  });

  it("lässt den Lieferanten eingeben, wenn der Import keinen erkannt hat", async () => {
    const invoice: Invoice = { ...DRAFT, supplier_data: null, supplier_name: "Kiosk", iban: "DE02120300000000202051" };
    const { fetch, onAssign } = show(invoice, ["eingangsrechnungen.*", "parties.write"]);
    const user = userEvent.setup();
    expect(await screen.findByText("Lieferant nicht erkannt")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Lieferant eingeben und anlegen" }));
    expect(screen.getByLabelText("IBAN")).toHaveValue("DE02120300000000202051");
    // ohne Namen kein Aufruf
    await user.clear(screen.getByLabelText("Name (Firma)"));
    await user.click(screen.getByRole("button", { name: "Lieferant anlegen" }));
    expect(screen.getByText("Bitte den Namen angeben")).toBeInTheDocument();
    expect(posted(fetch)).toEqual([]);
    // Enter im Feld legt an
    await user.type(screen.getByLabelText("Name (Firma)"), "Kiosk am Markt{Enter}");
    expect(posted(fetch)[0].supplier).toMatchObject({ name: "Kiosk am Markt", iban: "DE02120300000000202051", street: null });
    expect(onAssign).toHaveBeenCalledWith(PARTY_ID, "Folien Meyer KG");
  });

  it("fragt bei passendem Partner nach und legt dann trotzdem an", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const post: Post = (body) =>
      body.force ? [200, { ...DRAFT, party_id: PARTY_ID }] : [409, { detail: "Passender Partner im Stamm: Folien Meyer (100007). Bitte zuordnen." }];
    const { fetch, onAssign } = show(DRAFT, ["eingangsrechnungen.*", "parties.write"], post);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Bearbeiten und anlegen …" }));
    await user.click(screen.getByRole("button", { name: "Lieferant anlegen" }));
    expect(confirm).toHaveBeenCalled();
    expect(posted(fetch).map((b) => b.force)).toEqual([false, true]);
    expect(onAssign).toHaveBeenCalledWith(PARTY_ID, "Folien Meyer KG");
  });

  it("zeigt Fehler beim Anlegen", async () => {
    const post: Post = () => [422, { detail: "Lieferant lässt sich nicht anlegen: USt-IdNr. ungültig" }];
    const { onAssign } = show(DRAFT, ["eingangsrechnungen.*", "parties.write"], post);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Bearbeiten und anlegen …" }));
    await user.click(screen.getByRole("button", { name: "Lieferant anlegen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("USt-IdNr. ungültig");
    expect(onAssign).not.toHaveBeenCalled();
  });
});
