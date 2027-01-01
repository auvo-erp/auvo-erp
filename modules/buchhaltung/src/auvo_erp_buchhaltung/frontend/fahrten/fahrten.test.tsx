import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { drivenKm, kmInput, kmOf } from "./api";
import { TripsPage } from "./TripsPage";

const TRIP = {
  id: "a",
  day: "2026-12-10",
  destination: "Beispielstadt",
  purpose: "Montage",
  distance: "12.5",
  round_trip: true,
  party_id: null,
  party_name: null,
  km: "25.0",
  amount: "7.50",
};
const PLACE = { destination: "Großhandel", purpose: "Ware holen", distance: "8.0", round_trip: true, party_id: null, party_name: null, count: 3 };

function show({ closed = false, permissions = ["*"] } = {}) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    let status = 200;
    let body: unknown = [];
    if (url.pathname === "/api/auth/me") body = { permissions, modules: ["buchhaltung"], mfa: { state: "ok" } };
    else if (url.pathname.endsWith("/years")) body = { years: [2026], current: 2026 };
    else if (url.pathname.endsWith("/ziele")) body = [PLACE];
    else if (url.pathname.endsWith("/fahrten") && method === "GET")
      body = { year: 2026, rate: "0.30", closed, km: "25.0", amount: "7.50", trips: [TRIP] };
    else if (method !== "GET" && closed && !url.searchParams.has("confirm_closed"))
      [status, body] = [409, { detail: "Die EÜR 2026 ist abgeschlossen." }];
    else if (method !== "GET") [status, body] = [201, { ...TRIP, destination: "Großhandel", km: "16.0", amount: "4.80" }];
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={createMemoryRouter([{ path: "/", element: <TripsPage /> }])} />
    </QueryClientProvider>,
  );
  return () => fetch.mock.calls.filter(([, i]) => i?.method && i.method !== "GET");
}

describe("Kilometer", () => {
  it("nimmt eine Nachkommastelle und rechnet den Rückweg dazu", () => {
    expect(kmOf("12,5 km")).toBe("12.5");
    for (const v of ["", "0", "-1", "1,25", "abc", "5001"]) expect(kmOf(v)).toBeNull();
    for (const v of ["12.5", "12.0", "0.1"]) expect(kmOf(kmInput(v))).toBe(String(Number(v)));
    expect(drivenKm("12,3", true)).toBe(24.6);
    expect(drivenKm("12,3", false)).toBe(12.3);
  });
});

describe("Fahrtenliste", () => {
  it("füllt ein häufiges Ziel aus und speichert", async () => {
    const changes = show();
    await userEvent.click(await screen.findByRole("button", { name: "Großhandel" }));
    expect(screen.getByLabelText("Zweck")).toHaveValue("Ware holen");
    expect(screen.getByText(/16 km gefahren = 4,80/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText(/Gespeichert: Großhandel/)).toBeInTheDocument();
    const body = JSON.parse(String(changes()[0][1]?.body));
    expect(body).toMatchObject({ destination: "Großhandel", distance: "8", round_trip: true, party_id: null });
    expect(screen.getByLabelText("Ziel")).toHaveValue("");
  });

  it("nennt fehlende Angaben", async () => {
    const changes = show();
    await userEvent.click(await screen.findByRole("button", { name: "Speichern" }));
    for (const t of ["Ziel fehlt", "Zweck fehlt", /Kilometer angeben/]) expect(screen.getByText(t)).toBeInTheDocument();
    expect(changes()).toHaveLength(0);
  });

  it("fragt nach, wenn das Jahr abgeschlossen ist", async () => {
    // ohne DialogProvider fragt useDialog über window.confirm
    const confirm = vi.fn(() => true);
    vi.stubGlobal("confirm", confirm);
    const changes = show({ closed: true });
    await userEvent.click(await screen.findByRole("button", { name: /Beispielstadt bearbeiten/ }));
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await screen.findByRole("form", { name: "Neue Fahrt" });
    expect(confirm).toHaveBeenCalledOnce();
    expect(changes().map(([u]) => String(u).includes("confirm_closed=true"))).toEqual([false, true]);
  });

  it("zeigt ohne Schreibrecht nur die Liste", async () => {
    show({ permissions: ["buchhaltung.eur.read"] });
    expect(await screen.findByText("Beispielstadt")).toBeInTheDocument();
    expect(screen.queryByRole("form")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /löschen/ })).not.toBeInTheDocument();
  });
});
