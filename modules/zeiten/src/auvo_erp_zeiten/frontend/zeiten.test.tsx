import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";

import type { Entry, OrderTimes } from "./api";
import { byDay } from "./EntryList";
import { HeaderTimer } from "./HeaderTimer";
import { OrderTab } from "./OrderTab";
import { ResultCard } from "./ResultCard";
import { clock, formatMinutes, parseDuration, range, today } from "./time";
import { TimesPage } from "./TimesPage";

function entry(id: string, values: Partial<Entry> = {}): Entry {
  return {
    id,
    day: today(),
    started_at: null,
    minutes: 90,
    activity_id: "a1",
    activity: "Montage",
    note: null,
    party_id: null,
    party_name: null,
    order_id: null,
    order_number: null,
    order_subject: null,
    user_name: "Admin",
    own: true,
    ...values,
  };
}

const TIMES: OrderTimes = {
  gross: true,
  value: "300.00",
  minutes: 120,
  planned: 90,
  material: "80.00",
  material_estimated: true,
  missing_prices: 0,
  labor: "100.00",
  rest: "220.00",
  profit: "120.00",
  per_hour: "110.00",
  hourly_rate: "50.00",
  activities: [{ id: "a1", name: "Montage", minutes: 120 }],
};

type Setup = { running?: Entry | null; entries?: Entry[]; times?: Partial<OrderTimes>; permissions?: string[] };

function show(element: ReactNode, { running = null, entries = [], times = {}, permissions = ["*"] }: Setup = {}) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://localhost").pathname;
    let body: unknown = [];
    if (path === "/api/auth/me") body = { permissions, modules: ["zeiten", "auftraege"], mfa: { state: "ok" } };
    else if (init?.method && init.method !== "GET") body = entry("neu");
    else if (path === "/api/zeiten/timer") body = { now: new Date().toISOString(), entry: running };
    else if (path === "/api/zeiten/activities")
      body = [
        { id: "a1", name: "Montage", active: true },
        { id: "a2", name: "Altes", active: false },
      ];
    else if (path === "/api/zeiten/entries")
      body = { total: entries.length, minutes: entries.reduce((s, e) => s + (e.minutes ?? 0), 0), entries };
    else if (path === "/api/zeiten/order-choices")
      body = [{ id: "o1", number: "AU1", subject: "Transporter", party_id: "p1", party_name: "Muster GmbH", status: "confirmed" }];
    else if (path.startsWith("/api/zeiten/orders/")) body = { ...TIMES, ...times };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={createMemoryRouter([{ path: "/", element }])} />
    </QueryClientProvider>,
  );
  return () =>
    fetch.mock.calls
      .filter(([, i]) => i?.method && i.method !== "GET")
      .map(([u, i]) => [i?.method, String(u).replace("/api/zeiten", ""), i?.body ? JSON.parse(String(i.body)) : null]);
}

describe("Dauer und Zeitraum", () => {
  it("versteht die üblichen Schreibweisen", () => {
    const cases: [string, number | null][] = [
      ["1:30", 90],
      ["1,5", 90],
      ["1.25 h", 75],
      ["2", 120],
      ["90 min", 90],
      ["45m", 45],
      ["1 h 30", 90],
      ["0:05", 5],
      [",5", 30],
      ["24", 1440],
      ["45", null], // 45 Stunden sind ein Tippfehler
      ["0", null],
      ["1:75", null],
      ["", null],
      ["abc", null],
    ];
    expect(cases.map(([text]) => [text, parseDuration(text)])).toEqual(cases);
    expect(parseDuration("45", 100_000)).toBe(2700);
    expect(formatMinutes(65)).toBe("1:05 h");
    expect(clock(3_909_000, true)).toBe("1:05:09");
  });

  it("rechnet Wochen ab Montag und Monate über den Jahreswechsel", () => {
    expect(range("woche", "2026-12-27")).toEqual({ since: "2026-12-21", until: "2026-12-27" });
    expect(range("letzte-woche", "2027-01-04")).toEqual({ since: "2026-12-28", until: "2027-01-03" });
    expect(range("letzter-monat", "2027-01-31")).toEqual({ since: "2026-12-01", until: "2026-12-31" });
    expect(range("monat", "2028-02-10")).toEqual({ since: "2028-02-01", until: "2028-02-29" });
  });

  it("fasst Einträge je Tag zusammen", () => {
    const days = byDay([entry("1", { day: "2026-12-27" }), entry("2", { day: "2026-12-27", minutes: 10 }), entry("3", { day: "2026-12-26" })]);
    expect(days.map((d) => [d.day, d.minutes])).toEqual([
      ["2026-12-27", 100],
      ["2026-12-26", 90],
    ]);
  });
});

