import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { TransferOrder, TransferStep, TransferView } from "./api";
import { TransferSend } from "./TransferSend";

const ORDER: TransferOrder = {
  id: "o1",
  status: "accepted",
  recipient: "Textil Nord GmbH",
  amount: "29.15",
  account_name: "Girokonto",
  payee: null,
  message: null,
  created_at: "2026-12-29T10:00:00Z",
  created_by: "Kim",
  resolved: false,
  transfer_id: "t1",
};
const VIEW: TransferView = {
  ready: true,
  accounts: [{ id: "a1", name: "Girokonto", iban: "DE89370400440532013000" }],
  limit: "1000",
  recipient: "Textil Nord GmbH",
  iban: "DE75512108001245126199",
  amount: "29.15",
  reference: "RE-4711",
  problem: null,
  order: null,
};
const STEP: TransferStep = {
  session: "s1",
  ask: "approve",
  text: "",
  options: [],
  image: null,
  waiting: false,
  payee: { result: "match", name: null },
  order: null,
  orders: [],
};

function show(view: Partial<TransferView>, replies: [number, unknown, Partial<TransferView>?][] = []) {
  const calls: { path: string; method: string; body: unknown }[] = [];
  let current = { ...VIEW, ...view };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      let reply: [number, unknown] = [200, current];
      if (method !== "GET") {
        calls.push({
          path: new URL(String(input), "http://localhost").pathname,
          method,
          body: init?.body ? JSON.parse(String(init.body)) : null,
        });
        const [status, body, after] = replies.shift() ?? [200, {}];
        current = { ...current, ...after };
        reply = [status, body];
      }
      return new Response(JSON.stringify(reply[1]), { status: reply[0], headers: { "Content-Type": "application/json" } });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { container } = render(
    <QueryClientProvider client={client}>
      <TransferSend id="t1" />
    </QueryClientProvider>,
  );
  return { calls, container };
}

afterEach(() => vi.unstubAllGlobals());

describe("Überweisen über FinTS", () => {
  it("sendet mit PIN, wartet auf die Freigabe und zeigt das Ergebnis", async () => {
    const user = userEvent.setup();
    const { calls } = show({}, [
      [200, STEP],
      [200, { ...STEP, session: null, ask: null, order: ORDER }, { order: ORDER }],
    ]);
    const send = await screen.findByRole("button", { name: /29,15.*senden/ });
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText("PIN des Online-Bankings"), "98765");
    await user.click(send);
    expect(await screen.findByText(/passen laut Bank zusammen/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Ich habe freigegeben" }));
    expect(await screen.findByText(/Von der Bank angenommen/)).toBeInTheDocument();
    expect(screen.queryByLabelText("PIN des Online-Bankings")).not.toBeInTheDocument();
    expect(calls).toEqual([
      { path: "/api/bank/transfers/t1/start", method: "POST", body: { pin: "98765", account_id: "a1" } },
      { path: "/api/bank/transfers/sessions/s1", method: "POST", body: { answer: "" } },
    ]);
  });

  it("verlangt bei ähnlichem Namen eine Bestätigung", async () => {
    const user = userEvent.setup();
    const { calls } = show({}, [
      [200, { ...STEP, ask: "payee", text: "Hinweis der Bank", payee: { result: "close", name: "Textil Nord KG" } }],
      [200, STEP],
    ]);
    await user.type(await screen.findByLabelText("PIN des Online-Bankings"), "98765");
    await user.click(screen.getByRole("button", { name: /senden/ }));
    expect(await screen.findByText("Textil Nord KG")).toBeInTheDocument();
    expect(screen.getByText("Hinweis der Bank")).toBeInTheDocument();
    const go = screen.getByRole("button", { name: "Trotzdem überweisen" });
    expect(go).toBeDisabled();
    await user.click(screen.getByRole("checkbox"));
    await user.click(go);
    expect(await screen.findByRole("button", { name: "Ich habe freigegeben" })).toBeInTheDocument();
    expect(calls[1]?.body).toEqual({ answer: "ok" });
  });

  it("sperrt eine unklare Überweisung, bis sie geklärt ist", async () => {
    // ohne DialogProvider fragt useDialog über window.confirm
    const confirm = vi.fn(() => true);
    vi.stubGlobal("confirm", confirm);
    const user = userEvent.setup();
    const { calls } = show({ order: { ...ORDER, status: "unclear", message: "Verbindung abgebrochen" } }, [
      [200, ORDER, { order: { ...ORDER, status: "rejected", resolved: true } }],
    ]);
    expect(await screen.findByRole("alert")).toHaveTextContent("Verbindung abgebrochen");
    expect(screen.queryByRole("button", { name: /senden/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Wurde nicht ausgeführt" }));
    expect(await screen.findByRole("button", { name: /senden/ })).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledOnce();
    expect(calls).toEqual([{ path: "/api/bank/transfers/t1/resolve", method: "POST", body: { executed: false } }]);
  });

  it("nennt das Hindernis statt des Formulars", async () => {
    show({ problem: "Der Betrag liegt über dem Höchstbetrag" });
    expect(await screen.findByText(/Höchstbetrag/)).toBeInTheDocument();
    expect(screen.queryByLabelText("PIN des Online-Bankings")).not.toBeInTheDocument();
  });
});
