import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { areaShare, contractAmount, positive, whole, type Year } from "./api";
import { YearPage } from "./YearPage";

const item = (id: string, over = {}) => ({
  id,
  title: id,
  state: "open",
  details: [],
  link: null,
  link_label: null,
  key: null,
  done: false,
  ...over,
});
const YEAR = {
  year: 2026,
  ended: false,
  small_business: true,
  profit: "1000.00",
  open: 3,
  ok: 1,
  total: 4,
  sections: [
    { key: "belege", title: "Belege und Bank", items: [item("2 Entwürfe", { link: "/eingangsrechnungen?status=draft", link_label: "Zu den Entwürfen" })] },
    {
      key: "selbst",
      title: "An alles gedacht?",
      items: [
        item("fahrten", { title: "Fahrten nachgetragen", key: "fahrten" }),
        item("telefon", { title: "Telefon und Internet", key: "telefon" }),
        item("raeume", { title: "Räume zu Hause", key: "raeume" }),
      ],
    },
  ],
  deadline: "2027-08-02",
  closed_at: null,
  phone: null,
  rooms: null,
} as unknown as Year;

function show({ permissions = ["*"], modules = ["buchhaltung", "aufgaben"], tasks = 0, year = {} as Partial<Year> } = {}) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    let body: unknown = { ...YEAR, ...year };
    if (url.pathname === "/api/auth/me") body = { permissions, modules, mfa: { state: "ok" } };
    else if (url.pathname.endsWith("/years")) body = { years: [2026], current: 2026 };
    else if (url.pathname === "/api/aufgaben/tasks") body = init?.method === "POST" ? {} : { total: tasks, tasks: [] };
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={createMemoryRouter([{ path: "/", element: <YearPage /> }])} />
    </QueryClientProvider>,
  );
  return () =>
    fetch.mock.calls
      .filter(([, i]) => i?.method && i.method !== "GET")
      .map(([u, i]) => [i?.method, String(u), i?.body ? JSON.parse(String(i.body)) : null]);
}

describe("Rechnen", () => {
  it("liest Eingaben und rechnet wie der Server", () => {
    expect(positive("1.234,5 €")).toBe("1234.5");
    expect(positive("12 m²")).toBe("12");
    expect(positive("10.000")).toBe("10000");
    expect(positive("12.5")).toBe("12.5");
    for (const v of ["", "0", "-3", "1,234", "x"]) expect(positive(v)).toBeNull();
    expect(whole("50 %", 100)).toBe(50);
    for (const v of ["0", "13", "1,5", ""]) expect(whole(v, 12)).toBeNull();
    expect(contractAmount({ monthly: "29,99", months: "12", percent: "50" })).toBe(179.94);
    expect(contractAmount({ monthly: "29,99", months: "12", percent: "" })).toBeNull();
    expect(areaShare(10000, "20", "100", "6")).toBe(1000);
    expect(areaShare(10000, "120", "100", "12")).toBeNull();
  });
});

