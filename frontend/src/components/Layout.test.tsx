import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import type { Me } from "../api/auth";
import type { MenuEntry } from "../api/client";
import { mockApi, renderPage } from "../test/api";
import { Layout } from "./Layout";
import { PageTabs, SYSTEM_SECTIONS } from "./sections";

function me(permissions: string[]): Me {
  return {
    user: { id: "u1", email: "chef@example.com", display_name: "Chef" },
    tenant: { id: "t1", name: "Standard" } as Me["tenant"],
    tenants: [],
    permissions,
    mfa: { state: "ok", enabled: true, required: true, recovery_codes_left: 10 },
    modules: [],
  };
}

const nav = () => screen.getByRole("navigation", { name: "Hauptnavigation" });
const areas = () => screen.getByRole("navigation", { name: "Hauptbereiche" });

describe("Einstellungen", () => {
  beforeEach(() => localStorage.clear());

  it("fasst Seiten zu Bereichen zusammen und zeigt nur erlaubte", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["users.manage", "settings.manage"])] });
    renderPage(<Layout />, { path: "/system/*", url: "/system/gruppen" });

    const team = await within(nav()).findByRole("link", { name: "Benutzer & Rechte" });
    expect(team).toHaveAttribute("href", "/system/benutzer");
    expect(team).toHaveAttribute("aria-current", "page"); // Gruppen gehört zum Bereich
    expect(within(nav()).getByRole("link", { name: "Firma & Belege" })).toHaveAttribute("href", "/system/firma");
    expect(within(nav()).queryByRole("link", { name: "Protokoll" })).not.toBeInTheDocument();
    expect(within(nav()).queryByRole("link", { name: "Gruppen" })).not.toBeInTheDocument();

    const settings = within(areas()).getByRole("link", { name: "Einstellungen" });
    expect(settings).toHaveAttribute("aria-current", "true");
    expect(settings).toHaveAttribute("href", "/dashboard/system");
    // ohne parties.read keine Stammdaten
    expect(within(areas()).queryByRole("link", { name: "Stammdaten" })).not.toBeInTheDocument();
  });
});

function entry(label: string, path: string, group: string, group_label: string, group_order: number): MenuEntry {
  return { label, path, module: path.split("/")[1], icon: "invoice", order: 1, group, group_label, group_order };
}

const MENU: MenuEntry[] = [
  entry("Artikel", "/artikel", "warenwirtschaft", "Warenwirtschaft", 300),
  entry("Dienstleistungen", "/artikel/leistungen", "warenwirtschaft", "Warenwirtschaft", 300),
  entry("Rechnungen", "/rechnungen", "verkauf", "Verkauf", 400),
  entry("Bank", "/bank", "finanzen", "Finanzen", 500),
  entry("Dolibarr-Import", "/dolibarr", "system", "Einstellungen", 900),
];

