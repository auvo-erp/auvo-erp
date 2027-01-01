import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { modulePartyCards } from "../modules";
import { mockApi, renderPage } from "../test/api";
import { ME } from "../test/data";
import { ModulePartyCards } from "./ModulePartyCards";

const Rechnungen = ({ partyId }: { partyId: string }) => <p>Rechnungen von {partyId}</p>;
const Angebote = () => <p>Angebote</p>;
const Kaputt = () => {
  throw new Error("kaputt");
};

const CARDS = modulePartyCards({
  "./modules/angebote/index.tsx": {
    partyCards: [{ key: "liste", permission: "angebote.read", order: 20, load: async () => Angebote }],
  },
  "./modules/rechnungen/index.tsx": {
    partyCards: [
      { key: "liste", permission: "rechnungen.read", order: 10, load: async () => Rechnungen },
      { key: "kaputt", permission: "rechnungen.read", load: async () => Kaputt },
    ],
  },
  "./modules/aus/index.tsx": { partyCards: [{ key: "x", permission: "aus.read", load: async () => Angebote }] },
});

describe("Karten der Module in der Kundenakte", () => {
  it("sortiert nach order und Schlüssel", () => {
    expect(CARDS.map((c) => c.key)).toEqual(["rechnungen.liste", "angebote.liste", "aus.x", "rechnungen.kaputt"]);
  });

  it("zeigt nur aktive Module mit Recht, Fehler bleiben in der Karte", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {}); // React meldet den abgefangenen Fehler
    mockApi({
      "GET /api/auth/me": () => [200, { ...ME, permissions: ["rechnungen.read", "parties.read"], modules: ["rechnungen", "angebote"] }],
    });
    renderPage(<ModulePartyCards partyId="p1" cards={CARDS} />);

    expect(await screen.findByText("Rechnungen von p1")).toBeInTheDocument();
    expect(await screen.findByText("Diese Karte konnte nicht angezeigt werden: kaputt")).toBeInTheDocument();
    expect(screen.queryByText("Angebote")).not.toBeInTheDocument(); // ohne Recht angebote.read
  });
});
