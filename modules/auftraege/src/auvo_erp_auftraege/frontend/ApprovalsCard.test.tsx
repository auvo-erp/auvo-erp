import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import type { Approval, Approvals, Order, OrderFile, PartyDetail } from "./api";
import { ApprovalsCard } from "./ApprovalsCard";

const file = (id: string, filename: string, content_type: string, kind: OrderFile["kind"] = "print"): OrderFile => ({
  id, kind, filename, content_type, size: 2048, note: null, created_at: "2026-12-28T10:00:00Z",
});
const FILES = [file("f1", "motiv.pdf", "application/pdf", "approval"), file("f2", "logo.ai", "application/postscript"), file("f3", "foto.png", "image/png")];
const ORDER = { id: "o1", number: "AT1", subject: "Vereinsshirts", status: "confirmed", contact_id: null } as unknown as Order;
const PARTY = { email: "kunde@example.com", contacts: [] } as unknown as PartyDetail;
const WAITING: Approval = {
  id: "a1", version: 1, status: "waiting", message: null, sent_to: "kunde@example.com", created_at: "2026-12-28T10:00:00Z", opened_at: null,
  answered_at: null, answered_name: null, comment: null, via_portal: false, files: [{ order_file_id: "f1", filename: "motiv.pdf", sha256: "x" }],
};

function show(state: Approvals, { order = ORDER, canWrite = true, post = [201, state] as [number, unknown] } = {}) {
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const [status, body] = init?.method === "POST" ? post : String(input).includes("/approvals") ? [200, state] : [200, null];
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetch);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ApprovalsCard order={order} party={PARTY} files={FILES} canWrite={canWrite} />
    </QueryClientProvider>,
  );
  return () => fetch.mock.calls.filter(([, i]) => i?.method === "POST").map(([p, i]) => [String(p), JSON.parse(String(i?.body))]);
}

afterEach(() => vi.unstubAllGlobals());

it("sendet die gewählten Dateien mit Link", async () => {
  const posts = show({ label: "Planfreigabe", portal: true, items: [] });
  await userEvent.click(await screen.findByRole("button", { name: "Zur Freigabe senden" }));
  // als „Freigabe“ abgelegte Datei ist vorgewählt, was der Browser nicht zeigt, fehlt
  expect(screen.getByLabelText("motiv.pdf")).toBeChecked();
  expect(screen.queryByLabelText("logo.ai")).not.toBeInTheDocument();
  await userEvent.click(screen.getByLabelText("foto.png"));
  await userEvent.type(screen.getByLabelText("Hinweis im Portal"), "Bitte Farbe prüfen");
  await userEvent.click(screen.getByRole("button", { name: "Senden" }));
  await waitFor(() => expect(posts()).toHaveLength(1));
  const [path, body] = posts()[0]!;
  expect(path).toBe("/api/auftraege/orders/o1/approvals");
  expect(body).toMatchObject({ file_ids: ["f1", "f3"], message: "Bitte Farbe prüfen", mail: { to: ["kunde@example.com"], bcc_me: true, subject: "Bitte freigeben: Vereinsshirts (Auftrag AT1)" } });
  expect(body.mail.body).toContain("{link}");
  await waitFor(() => expect(screen.queryByLabelText("Betreff")).not.toBeInTheDocument());
});

it("zeigt Fehler am Feld und lässt das Formular offen", async () => {
  show({ label: "Planfreigabe", portal: true, items: [] }, { post: [422, { detail: [{ loc: ["body", "mail", "to", 0], msg: "Ungültige Adresse", type: "value_error" }] }] });
  await userEvent.click(await screen.findByRole("button", { name: "Zur Freigabe senden" }));
  await userEvent.click(screen.getByRole("button", { name: "Senden" }));
  await waitFor(() => expect(screen.getByLabelText("An")).toHaveAccessibleDescription(/Ungültige Adresse/));
});

it("trägt ohne Portal eine Antwort ein", async () => {
  const posts = show({ label: "Planfreigabe", portal: false, items: [] });
  await userEvent.click(await screen.findByRole("button", { name: "Freigabe eintragen" }));
  expect(screen.queryByRole("button", { name: "Zur Freigabe senden" })).not.toBeInTheDocument();
  expect(screen.getByLabelText("logo.ai")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Wer hat geantwortet?"), "Kim Brandt");
  await userEvent.click(screen.getByRole("button", { name: "Eintragen" }));
  await waitFor(() => expect(posts()).toEqual([["/api/auftraege/orders/o1/approvals", { file_ids: ["f1"], answer: { status: "approved", name: "Kim Brandt", comment: null } }]]));
});

it("zeigt Fassungen mit Stand und beantwortet eine offene", async () => {
  const old: Approval = { ...WAITING, id: "a0", status: "changes", answered_at: "2026-12-27T10:00:00Z", answered_name: "Kim Brandt", comment: "Logo größer", via_portal: true, files: [{ order_file_id: null, filename: "alt.pdf", sha256: "y" }] };
  const posts = show({ label: "Planfreigabe", portal: true, items: [{ ...WAITING, version: 2 }, old] });
  expect(await screen.findByText("Freigabe offen")).toBeInTheDocument();
  expect(screen.getByText(/noch nicht geöffnet/)).toBeInTheDocument();
  expect(screen.getByText("Überholt")).toBeInTheDocument();
  expect(screen.getByText("Logo größer")).toBeInTheDocument();
  expect(screen.getByText("alt.pdf (gelöscht)")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Antwort eintragen" }));
  await userEvent.selectOptions(screen.getByLabelText("Antwort"), "Änderung nötig");
  await userEvent.type(screen.getByLabelText("Wer hat geantwortet?"), "Kim");
  await userEvent.click(screen.getByRole("button", { name: "Eintragen" }));
  await waitFor(() => expect(posts()).toEqual([["/api/auftraege/approvals/a1/answer", { status: "changes", name: "Kim", comment: null }]]));
});

it("zeigt ohne Schreibrecht nur an", async () => {
  show({ label: "Planfreigabe", portal: true, items: [WAITING] }, { canWrite: false });
  expect(await screen.findByText("Fassung 1")).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});