describe("Hauptbereiche", () => {
  beforeEach(() => localStorage.clear());

  it("zeigt Zahlen am Eintrag und als Summe am Bereich, 0 bleibt leer", async () => {
    mockApi({
      "GET /api/auth/me": () => [200, me(["*"])],
      "GET /api/menu": () => [200, MENU],
      "GET /api/menu/counts": () => [200, { "/artikel": 2, "/artikel/leistungen": 1, "/bank": 0 }],
    });
    renderPage(<Layout />, { path: "/*", url: "/artikel" });
    expect(await within(nav()).findByRole("link", { name: "Artikel 2" })).toBeInTheDocument();
    expect(within(areas()).getByRole("link", { name: "Warenwirtschaft 3" })).toBeInTheDocument();
    expect(within(areas()).getByRole("link", { name: "Finanzen" })).toBeInTheDocument();
  });

  it("zeigt Bereiche mit Seiten in der Symbolleiste und die Seiten des aktiven im Untermenü", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["*"])], "GET /api/menu": () => [200, MENU] });
    renderPage(<Layout />, { path: "/*", url: "/bank/konto/1" });

    await within(nav()).findByRole("link", { name: "Bank" });
    const names = within(within(areas()).getByRole("list"))
      .getAllByRole("link")
      .map((a) => a.textContent);
    // oben das Haupt-Dashboard; Produktion hat keine Seiten und fehlt
    expect(names).toEqual(["Dashboard", "Stammdaten", "Warenwirtschaft", "Verkauf", "Finanzen", "Einstellungen"]);
    expect(within(areas()).getByRole("link", { name: "Finanzen" })).toHaveAttribute("aria-current", "true");
    expect(within(areas()).getByRole("link", { name: "Verkauf" })).not.toHaveAttribute("aria-current");
    expect(within(areas()).getByRole("link", { name: "Dashboard" })).not.toHaveAttribute("aria-current");
    // Bereiche führen zu ihrem Dashboard (seit 0.40), das oben im Untermenü steht
    expect(within(areas()).getByRole("link", { name: "Stammdaten" })).toHaveAttribute("href", "/dashboard/stammdaten");
    expect(within(nav()).getByRole("link", { name: "Dashboard" })).toHaveAttribute("href", "/dashboard/finanzen");

    expect(within(nav()).getByRole("link", { name: "Bank" })).toHaveAttribute("aria-current", "page"); // Unterseite zählt
    expect(within(nav()).getByRole("group", { name: "Finanzen" })).toBeInTheDocument();
    expect(within(nav()).queryByRole("link", { name: "Rechnungen" })).not.toBeInTheDocument();
  });

  it("Stammdaten mit Kunden und Lieferanten, Importe unter Einstellungen", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["*"])], "GET /api/menu": () => [200, MENU] });
    const { router } = renderPage(<Layout />, { path: "/*", url: "/lieferanten" });

    expect(await within(nav()).findByRole("link", { name: "Lieferanten" })).toHaveAttribute("aria-current", "page");
    expect(within(nav()).getByRole("link", { name: "Kunden" })).not.toHaveAttribute("aria-current");

    await act(() => router.navigate("/dolibarr"));
    expect(within(nav()).getByRole("link", { name: "Dolibarr-Import" })).toHaveAttribute("aria-current", "page");
    expect(within(areas()).getByRole("link", { name: "Einstellungen" })).toHaveAttribute("aria-current", "true");
  });

  it("markiert nur den Eintrag mit dem längsten passenden Pfad", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["*"])], "GET /api/menu": () => [200, MENU] });
    const { router } = renderPage(<Layout />, { path: "/*", url: "/artikel/leistungen" });

    expect(await within(nav()).findByRole("link", { name: "Dienstleistungen" })).toHaveAttribute("aria-current", "page");
    expect(within(nav()).getByRole("link", { name: "Artikel" })).not.toHaveAttribute("aria-current");

    await act(() => router.navigate("/artikel/123"));
    expect(within(nav()).getByRole("link", { name: "Artikel" })).toHaveAttribute("aria-current", "page");
    expect(within(nav()).getByRole("link", { name: "Dienstleistungen" })).not.toHaveAttribute("aria-current");
  });

  it("auf dem Haupt-Dashboard nur Dashboard und Favoriten", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["*"])], "GET /api/menu": () => [200, MENU] });
    renderPage(<Layout />, { path: "/*", url: "/" });

    await within(await screen.findByRole("navigation", { name: "Hauptbereiche" })).findByRole("link", { name: "Finanzen" });
    expect(within(nav()).getByRole("link", { name: "Dashboard" })).toHaveAttribute("aria-current", "page");
    expect(within(nav()).getByRole("link", { name: "Dashboard" })).toHaveAttribute("href", "/");
    expect(within(nav()).queryByRole("link", { name: "Bank" })).not.toBeInTheDocument();
    expect(within(areas()).getByRole("link", { name: "Dashboard" })).toHaveAttribute("aria-current", "true");
    expect(within(areas()).getByRole("link", { name: "Finanzen" })).not.toHaveAttribute("aria-current");
  });

  it("Dashboard eines Bereichs: Bereich markiert, als Favorit mit Bereichsnamen", async () => {
    mockApi({
      "GET /api/auth/me": () => [200, me(["*"])],
      "GET /api/menu": () => [200, MENU],
      "GET /api/me/preferences/nav.favorites": () => [200, { key: "nav.favorites", value: ["/dashboard/verkauf"] }],
    });
    renderPage(<Layout />, { path: "/*", url: "/dashboard/finanzen" });

    expect(await within(nav()).findByRole("link", { name: "Bank" })).not.toHaveAttribute("aria-current");
    expect(within(areas()).getByRole("link", { name: "Finanzen" })).toHaveAttribute("aria-current", "true");
    const favs = await within(nav()).findByRole("button", { name: "Favoriten" });
    const favBox = document.getElementById(favs.getAttribute("aria-controls")!)!;
    expect(within(favBox).getByRole("link", { name: "Dashboard Verkauf" })).toHaveAttribute("href", "/dashboard/verkauf");
  });

  it("heftet Seiten als Favoriten an und speichert sie", async () => {
    let saved: string[] = ["/bank"];
    const api = mockApi({
      "GET /api/auth/me": () => [200, me(["*"])],
      "GET /api/menu": () => [200, MENU],
      "GET /api/me/preferences/nav.favorites": () => [200, { key: "nav.favorites", value: saved }],
      "PUT /api/me/preferences/nav.favorites": (body) => {
        saved = (body as { value: string[] }).value;
        return [200, { key: "nav.favorites", value: saved }];
      },
    });
    renderPage(<Layout />, { path: "/*", url: "/rechnungen" });
    const user = userEvent.setup();

    const favs = await within(nav()).findByRole("button", { name: "Favoriten" });
    const favBox = () => document.getElementById(favs.getAttribute("aria-controls")!)!;
    expect(within(favBox()).getByRole("link", { name: "Bank" })).toBeInTheDocument();

    await user.click(within(nav()).getByRole("button", { name: "Zu Favoriten hinzufügen: Rechnungen" }));
    expect(await within(favBox()).findByRole("link", { name: "Rechnungen" })).toBeInTheDocument();
    expect(saved).toEqual(["/bank", "/rechnungen"]);
    expect(api).toHaveBeenCalledWith("/api/me/preferences/nav.favorites", expect.objectContaining({ method: "PUT" }));

    const remove = within(favBox()).getByRole("button", { name: "Aus Favoriten entfernen: Bank" });
    expect(remove).toHaveAttribute("aria-pressed", "true");
    await user.click(remove);
    expect(saved).toEqual(["/rechnungen"]);

    await user.click(favs);
    expect(favs).toHaveAttribute("aria-expanded", "false");
    expect(localStorage.getItem("auvo.nav.group.favoriten")).toBe("closed");
  });

  it("blendet das Untermenü aus, merkt sich das und öffnet es beim Wechsel des Bereichs", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["*"])], "GET /api/menu": () => [200, MENU] });
    const { router } = renderPage(<Layout />, { path: "/*", url: "/bank" });
    const user = userEvent.setup();

    await within(nav()).findByRole("link", { name: "Bank" });
    await user.click(screen.getByRole("button", { name: "Untermenü ausblenden" }));
    expect(localStorage.getItem("auvo.nav.collapsed")).toBe("1");
    expect(screen.queryByRole("navigation", { name: "Hauptnavigation" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Untermenü einblenden" })).toHaveAttribute("aria-expanded", "false");

    await user.click(within(areas()).getByRole("link", { name: "Verkauf" }));
    expect(router.state.location.pathname).toBe("/dashboard/verkauf");
    expect(within(nav()).getByRole("link", { name: "Rechnungen" })).toBeInTheDocument();
    expect(localStorage.getItem("auvo.nav.collapsed")).toBe("0");
  });

  it("zeigt den Namen des Bereichs als Tooltip bei Maus und Tastatur", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["*"])], "GET /api/menu": () => [200, MENU] });
    renderPage(<Layout />, { path: "/*", url: "/bank" });
    const user = userEvent.setup();

    const sales = await within(areas()).findByRole("link", { name: "Verkauf" });
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
    await user.hover(sales);
    expect(screen.getByRole("tooltip")).toHaveTextContent("Verkauf");
    await user.unhover(sales);
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();

    act(() => sales.focus());
    expect(screen.getByRole("tooltip")).toHaveTextContent("Verkauf");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });

  it("Seitenpfad in der Kopfzeile mit Bereich und Seite", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["*"])], "GET /api/menu": () => [200, MENU] });
    renderPage(<Layout />, { path: "/*", url: "/bank/konto/1" });

    const path = await screen.findByRole("navigation", { name: "Seitenpfad" });
    expect(await within(path).findByRole("link", { name: "Finanzen" })).toHaveAttribute("href", "/dashboard/finanzen");
    expect(within(path).getByRole("link", { name: "Bank" })).toHaveAttribute("href", "/bank");
  });
});

