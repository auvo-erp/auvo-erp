import { Card, CardTitle, ErrorBox, formatDate, formatMoney, Link, useCan } from "@auvo/core";

import { useQuotes } from "./api";
import { StatusBadge } from "./StatusBadge";

const LIMIT = 10;

/** Karte „Angebote“ im Tab „Belege“ der Kundenakte: die letzten Angebote (Kennzahlen: PartyQuoteStats). */
export function PartyQuotesCard({ partyId }: { partyId: string }) {
  const canWrite = useCan("angebote.write");
  const list = useQuotes({ party_id: partyId, limit: LIMIT, sort: "-date" });

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Angebote" />
        {canWrite && (
          <Link
            to={`/angebote/neu?kunde=${partyId}`}
            className="border border-line px-3 py-1.5 text-[13px] text-text no-underline hover:bg-card-hover"
          >
            Neues Angebot
          </Link>
        )}
      </div>
      <ErrorBox message={list.error?.message} />
      {list.isLoading && <p className="mb-0 text-muted">Lädt …</p>}
      {list.data?.items.length === 0 && <p className="mt-3 mb-0 text-muted">Noch keine Angebote.</p>}
      {!!list.data?.items.length && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {list.data.items.map((x) => (
            <li key={x.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2">
              <Link to={`/angebote/${x.id}`} className="min-w-[110px] font-mono text-[12.5px] text-blue">
                {x.number ?? "Entwurf"}
              </Link>
              <span className="text-muted">
                {formatDate(x.quote_date)}
                {x.version > 1 && ` · Version ${x.version}`}
                {x.status === "open" && ` · gültig bis ${formatDate(x.valid_until)}`}
              </span>
              <StatusBadge quote={x} />
              {x.subject && <span className="min-w-0 truncate text-[12.5px] text-faint">{x.subject}</span>}
              <span className="ml-auto tabular-nums">{formatMoney(x.total_gross)}</span>
            </li>
          ))}
        </ul>
      )}
      {list.data && list.data.total > 0 && (
        <p className="mt-2 mb-0 text-[13px]">
          <Link to={`/angebote?kunde=${partyId}`} className="text-blue">
            {list.data.total > LIMIT ? `Alle ${list.data.total} Angebote des Kunden` : "In der Angebotsliste öffnen"}
          </Link>
        </p>
      )}
    </Card>
  );
}
