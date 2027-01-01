import { type FormEvent, useState } from "react";

import { ApiError, Button, ErrorBox, Field, FieldAction, http, Input } from "@auvo/core";

import { type FintsStatus, type FintsStep, type ImportResult, useBankMutation, useFintsStatus } from "./api";
import { FintsQuestion } from "./FintsQuestion";

type Target = FintsStatus["accounts"][number];

/** Umsätze über FinTS abrufen (seit 0.63): je eingerichtetem Bankkonto ein Knopf; PIN und Freigabe jedes Mal. */
export function FintsFetch({ onResult }: { onResult: (r: ImportResult) => void }) {
  const status = useFintsStatus().data;
  const [active, setActive] = useState<string | null>(null);
  if (!status?.accounts?.length) return null;

  return (
    <div className="flex flex-col gap-2 border-t border-line-soft pt-3">
      {status.accounts.map((a) =>
        active === a.id ? (
          <FetchForm
            key={a.id}
            account={a}
            onClose={() => setActive(null)}
            onResult={(r) => {
              setActive(null);
              onResult(r);
            }}
          />
        ) : (
          <div key={a.id} className="flex flex-wrap items-center gap-3">
            <span className="text-[13px] font-semibold">FinTS · {a.name}</span>
            {status.ready ? (
              <Button onClick={() => setActive(a.id)} disabled={active !== null}>
                Umsätze abrufen
              </Button>
            ) : (
              <span className="text-[13px] text-muted">Registrierungsnummer fehlt (System → Module → Bank)</span>
            )}
          </div>
        ),
      )}
    </div>
  );
}

function FetchForm({ account, onClose, onResult }: { account: Target; onClose: () => void; onResult: (r: ImportResult) => void }) {
  const [pin, setPin] = useState("");
  const [since, setSince] = useState(account.since);
  const [answer, setAnswer] = useState("");
  const [step, setStep] = useState<FintsStep | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const send = useBankMutation(({ path, body }: { path: string; body: unknown }) => http.post<FintsStep>(path, body));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setMessage(null);
    try {
      const next = await send.mutateAsync(
        step
          ? { path: `/api/bank/fints/sessions/${step.session}`, body: { answer } }
          : { path: `/api/bank/fints/${account.id}/start`, body: { pin, since: since || null } },
      );
      setPin("");
      setAnswer(next.options[0]?.id ?? "");
      if (next.result) onResult(next.result);
      else setStep(next);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      // der Abruf ist beendet: von vorn, die PIN neu eingeben
      setPin("");
      setStep(null);
      setErrors(err.fields);
      setMessage(err.message);
    }
  }

  function cancel() {
    if (step?.session) void http.del(`/api/bank/fints/sessions/${step.session}`).catch(() => undefined);
    onClose();
  }

  const busy = send.isPending;
  return (
    <form onSubmit={submit} className="flex flex-col gap-3 border border-line-soft bg-head p-3" noValidate>
      <div className="font-semibold">FinTS · {account.name}</div>
      {!step ? (
        <div className="flex flex-wrap items-start gap-3">
          <Field label="PIN des Online-Bankings" error={errors.pin} hint="Wird nicht gespeichert">
            {(id) => (
              <Input id={id} type="password" value={pin} maxLength={99} autoComplete="off" onChange={(e) => setPin(e.target.value)} />
            )}
          </Field>
          <Field label="Umsätze ab" error={errors.since}>
            {(id) => <Input id={id} type="date" value={since} onChange={(e) => setSince(e.target.value)} />}
          </Field>
          <FieldAction>
            <Button type="submit" variant="primary" disabled={busy || !pin}>
              {busy ? "Verbindet …" : "Abrufen"}
            </Button>
          </FieldAction>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          <FintsQuestion step={step} answer={answer} onAnswer={setAnswer} what="den Abruf" />
          <div>
            <Button type="submit" variant="primary" disabled={busy || (step.ask === "tan" && !answer)}>
              {busy ? "Fragt die Bank …" : step.ask === "approve" ? "Ich habe freigegeben" : "Weiter"}
            </Button>
          </div>
        </div>
      )}
      <ErrorBox message={message} />
      <div>
        <Button variant="ghost" onClick={cancel} disabled={busy}>
          Abbrechen
        </Button>
      </div>
    </form>
  );
}
