import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Access, Erasure, ErasurePreview, PrivacyRequest } from "../../api/privacy";
import { mockApi, renderPage, type Routes } from "../../test/api";
import { ME, PARTY } from "../../test/data";
import { PartyDetail } from "../parties/PartyDetail";
import { PartyPrivacy } from "./PartyPrivacy";
import { parseErasures, PrivacyCenter, today } from "./PrivacyCenter";

const ACCESS: Access = {
  party_id: "p1",
  number: "10001",
  name: "Brandt Logistik GmbH",
  locked_until: null,
  places: ["Netzlaufwerk"],
  settings_saved: false,
  sections: [
    {
      label: "Stammdaten",
      items: [
        { key: "core.party:p1", title: "Stammdaten 10001", day: null, fields: { Name: "Brandt" }, content: null, files: [] },
        { key: "core.party:n1", title: "Notizen", day: null, fields: { Notizen: "über Dritte" }, content: null, files: [] },
      ],
    },
    {
      label: "Briefe",
      items: [{ key: "core.letters:l1", title: "Brief „Danke“", day: "2026-03-02", fields: {}, content: "Hallo", files: ["a.pdf"] }],
    },
  ],
};

const PREVIEW: ErasurePreview = {
  number: "10001",
  name: "Brandt Logistik GmbH",
  result: "lock",
  locked_until: "2034-12-31",
  has_offers: true,
  keep_offers: true,
  blockers: [],
  places: ["Netzlaufwerk"],
  fingerprint: "abc",
  sections: [
    {
      label: "Rechnungen",
      items: [
        { title: "Rechnung R1", day: "2026-05-01", keep: true, until: "2034-12-31", reason: "Buchungsbeleg, 8 Jahre" },
        { title: "Rechnung (Entwurf)", day: "2026-05-02", keep: false, until: null, reason: "" },
      ],
    },
  ],
};

const ERASURE: Erasure = {
  id: "e1",
  kind: "deleted",
  party_id: "p9",
  contact_id: null,
  party_number: "10009",
  counts: { Briefe: 2 },
  places: { Netzlaufwerk: false },
  created_at: "2026-12-01T10:00:00Z",
};

const REQUEST: PrivacyRequest = {
  id: "r1",
  kind: "access",
  party_id: "p1",
  party_name: "Brandt Logistik GmbH",
  requester: "Jana Brandt",
  received_on: "2020-01-02",
  due_on: "2020-02-02",
  note: null,
  done_on: null,
  result: null,
};

const YEARS = { document_years: 8, letter_years: 6, contact_years: 3, register_notes: null };

const base: Routes = {
  "GET /api/auth/me": () => [200, { ...ME, modules: ["aufgaben"] }],
  "GET /api/parties/p1": () => [200, PARTY],
};

/** Ändernde Aufrufe als [Methode, Pfad, Inhalt]. */
const sent = (fetch: ReturnType<typeof mockApi>) =>
  fetch.mock.calls
    .filter(([, i]) => i?.method && i.method !== "GET")
    .map(([u, i]) => [i!.method, String(u), i!.body ? JSON.parse(String(i!.body)) : null]);

const atParty = (tab: string) => renderPage(<PartyPrivacy />, { path: "/kunden/:id/datenschutz", url: `/kunden/p1/datenschutz?tab=${tab}` });
const atCenter = (tab = "") => renderPage(<PrivacyCenter />, { path: "/system/datenschutz", url: `/system/datenschutz?tab=${tab}` });

describe("Auskunft", () => {
  it("lässt abgewählte Einträge aus der Datei weg und erinnert an andere Orte", async () => {
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
    const fetch = mockApi({
      ...base,
      "GET /api/privacy/parties/p1/access": () => [200, ACCESS],
      "POST /api/privacy/parties/p1/access/zip": () => [200, {}],
    });
    atParty("auskunft");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "Notizen" }));
    await user.click(screen.getAllByRole("button", { name: "Alle abwählen" })[1]);
    expect(screen.getByText(/1 von 3 Einträgen ausgewählt/)).toBeInTheDocument();
    expect(screen.getByText("Netzlaufwerk")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Aufsichtsbehörde");
    await user.click(screen.getByRole("button", { name: "Alles als ZIP" }));
    await waitFor(() =>
      expect(sent(fetch)).toEqual([
        ["POST", "/api/privacy/parties/p1/access/zip", { exclude: ["core.party:n1", "core.letters:l1"] }],
      ]),
    );
  });
});

