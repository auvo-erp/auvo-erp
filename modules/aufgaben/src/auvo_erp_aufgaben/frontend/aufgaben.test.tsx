import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";

import { addDays, dueText, groupTasks, quickDays, type Task, today } from "./api";
import { PartyTasks, refTasks } from "./TasksCard";
import { TasksPage } from "./TasksPage";
import { DueWidget } from "./Widget";

function task(id: string, values: Partial<Task> = {}): Task {
  return {
    id,
    title: `Aufgabe ${id}`,
    note: null,
    due: null,
    due_time: null,
    important: false,
    repeat: null,
    party_id: null,
    party_name: null,
    ref_type: null,
    ref_id: null,
    ref_label: null,
    ref_path: null,
    followup: false,
    done_at: null,
    done_reason: null,
    ...values,
  };
}

function show(element: ReactNode, { open = [], done = [], permissions = ["*"], url = "/" }: { open?: Task[]; done?: Task[]; permissions?: string[]; url?: string } = {}) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const u = new URL(String(input), "http://localhost");
    let body: unknown = [];
    if (u.pathname === "/api/auth/me") body = { permissions, modules: ["aufgaben"], mfa: { state: "ok" } };
    else if (u.pathname.startsWith("/api/parties/")) body = { id: "p1", display_name: "Muster GmbH" };
    else if (init?.method && init.method !== "GET") body = task("neu", { title: "Gespeichert" });
    else if (u.pathname === "/api/aufgaben/tasks") {
      const tasks = u.searchParams.get("view") === "done" ? done : open;
      body = { today: today(), total: tasks.length, tasks };
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={createMemoryRouter([{ path: "/", element }], { initialEntries: [url] })} />
    </QueryClientProvider>,
  );
  return () =>
    fetch.mock.calls
      .filter(([, i]) => i?.method && i.method !== "GET")
      .map(([u, i]) => ({ url: String(u), method: i?.method, body: i?.body ? JSON.parse(String(i.body)) : null }));
}

describe("Datum", () => {
  it("rechnet über Monate, Jahre und die Zeitumstellung", () => {
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addDays("2026-03-28", 2)).toBe("2026-03-30");
    // Mittwoch, Sonntag, Montag → jeweils der kommende Montag
    expect(["2026-12-23", "2026-12-27", "2026-12-28"].map((d) => quickDays(d)[3].day)).toEqual(["2026-12-28", "2026-12-28", "2027-01-04"]);
  });

  it("ordnet nach Fälligkeit, die Woche endet am Sonntag", () => {
    const days = ["2026-12-22", "2026-12-23", "2026-12-27", "2026-12-28", null];
    const groups = groupTasks(days.map((due, i) => task(String(i), { due })), "2026-12-23");
    expect(groups.map((g) => [g.label, g.tasks.length])).toEqual([
      ["Überfällig", 1],
      ["Heute", 1],
      ["Diese Woche", 1],
      ["Später", 1],
      ["Ohne Datum", 1],
    ]);
    expect(dueText({ due: "2026-12-24", due_time: "09:30:00" }, "2026-12-23")).toBe("Morgen, 09:30 Uhr");
  });
});

