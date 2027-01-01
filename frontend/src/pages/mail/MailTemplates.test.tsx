import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { MailTemplate } from "../../api/mail";
import { mockApi, renderPage } from "../../test/api";
import { MailTemplates } from "./MailTemplates";

const TEMPLATE: MailTemplate = {
  key: "invite",
  label: "Einladung",
  description: "Neuer Benutzer",
  purpose: "system",
  kind: "internal",
  subject: "Eigener Betreff",
  body: "Eigener Text",
  customized: true,
  default_subject: "Einladung zu AuVo ERP",
  default_body: "Standardtext",
  variables: { name: "Name des Benutzers" },
};

describe("MailTemplates", () => {
  it("übernimmt beim Zurücksetzen den Standardtext in die Eingaben", async () => {
    const standard: MailTemplate = { ...TEMPLATE, subject: "Einladung zu AuVo ERP", body: "Standardtext", customized: false };
    let current = TEMPLATE;
    mockApi({
      "GET /api/mail/templates": () => [200, [current]],
      "DELETE /api/mail/templates/invite": () => {
        current = standard;
        return [200, standard];
      },
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderPage(<MailTemplates />);
    const user = userEvent.setup();

    expect(await screen.findByLabelText("Betreff")).toHaveValue("Eigener Betreff");
    await user.click(screen.getByRole("button", { name: "Standard" }));
    await waitFor(() => expect(screen.getByLabelText("Betreff")).toHaveValue("Einladung zu AuVo ERP"));
    expect(screen.getByLabelText("Text")).toHaveValue("Standardtext");
  });
});
