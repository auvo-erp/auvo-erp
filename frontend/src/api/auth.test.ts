import { describe, expect, it } from "vitest";

import { can, grants, type Me } from "./auth";

describe("Rechte und Muster", () => {
  it("prüft wie das Backend", () => {
    expect(grants("*", "parties.read")).toBe(true);
    expect(grants("parties.read", "parties.read")).toBe(true);
    expect(grants("parties.*", "parties.write")).toBe(true);
    expect(grants("rechnungen.erechnung.*", "rechnungen.erechnung.read")).toBe(true);
    expect(grants("rechnungen.erechnung.*", "rechnungen.read")).toBe(false);
    expect(grants("*.read", "eingangsrechnungen.import.read")).toBe(true);
    expect(grants("*.read", "parties.write")).toBe(false);
    expect(grants("parties.*", "partiesx.read")).toBe(false);
  });

  it("ohne Anmeldung nichts", () => {
    expect(can(null, "parties.read")).toBe(false);
    expect(can({ permissions: ["eingangsrechnungen.import.*"] } as unknown as Me, "eingangsrechnungen.import.write")).toBe(true);
  });
});