describe("Aufgaben", () => {
  it("legt mit schneller Fälligkeit an und prüft den Titel", async () => {
    const sent = show(<TasksPage />);
    const form = await screen.findByRole("form", { name: "Neue Aufgabe" });
    await userEvent.click(within(form).getByRole("button", { name: "Speichern" }));
    expect(within(form).getByText("Was ist zu tun?")).toBeInTheDocument();
    expect(sent()).toHaveLength(0);
    await userEvent.type(within(form).getByLabelText("Aufgabe"), "Anrufen");
    await userEvent.click(within(form).getByRole("button", { name: "Morgen" }));
    await userEvent.click(within(form).getByRole("button", { name: "Speichern" }));
    await screen.findByText("Gespeichert: Gespeichert");
    expect(sent()[0]).toMatchObject({ method: "POST", body: { title: "Anrufen", due: addDays(today(), 1), repeat: null } });
  });

  it("verlangt für die Wiederholung ein Datum", async () => {
    const sent = show(<TasksPage />);
    await userEvent.type(await screen.findByLabelText("Aufgabe"), "Warten");
    await userEvent.selectOptions(screen.getByLabelText("Wiederholen"), "weekly");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    expect(screen.getByText("Eine Wiederholung braucht ein Datum")).toBeInTheDocument();
    expect(sent()).toHaveLength(0);
  });

  it("übernimmt den Kunden aus der Kundenakte", async () => {
    const sent = show(<TasksPage />, { url: "/?kunde=p1" });
    await screen.findByText("Muster GmbH");
    await userEvent.type(screen.getByLabelText("Aufgabe"), "Anrufen");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(sent()[0]?.body.party_id).toBe("p1"));
  });

  it("hakt ab, verschiebt mit einem Tipp und ändert", async () => {
    const sent = show(<TasksPage />, { open: [task("a", { due: addDays(today(), -2), note: "Öl" })] });
    expect(await screen.findByRole("heading", { name: "Überfällig" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Verschieben: Aufgabe a" }));
    const panel = screen.getByRole("group", { name: "Verschieben: Aufgabe a" });
    await userEvent.click(within(panel).getByRole("button", { name: "Morgen" }));
    await waitFor(() => expect(sent()).toHaveLength(1));
    expect(sent()[0]).toMatchObject({ url: "/api/aufgaben/tasks/a/move", body: { due: addDays(today(), 1) } });
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "Erledigt: Aufgabe a" })).toBeEnabled());
    await userEvent.click(screen.getByRole("checkbox", { name: "Erledigt: Aufgabe a" }));
    await waitFor(() => expect(sent()[1]?.url).toBe("/api/aufgaben/tasks/a/done"));
    await userEvent.click(screen.getByRole("button", { name: "Bearbeiten: Aufgabe a" }));
    const form = screen.getByRole("form", { name: "Aufgabe ändern" });
    expect(within(form).getByLabelText("Notiz")).toHaveValue("Öl");
    await userEvent.click(within(form).getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(sent()[2]).toMatchObject({ method: "PUT", url: "/api/aufgaben/tasks/a" }));
  });

  it("ohne Schreibrecht nur ansehen", async () => {
    show(<TasksPage />, { open: [task("a")], permissions: ["aufgaben.read"] });
    expect(await screen.findByRole("checkbox", { name: "Erledigt: Aufgabe a" })).toBeDisabled();
    expect(screen.queryByRole("form")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Bearbeiten|Löschen|Verschieben/ })).not.toBeInTheDocument();
  });
});

describe("Karten und Widget", () => {
  it("legt am Beleg mit Bezug an und zeigt Erledigtes mit Grund", async () => {
    const Tab = refTasks("angebote.quote");
    const sent = show(<Tab id="q1" />, {
      done: [task("b", { done_at: "2026-12-20T10:00:00Z", done_reason: "Angebot angenommen" })],
    });
    expect(await screen.findByText(/Angebot angenommen/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Aufgabe" }));
    await userEvent.type(screen.getByLabelText("Aufgabe"), "Nachhaken");
    await userEvent.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(sent()[0]?.body).toMatchObject({ ref_type: "angebote.quote", ref_id: "q1", title: "Nachhaken" }));
  });

  it("zeigt in der Kundenakte ohne Aufgaben keine Karte", async () => {
    show(
      <div data-testid="akte">
        <PartyTasks partyId="p1" />
      </div>,
    );
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(3));
    expect(screen.getByTestId("akte")).toBeEmptyDOMElement();
  });

  it("Widget zeigt Fälliges oder einen Hinweis", async () => {
    show(<DueWidget config={{}} w={6} h={4} />);
    expect(await screen.findByText("Heute ist nichts fällig.")).toBeInTheDocument();
  });
});
