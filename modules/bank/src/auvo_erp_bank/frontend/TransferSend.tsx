// Vorbereitete Überweisung über FinTS senden (seit 0.88), Karte in den Eingangsrechnungen.
import { Send } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";

import {
  ApiError,
  Button,
  Checkbox,
  ErrorBox,
  Field,
  formatDate,
  formatMoney,
  http,
  Input,
  Select,
  useDialog,
  useMutation,
  useQuery,
  useQueryClient,
} from "@auvo/core";

import type { PayeeCheck, TransferOrder, TransferStep, TransferView } from "./api";
import { FintsQuestion } from "./FintsQuestion";

const BASE = "/api/bank/transfers";
export const formatIban = (iban: string) => iban.replace(/(.{4})(?=.)/g, "$1 ");

export function TransferSend({ id }: { id: string }) {
  const client = useQueryClient();
  const view = useQuery({ queryKey: ["bank", "transfer", id], queryFn: () => http.get<TransferView>(`${BASE}/${id}`) });
  const [step, setStep] = useState<TransferStep | null>(null);
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["bank"] });
    void client.invalidateQueries({ queryKey: ["eingangsrechnungen"] });
  };
  if (view.error) return <ErrorBox message={view.error.message} />;
  const v = view.data;
  // ohne eingerichteten Zugang bleibt es beim GiroCode
  if (!v || (v.accounts.length === 0 && !v.order)) return null;
  const order = v.order;
  const settled = order && (order.status === "accepted" || order.status === "unclear" || order.status === "sending");

  return (
    <section aria-label="Über FinTS senden" className="flex flex-col gap-3 border border-line-soft bg-head p-3">
      <div className="font-semibold">Direkt über FinTS überweisen</div>
      {step ? (
        <Running
          step={step}
          what="die Überweisung"
          confirm="Ich habe Empfänger und IBAN geprüft und will trotzdem überweisen"
          onStep={(next) => {
            setStep(next.ask ? next : null);
            refresh();
          }}
        >
          <p className="m-0">
            {formatMoney(v.amount)} an {v.recipient}, {formatIban(v.iban)}
          </p>
          {step.payee && <PayeeLine payee={step.payee} />}
        </Running>
      ) : (
        <>
          {order && order.status !== "check" && <LastOrder id={id} order={order} onDone={refresh} />}
          {!settled &&
            (v.problem ? (
              <p className="m-0 text-muted">{v.problem}</p>
            ) : v.ready ? (
              <StartForm
                accounts={v.accounts}
                label={`${formatMoney(v.amount)} senden`}
                hint="Nur einen Weg nutzen: GiroCode oder FinTS. Die Bank prüft zuerst, ob Name und IBAN zusammenpassen, danach gibst du in der Banking-App frei."
                send={(body) => http.post<TransferStep>(`${BASE}/${id}/start`, body)}
                onStep={(next) => {
                  setStep(next.ask ? next : null);
                  refresh();
                }}
              />
            ) : (
              <p className="m-0 text-muted">Registrierungsnummer fehlt (System → Module → Bank)</p>
            ))}
        </>
      )}
    </section>
  );
}

/** Konto und PIN; auch für den Sammelauftrag. */
export function StartForm({
  accounts,
  label,
  hint,
  disabled,
  send,
  onStep,
}: {
  accounts: TransferView["accounts"];
  label: string;
  hint: string;
  disabled?: boolean;
  send: (body: { pin: string; account_id: string }) => Promise<TransferStep>;
  onStep: (s: TransferStep) => void;
}) {
  const [account, setAccount] = useState(accounts[0]?.id ?? "");
  const [pin, setPin] = useState("");
  const start = useMutation({ mutationFn: () => send({ pin, account_id: account }) });

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      onStep(await start.mutateAsync());
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
    } finally {
      setPin("");
    }
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
      <p className="m-0 text-[12.5px] text-muted">{hint}</p>
      <div className="flex flex-wrap items-start gap-3">
        <Field label="Vom Konto">
          {(fid) => (
            <Select id={fid} value={account} onChange={(e) => setAccount(e.target.value)}>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="PIN des Online-Bankings" hint="Wird nicht gespeichert">
          {(fid) => <Input id={fid} type="password" value={pin} maxLength={99} autoComplete="off" onChange={(e) => setPin(e.target.value)} />}
        </Field>
      </div>
      <div>
        <Button type="submit" variant="primary" disabled={start.isPending || !pin || disabled}>
          <Send size={15} aria-hidden="true" />
          {start.isPending ? "Fragt die Bank …" : label}
        </Button>
      </div>
      <ErrorBox message={start.error?.message} />
    </form>
  );
}

export function PayeeLine({ payee }: { payee: PayeeCheck }) {
  if (payee.result === "match") return <p className="m-0 text-good-text">Name und IBAN passen laut Bank zusammen.</p>;
  if (payee.result === "none") return <p className="m-0 text-warn-text">Der Name passt laut Bank nicht zur IBAN.</p>;
  if (payee.result === "unknown") return <p className="m-0 text-warn-text">Die Bank konnte Name und IBAN nicht abgleichen.</p>;
  return (
    <p className="m-0 text-warn-text">
      Der Name weicht laut Bank leicht ab{payee.name ? ". Kontoinhaber: " : "."}
      {payee.name && <strong>{payee.name}</strong>}
    </p>
  );
}

