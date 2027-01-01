import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Company } from "../../api/documents";
import { mockApi, renderPage } from "../../test/api";
import { CompanySettings } from "./CompanySettings";

const EMPTY: Company = {
  company_name: null,
  street: null,
  street2: null,
  postal_code: null,
  city: null,
  country: "DE",
  phone: null,
  fax: null,
  email: null,
  website: null,
  managers: null,
  tax_number: null,
  vat_id: null,
  register_court: null,
  register_number: null,
  bank_holder: null,
  bank_name: null,
  iban: null,
  bic: null,
  small_business: false,
  small_business_note: null,
  has_logo: false,
  default_small_business_note: "Gemäß § 19 UStG wird keine Umsatzsteuer berechnet.",
};

describe("CompanySettings", () => {
  it("sendet leere Felder als null und zeigt Fehler an der IBAN", async () => {
    const sent: Record<string, unknown>[] = [];
    mockApi({
      "GET /api/company": () => [200, EMPTY],
      "PUT /api/company": (body) => {
        sent.push(body as Record<string, unknown>);
        return [422, { detail: [{ loc: ["body", "iban"], msg: "Value error, IBAN ungültig" }] }];
      },
    });
    renderPage(<CompanySettings />);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Firmenname"), "Muster Werbetechnik");
    await user.type(screen.getByLabelText("Ort"), "  ");
    await user.type(screen.getByLabelText("IBAN"), "DE00");
    await user.click(screen.getByLabelText(/Kleinunternehmer/));
    expect(screen.getByLabelText("Hinweis auf Belegen")).toHaveAttribute(
      "placeholder",
      EMPTY.default_small_business_note,
    );
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    expect(await screen.findByText("IBAN ungültig")).toBeInTheDocument();
    expect(screen.getByLabelText("IBAN")).toHaveAttribute("aria-invalid", "true");
    expect(sent[0]).toMatchObject({
      company_name: "Muster Werbetechnik",
      city: null,
      iban: "DE00",
      small_business: true,
      small_business_note: null,
      country: "DE",
    });
    expect(sent[0]).not.toHaveProperty("has_logo");
  });
});
