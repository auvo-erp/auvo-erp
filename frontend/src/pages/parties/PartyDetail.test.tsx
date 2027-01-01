import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Party } from "../../api/parties";
import { mockApi, renderPage } from "../../test/api";
import { ME, PARTY } from "../../test/data";
import { AddressesCard } from "./AddressesCard";
import { PartyDetail } from "./PartyDetail";

const WITH_ADDRESS: Party = {
  ...PARTY,
  invoice_email: "rechnung@example.com",
  addresses: [
    {
      id: "a1",
      kind: "billing",
      street: "Hafenstraße 1",
      street2: null,
      postal_code: "20457",
      city: "Hamburg",
      country: "DE",
      is_default: true,
    },
  ],
};

describe("PartyDetail", () => {
  it("zeigt Tabs, Rechnungs-E-Mail und den Verlauf erst im eigenen Tab", async () => {
    const fetch = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/parties/p1": () => [200, WITH_ADDRESS],
      "GET /api/audit": () => [200, { items: [], total: 0 }],
    });
    const { router } = renderPage(<PartyDetail />, { path: "/kunden/:id", url: "/kunden/p1" });
    const user = userEvent.setup();

    expect(await screen.findByText("rechnung@example.com")).toBeInTheDocument();
    const tabs = screen.getByRole("navigation", { name: "Bereiche der Kundenakte" });
    // ohne aktive Module kein Tab „Belege“
    expect(within(tabs).getAllByRole("link").map((l) => l.textContent)).toEqual([
      "Übersicht",
      "Schriftverkehr",
      "Verlauf",
    ]);
    expect(within(tabs).getByRole("link", { name: "Übersicht" })).toHaveAttribute("aria-current", "page");
    const auditCalls = () => fetch.mock.calls.filter(([url]) => String(url).startsWith("/api/audit"));
    expect(auditCalls()).toHaveLength(0); // Verlauf wird erst beim Öffnen geladen

    await user.click(within(tabs).getByRole("link", { name: "Verlauf" }));
    expect(router.state.location.search).toBe("?tab=history");
    await waitFor(() => expect(auditCalls()).toHaveLength(1));
    expect(screen.queryByText("Hafenstraße 1")).not.toBeInTheDocument();
  });

  it("blendet den Verlauf ohne Recht aus", async () => {
    mockApi({
      "GET /api/auth/me": () => [200, { ...ME, permissions: ["parties.read"] }],
      "GET /api/parties/p1": () => [200, PARTY],
    });
    renderPage(<PartyDetail />, { path: "/kunden/:id", url: "/kunden/p1?tab=history" });
    const tabs = await screen.findByRole("navigation", { name: "Bereiche der Kundenakte" });
    await waitFor(() => expect(within(tabs).queryByRole("link", { name: "Verlauf" })).not.toBeInTheDocument());
    // unbekannter oder verbotener Tab: Übersicht
    expect(within(tabs).getByRole("link", { name: "Übersicht" })).toHaveAttribute("aria-current", "page");
  });
});

describe("Prüfung der USt-IdNr.", () => {
  const AT: Party = { ...PARTY, vat_id: "ATU12345678", vat_check: null };

  it("fragt vor dem Übertragen und zeigt das Ergebnis", async () => {
    let party = AT;
    const fetch = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/parties/p1": () => [200, party],
      "POST /api/parties/p1/vat-checks": () => {
        party = {
          ...AT,
          vat_check: {
            id: "v1", vat_id: "ATU12345678", valid: true, status: "evatr-0000", message: "gültig",
            company_name: "Brandt", street: null, postal_code: null, city: "Wien",
            name_result: "A", street_result: "C", postal_code_result: null, city_result: "B",
            checked_at: "2027-01-05T10:00:00Z",
          },
        };
        return [201, party.vat_check];
      },
    });
    renderPage(<PartyDetail />, { path: "/kunden/:id", url: "/kunden/p1" });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Jetzt prüfen" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Name und Rechnungsadresse");
    const posts = () => fetch.mock.calls.filter(([, init]) => init?.method === "POST");
    expect(posts()).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "Prüfen" }));
    expect(await screen.findByText("USt-IdNr. gültig")).toBeInTheDocument();
    expect(screen.getByText("Name: stimmt")).toBeInTheDocument();
    expect(screen.getByText("Ort: stimmt nicht")).toBeInTheDocument();
    expect(screen.queryByText(/^Straße:/)).not.toBeInTheDocument();
  });

  it("gibt es nicht für deutsche Nummern", async () => {
    mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/parties/p1": () => [200, { ...PARTY, vat_id: "DE123456789" }],
    });
    renderPage(<PartyDetail />, { path: "/kunden/:id", url: "/kunden/p1" });
    await screen.findByText("DE123456789");
    expect(screen.queryByRole("button", { name: "Jetzt prüfen" })).not.toBeInTheDocument();
  });
});

describe("AddressesCard", () => {
  it("bearbeitet eine Adresse und zeigt Fehler am Feld", async () => {
    let attempts = 0;
    const fetch = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "PATCH /api/parties/p1/addresses/a1": () =>
        ++attempts === 1
          ? [422, { detail: [{ loc: ["body", "postal_code"], msg: "Value error, Deutsche Postleitzahl muss fünfstellig sein" }] }]
          : [200, WITH_ADDRESS.addresses[0]],
    });
    renderPage(<AddressesCard party={WITH_ADDRESS} />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Adresse bearbeiten" }));
    const form = screen.getByRole("form", { name: "Adresse bearbeiten" });
    expect(within(form).getByLabelText("Straße und Hausnummer *")).toHaveValue("Hafenstraße 1");
    await user.clear(within(form).getByLabelText("PLZ *"));
    await user.type(within(form).getByLabelText("PLZ *"), "2045");
    await user.click(within(form).getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Deutsche Postleitzahl muss fünfstellig sein")).toBeInTheDocument();

    await user.clear(within(form).getByLabelText("PLZ *"));
    await user.type(within(form).getByLabelText("PLZ *"), "20459");
    await user.click(within(form).getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Adresse bearbeiten" })).not.toBeInTheDocument());
    const patch = fetch.mock.calls.filter(([, init]) => init?.method === "PATCH").at(-1);
    expect(JSON.parse(String(patch?.[1]?.body))).toEqual({
      kind: "billing",
      street: "Hafenstraße 1",
      street2: null,
      postal_code: "20459",
      city: "Hamburg",
      country: "DE",
    });
  });
});
