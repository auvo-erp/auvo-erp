import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Me } from "../api/auth";
import type { ModuleInfo, ModuleJob, ModuleSettings as Settings } from "../api/client";
import { mockApi, renderPage } from "../test/api";
import { ModuleSettings } from "./ModuleSettings";

const ME: Me = {
  user: { id: "u1", email: "chef@example.com", display_name: "Chef" },
  tenant: { id: "t1", name: "Standard", slug: "standard" },
  tenants: [],
  permissions: ["*"],
  mfa: { state: "ok", enabled: true, required: true, recovery_codes_left: 10 },
  modules: ["lager"],
};

const SETTINGS: Settings = {
  module: "lager",
  name: "Lager",
  page: null,
  fields: [
    { key: "name", label: "Name des Lagers", description: "", type: "text", nullable: false, default: "Haupt", options: [] },
    { key: "aufschlag", label: "Aufschlag", description: "in Prozent", type: "decimal", nullable: false, default: "1.5", options: [] },
    { key: "warnen", label: "Warnen", description: "", type: "boolean", nullable: false, default: true, options: [] },
    {
      key: "modus",
      label: "Verfahren",
      description: "",
      type: "select",
      nullable: false,
      default: "fifo",
      options: [
        { value: "fifo", label: "Zuerst rein" },
        { value: "lifo", label: "Zuletzt rein" },
      ],
    },
    { key: "passwort", label: "Passwort", description: "", type: "secret", nullable: true, default: null, options: [] },
  ],
  values: { name: "Haupt", aufschlag: "1.5", warnen: true, modus: "fifo", passwort: null },
  secrets_set: ["passwort"],
};

describe("Moduleinstellungen", () => {
  it("sendet nur Änderungen und zeigt Fehler am Feld", async () => {
    const sent: unknown[] = [];
    mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/modules/lager/settings": () => [200, SETTINGS],
      "PUT /api/modules/lager/settings": (body) => {
        sent.push(body);
        if (sent.length === 1) return [422, { detail: [{ loc: ["body", "values", "aufschlag"], msg: "keine Zahl" }] }];
        return [200, { ...SETTINGS, values: { ...SETTINGS.values, aufschlag: "2.5", modus: "lifo" }, secrets_set: [] }];
      },
    });
    renderPage(<ModuleSettings />, { path: "/system/module/:id", url: "/system/module/lager" });
    const user = userEvent.setup();

    const aufschlag = await screen.findByLabelText("Aufschlag");
    await waitFor(() => expect(aufschlag).toBeEnabled()); // Rechte aus /api/auth/me
    expect(screen.getByText(/Gesetzt\. Leer lassen/)).toBeInTheDocument();
    await user.clear(aufschlag);
    await user.type(aufschlag, "x");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("keine Zahl")).toBeInTheDocument();
    expect(aufschlag).toHaveAttribute("aria-invalid", "true");

    await user.clear(aufschlag);
    await user.type(aufschlag, "2,5");
    await user.selectOptions(screen.getByLabelText("Verfahren"), "lifo");
    await user.click(screen.getByRole("button", { name: "Entfernen" }));
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Gespeichert.")).toBeInTheDocument();
    expect(sent[1]).toEqual({ values: { aufschlag: "2.5", modus: "lifo", passwort: null } });
    expect(screen.getByText("Nicht gesetzt.")).toBeInTheDocument();
  });

  it("zeigt Hintergrundaufgaben auch ohne Einstellungen", async () => {
    const info: ModuleInfo = {
      id: "import",
      name: "Rechnungsimport",
      version: "0.1.0",
      status: "active",
      reason: null,
      depends: [],
      dependents: [],
      description: "",
      author: "",
      license: "",
      active: true,
      settings: false,
      settings_page: null,
      jobs: true,
    };
    const jobs: ModuleJob[] = [
      {
        key: "import.postfach",
        label: "Postfach abholen",
        every_seconds: 300,
        started_at: "2026-12-09T10:00:00Z",
        finished_at: null,
        result: null,
        error: null,
        last_success_at: null,
        running: true,
      },
      {
        key: "import.analyse",
        label: "Warteschlange auswerten",
        every_seconds: 3600,
        started_at: "2026-12-09T09:00:00Z",
        finished_at: "2026-12-09T09:00:05Z",
        result: null,
        error: "Server nicht erreichbar",
        last_success_at: "2026-12-08T09:00:00Z",
        running: false,
      },
    ];
    const calls: string[] = [];
    mockApi({
      "GET /api/auth/me": () => [200, { ...ME, modules: ["import"] }],
      "GET /api/modules": () => [200, [info]],
      "GET /api/modules/import/settings": () => {
        calls.push("settings");
        return [404, { detail: "Modul ohne Einstellungen" }];
      },
      "GET /api/modules/import/jobs": () => [200, jobs],
    });
    renderPage(<ModuleSettings />, { path: "/system/module/:id", url: "/system/module/import" });
    expect(await screen.findByText("Postfach abholen")).toBeInTheDocument();
    expect(screen.getByText("alle 5 Minuten")).toBeInTheDocument();
    expect(screen.getByText("läuft gerade")).toBeInTheDocument();
    expect(screen.getByText("stündlich")).toBeInTheDocument();
    expect(screen.getByText(/Fehler: Server nicht erreichbar/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Einstellungen – Rechnungsimport" })).toBeInTheDocument();
    expect(calls).toEqual([]);
  });
});
