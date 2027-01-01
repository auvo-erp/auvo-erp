import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Dashboard as DashboardData, WidgetItem } from "../api/dashboard";
import { mockApi, renderPage } from "../test/api";
import { ME } from "../test/data";
import { AreaDashboard, Dashboard } from "./Dashboard";

describe("Übersicht", () => {
  it("zeigt die Standardauswahl, speichert ein eigenes Dashboard und setzt es zurück", async () => {
    let state: DashboardData = { items: [], source: "default", role_name: null };
    let saved: WidgetItem[] = [];
    const api = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/dashboard": () => [200, state],
      "PUT /api/dashboard": (body) => {
        saved = (body as { items: WidgetItem[] }).items;
        state = { items: saved, source: "user", role_name: null };
        return [200, state];
      },
      "DELETE /api/dashboard": () => {
        state = { items: [], source: "default", role_name: null };
        return [200, state];
      },
      "GET /api/parties": () => [200, { items: [], total: 0, limit: 5, offset: 0 }],
    });
    renderPage(<Dashboard />);
    const user = userEvent.setup();

    expect(await screen.findByRole("region", { name: "Systemzustand" })).toBeInTheDocument();
    expect(screen.queryByText(/Standardauswahl/)).not.toBeInTheDocument(); // Hinweis erst beim Anpassen
    expect(screen.getByRole("region", { name: "Schnellzugriff" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Neue Kunden & Lieferanten" })).toBeInTheDocument();
    expect(await screen.findByText("Noch keine Partner angelegt.")).toBeInTheDocument();
    expect(api).toHaveBeenCalledWith(expect.stringContaining("sort=-created"), expect.anything());

    await user.click(screen.getByRole("button", { name: "Dashboard anpassen" }));
    expect(screen.getByText(/Standardauswahl/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Auf Vorlage zurücksetzen" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Entfernen: Systemzustand" }));
    await user.click(screen.getByRole("button", { name: "Fertig" }));
    expect(saved.map((i) => i.widget)).toEqual(["core.quick", "core.parties"]);
    await waitFor(() => expect(screen.queryByRole("region", { name: "Systemzustand" })).not.toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Auf Vorlage zurücksetzen" })).not.toBeInTheDocument();

    // Zurücksetzen nur beim Anpassen
    await user.click(await screen.findByRole("button", { name: "Dashboard anpassen" }));
    expect(screen.getByText("Dein eigenes Dashboard.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Auf Vorlage zurücksetzen" }));
    expect(await screen.findByRole("region", { name: "Systemzustand" })).toBeInTheDocument();
  });

  it("zeigt die Vorlage der Rolle", async () => {
    const tpl: DashboardData = {
      items: [{ id: "q", widget: "core.quick", x: 0, y: 0, w: 12, h: 3, config: {} }],
      source: "role",
      role_name: "Büro/Vertrieb",
    };
    mockApi({ "GET /api/auth/me": () => [200, ME], "GET /api/dashboard": () => [200, tpl] });
    renderPage(<Dashboard />);
    expect(await screen.findByRole("region", { name: "Schnellzugriff" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Systemzustand" })).not.toBeInTheDocument();
    expect(await screen.findByText(/Noch keine Favoriten/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Dashboard anpassen" }));
    expect(screen.getByText(/Vorlage der Rolle „Büro\/Vertrieb“/)).toBeInTheDocument();
  });
});

describe("Dashboard eines Bereichs", () => {
  it("lädt und zeigt die Widgets des Bereichs", async () => {
    const api = mockApi({
      "GET /api/auth/me": () => [200, ME],
      "GET /api/dashboard": () => [200, { items: [], source: "default", role_name: null }],
      "GET /api/parties": () => [200, { items: [], total: 0, limit: 5, offset: 0 }],
    });
    renderPage(<AreaDashboard />, { path: "/dashboard/:area", url: "/dashboard/stammdaten" });

    expect(await screen.findByRole("heading", { name: "Dashboard Stammdaten" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Neue Kunden & Lieferanten" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Systemzustand" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Schnellzugriff" })).not.toBeInTheDocument();
    expect(api).toHaveBeenCalledWith("/api/dashboard?area=stammdaten", expect.anything());
  });

  it("unbekannter Bereich", async () => {
    mockApi({ "GET /api/auth/me": () => [200, ME] });
    renderPage(<AreaDashboard />, { path: "/dashboard/:area", url: "/dashboard/gibtsnicht" });
    expect(await screen.findByText("Diesen Bereich gibt es nicht.")).toBeInTheDocument();
  });
});
