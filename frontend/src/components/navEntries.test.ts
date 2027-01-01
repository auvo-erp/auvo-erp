import { Puzzle } from "lucide-react";
import { describe, expect, it } from "vitest";

import { activeEntry, type NavEntry } from "./navEntries";

const entries: NavEntry[] = [
  { to: "/artikel", label: "Artikel", icon: Puzzle },
  { to: "/artikel/leistungen", label: "Dienstleistungen", icon: Puzzle },
];

describe("aktiver Menüeintrag", () => {
  it("markiert bei einer Dienstleistung „Dienstleistungen“ statt „Artikel“", () => {
    expect(activeEntry(entries, "/artikel/leistungen/123")?.label).toBe("Dienstleistungen");
    expect(activeEntry(entries, "/artikel/leistungen")?.label).toBe("Dienstleistungen");
  });

  it("markiert bei einem Produkt weiter „Artikel“", () => {
    expect(activeEntry(entries, "/artikel/123")?.label).toBe("Artikel");
    expect(activeEntry(entries, "/artikel")?.label).toBe("Artikel");
  });
});
