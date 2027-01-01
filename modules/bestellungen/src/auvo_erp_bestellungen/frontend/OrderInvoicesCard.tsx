import { Badge, Card, CardTitle, ErrorBox, formatDate, formatMoney, Link, useCan } from "@auvo/core";

import { formatQty, useModule, useOrderInvoices } from "./api";
import { Hints } from "./InvoiceTab";

/** Karte an der Bestellung: ihre Rechnungen, Abweichungen und was noch nicht berechnet ist. */
export function OrderInvoicesCard({ orderId, cancelled }: { orderId: string; cancelled: boolean }) {
  const active = useModule("eingangsrechnungen");
  const allowed = useCan("eingangsrechnungen.read") && active;
  const q = useOrderInvoices(orderId, allowed);
  if (!allowed) return null;
  if (q.error) return <ErrorBox message={q.error.message} />;
  if (!q.data || (cancelled && q.data.invoices.length === 0)) return null;
  const { invoices, rows } = q.data;
  const hinted = rows.filter((r) => r.hints.length > 0);
  const open = rows.filter((r) => Number(r.charged) < Number(r.ordered));
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle title="Rechnungen" sub={invoices.length ? undefined : "Noch keine Rechnung. Zuordnen geht an der Eingangsrechnung im Tab „Bestellung“."} />
      {invoices.length > 0 && (
        <ul className="m-0 flex list-none flex-col p-0">
          {invoices.map((i) => (
            <li key={i.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2 first:border-0">
              <Link to={`/eingangsrechnungen/${i.id}?tab=bestellung`} className="font-mono text-[12.5px]">
                {i.number ?? "Entwurf"}
              </Link>
              <span className="text-muted">{[i.invoice_date && formatDate(i.invoice_date), i.supplier_number].filter(Boolean).join(" · ")}</span>
              {i.kind === "credit_note" && <Badge tone="info">Gutschrift</Badge>}
              <span className="ml-auto tabular-nums">
                {i.kind === "credit_note" && "−"}
                {formatMoney(i.total_net)} netto
              </span>
            </li>
          ))}
        </ul>
      )}
      {hinted.map((r) => (
        <div key={r.line_id} className="border-t border-line-soft pt-2 text-[13px]">
          {r.name}
          <Hints hints={r.hints} />
        </div>
      ))}
      {invoices.length > 0 && (
        <p className="m-0 text-[12.5px] text-muted">
          {open.length === 0
            ? "Alles berechnet."
            : `Noch nicht berechnet: ${open
                .slice(0, 5)
                .map((r) => `${formatQty(Number(r.ordered) - Number(r.charged), r.unit)} ${r.name}`)
                .join(", ")}${open.length > 5 ? ` und ${open.length - 5} weitere` : ""}`}
        </p>
      )}
    </Card>
  );
}
