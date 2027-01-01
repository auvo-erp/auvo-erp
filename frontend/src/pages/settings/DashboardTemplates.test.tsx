import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Dashboard, TemplateInfo, WidgetItem } from "../../api/dashboard";
import { mockApi, renderPage } from "../../test/api";
import { ME } from "../../test/data";
import { DashboardTemplates } from "./DashboardTemplates";

const ROLES: TemplateInfo[] = [
  { role_id: "r-admin", role_name: "Administrator", has_template: false, areas: [] },
  { role_id: "r-office", role_name: "Büro/Vertrieb", has_template: true, areas: ["main"] },
];

describe("Dashboard-Vorlagen", () => {
  it("bearbeitet die Vorlage der gewählten Rolle und entfernt sie", async () => {
    const office: Dashboard = {
      items: [{ id: "q", widget: "core.quick", x: 0, y: 0, w: 12, h: 3, config: {} }],
      source: "role",
      role_name: "Büro/Vertrieb",
    };
    let saved: WidgetItem[] | null = null;
    let deleted = false;
    mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/dashboard/templates": () => [200, ROLES],
      "GET /api/dashboard/templates/r-admin": () => [200, { items: [], source: "default", role_name: "Administrator" }],
      "GET /api/dashboard/templates/r-office": () => [200, office],
      "PUT /api/dashboard/templates/r-office": (body) => {
        saved = (body as { items: WidgetItem[] }).items;
        return [200, { ...office, items: saved }];
      },
      "DELETE /api/dashboard/templates/r-office": () => {
        deleted = true;
        return [204];
      },
    });
    renderPage(<DashboardTemplates />);
    const user = userEvent.setup();

    expect(await screen.findByText(/noch keine Vorlage/)).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Administrator (ohne Vorlage)" })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Rolle"), "r-office");
    expect(await screen.findByText("Gespeicherte Vorlage.")).toBeInTheDocument();

    // Vorlagen sind immer im Bearbeitungsmodus
    await user.click(await screen.findByRole("button", { name: "Widget hinzufügen" }));
    await user.click(screen.getByRole("button", { name: "Hinzufügen: Neue Kunden & Lieferanten" }));
    await user.click(screen.getByRole("button", { name: "Vorlage speichern" }));
    expect(await screen.findByText("Vorlage gespeichert.")).toBeInTheDocument();
    expect(saved!.map((i) => i.widget)).toEqual(["core.quick", "core.parties"]);

    await user.click(screen.getByRole("button", { name: "Vorlage entfernen" }));
    expect(deleted).toBe(true);
  });

  it("Vorlage je Dashboard (Haupt-Dashboard oder Bereich)", async () => {
    const api = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/menu": () => [200, []],
      "GET /api/dashboard/templates": () => [200, ROLES],
      "GET /api/dashboard/templates/r-admin": () => [200, { items: [], source: "default", role_name: "Administrator" }],
    });
    renderPage(<DashboardTemplates />);
    const user = userEvent.setup();

    expect(await screen.findByRole("option", { name: "Haupt-Dashboard (ohne Vorlage)" })).toBeInTheDocument();
    // ME hat Stammdaten (Kunden) und Einstellungen; Bereiche ohne Seiten fehlen
    await user.selectOptions(screen.getByLabelText("Dashboard"), "stammdaten");
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith("/api/dashboard/templates/r-admin?area=stammdaten", expect.anything()),
    );
    expect(await screen.findByRole("region", { name: "Neue Kunden & Lieferanten" })).toBeInTheDocument();
  });
});
