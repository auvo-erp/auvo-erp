import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { Overview } from "./Account";
import { Portal } from "./Portal";

const INFO = { company: "Muster GmbH", phone: null, email: null, imprint_url: null, privacy_url: null, withdrawal: false, login: true };
const entry = { party: null, text: "Shirts", day: "2026-12-01", amount: "30,00 €", tone: "neutral" as const, todo: false };
const OVERVIEW: Overview = {
  ...INFO,
  person: "Brandt GmbH",
  more: false,
  entries: [
    { ...entry, kind: "angebote.quote", id: "q1", group: "Angebote", title: "Angebot A1", status: "Offen bis 31.12.2026", tone: "warn", todo: true },
    { ...entry, kind: "rechnungen.invoice", id: "r1", group: "Rechnungen", title: "Rechnung R1", status: "Bezahlt", tone: "good" },
  ],
};
const VIEW = {
  ...INFO,
  base: "/api/portal/account/rechnungen.invoice/r1",
  title: "Rechnung R1",
  reference: "vom 01.12.2026",
  message: null,
  files: [],
  files_as_list: false,
  shipping: [],
  actions: [],
  result: null,
  notice: null,
  lines: [],
  total: null,
  total_note: null,
  hints: [],
  documents: [],
  order_info: null,
  contract: null,
};

let signedIn = false;
const sent: [string, unknown][] = [];

beforeEach(() => {
  signedIn = false;
  sent.length = 0;
  window.location.hash = "";
  vi.stubGlobal("scrollTo", vi.fn<() => void>());
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      let [status, body]: [number, unknown] = [200, INFO];
      if (init?.method === "POST") sent.push([path, JSON.parse(String(init.body))]);
      if (path.endsWith("/code")) [status, body] = [202, { minutes: 10 }];
      else if (path.endsWith("/login")) {
        signedIn = String(init?.body).includes("123456");
        [status, body] = signedIn ? [204, null] : [400, { detail: "Der Code stimmt nicht oder ist abgelaufen." }];
      } else if (path.endsWith("/logout")) {
        signedIn = false;
        [status, body] = [204, null];
      } else if (path.startsWith("/api/portal/account")) {
        const found = path === "/api/portal/account" ? OVERVIEW : VIEW;
        [status, body] = signedIn ? [200, found] : [401, { detail: "Bitte melden Sie sich an." }];
      }
      return new Response(status === 204 ? null : JSON.stringify(body), { status });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

it("meldet mit Code an, öffnet einen Vorgang und meldet wieder ab", async () => {
  render(<Portal />);
  await userEvent.type(await screen.findByLabelText("Ihre E-Mail-Adresse"), "kim@example.com");
  await userEvent.click(screen.getByRole("button", { name: "Code anfordern" }));
  // die Seite verrät nicht, ob die Adresse Zugang hat
  expect(await screen.findByText(/Wenn kim@example.com freigeschaltet ist/)).toBeInTheDocument();
  const code = screen.getByLabelText("Code aus der E-Mail");
  await userEvent.type(code, "000000");
  await userEvent.click(screen.getByRole("button", { name: "Anmelden" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("stimmt nicht");
  await userEvent.clear(code);
  await userEvent.type(code, "123 456");
  await userEvent.click(screen.getByRole("button", { name: "Anmelden" }));

  const todo = (await screen.findByRole("heading", { name: "Wartet auf Ihre Antwort" })).closest("section")!;
  expect(within(todo).getByText("Angebot A1")).toBeInTheDocument();
  expect(screen.getAllByText("Angebot A1")).toHaveLength(1); // nicht noch einmal unter „Angebote“
  await userEvent.click(screen.getByRole("link", { name: "Rechnung R1" }));
  expect(await screen.findByRole("heading", { name: "Rechnung R1" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: /Alle Vorgänge/ }));
  await userEvent.click(await screen.findByRole("button", { name: "Abmelden" }));
  expect(await screen.findByLabelText("Ihre E-Mail-Adresse")).toBeInTheDocument();
  expect(sent.map(([path]) => path.split("/").at(-1))).toEqual(["code", "login", "login", "logout"]);
});

it("führt nach Ablauf der Anmeldung zum Formular", async () => {
  window.location.hash = "v/rechnungen.invoice/r1";
  render(<Portal />);
  await waitFor(() => expect(window.location.hash).toBe(""));
  expect(await screen.findByLabelText("Ihre E-Mail-Adresse")).toBeInTheDocument();
});
