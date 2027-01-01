import { Card, CardTitle, ErrorBox, formatDate, formatMoney, Link } from "@auvo/core";

import { KIND_LABEL, openAmount, useInvoices } from "./api";
import { StatusBadge } from "./StatusBadge";

const LIMIT = 10;

/** Karte „Eingangsrechnungen“ im Tab „Belege“ der Kundenakte (nur, wenn es welche gibt). */
export function PartyCard({ partyId }: { partyId: string }) {
  const list = useInvoices({ party_id: partyId, limit: LIMIT, sort: "-date" });
  if (list.data && list.data.total === 0) return null;
  return (
    <Card>
      <CardTitle title="Eingangsrechnungen" />
      <ErrorBox message={list.error?.message} />
      {list.isLoading && <p className="mb-0 text-muted">Lädt …</p>}
      {!!list.data?.items.length && (
        <ul className="mt-3 mb-0 flex list-none flex-col p-0">
          {list.data.items.map((x) => {
            const open = openAmount(x);
            return (
              <li key={x.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2">
                <Link to={`/eingangsrechnungen/${x.id}`} className="min-w-[110px] font-mono text-[12.5px] text-blue">
                  {x.number ?? "Entwurf"}
                </Link>
                <span className="text-muted">
                  {formatDate(x.invoice_date)}
                  {x.supplier_number && ` · Nr. ${x.supplier_number}`}
                  {x.kind !== "invoice" && ` · ${KIND_LABEL[x.kind]}`}
                </span>
                <StatusBadge invoice={x} />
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
          <Link to={`/eingangsrechnungen?lieferant=${partyId}`} className="text-blue">
            {list.data.total > LIMIT ? `Alle ${list.data.total} Eingangsrechnungen` : "In der Liste öffnen"}
          </Link>
        </p>
      )}
    </Card>
  );
}
