import { Card, CardTitle, formatDate, formatMoney, Link, useCan } from "@auvo/core";

import { useOrders, useParty } from "./api";
import { StatusBadge } from "./StatusBadge";

const LIMIT = 10;

/** Karte in der Akte eines Lieferanten: die letzten Bestellungen. Bei reinen Kunden leer. */
export function PartyOrdersCard({ partyId }: { partyId: string }) {
  const canWrite = useCan("bestellungen.write");
  const party = useParty(partyId);
  const list = useOrders({ party_id: partyId, limit: LIMIT });
  if (!list.data || (list.data.total === 0 && !party.data?.is_supplier)) return null;
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <CardTitle title="Bestellungen" />
        {canWrite && party.data?.is_supplier && (
          <Link
            to={`/bestellungen/neu?lieferant=${partyId}`}
            className="border border-line px-3 py-1.5 text-[13px] text-text no-underline hover:bg-card-hover"
          >
            Neue Bestellung
          </Link>
        )}
      </div>
      {list.data.total === 0 && <p className="mt-3 mb-0 text-muted">Noch keine Bestellungen.</p>}
      <ul className="mt-3 mb-0 flex list-none flex-col p-0 empty:hidden">
        {list.data.items.map((o) => (
          <li key={o.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2">
            <Link to={`/bestellungen/${o.id}`} className="min-w-[110px] font-mono text-[12.5px]">
              {o.number ?? "Entwurf"}
            </Link>
            <span className="text-muted">{formatDate(o.order_date)}</span>
            <StatusBadge order={o} />
            <span className="ml-auto tabular-nums">{formatMoney(o.total_net)}</span>
          </li>
        ))}
      </ul>
      {list.data.total > LIMIT && (
        <p className="mt-2 mb-0 text-[13px]">
          <Link to={`/bestellungen?lieferant=${partyId}`}>Alle {list.data.total} Bestellungen</Link>
        </p>
      )}
    </Card>
  );
}
