import { Card, CardTitle, ErrorBox, formatDate, formatMoney, Link, useCan } from "@auvo/core";

import { isLate, todayIso, useOrders } from "./api";
import { StatusBadge } from "./StatusBadge";

const LIMIT = 10;

/** Karte „Aufträge“ im Tab „Belege“ der Kundenakte: die letzten Aufträge (Kennzahlen: PartyOrderStats). */
export function PartyOrdersCard({ partyId }: { partyId: string }) {
  const canWrite = useCan("auftraege.write");
  const list = useOrders({ party_id: partyId, limit: LIMIT, sort: "-date" });
  const today = todayIso();

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Aufträge" />
        {canWrite && (
          <Link
            to={`/auftraege/neu?kunde=${partyId}`}
            className="border border-line px-3 py-1.5 text-[13px] text-text no-underline hover:bg-card-hover"
          >
            Neuer Auftrag
          </Link>
        )}
      </div>
      <ErrorBox message={list.error?.message} />
      {list.isLoading && <p className="mb-0 text-muted">Lädt …</p>}
      {list.data?.items.length === 0 && <p className="mt-3 mb-0 text-muted">Noch keine Aufträge.</p>}
      {!!list.data?.items.length && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {list.data.items.map((x) => {
            const late = isLate(x, today);
            return (
              <li key={x.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2">
                <Link to={`/auftraege/${x.id}`} className="min-w-[110px] font-mono text-[12.5px] text-blue">
                  {x.number ?? "Entwurf"}
                </Link>
                <span className="text-muted">
                  {formatDate(x.order_date)}
                  {x.delivery_date && (
                    <span className={late ? "font-semibold text-warn-text" : undefined}>
                      {` · Liefertermin ${formatDate(x.delivery_date)}`}
                      {late && " (überschritten)"}
                    </span>
                  )}
                </span>
                <StatusBadge order={x} />
                {x.status === "done" && !x.invoiced_at && (
                  <span className="text-[12px] text-warn-text">nicht abgerechnet</span>
                )}
                {x.subject && <span className="min-w-0 truncate text-[12.5px] text-faint">{x.subject}</span>}
                <span className="ml-auto tabular-nums">{formatMoney(x.total_gross)}</span>
              </li>
            );
          })}
        </ul>
      )}
      {list.data && list.data.total > 0 && (
        <p className="mt-2 mb-0 text-[13px]">
          <Link to={`/auftraege?kunde=${partyId}`} className="text-blue">
            {list.data.total > LIMIT ? `Alle ${list.data.total} Aufträge des Kunden` : "In der Auftragsliste öffnen"}
          </Link>
        </p>
      )}
    </Card>
  );
}
