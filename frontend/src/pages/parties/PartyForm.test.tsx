import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { mockApi, renderPage } from "../../test/api";
import { ME, PARTY } from "../../test/data";
import { PartyForm } from "./PartyForm";

describe("PartyForm", () => {
  it("zeigt Fehler der API am richtigen Feld", async () => {
    mockApi({
      "POST /api/parties": () => [
        422,
        { detail: [{ loc: ["body", "company_name"], msg: "Value error, Firmenname ist schon vergeben" }] },
      ],
    });
    renderPage(<PartyForm />, { path: "/kunden/neu" });
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Firmenname *"), "Brandt Logistik GmbH");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    const input = screen.getByLabelText("Firmenname *");
    await waitFor(() => expect(input).toHaveAttribute("aria-invalid", "true"));
    expect(input).toHaveAccessibleDescription("Firmenname ist schon vergeben");
  });

  it("öffnet nach dem Speichern die Kundenakte", async () => {
    const fetchMock = mockApi({ "POST /api/parties": () => [201, { id: "p1" }] });
    const { router } = renderPage(<PartyForm />, { path: "/kunden/neu" });
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Firmenname *"), "Brandt Logistik GmbH");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(router.state.location.pathname).toBe("/kunden/p1"));
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST")!;
    expect(JSON.parse(post[1]!.body as string)).toMatchObject({ kind: "company", company_name: "Brandt Logistik GmbH" });
  });

  it("belegt beim Bearbeiten vor und sendet nur Stammdaten", async () => {
    const fetchMock = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/parties/p1": () => [200, PARTY],
      "PATCH /api/parties/p1": () => [200, PARTY],
    });
    renderPage(<PartyForm />, { path: "/kunden/:id/bearbeiten", url: "/kunden/p1/bearbeiten" });
    const user = userEvent.setup();

    expect(await screen.findByLabelText("Firmenname *")).toHaveValue("Brandt Logistik GmbH");
    expect(screen.getByLabelText("USt-IdNr.")).toHaveValue("DE123456789");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("10001 bearbeiten");
    // beim Bearbeiten keine Felder für Adresse und Ansprechpartner
    expect(screen.queryByLabelText("Straße und Hausnummer")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Speichern" }));
    const patch = fetchMock.mock.calls.find(([, init]) => init?.method === "PATCH")!;
    const body = JSON.parse(patch[1]!.body as string);
    expect(body).toMatchObject({ company_name: "Brandt Logistik GmbH", vat_id: "DE123456789", tags: ["Fuhrpark"] });
    expect(body).not.toHaveProperty("addresses");
  });

  it("zeigt Skonto mit Komma und sendet ihn mit Punkt", async () => {
    const fetchMock = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/parties/p1": () => [200, { ...PARTY, skonto_percent: "2.50", skonto_days: 10 }],
      "PATCH /api/parties/p1": () => [200, PARTY],
    });
    renderPage(<PartyForm />, { path: "/kunden/:id/bearbeiten", url: "/kunden/p1/bearbeiten" });
    const user = userEvent.setup();

    const percent = await screen.findByLabelText("Skonto (%)");
    expect(percent).toHaveValue("2,50");
    await user.clear(percent);
    await user.type(percent, "3,5");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    const patch = fetchMock.mock.calls.find(([, init]) => init?.method === "PATCH")!;
    expect(JSON.parse(patch[1]!.body as string)).toMatchObject({ skonto_percent: "3.5", skonto_days: 10 });
  });

  it("aus der Lieferantenliste gleich als Lieferant", async () => {
    const fetchMock = mockApi({ "POST /api/parties": () => [201, { id: "p2" }] });
    renderPage(<PartyForm />, { path: "/kunden/neu", url: "/kunden/neu?rolle=lieferant" });
    const user = userEvent.setup();

    expect(await screen.findByRole("link", { name: "Lieferanten" })).toHaveAttribute("href", "/lieferanten");
    await user.type(screen.getByLabelText("Firmenname *"), "Folien Nord GmbH");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true));
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST")!;
    expect(JSON.parse(post[1]!.body as string)).toMatchObject({ is_customer: false, is_supplier: true });
  });

  it("nimmt beim Anlegen eine erste Bankverbindung mit", async () => {
    const fetchMock = mockApi({ "POST /api/parties": () => [201, { id: "p1" }] });
    renderPage(<PartyForm />, { path: "/kunden/neu" });
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Firmenname *"), "Textil Nord GmbH");
    await user.type(screen.getByLabelText("IBAN"), "DE02 1203 0000 0000 2020 51");
    await user.type(screen.getByLabelText("Kontoinhaber"), "Textil Nord");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    await waitFor(() => expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true));
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST")!;
    expect(JSON.parse(post[1]!.body as string).bank_accounts).toEqual([
      { iban: "DE02 1203 0000 0000 2020 51", bic: null, holder: "Textil Nord", note: null },
    ]);
  });

  it("bearbeitet Bankverbindungen direkt im Formular, Enter speichert nur die Bankverbindung", async () => {
    const fetchMock = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/parties/p1": () => [200, PARTY],
      "POST /api/parties/p1/bank-accounts": () => [201, { id: "b1", iban: "DE02120300000000202051", bic: null, holder: null, note: null }],
    });
    renderPage(<PartyForm />, { path: "/kunden/:id/bearbeiten", url: "/kunden/p1/bearbeiten" });
    const user = userEvent.setup();

    expect(await screen.findByText("Noch keine Bankverbindung.")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /Hinzufügen/ }));
    await user.type(screen.getByLabelText("IBAN *"), "DE02 1203 0000 0000 2020 51{Enter}");

    await waitFor(() => expect(screen.queryByLabelText("IBAN *")).not.toBeInTheDocument());
    const methods = fetchMock.mock.calls.map(([url, init]) => `${init?.method ?? "GET"} ${new URL(String(url), "http://x").pathname}`);
    expect(methods).toContain("POST /api/parties/p1/bank-accounts");
    expect(methods).not.toContain("PATCH /api/parties/p1");
  });
});
