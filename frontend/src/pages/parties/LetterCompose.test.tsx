import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { type LetterTemplate, today } from "../../api/letters";
import { mockApi, renderPage } from "../../test/api";
import { LETTER, ME, PARTY } from "../../test/data";
import { LetterCompose } from "./LetterCompose";

const TEMPLATE: LetterTemplate = {
  id: "t1",
  name: "Preisänderung",
  subject: "Preisänderung {{ firma }}",
  body: "{{ anrede }}",
  archived_at: null,
};

describe("LetterCompose", () => {
  it("heute als Datum in Ortszeit", () => {
    expect(today(new Date(2026, 0, 5, 23, 30))).toBe("2026-01-05");
  });

  it("füllt Betreff und Text aus der Vorlage und legt den Brief an", async () => {
    let created: unknown = null;
    mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/parties/p1": () => [200, PARTY],
      "GET /api/letter-templates": () => [200, [TEMPLATE]],
      "POST /api/parties/p1/letters/render": (body) => {
        expect(body).toEqual({ template_id: "t1", contact_id: "c1" });
        return [200, { subject: "Preisänderung Brandt Logistik GmbH", body: "die Preise ändern sich." }];
      },
      "POST /api/parties/p1/letters": (body) => {
        created = body;
        return [201, LETTER];
      },
    });
    const { router } = renderPage(<LetterCompose />, { path: "/kunden/:id/brief", url: "/kunden/p1/brief" });
    const user = userEvent.setup();

    expect(await screen.findByLabelText("Ansprechpartner")).toHaveValue("c1"); // Hauptansprechpartner
    expect(screen.getByLabelText("Datum *")).toHaveValue(today());
    const create = screen.getByRole("button", { name: /Brief erstellen/ });
    expect(create).toBeDisabled();

    await screen.findByRole("option", { name: "Preisänderung" });
    await user.selectOptions(screen.getByLabelText("Vorlage"), "t1");
    await waitFor(() => expect(screen.getByLabelText("Betreff *")).toHaveValue("Preisänderung Brandt Logistik GmbH"));
    expect(screen.getByLabelText(/^Text \*/)).toHaveValue("die Preise ändern sich.");

    await user.click(create);
    await waitFor(() => expect(router.state.location.pathname).toBe("/kunden/p1"));
    expect(created).toEqual({
      contact_id: "c1",
      letter_date: today(),
      subject: "Preisänderung Brandt Logistik GmbH",
      body: "die Preise ändern sich.",
    });
  });
});