describe("Jahresabschluss", () => {
  it("zeigt offene Punkte mit Link und hakt ab", async () => {
    const sent = show();
    expect(await screen.findByRole("link", { name: "Zu den Entwürfen" })).toHaveAttribute("href", "/eingangsrechnungen?status=draft");
    expect(screen.getByText("2026: 3 offen, 1 von 4 erledigt.")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("checkbox", { name: "Erledigt: Fahrten nachgetragen" }));
    await waitFor(() => expect(sent()).toEqual([["PUT", "/api/buchhaltung/jahr/2026/punkte/fahrten", { done: true }]]));
  });

  it("übernimmt den Anteil für Telefon und lässt leere Verträge weg", async () => {
    const sent = show();
    await userEvent.click(await screen.findByRole("button", { name: "Berechnen: Telefon und Internet" }));
    const form = screen.getByRole("form", { name: "Telefon und Internet" });
    await userEvent.type(within(form).getAllByLabelText("Im Monat (€)")[0], "29,99");
    await userEvent.click(within(form).getByRole("button", { name: "In die EÜR übernehmen" }));
    expect(within(form).getByRole("alert")).toHaveTextContent("Anteil");
    await userEvent.type(within(form).getAllByLabelText("Anteil (%)")[0], "50");
    expect(within(form).getByText(/Zeile 44: 179,94/)).toBeInTheDocument();
    await userEvent.click(within(form).getByRole("button", { name: "In die EÜR übernehmen" }));
    await waitFor(() =>
      expect(sent()).toEqual([
        ["PUT", "/api/buchhaltung/jahr/2026/telefon", { contracts: [{ name: "Handy", monthly: "29.99", months: 12, percent: 50 }] }],
      ]),
    );
    await waitFor(() => expect(screen.queryByRole("form")).not.toBeInTheDocument());
  });

  it("rechnet Werkstatt nach Fläche und Büro als Pauschale", async () => {
    const sent = show();
    await userEvent.click(await screen.findByRole("button", { name: "Berechnen: Räume zu Hause" }));
    const form = screen.getByRole("form", { name: "Räume zu Hause" });
    expect(within(form).queryByLabelText("Gesamtfläche (m²)")).not.toBeInTheDocument();
    await userEvent.type(within(form).getByLabelText("Werkstatt (m²)"), "20");
    await userEvent.type(within(form).getByLabelText("Gesamtfläche (m²)"), "100");
    await userEvent.type(within(form).getAllByLabelText("Im Jahr (€)")[0], "10.000");
    await userEvent.selectOptions(within(form).getByLabelText("Ansatz für das Büro"), "yearly");
    expect(within(form).getByText(/Werkstatt 2\.000,00.*Büro 1\.260,00/)).toBeInTheDocument();
    await userEvent.click(within(form).getByRole("button", { name: "In die EÜR übernehmen" }));
    await waitFor(() => expect(sent()).toHaveLength(1));
    expect(sent()[0][2]).toEqual({
      costs: [{ name: "Miete", amount: "10000" }],
      total_area: "100",
      workshop_area: "20",
      workshop_months: 12,
      office: "yearly",
      office_area: null,
      office_months: 12,
      office_days: null,
    });
  });

  it("entfernt eine gespeicherte Berechnung", async () => {
    const sent = show({ year: { phone: { contracts: [{ name: "Handy", monthly: "30.00", months: 12, percent: 40 }] } } });
    await userEvent.click(await screen.findByRole("button", { name: "Berechnung ändern: Telefon und Internet" }));
    expect(screen.getByLabelText("Anteil (%)")).toHaveValue("40");
    await userEvent.click(screen.getByRole("button", { name: "Aus der EÜR entfernen" }));
    await waitFor(() => expect(sent()).toEqual([["DELETE", "/api/buchhaltung/jahr/2026/telefon", null]]));
  });

  it("legt die Aufgabe zur Abgabe an", async () => {
    const sent = show({ permissions: ["buchhaltung.eur.read", "aufgaben.read", "aufgaben.write"] });
    await userEvent.click(await screen.findByRole("button", { name: "Aufgabe zur Abgabe anlegen" }));
    await waitFor(() => expect(sent()).toHaveLength(1));
    expect(sent()[0][2]).toMatchObject({ due: "2027-08-02", important: true });
  });

  it("legt keine zweite Aufgabe an", async () => {
    show({ tasks: 1 });
    expect(await screen.findByText(/Die Abgabe steht in deinen/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Aufgabe zur Abgabe anlegen" })).not.toBeInTheDocument();
  });

  it("zeigt ohne Rechte und ohne Modul Aufgaben nur die Liste", async () => {
    show({ permissions: ["buchhaltung.eur.read"], modules: ["buchhaltung"] });
    expect(await screen.findByText("Fahrten nachgetragen")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
