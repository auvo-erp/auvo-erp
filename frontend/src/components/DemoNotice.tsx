import { useHealth } from "../api/client";

/** Streifen über jeder Seite, solange AuVo ERP mit Beispieldaten läuft (seit 0.103). */
export function DemoBar() {
  const demo = useHealth().data?.demo;
  if (!demo) return null;
  return (
    <p className="m-0 shrink-0 border-b border-warn bg-warn-bg px-5 py-1.5 text-center text-[13px] text-warn-text">
      <strong>Beispieldaten</strong> – alles hier ist erfunden. Bitte keine echten Daten eingeben.
    </p>
  );
}

/** Auf der Anmeldeseite: der bekannte Zugang zu den Beispieldaten, auf Wunsch gleich eingetragen. */
export function DemoLogin({ onUse }: { onUse: (email: string, password: string) => void }) {
  const demo = useHealth().data?.demo;
  if (!demo) return null;
  return (
    <div className="mb-5 border border-warn bg-warn-bg p-3 text-[13px] text-warn-text">
      <p className="m-0">
        <strong>Beispieldaten</strong> zum Ausprobieren. Anmelden mit
      </p>
      <p className="my-1.5 font-semibold break-all">
        {demo.email}
        <br />
        {demo.password}
      </p>
      <button
        type="button"
        onClick={() => onUse(demo.email, demo.password)}
        className="min-h-9 cursor-pointer underline underline-offset-2"
      >
        Zugang eintragen
      </button>
    </div>
  );
}
