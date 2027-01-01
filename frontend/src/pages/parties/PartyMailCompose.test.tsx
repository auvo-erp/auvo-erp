import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { MailOptions } from "../../api/partyMail";
import { mockApi, renderPage } from "../../test/api";
import { LETTER, PARTY } from "../../test/data";
import { PartyMailCompose } from "./PartyMailCompose";

const OPTIONS: MailOptions = {
  recipients: [
    { email: "info@brandt.example.com", label: "Brandt Logistik GmbH", contact_id: null },
    { email: "jana@brandt.example.com", label: "Jana Brandt", contact_id: "c1" },
  ],
  accounts: [
    { purpose: "invoice", label: "Rechnungen", from_address: "rechnung@example.com" },
    { purpose: "general", label: "Allgemein", from_address: "info@example.com" },
  ],
  templates: [],
  my_email: "admin@example.com",
  max_attachments_mb: 20,
};

describe("PartyMailCompose", () => {
  it("belegt Empfänger, Ansprechpartner und Konto vor", async () => {
    mockApi({
      "GET /api/parties/p1": () => [200, PARTY],
      "GET /api/parties/p1/mail-options": () => [200, OPTIONS],
    });
    renderPage(<PartyMailCompose />, { path: "/kunden/:id/mail", url: "/kunden/p1/mail" });

    // erster Empfänger mit Ansprechpartner, nicht die Firmenadresse
    expect(await screen.findByLabelText("Jana Brandt <jana@brandt.example.com>")).toBeChecked();
    expect(screen.getByLabelText("Brandt Logistik GmbH <info@brandt.example.com>")).not.toBeChecked();
    expect(screen.getByLabelText("Ansprechpartner")).toHaveValue("c1");
    expect(screen.getByLabelText("Senden über")).toHaveValue("general");
    expect(screen.getByLabelText("Blindkopie an mich (admin@example.com)")).toBeChecked();
  });
});

describe("PartyMailCompose mit Brief", () => {
  it("hängt den Brief an und übernimmt Betreff und Ansprechpartner", async () => {
    mockApi({
      "GET /api/parties/p1": () => [200, { ...PARTY, contacts: [...PARTY.contacts, { ...PARTY.contacts[0], id: "c2", first_name: "Olaf", last_name: "Peters", email: "olaf@brandt.example.com", is_primary: false }] }],
      "GET /api/parties/p1/mail-options": () => [
        200,
        { ...OPTIONS, recipients: [...OPTIONS.recipients, { email: "olaf@brandt.example.com", label: "Olaf Peters", contact_id: "c2" }] },
      ],
      "GET /api/parties/p1/letters": () => [200, [{ ...LETTER, contact_id: "c2" }]],
      "GET /api/parties/p1/letters/l1/pdf": () => [200, "PDF"],
    });
    renderPage(<PartyMailCompose />, { path: "/kunden/:id/mail", url: "/kunden/p1/mail?brief=l1" });

    expect(await screen.findByRole("button", { name: `Anhang ${LETTER.filename} entfernen` })).toBeInTheDocument();
    expect(screen.getByLabelText(/^Betreff/)).toHaveValue(LETTER.subject);
    expect(screen.getByLabelText("Olaf Peters <olaf@brandt.example.com>")).toBeChecked();
    expect(screen.getByLabelText("Jana Brandt <jana@brandt.example.com>")).not.toBeChecked();
    expect(screen.getByLabelText("Ansprechpartner")).toHaveValue("c2");
  });

  it("meldet einen unbekannten Brief", async () => {
    mockApi({
      "GET /api/parties/p1": () => [200, PARTY],
      "GET /api/parties/p1/mail-options": () => [200, OPTIONS],
      "GET /api/parties/p1/letters": () => [200, []],
    });
    renderPage(<PartyMailCompose />, { path: "/kunden/:id/mail", url: "/kunden/p1/mail?brief=weg" });
    expect(await screen.findByText("Brief nicht gefunden")).toBeInTheDocument();
  });
});
