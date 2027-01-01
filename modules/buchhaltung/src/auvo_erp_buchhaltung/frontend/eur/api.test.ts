import { describe, expect, it } from "vitest";

import { periodQuery, reportFilename, reportUrl } from "./api";

describe("EÜR-Zeitraum", () => {
  it("lässt leere Daten weg", () => {
    expect(periodQuery({ year: 2026 })).toBe("?year=2026");
    expect(periodQuery({ year: 2026, date_from: "", date_to: "2026-06-30" }, { line: 15 })).toBe("?year=2026&date_to=2026-06-30&line=15");
  });

  it("baut Adressen und Dateinamen für die Downloads", () => {
    expect(reportUrl({ year: 2026 }, "pdf")).toBe("/api/buchhaltung/eur/report.pdf?year=2026");
    expect(reportUrl({ year: 2026 }, "flows")).toBe("/api/buchhaltung/eur/report.csv?year=2026&kind=flows");
    expect(reportFilename({ year: 2026 }, "lines")).toBe("EUeR-2026-zeilen.csv");
    expect(reportFilename({ year: 2026, date_to: "2026-06-30" }, "pdf")).toBe("EUeR-2026-2026-01-01-bis-2026-06-30.pdf");
  });
});
