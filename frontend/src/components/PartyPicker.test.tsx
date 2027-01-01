import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import type { PartyListItem } from "../api/parties";
import { mockApi, renderPage } from "../test/api";
import { type PartyChoice, PartyPicker } from "./PartyPicker";

const HIT = (id: string, name: string): PartyListItem => ({
  id,
  number: `10${id}`,
  kind: "company",
  display_name: name,
  is_customer: false,
  is_supplier: true,
  is_prospect: false,
  email: null,
  phone: null,
  city: "Kiel",
  primary_contact: null,
  archived: false,
});

function Probe() {
  const [party, setParty] = useState<PartyChoice | null>(null);
  return <PartyPicker label="Lieferant" only="supplier" value={party} onChange={setParty} />;
}

describe("Partnerauswahl", () => {
  it("sucht nach Rolle, wählt per Tastatur und lässt wechseln", async () => {
    const fetch = mockApi({
      "GET /api/parties": () => [200, { items: [HIT("1", "Textil Nord"), HIT("2", "Textil Süd")], total: 2, limit: 8, offset: 0 }],
    });
    const user = userEvent.setup();
    renderPage(<Probe />);
    const box = screen.getByRole("combobox", { name: "Lieferant" });
    await user.type(box, "Textil");
    expect(await screen.findByRole("option", { name: /Textil Nord/ })).toHaveAttribute("aria-selected", "true");
    expect(String(fetch.mock.calls.at(-1)?.[0])).toContain("role=supplier");
    await user.keyboard("{ArrowDown}{Enter}");
    expect(screen.getByRole("link", { name: /Textil Süd/ })).toHaveAttribute("href", "/kunden/2");
    await user.click(screen.getByRole("button", { name: "Auswahl ändern: Lieferant" }));
    expect(screen.getByRole("combobox", { name: "Lieferant" })).toHaveValue("");
  });
});
