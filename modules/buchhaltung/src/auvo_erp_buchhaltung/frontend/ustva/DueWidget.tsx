import { Badge, formatDate, formatMoney, Link } from "@auvo/core";

import { STATE, useDue } from "./api";

/** Widget „Umsatzsteuer-Voranmeldung“: Fälliges und der laufende Zeitraum (seit 0.94). */
export function DueWidget() {
  const q = useDue();
  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.isError || !q.data) return <p className="m-0 text-warn-text">Nicht verfügbar: {q.error?.message ?? "keine Daten"}</p>;
  const reports = q.data.ec.map((p) => (
    <li key={`zm-${p.year}-${p.number}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2 first:border-t-0">
      <Link to={`/buchhaltung/voranmeldung?jahr=${p.year}&zm=${p.number}`}>Zusammenfassende Meldung {p.label}</Link>
      <Badge tone={STATE[p.state].tone}>{STATE[p.state].label}</Badge>
      <span className="text-[12.5px] text-muted">Frist {formatDate(p.due)}</span>
    </li>
  ));
  if (!q.data.configured && !reports.length)
    return (
      <p className="m-0 text-muted">
        Noch nicht eingerichtet. <Link to="/buchhaltung/voranmeldung">Versteuerung und Zeitraum festlegen</Link>
      </p>
    );
  if (!q.data.periods.length && !reports.length)
    return <p className="m-0 text-muted">{q.data.small_business ? "Als Kleinunternehmer ist nichts abzugeben." : "Nichts abzugeben."}</p>;
  return (
    <ul className="m-0 flex list-none flex-col p-0">
      {q.data.periods.map((p) => (
        <li key={p.label} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2 first:border-t-0">
          <Link to={`/buchhaltung/voranmeldung?jahr=${q.data.year_of[p.label]}&zeitraum=${p.number}`}>{p.label}</Link>
          <Badge tone={STATE[p.state].tone}>{STATE[p.state].label}</Badge>
          <span className="text-[12.5px] text-muted">Frist {formatDate(p.due)}</span>
          <span className="ml-auto whitespace-nowrap">{formatMoney(p.payment)}</span>
        </li>
      ))}
      {reports}
    </ul>
  );
}
