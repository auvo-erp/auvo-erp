import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { mockApi, renderPage } from "../../test/api";
import { ME } from "../../test/data";
import { PartyList, SupplierList } from "./PartyList";

const EMPTY = { items: [], total: 0, limit: 50, offset: 0 };
const listCalls = (api: ReturnType<typeof mockApi>) =>
  api.mock.calls.map(([url]) => String(url)).filter((u) => u.startsWith("/api/parties"));

describe("Kunden und Lieferanten", () => {
  it("Kunden: alle außer reinen Lieferanten, Filter ohne Lieferanten", async () => {
    const api = mockApi({ "GET /api/auth/me": () => [200, ME], "GET /api/parties": () => [200, EMPTY] });
    renderPage(<PartyList />, { path: "/kunden" });

    expect(await screen.findByRole("heading", { name: "Kunden" })).toBeInTheDocument();
    await waitFor(() => expect(listCalls(api).some((u) => u.includes("no_pure_suppliers=true"))).toBe(true));
    const chips = screen.getByRole("group", { name: "Rolle" });
    expect(chips).toHaveTextContent("AlleKundenInteressenten");
  });

  it("Lieferanten: nur Lieferanten, Neu legt einen Lieferanten an", async () => {
    const api = mockApi({ "GET /api/auth/me": () => [200, ME], "GET /api/parties": () => [200, EMPTY] });
    renderPage(<SupplierList />, { path: "/lieferanten" });

    expect(await screen.findByRole("heading", { name: "Lieferanten" })).toBeInTheDocument();
    await waitFor(() => expect(listCalls(api).some((u) => u.includes("role=supplier"))).toBe(true));
    expect(listCalls(api).some((u) => u.includes("no_pure_suppliers"))).toBe(false);
    expect(screen.queryByRole("group", { name: "Rolle" })).not.toBeInTheDocument();
    expect(await screen.findByText("Noch keine Einträge. Lege den ersten Lieferanten an.")).toBeInTheDocument();
  });

  it("alte Adresse mit Filter Lieferanten führt zur Lieferantenliste", async () => {
    mockApi({ "GET /api/auth/me": () => [200, ME], "GET /api/parties": () => [200, EMPTY] });
    const { router } = renderPage(<PartyList />, { path: "/kunden", url: "/kunden?rolle=supplier" });
    await waitFor(() => expect(router.state.location.pathname).toBe("/lieferanten"));
  });
});
