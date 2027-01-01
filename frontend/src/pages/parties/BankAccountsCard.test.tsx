import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatIban } from "../../api/parties";
import { mockApi, renderPage } from "../../test/api";
import { ME, PARTY } from "../../test/data";
import { BankAccountsCard } from "./BankAccountsCard";

describe("BankAccountsCard", () => {
  it("formatiert die IBAN in Vierergruppen", () => {
    expect(formatIban("de02120300000000202051")).toBe("DE02 1203 0000 0000 2020 51");
  });

  it("legt eine Bankverbindung an und zeigt Fehler am Feld", async () => {
    let attempts = 0;
    const fetch = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "POST /api/parties/p1/bank-accounts": () =>
        ++attempts === 1
          ? [422, { detail: [{ loc: ["body", "iban"], msg: "Value error, IBAN ist ungültig (Prüfziffer oder Länge)" }] }]
          : [201, { id: "b1", iban: "DE02120300000000202051", bic: null, holder: null, note: null }],
    });
    renderPage(<BankAccountsCard party={PARTY} />);
    const user = userEvent.setup();

    expect(screen.getByText("Noch keine Bankverbindung.")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /Hinzufügen/ }));
    await user.type(screen.getByLabelText("IBAN *"), "DE00 1203");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("IBAN ist ungültig (Prüfziffer oder Länge)")).toBeInTheDocument();

    await user.clear(screen.getByLabelText("IBAN *"));
    await user.type(screen.getByLabelText("IBAN *"), "DE02 1203 0000 0000 2020 51");
    await user.type(screen.getByLabelText("Kontoinhaber"), "Brandt");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(screen.queryByLabelText("IBAN *")).not.toBeInTheDocument());
    const post = fetch.mock.calls.filter(([, init]) => init?.method === "POST").at(-1);
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({
      iban: "DE02 1203 0000 0000 2020 51",
      bic: null,
      holder: "Brandt",
      note: null,
    });
  });
});
