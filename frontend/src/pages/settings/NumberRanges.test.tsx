import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { NumberRange } from "../../api/settings";
import { mockApi, renderPage } from "../../test/api";
import { NumberRanges } from "./NumberRanges";

const PARTY: NumberRange = {
  key: "party",
  label: "Kundennummern",
  format: "{nr}",
  next_value: 10001,
  preview: "10001",
  used: false,
};

describe("NumberRanges", () => {
  it("sendet nur Geändertes und zeigt danach die neue Vorschau", async () => {
    let current = PARTY;
    const sent: unknown[] = [];
    mockApi({
      "GET /api/number-ranges": () => [200, [current]],
      "PATCH /api/number-ranges/party": (body) => {
        sent.push(body);
        current = { ...current, format: "K{nr:06}", preview: "K010001" };
        return [200, current];
      },
    });
    renderPage(<NumberRanges />);
    const user = userEvent.setup();

    const format = await screen.findByLabelText("Format");
    expect(screen.getByRole("button", { name: "Speichern" })).toBeDisabled();
    await user.clear(format);
    await user.type(format, "K{{nr:06}");
    await user.click(screen.getByRole("button", { name: "Speichern" }));

    expect(await screen.findByText("Nächste Nummer: K010001")).toBeInTheDocument();
    expect(sent).toEqual([{ format: "K{nr:06}" }]);
  });

  it("sperrt den Zähler, wenn schon Nummern vergeben wurden, und zeigt Formatfehler am Feld", async () => {
    mockApi({
      "GET /api/number-ranges": () => [200, [{ ...PARTY, used: true }]],
      "PATCH /api/number-ranges/party": () => [
        422,
        { detail: [{ loc: ["body", "format"], msg: "Das Format braucht genau einmal {nr}" }] },
      ],
    });
    renderPage(<NumberRanges />);
    const user = userEvent.setup();

    expect(await screen.findByLabelText("Nächster Zähler")).toBeDisabled();
    await user.clear(screen.getByLabelText("Format"));
    await user.type(screen.getByLabelText("Format"), "K");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(screen.getByLabelText("Format")).toHaveAttribute("aria-invalid", "true"));
    expect(screen.getByText("Das Format braucht genau einmal {nr}")).toBeInTheDocument();
  });
});
