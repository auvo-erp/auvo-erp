import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DocumentFlow, FlowDoc, FlowStep } from "../api/flow";
import { OpenEndsWidget } from "../dashboard/OpenEnds";
import { mockApi, renderPage } from "../test/api";
import { DialogProvider } from "./dialog";
import { FlowBar, FlowTab } from "./DocumentFlow";

const step = (label: string, values: Partial<FlowStep> = {}): FlowStep => ({
  key: label,
  label,
  current: false,
  number: null,
  path: null,
  state: null,
  tone: "neutral",
  more: 0,
  action: null,
  ...values,
});
const doc = (id: string, values: Partial<FlowDoc> = {}): FlowDoc => ({
  kind: "rechnungen.invoice",
  id,
  label: "Rechnung",
  path: `/rechnungen/${id}`,
  number: `R-${id}`,
  subtitle: "Brandt GmbH",
  day: "2026-03-14",
  amount: "119.00",
  net: false,
  status: "Offen",
  tone: "info",
  hint: null,
  ...values,
});

const FLOW: DocumentFlow = {
  steps: [
    step("Angebot", { number: "AN-1", path: "/angebote/a", state: "Angenommen", tone: "good" }),
    step("Auftrag", { number: "AU-1", path: "/auftraege/o", state: "Erledigt", current: true, more: 1 }),
    step("Lieferschein"),
    step("Rechnung", { action: { label: "Rechnung erstellen", path: "/rechnungen/neu?auftrag=o" } }),
  ],
  groups: [
    { key: "sales", label: "Verkauf", docs: [doc("o", { kind: "auftraege.order", label: "Auftrag", number: "AU-1" })] },
    {
      key: "purchase",
      label: "Einkauf",
      docs: [doc("p", { kind: "bestellungen.order", label: "Bestellung", path: "/bestellungen/p", number: "BE-1", net: true, hint: "für mehrere Aufträge" })],
    },
  ],
  hints: [{ text: "Auftrag erledigt, aber noch keine Rechnung", number: "AU-1", path: "/auftraege/o" }],
};

afterEach(() => vi.unstubAllGlobals());

describe("Belegfluss", () => {
  it("Leiste: Links, aktueller Schritt, fehlende blass, nächster Schritt", async () => {
    mockApi({ "GET /api/flow/auftraege.order/o": () => [200, FLOW] });
    renderPage(<FlowBar kind="auftraege.order" id="o" />);
    const bar = await screen.findByRole("navigation", { name: "Belegfluss" });
    const items = within(bar).getAllByRole("listitem");
    expect(items.map((i) => i.getAttribute("aria-current"))).toEqual([null, "step", null, null]);
    expect(within(items[0]).getByRole("link")).toHaveAttribute("href", "/angebote/a");
    expect(items[0]).toHaveTextContent("AngebotAN-1Angenommen");
    expect(items[1]).toHaveTextContent("+1");
    expect(within(items[2]).queryByRole("link")).toBeNull();
    expect(items[2]).toHaveTextContent("noch nicht");
    expect(within(items[3]).getByRole("link", { name: "Rechnung erstellen" })).toHaveAttribute("href", "/rechnungen/neu?auftrag=o");
  });

  it("Leiste fehlt, wenn die Abfrage scheitert", async () => {
    const fetch = mockApi({ "GET /api/flow/auftraege.order/o": () => [404, { detail: "Beleg nicht gefunden" }] });
    renderPage(<FlowBar kind="auftraege.order" id="o" />);
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("Tab: Hinweise und Belege je Bereich, der eigene ohne Link", async () => {
    mockApi({ "GET /api/flow/auftraege.order/o": () => [200, FLOW] });
    renderPage(<FlowTab kind="auftraege.order" id="o" />);
    expect(await screen.findByText(/Auftrag erledigt, aber noch keine Rechnung/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Einkauf" })).toBeInTheDocument();
    expect(screen.getByText("dieser Beleg")).toBeInTheDocument();
    const order = screen.getByRole("link", { name: /Bestellung/ });
    expect(order).toHaveAttribute("href", "/bestellungen/p");
    expect(order.closest("li")).toHaveTextContent(/für mehrere Aufträge.*119,00.*netto/);
  });
});

describe("Offene Enden", () => {
  const props = { w: 6, h: 5 };

  it("Punkte mit Anzahl und ältesten Belegen", async () => {
    const fetch = mockApi({
      "GET /api/flow/open-ends": () => [
        200,
        { groups: [{ key: "a", label: "Auftrag erledigt, aber noch keine Rechnung", total: 7, docs: [doc("1")] }], failed: ["Kaputt"] },
      ],
    });
    renderPage(<OpenEndsWidget {...props} config={{ since: "2026-04-01", count: 1 }} />);
    expect(await screen.findByRole("heading", { name: /noch keine Rechnung 7/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /R-1 Brandt GmbH/ })).toHaveAttribute("href", "/rechnungen/1");
    expect(screen.getByText(/und 6 weitere/)).toBeInTheDocument();
    expect(screen.getByText(/Nicht geprüft: Kaputt/)).toBeInTheDocument();
    expect(String(fetch.mock.calls[0][0])).toContain("since=2026-04-01&limit=1");
  });

  it("„Passt so“ blendet aus, „Wieder anzeigen“ holt zurück", async () => {
    let hidden = false;
    const label = "Ware ist da";
    const fetch = mockApi({
      "GET /api/flow/open-ends/hidden": () => [
        200,
        [{ rule: "b.x", label, can_restore: true, doc: doc("1"), reason: "Kleinteile", hidden_by: "Chef", hidden_at: "2026-12-27T10:00:00Z" }],
      ],
      "GET /api/flow/open-ends": () => [
        200,
        { groups: hidden ? [] : [{ key: "b.x", label, total: 1, can_hide: true, docs: [doc("1")] }], failed: [], hidden: hidden ? 1 : 0 },
      ],
      "POST /api/flow/open-ends/hidden": () => ((hidden = true), [204, null]),
      "DELETE /api/flow/open-ends/hidden/b.x/1": () => ((hidden = false), [204, null]),
    });
    renderPage(
      <DialogProvider>
        <OpenEndsWidget {...props} config={{}} />
      </DialogProvider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Passt so: R-1" }));
    await userEvent.type(screen.getByLabelText(/Grund/), "Kleinteile");
    await userEvent.click(screen.getByRole("button", { name: "Passt so" }));
    await userEvent.click(await screen.findByRole("button", { name: "Ausgeblendete" }));
    expect(await screen.findByText(/Ware ist da · Kleinteile · Chef, 27.12.2026/)).toBeInTheDocument();
    const post = fetch.mock.calls.find((c) => (c[1] as RequestInit | undefined)?.method === "POST");
    expect(JSON.parse(String((post?.[1] as RequestInit | undefined)?.body))).toEqual({ rule: "b.x", doc_id: "1", reason: "Kleinteile" });
    await userEvent.click(screen.getByRole("button", { name: "Wieder anzeigen: R-1" }));
    expect(await screen.findByRole("heading", { name: /Ware ist da 1/ })).toBeInTheDocument();
  });

  it("nichts offen; ohne gültiges Datum gilt der Standard", async () => {
    mockApi({ "GET /api/flow/open-ends": () => [200, { groups: [], failed: [] }] });
    renderPage(<OpenEndsWidget {...props} config={{ since: "" }} />);
    expect(await screen.findByText("Nichts offen, gesucht ab 01.01.2026.")).toBeInTheDocument();
  });
});
