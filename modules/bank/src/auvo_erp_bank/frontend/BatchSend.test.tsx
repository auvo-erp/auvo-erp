import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { BatchItem, BatchView, PayeeCheck, TransferOrder, TransferStep } from "./api";
import { BatchSend } from "./BatchSend";

const NAMES = ["Textil Nord GmbH", "Druckfarben Süd GmbH", "Kartonagen West GmbH"];

function order(n: number, status: TransferOrder["status"], result: PayeeCheck["result"] = "match"): TransferOrder {
  return {
    id: `o${n}`,
    transfer_id: `t${n}`,
    status,
    recipient: NAMES[n],
    amount: "29.15",
    account_name: "Girokonto",
    payee: { result, name: null },
    message: status === "rejected" ? `Der Name passt laut Bank nicht zur IBAN: ${NAMES[1]}` : null,
    created_at: "2026-12-30T10:00:00Z",
    created_by: "Kim",
    resolved: false,
  };
}
const item = (n: number, values: Partial<BatchItem> = {}): BatchItem => ({
  id: `t${n}`,
  recipient: NAMES[n],
  iban: "DE75512108001245126199",
  amount: "29.15",
  reference: `RE-${n}`,
  problem: null,
  order: null,
  ...values,
});
const VIEW: BatchView = {
  ready: true,
  accounts: [{ id: "a1", name: "Girokonto", iban: "DE89370400440532013000" }],
  limit: "3000",
  items: [item(0), item(1), item(2)],
};
const step = (orders: TransferOrder[], values: Partial<TransferStep> = {}): TransferStep => ({
  session: "s1",
  ask: "approve",
  text: "",
  options: [],
  image: null,
  waiting: false,
  payee: null,
  order: orders[0],
  orders,
  ...values,
});

function show(view: Partial<BatchView>, replies: [unknown, BatchItem[]?][] = []) {
  const calls: { path: string; body: unknown }[] = [];
  let current = { ...VIEW, ...view };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      let body: unknown = current;
      if (init?.method === "POST") {
        calls.push({ path: new URL(String(input), "http://localhost").pathname, body: JSON.parse(String(init.body)) });
        const [answer, items] = replies.shift() ?? [{}];
        body = answer;
        if (items) current = { ...current, items };
      }
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <BatchSend id="b1" />
    </QueryClientProvider>,
  );
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("Sammelauftrag über FinTS", () => {
  it("sendet alle mit einer Freigabe und zeigt Anzahl und Summe", async () => {
    const user = userEvent.setup();
    const sending = [0, 1, 2].map((n) => order(n, "sending"));
    const done = [0, 1, 2].map((n) => order(n, "accepted"));
    const calls = show({}, [
      [step(sending)],
      [step(done, { ask: null, session: null }), done.map((o, n) => item(n, { order: o }))],
    ]);
    await user.type(await screen.findByLabelText("PIN des Online-Bankings"), "98765");
    await user.click(screen.getByRole("button", { name: /3 Überweisungen senden, 87,45/ }));
    expect(await screen.findByText(/3 Überweisungen, zusammen 87,45/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Ich habe freigegeben" }));
    expect(await screen.findAllByText("von der Bank angenommen")).toHaveLength(3);
    expect(screen.queryByLabelText("PIN des Online-Bankings")).not.toBeInTheDocument();
    expect(calls).toEqual([
      { path: "/api/bank/transfer-batches/b1/start", body: { pin: "98765", account_id: "a1", transfer_ids: ["t0", "t1", "t2"] } },
      { path: "/api/bank/transfers/sessions/s1", body: { answer: "" } },
    ]);
  });

  it("lässt nach einem falschen Namen diesen Lieferanten weg", async () => {
    const user = userEvent.setup();
    const calls = show({
      items: [
        item(0, { order: order(0, "rejected") }),
        item(1, { order: order(1, "rejected", "none") }),
        item(2, { order: order(2, "rejected") }),
      ],
    });
    expect(await screen.findByText(/passt laut Bank nicht zur IBAN: Druckfarben/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: `${NAMES[1]} mitsenden` })).not.toBeChecked();
    await user.type(screen.getByLabelText("PIN des Online-Bankings"), "98765");
    await user.click(screen.getByRole("button", { name: /2 Überweisungen senden/ }));
    expect(calls[0]?.body).toMatchObject({ transfer_ids: ["t0", "t2"] });
  });

  it("nennt Abweichungen je Empfänger und verlangt eine Bestätigung", async () => {
    const user = userEvent.setup();
    const orders = [order(0, "check"), { ...order(1, "check"), payee: { result: "close" as const, name: "Farben Süd KG" } }];
    show({ items: [item(0), item(1)] }, [[step(orders, { ask: "payee", text: "Hinweis der Bank" })]]);
    await user.type(await screen.findByLabelText("PIN des Online-Bankings"), "98765");
    await user.click(screen.getByRole("button", { name: /senden/ }));
    expect(await screen.findByText("Farben Süd KG")).toBeInTheDocument();
    expect(screen.getByText("Hinweis der Bank")).toBeInTheDocument();
    const go = screen.getByRole("button", { name: "Trotzdem überweisen" });
    expect(go).toBeDisabled();
    await user.click(screen.getByRole("checkbox"));
    expect(go).toBeEnabled();
  });

  it("klärt unklare Überweisungen zusammen oder einzeln", async () => {
    vi.stubGlobal("confirm", vi.fn(() => true));
    const user = userEvent.setup();
    const items = [0, 1, 2].map((n) => item(n, { order: order(n, "unclear") }));
    const calls = show({ items }, [
      [order(1, "accepted"), [items[0], item(1, { order: order(1, "accepted") }), items[2]]],
      [{}],
    ]);
    const alert = await screen.findByRole("alert");
    expect(screen.queryByLabelText("PIN des Online-Bankings")).not.toBeInTheDocument();
    await user.click(within(alert).getByRole("button", { name: `${NAMES[1]}: wurde ausgeführt` }));
    expect(await screen.findByText("von der Bank angenommen")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Keine ausgeführt" }));
    await vi.waitFor(() =>
      expect(calls).toEqual([
        { path: "/api/bank/transfers/t1/resolve", body: { executed: true } },
        { path: "/api/bank/transfer-batches/b1/resolve", body: { executed: false } },
      ]),
    );
  });

  it("sperrt über dem Höchstbetrag und bei weniger als zwei", async () => {
    const user = userEvent.setup();
    show({ limit: "80", items: [item(0), item(1), item(2)] });
    expect(await screen.findByText(/über dem Höchstbetrag je Sammelauftrag/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("PIN des Online-Bankings"), "98765");
    expect(screen.getByRole("button", { name: /senden/ })).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: `${NAMES[0]} mitsenden` }));
    expect(screen.getByRole("button", { name: /2 Überweisungen senden/ })).toBeEnabled();
    await user.click(screen.getByRole("checkbox", { name: `${NAMES[1]} mitsenden` }));
    expect(screen.getByText(/mindestens zwei Überweisungen/)).toBeInTheDocument();
  });
});
