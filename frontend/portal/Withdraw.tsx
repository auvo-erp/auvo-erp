// Widerruf eines Vertrags in zwei Schritten (§ 356a BGB).
import { type FormEvent, useState } from "react";

import { Failure, Foot, Head, type Info, post } from "./shared";

type Received = { received_at: string; name: string; contract: string; scope: string | null; email: string; mailed: boolean };
type WithdrawProps = { info: Info; token: string | null; contract: string; onBack: () => void };

const facts = (d: { name: string; contract: string; scope: string | null; email: string }) => (
  <dl>
    <dt>Name</dt>
    <dd>{d.name}</dd>
    <dt>Vertrag</dt>
    <dd>{d.contract}</dd>
    <dt>Umfang</dt>
    <dd>{d.scope?.trim() || "gesamter Vertrag"}</dd>
    <dt>E-Mail-Adresse</dt>
    <dd>{d.email}</dd>
  </dl>
);

/** Widerruf in zwei Schritten: Angaben, dann „Widerruf bestätigen“. */
export function Withdraw({ info, token: link, contract: known, onBack }: WithdrawProps) {
  const [data, setData] = useState({ name: "", contract: known, scope: "", email: "" });
  const [review, setReview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<Received | null>(null);
  const set = (key: keyof typeof data) => (e: { target: { value: string } }) => setData({ ...data, [key]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!review) {
      if (data.name.trim().length < 2) return setError("Bitte geben Sie Ihren Namen an.");
      if (data.contract.trim().length < 2) return setError("Bitte geben Sie an, welchen Vertrag Sie widerrufen.");
      if (!/^\S+@\S+\.\S+$/.test(data.email.trim())) return setError("Bitte geben Sie Ihre E-Mail-Adresse an.");
      return setReview(true);
    }
    if (busy) return;
    setBusy(true);
    try {
      setDone(await post<Received>("/api/portal/withdraw", { ...data, token: link }));
      window.scrollTo({ top: 0 });
    } catch (err) {
      if (!(err instanceof Failure)) throw err;
      setError(err.message);
      setReview(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Head info={info} />
      <main className="page">
        <h1>Vertrag widerrufen</h1>
        {done ? (
          <div className="answer" role="status">
            <h2>Ihr Widerruf ist eingegangen</h2>
            {facts(done)}
            <p>
              Eingegangen am {new Date(done.received_at).toLocaleString("de-DE", { dateStyle: "long", timeStyle: "medium" })} Uhr.{" "}
              {done.mailed
                ? "Eine Bestätigung ist per E-Mail unterwegs."
                : "Die Bestätigung per E-Mail konnte nicht gesendet werden. Bitte drucken oder speichern Sie diese Seite."}
            </p>
            <button type="button" onClick={onBack}>
              Zurück
            </button>
          </div>
        ) : (
          <form className="answer" onSubmit={submit} noValidate>
            {review ? (
              <>
                <h2>Stimmen Ihre Angaben?</h2>
                {facts(data)}
              </>
            ) : (
              <>
                <label>
                  Ihr Name
                  <input value={data.name} maxLength={120} autoComplete="name" onChange={set("name")} />
                </label>
                <label>
                  Welcher Vertrag? (z. B. Nummer des Angebots oder Auftrags)
                  <input value={data.contract} maxLength={200} onChange={set("contract")} />
                </label>
                <label>
                  Nur ein Teil davon? (freiwillig)
                  <textarea value={data.scope} rows={2} maxLength={1000} onChange={set("scope")} />
                </label>
                <label>
                  E-Mail-Adresse für die Eingangsbestätigung
                  <input type="email" value={data.email} maxLength={254} autoComplete="email" onChange={set("email")} />
                </label>
              </>
            )}
            {error && (
              <p className="box warn" role="alert">
                {error}
              </p>
            )}
            <div className="buttons">
              <button type="submit" className="primary" disabled={busy}>
                {review ? "Widerruf bestätigen" : "Weiter"}
              </button>
              <button type="button" disabled={busy} onClick={review ? () => setReview(false) : onBack}>
                {review ? "Angaben ändern" : "Abbrechen"}
              </button>
            </div>
          </form>
        )}
      </main>
      <Foot info={info} />
    </>
  );
}
