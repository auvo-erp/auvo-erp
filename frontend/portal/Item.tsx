// Ein Vorgang: Dateien, Positionen, Rechtstexte und Antwort.
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { type Action, Failure, type File, Foot, Head, post, type Result, type View } from "./shared";

type ItemProps = { view: View; back?: ReactNode; onChange: (v: View) => void; onReload: () => void; onWithdraw: () => void };

export function Item({ view, back, onChange, onReload, onWithdraw }: ItemProps) {
  return (
    <>
      <Head info={view} onWithdraw={onWithdraw} />
      <main className="page">
        {back}
        <h1>{view.title}</h1>
        <p className="muted">{view.reference}</p>
        {view.notice && (
          <p className="box warn" role="status">
            {view.notice}
          </p>
        )}
        {view.result && <Answered result={view.result} />}
        {view.message && <p className="message">{view.message}</p>}
        {view.files_as_list && view.files.length > 0 && (
          <section className="file">
            <h2>Belege</h2>
            <ul>
              {view.files.map((f) => (
                <li key={f.id}>
                  <a href={`${view.base}/files/${f.id}`} target="_blank" rel="noreferrer">
                    {f.filename}
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}
        {!view.files_as_list && view.files.map((f) => <Preview key={f.id} file={f} url={`${view.base}/files/${f.id}`} />)}
        {view.shipping.length > 0 && (
          <section className="file">
            <h2>Versand</h2>
            <ul>
              {view.shipping.map((s) => (
                <li key={`${s.text} ${s.number}`}>
                  {s.text}
                  {s.number && <span className="muted"> · Sendungsnummer {s.number}</span>}
                  {s.url && (
                    <>
                      {" · "}
                      <a href={s.url} target="_blank" rel="noreferrer">
                        Sendung verfolgen
                      </a>
                    </>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}
        {view.lines.length > 0 && (
          <section className="file">
            <Summary view={view} />
          </section>
        )}
        <Legal view={view} />
        {view.actions.length > 0 && <Answer view={view} onChange={onChange} onReload={onReload} />}
      </main>
      <Foot info={view} />
    </>
  );
}

function Summary({ view }: { view: View }) {
  return (
    <>
      <ul className="lines">
        {view.lines.map((l, i) => (
          // Reihenfolge steht fest, Titel können doppelt sein
          // oxlint-disable-next-line react/no-array-index-key
          <li key={i}>
            <div>
              <strong>{l.title}</strong>
              {l.text && <p className="message muted">{l.text}</p>}
              {l.note && <p className="muted">{l.note}</p>}
            </div>
            <span className="muted">{l.quantity}</span>
            <span className="amount">{l.total}</span>
          </li>
        ))}
      </ul>
      {view.total && (
        <p className="total">
          <strong>Gesamtpreis {view.total}</strong>
          <span className="muted">{view.total_note}</span>
        </p>
      )}
    </>
  );
}

/** Pflichtangaben und Rechtstexte */
function Legal({ view }: { view: View }) {
  if (view.documents.length === 0 && !view.order_info && view.hints.length === 0) return null;
  const url = (d: File) => `${view.base}/files/${d.id}`;
  return (
    <section className="file">
      {view.order_info && (
        <>
          <h2>Zahlung und Lieferung</h2>
          <p className="message">{view.order_info}</p>
        </>
      )}
      {view.hints.length > 0 && <h2>Widerrufsrecht</h2>}
      {view.hints.map((h) => (
        <p key={h}>{h}</p>
      ))}
      {view.documents.length > 0 && (
        <>
          <h2>Unterlagen</h2>
          <ul>
            {view.documents.map((d) => (
              <li key={d.id}>
                <a href={url(d)} target="_blank" rel="noreferrer">
                  {d.label}
                </a>
              </li>
            ))}
          </ul>
          {view.documents
            .filter((d) => d.kind === "warranty" && d.content_type.startsWith("image/"))
            .map((d) => (
              <img key={d.id} src={url(d)} alt={d.label} />
            ))}
        </>
      )}
    </section>
  );
}

function Answered({ result }: { result: Result }) {
  const at = new Date(result.at).toLocaleString("de-DE", { dateStyle: "long", timeStyle: "short" });
  return (
    <div className={`box ${result.good ? "good" : "warn"}`} role="status">
      <strong>{result.label}</strong>
      <div>
        {result.name}, {at} Uhr
      </div>
      {result.comment && <p className="message">{result.comment}</p>}
    </div>
  );
}

function Preview({ file, url }: { file: File; url: string }) {
  const pdf = file.content_type === "application/pdf";
  return (
    <section className="file">
      <div className="filehead">
        <h2>{file.filename}</h2>
        <a href={url} target="_blank" rel="noreferrer" aria-label={`${file.filename} groß öffnen`}>
          Groß öffnen
        </a>
      </div>
      {/* Handys zeigen PDF nicht eingebettet an, dort blendet portal.css den Rahmen aus */}
      {/* mit sandbox zeigt Chrome kein PDF an; der Server liefert hier nur PDF aus */}
      {/* oxlint-disable-next-line react/iframe-missing-sandbox */}
      {pdf ? <iframe src={url} title={file.filename} /> : <img src={url} alt={file.filename} />}
    </section>
  );
}

function Answer({ view, onChange, onReload }: { view: View; onChange: (v: View) => void; onReload: () => void }) {
  const [action, setAction] = useState<Action | null>(null);
  const [name, setName] = useState("");
  const [comment, setComment] = useState("");
  const [checks, setChecks] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (action) first.current?.focus();
  }, [action]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!action || busy) return;
    if (name.trim().length < 2) return setError("Bitte geben Sie Ihren Namen an.");
    if (action.comment === "required" && !comment.trim()) return setError("Bitte beschreiben Sie, was wir ändern sollen.");
    if (action.checks.some(([key]) => !checks.includes(key))) return setError("Bitte setzen Sie das Häkchen.");
    setBusy(true);
    setError(null);
    try {
      onChange(await post<View>(`${view.base}/answer`, { action: action.key, name, comment: comment.trim() || null, checks, documents: view.documents.map((d) => d.id) }));
      window.scrollTo({ top: 0 });
    } catch (err) {
      if (!(err instanceof Failure)) throw err;
      setError(err.message);
      // inzwischen überholt oder beantwortet: aktuellen Stand zeigen
      if (err.status === 409 || err.status === 404) onReload();
    } finally {
      setBusy(false);
    }
  }

  if (!action)
    return (
      <div className="answer buttons">
        {view.actions.map((a) => (
          <button key={a.key} type="button" className={a.primary ? "primary" : ""} onClick={() => setAction(a)}>
            {a.open_label ?? a.label}
          </button>
        ))}
      </div>
    );
  return (
    <form className="answer" onSubmit={submit} noValidate>
      <h2>{action.summary ? "Ihre Bestellung" : action.label}</h2>
      <label>
        Ihr Name
        <input ref={first} value={name} maxLength={120} autoComplete="name" onChange={(e) => setName(e.target.value)} />
      </label>
      <label>
        {action.comment === "required" ? "Was sollen wir ändern?" : "Bemerkung (freiwillig)"}
        <textarea value={comment} rows={4} maxLength={4000} onChange={(e) => setComment(e.target.value)} />
      </label>
      {action.checks.map(([key, text]) => (
        <label key={key} className="check">
          <input
            type="checkbox"
            checked={checks.includes(key)}
            onChange={(e) => setChecks(e.target.checked ? [...checks, key] : checks.filter((x) => x !== key))}
          />
          {text}
        </label>
      ))}
      {error && (
        <p className="box warn" role="alert">
          {error}
        </p>
      )}
      {action.summary && (
        <>
          <Summary view={view} />
          {view.order_info && <p className="message">{view.order_info}</p>}
          {view.hints.map((h) => (
            <p key={h}>{h}</p>
          ))}
        </>
      )}
      <div className="buttons">
        <button type="submit" className="primary" disabled={busy}>
          {action.primary ? action.label : "Absenden"}
        </button>
        <button type="button" disabled={busy} onClick={() => setAction(null)}>
          Zurück
        </button>
      </div>
    </form>
  );
}
