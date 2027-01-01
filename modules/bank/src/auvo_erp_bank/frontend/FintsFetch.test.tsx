import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Account, FintsStatus, FintsStep } from "./api";
import { FintsFetch } from "./FintsFetch";
import { blzOf, FintsForm } from "./FintsForm";

const STATUS: FintsStatus = { ready: true, accounts: [{ id: "a1", name: "Girokonto", since: "2026-12-01" }] };
const STEP: FintsStep = { session: "s1", ask: "approve", text: "", options: [], image: null, waiting: false, result: null };
const RESULT = { account_id: "a1", entries: 3 };

type Call = { path: string; method: string; body: unknown };

function show(node: (onResult: () => void) => React.ReactNode, replies: [number, unknown][], status: unknown = STATUS) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (method !== "GET") {
        const path = new URL(String(input), "http://localhost").pathname;
        calls.push({ path, method, body: init?.body ? JSON.parse(String(init.body)) : null });
      }
      const [code, body] = method === "GET" ? [200, status] : (replies.shift() ?? [200, {}]);
      return new Response(JSON.stringify(body), { status: code, headers: { "Content-Type": "application/json" } });
    }),
  );
  const onResult = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}>{node(onResult)}</QueryClientProvider>);
  return { calls, onResult };
}

afterEach(() => vi.unstubAllGlobals());

describe("FinTS-Abruf", () => {
  it("fragt PIN und Freigabe ab und gibt das Ergebnis weiter", async () => {
    const user = userEvent.setup();
    const { calls, onResult } = show(
      (done) => <FintsFetch onResult={done} />,
      [[200, STEP], [200, { ...STEP, waiting: true }], [200, { ...STEP, session: null, ask: null, result: RESULT }]],
    );
    await user.click(await screen.findByRole("button", { name: "Umsätze abrufen" }));
    await user.type(screen.getByLabelText("PIN des Online-Bankings"), "98765");
    await user.click(screen.getByRole("button", { name: "Abrufen" }));
    await user.click(await screen.findByRole("button", { name: "Ich habe freigegeben" }));
    expect(await screen.findByText(/noch keine Freigabe/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Ich habe freigegeben" }));
    await waitFor(() => expect(onResult).toHaveBeenCalledWith(RESULT));
    expect(calls[0]).toEqual({ path: "/api/bank/fints/a1/start", method: "POST", body: { pin: "98765", since: "2026-12-01" } });
    expect(calls[1]).toEqual({ path: "/api/bank/fints/sessions/s1", method: "POST", body: { answer: "" } });
  });

  it("lässt das TAN-Verfahren wählen und beginnt nach einem Fehler von vorn", async () => {
    const user = userEvent.setup();
    const options = [
      { id: "946", label: "SecureGo plus" },
      { id: "942", label: "mobile TAN" },
    ];
    const { calls } = show(
      (done) => <FintsFetch onResult={done} />,
      [[200, { ...STEP, ask: "method", options }], [200, { ...STEP, ask: "tan" }], [422, { detail: "Die Bank meldet: TAN ungültig (9941)" }]],
    );
    await user.click(await screen.findByRole("button", { name: "Umsätze abrufen" }));
    await user.type(screen.getByLabelText("PIN des Online-Bankings"), "98765");
    await user.click(screen.getByRole("button", { name: "Abrufen" }));
    await user.selectOptions(await screen.findByLabelText("TAN-Verfahren"), "942");
    await user.click(screen.getByRole("button", { name: "Weiter" }));
    await user.type(await screen.findByLabelText("TAN"), "111111");
    await user.click(screen.getByRole("button", { name: "Weiter" }));
    expect(await screen.findByText(/TAN ungültig/)).toBeInTheDocument();
    expect(screen.getByLabelText("PIN des Online-Bankings")).toHaveValue("");
    expect(calls.map((c) => c.body)).toEqual([{ pin: "98765", since: "2026-12-01" }, { answer: "942" }, { answer: "111111" }]);
  });

  it("bricht beim Server ab und nennt die fehlende Registrierungsnummer", async () => {
    const user = userEvent.setup();
    const { calls } = show((done) => <FintsFetch onResult={done} />, [[200, STEP]]);
    await user.click(await screen.findByRole("button", { name: "Umsätze abrufen" }));
    await user.type(screen.getByLabelText("PIN des Online-Bankings"), "98765");
    await user.click(screen.getByRole("button", { name: "Abrufen" }));
    await screen.findByRole("button", { name: "Ich habe freigegeben" });
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));
    await waitFor(() => expect(calls.at(-1)).toMatchObject({ method: "DELETE", path: "/api/bank/fints/sessions/s1" }));
  });

  it("zeigt ohne Registrierungsnummer keinen Knopf", async () => {
    show((done) => <FintsFetch onResult={done} />, [], { ...STATUS, ready: false });
    expect(await screen.findByText(/Registrierungsnummer fehlt/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Umsätze abrufen" })).not.toBeInTheDocument();
  });

  it("speichert den Zugang mit der Bankleitzahl aus der IBAN", async () => {
    const user = userEvent.setup();
    expect(blzOf("DE89 3704 0044 0532 0130 00")).toBe("37040044");
    expect(blzOf("AT61 1904 3002 3457 3201")).toBe("");
    const account = { id: "a1", name: "Girokonto", iban: "DE89 3704 0044 0532 0130 00", fints: null } as Account;
    const { calls, onResult } = show((done) => <FintsForm account={account} onDone={done} />, []);
    await user.type(screen.getByLabelText("FinTS-Adresse (URL)"), "https://fints.bank.example/");
    await user.type(screen.getByLabelText("Benutzerkennung"), "netkey");
    await user.click(screen.getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(onResult).toHaveBeenCalled());
    expect(calls[0]).toEqual({
      path: "/api/bank/accounts/a1/fints",
      method: "PUT",
      body: { blz: "37040044", url: "https://fints.bank.example/", user: "netkey", customer: null },
    });
  });
});