describe("Ansicht", () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.theme;
  });

  it("übernimmt die gespeicherte Ansicht und schaltet um", async () => {
    let saved = "light";
    mockApi({
      "GET /api/auth/me": () => [200, me(["*"])],
      "GET /api/me/preferences/ui.theme": () => [200, { key: "ui.theme", value: saved }],
      "PUT /api/me/preferences/ui.theme": (body) => {
        saved = (body as { value: string }).value;
        return [200, { key: "ui.theme", value: saved }];
      },
    });
    renderPage(<Layout />, { path: "/*", url: "/" });
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Dunkle Ansicht" }));
    expect(await screen.findByRole("button", { name: "Helle Ansicht" })).toBeInTheDocument();
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("auvo.theme")).toBe("dark"); // für den nächsten Start
    expect(saved).toBe("dark");
  });
});

const TREE: MenuEntry[] = [
  entry("Artikel", "/artikel", "warenwirtschaft", "Warenwirtschaft", 300),
  { ...entry("Warengruppen", "/artikel/warengruppen", "warenwirtschaft", "Warenwirtschaft", 300), parent: "/artikel" },
  entry("Lager", "/lager", "warenwirtschaft", "Warenwirtschaft", 300),
  { ...entry("Inventur", "/lager/inventur", "warenwirtschaft", "Warenwirtschaft", 300), parent: "/lager" },
  // Hauptpunkt fehlt (z. B. ohne Recht): normaler Eintrag
  { ...entry("Waisen", "/waisen", "warenwirtschaft", "Warenwirtschaft", 300), parent: "/gibtsnicht" },
];

