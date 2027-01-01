import { X } from "lucide-react";
import { useState } from "react";

import { ApiError, Badge, Button, Card, CardTitle, ErrorBox, formatDate, formatMoney, http, IconButton, Link, Select, useCan } from "@auvo/core";

import { formatQty, type Hint, type InvoiceView, invoiceUrl, type MatchRow, type RestRow, useInvoiceChoices, useInvoiceView, useOrderMutation } from "./api";
import { StatusBadge } from "./StatusBadge";

/** Tab „Bestellung“ an der Eingangsrechnung: zuordnen und Mengen und Preise vergleichen. */
export function InvoiceTab({ id }: { id: string }) {
  const canWrite = useCan("bestellungen.write");
  const q = useInvoiceView(id);
  const [error, setError] = useState<string | null>(null);
  const url = invoiceUrl(id);
  const link = useOrderMutation((order_id: string) => http.post<InvoiceView>(`${url}/orders`, { order_id }));
  const unlink = useOrderMutation((orderId: string) => http.del(`${url}/orders/${orderId}`));
  const choose = useOrderMutation(({ position, line }: { position: number; line: string | null }) =>
    http.put<InvoiceView>(`${url}/lines/${position}`, { order_line_id: line }),
  );
  const reset = useOrderMutation((position: number) => http.del(`${url}/lines/${position}`));
  const busy = link.isPending || unlink.isPending || choose.isPending || reset.isPending;

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
    } catch (err) {
      if (!(err instanceof ApiError)) throw err;
      setError(err.message);
    }
  }

  if (q.isLoading) return <p className="m-0 text-muted">Lädt …</p>;
  if (q.error || !q.data) return <ErrorBox message={q.error?.message ?? "Nicht verfügbar"} />;
  const d = q.data;
  const mayAct = canWrite && d.linkable;
  const here = d.rows.filter((r) => Number(r.here) !== 0);
  const missing = d.rows.filter((r) => Number(r.here) === 0 && Number(r.charged) < Number(r.ordered));
  const wrong = d.rest.filter((r) => !r.extra);
  const extras = d.rest.filter((r) => r.extra);
  const several = d.orders.length > 1;

  return (
    <div className="flex flex-col gap-4">
      <Card className="flex flex-col gap-3">
        <CardTitle
          title="Bestellung"
          sub={d.orders.length ? undefined : "Ordne die Bestellung zu, dann vergleicht das ERP Mengen und Preise mit der gespeicherten Rechnung."}
        />
        {d.orders.length > 0 && (
          <ul className="m-0 flex list-none flex-col p-0">
            {d.orders.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2 first:border-0">
                <Link to={`/bestellungen/${o.id}`} className="font-mono text-[12.5px]">
                  {o.number}
                </Link>
                <span className="text-muted">
                  {formatDate(o.order_date)}
                  {o.supplier_reference && ` · ${o.supplier_reference}`}
                </span>
                <StatusBadge order={{ status: o.status, overdue: false }} />
                <span className="ml-auto tabular-nums">{formatMoney(o.total_net)} netto</span>
                {mayAct && (
                  <IconButton label={`Zuordnung lösen: ${o.number}`} onClick={() => void run(() => unlink.mutateAsync(o.id))}>
                    <X size={15} aria-hidden="true" />
                  </IconButton>
                )}
              </li>
            ))}
          </ul>
        )}
        {mayAct && <Choices id={id} first={d.orders.length === 0} busy={busy} onLink={(orderId) => run(() => link.mutateAsync(orderId))} />}
        <ErrorBox message={error} />
      </Card>

      {d.orders.length > 0 && (
        <Card className="flex flex-col gap-3">
          <CardTitle
            title="Abgleich"
            sub={
              d.warnings
                ? `${d.warnings === 1 ? "1 Position weicht" : `${d.warnings} Positionen weichen`} ab. Buchen und Überweisen gehen trotzdem.`
                : "Rechnung und Bestellung passen zusammen. Preise netto."
            }
          />
          {here.length > 0 && <MatchTable rows={here} several={several} />}
          {wrong.map((r) => (
            <Unmatched key={r.position} row={r} rows={d.rows} canWrite={mayAct} busy={busy} onChoose={(line) => run(() => choose.mutateAsync({ position: r.position, line }))} />
          ))}
          {extras.length > 0 && (
            <div className="border-t border-line-soft pt-3 text-[13px]">
              <span className="text-muted">Nebenkosten: </span>
              {extras.map((r, i) => (
                <span key={r.position}>
                  {i > 0 && " · "}
                  {r.name} {formatMoney(r.net)}
                  {r.chosen && mayAct && <Undo name={r.name} disabled={busy} onClick={() => run(() => reset.mutateAsync(r.position))} />}
                </span>
              ))}
            </div>
          )}
          {d.chosen.length > 0 && (
            <div className="text-[13px]">
              <span className="text-muted">Von Hand zugeordnet: </span>
              {d.chosen.map((c, i) => (
                <span key={c.position}>
                  {i > 0 && " · "}
                  {c.name}
                  {mayAct && <Undo name={c.name} disabled={busy} onClick={() => run(() => reset.mutateAsync(c.position))} />}
                </span>
              ))}
            </div>
          )}
          {missing.length > 0 && (
            <details className="border-t border-line-soft pt-3 text-[13px]">
              <summary className="cursor-pointer">Bestellt, aber nicht auf dieser Rechnung ({missing.length})</summary>
              <ul className="mt-2 mb-0 flex list-none flex-col p-0">
                {missing.map((r) => (
                  <li key={r.line_id} className="py-1 text-muted">
                    {r.name}: {formatQty(Number(r.ordered) - Number(r.charged), r.unit)} noch nicht berechnet
                  </li>
                ))}
              </ul>
            </details>
          )}
        </Card>
      )}
    </div>
  );
}