describe("Löschen", () => {
  it("zeigt, was bleibt, und löscht erst nach Nummer und Rückfrage", async () => {
    const fetch = mockApi({
      ...base,
      "GET /api/privacy/parties/p1/erasure": () => [200, PREVIEW],
      "POST /api/privacy/parties/p1/erasure": () => [200, { ...ERASURE, kind: "locked" }],
    });
    const { router } = atParty("loeschen");
    const user = userEvent.setup();
    expect(await screen.findByText("Wird gesperrt bis 31.12.2034")).toBeInTheDocument();
    expect(screen.getByText("bleibt bis 31.12.2034")).toBeInTheDocument();
    expect(screen.getAllByText("wird gelöscht")).toHaveLength(1);

    const button = screen.getByRole("button", { name: "Löschen und sperren" });
    await user.type(screen.getByLabelText("Kundennummer"), "1000");
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText("Kundennummer"), "1");
    await user.click(button);
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Abbrechen" }));
    expect(sent(fetch)).toEqual([]);

    await user.click(button);
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Löschen und sperren" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/system/datenschutz"));
    expect(sent(fetch)).toEqual([
      ["POST", "/api/privacy/parties/p1/erasure", { keep_offers: true, fingerprint: "abc", number: "10001" }],
    ]);
  });

  it("fragt die Vorschau ohne Angebote neu ab und sperrt bei offenen Vorgängen", async () => {
    const fetch = mockApi({
      ...base,
      "GET /api/privacy/parties/p1/erasure": () => [200, { ...PREVIEW, blockers: ["Auftrag A1: läuft noch"] }],
    });
    atParty("loeschen");
    const user = userEvent.setup();
    expect(await screen.findByText("Auftrag A1: läuft noch")).toBeInTheDocument();
    expect(screen.queryByLabelText("Kundennummer")).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /Angebote ohne Auftrag/ }));
    await waitFor(() => expect(fetch.mock.calls.some(([u]) => String(u).includes("keep_offers=false"))).toBe(true));
  });

  it("löscht einen einzelnen Ansprechpartner", async () => {
    const url = "/api/privacy/parties/p1/contacts/c1/erasure";
    const fetch = mockApi({
      ...base,
      [`GET ${url}`]: () => [200, { name: "Jana Brandt", party_name: "Brandt Logistik GmbH", mails: 2, places: ["Netzlaufwerk"] }],
      [`POST ${url}`]: () => [200, { ...ERASURE, kind: "contact" }],
    });
    atParty("ansprechpartner");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Brandt löschen" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("2 gesendete Mails");
    await user.click(within(dialog).getByRole("button", { name: "Endgültig löschen" }));
    expect(await screen.findByText("Gelöscht. Prüfe auch: Netzlaufwerk.")).toBeInTheDocument();
    expect(sent(fetch)).toEqual([["POST", url, {}]]);
  });
});

describe("Datenschutz-Center", () => {
  it("zeigt Anfragen mit Frist, erledigt sie und legt eine Aufgabe an", async () => {
    const fetch = mockApi({
      ...base,
      "GET /api/privacy/requests": () => [200, [REQUEST]],
      "PATCH /api/privacy/requests/r1": () => [200, REQUEST],
      "POST /api/aufgaben/tasks": () => [201, {}],
    });
    atCenter();
    const user = userEvent.setup();
    expect(await screen.findByText("Frist abgelaufen")).toBeInTheDocument();
    expect(screen.getByText(/Antwort bis 02.02.2020/)).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Aufgabe anlegen" }));
    expect(await screen.findByRole("button", { name: "Aufgabe angelegt" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Erledigt" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Erledigt" }));
    await waitFor(() => expect(sent(fetch)).toHaveLength(2));
    expect(sent(fetch)).toEqual([
      ["POST", "/api/aufgaben/tasks", { title: "Datenschutzanfrage beantworten: Brandt Logistik GmbH", due: "2020-02-02", party_id: "p1" }],
      ["PATCH", "/api/privacy/requests/r1", { done: true, result: "Auskunft geschickt" }],
    ]);
  });

  it("erfasst eine Anfrage nur mit Kunde oder Namen", async () => {
    const fetch = mockApi({ ...base, "POST /api/privacy/requests": () => [201, REQUEST] });
    atCenter();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Anfrage erfassen" }));
    expect(screen.getByRole("button", { name: "Speichern" })).toBeDisabled();
    await user.type(screen.getByLabelText("Wer hat gefragt?"), "Anruf");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(sent(fetch)).toEqual([
        ["POST", "/api/privacy/requests", { kind: "access", party_id: null, requester: "Anruf", received_on: today(), note: null }],
      ]),
    );
  });

  it("hakt Orte in der Löschliste ab und prüft eine gesicherte Liste", async () => {
    const fetch = mockApi({
      ...base,
      "GET /api/privacy/erasures": () => [200, [ERASURE]],
      "PATCH /api/privacy/erasures/e1": () => [200, ERASURE],
      "POST /api/privacy/erasures/check": () => [200, [ERASURE]],
    });
    atCenter("loeschliste");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "Netzlaufwerk" }));
    await waitFor(() => expect(sent(fetch)).toEqual([["PATCH", "/api/privacy/erasures/e1", { places: { Netzlaufwerk: true } }]]));

    const upload = screen.getByLabelText("Liste prüfen");
    await user.upload(upload, new File(["{}"], "x.json", { type: "application/json" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("keine Löschliste");
    await user.upload(upload, new File([JSON.stringify({ erasures: [ERASURE] })], "l.json", { type: "application/json" }));
    expect(await screen.findByRole("link", { name: "Kunde 10009" })).toHaveAttribute("href", "/kunden/p9/datenschutz?tab=loeschen");
  });

  it("speichert die Angaben mit einem Ort je Zeile", async () => {
    const fetch = mockApi({
      ...base,
      "GET /api/privacy/settings": () => [200, { ...YEARS, recipients: "Bank", authority: "Behörde", places: ["NAS"], saved: false }],
      "PUT /api/privacy/settings": () => [200, {}],
    });
    atCenter("angaben");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Weitere Orte mit Kundendaten"), "{Enter}{Enter}Telefon ");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() =>
      expect(sent(fetch)).toEqual([
        ["PUT", "/api/privacy/settings", { ...YEARS, recipients: "Bank", authority: "Behörde", places: ["NAS", "Telefon"] }],
      ]),
    );
  });

  it("liest nur gültige Löschlisten", () => {
    expect(parseErasures("kaputt")).toBeNull();
    expect(parseErasures(JSON.stringify({ erasures: [{ kind: "fremd", party_id: "p" }] }))).toBeNull();
    expect(parseErasures(JSON.stringify({ erasures: [ERASURE] }))).toEqual([
      { kind: "deleted", party_id: "p9", contact_id: null, party_number: "10009" },
    ]);
  });
});

