import { useState } from "react";

import { ApiError, Button, Card, CardTitle, ErrorBox, formatDate, http, Link, useCan, useNavigate } from "@auvo/core";

import { StatusBadge } from "./ReceiptList";
import { formatQty, type Receipt, useInvoiceStock, useLagerMutation, useReceipts } from "./api";

/** Tab „Lager“ an einer Eingangsrechnung (Platz `eingangsrechnungen.invoice`, seit 0.5 Tab statt
 * Karte): berechnet, eingegangen und offen je Artikel, verknüpfte Wareneingänge, anlegen oder
 * zuordnen. */
export function InvoiceCard({ id }: { id: string }) {
  const canWrite = useCan("lager.write");
  const navigate = useNavigate();
  const q = useInvoiceStock(id);
  const [assigning, setAssigning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const create = useLagerMutation(() => http.post<Receipt>(`/api/lager/invoices/${id}/receipt`));

  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.error) return <ErrorBox message={q.error.message} />;
  const data = q.data;
  if (!data || (data.lines.length === 0 && data.receipts.length === 0 && data.hints.length === 0))
    return (
      <Card>
        <CardTitle title="Lager" sub="Keine Positionen mit Lagerartikeln und keine Wareneingänge zu diesem Beleg." />
      </Card>
    );
  const anyOpen = data.lines.some((l) => Number(l.open) > 0);
  const mayAct = canWrite && data.linkable;

  async function createReceipt() {
    setError(null);
    try {
      const r = await create.mutateAsync(undefined);
      navigate(`/lager/wareneingang/${r.id}`);
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  const sub = !data.linkable
    ? "Die Rechnung ist storniert; Wareneingänge lassen sich nicht mehr verknüpfen."
    : anyOpen
      ? "Noch nicht alles eingegangen."
      : data.lines.length > 0
        ? "Alles eingegangen."
        : undefined;

  return (
    <Card className="flex flex-col gap-3 overflow-x-auto">
      <CardTitle title="Lager" sub={sub} />
      {data.lines.length > 0 && (
        <table className="w-full min-w-[480px] text-left text-[13px]">
          <thead className="text-[12px] text-muted">
            <tr>
              <th className="pb-1 font-medium">Artikel</th>
              <th className="pb-1 text-right font-medium">Berechnet</th>
              <th className="pb-1 text-right font-medium">Eingegangen</th>
              <th className="pb-1 text-right font-medium">Offen</th>
            </tr>
          </thead>
          <tbody>
            {data.lines.map((l) => {
              const over = Number(l.received) > Number(l.invoiced);
              return (
                <tr key={l.item_id} className="border-t border-line-soft">
                  <td className="py-1.5 pr-3">
                    <Link to={`/artikel/${l.item_id}`}>
                      <span className="font-mono text-[12px] text-muted">{l.item_number}</span> {l.item_name}
                    </Link>
                  </td>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{formatQty(l.invoiced)}</td>
                  <td className={`py-1.5 pr-3 text-right tabular-nums ${over ? "text-warn-text" : ""}`}>{formatQty(l.received)}</td>
                  <td className={`py-1.5 text-right tabular-nums ${Number(l.open) > 0 ? "font-semibold" : "text-muted"}`}>
                    {formatQty(l.open)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {data.hints.map((h) => (
        <p key={h} className="m-0 text-[12.5px] text-warn-text">
          {h}
        </p>
      ))}
      {data.receipts.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-1 p-0 text-[13px]">
          {data.receipts.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2">
              <Link to={`/lager/wareneingang/${r.id}`} className="font-mono">
                {r.number ?? "Entwurf"}
              </Link>
              <span className="text-muted">{formatDate(r.receipt_date)}</span>
              {r.delivery_note && <span className="text-muted">Lieferschein {r.delivery_note}</span>}
              <StatusBadge status={r.status} />
            </li>
          ))}
        </ul>
      )}
      {mayAct && (
        <div className="flex flex-wrap gap-2">
          {anyOpen && (
            <Button variant="primary" disabled={create.isPending} onClick={() => void createReceipt()}>
              Wareneingang anlegen
            </Button>
          )}
          {data.party_id && !assigning && <Button onClick={() => setAssigning(true)}>Wareneingang zuordnen</Button>}
        </div>
      )}
      {assigning && data.party_id && <Assign invoiceId={id} partyId={data.party_id} onDone={() => setAssigning(false)} />}
      {error && <ErrorBox message={error} />}
    </Card>
  );
}

/** Gebuchte Wareneingänge des Lieferanten ohne Rechnung zum Zuordnen. */
function Assign({ invoiceId, partyId, onDone }: { invoiceId: string; partyId: string; onDone: () => void }) {
  const list = useReceipts({ party_id: partyId, status: "booked", without_invoice: true, limit: 20, offset: 0 });
  const [error, setError] = useState<string | null>(null);
  const link = useLagerMutation((receiptId: string) =>
    http.put<Receipt>(`/api/lager/receipts/${receiptId}/invoice`, { invoice_id: invoiceId }),
  );

  async function assign(receiptId: string) {
    setError(null);
    try {
      await link.mutateAsync(receiptId);
      onDone();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.fields.invoice_id ?? err.message);
    }
  }

  return (
    <div className="flex flex-col gap-2 border border-line-soft bg-head p-3">
      <strong className="text-[13px]">Gebuchte Wareneingänge dieses Lieferanten ohne Rechnung</strong>
      {list.isLoading && <p className="m-0 text-muted">Lädt …</p>}
      {list.data?.items.length === 0 && <p className="m-0 text-muted">Keine gefunden.</p>}
      {list.data?.items.map((r) => (
        <div key={r.id} className="flex flex-wrap items-center gap-2 text-[13px]">
          <span className="font-mono">{r.number}</span>
          <span className="text-muted">{formatDate(r.receipt_date)}</span>
          {r.delivery_note && <span className="text-muted">Lieferschein {r.delivery_note}</span>}
          <span className="text-muted">
            {r.line_count} Positionen ({formatQty(r.quantity)} Einheiten)
          </span>
          <Button variant="ghost" disabled={link.isPending} onClick={() => void assign(r.id)}>
            Zuordnen
          </Button>
        </div>
      ))}
      {error && <ErrorBox message={error} />}
      <div>
        <Button variant="ghost" onClick={onDone}>
          Schließen
        </Button>
      </div>
    </div>
  );
}
