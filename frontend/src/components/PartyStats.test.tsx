import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { modulePartyCards } from "../modules";
import { mockApi, renderPage } from "../test/api";
import { ME } from "../test/data";
import { PartyStatsCard, StatTile, YearBars } from "./PartyStats";

const euro = (v: number) => `${v.toLocaleString("de-DE")} €`;

const Rechnungen = ({ partyId }: { partyId: string }) => (
  <>
    <StatTile label="Offen" value="1.190 €" hint={`Kunde ${partyId}`} to="/rechnungen?offen=1" />
    <StatTile label="Umsatz je Jahr" value="" wide>
      <YearBars
        label="Umsatz netto je Jahr"
        format={euro}
        data={[
          { label: "2025", value: 800 },
          { label: "2026", value: -50, note: "bis heute" },
        ]}
      />
    </StatTile>
  </>
);
const Auftraege = () => <StatTile label="Aktive Aufträge" value={2} />;
const Kaputt = () => {
  throw new Error("kaputt");
};

const STATS = modulePartyCards(
  {
    "./modules/rechnungen/index.tsx": {
      partyStats: [{ key: "zahlen", permission: "rechnungen.read", order: 10, load: async () => Rechnungen }],
      partyCards: [{ key: "liste", permission: "rechnungen.read", load: async () => Auftraege }],
    },
    "./modules/auftraege/index.tsx": {
      partyStats: [{ key: "zahlen", permission: "auftraege.read", load: async () => Auftraege }],
    },
    "./modules/kaputt/index.tsx": {
      partyStats: [{ key: "zahlen", permission: "kaputt.read", load: async () => Kaputt }],
    },
  },
  "partyStats",
);

describe("Karte Kennzahlen", () => {
  it("liest nur partyStats", () => {
    expect(STATS.map((s) => s.key)).toEqual(["rechnungen.zahlen", "auftraege.zahlen", "kaputt.zahlen"]);
  });

  it("zeigt Kacheln aktiver Module mit Recht, Fehler nur in der eigenen Kachel", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    mockApi({
      "GET /api/auth/me": () => [
        200,
        { ...ME, permissions: ["rechnungen.read", "kaputt.read"], modules: ["rechnungen", "auftraege", "kaputt"] },
      ],
    });
    renderPage(<PartyStatsCard partyId="p1" stats={STATS} />);

    const offen = await screen.findByRole("link", { name: /Offen/ });
    expect(offen).toHaveAttribute("href", "/rechnungen?offen=1");
    expect(within(offen).getByText("Kunde p1")).toBeInTheDocument();
    expect(screen.getByText("Kennzahlen nicht verfügbar")).toBeInTheDocument();
    expect(screen.queryByText("Aktive Aufträge")).not.toBeInTheDocument(); // ohne auftraege.read
    // Werte als Tabelle für Screenreader, negative Werte unverändert
    const table = screen.getByRole("table", { name: "Umsatz netto je Jahr" });
    expect(within(table).getByRole("row", { name: "2026 -50 € (bis heute)" })).toBeInTheDocument();
  });

  it("fehlt ganz, wenn kein Modul Kennzahlen liefert", () => {
    mockApi({ "GET /api/auth/me": () => [200, ME] });
    renderPage(<PartyStatsCard partyId="p1" stats={[]} />);
    expect(screen.queryByText("Kennzahlen")).not.toBeInTheDocument();
  });
});

describe("YearBars", () => {
  it("negative Werte als Balken nach unten unter der Nulllinie", () => {
    const data = [
      { label: "Jan", value: 300 },
      { label: "Feb", value: -100 },
      { label: "Mär", value: 0 },
    ];
    render(<YearBars label="Gewinn je Monat" format={euro} data={data} />);
    const [jan, feb, mar] = screen.getAllByTestId("bar");
    // Nulllinie bei 75 % von oben (300 über, 100 unter null)
    expect(jan).toHaveStyle({ top: "0%", height: "75%" });
    expect(jan).toHaveClass("bg-accent/45");
    expect(feb).toHaveStyle({ top: "75%", height: "25%" });
    expect(feb).toHaveClass("bg-warn/45");
    expect(mar).toHaveStyle({ height: "2px" });
    expect(mar).toHaveClass("bg-accent");
    expect(screen.getByRole("cell", { name: "-100 €" })).toBeInTheDocument();
  });

  it("nur positive Werte: Balken ab dem unteren Rand wie bisher", () => {
    render(<YearBars label="Umsatz" format={euro} data={[{ label: "2025", value: 50 }, { label: "2026", value: 100 }]} />);
    const [a, b] = screen.getAllByTestId("bar");
    expect(a).toHaveStyle({ top: "50%", height: "50%" });
    expect(b).toHaveStyle({ top: "0%", height: "100%" });
  });
});