describe("Gesperrter Kunde", () => {
  it("lässt sich in der Kundenakte nur noch ansehen", async () => {
    mockApi({
      ...base,
      "GET /api/parties/p1": () => [
        200,
        { ...PARTY, contacts: [], archived_at: "2026-12-01T10:00:00Z", locked_at: "2026-12-01T10:00:00Z", locked_until: "2034-12-31" },
      ],
    });
    renderPage(<PartyDetail />, { path: "/kunden/:id", url: "/kunden/p1" });
    expect(await screen.findByText(/bis 31.12.2034/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Datenschutz" })).toBeInTheDocument();
    for (const name of ["Bearbeiten", "Wiederherstellen", "Brief schreiben", "Hinzufügen"])
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  });
});

describe("Aufräumen und Fristen", () => {
  const FOUND = [
    { kind: "contact", party_id: "p2", number: "10002", name: "Alt GmbH", last_day: "2020-01-02", items: ["Stammdaten 10002"], fingerprint: "f2" },
    { kind: "documents", party_id: "p1", number: "10001", name: "Brandt", last_day: "2015-01-02", items: ["Rechnung R1", "Rechnung R2"], fingerprint: "f1" },
  ];

  it("löscht nur Angehaktes nach Rückfrage und nennt Fehlschläge", async () => {
    const fetch = mockApi({
      ...base,
      "GET /api/privacy/cleanup": () => [200, FOUND],
      "POST /api/privacy/cleanup": () => [200, { done: 0, failed: [{ number: "10001", reason: "Bitte neu laden." }] }],
    });
    atCenter("aufraeumen");
    const user = userEvent.setup();
    expect(await screen.findByText("Alte Belege (1)")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Ausgewählte löschen/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "10001 Brandt" }));
    await user.click(screen.getByRole("button", { name: "Ausgewählte löschen (1)" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Endgültig löschen" }));
    expect(await screen.findByText("Kunde 10001: Bitte neu laden.")).toBeInTheDocument();
    expect(sent(fetch)).toEqual([
      ["POST", "/api/privacy/cleanup", { keep_offers: true, items: [{ kind: "documents", party_id: "p1", fingerprint: "f1" }] }],
    ]);
  });

  it("speichert Fristen, ohne die übrigen Angaben zu verlieren", async () => {
    const conf = { ...YEARS, recipients: "Bank", authority: "Behörde", places: ["NAS"] };
    const fetch = mockApi({
      ...base,
      "GET /api/privacy/settings": () => [200, { ...conf, saved: true }],
      "GET /api/privacy/periods": () => [200, [{ label: "Bank: Aufbewahrung", text: "8 Jahre" }]],
      "PUT /api/privacy/settings": () => [200, {}],
    });
    atCenter("fristen");
    const user = userEvent.setup();
    expect(await screen.findByText("nach 8 Jahren")).toBeInTheDocument();
    const field = screen.getByLabelText("Kontakte ohne Auftrag (Jahre)");
    await user.clear(field);
    await user.type(field, "2");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(sent(fetch)).toEqual([["PUT", "/api/privacy/settings", { ...conf, contact_years: 2 }]]));
  });

  it("setzt nach einem Widerspruch die Werbesperre", async () => {
    const fetch = mockApi({
      ...base,
      "GET /api/privacy/requests": () => [200, [{ ...REQUEST, kind: "objection" }]],
      "PATCH /api/parties/p1": () => [200, PARTY],
    });
    atCenter();
    await userEvent.setup().click(await screen.findByRole("button", { name: "Werbesperre setzen" }));
    expect(await screen.findByRole("button", { name: "Werbesperre gesetzt" })).toBeDisabled();
    expect(sent(fetch)).toEqual([["PATCH", "/api/parties/p1", { no_marketing: true }]]);
  });
});