/** Rückfragen der Bank bis zum Ergebnis; `children` zeigt, was gesendet wird. */
export function Running({
  step,
  what,
  confirm,
  onStep,
  children,
}: {
  step: TransferStep;
  what: string;
  /** Text zum Anhaken, wenn ein Name nicht genau passt */
  confirm: string;
  onStep: (s: TransferStep) => void;
  children: ReactNode;
}) {
  const [answer, setAnswer] = useState(step.options[0]?.id ?? "");
  const [checked, setChecked] = useState(false);
  const send = useMutation({
    mutationFn: (value: string) => http.post<TransferStep>(`${BASE}/sessions/${step.session}`, { answer: value }),
  });
  const cancel = useMutation({ mutationFn: () => http.del(`${BASE}/sessions/${step.session}`) });
  const busy = send.isPending || cancel.isPending;
  const done: TransferStep = { ...step, ask: null };

  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const next = await send.mutateAsync(step.ask === "payee" ? "ok" : answer);
      setAnswer(next.options[0]?.id ?? "");
      setChecked(false);
      onStep(next);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      if (err.status === 404) onStep(done); // Sitzung abgelaufen: Stand vom Server zeigen
    }
  }
  async function stop() {
    try {
      await cancel.mutateAsync();
      onStep(done);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" noValidate>
      {children}
      <FintsQuestion step={step} answer={answer} onAnswer={setAnswer} what={what} />
      {step.ask === "payee" && (
        <Checkbox
          label={confirm}
          checked={checked}
          onChange={(e) => setChecked(e.target.checked)}
        />
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy || (step.ask === "tan" && !answer) || (step.ask === "payee" && !checked)}>
          {send.isPending
            ? "Fragt die Bank …"
            : step.ask === "approve"
              ? "Ich habe freigegeben"
              : step.ask === "payee"
                ? "Trotzdem überweisen"
                : "Weiter"}
        </Button>
        <Button variant="ghost" onClick={() => void stop()} disabled={busy}>
          Abbrechen
        </Button>
      </div>
      <ErrorBox message={send.error?.message ?? cancel.error?.message} />
    </form>
  );
}

function LastOrder({ id, order, onDone }: { id: string; order: TransferOrder; onDone: () => void }) {
  const dialog = useDialog();
  const resolve = useMutation({
    mutationFn: (executed: boolean) => http.post<TransferOrder>(`${BASE}/${id}/resolve`, { executed }),
    onSuccess: onDone,
  });
  const when = `${formatDate(order.created_at)}${order.created_by ? ` von ${order.created_by}` : ""}, Konto ${order.account_name}`;
  if (order.status === "accepted")
    return (
      <div role="status">
        <p className="m-0 text-good-text">Von der Bank angenommen ({when}).</p>
        <p className="m-0 text-[12.5px] text-muted">Bezahlt ist der Beleg mit dem nächsten Kontoauszug.</p>
      </div>
    );
  if (order.status === "rejected")
    return (
      <div role="status">
        <p className="m-0 text-warn-text">Nicht überwiesen ({when}).</p>
        {order.message && <p className="m-0 text-muted">{order.message}</p>}
      </div>
    );
  if (order.status === "sending")
    return (
      <p role="status" className="m-0">
        Die Überweisung wartet gerade auf die Freigabe ({when}). Nach fünf Minuten ohne Antwort lässt sie sich hier klären.
      </p>
    );

  async function settle(executed: boolean) {
    const ok = await dialog.confirm({
      title: executed ? "Überweisung ist im Konto zu sehen?" : "Überweisung ist nicht im Konto zu sehen?",
      message: executed
        ? "Sie gilt dann als angenommen."
        : "Auch vorgemerkte Umsätze und offene Aufträge prüfen. Danach lässt sie sich noch einmal senden, sonst wird doppelt überwiesen.",
      confirmLabel: executed ? "Ist ausgeführt" : "Nicht ausgeführt",
      danger: !executed,
    });
    if (ok) await resolve.mutateAsync(executed).catch(() => undefined);
  }
  return (
    <div role="alert" className="flex flex-col gap-2 border border-warn bg-warn-bg px-3.5 py-2.5 text-warn-text">
      <strong>Unklar, ob überwiesen wurde ({when})</strong>
      {order.message && <span>{order.message}</span>}
      <span>Bitte im Online-Banking nachsehen und hier eintragen. Bis dahin ist die Überweisung gesperrt.</span>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => void settle(true)} disabled={resolve.isPending}>
          Wurde ausgeführt
        </Button>
        <Button onClick={() => void settle(false)} disabled={resolve.isPending}>
          Wurde nicht ausgeführt
        </Button>
      </div>
      <ErrorBox message={resolve.error?.message} />
    </div>
  );
}
