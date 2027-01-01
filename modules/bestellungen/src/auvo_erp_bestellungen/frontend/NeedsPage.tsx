import { Card, ErrorBox, formatNumber, Link, useCan } from "@auvo/core";

import { type Need, useModule, useNeeds } from "./api";
import { type NeedLine, NeedsTable } from "./NeedsTable";

/** Bestand, Mindestbestand, Bestelltes und wofür der Artikel gebraucht wird. */
function detail(n: Need) {
  const parts = [`Bestand ${formatNumber(n.stock)}`];
  if (n.min_stock !== null) parts.push(`mindestens ${formatNumber(n.min_stock)}`);
  if (Number(n.ordered)) parts.push(`bestellt ${formatNumber(n.ordered)}`);
  if (Number(n.draft)) parts.push(`im Entwurf ${formatNumber(n.draft)}`);
  return (
    <>
      {parts.join(" · ")}
      {n.reasons.map((r, i) => (
        <span key={`${r.label}-${i}`}>
          {" · "}
          {r.link ? <Link to={r.link}>{r.label}</Link> : r.label}: {formatNumber(r.quantity)}
        </span>
      ))}
    </>
  );
}

const toLine = (n: Need): NeedLine => ({ ...n, detail: detail(n) });

/** Was nachbestellt werden muss: Mindestbestand, Aufträge und Produktion an einer Stelle. */
export function NeedsPage() {
  const canWrite = useCan("bestellungen.write");
  const stock = useModule("lager");
  const q = useNeeds();
  const missing = (q.data ?? []).filter((n) => Number(n.missing) > 0);
  const covered = (q.data ?? []).filter((n) => Number(n.missing) === 0);
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="m-0 text-xl font-semibold tracking-tight">Bedarf</h1>
        <p className="mt-1 mb-0 text-muted">
          Artikel unter Mindestbestand oder für Aufträge und Produktion gebraucht, aber nicht da. Was schon bestellt ist, ist abgezogen.
        </p>
      </div>
      {!stock && (
        <Card>
          <p className="m-0 text-muted">Der Bedarf kommt aus dem Modul Lager, das nicht aktiv ist.</p>
        </Card>
      )}
      {q.isLoading && <p className="text-muted">Lädt …</p>}
      <ErrorBox message={q.error?.message} />
      {stock && q.data && (
        <Card>
          {missing.length === 0 && <p className="m-0 text-muted">Es fehlt nichts.</p>}
          {/* bleibt auch leer stehen, damit die Meldung nach dem Übernehmen sichtbar ist */}
          <NeedsTable rows={missing.map(toLine)} canWrite={canWrite} />
        </Card>
      )}
      {covered.length > 0 && (
        <Card>
          <details>
            <summary className="cursor-pointer font-semibold">Schon bestellt ({covered.length})</summary>
            <ul className="mt-2 mb-0 flex list-none flex-col p-0 text-[13px]">
              {covered.map((n) => (
                <li key={n.item_id} className="border-t border-line-soft py-2">
                  <Link to={`/artikel/${n.item_id}`}>
                    <span className="font-mono text-[12px] text-muted">{n.number}</span> {n.name}
                  </Link>
                  <div className="text-[12px] text-muted">{detail(n)}</div>
                </li>
              ))}
            </ul>
          </details>
        </Card>
      )}
    </div>
  );
}
