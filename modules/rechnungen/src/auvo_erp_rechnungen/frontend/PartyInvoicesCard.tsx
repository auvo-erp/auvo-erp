import { Card, CardTitle, ErrorBox, formatDate, formatMoney, Link, useCan } from "@auvo/core";

import { kindLabel, openAmount, useInvoices } from "./api";
import { StatusBadge } from "./StatusBadge";

const LIMIT = 10;

/** Karte „Rechnungen“ im Tab „Belege“ der Kundenakte: die letzten Belege (Kennzahlen: PartyInvoiceStats). */
export function PartyInvoicesCard({ partyId }: { partyId: string }) {
  const canWrite = useCan("rechnungen.write");
  const list = useInvoices({ party_id: partyId, limit: LIMIT, sort: "-date" });

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Rechnungen" />
        {canWrite && (
          <Link
            to={`/rechnungen/neu?kunde=${partyId}`}
            className="border border-line px-3 py-1.5 text-[13px] text-text no-underline hover:bg-card-hover"
          >
            Neue Rechnung
          </Link>
        )}
      </div>
      <ErrorBox message={list.error?.message} />
      {list.isLoading && <p className="mb-0 text-muted">Lädt …</p>}
      {list.data?.items.length === 0 && <p className="mt-3 mb-0 text-muted">Noch keine Rechnungen.</p>}
      {!!list.data?.items.length && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {list.data.items.map((x) => {
            const open = x.status === "open" || x.status === "partial" ? openAmount(x) : 0;
            return (
              <li key={x.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2">
                <Link to={`/rechnungen/${x.id}`} className="min-w-[110px] font-mono text-[12.5px] text-blue">
                  {x.number ?? "Entwurf"}
                </Link>
                <span className="text-muted">
                  {formatDate(x.invoice_date)}
                  {(x.kind !== "invoice" || x.partial) && ` · ${kindLabel(x)}`}
                  {x.dunning_level > 0 && ` · ${x.dunning_level}. Mahnung`}
                </span>
                <StatusBadge invoice={x} />
                {x.dunning_block && (
                  <span className="text-[12px] text-warn-text" title={x.dunning_block}>
                    Mahnsperre: {x.dunning_block}
                  </span>
                )}
                <span className="ml-auto tabular-nums">
                  {formatMoney(x.total_gross)}
                  {open > 0 && <span className="text-muted"> · offen {formatMoney(open)}</span>}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {list.data && list.data.total > 0 && (
        <p className="mt-2 mb-0 text-[13px]">
          <Link to={`/rechnungen?kunde=${partyId}`} className="text-blue">
            {list.data.total > LIMIT ? `Alle ${list.data.total} Rechnungen des Kunden` : "In der Rechnungsliste öffnen"}
          </Link>
        </p>
      )}
    </Card>
  );
}
