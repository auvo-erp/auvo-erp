import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Me } from "../api/auth";
import type { ModuleInfo } from "../api/client";
import { ModuleGate } from "../components/ModuleGate";
import { mockApi, renderPage } from "../test/api";
import { Modules } from "./Modules";

const ME: Me = {
  user: { id: "u1", email: "chef@example.com", display_name: "Chef" },
  tenant: { id: "t1", name: "Standard", slug: "standard" },
  tenants: [],
  permissions: ["*"],
  mfa: { state: "ok", enabled: true, required: true, recovery_codes_left: 10 },
  modules: ["artikel"],
};

const mod = (id: string, name: string, extra: Partial<ModuleInfo> = {}): ModuleInfo => ({
  id,
  name,
  version: "1.0.0",
  status: "active",
  reason: null,
  depends: [],
  dependents: [],
  description: "",
  author: "",
  license: "GPL-3.0-or-later",
  active: true,
  settings: false,
  settings_page: null,
  jobs: false,
  ...extra,
});

describe("Module", () => {
  afterEach(() => vi.restoreAllMocks());

  it("fragt nach, bevor abhängige Module mit ausgeschaltet werden", async () => {
    const calls: unknown[] = [];
    mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/modules": () => [
        200,
        [
          mod("artikel", "Artikel", { dependents: ["angebote"] }),
          mod("angebote", "Angebote", { depends: ["artikel"] }),
          mod("alt", "Alt", { status: "error", reason: "Benötigt Kern >=99", active: false }),
        ],
      ],
      "POST /api/modules/artikel/deactivate": (body) => {
        calls.push(body);
        const confirmed = (body as { confirm: boolean }).confirm;
        return [200, { applied: confirmed, also: [{ id: "angebote", name: "Angebote" }] }];
      },
    });
    renderPage(<Modules />);
    const user = userEvent.setup();

    expect(await screen.findByText("Benötigt Kern >=99")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Artikel" })).toBeInTheDocument(); // „braucht“ bei Angebote
    await user.click(screen.getByRole("switch", { name: "Artikel aktiv" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Module mit deaktivieren?" });
    expect(dialog).toHaveTextContent(
      "Von „Artikel“ hängen davon ab: Angebote. Diese Module werden mit deaktiviert, ihre Daten bleiben erhalten.",
    );
    await user.click(screen.getByRole("button", { name: "Alle deaktivieren" }));
    expect(calls).toEqual([{ confirm: false }, { confirm: true }]);
  });

  it("zeigt Seiten eines ausgeschalteten Moduls nicht", async () => {
    mockApi({ "GET /api/auth/me": () => [200, ME] });
    renderPage(
      <>
        <ModuleGate id="artikel">
          <p>Artikelliste</p>
        </ModuleGate>
        <ModuleGate id="lager">
          <p>Lagerliste</p>
        </ModuleGate>
      </>,
    );
    expect(await screen.findByText("Artikelliste")).toBeInTheDocument();
    expect(screen.queryByText("Lagerliste")).not.toBeInTheDocument();
    expect(screen.getByText("Modul nicht aktiv")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "System → Module" })).toHaveAttribute("href", "/system/module");
  });
});
