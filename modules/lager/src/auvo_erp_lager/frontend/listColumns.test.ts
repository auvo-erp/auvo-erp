import { afterEach, describe, expect, it, vi } from "vitest";

import { listColumns } from "./index";

afterEach(() => vi.unstubAllGlobals());

describe("Spalten Bestand und Verfügbar in der Artikelliste", () => {
  it("eine Anfrage für beide Spalten, Summe der Varianten, Markierung, nicht geführt", async () => {
    const fetch = vi.fn(async (_input: RequestInfo | URL) =>
      new Response(
        JSON.stringify({
          a: { tracked: true, stock: "7.000", available: "5.000", low: false, variants: 2 },
          b: { tracked: true, stock: "3.000", available: "-1.000", low: true, variants: 0 },
          c: { tracked: false, stock: "0", available: "0", low: false, variants: 0 },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetch);
    const [bestand, verfuegbar] = listColumns["artikel.items"];
    const stock = await bestand.fetch(["a", "b", "c"]);
    const free = await verfuegbar.fetch(["a", "b", "c"]);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(String(fetch.mock.calls[0][0])).toContain("ids=a&ids=b&ids=c");
    expect(stock.a).toEqual({ text: "7", title: "Summe aus 2 Varianten" });
    expect(free.a.text).toBe("5");
    expect(free.b).toMatchObject({ tone: "warn", title: "Unter Mindestbestand oder negativ" });
    expect(stock.c).toMatchObject({ text: "–", tone: "muted" });
  });
});