describe("Unterpunkte", () => {
  beforeEach(() => localStorage.clear());

  it("klappt die Unterpunkte des aktiven Eintrags auf und markiert nur den Unterpunkt", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["*"])], "GET /api/menu": () => [200, TREE] });
    const { router } = renderPage(<Layout />, { path: "/*", url: "/artikel/warengruppen" });
    const user = userEvent.setup();

    const groups = await within(nav()).findByRole("link", { name: "Warengruppen" });
    expect(groups).toHaveAttribute("aria-current", "page");
    expect(within(nav()).getByRole("link", { name: "Artikel" })).not.toHaveAttribute("aria-current");
    const toggle = within(nav()).getByRole("button", { name: "Unterpunkte von Artikel zuklappen" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById(toggle.getAttribute("aria-controls")!)).toContainElement(groups);
    // Lager ist nicht aktiv: Inventur zugeklappt, per Pfeil aufklappbar
    expect(within(nav()).queryByRole("link", { name: "Inventur" })).not.toBeInTheDocument();
    expect(within(nav()).getByRole("link", { name: "Waisen" })).toBeInTheDocument();
    await user.click(within(nav()).getByRole("button", { name: "Unterpunkte von Lager aufklappen" }));
    expect(within(nav()).getByRole("link", { name: "Inventur" })).toBeInTheDocument();

    await user.click(toggle);
    expect(within(nav()).queryByRole("link", { name: "Warengruppen" })).not.toBeInTheDocument();
    await act(() => router.navigate("/lager/inventur"));
    expect(within(nav()).getByRole("link", { name: "Inventur" })).toHaveAttribute("aria-current", "page");
    expect(within(areas()).getByRole("link", { name: "Warenwirtschaft" })).toHaveAttribute("aria-current", "true");
  });
});

describe("PageTabs", () => {
  it("zeigt erlaubte Tabs als Links und markiert den aktiven", async () => {
    mockApi({ "GET /api/auth/me": () => [200, me(["users.manage"])] });
    const team = SYSTEM_SECTIONS.find((s) => s.key === "team")!;
    renderPage(<PageTabs label="Benutzer & Rechte" tabs={team.tabs} />, { path: "/system/gruppen" });

    const tabs = await screen.findByRole("navigation", { name: "Benutzer & Rechte" });
    expect(within(tabs).getByRole("link", { name: "Gruppen" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "Benutzer" })).not.toHaveAttribute("aria-current");
    expect(within(tabs).queryByRole("link", { name: "Rollen & Rechte" })).not.toBeInTheDocument();
  });
});
