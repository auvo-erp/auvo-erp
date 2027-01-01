import { Card, CardTitle, ErrorBox, formatDate, formatMoney, formatNumber, Link, ModuleSlot, useCan } from "@auvo/core";

import { useSalesOrder } from "./api";
import { CostsCard } from "./CostsCard";
import { NeedsTable } from "./NeedsTable";
import { StatusBadge } from "./StatusBadge";

/** Tab „Einkauf“ am Auftrag: fehlende Ware bestellen, Bestellungen für diesen Auftrag. */
export function SalesOrderTab({ id }: { id: string }) {
  const canWrite = useCan("bestellungen.write");
  const q = useSalesOrder(id);
  if (q.isLoading) return <p className="text-muted">Lädt …</p>;
  if (q.error || !q.data) return <ErrorBox message={q.error?.message ?? "Nicht verfügbar"} />;
  const { needs, orders } = q.data;
  return (
    <>
      <Card className="flex flex-col gap-3">
        <CardTitle title="Ware für diesen Auftrag" sub="Fehlendes ankreuzen und in eine Bestellung übernehmen; die Position merkt sich den Auftrag." />
        {needs.length === 0 ? (
          <p className="m-0 text-muted">Im Auftrag stehen keine bestellbaren Artikel. Freie Positionen kannst du direkt in einer Bestellung eintragen.</p>
        ) : (
          <NeedsTable
            salesOrderId={id}
            canWrite={canWrite}
            rows={needs.map((n) => ({
              ...n,
              detail: [
                `im Auftrag ${formatNumber(n.quantity)}`,
                n.available !== null && `frei im Lager ${formatNumber(Math.max(Number(n.available), 0))}`,
                Number(n.ordered) > 0 && `bestellt ${formatNumber(n.ordered)}`,
              ]
                .filter(Boolean)
                .join(" · "),
            }))}
          />
        )}
      </Card>
      {orders.length > 0 && (
        <Card>
          <CardTitle title="Bestellungen" />
          <ul className="mt-2 mb-0 flex list-none flex-col p-0">
            {orders.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2">
                <Link to={`/bestellungen/${o.id}`} className="min-w-[110px] font-mono text-[12.5px]">
                  {o.number ?? "Entwurf"}
                </Link>
                <span>{o.party_name}</span>
                <StatusBadge order={o} />
                {o.expected_date && <span className="text-muted">Liefertermin {formatDate(o.expected_date)}</span>}
                <span className="ml-auto tabular-nums">{formatMoney(o.total_net)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <CostsCard id={id} />
      {/* z. B. Zeiten: Gewinn nach Material und Arbeitszeit, id = Auftrag */}
      <ModuleSlot slot="bestellungen.costs" id={id} />
    </>
  );
}
