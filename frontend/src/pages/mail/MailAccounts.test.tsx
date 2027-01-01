import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { mockApi, renderPage } from "../../test/api";
import { MailAccounts } from "./MailAccounts";

const ACCOUNT = {
  id: "a1",
  purpose: "system",
  host: "mail.example.com",
  port: 587,
  security: "starttls",
  username: "post",
  has_password: true,
  from_name: "Beispiel",
  from_address: "post@example.com",
  reply_to: null,
  signature: null,
  is_active: true,
};

describe("MailAccounts", () => {
  it("fragt bei geändertem Server nach dem Passwort und schickt es mit", async () => {
    let sent: Record<string, unknown> | null = null;
    mockApi({
      "GET /api/mail/accounts": () => [200, [ACCOUNT]],
      "GET /api/mail/purposes": () => [200, [{ key: "system", label: "System" }]],
      "PATCH /api/mail/accounts/a1": (body: unknown) => {
        sent = body as Record<string, unknown>;
        return [200, ACCOUNT];
      },
    });
    renderPage(<MailAccounts />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /bearbeiten/i }));
    expect(screen.queryByLabelText("Passwort")).not.toBeInTheDocument();
    const host = screen.getByLabelText("Server *");
    await user.clear(host);
    await user.type(host, "neu.example.com");
    await user.type(screen.getByLabelText("Passwort"), "neu");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(sent).toMatchObject({ host: "neu.example.com", password: "neu" }));
  });
});
