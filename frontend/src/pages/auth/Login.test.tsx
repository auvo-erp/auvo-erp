import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { mockApi, renderPage } from "../../test/api";
import { Login } from "./Login";

const FALSCH = "E-Mail oder Passwort falsch. Nach mehreren Fehlversuchen ist die Anmeldung für einige Minuten gesperrt.";

describe("Login", () => {
  it("zeigt die Meldung der API und leert das Passwort", async () => {
    const fetchMock = mockApi({
      "GET /api/auth/me": () => [401, { detail: "Nicht angemeldet" }],
      "POST /api/auth/login": () => [401, { detail: FALSCH }],
    });
    renderPage(<Login />, { path: "/anmelden" });
    const user = userEvent.setup();

    const button = await screen.findByRole("button", { name: "Anmelden" });
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText("E-Mail"), "  chef@example.com ");
    await user.type(screen.getByLabelText("Passwort"), "falsch");
    await user.click(screen.getByLabelText("Angemeldet bleiben (14 Tage)"));
    await user.click(button);

    expect(await screen.findByText(FALSCH)).toBeInTheDocument();
    expect(screen.getByLabelText("Passwort")).toHaveValue("");
    const login = fetchMock.mock.calls.find(([url]) => url === "/api/auth/login")!;
    expect(JSON.parse(login[1]!.body as string)).toEqual({
      email: "chef@example.com",
      password: "falsch",
      remember: true,
    });
  });

  it("leitet zur Code-Eingabe, wenn der zweite Faktor fehlt", async () => {
    let loggedIn = false;
    mockApi({
      "GET /api/auth/me": () => (loggedIn ? [200, { mfa: { state: "pending" } }] : [401, { detail: "Nicht angemeldet" }]),
      "POST /api/auth/login": () => {
        loggedIn = true;
        return [200, { status: "mfa_required" }];
      },
    });
    const { router } = renderPage(<Login />, { path: "/anmelden" });
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("E-Mail"), "chef@example.com");
    await user.type(screen.getByLabelText("Passwort"), "richtig");
    await user.click(screen.getByRole("button", { name: "Anmelden" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/anmelden/code"));
  });

  it("trägt den Zugang zu den Beispieldaten ein", async () => {
    mockApi({
      "GET /api/auth/me": () => [401, { detail: "Nicht angemeldet" }],
      "GET /api/health": () => [
        200,
        {
          status: "ok",
          version: "1",
          database: "ok",
          demo: { email: "demo@example.com", password: "Beispiel-Tischlerei" },
        },
      ],
    });
    renderPage(<Login />, { path: "/anmelden" });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Zugang eintragen" }));
    expect(screen.getByLabelText("E-Mail")).toHaveValue("demo@example.com");
    expect(screen.getByLabelText("Passwort")).toHaveValue("Beispiel-Tischlerei");
    expect(screen.getByRole("button", { name: "Anmelden" })).toBeEnabled();
  });
});
