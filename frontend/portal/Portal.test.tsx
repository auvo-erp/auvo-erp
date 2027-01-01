import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { Portal } from "./Portal";
import type { View } from "./shared";

const VIEW: View = {
  base: "/api/portal/links/l1",
  company: "Muster GmbH",
  phone: "040 123",
  email: null,
  imprint_url: "https://www.example.com/impressum",
  privacy_url: null,
  withdrawal: false,
  login: false,
  title: "Freigabe",
  reference: "Auftrag AT1 · Fassung 1",
  message: "Bitte Farbe prüfen",
  files_as_list: false,
  shipping: [],
  files: [
    { id: "f1", filename: "motiv.pdf", content_type: "application/pdf", size: 10 },
    { id: "f2", filename: "foto.png", content_type: "image/png", size: 10 },
  ],
  actions: [
    { key: "approved", label: "Freigeben", primary: true, comment: "optional", open_label: null, summary: false, checks: [] },
    { key: "changes", label: "Änderung nötig", primary: false, comment: "required", open_label: null, summary: false, checks: [] },
  ],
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
const DONE: View = { ...VIEW, actions: [], result: { label: "Freigegeben", good: true, name: "Kim Brandt", at: "2026-12-28T10:00:00Z", comment: null } };

function show(...answers: [number, unknown][]) {
  const queue = [...answers];
  const fetch = vi.fn<(path: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(async () => {
    const [status, body] = queue.shift() ?? [500, {}];
    return new Response(JSON.stringify(body), { status });
  });
  vi.stubGlobal("fetch", fetch);
  render(<Portal />);
  return () => fetch.mock.calls.map(([p, i]) => [String(p), i?.body ? JSON.parse(String(i.body)) : null]);
}

beforeEach(() => {
  window.location.hash = "#geheim";
  vi.stubGlobal("scrollTo", vi.fn<() => void>());
});
afterEach(() => vi.unstubAllGlobals());

it("zeigt den Vorgang und gibt ihn frei", async () => {
  const calls = show([200, VIEW], [200, DONE]);
  expect(await screen.findByRole("heading", { name: "Freigabe" })).toBeInTheDocument();
  expect(screen.getByTitle("motiv.pdf")).toHaveAttribute("src", "/api/portal/links/l1/files/f1");
  expect(screen.getByRole("img", { name: "foto.png" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Freigeben" }));
  await userEvent.click(screen.getByRole("button", { name: "Freigeben" })); // ohne Namen geht nichts hinaus
  expect(screen.getByRole("alert")).toHaveTextContent("Bitte geben Sie Ihren Namen an.");
  await userEvent.type(screen.getByLabelText("Ihr Name"), "Kim Brandt");
  await userEvent.click(screen.getByRole("button", { name: "Freigeben" }));
  expect(await screen.findByText("Freigegeben")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(calls()).toEqual([
    ["/api/portal/open", { token: "geheim" }],
    ["/api/portal/links/l1/answer", { action: "approved", name: "Kim Brandt", comment: null, checks: [], documents: [] }],
  ]);
});

it("verlangt bei einer Änderung eine Beschreibung", async () => {
  const calls = show([200, VIEW]);
  await userEvent.click(await screen.findByRole("button", { name: "Änderung nötig" }));
  await userEvent.type(screen.getByLabelText("Ihr Name"), "Kim Brandt");
  await userEvent.click(screen.getByRole("button", { name: "Absenden" }));
  expect(screen.getByRole("alert")).toHaveTextContent("was wir ändern sollen");
  expect(calls()).toHaveLength(1);
});

it("lädt neu, wenn es inzwischen eine neuere Fassung gibt", async () => {
  show([200, VIEW], [409, { detail: "überholt" }], [200, { ...VIEW, actions: [], notice: "Diese Fassung ist überholt." }]);
  await userEvent.click(await screen.findByRole("button", { name: "Freigeben" }));
  await userEvent.type(screen.getByLabelText("Ihr Name"), "Kim Brandt{Enter}");
  expect(await screen.findByText("Diese Fassung ist überholt.")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("erklärt ungültige und fehlende Links", async () => {
  show([404, { detail: "Dieser Link ist ungültig oder abgelaufen." }]);
  expect(await screen.findByRole("alert")).toHaveTextContent("ungültig oder abgelaufen");
  window.location.hash = "";
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Link aus unserer E-Mail"));
});

const ORDER: View = {
  ...VIEW,
  withdrawal: true,
  title: "Angebot",
  files: [],
  lines: [{ title: "1. T-Shirt mit Name", text: null, quantity: "2 Stück", total: "40,00 €", note: "individuell angefertigt" }],
  total: "40,00 €",
  total_note: "inkl. 6,39 € Umsatzsteuer",
  hints: ["Für die Waren besteht kein Widerrufsrecht."],
  documents: [{ id: "d1", kind: "terms", label: "AGB", filename: "agb.pdf", content_type: "application/pdf", size: 1 }],
  order_info: "Zahlung per Überweisung",
  actions: [{ key: "accepted", label: "Zahlungspflichtig bestellen", primary: true, comment: "optional", open_label: "Weiter zur Bestellung", summary: true, checks: [["terms", "Ich habe die AGB gelesen."]] }],
};

it("bestellt zahlungspflichtig erst nach Übersicht und Häkchen", async () => {
  const calls = show([200, ORDER], [200, DONE]);
  await userEvent.click(await screen.findByRole("button", { name: "Weiter zur Bestellung" }));
  // Preis und Hinweise stehen noch einmal direkt über dem Knopf
  expect(screen.getAllByText("Gesamtpreis 40,00 €")).toHaveLength(2);
  expect(screen.getAllByText("Zahlung per Überweisung")).toHaveLength(2);
  await userEvent.type(screen.getByLabelText("Ihr Name"), "Kim Brandt");
  const box = screen.getByLabelText("Ich habe die AGB gelesen.");
  expect(box).not.toBeChecked();
  await userEvent.click(screen.getByRole("button", { name: "Zahlungspflichtig bestellen" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Häkchen");
  await userEvent.click(box);
  await userEvent.click(screen.getByRole("button", { name: "Zahlungspflichtig bestellen" }));
  await waitFor(() => expect(calls()).toHaveLength(2));
  expect(calls()[1]?.[1]).toMatchObject({ action: "accepted", checks: ["terms"], documents: ["d1"] });
});

it("widerruft ohne Link in zwei Schritten", async () => {
  window.location.hash = "";
  const info = { company: "Muster GmbH", phone: null, email: null, imprint_url: null, privacy_url: null, withdrawal: true, login: false };
  const receipt = { received_at: "2026-12-28T10:00:00Z", name: "Kim Brandt", contract: "A1", scope: null, email: "kim@example.com", mailed: true };
  const calls = show([200, info], [200, info], [201, receipt]);
  await userEvent.click(await screen.findByRole("button", { name: "Vertrag widerrufen" }));
  await userEvent.type(await screen.findByLabelText("Ihr Name"), "Kim Brandt");
  await userEvent.type(screen.getByLabelText(/Welcher Vertrag/), "A1");
  await userEvent.type(screen.getByLabelText(/E-Mail-Adresse/), "kim@example.com");
  await userEvent.click(screen.getByRole("button", { name: "Weiter" }));
  await userEvent.click(screen.getByRole("button", { name: "Widerruf bestätigen" }));
  expect(await screen.findByText("Ihr Widerruf ist eingegangen")).toBeInTheDocument();
  expect(calls().at(-1)).toEqual(["/api/portal/withdraw", { name: "Kim Brandt", contract: "A1", scope: "", email: "kim@example.com", token: null }]);
});
