// Übersicht aller Vorgänge nach Anmeldung mit einem Einmalcode aus der Mail.
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { Item } from "./Item";
import { BROKEN, Failure, Foot, Head, type Info, ITEM, OVERVIEW, post, request, type View } from "./shared";
import { Withdraw } from "./Withdraw";

type Entry = {
  kind: string;
  id: string;
  group: string;
  title: string;
  text: string | null;
  party: string | null;
  day: string | null;
  amount: string;
  status: string;
  tone: "neutral" | "good" | "warn";
  todo: boolean;
};
export type Overview = Info & { person: string; entries: Entry[]; more: boolean };
type State = { overview: Overview | null; failure: string | null; loading: boolean };

const URL = "/api/portal/account";
const messageOf = (err: unknown) => (err instanceof Failure ? err.message : BROKEN);
const home = () => {
  window.location.hash = "";
};

async function loadOverview(): Promise<State> {
  try {
    return { overview: await request<Overview>(URL), failure: null, loading: false };
  } catch (err) {
    const expired = err instanceof Failure && err.status === 401;
    return { overview: null, failure: expired ? null : messageOf(err), loading: false };
  }
}

/** `item`: „Art/ID“ eines geöffneten Vorgangs, aus der Adresse */
export function Account({ info, item }: { info: Info; item: string | null }) {
  const [state, setState] = useState<State>({ overview: null, failure: null, loading: true });
  const [withdraw, setWithdraw] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const load = () => loadOverview().then(setState);
  // auch nach dem Schließen eines Vorgangs: dort kann sich der Stand geändert haben
  useEffect(() => {
    if (item !== null) return;
    let current = true;
    void loadOverview().then((found) => current && setState(found));
    return () => {
      current = false;
    };
  }, [item]);

  const logout = async () => {
    await post(`${URL}/logout`, {}).catch(() => undefined);
    setState({ overview: null, failure: null, loading: false });
    home();
  };

  if (withdraw !== null) return <Withdraw info={info} token={null} contract={withdraw} onBack={() => setWithdraw(null)} />;
  if (item !== null) return <Opened key={`${attempt}:${item}`} item={item} onReload={() => setAttempt(attempt + 1)} onWithdraw={setWithdraw} />;
  const { overview, failure, loading } = state;
  return (
    <>
      <Head info={info} onWithdraw={() => setWithdraw("")} />
      <main className="page">
        {overview ? (
          <List overview={overview} onLogout={logout} />
        ) : failure ? (
          <>
            <h1>Kundenportal</h1>
            <p role="alert">{failure}</p>
            <button type="button" onClick={load}>
              Noch einmal versuchen
            </button>
          </>
        ) : loading ? (
          <p className="muted">Lädt …</p>
        ) : (
          <Login onDone={load} />
        )}
      </main>
      <Foot info={info} />
    </>
  );
}

function Login({ onDone }: { onDone: () => Promise<void> }) {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (sent) field.current?.focus();
  }, [sent]);

  async function run(work: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!sent) {
      if (!/^\S+@\S+\.\S+$/.test(email.trim())) return setError("Bitte geben Sie Ihre E-Mail-Adresse an.");
      return run(async () => {
        await post(`${URL}/code`, { email: email.trim() });
        setSent(true);
      });
    }
    const digits = code.replace(/\s/g, "");
    if (!/^\d{6}$/.test(digits)) return setError("Der Code hat 6 Ziffern.");
    return run(async () => {
      await post(`${URL}/login`, { code: digits });
      await onDone();
    });
  }

  return (
    <>
      <h1>Kundenportal</h1>
      <p>Ihre Angebote, Aufträge und Rechnungen. Einen einzelnen Vorgang öffnen Sie auch ohne Anmeldung über den Link aus unserer E-Mail.</p>
      <form className="answer" onSubmit={submit} noValidate>
        {sent ? (
          <>
            <p role="status">
              Wenn {email.trim()} freigeschaltet ist, kommt gleich ein Code per E-Mail. Er gilt 10 Minuten, nur in diesem Browser.
            </p>
            <label>
              Code aus der E-Mail
              <input ref={field} value={code} inputMode="numeric" autoComplete="one-time-code" maxLength={8} onChange={(e) => setCode(e.target.value)} />
            </label>
          </>
        ) : (
          <label>
            Ihre E-Mail-Adresse
            <input type="email" value={email} maxLength={254} autoComplete="email" onChange={(e) => setEmail(e.target.value)} />
          </label>
        )}
        {error && (
          <p className="box warn" role="alert">
            {error}
          </p>
        )}
        <div className="buttons">
          <button type="submit" className="primary" disabled={busy}>
            {sent ? "Anmelden" : "Code anfordern"}
          </button>
          {sent && (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setSent(false);
                setCode("");
                setError(null);
              }}
            >
              Andere Adresse oder neuer Code
            </button>
          )}
        </div>
      </form>
    </>
  );
}