describe("Stoppuhr", () => {
  const since = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

  it("zeigt die laufende Uhr in der Kopfzeile und hält sie an", async () => {
    const sent = show(<HeaderTimer id="" />, { running: entry("r", { minutes: null, started_at: since(65), order_number: "AU1" }) });
    expect(await screen.findByText("1:05")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Stoppuhr anhalten" }));
    await waitFor(() => expect(sent()).toEqual([["POST", "/timer/stop", { minutes: null }]]));
  });

  it("fragt bei einer vergessenen Uhr nach der Dauer, auch vor einer neuen", async () => {
    const prompt = vi.spyOn(window, "prompt").mockReturnValueOnce("quatsch").mockReturnValueOnce("1:30");
    const sent = show(<OrderTab id="o1" />, { running: entry("r", { minutes: null, started_at: since(11 * 60) }) });
    await screen.findByText("Noch keine Zeiten für diesen Auftrag.");
    await userEvent.click(await screen.findByRole("button", { name: "Uhr starten" }));
    await waitFor(() =>
      expect(sent()).toEqual([
        ["POST", "/timer/stop", { minutes: 90 }],
        ["POST", "/timer/start", { order_id: "o1" }],
      ]),
    );
    expect(prompt).toHaveBeenCalledTimes(2);
  });

  it("startet mit gewähltem Auftrag, ohne Tätigkeit nimmt der Server die letzte", async () => {
    const sent = show(<TimesPage />);
    const form = await screen.findByRole("form", { name: "Stoppuhr" });
    await userEvent.click(await within(form).findByRole("combobox", { name: "Auftrag" }));
    await userEvent.click(await within(form).findByRole("option", { name: /AU1/ }));
    expect(within(form).queryByLabelText("Kunde")).toBeNull();
    await userEvent.click(within(form).getByRole("button", { name: "Starten" }));
    await waitFor(() => expect(sent()).toEqual([["POST", "/timer/start", { note: null, order_id: "o1", party_id: null }]]));
  });
});

describe("Seite Zeiten", () => {
  it("trägt Zeit nach und prüft die Eingaben", async () => {
    const sent = show(<TimesPage />);
    await userEvent.click(await screen.findByRole("button", { name: "Zeit nachtragen" }));
    const form = screen.getByRole("form", { name: "Zeit nachtragen" });
    await userEvent.type(within(form).getByLabelText("Dauer"), "45");
    await userEvent.click(within(form).getByRole("button", { name: "Speichern" }));
    expect(await within(form).findByText(/höchstens 24 Stunden/)).toBeInTheDocument();
    expect(sent()).toEqual([]);
    expect(within(form).queryByRole("option", { name: "Altes" })).toBeNull();
    await userEvent.type(within(form).getByLabelText("Dauer"), " min");
    await userEvent.selectOptions(within(form).getByLabelText("Tätigkeit"), "Montage");
    await userEvent.click(within(form).getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(sent()).toEqual([
        ["POST", "/entries", { day: today(), minutes: 45, start: null, activity_id: "a1", note: null, order_id: null, party_id: null }],
      ]),
    );
  });

  it("lässt fremde Zeiten in Ruhe", async () => {
    show(<TimesPage />, { entries: [entry("1", { own: false, activity: "Büro" }), entry("2")] });
    expect(await screen.findByRole("button", { name: "Ändern: Montage" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ändern: Büro" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Löschen: Büro" })).toBeNull();
  });

  it("zeigt nur mit Leserecht keine Uhr", async () => {
    show(<TimesPage />, { entries: [entry("1")], permissions: ["zeiten.read"] });
    expect(await screen.findByText("Montage")).toBeInTheDocument();
    expect(screen.queryByText("Stoppuhr")).toBeNull();
    expect(screen.queryByRole("button", { name: /Weiterarbeiten/ })).toBeNull();
  });
});

describe("Ergebnis am Auftrag", () => {
  it("zeigt Gewinn und Betrag je Stunde", async () => {
    show(<ResultCard id="o1" />, {});
    expect(await screen.findByText("Gewinn")).toBeInTheDocument();
    expect(screen.getByText(/^\+120,00/)).toBeInTheDocument();
    expect(screen.getByText(/^110,00/)).toBeInTheDocument();
    expect(screen.getByText("Material, teils geschätzt")).toBeInTheDocument();
  });

  it("sagt, was fehlt: Stundensatz und Material", async () => {
    show(<ResultCard id="o1" />, { times: { hourly_rate: null, labor: null, profit: null, material: null } });
    expect(await screen.findByRole("link", { name: "Stundensatz eintragen" })).toHaveAttribute("href", "/system/module/zeiten");
    expect(screen.getByText(/Material ist nicht abgezogen/)).toBeInTheDocument();
  });

  it("vergleicht mit dem Plan und ändert ihn", async () => {
    const sent = show(<OrderTab id="o1" />, { entries: [entry("1", { minutes: 120 })] });
    expect(await screen.findByText(/0:30 h mehr als geplant/)).toBeInTheDocument();
    const field = screen.getByLabelText("Geplante Stunden");
    await userEvent.clear(field);
    await userEvent.type(field, "40{Enter}");
    await waitFor(() => expect(sent()).toEqual([["PUT", "/orders/o1/plan", { minutes: 2400 }]]));
  });
});
