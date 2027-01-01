import { describe, expect, it } from "vitest";

import { statusLabel } from "./api";
import { splitAddresses } from "./SendCard";

// Rechenregeln und Positionseditor testet der Kern (src/lines in @auvo/core)

describe("Angebote", () => {
  it("zeigt den Status, offene nach Ablauf als „Abgelaufen“", () => {
    expect(statusLabel({ status: "open", expired: true })).toBe("Abgelaufen");
    expect(statusLabel({ status: "open", expired: false })).toBe("Offen");
    expect(statusLabel({ status: "accepted", expired: false })).toBe("Angenommen");
  });

  it("trennt Mailadressen", () => {
    expect(splitAddresses("a@example.com, b@example.com;c@example.com ")).toEqual(["a@example.com", "b@example.com", "c@example.com"]);
    expect(splitAddresses("  ")).toEqual([]);
  });
});
