// Kundenportal: ein Vorgang über den Link aus der Mail oder die Übersicht nach Anmeldung. Bewusst
// ohne Code des ERP.
import { useEffect, useState, useSyncExternalStore } from "react";

import { Account } from "./Account";
import { Item } from "./Item";
import { BROKEN, Failure, Foot, Head, type Info, ITEM, OVERVIEW, post, request, type View } from "./shared";
import { Withdraw } from "./Withdraw";

/** Adresse des Widerrufs ohne Link: https://…/#widerruf */
const WITHDRAW = "widerruf";
const NO_LINK = "Bitte öffnen Sie den Link aus unserer E-Mail.";

/** Anderer Link im selben Tab */
function onHashChange(changed: () => void) {
  window.addEventListener("hashchange", changed);
  return () => window.removeEventListener("hashchange", changed);
}

/** Token steht hinter dem #: Der Browser schickt es nicht mit, es landet in keinem Log. */
const token = () => window.location.hash.slice(1);

export function Portal() {
  const link = useSyncExternalStore(onHashChange, token);
  const [attempt, setAttempt] = useState(0);
  if (!link || link === WITHDRAW || link === OVERVIEW || link.startsWith(ITEM)) return <Start page={link} />;
  // neuer Schlüssel: Vorgang frisch vom Server holen
  return <Opened key={`${attempt}:${link}`} link={link} onReload={() => setAttempt(attempt + 1)} />;
}

function Failed({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <main className="page">
      <h1>Vorgang nicht geöffnet</h1>
      <p role="alert">{message}</p>
      {onRetry && (
        <button type="button" onClick={onRetry}>
          Noch einmal versuchen
        </button>
      )}
    </main>
  );
}

function Opened({ link, onReload }: { link: string; onReload: () => void }) {
  const [view, setView] = useState<View | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [withdraw, setWithdraw] = useState(false);

  useEffect(() => {
    let current = true;
    post<View>("/api/portal/open", { token: link }).then(
      (found) => current && setView(found),
      (err: unknown) => current && setFailure(err instanceof Failure ? err.message : BROKEN),
    );
    return () => {
      current = false;
    };
  }, [link]);

  useEffect(() => {
    if (view) document.title = `${view.title} – ${view.company}`;
  }, [view]);

  if (failure) return <Failed message={failure} onRetry={onReload} />;
  if (!view) return <main className="page muted">Lädt …</main>;
  if (withdraw) return <Withdraw info={view} token={link} contract={view.contract ?? ""} onBack={() => setWithdraw(false)} />;
  return <Item view={view} onChange={setView} onReload={onReload} onWithdraw={() => setWithdraw(true)} />;
}

const go = (page: string) => {
  window.location.hash = page;
};

/** Ohne Link: Übersicht mit Anmeldung, dazu der Widerruf für alle online geschlossenen Verträge. */
function Start({ page }: { page: string }) {
  const [info, setInfo] = useState<Info | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let current = true;
    request<Info>("/api/portal/info").then(
      (found) => current && setInfo(found),
      () => current && setFailed(true), // dann bleibt der Hinweis auf den Link
    );
    return () => {
      current = false;
    };
  }, []);
  useEffect(() => {
    if (info) document.title = `Kundenportal – ${info.company}`;
  }, [info]);
  if (!info && !failed) return <main className="page muted">Lädt …</main>;
  if (info?.withdrawal && page === WITHDRAW) return <Withdraw info={info} token={null} contract="" onBack={() => go("")} />;
  if (info?.login) return <Account info={info} item={page.startsWith(ITEM) ? page.slice(ITEM.length) : null} />;
  return (
    <>
      {info && <Head info={info} onWithdraw={() => go(WITHDRAW)} />}
      <main className="page">
        <h1>Kundenportal</h1>
        <p role="alert">{NO_LINK}</p>
      </main>
      {info && <Foot info={info} />}
    </>
  );
}
