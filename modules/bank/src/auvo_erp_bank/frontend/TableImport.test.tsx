import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ImportResult, TablePreview, TableResult } from "./api";
import { ImportCard } from "./ImportCard";

const PREVIEW_RESULT: TableResult = {
  rows: 2,
  date_from: "2026-12-01",
  date_to: "2026-12-02",
  incoming: "100.00",
  outgoing: "-80.00",
  pending: 1,
  failed: 0,
  ignored: 0,
  problems: [],
  more_problems: 0,
  balance_check: null,
  sample: [{ booking_date: "2026-12-01", amount: "100.00", counterparty_name: "Müller", remittance: "RE 1" }],
};
const PREVIEW: TablePreview = {
  recognized: false,
  account_id: null,
  layout: { header: 1, mapping: { 0: "date", 1: "amount" }, flip: false },
  remembered: false,
  first_lines: ["Zeile 1: Konto", "Zeile 2: Tag | Betrag | Text"],
  columns: [
    { index: 0, header: "Tag", samples: ["01.12.2026"] },
    { index: 1, header: "Betrag", samples: ["100,00"] },
    { index: 2, header: "Text", samples: ["RE 1"] },
  ],
  targets: [
    { key: "date", label: "Buchungstag", repeat: false },
    { key: "amount", label: "Betrag (mit Vorzeichen)", repeat: false },
    { key: "purpose", label: "Verwendungszweck", repeat: true },
  ],
  problem: null,
  result: PREVIEW_RESULT,
};
const DONE: Partial<ImportResult> = {
  account_id: "a1",
  account_name: "Geschäftskonto",
  entries: 2,
  business: 2,
  private: [],
  balance: null,
};

function show(answer: (sent: { account_id: string | null; layout: unknown }) => TablePreview) {
  const posts: { path: string; data: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), "http://localhost").pathname;
      let body: unknown = {};
      if (init?.method === "POST") {
        const data = JSON.parse(String((init.body as FormData).get("data") ?? "{}"));
        posts.push({ path, data });
        body = path.endsWith("/preview") ? answer(data) : DONE;
      } else if (path.endsWith("/accounts")) {
        body = [{ id: "a1", name: "Geschäftskonto", kind: "bank", iban: "DE89 3704", archived: false }];
      }
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ImportCard />
    </QueryClientProvider>,
  );
  return posts;
}

async function choose(name = "umsatz.csv") {
  const user = userEvent.setup();
  await user.upload(screen.getByLabelText("Datei"), new File(["Tag;Betrag"], name));
  await user.click(screen.getByRole("button", { name: "Einlesen" }));
  return user;
}

afterEach(() => vi.unstubAllGlobals());

describe("Umsatzliste einer beliebigen Bank", () => {
  it("lässt Konto und Spalten zuordnen und liest dann ein", async () => {
    const posts = show((d) => ({ ...PREVIEW, account_id: d.account_id, layout: (d.layout as TablePreview["layout"]) ?? PREVIEW.layout }));
    const user = await choose();
    const go = await screen.findByRole("button", { name: "2 Buchungen einlesen" });
    expect(go).toBeDisabled(); // noch kein Konto
    await user.selectOptions(screen.getByLabelText("Konto"), await screen.findByRole("option", { name: /Geschäftskonto/ }));
    await waitFor(() => expect(go).toBeEnabled());
    await user.selectOptions(screen.getByLabelText("Bedeutung von Text"), "Verwendungszweck");
    await waitFor(() => expect(posts).toHaveLength(3));
    expect(posts[2].data).toMatchObject({ account_id: "a1", layout: { header: 1, mapping: { 0: "date", 1: "amount", 2: "purpose" } } });
    await waitFor(() => expect(go).toBeEnabled());
    await user.click(go);
    expect(await screen.findByText(/2 neue geschäftliche Buchungen/)).toBeInTheDocument();
    expect(posts[3].path).toBe("/api/bank/imports/table");
    expect(screen.queryByText("Umsatzliste zuordnen")).not.toBeInTheDocument();
  });

  it("verlangt bei Unstimmigkeiten eine Bestätigung", async () => {
    show(() => ({ ...PREVIEW, account_id: "a1", remembered: true, result: { ...PREVIEW_RESULT, balance_check: "flipped", problems: ["Zeile 4: Betrag fehlt"] } }));
    const user = await choose();
    expect(await screen.findByText(/Die Vorzeichen sind vertauscht/)).toBeInTheDocument();
    expect(screen.getByText("Zeile 4: Betrag fehlt")).toBeInTheDocument();
    const go = screen.getByRole("button", { name: "2 Buchungen einlesen" });
    expect(go).toBeDisabled();
    await user.click(screen.getByLabelText("Geprüft, trotzdem einlesen"));
    expect(go).toBeEnabled();
  });

  it("liest mit gemerkter Zuordnung ohne Rückfrage", async () => {
    const posts = show(() => ({ ...PREVIEW, account_id: "a1", remembered: true }));
    await choose();
    expect(await screen.findByText(/2 neue geschäftliche Buchungen/)).toBeInTheDocument();
    expect(posts.map((p) => p.path)).toEqual(["/api/bank/imports/preview", "/api/bank/imports/table"]);
  });

  it("fragt nach, wenn das Konto nur vermutet ist", async () => {
    const posts = show(() => ({ ...PREVIEW, account_id: "a1", remembered: true, guessed: true }));
    await choose();
    expect(await screen.findByText(/ob das Konto stimmt/)).toBeInTheDocument();
    expect(posts).toHaveLength(1);
  });

  it("schickt erkannte Formate auf den bisherigen Weg", async () => {
    const posts = show(() => ({ ...PREVIEW, recognized: true, layout: null, result: null }));
    await choose("paypal.csv");
    await waitFor(() => expect(posts.map((p) => p.path)).toEqual(["/api/bank/imports/preview", "/api/bank/imports"]));
  });
});