function List({ overview, onLogout }: { overview: Overview; onLogout: () => void }) {
  const todo = overview.entries.filter((e) => e.todo);
  const rest = overview.entries.filter((e) => !e.todo);
  const groups = [...new Set(rest.map((e) => e.group))];
  return (
    <>
      <div className="filehead">
        <h1>Ihre Vorgänge</h1>
        <button type="button" className="small" onClick={onLogout}>
          Abmelden
        </button>
      </div>
      <p className="muted">{overview.person}</p>
      {overview.entries.length === 0 && <p>Hier gibt es noch nichts.</p>}
      {todo.length > 0 && <Group title="Wartet auf Ihre Antwort" entries={todo} />}
      {groups.map((g) => (
        <Group key={g} title={g} entries={rest.filter((e) => e.group === g)} />
      ))}
      {overview.more && <p className="muted">Ältere Vorgänge schicken wir Ihnen gern auf Anfrage.</p>}
    </>
  );
}

const SHOWN = 10;

function Group({ title, entries }: { title: string; entries: Entry[] }) {
  const [all, setAll] = useState(false);
  return (
    <section className="file">
      <h2>{title}</h2>
      <ul className="entries">
        {(all ? entries : entries.slice(0, SHOWN)).map((e) => (
          <li key={`${e.kind}/${e.id}`}>
            <a href={`#${ITEM}${e.kind}/${e.id}`}>{e.title}</a>
            <span className={`state ${e.tone}`}>{e.status}</span>
            <span className="muted">{[e.party, e.text, e.day && new Date(e.day).toLocaleDateString("de-DE")].filter(Boolean).join(" · ")}</span>
            <span className="amount">{e.amount}</span>
          </li>
        ))}
      </ul>
      {!all && entries.length > SHOWN && (
        <button type="button" onClick={() => setAll(true)}>
          Alle {entries.length} zeigen
        </button>
      )}
    </section>
  );
}

type OpenedProps = { item: string; onReload: () => void; onWithdraw: (contract: string) => void };

function Opened({ item, onReload, onWithdraw }: OpenedProps) {
  const [view, setView] = useState<View | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    let current = true;
    request<View>(`${URL}/${item}`).then(
      (found) => {
        if (!current) return;
        setView(found);
        window.scrollTo({ top: 0 });
      },
      (err: unknown) => {
        if (!current) return;
        // Anmeldung abgelaufen: die Übersicht zeigt das Formular
        if (err instanceof Failure && err.status === 401) home();
        else setFailure(messageOf(err));
      },
    );
    return () => {
      current = false;
    };
  }, [item]);
  useEffect(() => {
    if (view) document.title = `${view.title} – ${view.company}`;
  }, [view]);

  const back: ReactNode = (
    <p>
      <a href={`#${OVERVIEW}`}>← Alle Vorgänge</a>
    </p>
  );
  if (failure)
    return (
      <main className="page">
        {back}
        <h1>Vorgang nicht geöffnet</h1>
        <p role="alert">{failure}</p>
      </main>
    );
  if (!view) return <main className="page muted">Lädt …</main>;
  return (
    <Item view={view} back={back} onChange={setView} onReload={onReload} onWithdraw={() => onWithdraw(view.contract ?? "")} />
  );
}