function Undo({ name, disabled, onClick }: { name: string; disabled: boolean; onClick: () => void }) {
  return (
    <button type="button" className="border-0 bg-transparent p-0 pl-1.5 text-accent underline" disabled={disabled} aria-label={`${name}: Zuordnung zurücknehmen`} onClick={onClick}>
      zurücknehmen
    </button>
  );
}

/** Vorschläge mit Grund als Knopf, alle anderen Bestellungen des Lieferanten zur Auswahl. */
function Choices({ id, first, busy, onLink }: { id: string; first: boolean; busy: boolean; onLink: (orderId: string) => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState("");
  const q = useInvoiceChoices(id, first || open);
  if (!first && !open)
    return (
      <div>
        <Button type="button" variant="ghost" onClick={() => setOpen(true)}>
          Weitere Bestellung zuordnen
        </Button>
      </div>
    );
  if (q.isLoading) return <p className="m-0 text-muted">Sucht die Bestellnummer auf der Rechnung …</p>;
  if (q.error) return <ErrorBox message={q.error.message} />;
  const found = q.data ?? [];
  if (found.length === 0)
    return <p className="m-0 text-muted">{first ? "Bei diesem Lieferanten gibt es keine Bestellung, oder der Lieferant ist noch nicht eingetragen." : "Keine weitere Bestellung bei diesem Lieferanten."}</p>;
  const suggested = found.filter((o) => o.reason);
  return (
    <div className="flex flex-col gap-3">
      {suggested.map((o) => (
        <div key={o.id} className="flex flex-wrap items-center gap-3 border border-line p-3 text-[13px]">
          <div className="min-w-[200px] flex-1">
            <Link to={`/bestellungen/${o.id}`} className="font-mono text-[12.5px]">
              {o.number}
            </Link>{" "}
            vom {formatDate(o.order_date)}, {formatMoney(o.total_net)} netto
            <div className="text-muted">{o.reason}</div>
          </div>
          <Button type="button" variant="primary" disabled={busy} aria-label={`${o.number} zuordnen`} onClick={() => void onLink(o.id)}>
            Zuordnen
          </Button>
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-[240px] flex-1">
          <Select aria-label="Bestellung auswählen" value={picked} onChange={(e) => setPicked(e.target.value)}>
            <option value="">{suggested.length ? "andere Bestellung …" : "Bestellung auswählen …"}</option>
            {found.map((o) => (
              <option key={o.id} value={o.id}>
                {[o.number, formatDate(o.order_date), o.supplier_reference, `${formatMoney(o.total_net)} netto`].filter(Boolean).join(" · ")}
              </option>
            ))}
          </Select>
        </div>
        <Button
          type="button"
          disabled={!picked || busy}
          onClick={async () => {
            await onLink(picked);
            setPicked("");
          }}
        >
          Zuordnen
        </Button>
      </div>
    </div>
  );
}

export function Hints({ hints }: { hints: Hint[] }) {
  return (
    <>
      {hints.map((h) => (
        <div key={h.text} className={`text-[12px] ${h.level === "warn" ? "text-warn-text" : "text-muted"}`}>
          {h.text}
        </div>
      ))}
    </>
  );
}

function MatchTable({ rows, several }: { rows: MatchRow[]; several: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[620px] text-left text-[13px]">
        <thead className="text-[12px] text-muted">
          <tr>
            <th className="pb-1 font-medium">Position</th>
            <th className="pb-1 pl-3 text-right font-medium">Bestellt</th>
            <th className="pb-1 pl-3 text-right font-medium">Geliefert</th>
            <th className="pb-1 pl-3 text-right font-medium">Berechnet</th>
            <th className="pb-1 pl-3 text-right font-medium">Preis bestellt</th>
            <th className="pb-1 pl-3 text-right font-medium">Preis Rechnung</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.line_id} className="border-t border-line-soft align-top">
              <td className="py-1.5">
                {r.item_number && <span className="font-mono text-[12px] text-muted">{r.item_number} </span>}
                {r.name}
                {several && <span className="text-[12px] text-muted"> · {r.order_number}</span>}
                {r.sales_order_number && <span className="text-[12px] text-muted"> · für {r.sales_order_number}</span>}
                <Hints hints={r.hints} />
              </td>
              <td className="py-1.5 pl-3 text-right whitespace-nowrap tabular-nums">{formatQty(r.ordered, r.unit)}</td>
              <td className="py-1.5 pl-3 text-right tabular-nums">{formatQty(r.received)}</td>
              <td className="py-1.5 pl-3 text-right tabular-nums">
                {formatQty(r.charged)}
                {r.here !== r.charged && Number(r.here) !== Number(r.charged) && <div className="text-[12px] text-muted">hier {formatQty(r.here)}</div>}
              </td>
              <td className="py-1.5 pl-3 text-right whitespace-nowrap tabular-nums">{r.price_net === null ? "–" : formatMoney(r.price_net)}</td>
              <td className="py-1.5 pl-3 text-right whitespace-nowrap tabular-nums">{r.invoice_price_net === null ? "–" : formatMoney(r.invoice_price_net)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const EXTRA = "nebenkosten";

function Unmatched({ row, rows, canWrite, busy, onChoose }: { row: RestRow; rows: MatchRow[]; canWrite: boolean; busy: boolean; onChoose: (line: string | null) => Promise<void> }) {
  return (
    <div className="flex flex-wrap items-center gap-3 border-t border-line-soft pt-3 text-[13px]">
      <div className="min-w-[220px] flex-1">
        <Badge tone="warn">nicht bestellt</Badge> {row.name}
        <div className="text-[12px] text-muted">
          {formatQty(row.quantity)} auf der Rechnung, {formatMoney(row.net)} netto
        </div>
      </div>
      {canWrite && (
        <div className="w-[260px]">
          <Select aria-label={`${row.name} zuordnen`} value="" disabled={busy} onChange={(e) => void onChoose(e.target.value === EXTRA ? null : e.target.value)}>
            <option value="">gehört zu …</option>
            {rows.map((r) => (
              <option key={r.line_id} value={r.line_id}>
                {r.name} ({formatQty(r.ordered)})
              </option>
            ))}
            <option value={EXTRA}>Nebenkosten</option>
          </Select>
        </div>
      )}
    </div>
  );
}
